"""D10a: explicit paired-view preparation and the native MOFA+ CPU adapter.

The numerical engine is the separately installed LGPL-3.0 mofapy2 0.7.5.
This module never substitutes PCA/CCA for that engine or fits held-out patients.
See docs/reference/upgrade-method-contracts.md for branch limits.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib.metadata
import multiprocessing as mp
import time
from typing import Any, Mapping

import numpy as np
import pandas as pd


class MultiomicsInputError(ValueError):
    """An invalid scientific contract, with a local pairing audit where available."""

    def __init__(self, message: str, audit: dict[str, Any] | None = None, *, diagnostic_code: str | None = None):
        super().__init__(message)
        self.audit = audit or {}
        self.diagnostic_code = diagnostic_code


class MultiomicsCancelled(RuntimeError):
    pass


@dataclass(frozen=True)
class ViewSpec:
    assay: str
    material: str
    scale: str = "transformed"
    transform: str = "identity"
    qc_passed: bool = False
    batch_reviewed: bool = False
    metadata_features: tuple[str, ...] = ()


@dataclass
class PairedViews:
    matrices: dict[str, pd.DataFrame]
    pairs: pd.DataFrame
    audit: dict[str, Any]


@dataclass
class PreparedViews:
    matrices: dict[str, pd.DataFrame]
    preprocessing: dict[str, dict[str, Any]]


def _check_cancel(event: Any = None) -> None:
    if event is not None and event.is_set():
        raise MultiomicsCancelled("Multi-omics analysis cancelled; no partial model published.")


def _string_axis(values: Any, name: str) -> None:
    if any(not isinstance(v, str) or not v.strip() for v in values):
        raise MultiomicsInputError(f"{name} requires nonempty explicit string identifiers.")
    if len(set(values)) != len(values):
        raise MultiomicsInputError(f"Duplicate {name} identifiers.")


def align_paired_views(
    views: Mapping[str, pd.DataFrame],
    pairing: pd.DataFrame,
    specs: Mapping[str, ViewSpec],
    *,
    allow_missing_views: bool = False,
    minimum_training_pairs: int = 4,
    max_cells: int = 5_000_000,
    cancel_event: Any = None,
) -> PairedViews:
    """Join only by an explicit assay/sample/patient/draw/aliquot table.

    This function exposes overlap before statistical fitting. All errors that
    follow a validated pairing schema carry that local audit on the exception.
    """
    _check_cancel(cancel_event)
    if len(views) < 2 or set(views) != set(specs):
        raise MultiomicsInputError("At least two views and exactly corresponding ViewSpecs are required.")
    _string_axis(list(views), "view")
    if any(not isinstance(s, ViewSpec) for s in specs.values()):
        raise MultiomicsInputError("Each assay declaration must be an explicit ViewSpec.")
    if not isinstance(max_cells, int) or isinstance(max_cells, bool) or max_cells <= 0:
        raise MultiomicsInputError("A positive integer dense-cell budget is required.")
    if any(not isinstance(x, pd.DataFrame) or x.empty for x in views.values()):
        raise MultiomicsInputError("Each view must be a nonempty numeric DataFrame.")
    needed = ["pair_id", "view_id", "sample_id", "patient_id", "draw_id", "aliquot_id", "role"]
    if not isinstance(pairing, pd.DataFrame) or not set(needed) <= set(pairing.columns):
        raise MultiomicsInputError(f"Explicit pairing columns required: {needed}.")
    table = pairing.loc[:, needed].copy()
    if table.empty:
        raise MultiomicsInputError("Pairing table is empty.")
    for col in needed:
        if table[col].isna().any() or any(not isinstance(v, str) or not v.strip() for v in table[col]):
            raise MultiomicsInputError(f"Pairing {col} contains blank/nonstring identifiers.")
    unknown = sorted(set(table.view_id) - set(views))
    duplicate_samples = table.loc[table.duplicated(["view_id", "sample_id"], keep=False), needed]
    duplicate_pairs = table.loc[table.duplicated(["pair_id", "view_id"], keep=False), needed]
    repeated_aliquots = table.loc[table.duplicated(["view_id", "patient_id", "draw_id", "aliquot_id"], keep=False), needed]
    audit: dict[str, Any] = {
        "unknown_views": unknown,
        "duplicate_view_samples": duplicate_samples.to_dict("records"),
        "duplicate_pair_views": duplicate_pairs.to_dict("records"),
        "repeated_assay_aliquots": repeated_aliquots.to_dict("records"),
        "unregistered_matrix_samples": {}, "missing_matrix_samples": {},
        "missing_views_by_pair": {},
    }
    if unknown:
        raise MultiomicsInputError("The pairing table contains undeclared view IDs.", audit,
                                  diagnostic_code="multiomics_unknown_view_ids")
    if not duplicate_samples.empty or not duplicate_pairs.empty or not repeated_aliquots.empty:
        raise MultiomicsInputError("Duplicate pairing entries.", audit,
                                  diagnostic_code="multiomics_duplicate_pairing")
    if not set(table.role) <= {"train", "validation", "test"}:
        raise MultiomicsInputError("Pair roles must be train, validation or test.", audit)
    for key, rows in table.groupby("pair_id", sort=True):
        if any(rows[c].nunique() != 1 for c in ["patient_id", "draw_id", "role"]):
            raise MultiomicsInputError(f"Pair {key!r} has conflicting patient/draw/role.", audit)
        audit["missing_views_by_pair"][key] = sorted(set(views) - set(rows.view_id))
    if (table.groupby("patient_id").role.nunique() > 1).any():
        raise MultiomicsInputError("A patient cannot cross train/validation/test roles.", audit)
    if len({s.material for s in specs.values()}) != 1:
        raise MultiomicsInputError("The bounded route requires compatible, identically declared materials.", audit)
    pairs = table.drop_duplicates("pair_id").set_index("pair_id").sort_index()
    audit["pairs_per_patient"] = pairs.patient_id.value_counts().to_dict()
    audit["draws_per_patient"] = pairs.groupby("patient_id").draw_id.nunique().to_dict()
    paired: dict[str, pd.DataFrame] = {}
    cell_count = len(pairs) * sum(len(x.columns) for x in views.values())
    if cell_count > max_cells:
        raise MultiomicsInputError("Dense matrix resource limit exceeded before alignment.", audit)
    for name, matrix in views.items():
        _check_cancel(cancel_event)
        spec = specs[name]
        if not isinstance(matrix, pd.DataFrame) or matrix.empty:
            raise MultiomicsInputError(f"View {name!r} must be a nonempty DataFrame.", audit)
        _string_axis(list(matrix.index), f"{name} sample")
        _string_axis(list(matrix.columns), f"{name} feature")
        if (not isinstance(spec.assay, str) or not isinstance(spec.material, str)
                or not spec.assay.strip() or not spec.material.strip()
                or spec.qc_passed is not True or spec.batch_reviewed is not True):
            raise MultiomicsInputError(f"View {name!r} requires assay/material, completed QC and batch review.", audit)
        if set(spec.metadata_features) & set(matrix.columns):
            raise MultiomicsInputError(f"View {name!r} contains declared metadata/label features.", audit)
        if any(not pd.api.types.is_numeric_dtype(t) or pd.api.types.is_bool_dtype(t) or pd.api.types.is_complex_dtype(t) for t in matrix.dtypes):
            raise MultiomicsInputError(f"View {name!r} contains nonnumeric molecular values.", audit)
        reg = table[table.view_id == name].set_index("sample_id")
        extra = sorted(set(matrix.index) - set(reg.index))
        absent = sorted(set(reg.index) - set(matrix.index))
        audit["unregistered_matrix_samples"][name] = extra
        audit["missing_matrix_samples"][name] = absent
        if extra or absent:
            raise MultiomicsInputError(f"View {name!r} matrix/sample registration differs.", audit)
        renamed = matrix.rename(index=reg.pair_id.to_dict()).reindex(pairs.index).astype(float)
        if np.isinf(renamed.to_numpy()).any() or (renamed.to_numpy() == -2147483648).any():
            raise MultiomicsInputError("Infinite values or the native missing-value sentinel are forbidden.", audit)
        paired[name] = renamed
    missing = {p: v for p, v in audit["missing_views_by_pair"].items() if v}
    audit["pair_count"] = len(pairs)
    audit["complete_pair_count"] = len(pairs) - len(missing)
    audit["role_counts"] = pairs.role.value_counts().to_dict()
    if missing and not allow_missing_views:
        raise MultiomicsInputError("Complete paired views are required; absent modalities cannot be zero-filled.", audit,
                                  diagnostic_code="multiomics_incomplete_views")
    if any(all(m.loc[p].isna().all() for m in paired.values()) for p in pairs.index):
        raise MultiomicsInputError("A paired sample has no measured feature in any view.", audit)
    if (pairs.role == "train").sum() < minimum_training_pairs:
        raise MultiomicsInputError(f"At least {minimum_training_pairs} explicitly registered training pairs are required.", audit)
    return PairedViews(paired, pairs[["patient_id", "draw_id", "role"]], audit)


def prepare_training_views(
    paired: PairedViews,
    specs: Mapping[str, ViewSpec],
    *,
    scale_features: bool = False,
    allow_nan: bool = False,
    cancel_event: Any = None,
) -> PreparedViews:
    """Fit transforms/feature eligibility/centers/scales exclusively on train."""
    train = paired.pairs.index[paired.pairs.role == "train"]
    out, metadata = {}, {}
    for name, full in paired.matrices.items():
        _check_cancel(cancel_event)
        spec = specs[name]
        a = full.loc[train].copy()
        if not allow_nan and a.isna().any().any():
            raise MultiomicsInputError("The complete-data branch rejects feature and whole-view missingness.", paired.audit)
        if spec.transform == "identity" and spec.scale == "transformed":
            pass
        elif spec.transform == "log2" and spec.scale == "positive_linear":
            if (a <= 0).any().any():
                raise MultiomicsInputError("log2 requires strictly positive measured training values.")
            a = np.log2(a)
        elif spec.transform == "log1p" and spec.scale == "nonnegative_linear":
            if (a < 0).any().any():
                raise MultiomicsInputError("log1p requires nonnegative measured training values.")
            a = np.log1p(a)
        else:
            raise MultiomicsInputError("Unvalidated measurement scale/transform combination.")
        counts = a.count()
        variance = a.var(ddof=1)
        keep = (counts >= 2) & np.isfinite(variance) & (variance > np.finfo(float).eps)
        dropped = {f: "insufficient_training_observations" if counts[f] < 2 else "zero_training_variance" for f in a.columns[~keep]}
        a = a.loc[:, keep]
        if a.empty:
            raise MultiomicsInputError(f"View {name!r} has no eligible variable training features.")
        center = a.mean()
        scale = a.std(ddof=1) if scale_features else pd.Series(1.0, index=a.columns)
        a = (a - center) / scale
        out[name] = a
        metadata[name] = {"features": list(a.columns), "dropped": dropped, "center": center.to_dict(),
                          "scale": scale.to_dict(), "transform": spec.transform, "training_pairs": list(train)}
    if any(all(m.loc[p].isna().all() for m in out.values()) for p in train):
        raise MultiomicsInputError("Feature eligibility leaves a training pair without measured data.")
    return PreparedViews(out, metadata)


@dataclass(frozen=True)
class MofaOptions:
    factors: int = 3
    seed: int = 1
    max_iterations: int = 500
    convergence_mode: str = "medium"
    scale_views: bool = True
    spikeslab_weights: bool = True
    max_seconds: float = 300.0
    max_cells: int = 5_000_000
    max_memory_bytes: int = 1_073_741_824


@dataclass
class MofaResult:
    factors: pd.DataFrame
    loadings: dict[str, pd.DataFrame]
    reconstruction: dict[str, pd.DataFrame]
    variance_explained: pd.DataFrame
    total_variance_explained: pd.Series
    elbo: pd.Series
    preprocessing: dict[str, dict[str, Any]]
    pairing_audit: dict[str, Any]
    diagnostics: dict[str, Any] = field(default_factory=dict)
    loading_second_moments: dict[str, pd.DataFrame] = field(default_factory=dict)
    noise_precision: dict[str, pd.Series] = field(default_factory=dict)


def _mofa_worker(connection: Any, payload: dict[str, Any]) -> None:
    """A local spawn isolates upstream global seed/config; no raw data leaves host."""
    import contextlib
    import io
    try:
        from mofapy2.run.entry_point import entry_point
        from threadpoolctl import threadpool_limits
        opt = payload["options"]
        with threadpool_limits(limits=1), contextlib.redirect_stdout(io.StringIO()):
            engine = entry_point()
            engine.set_data_options(scale_views=opt.scale_views, scale_groups=False, center_groups=False, use_float32=False)
            engine.set_data_matrix([[x.copy()] for x in payload["matrices"]], likelihoods=["gaussian"] * len(payload["names"]),
                views_names=payload["names"], groups_names=["train"], samples_names=[payload["pairs"]],
                features_names=[[f"view{j}:feature{k}" for k in range(x.shape[1])] for j, x in enumerate(payload["matrices"])])
            engine.set_model_options(factors=opt.factors, spikeslab_factors=False, spikeslab_weights=opt.spikeslab_weights,
                                    ard_factors=False, ard_weights=True)
            engine.set_train_options(iter=opt.max_iterations, convergence_mode=opt.convergence_mode, seed=opt.seed,
                quiet=True, gpu_mode=False, dropR2=None, freqELBO=1, startSparsity=50, save_interrupted=False)
            engine.build()
            engine.run()
            stats = engine.model.getTrainingStats()
            znode = engine.model.nodes["Z"]
            if (type(znode).__name__ != "Z_Node" or znode.weight_views
                    or "AlphaZ" in znode.markov_blanket or "MuZ" in znode.markov_blanket
                    or not np.all(znode.P.params["mean"] == 0)
                    or not np.all(znode.P.params["var"] == 1)):
                raise RuntimeError("Native factor prior differs from the frozen standard-normal Gaussian contract.")
            weights = engine.model.nodes["W"].getExpectations()
            precisions = [node.getExpectations(expand=False) for node in engine.model.nodes["Tau"].nodes]
            connection.send({"ok": True, "Z": engine.model.nodes["Z"].getExpectation(),
                "W": [w["E"] for w in weights], "W2": [w["E2"] for w in weights],
                "Tau": [t["E"][0] for t in precisions],
                "r2": engine.model.calculate_variance_explained()[0],
                "r2total": engine.model.calculate_variance_explained(total=True)[0],
                "elbo": stats["elbo"], "native_stats_retained_count": int(np.isfinite(stats["time"]).sum()),
                "converged": len(stats["time"]) < opt.max_iterations + 1})
    except BaseException as exc:
        # Upstream may raise SystemExit. Do not silently replace its algorithm.
        connection.send({"ok": False, "error_type": type(exc).__name__, "error": str(exc)})
    finally:
        connection.close()


def fit_mofa(
    views: Mapping[str, pd.DataFrame], pairing: pd.DataFrame, specs: Mapping[str, ViewSpec],
    options: MofaOptions | None = None, *, cancel_event: Any = None,
) -> MofaResult:
    """Native MOFA+ Gaussian single-group discovery; no held-out factors claimed."""
    opt = options or MofaOptions()
    if not isinstance(opt.factors, int) or isinstance(opt.factors, bool) or not 1 <= opt.factors <= 100:
        raise MultiomicsInputError("factors must be an integer in [1,100].")
    if not isinstance(opt.seed, int) or isinstance(opt.seed, bool) or not 0 <= opt.seed <= 2**32 - 1:
        raise MultiomicsInputError("An explicit uint32 seed is required.")
    if (not isinstance(opt.max_iterations, int) or isinstance(opt.max_iterations, bool)
            or not 10 <= opt.max_iterations <= 10_000 or not np.isfinite(opt.max_seconds) or not 0 < opt.max_seconds <= 3600):
        raise MultiomicsInputError("Training iteration/time budget is out of range.")
    if opt.convergence_mode not in {"fast", "medium", "slow"}:
        raise MultiomicsInputError("Unknown native convergence mode.")
    if opt.max_memory_bytes <= 0 or sum(getattr(x, "size", 0) for x in views.values()) * 64 > opt.max_memory_bytes:
        raise MultiomicsInputError("Conservative dense MOFA memory estimate exceeds the declared budget before copying.")
    paired = align_paired_views(views, pairing, specs, allow_missing_views=True, max_cells=opt.max_cells, cancel_event=cancel_event)
    prepared = prepare_training_views(paired, specs, allow_nan=True, cancel_event=cancel_event)
    n = len(next(iter(prepared.matrices.values())))
    d = sum(x.shape[1] for x in prepared.matrices.values())
    if opt.factors >= min(n, d):
        raise MultiomicsInputError("Factor count must be smaller than training sample/feature dimensions.")
    estimate = 64 * n * d + 128 * opt.factors * (n + d) + 16 * n * n
    if estimate > opt.max_memory_bytes:
        raise MultiomicsInputError("Conservative dense MOFA memory estimate exceeds the declared budget.")
    try:
        version = importlib.metadata.version("mofapy2")
    except importlib.metadata.PackageNotFoundError as exc:
        raise MultiomicsInputError("Install verified optional mofapy2 0.7.5 in an isolated compatible environment.") from exc
    if version != "0.7.5":
        raise MultiomicsInputError("This native MOFA adapter requires pinned mofapy2 0.7.5.")
    _check_cancel(cancel_event)
    names = list(prepared.matrices)
    pairs = list(next(iter(prepared.matrices.values())).index)
    payload = {"names": names, "pairs": pairs, "matrices": [prepared.matrices[v].to_numpy() for v in names], "options": opt}
    context = mp.get_context("spawn")
    parent, child = context.Pipe(duplex=False)
    process = context.Process(target=_mofa_worker, args=(child, payload), daemon=True)
    started = time.monotonic()
    try:
        process.start()
        child.close()
        while not parent.poll(.05):
            _check_cancel(cancel_event)
            if time.monotonic() - started > opt.max_seconds:
                raise MultiomicsCancelled("MOFA CPU time budget exceeded; partial model discarded.")
            if not process.is_alive():
                raise RuntimeError(f"Native MOFA process exited without a result (exit {process.exitcode}).")
        _check_cancel(cancel_event)
        try:
            result = parent.recv()
        except EOFError as exc:
            raise RuntimeError("Native MOFA process closed without a complete result.") from exc
        if not result["ok"]:
            raise RuntimeError(f"Native MOFA failed: {result['error_type']}: {result['error']}")
    finally:
        parent.close()
        child.close()
        if process.pid is not None:
            process.join(timeout=1)
            if process.is_alive():
                process.terminate()
                process.join(timeout=2)
            if process.is_alive():
                process.kill()
                process.join(timeout=2)
            process.close()
    factor_names = [f"Factor{k+1}" for k in range(opt.factors)]
    z = pd.DataFrame(result["Z"], index=pairs, columns=factor_names)
    loading, reconstruction, second_moments, noise_precision = {}, {}, {}, {}
    missingness = {}
    for i, name in enumerate(names):
        m = prepared.matrices[name]
        loading[name] = pd.DataFrame(result["W"][i], index=m.columns, columns=factor_names)
        second_moments[name] = pd.DataFrame(result["W2"][i], index=m.columns, columns=factor_names)
        noise_precision[name] = pd.Series(result["Tau"][i], index=m.columns, name="noise_precision")
        if (not np.isfinite(second_moments[name].to_numpy()).all()
                or not np.isfinite(noise_precision[name].to_numpy()).all()
                or not (noise_precision[name] > 0).all()):
            raise RuntimeError("Native MOFA returned an invalid frozen loading/noise posterior.")
        reconstruction[name] = pd.DataFrame(z.to_numpy() @ loading[name].to_numpy().T, index=pairs, columns=m.columns)
        prepared.preprocessing[name]["native_view_scale"] = float(np.nanstd(m)) if opt.scale_views else 1.0
        missingness[name] = {"feature_missing_cells": int(m.isna().sum().sum()), "whole_view_missing_pairs": list(m.index[m.isna().all(axis=1)])}
    if not np.isfinite(z.to_numpy()).all() or any(not np.isfinite(w.to_numpy()).all() for w in loading.values()):
        raise RuntimeError("Native MOFA returned nonfinite posterior means.")
    elbo = np.asarray(result["elbo"])
    return MofaResult(z, loading, reconstruction, pd.DataFrame(result["r2"], index=names, columns=factor_names),
        pd.Series(result["r2total"], index=names, name="R2"), pd.Series(elbo[np.isfinite(elbo)], index=np.flatnonzero(np.isfinite(elbo)), name="ELBO"),
        prepared.preprocessing, paired.audit, {"engine": "mofapy2", "version": version, "branch": "cpu_gaussian_single_group",
            "scope": "train_only_discovery", "excluded_pairs": list(paired.pairs.index[paired.pairs.role != "train"]),
            "memory_estimate_bytes": estimate, "seed": opt.seed, "converged": result["converged"],
            "native_stats_retained_count": result["native_stats_retained_count"], "missingness": missingness,
            "frozen_posterior_contract": {"version": 1, "likelihood": "gaussian", "groups": 1,
                "factor_prior": "standard_normal", "weight_views": False,
                "factor_ard": False, "factor_spike_slab": False},
            "warnings": [] if result["converged"] else ["Native inference reached its iteration limit; this is not a converged fit."],
            "pending": ["multi_group", "non_gaussian", "held_out_factor_inference", "real_assay_V3"],
            "interpretation": "Shared or view-specific variation; neither mechanisms nor calibrated disease probabilities."},
        second_moments, noise_precision)

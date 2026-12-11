"""D10b independent NumPy DIABLO mathematics, complete paired-view branch.

Method: Singh et al. (2019), DIABLO, DOI 10.1093/bioinformatics/bty1054.
Source crosswalk: mixOmics 6.32.0 Horst SGCCA, keepX soft thresholding,
regression deflation, frozen score projection and centroid majority vote.
No R code/runtime, CCA surrogate or calibrated probability is used here.
Legacy initialization remains V1 with retained original-distance differences.
The optional first-expansion initializer has scoped V2 mathematical references;
see d10-specification.md and the private original-diablo-oracle evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import multiprocessing as mp
from numbers import Integral, Real
import time
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from .multiomics_factor_model import (
    MultiomicsCancelled, MultiomicsInputError, ViewSpec, _check_cancel, align_paired_views,
    prepare_training_views,
)


@dataclass(frozen=True)
class DiabloOptions:
    components: int = 2
    scale_features: bool = True
    tolerance: float = 1e-6
    max_iterations: int = 500
    max_cells: int = 5_000_000
    max_memory_bytes: int = 1_073_741_824
    max_seconds: float = 300.0
    initialization_profile: str = "legacy_numpy_positive_svd_v1"
    prediction_vote: str = "majority"


LEGACY_INITIALIZATION_PROFILE = "legacy_numpy_positive_svd_v1"
SOURCE_INITIALIZATION_PROFILE = "mixomics_6_32_spectra_0_16_k1_no_restart_v1"
MAJORITY_VOTE = "majority"
TRAINING_CORRELATION_WEIGHTED_VOTE = "training_correlation_weighted"


def _source_initialization_budgets(seconds: float, memory: int) -> None:
    if (isinstance(seconds, (bool, np.bool_)) or not isinstance(seconds, Real)
            or not np.isfinite(seconds) or seconds <= 0
            or isinstance(memory, (bool, np.bool_)) or not isinstance(memory, Integral)
            or memory <= 0):
        raise MultiomicsInputError("Invalid source-initialization budget; finite time and integer bytes required.",
            {"initialization_profile": SOURCE_INITIALIZATION_PROFILE, "unsupported_reason": "invalid_budget"})


@dataclass
class DiabloModel:
    view_names: tuple[str, ...]
    classes: tuple[str, ...]
    loadings: dict[str, pd.DataFrame]
    components: dict[str, pd.DataFrame]
    selected_features: dict[str, list[list[str]]]
    centroids: dict[str, np.ndarray]
    score_projection: dict[str, np.ndarray]
    preprocessing: dict[str, dict[str, Any]]
    specs: dict[str, ViewSpec]
    train_pairs: pd.DataFrame
    design: np.ndarray
    keep_x: dict[str, tuple[int, ...]]
    options: DiabloOptions
    diagnostics: dict[str, Any] = field(default_factory=dict)
    vote_weights: dict[str, float] = field(default_factory=dict)


@dataclass
class DiabloPrediction:
    components: dict[str, pd.DataFrame]
    distances: dict[str, np.ndarray]
    per_view_classes: dict[str, pd.DataFrame]
    majority_classes: pd.DataFrame
    pairing_audit: dict[str, Any]
    pair_roles: pd.Series
    model_classes: tuple[str, ...]
    weighted_classes: pd.DataFrame | None = None
    prediction_vote: str = MAJORITY_VOTE

    @property
    def combined_classes(self) -> pd.DataFrame:
        """The explicitly selected vote; never reinterpret legacy majority output."""
        if self.prediction_vote == MAJORITY_VOTE:
            return self.majority_classes
        if self.prediction_vote == TRAINING_CORRELATION_WEIGHTED_VOTE and self.weighted_classes is not None:
            return self.weighted_classes
        raise MultiomicsInputError("The requested frozen DIABLO vote is unavailable; no majority fallback.")


def _training_correlation_weights(
    components: Mapping[str, pd.DataFrame], outcome_scores: np.ndarray,
) -> tuple[dict[str, float], dict[str, list[float]]]:
    """Freeze mean matched-component Pearson correlations on training rows only.

    Source definition: mixOmics 6.32.0, commit 985acdcb148cb18a153196cc7567c8a23df8a77e,
    get.weights() and predict.R's rowMeans(object$weights). This restricted
    independent branch rejects negative/undefined weights instead of taking
    absolute correlations, clipping, learning from prediction rows or falling
    back to equal votes. Conservative ambiguous-class handling remains ours.
    """
    y = np.asarray(outcome_scores, dtype=float)
    if y.ndim != 2 or not y.size or not np.isfinite(y).all():
        raise MultiomicsInputError("Weighted DIABLO requires finite nondegenerate training outcome components.")
    yc = y - y.mean(axis=0)
    yn = np.linalg.norm(yc, axis=0)
    if np.any(yn <= np.finfo(float).eps):
        raise MultiomicsInputError("Weighted DIABLO requires finite nondegenerate training outcome components.")
    weights, correlations = {}, {}
    for view, frame in components.items():
        x = frame.to_numpy(dtype=float)
        if x.shape != y.shape or not np.isfinite(x).all():
            raise MultiomicsInputError("Weighted DIABLO requires matched finite training components for every view.")
        xc = x - x.mean(axis=0)
        xn = np.linalg.norm(xc, axis=0)
        if np.any(xn <= np.finfo(float).eps):
            raise MultiomicsInputError("Weighted DIABLO requires nondegenerate training components for every view.")
        cor = np.sum(xc * yc, axis=0) / (xn * yn)
        weight = float(np.mean(cor))
        if not np.isfinite(cor).all() or not np.isfinite(weight) or weight < 0:
            raise MultiomicsInputError("Weighted DIABLO requires finite nonnegative mean training correlations; no sign repair or fallback.")
        correlations[view] = [float(value) for value in cor]
        weights[view] = weight
    if not weights or not any(value > 0 for value in weights.values()):
        raise MultiomicsInputError("Weighted DIABLO requires at least one positive training weight; no equal-vote fallback.")
    return weights, correlations


def keepx_soft_threshold(values: np.ndarray, keep: int) -> np.ndarray:
    """mixOmics max-rank tie rule; shrink by greatest eliminated magnitude."""
    if np.iscomplexobj(values):
        raise MultiomicsInputError("Complex loadings are outside the real-valued DIABLO branch.")
    a = np.asarray(values, dtype=float)
    if a.ndim != 1 or not np.isfinite(a).all() or not isinstance(keep, (int, np.integer)) or isinstance(keep, (bool,np.bool_)) or not 1 <= keep <= len(a):
        raise MultiomicsInputError("keepX requires a finite vector and integer retained count in [1,p].")
    if keep == len(a):
        return a.copy()
    selected = rankdata(np.abs(a), method="max") > len(a) - keep
    if selected.all():
        return a.copy()
    threshold = np.abs(a[~selected]).max()
    return np.where(selected, np.sign(a) * (np.abs(a) - threshold), 0.0)


def _unit(a: np.ndarray) -> np.ndarray:
    length = np.linalg.norm(a)
    if not np.isfinite(length) or length <= np.finfo(float).eps:
        raise MultiomicsInputError("A DIABLO component has zero covariance/norm; reduce components or review design.")
    return a / length


def _leading_loading(a: np.ndarray) -> np.ndarray:
    _, s, vh = np.linalg.svd(a, full_matrices=False)
    if not len(s) or s[0] <= np.finfo(float).eps:
        raise MultiomicsInputError("A residual block has no component variation.")
    loading = vh[0].copy()
    # SVD signs are not identifiable. Orient consistently before Horst updates.
    if loading[np.argmax(np.abs(loading))] < 0:
        loading *= -1
    return loading


def diablo_component(
    blocks: Sequence[np.ndarray], design: np.ndarray, keep: Sequence[int],
    *, tolerance: float = 1e-6, max_iterations: int = 500, cancel_event: Any = None,
    initialization_profile: str = LEGACY_INITIALIZATION_PROFILE,
    initialization_audit: list[dict[str, Any]] | None = None,
    initialization_max_seconds: float = 300.0,
    initialization_max_memory_bytes: int = 1_073_741_824,
) -> tuple[list[np.ndarray], np.ndarray, list[float], bool]:
    """One sequential Horst sparse-GCCA component on centered complete blocks."""
    if initialization_profile == LEGACY_INITIALIZATION_PROFILE:
        weights = [_leading_loading(a) for a in blocks]
    elif initialization_profile == SOURCE_INITIALIZATION_PROFILE:
        from .multiomics_source_initialization import initialize_source_loading, InitializerScopeError
        _source_initialization_budgets(initialization_max_seconds, initialization_max_memory_bytes)
        deadline = time.monotonic() + initialization_max_seconds
        weights = []
        for a in blocks:
            try:
                result = initialize_source_loading(a, cancel_event=cancel_event,
                    max_seconds=deadline-time.monotonic(),
                    max_memory_bytes=initialization_max_memory_bytes)
            except InitializerScopeError as exc:
                if exc.reason == "cancelled":
                    raise MultiomicsCancelled(str(exc)) from exc
                raise MultiomicsInputError(str(exc), {"initialization_profile": initialization_profile,
                    "unsupported_reason": exc.reason}) from exc
            weights.append(result.loading)
            if initialization_audit is not None:
                initialization_audit.append(result.diagnostics)
    else:
        raise MultiomicsInputError("Unknown DIABLO initialization profile; no automatic fallback.")
    scores = np.column_stack([a @ w for a, w in zip(blocks, weights)])
    objective = []
    for _ in range(max_iterations):
        _check_cancel(cancel_event)
        old = [w.copy() for w in weights]
        for j, a in enumerate(blocks):
            _check_cancel(cancel_event)
            inner = scores @ design[j]
            weights[j] = _unit(keepx_soft_threshold(a.T @ inner, keep[j]))
            scores[:, j] = a @ weights[j]
        objective.append(float(np.sum(design * np.cov(scores, rowvar=False, ddof=1))))
        change = max(float(np.sum((w - p) ** 2)) for w, p in zip(weights, old))
        if change < tolerance:
            return weights, scores, objective, True
    return weights, scores, objective, False


def regression_deflation(blocks: Sequence[np.ndarray], scores: np.ndarray) -> list[np.ndarray]:
    """Independent X deflation; Y residual averaged over all X projections."""
    residuals = []
    for j, a in enumerate(blocks[:-1]):
        t = scores[:, j]
        norm = t @ t
        if norm <= np.finfo(float).eps:
            raise MultiomicsInputError("Cannot deflate a zero score component.")
        residuals.append(a - np.outer(t, a.T @ t / norm))
    y = blocks[-1]
    yr = []
    for j in range(len(blocks) - 1):
        t = scores[:, j]
        yr.append(y - np.outer(t, y.T @ t / (t @ t)))
    residuals.append(np.mean(yr, axis=0))
    return residuals


def _validated_design(names: Sequence[str], design: pd.DataFrame | np.ndarray) -> np.ndarray:
    if isinstance(design, pd.DataFrame):
        if set(design.index) != set(names) or set(design.columns) != set(names) or design.index.has_duplicates or design.columns.has_duplicates:
            raise MultiomicsInputError("Design axes must identify each view exactly once.")
        d = design.loc[list(names), list(names)].to_numpy(dtype=float)
    else:
        d = np.asarray(design, dtype=float)
    if d.shape != (len(names), len(names)) or not np.isfinite(d).all():
        raise MultiomicsInputError("A finite square view design is required.")
    if np.any(d < 0) or np.any(d > 1) or not np.array_equal(d, d.T) or np.any(np.diag(d) != 0):
        raise MultiomicsInputError("View design must be symmetric, zero-diagonal and within [0,1].")
    full = np.ones((len(names) + 1, len(names) + 1))
    full[:-1, :-1] = d
    full[-1, -1] = 0
    return full


def _fit_diablo_local(
    views: Mapping[str, pd.DataFrame], pairing: pd.DataFrame, specs: Mapping[str, ViewSpec],
    labels: pd.Series, *, design: pd.DataFrame | np.ndarray,
    keep_x: Mapping[str, Sequence[int]], options: DiabloOptions | None = None, cancel_event: Any = None,
) -> DiabloModel:
    opt = options or DiabloOptions()
    if opt.prediction_vote not in (MAJORITY_VOTE, TRAINING_CORRELATION_WEIGHTED_VOTE):
        raise MultiomicsInputError("Unknown DIABLO prediction vote; no automatic fallback.")
    if opt.initialization_profile not in (LEGACY_INITIALIZATION_PROFILE, SOURCE_INITIALIZATION_PROFILE):
        raise MultiomicsInputError("Unknown DIABLO initialization profile; no automatic fallback.")
    if opt.initialization_profile == SOURCE_INITIALIZATION_PROFILE:
        _source_initialization_budgets(opt.max_seconds, opt.max_memory_bytes)
    if not isinstance(opt.components, int) or isinstance(opt.components, bool) or not 1 <= opt.components <= 20:
        raise MultiomicsInputError("components must be an integer in [1,20].")
    if (not isinstance(opt.max_iterations, int) or isinstance(opt.max_iterations, bool)
            or not np.isfinite(opt.tolerance) or not 0 < opt.tolerance < 1 or not 1 <= opt.max_iterations <= 10_000):
        raise MultiomicsInputError("Invalid iteration/convergence budget.")
    if opt.max_memory_bytes <= 0 or sum(getattr(x, "size", 0) for x in views.values()) * 64 > opt.max_memory_bytes:
        raise MultiomicsInputError("Conservative DIABLO memory estimate exceeds budget before copying.")
    paired = align_paired_views(views, pairing, specs, max_cells=opt.max_cells, cancel_event=cancel_event)
    # This branch is complete at both training and prediction; no hidden imputer.
    if any(m.isna().any().any() for m in paired.matrices.values()):
        raise MultiomicsInputError("DIABLO complete-pair branch rejects feature or view missingness.", paired.audit)
    prepared = prepare_training_views(paired, specs, scale_features=opt.scale_features, cancel_event=cancel_event)
    names = tuple(prepared.matrices)
    train_ids = next(iter(prepared.matrices.values())).index
    if not isinstance(labels, pd.Series) or labels.index.has_duplicates or set(labels.index) != set(train_ids):
        raise MultiomicsInputError("Labels must be uniquely pair-indexed and contain exactly training pairs; no held-out labels.")
    ylabels = labels.reindex(train_ids)
    if ylabels.isna().any() or any(not isinstance(v, str) or not v.strip() for v in ylabels):
        raise MultiomicsInputError("Nonempty categorical training labels are required.")
    classes = tuple(sorted(ylabels.unique()))
    if len(classes) < 2 or ylabels.value_counts().min() < 2:
        raise MultiomicsInputError("At least two classes with two training pairs each are required.")
    patient_labels = pd.DataFrame({"patient": paired.pairs.loc[train_ids].patient_id, "label": ylabels})
    if (patient_labels.groupby("patient").label.nunique() > 1).any():
        raise MultiomicsInputError("The independent-study branch rejects conflicting within-patient labels.")
    d = sum(m.shape[1] for m in prepared.matrices.values())
    estimate = 64 * len(train_ids) * (d + len(classes)) + 64 * opt.components * d
    if estimate > opt.max_memory_bytes:
        raise MultiomicsInputError("Conservative DIABLO dense memory estimate exceeds budget.")
    if opt.components >= len(train_ids):
        raise MultiomicsInputError("Components must be fewer than training pairs.")
    full_design = _validated_design(names, design)
    if set(keep_x) != set(names):
        raise MultiomicsInputError("keepX must name every view.")
    kept = {}
    for v in names:
        values = tuple(keep_x[v])
        if len(values) != opt.components or any(not isinstance(k, (int, np.integer)) or isinstance(k, (bool,np.bool_)) or not 1 <= k <= prepared.matrices[v].shape[1] for k in values):
            raise MultiomicsInputError(f"View {v!r} keepX must supply one valid integer per component after train-only filtering.")
        kept[v] = values
    y = np.column_stack([(ylabels == c).astype(float) for c in classes])
    y = (y - y.mean(axis=0)) / y.std(axis=0, ddof=1) if opt.scale_features else y - y.mean(axis=0)
    original = [prepared.matrices[v].to_numpy().copy() for v in names] + [y]
    blocks = [a.copy() for a in original]
    load = [[] for _ in blocks]
    score = [[] for _ in blocks]
    convergence = []
    initialization = []
    initializer_deadline = time.monotonic() + opt.max_seconds
    for k in range(opt.components):
        _check_cancel(cancel_event)
        initial_audit = []
        w, t, crit, converged = diablo_component(blocks, full_design, [kept[v][k] for v in names] + [len(classes)],
            tolerance=opt.tolerance, max_iterations=opt.max_iterations, cancel_event=cancel_event,
            initialization_profile=opt.initialization_profile, initialization_audit=initial_audit,
            initialization_max_seconds=initializer_deadline-time.monotonic(),
            initialization_max_memory_bytes=opt.max_memory_bytes)
        if initial_audit:
            initialization.append({"component": k+1, "blocks": initial_audit})
        for j in range(len(blocks)):
            load[j].append(w[j]); score[j].append(t[:, j])
        convergence.append({"component": k + 1, "iterations": len(crit), "converged": converged, "objective": crit})
        if not converged:
            raise MultiomicsInputError(f"DIABLO component {k+1} did not converge; increase declared budget or review design.")
        if k + 1 < opt.components:
            blocks = regression_deflation(blocks, t)
    components, loadings, selected, centroids, projections = {}, {}, {}, {}, {}
    for j, v in enumerate(names):
        a = prepared.matrices[v]
        w, t = np.column_stack(load[j]), np.column_stack(score[j])
        p = a.to_numpy().T @ t
        gram = p.T @ w
        if not np.isfinite(gram).all() or np.linalg.matrix_rank(gram) != opt.components or np.linalg.cond(gram) > 1e12:
            raise MultiomicsInputError("Frozen DIABLO component projection is singular/ill-conditioned.")
        projections[v] = w @ np.linalg.solve(gram, np.diag(np.sum(t*t, axis=0)))
        cols = [f"Component{k+1}" for k in range(opt.components)]
        components[v] = pd.DataFrame(t, index=train_ids, columns=cols)
        loadings[v] = pd.DataFrame(w, index=a.columns, columns=cols)
        selected[v] = [list(a.columns[np.abs(w[:, k]) > 0]) for k in range(opt.components)]
        centroids[v] = np.vstack([t[ylabels.to_numpy() == c].mean(axis=0) for c in classes])
        prepared.preprocessing[v]["source_features"] = list(views[v].columns)
    source_profile = opt.initialization_profile == SOURCE_INITIALIZATION_PROFILE
    validation_scope = {"reference": "mixOmics 6.32.0 breast.TCGA mathematical reference, not a liquid-biopsy assay",
        "tested_view_counts": [2, 3], "reference_components": 2, "reference_keepX": 8,
        "reference_convergence_tolerance": 1e-12, "initialization": "unique direction; no implicit or breakdown restart",
        "prediction": "complete paired centroids.dist and non-tied majority; conservative abstention differs for ambiguous native tokens"}
    model = DiabloModel(names, classes, loadings, components, selected, centroids, projections, prepared.preprocessing,
        dict(specs), paired.pairs.loc[train_ids].copy(), full_design, kept, opt,
        {"branch": "complete_paired_single_study_horst_regression", "numerical_validation": "V2_scoped_source_first_expansion_centroids" if source_profile else "V1_legacy_original_distance_conformity_not_established",
         "pairing_audit": paired.audit, "convergence": convergence, "memory_estimate_bytes": estimate,
         "distance": "centroids.dist", "vote": "MajorityVote", "probabilities": False,
         "initialization_profile": opt.initialization_profile,
         "initialization": initialization,
         "source_validation_scope": validation_scope if source_profile else None,
         "pending": (["implicit_restart", "breakdown_expansion", "nonunique_directions", "native_ambiguous_token_voting", "other_reference_settings"] if source_profile else ["complete_route_author_V2"]) +
                    ["missing_block_prediction", "max_dist", "mahalanobis", "weighted_vote", "real_assay_V3"]})
    if opt.prediction_vote == TRAINING_CORRELATION_WEIGHTED_VOTE:
        outcome_scores = np.column_stack(score[-1])
        model.vote_weights, correlations = _training_correlation_weights(components, outcome_scores)
        model.diagnostics.update({
            "vote": "TrainingCorrelationWeightedVote",
            "numerical_validation": "V1_scoped_training_correlation_weighted_vote",
            "weighted_vote_scope": {
                "definition": "mean_signed_matched_component_training_Pearson_correlation",
                "weight_training_pairs": len(train_ids),
                "held_out_labels_used": False,
                "held_out_values_used": False,
                "weights": dict(model.vote_weights),
                "component_correlations": correlations,
                "tie_policy": "unclassified_on_equal_weight_or_any_within_view_tie",
                "validation": "independent_research_V1; not full mixOmics weighted-vote parity",
            },
            "pending": [item for item in model.diagnostics["pending"] if item != "weighted_vote"] +
                       ["weighted_vote_original_reference_parity"],
        })
    return model


def _diablo_worker(connection: Any, payload: dict[str, Any]) -> None:
    try:
        from threadpoolctl import threadpool_limits
        with threadpool_limits(limits=1):
            model = _fit_diablo_local(**payload)
        connection.send({"ok": True, "model": model})
    except BaseException as exc:
        connection.send({"ok": False, "type": type(exc).__name__, "message": str(exc), "audit": getattr(exc, "audit", {})})
    finally:
        connection.close()


def fit_diablo(
    views: Mapping[str, pd.DataFrame], pairing: pd.DataFrame, specs: Mapping[str, ViewSpec],
    labels: pd.Series, *, design: pd.DataFrame | np.ndarray,
    keep_x: Mapping[str, Sequence[int]], options: DiabloOptions | None = None, cancel_event: Any = None,
) -> DiabloModel:
    """Run complete-pair DIABLO in a bounded local CPU process.

    Spawn and one-thread BLAS bound SVD as well as iterative updates. Cancellation
    or elapsed-time expiry terminates and joins the worker; no partial model is
    returned. The original R implementation is never loaded or executed.
    """
    opt = options or DiabloOptions()
    if opt.initialization_profile == SOURCE_INITIALIZATION_PROFILE:
        _source_initialization_budgets(opt.max_seconds, opt.max_memory_bytes)
    if not np.isfinite(opt.max_seconds) or not 0 < opt.max_seconds <= 3600:
        raise MultiomicsInputError("DIABLO CPU time budget must be in (0,3600] seconds.")
    if opt.max_memory_bytes <= 0 or sum(getattr(x, "size", 0) for x in views.values()) * 64 > opt.max_memory_bytes:
        raise MultiomicsInputError("Conservative DIABLO memory estimate exceeds budget before copying.")
    if sum(getattr(x, "size", 0) for x in views.values()) > opt.max_cells:
        raise MultiomicsInputError("DIABLO dense matrix cell budget exceeded before spawning.")
    _check_cancel(cancel_event)
    context = mp.get_context("spawn")
    parent, child = context.Pipe(duplex=False)
    payload = dict(views=dict(views), pairing=pairing, specs=dict(specs), labels=labels,
                   design=design, keep_x=dict(keep_x), options=opt)
    process = context.Process(target=_diablo_worker, args=(child, payload), daemon=True)
    started = time.monotonic()
    try:
        process.start(); child.close()
        while not parent.poll(.05):
            _check_cancel(cancel_event)
            if time.monotonic() - started > opt.max_seconds:
                raise MultiomicsCancelled("DIABLO CPU time budget exceeded; partial model discarded.")
            if not process.is_alive():
                raise RuntimeError(f"DIABLO process exited without a result (exit {process.exitcode}).")
        _check_cancel(cancel_event)
        try:
            result = parent.recv()
        except EOFError as exc:
            raise RuntimeError("DIABLO process closed without a complete result.") from exc
        if not result["ok"]:
            if result["type"] == "MultiomicsInputError":
                raise MultiomicsInputError(result["message"], result["audit"])
            raise RuntimeError(f"DIABLO failed: {result['type']}: {result['message']}")
        return result["model"]
    finally:
        parent.close(); child.close()
        if process.pid is not None:
            process.join(timeout=1)
            if process.is_alive():
                process.terminate(); process.join(timeout=2)
            if process.is_alive():
                process.kill(); process.join(timeout=2)
            process.close()


def predict_diablo(
    model: DiabloModel, views: Mapping[str, pd.DataFrame], pairing: pd.DataFrame,
    specs: Mapping[str, ViewSpec] | None = None, *, cancel_event: Any = None,
) -> DiabloPrediction:
    vote = model.options.prediction_vote
    if vote not in (MAJORITY_VOTE, TRAINING_CORRELATION_WEIGHTED_VOTE):
        raise MultiomicsInputError("Unknown frozen DIABLO prediction vote; no automatic fallback.")
    if vote == TRAINING_CORRELATION_WEIGHTED_VOTE:
        weights = model.vote_weights
        if (set(weights) != set(model.view_names)
                or any(isinstance(value, (bool, np.bool_)) or not isinstance(value, Real)
                       or not np.isfinite(value) or not 0 <= value <= 1 + 1e-12 for value in weights.values())
                or not any(value > 0 for value in weights.values())):
            raise MultiomicsInputError("Frozen DIABLO training weights are missing or invalid; no equal-vote fallback.")
    if set(views) != set(model.view_names) or (specs is not None and dict(specs) != model.specs):
        raise MultiomicsInputError("Prediction views/assay specifications must match the frozen training model.")
    paired = align_paired_views(views, pairing, model.specs, minimum_training_pairs=0,
        max_cells=model.options.max_cells, cancel_event=cancel_event)
    train_patients = set(model.train_pairs.patient_id)
    if any(r.patient_id in train_patients and r.role != "train" for _, r in paired.pairs.iterrows()):
        raise MultiomicsInputError("Prediction cannot relabel a training patient as held out.")
    scores, distances, classes = {}, {}, {}
    for v in model.view_names:
        _check_cancel(cancel_event)
        matrix = paired.matrices[v]
        meta = model.preprocessing[v]
        if set(matrix.columns) != set(meta["source_features"]) or matrix.isna().any().any():
            raise MultiomicsInputError("Prediction requires the same complete feature axis; no missing-view fallback.")
        a = matrix.loc[:, meta["features"]].copy()
        transform = meta["transform"]
        if transform == "log2":
            if (a <= 0).any().any():
                raise MultiomicsInputError("Prediction log2 requires positive values.")
            a = np.log2(a)
        elif transform == "log1p":
            if (a < 0).any().any():
                raise MultiomicsInputError("Prediction log1p requires nonnegative values.")
            a = np.log1p(a)
        a = (a - pd.Series(meta["center"])) / pd.Series(meta["scale"])
        t = a.to_numpy() @ model.score_projection[v]
        columns = list(model.components[v].columns)
        scores[v] = pd.DataFrame(t, index=paired.pairs.index, columns=columns)
        dist = np.cumsum((t[:, None, :] - model.centroids[v][None, :, :])**2, axis=2)
        distances[v] = dist
        predictions = np.empty((len(t), model.options.components), dtype=object)
        for row in range(len(t)):
            for k in range(model.options.components):
                winners = np.flatnonzero(dist[row, :, k] == dist[row, :, k].min())
                predictions[row, k] = model.classes[winners[0]] if len(winners) == 1 else None
        classes[v] = pd.DataFrame(predictions, index=paired.pairs.index, columns=columns)
    majority = pd.DataFrame(None, index=paired.pairs.index, columns=list(model.components[model.view_names[0]].columns), dtype=object)
    weighted = majority.copy() if vote == TRAINING_CORRELATION_WEIGHTED_VOTE else None
    for row in majority.index:
        for col in majority.columns:
            votes = [classes[v].loc[row, col] for v in model.view_names]
            # An unresolved within-view centroid tie never becomes a clinical class.
            if any(v is None for v in votes):
                continue
            counts = {c: votes.count(c) for c in model.classes}
            winners = [c for c in model.classes if counts[c] == max(counts.values())]
            if len(winners) == 1:
                majority.loc[row, col] = winners[0]
            if weighted is not None:
                totals = {c: sum(model.vote_weights[v] for v in model.view_names if classes[v].loc[row, col] == c)
                          for c in model.classes}
                winners = [c for c in model.classes if totals[c] == max(totals.values())]
                if len(winners) == 1:
                    weighted.loc[row, col] = winners[0]
    return DiabloPrediction(scores, distances, classes, majority, paired.audit, paired.pairs.role.copy(), model.classes,
                            weighted_classes=weighted, prediction_vote=vote)


def evaluate_diablo(prediction: DiabloPrediction, labels: pd.Series, *, scope: str = "held_out") -> dict[str, Any]:
    """Explicit confusion/discrimination; ambiguous outcomes count as errors."""
    if scope not in {"held_out", "training_resubstitution"}:
        raise MultiomicsInputError("Evaluation scope must explicitly identify held-out or training resubstitution.")
    combined = prediction.combined_classes
    if not isinstance(labels, pd.Series) or labels.empty or labels.index.has_duplicates or not set(labels.index) <= set(combined.index):
        raise MultiomicsInputError("Evaluation labels require uniquely registered prediction pair IDs.")
    if scope == "held_out" and (prediction.pair_roles.reindex(labels.index) == "train").any():
        raise MultiomicsInputError("Training patients cannot be reported as held-out performance.")
    if labels.isna().any() or any(not isinstance(c, str) or not c.strip() for c in labels):
        raise MultiomicsInputError("Nonempty categorical evaluation labels are required.")
    known = sorted(labels.unique())
    if not set(known) <= set(prediction.model_classes):
        raise MultiomicsInputError("Evaluation contains a class absent from the frozen training model.")
    pred = combined.reindex(labels.index).iloc[:, -1]
    confusion = pd.DataFrame(0, index=known, columns=list(prediction.model_classes) + ["unclassified"], dtype=int)
    for p, truth in labels.items():
        assigned = pred.loc[p]
        if pd.isna(assigned): assigned = "unclassified"
        if assigned not in confusion.columns:
            raise MultiomicsInputError("Evaluation truth classes do not include a predicted class.")
        confusion.loc[truth, assigned] += 1
    error_by_class = {c: float(np.mean(pred.loc[labels == c].to_numpy() != c)) for c in known}
    correct_count = int((pred.to_numpy() == labels.to_numpy()).sum())
    return {"scope": scope, "confusion": confusion, "evaluated_pairs": len(labels),
            "correct_count": correct_count, "accuracy": correct_count / len(labels),
            "balanced_accuracy": 1-float(np.mean(list(error_by_class.values()))), "class_error": error_by_class,
            "unclassified_count": int(pred.isna().sum()), "probabilities": False,
            "classes_with_labels": known, "classes_without_evaluation_labels": sorted(set(prediction.model_classes)-set(known))}


def tune_diablo(
    views: Mapping[str, pd.DataFrame], pairing: pd.DataFrame, specs: Mapping[str, ViewSpec], labels: pd.Series,
    candidates: Sequence[dict[str, Any]], *, folds: int = 3, seed: int = 1,
    max_seconds: float = 600.0, cancel_event: Any = None,
) -> dict[str, Any]:
    """Bounded patient-group CV; every candidate learns preprocessing inside folds.

    No external held-out label is accepted. This explicit CV is not claimed as
    every mixOmics error-rate heuristic or an original complete-route oracle.
    """
    if not candidates or len(candidates) > 64 or not isinstance(folds, int) or not 2 <= folds <= 10:
        raise MultiomicsInputError("Tuning requires 1..64 candidates and 2..10 patient folds.")
    if not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed <= 2**32-1:
        raise MultiomicsInputError("An explicit uint32 tuning seed is required.")
    if not np.isfinite(max_seconds) or not 0 < max_seconds <= 3600:
        raise MultiomicsInputError("Tuning CPU budget must be in (0,3600] seconds.")
    deadline = time.monotonic() + max_seconds
    paired = align_paired_views(views, pairing, specs)
    train = paired.pairs[paired.pairs.role == "train"]
    if set(labels.index) != set(train.index) or labels.index.has_duplicates:
        raise MultiomicsInputError("Tuning labels must contain exactly training pairs.")
    pl = pd.DataFrame({"patient": train.patient_id, "label": labels.reindex(train.index)})
    if (pl.groupby("patient").label.nunique() != 1).any():
        raise MultiomicsInputError("Patient-group CV requires stable categorical patient labels.")
    rng = np.random.default_rng(seed)
    by_fold = [set() for _ in range(folds)]
    patients = pl.drop_duplicates("patient").set_index("patient").label
    for label in sorted(patients.unique()):
        ids = patients.index[patients == label].to_numpy().copy()
        if len(ids) < folds:
            raise MultiomicsInputError("Each class needs at least one independent patient in every fold.")
        rng.shuffle(ids)
        for i, patient in enumerate(ids):
            by_fold[i % folds].add(patient)
    source_train_pairs = set(train.index)
    table = pairing[pairing.pair_id.isin(source_train_pairs)].copy()
    fold_models, candidate_results = [], []
    for index, candidate in enumerate(candidates):
        _check_cancel(cancel_event)
        if set(candidate) != {"design", "keep_x", "options"}:
            raise MultiomicsInputError("Each candidate must supply design, keep_x and explicit DiabloOptions.")
        errors, selected = [], {v: {} for v in views}
        for f, held in enumerate(by_fold):
            _check_cancel(cancel_event)
            remaining = deadline-time.monotonic()
            if remaining <= 0:
                raise MultiomicsCancelled("DIABLO tuning time budget exceeded; partial selection discarded.")
            current = table.copy()
            current.loc[current.patient_id.isin(held), "role"] = "validation"
            fold_views = {v: views[v].loc[current[current.view_id == v].sample_id].copy() for v in views}
            fit_ids = set(current.loc[current.role == "train", "pair_id"])
            fold_options = replace(candidate["options"], max_seconds=min(candidate["options"].max_seconds, remaining))
            m = fit_diablo(fold_views, current, specs, labels.loc[labels.index.isin(fit_ids)],
                design=candidate["design"], keep_x=candidate["keep_x"], options=fold_options, cancel_event=cancel_event)
            prediction = predict_diablo(m, fold_views, current, cancel_event=cancel_event)
            held_ids = train.index[train.patient_id.isin(held)]
            pred = prediction.combined_classes.loc[held_ids].iloc[:, -1]
            truth = labels.reindex(held_ids)
            err = float(np.mean([np.mean(pred.loc[truth == c].to_numpy() != c) for c in sorted(truth.unique())]))
            errors.append(err)
            for v in views:
                for feature in set(sum(m.selected_features[v], [])):
                    selected[v][feature] = selected[v].get(feature, 0) + 1
            fold_models.append({"candidate": index, "fold": f, "train_patients": sorted(set(m.train_pairs.patient_id)),
                "held_patients": sorted(held), "preprocessing_training_pairs": {v: m.preprocessing[v]["training_pairs"] for v in views}})
        candidate_results.append({"candidate": index, "fold_balanced_errors": errors, "mean_balanced_error": float(np.mean(errors)),
            "selection_frequency": {v: {f: n/folds for f, n in counts.items()} for v, counts in selected.items()}})
    best = min(range(len(candidates)), key=lambda i: (candidate_results[i]["mean_balanced_error"], i))
    return {"selected_candidate": best, "results": candidate_results, "fold_audit": fold_models, "seed": seed,
        "scope": "patient_group_training_only_cv", "held_out_test_labels_used": False,
        "warning": "CV selection error is not an external held-out performance estimate."}

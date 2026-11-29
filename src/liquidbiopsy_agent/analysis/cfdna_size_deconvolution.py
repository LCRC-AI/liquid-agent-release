"""CPU Lorentzian size decomposition, ported from the pinned MIT author method.

The author's so-called L2 variant adds a scalar width penalty to every residual;
it is not conventional ridge regression. Component amplitudes are fitted areas,
not tumour fractions or cell-of-origin proportions.

Source: nrlab-CRUK/cfDNA_size_deconvolution, commit
4222ad723fcd4cc8e9f805ae83ce6677931ade66, size_decov.py (Zhou Ze, v2.0).
Copyright (c) 2026 nrlab-CRUK. MIT notice: third_party/cfdna-size-deconvolution/LICENSE.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
from typing import Any, Literal
from uuid import uuid4

import numpy as np
import pandas as pd
from pydantic import Field, model_validator

from liquidbiopsy_agent.methods.contracts import ContractModel, Text
from liquidbiopsy_agent.methods.contracts import ScientificInputMetadata, assess_execution
from liquidbiopsy_agent.methods.upgrade_contracts import SIZE_DECONVOLUTION_CONTRACT

METHOD_ID = "cfdna_size_deconvolution"
UPSTREAM_COMMIT = "4222ad723fcd4cc8e9f805ae83ce6677931ade66"
# This is an evidence declaration, not inferred from successful installation.
VALIDATION_LEVEL = SIZE_DECONVOLUTION_CONTRACT.validation_level
IMPLEMENTATION_VERSION = 2
DEFAULT_CENTERS = (60, 70, 80, 90, 101, 111, 121, 131, 141, 151, 159, 167, 177, 188, 199)
TIED_WIDTHS = {70: 60, 90: 80, 111: 101, 131: 121, 151: 141}


class SizeHistogramManifest(ContractModel):
    version: Literal[1] = 1
    method_id: Literal["cfdna_size_deconvolution"] = METHOD_ID
    table: Text
    molecular_material: Literal["cfDNA"]
    representation: Literal["molecular_fragment_length_histogram"]
    units: Literal["bp"]
    value_kind: Literal["counts", "frequency"]
    bin_width_bp: Literal[1]
    source_kind: Literal["observed_assay", "synthetic_fixture", "author_reference"]
    specimen_type: Text | None = None
    library_strategy: Text | None = None
    reference_build: Text | None = None
    sample_id: Text | None = None
    variant: Literal["ordinary", "constrained", "author_l2"] = "ordinary"
    centers_bp: tuple[int, ...] = Field(default=DEFAULT_CENTERS, min_length=1, max_length=32)
    min_scale_bp: float = Field(default=2, gt=0, le=100)
    max_scale_bp: float = Field(default=8, gt=0, le=100)
    regularization_lambda: float = Field(default=0.00002, ge=0, le=1)
    max_nfev: int = Field(default=20000, ge=50, le=100000)

    @model_validator(mode="after")
    def constraints(self) -> "SizeHistogramManifest":
        if any(center <= 0 or center > 10000 for center in self.centers_bp):
            raise ValueError("Initial peak centers must be positive integer fragment lengths.")
        if len(set(self.centers_bp)) != len(self.centers_bp):
            raise ValueError("Initial peak centers must be unique.")
        if self.min_scale_bp >= self.max_scale_bp:
            raise ValueError("Minimum width must be below maximum width.")
        if self.variant == "author_l2" and any(c >= 177 for c in self.centers_bp) and 167 not in self.centers_bp:
            raise ValueError("The author L2 width tie for centers >=177 requires the 167 bp component.")
        return self


def read_size_manifest(path: str | Path) -> tuple[SizeHistogramManifest, Path]:
    path = Path(path).resolve()
    if path.stat().st_size > 64000:
        raise ValueError("Size-deconvolution manifest exceeds the 64 KB limit.")
    spec = SizeHistogramManifest.model_validate_json(path.read_text(encoding="utf-8"))
    return spec, _resolve_size_table(path.parent, spec)


def _resolve_size_table(parent: Path, spec: SizeHistogramManifest) -> Path:
    parent = parent.resolve()
    raw = spec.table.replace("\\", "/")
    relative = Path(raw)
    if relative.is_absolute() or ".." in relative.parts or ":" in raw:
        raise ValueError("Histogram input must use a relative path inside the manifest's source.")
    table = (parent / relative).resolve()
    if not table.is_relative_to(parent) or not table.is_file() or table.suffix.lower() not in {".tsv", ".csv"}:
        raise ValueError("Histogram input must be an existing CSV or TSV inside its source folder.")
    if table.stat().st_size > 2 * 1024**2:
        raise ValueError("Histogram exceeds the bounded 2 MiB input budget.")
    return table


def _selected_size_declaration(source: Path, selection: str) -> tuple[Path, bytes, SizeHistogramManifest]:
    """Resolve only an explicitly selected declaration in this source, without exposing it to the model."""
    from liquidbiopsy_agent.analysis.ddpcr_task_adapter import MAX_MANIFEST_BYTES, _role_inputs, _safe_path

    root = _safe_path(source)
    if not root.is_dir():
        raise ValueError("Select the dataset folder containing the size declaration and histogram.")
    if selection == "attached_declaration":
        from itertools import islice
        names = list(islice((p.name for p in root.glob("*.method.json") if not p.name.startswith(".")), 2))
        if len(names) != 1:
            raise ValueError("Select one reviewed .method.json by filename from the attached source folder.")
        selection = names[0]
    if (not selection.endswith(".method.json") or selection.startswith(".")
            or Path(selection).name != selection or len(selection) > 255):
        raise ValueError("Select the basename of a reviewed .method.json in the attached source folder.")
    paths, _ = _role_inputs(root, {"declaration": (selection, None, MAX_MANIFEST_BYTES, {".json"})}, MAX_MANIFEST_BYTES)
    declaration = paths["declaration"]
    with declaration.open("rb") as handle:
        payload = handle.read(MAX_MANIFEST_BYTES + 1)
    if len(payload) > MAX_MANIFEST_BYTES:
        raise ValueError("Size-deconvolution declaration exceeds the 64 KB limit.")
    try:
        spec = SizeHistogramManifest.model_validate_json(payload)
    except ValueError:
        raise ValueError("The selected declaration is not a valid cfDNA size histogram contract.") from None
    if "method_id" not in spec.model_fields_set:
        raise ValueError("The selected declaration must explicitly identify cfDNA size deconvolution.")
    _role_inputs(root, {"histogram": (spec.table, None, 2 * 1024**2, {".tsv", ".csv"})}, 2 * 1024**2)
    return declaration, payload, spec


def stage_size_contract(source: str | Path, workspace: str | Path, spec: SizeHistogramManifest | str,
                        *, cancel_event: Any = None) -> dict[str, Any]:
    """Prepare an owned, bounded input snapshot; does not authorize fitting."""
    declaration = None
    if isinstance(spec, str):
        declaration, declared_bytes, spec = _selected_size_declaration(Path(source), spec)
    source, workspace = Path(source).resolve(), Path(workspace).resolve()
    if source.is_file():
        source = source.parent
    table = _resolve_size_table(source, spec)
    x, _ = read_histogram(table, spec)
    payload = table.read_bytes()
    directory = workspace / "method_inputs" / uuid4().hex
    directory.mkdir(parents=True)
    try:
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Method configuration cancelled.")
        target = directory / ("histogram" + table.suffix.lower())
        target.write_bytes(payload)
        staged = spec.model_copy(update={"table": target.name})
        read_histogram(target, staged)
        manifest = directory / "input.method.json"
        if declaration is not None:
            verified_path, verified_bytes, _ = _selected_size_declaration(source, declaration.name)
            if verified_path != declaration or verified_bytes != declared_bytes:
                raise RuntimeError("The selected size declaration changed during staging.")
            provenance = {"source_declaration_sha256": hashlib.sha256(declared_bytes).hexdigest(),
                          "source_histogram_sha256": hashlib.sha256(payload).hexdigest()}
            (directory / "source_provenance.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
        pending = directory / "input.pending.json"
        pending.write_text(staged.model_dump_json(indent=2), encoding="utf-8")
        if table.read_bytes() != payload or (cancel_event is not None and cancel_event.is_set()):
            raise RuntimeError("Source changed or configuration cancelled; no method contract retained.")
        pending.replace(manifest)
        return {"manifest_path": str(manifest), "bins": len(x), "histogram_sha256": hashlib.sha256(payload).hexdigest(),
                "analysis_started": False, "next": "Inspect the workspace and choose an available task; the original histogram is unchanged."}
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise


def read_histogram(table: Path, spec: SizeHistogramManifest) -> tuple[np.ndarray, np.ndarray]:
    data = pd.read_csv(table, sep="\t" if table.suffix.lower() == ".tsv" else ",")
    if set(data.columns) != {"length_bp", "value"}:
        raise ValueError("Histogram requires exactly length_bp and value columns; BAM coverage and fragment centers are not lengths.")
    if not 8 <= len(data) <= 10000:
        raise ValueError("Histogram must contain 8–10000 explicit adjacent 1 bp bins.")
    x = pd.to_numeric(data["length_bp"], errors="raise").to_numpy(dtype=float)
    y = pd.to_numeric(data["value"], errors="raise").to_numpy(dtype=float)
    _validate_histogram(x, y, spec)
    return x, y


def size_execution_readiness(spec: SizeHistogramManifest):
    missing = tuple(name for name in ("lmfit", "scipy", "matplotlib") if find_spec(name) is None)
    return assess_execution(SIZE_DECONVOLUTION_CONTRACT, code_available=True, missing_dependencies=missing,
        metadata=ScientificInputMetadata(molecular_material=spec.molecular_material, representation=spec.representation,
            units=spec.units, value_scale=spec.value_kind), resource_root=Path("."))


def size_task_specs(manifest: str | Path, dataset_root: Path) -> list[dict[str, Any]]:
    path = Path(manifest)
    try:
        spec, table = read_size_manifest(path)
        read_histogram(table, spec)
        identity = hashlib.sha256(json.dumps([str(path.resolve()), spec.model_dump(mode="json"),
            hashlib.sha256(table.read_bytes()).hexdigest(), IMPLEMENTATION_VERSION], sort_keys=True).encode()).hexdigest()[:16]
        readiness = size_execution_readiness(spec)
        missing_inputs = [g.reason for g in readiness.blockers]
        if not path.resolve().is_relative_to(dataset_root.resolve()):
            # The shared completion receipt already requires this ownership
            # binding. Check it before offering a worker an external contract.
            missing_inputs.append(
                "Use configure_size_deconvolution with contract=attached_declaration for a user-selected method in this folder. It validates and snapshots the declaration and histogram locally before planning; fitting requires a separate run."
            )
        return [{"key": f"method_size_{identity}", "title": f"cfDNA Size Deconvolution · {table.name}",
                 "rationale": "Fit the explicitly declared molecular-length histogram with the pinned author's objective. " + SIZE_DECONVOLUTION_CONTRACT.interpretation_limits[0],
                 "command_preview": f"liquid-agent size-deconvolution {path.name} --output <new-run-directory>",
                 "programmatic_api": "liquidbiopsy_agent.analysis.cfdna_size_deconvolution.run_size_deconvolution",
                 "ready": readiness.eligible and not missing_inputs, "missing_inputs": missing_inputs,
                 "parameters": {"manifest_path": str(path.resolve()), "output_dir": str(dataset_root / "analysis" / "methods" / f"size_{identity}_{uuid4().hex[:10]}")},
                 "notes": ["Research-only Lorentzian components; no tumour-fraction or clinical detection claim."]}]
    except (OSError, ValueError) as exc:
        return [{"key": "method_invalid_" + hashlib.sha256(str(path).encode()).hexdigest()[:16],
                 "title": "Review cfDNA Size Input Contract", "rationale": str(exc),
                 "command_preview": "Correct the explicit histogram contract; no analysis has run.",
                 "programmatic_api": "liquidbiopsy_agent.analysis.cfdna_size_deconvolution.read_size_manifest",
                 "ready": False, "missing_inputs": [str(exc)], "parameters": {}, "notes": [path.name]}]


def _validate_histogram(x: np.ndarray, y: np.ndarray, spec: SizeHistogramManifest) -> None:
    if x.ndim != 1 or y.ndim != 1 or x.shape != y.shape or not 8 <= len(x) <= 10000:
        raise ValueError("Histogram requires equal-length one-dimensional arrays with 8–10000 bins.")
    if not np.isfinite(x).all() or not np.isfinite(y).all() or np.any(y < 0) or y.sum() <= 0:
        raise ValueError("Lengths and observations must be finite, nonnegative and have positive total mass.")
    if np.any(x <= 0) or np.any(x != np.floor(x)) or np.any(np.diff(x) != 1):
        raise ValueError("Length bins must be positive, increasing, adjacent integers with declared width 1 bp.")
    if spec.value_kind == "counts" and np.any(y != np.floor(y)):
        raise ValueError("Declared fragment counts must be integer observations, not normalized densities.")
    if min(spec.centers_bp) < x[0] or max(spec.centers_bp) > x[-1]:
        raise ValueError("All initial peak centers must lie within the observed histogram range.")
    if len(x) <= 3 * len(spec.centers_bp):
        raise ValueError("Too few bins for the declared component model.")


@dataclass(frozen=True)
class SizeFit:
    components: tuple[dict[str, Any], ...]
    observed_percent: np.ndarray
    fitted_percent: np.ndarray
    residual: np.ndarray
    component_curves: np.ndarray
    objective_offset: float
    diagnostics: dict[str, Any]
    warnings: tuple[str, ...]


def fit_size_histogram(x: np.ndarray, y: np.ndarray, spec: SizeHistogramManifest,
                       *, cancel_event: Any = None, progress_callback: Any = None) -> SizeFit:
    """Fit the pinned author's objective with the declared measurement semantics."""
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    _validate_histogram(x, y, spec)
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Size deconvolution cancelled; no completed output was published.")
    from lmfit import Minimizer, Parameters, models
    from lmfit.lineshapes import lorentzian

    centers = sorted(spec.centers_bp)
    observed = y / y.sum() * 100
    def iteration(params, iteration, residual, *args, **kwargs):
        if cancel_event is not None and cancel_event.is_set():
            return True
        if progress_callback and iteration >= 0 and iteration % 100 == 0:
            progress_callback({"stage": "size_deconvolution", "message": f"Fitting {spec.variant} size model: {iteration} evaluations"})
        return False
    def linked_width(center: int) -> int | None:
        if spec.variant == "ordinary":
            return None
        parent = TIED_WIDTHS.get(center)
        if parent in centers:
            return parent
        if spec.variant == "author_l2" and center >= 177:
            return 167
        return None

    if spec.variant == "author_l2":
        params = Parameters()
        for center in centers:
            prefix = f"peak{center}_"
            params.add(prefix + "amplitude", min=0.01)
            params.add(prefix + "center", value=center, min=center - 3, max=center + 3)
            parent = linked_width(center)
            if parent is not None:
                params.add(prefix + "sigma", expr=f"peak{parent}_sigma")
            else:
                params.add(prefix + "sigma", min=spec.min_scale_bp, max=spec.max_scale_bp)
        def objective(pars, sizes, measured):
            prediction = sum(lorentzian(sizes, pars[f"peak{c}_amplitude"], pars[f"peak{c}_center"], pars[f"peak{c}_sigma"]) for c in centers)
            independent = [pars[f"peak{c}_sigma"].value for c in centers if not pars[f"peak{c}_sigma"].expr]
            return prediction - measured + spec.regularization_lambda * np.sum(independent)**2
        result = Minimizer(objective, params, fcn_args=(x, observed), iter_cb=iteration).least_squares(max_nfev=spec.max_nfev)
    else:
        model = params = None
        for center in centers:
            component = models.LorentzianModel(prefix=f"peak{center}_")
            component.set_param_hint("center", value=center)
            component.set_param_hint("amplitude", min=0)
            parent = linked_width(center)
            if parent is None:
                component.set_param_hint("sigma", max=spec.max_scale_bp)
            else:
                component.set_param_hint("sigma", expr=f"peak{parent}_sigma")
            current = component.make_params()
            if model is None:
                model, params = component, current
            else:
                model = model + component
                params.update(current)
        result = model.fit(observed, params, x=x, iter_cb=iteration, max_nfev=spec.max_nfev)
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Size deconvolution cancelled; no completed output was published.")
    if not result.success or getattr(result, "aborted", False):
        raise ValueError("Size fit did not converge within the declared evaluation budget; no completed analysis was published.")
    params = result.params
    curves = np.asarray([lorentzian(x, params[f"peak{c}_amplitude"], params[f"peak{c}_center"], params[f"peak{c}_sigma"]) for c in centers])
    prediction = curves.sum(axis=0)
    if not np.isfinite(prediction).all():
        raise ValueError("Size fit produced non-finite predictions.")
    components = []
    def finite_stderr(name: str):
        value = params[name].stderr
        return float(value) if value is not None and np.isfinite(value) else None
    for center in centers:
        prefix = f"peak{center}_"
        components.append({"initial_center_bp": center, "center_bp": params[prefix + "center"].value,
                           "sigma_bp": params[prefix + "sigma"].value, "fwhm_bp": 2 * params[prefix + "sigma"].value,
                           "amplitude_area": params[prefix + "amplitude"].value,
                           "center_stderr_bp": finite_stderr(prefix + "center"),
                           "sigma_stderr_bp": finite_stderr(prefix + "sigma"),
                           "amplitude_stderr": finite_stderr(prefix + "amplitude"),
                           "width_tied_to_initial_bp": linked_width(center)})
    offset = 0.0
    if spec.variant == "author_l2":
        independent = [params[f"peak{c}_sigma"].value for c in centers if not params[f"peak{c}_sigma"].expr]
        offset = float(spec.regularization_lambda * np.sum(independent)**2)
    notices = ["Fitted component areas are not tumour fractions, percentages of patients, or cell proportions.",
               "Parameter standard errors describe local covariance of this model; they are not validated clinical confidence intervals.",
               "Frequencies are normalized within the supplied length range; fitted component areas are not whole-sample fragment fractions."]
    covariance_available = result.covar is not None and bool(np.isfinite(result.covar).all())
    if not covariance_available:
        notices.append("The optimizer did not estimate parameter covariance; uncertainty is unavailable.")
    at_bounds = []
    for name, parameter in params.items():
        if not parameter.vary or parameter.expr:
            continue
        for side, boundary in (("min", parameter.min), ("max", parameter.max)):
            if np.isfinite(boundary) and abs(parameter.value - boundary) <= 1e-6 * max(1, abs(boundary)):
                at_bounds.append({"parameter": name, "bound": side, "value": float(parameter.value)})
    high_correlations = []
    if covariance_available:
        for name in result.var_names:
            for other, value in (params[name].correl or {}).items():
                if name < other and np.isfinite(value) and abs(value) >= .95:
                    high_correlations.append({"parameters": [name, other], "correlation": float(value)})
        high_correlations.sort(key=lambda row: abs(row["correlation"]), reverse=True)
    if at_bounds:
        notices.append("Some varying parameters reached a model bound; local covariance can understate uncertainty.")
    if high_correlations:
        notices.append("Some fitted parameters have absolute local correlation >=0.95; overlapping components may be weakly identifiable. Curve agreement alone does not establish unique biological components.")
    if spec.variant == "author_l2":
        notices.append("The author L2 variant shifts every residual by lambda times squared sum of independent widths; this is not conventional ridge regularization.")
    if spec.source_kind != "observed_assay":
        notices.append(f"Input is declared {spec.source_kind}; this run does not establish real-assay or clinical performance.")
    diagnostics = {"success": True, "nfev": int(result.nfev), "chi_square_objective": float(result.chisqr),
                   "aic": float(result.aic), "bic": float(result.bic), "unpenalized_rmse_percent": float(np.sqrt(np.mean((prediction - observed)**2))),
                   "covariance_available": covariance_available, "convergence_message": str(result.message),
                   "parameters_at_bounds": at_bounds, "high_local_correlation_count": len(high_correlations),
                   "highest_local_correlations": high_correlations[:10], "correlation_warning_threshold": .95,
                   "observed_length_range_bp": [int(x[0]), int(x[-1])]}
    return SizeFit(tuple(components), observed, prediction, observed - prediction, curves, offset, diagnostics, tuple(notices))


def run_size_deconvolution(manifest_path: str | Path, output_dir: str | Path, *,
                           cancel_event: Any = None, progress_callback: Any = None) -> dict[str, Any]:
    """Publish a new immutable research run, using the existing task lifecycle."""
    def check():
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Size deconvolution cancelled; no completed output was published.")
    check()
    out = Path(output_dir).resolve()
    if out.exists():
        raise ValueError("Output directory already exists; select a new run to preserve result history.")
    spec, table = read_size_manifest(manifest_path)
    readiness = size_execution_readiness(spec)
    if not readiness.eligible:
        raise ValueError("Size deconvolution is not ready: " + "; ".join(g.reason for g in readiness.blockers))
    manifest_bytes = Path(manifest_path).read_bytes()
    table_bytes = table.read_bytes()
    x, y = read_histogram(table, spec)
    fit = fit_size_histogram(x, y, spec, cancel_event=cancel_event, progress_callback=progress_callback)
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = out.parent / f".partial-{uuid4().hex}"
    staging.mkdir()
    try:
        pd.DataFrame(fit.components).to_csv(staging / "components.csv", index=False)
        curves = pd.DataFrame({"length_bp": x, "observed_percent": fit.observed_percent,
                               "fitted_percent": fit.fitted_percent, "residual_percent": fit.residual})
        for row, curve in zip(fit.components, fit.component_curves):
            curves[f"component_{row['initial_center_bp']}_percent"] = curve
        curves.to_csv(staging / "curves.csv", index=False)
        from liquidbiopsy_agent.visualization.figure_export import save_figure
        from liquidbiopsy_agent.visualization.figure_style import PALETTE, PRIMARY, plot_context, style_axes
        with plot_context():
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            fig, axes = plt.subplots(2, 1, figsize=(10, 7), sharex=True, height_ratios=(3, 1))
            axes[0].plot(x, fit.observed_percent, color="#32424b", label="Observed")
            axes[0].plot(x, fit.fitted_percent, color=PRIMARY, linestyle="--", label="Fitted model")
            for index, curve in enumerate(fit.component_curves):
                axes[0].plot(x, curve, linewidth=.8, alpha=.65, color=PALETTE[index % len(PALETTE)], linestyle=":")
            axes[0].set(ylabel="Frequency per 1 bp bin (%)", title=f"cfDNA size decomposition · {spec.variant}")
            axes[0].legend()
            axes[1].plot(x, fit.residual, color=PRIMARY)
            axes[1].axhline(0, color="#999999", linewidth=.7)
            axes[1].set(xlabel="Molecular fragment length (bp)", ylabel="Residual (%)")
            for axis in axes: style_axes(axis, grid="y")
            fig.tight_layout()
            save_figure(fig, staging / "size_fit.png", dpi=160)
            plt.close(fig)
        hashes = {"manifest": hashlib.sha256(manifest_bytes).hexdigest(), "histogram": hashlib.sha256(table_bytes).hexdigest()}
        summary = {"method_id": METHOD_ID, "implementation_kind": "port", "validation_level": VALIDATION_LEVEL,
                   "implementation_revision": IMPLEMENTATION_VERSION,
                   "upstream_commit": UPSTREAM_COMMIT, "scope": "1 bp molecular-fragment length histograms; CPU Lorentzian fits only",
                   "parameters": spec.model_dump(mode="json"), "input_hashes": hashes,
                   "device": "cpu", "randomness": "Deterministic lmfit initialization; no bootstrap or patient classifier.",
                   "packages": {p: version(p) for p in ("numpy", "scipy", "lmfit", "pandas", "matplotlib")},
                   "diagnostics": fit.diagnostics, "objective_offset": fit.objective_offset, "warnings": list(fit.warnings),
                   "generated_at_utc": datetime.now(timezone.utc).isoformat()}
        (staging / "summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        lines = ["# cfDNA Size Deconvolution", "", f"Research scope: **{VALIDATION_LEVEL}**, Python port, CPU, {spec.variant}.", "",
                 f"Fitted {len(fit.components)} components across {len(x)} adjacent 1 bp bins. Unpenalized RMSE: {fit.diagnostics['unpenalized_rmse_percent']:.5g} percentage points.", "",
                 "![Observed histogram, fitted components and residuals](size_fit.png)", "",
                 "## Measurements", "", "| Initial center (bp) | Fitted center (bp) | Sigma (bp) | Fitted area |",
                 "| ---: | ---: | ---: | ---: |"]
        for row in fit.components:
            lines.append(f"| {row['initial_center_bp']} | {row['center_bp']:.3f} | {row['sigma_bp']:.3f} | {row['amplitude_area']:.4g} |")
        lines += ["", "Full component parameters, local covariance standard errors and binwise residuals are in components.csv and curves.csv.", "",
                  "## Interpretation limits", "", *[f"- {notice}" for notice in fit.warnings], "",
                  "Specimen, library and reference metadata remain as declared; unknown values are not inferred from filenames.", "",
                  "This fit does not measure DELFI-TF, establish early cancer detection, or diagnose or exclude MRD.", "",
                  f"Method provenance: author commit `{UPSTREAM_COMMIT}`; parameters, input SHA256 values and package versions are in summary.json.", ""]
        (staging / "report.md").write_text("\n".join(lines), encoding="utf-8")
        check()
        if table.read_bytes() != table_bytes or Path(manifest_path).read_bytes() != manifest_bytes:
            raise ValueError("Inputs changed during fitting; no completed analysis was published.")
        (staging / ".complete.json").write_text(json.dumps({"engine": METHOD_ID, "version": 1, "input_hashes": hashes}), encoding="utf-8")
        from .publication import publish_new_directory
        publish_new_directory(staging, out, check)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {"output_dir": str(out), "report_path": str(out / "report.md"),
            "findings": [f"Fitted {len(fit.components)} Lorentzian size components; RMSE {fit.diagnostics['unpenalized_rmse_percent']:.5g} percentage points."],
            "limitations": list(fit.warnings), "validation_level": VALIDATION_LEVEL,
            "generated_files": [str(p) for p in sorted(out.iterdir()) if not p.name.startswith(".")]}

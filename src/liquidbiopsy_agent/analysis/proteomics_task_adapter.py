"""Owned, bounded task wrapper for the evidence-scoped Python proteomics subset.

This is feature-level statistics, not an upstream peptide search or a complete
MSstats replacement. Missingness and independent/paired/categorical time-course
designs must be selected explicitly; they are never silently simplified.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from importlib.util import find_spec
import json
import math
from pathlib import Path
import shutil
import time
from typing import Any, Literal
from uuid import uuid4

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator
from liquidbiopsy_agent.methods.contracts import ScientificInputMetadata, assess_execution
from liquidbiopsy_agent.methods.upgrade_contracts import PROTEOMICS_STATISTICS_CONTRACT
from .publication import remove_generated_tree

METHOD_ID = "proteomics_feature_statistics"
ADAPTER_VERSION = 4


class ProteomicsContractError(ValueError):
    """An allowlisted input-contract diagnostic without scientific identities."""

    code = "contrast_condition_coverage_mismatch"

    def __init__(self, *, condition_count: int, contrast_count: int, mismatch_count: int):
        super().__init__(
            "Every named contrast must explicitly map every measured Condition exactly once. "
            "Include zero weights for uninvolved conditions; correct the declared contrast "
            "without changing the scientific design. No analysis was started.")
        self.safe_details = {
            "declared_condition_count": condition_count,
            "contrast_count": contrast_count,
            "mismatched_contrast_count": mismatch_count,
        }


def _scoped_method_correspondence(implementation_revision: int) -> dict[str, Any]:
    """Reference evidence belongs to fixed implementation scopes, not new assays."""
    return {
        "level": "V2_scoped",
        "reference_implementation_revision": 4,
        "applies_to_current_revision": implementation_revision == 4,
        "default_pipeline_cases_passed": 8,
        "sharper_original_model_cases_passed": 2,
        "default_paired_time_strict_pq_passed": False,
        "submitted_input_reference_compared": False,
        "unequal_technical_repeats_reference_compared": False,
        "clinical_validation": False,
        "reference_closure": "MSstats_4.0.1_MSstatsConvert_1.2.2_current_supporting_dependencies",
        "refined_model_controls": "same_original_model_nloptwrap_ftol_abs_1e-12_xtol_abs_1e-12_maxeval_100000",
        "scopes": [
            "median_normalization", "tukey_median_polish", "gaussian_left_censored_aft",
            "derived_maxquant_conversion", "derived_spectronaut_conversion",
            "independent_no_technical_repeats", "independent_balanced_technical_repeats",
            "controlled_mixture_group_lm", "single_feature", "paired_no_technical_repeats",
            "paired_balanced_technical_repeats_refined_solver",
            "categorical_time_balanced_technical_repeats_refined_solver",
            "full_named_contrasts_BH",
        ],
    }


class ProteomicsStatisticsManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1] = 1
    method_id: Literal["proteomics_feature_statistics"] = "proteomics_feature_statistics"
    assay: Literal["plasma-proteomics"] = "plasma-proteomics"
    specimen_type: Literal["plasma", "serum"]
    molecular_material: Literal["proteins"] = "proteins"
    representation: Literal["feature_quantification_table"] = "feature_quantification_table"
    value_scale: Literal["linear_intensity"] = "linear_intensity"
    units: Literal["relative_instrument_intensity"] = "relative_instrument_intensity"
    assay_protocol: str = Field(min_length=1, max_length=300)
    profile: Literal["dda_maxquant", "dia_spectronaut", "dia_openswath"]
    input_format: Literal["canonical", "maxquant", "spectronaut", "openswath"]
    files: dict[str, str] = Field(min_length=1, max_length=3, description=(
        "Exact file-role keys by input_format: canonical requires {features: file}; "
        "maxquant requires {evidence: file, protein_groups: file, annotation: file}; "
        "spectronaut and openswath require {export: file, annotation: file}. OpenSWATH uses "
        "the native semicolon-delimited transition IDs/areas with exact physical-filename annotation. Use returned local: "
        "handles or relative source filenames as values, not as role keys. "
        "For example, input_format=canonical uses files={features: local:<handle>}, "
        "never files={canonical: ...}. Do not infer scientific declarations."))
    input_sha256: dict[str, str] = Field(default_factory=dict, max_length=3)
    normalization: Literal["equalizeMedians", "none"] = "equalizeMedians"
    design: Literal["independent", "paired", "time_course"] = "independent"
    missing_policy: Literal["complete_only", "censored_aft", "observed_only"] = "complete_only"
    sample_scope: Literal["biological_research", "controlled_mixture_validation"] = "biological_research"
    censored_symbol: Literal["NA", "0"] = "NA"
    max_censor_quantile: float | None = Field(default=0.999, gt=0.75, le=1)
    time_unit: str | None = Field(default=None, min_length=1, max_length=60)
    contrasts: dict[str, dict[str, float]] = Field(min_length=1, max_length=8, description=(
        "Each named contrast must include every measured Condition exactly once, including "
        "explicit 0.0 weights for uninvolved conditions. Weights must be finite, nonzero as a "
        "vector and sum to zero. Preserve the requested scientific contrast; never drop conditions."))
    confidence_level: float = Field(default=0.95, gt=0, lt=1)
    synthetic: bool = False
    max_total_bytes: int = Field(default=50 * 1024**2, gt=0, le=50 * 1024**2)
    max_input_rows: int = Field(default=250_000, gt=0, le=250_000)
    max_wall_seconds: float = Field(default=120.0, gt=0, le=600)

    @model_validator(mode="after")
    def consistent_inputs(self):
        required = {"canonical": {"features"}, "maxquant": {"evidence", "protein_groups", "annotation"},
                    "spectronaut": {"export", "annotation"}, "openswath": {"export", "annotation"}}[self.input_format]
        if set(self.files) != required:
            raise ValueError("The selected input format requires exactly: " + ", ".join(sorted(required)))
        if self.input_format == "maxquant" and self.profile != "dda_maxquant":
            raise ValueError("MaxQuant conversion requires the declared DDA profile.")
        if self.input_format == "spectronaut" and self.profile != "dia_spectronaut":
            raise ValueError("Spectronaut conversion requires the declared DIA profile.")
        if self.input_format == "openswath" and self.profile != "dia_openswath":
            raise ValueError("OpenSWATH conversion requires its own transition-ID DIA profile.")
        if self.input_sha256 and set(self.input_sha256) != required:
            raise ValueError("Expected input hashes must cover every declared file.")
        if any(len(h) != 64 or any(c not in "0123456789abcdef" for c in h) for h in self.input_sha256.values()):
            raise ValueError("Input hashes must be lowercase SHA256 values.")
        if not math.isfinite(self.max_wall_seconds) or not math.isfinite(self.confidence_level):
            raise ValueError("Resource bounds and confidence level must be finite.")
        if self.design == "time_course" and (not self.time_unit or not self.time_unit.strip()):
            raise ValueError("Categorical time-course analysis requires an explicit time unit.")
        if self.design != "time_course" and self.time_unit is not None:
            raise ValueError("Time units apply only to the explicitly selected time-course branch.")
        if self.sample_scope == "controlled_mixture_validation" and self.design != "independent":
            raise ValueError("Controlled-mixture technical validation is an independent injection design.")
        for name, contrast in self.contrasts.items():
            if not name.strip() or len(name) > 80 or any(c in name for c in "|\n\r") or not 2 <= len(contrast) <= 8:
                raise ValueError("Each contrast needs a safe explicit label and two to eight declared conditions.")
            if any(not group.strip() or len(group) > 100 or not math.isfinite(weight) for group, weight in contrast.items()):
                raise ValueError("Contrast condition identities and weights must be explicit and finite.")
        return self


def _cancel(event: Any = None) -> None:
    if event is not None and event.is_set():
        raise RuntimeError("Proteomics statistics cancelled; no completed output was published.")


def _hash(path: Path, event: Any = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024**2), b""):
            _cancel(event)
            digest.update(chunk)
    return digest.hexdigest()


def _inputs(root: Path, spec: ProteomicsStatisticsManifest) -> dict[str, Path]:
    found, total = {}, 0
    for name, relative in spec.files.items():
        value = Path(relative)
        if value.is_absolute() or ".." in value.parts or ":" in relative or "\\" in relative:
            raise ValueError("Proteomics file paths must be relative within the attached source.")
        path = (root / value).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in {".csv", ".tsv", ".txt"}:
            raise ValueError("Inputs must be existing bounded CSV/TSV/TXT tables inside the source.")
        total += path.stat().st_size
        if path.stat().st_size <= 0 or total > spec.max_total_bytes:
            raise ValueError("Proteomics inputs are empty or exceed the declared byte budget.")
        found[name] = path
    if len(set(found.values())) != len(found):
        raise ValueError("Different proteomics input roles cannot alias one file.")
    return found


def read_proteomics_manifest(path: str | Path):
    path = Path(path).resolve()
    if path.stat().st_size > 64000:
        raise ValueError("Proteomics method contract exceeds the 64 KB limit.")
    spec = ProteomicsStatisticsManifest.model_validate_json(path.read_text(encoding="utf-8"))
    return spec, _inputs(path.parent, spec)


def stage_proteomics_contract(source: str | Path, workspace: str | Path,
                              spec: ProteomicsStatisticsManifest, *, cancel_event: Any = None):
    source, workspace = Path(source).resolve(), Path(workspace).resolve()
    if source.is_file():
        source = source.parent
    inputs = _inputs(source, spec)
    hashes = {k: _hash(p, cancel_event) for k, p in inputs.items()}
    if spec.input_sha256 and hashes != spec.input_sha256:
        raise ValueError("Proteomics input hashes differ from the supplied expected hashes.")
    _cancel(cancel_event)
    _preflight_design(spec, inputs)
    _cancel(cancel_event)
    workspace.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(workspace).free < sum(p.stat().st_size for p in inputs.values()) + 100 * 1024**2:
        raise ValueError("Insufficient free space for the owned proteomics snapshot.")
    root = workspace / "method_inputs" / uuid4().hex
    root.mkdir(parents=True)
    try:
        files = {}
        for name, path in inputs.items():
            target = root / (name + path.suffix)
            with path.open("rb") as src, target.open("xb") as dst:
                for chunk in iter(lambda: src.read(1024**2), b""):
                    _cancel(cancel_event)
                    dst.write(chunk)
            if _hash(target, cancel_event) != hashes[name]:
                raise ValueError("Proteomics input changed while creating the snapshot.")
            files[name] = target.name
        staged = ProteomicsStatisticsManifest.model_validate({**spec.model_dump(), "files": files, "input_sha256": hashes})
        manifest = root / "input.method.json"
        manifest.write_text(staged.model_dump_json(indent=2), encoding="utf-8")
        if any(_hash(path, cancel_event) != hashes[name] for name, path in inputs.items()):
            raise ValueError("Proteomics source changed during configuration.")
        _cancel(cancel_event)
        return {"manifest_path": str(manifest), "input_sha256": hashes, "analysis_started": False,
                "validation_level": "V1", "next": "Inspect the workspace; execution validates feature identities, design and missingness. No analysis is authorized by configuration."}
    except BaseException:
        remove_generated_tree(root)
        raise


def _read_table(path: Path, row_limit: int) -> pd.DataFrame:
    # Explicit extension; do not sniff/guess a scientific representation.
    sep = "," if path.suffix.lower() == ".csv" else "\t"
    # pandas mangle of duplicate headers would otherwise disguise identity loss.
    import csv
    with path.open(newline="", encoding="utf-8-sig") as stream:
        headers = next(csv.reader(stream, delimiter=sep))
    if len(headers) != len(set(headers)):
        raise ValueError("Proteomics table has duplicate column headers.")
    identities = {"Run", "Condition", "BioReplicate", "ProteinName", "PeptideSequence", "Raw file",
                  "R.FileName", "R.Condition", "R.Replicate", "PairID", "filename", "FullPeptideName",
                  "aggr_Fragment_Annotation", "aggr_Peak_Area"}
    table = pd.read_csv(path, sep=sep, nrows=row_limit + 1, dtype={name: str for name in headers if name in identities})
    if table.empty or len(table) > row_limit or len(table.columns) > 100:
        raise ValueError("Proteomics table is empty or exceeds the row/column budget.")
    return table


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (tuple, list, np.ndarray)):
        return [_json_safe(v) for v in value]
    if isinstance(value, np.generic):
        return _json_safe(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _options(spec: ProteomicsStatisticsManifest):
    from .proteomics_feature_statistics import ProteomicsStatisticsOptions
    return ProteomicsStatisticsOptions(profile=spec.profile, normalization=spec.normalization,
        confidence_level=spec.confidence_level, design=spec.design, missing_policy=spec.missing_policy,
        sample_scope=spec.sample_scope, censored_symbol=spec.censored_symbol,
        max_censor_quantile=spec.max_censor_quantile, time_unit=spec.time_unit,
        max_model_runs=64, max_design_cells=2_000_000)


def _preflight_design(spec: ProteomicsStatisticsManifest, inputs: dict[str, Path]) -> None:
    """Validate actual declarations/tables without normalization or model fit."""
    from .proteomics_feature_statistics import (
        _validate_feature_table, _validate_annotation, _contrasts, convert_maxquant, convert_spectronaut, convert_openswath,
    )
    options = _options(spec)
    tables = {k: _read_table(p, spec.max_input_rows) for k, p in inputs.items()}
    if spec.input_format == "maxquant":
        table = convert_maxquant(tables["evidence"], tables["protein_groups"], tables["annotation"]).table
    elif spec.input_format == "spectronaut":
        table = convert_spectronaut(tables["export"], tables["annotation"]).table
    elif spec.input_format == "openswath":
        table = convert_openswath(tables["export"], tables["annotation"]).table
    else:
        table = tables["features"]
    features = _validate_feature_table(table, options)
    annotation, _, _ = _validate_annotation(features, options)
    groups = sorted(annotation["Condition"].unique())
    mismatches = sum(set(weights) != set(groups) for weights in spec.contrasts.values())
    if mismatches:
        raise ProteomicsContractError(condition_count=len(groups),
            contrast_count=len(spec.contrasts), mismatch_count=mismatches)
    _contrasts(spec.contrasts, groups)
    runs = len(annotation)
    if runs > 64 or features.ProteinName.nunique() > 5000:
        raise ValueError("Proteomics design exceeds the bounded 64-run/5,000-protein subset.")
    expected = int(features.groupby("ProteinName").FeatureIdentity.nunique().sum()) * runs
    if expected > 2_000_000:
        raise ValueError("Proteomics balancing exceeds the two-million-cell product budget.")
    if spec.missing_policy == "complete_only" and (len(features) != expected or features.Intensity.isna().any() or features.Intensity.le(1).any()):
        raise ValueError("Missing/zero/incomplete measurements require an explicitly selected observed-only or censored-AFT branch.")


def run_proteomics_statistics(manifest_path: str | Path, output_dir: str | Path, *,
                              cancel_event: Any = None, progress_callback: Any = None):
    from .proteomics_feature_statistics import (
        IMPLEMENTATION_VERSION, MSSTATS_COMMIT, CONVERTER_COMMIT, CANONICAL_COLUMNS,
        ProteomicsStatisticsOptions, analyze_feature_table, convert_maxquant, convert_spectronaut, convert_openswath,
    )
    started = time.monotonic()
    class Budget:
        def is_set(self):
            _cancel(cancel_event)
            if time.monotonic() - started > spec.max_wall_seconds:
                raise RuntimeError("Proteomics wall-time budget exceeded; no completed output was published.")
            return False
    _cancel(cancel_event)
    out = Path(output_dir).resolve()
    if out.exists():
        raise ValueError("Select a new output directory to preserve result history.")
    spec, inputs = read_proteomics_manifest(manifest_path)
    manifest_path = Path(manifest_path).resolve()
    if out.is_relative_to(manifest_path.parent):
        raise ValueError("Proteomics output must be outside the read-only input source.")
    manifest_hash = _hash(manifest_path, cancel_event)
    hashes = {k: _hash(p, cancel_event) for k, p in inputs.items()}
    if spec.input_sha256 and hashes != spec.input_sha256:
        raise ValueError("Proteomics input hashes changed; cached results cannot be reused.")
    budget = Budget()
    tables = {k: _read_table(p, spec.max_input_rows) for k, p in inputs.items()}
    _cancel(budget)
    converted = None
    if spec.input_format == "maxquant":
        converted = convert_maxquant(tables["evidence"], tables["protein_groups"], tables["annotation"])
    elif spec.input_format == "spectronaut":
        converted = convert_spectronaut(tables["export"], tables["annotation"])
    elif spec.input_format == "openswath":
        converted = convert_openswath(tables["export"], tables["annotation"])
    features = converted.table if converted is not None else tables["features"]
    if not set(CANONICAL_COLUMNS).issubset(features.columns):
        raise ValueError("Canonical proteomics input is missing required feature, run, subject, condition or intensity columns.")
    if features["Run"].nunique() > 64 or features["ProteinName"].nunique() > 5000:
        raise ValueError("Proteomics design exceeds the bounded 64-run/5,000-protein subset.")
    if progress_callback:
        progress_callback({"stage": "proteomics_statistics", "message": "Validating the explicitly declared feature-level design and estimating named contrasts."})
    options = _options(spec)
    result = analyze_feature_table(features, spec.contrasts, options, cancel_event=budget,
        progress_callback=progress_callback, timeout_seconds=max(.001, spec.max_wall_seconds-(time.monotonic()-started)))
    _cancel(budget)
    out.parent.mkdir(parents=True, exist_ok=True)
    stage = out.parent / (".partial-" + uuid4().hex)
    stage.mkdir()
    try:
        result.normalized_features.to_csv(stage / "normalized_features.csv", index=False)
        result.protein_summaries.to_csv(stage / "protein_summaries.csv", index=False)
        pd.DataFrame(result.diagnostics["feature_qc"]).to_csv(stage / "feature_availability_qc.csv", index=False)
        result.contrasts.to_csv(stage / "contrasts.csv", index=False)
        (stage / "model_fits.json").write_text(json.dumps(_json_safe(result.model_fits), indent=2, allow_nan=False) + "\n")
        runs = list(result.normalized_features["Run"].drop_duplicates())
        mapping = pd.DataFrame({"display_label": [f"Run {i + 1}" for i in range(len(runs))], "Run": runs})
        mapping.to_csv(stage / "plot_run_mapping.csv", index=False)
        from liquidbiopsy_agent.visualization.figure_export import save_figure
        from liquidbiopsy_agent.visualization.figure_style import PRIMARY, plot_context, style_axes
        with plot_context():
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            fig, ax = plt.subplots(figsize=(max(9, len(runs) * 0.2), 4.8), layout="constrained")
            distributions = [values[np.isfinite(values)] for run in runs
                for values in [result.normalized_features.loc[result.normalized_features["Run"] == run, "ABUNDANCE"].to_numpy()]]
            ax.boxplot(distributions, tick_labels=mapping["display_label"], showfliers=False, patch_artist=True,
                       boxprops={"facecolor": PRIMARY, "edgecolor": PRIMARY, "alpha": .25},
                       medianprops={"color": "#263746", "linewidth": 1.2},
                       whiskerprops={"color": PRIMARY}, capprops={"color": PRIMARY})
            ax.tick_params(axis="x", rotation=60 if len(runs) > 12 else 0)
            ax.set(title="Feature log2-intensity after declared normalization", xlabel="Injection (full identities in plot_run_mapping.csv)", ylabel="Normalized log2 intensity")
            style_axes(ax, grid="y")
            save_figure(fig, stage / "feature_qc.png", dpi=140)
            plt.close(fig)
        limits = ["This submitted assay remains V1; it was not independently compared with an original-version reference, and real-plasma/clinical validation is not established.",
                  "Implementation revision 4 has scoped V2 method correspondence: eight cases pass the fixed original default pipeline and two balanced paired/time-course cases pass the same original models with separately declared sharper solver controls in the current dependency closure.",
                  "Default paired/time-course strict p/q comparison failures remain recorded. Unequal technical-repeat designs have no original full-stage reference; whole-condition missingness retains conservative NA withholding rather than the source infinite-effect/zero-adjusted-p policy.",
                  "Only the explicitly selected missingness/design/scope branch was run; categorical time-course effects are not continuous time slopes.",
                  "No upstream spectrum search, peptide identification, contamination correction or clinical prediction was performed.",
                  "Multiple-testing adjustment is within each explicitly named contrast across measured proteins; this is not independent validation.",
                  "Input bytes/rows, design cells, runs/proteins and wall time are bounded; no portable hard RSS memory limit is claimed."]
        if spec.sample_scope == "controlled_mixture_validation":
            limits.append("Controlled-mixture scope estimates technical injection differences only; it cannot support biological population inference.")
        if spec.profile == "dia_openswath":
            limits.append("OpenSWATH transition-ID conversion is a new V1 subset, outside the listed original-version converter comparisons. It uses aggr_Peak_Area with fixed target-only m_score <= 0.01, preserves source transition IDs with unknown product charge as NA, and retains score-filtered/missing cells as NA instead of the source na_to_zero policy. It does not run OpenSWATH, PyProphet, TRIC, TraML reconstruction or spectrum identification.")
        diag = _json_safe(result.diagnostics)
        correspondence = _scoped_method_correspondence(IMPLEMENTATION_VERSION)
        diag["original_version_oracle"] = "scoped_method_correspondence_V2; submitted_input_not_reference_compared"
        diag["oracle_scope_note"] = "Legacy raw kernel stage-pending tags are historical source-bound diagnostics; current implementation reference evidence is declared by scoped_method_correspondence and does not certify this submitted input."
        state = diag["execution_state"]
        findings = [f"Produced diagnostics for {diag['requested_contrasts']} protein/contrast combinations; {diag['estimable_contrasts']} are estimable in {len(runs)} injections."]
        if state == "no_estimable_contrasts":
            findings.append("No requested contrast was estimable. These completed diagnostic artifacts do not establish successful differential statistics.")
        elif state == "partial":
            findings.append("Some requested contrasts are non-estimable; their missing effects/uncertainty are retained and cannot be treated as discoveries.")
        summary = {"method_id": METHOD_ID, "validation_level": "V1", "implementation_revision": IMPLEMENTATION_VERSION,
                   "scoped_method_correspondence": correspondence,
                   "execution_state": state, "scientific_result_available": state != "no_estimable_contrasts",
                   "implementation_kind": "independent_mathematical_subset", "diagnostics": diag,
                   "conversion": converted.diagnostics if converted else {"format": "declared canonical post-converter table"},
                   "input_hashes": hashes, "manifest_sha256": manifest_hash, "parameters": spec.model_dump(mode="json"),
                   "wall_seconds": time.monotonic() - started, "device": "cpu", "limitations": limits,
                   "findings": findings,
                   "created_at_utc": datetime.now(timezone.utc).isoformat()}
        (stage / "summary.json").write_text(json.dumps(_json_safe(summary), indent=2, allow_nan=False) + "\n")
        provenance = {"source_commits": {"MSstats": MSSTATS_COMMIT, "MSstatsConvert": CONVERTER_COMMIT},
                      "source_license": "Artistic-2.0; per-file notices preserved", "input_hashes": hashes,
                      "manifest_sha256": manifest_hash, "randomness": "Deterministic analytical subset; no resampling or neural model.",
                      "implementation_kind": "independent_mathematical_subset", "R_runtime_used": False}
        provenance["scoped_method_correspondence"] = correspondence
        (stage / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
        lines = ["# Feature-level proteomics statistics", "", "Synthetic engineering fixture; not patient evidence." if spec.synthetic else "Experimental V1 research analysis; scoped implementation correspondence does not establish validation of this submitted assay.", "",
                 *summary["findings"], "", f"Profile: {spec.profile}. Design: {diag['branch']}. Normalization: {spec.normalization}.", "",
                 "![Feature abundance QC](feature_qc.png)", "", "Full injection identities are mapped in plot_run_mapping.csv.", "",
                 "Contrasts and uncertainty estimates are in contrasts.csv; protein_summaries.csv retains physical runs and biological subject identities.", "",
                 "## Interpretation limits", "", *[f"- {s}" for s in limits], "", "No further analysis was started.", ""]
        (stage / "report.md").write_text("\n".join(lines))
        _cancel(budget)
        if _hash(manifest_path, budget) != manifest_hash or any(_hash(p, budget) != hashes[k] for k, p in inputs.items()):
            raise ValueError("Proteomics inputs changed during analysis; no completed result was published.")
        (stage / ".complete.json").write_text(json.dumps({"method_id": METHOD_ID, "input_hashes": hashes}))
        from .publication import publish_new_directory
        publish_new_directory(stage, out, lambda: _cancel(budget))
    except BaseException:
        remove_generated_tree(stage)
        raise
    return {"output_dir": str(out), "report_path": str(out / "report.md"), "validation_level": "V1",
            "execution_state": state, "scientific_result_available": state != "no_estimable_contrasts",
            "findings": summary["findings"], "limitations": limits,
            "generated_files": [str(p) for p in sorted(out.iterdir()) if not p.name.startswith(".")]}


def proteomics_task_specs(path: str | Path, workspace: Path):
    path = Path(path).resolve()
    try:
        from .proteomics_feature_statistics import IMPLEMENTATION_VERSION
        spec, inputs = read_proteomics_manifest(path)
        hashes = {k: _hash(p) for k, p in inputs.items()}
        if spec.input_sha256 and hashes != spec.input_sha256:
            raise ValueError("Proteomics input hashes changed; cached results cannot be reused.")
        identity = hashlib.sha256(json.dumps([str(path), spec.model_dump(mode="json"), hashes, ADAPTER_VERSION, IMPLEMENTATION_VERSION], sort_keys=True).encode()).hexdigest()[:16]
        readiness = assess_execution(PROTEOMICS_STATISTICS_CONTRACT, code_available=True, resource_root=path.parent,
            missing_dependencies=tuple(name for name in ("scipy",) if find_spec(name) is None),
            metadata=ScientificInputMetadata(specimen_type=spec.specimen_type, molecular_material=spec.molecular_material,
                representation=spec.representation, value_scale=spec.value_scale, units=spec.units))
        if readiness.eligible:
            _preflight_design(spec, inputs)
        missing_inputs = [f"{g.key}: {g.reason}" for g in readiness.blockers]
        if not path.is_relative_to(workspace.resolve()):
            missing_inputs.append(
                "Use configure_proteomics_statistics to prepare a conversation-owned input snapshot before execution; the existing external declaration is not an owned task manifest."
            )
        return [{"key": "method_proteomics_" + identity, "title": "Feature-level Proteomics Statistics",
                 "rationale": "Attempt the explicitly selected V1 submitted-assay branch of the scoped-reference-checked Python implementation; execution validates conversion, feature/design identity and missingness before fitting.",
                 "command_preview": f"liquid-agent proteomics-statistics {path.name} --output <new-run-directory>",
                 "programmatic_api": "liquidbiopsy_agent.analysis.proteomics_task_adapter.run_proteomics_statistics",
                 "ready": readiness.eligible and not missing_inputs, "missing_inputs": missing_inputs, "parameters": {"manifest_path": str(path),
                 "output_dir": str(workspace / "analysis" / "methods" / f"proteomics_{identity}_{uuid4().hex[:10]}")},
                 "notes": ["Submitted assay V1; fixed implementation revision 4 has scoped V2 correspondence (eight original default cases and two same-model sharper-control cases), not blanket default-pipeline parity or clinical validation. Explicit missingness/design/scope choices are retained; no estimable contrasts is a diagnostic-only outcome."]}]
    except (OSError, ValueError) as exc:
        diagnostic = ({"diagnostic_code": exc.code, "diagnostic_details": exc.safe_details}
                      if isinstance(exc, ProteomicsContractError) else {})
        return [{"key": "method_invalid_" + hashlib.sha256(str(path).encode()).hexdigest()[:16], "title": "Review Proteomics Contract",
                 "rationale": str(exc), "command_preview": "Correct the explicit input contract; no analysis was run.", "ready": False,
                 "missing_inputs": [str(exc)], "parameters": diagnostic, "notes": [path.name]}]

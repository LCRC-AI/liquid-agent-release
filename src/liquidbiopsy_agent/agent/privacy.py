"""The local-data / remote-model boundary. Never serialize a tool result wholesale.

Detailed tables, reports, images and execution logs belong to the local UI. The
model gets a deliberately constructed summary and opaque handles to local files.
This is data minimisation, not differential privacy or clinical de-identification.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any


POLICY_VERSION = "local-summary-v2"
POLICY = ("Local files and record-level results remain local. Only tool-computed summaries, "
          "capability metadata, opaque resource IDs and a bounded relevant set of explicitly remembered "
          "user preferences marked remote_allowed are supplied to a remote model. Local-only memories remain local. "
          "User-selected chat images are explicitly sent for visual interpretation; this exception does not allow reading other local files. "
          "A summary is not a full data inspection or clinical validation.")
_PATH = re.compile(r"(?<![\w:])(?:/(?:Users|Volumes|private|tmp|home|var|mnt|media)/|[A-Za-z]:\\)[^\s`\"'<>]*")
_QUOTED_PATH = re.compile(r"([`\"'])(/(?:Users|Volumes|private|tmp|home|var|mnt|media)/[^\r\n]*?|[A-Za-z]:\\[^\r\n]*?)\1")
_SECRET = re.compile(r"\b(?:sk-[\w*-]{8,}|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,})\b")
_SEQUENCE = re.compile(r"\b[ACGTUNacgtun]{40,}\b")
_FILE = re.compile(r"\b[^\s`\"'<>/]+\.(?:csv|tsv|fastq|fq|fasta|fa|bam|cram|vcf|bed|bigBed|bigWig)(?:\.gz)?\b", re.I)


def redact_text(value: Any, *, limit: int = 3000) -> str:
    """Secondary defence for natural language, never a substitute for summaries."""
    text = _QUOTED_PATH.sub("[local path]", str(value or ""))
    text = _PATH.sub("[local path]", text)
    text = _SECRET.sub("[redacted]", text)
    text = _SEQUENCE.sub("[sequence kept local]", text)
    return text[:limit]


def user_text(value: str) -> str:
    # Users communicate with a remote model, but pasting a dataset is not needed.
    # Do not try to infer every possible personal identifier from ordinary prose.
    text = str(value)
    lines = [line.strip() for line in text.splitlines()]
    record_lines = sum(bool(re.search(r"\t|^\|.*\|$", line)) for line in lines if line)
    # Commas in multi-paragraph scientific requests are normal prose. CSV has
    # consecutive records with a shared field structure, not just two lines
    # containing several commas. Parse quoting instead of counting separators.
    csv_records = False
    previous_columns = 0
    for line in lines:
        try:
            columns = len(next(csv.reader([line]))) if line else 0
        except csv.Error:
            columns = 0
        if columns >= 3 and columns == previous_columns:
            csv_records = True
        previous_columns = columns
    if record_lines >= 2 or csv_records or any(line.startswith((">", "@")) for line in lines) and _SEQUENCE.search(text):
        return "[Pasted records withheld locally. Ask the user to attach a local file and request a local summary instead.]"
    return redact_text(text, limit=12000)


_COUNT_FIELDS = frozenset("""
sample_count feature_count file_count scanned_file_count n_samples n_features n_files
executed_task_count completed_task_count failed_task_count skipped_task_count error_count
labeled_samples matched_samples coverage n_fragments coverage_uniformity_cv total_count
mean median std standard_deviation variance missing_count missing_fraction zero_fraction
row_count column_count count n ready recommended enable available independent_samples
analysis_started synthetic truncated success has_labels max_samples max_bins uniformity
inspected_rows finite_count malformed_rows
left_feature_count right_feature_count shared_feature_count matrix_cell_count
matched_pearson_mean matched_spearman_mean undefined_sample_correlations
matched_pearson_min matched_pearson_median matched_spearman_min matched_spearman_median
count_ratio_min count_ratio_max effect_correlation_feature_count
common_finite_test_count excluded_union_count left_significant_count right_significant_count
overlap_count union_significant_count concordant_overlap_count discordant_overlap_count
jaccard effect_pearson effect_spearman
""".split())
_CONTROL_FIELDS = frozenset("""
key task_key signal assay value_kind status completion_status action_key decision
preprocess_profile script_name encoder_family recommended_task_key supervision_mode encoder device peak_mode
detected_signal
""".split())
_CONTAINERS = frozenset("""
tasks candidates ready_tasks available_profiles format_counts input_counts output_counts
artifact_counts readiness metadata facts metrics modules parameters summary profile plan
failure recovery_history data_state sources result_counts
""".split())


def aggregate_context(value: Any, *, _depth: int = 0) -> Any:
    """Allowlisted legacy helper context; unreviewed excerpts/rows fail closed.

    Deliberately not a generic string redactor. Helper callers can pass a rich
    local object, but unknown strings/fields and arrays of records are not copied.
    """
    if _depth > 6 or not isinstance(value, dict):
        return {}
    result = {}
    for key, item in value.items():
        if key in _COUNT_FIELDS and isinstance(item, (int, float, bool)) and math.isfinite(item):
            result[key] = item
        elif key in _CONTROL_FIELDS and isinstance(item, str) and re.fullmatch(r"[a-z][a-z0-9_.-]{0,100}", item):
            result[key] = item
        elif key == "detected_signal" and isinstance(item, str) and item in {
            "methylation signal matrix", "CNV signal matrix", "liquid-biopsy signal matrix", "copy-number / coverage",
            "methylation / region signal", "encoded features", "region signal", "browser track", "undetermined",
            "blood-signal input (assay family not yet specific)"}:
            result[key] = item
        elif key in {"format_counts", "input_counts", "output_counts", "artifact_counts", "result_counts"} and isinstance(item, dict):
            result[key] = {k: v for k, v in item.items() if re.fullmatch(r"[a-z][a-z0-9_.-]{0,60}", k)
                           and isinstance(v, (int, bool)) and v >= 0}
        elif key in _CONTAINERS and isinstance(item, dict):
            result[key] = aggregate_context(item, _depth=_depth + 1)
        elif key == "metric" and isinstance(item, str) and item in _METRICS:
            result[key] = item
        elif key in {"tasks", "candidates", "ready_tasks", "available_profiles", "sources", "metrics"} and isinstance(item, list):
            result[key] = [aggregate_context(row, _depth=_depth + 1) for row in item[:40] if isinstance(row, dict)]
    return result


class SummaryPrompt(str):
    """A prompt assembled from reviewed instructions and a local summary."""


def summary_prompt(instructions: str, *, context: dict | None = None, message: str = "", knowledge_query: str = "") -> SummaryPrompt:
    # Instructions are application-authored prose, never an interpolated report.
    guidance = ""
    if knowledge_query:
        from .skill_runtime import skill_catalog, load_skill
        selected = [s for s in skill_catalog(knowledge_query) if s["source"] == "default" and s["relevance"] > 0][:3]
        seen = set()
        for skill in selected:
            for entry in load_skill(skill["key"])["skills"]:
                if entry["key"] not in seen:
                    seen.add(entry["key"])
                    guidance += "\n" + entry["instructions"]
    return SummaryPrompt(instructions + "\n\n" + POLICY + "\nLocal tool summary:\n" +
                         "Local dataset context: aggregate evidence only\n" + json.dumps(aggregate_context(context or {}), allow_nan=False) +
                         "\nLocal Liquid Agent context: maintained professional guidance\n" + guidance[:9000] +
                         "\nUser message:\n" + user_text(message))


def artifact_id(path: str | Path) -> str:
    return "artifact:" + hashlib.sha256(str(path).encode()).hexdigest()[:16]


def prediction_figure_caption(path: str | Path) -> str | None:
    """Keep generated prediction figure types attached to their opaque handles."""
    path = Path(path)
    if path.suffix.lower() not in {".png", ".svg"}:
        return None
    if not (path.parent / "prediction_study_summary.json").is_file():
        return None
    return {"roc": "Frozen validation ROC",
            "precision_recall": "Frozen validation precision–recall",
            "calibration": "Frozen validation calibration"}.get(path.stem)


def artifact_metadata(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    extension = path.suffix.lower()
    kind = ("table" if extension in {".csv", ".tsv", ".parquet", ".xlsx"} else
            "figure" if extension in {".png", ".jpg", ".jpeg", ".svg", ".pdf"} else
            "report" if extension in {".md", ".txt"} else "structured-output")
    roles = {"quantification": "quantification with uncertainty", "sample_qc": "sample QC metrics",
             "feature_qc": "feature QC metrics", "validated_matrix": "validated local measurement matrix",
             "distributions": "measurement distributions and missingness", "feature_profiles": "exploratory feature heatmap",
             "heatmap_values": "local heatmap matrix", "projection": "exploratory PCA",
             "differential_expression": "RNA differential expression", "provenance": "local provenance",
             "complete": "local completion receipt", "model_diagnostics": "count-model diagnostics",
             "prediction_study_summary": "completed prediction study summary",
             "prediction_comparison_summary": "paired prediction study comparison summary",
             "frozen_training": "frozen training selection and model hashes",
             "validation_predictions": "frozen validation probabilities",
             "validation_metrics": "validation performance metrics",
             "paired_study_differences": "paired AUROC differences across feature sets",
             "comparison_summary": "matched RNA comparison summary",
             "comparison_metrics": "matched RNA comparison metrics",
             "matrix_concordance": "matched RNA matrix concordance",
             "de_concordance": "matched RNA differential-effect concordance"}
    roles.update({"significance_overlap": "FDR overlap within the common finite test universe",
                  "sample_agreement": "paired sample count ratio and rank agreement"})
    roles.update({
        "cfdna_raw_browser_tracks__bigbed_track_summary": "bigBed track-level interval summary; one row per track",
        "cfdna_raw_browser_tracks__bigbed_chromosome_summary": "bigBed chromosome-level interval summary; one row per track and chromosome",
        "cfdna_raw_browser_tracks__bigbed_representative_density": "bigBed representative-region interval density; one row per track and genomic bin",
        "cfdna_raw_browser_tracks__bigbed_chromosome_counts": "bigBed chromosome interval-count figure",
        "cfdna_raw_browser_tracks__bigbed_track_distribution": "bigBed track interval-length distribution figure",
        "cfdna_raw_signal__sample_summary": "raw-signal track summary; tracks need not be independent patients",
    })
    role = roles.get(path.stem, kind)
    result = {"id": artifact_id(path), "kind": kind, "format": extension, "role": role,
              "result_group_id": artifact_id(path.parent), "available_locally": path.is_file()}
    caption = prediction_figure_caption(path)
    if caption:
        result.update(role=caption, canonical_caption=caption)
    prediction_summary = path.parent / "prediction_study_summary.json"
    if prediction_summary.is_file() and prediction_summary.stat().st_size <= 256000:
        try:
            study = json.loads(prediction_summary.read_text())
            for field in ("input_features", "train_samples", "validation_samples"):
                if type(study.get(field)) is int and study[field] >= 0:
                    result[field] = study[field]
        except (OSError, ValueError, AttributeError):
            pass
    # Associate same-named tables/figures with their declared assay task without
    # disclosing a directory, matrix filename or sample identifier.
    task = re.fullmatch(r"(assay_(?:qc|de|matrix_compare|de_compare)_[a-f0-9]{16})_[a-f0-9]{10}", path.parent.name)
    if task:
        result["task_key"] = task[1]
    return result


def count_model_diagnostics(value: Any) -> dict[str, Any]:
    """Expose reviewed diagnostic categories, never arbitrary fitting logs."""
    if not isinstance(value, dict) or value.get("model") != "PyDESeq2":
        return {}
    result: dict[str, Any] = {"model": "PyDESeq2"}
    for key in ("fitted_features", "finite_adjusted_estimates"):
        count = value.get(key)
        if type(count) is int and count >= 0:
            result[key] = count
    flags = set()
    warnings = value.get("warnings")
    for warning in warnings if isinstance(warnings, list) else []:
        if not isinstance(warning, str):
            continue
        if "Switching to a mean-based dispersion trend" in warning:
            flags.add("mean_dispersion_trend_fallback")
        elif any(token in warning for token in ("divide by zero", "overflow encountered", "invalid value encountered")):
            flags.add("floating_point_warning")
        else:
            flags.add("other_model_warning_review_locally")
    result["diagnostic_flags"] = sorted(flags)
    return result


# Scientific metric names are schema, not values or arbitrary sample/feature IDs.
_METRICS = frozenset("""
total_partitions positive_partitions positive_fraction copies_per_ul ci95_low ci95_high
copies_per_ul_lower copies_per_ul_upper cell_count volume_ml cells_per_ml concentration
library_size total_counts detected_features missing_fraction missing_count zero_fraction
mean median std variance count n rows features samples sample_count feature_count
baseMean log2FoldChange lfcSE stat pvalue padj total_intervals covered_bp interval_count
mean_width mean_signal signal_mean coverage n_intervals n_features n_samples
estimate lower_95 upper_95 observed_features observed_sum
""".split())


def summarize_table(path: Path, *, max_bytes: int = 32_000_000, max_rows: int = 100000) -> dict[str, Any]:
    """Compute bounded numeric column aggregates locally; never return a row/value list.

    No small-cell categorical counts, identifiers, raw column names, extrema or
    previews are exported. Two or more finite values are needed for a mean/SD.
    Aggregate statistics are useful evidence, not a formal anonymity guarantee.
    """
    result: dict[str, Any] = {**artifact_metadata(path), "summary_scope": "local table aggregates",
                              "records_disclosed": False}
    if path.stat().st_size > max_bytes:
        return {**result, "summary_available": False, "reason": "table_exceeds_bounded_summary_limit"}
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
        header = next(reader, [])
        if not header or len(header) > 2048:
            return {**result, "summary_available": False, "reason": "unsupported_table_width"}
        # Column IDs permit local follow-up without leaking names. Only known
        # numerical metric fields carry their scientific name to the model.
        stats = [{"n": 0, "missing": 0, "text": 0, "mean": 0.0, "m2": 0.0} for _ in header]
        qc_counts: dict[str, int] = {}
        significant = 0
        rows = 0
        truncated = False
        malformed = 0
        for row in reader:
            if rows >= max_rows:
                truncated = True
                break
            rows += 1
            if len(row) != len(header):
                malformed += 1
                continue
            for name, value, acc in zip(header, row, stats):
                if name == "qc_flag" and value in {"saturated; upper bound unbounded", "no positive partitions", "quantifiable", "zero observed cells", "counted"}:
                    qc_counts[value] = qc_counts.get(value, 0) + 1
                if name not in _METRICS:
                    continue
                try:
                    number = float(value)
                except ValueError:
                    acc["missing" if value.strip().lower() in {"", "na", "nan", "null", "none"} else "text"] += 1
                    continue
                if not math.isfinite(number):
                    acc["missing"] += 1
                    continue
                acc["n"] += 1
                delta = number - acc["mean"]
                acc["mean"] += delta / acc["n"]
                acc["m2"] += delta * (number - acc["mean"])
                if name == "padj" and 0 <= number < 0.05:
                    significant += 1
        metrics = []
        for index, (name, acc) in enumerate(zip(header, stats)):
            if name not in _METRICS or acc["text"]:
                continue
            entry: dict[str, Any] = {"field_id": f"column:{index}", "metric": name,
                                     "finite_count": acc["n"], "missing_count": acc["missing"]}
            if acc["n"] >= 2:
                entry.update(mean=round(acc["mean"], 6), standard_deviation=round(math.sqrt(max(0, acc["m2"]) / (acc["n"] - 1)), 6))
            metrics.append(entry)
    result.update(summary_available=True, inspected_rows=rows, column_count=len(header),
                  malformed_rows=malformed, truncated=truncated, metrics=metrics,
                  limitations="Only recognized numeric metric fields are aggregated. Means are not per-sample interpretation. Full records and figures are available in the local report.")
    if qc_counts:
        result["qc_flag_counts"] = qc_counts
    if "padj" in header:
        result["features_with_adjusted_p_below_0_05"] = significant
    return result


def prediction_metric_summary(path: Path, value: dict[str, Any]) -> dict[str, Any]:
    """Expose model-level performance, never prediction rows or arbitrary strings."""
    result: dict[str, Any] = {}
    prediction = path.parent / "validation_predictions.csv"
    expected = value.get("predictions_sha256_before_scoring")
    if not isinstance(expected, str) or not prediction.is_file():
        return {"prediction_integrity": "unavailable"}
    if prediction.is_symlink() or prediction.stat().st_size > 256_000_000:
        return {"prediction_integrity": "unavailable"}
    with prediction.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != expected:
        return {"prediction_integrity": "changed", "metrics_withheld": True}
    result["prediction_integrity"] = "frozen_probability_hash_matches"
    fields = {"auroc", "auprc", "brier_score", "sensitivity", "specificity",
              "true_positive", "false_positive", "true_negative", "false_negative",
              "threshold", "auroc_ci95_low", "auroc_ci95_high"}
    models = []
    rows = value.get("model_results", [])
    if not isinstance(rows, list):
        return {**result, "metrics_withheld": True}
    for row in rows[:3]:
        if not isinstance(row, dict) or row.get("model") not in {"logistic", "rbf_svm", "random_forest"}:
            continue
        safe = {k: v for k, v in row.items() if k in fields and type(v) in (int, float) and math.isfinite(v)}
        safe.update(model=row["model"], selected_on_training=row["model"] == value.get("chosen_model"))
        models.append(safe)
    result["model_metrics"] = models
    selected = [row for row in models if row["selected_on_training"]]
    if len(selected) == 1:
        result["selected_model_metrics"] = selected[0]
    result["scope"] = "Per-model cohort performance, not averages across models. The frozen probability file hash matches; upstream data validity and clinical independence are not established."
    return result


def summarize_artifact(path: Path) -> dict[str, Any]:
    if path.suffix.lower() in {".csv", ".tsv"}:
        try:
            return summarize_table(path)
        except (OSError, ValueError, csv.Error, UnicodeError, OverflowError):
            return {**artifact_metadata(path), "summary_available": False, "reason": "local_summary_failed",
                    "next_action": "Review the file locally; no file contents or error records were sent."}
    if path.suffix.lower() == ".json" and path.stat().st_size <= 256000:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if path.name == "prediction_study_summary.json" and isinstance(value, dict):
                summary = {k: value[k] for k in ("train_samples", "validation_samples", "input_features",
                           "selected_feature_budget", "train_positive", "validation_positive", "specificity_target")
                           if type(value.get(k)) in (int, float) and math.isfinite(value[k])}
                if value.get("chosen_model") in {"logistic", "rbf_svm", "random_forest"}:
                    summary["chosen_model"] = value["chosen_model"]
                summary.update(prediction_metric_summary(path, value))
                return {**artifact_metadata(path), "summary_available": True, "summary": summary,
                        "records_disclosed": False}
            summary = (count_model_diagnostics(value) if path.name == "model_diagnostics.json" else {}) or aggregate_context(value)
            if summary:
                return {**artifact_metadata(path), "summary_available": True, "summary": summary,
                        "summary_scope": "allowlisted local aggregate fields only", "records_disclosed": False}
        except (OSError, ValueError):
            pass
    # Markdown/JSON may contain raw tables, sequences or copied logs. A suffix or
    # a filename containing 'summary' is not evidence that its contents are safe.
    return {**artifact_metadata(path), "summary_available": False, "records_disclosed": False,
            "reason": "content_retained_in_local_viewer",
            "next_action": "Use a registered numeric result table for aggregate evidence; embed this artifact locally by ID."}


def workspace_summary(evidence: dict[str, Any]) -> dict[str, Any]:
    out = {key: evidence[key] for key in (
        "schema", "scanned_file_count", "scan_file_limit_reached", "signal_families",
        "input_counts", "output_counts", "artifact_counts", "readiness", "assay_contract_limit_reached") if key in evidence}
    metadata = evidence.get("metadata") or {}
    out["metadata"] = {key: metadata[key] for key in (
        "available", "labeled_samples", "matched_samples", "coverage", "supervision_mode") if key in metadata}
    out["assays"] = [{**{key: c[key] for key in (
        "status", "assay", "value_kind", "independent_samples", "synthetic") if key in c},
        "units": redact_text(c.get("units", ""), limit=120),
        "has_declared_contrast": bool(c.get("contrast")),
        "input_roles": list((c.get("inputs") or {}).keys()),
        "validation_scope": "Declaration and local file availability only; not numerical QC."}
        for c in evidence.get("assay_contracts", [])]
    out["minimum_output_contract"] = [{key: c[key] for key in (
        "data_situation", "required_outputs", "missing_outputs", "satisfied", "recommended_task_keys") if key in c}
        for c in evidence.get("minimum_output_contract", [])]
    out["blocker_count"] = len(evidence.get("blockers") or [])
    return out


class PrivacyGateway:
    """Per-conversation local resource bindings; the remote model never reads files."""
    def __init__(self, bindings: dict[str, str] | None = None) -> None:
        self.bindings = dict(bindings or {})
        self.artifacts: Any = set()

    def resource(self, value: str) -> str:
        from uuid import uuid4
        for key, original in self.bindings.items():
            if value == original:
                return key
        key = "local:" + uuid4().hex[:16]
        self.bindings[key] = value
        return key

    def message(self, value: str) -> str:
        if "Liquid Agent result follow-up context." in value:
            # Older clients used to append a raw report excerpt to this message.
            # Strip it server-side too; a stale browser must not bypass the gate.
            value = value.split("Artifact excerpt:", 1)[0]
            value = re.sub(r"(?m)^Artifact name:.*$", "", value)
            def selected(match: re.Match) -> str:
                supplied = match.group(1).strip()
                matches = [p for p in self.artifacts if p == supplied or p.endswith("/" + supplied.lstrip("/"))]
                return "Artifact ID: " + (artifact_id(matches[0]) if len(matches) == 1 else "Select the intended registered result with list_results.")
            value = re.sub(r"(?m)^Artifact path: *(.*)$", selected, value)
        # Keep user-authorized path commands functional via local handles.
        value = _QUOTED_PATH.sub(lambda m: self.resource(m.group(2)), str(value))
        value = _PATH.sub(lambda m: self.resource(m.group().rstrip(".,);")), value)
        value = _FILE.sub(lambda m: self.resource(m.group()), value)
        return user_text(value)

    def resolve(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.bindings.get(value, value)
        if isinstance(value, list):
            return [self.resolve(v) for v in value]
        if isinstance(value, dict):
            return {k: self.resolve(v) for k, v in value.items()}
        return value

    def artifact_entries(self, artifacts: Any) -> list[dict[str, Any]]:
        return [artifact_metadata(path) for path in sorted(artifacts)][:500]

    def tool_result(self, name: str, output: dict[str, Any], *, artifacts: Any) -> dict[str, Any]:
        common = {"privacy_policy": POLICY_VERSION}
        if name in {"inspect_prediction_study", "run_prediction_study", "compare_prediction_studies"}:
            summary = output.get("summary", output)
            fields = ("validated", "analysis_started", "assay", "value_kind", "train_samples", "validation_samples",
                      "input_features", "selected_feature_budget", "train_positive", "validation_positive", "models",
                      "specificity_target", "chosen_model", "model_results", "paired_differences",
                      "independent_patients_confirmed", "studies", "parent_models_refitted", "validation_issues", "validation_issue", "difference_direction")
            safe = {k: summary[k] for k in fields if k in summary}
            safe["limitations"] = [redact_text(s) for s in summary.get("limitations", [])]
            safe["warning_count"] = len(summary.get("warnings", []))
            if output.get("completion_status") == "input_correction_required":
                return {**common, **safe, "completion_status":"input_correction_required",
                        "next_action":"The selected input or contract-result association is invalid. Inspect the workspace and select a validated=true contract handle; do not infer handle identity from ordering or invent filenames. No fitting or results publication occurred."}
            if name == "inspect_prediction_study":
                return {**common, **safe, "next_action": "This was validation only; no model was fitted. If execution is authorized, run_prediction_study with this same validated contract handle. Unknown clinical patient independence is a limitation, distinct from an observed overlap that blocks fitting."}
            return {**common, **safe,
                    "registered_artifacts": self.artifact_entries(output.get("generated_files", [])),
                    "next_action": "Interpret the frozen validation results and publish the research report with registered figures and tables. Model selection used training only; include limitations and numerical warnings."}
        if name == "compare_linked_rna":
            return {**common, "completion_status": output["completion_status"],
                    "parent_models_refitted": False,
                    "cohort_relation": "same samples and metadata; descriptive comparison, not independent validation",
                    "analysis_universes": {
                        "matrix_profiles": "shared_feature_count features per paired sample; report both typical and worst-sample agreement, not the mean alone",
                        "differential_effects": "effect_correlation_feature_count = common_finite_test_count, NOT shared_feature_count; effect correlations and FDR overlap use only jointly finite effect and adjusted-P estimates",
                    },
                    "summaries": [summarize_artifact(Path(p)) for p in output["comparison_summaries"]],
                    "registered_artifacts": self.artifact_entries(output["generated_files"]),
                    "next_action": "Interpret the measured comparisons and publish a scientific report embedding these NEW registered comparison figures and tables. Retain parent diagnostic warnings."}
        if name in {"read_task_memory", "write_task_memory", "remember_user", "read_linked_result"}:
            return {**common, **output}  # Reviewed safe memory and aggregate-only contracts.
        if name == "inspect_workspace":
            result = {**common, "source_index": output.get("source_index", 0),
                    "evidence": workspace_summary(output.get("evidence") or {}),
                    "tasks": [{"key": t["key"], "title": self.message(t["title"]), "ready": bool(t["ready"]),
                               "prerequisites": [redact_text(v) for v in t.get("missing_inputs", [])[:6]] if not t["key"].startswith("assay_invalid_") else ["Review the invalid assay declaration locally."],
                               "rationale": redact_text(t.get("rationale", "")) if not t["key"].startswith("assay_invalid_") else "The local contract validation failed; no invalid values were disclosed."} for t in output.get("tasks", [])]}
            if output.get("prediction_tools_available"):
                result["prediction_studies"] = [{**{k:v for k,v in s.items() if k != "manifest"},
                    "manifest":self.resource(s["manifest"])} for s in output["evidence"]["prediction_studies"]]
                result["next_action"] = "Explicit prediction studies are attached. Use inspect_prediction_study with the returned manifest handle for prerequisites; use run_prediction_study only when analysis is authorized. An empty legacy task list does not mean the prediction capability is unavailable."
            return result
        if name == "analyze_figure_selection":
            return {**common, **{k:v for k,v in output.items() if k!="generated_files"},
                    "produced_artifact_ids": [artifact_id(p) for p in output.get("generated_files",[]) if p in artifacts]}
        if name == "read_artifact":
            return {**common, **output}  # The tool itself calls summarize_artifact.
        if name == "list_results":
            return {**common, "registered_artifacts": self.artifact_entries(artifacts)}
        if name == "run_analysis":
            return {**common, "completion_status": output.get("completion_status", "unknown"),
                    "executed_task_count": int(output.get("executed_task_count") or 0),
                    "produced_artifact_ids": [artifact_id(p) for p in output.get("generated_files", []) if p in artifacts],
                    "registered_artifacts": self.artifact_entries(artifacts),
                    "next_action": "Read measured outputs with read_artifact. Then inspect_workspace again: completed prerequisites may unlock requested follow-up tasks absent from the earlier catalog. Continue only user-authorized work; do not rerun completed steps. Use publish_report to embed full local tables/figures. Raw logs and individual records remain local."}
        if name == "publish_report":
            return {**common, "report_id": artifact_id(output["report_path"]),
                    "embedded_artifact_ids": [artifact_id(p) for p in output.get("embedded_artifacts", [])]}
        if name in {"attach_source", "configure_assay", "set_reference", "configure_metadata"}:
            return {**common, "configuration_updated": True, "next_action": "Inspect the workspace for current local input status."}
        if name == "propose_plan":
            return {**common, "plan_published": True, "execution_started": False}
        if name in {"list_skills", "lookup_knowledge"}:
            field = "skills" if name == "list_skills" else "matches"
            return {field: [s for s in output.get(field, []) if s.get("model_disclosure") == "guidance" or s.get("source") == "default"],
                    "note": "Personal skill content remains local until reviewed for model disclosure."}
        if name == "load_skill":
            if (output.get("key", "default:").startswith("user:") and output.get("model_disclosure") != "guidance") or any(
                    not s.get("key", "").startswith("default:") and s.get("model_disclosure") != "guidance" for s in output.get("skills", [])):
                raise ValueError("Personal skill content requires local privacy review before model disclosure.")
            return output
        if name == "propose_skill_change":
            return {k: output[k] for k in ("proposal_id", "key", "status", "applied")}
        if name == "search_literature":
            return output  # Public literature, not local dataset content.
        raise ValueError("This tool has no reviewed model-facing summary contract.")

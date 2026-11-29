"""The local-data / remote-model boundary. Never serialize a tool result wholesale.

Detailed tables, reports, images and execution logs belong to the local UI. The
model gets a deliberately constructed summary and opaque handles to local files.
This is data minimisation, not differential privacy or clinical de-identification.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import stat
from pathlib import Path
from typing import Any, Iterable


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
# Bind a relative path as one opaque value, never "directory/local:handle".
# A token boundary also keeps URL path segments from being rebound as files.
_FILE = re.compile(
    r"(?<![^\s`\"'<>,;()\[\]{}])(?:[^\s`\"'<>/:\\,;()\[\]{}]+/)*"
    r"[^\s`\"'<>/:\\,;()\[\]{}]+\.(?:csv|tsv|fastq|fq|fasta|fa|bam|bai|cram|crai|fai|vcf|tbi|csi|bed|bigBed|bigWig)(?:\.gz)?\b",
    re.I,
)
_ASSIGNED_FILE = re.compile(r"(?<![^\s;,])([A-Za-z_]\w*=)([^\s`\"'<>:;,()\[\]{}]+)")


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


def behavior_conditions(value: Any) -> dict[str, str]:
    """Closed declared categories for learning; no input records or guesses."""
    from .behavior_learning import CONDITION_VALUES
    if not isinstance(value, dict):
        return {}
    evidence = value.get("evidence", value)
    if not isinstance(evidence, dict):
        return {}
    aliases = {"cell-free-rna": "cfrna", "small-rna": "small_rna",
        "plasma-proteomics": "proteomics", "plasma-metabolomics": "metabolomics",
        "extracellular-vesicles": "extracellular_vesicles", "circulating-tumour-cells": "ctc",
        "methylation-arrays": "methylation", "digital-pcr": "digital_pcr"}
    semantic = {"raw_counts": "counts", "abundance": "continuous", "log_abundance": "log_transformed",
                "beta": "continuous", "partitions": "counts", "cell_counts": "counts"}
    # Direct categories are controller-authored only. Callers never pass raw tool
    # arguments here; unknown fields and free text have no disclosure path.
    declared = {key: item for key, item in evidence.items()
                if key in CONDITION_VALUES and isinstance(item, str)
                and item in CONDITION_VALUES[key] and item != "unknown"}
    rows = evidence.get("assays", [])
    if isinstance(rows, list):
        categories = []
        for row in rows[:32]:
            if not isinstance(row, dict) or row.get("status") != "declared":
                continue
            assay = aliases.get(row.get("assay"), row.get("assay"))
            facts = {}
            if assay in CONDITION_VALUES["assay_type"]:
                facts["assay_type"] = assay
            kind = row.get("value_kind")
            data = "counts" if kind in {"raw_counts", "cell_counts", "partitions"} else (
                "expression_matrix" if assay in {"cfrna", "small_rna"} and kind in {"abundance", "log_abundance"} else
                "protein_table" if assay == "proteomics" else "metabolite_table" if assay == "metabolomics" else "")
            if data:
                facts["data_type"] = data
            if "value_semantics" in CONDITION_VALUES and kind in semantic:
                facts["value_semantics"] = semantic[kind]
            if "cohort_structure" in CONDITION_VALUES and row.get("independent_samples") is True:
                facts["cohort_structure"] = "independent"
            categories.append(facts)
        # Multiple conflicting declarations do not become a broad or guessed
        # single-assay profile. Retain only agreed facts across all declarations.
        if categories:
            for key, item in categories[0].items():
                if all(row.get(key) == item for row in categories):
                    declared[key] = item
    return declared


_BEHAVIOR_TASK_PREFIXES = {
    "assay_qc_plot_": "assay_qc_followup", "assay_matrix_compare_": "rna_matrix_comparison",
    "assay_de_compare_": "rna_differential_comparison", "assay_qc_": "assay_quantification_qc",
    "assay_de_": "rna_differential_analysis", "method_lcms_qc_": "lcms_technical_qc",
    "method_length_own_": "independent_fragment_length_model", "method_size_": "cfdna_size_deconvolution",
    "method_peak_": "cfrna_peak_analysis", "method_lcms_": "lcms_feature_extraction",
    "method_proteomics_": "proteomics_statistics", "method_ddpcr_": "ddpcr_clustering",
    "method_dreams_": "read_error_model", "method_origin_": "fragmentation_origin",
    "method_cna_": "cna_monitoring", "method_fragle_": "fragment_length_reference",
    "method_exai_": "small_rna_reference_representation", "method_genellm_": "cfrna_read_representation",
    "method_target_": "cfrna_target_evidence", "method_multiomics_": "paired_multiomics",
}
_BEHAVIOR_FIXED_TASKS = {"review_results": "result_review", "liquid_biopsy_method_advisor": "method_advice"}
_BEHAVIOR_TOOL_FAMILIES = {"inspect_prediction_study": "prediction_contract_validation",
    "run_prediction_study": "frozen_prediction_study", "compare_prediction_studies": "prediction_comparison",
    "compare_linked_rna": "linked_rna_comparison", "analyze_figure_selection": "figure_region_followup"}
BEHAVIOR_TASK_FAMILIES = frozenset({*_BEHAVIOR_TASK_PREFIXES.values(), *_BEHAVIOR_FIXED_TASKS.values(),
                                  *_BEHAVIOR_TOOL_FAMILIES.values()})


def behavior_task_families(value: Any, *, tool: str = "") -> list[str]:
    """Normalize genuine receipt task keys; private fingerprints never escape."""
    if not isinstance(value, dict):
        return []
    families = []
    if tool in _BEHAVIOR_TOOL_FAMILIES:
        families.append(_BEHAVIOR_TOOL_FAMILIES[tool])
    safe = value.get("task_families", [])
    if isinstance(safe, list):
        families.extend(item for item in safe[:12] if isinstance(item, str) and item in BEHAVIOR_TASK_FAMILIES)
    references = []
    for field in ("completed_task_keys", "executed_task_keys", "failed_task_keys"):
        rows = value.get(field, [])
        if isinstance(rows, list):
            references.extend(item for item in rows[:12] if isinstance(item, str))
    tasks = value.get("tasks", [])
    plan = value.get("plan", {})
    if isinstance(plan, dict) and isinstance(plan.get("tasks"), list):
        tasks = [*(tasks if isinstance(tasks, list) else []), *plan["tasks"]]
    if isinstance(tasks, list):
        references.extend(row["key"] for row in tasks[:12] if isinstance(row, dict) and isinstance(row.get("key"), str))
    for reference in references:
        if reference in _BEHAVIOR_FIXED_TASKS:
            families.append(_BEHAVIOR_FIXED_TASKS[reference])
            continue
        for prefix, family in _BEHAVIOR_TASK_PREFIXES.items():
            # The backend's maintained task families bind source fingerprints.
            # Accept only the exact known key form and discard the entire hash.
            if re.fullmatch(re.escape(prefix) + r"[a-f0-9]{12,64}", reference):
                families.append(family)
                break
    return list(dict.fromkeys(families))[:12]


def _behavior_skill_keys(value: dict) -> list[str]:
    from .skills import list_skill_documents
    # Validate against the maintained catalog, without reading personal skill
    # overlays or disclosing their content/version fingerprints.
    maintained = {"default:" + doc.skill_id for doc in list_skill_documents(include_user=False)
                  if doc.source == "default"}
    keys = []
    rows = value.get("skill_keys", [])
    if isinstance(rows, list):
        keys.extend(item for item in rows[:8] if isinstance(item, str))
    rows = value.get("skills", [])
    if isinstance(rows, list):
        keys.extend(row.get("key") for row in rows[:8] if isinstance(row, dict))
    if isinstance(value.get("key"), str):
        keys.append(value["key"])
    return list(dict.fromkeys(key for key in keys if isinstance(key, str) and key in maintained))[:8]


def behavior_event_summary(name: str, value: Any) -> dict[str, Any]:
    """Enum/boolean behavior observations, narrower than foreground summaries."""
    from .scientific_tools import TOOL_MODELS
    if name not in TOOL_MODELS or not isinstance(value, dict):
        return {}
    if name in {"read_behavior_experience", "record_behavior_feedback", "read_task_memory", "write_task_memory", "remember_user"}:
        return {}
    result = {"tool": name}
    if name == "load_skill":
        keys = _behavior_skill_keys(value)
        if keys:
            result["skill_keys"] = keys
    if name in {"inspect_workspace", "propose_plan", "run_analysis", *_BEHAVIOR_TOOL_FAMILIES}:
        families = behavior_task_families(value, tool=name)
        if families:
            result["task_families"] = families
    conditions = behavior_conditions(value.get("conditions", value))
    if conditions:
        result["conditions"] = conditions
    stages = {"inspect_workspace": "intake", "propose_plan": "planning", "run_analysis": "analysis",
        "inspect_prediction_study": "validation", "run_prediction_study": "validation",
        "compare_prediction_studies": "validation", "compare_linked_rna": "analysis",
        "read_artifact": "interpretation", "publish_report": "reporting"}
    if name in stages:
        result.setdefault("conditions", {})["stage"] = stages[name]
    completion = value.get("completion_status")
    if completion in {"complete", "completed", "success", "failed", "interrupted", "input_correction_required", "not_complete"}:
        result["completion_status"] = completion
    if value.get("error_category") in {"input", "resource", "contract", "runtime", "permission", "cancelled", "provider", "unknown"}:
        result["error_category"] = value["error_category"]
        result["failed"] = value["error_category"] != "cancelled"
    if completion in {"failed", "input_correction_required"}:
        result["failed"] = True
    if name in {"run_analysis", "run_prediction_study", "compare_prediction_studies", "compare_linked_rna", "read_artifact"}:
        # This says a verified receipt was observed, not that a scientific
        # conclusion or a generalizable user preference has been validated.
        verified = completion in {"complete", "completed", "success"}
        if name == "read_artifact":
            verified = value.get("summary_available") is True
        if verified:
            result["verified_result"] = True
    for key in ("plan_published", "execution_started", "configuration_updated", "analysis_started"):
        if isinstance(value.get(key), bool):
            result[key] = value[key]
    # Persisted journal rows are rechecked rather than blindly trusted.
    if value.get("verified_result") is True and name in {
        "run_analysis", "run_prediction_study", "compare_prediction_studies", "compare_linked_rna", "read_artifact"}:
        result["verified_result"] = True
    if value.get("failed") is True:
        result["failed"] = True
    return result


def behavior_context_summary(value: Any) -> dict[str, Any]:
    """Rebuild advice from maintained templates; generated prose fails closed."""
    from .behavior_learning import ACTION_TEMPLATES, ISSUE_ACTIONS, SCIENTIFIC_ACTIONS, ACTION_STAGES, CONDITION_VALUES
    if not isinstance(value, dict):
        return {"experiences": []}
    rows = value.get("experiences", [])
    if not isinstance(rows, list):
        return {"experiences": []}
    output = []
    for row in rows[:5]:
        if not isinstance(row, dict):
            continue
        action, issue = row.get("action"), row.get("issue")
        if action not in ACTION_TEMPLATES or issue not in ISSUE_ACTIONS or action not in ISSUE_ACTIONS[issue]:
            continue
        if row.get("status") not in {"candidate", "active"}:
            continue
        safe = {"action": action, "issue": issue, "hint": ACTION_TEMPLATES[action],
                "conditions": behavior_conditions(row.get("conditions", {})),
                "status": row["status"], "advisory": True,
                "risk": "scientific" if action in SCIENTIFIC_ACTIONS else "low"}
        if isinstance(row.get("id"), str) and re.fullmatch(r"[a-f0-9]{32}", row["id"]):
            safe["id"] = row["id"]
        if isinstance(row.get("version"), int) and 0 < row["version"] < 1_000_000:
            safe["version"] = row["version"]
        if row.get("observed_stage") in CONDITION_VALUES["stage"] - {"unknown"}:
            safe["observed_stage"] = row["observed_stage"]
            safe["applicable_stages"] = sorted(ACTION_STAGES.get(action, set()))
        output.append(safe)
    return {"experiences": output,
            "advisory_only": True,
            "note": "Personal experience is advisory. Current user instructions, scientific constraints and executable tool contracts take precedence."}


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


REPORT_PROVENANCE_SCHEMA = "liquid-report-artifacts-v1"


def report_provenance_path(path: str | Path) -> Path:
    path = Path(path)
    return path.with_name(path.name + ".provenance.json")


def _report_artifact_metadata(path: Path, registered_artifacts: Iterable[str | Path] | None) -> dict[str, Any]:
    """Read only a bounded adjacent receipt, then validate every opaque handle.

    A report's folder identifies storage grouping, not its supporting evidence.
    Nothing in the receipt is a path to follow or content to disclose.
    """
    if path.suffix.lower() not in {".md", ".txt"} or registered_artifacts is None:
        return {}
    registered = {artifact_id(p): Path(p) for p in registered_artifacts}
    if artifact_id(path) not in registered:
        return {}
    sidecar = report_provenance_path(path)
    try:
        before = sidecar.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_size > 65536:
            return {}
        descriptor = os.open(sidecar, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb") as stream:
            opened = os.fstat(stream.fileno())
            # Also protects platforms without O_NOFOLLOW against a replaced file.
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > 65536 or (
                    opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                return {}
            content = stream.read(65537)
        if len(content) > 65536:
            return {}
        value = json.loads(content)
        if not isinstance(value, dict) or set(value) != {"schema", "report_id", "embedded_artifact_ids"}:
            return {}
        if value["schema"] != REPORT_PROVENANCE_SCHEMA or value["report_id"] != artifact_id(path):
            return {}
        identifiers = value["embedded_artifact_ids"]
        if not isinstance(identifiers, list) or len(identifiers) > 24 or any(
                not isinstance(identifier, str) or not re.fullmatch(r"artifact:[a-f0-9]{16}", identifier)
                or identifier not in registered or identifier == artifact_id(path)
                for identifier in identifiers):
            return {}
        if len(set(identifiers)) != len(identifiers):
            return {}
        return {"embedded_artifact_ids": identifiers,
                "embedded_result_group_ids": list(dict.fromkeys(
                    artifact_id(registered[identifier].parent) for identifier in identifiers))}
    except (OSError, ValueError, TypeError, UnicodeError):
        return {}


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


def _multiomics_summary_binding(path: Path, registered_artifacts: Iterable[str | Path] | None) -> dict[str, Any]:
    """Point to this completed result's aggregate, never another run's numbers.

    The adjacent receipt is a bounded output-integrity link, not permission to
    follow its input paths or disclose its private pairing/model records.
    """
    if registered_artifacts is None:
        return {}
    summary = path.parent / "summary.json"
    registered = {str(p) for p in registered_artifacts}
    if not {str(path), str(summary)}.issubset(registered):
        return {}
    try:
        receipt = json.loads(_bounded_regular_content(path.parent / "method_completion.json", 64000))
        if not isinstance(receipt, dict) or set(receipt) not in ({"task_key", "files"}, {"task_key", "files", "input_contract"}):
            return {}
        task = receipt.get("task_key")
        files = receipt.get("files")
        if (not isinstance(task, str) or not re.fullmatch(r"method_multiomics_[a-f0-9]{16}", task)
                or not isinstance(files, list) or not 1 <= len(files) <= 64):
            return {}
        entries = {}
        for entry in files:
            if (not isinstance(entry, dict) or set(entry) != {"name", "bytes", "sha256"}
                    or not isinstance(entry["name"], str) or Path(entry["name"]).name != entry["name"]
                    or entry["name"] in entries or type(entry["bytes"]) is not int or entry["bytes"] <= 0
                    or not isinstance(entry["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", entry["sha256"])):
                return {}
            entries[entry["name"]] = entry
        if path.name not in entries or "summary.json" not in entries:
            return {}
        body = _bounded_regular_content(summary, 256000)
        entry = entries["summary.json"]
        if len(body) != entry["bytes"] or hashlib.sha256(body).hexdigest() != entry["sha256"]:
            return {}
        value = json.loads(body)
        if not isinstance(value, dict) or value.get("method_id") not in {
                "multiomics_factor_model", "multiomics_supervised_integration"}:
            return {}
        return {"aggregate_summary_artifact_id": artifact_id(summary), "task_key": task}
    except (OSError, ValueError, TypeError, UnicodeError):
        return {}


def artifact_metadata(path: str | Path, *, registered_artifacts: Iterable[str | Path] | None = None) -> dict[str, Any]:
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
    method_roles = {"cfdna_size_deconvolution": {"components": "cfDNA Lorentzian component parameters and local uncertainty",
                  "curves": "cfDNA per-bin observed frequency, fit and residuals",
                  "size_fit": "cfDNA frequency fit and residuals"},
                  "lcms_feature_extraction": {
                  "eic": "Representative MS1 extracted-ion mass-track traces",
                  "tic": "MS1 total ion chromatograms",
                  "mass_grid": "Aligned MS1 mass-track index mapping",
                  "feature_table": "Full unidentified MS1 m/z/RT feature table",
                  "preferred_feature_table": "Preferred unidentified MS1 feature subset",
                  "qc": "Raw acquisition trend and detection by injection"},
                  "lcms_qc_postprocessing": {
                  "feature_diagnostics": "Independent blank/drift feature diagnostics under an explicit QC policy",
                  "qc_before_after": "QC-only before/after technical diagnostics; no chemical or clinical validation",
                  "filtered_feature_table": "Separate blank-policy retained raw MS1 features",
                  "corrected_feature_table": "Separate QC-supported interior-order MS1 areas; missing signal remains missing",
                  "correction_cell_status": "Per-cell correction eligibility and missing-support reasons"},
                  "assay_qc_followup": {"sample_qc_overview": "Verified completed QC overview without refitting",
                  "feature_completeness": "Missing-measurement proportions from unchanged completed QC"},
                  "proteomics_feature_statistics": {
                  "contrasts": "Feature-level proteomics named contrast estimates and uncertainty",
                  "protein_summaries": "Physical-run protein log-intensity summaries",
                  "normalized_features": "Feature-level intensity after declared normalization",
                  "feature_qc": "Feature log2-intensity after the selected normalization",
                  "feature_availability_qc": "Per-run feature censoring, missingness and imputation availability"},
                  "multiomics_factor_model": {"summary": "MOFA aggregate discovery summary for this run",
                  "evaluation": "MOFA local evaluation details; use this run's aggregate summary",
                  "pairing_audit": "Local molecular pairing audit; not aggregate model performance",
                  "preprocessing": "Local training preprocessing receipt; not aggregate model performance",
                  "qc": "Training-only MOFA component heatmap; not held-out performance",
                  "latent_components": "Training molecular factors; sign and rotation are arbitrary",
                  "heldout_factors": "Frozen Gaussian conditional factor means for declared held-out subjects; not probabilities",
                  "heldout_factor_variance": "Conditional mean-field factor variance under the frozen model; not clinical uncertainty",
                  "heldout_observation_qc": "Local held-out observation coverage; missing views are not zero",
                  "frozen_mofa": "Local frozen Gaussian parameters and training preprocessing; model arrays stay local",
                  "loadings": "MOFA view loadings, not causal pathways"},
                  "multiomics_supervised_integration": {"summary": "DIABLO aggregate evaluation summary for this run",
                  "evaluation": "DIABLO local evaluation details; use this run's aggregate summary",
                  "pairing_audit": "Local molecular pairing audit; not aggregate model performance",
                  "preprocessing": "Local training preprocessing receipt; not aggregate model performance",
                  "qc": "DIABLO training component heatmap; not prediction accuracy",
                  "latent_components": "DIABLO paired molecular components",
                  "loadings": "DIABLO training-selected molecular loadings"},
                  "cfrna_target_sequence_detection": {"candidate_qc": "Reportable cfRNA target sequence groups under declared libraries and filters",
                  "epitope_candidates": "Sequencing-supported reference epitope candidate groups; no antigen-presentation inference",
                  "fusion_candidates": "Sequencing-supported reference fusion candidate groups; no clinical inference",
                  "epitope_read_evidence": "Local mapped-read sequence evidence; pairs are not independent molecules",
                  "fusion_read_evidence": "Local mapped-read fusion-junction evidence"},
                  "ddpcr_clustering": {"well_qc": "Per-well droplet status QC; counts are not human-accepted",
                  "droplet_classification": "Local event suggestions with rain and ambiguity; no accepted target counts"},
                  "fragmentation_cell_origin": {"cell_ranks": "Conditional reference correlation ranks, not calibrated cell fractions",
                  "gene_intensities": "cfDNA WPS/FFT gene-window intensities under explicit reference conventions"},
                  "tumor_informed_cna_monitoring": {"monitoring": "Patient-matched CNA similarity and conditional research fraction; positivity withheld"},
                  "ctdna_read_error_model": {"error_qc": "Conditional registered read-error QC; no clinical MRD threshold",
                  "snv_evidence": "Research source-model SNV likelihood evidence; mixture parameter is not clinical TF",
                  "read_error_probabilities": "Local registered read-position probabilities; raw molecules stay local"},
                  "cfrna_exai": {"embedding": "Original smRNA research embeddings; not cancer classification",
                  "reconstruction": "Original no-mask reconstruction diagnostics under explicit overlap/reference scope",
                  "qc": "Sample reconstruction error under the declared original feature schema"},
                  "cfrna_genellm": {"representation": "Bounded selected-read cluster occupancy; not a whole-sample assay",
                  "read_qc": "Selected cfRNA read eligibility and representation QC; clinical scores withheld"},
                  "fragment_length_tumor_fraction": {"fragment_length_qc": "Assembly-region-filtered length and coverage diagnostics; low coverage withholds primary TF",
                  "predictions": "Local research TF availability and QC status; uncensored raw conformity scores are not qualified points",
                  "fragment_counts": "Region-filtered molecular length counts, 51–400 bp",
                  "selected_features": "Fragle length features from declared region generation and original training normalization"}}
    # Common filenames are not assay evidence. Read only a bounded sibling
    # method identifier; never export its manifest, patient IDs or free text.
    summary = path.parent / "summary.json"
    if summary.is_file() and not summary.is_symlink() and summary.stat().st_size <= 256000:
        try:
            body = json.loads(summary.read_text(encoding="utf-8"))
            method = body.get("method_id", body.get("engine")) if isinstance(body, dict) else None
            if isinstance(method, str) and method in method_roles:
                roles.update(method_roles[method])
        except (OSError, ValueError, UnicodeError):
            pass
    roles.update({
        "cfdna_raw_browser_tracks__bigwig_coverage": "BigWig per-track base coverage within its own declared contig span. Stored bases include explicit zeros. Unstored bases have no record. The separate fixed-bin signal profile interpolates over finite stored intervals and omits coordinate gaps.",
        "cfdna_raw_browser_tracks__bigbed_track_summary": "bigBed track-level interval summary; one row per track",
        "cfdna_raw_browser_tracks__bigbed_chromosome_summary": "bigBed chromosome-level interval summary; one row per track and chromosome",
        "cfdna_raw_browser_tracks__bigbed_representative_density": "bigBed representative-region interval density; one row per track and genomic bin",
        "cfdna_raw_browser_tracks__bigbed_chromosome_counts": "bigBed chromosome interval-count figure",
        "cfdna_raw_browser_tracks__bigbed_track_distribution": "bigBed track interval-length distribution figure",
        "cfdna_raw_signal__sample_summary": "raw-signal track summary; tracks need not be independent patients",
        "cfdna_raw_variants__longitudinal_availability": "Declared longitudinal visit availability and assay-change audit; reported status is not clinical truth",
        "cfdna_raw_variants__longitudinal_summary": "Longitudinal measured VAF summaries with unavailable visits retained and plotted values masked",
        "cfdna_raw_variants__longitudinal_sample_summary": "Complete declared longitudinal visits; reported availability masks analysis VAF without overwriting measured values",
        "cfdna_raw_variants__longitudinal_patient_summary": "Local per-patient descriptive endpoints; deltas require one continuous comparable assay segment",
        "cfdna_raw_variants__longitudinal_vaf_rows": "Local measured variant VAF rows; missing or invalid values are not zero",
        "cfdna_raw_variants__longitudinal_vaf_trajectory": "Longitudinal VAF and visit-status timeline; gaps and assay changes break lines",
    })
    role = roles.get(path.stem, kind)
    if path.stem in _LONGITUDINAL_STEMS and path.name not in _LONGITUDINAL_FILES:
        role = kind
    result = {"id": artifact_id(path), "kind": kind, "format": extension, "role": role,
              "result_group_id": artifact_id(path.parent), "available_locally": path.is_file()}
    result.update(_multiomics_summary_binding(path, registered_artifacts))
    result.update(_report_artifact_metadata(path, registered_artifacts))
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
_BIGWIG_COVERAGE_METRICS = frozenset("declared_contigs declared_span_bp stored_bp unstored_bp stored_fraction explicit_zero_bp finite_nonzero_bp stored_nonfinite_bp".split())

_METRICS = frozenset("""
total_partitions positive_partitions positive_fraction copies_per_ul ci95_low ci95_high
copies_per_ul_lower copies_per_ul_upper cell_count volume_ml cells_per_ml concentration
library_size total_counts detected_features missing_fraction missing_count zero_fraction
mean median std variance count n rows features samples sample_count feature_count
baseMean log2FoldChange lfcSE stat pvalue padj total_intervals covered_bp interval_count
mean_width mean_signal signal_mean coverage n_intervals n_features n_samples
estimate lower_95 upper_95 observed_features observed_sum
ms1_scans ms1_points last_rt_seconds mass_tracks detected_features_area_gt_1
zero_area_features total_feature_area median_tic pooled_qc_mean_area
pooled_qc_cv_percent blank_mean_area log2FC SE Tvalue DF adj.pvalue
blank_median_area reference_median_area blank_to_reference_ratio reference_detection_fraction
qc_count_included qc_detected_count qc_detection_fraction qc_cv_before_percent qc_cv_after_percent
qc_relative_drift_before_percent qc_relative_drift_after_percent interior_loocv_relative_rmse
""".split())

_METRIC_LABELS = {
    "blank_median_area": "Median blank injection area per feature; instrument area, not concentration",
    "reference_median_area": "Median declared-reference injection area per feature; instrument area, not concentration",
    "blank_to_reference_ratio": "Blank/reference median area ratio; undefined without positive reference support",
    "reference_detection_fraction": "Fraction of declared-reference injections exceeding the declared area threshold",
    "qc_count_included": "Included pooled-QC injection count per feature",
    "qc_detected_count": "Detected included pooled-QC injection count per feature",
    "qc_detection_fraction": "Detected fraction of included pooled-QC injections per feature",
    "qc_cv_before_percent": "Before-correction detected-QC sample CV (%); undefined with insufficient support",
    "qc_cv_after_percent": "After-correction fitted-QC sample CV (%); not external validation",
    "qc_relative_drift_before_percent": "Before-correction QC order OLS change divided by mean area (%)",
    "qc_relative_drift_after_percent": "After-correction fitted-QC order OLS change divided by mean area (%); not external validation",
    "interior_loocv_relative_rmse": "Held-out interior-QC relative RMSE; QC endpoints are excluded, not external biological validation",
}

_LONGITUDINAL_STEMS = frozenset({
    "cfdna_raw_variants__longitudinal_availability",
    "cfdna_raw_variants__longitudinal_summary",
    "cfdna_raw_variants__longitudinal_sample_summary",
    "cfdna_raw_variants__longitudinal_patient_summary",
    "cfdna_raw_variants__longitudinal_vaf_rows",
    "cfdna_raw_variants__longitudinal_vaf_trajectory",
})
_LONGITUDINAL_FILES = frozenset({
    "cfdna_raw_variants__longitudinal_availability.json",
    "cfdna_raw_variants__longitudinal_summary.csv",
    "cfdna_raw_variants__longitudinal_sample_summary.csv",
    "cfdna_raw_variants__longitudinal_patient_summary.csv",
    "cfdna_raw_variants__longitudinal_vaf_rows.csv",
    "cfdna_raw_variants__longitudinal_vaf_trajectory.png",
})
_VISIT_AVAILABILITY = frozenset({"observed", "qc_failed", "not_collected", "unevaluable",
                                  "unmeasured", "no_variant_rows", "no_usable_vaf"})


def _bounded_regular_content(path: Path, max_bytes: int) -> bytes:
    """Reject linked files/result folders; no path is taken from file content."""
    if path.parent.is_symlink():
        raise ValueError("Unsupported linked result folder.")
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > max_bytes:
        raise ValueError("Unsupported local summary file.")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or opened.st_size > max_bytes or (
                opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
            raise ValueError("Local summary file changed.")
        body = stream.read(max_bytes + 1)
    if len(body) > max_bytes:
        raise ValueError("Local summary exceeds limit.")
    return body


def longitudinal_availability_summary(path: Path, registered_artifacts: Iterable[str | Path] | None) -> dict[str, Any]:
    """Fixed visit aggregates, cross-checked against registered native outputs.

    This is a reported evaluability audit, not a clinical classification. Never
    disclose visit/patient values, thresholds, VAFs, arbitrary categories or prose.
    A filename, isolated JSON count or absent sibling is not sufficient evidence.
    """
    if path.name not in _LONGITUDINAL_FILES or registered_artifacts is None:
        return {}
    audit_path = path.parent / "cfdna_raw_variants__longitudinal_availability.json"
    table_path = path.parent / "cfdna_raw_variants__longitudinal_summary.csv"
    registered = {str(p) for p in registered_artifacts}
    if not {str(path), str(audit_path), str(table_path)}.issubset(registered):
        return {}
    try:
        def unique_object(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("Duplicate native audit field.")
                result[key] = value
            return result
        value = json.loads(_bounded_regular_content(audit_path, 256000), object_pairs_hook=unique_object)
        if not isinstance(value, dict) or value.get("time_mode") not in {"numeric", "date", "categorical"}:
            return {}
        fields = ("n_declared_visits", "n_observed_visits", "n_patients_omitted_by_display_limit")
        if any(type(value.get(k)) is not int or not 0 <= value[k] <= 100000 for k in fields):
            return {}
        counts = value.get("availability_counts")
        if (not isinstance(counts, dict) or not counts or not set(counts).issubset(_VISIT_AVAILABILITY)
                or any(type(v) is not int or v < 0 for v in counts.values())
                or sum(counts.values()) != value["n_declared_visits"]
                or counts.get("observed", 0) != value["n_observed_visits"]):
            return {}
        import io
        reader = csv.DictReader(io.StringIO(_bounded_regular_content(table_path, 32000000).decode("utf-8")))
        header = reader.fieldnames or []
        required = {"patient_id", "sample_id", "availability", "time_mode", "assay_transition"}
        if not required.issubset(header) or len(header) > 2048 or len(set(header)) != len(header):
            return {}
        actual: dict[str, int] = {}
        seen_samples: set[str] = set()
        previous: dict[str, tuple[str, str]] = {}
        patient_visits: dict[str, int] = {}
        changes = {"assay_version_change_visits": 0, "detection_threshold_change_visits": 0,
                   "assay_or_threshold_change_visits": 0}
        rows = 0
        for row in reader:
            rows += 1
            if rows > 100000 or None in row or any(v is None for v in row.values()):
                return {}
            patient, sample = row["patient_id"].strip(), row["sample_id"].strip()
            state, transition = row["availability"], row["assay_transition"]
            if (not patient or not sample or sample in seen_samples or state not in _VISIT_AVAILABILITY
                    or row["time_mode"] != value["time_mode"] or transition not in {"True", "False"}):
                return {}
            seen_samples.add(sample)
            patient_visits[patient] = patient_visits.get(patient, 0) + 1
            actual[state] = actual.get(state, 0) + 1
            version, threshold = row.get("assay_version", "").strip(), row.get("detection_threshold", "").strip()
            prior = previous.get(patient)
            version_changed = prior is not None and version != prior[0]
            threshold_changed = prior is not None and threshold != prior[1]
            if (transition == "True") != (version_changed or threshold_changed):
                return {}
            changes["assay_version_change_visits"] += int(version_changed)
            changes["detection_threshold_change_visits"] += int(threshold_changed)
            changes["assay_or_threshold_change_visits"] += int(version_changed or threshold_changed)
            previous[patient] = (version, threshold)
        if (rows == 0 or not value["n_observed_visits"] or rows != value["n_declared_visits"]
                or actual != {k: v for k, v in counts.items() if v}
                or any(n < 2 for n in patient_visits.values())
                or value["n_patients_omitted_by_display_limit"] > len(patient_visits)):
            return {}
        return {"module": "longitudinal_vaf_trajectory", "time_mode": value["time_mode"],
                **{k: value[k] for k in fields}, "availability_counts": dict(sorted(actual.items())), **changes,
                "assay_version_metadata_present": "assay_version" in header,
                "detection_threshold_metadata_present": "detection_threshold" in header,
                "interpretation_scope": "Declared visit availability, not clinical MRD status or clearance. Uncollected, QC-failed and unevaluable visits are not negative. Missing VAFs are not zero. Gaps and assay/threshold changes break plotted lines; category visits are recorded order, not elapsed time. Patient/visit identities, values, thresholds and treatment records remain local."}
    except (OSError, ValueError, TypeError, UnicodeError, csv.Error):
        return {}


def summarize_table(path: Path, *, max_bytes: int = 32_000_000, max_rows: int = 100000) -> dict[str, Any]:
    """Compute bounded numeric column aggregates locally; never return a row/value list.

    No small-cell categorical counts, identifiers, raw column names, extrema or
    previews are exported. Two or more finite values are needed for a mean/SD.
    Aggregate statistics are useful evidence, not a formal anonymity guarantee.
    """
    metrics_allowed = _METRICS
    if path.stem == "cfdna_raw_browser_tracks__bigwig_coverage":
        metrics_allowed = metrics_allowed | _BIGWIG_COVERAGE_METRICS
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
                if name == "qc_flag" and value in {"saturated; upper bound unbounded", "no positive partitions", "concentration estimated; LoQ not assessed", "quantifiable", "zero observed cells", "counted"}:
                    qc_counts[value] = qc_counts.get(value, 0) + 1
                if name not in metrics_allowed:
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
            if name not in metrics_allowed or acc["text"]:
                continue
            entry: dict[str, Any] = {"field_id": f"column:{index}", "metric": name,
                                     "finite_count": acc["n"], "missing_count": acc["missing"]}
            if name in _METRIC_LABELS:
                entry["scientific_label"] = _METRIC_LABELS[name]
            if acc["n"] >= 2:
                entry.update(mean=round(acc["mean"], 6), standard_deviation=round(math.sqrt(max(0, acc["m2"]) / (acc["n"] - 1)), 6))
            metrics.append(entry)
    result.update(summary_available=True, inspected_rows=rows, column_count=len(header),
                  malformed_rows=malformed, truncated=truncated, metrics=metrics,
                  limitations="Only recognized numeric fields are aggregated across rows. Exact row values, per-run comparisons and extrema cannot be recovered from column means or standard deviations. Use only explicitly returned technical-group metrics. If the requested detail is unavailable, direct the user to the complete local table.")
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



def _lcms_pooled_tic_agreement(text: str, pool_ids: set[str]) -> dict[str, Any]:
    """Compare raw control TIC shapes on a common one-second grid without returning curves or pairs."""
    import numpy as np

    if not 3 <= len(pool_ids) <= 32:
        return {}
    curves = {sample: ([], []) for sample in pool_ids}
    for index, row in enumerate(csv.DictReader(io.StringIO(text)), start=1):
        if index > 100000:
            return {}
        sample = row["sample_id"]
        if sample not in curves:
            continue
        rt, intensity = float(row["rt_seconds"]), float(row["tic"])
        times, values = curves[sample]
        if not math.isfinite(rt) or not math.isfinite(intensity) or intensity < 0 or (times and rt <= times[-1]):
            return {}
        times.append(rt)
        values.append(intensity)
    if any(len(times) < 3 for times, _ in curves.values()):
        return {}
    first = math.ceil(max(times[0] for times, _ in curves.values()))
    last = math.floor(min(times[-1] for times, _ in curves.values()))
    if not 30 <= last - first + 1 <= 14400:
        return {}
    grid = np.arange(first, last + 1)
    signals = np.array([np.interp(grid, times, values) for times, values in curves.values()])
    if not np.all(np.ptp(signals, axis=1) > 0):
        return {}
    correlations = np.corrcoef(signals)[np.triu_indices(len(signals), 1)]
    if not np.isfinite(correlations).all():
        return {}
    # Coarse outward bins describe the spread without publishing an individual pair's exact value.
    correlations = np.clip(correlations, -1, 1)
    return {"pooled_qc_pairs": len(correlations), "common_grid_seconds": len(grid),
            "mean_pairwise_pearson_r": round(float(correlations.mean()), 3),
            "pairwise_r_span_outward_tenths": [math.floor(float(correlations.min()) * 10) / 10,
                                               math.ceil(float(correlations.max()) * 10) / 10],
            "scope": "Descriptive Pearson correlation of chromatogram shape on the common one-second retention-time grid, with linear interpolation and no peak realignment. No pass/fail threshold is defined. This does not evaluate feature-wise precision or verify retention-time alignment."}


def _lcms_control_detection(path: Path, registered_artifacts: Iterable[str | Path] | None) -> dict[str, Any]:
    """Summarize native control detections without returning injection or feature rows."""
    names = {"summary.json", "sample_qc.csv", "feature_qc.csv"}
    if path.name not in names | {"tic.csv", "tic.png"} or registered_artifacts is None:
        return {}
    folder = path.parent
    registered = set(map(str, registered_artifacts))
    if str(path) not in registered or not {str(folder / name) for name in names}.issubset(registered):
        return {}
    try:
        marker = json.loads(_bounded_regular_content(folder / ".complete.json", 64000))
        if marker.get("engine") != "lcms_feature_extraction" or marker.get("version") != 1:
            return {}
        hashes = marker["artifact_sha256"]

        def checked_text(name: str, limit: int) -> str:
            body = _bounded_regular_content(folder / name, limit)
            if hashlib.sha256(body).hexdigest() != hashes[name]:
                raise ValueError("LC-MS control summary receipt mismatch")
            return body.decode("utf-8")

        summary = json.loads(checked_text("summary.json", 256000))
        if summary.get("engine") != "lcms_feature_extraction":
            return {}
        feature_count = summary["feature_count"]
        if type(feature_count) is not int or not 2 <= feature_count <= 100000:
            return {}
        runs = list(csv.DictReader(io.StringIO(checked_text("sample_qc.csv", 256000))))
        if len(runs) != summary["sample_count"] or not 1 <= len(runs) <= 32:
            return {}
        blank = []
        pool = []
        for row in runs:
            role = row["role"]
            if role == "biological":
                continue
            if role not in {"blank", "pooled_qc"} or any(row.get(k) for k in ("patient_id", "draw_id", "aliquot_id")):
                return {}
            detections = int(row["detected_features_area_gt_1"])
            if not 0 <= detections <= feature_count:
                return {}
            (blank if role == "blank" else pool).append(detections)
        if len(blank) != summary["blank_count"] or len(pool) != summary["pooled_qc_count"]:
            return {}
        result = {}
        if len(pool) >= 2:
            result["pooled_qc_injections"] = len(pool)
            result["mean_detected_features_per_pooled_qc_injection_area_gt_1"] = round(sum(pool) / len(pool), 3)
        if len(pool) >= 3 and sum(pool) > 0:
            mean = sum(pool) / len(pool)
            result["pooled_qc_detection_count_cv_percent"] = round(
                math.sqrt(sum((value - mean) ** 2 for value in pool) / (len(pool) - 1)) / mean * 100, 3)
            result["detection_count_cv_scope"] = "Sample CV of per-injection detection yield only; it does not measure chromatogram shape or feature-area precision."
            pool_rows = [r for r in runs if r["role"] == "pooled_qc"]
            pool_names = {r.get("qc_pool_id") for r in pool_rows}
            ids = {r.get("sample_id") for r in pool_rows}
            if (len(pool_names) == 1 and all(pool_names) and len(ids) == len(pool) and all(ids)
                    and str(folder / "tic.csv") in registered):
                try:
                    agreement = _lcms_pooled_tic_agreement(checked_text("tic.csv", 32000000), ids)
                except (OSError, ValueError, TypeError, KeyError, UnicodeError, csv.Error):
                    agreement = {}
                if agreement:
                    result["same_pool_raw_tic_agreement"] = agreement

        if blank:
            features = csv.DictReader(io.StringIO(checked_text("feature_qc.csv", 32000000)))
            observed = 0
            detected = 0
            for observed, row in enumerate(features, start=1):
                value = float(row["blank_mean_area"])
                if observed > feature_count or not math.isfinite(value) or value < 0:
                    return {}
                detected += int(value > 1)
            if observed != feature_count or (len(blank) == 1 and detected != blank[0]):
                return {}
            result["blank_injections"] = len(blank)
            result["features_with_mean_blank_area_gt_1"] = detected
        if len(blank) == 1 and len(pool) >= 2:
            mean_qc = result["mean_detected_features_per_pooled_qc_injection_area_gt_1"]
            result["measured_comparison"] = (
                f"At area > 1 the extraction blank had {detected:,} detected MS1 features, compared with "
                f"a mean of {mean_qc:,.2f} per pooled QC injection (n = {len(pool)})."
            )
        if result:
            result["scope"] = (
                "Fixed technical QC only. Count features whose mean area across all blanks exceeds 1. "
                "With exactly one blank this equals its detection count. The pooled-QC value is the mean "
                "detected-feature count across repeated control injections. Individual QC counts and their "
                "range are unavailable; do not estimate them from aggregate means or standard deviations. "
                "Detection counts describe feature coverage. They do not establish repeatability or retention-time "
                "stability. Where available, quote the directly measured QC count CV and pooled-TIC correlation span. A count CV cannot establish chromatographic agreement; without TIC agreement statistics, no chromatographic consistency classification is supported."
            )
        return result
    except (OSError, ValueError, TypeError, AttributeError, KeyError, UnicodeError, csv.Error):
        return {}


def summarize_artifact(path: Path, *, registered_artifacts: Iterable[str | Path] | None = None) -> dict[str, Any]:
    if registered_artifacts is not None:
        registered_artifacts = tuple(registered_artifacts)
    metadata = artifact_metadata(path, registered_artifacts=registered_artifacts)
    control_summary = _lcms_control_detection(path, registered_artifacts)
    if control_summary:
        metadata["technical_control_detection"] = control_summary
        if path.name == "tic.png" and "same_pool_raw_tic_agreement" in control_summary:
            return {**metadata, "summary_available": True, "summary": control_summary["same_pool_raw_tic_agreement"],
                    "summary_scope": "Verified numeric TIC-profile comparison; image content stays local.",
                    "records_disclosed": False}
    if path.stem in _LONGITUDINAL_STEMS:
        summary = longitudinal_availability_summary(path, registered_artifacts)
        if summary:
            return {**metadata, "summary_available": True, "summary": summary,
                    "summary_scope": "validated registered longitudinal availability aggregates only",
                    "records_disclosed": False}
        return {**metadata, "summary_available": False, "records_disclosed": False,
                "reason": "registered_longitudinal_audit_unavailable_or_inconsistent",
                "next_action": "Use the registered local trajectory and tables by ID without inventing visit status; review unavailable audit evidence locally. Do not rerun a completed analysis solely because this aggregate is unavailable."}
    if path.suffix.lower() in {".csv", ".tsv"}:
        try:
            result = {**summarize_table(path), **metadata}
            if metadata.get("aggregate_summary_artifact_id"):
                result["next_action"] = "Read aggregate_summary_artifact_id for this task's model evaluation. This table is not a substitute for the current run's aggregate evaluation; do not borrow metrics from another result group or rerun completed analysis."
            return result
        except (OSError, ValueError, csv.Error, UnicodeError, OverflowError):
            return {**metadata, "summary_available": False, "reason": "local_summary_failed",
                    "next_action": "Review the file locally; no file contents or error records were sent."}
    if path.suffix.lower() == ".json" and path.stat().st_size <= 256000:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if path.name == "model.json":
                own_summary = independent_length_model_summary(value)
                if own_summary:
                    return {**metadata, "summary_available": True, "summary": own_summary,
                            "summary_scope": "allowlisted owned-model engineering fields only", "records_disclosed": False}
            if path.name == "prediction_study_summary.json" and isinstance(value, dict):
                summary = {k: value[k] for k in ("train_samples", "validation_samples", "input_features",
                           "selected_feature_budget", "train_positive", "validation_positive", "specificity_target")
                           if type(value.get(k)) in (int, float) and math.isfinite(value[k])}
                if value.get("chosen_model") in {"logistic", "rbf_svm", "random_forest"}:
                    summary["chosen_model"] = value["chosen_model"]
                summary.update(prediction_metric_summary(path, value))
                return {**metadata, "summary_available": True, "summary": summary,
                        "records_disclosed": False}
            summary = (scientific_method_summary(value) if path.name == "summary.json" else {}) or (count_model_diagnostics(value) if path.name == "model_diagnostics.json" else {}) or aggregate_context(value)
            if summary:
                result = {**metadata, "summary_available": True, "summary": summary,
                          "summary_scope": "allowlisted local aggregate fields only", "records_disclosed": False}
                if metadata.get("aggregate_summary_artifact_id"):
                    result["next_action"] = "Use only these measured aggregates for this task_key/result_group_id. Keep other runs' metrics separate; do not infer unavailable metrics, clinical performance or evaluation denominators."
                return result
        except (OSError, ValueError):
            pass
    # Markdown/JSON may contain raw tables, sequences or copied logs. A suffix or
    # a filename containing 'summary' is not evidence that its contents are safe.
    return {**metadata, "summary_available": False, "records_disclosed": False,
            "reason": "content_retained_in_local_viewer",
            "next_action": ("Read aggregate_summary_artifact_id for this task_key/result_group_id. This local artifact is not model-performance evidence. Do not borrow numbers from earlier runs, infer unavailable metrics or rerun completed analysis."
                            if metadata.get("aggregate_summary_artifact_id") else
                            "This report explicitly references embedded_artifact_ids. Read those registered results for aggregate evidence; "
                            "its different storage result_group_id does not break that recorded relationship. Do not rerun analysis."
                            if metadata.get("embedded_artifact_ids") else
                            "Use a registered aggregate summary or numeric result table from this result group; embed this artifact locally by ID. If current evidence remains unavailable, state that limit instead of borrowing older metrics, inventing a scientific failure or rerunning completed analysis.")}


def independent_length_model_summary(value: Any) -> dict[str, Any]:
    """Fixed own-model counts and scope; never registration, weights or labels."""
    if (not isinstance(value, dict) or value.get("resource_kind") != "project_independent_trained_length_regressor"
            or value.get("architecture") != "project_length_mlp_two_hidden_relu_sigmoid_v1"
            or value.get("source_kind") not in {"observed_research", "synthetic_reference"}):
        return {}
    diagnostic = value.get("diagnostics")
    if not isinstance(diagnostic, dict) or diagnostic.get("subject_disjoint") is not True:
        return {}
    train, valid = diagnostic.get("training_ids"), diagnostic.get("validation_ids")
    if not isinstance(train, list) or not isinstance(valid, list):
        return {}
    return {"method_id": "fragment_length_tumor_fraction", "resource_kind": value["resource_kind"],
            "validation_level": "V1", "training_sample_count": len(train), "validation_sample_count": len(valid),
            "subject_disjoint": True, "normalization_fitted_on": "training_only",
            "synthetic_engineering_only": value["source_kind"] == "synthetic_reference",
            "interpretation_scope": "Owned fixed numeric model and training diagnostics only; no independent patient accuracy, clinical calibration, confidence interval or MRD LoD. All sample/subject IDs, labels, protocol text and model arrays remain local."}


def scientific_method_summary(value: Any) -> dict[str, Any]:
    """Reviewed method-level evidence, never manifests, row IDs or fit logs."""
    if not isinstance(value, dict):
        return {}
    method = value.get("method_id", value.get("engine"))
    allowed = {"cfdna_size_deconvolution", "lcms_feature_extraction", "lcms_qc_postprocessing", "assay_qc_followup", "proteomics_feature_statistics", "cfrna_peak_calling", "multiomics_factor_model", "multiomics_supervised_integration", "cfrna_target_sequence_detection", "ddpcr_clustering", "fragmentation_cell_origin", "tumor_informed_cna_monitoring", "fragment_length_tumor_fraction", "ctdna_read_error_model", "cfrna_exai", "cfrna_genellm"}
    if not isinstance(method, str) or method not in allowed:
        return {}
    result: dict[str, Any] = {"method_id": method}
    if isinstance(value.get("validation_level"), str) and value["validation_level"] in {"V0", "V1", "V2", "V3", "V4"}:
        result["validation_level"] = value["validation_level"]
    def numbers(source: Any, fields: tuple[str, ...]):
        if not isinstance(source, dict):
            return {}
        return {k: source[k] for k in fields if type(source.get(k)) in (int, float, bool) and math.isfinite(source[k])}
    if method == "cfdna_size_deconvolution":
        diagnostic = value.get("diagnostics", {})
        result["fit_diagnostics"] = numbers(diagnostic, ("success", "nfev", "chi_square_objective", "aic", "bic",
            "unpenalized_rmse_percent", "high_local_correlation_count", "correlation_warning_threshold"))
        parameters = value.get("parameters", {})
        if isinstance(parameters, dict):
            if isinstance(parameters.get("variant"), str) and parameters["variant"] in {"ordinary", "constrained", "author_l2"}:
                result["variant"] = parameters["variant"]
            centers = parameters.get("centers_bp")
            if isinstance(centers, list) and len(centers) <= 32 and all(type(v) is int for v in centers):
                result["component_count"] = len(centers)
        result["rmse_units"] = "percentage points of frequency per 1 bp bin"
        result["interpretation_scope"] = "Local numerical fit to one declared histogram; component areas are not tumour fractions or patient-level diagnostic probabilities. Local covariance is not independent validation."
    elif method == "lcms_feature_extraction":
        result.update(numbers(value, ("sample_count", "feature_count", "preferred_feature_count", "blank_count", "pooled_qc_count")))
        failed = value.get("alignment_failed_samples")
        if isinstance(failed, list):
            result["alignment_failed_count"] = len(failed)
        result["interpretation_scope"] = "Descriptive unidentified MS1 features. Detector area is not concentration; no chemical identification, blank filtering, drift correction or clinical classifier is implied."
    elif method == "lcms_qc_postprocessing":
        result.update(numbers(value, ("sample_count", "feature_count", "retained_feature_count", "corrected_feature_count", "blank_filter_applied", "drift_correction_applied")))
        result["interpretation_scope"] = "Separate independent technical MS1 blank/drift diagnostics and explicitly selected QC-only preprocessing. Original tables remain unchanged. Unknown identity, unsupported order and missing signal are not imputed; no chemical or clinical validation. All injection/feature identities and individual areas remain local."
    elif method == "assay_qc_followup":
        result.update(numbers(value, ("sample_count", "feature_count", "parent_refitted", "mean_missing_fraction", "entirely_missing_samples")))
        result["interpretation_scope"] = "Separate descriptive visualization of verified completed QC without re-quantification or refitting. Missing measurements remain distinct from zeros. Sample/feature identities and individual measurements remain local."
    elif method == "tumor_informed_cna_monitoring":
        result.update(numbers(value, ("query_count", "conditional_fraction_count")))
        result["interpretation_scope"] = "Independent V1 matched CNA similarity. Conditional fraction inherits an assessed baseline fraction and preserved CNA evolution. Original SVM, positivity, cancer probability and clinical LoD are withheld. Patient identities, raw profiles and clone records stay local."
    elif method == "ctdna_read_error_model":
        result.update(numbers(value, ("validation_observation_count",)))
        parameters = value.get("parameters", {})
        if isinstance(parameters, dict) and parameters.get("mode") in {"train_background", "infer_snv"}:
            result["mode"] = parameters["mode"]
        result["indel_available"] = False
        result["clinical_tumor_fraction"] = None
        result["interpretation_scope"] = "Independent V1 neural background and registered SNV likelihood research. Source-model mixture parameters are not clinical tumour fractions; unsampled background validation is not MRD LoD or clinical performance. Molecules, sequences, sample/patient identities and fitted numeric model stay local."
    elif method == "cfrna_exai":
        result.update(numbers(value, ("sample_count", "feature_count", "embedding_dimensions", "clinical_score_exposed")))
        result["interpretation_scope"] = "Original Exai smRNA reference representations under a current reviewed host scope. Known/unknown overlap remains reference-only; reconstruction error is not a cancer score or independent assay validation. All identities, source/weight hashes and conditioning fields stay local."
    elif method == "cfrna_genellm":
        result.update(numbers(value, ("sample_count", "clinical_validation")))
        result["clinical_probability"] = None
        result["interpretation_scope"] = "Bounded original cfRNA read representation under current reviewed host scope. A selected prefix is not a whole assay; optional research scores are uncalibrated and not clinical probabilities. Raw reads, identities, resources and per-sample cluster vectors stay local."
    elif method == "fragment_length_tumor_fraction":
        result.update(numbers(value, ("samples", "feature_dimensions", "point_estimates_available")))
        state = value.get("execution_state")
        if state in {"research_complete", "research_QC_limited"}:
            result["execution_state"] = state
        if value.get("resource_kind") == "project_independent_trained_length_regressor":
            result["resource_kind"] = value["resource_kind"]
            result["synthetic_engineering_only"] = value.get("source_kind") == "synthetic_reference"
            result["interpretation_scope"] = "Frozen project-owned independent length regressor under a separate inference purpose. Synthetic points are withheld. Observed research points retain low-coverage/range limitations; no independent patient accuracy, clinical calibration, confidence interval or MRD LoD. Source IDs, labels, protocol text and numeric model arrays remain local."
        else:
            result["interpretation_scope"] = "Non-default Fragle original-resource research under a separately reviewed host scope. Low-coverage primary TF points are withheld; internal raw conformity scores are not qualified estimates. Independent labels, calibration, confidence intervals and MRD LoD remain unavailable. IDs and weights stay local."
    elif method == "ddpcr_clustering":
        result.update(numbers(value, ("well_count", "input_well_count", "sample_well_count", "control_well_count",
                                      "sample_droplet_count", "controls_ready", "event_count", "target_count", "accepted_for_quantification")))
        result["human_review_completed"] = False
        result["interpretation_scope"] = "well_count counts sample wells only. Control wells are used separately to assess calibration. Experimental V1 amplitude clustering suggestions only. Rain, ambiguity and unresolved labels require actual human review. No concentration, accepted target counts, independent molecules, cancer diagnosis or MRD status is established. Well identities and droplet records remain local."
    elif method == "fragmentation_cell_origin":
        result.update(numbers(value, ("sample_count", "gene_count", "reference_cell_count", "matched_genes")))
        result["interpretation_scope"] = "Experimental V1 cfDNA WPS/FFT correlation ranks against an explicit expression reference. Ranks are not composition percentages, tumour primary site or metastasis. Uncertainty is conditional gene resampling, not independent patient or clinical validation. Identities, reference labels and individual ranks remain local."
    elif method == "cfrna_target_sequence_detection":
        result.update(numbers(value, ("input_pairs", "clinical_inference", "synthetic_engineering_only")))
        result["candidate_counts"] = numbers(value.get("candidate_counts"), ("epitope", "fusion"))
        if value.get("detection_status") in {"candidate_support", "no_reportable_candidate_support"}:
            result["detection_status"] = value["detection_status"]
        result["independent_molecule_support"] = None
        result["interpretation_scope"] = "Source-derived experimental V1 sequencing evidence. Reads and read pairs are not independent molecules; no somatic status, antigen presentation, cancer diagnosis or treatment utility. Negative support does not establish tumour absence. All identities, sequences, annotations, hashes and mapping logs remain local."
    elif method == "cfrna_peak_calling":
        result.update(numbers(value, ("consensus_regions", "sample_count", "reference_transcripts")))
        discovery = value.get("discovery_samples")
        if isinstance(discovery, list):
            result["discovery_sample_count"] = len(discovery)
        if value.get("algorithm_profile") == "cfpeak_source_core_2525d38_v2":
            result["algorithm_profile"] = value["algorithm_profile"]
            if value.get("assignment_strategy") in {"already_unit_assigned", "clam_source_window_2525d38_v2"}:
                result["assignment_strategy"] = value["assignment_strategy"]
            result.update(numbers(value, ("selected_unit_alignments", "called_sample_peak_intervals")))
            if "consensus_regions" in result:
                result["frozen_exact_intervals"] = result["consensus_regions"]
            result["synthetic_engineering_only"] = value.get("source_kind") == "synthetic_fixture"
            result["interpretation_scope"] = "Explicit source-convention transcript core; fixed original-function numerical comparisons have a separate scoped V2 receipt. Submitted assays remain V1 experimental. Exact discovered-interval freezing is not author consensus. Bernoulli selected alignments are not conserved per-read probability mass or independent molecules. No CNN, complete raw pipeline, clinical or independent-patient validation. Identities, coordinates, assignments, references and individual counts stay local."
        else:
            result["interpretation_scope"] = "V1 independent transcript-aligned core only; no CNN or full cfPeak correspondence, real-library or clinical validation."
    elif method in {"multiomics_factor_model", "multiomics_supervised_integration"}:
        result.update(numbers(value, ("training_pairs", "paired_rows", "view_count", "component_count")))
        result["synthetic_engineering_only"] = value.get("source_kind") == "synthetic_fixture"
        evaluation = value.get("evaluation", {})
        if isinstance(evaluation, dict):
            result["evaluation"] = numbers(evaluation, ("converged", "accuracy", "balanced_accuracy", "evaluated_pairs", "correct_count", "unclassified_count", "held_out_pairs", "model_updated_on_heldout"))
            scope = evaluation.get("scope")
            if isinstance(scope, str) and scope in {"train_only_discovery", "held_out", "training_resubstitution", "train_with_frozen_held_out_factors"}:
                result["evaluation_scope"] = scope
        if value.get("prediction_vote") in {"majority", "training_correlation_weighted"}:
            result["prediction_vote"] = value["prediction_vote"]
        if value.get("infer_heldout_factors") is True:
            result["infer_heldout_factors"] = True
        result["interpretation_scope"] = "Explicit paired molecular research only. Native single-group Gaussian training has scoped V2 references; frozen held-out Gaussian factor inference and training-correlation-weighted DIABLO votes are independent V1 extensions. Held-out factors condition on fixed training preprocessing, loadings and noise; their mean-field variance is not clinical uncertainty. Votes are not calibrated probabilities. Synthetic engineering is not real-assay acceptance; no causal or clinical claims. All patient identities, labels, features, fold assignments and model arrays remain local."
    else:
        diagnostic = value.get("diagnostics", {})
        result.update(numbers(diagnostic, ("biological_subjects", "runs", "technical_repeats", "contrast_family_size", "estimable_contrasts", "requested_contrasts")))
        if isinstance(diagnostic, dict) and isinstance(diagnostic.get("branch"), str) and diagnostic["branch"] in {"independent_no_technical_repeats", "independent_balanced_technical_repeats", "paired", "time_course", "unbalanced_technical_repeats", "controlled_mixture_validation"}:
            result["branch"] = diagnostic["branch"]
        if isinstance(diagnostic, dict):
            failures = diagnostic.get("protein_failures")
            if isinstance(failures, dict):
                result["proteins_with_no_residual_df"] = sum(
                    reason == "The original fixed GROUP/SUBJECT design has no positive contrast residual DF."
                    for reason in failures.values()
                )
            state = diagnostic.get("execution_state")
            if isinstance(state, str) and state in {"complete", "partial", "no_estimable_contrasts"}:
                result["execution_state"] = state
            scope = diagnostic.get("sample_scope")
            if isinstance(scope, str) and scope in {"biological_research", "controlled_mixture_validation"}:
                result["sample_scope"] = scope
            if scope == "controlled_mixture_validation":
                result.update(numbers(diagnostic, ("source_label_count", "controlled_mixtures")))
        result["interpretation_scope"] = "Submitted feature-level assays remain V1 and are not reference-compared by this run. Scoped method references passed 8 original-default cases and 2 paired/time cases under separately declared sharper controls on the same original models; original-default strict p/q failures remain recorded. Complete unequal-repeat correspondence, canonical real-plasma validation and clinical validation remain pending. No-estimable outcomes are diagnostic only; controlled mixtures support technical differences, not population inference. No clinical prediction."
        conversion=value.get('conversion')
        if isinstance(conversion,dict) and conversion.get('profile')=='dia_openswath':
            result['conversion_profile']='dia_openswath'
            result['interpretation_scope']+=' This bounded OpenSWATH transition-area converter is independent V1 and outside those earlier converter references. Missing/filtered cells remain NA; original transition IDs and unknown product charge are retained. No upstream search or identification was run.'
    return result


def _safe_method_prerequisite(value: Any) -> str:
    """Schema errors can include original rows; only their local UI keeps them."""
    text = str(value)
    if "input_value=" in text or "input_type=" in text or "validation error" in text.lower():
        return "The method contract has a field/type or scientific declaration mismatch. Review its detailed local error; no analysis was run."
    if text.startswith(("could not convert", "invalid literal")):
        return "The scientific input contains an invalid numeric value. Review the local input; raw values are withheld."
    return redact_text(text)


def method_contract_diagnostic(code: Any, details: Any = None) -> dict[str, Any]:
    """Closed diagnostic vocabulary; never forward exception text or labels."""
    if code != "contrast_condition_coverage_mismatch":
        return {}
    safe = {key: details[key] for key in ("declared_condition_count", "contrast_count", "mismatched_contrast_count")
            if isinstance(details, dict) and type(details.get(key)) is int and 0 <= details[key] <= 100000}
    return {"diagnostic_code": code, "diagnostic_details": safe,
            "error_category": "input_contract", "analysis_started": False,
            "next_action": "Correct the explicit named contrasts so each maps every declared condition exactly once, including zero weights for uninvolved conditions. Preserve the user's scientific contrast design; do not infer missing weights or silently alter it. Inspect the corrected contract before execution. This is an input-contract rejection, not fitted-model nonestimability or a scientific finding."}


_INTAKE_COUNTS = {
    "scored_interval_records": {"numeric_signal_valid_count", "missing_signal_count", "invalid_signal_count", "duplicate_interval_record_count"},
    "interval_signal_matrix": {"sample_column_count", "numeric_signal_valid_count", "missing_signal_count", "invalid_signal_count", "duplicate_interval_record_count"},
    "numeric_matrix": {"sample_column_count", "unique_feature_count", "duplicate_feature_row_count", "empty_feature_id_count"},
    "capture_panel": {"unique_target_count", "duplicate_target_row_count", "declared_library_count", "negative_control_target_count",
                      "matching_matrix_count", "matched_target_count", "unmatched_target_count", "matrix_features_outside_panel_count", "negative_control_targets_present_count"},
    "sample_hierarchy": {"patient_count", "patient_draw_count", "patients_with_repeated_draws_count", "missing_patient_or_draw_count",
                         "duplicate_hierarchy_record_count", "sample_id_count", "aliquot_id_count", "batch_label_count"},
    "mark_hierarchy": {"patient_count", "patient_draw_count", "patients_with_repeated_draws_count", "missing_patient_or_draw_count",
                       "duplicate_hierarchy_record_count", "mark_count", "patient_draws_with_multiple_marks_count", "distinct_replicate_label_count", "control_role_supplied_count", "reference_build_label_count"},
    "mrd_design_metadata": set(),
    "platelet_handling_metadata": {"unique_sample_count", "duplicate_sample_record_count", "drug_exposure_unknown_count"},
    "breakend_metadata": {"patient_count", "patient_draw_count", "invalid_breakend_record_count", "structural_junction_group_count",
                          "reciprocal_duplicate_group_count", "reciprocal_duplicate_record_count", "uncovered_record_count",
                          "molecule_count_fields_evaluable_record_count", "shared_marker_record_count", "copy_number_unknown_record_count"},
    "paired_fluid_metadata": {"patient_count", "patients_with_plasma_and_urine_count", "patients_with_synchronous_pair_count",
                              "patients_with_only_asynchronous_pairs_count", "synchronous_pair_count", "asynchronous_pair_count",
                              "same_allowlisted_unit_pair_count", "different_allowlisted_unit_pair_count", "unknown_unit_pair_count",
                              "unknown_fluid_record_count", "unknown_unit_record_count", "missing_draw_day_count", "renal_context_unknown_count"},
}
_INTAKE_FLAGS = {
    "numeric_matrix": {"all_supplied_values_nonnegative_integers"},
    "capture_panel": {"negative_control_flags_valid"},
    "mrd_design_metadata": {"plasma_volume_supplied", "plasma_volume_valid", "input_mass_supplied", "input_mass_valid",
                            "tracked_loci_supplied", "tracked_loci_valid", "unique_molecules_supplied", "unique_molecules_valid",
                            "negative_mutants_supplied", "negative_mutants_valid", "negative_molecules_supplied", "negative_molecules_valid",
                            "negative_numerator_within_denominator", "matched_wbc_available", "matched_wbc_declaration_unknown",
                            "recovery_efficiency_missing", "recovery_efficiency_valid"},
}
_INTAKE_AGGREGATES = {
    "numeric_matrix": {"numeric_values"}, "capture_panel": {"negative_control_values"},
    "platelet_handling_metadata": {"purity_percent", "processing_hours", "activation_marker"},
    "paired_fluid_metadata": {"processing_hours"},
}


def source_intake_review_summary(value: Any) -> dict[str, Any]:
    """Exact role schema only; no generic dict/record/string pass-through.

    A structural convention does not establish assay provenance, task readiness,
    clinical truth or permission. In particular, MRD design rows expose flags
    only, never scalar protocol inputs, regardless of the number of rows.
    """
    statuses = {"complete", "invalid_budget", "source_unavailable", "source_changed", "cancelled", "bounded_review_incomplete"}
    if (not isinstance(value, dict) or value.get("schema") != "liquid_source_intake_review_v1"
            or not isinstance(value.get("status"), str) or value["status"] not in statuses
            or any(value.get(k) is not False for k in ("analysis_started", "scientific_provenance_validated", "individual_records_disclosed"))):
        return {}
    def count(item):
        return type(item) is int and 0 <= item <= 2**53 - 1
    def finite(item):
        try:
            return type(item) in (int, float) and math.isfinite(item)
        except OverflowError:
            return False
    result = {"schema": "liquid_source_intake_review_v1", "status": value["status"],
              "analysis_started": False, "scientific_provenance_validated": False, "individual_records_disclosed": False,
              "interpretation_scope": "Read-only bounded structural metadata review. All identities, raw rows, sequences, dates, paths and arbitrary labels remain local. Recognized roles describe supplied table conventions, not verified assay provenance, scientific validity, compatible task readiness or clinical truth. Missing data are not zero or negative evidence."}
    top_counts = {"candidate_file_count", "recognized_file_count", "unrecognized_file_count", "rejected_file_count", "unsafe_alias_count"}
    result.update({k: value[k] for k in top_counts if count(value.get(k))})
    if type(value.get("scan_depth_limit_reached")) is bool:
        result["scan_depth_limit_reached"] = value["scan_depth_limit_reached"]
    raw = value.get("reviews")
    if not isinstance(raw, list) or len(raw) > 32:
        return {}
    result["reviews"] = []
    if value["status"] != "complete":
        return result
    for row in raw:
        if (not isinstance(row, dict) or not isinstance(row.get("role"), str) or row["role"] not in _INTAKE_COUNTS
                or not count(row.get("row_count")) or row["row_count"] > 100000
                or row.get("structural_schema_recognized") is not True):
            continue
        role = row["role"]
        reviewed = {"role": role, "row_count": row["row_count"], "structural_schema_recognized": True}
        if role == "numeric_matrix":
            reviewed["interpretation_scope"] = "Opaque feature-by-column numeric structure only; counts/integer values do not establish cfRNA, assay identity, independent patients, molecular provenance or a valid MRD measurement."
        elif role in {"scored_interval_records", "interval_signal_matrix"}:
            reviewed["interpretation_scope"] = "Bounded scored interval text structure only. Coordinates, record names and individual signal values remain local. Numeric fields do not establish assay identity, standard BED score validity, enrichment scale, independent samples, calibrated composition or task readiness."
        elif role == "paired_fluid_metadata":
            reviewed["interpretation_scope"] = "Unit pair counts cover all within-patient plasma-by-urine record pairs, not only synchronous draws. Synchronous/asynchronous day pairs are counted separately. Equal allowlisted units do not establish comparable thresholds, calibration or interchangeable biofluids. Individual dates, concentrations and renal-context values remain local."
        reviewed.update({k: row[k] for k in _INTAKE_COUNTS[role] if count(row.get(k))})
        reviewed.update({k: row[k] for k in _INTAKE_FLAGS.get(role, ()) if type(row.get(k)) is bool})
        for field in _INTAKE_AGGREGATES.get(role, ()):
            item = row.get(field)
            names = {"supplied_count", "valid_count", "missing_count", "invalid_count"}
            if (not isinstance(item, dict) or any(not count(item.get(k)) for k in names)
                    or item["supplied_count"] != item["valid_count"] + item["invalid_count"]):
                continue
            summary = {k: item[k] for k in names}
            # Defence in depth for source-side distinct-sample/feature gates.
            # A model or stale helper must not turn a single record into a mean.
            supported = (item["valid_count"] >= 2 and row["row_count"] >= 2)
            if role == "numeric_matrix":
                supported = supported and reviewed.get("sample_column_count", 0) >= 2
            elif role == "capture_panel":
                supported = supported and reviewed.get("negative_control_targets_present_count", 0) >= 2
            elif role == "platelet_handling_metadata":
                supported = supported and reviewed.get("unique_sample_count", 0) >= 2
            elif role == "paired_fluid_metadata":
                supported = supported and reviewed.get("patient_count", 0) >= 2
            if supported and finite(item.get("mean")) and finite(item.get("sample_sd")) and item["sample_sd"] >= 0:
                summary.update(mean=item["mean"], sample_sd=item["sample_sd"])
            reviewed[field] = summary
        result["reviews"].append(reviewed)
    return result


def scientific_method_diagnostics(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """Non-executable capability facts; exception strings never leave the host."""
    from .data_state import SCIENTIFIC_METHOD_IDS
    messages = {
        "unreleased_cnn_execution": "The cfPeak CNN product workflow is not delivered. Supplying data or reviewed weight rights cannot enable it: implementation and input/class-semantic acceptance are still required. No executable task was created.",
        "unsupported_execution_route": "This declared method has no implemented product adapter. Guidance is available, but it cannot be planned or launched as an analysis task.",
        "host_resource_review_required": "The declared research route requires an exact host-reviewed resource capability. A model-supplied contract cannot grant rights; review the local resource diagnostic.",
        "multiomics_incomplete_views": "The complete-view gate found missing measurements or an absent view among the registered training or held-out pairs. Every requested pair must have measurements for every feature in every view. Check the local view matrices and pairing table before planning DIABLO.",
        "multiomics_unknown_view_ids": "The pairing table contains view IDs that do not match the declared molecular views. Match the declared view keys to the exact view_id entries in the local pairing table before planning integration.",
        "multiomics_duplicate_pairing": "The pairing table contains duplicate pair, sample or aliquot registrations within a view. Review the local registrations before planning integration.",
        "input_or_resource_validation_required": "The method's current input or resource validation failed. Review the precise local declaration, integrity and prerequisite diagnostic; no executable task was created.",
        "contrast_condition_coverage_mismatch": "The proteomics named contrasts do not explicitly cover every declared condition. No executable task was created; this is a contract diagnostic, not fitted-model nonestimability.",
    }
    records = evidence.get("scientific_method_contracts")
    if not isinstance(records, list):
        return []
    result = []
    for row in records[:32]:
        if (not isinstance(row, dict) or row.get("schema") != "scientific_method_diagnostic.v1"
                or row.get("status") != "invalid" or row.get("execution_ready") is not False
                or "task_key" in row):
            continue
        code = row.get("diagnostic_code")
        if not isinstance(code, str) or code not in messages:
            continue
        diagnostic = {"schema": "scientific_method_diagnostic.v1", "execution_ready": False,
                      "diagnostic_code": code, "explanation": messages[code]}
        if code == "contrast_condition_coverage_mismatch":
            diagnostic.update(method_contract_diagnostic(code, row.get("diagnostic_details")))
        method_id = row.get("method_id")
        if isinstance(method_id, str) and method_id in SCIENTIFIC_METHOD_IDS:
            diagnostic["method_id"] = method_id
        result.append(diagnostic)
    return result


_EXECUTION_FAILURE_CATEGORIES = {
    "cancelled": ("execution_cancelled", "The scientific task was cancelled before completion."),
    "missing_fasta": ("reference_fasta_required", "The scientific task requires a reference FASTA."),
    "permission_denied": ("local_permission_denied", "A required local resource could not be accessed with current permissions."),
    "auth": ("provider_authentication_failed", "The task reported an explicit provider authentication or authorization failure."),
    "missing_dependency": ("runtime_dependency_required", "A required runtime dependency is unavailable."),
    "device_unavailable": ("runtime_device_unavailable", "The requested execution device is unavailable or exhausted its memory."),
    "transient_runtime": ("runtime_interrupted", "The task encountered a timeout or transient runtime interruption."),
    "missing_labels": ("declared_labels_required", "The task requires declared sample labels that were not available."),
    "missing_config": ("configuration_required", "A required task configuration was not available."),
    "missing_path": ("local_input_unavailable", "A required local input path was unavailable."),
    "stale_plan": ("task_readiness_changed", "The task's current prerequisites no longer match its execution plan."),
    "invalid_configuration": ("task_configuration_rejected", "The scientific task rejected its input or configuration contract."),
    "value_error": ("task_value_validation_failed", "The scientific task rejected a value during local validation."),
    "output_integrity": ("scientific_output_integrity_failed", "The scientific backend's output did not pass its integrity checks."),
    "unknown": ("scientific_execution_failed", "The scientific task failed; its detailed cause is retained in the local execution diagnostic."),
}


def execution_failure_diagnostic(failure: Any) -> dict[str, Any]:
    """Project a local failure onto fixed vocabulary; never disclose its text."""
    if not isinstance(failure, dict):
        return {}
    category = failure.get("category")
    if not isinstance(category, str) or category not in _EXECUTION_FAILURE_CATEGORIES:
        category = "unknown"
    code, explanation = _EXECUTION_FAILURE_CATEGORIES[category]
    key = failure.get("task_key", "")
    message = failure.get("message", "")
    known_lcms = (isinstance(key, str) and re.fullmatch(r"method_lcms_[0-9a-f]{16}", key)
                  and ((failure.get("diagnostic_code") or failure.get("code")) == "lcms_sample_identity_mismatch"
                       or (isinstance(message, str) and len(message) <= 65536 and re.search(
                           r"(?:^|\n)(?:RuntimeError:\s*)?Original asari changed (?:the )?sample identity/order\.\s*$", message))))
    known_lcms_structure = (isinstance(key, str) and re.fullmatch(r"method_lcms_[0-9a-f]{16}", key)
                  and ((failure.get("diagnostic_code") or failure.get("code")) == "lcms_output_structure_mismatch"
                       or (isinstance(message, str) and len(message) <= 65536 and re.search(
                           r"(?:^|\n)(?:RuntimeError:\s*)?(?:Original asari changed the feature schema or sample identities\.|"
                           r"Original asari returned duplicate feature/sample column identities\.|"
                           r"Original asari returned an inconsistent feature-table row width\.)\s*$", message))))
    if known_lcms:
        category, code = "output_integrity", "lcms_sample_identity_mismatch"
        explanation = ("The LC-MS backend returned sample identities or order that did not match the declared input. "
                       "The output identity check stopped publication; this is not an API-key failure or a scientific finding.")
    elif known_lcms_structure:
        category, code = "output_integrity", "lcms_output_structure_mismatch"
        explanation = ("The LC-MS backend feature table failed schema, unique-column identity or row-width checks. "
                       "Publication stopped to preserve the declared data structure; this is not an API-key failure or a scientific finding.")
    elif category == "auth" and isinstance(message, str) and not (
            (failure.get("diagnostic_code") or failure.get("code")) == "provider_authentication_failed"
            or (type(failure.get("http_status")) is int and failure["http_status"] in {401, 403})
            or re.search(r"\b(?:api key|authentication|unauthorized)\b", message, re.I)
            or re.search(r"\b(?:http(?:error|\s+error)?|status(?:[_ -]*code)?)[\s:=]+(?:401|403)\b", message, re.I)):
        # Older ledgers classified arbitrary401/403 digits in local paths as
        # authentication. Do not repeat that obsolete attribution remotely.
        category = "unknown"
        code, explanation = _EXECUTION_FAILURE_CATEGORIES[category]
    result = {"category": category, "code": code, "explanation": explanation,
              "next_action": "Inspect the local execution diagnostic and current prerequisites. Preserve earlier completed results; do not invent a scientific cause or rerun completed work. A retry requires the original problem to be corrected and execution to remain authorized."}
    if isinstance(key, str) and re.fullmatch(r"(?:method_[a-z0-9_]+_[0-9a-f]{16}|assay_(?:qc|de)_[0-9a-f]{16})", key):
        result["task_key"] = key
    return result


def execution_failure_diagnostics(output: Any) -> list[dict[str, Any]]:
    """At most eight current-task diagnostics, rebuilt from closed fields."""
    if not isinstance(output, dict):
        return []
    supplied = output.get("execution_failure_diagnostics")
    candidates = supplied[:8] if isinstance(supplied, list) else []
    last = output.get("last_result")
    if isinstance(last, dict) and last.get("success") is False and isinstance(last.get("failure"), dict):
        candidates.append({**last["failure"], "task_key": last.get("task_key", last["failure"].get("task_key", ""))})
    if isinstance(output.get("failure"), dict):
        candidates.append({**output["failure"], "task_key": output.get("task_key", output["failure"].get("task_key", ""))})
    result = []
    for row in candidates[:8]:
        diagnostic = execution_failure_diagnostic(row)
        if diagnostic and diagnostic not in result:
            result.append(diagnostic)
    return result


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
    diagnostics = scientific_method_diagnostics(evidence)
    if diagnostics:
        out["scientific_method_diagnostics"] = diagnostics
    intake = source_intake_review_summary(evidence.get("source_intake_review"))
    if intake:
        out["source_intake_review"] = intake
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
        # Natural-language declarations such as pairing=pairing.csv keep the
        # assignment label outside the exact local resource binding.
        def assigned_file(match):
            supplied=match.group(2); filename=supplied.rstrip('.')
            return (match.group(1)+self.resource(filename)+supplied[len(filename):]
                if _FILE.fullmatch(filename) else match.group())
        value = _ASSIGNED_FILE.sub(assigned_file, value)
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
        registered = tuple(sorted(artifacts))
        return [artifact_metadata(path, registered_artifacts=registered) for path in registered][:500]

    def tool_result(self, name: str, output: dict[str, Any], *, artifacts: Any) -> dict[str, Any]:
        common = {"privacy_policy": POLICY_VERSION}
        if name == "read_behavior_experience":
            return {**common, **behavior_context_summary(output)}
        if name == "record_behavior_feedback":
            from .behavior_learning import ISSUE_ACTIONS
            issue, action = output.get("issue"), output.get("action")
            if issue not in ISSUE_ACTIONS or action not in ISSUE_ACTIONS[issue]:
                raise ValueError("Unreviewed behavior feedback receipt.")
            result = {**common, "feedback_recorded": output.get("feedback_recorded") is True,
                      "issue": issue, "action": action, "advisory_only": True,
                      "scientific_validation": False}
            code = output.get("code")
            if not result["feedback_recorded"] and code in ("unconfirmed_conditions", "missing_confirmed_scope", "missing_scientific_scope"):
                from .behavior_runtime import normalize_conditions
                next_action = (
                    "No feedback was recorded. Inspect the current workspace first to establish controller-confirmed applicability and stage, then retry this current-user correction with conditions {}. Do not guess missing conditions."
                    if code == "missing_confirmed_scope" else
                    "No feedback was recorded. Retry with conditions {} to use only the backend's current confirmed scope, or inspect_workspace first to confirm the current assay. Do not infer missing conditions or treat this argument mismatch as a storage failure.")
                if code == "missing_scientific_scope":
                    next_action = ("The workspace inspection confirmed only the workflow stage. Scientific experience "
                        "requires a confirmed assay, data representation, cohort, value semantics or task type. "
                        "Keep this correction in the current conversation until such evidence is available.")
                result.update(code=code,
                    confirmed_conditions=normalize_conditions(output.get("confirmed_conditions")),
                    next_action=next_action)
            return result
        if name in {"inspect_prediction_study", "run_prediction_study", "compare_prediction_studies"}:
            common["task_families"] = behavior_task_families(output, tool=name)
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
            common["task_families"] = behavior_task_families(output, tool=name)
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
            if "uploaded_attachment_review" in output:
                from .uploaded_attachment_review import safe_upload_review
                return {**common, "uploaded_attachment_review": safe_upload_review(output["uploaded_attachment_review"]),
                        "tasks": [], "analysis_started": False, "source_registered": False,
                        "next_action": "Interpret this single current-message file using only these role/count summaries. No other file or attached source was inspected. Do not infer a second file, longitudinal completeness, variant validity or analysis permission. To use an earlier upload in another message the user must explicitly select it again."}
            result = {**common, "source_index": output.get("source_index", 0),
                    "evidence": workspace_summary(output.get("evidence") or {}),
                    "tasks": [{"key": t["key"], "title": self.message(t["title"]), "ready": bool(t["ready"]),
                               **({"completion_status": t["completion_status"]} if isinstance(t.get("completion_status"), str) and t["completion_status"] in {"complete", "not_complete"} else {}),
                               "prerequisites": [(_safe_method_prerequisite(v) if t["key"].startswith("method_") else redact_text(v)) for v in t.get("missing_inputs", [])[:6]] if not t["key"].startswith("assay_invalid_") else ["Review the invalid assay declaration locally."],
                               "rationale": redact_text(t.get("rationale", "")) if not t["key"].startswith("assay_invalid_") else "The local contract validation failed; no invalid values were disclosed."} for t in output.get("tasks", [])]}
            diagnostics = execution_failure_diagnostics(output)
            if diagnostics:
                result["execution_failure_diagnostics"] = diagnostics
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
        if name == 'export_figure':
            return {**common,'export_completed':True,'analysis_started':False,
                'operation':'presentation-only frozen display replay; numerical results and originals unchanged',
                'registered_artifacts':self.artifact_entries(artifacts),
                'interpretation_scope':'No refitting, dimensionality reduction, differential testing, imputation or added scientific uncertainty. Raster layers stay raster; no journal compliance is implied.'}
        if name == "list_results":
            result = {**common, "registered_artifacts": self.artifact_entries(artifacts)}
            diagnostics = execution_failure_diagnostics(output)
            if diagnostics:
                result["execution_failure_diagnostics"] = diagnostics
            return result
        if name == "run_analysis":
            executed = int(output.get("executed_task_count") or 0)
            result = {**common, "completion_status": output.get("completion_status", "unknown"),
                    "task_families": behavior_task_families(output, tool=name),
                    "executed_task_count": executed,
                    "produced_artifact_ids": [artifact_id(p) for p in output.get("generated_files", []) if p in artifacts],
                    "registered_artifacts": self.artifact_entries(artifacts),
                    "next_action": "Read measured outputs with read_artifact. Then inspect_workspace again: completed prerequisites may unlock requested follow-up tasks absent from the earlier catalog. Continue only user-authorized work; do not rerun completed steps. Use publish_report to embed full local tables/figures. Raw logs and individual records remain local."}
            if type(output.get("failed_task_count")) is int and output["failed_task_count"] >= 0:
                result["failed_task_count"] = output["failed_task_count"]
            diagnostics = execution_failure_diagnostics(output)
            if diagnostics:
                result["execution_failure_diagnostics"] = diagnostics
            if executed == 0:
                result["new_scientific_results_available"] = False
                result["next_action"] = "No scientific task completed in this invocation. Registered artifacts may include earlier results or a technical execution receipt; do not present them as new scientific findings. Inspect the current workspace and the local failure diagnostic. A contract/runtime failure is not fitted-model nonestimability or a degrees-of-freedom result. Do not invent a cause, publish a success report or rerun completed earlier work."
            return result
        if name == "publish_report":
            return {**common, "report_id": artifact_id(output["report_path"]),
                    "embedded_artifact_ids": [artifact_id(p) for p in output.get("embedded_artifacts", [])]}
        if name in {"attach_source", "configure_assay", "configure_size_deconvolution", "configure_lcms_features", "configure_lcms_qc", "configure_proteomics_statistics", "configure_cfrna_peaks", "configure_multiomics", "configure_cfrna_targets", "configure_ddpcr_clustering", "configure_fragmentation_origin", "configure_cna_monitoring", "configure_fragment_length_tf", "configure_read_error_model", "configure_exai_representation", "configure_genellm_representation", "set_reference", "configure_metadata"}:
            return {**common, "configuration_updated": True, "next_action": "Inspect the workspace for current local input status."}
        if name == "propose_plan":
            return {**common, "plan_published": True, "execution_started": False,
                    "task_families": behavior_task_families(output, tool=name)}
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

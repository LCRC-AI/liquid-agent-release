from __future__ import annotations
from .privacy import summary_prompt

import json
import hashlib
import os
import re
import shutil
import sys
import tarfile
import zipfile
from fnmatch import fnmatch
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import pandas as pd
import yaml
from liquidbiopsy_agent.resources import application_root

from liquidbiopsy_agent.utils.storage import (
    dataset_root_from_path as infer_dataset_root_from_path,
    get_analysis_root,
    get_data_root,
    get_experiments_root,
    get_models_root,
    get_preprocessing_root,
    get_visualisation_root,
    resolve_data_path,
)
from liquidbiopsy_agent.preprocessing import (
    list_supported_blood_preprocessing_profiles,
    list_supported_blood_preprocessing_specs,
)
from liquidbiopsy_agent.analysis.signal_matrix import (
    infer_signal_matrix_kind,
    load_signal_matrix,
    looks_like_signal_matrix_file,
)
from liquidbiopsy_agent.methods import recommend_liquid_biopsy_methods, write_method_advice_report

from .blood_encoding_agent import (
    DetectedInputProfile,
    EncodingPlan,
    _friendly_rel,
    _plan_to_command,
    apply_user_preference,
    detect_blood_input_profile,
    execute_encoding_plan,
    foundation_encoder_local_model_available,
    recommend_encoding_plan,
)
from .data_state import build_liquid_biopsy_data_state, data_state_plan_notes
from .followup import build_followup_advice, build_result_interpretation
from .feature_book import (
    build_analysis_concept_novelty_key,
    compile_user_analysis_idea,
    feature_book_plan_notes,
    feature_book_summary,
    feature_task_bias,
    select_feature_specs,
)
from .llm import (
    LLMClient,
    build_llm_settings_payload,
    safe_parse_json,
    save_llm_settings,
)
from .skills import get_skill_context, match_skill_workflows


_BLOOD_SUFFIXES = (
    ".fastq.gz",
    ".fq.gz",
    ".fastq",
    ".fq",
    ".bed",
    ".bed.gz",
    ".narrowpeak",
    ".narrowpeak.gz",
    ".broadpeak",
    ".broadpeak.gz",
    ".gappedpeak",
    ".gappedpeak.gz",
    ".bedgraph",
    ".bedgraph.gz",
    ".wig",
    ".wig.gz",
    ".bigwig",
    ".bw",
    ".bam",
    ".cram",
    ".vcf",
    ".vcf.gz",
    ".maf",
    ".maf.gz",
    ".maf.tsv",
    ".maf.tsv.gz",
    ".parquet",
)
_RAW_SEQUENCE_SUFFIXES = (".fastq.gz", ".fq.gz", ".fastq", ".fq")
_RAW_SEQUENCE_FORMATS = {"fastq", "fastq.gz", "fq", "fq.gz"}
_DATASET_ARCHIVE_SUFFIXES = (".tar", ".tar.gz", ".tgz", ".zip")
_ARCHIVE_EXTRACT_SUFFIXES = (
    ".bed",
    ".bed.gz",
    ".narrowpeak",
    ".narrowpeak.gz",
    ".narrowpeak.bed",
    ".narrowpeak.bed.gz",
    ".broadpeak",
    ".broadpeak.gz",
    ".broadpeak.bed",
    ".broadpeak.bed.gz",
    ".bedgraph",
    ".bedgraph.gz",
    ".wig",
    ".wig.gz",
    ".bigwig",
    ".bw",
    ".vcf",
    ".vcf.gz",
    ".maf",
    ".maf.gz",
    ".csv",
    ".tsv",
    ".txt",
    ".xlsx",
    ".xls",
    ".parquet",
)
_RAW_COVERAGE_SUFFIXES = (".bedgraph", ".bedgraph.gz", ".wig", ".wig.gz", ".bigwig", ".bw")
_VARIANT_SUFFIXES = (".vcf", ".vcf.gz", ".maf", ".maf.gz", ".maf.tsv", ".maf.tsv.gz")
_BROWSER_TRACK_SUFFIXES = _RAW_COVERAGE_SUFFIXES + (".bam", ".cram", ".bigbed", ".bb", ".vcf.gz", ".bcf")
_SLIDE_SUFFIXES = (".svs", ".tif", ".tiff", ".ndpi", ".mrxs")
_LEGACY_PATHOLOGY_IMAGE_FEATURES_ENABLED = False
_LABEL_SUFFIXES = (".csv", ".tsv", ".txt", ".xlsx", ".xls", ".parquet", ".pq", ".json", ".jsonl", ".ndjson")
_TABLE_SUFFIXES = _LABEL_SUFFIXES
_LABEL_NAME_HINTS = ("label", "labels", "her2", "pair", "mapping", "clinical", "metadata", "meta", "phenotype", "annotation", "sample")
_LABEL_COLUMN_PRIORITY_HINTS = (
    "condition",
    "status",
    "response",
    "label",
    "group",
    "class",
    "cancer",
    "control",
    "diagnosis",
    "disease",
    "phenotype",
    "subtype",
)
_DERIVED_BLOOD_FILE_HINTS = (
    "_summary.parquet",
    "_bin_counts.parquet",
    "_length_hist.parquet",
    "meth_proxy_summary.parquet",
    "frag_summary.parquet",
    "cnv_summary.parquet",
)
_PREPROCESSING_SUPPORT_FILE_HINTS = (
    "background",
    "blacklist",
    "promoter",
    "enhancer",
    "ocr",
    "panel",
    "region_set",
    "regionset",
    "cytoband",
    "arm_annotation",
    "mappability",
    "spike",
    "norm_factor",
    "normalization_factor",
)
_PREPROCESSING_SUPPORT_DIR_HINTS = ("ref", "refs", "reference", "references", "annotation", "annotations")
_CANDIDATE_CONFIG_NAMES = (
    "configs/multimodal_feature_her2_demo.yaml",
    "configs/multimodal_her2_demo.yaml",
    "configs/default.yaml",
)
_LABEL_ID_COLUMN_HINTS = (
    "sample_id",
    "slide_id",
    "blood_sample_id",
    "patient_id",
    "case_id",
    "record_id",
)
_LABEL_NON_METADATA_HINTS = (
    "path",
    "file",
    "dir",
    "coord",
    "x1",
    "y1",
    "x2",
    "y2",
    "index",
)
_DATASET_SCAN_MAX_FILES = 100000


@dataclass
class AssistantTask:
    key: str
    title: str
    rationale: str
    command_preview: str
    programmatic_api: str
    ready: bool
    recommended: bool = False
    missing_inputs: list[str] = field(default_factory=list)
    parameters: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


@dataclass
class AssistantWorkflowStep:
    index: int
    task_key: str
    title: str
    status: str
    rationale: str
    expected_output: str
    ready: bool = False
    virtual: bool = False
    depends_on: list[str] = field(default_factory=list)
    missing_inputs: list[str] = field(default_factory=list)


@dataclass
class MetadataProfile:
    available: bool = False
    selected_table: str | None = None
    sample_id_col: str | None = None
    label_col: str | None = None
    label_classes: dict[str, int] = field(default_factory=dict)
    labeled_samples: int = 0
    matched_samples: int = 0
    coverage: float = 0.0
    confidence: float = 0.0
    supervision_mode: str = "unsupervised"
    modeling_backend: str = "none"
    table_candidates: list[dict[str, Any]] = field(default_factory=list)
    label_candidates: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ProjectProfile:
    input_path: str
    dataset_root: str
    dataset_name: str
    blood_candidates: list[DetectedInputProfile] = field(default_factory=list)
    cfdna_feature_dirs: list[str] = field(default_factory=list)
    blood_feature_dirs: list[str] = field(default_factory=list)
    frag_dirs: list[str] = field(default_factory=list)
    meth_summary_files: list[str] = field(default_factory=list)
    cnv_dirs: list[str] = field(default_factory=list)
    coverage_inputs: list[str] = field(default_factory=list)
    preprocessed_bin_dirs: list[str] = field(default_factory=list)
    variant_inputs: list[str] = field(default_factory=list)
    region_panel_beds: list[str] = field(default_factory=list)
    background_region_beds: list[str] = field(default_factory=list)
    blacklist_region_beds: list[str] = field(default_factory=list)
    scale_tables: list[str] = field(default_factory=list)
    bin_annotation_tables: list[str] = field(default_factory=list)
    matched_normal_variant_inputs: list[str] = field(default_factory=list)
    region_signal_tables: list[str] = field(default_factory=list)
    cnv_matrix_tables: list[str] = field(default_factory=list)
    methylation_matrix_tables: list[str] = field(default_factory=list)
    signal_matrix_tables: list[str] = field(default_factory=list)
    assay_manifests: list[str] = field(default_factory=list)
    assay_completion_files: list[str] = field(default_factory=list)
    scientific_method_manifests: list[str] = field(default_factory=list)
    scientific_method_completion_files: list[str] = field(default_factory=list)
    sample_time_tables: list[str] = field(default_factory=list)
    arm_annotation_tables: list[str] = field(default_factory=list)
    end_motif_tables: list[str] = field(default_factory=list)
    loci_tables: list[str] = field(default_factory=list)
    browser_track_inputs: list[str] = field(default_factory=list)
    slide_feature_dirs: list[str] = field(default_factory=list)
    tile_feature_dirs: list[str] = field(default_factory=list)
    slide_dirs: list[str] = field(default_factory=list)
    label_tables: list[str] = field(default_factory=list)
    metadata_profile: MetadataProfile = field(default_factory=MetadataProfile)
    metadata_override: dict[str, Any] = field(default_factory=dict)
    genome_fastas: list[str] = field(default_factory=list)
    repo_config_candidates: list[str] = field(default_factory=list)
    scanned_file_count: int = 0
    scan_file_limit_reached: bool = False
    compressed_archives: list[str] = field(default_factory=list)
    archive_manifest_files: list[str] = field(default_factory=list)
    compressed_archive_inventory: dict[str, Any] = field(default_factory=dict)
    cohort_run_dirs: list[str] = field(default_factory=list)
    cohort_summary_files: list[str] = field(default_factory=list)
    report_files: list[str] = field(default_factory=list)
    assistant_report_files: list[str] = field(default_factory=list)
    assistant_review_files: list[str] = field(default_factory=list)
    agent_review_files: list[str] = field(default_factory=list)
    cfdna_analysis_summary_files: list[str] = field(default_factory=list)
    cfdna_raw_signal_analysis_summary_files: list[str] = field(default_factory=list)
    preprocessing_summary_files: list[str] = field(default_factory=list)
    preprocessing_run_state_files: list[str] = field(default_factory=list)
    visualization_summary_files: list[str] = field(default_factory=list)
    cfdna_raw_signal_summary_files: list[str] = field(default_factory=list)
    cfdna_browser_track_comparison_summary_files: list[str] = field(default_factory=list)
    cfdna_browser_track_comparison_report_files: list[str] = field(default_factory=list)
    method_advice_files: list[str] = field(default_factory=list)
    wsi_summary_files: list[str] = field(default_factory=list)
    multimodal_summary_files: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    conversation_id: str | None = None


@dataclass
class AssistantPlan:
    goal: str
    tasks: list[AssistantTask]
    recommended_task_key: str | None
    workflow_steps: list[AssistantWorkflowStep] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    plan_id: str | None = None
    parent_plan_id: str | None = None
    ledger_path: str | None = None
    skills_used: list[dict[str, Any]] = field(default_factory=list)
    feature_book: list[dict[str, Any]] = field(default_factory=list)
    data_state: dict[str, Any] = field(default_factory=dict)
    user_analysis_idea: dict[str, Any] | None = None
    result_evaluation: dict[str, Any] | None = None
    recommendation_audit: dict[str, Any] = field(default_factory=dict)
    why_this_plan_is_new: str = ""


@dataclass
class ResultPlanningInsights:
    available: bool = False
    recommended_task_key: str | None = None
    recommendation_kind: str | None = None
    next_focus: str = ""
    reasons: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    module_names: list[str] = field(default_factory=list)
    outlier_samples: list[str] = field(default_factory=list)
    result_signals: list[dict[str, Any]] = field(default_factory=list)
    analysis_concepts: list[dict[str, Any]] = field(default_factory=list)
    actioned_analysis_concepts: list[dict[str, Any]] = field(default_factory=list)
    blocked_analysis_concepts: list[dict[str, Any]] = field(default_factory=list)
    method_advice: list[dict[str, Any]] = field(default_factory=list)
    verification_issues: list[dict[str, Any]] = field(default_factory=list)
    repeated_verification_task_keys: list[str] = field(default_factory=list)
    minimum_output_gaps: list[dict[str, Any]] = field(default_factory=list)
    latest_artifacts: list[str] = field(default_factory=list)


@dataclass
class ExecutionOutcome:
    success: bool
    task: AssistantTask
    profile: ProjectProfile | None
    summary: dict[str, Any] | None = None
    recovery_attempts: list[dict[str, Any]] = field(default_factory=list)
    failure: dict[str, Any] | None = None


def _append_recovery_history(
    history: list[dict[str, Any]] | None,
    *,
    task_key: str,
    recovered: bool,
    failure: dict[str, Any] | None,
    attempts: list[dict[str, Any]],
) -> None:
    if history is None:
        return
    history.append(
        {
            "task_key": task_key,
            "recovered": recovered,
            "failure": failure,
            "attempts": attempts,
        }
    )
    if len(history) > 30:
        del history[:-30]


def _recent_failed_action_keys(
    history: list[dict[str, Any]] | None,
    *,
    task_key: str,
    category: str,
) -> set[str]:
    if not history:
        return set()
    failed: set[str] = set()
    for item in reversed(history[-12:]):
        if str(item.get("task_key") or "") != task_key:
            continue
        failure = item.get("failure") or {}
        if str(failure.get("category") or "") != category:
            continue
        if item.get("recovered"):
            continue
        for attempt in item.get("attempts") or []:
            action = str(attempt.get("action") or "").strip()
            if action:
                failed.add(action)
    return failed


def _normalise_goal(text: str) -> str:
    return str(text or "").strip()


def _read_project_table(path: Path) -> pd.DataFrame | None:
    try:
        suffixes = [suffix.lower() for suffix in path.suffixes]
        if ".parquet" in suffixes or path.suffix.lower() in {".pq"}:
            return pd.read_parquet(path)
        if path.suffix.lower() in {".jsonl", ".ndjson"}:
            return pd.read_json(path, lines=True)
        if path.suffix.lower() == ".json":
            payload = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(payload, list):
                return pd.DataFrame(payload)
            if isinstance(payload, dict):
                for key in ("samples", "metadata", "records", "data", "rows"):
                    value = payload.get(key)
                    if isinstance(value, list):
                        return pd.DataFrame(value)
                return pd.json_normalize(payload)
        if path.suffix.lower() in {".xlsx", ".xls"}:
            return pd.read_excel(path)
        if path.suffix.lower() in {".tsv", ".txt"}:
            return pd.read_csv(path, sep="\t")
        return pd.read_csv(path)
    except Exception:
        return None


def _normalize_lookup_token(text: str) -> str:
    value = str(text or "").strip().lower().replace("_", " ").replace("-", " ")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(part for part in value.split() if part)


def _table_contains_column(path_value: str, column_name: str) -> bool:
    df = _read_project_table(Path(path_value))
    if df is None:
        return False
    wanted = str(column_name or "").strip().lower()
    return any(str(col).strip().lower() == wanted for col in df.columns)


def _table_contains_any_column(path_value: str, column_names: tuple[str, ...]) -> bool:
    df = _read_project_table(Path(path_value))
    if df is None:
        return False
    available = {str(col).strip().lower() for col in df.columns}
    return any(str(column).strip().lower() in available for column in column_names)


def _select_metadata_table_from_goal(goal: str, label_tables: list[str], *, id_col: str | None = None) -> tuple[str | None, list[str], bool]:
    if not label_tables:
        return None, [], False
    deduped_tables = list(dict.fromkeys(label_tables))
    if id_col:
        filtered = [path for path in deduped_tables if _table_contains_column(path, id_col)]
        if not filtered:
            return None, [], False
        deduped_tables = filtered
    if len(deduped_tables) == 1:
        return deduped_tables[0], deduped_tables, False
    goal_norm = _normalize_lookup_token(goal)
    ranked: list[tuple[int, str]] = []
    for path_value in deduped_tables:
        path = Path(path_value)
        options = [
            _normalize_lookup_token(path.name),
            _normalize_lookup_token(path.stem),
        ]
        hits = [goal_norm.find(option) for option in options if option and option in goal_norm]
        if hits:
            ranked.append((min(hits), path_value))
    if ranked:
        ranked.sort(key=lambda item: item[0])
        return ranked[0][1], deduped_tables, False
    return deduped_tables[0], deduped_tables, True


def _label_column_candidates(labels_table: str, *, id_col: str) -> list[str]:
    df = _read_project_table(Path(labels_table))
    if df is None or df.empty or id_col not in df.columns:
        return []
    candidates: list[tuple[int, int, str]] = []
    excluded = {id_col.lower(), *[hint.lower() for hint in _LABEL_ID_COLUMN_HINTS]}
    for column in df.columns:
        name = str(column)
        lowered = name.strip().lower()
        if lowered in excluded or lowered.endswith("_id"):
            continue
        if any(hint in lowered for hint in _LABEL_NON_METADATA_HINTS):
            continue
        # Administrative identifiers and train/test partitions are not
        # biological labels, even when their repeated values look categorical.
        tokens = set(re.split(r"[^a-z0-9]+", lowered))
        identity_field = re.sub(r"[\s-]+", "_", lowered.rsplit(".", 1)[-1])
        if identity_field in {"identity_kind", "identity_type", "identity_scope", "sample_identity", "patient_identity", "draw_identity", "aliquot_identity", "pair_identity", "source_identity"}:
            continue
        if tokens & {"hash", "checksum", "md5", "provenance", "split", "partition", "fold"} or any(re.fullmatch(r"sha(?:1|224|256|384|512)?", token) for token in tokens):
            continue
        series = df[column]
        if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
            continue
        non_null = series.dropna()
        if non_null.empty:
            continue
        # JSON audit objects may contain lists/dictionaries beside an ID. Do
        # not stringify those structures into an invented sample category.
        if any(not pd.api.types.is_scalar(value) for value in non_null):
            continue
        if "role" in tokens or lowered == "set":
            values = {str(value).strip().lower().replace("-", "_") for value in non_null}
            if values <= {"train", "training", "validation", "validate", "valid", "val", "test", "testing", "heldout", "held_out", "holdout", "hold_out"}:
                continue
        cardinality = int(non_null.astype(str).nunique())
        if cardinality < 1:
            continue
        max_allowed = min(24, max(4, int(len(non_null) * 0.8)))
        if cardinality > max_allowed:
            continue
        preference_rank = 3
        if lowered == "her2_status":
            preference_rank = 0
        elif lowered in _LABEL_COLUMN_PRIORITY_HINTS or any(token in lowered for token in _LABEL_COLUMN_PRIORITY_HINTS):
            preference_rank = 1
        elif lowered.endswith("_status") or lowered.endswith("_label") or lowered == "label":
            preference_rank = 2
        candidates.append((preference_rank, cardinality, name))
    candidates.sort(key=lambda item: (item[0], item[1], item[2].lower()))
    return [item[2] for item in candidates]


def _select_label_column_from_goal(goal: str, candidates: list[str]) -> str | None:
    if not candidates:
        return None
    goal_norm = _normalize_lookup_token(goal)
    ranked: list[tuple[int, str]] = []
    for candidate in candidates:
        forms = {
            _normalize_lookup_token(candidate),
        }
        lowered = candidate.strip().lower()
        if lowered.endswith("_status"):
            forms.add(_normalize_lookup_token(lowered[: -len("_status")]))
        if lowered.endswith("_label"):
            forms.add(_normalize_lookup_token(lowered[: -len("_label")]))
        for base_form in list(forms):
            parts = [part for part in base_form.split() if len(part) >= 3 or any(ch.isdigit() for ch in part)]
            forms.update(parts)
        for form in forms:
            if form and form in goal_norm:
                ranked.append((goal_norm.find(form), candidate))
                break
    if ranked:
        ranked.sort(key=lambda item: item[0])
        return ranked[0][1]
    return None


def _llm_select_label_column(
    goal: str,
    *,
    selected_table: str,
    id_col: str,
    column_candidates: list[str],
    llm_client: LLMClient | None,
) -> str | None:
    if llm_client is None or not llm_client.enabled or len(column_candidates) < 2:
        return None
    prompt = (
        "You are helping choose a metadata label column for colouring biological plots. "
        "Return JSON only with the schema {\"label_column\": string|null}. "
        "Choose only from the provided candidate columns. If none fits the user goal, return null.\n"
        f"User goal: {goal}\n"
        f"Metadata table: {Path(selected_table).name}\n"
        f"ID column: {id_col}\n"
        f"Candidate label columns: {json.dumps(column_candidates, ensure_ascii=False, default=str)}"
    )
    payload = safe_parse_json(llm_client.complete(summary_prompt(
        'Select a metadata label field for the user goal. Return JSON {"label_column": string|null}. Do not invent a field; ask for local selection if schema is insufficient.',
        message=goal)))
    if not isinstance(payload, dict):
        return None
    chosen = payload.get("label_column")
    if chosen is None:
        return None
    chosen_str = str(chosen).strip()
    for candidate in column_candidates:
        if candidate == chosen_str:
            return candidate
    chosen_norm = _normalize_lookup_token(chosen_str)
    for candidate in column_candidates:
        if _normalize_lookup_token(candidate) == chosen_norm:
            return candidate
    return None


def _resolve_metadata_label_config(
    goal: str,
    label_tables: list[str],
    *,
    id_col: str,
    llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    selected_table, table_candidates, table_selection_required = _select_metadata_table_from_goal(
        goal,
        label_tables,
        id_col=id_col,
    )
    if selected_table is None:
        return {
            "labels_table": None,
            "labels_id_col": id_col,
            "labels_label_col": None,
            "label_column_candidates": [],
            "label_table_candidates": [],
            "label_selection_required": False,
            "label_table_selection_required": False,
        }
    column_candidates = _label_column_candidates(selected_table, id_col=id_col)
    explicit_col = _select_label_column_from_goal(goal, column_candidates)
    selected_col = explicit_col
    if selected_col is None and len(column_candidates) == 1:
        selected_col = column_candidates[0]
    elif selected_col is None and "her2_status" in column_candidates:
        selected_col = "her2_status"
    elif selected_col is None and column_candidates:
        selected_col = column_candidates[0]
    llm_col = None
    if explicit_col is None:
        llm_col = _llm_select_label_column(
            goal,
            selected_table=selected_table,
            id_col=id_col,
            column_candidates=column_candidates,
            llm_client=llm_client,
        )
        if llm_col is not None:
            selected_col = llm_col
    label_selection_required = bool(column_candidates and explicit_col is None and llm_col is None and len(column_candidates) > 1)
    return {
        "labels_table": selected_table,
        "labels_id_col": id_col,
        "labels_label_col": selected_col,
        "label_column_candidates": column_candidates,
        "label_table_candidates": table_candidates,
        "label_selection_required": label_selection_required,
        "label_table_selection_required": table_selection_required,
        "llm_matched_label": llm_col is not None,
    }


def _label_counts_for_column(df: pd.DataFrame, *, id_col: str, label_col: str) -> dict[str, int]:
    if id_col not in df.columns or label_col not in df.columns:
        return {}
    work = df[[id_col, label_col]].dropna().copy()
    if work.empty:
        return {}
    work[id_col] = work[id_col].astype(str)
    work[label_col] = work[label_col].astype(str)
    return {str(k): int(v) for k, v in work[label_col].value_counts().sort_index().items()}


def _metadata_supervision_mode(*, labeled_samples: int, class_counts: dict[str, int]) -> str:
    if labeled_samples <= 0 or len(class_counts) < 2:
        return "unsupervised"
    min_class = min(class_counts.values()) if class_counts else 0
    if labeled_samples >= 20 and 2 <= len(class_counts) <= 5 and min_class >= 5:
        return "supervised"
    return "grouped"


def _metadata_modeling_backend(*, labeled_samples: int, supervision_mode: str) -> str:
    if supervision_mode != "supervised":
        return "none"
    if labeled_samples >= 100:
        try:
            import torch  # noqa: F401

            return "pytorch_linear_probe"
        except Exception:
            pass
    try:
        import sklearn  # noqa: F401

        return "sklearn_logistic_regression"
    except Exception:
        return "none"


def _metadata_confidence(*, coverage: float, class_counts: dict[str, int], table_selection_required: bool, label_selection_required: bool) -> float:
    if not class_counts:
        return 0.0
    class_count = len(class_counts)
    min_class = min(class_counts.values()) if class_counts else 0
    balance = min_class / max(1, sum(class_counts.values()))
    confidence = 0.35 + min(0.45, coverage * 0.45) + min(0.15, balance * class_count)
    if table_selection_required:
        confidence -= 0.12
    if label_selection_required:
        confidence -= 0.08
    return round(max(0.0, min(1.0, confidence)), 3)


def _metadata_profile_from_config(
    config: dict[str, Any],
    *,
    sample_ids: Sequence[str],
) -> MetadataProfile:
    table = str(config.get("labels_table") or "").strip()
    id_col = str(config.get("labels_id_col") or "sample_id").strip()
    label_col = str(config.get("labels_label_col") or "").strip()
    table_candidates = [str(value) for value in config.get("label_table_candidates") or [] if str(value).strip()]
    label_candidates = [str(value) for value in config.get("label_column_candidates") or [] if str(value).strip()]
    warnings: list[str] = []
    if not table or not label_col:
        if table_candidates:
            warnings.append("Metadata tables were detected, but no usable categorical label column was selected.")
        return MetadataProfile(
            available=False,
            selected_table=table or None,
            sample_id_col=id_col,
            table_candidates=[{"path": value} for value in table_candidates],
            label_candidates=[{"column": value} for value in label_candidates],
            warnings=warnings,
        )

    df = _read_project_table(Path(table))
    if df is None or id_col not in df.columns or label_col not in df.columns:
        return MetadataProfile(
            available=False,
            selected_table=table,
            sample_id_col=id_col,
            label_col=label_col,
            warnings=[f"Selected metadata table could not be read with columns `{id_col}` and `{label_col}`."],
        )

    labeled_df = df.dropna(subset=[id_col, label_col])[[id_col, label_col]].copy()
    labeled_df[id_col] = labeled_df[id_col].astype(str)
    labeled_df[label_col] = labeled_df[label_col].astype(str)
    labeled_ids = set(labeled_df[id_col].tolist())
    expected_ids = {str(value) for value in sample_ids if str(value).strip()}
    if expected_ids:
        effective_df = labeled_df[labeled_df[id_col].isin(expected_ids)]
    else:
        effective_df = labeled_df
    class_counts = {str(k): int(v) for k, v in effective_df[label_col].value_counts().sort_index().items()}
    matched_samples = len(set(effective_df[id_col].tolist())) if expected_ids else len(labeled_ids)
    labeled_samples = len(labeled_ids)
    coverage = (matched_samples / len(expected_ids)) if expected_ids else (1.0 if labeled_samples else 0.0)
    supervision_mode = _metadata_supervision_mode(labeled_samples=matched_samples or labeled_samples, class_counts=class_counts)
    modeling_backend = _metadata_modeling_backend(labeled_samples=matched_samples or labeled_samples, supervision_mode=supervision_mode)
    if supervision_mode == "supervised" and modeling_backend == "none":
        warnings.append("Labels look suitable for supervised analysis, but no supported modeling backend is available.")
    if expected_ids and coverage < 0.5:
        warnings.append("Metadata sample coverage is low; supervised modeling will be treated cautiously.")
    if config.get("label_table_selection_required"):
        warnings.append("Multiple metadata tables matched; using the highest-ranked default unless the user overrides it.")
    if config.get("label_selection_required"):
        warnings.append("Multiple label columns matched; using the highest-ranked default unless the user overrides it.")

    return MetadataProfile(
        available=True,
        selected_table=table,
        sample_id_col=id_col,
        label_col=label_col,
        label_classes=class_counts,
        labeled_samples=labeled_samples,
        matched_samples=matched_samples,
        coverage=round(float(coverage), 3),
        confidence=_metadata_confidence(
            coverage=coverage,
            class_counts=class_counts,
            table_selection_required=bool(config.get("label_table_selection_required")),
            label_selection_required=bool(config.get("label_selection_required")),
        ),
        supervision_mode=supervision_mode,
        modeling_backend=modeling_backend,
        table_candidates=[{"path": value, "selected": value == table} for value in table_candidates],
        label_candidates=[
            {
                "column": value,
                "selected": value == label_col,
                "class_counts": _label_counts_for_column(df, id_col=id_col, label_col=value) if value in df.columns else {},
            }
            for value in label_candidates
        ],
        warnings=warnings,
    )


def build_metadata_profile(
    label_tables: list[str],
    *,
    sample_ids: Sequence[str] = (),
    goal: str = "",
    id_col: str = "sample_id",
    llm_client: LLMClient | None = None,
) -> MetadataProfile:
    config = _resolve_metadata_label_config(goal, label_tables, id_col=id_col, llm_client=llm_client)
    return _metadata_profile_from_config(config, sample_ids=sample_ids)


def build_metadata_profile_from_selection(
    *,
    labels_table: str,
    labels_sample_col: str,
    labels_label_col: str,
    sample_ids: Sequence[str] = (),
) -> MetadataProfile:
    config = {
        "labels_table": labels_table,
        "labels_id_col": labels_sample_col,
        "labels_label_col": labels_label_col,
        "label_column_candidates": [labels_label_col],
        "label_table_candidates": [labels_table],
        "label_selection_required": False,
        "label_table_selection_required": False,
    }
    return _metadata_profile_from_config(config, sample_ids=sample_ids)


def _detect_paired_feature_contrastive_table(label_tables: list[str]) -> dict[str, Any] | None:
    blood_id_candidates = ("blood_sample_id", "sample_id")
    slide_id_candidates = ("slide_id",)
    split_candidates = ("split",)
    patient_candidates = ("patient_id", "case_id", "subject_id")
    for table_path in label_tables:
        df = _read_project_table(Path(table_path))
        if df is None or df.empty:
            continue
        columns = {str(col): str(col).strip().lower() for col in df.columns}
        lowered_to_raw = {lowered: raw for raw, lowered in columns.items()}
        blood_col = next((lowered_to_raw[name] for name in blood_id_candidates if name in lowered_to_raw), None)
        slide_col = next((lowered_to_raw[name] for name in slide_id_candidates if name in lowered_to_raw), None)
        if blood_col is None or slide_col is None:
            continue
        label_candidates = _label_column_candidates(table_path, id_col=str(blood_col))
        label_col = "her2_status" if "her2_status" in label_candidates else (label_candidates[0] if label_candidates else None)
        if label_col is None:
            continue
        patient_col = next((lowered_to_raw[name] for name in patient_candidates if name in lowered_to_raw), None)
        split_col = next((lowered_to_raw[name] for name in split_candidates if name in lowered_to_raw), None)
        return {
            "pairing_mode": "paired",
            "labels_table": table_path,
            "labels_columns": {
                "blood_sample_id": str(blood_col),
                "slide_id": str(slide_col),
                "her2_label": str(label_col),
                "patient_id": str(patient_col) if patient_col else None,
                "split": str(split_col) if split_col else None,
            },
        }
    return None


def _infer_pathology_visual_level(goal: str, *, has_slide: bool, has_tile: bool) -> str:
    if has_tile and not has_slide:
        return "tile"
    if has_slide and not has_tile:
        return "slide"
    if not has_slide and not has_tile:
        return "auto"
    lowered = str(goal or "").strip().lower()
    if any(token in lowered for token in ("both", "compare both", "all views", "all levels")):
        return "both"
    if any(token in lowered for token in ("tile", "tiles", "representative tile", "tile-level", "tile level")):
        return "tile"
    if any(token in lowered for token in ("slide-level", "slide level", "whole-slide", "whole slide")):
        return "slide"
    return "tile"


def _infer_projection_method(goal: str) -> str:
    lowered = str(goal or "").strip().lower()
    if "t-sne" in lowered or "tsne" in lowered:
        return "tsne"
    if "umap" in lowered:
        return "umap"
    if re.search(r"\bpca\b", lowered):
        return "pca"
    return "auto"


_INPUTS_ONLY: ContextVar[bool] = ContextVar("liquid_inputs_only", default=False)
_OLD_OUTPUT_FOLDERS = {"analysis", "assistant", "experiments", "features", "preprocessed", "preprocessing",
                       "qc", "reports", "runs", "visualisation", "visualization", "raw_extracted", "logs", "log"}


def _iter_files(scope: Path, *, max_files: int = _DATASET_SCAN_MAX_FILES) -> list[Path]:
    if scope.is_file():
        return [scope]
    files: list[Path] = []
    seen_dirs: set[str] = set()
    stack: list[Path] = [scope]
    while stack and len(files) < max_files:
        current = stack.pop()
        try:
            resolved_current = str(current.resolve())
        except Exception:
            resolved_current = str(current)
        if resolved_current in seen_dirs:
            continue
        seen_dirs.add(resolved_current)
        try:
            children = sorted(current.iterdir(), key=lambda item: item.name)
        except Exception:
            continue
        for path in children:
            if path.name.startswith(".") or path.name.startswith("._"):
                continue
            if _INPUTS_ONLY.get() and path.is_dir() and path.name.lower() in _OLD_OUTPUT_FOLDERS:
                continue
            try:
                if path.is_file():
                    files.append(path)
                    if len(files) >= max_files:
                        break
                elif path.is_dir():
                    stack.append(path)
            except OSError:
                continue
    return files


def _iter_dirs(scope: Path, *, max_dirs: int = 2000) -> list[Path]:
    if scope.is_file():
        return [scope.parent]
    dirs: list[Path] = [scope]
    seen_dirs: set[str] = set()
    stack: list[Path] = [scope]
    while stack and len(dirs) < max_dirs:
        current = stack.pop()
        try:
            resolved_current = str(current.resolve())
        except Exception:
            resolved_current = str(current)
        if resolved_current in seen_dirs:
            continue
        seen_dirs.add(resolved_current)
        try:
            children = sorted(current.iterdir(), key=lambda item: item.name)
        except Exception:
            continue
        for path in children:
            if path.name.startswith(".") or path.name.startswith("._"):
                continue
            if _INPUTS_ONLY.get() and path.is_dir() and path.name.lower() in _OLD_OUTPUT_FOLDERS:
                continue
            try:
                if path.is_dir():
                    dirs.append(path)
                    stack.append(path)
                    if len(dirs) >= max_dirs:
                        break
            except OSError:
                continue
    return dirs


def _dataset_root_from_path(path: Path) -> Path:
    return infer_dataset_root_from_path(path)


def _is_feature_store_dir(path: Path, prefix: str) -> bool:
    return path.is_dir() and path.name.startswith(prefix) and (path / "index.json").exists()


def _candidate_label_score(path: Path) -> int:
    lower = path.name.lower()
    score = 0
    for token in _LABEL_NAME_HINTS:
        if token in lower:
            score += 1
    return score


def _detect_blood_candidate_dirs(scope: Path) -> list[Path]:
    files = _iter_files(scope)
    grouped: dict[Path, int] = {}
    for path in files:
        lower = path.name.lower()
        if any(lower.endswith(hint) for hint in _DERIVED_BLOOD_FILE_HINTS):
            continue
        parent_lower = path.parent.name.lower()
        if parent_lower in _PREPROCESSING_SUPPORT_DIR_HINTS or any(token in lower for token in _PREPROCESSING_SUPPORT_FILE_HINTS):
            continue
        if lower.endswith(_BLOOD_SUFFIXES):
            group_dir = path.parent
            if lower.endswith(_RAW_SEQUENCE_SUFFIXES) and re.match(r"^(srr|err|drr)\d+$", path.parent.name.lower()):
                group_dir = path.parent.parent
            grouped[group_dir] = grouped.get(group_dir, 0) + 1
    ranked = sorted(grouped.items(), key=lambda x: (x[1], str(x[0])), reverse=True)
    return [path for path, _ in ranked[:5]]


def _detect_feature_dirs(scope: Path, prefix: str) -> list[str]:
    out: list[str] = []
    for path in _iter_dirs(scope):
        if _is_feature_store_dir(path, prefix):
            out.append(str(path.resolve()))
    return sorted(dict.fromkeys(out))


def _detect_dirs_containing(scope: Path, *, pattern: str, max_hits: int = 20) -> list[str]:
    hits: list[str] = []
    for path in _iter_dirs(scope):
        try:
            matched = next(path.glob(pattern), None)
        except Exception:
            matched = None
        if matched is not None:
            hits.append(str(path.resolve()))
            if len(hits) >= max_hits:
                break
    return sorted(dict.fromkeys(hits))


def _detect_slide_dirs(scope: Path) -> list[str]:
    grouped: dict[Path, int] = {}
    for path in _iter_files(scope):
        if path.name.lower().endswith(_SLIDE_SUFFIXES):
            grouped[path.parent] = grouped.get(path.parent, 0) + 1
    ranked = sorted(grouped.items(), key=lambda x: (x[1], str(x[0])), reverse=True)
    return [str(path.resolve()) for path, _ in ranked[:5]]


def _detect_label_tables(scope: Path) -> list[str]:
    candidates: list[tuple[int, str]] = []
    generated_parts = {"analysis", "visualisation", "visualization", "runs", "preprocessed", "assistant", "features", "qc", "reports", "logs", "plots"}
    for path in _iter_files(scope):
        lower = path.name.lower()
        if any(part.lower() in generated_parts for part in path.relative_to(scope).parts[:-1]):
            continue
        if lower.endswith(_LABEL_SUFFIXES):
            score = _candidate_label_score(path)
            path_value = str(path.resolve())
            if score > 0 and _table_contains_any_column(path_value, _LABEL_ID_COLUMN_HINTS):
                candidates.append((score, path_value))
    ranked = sorted(candidates, key=lambda x: (x[0], x[1]), reverse=True)
    return [path for _, path in ranked[:10]]


def _sample_id_from_input_file(path: Path) -> str:
    name = path.name
    for suffix in (
        ".fastq.gz",
        ".fq.gz",
        ".fastq",
        ".fq",
        ".narrowPeak.gz",
        ".narrowpeak.gz",
        ".broadPeak.gz",
        ".broadpeak.gz",
        ".bedGraph.gz",
        ".bedgraph.gz",
        ".bed.gz",
        ".wig.gz",
        ".vcf.gz",
        ".maf.gz",
        ".maf.tsv.gz",
    ):
        if name.lower().endswith(suffix.lower()):
            return name[: -len(suffix)]
    return path.stem


def _primary_input_format(profile: DetectedInputProfile) -> str | None:
    if not profile.format_counts:
        return None
    return max(profile.format_counts.items(), key=lambda item: item[1])[0]


def _is_raw_sequence_format(input_format: str | None) -> bool:
    return str(input_format or "").strip().lower() in _RAW_SEQUENCE_FORMATS


def _profile_is_raw_sequence_only(profile: DetectedInputProfile) -> bool:
    formats = {str(key).strip().lower() for key in profile.format_counts}
    return bool(formats) and formats.issubset(_RAW_SEQUENCE_FORMATS)


def _project_has_raw_sequence_only(profile: ProjectProfile) -> bool:
    return bool(profile.blood_candidates) and all(_profile_is_raw_sequence_only(item) for item in profile.blood_candidates)


def _sample_ids_from_blood_profiles(profiles: Sequence[DetectedInputProfile], *, max_ids: int = 5000) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for profile in profiles:
        root = Path(profile.input_path)
        if root.is_file():
            candidates = [root]
        elif root.exists():
            candidates = [path for path in _iter_files(root) if path.name.lower().endswith(_BLOOD_SUFFIXES)]
        else:
            candidates = []
        for path in candidates:
            sid = _sample_id_from_input_file(path)
            if sid and sid not in seen:
                seen.add(sid)
                out.append(sid)
                if len(out) >= max_ids:
                    return out
    return out


def _sample_ids_from_feature_store(path_value: str, *, max_ids: int = 5000) -> list[str]:
    root = Path(path_value)
    index = root / "index.json"
    if not index.is_file():
        return []
    try:
        payload = json.loads(index.read_text(encoding="utf-8"))
    except Exception:
        return []
    candidates: list[Any] = []
    if isinstance(payload, dict):
        for key in ("samples", "sample_ids", "items", "records"):
            value = payload.get(key)
            if isinstance(value, list):
                candidates = value
                break
        if not candidates:
            candidates = list(payload.keys())
    elif isinstance(payload, list):
        candidates = payload
    out: list[str] = []
    seen: set[str] = set()
    for item in candidates:
        value = item
        if isinstance(item, dict):
            value = item.get("sample_id") or item.get("id") or item.get("name")
        sid = str(value or "").strip()
        if sid and sid not in seen:
            seen.add(sid)
            out.append(sid)
            if len(out) >= max_ids:
                break
    return out


def _sample_ids_from_signal_matrix(path_value: str, *, max_ids: int = 5000) -> list[str]:
    try:
        loaded = load_signal_matrix(Path(path_value), max_features=25, max_source_rows=5000)
    except Exception:
        return []
    return [str(value) for value in loaded.matrix.index.astype(str).tolist()[:max_ids]]


def _infer_dataset_sample_ids(
    *,
    blood_profiles: Sequence[DetectedInputProfile],
    feature_dirs: Sequence[str],
    matrix_tables: Sequence[str],
) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()

    def add_many(values: Sequence[str]) -> None:
        for value in values:
            sid = str(value or "").strip()
            if sid and sid not in seen:
                seen.add(sid)
                out.append(sid)

    add_many(_sample_ids_from_blood_profiles(blood_profiles))
    for feature_dir in feature_dirs[:4]:
        add_many(_sample_ids_from_feature_store(feature_dir))
    for table in matrix_tables[:4]:
        add_many(_sample_ids_from_signal_matrix(table))
    return out


def _looks_like_generated_analysis_file(path: Path) -> bool:
    lower = path.name.lower()
    # ``save_mapped_figure`` writes these UI hit-map sidecars beside figures.
    # They describe pixel/row selections and are not genomic region-signal
    # tables, even when the figure name contains words such as "profile".
    if lower.endswith(".regions.json"):
        return True
    if lower.startswith("cfdna_raw_") or lower.startswith("cfdna_"):
        return True
    if "analysis_summary" in lower or "visualisation_summary" in lower or "visualization_summary" in lower:
        return True
    if lower.endswith("_summary.csv") or lower.endswith("_summary.parquet") or lower.endswith("_summary.tsv"):
        return True
    return False


def _detect_hint_files(
    scope: Path,
    *,
    suffixes: tuple[str, ...],
    required_tokens: tuple[str, ...] = (),
    any_tokens: tuple[str, ...] = (),
    max_hits: int = 20,
) -> list[str]:
    hits: list[str] = []
    for path in _iter_files(scope):
        lower = path.name.lower()
        if _looks_like_generated_analysis_file(path):
            continue
        if suffixes and not lower.endswith(suffixes):
            continue
        if required_tokens and not all(token in lower for token in required_tokens):
            continue
        if any_tokens and not any(token in lower for token in any_tokens):
            continue
        hits.append(str(path.resolve()))
        if len(hits) >= max_hits:
            break
    return sorted(dict.fromkeys(hits))


def _detect_signal_matrix_tables(scope: Path, *, kind: str | None = None, max_hits: int = 10) -> list[str]:
    hits: list[str] = []
    for path in _iter_files(scope):
        if _looks_like_generated_analysis_file(path):
            continue
        if not looks_like_signal_matrix_file(path):
            continue
        inferred = infer_signal_matrix_kind(path)
        if kind is not None and inferred != kind:
            continue
        hits.append(str(path.resolve()))
        if len(hits) >= max_hits:
            break
    return sorted(dict.fromkeys(hits))


def _is_dataset_archive(path: Path) -> bool:
    lower = path.name.lower()
    return lower.endswith(_DATASET_ARCHIVE_SUFFIXES)


def _detect_dataset_archives(scope: Path, *, max_hits: int = 10) -> list[str]:
    hits: list[str] = []
    for path in _iter_files(scope):
        if not _is_dataset_archive(path):
            continue
        parts = {part.lower() for part in path.parts}
        if parts & {"node_modules", ".git", "__pycache__", "assistant", "analysis", "visualisation", "visualization", "runs"}:
            continue
        hits.append(str(path.resolve()))
        if len(hits) >= max_hits:
            break
    return sorted(dict.fromkeys(hits))


def _detect_archive_manifest_files(scope: Path, *, max_hits: int = 10) -> list[str]:
    hits: list[str] = []
    for path in _iter_files(scope):
        name = path.name.lower()
        if name != "filelist.txt" and not (name.endswith(".txt") and "filelist" in name):
            continue
        parts = {part.lower() for part in path.parts}
        if parts & {"node_modules", ".git", "__pycache__", "assistant", "analysis", "visualisation", "visualization", "runs"}:
            continue
        hits.append(str(path.resolve()))
        if len(hits) >= max_hits:
            break
    return sorted(dict.fromkeys(hits))


def _archive_member_format(name: str) -> str | None:
    lowered = str(name or "").strip().lower()
    for suffix in sorted(_ARCHIVE_EXTRACT_SUFFIXES, key=len, reverse=True):
        if lowered.endswith(suffix):
            return suffix.lstrip(".")
    return None


def _parse_archive_manifest_row(line: str) -> dict[str, Any] | None:
    text = line.strip()
    if not text or text.startswith("#"):
        return None
    parts = [part.strip() for part in text.split("\t")]
    if parts and parts[0].lower() in {"#archive/file", "archive/file"}:
        return None
    if len(parts) >= 2 and parts[0].lower() in {"archive", "file"}:
        size_value: int | None = None
        if len(parts) >= 4:
            try:
                size_value = int(str(parts[3]).replace(",", ""))
            except Exception:
                size_value = None
        return {
            "kind": parts[0].lower(),
            "name": parts[1],
            "size": size_value,
            "type": parts[4] if len(parts) >= 5 else "",
        }
    # Fallback for simple manifests that only list file paths.
    name = parts[0].split()[0] if parts else text.split()[0]
    if not name or name.lower() in {"file", "name"}:
        return None
    return {"kind": "file", "name": name, "size": None, "type": ""}


def _read_archive_manifest_inventory(manifest_paths: Sequence[str], *, max_lines: int = 20000) -> dict[str, Any]:
    archive_names: list[str] = []
    supported_examples: list[str] = []
    format_counts: dict[str, int] = {}
    total_file_count = 0
    supported_file_count = 0
    declared_total_size = 0
    lines_seen = 0
    truncated = False
    for manifest_value in manifest_paths:
        try:
            lines = Path(manifest_value).read_text(encoding="utf-8", errors="ignore").splitlines()
        except Exception:
            continue
        for line in lines:
            lines_seen += 1
            if lines_seen > max_lines:
                truncated = True
                break
            row = _parse_archive_manifest_row(line)
            if row is None:
                continue
            name = str(row.get("name") or "").strip()
            if not name:
                continue
            if row.get("kind") == "archive":
                archive_names.append(name)
                if isinstance(row.get("size"), int):
                    declared_total_size += int(row["size"])
                continue
            total_file_count += 1
            fmt = _archive_member_format(name)
            if fmt is None:
                continue
            supported_file_count += 1
            format_counts[fmt] = format_counts.get(fmt, 0) + 1
            if len(supported_examples) < 12:
                supported_examples.append(name)
            if isinstance(row.get("size"), int):
                declared_total_size += int(row["size"])
        if truncated:
            break
    return {
        "manifest_files": list(manifest_paths),
        "archive_names": sorted(dict.fromkeys(archive_names)),
        "total_file_count": total_file_count,
        "supported_file_count": supported_file_count,
        "format_counts": dict(sorted(format_counts.items())),
        "supported_examples": supported_examples,
        "declared_total_size": declared_total_size,
        "truncated": truncated,
    }


def _detect_fastas(dataset_root: Path) -> list[str]:
    out: list[str] = []
    root = get_data_root()
    for candidate in (
        root / "genome" / "hg38.fa",
        root / "reference" / "hg38.fa",
        dataset_root / "genome" / "hg38.fa",
    ):
        if candidate.exists():
            out.append(str(candidate.resolve()))
    return sorted(dict.fromkeys(out))


def _detect_run_dirs(dataset_root: Path) -> list[str]:
    runs_root = dataset_root / "runs"
    if not runs_root.exists() or not runs_root.is_dir():
        return []
    out = [str(path.resolve()) for path in sorted(runs_root.iterdir()) if path.is_dir()]
    return out[:20]


def _detect_named_files(scope: Path, *, file_name: str, parent_name: str | None = None, max_hits: int = 20) -> list[str]:
    hits: list[str] = []
    for path in _iter_files(scope):
        if path.name != file_name:
            continue
        if parent_name is not None and path.parent.name != parent_name:
            continue
        hits.append(str(path.resolve()))
        if len(hits) >= max_hits:
            break
    return sorted(dict.fromkeys(hits))


def _detect_matching_files(scope: Path, *, pattern: str, parent_name: str | None = None, max_hits: int = 20) -> list[str]:
    hits: list[str] = []
    for path in _iter_files(scope):
        if not fnmatch(path.name, pattern) and not path.match(pattern):
            continue
        if parent_name is not None and path.parent.name != parent_name:
            continue
        hits.append(str(path.resolve()))
        if len(hits) >= max_hits:
            break
    return sorted(dict.fromkeys(hits))


def _sort_existing_paths_by_mtime(paths: Sequence[str], *, newest_first: bool = True) -> list[str]:
    unique = list(dict.fromkeys(paths))

    def key(value: str) -> tuple[float, str]:
        try:
            return (Path(value).stat().st_mtime, str(value))
        except Exception:
            return (-1.0, str(value))

    return sorted(unique, key=key, reverse=newest_first)


def _sort_existing_paths_by_size(paths: Sequence[str]) -> list[str]:
    def key(value: str) -> tuple[int, str]:
        try:
            path = Path(value)
            if path.is_file():
                return (path.stat().st_size, str(path))
            if path.is_dir():
                return (sum(p.stat().st_size for p in path.rglob("*") if p.is_file()), str(path))
        except Exception:
            pass
        return (10**18, str(value))

    return sorted(dict.fromkeys(paths), key=key)


def _detect_experiment_summaries(dataset_root: Path) -> list[str]:
    experiments_root = dataset_root / "experiments"
    if not experiments_root.exists() or not experiments_root.is_dir():
        return []
    out: list[str] = []
    for path in experiments_root.rglob("summary.json"):
        if path.is_file():
            out.append(str(path.resolve()))
            if len(out) >= 20:
                break
    return sorted(dict.fromkeys(out))


def _repo_config_candidates() -> list[str]:
    repo_root = application_root()
    out: list[str] = []
    for rel in _CANDIDATE_CONFIG_NAMES:
        path = repo_root / rel
        if path.exists():
            out.append(str(path.resolve()))
    return out


def scan_project_profile(
    input_path: str | Path,
    *,
    fasta_path: str | Path | None = None,
) -> ProjectProfile:
    from .conversations import ConversationStore, current_conversation

    thread_id = current_conversation()
    if not thread_id:
        return _scan_project_profile(input_path, fasta_path=fasta_path)
    workspace = ConversationStore().source_workspace(thread_id, input_path)
    token = _INPUTS_ONLY.set(True)
    try:
        profile = _scan_project_profile(input_path, fasta_path=fasta_path, exact_root=True)
    finally:
        _INPUTS_ONLY.reset(token)
    outputs = _scan_project_profile(workspace, fasta_path=fasta_path, exact_root=True)
    # Inputs stay in place. Only this conversation supplies reusable analysis state.
    generated_fields = {
        "cohort_run_dirs", "cohort_summary_files", "report_files", "assistant_report_files",
        "assistant_review_files", "agent_review_files", "cfdna_analysis_summary_files",
        "cfdna_raw_signal_analysis_summary_files", "preprocessing_summary_files",
        "preprocessing_run_state_files", "visualization_summary_files", "cfdna_raw_signal_summary_files",
        "cfdna_browser_track_comparison_summary_files", "cfdna_browser_track_comparison_report_files",
        "method_advice_files", "wsi_summary_files", "multimodal_summary_files",
        "assay_completion_files",
        "scientific_method_completion_files",
    }
    for name in profile.__dataclass_fields__:
        current, produced = getattr(profile, name), getattr(outputs, name)
        if name in generated_fields:
            setattr(profile, name, produced)
        elif isinstance(current, list) and name not in {"notes", "repo_config_candidates", "label_tables", "genome_fastas"}:
            setattr(profile, name, current + [item for item in produced if item not in current])
    profile.dataset_root = str(workspace)
    profile.conversation_id = thread_id
    return profile


def _scan_project_profile(
    input_path: str | Path,
    *,
    fasta_path: str | Path | None = None,
    exact_root: bool = False,
) -> ProjectProfile:
    resolved = resolve_data_path(input_path, path_kind="assistant input path", must_exist=True)
    selected_root = resolved if resolved.is_dir() else resolved.parent
    dataset_root = selected_root if exact_root else _dataset_root_from_path(selected_root)
    dataset_name = dataset_root.name
    blood_profiles: list[DetectedInputProfile] = []
    notes: list[str] = []
    scanned_files = _iter_files(dataset_root)
    scan_file_limit_reached = len(scanned_files) >= _DATASET_SCAN_MAX_FILES
    if scan_file_limit_reached:
        notes.append(
            f"Dataset scan reached the {_DATASET_SCAN_MAX_FILES} file safety limit; planning is based on the first scanned files plus known manifests."
        )

    for candidate_dir in _detect_blood_candidate_dirs(resolved):
        try:
            blood_profiles.append(detect_blood_input_profile(candidate_dir, fasta_path=fasta_path))
        except Exception:
            continue

    compressed_archives = _detect_dataset_archives(dataset_root)
    archive_manifest_files = _detect_archive_manifest_files(dataset_root)
    compressed_archive_inventory = _read_archive_manifest_inventory(archive_manifest_files)
    browser_track_inputs = _detect_hint_files(dataset_root, suffixes=_BROWSER_TRACK_SUFFIXES, max_hits=20)
    if not blood_profiles:
        if compressed_archives:
            notes.append("Compressed dataset archives were detected; prepare/extract them before raw-input analysis.")
            manifest_supported = int(compressed_archive_inventory.get("supported_file_count") or 0)
            if manifest_supported:
                formats = compressed_archive_inventory.get("format_counts") or {}
                format_text = ", ".join(f"{key}={value}" for key, value in list(formats.items())[:6])
                notes.append(
                    f"Archive manifest indicates {manifest_supported} supported liquid-biopsy file(s)"
                    + (f" inside the archive ({format_text})." if format_text else " inside the archive.")
                )
        elif browser_track_inputs:
            notes.append(
                f"Browser-track liquid-biopsy inputs were detected ({len(browser_track_inputs)} file(s)); raw-signal analysis can start directly."
            )
        else:
            notes.append("No supported blood-signal raw inputs were detected under the selected path.")

    cfdna_feature_dirs = _detect_feature_dirs(dataset_root, "cfdna_features__")
    blood_feature_dirs = _detect_feature_dirs(dataset_root, "blood_features__")
    cnv_matrix_tables = _detect_signal_matrix_tables(dataset_root, kind="cnv_matrix", max_hits=10)
    methylation_matrix_tables = _detect_signal_matrix_tables(dataset_root, kind="methylation_matrix", max_hits=10)
    signal_matrix_tables = _detect_signal_matrix_tables(dataset_root, kind="signal_matrix", max_hits=10)
    label_tables = _detect_label_tables(dataset_root)
    dataset_sample_ids = _infer_dataset_sample_ids(
        blood_profiles=blood_profiles,
        feature_dirs=[*cfdna_feature_dirs, *blood_feature_dirs],
        matrix_tables=[*cnv_matrix_tables, *methylation_matrix_tables, *signal_matrix_tables],
    )
    metadata_profile = build_metadata_profile(label_tables, sample_ids=dataset_sample_ids)
    if metadata_profile.available:
        notes.append(
            f"Metadata profile selected `{Path(metadata_profile.selected_table or '').name}` column `{metadata_profile.label_col}` "
            f"with {metadata_profile.matched_samples or metadata_profile.labeled_samples} labeled sample(s); mode={metadata_profile.supervision_mode}."
        )
    elif label_tables:
        notes.append("Metadata-like tables were detected, but no reliable categorical sample label could be selected automatically.")
    preprocessing_run_state_files = _detect_named_files(dataset_root, file_name="preprocessing_run_state.json")
    incomplete_preprocessing_runs = []
    for state_path in preprocessing_run_state_files[:10]:
        try:
            payload = json.loads(Path(state_path).read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(payload.get("status") or "").strip().lower() != "completed":
            incomplete_preprocessing_runs.append(payload)
    if incomplete_preprocessing_runs:
        notes.append(
            f"Detected {len(incomplete_preprocessing_runs)} incomplete preprocessing run state file(s); "
            "a later run can resume completed sample-level outputs instead of starting from zero."
        )

    return ProjectProfile(
        input_path=str(resolved),
        dataset_root=str(dataset_root),
        dataset_name=dataset_name,
        blood_candidates=blood_profiles,
        cfdna_feature_dirs=cfdna_feature_dirs,
        blood_feature_dirs=blood_feature_dirs,
        frag_dirs=_detect_dirs_containing(dataset_root, pattern="*_length_hist.parquet"),
        meth_summary_files=_detect_named_files(dataset_root, file_name="meth_proxy_summary.parquet"),
        cnv_dirs=_detect_dirs_containing(dataset_root, pattern="*_bin_counts.parquet"),
        coverage_inputs=_detect_hint_files(dataset_root, suffixes=_RAW_COVERAGE_SUFFIXES, max_hits=10),
        preprocessed_bin_dirs=sorted(
            dict.fromkeys(
                _detect_dirs_containing(dataset_root, pattern="*_corrected_bins.csv", max_hits=10)
                + _detect_dirs_containing(dataset_root, pattern="*_bin_counts.csv", max_hits=10)
            )
        ),
        variant_inputs=sorted(
            dict.fromkeys(
                _detect_dirs_containing(dataset_root, pattern="*_preprocessed.csv", max_hits=10)
                + _detect_hint_files(
                    dataset_root,
                    suffixes=(".csv", ".tsv", ".txt", ".parquet"),
                    any_tokens=("preprocessed", "variant", "vaf", "mutation", "mutations"),
                    max_hits=10,
                )
                + _detect_hint_files(
                    dataset_root,
                    suffixes=(".csv.gz", ".tsv.gz"),
                    any_tokens=("preprocessed", "variant", "vaf", "mutation", "mutations"),
                    max_hits=10,
                )
                + _detect_hint_files(dataset_root, suffixes=_VARIANT_SUFFIXES, max_hits=10)
                + _detect_hint_files(
                    dataset_root,
                    suffixes=_TABLE_SUFFIXES,
                    any_tokens=("variant", "vaf", "mutation", "mutations"),
                    max_hits=10,
                )
            )
        ),
        region_panel_beds=_detect_hint_files(
            dataset_root,
            suffixes=(".bed", ".bed.gz"),
            any_tokens=("region_set", "regionset", "promoter", "enhancer", "ocr", "panel", "gene_body"),
            max_hits=10,
        ),
        background_region_beds=_detect_hint_files(
            dataset_root,
            suffixes=(".bed", ".bed.gz"),
            any_tokens=("background", "bg"),
            max_hits=10,
        ),
        blacklist_region_beds=_detect_hint_files(
            dataset_root,
            suffixes=(".bed", ".bed.gz"),
            any_tokens=("blacklist", "problematic", "exclude"),
            max_hits=10,
        ),
        scale_tables=_detect_hint_files(
            dataset_root,
            suffixes=_TABLE_SUFFIXES,
            any_tokens=("spike", "scale", "norm_factor", "normalization_factor"),
            max_hits=10,
        ),
        bin_annotation_tables=_detect_hint_files(
            dataset_root,
            suffixes=_TABLE_SUFFIXES,
            any_tokens=("bin_annotation", "mappability", "gc"),
            max_hits=10,
        ),
        region_signal_tables=_detect_hint_files(
            dataset_root,
            suffixes=_TABLE_SUFFIXES,
            required_tokens=("region",),
            any_tokens=("signal", "profile", "meta"),
            max_hits=10,
        ),
        cnv_matrix_tables=cnv_matrix_tables,
        methylation_matrix_tables=methylation_matrix_tables,
        signal_matrix_tables=signal_matrix_tables,
        assay_manifests=[str(p.resolve()) for p in scanned_files if p.name.endswith(".assay.json") and p.resolve().is_relative_to(dataset_root.resolve())],
        assay_completion_files=_detect_named_files(dataset_root, file_name="assay_completion.json"),
        scientific_method_manifests=[str(p.resolve()) for p in scanned_files if p.name.endswith(".method.json") and p.resolve().is_relative_to(dataset_root.resolve())][:32],
        scientific_method_completion_files=_detect_named_files(dataset_root, file_name="method_completion.json"),
        sample_time_tables=_detect_hint_files(
            dataset_root,
            suffixes=_TABLE_SUFFIXES,
            any_tokens=("time", "timeline", "longitudinal"),
            max_hits=10,
        ),
        arm_annotation_tables=_detect_hint_files(
            dataset_root,
            suffixes=_TABLE_SUFFIXES + (".bed", ".bed.gz"),
            any_tokens=("arm", "cytoband"),
            max_hits=10,
        ),
        matched_normal_variant_inputs=_detect_hint_files(
            dataset_root,
            suffixes=_VARIANT_SUFFIXES + _TABLE_SUFFIXES,
            any_tokens=("normal", "pbmc", "wbc"),
            max_hits=10,
        ),
        end_motif_tables=_detect_hint_files(
            dataset_root,
            suffixes=_TABLE_SUFFIXES,
            any_tokens=("motif",),
            max_hits=10,
        ),
        loci_tables=_detect_hint_files(
            dataset_root,
            suffixes=_TABLE_SUFFIXES,
            any_tokens=("loci", "locus"),
            max_hits=10,
        ),
        browser_track_inputs=browser_track_inputs,
        slide_feature_dirs=[] if not _LEGACY_PATHOLOGY_IMAGE_FEATURES_ENABLED else _detect_feature_dirs(dataset_root, "wsi_slide_features__"),
        tile_feature_dirs=[] if not _LEGACY_PATHOLOGY_IMAGE_FEATURES_ENABLED else _detect_feature_dirs(dataset_root, "wsi_tile_features__"),
        slide_dirs=[] if not _LEGACY_PATHOLOGY_IMAGE_FEATURES_ENABLED else _detect_slide_dirs(dataset_root),
        label_tables=label_tables,
        metadata_profile=metadata_profile,
        genome_fastas=_detect_fastas(dataset_root),
        repo_config_candidates=_repo_config_candidates(),
        scanned_file_count=len(scanned_files),
        scan_file_limit_reached=scan_file_limit_reached,
        compressed_archives=compressed_archives,
        archive_manifest_files=archive_manifest_files,
        compressed_archive_inventory=compressed_archive_inventory,
        cohort_run_dirs=_detect_run_dirs(dataset_root),
        cohort_summary_files=_detect_named_files(dataset_root, file_name="cohort_summary.json"),
        report_files=_detect_named_files(dataset_root, file_name="report.html", parent_name="reports"),
        assistant_report_files=sorted(
            dict.fromkeys(
                _detect_matching_files(dataset_root, pattern="autopilot_report_*.md", parent_name="reports", max_hits=20)
                + _detect_matching_files(dataset_root, pattern="review_report_*.md", parent_name="reports", max_hits=20)
                + _detect_matching_files(dataset_root, pattern="joint_autopilot_report_*.md", parent_name="joint_reports", max_hits=20)
            )
        ),
        assistant_review_files=_detect_matching_files(dataset_root, pattern="assistant_review_*.json", parent_name="reviews", max_hits=20),
        agent_review_files=_detect_named_files(dataset_root, file_name="agent_summary.json"),
        cfdna_analysis_summary_files=_detect_named_files(dataset_root, file_name="cfdna_analysis_summary.json"),
        cfdna_raw_signal_analysis_summary_files=_detect_named_files(dataset_root, file_name="cfdna_raw_signal_analysis_summary.json"),
        preprocessing_summary_files=_detect_named_files(dataset_root, file_name="preprocessing_summary.json"),
        preprocessing_run_state_files=preprocessing_run_state_files,
        visualization_summary_files=_detect_named_files(dataset_root, file_name="cfdna_visualisation_summary.json"),
        cfdna_raw_signal_summary_files=_detect_named_files(dataset_root, file_name="cfdna_raw_signal_summary.json"),
        cfdna_browser_track_comparison_summary_files=_detect_named_files(
            dataset_root,
            file_name="cfdna_browser_track_comparison_summary.json",
        ),
        cfdna_browser_track_comparison_report_files=_detect_named_files(
            dataset_root,
            file_name="cfdna_browser_track_comparison_report.md",
        ),
        method_advice_files=_detect_named_files(dataset_root, file_name="liquid_biopsy_method_advice.json"),
        wsi_summary_files=[] if not _LEGACY_PATHOLOGY_IMAGE_FEATURES_ENABLED else _detect_named_files(dataset_root, file_name="pipeline_summary.json"),
        multimodal_summary_files=[] if not _LEGACY_PATHOLOGY_IMAGE_FEATURES_ENABLED else _detect_experiment_summaries(dataset_root),
        notes=notes,
    )


def _goal_intents(goal: str) -> list[str]:
    text = _normalise_goal(goal).lower()
    ranked: list[tuple[int, str]] = []
    has_raw_cues = any(
        token in text
        for token in ("raw", "browser", "track", "locus", "motif", "periodicity", "metaprofile", "timepoint", "timeline")
    )
    if has_raw_cues:
        if any(token in text for token in ("preprocess", "pre-processing", "cleanup", "clean up", "normalize", "normalise", "filter")):
            ranked.append((-3, "blood_preprocessing"))
        if any(token in text for token in ("analysis", "analyze", "summary", "vaf", "trajectory", "burden", "timeline", "motif", "raw")):
            ranked.append((-2, "cfdna_raw_signal_analysis"))
        if any(token in text for token in ("visual", "plot", "browser", "track", "locus", "heatmap", "metaprofile", "periodicity", "raw")):
            ranked.append((-1, "cfdna_raw_signal_visualization"))
    intent_keywords: tuple[tuple[str, tuple[str, ...]], ...] = (
        (
            "method_advisor",
            (
                "method",
                "methods",
                "tool",
                "tools",
                "algorithm",
                "algorithms",
                "workflow choice",
                "best available",
                "finaletoolkit",
                "delfi",
                "cfdnapro",
                "griffin",
                "liquorice",
                "lbfextract",
                "cfdnapipe",
                "cfdna-uniflow",
                "uniflow",
                "cfdnafe",
                "cfdnaanalyzer",
                "emit",
                "deepfrag",
                "ichor",
                "ichorcna",
                "qdnaseq",
                "wisecondor",
                "wisecondorx",
                "hmmcopy",
                "readcounter",
                "cnvkit",
                "control-freec",
                "freec",
                "copywriter",
                "facets",
                "purecn",
                "bayescnv",
                "qsea",
                "medips",
                "bismark",
                "methyldackel",
                "finaleme",
                "cftools",
                "cfsort",
                "cancerdetector",
                "cfdeconvolve",
                "methylbert",
                "cfdecon",
                "celfie-ish",
                "celfie",
                "celfeer",
                "uxm",
                "methatlas",
                "meth_atlas",
                "cfnome",
                "metdecode",
                "cpgpt",
                "methylgpt",
                "methformer",
                "cfmethylpre",
                "dorado",
                "modkit",
                "fgbio",
                "mutect",
                "lofreq",
                "vardict",
                "salmon",
                "srnabench",
                "mirge",
                "ctc",
                "proteomics",
                "方法",
                "工具",
                "算法",
            ),
        ),
        ("review_results", ("review", "summary", "summarise", "summarize", "interpret", "explain", "results")),
        ("raw_sequence_preparation", ("fastq", "fq", "raw reads", "raw sequencing", "align", "alignment", "bam", "cram")),
        ("blood_preprocessing", ("preprocess", "pre-processing", "cleanup", "clean up", "normalize", "normalise", "filter raw")),
        ("pipeline", ("pipeline", "qc", "fragment", "cnv", "methyl", "report", "cohort")),
        ("cfdna_analysis", ("analysis", "analyze", "outlier", "distance", "correlation", "heatmap", "neighbor")),
        ("cfdna_raw_signal_analysis", ("raw analysis", "raw-signal analysis", "vaf summary", "arm burden", "motif summary", "timeline summary")),
        ("blood_encoding", ("encode", "embedding", "encoder", "blood", "cfdna", "cfchip", "medip", "lpwgs", "variant")),
        ("visualization", ("visual", "plot", "umap", "tsne", "pca")),
        ("cfdna_raw_signal_visualization", ("raw plot", "raw signal", "browser", "locus", "track", "metaprofile", "periodicity", "fragment length")),
    )
    for intent, keywords in intent_keywords:
        matches = [text.find(token) for token in keywords if token in text]
        if matches:
            ranked.append((min(matches), intent))
    ranked.sort(key=lambda item: item[0])
    ordered: list[str] = []
    for _, intent in ranked:
        if intent not in ordered:
            ordered.append(intent)
    return ordered


def _timestamp_token() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _goal_allows_result_driven_override(goal: str, intents: list[str], insights: ResultPlanningInsights) -> bool:
    if not insights.available or not insights.recommended_task_key:
        return False
    text = _normalise_goal(goal).lower()
    next_plan_cues = (
        "next",
        "continue",
        "after",
        "latest",
        "current result",
        "new plan",
        "replan",
        "re-plan",
        "what should",
        "plan",
        "下一步",
        "继续",
        "重新规划",
    )
    broad_workflow_cues = ("end-to-end", "autopilot", "full analysis", "complete analysis", "完整分析", "自动分析")
    if not intents:
        return True
    if insights.recommendation_kind == "gap":
        if any(token in text for token in next_plan_cues + broad_workflow_cues):
            return True
        strong_explicit_intents = {
            "method_advisor",
            "blood_preprocessing",
            "blood_encoding",
            "visualization",
            "cfdna_raw_signal_analysis",
            "cfdna_raw_signal_visualization",
        }
        return not any(intent in strong_explicit_intents for intent in intents)
    if any(token in text for token in next_plan_cues):
        return True
    return False


def _result_followup_item_score(item: dict[str, Any]) -> int:
    if item.get("priority_score") is not None:
        try:
            return int(item.get("priority_score") or 0) + 4
        except Exception:
            return 24
    kind = str(item.get("kind") or "").strip()
    severity = str(item.get("severity") or "").strip()
    score = 10
    if severity == "follow_up":
        score += 35
    if kind == "label_effect_ranking":
        score += 30
    elif kind == "sample_outliers":
        score += 25
    elif kind == "label_group_summary":
        score += 18
    elif kind == "metadata_labels_used":
        score += 12
    if str(item.get("evidence") or "").strip():
        score += 5
    return score


def _result_followup_task_bias(task_key: str) -> int:
    # Prefer concrete analysis/visualization before generic review. ToolCard
    # readiness and completed-output checks still decide whether a task is legal.
    return {
        "cfdna_browser_track_focused_followup": 30,
        "cfdna_browser_track_comparison": 24,
        "cfdna_raw_signal_analysis": 22,
        "cfdna_analysis": 20,
        "cfdna_raw_signal_visualization": 18,
        "cfdna_visualization": 18,
        "liquid_biopsy_method_advisor": 12,
        "review_results": -25,
    }.get(task_key, 0)


def _analysis_concept_key(item: dict[str, Any]) -> str:
    return str(item.get("novelty_key") or item.get("concept_id") or "").strip()


def _result_signal_concept_key(item: dict[str, Any], *, fallback_index: int | None = None) -> str:
    if key := _analysis_concept_key(item):
        return key
    return build_analysis_concept_novelty_key(item, fallback_index=fallback_index)


def _result_signal_followup_task_key(
    profile: ProjectProfile,
    tasks: list[AssistantTask],
    *,
    intents: list[str],
    result_insights: ResultPlanningInsights | None,
) -> str | None:
    if result_insights is None or not (result_insights.result_signals or result_insights.analysis_concepts):
        return None
    # Do not override a user who explicitly requested a different concrete action.
    strong_explicit_intents = {
        "method_advisor",
        "blood_preprocessing",
        "blood_encoding",
        "visualization",
        "cfdna_raw_signal_analysis",
        "cfdna_raw_signal_visualization",
        "raw_sequence_preparation",
        "review_results",
    }
    if any(intent in strong_explicit_intents for intent in intents):
        return None
    task_map = {task.key: task for task in tasks}
    candidates: dict[str, tuple[int, int, str]] = {}
    actioned_concept_keys = {
        key
        for item in result_insights.actioned_analysis_concepts
        if isinstance(item, dict) and (key := _analysis_concept_key(item))
    }
    blocked_concept_keys = {
        key
        for item in result_insights.blocked_analysis_concepts
        if isinstance(item, dict) and (key := _analysis_concept_key(item))
    }
    unavailable_concept_keys = actioned_concept_keys | blocked_concept_keys
    ordered_items = [*result_insights.result_signals, *result_insights.analysis_concepts]
    for item_index, signal_or_concept in enumerate(ordered_items):
        if _result_signal_concept_key(signal_or_concept, fallback_index=item_index) in unavailable_concept_keys:
            continue
        item_score = _result_followup_item_score(signal_or_concept)
        for task_key in signal_or_concept.get("recommended_task_keys") or []:
            text = str(task_key).strip()
            if not text:
                continue
            task = task_map.get(text)
            if task is None or not task.ready:
                continue
            if _workflow_completion_status(profile, text) == "complete":
                continue
            score = item_score + _result_followup_task_bias(text)
            previous = candidates.get(text)
            candidate = (score, -item_index, text)
            if previous is None or candidate > previous:
                candidates[text] = candidate
    if not candidates:
        return None
    return max(candidates.values())[2]


def _append_unique_task_keys(out: list[str], *task_keys: str) -> None:
    for task_key in task_keys:
        if task_key and task_key not in out:
            out.append(task_key)


def _method_advice_internal_followup_task_keys(insights: ResultPlanningInsights) -> list[str]:
    """Translate method-advice content into safe internal task families.

    Method-advice reports often recommend external tools first. This mapper only
    extracts the internal fallback direction; readiness and completion are still
    checked by the planner before any task is recommended.
    """
    if not insights.method_advice:
        return []
    chunks: list[str] = []
    for advice in insights.method_advice[:5]:
        chunks.append(str(advice.get("query") or ""))
        chunks.extend(str(item) for item in advice.get("detected_focus") or [] if str(item).strip())
        chunks.extend(str(item) for item in advice.get("internal_defaults") or [] if str(item).strip())
        for group_name in ("top_methods", "ready_methods", "resource_limited_methods", "fallback_methods"):
            for method in advice.get(group_name) or []:
                if not isinstance(method, dict):
                    continue
                chunks.extend(
                    str(method.get(field) or "")
                    for field in (
                        "key",
                        "title",
                        "signal_family",
                        "availability",
                        "maturity",
                        "internal_fallback",
                    )
                )
                chunks.extend(str(item) for item in method.get("missing_required") or [] if str(item).strip())
                chunks.extend(str(item) for item in method.get("external_missing") or [] if str(item).strip())
    text = _normalize_lookup_token(" ".join(chunks))
    candidates: list[str] = []
    if _contains_any(
        text,
        (
            "variant",
            "variants",
            "vaf",
            "mutation",
            "mutations",
            "snv",
            "indel",
            "ctdna",
            "umi",
            "caller",
            "vcf",
            "maf",
        ),
    ):
        _append_unique_task_keys(candidates, "cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization")
    if _contains_any(
        text,
        (
            "fragment",
            "fragmentomics",
            "fragmentation",
            "motif",
            "motifs",
            "end motif",
            "nucleosome",
            "nucleosomal",
            "wps",
            "finaletoolkit",
            "cfdnapro",
            "lbfextract",
            "griffin",
        ),
    ):
        _append_unique_task_keys(candidates, "cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization")
    if _contains_any(
        text,
        (
            "cnv",
            "copy number",
            "copy-number",
            "copywriter",
            "qdnaseq",
            "wisecondor",
            "wisecondorx",
            "ichor",
            "cnvkit",
            "hmmcopy",
            "freec",
            "facets",
            "purecn",
            "bayescnv",
            "arm burden",
            "aneuploid",
            "lpwgs",
            "ulpwgs",
        ),
    ):
        _append_unique_task_keys(candidates, "cfdna_analysis", "cfdna_visualization", "cfdna_raw_signal_analysis")
    if _contains_any(
        text,
        (
            "methylation",
            "methylome",
            "methyl",
            "cpg",
            "cpgpt",
            "methylgpt",
            "methformer",
            "methylbert",
            "cfmedip",
            "medip",
            "bisulfite",
            "qsea",
            "medips",
            "cftools",
            "cfsort",
            "methatlas",
            "celfeer",
            "cfdecon",
            "metdecode",
        ),
    ):
        _append_unique_task_keys(candidates, "cfdna_analysis", "cfdna_visualization")
    if _contains_any(
        text,
        (
            "region",
            "regional",
            "coverage",
            "metaprofile",
            "locus",
            "loci",
            "browser",
            "track",
            "bedgraph",
            "bigwig",
        ),
    ):
        _append_unique_task_keys(candidates, "cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization")
    if not candidates and _contains_any(text, ("internal fallback", "internal default", "liquid agent", "summar")):
        _append_unique_task_keys(candidates, "cfdna_analysis", "cfdna_visualization", "review_results")
    return candidates


def _method_advice_followup_task_key(
    profile: ProjectProfile,
    tasks: list[AssistantTask],
    *,
    intents: list[str],
    result_insights: ResultPlanningInsights | None,
) -> str | None:
    if result_insights is None or not result_insights.method_advice:
        return None
    strong_explicit_intents = {
        "method_advisor",
        "blood_preprocessing",
        "blood_encoding",
        "pipeline",
        "cfdna_analysis",
        "visualization",
        "cfdna_raw_signal_analysis",
        "cfdna_raw_signal_visualization",
        "raw_sequence_preparation",
        "review_results",
    }
    if any(intent in strong_explicit_intents for intent in intents):
        return None
    task_map = {task.key: task for task in tasks}
    for task_key in _method_advice_internal_followup_task_keys(result_insights):
        task = task_map.get(task_key)
        if task is None or not task.ready:
            continue
        if _workflow_completion_status(profile, task_key) == "complete":
            continue
        return task_key
    return None


def _recommend_task_key(
    profile: ProjectProfile,
    tasks: list[AssistantTask],
    intents: list[str],
    *,
    goal: str = "",
    result_insights: ResultPlanningInsights | None = None,
) -> str | None:
    if not tasks:
        return None
    intent_to_task_keys: dict[str, tuple[str, ...]] = {
        "review_results": ("review_results",),
        "raw_sequence_preparation": ("prepare_raw_sequence_alignment",),
        "blood_preprocessing": ("blood_preprocessing",),
        "pipeline": ("cohort_pipeline",),
        "cfdna_analysis": ("cfdna_analysis",),
        "cfdna_raw_signal_analysis": ("cfdna_raw_signal_analysis",),
        "blood_encoding": ("blood_encoding",),
        "visualization": ("cfdna_visualization",),
        "cfdna_raw_signal_visualization": ("cfdna_raw_signal_visualization",),
        "method_advisor": ("liquid_biopsy_method_advisor",),
    }
    task_map = {task.key: task for task in tasks}
    def task_completed(task: AssistantTask) -> bool:
        return _task_completion_status(profile, task) == "complete"

    def task_runnable(task: AssistantTask | None) -> bool:
        return bool(task is not None and task.ready and not task_completed(task))

    goal_text = _normalise_goal(goal).lower()
    substantive_ready_tasks = [
        task
        for task in tasks
        if task_runnable(task) and task.key not in {"review_results", "liquid_biopsy_method_advisor"}
    ]
    continue_or_plan_cue = any(
        token in goal_text
        for token in (
            "next",
            "continue",
            "latest",
            "new plan",
            "replan",
            "re-plan",
            "plan",
            "下一步",
            "继续",
            "重新规划",
        )
    )
    explicit_review_cue = _goal_explicitly_requests_review(goal_text)
    archive_task = task_map.get("prepare_dataset_archives")
    if task_runnable(archive_task):
        return archive_task.key
    focused_browser_task = task_map.get("cfdna_browser_track_focused_followup")
    if _browser_track_focus_requested(goal) and task_runnable(focused_browser_task):
        return focused_browser_task.key
    browser_compare_task = task_map.get("cfdna_browser_track_comparison")
    if (
        _browser_track_focus_requested(goal)
        and not profile.cfdna_browser_track_comparison_summary_files
        and task_runnable(browser_compare_task)
    ):
        return browser_compare_task.key
    explicit_review_task = task_map.get("review_results")
    if explicit_review_cue and task_runnable(explicit_review_task):
        return explicit_review_task.key
    if result_insights is not None and _goal_allows_result_driven_override(goal, intents, result_insights):
        task = task_map.get(result_insights.recommended_task_key or "")
        if task_runnable(task):
            if task.key not in {"review_results", "liquid_biopsy_method_advisor"}:
                return task.key
            if not substantive_ready_tasks:
                return task.key
    signal_task_key = _result_signal_followup_task_key(
        result_insights=result_insights,
        profile=profile,
        tasks=tasks,
        intents=intents,
    )
    if signal_task_key is not None:
        return signal_task_key
    method_advice_task_key = _method_advice_followup_task_key(
        result_insights=result_insights,
        profile=profile,
        tasks=tasks,
        intents=intents,
    )
    if method_advice_task_key is not None:
        return method_advice_task_key
    if result_insights is not None and result_insights.recommendation_kind in {"blocked", "complete"}:
        if "review_results" not in intents and "method_advisor" not in intents:
            actionable_ready_tasks = [
                task
                for task in tasks
                if task_runnable(task) and task.key not in {"review_results", "liquid_biopsy_method_advisor"}
            ]
            if not actionable_ready_tasks:
                return None
    for intent in intents:
        for task_key in intent_to_task_keys.get(intent, ()):
            if task_key == "review_results" and continue_or_plan_cue and not explicit_review_cue and substantive_ready_tasks:
                continue
            task = task_map.get(task_key)
            if task_runnable(task):
                return task_key
    for intent in intents:
        for task_key in intent_to_task_keys.get(intent, ()):
            if task_key == "review_results" and continue_or_plan_cue and not explicit_review_cue and substantive_ready_tasks:
                continue
            task = task_map.get(task_key)
            if task_runnable(task):
                return task_key
    raw_sequence_task = task_map.get("prepare_raw_sequence_alignment")
    if task_runnable(raw_sequence_task):
        return raw_sequence_task.key
    for fallback_key in (
        "prepare_raw_sequence_alignment",
        "blood_preprocessing",
        "cfdna_analysis",
        "blood_encoding",
        "cohort_pipeline",
        "cfdna_visualization",
        "cfdna_raw_signal_analysis",
        "cfdna_raw_signal_visualization",
        "cfdna_browser_track_focused_followup",
        "cfdna_browser_track_comparison",
        "liquid_biopsy_method_advisor",
        "review_results",
    ):
        task = task_map.get(fallback_key)
        if task_runnable(task):
            return fallback_key
    return None


_WORKFLOW_TASK_ORDER: dict[str, int] = {
    "prepare_dataset_archives": 0,
    "prepare_raw_sequence_alignment": 5,
    "blood_preprocessing": 10,
    "blood_encoding": 20,
    "cohort_pipeline": 30,
    "cfdna_analysis": 40,
    "cfdna_visualization": 50,
    "cfdna_raw_signal_analysis": 60,
    "cfdna_raw_signal_visualization": 70,
    "cfdna_browser_track_comparison": 75,
    "cfdna_browser_track_focused_followup": 76,
    "liquid_biopsy_method_advisor": 80,
    "review_results": 900,
    "final_report": 950,
}


def _workflow_task_order(task_key: str) -> int:
    return _WORKFLOW_TASK_ORDER.get(task_key, 500)


def _workflow_expected_output(task_key: str) -> str:
    if task_key.startswith("method_"):
        return "Scientific method report, numerical tables, figures and versioned provenance under analysis/methods/."
    if task_key.startswith("assay_"):
        return "Scientific Markdown report with embedded figures and full measurement/QC tables under analysis/assay_tables/."
    return {
        "prepare_dataset_archives": "Supported liquid-biopsy files extracted under raw_extracted/.",
        "prepare_raw_sequence_alignment": "Aligned BAM/CRAM or fragment interval files available for downstream cfDNA preprocessing.",
        "blood_preprocessing": "Cleaned interval, bin, region, or variant summaries under preprocessed/.",
        "blood_encoding": "Reusable blood-signal feature store under features/.",
        "cohort_pipeline": "Cohort QC, fragmentomics, CNV, methylation-proxy, and report artifacts under runs/.",
        "cfdna_analysis": "Numeric cfDNA summaries under analysis/cfdna/.",
        "cfdna_visualization": "Reviewable figures and plot summaries under visualisation/cfdna/.",
        "cfdna_raw_signal_analysis": "Raw-signal numeric summaries under analysis/cfdna_raw/.",
        "cfdna_raw_signal_visualization": "Raw-signal figures under visualisation/cfdna_raw/.",
        "cfdna_browser_track_comparison": "Second-pass browser-track comparison tables, figures, and markdown report under analysis/cfdna_raw_followup/.",
        "cfdna_browser_track_focused_followup": "Focused browser-track follow-up report with embedded tables and figures under analysis/cfdna_raw_followup/.",
        "liquid_biopsy_method_advisor": "Method-advice report comparing available inputs with mature liquid-biopsy tools.",
        "review_results": "Consolidated assistant review under assistant/reviews/.",
        "final_report": "Integrated run report and refreshed Results panel.",
    }.get(task_key, "Task-specific outputs in the dataset workspace.")


def _latest_incomplete_verification_task_keys(profile: ProjectProfile) -> set[str]:
    try:
        from .ledger import PlanLedger

        evaluation = PlanLedger(profile.dataset_root).latest_evaluation()
    except Exception:
        evaluation = None
    if not isinstance(evaluation, dict):
        return set()
    out: set[str] = set()
    for issue in evaluation.get("verification_issues") or []:
        if not isinstance(issue, dict):
            continue
        task_key = str(issue.get("task_key") or "").strip()
        if not task_key:
            continue
        missing = [item for item in issue.get("missing_output_kinds") or [] if str(item).strip()]
        useful = bool(issue.get("useful_artifact_detected", True))
        if missing or not useful:
            out.add(task_key)
    return out


_VERIFICATION_RERUN_GUARD_THRESHOLD = 2


def _verification_issue_is_incomplete(issue: dict[str, Any]) -> bool:
    missing = [item for item in issue.get("missing_output_kinds") or [] if str(item).strip()]
    useful = bool(issue.get("useful_artifact_detected", True))
    return bool(missing) or not useful


def _verification_issue_signature(issue: dict[str, Any]) -> tuple[str, tuple[str, ...], bool] | None:
    task_key = str(issue.get("task_key") or "").strip()
    if not task_key:
        return None
    missing = tuple(sorted(str(item).strip() for item in issue.get("missing_output_kinds") or [] if str(item).strip()))
    useful = bool(issue.get("useful_artifact_detected", True))
    if not missing and useful:
        return None
    return (task_key, missing, useful)


def _recent_verification_issue_repeat_counts(profile: ProjectProfile, *, limit: int = 5) -> dict[tuple[str, tuple[str, ...], bool], int]:
    try:
        from .ledger import PlanLedger

        records = PlanLedger(profile.dataset_root).list_records("result_evaluation", limit=limit)
    except Exception:
        return {}
    counts: dict[tuple[str, tuple[str, ...], bool], int] = {}
    for record in records:
        for issue in record.get("verification_issues") or []:
            if not isinstance(issue, dict):
                continue
            signature = _verification_issue_signature(issue)
            if signature is None:
                continue
            counts[signature] = counts.get(signature, 0) + 1
    return counts


def _latest_repeated_verification_task_keys(profile: ProjectProfile) -> set[str]:
    """Tasks whose latest incomplete verification issue has repeated recently.

    This is a backend loop-safety guard: after the same task fails the same
    output contract repeatedly, autopilot should not blindly choose it again
    unless the user explicitly asks for a rerun.
    """

    try:
        from .ledger import PlanLedger

        latest = PlanLedger(profile.dataset_root).latest_evaluation()
    except Exception:
        latest = None
    if not isinstance(latest, dict):
        return set()
    counts = _recent_verification_issue_repeat_counts(profile)
    guarded: set[str] = set()
    for issue in latest.get("verification_issues") or []:
        if not isinstance(issue, dict):
            continue
        signature = _verification_issue_signature(issue)
        if signature is None:
            continue
        if counts.get(signature, 0) >= _VERIFICATION_RERUN_GUARD_THRESHOLD:
            guarded.add(signature[0])
    return guarded


def _workflow_completion_status(profile: ProjectProfile, task_key: str) -> str | None:
    if task_key.startswith("method_"):
        from liquidbiopsy_agent.analysis.method_dispatch import method_completion_valid
        if any(method_completion_valid(p, task_key, profile.dataset_root) for p in profile.scientific_method_completion_files):
            return "complete"
    if task_key.startswith("assay_"):
        for filename in profile.assay_completion_files:
            try:
                if task_key.startswith("assay_qc_plot_"):
                    from liquidbiopsy_agent.analysis.assay_qc_followup import qc_followup_completion_valid
                    if qc_followup_completion_valid(filename, task_key, profile.dataset_root):
                        return "complete"
                    continue
                receipt = json.loads(Path(filename).read_text(encoding="utf-8"))
                files = receipt.get("generated_files") or []
                if receipt.get("task_key") == task_key and files and all(Path(p).is_file() for p in files):
                    return "complete"
            except (OSError, ValueError, TypeError):
                continue
    if task_key in _latest_incomplete_verification_task_keys(profile):
        return None
    if task_key == "prepare_dataset_archives":
        raw_extracted = Path(profile.dataset_root) / "raw_extracted"
        if raw_extracted.exists() and _profile_has_direct_liquid_analysis_inputs(profile):
            return "complete"
    if task_key == "blood_preprocessing" and profile.preprocessing_summary_files:
        return "complete"
    if task_key == "blood_encoding" and (profile.cfdna_feature_dirs or profile.blood_feature_dirs):
        return "complete"
    if task_key == "cohort_pipeline" and (profile.cohort_run_dirs or profile.cohort_summary_files):
        return "complete"
    if task_key == "cfdna_analysis" and profile.cfdna_analysis_summary_files:
        return "complete"
    if task_key == "cfdna_visualization" and profile.visualization_summary_files:
        return "complete"
    if task_key == "cfdna_raw_signal_analysis" and profile.cfdna_raw_signal_analysis_summary_files:
        return "complete"
    if task_key == "cfdna_raw_signal_visualization" and profile.cfdna_raw_signal_summary_files:
        return "complete"
    if task_key == "cfdna_browser_track_comparison" and profile.cfdna_browser_track_comparison_summary_files:
        return "complete"
    if task_key == "liquid_biopsy_method_advisor" and profile.method_advice_files:
        return "complete"
    if task_key == "review_results" and _assistant_review_is_current(profile):
        return "complete"
    return None


def _task_completion_status(profile: ProjectProfile, task: AssistantTask) -> str | None:
    completion = _workflow_completion_status(profile, task.key)
    if task.key == "cfdna_browser_track_focused_followup":
        focus_key = str(task.parameters.get("focus_key") or "").strip()
        if focus_key and _focused_browser_track_followup_completed(profile, focus_key):
            return "complete"
    return completion


def _drop_completed_recommendation(
    profile: ProjectProfile,
    tasks: Sequence[AssistantTask],
    recommended_key: str | None,
) -> str | None:
    if not recommended_key:
        return None
    task = next((item for item in tasks if item.key == recommended_key), None)
    if task is None:
        return recommended_key
    if _task_completion_status(profile, task) == "complete":
        return None
    return recommended_key


def _workflow_step_title(task_key: str) -> str:
    return {
        "prepare_dataset_archives": "Prepare compressed dataset archive",
        "prepare_raw_sequence_alignment": "Prepare raw sequencing reads",
        "blood_preprocessing": "Preprocess blood signals",
        "blood_encoding": "Encode blood signals",
        "cohort_pipeline": "Run cohort pipeline",
        "cfdna_analysis": "Analyze cfDNA outputs",
        "cfdna_visualization": "Create cfDNA visual review",
        "cfdna_raw_signal_analysis": "Analyze raw cfDNA signals",
        "cfdna_raw_signal_visualization": "Visualize raw cfDNA signals",
        "cfdna_browser_track_comparison": "Compare raw cfDNA track distributions",
        "cfdna_browser_track_focused_followup": "Focused browser-track follow-up",
        "liquid_biopsy_method_advisor": "Generate method advice",
        "review_results": "Review existing results",
        "final_report": "Write integrated report",
    }.get(task_key, task_key.replace("_", " ").title())


def _latest_browser_track_comparison_inputs(profile: ProjectProfile) -> dict[str, str] | None:
    root = Path(profile.dataset_root)

    def latest(pattern: str) -> str | None:
        candidates = [
            value
            for value in _detect_matching_files(root, pattern=pattern, max_hits=80)
            if not Path(value).name.startswith("._") and Path(value).is_file()
        ]
        ordered = _sort_existing_paths_by_mtime(candidates)
        return ordered[0] if ordered else None

    track_summary = latest("cfdna_raw_browser_tracks__bigbed_track_summary.csv")
    chromosome_summary = latest("cfdna_raw_browser_tracks__bigbed_chromosome_summary.csv")
    if not track_summary or not chromosome_summary:
        return None
    out = {
        "track_summary_csv": track_summary,
        "chromosome_summary_csv": chromosome_summary,
    }
    density = latest("cfdna_raw_browser_tracks__bigbed_representative_density.csv")
    if density:
        out["representative_density_csv"] = density
    return out


def _browser_track_focus_requested(goal: str) -> bool:
    text = _normalise_goal(goal).lower()
    if not text:
        return False
    browser_terms = (
        "browser track",
        "browser-track",
        "track",
        "chromosome",
        "chr",
        "density",
        "similarity",
        "correlation",
        "interval burden",
        "covered bp",
        "variability",
        "variable",
    )
    action_terms = (
        "follow-up",
        "followup",
        "focused",
        "focus",
        "specific",
        "concrete",
        "new analysis",
        "not a repeat",
        "compare",
        "strongest",
        "highest",
        "inspect",
        "drill",
    )
    return _contains_any(text, browser_terms) and _contains_any(text, action_terms)


def _browser_track_focus_key(goal: str) -> str:
    text = _normalise_goal(goal).lower()
    if not text:
        text = "browser-track-focused-followup"
    compact = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
    prefix = compact[:48].strip("-") or "browser-track-focus"
    return f"{prefix}-{digest}"


def _focused_browser_track_followup_completed(profile: ProjectProfile, focus_key: str) -> bool:
    wanted = str(focus_key or "").strip()
    if not wanted:
        return False
    for path_value in profile.cfdna_browser_track_comparison_summary_files:
        try:
            payload = json.loads(Path(path_value).read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(payload.get("focus_key") or "").strip() == wanted:
            return True
    return False


def _latest_browser_track_comparison_summary_payload(profile: ProjectProfile) -> dict[str, Any] | None:
    for path_value in _sort_existing_paths_by_mtime(profile.cfdna_browser_track_comparison_summary_files):
        try:
            payload = json.loads(Path(path_value).read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(payload.get("task") or "") == "cfdna_browser_track_comparison":
            return payload
    return None


def _default_browser_track_followup_focus(profile: ProjectProfile) -> str | None:
    payload = _latest_browser_track_comparison_summary_payload(profile)
    if not payload:
        return None
    if str(payload.get("focus_key") or "").strip():
        return None
    chromosome = str(payload.get("most_variable_chromosome") or "").strip()
    pair = payload.get("highest_similarity_pair") or []
    pair_text = ""
    if isinstance(pair, (list, tuple)) and len(pair) >= 2:
        pair_text = f"{pair[0]} vs {pair[1]}"
    top_track = str(payload.get("top_track_by_covered_bp") or payload.get("top_track_by_interval_count") or "").strip()
    parts: list[str] = []
    if chromosome:
        parts.append(f"{chromosome} interval-density variability")
    if pair_text:
        parts.append(f"the strongest chromosome-profile similarity ({pair_text})")
    if top_track:
        parts.append(f"{top_track} as the highest-burden track")
    if not parts:
        return None
    return "Follow up " + ", ".join(parts) + " using the browser-track comparison outputs."


def _latest_existing_mtime(paths: Sequence[str]) -> float | None:
    latest: float | None = None
    for value in paths:
        try:
            path = Path(value)
            if not path.exists():
                continue
            mtime = path.stat().st_mtime
        except OSError:
            continue
        latest = mtime if latest is None else max(latest, mtime)
    return latest


def _latest_review_source_mtime(profile: ProjectProfile) -> float | None:
    """Latest non-review output that a consolidated assistant review should cover."""

    return _latest_existing_mtime(
        [
            *profile.cohort_summary_files,
            *profile.report_files,
            *profile.agent_review_files,
            *profile.cfdna_analysis_summary_files,
            *profile.cfdna_raw_signal_analysis_summary_files,
            *profile.preprocessing_summary_files,
            *profile.visualization_summary_files,
            *profile.cfdna_raw_signal_summary_files,
            *profile.cfdna_browser_track_comparison_summary_files,
            *profile.cfdna_browser_track_comparison_report_files,
            *profile.method_advice_files,
        ]
    )


def _latest_consolidated_review_mtime(profile: ProjectProfile) -> float | None:
    return _latest_existing_mtime([*profile.assistant_review_files, *profile.assistant_report_files])


def _assistant_review_is_current(profile: ProjectProfile) -> bool:
    latest_review = _latest_consolidated_review_mtime(profile)
    if latest_review is None:
        return False
    latest_source = _latest_review_source_mtime(profile)
    if latest_source is None:
        return True
    return latest_review >= latest_source


def _virtual_workflow_keys_for_profile(profile: ProjectProfile, tasks: list[AssistantTask]) -> list[str]:
    task_keys = {task.key for task in tasks}
    keys: list[str] = []
    if "prepare_dataset_archives" in task_keys and not _profile_has_direct_liquid_analysis_inputs(profile):
        keys.extend(["blood_preprocessing", "cohort_pipeline", "cfdna_analysis", "cfdna_visualization", "final_report"])
    elif _project_has_raw_sequence_only(profile):
        if "prepare_raw_sequence_alignment" not in task_keys:
            keys.append("prepare_raw_sequence_alignment")
    elif profile.blood_candidates:
        if "blood_preprocessing" not in task_keys and not profile.preprocessing_summary_files:
            keys.append("blood_preprocessing")
        if "cohort_pipeline" not in task_keys and not (profile.cohort_run_dirs or profile.cohort_summary_files):
            keys.append("cohort_pipeline")
        if "cfdna_analysis" not in task_keys:
            keys.append("cfdna_analysis")
        if "cfdna_visualization" not in task_keys:
            keys.append("cfdna_visualization")
        keys.append("final_report")
    elif any(
        (
            profile.browser_track_inputs,
            profile.coverage_inputs,
            profile.variant_inputs,
            profile.region_signal_tables,
            profile.frag_dirs,
            profile.cnv_dirs,
            profile.cfdna_raw_signal_analysis_summary_files,
            profile.cfdna_raw_signal_summary_files,
            profile.cfdna_browser_track_comparison_summary_files,
        )
    ):
        if "cfdna_raw_signal_analysis" not in task_keys:
            keys.append("cfdna_raw_signal_analysis")
        if "cfdna_raw_signal_visualization" not in task_keys:
            keys.append("cfdna_raw_signal_visualization")
        if (
            "cfdna_browser_track_comparison" not in task_keys
            and (profile.cfdna_raw_signal_analysis_summary_files or profile.cfdna_raw_signal_summary_files)
        ):
            keys.append("cfdna_browser_track_comparison")
        keys.append("final_report")
    elif any(
        (
            profile.signal_matrix_tables,
            profile.cnv_matrix_tables,
            profile.methylation_matrix_tables,
            profile.variant_inputs,
            profile.coverage_inputs,
            profile.region_signal_tables,
            profile.frag_dirs,
            profile.cnv_dirs,
            profile.meth_summary_files,
        )
    ):
        if "cfdna_analysis" not in task_keys:
            keys.append("cfdna_analysis")
        if "cfdna_visualization" not in task_keys:
            keys.append("cfdna_visualization")
        keys.append("final_report")
    elif profile.assistant_report_files or profile.assistant_review_files:
        keys.append("final_report")
    return keys


def _build_workflow_steps(
    profile: ProjectProfile,
    tasks: list[AssistantTask],
    *,
    recommended_key: str | None,
) -> list[AssistantWorkflowStep]:
    ordered_tasks = sorted(enumerate(tasks), key=lambda item: (_workflow_task_order(item[1].key), item[0]))
    steps: list[AssistantWorkflowStep] = []
    seen: set[str] = set()
    previous_keys: list[str] = []
    for _, task in ordered_tasks:
        if task.key in seen:
            continue
        seen.add(task.key)
        completion = _task_completion_status(profile, task)
        if completion == "complete":
            status = "complete"
        elif task.key == recommended_key and task.ready:
            status = "next"
        elif task.ready:
            status = "ready"
        else:
            status = completion or "blocked"
        steps.append(
            AssistantWorkflowStep(
                index=len(steps) + 1,
                task_key=task.key,
                title=task.title,
                status=status,
                rationale=task.rationale,
                expected_output=_workflow_expected_output(task.key),
                ready=task.ready and completion != "complete",
                virtual=False,
                depends_on=list(previous_keys),
                missing_inputs=list(task.missing_inputs or []),
            )
        )
        previous_keys.append(task.key)

    for key in _virtual_workflow_keys_for_profile(profile, tasks):
        if key in seen:
            continue
        seen.add(key)
        completion = _workflow_completion_status(profile, key)
        status = completion or "planned_after_rescan"
        steps.append(
            AssistantWorkflowStep(
                index=len(steps) + 1,
                task_key=key,
                title=_workflow_step_title(key),
                status=status,
                rationale=(
                    "This downstream step is part of the planned workflow. The agent will rescan after earlier steps and run it automatically once its inputs exist."
                    if status != "complete"
                    else "Required outputs for this workflow step are already present."
                ),
                expected_output=_workflow_expected_output(key),
                ready=False,
                virtual=True,
                depends_on=list(previous_keys),
            )
        )
        previous_keys.append(key)

    steps.sort(key=lambda step: (_workflow_task_order(step.task_key), step.index))
    return [replace(step, index=idx) for idx, step in enumerate(steps, start=1)]


def _build_feature_contrastive_config(
    *,
    dataset_root: Path,
    blood_features_dir: str,
    tissue_features_dir: str,
    feature_mode: str,
    pairing_mode: str,
    labels_table: str | None = None,
    labels_columns: dict[str, Any] | None = None,
    blood_labels_table: str | None = None,
    blood_labels_columns: dict[str, Any] | None = None,
    tissue_labels_table: str | None = None,
    tissue_labels_columns: dict[str, Any] | None = None,
) -> Path:
    out_dir = (dataset_root / "assistant" / "generated_configs").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    token = _timestamp_token()
    config_path = out_dir / f"feature_contrastive_{feature_mode}_{token}.yaml"
    experiment_output_dir = get_experiments_root(dataset_root) / "assistant_feature_contrastive"
    models_root = get_models_root(must_exist=False)
    payload = {
        "data": {
            "feature_mode": feature_mode,
            "pairing_mode": pairing_mode,
            "blood_features_dir": _friendly_rel(Path(blood_features_dir)),
            "val_ratio": 0.2,
        },
        "model": {
            "projection_dim": 128,
            "projection_hidden_dim": 256,
            "dropout": 0.1,
            "blood_adapter_type": "residual_mlp",
            "blood_hidden_dims": [256],
            "blood_residual_scale": 1.0,
            "blood_use_layer_norm": True,
            "tissue_hidden_dims": [256],
            "tile_hidden_dims": [256],
        },
        "train": {
            "seed": 42,
            "device": "auto",
            "batch_size": 32,
            "num_workers": 0,
            "epochs": 1000,
            "checkpoint_epochs": [100, 200, 300, 500, 800, 1000],
            "lr": 0.00001,
            "weight_decay": 0.0001,
            "grad_clip_norm": 1.0,
            "temperature": 0.07,
            "class_balance": "inverse_freq",
            "class_balance_beta": 0.999,
            "output_dir": _friendly_rel(experiment_output_dir),
        },
        "export": {
            "models_root": _friendly_rel(models_root),
            "blood_enhancer_name": None,
        },
    }
    if pairing_mode == "paired":
        if not labels_table:
            raise ValueError("labels_table is required when pairing_mode='paired'")
        payload["data"]["labels_table"] = _friendly_rel(Path(labels_table))
        payload["data"]["labels_columns"] = dict(
            labels_columns
            or {
                "blood_sample_id": "blood_sample_id",
                "slide_id": "slide_id",
                "her2_label": "her2_status",
                "patient_id": "patient_id",
                "split": "split",
            }
        )
    elif pairing_mode == "label_only":
        if not blood_labels_table or not tissue_labels_table:
            raise ValueError("blood_labels_table and tissue_labels_table are required when pairing_mode='label_only'")
        payload["data"]["blood_labels_table"] = _friendly_rel(Path(blood_labels_table))
        payload["data"]["tissue_labels_table"] = _friendly_rel(Path(tissue_labels_table))
        payload["data"]["blood_labels_columns"] = dict(
            blood_labels_columns
            or {
                "blood_sample_id": "sample_id",
                "her2_label": "her2_status",
                "patient_id": "source_sample_id",
                "split": None,
            }
        )
        payload["data"]["tissue_labels_columns"] = dict(
            tissue_labels_columns
            or {
                "slide_id": "slide_id",
                "her2_label": "her2_status",
                "patient_id": "patient_barcode",
                "split": None,
            }
        )
    else:
        raise ValueError("pairing_mode must be 'paired' or 'label_only'")
    if feature_mode == "slide":
        payload["data"]["tissue_slide_features_dir"] = _friendly_rel(Path(tissue_features_dir))
    else:
        payload["data"]["tissue_tile_features_dir"] = _friendly_rel(Path(tissue_features_dir))
    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return config_path


def _find_relevant_preprocessing_summary(
    profile: ProjectProfile,
    *,
    preferred_signal: str | None = None,
) -> dict[str, Any] | None:
    candidates: list[tuple[float, dict[str, Any]]] = []
    for summary_path in profile.preprocessing_summary_files:
        path = Path(summary_path)
        payload = _load_json_maybe(path)
        if not isinstance(payload, dict):
            continue
        if _preprocessed_input_from_summary(payload)[0] is None:
            continue
        try:
            mtime = path.stat().st_mtime
        except Exception:
            mtime = 0.0
        candidates.append((mtime, payload))
    candidates.sort(key=lambda item: item[0], reverse=True)
    if preferred_signal:
        for _, payload in candidates:
            if str(payload.get("signal") or "").strip().lower() == str(preferred_signal).strip().lower():
                return payload
    return candidates[0][1] if candidates else None


def _available_preprocessing_profiles(profile: ProjectProfile, signal: str) -> list[dict[str, Any]]:
    signal_key = str(signal or "").strip().lower()
    profile_catalog = list_supported_blood_preprocessing_profiles(signal_key).get(signal_key, [])
    available: list[dict[str, Any]] = []
    for option in profile_catalog:
        required = list(option.get("required_parameters") or [])
        missing: list[str] = []
        for param_name in required:
            if param_name == "region_set_bed" and not profile.region_panel_beds:
                missing.append(param_name)
            elif param_name == "background_regions_bed" and not profile.background_region_beds:
                missing.append(param_name)
            elif param_name == "scale_table" and not profile.scale_tables:
                missing.append(param_name)
            elif param_name == "bin_annotation_table" and not profile.bin_annotation_tables:
                missing.append(param_name)
            elif param_name == "matched_normal_dir" and not profile.matched_normal_variant_inputs:
                missing.append(param_name)
        enriched = dict(option)
        enriched["missing_parameters"] = missing
        enriched["available_now"] = not missing
        available.append(enriched)
    return available


def _heuristic_preprocess_profile_from_goal(
    *,
    signal: str,
    goal: str,
    available_profiles: list[dict[str, Any]],
) -> str | None:
    text = _normalise_goal(goal).lower()
    if not text:
        return None
    profile_keys = {str(item["key"]).lower(): item for item in available_profiles if item.get("available_now")}
    if signal == "cfchip_seq":
        if any(token in text for token in ("background", "signal-over-background", "strict cfchip", "background-aware")):
            return "cfchip_background_aware" if "cfchip_background_aware" in profile_keys else None
        if any(token in text for token in ("panel", "promoter", "enhancer", "ocr", "region panel")):
            return "cfchip_panel_summary" if "cfchip_panel_summary" in profile_keys else None
    if signal in {"cfmedip_seq", "medip_seq"}:
        if any(token in text for token in ("scale", "spike", "normalized", "normalised", "strict methyl")):
            key = f"{signal.split('_')[0]}_scale_normalized_panel"
            return key if key in profile_keys else None
        if any(token in text for token in ("panel", "promoter", "enhancer", "ocr", "region panel")):
            key = f"{signal.split('_')[0]}_panel_summary"
            return key if key in profile_keys else None
    if signal in {"lpwgs", "ulpwgs"}:
        if any(token in text for token in ("cleanup only", "minimal preprocessing", "minimal pre-processing", "skip binning")):
            return f"{signal}_cleanup_only" if f"{signal}_cleanup_only" in profile_keys else None
        if any(token in text for token in ("gc", "mappability", "strict cnv", "corrected cnv")):
            return f"{signal}_gc_corrected" if f"{signal}_gc_corrected" in profile_keys else None
    if signal in {"ctdna_variant", "variant"}:
        if any(token in text for token in ("matched normal", "pbmc", "wbc")):
            return "variant_matched_normal" if "variant_matched_normal" in profile_keys else None
        if any(token in text for token in ("strict", "somatic", "chip filter", "high confidence")):
            return "variant_strict_somatic" if "variant_strict_somatic" in profile_keys else None
    return None


def _goal_requests_preprocessing_rerun(goal: str) -> bool:
    text = str(goal or "").strip().lower()
    if not text:
        return False
    rerun_tokens = (
        "rerun preprocessing",
        "re-run preprocessing",
        "run preprocessing again",
        "repeat preprocessing",
        "redo preprocessing",
        "force preprocessing",
        "force preprocess",
        "fresh preprocessing",
        "restart preprocessing",
        "start preprocessing over",
        "start over",
        "from scratch",
        "fresh start",
        "discard partial",
        "discard checkpoint",
        "ignore checkpoint",
        "重新预处理",
        "重跑预处理",
        "再次预处理",
        "强制预处理",
        "重新开始",
        "从头开始",
        "不要继续",
        "不要续跑",
        "清除中间结果",
        "丢弃中间结果",
        "忽略断点",
    )
    return any(token in text for token in rerun_tokens)


def _goal_allows_completed_task_rerun(goal: str | None) -> bool:
    text = str(goal or "").strip().lower()
    if not text:
        return False
    rerun_tokens = (
        "rerun",
        "re-run",
        "run again",
        "repeat",
        "redo",
        "force run",
        "force rerun",
        "restart",
        "start over",
        "from scratch",
        "fresh start",
        "重新开始",
        "从头开始",
        "重新跑",
        "重跑",
        "再跑",
        "强制运行",
    )
    return any(token in text for token in rerun_tokens)


def _suppress_completed_tasks_unless_rerun(
    profile: ProjectProfile,
    tasks: list[AssistantTask],
    *,
    goal: str | None,
) -> tuple[list[AssistantTask], list[str]]:
    """Keep completed analysis outputs in the plan ledger without rerunning them.

    The assistant should move forward from existing outputs by default. Completed
    tasks become workflow evidence, not fresh runnable candidates, unless the
    user explicitly requests a rerun/restart.
    """

    if _goal_allows_completed_task_rerun(goal):
        return tasks, []

    suppressed: list[str] = []
    updated: list[AssistantTask] = []
    for task in tasks:
        if _workflow_completion_status(profile, task.key) != "complete":
            updated.append(task)
            continue
        suppressed.append(task.key)
        notes = list(task.notes or [])
        completion_note = "Existing outputs already satisfy this task; it will not be rerun unless explicitly requested."
        if completion_note not in notes:
            notes.append(completion_note)
        updated.append(
            replace(
                task,
                ready=False,
                recommended=False,
                missing_inputs=[],
                notes=notes,
            )
        )
    return updated, suppressed


def _incomplete_preprocessing_states(profile: ProjectProfile, signal: str | None = None) -> list[dict[str, Any]]:
    candidates: list[tuple[float, dict[str, Any]]] = []
    signal_key = str(signal or "").strip().lower()
    for state_path in profile.preprocessing_run_state_files:
        path = Path(state_path)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        status = str(payload.get("status") or "").strip().lower()
        if status == "completed":
            continue
        if signal_key and str(payload.get("signal") or "").strip().lower() != signal_key:
            continue
        output_dir = str(payload.get("output_dir") or "").strip()
        if not output_dir:
            continue
        try:
            mtime = path.stat().st_mtime
        except Exception:
            mtime = 0.0
        payload = dict(payload)
        payload["run_state_path"] = str(path.resolve())
        candidates.append((mtime, payload))
    candidates.sort(key=lambda item: item[0], reverse=True)
    return [payload for _, payload in candidates]


def _latest_incomplete_preprocessing_state(profile: ProjectProfile, signal: str) -> dict[str, Any] | None:
    states = _incomplete_preprocessing_states(profile, signal)
    return states[0] if states else None


def _discard_incomplete_preprocessing_outputs(
    profile: ProjectProfile,
    states: Sequence[dict[str, Any]],
) -> list[dict[str, str]]:
    dataset_root = Path(profile.dataset_root).expanduser().resolve()
    discarded: list[dict[str, str]] = []
    for state in states:
        output_dir = str(state.get("output_dir") or "").strip()
        if not output_dir:
            continue
        path = Path(output_dir).expanduser()
        try:
            path = path.resolve()
        except Exception:
            pass
        run_state = path / "preprocessing_run_state.json"
        if not _path_is_under(path, dataset_root):
            discarded.append({"path": str(path), "action": "skipped_outside_dataset"})
            continue
        if not run_state.exists():
            discarded.append({"path": str(path), "action": "skipped_missing_run_state"})
            continue
        try:
            payload = json.loads(run_state.read_text(encoding="utf-8"))
        except Exception:
            payload = {}
        if str(payload.get("status") or "").strip().lower() == "completed":
            discarded.append({"path": str(path), "action": "skipped_completed"})
            continue
        if path.exists():
            shutil.rmtree(path)
            discarded.append({"path": str(path), "action": "deleted_incomplete_checkpoint"})
        else:
            discarded.append({"path": str(path), "action": "missing"})
    return discarded


def _llm_preprocessing_decision(
    *,
    task: AssistantTask,
    profile: ProjectProfile,
    llm_client: LLMClient | None,
    available_profiles: list[dict[str, Any]],
    current_summary: dict[str, Any] | None,
    goal: str = "",
) -> dict[str, Any] | None:
    if llm_client is None or not llm_client.enabled:
        return None
    payload = {
        "task_key": task.key,
        "task_title": task.title,
        "task_rationale": task.rationale,
        "dataset_name": profile.dataset_name,
        "blood_candidate_count": len(profile.blood_candidates),
        "existing_preprocessing_summary_present": current_summary is not None,
        "existing_preprocessing_signal": None if current_summary is None else current_summary.get("signal"),
        "goal": _normalise_goal(goal),
        "available_profiles": available_profiles,
        "blood_candidate_preview": [
            {
                "input_path": item.input_path,
                "format_counts": item.format_counts,
                "signal_candidates": item.signal_candidates[:3],
                "notes": item.notes[:3],
            }
            for item in profile.blood_candidates[:2]
        ],
    }
    prompt = (
        "You are choosing whether the liquid-biopsy assistant should run blood preprocessing before a downstream task. "
        "You must stay conservative: if preprocessing likely helps and there is a compatible implemented profile available, choose run_preprocessing. "
        "Only choose skip when preprocessing is clearly unnecessary for this downstream task or no compatible profile is available. "
        "Return JSON only with keys: decision, preprocess_profile, reason, reason_category. "
        "Allowed decisions: run_preprocessing, reuse_existing, skip. "
        "Allowed reason_category: existing_outputs_ok, no_supported_method, preprocessing_unnecessary_for_task, safer_to_preprocess.\n"
        + json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    )
    parsed = safe_parse_json(llm_client.complete(summary_prompt(
        "Choose a conservative preprocessing decision from run_preprocessing, reuse_existing, skip. Return JSON decision, preprocess_profile, reason, reason_category. Never infer completion from unavailable evidence.",
        context=payload, message=goal)))
    if not isinstance(parsed, dict):
        return None
    decision = str(parsed.get("decision") or "").strip().lower()
    if decision not in {"run_preprocessing", "reuse_existing", "skip"}:
        return None
    return parsed


def _profile_with_signal_hint(profile: DetectedInputProfile, signal: str | None) -> DetectedInputProfile:
    signal_key = str(signal or "").strip().lower()
    if not signal_key:
        return profile
    candidates = [item for item in profile.signal_candidates if str(item.get("signal") or "").strip().lower() != signal_key]
    hinted = {
        "signal": signal_key,
        "score": 999.0,
        "reasons": ["Signal family preserved from preprocessing summary metadata."],
    }
    return replace(profile, signal_candidates=[hinted, *candidates])


def _recommended_blood_task(profile: ProjectProfile) -> tuple[EncodingPlan | None, str | None]:
    def _safe_plan(candidate: DetectedInputProfile, source: str) -> EncodingPlan | None:
        try:
            return recommend_encoding_plan(candidate)
        except Exception as exc:
            profile.notes.append(f"Skipped blood encoding candidate from {source}: {exc}")
            return None

    input_scope = Path(profile.input_path).resolve()
    if not profile.blood_candidates:
        output_like_paths: list[Path] = []
        for path_value in (
            [*profile.cfdna_feature_dirs, *profile.blood_feature_dirs, *profile.frag_dirs, *profile.cnv_dirs, *profile.preprocessed_bin_dirs]
            + [
                Path(p).parent
                for p in [
                    *profile.meth_summary_files,
                    *profile.region_signal_tables,
                    *profile.cnv_matrix_tables,
                    *profile.methylation_matrix_tables,
                    *profile.signal_matrix_tables,
                ]
            ]
        ):
            try:
                path = path_value if isinstance(path_value, Path) else Path(path_value)
                output_like_paths.append(path.resolve())
            except Exception:
                continue
        for candidate in output_like_paths:
            try:
                input_scope.relative_to(candidate)
                return None, None
            except Exception:
                pass
    primary_signal = None
    if profile.blood_candidates:
        primary_candidates = profile.blood_candidates[0].signal_candidates or []
        primary_signal = str(primary_candidates[0]["signal"]) if primary_candidates else None
    preprocessing_summary = _find_relevant_preprocessing_summary(profile, preferred_signal=primary_signal)
    if preprocessing_summary is not None:
        preprocessed_input, _ = _preprocessed_input_from_summary(preprocessing_summary)
        if preprocessed_input:
            try:
                preprocessed_profile = detect_blood_input_profile(preprocessed_input)
            except Exception:
                preprocessed_profile = None
            if preprocessed_profile is not None:
                preprocessed_profile = _profile_with_signal_hint(
                    preprocessed_profile,
                    str(preprocessing_summary.get("signal") or ""),
                )
                preprocessed_plan = _safe_plan(preprocessed_profile, "preprocessing summary")
                if preprocessed_plan is not None:
                    return preprocessed_plan, preprocessed_profile.input_path
    if not profile.blood_candidates:
        return None, None
    primary = profile.blood_candidates[0]
    primary_plan = _safe_plan(primary, primary.input_path)
    if primary_plan is None:
        return None, None
    return primary_plan, primary.input_path


def _online_model_downloads_allowed() -> bool:
    return str(os.environ.get("LIQUID_AGENT_ALLOW_ONLINE_MODEL_DOWNLOADS") or "").strip().lower() in {"1", "true", "yes", "on"}


def _blood_encoding_readiness(plan: EncodingPlan) -> tuple[bool, list[str], list[str]]:
    if foundation_encoder_local_model_available(plan.encoder) or _online_model_downloads_allowed():
        return True, [], []
    model_root = get_models_root(must_exist=False)
    note = (
        f"Foundation encoder `{plan.encoder}` is not cached under `{model_root}`. "
        "Autopilot will skip this optional heavy encoding step by default so local demos remain deterministic. "
        "Install/cache the model locally or set LIQUID_AGENT_ALLOW_ONLINE_MODEL_DOWNLOADS=1 to allow online model loading."
    )
    return False, [f"local foundation encoder model for {plan.encoder}"], [note]


def _task_preferred_signal(task: AssistantTask, profile: ProjectProfile | None) -> str | None:
    if task.key == "blood_encoding":
        signal = task.parameters.get("encoding_plan", {}).get("signal")
        return str(signal).strip().lower() if signal else None
    if task.key in {"cfdna_visualization", "cfdna_analysis", "cfdna_raw_signal_visualization", "cfdna_raw_signal_analysis"}:
        if task.parameters.get("variant_input"):
            return "variant"
        if task.parameters.get("region_signal_table"):
            return "cfchip_seq"
        if task.parameters.get("cnv_dir") or task.parameters.get("coverage_input"):
            return "lpwgs"
    if profile and profile.blood_candidates:
        signal_candidates = profile.blood_candidates[0].signal_candidates or []
        if signal_candidates:
            return str(signal_candidates[0]["signal"]).strip().lower()
    return None


def _recommended_preprocessing_task(
    profile: ProjectProfile,
    *,
    goal: str = "",
    llm_client: LLMClient | None = None,
    preferred_profile: str | None = None,
) -> AssistantTask | None:
    if not profile.blood_candidates:
        return None
    primary = profile.blood_candidates[0]
    signal_candidates = primary.signal_candidates or []
    primary_signal = str(signal_candidates[0]["signal"]) if signal_candidates else "cfchip_seq"
    if (
        _find_relevant_preprocessing_summary(profile, preferred_signal=primary_signal) is not None
        and not _goal_requests_preprocessing_rerun(goal)
    ):
        return None
    input_format = _primary_input_format(primary) or "bed.gz"
    if _is_raw_sequence_format(input_format):
        return AssistantTask(
            key="prepare_raw_sequence_alignment",
            title="Prepare Raw Sequencing Reads",
            rationale=(
                "Raw FASTQ/FQ sequencing reads were detected. Liquid Agent can inventory them, but the current internal cfDNA "
                "preprocessing expects aligned BAM/CRAM or fragment interval files before fragmentomics/CNV analysis can proceed."
            ),
            command_preview=(
                "align FASTQ reads to BAM/CRAM or materialize fragment BED files with the lab's validated aligner, then rescan this dataset"
            ),
            programmatic_api="liquidbiopsy_agent.agent.assistant.scan_project_profile",
            ready=False,
            missing_inputs=["aligned BAM/CRAM or fragment BED/BED.GZ derived from the FASTQ reads"],
            parameters={
                "signal": primary_signal,
                "input_dir": primary.input_path,
                "input_format": input_format,
                "supported_next_formats": ["bam", "cram", "bed", "bed.gz"],
            },
            notes=[
                "This is a deliberate safety stop, not a failed scan.",
                "Once aligned BAM/CRAM or fragment intervals are present, the planner can continue into preprocessing, CNV/fragmentomics summaries, plots, and reporting.",
            ],
        )
    spec = list_supported_blood_preprocessing_specs().get(primary_signal)
    if spec is None or input_format not in spec.supported_input_formats:
        # Coverage tracks are already aggregated signals. A weak assay hint
        # must not send them through interval/read preprocessing; downstream
        # tools can consume them directly when their own prerequisites hold.
        return None
    if primary_signal in {"cfchip_seq", "cfmedip_seq", "medip_seq"}:
        script_name = "scripts/preprocess_epigenomic_signal.py"
    elif primary_signal in {"lpwgs", "ulpwgs"}:
        script_name = "scripts/preprocess_lpwgs_signal.py"
    else:
        script_name = "scripts/preprocess_variant_signal.py"
    restart_requested = _goal_requests_preprocessing_rerun(goal)
    incomplete_states = _incomplete_preprocessing_states(profile, primary_signal)
    resume_state = None if restart_requested else (incomplete_states[0] if incomplete_states else None)
    if resume_state is not None:
        output_dir = Path(str(resume_state.get("output_dir") or "")).expanduser()
    else:
        output_dir = get_preprocessing_root(profile.dataset_root) / primary_signal / f"assistant_{_timestamp_token()}"
    command = [
        f"python {script_name}",
        f"--signal {primary_signal}",
        f"--input_format {input_format}",
        f"--input_dir {_friendly_rel(Path(primary.input_path))}",
        f"--output_dir {_friendly_rel(output_dir)}",
    ]
    parameters: dict[str, Any] = {
        "signal": primary_signal,
        "input_dir": primary.input_path,
        "input_format": input_format,
        "output_dir": str(output_dir),
    }
    if restart_requested and incomplete_states:
        parameters["_discard_incomplete_preprocessing_states"] = incomplete_states
    available_profiles = _available_preprocessing_profiles(profile, primary_signal)
    selected_profile = preferred_profile or _heuristic_preprocess_profile_from_goal(
        signal=primary_signal,
        goal=goal,
        available_profiles=available_profiles,
    )
    spec_map = list_supported_blood_preprocessing_specs()
    default_preprocess_profile = spec_map.get(primary_signal).default_profile if primary_signal in spec_map else None
    if selected_profile is None:
        selected_profile = next(
            (
                str(item["key"])
                for item in available_profiles
                if item.get("available_now") and str(item["key"]) == str(default_preprocess_profile)
            ),
            None,
        )
    if selected_profile is None:
        selected_profile = next((str(item["key"]) for item in available_profiles if item.get("available_now")), None)
    auto_inputs: list[str] = []
    if primary_signal in {"cfchip_seq", "cfmedip_seq", "medip_seq"}:
        if profile.region_panel_beds:
            parameters["region_set_bed"] = profile.region_panel_beds[0]
            command.append(f"--region_set_bed {_friendly_rel(Path(profile.region_panel_beds[0]))}")
            auto_inputs.append("region panel")
        if profile.blacklist_region_beds:
            parameters["blacklist_regions_bed"] = profile.blacklist_region_beds[0]
            command.append(f"--blacklist_regions_bed {_friendly_rel(Path(profile.blacklist_region_beds[0]))}")
            auto_inputs.append("blacklist regions")
        if primary_signal == "cfchip_seq" and profile.background_region_beds:
            parameters["background_regions_bed"] = profile.background_region_beds[0]
            command.append(f"--background_regions_bed {_friendly_rel(Path(profile.background_region_beds[0]))}")
            auto_inputs.append("background regions")
        if primary_signal in {"cfmedip_seq", "medip_seq"} and profile.scale_tables:
            parameters["scale_table"] = profile.scale_tables[0]
            command.append(f"--scale_table {_friendly_rel(Path(profile.scale_tables[0]))}")
            auto_inputs.append("scale table")
    elif primary_signal in {"lpwgs", "ulpwgs"}:
        if profile.blacklist_region_beds:
            parameters["blacklist_regions_bed"] = profile.blacklist_region_beds[0]
            command.append(f"--blacklist_regions_bed {_friendly_rel(Path(profile.blacklist_region_beds[0]))}")
            auto_inputs.append("blacklist regions")
        if profile.bin_annotation_tables:
            parameters["bin_annotation_table"] = profile.bin_annotation_tables[0]
            command.append(f"--bin_annotation_table {_friendly_rel(Path(profile.bin_annotation_tables[0]))}")
            auto_inputs.append("bin annotation table")
        if profile.arm_annotation_tables:
            parameters["arm_annotation_table"] = profile.arm_annotation_tables[0]
            command.append(f"--arm_annotation_table {_friendly_rel(Path(profile.arm_annotation_tables[0]))}")
            auto_inputs.append("arm annotation table")
    else:
        if profile.matched_normal_variant_inputs:
            parameters["matched_normal_dir"] = profile.matched_normal_variant_inputs[0]
            command.append(f"--matched_normal_dir {_friendly_rel(Path(profile.matched_normal_variant_inputs[0]))}")
            auto_inputs.append("matched-normal variants")
    if selected_profile:
        parameters["preprocess_profile"] = selected_profile
        command.append(f"--preprocess_profile {selected_profile}")
    llm_decision = _llm_preprocessing_decision(
        task=AssistantTask(
            key="blood_preprocessing",
            title="Preprocess Blood Signals",
            rationale="Raw blood-biopsy inputs were detected, and a preprocessing route can be recommended before encoding or downstream analysis.",
            command_preview="",
            programmatic_api="liquidbiopsy_agent.preprocessing.preprocess_blood_signal_dataset",
            ready=True,
        ),
        profile=profile,
        llm_client=llm_client,
        available_profiles=available_profiles,
        current_summary=None,
        goal=goal,
    )
    if llm_decision and str(llm_decision.get("decision") or "").strip().lower() == "run_preprocessing":
        llm_profile = str(llm_decision.get("preprocess_profile") or "").strip()
        if llm_profile and any(item.get("available_now") and str(item["key"]) == llm_profile for item in available_profiles):
            parameters["preprocess_profile"] = llm_profile
            selected_profile = llm_profile
            command = [part for part in command if not part.startswith("--preprocess_profile ")]
            command.append(f"--preprocess_profile {llm_profile}")
    notes = [
        "This task runs the preprocessing layer before encoding.",
        "Current executable subset covers interval cleanup, BAM/CRAM fragment materialization, assay-specific region/bin summaries, and lightweight variant QC.",
    ]
    if primary_signal in {"lpwgs", "ulpwgs"}:
        notes.append("LPWGS preprocessing exports cleaned bin counts plus corrected/segmented summaries when annotation tables are available.")
    if auto_inputs:
        notes.append(f"Auto-detected support inputs: {', '.join(auto_inputs)}.")
    if resume_state is not None:
        completed = len(resume_state.get("samples_completed") or [])
        notes.append(
            f"Resuming incomplete preprocessing output directory `{output_dir}`; "
            f"{completed} sample-level output(s) were already recorded."
        )
    elif restart_requested and incomplete_states:
        notes.append(
            f"Restart requested: {len(incomplete_states)} incomplete preprocessing checkpoint(s) will be removed before rerunning."
        )
    if available_profiles:
        notes.append(
            "Available preprocessing profiles: "
            + ", ".join(
                f"{item['key']}{'' if item.get('available_now') else ' (needs ' + ', '.join(item.get('missing_parameters') or []) + ')'}"
                for item in available_profiles
            )
        )
    if selected_profile:
        notes.append(f"Selected preprocessing profile: {selected_profile}.")
    if llm_decision and llm_decision.get("reason"):
        notes.append(f"LLM preprocessing rationale: {llm_decision['reason']}")
    return AssistantTask(
        key="blood_preprocessing",
        title="Preprocess Blood Signals",
        rationale="Raw blood-biopsy inputs were detected, and a preprocessing route can be recommended before encoding or downstream analysis.",
        command_preview=" ".join(command),
        programmatic_api="liquidbiopsy_agent.preprocessing.preprocess_blood_signal_dataset",
        ready=True,
        parameters=parameters,
        notes=notes,
    )


def _load_json_maybe(path: Path) -> Any | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _scalar_preview(payload: Any, *, max_items: int = 8) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    out: dict[str, Any] = {}
    for key, value in payload.items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            out[str(key)] = value
        if len(out) >= max_items:
            break
    return out


def _artifact_preview(path_value: str | Path) -> dict[str, Any]:
    path = Path(path_value)
    payload = _load_json_maybe(path)
    preview = {
        "path": _friendly_rel(path),
        "absolute_path": str(path.resolve()),
        "file_name": path.name,
    }
    if isinstance(payload, dict):
        preview["keys"] = sorted(payload.keys())[:12]
        preview["scalars"] = _scalar_preview(payload)
    return preview


def _read_text_excerpt(path_value: str | Path, *, max_chars: int = 6000) -> str:
    try:
        text = Path(path_value).read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""
    return text[:max_chars]


def _iter_json_nodes(payload: Any, *, max_nodes: int = 2000) -> list[Any]:
    nodes: list[Any] = []
    stack = [payload]
    while stack and len(nodes) < max_nodes:
        node = stack.pop()
        nodes.append(node)
        if isinstance(node, dict):
            stack.extend(reversed(list(node.values())))
        elif isinstance(node, list):
            stack.extend(reversed(node))
    return nodes


def _latest_json_payloads(paths: Sequence[str], *, max_files: int = 8) -> list[tuple[str, Any]]:
    payloads: list[tuple[str, Any]] = []
    for path_value in _sort_existing_paths_by_mtime(paths)[:max_files]:
        payload = _load_json_maybe(Path(path_value))
        if payload is not None:
            payloads.append((path_value, payload))
    return payloads


def _latest_result_evaluation_payload(profile: ProjectProfile) -> dict[str, Any] | None:
    try:
        from .ledger import PlanLedger

        evaluation = PlanLedger(profile.dataset_root).latest_evaluation()
    except Exception:
        return None
    if not isinstance(evaluation, dict):
        return evaluation
    current_data_state = build_liquid_biopsy_data_state(profile)
    synced = dict(evaluation)
    synced["data_state"] = current_data_state
    synced["minimum_output_contract"] = current_data_state.get("minimum_output_contract", [])
    synced["minimum_output_gaps"] = current_data_state.get("minimum_output_gaps", [])
    findings = [
        str(item)
        for item in synced.get("main_findings", [])
        if str(item).strip() and not str(item).startswith("Data state includes signal families:")
    ]
    signal_families = [str(item) for item in current_data_state.get("signal_families", []) if str(item).strip()]
    if signal_families:
        insert_at = 1 if findings else 0
        findings.insert(insert_at, "Data state includes signal families: " + ", ".join(signal_families[:8]) + ".")
    synced["main_findings"] = findings
    return synced


def _latest_concept_memory_payload(profile: ProjectProfile) -> dict[str, Any] | None:
    try:
        from .ledger import PlanLedger

        return PlanLedger(profile.dataset_root).concept_memory()
    except Exception:
        return None


def _merge_concept_rows(primary: list[dict[str, Any]], extra: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in [*primary, *extra]:
        if not isinstance(item, dict):
            continue
        key = _analysis_concept_key(item)
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(item)
    return out


def _collect_module_names_from_payload(payload: Any) -> list[str]:
    names: list[str] = []
    for node in _iter_json_nodes(payload):
        if not isinstance(node, dict):
            continue
        modules = node.get("modules")
        if isinstance(modules, dict):
            names.extend(str(key) for key in modules.keys() if str(key).strip())
        for key in ("analysis_modules", "visualisation_modules", "visualization_modules", "raw_signal_modules"):
            value = node.get(key)
            if isinstance(value, list):
                names.extend(str(item) for item in value if str(item).strip())
    return list(dict.fromkeys(names))


def _collect_outlier_samples_from_payload(payload: Any) -> list[str]:
    outliers: list[str] = []
    for node in _iter_json_nodes(payload):
        if not isinstance(node, dict):
            continue
        value = node.get("outlier_samples")
        if isinstance(value, list):
            outliers.extend(str(item) for item in value if str(item).strip())
    return list(dict.fromkeys(outliers))


def _json_contains_truthy_key(payload: Any, key_name: str) -> bool:
    for node in _iter_json_nodes(payload):
        if isinstance(node, dict) and bool(node.get(key_name)):
            return True
    return False


def _contains_any(text: str, tokens: Sequence[str]) -> bool:
    lowered = text.lower()
    return any(token in lowered for token in tokens)


def _profile_has_direct_liquid_analysis_inputs(profile: ProjectProfile) -> bool:
    return bool(
        profile.assay_manifests
        or profile.scientific_method_manifests
        or profile.blood_candidates
        or profile.cfdna_feature_dirs
        or profile.blood_feature_dirs
        or profile.frag_dirs
        or profile.meth_summary_files
        or profile.cnv_dirs
        or profile.coverage_inputs
        or profile.preprocessed_bin_dirs
        or profile.variant_inputs
        or profile.region_signal_tables
        or profile.cnv_matrix_tables
        or profile.methylation_matrix_tables
        or profile.signal_matrix_tables
        or profile.sample_time_tables
        or profile.arm_annotation_tables
        or profile.end_motif_tables
        or profile.loci_tables
        or profile.browser_track_inputs
    )


def _result_planning_notes(insights: ResultPlanningInsights) -> list[str]:
    if not insights.available:
        return []
    notes: list[str] = []
    if insights.latest_artifacts:
        notes.append(
            "Result-driven planner read latest outputs: "
            + ", ".join(Path(path).name for path in insights.latest_artifacts[:4])
            + "."
        )
    if insights.next_focus:
        notes.append(f"Result-driven next step: {insights.next_focus}")
    if insights.module_names:
        notes.append(f"Result modules detected: {', '.join(insights.module_names[:8])}.")
    if insights.outlier_samples:
        notes.append(f"Potential outlier samples detected: {', '.join(insights.outlier_samples[:8])}.")
    if insights.verification_issues:
        issue_notes = []
        for issue in insights.verification_issues[:4]:
            task_key = str(issue.get("task_key") or "unknown task")
            missing = [str(item) for item in issue.get("missing_output_kinds") or [] if str(item).strip()]
            if missing:
                issue_notes.append(f"{task_key} missing {', '.join(missing[:4])}")
            elif not bool(issue.get("useful_artifact_detected", True)):
                issue_notes.append(f"{task_key} produced no useful artifact")
            else:
                issue_notes.append(f"{task_key} verification warning")
        notes.append("ToolCard verification issues considered: " + " | ".join(issue_notes))
    if insights.repeated_verification_task_keys:
        notes.append(
            "Repeated ToolCard verification guard active for: "
            + ", ".join(f"`{key}`" for key in insights.repeated_verification_task_keys[:4])
            + ". Automatic rerun is paused until inputs, resources, or an explicit rerun request changes the evidence."
        )
    if insights.minimum_output_gaps:
        gap_notes = []
        for gap in insights.minimum_output_gaps[:4]:
            situation = str(gap.get("data_situation") or "current data").strip()
            missing = [str(item) for item in gap.get("missing_outputs") or [] if str(item).strip()]
            tasks = [str(item) for item in gap.get("recommended_task_keys") or [] if str(item).strip()]
            if situation and missing:
                suffix = f" -> {', '.join(tasks[:3])}" if tasks else ""
                gap_notes.append(f"{situation}: missing {', '.join(missing[:4])}{suffix}")
        if gap_notes:
            notes.append("Minimum output gaps from latest result evaluation: " + " | ".join(gap_notes))
    if insights.result_signals:
        signal_notes = []
        for signal in insights.result_signals[:4]:
            kind = str(signal.get("kind") or "signal").replace("_", " ")
            modality = str(signal.get("modality") or "liquid biopsy").replace("_", " ")
            evidence = str(signal.get("evidence") or "").strip()
            if evidence:
                signal_notes.append(f"{modality} {kind}: {evidence}")
            else:
                signal_notes.append(f"{modality} {kind}")
        notes.append("Result-content signals considered: " + " | ".join(signal_notes))
    if insights.analysis_concepts:
        concept_notes = []
        for concept in insights.analysis_concepts[:4]:
            question = str(concept.get("question") or concept.get("concept_id") or "").strip()
            modality = str(concept.get("modality") or "liquid biopsy").replace("_", " ")
            if question:
                concept_notes.append(f"{modality}: {question}")
        if concept_notes:
            notes.append("Result-driven analysis concepts considered: " + " | ".join(concept_notes))
    if insights.actioned_analysis_concepts:
        actioned_notes = []
        for concept in insights.actioned_analysis_concepts[:4]:
            question = str(concept.get("question") or concept.get("concept_id") or "").strip()
            task_keys = [
                str(item)
                for item in concept.get("actioned_by_task_keys") or []
                if str(item).strip()
            ]
            if question:
                suffix = f" via {', '.join(task_keys[:3])}" if task_keys else ""
                actioned_notes.append(f"{question}{suffix}")
        if actioned_notes:
            notes.append("Already-actioned analysis concepts will not be treated as new follow-up work: " + " | ".join(actioned_notes))
    if insights.blocked_analysis_concepts:
        blocked_notes = []
        for concept in insights.blocked_analysis_concepts[:4]:
            question = str(concept.get("question") or concept.get("concept_id") or "").strip()
            task_keys = [
                str(item)
                for item in concept.get("blocked_task_keys") or []
                if str(item).strip()
            ]
            if question:
                suffix = f" after {', '.join(task_keys[:3])}" if task_keys else ""
                blocked_notes.append(f"{question}{suffix}")
        if blocked_notes:
            notes.append(
                "Blocked analysis concepts will not be blindly requeued without changed evidence: "
                + " | ".join(blocked_notes)
            )
    if insights.method_advice:
        advice = insights.method_advice[0]
        top_methods = [
            str(item.get("title") or item.get("key"))
            for item in advice.get("top_methods") or []
            if isinstance(item, dict)
        ]
        resource_limited = [
            str(item.get("title") or item.get("key"))
            for item in advice.get("resource_limited_methods") or []
            if isinstance(item, dict)
        ]
        if top_methods:
            notes.append("Method-advice evidence considered: top methods include " + ", ".join(top_methods[:5]) + ".")
        if resource_limited:
            notes.append(
                "Method-advice resource limits noted: "
                + ", ".join(resource_limited[:5])
                + " need external tools, references, model files, or assay-specific resources before direct use."
            )
        internal_followups = _method_advice_internal_followup_task_keys(insights)
        if internal_followups:
            notes.append(
                "Method-advice internal follow-up candidates: "
                + ", ".join(_workflow_step_title(task_key) for task_key in internal_followups[:5])
                + "."
            )
    notes.extend(insights.gaps[:3])
    return notes


def _method_query_from_result_signals(goal: str, insights: ResultPlanningInsights) -> str:
    if not insights.result_signals and not insights.analysis_concepts:
        return goal
    modality_terms = {
        "methylation": "cfDNA methylation tissue-of-origin deconvolution enrichment bisulfite grouped effects",
        "copy_number": "cfDNA CNV copy-number low-pass WGS arm burden aneuploidy grouped effects",
        "copy-number": "cfDNA CNV copy-number low-pass WGS arm burden aneuploidy grouped effects",
        "fragmentomics": "cfDNA fragmentomics fragment length end motif nucleosome WPS grouped effects",
        "variant": "ctDNA variant VAF low-frequency SNV indel gene sample summary",
        "region_signal": "cfDNA region signal coverage metaprofile grouped regions",
        "region-signal": "cfDNA region signal coverage metaprofile grouped regions",
        "signal_matrix": "liquid-biopsy signal matrix grouped comparison projection heatmap",
        "signal-matrix": "liquid-biopsy signal matrix grouped comparison projection heatmap",
        "matrix": "liquid-biopsy signal matrix grouped comparison projection heatmap",
    }
    parts: list[str] = []
    for signal in insights.result_signals[:6]:
        modality = str(signal.get("modality") or "").strip().lower()
        kind = str(signal.get("kind") or "").replace("_", " ").strip()
        if modality in modality_terms and modality_terms[modality] not in parts:
            parts.append(modality_terms[modality])
        elif modality and modality not in parts:
            parts.append(modality)
        if kind and kind not in parts:
            parts.append(kind)
    for concept in insights.analysis_concepts[:4]:
        modality = str(concept.get("modality") or "").strip().lower()
        question = str(concept.get("question") or "").strip()
        followup = str(concept.get("recommended_followup") or "").strip()
        if modality in modality_terms and modality_terms[modality] not in parts:
            parts.append(modality_terms[modality])
        elif modality and modality not in parts:
            parts.append(modality)
        if question and question not in parts:
            parts.append(question)
        if followup and followup not in parts:
            parts.append(followup)
    if goal.strip():
        parts.append(f"user goal: {goal.strip()}")
    if not parts:
        return goal
    return " ".join(parts)[:900]


def _collect_result_planning_insights(profile: ProjectProfile) -> ResultPlanningInsights:
    json_groups = {
        "cohort": profile.cohort_summary_files,
        "agent_review": profile.agent_review_files,
        "analysis": profile.cfdna_analysis_summary_files,
        "raw_analysis": profile.cfdna_raw_signal_analysis_summary_files,
        "preprocessing": profile.preprocessing_summary_files,
        "visualization": profile.visualization_summary_files,
        "raw_visualization": profile.cfdna_raw_signal_summary_files,
        "raw_followup": profile.cfdna_browser_track_comparison_summary_files,
        "method_advice": profile.method_advice_files,
    }
    payloads: list[tuple[str, Any]] = []
    for paths in json_groups.values():
        payloads.extend(_latest_json_payloads(paths, max_files=3))

    latest_result_evaluation = _latest_result_evaluation_payload(profile)
    concept_memory_payload = _latest_concept_memory_payload(profile) or {}
    concept_memory_rows = [
        item
        for item in concept_memory_payload.get("concepts", [])
        if isinstance(item, dict)
    ]
    evaluation_payload = latest_result_evaluation or {}
    result_signals = [
        item
        for item in evaluation_payload.get("result_signals", [])
        if isinstance(item, dict)
    ]
    all_analysis_concepts = [
        item
        for item in evaluation_payload.get("analysis_concepts", [])
        if isinstance(item, dict)
    ]
    actioned_analysis_concepts = [
        item
        for item in evaluation_payload.get("actioned_analysis_concepts", [])
        if isinstance(item, dict)
    ]
    memory_actioned_concepts = [
        item for item in concept_memory_rows if str(item.get("state") or "") == "actioned"
    ]
    actioned_analysis_concepts = _merge_concept_rows(actioned_analysis_concepts, memory_actioned_concepts)
    blocked_analysis_concepts = [
        item
        for item in evaluation_payload.get("blocked_analysis_concepts", [])
        if isinstance(item, dict)
    ]
    memory_blocked_concepts = [
        item for item in concept_memory_rows if str(item.get("state") or "") == "blocked"
    ]
    blocked_analysis_concepts = _merge_concept_rows(blocked_analysis_concepts, memory_blocked_concepts)
    if isinstance(evaluation_payload.get("pending_analysis_concepts"), list):
        analysis_concepts = [
            item
            for item in evaluation_payload.get("pending_analysis_concepts", [])
            if isinstance(item, dict)
        ]
        memory_pending_concepts = [
            item for item in concept_memory_rows if str(item.get("state") or "") == "pending"
        ]
        actioned_concept_keys = {
            key for item in actioned_analysis_concepts if (key := _analysis_concept_key(item))
        }
        blocked_concept_keys = {
            key for item in blocked_analysis_concepts if (key := _analysis_concept_key(item))
        }
        unavailable_concept_keys = actioned_concept_keys | blocked_concept_keys
        analysis_concepts = _merge_concept_rows(
            analysis_concepts,
            [item for item in memory_pending_concepts if _analysis_concept_key(item) not in unavailable_concept_keys],
        )
    else:
        actioned_concept_keys = {
            key for item in actioned_analysis_concepts if (key := _analysis_concept_key(item))
        }
        blocked_concept_keys = {
            key for item in blocked_analysis_concepts if (key := _analysis_concept_key(item))
        }
        unavailable_concept_keys = actioned_concept_keys | blocked_concept_keys
        analysis_concepts = [
            item
            for item in all_analysis_concepts
            if _analysis_concept_key(item) not in unavailable_concept_keys
        ]
    method_advice = [
        item
        for item in evaluation_payload.get("method_advice", [])
        if isinstance(item, dict)
    ]
    verification_issues = [
        item
        for item in evaluation_payload.get("verification_issues", [])
        if isinstance(item, dict)
    ]
    minimum_output_gaps = [
        item
        for item in evaluation_payload.get("minimum_output_gaps", [])
        if isinstance(item, dict)
    ]
    verification_repeat_counts = _recent_verification_issue_repeat_counts(profile) if verification_issues else {}
    repeated_verification_task_keys = _latest_repeated_verification_task_keys(profile) if verification_issues else set()
    # Reviews are summary products, not primary evidence. Feeding review reports
    # back into result planning causes self-referential findings such as
    # old "blocked" text persisting after the underlying issue is gone.
    primary_assistant_reports = [
        path
        for path in profile.assistant_report_files
        if not Path(path).name.startswith("review_report_")
    ]
    report_paths = _sort_existing_paths_by_mtime(primary_assistant_reports)[:4]
    report_texts = [_read_text_excerpt(path) for path in report_paths]
    latest_artifacts = [path for path, _ in payloads[:6]] + report_paths
    if latest_result_evaluation and latest_result_evaluation.get("ledger_path"):
        latest_artifacts.append(str(latest_result_evaluation["ledger_path"]))
    available = bool(payloads or report_paths or profile.report_files or latest_result_evaluation)
    if not available:
        return ResultPlanningInsights(available=False)

    module_names: list[str] = []
    outlier_samples: list[str] = []
    labels_provided = False
    json_text_parts: list[str] = []
    for _, payload in payloads:
        module_names.extend(_collect_module_names_from_payload(payload))
        outlier_samples.extend(_collect_outlier_samples_from_payload(payload))
        labels_provided = labels_provided or _json_contains_truthy_key(payload, "labels_provided")
        try:
            json_text_parts.append(json.dumps(payload, ensure_ascii=False, default=str)[:12000])
        except Exception:
            pass
    module_names = list(dict.fromkeys(module_names))
    outlier_samples = list(dict.fromkeys(outlier_samples))

    combined_text = "\n".join([*json_text_parts, *report_texts]).lower()
    module_text = " ".join(module_names).lower()

    has_standard_inputs = bool(
        profile.cfdna_feature_dirs
        or profile.blood_feature_dirs
        or profile.frag_dirs
        or profile.meth_summary_files
        or profile.cnv_dirs
        or profile.preprocessed_bin_dirs
        or profile.region_signal_tables
        or profile.cnv_matrix_tables
        or profile.methylation_matrix_tables
        or profile.signal_matrix_tables
    )
    has_raw_inputs = bool(
        profile.frag_dirs
        or profile.cnv_dirs
        or profile.coverage_inputs
        or profile.preprocessed_bin_dirs
        or profile.variant_inputs
        or profile.region_signal_tables
        or profile.end_motif_tables
        or profile.browser_track_inputs
    )
    has_any_inputs = _profile_has_direct_liquid_analysis_inputs(profile)
    has_standard_analysis = bool(profile.cfdna_analysis_summary_files)
    has_standard_visualization = bool(profile.visualization_summary_files)
    has_raw_analysis = bool(profile.cfdna_raw_signal_analysis_summary_files)
    has_raw_visualization = bool(profile.cfdna_raw_signal_summary_files)
    has_method_advice = bool(profile.method_advice_files)
    has_assistant_review = _assistant_review_is_current(profile)
    has_raw_blood_inputs = bool(profile.blood_candidates)

    # Method-advice reports mention many possible assay families. Treat a modality
    # as present only when scan-level evidence exists; content-derived table
    # signals are still added separately below.
    variant_signal = bool(profile.variant_inputs)
    cnv_signal = bool(profile.cnv_dirs or profile.cnv_matrix_tables or profile.arm_annotation_tables)
    fragment_signal = bool(profile.frag_dirs)
    methylation_signal = bool(profile.meth_summary_files or profile.methylation_matrix_tables)
    blocked_or_incomplete = _contains_any(
        combined_text,
        (
            "no executable task completed",
            "task blocker",
            "blocked",
            "failed",
            "no run has finished",
        ),
    )

    reasons: list[str] = []
    gaps: list[str] = []
    if module_names:
        reasons.append(f"Existing summaries report modules: {', '.join(module_names[:8])}.")
    if outlier_samples:
        reasons.append(f"Existing summaries flag possible outlier samples: {', '.join(outlier_samples[:8])}.")
    if labels_provided:
        reasons.append("Existing summaries used labels or metadata, so grouped follow-up is possible.")
    if variant_signal:
        reasons.append("Variant/VAF evidence is present in the scanned inputs or generated outputs.")
    if cnv_signal:
        reasons.append("CNV or arm-level burden evidence is present in the scanned inputs or generated outputs.")
    if fragment_signal:
        reasons.append("Fragmentomics evidence is present in the scanned inputs or generated outputs.")
    if methylation_signal:
        reasons.append("Methylation evidence is present in the scanned inputs or generated outputs.")
    if blocked_or_incomplete:
        reasons.append("Latest reports mention a blocker, missing input, failure, or incomplete execution.")
    for signal in result_signals[:6]:
        evidence = str(signal.get("evidence") or "").strip()
        kind = str(signal.get("kind") or "signal").replace("_", " ")
        modality = str(signal.get("modality") or "liquid biopsy").replace("_", " ")
        reasons.append(
            f"Latest result evaluation contains a content-derived {modality} {kind}"
            + (f": {evidence}" if evidence else ".")
        )
    for concept in analysis_concepts[:6]:
        question = str(concept.get("question") or concept.get("concept_id") or "").strip()
        modality = str(concept.get("modality") or "liquid biopsy").replace("_", " ")
        if question:
            reasons.append(f"Latest result evaluation queued a {modality} analysis concept: {question}")
    for concept in actioned_analysis_concepts[:4]:
        question = str(concept.get("question") or concept.get("concept_id") or "").strip()
        modality = str(concept.get("modality") or "liquid biopsy").replace("_", " ")
        task_keys = [
            str(item)
            for item in concept.get("actioned_by_task_keys") or []
            if str(item).strip()
        ]
        if question:
            suffix = f" via {', '.join(task_keys[:3])}" if task_keys else ""
            reasons.append(f"Latest result evaluation already actioned a {modality} analysis concept: {question}{suffix}.")
    for concept in blocked_analysis_concepts[:4]:
        question = str(concept.get("question") or concept.get("concept_id") or "").strip()
        modality = str(concept.get("modality") or "liquid biopsy").replace("_", " ")
        task_keys = [
            str(item)
            for item in concept.get("blocked_task_keys") or []
            if str(item).strip()
        ]
        if question:
            suffix = f" after {', '.join(task_keys[:3])}" if task_keys else ""
            reasons.append(f"Latest result evaluation blocked a {modality} analysis concept: {question}{suffix}.")
    for advice in method_advice[:3]:
        top_methods = [
            str(item.get("title") or item.get("key"))
            for item in advice.get("top_methods") or []
            if isinstance(item, dict)
        ]
        resource_limited = [
            str(item.get("title") or item.get("key"))
            for item in advice.get("resource_limited_methods") or []
            if isinstance(item, dict)
        ]
        if top_methods:
            reasons.append("Latest method-advice report recommends: " + ", ".join(top_methods[:5]) + ".")
        if resource_limited:
            reasons.append(
                "Latest method-advice report marks optional resource-limited methods: "
                + ", ".join(resource_limited[:5])
                + "."
            )
    for issue in verification_issues[:6]:
        task_key = str(issue.get("task_key") or "unknown task")
        missing = [str(item) for item in issue.get("missing_output_kinds") or [] if str(item).strip()]
        repeat_count = verification_repeat_counts.get(_verification_issue_signature(issue), 0)
        repeat_suffix = (
            f" This same verification issue appears in {repeat_count} recent evaluation(s)."
            if repeat_count >= _VERIFICATION_RERUN_GUARD_THRESHOLD
            else ""
        )
        if missing:
            reasons.append(
                f"Latest ToolCard verification marks `{task_key}` incomplete: missing {', '.join(missing[:4])}."
                + repeat_suffix
            )
        elif not bool(issue.get("useful_artifact_detected", True)):
            reasons.append(
                f"Latest ToolCard verification marks `{task_key}` incomplete because no useful artifact was detected."
                + repeat_suffix
            )
        else:
            reasons.append(f"Latest ToolCard verification warning is present for `{task_key}`.")
    for gap in minimum_output_gaps[:6]:
        situation = str(gap.get("data_situation") or "current data").strip()
        missing = [str(item) for item in gap.get("missing_outputs") or [] if str(item).strip()]
        tasks = [str(item) for item in gap.get("recommended_task_keys") or [] if str(item).strip()]
        if missing:
            suffix = f" Candidate task(s): {', '.join(tasks[:3])}." if tasks else ""
            reasons.append(f"Latest result evaluation reports a minimum-output gap for {situation}: missing {', '.join(missing[:4])}.{suffix}")
            gaps.append(f"Gap: minimum output for {situation} still needs {', '.join(missing[:4])}.")

    recommended_task_key: str | None = None
    recommendation_kind: str | None = None
    next_focus = ""
    incomplete_verification_task_key = None
    for issue in verification_issues:
        task_key = str(issue.get("task_key") or "").strip()
        if not task_key:
            continue
        missing = [item for item in issue.get("missing_output_kinds") or [] if str(item).strip()]
        useful = bool(issue.get("useful_artifact_detected", True))
        if missing or not useful:
            incomplete_verification_task_key = task_key
            break

    if has_raw_blood_inputs and not profile.preprocessing_summary_files:
        recommended_task_key = "blood_preprocessing"
        recommendation_kind = "gap"
        next_focus = "Preprocess the detected raw blood-biopsy files before writing another review."
        gaps.append("Gap: raw blood-biopsy inputs exist, but no preprocessing summary was found.")
    elif incomplete_verification_task_key and incomplete_verification_task_key in repeated_verification_task_keys:
        if not has_method_advice:
            recommended_task_key = "liquid_biopsy_method_advisor"
            recommendation_kind = "gap"
            next_focus = (
                f"Pause automatic rerun of `{incomplete_verification_task_key}` because the same ToolCard verification issue "
                "has repeated; generate method advice to find a safer implemented route or missing input."
            )
            gaps.append(
                f"Gap: `{incomplete_verification_task_key}` has repeated incomplete ToolCard verification; automatic rerun is paused."
            )
        else:
            recommended_task_key = None
            recommendation_kind = "blocked"
            next_focus = (
                f"`{incomplete_verification_task_key}` repeatedly failed the same output contract and method advice already exists. "
                "Review the blocker, add missing inputs/resources, or explicitly request a rerun after changing conditions."
            )
            gaps.append(
                f"Blocker: `{incomplete_verification_task_key}` repeatedly missed required output kinds; no automatic rerun without changed evidence."
            )
    elif incomplete_verification_task_key:
        recommended_task_key = incomplete_verification_task_key
        recommendation_kind = "gap"
        next_focus = (
            f"Complete or rerun `{incomplete_verification_task_key}` because the latest ToolCard verification says "
            "the previous run did not produce all required output kinds."
        )
        gaps.append(
            f"Gap: `{incomplete_verification_task_key}` has incomplete ToolCard verification in the latest result evaluation."
        )
    elif has_raw_blood_inputs and not (has_standard_analysis or has_raw_analysis):
        recommended_task_key = "cfdna_analysis"
        recommendation_kind = "gap"
        next_focus = "Run the analysis suite from the available raw blood-biopsy inputs instead of reviewing old outputs again."
        gaps.append("Gap: raw blood-biopsy inputs exist, but no cfDNA analysis summary was found.")
    elif has_standard_inputs and not has_standard_analysis:
        recommended_task_key = "cfdna_analysis"
        recommendation_kind = "gap"
        next_focus = "Run cfDNA downstream analysis because usable inputs exist but no standard analysis summary was found."
        gaps.append("Gap: standard cfDNA numeric analysis summary is still missing.")
    elif has_standard_analysis and has_standard_inputs and not has_standard_visualization:
        recommended_task_key = "cfdna_visualization"
        recommendation_kind = "gap"
        next_focus = "Create cfDNA plots from the completed analysis inputs before writing another review."
        gaps.append("Gap: cfDNA visualisation summary is still missing after numeric analysis.")
    elif has_raw_inputs and not has_raw_analysis:
        recommended_task_key = "cfdna_raw_signal_analysis"
        recommendation_kind = "gap"
        next_focus = "Run raw or near-raw cfDNA signal analysis before writing another review."
        gaps.append("Gap: raw-signal numeric analysis is still missing for the available near-raw inputs.")
    elif has_raw_inputs and has_raw_analysis and not has_raw_visualization:
        recommended_task_key = "cfdna_raw_signal_visualization"
        recommendation_kind = "gap"
        next_focus = "Create raw-signal plots from the numeric raw-signal summaries so the signal can be reviewed visually."
        gaps.append("Gap: raw-signal visualisation summary is still missing after raw-signal analysis.")
    elif blocked_or_incomplete and has_any_inputs and not has_method_advice:
        recommended_task_key = "liquid_biopsy_method_advisor"
        recommendation_kind = "gap"
        next_focus = "Generate method advice because the latest report suggests a blocker or missing executable route."
        gaps.append("Gap: the latest run appears incomplete; method advice can propose safer implemented routes.")
    elif profile.compressed_archives and not has_any_inputs:
        recommended_task_key = "prepare_dataset_archives"
        recommendation_kind = "gap"
        manifest_supported = int(profile.compressed_archive_inventory.get("supported_file_count") or 0)
        if manifest_supported:
            next_focus = (
                f"Prepare the detected compressed dataset archive; its manifest lists {manifest_supported} supported liquid-biopsy files, "
                "so the next rescan should expose real preprocessing and analysis tasks."
            )
            gaps.append(
                f"Gap: archive manifest confirms {manifest_supported} supported liquid-biopsy files, but they are not visible until extraction."
            )
        else:
            next_focus = "Prepare the detected compressed dataset archive, then rescan to expose real preprocessing and analysis tasks."
            gaps.append("Gap: compressed archives are present, but supported liquid-biopsy input files are not visible until extraction.")
    elif profile.scientific_method_manifests:
        recommendation_kind = "scientific_method_contract"
        next_focus = "Inspect the explicit scientific-method task catalog and its input, runtime and validation gates. A valid contract does not authorize fitting or establish a completed result."
    elif profile.assay_manifests:
        recommendation_kind = "assay_contract"
        next_focus = "Inspect the declared assay-table capabilities and choose QC, quantification or an explicitly configured contrast according to the user's question. These are not cfDNA sequencing inputs."
    elif not has_any_inputs:
        recommended_task_key = None
        recommendation_kind = "blocked"
        next_focus = "No runnable liquid-biopsy analysis inputs were detected; attach raw blood-signal files, supported matrices, or near-raw cfDNA tables before running analysis."
        gaps.append("Gap: no supported raw, matrix, feature, or near-raw liquid-biopsy input was detected in the active source.")
    elif has_assistant_review:
        recommended_task_key = None
        recommendation_kind = "complete"
        if result_signals or analysis_concepts:
            next_focus = (
                "The latest outputs have already been consolidated; use the content-derived result signals "
                "or result-driven analysis concepts to choose a focused follow-up question rather than repeating the same review."
            )
        else:
            next_focus = "The latest outputs have already been consolidated; choose a new scientific question, attach more data, or request a specific follow-up analysis."
    else:
        recommended_task_key = "review_results"
        recommendation_kind = "review"
        next_focus = "Consolidate the latest outputs into a short review and decide the next scientific question."

    return ResultPlanningInsights(
        available=True,
        recommended_task_key=recommended_task_key,
        recommendation_kind=recommendation_kind,
        next_focus=next_focus,
        reasons=reasons,
        gaps=gaps,
        module_names=module_names,
        outlier_samples=outlier_samples,
        result_signals=result_signals[:10],
        analysis_concepts=analysis_concepts[:10],
        actioned_analysis_concepts=actioned_analysis_concepts[:10],
        blocked_analysis_concepts=blocked_analysis_concepts[:10],
        method_advice=method_advice[:5],
        verification_issues=verification_issues[:10],
        repeated_verification_task_keys=sorted(repeated_verification_task_keys),
        minimum_output_gaps=minimum_output_gaps[:10],
        latest_artifacts=[_friendly_rel(Path(path)) for path in latest_artifacts[:8]],
    )


def _archive_stem(path: Path) -> str:
    name = path.name
    for suffix in (".tar.gz", ".tgz", ".tar", ".zip"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return path.stem


def _archive_member_is_supported(name: str) -> bool:
    lowered = name.lower()
    if lowered.endswith("/") or "/." in lowered or lowered.startswith("."):
        return False
    return lowered.endswith(_ARCHIVE_EXTRACT_SUFFIXES)


def _safe_member_destination(dest_root: Path, member_name: str) -> Path | None:
    dest_root_resolved = dest_root.resolve()
    clean_parts = [part for part in Path(member_name).parts if part not in {"", ".", ".."}]
    if not clean_parts:
        return None
    target = (dest_root / Path(*clean_parts)).resolve()
    try:
        target.relative_to(dest_root_resolved)
    except ValueError:
        return None
    return target


def prepare_dataset_archives(
    archive_paths: Sequence[str],
    *,
    output_root: str | Path,
    max_members: int | None = None,
) -> dict[str, Any]:
    root = resolve_data_path(output_root, path_kind="archive extraction output directory", must_exist=False)
    root.mkdir(parents=True, exist_ok=True)
    archive_summaries: list[dict[str, Any]] = []
    extracted_total = 0
    skipped_total = 0
    for archive_value in archive_paths:
        archive = resolve_data_path(archive_value, path_kind="dataset archive", must_exist=True)
        dest_dir = root / _archive_stem(archive)
        dest_dir.mkdir(parents=True, exist_ok=True)
        archive_summary: dict[str, Any] = {
            "archive": str(archive),
            "output_dir": str(dest_dir),
            "extracted": 0,
            "skipped": 0,
            "members_seen": 0,
        }
        lower = archive.name.lower()
        if lower.endswith((".tar", ".tar.gz", ".tgz")):
            with tarfile.open(archive, "r:*") as tar:
                for member in tar:
                    archive_summary["members_seen"] += 1
                    if max_members is not None and archive_summary["extracted"] >= max_members:
                        archive_summary["skipped"] += 1
                        continue
                    if not member.isfile() or not _archive_member_is_supported(member.name):
                        archive_summary["skipped"] += 1
                        continue
                    target = _safe_member_destination(dest_dir, member.name)
                    if target is None:
                        archive_summary["skipped"] += 1
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    source = tar.extractfile(member)
                    if source is None:
                        archive_summary["skipped"] += 1
                        continue
                    with source, target.open("wb") as out_f:
                        shutil.copyfileobj(source, out_f, length=1024 * 1024)
                    archive_summary["extracted"] += 1
        elif lower.endswith(".zip"):
            with zipfile.ZipFile(archive) as zf:
                for info in zf.infolist():
                    archive_summary["members_seen"] += 1
                    if max_members is not None and archive_summary["extracted"] >= max_members:
                        archive_summary["skipped"] += 1
                        continue
                    if info.is_dir() or not _archive_member_is_supported(info.filename):
                        archive_summary["skipped"] += 1
                        continue
                    target = _safe_member_destination(dest_dir, info.filename)
                    if target is None:
                        archive_summary["skipped"] += 1
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as source, target.open("wb") as out_f:
                        shutil.copyfileobj(source, out_f, length=1024 * 1024)
                    archive_summary["extracted"] += 1
        else:
            archive_summary["skipped"] += 1
            archive_summary["unsupported"] = True
        extracted_total += int(archive_summary["extracted"])
        skipped_total += int(archive_summary["skipped"])
        archive_summaries.append(archive_summary)
    return {
        "task": "prepare_dataset_archives",
        "output_root": str(root),
        "archive_count": len(archive_summaries),
        "extracted_files": extracted_total,
        "skipped_members": skipped_total,
        "archives": archive_summaries,
    }


def _deterministic_review_text(review: dict[str, Any]) -> str:
    counts = review.get("artifact_counts", {})
    lines = [
        f"Dataset: {review.get('dataset_name')}",
        f"Reviewed at: {review.get('reviewed_at')}",
        f"Scanned files: {counts.get('scanned_file_count', 0)}",
        f"Blood raw candidates: {counts.get('blood_raw_candidates', 0)}",
        f"cfDNA feature stores: {counts.get('cfdna_feature_dirs', 0)}",
        f"Blood feature stores: {counts.get('blood_feature_dirs', 0)}",
        f"Fragmentomics dirs: {counts.get('frag_dirs', 0)}",
        f"Methylation summary files: {counts.get('meth_summary_files', 0)}",
        f"CNV dirs: {counts.get('cnv_dirs', 0)}",
        f"Supplied CNV matrices: {counts.get('cnv_matrix_tables', 0)}",
        f"Supplied methylation matrices: {counts.get('methylation_matrix_tables', 0)}",
        f"Supplied signal matrices: {counts.get('signal_matrix_tables', 0)}",
        f"Coverage inputs: {counts.get('coverage_inputs', 0)}",
        f"Variant inputs: {counts.get('variant_inputs', 0)}",
        f"Region signal tables: {counts.get('region_signal_tables', 0)}",
        f"Sample-time tables: {counts.get('sample_time_tables', 0)}",
        f"Arm annotation tables: {counts.get('arm_annotation_tables', 0)}",
        f"End-motif tables: {counts.get('end_motif_tables', 0)}",
        f"Browser-track inputs: {counts.get('browser_track_inputs', 0)}",
        f"Compressed dataset archives: {counts.get('compressed_archives', 0)}",
        f"Archive manifest files: {counts.get('archive_manifest_files', 0)}",
        f"Manifest-supported archive files: {counts.get('archive_manifest_supported_files', 0)}",
        f"Cohort runs: {counts.get('cohort_run_dirs', 0)}",
        f"Cohort summaries: {counts.get('cohort_summary_files', 0)}",
        f"Preprocessing summaries: {counts.get('preprocessing_summary_files', 0)}",
        f"cfDNA analysis summaries: {counts.get('cfdna_analysis_summary_files', 0)}",
        f"cfDNA raw-signal analysis summaries: {counts.get('cfdna_raw_signal_analysis_summary_files', 0)}",
        f"Visualisation summaries: {counts.get('visualization_summary_files', 0)}",
        f"cfDNA raw-signal visualisation summaries: {counts.get('cfdna_raw_signal_summary_files', 0)}",
        f"cfDNA browser-track comparison summaries: {counts.get('cfdna_browser_track_comparison_summary_files', 0)}",
        f"Method advice reports: {counts.get('method_advice_files', 0)}",
        f"HTML reports: {counts.get('report_files', 0)}",
        f"Assistant markdown reports: {counts.get('assistant_report_files', 0)}",
        f"Assistant review files: {counts.get('assistant_review_files', 0)}",
    ]
    if review.get("top_findings"):
        lines.append("")
        lines.append("Top findings:")
        lines.extend(f"- {item}" for item in review["top_findings"])
    if review.get("next_actions"):
        lines.append("")
        lines.append("Suggested next actions:")
        lines.extend(f"- {item}" for item in review["next_actions"])
    return "\n".join(lines) + "\n"


def _embedded_markdown_report_body(path: Path, *, max_chars: int = 12000) -> str | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None
    cleaned = text.strip()
    if not cleaned:
        return None
    lines = cleaned.splitlines()
    if lines and lines[0].lstrip().startswith("# "):
        lines = lines[1:]
        while lines and not lines[0].strip():
            lines.pop(0)
    stop_at = len(lines)
    for index, line in enumerate(lines):
        if line.strip().lower() in {"## generated files", "## inputs"}:
            stop_at = index
            break
    body = "\n".join(lines[:stop_at]).strip()
    if len(body) > max_chars:
        body = body[:max_chars].rstrip() + "\n\n...truncated for the integrated review."
    return body or None


def _artifact_path_from_preview(item: Any) -> Path | None:
    if not isinstance(item, dict):
        return None
    path_text = str(item.get("absolute_path") or item.get("path") or "").strip()
    if not path_text:
        return None
    path = Path(path_text)
    if not path.is_absolute():
        try:
            path = resolve_data_path(path_text, path_kind="result artifact", must_exist=False)
        except Exception:
            return None
    return path if path.exists() else None


def _report_candidate_dirs_from_artifacts(artifacts: dict[str, Any]) -> list[Path]:
    dirs: list[Path] = []
    for key in (
        "cfdna_raw_signal_analysis_summaries",
        "cfdna_raw_signal_summaries",
        "cfdna_browser_track_comparisons",
        "cfdna_browser_track_reports",
    ):
        values = artifacts.get(key) or []
        if not isinstance(values, list):
            continue
        for item in values:
            path = _artifact_path_from_preview(item)
            if path is None:
                continue
            parent = path.parent if path.is_file() else path
            dirs.append(parent)
            browser_tracks = parent / "browser_tracks"
            if browser_tracks.is_dir():
                dirs.append(browser_tracks)
    unique: dict[str, Path] = {}
    for directory in dirs:
        if directory.is_dir():
            unique[str(directory.resolve())] = directory.resolve()
    return sorted(unique.values(), key=lambda item: item.stat().st_mtime, reverse=True)


def _markdown_escape_table_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\n", " ").replace("\r", " ").replace("|", "\\|").strip()
    return text or "NA"


def _markdown_table_from_file(path: Path, *, max_rows: int = 8, max_cols: int = 8) -> str | None:
    try:
        separator = "\t" if path.suffix.lower() == ".tsv" else ","
        table = pd.read_csv(path, sep=separator, nrows=max_rows)
    except Exception:
        return None
    if table.empty or table.shape[1] < 2:
        return None
    table = table.iloc[:, :max_cols]
    columns = [_markdown_escape_table_cell(column) for column in table.columns]
    lines = [
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    for _, row in table.iterrows():
        lines.append("| " + " | ".join(_markdown_escape_table_cell(row[column]) for column in table.columns) + " |")
    return "\n".join(lines)


def _display_name_from_artifact_path(path: Path) -> str:
    stem = re.sub(r"^cfdna_?", "", path.stem, flags=re.IGNORECASE)
    stem = stem.replace("__", " ").replace("_", " ").replace("-", " ")
    return " ".join(part.capitalize() for part in stem.split()) or path.name


def _append_embedded_result_assets(lines: list[str], artifacts: dict[str, Any]) -> None:
    candidate_dirs = _report_candidate_dirs_from_artifacts(artifacts)
    if not candidate_dirs:
        return

    figure_paths: list[Path] = []
    table_paths: list[Path] = []
    table_priority = re.compile(
        r"(track_summary|chromosome_summary|track_metrics|density_highlights|type_summary|correlation|interval_density)",
        re.IGNORECASE,
    )
    skip_table = re.compile(r"(summary\.json|review|ledger)", re.IGNORECASE)
    seen: set[str] = set()
    for directory in candidate_dirs[:8]:
        for path in sorted(directory.glob("*.png"), key=lambda item: item.stat().st_mtime, reverse=True):
            key = str(path.resolve())
            if key not in seen:
                seen.add(key)
                figure_paths.append(path.resolve())
        for pattern in ("*.csv", "*.tsv"):
            for path in sorted(directory.glob(pattern), key=lambda item: item.stat().st_mtime, reverse=True):
                name = path.name
                if skip_table.search(name):
                    continue
                if not table_priority.search(name):
                    continue
                key = str(path.resolve())
                if key not in seen:
                    seen.add(key)
                    table_paths.append(path.resolve())

    if figure_paths:
        lines.extend(["## Embedded result figures", ""])
        for path in figure_paths[:8]:
            lines.extend([f"### {_display_name_from_artifact_path(path)}", "", f"![{_display_name_from_artifact_path(path)}]({path})", ""])

    if table_paths:
        lines.extend(["## Embedded result tables", ""])
        for path in table_paths[:6]:
            markdown = _markdown_table_from_file(path)
            if not markdown:
                continue
            lines.extend([f"### {_display_name_from_artifact_path(path)}", "", markdown, ""])


def _append_embedded_result_reports(lines: list[str], artifacts: dict[str, Any]) -> None:
    reports = artifacts.get("cfdna_browser_track_reports") or []
    if not isinstance(reports, list):
        return
    paths: list[Path] = []
    for item in reports:
        if not isinstance(item, dict):
            continue
        path_text = str(item.get("absolute_path") or item.get("path") or "").strip()
        if not path_text:
            continue
        path = Path(path_text)
        if path.is_file() and path.name == "cfdna_browser_track_comparison_report.md":
            paths.append(path)
    if not paths:
        return
    paths = sorted(set(paths), key=lambda item: item.stat().st_mtime, reverse=True)
    lines.extend(["## Integrated analysis results", ""])
    for path in paths[:2]:
        body = _embedded_markdown_report_body(path)
        if not body:
            continue
        lines.extend([f"### {path.parent.name}", "", body, ""])


def _review_markdown(review: dict[str, Any], review_text: str) -> str:
    counts = review.get("artifact_counts") or {}
    artifacts = review.get("artifacts") or {}
    top_findings = [str(item) for item in review.get("top_findings") or [] if str(item).strip()]
    next_actions = [str(item) for item in review.get("next_actions") or [] if str(item).strip()]
    if str(review_text or "").lstrip().startswith("Dataset:"):
        summary_lines = [
            f"Liquid Agent scanned {counts.get('scanned_file_count', 0)} files for `{review.get('dataset_name', 'dataset')}`.",
            (
                f"The current workspace contains {counts.get('browser_track_inputs', 0)} browser-track input(s), "
                f"{counts.get('cfdna_raw_signal_analysis_summary_files', 0)} raw-signal analysis summary file(s), "
                f"and {counts.get('cfdna_browser_track_comparison_summary_files', 0)} browser-track comparison summary file(s)."
            ),
        ]
        if next_actions:
            summary_lines.append(f"Recommended next action: {next_actions[0]}")
        summary_text = "\n\n".join(summary_lines)
    else:
        summary_text = str(review_text or "").strip() or "No review text was generated."

    lines = [
        f"# Liquid Agent Review: {review.get('dataset_name', 'dataset')}",
        "",
        "## Executive summary",
        "",
        summary_text,
        "",
    ]

    if top_findings:
        lines.extend(["## Key findings", ""])
        lines.extend(f"- {item}" for item in top_findings[:12])
        lines.append("")

    if next_actions:
        lines.extend(["## Recommended next actions", ""])
        lines.extend(f"{index}. {item}" for index, item in enumerate(next_actions[:8], start=1))
        lines.append("")

    _append_embedded_result_reports(lines, artifacts)
    _append_embedded_result_assets(lines, artifacts)

    report_artifacts: list[dict[str, Any]] = []
    for key in (
        "cfdna_browser_track_reports",
        "assistant_reports",
        "reports",
        "method_advice",
        "cfdna_raw_signal_analysis_summaries",
        "cfdna_raw_signal_summaries",
    ):
        values = artifacts.get(key) or []
        if isinstance(values, list):
            report_artifacts.extend(item for item in values if isinstance(item, dict))
    if report_artifacts:
        lines.extend(["## Important generated artifacts", "", "| Artifact | Path |", "| --- | --- |"])
        seen_paths: set[str] = set()
        for item in report_artifacts[:12]:
            path = str(item.get("path") or "").strip()
            if not path or path in seen_paths:
                continue
            seen_paths.add(path)
            name = str(item.get("file_name") or Path(path).name or "artifact").strip()
            if name.startswith("review_report_"):
                continue
            lines.append(f"| {name} | `{path}` |")
        lines.append("")

    if counts:
        visible_counts = [
            ("Browser-track inputs", counts.get("browser_track_inputs", 0)),
            ("Raw-signal analysis summaries", counts.get("cfdna_raw_signal_analysis_summary_files", 0)),
            ("Raw-signal visual summaries", counts.get("cfdna_raw_signal_summary_files", 0)),
            ("Browser-track comparison summaries", counts.get("cfdna_browser_track_comparison_summary_files", 0)),
            ("Method advice reports", counts.get("method_advice_files", 0)),
            ("Assistant reviews", counts.get("assistant_review_files", 0)),
        ]
        lines.extend(["## Dataset state", "", "| Item | Count |", "| --- | ---: |"])
        lines.extend(f"| {label} | {value} |" for label, value in visible_counts)
        lines.append("")

    notes = [str(item) for item in review.get("profile_notes") or [] if str(item).strip()]
    if notes:
        lines.extend(["## Scan notes", ""])
        lines.extend(f"- {item}" for item in notes[:8])
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _llm_review_text(review: dict[str, Any], *, llm_client: LLMClient | None) -> str | None:
    client = llm_client
    if client is None or not client.enabled:
        return None
    payload = {
        "dataset_name": review.get("dataset_name"),
        "artifact_counts": review.get("artifact_counts"),
        "top_artifacts": review.get("artifacts"),
        "top_findings": review.get("top_findings"),
        "next_actions": review.get("next_actions"),
        "result_driven_insights": review.get("result_driven_insights"),
    }
    prompt = (
        "Summarize this liquid-biopsy project status for a non-technical user. "
        "Use short paragraphs and bullets. Do not invent missing results. "
        "Highlight what is already available, what is missing, and what the next sensible action is.\n"
        + json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    )
    text = client.complete(summary_prompt(
        "Explain the observed liquid-biopsy output inventory and the next useful question. Do not infer biological findings from file counts. Full records are available only in the local report.",
        context=payload))
    cleaned = str(text or "").strip()
    return cleaned or None


def summarize_project_outputs(
    profile: ProjectProfile,
    *,
    llm_client: LLMClient | None = None,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    dataset_root = Path(profile.dataset_root)
    review_dir = (
        (dataset_root / "assistant" / "reviews").resolve()
        if output_dir is None
        else resolve_data_path(output_dir, path_kind="assistant review output directory", must_exist=False)
    )
    review_dir.mkdir(parents=True, exist_ok=True)
    report_dir = (dataset_root / "assistant" / "reports").resolve() if output_dir is None else review_dir
    report_dir.mkdir(parents=True, exist_ok=True)
    token = _timestamp_token()
    review_json = review_dir / f"assistant_review_{token}.json"
    review_txt = review_dir / f"assistant_review_{token}.txt"
    review_md = report_dir / f"review_report_{token}.md"

    counts = {
        "blood_raw_candidates": len(profile.blood_candidates),
        "cfdna_feature_dirs": len(profile.cfdna_feature_dirs),
        "blood_feature_dirs": len(profile.blood_feature_dirs),
        "frag_dirs": len(profile.frag_dirs),
        "meth_summary_files": len(profile.meth_summary_files),
        "cnv_dirs": len(profile.cnv_dirs),
        "cnv_matrix_tables": len(profile.cnv_matrix_tables),
        "methylation_matrix_tables": len(profile.methylation_matrix_tables),
        "signal_matrix_tables": len(profile.signal_matrix_tables),
        "coverage_inputs": len(profile.coverage_inputs),
        "variant_inputs": len(profile.variant_inputs),
        "region_signal_tables": len(profile.region_signal_tables),
        "sample_time_tables": len(profile.sample_time_tables),
        "arm_annotation_tables": len(profile.arm_annotation_tables),
        "end_motif_tables": len(profile.end_motif_tables),
        "loci_tables": len(profile.loci_tables),
        "browser_track_inputs": len(profile.browser_track_inputs),
        "compressed_archives": len(profile.compressed_archives),
        "archive_manifest_files": len(profile.archive_manifest_files),
        "archive_manifest_supported_files": int(profile.compressed_archive_inventory.get("supported_file_count") or 0),
        "cohort_run_dirs": len(profile.cohort_run_dirs),
        "cohort_summary_files": len(profile.cohort_summary_files),
        "report_files": len(profile.report_files),
        "assistant_report_files": len(profile.assistant_report_files),
        "assistant_review_files": len(profile.assistant_review_files),
        "agent_review_files": len(profile.agent_review_files),
        "cfdna_analysis_summary_files": len(profile.cfdna_analysis_summary_files),
        "cfdna_raw_signal_analysis_summary_files": len(profile.cfdna_raw_signal_analysis_summary_files),
        "preprocessing_summary_files": len(profile.preprocessing_summary_files),
        "visualization_summary_files": len(profile.visualization_summary_files),
        "cfdna_raw_signal_summary_files": len(profile.cfdna_raw_signal_summary_files),
        "cfdna_browser_track_comparison_summary_files": len(profile.cfdna_browser_track_comparison_summary_files),
        "cfdna_browser_track_comparison_report_files": len(profile.cfdna_browser_track_comparison_report_files),
        "method_advice_files": len(profile.method_advice_files),
        "scanned_file_count": int(profile.scanned_file_count or 0),
        "scan_file_limit_reached": bool(profile.scan_file_limit_reached),
    }

    top_findings: list[str] = []
    next_actions: list[str] = []
    if counts["blood_raw_candidates"] > 0:
        top_findings.append("Raw blood-biopsy inputs are available for encoding or cohort-level processing.")
    if counts["preprocessing_summary_files"] > 0:
        top_findings.append("At least one blood-signal preprocessing summary already exists.")
    if counts["cfdna_feature_dirs"] + counts["blood_feature_dirs"] > 0:
        top_findings.append("Blood-side feature stores already exist, so cfDNA visualisation and downstream analysis can proceed.")
    supplied_matrix_count = counts["cnv_matrix_tables"] + counts["methylation_matrix_tables"] + counts["signal_matrix_tables"]
    if counts["frag_dirs"] + counts["meth_summary_files"] + counts["cnv_dirs"] + supplied_matrix_count > 0:
        top_findings.append("Signal-specific cfDNA downstream inputs are present for fragmentomics, methylation, CNV, or supplied matrix analysis.")
    if counts["frag_dirs"] + counts["cnv_dirs"] + counts["coverage_inputs"] + counts["variant_inputs"] + counts["region_signal_tables"] > 0:
        top_findings.append("Raw or near-raw cfDNA signal inputs are available for raw-signal visualisation and numeric summarisation.")
    if counts["compressed_archives"] > 0 and not _profile_has_direct_liquid_analysis_inputs(profile):
        manifest_count = counts.get("archive_manifest_supported_files", 0)
        if manifest_count:
            top_findings.append(
                f"Compressed dataset archives are present, and the archive manifest lists {manifest_count} supported liquid-biopsy input files."
            )
        else:
            top_findings.append("Compressed dataset archives are present and should be prepared before analysis.")
    if counts["cfdna_analysis_summary_files"] > 0:
        top_findings.append("At least one cfDNA downstream analysis suite has already been generated.")
    if counts["visualization_summary_files"] > 0:
        top_findings.append("At least one cfDNA visualisation suite has already been generated.")
    if counts["report_files"] > 0:
        top_findings.append("Renderable HTML reports exist under the dataset outputs.")
    if counts["assistant_report_files"] > 0:
        top_findings.append("Assistant markdown reports exist and can be used to drive the next plan.")
    if counts["assistant_review_files"] > 0:
        top_findings.append("An assistant review has already consolidated the latest detected outputs.")
    if counts["cfdna_browser_track_comparison_summary_files"] > 0:
        top_findings.append("A second-pass browser-track raw-signal comparison already exists.")
    if counts["method_advice_files"] > 0:
        top_findings.append("Liquid-biopsy method advice has already been generated for this dataset.")

    result_insights = _collect_result_planning_insights(profile)
    if result_insights.reasons:
        top_findings.extend(result_insights.reasons[:4])

    downstream_outputs_present = (
        counts["cohort_run_dirs"]
        + counts["frag_dirs"]
        + counts["meth_summary_files"]
        + counts["cnv_dirs"]
        + counts["cfdna_analysis_summary_files"]
        + counts["visualization_summary_files"]
        + counts["cfdna_raw_signal_analysis_summary_files"]
        + counts["cfdna_raw_signal_summary_files"]
        + counts["cfdna_browser_track_comparison_summary_files"]
    )
    if counts["blood_raw_candidates"] > 0 and counts["cfdna_feature_dirs"] + counts["blood_feature_dirs"] == 0 and downstream_outputs_present == 0:
        blood_plan, _ = _recommended_blood_task(profile)
        if blood_plan is None:
            next_actions.append("Run blood-signal encoding first to populate reusable feature stores.")
        else:
            encoding_ready, _, _ = _blood_encoding_readiness(blood_plan)
            if encoding_ready:
                next_actions.append("Run blood-signal encoding first to populate reusable feature stores.")
            else:
                next_actions.append(f"Cache the `{blood_plan.encoder}` foundation encoder locally before running optional reusable blood-signal feature-store encoding.")
    if counts["compressed_archives"] > 0 and not _profile_has_direct_liquid_analysis_inputs(profile):
        next_actions.insert(0, "Prepare the compressed dataset archive, then rescan to expose runnable preprocessing and analysis tasks.")
    if counts["blood_raw_candidates"] > 0 and counts["preprocessing_summary_files"] == 0:
        next_actions.append("Run blood-signal preprocessing to standardize raw inputs before encoding or downstream statistics.")
    if counts["cfdna_feature_dirs"] + counts["blood_feature_dirs"] > 0 and counts["cfdna_analysis_summary_files"] == 0:
        next_actions.append("Generate cfDNA downstream analysis summaries before writing an interpretation-heavy report.")
    if counts["cfdna_feature_dirs"] + counts["blood_feature_dirs"] + supplied_matrix_count > 0 and counts["visualization_summary_files"] == 0:
        next_actions.append("Generate cfDNA visualisations from existing blood feature stores or supplied signal matrices.")
    if counts["frag_dirs"] + counts["meth_summary_files"] + counts["cnv_dirs"] + supplied_matrix_count > 0 and counts["cfdna_analysis_summary_files"] == 0:
        next_actions.append("Run the cfDNA analysis suite to summarize fragmentomics, methylation, CNV, or supplied matrix outputs.")
    if counts["frag_dirs"] + counts["cnv_dirs"] + counts["coverage_inputs"] + counts["variant_inputs"] + counts["region_signal_tables"] > 0 and counts["cfdna_raw_signal_summary_files"] == 0:
        next_actions.append("Generate raw-signal cfDNA plots to inspect fragment distributions, genome-wide tracks, and other near-raw signals.")
    if counts["frag_dirs"] + counts["cnv_dirs"] + counts["coverage_inputs"] + counts["variant_inputs"] + counts["region_signal_tables"] > 0 and counts["cfdna_raw_signal_analysis_summary_files"] == 0:
        next_actions.append("Run the raw-signal numeric analysis suite to summarize fragment, track, region, or variant-level raw inputs.")
    if (
        counts["cfdna_raw_signal_analysis_summary_files"] > 0
        and counts["cfdna_raw_signal_summary_files"] > 0
        and counts["cfdna_browser_track_comparison_summary_files"] == 0
    ):
        next_actions.append("Compare generated browser-track raw-signal distributions across tracks and chromosomes.")
    if counts["report_files"] == 0 and counts["cohort_run_dirs"] > 0:
        next_actions.append("Inspect the existing cohort run outputs and generate or verify reports if needed.")
    if counts["method_advice_files"] == 0 and (
        counts["blood_raw_candidates"]
        + counts["coverage_inputs"]
        + counts["variant_inputs"]
        + counts["region_signal_tables"]
        + supplied_matrix_count
        > 0
    ):
        next_actions.append("Generate liquid-biopsy method advice to compare internal defaults with mature optional external tools.")
    if not next_actions:
        next_actions.append("No urgent gap was detected; review the latest outputs and decide the next scientific question.")
    if result_insights.next_focus:
        next_actions.insert(0, result_insights.next_focus)

    artifacts = {
        "cfdna_analysis_summaries": [_artifact_preview(p) for p in profile.cfdna_analysis_summary_files[:3]],
        "cfdna_raw_signal_analysis_summaries": [_artifact_preview(p) for p in profile.cfdna_raw_signal_analysis_summary_files[:3]],
        "preprocessing_summaries": [_artifact_preview(p) for p in profile.preprocessing_summary_files[:3]],
        "cohort_summaries": [_artifact_preview(p) for p in profile.cohort_summary_files[:3]],
        "visualisation_summaries": [_artifact_preview(p) for p in profile.visualization_summary_files[:3]],
        "cfdna_raw_signal_summaries": [_artifact_preview(p) for p in profile.cfdna_raw_signal_summary_files[:3]],
        "cfdna_browser_track_comparisons": [_artifact_preview(p) for p in profile.cfdna_browser_track_comparison_summary_files[:3]],
        "cfdna_browser_track_reports": [_artifact_preview(p) for p in profile.cfdna_browser_track_comparison_report_files[:3]],
        "method_advice": [_artifact_preview(p) for p in profile.method_advice_files[:3]],
        "archive_manifests": [_artifact_preview(p) for p in profile.archive_manifest_files[:3]],
        "assistant_reviews": [_artifact_preview(p) for p in profile.assistant_review_files[:3]],
        "agent_reviews": [_artifact_preview(p) for p in profile.agent_review_files[:3]],
        "reports": [{"path": _friendly_rel(Path(p)), "file_name": Path(p).name} for p in profile.report_files[:3]],
        "assistant_reports": [{"path": _friendly_rel(Path(p)), "file_name": Path(p).name} for p in profile.assistant_report_files[:3]],
    }

    review = {
        "dataset_name": profile.dataset_name,
        "dataset_root": _friendly_rel(dataset_root),
        "reviewed_at": datetime.now().isoformat(timespec="seconds"),
        "artifact_counts": counts,
        "artifacts": artifacts,
        "top_findings": top_findings,
        "next_actions": next_actions,
        "result_driven_insights": asdict(result_insights),
        "profile_notes": list(profile.notes),
    }
    review_text = _llm_review_text(review, llm_client=llm_client) or _deterministic_review_text(review)
    review["review_text"] = review_text
    review["llm_used"] = bool(llm_client is not None and llm_client.enabled and review_text != _deterministic_review_text(review))
    review["review_md"] = str(review_md)

    review_json.write_text(json.dumps(review, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    review_txt.write_text(str(review_text).rstrip() + "\n", encoding="utf-8")
    review_md.write_text(_review_markdown(review, review_text), encoding="utf-8")

    return {
        "task": "review_results",
        "review_json": str(review_json),
        "review_txt": str(review_txt),
        "review_md": str(review_md),
        "artifact_counts": counts,
        "top_findings": top_findings,
        "next_actions": next_actions,
    }


def _build_tasks(
    profile: ProjectProfile,
    goal: str,
    *,
    llm_client: LLMClient | None = None,
) -> list[AssistantTask]:
    tasks: list[AssistantTask] = []
    dataset_root = Path(profile.dataset_root)
    from liquidbiopsy_agent.analysis.method_dispatch import method_task_specs
    for manifest in profile.scientific_method_manifests:
        # Invalid/unreleased adapters are local diagnostics, not operations that
        # a model can add to a plan. Genuine blocked method keys remain visible
        # so their scientific prerequisites can still be reviewed.
        tasks.extend(AssistantTask(**spec) for spec in method_task_specs(manifest, dataset_root)
                     if not str(spec.get("key", "")).startswith("method_invalid_"))
    from liquidbiopsy_agent.analysis.assay_tables import assay_task_specs
    for manifest in profile.assay_manifests:
        for spec in assay_task_specs(manifest, dataset_root):
            tasks.append(AssistantTask(**spec))
    from liquidbiopsy_agent.analysis.assay_comparison import comparison_task_specs
    tasks.extend(AssistantTask(**spec) for spec in comparison_task_specs(
        profile.assay_manifests, dataset_root, profile.assay_completion_files))
    from liquidbiopsy_agent.analysis.assay_qc_followup import qc_followup_task_specs
    tasks.extend(AssistantTask(**spec) for spec in qc_followup_task_specs(
        profile.assay_manifests, dataset_root, profile.assay_completion_files))
    intents = _goal_intents(goal)
    result_insights = _collect_result_planning_insights(profile)
    metadata_sample_ids = _infer_dataset_sample_ids(
        blood_profiles=profile.blood_candidates,
        feature_dirs=[*profile.cfdna_feature_dirs, *profile.blood_feature_dirs],
        matrix_tables=[*profile.cnv_matrix_tables, *profile.methylation_matrix_tables, *profile.signal_matrix_tables],
    )
    review_task: AssistantTask | None = None
    has_reviewable_outputs = any(
        (
            profile.cohort_summary_files,
            profile.report_files,
            profile.assistant_report_files,
            profile.assistant_review_files,
            profile.agent_review_files,
            profile.cfdna_analysis_summary_files,
            profile.cfdna_raw_signal_analysis_summary_files,
            profile.visualization_summary_files,
            profile.cfdna_raw_signal_summary_files,
            profile.cfdna_browser_track_comparison_summary_files,
            profile.cfdna_browser_track_comparison_report_files,
            profile.method_advice_files,
        )
    )
    archive_preparation_needed = bool(profile.compressed_archives) and not _profile_has_direct_liquid_analysis_inputs(profile)

    if archive_preparation_needed:
        archive_output_root = dataset_root / "raw_extracted"
        archive_names = ", ".join(Path(path).name for path in profile.compressed_archives[:3])
        manifest_supported = int(profile.compressed_archive_inventory.get("supported_file_count") or 0)
        manifest_formats = profile.compressed_archive_inventory.get("format_counts") or {}
        manifest_examples = [Path(str(value)).name for value in profile.compressed_archive_inventory.get("supported_examples", [])[:4]]
        manifest_summary = (
            f" The archive manifest lists {manifest_supported} supported liquid-biopsy file(s)"
            + (
                " including "
                + ", ".join(f"{key}={value}" for key, value in list(manifest_formats.items())[:4])
                + "."
                if manifest_formats
                else "."
            )
            if manifest_supported
            else ""
        )
        tasks.append(
            AssistantTask(
                key="prepare_dataset_archives",
                title="Prepare Compressed Dataset Archive",
                rationale=(
                    "A container-style dataset archive was detected, but no directly analyzable liquid-biopsy files were found yet. "
                    "The archive should be safely unpacked into the dataset folder before analysis planning continues."
                    + manifest_summary
                ),
                command_preview=f"extract supported liquid-biopsy files from {archive_names} into {_friendly_rel(archive_output_root)}",
                programmatic_api="liquidbiopsy_agent.agent.assistant.prepare_dataset_archives",
                ready=True,
                parameters={
                    "archive_paths": list(profile.compressed_archives),
                    "output_root": str(archive_output_root),
                    "archive_inventory": profile.compressed_archive_inventory,
                },
                notes=[
                    "This task extracts supported liquid-biopsy files from .tar/.tar.gz/.tgz/.zip containers without deleting the original archive.",
                    "After extraction, autopilot must rescan the dataset and continue into preprocessing, downstream analysis, visualisation, and final reporting rather than treating extraction as the result.",
                    *([f"Manifest examples: {', '.join(manifest_examples)}."] if manifest_examples else []),
                ],
            )
        )

    if has_reviewable_outputs:
        review_task = AssistantTask(
            key="review_results",
            title="Review Existing Results",
            rationale="Existing summaries, reports, or downstream artifacts were detected, so the assistant can generate a consolidated project review.",
            command_preview="assistant internal review task (writes JSON/TXT review files under assistant/reviews/)",
            programmatic_api="liquidbiopsy_agent.agent.assistant.summarize_project_outputs",
            ready=True,
            parameters={
                "dataset_root": str(dataset_root),
            },
            notes=["This task summarizes current outputs without rerunning heavy computation."],
        )

    method_advice_requested = "method_advisor" in intents
    method_advice_relevant = bool(
        profile.blood_candidates
        or profile.frag_dirs
        or profile.meth_summary_files
        or profile.cnv_dirs
        or profile.cnv_matrix_tables
        or profile.methylation_matrix_tables
        or profile.signal_matrix_tables
        or profile.coverage_inputs
        or profile.preprocessed_bin_dirs
        or profile.variant_inputs
        or profile.region_signal_tables
        or profile.end_motif_tables
        or profile.browser_track_inputs
        or result_insights.result_signals
        or result_insights.analysis_concepts
        or result_insights.verification_issues
    )
    if method_advice_requested or method_advice_relevant:
        method_query = _method_query_from_result_signals(goal, result_insights)
        method_advice_output_dir = get_analysis_root(dataset_root) / "method_advisor" / f"assistant_{_timestamp_token()}"
        method_command = [
            "python scripts/run_liquid_biopsy_method_advisor.py",
            f"--input {_friendly_rel(Path(profile.input_path))}",
            f"--output_dir {_friendly_rel(method_advice_output_dir)}",
        ]
        if method_query:
            method_command.append(f"--query {json.dumps(method_query)}")
        preview = recommend_liquid_biopsy_methods(query=method_query, input_path=profile.input_path, profile=profile, limit=5)
        top_titles = [str(item.get("title") or item.get("key") or "") for item in preview.get("methods") or [] if item]
        notes = [
            "This task does not blindly run optional external bioinformatics tools; it checks fit, local availability, and safe internal fallbacks first.",
            *(
                [
                    "Method-advice query was narrowed using content-derived result signals/concepts from the latest evaluation.",
                    f"Signal-aware query: {method_query[:220]}",
                ]
                if (result_insights.result_signals or result_insights.analysis_concepts) and method_query
                else []
            ),
            *([f"Top matched methods now: {', '.join(top_titles[:4])}."] if top_titles else []),
        ]
        tasks.append(
            AssistantTask(
                key="liquid_biopsy_method_advisor",
                title="Advise Liquid-Biopsy Methods",
                rationale=(
                    "The user asked about methods/tools, so the assistant should compare mature liquid-biopsy methods with currently available inputs."
                    if method_advice_requested
                    else "Content-derived result signals or analysis concepts are present, so the assistant should compare focused follow-up methods against the current outputs."
                    if result_insights.result_signals or result_insights.analysis_concepts
                    else "Liquid-biopsy inputs are present, so a method-advice report can document mature optional tools and safe internal fallback routes."
                ),
                command_preview=" ".join(method_command),
                programmatic_api="liquidbiopsy_agent.methods.write_method_advice_report",
                ready=True,
                parameters={
                    "output_dir": str(method_advice_output_dir),
                    "query": method_query,
                    "input_path": profile.input_path,
                },
                notes=notes,
            )
        )

    preprocessing_task = _recommended_preprocessing_task(profile, goal=goal, llm_client=llm_client)
    if preprocessing_task is not None:
        tasks.append(preprocessing_task)
    preferred_preprocess_profile = (
        str(preprocessing_task.parameters.get("preprocess_profile"))
        if preprocessing_task is not None and preprocessing_task.parameters.get("preprocess_profile")
        else None
    )

    blood_plan, blood_input_path = _recommended_blood_task(profile)
    if blood_plan is not None and blood_input_path is not None:
        blood_encoding_ready, blood_encoding_missing, blood_encoding_notes = _blood_encoding_readiness(blood_plan)
        tasks.append(
            AssistantTask(
                key="blood_encoding",
                title="Encode Blood Signals",
                rationale=(
                    "Raw blood-biopsy inputs were detected and a correctness-first encoder plan could be constructed automatically."
                    if blood_encoding_ready
                    else "Raw blood-biopsy inputs were detected, but the selected heavy foundation encoder is not locally cached for deterministic autopilot execution."
                ),
                command_preview=_plan_to_command(blood_plan, Path(blood_input_path)),
                programmatic_api="liquidbiopsy_agent.agent.blood_encoding_agent.execute_encoding_plan",
                ready=blood_encoding_ready,
                missing_inputs=blood_encoding_missing,
                parameters={
                    "input_path": blood_input_path,
                    "encoding_plan": asdict(blood_plan),
                    "_preferred_preprocess_profile": preferred_preprocess_profile,
                },
                notes=[
                    "This task reuses the existing blood-signal encoder stack and feature-store conventions.",
                    *(
                        ["If compatible preprocessing outputs are missing, the assistant will run preprocessing first and then encode from the cleaned outputs."]
                        if profile.blood_candidates and not profile.preprocessing_summary_files
                        else []
                    ),
                    *blood_encoding_notes,
                ],
            )
        )

    raw_sequence_only = _project_has_raw_sequence_only(profile)

    if profile.blood_candidates and not raw_sequence_only:
        raw_input = Path(profile.blood_candidates[0].input_path)
        run_output = dataset_root / "runs" / "assistant_bed_pipeline"
        tasks.append(
            AssistantTask(
                key="cohort_pipeline",
                title="Run BED Cohort Pipeline",
                rationale="The selected path contains raw blood interval data, so the cohort QC/CNV/fragmentomics pipeline is feasible.",
                command_preview=(
                    f"liquid-agent run --input {_friendly_rel(raw_input)} "
                    f"--output {_friendly_rel(run_output)} --config configs/default.yaml"
                ),
                programmatic_api="liquidbiopsy_agent.pipeline.pipeline.build_pipeline",
                ready=True,
                parameters={
                    "input_path": str(raw_input),
                    "output_dir": str(run_output),
                    "config_path": str((application_root() / "configs" / "default.yaml").resolve()),
                },
            )
        )

    viz_source = profile.cfdna_feature_dirs[0] if profile.cfdna_feature_dirs else (profile.blood_feature_dirs[0] if profile.blood_feature_dirs else None)
    frag_source = profile.frag_dirs[0] if profile.frag_dirs else None
    meth_source = profile.meth_summary_files[0] if profile.meth_summary_files else None
    cnv_source = profile.cnv_dirs[0] if profile.cnv_dirs else None
    cnv_matrix_table = profile.cnv_matrix_tables[0] if profile.cnv_matrix_tables else None
    methylation_matrix_table = profile.methylation_matrix_tables[0] if profile.methylation_matrix_tables else None
    signal_matrix_table = profile.signal_matrix_tables[0] if profile.signal_matrix_tables else None
    sorted_coverage_inputs = _sort_existing_paths_by_size(profile.coverage_inputs)
    sorted_browser_track_inputs = _sort_existing_paths_by_size(profile.browser_track_inputs)
    coverage_source = sorted_coverage_inputs[0] if sorted_coverage_inputs else None
    coverage_format = Path(coverage_source).suffix.lower().lstrip(".") if coverage_source else None
    if coverage_source and str(coverage_source).lower().endswith(".bedgraph.gz"):
        coverage_format = "bedgraph.gz"
    elif coverage_source and str(coverage_source).lower().endswith(".wig.gz"):
        coverage_format = "wig.gz"
    elif coverage_source and str(coverage_source).lower().endswith((".bigwig", ".bw")):
        coverage_format = "bigwig"
    elif coverage_source and str(coverage_source).lower().endswith(".bedgraph"):
        coverage_format = "bedgraph"
    elif coverage_source and str(coverage_source).lower().endswith(".wig"):
        coverage_format = "wig"
    elif not coverage_source and profile.preprocessed_bin_dirs:
        coverage_source = profile.preprocessed_bin_dirs[0]
        coverage_format = "bin_csv"
    variant_source = profile.variant_inputs[0] if profile.variant_inputs else None
    coverage_scope_notes: list[str] = []
    if sorted_coverage_inputs:
        suffixes = {"bigwig": (".bw", ".bigwig"), "bedgraph": (".bedgraph",),
                    "bedgraph.gz": (".bedgraph.gz",), "wig": (".wig",), "wig.gz": (".wig.gz",)}.get(coverage_format, ())
        parents = {Path(value).parent for value in sorted_coverage_inputs}
        if len(sorted_coverage_inputs) > 1 and len(parents) == 1 and all(
                value.lower().endswith(suffixes) for value in sorted_coverage_inputs):
            # The readers accept a folder; selecting only its smallest file
            # silently reduced a multi-track study to one sample.
            coverage_source = str(next(iter(parents)))
            coverage_scope_notes.append(f"Coverage input includes all {len(sorted_coverage_inputs)} compatible tracks in the selected folder.")
        else:
            coverage_scope_notes.append(f"Coverage input selects 1 of {len(sorted_coverage_inputs)} detected tracks; multiple folders/formats require separate source selections.")
        coverage_scope_notes.append("Coverage sample limits: numeric analysis up to 80 tracks, heatmap up to 60, profile plot up to 8. BigWig readers read all stored chromosomes/intervals for each selected track; the 20,000-row interval preview and ranked top-bin table are output previews, not input limits. Normalized profile bins are not a locus-aligned biological contrast.")
    region_signal_table = profile.region_signal_tables[0] if profile.region_signal_tables else None
    sample_time_table = profile.sample_time_tables[0] if profile.sample_time_tables else None
    arm_annotation_table = profile.arm_annotation_tables[0] if profile.arm_annotation_tables else None
    end_motif_table = profile.end_motif_tables[0] if profile.end_motif_tables else None
    loci_table = profile.loci_tables[0] if profile.loci_tables else None
    browser_track_inputs = list(
        dict.fromkeys(
            [
                *([coverage_source] if coverage_source and str(coverage_source).lower().endswith(_BROWSER_TRACK_SUFFIXES) else []),
                *([variant_source] if variant_source and str(variant_source).lower().endswith((".vcf.gz", ".bcf")) else []),
                *sorted_browser_track_inputs[:5],
            ]
        )
    )
    if profile.metadata_override:
        sample_label_config = {
            "labels_table": profile.metadata_override.get("labels_table"),
            "labels_id_col": profile.metadata_override.get("labels_sample_col") or "sample_id",
            "labels_label_col": profile.metadata_override.get("labels_label_col"),
            "label_column_candidates": [profile.metadata_override.get("labels_label_col")] if profile.metadata_override.get("labels_label_col") else [],
            "label_table_candidates": [profile.metadata_override.get("labels_table")] if profile.metadata_override.get("labels_table") else [],
            "label_selection_required": False,
            "label_table_selection_required": False,
            "manual_override": True,
        }
    else:
        sample_label_config = _resolve_metadata_label_config(goal, profile.label_tables, id_col="sample_id", llm_client=llm_client)
    metadata_profile = profile.metadata_profile
    if profile.metadata_override and sample_label_config.get("labels_table") and sample_label_config.get("labels_label_col"):
        metadata_profile = build_metadata_profile_from_selection(
            labels_table=str(sample_label_config["labels_table"]),
            labels_sample_col=str(sample_label_config.get("labels_id_col") or "sample_id"),
            labels_label_col=str(sample_label_config["labels_label_col"]),
            sample_ids=metadata_sample_ids,
        )
        profile.metadata_profile = metadata_profile
    elif profile.label_tables:
        goal_metadata_profile = _metadata_profile_from_config(sample_label_config, sample_ids=metadata_sample_ids)
        if goal_metadata_profile.available and (
            not metadata_profile.available
            or goal_metadata_profile.selected_table != metadata_profile.selected_table
            or goal_metadata_profile.label_col != metadata_profile.label_col
        ):
            metadata_profile = goal_metadata_profile
            profile.metadata_profile = goal_metadata_profile
    slide_label_config = _resolve_metadata_label_config(goal, profile.label_tables, id_col="slide_id", llm_client=llm_client)
    projection_method = _infer_projection_method(goal)
    labels_table = sample_label_config["labels_table"]
    supervised_modeling = "auto" if metadata_profile.supervision_mode == "supervised" and labels_table else "off"
    supervised_backend = metadata_profile.modeling_backend if supervised_modeling == "auto" else "none"

    primary_signal = None
    if profile.blood_candidates:
        primary_candidates = profile.blood_candidates[0].signal_candidates or []
        primary_signal = str(primary_candidates[0]["signal"]).strip().lower() if primary_candidates else None
    standard_cnv_source = cnv_source or (profile.preprocessed_bin_dirs[0] if profile.preprocessed_bin_dirs else None)
    standard_region_source = region_signal_table
    supplied_matrix_source_present = any((cnv_matrix_table, methylation_matrix_table, signal_matrix_table))
    can_bootstrap_standard_cfdna = bool(
        profile.blood_candidates and primary_signal in {"cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs"}
    ) and not raw_sequence_only

    if any((viz_source, frag_source, meth_source, standard_cnv_source, standard_region_source, supplied_matrix_source_present)) or can_bootstrap_standard_cfdna:
        analysis_output_dir = get_analysis_root(dataset_root) / "cfdna" / f"assistant_{_timestamp_token()}"
        analysis_command = [f"python scripts/run_cfdna_analysis_suite.py --output_dir {_friendly_rel(analysis_output_dir)}"]
        if viz_source:
            analysis_command.append(f"--cfdna_features_dir {_friendly_rel(Path(viz_source))}")
        if frag_source:
            analysis_command.append(f"--frag_dir {_friendly_rel(Path(frag_source))}")
        if meth_source:
            analysis_command.append(f"--meth_summary_path {_friendly_rel(Path(meth_source))}")
        if standard_region_source:
            analysis_command.append(f"--region_signal_table {_friendly_rel(Path(standard_region_source))}")
        if standard_cnv_source:
            analysis_command.append(f"--cnv_dir {_friendly_rel(Path(standard_cnv_source))}")
        if cnv_matrix_table:
            analysis_command.append(f"--cnv_matrix_table {_friendly_rel(Path(cnv_matrix_table))}")
        if methylation_matrix_table:
            analysis_command.append(f"--methylation_matrix_table {_friendly_rel(Path(methylation_matrix_table))}")
        if signal_matrix_table:
            analysis_command.append(f"--signal_matrix_table {_friendly_rel(Path(signal_matrix_table))}")
        if labels_table:
            analysis_command.append(f"--labels_table {_friendly_rel(Path(labels_table))}")
            if sample_label_config.get("labels_id_col") and sample_label_config.get("labels_id_col") != "sample_id":
                analysis_command.append(f"--labels_sample_col {sample_label_config['labels_id_col']}")
            if sample_label_config.get("labels_label_col"):
                analysis_command.append(f"--labels_label_col {sample_label_config['labels_label_col']}")
            if supervised_modeling == "auto":
                analysis_command.append("--supervised_modeling auto")
                analysis_command.append(f"--supervised_backend {supervised_backend}")

        tasks.append(
            AssistantTask(
                key="cfdna_analysis",
                title=(
                    "Analyze cfDNA Outputs with Labels"
                    if supervised_modeling == "auto"
                    else "Analyze cfDNA Downstream Outputs"
                ),
                rationale=(
                    "Feature stores or signal-specific cfDNA summaries were detected, so downstream numeric analysis can run without rerunning encoding."
                    if any((viz_source, frag_source, meth_source, standard_cnv_source, standard_region_source, supplied_matrix_source_present))
                    else "Raw blood-biopsy inputs were detected. The assistant can preprocess first, then reuse generated region summaries or CNV-style outputs, and if needed derive standard downstream summaries from cleaned intervals."
                ),
                command_preview=" ".join(analysis_command),
                programmatic_api="liquidbiopsy_agent.analysis.run_cfdna_analysis_suite",
                ready=True,
                missing_inputs=[] if labels_table else ["label table (optional but recommended for grouped summaries)"],
                parameters={
                    "output_dir": str(analysis_output_dir),
                    "cfdna_features_dir": viz_source,
                    "frag_dir": frag_source,
                    "meth_summary_path": meth_source,
                    "cnv_dir": standard_cnv_source,
                    "region_signal_table": standard_region_source,
                    "cnv_matrix_table": cnv_matrix_table,
                    "methylation_matrix_table": methylation_matrix_table,
                    "signal_matrix_table": signal_matrix_table,
                    "labels_table": labels_table,
                    "labels_sample_col": sample_label_config.get("labels_id_col"),
                    "labels_label_col": sample_label_config.get("labels_label_col"),
                    "supervised_modeling": supervised_modeling,
                    "supervised_backend": supervised_backend,
                    "_metadata_profile": asdict(metadata_profile),
                    "_label_resolution": sample_label_config,
                    "_preferred_preprocess_profile": preferred_preprocess_profile,
                },
                notes=[
                    "This task writes CSV/JSON/TXT summaries under analysis/cfdna/ before any report-style interpretation.",
                    *(
                        [
                            f"Metadata-aware mode is `{metadata_profile.supervision_mode}` with backend `{metadata_profile.modeling_backend}`; supervised outputs are exploratory and not diagnostic."
                        ]
                        if metadata_profile.available
                        else ["No reliable metadata label was selected; analysis will emphasize unsupervised QC, outliers, and sample-level summaries."]
                    ),
                    *(
                        ["Several metadata files/columns could be used for grouping; the shell will ask you to confirm the grouping label before execution."]
                        if sample_label_config.get("label_selection_required") or sample_label_config.get("label_table_selection_required")
                        else []
                    ),
                    *(
                        [
                            f"Current grouped summaries will use metadata column `{sample_label_config['labels_label_col']}` from `{Path(labels_table).name}`."
                        ]
                        if labels_table and sample_label_config.get("labels_label_col")
                        else []
                    ),
                    *(
                        ["If compatible preprocessing outputs do not exist yet, the assistant will preprocess first and then continue with region-aware or CNV-oriented standard analysis. If only cleaned intervals are available, it can derive standard summaries through the BED cohort pipeline before analysis."]
                        if can_bootstrap_standard_cfdna and not any((viz_source, frag_source, meth_source, standard_cnv_source, standard_region_source, supplied_matrix_source_present))
                        else []
                    ),
                ],
            )
        )

        plot_output_dir = get_visualisation_root(dataset_root) / "cfdna" / f"assistant_{_timestamp_token()}"
        plot_command = [f"python scripts/run_cfdna_plot_suite.py --output_dir {_friendly_rel(plot_output_dir)}"]
        if viz_source:
            plot_command.append(f"--cfdna_features_dir {_friendly_rel(Path(viz_source))}")
        if frag_source:
            plot_command.append(f"--frag_dir {_friendly_rel(Path(frag_source))}")
        if meth_source:
            plot_command.append(f"--meth_summary_path {_friendly_rel(Path(meth_source))}")
        if standard_region_source:
            plot_command.append(f"--region_signal_table {_friendly_rel(Path(standard_region_source))}")
        if standard_cnv_source:
            plot_command.append(f"--cnv_dir {_friendly_rel(Path(standard_cnv_source))}")
        if cnv_matrix_table:
            plot_command.append(f"--cnv_matrix_table {_friendly_rel(Path(cnv_matrix_table))}")
        if methylation_matrix_table:
            plot_command.append(f"--methylation_matrix_table {_friendly_rel(Path(methylation_matrix_table))}")
        if signal_matrix_table:
            plot_command.append(f"--signal_matrix_table {_friendly_rel(Path(signal_matrix_table))}")
        if labels_table:
            plot_command.append(f"--labels_table {_friendly_rel(Path(labels_table))}")
            if sample_label_config.get("labels_id_col") and sample_label_config.get("labels_id_col") != "sample_id":
                plot_command.append(f"--labels_sample_col {sample_label_config['labels_id_col']}")
            if sample_label_config.get("labels_label_col"):
                plot_command.append(f"--labels_label_col {sample_label_config['labels_label_col']}")
        plot_command.append(f"--projection {projection_method}")

        tasks.append(
            AssistantTask(
                key="cfdna_visualization",
                title="Create cfDNA Plots",
                rationale=(
                    "Existing blood/cfDNA features or signal-specific outputs were detected, so downstream visualisations can run immediately."
                    if any((viz_source, frag_source, meth_source, standard_cnv_source, standard_region_source, supplied_matrix_source_present))
                    else "Raw blood-biopsy inputs were detected. The assistant can preprocess first, then reuse generated region summaries or CNV-style outputs, and if needed derive standard downstream summaries from cleaned intervals."
                ),
                command_preview=" ".join(plot_command),
                programmatic_api="liquidbiopsy_agent.visualization.run_cfdna_plot_suite",
                ready=True,
                missing_inputs=[] if labels_table else ["label table (optional but recommended for supervised colouring)"],
                parameters={
                    "output_dir": str(plot_output_dir),
                    "cfdna_features_dir": viz_source,
                    "frag_dir": frag_source,
                    "meth_summary_path": meth_source,
                    "cnv_dir": standard_cnv_source,
                    "region_signal_table": standard_region_source,
                    "cnv_matrix_table": cnv_matrix_table,
                    "methylation_matrix_table": methylation_matrix_table,
                    "signal_matrix_table": signal_matrix_table,
                    "labels_table": labels_table,
                    "labels_sample_col": sample_label_config.get("labels_id_col"),
                    "labels_label_col": sample_label_config.get("labels_label_col"),
                    "projection": projection_method,
                    "_label_resolution": sample_label_config,
                    "_preferred_preprocess_profile": preferred_preprocess_profile,
                },
                notes=(
                    [
                        *(
                            ["Several metadata files/columns could be used for colouring; the shell will ask you to confirm the colouring label before execution."]
                            if sample_label_config.get("label_selection_required") or sample_label_config.get("label_table_selection_required")
                            else []
                        ),
                        *(
                            [
                                f"Current supervised colouring will use metadata column `{sample_label_config['labels_label_col']}` from `{Path(labels_table).name}`."
                        ]
                        if labels_table and sample_label_config.get("labels_label_col")
                        else []
                    ),
                    f"Current feature-space projection preference is `{projection_method}`; `auto` prefers UMAP, then t-SNE, then PCA fallback.",
                    *(
                        ["If compatible preprocessing outputs do not exist yet, the assistant will preprocess first and then continue with region-aware or CNV-oriented plotting. If only cleaned intervals are available, it can derive standard summaries through the BED cohort pipeline before plotting."]
                        if can_bootstrap_standard_cfdna and not any((viz_source, frag_source, meth_source, standard_cnv_source, standard_region_source, supplied_matrix_source_present))
                        else []
                        ),
                    ]
                ),
            )
        )

    can_bootstrap_raw_signal = bool(profile.blood_candidates) and not raw_sequence_only
    if any((frag_source, cnv_source, coverage_source, region_signal_table, variant_source, end_motif_table, browser_track_inputs)) or can_bootstrap_raw_signal:
        raw_viz_output_dir = get_visualisation_root(dataset_root) / "cfdna_raw" / f"assistant_{_timestamp_token()}"
        raw_viz_command = [f"python scripts/run_cfdna_raw_signal_suite.py --output_dir {_friendly_rel(raw_viz_output_dir)}"]
        if labels_table:
            raw_viz_command.append(f"--labels_table {_friendly_rel(Path(labels_table))}")
            if sample_label_config.get("labels_id_col") and sample_label_config.get("labels_id_col") != "sample_id":
                raw_viz_command.append(f"--labels_sample_col {sample_label_config['labels_id_col']}")
            if sample_label_config.get("labels_label_col"):
                raw_viz_command.append(f"--labels_label_col {sample_label_config['labels_label_col']}")
        if frag_source:
            raw_viz_command.append(f"--frag_dir {_friendly_rel(Path(frag_source))}")
        if cnv_source:
            raw_viz_command.append(f"--cnv_dir {_friendly_rel(Path(cnv_source))}")
        elif coverage_source and coverage_format:
            raw_viz_command.append(f"--coverage_input {_friendly_rel(Path(coverage_source))}")
            raw_viz_command.append(f"--coverage_format {coverage_format}")
        if region_signal_table:
            raw_viz_command.append(f"--region_signal_table {_friendly_rel(Path(region_signal_table))}")
        if variant_source:
            raw_viz_command.append(f"--variant_input {_friendly_rel(Path(variant_source))}")
        if sample_time_table:
            raw_viz_command.append(f"--sample_time_table {_friendly_rel(Path(sample_time_table))}")
        if arm_annotation_table:
            raw_viz_command.append(f"--arm_annotation_table {_friendly_rel(Path(arm_annotation_table))}")
        if end_motif_table:
            raw_viz_command.append(f"--end_motif_table {_friendly_rel(Path(end_motif_table))}")
        if loci_table:
            raw_viz_command.append(f"--loci_table {_friendly_rel(Path(loci_table))}")
        if browser_track_inputs:
            raw_viz_command.extend(
                f"--browser_track_input {_friendly_rel(Path(path_value))}"
                for path_value in browser_track_inputs[:12]
            )
        tasks.append(
            AssistantTask(
                key="cfdna_raw_signal_visualization",
                title="Create cfDNA Raw-Signal Plots",
                rationale=(
                    "Raw or near-raw cfDNA signal inputs were detected, so fragment-size, track-level, region-centered, or VAF plots can run directly."
                    if any((frag_source, cnv_source, coverage_source, region_signal_table, variant_source, end_motif_table, browser_track_inputs))
                    else "Raw blood-biopsy inputs were detected. The assistant can bootstrap required raw-signal tables via preprocessing before plotting."
                ),
                command_preview=" ".join(raw_viz_command),
                programmatic_api="liquidbiopsy_agent.visualization.run_cfdna_raw_signal_suite",
                ready=True,
                missing_inputs=[] if labels_table else ["label table (optional but recommended for grouped overlays)"],
                parameters={
                    "output_dir": str(raw_viz_output_dir),
                    "labels_table": labels_table,
                    "frag_dir": frag_source,
                    "cnv_dir": cnv_source,
                    "coverage_input": coverage_source if cnv_source is None else None,
                    "coverage_format": coverage_format if cnv_source is None else None,
                    "region_signal_table": region_signal_table,
                    "variant_input": variant_source,
                    "sample_time_table": sample_time_table,
                    "arm_annotation_table": arm_annotation_table,
                    "end_motif_table": end_motif_table,
                    "loci_table": loci_table,
                    "browser_track_inputs": browser_track_inputs,
                    "labels_sample_col": sample_label_config.get("labels_id_col"),
                    "labels_label_col": sample_label_config.get("labels_label_col"),
                    "_label_resolution": sample_label_config,
                    "_preferred_preprocess_profile": preferred_preprocess_profile,
                },
                notes=(
                    [
                        *(
                            ["Several metadata files/columns could be used for colouring; the shell will ask you to confirm the colouring label before execution."]
                            if sample_label_config.get("label_selection_required") or sample_label_config.get("label_table_selection_required")
                            else []
                        ),
                        *(
                            [
                                f"Current grouped raw-signal overlays will use metadata column `{sample_label_config['labels_label_col']}` from `{Path(labels_table).name}`."
                            ]
                            if labels_table and sample_label_config.get("labels_label_col")
                            else []
                        ),
                        *(
                            ["If no raw-signal tables exist yet, the assistant will preprocess the raw blood inputs first."]
                            if can_bootstrap_raw_signal and not any((frag_source, cnv_source, coverage_source, region_signal_table, variant_source))
                            else []
                        ),
                    ]
                ),
            )
        )

        tasks[-1].notes.extend(coverage_scope_notes)
        raw_analysis_output_dir = get_analysis_root(dataset_root) / "cfdna_raw" / f"assistant_{_timestamp_token()}"
        raw_analysis_command = [f"python scripts/run_cfdna_raw_signal_analysis_suite.py --output_dir {_friendly_rel(raw_analysis_output_dir)}"]
        if labels_table:
            raw_analysis_command.append(f"--labels_table {_friendly_rel(Path(labels_table))}")
            if sample_label_config.get("labels_id_col") and sample_label_config.get("labels_id_col") != "sample_id":
                raw_analysis_command.append(f"--labels_sample_col {sample_label_config['labels_id_col']}")
            if sample_label_config.get("labels_label_col"):
                raw_analysis_command.append(f"--labels_label_col {sample_label_config['labels_label_col']}")
        if frag_source:
            raw_analysis_command.append(f"--frag_dir {_friendly_rel(Path(frag_source))}")
        if cnv_source:
            raw_analysis_command.append(f"--cnv_dir {_friendly_rel(Path(cnv_source))}")
        elif coverage_source and coverage_format:
            raw_analysis_command.append(f"--coverage_input {_friendly_rel(Path(coverage_source))}")
            raw_analysis_command.append(f"--coverage_format {coverage_format}")
        if region_signal_table:
            raw_analysis_command.append(f"--region_signal_table {_friendly_rel(Path(region_signal_table))}")
        if variant_source:
            raw_analysis_command.append(f"--variant_input {_friendly_rel(Path(variant_source))}")
        if sample_time_table:
            raw_analysis_command.append(f"--sample_time_table {_friendly_rel(Path(sample_time_table))}")
        if arm_annotation_table:
            raw_analysis_command.append(f"--arm_annotation_table {_friendly_rel(Path(arm_annotation_table))}")
        if end_motif_table:
            raw_analysis_command.append(f"--end_motif_table {_friendly_rel(Path(end_motif_table))}")
        if browser_track_inputs:
            raw_analysis_command.extend(
                f"--browser_track_input {_friendly_rel(Path(path_value))}"
                for path_value in browser_track_inputs[:12]
            )
        tasks.append(
            AssistantTask(
                key="cfdna_raw_signal_analysis",
                title="Analyze cfDNA Raw Signals",
                rationale=(
                    "Raw or near-raw cfDNA signal inputs were detected, so numeric summaries can be computed before any model-level analysis."
                    if any((frag_source, cnv_source, coverage_source, region_signal_table, variant_source, end_motif_table, browser_track_inputs))
                    else "Raw blood-biopsy inputs were detected. The assistant can bootstrap required raw-signal tables via preprocessing before numeric summarisation."
                ),
                command_preview=" ".join(raw_analysis_command),
                programmatic_api="liquidbiopsy_agent.analysis.run_cfdna_raw_signal_analysis_suite",
                ready=True,
                missing_inputs=[] if labels_table else ["label table (optional but recommended for grouped raw-signal summaries)"],
                parameters={
                    "output_dir": str(raw_analysis_output_dir),
                    "labels_table": labels_table,
                    "frag_dir": frag_source,
                    "cnv_dir": cnv_source,
                    "coverage_input": coverage_source if cnv_source is None else None,
                    "coverage_format": coverage_format if cnv_source is None else None,
                    "region_signal_table": region_signal_table,
                    "variant_input": variant_source,
                    "sample_time_table": sample_time_table,
                    "arm_annotation_table": arm_annotation_table,
                    "end_motif_table": end_motif_table,
                    "browser_track_inputs": browser_track_inputs,
                    "labels_sample_col": sample_label_config.get("labels_id_col"),
                    "labels_label_col": sample_label_config.get("labels_label_col"),
                    "_label_resolution": sample_label_config,
                    "_preferred_preprocess_profile": preferred_preprocess_profile,
                },
                notes=[
                    *coverage_scope_notes,
                    "This task writes raw-signal numeric summaries under analysis/cfdna_raw/ without touching learned feature stores.",
                    *(
                        ["Several metadata files/columns could be used for grouping; the shell will ask you to confirm the grouping label before execution."]
                        if sample_label_config.get("label_selection_required") or sample_label_config.get("label_table_selection_required")
                        else []
                    ),
                    *(
                        [
                            f"Current grouped raw-signal summaries will use metadata column `{sample_label_config['labels_label_col']}` from `{Path(labels_table).name}`."
                        ]
                        if labels_table and sample_label_config.get("labels_label_col")
                        else []
                    ),
                    *(
                        ["If no raw-signal tables exist yet, the assistant will preprocess the raw blood inputs first."]
                        if can_bootstrap_raw_signal and not any((frag_source, cnv_source, coverage_source, region_signal_table, variant_source))
                        else []
                    ),
                ],
            )
        )

    browser_track_comparison_inputs = _latest_browser_track_comparison_inputs(profile)
    browser_track_focus_requested = _browser_track_focus_requested(goal)
    browser_track_auto_focus = None if browser_track_focus_requested else _default_browser_track_followup_focus(profile)
    browser_track_focus = goal if browser_track_focus_requested else (browser_track_auto_focus or "")
    if browser_track_comparison_inputs and browser_track_focus:
        focus_key = _browser_track_focus_key(browser_track_focus)
        focus_done = _focused_browser_track_followup_completed(profile, focus_key)
        comparison_output_dir = (
            get_analysis_root(dataset_root) / "cfdna_raw_followup" / f"assistant_{_timestamp_token()}_{focus_key[:24]}"
        )
        comparison_command = [
            "python scripts/run_cfdna_browser_track_comparison.py",
            f"--track_summary_csv {_friendly_rel(Path(browser_track_comparison_inputs['track_summary_csv']))}",
            f"--chromosome_summary_csv {_friendly_rel(Path(browser_track_comparison_inputs['chromosome_summary_csv']))}",
            f"--output_dir {_friendly_rel(comparison_output_dir)}",
            f"--focus {json.dumps(browser_track_focus)}",
            f"--focus_key {focus_key}",
        ]
        if browser_track_comparison_inputs.get("representative_density_csv"):
            comparison_command.append(
                f"--representative_density_csv {_friendly_rel(Path(browser_track_comparison_inputs['representative_density_csv']))}"
            )
        tasks.append(
            AssistantTask(
                key="cfdna_browser_track_focused_followup",
                title="Focused cfDNA Browser-Track Follow-up",
                rationale=(
                    "The user asked for a concrete browser-track follow-up, so the assistant should create a focused report from the existing "
                    "track-level, chromosome-level, and representative-density summaries instead of repeating generic review."
                    if browser_track_focus_requested
                    else "The latest browser-track comparison contains specific chromosome and track-level signals, so the next plan should "
                    "turn those findings into a focused follow-up instead of repeating the generic comparison or review."
                ),
                command_preview=" ".join(comparison_command),
                programmatic_api="liquidbiopsy_agent.analysis.run_cfdna_browser_track_comparison",
                ready=not focus_done,
                parameters={
                    "track_summary_csv": browser_track_comparison_inputs["track_summary_csv"],
                    "chromosome_summary_csv": browser_track_comparison_inputs["chromosome_summary_csv"],
                    "representative_density_csv": browser_track_comparison_inputs.get("representative_density_csv"),
                    "output_dir": str(comparison_output_dir),
                    "focus": browser_track_focus,
                    "focus_key": focus_key,
                },
                notes=[
                    f"Focused follow-up key: `{focus_key}`.",
                    (
                        "This task writes a new markdown report with embedded tables and figures for the user-specified question."
                        if browser_track_focus_requested
                        else "This task writes a new markdown report with embedded tables and figures for the result-derived follow-up question."
                    ),
                    *(
                        ["A focused report for this exact question already exists; it will not be rerun unless the question changes."]
                        if focus_done
                        else []
                    ),
                ],
            )
        )
    if browser_track_comparison_inputs:
        comparison_output_dir = get_analysis_root(dataset_root) / "cfdna_raw_followup" / f"assistant_{_timestamp_token()}"
        comparison_command = [
            "python scripts/run_cfdna_browser_track_comparison.py",
            f"--track_summary_csv {_friendly_rel(Path(browser_track_comparison_inputs['track_summary_csv']))}",
            f"--chromosome_summary_csv {_friendly_rel(Path(browser_track_comparison_inputs['chromosome_summary_csv']))}",
            f"--output_dir {_friendly_rel(comparison_output_dir)}",
        ]
        if browser_track_comparison_inputs.get("representative_density_csv"):
            comparison_command.append(
                f"--representative_density_csv {_friendly_rel(Path(browser_track_comparison_inputs['representative_density_csv']))}"
            )
        tasks.append(
            AssistantTask(
                key="cfdna_browser_track_comparison",
                title="Compare cfDNA Browser-Track Distributions",
                rationale=(
                    "First-pass raw-signal browser-track summaries already exist. "
                    "The next useful step is to compare track-level interval burden, chromosome-level density, and representative density profiles instead of repeating the same first-pass plots."
                ),
                command_preview=" ".join(comparison_command),
                programmatic_api="liquidbiopsy_agent.analysis.run_cfdna_browser_track_comparison",
                ready=True,
                parameters={
                    "track_summary_csv": browser_track_comparison_inputs["track_summary_csv"],
                    "chromosome_summary_csv": browser_track_comparison_inputs["chromosome_summary_csv"],
                    "representative_density_csv": browser_track_comparison_inputs.get("representative_density_csv"),
                    "output_dir": str(comparison_output_dir),
                },
                notes=[
                    "This is a second-pass analysis that consumes the generated raw-signal CSV summaries and writes new comparison tables, PNG figures, and a markdown report.",
                    "It is intentionally lightweight and does not reread heavy bigBed tracks.",
                ],
            )
        )

    if _LEGACY_PATHOLOGY_IMAGE_FEATURES_ENABLED and profile.slide_dirs:
        slides_dir = Path(profile.slide_dirs[0])
        output_root = dataset_root / "wsi_embeddings" / "assistant_run"
        tasks.append(
            AssistantTask(
                key="wsi_encoding",
                title="Encode Pathology WSI",
                rationale="Slide files were detected under the dataset, so pathology feature extraction is a plausible next step.",
                command_preview=f"python scripts/encode_wsi_to_slide_embedding.py --output_root {_friendly_rel(output_root)}",
                programmatic_api="liquidbiopsy_agent.multimodal.encode_wsi_dataset",
                ready=True,
                missing_inputs=[],
                parameters={
                    "slides_dir": str(slides_dir),
                    "output_root": str(output_root),
                },
                notes=[
                    "WSI execution is dataset-agnostic at the pipeline level.",
                    "If the default TANGLE checkpoint is biologically mismatched for the cohort, override it explicitly.",
                ],
            )
        )

    if _LEGACY_PATHOLOGY_IMAGE_FEATURES_ENABLED and (profile.slide_feature_dirs or profile.tile_feature_dirs):
        pathology_labels_table = slide_label_config["labels_table"]
        pathology_level = _infer_pathology_visual_level(
            goal,
            has_slide=bool(profile.slide_feature_dirs),
            has_tile=bool(profile.tile_feature_dirs),
        )
        pathology_viz_output_dir = get_visualisation_root(dataset_root) / "pathology" / f"assistant_{_timestamp_token()}"
        pathology_viz_command = [
            f"python scripts/run_pathology_feature_plot_suite.py --output_dir {_friendly_rel(pathology_viz_output_dir)}"
        ]
        if profile.slide_feature_dirs:
            pathology_viz_command.append(f"--slide_features_dir {_friendly_rel(Path(profile.slide_feature_dirs[0]))}")
        if profile.tile_feature_dirs:
            pathology_viz_command.append(f"--tile_features_dir {_friendly_rel(Path(profile.tile_feature_dirs[0]))}")
        pathology_viz_command.append(f"--pathology_level {pathology_level}")
        if pathology_labels_table:
            pathology_viz_command.append(f"--labels_table {_friendly_rel(Path(pathology_labels_table))}")
            if slide_label_config.get("labels_label_col"):
                pathology_viz_command.append(f"--labels_label_col {slide_label_config['labels_label_col']}")
        pathology_viz_command.append(f"--projection {projection_method}")
        tasks.append(
            AssistantTask(
                key="pathology_visualization",
                title="Visualize Pathology Feature Space",
                rationale=(
                    "Pathology feature stores were detected, so slide-level or representative-tile feature spaces can be projected into 2D."
                ),
                command_preview=" ".join(pathology_viz_command),
                programmatic_api="liquidbiopsy_agent.visualization.run_pathology_feature_plot_suite",
                ready=True,
                missing_inputs=[] if pathology_labels_table else ["metadata/labels table (optional but recommended for colouring)"],
                parameters={
                    "output_dir": str(pathology_viz_output_dir),
                    "slide_features_dir": profile.slide_feature_dirs[0] if profile.slide_feature_dirs else None,
                    "tile_features_dir": profile.tile_feature_dirs[0] if profile.tile_feature_dirs else None,
                    "labels_table": pathology_labels_table,
                    "labels_slide_col": slide_label_config.get("labels_id_col"),
                    "labels_label_col": slide_label_config.get("labels_label_col"),
                    "pathology_level": pathology_level,
                    "projection": projection_method,
                    "_label_resolution": slide_label_config,
                },
                notes=[
                    *(
                        ["Several metadata files/columns could be used for colouring; the shell will ask you to confirm the colouring label before execution."]
                        if slide_label_config.get("label_selection_required") or slide_label_config.get("label_table_selection_required")
                        else []
                    ),
                    *(
                        [
                            f"Current colouring will use metadata column `{slide_label_config['labels_label_col']}` from `{Path(pathology_labels_table).name}`."
                        ]
                        if pathology_labels_table and slide_label_config.get("labels_label_col")
                        else []
                    ),
                    *(
                        ["Because tile-level features exist, the default scatter view is tile-focused unless you explicitly ask for slide-level or both."]
                        if pathology_level == "tile" and profile.tile_feature_dirs and profile.slide_feature_dirs
                        else []
                    ),
                    f"Current projection preference is `{projection_method}`; `auto` prefers UMAP, then t-SNE, then PCA fallback.",
                    "Slide-level projections can add an optional binary linear hyperplane when labels are available.",
                    "Tile-level projections use sampled representative tiles as the default scatter granularity, with tile centroids included as a supporting summary view.",
                ],
            )
        )

    if _LEGACY_PATHOLOGY_IMAGE_FEATURES_ENABLED and (profile.cfdna_feature_dirs or profile.blood_feature_dirs) and (profile.slide_feature_dirs or profile.tile_feature_dirs):
        blood_dir = profile.blood_feature_dirs[0] if profile.blood_feature_dirs else profile.cfdna_feature_dirs[0]
        feature_mode = "slide" if profile.slide_feature_dirs else "tile"
        tissue_dir = profile.slide_feature_dirs[0] if profile.slide_feature_dirs else profile.tile_feature_dirs[0]
        paired_label_config = _detect_paired_feature_contrastive_table(profile.label_tables)
        if paired_label_config is not None:
            ready = True
            missing = []
            pairing_mode = "paired"
            feature_label_params = {
                "labels_table": paired_label_config["labels_table"],
                "labels_columns": paired_label_config["labels_columns"],
            }
            feature_notes = [
                "A minimal config will be auto-generated at execution time using the detected paired cross-modal labels table."
            ]
        else:
            blood_label_table = sample_label_config["labels_table"]
            tissue_label_table = slide_label_config["labels_table"]
            ready = bool(
                blood_label_table
                and tissue_label_table
                and sample_label_config.get("labels_label_col")
                and slide_label_config.get("labels_label_col")
            )
            missing = (
                []
                if ready
                else ["either one paired cross-modal labels table, or one blood labels table plus one pathology labels table"]
            )
            pairing_mode = "label_only"
            feature_label_params = {
                "blood_labels_table": blood_label_table,
                "blood_labels_columns": {
                    "blood_sample_id": sample_label_config.get("labels_id_col") or "sample_id",
                    "her2_label": sample_label_config.get("labels_label_col") or "her2_status",
                    "patient_id": "source_sample_id",
                    "split": None,
                },
                "tissue_labels_table": tissue_label_table,
                "tissue_labels_columns": {
                    "slide_id": slide_label_config.get("labels_id_col") or "slide_id",
                    "her2_label": slide_label_config.get("labels_label_col") or "her2_status",
                    "patient_id": "patient_barcode",
                    "split": None,
                },
            }
            feature_notes = []
            if ready:
                feature_notes.append(
                    "A minimal config will be auto-generated at execution time using label-only cross-modal alignment from separate blood and pathology label tables."
                )
            if sample_label_config.get("label_selection_required") or sample_label_config.get("label_table_selection_required"):
                feature_notes.append("The blood-side supervision label still needs confirmation before execution.")
            if slide_label_config.get("label_selection_required") or slide_label_config.get("label_table_selection_required"):
                feature_notes.append("The pathology-side supervision label still needs confirmation before execution.")
        tasks.append(
            AssistantTask(
                key="feature_contrastive",
                title="Train Feature-Level Contrastive Model",
                rationale="Both blood and pathology feature stores are available, so cross-modal alignment is within reach.",
                command_preview=(
                    "python scripts/train_feature_contrastive.py "
                    f"--config {_friendly_rel(dataset_root / 'assistant' / 'generated_configs' / 'feature_contrastive_<timestamp>.yaml')}"
                    if ready
                    else "python scripts/train_feature_contrastive.py --config <generated_or_user_config>"
                ),
                programmatic_api="liquidbiopsy_agent.multimodal.train_feature_contrastive_from_config",
                ready=ready,
                missing_inputs=missing,
                parameters={
                    "dataset_root": str(dataset_root),
                    "feature_mode": feature_mode,
                    "pairing_mode": pairing_mode,
                    "blood_features_dir": blood_dir,
                    "tissue_features_dir": tissue_dir,
                    **feature_label_params,
                },
                notes=feature_notes,
            )
        )

    tasks, _ = _suppress_completed_tasks_unless_rerun(
        profile,
        tasks,
        goal=goal,
    )

    data_state_for_review = build_liquid_biopsy_data_state(profile)
    minimum_gap_task_keys = set(_minimum_contract_gap_task_keys(data_state_for_review))
    actionable_ready_tasks = [
        task
        for task in tasks
        if task.key != "review_results"
        and task.ready
        and (
            task.key not in _MINIMUM_CONTRACT_TASK_KEYS
            or task.key in minimum_gap_task_keys
            or _goal_explicitly_requests_task(goal, task.key)
        )
    ]
    explicit_review_intent = "review_results" in intents or _goal_explicitly_requests_review(goal)
    if review_task is not None and (explicit_review_intent or not actionable_ready_tasks):
        tasks.append(review_task)

    if not tasks:
        tasks.append(
            AssistantTask(
                key="profile_only",
                title="Profile Dataset",
                rationale="No directly executable downstream task could be inferred yet, so profiling and gap identification are the only safe actions.",
                command_preview="No execution task available yet.",
                programmatic_api="liquidbiopsy_agent.agent.assistant.scan_project_profile",
                ready=False,
                missing_inputs=["supported raw data, feature stores, or labels"],
            )
        )

    # Ranking
    recommended_key = _recommend_task_key(profile, tasks, intents, goal=goal, result_insights=result_insights)
    result_notes = _result_planning_notes(result_insights)
    for task in tasks:
        if recommended_key is None:
            task.recommended = False
        else:
            task.recommended = task.key == recommended_key
        if result_notes and task.key == recommended_key:
            task.notes = [*task.notes, *result_notes]
    return tasks


def _apply_feature_book_recommendation(
    profile: ProjectProfile,
    tasks: list[AssistantTask],
    *,
    current_recommended_key: str | None,
    feature_specs: Sequence[Any],
) -> str | None:
    """Use feature contracts only as a conservative tie-breaker.

    The existing planner owns hard workflow order. FeatureBook may replace an
    empty/review-only recommendation when a real executable task required by
    selected liquid-biopsy features is ready.
    """
    if current_recommended_key not in {None, "review_results"}:
        return current_recommended_key
    task_map = {task.key: task for task in tasks}
    for task_key in feature_task_bias(feature_specs):
        task = task_map.get(task_key)
        if task is None or not task.ready:
            continue
        if _workflow_completion_status(profile, task.key) == "complete":
            continue
        return task.key
    return current_recommended_key


_MINIMUM_CONTRACT_TASK_KEYS = {
    "prepare_dataset_archives",
    "cfdna_analysis",
    "cfdna_visualization",
    "cfdna_raw_signal_analysis",
    "cfdna_raw_signal_visualization",
    "review_results",
}


def _minimum_gap_matches_task(task_key: str, missing_outputs: Sequence[str], data_situation: str) -> bool:
    missing_text = " ".join(str(item).lower() for item in missing_outputs)
    situation = str(data_situation or "").lower()
    if task_key == "prepare_dataset_archives":
        return "archive" in situation
    if task_key == "cfdna_analysis":
        return any(
            marker in missing_text
            for marker in ("sample/feature summary", "downstream analysis summary", "numeric summary", "qc summary")
        )
    if task_key == "cfdna_visualization":
        return any(marker in missing_text for marker in ("heatmap", "projection"))
    if task_key == "cfdna_raw_signal_analysis":
        return any(marker in missing_text for marker in ("numeric summary", "vaf summary", "gene/sample summary", "qc summary"))
    if task_key == "cfdna_raw_signal_visualization":
        return any(marker in missing_text for marker in ("visualization", "visualisation", "plot"))
    if task_key == "review_results":
        return any(marker in missing_text for marker in ("review report", "blocker report"))
    return False


def _minimum_contract_gap_task_keys(data_state: dict[str, Any]) -> list[str]:
    keys: list[str] = []
    for gap in data_state.get("minimum_output_gaps") or []:
        if not isinstance(gap, dict):
            continue
        missing = [str(item) for item in gap.get("missing_outputs") or [] if str(item).strip()]
        situation = str(gap.get("data_situation") or "")
        for task_key in gap.get("recommended_task_keys") or []:
            key = str(task_key).strip()
            if not key or key in keys:
                continue
            if _minimum_gap_matches_task(key, missing, situation):
                keys.append(key)
    return keys


def _goal_explicitly_requests_task(goal: str, task_key: str) -> bool:
    intents = set(_goal_intents(goal))
    intent_map = {
        "prepare_dataset_archives": {"archive", "extract"},
        "cfdna_analysis": {"cfdna_analysis"},
        "cfdna_visualization": {"visualization"},
        "cfdna_raw_signal_analysis": {"cfdna_raw_signal_analysis"},
        "cfdna_raw_signal_visualization": {"cfdna_raw_signal_visualization"},
        "review_results": {"review_results"},
    }
    return bool(intents & intent_map.get(task_key, set()))


def _goal_explicitly_requests_review(goal: str) -> bool:
    text = _normalise_goal(goal).lower()
    return any(
        token in text
        for token in (
            "review",
            "interpret",
            "explain",
            "summarise",
            "summarize",
            "final report",
            "integrated report",
            "markdown report",
            "results report",
            "write report",
            "conclusion",
            "conclude",
            "回顾",
            "审阅",
            "解释",
            "总结",
            "结论",
            "报告",
        )
    )


def _goal_excludes_assay_differential_expression(goal: str) -> bool:
    text = _normalise_goal(goal).lower()
    return bool(
        re.search(
            r"\b(?:no|without|exclude|excluding|do not|don't)\s+"
            r"(?:(?:run|perform|execute|include)\s+)?(?:differential expression|de)\b",
            text,
        )
        or re.search(r"(?:不要|不做|不运行|排除|无需).{0,8}差异表达", text)
    )


def _apply_minimum_contract_recommendation(
    profile: ProjectProfile,
    tasks: list[AssistantTask],
    *,
    data_state: dict[str, Any],
    current_recommended_key: str | None,
    goal: str,
) -> str | None:
    """Use the minimum-output contract as a conservative backend tie-breaker."""
    task_map = {task.key: task for task in tasks}
    focused_browser_task = task_map.get("cfdna_browser_track_focused_followup")
    if _browser_track_focus_requested(goal) and focused_browser_task is not None and focused_browser_task.ready:
        return focused_browser_task.key
    browser_compare_task = task_map.get("cfdna_browser_track_comparison")
    if (
        _browser_track_focus_requested(goal)
        and not profile.cfdna_browser_track_comparison_summary_files
        and browser_compare_task is not None
        and browser_compare_task.ready
    ):
        return browser_compare_task.key
    if _goal_explicitly_requests_review(goal) and "review_results" in task_map:
        return "review_results"
    raw_alignment = task_map.get("prepare_raw_sequence_alignment")
    if raw_alignment is not None and _project_has_raw_sequence_only(profile):
        # This deliberately recommends a blocked preparation boundary. FASTQ
        # cannot be routed into interval/matrix analysis before validated
        # alignment or fragment materialisation has produced supported inputs.
        return raw_alignment.key
    repeated_verification_keys = _latest_repeated_verification_task_keys(profile)
    if repeated_verification_keys and not _goal_allows_completed_task_rerun(goal):
        method_advisor = task_map.get("liquid_biopsy_method_advisor")
        if (
            method_advisor is not None
            and method_advisor.ready
            and _workflow_completion_status(profile, "liquid_biopsy_method_advisor") != "complete"
        ):
            return "liquid_biopsy_method_advisor"
    if current_recommended_key in _latest_incomplete_verification_task_keys(profile):
        current_task = task_map.get(current_recommended_key or "")
        if current_task is not None and current_task.ready:
            return current_recommended_key
    if profile.blood_candidates and not profile.preprocessing_summary_files:
        preprocessing_task = task_map.get("blood_preprocessing")
        if preprocessing_task is not None and preprocessing_task.ready:
            return "blood_preprocessing"
    gap_task_keys = _minimum_contract_gap_task_keys(data_state)
    for task_key in gap_task_keys:
        task = task_map.get(task_key)
        if task is None or not task.ready:
            continue
        if _workflow_completion_status(profile, task_key) == "complete":
            continue
        return task_key

    if current_recommended_key and current_recommended_key not in _MINIMUM_CONTRACT_TASK_KEYS:
        return current_recommended_key
    if current_recommended_key and _goal_explicitly_requests_task(goal, current_recommended_key):
        return current_recommended_key
    if current_recommended_key in gap_task_keys:
        return current_recommended_key
    review = task_map.get("review_results")
    if (
        review is not None
        and review.ready
        and _workflow_completion_status(profile, "review_results") != "complete"
    ):
        return "review_results"
    method_advisor = task_map.get("liquid_biopsy_method_advisor")
    if (
        method_advisor is not None
        and method_advisor.ready
        and _workflow_completion_status(profile, "liquid_biopsy_method_advisor") != "complete"
    ):
        return "liquid_biopsy_method_advisor"
    return None


def plan_assistant_tasks(
    profile: ProjectProfile,
    *,
    goal: str = "",
    llm_client: LLMClient | None = None,
) -> AssistantPlan:
    normalised_goal = _normalise_goal(goal)
    tasks = _build_tasks(profile, normalised_goal, llm_client=llm_client)
    if _goal_excludes_assay_differential_expression(normalised_goal):
        tasks = [task for task in tasks if not task.key.startswith("assay_de_")]
    if normalised_goal:
        enriched_tasks: list[AssistantTask] = []
        for task in tasks:
            if _task_depends_on_blood_preprocessing(task):
                params = dict(task.parameters)
                params.setdefault("_goal_hint", normalised_goal)
                task = replace(task, parameters=params)
            enriched_tasks.append(task)
        tasks = enriched_tasks
    tasks, suppressed_completed_task_keys = _suppress_completed_tasks_unless_rerun(
        profile,
        tasks,
        goal=normalised_goal,
    )
    if _goal_explicitly_requests_review(normalised_goal):
        completion_note = "Existing outputs already satisfy this task; it will not be rerun unless explicitly requested."
        tasks = [
            replace(
                task,
                ready=True,
                recommended=True,
                missing_inputs=[],
                notes=[note for note in task.notes if note != completion_note],
            )
            if task.key == "review_results"
            else task
            for task in tasks
        ]
    recommended_key = next((task.key for task in tasks if task.recommended), None)
    feature_specs = select_feature_specs(profile, goal=normalised_goal)
    feature_book = feature_book_summary(feature_specs)
    data_state = build_liquid_biopsy_data_state(profile)
    recommendation_audit: dict[str, Any] = {
        "initial_recommended_task_key": recommended_key,
        "suppressed_completed_task_keys": suppressed_completed_task_keys,
        "minimum_output_gap_task_keys": _minimum_contract_gap_task_keys(data_state),
        "minimum_output_gaps": [
            {
                "data_situation": item.get("data_situation"),
                "missing_outputs": list(item.get("missing_outputs") or []),
                "recommended_task_keys": list(item.get("recommended_task_keys") or []),
            }
            for item in data_state.get("minimum_output_gaps") or []
            if isinstance(item, dict)
        ][:8],
        "adjustments": [],
    }
    adjustments: list[dict[str, Any]] = recommendation_audit["adjustments"]
    improved_recommendation = _apply_minimum_contract_recommendation(
        profile,
        tasks,
        data_state=data_state,
        current_recommended_key=recommended_key,
        goal=normalised_goal,
    )
    if improved_recommendation != recommended_key:
        adjustments.append(
            {
                "source": "minimum_output_contract",
                "from": recommended_key,
                "to": improved_recommendation,
                "reason": "unsatisfied minimum-output gaps or satisfied-contract de-duplication changed the next task",
            }
        )
        recommended_key = improved_recommendation
        for task in tasks:
            task.recommended = bool(recommended_key and task.key == recommended_key)
    improved_recommendation = _apply_feature_book_recommendation(
        profile,
        tasks,
        current_recommended_key=recommended_key,
        feature_specs=feature_specs,
    )
    if improved_recommendation != recommended_key:
        adjustments.append(
            {
                "source": "feature_book",
                "from": recommended_key,
                "to": improved_recommendation,
                "reason": "FeatureBook selected a ready feature-producing task as a conservative tie-breaker",
            }
        )
        recommended_key = improved_recommendation
        for task in tasks:
            task.recommended = bool(recommended_key and task.key == recommended_key)
    final_recommendation = _apply_minimum_contract_recommendation(
        profile,
        tasks,
        data_state=data_state,
        current_recommended_key=recommended_key,
        goal=normalised_goal,
    )
    if final_recommendation != recommended_key:
        adjustments.append(
            {
                "source": "minimum_output_contract_final",
                "from": recommended_key,
                "to": final_recommendation,
                "reason": "minimum-output contract prevented a repeated analysis/visualization recommendation after other tie-breakers",
            }
        )
        recommended_key = final_recommendation
        for task in tasks:
            task.recommended = bool(recommended_key and task.key == recommended_key)
    non_completed_recommendation = (
        recommended_key
        if _goal_explicitly_requests_review(normalised_goal)
        else _drop_completed_recommendation(profile, tasks, recommended_key)
    )
    if non_completed_recommendation != recommended_key:
        adjustments.append(
            {
                "source": "completed_task_guard",
                "from": recommended_key,
                "to": non_completed_recommendation,
                "reason": "existing verified outputs already satisfy the recommended task, so the planner should not rerun it by default",
            }
        )
        recommended_key = non_completed_recommendation
    for task in tasks:
        task.recommended = bool(recommended_key and task.key == recommended_key)
    recommendation_audit["final_recommended_task_key"] = recommended_key
    user_analysis_idea = compile_user_analysis_idea(normalised_goal, profile)
    notes = list(profile.notes)
    notes.extend(data_state_plan_notes(data_state))
    notes.extend(_result_planning_notes(_collect_result_planning_insights(profile)))
    notes.extend(feature_book_plan_notes(feature_specs))
    if user_analysis_idea is not None:
        idea_bits: list[str] = []
        if user_analysis_idea.modalities:
            idea_bits.append("modalities=" + ", ".join(user_analysis_idea.modalities))
        if user_analysis_idea.label_hints:
            idea_bits.append("label hints=" + ", ".join(user_analysis_idea.label_hints))
        if user_analysis_idea.comparison_requested:
            idea_bits.append("group comparison requested")
        if user_analysis_idea.requested_outputs:
            idea_bits.append("requested outputs=" + ", ".join(user_analysis_idea.requested_outputs))
        notes.append(
            "User analysis idea compiled: "
            + ("; ".join(idea_bits) if idea_bits else "general liquid-biopsy follow-up")
            + f" (confidence={user_analysis_idea.confidence})."
        )
    notes.extend(_skill_guided_plan_notes(profile, normalised_goal))
    skills_used = _skill_workflow_matches_for_plan(profile, normalised_goal)
    notes.extend(_skill_workflow_plan_notes(skills_used))
    if llm_client is not None and llm_client.enabled:
        notes.append("LLM is enabled for interactive interpretation, but core task legality remains rule-based.")
    workflow_steps = _build_workflow_steps(profile, tasks, recommended_key=recommended_key)
    return AssistantPlan(
        goal=normalised_goal,
        tasks=tasks,
        recommended_task_key=recommended_key,
        workflow_steps=workflow_steps,
        notes=notes,
        skills_used=skills_used,
        feature_book=feature_book,
        data_state=data_state,
        user_analysis_idea=asdict(user_analysis_idea) if user_analysis_idea is not None else None,
        recommendation_audit=recommendation_audit,
    )


def _skill_workflow_matches_for_plan(profile: ProjectProfile, goal: str) -> list[dict[str, Any]]:
    query = _skill_query_for_profile(profile, goal)
    try:
        workflows = match_skill_workflows(query=query, limit=4)
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for workflow in workflows:
        out.append(
            {
                "skill_id": workflow.skill_id,
                "title": workflow.title,
                "source": workflow.source,
                "workflow_path": str(workflow.path),
                "domains": list(workflow.domains),
                "matched_triggers": _matched_workflow_triggers(workflow.triggers, query),
                "workflow": list(workflow.workflow),
                "required_outputs": list(workflow.required_outputs),
                "quality_checks": list(workflow.quality_checks),
                "task_priorities": list(workflow.task_priorities),
            }
        )
    return out


def _matched_workflow_triggers(triggers: Sequence[str], query: str) -> list[str]:
    query_norm = _normalize_lookup_token(query)
    matched: list[str] = []
    for trigger in triggers:
        terms = [
            term
            for term in _normalize_lookup_token(trigger).split()
            if len(term) > 3 and term not in {"dataset", "detected", "family", "signal", "files"}
        ]
        if any(term in query_norm for term in terms):
            matched.append(str(trigger))
    return matched[:8]


def _skill_workflow_plan_notes(skills_used: list[dict[str, Any]]) -> list[str]:
    if not skills_used:
        return []
    notes = [
        "Executable skill workflows matched this plan: "
        + ", ".join(str(item.get("title") or item.get("skill_id")) for item in skills_used[:4])
        + "."
    ]
    first = skills_used[0]
    required = [str(item) for item in first.get("required_outputs") or [] if str(item).strip()]
    checks = [str(item) for item in first.get("quality_checks") or [] if str(item).strip()]
    if required:
        notes.append("Skill output contract: " + "; ".join(required[:3]) + ".")
    if checks:
        notes.append("Skill quality check: " + checks[0])
    return notes


def _skill_guided_plan_notes(profile: ProjectProfile, goal: str) -> list[str]:
    query = _skill_query_for_profile(profile, goal)
    try:
        context = get_skill_context(query=query, limit=1800, max_docs=4)
    except Exception:
        return []
    if not context.strip():
        return []

    titles = _skill_titles_from_context(context)
    notes: list[str] = []
    if titles:
        notes.append(f"Professional skill context used for planning: {', '.join(titles[:4])}.")
    cue = _skill_planning_cue_from_context(context)
    if cue:
        notes.append(f"Skill-guided planning cue: {cue}")
    notes.append("Skills guide workflow sequencing and QC priorities; generated outputs remain the analysis evidence.")
    return notes


def _skill_query_for_profile(profile: ProjectProfile, goal: str) -> str:
    terms = [
        goal,
        profile.dataset_name,
        "liquid biopsy",
        "cfDNA",
        "workflow planning",
        "quality control",
    ]
    if profile.methylation_matrix_tables or profile.meth_summary_files:
        terms.extend(["methylation", "methylation matrix", "epigenomic"])
    if profile.cnv_matrix_tables or profile.cnv_dirs or profile.preprocessed_bin_dirs:
        terms.extend(["CNV", "copy number", "low-pass WGS"])
    if profile.variant_inputs or profile.matched_normal_variant_inputs:
        terms.extend(["variant", "VAF", "ctDNA"])
    if profile.frag_dirs or profile.coverage_inputs or profile.blood_candidates:
        terms.extend(["fragmentomics", "raw signal", "preprocessing"])
    if profile.label_tables:
        terms.extend(["metadata", "grouped analysis", "batch labels"])
    return " ".join(term for term in terms if term)


def _skill_titles_from_context(context: str) -> list[str]:
    titles: list[str] = []
    for line in context.splitlines():
        if not line.startswith("Skill: "):
            continue
        title = line.removeprefix("Skill: ").split(" [", 1)[0].strip()
        if title and title not in titles:
            titles.append(title)
    return titles


def _skill_planning_cue_from_context(context: str, *, limit: int = 220) -> str:
    keyword_re = re.compile(
        r"\b(qc|quality|before|prefer|inspect|review|preprocess|preprocessing|workflow|methyl|fragment|variant|vaf|cnv|copy[- ]number|metadata|label)\b",
        flags=re.I,
    )
    blocks = [block for block in re.split(r"\n\n(?=Skill: )", context.strip()) if block.strip()]
    blocks.sort(key=lambda block: (0 if "; user]" in block.splitlines()[0].lower() else 1))
    fallback = ""
    for block in blocks:
        for raw_line in block.splitlines():
            line = raw_line.strip()
            if not line or line.startswith(("Skill:", "Domains:")):
                continue
            if line.startswith("Summary:"):
                candidate = line.removeprefix("Summary:").strip()
                if candidate and not fallback:
                    fallback = candidate
                continue
            line = re.sub(r"^[#>\-\*\d\.\s]+", "", line).strip()
            if line.lower().startswith("these notes capture recurring expert preferences"):
                continue
            if len(line) < 28:
                continue
            if keyword_re.search(line):
                return _truncate_note(line, limit=limit)
    return _truncate_note(fallback, limit=limit)


def _truncate_note(text: str, *, limit: int) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip(" ,.;:") + "..."


def _format_profile_lines(profile: ProjectProfile) -> list[str]:
    lines = [
        f"Input path: {_friendly_rel(Path(profile.input_path))}",
        f"Dataset root: {_friendly_rel(Path(profile.dataset_root))}",
        f"Dataset name: {profile.dataset_name}",
        f"Scanned files: {profile.scanned_file_count}{' (limit reached)' if profile.scan_file_limit_reached else ''}",
        f"Blood raw candidates: {len(profile.blood_candidates)}",
        f"cfDNA feature stores: {len(profile.cfdna_feature_dirs)}",
        f"Blood feature stores: {len(profile.blood_feature_dirs)}",
        f"Fragmentomics dirs: {len(profile.frag_dirs)}",
        f"Methylation summary files: {len(profile.meth_summary_files)}",
        f"CNV dirs: {len(profile.cnv_dirs)}",
        f"Supplied CNV matrices: {len(profile.cnv_matrix_tables)}",
        f"Supplied methylation matrices: {len(profile.methylation_matrix_tables)}",
        f"Supplied signal matrices: {len(profile.signal_matrix_tables)}",
        f"Coverage inputs: {len(profile.coverage_inputs)}",
        f"Variant inputs: {len(profile.variant_inputs)}",
        f"Region signal tables: {len(profile.region_signal_tables)}",
        f"Sample-time tables: {len(profile.sample_time_tables)}",
        f"Arm annotation tables: {len(profile.arm_annotation_tables)}",
        f"End-motif tables: {len(profile.end_motif_tables)}",
        f"Loci tables: {len(profile.loci_tables)}",
        f"Browser-track inputs: {len(profile.browser_track_inputs)}",
        f"Label tables: {len(profile.label_tables)}",
        f"Metadata profile: {profile.metadata_profile.supervision_mode}"
        + (
            f" ({Path(profile.metadata_profile.selected_table or '').name}:{profile.metadata_profile.label_col}, "
            f"coverage={profile.metadata_profile.coverage:.2f}, backend={profile.metadata_profile.modeling_backend})"
            if profile.metadata_profile.available
            else ""
        ),
        f"Compressed dataset archives: {len(profile.compressed_archives)}",
        f"Archive manifest files: {len(profile.archive_manifest_files)}",
        f"Manifest-supported archive files: {int(profile.compressed_archive_inventory.get('supported_file_count') or 0)}",
        f"Cohort runs: {len(profile.cohort_run_dirs)}",
        f"Reports: {len(profile.report_files)}",
        f"Assistant markdown reports: {len(profile.assistant_report_files)}",
        f"Assistant reviews: {len(profile.assistant_review_files)}",
        f"Preprocessing summaries: {len(profile.preprocessing_summary_files)}",
        f"cfDNA analysis summaries: {len(profile.cfdna_analysis_summary_files)}",
        f"cfDNA raw-signal analysis summaries: {len(profile.cfdna_raw_signal_analysis_summary_files)}",
        f"Visualisation summaries: {len(profile.visualization_summary_files)}",
        f"cfDNA raw-signal summaries: {len(profile.cfdna_raw_signal_summary_files)}",
        f"cfDNA browser-track comparison summaries: {len(profile.cfdna_browser_track_comparison_summary_files)}",
        f"Method advice reports: {len(profile.method_advice_files)}",
    ]
    if profile.blood_candidates:
        primary = profile.blood_candidates[0]
        lines.append(
            "Primary blood candidate: "
            + f"{_friendly_rel(Path(primary.input_path))} -> "
            + (primary.signal_candidates[0]["signal"] if primary.signal_candidates else "unknown")
        )
    if profile.compressed_archive_inventory.get("supported_examples"):
        examples = [Path(str(value)).name for value in profile.compressed_archive_inventory["supported_examples"][:4]]
        lines.append("Archive manifest examples: " + ", ".join(examples))
    if profile.notes:
        lines.append("Profile notes:")
        lines.extend(f"  - {note}" for note in profile.notes)
    return lines


def _format_plan_lines(plan: AssistantPlan) -> list[str]:
    lines = []
    if plan.goal:
        lines.append(f"Goal: {plan.goal}")
    workflow_status_by_key = {step.task_key: step.status for step in plan.workflow_steps}
    if plan.workflow_steps:
        lines.append("Workflow:")
        for step in plan.workflow_steps:
            lines.append(f"  {step.index}. {step.title} [{step.status}]")
            lines.append(f"     output: {step.expected_output}")
            if step.missing_inputs:
                lines.append(f"     missing: {', '.join(step.missing_inputs)}")
        lines.append("Tasks:")
    for idx, task in enumerate(plan.tasks, start=1):
        marker = "*" if task.recommended else " "
        if task.ready:
            ready = "ready"
        elif workflow_status_by_key.get(task.key) == "complete":
            ready = "complete"
        else:
            ready = "needs input"
        lines.append(f"{marker} [{idx}] {task.title} ({task.key}) - {ready}")
        lines.append(f"    rationale: {task.rationale}")
        lines.append(f"    api: {task.programmatic_api}")
        lines.append(f"    command: {task.command_preview}")
        if task.missing_inputs:
            lines.append(f"    missing: {', '.join(task.missing_inputs)}")
        if task.notes:
            for note in task.notes:
                lines.append(f"    note: {note}")
    if plan.notes:
        lines.append("Plan notes:")
        lines.extend(f"  - {note}" for note in plan.notes)
    return lines


def _find_task(plan: AssistantPlan, selector: str | None) -> AssistantTask | None:
    if not plan.tasks:
        return None
    if not selector:
        return next((task for task in plan.tasks if task.recommended and task.ready), None) or next(
            (task for task in plan.tasks if task.ready),
            None,
        )
    text = str(selector).strip().lower()
    if text.isdigit():
        idx = int(text) - 1
        if 0 <= idx < len(plan.tasks):
            return plan.tasks[idx]
    for task in plan.tasks:
        if task.key == text:
            return task
    return None


def _task_depends_on_blood_preprocessing(task: AssistantTask) -> bool:
    return task.key in {
        "blood_encoding",
        "cfdna_analysis",
        "cfdna_visualization",
        "cfdna_raw_signal_visualization",
        "cfdna_raw_signal_analysis",
    }


def _task_has_direct_execution_inputs(task: AssistantTask) -> bool:
    params = task.parameters
    if task.key == "blood_encoding":
        return bool(params.get("input_path") and params.get("encoding_plan"))
    if task.key in {"cfdna_analysis", "cfdna_visualization"}:
        return any(
            params.get(key)
            for key in (
                "cfdna_features_dir",
                "frag_dir",
                "meth_summary_path",
                "cnv_dir",
                "region_signal_table",
                "cnv_matrix_table",
                "methylation_matrix_table",
                "signal_matrix_table",
            )
        )
    if task.key in {"cfdna_raw_signal_visualization", "cfdna_raw_signal_analysis"}:
        return any(
            params.get(key)
            for key in (
                "frag_dir",
                "cnv_dir",
                "coverage_input",
                "region_signal_table",
                "variant_input",
                "end_motif_table",
                "browser_track_inputs",
                "interval_inputs",
            )
        )
    return True


def _classify_execution_failure(task: AssistantTask, exc: Exception) -> dict[str, Any]:
    message = str(exc).strip()
    lowered = message.lower()
    exc_type = type(exc).__name__
    category = "unknown"
    retryable = False
    http_status = getattr(exc, "status_code", None)
    if type(http_status) is not int:
        http_status = getattr(getattr(exc, "response", None), "status_code", None)
    if exc_type in {"PreprocessingCancelled", "TaskCancelled"} or "cancelled by user" in lowered or "canceled by user" in lowered:
        category = "cancelled"
        retryable = False
    elif "fasta path is required" in lowered:
        category = "missing_fasta"
        retryable = True
    elif isinstance(exc, (PermissionError,)) or "permission denied" in lowered:
        category = "permission_denied"
        retryable = False
    elif ("api key" in lowered or "authentication" in lowered or "unauthorized" in lowered
          or re.search(r"\b(?:http(?:error|\s+error)?|status(?:[_ -]*code)?)[\s:=]+(?:401|403)\b", lowered)
          or (type(http_status) is int and http_status in {401, 403})):
        category = "auth"
        retryable = False
    elif isinstance(exc, (ModuleNotFoundError, ImportError)) or "no module named" in lowered:
        category = "missing_dependency"
        retryable = False
    elif "cuda" in lowered and ("not available" in lowered or "out of memory" in lowered):
        category = "device_unavailable"
        retryable = True
    elif "mps" in lowered and ("not available" in lowered or "out of memory" in lowered or "unsupported" in lowered):
        category = "device_unavailable"
        retryable = True
    elif isinstance(exc, TimeoutError) or "timed out" in lowered or "connection reset" in lowered or "temporarily unavailable" in lowered:
        category = "transient_runtime"
        retryable = True
    elif ("label" in lowered or "labels" in lowered) and ("required" in lowered or "missing" in lowered or "not found" in lowered):
        category = "missing_labels"
        retryable = True
    elif "config" in lowered and ("missing" in lowered or "not found" in lowered):
        category = "missing_config"
        retryable = True
    elif isinstance(exc, FileNotFoundError) or "no such file" in lowered or "does not exist" in lowered:
        category = "missing_path"
        retryable = True
    elif "not ready" in lowered or "missing:" in lowered:
        category = "stale_plan"
        retryable = True
    elif "unsupported" in lowered or "mismatch" in lowered or "incompatible" in lowered:
        category = "invalid_configuration"
        retryable = True
    elif isinstance(exc, ValueError):
        category = "value_error"
        retryable = True
    failure = {
        "task_key": task.key,
        "exception_type": exc_type,
        "message": message,
        "category": category,
        "retryable": retryable,
    }
    if category == "auth" and type(http_status) is int and http_status in {401, 403}:
        failure["http_status"] = http_status
    # Worker errors may include paths and tracebacks. Only a closed diagnostic
    # can override their broad category; the original message stays local.
    from .privacy import execution_failure_diagnostic
    diagnostic = execution_failure_diagnostic(failure)
    if diagnostic.get("code") in {"lcms_sample_identity_mismatch", "lcms_output_structure_mismatch"}:
        failure.update(category="output_integrity", retryable=False,
                       diagnostic_code=diagnostic["code"])
    return failure


def _llm_choose_recovery_action(
    *,
    task: AssistantTask,
    profile: ProjectProfile | None,
    llm_client: LLMClient | None,
    failure: dict[str, Any],
    candidates: list[dict[str, Any]],
    goal: str,
    recovery_history: list[dict[str, Any]] | None = None,
) -> str | None:
    if llm_client is None or not llm_client.enabled or len(candidates) <= 1:
        return None
    prompt = (
        "You are selecting a single safe automatic recovery action after a workflow execution failure. "
        "Choose only from the candidate action keys below. "
        "Return JSON only with keys: action_key, reason. "
        "Do not invent new actions. "
        "Prefer the most conservative action that can likely recover without user input.\n"
        f"Goal: {goal}\n"
        f"Task: {task.key}\n"
        f"Failure: {json.dumps(failure, ensure_ascii=False, default=str)}\n"
        f"Candidates: {json.dumps(candidates, ensure_ascii=False, default=str)}\n"
        f"Recent recovery history: {json.dumps((recovery_history or [])[-8:], ensure_ascii=False, default=str)}\n"
        f"Profile dataset root: {None if profile is None else profile.dataset_root}"
    )
    parsed = safe_parse_json(llm_client.complete(summary_prompt(
        "Choose one conservative recovery action from candidates. Return JSON action_key and reason. Do not infer the content of withheld logs; if evidence is insufficient request local review.",
        context={"task_key": task.key, "failure": failure, "candidates": candidates}, message=goal)))
    if not isinstance(parsed, dict):
        return None
    action_key = str(parsed.get("action_key") or "").strip()
    if action_key and any(item.get("key") == action_key for item in candidates):
        return action_key
    return None


def _rebuild_blood_encoding_task(
    task: AssistantTask,
    profile: ProjectProfile | None,
    *,
    llm_client: LLMClient | None = None,
) -> AssistantTask:
    params = dict(task.parameters)
    input_path = str(params.get("input_path") or "").strip()
    existing_plan = dict(params.get("encoding_plan") or {})
    fasta_hint = str(existing_plan.get("fasta_path") or "").strip()
    if not fasta_hint and profile and len(profile.genome_fastas) == 1:
        fasta_hint = profile.genome_fastas[0]
    detected = detect_blood_input_profile(input_path, fasta_path=fasta_hint or None)
    rebuilt_plan = recommend_encoding_plan(detected)
    preference_text = str(existing_plan.get("user_preference") or "").strip()
    if preference_text:
        rebuilt_plan = apply_user_preference(
            detected,
            rebuilt_plan,
            preference_text,
            llm_client=llm_client,
        )
    else:
        if existing_plan.get("device"):
            rebuilt_plan.device = str(existing_plan["device"])
        if "allow_model_download" in existing_plan:
            rebuilt_plan.allow_model_download = bool(existing_plan["allow_model_download"])
        if existing_plan.get("peak_mode") and rebuilt_plan.peak_mode is not None:
            rebuilt_plan.peak_mode = str(existing_plan["peak_mode"])
    if existing_plan.get("output_dir"):
        rebuilt_plan.output_dir = str(existing_plan["output_dir"])
    rebuilt = asdict(rebuilt_plan)
    if fasta_hint and not rebuilt.get("fasta_path"):
        rebuilt["fasta_path"] = fasta_hint
    params["encoding_plan"] = rebuilt
    notes = list(task.notes) + ["Auto-recovery rebuilt the blood encoding plan from the current input path."]
    return replace(task, parameters=params, notes=notes)


def _candidate_recovery_actions(
    *,
    task: AssistantTask,
    profile: ProjectProfile | None,
    failure: dict[str, Any],
    goal: str,
    recovery_history: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    category = str(failure.get("category") or "")
    label_injection_tasks = {
        "cfdna_analysis",
        "cfdna_visualization",
        "cfdna_raw_signal_analysis",
        "cfdna_raw_signal_visualization",
        "feature_contrastive",
    }
    device_fallback_tasks = {"blood_encoding"}
    if category == "missing_fasta":
        fasta_candidates: list[str] = []
        if task.key == "blood_encoding":
            plan_payload = dict(task.parameters.get("encoding_plan") or {})
            if str(plan_payload.get("signal") or "").strip().lower() in {"cfchip_seq", "cfmedip_seq", "medip_seq"}:
                pass
        if profile and profile.genome_fastas:
            fasta_candidates.extend(profile.genome_fastas[:2])
        unique_fastas = []
        for path in fasta_candidates:
            if path not in unique_fastas:
                unique_fastas.append(path)
        if len(unique_fastas) == 1:
            actions.append(
                {
                    "key": "inject_profile_fasta",
                    "description": f"Use discovered FASTA: {unique_fastas[0]}",
                    "safe_auto": True,
                    "fasta_path": unique_fastas[0],
                }
            )
    if category == "missing_labels" and task.key in label_injection_tasks and profile and len(profile.label_tables) == 1:
        actions.append(
            {
                "key": "inject_profile_labels",
                "description": f"Use the only detected label table: {profile.label_tables[0]}",
                "safe_auto": True,
                "labels_table": profile.label_tables[0],
            }
        )
    if category == "device_unavailable" and task.key in device_fallback_tasks:
        actions.append(
            {
                "key": "fallback_device_cpu",
                "description": "Retry with device=cpu.",
                "safe_auto": True,
            }
        )
    if task.key == "cohort_pipeline" and category in {"missing_config", "missing_path"} and profile and profile.repo_config_candidates:
        actions.append(
            {
                "key": "inject_repo_config",
                "description": f"Use repo config: {profile.repo_config_candidates[0]}",
                "safe_auto": True,
                "config_path": profile.repo_config_candidates[0],
            }
        )
    if category in {"missing_path", "stale_plan", "value_error"} and profile is not None:
        actions.append(
            {
                "key": "rescan_and_replan",
                "description": "Rescan the dataset and rebuild the same assistant task from current project state.",
                "safe_auto": True,
            }
        )
    if task.key == "blood_encoding" and category in {"invalid_configuration", "value_error", "missing_path"}:
        actions.append(
            {
                "key": "rebuild_blood_plan",
                "description": "Redetect the blood input and rebuild the encoding plan while preserving compatible preferences.",
                "safe_auto": True,
            }
        )
    blocked = _recent_failed_action_keys(
        recovery_history,
        task_key=task.key,
        category=category,
    )
    if blocked:
        actions = [item for item in actions if str(item.get("key") or "") not in blocked] or actions
    return actions


def _apply_recovery_action(
    *,
    task: AssistantTask,
    profile: ProjectProfile | None,
    action_key: str,
    action_payload: dict[str, Any],
    llm_client: LLMClient | None,
    goal: str,
) -> tuple[AssistantTask, ProjectProfile | None, dict[str, Any]]:
    if action_key == "inject_profile_fasta":
        params = dict(task.parameters)
        if task.key == "blood_encoding":
            plan_payload = dict(params.get("encoding_plan") or {})
            plan_payload["fasta_path"] = action_payload["fasta_path"]
            params["encoding_plan"] = plan_payload
        elif "fasta_path" in params:
            params["fasta_path"] = action_payload["fasta_path"]
        task = replace(
            task,
            parameters=params,
            notes=list(task.notes) + [f"Auto-recovery injected FASTA path: {action_payload['fasta_path']}"],
        )
        return task, profile, {"action": action_key, "fasta_path": action_payload["fasta_path"]}
    if action_key == "inject_profile_labels":
        params = dict(task.parameters)
        params["labels_table"] = action_payload["labels_table"]
        task = replace(
            task,
            parameters=params,
            notes=list(task.notes) + [f"Auto-recovery injected labels table: {action_payload['labels_table']}"],
        )
        return task, profile, {"action": action_key, "labels_table": action_payload["labels_table"]}
    if action_key == "inject_repo_config":
        params = dict(task.parameters)
        params["config_path"] = action_payload["config_path"]
        task = replace(
            task,
            parameters=params,
            notes=list(task.notes) + [f"Auto-recovery injected repo config: {action_payload['config_path']}"],
        )
        return task, profile, {"action": action_key, "config_path": action_payload["config_path"]}
    if action_key == "fallback_device_cpu":
        params = dict(task.parameters)
        if task.key == "blood_encoding":
            plan_payload = dict(params.get("encoding_plan") or {})
            plan_payload["device"] = "cpu"
            params["encoding_plan"] = plan_payload
        else:
            params["device"] = "cpu"
            if task.key == "feature_contrastive":
                config_path = params.get("config_path")
                if config_path and Path(str(config_path)).exists():
                    cfg = yaml.safe_load(Path(str(config_path)).read_text(encoding="utf-8")) or {}
                    train_cfg = dict(cfg.get("train") or {})
                    train_cfg["device"] = "cpu"
                    cfg["train"] = train_cfg
                    Path(str(config_path)).write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        task = replace(
            task,
            parameters=params,
            notes=list(task.notes) + ["Auto-recovery retried with device=cpu."],
        )
        return task, profile, {"action": action_key, "device": "cpu"}
    if action_key == "rescan_and_replan":
        if profile is None:
            raise ValueError("Profile is required for rescan_and_replan.")
        refreshed = scan_project_profile(profile.input_path)
        replanned = plan_assistant_tasks(refreshed, goal=goal, llm_client=llm_client)
        replacement = _find_task(replanned, task.key)
        if replacement is None:
            raise ValueError(f"Task '{task.key}' disappeared after replanning.")
        replacement = replace(
            replacement,
            notes=list(replacement.notes) + ["Auto-recovery rescanned the dataset and rebuilt this task from the refreshed project profile."],
        )
        return replacement, refreshed, {"action": action_key}
    if action_key == "rebuild_blood_plan":
        rebuilt = _rebuild_blood_encoding_task(task, profile, llm_client=llm_client)
        return rebuilt, profile, {"action": action_key}
    if action_key == "regenerate_feature_contrastive_config":
        params = dict(task.parameters)
        params.pop("config_path", None)
        task = replace(
            task,
            parameters=params,
            notes=list(task.notes) + ["Auto-recovery dropped the stale contrastive config path so it can be regenerated."],
        )
        return task, profile, {"action": action_key}
    raise ValueError(f"Unsupported recovery action: {action_key}")


def _safe_rollback_name(value: str) -> str:
    compact = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "").strip())
    return compact.strip("._")[:80] or "output"


def _path_is_under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except Exception:
        return False


def _task_output_roots_for_checkpoint(task: AssistantTask, profile: ProjectProfile | None) -> list[Path]:
    roots: list[Path] = []

    def add(value: Any) -> None:
        if value is None:
            return
        text = str(value).strip()
        if not text:
            return
        try:
            roots.append(Path(text).expanduser())
        except Exception:
            return

    add(task.parameters.get("output_dir"))
    add(task.parameters.get("output_root"))
    encoding_plan = task.parameters.get("encoding_plan")
    if isinstance(encoding_plan, dict):
        add(encoding_plan.get("output_dir"))
    if task.key == "cohort_pipeline":
        add(task.parameters.get("output_dir"))

    dataset_root = Path(profile.dataset_root).expanduser().resolve() if profile is not None else None
    out: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        candidate = root if root.is_absolute() else (Path.cwd() / root)
        try:
            resolved = candidate.resolve()
        except Exception:
            resolved = candidate
        if dataset_root is not None and not _path_is_under(resolved, dataset_root):
            continue
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        out.append(resolved)
    return out


def _checkpoint_task_outputs(task: AssistantTask, profile: ProjectProfile | None) -> list[dict[str, Any]]:
    snapshots: list[dict[str, Any]] = []
    for root in _task_output_roots_for_checkpoint(task, profile):
        existed = root.exists()
        item: dict[str, Any] = {
            "root": str(root),
            "existed": existed,
            "is_dir": root.is_dir() if existed else False,
            "children": [],
        }
        if existed and root.is_dir():
            try:
                item["children"] = sorted(child.name for child in root.iterdir())
            except Exception:
                item["children"] = []
        snapshots.append(item)
    return snapshots


def _unique_rollback_target(rollback_dir: Path, name: str) -> Path:
    base = rollback_dir / _safe_rollback_name(name)
    candidate = base
    suffix = 2
    while candidate.exists():
        candidate = rollback_dir / f"{base.name}_{suffix}"
        suffix += 1
    return candidate


def _rollback_failed_task_outputs(
    *,
    task: AssistantTask,
    profile: ProjectProfile | None,
    snapshots: list[dict[str, Any]],
    failure: dict[str, Any],
) -> dict[str, Any] | None:
    if profile is None or not snapshots:
        return None
    dataset_root = Path(profile.dataset_root).expanduser().resolve()
    rollback_dir = dataset_root / "assistant" / "rollback" / f"{_timestamp_token()}_{_safe_rollback_name(task.key)}"
    moved: list[dict[str, str]] = []
    inspected: list[dict[str, Any]] = []

    for snapshot in snapshots:
        root = Path(str(snapshot.get("root") or "")).expanduser()
        if not root:
            continue
        try:
            root = root.resolve()
        except Exception:
            pass
        if not _path_is_under(root, dataset_root):
            inspected.append({"root": str(root), "action": "skipped_outside_dataset"})
            continue
        if not root.exists():
            inspected.append({"root": str(root), "action": "missing_after_failure"})
            continue
        existed = bool(snapshot.get("existed"))
        if not existed:
            rollback_dir.mkdir(parents=True, exist_ok=True)
            target = _unique_rollback_target(rollback_dir, root.name)
            shutil.move(str(root), str(target))
            moved.append({"from": str(root), "to": str(target), "reason": "root_created_by_failed_attempt"})
            continue
        if root.is_dir():
            before = {str(name) for name in snapshot.get("children") or []}
            try:
                current_children = sorted(root.iterdir(), key=lambda item: item.name)
            except Exception:
                current_children = []
            new_children = [child for child in current_children if child.name not in before]
            if not new_children:
                inspected.append({"root": str(root), "action": "no_new_direct_children"})
                continue
            rollback_dir.mkdir(parents=True, exist_ok=True)
            parent_dir = rollback_dir / _safe_rollback_name(root.name)
            parent_dir.mkdir(parents=True, exist_ok=True)
            for child in new_children:
                target = _unique_rollback_target(parent_dir, child.name)
                shutil.move(str(child), str(target))
                moved.append({"from": str(child), "to": str(target), "reason": "child_created_by_failed_attempt"})
            continue
        inspected.append({"root": str(root), "action": "preexisting_file_not_moved"})

    if not moved:
        return None
    manifest = {
        "task_key": task.key,
        "task_title": task.title,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "dataset_root": str(dataset_root),
        "failure": {
            "category": failure.get("category"),
            "message": failure.get("message"),
        },
        "moved": moved,
        "inspected": inspected,
    }
    manifest_path = rollback_dir / "rollback_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return {
        "action": "rollback_partial_outputs",
        "rollback_dir": str(rollback_dir),
        "manifest": str(manifest_path),
        "moved_count": len(moved),
        "moved": moved,
    }


def _preprocessed_input_from_summary(summary: dict[str, Any]) -> tuple[str | None, str | None]:
    output_dir = summary.get("output_dir")
    signal = str(summary.get("signal") or "").strip().lower()
    if not output_dir:
        return None, None
    root = Path(str(output_dir))
    if signal in {"cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs"}:
        intervals = root / "intervals"
        if intervals.exists():
            return str(intervals), "bed.gz"
    if signal in {"ctdna_variant", "variant"}:
        variants = root / "variants"
        if variants.exists():
            return str(variants), "csv"
    return None, None


def _apply_preprocessing_to_encoding_task(task: AssistantTask, summary: dict[str, Any]) -> AssistantTask:
    input_path, input_format = _preprocessed_input_from_summary(summary)
    if input_path is None or input_format is None:
        return task
    params = dict(task.parameters)
    existing_plan_payload = dict(params["encoding_plan"])
    plan_payload = dict(existing_plan_payload)
    try:
        preprocessed_profile = detect_blood_input_profile(input_path)
    except Exception:
        preprocessed_profile = None
    if preprocessed_profile is not None:
        preprocessed_profile = _profile_with_signal_hint(
            preprocessed_profile,
            str(summary.get("signal") or plan_payload.get("signal") or ""),
        )
        plan_payload = asdict(recommend_encoding_plan(preprocessed_profile))
        existing_encoder = str(existing_plan_payload.get("encoder") or "").strip().lower()
        feasible_encoders = {str(item).strip().lower() for item in plan_payload.get("feasible_encoders") or []}
        if existing_encoder and existing_encoder in feasible_encoders:
            plan_payload["encoder"] = existing_encoder
        for passthrough_key in ("device", "allow_model_download", "output_dir", "user_preference"):
            if passthrough_key in existing_plan_payload:
                plan_payload[passthrough_key] = existing_plan_payload[passthrough_key]
        if existing_plan_payload.get("peak_mode") and plan_payload.get("peak_mode") is not None:
            plan_payload["peak_mode"] = existing_plan_payload["peak_mode"]
        if existing_plan_payload.get("fasta_path") and not plan_payload.get("fasta_path"):
            plan_payload["fasta_path"] = existing_plan_payload["fasta_path"]
    else:
        plan_payload["input_format"] = input_format
        if input_format != "cram":
            plan_payload["fasta_path"] = None
    params["input_path"] = input_path
    params["encoding_plan"] = plan_payload
    notes = list(task.notes) + ["Auto-ran blood preprocessing before encoding and switched the encoder input to the preprocessed outputs."]
    return replace(task, parameters=params, notes=notes)


def _apply_preprocessing_to_raw_task(task: AssistantTask, summary: dict[str, Any]) -> AssistantTask:
    output_dir = Path(str(summary.get("output_dir") or ""))
    signal = str(summary.get("signal") or "").strip().lower()
    params = dict(task.parameters)
    notes = list(task.notes)
    if signal in {"cfchip_seq", "cfmedip_seq", "medip_seq"}:
        region_signal = summary.get("region_signal_long_csv")
        if region_signal and not params.get("region_signal_table"):
            params["region_signal_table"] = region_signal
            notes.append("Auto-ran preprocessing first and reused the generated region-signal table.")
    elif signal in {"lpwgs", "ulpwgs"}:
        corrected_dir = output_dir / "corrected_bins"
        bin_dir = output_dir / "bins"
        chosen_dir = corrected_dir if corrected_dir.exists() else bin_dir if bin_dir.exists() else None
        if chosen_dir is not None and not params.get("cnv_dir") and not params.get("coverage_input"):
            params["coverage_input"] = str(chosen_dir)
            params["coverage_format"] = "bin_csv"
            notes.append("Auto-ran preprocessing first and reused the generated LPWGS bin-level CSV signals.")
    elif signal in {"ctdna_variant", "variant"}:
        variants_dir = output_dir / "variants"
        if variants_dir.exists() and not params.get("variant_input"):
            params["variant_input"] = str(variants_dir)
            notes.append("Auto-ran preprocessing first and reused the generated preprocessed variant tables.")
    updated = replace(task, parameters=params, notes=notes)
    if not _task_has_direct_execution_inputs(updated) and (output_dir / "intervals").is_dir():
        params["interval_inputs"] = str(output_dir / "intervals")
        notes.append("Use cleaned BED coordinates for interval-level QC; do not assume interval widths are fragment lengths.")
        updated = replace(task, parameters=params, notes=notes)
    return updated


def _apply_preprocessing_to_standard_cfdna_task(task: AssistantTask, summary: dict[str, Any]) -> AssistantTask:
    output_dir = Path(str(summary.get("output_dir") or ""))
    signal = str(summary.get("signal") or "").strip().lower()
    params = dict(task.parameters)
    notes = list(task.notes)
    if signal in {"cfchip_seq", "cfmedip_seq", "medip_seq"}:
        region_signal = summary.get("region_signal_matrix_csv") or summary.get("region_signal_long_csv")
        if region_signal and not params.get("region_signal_table"):
            params["region_signal_table"] = str(region_signal)
            notes.append("Auto-ran preprocessing first and reused the generated epigenomic region-signal table for standard cfDNA analysis/visualisation.")
    if signal in {"lpwgs", "ulpwgs"}:
        corrected_dir = output_dir / "corrected_bins"
        bin_dir = output_dir / "bins"
        chosen_dir = corrected_dir if corrected_dir.exists() else bin_dir if bin_dir.exists() else None
        if chosen_dir is not None and not params.get("cnv_dir"):
            params["cnv_dir"] = str(chosen_dir)
            notes.append("Auto-ran preprocessing first and reused the generated LPWGS bin-level summaries for CNV analysis/visualisation.")
        arm_dir = output_dir / "arm_burden"
        segment_dir = output_dir / "segments"
        if arm_dir.exists() and not params.get("arm_burden_dir"):
            params["arm_burden_dir"] = str(arm_dir)
        if segment_dir.exists() and not params.get("segments_dir"):
            params["segments_dir"] = str(segment_dir)
    return replace(task, parameters=params, notes=notes)


def _apply_pipeline_outputs_to_standard_cfdna_task(
    task: AssistantTask,
    profile: ProjectProfile,
) -> AssistantTask:
    params = dict(task.parameters)
    notes = list(task.notes)
    if profile.frag_dirs and not params.get("frag_dir"):
        params["frag_dir"] = profile.frag_dirs[0]
    if profile.meth_summary_files and not params.get("meth_summary_path"):
        params["meth_summary_path"] = profile.meth_summary_files[0]
    if profile.cnv_dirs and not params.get("cnv_dir"):
        params["cnv_dir"] = profile.cnv_dirs[0]
    elif profile.preprocessed_bin_dirs and not params.get("cnv_dir"):
        params["cnv_dir"] = profile.preprocessed_bin_dirs[0]
    if profile.region_signal_tables and not params.get("region_signal_table"):
        params["region_signal_table"] = profile.region_signal_tables[0]
    if profile.cnv_matrix_tables and not params.get("cnv_matrix_table"):
        params["cnv_matrix_table"] = profile.cnv_matrix_tables[0]
    if profile.methylation_matrix_tables and not params.get("methylation_matrix_table"):
        params["methylation_matrix_table"] = profile.methylation_matrix_tables[0]
    if profile.signal_matrix_tables and not params.get("signal_matrix_table"):
        params["signal_matrix_table"] = profile.signal_matrix_tables[0]
    if any(params.get(key) for key in ("frag_dir", "meth_summary_path", "cnv_dir", "region_signal_table", "cnv_matrix_table", "methylation_matrix_table", "signal_matrix_table")):
        notes.append("Auto-ran the BED cohort pipeline on cleaned intervals to derive standard cfDNA summaries before analysis/visualisation.")
    return replace(task, parameters=params, notes=notes)


def _summarize_pipeline_records(records: dict[str, Any]) -> dict[str, Any]:
    status_counts: dict[str, int] = {}
    failed_tasks: list[str] = []
    blocked_tasks: list[str] = []
    for name, record in records.items():
        status = str(getattr(record, "status", "unknown"))
        status = status.split(".")[-1]
        status_counts[status] = status_counts.get(status, 0) + 1
        error = str(getattr(record, "error", "") or "")
        if status == "FAILED":
            failed_tasks.append(name)
        elif status == "SKIPPED" and error:
            blocked_tasks.append(name)
    return {
        "status_counts": status_counts,
        "failed_tasks": failed_tasks,
        "blocked_tasks": blocked_tasks,
    }


def _run_pipeline_on_preprocessed_intervals(
    profile: ProjectProfile,
    preprocessing_summary: dict[str, Any],
) -> dict[str, Any] | None:
    input_path, _ = _preprocessed_input_from_summary(preprocessing_summary)
    if input_path is None:
        return None
    from liquidbiopsy_agent.config import Config
    from liquidbiopsy_agent.logging import setup_logging
    from liquidbiopsy_agent.pipeline.pipeline import build_pipeline

    dataset_root = Path(profile.dataset_root)
    config_path = (application_root() / "configs" / "default.yaml").resolve()
    cfg = Config.load(config_path)
    pipeline_root = dataset_root / "runs" / "assistant_preprocessed_pipeline"
    pipeline = build_pipeline(
        resolve_data_path(input_path, path_kind="assistant preprocessed pipeline input", must_exist=True),
        resolve_data_path(pipeline_root, path_kind="assistant preprocessed pipeline output", must_exist=False),
        cfg,
        instruction="assistant derived standard cfDNA summaries from preprocessing outputs",
    )
    setup_logging(pipeline.run_dir / "logs")
    records = pipeline.run()
    return {"run_dir": str(pipeline.run_dir), **_summarize_pipeline_records(records)}


def _ensure_preprocessed_task_inputs(
    task: AssistantTask,
    *,
    profile: ProjectProfile | None,
    llm_client: LLMClient | None = None,
    progress_callback: Any | None = None,
    cancel_event: Any | None = None,
) -> tuple[AssistantTask, ProjectProfile | None, dict[str, Any] | None]:
    if profile is None or not _task_depends_on_blood_preprocessing(task):
        return task, profile, None
    goal_hint = str(task.parameters.get("_goal_hint") or "").strip()
    preferred_signal = _task_preferred_signal(task, profile)
    existing_summary = _find_relevant_preprocessing_summary(profile, preferred_signal=preferred_signal)
    if existing_summary is not None:
        available_profiles = _available_preprocessing_profiles(
            profile,
            preferred_signal or str(existing_summary.get("signal") or ""),
        )
        llm_decision = _llm_preprocessing_decision(
            task=task,
            profile=profile,
            llm_client=llm_client,
            available_profiles=available_profiles,
            current_summary=existing_summary,
            goal=goal_hint,
        )
        if llm_decision is not None:
            decision = str(llm_decision.get("decision") or "").strip().lower()
            reason_category = str(llm_decision.get("reason_category") or "").strip().lower()
            llm_profile = str(llm_decision.get("preprocess_profile") or "").strip()
            if decision == "run_preprocessing":
                note = "LLM requested rerunning preprocessing before downstream execution."
                updated_parameters = dict(task.parameters)
                if llm_profile and any(item.get("available_now") and str(item["key"]) == llm_profile for item in available_profiles):
                    updated_parameters["_preferred_preprocess_profile"] = llm_profile
                    note = f"LLM requested rerunning preprocessing with profile '{llm_profile}' before downstream execution."
                task = replace(
                    task,
                    parameters=updated_parameters,
                    notes=list(task.notes) + [note],
                )
                existing_summary = None
            elif decision == "skip" and reason_category == "preprocessing_unnecessary_for_task" and _task_has_direct_execution_inputs(task):
                return task, profile, {"llm_decision": llm_decision}
        if existing_summary is not None:
            if task.key == "blood_encoding":
                return _apply_preprocessing_to_encoding_task(task, existing_summary), profile, existing_summary
            if task.key in {"cfdna_analysis", "cfdna_visualization"}:
                updated = _apply_preprocessing_to_standard_cfdna_task(task, existing_summary)
                if not _task_has_direct_execution_inputs(updated):
                    pipeline_summary = _run_pipeline_on_preprocessed_intervals(profile, existing_summary)
                    if pipeline_summary is not None:
                        refreshed = scan_project_profile(profile.input_path)
                        updated = _apply_pipeline_outputs_to_standard_cfdna_task(updated, refreshed)
                        combined = dict(existing_summary)
                        combined["pipeline_backfill"] = pipeline_summary
                        return updated, refreshed, combined
                return updated, profile, existing_summary
            if task.key in {"cfdna_raw_signal_visualization", "cfdna_raw_signal_analysis"}:
                return _apply_preprocessing_to_raw_task(task, existing_summary), profile, existing_summary
            return task, profile, existing_summary
    if not profile.blood_candidates:
        return task, profile, None

    preferred_profile = str(task.parameters.get("_preferred_preprocess_profile") or "").strip() or None
    available_profiles = _available_preprocessing_profiles(profile, preferred_signal or "")
    llm_decision = _llm_preprocessing_decision(
        task=task,
        profile=profile,
        llm_client=llm_client,
        available_profiles=available_profiles,
        current_summary=None,
        goal=goal_hint,
    )
    if llm_decision is not None:
        decision = str(llm_decision.get("decision") or "").strip().lower()
        reason_category = str(llm_decision.get("reason_category") or "").strip().lower()
        llm_profile = str(llm_decision.get("preprocess_profile") or "").strip()
        if llm_profile and any(item.get("available_now") and str(item["key"]) == llm_profile for item in available_profiles):
            preferred_profile = llm_profile
        if decision == "skip" and reason_category in {"no_supported_method", "preprocessing_unnecessary_for_task"} and _task_has_direct_execution_inputs(task):
            return task, profile, {"llm_decision": llm_decision}

    preprocessing_task = _recommended_preprocessing_task(
        profile,
        goal=goal_hint,
        llm_client=llm_client,
        preferred_profile=preferred_profile,
    )
    if preprocessing_task is None or not preprocessing_task.ready:
        return task, profile, None

    from liquidbiopsy_agent.preprocessing import preprocess_blood_signal_dataset

    preprocessing_parameters = dict(preprocessing_task.parameters)
    discard_states = preprocessing_parameters.pop("_discard_incomplete_preprocessing_states", None)
    if discard_states and isinstance(discard_states, list):
        discarded = _discard_incomplete_preprocessing_outputs(profile, list(discard_states))
        if progress_callback is not None:
            progress_callback(
                {
                    "stage": "restart_cleanup",
                    "message": f"Removed {sum(1 for item in discarded if item.get('action') == 'deleted_incomplete_checkpoint')} incomplete preprocessing checkpoint(s) before restart.",
                    "discarded": discarded,
                }
            )
    summary = preprocess_blood_signal_dataset(
        **preprocessing_parameters,
        progress_callback=progress_callback,
        cancel_event=cancel_event,
    )
    refreshed = scan_project_profile(profile.input_path)
    if task.key == "blood_encoding":
        return _apply_preprocessing_to_encoding_task(task, summary), refreshed, summary
    if task.key in {"cfdna_analysis", "cfdna_visualization"}:
        updated = _apply_preprocessing_to_standard_cfdna_task(task, summary)
        if not _task_has_direct_execution_inputs(updated):
            pipeline_summary = _run_pipeline_on_preprocessed_intervals(refreshed, summary)
            if pipeline_summary is not None:
                refreshed = scan_project_profile(profile.input_path)
                updated = _apply_pipeline_outputs_to_standard_cfdna_task(updated, refreshed)
                combined = dict(summary)
                combined["pipeline_backfill"] = pipeline_summary
                return updated, refreshed, combined
        return updated, refreshed, summary
    if task.key in {"cfdna_raw_signal_visualization", "cfdna_raw_signal_analysis"}:
        updated = _apply_preprocessing_to_raw_task(task, summary)
        return updated, refreshed, summary
    return task, refreshed, summary


def execute_assistant_task(
    task: AssistantTask,
    *,
    profile: ProjectProfile | None = None,
    llm_client: LLMClient | None = None,
    progress_callback: Any | None = None,
    cancel_event: Any | None = None,
) -> dict[str, Any]:
    if task.key in {"pathology_visualization", "wsi_encoding", "feature_contrastive"} and not _LEGACY_PATHOLOGY_IMAGE_FEATURES_ENABLED:
        raise ValueError(
            "This legacy image/mixed-modality workflow is currently disabled in the Liquid Agent product layer."
        )
    if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
        raise RuntimeError("Task cancelled by user before execution started.")
    task, profile, preprocessing_summary = _ensure_preprocessed_task_inputs(
        task,
        profile=profile,
        llm_client=llm_client,
        progress_callback=progress_callback,
        cancel_event=cancel_event,
    )
    if not task.ready:
        raise ValueError(
            f"Task '{task.key}' is not ready. Missing: {task.missing_inputs}"
        )
    if task.key.startswith(("method_dreams_", "method_exai_", "method_genellm_")):
        from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
        options = {}
        if task.key.startswith("method_dreams_"):
            from liquidbiopsy_agent.analysis.dreams_task_adapter import run_dreams_task as runner
        elif task.key.startswith("method_exai_"):
            from liquidbiopsy_agent.analysis.exai_task_adapter import run_exai_task as runner
            from liquidbiopsy_agent.methods.host_resources import trusted_exai_resources
            options["trusted_resources"] = trusted_exai_resources(task.parameters["manifest_path"], profile.dataset_root)
        else:
            from liquidbiopsy_agent.analysis.genellm_task_adapter import run_genellm_task as runner
            from liquidbiopsy_agent.methods.host_resources import trusted_genellm_resources
            options["trusted_resources"] = trusted_genellm_resources(profile.dataset_root)
        result = runner(**task.parameters, cancel_event=cancel_event, progress_callback=progress_callback, **options)
        write_method_completion(task.key, result, manifest_path=task.parameters["manifest_path"], workspace=profile.dataset_root)
        return result
    if task.key.startswith(("method_ddpcr_", "method_origin_")):
        from liquidbiopsy_agent.analysis.ddpcr_task_adapter import run_ddpcr_task
        from liquidbiopsy_agent.analysis.fragmentation_origin_task_adapter import run_origin_task
        from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
        runner = run_ddpcr_task if task.key.startswith("method_ddpcr_") else run_origin_task
        result = runner(**task.parameters, cancel_event=cancel_event, progress_callback=progress_callback)
        write_method_completion(task.key, result, manifest_path=task.parameters["manifest_path"], workspace=profile.dataset_root)
        return result
    if task.key.startswith("method_cna_"):
        from liquidbiopsy_agent.analysis.cna_monitoring_task_adapter import run_cna_task
        from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
        result = run_cna_task(**task.parameters, cancel_event=cancel_event, progress_callback=progress_callback)
        write_method_completion(task.key, result, manifest_path=task.parameters["manifest_path"], workspace=profile.dataset_root)
        return result
    if task.key.startswith("method_length_own_"):
        from liquidbiopsy_agent.analysis.independent_length_task_adapter import run_independent_length_task
        from liquidbiopsy_agent.methods.host_resources import trusted_independent_length_resources
        from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
        cap = trusted_independent_length_resources(task.parameters["manifest_path"], profile.dataset_root)
        result = run_independent_length_task(**task.parameters, workspace=profile.dataset_root,
            trusted_resources=cap, cancel_event=cancel_event, progress_callback=progress_callback)
        write_method_completion(task.key, result, manifest_path=task.parameters["manifest_path"], workspace=profile.dataset_root)
        return result
    if task.key.startswith("method_fragle_"):
        from liquidbiopsy_agent.analysis.fragle_task_adapter import run_fragle_task
        from liquidbiopsy_agent.methods.host_resources import trusted_fragle_resources
        from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
        cap = trusted_fragle_resources(task.parameters["manifest_path"], profile.dataset_root)
        result = run_fragle_task(**task.parameters, trusted_resources=cap, cancel_event=cancel_event, progress_callback=progress_callback)
        write_method_completion(task.key, result, manifest_path=task.parameters["manifest_path"], workspace=profile.dataset_root)
        return result
    if task.key.startswith("method_target_"):
        from liquidbiopsy_agent.analysis.target_sequence_task_adapter import run_target_task
        from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
        result = run_target_task(**task.parameters, cancel_event=cancel_event, progress_callback=progress_callback)
        write_method_completion(task.key, result, manifest_path=task.parameters["manifest_path"],
            workspace=profile.dataset_root if profile is not None else Path(task.parameters["output_dir"]).parents[2])
        return result
    if task.key.startswith("method_multiomics_"):
        from liquidbiopsy_agent.analysis.multiomics_task_adapter import run_multiomics_task
        from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
        result = run_multiomics_task(**task.parameters, cancel_event=cancel_event, progress_callback=progress_callback)
        write_method_completion(task.key, result, manifest_path=task.parameters["manifest_path"],
            workspace=profile.dataset_root if profile is not None else Path(task.parameters["output_dir"]).parents[2])
        return result
    if task.key.startswith("method_peak_"):
        from liquidbiopsy_agent.analysis.cfrna_peak_task_adapter import run_peak_task
        from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
        result = run_peak_task(**task.parameters, cancel_event=cancel_event, progress_callback=progress_callback)
        write_method_completion(task.key, result, manifest_path=task.parameters["manifest_path"],
            workspace=profile.dataset_root if profile is not None else Path(task.parameters["output_dir"]).parents[2])
        return result
    if task.key.startswith("method_proteomics_"):
        from liquidbiopsy_agent.analysis.proteomics_task_adapter import run_proteomics_statistics
        from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
        result = run_proteomics_statistics(**task.parameters, cancel_event=cancel_event, progress_callback=progress_callback)
        write_method_completion(task.key, result, manifest_path=task.parameters["manifest_path"],
            workspace=profile.dataset_root if profile is not None else Path(task.parameters["output_dir"]).parents[2])
        return result
    if task.key.startswith("method_lcms_qc_"):
        from liquidbiopsy_agent.analysis.lcms_qc_task_adapter import run_lcms_qc_task
        from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
        result = run_lcms_qc_task(**task.parameters, cancel_event=cancel_event, progress_callback=progress_callback)
        write_method_completion(task.key, result, manifest_path=task.parameters["manifest_path"],
            workspace=task.parameters["workspace"])
        return result
    if task.key.startswith("method_lcms_"):
        from liquidbiopsy_agent.analysis.lcms_feature_extraction import run_lcms_feature_extraction
        from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
        result = run_lcms_feature_extraction(**task.parameters, cancel_event=cancel_event, progress_callback=progress_callback)
        write_method_completion(task.key, result, manifest_path=task.parameters["manifest_path"],
            workspace=profile.dataset_root if profile is not None else Path(task.parameters["output_dir"]).parents[2])
        return result
    if task.key.startswith("method_size_"):
        from liquidbiopsy_agent.analysis.cfdna_size_deconvolution import run_size_deconvolution
        from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
        result = run_size_deconvolution(**task.parameters, cancel_event=cancel_event, progress_callback=progress_callback)
        write_method_completion(task.key, result, manifest_path=task.parameters["manifest_path"],
            workspace=profile.dataset_root if profile is not None else Path(task.parameters["output_dir"]).parents[2])
        return result
    if task.key.startswith("assay_"):
        from liquidbiopsy_agent.analysis.assay_tables import run_assay_table
        from liquidbiopsy_agent.analysis.assay_comparison import run_assay_comparison
        from liquidbiopsy_agent.analysis.assay_qc_followup import run_qc_followup
        runner = (run_qc_followup if task.key.startswith("assay_qc_plot_") else run_assay_comparison
                  if task.key.startswith(("assay_matrix_compare_", "assay_de_compare_")) else run_assay_table)
        result = runner(**task.parameters, cancel_event=cancel_event, progress_callback=progress_callback)
        receipt = Path(result["output_dir"]) / "assay_completion.json"
        completion = {"task_key": task.key, "generated_files": result["generated_files"]}
        if task.key.startswith("assay_qc_") and not task.key.startswith("assay_qc_plot_"):
            import hashlib
            completion["input_contract"] = {"path": str(Path(task.parameters["manifest_path"]).resolve()),
                "sha256": hashlib.sha256(Path(task.parameters["manifest_path"]).read_bytes()).hexdigest()}
            completion["artifact_sha256"] = {Path(p).name: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in result["generated_files"]}
        receipt.write_text(json.dumps(completion, indent=2), encoding="utf-8")
        return result
    if task.key == "prepare_dataset_archives":
        return prepare_dataset_archives(
            task.parameters.get("archive_paths") or [],
            output_root=task.parameters["output_root"],
        )
    if task.key == "blood_preprocessing":
        from liquidbiopsy_agent.preprocessing import preprocess_blood_signal_dataset

        preprocessing_parameters = dict(task.parameters)
        discard_states = preprocessing_parameters.pop("_discard_incomplete_preprocessing_states", None)
        if discard_states and profile is not None and isinstance(discard_states, list):
            if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
                raise RuntimeError("Task cancelled by user before restart cleanup.")
            discarded = _discard_incomplete_preprocessing_outputs(profile, list(discard_states))
            if progress_callback is not None:
                progress_callback(
                    {
                        "stage": "restart_cleanup",
                        "message": f"Removed {sum(1 for item in discarded if item.get('action') == 'deleted_incomplete_checkpoint')} incomplete preprocessing checkpoint(s) before restart.",
                        "discarded": discarded,
                    }
                )
        return preprocess_blood_signal_dataset(
            **preprocessing_parameters,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )
    if task.key == "blood_encoding":
        result = execute_encoding_plan(
            task.parameters["input_path"],
            EncodingPlan(**task.parameters["encoding_plan"]),
            progress_callback=progress_callback,
        )
        if preprocessing_summary is not None:
            result = dict(result)
            if "signal" in preprocessing_summary:
                result["auto_preprocessing"] = preprocessing_summary
            else:
                result["llm_preprocessing_decision"] = preprocessing_summary.get("llm_decision")
        return result
    if task.key == "cohort_pipeline":
        from liquidbiopsy_agent.config import Config
        from liquidbiopsy_agent.logging import setup_logging
        from liquidbiopsy_agent.pipeline.pipeline import build_pipeline

        cfg = Config.load(Path(task.parameters["config_path"]))
        pipeline = build_pipeline(
            resolve_data_path(task.parameters["input_path"], path_kind="assistant pipeline input", must_exist=True),
            resolve_data_path(task.parameters["output_dir"], path_kind="assistant pipeline output", must_exist=False),
            cfg,
            instruction="assistant recommended workflow",
        )
        setup_logging(pipeline.run_dir / "logs")
        records = pipeline.run()
        return {"run_dir": str(pipeline.run_dir), "task": task.key, **_summarize_pipeline_records(records)}
    if task.key == "cfdna_visualization":
        from liquidbiopsy_agent.visualization import run_cfdna_plot_suite

        kwargs = {
            "output_dir": task.parameters["output_dir"],
        }
        if task.parameters.get("cfdna_features_dir"):
            kwargs["cfdna_features_dir"] = task.parameters["cfdna_features_dir"]
        if task.parameters.get("frag_dir"):
            kwargs["frag_dir"] = task.parameters["frag_dir"]
        if task.parameters.get("meth_summary_path"):
            kwargs["meth_summary_path"] = task.parameters["meth_summary_path"]
        if task.parameters.get("region_signal_table"):
            kwargs["region_signal_table"] = task.parameters["region_signal_table"]
        if task.parameters.get("cnv_dir"):
            kwargs["cnv_dir"] = task.parameters["cnv_dir"]
        if task.parameters.get("cnv_matrix_table"):
            kwargs["cnv_matrix_table"] = task.parameters["cnv_matrix_table"]
        if task.parameters.get("methylation_matrix_table"):
            kwargs["methylation_matrix_table"] = task.parameters["methylation_matrix_table"]
        if task.parameters.get("signal_matrix_table"):
            kwargs["signal_matrix_table"] = task.parameters["signal_matrix_table"]
        if task.parameters.get("matrix_max_features"):
            kwargs["matrix_max_features"] = task.parameters["matrix_max_features"]
        if task.parameters.get("matrix_max_source_rows"):
            kwargs["matrix_max_source_rows"] = task.parameters["matrix_max_source_rows"]
        if task.parameters.get("arm_burden_dir"):
            kwargs["arm_burden_dir"] = task.parameters["arm_burden_dir"]
        if task.parameters.get("segments_dir"):
            kwargs["segments_dir"] = task.parameters["segments_dir"]
        if task.parameters.get("labels_table"):
            kwargs["labels_table"] = task.parameters["labels_table"]
        if task.parameters.get("labels_sample_col"):
            kwargs["labels_sample_col"] = task.parameters["labels_sample_col"]
        if task.parameters.get("labels_label_col"):
            kwargs["labels_label_col"] = task.parameters["labels_label_col"]
        if task.parameters.get("projection"):
            kwargs["projection"] = task.parameters["projection"]
        result = run_cfdna_plot_suite(**kwargs)
        if preprocessing_summary is not None:
            result = dict(result)
            if "signal" in preprocessing_summary:
                result["auto_preprocessing"] = preprocessing_summary
            else:
                result["llm_preprocessing_decision"] = preprocessing_summary.get("llm_decision")
        return result
    if task.key == "cfdna_raw_signal_visualization":
        from liquidbiopsy_agent.visualization import run_cfdna_raw_signal_suite

        kwargs = {"output_dir": task.parameters["output_dir"]}
        for key in (
            "labels_table",
            "labels_sample_col",
            "labels_label_col",
            "frag_dir",
            "cnv_dir",
            "coverage_input",
            "coverage_format",
            "region_signal_table",
            "variant_input",
            "sample_time_table",
            "arm_annotation_table",
            "end_motif_table",
            "loci_table",
            "browser_track_inputs",
            "interval_inputs",
        ):
            if task.parameters.get(key):
                kwargs[key] = task.parameters[key]
        result = run_cfdna_raw_signal_suite(**kwargs)
        if preprocessing_summary is not None:
            result = dict(result)
            if "signal" in preprocessing_summary:
                result["auto_preprocessing"] = preprocessing_summary
            else:
                result["llm_preprocessing_decision"] = preprocessing_summary.get("llm_decision")
        return result
    if task.key == "cfdna_analysis":
        from liquidbiopsy_agent.analysis import run_cfdna_analysis_suite

        kwargs = {
            "output_dir": task.parameters["output_dir"],
        }
        if task.parameters.get("cfdna_features_dir"):
            kwargs["cfdna_features_dir"] = task.parameters["cfdna_features_dir"]
        if task.parameters.get("frag_dir"):
            kwargs["frag_dir"] = task.parameters["frag_dir"]
        if task.parameters.get("meth_summary_path"):
            kwargs["meth_summary_path"] = task.parameters["meth_summary_path"]
        if task.parameters.get("region_signal_table"):
            kwargs["region_signal_table"] = task.parameters["region_signal_table"]
        if task.parameters.get("cnv_dir"):
            kwargs["cnv_dir"] = task.parameters["cnv_dir"]
        if task.parameters.get("cnv_matrix_table"):
            kwargs["cnv_matrix_table"] = task.parameters["cnv_matrix_table"]
        if task.parameters.get("methylation_matrix_table"):
            kwargs["methylation_matrix_table"] = task.parameters["methylation_matrix_table"]
        if task.parameters.get("signal_matrix_table"):
            kwargs["signal_matrix_table"] = task.parameters["signal_matrix_table"]
        if task.parameters.get("matrix_max_features"):
            kwargs["matrix_max_features"] = task.parameters["matrix_max_features"]
        if task.parameters.get("matrix_max_source_rows"):
            kwargs["matrix_max_source_rows"] = task.parameters["matrix_max_source_rows"]
        if task.parameters.get("arm_burden_dir"):
            kwargs["arm_burden_dir"] = task.parameters["arm_burden_dir"]
        if task.parameters.get("segments_dir"):
            kwargs["segments_dir"] = task.parameters["segments_dir"]
        if task.parameters.get("labels_table"):
            kwargs["labels_table"] = task.parameters["labels_table"]
        if task.parameters.get("labels_sample_col"):
            kwargs["labels_sample_col"] = task.parameters["labels_sample_col"]
        if task.parameters.get("labels_label_col"):
            kwargs["labels_label_col"] = task.parameters["labels_label_col"]
        if task.parameters.get("supervised_modeling"):
            kwargs["supervised_modeling"] = task.parameters["supervised_modeling"]
        if task.parameters.get("supervised_backend"):
            kwargs["supervised_backend"] = task.parameters["supervised_backend"]
        result = run_cfdna_analysis_suite(**kwargs)
        if preprocessing_summary is not None:
            result = dict(result)
            if "signal" in preprocessing_summary:
                result["auto_preprocessing"] = preprocessing_summary
            else:
                result["llm_preprocessing_decision"] = preprocessing_summary.get("llm_decision")
        return result
    if task.key == "cfdna_raw_signal_analysis":
        from liquidbiopsy_agent.analysis import run_cfdna_raw_signal_analysis_suite

        kwargs = {"output_dir": task.parameters["output_dir"]}
        for key in (
            "labels_table",
            "labels_sample_col",
            "labels_label_col",
            "frag_dir",
            "cnv_dir",
            "coverage_input",
            "coverage_format",
            "region_signal_table",
            "variant_input",
            "sample_time_table",
            "arm_annotation_table",
            "end_motif_table",
            "browser_track_inputs",
            "interval_inputs",
        ):
            if task.parameters.get(key):
                kwargs[key] = task.parameters[key]
        result = run_cfdna_raw_signal_analysis_suite(**kwargs)
        if preprocessing_summary is not None:
            result = dict(result)
            if "signal" in preprocessing_summary:
                result["auto_preprocessing"] = preprocessing_summary
            else:
                result["llm_preprocessing_decision"] = preprocessing_summary.get("llm_decision")
        return result
    if task.key in {"cfdna_browser_track_comparison", "cfdna_browser_track_focused_followup"}:
        from liquidbiopsy_agent.analysis import run_cfdna_browser_track_comparison

        kwargs = {
            "track_summary_csv": task.parameters["track_summary_csv"],
            "chromosome_summary_csv": task.parameters["chromosome_summary_csv"],
            "output_dir": task.parameters["output_dir"],
        }
        if task.parameters.get("representative_density_csv"):
            kwargs["representative_density_csv"] = task.parameters["representative_density_csv"]
        if task.parameters.get("focus"):
            kwargs["focus"] = task.parameters["focus"]
        if task.parameters.get("focus_key"):
            kwargs["focus_key"] = task.parameters["focus_key"]
        return run_cfdna_browser_track_comparison(**kwargs)
    if task.key == "liquid_biopsy_method_advisor":
        if profile is None:
            raise ValueError("profile is required for liquid_biopsy_method_advisor")
        return write_method_advice_report(
            output_dir=task.parameters["output_dir"],
            query=str(task.parameters.get("query") or ""),
            input_path=task.parameters.get("input_path") or profile.input_path,
            profile=profile,
        )
    if task.key == "pathology_visualization":
        from liquidbiopsy_agent.visualization import run_pathology_feature_plot_suite

        kwargs = {
            "output_dir": task.parameters["output_dir"],
        }
        if task.parameters.get("slide_features_dir"):
            kwargs["slide_features_dir"] = task.parameters["slide_features_dir"]
        if task.parameters.get("tile_features_dir"):
            kwargs["tile_features_dir"] = task.parameters["tile_features_dir"]
        if task.parameters.get("labels_table"):
            kwargs["labels_table"] = task.parameters["labels_table"]
        if task.parameters.get("labels_slide_col"):
            kwargs["labels_slide_col"] = task.parameters["labels_slide_col"]
        if task.parameters.get("labels_label_col"):
            kwargs["labels_label_col"] = task.parameters["labels_label_col"]
        if task.parameters.get("pathology_level"):
            kwargs["pathology_level"] = task.parameters["pathology_level"]
        if task.parameters.get("projection"):
            kwargs["projection"] = task.parameters["projection"]
        return run_pathology_feature_plot_suite(**kwargs)
    if task.key == "wsi_encoding":
        from liquidbiopsy_agent.multimodal import encode_wsi_dataset

        return encode_wsi_dataset(
            slides_dir=task.parameters["slides_dir"],
            output_root=task.parameters["output_root"],
            device=str(task.parameters.get("device") or "auto"),
        )
    if task.key == "feature_contrastive":
        from liquidbiopsy_agent.multimodal import train_feature_contrastive_from_config

        config_path = task.parameters.get("config_path")
        if not config_path:
            config_path = str(
                _build_feature_contrastive_config(
                    dataset_root=Path(task.parameters["dataset_root"]),
                    blood_features_dir=task.parameters["blood_features_dir"],
                    tissue_features_dir=task.parameters["tissue_features_dir"],
                    feature_mode=task.parameters["feature_mode"],
                    pairing_mode=str(task.parameters.get("pairing_mode") or "paired"),
                    labels_table=task.parameters.get("labels_table"),
                    labels_columns=task.parameters.get("labels_columns"),
                    blood_labels_table=task.parameters.get("blood_labels_table"),
                    blood_labels_columns=task.parameters.get("blood_labels_columns"),
                    tissue_labels_table=task.parameters.get("tissue_labels_table"),
                    tissue_labels_columns=task.parameters.get("tissue_labels_columns"),
                )
            )
            task.parameters["config_path"] = config_path
        return train_feature_contrastive_from_config(Path(config_path))
    if task.key == "review_results":
        if profile is None:
            raise ValueError("profile is required for review_results")
        return summarize_project_outputs(profile, llm_client=llm_client)
    raise ValueError(f"Unknown assistant task key: {task.key}")


def execute_assistant_task_with_recovery(
    task: AssistantTask,
    *,
    profile: ProjectProfile | None = None,
    llm_client: LLMClient | None = None,
    progress_callback: Any | None = None,
    cancel_event: Any | None = None,
    goal: str = "",
    max_auto_retries: int = 2,
    recovery_history: list[dict[str, Any]] | None = None,
) -> ExecutionOutcome:
    current_task = task
    current_profile = profile
    attempts: list[dict[str, Any]] = []
    tried_actions: set[str] = set()

    for _ in range(max_auto_retries + 1):
        checkpoint = _checkpoint_task_outputs(current_task, current_profile)
        try:
            if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
                raise RuntimeError("Task cancelled by user before execution started.")
            summary = execute_assistant_task(
                current_task,
                profile=current_profile,
                llm_client=llm_client,
                progress_callback=progress_callback,
                cancel_event=cancel_event,
            )
            if attempts:
                summary = dict(summary)
                summary["auto_recovery"] = {
                    "attempts": attempts,
                    "recovered": True,
                }
            outcome = ExecutionOutcome(
                success=True,
                task=current_task,
                profile=current_profile,
                summary=summary,
                recovery_attempts=attempts,
                failure=None,
            )
            _append_recovery_history(
                recovery_history,
                task_key=current_task.key,
                recovered=bool(attempts),
                failure=None,
                attempts=attempts,
            )
            return outcome
        except Exception as exc:
            failure = _classify_execution_failure(current_task, exc)
            if failure.get("category") == "cancelled":
                failure["recovery_attempts"] = attempts
                outcome = ExecutionOutcome(
                    success=False,
                    task=current_task,
                    profile=current_profile,
                    summary=None,
                    recovery_attempts=attempts,
                    failure=failure,
                )
                _append_recovery_history(
                    recovery_history,
                    task_key=current_task.key,
                    recovered=False,
                    failure=failure,
                    attempts=attempts,
                )
                return outcome
            rollback = None
            try:
                rollback = _rollback_failed_task_outputs(
                    task=current_task,
                    profile=current_profile,
                    snapshots=checkpoint,
                    failure=failure,
                )
            except Exception as rollback_exc:
                failure["rollback_error"] = f"{type(rollback_exc).__name__}: {rollback_exc}"
            if rollback is not None:
                failure["rollback"] = rollback
                if progress_callback is not None:
                    progress_callback(
                        {
                            "stage": "rollback",
                            "task_key": current_task.key,
                            "message": f"Moved {rollback.get('moved_count', 0)} partial output(s) aside before recovery.",
                            "rollback": rollback,
                        }
                    )
            candidates = [
                item
                for item in _candidate_recovery_actions(
                    task=current_task,
                    profile=current_profile,
                    failure=failure,
                    goal=goal,
                    recovery_history=recovery_history,
                )
                if str(item.get("key") or "") not in tried_actions and item.get("safe_auto")
            ]
            if not failure.get("retryable") or not candidates:
                failure["recovery_attempts"] = attempts
                outcome = ExecutionOutcome(
                    success=False,
                    task=current_task,
                    profile=current_profile,
                    summary=None,
                    recovery_attempts=attempts,
                    failure=failure,
                )
                _append_recovery_history(
                    recovery_history,
                    task_key=current_task.key,
                    recovered=False,
                    failure=failure,
                    attempts=attempts,
                )
                return outcome
            chosen_key = _llm_choose_recovery_action(
                task=current_task,
                profile=current_profile,
                llm_client=llm_client,
                failure=failure,
                candidates=candidates,
                goal=goal,
                recovery_history=recovery_history,
            ) or str(candidates[0].get("key") or "")
            chosen = next((item for item in candidates if str(item.get("key") or "") == chosen_key), None)
            if chosen is None:
                failure["recovery_attempts"] = attempts
                outcome = ExecutionOutcome(
                    success=False,
                    task=current_task,
                    profile=current_profile,
                    summary=None,
                    recovery_attempts=attempts,
                    failure=failure,
                )
                _append_recovery_history(
                    recovery_history,
                    task_key=current_task.key,
                    recovered=False,
                    failure=failure,
                    attempts=attempts,
                )
                return outcome
            tried_actions.add(chosen_key)
            try:
                current_task, current_profile, applied = _apply_recovery_action(
                    task=current_task,
                    profile=current_profile,
                    action_key=chosen_key,
                    action_payload=chosen,
                    llm_client=llm_client,
                    goal=goal,
                )
            except Exception as recovery_exc:
                failure["recovery_attempts"] = attempts + [
                    {
                        "error": failure,
                        "action": chosen_key,
                        "recovery_error": f"{type(recovery_exc).__name__}: {recovery_exc}",
                    }
                ]
                outcome = ExecutionOutcome(
                    success=False,
                    task=current_task,
                    profile=current_profile,
                    summary=None,
                    recovery_attempts=failure["recovery_attempts"],
                    failure=failure,
                )
                _append_recovery_history(
                    recovery_history,
                    task_key=current_task.key,
                    recovered=False,
                    failure=failure,
                    attempts=failure["recovery_attempts"],
                )
                return outcome
            attempts.append(
                {
                    "error": failure,
                    "action": chosen_key,
                    "rollback": rollback,
                    "applied": applied,
                }
            )

    outcome = ExecutionOutcome(
        success=False,
        task=current_task,
        profile=current_profile,
        summary=None,
        recovery_attempts=attempts,
        failure={
            "task_key": current_task.key,
            "category": "retry_limit_reached",
            "message": "Automatic recovery retry limit reached.",
            "recovery_attempts": attempts,
        },
    )
    _append_recovery_history(
        recovery_history,
        task_key=current_task.key,
        recovered=False,
        failure=outcome.failure,
        attempts=attempts,
    )
    return outcome


def _assistant_log_path(dataset_root: Path) -> Path:
    log_dir = (dataset_root / "log").resolve()
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / f"assistant_session_{_timestamp_token()}.json"


def _print_llm_provider_catalog() -> None:
    print()
    from .llm import get_llm_model_choices
    print("Models (provider-specific API key or saved local configuration):")
    for choice in get_llm_model_choices():
        print(f"  - {choice['model']}: {choice['label']} ({choice['resolved_model']})")
    print()


def _print_assistant_help() -> None:
    print()
    print("Assistant commands:")
    print("  profile                         show the detected project profile")
    print("  tasks / plan                    show planned tasks")
    print("  review / summary                generate a lightweight review of existing outputs")
    print("  llm                             show current LLM status")
    print("  llm models                      list GPT and Gemini models")
    print("  llm use <auto|gpt-model>         select the in-session GPT model")
    print("  llm use gemini [model-id]       select the default or a specific Gemini model")
    print("  llm off                         disable LLM for this session")
    print("  llm save                        save the current in-session LLM config")
    print("  run                             execute the recommended task")
    print("  run <task_key|number>           execute a specific task")
    print("  goal <text>                     replace the current goal and re-plan")
    print("  help                            show this help")
    print("  quit / stop / exit              stop without executing")
    print("  anything else                   treat as a new goal and re-plan")
    print()


def _print_followup_advice(task_key: str, summary: dict[str, Any], *, llm_client: LLMClient, active_path: str | None, goal: str) -> None:
    lines = build_followup_advice(
        task_key=task_key,
        summary=summary,
        llm_client=llm_client,
        active_path=active_path,
        goal=goal,
    )
    if not lines:
        return
    print()
    print("Suggested next steps:")
    for line in lines:
        print(f"- {line}")
    print()


def _print_result_interpretation(task_key: str, summary: dict[str, Any], *, llm_client: LLMClient, active_path: str | None, goal: str) -> None:
    text = build_result_interpretation(
        task_key=task_key,
        summary=summary,
        llm_client=llm_client,
        active_path=active_path,
        goal=goal,
    )
    if not text:
        return
    print()
    print("Result interpretation:")
    print(text)
    print()


def run_liquidbiopsy_assistant(
    *,
    input_path: str | None,
    goal: str = "",
    execute: bool = False,
    print_only: bool = False,
    fasta_path: str | None = None,
    llm_provider: str | None = None,
    llm_model: str | None = None,
    llm_base_url: str | None = None,
    llm_model_path: str | None = None,
    llm_api_key: str | None = None,
    prompt_llm_api_key: bool = False,
) -> int:
    from getpass import getpass

    interactive_stdin = sys.stdin.isatty()
    path_value = input_path
    if not path_value:
        path_value = input("Data path> ").strip()
    if not path_value:
        raise ValueError("Input path is required.")

    llm_client = LLMClient(
        provider=llm_provider,
        model=llm_model,
        model_path=llm_model_path,
        base_url=llm_base_url,
        api_key=llm_api_key,
    )
    if prompt_llm_api_key and interactive_stdin and not llm_client.enabled:
        status = llm_client.status()
        if status["disable_reason"] == "missing api key":
            entered = getpass(f"{status['provider']} API key> ").strip()
            if entered:
                llm_client = LLMClient(
                    provider=llm_provider,
                    model=llm_model,
                    model_path=llm_model_path,
                    base_url=llm_base_url,
                    api_key=entered,
                )

    try:
        from liquidbiopsy_agent.agent.sources import discover_dataset_sources, joint_workspace_root, source_to_dict

        sources = discover_dataset_sources(path_value, fasta_path=fasta_path)
    except Exception:
        sources = []
    if len(sources) > 1:
        from liquidbiopsy_agent.shell import (
            ShellState,
            _joint_plan_lines,
            _joint_profile_lines,
            _run_autopilot,
            _scan_joint_source_context,
        )

        state = ShellState(
            active_path=str(joint_workspace_root(sources, active_path=path_value)),
            data_sources=[source_to_dict(source) for source in sources],
            assistant_goal=goal,
            fasta_path=fasta_path,
            llm_provider=llm_client.provider,
            llm_model=llm_client.model,
            llm_base_url=llm_client.base_url,
            llm_model_path=llm_client.model_path,
            llm_api_key=llm_client.api_key,
        )
        contexts = _scan_joint_source_context(state)
        print()
        print("Joint source profile:")
        for line in _joint_profile_lines(contexts):
            print(line)
        print()
        print("Joint task plan:")
        for line in _joint_plan_lines(contexts):
            print(line)
        print()
        print("LLM status:")
        print(json.dumps(llm_client.status(), ensure_ascii=False, indent=2, default=str))
        print()
        if print_only:
            return 0
        if execute:
            payload = _run_autopilot(None, state)
            print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
            return 0
        if interactive_stdin:
            answer = input("Start source-aware autopilot now? [y/N]> ").strip().lower()
            if answer in {"y", "yes"}:
                payload = _run_autopilot(None, state)
                print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
                return 0
        print("Use `--execute` or open the interactive `liquid-agent` shell to run the joint workflow.")
        return 0

    profile = scan_project_profile(path_value, fasta_path=fasta_path)
    plan = plan_assistant_tasks(profile, goal=goal, llm_client=llm_client)
    interaction_history: list[dict[str, Any]] = []
    recovery_history: list[dict[str, Any]] = []
    log_path = _assistant_log_path(Path(profile.dataset_root))
    last_executed_task: str | None = None
    last_execution_summary: dict[str, Any] | None = None

    print()
    print("Project profile:")
    for line in _format_profile_lines(profile):
        print(line)
    print()
    print("Task plan:")
    for line in _format_plan_lines(plan):
        print(line)
    print()
    print("LLM status:")
    print(json.dumps(llm_client.status(), ensure_ascii=False, indent=2, default=str))
    print()

    def write_log(executed_task: str | None = None, execution_summary: dict[str, Any] | None = None) -> None:
        payload = {
            "profile": asdict(profile),
            "plan": asdict(plan),
            "llm": llm_client.status(),
            "interaction_history": interaction_history,
            "recovery_history": recovery_history,
            "executed_task": executed_task if executed_task is not None else last_executed_task,
            "execution_summary": execution_summary if execution_summary is not None else last_execution_summary,
        }
        log_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    if print_only:
        write_log()
        print(f"Session log: {log_path}")
        return 0

    selected_task = _find_task(plan, None)
    if execute:
        if selected_task is None:
            idle_payload = {
                "status": "idle",
                "message": "No runnable assistant task is currently available. Review the plan/results or ask for a specific follow-up question.",
                "recommended_task_key": plan.recommended_task_key,
            }
            write_log(executed_task=None, execution_summary=idle_payload)
            print(json.dumps(idle_payload, ensure_ascii=False, indent=2, default=str))
            print(f"Session log: {log_path}")
            return 0
        outcome = execute_assistant_task_with_recovery(
            selected_task,
            profile=profile,
            llm_client=llm_client,
            goal=plan.goal,
            recovery_history=recovery_history,
        )
        interaction_history.append({"event": "execute", "task": selected_task.key})
        if not outcome.success:
            failure_payload = {
                "failure": outcome.failure,
                "recovery_attempts": outcome.recovery_attempts,
            }
            write_log(executed_task=selected_task.key, execution_summary=failure_payload)
            print(json.dumps(failure_payload, ensure_ascii=False, indent=2, default=str))
            print(f"Session log: {log_path}")
            return 1
        summary = outcome.summary or {}
        last_executed_task = selected_task.key
        last_execution_summary = summary
        write_log(executed_task=selected_task.key, execution_summary=summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
        _print_result_interpretation(selected_task.key, summary, llm_client=llm_client, active_path=profile.input_path, goal=plan.goal)
        _print_followup_advice(selected_task.key, summary, llm_client=llm_client, active_path=profile.input_path, goal=plan.goal)
        print(f"Session log: {log_path}")
        return 0

    if not interactive_stdin:
        write_log()
        print("Non-interactive stdin detected; stopping after planning.")
        print(f"Session log: {log_path}")
        return 0

    _print_assistant_help()
    while True:
        raw = input("assistant> ").strip()
        lowered = raw.lower()
        if lowered in {"quit", "stop", "exit"}:
            interaction_history.append({"event": "stop"})
            write_log()
            print(f"Session log: {log_path}")
            return 0
        if lowered in {"profile"}:
            interaction_history.append({"event": "show_profile"})
            print()
            for line in _format_profile_lines(profile):
                print(line)
            print()
            continue
        if lowered in {"tasks", "plan", "status"}:
            interaction_history.append({"event": "show_plan"})
            print()
            for line in _format_plan_lines(plan):
                print(line)
            print()
            continue
        if lowered in {"review", "summary"}:
            interaction_history.append({"event": "review_outputs"})
            review_task = _find_task(plan, "review_results")
            if review_task is None:
                print()
                print("No reviewable outputs were detected yet.")
                print()
                continue
            outcome = execute_assistant_task_with_recovery(
                review_task,
                profile=profile,
                llm_client=llm_client,
                goal=plan.goal,
                recovery_history=recovery_history,
            )
            if not outcome.success:
                interaction_history.append(
                    {
                        "event": "execution_failed",
                        "task": review_task.key,
                        "error": json.dumps(outcome.failure, ensure_ascii=False, default=str),
                        "recovery_attempts": outcome.recovery_attempts,
                    }
                )
                failure_payload = {
                    "failure": outcome.failure,
                    "recovery_attempts": outcome.recovery_attempts,
                }
                write_log(executed_task=review_task.key, execution_summary=failure_payload)
                print()
                print(json.dumps(failure_payload, ensure_ascii=False, indent=2, default=str))
                print()
                continue
            summary = outcome.summary or {}
            last_executed_task = review_task.key
            last_execution_summary = summary
            write_log(executed_task=review_task.key, execution_summary=summary)
            print()
            print("Review summary:")
            print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
            _print_result_interpretation(review_task.key, summary, llm_client=llm_client, active_path=profile.input_path, goal=plan.goal)
            _print_followup_advice(review_task.key, summary, llm_client=llm_client, active_path=profile.input_path, goal=plan.goal)
            print()
            continue
        if lowered in {"llm"}:
            interaction_history.append({"event": "show_llm"})
            print()
            print(json.dumps(llm_client.status(), ensure_ascii=False, indent=2, default=str))
            print()
            continue
        if lowered in {"llm models", "llm providers"}:
            interaction_history.append({"event": "show_llm_providers"})
            _print_llm_provider_catalog()
            continue
        if lowered == "llm off":
            llm_client = LLMClient(provider="none")
            interaction_history.append({"event": "llm_off"})
            plan = plan_assistant_tasks(profile, goal=plan.goal, llm_client=llm_client)
            print()
            print(json.dumps(llm_client.status(), ensure_ascii=False, indent=2, default=str))
            print()
            continue
        if lowered == "llm save":
            if llm_client.provider not in {"openai", "gemini", "local"}:
                print("Select an OpenAI GPT model before saving: llm use auto")
                continue
            save_key = False
            if llm_client.api_key and llm_client.provider != "local":
                answer = input("Save the current API key into local config as well? [y/N]> ").strip().lower()
                save_key = answer in {"y", "yes"}
            payload = build_llm_settings_payload(
                provider=llm_client.provider,
                model=llm_client.model_selection,
                base_url="" if llm_client.provider == "local" else str(llm_client.base_url or ""),
                model_path=str(llm_client.model_path or ""),
                api_key=llm_client.api_key if save_key else "",
            )
            config_path = save_llm_settings(payload)
            interaction_history.append({"event": "llm_save", "path": str(config_path), "save_api_key": bool(save_key)})
            print()
            print(f"Saved current LLM session config: {config_path}")
            print(json.dumps(llm_client.status(), ensure_ascii=False, indent=2, default=str))
            print()
            continue
        if lowered.startswith("llm use "):
            parts = raw.split()[2:]
            provider = "openai"
            if parts and parts[0].lower() in {"openai", "gemini", "local"}:
                provider = parts[0].lower()
                parts = parts[1:] or ["auto"]
            if provider == "gemini":
                from .gemini_models import GEMINI_NOTICE
                print(GEMINI_NOTICE)
            if len(parts) != 1:
                print("Usage: llm use <auto|gpt-model> or llm use gemini [model-id]")
                continue
            try:
                candidate = LLMClient(provider=provider, model=parts[0])
            except ValueError as exc:
                print(str(exc))
                continue
            status = candidate.status()
            if status["disable_reason"] == "missing api key" and interactive_stdin:
                entered_key = getpass(f"{status['provider']} API key> ").strip()
                if entered_key:
                    candidate = LLMClient(
                        provider=provider,
                        model=parts[0],
                        api_key=entered_key,
                    )
                    status = candidate.status()
            llm_client = candidate
            interaction_history.append(
                {
                    "event": "llm_use",
                    "provider": status["provider"],
                    "model": status["model"],
                    "enabled": status["enabled"],
                    "disable_reason": status["disable_reason"],
                }
            )
            plan = plan_assistant_tasks(profile, goal=plan.goal, llm_client=llm_client)
            print()
            print(json.dumps(status, ensure_ascii=False, indent=2, default=str))
            print()
            continue
        if lowered in {"help", "?"}:
            interaction_history.append({"event": "show_help"})
            _print_assistant_help()
            continue
        if lowered == "run":
            task = _find_task(plan, None)
        elif lowered.startswith("run "):
            task = _find_task(plan, raw.split(None, 1)[1])
        else:
            task = None

        if task is not None:
            interaction_history.append({"event": "execute", "task": task.key})
            try:
                outcome = execute_assistant_task_with_recovery(
                    task,
                    profile=profile,
                    llm_client=llm_client,
                    goal=plan.goal,
                    recovery_history=recovery_history,
                )
            except Exception as exc:
                print()
                print(f"Execution failed for task '{task.key}': {type(exc).__name__}: {exc}")
                print()
                interaction_history.append({"event": "execution_failed", "task": task.key, "error": f"{type(exc).__name__}: {exc}"})
                continue
            if not outcome.success:
                interaction_history.append(
                    {
                        "event": "execution_failed",
                        "task": task.key,
                        "error": json.dumps(outcome.failure, ensure_ascii=False, default=str),
                        "recovery_attempts": outcome.recovery_attempts,
                    }
                )
                print()
                print("Execution failed after automatic recovery attempts:")
                print(json.dumps({"failure": outcome.failure, "recovery_attempts": outcome.recovery_attempts}, ensure_ascii=False, indent=2, default=str))
                print()
                write_log(
                    executed_task=task.key,
                    execution_summary={
                        "failure": outcome.failure,
                        "recovery_attempts": outcome.recovery_attempts,
                    },
                )
                continue
            summary = outcome.summary or {}
            last_executed_task = task.key
            last_execution_summary = summary
            write_log(executed_task=task.key, execution_summary=summary)
            print()
            print("Execution summary:")
            print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
            _print_result_interpretation(task.key, summary, llm_client=llm_client, active_path=profile.input_path, goal=plan.goal)
            _print_followup_advice(task.key, summary, llm_client=llm_client, active_path=profile.input_path, goal=plan.goal)
            print(f"Session log: {log_path}")
            return 0

        if lowered.startswith("goal "):
            new_goal = raw[5:].strip()
        else:
            new_goal = raw
        interaction_history.append({"event": "goal_update", "goal": new_goal})
        plan = plan_assistant_tasks(profile, goal=new_goal, llm_client=llm_client)
        print()
        print("Replanned tasks:")
        for line in _format_plan_lines(plan):
            print(line)
        print()

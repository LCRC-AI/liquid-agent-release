from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ToolCard:
    key: str
    title: str
    input_types: tuple[str, ...]
    preconditions: tuple[str, ...]
    expected_outputs: tuple[str, ...]
    failure_modes: tuple[str, ...] = ()
    cost: str = "light"
    lightweight: bool = True
    output_hints: tuple[str, ...] = field(default_factory=tuple)


_TOOL_CARDS: dict[str, ToolCard] = {
    "prepare_dataset_archives": ToolCard(
        key="prepare_dataset_archives",
        title="Prepare compressed dataset archives",
        input_types=("tar", "tar.gz", "tgz", "zip"),
        preconditions=("Compressed archive exists",),
        expected_outputs=("archive extraction record", "supported extracted files or explicit skipped-member count"),
        failure_modes=("unsupported archive", "unsafe member path", "corrupt archive"),
        output_hints=("archive_count", "extracted_files", "skipped_members", "archives"),
    ),
    "blood_preprocessing": ToolCard(
        key="blood_preprocessing",
        title="Blood-signal preprocessing",
        input_types=("bed", "bed.gz", "bam", "cram", "vcf", "maf", "coverage track"),
        preconditions=("Raw liquid-biopsy signal input exists", "Compatible preprocessing profile selected"),
        expected_outputs=("preprocessing_summary.json", "cleaned signal tables or explicit blocker"),
        failure_modes=("missing reference", "unsupported assay profile", "empty cleaned output"),
        cost="medium",
        output_hints=("summary_json", "preprocessing_summary", "output_dir", "files_written", "samples_completed"),
    ),
    "blood_encoding": ToolCard(
        key="blood_encoding",
        title="Blood-signal feature encoding",
        input_types=("preprocessed blood signal", "supported raw signal"),
        preconditions=("Compatible encoder exists", "Required local model/reference resources exist"),
        expected_outputs=("feature store", "index.json", "encoding summary"),
        failure_modes=("missing FASTA", "missing model weights", "device unavailable"),
        cost="heavy",
        lightweight=False,
        output_hints=("feature_store", "features_dir", "index_json", "output_dir"),
    ),
    "cohort_pipeline": ToolCard(
        key="cohort_pipeline",
        title="BED cohort pipeline",
        input_types=("BED-like cohort folder",),
        preconditions=("BED-style interval files exist"),
        expected_outputs=("cohort_summary.json", "fragment/CNV-style tables", "report files"),
        failure_modes=("invalid BED rows", "empty cohort"),
        cost="medium",
        output_hints=("run_dir", "cohort_summary", "records"),
    ),
    "cfdna_analysis": ToolCard(
        key="cfdna_analysis",
        title="cfDNA numeric analysis suite",
        input_types=("feature store", "fragmentomics summary", "methylation matrix", "CNV matrix", "signal matrix"),
        preconditions=("At least one downstream cfDNA table or feature store exists"),
        expected_outputs=("cfdna_analysis_summary.json", "numeric CSV/TSV summaries"),
        failure_modes=("unreadable matrix", "insufficient samples", "label mismatch"),
        cost="light",
        output_hints=("summary_json", "analysis_modules", "output_dir", "modules"),
    ),
    "cfdna_visualization": ToolCard(
        key="cfdna_visualization",
        title="cfDNA visualization suite",
        input_types=("feature store", "fragmentomics summary", "methylation matrix", "CNV matrix", "signal matrix"),
        preconditions=("At least one visualizable cfDNA table or feature store exists"),
        expected_outputs=("cfdna_visualisation_summary.json", "PNG figures", "plot-side CSV/TSV tables"),
        failure_modes=("too few samples", "unreadable matrix", "label mismatch"),
        cost="light",
        output_hints=("summary_json", "visualisation_modules", "output_dir", "modules", "figure"),
    ),
    "cfdna_raw_signal_analysis": ToolCard(
        key="cfdna_raw_signal_analysis",
        title="Raw-signal numeric analysis suite",
        input_types=("fragment histograms", "coverage tracks", "region-signal tables", "variant tables", "motif tables"),
        preconditions=("Near-raw signal input exists"),
        expected_outputs=("cfdna_raw_signal_analysis_summary.json", "raw-signal numeric CSV summaries"),
        failure_modes=("unsupported raw table shape", "missing sample identifiers"),
        cost="light",
        output_hints=("summary_json", "raw_signal_modules", "output_dir", "modules", "sample_summary_csv"),
    ),
    "cfdna_raw_signal_visualization": ToolCard(
        key="cfdna_raw_signal_visualization",
        title="Raw-signal visualization suite",
        input_types=("fragment histograms", "coverage tracks", "region-signal tables", "variant tables", "motif tables"),
        preconditions=("Near-raw signal input exists"),
        expected_outputs=("cfdna_raw_signal_summary.json", "raw-signal PNG figures", "plot-side CSV summaries"),
        failure_modes=("unsupported raw table shape", "missing sample identifiers"),
        cost="light",
        output_hints=("summary_json", "raw_signal_modules", "output_dir", "modules", "figure"),
    ),
    "cfdna_browser_track_comparison": ToolCard(
        key="cfdna_browser_track_comparison",
        title="Browser-track follow-up comparison",
        input_types=("first-pass browser-track raw-signal CSV summaries",),
        preconditions=("Track-level and chromosome-level browser-track summary CSVs exist",),
        expected_outputs=(
            "cfdna_browser_track_comparison_summary.json",
            "comparison CSV tables",
            "comparison PNG figures",
            "cfdna_browser_track_comparison_report.md",
        ),
        failure_modes=("missing first-pass summary CSV", "unreadable generated table"),
        cost="light",
        output_hints=("summary_json", "generated_files", "report_md", "figures", "track_metrics_csv"),
    ),
    "liquid_biopsy_method_advisor": ToolCard(
        key="liquid_biopsy_method_advisor",
        title="Liquid-biopsy method advisor",
        input_types=("dataset profile",),
        preconditions=("Dataset has liquid-biopsy inputs or a method question"),
        expected_outputs=("liquid_biopsy_method_advice.json", "liquid_biopsy_method_advice.md"),
        failure_modes=("method registry unavailable"),
        output_hints=("json_path", "markdown_path", "top_methods", "output_dir"),
    ),
    "review_results": ToolCard(
        key="review_results",
        title="Result review",
        input_types=("generated Liquid Agent artifacts",),
        preconditions=("At least one generated artifact exists"),
        expected_outputs=("assistant_review_*.json", "assistant_review_*.txt"),
        failure_modes=("no reviewable outputs"),
        output_hints=("review_json", "review_txt", "artifact_counts"),
    ),
}


def get_tool_card(task_key: str) -> ToolCard | None:
    return _TOOL_CARDS.get(str(task_key or "").strip())


def list_tool_cards() -> list[dict[str, Any]]:
    return [asdict(card) for card in _TOOL_CARDS.values()]


def expected_outputs_for_task(task_key: str) -> list[str]:
    card = get_tool_card(task_key)
    return list(card.expected_outputs) if card else []


_REQUIRED_OUTPUT_KINDS: dict[str, tuple[str, ...]] = {
    "prepare_dataset_archives": ("summary",),
    "blood_preprocessing": ("summary",),
    "blood_encoding": ("feature_store",),
    "cohort_pipeline": ("summary", "table_or_report"),
    "cfdna_analysis": ("summary", "table"),
    "cfdna_visualization": ("summary", "figure_or_table"),
    "cfdna_raw_signal_analysis": ("summary", "table"),
    "cfdna_raw_signal_visualization": ("summary", "figure_or_table"),
    "cfdna_browser_track_comparison": ("summary", "table", "figure_or_table", "report"),
    "liquid_biopsy_method_advisor": ("method_advice",),
    "review_results": ("review",),
}

_OUTPUT_FILE_SUFFIXES = {".json", ".csv", ".tsv", ".txt", ".md", ".png", ".jpg", ".jpeg", ".svg", ".parquet"}


def _output_kinds_from_path(path_value: str) -> set[str]:
    kinds: set[str] = set()
    path = Path(path_value)
    suffix = path.suffix.lower()
    name = path.name.lower()
    parent_text = str(path.parent).lower()
    if suffix == ".json":
        kinds.add("json")
        if "summary" in name:
            kinds.add("summary")
        if name == "liquid_biopsy_method_advice.json":
            kinds.add("method_advice")
        if name.startswith("assistant_review_"):
            kinds.add("review")
    if suffix in {".csv", ".tsv", ".parquet"}:
        kinds.add("table")
        kinds.add("table_or_report")
    if suffix in {".png", ".jpg", ".jpeg", ".svg", ".pdf"}:
        kinds.add("figure")
        kinds.add("figure_or_table")
    if suffix in {".md", ".txt", ".html"}:
        kinds.add("report")
        kinds.add("table_or_report")
        if "liquid_biopsy_method_advice" in name:
            kinds.add("method_advice")
        if name.startswith("assistant_review_") or "/assistant/reviews" in parent_text:
            kinds.add("review")
    if "features" in parent_text or "feature" in name or name == "index.json":
        kinds.add("feature_store")
    return kinds


def _summary_output_kinds(task_key: str, summary: dict[str, Any]) -> set[str]:
    kinds: set[str] = set()
    if not summary:
        return kinds
    if any(key in summary and summary.get(key) not in (None, "", [], {}) for key in ("summary_json", "cohort_summary", "preprocessing_summary")):
        kinds.add("summary")
    if "modules" in summary or "analysis_modules" in summary or "raw_signal_modules" in summary or "visualisation_modules" in summary:
        kinds.add("summary")
    if any(key in summary and summary.get(key) not in (None, "", [], {}) for key in ("sample_summary_csv", "table_csv", "tables", "records", "files_written")):
        kinds.add("table")
        kinds.add("table_or_report")
    if any(key in summary and summary.get(key) not in (None, "", [], {}) for key in ("figure", "figures", "plot", "plots")):
        kinds.add("figure")
        kinds.add("figure_or_table")
    if any(key in summary and summary.get(key) not in (None, "", [], {}) for key in ("json_path", "markdown_path", "top_methods")):
        kinds.add("method_advice")
    if any(key in summary and summary.get(key) not in (None, "", [], {}) for key in ("review_json", "review_txt", "artifact_counts")):
        kinds.add("review")
    if any(key in summary and summary.get(key) not in (None, "", [], {}) for key in ("feature_store", "features_dir", "index_json")):
        kinds.add("feature_store")
    if task_key == "prepare_dataset_archives" and int(summary.get("archive_count") or 0) > 0:
        kinds.add("summary")
    return kinds


def _kind_satisfied(required: str, actual: set[str]) -> bool:
    if required == "figure_or_table":
        return bool(actual & {"figure", "table", "figure_or_table"})
    if required == "table_or_report":
        return bool(actual & {"table", "report", "table_or_report"})
    return required in actual


def _walk_summary_paths(value: Any, out: list[str], seen: set[str], *, limit: int = 80) -> None:
    if len(out) >= limit:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key).lower()
            if any(token in key_text for token in ("path", "file", "json", "csv", "tsv", "figure", "plot", "dir")):
                _walk_summary_paths(item, out, seen, limit=limit)
            elif isinstance(item, (dict, list, tuple, set)):
                _walk_summary_paths(item, out, seen, limit=limit)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            _walk_summary_paths(item, out, seen, limit=limit)
            if len(out) >= limit:
                break
    elif isinstance(value, (str, Path)):
        text = str(value).strip()
        if not text or text in seen:
            return
        suffix = Path(text).suffix.lower()
        if suffix in _OUTPUT_FILE_SUFFIXES or suffix == "":
            seen.add(text)
            out.append(text)


def _sample_output_directory_files(path: Path, *, limit: int = 80, max_depth: int = 4) -> list[str]:
    """Return a bounded sample of real artifacts under an output directory.

    Tool summaries often report only `output_dir` or `run_dir`. A directory
    alone should not satisfy a ToolCard, but real summary/table/figure/report
    files inside that directory should count. The walk is intentionally bounded
    to avoid traversing large mounted datasets during verification.
    """

    if not path.is_dir():
        return []
    out: list[str] = []
    root_depth = len(path.parts)
    try:
        walker = os.walk(path)
        for root, dirs, files in walker:
            depth = len(Path(root).parts) - root_depth
            if depth >= max_depth:
                dirs[:] = []
            dirs[:] = sorted(name for name in dirs if not name.startswith((".", "__")))[:24]
            for name in sorted(files):
                if len(out) >= limit:
                    return out
                if name.startswith((".", "._")):
                    continue
                candidate = Path(root) / name
                if candidate.suffix.lower() not in _OUTPUT_FILE_SUFFIXES:
                    continue
                out.append(str(candidate))
    except OSError:
        return out
    return out


def verify_task_outputs(task_key: str, summary: dict[str, Any] | None, generated_files: list[str] | None = None) -> dict[str, Any]:
    """Best-effort post-run verification grounded in a task's ToolCard.

    This deliberately reports warnings instead of throwing: many external tools
    have heterogeneous output contracts, and the executor should finish by
    recording a blocker rather than hiding generated partial outputs.
    """
    card = get_tool_card(task_key)
    summary = summary or {}
    generated = list(generated_files or [])
    seen = set(generated)
    _walk_summary_paths(summary, generated, seen)
    existing: list[str] = []
    sampled_from_dirs: list[str] = []
    for item in generated:
        try:
            path = Path(item).expanduser()
            if path.is_file():
                existing.append(str(path))
            elif path.is_dir():
                sampled_from_dirs.extend(_sample_output_directory_files(path))
        except Exception:
            continue
    existing.extend(item for item in sampled_from_dirs if item not in existing)
    hints_hit: list[str] = []
    if card is not None:
        for hint in card.output_hints:
            if hint in summary and summary.get(hint) not in (None, "", [], {}):
                hints_hit.append(hint)
    actual_kinds = _summary_output_kinds(task_key, summary)
    for item in existing:
        actual_kinds.update(_output_kinds_from_path(item))
    required_kinds = list(_REQUIRED_OUTPUT_KINDS.get(task_key, ()))
    missing_kinds = [kind for kind in required_kinds if not _kind_satisfied(kind, actual_kinds)]
    useful_artifact_detected = bool(existing or (actual_kinds - {"summary"}))
    status = "unknown"
    warnings: list[str] = []
    if card is None:
        status = "not_registered"
    elif not hints_hit and not existing and not actual_kinds:
        status = "warning"
        warnings.append("No expected output path, output kind, or summary key was detected for this task result.")
    elif missing_kinds:
        status = "pass_with_warnings" if (existing or hints_hit or actual_kinds) else "warning"
        warnings.append(
            "Task result is missing expected output kind(s): " + ", ".join(missing_kinds) + "."
        )
    elif task_key == "prepare_dataset_archives" and int(summary.get("archive_count") or 0) > 0:
        status = "pass_with_warnings"
        warnings.append("Archive task produced an execution record but no file path was reported in the task summary.")
    else:
        status = "pass"
    return {
        "task_key": task_key,
        "tool_card": asdict(card) if card else None,
        "status": status,
        "expected_outputs": list(card.expected_outputs) if card else [],
        "actual_outputs": existing[:80],
        "required_output_kinds": required_kinds,
        "actual_output_kinds": sorted(actual_kinds),
        "missing_output_kinds": missing_kinds,
        "useful_artifact_detected": useful_artifact_detected,
        "summary_keys_hit": hints_hit,
        "warnings": warnings,
    }

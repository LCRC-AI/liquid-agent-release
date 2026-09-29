from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .data_state import build_liquid_biopsy_data_state
from .feature_book import build_analysis_concept_novelty_key, build_analysis_concepts_from_results, evaluate_feature_contracts
from .result_signals import extract_result_signals


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_read_json(path: Path) -> Any | None:
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace")[:2_000_000])
    except Exception:
        return None


def _iter_generated_artifacts(dataset_root: Path, *, limit: int = 500) -> list[Path]:
    roots = [
        dataset_root / "assistant",
        dataset_root / "analysis",
        dataset_root / "visualisation",
        dataset_root / "visualization",
        dataset_root / "preprocessing",
        dataset_root / "runs",
        dataset_root / "features",
    ]
    suffixes = {".json", ".csv", ".tsv", ".txt", ".md", ".png", ".jpg", ".jpeg", ".svg", ".parquet"}
    out: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if len(out) >= limit:
                return out
            if not path.is_file() or path.name.startswith((".", "._")):
                continue
            if path.suffix.lower() not in suffixes:
                continue
            key = str(path.resolve())
            if key in seen:
                continue
            seen.add(key)
            out.append(path.resolve())
    return sorted(out, key=lambda item: item.stat().st_mtime if item.exists() else 0.0, reverse=True)


def _table_preview(path: Path) -> dict[str, Any] | None:
    suffix = path.suffix.lower()
    if suffix not in {".csv", ".tsv"}:
        return None
    delimiter = "\t" if suffix == ".tsv" else ","
    try:
        with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.reader(handle, delimiter=delimiter)
            header = next(reader, [])
            rows_seen = 0
            for _row in reader:
                rows_seen += 1
                if rows_seen >= 200:
                    break
    except Exception:
        return None
    return {
        "path": str(path),
        "columns": header[:20],
        "previewed_rows": rows_seen,
        "column_count": len(header),
    }


def _summary_json_insight(path: Path, payload: Any) -> dict[str, Any]:
    modules: list[str] = []
    outliers: list[str] = []
    warnings: list[str] = []
    counts: dict[str, Any] = {}

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            mods = value.get("modules")
            if isinstance(mods, dict):
                for key in mods.keys():
                    text = str(key)
                    if text and text not in modules:
                        modules.append(text)
            for key, item in value.items():
                key_text = str(key).lower()
                if key_text in {"outlier_samples", "outliers"} and isinstance(item, list):
                    for sample in item[:20]:
                        text = str(sample)
                        if text not in outliers:
                            outliers.append(text)
                if key_text in {"warnings", "warning"}:
                    if isinstance(item, list):
                        warnings.extend(str(x) for x in item[:10])
                    elif item:
                        warnings.append(str(item))
                if key_text in {"samples", "n_samples", "features", "feature_count", "bins", "rows", "columns"}:
                    counts[str(key)] = item
                if isinstance(item, (dict, list)):
                    walk(item)
        elif isinstance(value, list):
            for item in value[:20]:
                if isinstance(item, (dict, list)):
                    walk(item)

    walk(payload)
    return {
        "path": str(path),
        "modules": modules[:20],
        "outlier_samples": outliers[:20],
        "warnings": warnings[:20],
        "counts": counts,
    }


def _method_advice_insight(path: Path, payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    methods = [item for item in payload.get("methods") or [] if isinstance(item, dict)]
    if not methods and "top_methods" not in payload:
        return None
    top_methods = []
    ready_methods = []
    resource_limited = []
    fallback_methods = []
    for method in methods[:12]:
        title = str(method.get("title") or method.get("key") or "").strip()
        key = str(method.get("key") or title).strip()
        availability = str(method.get("availability") or "unknown").strip()
        row = {
            "key": key,
            "title": title or key,
            "availability": availability,
            "signal_family": str(method.get("signal_family") or ""),
            "maturity": str(method.get("maturity") or ""),
            "missing_required": [str(item) for item in method.get("missing_required") or [] if str(item).strip()][:8],
            "external_missing": [str(item) for item in method.get("external_missing") or [] if str(item).strip()][:8],
            "internal_fallback": str(method.get("internal_fallback") or "").strip(),
        }
        top_methods.append(row)
        if availability in {"ready", "external_runtime_ready"}:
            ready_methods.append(row)
        if row["missing_required"] or row["external_missing"] or availability in {
            "external_runtime_needs_resources",
            "missing_external_tools",
            "partial",
        }:
            resource_limited.append(row)
        if row["internal_fallback"]:
            fallback_methods.append(row)
    fallback_defaults = [str(item) for item in payload.get("internal_defaults") or [] if str(item).strip()]
    groups = payload.get("detected_groups") if isinstance(payload.get("detected_groups"), dict) else {}
    detected_focus = sorted(
        {
            str(value)
            for values in (groups or {}).values()
            if isinstance(values, list)
            for value in values
            if str(value).strip()
        }
    )
    return {
        "path": str(path),
        "query": str(payload.get("query") or ""),
        "method_count": len(methods),
        "detected_focus": detected_focus[:20],
        "top_methods": top_methods[:8],
        "ready_methods": ready_methods[:6],
        "resource_limited_methods": resource_limited[:6],
        "fallback_methods": fallback_methods[:6],
        "internal_defaults": fallback_defaults[:8],
    }


def _profile_count(profile: Any, attr: str) -> int:
    return len(getattr(profile, attr, []) or [])


def _has_direct_liquid_input(profile: Any) -> bool:
    return any(
        _profile_count(profile, attr)
        for attr in (
            "blood_candidates",
            "cfdna_feature_dirs",
            "blood_feature_dirs",
            "frag_dirs",
            "meth_summary_files",
            "cnv_dirs",
            "coverage_inputs",
            "variant_inputs",
            "region_signal_tables",
            "cnv_matrix_tables",
            "methylation_matrix_tables",
            "signal_matrix_tables",
            "browser_track_inputs",
        )
    )


def _verification_issues(executed_runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for run in executed_runs:
        if not isinstance(run, dict):
            continue
        verification = run.get("verification")
        if not isinstance(verification, dict):
            continue
        task_key = str(run.get("task_key") or verification.get("task_key") or "").strip()
        status = str(verification.get("status") or "").strip()
        missing = [str(item) for item in verification.get("missing_output_kinds") or [] if str(item).strip()]
        warnings = [str(item) for item in verification.get("warnings") or [] if str(item).strip()]
        useful = bool(verification.get("useful_artifact_detected", True))
        if not missing and not warnings and status in {"", "pass"} and useful:
            continue
        if status == "pass" and not missing and useful:
            continue
        issues.append(
            {
                "task_key": task_key,
                "status": status or "unknown",
                "missing_output_kinds": missing,
                "warnings": warnings[:4],
                "useful_artifact_detected": useful,
            }
        )
    return issues


def _problem_task_details(
    failed_runs: list[dict[str, Any]],
    verification_issues: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    details: dict[str, dict[str, Any]] = {}
    for run in failed_runs:
        if not isinstance(run, dict):
            continue
        task_key = str(run.get("task_key") or "").strip()
        if not task_key:
            continue
        row = details.setdefault(
            task_key,
            {
                "task_key": task_key,
                "problem_types": [],
                "messages": [],
                "missing_output_kinds": [],
                "warnings": [],
            },
        )
        if "failed" not in row["problem_types"]:
            row["problem_types"].append("failed")
        message = str(run.get("message") or "").strip()
        if message:
            row["messages"].append(message)
        category = str(run.get("category") or "").strip()
        if category:
            row["messages"].append(f"failure category: {category}")
    for issue in verification_issues:
        if not isinstance(issue, dict):
            continue
        task_key = str(issue.get("task_key") or "").strip()
        if not task_key:
            continue
        row = details.setdefault(
            task_key,
            {
                "task_key": task_key,
                "problem_types": [],
                "messages": [],
                "missing_output_kinds": [],
                "warnings": [],
            },
        )
        if "verification_incomplete" not in row["problem_types"]:
            row["problem_types"].append("verification_incomplete")
        row["missing_output_kinds"].extend(
            str(item) for item in issue.get("missing_output_kinds") or [] if str(item).strip()
        )
        row["warnings"].extend(str(item) for item in issue.get("warnings") or [] if str(item).strip())
        if not bool(issue.get("useful_artifact_detected", True)):
            row["messages"].append("no useful generated artifact was detected")
    for row in details.values():
        row["messages"] = list(dict.fromkeys(row["messages"]))[:8]
        row["missing_output_kinds"] = list(dict.fromkeys(row["missing_output_kinds"]))[:8]
        row["warnings"] = list(dict.fromkeys(row["warnings"]))[:8]
    return details


def _ledger_run_history(dataset_root: Path, *, limit: int = 200) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load persisted run records so result evaluation survives restarts.

    The active autopilot loop passes in-memory executed/failed runs, but a new
    shell or Web session may only have `assistant/ledger/run_*.json`. Reading
    those records keeps concept action state persistent without adding UI state.
    """

    ledger_root = dataset_root / "assistant" / "ledger"
    if not ledger_root.exists():
        return [], []
    completed: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    for path in sorted(ledger_root.glob("run_*.json"))[-limit:]:
        payload = _safe_read_json(path)
        if not isinstance(payload, dict):
            continue
        task_key = str(payload.get("task_key") or "").strip()
        if not task_key:
            continue
        status = str(payload.get("status") or "").strip().lower()
        record = {
            "run_id": payload.get("run_id") or path.stem,
            "ledger_path": str(path),
            "task_key": task_key,
            "title": payload.get("title") or task_key,
            "status": status or "completed",
            "summary": payload.get("summary") if isinstance(payload.get("summary"), dict) else {},
            "generated_files": payload.get("generated_files") if isinstance(payload.get("generated_files"), list) else [],
            "verification": payload.get("verification") if isinstance(payload.get("verification"), dict) else {},
            "failure": payload.get("failure") if isinstance(payload.get("failure"), dict) else None,
            "recovery_attempts": payload.get("recovery_attempts") if isinstance(payload.get("recovery_attempts"), list) else [],
            "round_index": payload.get("round_index"),
        }
        if status in {"failed", "blocked", "cancelled", "canceled"}:
            failed.append(record)
        else:
            completed.append(record)
    return completed, failed


def _run_record_identity(run: dict[str, Any]) -> tuple[str, str, str]:
    run_id = str(run.get("run_id") or "").strip()
    ledger_path = str(run.get("ledger_path") or "").strip()
    task_key = str(run.get("task_key") or "").strip()
    round_index = str(run.get("round_index") if run.get("round_index") is not None else "")
    return (run_id, ledger_path, f"{task_key}:{round_index}")


def _merge_run_records(*groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for group in groups:
        for run in group:
            if not isinstance(run, dict):
                continue
            identity = _run_record_identity(run)
            if identity in seen:
                continue
            seen.add(identity)
            out.append(run)
    return out


def _concept_state_record(
    concept: dict[str, Any],
    *,
    lifecycle_stage: str,
    execution_status: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    record = dict(concept)
    record["lifecycle_stage"] = lifecycle_stage
    record["execution_status"] = execution_status
    if extra:
        record.update(extra)
    return record


def _verification_state_for_tasks(
    task_keys: list[str],
    executed_runs: list[dict[str, Any]],
) -> dict[str, Any]:
    task_key_set = set(task_keys)
    matched_runs = [
        run
        for run in executed_runs
        if isinstance(run, dict) and str(run.get("task_key") or "").strip() in task_key_set
    ]
    statuses: list[str] = []
    missing: list[str] = []
    warnings: list[str] = []
    actual_outputs: list[str] = []
    for run in matched_runs:
        verification = run.get("verification") if isinstance(run.get("verification"), dict) else {}
        status = str(verification.get("status") or "").strip()
        if status:
            statuses.append(status)
        missing.extend(str(item) for item in verification.get("missing_output_kinds") or [] if str(item).strip())
        warnings.extend(str(item) for item in verification.get("warnings") or [] if str(item).strip())
        actual_outputs.extend(str(item) for item in verification.get("actual_outputs") or [] if str(item).strip())

    if not matched_runs:
        verification_status = "not_verified"
    elif statuses and all(status == "pass" for status in statuses) and not missing:
        verification_status = "verified"
    elif missing or warnings or any(status in {"warning", "pass_with_warnings"} for status in statuses):
        verification_status = "needs_review"
    elif statuses:
        verification_status = "recorded_without_full_contract"
    else:
        verification_status = "actioned_without_verification_record"

    return {
        "verification_status": verification_status,
        "verification_task_statuses": statuses[:8],
        "missing_output_kinds": list(dict.fromkeys(missing))[:8],
        "verification_warnings": list(dict.fromkeys(warnings))[:8],
        "actual_outputs": list(dict.fromkeys(actual_outputs))[:12],
    }


def _actioned_analysis_concepts(
    analysis_concepts: list[dict[str, Any]],
    executed_runs: list[dict[str, Any]],
    *,
    problem_task_keys: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Map result-driven concepts to successful task families already run.

    Concepts describe professional follow-up questions; this audit field records
    when the run actually exercised one of their recommended task families.
    """

    problem_task_keys = set(problem_task_keys or set())
    executed_keys: list[str] = []
    for run in executed_runs:
        if not isinstance(run, dict):
            continue
        task_key = str(run.get("task_key") or "").strip()
        status = str(run.get("status") or "").strip().lower()
        if not task_key or status in {"failed", "blocked", "cancelled", "canceled"}:
            continue
        if task_key in problem_task_keys:
            continue
        if task_key not in executed_keys:
            executed_keys.append(task_key)

    if not executed_keys:
        return []

    actioned: list[dict[str, Any]] = []
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for concept in analysis_concepts:
        if not isinstance(concept, dict):
            continue
        recommended = [
            str(item).strip()
            for item in concept.get("recommended_task_keys") or []
            if str(item).strip()
        ]
        matched = [task_key for task_key in recommended if task_key in executed_keys]
        if not matched:
            continue
        novelty_key = str(concept.get("novelty_key") or concept.get("concept_id") or "").strip()
        identity = (novelty_key, tuple(matched))
        if identity in seen:
            continue
        seen.add(identity)
        verification_state = _verification_state_for_tasks(matched, executed_runs)
        actioned.append(
            _concept_state_record(
                concept,
                lifecycle_stage="actioned",
                execution_status="task_completed",
                extra={
                    "actioned_by_task_keys": matched,
                    **verification_state,
                },
            )
        )
    return actioned


def _pending_analysis_concepts(
    analysis_concepts: list[dict[str, Any]],
    actioned_analysis_concepts: list[dict[str, Any]],
    blocked_analysis_concepts: list[dict[str, Any]] | None = None,
    *,
    problem_task_details: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    actioned_keys = {
        str(item.get("novelty_key") or item.get("concept_id") or "").strip()
        for item in actioned_analysis_concepts
        if isinstance(item, dict) and str(item.get("novelty_key") or item.get("concept_id") or "").strip()
    }
    blocked_keys = {
        str(item.get("novelty_key") or item.get("concept_id") or "").strip()
        for item in (blocked_analysis_concepts or [])
        if isinstance(item, dict) and str(item.get("novelty_key") or item.get("concept_id") or "").strip()
    }
    problem_task_details = problem_task_details or {}
    problem_task_keys = set(problem_task_details)
    pending: list[dict[str, Any]] = []
    for concept in analysis_concepts:
        concept_key = str(concept.get("novelty_key") or concept.get("concept_id") or "").strip()
        if concept_key in actioned_keys or concept_key in blocked_keys:
            continue
        recommended = [str(item).strip() for item in concept.get("recommended_task_keys") or [] if str(item).strip()]
        available_recommended = [task_key for task_key in recommended if task_key not in problem_task_keys]
        blocked_task_keys = [task_key for task_key in recommended if task_key in problem_task_keys]
        extra: dict[str, Any] = {}
        execution_status = "awaiting_ready_task"
        if blocked_task_keys:
            extra["blocked_task_keys"] = blocked_task_keys
            extra["blocked_task_details"] = {
                task_key: problem_task_details[task_key] for task_key in blocked_task_keys if task_key in problem_task_details
            }
            if available_recommended:
                execution_status = "awaiting_alternative_task"
                extra["recommended_task_keys"] = available_recommended
                extra["refined_task_sequence"] = available_recommended
        pending.append(
            _concept_state_record(
                concept,
                lifecycle_stage="pending_execution",
                execution_status=execution_status,
                extra=extra,
            )
        )
    return pending


def _blocked_analysis_concepts(
    analysis_concepts: list[dict[str, Any]],
    actioned_analysis_concepts: list[dict[str, Any]],
    *,
    problem_task_details: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    if not problem_task_details:
        return []
    actioned_keys = {
        str(item.get("novelty_key") or item.get("concept_id") or "").strip()
        for item in actioned_analysis_concepts
        if isinstance(item, dict) and str(item.get("novelty_key") or item.get("concept_id") or "").strip()
    }
    problem_task_keys = set(problem_task_details)
    blocked: list[dict[str, Any]] = []
    for concept in analysis_concepts:
        if not isinstance(concept, dict):
            continue
        concept_key = str(concept.get("novelty_key") or concept.get("concept_id") or "").strip()
        if concept_key in actioned_keys:
            continue
        recommended = [str(item).strip() for item in concept.get("recommended_task_keys") or [] if str(item).strip()]
        if not recommended:
            continue
        blocked_task_keys = [task_key for task_key in recommended if task_key in problem_task_keys]
        if not blocked_task_keys or len(blocked_task_keys) < len(recommended):
            continue
        blocked.append(
            _concept_state_record(
                concept,
                lifecycle_stage="blocked",
                execution_status="blocked_by_failed_or_incomplete_tasks",
                extra={
                    "blocked_task_keys": blocked_task_keys,
                    "blocked_task_details": {
                        task_key: problem_task_details[task_key]
                        for task_key in blocked_task_keys
                        if task_key in problem_task_details
                    },
                    "recommended_task_keys": [],
                    "refined_task_sequence": [],
                },
            )
        )
    return blocked


def _minimum_contract(profile: Any, artifacts: list[Path]) -> list[dict[str, Any]]:
    artifact_names = {path.name for path in artifacts}
    contracts: list[dict[str, Any]] = []
    if _profile_count(profile, "compressed_archives"):
        contracts.append(
            {
                "data_situation": "compressed archives",
                "required_outputs": ["archive inventory", "extraction or explicit skipped-member record"],
                "satisfied": bool(getattr(profile, "archive_manifest_files", []) or any(name.startswith("run_") for name in artifact_names)),
                "evidence": list(getattr(profile, "archive_manifest_files", []) or [])[:5],
                "blocker": "Run archive preparation if no supported extracted files are visible yet." if not _has_direct_liquid_input(profile) else "",
            }
        )
    raw_signal_present = any(
        _profile_count(profile, attr)
        for attr in (
            "frag_dirs",
            "cnv_dirs",
            "coverage_inputs",
            "variant_inputs",
            "region_signal_tables",
            "end_motif_tables",
            "browser_track_inputs",
        )
    )
    if raw_signal_present:
        contracts.append(
            {
                "data_situation": "raw or near-raw signal",
                "required_outputs": ["numeric summary", "at least one visualization when drawable", "QC summary"],
                "satisfied": bool(getattr(profile, "cfdna_raw_signal_analysis_summary_files", []) or getattr(profile, "cfdna_raw_signal_summary_files", [])),
                "evidence": list(getattr(profile, "cfdna_raw_signal_analysis_summary_files", []) or [])[:5]
                + list(getattr(profile, "cfdna_raw_signal_summary_files", []) or [])[:5],
                "blocker": "Run raw-signal numeric analysis and visualization before interpreting signal structure." if not (getattr(profile, "cfdna_raw_signal_analysis_summary_files", []) or getattr(profile, "cfdna_raw_signal_summary_files", [])) else "",
            }
        )
    matrix_present = any(_profile_count(profile, attr) for attr in ("cnv_matrix_tables", "methylation_matrix_tables", "signal_matrix_tables"))
    if matrix_present:
        contracts.append(
            {
                "data_situation": "tabular signal matrix",
                "required_outputs": ["sample summary", "feature summary", "heatmap or projection"],
                "satisfied": bool(getattr(profile, "cfdna_analysis_summary_files", []) or getattr(profile, "visualization_summary_files", [])),
                "evidence": list(getattr(profile, "cfdna_analysis_summary_files", []) or [])[:5]
                + list(getattr(profile, "visualization_summary_files", []) or [])[:5],
                "blocker": "Run cfDNA analysis and visualization suites for the matrix inputs." if not (getattr(profile, "cfdna_analysis_summary_files", []) or getattr(profile, "visualization_summary_files", [])) else "",
            }
        )
    if _profile_count(profile, "variant_inputs"):
        contracts.append(
            {
                "data_situation": "variant table",
                "required_outputs": ["VAF summary", "gene/sample summary", "VAF plot"],
                "satisfied": bool(getattr(profile, "cfdna_raw_signal_analysis_summary_files", []) or getattr(profile, "cfdna_raw_signal_summary_files", [])),
                "evidence": list(getattr(profile, "cfdna_raw_signal_analysis_summary_files", []) or [])[:5]
                + list(getattr(profile, "cfdna_raw_signal_summary_files", []) or [])[:5],
                "blocker": "Run variant-aware raw-signal summaries/plots." if not (getattr(profile, "cfdna_raw_signal_analysis_summary_files", []) or getattr(profile, "cfdna_raw_signal_summary_files", [])) else "",
            }
        )
    if any(_profile_count(profile, attr) for attr in ("cfdna_feature_dirs", "blood_feature_dirs")):
        contracts.append(
            {
                "data_situation": "encoded feature store",
                "required_outputs": ["analysis summary", "projection or heatmap", "review report"],
                "satisfied": bool(getattr(profile, "cfdna_analysis_summary_files", []) or getattr(profile, "visualization_summary_files", [])),
                "evidence": list(getattr(profile, "cfdna_analysis_summary_files", []) or [])[:5]
                + list(getattr(profile, "visualization_summary_files", []) or [])[:5],
                "blocker": "Run downstream analysis/visualization from existing feature stores." if not (getattr(profile, "cfdna_analysis_summary_files", []) or getattr(profile, "visualization_summary_files", [])) else "",
            }
        )
    if not contracts:
        contracts.append(
            {
                "data_situation": "no supported analyzable input detected",
                "required_outputs": ["blocker report with concrete missing input"],
                "satisfied": bool(getattr(profile, "assistant_review_files", []) or artifacts),
                "evidence": list(getattr(profile, "assistant_review_files", []) or [])[:5],
                "blocker": "No supported liquid-biopsy input, feature store, or signal matrix is visible yet.",
            }
        )
    return contracts


def _minimum_output_gaps_from_state(data_state: dict[str, Any]) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = []
    for item in data_state.get("minimum_output_gaps") or []:
        if not isinstance(item, dict):
            continue
        situation = str(item.get("data_situation") or "current data").strip() or "current data"
        missing = [str(value).strip() for value in item.get("missing_outputs") or [] if str(value).strip()]
        task_keys = [str(value).strip() for value in item.get("recommended_task_keys") or [] if str(value).strip()]
        blocker = str(item.get("blocker") or "").strip()
        if not missing and not blocker:
            continue
        gaps.append(
            {
                "data_situation": situation,
                "missing_outputs": missing,
                "blocker": blocker,
                "recommended_task_keys": task_keys,
            }
        )
    return gaps


def _minimum_gap_followup(gap: dict[str, Any]) -> str:
    situation = str(gap.get("data_situation") or "current data").strip() or "current data"
    missing = [str(value).strip() for value in gap.get("missing_outputs") or [] if str(value).strip()]
    task_keys = [str(value).strip() for value in gap.get("recommended_task_keys") or [] if str(value).strip()]
    missing_text = ", ".join(missing[:4]) if missing else "required analysis output"
    task_text = f" via `{task_keys[0]}`" if task_keys else ""
    return f"complete minimum output for {situation}: {missing_text}{task_text}"


def evaluate_project_results(
    profile: Any,
    *,
    executed_runs: list[dict[str, Any]] | None = None,
    failed_runs: list[dict[str, Any]] | None = None,
    latest_task_key: str | None = None,
) -> dict[str, Any]:
    dataset_root = Path(getattr(profile, "dataset_root", getattr(profile, "input_path", "."))).expanduser().resolve()
    ledger_executed_runs, ledger_failed_runs = _ledger_run_history(dataset_root)
    artifacts = _iter_generated_artifacts(dataset_root)
    summary_paths = [path for path in artifacts if path.suffix.lower() == ".json" and "summary" in path.name.lower()]
    summary_insights = []
    summary_payloads: list[tuple[Path, Any]] = []
    module_names: list[str] = []
    outliers: list[str] = []
    warnings: list[str] = []
    for path in summary_paths[:30]:
        payload = _safe_read_json(path)
        if payload is None:
            continue
        summary_payloads.append((path, payload))
        insight = _summary_json_insight(path, payload)
        summary_insights.append(insight)
        for name in insight["modules"]:
            if name not in module_names:
                module_names.append(name)
        for sample in insight["outlier_samples"]:
            if sample not in outliers:
                outliers.append(sample)
        warnings.extend(insight["warnings"])
    table_previews = [preview for path in artifacts[:80] if (preview := _table_preview(path)) is not None]
    method_advice_insights: list[dict[str, Any]] = []
    for path in [item for item in artifacts if item.name == "liquid_biopsy_method_advice.json"][:12]:
        payload = _safe_read_json(path)
        insight = _method_advice_insight(path, payload)
        if insight is not None:
            method_advice_insights.append(insight)
    figure_count = sum(1 for path in artifacts if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".svg"})
    table_count = sum(1 for path in artifacts if path.suffix.lower() in {".csv", ".tsv", ".parquet"})
    report_count = sum(1 for path in artifacts if path.suffix.lower() in {".md", ".txt"})
    failed_runs = _merge_run_records(ledger_failed_runs, list(failed_runs or []))
    executed_runs = _merge_run_records(ledger_executed_runs, list(executed_runs or []))
    verification_issues = _verification_issues(executed_runs)
    problem_task_details = _problem_task_details(failed_runs, verification_issues)
    problem_task_keys = set(problem_task_details)
    feature_contracts = evaluate_feature_contracts(profile, artifacts, module_names=module_names)
    data_state = build_liquid_biopsy_data_state(profile, artifacts=artifacts)
    minimum_output_gaps = _minimum_output_gaps_from_state(data_state)
    result_signals = extract_result_signals(
        dataset_root=dataset_root,
        summary_payloads=summary_payloads,
        artifacts=artifacts,
    )
    analysis_concepts = build_analysis_concepts_from_results(
        result_signals=result_signals,
        feature_contracts=feature_contracts,
    )
    actioned_analysis_concepts = _actioned_analysis_concepts(
        analysis_concepts,
        executed_runs,
        problem_task_keys=problem_task_keys,
    )
    blocked_analysis_concepts = _blocked_analysis_concepts(
        analysis_concepts,
        actioned_analysis_concepts,
        problem_task_details=problem_task_details,
    )
    pending_analysis_concepts = _pending_analysis_concepts(
        analysis_concepts,
        actioned_analysis_concepts,
        blocked_analysis_concepts,
        problem_task_details=problem_task_details,
    )
    actioned_concept_keys = {
        str(item.get("novelty_key") or item.get("concept_id") or "").strip()
        for item in actioned_analysis_concepts
        if isinstance(item, dict) and str(item.get("novelty_key") or item.get("concept_id") or "").strip()
    }

    main_findings: list[str] = []
    if getattr(profile, "compressed_archives", None):
        main_findings.append(f"{len(profile.compressed_archives)} compressed archive(s) detected.")
    if _has_direct_liquid_input(profile):
        main_findings.append("Analyzable liquid-biopsy inputs or derived signal tables are visible in the current scan.")
    if data_state.get("signal_families"):
        main_findings.append("Data state includes signal families: " + ", ".join(data_state["signal_families"][:8]) + ".")
    if summary_insights:
        main_findings.append(f"{len(summary_insights)} structured summary JSON file(s) were parsed for result content.")
    if table_count:
        main_findings.append(f"{table_count} generated table-like artifact(s) are available for audit.")
    if figure_count:
        main_findings.append(f"{figure_count} generated figure artifact(s) are available for visual review.")
    if module_names:
        main_findings.append("Reported modules include: " + ", ".join(module_names[:8]) + ("..." if len(module_names) > 8 else "."))
    if outliers:
        main_findings.append("Potential outlier samples were reported: " + ", ".join(outliers[:8]) + ("..." if len(outliers) > 8 else "."))
    if result_signals:
        signal_bits = []
        for signal in result_signals[:5]:
            kind = str(signal.get("kind") or "signal").replace("_", " ")
            modality = str(signal.get("modality") or "liquid biopsy").replace("_", " ")
            signal_bits.append(f"{modality} {kind}")
        main_findings.append("Content-derived result signals detected: " + ", ".join(signal_bits) + ".")
    if pending_analysis_concepts:
        concept_bits = [
            str(item.get("question") or item.get("concept_id") or "analysis concept")
            for item in pending_analysis_concepts[:4]
            if isinstance(item, dict)
        ]
        if concept_bits:
            main_findings.append("Result-driven analysis concepts pending: " + " | ".join(concept_bits) + ".")
    if actioned_analysis_concepts:
        actioned_bits = [
            str(item.get("question") or item.get("concept_id") or "analysis concept")
            for item in actioned_analysis_concepts[:4]
            if isinstance(item, dict)
        ]
        if actioned_bits:
            main_findings.append("Result-driven analysis concepts actioned: " + " | ".join(actioned_bits) + ".")
    if blocked_analysis_concepts:
        blocked_bits = [
            str(item.get("question") or item.get("concept_id") or "analysis concept")
            for item in blocked_analysis_concepts[:4]
            if isinstance(item, dict)
        ]
        if blocked_bits:
            main_findings.append("Result-driven analysis concepts blocked by failed or incomplete tasks: " + " | ".join(blocked_bits) + ".")
    if method_advice_insights:
        latest_advice = method_advice_insights[0]
        top_titles = [str(item.get("title") or item.get("key")) for item in latest_advice.get("top_methods") or [] if item]
        focus = [str(item) for item in latest_advice.get("detected_focus") or [] if str(item).strip()]
        main_findings.append(
            "Method-advice report parsed"
            + (f" for focus: {', '.join(focus[:6])}" if focus else "")
            + (f"; top methods include {', '.join(top_titles[:5])}." if top_titles else ".")
        )
        resource_limited = [str(item.get("title") or item.get("key")) for item in latest_advice.get("resource_limited_methods") or [] if item]
        if resource_limited:
            main_findings.append(
                "Some recommended optional methods still need external tools, model files, references, or assay-specific resources: "
                + ", ".join(resource_limited[:5])
                + "."
            )
    satisfied_features = [
        str(item.get("title") or item.get("key"))
        for item in feature_contracts
        if str(item.get("status") or "") == "satisfied"
    ]
    pending_features = [
        str(item.get("title") or item.get("key"))
        for item in feature_contracts
        if str(item.get("status") or "") == "pending_outputs"
    ]
    if satisfied_features:
        main_findings.append("FeatureBook contracts satisfied: " + ", ".join(satisfied_features[:5]) + ".")
    if pending_features:
        main_findings.append("FeatureBook contracts still pending outputs: " + ", ".join(pending_features[:5]) + ".")
    if failed_runs:
        main_findings.append(f"{len(failed_runs)} task(s) failed or were skipped with recorded blockers.")
    if verification_issues:
        issue_keys = [item["task_key"] or "unknown" for item in verification_issues[:6]]
        main_findings.append("ToolCard verification warnings were reported for: " + ", ".join(issue_keys) + ".")
    for gap in minimum_output_gaps[:5]:
        situation = str(gap.get("data_situation") or "current data")
        missing = [str(item) for item in gap.get("missing_outputs") or [] if str(item).strip()]
        if missing:
            main_findings.append(f"Minimum output gap for {situation}: missing {', '.join(missing[:4])}.")
        elif gap.get("blocker"):
            main_findings.append(f"Minimum output gap for {situation}: {gap['blocker']}")
    if not main_findings:
        main_findings.append("No substantive generated analysis artifact was detected yet.")

    recommended_followups: list[str] = []
    if getattr(profile, "compressed_archives", None) and not _has_direct_liquid_input(profile):
        recommended_followups.append("prepare compressed archives and rescan the extracted files")
    if _profile_count(profile, "blood_candidates") and not _profile_count(profile, "preprocessing_summary_files"):
        recommended_followups.append("run blood-signal preprocessing before downstream encoding or analysis")
    raw_signal_present = any(
        _profile_count(profile, attr)
        for attr in (
            "frag_dirs",
            "cnv_dirs",
            "coverage_inputs",
            "variant_inputs",
            "region_signal_tables",
            "end_motif_tables",
            "browser_track_inputs",
        )
    )
    if raw_signal_present and not _profile_count(profile, "cfdna_raw_signal_analysis_summary_files"):
        recommended_followups.append("run raw-signal numeric analysis")
    if raw_signal_present and not _profile_count(profile, "cfdna_raw_signal_summary_files"):
        recommended_followups.append("run raw-signal visualization")
    if (
        _profile_count(profile, "cfdna_raw_signal_analysis_summary_files")
        and _profile_count(profile, "cfdna_raw_signal_summary_files")
        and not _profile_count(profile, "cfdna_browser_track_comparison_summary_files")
    ):
        recommended_followups.append("compare first-pass browser-track raw-signal distributions across tracks and chromosomes")
    matrix_or_feature_present = any(_profile_count(profile, attr) for attr in ("cfdna_feature_dirs", "blood_feature_dirs", "cnv_matrix_tables", "methylation_matrix_tables", "signal_matrix_tables", "frag_dirs", "meth_summary_files", "cnv_dirs"))
    if matrix_or_feature_present and not _profile_count(profile, "cfdna_analysis_summary_files"):
        recommended_followups.append("run standard cfDNA numeric analysis")
    if matrix_or_feature_present and not _profile_count(profile, "visualization_summary_files"):
        recommended_followups.append("run standard cfDNA visualization")
    for contract in feature_contracts:
        if str(contract.get("status") or "") != "pending_outputs":
            continue
        sequence = [str(item) for item in contract.get("task_sequence") or [] if str(item).strip()]
        if sequence:
            recommended_followups.append(
                f"complete FeatureBook contract `{contract.get('title')}` via {', '.join(sequence[:3])}"
            )
    for signal in result_signals:
        if build_analysis_concept_novelty_key(signal) in actioned_concept_keys:
            continue
        followup = str(signal.get("recommended_followup") or "").strip()
        if followup:
            recommended_followups.append(followup)
    for concept in pending_analysis_concepts:
        if not isinstance(concept, dict):
            continue
        followup = str(concept.get("recommended_followup") or concept.get("question") or "").strip()
        if followup:
            recommended_followups.append(followup)
    for concept in blocked_analysis_concepts:
        if not isinstance(concept, dict):
            continue
        question = str(concept.get("question") or concept.get("concept_id") or "analysis concept").strip()
        task_keys = [str(item) for item in concept.get("blocked_task_keys") or [] if str(item).strip()]
        if question:
            suffix = f" after `{', '.join(task_keys[:3])}`" if task_keys else ""
            recommended_followups.append(f"resolve blocker for result-driven concept{suffix}: {question}")
    for advice in method_advice_insights[:3]:
        ready_titles = [str(item.get("title") or item.get("key")) for item in advice.get("ready_methods") or [] if item]
        resource_titles = [str(item.get("title") or item.get("key")) for item in advice.get("resource_limited_methods") or [] if item]
        fallback_defaults = [str(item) for item in advice.get("internal_defaults") or [] if str(item).strip()]
        if ready_titles:
            recommended_followups.append("consider running ready method-advice candidates: " + ", ".join(ready_titles[:4]))
        if fallback_defaults:
            recommended_followups.append("use internal safe fallback routes where appropriate: " + " ".join(fallback_defaults[:2]))
        if resource_titles:
            recommended_followups.append(
                "only pursue optional external method(s) after preparing their required resources: "
                + ", ".join(resource_titles[:4])
            )
    if failed_runs:
        recommended_followups.append("resolve recorded blockers, then continue remaining ready tasks rather than repeating successful tasks")
    for gap in minimum_output_gaps:
        recommended_followups.append(_minimum_gap_followup(gap))
    for issue in verification_issues:
        task_key = str(issue.get("task_key") or "unknown task")
        missing = [str(item) for item in issue.get("missing_output_kinds") or [] if str(item).strip()]
        if missing:
            recommended_followups.append(
                f"complete or rerun `{task_key}` because verification is missing output kind(s): {', '.join(missing)}"
            )
        elif not bool(issue.get("useful_artifact_detected", True)):
            recommended_followups.append(
                f"inspect or rerun `{task_key}` because verification found no useful generated artifact"
            )
    if not recommended_followups:
        recommended_followups.append("review generated artifacts and create the next scientific question-driven plan")
    recommended_followups = list(dict.fromkeys(recommended_followups))

    weak_task_keys = {
        str(item.get("task_key") or "")
        for item in verification_issues
        if item.get("missing_output_kinds") or not bool(item.get("useful_artifact_detected", True))
    }
    do_not_repeat = [
        f"task:{item.get('task_key')}"
        for item in executed_runs
        if item.get("task_key") and str(item.get("task_key")) not in weak_task_keys
    ]
    if _profile_count(profile, "assistant_review_files"):
        do_not_repeat.append("review-only plan without new evidence")
    if _profile_count(profile, "archive_manifest_files") or any(item.get("task_key") == "prepare_dataset_archives" for item in executed_runs):
        do_not_repeat.append("dataset_scan_only_plan")
    if minimum_output_gaps:
        do_not_repeat.append("review-only plan while minimum output gaps remain")
    if _profile_count(profile, "cfdna_analysis_summary_files"):
        do_not_repeat.append("cfdna_analysis_without_new_inputs")
    if _profile_count(profile, "visualization_summary_files"):
        do_not_repeat.append("cfdna_visualization_without_new_inputs")
    if _profile_count(profile, "cfdna_browser_track_comparison_summary_files"):
        do_not_repeat.append("cfdna_browser_track_comparison_without_new_inputs")
    for concept in actioned_analysis_concepts:
        novelty_key = str(concept.get("novelty_key") or concept.get("concept_id") or "").strip()
        if novelty_key:
            do_not_repeat.append(f"concept:{novelty_key}")
    for concept in blocked_analysis_concepts:
        novelty_key = str(concept.get("novelty_key") or concept.get("concept_id") or "").strip()
        if novelty_key:
            do_not_repeat.append(f"blocked_concept:{novelty_key}")

    if failed_runs and not executed_runs:
        qc_status = "blocked"
    elif warnings or failed_runs or verification_issues:
        qc_status = "pass_with_warnings"
    elif summary_insights or table_count or figure_count:
        qc_status = "pass"
    elif _has_direct_liquid_input(profile):
        qc_status = "pending_outputs"
    else:
        qc_status = "blocked"

    if _profile_count(profile, "cfdna_browser_track_comparison_summary_files"):
        scientific_signal = "usable_raw_signal_followup"
    elif _profile_count(profile, "cfdna_raw_signal_analysis_summary_files") or _profile_count(profile, "cfdna_raw_signal_summary_files"):
        scientific_signal = "usable_raw_signal"
    elif _profile_count(profile, "cfdna_analysis_summary_files") or _profile_count(profile, "visualization_summary_files"):
        scientific_signal = "usable_downstream_signal"
    elif any(_profile_count(profile, attr) for attr in ("cnv_matrix_tables", "methylation_matrix_tables", "signal_matrix_tables")):
        scientific_signal = "usable_signal_matrix"
    elif any(_profile_count(profile, attr) for attr in ("cfdna_feature_dirs", "blood_feature_dirs")):
        scientific_signal = "encoded_feature_store"
    elif getattr(profile, "compressed_archives", None):
        scientific_signal = "archive_pending_or_prepared"
    elif _has_direct_liquid_input(profile):
        scientific_signal = "input_ready_no_outputs"
    else:
        scientific_signal = "blocked_no_supported_input"

    return {
        "artifact_set_id": f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
        "created_at": _utc_now(),
        "dataset_root": str(dataset_root),
        "dataset_name": str(getattr(profile, "dataset_name", dataset_root.name)),
        "latest_task_key": latest_task_key,
        "scientific_signal": scientific_signal,
        "qc_status": qc_status,
        "main_findings": main_findings,
        "recommended_followups": recommended_followups,
        "do_not_repeat": sorted(dict.fromkeys(do_not_repeat)),
        "minimum_output_contract": data_state.get("minimum_output_contract") or _minimum_contract(profile, artifacts),
        "minimum_output_gaps": minimum_output_gaps,
        "data_state": data_state,
        "feature_contracts": feature_contracts,
        "artifact_counts": {
            "total": len(artifacts),
            "summary_json": len(summary_insights),
            "tables": table_count,
            "figures": figure_count,
            "reports": report_count,
            "result_signals": len(result_signals),
            "analysis_concepts": len(analysis_concepts),
            "pending_analysis_concepts": len(pending_analysis_concepts),
            "actioned_analysis_concepts": len(actioned_analysis_concepts),
            "blocked_analysis_concepts": len(blocked_analysis_concepts),
            "method_advice_reports": len(method_advice_insights),
        },
        "parsed_summaries": summary_insights[:12],
        "result_signals": result_signals[:20],
        "analysis_concepts": analysis_concepts[:12],
        "pending_analysis_concepts": pending_analysis_concepts[:12],
        "actioned_analysis_concepts": actioned_analysis_concepts[:12],
        "blocked_analysis_concepts": blocked_analysis_concepts[:12],
        "method_advice": method_advice_insights[:8],
        "table_previews": table_previews[:12],
        "module_names": module_names[:30],
        "outlier_samples": outliers[:30],
        "warnings": warnings[:30],
        "verification_issues": verification_issues[:20],
        "executed_task_keys": [str(item.get("task_key")) for item in executed_runs if item.get("task_key")],
        "failed_task_keys": [str(item.get("task_key")) for item in failed_runs if item.get("task_key")],
    }

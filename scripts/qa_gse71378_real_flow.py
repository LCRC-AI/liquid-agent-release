#!/usr/bin/env python
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


GENERATED_DIR_NAMES = {
    "assistant",
    "analysis",
    "features",
    "log",
    "models",
    "preprocessed",
    "preprocessing",
    "runs",
    "visualisation",
    "visualization",
}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run a real-data Liquid Agent QA pass on GSE71378 using a clean symlink workspace. "
            "The source dataset is not modified."
        )
    )
    configured_root = os.environ.get("LIQUID_BIOPSY_DATA_ROOT", "").strip()
    default_source = Path(configured_root).expanduser() / "datasets" / "geo" / "GSE71378" if configured_root else None
    parser.add_argument(
        "--source",
        type=Path,
        default=default_source,
        required=default_source is None,
        help="Original GSE71378 dataset folder. Defaults below LIQUID_BIOPSY_DATA_ROOT when configured.",
    )
    parser.add_argument(
        "--work-root",
        type=Path,
        default=None,
        help="Optional temporary work root. Defaults to a newly-created /tmp directory.",
    )
    parser.add_argument("--max-rounds", type=int, default=4, help="First-pass autopilot round limit.")
    parser.add_argument("--followup-rounds", type=int, default=2, help="Focused follow-up autopilot round limit.")
    parser.add_argument(
        "--followup-goal",
        default="Which chromosomes show the strongest differences between browser tracks?",
        help="User-style follow-up question used to verify result-driven replanning.",
    )
    parser.add_argument("--keep", action="store_true", help="Keep the temporary symlink workspace after QA.")
    parser.add_argument("--json-output", type=Path, default=None, help="Optional path for the QA JSON summary.")
    return parser


def _safe_symlink(src: Path, dst: Path) -> None:
    if dst.exists() or dst.is_symlink():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.symlink_to(src, target_is_directory=src.is_dir())


def _prepare_clean_workspace(source: Path, work_root: Path) -> Path:
    source = source.expanduser().resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"GSE71378 source dataset does not exist: {source}")
    dataset = work_root / "liquid-agent-data" / "datasets" / "geo" / "GSE71378"
    dataset.mkdir(parents=True, exist_ok=True)
    for child in sorted(source.iterdir(), key=lambda item: item.name):
        if child.name.startswith(".") or child.name.startswith("._"):
            continue
        if child.name in GENERATED_DIR_NAMES:
            continue
        _safe_symlink(child.resolve(), dataset / child.name)
    return dataset.resolve()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _report_audit(report_path: Path) -> dict[str, Any]:
    text = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
    image_links = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", text)
    markdown_table_lines = [
        line
        for line in text.splitlines()
        if line.strip().startswith("|") and line.strip().endswith("|")
    ]
    referenced_images = []
    for value in image_links:
        path = Path(value.strip())
        if path.is_file():
            referenced_images.append(str(path.resolve()))
    return {
        "path": str(report_path),
        "exists": report_path.is_file(),
        "bytes": report_path.stat().st_size if report_path.is_file() else 0,
        "image_markdown_links": len(image_links),
        "existing_referenced_images": len(referenced_images),
        "markdown_table_lines": len(markdown_table_lines),
        "has_key_result_tables_section": "## Key Result Tables" in text or "## Embedded result tables" in text,
        "has_embedded_figure_section": "## Embedded result figures" in text or "## Key Result Figures" in text,
        "has_conclusion_language": any(
            token in text.lower()
            for token in (
                "executive",
                "conclusion",
                "key finding",
                "recommended next",
                "next focus",
            )
        ),
        "sample_headings": re.findall(r"^#{1,3}\s+(.+)$", text, flags=re.MULTILINE)[:12],
    }


def _artifact_counts(dataset: Path) -> dict[str, int]:
    roots = [dataset / name for name in ("assistant", "analysis", "visualisation", "visualization", "runs")]
    suffix_groups = {
        "markdown_reports": {".md"},
        "figures": {".png", ".jpg", ".jpeg", ".svg"},
        "tables": {".csv", ".tsv"},
        "json": {".json"},
    }
    counts = {key: 0 for key in suffix_groups}
    counts["browser_track_summary_tables"] = 0
    counts["browser_track_reports"] = 0
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.name.startswith((".", "._")):
                continue
            suffix = path.suffix.lower()
            for key, suffixes in suffix_groups.items():
                if suffix in suffixes:
                    counts[key] += 1
            if "browser_track" in path.name and suffix in {".csv", ".tsv"}:
                counts["browser_track_summary_tables"] += 1
            if path.name == "cfdna_browser_track_comparison_report.md":
                counts["browser_track_reports"] += 1
    return counts


def _latest_report(dataset: Path) -> Path | None:
    reports = sorted(
        (dataset / "assistant" / "reports").glob("*.md"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return reports[0] if reports else None


def _ledger_summary(dataset: Path) -> dict[str, Any]:
    ledger = dataset / "assistant" / "ledger"
    plans = sorted(path for path in ledger.glob("plan_*.json") if not path.name.startswith("._"))
    runs = sorted(path for path in ledger.glob("run_*.json") if not path.name.startswith("._"))
    evaluations = sorted(path for path in ledger.glob("result_evaluation_*.json") if not path.name.startswith("._"))
    latest_plan = _read_json(plans[-1]) if plans else {}
    return {
        "plan_count": len(plans),
        "run_count": len(runs),
        "result_evaluation_count": len(evaluations),
        "latest_plan_id": latest_plan.get("plan_id"),
        "latest_recommended_task_key": latest_plan.get("recommended_task_key"),
        "latest_plan_path": str(plans[-1]) if plans else None,
    }


def _assert_requirement(ok: bool, message: str, failures: list[str]) -> None:
    if not ok:
        failures.append(message)


def _run_autopilot(dataset: Path, *, goal: str, max_rounds: int) -> dict[str, Any]:
    from liquidbiopsy_agent.shell import ShellState, _run_single_source_autopilot

    state = ShellState(
        active_path=str(dataset),
        mode="assistant",
        llm_provider="none",
        assistant_goal=goal,
    )
    events: list[dict[str, Any]] = []
    with contextlib.redirect_stdout(sys.stderr):
        payload = _run_single_source_autopilot(
            None,
            state,
            max_rounds=max_rounds,
            event_callback=events.append,
        )
    payload = dict(payload)
    payload["event_count"] = len(events)
    payload["event_kinds"] = sorted({str(item.get("kind")) for item in events if item.get("kind")})
    return payload


def _initial_scan_and_plan(dataset: Path) -> dict[str, Any]:
    from liquidbiopsy_agent.agent.assistant import plan_assistant_tasks, scan_project_profile

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="Run a complete first-pass GSE71378 liquid-biopsy analysis.")
    return {
        "dataset_name": profile.dataset_name,
        "scanned_file_count": profile.scanned_file_count,
        "browser_track_inputs": len(profile.browser_track_inputs),
        "assistant_reports": len(profile.assistant_report_files),
        "raw_signal_analysis_summaries": len(profile.cfdna_raw_signal_analysis_summary_files),
        "raw_signal_visualization_summaries": len(profile.cfdna_raw_signal_summary_files),
        "browser_track_comparison_summaries": len(profile.cfdna_browser_track_comparison_summary_files),
        "recommended_task_key": plan.recommended_task_key,
        "ready_task_keys": [task.key for task in plan.tasks if task.ready],
        "workflow_steps": [
            {"index": step.index, "task_key": step.task_key, "status": step.status, "ready": step.ready}
            for step in plan.workflow_steps
        ],
    }


def run_qa(args: argparse.Namespace) -> dict[str, Any]:
    created_temp = False
    if args.work_root is None:
        work_root = Path(tempfile.mkdtemp(prefix="liquid-agent-gse71378-qa-"))
        created_temp = True
    else:
        work_root = args.work_root.expanduser().resolve()
        if work_root.exists():
            shutil.rmtree(work_root)
        work_root.mkdir(parents=True)

    dataset = _prepare_clean_workspace(args.source, work_root)
    os.environ["LIQUID_BIOPSY_DATA_ROOT"] = str((work_root / "liquid-agent-data").resolve())
    os.environ["LIQUIDBIOPSY_LLM_PROVIDER"] = "none"

    failures: list[str] = []
    initial = _initial_scan_and_plan(dataset)
    _assert_requirement(initial["browser_track_inputs"] >= 5, "Initial scan did not detect the five GSE71378 browser-track files.", failures)
    _assert_requirement(
        initial["recommended_task_key"] in {"cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization"},
        f"Initial plan did not start with raw-signal analysis/visualization: {initial['recommended_task_key']}",
        failures,
    )

    first_payload = _run_autopilot(
        dataset,
        goal="Run a complete first-pass GSE71378 liquid-biopsy analysis with report-ready visualizations.",
        max_rounds=args.max_rounds,
    )
    first_report = Path(str(first_payload.get("report_path") or "")) if first_payload.get("report_path") else _latest_report(dataset)
    first_audit = _report_audit(first_report) if first_report else {"exists": False}
    counts_after_first = _artifact_counts(dataset)
    ledger_after_first = _ledger_summary(dataset)

    _assert_requirement(first_payload.get("executed_task_count", 0) >= 2, "First autopilot pass executed fewer than two analysis tasks.", failures)
    _assert_requirement(counts_after_first["figures"] >= 3, "First autopilot pass did not generate at least three figure artifacts.", failures)
    _assert_requirement(counts_after_first["tables"] >= 3, "First autopilot pass did not generate at least three table artifacts.", failures)
    _assert_requirement(first_audit.get("existing_referenced_images", 0) >= 2, "First report did not embed at least two existing result images.", failures)
    _assert_requirement(first_audit.get("markdown_table_lines", 0) >= 4, "First report did not embed markdown table previews.", failures)
    _assert_requirement(ledger_after_first["plan_count"] >= 2, "Plan ledger did not preserve multiple plan versions after first run.", failures)
    _assert_requirement(ledger_after_first["run_count"] >= 1, "Run ledger did not record executed analysis tasks.", failures)

    followup_payload = _run_autopilot(
        dataset,
        goal=args.followup_goal,
        max_rounds=args.followup_rounds,
    )
    followup_report = Path(str(followup_payload.get("report_path") or "")) if followup_payload.get("report_path") else _latest_report(dataset)
    followup_audit = _report_audit(followup_report) if followup_report else {"exists": False}
    final_counts = _artifact_counts(dataset)
    final_ledger = _ledger_summary(dataset)

    _assert_requirement(
        final_counts["browser_track_reports"] >= 1,
        "Focused/browser-track comparison report was not generated.",
        failures,
    )
    _assert_requirement(
        final_counts["browser_track_summary_tables"] >= 3,
        "Browser-track comparison/follow-up did not generate enough summary tables.",
        failures,
    )
    _assert_requirement(
        final_ledger["plan_count"] > ledger_after_first["plan_count"],
        "Follow-up planning did not append a new archived plan version.",
        failures,
    )
    _assert_requirement(
        followup_audit.get("has_conclusion_language", False),
        "Follow-up report does not contain conclusion/next-focus language.",
        failures,
    )

    summary = {
        "ok": not failures,
        "failures": failures,
        "source": str(args.source.expanduser()),
        "work_root": str(work_root),
        "dataset": str(dataset),
        "kept": bool(args.keep),
        "initial": initial,
        "first_payload": {
            "completion_status": first_payload.get("completion_status"),
            "executed_task_keys": first_payload.get("executed_task_keys"),
            "executed_task_count": first_payload.get("executed_task_count"),
            "failed_task_keys": first_payload.get("failed_task_keys"),
            "stop_reason": first_payload.get("stop_reason"),
            "report_path": first_payload.get("report_path"),
            "event_kinds": first_payload.get("event_kinds"),
        },
        "first_report_audit": first_audit,
        "counts_after_first": counts_after_first,
        "ledger_after_first": ledger_after_first,
        "followup_payload": {
            "completion_status": followup_payload.get("completion_status"),
            "executed_task_keys": followup_payload.get("executed_task_keys"),
            "executed_task_count": followup_payload.get("executed_task_count"),
            "failed_task_keys": followup_payload.get("failed_task_keys"),
            "stop_reason": followup_payload.get("stop_reason"),
            "report_path": followup_payload.get("report_path"),
            "event_kinds": followup_payload.get("event_kinds"),
        },
        "followup_report_audit": followup_audit,
        "final_counts": final_counts,
        "final_ledger": final_ledger,
    }
    if args.json_output:
        args.json_output.parent.mkdir(parents=True, exist_ok=True)
        args.json_output.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    if created_temp and not args.keep:
        shutil.rmtree(work_root, ignore_errors=True)
    return summary


def main() -> None:
    args = _build_parser().parse_args()
    summary = run_qa(args)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if not summary["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

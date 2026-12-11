"""Joint computation over verified linked results, with new task-owned outputs."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
from uuid import uuid4

from .conversations import ConversationStore
from .task_memory import link_manifest, linked_artifact_path
from liquidbiopsy_agent.analysis.assay_comparison import FILES, hashes, run_assay_comparison


def _bundle(thread_id: str, source_id: str, artifact_id: str) -> Path:
    anchor = linked_artifact_path(thread_id, source_id, artifact_id, require_hash=True)
    if anchor.name != "differential_expression.csv":
        raise ValueError("Select the registered differential-expression table from each completed parent analysis.")
    source = next(s for s in link_manifest(thread_id)["sources"] if s["source_id"] == source_id)
    for name in FILES:
        items = [a for a in source["artifacts"] if Path(a["path"]) == anchor.parent / name]
        if len(items) != 1:
            raise ValueError("The linked snapshot lacks a complete registered RNA result bundle. Complete the parent analysis and create a fresh link.")
        linked_artifact_path(thread_id, source_id, items[0]["metadata"]["id"], require_hash=True)
    return anchor.parent


def compare_rna(thread_id: str, left_source: str, left_artifact: str,
                right_source: str, right_artifact: str, mode: str, output_root: Path,
                *, cancel_event=None, progress_callback=None) -> dict:
    if left_source == right_source:
        raise ValueError("Choose results from two distinct linked tasks.")
    if mode not in {"matrix", "de", "both"}:
        raise ValueError("Unknown RNA comparison mode.")
    output_root = Path(output_root).resolve()
    if not output_root.is_relative_to(ConversationStore().output_root(thread_id).resolve()):
        raise ValueError("Joint outputs must belong to the current conversation.")
    left = _bundle(thread_id, left_source, left_artifact)
    right = _bundle(thread_id, right_source, right_artifact)
    fingerprints = hashes([folder / name for folder in (left, right) for name in FILES])
    parent = output_root / "analysis" / "linked_rna"
    parent.mkdir(parents=True, exist_ok=True)
    identity = uuid4().hex
    staging, target = parent / (".partial-" + identity), parent / identity
    staging.mkdir()
    try:
        for selected in (["matrix", "de"] if mode == "both" else [mode]):
            run_assay_comparison(left, right, selected, staging / selected, fingerprints,
                                 cancel_event=cancel_event, progress_callback=progress_callback)
        # Parent deletion, mutation or cancellation during work must not publish a success.
        _bundle(thread_id, left_source, left_artifact)
        _bundle(thread_id, right_source, right_artifact)
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Joint analysis cancelled before publication.")
        (staging / "linked_sources.json").write_text(json.dumps({
            "left": {"source_id": left_source, "artifact_id": left_artifact},
            "right": {"source_id": right_source, "artifact_id": right_artifact},
            "cohort_relation": "exactly matched samples and metadata; not independent validation",
            "parent_models_refitted": False,
        }, indent=2))
        staging.rename(target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    files = sorted(str(p) for p in target.rglob("*") if p.is_file() and not p.name.startswith("."))
    return {"completion_status": "completed", "executed_task_count": 1,
            "generated_files": files,
            "comparison_summaries": [str(p) for p in sorted(target.glob("*/comparison_summary.json"))],
            "parent_models_refitted": False}

from __future__ import annotations

import json
import re
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .toolcards import expected_outputs_for_task


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return _jsonable(asdict(value))
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    return value


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


def _concept_identity(item: dict[str, Any]) -> str:
    return str(item.get("novelty_key") or item.get("concept_id") or "").strip()


def _concept_memory_row(
    item: dict[str, Any],
    *,
    state: str,
    evaluation_id: str,
    evaluation_path: str,
) -> dict[str, Any]:
    key = _concept_identity(item)
    task_keys = item.get("recommended_task_keys") or item.get("actioned_by_task_keys") or item.get("blocked_task_keys") or []
    return {
        "concept_id": item.get("concept_id") or key,
        "novelty_key": key,
        "state": state,
        "lifecycle_stage": item.get("lifecycle_stage") or state,
        "execution_status": item.get("execution_status") or "",
        "modality": item.get("modality") or "",
        "kind": item.get("kind") or "",
        "priority": item.get("priority") or "",
        "priority_score": item.get("priority_score"),
        "question": item.get("question") or "",
        "task_keys": [str(task_key) for task_key in task_keys if str(task_key).strip()][:8],
        "verification_status": item.get("verification_status") or "",
        "missing_output_kinds": list(item.get("missing_output_kinds") or [])[:8],
        "blocked_task_keys": list(item.get("blocked_task_keys") or [])[:8],
        "latest_evaluation_id": evaluation_id,
        "latest_evaluation_path": evaluation_path,
    }


def _concept_state_rank(state: str) -> int:
    return {
        "generated": 0,
        "pending": 1,
        "blocked": 2,
        "actioned": 3,
    }.get(str(state or ""), 0)


def _concept_memory_counts(memory: Any) -> dict[str, int]:
    if not isinstance(memory, dict):
        return {}
    counts = memory.get("counts")
    if not isinstance(counts, dict):
        return {}
    out: dict[str, int] = {}
    for key, value in counts.items():
        try:
            out[str(key)] = int(value)
        except (TypeError, ValueError):
            out[str(key)] = 0
    return out


def _concept_memory_state_map(memory: Any) -> dict[str, str]:
    if not isinstance(memory, dict):
        return {}
    out: dict[str, str] = {}
    for item in memory.get("concepts") or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("novelty_key") or item.get("concept_id") or "").strip()
        if not key:
            continue
        out[key] = str(item.get("state") or "generated")
    return out


def _concept_memory_delta(previous: dict[str, Any] | None, current: dict[str, Any]) -> dict[str, Any]:
    previous_memory = previous.get("concept_memory") if isinstance(previous, dict) else {}
    current_memory = current.get("concept_memory") if isinstance(current, dict) else {}
    previous_counts = _concept_memory_counts(previous_memory)
    current_counts = _concept_memory_counts(current_memory)
    count_changes = {
        key: {"previous": previous_counts.get(key, 0), "current": current_counts.get(key, 0)}
        for key in sorted(set(previous_counts) | set(current_counts))
        if previous_counts.get(key, 0) != current_counts.get(key, 0)
    }
    previous_states = _concept_memory_state_map(previous_memory)
    current_states = _concept_memory_state_map(current_memory)
    added = sorted(set(current_states) - set(previous_states))
    removed = sorted(set(previous_states) - set(current_states))
    state_changes = [
        {"novelty_key": key, "previous": previous_states.get(key), "current": current_states.get(key)}
        for key in sorted(set(previous_states) & set(current_states))
        if previous_states.get(key) != current_states.get(key)
    ]
    return {
        "changed": bool(count_changes or added or removed or state_changes),
        "count_changes": count_changes,
        "added_concepts": added[:12],
        "removed_concepts": removed[:12],
        "state_changes": state_changes[:12],
    }


def _signature_for_plan_record(record: dict[str, Any]) -> str:
    rows = []
    for task in record.get("tasks") or []:
        if not isinstance(task, dict):
            continue
        rows.append(
            {
                "task_key": task.get("task_key"),
                "status": task.get("status"),
                "expected_outputs": task.get("expected_outputs") or [],
                "actual_outputs": bool(task.get("actual_outputs")),
            }
        )
    feature_keys = [
        str(item.get("key") or "")
        for item in record.get("feature_book") or []
        if isinstance(item, dict) and item.get("key")
    ]
    user_idea = record.get("user_analysis_idea") or {}
    result_signals = [
        {
            "kind": item.get("kind"),
            "modality": item.get("modality"),
            "metric": item.get("metric"),
            "source": Path(str(item.get("source_path") or "")).name if item.get("source_path") else "",
        }
        for item in record.get("result_signals") or []
        if isinstance(item, dict)
    ][:12]
    analysis_concepts = [
        {
            "concept_id": item.get("concept_id"),
            "novelty_key": item.get("novelty_key"),
            "modality": item.get("modality"),
            "kind": item.get("kind"),
            "question": item.get("question"),
            "priority": item.get("priority"),
            "recommended_task_keys": item.get("recommended_task_keys") or [],
            "lifecycle_stage": item.get("lifecycle_stage"),
            "refinement_status": item.get("refinement_status"),
            "execution_status": item.get("execution_status"),
        }
        for item in record.get("analysis_concepts") or []
        if isinstance(item, dict)
    ][:12]
    pending_analysis_concepts = [
        {
            "concept_id": item.get("concept_id"),
            "novelty_key": item.get("novelty_key"),
            "recommended_task_keys": item.get("recommended_task_keys") or [],
            "lifecycle_stage": item.get("lifecycle_stage"),
            "execution_status": item.get("execution_status"),
        }
        for item in record.get("pending_analysis_concepts") or []
        if isinstance(item, dict)
    ][:12]
    actioned_analysis_concepts = [
        {
            "concept_id": item.get("concept_id"),
            "novelty_key": item.get("novelty_key"),
            "actioned_by_task_keys": item.get("actioned_by_task_keys") or [],
            "lifecycle_stage": item.get("lifecycle_stage"),
            "execution_status": item.get("execution_status"),
            "verification_status": item.get("verification_status"),
            "missing_output_kinds": item.get("missing_output_kinds") or [],
        }
        for item in record.get("actioned_analysis_concepts") or []
        if isinstance(item, dict)
    ][:12]
    blocked_analysis_concepts = [
        {
            "concept_id": item.get("concept_id"),
            "novelty_key": item.get("novelty_key"),
            "blocked_task_keys": item.get("blocked_task_keys") or [],
            "lifecycle_stage": item.get("lifecycle_stage"),
            "execution_status": item.get("execution_status"),
        }
        for item in record.get("blocked_analysis_concepts") or []
        if isinstance(item, dict)
    ][:12]
    concept_memory = record.get("concept_memory")
    if isinstance(concept_memory, dict):
        concept_memory_digest = {
            "counts": concept_memory.get("counts") or {},
            "by_modality": concept_memory.get("by_modality") or {},
            "concepts": [
                {
                    "novelty_key": item.get("novelty_key"),
                    "state": item.get("state"),
                    "task_keys": item.get("task_keys") or [],
                }
                for item in concept_memory.get("concepts") or []
                if isinstance(item, dict)
            ][:12],
        }
    else:
        concept_memory_digest = {}
    method_advice = []
    for advice in record.get("method_advice") or []:
        if not isinstance(advice, dict):
            continue
        method_advice.append(
            {
                "query": advice.get("query"),
                "top_methods": [
                    {
                        "key": item.get("key"),
                        "availability": item.get("availability"),
                    }
                    for item in advice.get("top_methods") or []
                    if isinstance(item, dict)
                ][:8],
                "resource_limited": [
                    item.get("key") or item.get("title")
                    for item in advice.get("resource_limited_methods") or []
                    if isinstance(item, dict)
                ][:8],
            }
        )
    method_advice = method_advice[:5]
    verification_issues = [
        {
            "task_key": item.get("task_key"),
            "missing_output_kinds": item.get("missing_output_kinds") or [],
            "useful_artifact_detected": bool(item.get("useful_artifact_detected", True)),
        }
        for item in record.get("verification_issues") or []
        if isinstance(item, dict)
    ][:12]
    recommendation_audit = record.get("recommendation_audit") if isinstance(record.get("recommendation_audit"), dict) else {}
    recommendation_audit_digest = {
        "initial_recommended_task_key": recommendation_audit.get("initial_recommended_task_key"),
        "final_recommended_task_key": recommendation_audit.get("final_recommended_task_key"),
        "minimum_output_gap_task_keys": recommendation_audit.get("minimum_output_gap_task_keys") or [],
        "adjustments": [
            {
                "source": item.get("source"),
                "from": item.get("from"),
                "to": item.get("to"),
            }
            for item in recommendation_audit.get("adjustments") or []
            if isinstance(item, dict)
        ][:8],
    }
    data_state = record.get("data_state") if isinstance(record.get("data_state"), dict) else {}
    data_state_digest = {
        "signal_families": data_state.get("signal_families") or [],
        "input_counts": data_state.get("input_counts") or {},
        "output_counts": data_state.get("output_counts") or {},
        "next_safe_actions": data_state.get("next_safe_actions") or [],
        "minimum_output_gaps": [
            {
                "data_situation": item.get("data_situation"),
                "missing_outputs": item.get("missing_outputs") or [],
                "recommended_task_keys": item.get("recommended_task_keys") or [],
            }
            for item in data_state.get("minimum_output_gaps") or []
            if isinstance(item, dict)
        ][:8],
        "blocker_count": len(data_state.get("blockers") or []),
    }
    return json.dumps(
        {
            "tasks": rows,
            "recommended_task_key": record.get("recommended_task_key"),
            "data_state": data_state_digest,
            "feature_book": feature_keys,
            "user_analysis_idea": {
                "modalities": user_idea.get("modalities") or [],
                "label_hints": user_idea.get("label_hints") or [],
                "comparison_requested": bool(user_idea.get("comparison_requested")),
            }
            if isinstance(user_idea, dict)
            else {},
            "result_signals": result_signals,
            "analysis_concepts": analysis_concepts,
            "pending_analysis_concepts": pending_analysis_concepts,
            "actioned_analysis_concepts": actioned_analysis_concepts,
            "blocked_analysis_concepts": blocked_analysis_concepts,
            "concept_memory": concept_memory_digest,
            "method_advice": method_advice,
            "verification_issues": verification_issues,
            "recommendation_audit": recommendation_audit_digest,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


class PlanLedger:
    """Persistent plan/run/evaluation ledger for one dataset root."""

    def __init__(self, dataset_root: str | Path) -> None:
        self.dataset_root = Path(dataset_root).expanduser().resolve()
        self.root = self.dataset_root / "assistant" / "ledger"
        # Reading a stale results path must not recreate a trashed/purged workspace.

    def _paths(self, kind: str) -> list[Path]:
        return sorted(self.root.glob(f"{kind}_*.json"))

    def _next_id(self, kind: str) -> str:
        max_seen = 0
        pattern = re.compile(rf"^{re.escape(kind)}_(\d+)\.json$")
        for path in self._paths(kind):
            match = pattern.match(path.name)
            if match:
                max_seen = max(max_seen, int(match.group(1)))
        return f"{kind}_{max_seen + 1:03d}"

    def latest_record(self, kind: str) -> dict[str, Any] | None:
        for path in reversed(self._paths(kind)):
            payload = _read_json(path)
            if payload is not None:
                payload.setdefault("ledger_path", str(path))
                return payload
        return None

    def latest_plan(self) -> dict[str, Any] | None:
        return self.latest_record("plan")

    def latest_evaluation(self) -> dict[str, Any] | None:
        return self.latest_record("result_evaluation")

    def list_records(self, kind: str, *, limit: int | None = None) -> list[dict[str, Any]]:
        paths = self._paths(kind)
        if limit is not None:
            paths = paths[-max(0, limit) :]
        records: list[dict[str, Any]] = []
        for path in paths:
            payload = _read_json(path)
            if payload is None:
                continue
            payload.setdefault("ledger_path", str(path))
            records.append(payload)
        return records

    def concept_memory(self, *, evaluation_limit: int = 50, concept_limit: int = 50) -> dict[str, Any]:
        """Return a compact latest-state rollup of result-driven concepts.

        This is backend memory, not a user-facing mode. It gives planners,
        reports, and tests a single place to check which professional follow-up
        concepts are still pending, already actioned, or blocked.
        """

        records = self.list_records("result_evaluation", limit=evaluation_limit)
        by_key: dict[str, dict[str, Any]] = {}
        field_order = (
            ("generated", "analysis_concepts"),
            ("pending", "pending_analysis_concepts"),
            ("actioned", "actioned_analysis_concepts"),
            ("blocked", "blocked_analysis_concepts"),
        )
        for record in records:
            evaluation_id = str(record.get("evaluation_id") or "").strip()
            evaluation_path = str(record.get("ledger_path") or record.get("result_evaluation_path") or "").strip()
            for state, field_name in field_order:
                for item in record.get(field_name) or []:
                    if not isinstance(item, dict):
                        continue
                    key = _concept_identity(item)
                    if not key:
                        continue
                    candidate = _concept_memory_row(
                        item,
                        state=state,
                        evaluation_id=evaluation_id,
                        evaluation_path=evaluation_path,
                    )
                    existing = by_key.get(key)
                    if existing is None or _concept_state_rank(state) >= _concept_state_rank(str(existing.get("state") or "")):
                        by_key[key] = candidate

        concepts = sorted(
            by_key.values(),
            key=lambda item: (
                {"blocked": 0, "pending": 1, "actioned": 2, "generated": 3}.get(str(item.get("state")), 9),
                -int(item.get("priority_score") or 0) if str(item.get("priority_score") or "").strip() else 0,
                str(item.get("modality") or ""),
                str(item.get("novelty_key") or ""),
            ),
        )
        counts: dict[str, int] = {"generated": 0, "pending": 0, "actioned": 0, "blocked": 0}
        by_modality: dict[str, dict[str, int]] = {}
        for concept in concepts:
            state = str(concept.get("state") or "generated")
            counts[state] = counts.get(state, 0) + 1
            modality = str(concept.get("modality") or "unknown")
            row = by_modality.setdefault(modality, {"generated": 0, "pending": 0, "actioned": 0, "blocked": 0})
            row[state] = row.get(state, 0) + 1

        latest_eval = self.latest_evaluation()
        return {
            "total_unique_concepts": len(concepts),
            "counts": counts,
            "by_modality": by_modality,
            "latest_result_evaluation_id": latest_eval.get("evaluation_id") if latest_eval else None,
            "latest_result_evaluation_path": latest_eval.get("ledger_path") if latest_eval else None,
            "concepts": concepts[: max(0, concept_limit)],
        }

    def write_concept_book(self, *, evaluation_limit: int = 50, concept_limit: int = 200) -> dict[str, Any]:
        """Write a durable concept-book snapshot for audit and replanning.

        The concept book is the liquid-biopsy analogue of an idea/parameter
        book: a compact backend artifact that records which professional
        follow-up concepts are pending, actioned, or blocked. It is overwritten
        with the latest memory snapshot instead of creating UI-facing history.
        """

        memory = self.concept_memory(evaluation_limit=evaluation_limit, concept_limit=concept_limit)
        sections = {
            state: [item for item in memory.get("concepts") or [] if str(item.get("state") or "") == state]
            for state in ("blocked", "pending", "actioned", "generated")
        }
        book = {
            "schema": "liquid_agent.analysis_concept_book.v1",
            "generated_at": _utc_now(),
            "dataset_root": str(self.dataset_root),
            "ledger_root": str(self.root),
            "latest_result_evaluation_id": memory.get("latest_result_evaluation_id"),
            "latest_result_evaluation_path": memory.get("latest_result_evaluation_path"),
            "summary": {
                "total_unique_concepts": memory.get("total_unique_concepts") or 0,
                "counts": memory.get("counts") or {},
                "by_modality": memory.get("by_modality") or {},
            },
            "sections": sections,
            "concepts": memory.get("concepts") or [],
        }
        path = self.root / "analysis_concept_book.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(_jsonable(book), indent=2, ensure_ascii=False), encoding="utf-8")
        book["book_path"] = str(path)
        return book

    def summary(self, *, plan_limit: int | None = None) -> dict[str, Any]:
        latest_plan = self.latest_plan()
        latest_eval = self.latest_evaluation()
        concept_book_path = self.root / "analysis_concept_book.json"
        return {
            "ledger_root": str(self.root),
            "plan_count": len(self._paths("plan")),
            "run_count": len(self._paths("run")),
            "result_evaluation_count": len(self._paths("result_evaluation")),
            "current_plan_id": latest_plan.get("plan_id") if latest_plan else None,
            "latest_result_evaluation_id": latest_eval.get("evaluation_id") if latest_eval else None,
            "analysis_concept_book_path": str(concept_book_path) if concept_book_path.exists() else None,
            "concept_memory": self.concept_memory(concept_limit=20),
            "plan_history": [
                {
                    "plan_id": item.get("plan_id"),
                    "parent_plan_id": item.get("parent_plan_id"),
                    "created_at": item.get("created_at"),
                    "recommended_task_key": item.get("recommended_task_key"),
                    "why_this_plan_is_new": item.get("why_this_plan_is_new"),
                    "plan_novelty": {
                        "status": ((item.get("plan_novelty") or {}).get("status")),
                        "change_drivers": list(((item.get("plan_novelty") or {}).get("change_drivers")) or [])[:8],
                        "concept_memory_delta": ((item.get("plan_novelty") or {}).get("concept_memory_delta")) or {},
                    },
                    "ledger_path": item.get("ledger_path"),
                    "snapshot": {
                        "plan_id": item.get("plan_id"),
                        "goal": item.get("objective"),
                        "workflow_steps": item.get("workflow_steps") or [],
                        "tasks": [
                            {
                                "key": task.get("task_key"),
                                "title": task.get("title"),
                                "rationale": task.get("next_decision_value", ""),
                                "ready": task.get("ready", False),
                                "missing_inputs": task.get("missing_inputs") or [],
                            }
                            for task in item.get("tasks") or []
                        ],
                    },
                }
                for item in self.list_records("plan", limit=plan_limit if plan_limit is not None else len(self._paths("plan")))
            ],
        }

    def write_plan(
        self,
        plan: Any,
        profile: Any,
        *,
        parent_plan_id: str | None = None,
        evidence_used: list[str] | None = None,
        completed_task_keys: set[str] | list[str] | None = None,
        failed_task_keys: set[str] | list[str] | None = None,
        generated_by_task: dict[str, list[str]] | None = None,
        result_evaluation: dict[str, Any] | None = None,
        why_this_plan_is_new: str | None = None,
        persist_audit_duplicate: bool = True,
    ) -> dict[str, Any]:
        latest = self.latest_plan()
        plan_id = self._next_id("plan")
        parent = parent_plan_id or (latest.get("plan_id") if latest else None)
        completed = {str(item) for item in (completed_task_keys or [])}
        failed = {str(item) for item in (failed_task_keys or [])}
        generated_by_task = generated_by_task or {}
        tasks = []
        for idx, task in enumerate(getattr(plan, "tasks", []) or [], start=1):
            key = str(getattr(task, "key", "") or "")
            if key in completed:
                status = "completed"
            elif key in failed:
                status = "failed"
            elif bool(getattr(task, "ready", False)):
                status = "ready"
            else:
                status = "blocked"
            tasks.append(
                {
                    "task_id": f"task_{idx:03d}",
                    "task_key": key,
                    "intent": str(getattr(task, "title", "") or key),
                    "tool": str(getattr(task, "programmatic_api", "") or key),
                    "title": str(getattr(task, "title", "") or key),
                    "status": status,
                    "ready": bool(getattr(task, "ready", False)),
                    "recommended": bool(getattr(task, "recommended", False)),
                    "missing_inputs": list(getattr(task, "missing_inputs", []) or []),
                    "expected_outputs": expected_outputs_for_task(key),
                    "actual_outputs": list(generated_by_task.get(key) or []),
                    "next_decision_value": str(getattr(task, "rationale", "") or "")[:600],
                    "notes": list(getattr(task, "notes", []) or [])[:10],
                }
            )
        explicit_evidence = list(evidence_used or [])
        for attr in (
            "archive_manifest_files",
            "preprocessing_summary_files",
            "cfdna_analysis_summary_files",
            "cfdna_raw_signal_analysis_summary_files",
            "visualization_summary_files",
            "cfdna_raw_signal_summary_files",
            "assistant_review_files",
            "assistant_report_files",
            "method_advice_files",
        ):
            for item in getattr(profile, attr, []) or []:
                explicit_evidence.append(str(item))
        if result_evaluation:
            if result_evaluation.get("ledger_path"):
                explicit_evidence.append(str(result_evaluation["ledger_path"]))
            elif result_evaluation.get("evaluation_id"):
                explicit_evidence.append(str(result_evaluation["evaluation_id"]))
            if result_evaluation.get("analysis_concept_book_path"):
                explicit_evidence.append(str(result_evaluation["analysis_concept_book_path"]))
        concept_book_path = str((result_evaluation or {}).get("analysis_concept_book_path") or "").strip()
        if not concept_book_path:
            existing_concept_book = self.root / "analysis_concept_book.json"
            concept_book_path = str(existing_concept_book) if existing_concept_book.exists() else ""
        if concept_book_path:
            explicit_evidence.append(concept_book_path)
        concept_memory_snapshot = self.concept_memory(concept_limit=20)
        record: dict[str, Any] = {
            "plan_id": plan_id,
            "parent_plan_id": parent,
            "created_at": _utc_now(),
            "dataset_scope": [str(getattr(profile, "input_path", self.dataset_root))],
            "dataset_root": str(getattr(profile, "dataset_root", self.dataset_root)),
            "dataset_name": str(getattr(profile, "dataset_name", self.dataset_root.name)),
            "objective": str(getattr(plan, "goal", "") or "first-pass liquid-biopsy analysis"),
            "evidence_used": sorted(dict.fromkeys(item for item in explicit_evidence if item)),
            "tasks": tasks,
            "workflow_steps": _jsonable(getattr(plan, "workflow_steps", []) or []),
            "recommended_task_key": getattr(plan, "recommended_task_key", None),
            "data_state": _jsonable(getattr(plan, "data_state", {}) or {}),
            "recommendation_audit": _jsonable(getattr(plan, "recommendation_audit", {}) or {}),
            "skills_used": _jsonable(getattr(plan, "skills_used", []) or []),
            "feature_book": _jsonable(getattr(plan, "feature_book", []) or []),
            "user_analysis_idea": _jsonable(getattr(plan, "user_analysis_idea", None)),
            "result_signals": _jsonable((result_evaluation or {}).get("result_signals", [])[:12]),
            "analysis_concepts": _jsonable((result_evaluation or {}).get("analysis_concepts", [])[:12]),
            "pending_analysis_concepts": _jsonable(
                (result_evaluation or {}).get("pending_analysis_concepts", [])[:12]
            ),
            "actioned_analysis_concepts": _jsonable(
                (result_evaluation or {}).get("actioned_analysis_concepts", [])[:12]
            ),
            "blocked_analysis_concepts": _jsonable(
                (result_evaluation or {}).get("blocked_analysis_concepts", [])[:12]
            ),
            "method_advice": _jsonable((result_evaluation or {}).get("method_advice", [])[:8]),
            "verification_issues": _jsonable((result_evaluation or {}).get("verification_issues", [])[:12]),
            "result_evaluation_id": (result_evaluation or {}).get("evaluation_id"),
            "result_evaluation_path": (result_evaluation or {}).get("ledger_path"),
            "analysis_concept_book_path": concept_book_path or None,
            "concept_memory": _jsonable(concept_memory_snapshot),
            "notes": list(getattr(plan, "notes", []) or []),
        }
        record["plan_signature"] = _signature_for_plan_record(record)
        previous_signature = latest.get("plan_signature") if latest else None
        concept_memory_delta = _concept_memory_delta(latest, record)
        change_drivers: list[str] = []
        if latest is None:
            change_drivers.append("initial_plan")
        else:
            if previous_signature != record["plan_signature"]:
                change_drivers.append("plan_signature_changed")
            if concept_memory_delta.get("changed"):
                change_drivers.append("concept_memory_changed")
            if result_evaluation:
                change_drivers.append("result_evaluation_recorded")
            if not change_drivers:
                change_drivers.append("duplicate_signature")
        if why_this_plan_is_new:
            change_reason = why_this_plan_is_new
        elif latest is None:
            change_reason = "Initial dataset scan created the first runnable liquid-biopsy plan."
        elif concept_memory_delta.get("changed"):
            change_reason = (
                "Result-driven concept memory changed, so this plan records the updated "
                "pending/actioned/blocked follow-up state before choosing the next step."
            )
        elif previous_signature != record["plan_signature"]:
            change_reason = "New scan/evaluation evidence changed task readiness, completion state, or recommended next action."
        elif result_evaluation and result_evaluation.get("recommended_followups"):
            change_reason = "The latest result evaluation was recorded; the plan is retained for audit even though task structure is unchanged."
        else:
            change_reason = "No new executable evidence changed the task structure; this version is archived for audit."
        record["why_this_plan_is_new"] = change_reason
        repeated_ready_tasks = []
        if latest:
            latest_ready = {
                str(task.get("task_key") or "")
                for task in latest.get("tasks") or []
                if isinstance(task, dict) and str(task.get("status") or "") in {"ready", "blocked"}
            }
            current_ready = {
                str(task.get("task_key") or "")
                for task in tasks
                if str(task.get("status") or "") in {"ready", "blocked"}
            }
            repeated_ready_tasks = sorted(item for item in current_ready & latest_ready if item)
        record["plan_novelty"] = {
            "status": "initial" if latest is None else ("new_or_changed" if previous_signature != record["plan_signature"] else "audit_duplicate"),
            "previous_plan_id": latest.get("plan_id") if latest else None,
            "previous_signature_equal": bool(latest and previous_signature == record["plan_signature"]),
            "repeated_ready_or_blocked_task_keys": repeated_ready_tasks,
            "requires_new_evidence_for_repeat": bool(latest and previous_signature == record["plan_signature"]),
            "change_drivers": change_drivers,
            "concept_memory_delta": concept_memory_delta,
        }
        if latest and previous_signature == record["plan_signature"] and not persist_audit_duplicate:
            reused_record = dict(record)
            reused_record.update(
                {
                    "plan_id": latest.get("plan_id"),
                    "parent_plan_id": latest.get("parent_plan_id"),
                    "ledger_path": latest.get("ledger_path"),
                    "reused_existing_plan": True,
                    "suppressed_duplicate_write": True,
                    "why_this_plan_is_new": "Reused the latest plan because no new executable evidence changed the task structure.",
                    "plan_novelty": {
                        **record["plan_novelty"],
                        "status": "audit_duplicate_reused",
                        "reused_plan_id": latest.get("plan_id"),
                    },
                }
            )
            try:
                setattr(plan, "plan_id", latest.get("plan_id"))
                setattr(plan, "parent_plan_id", latest.get("parent_plan_id"))
                setattr(plan, "ledger_path", latest.get("ledger_path"))
                setattr(plan, "why_this_plan_is_new", reused_record["why_this_plan_is_new"])
                if result_evaluation:
                    setattr(plan, "result_evaluation", result_evaluation)
            except Exception:
                pass
            return reused_record
        path = self.root / f"{plan_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(_jsonable(record), ensure_ascii=False, indent=2), encoding="utf-8")
        record["ledger_path"] = str(path)
        try:
            setattr(plan, "plan_id", plan_id)
            setattr(plan, "parent_plan_id", parent)
            setattr(plan, "ledger_path", str(path))
            setattr(plan, "why_this_plan_is_new", change_reason)
            if result_evaluation:
                setattr(plan, "result_evaluation", result_evaluation)
        except Exception:
            pass
        return record

    def write_run(
        self,
        *,
        plan_id: str | None,
        task_key: str,
        title: str,
        status: str,
        summary: dict[str, Any] | None = None,
        generated_files: list[str] | None = None,
        verification: dict[str, Any] | None = None,
        failure: dict[str, Any] | None = None,
        recovery_attempts: list[dict[str, Any]] | None = None,
        round_index: int | None = None,
    ) -> dict[str, Any]:
        run_id = self._next_id("run")
        record = {
            "run_id": run_id,
            "plan_id": plan_id,
            "created_at": _utc_now(),
            "round_index": round_index,
            "task_key": task_key,
            "title": title,
            "status": status,
            "summary": summary or {},
            "generated_files": list(generated_files or []),
            "verification": verification or {},
            "failure": failure,
            "recovery_attempts": recovery_attempts or [],
        }
        path = self.root / f"{run_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(_jsonable(record), ensure_ascii=False, indent=2), encoding="utf-8")
        record["ledger_path"] = str(path)
        return record

    def write_evaluation(self, evaluation: dict[str, Any]) -> dict[str, Any]:
        evaluation_id = self._next_id("result_evaluation")
        record = dict(evaluation)
        record.update(
            {
                "evaluation_id": evaluation_id,
                "created_at": evaluation.get("created_at") or _utc_now(),
                "dataset_root": str(evaluation.get("dataset_root") or self.dataset_root),
            }
        )
        path = self.root / f"{evaluation_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(_jsonable(record), ensure_ascii=False, indent=2), encoding="utf-8")
        record["ledger_path"] = str(path)
        try:
            concept_book = self.write_concept_book()
            if concept_book.get("book_path"):
                record["analysis_concept_book_path"] = str(concept_book["book_path"])
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(_jsonable(record), ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            # The evaluation itself is the critical audit artifact. A concept
            # book refresh should never make result evaluation fail.
            pass
        return record

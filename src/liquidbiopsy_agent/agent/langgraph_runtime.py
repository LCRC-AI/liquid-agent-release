from __future__ import annotations
from .privacy import summary_prompt

import json
import multiprocessing
from contextlib import nullcontext
from .conversations import conversation_scope, scoped_thread
import os
import queue
import re
import shlex
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Literal, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from liquidbiopsy_agent.agent.task_storage import runtime_state_dir


AgentIntent = Literal[
    "chat",
    "attach_source",
    "scan",
    "plan",
    "run_next",
    "run_task",
    "run_all",
    "results",
    "metadata",
    "skills",
    "stop",
]


class LiquidAgentState(TypedDict, total=False):
    """Durable orchestration state shared by CLI and Web.

    Only JSON-serializable values belong here. API keys, live clients, callback
    functions, locks, and cancellation primitives are run-scoped dependencies
    supplied through :class:`LiquidAgentContext` and are never checkpointed.
    """

    schema_version: int
    thread_id: str
    request_id: str
    user_message: str
    requested_intent: str
    intent: str
    intent_confidence: float
    intent_summary: str
    task_selector: str
    active_path: str | None
    data_sources: list[dict[str, Any]]
    assistant_goal: str
    mode: str
    metadata_ignored: bool
    metadata_override: dict[str, Any]
    profile: dict[str, Any] | None
    plan: dict[str, Any] | None
    chat_history: list[dict[str, Any]]
    response: str
    route: str
    action: dict[str, Any] | None
    phase: str
    last_error: str | None
    last_result: dict[str, Any] | None
    execution_mode: str
    max_steps: int
    step_count: int
    selected_task_key: str | None
    selected_task_title: str | None
    completed_task_keys: list[str]
    failed_task_keys: list[str]
    generated_by_task: dict[str, list[str]]
    completion_status: str
    next_focus: str
    source_index: int
    source_results: list[dict[str, Any]]
    original_active_path: str | None
    controller_managed: bool


EventCallback = Callable[[dict[str, Any]], None]


@dataclass
class LiquidAgentContext:
    """Non-persistent dependencies for one graph invocation."""

    shell_state: Any
    emit: EventCallback | None = None
    cancel_event: Any | None = None
    approved: bool = False
    interface: str = "shared"
    extras: dict[str, Any] = field(default_factory=dict)

    def publish(self, payload: dict[str, Any]) -> None:
        if self.emit is not None:
            self.emit(dict(payload))

    def cancelled(self) -> bool:
        return bool(
            self.cancel_event is not None
            and getattr(self.cancel_event, "is_set", lambda: False)()
        )


def _json_safe(
    value: Any,
    *,
    _seen: set[int] | None = None,
    _depth: int = 0,
) -> Any:
    """Return a bounded, cycle-safe value suitable for graph checkpoints."""

    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if _depth >= 24:
        return "<max-depth>"

    seen = _seen if _seen is not None else set()
    identity = id(value)
    if identity in seen:
        return "<recursive-reference>"

    if isinstance(value, dict):
        seen.add(identity)
        try:
            return {
                str(key): _json_safe(item, _seen=seen, _depth=_depth + 1)
                for key, item in value.items()
            }
        finally:
            seen.discard(identity)
    if isinstance(value, (list, tuple, set)):
        seen.add(identity)
        try:
            return [
                _json_safe(item, _seen=seen, _depth=_depth + 1)
                for item in value
            ]
        finally:
            seen.discard(identity)
    try:
        converted = asdict(value)
    except (TypeError, ValueError):
        return str(value)
    return _json_safe(converted, _seen=seen, _depth=_depth + 1)


def _compact_history(history: list[dict[str, Any]] | None, *, limit: int = 24) -> list[dict[str, str]]:
    compact: list[dict[str, str]] = []
    for item in list(history or [])[-limit:]:
        role = str(item.get("role") or "").strip()
        content = str(item.get("content") or "").strip()
        if role in {"user", "assistant", "system"} and content:
            compact.append({"role": role, "content": content})
    return compact[-limit:]


def _retained_history(history: list[dict[str, Any]] | None, *, limit: int = 48) -> list[dict[str, Any]]:
    """Keep local conversation state intact across scientific graph operations.

    Text-only prompt compaction is separate: these rows include local attachment
    references and must not be sent directly to a provider.
    """
    return [dict(item) for item in list(history or [])[-limit:]
            if item.get("role") in {"user", "assistant", "system"}
            and (item.get("content") or item.get("image_paths") or item.get("attachment_ids"))]


def _shell_snapshot(shell_state: Any) -> dict[str, Any]:
    return {
        "active_path": getattr(shell_state, "active_path", None),
        "data_sources": _json_safe(list(getattr(shell_state, "data_sources", []) or [])),
        "assistant_goal": str(getattr(shell_state, "assistant_goal", "") or ""),
        "mode": str(getattr(shell_state, "mode", "assistant") or "assistant"),
        "metadata_ignored": bool(getattr(shell_state, "metadata_ignored", False)),
        "metadata_override": _json_safe(dict(getattr(shell_state, "metadata_override", {}) or {})),
        "chat_history": _retained_history(getattr(shell_state, "chat_history", [])),
        "profile": _json_safe(getattr(shell_state, "assistant_profile", None)),
        "plan": _json_safe(getattr(shell_state, "assistant_plan", None)),
    }


def _apply_graph_state_to_shell(graph_state: LiquidAgentState, shell_state: Any) -> None:
    for key in ("active_path", "assistant_goal", "mode", "metadata_ignored"):
        if key in graph_state:
            setattr(shell_state, key, graph_state.get(key))
    if "data_sources" in graph_state:
        shell_state.data_sources = list(graph_state.get("data_sources") or [])
    if "chat_history" in graph_state:
        shell_state.chat_history = _retained_history(graph_state.get("chat_history"))
    if "metadata_override" in graph_state:
        shell_state.metadata_override = dict(graph_state.get("metadata_override") or {})


def _emit(runtime: Runtime[LiquidAgentContext], payload: dict[str, Any]) -> None:
    clean = _json_safe(payload)
    runtime.context.publish(clean)
    try:
        runtime.stream_writer(clean)
    except Exception:
        pass


def _execution_result_details(state: LiquidAgentState) -> dict[str, Any]:
    """Build the stable result contract shared by CLI, Web, and joint runs."""

    generated: list[str] = []
    for values in (state.get("generated_by_task") or {}).values():
        generated.extend(str(value) for value in values or [] if str(value).strip())
    last_result = state.get("last_result") if isinstance(state.get("last_result"), dict) else {}
    summary = last_result.get("summary") if isinstance(last_result.get("summary"), dict) else {}
    for key in ("report_path", "review_json", "review_txt", "output_path", "output_dir"):
        value = summary.get(key)
        if isinstance(value, str) and value.strip():
            generated.append(value)
    generated = list(dict.fromkeys(generated))

    report_paths = [path for path in generated if path.lower().endswith((".md", ".html", ".txt"))]
    table_paths = [path for path in generated if path.lower().endswith((".csv", ".tsv", ".xlsx", ".parquet", ".json", ".jsonl"))]
    figure_paths = [path for path in generated if path.lower().endswith((".png", ".jpg", ".jpeg", ".svg", ".pdf"))]

    findings: list[str] = []
    for key in ("top_findings", "main_findings", "findings"):
        values = summary.get(key)
        if isinstance(values, list):
            findings.extend(str(value).strip() for value in values if str(value).strip())
    summary_text = str(summary.get("summary") or summary.get("message") or "").strip()
    if summary_text and not findings:
        findings.append(summary_text)
    if not findings and state.get("completed_task_keys"):
        findings.append(
            f"Completed {len(state.get('completed_task_keys') or [])} planned liquid-biopsy analysis step(s)."
        )

    plan = state.get("plan") if isinstance(state.get("plan"), dict) else {}
    completed = set(str(item) for item in state.get("completed_task_keys") or [])
    failed = set(str(item) for item in state.get("failed_task_keys") or [])
    remaining = [
        task
        for task in plan.get("tasks") or []
        if isinstance(task, dict)
        and task.get("ready")
        and str(task.get("key") or "") not in completed | failed
    ]
    next_actions: list[str] = []
    if remaining:
        title = str(remaining[0].get("title") or remaining[0].get("key") or "the next analysis step")
        next_actions.append(f"Review the current outputs, then continue with {title} if it answers the scientific goal.")
    elif str(state.get("next_focus") or "").strip():
        next_actions.append(str(state.get("next_focus") or "").strip())
    else:
        next_actions.append("Review the generated report and define a focused follow-up question if more analysis is needed.")

    return {
        "generated_files": generated,
        "report_path": report_paths[-1] if report_paths else None,
        "artifact_counts": {
            "total": len(generated),
            "reports": len(report_paths),
            "tables": len(table_paths),
            "figures": len(figure_paths),
        },
        "top_findings": list(dict.fromkeys(findings))[:4],
        "next_actions": list(dict.fromkeys(next_actions))[:4],
    }


def _write_graph_run_report(
    state: LiquidAgentState,
    *,
    shell_state: Any,
    status: str,
    details: dict[str, Any],
) -> str | None:
    """Write one user-facing Markdown report for every completed graph run."""

    if status == "cancelled" or not state.get("completed_task_keys"):
        return None
    active_path = str(state.get("active_path") or getattr(shell_state, "active_path", "") or "").strip()
    if not active_path:
        return None
    dataset_root = Path((state.get("profile") or {}).get("dataset_root") or active_path).expanduser().resolve()
    if dataset_root.is_file():
        dataset_root = dataset_root.parent
    report_dir = dataset_root / "assistant" / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    token = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    report_path = report_dir / f"autopilot_report_{token}.md"
    plan = state.get("plan") if isinstance(state.get("plan"), dict) else {}
    task_titles = {
        str(task.get("key") or ""): str(task.get("title") or task.get("key") or "Analysis step")
        for task in plan.get("tasks") or []
        if isinstance(task, dict)
    }
    lines = [
        "# Liquid Agent Analysis Report",
        "",
        f"- Generated at: `{datetime.now().isoformat(timespec='seconds')}`",
        f"- Dataset: `{(state.get('profile') or {}).get('dataset_name') or Path(active_path).name}`",
        f"- Input path: `{(state.get('profile') or {}).get('input_path') or active_path}`",
        f"- Status: **{status}**",
    ]
    goal = str(state.get("assistant_goal") or "").strip()
    if goal:
        lines.append(f"- Scientific goal: {goal}")
    lines.extend(["", "## Completed analysis", ""])
    for index, key in enumerate(state.get("completed_task_keys") or [], start=1):
        lines.append(f"{index}. **{task_titles.get(str(key), str(key).replace('_', ' ').title())}**")
    if state.get("failed_task_keys"):
        lines.extend(["", "## Steps needing follow-up", ""])
        for key in state.get("failed_task_keys") or []:
            lines.append(f"- {task_titles.get(str(key), str(key).replace('_', ' ').title())}")
    lines.extend(["", "## Main findings", ""])
    for finding in details.get("top_findings") or ["The planned analysis steps completed and produced reviewable outputs."]:
        lines.append(f"- {finding}")

    generated_files = [str(path) for path in details.get("generated_files") or []]
    try:
        from liquidbiopsy_agent.shell import _result_figure_sections, _result_table_sections

        table_sections = _result_table_sections(generated_files, dataset_root=dataset_root)
        figure_sections = _result_figure_sections(generated_files, dataset_root=dataset_root)
    except Exception:
        table_sections = []
        figure_sections = []
    if table_sections:
        lines.extend(["", "## Result tables", "", *table_sections])
    if figure_sections:
        lines.extend(["", "## Result figures", "", *figure_sections])
    if generated_files:
        lines.extend(["", "## Reproducible output files", ""])
        for path in generated_files[:80]:
            lines.append(f"- `{path}`")
    lines.extend(["", "## Recommended next actions", ""])
    for action in details.get("next_actions") or []:
        lines.append(f"- {action}")
    report_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return str(report_path)


def _isolated_task_worker(
    result_queue: Any,
    task: Any,
    profile: Any,
    shell_state: Any,
    goal: str,
    recovery_history: list[dict[str, Any]],
    cancel_event: Any,
    controller_managed: bool = False,
) -> None:
    """Execute one scientific tool in a killable process group."""

    if os.name != "nt":
        try:
            os.setsid()
        except OSError:
            pass
    try:
        from liquidbiopsy_agent.agent.assistant import execute_assistant_task_with_recovery

        def progress_callback(payload: dict[str, Any]) -> None:
            result_queue.put({"kind": "progress", "payload": _json_safe(payload)})

        scope_id = getattr(profile, "conversation_id", None)
        with conversation_scope(scope_id) if scope_id else nullcontext():
            outcome = execute_assistant_task_with_recovery(
                task,
                profile=profile,
                llm_client=None if controller_managed else shell_state.llm_client(),
                progress_callback=progress_callback,
                cancel_event=cancel_event,
                goal=goal,
                recovery_history=recovery_history,
            )
        result_queue.put(
            {
                "kind": "outcome",
                "success": bool(outcome.success),
                "summary": _json_safe(outcome.summary or {}),
                "failure": _json_safe(outcome.failure or {}),
                "recovery_history": _json_safe(recovery_history),
            }
        )
    except BaseException as exc:
        result_queue.put(
            {
                "kind": "outcome",
                "success": False,
                "summary": {},
                "failure": {
                    "category": "execution_error",
                    "message": f"{type(exc).__name__}: {exc}",
                },
                "recovery_history": _json_safe(recovery_history),
            }
        )


def _execute_task_isolated(
    *,
    task: Any,
    profile: Any,
    shell_state: Any,
    goal: str,
    runtime: Runtime[LiquidAgentContext],
    progress_callback: Callable[[dict[str, Any]], None],
) -> dict[str, Any]:
    """Run a tool in a child process and make forced cancellation truthful."""

    context = multiprocessing.get_context("spawn")
    result_queue = context.Queue()
    child_cancel = context.Event()
    recovery_history = list(getattr(shell_state, "recovery_history", []) or [])
    process = context.Process(
        target=_isolated_task_worker,
        args=(
            result_queue,
            task,
            profile,
            shell_state,
            goal,
            recovery_history,
            child_cancel,
            bool(runtime.context.extras.get("controller_managed")),
        ),
        name=f"liquid-tool-{getattr(task, 'key', 'analysis')}",
    )
    process.start()
    register_worker = runtime.context.extras.get("register_worker_process")
    if callable(register_worker):
        register_worker(process)
    outcome: dict[str, Any] | None = None
    cancel_started_at: float | None = None
    started_at = last_update_at = time.monotonic()
    last_stage = ""
    try:
        while process.is_alive() or outcome is None:
            try:
                item = result_queue.get(timeout=0.05)
            except queue.Empty:
                item = None
            if isinstance(item, dict):
                if item.get("kind") == "progress":
                    last_update_at = time.monotonic()
                    last_stage = str((item.get("payload") or {}).get("message") or (item.get("payload") or {}).get("stage") or "")[:240]
                    progress_callback(dict(item.get("payload") or {}))
                elif item.get("kind") == "outcome":
                    outcome = item
            now = time.monotonic()
            if outcome is None and process.is_alive() and now - last_update_at >= 15:
                elapsed = int(now - started_at)
                progress_callback({
                    "stage": "worker_alive", "worker_alive": True, "elapsed_seconds": elapsed,
                    "message": f"{getattr(task, 'title', 'Analysis')} is still running ({elapsed // 60}m {elapsed % 60:02d}s elapsed). "
                               + (f"Last reported step: {last_stage}" if last_stage else "The worker has not reported a completion count yet."),
                })
                last_update_at = now
            if runtime.context.cancelled():
                child_cancel.set()
                cancel_started_at = cancel_started_at or time.monotonic()
                if process.is_alive() and time.monotonic() - cancel_started_at >= 0.8:
                    try:
                        if os.name != "nt" and process.pid:
                            os.killpg(process.pid, 15)
                        else:
                            process.terminate()
                    except (ProcessLookupError, PermissionError, OSError):
                        process.terminate()
            if not process.is_alive():
                while True:
                    try:
                        item = result_queue.get_nowait()
                    except queue.Empty:
                        break
                    if isinstance(item, dict) and item.get("kind") == "outcome":
                        outcome = item
                    elif isinstance(item, dict) and item.get("kind") == "progress":
                        progress_callback(dict(item.get("payload") or {}))
                break
        process.join(timeout=0.2)
    finally:
        if process.is_alive():
            process.terminate()
            process.join(timeout=0.5)
        if callable(register_worker):
            register_worker(None)
        result_queue.close()
        result_queue.join_thread()
    if runtime.context.cancelled():
        return {
            "success": False,
            "summary": {},
            "failure": {
                "category": "cancelled",
                "message": "Task stopped by the user. Completed checkpoints remain available for resume.",
            },
            "recovery_history": recovery_history,
        }
    if outcome is None:
        return {
            "success": False,
            "summary": {},
            "failure": {
                "category": "execution_error",
                "message": f"The isolated task process exited with code {process.exitcode} without a result.",
            },
            "recovery_history": recovery_history,
        }
    return outcome


def _extract_json_object(text: str) -> dict[str, Any] | None:
    clean = str(text or "").strip()
    if not clean:
        return None
    clean = re.sub(r"^```(?:json)?\s*", "", clean, flags=re.I)
    clean = re.sub(r"\s*```$", "", clean)
    candidates = [clean]
    start = clean.find("{")
    end = clean.rfind("}")
    if start >= 0 and end > start:
        candidates.append(clean[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except Exception:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _plan_task_summaries(plan: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(plan, dict):
        return []
    summaries: list[dict[str, Any]] = []
    for task in plan.get("tasks") or []:
        if not isinstance(task, dict):
            continue
        summaries.append(
            {
                "key": task.get("key"),
                "title": task.get("title"),
                "ready": bool(task.get("ready")),
                "recommended": bool(task.get("recommended")),
                "missing_inputs": list(task.get("missing_inputs") or [])[:4],
            }
        )
    return summaries[:30]


def _exact_control_intent(message: str) -> tuple[str, str] | None:
    """Resolve only controls that must remain reliable without an LLM.

    Ordinary natural language deliberately does not enter this function. It is
    interpreted by the configured LLM with conversation and workspace context.
    """

    text = str(message or "").strip()
    lowered = text.lower()
    if lowered in {"/plan", "/tasks"} or lowered.startswith("/plan "):
        return "plan", ""
    if lowered in {"/run", "/continue"}:
        return "run_next", ""
    if lowered in {"/autopilot", "/run all"}:
        return "run_all", ""
    if lowered.startswith("/run "):
        selector = text[5:].strip()
        if selector:
            return "run_task", selector
    if lowered in {"/results", "/review", "/summary"}:
        return "results", ""
    if lowered == "/metadata" or lowered.startswith("/metadata "):
        return "metadata", ""
    if lowered in {"/skills", "/skill"} or lowered.startswith(("/skills ", "/skill ")):
        return "skills", ""
    if lowered in {"/stop", "/cancel"}:
        return "stop", ""
    if lowered.startswith("/use "):
        return "attach_source", text[5:].strip()
    return None


def _fallback_intent(message: str, state: LiquidAgentState) -> dict[str, Any]:
    """Conservative fallback used only when no live LLM classification exists."""

    text = str(message or "").strip()
    lowered = text.lower()
    if "result follow-up context" in lowered or "artifact path:" in lowered:
        return {"intent": "chat", "task_selector": "", "confidence": 0.9}
    path_match = re.search(r"(?P<path>(?:~|/|[A-Za-z]:[\\/])[^\n\r]+)", text)
    if path_match and any(token in lowered for token in ("use", "attach", "dataset", "folder", "path", "source")):
        return {"intent": "attach_source", "task_selector": path_match.group("path").strip(" '`\""), "confidence": 0.88}
    if any(token in lowered for token in ("run it", "run this", "go ahead", "continue", "execute it", "start it")):
        return {"intent": "run_next", "task_selector": "", "confidence": 0.78}
    if any(token in lowered for token in ("run all", "autopilot", "end-to-end", "end to end")):
        return {"intent": "run_all", "task_selector": "", "confidence": 0.8}
    if re.match(r"^\s*(?:please\s+)?plan\b", lowered) or any(
        token in lowered
        for token in ("make a plan", "create a plan", "new plan", "replan", "what is your plan", "what's your plan")
    ):
        return {"intent": "plan", "task_selector": "", "goal": text, "confidence": 0.72}
    for task in _plan_task_summaries(state.get("plan")):
        title = str(task.get("title") or "").lower()
        key = str(task.get("key") or "").lower().replace("_", " ")
        if (title and title in lowered) or (key and key in lowered):
            action = "run_task" if any(
                token in lowered
                for token in (
                    "run",
                    "execute",
                    "start",
                    "perform",
                    "create",
                    "generate",
                    "make",
                    "analyze",
                    "analyse",
                    "encode",
                    "visualize",
                    "visualise",
                    "plot",
                )
            ) else "plan"
            return {"intent": action, "task_selector": str(task.get("key") or ""), "confidence": 0.75}
    imperative = re.match(
        r"^\s*(?:please\s+)?(run|execute|start|perform|create|generate|make|analy[sz]e|encode|visuali[sz]e|plot)\b",
        lowered,
    )
    scientific = any(
        token in lowered
        for token in (
            "cfdna",
            "ctdna",
            "fragment",
            "cnv",
            "methyl",
            "variant",
            "vaf",
            "signal",
            "sample",
            "cohort",
            "feature",
            "qc",
        )
    )
    if state.get("active_path") and imperative and scientific:
        return {
            "intent": "run_task",
            "task_selector": text,
            "goal": text,
            "confidence": 0.68,
            "summary": "Direct scientific task request.",
        }
    return {"intent": "chat", "task_selector": "", "confidence": 0.35}


def _classify_with_llm(state: LiquidAgentState, shell_state: Any) -> dict[str, Any] | None:
    from liquidbiopsy_agent.agent.skills import get_skill_context

    client = shell_state.llm_client()
    if not getattr(client, "enabled", False):
        return None
    message = str(state.get("user_message") or "").strip()
    prompt = (
        "You are the intent-and-action controller inside Liquid Agent. Interpret the user's latest message "
        "using the full conversation and current liquid-biopsy workspace. Preserve conversational freedom: "
        "do not force the user through a fixed workflow. Decide whether to chat, attach/scan data, create or "
        "revise a plan, run one requested/recommended task, run an approved multi-step workflow, inspect results, "
        "manage metadata/skills, or stop. A phrase such as 'run it' refers to the current recommended plan step. "
        "A request for a different analysis should become plan or run_task with that scientific goal, even when "
        "it differs from the current recommendation. Use run_task only when a matching ready task is already in "
        "the current plan; otherwise use plan so the planner can construct a suitable tool sequence. Never expose "
        "private chain-of-thought. Return JSON only:\n"
        "{\"intent\":\"chat|attach_source|scan|plan|run_next|run_task|run_all|results|metadata|skills|stop\","
        "\"task_selector\":\"task key/title/path or empty\",\"goal\":\"updated scientific goal or empty\","
        "\"confidence\":0.0,\"summary\":\"one short user-visible decision summary\"}\n\n"
        f"Active path: {state.get('active_path') or 'none'}\n"
        f"Current goal: {state.get('assistant_goal') or 'none'}\n"
        f"Current plan: {json.dumps(_plan_task_summaries(state.get('plan')), ensure_ascii=False)}\n"
        f"Relevant professional skills:\n{get_skill_context(query=message, limit=2400, max_docs=4)}\n"
        f"Recent conversation: {json.dumps(_compact_history(state.get('chat_history'), limit=12), ensure_ascii=False)}\n"
        f"Latest user message: {message}"
    )
    try:
        classification_text = client.complete(summary_prompt(
            "Interpret the user's Liquid Agent command against the ready task catalog. Return JSON intent (chat|attach_source|scan|plan|run_next|run_task|run_all|results|metadata|skills|stop), task_selector, goal, confidence, summary. Capability questions are chat, not permission to execute. An explicit 'run it' refers to the current recommendation; do not force a fixed workflow.",
            context={"tasks": _plan_task_summaries(state.get("plan"))}, message=message)) or ""
    except Exception:
        # Intent classification must never make an otherwise valid chat fail.
        # The mature chat path will surface provider errors in its normal,
        # user-facing form if the provider is genuinely unavailable.
        return None
    parsed = _extract_json_object(classification_text)
    if not parsed:
        return None
    intent = str(parsed.get("intent") or "").strip().lower()
    if intent not in {
        "chat",
        "attach_source",
        "scan",
        "plan",
        "run_next",
        "run_task",
        "run_all",
        "results",
        "metadata",
        "skills",
        "stop",
    }:
        return None
    return {
        "intent": intent,
        "task_selector": str(parsed.get("task_selector") or "").strip(),
        "goal": str(parsed.get("goal") or "").strip(),
        "confidence": max(0.0, min(1.0, float(parsed.get("confidence") or 0.0))),
        "summary": str(parsed.get("summary") or "").strip(),
    }


def _prepare_request(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    shell_state = runtime.context.shell_state
    _apply_graph_state_to_shell(state, shell_state)
    snapshot = _shell_snapshot(shell_state)
    for key in ("profile", "plan"):
        if snapshot.get(key) is None and isinstance(state.get(key), dict):
            snapshot[key] = state.get(key)
    return {
        "schema_version": 1,
        "thread_id": str(state.get("thread_id") or uuid.uuid4()),
        "request_id": str(state.get("request_id") or uuid.uuid4()),
        "user_message": str(state.get("user_message") or "").strip(),
        "requested_intent": str(state.get("requested_intent") or "").strip(),
        "intent": "",
        "intent_confidence": 0.0,
        "intent_summary": "",
        "task_selector": str(state.get("task_selector") or "").strip(),
        "response": "",
        "route": "",
        "action": None,
        "last_error": None,
        "phase": "understanding",
        **snapshot,
    }


def _classify_request(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    requested = str(state.get("requested_intent") or "").strip().lower()
    if requested:
        decision = {
            "intent": requested,
            "task_selector": str(state.get("task_selector") or ""),
            "goal": str(state.get("assistant_goal") or ""),
            "confidence": 1.0,
            "summary": "Explicit interface action.",
        }
    else:
        control = _exact_control_intent(str(state.get("user_message") or ""))
        if control is not None:
            explicit_goal = ""
            if control[0] == "plan":
                explicit_goal = re.sub(r"^/(?:plan|tasks)\s*", "", str(state.get("user_message") or ""), flags=re.I).strip()
            decision = {
                "intent": control[0],
                "task_selector": control[1],
                "goal": explicit_goal,
                "confidence": 1.0,
                "summary": "Explicit Liquid Agent command.",
            }
        else:
            decision = _classify_with_llm(state, runtime.context.shell_state) or _fallback_intent(
                str(state.get("user_message") or ""), state
            )
    intent = str(decision.get("intent") or "chat")
    message_lower = str(state.get("user_message") or "").strip().lower()
    asks_for_plan = any(
        token in message_lower
        for token in ("plan", "replan", "规划", "计划", "方案")
    )
    informational_question = bool(
        re.match(r"^(?:what|how|why|which|can|could|would|is|are|do|does)\b", message_lower)
        or "?" in message_lower
        or "？" in message_lower
    )
    if intent == "plan" and informational_question and not asks_for_plan:
        intent = "chat"
    goal = str(decision.get("goal") or "").strip()
    update: LiquidAgentState = {
        "intent": intent,
        "intent_confidence": float(decision.get("confidence") or 0.0),
        "intent_summary": str(decision.get("summary") or "").strip(),
        "task_selector": str(decision.get("task_selector") or state.get("task_selector") or "").strip(),
        "phase": "routing",
    }
    if goal:
        update["assistant_goal"] = goal
    _emit(
        runtime,
        {
            "kind": "agent_decision",
            "intent": intent,
            "summary": update["intent_summary"],
            "confidence": update["intent_confidence"],
        },
    )
    return update


def _route_intent(state: LiquidAgentState) -> str:
    intent = str(state.get("intent") or "chat")
    return intent if intent in {
        "chat",
        "attach_source",
        "scan",
        "plan",
        "run_next",
        "run_task",
        "run_all",
        "results",
        "metadata",
        "skills",
        "stop",
    } else "chat"


def _profile_plan(shell_state: Any, *, include_plan: bool, goal: str = "", controller_managed: bool = False) -> tuple[Any, Any | None]:
    from liquidbiopsy_agent.agent.assistant import plan_assistant_tasks, scan_project_profile
    from liquidbiopsy_agent.shell import _apply_metadata_state_to_profile, _attach_plan_ledger

    if not shell_state.active_path:
        raise ValueError("Attach a dataset folder before scanning or planning.")
    profile = scan_project_profile(shell_state.active_path, fasta_path=shell_state.fasta_path)
    profile = _apply_metadata_state_to_profile(shell_state, profile)
    plan = None
    if include_plan:
        shell_state.assistant_goal = str(goal or shell_state.assistant_goal or "").strip()
        plan = plan_assistant_tasks(profile, goal=shell_state.assistant_goal, llm_client=None if controller_managed else shell_state.llm_client())
        if not controller_managed:
            _attach_plan_ledger(profile, plan)
    shell_state.assistant_profile = profile
    shell_state.assistant_plan = plan
    return profile, plan


def _joint_profile_plan(shell_state: Any, *, include_plan: bool, goal: str = "") -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Build a traceable parent view while preserving per-source scans."""

    from liquidbiopsy_agent.shell import _joint_plan_lines, _scan_joint_source_context

    contexts = _scan_joint_source_context(shell_state)
    sources: list[dict[str, Any]] = []
    for context in contexts:
        sources.append(
            {
                "source": _json_safe(context.get("source")),
                "profile": _json_safe(context.get("profile")),
                "error": str(context.get("error") or "") or None,
            }
        )
    profile_payload = {
        "joint": True,
        "source_count": len(sources),
        "input_path": getattr(shell_state, "active_path", None),
        "sources": sources,
    }
    if not include_plan:
        return profile_payload, None
    shell_state.assistant_goal = str(goal or getattr(shell_state, "assistant_goal", "") or "").strip()
    lines = list(_joint_plan_lines(contexts))
    plan_payload = {
        "joint": True,
        "goal": shell_state.assistant_goal,
        "source_count": len(sources),
        "lines": lines,
        "tasks": [],
        "workflow_steps": [],
        "recommended_task_key": None,
    }
    return profile_payload, plan_payload


def _uses_joint_workspace(shell_state: Any) -> bool:
    from liquidbiopsy_agent.agent.sources import active_sources_from_state

    return len(
        active_sources_from_state(
            getattr(shell_state, "active_path", None),
            list(getattr(shell_state, "data_sources", []) or []),
        )
    ) > 1


def _attach_source_node(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    from liquidbiopsy_agent.shell import _extract_natural_path_request, _set_active_path

    shell_state = runtime.context.shell_state
    candidate = str(state.get("task_selector") or "").strip()
    if not candidate:
        candidate = str(_extract_natural_path_request(str(state.get("user_message") or "")) or "").strip()
    if not candidate:
        return {
            "route": "chat",
            "response": "Choose or paste a local dataset folder path, and I will attach and scan it.",
            "phase": "idle",
        }
    _emit(runtime, {"kind": "agent_step", "phase": "attaching", "message": "Attaching the dataset workspace."})
    resolved = _set_active_path(shell_state, candidate)
    _emit(runtime, {"kind": "agent_step", "phase": "scanning", "message": "Scanning files and metadata."})
    profile, _ = _profile_plan(shell_state, include_plan=False)
    profile_payload = _json_safe(profile)
    response = (
        f"Attached and scanned **{getattr(profile, 'dataset_name', Path(resolved).name)}**.\n\n"
        f"- Workspace: `{resolved}`\n"
        f"- Scanned files: {getattr(profile, 'scanned_file_count', 0)}\n"
        f"- Browser-track inputs: {len(getattr(profile, 'browser_track_inputs', []) or [])}\n"
        f"- Metadata mode: {getattr(getattr(profile, 'metadata_profile', None), 'supervision_mode', 'unsupervised')}\n\n"
        "Tell me the scientific question you want to answer, or ask me to propose a plan."
    )
    shell_state.chat_history = [
        *list(shell_state.chat_history or []),
        {"role": "user", "content": str(state.get("user_message") or candidate)},
        {"role": "assistant", "content": response},
    ][-48:]
    return {
        **_shell_snapshot(shell_state),
        "profile": profile_payload,
        "plan": None,
        "route": "attach_source",
        "response": response,
        "phase": "idle",
    }


def _scan_node(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    shell_state = runtime.context.shell_state
    _emit(runtime, {"kind": "agent_step", "phase": "scanning", "message": "Scanning the current workspace."})
    if _uses_joint_workspace(shell_state):
        profile, _ = _joint_profile_plan(shell_state, include_plan=False)
        response = (
            f"Scanned **{profile.get('source_count', 0)} attached sources** independently. "
            "Source-level evidence remains separate and traceable; request a plan to review the joint workflow."
        )
        return {
            **_shell_snapshot(shell_state),
            "profile": profile,
            "plan": state.get("plan"),
            "route": "scan",
            "response": response,
            "phase": "idle",
        }
    profile, _ = _profile_plan(shell_state, include_plan=False)
    response = (
        f"Scanned **{getattr(profile, 'dataset_name', 'the current dataset')}**: "
        f"{getattr(profile, 'scanned_file_count', 0)} files are in the current inventory. "
        "Ask a scientific question or request a plan when you are ready."
    )
    return {
        **_shell_snapshot(shell_state),
        "profile": _json_safe(profile),
        "plan": None,
        "route": "scan",
        "response": response,
        "phase": "idle",
    }


def _plan_node(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    shell_state = runtime.context.shell_state
    message = str(state.get("user_message") or "").strip()
    goal = str(state.get("assistant_goal") or "").strip()
    if message and not message.startswith("/"):
        goal = goal or message
    _emit(runtime, {"kind": "agent_step", "phase": "planning", "message": "Reading the workspace and building a result-aware plan."})
    if _uses_joint_workspace(shell_state):
        profile_payload, plan_payload = _joint_profile_plan(shell_state, include_plan=True, goal=goal)
        response = (
            f"I created a source-aware plan for **{plan_payload.get('source_count', 0)} attached sources**. "
            "Each source will be scanned and analyzed independently before a joint inventory and report are written."
        )
        return {
            **_shell_snapshot(shell_state),
            "profile": profile_payload,
            "plan": plan_payload,
            "route": "plan",
            "response": response,
            "phase": "awaiting_approval",
            "action": {"type": "review_plan"},
        }
    profile, plan = _profile_plan(shell_state, include_plan=True, goal=goal)
    plan_payload = _json_safe(plan)
    ready = [task for task in plan_payload.get("tasks", []) if task.get("ready")]
    recommended = next((task for task in ready if task.get("recommended")), ready[0] if ready else None)
    if recommended:
        response = (
            f"I created a {len(plan_payload.get('workflow_steps') or plan_payload.get('tasks') or [])}-step plan for "
            f"**{getattr(profile, 'dataset_name', 'this dataset')}**. The next actionable step is "
            f"**{recommended.get('title') or recommended.get('key')}**. Review the Plan panel, then say `run it`, "
            "request a different analysis, or edit the goal in natural language."
        )
    else:
        response = (
            "I refreshed the plan, but no safe runnable step is currently available. "
            "The Plan panel lists the missing inputs and the best next setup action."
        )
    shell_state.chat_history = [
        *list(shell_state.chat_history or []),
        {"role": "user", "content": message or "Create a plan."},
        {"role": "assistant", "content": response},
    ][-48:]
    _emit(
        runtime,
        {
            "kind": "workflow_plan",
            "plan_id": plan_payload.get("plan_id"),
            "workflow_steps": plan_payload.get("workflow_steps") or [],
            "recommended_task_key": plan_payload.get("recommended_task_key"),
        },
    )
    return {
        **_shell_snapshot(shell_state),
        "profile": _json_safe(profile),
        "plan": plan_payload,
        "route": "plan",
        "response": response,
        "phase": "awaiting_approval",
        "action": {"type": "review_plan"},
    }


def _chat_node(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    shell_state = runtime.context.shell_state
    message = str(state.get("user_message") or "").strip()
    runner = runtime.context.extras.get("chat_runner")
    if not callable(runner):
        from liquidbiopsy_agent.shell import _run_chat

        class _SilentConsole:
            def print(self, *_args: Any, **_kwargs: Any) -> None:
                return None

        runner = lambda active_state, prompt: _run_chat(_SilentConsole(), active_state, prompt)
    runner(shell_state, message)
    history = _retained_history(shell_state.chat_history)
    reply = ""
    if history and history[-1].get("role") == "assistant":
        reply = str(history[-1].get("content") or "").strip()
    if not reply:
        reply = "The configured LLM did not return a response. Check the provider key, model, quota, and network, then retry."
    snapshot = _shell_snapshot(shell_state)
    if snapshot.get("profile") is None:
        snapshot["profile"] = state.get("profile")
    if snapshot.get("plan") is None:
        snapshot["plan"] = state.get("plan")
    return {
        **snapshot,
        "chat_history": history,
        "route": "chat",
        "response": reply,
        "phase": "idle",
    }


def _run_request_node(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    shell_state = runtime.context.shell_state
    if not shell_state.active_path:
        return {
            "route": "chat",
            "response": "Attach a dataset folder before starting an analysis.",
            "phase": "idle",
        }
    execution_mode = "autopilot" if state.get("intent") == "run_all" else "single"
    task_selector = str(state.get("task_selector") or "").strip()
    if state.get("intent") == "run_next":
        task_selector = ""
    plan_payload = state.get("plan") if isinstance(state.get("plan"), dict) else None
    profile_payload = state.get("profile") if isinstance(state.get("profile"), dict) else None
    goal = str(state.get("assistant_goal") or "").strip()

    def matching_ready_task(plan: dict[str, Any] | None, selector: str) -> dict[str, Any] | None:
        if not plan:
            return None
        tasks = [task for task in plan.get("tasks") or [] if isinstance(task, dict)]
        if selector.isdigit():
            index = int(selector) - 1
            if 0 <= index < len(tasks) and tasks[index].get("ready"):
                return tasks[index]
            return None
        wanted = re.sub(r"[^a-z0-9]+", " ", selector.lower()).strip()
        for task in tasks:
            if not task.get("ready"):
                continue
            key = re.sub(r"[^a-z0-9]+", " ", str(task.get("key") or "").lower()).strip()
            title = re.sub(r"[^a-z0-9]+", " ", str(task.get("title") or "").lower()).strip()
            if wanted in {key, title} or (title and title in wanted) or (key and key in wanted):
                return task
        return None

    selected = matching_ready_task(plan_payload, task_selector) if task_selector else None
    if not plan_payload or (state.get("intent") == "run_task" and goal and selected is None):
        profile, plan = _profile_plan(
            shell_state,
            include_plan=True,
            goal=goal or str(state.get("user_message") or "").strip(),
        )
        profile_payload = _json_safe(profile)
        plan_payload = _json_safe(plan)
        selected = matching_ready_task(plan_payload, task_selector) if task_selector else None
    selected_title = ""
    if selected is not None:
        task_selector = str(selected.get("key") or task_selector)
        selected_title = str(selected.get("title") or task_selector)
    if not task_selector and plan_payload:
        recommended_key = str(plan_payload.get("recommended_task_key") or "")
        selected = next(
            (
                task
                for task in plan_payload.get("tasks") or []
                if isinstance(task, dict)
                and task.get("ready")
                and (not recommended_key or str(task.get("key") or "") == recommended_key)
            ),
            None,
        )
        if isinstance(selected, dict):
            task_selector = str(selected.get("key") or "")
            selected_title = str(selected.get("title") or task_selector)
    step_label = "recommended step" if state.get("intent") == "run_next" else "requested analysis"
    response = (
        f"The {step_label}, **{selected_title or 'the selected task'}**, is ready for the shared LangGraph job runner. "
        "Progress, cancellation, checkpoint recovery, Results refresh, and the next result-aware plan will remain visible."
    )
    return {
        **_shell_snapshot(shell_state),
        "profile": profile_payload,
        "plan": plan_payload,
        "route": "run",
        "response": response,
        "phase": "queued",
        "execution_mode": execution_mode,
        "task_selector": task_selector,
        "action": {
            "type": "start_graph_run",
            "execution_mode": execution_mode,
            "task_selector": task_selector,
        },
    }


def _simple_route_node(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    intent = str(state.get("intent") or "chat")
    messages = {
        "results": "I will refresh the user-facing Results view for this conversation.",
        "metadata": "I will open the metadata and label decision for the active workspace.",
        "skills": "I will open the professional skills and local preferences available to this agent.",
        "stop": "A stop request has been sent to the active graph run. Completed checkpoints remain reusable.",
    }
    return {
        "route": intent,
        "response": messages.get(intent, "Ready."),
        "phase": "idle",
        "action": {"type": intent},
    }


def _metadata_node(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    """Apply metadata controls in the shared durable agent state."""

    from liquidbiopsy_agent.utils.storage import resolve_data_path

    shell_state = runtime.context.shell_state
    message = str(state.get("user_message") or "/metadata").strip()
    try:
        parts = shlex.split(message)
    except ValueError as exc:
        return {"route": "metadata", "response": f"Invalid metadata command: {exc}", "phase": "idle"}
    action = parts[1].lower() if len(parts) >= 2 else "show"
    if action in {"ignore", "off"}:
        shell_state.metadata_ignored = True
        shell_state.metadata_override = {}
    elif action == "rescan":
        shell_state.metadata_ignored = False
        shell_state.metadata_override = {}
    elif action == "use":
        if len(parts) < 5:
            return {
                "route": "metadata",
                "response": "Usage: `/metadata use <table> <sample_col> <label_col>`",
                "phase": "idle",
            }
        try:
            table = str(resolve_data_path(parts[2], path_kind="metadata table", must_exist=True))
        except Exception as exc:
            return {"route": "metadata", "response": str(exc), "phase": "idle"}
        shell_state.metadata_ignored = False
        shell_state.metadata_override = {
            "labels_table": table,
            "labels_sample_col": parts[3],
            "labels_label_col": parts[4],
        }
    elif action not in {"show", "list", "ls"}:
        return {
            "route": "metadata",
            "response": "Usage: `/metadata [show|use|ignore|rescan]`",
            "phase": "idle",
        }

    if not shell_state.active_path:
        response = (
            "Metadata labels are ignored for this conversation. Attach a dataset when you are ready."
            if shell_state.metadata_ignored
            else "Attach a dataset source first, then use `/metadata` to inspect label candidates."
        )
        return {**_shell_snapshot(shell_state), "route": "metadata", "response": response, "phase": "idle"}

    _emit(runtime, {"kind": "agent_step", "phase": "scanning", "message": "Refreshing metadata and label decisions."})
    profile, plan = _profile_plan(
        shell_state,
        include_plan=True,
        goal=str(state.get("assistant_goal") or ""),
    )
    metadata = getattr(profile, "metadata_profile", None)
    mode = str(getattr(metadata, "supervision_mode", "unsupervised") or "unsupervised")
    label = str(getattr(metadata, "label_col", "") or "none")
    coverage = float(getattr(metadata, "sample_coverage", 0.0) or 0.0)
    response = (
        f"Metadata decision updated: **{mode}** mode, label **{label}**, "
        f"sample coverage **{coverage:.0%}**. The current plan was rebuilt from this decision."
    )
    return {
        **_shell_snapshot(shell_state),
        "profile": _json_safe(profile),
        "plan": _json_safe(plan),
        "route": "metadata",
        "response": response,
        "phase": "idle",
        "action": {"type": "metadata", "operation": action},
    }


def _finalize_request(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    _apply_graph_state_to_shell(state, runtime.context.shell_state)
    _emit(
        runtime,
        {
            "kind": "agent_response",
            "route": state.get("route") or state.get("intent") or "chat",
            "phase": state.get("phase") or "idle",
            "message": state.get("response") or "",
        },
    )
    return {"phase": str(state.get("phase") or "idle")}


def _execution_prepare(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    shell_state = runtime.context.shell_state
    _apply_graph_state_to_shell(state, shell_state)
    if runtime.context.cancelled():
        return {"completion_status": "cancelled", "phase": "cancelled"}
    goal = str(state.get("assistant_goal") or getattr(shell_state, "assistant_goal", "") or "").strip()
    _emit(runtime, {"kind": "agent_step", "phase": "observing", "message": "Inspecting the latest workspace state."})
    options = {"controller_managed": True} if state.get("controller_managed") else {}
    profile, plan = _profile_plan(shell_state, include_plan=True, goal=goal, **options)
    plan_payload = _json_safe(plan)
    _emit(
        runtime,
        {
            "kind": "capability_snapshot" if state.get("controller_managed") else "workflow_plan",
            "plan_id": plan_payload.get("plan_id"),
            "workflow_steps": plan_payload.get("workflow_steps") or [],
            "recommended_task_key": plan_payload.get("recommended_task_key"),
        },
    )
    return {
        **_shell_snapshot(shell_state),
        "profile": _json_safe(profile),
        "plan": plan_payload,
        "phase": "selecting",
        "step_count": int(state.get("step_count") or 0),
        "max_steps": max(1, int(state.get("max_steps") or (12 if state.get("execution_mode") == "autopilot" else 1))),
        "completed_task_keys": list(state.get("completed_task_keys") or []),
        "failed_task_keys": list(state.get("failed_task_keys") or []),
        "generated_by_task": dict(state.get("generated_by_task") or {}),
        "completion_status": "running",
    }


def _execution_select(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    if runtime.context.cancelled():
        return {"completion_status": "cancelled", "phase": "cancelled", "selected_task_key": None}
    plan = state.get("plan") or {}
    already_attempted = {
        *[str(value) for value in state.get("completed_task_keys") or []],
        *[str(value) for value in state.get("failed_task_keys") or []],
    }
    tasks = [
        task
        for task in plan.get("tasks") or []
        if isinstance(task, dict)
        and task.get("ready")
        and str(task.get("key") or "") not in already_attempted
    ]
    selector = str(state.get("task_selector") or "").strip().lower()
    selected: dict[str, Any] | None = None
    if selector:
        normalized = re.sub(r"[^a-z0-9]+", " ", selector).strip()
        for task in tasks:
            values = {
                str(task.get("key") or "").lower(),
                str(task.get("title") or "").lower(),
                re.sub(r"[^a-z0-9]+", " ", str(task.get("key") or "").lower()).strip(),
                re.sub(r"[^a-z0-9]+", " ", str(task.get("title") or "").lower()).strip(),
            }
            if selector in values or normalized in values:
                selected = task
                break
    if selector and selected is None:
        return {
            "selected_task_key": None,
            "selected_task_title": None,
            "completion_status": "idle",
            "next_focus": (
                f"The requested task `{state.get('task_selector')}` is not a ready tool in the current plan. "
                "Revise the scientific goal so the planner can construct the required analysis."
            ),
            "phase": "finalizing",
        }
    if selected is None:
        recommended_key = str(plan.get("recommended_task_key") or "")
        selected = next((task for task in tasks if str(task.get("key") or "") == recommended_key), None)
    if selected is None and tasks:
        selected = tasks[0]
    if selected is None:
        return {
            "selected_task_key": None,
            "selected_task_title": None,
            "completion_status": "idle",
            "next_focus": str(plan.get("why_this_plan_is_new") or "No runnable task remains in the current plan."),
            "phase": "finalizing",
        }
    return {
        "selected_task_key": str(selected.get("key") or ""),
        "selected_task_title": str(selected.get("title") or selected.get("key") or ""),
        "phase": "executing",
    }


def _execution_has_task(state: LiquidAgentState) -> str:
    if state.get("completion_status") == "cancelled":
        return "finalize"
    return "execute" if state.get("selected_task_key") else "finalize"


def _execution_execute(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    from liquidbiopsy_agent.agent.assistant import execute_assistant_task_with_recovery, _find_task

    shell_state = runtime.context.shell_state
    if runtime.context.cancelled():
        return {"completion_status": "cancelled", "phase": "cancelled"}
    profile, plan = _profile_plan(
        shell_state,
        include_plan=True,
        goal=str(state.get("assistant_goal") or shell_state.assistant_goal or ""),
        **({"controller_managed": True} if state.get("controller_managed") else {}),
    )
    task = _find_task(plan, str(state.get("selected_task_key") or ""))
    if task is None or not task.ready:
        return {
            "failed_task_keys": [*list(state.get("failed_task_keys") or []), str(state.get("selected_task_key") or "unknown")],
            "last_error": "The selected task is no longer runnable after the latest rescan.",
            "phase": "evaluating",
        }
    _emit(runtime, {"kind": "task_started", "task_key": task.key, "title": task.title})

    def progress_callback(progress: dict[str, Any]) -> None:
        _emit(
            runtime,
            {
                "kind": "progress",
                "task_key": task.key,
                "title": task.title,
                "payload": _json_safe(progress),
            },
        )

    if runtime.context.interface == "web" and runtime.context.extras.get("isolate_tools", True):
        outcome_payload = _execute_task_isolated(
            task=task,
            profile=profile,
            shell_state=shell_state,
            goal=plan.goal,
            runtime=runtime,
            progress_callback=progress_callback,
        )
        shell_state.recovery_history = list(outcome_payload.get("recovery_history") or shell_state.recovery_history)
        success = bool(outcome_payload.get("success"))
        summary = _json_safe(outcome_payload.get("summary") or {})
        failure = _json_safe(outcome_payload.get("failure") or {})
    else:
        task_executor = runtime.context.extras.get("task_executor") or execute_assistant_task_with_recovery
        outcome = task_executor(
            task,
            profile=profile,
            llm_client=None if state.get("controller_managed") else shell_state.llm_client(),
            progress_callback=progress_callback,
            cancel_event=runtime.context.cancel_event,
            goal=plan.goal,
            recovery_history=shell_state.recovery_history,
        )
        success = bool(outcome.success)
        summary = _json_safe(outcome.summary or {})
        failure = _json_safe(outcome.failure or {})
    if not success:
        cancelled = str(failure.get("category") or "").lower() == "cancelled" or runtime.context.cancelled()
        _emit(
            runtime,
            {
                "kind": "task_cancelled" if cancelled else "task_failed",
                "task_key": task.key,
                "title": task.title,
                "failure": failure,
            },
        )
        return {
            "last_error": str(failure.get("message") or f"{task.title} did not complete."),
            "last_result": {"task_key": task.key, "success": False, "failure": failure},
            "failed_task_keys": [*list(state.get("failed_task_keys") or []), task.key],
            "completion_status": "cancelled" if cancelled else "running_with_failures",
            "step_count": int(state.get("step_count") or 0) + 1,
            "phase": "evaluating",
        }
    generated = _generated_output_paths(summary)
    generated_by_task = dict(state.get("generated_by_task") or {})
    generated_by_task[task.key] = list(dict.fromkeys(generated))[:100]
    _emit(
        runtime,
        {
            "kind": "task_completed",
            "task_key": task.key,
            "title": task.title,
            "summary_excerpt": str(summary.get("summary") or summary.get("message") or "")[:500],
        },
    )
    shell_state.last_completed_task_key = task.key
    shell_state.last_completed_task_title = task.title
    return {
        "last_result": {"task_key": task.key, "task_title": task.title, "success": True, "summary": summary},
        "completed_task_keys": [*list(state.get("completed_task_keys") or []), task.key],
        "generated_by_task": generated_by_task,
        "step_count": int(state.get("step_count") or 0) + 1,
        "last_error": None,
        "phase": "evaluating",
    }


def _generated_output_paths(summary: Any) -> list[str]:
    """Include nested module tables/figures, not just the suite's JSON wrapper."""
    output_root = summary.get("output_dir") if isinstance(summary, dict) else None
    root = Path(output_root).resolve() if output_root else None
    paths: list[str] = []
    def collect(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key not in {"auto_preprocessing", "llm_preprocessing_decision", "auto_recovery"}:
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)
        elif isinstance(value, (str, Path)) and "/" in str(value):
            try:
                path = Path(value).resolve()
                if path.exists() and (root is None or path.is_relative_to(root)):
                    paths.append(str(path))
            except OSError:
                pass
    collect(summary)
    return list(dict.fromkeys(paths))


def _execution_replan(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    shell_state = runtime.context.shell_state
    if runtime.context.cancelled() or state.get("completion_status") == "cancelled":
        return {"completion_status": "cancelled", "phase": "finalizing"}
    _emit(runtime, {"kind": "agent_step", "phase": "evaluating", "message": "Reading the new outputs and checking scientific prerequisites."})
    profile, plan = _profile_plan(
        shell_state,
        include_plan=True,
        goal=str(state.get("assistant_goal") or shell_state.assistant_goal or ""),
        **({"controller_managed": True} if state.get("controller_managed") else {}),
    )
    plan_payload = _json_safe(plan)
    _emit(
        runtime,
        {
            "kind": "capability_snapshot" if state.get("controller_managed") else "workflow_replanned",
            "plan_id": plan_payload.get("plan_id"),
            "workflow_steps": plan_payload.get("workflow_steps") or [],
            "recommended_task_key": plan_payload.get("recommended_task_key"),
            "message": str(plan_payload.get("why_this_plan_is_new") or "The next plan was derived from the new outputs."),
        },
    )
    return {
        **_shell_snapshot(shell_state),
        "profile": _json_safe(profile),
        "plan": plan_payload,
        "selected_task_key": None,
        "selected_task_title": None,
        "task_selector": "",
        "next_focus": str(plan_payload.get("why_this_plan_is_new") or ""),
        "phase": "selecting",
    }


def _execution_continue(state: LiquidAgentState) -> str:
    if state.get("completion_status") == "cancelled":
        return "finalize"
    if state.get("execution_mode") != "autopilot":
        return "finalize"
    if int(state.get("step_count") or 0) >= int(state.get("max_steps") or 1):
        return "finalize"
    plan = state.get("plan") or {}
    ready = [task for task in plan.get("tasks") or [] if isinstance(task, dict) and task.get("ready")]
    return "select" if ready else "finalize"


def _execution_finalize(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    status = str(state.get("completion_status") or "completed")
    if status in {"running", "running_with_failures", "idle"}:
        status = "completed_with_skips" if state.get("failed_task_keys") else "completed"
    if runtime.context.cancelled():
        status = "cancelled"
    working_state: LiquidAgentState = dict(state)
    details = _execution_result_details(working_state)
    try:
        report_path = _write_graph_run_report(
            working_state,
            shell_state=runtime.context.shell_state,
            status=status,
            details=details,
        )
    except Exception as exc:
        report_path = None
        _emit(runtime, {"kind": "report_warning", "message": f"{type(exc).__name__}: {exc}"})
    if report_path:
        generated_by_task = dict(working_state.get("generated_by_task") or {})
        generated_by_task["final_report"] = [report_path]
        working_state["generated_by_task"] = generated_by_task
        details = _execution_result_details(working_state)
    result = {
        "completion_status": status,
        "executed_task_count": len(state.get("completed_task_keys") or []),
        "failed_task_count": len(state.get("failed_task_keys") or []),
        "completed_task_keys": list(state.get("completed_task_keys") or []),
        "executed_task_keys": list(state.get("completed_task_keys") or []),
        "failed_task_keys": list(state.get("failed_task_keys") or []),
        "next_focus": state.get("next_focus") or "",
        "last_result": state.get("last_result"),
        "profile": state.get("profile"),
        "plan": state.get("plan"),
        **details,
    }
    _apply_graph_state_to_shell(working_state, runtime.context.shell_state)
    shell_state = runtime.context.shell_state
    if report_path:
        shell_state.last_completed_task_key = "autopilot" if state.get("execution_mode") == "autopilot" else str((state.get("completed_task_keys") or ["analysis"])[-1])
        shell_state.last_completed_task_title = "Adaptive analysis run" if state.get("execution_mode") == "autopilot" else "Analysis step"
        shell_state.last_result_excerpt = f"report={report_path}"
    _emit(runtime, {"kind": "graph_run_finished", **result})
    return {
        "completion_status": status,
        "phase": status,
        "action": {"type": "graph_run_finished", "result": result},
    }


def _multi_source_prepare(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    sources = [item for item in state.get("data_sources") or [] if isinstance(item, dict) and item.get("path")]
    _emit(
        runtime,
        {
            "kind": "agent_step",
            "phase": "source_orchestration",
            "message": f"Preparing a traceable analysis across {len(sources)} attached sources.",
        },
    )
    return {
        "source_index": 0,
        "source_results": [],
        "original_active_path": state.get("active_path"),
        "completion_status": "running",
        "phase": "source_orchestration",
    }


def _multi_source_execute(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    sources = [item for item in state.get("data_sources") or [] if isinstance(item, dict) and item.get("path")]
    index = int(state.get("source_index") or 0)
    if runtime.context.cancelled() or index >= len(sources):
        return {"completion_status": "cancelled" if runtime.context.cancelled() else "running"}
    source = sources[index]
    source_id = str(source.get("source_id") or source.get("name") or index + 1)
    source_name = str(source.get("name") or Path(str(source.get("path"))).name)
    _emit(
        runtime,
        {
            "kind": "source_started",
            "source_id": source_id,
            "name": source_name,
            "path": source.get("path"),
            "source_index": index + 1,
            "source_count": len(sources),
        },
    )
    parent_shell = runtime.context.shell_state
    child_shell = replace(
        parent_shell,
        graph_thread_id=f"{getattr(parent_shell, 'graph_thread_id', state.get('thread_id') or 'agent')}::{source_id}",
        active_path=str(source.get("path")),
        data_sources=[],
        assistant_profile=None,
        assistant_plan=None,
        blood_profile=None,
        blood_plan=None,
    )
    child_graph = runtime.context.extras["execution_graph"]
    child_config = runtime.context.extras["child_config"](source_id)
    child_payload: LiquidAgentState = {
        "thread_id": f"{state.get('thread_id')}::{source_id}",
        "request_id": str(uuid.uuid4()),
        "execution_mode": state.get("execution_mode") or "single",
        "task_selector": state.get("task_selector") or "",
        "max_steps": state.get("max_steps") or 1,
        "step_count": 0,
        "completed_task_keys": [],
        "failed_task_keys": [],
        "generated_by_task": {},
        **_shell_snapshot(child_shell),
    }
    child_context = LiquidAgentContext(
        shell_state=child_shell,
        emit=lambda payload: _emit(runtime, {"source_id": source_id, **payload}),
        cancel_event=runtime.context.cancel_event,
        approved=True,
        interface=runtime.context.interface,
        extras={
            key: runtime.context.extras.get(key)
            for key in ("isolate_tools", "register_worker_process", "task_executor")
            if key in runtime.context.extras
        },
    )
    child_result = child_graph.invoke(child_payload, config=child_config, context=child_context)
    action = child_result.get("action") if isinstance(child_result, dict) else None
    result = action.get("result") if isinstance(action, dict) and isinstance(action.get("result"), dict) else child_result
    source_results = [
        *list(state.get("source_results") or []),
        {"source": _json_safe(source), "payload": _json_safe(result)},
    ]
    _emit(runtime, {"kind": "source_finished", "source_id": source_id, "name": source_name, "payload": _json_safe(result)})
    return {
        "source_index": index + 1,
        "source_results": source_results,
        "completion_status": "cancelled" if runtime.context.cancelled() else "running",
    }


def _multi_source_continue(state: LiquidAgentState) -> str:
    if state.get("completion_status") == "cancelled":
        return "finalize"
    sources = [item for item in state.get("data_sources") or [] if isinstance(item, dict) and item.get("path")]
    return "execute" if int(state.get("source_index") or 0) < len(sources) else "finalize"


def _multi_source_finalize(state: LiquidAgentState, runtime: Runtime[LiquidAgentContext]) -> LiquidAgentState:
    shell_state = runtime.context.shell_state
    shell_state.active_path = state.get("original_active_path") or state.get("active_path")
    shell_state.data_sources = list(state.get("data_sources") or [])
    source_results = list(state.get("source_results") or [])
    status = "cancelled" if runtime.context.cancelled() or state.get("completion_status") == "cancelled" else "completed"
    summary: dict[str, Any] = {
        "completion_status": status,
        "source_count": len(source_results),
        "source_payloads": source_results,
        "executed_task_count": sum(int((item.get("payload") or {}).get("executed_task_count") or 0) for item in source_results),
        "failed_task_count": sum(int((item.get("payload") or {}).get("failed_task_count") or 0) for item in source_results),
    }
    if source_results and status != "cancelled":
        try:
            from liquidbiopsy_agent.shell import _write_joint_review_report

            summary.update(_json_safe(_write_joint_review_report(shell_state, source_payloads=source_results)))
        except Exception as exc:
            summary["joint_report_error"] = f"{type(exc).__name__}: {exc}"
    if summary.get("report_path"):
        shell_state.last_completed_task_key = "joint_autopilot"
        shell_state.last_completed_task_title = "Joint source-aware analysis"
        shell_state.last_result_excerpt = f"report={summary['report_path']}"
    _emit(runtime, {"kind": "joint_graph_run_finished", **summary})
    return {
        "completion_status": status,
        "phase": status,
        "action": {"type": "graph_run_finished", "result": summary},
    }


def _build_interaction_graph(checkpointer: SqliteSaver) -> Any:
    graph = StateGraph(LiquidAgentState, context_schema=LiquidAgentContext)
    graph.add_node("prepare_request", _prepare_request)
    graph.add_node("classify_request", _classify_request)
    graph.add_node("attach_source", _attach_source_node)
    graph.add_node("scan", _scan_node)
    graph.add_node("plan", _plan_node)
    graph.add_node("chat", _chat_node)
    graph.add_node("run_next", _run_request_node)
    graph.add_node("run_task", _run_request_node)
    graph.add_node("run_all", _run_request_node)
    graph.add_node("results", _simple_route_node)
    graph.add_node("metadata", _metadata_node)
    graph.add_node("skills", _simple_route_node)
    graph.add_node("stop", _simple_route_node)
    graph.add_node("finalize_request", _finalize_request)
    graph.add_edge(START, "prepare_request")
    graph.add_edge("prepare_request", "classify_request")
    graph.add_conditional_edges(
        "classify_request",
        _route_intent,
        {
            "attach_source": "attach_source",
            "scan": "scan",
            "plan": "plan",
            "chat": "chat",
            "run_next": "run_next",
            "run_task": "run_task",
            "run_all": "run_all",
            "results": "results",
            "metadata": "metadata",
            "skills": "skills",
            "stop": "stop",
        },
    )
    for node in (
        "attach_source",
        "scan",
        "plan",
        "chat",
        "run_next",
        "run_task",
        "run_all",
        "results",
        "metadata",
        "skills",
        "stop",
    ):
        graph.add_edge(node, "finalize_request")
    graph.add_edge("finalize_request", END)
    return graph.compile(checkpointer=checkpointer, name="liquid-agent-interaction")


def _build_execution_graph(checkpointer: SqliteSaver) -> Any:
    graph = StateGraph(LiquidAgentState, context_schema=LiquidAgentContext)
    graph.add_node("observe_and_plan", _execution_prepare)
    graph.add_node("select_task", _execution_select)
    graph.add_node("execute_task", _execution_execute)
    graph.add_node("evaluate_and_replan", _execution_replan)
    graph.add_node("finalize_run", _execution_finalize)
    graph.add_edge(START, "observe_and_plan")
    graph.add_edge("observe_and_plan", "select_task")
    graph.add_conditional_edges(
        "select_task",
        _execution_has_task,
        {"execute": "execute_task", "finalize": "finalize_run"},
    )
    graph.add_edge("execute_task", "evaluate_and_replan")
    graph.add_conditional_edges(
        "evaluate_and_replan",
        _execution_continue,
        {"select": "select_task", "finalize": "finalize_run"},
    )
    graph.add_edge("finalize_run", END)
    return graph.compile(checkpointer=checkpointer, name="liquid-agent-analysis")


def _build_multi_source_graph(checkpointer: SqliteSaver) -> Any:
    graph = StateGraph(LiquidAgentState, context_schema=LiquidAgentContext)
    graph.add_node("prepare_sources", _multi_source_prepare)
    graph.add_node("execute_source", _multi_source_execute)
    graph.add_node("finalize_sources", _multi_source_finalize)
    graph.add_edge(START, "prepare_sources")
    graph.add_edge("prepare_sources", "execute_source")
    graph.add_conditional_edges(
        "execute_source",
        _multi_source_continue,
        {"execute": "execute_source", "finalize": "finalize_sources"},
    )
    graph.add_edge("finalize_sources", END)
    return graph.compile(checkpointer=checkpointer, name="liquid-agent-multi-source-analysis")


class LiquidAgentGraphRuntime:
    """Process-wide LangGraph runtime used by every interaction surface."""

    def __init__(self, checkpoint_path: str | Path | None = None) -> None:
        path = Path(checkpoint_path) if checkpoint_path else runtime_state_dir("langgraph") / "checkpoints.sqlite3"
        path = path.expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.checkpoint_path = path
        self._connection = sqlite3.connect(str(path), check_same_thread=False)
        self._checkpointer = SqliteSaver(self._connection)
        self._checkpointer.setup()
        self._interaction_graph = _build_interaction_graph(self._checkpointer)
        self._execution_graph = _build_execution_graph(self._checkpointer)
        self._multi_source_graph = _build_multi_source_graph(self._checkpointer)
        self._thread_locks: dict[str, threading.RLock] = {}
        self._locks_guard = threading.Lock()

    def _thread_lock(self, thread_id: str) -> threading.RLock:
        with self._locks_guard:
            return self._thread_locks.setdefault(thread_id, threading.RLock())

    @staticmethod
    def _graph_thread_id(thread_id: str, namespace: str) -> str:
        return f"{namespace}::{thread_id}"

    @classmethod
    def _config(cls, thread_id: str, *, namespace: str) -> dict[str, Any]:
        # checkpoint_ns is reserved for compiled subgraph paths. Separate the
        # interaction and analysis histories with stable internal thread IDs.
        return {
            "configurable": {"thread_id": cls._graph_thread_id(thread_id, namespace)},
            "recursion_limit": 200,
        }

    def _merged_shell_snapshot(self, thread_id: str, shell_state: Any, *, namespace: str) -> dict[str, Any]:
        """Merge live interface state without erasing a durable conversation.

        A newly recreated WebSession can be empty while its conversation graph
        still has a valid workspace and history. Conversely, choosing a new
        source in the UI must override the checkpoint. Non-empty live values
        therefore win; otherwise the durable state is retained.
        """

        existing = self.get_state(thread_id, namespace=namespace) or {}
        live = _shell_snapshot(shell_state)
        merged: dict[str, Any] = {}
        for key in ("active_path", "data_sources", "assistant_goal", "chat_history", "profile", "plan"):
            live_value = live.get(key)
            merged[key] = live_value if live_value not in (None, "", []) else existing.get(key, live_value)
        merged["mode"] = live.get("mode") or existing.get("mode") or "assistant"
        return merged

    @scoped_thread
    def invoke_message(
        self,
        *,
        thread_id: str,
        shell_state: Any,
        message: str,
        requested_intent: str = "",
        task_selector: str = "",
        emit: EventCallback | None = None,
        cancel_event: Any | None = None,
        interface: str = "shared",
        extras: dict[str, Any] | None = None,
        state_overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Codex is the sole natural-language controller. Explicit UI/CLI actions
        # and offline diagnostics retain the deterministic graph entrypoints.
        from .behavior_controls import parse_control
        if parse_control(message) is not None:
            # These are local user actions, including slash commands and an
            # offline installation. Never route them through a model or require
            # a linked-task API key just to inspect/forget private experience.
            from .codex_runtime import get_codex_runtime
            return get_codex_runtime().invoke(
                graph=self, thread_id=thread_id, shell_state=shell_state,
                message=message, emit=emit, cancel_event=cancel_event,
                extras=extras, state_overrides=state_overrides)
        provider = getattr(shell_state, "llm_provider", None) or os.getenv("LIQUIDBIOPSY_LLM_PROVIDER", "openai")
        from .task_memory import link_manifest
        linked = link_manifest(thread_id)
        preparing_link = linked.get("status") == "preparing"
        if linked and (preparing_link or not str(message).lstrip().startswith("/")) and (
                provider == "none" or os.getenv("LIQUID_AGENT_CONTROLLER", "codex") != "codex"):
            raise ValueError("Linked-task synthesis requires the configured LLM controller and an API key. Select a model and configure its key, then ask to continue. The saved snapshots are retained; no analysis was run.")
        if (os.getenv("LIQUID_AGENT_CONTROLLER", "codex") == "codex"
                and provider != "none" and (preparing_link or (not requested_intent
                and not str(message).lstrip().startswith("/")))):
            from .codex_runtime import get_codex_runtime
            return get_codex_runtime().invoke(
                graph=self, thread_id=thread_id, shell_state=shell_state,
                message=message, emit=emit, cancel_event=cancel_event,
                extras=extras, state_overrides=state_overrides)
        context = LiquidAgentContext(
            shell_state=shell_state,
            emit=emit,
            cancel_event=cancel_event,
            interface=interface,
            extras=dict(extras or {}),
        )
        snapshot = self._merged_shell_snapshot(thread_id, shell_state, namespace="interaction")
        payload: LiquidAgentState = {
            "thread_id": thread_id,
            "request_id": str(uuid.uuid4()),
            "user_message": str(message or ""),
            "requested_intent": requested_intent,
            "task_selector": task_selector,
            **snapshot,
        }
        for key in ("profile", "plan"):
            if isinstance((state_overrides or {}).get(key), dict):
                payload[key] = _json_safe((state_overrides or {})[key])
        with self._thread_lock(thread_id):
            result = self._interaction_graph.invoke(
                payload,
                config=self._config(thread_id, namespace="interaction"),
                context=context,
            )
        return _json_safe(result)

    @scoped_thread
    def run_analysis(
        self,
        *,
        thread_id: str,
        shell_state: Any,
        execution_mode: Literal["single", "autopilot"] = "single",
        task_selector: str = "",
        max_steps: int | None = None,
        emit: EventCallback | None = None,
        cancel_event: Any | None = None,
        interface: str = "shared",
        register_worker_process: Callable[[Any | None], None] | None = None,
        isolate_tools: bool | None = None,
        task_executor: Callable[..., Any] | None = None,
        controller_managed: bool = False,
    ) -> dict[str, Any]:
        sources = [item for item in _shell_snapshot(shell_state).get("data_sources") or [] if isinstance(item, dict) and item.get("path")]
        graph = self._multi_source_graph if len(sources) > 1 else self._execution_graph
        namespace = "multi" if len(sources) > 1 else "analysis"
        context = LiquidAgentContext(
            shell_state=shell_state,
            emit=emit,
            cancel_event=cancel_event,
            approved=True,
            interface=interface,
            extras={
                "execution_graph": self._execution_graph,
                "child_config": lambda source_id: self._config(f"{thread_id}::source::{source_id}", namespace="analysis"),
                "register_worker_process": register_worker_process,
                "isolate_tools": interface == "web" if isolate_tools is None else bool(isolate_tools),
                "task_executor": task_executor,
                "controller_managed": controller_managed,
            },
        )
        snapshot = self._merged_shell_snapshot(thread_id, shell_state, namespace=namespace)
        payload: LiquidAgentState = {
            "thread_id": thread_id,
            "request_id": str(uuid.uuid4()),
            "execution_mode": execution_mode,
            "controller_managed": controller_managed,
            "task_selector": task_selector,
            "max_steps": max_steps or (12 if execution_mode == "autopilot" else 1),
            "step_count": 0,
            "completed_task_keys": [],
            "failed_task_keys": [],
            "generated_by_task": {},
            **snapshot,
        }
        with self._thread_lock(thread_id):
            result = graph.invoke(
                payload,
                config=self._config(thread_id, namespace=namespace),
                context=context,
            )
        action = result.get("action") if isinstance(result, dict) else None
        if not controller_managed:
            from .task_memory import record_execution
            record_execution(thread_id, _json_safe(result), _generated_output_paths(result))
        if isinstance(action, dict) and isinstance(action.get("result"), dict):
            return _json_safe(action["result"])
        return _json_safe(result)

    def get_state(self, thread_id: str, *, namespace: str = "interaction") -> dict[str, Any] | None:
        graph = self._interaction_graph if namespace == "interaction" else self._multi_source_graph if namespace == "multi" else self._execution_graph
        snapshot = graph.get_state(self._config(thread_id, namespace=namespace))
        values = getattr(snapshot, "values", None)
        return _json_safe(values) if values else None

    def delete_thread(self, thread_id: str) -> None:
        from .codex_runtime import get_codex_runtime
        get_codex_runtime().delete_thread(thread_id)
        with self._thread_lock(thread_id):
            multi_state = self.get_state(thread_id, namespace="multi") or {}
            for source in multi_state.get("data_sources") or []:
                if not isinstance(source, dict):
                    continue
                source_id = str(source.get("source_id") or source.get("name") or "").strip()
                if source_id:
                    self._checkpointer.delete_thread(
                        self._graph_thread_id(f"{thread_id}::source::{source_id}", "analysis")
                    )
            self._checkpointer.delete_thread(self._graph_thread_id(thread_id, "interaction"))
            self._checkpointer.delete_thread(self._graph_thread_id(thread_id, "analysis"))
            self._checkpointer.delete_thread(self._graph_thread_id(thread_id, "multi"))
        with self._locks_guard:
            self._thread_locks.pop(thread_id, None)


_RUNTIME: LiquidAgentGraphRuntime | None = None
_RUNTIME_LOCK = threading.Lock()


def get_liquid_agent_runtime() -> LiquidAgentGraphRuntime:
    global _RUNTIME
    with _RUNTIME_LOCK:
        path = runtime_state_dir("langgraph") / "checkpoints.sqlite3"
        if _RUNTIME is None or _RUNTIME.checkpoint_path != path:
            if _RUNTIME is not None:
                _RUNTIME._connection.close()
            _RUNTIME = LiquidAgentGraphRuntime(path)
        return _RUNTIME


def reset_liquid_agent_runtime_for_tests() -> None:
    global _RUNTIME
    with _RUNTIME_LOCK:
        if _RUNTIME is not None:
            try:
                _RUNTIME._connection.close()
            except Exception:
                pass
        _RUNTIME = None

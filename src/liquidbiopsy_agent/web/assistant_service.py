from __future__ import annotations
from liquidbiopsy_agent.agent.privacy import summary_prompt, user_text

import json
import os
import re
import shlex
from datetime import datetime
from pathlib import Path
from typing import Any

from liquidbiopsy_agent.agent.assistant import (
    execute_assistant_task_with_recovery,
    plan_assistant_tasks,
    scan_project_profile,
    _find_task,
    _format_plan_lines,
    _format_profile_lines,
    _latest_result_evaluation_payload,
    _skill_planning_cue_from_context,
)
from liquidbiopsy_agent.agent.skills import get_skill_context
from liquidbiopsy_agent.agent.llm import classify_llm_error, llm_failure_hint
from liquidbiopsy_agent.agent.ledger import PlanLedger
from liquidbiopsy_agent.shell import (
    ShellState,
    _apply_metadata_state_to_profile,
    _ensure_assistant_context,
    _extract_natural_path_request,
    _has_direct_run_intent,
    _has_multiple_sources,
    _has_recommended_task_followup_intent,
    _joint_plan_lines,
    _joint_profile_lines,
    _run_autopilot,
    _run_chat,
    _scan_joint_source_context,
    _set_active_path,
    _should_route_to_chat,
    _result_followup_specific_next_step,
    _summarize_json_result_excerpt,
    _summarize_markdown_result_excerpt,
)
from liquidbiopsy_agent.agent.sources import primary_signal
from liquidbiopsy_agent.web.job_manager import JobManager, JobRecord
from liquidbiopsy_agent.web.session_service import WebSession, assistant_plan_to_dict, project_profile_to_dict
from liquidbiopsy_agent.utils.storage import dataset_root_from_path, resolve_data_path


class _SilentConsole:
    def print(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _conversation_thread(sess: WebSession, thread_id: str | None) -> str:
    identity = str(thread_id or sess.conversation_id or sess.session_id)
    if sess.conversation_id and sess.conversation_id != identity:
        raise ValueError("This session belongs to a different conversation. Reconnect the intended chat.")
    return identity


def _web_next_step_suffix(sess: WebSession) -> str:
    if sess.active_path:
        return "You can now ask me to scan, plan, or run an analysis for this dataset."
    return (
        "Click New chat and choose a dataset folder, or tell me the dataset path here in chat. "
        "I will create the dataset workspace automatically."
    )


def _message_wants_dataset_context(text: str) -> bool:
    lowered = text.strip().lower()
    if not lowered:
        return False
    markers = (
        "this dataset",
        "current dataset",
        "this source",
        "current source",
        "attached source",
        "attached dataset",
        "my dataset",
        "my data",
        "what can you do",
        "what can we do",
        "what can i do",
        "what should we do",
        "what should i do",
        "what should be done",
        "what do we do",
        "what do i do",
        "where should we start",
        "where do we start",
        "use your learned skill",
        "use learned skill",
        "learned skills",
        "skill memory",
        "next safe",
        "next step",
        "inspect",
        "scan",
        "plan",
        "run",
        "analysis",
        "analyze",
        "analyse",
        "这个数据",
        "当前数据",
        "这个数据集",
        "这个source",
        "当前source",
        "下一步",
        "能做什么",
        "分析什么",
    )
    return any(marker in lowered for marker in markers)


def _is_question_like_message(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    if "?" in lowered or "？" in lowered:
        return not _has_direct_run_intent(lowered)
    return bool(
        re.match(
            r"^\s*(can|could|should|would|may|might|is|are|do|does|did|what|why|how|which|where|when)\b",
            lowered,
        )
    )


def _is_explicit_plain_plan_request(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered or _is_question_like_message(lowered):
        return False
    patterns = (
        r"^(please\s+)?(make|create|generate|draft|build|update|refresh)\s+(a\s+|the\s+|new\s+)?plan\b",
        r"^(please\s+)?plan\s+(a\s+|the\s+|my\s+)?",
        r"\b(new|fresh|revised|updated|concrete|follow-up|next)\s+plan\b",
        r"\b(replan|plan again)\b",
        r"(重新规划|重新计划|生成.*计划|制定.*计划|做.*计划)",
    )
    return any(re.search(pattern, lowered) for pattern in patterns)


def _normalized_task_text(text: str) -> str:
    lowered = str(text or "").strip().lower()
    lowered = re.sub(r"[`*_\"'“”‘’()\[\]{}:;,.!?/\\|-]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def _task_from_plain_request(plan: dict[str, Any] | None, text: str) -> dict[str, Any] | None:
    if not isinstance(plan, dict) or _is_question_like_message(text):
        return None
    normalized = _normalized_task_text(text)
    if not normalized:
        return None
    runnable_tasks = [
        task
        for task in plan.get("tasks") or []
        if isinstance(task, dict) and bool(task.get("ready"))
    ]
    for task in runnable_tasks:
        title = _normalized_task_text(str(task.get("title") or ""))
        key = _normalized_task_text(str(task.get("key") or ""))
        aliases = {
            title,
            key,
            f"run {title}",
            f"start {title}",
            f"execute {title}",
            f"run {key}",
            f"start {key}",
            f"execute {key}",
        }
        if normalized in aliases:
            return task
    return None


def _recommended_runnable_task(plan: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(plan, dict):
        return None
    tasks = [task for task in plan.get("tasks") or [] if isinstance(task, dict)]
    recommended_key = str(plan.get("recommended_task_key") or "").strip()
    if recommended_key:
        for task in tasks:
            if str(task.get("key") or "") == recommended_key and bool(task.get("ready")):
                return task
    for task in tasks:
        if bool(task.get("ready")):
            return task
    return None


def _web_no_data_guidance_reply(text: str) -> str | None:
    lowered = text.strip().lower()
    if not lowered:
        return None
    guidance_markers = (
        "before data",
        "without data",
        "no data",
        "no dataset",
        "no source",
        "no data drive",
        "attach data",
        "attach a source",
        "attach source",
        "how should i start",
        "how do i start",
        "what can i do first",
        "what can i do before",
        "where should i start",
        "where do i start",
        "还没有数据",
        "没有数据",
        "没有数据盘",
        "怎么开始",
        "如何开始",
    )
    if not any(marker in lowered for marker in guidance_markers):
        return None
    if any(token in lowered for token in ("vaf", "variant allele fraction", "cnv", "methylation", "fragmentomics")):
        return None
    if any("\u4e00" <= char <= "\u9fff" for char in text):
        return (
            "可以先从纯聊天开始。你可以问我支持哪些液体活检输入、一次分析会如何规划、结果会显示在哪里，"
            "也可以先去门户网站的 Gallery 看完整示例。\n\n"
            "准备好数据后，把本机数据集文件夹路径发给我，或在 Sources 面板添加一个或多个文件夹。"
            "我会自动扫描、生成安全计划，并在你确认后运行分析。"
        )
    return (
        "You can start with plain chat. Ask about supported liquid-biopsy inputs, how planning works, "
        "where results appear, or open the portal Gallery for completed examples.\n\n"
        "When data is ready, paste a local dataset folder path here or add one or more folders in Sources. "
        "I will scan the files, propose a safe plan, and run only after you approve the next step."
    )


def _llm_fallback_notice(client: Any) -> str:
    status = client.status() if hasattr(client, "status") else {}
    provider = status.get("provider") or "the selected LLM"
    model = status.get("model") or "configured model"
    reason = status.get("disable_reason")
    if reason:
        return f"`{provider}` / `{model}` is not active right now. I will continue with local fallback scan-based planning."
    last_error = str(status.get("last_error") or "").strip()
    if last_error:
        kind = str(status.get("last_error_kind") or "").strip() or classify_llm_error(last_error)
        if kind == "auth_or_quota":
            concise_reason = "the provider rejected the saved key, quota, billing, or selected organization"
        elif kind == "model_access":
            concise_reason = "the selected model is not enabled for this API account"
        elif kind == "transient":
            concise_reason = "the provider timed out or reported temporary load"
        elif kind == "empty_response":
            concise_reason = "the provider returned an empty response"
        else:
            concise_reason = "the provider request failed"
        return (
            f"`{provider}` / `{model}` is unavailable right now ({concise_reason}). "
            f"{llm_failure_hint(kind)} I will continue with local fallback scan-based planning below."
        )
    return (
        f"`{provider}` / `{model}` did not return a response. "
        f"{llm_failure_hint('empty_response')} I will continue with local fallback scan-based planning below."
    )


def _markdown_escape_cell(value: Any) -> str:
    text = str(value if value is not None else "").strip()
    text = text.replace("|", "\\|").replace("\n", "<br>")
    return text or "-"


def _summary_scalar_rows(summary: dict[str, Any], *, limit: int = 8) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for key, value in summary.items():
        if len(rows) >= limit:
            break
        if value is None or isinstance(value, (dict, list, tuple, set)):
            continue
        text = str(value).strip()
        if not text:
            continue
        if len(text) > 240:
            text = f"{text[:237]}..."
        rows.append((str(key).replace("_", " "), text))
    return rows


def _collect_summary_paths(value: Any, *, limit: int = 12) -> list[str]:
    paths: list[str] = []

    def visit(item: Any) -> None:
        if len(paths) >= limit:
            return
        if isinstance(item, dict):
            for nested in item.values():
                visit(nested)
            return
        if isinstance(item, (list, tuple, set)):
            for nested in item:
                visit(nested)
            return
        text = str(item or "").strip()
        if not text:
            return
        lowered = text.lower()
        if (
            "/" in text
            or lowered.endswith((".md", ".csv", ".tsv", ".json", ".png", ".jpg", ".jpeg", ".svg", ".parquet", ".txt", ".gz", ".bed"))
        ):
            if text not in paths:
                paths.append(text)

    visit(value)
    return paths[:limit]


def _relative_display_path(path_text: str, dataset_root: Path) -> str:
    path = Path(path_text).expanduser()
    try:
        if path.is_absolute():
            return str(path.resolve().relative_to(dataset_root.resolve()))
    except Exception:
        return path.name or path_text
    return path_text


def _write_single_task_step_report(
    *,
    profile: Any,
    plan: Any,
    task: Any,
    summary: dict[str, Any],
) -> str | None:
    """Write a compact user-facing report for one approved web step."""
    try:
        input_path = resolve_data_path(getattr(profile, "input_path", ""), path_kind="dataset", must_exist=False)
        dataset_root = dataset_root_from_path(input_path)
        report_dir = dataset_root / "assistant" / "reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        token = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_task = "".join(ch if ch.isalnum() or ch in {"_", "-"} else "_" for ch in str(getattr(task, "key", "task")))[:80]
        report_path = report_dir / f"step_report_{token}_{safe_task}.md"
        dataset_name = getattr(profile, "dataset_name", None) or dataset_root.name
        title = getattr(task, "title", None) or getattr(task, "key", "Task")
        goal = str(getattr(plan, "goal", "") or "").strip()
        scalar_rows = _summary_scalar_rows(summary)
        summary_paths = _collect_summary_paths(summary)
        lines = [
            "# Liquid Agent Step Report",
            "",
            f"- Generated at: `{datetime.now().isoformat(timespec='seconds')}`",
            f"- Dataset: `{dataset_name}`",
            f"- Step: **{title}**",
            "- Status: completed",
        ]
        if goal:
            lines.append(f"- User goal: {goal}")
        lines.extend(
            [
                "",
                "## Step conclusion",
                "",
                str(summary.get("summary") or summary.get("message") or f"{title} completed successfully.").strip(),
                "",
                "## Output evidence",
                "",
                "| Evidence | Value |",
                "| --- | --- |",
            ]
        )
        if scalar_rows:
            for key, value in scalar_rows[:8]:
                lines.append(f"| {_markdown_escape_cell(key)} | {_markdown_escape_cell(value)} |")
        else:
            lines.append("| Step status | Completed without a structured scalar summary. |")
        if summary_paths:
            lines.extend(
                [
                    "",
                    "## Key generated files",
                    "",
                    "| File |",
                    "| --- |",
                ]
            )
            for path_text in summary_paths[:10]:
                lines.append(f"| `{_markdown_escape_cell(_relative_display_path(path_text, dataset_root))}` |")
        lines.extend(
            [
                "",
                "## Next action",
                "",
                "Review this result, then continue from the Plan panel. Liquid Agent regenerates the next plan from the refreshed dataset state after each approved step.",
                "",
            ]
        )
        report_path.write_text("\n".join(lines), encoding="utf-8")
        return str(report_path)
    except Exception:
        return None


def _is_result_followup_message(text: str) -> bool:
    return str(text or "").strip().lower().startswith("liquid agent result follow-up context")


def _extract_result_followup_field(text: str, field: str) -> str:
    prefix = f"{field}:"
    for line in str(text or "").splitlines():
        if line.strip().lower().startswith(prefix.lower()):
            return line.split(":", 1)[1].strip()
    return ""


def _result_followup_local_reply(text: str) -> str:
    name = _extract_result_followup_field(text, "Artifact name") or "selected result"
    path = _extract_result_followup_field(text, "Artifact path")
    excerpt = ""
    marker = "Artifact excerpt:"
    if marker in text:
        excerpt = text.split(marker, 1)[1].replace("```", "").strip()
    elif path:
        from liquidbiopsy_agent.web.output_browser import read_text_file
        try:
            excerpt = str(read_text_file(rel_path=path, max_bytes=80_000).get("content") or "")[:3000]
        except (OSError, ValueError):
            pass
    excerpt_lines = [line.strip() for line in excerpt.splitlines() if line.strip()][:8]
    lines = [
        f"Selected result: `{name}`.",
        f"Path: `{path}`." if path else "",
        "",
        "What I can safely infer locally:",
    ]
    summary_lines: list[str] = []
    json_summary = _summarize_json_result_excerpt(excerpt)
    if json_summary:
        summary_lines = json_summary
        lines.extend(f"- {line}" for line in json_summary)
    elif markdown_summary := _summarize_markdown_result_excerpt(excerpt):
        summary_lines = markdown_summary
        lines.extend(f"- {line}" for line in markdown_summary)
    elif excerpt_lines:
        summary_lines = [line[:220] for line in excerpt_lines[:5]]
        lines.extend(f"- {line}" for line in summary_lines)
    else:
        summary_lines = ["I can identify the artifact metadata, but not enough text was available for deeper local interpretation."]
        lines.append(f"- {summary_lines[0]}")
    lines.extend(
        [
            "",
            _result_followup_specific_next_step(
                name=name,
                excerpt=excerpt,
                summary_lines=summary_lines,
                generic_action="Method advice / Start run",
            ),
        ]
    )
    return "\n".join(line for line in lines if line != "").strip()


def _ensure_result_followup_anchored(reply: str, text: str) -> str:
    """Keep LLM artifact follow-ups visibly tied to the selected result."""
    clean = str(reply or "").strip()
    if not clean:
        return clean
    name = _extract_result_followup_field(text, "Artifact name")
    path = _extract_result_followup_field(text, "Artifact path")
    file_name = Path(path).name if path else ""
    lowered = clean.lower()
    anchors = [anchor.lower() for anchor in ("selected result", name, file_name) if anchor]
    if any(anchor in lowered for anchor in anchors):
        return clean
    header = [
        f"Selected result: `{name or file_name or 'selected result'}`.",
        f"Path: `{path}`." if path else "",
    ]
    return "\n".join(line for line in header if line).strip() + "\n\n" + clean


def _web_result_followup_reply(state: ShellState, text: str) -> str:
    client = state.llm_client()
    prompt = (
        "Answer as Liquid Agent using the selected result artifact context below. "
        "Do not change dataset paths. Do not treat artifact paths as a request to switch workspaces. "
        "Interpret only what is supported by the artifact metadata/excerpt and current liquid-biopsy context. "
        "Return concise Markdown with interpretation, caveats, and one concrete next step.\n\n"
        f"{text}"
    )
    candidate = _llm_complete_or_empty(client, summary_prompt(
        "Discuss the selected local result. If no aggregate evidence is supplied, ask to inspect it with local tools; do not infer biological findings from its name.",
        message=user_text(text.split("Artifact excerpt:", 1)[0])))
    if candidate:
        return _ensure_result_followup_anchored(candidate, text)
    fallback = _result_followup_local_reply(text)
    if getattr(client, "provider", "none") != "none":
        return f"{_llm_fallback_notice(client)}\n\n{fallback}"
    return fallback


def _plain_chat_llm_reply(state: ShellState, text: str) -> str:
    client = state.llm_client()
    if not client.enabled:
        return ""
    history = list(getattr(state, "chat_history", []) or [])[-8:]
    prompt = (
        "You are Liquid Agent, a local liquid-biopsy analysis assistant. "
        "Answer the user's current plain-chat question directly. "
        "If the user asks for a specific format or number of bullets, follow that exact format. "
        "Do not switch into method-advice, task-planning, or tool-inventory mode unless the user explicitly asks for it. "
        "Keep the answer concise and practical. "
        "Use Markdown with short paragraphs or bullets. The user may not have attached data yet, "
        "so explain how to start by choosing or pasting a local dataset folder when relevant. "
        "Do not claim pathology/WSI/multimodal product capabilities.\n\n"
        f"Recent chat history:\n{json.dumps(history, ensure_ascii=False, default=str)}\n\n"
        f"User message:\n{text}"
    )
    return _llm_complete_or_empty(client, summary_prompt(
        "Answer as Liquid Agent, a liquid-biopsy research assistant. No dataset is attached yet; answer capability questions naturally without claiming to execute analysis.", message=text))


def _joint_reply_line(line: str) -> str:
    clean = str(line or "").strip()
    if not clean:
        return ""
    if clean.startswith(("- ", "1. ", "2. ", "3. ", "4. ", "5. ", "Joint ")):
        return clean
    return f"- {clean}"


def _profile_context_findings(profile: Any) -> list[str]:
    findings: list[str] = []
    if getattr(profile, "methylation_matrix_tables", None):
        findings.append(
            f"{len(profile.methylation_matrix_tables)} methylation signal matrix file(s) are available for cohort summaries and plots."
        )
    if getattr(profile, "cnv_matrix_tables", None):
        findings.append(
            f"{len(profile.cnv_matrix_tables)} CNV-style signal matrix file(s) are available for copy-number-oriented summaries and plots."
        )
    if getattr(profile, "signal_matrix_tables", None):
        findings.append(
            f"{len(profile.signal_matrix_tables)} generic liquid-biopsy signal matrix file(s) are available for first-pass review."
        )
    if getattr(profile, "variant_inputs", None):
        findings.append(f"{len(profile.variant_inputs)} variant/VAF input file(s) are available for variant follow-up.")
    if getattr(profile, "frag_dirs", None):
        findings.append(f"{len(profile.frag_dirs)} fragmentomics output folder(s) were detected.")
    if getattr(profile, "cnv_dirs", None):
        findings.append(f"{len(profile.cnv_dirs)} CNV output folder(s) were detected.")
    if getattr(profile, "meth_summary_files", None):
        findings.append(f"{len(profile.meth_summary_files)} methylation summary file(s) were detected.")
    if getattr(profile, "cfdna_analysis_summary_files", None) or getattr(profile, "visualization_summary_files", None):
        findings.append("Existing analysis or visualization outputs are already present and can be reviewed before rerunning work.")
    metadata_profile = getattr(profile, "metadata_profile", None)
    if metadata_profile is not None and getattr(metadata_profile, "available", False):
        findings.append(
            "Metadata labels were profiled: "
            f"`{getattr(metadata_profile, 'label_col', '')}` "
            f"mode={getattr(metadata_profile, 'supervision_mode', 'unsupervised')}, "
            f"coverage={getattr(metadata_profile, 'coverage', 0.0):.2f}, "
            f"backend={getattr(metadata_profile, 'modeling_backend', 'none')}."
        )
    elif getattr(profile, "label_tables", None):
        findings.append(f"{len(profile.label_tables)} metadata/label table(s) can support grouped analysis or colored plots.")
    if not findings:
        findings.append("No immediately executable liquid-biopsy signal input was detected yet; the safe first step is a setup/gap review.")
    return findings


def _metadata_reply_from_profile(profile_payload: dict[str, Any] | None) -> str:
    meta = (profile_payload or {}).get("metadata_profile") or {}
    if not isinstance(meta, dict):
        meta = {}
    mode = str(meta.get("supervision_mode") or "unsupervised")
    backend = str(meta.get("modeling_backend") or "none")
    table = str(meta.get("selected_table") or "").strip()
    sample_col = str(meta.get("sample_id_col") or "").strip()
    label_col = str(meta.get("label_col") or "").strip()
    coverage = float(meta.get("coverage") or 0.0)
    confidence = float(meta.get("confidence") or 0.0)
    classes = meta.get("label_classes") if isinstance(meta.get("label_classes"), dict) else {}
    warnings = [str(item) for item in (meta.get("warnings") or []) if str(item).strip()]

    lines = [
        "Metadata scan updated.",
        f"- Mode: `{mode}`",
        f"- Backend: `{backend}`",
    ]
    if table:
        lines.append(f"- Table: `{table}`")
    if sample_col:
        lines.append(f"- Sample column: `{sample_col}`")
    if label_col:
        lines.append(f"- Label column: `{label_col}`")
    if classes:
        class_text = ", ".join(f"{key}={value}" for key, value in list(classes.items())[:8])
        lines.append(f"- Classes: {class_text}")
    lines.append(f"- Coverage: {coverage:.0%}")
    lines.append(f"- Confidence: {confidence:.0%}")
    if warnings:
        lines.append(f"- Note: {warnings[0]}")
    if mode == "supervised":
        lines.append("")
        lines.append("The next plan can include exploratory supervised modeling. This is not a diagnostic claim.")
    elif mode == "grouped":
        lines.append("")
        lines.append("The next plan will prefer grouped summaries and label-colored plots over model training.")
    elif mode == "ignored":
        lines.append("")
        lines.append("Metadata labels are ignored for this session; planning will stay unsupervised.")
    else:
        lines.append("")
        lines.append("No reliable classification label is active; planning will prefer QC, embedding, outlier, and clustering summaries.")
    return "\n".join(lines)


def _plan_has_runnable_work(plan: dict[str, Any]) -> bool:
    tasks = [task for task in plan.get("tasks") or [] if isinstance(task, dict)]
    recommended_key = str(plan.get("recommended_task_key") or "")
    if recommended_key:
        for task in tasks:
            if task.get("key") == recommended_key and bool(task.get("ready")):
                return True
    for step in plan.get("workflow_steps") or []:
        if not isinstance(step, dict):
            continue
        status = str(step.get("runtime_status") or step.get("status") or "").lower()
        if bool(step.get("ready")) or status in {"next", "ready", "running"}:
            return True
    return False


def _ledger_plan_record_to_web_payload(record: dict[str, Any], ledger_summary: dict[str, Any] | None = None) -> dict[str, Any]:
    """Convert a persisted ledger plan into the live web plan shape.

    Ledger records are audit-oriented and survive browser/session reloads.  The
    web UI only needs a readable snapshot here; it must not write a duplicate
    plan or imply that a new planning request just ran.
    """

    tasks: list[dict[str, Any]] = []
    for item in record.get("tasks") or []:
        if not isinstance(item, dict):
            continue
        status = str(item.get("status") or "")
        key = str(item.get("task_key") or item.get("key") or "").strip()
        if not key:
            continue
        tasks.append(
            {
                "key": key,
                "title": str(item.get("title") or item.get("intent") or key.replace("_", " ").title()),
                "rationale": str(item.get("next_decision_value") or item.get("rationale") or ""),
                "command_preview": str(item.get("command_preview") or item.get("tool") or ""),
                "ready": status == "ready" or bool(item.get("ready")),
                "recommended": bool(item.get("recommended")),
                "missing_inputs": list(item.get("missing_inputs") or []),
                "notes": list(item.get("notes") or []),
            }
        )

    workflow_steps: list[dict[str, Any]] = []
    for index, item in enumerate(record.get("workflow_steps") or [], start=1):
        if not isinstance(item, dict):
            continue
        task_key = str(item.get("task_key") or "").strip()
        workflow_steps.append(
            {
                "index": int(item.get("index") or index),
                "task_key": task_key,
                "title": str(item.get("title") or task_key.replace("_", " ").title()),
                "status": str(item.get("status") or ""),
                "runtime_status": item.get("runtime_status"),
                "rationale": item.get("rationale"),
                "expected_output": item.get("expected_output"),
                "ready": bool(item.get("ready")),
                "virtual": bool(item.get("virtual")),
                "depends_on": list(item.get("depends_on") or []),
                "missing_inputs": list(item.get("missing_inputs") or []),
            }
        )

    return {
        "goal": str(record.get("objective") or ""),
        "plan_id": record.get("plan_id"),
        "parent_plan_id": record.get("parent_plan_id"),
        "ledger_path": record.get("ledger_path"),
        "skills_used": list(record.get("skills_used") or []),
        "result_evaluation": None,
        "why_this_plan_is_new": record.get("why_this_plan_is_new"),
        "tasks": tasks,
        "workflow_steps": workflow_steps,
        "recommended_task_key": record.get("recommended_task_key"),
        "notes": list(record.get("notes") or []),
        "ledger": ledger_summary,
        "restored_from_ledger": True,
    }


def _latest_ledger_plan_payload(dataset_root: str | Path) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    try:
        ledger = PlanLedger(dataset_root)
        latest = ledger.latest_plan()
        summary = ledger.summary()
    except Exception:
        return None, None
    if not latest:
        return None, summary
    payload = _ledger_plan_record_to_web_payload(latest, summary)
    # Published plans are immutable; replay their run receipts for the live view.
    statuses = {
        run.get("task_key"): run.get("status")
        for run in ledger.list_records("run")
        if run.get("plan_id") == latest.get("plan_id")
    }
    completed = {key for key, status in statuses.items() if status in {"completed", "complete"}}
    for task in payload["tasks"]:
        if task["key"] in completed:
            task.update(ready=False, recommended=False)
    for step in payload["workflow_steps"]:
        if step["task_key"] in completed:
            step.update(status="completed", runtime_status="completed", ready=False)
    if payload.get("recommended_task_key") in completed:
        payload["recommended_task_key"] = next((t["key"] for t in payload["tasks"] if t["ready"]), None)
    return payload, summary


def _plan_reply(prefix: str, plan: dict[str, Any]) -> str:
    tasks = [task for task in plan.get("tasks") or [] if isinstance(task, dict)]
    runnable_count = sum(1 for task in tasks if bool(task.get("ready")))
    workflow_count = len(plan.get("workflow_steps") or [])
    step_count = workflow_count or len(tasks)
    recommended_key = str(plan.get("recommended_task_key") or "")
    recommended_task = next((task for task in tasks if task.get("key") == recommended_key), None)
    recommended_ready = recommended_task if recommended_task and bool(recommended_task.get("ready")) else None
    if step_count:
        if _plan_has_runnable_work(plan):
            first = f"{prefix} a {step_count}-step analysis workflow with {runnable_count} runnable task{'s' if runnable_count != 1 else ''}."
        else:
            first = f"{prefix} a {step_count}-step analysis workflow. No runnable step remains in this plan."
    else:
        first = f"{prefix} the analysis plan for the current source."
    if recommended_ready:
        title = str(recommended_ready.get("title") or recommended_key)
        second = f"Recommended next task: {title}."
    else:
        result_note = str(((plan.get("result_evaluation") or {}).get("next_focus") or "")).strip()
        second = result_note or "Ask a focused follow-up question, attach more data, or explicitly request a rerun."
    return f"{first} {second}"


def _task_context_rows(plan: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for task in getattr(plan, "tasks", [])[:8]:
        rows.append(
            {
                "key": getattr(task, "key", ""),
                "title": getattr(task, "title", ""),
                "ready": bool(getattr(task, "ready", False)),
                "recommended": bool(getattr(task, "recommended", False)),
                "rationale": getattr(task, "rationale", ""),
                "missing_inputs": list(getattr(task, "missing_inputs", []) or []),
            }
        )
    return rows


def _heuristic_dataset_context_reply(message: str, profile: Any, plan: Any) -> str:
    dataset_name = getattr(profile, "dataset_name", None) or Path(str(getattr(profile, "input_path", ""))).name or "current source"
    signal = primary_signal(profile)
    completed_task_keys = {
        getattr(step, "task_key", "")
        for step in getattr(plan, "workflow_steps", []) or []
        if str(getattr(step, "status", "")).lower() == "complete"
    }
    ready = [
        task
        for task in getattr(plan, "tasks", [])
        if getattr(task, "ready", False) and getattr(task, "key", "") not in completed_task_keys
    ]
    recommended = next((task for task in ready if getattr(task, "recommended", False)), ready[0] if ready else None)
    lines = [
        f"For `{dataset_name}`, I can use the current scan instead of answering generically.",
        f"Detected signal family: {signal}.",
        "",
        "What I can see:",
    ]
    lines.extend(f"- {item}" for item in _profile_context_findings(profile)[:6])
    skill_notes = [
        str(note).strip()
        for note in getattr(plan, "notes", [])[:6]
        if str(note).lower().startswith(("professional skill context", "skill-guided planning cue"))
    ]
    if not any(note.lower().startswith("skill-guided planning cue") for note in skill_notes):
        context = get_skill_context(
            query=f"{dataset_name} {signal} {message}",
            limit=1200,
            max_docs=2,
        )
        cue = _skill_planning_cue_from_context(context)
        if cue:
            skill_notes.append(f"Skill-guided planning cue: {cue}")
    lines.append("")
    lines.append("Planning cues:")
    if skill_notes:
        lines.extend(f"- {note}" for note in skill_notes[:3])
    else:
        lines.append("- This answer uses the live scan; it does not silently replace the current analysis plan.")
    if ready:
        lines.append("")
        lines.append("Safe runnable options:")
        for index, task in enumerate(ready[:5], start=1):
            marker = "recommended" if task is recommended else "ready"
            lines.append(f"{index}. {getattr(task, 'title', getattr(task, 'key', 'task'))} ({marker})")
            rationale = str(getattr(task, "rationale", "") or "").strip()
            if rationale:
                lines.append(f"   {rationale}")
    elif completed_task_keys:
        completed_titles = [
            getattr(task, "title", getattr(task, "key", "task"))
            for task in getattr(plan, "tasks", [])
            if getattr(task, "key", "") in completed_task_keys
        ][:5]
        lines.append("")
        lines.append("The current plan appears to have already completed its runnable steps.")
        if completed_titles:
            lines.extend(f"- Completed: {title}" for title in completed_titles)
        result_note = str(getattr(plan, "result_evaluation", None) or "").strip()
        if result_note:
            lines.append("")
            lines.append("I will use the current Results evidence for any follow-up planning.")
    else:
        lines.append("")
        lines.append("No runnable task is ready yet; I would start by reporting the missing inputs and setup gaps.")
    if recommended is not None:
        lines.append("")
        lines.append(
            f"Next safe step: run or review `{getattr(recommended, 'title', getattr(recommended, 'key', 'recommended task'))}`. "
            "Use Start run for the current planned run, Method advice for method/tool fit, or Refresh results to inspect existing outputs."
        )
    return "\n".join(lines).strip()


def _llm_complete_or_empty(client: Any, prompt: str) -> str:
    if not getattr(client, "enabled", False):
        return ""
    try:
        reply = str(client.complete(prompt) or "").strip()
        if reply:
            return reply
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}".strip()
        try:
            setattr(client, "last_error", detail)
            setattr(client, "last_error_kind", classify_llm_error(detail))
        except Exception:
            pass
    return ""


def _dataset_context_reply_needs_repair(text: str, reply: str, profile: Any) -> bool:
    lower_reply = (reply or "").lower()
    if not lower_reply.strip():
        return True
    dataset_name = str(getattr(profile, "dataset_name", "") or "").lower()
    wants_dataset = _message_wants_dataset_context(text)
    if wants_dataset and dataset_name and dataset_name not in lower_reply:
        return True
    signal_terms = ("methylation", "cnv", "variant", "vaf", "fragment", "signal matrix", "cfDNA".lower())
    if wants_dataset and not any(term in lower_reply for term in signal_terms):
        return True
    generic_fragments = (
        "the project is easiest to understand",
        "use `/plan`",
        "click new chat",
        "choose a dataset folder",
    )
    return any(fragment in lower_reply for fragment in generic_fragments)


def _dataset_context_reply_for_state(
    state: ShellState,
    message: str,
    *,
    cached_plan: dict[str, Any] | None = None,
) -> tuple[str, Any, Any]:
    """Answer from live workspace facts without mutating the active plan.

    Planning and conversation are intentionally separate graph actions. A
    dataset question should be grounded in the same scan used by the planner,
    but it must not silently replace a user-approved plan with the question
    itself as a new goal.
    """

    profile = scan_project_profile(state.active_path, fasta_path=state.fasta_path)
    profile = _apply_metadata_state_to_profile(state, profile)
    plan = plan_assistant_tasks(
        profile,
        goal=state.assistant_goal or message,
        llm_client=state.llm_client(),
    )
    heuristic = _heuristic_dataset_context_reply(message, profile, plan)
    reply = heuristic
    client = state.llm_client()
    if client.enabled:
        plan_facts = cached_plan if isinstance(cached_plan, dict) else assistant_plan_to_dict(plan)
        facts = {
            "user_message": message,
            "dataset_name": profile.dataset_name,
            "input_path": profile.input_path,
            "detected_signal": primary_signal(profile),
            "findings": _profile_context_findings(profile),
            "tasks": _task_context_rows(plan),
            "current_plan": {
                "goal": str(plan_facts.get("goal") or state.assistant_goal or ""),
                "recommended_task_key": plan_facts.get("recommended_task_key"),
                "tasks": list(plan_facts.get("tasks") or [])[:12],
            },
            "recent_conversation": list(state.chat_history or [])[-10:],
        }
        prompt = (
            "Answer as Liquid Agent using the attached liquid-biopsy workspace facts below. "
            "Continue the recent conversation naturally and answer the user's actual question. "
            "Do not force a fixed workflow, do not claim that data is missing when the scan lists usable inputs, "
            "and do not tell the user to attach data because data is already attached. If the user asks what can "
            "be done, name the detected signal family, evidence, safe runnable tools, and one concrete next action. "
            "If they ask for a different scientific operation, explain whether it is feasible and what tool or "
            "planning change it needs. Use concise Markdown in the user's language.\n"
            f"{json.dumps(facts, ensure_ascii=False, indent=2, default=str)}"
        )
        candidate = _llm_complete_or_empty(client, summary_prompt(
            "Answer the user's scientific question using the available task catalog. Do not force a fixed workflow or invent unavailable results.", context=facts, message=message))
        if candidate and _dataset_context_reply_needs_repair(message, candidate, profile):
            repair_prompt = (
                "Rewrite the previous answer because it missed attached workspace facts. Use the structured facts "
                "below, preserve the user's conversational intent, and give one concrete next action. Do not expose "
                "private reasoning and do not copy a fixed template.\n"
                f"Workspace facts:\n{json.dumps(facts, ensure_ascii=False, indent=2, default=str)}\n\n"
                f"Previous answer:\n{candidate}\n\nUser message:\n{message}"
            )
            repaired = _llm_complete_or_empty(client, summary_prompt(
                "Give a concrete, personalized answer using the available liquid-biopsy tasks. Be explicit about evidence limits and do not claim to read local records.", context=facts, message=message))
            if repaired:
                candidate = repaired
        if candidate:
            reply = candidate
        else:
            reply = f"{_llm_fallback_notice(client)}\n\n{heuristic}"
    return reply, profile, plan


def chat_with_dataset_context(sess: WebSession, message: str) -> dict[str, Any]:
    state = sess.to_shell_state()
    if not state.active_path:
        return chat_with_shell_logic(sess, message)
    if _has_multiple_sources(state):
        contexts = _scan_joint_source_context(state)
        client = state.llm_client()
        profile_payload = {
            "joint": True,
            "sources": [
                {
                    "source": ctx["source"].__dict__,
                    "profile": project_profile_to_dict(ctx["profile"]) if ctx.get("profile") is not None else None,
                    "error": ctx.get("error"),
                }
                for ctx in contexts
            ],
        }
        plan_payload = {
            "joint": True,
            "goal": sess.assistant_goal,
            "source_count": len(contexts),
            "lines": _joint_plan_lines(contexts),
        }
        heuristic = "\n".join(
            [
                f"I found {len(contexts)} attached source(s). I will keep them separate first, then compare source-level outputs.",
                "",
                "Current source plan:",
                *[line for line in (_joint_reply_line(line) for line in _joint_plan_lines(contexts)[:8]) if line],
                "",
                "Next safe step: run source-aware autopilot or inspect each source plan before combining conclusions.",
            ]
        )
        reply = heuristic
        if client.enabled:
            facts = {
                "user_message": message,
                "source_count": len(contexts),
                "sources": profile_payload["sources"],
                "plan_lines": plan_payload["lines"][:12],
            }
            prompt = (
                "Answer as Liquid Agent using the attached multi-source liquid-biopsy facts below. "
                "Do not answer with a fixed template. Use the facts to explain what can be done next, "
                "why each source should remain traceable, and one concrete next action. "
                "Use concise Markdown in the user's language.\n"
                f"{json.dumps(facts, ensure_ascii=False, indent=2, default=str)}"
            )
            candidate = _llm_complete_or_empty(client, summary_prompt(
                "Explain a source-aware scientific next step from the local aggregate evidence. Preserve source-level traceability without disclosing identifiers. Do not invent results.", context=facts, message=message))
            if candidate and "source-level outputs" not in candidate.lower():
                candidate = (
                    f"Working with {len(contexts)} attached sources; I will keep source-level outputs "
                    f"separate and traceable.\n\n{candidate}"
                )
            reply = candidate or f"{_llm_fallback_notice(client)}\n\n{heuristic}"
        with sess.lock:
            sess.assistant_goal = message.strip()
            sess.profile_dict = profile_payload
            plan_payload["goal"] = sess.assistant_goal
            sess.plan_dict = plan_payload
            sess.current_phase = "idle"
            sess.chat_history = [*sess.chat_history, {"role": "user", "content": message}, {"role": "assistant", "content": reply}][-12:]
        return {"route": "chat", "reply": reply, "profile": profile_payload, "plan": plan_payload, "llm_status": state.llm_client().status()}

    reply, profile, plan = _dataset_context_reply_for_state(
        state,
        message,
        cached_plan=sess.plan_dict,
    )
    client = state.llm_client()
    profile_payload = project_profile_to_dict(profile)
    plan_payload = assistant_plan_to_dict(plan)
    with sess.lock:
        sess.profile_dict = profile_payload
        if sess.plan_dict is None:
            sess.plan_dict = plan_payload
        sess.current_phase = "idle"
        sess.chat_history = [*sess.chat_history, {"role": "user", "content": message}, {"role": "assistant", "content": reply}][-12:]
    return {
        "route": "chat",
        "reply": reply,
        "profile_lines": _format_profile_lines(profile),
        "plan_lines": _format_plan_lines(plan),
        "profile": profile_payload,
        "plan": plan_payload,
        "llm_status": client.status(),
    }


def chat_with_shell_logic(sess: WebSession, message: str) -> dict[str, Any]:
    text = str(message or "").strip()
    if not text:
        raise ValueError("message is empty")
    state = sess.to_shell_state()
    if not state.active_path and not _has_multiple_sources(state):
        llm_reply = _plain_chat_llm_reply(state, text)
        if llm_reply:
            with sess.lock:
                sess.current_phase = "idle"
                sess.chat_history = [*sess.chat_history, {"role": "user", "content": text}, {"role": "assistant", "content": llm_reply}][-12:]
            return {
                "route": "chat",
                "reply": llm_reply,
                "session": None,
                "llm_status": state.llm_client().status(),
            }
        guidance_reply = _web_no_data_guidance_reply(text)
        if guidance_reply:
            client = state.llm_client()
            if client.provider != "none":
                guidance_reply = f"{_llm_fallback_notice(client)}\n\n{guidance_reply}"
            with sess.lock:
                sess.current_phase = "idle"
                sess.chat_history = [*sess.chat_history, {"role": "user", "content": text}, {"role": "assistant", "content": guidance_reply}][-12:]
            return {
                "route": "chat",
                "reply": guidance_reply,
                "session": None,
            }
    _run_chat(_SilentConsole(), state, text)
    reply = ""
    if state.chat_history and state.chat_history[-1].get("role") == "assistant":
        reply = str(state.chat_history[-1].get("content") or "").strip()
    if not reply:
        reply = _web_next_step_suffix(sess)
    with sess.lock:
        sess.apply_from_shell_state(state)
        sess.current_phase = "idle"
        needs_dataset_guidance = not sess.active_path
    if needs_dataset_guidance and "dataset" not in reply.lower() and "path" not in reply.lower():
        reply = f"{reply}\n\n{_web_next_step_suffix(sess)}"
    return {
        "route": "chat",
        "reply": reply,
        "session": None,
    }


def _handle_message_legacy(sess: WebSession, message: str) -> dict[str, Any]:
    text = str(message or "").strip()
    if not text:
        raise ValueError("message is empty")

    state = sess.to_shell_state()
    lowered = text.lower()
    if lowered == "/metadata" or lowered.startswith("/metadata "):
        parts = shlex.split(text)
        action = parts[1].lower() if len(parts) >= 2 else "show"
        if action in {"ignore", "off"}:
            with sess.lock:
                sess.metadata_ignored = True
                sess.metadata_override = {}
                sess.profile_dict = None
                sess.plan_dict = None
                sess.current_phase = "idle"
            if sess.active_path:
                payload = scan_and_cache_profile(sess)
                reply = _metadata_reply_from_profile(payload.get("profile"))
            else:
                payload = {"profile": None, "plan": None, "llm_status": state.llm_client().status()}
                reply = "Metadata labels are ignored for this session. Attach a dataset when you are ready."
            return {"route": "metadata", "reply": reply, **payload}
        if action == "rescan":
            with sess.lock:
                sess.metadata_ignored = False
                sess.metadata_override = {}
                sess.profile_dict = None
                sess.plan_dict = None
                sess.current_phase = "idle"
            if not sess.active_path:
                reply = "Attach a dataset source first, then use `/metadata rescan`."
                return {"route": "metadata", "reply": reply, "session": None, "llm_status": state.llm_client().status()}
            payload = scan_and_cache_profile(sess)
            return {"route": "metadata", "reply": _metadata_reply_from_profile(payload.get("profile")), **payload}
        if action == "use":
            if len(parts) < 5:
                raise ValueError("Usage: /metadata use <table> <sample_col> <label_col>")
            table = str(resolve_data_path(parts[2], path_kind="metadata table", must_exist=True))
            with sess.lock:
                sess.metadata_ignored = False
                sess.metadata_override = {
                    "labels_table": table,
                    "labels_sample_col": parts[3],
                    "labels_label_col": parts[4],
                }
                sess.profile_dict = None
                sess.plan_dict = None
                sess.current_phase = "idle"
            if not sess.active_path:
                reply = "Metadata selection saved. Attach a dataset source so I can match samples and rebuild the plan."
                return {"route": "metadata", "reply": reply, "session": None, "llm_status": state.llm_client().status()}
            payload = scan_and_cache_profile(sess)
            return {"route": "metadata", "reply": _metadata_reply_from_profile(payload.get("profile")), **payload}
        if action not in {"show", "list", "ls"}:
            raise ValueError("Usage: /metadata [show|use|ignore|rescan]")
        if not sess.active_path:
            reply = "Attach a dataset source first, then use `/metadata` to inspect label candidates."
            return {"route": "metadata", "reply": reply, "session": None, "llm_status": state.llm_client().status()}
        payload = scan_and_cache_profile(sess)
        return {"route": "metadata", "reply": _metadata_reply_from_profile(payload.get("profile")), **payload}

    if lowered in {"/plan", "/tasks"} or lowered.startswith("/plan "):
        if not sess.active_path:
            reply = (
                "`/plan` needs an active dataset source first. Attach a local dataset folder, "
                "then I will scan it and build the runnable analysis plan."
            )
            with sess.lock:
                sess.current_phase = "idle"
                sess.chat_history = [*sess.chat_history, {"role": "user", "content": text}, {"role": "assistant", "content": reply}][-12:]
            return {"route": "chat", "reply": reply, "session": None, "llm_status": state.llm_client().status()}
        goal = text[len("/plan") :].strip()
        payload = replan(sess, goal or sess.assistant_goal)
        plan = payload.get("plan") or {}
        return {
            "route": "plan",
            "reply": _plan_reply("I refreshed", plan),
            **payload,
        }

    if _is_result_followup_message(text):
        reply = _web_result_followup_reply(state, text)
        with sess.lock:
            sess.current_phase = "idle"
            sess.chat_history = [*sess.chat_history, {"role": "user", "content": text}, {"role": "assistant", "content": reply}][-12:]
        return {
            "route": "chat",
            "reply": reply,
            "session": None,
            "llm_status": state.llm_client().status(),
        }

    candidate_path = _extract_natural_path_request(text)
    if candidate_path:
        try:
            resolved = _set_active_path(state, candidate_path)
            with sess.lock:
                sess.apply_from_shell_state(state)
            payload = chat_with_shell_logic(sess, text)
            payload["route"] = "chat"
            payload["dataset_path"] = resolved
            payload["reply"] = (
                f"I set the active dataset workspace to:\n{resolved}\n\n"
                "You can now ask me to scan, plan, or run an analysis for this dataset."
            )
            return payload
        except Exception:
            pass

    if sess.active_path:
        current_plan = sess.plan_dict if isinstance(sess.plan_dict, dict) else None
        if current_plan is None:
            try:
                current_plan = scan_and_cache_profile(sess).get("plan")
            except Exception:
                current_plan = None
        if _has_recommended_task_followup_intent(text):
            requested_task = _recommended_runnable_task(current_plan)
            if requested_task is not None:
                task_key = str(requested_task.get("key") or "").strip()
                task_title = str(requested_task.get("title") or task_key).strip()
                reply = (
                    f"I understood this as a request to run the recommended step: **{task_title}**. "
                    "I will start it through the web job runner so progress, stop, Results refresh, "
                    "and follow-up planning stay visible."
                )
                with sess.lock:
                    sess.current_phase = "idle"
                    sess.chat_history = [*sess.chat_history, {"role": "user", "content": text}, {"role": "assistant", "content": reply}][-12:]
                return {
                    "route": "run",
                    "reply": reply,
                    "task_key": task_key,
                    "task_title": task_title,
                    "profile": sess.profile_dict,
                    "plan": current_plan,
                    "llm_status": state.llm_client().status(),
                }
            reply = "I do not see a runnable recommended step in the current plan. Ask me for a new plan or attach analyzable data first."
            with sess.lock:
                sess.current_phase = "idle"
                sess.chat_history = [*sess.chat_history, {"role": "user", "content": text}, {"role": "assistant", "content": reply}][-12:]
            return {
                "route": "chat",
                "reply": reply,
                "profile": sess.profile_dict,
                "plan": current_plan,
                "llm_status": state.llm_client().status(),
            }
        requested_task = _task_from_plain_request(current_plan, text)
        if requested_task is not None:
            task_key = str(requested_task.get("key") or "").strip()
            task_title = str(requested_task.get("title") or task_key).strip()
            reply = (
                f"I understood this as a request to run **{task_title}**. "
                "I will start that task through the web job runner so progress, stop, Results refresh, "
                "and next-plan regeneration stay visible."
            )
            with sess.lock:
                sess.current_phase = "idle"
                sess.chat_history = [*sess.chat_history, {"role": "user", "content": text}, {"role": "assistant", "content": reply}][-12:]
            return {
                "route": "run",
                "reply": reply,
                "task_key": task_key,
                "task_title": task_title,
                "profile": sess.profile_dict,
                "plan": current_plan,
                "llm_status": state.llm_client().status(),
            }

    if sess.active_path and _is_explicit_plain_plan_request(text):
        payload = replan(sess, text)
        plan = payload.get("plan") or {}
        return {
            "route": "plan",
            "reply": _plan_reply("I updated", plan),
            **payload,
        }

    if sess.active_path and (_is_question_like_message(text) or _message_wants_dataset_context(text)):
        return chat_with_dataset_context(sess, text)

    should_chat = _should_route_to_chat(state, text)
    if should_chat or not sess.active_path:
        return chat_with_shell_logic(sess, text)

    return chat_with_shell_logic(sess, text)


def handle_message(
    sess: WebSession,
    message: str,
    *,
    thread_id: str | None = None,
    emit: Any = None,
    cancel_event: Any = None,
    register_worker_process: Any = None,
    image_paths: list[str] | None = None,
    attachment_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Route every Web message through the shared conversation controller.

    The browser is an input/output adapter only. Natural-language intent,
    workspace-aware planning, and execution decisions are shared with the CLI.
    """

    from liquidbiopsy_agent.agent.langgraph_runtime import get_liquid_agent_runtime

    text = str(message or "").strip()
    if not text:
        raise ValueError("message is empty")
    graph_thread_id = _conversation_thread(sess, thread_id)
    if sess.conversation_id and sess.conversation_id != graph_thread_id:
        raise ValueError("This session belongs to a different conversation. Reconnect the intended chat.")
    sess.conversation_id = graph_thread_id
    state = sess.to_shell_state()

    def graph_chat_runner(active_state: ShellState, prompt: str) -> None:
        if _is_result_followup_message(prompt):
            reply = _web_result_followup_reply(active_state, prompt)
            active_state.chat_history = [
                *list(active_state.chat_history or []),
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": reply},
            ][-12:]
            return
        if not active_state.active_path and not _has_multiple_sources(active_state):
            reply = _plain_chat_llm_reply(active_state, prompt)
            if not reply:
                guidance = _web_no_data_guidance_reply(prompt) or ""
                client = active_state.llm_client()
                status = client.status() if hasattr(client, "status") else {}
                if guidance and (status.get("last_error") or status.get("disable_reason")):
                    reply = f"{_llm_fallback_notice(client)}\n\n{guidance}".strip()
                else:
                    reply = guidance
            if reply:
                active_state.chat_history = [
                    *list(active_state.chat_history or []),
                    {"role": "user", "content": prompt},
                    {"role": "assistant", "content": reply},
                ][-12:]
                return
        if active_state.active_path or _has_multiple_sources(active_state):
            if _has_multiple_sources(active_state):
                payload = chat_with_dataset_context(sess, prompt)
                reply = str(payload.get("reply") or "").strip()
            else:
                reply, profile, plan = _dataset_context_reply_for_state(
                    active_state,
                    prompt,
                    cached_plan=sess.plan_dict,
                )
                active_state.assistant_profile = profile
                if sess.plan_dict is None:
                    active_state.assistant_plan = plan
            if reply:
                active_state.chat_history = [
                    *list(active_state.chat_history or []),
                    {"role": "user", "content": prompt},
                    {"role": "assistant", "content": reply},
                ][-12:]
                return
        _run_chat(_SilentConsole(), active_state, prompt)

    result = get_liquid_agent_runtime().invoke_message(
        thread_id=graph_thread_id,
        shell_state=state,
        message=text,
        interface="web",
        emit=emit,
        cancel_event=cancel_event,
        extras={"chat_runner": graph_chat_runner, "register_worker_process": register_worker_process, "image_paths": image_paths or [], "attachment_ids": attachment_ids or []},
        state_overrides={"profile": sess.profile_dict, "plan": sess.plan_dict},
    )
    profile = result.get("profile") if isinstance(result.get("profile"), dict) else None
    plan = result.get("plan") if isinstance(result.get("plan"), dict) else None
    with sess.lock:
        sess.apply_from_shell_state(state)
        sess.profile_dict = profile
        sess.plan_dict = plan
        sess.current_phase = str(result.get("phase") or "idle")

    route = str(result.get("route") or "chat")
    action = result.get("action") if isinstance(result.get("action"), dict) else None
    reply = str(result.get("response") or "")
    if result.get("runtime") not in {"codex", "gemini", "local_control"} and route == "chat" and not sess.active_path and not ("dataset" in reply.lower() and "path" in reply.lower()):
        reply = f"{reply}\n\n{_web_next_step_suffix(sess)}".strip()
    payload: dict[str, Any] = {
        "route": route,
        "reply": reply,
        "profile": profile,
        "plan": plan,
        "action": action,
        "thread_id": graph_thread_id,
        "agent_state": {
            "phase": result.get("phase"),
            "intent": result.get("intent"),
            "intent_summary": result.get("intent_summary"),
            "intent_confidence": result.get("intent_confidence"),
        },
        "llm_status": state.llm_client().status(),
        "runtime": result.get("runtime", "langgraph"),
        "plan_changed": result.get("plan_changed", route == "plan"),
        "execution_results": result.get("execution_results", []),
        "artifacts": result.get("artifacts", []),
    }
    if route == "attach_source" and state.active_path:
        payload["dataset_path"] = state.active_path
    if route == "run":
        selector = str((action or {}).get("task_selector") or result.get("task_selector") or "").strip()
        tasks = list((plan or {}).get("tasks") or [])
        selected = None
        if selector:
            selected = next(
                (
                    task
                    for task in tasks
                    if str(task.get("key") or "").lower() == selector.lower()
                    or str(task.get("title") or "").lower() == selector.lower()
                ),
                None,
            )
        if selected is None:
            recommended_key = str((plan or {}).get("recommended_task_key") or "")
            selected = next(
                (task for task in tasks if str(task.get("key") or "") == recommended_key and task.get("ready")),
                None,
            )
        if selected is None:
            selected = next((task for task in tasks if task.get("ready")), None)
        if selected is not None:
            payload["task_key"] = str(selected.get("key") or "")
            payload["task_title"] = str(selected.get("title") or selected.get("key") or "")
        payload["execution_mode"] = str((action or {}).get("execution_mode") or "single")
    return payload


def scan_and_cache_profile(
    sess: WebSession,
    *,
    include_plan: bool = True,
    thread_id: str | None = None,
) -> dict[str, Any]:
    """Scan/plan through the same graph used by natural-language messages."""

    from liquidbiopsy_agent.agent.langgraph_runtime import get_liquid_agent_runtime

    if not sess.active_path:
        raise ValueError("active_path is not set")
    state = sess.to_shell_state()
    result = get_liquid_agent_runtime().invoke_message(
        thread_id=_conversation_thread(sess, thread_id),
        shell_state=state,
        message="Create a plan for the current goal." if include_plan else "Scan the current workspace.",
        requested_intent="plan" if include_plan else "scan",
        interface="web",
    )
    profile = result.get("profile") if isinstance(result.get("profile"), dict) else None
    plan = result.get("plan") if isinstance(result.get("plan"), dict) else None
    ledger_summary = plan.get("ledger") if isinstance(plan, dict) and isinstance(plan.get("ledger"), dict) else None
    # Restoring a plan is scoped to this conversation, never the source folder.
    if profile and profile.get("dataset_root") and ledger_summary is None:
        persisted_plan, ledger_summary = _latest_ledger_plan_payload(profile["dataset_root"])
        if not include_plan and plan is None:
            plan = persisted_plan
    if isinstance(plan, dict) and isinstance(ledger_summary, dict):
        plan["ledger"] = ledger_summary
    with sess.lock:
        sess.apply_from_shell_state(state)
        sess.profile_dict = profile
        sess.plan_dict = plan
        sess.current_phase = str(result.get("phase") or "idle")
    return {
        "profile_lines": [
            str(item.get("source", {}).get("path") or item.get("source", {}).get("name") or "")
            for item in (profile or {}).get("sources", [])
            if isinstance(item, dict)
        ] if (profile or {}).get("joint") else [],
        "plan_lines": list((plan or {}).get("lines") or []),
        "profile": profile,
        "plan": plan,
        "ledger": ledger_summary,
        "reply": str(result.get("response") or ""),
        "route": str(result.get("route") or ("plan" if include_plan else "scan")),
        "thread_id": _conversation_thread(sess, thread_id),
        "llm_status": state.llm_client().status(),
    }


def replan(sess: WebSession, goal: str, *, thread_id: str | None = None) -> dict[str, Any]:
    with sess.lock:
        sess.assistant_goal = goal.strip()
    return scan_and_cache_profile(sess, thread_id=thread_id)


def _run_single_task_legacy(sess: WebSession, task_key: str) -> dict[str, Any]:
    if not sess.active_path:
        raise ValueError("active_path is not set")
    state = sess.to_shell_state()
    cached_goal = ""
    with sess.lock:
        if isinstance(sess.plan_dict, dict):
            cached_goal = str(sess.plan_dict.get("goal") or "").strip()
        if not cached_goal:
            cached_goal = str(sess.assistant_goal or "").strip()
    state.assistant_goal = cached_goal
    profile, plan = _ensure_assistant_context(state, force=True)
    task = _find_task(plan, task_key)
    if task is None:
        raise ValueError(f"No task matches key: {task_key}")
    outcome = execute_assistant_task_with_recovery(
        task,
        profile=profile,
        llm_client=state.llm_client(),
        progress_callback=None,
        goal=plan.goal,
        recovery_history=state.recovery_history,
    )
    with sess.lock:
        sess.apply_from_shell_state(state)
        if state.assistant_profile is not None:
            sess.profile_dict = project_profile_to_dict(state.assistant_profile)
        if state.assistant_plan is not None:
            sess.plan_dict = assistant_plan_to_dict(state.assistant_plan)
    if not outcome.success:
        return {
            "success": False,
            "failure": outcome.failure,
            "recovery_attempts": outcome.recovery_attempts,
        }
    summary = outcome.summary or {}
    report_path = _write_single_task_step_report(profile=profile, plan=plan, task=task, summary=summary)
    if report_path:
        summary = dict(summary)
        summary["step_report"] = report_path
    return {"success": True, "summary": summary, "task_key": task.key}


def _start_single_task_job_legacy(
    sess: WebSession,
    *,
    task_key: str | None,
    jobs: JobManager,
) -> JobRecord:
    """Run one approved task through the web job/event channel.

    The web client uses this as its default "run" behavior so analysis remains
    interactive: one result-producing step runs, results refresh, then the next
    plan is regenerated from the new outputs.
    """
    if not sess.active_path:
        raise ValueError("active_path is not set")

    job = jobs.create_job(session_id=sess.session_id, kind="task")

    def runner(j: JobRecord) -> None:
        state = sess.to_shell_state()
        cached_goal = ""
        with sess.lock:
            if isinstance(sess.plan_dict, dict):
                cached_goal = str(sess.plan_dict.get("goal") or "").strip()
            if not cached_goal:
                cached_goal = str(sess.assistant_goal or "").strip()
        state.assistant_goal = cached_goal
        state.assistant_profile = None
        state.assistant_plan = None

        def emit(payload: dict[str, Any]) -> None:
            jobs.append_event(j, payload)

        profile, plan = _ensure_assistant_context(state, force=True)
        task = _find_task(plan, task_key)
        if task is None:
            payload = {
                "completion_status": "blocked",
                "executed_task_count": 0,
                "failed_task_count": 0,
                "top_findings": ["No runnable task is available in the current plan."],
                "next_actions": ["Ask for a focused follow-up plan or attach more analyzable data."],
            }
            emit({"kind": "workflow_idle", "message": payload["top_findings"][0]})
            j.result = payload
            return

        plan_payload = assistant_plan_to_dict(plan)
        emit(
            {
                "kind": "workflow_plan",
                "plan_id": plan_payload.get("plan_id"),
                "workflow_steps": plan_payload.get("workflow_steps") or [],
            }
        )
        emit({"kind": "task_started", "task_key": task.key, "title": task.title})

        def progress_callback(progress: dict[str, Any]) -> None:
            emit({"kind": "progress", "task_key": task.key, "title": task.title, "payload": progress})

        outcome = execute_assistant_task_with_recovery(
            task,
            profile=profile,
            llm_client=state.llm_client(),
            progress_callback=progress_callback,
            goal=plan.goal,
            recovery_history=state.recovery_history,
            cancel_event=j.cancel_event,
        )
        with sess.lock:
            sess.apply_from_shell_state(state)
            if state.assistant_profile is not None:
                sess.profile_dict = project_profile_to_dict(state.assistant_profile)
            if state.assistant_plan is not None:
                sess.plan_dict = assistant_plan_to_dict(state.assistant_plan)

        if not outcome.success:
            failure = outcome.failure or {}
            kind = "task_cancelled" if str(failure.get("category") or "").lower() == "cancelled" else "task_failed"
            emit({"kind": kind, "task_key": task.key, "title": task.title, "failure": failure})
            j.result = {
                "completion_status": "cancelled" if kind == "task_cancelled" else "blocked",
                "executed_task_count": 0,
                "failed_task_count": 1,
                "top_findings": [str(failure.get("message") or f"{task.title} did not complete.")],
                "next_actions": ["Review the blocker, then ask Liquid Agent to continue or restart from a clean checkpoint."],
            }
            if kind == "task_cancelled":
                j.cancel_event.set()
            return

        summary = outcome.summary or {}
        report_path = _write_single_task_step_report(profile=profile, plan=plan, task=task, summary=summary)
        if report_path:
            summary = dict(summary)
            summary["step_report"] = report_path
        emit({"kind": "task_completed", "task_key": task.key, "title": task.title, "summary_excerpt": str(summary.get("summary") or summary.get("message") or "")[:500]})
        j.result = {
            "completion_status": "completed",
            "executed_task_count": 1,
            "failed_task_count": 0,
            "top_findings": [str(summary.get("summary") or summary.get("message") or f"{task.title} completed.")],
            "next_actions": ["Review the refreshed Results panel, then continue with the regenerated next plan."],
            "task_key": task.key,
            "task_title": task.title,
            "summary": summary,
        }

    jobs.run_in_thread(job, runner)
    return job


def _start_autopilot_job_legacy(
    sess: WebSession,
    *,
    jobs: JobManager,
) -> JobRecord:
    if not sess.active_path:
        raise ValueError("active_path is not set")

    job = jobs.create_job(session_id=sess.session_id, kind="autopilot")

    def runner(j: JobRecord) -> None:
        state = sess.to_shell_state()
        state.assistant_profile = None
        state.assistant_plan = None

        def emit(payload: dict[str, Any]) -> None:
            jobs.append_event(j, payload)

        jobs.append_event(j, {"kind": "job_started", "job_kind": "autopilot"})
        payload = _run_autopilot(
            None,
            state,
            event_callback=emit,
            cancel_event=j.cancel_event,
        )
        j.result = payload
        if isinstance(payload, dict) and str(payload.get("completion_status") or "") == "cancelled":
            j.cancel_event.set()
        with sess.lock:
            sess.apply_from_shell_state(state)
            if state.assistant_profile is not None:
                sess.profile_dict = project_profile_to_dict(state.assistant_profile)
            if state.assistant_plan is not None:
                sess.plan_dict = assistant_plan_to_dict(state.assistant_plan)

    jobs.run_in_thread(job, runner)
    return job


def run_single_task(
    sess: WebSession,
    task_key: str,
    *,
    thread_id: str | None = None,
) -> dict[str, Any]:
    """Compatibility endpoint backed by the shared analysis graph."""

    from liquidbiopsy_agent.agent.langgraph_runtime import get_liquid_agent_runtime

    if not sess.active_path:
        raise ValueError("active_path is not set")
    state = sess.to_shell_state()
    payload = get_liquid_agent_runtime().run_analysis(
        thread_id=_conversation_thread(sess, thread_id),
        shell_state=state,
        execution_mode="single",
        task_selector=task_key,
        interface="web",
        isolate_tools=False,
        task_executor=execute_assistant_task_with_recovery,
    )
    payload.setdefault("success", str(payload.get("completion_status") or "") in {"completed", "completed_with_skips"})
    payload.setdefault("task_key", task_key)
    with sess.lock:
        sess.apply_from_shell_state(state)
        if isinstance(payload.get("profile"), dict):
            sess.profile_dict = payload["profile"]
        if isinstance(payload.get("plan"), dict):
            sess.plan_dict = payload["plan"]
        sess.current_phase = "idle"
    return payload


def start_single_task_job(
    sess: WebSession,
    *,
    task_key: str | None,
    jobs: JobManager,
    thread_id: str | None = None,
) -> JobRecord:
    """Execute one approved graph step and stream graph/tool events."""

    from liquidbiopsy_agent.agent.langgraph_runtime import get_liquid_agent_runtime

    if not sess.active_path:
        raise ValueError("active_path is not set")
    graph_thread_id = _conversation_thread(sess, thread_id)
    job = jobs.create_job(session_id=sess.session_id, kind="task")

    def runner(j: JobRecord) -> None:
        state = sess.to_shell_state()

        def emit(payload: dict[str, Any]) -> None:
            jobs.append_event(j, payload)

        emit({"kind": "job_started", "job_kind": "langgraph_task", "thread_id": graph_thread_id})
        payload = get_liquid_agent_runtime().run_analysis(
            thread_id=graph_thread_id,
            shell_state=state,
            execution_mode="single",
            task_selector=str(task_key or ""),
            emit=emit,
            cancel_event=j.cancel_event,
            interface="web",
            register_worker_process=lambda process: jobs.set_worker_process(j, process),
            isolate_tools=os.environ.get("LIQUID_AGENT_DISABLE_TOOL_ISOLATION") != "1",
            task_executor=execute_assistant_task_with_recovery,
        )
        j.result = payload
        with sess.lock:
            sess.apply_from_shell_state(state)
            if isinstance(payload.get("profile"), dict):
                sess.profile_dict = payload["profile"]
            if isinstance(payload.get("plan"), dict):
                sess.plan_dict = payload["plan"]
            sess.current_phase = "idle"

    jobs.run_in_thread(job, runner)
    return job


def start_autopilot_job(
    sess: WebSession,
    *,
    jobs: JobManager,
    thread_id: str | None = None,
    max_steps: int | None = None,
) -> JobRecord:
    """Run the adaptive analysis graph until completion/cancellation/limit."""

    from liquidbiopsy_agent.agent.langgraph_runtime import get_liquid_agent_runtime

    if not sess.active_path:
        raise ValueError("active_path is not set")
    graph_thread_id = _conversation_thread(sess, thread_id)
    job = jobs.create_job(session_id=sess.session_id, kind="autopilot")

    def runner(j: JobRecord) -> None:
        state = sess.to_shell_state()

        def emit(payload: dict[str, Any]) -> None:
            jobs.append_event(j, payload)

        emit({"kind": "job_started", "job_kind": "langgraph_autopilot", "thread_id": graph_thread_id})
        payload = get_liquid_agent_runtime().run_analysis(
            thread_id=graph_thread_id,
            shell_state=state,
            execution_mode="autopilot",
            emit=emit,
            cancel_event=j.cancel_event,
            interface="web",
            max_steps=int(max_steps) if max_steps is not None else 12,
            register_worker_process=lambda process: jobs.set_worker_process(j, process),
            isolate_tools=os.environ.get("LIQUID_AGENT_DISABLE_TOOL_ISOLATION") != "1",
            task_executor=execute_assistant_task_with_recovery,
        )
        j.result = payload
        if str(payload.get("completion_status") or "") == "cancelled":
            j.cancel_event.set()
        with sess.lock:
            sess.apply_from_shell_state(state)
            if isinstance(payload.get("profile"), dict):
                sess.profile_dict = payload["profile"]
            if isinstance(payload.get("plan"), dict):
                sess.plan_dict = payload["plan"]
            sess.current_phase = "idle"

    jobs.run_in_thread(job, runner)
    return job

from __future__ import annotations
from liquidbiopsy_agent.agent.privacy import summary_prompt
from liquidbiopsy_agent.agent.data_state import build_liquid_biopsy_data_state
from liquidbiopsy_agent.resources import application_root

from .agent.conversations import current_conversation, new_conversation

import csv
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from io import StringIO
from collections.abc import Callable, Iterable
from getpass import getpass
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from liquidbiopsy_agent.agent.assistant import (
    AssistantTask,
    AssistantPlan,
    MetadataProfile,
    ProjectProfile,
    _find_task as _assistant_find_task,
    _format_plan_lines as _assistant_plan_lines,
    _format_profile_lines as _assistant_profile_lines,
    _goal_requests_preprocessing_rerun,
    _latest_result_evaluation_payload,
    _latest_repeated_verification_task_keys,
    _workflow_completion_status,
    _resolve_metadata_label_config,
    build_metadata_profile_from_selection,
    execute_assistant_task_with_recovery,
    plan_assistant_tasks,
    scan_project_profile,
    summarize_project_outputs,
)
from liquidbiopsy_agent.agent.blood_encoding_agent import (
    DetectedInputProfile,
    EncodingPlan,
    _plan_summary_lines as _blood_plan_lines,
    _plan_to_command,
    apply_user_preference,
    detect_blood_input_profile,
    execute_encoding_plan,
    recommend_encoding_plan,
)
from liquidbiopsy_agent.agent.followup import (
    build_result_interpretation,
    build_followup_advice,
    refresh_project_docs_cache as _refresh_followup_docs_cache,
)
from liquidbiopsy_agent.agent.llm import (
    LLMClient,
    build_llm_settings_payload,
    classify_llm_error,
    delete_saved_provider_settings,
    describe_llm_provider,
    get_saved_llm_config_path,
    get_saved_provider_settings,
    get_supported_llm_provider_catalog,
    get_user_config_dir,
    load_saved_llm_settings,
    llm_failure_hint,
    safe_parse_json,
    save_llm_settings,
)
from liquidbiopsy_agent.agent.ledger import PlanLedger
from liquidbiopsy_agent.agent.result_evaluator import evaluate_project_results
from liquidbiopsy_agent.agent.skills import (
    explain_skill_workflow_matches,
    get_skill_context,
    get_user_skill_root,
    ingest_skill_source,
    list_skill_documents,
    read_skill_document,
    refresh_skill_cache,
    remember_professional_observation,
    remember_user_preference,
    summarize_skill_library,
)
from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
from liquidbiopsy_agent.agent.sources import (
    DatasetSource,
    active_sources_from_state,
    dedupe_sources,
    discover_dataset_sources,
    joint_workspace_root,
    primary_signal,
    remove_source,
    source_inventory_row,
    source_to_dict,
    write_joint_source_inventory,
)
from liquidbiopsy_agent.analysis import run_copywriter_like_cnv_proxy
from liquidbiopsy_agent.methods import (
    bootstrap_external_tools,
    external_tool_status,
    format_method_advice_lines,
    install_external_tool,
    list_external_tool_specs,
    list_external_tool_statuses,
    recommend_liquid_biopsy_methods,
    run_external_tool_command,
    smoke_external_tool,
    write_external_tool_status_report,
    write_method_advice_report,
)
from liquidbiopsy_agent.utils.storage import resolve_data_path
from liquidbiopsy_agent.web.output_browser import collect_results, read_text_file
from liquidbiopsy_agent.utils.storage import (
    ANALYSIS_ROOT_ENV,
    EXPERIMENTS_ROOT_ENV,
    MODELS_ROOT_ENV,
    PREPROCESSING_ROOT_ENV,
    VISUALISATION_ROOT_ENV,
    VISUALIZATION_ROOT_ENV,
    get_analysis_root,
    get_experiments_root,
    get_models_root,
    get_preprocessing_root,
    get_visualisation_root,
)

try:
    from rich.console import Console, Group
    from rich.markdown import Markdown
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
except Exception:  # pragma: no cover - fallback path
    Console = None  # type: ignore[assignment]
    Group = None  # type: ignore[assignment]
    Markdown = None  # type: ignore[assignment]
    Panel = None  # type: ignore[assignment]
    Table = None  # type: ignore[assignment]
    Text = None  # type: ignore[assignment]


_PROMPT_PREFIX = "liquid-agent"
_CHAT_HINT_TOKENS = (
    "hello",
    "hi",
    "hey",
    "thanks",
    "thank you",
    "你好",
    "嗨",
    "谢谢",
    "你是谁",
    "what are you",
    "who are you",
    "how are you",
    "what's up",
    "介绍一下",
    "自我介绍",
    "能做什么",
    "what can you do",
    "这个项目是干什么的",
    "tell me about this project",
)
_TASK_HINT_TOKENS = (
    "encode",
    "encoding",
    "plan",
    "task",
    "run",
    "visual",
    "plot",
    "train",
    "cfdna",
    "blood",
    "feature",
    "pipeline",
    "分析",
    "编码",
    "可视化",
    "训练",
    "特征",
    "任务",
    "规划",
    "检查",
    "看看",
    "扫描",
    "总结",
    "回顾",
    "报告",
)
_AUTO_EXECUTE_HINT_TOKENS = (
    "i want to encode",
    "i want to run",
    "i want to train",
    "i want to analyze",
    "i want to analyse",
    "i want to visualize",
    "please encode",
    "please run",
    "please train",
    "encode this",
    "run this",
    "train this",
    "start encoding",
    "start training",
    "我想编码",
    "我想运行",
    "我想训练",
    "我想分析",
    "我想可视化",
    "帮我编码",
    "帮我运行",
    "帮我训练",
    "开始编码",
    "开始运行",
)
_DIRECT_RUN_HINT_TOKENS = (
    "run it now",
    "execute it now",
    "start now",
    "go ahead",
    "go ahead and run",
    "just run it",
    "just start",
    "直接开始",
    "直接运行",
    "立即运行",
    "现在开始",
    "现在运行",
    "马上运行",
)


@dataclass
class ShellState:
    graph_thread_id: str = field(default_factory=lambda: current_conversation() or str(uuid.uuid4()))
    active_path: str | None = None
    data_sources: list[dict[str, Any]] = field(default_factory=list)
    mode: str = "assistant"
    fasta_path: str | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_model_path: str | None = None
    llm_api_key: str | None = None
    assistant_goal: str = ""
    metadata_ignored: bool = False
    metadata_override: dict[str, Any] = field(default_factory=dict)
    assistant_profile: ProjectProfile | None = None
    assistant_plan: AssistantPlan | None = None
    blood_profile: DetectedInputProfile | None = None
    blood_plan: EncodingPlan | None = None
    recovery_history: list[dict[str, Any]] = field(default_factory=list)
    chat_history: list[dict[str, Any]] = field(default_factory=list)
    current_topic: str | None = None
    current_phase: str = "idle"
    current_recommended_task_key: str | None = None
    current_recommended_task_title: str | None = None
    current_recommended_mode: str | None = None
    last_completed_task_key: str | None = None
    last_completed_task_title: str | None = None
    last_result_excerpt: str | None = None
    last_blocker: str | None = None

    def llm_client(self) -> LLMClient:
        return LLMClient(
            provider=self.llm_provider,
            model=self.llm_model,
            base_url=self.llm_base_url,
            model_path=self.llm_model_path,
            api_key=self.llm_api_key,
        )


def _build_console() -> Any:
    if Console is None:
        return None
    return Console(highlight=False)


def _shell_history_path() -> Path:
    path = get_user_config_dir() / "shell_history.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _build_prompt_session() -> Any:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
        from prompt_toolkit.completion import WordCompleter
        from prompt_toolkit.history import FileHistory
    except Exception:
        return None

    completer = WordCompleter(
        [
            "/help",
            "wiki",
            "/wiki",
            "/exit",
            "/quit",
            "/clear",
            "/show",
            "/use",
            "/sources",
            "/sources add",
            "/sources remove",
            "/sources clear",
            "/sources rescan",
            "/fasta",
            "/mode",
            "/output",
            "/output models",
            "/output visualisation",
            "/output visualization",
            "/output analysis",
            "/output experiments",
            "/output preprocessing",
            "/chat",
            "/profile",
            "/metadata",
            "/metadata use",
            "/metadata ignore",
            "/metadata rescan",
            "/plan",
            "/tasks",
            "/autopilot",
            "/goal",
            "/review",
            "/summary",
            "/encoders",
            "/methods",
            "/methods run",
            "/methods check",
            "/assistant",
            "/blood",
            "/run",
            "/reload",
            "/llm",
            "/llm status",
            "/llm models",
            "/llm login",
            "/llm key",
            "/llm use",
            "/llm off",
            "/llm save",
            "/skills",
            "/skills list",
            "/skills show",
            "/skills review",
            "/skills accept",
            "/skills reject",
            "/image",
            "/skills ingest",
            "/skills remember",
            "/skills preference",
            "/skills context",
            "/skills root",
            "/skills refresh",
        ],
        ignore_case=True,
        sentence=True,
    )
    return PromptSession(
        history=FileHistory(str(_shell_history_path())),
        auto_suggest=AutoSuggestFromHistory(),
        completer=completer,
        complete_while_typing=True,
    )


def _interp_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (
        int(a[0] + (b[0] - a[0]) * t),
        int(a[1] + (b[1] - a[1]) * t),
        int(a[2] + (b[2] - a[2]) * t),
    )


def _gradient_text(line: str, *, start: tuple[int, int, int], end: tuple[int, int, int]) -> Any:
    if Text is None:
        return line
    text = Text()
    chars = list(line)
    visible = [idx for idx, ch in enumerate(chars) if ch.strip()]
    denom = max(1, len(visible) - 1)
    rank = 0
    for ch in chars:
        if ch.strip():
            t = rank / denom
            rgb = _interp_rgb(start, end, t)
            text.append(ch, style=f"bold rgb({rgb[0]},{rgb[1]},{rgb[2]})")
            rank += 1
        else:
            text.append(ch)
    return text


_PIXEL_FONT: dict[str, tuple[str, ...]] = {
    "A": (" ██ ", "█  █", "████", "█  █", "█  █"),
    "D": ("███ ", "█  █", "█  █", "█  █", "███ "),
    "E": ("████", "█   ", "███ ", "█   ", "████"),
    "G": (" ██ ", "█   ", "█ ██", "█  █", " ███"),
    "I": ("████", " ██ ", " ██ ", " ██ ", "████"),
    "L": ("█   ", "█   ", "█   ", "█   ", "████"),
    "N": ("█  █", "██ █", "█ ██", "█  █", "█  █"),
    "Q": (" ██ ", "█  █", "█  █", "█ ██", " ███"),
    "T": ("████", " ██ ", " ██ ", " ██ ", " ██ "),
    "U": ("█  █", "█  █", "█  █", "█  █", " ███"),
    " ": ("   ", "   ", "   ", "   ", "   "),
}

_DROP_ICON: tuple[str, ...] = (
    "  ██  ",
    " ████ ",
    "██  ██",
    " ████ ",
    "  ██  ",
)


def _render_pixel_wordmark(text: str) -> list[str]:
    rows = [""] * 5
    for char in text:
        glyph = _PIXEL_FONT.get(char, _PIXEL_FONT[" "])
        gap = "   " if char == " " else " "
        for idx in range(5):
            rows[idx] += glyph[idx] + gap
    return [f"{_DROP_ICON[idx]}  {rows[idx].rstrip()}" for idx in range(5)]


def _detect_terminal_theme() -> str:
    colorfgbg = str(os.getenv("COLORFGBG", "")).strip()
    if colorfgbg:
        try:
            bg_value = int(colorfgbg.split(";")[-1])
            if bg_value in {0, 1, 2, 4, 5, 6, 8, 16, 17, 18, 19, 20, 21, 232, 233, 234, 235, 236, 237, 238, 239}:
                return "dark"
            if bg_value in {7, 10, 11, 12, 13, 14, 15, 229, 230, 231, 250, 251, 252, 253, 254, 255}:
                return "light"
        except Exception:
            pass
    return "dark"


def _theme_palette() -> dict[str, Any]:
    theme = _detect_terminal_theme()
    if theme == "light":
        return {
            "logo_start": (0, 102, 204),
            "logo_end": (176, 60, 196),
            "border": "rgb(86,108,184)",
            "subtitle": "bold black",
            "hint": "rgb(90,90,105)",
            "panel_style": "",
        }
    return {
        "logo_start": (83, 147, 255),
        "logo_end": (214, 115, 255),
        "border": "rgb(114,86,255)",
        "subtitle": "bold white",
        "hint": "rgb(170,170,185)",
        "panel_style": "",
    }


def _banner_subtitle() -> str:
    return "interactive shell for liquid-biopsy workflows"


def _print_banner(console: Any) -> None:
    palette = _theme_palette()
    start = palette["logo_start"]
    end = palette["logo_end"]
    subtitle = _banner_subtitle()
    if console is None or Panel is None or Group is None or Text is None:
        print()
        for line in _render_pixel_wordmark("LIQUID AGENT"):
            print(line)
        print(subtitle)
        print()
        return

    logo = Text()
    logo_lines = _render_pixel_wordmark("LIQUID AGENT")
    for idx, line in enumerate(logo_lines):
        logo.append_text(_gradient_text(line, start=start, end=end))
        if idx < len(logo_lines) - 1:
            logo.append("\n")
    subtitle_text = Text(subtitle, style=palette["subtitle"])
    hint_text = Text(
        "single shell session for planning, preference updates, and execution",
        style=palette["hint"],
    )
    console.print(
        Panel.fit(
            Group(logo, subtitle_text, hint_text),
            border_style=palette["border"],
            padding=(1, 2),
            style=palette["panel_style"],
        )
    )


def _print_shell_help(console: Any) -> None:
    commands = [
        ("wiki or /wiki", "open the public project homepage and Docs in your browser; keep the CLI available"),
        ("/use <path> [path2 ...]", "set the active data workspace; one folder can auto-expand into multiple datasets"),
        ("/sources", "list data sources attached to the current task"),
        ("/sources add <path>", "attach another dataset folder to the current joint task"),
        ("/sources remove <index|name|path>", "detach a source from this task only; files are not deleted"),
        ("/sources clear", "clear all sources from the current shell session"),
        ("/fasta <path|off>", "set or clear the active FASTA path"),
        ("/mode <assistant|blood|chat>", "switch the default plain-text mode"),
        ("/output", "show current session output roots for models, experiments, analysis, preprocessing, and visualisation"),
        ("/output <kind> <path|off>", "set or clear a session-scoped root: models, experiments, analysis, preprocessing, visualisation"),
        ("/chat [message]", "switch to chat mode, optionally with a first message"),
        ("/conversations", "list active task IDs for linking"),
        ("/link <task-id> <task-id> [...]", "start a new synthesis task from selected task handoffs; no analyses run automatically"),
        ("/memory", "show this task's memory and local user memory location"),
        ("/learning status|show|pause|resume|forget <id>|clear|package", "control private behavior learning locally"),
        ("/profile", "show the current profile for the active mode"),
        ("/metadata", "show detected metadata labels and the current supervised/grouped strategy"),
        ("/metadata use <table> <sample_col> <label_col>", "manually select metadata labels for grouped/supervised analysis"),
        ("/metadata ignore", "ignore metadata labels in this shell session and re-plan as unsupervised"),
        ("/plan or /tasks", "show the current task or encoding plan"),
        ("/autopilot", "run the current source set through the end-to-end assistant autopilot"),
        ("/goal <text>", "set the assistant goal and re-plan"),
        ("/review", "run assistant review on existing outputs"),
        ("/results [limit]", "list generated agent result artifacts for the active workspace"),
        ("/results ask <index> [question]", "ask the agent to interpret one result artifact and suggest next steps"),
        ("/encoders", "show feasible blood encoders for the current blood plan"),
        ("/methods [query]", "show mature liquid-biopsy method/tool advice for the current dataset or question"),
        ("/methods run [query]", "write a method-advice JSON/Markdown report under the analysis root"),
        ("/methods check [query]", "show method/tool dependency status and safe internal fallbacks"),
        ("/tools [status [tool]]", "show external runtime installation/callability status"),
        ("/tools bootstrap [core|all] [--execute]", "one-command setup for external runtimes; dry-run unless --execute is present"),
        ("/tools install <tool> [--execute]", "prepare an external runtime; dry-run unless --execute is present"),
        ("/tools smoke <tool>", "run a minimal external-runtime smoke test"),
        ("/tools run <tool> -- <args>", "run an installed external tool command through the wrapper"),
        ("/assistant [goal]", "switch to assistant mode, optionally with a new goal"),
        ("/blood [preference]", "switch to blood mode, optionally with a new preference"),
        ("/run [task_key|number]", "execute the current plan or a selected assistant task"),
        ("/reload", "drop cached plans and rescan the current mode"),
        ("/llm", "show current LLM status"),
        ("/llm providers", "list supported LLM backends"),
        ("/llm login [provider]", "show where to obtain an API key for an online LLM"),
        ("/llm key [provider]", "securely enter an API key for the current or chosen provider"),
        ("/llm keys", "list saved local LLM provider keys without printing secrets"),
        ("/llm delete <provider>", "forget the saved local LLM settings for one provider"),
        ("/llm use <auto|gpt-model>", "select the in-session OpenAI GPT model"),
        ("/llm use gemini [model-id]", "select the in-session Gemini model"),
        ("/llm off", "disable LLM for this session"),
        ("/llm save", "save the current in-session LLM config"),
        ("/skills", "list reusable literature, professional, and preference skills available to the agent"),
        ("/skills ingest <path_or_url>", "distill local papers, notes, or a URL into a reusable professional skill"),
        ("/skills remember <note>", "add a reusable professional practice observation to the local skill library"),
        ("/skills preference <note>", "add a private user workflow preference to the local skill library"),
        ("/skills context <query>", "show the skill context that would be injected for a topic"),
        ("/skills show <skill_id>", "show one reusable skill document"),
        ("/skills review", "review the current conversation's proposed private skill changes"),
        ("/skills accept|reject <proposal-id> [hunk-id]", "decide all changes in one draft, or one numbered change"),
        ('/image "path" [question]', "attach an image to a message for the selected OpenAI model"),
        ("/show", "show shell state"),
        ("/clear", "clear the terminal and redraw the banner"),
        ("/help", "show this help"),
        ("/exit", "exit the shell"),
        ("plain text", "assistant: replace goal; blood: apply preference; chat: general conversation"),
    ]
    if console is None or Table is None:
        print()
        print("Shell commands:")
        for left, right in commands:
            print(f"  {left:<32} {right}")
        print()
        return
    table = Table(title="Shell Commands", box=None, show_header=False, pad_edge=False)
    table.add_column(style="bold cyan", no_wrap=True)
    table.add_column(style="white")
    for left, right in commands:
        table.add_row(left, right)
    console.print(table)
    console.print()


def _print_lines_block(console: Any, title: str, lines: list[str], *, border_style: str = "cyan") -> None:
    if console is None or Panel is None:
        print()
        print(f"{title}:")
        for line in lines:
            print(line)
        print()
        return
    console.print(Panel("\n".join(lines), title=title, border_style=border_style, style=_theme_palette()["panel_style"]))
    console.print()


def _print_markdown_block(console: Any, title: str, text: str, *, border_style: str = "cyan") -> None:
    if console is None or Panel is None or Markdown is None:
        _print_lines_block(console, title, str(text or "").splitlines(), border_style=border_style)
        return
    console.print(Panel(Markdown(str(text or "")), title=title, border_style=border_style, style=_theme_palette()["panel_style"]))
    console.print()


def _print_json_block(console: Any, title: str, payload: Any, *, border_style: str = "green") -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    if console is None or Panel is None:
        print()
        print(f"{title}:")
        print(text)
        print()
        return
    console.print(Panel(text, title=title, border_style=border_style, style=_theme_palette()["panel_style"]))
    console.print()


def _show_state(console: Any, state: ShellState) -> None:
    status = state.llm_client().status()
    rows = [
        ("mode", state.mode),
        ("current topic", state.current_topic or "<unset>"),
        ("current phase", state.current_phase),
        ("active path", state.active_path or "<unset>"),
        ("data sources", _source_count_label(state)),
        ("fasta path", state.fasta_path or "<unset>"),
        ("models root", str(get_models_root(must_exist=False))),
        (
            "experiments root",
            str(get_experiments_root(state.active_path or None, must_exist=False)),
        ),
        ("analysis root", str(get_analysis_root(state.active_path or None, must_exist=False))),
        (
            "visualisation root",
            str(get_visualisation_root(state.active_path or None, must_exist=False)),
        ),
        ("assistant goal", state.assistant_goal or "<unset>"),
        (
            "recommended task",
            (
                f"{state.current_recommended_task_key or '<unset>'}"
                + (f" ({state.current_recommended_mode})" if state.current_recommended_mode else "")
            ),
        ),
        ("last completed", state.last_completed_task_key or "<unset>"),
        ("assistant cached", "yes" if state.assistant_plan is not None else "no"),
        ("blood cached", "yes" if state.blood_plan is not None else "no"),
        ("recovery memory", str(len(state.recovery_history))),
        ("llm provider", str(status.get("provider") or "none")),
        ("llm model", str(status.get("model") or "<unset>")),
        ("llm enabled", str(status.get("enabled"))),
    ]
    if status.get("disable_reason"):
        rows.append(("llm status", str(status.get("disable_reason"))))
    if console is None or Table is None:
        print()
        for key, value in rows:
            print(f"{key}: {value}")
        print()
        return
    table = Table(title="Shell State", box=None, pad_edge=False)
    table.add_column("Field", style="bold cyan")
    table.add_column("Value", style="white")
    for key, value in rows:
        table.add_row(key, value)
    console.print(table)
    console.print()


def _show_startup_summary(console: Any, state: ShellState) -> None:
    status = state.llm_client().status()
    provider = str(status.get("provider") or "none")
    model = str(status.get("model") or "").strip()
    llm_label = provider if not model else f"{provider} · {model}"
    path_label = state.active_path or "no dataset selected"
    lines = [
        f"Mode: {state.mode} | LLM: {llm_label}",
        f"Workspace: {path_label}",
        "Start with `/use <dataset_folder>` or `/sources add <folder>`. Type `/help` for commands and `/show` for full state.",
    ]
    _print_lines_block(console, "Liquid Agent Ready", lines, border_style="cyan")


def _show_llm_status(console: Any, state: ShellState) -> None:
    _print_json_block(console, "LLM Status", state.llm_client().status(), border_style="cyan")


def _show_llm_providers(console: Any, state: ShellState) -> None:
    from liquidbiopsy_agent.agent.openai_models import CATALOG_REVIEWED_AT, DEFAULT_GPT_MODEL
    from liquidbiopsy_agent.agent.llm import get_llm_model_choices
    _print_lines_block(console, "LLM Models", [
        f"Catalog reviewed: {CATALOG_REVIEWED_AT}",
        *[f"{c['model']}: {c['label']} ({c['resolved_model']})" for c in get_llm_model_choices()],
        f"Auto uses {DEFAULT_GPT_MODEL}. Explicit model IDs remain pinned.",
        "Select with /llm use <gpt-id>, /llm use gemini [model-id] or /llm use local <profile-id>. Use /llm save to remember it.",
        describe_llm_provider("gemini")["notes"],
    ], border_style="cyan")


def _show_llm_saved_keys(console: Any) -> None:
    saved = load_saved_llm_settings()
    providers = saved.get("providers") if isinstance(saved.get("providers"), dict) else {}
    if console is None or Table is None:
        print()
        print(f"Saved LLM config: {get_saved_llm_config_path()}")
        print(f"Active provider: {saved.get('active_provider')}")
        if not providers:
            print("No provider keys are saved.")
            print()
            return
        for provider, entry in providers.items():
            if not isinstance(entry, dict):
                continue
            configured = "key saved" if entry.get("api_key") else "no key saved"
            model = str(entry.get("model") or "").strip()
            suffix = f" | model: {model}" if model else ""
            print(f"- {provider}: {configured}{suffix}")
        print()
        return
    table = Table(title="Saved LLM Keys")
    table.add_column("Provider", style="bold cyan")
    table.add_column("Key", style="green")
    table.add_column("Model", style="magenta")
    table.add_column("Active", style="yellow")
    active_provider = str(saved.get("active_provider") or "")
    for provider, entry in providers.items():
        if not isinstance(entry, dict):
            continue
        table.add_row(
            str(provider),
            "saved" if entry.get("api_key") else "",
            str(entry.get("model") or ""),
            "yes" if provider == active_provider else "",
        )
    if not providers:
        table.add_row("<none>", "", "", "")
    console.print(table)
    _print_info(console, f"Config file: {get_saved_llm_config_path()}")


def _delete_saved_llm_provider(console: Any, state: ShellState, provider: str) -> None:
    provider_name = str(describe_llm_provider(provider).get("provider") or provider).strip()
    if not provider_name:
        raise ValueError("Usage: /llm delete <provider>")
    path = delete_saved_provider_settings(provider_name)
    if state.llm_provider == provider_name:
        state.llm_api_key = None
    _print_info(console, f"Deleted saved LLM provider `{provider_name}` from: {path}")


def _show_skill_library(console: Any) -> None:
    summary = summarize_skill_library()
    skills = list(summary.get("skills") or [])
    if console is None or Table is None:
        print()
        print(f"User skill root: {summary.get('user_skill_root')}")
        for item in skills:
            domains = ", ".join(item.get("domains") or []) or "general"
            print(f"- {item.get('skill_id')} [{item.get('source')}] {item.get('title')} ({domains})")
        print()
        return
    table = Table(title="Skill Library")
    table.add_column("Skill ID", style="bold cyan")
    table.add_column("Source", style="green")
    table.add_column("Domains", style="magenta")
    table.add_column("Summary", style="white")
    for item in skills:
        table.add_row(
            str(item.get("skill_id") or ""),
            str(item.get("source") or ""),
            ", ".join(item.get("domains") or []) or "general",
            str(item.get("summary") or "")[:220],
        )
    console.print(table)
    _print_info(console, f"User skill root: {summary.get('user_skill_root')}")


def _show_skill_document(console: Any, skill_id: str) -> None:
    doc = read_skill_document(skill_id)
    if doc is None:
        raise ValueError(f"No professional skill matches: {skill_id}")
    lines = [
        f"skill_id: {doc.skill_id}",
        f"source: {doc.source}",
        f"path: {doc.path}",
        f"domains: {', '.join(doc.domains) if doc.domains else 'general'}",
        "",
    ]
    from .agent.skill_runtime import load_skill
    payload = load_skill(f"{doc.source}:{doc.skill_id}")
    body_lines = payload['skills'][-1]['instructions'].strip().splitlines()
    lines.extend(body_lines[:220])
    if len(body_lines) > 220:
        lines.append("...")
    _print_lines_block(console, doc.title, lines, border_style="cyan")


def _handle_skills_command(console: Any, state: ShellState, raw: str) -> None:
    parts = shlex.split(raw)
    action = parts[1].lower() if len(parts) > 1 else "list"
    if action in {"review", "accept", "reject"}:
        from .agent.skill_reviews import proposals, review
        if action == "review":
            for item in proposals(state.graph_thread_id):
                _print_markdown_block(console, f"{item['id']} — {item['title']}", item['reason'] + "\n\n" + "\n".join(
                    f"Hunk {h['id']} [{h['status']}]\n```diff\n- {h['before']}\n+ {h['after']}\n```" for h in item['hunks']))
        else:
            if len(parts)<3:raise ValueError("Usage: /skills accept|reject <proposal-id> [hunk-id]")
            review(state.graph_thread_id,parts[2],action,parts[3] if len(parts)>3 else None)
            _print_info(console,"Skill review saved.")
        return
    if action == "tree":
        from .agent.skill_runtime import skill_catalog
        entries = skill_catalog(" ".join(parts[2:]))
        _print_lines_block(console, "Professional Skill Tree", [f"{item['key']} [{item['tier']}] <- {item['parent'] or 'root'}" for item in entries], border_style="cyan")
        return
    if action == "load":
        from .agent.skill_runtime import load_skill
        if len(parts) < 3:
            raise ValueError("Usage: /skills load <source:skill-name> [references/file.md]")
        payload = load_skill(parts[2], reference=parts[3] if len(parts) > 3 else None)
        if payload.get("content"):
            _print_markdown_block(console, payload["key"], payload["content"])
        else:
            for item in payload["skills"]:
                _print_markdown_block(console, item["key"], item["instructions"])
        return
    if action in {"list", "ls"}:
        _show_skill_library(console)
        return
    if action == "root":
        _print_info(console, f"User skill root: {get_user_skill_root()}")
        return
    if action == "refresh":
        _refresh_project_docs_context(console, announce=True, reason="skills refresh")
        return
    if action == "context":
        query = " ".join(parts[2:]).strip()
        context = get_skill_context(query=query or "", limit=6000, max_docs=8)
        if not context:
            _print_info(console, "No professional skill context is available yet.")
            return
        title = f"Professional Skill Context: {query}" if query else "Professional Skill Context"
        _print_lines_block(console, title, context.splitlines(), border_style="cyan")
        return
    if action == "explain-plan":
        if state.active_path:
            profile, plan = _ensure_assistant_context(state, force=True)
            payload = {
                "dataset": profile.dataset_name,
                "plan_id": plan.plan_id,
                "recommended_task_key": plan.recommended_task_key,
                "skills_used": plan.skills_used,
                "why_this_plan_is_new": plan.why_this_plan_is_new,
            }
        else:
            query = " ".join(parts[2:]).strip()
            payload = {
                "query": query,
                "skills_used": explain_skill_workflow_matches(query=query or "liquid biopsy workflow planning", limit=4),
            }
        _print_json_block(console, "Skill Workflow Influence", payload, border_style="cyan")
        return
    if action == "show":
        if len(parts) < 3:
            raise ValueError("Usage: /skills show <skill_id>")
        _show_skill_document(console, parts[2])
        return
    if action == "ingest":
        if len(parts) < 3:
            raise ValueError("Usage: /skills ingest <path_or_url> [title words...]")
        source = parts[2]
        title = " ".join(parts[3:]).strip() or None
        result = ingest_skill_source(
            source,
            llm_client=state.llm_client(),
            title=title,
        )
        _refresh_project_docs_context(console, announce=True, reason="skill ingested")
        _print_json_block(console, "Skill Ingested", result, border_style="green")
        return
    if action == "remember":
        note = " ".join(parts[2:]).strip()
        if not note:
            raise ValueError("Usage: /skills remember <professional observation>")
        result = remember_professional_observation(note, llm_client=state.llm_client())
        _refresh_project_docs_context(console, announce=True, reason="professional observation remembered")
        _print_json_block(console, "Professional Observation Saved", result, border_style="green")
        return
    if action in {"preference", "pref"}:
        note = " ".join(parts[2:]).strip()
        if not note:
            raise ValueError("Usage: /skills preference <personal workflow preference>")
        result = remember_user_preference(note, llm_client=state.llm_client())
        _refresh_project_docs_context(console, announce=True, reason="user preference remembered")
        _print_json_block(console, "User Preference Saved", result, border_style="green")
        return
    raise ValueError("Usage: /skills [list|root|refresh|context|explain-plan|show|ingest|remember|preference]")


def _method_advice_query_from_raw(raw: str) -> tuple[str, str]:
    parts = shlex.split(raw)
    action = "show"
    query_parts: list[str] = []
    if len(parts) > 1 and parts[1].lower() in {"run", "write", "save", "check", "status"}:
        action = parts[1].lower()
        query_parts = parts[2:]
    else:
        query_parts = parts[1:]
    if action == "write":
        action = "run"
    if action == "status":
        action = "check"
    return action, " ".join(query_parts).strip()


def _method_advice_output_dir(path_value: str | None, *, prefix: str = "shell") -> Path:
    from .agent.conversations import ConversationStore, current_conversation
    token = datetime.now().strftime("%Y%m%d_%H%M%S")
    if thread_id := current_conversation():
        store = ConversationStore()
        base = store.source_workspace(thread_id, path_value) if path_value else store.output_root(thread_id)
        return base / "analysis" / "method_advisor" / f"{prefix}_{token}"
    return get_analysis_root(path_value or None, must_exist=False) / "method_advisor" / f"{prefix}_{token}"


def _profile_for_method_advice(path_value: str | None, state: ShellState) -> ProjectProfile | None:
    if not path_value:
        return None
    try:
        return scan_project_profile(path_value, fasta_path=state.fasta_path)
    except Exception:
        return None


def _show_method_advice(console: Any, state: ShellState, *, query: str = "", write_report: bool = False) -> None:
    sources = _state_sources(state)
    if sources:
        if write_report:
            summaries = []
            for source in sources:
                profile = _profile_for_method_advice(source.path, state)
                summaries.append(
                    write_method_advice_report(
                        output_dir=_method_advice_output_dir(source.path, prefix=source.name),
                        query=query,
                        input_path=source.path,
                        profile=profile,
                    )
                )
            _invalidate_cached_state(state)
            _print_json_block(console, "Method Advice Reports", {"reports": summaries}, border_style="green")
            return
        blocks: list[str] = []
        for source in sources:
            profile = _profile_for_method_advice(source.path, state)
            advice = recommend_liquid_biopsy_methods(
                query=query,
                input_path=source.path,
                profile=profile,
                limit=10,
            )
            blocks.append(f"Source: {source.name}\n" + "\n".join(format_method_advice_lines(advice, max_methods=8)))
        _print_lines_block(console, "Liquid-Biopsy Method Advice", "\n\n".join(blocks).splitlines(), border_style="yellow")
        return

    profile = _profile_for_method_advice(state.active_path, state)
    if write_report:
        summary = write_method_advice_report(
            output_dir=_method_advice_output_dir(state.active_path, prefix="shell"),
            query=query,
            input_path=state.active_path,
            profile=profile,
        )
        _invalidate_cached_state(state)
        _print_json_block(console, "Method Advice Report", summary, border_style="green")
        return
    advice = recommend_liquid_biopsy_methods(
        query=query,
        input_path=state.active_path,
        profile=profile,
        limit=10,
    )
    _print_lines_block(console, "Liquid-Biopsy Method Advice", format_method_advice_lines(advice, max_methods=8), border_style="yellow")


def _handle_methods_command(console: Any, state: ShellState, raw: str) -> None:
    action, query = _method_advice_query_from_raw(raw)
    if action not in {"show", "run", "check"}:
        raise ValueError("Usage: /methods [query] | /methods run [query] | /methods check [query]")
    _show_method_advice(console, state, query=query, write_report=(action == "run"))


def _external_tool_status_lines(tool: str | None = None, *, limit: int = 80) -> list[str]:
    statuses = [external_tool_status(tool)] if tool else list_external_tool_statuses()
    lines = ["Liquid-biopsy external tool runtimes:"]
    for status in statuses[:limit]:
        missing = ", ".join(status.missing[:4]) if status.missing else "none"
        mode = "auto-installable" if status.auto_installable else "manual"
        lines.append(
            f"- {status.key} ({status.title}): installed={status.installed} ready={status.ready} "
            f"[{status.runtime_kind}, {mode}] missing={missing}"
        )
        if status.cannot_auto_install_reason:
            lines.append(f"  install limit: {status.cannot_auto_install_reason}")
        if status.reimplementation_candidate:
            lines.append("  reimplementation candidate: yes")
        if status.compatibility_proxy_cli:
            lines.append(f"  internal compatibility proxy: {status.compatibility_proxy_cli}")
    return lines


def _external_tool_key_from_text(text: str) -> str | None:
    lowered = str(text or "").lower()
    matches: list[str] = []
    for spec in list_external_tool_specs():
        aliases = {spec.key.lower(), spec.key.lower().replace("_", "-"), spec.title.lower()}
        aliases.update(method_key.lower() for method_key in spec.method_keys)
        if any(alias and alias in lowered for alias in aliases):
            matches.append(spec.key)
    unique = list(dict.fromkeys(matches))
    return unique[0] if len(unique) == 1 else None


def _looks_like_external_tool_status_request(text: str) -> bool:
    lowered = str(text or "").lower()
    if not lowered:
        return False
    status_intent = any(
        token in lowered
        for token in (
            "external runtime",
            "tool runtime",
            "tools status",
            "tool status",
            "installed locally",
            "locally installed",
            "callable",
            "can you call",
            "runtime installed",
            "smoke test",
            "烟测",
            "可调用",
            "本地安装",
        )
    )
    if status_intent:
        return True
    return _external_tool_key_from_text(text) is not None and any(
        token in lowered for token in ("installed", "status", "callable", "ready", "missing", "dependency", "dependencies")
    )


def _maybe_handle_natural_tools_request(console: Any, state: ShellState, text: str) -> bool:
    _ = state
    if not _looks_like_external_tool_status_request(text):
        return False
    lowered = text.lower()
    tool = _external_tool_key_from_text(text)
    if "smoke" in lowered or "烟测" in lowered:
        if tool is None:
            _print_info(console, "Please name exactly one tool for a smoke test, for example `/tools smoke purecn`.")
            return True
        _handle_tools_command(console, state, f"/tools smoke {tool}")
        return True
    _print_lines_block(console, "External Tool Runtimes", _external_tool_status_lines(tool), border_style="yellow")
    if any(token in lowered for token in ("install", "安装")):
        _print_info(console, "Installation is explicit: use `/tools bootstrap --execute` for core runtimes, or `/tools install <tool> --execute` for one runtime.")
    return True


def _looks_like_copywriter_proxy_request(text: str) -> bool:
    lowered = str(text or "").lower()
    if "copywriter" not in lowered:
        return False
    proxy_intent = any(token in lowered for token in ("proxy", "fallback", "internal", "reimplement", "reimplementation", "复现", "替代"))
    cnv_intent = any(token in lowered for token in ("cnv", "copy number", "off-target", "bin-count", "bins", "拷贝数"))
    run_intent = any(token in lowered for token in ("run", "start", "analyze", "analyse", "process", "执行", "运行", "分析"))
    return run_intent and (proxy_intent or cnv_intent)


def _extract_exclude_regions_from_text(text: str) -> str | None:
    patterns = (
        r"(?:exclude|excluding|without|remove|mask)\s+(?:regions?|targets?|peaks?)?\s*[:=]?\s*([^\s,;]+)",
        r"(?:排除|去除|屏蔽)\s*[:：]?\s*([^\s,;]+)",
    )
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            candidate = match.group(1).strip("'\" ")
            if candidate:
                return candidate
    return None


def _maybe_handle_natural_copywriter_proxy_request(console: Any, state: ShellState, text: str) -> bool:
    if not _looks_like_copywriter_proxy_request(text):
        return False
    if not state.active_path:
        _print_info(
            console,
            "To run the CopywriteR-like CNV proxy, first set a dataset/input path with `/use <path>` or run "
            "`liquid-agent copywriter-proxy --input <interval_or_bin_dir> --output-dir <output_dir> --exclude-regions <targets_or_peaks.bed>`.",
        )
        return True
    output_dir = get_analysis_root(dataset_root=state.active_path) / "copywriter_like_cnv_proxy"
    exclude_regions = _extract_exclude_regions_from_text(text)
    try:
        summary = run_copywriter_like_cnv_proxy(
            input_path=state.active_path,
            output_dir=output_dir,
            exclude_regions=exclude_regions,
        )
    except Exception as exc:
        _print_info(
            console,
            "I could not run the CopywriteR-like proxy from the active path yet. "
            f"Reason: {exc}. If the input is not an interval/bin-count directory, provide a more specific folder or use "
            "`liquid-agent copywriter-proxy --input <interval_or_bin_dir> --output-dir <output_dir>`.",
        )
        return True
    _print_json_block(console, "CopywriteR-like CNV Proxy", summary, border_style="green")
    return True


def _handle_tools_command(console: Any, state: ShellState, raw: str) -> None:
    _ = state
    try:
        parts = shlex.split(raw)
    except ValueError as exc:
        raise ValueError(f"Could not parse /tools command: {exc}") from exc
    if not parts or parts[0] != "/tools":
        raise ValueError("Usage: /tools [status [tool]] | /tools bootstrap [core|all] [--execute] | /tools install <tool> [--execute] | /tools smoke <tool> | /tools run <tool> -- <args>")
    action = parts[1] if len(parts) > 1 else "status"
    if action == "status":
        tool = parts[2] if len(parts) > 2 else None
        _print_lines_block(console, "External Tool Runtimes", _external_tool_status_lines(tool), border_style="yellow")
        return
    if action == "bootstrap":
        profile = "core"
        for part in parts[2:]:
            if part in {"core", "all"}:
                profile = part
        execute = "--execute" in parts[2:]
        skip_smoke = "--skip-smoke" in parts[2:]
        result = bootstrap_external_tools(profile=profile, execute=execute, smoke=not skip_smoke)
        _print_json_block(console, "External Tool Bootstrap" if execute else "External Tool Bootstrap Dry Run", result, border_style="green" if execute else "yellow")
        return
    if action == "report":
        output_dir = parts[2] if len(parts) > 2 else str(get_analysis_root() / "external_tools")
        summary = write_external_tool_status_report(output_dir)
        _print_json_block(console, "External Tool Status Report", summary, border_style="green")
        return
    if action == "install":
        if len(parts) < 3:
            raise ValueError("Usage: /tools install <tool> [--execute]")
        tool = parts[2]
        execute = "--execute" in parts[3:]
        result = install_external_tool(tool, execute=execute)
        _print_json_block(console, "External Tool Install" if execute else "External Tool Install Dry Run", result, border_style="green" if execute else "yellow")
        return
    if action == "smoke":
        if len(parts) < 3:
            raise ValueError("Usage: /tools smoke <tool>")
        result = smoke_external_tool(parts[2])
        _print_json_block(console, "External Tool Smoke Test", result, border_style="green")
        return
    if action == "run":
        if len(parts) < 4:
            raise ValueError("Usage: /tools run <tool> -- <args>")
        tool = parts[2]
        args = tuple(parts[3:])
        if args and args[0] == "--":
            args = args[1:]
        result = run_external_tool_command(tool, args)
        _print_json_block(console, "External Tool Run", result, border_style="green" if result.get("executed") else "red")
        return
    raise ValueError("Usage: /tools [status [tool]] | /tools bootstrap [core|all] [--execute] | /tools install <tool> [--execute] | /tools smoke <tool> | /tools run <tool> -- <args>")


def _looks_like_method_advice_run_request(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not _wants_method_advice(text):
        return False
    return any(
        token in lowered
        for token in (
            "method advisor",
            "method advice",
            "method report",
            "tool advice",
            "tool report",
            "compare methods",
            "compare tools",
            "generate method",
            "write method",
            "save method",
            "check method",
            "方法建议",
            "方法报告",
            "工具建议",
            "工具报告",
        )
    ) and any(
        token in lowered
        for token in (
            "run",
            "write",
            "save",
            "generate",
            "create",
            "check",
            "compare",
            "生成",
            "写",
            "保存",
            "检查",
            "比较",
        )
    )


def _print_info(console: Any, message: str) -> None:
    if console is None or Panel is None:
        print(message)
        return
    console.print(Panel(message, border_style="green", style=_theme_palette()["panel_style"]))


def _print_error(console: Any, message: str) -> None:
    if console is None or Panel is None:
        print(message, file=sys.stderr)
        return
    console.print(Panel(message, border_style="red", style=_theme_palette()["panel_style"]))


def _print_progress_line(console: Any, message: str, *, style: str = "cyan") -> None:
    if console is None or Text is None:
        print(message)
        return
    console.print(Text(message, style=style))


def _build_blood_progress_reporter(console: Any):
    def reporter(payload: dict[str, Any]) -> None:
        event = str(payload.get("event") or "").strip().lower()
        if event == "stage":
            stage = str(payload.get("stage") or "").strip().lower()
            if stage == "preparing_encoder":
                lines = [
                    str(payload.get("message") or "Preparing encoder."),
                    f"signal={payload.get('signal') or 'cfdna'}",
                    f"encoder={payload.get('encoder') or payload.get('model_key') or '<unset>'}",
                    f"files={payload.get('files_total') or '?'}",
                    f"output={payload.get('output_dir') or '<unset>'}",
                ]
                _print_info(console, "\n".join(lines))
                return
            if stage == "materialize_alignment_fragments":
                _print_info(
                    console,
                    "\n".join(
                        [
                            str(payload.get("message") or "Materializing alignments."),
                            f"files={payload.get('files_total') or '?'}",
                            f"output={payload.get('output_dir') or '<unset>'}",
                        ]
                    ),
                )
                return
            if stage == "encoding_files":
                _print_info(
                    console,
                    "\n".join(
                        [
                            str(payload.get("message") or "Encoding files."),
                            f"items={payload.get('items_total') or payload.get('files_total') or '?'}",
                            f"output={payload.get('output_dir') or '<unset>'}",
                        ]
                    ),
                )
                return
            if stage == "saving_outputs":
                _print_info(console, str(payload.get("message") or "Saving outputs."))
                return
            if stage == "rollback":
                rollback = payload.get("rollback") or {}
                lines = [
                    str(payload.get("message") or "Moved partial outputs aside before recovery."),
                    f"moved={rollback.get('moved_count') or 0}",
                ]
                if rollback.get("manifest"):
                    lines.append(f"manifest={rollback.get('manifest')}")
                _print_info(console, "\n".join(lines))
                return
        if event == "item":
            current = payload.get("current")
            total = payload.get("total")
            sample_id = str(payload.get("sample_id") or "").strip()
            source_file = str(payload.get("source_file") or "").strip()
            status = str(payload.get("status") or "unknown").strip()
            detail_bits: list[str] = [f"[run] {current}/{total}"]
            if sample_id:
                detail_bits.append(f"sample_id={sample_id}")
            elif source_file:
                detail_bits.append(f"file={source_file}")
            detail_bits.append(f"status={status}")
            if payload.get("feature_dim") is not None:
                detail_bits.append(f"dim={payload.get('feature_dim')}")
            if payload.get("num_intervals_used") is not None:
                detail_bits.append(f"intervals={payload.get('num_intervals_used')}")
            if payload.get("n_rows") is not None:
                detail_bits.append(f"rows={payload.get('n_rows')}")
            if payload.get("n_variants") is not None:
                detail_bits.append(f"variants={payload.get('n_variants')}")
            if payload.get("n_annotated_variants") is not None:
                detail_bits.append(f"annotated={payload.get('n_annotated_variants')}")
            if payload.get("error_msg"):
                detail_bits.append(str(payload.get("error_msg")))
            line_style = "red" if status == "error" else "green" if status in {"ok", "skipped_existing"} else "cyan"
            _print_progress_line(console, " | ".join(detail_bits), style=line_style)
            return
        if event == "done":
            summary = payload.get("summary") or {}
            status_counts = payload.get("status_counts") or summary.get("status_counts") or {}
            lines = [str(payload.get("message") or "Execution finished.")]
            if summary.get("files_processed") is not None:
                lines.append(f"files_processed={summary.get('files_processed')}")
            if summary.get("samples_processed") is not None:
                lines.append(f"samples_processed={summary.get('samples_processed')}")
            if status_counts:
                counts_text = ", ".join(f"{key}={value}" for key, value in sorted(status_counts.items()))
                lines.append(f"status_counts={counts_text}")
            if summary.get("output_dir"):
                lines.append(f"output={summary.get('output_dir')}")
            _print_info(console, "\n".join(lines))
    return reporter


def _clear_screen(console: Any) -> None:
    if console is None:
        os.system("clear")
        return
    console.clear()


def _set_llm(state: ShellState, provider: str, model: str | None = None) -> str:
    previous_provider = state.llm_provider
    meta = describe_llm_provider(provider)
    provider_name = str(meta.get("provider") or provider)
    saved_provider = get_saved_provider_settings(provider_name)
    state.llm_provider = provider_name
    state.llm_model = model or str(saved_provider.get("model") or meta.get("default_model") or "") or None
    state.llm_base_url = str(saved_provider.get("base_url") or meta.get("base_url") or "") or None
    state.llm_model_path = str(saved_provider.get("model_path") or "") or None
    if previous_provider != state.llm_provider:
        state.llm_api_key = None
    if state.llm_provider != "local_llama_cpp":
        state.llm_model_path = None
    if state.llm_provider == "none":
        state.llm_model = None
        state.llm_base_url = None
        state.llm_model_path = None
    _invalidate_cached_state(state)
    return state.llm_provider or "none"


def _save_llm_state(state: ShellState) -> Path:
    payload = build_llm_settings_payload(
        provider=state.llm_provider or "none",
        model=state.llm_model or "",
        base_url=state.llm_base_url or "",
        model_path=state.llm_model_path or "",
        api_key="",
    )
    return save_llm_settings(payload)


def _invalidate_cached_state(state: ShellState) -> None:
    state.assistant_profile = None
    state.assistant_plan = None
    state.blood_profile = None
    state.blood_plan = None


def _state_sources(state: ShellState) -> list[DatasetSource]:
    return active_sources_from_state(state.active_path, state.data_sources)


def _set_state_sources(state: ShellState, sources: list[DatasetSource]) -> None:
    state.data_sources = [source_to_dict(source) for source in dedupe_sources(sources)]


def _has_multiple_sources(state: ShellState) -> bool:
    return len(_state_sources(state)) > 1


def _source_count_label(state: ShellState) -> str:
    count = len(_state_sources(state))
    if count == 0:
        return "0"
    return f"{count} ({'joint' if count > 1 else 'single'})"


def _infer_topic_from_text(text: str) -> str | None:
    lowered = str(text or "").lower()
    if _wants_method_advice(text):
        return "methods"
    if any(
        token in lowered
        for token in (
            "what exactly you can do",
            "what exactly can you do",
            "what can you do",
            "what do you do",
            "functions you have",
            "introducing for the functions",
            "introduction to the functions",
            "each chapter",
            "all chapters",
            "project functions",
        )
    ):
        return "project"
    if any(token in lowered for token in ("cfdna", "fragmentomics", "cnv", "vaf", "raw-signal")):
        return "cfdna"
    if any(token in lowered for token in ("preprocess", "preprocessing", "strict somatic", "gc-corrected", "matched normal")):
        return "preprocessing"
    if any(token in lowered for token in ("blood", "cfchip", "cfmedip", "lpwgs", "encoder", "liquid biopsy")):
        return "blood"
    if any(token in lowered for token in ("document", "docs", "readme", "guide", "manual")):
        return "docs"
    return None


def _set_recommended_task(state: ShellState, *, task_key: str | None, title: str | None, mode: str | None) -> None:
    state.current_recommended_task_key = task_key or None
    state.current_recommended_task_title = title or None
    state.current_recommended_mode = mode or None


def _remember_assistant_plan(state: ShellState, plan: AssistantPlan) -> None:
    task = _assistant_find_task(plan, None)
    if task is None:
        _set_recommended_task(state, task_key=None, title=None, mode=None)
        return
    _set_recommended_task(state, task_key=task.key, title=task.title, mode="assistant")


def _remember_blood_plan(state: ShellState) -> None:
    _set_recommended_task(state, task_key="blood_encoding", title="Encode Blood Signals", mode="blood")


def _summarize_result_for_state(summary: dict[str, Any] | None) -> str | None:
    if not isinstance(summary, dict):
        return None
    bits: list[str] = []
    if summary.get("task") == "prepare_dataset_archives" or summary.get("archive_count") is not None:
        bits.append(
            "archives="
            + ", ".join(
                [
                    f"count={int(summary.get('archive_count') or 0)}",
                    f"extracted={int(summary.get('extracted_files') or 0)}",
                    f"skipped={int(summary.get('skipped_members') or 0)}",
                ]
            )
        )
    if summary.get("output_dir"):
        bits.append(f"output={summary.get('output_dir')}")
    if summary.get("status_counts"):
        counts = summary.get("status_counts") or {}
        if isinstance(counts, dict):
            bits.append("status_counts=" + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if summary.get("analysis_modules"):
        bits.append("analysis=" + ", ".join(str(v) for v in summary.get("analysis_modules") or []))
    if summary.get("visualisation_modules"):
        bits.append("visualisation=" + ", ".join(str(v) for v in summary.get("visualisation_modules") or []))
    if summary.get("raw_signal_modules"):
        bits.append("raw=" + ", ".join(str(v) for v in summary.get("raw_signal_modules") or []))
    if summary.get("top_methods"):
        bits.append("methods=" + ", ".join(str(v) for v in summary.get("top_methods") or []))
    if summary.get("summary_excerpt") and not any(bit.startswith("methods=") for bit in bits):
        bits.append(str(summary.get("summary_excerpt")))
    if summary.get("exported_encoder_dir"):
        bits.append(f"exported_encoder={summary.get('exported_encoder_dir')}")
    return "; ".join(bits) if bits else None


def _autopilot_working_note_lines(lines: list[str], *, max_lines: int = 3, max_chars: int = 320) -> list[str]:
    clean_lines: list[str] = []
    for value in lines:
        text = re.sub(r"\s+", " ", str(value or "")).strip()
        if not text:
            continue
        text = re.sub(r"(?i)\bchain[- ]of[- ]thought\b", "decision summary", text)
        text = re.sub(r"(?i)\bhidden reasoning\b", "decision summary", text)
        text = re.sub(r"(?i)\bprivate reasoning\b", "decision summary", text)
        text = re.sub(r"(?i)^(thought|reasoning)\s*:\s*", "Decision summary: ", text)
        if len(text) > max_chars:
            text = text[: max_chars - 3].rstrip() + "..."
        if text and text not in clean_lines:
            clean_lines.append(text)
        if len(clean_lines) >= max_lines:
            break
    return clean_lines


def _show_autopilot_trace(console: Any, lines: list[str]) -> None:
    safe_lines = _autopilot_working_note_lines(lines)
    if not safe_lines:
        return
    _print_lines_block(console, "Autopilot Working Notes", [f"- {line}" for line in safe_lines], border_style="magenta")


def _emit_autopilot_working_note(
    console: Any,
    emit: Callable[[dict[str, Any]], None],
    lines: list[str],
) -> list[str]:
    safe_lines = _autopilot_working_note_lines(lines)
    if not safe_lines:
        return []
    _show_autopilot_trace(console, safe_lines)
    emit({"kind": "working_note", "lines": safe_lines})
    return safe_lines


def _autopilot_profile_snapshot_lines(profile: ProjectProfile) -> list[str]:
    lines: list[str] = []
    if profile.preprocessing_summary_files:
        lines.append("Preprocessing outputs already exist, so raw cleanup does not need to be repeated unless a later step proves they are incompatible.")
    elif profile.blood_candidates:
        lines.append("Raw blood-biopsy inputs are still present without reusable preprocessing outputs.")
    if profile.cfdna_feature_dirs or profile.blood_feature_dirs:
        lines.append("Reusable blood/cfDNA feature stores are already available.")
    if profile.cfdna_analysis_summary_files:
        lines.append("At least one standard cfDNA analysis summary already exists.")
    if profile.visualization_summary_files:
        lines.append("At least one standard cfDNA visualisation summary already exists.")
    if profile.cfdna_raw_signal_analysis_summary_files or profile.cfdna_raw_signal_summary_files:
        lines.append("Some raw-signal downstream outputs already exist.")
    if profile.method_advice_files:
        lines.append("A liquid-biopsy method-advice report already exists, so later steps can cite recommended external tools and internal fallbacks.")
    return lines[:4]


def _autopilot_next_hint(task_key: str) -> str | None:
    mapping = {
        "prepare_dataset_archives": "After archive preparation, I will rescan immediately and continue into preprocessing, cfDNA analysis, visualisation, and reporting from the extracted files.",
        "blood_preprocessing": "After preprocessing, the next likely step is blood encoding or direct downstream cfDNA analysis if reusable summaries are now sufficient.",
        "blood_encoding": "After encoding, the next likely steps are downstream cfDNA analysis and feature-space visualisation.",
        "cohort_pipeline": "After the cohort pipeline, the next likely step is reviewing generated fragmentomics, CNV, and report outputs.",
        "cfdna_analysis": "After numeric analysis, the next likely step is visualisation or a final project review.",
        "cfdna_visualization": "After plotting, the next likely step is the final review/report pass unless raw-signal work is still missing.",
        "cfdna_raw_signal_analysis": "After raw-signal numeric summaries, the next likely step is raw-signal visualisation or final review.",
        "cfdna_raw_signal_visualization": "After raw-signal plots, the next likely step is a second-pass browser-track comparison or the final review/report pass.",
        "cfdna_browser_track_comparison": "After browser-track comparison, the next likely step is an integrated report or a label-aware follow-up if metadata is added.",
        "liquid_biopsy_method_advisor": "After method advice, the next likely step is to run the feasible internal analysis route and keep optional external tools as documented follow-ups unless they are installed.",
    }
    return mapping.get(task_key)


def _autopilot_score_task(
    task: AssistantTask,
    *,
    profile: ProjectProfile,
    executed_keys: set[str],
) -> tuple[int, int, str]:
    score = 500
    if task.key == "prepare_dataset_archives":
        score = 0 if profile.compressed_archives and not profile.blood_candidates else 210
    elif task.key == "blood_preprocessing":
        score = 10 if profile.blood_candidates and not profile.preprocessing_summary_files else 200
    elif task.key == "blood_encoding":
        has_features = bool(profile.cfdna_feature_dirs or profile.blood_feature_dirs)
        score = 20 if profile.blood_candidates and not has_features else 220
    elif task.key == "cohort_pipeline":
        score = 30 if profile.blood_candidates and not profile.cohort_summary_files else 260
    elif task.key == "cfdna_analysis":
        has_analysis_ready_assets = bool(
            profile.cfdna_feature_dirs
            or profile.blood_feature_dirs
            or profile.frag_dirs
            or profile.meth_summary_files
            or profile.cnv_dirs
            or profile.preprocessed_bin_dirs
            or profile.region_signal_tables
        )
        score = 40 if has_analysis_ready_assets and not profile.cfdna_analysis_summary_files else 240
    elif task.key == "cfdna_visualization":
        has_viz_ready_assets = bool(
            profile.cfdna_feature_dirs
            or profile.blood_feature_dirs
            or profile.frag_dirs
            or profile.meth_summary_files
            or profile.cnv_dirs
            or profile.preprocessed_bin_dirs
            or profile.region_signal_tables
        )
        score = 50 if has_viz_ready_assets and not profile.visualization_summary_files else 250
    elif task.key == "cfdna_raw_signal_analysis":
        has_raw_assets = bool(
            profile.frag_dirs
            or profile.cnv_dirs
            or profile.coverage_inputs
            or profile.variant_inputs
            or profile.region_signal_tables
            or profile.end_motif_tables
            or profile.browser_track_inputs
        )
        score = 60 if has_raw_assets and not profile.cfdna_raw_signal_analysis_summary_files else 280
    elif task.key == "cfdna_raw_signal_visualization":
        has_raw_assets = bool(
            profile.frag_dirs
            or profile.cnv_dirs
            or profile.coverage_inputs
            or profile.variant_inputs
            or profile.region_signal_tables
            or profile.end_motif_tables
            or profile.browser_track_inputs
        )
        score = 70 if has_raw_assets and not profile.cfdna_raw_signal_summary_files else 290
    elif task.key == "cfdna_browser_track_comparison":
        has_first_pass_browser_outputs = bool(
            getattr(profile, "cfdna_raw_signal_analysis_summary_files", [])
            or getattr(profile, "cfdna_raw_signal_summary_files", [])
        )
        has_completed_comparison = bool(getattr(profile, "cfdna_browser_track_comparison_summary_files", []))
        score = 75 if has_first_pass_browser_outputs and not has_completed_comparison else 295
    elif task.key == "liquid_biopsy_method_advisor":
        has_method_relevant_assets = bool(
            profile.blood_candidates
            or profile.frag_dirs
            or profile.meth_summary_files
            or profile.cnv_dirs
            or profile.coverage_inputs
            or profile.preprocessed_bin_dirs
            or profile.variant_inputs
            or profile.region_signal_tables
            or profile.end_motif_tables
            or profile.browser_track_inputs
        )
        score = 80 if has_method_relevant_assets and not profile.method_advice_files else 300
    executed_bias = 1 if task.key in executed_keys else 0
    return score, executed_bias, task.key


def _deterministic_autopilot_choice(
    candidates: list[AssistantTask],
    *,
    profile: ProjectProfile,
    executed_keys: set[str],
    recommended_task_key: str | None = None,
) -> tuple[AssistantTask, list[str]]:
    signal_recommended = None
    if recommended_task_key:
        for task in candidates:
            if task.key != recommended_task_key:
                continue
            signal_context = " ".join([task.rationale, *task.notes]).lower()
            if "content-derived result signal" in signal_context or "signal-aware query" in signal_context:
                signal_recommended = task
                break
    ranked = sorted(candidates, key=lambda task: _autopilot_score_task(task, profile=profile, executed_keys=executed_keys))
    chosen = signal_recommended or ranked[0]
    trace = _autopilot_profile_snapshot_lines(profile)
    if signal_recommended is not None:
        trace.append(
            f"I will run `{chosen.title}` next because the latest result evaluation produced content-derived result signals that point to this follow-up."
        )
    else:
        trace.append(f"I will run `{chosen.title}` next because it is the earliest missing step that is both feasible and scientifically useful with the current outputs.")
    next_hint = _autopilot_next_hint(chosen.key)
    if next_hint:
        trace.append(next_hint)
    return chosen, trace


def _llm_autopilot_choice(
    *,
    state: ShellState,
    plan: AssistantPlan,
    profile: ProjectProfile,
    candidates: list[AssistantTask],
    executed_runs: list[dict[str, Any]],
    failed_runs: list[dict[str, Any]],
    deterministic_choice: AssistantTask,
    deterministic_trace: list[str],
) -> tuple[AssistantTask, list[str]]:
    client = state.llm_client()
    if not client.enabled or len(candidates) <= 1:
        return deterministic_choice, deterministic_trace
    payload = {
        "goal": plan.goal or state.assistant_goal or "Automatic end-to-end dataset analysis",
        "current_phase": state.current_phase,
        "dataset_name": profile.dataset_name,
        "profile_snapshot": _autopilot_profile_snapshot_lines(profile),
        "executed_runs": executed_runs[-6:],
        "failed_runs": failed_runs[-4:],
        "candidates": [
            {
                "key": task.key,
                "title": task.title,
                "rationale": task.rationale,
                "notes": list(task.notes[:3]),
            }
            for task in candidates
        ],
        "deterministic_default": {
            "key": deterministic_choice.key,
            "title": deterministic_choice.title,
            "trace": deterministic_trace,
        },
    }
    prompt = (
        "You are selecting the next task for an end-to-end biomedical workflow autopilot. "
        "Choose exactly one task from the candidate list. "
        "Prefer the next scientifically sensible step based on the current outputs, not a generic fixed order. "
        "Return JSON only with keys: task_key, trace_lines. "
        "trace_lines must be a list of 2 or 3 short user-facing decision-summary sentences. "
        "Do not reveal hidden chain-of-thought. "
        "Keep the trace grounded in the observed project state.\n"
        + json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    )
    parsed = safe_parse_json(client.complete(summary_prompt(
        "Choose one scientifically appropriate task key from candidates based on the local output inventory and the user's goal. Return JSON task_key and trace_lines (two short decision summaries). Do not infer clinical conclusions from an inventory.",
        context={"candidates": payload["candidates"], "data_state": build_liquid_biopsy_data_state(profile)}, message=plan.goal or state.assistant_goal)))
    if not isinstance(parsed, dict):
        return deterministic_choice, deterministic_trace
    task_key = str(parsed.get("task_key") or "").strip()
    chosen = next((task for task in candidates if task.key == task_key), None)
    if chosen is None:
        return deterministic_choice, deterministic_trace
    trace_lines = [str(line).strip() for line in (parsed.get("trace_lines") or []) if str(line).strip()]
    if not trace_lines:
        trace_lines = deterministic_trace
    next_hint = _autopilot_next_hint(chosen.key)
    if next_hint and len(trace_lines) < 3:
        trace_lines.append(next_hint)
    return chosen, trace_lines[:4]


def _remember_task_result(state: ShellState, *, task_key: str, task_title: str | None, summary: dict[str, Any] | None) -> None:
    state.last_completed_task_key = task_key
    state.last_completed_task_title = task_title or task_key
    state.last_result_excerpt = _summarize_result_for_state(summary)
    state.last_blocker = None
    state.current_phase = "review"
    _set_recommended_task(state, task_key=None, title=None, mode=None)


def _remember_task_failure(state: ShellState, failure: dict[str, Any] | None) -> None:
    if isinstance(failure, dict):
        message = str(failure.get("message") or "").strip()
        category = str(failure.get("category") or "unknown").strip()
        state.last_blocker = f"{category}: {message}" if message else category
    else:
        state.last_blocker = "unknown failure"
    state.current_phase = "blocked"


def _session_runtime_snapshot(state: ShellState) -> str:
    payload = {
        "current_topic": state.current_topic,
        "current_phase": state.current_phase,
        "recommended_task_key": state.current_recommended_task_key,
        "recommended_task_title": state.current_recommended_task_title,
        "recommended_task_mode": state.current_recommended_mode,
        "last_completed_task_key": state.last_completed_task_key,
        "last_completed_task_title": state.last_completed_task_title,
        "last_result_excerpt": state.last_result_excerpt,
        "last_blocker": state.last_blocker,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def _has_recommended_task_followup_intent(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    if any(
        marker in lowered
        for marker in (
            "how do i",
            "how can i",
            "what is",
            "what's",
            "which command",
            "help me",
            "怎么",
            "如何",
        )
    ):
        return False
    return any(
        token in lowered
        for token in (
            "run that",
            "run it",
            "run the standard one",
            "run the recommended one",
            "do that",
            "do it",
            "start that",
            "start it",
            "execute that",
            "execute it",
            "用那个",
            "跑那个",
            "运行那个",
            "执行那个",
            "开始那个",
        )
    )


_OUTPUT_ROOT_ENV_MAP = {
    "models": (MODELS_ROOT_ENV,),
    "experiments": (EXPERIMENTS_ROOT_ENV,),
    "analysis": (ANALYSIS_ROOT_ENV,),
    "preprocessing": (PREPROCESSING_ROOT_ENV,),
    "visualisation": (VISUALISATION_ROOT_ENV, VISUALIZATION_ROOT_ENV),
    "visualization": (VISUALISATION_ROOT_ENV, VISUALIZATION_ROOT_ENV),
}


def _clear_output_root_env(kind: str) -> None:
    for env_name in _OUTPUT_ROOT_ENV_MAP[kind]:
        os.environ.pop(env_name, None)


def _set_output_root(state: ShellState, kind: str, raw_path: str) -> str:
    if kind not in _OUTPUT_ROOT_ENV_MAP:
        raise ValueError("Output kind must be one of: models, experiments, analysis, preprocessing, visualisation.")
    token = raw_path.strip()
    if token.lower() in {"off", "clear", "none"}:
        _clear_output_root_env(kind)
        _invalidate_cached_state(state)
        return "<default>"
    resolved = resolve_data_path(token, path_kind=f"{kind} root", must_exist=False)
    primary_env = _OUTPUT_ROOT_ENV_MAP[kind][0]
    for env_name in _OUTPUT_ROOT_ENV_MAP[kind][1:]:
        os.environ.pop(env_name, None)
    os.environ[primary_env] = str(resolved)
    _invalidate_cached_state(state)
    return str(resolved)


def _show_output_roots(console: Any, state: ShellState) -> None:
    active_hint = state.active_path or None
    rows = [
        ("models", str(get_models_root(must_exist=False)), MODELS_ROOT_ENV),
        ("experiments", str(get_experiments_root(active_hint, must_exist=False)), EXPERIMENTS_ROOT_ENV),
        ("analysis", str(get_analysis_root(active_hint, must_exist=False)), ANALYSIS_ROOT_ENV),
        ("preprocessing", str(get_preprocessing_root(active_hint, must_exist=False)), PREPROCESSING_ROOT_ENV),
        ("visualisation", str(get_visualisation_root(active_hint, must_exist=False)), VISUALISATION_ROOT_ENV),
    ]
    lines = []
    for label, resolved, env_name in rows:
        raw_override = os.getenv(env_name)
        source = f"env:{env_name}" if raw_override else "default"
        lines.append(f"{label}: {resolved} ({source})")
    _print_lines_block(console, "Output Roots", lines, border_style="magenta")


def _set_active_path(state: ShellState, raw_path: str | Path) -> str:
    raw_value = str(raw_path).strip()
    if raw_value.lower() in {"off", "clear", "none"}:
        state.active_path = None
        state.data_sources = []
        _invalidate_cached_state(state)
        return "<unset>"
    resolved = resolve_data_path(raw_value, path_kind="shell active path", must_exist=True)
    state.active_path = str(resolved)
    _set_state_sources(state, discover_dataset_sources(resolved, fasta_path=state.fasta_path))
    _invalidate_cached_state(state)
    return str(resolved)


def _set_active_paths(state: ShellState, raw_paths: list[str]) -> str:
    if not raw_paths:
        raise ValueError("Usage: /use <path> [path2 ...]")
    if len(raw_paths) == 1:
        return _set_active_path(state, raw_paths[0])
    sources: list[DatasetSource] = []
    for raw_path in raw_paths:
        sources.extend(discover_dataset_sources(raw_path, fasta_path=state.fasta_path))
    sources = dedupe_sources(sources)
    if not sources:
        raise ValueError("No dataset source could be resolved from the provided paths.")
    _set_state_sources(state, sources)
    state.active_path = str(joint_workspace_root(sources))
    _invalidate_cached_state(state)
    return state.active_path


def _add_data_source(state: ShellState, raw_path: str) -> list[DatasetSource]:
    explicit_sources = dedupe_sources(list(state.data_sources or []))
    if explicit_sources:
        existing = explicit_sources
    else:
        existing = [
            source
            for source in _state_sources(state)
            if source.origin != "active_path" or Path(source.path).exists()
        ]
    discovered = discover_dataset_sources(raw_path, fasta_path=state.fasta_path)
    combined = dedupe_sources([*existing, *discovered])
    _set_state_sources(state, combined)
    if len(combined) == 1:
        state.active_path = combined[0].path
    else:
        state.active_path = str(joint_workspace_root(combined, active_path=state.active_path))
    _invalidate_cached_state(state)
    return discovered


def _remove_data_source(state: ShellState, selector: str) -> DatasetSource | None:
    updated, removed = remove_source(_state_sources(state), selector)
    if removed is None:
        return None
    _set_state_sources(state, updated)
    if not updated:
        state.active_path = None
    elif len(updated) == 1:
        state.active_path = updated[0].path
    else:
        state.active_path = str(joint_workspace_root(updated, active_path=state.active_path))
    _invalidate_cached_state(state)
    return removed


def _show_sources(console: Any, state: ShellState) -> None:
    sources = _state_sources(state)
    if not sources:
        _print_info(console, "No data source is attached yet. Use `/use <path>` or `/sources add <path>`.")
        return
    if console is None or Table is None:
        print()
        print("Data sources:")
        for idx, source in enumerate(sources, start=1):
            print(f"{idx}. {source.name} [{source.source_id}] {source.path} ({source.origin})")
        print()
        return
    table = Table(title="Current Data Sources", box=None, pad_edge=False)
    table.add_column("#", style="bold cyan", no_wrap=True)
    table.add_column("Name", style="white")
    table.add_column("Source ID", style="magenta")
    table.add_column("Origin", style="green")
    table.add_column("Path", style="white")
    for idx, source in enumerate(sources, start=1):
        table.add_row(str(idx), source.name, source.source_id, source.origin, source.path)
    console.print(table)
    console.print()


def _artifact_kind(name: str, mime: str = "") -> str:
    suffix = Path(name).suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".svg"} or mime.startswith("image/"):
        return "figure"
    if suffix in {".csv", ".tsv", ".parquet"}:
        return "table"
    if suffix in {".md", ".txt"}:
        return "report"
    if suffix == ".json":
        return "json"
    return suffix.lstrip(".") or "file"


def _format_artifact_size(size_bytes: Any) -> str:
    try:
        value = float(size_bytes)
    except (TypeError, ValueError):
        return ""
    units = ("B", "KB", "MB", "GB")
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _result_paths_for_state(state: ShellState) -> list[str]:
    paths: list[str] = []
    seen: set[str] = set()
    for source in _state_sources(state):
        if not source.path:
            continue
        key = str(Path(source.path).expanduser())
        if key not in seen:
            seen.add(key)
            paths.append(key)
    if state.active_path:
        key = str(Path(state.active_path).expanduser())
        if key not in seen:
            paths.append(key)
    return paths


def _collect_results_for_state(state: ShellState) -> dict[str, Any] | None:
    paths = _result_paths_for_state(state)
    if not paths:
        return None
    payloads = [collect_results(dataset_path=path) for path in paths]
    if len(payloads) == 1:
        return payloads[0]
    merged = dict(payloads[0])
    merged["result_roots"] = [payload.get("dataset_resolved") for payload in payloads]
    artifacts_by_path: dict[str, dict[str, Any]] = {}
    for payload in payloads:
        for artifact in payload.get("artifacts", []) or []:
            rel_path = str(artifact.get("path") or "")
            if rel_path and rel_path not in artifacts_by_path:
                artifacts_by_path[rel_path] = artifact
    merged["artifacts"] = sorted(
        artifacts_by_path.values(),
        key=lambda item: (-float(item.get("modified_time") or 0.0), str(item.get("path") or "")),
    )
    return merged


def _show_results(console: Any, state: ShellState, *, limit: int = 30) -> None:
    payload = _collect_results_for_state(state)
    if payload is None:
        _print_error(console, "Set an active path first with /use <path>, or attach sources with /sources add <path>.")
        return
    artifacts = list(payload.get("artifacts") or [])
    shown = artifacts[: max(0, limit)] if limit else artifacts
    if not artifacts:
        _print_info(
            console,
            "No generated agent result artifacts found yet. Run `/autopilot`, `/run`, `/review`, or `/methods run` first.",
        )
        return
    if console is None or Table is None:
        print()
        print(f"Results for: {payload.get('dataset_resolved')}")
        for idx, item in enumerate(shown, start=1):
            kind = _artifact_kind(str(item.get("name") or ""), str(item.get("mime") or ""))
            size = _format_artifact_size(item.get("size_bytes"))
            print(f"{idx}. {item.get('name')} [{kind} {size}]")
            print(f"   {item.get('path')}")
        print()
        return
    table = Table(title=f"Results ({len(artifacts)} artifacts)", box=None, pad_edge=False)
    table.add_column("#", style="bold cyan", no_wrap=True)
    table.add_column("Artifact", style="white")
    table.add_column("Kind", style="magenta")
    table.add_column("Size", style="green")
    table.add_column("Path", style="white")
    for idx, item in enumerate(shown, start=1):
        table.add_row(
            str(idx),
            str(item.get("name") or ""),
            _artifact_kind(str(item.get("name") or ""), str(item.get("mime") or "")),
            _format_artifact_size(item.get("size_bytes")),
            str(item.get("path") or ""),
        )
    console.print(table)
    if len(shown) < len(artifacts):
        _print_info(console, f"Showing {len(shown)} of {len(artifacts)} artifacts. Use `/results 100` to show more.")
    else:
        console.print()


def _result_artifact_followup_prompt(artifact: dict[str, Any], question: str = "") -> str:
    name = str(artifact.get("name") or "artifact")
    path = str(artifact.get("path") or "")
    mime = str(artifact.get("mime") or "")
    kind = _artifact_kind(name, mime)
    lines = [
        "Liquid Agent result follow-up context.",
        "",
        question.strip() or "Review this Liquid Agent result and suggest the next useful analysis step.",
        "",
        f"Artifact name: {name}",
        f"Artifact path: {path}",
        f"Artifact kind: {kind}",
        f"Artifact MIME: {mime or 'unknown'}",
    ]
    lines.append("Use local tools for aggregate evidence; do not request file contents or individual records.")
    if kind == "figure":
        lines.append("")
        lines.append("This is a figure artifact. Use the filename, path, and current run context; do not invent visual details.")
    lines.append("")
    lines.append("Answer in concise Markdown with interpretation, caveats, and one concrete follow-up.")
    return "\n".join(lines)


def _extract_result_followup_field(text: str, field: str) -> str:
    prefix = f"{field}:"
    for line in str(text or "").splitlines():
        if line.strip().lower().startswith(prefix.lower()):
            return line.split(":", 1)[1].strip()
    return ""


def _compact_list_for_result_followup(value: Any, *, limit: int = 6) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        items = [str(key) for key in value.keys()]
    elif isinstance(value, (list, tuple, set)):
        items = [str(item) for item in value]
    else:
        text = str(value).strip()
        return text[:180]
    clean = [item for item in items if item]
    if not clean:
        return "none"
    suffix = "" if len(clean) <= limit else f", +{len(clean) - limit} more"
    return ", ".join(clean[:limit]) + suffix


def _load_json_result_excerpt(excerpt: str) -> Any | None:
    clean = "\n".join(
        line for line in str(excerpt or "").replace("```json", "").replace("```", "").splitlines()
        if "[excerpt truncated]" not in line.lower()
    ).strip()
    if not clean:
        return None
    try:
        return json.loads(clean)
    except Exception:
        pass
    starts = [index for index in (clean.find("{"), clean.find("[")) if index >= 0]
    if not starts:
        return None
    start = min(starts)
    end = max(clean.rfind("}"), clean.rfind("]"))
    if end <= start:
        return None
    try:
        return json.loads(clean[start : end + 1])
    except Exception:
        return None


def _json_excerpt_string_field(excerpt: str, key: str) -> str:
    match = re.search(rf'"{re.escape(key)}"\s*:\s*"([^"]+)"', excerpt)
    return match.group(1) if match else ""


def _json_excerpt_list_field(excerpt: str, key: str, *, limit: int = 6) -> str:
    match = re.search(rf'"{re.escape(key)}"\s*:\s*\[(.*?)\]', excerpt, flags=re.DOTALL)
    if not match:
        return ""
    values = re.findall(r'"([^"]+)"', match.group(1))
    return _compact_list_for_result_followup(values, limit=limit)


def _summarize_partial_json_result_excerpt(excerpt: str) -> list[str]:
    """Best-effort summary for truncated JSON excerpts embedded in prompts."""
    clean = str(excerpt or "").replace("```json", "").replace("```", "")
    lines: list[str] = []

    status = _json_excerpt_string_field(clean, "completion_status") or _json_excerpt_string_field(clean, "status")
    if status:
        lines.append(f"Completion/status: {status}.")

    executed = _json_excerpt_list_field(clean, "executed_task_keys")
    failed = _json_excerpt_list_field(clean, "failed_task_keys")
    if executed:
        lines.append(f"Executed tasks: {executed}.")
    if failed:
        lines.append(f"Failed tasks: {failed}.")

    module_region = clean
    modules_match = re.search(r'"modules"\s*:\s*\{(.*)', clean, flags=re.DOTALL)
    if modules_match:
        module_region = modules_match.group(1)
    module_names: list[str] = []
    excluded = {
        "modules",
        "plan",
        "step_details",
        "parameter_hints",
        "auto_preprocessing",
        "detected_groups",
        "status_counts",
    }
    for match in re.finditer(r'"([A-Za-z][A-Za-z0-9_ -]{1,80})"\s*:\s*\{', module_region):
        name = match.group(1)
        if name in excluded or name.endswith(("_path", "_json", "_txt", "_csv")):
            continue
        if name not in module_names:
            module_names.append(name)
    if module_names:
        lines.append(f"Modules reported: {_compact_list_for_result_followup(module_names)}.")
        facts: list[str] = []
        for key in ("samples", "features_considered", "bins"):
            match = re.search(rf'"{re.escape(key)}"\s*:\s*([0-9]+)', module_region)
            if match:
                facts.append(f"{key}={match.group(1)}")
        labels_match = re.search(r'"labels_provided"\s*:\s*(true|false)', module_region, flags=re.IGNORECASE)
        if labels_match:
            facts.append(f"labels_provided={labels_match.group(1).lower()}")
        if facts:
            lines.append(f"Detected result fields: {', '.join(facts)}.")

    analysis_modules = _json_excerpt_list_field(clean, "analysis_modules")
    if analysis_modules:
        lines.append(f"Analysis modules: {analysis_modules}.")

    top_methods = _json_excerpt_list_field(clean, "top_methods")
    if top_methods:
        lines.append(f"Top methods: {top_methods}.")

    output_dir = _json_excerpt_string_field(clean, "output_dir") or _json_excerpt_string_field(clean, "run_dir")
    if output_dir:
        lines.append(f"Output directory: `{output_dir}`.")

    artifact_pairs: list[str] = []
    for key in (
        "report_path",
        "review_json",
        "review_txt",
        "summary_json",
        "summary_txt",
        "summary_csv",
        "source_inventory_csv",
        "source_inventory_json",
    ):
        value = _json_excerpt_string_field(clean, key)
        if value:
            artifact_pairs.append(f"{key}=`{value}`")
    if artifact_pairs:
        lines.append(f"Generated references: {'; '.join(artifact_pairs[:5])}.")

    return lines[:8]


def _summarize_concept_book_result(payload: dict[str, Any]) -> list[str]:
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    counts = summary.get("counts") if isinstance(summary.get("counts"), dict) else {}
    total = summary.get("total_unique_concepts")
    lines = [
        "Analysis concept book: backend audit memory for result-driven follow-up questions.",
        (
            "Concept memory: "
            f"total={total if total is not None else 0}, "
            f"pending={counts.get('pending') or 0}, "
            f"actioned={counts.get('actioned') or 0}, "
            f"blocked={counts.get('blocked') or 0}."
        ),
    ]
    sections = payload.get("sections") if isinstance(payload.get("sections"), dict) else {}
    for state in ("blocked", "pending", "actioned"):
        items = [item for item in sections.get(state) or [] if isinstance(item, dict)]
        if not items:
            continue
        questions = [
            str(item.get("question") or item.get("novelty_key") or item.get("concept_id") or "").strip()
            for item in items[:3]
        ]
        questions = [item for item in questions if item]
        if questions:
            lines.append(f"{state.capitalize()} concepts: {_compact_list_for_result_followup(questions, limit=3)}.")
    latest_eval = payload.get("latest_result_evaluation_id")
    if latest_eval:
        lines.append(f"Latest linked result evaluation: `{latest_eval}`.")
    return lines[:8]


def _summarize_result_evaluation_artifact(payload: dict[str, Any]) -> list[str]:
    lines = [
        f"Result evaluation `{payload.get('evaluation_id') or 'latest'}`.",
        (
            f"Scientific signal: `{payload.get('scientific_signal') or 'unknown'}`; "
            f"QC status: `{payload.get('qc_status') or 'unknown'}`."
        ),
    ]
    artifact_counts = payload.get("artifact_counts") if isinstance(payload.get("artifact_counts"), dict) else {}
    if artifact_counts:
        bits = [
            f"{key}={artifact_counts.get(key)}"
            for key in ("tables", "figures", "reports", "summary_json")
            if artifact_counts.get(key) is not None
        ]
        if bits:
            lines.append(f"Artifact counts: {', '.join(bits)}.")
    findings = [str(item).strip() for item in payload.get("main_findings") or [] if str(item).strip()]
    if findings:
        lines.append(f"Main findings: {_compact_list_for_result_followup(findings, limit=3)}.")
    followups = [str(item).strip() for item in payload.get("recommended_followups") or [] if str(item).strip()]
    if followups:
        lines.append(f"Recommended follow-ups: {_compact_list_for_result_followup(followups, limit=3)}.")
    gaps = [item for item in payload.get("minimum_output_gaps") or [] if isinstance(item, dict)]
    if gaps:
        gap_bits = []
        for gap in gaps[:3]:
            situation = str(gap.get("data_situation") or "current data").strip()
            missing = [str(item) for item in gap.get("missing_outputs") or [] if str(item).strip()]
            if situation and missing:
                gap_bits.append(f"{situation}: {', '.join(missing[:4])}")
        if gap_bits:
            lines.append(f"Minimum output gaps: {_compact_list_for_result_followup(gap_bits, limit=3)}.")
    concept_book = payload.get("analysis_concept_book_path")
    if concept_book:
        lines.append(f"Linked concept book: `{concept_book}`.")
    return lines[:8]


def _summarize_plan_ledger_artifact(payload: dict[str, Any]) -> list[str]:
    lines = [
        f"Plan `{payload.get('plan_id') or 'unknown'}`.",
        f"Objective: {payload.get('objective') or 'liquid-biopsy analysis'}.",
    ]
    recommended = payload.get("recommended_task_key")
    if recommended:
        lines.append(f"Recommended next task: `{recommended}`.")
    recommendation_audit = payload.get("recommendation_audit") if isinstance(payload.get("recommendation_audit"), dict) else {}
    if recommendation_audit:
        initial = recommendation_audit.get("initial_recommended_task_key") or "none"
        final = recommendation_audit.get("final_recommended_task_key") or recommended or "none"
        gap_tasks = _compact_list_for_result_followup(recommendation_audit.get("minimum_output_gap_task_keys"), limit=4)
        adjustment_sources = [
            str(item.get("source") or "").strip()
            for item in recommendation_audit.get("adjustments") or []
            if isinstance(item, dict) and str(item.get("source") or "").strip()
        ]
        audit_bits = [f"initial=`{initial}`", f"final=`{final}`"]
        if gap_tasks:
            audit_bits.append(f"gap_tasks={gap_tasks}")
        if adjustment_sources:
            audit_bits.append(f"adjustments={_compact_list_for_result_followup(adjustment_sources, limit=4)}")
        lines.append("Recommendation audit: " + "; ".join(audit_bits) + ".")
    reason = payload.get("why_this_plan_is_new")
    if reason:
        lines.append(f"Why this plan is new: {reason}")
    tasks = [item for item in payload.get("tasks") or [] if isinstance(item, dict)]
    if tasks:
        status_counts: dict[str, int] = {}
        for task in tasks:
            status = str(task.get("status") or "unknown")
            status_counts[status] = status_counts.get(status, 0) + 1
        lines.append(f"Task status counts: {_compact_list_for_result_followup(status_counts)}.")
        ready_tasks = [
            str(task.get("task_key") or task.get("title") or "").strip()
            for task in tasks
            if str(task.get("status") or "") == "ready"
        ]
        if ready_tasks:
            lines.append(f"Ready tasks: {_compact_list_for_result_followup(ready_tasks, limit=4)}.")
    novelty = payload.get("plan_novelty") if isinstance(payload.get("plan_novelty"), dict) else {}
    drivers = _compact_list_for_result_followup(novelty.get("change_drivers"))
    if drivers:
        lines.append(f"Plan change drivers: {drivers}.")
    return lines[:8]


def _summarize_run_ledger_artifact(payload: dict[str, Any]) -> list[str]:
    task_key = payload.get("task_key") or "unknown_task"
    title = payload.get("title") or task_key
    lines = [
        f"Run record `{payload.get('run_id') or 'unknown'}`.",
        f"Task: `{task_key}` ({title}); status: `{payload.get('status') or 'unknown'}`.",
    ]
    plan_id = payload.get("plan_id")
    round_index = payload.get("round_index")
    if plan_id or round_index is not None:
        bits = []
        if plan_id:
            bits.append(f"plan={plan_id}")
        if round_index is not None:
            bits.append(f"round={round_index}")
        lines.append("Execution context: " + ", ".join(bits) + ".")
    verification = payload.get("verification") if isinstance(payload.get("verification"), dict) else {}
    if verification:
        verify_bits = [f"status={verification.get('status') or 'unknown'}"]
        missing = _compact_list_for_result_followup(verification.get("missing_output_kinds"), limit=4)
        if missing:
            verify_bits.append(f"missing={missing}")
        warnings = _compact_list_for_result_followup(verification.get("warnings"), limit=3)
        if warnings:
            verify_bits.append(f"warnings={warnings}")
        lines.append("Verification: " + "; ".join(verify_bits) + ".")
    generated = [str(item) for item in payload.get("generated_files") or [] if str(item).strip()]
    if generated:
        lines.append(f"Generated files ({len(generated)}): {_compact_list_for_result_followup(generated, limit=3)}.")
    failure = payload.get("failure") if isinstance(payload.get("failure"), dict) else {}
    if failure:
        message = str(failure.get("message") or failure.get("error") or "failure recorded").strip()
        category = str(failure.get("category") or failure.get("type") or "failure").strip()
        lines.append(f"Failure: {category}: {message[:220]}.")
    recovery = [item for item in payload.get("recovery_attempts") or [] if isinstance(item, dict)]
    if recovery:
        actions = [
            str(item.get("action") or item.get("strategy") or item.get("name") or "recovery_attempt").strip()
            for item in recovery[:4]
        ]
        lines.append(f"Recovery attempts: {_compact_list_for_result_followup(actions, limit=4)}.")
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    if summary:
        modules = []
        for key in ("analysis_modules", "visualisation_modules", "visualization_modules", "raw_signal_modules"):
            value = summary.get(key)
            if isinstance(value, list):
                modules.extend(str(item) for item in value if str(item).strip())
        if modules:
            lines.append(f"Summary modules: {_compact_list_for_result_followup(modules, limit=4)}.")
        output_dir = summary.get("output_dir") or summary.get("run_dir")
        if output_dir:
            lines.append(f"Output directory: `{output_dir}`.")
    return lines[:8]


def _summarize_json_result_excerpt(excerpt: str) -> list[str]:
    payload = _load_json_result_excerpt(excerpt)
    if payload is None:
        return _summarize_partial_json_result_excerpt(excerpt)
    if isinstance(payload, list):
        return [f"JSON result contains {len(payload)} records/items."]
    if not isinstance(payload, dict):
        return [f"JSON result contains a `{type(payload).__name__}` value."]
    if payload.get("schema") == "liquid_agent.analysis_concept_book.v1":
        return _summarize_concept_book_result(payload)
    if payload.get("run_id") or (payload.get("task_key") and ("generated_files" in payload or "verification" in payload)):
        return _summarize_run_ledger_artifact(payload)
    if payload.get("evaluation_id") or payload.get("scientific_signal") or payload.get("qc_status"):
        return _summarize_result_evaluation_artifact(payload)
    if payload.get("plan_id") or (payload.get("tasks") and payload.get("objective")):
        return _summarize_plan_ledger_artifact(payload)

    lines: list[str] = []
    status = payload.get("completion_status") or payload.get("status")
    if status:
        lines.append(f"Completion/status: {status}.")

    executed = _compact_list_for_result_followup(payload.get("executed_task_keys"))
    failed = _compact_list_for_result_followup(payload.get("failed_task_keys"))
    if executed:
        lines.append(f"Executed tasks: {executed}.")
    if failed:
        lines.append(f"Failed tasks: {failed}.")

    modules = payload.get("modules")
    if isinstance(modules, dict) and modules:
        module_names = _compact_list_for_result_followup(modules.keys())
        lines.append(f"Modules reported: {module_names}.")
        for module_name, module_payload in list(modules.items())[:3]:
            if not isinstance(module_payload, dict):
                continue
            facts: list[str] = []
            for key in ("samples", "features_considered", "bins", "labels_provided"):
                if key in module_payload and module_payload.get(key) is not None:
                    facts.append(f"{key}={module_payload.get(key)}")
            outliers = module_payload.get("outlier_samples")
            if isinstance(outliers, list):
                facts.append(f"outliers={len(outliers)}")
            if facts:
                lines.append(f"{module_name}: {', '.join(facts)}.")

    analysis_modules = _compact_list_for_result_followup(payload.get("analysis_modules"))
    if analysis_modules:
        lines.append(f"Analysis modules: {analysis_modules}.")

    top_methods = _compact_list_for_result_followup(payload.get("top_methods"))
    if top_methods:
        method_count = payload.get("method_count")
        prefix = f"Top methods ({method_count} total):" if method_count else "Top methods:"
        lines.append(f"{prefix} {top_methods}.")

    status_counts = payload.get("status_counts")
    if isinstance(status_counts, dict) and status_counts:
        lines.append(f"Task status counts: {_compact_list_for_result_followup(status_counts)}.")

    output_dir = payload.get("output_dir") or payload.get("run_dir")
    if output_dir:
        lines.append(f"Output directory: `{output_dir}`.")

    artifact_keys = (
        "report_path",
        "review_json",
        "review_txt",
        "summary_json",
        "summary_txt",
        "summary_csv",
        "source_inventory_csv",
        "source_inventory_json",
    )
    artifacts = [f"{key}=`{payload.get(key)}`" for key in artifact_keys if payload.get(key)]
    if artifacts:
        lines.append(f"Generated references: {'; '.join(artifacts[:5])}.")

    return lines[:8]


def _clean_markdown_summary_text(value: str) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = re.sub(r"^[-*]\s+", "", text)
    text = re.sub(r"^\d+\.\s+", "", text)
    text = text.replace("**", "").replace("`", "")
    return text.strip()


def _markdown_section(excerpt: str, heading: str) -> str:
    pattern = rf"(?ims)^##\s+{re.escape(heading)}\s*$\n(.*?)(?=^##\s+|\Z)"
    match = re.search(pattern, excerpt)
    return match.group(1).strip() if match else ""


def _markdown_field(section: str, label: str) -> str:
    match = re.search(rf"(?im)^-\s*{re.escape(label)}:\s*(.+)$", section)
    return _clean_markdown_summary_text(match.group(1)) if match else ""


def _markdown_list_items(section: str, *, limit: int = 4) -> list[str]:
    out: list[str] = []
    for line in section.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if re.match(r"^[-*]\s+", stripped) or re.match(r"^\d+\.\s+", stripped):
            clean = _clean_markdown_summary_text(stripped)
            if clean:
                out.append(clean)
        if len(out) >= limit:
            break
    return out


def _summarize_markdown_result_excerpt(excerpt: str) -> list[str]:
    text = str(excerpt or "").replace("```markdown", "").replace("```", "").strip()
    if "Liquid Agent Autopilot Report" not in text and "## Stop Reason" not in text:
        return []
    lines = ["Autopilot report: final run summary and audit record."]

    stop = _markdown_section(text, "Stop Reason")
    reason = _markdown_field(stop, "Reason")
    explanation = _markdown_field(stop, "Explanation")
    if reason or explanation:
        lines.append(f"Stop reason: {reason or 'unknown'}{f' - {explanation}' if explanation else ''}.")

    actions = _markdown_list_items(_markdown_section(text, "Immediate Next Actions"), limit=3)
    if actions:
        lines.append(f"Immediate next actions: {_compact_list_for_result_followup(actions, limit=3)}.")

    completed = _markdown_list_items(_markdown_section(text, "Completed Workflow"), limit=4)
    if completed:
        lines.append(f"Completed workflow: {_compact_list_for_result_followup(completed, limit=4)}.")

    evaluation = _markdown_section(text, "Result Evaluation")
    signal = _markdown_field(evaluation, "Scientific signal")
    qc = _markdown_field(evaluation, "QC status")
    if signal or qc:
        lines.append(f"Result evaluation: signal={signal or 'unknown'}, qc={qc or 'unknown'}.")
    findings = _markdown_list_items(_markdown_section(text, "Main Findings") or evaluation, limit=3)
    if findings:
        lines.append(f"Report findings: {_compact_list_for_result_followup(findings, limit=3)}.")

    ledger = _markdown_section(text, "Plan Ledger")
    if ledger:
        bits = []
        for label in ("Plan versions", "Run records", "Result evaluations", "Concept memory"):
            value = _markdown_field(ledger, label)
            if value:
                bits.append(f"{label.lower()}={value}")
        if bits:
            lines.append("Ledger summary: " + "; ".join(bits[:4]) + ".")
    return lines[:8]


def _result_followup_specific_next_step(
    *,
    name: str,
    excerpt: str,
    summary_lines: list[str],
    generic_action: str,
) -> str:
    """Choose a concrete local next step from the artifact type and parsed facts."""
    artifact_name = str(name or "").lower()
    summary_text = "\n".join(summary_lines).lower()
    evidence_text = f"{artifact_name}\n{summary_text}\n{str(excerpt or '').lower()}"
    failed_run_or_task = (
        "failure:" in evidence_text
        or "status: `failed`" in evidence_text
        or "failed tasks:" in evidence_text
        or (
            (artifact_name.startswith("run_") or "run record `" in summary_text)
            and any(marker in evidence_text for marker in ("status=blocked", "status=`blocked`", "missing="))
        )
    )

    if failed_run_or_task:
        return (
            "Next step: fix the recorded blocker or missing input first, then rerun this task or continue from the "
            "latest plan; do not repeat the same failed action unchanged."
        )
    if "analysis_concept_book" in artifact_name or "analysis concept book" in summary_text:
        return (
            "Next step: resolve any blocked concepts that matter for the current question, then continue pending "
            "follow-ups whose inputs are ready."
        )
    if artifact_name.startswith("plan_") or "recommended next task:" in summary_text or "ready tasks:" in summary_text:
        return (
            "Next step: run the recommended or ready task if you agree with this plan, or ask why that task was "
            "chosen before starting the next run."
        )
    if artifact_name.startswith("result_evaluation_") or "recommended follow-ups:" in summary_text:
        return (
            "Next step: continue with one of the recommended follow-ups above, or ask me which one is safest to run "
            "first from the current outputs."
        )
    if artifact_name.startswith("autopilot_report") or "autopilot report:" in summary_text:
        return (
            "Next step: follow the immediate next actions above, or ask me to continue from the latest results so "
            "the next plan uses this report instead of restarting from scratch."
        )
    if artifact_name.startswith("run_") or "run record `" in summary_text:
        return (
            "Next step: review the verification status and generated files above; if they look valid, continue from "
            "the latest plan rather than rerunning the same task."
        )
    if "modules reported:" in summary_text or "analysis modules:" in summary_text:
        return (
            "Next step: if these module summaries look biologically and technically usable, continue with "
            "visualization, method advice, or the next planned analysis on these outputs."
        )
    return f"Next step: ask a focused follow-up about this result, or run {generic_action} if you want a new analysis pass."


def _result_followup_local_reply(text: str) -> str:
    name = _extract_result_followup_field(text, "Artifact name") or "selected result"
    path = _extract_result_followup_field(text, "Artifact path")
    excerpt = ""
    marker = "Artifact excerpt:"
    if marker in text:
        excerpt = text.split(marker, 1)[1].replace("```", "").strip()
    elif path:
        # This is local rendering, not model context. Keep offline CLI review
        # useful without reintroducing excerpts into outgoing chat messages.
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
                generic_action="`/methods run` / `/autopilot`",
            ),
        ]
    )
    return "\n".join(line for line in lines if line != "").strip()


def _ask_about_result_artifact(console: Any, state: ShellState, index: int, question: str = "") -> None:
    payload = _collect_results_for_state(state)
    if payload is None:
        _print_error(console, "Set an active path first with /use <path>, or attach sources with /sources add <path>.")
        return
    artifacts = list(payload.get("artifacts") or [])
    if index < 1 or index > len(artifacts):
        raise ValueError(f"Result index must be between 1 and {len(artifacts)}.")
    artifact = artifacts[index - 1]
    _print_info(console, f"Using result artifact #{index}: {artifact.get('name')}")
    prompt = _result_artifact_followup_prompt(artifact, question)
    client = state.llm_client()
    response = ""
    if client.enabled:
        from liquidbiopsy_agent.agent.privacy import summarize_artifact
        try:
            selected_path = resolve_data_path(str(artifact["path"]), path_kind="selected result", must_exist=True)
            evidence = summarize_artifact(selected_path)
            response = str(client.complete(summary_prompt(
                "Interpret the selected local scientific result from its aggregate evidence. Do not infer findings from a filename or claim to have seen raw records/figures. Explain limits and one useful next action.",
                context={"summary": evidence}, message=question or "Explain this result.", knowledge_query=question)) or "").strip()
        except (OSError, ValueError):
            pass
    if not response:
        response = _result_followup_local_reply(prompt)
        if client.enabled:
            response = "No live model interpretation was returned; the following review is local only.\n\n" + response
    state.chat_history.append({"role": "user", "content": prompt})
    state.chat_history.append({"role": "assistant", "content": response})
    if len(state.chat_history) > 12:
        state.chat_history = state.chat_history[-12:]
    _print_markdown_block(console, "Result Follow-up", response, border_style="blue")


def _handle_sources_command(console: Any, state: ShellState, raw: str) -> None:
    parts = shlex.split(raw)
    action = parts[1].lower() if len(parts) > 1 else "list"
    if action in {"list", "ls", "show"}:
        _show_sources(console, state)
        return
    if action == "add":
        if len(parts) < 3:
            raise ValueError("Usage: /sources add <path>")
        target = " ".join(parts[2:]).strip()
        discovered = _add_data_source(state, target)
        names = ", ".join(source.name for source in discovered) or target
        _print_info(console, f"Attached source(s): {names}. Current task now has {_source_count_label(state)} source(s).")
        _show_sources(console, state)
        return
    if action in {"remove", "rm", "delete", "drop"}:
        if len(parts) < 3:
            raise ValueError("Usage: /sources remove <index|name|path>")
        target = " ".join(parts[2:]).strip()
        removed = _remove_data_source(state, target)
        if removed is None:
            raise ValueError(f"No current source matches: {target}")
        _print_info(console, f"Detached `{removed.name}` from this task. The files on disk were not deleted.")
        _show_sources(console, state)
        return
    if action == "clear":
        state.data_sources = []
        state.active_path = None
        _invalidate_cached_state(state)
        _print_info(console, "Cleared all source associations from this shell session. No data files were deleted.")
        return
    if action == "rescan":
        if not state.active_path:
            raise ValueError("Active path is not set.")
        _set_active_path(state, state.active_path)
        _print_info(console, f"Rescanned sources from: {state.active_path}")
        _show_sources(console, state)
        return
    raise ValueError("Usage: /sources [list|add|remove|clear|rescan]")


def _metadata_profile_lines(profile: ProjectProfile) -> list[str]:
    meta = profile.metadata_profile
    lines = [
        f"Mode: {meta.supervision_mode}",
        f"Backend: {meta.modeling_backend}",
        f"Available: {'yes' if meta.available else 'no'}",
    ]
    if meta.selected_table:
        lines.append(f"Table: {meta.selected_table}")
    if meta.sample_id_col:
        lines.append(f"Sample column: {meta.sample_id_col}")
    if meta.label_col:
        lines.append(f"Label column: {meta.label_col}")
    if meta.label_classes:
        class_text = ", ".join(f"{key}={value}" for key, value in meta.label_classes.items())
        lines.append(f"Classes: {class_text}")
    lines.append(f"Labeled samples: {meta.labeled_samples}")
    lines.append(f"Matched samples: {meta.matched_samples}")
    lines.append(f"Coverage: {meta.coverage:.2f}")
    lines.append(f"Confidence: {meta.confidence:.2f}")
    if profile.metadata_override:
        lines.append("Selection: manual override")
    if meta.table_candidates:
        lines.append("Candidate tables:")
        for item in meta.table_candidates[:8]:
            marker = "*" if item.get("selected") else "-"
            lines.append(f"  {marker} {item.get('path')}")
    if meta.label_candidates:
        lines.append("Candidate labels:")
        for item in meta.label_candidates[:8]:
            marker = "*" if item.get("selected") else "-"
            counts = item.get("class_counts") or {}
            suffix = " " + ", ".join(f"{k}={v}" for k, v in list(counts.items())[:5]) if counts else ""
            lines.append(f"  {marker} {item.get('column')}{suffix}")
    if meta.warnings:
        lines.append("Warnings:")
        lines.extend(f"  - {warning}" for warning in meta.warnings)
    return lines


def _apply_metadata_state_to_profile(state: ShellState, profile: ProjectProfile) -> ProjectProfile:
    if state.metadata_ignored:
        profile.label_tables = []
        profile.metadata_override = {}
        profile.metadata_profile = MetadataProfile(
            available=False,
            supervision_mode="ignored",
            modeling_backend="none",
            warnings=["Metadata labels are ignored for this shell session."],
        )
        return profile
    if state.metadata_override:
        labels_table = str(state.metadata_override.get("labels_table") or "").strip()
        labels_sample_col = str(state.metadata_override.get("labels_sample_col") or "sample_id").strip()
        labels_label_col = str(state.metadata_override.get("labels_label_col") or "").strip()
        if labels_table and labels_label_col:
            profile.label_tables = [labels_table]
            profile.metadata_override = dict(state.metadata_override)
            profile.metadata_profile = build_metadata_profile_from_selection(
                labels_table=labels_table,
                labels_sample_col=labels_sample_col,
                labels_label_col=labels_label_col,
            )
    return profile


def _handle_metadata_command(console: Any, state: ShellState, raw: str) -> None:
    parts = shlex.split(raw)
    action = parts[1].lower() if len(parts) >= 2 else "show"
    if action in {"ignore", "off"}:
        state.metadata_ignored = True
        state.metadata_override = {}
        _invalidate_cached_state(state)
        _print_info(console, "Metadata labels will be ignored for this shell session. Re-run /plan to rebuild an unsupervised plan.")
        return
    if action == "rescan":
        state.metadata_ignored = False
        state.metadata_override = {}
        _invalidate_cached_state(state)
        profile, _ = _ensure_assistant_context(state, force=True)
        _print_lines_block(console, "Metadata", _metadata_profile_lines(profile), border_style="cyan")
        return
    if action == "use":
        if len(parts) < 5:
            raise ValueError("Usage: /metadata use <table> <sample_col> <label_col>")
        table = str(resolve_data_path(parts[2], path_kind="metadata table", must_exist=True))
        state.metadata_ignored = False
        state.metadata_override = {
            "labels_table": table,
            "labels_sample_col": parts[3],
            "labels_label_col": parts[4],
        }
        _invalidate_cached_state(state)
        profile, _ = _ensure_assistant_context(state, force=True)
        _print_lines_block(console, "Metadata", _metadata_profile_lines(profile), border_style="cyan")
        return
    if action not in {"show", "list", "ls"}:
        raise ValueError("Usage: /metadata [show|use|ignore|rescan]")
    profile, _ = _ensure_assistant_context(state)
    _print_lines_block(console, "Metadata", _metadata_profile_lines(profile), border_style="cyan")


def _extract_natural_path_request(text: str) -> str | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    lowered = raw.lower()
    if lowered.startswith("liquid agent result follow-up context") or (
        "artifact name:" in lowered and "artifact excerpt:" in lowered
    ):
        return None
    patterns = (
        r"(?i)\b(?:dataset folder|data folder|dataset path|data path|folder|path)\s*:\s*([A-Za-z0-9_./\\-]+)",
        r"(?i)\b(?:use|open|work on|work with)\s+(?:this\s+)?(?:dataset\s+folder|dataset|folder|path)?\s*:?\s*([A-Za-z0-9_./\\-]+)",
    )
    for pattern in patterns:
        match = re.search(pattern, raw)
        if not match:
            continue
        candidate = str(match.group(1) or "").strip().strip("\"'")
        if not candidate:
            continue
        # Relative dataset names such as `demo_cfchip` are valid if they
        # resolve under the configured data root. This keeps prose like
        # "use this method" from being mistaken for a dataset path.
        if "/" not in candidate and "\\" not in candidate and not re.match(r"^[A-Za-z]:", candidate):
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", candidate):
                continue
            try:
                resolve_data_path(candidate, path_kind="natural-language dataset path", must_exist=True)
            except Exception:
                continue
        return candidate
    return None


def _maybe_apply_natural_path_request(console: Any, state: ShellState, text: str) -> bool:
    candidate = _extract_natural_path_request(text)
    if not candidate:
        return False
    try:
        resolved = _set_active_path(state, candidate)
    except Exception:
        return False
    _print_info(console, f"Active path set to: {resolved}")
    return True


def _set_fasta_path(state: ShellState, raw_path: str) -> str:
    if raw_path.strip().lower() in {"off", "clear", "none"}:
        state.fasta_path = None
        _invalidate_cached_state(state)
        return "<unset>"
    resolved = resolve_data_path(raw_path, path_kind="shell FASTA path", must_exist=True)
    state.fasta_path = str(resolved)
    _invalidate_cached_state(state)
    return str(resolved)


def _require_path(state: ShellState, console: Any) -> bool:
    if state.active_path:
        return True
    _print_error(console, "Set an active path first with /use <path>, or pass --input when launching the shell.")
    return False


def _prompt_label(state: ShellState) -> str:
    return f"{_PROMPT_PREFIX}[{state.mode}]> "


def _prompt_line(session: Any, state: ShellState) -> str:
    prompt = _prompt_label(state)
    if session is not None:
        try:
            return session.prompt(prompt)
        except EOFError:
            return "/exit"
    try:
        return input(prompt)
    except EOFError:
        return "/exit"


def _prompt_yes_no(session: Any, question: str, *, default: bool = True) -> bool:
    suffix = "[Y/n]" if default else "[y/N]"
    prompt = f"{question} {suffix} "
    try:
        if session is not None:
            answer = session.prompt(prompt)
        else:
            answer = input(prompt)
    except (EOFError, KeyboardInterrupt):
        return False
    value = str(answer or "").strip().lower()
    if not value:
        return default
    return value in {"y", "yes"}


def _can_prompt_interactively(session: Any) -> bool:
    return session is not None or (sys.stdin.isatty() and sys.stdout.isatty())


def _normalize_intent_text(text: str) -> str:
    lowered = str(text or "").strip().lower()
    lowered = re.sub(r"[^\w\s\u4e00-\u9fff]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def _is_exit_help_question(text: str) -> bool:
    normalized = _normalize_intent_text(text)
    if not normalized:
        return False
    explicit_help_patterns = (
        r"\bhow do i (exit|quit|leave)\b",
        r"\bhow can i (exit|quit|leave)\b",
        r"\bwhat('?s| is) the (exit|quit) command\b",
        r"\bhow to (exit|quit|leave)\b",
        r"(怎么|如何)(退出|离开)",
        r"(退出|离开).*(命令|方式|怎么|如何)",
    )
    return any(re.search(pattern, normalized) for pattern in explicit_help_patterns)


def _looks_like_exit_candidate(text: str) -> bool:
    normalized = _normalize_intent_text(text)
    if not normalized:
        return False
    tokens = (
        "bye",
        "goodbye",
        "quit",
        "exit",
        "see you",
        "see ya",
        "cya",
        "later",
        "leave",
        "leaving",
        "i need to go",
        "gotta go",
        "have to go",
        "再见",
        "拜拜",
        "退出",
        "离开",
        "先这样",
        "先到这",
        "我先走了",
        "我要走了",
        "不聊了",
    )
    return any(token in normalized for token in tokens)


def _classify_exit_intent_with_llm(state: ShellState, text: str) -> str | None:
    client = state.llm_client()
    if not client.enabled:
        return None
    prompt = (
        "Classify the user's last message for shell-exit intent. "
        "Return exactly one token: EXIT, CONFIRM, or NONE.\n"
        "- EXIT: the user clearly wants to leave the shell now.\n"
        "- CONFIRM: the user probably wants to leave, but confirmation is safer.\n"
        "- NONE: the user is not trying to leave now, including help questions about how to exit.\n"
        "Natural farewells like 'bye bye', 'see you', or 'I need to go' should usually be EXIT unless the user is clearly asking a meta question about exit behavior.\n"
        f"User message:\n{text}"
    )
    try:
        raw = str(client.complete(summary_prompt(
            "Classify shell-exit intent: return EXIT for a clear farewell/exit request, CONFIRM for ambiguity, NONE for anything else including a question about exit. Return one token only.", message=text)) or "").strip().upper()
    except Exception:
        return None
    for token in ("EXIT", "CONFIRM", "NONE"):
        if token in raw:
            return token.lower()
    return None


def _classify_exit_intent(state: ShellState, text: str) -> str:
    normalized = _normalize_intent_text(text)
    if not normalized:
        return "none"
    if _is_exit_help_question(normalized):
        return "none"

    clear_exit_phrases = {
        "bye",
        "bye bye",
        "goodbye",
        "quit",
        "exit",
        "see you",
        "see ya",
        "cya",
        "later",
        "talk to you later",
        "i am out",
        "im out",
        "i am leaving",
        "im leaving",
        "i need to go",
        "gotta go",
        "have to go",
        "再见",
        "拜拜",
        "退出",
        "离开",
        "不聊了",
        "先这样",
        "先到这",
        "我先走了",
        "我要走了",
    }
    if normalized in clear_exit_phrases:
        return "exit"

    if _looks_like_exit_candidate(normalized):
        llm_intent = _classify_exit_intent_with_llm(state, text)
        if llm_intent in {"exit", "confirm", "none"}:
            return llm_intent

    clear_exit_patterns = (
        r"^(ok|okay|alright|well|right)?\s*(bye|bye bye|goodbye|quit|exit|see you|see ya|cya)\b",
        r"\b(i need to go|gotta go|have to go|i am leaving|im leaving|i am out|im out)\b",
        r"^(再见|拜拜|退出|离开|不聊了|先这样|先到这|我先走了|我要走了)\b",
    )
    if any(re.search(pattern, normalized) for pattern in clear_exit_patterns):
        return "exit"

    uncertain_patterns = (
        r"\b(maybe|perhaps|probably|should i|should we|i think)\b.*\b(exit|quit|leave|go)\b",
        r"\b(exit|quit|leave|go)\b.*\?",
        r"(要不要|是不是该|该不该).*(退出|离开|走)",
    )
    if any(re.search(pattern, normalized) for pattern in uncertain_patterns):
        return "confirm"

    if _looks_like_exit_candidate(normalized):
        return "confirm"
    return "none"


def _prompt_choice(
    session: Any,
    console: Any,
    question: str,
    *,
    options: list[str],
    default_index: int = 0,
) -> str:
    if not options:
        raise ValueError("No options available for choice prompt.")
    lines = [question]
    for idx, option in enumerate(options, start=1):
        suffix = " (default)" if idx - 1 == default_index else ""
        lines.append(f"{idx}. {option}{suffix}")
    _print_lines_block(console, "Choose Option", lines, border_style="yellow")
    prompt = f"Select [default {default_index + 1}]: "
    try:
        answer = session.prompt(prompt) if session is not None else input(prompt)
    except (EOFError, KeyboardInterrupt):
        return options[default_index]
    value = str(answer or "").strip()
    if not value:
        return options[default_index]
    if value.isdigit():
        choice_idx = int(value) - 1
        if 0 <= choice_idx < len(options):
            return options[choice_idx]
    normalized = value.lower()
    for option in options:
        if option.lower() == normalized:
            return option
    return options[default_index]


def _resolve_task_label_selection(console: Any, session: Any, state: ShellState, task: AssistantTask) -> AssistantTask:
    resolution = task.parameters.get("_label_resolution")
    if not isinstance(resolution, dict):
        return task
    params = dict(task.parameters)
    selected_table = str(params.get("labels_table") or resolution.get("labels_table") or "").strip()
    goal_hint = str(state.assistant_goal or "").strip()
    if resolution.get("label_table_selection_required"):
        table_candidates = [str(value) for value in resolution.get("label_table_candidates") or [] if str(value).strip()]
        if len(table_candidates) > 1:
            selected_table = _prompt_choice(
                session,
                console,
                "Multiple metadata tables could be used for colouring. Which file should I use?",
                options=[Path(path_value).name for path_value in table_candidates],
                default_index=max(0, table_candidates.index(selected_table)) if selected_table in table_candidates else 0,
            )
            name_to_path = {Path(path_value).name: path_value for path_value in table_candidates}
            selected_table = name_to_path.get(selected_table, table_candidates[0])
            params["labels_table"] = selected_table
            resolution = _resolve_metadata_label_config(
                goal_hint,
                [selected_table],
                id_col=str(resolution.get("labels_id_col") or "sample_id"),
                llm_client=state.llm_client(),
            )
    if resolution.get("label_selection_required"):
        column_candidates = [str(value) for value in resolution.get("label_column_candidates") or [] if str(value).strip()]
        if len(column_candidates) > 1:
            selected_col = _prompt_choice(
                session,
                console,
                "Which metadata column should I use for colouring/grouping?",
                options=column_candidates,
                default_index=max(0, column_candidates.index(str(resolution.get("labels_label_col")))) if str(resolution.get("labels_label_col") or "") in column_candidates else 0,
            )
            params["labels_label_col"] = selected_col
            resolution = dict(resolution)
            resolution["labels_label_col"] = selected_col
            resolution["label_selection_required"] = False
    if resolution.get("labels_label_col"):
        params["labels_label_col"] = resolution["labels_label_col"]
    if resolution.get("labels_id_col"):
        if task.key == "pathology_visualization":
            params["labels_slide_col"] = resolution["labels_id_col"]
        else:
            params.setdefault("labels_sample_col", resolution["labels_id_col"])
    params["_label_resolution"] = resolution
    return replace(task, parameters=params)


def _has_direct_run_intent(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    return any(token in lowered for token in _DIRECT_RUN_HINT_TOKENS)


def _has_execution_intent(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if _has_direct_run_intent(lowered):
        return True
    return any(token in lowered for token in _AUTO_EXECUTE_HINT_TOKENS)


def _contains_intent_token(text: str, tokens: tuple[str, ...]) -> bool:
    lowered = str(text or "").strip().lower()
    for token in tokens:
        probe = str(token).strip().lower()
        if not probe:
            continue
        if re.search(r"[\u4e00-\u9fff]", probe):
            if probe in lowered:
                return True
            continue
        if " " in probe:
            if probe in lowered:
                return True
            continue
        if re.fullmatch(r"[a-z0-9_+-]+", probe):
            if re.search(rf"(?<![a-z0-9_]){re.escape(probe)}(?![a-z0-9_])", lowered):
                return True
            continue
        if probe in lowered:
            return True
    return False


def _llm_login_provider(provider: str | None, state: ShellState) -> dict[str, Any]:
    chosen = (provider or state.llm_provider or "openai").strip() or "openai"
    meta = describe_llm_provider(chosen)
    if meta.get("provider") == "none":
        meta = describe_llm_provider("openai")
    return meta


def _show_llm_login(console: Any, state: ShellState, provider: str | None = None) -> None:
    meta = _llm_login_provider(provider, state)
    if meta["provider"] == "local":
        _print_info(console, "Configure local profiles with liquid-agent local-models add/setup, then /llm use local <profile-id>. Local authentication is managed separately from cloud keys.")
        return
    _print_lines_block(console, f"{meta['label']} API Setup", [
        f"Open {meta['portal_url']} to create an API key.",
        f"Use /llm key {meta['provider']} to enter it securely, or set {meta['api_key_envs'][0]}.",
        "Use /llm models to list available models. Select one with /llm use <gpt-id> or /llm use gemini [model-id].",
        "Use /llm save to remember the selected model.",
        str(meta.get("notes") or ""),
    ], border_style="yellow")


def _show_startup_llm_gate(console: Any, state: ShellState) -> None:
    status = state.llm_client().status()
    provider = str(status.get("provider") or "none")
    if status.get("enabled") or provider == "none":
        return
    meta = describe_llm_provider(provider)
    lines = [
        "Real LLM mode is the default for this shell.",
        f"Preferred provider: {provider} ({meta.get('label')})",
        f"Current status: {status.get('disable_reason') or 'not ready'}",
    ]
    if status.get("disable_reason") == "missing api key":
        lines.extend(
            [
                "Open-ended conversation is available immediately after you configure a token.",
                f"Run `/llm login {provider}` for the provider portal and key instructions.",
                f"Create a key at {meta['portal_url']}.",
                f"Then run `/llm use {provider} {meta.get('default_model') or ''}` or `liquid-agent llm-configure`.",
                "If you explicitly want heuristic-only mode, run `/llm off`.",
            ]
        )
    else:
        lines.extend(
            [
                "The shell is configured to prefer a real LLM backend, but this provider is not ready yet.",
                "Use `/llm status` and `/llm login` to finish configuration, or `/llm off` to disable it explicitly.",
            ]
        )
    _print_lines_block(console, "LLM Required", lines, border_style="yellow")


def _current_or_default_model(state: ShellState, provider_name: str) -> str | None:
    if state.llm_provider == provider_name and state.llm_model:
        return state.llm_model
    saved_provider = get_saved_provider_settings(provider_name)
    saved_model = str(saved_provider.get("model") or "").strip()
    if saved_model:
        return saved_model
    meta = describe_llm_provider(provider_name)
    default_model = str(meta.get("default_model") or "").strip()
    return default_model or None


def _prompt_llm_api_key(console: Any, state: ShellState, provider: str | None = None, *, startup: bool = False) -> bool:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    meta = _llm_login_provider(provider, state)
    provider_name = str(meta.get("provider") or "none")
    if not meta.get("requires_api_key"):
        _print_info(console, f"Provider '{provider_name}' does not use an API key.")
        return False

    label = str(meta.get("label") or provider_name)
    if startup:
        _print_info(
            console,
            (
                f"Enter a {label} API key now to enable real-LLM mode for this shell session. "
                "If you choose to remember it on this machine, later shell sessions will not ask again. "
                "Leave it blank to continue without an online LLM, or use `/llm off` after startup "
                "if you want an explicit heuristic-only session."
            ),
        )
    try:
        entered = getpass(f"{label} API key> ").strip()
    except (EOFError, KeyboardInterrupt):
        entered = ""
    if not entered:
        if startup:
            _print_info(console, "No API key entered. Continuing without an enabled online LLM for this session.")
        else:
            _print_info(console, "No API key entered. Session LLM settings were not changed.")
        return False

    _set_llm(state, provider_name, _current_or_default_model(state, provider_name))
    state.llm_api_key = entered
    try:
        save_confirm = input(
            "Remember this API key on this machine for future sessions? [Y/n]> "
        ).strip().lower()
    except (EOFError, KeyboardInterrupt):
        save_confirm = ""
    if save_confirm in {"", "y", "yes"}:
        path = save_llm_settings(
            build_llm_settings_payload(
                provider=state.llm_provider or provider_name,
                model=state.llm_model or "",
                base_url=state.llm_base_url or "",
                model_path=state.llm_model_path or "",
                api_key=entered,
            )
        )
        _refresh_project_docs_context(console, announce=True, reason=f"api key updated -> {provider_name}")
        _print_info(
            console,
            f"{label} is enabled for this session. API key saved for future sessions at: {path}",
        )
        return True

    status = state.llm_client().status()
    if not status.get("enabled"):
        _print_error(console, "The key remains disabled. Use /llm key and remember the replacement to re-enable OpenAI.")
        return False
    _refresh_project_docs_context(console, announce=True, reason=f"api key updated -> {provider_name}")
    _print_info(console, f"{label} is enabled for this session.")
    return True


def _maybe_prompt_startup_llm_api_key(console: Any, state: ShellState) -> None:
    status = state.llm_client().status()
    provider = str(status.get("provider") or "none")
    if provider == "none" or status.get("enabled"):
        return
    if status.get("disable_reason") != "missing api key":
        return
    _prompt_llm_api_key(console, state, provider, startup=True)


def _ensure_llm_provider_ready(
    console: Any,
    state: ShellState,
    provider: str,
    model: str | None = None,
    *,
    base_url: str | None = None,
    model_path: str | None = None,
) -> dict[str, Any]:
    chosen = _set_llm(state, provider, model)
    if base_url is not None:
        state.llm_base_url = base_url or None
    if model_path is not None:
        state.llm_model_path = model_path or None
    status = state.llm_client().status()
    if status.get("disable_reason") == "missing api key":
        _prompt_llm_api_key(console, state, chosen, startup=False)
        status = state.llm_client().status()
    return status


def _project_intro_text() -> str:
    return (
        "I am Liquid Agent, the interactive front end for the LiquidBiopsy Agent project. "
        "I focus on liquid-biopsy workflows: blood-signal preprocessing, blood-biopsy signal encoding, "
        "cfDNA downstream analysis, raw-signal inspection, visualization, and result review."
    )


def _repo_root() -> Path:
    return application_root()


def _iter_project_doc_sources() -> list[tuple[str, Path]]:
    repo = _repo_root()
    sources: list[tuple[str, Path]] = []
    preferred = [
        ("Full README", repo / "README.full.md"),
        ("README", repo / "README.md"),
        ("Scripts Guide", repo / "scripts" / "README.md"),
    ]
    for label, path in preferred:
        if path.exists():
            sources.append((label, path))
    docs_root = repo / "docs"
    if docs_root.exists():
        for path in sorted(docs_root.rglob("*.md")):
            label = f"Docs/{path.relative_to(docs_root)}"
            sources.append((label, path))
    return sources


def _clean_markdown_excerpt(text: str, *, limit: int = 1200) -> str:
    lines: list[str] = []
    in_code_block = False
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if line.strip().startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue
        if not line.strip():
            continue
        if line.strip().startswith("<") and line.strip().endswith(">"):
            continue
        compact = re.sub(r"\s+", " ", line.strip())
        lines.append(compact)
    if not lines:
        return ""
    kept: list[str] = []
    total = 0
    for line in lines:
        projected = total + len(line) + (1 if kept else 0)
        if projected > limit:
            break
        kept.append(line)
        total = projected
    excerpt = "\n".join(kept).strip()
    if len(kept) < len(lines):
        excerpt += "\n..."
    return excerpt


def _markdown_sections(source: str, text: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    current_title = f"{source}: overview"
    current_lines: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if current_lines:
                sections.append((current_title, "\n".join(current_lines)))
            current_title = f"{source}: {line[3:].strip()}"
            current_lines = []
            continue
        if line.startswith("### "):
            if current_lines:
                sections.append((current_title, "\n".join(current_lines)))
            current_title = f"{source}: {line[4:].strip()}"
            current_lines = []
            continue
        current_lines.append(line)
    if current_lines:
        sections.append((current_title, "\n".join(current_lines)))
    return sections


@lru_cache(maxsize=1)
def _load_chat_doc_sections() -> tuple[tuple[str, str], ...]:
    sections: list[tuple[str, str]] = []
    for source_name, path in _iter_project_doc_sources():
        if not path.exists():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        sections.extend(_markdown_sections(source_name, text))
    return tuple(sections)


@lru_cache(maxsize=1)
def _load_chat_doc_summaries() -> tuple[tuple[str, str], ...]:
    summaries: list[tuple[str, str]] = []
    for source_name, path in _iter_project_doc_sources():
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        summary = _clean_markdown_excerpt(text, limit=320)
        if summary:
            summaries.append((source_name, summary))
    return tuple(summaries)


def _project_docs_overview() -> str:
    parts: list[str] = []
    total = 0
    for title, summary in _load_chat_doc_summaries():
        block = f"{title}\n{summary}"
        projected = total + len(block) + (2 if parts else 0)
        if projected > 5000:
            break
        parts.append(block)
        total = projected
    skill_context = get_skill_context(limit=1800)
    if skill_context:
        block = f"Professional Skill Context\n{skill_context}"
        projected = total + len(block) + (2 if parts else 0)
        if projected <= 6800:
            parts.append(block)
    if not parts:
        return "No project documentation overview is available."
    return "\n\n".join(parts)


def _refresh_project_docs_context(console: Any, *, announce: bool = False, reason: str = "startup") -> None:
    _load_chat_doc_sections.cache_clear()
    _load_chat_doc_summaries.cache_clear()
    _refresh_followup_docs_cache()
    refresh_skill_cache()
    sections = _load_chat_doc_sections()
    summaries = _load_chat_doc_summaries()
    if announce:
        skill_count = len(list_skill_documents())
        _print_info(
            console,
            f"Project docs context refreshed ({reason}). files={len(summaries)} sections={len(sections)} skills={skill_count}",
        )


def _expand_query_terms(text: str) -> list[str]:
    lowered = text.lower()
    terms = set(re.findall(r"[a-z0-9_+.-]+", lowered))
    semantic_groups = [
        (("格式", "数据格式", "format", "formats", "支持", "supported"), ("support matrix", "accepted formats", "bed", "bam", "cram", "vcf", "maf", "bigwig", "bedgraph", "wig")),
        (("编码器", "encoder", "encoders", "模型", "model", "models"), ("default encoder", "optional encoders", "ntv2", "epibert", "dnabert2", "hyenadna", "enformer", "coverage_profile", "lpwgs_cnv_profile", "vcf_signature")),
        (("cfdna", "血液活检", "blood", "blood-signal"), ("cfdna", "blood-signal", "cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "variant")),
        (("命令", "command", "shell", "cli"), ("shell", "commands", "liquid-agent", "scripts guide")),
    ]
    for triggers, expansions in semantic_groups:
        if any(token in text for token in triggers) or any(token in lowered for token in triggers):
            terms.update(expansions)
    return sorted(term for term in terms if term)


def _retrieve_doc_excerpts(query: str, *, limit: int = 3) -> list[tuple[str, str]]:
    terms = _expand_query_terms(query)
    if not terms:
        return []
    ranked: list[tuple[int, str, str]] = []
    for title, body in _load_chat_doc_sections():
        title_norm = title.lower()
        body_norm = body.lower()
        score = 0
        for term in terms:
            if term in title_norm:
                score += 6
            body_hits = body_norm.count(term)
            if body_hits:
                score += min(body_hits, 4)
        if score <= 0:
            continue
        ranked.append((score, title, _clean_markdown_excerpt(body)))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    unique: list[tuple[str, str]] = []
    seen_titles: set[str] = set()
    for _, title, excerpt in ranked:
        if title in seen_titles or not excerpt:
            continue
        seen_titles.add(title)
        unique.append((title, excerpt))
        if len(unique) >= limit:
            break
    return unique


def _format_doc_context(query: str) -> str:
    excerpts = _retrieve_doc_excerpts(query)
    if not excerpts:
        return "No closely matched project-doc excerpts were found."
    blocks = []
    for title, excerpt in excerpts:
        blocks.append(f"{title}\n{excerpt}")
    return "\n\n".join(blocks)


def _short_doc_excerpt(excerpt: str, *, limit: int = 260) -> str:
    compact = re.sub(r"\s+", " ", str(excerpt or "")).strip()
    if not compact:
        return ""
    # Tables are useful in docs, but unreadable in no-LLM chat fallback.
    compact = re.sub(r"\|[^.。!?！？]{80,}", "", compact).strip()
    if len(compact) <= limit:
        return compact
    cut = compact[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{cut or compact[:limit].rstrip()}..."


def _suggest_first_task(state: ShellState, text: str) -> str:
    chinese = bool(re.search(r"[\u4e00-\u9fff]", text))
    lowered = text.lower()
    if any(token in lowered for token in ("format", "formats", "encoder", "encoders", "编码器", "格式", "支持")):
        if state.active_path:
            return (
                "用 `/blood` 检查当前路径下检测到的 blood signal 和推荐 encoder。"
                if chinese
                else "Use `/blood` to inspect the detected blood signal and recommended encoder for the active path."
            )
        return (
            "先执行 `/use <dataset_or_subdir>`，再执行 `/blood` 查看支持的 signal 和推荐 encoder。"
            if chinese
            else "Start with `/use <dataset_or_subdir>`, then run `/blood` to inspect supported signals and the recommended encoder."
        )
    if state.active_path:
        return "用 `/plan` 查看当前路径的任务计划。" if chinese else "Use `/plan` to inspect the current task plan for the active path."
    return (
        "先执行 `/use <dataset_or_subdir>`，这样我才能扫描项目并给出第一个具体任务建议。"
        if chinese
        else "Start with `/use <dataset_or_subdir>` so I can inspect the project and suggest the first concrete task."
    )


_KNOWN_ENCODER_KEYS = (
    "ntv2",
    "epibert",
    "dnabert2",
    "hyenadna",
    "caduceus",
    "epcot",
    "enformer",
    "coverage_profile",
    "lpwgs_cnv_profile",
    "vcf_signature",
    "variant_effect_profile",
)

_METHOD_ADVICE_TOKENS = (
    "method",
    "methods",
    "analysis method",
    "bioinformatics method",
    "tool",
    "tools",
    "algorithm",
    "algorithms",
    "workflow choice",
    "best available",
    "state of the art",
    "sota",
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
    "nf-core",
    "methylseq",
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
    "star",
    "srnabench",
    "mirge",
    "ctc",
    "proteomics",
    "方法",
    "工具",
    "算法",
)


def _wants_method_advice(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(token in lowered for token in _METHOD_ADVICE_TOKENS)


def _faq_question_profile(text: str) -> dict[str, Any]:
    lowered = str(text or "").lower()
    stripped = lowered.strip()
    wants_methods = _wants_method_advice(text)
    return {
        "wants_formats": any(
            token in lowered
            for token in (
                "format",
                "formats",
                "data format",
                "data formats",
                "data type",
                "data types",
                "input type",
                "input types",
                "supported data",
                "support data",
                "文件格式",
                "格式",
                "数据类型",
                "支持什么数据",
                "能处理什么数据",
            )
        ),
        "wants_encoders": any(
            token in lowered
            for token in (
                "encoder",
                "encoders",
                "encoder model",
                "encoder models",
                "encoding model",
                "encoding models",
                "编码器",
                "模型",
            )
        ),
        "wants_commands": any(
            token in lowered
            for token in ("script", "scripts", "command", "commands", "cli", "命令", "脚本")
        ),
        "wants_methods": wants_methods,
        "wants_multimodal_help": False,
        "wants_docs_location": any(
            token in lowered
            for token in (
                "document",
                "documents",
                "documentation",
                "docs",
                "doc",
                "readme",
                "manual",
                "guide",
                "guides",
                "文档",
                "说明",
                "指南",
            )
        ),
        "wants_project_overview": any(
            token in lowered
            for token in (
                "what exactly you can do",
                "what exactly can you do",
                "what can you do",
                "what do you do",
                "functions you have",
                "introducing for the functions",
                "introduction to the functions",
                "each chapter",
                "all chapters",
                "project functions",
                "项目功能",
                "你能做什么",
                "功能介绍",
                "章节介绍",
            )
        ),
        "wants_cfdna_capabilities": "cfdna" in lowered and any(
            token in lowered
            for token in (
                "what",
                "which",
                "can do",
                "can you do",
                "function",
                "functions",
                "analysis",
                "visualization",
                "visualisation",
                "start",
                "how",
                "workflow",
                "能做",
                "功能",
                "怎么开始",
            )
        ),
        "wants_pathology_capabilities": False,
        "wants_preprocessing_capabilities": "preprocess" in lowered or "preprocessing" in lowered or "预处理" in lowered,
        "wants_blood_capabilities": ("blood" in lowered or "liquid biopsy" in lowered or "blood-biopsy" in lowered or "血液活检" in lowered)
        and any(token in lowered for token in ("what", "which", "can do", "can you do", "function", "functions", "encoding", "workflow", "能做", "功能")),
        "wants_followup": (
            stripped in {"what", "what?", "what？", "然后呢", "还有呢"}
            or any(
                stripped.startswith(token)
                for token in (
                    "go on",
                    "continue",
                    "tell me more",
                    "more details",
                    "so give to me",
                    "go deeper",
                    "继续",
                    "接着说",
                    "展开讲",
                    "细说",
                )
            )
        )
        and len(stripped) <= 32,
        "specific_encoder": next((name for name in _KNOWN_ENCODER_KEYS if name in lowered), None),
    }


def _format_support_lines(spec_map: dict[str, Any]) -> list[str]:
    lines = ["blood-signal input support:"]
    preferred_order = ("cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs", "ctdna_variant", "variant")
    for signal in preferred_order:
        spec = spec_map.get(signal)
        if spec is None:
            continue
        lines.append(f"- {signal}: accepted formats={', '.join(spec.input_formats)}.")
    return lines


def _encoder_support_lines(spec_map: dict[str, Any]) -> list[str]:
    lines = ["blood-signal encoder inventory:"]
    preferred_order = ("cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs", "ctdna_variant", "variant")
    for signal in preferred_order:
        spec = spec_map.get(signal)
        if spec is None:
            continue
        optional_encoders = ", ".join(spec.encoder_options)
        lines.append(
            f"- {signal}: default encoder={spec.default_encoder}; supported encoders={optional_encoders}."
        )
    return lines


def _specific_encoder_lines(spec_map: dict[str, Any], encoder_key: str) -> list[str]:
    lines = [f"encoder fact sheet for `{encoder_key}`:"]
    preferred_order = ("cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs", "ctdna_variant", "variant")
    found = False
    for signal in preferred_order:
        spec = spec_map.get(signal)
        if spec is None:
            continue
        if spec.default_encoder == encoder_key:
            found = True
            lines.append(
                f"- `{encoder_key}` is the default encoder for `{signal}`. Accepted inputs there are {', '.join(spec.input_formats)}."
            )
        elif encoder_key in set(spec.encoder_options):
            found = True
            lines.append(
                f"- `{encoder_key}` is an optional encoder for `{signal}`. The default there remains `{spec.default_encoder}`."
            )
    if encoder_key == "ntv2":
        found = True
        lines.append(
            "- `ntv2` is also used by the historical `scripts/encode_cfdna_foundation_features.py` BED/BED.GZ cfDNA foundation encoder."
        )
    if not found:
        lines.append(f"- `{encoder_key}` is not currently registered as a supported blood-signal encoder in this project.")
    return lines


def _docs_location_lines() -> list[str]:
    return [
        "project documentation locations:",
        "- `README.full.md`: long-form project narrative and fallback detailed guide.",
        "- `README.md`: short landing-page style overview.",
        "- `scripts/README.md`: command cookbook.",
        "- `docs/index.md`: docs-site overview.",
        "- `docs/getting-started/`: install and shell guidance.",
        "- `docs/guides/`: preprocessing, blood encoding, cfDNA analysis, and professional skills.",
        "- `docs/reference/`: components, CLI entrypoints, and Python API notes.",
    ]


def _project_overview_lines() -> list[str]:
    return [
        "main functional chapters:",
        "- blood-signal preprocessing: cleanup, filtering, region summarisation, background-aware epigenomic routes, LPWGS correction, segmentation, arm-burden summaries, and variant-table QC.",
        "- blood-signal encoding: cfChIP, cfMeDIP / MeDIP, LPWGS / ULPWGS, and variant feature encoding with signal-specific default encoders and reusable feature-store outputs.",
        "- cfDNA downstream analysis and visualization: standard feature-space analysis plus raw or near-raw signal inspection, including region-signal, CNV, fragmentomics, VAF, motif, and browser-track style views.",
        "- professional skill memory: reusable liquid-biopsy, genetics, genomics, and cancer-research reasoning notes distilled from papers or expert observations.",
        "- agent shell utilities: project scanning, natural-language planning, recommendation tracking, execution follow-up, result interpretation, and safe auto-recovery on failed executions.",
    ]


def _cfdna_capability_lines() -> list[str]:
    return [
        "cfDNA analysis chapters:",
        "- standard cfDNA analysis: distance summaries, nearest-neighbour style comparisons, outlier detection, sample correlation, region-signal summaries, CNV summaries, arm-burden summaries, and segment summaries when available.",
        "- standard cfDNA visualization: UMAP/t-SNE/PCA feature-space scatter, metadata-coloured cohort views, cosine/correlation heatmaps, region-signal plots, and CNV cohort plots.",
        "- raw-signal visualisation: fragment-length plots, genome-wide signal profiles, sample-by-bin heatmaps, region metaprofiles, VAF plots, arm-level burden plots, motif plots, and browser-track style exports.",
        "- raw-signal numeric analysis: fragmentomics summaries, region-level numeric summaries, variant/VAF summaries, longitudinal signal summaries, arm-level burden summaries, and browser-track inventories.",
        "- entrypoints: `scripts/run_cfdna_analysis_suite.py`, `scripts/run_cfdna_plot_suite.py`, `scripts/run_cfdna_raw_signal_analysis_suite.py`, and `scripts/run_cfdna_raw_signal_suite.py`.",
    ]


def _preprocessing_capability_lines() -> list[str]:
    return [
        "preprocessing chapters:",
        "- epigenomic preprocessing: interval cleanup, panel summaries, background-aware cfChIP routes, and scale-normalised cfMeDIP / MeDIP summaries.",
        "- LPWGS preprocessing: cleanup, GC-aware CNV-ready binning, segmentation, and arm-burden outputs.",
        "- variant preprocessing: table normalisation, strict somatic filtering, and matched-normal aware routes.",
        "- main entrypoints: `scripts/preprocess_epigenomic_signal.py`, `scripts/preprocess_lpwgs_signal.py`, and `scripts/preprocess_variant_signal.py`.",
    ]


def _method_advice_fact_lines(state: ShellState, text: str, *, max_methods: int = 6) -> list[str]:
    profile = _profile_for_method_advice(state.active_path, state)
    advice = recommend_liquid_biopsy_methods(
        query=text,
        input_path=state.active_path,
        profile=profile,
        limit=max_methods,
    )
    return format_method_advice_lines(advice, max_methods=max_methods)


def _recent_topic_hint(state: ShellState) -> str | None:
    recent = " ".join(str(item.get("content") or "") for item in state.chat_history[-8:]).lower()
    if not recent:
        return None
    if any(
        token in recent
        for token in (
            "what exactly you can do",
            "what exactly can you do",
            "what can you do",
            "functions you have",
            "each chapter",
            "all chapters",
            "main functional chapters",
        )
    ):
        return "project"
    if any(token in recent for token in ("readme.full.md", "scripts/readme.md", "docs/index.md", "project documentation locations")):
        return "docs"
    if any(token in recent for token in ("cfdna", "cfdna analysis", "raw-signal", "fragmentomics", "cnv", "vaf")):
        return "cfdna"
    if any(token in recent for token in _METHOD_ADVICE_TOKENS):
        return "methods"
    if any(token in recent for token in ("preprocess", "preprocessing", "gc-corrected", "strict somatic", "matched normal")):
        return "preprocessing"
    if any(token in recent for token in ("blood-signal", "blood signal", "cfchip", "cfmedip", "lpwgs", "encoder")):
        return "blood"
    return None


def _project_faq_context(state: ShellState, text: str) -> str | None:
    lowered = text.lower()
    profile = _faq_question_profile(text)
    topic_hint = (state.current_topic or _recent_topic_hint(state)) if profile["wants_followup"] else None
    if not any(
        (
            profile["wants_formats"],
            profile["wants_encoders"],
            profile["wants_commands"],
            profile["wants_docs_location"],
            profile["wants_project_overview"],
            profile["wants_cfdna_capabilities"],
            profile["wants_preprocessing_capabilities"],
            profile["wants_blood_capabilities"],
            profile["wants_methods"],
            topic_hint,
            profile["specific_encoder"],
        )
    ):
        return None

    lines = ["Structured project facts:"]
    if profile["wants_project_overview"]:
        lines.extend(_project_overview_lines())
    if profile["wants_cfdna_capabilities"]:
        lines.extend(_cfdna_capability_lines())
    if profile["wants_preprocessing_capabilities"]:
        lines.extend(_preprocessing_capability_lines())
    if profile["wants_methods"]:
        lines.extend(_method_advice_fact_lines(state, text, max_methods=7))
    if topic_hint == "project" and not profile["wants_project_overview"]:
        lines.extend(_project_overview_lines())
    elif topic_hint == "cfdna" and not profile["wants_cfdna_capabilities"]:
        lines.extend(_cfdna_capability_lines())
    elif topic_hint == "preprocessing" and not profile["wants_preprocessing_capabilities"]:
        lines.extend(_preprocessing_capability_lines())
    elif topic_hint == "methods" and not profile["wants_methods"]:
        lines.extend(_method_advice_fact_lines(state, text, max_methods=7))
    elif topic_hint == "docs" and not profile["wants_docs_location"]:
        lines.extend(_docs_location_lines())
    if profile["wants_docs_location"]:
        lines.extend(_docs_location_lines())
    try:
        from liquidbiopsy_agent.encoding_catalog import list_supported_blood_signal_specs

        spec_map = list_supported_blood_signal_specs()
        if profile["specific_encoder"]:
            lines.extend(_specific_encoder_lines(spec_map, str(profile["specific_encoder"])))
        if profile["wants_formats"] and not profile["wants_encoders"]:
            lines.extend(_format_support_lines(spec_map))
        elif profile["wants_encoders"] and not profile["wants_formats"]:
            lines.extend(_encoder_support_lines(spec_map))
        elif profile["wants_formats"] or profile["wants_encoders"]:
            lines.extend(_format_support_lines(spec_map))
            lines.extend(_encoder_support_lines(spec_map))
    except Exception:
        doc_excerpts = _retrieve_doc_excerpts(text)
        if doc_excerpts:
            lines.append("relevant documentation excerpts:")
            for title, excerpt in doc_excerpts:
                lines.append(f"- {title}: {excerpt}")

    if profile["wants_commands"]:
        lines.extend(
            [
                "main entrypoints:",
                "- `liquid-agent`: top-level shell.",
                "- `scripts/preprocess_epigenomic_signal.py`: preprocess cfChIP / cfMeDIP / MeDIP inputs.",
                "- `scripts/preprocess_lpwgs_signal.py`: preprocess LPWGS / ULPWGS interval or alignment inputs.",
                "- `scripts/preprocess_variant_signal.py`: preprocess VCF / MAF / tabular variant inputs.",
                "- `scripts/encode_cfdna_foundation_features.py`: historical BED/BED.GZ cfDNA foundation encoder.",
                "- `scripts/encode_epigenomic_signal_features.py`: cfChIP / cfMeDIP / MeDIP inputs.",
                "- `scripts/encode_lpwgs_features.py`: LPWGS / ULPWGS inputs.",
                "- `scripts/encode_variant_features.py`: VCF / MAF variant inputs.",
                "- `scripts/run_cfdna_plot_suite.py` and `scripts/run_cfdna_analysis_suite.py`: cfDNA downstream visualization and analysis.",
                "- `scripts/run_cfdna_raw_signal_suite.py` and `scripts/run_cfdna_raw_signal_analysis_suite.py`: raw or near-raw cfDNA signal visualisation and numeric analysis.",
                "- `scripts/run_liquid_biopsy_method_advisor.py`: method/tool advice for fragmentomics, methylation, CNV, variants, cfRNA, EV-miRNA, CTC, and proteomics.",
            ]
        )

    return "\n".join(lines) if len(lines) > 1 else None


def _project_faq_compact_response(state: ShellState, text: str) -> str | None:
    faq_context = _project_faq_context(state, text)
    if faq_context is None:
        return None
    lowered = text.lower()
    chinese = bool(re.search(r"[\u4e00-\u9fff]", text))
    profile = _faq_question_profile(text)
    topic_hint = (state.current_topic or _recent_topic_hint(state)) if profile["wants_followup"] else None
    lines: list[str] = []
    if profile["wants_followup"] and topic_hint == "project":
        if chinese:
            lines.extend(
                [
                    "接着刚才的项目总览说，当前最重要的四个功能章节是：",
                    "- blood preprocessing：清洗、过滤、区域汇总、背景感知的表观组预处理、LPWGS 校正和 variant 表质控。",
                    "- blood encoding：cfChIP、cfMeDIP / MeDIP、LPWGS / ULPWGS、variant 编码和可复用 feature stores。",
                    "- cfDNA downstream：标准分析/可视化，以及 raw-signal 的 fragmentomics、CNV、VAF、motif 和 browser-track 风格检查。",
                    "- agent shell / skills：自然语言规划、自动运行、结果解释、失败恢复和专业 skill 记忆。",
                ]
            )
        else:
            lines.extend(
                [
                    "Continuing the project-overview thread, the four main chapters are:",
                    "- blood preprocessing: cleanup, filtering, region summaries, background-aware epigenomic preprocessing, LPWGS correction, and variant-table QC.",
                    "- blood encoding: cfChIP, cfMeDIP / MeDIP, LPWGS / ULPWGS, variant encoding, and reusable blood feature stores.",
                    "- cfDNA downstream work: standard analysis/visualisation plus raw-signal inspection for fragmentomics, CNV, VAF, motifs, and browser-track style outputs.",
                    "- agent shell and skills: natural-language planning, autopilot execution, result interpretation, safe recovery, and reusable professional skill memory.",
                ]
            )
        lines.append(f"建议的下一步：{_suggest_first_task(state, text)}" if chinese else f"Suggested next step: {_suggest_first_task(state, text)}")
        return "\n".join(lines)

    if profile["wants_followup"] and topic_hint == "cfdna":
        if chinese:
            lines.extend(
                [
                    "接着刚才的 cfDNA 话题说，当前主要是两条线：",
                    "- standard cfDNA analysis / visualization：feature-space、相关性、outlier、region-signal、CNV、arm burden、segments。",
                    "- raw-signal suites：fragment length、genome-wide profiles、region metaprofiles、VAF、motif、timeline 和数值汇总。",
                ]
            )
        else:
            lines.extend(
                [
                    "Continuing the cfDNA topic, there are two main tracks here:",
                    "- standard cfDNA analysis / visualisation: feature-space views, correlation, outlier detection, region-signal summaries, CNV, arm burden, and segment-aware cohort plots.",
                    "- raw-signal suites: fragment-length views, genome-wide profiles, region metaprofiles, VAF summaries, motif views, timeline heatmaps, and numeric raw-signal summaries.",
                ]
            )
        lines.append(f"建议的下一步：{_suggest_first_task(state, text)}" if chinese else f"Suggested next step: {_suggest_first_task(state, text)}")
        return "\n".join(lines)

    if profile["wants_methods"] or (profile["wants_followup"] and topic_hint == "methods"):
        method_lines = _method_advice_fact_lines(state, text, max_methods=7)
        if chinese:
            lines.append("当前 method advisor 会把成熟外部工具和项目内部安全 fallback 分开看。")
            lines.extend(method_lines)
            lines.append(f"建议的下一步：{_suggest_first_task(state, text)}")
        else:
            lines.append("The method advisor separates mature optional external tools from internal safe fallback routes.")
            lines.extend(method_lines)
            lines.append(f"Suggested next step: {_suggest_first_task(state, text)}")
        return "\n".join(lines)

    try:
        from liquidbiopsy_agent.encoding_catalog import list_supported_blood_signal_specs

        spec_map = list_supported_blood_signal_specs()
        if profile["wants_project_overview"]:
            if chinese:
                lines.extend(
                    [
                        "当前项目可以按 4 个功能章节来理解。",
                        "- 血液信号预处理：做区间、LPWGS 和 variant 的清洗、过滤、汇总和标准化。",
                        "- 血液信号编码：对 cfChIP、cfMeDIP / MeDIP、LPWGS / ULPWGS 和 variant 做特征编码。",
                        "- cfDNA 下游：做标准分析/可视化，以及 raw-signal 级别的检查和数值汇总。",
                        "- agent shell / skills：做项目扫描、自然语言任务规划、自动执行、结果解释、失败恢复和专业知识沉淀。",
                    ]
                )
            else:
                lines.extend(
                [
                        "The project is easiest to understand in four chapters.",
                        "- blood preprocessing: cleanup, filtering, summarisation, and assay-specific normalisation.",
                        "- blood encoding: feature encoding for cfChIP, cfMeDIP / MeDIP, LPWGS / ULPWGS, and variant inputs.",
                        "- cfDNA downstream work: standard analysis/visualisation plus raw-signal inspection.",
                        "- agent shell and skills: project scanning, natural-language planning, autopilot execution, result interpretation, safe recovery, and professional knowledge capture.",
                    ]
                )
            lines.append(f"建议的下一步：{_suggest_first_task(state, text)}" if chinese else f"Suggested next step: {_suggest_first_task(state, text)}")
            return "\n".join(lines)

        if profile["wants_cfdna_capabilities"]:
            if chinese:
                lines.extend(
                    [
                        "当前 cfDNA 相关能力分成两条主线。",
                        "- standard cfDNA analysis / visualization：做 feature-space 散点图、样本相关性、outlier、region-signal、CNV、arm burden、segments 等。",
                        "- raw-signal suites：做 fragment length、genome-wide signal、region metaprofile、VAF、arm burden、motif、timeline 等图和数值汇总。",
                        "- 入口脚本主要是 `scripts/run_cfdna_analysis_suite.py`、`scripts/run_cfdna_plot_suite.py`、`scripts/run_cfdna_raw_signal_analysis_suite.py`、`scripts/run_cfdna_raw_signal_suite.py`。",
                    ]
                )
            else:
                lines.extend(
                    [
                        "The current cfDNA functionality has two main tracks.",
                        "- standard cfDNA analysis / visualisation: feature-space scatter, correlation, outlier detection, region-signal summaries, CNV summaries, arm burden, and segment-aware cohort views.",
                        "- raw-signal suites: fragment-length plots, genome-wide signal profiles, region metaprofiles, VAF summaries, arm burden, motif views, timeline heatmaps, and numeric raw-signal summaries.",
                        "- the main entrypoints are `scripts/run_cfdna_analysis_suite.py`, `scripts/run_cfdna_plot_suite.py`, `scripts/run_cfdna_raw_signal_analysis_suite.py`, and `scripts/run_cfdna_raw_signal_suite.py`.",
                    ]
                )
            lines.append(f"建议的下一步：{_suggest_first_task(state, text)}" if chinese else f"Suggested next step: {_suggest_first_task(state, text)}")
            return "\n".join(lines)

        if profile["wants_docs_location"]:
            if chinese:
                lines.extend(
                    [
                        "项目文档主要分成四层：`README.full.md` 是长版业务说明，`README.md` 是短首页，`scripts/README.md` 是命令行 cookbook，`docs/` 目录是模块化站点文档。",
                        "如果你要找交互 shell、预处理、编码、cfDNA 分析或 skill 记忆这些细节，优先看 `docs/getting-started/`、`docs/guides/` 和 `docs/reference/`。",
                    ]
                )
            else:
                lines.extend(
                    [
                        "The project documentation lives in four main places: `README.full.md` for the long-form project brief, `README.md` for the short landing page, `scripts/README.md` for the command cookbook, and the modular docs pages under `docs/`.",
                        "For workflow details, start with `docs/getting-started/`, then `docs/guides/`, and finally `docs/reference/`.",
                    ]
                )
            lines.append(f"建议的下一步：{_suggest_first_task(state, text)}" if chinese else f"Suggested next step: {_suggest_first_task(state, text)}")
            return "\n".join(lines)

        if profile["specific_encoder"]:
            encoder_key = str(profile["specific_encoder"])
            uses_default = [
                signal
                for signal, spec in spec_map.items()
                if getattr(spec, "default_encoder", None) == encoder_key
            ]
            uses_optional = [
                signal
                for signal, spec in spec_map.items()
                if encoder_key in set(getattr(spec, "encoder_options", ())) and getattr(spec, "default_encoder", None) != encoder_key
            ]
            if chinese:
                lines.append(f"`{encoder_key}` 是当前项目里真实在用或可选的 blood-signal encoder。")
                if uses_default:
                    lines.append(f"它现在作为默认 encoder 用在：{', '.join(f'`{name}`' for name in sorted(uses_default))}。")
                if uses_optional:
                    lines.append(f"它还可以作为可选 encoder 用在：{', '.join(f'`{name}`' for name in sorted(uses_optional))}。")
                if encoder_key == "ntv2":
                    lines.append("另外，历史上的 `scripts/encode_cfdna_foundation_features.py` 也会用 `ntv2` 去做 BED/BED.GZ 的 cfDNA foundation encoding。")
            else:
                lines.append(f"`{encoder_key}` is a real supported blood-signal encoder in this project.")
                if uses_default:
                    lines.append(f"It is the default encoder for {', '.join(f'`{name}`' for name in sorted(uses_default))}.")
                if uses_optional:
                    lines.append(f"It is also available as an optional encoder for {', '.join(f'`{name}`' for name in sorted(uses_optional))}.")
                if encoder_key == "ntv2":
                    lines.append("It is also used by the historical `scripts/encode_cfdna_foundation_features.py` BED/BED.GZ cfDNA foundation encoder.")
            lines.append(f"建议的下一步：{_suggest_first_task(state, text)}" if chinese else f"Suggested next step: {_suggest_first_task(state, text)}")
            return "\n".join(lines)

        if chinese:
            if profile["wants_encoders"] and not profile["wants_formats"]:
                lines.append("当前 blood-signal encoder 可以按 4 组来理解。")
                lines.append(
                    "- 表观/区间类：`cfchip_seq` 默认 `ntv2`；`cfmedip_seq` / `medip_seq` 默认 `epibert`；可选还有 `dnabert2`、`hyenadna`、`caduceus`、`epcot`、`enformer`。"
                )
                lines.append(
                    "- 连续轨道类：默认走 `coverage_profile`。"
                )
                lines.append(
                    "- LPWGS / ULPWGS：默认 `lpwgs_cnv_profile`，`coverage_profile` 和 DNA foundation encoders 只作为可选路线。"
                )
                lines.append(
                    "- 变异类：默认 `vcf_signature`；如果已有 `CADD / SpliceAI / DeepSEA` 这类 effect 分数，可选 `variant_effect_profile`。"
                )
            elif profile["wants_formats"] and not profile["wants_encoders"]:
                lines.append("当前 blood-signal 支持的数据主要分成 3 大类。")
                lines.extend(
                    [
                        "- 表观/区间类：`bed/bed.gz`、`narrowPeak/broadPeak/gappedPeak`、`bam/cram`、`bedGraph/WIG/bigWig`。",
                        "- LPWGS / ULPWGS：`bed/bed.gz`、`bam/cram`、`cnv_parquet`、`bedGraph/WIG/bigWig`。",
                        "- 变异类：`vcf/vcf.gz`、`maf/maf.gz/maf.tsv(.gz)`。",
                    ]
                )
            elif profile["wants_commands"]:
                lines.extend(
                    [
                        "对应入口脚本主要是：",
                        "- `liquid-agent`：总 shell",
                        "- `scripts/preprocess_epigenomic_signal.py`：预处理 cfChIP / cfMeDIP / MeDIP",
                        "- `scripts/preprocess_lpwgs_signal.py`：预处理 LPWGS / ULPWGS",
                        "- `scripts/preprocess_variant_signal.py`：预处理 VCF / MAF / variant table",
                        "- `scripts/encode_epigenomic_signal_features.py`：cfChIP / cfMeDIP / MeDIP",
                        "- `scripts/encode_lpwgs_features.py`：LPWGS / ULPWGS",
                        "- `scripts/encode_variant_features.py`：VCF / MAF",
                    ]
                )
            else:
                lines.append("当前 blood-signal 层既支持多种数据格式，也支持按 signal family 选择不同 encoder。")
            lines.append(f"建议的下一步：{_suggest_first_task(state, text)}")
        else:
            if profile["wants_encoders"] and not profile["wants_formats"]:
                lines.append("The current blood-signal encoders are easiest to understand in four groups.")
                lines.append(
                    "- Interval / epigenomic signals: `cfchip_seq` defaults to `ntv2`; `cfmedip_seq` and `medip_seq` default to `epibert`; optional sequence encoders include `dnabert2`, `hyenadna`, `caduceus`, `epcot`, and `enformer`."
                )
                lines.append(
                    "- Continuous track inputs use `coverage_profile`."
                )
                lines.append(
                    "- LPWGS / ULPWGS defaults to `lpwgs_cnv_profile`; `coverage_profile` and DNA foundation encoders remain optional there."
                )
                lines.append(
                    "- Variant inputs default to `vcf_signature`; `variant_effect_profile` becomes available when the table already includes effect-model scores such as `CADD`, `SpliceAI`, or `DeepSEA`."
                )
            elif profile["wants_formats"] and not profile["wants_encoders"]:
                lines.append("The currently supported blood-signal inputs fall into three broad groups.")
                lines.extend(
                    [
                        "- Interval / epigenomic inputs: `bed/bed.gz`, peak files, `bam/cram`, and continuous tracks such as `bedGraph/WIG/bigWig`.",
                        "- LPWGS / ULPWGS inputs: `bed/bed.gz`, `bam/cram`, `cnv_parquet`, and continuous tracks such as `bedGraph/WIG/bigWig`.",
                        "- Variant inputs: `vcf/vcf.gz` and `maf/maf.gz/maf.tsv(.gz)`.",
                    ]
                )
            elif profile["wants_commands"]:
                lines.extend(
                    [
                        "Main entrypoints:",
                        "- `liquid-agent` for the top-level shell",
                        "- `scripts/preprocess_epigenomic_signal.py` for epigenomic blood preprocessing",
                        "- `scripts/preprocess_lpwgs_signal.py` for LPWGS / ULPWGS preprocessing",
                        "- `scripts/preprocess_variant_signal.py` for variant-table preprocessing",
                        "- `scripts/encode_epigenomic_signal_features.py` for cfChIP / cfMeDIP / MeDIP",
                        "- `scripts/encode_lpwgs_features.py` for LPWGS / ULPWGS",
                        "- `scripts/encode_variant_features.py` for VCF / MAF",
                    ]
                )
            else:
                lines.append("The current blood-signal layer supports multiple input types and multiple encoder choices, and I can narrow it down once you say whether you mean formats, encoders, or commands.")
            lines.append(f"Suggested next step: {_suggest_first_task(state, text)}")
        return "\n".join(lines)
    except Exception:
        return _project_faq_response(state, text)


def _project_faq_response(state: ShellState, text: str) -> str | None:
    faq_context = _project_faq_context(state, text)
    if faq_context is None:
        return None
    chinese = bool(re.search(r"[\u4e00-\u9fff]", text))
    lines = [
        (
            "我是 Liquid Agent，负责这个 LiquidBiopsy Agent 项目的交互式前端，重点覆盖液体活检数据预处理、血液信号编码、cfDNA 下游分析、可视化和自动化执行。"
            if chinese
            else _project_intro_text()
        ),
        faq_context,
        f"建议的下一步：{_suggest_first_task(state, text)}" if chinese else f"Suggested next step: {_suggest_first_task(state, text)}",
    ]
    return "\n".join(lines)


def _faq_chat_prompt(state: ShellState, text: str, faq_context: str) -> str:
    next_step = _suggest_first_task(state, text)
    profile = _faq_question_profile(text)
    session_state = _session_runtime_snapshot(state)
    if profile["wants_methods"]:
        focus = "Focus on mature liquid-biopsy analysis methods and tools, local availability, and internal safe fallback routes. Do not answer as an encoder inventory."
    elif profile["wants_encoders"] and not profile["wants_formats"]:
        focus = "Focus on encoders and model choices. Do not spend most of the answer on input data formats."
    elif profile["wants_formats"] and not profile["wants_encoders"]:
        focus = "Focus on supported data and file formats. Only mention encoders briefly if they are directly relevant."
    elif profile["wants_docs_location"]:
        focus = "Answer where the documentation lives in the repository. Be concrete about file and folder locations."
    elif profile["specific_encoder"]:
        focus = f"Answer specifically about `{profile['specific_encoder']}` rather than restating the whole support matrix."
    else:
        focus = "Answer the specific question first, then give one concrete next step."
    return (
        "You are Liquid Agent, answering a project-specific support question. "
        "Answer in the user's language. Use the structured project facts below as authoritative. "
        "Open with the answer itself. Do not start with greetings, filler, or meta commentary. "
        "Do not answer with a one-line vague summary. "
        "Do not dump the entire support matrix unless the user explicitly asked for the full matrix. "
        "Instead, synthesize only the relevant subset of project facts, answer the specific question directly, "
        "and end with one concrete next step. Prefer 2-6 compact sentences or a short list when the question is factual. "
        "Keep the tone conversational, not mechanical.\n"
        f"Answer focus:\n{focus}\n"
        f"Session runtime state:\n{session_state}\n"
        f"Suggested next step:\n{next_step}\n"
        f"Structured project facts:\n{faq_context}\n"
        f"User message:\n{text}"
    )


def _faq_repair_prompt(state: ShellState, text: str, faq_context: str, draft: str) -> str:
    next_step = _suggest_first_task(state, text)
    profile = _faq_question_profile(text)
    session_state = _session_runtime_snapshot(state)
    if profile["wants_methods"]:
        repair_focus = "List concrete method/tool names, what signal families they fit, whether they are optional external dependencies, and the internal safe fallback route."
    elif profile["wants_encoders"] and not profile["wants_formats"]:
        repair_focus = "List the actual encoder names and defaults. Do not drift into a data-format answer."
    elif profile["wants_formats"] and not profile["wants_encoders"]:
        repair_focus = "List the actual supported input formats. Do not drift into an encoder inventory."
    elif profile["wants_docs_location"]:
        repair_focus = "Answer with concrete repository file and folder locations."
    elif profile["specific_encoder"]:
        repair_focus = f"Answer specifically about `{profile['specific_encoder']}` and where it is used."
    else:
        repair_focus = "Answer the user's actual question directly and concretely."
    return (
        "Rewrite the answer below because it was too vague, too short, or too meta. "
        "Answer in the user's language. "
        "Open with the answer itself. Do not greet the user. Do not say 'you're asking about'. "
        "Use only the project facts below. "
        "If the question is factual, prefer a compact direct paragraph or short list with concrete names, paths, or defaults. "
        "End with one concrete next step.\n"
        f"Repair focus:\n{repair_focus}\n"
        f"Session runtime state:\n{session_state}\n"
        f"Suggested next step:\n{next_step}\n"
        f"Structured project facts:\n{faq_context}\n"
        f"User message:\n{text}\n"
        f"Previous draft to repair:\n{draft}"
    )


def _response_too_thin(text: str | None) -> bool:
    if not text:
        return True
    stripped = text.strip()
    if len(stripped) < 70:
        return True
    lowered = stripped.lower()
    if (
        any(token in lowered for token in ("you're asking about", "i can definitely help", "hey there", "hello!"))
        and len(stripped) < 220
    ):
        return True
    if len(stripped) < 140 and len(stripped.splitlines()) < 2 and len(stripped.split("。")) < 2 and len(stripped.split(".")) < 2:
        return True
    return False


def _response_needs_repair(text: str | None) -> bool:
    if _response_too_thin(text):
        return True
    if not text:
        return True
    stripped = text.strip()
    lowered = stripped.lower()
    if lowered.startswith(("you're asking", "i've just provided", "hello!", "hello,", "hey there")):
        return True
    if len(stripped) >= 40 and stripped[-1].isalnum():
        tail = stripped[-32:].lower()
        if not re.search(r"[.!?。！？`)]$", stripped):
            if any(token in tail for token in ("this", "that", "including", "which includes", "such as", "for this", "we can perform", "it enables", "cf")):
                return True
    return False


def _faq_response_missing_required_content(text: str | None, profile: dict[str, Any]) -> bool:
    if not text:
        return True
    lowered = text.lower()
    if profile["wants_project_overview"]:
        required_hits = sum(
            token in lowered
            for token in (
                "preprocessing",
                "encoding",
                "analysis",
                "visual",
                "skill",
                "autopilot",
                "agent shell",
            )
        )
        return required_hits < 4
    if profile["wants_cfdna_capabilities"]:
        return not ("raw" in lowered and "analysis" in lowered and ("visual" in lowered or "plot" in lowered))
    if profile["wants_methods"]:
        method_hits = sum(
            token in lowered
            for token in (
                "finaletoolkit",
                "cfdnapro",
                "lbfextract",
                "cfdnafe",
                "cfdnaanalyzer",
                "emit",
                "deepfrag",
                "ichorcna",
                "qdnaseq",
                "wisecondorx",
                "hmmcopy",
                "cnvkit",
                "facets",
                "purecn",
                "bayescnv",
                "freec",
                "qsea",
                "bismark",
                "methyldackel",
                "finaleme",
                "cftools",
                "methylbert",
                "cfdecon",
                "celfeer",
                "uxm",
                "methatlas",
                "cfnome",
                "metdecode",
                "cpgpt",
                "methylgpt",
                "methformer",
                "fgbio",
                "mutect",
            )
        )
        return method_hits < 2 or not ("fallback" in lowered or "internal" in lowered)
    if profile["wants_encoders"] and not profile["wants_formats"]:
        encoder_hits = sum(
            token in lowered
            for token in (
                "ntv2",
                "epibert",
                "lpwgs_cnv_profile",
                "vcf_signature",
                "coverage_profile",
            )
        )
        return encoder_hits < 3
    if profile["wants_formats"] and not profile["wants_encoders"]:
        format_hits = sum(token in lowered for token in ("bed", "bam", "cram", "vcf", "maf", "bigwig", "bedgraph"))
        return format_hits < 3
    if profile["wants_docs_location"]:
        return not ("readme" in lowered and "docs/" in lowered)
    return False


def _recent_chat_context(state: ShellState, *, max_turns: int = 4) -> str:
    history = state.chat_history[-(max_turns * 2) :]
    if not history:
        return "None"
    lines: list[str] = []
    for item in history:
        role = str(item.get("role") or "user")
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        lines.append(f"{role}: {content}")
    return "\n".join(lines) if lines else "None"


def _local_chat_intent_response(state: ShellState, text: str) -> str | None:
    """Answer common support/navigation questions when the LLM is unavailable."""
    lowered = str(text or "").lower()
    stripped = lowered.strip()
    chinese = bool(re.search(r"[\u4e00-\u9fff]", text))
    active = bool(state.active_path)
    next_step = _suggest_first_task(state, text)

    def finish(lines: list[str]) -> str:
        tail = f"建议的下一步：{next_step}" if chinese else f"Suggested next step: {next_step}"
        return "\n".join([*lines, tail])

    greeting_tokens = {"hello", "hello!", "hi", "hi!", "hey", "hey!", "你好", "您好", "哈喽"}
    if stripped in greeting_tokens:
        if chinese:
            return finish(
                [
                    "你好，我是 Liquid Agent。你可以直接聊天，也可以告诉我本机上的数据集文件夹路径，我会自动把它设为当前工作区。",
                    "如果现在还没有数据，也可以先问我支持哪些液体活检输入、怎么运行分析、结果会在哪里显示。",
                ]
            )
        return finish(
            [
                "Hello, I am Liquid Agent. You can chat here, or tell me a local dataset folder path and I will attach it as the active workspace.",
                "If you do not have data ready yet, ask about supported liquid-biopsy inputs, how a run works, or where results appear.",
            ]
        )

    if _wants_method_advice(text):
        method_lines = _method_advice_fact_lines(state, text, max_methods=7)
        if chinese:
            return finish(
                [
                    "可以。这里的方法建议层会先匹配液体活检信号类型，再区分成熟外部工具、当前本地依赖状态和项目内部 fallback。",
                    *method_lines,
                ]
            )
        return finish(
            [
                "Yes. The method advisor first matches the liquid-biopsy signal family, then separates mature optional external tools from local availability and internal fallback routes.",
                *method_lines,
            ]
        )

    if any(token in lowered for token in ("vaf", "variant allele fraction", "变异等位基因频率")):
        if chinese:
            return finish(
                [
                    "VAF 是 variant allele fraction，通常表示某个位点上支持变异的 reads 占总 reads 的比例。",
                    "在液体活检里，它常用于观察 ctDNA 变异信号、样本趋势和质控异常；如果你挂载 VCF、MAF 或整理后的 variant 表，我可以帮你做 VAF 摘要和后续检查。",
                ]
            )
        return finish(
            [
                "VAF means variant allele fraction: the fraction of reads at a locus that support the variant allele.",
                "In liquid-biopsy work it is useful for ctDNA signal review, sample-level trends, and QC checks. If you attach VCF, MAF, or variant-table inputs, I can summarize VAF patterns and suggest follow-up checks.",
            ]
        )

    if any(token in lowered for token in ("fragmentomics", "fragment length", "fragmentation", "片段组", "片段长度")):
        if chinese:
            return finish(
                [
                    "Fragmentomics 主要看 cfDNA 片段长度、片段末端、区域分布和样本间模式差异。",
                    "有真实数据后，我会先扫描输入类型，再建议适合的 raw-signal 或数值汇总任务，例如 fragment-length 分布、区域 metaprofile 或样本级异常检查。",
                ]
            )
        return finish(
            [
                "Fragmentomics looks at cfDNA fragment length, fragment-end behavior, regional distribution, and sample-level pattern differences.",
                "Once a dataset is attached, I can scan the files and suggest the right raw-signal or numeric summaries, such as fragment-length distributions, regional metaprofiles, or sample-level outlier checks.",
            ]
        )

    if any(token in lowered for token in ("cnv", "copy number", "copy-number", "arm burden", "拷贝数")):
        if chinese:
            return finish(
                [
                    "CNV 分析关注基因组区域的 copy-number 增益或缺失；液体活检里常见的是 bin-level、segment-level 和 chromosome-arm burden 摘要。",
                    "如果数据里有 LPWGS、ULPWGS 或 CNV 表，我可以规划 CNV 汇总、arm burden 图和样本级异常检查。",
                ]
            )
        return finish(
            [
                "CNV analysis looks for copy-number gains or losses across genomic regions. In this project, that usually means bin-level, segment-level, and chromosome-arm burden summaries.",
                "If the dataset contains LPWGS, ULPWGS, or CNV tables, I can plan CNV summaries, arm-burden plots, and sample-level anomaly checks.",
            ]
        )

    if any(token in lowered for token in ("methylation", "medip", "cfmedip", "甲基化")):
        if chinese:
            return finish(
                [
                    "甲基化相关输入通常会走 cfMeDIP / MeDIP 或区域信号路线，重点是把原始或近原始信号整理成可比较的区域特征。",
                    "挂载数据后，我会先判断文件格式和 assay family，再建议预处理、编码和下游可视化步骤。",
                ]
            )
        return finish(
            [
                "Methylation-oriented inputs usually go through cfMeDIP / MeDIP or regional-signal routes, turning raw or near-raw signal into comparable region features.",
                "After you attach data, I will inspect the file formats and assay family, then suggest preprocessing, encoding, and downstream visualization steps.",
            ]
        )

    attach_markers = (
        "attach",
        "add data",
        "add dataset",
        "dataset folder",
        "data folder",
        "folder path",
        "data path",
        "use dataset",
        "choose folder",
        "source",
        "数据路径",
        "数据地址",
        "数据集",
        "文件夹",
        "挂载",
        "添加数据",
    )
    if any(token in lowered for token in attach_markers):
        if chinese:
            lines = [
                "可以。最简单的方式是在 Web 左侧的数据源区域选择文件夹，或直接在对话里输入类似“使用这个数据集：/path/to/dataset”。",
                "我会把这个路径保存到当前对话的工作区里，然后自动扫描并生成下一步计划。",
            ]
        else:
            lines = [
                "Yes. In the web client, choose a dataset folder from the source area, or type a message such as `use this dataset: /path/to/dataset`.",
                "I will attach that path to the current workspace, scan it, and use it for planning the next task.",
            ]
        if not active:
            lines.append("当前还没有绑定数据集。" if chinese else "No dataset is attached yet.")
        return finish(lines)

    no_data_markers = (
        "no data",
        "without data",
        "without dataset",
        "without a dataset",
        "do not have data",
        "do not have a dataset",
        "don't have data",
        "don't have a dataset",
        "data disk",
        "no dataset",
        "no dataset folder",
        "没有数据",
        "没有数据盘",
        "暂时没数据",
    )
    if any(token in lowered for token in no_data_markers):
        if chinese:
            return finish(
                [
                    "没有数据也可以继续使用聊天、功能导航、安装说明和示例说明。",
                    "真正执行分析时才需要本机数据集文件夹；等数据盘或数据目录准备好后，把路径告诉我即可切换到工作区模式。",
                ]
            )
        return finish(
            [
                "You can still use chat, capability navigation, installation guidance, and examples without a dataset.",
                "A local dataset folder is only required when you want to run real analysis. Once the folder is available, tell me the path and I will switch this chat into workspace mode.",
            ]
        )

    result_markers = (
        "result",
        "results",
        "artifact",
        "artifacts",
        "figure",
        "plot",
        "table",
        "refresh results",
        "结果",
        "图",
        "表",
        "产物",
    )
    if any(token in lowered for token in result_markers):
        if chinese:
            return finish(
                [
                    "分析结果会显示在右侧 Results 区域，包括可发现的图、表、报告和任务摘要。",
                    "如果刚刚运行过任务，可以点击 refresh results 重新扫描当前工作区的输出；主对话最后只保留简短执行梗概。",
                ]
            )
        return finish(
            [
                "Analysis outputs appear in the right Results area, including discovered figures, tables, reports, and task summaries.",
                "After a run, use refresh results to rescan the active workspace outputs. The main chat should keep only the concise execution brief.",
            ]
        )

    model_markers = (
        "llm",
        "model",
        "openai",
        "openai",
        "claude",
        "api key",
        "token",
        "模型",
        "密钥",
        "api",
    )
    if any(token in lowered for token in model_markers):
        status = state.llm_client().status()
        provider = str(status.get("provider") or state.llm_provider or "openai")
        model = str(status.get("model") or state.llm_model or "default")
        if chinese:
            return finish(
                [
                    f"当前模型配置是 `{provider}` / `{model}`。",
                    "Web 输入框旁边可以选择 OpenAI GPT 档位；请在 Manage keys 中管理 OpenAI API key，不会自动切换到其他服务商。",
                    "CLI 可以用 `/llm models`、`/llm key` 和 `/llm use auto` 管理 GPT 配置。",
                ]
            )
        return finish(
            [
                f"The current model setting is `{provider}` / `{model}`.",
                "In the web client, choose a GPT tier beside the input box and manage your OpenAI API key through Manage keys. There is no cross-provider fallback.",
                "In the CLI, use `/llm models`, `/llm key`, and `/llm use auto` or a pinned GPT model ID.",
            ]
        )

    web_cli_markers = (
        "install",
        "installation",
        "web ui",
        "browser",
        "portal",
        "cli",
        "npm",
        "liquid-agent web",
        "liquid-web",
        "安装",
        "网页",
        "浏览器",
        "门户",
        "命令行",
    )
    if any(token in lowered for token in web_cli_markers):
        if chinese:
            return finish(
                [
                    "常用入口是 `liquid-agent` 打开本地 Web 工作台，`liquid-agent cli` 打开命令行智能体，`liquid-agent wiki` 打开项目主页和文档；`liquid-agent web` 和 `liquid-agent client` 也可打开 Web 工作台。",
                    "这些 npm 入口会调用已安装的 Python 内核逻辑；用户不需要直接运行 Python 入口。",
                ]
            )
        return finish(
            [
                "The usual entrypoints are `liquid-agent` for the local Web workspace, `liquid-agent cli` for the CLI agent, and `liquid-agent wiki` for the public project homepage and Docs; `liquid-agent web` and `liquid-agent client` also open the Web workspace.",
                "These npm entrypoints call the installed Python kernel logic, so users do not need to run Python entrypoints directly.",
            ]
        )

    run_markers = (
        "run",
        "start",
        "analysis",
        "analyze",
        "analyse",
        "autopilot",
        "plan",
        "workflow",
        "执行",
        "运行",
        "分析",
        "规划",
        "自动",
    )
    if any(token in lowered for token in run_markers):
        if chinese:
            lines = [
                "运行分析通常分三步：先绑定数据集文件夹，再扫描并生成计划，最后启动推荐任务或 autopilot。",
                "如果是 Web 端，Start run 会执行当前计划；如果是 CLI，可以用 `/plan`、`/run` 或 `/autopilot`。",
            ]
        else:
            lines = [
                "A run usually has three steps: attach a dataset folder, scan and plan, then start the recommended task or autopilot.",
                "In the web client, Start run executes the current plan. In the CLI, use `/plan`, `/run`, or `/autopilot`.",
            ]
        if not active:
            lines.append("当前还没有数据集，所以我可以先解释流程，但不能实际运行分析。" if chinese else "No dataset is attached yet, so I can explain the workflow but cannot run analysis until a folder is selected.")
        return finish(lines)

    return None


def _expected_intent_keywords(text: str) -> tuple[str, ...]:
    lowered = str(text or "").lower()
    if _wants_method_advice(text):
        return (
            "method",
            "tool",
            "fallback",
            "finaletoolkit",
            "ichor",
            "qsea",
            "cnvkit",
            "bismark",
            "methylbert",
            "celfeer",
            "purecn",
            "facets",
            "方法",
            "工具",
        )
    if any(token in lowered for token in ("vaf", "variant allele fraction", "变异等位基因频率")):
        return ("vaf", "variant allele fraction")
    if any(token in lowered for token in ("fragmentomics", "fragment length", "fragmentation", "片段组", "片段长度")):
        return ("fragment", "fragmentomics", "片段")
    if any(token in lowered for token in ("cnv", "copy number", "copy-number", "arm burden", "拷贝数")):
        return ("cnv", "copy-number", "copy number", "arm burden", "拷贝数")
    if any(token in lowered for token in ("methylation", "medip", "cfmedip", "甲基化")):
        return ("methylation", "medip", "cfmedip", "甲基化")
    if any(token in lowered for token in ("attach", "dataset folder", "data folder", "folder path", "data path", "choose folder", "数据路径", "数据集", "文件夹", "挂载")):
        return ("dataset folder", "workspace", "path", "数据集", "路径")
    if any(token in lowered for token in ("no data", "without data", "do not have data", "don't have data", "data disk", "no dataset", "没有数据", "没有数据盘")):
        return ("without a dataset", "no dataset", "no data", "没有数据")
    if any(token in lowered for token in ("result", "results", "artifact", "figure", "plot", "table", "结果", "图", "表", "产物")):
        return ("results", "outputs", "figures", "tables", "结果")
    if any(token in lowered for token in ("llm", "model", "openai", "claude", "api key", "token", "模型", "密钥")):
        return ("model", "llm", "provider", "api key", "模型")
    if any(token in lowered for token in ("install", "web ui", "browser", "portal", "cli", "npm", "安装", "网页", "浏览器", "门户", "命令行")):
        return ("liquid-agent", "web", "cli", "npm", "命令行")
    if any(token in lowered for token in ("run", "start", "analysis", "analyze", "analyse", "autopilot", "plan", "执行", "运行", "分析", "规划")):
        return ("run", "plan", "autopilot", "analysis", "运行", "分析")
    return ()


def _response_misses_local_intent(response: str | None, text: str) -> bool:
    if not response:
        return False
    keywords = _expected_intent_keywords(text)
    if not keywords:
        return False
    lowered = response.lower()
    if any(keyword.lower() in lowered for keyword in keywords):
        return False
    generic_markers = (
        "interactive front end for the liquidbiopsy agent project",
        "liquid-biopsy workflows",
        "blood-signal preprocessing",
        "cfDNA downstream analysis".lower(),
    )
    return any(marker in lowered for marker in generic_markers) or _response_too_thin(response)


def _chat_fallback_response(state: ShellState, text: str) -> str:
    status = state.llm_client().status()
    intro = _project_intro_text()
    faq_context = _project_faq_context(state, text)
    doc_excerpts = _retrieve_doc_excerpts(text)
    next_step = _suggest_first_task(state, text)
    if faq_context:
        compact = _project_faq_compact_response(state, text)
        if compact:
            return compact
        lines = [intro, faq_context, f"Suggested next step: {next_step}"]
        return "\n".join(lines)
    intent_response = _local_chat_intent_response(state, text)
    if intent_response:
        return intent_response
    if doc_excerpts:
        parts = [intro, "Based on the current project documentation, here are the most relevant points:"]
        for title, excerpt in doc_excerpts:
            short_excerpt = _short_doc_excerpt(excerpt)
            if short_excerpt:
                parts.append(f"- {title}: {short_excerpt}")
        parts.append(f"Suggested next step: {next_step}")
        return "\n".join(parts)
    if status.get("enabled"):
        return f"{intro}\n\nSuggested next step: {next_step}"
    provider = str(status.get("provider") or "none")
    parts = [
        intro,
        "General chat is available, but the best open-ended responses need an enabled LLM backend.",
        (
            "Right now the preferred real-LLM backend is not ready for this shell session."
            if provider != "none"
            else "Right now no online/local LLM is active for this shell session."
        ),
        "Use `/llm providers` to inspect options.",
        (
            f"Use `/llm login {provider}` to see where to obtain a token."
            if provider != "none"
            else "Use `/llm login openai` to see where to obtain an OpenAI API key."
        ),
        "Then run `/llm use auto` or `liquid-agent llm-configure`.",
        f"Suggested next step: {next_step}",
    ]
    return " ".join(parts)


def _chat_prompt(state: ShellState, text: str) -> str:
    context = {
        "project_name": "LiquidBiopsy Agent",
        "active_path": state.active_path,
        "mode": state.mode,
        "fasta_path": state.fasta_path,
        "assistant_goal": state.assistant_goal,
        "blood_plan_cached": state.blood_plan is not None,
        "assistant_plan_cached": state.assistant_plan is not None,
    }
    docs_overview = _project_docs_overview()
    doc_context = _format_doc_context(text)
    skill_context = get_skill_context(query=text, limit=2600)
    faq_context = _project_faq_context(state, text)
    next_step = _suggest_first_task(state, text)
    recent_chat = _recent_chat_context(state)
    profile = _faq_question_profile(text)
    session_state = _session_runtime_snapshot(state)
    followup_instruction = (
        "The user's message is a short follow-up. Continue the immediately preceding topic from recent chat context instead of restarting with a generic project introduction.\n"
        if profile["wants_followup"]
        else ""
    )
    return (
        "You are Liquid Agent, the conversational shell for the LiquidBiopsy Agent project. "
        "You may answer open-domain questions conversationally, even when they are not directly about the workflow. "
        "When useful, briefly connect the answer back to what this project can do: liquid-biopsy preprocessing, "
        "blood-biopsy signal encoding, cfDNA analysis, visualization, and automated workflow execution. "
        "Use the documentation excerpts below as your first source of truth for questions about supported formats, "
        "encoders, commands, task entrypoints, and workflow coverage. Do not claim unsupported features. "
        "If the documentation only partially answers the question, say so explicitly. "
        "When the user asks about supported formats, encoders, or scripts, do not answer vaguely. "
        "Use any structured project facts below as authoritative project facts. "
        "Do not simply dump the full support matrix unless the user explicitly asks for a full matrix. "
        "Instead, answer naturally in the user's language, summarize the relevant subset first, and then give bullets "
        "or short structured lists as needed. "
        "After answering, end with one concrete next-step suggestion that helps the user start the first relevant task.\n"
        f"{followup_instruction}"
        f"Project context:\n{json.dumps(context, ensure_ascii=False, indent=2, default=str)}\n"
        f"Session runtime state:\n{session_state}\n"
        f"Recent chat context:\n{recent_chat}\n"
        f"Project docs overview:\n{docs_overview}\n"
        f"Professional skill context:\n{skill_context or 'No specialized skill context matched this question.'}\n"
        f"Recommended next step:\n{next_step}\n"
        f"Structured project facts:\n{faq_context or 'None'}\n"
        f"Relevant documentation excerpts:\n{doc_context}\n"
        f"User message:\n{text}"
    )


def _chat_repair_prompt(state: ShellState, text: str, draft: str) -> str:
    recent_chat = _recent_chat_context(state)
    doc_context = _format_doc_context(text)
    skill_context = get_skill_context(query=text, limit=2200)
    faq_context = _project_faq_context(state, text)
    next_step = _suggest_first_task(state, text)
    session_state = _session_runtime_snapshot(state)
    return (
        "Rewrite the previous answer because it was incomplete, too vague, too meta, or obviously cut off. "
        "Answer in the user's language. "
        "Do not greet the user. Do not repeat that you are answering. "
        "Finish the thought and answer the actual question directly. "
        "Use the recent chat context and project facts below. "
        "End with one concrete next step.\n"
        f"Session runtime state:\n{session_state}\n"
        f"Recent chat context:\n{recent_chat}\n"
        f"Structured project facts:\n{faq_context or 'None'}\n"
        f"Professional skill context:\n{skill_context or 'None'}\n"
        f"Relevant documentation excerpts:\n{doc_context}\n"
        f"Suggested next step:\n{next_step}\n"
        f"User message:\n{text}\n"
        f"Previous draft to repair:\n{draft}"
    )


def _local_intent_repair_prompt(state: ShellState, text: str, draft: str, local_context: str) -> str:
    return (
        "Rewrite the previous answer so it directly answers the user's question. "
        "Use the local Liquid Agent knowledge below as context, but do not copy it verbatim. "
        "Answer naturally in the user's language with concise Markdown. "
        "Do not give a generic product introduction. "
        "End with one concrete next step.\n"
        f"Session runtime state:\n{_session_runtime_snapshot(state)}\n"
        f"Recent chat context:\n{_recent_chat_context(state)}\n"
        f"Local Liquid Agent context:\n{local_context}\n"
        f"User message:\n{text}\n"
        f"Previous draft:\n{draft}"
    )


def _llm_failure_summary(kind: str) -> str:
    if kind == "auth_or_quota":
        return "the provider rejected the saved key, quota, billing, or selected organization"
    if kind == "model_access":
        return "the selected model is not enabled for this API account"
    if kind == "transient":
        return "the provider timed out or reported temporary load"
    if kind == "empty_response":
        return "the provider returned an empty response"
    return "the provider request failed"


def _llm_chat_failure_response(state: ShellState, text: str, error: Exception | None = None) -> str:
    status = state.llm_client().status()
    provider = str(status.get("provider") or state.llm_provider or "the selected LLM")
    model = str(status.get("model") or state.llm_model or "configured model")
    reason = str(status.get("disable_reason") or "").strip()
    last_error = str(status.get("last_error") or "").strip()
    detail = reason or last_error or (str(error).strip() if error else "empty response")
    kind = str(status.get("last_error_kind") or "").strip() or classify_llm_error(detail)
    local = _project_faq_compact_response(state, text) or _local_chat_intent_response(state, text) or _chat_fallback_response(state, text)
    return (
        f"I could not get a live LLM response from `{provider}` / `{model}`"
        f" ({_llm_failure_summary(kind)}). {llm_failure_hint(kind)}\n\n"
        "Local fallback guidance, based only on the built-in Liquid Agent knowledge, is below:\n\n"
        f"{local}"
    ).strip()


def _run_chat(console: Any, state: ShellState, text: str) -> None:
    client = state.llm_client()
    response = None
    llm_error: Exception | None = None

    def complete(prompt: str) -> str | None:
        nonlocal llm_error
        try:
            return str(client.complete(summary_prompt(
                "Answer the user's question naturally as Liquid Agent, a liquid-biopsy research assistant. Do not invent analysis results. Explain missing evidence and distinguish capability questions from execution requests.",
                context={"data_state": build_liquid_biopsy_data_state(state.assistant_profile)} if state.assistant_profile else {}, message=text, knowledge_query=text)) or "").strip()
        except Exception as exc:  # keep chat usable while making the LLM failure explicit
            llm_error = exc
            return None

    faq_context = _project_faq_context(state, text)
    profile = _faq_question_profile(text)
    state.current_phase = "chatting"
    state.current_topic = _infer_topic_from_text(text) or state.current_topic or _recent_topic_hint(state) or "general"
    if client.enabled:
        if faq_context:
            response = complete(_faq_chat_prompt(state, text, faq_context))
            if _response_too_thin(response) or _faq_response_missing_required_content(response, profile):
                repaired = complete(_faq_repair_prompt(state, text, faq_context, str(response or "")))
                if not _response_too_thin(repaired) and not _faq_response_missing_required_content(repaired, profile):
                    response = repaired
                else:
                    retry = complete(_chat_prompt(state, text))
                    if not _response_too_thin(retry) and not _faq_response_missing_required_content(retry, profile):
                        response = retry
                    else:
                        response = None
        else:
            response = complete(_chat_prompt(state, text))
        if _response_needs_repair(response):
            repaired = complete(_chat_repair_prompt(state, text, str(response or "")))
            if not _response_needs_repair(repaired):
                response = repaired
            elif not response:
                response = None
        intent_response = _local_chat_intent_response(state, text)
        if intent_response and _response_misses_local_intent(response, text):
            repaired = complete(_local_intent_repair_prompt(state, text, str(response or ""), intent_response))
            if repaired and not _response_misses_local_intent(repaired, text) and not _response_needs_repair(repaired):
                response = repaired
            elif llm_error or not response:
                response = _llm_chat_failure_response(state, text, llm_error)
            else:
                response = (
                    f"{str(response).strip()}\n\n"
                    "Note: the selected LLM returned a generic answer even after I supplied local Liquid Agent context. "
                    "If this does not answer the question well enough, check `/llm status`, update the API key, or switch providers."
                )
    if not response:
        if client.enabled:
            response = _llm_chat_failure_response(state, text, llm_error)
        else:
            response = _project_faq_compact_response(state, text) or _chat_fallback_response(state, text)
    state.chat_history.append({"role": "user", "content": text})
    state.chat_history.append({"role": "assistant", "content": str(response).strip()})
    if len(state.chat_history) > 12:
        state.chat_history = state.chat_history[-12:]
    _print_markdown_block(console, "Liquid Agent", str(response).strip(), border_style="blue")


def _should_route_to_chat(state: ShellState, text: str) -> bool:
    if state.mode == "chat":
        return True
    lowered = text.strip().lower()
    if not lowered:
        return False
    if _contains_intent_token(lowered, _CHAT_HINT_TOKENS):
        return True
    if any(
        marker in lowered
        for marker in (
            "how to",
            "what is",
            "why does",
            "why is",
            "how do i",
            "how can i",
            "如何",
            "怎么",
            "怎样",
            "为什么",
        )
    ):
        return True
    if "?" in lowered or "？" in lowered:
        return not _has_direct_run_intent(lowered)
    if re.match(
        r"^\s*(can|could|should|would|may|might|is|are|do|does|did)\b",
        lowered,
    ):
        return not _has_direct_run_intent(lowered)
    if any(
        lowered.startswith(prefix)
        for prefix in (
            "what ",
            "why ",
            "how ",
            "who ",
            "tell me",
            "explain",
            "介绍",
            "解释",
            "聊聊",
            "说说",
            "你觉得",
            "可以聊",
        )
    ):
        return True
    if state.active_path is None and not _contains_intent_token(lowered, _TASK_HINT_TOKENS):
        return True
    return False


def _ensure_assistant_context(state: ShellState, *, force: bool = False) -> tuple[ProjectProfile, AssistantPlan]:
    if not state.active_path:
        raise ValueError("Active path is not set.")
    if not force and state.assistant_profile is not None and state.assistant_plan is not None:
        return state.assistant_profile, state.assistant_plan
    if state.current_phase == "idle":
        state.current_phase = "planning"
    state.current_topic = _infer_topic_from_text(state.assistant_goal) or state.current_topic or "project"
    profile = scan_project_profile(state.active_path, fasta_path=state.fasta_path)
    profile = _apply_metadata_state_to_profile(state, profile)
    plan = plan_assistant_tasks(profile, goal=state.assistant_goal, llm_client=state.llm_client())
    _attach_plan_ledger(profile, plan)
    state.assistant_profile = profile
    state.assistant_plan = plan
    _remember_assistant_plan(state, plan)
    return profile, plan


def _attach_plan_ledger(
    profile: ProjectProfile,
    plan: AssistantPlan,
    *,
    completed_task_keys: set[str] | list[str] | None = None,
    failed_task_keys: set[str] | list[str] | None = None,
    generated_by_task: dict[str, list[str]] | None = None,
    result_evaluation: dict[str, Any] | None = None,
    why_this_plan_is_new: str | None = None,
) -> dict[str, Any] | None:
    try:
        ledger = PlanLedger(profile.dataset_root)
        return ledger.write_plan(
            plan,
            profile,
            completed_task_keys=completed_task_keys,
            failed_task_keys=failed_task_keys,
            generated_by_task=generated_by_task,
            result_evaluation=result_evaluation or _latest_result_evaluation_payload(profile),
            why_this_plan_is_new=why_this_plan_is_new,
            persist_audit_duplicate=False,
        )
    except Exception:
        return None


def _write_result_evaluation_to_ledger(
    profile: ProjectProfile,
    *,
    executed_runs: list[dict[str, Any]],
    failed_runs: list[dict[str, Any]],
    latest_task_key: str | None = None,
) -> dict[str, Any] | None:
    try:
        ledger = PlanLedger(profile.dataset_root)
        evaluation = evaluate_project_results(
            profile,
            executed_runs=executed_runs,
            failed_runs=failed_runs,
            latest_task_key=latest_task_key,
        )
        return ledger.write_evaluation(evaluation)
    except Exception:
        return None


def _result_evaluation_event_summary(result_evaluation: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(result_evaluation, dict):
        return {}
    artifact_counts = result_evaluation.get("artifact_counts")
    if not isinstance(artifact_counts, dict):
        artifact_counts = {}
    main_findings = [
        str(item).strip()
        for item in result_evaluation.get("main_findings") or []
        if str(item).strip()
    ]
    followups = [
        str(item).strip()
        for item in result_evaluation.get("recommended_followups") or []
        if str(item).strip()
    ]
    return {
        "scientific_signal": result_evaluation.get("scientific_signal"),
        "qc_status": result_evaluation.get("qc_status"),
        "analysis_concept_book_path": result_evaluation.get("analysis_concept_book_path"),
        "artifact_counts": dict(artifact_counts),
        "result_main_findings": main_findings[:4],
        "result_recommended_followups": followups[:4],
    }


def _concept_memory_next_actions(plan_ledger_summary: dict[str, Any] | None, *, limit: int = 4) -> list[str]:
    """Convert durable concept memory into concrete follow-up actions.

    This keeps long-run intelligence in the backend: the UI still receives a
    short natural-language action list, but the list is grounded in the
    cross-run ledger rather than only the latest task output.
    """

    if not isinstance(plan_ledger_summary, dict):
        return []
    concept_memory = plan_ledger_summary.get("concept_memory")
    if not isinstance(concept_memory, dict):
        return []
    concepts = [item for item in concept_memory.get("concepts") or [] if isinstance(item, dict)]
    if not concepts:
        return []

    out: list[str] = []

    def _question(item: dict[str, Any]) -> str:
        return re.sub(
            r"\s+",
            " ",
            str(item.get("question") or item.get("concept_id") or "result-driven follow-up").strip(),
        )

    def _tasks(item: dict[str, Any]) -> str:
        keys = [
            str(value).strip()
            for value in (
                item.get("recommended_task_keys")
                or item.get("blocked_task_keys")
                or item.get("actioned_by_task_keys")
                or []
            )
            if str(value).strip()
        ]
        return f" with `{', '.join(keys[:3])}`" if keys else ""

    blocked = [item for item in concepts if str(item.get("state") or "").lower() == "blocked"]
    pending = [item for item in concepts if str(item.get("state") or "").lower() == "pending"]
    actioned = [item for item in concepts if str(item.get("state") or "").lower() == "actioned"]

    for item in blocked[:2]:
        out.append(
            "Resolve the blocked result-driven follow-up before blind reruns: "
            f"{_question(item)}{_tasks(item)}."
        )
    for item in pending[:2]:
        out.append(
            "Continue from the pending result-driven follow-up when its inputs are ready: "
            f"{_question(item)}{_tasks(item)}."
        )
    if actioned and not pending and not blocked:
        out.append(
            "The latest result-driven follow-ups are already actioned; use their outputs to define a new scientific question instead of rerunning the same task."
        )
    return out[:limit]


def _format_plan_concept_memory_delta(delta: Any) -> str:
    if not isinstance(delta, dict) or not delta.get("changed"):
        return ""
    parts: list[str] = []
    count_changes = delta.get("count_changes") if isinstance(delta.get("count_changes"), dict) else {}
    for key in ("pending", "actioned", "blocked", "generated"):
        row = count_changes.get(key) if isinstance(count_changes.get(key), dict) else None
        if not row:
            continue
        previous = row.get("previous", 0)
        current = row.get("current", 0)
        parts.append(f"{key} {previous}->{current}")
    added = [str(item) for item in delta.get("added_concepts") or [] if str(item).strip()]
    removed = [str(item) for item in delta.get("removed_concepts") or [] if str(item).strip()]
    state_changes = [item for item in delta.get("state_changes") or [] if isinstance(item, dict)]
    if added:
        parts.append("added " + ", ".join(added[:3]))
    if removed:
        parts.append("removed " + ", ".join(removed[:3]))
    if state_changes:
        compact = []
        for item in state_changes[:3]:
            key = str(item.get("novelty_key") or "concept").strip()
            compact.append(f"{key} {item.get('previous') or '?'}->{item.get('current') or '?'}")
        parts.append("state " + ", ".join(compact))
    return "; ".join(parts)


def _grounded_autopilot_next_actions(
    *,
    review_summary: dict[str, Any],
    result_evaluation: dict[str, Any] | None,
    stop_summary: dict[str, Any] | None,
    report_path: str | Path | None,
    failed_runs: list[dict[str, Any]],
    plan_ledger_summary: dict[str, Any] | None = None,
    limit: int = 6,
) -> list[str]:
    """Build concrete final actions from real run artifacts and stop state."""

    out: list[str] = []
    seen: set[str] = set()

    def add(value: Any) -> None:
        text = re.sub(r"\s+", " ", str(value or "")).strip()
        if not text:
            return
        key = text.lower()
        if key in seen:
            return
        seen.add(key)
        out.append(text)

    if report_path:
        add(f"Review the final autopilot report: `{report_path}`.")
    if isinstance(result_evaluation, dict) and result_evaluation.get("ledger_path"):
        add(f"Inspect the structured result evaluation: `{result_evaluation['ledger_path']}`.")
    for run in failed_runs[:3]:
        task = str(run.get("task_key") or run.get("title") or "failed task").strip()
        message = str(run.get("message") or "").strip()
        add(f"Fix the recorded blocker for `{task}`{': ' + message if message else ''}.")
    for item in (stop_summary or {}).get("next_actions") or []:
        add(item)
    for item in _concept_memory_next_actions(plan_ledger_summary):
        add(item)
    if isinstance(result_evaluation, dict):
        for item in result_evaluation.get("recommended_followups") or []:
            add(item)
    for item in review_summary.get("next_actions") or []:
        add(item)
    if not out:
        add("No urgent gap was detected; use the final report and Results artifacts to choose the next scientific question.")
    return out[:limit]


def _safe_event_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _joint_payload_summary(
    *,
    source_payloads: list[dict[str, Any]],
    related_files: list[str],
) -> dict[str, Any]:
    executed_count = 0
    failed_count = 0
    artifact_counts: dict[str, int] = {
        "total": len([item for item in related_files if str(item).strip()]),
        "tables": 1 if any(str(item).lower().endswith(".csv") for item in related_files) else 0,
        "figures": 0,
        "reports": len([item for item in related_files if str(item).lower().endswith((".md", ".txt", ".html"))]),
    }
    source_summaries: list[dict[str, Any]] = []
    findings: list[str] = []
    followups: list[str] = []
    for item in source_payloads:
        source = item.get("source") if isinstance(item.get("source"), dict) else {}
        payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
        task_keys = payload.get("executed_task_keys") if isinstance(payload.get("executed_task_keys"), list) else []
        failed_keys = payload.get("failed_task_keys") if isinstance(payload.get("failed_task_keys"), list) else []
        source_executed = _safe_event_int(payload.get("executed_task_count"), len(task_keys))
        source_failed = _safe_event_int(payload.get("failed_task_count"), len(failed_keys))
        executed_count += source_executed
        failed_count += source_failed
        counts = payload.get("artifact_counts") if isinstance(payload.get("artifact_counts"), dict) else {}
        for key, value in counts.items():
            artifact_counts[str(key)] = artifact_counts.get(str(key), 0) + _safe_event_int(value)
        for value in payload.get("top_findings") or payload.get("result_main_findings") or []:
            text = str(value).strip()
            if text and text not in findings:
                findings.append(text)
        for value in payload.get("next_actions") or payload.get("result_recommended_followups") or []:
            text = str(value).strip()
            if text and text not in followups:
                followups.append(text)
        source_summaries.append(
            {
                "source_id": source.get("source_id"),
                "name": source.get("name") or source.get("source_id"),
                "completion_status": payload.get("completion_status"),
                "executed_task_count": source_executed,
                "failed_task_count": source_failed,
                "report_path": payload.get("report_path"),
                "artifact_counts": dict(counts),
            }
        )
    if source_payloads:
        findings.insert(0, f"Source-aware autopilot completed {executed_count} task(s) across {len(source_payloads)} source(s).")
    blocked_sources = [item for item in source_summaries if _safe_event_int(item.get("failed_task_count")) > 0]
    if blocked_sources:
        followups.insert(0, "Review blocked source-level tasks before making merged biological comparisons.")
    else:
        followups.insert(0, "Inspect the joint source inventory and compare source-level reports before merging interpretations.")
    return {
        "executed_task_count": executed_count,
        "failed_task_count": failed_count,
        "artifact_counts": artifact_counts,
        "source_summaries": source_summaries,
        "top_findings": findings[:4],
        "next_actions": followups[:4],
    }


def _ensure_blood_context(state: ShellState, *, force: bool = False) -> tuple[DetectedInputProfile, EncodingPlan]:
    if not state.active_path:
        raise ValueError("Active path is not set.")
    if _has_multiple_sources(state):
        raise ValueError("Blood mode works on one source at a time. Use `/sources remove ...` to narrow the task, or use `/autopilot` for joint multi-source analysis.")
    if not force and state.blood_profile is not None and state.blood_plan is not None:
        return state.blood_profile, state.blood_plan
    if state.current_phase == "idle":
        state.current_phase = "planning"
    state.current_topic = state.current_topic or "blood"
    profile = detect_blood_input_profile(state.active_path, fasta_path=state.fasta_path)
    plan = recommend_encoding_plan(profile)
    state.blood_profile = profile
    state.blood_plan = plan
    _remember_blood_plan(state)
    return profile, plan


def _show_assistant_profile(console: Any, profile: ProjectProfile) -> None:
    _print_lines_block(console, "Project Profile", _assistant_profile_lines(profile), border_style="cyan")


def _show_assistant_plan(console: Any, plan: AssistantPlan) -> None:
    _print_lines_block(console, "Assistant Plan", _assistant_plan_lines(plan), border_style="magenta")


def _scan_joint_source_context(state: ShellState) -> list[dict[str, Any]]:
    contexts: list[dict[str, Any]] = []
    for source in _state_sources(state):
        profile: ProjectProfile | None = None
        plan: AssistantPlan | None = None
        error: str | None = None
        try:
            profile = scan_project_profile(source.path, fasta_path=state.fasta_path)
            plan = plan_assistant_tasks(profile, goal=state.assistant_goal, llm_client=state.llm_client())
        except Exception as exc:
            error = str(exc)
        contexts.append({"source": source, "profile": profile, "plan": plan, "error": error})
    return contexts


def _joint_profile_lines(contexts: list[dict[str, Any]]) -> list[str]:
    lines = [f"Joint source count: {len(contexts)}"]
    for idx, ctx in enumerate(contexts, start=1):
        source: DatasetSource = ctx["source"]
        profile: ProjectProfile | None = ctx.get("profile")
        lines.append(f"{idx}. {source.name} [{source.source_id}]")
        lines.append(f"   path: {source.path}")
        if profile is None:
            lines.append(f"   scan: unavailable ({ctx.get('error') or 'unknown error'})")
            continue
        lines.append(f"   likely signal: {primary_signal(profile)}")
        lines.append(
            "   assets: "
            f"raw={len(profile.blood_candidates)}, "
            f"features={len(profile.cfdna_feature_dirs) + len(profile.blood_feature_dirs)}, "
            f"fragmentomics={len(profile.frag_dirs)}, "
            f"methylation={len(profile.meth_summary_files)}, "
            f"cnv={len(profile.cnv_dirs)}, "
            f"variants={len(profile.variant_inputs)}, "
            f"labels={len(profile.label_tables)}, "
            f"archives={len(profile.compressed_archives)}, "
            f"manifest_supported={int(profile.compressed_archive_inventory.get('supported_file_count') or 0)}"
        )
    return lines


def _joint_plan_lines(contexts: list[dict[str, Any]]) -> list[str]:
    lines = ["Joint analysis plan:"]
    lines.append("- Treat every attached source as a separate cohort/source factor; keep per-source outputs separated, then merge source-level summaries in the final report.")
    lines.append("- Run source-specific preprocessing before any encoding or downstream analysis when compatible preprocessing outputs are missing.")
    lines.append("- Compare the resulting source inventories, available assay families, labels, and generated summaries before drawing cross-source conclusions.")
    for idx, ctx in enumerate(contexts, start=1):
        source: DatasetSource = ctx["source"]
        profile: ProjectProfile | None = ctx.get("profile")
        plan: AssistantPlan | None = ctx.get("plan")
        lines.append(f"{idx}. {source.name}")
        if profile is None or plan is None:
            lines.append(f"   - Needs attention: {ctx.get('error') or 'scan failed'}")
            continue
        ready = [task for task in plan.tasks if task.ready and task.key != "review_results"]
        if ready:
            task_names = ", ".join(task.title for task in ready[:5])
            lines.append(f"   - Detected signal: {primary_signal(profile)}")
            lines.append(f"   - Feasible source-specific steps: {task_names}")
        else:
            missing = [task.missing_inputs for task in plan.tasks if task.missing_inputs]
            flat_missing = sorted({str(item) for group in missing for item in group})
            lines.append(f"   - Detected signal: {primary_signal(profile)}")
            lines.append(f"   - Current blocker(s): {', '.join(flat_missing[:4]) if flat_missing else 'no executable task detected'}")
    return lines


def _build_joint_medical_planning_brief_text(state: ShellState, contexts: list[dict[str, Any]]) -> str:
    sources = [ctx["source"] for ctx in contexts]
    heuristic_lines: list[str] = []
    goal = state.assistant_goal.strip()
    heuristic_lines.append(
        f"Working goal: {goal}"
        if goal
        else "Working goal: perform a joint first-pass liquid-biopsy analysis across all attached data sources."
    )
    heuristic_lines.append(f"I found {len(sources)} data source(s) for this task. I will keep them distinct at first, because each cohort may need a different preprocessing route, then summarize them together in the final report.")
    heuristic_lines.append("Source-level plan:")
    for idx, ctx in enumerate(contexts, start=1):
        source: DatasetSource = ctx["source"]
        profile: ProjectProfile | None = ctx.get("profile")
        plan: AssistantPlan | None = ctx.get("plan")
        if profile is None or plan is None:
            heuristic_lines.append(f"{idx}. {source.name}: scan could not be completed yet, so the first step is to identify what is missing.")
            continue
        ready = [task for task in plan.tasks if task.ready and task.key != "review_results"]
        primary = primary_signal(profile)
        if ready:
            plain = _assistant_task_brief_lines(ready[0])[0]
            heuristic_lines.append(f"{idx}. {source.name}: likely {primary}; start with {plain}.")
        else:
            heuristic_lines.append(f"{idx}. {source.name}: likely {primary}; no safe executable step is ready yet, so it will be reported as a setup gap.")
    workspace = joint_workspace_root(sources, active_path=state.active_path)
    heuristic_lines.append("Joint outputs:")
    heuristic_lines.append(f"- Per-source outputs stay inside each dataset's normal preprocessing, analysis, visualisation, and experiment folders.")
    heuristic_lines.append(f"- Joint source inventory and final joint report will be written under `{workspace / 'assistant' / 'joint_reports'}`.")
    heuristic_text = "\n".join(heuristic_lines)
    client = state.llm_client()
    if not client.enabled:
        return heuristic_text
    payload = {
        "goal": state.assistant_goal,
        "source_count": len(sources),
        "sources": [
            source_inventory_row(ctx["source"], ctx.get("profile"))
            for ctx in contexts
        ],
        "joint_output_dir": str(workspace / "assistant" / "joint_reports"),
        "technical_plan": _joint_plan_lines(contexts),
    }
    prompt = (
        "Rewrite this multi-source liquid-biopsy planning brief for a medically literate collaborator. "
        "Explain that each data source will be handled with its own preprocessing/analysis needs first, then compared as a joint source-aware report. "
        "Do not invent modalities or claims outside the facts. Keep the language natural and helpful, not a rigid template.\n"
        + json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    )
    try:
        response = str(client.complete(summary_prompt(
            "Explain a source-aware liquid-biopsy plan in natural language. Keep sources traceable and separate before comparison. Do not imply that planning executed analysis.",
            context={"sources": [{"profile": asdict(ctx["profile"])} for ctx in contexts if ctx.get("profile")]}, message=state.assistant_goal)) or "").strip()
    except Exception:
        response = ""
    return response if response and not _response_needs_repair(response) else heuristic_text


def _show_joint_profile(console: Any, state: ShellState) -> None:
    _print_lines_block(console, "Joint Source Profile", _joint_profile_lines(_scan_joint_source_context(state)), border_style="cyan")


def _show_joint_plan(console: Any, state: ShellState) -> None:
    _print_lines_block(console, "Joint Assistant Plan", _joint_plan_lines(_scan_joint_source_context(state)), border_style="magenta")


def _show_joint_medical_planning_brief(console: Any, state: ShellState) -> None:
    text = _build_joint_medical_planning_brief_text(state, _scan_joint_source_context(state))
    _print_lines_block(console, "Joint Analysis Planning Brief", text.splitlines(), border_style="green")
    _print_info(console, "Use `/sources` to manage attached data sources, `/plan` for the technical joint plan, or `/autopilot` to run source-aware analysis.")


def _assistant_task_brief_lines(task: AssistantTask) -> list[str]:
    mapping: dict[str, list[str]] = {
        "blood_preprocessing": [
            "clean and standardise the blood-biopsy signal files so later comparisons are fair and technically stable",
        ],
        "blood_encoding": [
            "turn each blood sample into a reusable feature profile for downstream analysis and modelling",
        ],
        "cohort_pipeline": [
            "build foundational cohort summaries such as fragment, coverage, copy-number-like, and methylation-proxy views",
        ],
        "cfdna_analysis": [
            "generate numeric cohort analyses, group comparisons, and summary tables from the current cfDNA outputs",
        ],
        "cfdna_visualization": [
            "create figures that help clinicians and researchers inspect clustering, group separation, and cohort structure",
        ],
        "cfdna_raw_signal_visualization": [
            "inspect near-raw blood signals such as fragment lengths, genome-wide profiles, and other pre-feature views",
        ],
        "cfdna_raw_signal_analysis": [
            "summarise near-raw blood signals numerically before or alongside model-based analysis",
        ],
        "liquid_biopsy_method_advisor": [
            "compare mature liquid-biopsy methods and tools against the detected files, local dependencies, and safe internal fallback routes",
        ],
        "review_results": [
            "summarise everything produced so far into a project-level review and next-step guidance",
        ],
    }
    return mapping.get(task.key, [task.rationale])


def _brief_dataset_findings(profile: ProjectProfile) -> list[str]:
    findings: list[str] = []
    if profile.blood_candidates:
        primary = profile.blood_candidates[0]
        if primary.signal_candidates:
            top = primary.signal_candidates[0]
            findings.append(
                f"The main blood-biopsy input appears to be `{top['signal']}` style data with {primary.file_count} detected input file(s)."
            )
        else:
            findings.append(f"Blood-biopsy files are present ({primary.file_count} detected input file(s)).")
    if profile.cfdna_feature_dirs or profile.blood_feature_dirs:
        findings.append("Reusable blood/cfDNA feature stores already exist, so downstream analysis can start without rebuilding everything.")
    if profile.cnv_matrix_tables:
        findings.append(
            f"{len(profile.cnv_matrix_tables)} processed CNV signal matrix file(s) were detected, so copy-number-style matrix summaries and plots can run directly."
        )
    if profile.methylation_matrix_tables:
        findings.append(
            f"{len(profile.methylation_matrix_tables)} processed methylation signal matrix file(s) were detected, so methylation cohort summaries and plots can run directly."
        )
    if profile.signal_matrix_tables:
        findings.append(
            f"{len(profile.signal_matrix_tables)} generic liquid-biopsy signal matrix file(s) were detected for first-pass numeric review and visualization."
        )
    if profile.frag_dirs or profile.meth_summary_files or profile.cnv_dirs or profile.region_signal_tables:
        findings.append("Signal-specific cfDNA summaries are already present, so downstream analysis can start from the derived biological signal.")
    if profile.cfdna_analysis_summary_files or profile.visualization_summary_files or profile.cfdna_raw_signal_analysis_summary_files:
        findings.append("Previous analysis or visualization outputs were detected and can be summarized before deciding whether to rerun anything.")
    if profile.label_tables:
        findings.append(f"{len(profile.label_tables)} metadata/label table(s) were detected for grouped analysis and coloured visualisation.")
    if not findings:
        findings.append("The dataset can be scanned, but no immediately actionable liquid-biopsy inputs or downstream outputs were detected yet.")
    return findings


def _message_wants_dataset_context(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    markers = (
        "this dataset",
        "current dataset",
        "this source",
        "current source",
        "attached dataset",
        "attached source",
        "my dataset",
        "my data",
        "what can you do",
        "what can we do",
        "what can i do",
        "next safe",
        "next step",
        "inspect",
        "scan",
        "plan",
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


def _dataset_context_answer_text(state: ShellState, text: str) -> str:
    if _has_multiple_sources(state):
        contexts = _scan_joint_source_context(state)
        lines = [
            f"I found {len(contexts)} attached source(s). I will keep them separate first, then compare source-level outputs.",
            "",
            "Current source plan:",
        ]
        lines.extend(f"- {line}" for line in _joint_plan_lines(contexts)[:10])
        lines.append("")
        lines.append("Next safe step: run source-aware autopilot or inspect each source plan before combining conclusions.")
        return "\n".join(lines)

    profile, plan = _ensure_assistant_context(state, force=True)
    signal = primary_signal(profile)
    completed_task_keys = {
        step.task_key
        for step in plan.workflow_steps
        if str(step.status).lower() == "complete"
    }
    ready_tasks = [task for task in plan.tasks if task.ready and task.key not in completed_task_keys]
    recommended = next((task for task in ready_tasks if task.recommended), ready_tasks[0] if ready_tasks else None)
    lines = [
        f"For `{profile.dataset_name}`, I can use the current scan instead of answering generically.",
        f"Detected signal family: {signal}.",
        "",
        "What I can see:",
    ]
    lines.extend(f"- {item}" for item in _brief_dataset_findings(profile)[:6])
    if ready_tasks:
        lines.append("")
        lines.append("Safe runnable options:")
        for idx, task in enumerate(ready_tasks[:5], start=1):
            marker = "recommended" if task is recommended else "ready"
            lines.append(f"{idx}. {task.title} ({marker})")
            if task.rationale:
                lines.append(f"   {task.rationale}")
    else:
        lines.append("")
        lines.append("No runnable task is ready yet; I would start by reporting the missing inputs and setup gaps.")
    if recommended is not None:
        lines.append("")
        lines.append(
            f"Next safe step: run or review `{recommended.title}`. "
            "Use `/run` for the recommended task, `/methods` for method/tool fit, `/autopilot` for the end-to-end loop, or `/plan` to inspect details."
        )
    return "\n".join(lines).strip()


def _dataset_context_llm_answer_text(state: ShellState, text: str, local_context: str) -> str:
    client = state.llm_client()
    if not client.enabled:
        return local_context
    def fallback(error: Exception | None = None) -> str:
        status = client.status()
        provider = str(status.get("provider") or state.llm_provider or "the selected LLM")
        model = str(status.get("model") or state.llm_model or "configured model")
        reason = str(status.get("disable_reason") or "").strip()
        last_error = str(status.get("last_error") or "").strip()
        detail = reason or last_error or (str(error).strip() if error else "empty response")
        kind = str(status.get("last_error_kind") or "").strip() or classify_llm_error(detail)
        return (
            f"I could not get a live LLM response from `{provider}` / `{model}`"
            f" ({_llm_failure_summary(kind)}). {llm_failure_hint(kind)}\n\n"
            "Local fallback guidance from the current dataset scan is below:\n\n"
            f"{local_context}"
        ).strip()

    prompt = (
        "Answer as Liquid Agent using the current local dataset scan and task plan below. "
        "Do not answer from a fixed template. Do not tell the user to attach data; a dataset is already active. "
        "Synthesize the detected signal family, concrete evidence, runnable tasks, and one next action. "
        "Use concise Markdown in the user's language. Do not claim pathology/WSI/multimodal product capabilities.\n\n"
        f"Session runtime state:\n{_session_runtime_snapshot(state)}\n\n"
        f"Recent chat context:\n{_recent_chat_context(state)}\n\n"
        f"Local dataset context:\n{local_context}\n\n"
        f"User message:\n{text}"
    )
    try:
        candidate = str(client.complete(summary_prompt(
            "Answer the user's question using the attached liquid-biopsy input summary and task catalog. Keep interaction flexible, explain evidence limits, and do not invent records or results.",
            context={"data_state": build_liquid_biopsy_data_state(state.assistant_profile), "tasks": [asdict(t) for t in state.assistant_plan.tasks]} if state.assistant_profile and state.assistant_plan else {}, message=text)) or "").strip()
    except Exception as exc:
        return fallback(exc)
    if not candidate or _response_needs_repair(candidate):
        return fallback(None)
    return candidate


def _show_dataset_context_answer(console: Any, state: ShellState, text: str) -> None:
    local_context = _dataset_context_answer_text(state, text)
    response = _dataset_context_llm_answer_text(state, text, local_context)
    state.current_phase = "chatting"
    state.current_topic = _infer_topic_from_text(text) or state.current_topic or "dataset"
    state.chat_history.append({"role": "user", "content": text})
    state.chat_history.append({"role": "assistant", "content": response})
    if len(state.chat_history) > 12:
        state.chat_history = state.chat_history[-12:]
    _print_markdown_block(console, "Liquid Agent", response, border_style="blue")


def _expected_output_lines(state: ShellState) -> list[str]:
    sources = _state_sources(state)
    if len(sources) > 1:
        active_hint = joint_workspace_root(sources, active_path=state.active_path)
    else:
        active_hint = Path(state.active_path) if state.active_path else None
    lines = []
    try:
        lines.append(f"Preprocessing outputs: {get_preprocessing_root(active_hint, must_exist=False)}")
        lines.append(f"Analysis tables: {get_analysis_root(active_hint, must_exist=False)}")
        lines.append(f"Figures and visualisations: {get_visualisation_root(active_hint, must_exist=False)}")
        lines.append(f"Model artefacts: {get_models_root(must_exist=False)}")
        lines.append(f"Experiment records: {get_experiments_root(active_hint, must_exist=False)}")
        if len(sources) > 1:
            lines.append(f"Joint source reports: {active_hint / 'assistant' / 'joint_reports'}")
    except Exception:
        pass
    return lines


def _deterministic_planning_brief(profile: ProjectProfile, plan: AssistantPlan, *, goal: str | None) -> list[str]:
    lines: list[str] = []
    if goal:
        lines.append(f"Working goal: {goal.strip()}")
    else:
        lines.append("Working goal: perform a first-pass end-to-end review of the detected dataset and generate the main downstream outputs.")
    lines.append("What the dataset seems to contain:")
    lines.extend(f"- {item}" for item in _brief_dataset_findings(profile))
    ready_tasks = [task for task in plan.tasks if task.ready]
    if ready_tasks:
        lines.append("Recommended workflow:")
        for idx, task in enumerate(ready_tasks[:6], start=1):
            for sentence in _assistant_task_brief_lines(task):
                lines.append(f"{idx}. {sentence}")
                break
    if plan.notes:
        lines.append("Operational notes:")
        lines.extend(f"- {note}" for note in plan.notes[:3])
    lines.append("Expected storage locations:")
    lines.extend(f"- {item}" for item in _expected_output_lines(_shell_state_from_profile_and_plan(profile, plan)))
    return lines


def _shell_state_from_profile_and_plan(profile: ProjectProfile, plan: AssistantPlan) -> ShellState:
    state = ShellState()
    state.active_path = profile.input_path
    state.assistant_goal = plan.goal
    return state


def _build_medical_planning_brief_text(state: ShellState, profile: ProjectProfile, plan: AssistantPlan) -> str:
    heuristic_lines = _deterministic_planning_brief(profile, plan, goal=plan.goal)
    heuristic_text = "\n".join(heuristic_lines)
    client = state.llm_client()
    if not client.enabled:
        return heuristic_text
    payload = {
        "dataset_name": profile.dataset_name,
        "dataset_root": profile.dataset_root,
        "goal": plan.goal,
        "ready_tasks": [
            {
                "key": task.key,
                "title": task.title,
                "plain_language_summary": _assistant_task_brief_lines(task)[0],
            }
            for task in plan.tasks
            if task.ready
        ],
        "dataset_findings": _brief_dataset_findings(profile),
        "output_locations": _expected_output_lines(state),
        "notes": list(profile.notes[:4]) + list(plan.notes[:4]),
    }
    prompt = (
        "Rewrite this planning brief for a medically literate but non-technical collaborator. "
        "Use plain clinical or research language, not software jargon. "
        "Be concrete about what will be analysed, what will be produced, and where results will be stored. "
        "Do not invent modalities or outputs that are not in the facts. "
        "Prefer a compact narrative followed by short bullets. "
        "Do not sound like a machine-generated checklist.\n"
        + json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    )
    try:
        response = str(client.complete(summary_prompt(
            "Explain the proposed liquid-biopsy tasks and input evidence in plain scientific language. Do not imply execution or invent findings.",
            context={"data_state": build_liquid_biopsy_data_state(profile), "ready_tasks": payload["ready_tasks"]}, message=plan.goal)) or "").strip()
    except Exception:
        response = ""
    if _response_needs_repair(response):
        repair_prompt = (
            "The draft below is too thin or too generic. Rewrite it into a useful planning brief for a medically literate collaborator. "
            "Keep it grounded in the same facts. Start with two or three clear sentences, then use short bullets for the planned workflow "
            "and result locations. Do not use software-heavy wording. Do not just repeat the dataset name.\n"
            f"Facts:\n{json.dumps(payload, ensure_ascii=False, indent=2, default=str)}\n"
            f"Draft:\n{response or heuristic_text}"
        )
        try:
            repaired = str(client.complete(summary_prompt(
                "Write a concise, evidence-grounded liquid-biopsy planning brief with a useful next action. No analysis has been executed by this request.",
                context={"data_state": build_liquid_biopsy_data_state(profile), "ready_tasks": payload["ready_tasks"]}, message=plan.goal)) or "").strip()
        except Exception:
            repaired = ""
        if not _response_needs_repair(repaired):
            return repaired
    return response if response and not _response_needs_repair(response) else heuristic_text


def _show_medical_planning_brief(console: Any, state: ShellState, profile: ProjectProfile, plan: AssistantPlan) -> None:
    text = _build_medical_planning_brief_text(state, profile, plan)
    _print_lines_block(console, "Analysis Planning Brief", text.splitlines(), border_style="green")
    _print_info(console, "Use `/plan` for the full technical task plan or `/profile` for the detailed project scan.")


def _show_blood_profile(console: Any, profile: DetectedInputProfile) -> None:
    lines = [
        f"Input path: {profile.input_path}",
        f"Detected files: {profile.file_count}",
        f"Formats: {profile.format_counts}",
    ]
    if profile.sample_files:
        preview = ", ".join(profile.sample_files[:5])
        if len(profile.sample_files) > 5:
            preview += ", ..."
        lines.append(f"Sample files: {preview}")
    if profile.signal_candidates:
        lines.append(
            "Signal candidates: "
            + ", ".join(f"{item['signal']}({item['score']})" for item in profile.signal_candidates[:3])
        )
    if profile.notes:
        lines.append("Notes:")
        lines.extend(f"  - {note}" for note in profile.notes)
    _print_lines_block(console, "Blood Input Profile", lines, border_style="cyan")


def _show_blood_plan(console: Any, profile: DetectedInputProfile, plan: EncodingPlan) -> None:
    lines = list(_blood_plan_lines(profile, plan))
    lines.append("Suggested command:")
    lines.append(f"  {_plan_to_command(plan, Path(profile.input_path))}")
    _print_lines_block(console, "Blood Encoding Plan", lines, border_style="magenta")


def _show_current_profile(console: Any, state: ShellState) -> None:
    if state.mode == "chat":
        _print_info(console, "Chat mode has no structured project profile. Use /mode assistant or /mode blood for workflow planning.")
        return
    if state.mode == "assistant":
        if _has_multiple_sources(state):
            _show_joint_profile(console, state)
            return
        profile, _ = _ensure_assistant_context(state)
        _show_assistant_profile(console, profile)
        return
    profile, _ = _ensure_blood_context(state)
    _show_blood_profile(console, profile)


def _show_current_plan(console: Any, state: ShellState) -> None:
    if state.mode == "chat":
        _print_info(console, "Chat mode has no task plan. Use /assistant, /blood, or /mode assistant|blood to work on project tasks.")
        return
    if state.mode == "assistant":
        if _has_multiple_sources(state):
            _show_joint_plan(console, state)
            return
        _, plan = _ensure_assistant_context(state)
        _show_assistant_plan(console, plan)
        return
    profile, plan = _ensure_blood_context(state)
    _show_blood_plan(console, profile, plan)


def _autopilot_prefers_full_run_from_text(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    return any(
        token in lowered
        for token in (
            "end to end",
            "end-to-end",
            "full analysis",
            "full workflow",
            "analyze this dataset",
            "analyse this dataset",
            "process this dataset",
            "work through the dataset",
            "autopilot",
            "automatic analysis",
            "run the full pipeline",
            "完整分析",
            "端到端",
            "全流程",
            "自动分析",
            "自动跑完",
        )
    )


def _looks_like_plan_revision_request(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered or "?" in lowered or "？" in lowered:
        return False
    return any(
        token in lowered
        for token in (
            "prefer",
            "prioritise",
            "prioritize",
            "focus on",
            "avoid",
            "without",
            "with",
            "use ",
            "do not",
            "don't",
            "only",
            "instead",
            "change the plan",
            "modify the plan",
            "update the plan",
            "please use",
            "please avoid",
            "优先",
            "重点",
            "避免",
            "不要",
            "只做",
            "改一下规划",
            "修改规划",
            "更新规划",
        )
    )


def _plan_revision_strength(text: str) -> str:
    lowered = str(text or "").strip().lower()
    if any(
        token in lowered
        for token in (
            "maybe",
            "perhaps",
            "if possible",
            "could",
            "might",
            "consider",
            "suggest",
            "建议",
            "可以考虑",
            "如果可以",
            "也许",
        )
    ):
        return "suggestive"
    if any(
        token in lowered
        for token in (
            "must",
            "need to",
            "please",
            "do not",
            "don't",
            "only",
            "directly",
            "just",
            "start",
            "run",
            "必须",
            "直接",
            "现在",
            "马上",
            "务必",
        )
    ):
        return "firm"
    return "firm"


def _merge_plan_instruction(existing_goal: str, instruction: str) -> str:
    base = str(existing_goal or "").strip()
    extra = str(instruction or "").strip()
    if not base:
        return extra
    if not extra:
        return base
    return f"{base}\nAdditional user instruction:\n{extra}"


def _report_file_path(path_value: Any, *, dataset_root: Path) -> Path | None:
    text = str(path_value or "").strip()
    if not text:
        return None
    path = Path(text).expanduser()
    candidates = [path] if path.is_absolute() else [dataset_root / path, path]
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except Exception:
            resolved = candidate
        if resolved.is_file():
            return resolved
    return None


def _markdown_cell(value: Any, *, limit: int = 100) -> str:
    text = "" if value is None else str(value)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "…"
    return text.replace("|", "\\|") or " "


def _markdown_table(columns: list[str], rows: list[list[Any]]) -> list[str]:
    if not columns or not rows:
        return []
    safe_columns = [_markdown_cell(column, limit=48) for column in columns]
    lines = [
        "| " + " | ".join(safe_columns) + " |",
        "| " + " | ".join(["---"] * len(safe_columns)) + " |",
    ]
    for row in rows:
        padded = list(row[: len(safe_columns)]) + [""] * max(0, len(safe_columns) - len(row))
        lines.append("| " + " | ".join(_markdown_cell(cell) for cell in padded[: len(safe_columns)]) + " |")
    return lines


def _longitudinal_report_column_indices(path: Path, header: list[str], *, max_cols: int) -> list[int] | None:
    """Prefer interpreted visit fields only for canonical derived timeline tables."""
    if not path.stem.endswith(("__longitudinal_sample_summary", "__longitudinal_summary")):
        return None
    required = {"sample_id", "patient_id", "time_label", "time_mode", "availability", "median_vaf",
                "segment_id", "break_before_reason"}
    if not required.issubset(header) or len(header) != len(set(header)):
        return None
    time_column = "timepoint" if "timepoint" in header else "time_label"
    preferred = ("sample_id", time_column, "availability", "median_vaf", "assay_version",
                 "detection_threshold", "detection_status", "treatment", "event", "qc_status",
                 "patient_id", "mean_vaf", "max_vaf")
    return [header.index(column) for column in preferred if column in header][:max_cols]


def _delimited_markdown_preview(path: Path, *, max_rows: int = 8, max_cols: int = 8) -> list[str]:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open(encoding="utf-8", errors="replace") as handle:
        text = handle.read(200_000)
    reader = csv.reader(StringIO(text), delimiter=delimiter)
    rows: list[list[str]] = []
    for row in reader:
        if any(str(cell).strip() for cell in row):
            rows.append(row)
        if len(rows) >= max_rows + 2:
            break
    if len(rows) < 2:
        return []
    width = min(max(len(row) for row in rows), max_cols)
    indices = _longitudinal_report_column_indices(path, rows[0], max_cols=max_cols)
    if indices is None:
        indices = list(range(width))
    columns = [(rows[0][idx] if idx < len(rows[0]) else f"Column {idx + 1}") or f"Column {idx + 1}" for idx in indices]
    lines = _markdown_table(columns, [[row[idx] if idx < len(row) else "" for idx in indices]
                                     for row in rows[1 : max_rows + 1]])
    if len(rows) > max_rows + 1 or max(len(row) for row in rows) > max_cols or len(text) >= 200_000:
        lines.extend(["", f"Preview: up to {max_rows} rows and {max_cols} columns; the source table retains the full results."])
    return lines


def _json_markdown_preview(path: Path, *, max_rows: int = 8, max_cols: int = 8) -> list[str]:
    payload = json.loads(path.read_text(encoding="utf-8", errors="replace")[:200_000])
    if isinstance(payload, list) and payload and all(isinstance(item, dict) for item in payload[:max_rows]):
        columns: list[str] = []
        for item in payload[:max_rows]:
            for key in item.keys():
                text = str(key)
                if text not in columns:
                    columns.append(text)
                if len(columns) >= max_cols:
                    break
            if len(columns) >= max_cols:
                break
        rows = [[item.get(column, "") for column in columns] for item in payload[:max_rows]]
        return _markdown_table(columns, rows)
    if isinstance(payload, dict):
        rows: list[list[Any]] = []
        for key, value in payload.items():
            if isinstance(value, (dict, list)):
                value_text = json.dumps(value, ensure_ascii=False)[:180]
            else:
                value_text = value
            rows.append([key, value_text])
            if len(rows) >= max_rows:
                break
        return _markdown_table(["Field", "Value"], rows)
    return []


def _report_artifact_title(path: Path) -> str:
    if path.stem == "qc_before_after":
        return "Blank and pooled-QC diagnostics"
    acronyms = {"qc": "QC", "tic": "TIC", "eic": "EIC", "cfdna": "cfDNA", "cfrna": "cfRNA"}
    words = path.stem.replace("_", " ").replace("-", " ").split()
    return " ".join(acronyms.get(word.lower(), word.title()) for word in words)


def _result_table_preview_markdown(path_value: Any, *, dataset_root: Path) -> list[str]:
    path = _report_file_path(path_value, dataset_root=dataset_root)
    if path is None:
        return []
    suffix = path.suffix.lower()
    if suffix == ".json" and any(token in path.stem.lower() for token in ("provenance", "diagnostic", "receipt", "completion")):
        return []
    try:
        if suffix in {".csv", ".tsv"}:
            table = _delimited_markdown_preview(path)
        elif suffix == ".json":
            table = _json_markdown_preview(path)
        else:
            table = []
    except Exception:
        return []
    if not table:
        return []
    title = _report_artifact_title(path)
    return [
        f"### {title}",
        "",
        f"Source file: `{path.name}`",
        "",
        *table,
        "",
    ]


def _result_table_sections(paths: list[str], *, dataset_root: Path, limit: int = 6, labels: dict[str, str] | None = None) -> list[str]:
    sections: list[str] = []
    seen: set[str] = set()
    for path_value in paths:
        path = _report_file_path(path_value, dataset_root=dataset_root)
        if path is None:
            continue
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        block = _result_table_preview_markdown(path, dataset_root=dataset_root)
        if not block:
            continue
        if labels and key in labels:
            block = [f"### {labels[key]}" if line.startswith("### ") else line for line in block]
        sections.extend(block)
        if len([line for line in sections if line.startswith("### ")]) >= limit:
            break
    return sections


def _result_figure_sections(paths: list[str], *, dataset_root: Path, limit: int = 6, labels: dict[str, str] | None = None) -> list[str]:
    sections: list[str] = []
    seen: set[str] = set()
    for path_value in paths:
        path = _report_file_path(path_value, dataset_root=dataset_root)
        if path is None:
            continue
        suffix = path.suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".svg"}:
            continue
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        title = (labels or {}).get(key) or _report_artifact_title(path)
        sections.extend(
            [
                f"### {title}",
                "",
                f"![{title}]({path})",
                "",
                f"Source file: `{path.name}`",
                "",
            ]
        )
        if len(seen) >= limit:
            break
    return sections


def _collect_generated_file_paths(payload: Any, *, limit: int = 80) -> list[str]:
    generated: list[str] = []
    seen: set[str] = set()
    suffixes = {
        ".csv",
        ".tsv",
        ".json",
        ".txt",
        ".md",
        ".html",
        ".png",
        ".jpg",
        ".jpeg",
        ".svg",
        ".pdf",
    }

    def _remember(value: Any) -> None:
        text = str(value or "").strip()
        if not text or text in seen:
            return
        path = Path(text).expanduser()
        if path.suffix.lower() not in suffixes:
            return
        try:
            exists = path.is_file()
        except Exception:
            exists = False
        if not exists:
            return
        seen.add(text)
        generated.append(text)

    def _walk(value: Any) -> None:
        if len(generated) >= limit:
            return
        if isinstance(value, dict):
            for key, item in value.items():
                key_text = str(key).lower()
                if any(token in key_text for token in ("path", "file", "csv", "tsv", "json", "txt", "md", "html", "figure", "plot", "pdf")):
                    _remember(item)
                _walk(item)
                if len(generated) >= limit:
                    break
        elif isinstance(value, (list, tuple, set)):
            for item in value:
                _walk(item)
                if len(generated) >= limit:
                    break
        elif isinstance(value, (str, Path)):
            _remember(value)

    _walk(payload)
    return generated


def _artifact_name_priority(name: str) -> int:
    text = name.lower()
    score = 0
    if any(token in text for token in ("summary", "manifest", "metrics", "type_summary", "sample")):
        score += 20
    if any(token in text for token in ("effect", "group", "label", "outlier", "density", "heatmap")):
        score += 12
    if text.endswith((".csv", ".tsv")):
        score += 6
    if text.endswith((".png", ".jpg", ".jpeg", ".svg")):
        score += 4
    if text.endswith(".json"):
        score += 2
    return score


def _collect_report_artifact_candidates(
    roots: Iterable[Any],
    *,
    dataset_root: Path,
    suffixes: set[str],
    limit: int = 40,
) -> list[str]:
    candidates: list[Path] = []
    seen: set[str] = set()
    excluded_parts = {
        ".git",
        "__pycache__",
        "node_modules",
        "ledger",
        "rollback",
        "publication_site",
        "source_site",
        "publication_pages",
        "landing_pages",
        "webpages",
        "pubmed_cache",
        "article_archive",
    }

    def _add(path: Path) -> None:
        try:
            resolved = path.resolve()
        except Exception:
            resolved = path
        key = str(resolved)
        if key in seen or not resolved.is_file():
            return
        if resolved.suffix.lower() not in suffixes:
            return
        parts = {part.lower() for part in resolved.parts}
        if excluded_parts.intersection(parts):
            return
        if resolved.name.startswith("."):
            return
        try:
            size = resolved.stat().st_size
        except OSError:
            size = 0
        if size > 5_000_000:
            return
        seen.add(key)
        candidates.append(resolved)

    for root_value in roots:
        root = _report_file_path(root_value, dataset_root=dataset_root)
        if root is not None:
            _add(root)
            continue
        text = str(root_value or "").strip()
        if not text:
            continue
        raw_root = Path(text).expanduser()
        candidate_roots = [raw_root] if raw_root.is_absolute() else [dataset_root / raw_root, raw_root]
        for candidate_root in candidate_roots:
            try:
                resolved_root = candidate_root.resolve()
            except Exception:
                resolved_root = candidate_root
            if not resolved_root.is_dir():
                continue
            for path in resolved_root.rglob("*"):
                if path.is_file():
                    _add(path)

    candidates.sort(
        key=lambda path: (
            path.stat().st_mtime if path.exists() else 0,
            _artifact_name_priority(path.name),
            str(path),
        ),
        reverse=True,
    )
    return [str(path) for path in candidates[:limit]]


def _default_report_artifact_roots(dataset_root: Path) -> list[str]:
    return [
        str(dataset_root / "analysis"),
        str(dataset_root / "visualisation"),
        str(dataset_root / "visualization"),
        str(dataset_root / "preprocessed"),
        str(dataset_root / "preprocessing"),
    ]


def _has_delimited_result_table(paths: Iterable[Any], *, dataset_root: Path) -> bool:
    for path_value in paths:
        path = _report_file_path(path_value, dataset_root=dataset_root)
        if path is not None and path.suffix.lower() in {".csv", ".tsv"}:
            return True
    return False


def _write_autopilot_report(
    state: ShellState,
    *,
    profile: ProjectProfile,
    executed_runs: list[dict[str, Any]],
    failed_runs: list[dict[str, Any]],
    review_summary: dict[str, Any],
    result_evaluation: dict[str, Any] | None = None,
    plan_ledger_summary: dict[str, Any] | None = None,
    stop_summary: dict[str, Any] | None = None,
) -> str:
    dataset_root = Path(profile.dataset_root)
    report_dir = (dataset_root / "assistant" / "reports").resolve()
    report_dir.mkdir(parents=True, exist_ok=True)
    token = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = report_dir / f"autopilot_report_{token}.md"

    related_files: list[str] = []
    result_preview_files: list[str] = []
    result_figure_files: list[str] = []
    run_output_roots: list[str] = []

    def _remember_related(path_value: Any) -> None:
        if not path_value:
            return
        text = str(path_value)
        if text not in related_files:
            related_files.append(text)

    _remember_related(report_path)
    _remember_related(review_summary.get("review_json"))
    _remember_related(review_summary.get("review_txt"))

    stop_next_actions = [str(item) for item in (stop_summary or {}).get("next_actions") or [] if str(item).strip()]
    immediate_next_actions = _grounded_autopilot_next_actions(
        review_summary=review_summary,
        result_evaluation=result_evaluation,
        stop_summary=stop_summary,
        report_path=report_path,
        failed_runs=failed_runs,
        plan_ledger_summary=plan_ledger_summary,
    )
    lines = [
        f"# Liquid Agent Autopilot Report",
        "",
        f"- Generated at: {datetime.now().isoformat(timespec='seconds')}",
        f"- Dataset: `{profile.dataset_name}`",
        f"- Input path: `{profile.input_path}`",
        f"- Working goal: {state.assistant_goal or 'Automatic end-to-end dataset analysis'}",
        "",
        "## Stop Reason",
        "",
        f"- Reason: `{(stop_summary or {}).get('reason') or 'completed_or_stabilized'}`",
        f"- Explanation: {(stop_summary or {}).get('message') or 'The workflow reached the current safe stopping point.'}",
        *(
            ["- Stop-specific next actions:", *(f"  - {item}" for item in stop_next_actions[:5])]
            if stop_next_actions
            else []
        ),
        "",
        "## Immediate Next Actions",
        "",
        *[f"- {item}" for item in immediate_next_actions],
    ]
    workflow_lines = ["", "## Completed Workflow", ""]
    if executed_runs:
        for idx, run in enumerate(executed_runs, start=1):
            workflow_lines.append(f"{idx}. **{run.get('title') or run.get('task_key')}**")
            if run.get("summary_excerpt"):
                workflow_lines.append(f"   - Summary: {run['summary_excerpt']}")
            if run.get("output_dir"):
                output_dir = str(run["output_dir"])
                run_output_roots.append(output_dir)
                workflow_lines.append(f"   - Output directory: `{output_dir}`")
            if run.get("analysis_modules"):
                workflow_lines.append(f"   - Analysis modules: {', '.join(run['analysis_modules'])}")
            if run.get("visualisation_modules"):
                workflow_lines.append(f"   - Visualisation modules: {', '.join(run['visualisation_modules'])}")
            if run.get("raw_signal_modules"):
                workflow_lines.append(f"   - Raw-signal modules: {', '.join(run['raw_signal_modules'])}")
            if run.get("top_methods"):
                workflow_lines.append(f"   - Method advice: {', '.join(run['top_methods'])}")
            generated_files = [str(path) for path in (run.get("generated_files") or []) if str(path or "").strip()]
            for path_value in generated_files:
                _remember_related(path_value)
                if Path(path_value).suffix.lower() in {".csv", ".tsv", ".json"}:
                    result_preview_files.append(path_value)
                if Path(path_value).suffix.lower() in {".png", ".jpg", ".jpeg", ".svg"}:
                    result_figure_files.append(path_value)
            if generated_files:
                preview = ", ".join(f"`{path}`" for path in generated_files[:4])
                if len(generated_files) > 4:
                    preview += ", ..."
                workflow_lines.append(f"   - Generated files: {preview}")
            discovered_tables = _collect_report_artifact_candidates(
                [run.get("output_dir")],
                dataset_root=dataset_root,
                suffixes={".csv", ".tsv", ".json"},
                limit=12,
            )
            discovered_figures = _collect_report_artifact_candidates(
                [run.get("output_dir")],
                dataset_root=dataset_root,
                suffixes={".png", ".jpg", ".jpeg", ".svg"},
                limit=12,
            )
            for path_value in discovered_tables:
                _remember_related(path_value)
                result_preview_files.append(path_value)
            for path_value in discovered_figures:
                _remember_related(path_value)
                result_figure_files.append(path_value)
            verification = run.get("verification") if isinstance(run.get("verification"), dict) else {}
            if verification:
                status = str(verification.get("status") or "unknown")
                workflow_lines.append(f"   - Verification: `{status}`")
                warnings = [str(item) for item in verification.get("warnings") or [] if str(item).strip()]
                if warnings:
                    workflow_lines.append(f"   - Verification warning: {warnings[0]}")
    else:
        workflow_lines.append("- No executable task completed.")
    if executed_runs:
        fallback_roots = [*run_output_roots, *_default_report_artifact_roots(dataset_root)]
        if not _has_delimited_result_table(result_preview_files, dataset_root=dataset_root):
            result_preview_files.extend(
                _collect_report_artifact_candidates(
                    fallback_roots,
                    dataset_root=dataset_root,
                    suffixes={".csv", ".tsv"},
                    limit=12,
                )
            )
        if not result_preview_files:
            result_preview_files.extend(
                _collect_report_artifact_candidates(
                    fallback_roots,
                    dataset_root=dataset_root,
                    suffixes={".json"},
                    limit=12,
                )
            )
        if not result_figure_files:
            result_figure_files.extend(
                _collect_report_artifact_candidates(
                    fallback_roots,
                    dataset_root=dataset_root,
                    suffixes={".png", ".jpg", ".jpeg", ".svg"},
                    limit=12,
                )
            )
    result_table_sections = _result_table_sections(result_preview_files, dataset_root=dataset_root)
    if result_table_sections:
        lines.extend(
            [
                "",
                "## Key Result Tables",
                "",
                "The report embeds compact previews of the main generated table/JSON outputs. Full backend files remain listed at the end for reproducibility.",
                "",
                *result_table_sections,
            ]
        )
    result_figure_sections = _result_figure_sections(result_figure_files, dataset_root=dataset_root)
    if result_figure_sections:
        lines.extend(
            [
                "",
                "## Key Result Figures",
                "",
                "The report embeds the main generated visual outputs so the result can be reviewed directly from the client.",
                "",
                *result_figure_sections,
            ]
        )
    lines.extend(workflow_lines)
    if result_evaluation:
        findings = [str(item) for item in result_evaluation.get("main_findings") or [] if str(item).strip()]
        result_signals = [item for item in result_evaluation.get("result_signals") or [] if isinstance(item, dict)]
        followups = [str(item) for item in result_evaluation.get("recommended_followups") or [] if str(item).strip()]
        if findings or result_signals:
            lines.extend(
                [
                    "",
                    "## Data-Level Interpretation",
                    "",
                    "This section summarizes what the generated tables and figures imply at the dataset level. It is exploratory evidence, not a clinical claim.",
                    "",
                ]
            )
            if findings:
                lines.append("### Main observations")
                lines.append("")
                lines.extend(f"- {item}" for item in findings[:8])
                lines.append("")
            if result_signals:
                lines.append("### Content-derived signals")
                lines.append("")
                for item in result_signals[:8]:
                    modality = str(item.get("modality") or "liquid biopsy").replace("_", " ")
                    kind = str(item.get("kind") or "signal").replace("_", " ")
                    evidence = str(item.get("evidence") or "").strip()
                    limit = str(item.get("interpretation_limit") or "").strip()
                    lines.append(f"- **{modality} / {kind}:** {evidence or 'signal detected from generated outputs'}")
                    if limit:
                        lines.append(f"  - Interpretation limit: {limit}")
                lines.append("")
            if followups:
                lines.append("### Recommended follow-up")
                lines.append("")
                lines.extend(f"- {item}" for item in followups[:6])
                lines.append("")
    if failed_runs:
        lines.extend(
            [
                "",
                "## Tasks That Could Not Be Completed Automatically",
                "",
            ]
        )
        for idx, run in enumerate(failed_runs, start=1):
            lines.append(f"{idx}. **{run.get('title') or run.get('task_key')}**")
            if run.get("message"):
                lines.append(f"   - Blocker: {run['message']}")
            if run.get("category"):
                lines.append(f"   - Failure category: `{run['category']}`")
            attempts = list(run.get("recovery_attempts") or [])
            if attempts:
                attempted = ", ".join(str(item.get("action") or "unknown") for item in attempts)
                lines.append(f"   - Recovery attempts: {attempted}")
                for attempt in attempts:
                    rollback = attempt.get("rollback") if isinstance(attempt, dict) else None
                    if isinstance(rollback, dict) and rollback.get("manifest"):
                        _remember_related(rollback.get("manifest"))
                        lines.append(
                            f"   - Partial output rollback: moved {rollback.get('moved_count') or 0} item(s); manifest `{rollback['manifest']}`"
                        )
    if result_evaluation:
        if result_evaluation.get("ledger_path"):
            _remember_related(result_evaluation.get("ledger_path"))
        lines.extend(
            [
                "",
                "## Result Evaluation",
                "",
                f"- Evaluation ID: `{result_evaluation.get('evaluation_id') or ''}`",
                f"- Scientific signal: `{result_evaluation.get('scientific_signal') or 'unknown'}`",
                f"- QC status: `{result_evaluation.get('qc_status') or 'unknown'}`",
            ]
        )
        findings = [str(item) for item in result_evaluation.get("main_findings") or [] if str(item).strip()]
        if findings:
            lines.append("- Main findings:")
            lines.extend(f"  - {item}" for item in findings[:8])
        followups = [str(item) for item in result_evaluation.get("recommended_followups") or [] if str(item).strip()]
        if followups:
            lines.append("- Result-driven follow-up candidates:")
            lines.extend(f"  - {item}" for item in followups[:8])
        data_state = result_evaluation.get("data_state") if isinstance(result_evaluation.get("data_state"), dict) else {}
        if data_state:
            families = [str(item) for item in data_state.get("signal_families") or [] if str(item).strip()]
            actions = [str(item) for item in data_state.get("next_safe_actions") or [] if str(item).strip()]
            blockers = [str(item) for item in data_state.get("blockers") or [] if str(item).strip()]
            lines.append("- Data state:")
            if families:
                lines.append(f"  - signals: {', '.join(families[:8])}")
            if actions:
                lines.append(f"  - safe next actions: {', '.join(actions[:5])}")
            if blockers:
                lines.append(f"  - blocker: {blockers[0]}")
        result_signals = [item for item in result_evaluation.get("result_signals") or [] if isinstance(item, dict)]
        if result_signals:
            lines.append("- Content-derived result signals:")
            for item in result_signals[:8]:
                modality = str(item.get("modality") or "liquid biopsy").replace("_", " ")
                kind = str(item.get("kind") or "signal").replace("_", " ")
                evidence = str(item.get("evidence") or "").strip()
                followup = str(item.get("recommended_followup") or "").strip()
                lines.append(f"  - {modality} {kind}: {evidence or 'signal detected from generated outputs'}")
                if followup:
                    lines.append(f"    follow-up: {followup}")
        analysis_concepts = [item for item in result_evaluation.get("analysis_concepts") or [] if isinstance(item, dict)]
        if analysis_concepts:
            lines.append("- Result-driven analysis concepts (all):")
            for item in analysis_concepts[:8]:
                modality = str(item.get("modality") or "liquid biopsy").replace("_", " ")
                question = str(item.get("question") or item.get("concept_id") or "follow-up concept").strip()
                evidence = str(item.get("evidence") or "").strip()
                followup = str(item.get("recommended_followup") or "").strip()
                lines.append(f"  - {modality}: {question}")
                if evidence:
                    lines.append(f"    evidence: {evidence}")
                if followup:
                    lines.append(f"    follow-up: {followup}")
        pending_concepts = [
            item for item in result_evaluation.get("pending_analysis_concepts") or [] if isinstance(item, dict)
        ]
        if pending_concepts:
            lines.append("- Pending analysis concepts:")
            for item in pending_concepts[:8]:
                modality = str(item.get("modality") or "liquid biopsy").replace("_", " ")
                question = str(item.get("question") or item.get("concept_id") or "follow-up concept").strip()
                task_keys = [
                    str(task_key)
                    for task_key in item.get("recommended_task_keys") or []
                    if str(task_key).strip()
                ]
                suffix = f" -> {', '.join(task_keys[:4])}" if task_keys else ""
                lines.append(f"  - {modality}: {question}{suffix}")
        actioned_concepts = [
            item for item in result_evaluation.get("actioned_analysis_concepts") or [] if isinstance(item, dict)
        ]
        if actioned_concepts:
            lines.append("- Actioned analysis concepts:")
            for item in actioned_concepts[:8]:
                modality = str(item.get("modality") or "liquid biopsy").replace("_", " ")
                question = str(item.get("question") or item.get("concept_id") or "follow-up concept").strip()
                task_keys = [
                    str(task_key)
                    for task_key in item.get("actioned_by_task_keys") or []
                    if str(task_key).strip()
                ]
                verification_status = str(item.get("verification_status") or "").strip()
                suffix = f" via {', '.join(task_keys[:4])}" if task_keys else ""
                if verification_status:
                    suffix += f" [{verification_status}]"
                lines.append(f"  - {modality}: {question}{suffix}")
        blocked_concepts = [
            item for item in result_evaluation.get("blocked_analysis_concepts") or [] if isinstance(item, dict)
        ]
        if blocked_concepts:
            lines.append("- Blocked analysis concepts:")
            for item in blocked_concepts[:8]:
                modality = str(item.get("modality") or "liquid biopsy").replace("_", " ")
                question = str(item.get("question") or item.get("concept_id") or "follow-up concept").strip()
                task_keys = [
                    str(task_key)
                    for task_key in item.get("blocked_task_keys") or []
                    if str(task_key).strip()
                ]
                suffix = f" after {', '.join(task_keys[:4])}" if task_keys else ""
                lines.append(f"  - {modality}: {question}{suffix}")
        method_advice = [item for item in result_evaluation.get("method_advice") or [] if isinstance(item, dict)]
        if method_advice:
            lines.append("- Method-advice content:")
            for advice in method_advice[:3]:
                if advice.get("query"):
                    lines.append(f"  - query: {advice['query']}")
                top_methods = [item for item in advice.get("top_methods") or [] if isinstance(item, dict)]
                if top_methods:
                    lines.append(
                        "  - top methods: "
                        + ", ".join(
                            f"{item.get('title') or item.get('key')} [{item.get('availability') or 'unknown'}]"
                            for item in top_methods[:5]
                        )
                    )
                resource_limited = [item for item in advice.get("resource_limited_methods") or [] if isinstance(item, dict)]
                if resource_limited:
                    lines.append(
                        "  - resource-limited optional methods: "
                        + ", ".join(str(item.get("title") or item.get("key")) for item in resource_limited[:5])
                    )
        contracts = [item for item in result_evaluation.get("minimum_output_contract") or [] if isinstance(item, dict)]
        if contracts:
            lines.append("- Minimum output contract:")
            for item in contracts[:6]:
                status = "satisfied" if item.get("satisfied") else "not satisfied"
                lines.append(f"  - {item.get('data_situation')}: {status}")
                missing = [str(value) for value in item.get("missing_outputs") or [] if str(value).strip()]
                if missing:
                    lines.append(f"    missing: {', '.join(missing[:6])}")
                if item.get("blocker"):
                    lines.append(f"    blocker: {item['blocker']}")
        gaps = [item for item in result_evaluation.get("minimum_output_gaps") or [] if isinstance(item, dict)]
        if gaps:
            lines.append("- Minimum output gaps driving the next plan:")
            for item in gaps[:6]:
                situation = str(item.get("data_situation") or "current data")
                missing = [str(value) for value in item.get("missing_outputs") or [] if str(value).strip()]
                tasks = [str(value) for value in item.get("recommended_task_keys") or [] if str(value).strip()]
                suffix = f" -> {', '.join(tasks[:4])}" if tasks else ""
                lines.append(f"  - {situation}: {', '.join(missing[:6])}{suffix}")
        feature_contracts = [item for item in result_evaluation.get("feature_contracts") or [] if isinstance(item, dict)]
        if feature_contracts:
            lines.append("- FeatureBook contracts:")
            for item in feature_contracts[:6]:
                status = str(item.get("status") or "unknown")
                modality = str(item.get("modality") or "signal")
                title = str(item.get("title") or item.get("key") or "feature")
                lines.append(f"  - {title} ({modality}): {status}")
                evidence = [str(value) for value in item.get("output_evidence") or [] if str(value).strip()]
                if evidence:
                    lines.append(f"    evidence: {', '.join(evidence[:6])}")
    if plan_ledger_summary:
        lines.extend(
            [
                "",
                "## Plan Ledger",
                "",
                f"- Ledger root: `{plan_ledger_summary.get('ledger_root')}`",
                f"- Plan versions: {plan_ledger_summary.get('plan_count')}",
                f"- Run records: {plan_ledger_summary.get('run_count')}",
                f"- Result evaluations: {plan_ledger_summary.get('result_evaluation_count')}",
            ]
        )
        if plan_ledger_summary.get("analysis_concept_book_path"):
            _remember_related(plan_ledger_summary.get("analysis_concept_book_path"))
            lines.append(f"- Analysis concept book: `{plan_ledger_summary.get('analysis_concept_book_path')}`")
        concept_memory = (
            plan_ledger_summary.get("concept_memory")
            if isinstance(plan_ledger_summary.get("concept_memory"), dict)
            else {}
        )
        if concept_memory:
            counts = concept_memory.get("counts") if isinstance(concept_memory.get("counts"), dict) else {}
            lines.append(
                "- Concept memory: "
                f"total={concept_memory.get('total_unique_concepts') or 0}, "
                f"pending={counts.get('pending') or 0}, "
                f"actioned={counts.get('actioned') or 0}, "
                f"blocked={counts.get('blocked') or 0}"
            )
            concepts = [item for item in concept_memory.get("concepts") or [] if isinstance(item, dict)]
            if concepts:
                lines.append("- Concept memory highlights:")
                for item in concepts[:6]:
                    state_text = str(item.get("state") or "unknown")
                    modality = str(item.get("modality") or "liquid biopsy").replace("_", " ")
                    question = str(item.get("question") or item.get("concept_id") or "follow-up concept").strip()
                    lines.append(f"  - [{state_text}] {modality}: {question}")
        history = [item for item in plan_ledger_summary.get("plan_history") or [] if isinstance(item, dict)]
        if history:
            lines.append("- Recent plan versions:")
            for item in history[-6:]:
                if item.get("ledger_path"):
                    _remember_related(item.get("ledger_path"))
                lines.append(
                    f"  - `{item.get('plan_id')}` -> recommended `{item.get('recommended_task_key') or 'none'}`; {item.get('why_this_plan_is_new') or ''}"
                )
                novelty = item.get("plan_novelty") if isinstance(item.get("plan_novelty"), dict) else {}
                delta_text = _format_plan_concept_memory_delta(novelty.get("concept_memory_delta"))
                if delta_text:
                    lines.append(f"    concept-memory delta: {delta_text}")
    meta = profile.metadata_profile
    lines.extend(
        [
            "",
            "## Metadata and Label Decision",
            "",
            f"- Decision mode: `{meta.supervision_mode}`",
            f"- Modeling backend: `{meta.modeling_backend}`",
            f"- Confidence: {meta.confidence:.2f}",
            f"- Sample coverage: {meta.coverage:.2f}",
        ]
    )
    if meta.selected_table:
        lines.append(f"- Metadata table: `{meta.selected_table}`")
    if meta.sample_id_col:
        lines.append(f"- Sample ID column: `{meta.sample_id_col}`")
    if meta.label_col:
        lines.append(f"- Label column: `{meta.label_col}`")
    if meta.label_classes:
        class_text = ", ".join(f"{key}={value}" for key, value in meta.label_classes.items())
        lines.append(f"- Label classes: {class_text}")
    lines.append(f"- Labeled samples: {meta.labeled_samples}")
    lines.append(f"- Matched samples: {meta.matched_samples}")
    if meta.supervision_mode == "supervised":
        lines.append(
            "- Interpretation: labels met the exploratory supervised-analysis threshold; any model metrics are screening evidence only, not diagnostic validation."
        )
    elif meta.supervision_mode == "grouped":
        lines.append(
            "- Interpretation: labels were usable for grouped summaries or label-colored plots, but not strong enough for automatic model training."
        )
    elif meta.supervision_mode == "ignored":
        lines.append("- Interpretation: metadata labels were disabled for this session, so the plan stayed label-agnostic.")
    else:
        lines.append("- Interpretation: no reliable classification label was selected, so the plan favored unsupervised QC and structure discovery.")
    if meta.warnings:
        lines.append("- Warnings:")
        lines.extend(f"  - {warning}" for warning in meta.warnings)
    lines.extend(
        [
            "",
            "## Storage Locations",
            "",
            f"- Preprocessing outputs: `{get_preprocessing_root(Path(state.active_path) if state.active_path else None, must_exist=False)}`",
            f"- Analysis tables: `{get_analysis_root(Path(state.active_path) if state.active_path else None, must_exist=False)}`",
            f"- Figures and visualisations: `{get_visualisation_root(Path(state.active_path) if state.active_path else None, must_exist=False)}`",
            f"- Experiment records: `{get_experiments_root(Path(state.active_path) if state.active_path else None, must_exist=False)}`",
            f"- Model artefacts: `{get_models_root(must_exist=False)}`",
            "",
            "## Consolidated Review",
            "",
        ]
    )
    review_text = str(review_summary.get("review_text") or "").strip()
    if review_text:
        lines.append(review_text)
        lines.append("")
    lines.append("## Review Files")
    lines.append("")
    if review_summary.get("review_json"):
        lines.append(f"- JSON review: `{review_summary['review_json']}`")
    if review_summary.get("review_txt"):
        lines.append(f"- Text review: `{review_summary['review_txt']}`")
    lines.append(f"- This autopilot report: `{report_path}`")
    lines.extend(
        [
            "",
            "## Associated Generated Files",
            "",
            "<!-- liquid-agent-associated-files-v1 -->",
        ]
    )
    for path_value in related_files:
        lines.append(f"- `{path_value}`")
    report_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return str(report_path)


def _autopilot_task_priority(task: AssistantTask) -> tuple[int, str]:
    priority_map = {
        "prepare_dataset_archives": 0,
        "blood_preprocessing": 10,
        "blood_encoding": 20,
        "cohort_pipeline": 30,
        "cfdna_analysis": 40,
        "cfdna_visualization": 50,
        "cfdna_raw_signal_analysis": 60,
        "cfdna_raw_signal_visualization": 70,
        "cfdna_browser_track_comparison": 75,
        "liquid_biopsy_method_advisor": 80,
        "review_results": 999,
    }
    return priority_map.get(task.key, 500), task.key


_AUTOPILOT_SOFT_EXTENSION_TASK_KEYS = {
    "cfdna_analysis",
    "cfdna_visualization",
    "cfdna_raw_signal_analysis",
    "cfdna_raw_signal_visualization",
    "cfdna_browser_track_comparison",
    "liquid_biopsy_method_advisor",
}


def _latest_incomplete_preprocessing_checkpoint(profile: ProjectProfile) -> dict[str, Any] | None:
    candidates: list[tuple[float, dict[str, Any]]] = []
    for state_path in profile.preprocessing_run_state_files:
        path = Path(state_path)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(payload.get("status") or "").strip().lower() == "completed":
            continue
        try:
            mtime = path.stat().st_mtime
        except Exception:
            mtime = 0.0
        payload = dict(payload)
        payload["run_state_path"] = str(path.resolve())
        candidates.append((mtime, payload))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    payload = candidates[0][1]
    completed = [str(item) for item in payload.get("samples_completed", []) if str(item).strip()]
    return {
        "status": str(payload.get("status") or "cancelled"),
        "signal": str(payload.get("signal") or ""),
        "output_dir": str(payload.get("output_dir") or ""),
        "run_state_path": str(payload.get("run_state_path") or ""),
        "current_file": str(payload.get("current_file") or ""),
        "completed_sample_count": len(completed),
        "files_total": payload.get("files_total"),
        "file_index": payload.get("file_index"),
        "resume_hint": str(payload.get("resume_hint") or "Run again normally to continue from saved sample-level outputs."),
        "restart_hint": str(payload.get("restart_hint") or "Ask to restart from scratch to ignore this checkpoint and create a fresh output directory."),
    }


def _select_autopilot_task(
    plan: AssistantPlan,
    *,
    executed_keys: set[str],
    failed_keys: set[str],
) -> AssistantTask | None:
    indexed_ready = [
        (idx, task)
        for idx, task in enumerate(plan.tasks)
        if task.ready and task.key not in executed_keys and task.key not in failed_keys and task.key != "review_results"
    ]
    if not indexed_ready:
        return None
    indexed_ready.sort(key=lambda item: (_autopilot_task_priority(item[1]), item[0]))
    return indexed_ready[0][1]


def _autopilot_candidate_tasks(
    plan: AssistantPlan,
    *,
    profile: ProjectProfile,
    executed_keys: set[str],
    failed_keys: set[str],
) -> list[AssistantTask]:
    skip_preprocessing = bool(profile.preprocessing_summary_files) and not _goal_requests_preprocessing_rerun(plan.goal)
    allow_completed_rerun = _autopilot_goal_allows_rerun(plan.goal)
    guarded_verification_tasks = set() if allow_completed_rerun else _latest_repeated_verification_task_keys(profile)
    return [
        task
        for task in plan.tasks
        if task.ready
        and task.key not in executed_keys
        and task.key not in failed_keys
        and task.key not in guarded_verification_tasks
        and task.key != "review_results"
        and not (skip_preprocessing and task.key == "blood_preprocessing")
        and not (
            not allow_completed_rerun
            and _workflow_completion_status(profile, task.key) == "complete"
        )
    ]


def _autopilot_goal_allows_rerun(goal: str | None) -> bool:
    goal_text = str(goal or "").lower()
    return any(
        token in goal_text
        for token in (
            "rerun",
            "re-run",
            "run again",
            "restart",
            "from scratch",
            "重新开始",
            "重新跑",
            "重跑",
        )
    )


def _autopilot_stop_summary(
    plan: AssistantPlan,
    *,
    profile: ProjectProfile,
    executed_keys: set[str],
    failed_keys: set[str],
) -> dict[str, Any]:
    """Explain why the current autopilot loop has no next executable task."""

    allow_completed_rerun = _autopilot_goal_allows_rerun(plan.goal)
    skip_preprocessing = bool(profile.preprocessing_summary_files) and not _goal_requests_preprocessing_rerun(plan.goal)
    guarded_tasks = set() if allow_completed_rerun else _latest_repeated_verification_task_keys(profile)
    actionable = [task for task in plan.tasks if task.key != "review_results"]
    ready = [task for task in actionable if task.ready]
    blocked = [task for task in actionable if not task.ready]
    completed = [
        task
        for task in ready
        if not allow_completed_rerun and _workflow_completion_status(profile, task.key) == "complete"
    ]
    failed = [task for task in ready if task.key in failed_keys]
    executed = [task for task in ready if task.key in executed_keys]
    guarded = [task for task in ready if task.key in guarded_tasks]
    skipped_preprocessing = [task for task in ready if skip_preprocessing and task.key == "blood_preprocessing"]
    review_ready = [task for task in plan.tasks if task.key == "review_results" and task.ready]

    def _titles(tasks: list[AssistantTask], *, limit: int = 4) -> list[str]:
        return [str(task.title or task.key) for task in tasks[:limit]]

    if guarded:
        title = guarded[0].title or guarded[0].key
        return {
            "reason": "verification_guard",
            "message": (
                f"`{title}` was not run again because the same output-verification issue repeated. "
                "The agent paused blind reruns and will prefer method advice, missing input/resource review, or an explicit rerun request."
            ),
            "affected_task_keys": [task.key for task in guarded],
            "next_actions": [
                "Review the latest ToolCard verification warning in the report.",
                "Add missing inputs/resources or explicitly ask to rerun after changing conditions.",
            ],
        }
    if blocked and not ready:
        if executed_keys:
            return {
                "reason": "workflow_stabilized",
                "message": (
                    "The executable workflow completed and produced reusable outputs. "
                    "Only steps that require additional inputs or resources remain blocked."
                ),
                "completed_or_skipped": sorted(executed_keys),
                "affected_task_keys": [task.key for task in blocked[:6]],
                "next_actions": [
                    "Review the generated report, then add the missing inputs only if you want to unlock the optional follow-up steps."
                ],
            }
        missing = []
        for task in blocked[:3]:
            if task.missing_inputs:
                missing.append(f"{task.title}: {', '.join(task.missing_inputs[:3])}")
            else:
                missing.append(task.title or task.key)
        return {
            "reason": "blocked_missing_inputs",
            "message": "No safe executable task is ready because the remaining workflow is blocked by missing inputs.",
            "affected_task_keys": [task.key for task in blocked[:6]],
            "blocked_inputs": missing,
            "next_actions": ["Attach the missing files/resources, then ask the agent to continue from the latest results."],
        }
    if failed and len(failed) >= max(1, len(ready)):
        return {
            "reason": "all_ready_tasks_failed",
            "message": "Every currently ready executable task has already failed in this autopilot session.",
            "affected_task_keys": [task.key for task in failed],
            "next_actions": ["Review the recorded blockers, fix the inputs/resources, then continue the analysis."],
        }
    if ready and len(executed) + len(completed) + len(skipped_preprocessing) >= len(ready):
        return {
            "reason": "workflow_stabilized",
            "message": "All currently ready executable tasks are complete, already executed in this run, or intentionally skipped as reusable.",
            "completed_or_skipped": _titles([*executed, *completed, *skipped_preprocessing]),
            "next_actions": ["Review the generated report and continue only if you want a new scientific follow-up question."],
        }
    if review_ready and not ready:
        return {
            "reason": "review_only",
            "message": "Only result review is currently ready; no additional analysis task is safe to start automatically.",
            "affected_task_keys": [task.key for task in review_ready],
            "next_actions": ["Open the report/results, or provide more data to unlock additional analysis tasks."],
        }
    if not actionable:
        return {
            "reason": "no_executable_tasks",
            "message": "The current plan does not contain an executable liquid-biopsy analysis task.",
            "next_actions": ["Attach supported liquid-biopsy inputs or ask for method advice on the current files."],
        }
    return {
        "reason": "no_safe_candidate",
        "message": "No remaining task passed the current safety, completion, retry, and readiness checks.",
        "affected_task_keys": [task.key for task in actionable[:8]],
        "next_actions": ["Review the plan ledger and result evaluation, then continue with new data or an explicit rerun request."],
    }


def _workflow_steps_for_event(
    plan: AssistantPlan,
    *,
    executed_keys: set[str],
    failed_keys: set[str],
    running_task_key: str | None = None,
) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    if plan.workflow_steps:
        source_steps = [asdict(step) for step in plan.workflow_steps]
    else:
        source_steps = [
            {
                "index": idx,
                "task_key": task.key,
                "title": task.title,
                "status": "ready" if task.ready else "blocked",
                "ready": task.ready,
                "virtual": False,
                "missing_inputs": list(task.missing_inputs or []),
            }
            for idx, task in enumerate(sorted(plan.tasks, key=_autopilot_task_priority), start=1)
        ]
    for item in source_steps:
        key = str(item.get("task_key") or "")
        if key == running_task_key:
            item["runtime_status"] = "running"
        elif key in failed_keys:
            item["runtime_status"] = "failed"
        elif key in executed_keys:
            item["runtime_status"] = "completed"
        else:
            item["runtime_status"] = item.get("status") or "planned"
        payload.append(item)
    return payload


def _workflow_signature(
    plan: AssistantPlan,
    *,
    executed_keys: set[str],
    failed_keys: set[str],
) -> str:
    if plan.workflow_steps:
        rows = [
            (
                step.task_key,
                step.status,
                step.ready,
                step.virtual,
                step.task_key in executed_keys,
                step.task_key in failed_keys,
            )
            for step in plan.workflow_steps
        ]
    else:
        rows = [
            (
                task.key,
                "ready" if task.ready else "blocked",
                task.ready,
                False,
                task.key in executed_keys,
                task.key in failed_keys,
            )
            for task in sorted(plan.tasks, key=_autopilot_task_priority)
        ]
    return json.dumps(rows, sort_keys=True)


def _workflow_step_index(plan: AssistantPlan, task_key: str) -> int | None:
    for step in plan.workflow_steps:
        if step.task_key == task_key:
            return step.index
    for idx, task in enumerate(sorted(plan.tasks, key=_autopilot_task_priority), start=1):
        if task.key == task_key:
            return idx
    return None


def _run_single_source_autopilot(
    console: Any,
    state: ShellState,
    *,
    max_rounds: int = 12,
    max_failed_tasks: int = 4,
    event_callback: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
    progress_callback: Any | None = None,
) -> dict[str, Any]:
    if not state.active_path:
        raise ValueError("Active path is not set.")

    def _emit(payload: dict[str, Any]) -> None:
        if event_callback is not None:
            event_callback(payload)

    executed_keys: set[str] = set()
    failed_keys: set[str] = set()
    executed_runs: list[dict[str, Any]] = []
    failed_runs: list[dict[str, Any]] = []
    run_ledger_records: list[dict[str, Any]] = []
    result_evaluation_records: list[dict[str, Any]] = []
    last_failure: dict[str, Any] | None = None
    last_workflow_signature: str | None = None
    stop_summary: dict[str, Any] | None = None
    round_limit = max(1, int(max_rounds))
    soft_extension_rounds = 0
    max_soft_extension_rounds = 2
    state.current_phase = "autopilot"
    state.current_topic = "project"
    _emit({"kind": "phase", "phase": "autopilot", "message": "Starting autopilot"})
    opening_notes = [
        "I am scanning the current dataset state and turning the planning brief into an end-to-end execution loop.",
        "I will keep rescanning after each step so the next task can adapt to the outputs that actually appear, rather than blindly following a fixed checklist.",
    ]
    _emit_autopilot_working_note(console, _emit, opening_notes)

    def _finish_cancelled_at_checkpoint(task: AssistantTask, plan: AssistantPlan, failure: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            cancelled_profile = scan_project_profile(state.active_path, fasta_path=state.fasta_path)
            resume_checkpoint = _latest_incomplete_preprocessing_checkpoint(cancelled_profile)
        except Exception:
            resume_checkpoint = None
        state.current_phase = "cancelled"
        state.current_topic = "project"
        state.last_completed_task_key = executed_runs[-1]["task_key"] if executed_runs else None
        state.last_completed_task_title = executed_runs[-1]["title"] if executed_runs else None
        state.last_result_excerpt = f"cancelled_at={task.title}"
        state.last_blocker = "cancelled by user"
        _set_recommended_task(state, task_key=task.key, title=task.title, mode="assistant")
        payload = {
            "completion_status": "cancelled",
            "executed_task_keys": [item["task_key"] for item in executed_runs],
            "executed_task_count": len(executed_runs),
            "failed_task_keys": [],
            "failed_task_count": 0,
            "cancelled_task_key": task.key,
            "cancelled_task_title": task.title,
            "last_failure": failure
            or {
                "task_key": task.key,
                "category": "cancelled",
                "message": "Stop requested after the current safe checkpoint completed.",
            },
            "resume_checkpoint": resume_checkpoint,
            "checkpoint_summary": (
                f"{resume_checkpoint.get('completed_sample_count', 0)} completed sample-level output(s) preserved in "
                f"{resume_checkpoint.get('output_dir')}"
                if resume_checkpoint
                else "No resumable preprocessing checkpoint was detected for this cancelled task."
            ),
            "next_actions": [
                "Continue later to resume from completed sample-level outputs where possible.",
                "Say 'restart from scratch' or '重新开始' if you want a fresh preprocessing output directory instead of reusing the checkpoint.",
            ],
        }
        _emit(
            {
                "kind": "task_cancelled",
                "task_key": task.key,
                "title": task.title,
                "workflow_index": _workflow_step_index(plan, task.key),
                "workflow_steps": _workflow_steps_for_event(
                    plan,
                    executed_keys=executed_keys,
                    failed_keys=failed_keys,
                ),
                "failure": payload["last_failure"],
                "resume_checkpoint": resume_checkpoint,
            }
        )
        _emit({"kind": "autopilot_finished", **payload})
        return payload

    def _maybe_extend_round_limit(completed_round: int) -> None:
        nonlocal round_limit, soft_extension_rounds
        if soft_extension_rounds >= max_soft_extension_rounds or failed_runs:
            return
        if cancel_event is not None and cancel_event.is_set():
            return
        try:
            extension_profile, extension_plan = _ensure_assistant_context(state, force=True)
            candidates = _autopilot_candidate_tasks(
                extension_plan,
                profile=extension_profile,
                executed_keys=executed_keys,
                failed_keys=failed_keys,
            )
        except Exception:
            return
        soft_candidates = [
            task
            for task in candidates
            if task.key in _AUTOPILOT_SOFT_EXTENSION_TASK_KEYS
        ]
        if not soft_candidates:
            return
        next_task = sorted(soft_candidates, key=_autopilot_task_priority)[0]
        soft_extension_rounds += 1
        round_limit += 1
        lines = [
            "The configured round limit was reached, but one low-cost follow-up is still clearly ready.",
            f"I will run `{next_task.title}` before stopping, so this pass closes the loop instead of asking you to continue manually.",
        ]
        _emit_autopilot_working_note(console, _emit, lines)
        _emit(
            {
                "kind": "autopilot_soft_extended",
                "after_round": completed_round,
                "new_round_limit": round_limit,
                "next_task_key": next_task.key,
                "next_task_title": next_task.title,
                "message": "Extending this run by one low-cost follow-up task.",
            }
        )

    round_idx = 1
    while round_idx <= round_limit:
        if cancel_event is not None and cancel_event.is_set():
            _emit({"kind": "cancelled", "round": round_idx})
            break
        profile, plan = _ensure_assistant_context(state, force=True)
        workflow_signature = _workflow_signature(plan, executed_keys=executed_keys, failed_keys=failed_keys)
        if workflow_signature != last_workflow_signature:
            _emit(
                {
                    "kind": "workflow_plan" if last_workflow_signature is None else "workflow_replanned",
                    "round": round_idx,
                    "plan_id": plan.plan_id,
                    "parent_plan_id": plan.parent_plan_id,
                    "ledger_path": plan.ledger_path,
                    "why_this_plan_is_new": plan.why_this_plan_is_new,
                    "skills_used": plan.skills_used,
                    "recommended_task_key": plan.recommended_task_key,
                    "workflow_steps": _workflow_steps_for_event(
                        plan,
                        executed_keys=executed_keys,
                        failed_keys=failed_keys,
                    ),
                }
            )
            last_workflow_signature = workflow_signature
        candidates = _autopilot_candidate_tasks(
            plan,
            profile=profile,
            executed_keys=executed_keys,
            failed_keys=failed_keys,
        )
        if not candidates:
            stop_summary = _autopilot_stop_summary(
                plan,
                profile=profile,
                executed_keys=executed_keys,
                failed_keys=failed_keys,
            )
            stop_lines = [
                "I do not see another safe executable task for this run.",
                str(stop_summary.get("message") or "The workflow reached the current safe stopping point."),
            ]
            _emit_autopilot_working_note(console, _emit, stop_lines)
            _emit(
                {
                    "kind": "workflow_idle",
                    "reason": stop_summary.get("reason"),
                    "message": stop_summary.get("message"),
                    "next_actions": stop_summary.get("next_actions") or [],
                    "affected_task_keys": stop_summary.get("affected_task_keys") or [],
                    "workflow_steps": _workflow_steps_for_event(
                        plan,
                        executed_keys=executed_keys,
                        failed_keys=failed_keys,
                    ),
                }
            )
            break
        deterministic_choice, deterministic_trace = _deterministic_autopilot_choice(
            candidates,
            profile=profile,
            executed_keys=executed_keys,
            recommended_task_key=plan.recommended_task_key,
        )
        task, trace_lines = _llm_autopilot_choice(
            state=state,
            plan=plan,
            profile=profile,
            candidates=candidates,
            executed_runs=executed_runs,
            failed_runs=failed_runs,
            deterministic_choice=deterministic_choice,
            deterministic_trace=deterministic_trace,
        )
        trace_lines = _emit_autopilot_working_note(console, _emit, trace_lines) or trace_lines
        _set_recommended_task(state, task_key=task.key, title=task.title, mode="assistant")
        _print_info(console, f"Autopilot round {round_idx}: running {task.title}")
        _emit(
            {
                "kind": "task_started",
                "round": round_idx,
                "task_key": task.key,
                "title": task.title,
                "workflow_index": _workflow_step_index(plan, task.key),
                "workflow_steps": _workflow_steps_for_event(
                    plan,
                    executed_keys=executed_keys,
                    failed_keys=failed_keys,
                    running_task_key=task.key,
                ),
            }
        )
        blood_progress = (
            progress_callback
            if progress_callback is not None
            else _build_blood_progress_reporter(console)
        )

        def _combined_progress(payload: dict[str, Any]) -> None:
            if blood_progress is not None:
                blood_progress(payload)
            _emit({"kind": "progress", "payload": payload})

        outcome = execute_assistant_task_with_recovery(
            task,
            profile=profile,
            llm_client=state.llm_client(),
            progress_callback=_combined_progress,
            cancel_event=cancel_event,
            goal=plan.goal,
            recovery_history=state.recovery_history,
        )
        if not outcome.success:
            last_failure = outcome.failure or {"message": "Unknown autopilot failure", "category": "unknown"}
            if str(last_failure.get("category") or "") == "cancelled":
                try:
                    cancelled_profile = scan_project_profile(state.active_path, fasta_path=state.fasta_path)
                    resume_checkpoint = _latest_incomplete_preprocessing_checkpoint(cancelled_profile)
                except Exception:
                    resume_checkpoint = None
                state.current_phase = "cancelled"
                state.current_topic = "project"
                state.last_completed_task_key = None
                state.last_completed_task_title = None
                state.last_result_excerpt = f"cancelled_at={task.title}"
                state.last_blocker = "cancelled by user"
                _set_recommended_task(state, task_key=task.key, title=task.title, mode="assistant")
                payload = {
                    "completion_status": "cancelled",
                    "executed_task_keys": [item["task_key"] for item in executed_runs],
                    "executed_task_count": len(executed_runs),
                    "failed_task_keys": [],
                    "failed_task_count": 0,
                    "cancelled_task_key": task.key,
                    "cancelled_task_title": task.title,
                    "last_failure": last_failure,
                    "resume_checkpoint": resume_checkpoint,
                    "checkpoint_summary": (
                        f"{resume_checkpoint.get('completed_sample_count', 0)} completed sample-level output(s) preserved in "
                        f"{resume_checkpoint.get('output_dir')}"
                        if resume_checkpoint
                        else "No resumable preprocessing checkpoint was detected for this cancelled task."
                    ),
                    "next_actions": [
                        "Continue later to resume from completed sample-level outputs where possible.",
                        "Say 'restart from scratch' or '重新开始' if you want a fresh preprocessing output directory instead of reusing the checkpoint.",
                    ],
                }
                _emit(
                    {
                        "kind": "task_cancelled",
                        "task_key": task.key,
                        "title": task.title,
                        "workflow_index": _workflow_step_index(plan, task.key),
                        "workflow_steps": _workflow_steps_for_event(
                            plan,
                            executed_keys=executed_keys,
                            failed_keys=failed_keys,
                        ),
                        "failure": last_failure,
                        "resume_checkpoint": resume_checkpoint,
                    }
                )
                _emit({"kind": "autopilot_finished", **payload})
                return payload
            _remember_task_failure(state, last_failure)
            _show_recovery_failure(console, last_failure, outcome.recovery_attempts)
            failed_keys.add(task.key)
            failed_runs.append(
                {
                    "task_key": task.key,
                    "title": task.title,
                    "message": str(last_failure.get("message") or "").strip(),
                    "category": str(last_failure.get("category") or "unknown").strip(),
                    "recovery_attempts": outcome.recovery_attempts,
                }
            )
            try:
                run_record = PlanLedger(profile.dataset_root).write_run(
                    plan_id=plan.plan_id,
                    task_key=task.key,
                    title=task.title,
                    status="failed",
                    summary=None,
                    generated_files=[],
                    verification=None,
                    failure=last_failure,
                    recovery_attempts=outcome.recovery_attempts,
                    round_index=round_idx,
                )
                failed_runs[-1]["run_id"] = run_record.get("run_id")
                failed_runs[-1]["ledger_path"] = run_record.get("ledger_path")
                run_ledger_records.append(run_record)
                _emit({"kind": "run_recorded", "run_id": run_record.get("run_id"), "ledger_path": run_record.get("ledger_path")})
            except Exception:
                pass
            try:
                post_failure_profile = scan_project_profile(state.active_path, fasta_path=state.fasta_path)
                result_evaluation = _write_result_evaluation_to_ledger(
                    post_failure_profile,
                    executed_runs=executed_runs,
                    failed_runs=failed_runs,
                    latest_task_key=task.key,
                )
                if result_evaluation is not None:
                    result_evaluation_records.append(result_evaluation)
                    _emit(
                        {
                            "kind": "result_evaluated",
                            "evaluation_id": result_evaluation.get("evaluation_id"),
                            "ledger_path": result_evaluation.get("ledger_path"),
                            "scientific_signal": result_evaluation.get("scientific_signal"),
                            "qc_status": result_evaluation.get("qc_status"),
                            "analysis_concept_book_path": result_evaluation.get("analysis_concept_book_path"),
                            "main_findings": result_evaluation.get("main_findings", [])[:4],
                            "recommended_followups": result_evaluation.get("recommended_followups", [])[:4],
                        }
                    )
            except Exception:
                pass
            failure_trace = [
                f"`{task.title}` could not be completed automatically after the available recovery attempts.",
                "I will rescan the dataset and keep moving through any remaining safe steps instead of stopping the whole workflow here.",
            ]
            if last_failure.get("message"):
                failure_trace.insert(1, f"The current blocker is: {str(last_failure.get('message')).strip()}.")
            failure_trace = _autopilot_working_note_lines(failure_trace[:3])
            _emit(
                {
                    "kind": "task_failed",
                    "task_key": task.key,
                    "title": task.title,
                    "workflow_index": _workflow_step_index(plan, task.key),
                    "workflow_steps": _workflow_steps_for_event(
                        plan,
                        executed_keys=executed_keys,
                        failed_keys=failed_keys,
                    ),
                    "failure": last_failure,
                    "recovery_attempts": outcome.recovery_attempts,
                }
            )
            _emit(
                {
                    "kind": "replan_started",
                    "failed_task_key": task.key,
                    "title": task.title,
                    "message": "Rescanning outputs and rebuilding the remaining workflow automatically.",
                }
            )
            _emit_autopilot_working_note(console, _emit, failure_trace)
            _invalidate_cached_state(state)
            if len(failed_runs) >= max_failed_tasks:
                stop_summary = {
                    "reason": "failure_limit",
                    "message": "Autopilot reached the configured failure limit for this session and stopped before risking repeated unsafe actions.",
                    "affected_task_keys": [item["task_key"] for item in failed_runs],
                    "next_actions": [
                        "Review the recorded failure categories and recovery attempts.",
                        "Fix missing inputs/resources, then continue from the latest results.",
                    ],
                }
                _print_info(console, "Autopilot reached the failure limit for this session and will stop after writing a review report.")
                break
            round_idx += 1
            continue
        summary = outcome.summary or {}
        generated_files = _collect_generated_file_paths(summary)
        verification = verify_task_outputs(task.key, summary, generated_files)
        executed_keys.add(task.key)
        executed_runs.append(
            {
                "task_key": task.key,
                "title": task.title,
                "summary_excerpt": _summarize_result_for_state(summary),
                "output_dir": summary.get("output_dir"),
                "analysis_modules": list(summary.get("analysis_modules") or []),
                "visualisation_modules": list(summary.get("visualisation_modules") or []),
                "raw_signal_modules": list(summary.get("raw_signal_modules") or []),
                "top_methods": list(summary.get("top_methods") or []),
                "generated_files": generated_files,
                "verification": verification,
            }
        )
        try:
            run_record = PlanLedger(profile.dataset_root).write_run(
                plan_id=plan.plan_id,
                task_key=task.key,
                title=task.title,
                status="completed",
                summary=summary,
                generated_files=generated_files,
                verification=verification,
                round_index=round_idx,
            )
            executed_runs[-1]["run_id"] = run_record.get("run_id")
            executed_runs[-1]["ledger_path"] = run_record.get("ledger_path")
            run_ledger_records.append(run_record)
            _emit({"kind": "run_recorded", "run_id": run_record.get("run_id"), "ledger_path": run_record.get("ledger_path")})
        except Exception:
            pass
        if cancel_event is not None and cancel_event.is_set():
            _emit(
                {
                    "kind": "task_completed",
                    "task_key": task.key,
                    "title": task.title,
                    "workflow_index": _workflow_step_index(plan, task.key),
                    "workflow_steps": _workflow_steps_for_event(
                        plan,
                        executed_keys=executed_keys,
                        failed_keys=failed_keys,
                    ),
                    "summary_excerpt": executed_runs[-1].get("summary_excerpt"),
                }
            )
            _emit_autopilot_working_note(
                console,
                _emit,
                [
                    f"`{task.title}` reached a safe checkpoint after Stop was requested.",
                    "I am stopping here and preserving completed outputs for a later continue or restart decision.",
                ],
            )
            return _finish_cancelled_at_checkpoint(task, plan)
        _print_json_block(console, f"Autopilot Execution Summary: {task.key}", summary, border_style="green")
        _show_result_interpretation(console, state, task.key, summary)
        success_trace = [f"I finished `{task.title}` successfully."]
        output_dir = str(summary.get("output_dir") or "").strip()
        if output_dir:
            success_trace.append(f"The main outputs for this step landed in `{output_dir}`.")
        elif executed_runs[-1].get("summary_excerpt"):
            success_trace.append(f"The key result signal from this step is: {executed_runs[-1]['summary_excerpt']}.")
        next_hint = _autopilot_next_hint(task.key)
        if next_hint:
            success_trace.append(next_hint)
        success_trace = _autopilot_working_note_lines(success_trace[:3])
        _emit(
            {
                "kind": "task_completed",
                "task_key": task.key,
                "title": task.title,
                "workflow_index": _workflow_step_index(plan, task.key),
                "workflow_steps": _workflow_steps_for_event(
                    plan,
                    executed_keys=executed_keys,
                    failed_keys=failed_keys,
                ),
                "summary_excerpt": executed_runs[-1].get("summary_excerpt"),
                "verification": verification,
            }
        )
        try:
            post_task_profile = scan_project_profile(state.active_path, fasta_path=state.fasta_path)
            result_evaluation = _write_result_evaluation_to_ledger(
                post_task_profile,
                executed_runs=executed_runs,
                failed_runs=failed_runs,
                latest_task_key=task.key,
            )
            if result_evaluation is not None:
                result_evaluation_records.append(result_evaluation)
                _emit(
                    {
                        "kind": "result_evaluated",
                        "evaluation_id": result_evaluation.get("evaluation_id"),
                        "ledger_path": result_evaluation.get("ledger_path"),
                        "scientific_signal": result_evaluation.get("scientific_signal"),
                        "qc_status": result_evaluation.get("qc_status"),
                        "analysis_concept_book_path": result_evaluation.get("analysis_concept_book_path"),
                        "main_findings": result_evaluation.get("main_findings", [])[:4],
                        "recommended_followups": result_evaluation.get("recommended_followups", [])[:4],
                    }
                )
        except Exception:
            pass
        _emit_autopilot_working_note(console, _emit, success_trace)
        _invalidate_cached_state(state)
        if round_idx >= round_limit:
            _maybe_extend_round_limit(round_idx)
        round_idx += 1

    closing_notes = [
        "The executable workflow has now stabilized for this run.",
        "I am consolidating the generated outputs into a final review summary and an autopilot report.",
    ]
    if stop_summary is None:
        try:
            exhausted_profile, exhausted_plan = _ensure_assistant_context(state, force=True)
            exhausted_candidates = _autopilot_candidate_tasks(
                exhausted_plan,
                profile=exhausted_profile,
                executed_keys=executed_keys,
                failed_keys=failed_keys,
            )
            if not exhausted_candidates:
                stop_summary = _autopilot_stop_summary(
                    exhausted_plan,
                    profile=exhausted_profile,
                    executed_keys=executed_keys,
                    failed_keys=failed_keys,
                )
        except Exception:
            pass
    if stop_summary is None:
        stop_summary = {
            "reason": "max_rounds_reached",
            "message": "Autopilot reached the configured round limit and stopped at the current safe checkpoint.",
            "next_actions": ["Review the generated report, then ask the agent to continue if more work is needed."],
        }
    _emit_autopilot_working_note(console, _emit, closing_notes)
    final_profile = scan_project_profile(state.active_path, fasta_path=state.fasta_path)
    review_summary = summarize_project_outputs(final_profile, llm_client=state.llm_client())
    final_result_evaluation = _write_result_evaluation_to_ledger(
        final_profile,
        executed_runs=executed_runs,
        failed_runs=failed_runs,
        latest_task_key="autopilot",
    )
    if final_result_evaluation is not None:
        result_evaluation_records.append(final_result_evaluation)
        _emit(
            {
                "kind": "result_evaluated",
                "evaluation_id": final_result_evaluation.get("evaluation_id"),
                "ledger_path": final_result_evaluation.get("ledger_path"),
                "scientific_signal": final_result_evaluation.get("scientific_signal"),
                "qc_status": final_result_evaluation.get("qc_status"),
                "analysis_concept_book_path": final_result_evaluation.get("analysis_concept_book_path"),
                "main_findings": final_result_evaluation.get("main_findings", [])[:4],
                "recommended_followups": final_result_evaluation.get("recommended_followups", [])[:4],
            }
        )
    plan_ledger_summary = None
    try:
        final_ledger = PlanLedger(final_profile.dataset_root)
        final_ledger.write_concept_book()
        plan_ledger_summary = final_ledger.summary()
    except Exception:
        plan_ledger_summary = None
    if last_failure and "fasta_path is required" in str(last_failure.get("message") or ""):
        next_actions = list(review_summary.get("next_actions") or [])
        fasta_action = "Set a FASTA reference with `/fasta <path>` before rerunning blood-signal sequence encoding; the downstream cohort summaries can still be reviewed now."
        next_actions = [action for action in next_actions if not str(action).lower().startswith("run blood-signal encoding")]
        review_summary["next_actions"] = [fasta_action, *next_actions]
    report_path = _write_autopilot_report(
        state,
        profile=final_profile,
        executed_runs=executed_runs,
        failed_runs=failed_runs,
        review_summary=review_summary,
        result_evaluation=final_result_evaluation,
        plan_ledger_summary=plan_ledger_summary,
        stop_summary=stop_summary,
    )
    grounded_next_actions = _grounded_autopilot_next_actions(
        review_summary=review_summary,
        result_evaluation=final_result_evaluation,
        stop_summary=stop_summary,
        report_path=report_path,
        failed_runs=failed_runs,
        plan_ledger_summary=plan_ledger_summary,
    )
    completed_keys_for_final = set(executed_keys)
    completed_keys_for_final.add("final_report")
    try:
        final_report_profile = scan_project_profile(state.active_path, fasta_path=state.fasta_path)
        final_report_plan = plan_assistant_tasks(final_report_profile, goal=state.assistant_goal, llm_client=state.llm_client())
        _attach_plan_ledger(
            final_report_profile,
            final_report_plan,
            completed_task_keys=completed_keys_for_final,
            failed_task_keys=failed_keys,
            generated_by_task={item["task_key"]: list(item.get("generated_files") or []) for item in executed_runs},
            result_evaluation=final_result_evaluation,
            why_this_plan_is_new="Final autopilot report generated; this plan captures remaining follow-up tasks after the completed run.",
        )
        _emit(
            {
                "kind": "workflow_completed",
                "plan_id": final_report_plan.plan_id,
                "parent_plan_id": final_report_plan.parent_plan_id,
                "ledger_path": final_report_plan.ledger_path,
                "recommended_task_key": final_report_plan.recommended_task_key,
                "workflow_steps": _workflow_steps_for_event(
                    final_report_plan,
                    executed_keys=completed_keys_for_final,
                    failed_keys=failed_keys,
                ),
            }
        )
    except Exception:
        # Reporting should never fail just because the UI progress payload could
        # not be refreshed after the final markdown report was written.
        pass
    state.current_phase = "review"
    state.current_topic = "project"
    state.last_completed_task_key = "autopilot"
    state.last_completed_task_title = "End-to-end autopilot analysis"
    state.last_result_excerpt = f"report={report_path}"
    state.last_blocker = (
        f"{last_failure.get('category')}: {last_failure.get('message')}".strip(": ")
        if last_failure
        else None
    )
    _set_recommended_task(state, task_key=None, title=None, mode=None)
    completion_status = "completed"
    if failed_runs and executed_runs:
        completion_status = "completed_with_skips"
    elif failed_runs and not executed_runs:
        completion_status = "blocked"
    result_event_summary = _result_evaluation_event_summary(final_result_evaluation)
    payload = {
        "completion_status": completion_status,
        "executed_task_keys": [item["task_key"] for item in executed_runs],
        "executed_task_count": len(executed_runs),
        "failed_task_keys": [item["task_key"] for item in failed_runs],
        "failed_task_count": len(failed_runs),
        "soft_extension_rounds_used": soft_extension_rounds,
        "report_path": report_path,
        "review_json": review_summary.get("review_json"),
        "review_txt": review_summary.get("review_txt"),
        "top_findings": review_summary.get("top_findings"),
        "next_actions": grounded_next_actions,
        "last_failure": last_failure,
        "stop_reason": stop_summary.get("reason") if isinstance(stop_summary, dict) else None,
        "stop_summary": stop_summary,
        "result_evaluation": final_result_evaluation,
        "result_evaluation_path": (final_result_evaluation or {}).get("ledger_path"),
        "run_ledger_paths": [item.get("ledger_path") for item in run_ledger_records if item.get("ledger_path")],
        "plan_ledger": plan_ledger_summary,
        **result_event_summary,
    }
    _print_json_block(console, "Autopilot Summary", payload, border_style="cyan")
    _print_info(console, f"Autopilot report written to: {report_path}")
    _emit({"kind": "autopilot_finished", **payload})
    return payload


def _write_joint_review_report(state: ShellState, *, source_payloads: list[dict[str, Any]]) -> dict[str, Any]:
    sources = _state_sources(state)
    if not sources:
        raise ValueError("No data sources are attached.")
    token = datetime.now().strftime("%Y%m%d_%H%M%S")
    workspace = joint_workspace_root(sources, active_path=state.active_path)
    from .agent.conversations import ConversationStore, current_conversation
    if current_conversation():
        workspace = ConversationStore().source_workspace(current_conversation(), workspace)
    report_root = workspace / "assistant" / "joint_reports"
    report_root.mkdir(parents=True, exist_ok=True)
    contexts = _scan_joint_source_context(state)
    profiles_by_id = {ctx["source"].source_id: ctx.get("profile") for ctx in contexts}
    inventory_paths = write_joint_source_inventory(
        output_root=report_root,
        sources=sources,
        profiles_by_id=profiles_by_id,
        token=token,
    )
    report_path = report_root / f"joint_autopilot_report_{token}.md"
    related_files = [str(report_path), str(inventory_paths["csv"]), str(inventory_paths["json"])]
    lines = [
        "# Liquid Agent Joint Analysis Report",
        "",
        f"- Generated at: {datetime.now().isoformat(timespec='seconds')}",
        f"- Source count: {len(sources)}",
        f"- Working goal: {state.assistant_goal or 'Source-aware liquid-biopsy analysis'}",
        f"- Joint source inventory CSV: `{inventory_paths['csv']}`",
        f"- Joint source inventory JSON: `{inventory_paths['json']}`",
        "",
        "## Attached Sources",
        "",
    ]
    for idx, ctx in enumerate(contexts, start=1):
        source: DatasetSource = ctx["source"]
        profile: ProjectProfile | None = ctx.get("profile")
        lines.append(f"{idx}. **{source.name}**")
        lines.append(f"   - Source ID: `{source.source_id}`")
        lines.append(f"   - Path: `{source.path}`")
        if profile is not None:
            lines.append(f"   - Likely signal: {primary_signal(profile)}")
            lines.append(
                "   - Assets: "
                f"raw={len(profile.blood_candidates)}, "
                f"features={len(profile.cfdna_feature_dirs) + len(profile.blood_feature_dirs)}, "
                f"fragmentomics={len(profile.frag_dirs)}, "
                f"methylation={len(profile.meth_summary_files)}, "
                f"cnv={len(profile.cnv_dirs)}, "
                f"variants={len(profile.variant_inputs)}, "
                f"labels={len(profile.label_tables)}"
            )
        else:
            lines.append(f"   - Scan blocker: {ctx.get('error') or 'unknown'}")
    lines.extend(["", "## Per-Source Autopilot Runs", ""])
    if source_payloads:
        for item in source_payloads:
            source = item.get("source") or {}
            payload = item.get("payload") or {}
            lines.append(f"- **{source.get('name') or source.get('source_id')}**: {payload.get('completion_status') or 'unknown'}")
            if payload.get("executed_task_keys"):
                lines.append(f"  - Completed tasks: {', '.join(payload.get('executed_task_keys') or [])}")
            if payload.get("failed_task_keys"):
                lines.append(f"  - Skipped/blocked tasks: {', '.join(payload.get('failed_task_keys') or [])}")
            if payload.get("report_path"):
                related_files.append(str(payload["report_path"]))
                lines.append(f"  - Source report: `{payload['report_path']}`")
    else:
        lines.append("- No per-source autopilot run was launched in this review pass.")
    joint_summary = _joint_payload_summary(source_payloads=source_payloads, related_files=related_files)
    lines.extend(
        [
            "",
            "## Joint Output Summary",
            "",
            f"- Source-level tasks completed: {joint_summary['executed_task_count']}",
            f"- Source-level tasks needing follow-up: {joint_summary['failed_task_count']}",
            (
                "- Generated artifact summary: "
                f"reports={joint_summary['artifact_counts'].get('reports', 0)}, "
                f"tables={joint_summary['artifact_counts'].get('tables', 0)}, "
                f"figures={joint_summary['artifact_counts'].get('figures', 0)}"
            ),
        ]
    )
    for item in joint_summary.get("source_summaries") or []:
        lines.append(
            f"- {item.get('name') or item.get('source_id')}: "
            f"{item.get('completion_status') or 'unknown'}, "
            f"completed={item.get('executed_task_count', 0)}, "
            f"follow-up={item.get('failed_task_count', 0)}"
        )
    table_sections = _result_table_sections(related_files, dataset_root=report_root.parent.parent)
    if table_sections:
        lines.extend(
            [
                "",
                "## Key Result Tables",
                "",
                "The report embeds compact previews of the main generated table outputs. Full backend files remain listed at the end for reproducibility.",
                "",
                *table_sections,
            ]
        )
    lines.extend(
        [
            "",
            "## Joint Interpretation Guardrails",
            "",
            "- Treat source identity as a real analysis factor. Differences may reflect assay type, cohort composition, preprocessing status, batch effects, or disease biology.",
            "- Use matched metadata columns before making grouped cross-source comparisons.",
            "- Prefer source-level conclusions first; only merge biological interpretations when the source inventory shows comparable signal families and labels.",
            "",
            "## Next Actions",
            "",
        ]
    )
    blocked = [item for item in source_payloads if (item.get("payload") or {}).get("failed_task_count")]
    if blocked:
        lines.append("- Review the blocked per-source tasks first, then rerun joint autopilot after setup gaps are fixed.")
    else:
        lines.append("- Inspect the joint source inventory, then compare source-level analysis and visualisation reports for shared labels or assay families.")
    lines.append(f"- This joint report: `{report_path}`")
    lines.extend(
        [
            "",
            "## Associated Generated Files",
            "",
            "<!-- liquid-agent-associated-files-v1 -->",
        ]
    )
    seen_related: set[str] = set()
    for path_value in related_files:
        if path_value in seen_related:
            continue
        seen_related.add(path_value)
        lines.append(f"- `{path_value}`")
    report_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return {
        "completion_status": "reviewed" if not source_payloads else "completed_with_joint_report",
        "source_count": len(sources),
        "report_path": str(report_path),
        "source_inventory_csv": inventory_paths["csv"],
        "source_inventory_json": inventory_paths["json"],
        "source_payloads": source_payloads,
        **joint_summary,
    }


def _run_joint_autopilot(
    console: Any,
    state: ShellState,
    *,
    max_rounds: int = 12,
    max_failed_tasks: int = 4,
    event_callback: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
    progress_callback: Any | None = None,
) -> dict[str, Any]:
    sources = _state_sources(state)
    if len(sources) <= 1:
        return _run_single_source_autopilot(
            console,
            state,
            max_rounds=max_rounds,
            max_failed_tasks=max_failed_tasks,
            event_callback=event_callback,
            cancel_event=cancel_event,
            progress_callback=progress_callback,
        )

    def _emit(payload: dict[str, Any]) -> None:
        if event_callback is not None:
            event_callback(payload)

    state.current_phase = "autopilot"
    state.current_topic = "project"
    opening = [
        f"I found {len(sources)} attached data sources, so I will run a source-aware workflow instead of treating the folder as one undifferentiated dataset.",
        "Each source will be scanned and processed with its own feasible preprocessing, analysis, visualisation, and review steps; then I will write a joint source inventory and report.",
    ]
    _emit({"kind": "phase", "phase": "joint_autopilot", "message": "Starting source-aware autopilot"})
    _emit_autopilot_working_note(console, _emit, opening)
    source_payloads: list[dict[str, Any]] = []
    original_active_path = state.active_path
    for idx, source in enumerate(sources, start=1):
        if cancel_event is not None and cancel_event.is_set():
            _emit({"kind": "cancelled", "source_id": source.source_id})
            break
        trace = [
            f"Source {idx}/{len(sources)} is `{source.name}`.",
            "I am switching into this source only long enough to run the normal safe workflow, then I will return to the joint context.",
        ]
        _emit({"kind": "source_started", "source_id": source.source_id, "name": source.name, "path": source.path})
        _emit_autopilot_working_note(console, _emit, trace)
        child_state = replace(
            state,
            active_path=source.path,
            data_sources=[],
            assistant_profile=None,
            assistant_plan=None,
            blood_profile=None,
            blood_plan=None,
            recovery_history=state.recovery_history,
        )
        payload = _run_single_source_autopilot(
            console,
            child_state,
            max_rounds=max_rounds,
            max_failed_tasks=max_failed_tasks,
            event_callback=lambda payload, source=source: _emit({"source_id": source.source_id, **payload}),
            cancel_event=cancel_event,
            progress_callback=progress_callback,
        )
        source_payloads.append({"source": source_to_dict(source), "payload": payload})
        _emit({"kind": "source_finished", "source_id": source.source_id, "payload": payload})
    state.active_path = original_active_path
    _set_state_sources(state, sources)
    summary = _write_joint_review_report(state, source_payloads=source_payloads)
    state.current_phase = "review"
    state.current_topic = "project"
    state.last_completed_task_key = "joint_autopilot"
    state.last_completed_task_title = "Joint source-aware autopilot analysis"
    state.last_result_excerpt = f"report={summary.get('report_path')}"
    state.last_blocker = None
    _set_recommended_task(state, task_key=None, title=None, mode=None)
    _print_json_block(console, "Joint Autopilot Summary", summary, border_style="cyan")
    _print_info(console, f"Joint autopilot report written to: {summary['report_path']}")
    _emit({"kind": "joint_autopilot_finished", **summary})
    return summary


def _run_autopilot(
    console: Any,
    state: ShellState,
    *,
    max_rounds: int = 12,
    max_failed_tasks: int = 4,
    event_callback: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
    progress_callback: Any | None = None,
) -> dict[str, Any]:
    if _has_multiple_sources(state):
        return _run_joint_autopilot(
            console,
            state,
            max_rounds=max_rounds,
            max_failed_tasks=max_failed_tasks,
            event_callback=event_callback,
            cancel_event=cancel_event,
            progress_callback=progress_callback,
        )
    return _run_single_source_autopilot(
        console,
        state,
        max_rounds=max_rounds,
        max_failed_tasks=max_failed_tasks,
        event_callback=event_callback,
        cancel_event=cancel_event,
        progress_callback=progress_callback,
    )


def _offer_autopilot(console: Any, session: Any, state: ShellState, *, reason: str) -> None:
    if _has_multiple_sources(state):
        _show_joint_medical_planning_brief(console, state)
        if not _can_prompt_interactively(session):
            _print_info(console, "Interactive autopilot prompt skipped because this call is running in a non-interactive context.")
            return
        if _prompt_yes_no(session, f"Joint planning brief ready ({reason}). Start source-aware end-to-end autopilot now?", default=True):
            _run_autopilot(console, state)
        return
    profile, plan = _ensure_assistant_context(state, force=False)
    _show_medical_planning_brief(console, state, profile, plan)
    if not _can_prompt_interactively(session):
        _print_info(console, "Interactive autopilot prompt skipped because this call is running in a non-interactive context.")
        return
    if _prompt_yes_no(session, f"Planning brief ready ({reason}). Start end-to-end autopilot now?", default=True):
        _run_autopilot(console, state)


def _run_assistant_goal(console: Any, state: ShellState, goal: str, *, force: bool = False) -> None:
    state.assistant_goal = goal.strip()
    state.current_phase = "planning"
    state.current_topic = _infer_topic_from_text(goal) or state.current_topic or "project"
    if _has_multiple_sources(state):
        _show_joint_medical_planning_brief(console, state)
        return
    profile, plan = _ensure_assistant_context(state, force=force)
    _show_medical_planning_brief(console, state, profile, plan)


def _apply_blood_preference(console: Any, state: ShellState, preference: str, *, force_refresh: bool = False) -> None:
    state.current_phase = "planning"
    state.current_topic = _infer_topic_from_text(preference) or "blood"
    profile, plan = _ensure_blood_context(state, force=force_refresh)
    if preference.strip():
        plan = apply_user_preference(profile, plan, preference.strip(), llm_client=state.llm_client())
        state.blood_plan = plan
        _remember_blood_plan(state)
    _show_blood_profile(console, profile)
    _show_blood_plan(console, profile, plan)


def _show_blood_encoders(console: Any, state: ShellState) -> None:
    _, plan = _ensure_blood_context(state)
    lines = ["Feasible encoders:"]
    lines.extend(f"  - {encoder}" for encoder in plan.feasible_encoders)
    _print_lines_block(console, "Blood Encoders", lines, border_style="yellow")


def _run_review(console: Any, state: ShellState) -> None:
    state.current_phase = "review"
    state.current_topic = "review"
    if _has_multiple_sources(state):
        summary = _write_joint_review_report(state, source_payloads=[])
        _print_json_block(console, "Joint Review Summary", summary, border_style="green")
        return
    profile, _ = _ensure_assistant_context(state)
    summary = summarize_project_outputs(profile, llm_client=state.llm_client())
    _print_json_block(console, "Review Summary", summary, border_style="green")


def _show_followup_advice(console: Any, state: ShellState, task_key: str, summary: dict[str, Any] | None) -> None:
    lines = build_followup_advice(
        task_key=task_key,
        summary=summary if isinstance(summary, dict) else None,
        llm_client=state.llm_client(),
        active_path=state.active_path,
        goal=state.assistant_goal if state.mode == "assistant" else None,
    )
    if lines:
        _print_lines_block(console, "Suggested Next Steps", [f"- {line}" for line in lines], border_style="blue")


def _show_result_interpretation(console: Any, state: ShellState, task_key: str, summary: dict[str, Any] | None) -> None:
    text = build_result_interpretation(
        task_key=task_key,
        summary=summary if isinstance(summary, dict) else None,
        llm_client=state.llm_client(),
        active_path=state.active_path,
        goal=state.assistant_goal if state.mode == "assistant" else None,
    )
    if text:
        _print_lines_block(console, "Result Interpretation", [text], border_style="cyan")


def _show_recovery_failure(console: Any, failure: dict[str, Any], attempts: list[dict[str, Any]]) -> None:
    lines = [
        f"category={failure.get('category') or 'unknown'}",
        f"error={failure.get('exception_type') or 'Error'}: {failure.get('message') or ''}",
    ]
    if attempts:
        lines.append("automatic recovery attempts:")
        for idx, attempt in enumerate(attempts, start=1):
            action = attempt.get("action") or "<unknown>"
            lines.append(f"  {idx}. {action}")
    _print_lines_block(console, "Execution Failed", lines, border_style="red")


def _run_current_task(console: Any, session: Any, state: ShellState, selector: str | None = None) -> None:
    if state.mode == "chat":
        raise ValueError("Chat mode is conversational only. Switch to /mode assistant or /mode blood before using /run.")
    state.current_phase = "executing"
    if state.mode == "assistant":
        if _has_multiple_sources(state):
            if selector:
                raise ValueError("Task-specific `/run <task>` is currently single-source. Use `/autopilot` for source-aware joint execution, or remove sources to narrow the task.")
            _print_info(console, "Multiple sources are attached. Starting source-aware autopilot instead of one isolated task.")
            _run_autopilot(console, state)
            return
        profile, plan = _ensure_assistant_context(state)
        task = _assistant_find_task(plan, selector)
        if task is None:
            raise ValueError("No assistant task matches the requested selector.")
        task = _resolve_task_label_selection(console, session, state, task)
        outcome = execute_assistant_task_with_recovery(
            task,
            profile=profile,
            llm_client=state.llm_client(),
            progress_callback=_build_blood_progress_reporter(console),
            goal=plan.goal,
            recovery_history=state.recovery_history,
        )
        if not outcome.success:
            _remember_task_failure(state, outcome.failure)
            _show_recovery_failure(console, outcome.failure or {}, outcome.recovery_attempts)
            return
        summary = outcome.summary or {}
        state.current_topic = task.key
        _remember_task_result(state, task_key=task.key, task_title=task.title, summary=summary)
        _print_json_block(console, f"Execution Summary: {task.key}", summary, border_style="green")
        _show_result_interpretation(console, state, task.key, summary)
        _show_followup_advice(console, state, task.key, summary)
    else:
        if selector:
            raise ValueError("Blood mode only supports '/run' with no selector.")
        profile, plan = _ensure_blood_context(state)
        assistant_profile = scan_project_profile(state.active_path, fasta_path=state.fasta_path)
        assistant_plan = plan_assistant_tasks(
            assistant_profile,
            goal="encode this blood-biopsy dataset with the current blood-mode preferences",
            llm_client=state.llm_client(),
        )
        assistant_task = _assistant_find_task(assistant_plan, "blood_encoding")
        if assistant_task is not None and assistant_task.ready:
            assistant_task = replace(
                assistant_task,
                parameters={
                    "input_path": profile.input_path,
                    "encoding_plan": asdict(plan),
                },
                notes=[
                    *assistant_task.notes,
                    "Shell blood-mode execution reused the current blood-plan preferences and assistant-side preprocessing dependency handling.",
                ],
            )
            outcome = execute_assistant_task_with_recovery(
                assistant_task,
                profile=assistant_profile,
                llm_client=state.llm_client(),
                progress_callback=_build_blood_progress_reporter(console),
                goal="encode this blood-biopsy dataset with the current blood-mode preferences",
                recovery_history=state.recovery_history,
            )
            if not outcome.success:
                _remember_task_failure(state, outcome.failure)
                _show_recovery_failure(console, outcome.failure or {}, outcome.recovery_attempts)
                return
            summary = outcome.summary or {}
        else:
            summary = execute_encoding_plan(
                profile.input_path,
                plan,
                progress_callback=_build_blood_progress_reporter(console),
            )
        state.current_topic = "blood"
        _remember_task_result(state, task_key="blood_encoding", task_title="Encode Blood Signals", summary=summary)
        _print_json_block(console, "Execution Summary", summary, border_style="green")
        _show_result_interpretation(console, state, "blood_encoding", summary)
        _show_followup_advice(console, state, "blood_encoding", summary)
    _invalidate_cached_state(state)


def _handle_mode_switch(console: Any, state: ShellState, new_mode: str) -> None:
    if new_mode not in {"assistant", "blood", "chat"}:
        raise ValueError("Mode must be 'assistant', 'blood', or 'chat'.")
    state.mode = new_mode
    _print_info(console, f"Shell mode switched to: {state.mode}")


def _extract_skill_learning_source(text: str) -> str | None:
    stripped = text.strip()
    quoted = re.search(r"['\"]([^'\"]+)['\"]", stripped)
    if quoted:
        return quoted.group(1).strip()
    url = re.search(r"https?://\S+", stripped)
    if url:
        return url.group(0).rstrip(".,;)")
    patterns = [
        r"(?:read|learn from|ingest|distill|summari[sz]e)\s+(?:the\s+)?(?:papers?|documents?|notes?)\s+(?:in|under|from)\s+(.+)$",
        r"(?:read|learn from|ingest|distill|summari[sz]e)\s+(.+?)\s+(?:as|into)\s+(?:a\s+)?skill",
        r"(?:阅读|读取|学习|蒸馏|整理).*(?:目录|文件夹|论文|文献)[:：]?\s*(.+)$",
    ]
    for pattern in patterns:
        match = re.search(pattern, stripped, flags=re.I)
        if match:
            candidate = match.group(1).strip()
            candidate = re.sub(r"\s+(?:and|并|然后).*$", "", candidate, flags=re.I).strip()
            return candidate.strip("'\" ")
    return None


def _extract_skill_memory_note(text: str) -> str | None:
    stripped = text.strip()
    patterns = [
        r"remember\s+(?:this\s+)?(?:expert\s+preference|professional\s+observation|workflow\s+observation|practice\s+note|my\s+preference|personal\s+preference|user\s+preference)[:：]?\s*(.+)$",
        r"(?:记住|记录|保存)(?:这个|一下)?(?:专家偏好|专业观察|工作流习惯|经验|我的偏好|个人偏好|用户偏好)[:：]?\s*(.+)$",
    ]
    for pattern in patterns:
        match = re.search(pattern, stripped, flags=re.I)
        if match:
            note = match.group(1).strip()
            return note.strip("'\" ") if note else None
    return None


def _skill_memory_note_is_personal_preference(text: str) -> bool:
    lowered = text.lower()
    return any(
        token in lowered
        for token in (
            "my preference",
            "personal preference",
            "user preference",
            "我的偏好",
            "个人偏好",
            "用户偏好",
        )
    )


def _maybe_apply_skill_learning_request(console: Any, state: ShellState, text: str) -> bool:
    lowered = text.lower()
    memory_note = _extract_skill_memory_note(text)
    if memory_note and any(
        token in lowered
        for token in (
            "expert preference",
            "professional observation",
            "workflow observation",
            "practice note",
            "my preference",
            "personal preference",
            "user preference",
            "remember",
            "专家偏好",
            "专业观察",
            "工作流习惯",
            "经验",
            "我的偏好",
            "个人偏好",
            "用户偏好",
        )
    ):
        if _skill_memory_note_is_personal_preference(text):
            result = remember_user_preference(memory_note, llm_client=state.llm_client())
            _refresh_project_docs_context(console, announce=True, reason="user preference remembered")
            _print_json_block(console, "User Preference Saved", result, border_style="green")
        else:
            result = remember_professional_observation(memory_note, llm_client=state.llm_client())
            _refresh_project_docs_context(console, announce=True, reason="professional observation remembered")
            _print_json_block(console, "Professional Observation Saved", result, border_style="green")
        return True
    if not any(
        token in lowered
        for token in (
            "skill",
            "paper",
            "papers",
            "document",
            "documents",
            "learn from",
            "distill",
            "论文",
            "文献",
            "技能",
            "蒸馏",
        )
    ):
        return False
    source = _extract_skill_learning_source(text)
    if not source:
        return False
    result = ingest_skill_source(source, llm_client=state.llm_client())
    _refresh_project_docs_context(console, announce=True, reason="natural-language skill learning")
    _print_json_block(console, "Skill Ingested", result, border_style="green")
    return True


def _maybe_apply_natural_source_request(console: Any, state: ShellState, text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    joint_match = re.search(
        r"(?i)\buse\s+(.+?)\s+(?:and|,)\s+(.+?)\s+(?:together|for\s+(?:a\s+)?joint|joint\s+analysis)",
        text,
    )
    if joint_match:
        raw_paths = []
        for group in (joint_match.group(1), joint_match.group(2)):
            candidate = re.sub(r"(?i)\s+(?:for|as|in)\s+.*$", "", group).strip().strip("'\" ")
            if candidate:
                raw_paths.append(candidate)
        if len(raw_paths) >= 2:
            try:
                resolved = _set_active_paths(state, raw_paths)
            except Exception:
                return False
            _print_info(console, f"Active joint workspace set to: {resolved}")
            _show_sources(console, state)
            _show_joint_medical_planning_brief(console, state)
            return True
    if any(token in lowered for token in ("list sources", "show sources", "current sources", "数据源列表", "当前数据源")):
        _show_sources(console, state)
        return True
    remove_match = re.search(r"(?i)\\b(?:remove|drop|detach)\\s+(?:data\\s+)?source\\s+([A-Za-z0-9_.:/\\\\-]+)", text)
    if remove_match or any(token in lowered for token in ("删除数据源", "移除数据源", "去掉数据源")):
        selector = remove_match.group(1).strip() if remove_match else re.sub(r".*(?:删除数据源|移除数据源|去掉数据源)[:：]?\\s*", "", text).strip()
        removed = _remove_data_source(state, selector)
        if removed is None:
            _print_error(console, f"No current source matches: {selector}")
        else:
            _print_info(console, f"Detached `{removed.name}` from this task. The files on disk were not deleted.")
            _show_sources(console, state)
        return True
    add_match = re.search(
        r"(?i)\\b(?:add|attach|include)\\s+(?:this\\s+)?(?:data\\s+)?(?:source|dataset|folder)\\s*:?[ ]+(.+)$",
        text,
    )
    if add_match or any(token in lowered for token in ("添加数据源", "加入数据源", "增加数据源")):
        candidate = add_match.group(1).strip() if add_match else re.sub(r".*(?:添加数据源|加入数据源|增加数据源)[:：]?\\s*", "", text).strip()
        candidate = candidate.strip("'\" ")
        if not candidate:
            return False
        try:
            discovered = _add_data_source(state, candidate)
        except Exception:
            return False
        names = ", ".join(source.name for source in discovered) or candidate
        _print_info(console, f"Attached source(s): {names}. Current task now has {_source_count_label(state)} source(s).")
        _show_sources(console, state)
        return True
    return False


def _dispatch_plain_text(console: Any, state: ShellState, text: str, *, session: Any = None) -> None:
    if _maybe_apply_skill_learning_request(console, state, text):
        return
    if _maybe_apply_natural_source_request(console, state, text):
        return
    if _maybe_handle_natural_tools_request(console, state, text):
        return
    if _maybe_handle_natural_copywriter_proxy_request(console, state, text):
        return
    if _maybe_apply_natural_path_request(console, state, text):
        state.mode = "assistant"
        _offer_autopilot(console, session, state, reason="dataset path received")
        return
    if (
        state.active_path
        and state.mode == "assistant"
        and _looks_like_plan_revision_request(text)
        and not _project_faq_context(state, text)
        and not _should_route_to_chat(state, text)
    ):
        merged_goal = _merge_plan_instruction(
            state.assistant_goal or "Perform an end-to-end analysis of this dataset.",
            text,
        )
        _run_assistant_goal(console, state, merged_goal, force=True)
        strength = _plan_revision_strength(text)
        if strength == "firm" or _has_direct_run_intent(text) or _autopilot_prefers_full_run_from_text(text):
            _print_info(console, "Strong revision instruction detected. Starting end-to-end autopilot with the revised plan.")
            _run_autopilot(console, state)
        else:
            _print_info(console, "Revised planning brief ready. Review it, or say `Run the recommended one.` / `start autopilot` to proceed.")
        return
    if _has_recommended_task_followup_intent(text) and state.current_recommended_task_key:
        if not _require_path(state, console):
            return
        if state.current_recommended_mode == "assistant":
            state.mode = "assistant"
            _print_info(
                console,
                f"Using the current recommended assistant task: {state.current_recommended_task_title or state.current_recommended_task_key}",
            )
            _run_current_task(console, session, state, state.current_recommended_task_key)
            return
        if state.current_recommended_mode == "blood":
            state.mode = "blood"
            _print_info(console, "Using the current recommended blood encoding plan.")
            _run_current_task(console, session, state)
            return
    if _looks_like_method_advice_run_request(text):
        _show_method_advice(console, state, query=text, write_report=True)
        return
    if state.active_path and state.mode == "assistant" and _message_wants_dataset_context(text):
        _show_dataset_context_answer(console, state, text)
        return
    if _project_faq_context(state, text):
        state.mode = "chat"
        _run_chat(console, state, text)
        return
    if _should_route_to_chat(state, text):
        state.mode = "chat"
        _run_chat(console, state, text)
        return
    if state.mode == "assistant":
        _run_assistant_goal(console, state, text, force=True)
        if not _has_execution_intent(text):
            return
        profile, plan = _ensure_assistant_context(state)
        task = _assistant_find_task(plan, None)
        if task is None or not task.ready:
            return
        if _autopilot_prefers_full_run_from_text(text):
            _print_info(console, "Broad end-to-end execution intent detected. Starting autopilot.")
            _run_autopilot(console, state)
            return
        if _has_direct_run_intent(text):
            _print_info(console, f"Direct execution intent detected. Running recommended task: {task.title}")
            _run_current_task(console, session, state)
            return
        if _prompt_yes_no(session, f"Plan ready. Execute the recommended task now? ({task.title})", default=True):
            _run_current_task(console, session, state)
        return
    _apply_blood_preference(console, state, text, force_refresh=False)
    if not _has_execution_intent(text):
        return
    if _has_direct_run_intent(text):
        _print_info(console, "Direct execution intent detected. Running the current blood encoding plan.")
        _run_current_task(console, session, state)
        return
    if _prompt_yes_no(session, "Plan ready. Execute the current blood encoding plan now?", default=True):
        _run_current_task(console, session, state)


def _render_graph_cli_event(console: Any, payload: dict[str, Any]) -> None:
    """Render graph/tool events without moving orchestration back into the UI."""

    kind = str(payload.get("kind") or "").strip().lower()
    message = str(payload.get("message") or "").strip()
    if kind == "agent_decision":
        summary = str(payload.get("summary") or "").strip()
        if summary:
            _print_progress_line(console, summary, style="dim")
        return
    if kind in {"agent_step", "job_started", "workflow_replanned"}:
        if message:
            _print_progress_line(console, message, style="cyan")
        return
    if kind == "task_started":
        _print_progress_line(console, f"Running: {payload.get('title') or payload.get('task_key')}", style="bold cyan")
        return
    if kind == "task_completed":
        _print_progress_line(console, f"Completed: {payload.get('title') or payload.get('task_key')}", style="green")
        return
    if kind in {"task_failed", "task_cancelled"}:
        failure = payload.get("failure") if isinstance(payload.get("failure"), dict) else {}
        detail = str(failure.get("message") or message or payload.get("title") or "Task did not complete.")
        _print_error(console, detail)
        return
    if kind == "progress":
        progress = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
        detail = str(progress.get("message") or progress.get("detail") or "").strip()
        if detail:
            _print_progress_line(console, detail, style="dim")


def _run_graph_analysis(
    console: Any,
    state: ShellState,
    *,
    execution_mode: str = "single",
    task_selector: str = "",
    max_steps: int | None = None,
    event_callback: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    from liquidbiopsy_agent.agent.langgraph_runtime import get_liquid_agent_runtime

    def emit(payload: dict[str, Any]) -> None:
        _render_graph_cli_event(console, payload)
        if event_callback is not None:
            event_callback(payload)

    result = get_liquid_agent_runtime().run_analysis(
        thread_id=state.graph_thread_id,
        shell_state=state,
        execution_mode="autopilot" if execution_mode == "autopilot" else "single",
        task_selector=task_selector,
        max_steps=max_steps,
        emit=emit,
        cancel_event=cancel_event,
        interface="cli",
    )
    status = str(result.get("completion_status") or "completed")
    completed = int(result.get("executed_task_count") or 0)
    failed = int(result.get("failed_task_count") or 0)
    next_focus = str(result.get("next_focus") or "").strip()
    lines = [f"Status: {status}", f"Completed tasks: {completed}", f"Failed tasks: {failed}"]
    if next_focus:
        lines.append(f"Next focus: {next_focus}")
    _print_lines_block(console, "Run summary", lines, border_style="green" if not failed else "yellow")
    if state.assistant_plan is not None:
        _show_assistant_plan(console, state.assistant_plan)
    return result


def _dispatch_graph_text(console: Any, state: ShellState, text: str) -> None:
    """Shared LLM-first natural-language entrypoint used by the CLI."""

    from liquidbiopsy_agent.agent.langgraph_runtime import get_liquid_agent_runtime

    image_paths = []
    if text.startswith("/image "):
        from .agent.image_inputs import attach_cli
        parts = shlex.split(text)
        if len(parts)<2:raise ValueError('Usage: /image "path" [question]')
        image_paths = [attach_cli(state.graph_thread_id, parts[1])]
        text = " ".join(parts[2:]) or "Describe the attached figure and its limitations."
    result = get_liquid_agent_runtime().invoke_message(
        extras={"image_paths": image_paths},
        thread_id=state.graph_thread_id,
        shell_state=state,
        message=text,
        emit=lambda payload: _render_graph_cli_event(console, payload),
        interface="cli",
    )
    reply = str(result.get("response") or "").strip()
    if reply:
        _print_markdown_block(console, "Liquid Agent", reply, border_style="cyan")
    route = str(result.get("route") or "chat")
    if route == "plan" and state.assistant_plan is not None:
        _show_assistant_plan(console, state.assistant_plan)
    if route != "run":
        return
    action = result.get("action") if isinstance(result.get("action"), dict) else {}
    _run_graph_analysis(
        console,
        state,
        execution_mode=str(action.get("execution_mode") or result.get("execution_mode") or "single"),
        task_selector=str(action.get("task_selector") or result.get("task_selector") or ""),
    )


def _open_project_wiki(console: Any) -> None:
    """Open the separately deployed public homepage."""
    import webbrowser

    url = os.getenv("LIQUID_AGENT_PORTAL_URL", "https://lcrc-ai.github.io/liquid-agent-wiki/")
    try:
        opened = webbrowser.open(url)
        _print_info(console, f"Opening the public project homepage at {url}" if opened else f"Open {url} in your browser.")
    except webbrowser.Error as exc:
        _print_info(console, f"Could not open the project homepage ({exc}). Open {url} in your browser.")


@new_conversation
def run_liquid_agent_shell(
    *,
    input_path: str | None = None,
    mode: str = "assistant",
    fasta_path: str | None = None,
    llm_provider: str | None = None,
    llm_model: str | None = None,
    llm_base_url: str | None = None,
    llm_model_path: str | None = None,
    llm_api_key: str | None = None,
) -> int:
    """Launch the top-level liquid-agent interactive shell.

    The shell keeps a single session state and reuses the deterministic
    assistant and blood-encoding planning/execution primitives directly,
    rather than nesting multiple independent REPL loops.
    """

    console = _build_console()
    state = ShellState(
        active_path=input_path,
        mode=(mode or "assistant").strip().lower(),
        fasta_path=fasta_path,
        llm_provider=llm_provider,
        llm_model=llm_model,
        llm_base_url=llm_base_url,
        llm_model_path=llm_model_path,
        llm_api_key=llm_api_key,
    )
    if state.mode not in {"assistant", "blood", "chat"}:
        state.mode = "assistant"
    if state.active_path:
        try:
            _set_active_path(state, state.active_path)
        except Exception:
            # Keep the raw value so the existing scan-time error remains visible
            # instead of failing before the shell has drawn its startup state.
            pass

    bootstrap_client = state.llm_client()
    state.llm_provider = bootstrap_client.provider
    state.llm_model = getattr(bootstrap_client, "model_selection", bootstrap_client.model) or None
    state.llm_base_url = None if bootstrap_client.provider == "local" else bootstrap_client.base_url or None
    state.llm_model_path = bootstrap_client.model_path or None

    if os.environ.get("LIQUID_AGENT_SUPPRESS_PY_BANNER") != "1":
        _print_banner(console)
    startup_verbose = os.environ.get("LIQUID_AGENT_STARTUP_VERBOSE") == "1"
    if startup_verbose:
        _show_state(console, state)
    else:
        _show_startup_summary(console, state)
    _show_startup_llm_gate(console, state)
    _maybe_prompt_startup_llm_api_key(console, state)
    _refresh_project_docs_context(console, announce=startup_verbose, reason="startup")
    if startup_verbose:
        _print_shell_help(console)

    session = _build_prompt_session()

    while True:
        raw = _prompt_line(session, state).strip()
        if not raw:
            continue
        try:
            from .agent.behavior_controls import handle_control
            learning_control = handle_control(raw)
            if learning_control is not None:
                _print_markdown_block(console, "Behavior learning", learning_control["body"])
                continue
            if raw.lower() in {"wiki", "/wiki"}:
                _open_project_wiki(console)
                continue
            exit_intent = _classify_exit_intent(state, raw)
            if exit_intent == "exit":
                return 0
            if exit_intent == "confirm":
                if _prompt_yes_no(session, "Do you want to exit liquid-agent now?", default=True):
                    return 0
                _print_info(console, "Staying in the shell.")
                continue
            if raw in {"/exit", "/quit"}:
                return 0
            if raw == "/help":
                _print_shell_help(console)
                continue
            if raw == "/clear":
                _clear_screen(console)
                _print_banner(console)
                _show_state(console, state)
                continue
            if raw == "/show":
                _show_state(console, state)
                continue
            if raw == "/conversations":
                from .agent.conversations import ConversationStore
                _print_lines_block(console,"Active tasks",[r["id"] for r in ConversationStore().list()])
                continue
            if raw == "/memory":
                from .agent.task_memory import task_memory,user_memory_root,memory_root
                import json
                summary = task_memory(state.graph_thread_id).get("summary")
                summary_text = (
                    json.dumps(summary, ensure_ascii=False, indent=2)
                    if summary not in (None, "", {}, [])
                    else "No task summary has been recorded yet."
                )
                _print_lines_block(console, "Local memory", [
                    f"User memory: {user_memory_root()}",
                    f"Task memory: {memory_root(state.graph_thread_id)}",
                    f"Summary: {summary_text}",
                ])
                continue
            if raw.startswith("/link "):
                from .agent.task_memory import create_link
                from .agent.conversations import ConversationStore
                import uuid
                target = "linked-" + uuid.uuid4().hex
                manifest = create_link(target,shlex.split(raw)[1:])
                state.graph_thread_id = target
                state.chat_history = []
                state.active_path = None
                state.data_sources = []
                state.assistant_profile = state.assistant_plan = None
                paths = list(dict.fromkeys(d["path"] for s in manifest["sources"] for d in s["datasets"] if Path(d["path"]).exists()))
                if paths:
                    _set_active_paths(state,paths)
                    for p in paths:
                        ConversationStore().source_workspace(target,p)
                _dispatch_graph_text(console,state,"Summarize every linked task, integrate evidence and limitations, and prepare for combined questions. Do not execute any analyses yet.")
                continue
            if raw.startswith("/use "):
                use_args = shlex.split(raw[5:].strip())
                if not use_args:
                    raise ValueError("Usage: /use <path> [path2 ...]")
                resolved = _set_active_paths(state, use_args)
                _print_info(console, f"Active workspace set to: {resolved}")
                if _has_multiple_sources(state):
                    _show_sources(console, state)
                if state.active_path:
                    state.mode = "assistant"
                    _offer_autopilot(console, session, state, reason="dataset path selected")
                continue
            if raw == "/sources" or raw.startswith("/sources "):
                _handle_sources_command(console, state, raw)
                continue
            if raw == "/metadata" or raw.startswith("/metadata "):
                _handle_metadata_command(console, state, raw)
                continue
            if raw.startswith("/fasta "):
                resolved = _set_fasta_path(state, raw[7:].strip())
                _print_info(console, f"FASTA path set to: {resolved}")
                continue
            if raw.startswith("/mode "):
                _handle_mode_switch(console, state, raw[6:].strip().lower())
                continue
            if raw == "/output":
                _show_output_roots(console, state)
                continue
            if raw.startswith("/output "):
                parts = shlex.split(raw)
                if len(parts) < 3:
                    raise ValueError("Usage: /output <models|experiments|analysis|preprocessing|visualisation> <path|off>")
                kind = parts[1].lower()
                target = parts[2]
                resolved = _set_output_root(state, kind, target)
                _print_info(console, f"{kind} root set to: {resolved}")
                if state.active_path:
                    _show_current_plan(console, state)
                continue
            if raw == "/chat":
                state.mode = "chat"
                _run_chat(console, state, "Introduce yourself and tell me what this project can do.")
                continue
            if raw.startswith("/chat "):
                state.mode = "chat"
                _run_chat(console, state, raw[len("/chat ") :].strip())
                continue
            if raw in {"/profile"}:
                _show_current_profile(console, state)
                continue
            if raw == "/plan":
                _dispatch_graph_text(console, state, raw)
                continue
            if raw == "/tasks":
                _show_current_plan(console, state)
                continue
            if raw.startswith("/goal "):
                if not _require_path(state, console):
                    continue
                state.mode = "assistant"
                _dispatch_graph_text(console, state, f"/plan {raw[6:].strip()}")
                continue
            if raw in {"/review", "/summary"}:
                if not _require_path(state, console):
                    continue
                state.mode = "assistant"
                _run_review(console, state)
                continue
            if raw == "/results" or raw.startswith("/results "):
                parts = shlex.split(raw)
                if len(parts) > 2 and parts[1].lower() in {"ask", "review", "explain"}:
                    try:
                        artifact_index = int(parts[2])
                    except ValueError as exc:
                        raise ValueError("Usage: /results ask <index> [question]") from exc
                    question = " ".join(parts[3:]).strip()
                    _ask_about_result_artifact(console, state, artifact_index, question)
                    continue
                limit = 30
                if len(parts) > 1:
                    try:
                        limit = int(parts[1])
                    except ValueError as exc:
                        raise ValueError("Usage: /results [limit] or /results ask <index> [question]") from exc
                _show_results(console, state, limit=limit)
                continue
            if raw == "/encoders":
                if not _require_path(state, console):
                    continue
                state.mode = "blood"
                _show_blood_encoders(console, state)
                continue
            if raw == "/reload":
                if not _require_path(state, console):
                    continue
                _invalidate_cached_state(state)
                _show_current_profile(console, state)
                _show_current_plan(console, state)
                continue
            if raw in {"/llm", "/llm status"}:
                _show_llm_status(console, state)
                continue
            if raw in {"/llm providers", "/llm models"}:
                _show_llm_providers(console, state)
                continue
            if raw in {"/llm keys", "/llm list-keys"}:
                _show_llm_saved_keys(console)
                continue
            if raw.startswith("/llm delete ") or raw.startswith("/llm forget "):
                parts = shlex.split(raw)
                if len(parts) < 3:
                    raise ValueError("Usage: /llm delete <provider>")
                _delete_saved_llm_provider(console, state, parts[2])
                continue
            if raw == "/llm login":
                _show_llm_login(console, state)
                continue
            if raw.startswith("/llm login "):
                _show_llm_login(console, state, raw[len("/llm login ") :].strip())
                continue
            if raw == "/llm key":
                _prompt_llm_api_key(console, state)
                continue
            if raw.startswith("/llm key "):
                _prompt_llm_api_key(console, state, raw[len("/llm key ") :].strip())
                continue
            if raw.startswith("/llm use "):
                parts = shlex.split(raw)
                if len(parts) < 3:
                    raise ValueError("Usage: /llm use <auto|gpt-id> or /llm use <provider> [model-id]")
                from liquidbiopsy_agent.agent.llm import validate_provider_model
                canonical_provider = parts[2] if parts[2] in {"openai", "gemini", "local"} else "openai"
                model = (parts[3] if len(parts) > 3 else "auto") if parts[2] in {"openai", "gemini", "local"} else parts[2]
                model = validate_provider_model(canonical_provider, model)
                if canonical_provider == "gemini":
                    _print_info(console, describe_llm_provider("gemini")["notes"])
                model_path = None
                base_url = None
                status = _ensure_llm_provider_ready(
                    console,
                    state,
                    canonical_provider,
                    model,
                    base_url=base_url,
                    model_path=model_path,
                )
                chosen = str(status.get("provider") or canonical_provider)
                _refresh_project_docs_context(console, announce=True, reason=f"provider switch -> {chosen}")
                _print_info(
                    console,
                    " | ".join(
                        [
                            f"in-session provider={chosen}",
                            f"model={status.get('model') or state.llm_model or '<default>'}",
                            f"enabled={status.get('enabled')}",
                            f"status={status.get('disable_reason') or 'ready'}",
                        ]
                    ),
                )
                continue
            if raw == "/llm off":
                _set_llm(state, "none", None)
                _print_info(console, "In-session LLM disabled.")
                continue
            if raw == "/llm save":
                path = _save_llm_state(state)
                _print_info(console, f"Saved current in-session LLM config to: {path}")
                continue
            if raw == "/skills" or raw.startswith("/skills "):
                _handle_skills_command(console, state, raw)
                continue
            if raw == "/methods" or raw.startswith("/methods "):
                _handle_methods_command(console, state, raw)
                continue
            if raw == "/tools" or raw.startswith("/tools "):
                _handle_tools_command(console, state, raw)
                continue
            if raw == "/assistant":
                if not _require_path(state, console):
                    continue
                state.mode = "assistant"
                _run_assistant_goal(console, state, state.assistant_goal, force=False)
                continue
            if raw.startswith("/assistant "):
                if not _require_path(state, console):
                    continue
                state.mode = "assistant"
                _run_assistant_goal(console, state, raw[len("/assistant ") :].strip(), force=True)
                continue
            if raw == "/blood":
                if not _require_path(state, console):
                    continue
                state.mode = "blood"
                _apply_blood_preference(console, state, "", force_refresh=False)
                continue
            if raw.startswith("/blood "):
                if not _require_path(state, console):
                    continue
                state.mode = "blood"
                _apply_blood_preference(console, state, raw[len("/blood ") :].strip(), force_refresh=False)
                continue
            if raw == "/run":
                if not _require_path(state, console):
                    continue
                _dispatch_graph_text(console, state, raw)
                continue
            if raw == "/autopilot":
                if not _require_path(state, console):
                    continue
                state.mode = "assistant"
                _dispatch_graph_text(console, state, raw)
                continue
            if raw.startswith("/run "):
                if not _require_path(state, console):
                    continue
                _dispatch_graph_text(console, state, raw)
                continue

            _dispatch_graph_text(console, state, raw)
        except KeyboardInterrupt:
            _print_error(console, "Interrupted. Current operation stopped. You can inspect the plan or run again.")
        except Exception as exc:
            _print_error(console, str(exc))

from __future__ import annotations

import threading
import multiprocessing
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from liquidbiopsy_agent.agent.assistant import (
    AssistantPlan,
    AssistantTask,
    ProjectProfile,
)
from liquidbiopsy_agent.agent.langgraph_runtime import (
    LiquidAgentGraphRuntime,
    _apply_graph_state_to_shell,
    _json_safe,
    _shell_snapshot,
)
from liquidbiopsy_agent.web.job_manager import JobManager


class FakeLLM:
    def __init__(self, replies: list[str] | None = None, *, enabled: bool = True) -> None:
        self.replies = list(replies or [])
        self.enabled = enabled

    def complete(self, _prompt: str) -> str:
        return self.replies.pop(0) if self.replies else ""


def _blocking_process() -> None:
    if os.name != "nt":
        os.setsid()
    time.sleep(30)


@dataclass
class FakeShellState:
    active_path: str | None = None
    data_sources: list[dict[str, Any]] = field(default_factory=list)
    assistant_goal: str = ""
    mode: str = "assistant"
    chat_history: list[dict[str, Any]] = field(default_factory=list)
    assistant_profile: Any | None = None
    assistant_plan: Any | None = None
    fasta_path: str | None = None
    recovery_history: list[dict[str, Any]] = field(default_factory=list)
    metadata_ignored: bool = False
    metadata_override: dict[str, Any] = field(default_factory=dict)
    last_completed_task_key: str | None = None
    last_completed_task_title: str | None = None
    llm: FakeLLM = field(default_factory=FakeLLM)

    def llm_client(self) -> FakeLLM:
        return self.llm


def _plan(*tasks: AssistantTask, recommended: str | None = None, goal: str = "inspect signals") -> AssistantPlan:
    return AssistantPlan(
        goal=goal,
        tasks=list(tasks),
        recommended_task_key=recommended,
        workflow_steps=[],
        why_this_plan_is_new="The plan follows the latest outputs.",
    )


def _task(key: str, title: str, *, recommended: bool = False) -> AssistantTask:
    return AssistantTask(
        key=key,
        title=title,
        rationale="test",
        command_preview="test",
        programmatic_api="test",
        ready=True,
        recommended=recommended,
    )


def test_llm_first_router_uses_current_plan_for_run_it(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LIQUID_AGENT_CONTROLLER", "langgraph")
    runtime = LiquidAgentGraphRuntime(tmp_path / "checkpoints.sqlite3")
    task = _task("raw_analysis", "Analyze raw signals", recommended=True)
    shell = FakeShellState(
        active_path=str(tmp_path),
        assistant_goal="inspect signals",
        llm=FakeLLM([
            '{"intent":"run_next","task_selector":"","goal":"","confidence":0.98,"summary":"Run the recommended step."}'
        ]),
    )

    result = runtime.invoke_message(
        thread_id="chat-1",
        shell_state=shell,
        message="run it",
        state_overrides={"profile": {"dataset_name": "demo"}, "plan": {"goal": "inspect", "recommended_task_key": task.key, "tasks": [task.__dict__]}},
    )

    assert result["route"] == "run"
    assert result["task_selector"] == "raw_analysis"
    assert result["action"]["type"] == "start_graph_run"


def test_explicit_run_number_uses_existing_plan_without_llm_replan(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LIQUID_AGENT_CONTROLLER", "langgraph")
    runtime = LiquidAgentGraphRuntime(tmp_path / "checkpoints.sqlite3")
    first = _task("qc", "Quantification and QC", recommended=True)
    second = _task("heatmap", "Feature heatmap")
    shell = FakeShellState(
        active_path=str(tmp_path),
        assistant_goal="focused QC",
        llm=FakeLLM(enabled=False),
    )

    result = runtime.invoke_message(
        thread_id="numbered-run",
        shell_state=shell,
        message="/run 1",
        state_overrides={
            "profile": {"dataset_name": "demo"},
            "plan": {
                "goal": "focused QC",
                "recommended_task_key": first.key,
                "tasks": [first.__dict__, second.__dict__],
            },
        },
    )

    assert result["route"] == "run"
    assert result["intent"] == "run_task"
    assert result["task_selector"] == "qc"
    assert result["action"]["task_selector"] == "qc"
    assert result["plan"]["goal"] == "focused QC"


def test_chat_node_keeps_mature_conversation_runner_and_checkpoint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LIQUID_AGENT_CONTROLLER", "langgraph")
    runtime = LiquidAgentGraphRuntime(tmp_path / "checkpoints.sqlite3")
    history = [{
        "role": "user", "content": "", "image_paths": ["/owned-task/earlier-figure.png"],
        "attachment_ids": ["earlier-upload"],
    }] + [
        {"role": "user" if index % 2 == 0 else "assistant", "content": f"Earlier context {index}."}
        for index in range(45)
    ]
    shell = FakeShellState(chat_history=history, llm=FakeLLM(['{"intent":"chat","task_selector":"","goal":"","confidence":0.99,"summary":"Answer conversationally."}']))

    def chat_runner(active: FakeShellState, prompt: str) -> None:
        assert active.chat_history == history
        active.chat_history.extend(
            [
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": "A context-aware answer."},
            ]
        )

    first = runtime.invoke_message(
        thread_id="chat-2",
        shell_state=shell,
        message="What can I analyse?",
        extras={"chat_runner": chat_runner},
    )
    assert first["response"] == "A context-aware answer."
    assert len(first["chat_history"]) == 48
    assert first["chat_history"][:46] == history

    recreated = FakeShellState(llm=FakeLLM())
    restored = runtime.get_state("chat-2")
    assert restored is not None
    assert restored["chat_history"][:46] == history
    assert restored["chat_history"][-1]["content"] == "A context-aware answer."
    runtime.delete_thread("chat-2")
    assert runtime.get_state("chat-2") is None
    assert recreated.chat_history == []


def test_local_graph_state_roundtrip_preserves_full_context_and_media() -> None:
    history = [
        {"role": "user" if index % 2 == 0 else "assistant", "content": f"Earlier finding {index}."}
        for index in range(45)
    ] + [
        {
            "role": "user",
            "content": "  Inspect this figure.\nKeep the existing sample exclusions.  ",
            "image_paths": ["/owned-task/figure.png"],
            "attachment_ids": ["upload-receipt-1"],
        },
        {"role": "assistant", "content": "QC contains 12 samples; two were excluded by the user."},
        {
            "role": "user",
            "content": "",
            "image_paths": ["/owned-task/second-figure.png"],
            "attachment_ids": ["upload-receipt-2"],
        },
    ]
    original = FakeShellState(chat_history=history)
    snapshot = _shell_snapshot(original)
    restored = FakeShellState()
    _apply_graph_state_to_shell(snapshot, restored)

    assert len(restored.chat_history) == 48
    assert snapshot["chat_history"] == history
    assert restored.chat_history == history
    assert restored.chat_history[-1]["content"] == ""
    assert restored.chat_history[-1]["attachment_ids"] == ["upload-receipt-2"]
    assert restored.chat_history[-3]["content"].startswith("  Inspect")


@pytest.mark.parametrize("intent", ["scan", "plan"])
def test_explicit_scan_or_plan_retains_previous_findings_and_attachments(
    tmp_path: Path, monkeypatch: Any, intent: str,
) -> None:
    monkeypatch.setenv("LIQUID_AGENT_CONTROLLER", "langgraph")
    runtime = LiquidAgentGraphRuntime(tmp_path / "checkpoints.sqlite3")
    profile = ProjectProfile(input_path=str(tmp_path), dataset_root=str(tmp_path), dataset_name="demo")
    task = _task("qc", "Quantification and QC", recommended=True)
    plan = _plan(task, recommended=task.key)

    def fake_profile_plan(active: FakeShellState, *, include_plan: bool, goal: str = "") -> tuple[Any, Any]:
        active.assistant_profile = profile
        active.assistant_plan = plan if include_plan else None
        return profile, plan if include_plan else None

    monkeypatch.setattr("liquidbiopsy_agent.agent.langgraph_runtime._profile_plan", fake_profile_plan)
    history = [
        {"role": "user", "content": "Retain the original exclusions; do not rerun completed QC."},
        {
            "role": "assistant", "content": "Completed QC: 12 samples, including the two excluded samples.",
            "image_paths": [], "attachment_ids": [],
        },
        {
            "role": "user", "content": "",
            "image_paths": ["/owned-task/qc.png"], "attachment_ids": ["uploaded-qc"],
        },
    ] + [
        {"role": "user" if index % 2 == 0 else "assistant", "content": f"Follow-up {index}."}
        for index in range(43)
    ]
    shell = FakeShellState(active_path=str(tmp_path), chat_history=history, llm=FakeLLM(enabled=False))
    try:
        result = runtime.invoke_message(
            thread_id=f"context-after-{intent}", shell_state=shell,
            message=f"/{intent}", requested_intent=intent,
        )
        checkpoint = runtime.get_state(f"context-after-{intent}")
        assert result["route"] == intent
        assert shell.chat_history[:46] == history
        assert result["chat_history"][:46] == history
        assert checkpoint is not None and checkpoint["chat_history"][:46] == history
        assert len(shell.chat_history) == (48 if intent == "plan" else 46)
        assert shell.chat_history[1]["content"] == "Completed QC: 12 samples, including the two excluded samples."
        assert shell.chat_history[2]["image_paths"] == ["/owned-task/qc.png"]
        assert shell.chat_history[2]["attachment_ids"] == ["uploaded-qc"]
    finally:
        runtime._connection.close()


def test_execution_graph_runs_requested_tool_then_replans(tmp_path: Path, monkeypatch: Any) -> None:
    runtime = LiquidAgentGraphRuntime(tmp_path / "checkpoints.sqlite3")
    task = _task("raw_analysis", "Analyze raw signals", recommended=True)
    profile = ProjectProfile(
        input_path=str(tmp_path),
        dataset_root=str(tmp_path),
        dataset_name="demo",
    )
    plan = _plan(task, recommended=task.key)
    calls: list[str] = []

    def fake_profile_plan(shell_state: FakeShellState, *, include_plan: bool, goal: str = "") -> tuple[Any, Any]:
        shell_state.assistant_profile = profile
        shell_state.assistant_plan = plan
        return profile, plan if include_plan else None

    def fake_execute(selected: AssistantTask, **_kwargs: Any) -> Any:
        calls.append(selected.key)
        return SimpleNamespace(
            success=True,
            summary={"summary": "numeric QC complete", "report": str(tmp_path / "report.md")},
            failure=None,
        )

    monkeypatch.setattr("liquidbiopsy_agent.agent.langgraph_runtime._profile_plan", fake_profile_plan)
    monkeypatch.setattr("liquidbiopsy_agent.agent.assistant.execute_assistant_task_with_recovery", fake_execute)
    shell = FakeShellState(active_path=str(tmp_path), assistant_goal="inspect signals")

    result = runtime.run_analysis(
        thread_id="analysis-1",
        shell_state=shell,
        execution_mode="single",
        task_selector=task.key,
        interface="test",
    )

    assert calls == [task.key]
    assert result["completion_status"] == "completed"
    assert result["completed_task_keys"] == [task.key]
    assert result["plan"]["why_this_plan_is_new"] == "The plan follows the latest outputs."


def test_execution_graph_honours_cancel_before_tool_start(tmp_path: Path, monkeypatch: Any) -> None:
    runtime = LiquidAgentGraphRuntime(tmp_path / "checkpoints.sqlite3")
    called = False

    def should_not_plan(*_args: Any, **_kwargs: Any) -> Any:
        nonlocal called
        called = True
        raise AssertionError("cancelled graph should not scan or execute")

    monkeypatch.setattr("liquidbiopsy_agent.agent.langgraph_runtime._profile_plan", should_not_plan)
    cancel = threading.Event()
    cancel.set()
    result = runtime.run_analysis(
        thread_id="analysis-cancel",
        shell_state=FakeShellState(active_path=str(tmp_path)),
        execution_mode="single",
        cancel_event=cancel,
        interface="test",
    )

    assert result["completion_status"] == "cancelled"
    assert not called


def test_autopilot_does_not_repeat_a_task_within_one_graph_run(tmp_path: Path, monkeypatch: Any) -> None:
    runtime = LiquidAgentGraphRuntime(tmp_path / "checkpoints.sqlite3")
    first = _task("first_analysis", "First analysis", recommended=True)
    second = _task("second_analysis", "Second analysis")
    profile = ProjectProfile(input_path=str(tmp_path), dataset_root=str(tmp_path), dataset_name="demo")
    plan = _plan(first, second, recommended=first.key)
    calls: list[str] = []

    def fake_profile_plan(shell_state: FakeShellState, *, include_plan: bool, goal: str = "") -> tuple[Any, Any]:
        shell_state.assistant_profile = profile
        shell_state.assistant_plan = plan
        return profile, plan if include_plan else None

    def fake_execute(selected: AssistantTask, **_kwargs: Any) -> Any:
        calls.append(selected.key)
        output = tmp_path / f"{selected.key}.csv"
        output.write_text("metric,value\ncount,1\n", encoding="utf-8")
        return SimpleNamespace(success=True, summary={"summary": f"{selected.title} complete", "table": str(output)}, failure=None)

    monkeypatch.setattr("liquidbiopsy_agent.agent.langgraph_runtime._profile_plan", fake_profile_plan)
    shell = FakeShellState(active_path=str(tmp_path), assistant_goal="compare signals")
    result = runtime.run_analysis(
        thread_id="adaptive-run",
        shell_state=shell,
        execution_mode="autopilot",
        max_steps=8,
        task_executor=fake_execute,
        interface="test",
    )

    assert calls == ["first_analysis", "second_analysis"]
    assert result["executed_task_keys"] == calls
    assert Path(result["report_path"]).is_file()
    assert result["artifact_counts"]["tables"] == 2


def test_interaction_checkpoint_restores_workspace_for_recreated_interface(tmp_path: Path) -> None:
    runtime = LiquidAgentGraphRuntime(tmp_path / "checkpoints.sqlite3")
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "sample.bed").write_text("chr1\t10\t80\n", encoding="utf-8")
    original = FakeShellState(active_path=str(dataset), llm=FakeLLM(enabled=False))

    scanned = runtime.invoke_message(
        thread_id="durable-chat",
        shell_state=original,
        message="scan",
        requested_intent="scan",
    )
    assert scanned["route"] == "scan"

    recreated = FakeShellState(llm=FakeLLM(enabled=False))
    planned = runtime.invoke_message(
        thread_id="durable-chat",
        shell_state=recreated,
        message="/plan",
    )

    assert recreated.active_path == str(dataset)
    assert planned["route"] == "plan"
    assert planned["profile"]["dataset_name"] == "dataset"


def test_force_cancel_kills_registered_worker_without_exiting_parent_process() -> None:
    manager = JobManager()
    job = manager.create_job(session_id="session", kind="analysis")
    context = multiprocessing.get_context("spawn")
    process = context.Process(target=_blocking_process)
    process.start()
    manager.set_worker_process(job, process)
    with job.lock:
        job.status = "running"

    status = manager.force_cancel(job)

    assert status == "cancelled"
    assert not process.is_alive()
    assert os.getpid() > 0


def test_json_safe_handles_recursive_and_deep_values() -> None:
    recursive: dict[str, object] = {"name": "loop"}
    recursive["self"] = recursive
    deep: dict[str, object] = {}
    cursor = deep
    for _ in range(40):
        child: dict[str, object] = {}
        cursor["child"] = child
        cursor = child

    safe_recursive = _json_safe(recursive)
    safe_deep = _json_safe(deep)

    assert safe_recursive["self"] == "<recursive-reference>"
    assert "<max-depth>" in str(safe_deep)

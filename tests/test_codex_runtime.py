from __future__ import annotations

import json
import queue
import sqlite3
import threading
import time
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from liquidbiopsy_agent.agent import codex_runtime as cr
from liquidbiopsy_agent.agent.assistant import AssistantPlan, AssistantTask, ProjectProfile
from liquidbiopsy_agent.agent.openai_models import MODEL_CHOICES as OPENAI_MODEL_CHOICES
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools, tool_specs
from liquidbiopsy_agent.shell import ShellState


OPENAI_RUNTIME_MODELS = (
    *(choice["resolved_model"] for choice in OPENAI_MODEL_CHOICES),
    "gpt-6-sol", "gpt-6-astra", "gpt-6.1-sol",
)


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="sk-test-secret", model="gpt-6-luna"))


class Transport:
    instances = []
    calls = []
    response_text = "The requested scientific response."
    block = False
    wrong_model = False

    def __init__(self, **kwargs):
        self.events = queue.Queue()
        self.closed = False
        self.requests = []
        self.responses = []
        self.home = kwargs["home"]
        self.instances.append(self)

    def request(self, method, params, **kw):
        self.requests.append((method, params))
        if method in {"thread/start", "thread/resume"}:
            return {"thread": {"id": "codex-id"}, "model": "other" if self.wrong_model else params["model"]}
        if method == "turn/start":
            for i, (tool, arguments) in enumerate(self.calls):
                self.events.put({"method": "item/tool/call", "id": i, "params": {
                    "threadId": "codex-id", "turnId": "turn-1", "callId": str(i),
                    "tool": tool, "arguments": arguments}})
            if not self.block:
                self.finish()
            return {"turn": {"id": "turn-1"}}
        if method == "turn/interrupt":
            self.events.put({"method": "turn/completed", "params": {"threadId": "codex-id", "turn": {"id": "turn-1", "status": "interrupted"}}})
        return {}

    def finish(self):
        self.events.put({"method": "item/completed", "params": {"threadId": "codex-id", "turnId": "turn-1", "item": {
            "id": "progress", "type": "agentMessage", "phase": "commentary", "text": "Inspecting data."}}})
        self.events.put({"method": "item/completed", "params": {"threadId": "codex-id", "turnId": "turn-1", "item": {
            "id": "answer", "type": "agentMessage", "phase": "final_answer", "text": self.response_text}}})
        self.events.put({"method": "turn/completed", "params": {"threadId": "codex-id", "turn": {"id": "turn-1", "status": "completed"}}})

    def respond(self, identifier, result):
        self.responses.append((identifier, result))

    def reject(self, identifier):
        self.responses.append((identifier, {"rejected": True}))

    def close(self):
        self.closed = True


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    for key, value in {"instances": [], "calls": [], "block": False, "wrong_model": False}.items():
        monkeypatch.setattr(Transport, key, value)
    return cr.CodexConversationRuntime(tmp_path / "runtime", transport_factory=Transport)


def invoke(runtime, state=None, **kwargs):
    return runtime.invoke(graph=SimpleNamespace(), thread_id="conversation-1",
                          shell_state=state or ShellState(), message="Can I encode these samples?", **kwargs)


@pytest.mark.parametrize("model", OPENAI_RUNTIME_MODELS)
def test_real_loop_contract_preserves_context_and_omits_progress_from_final(runtime, monkeypatch, model):
    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="sk-test-secret", model=model))
    state = ShellState()
    first = invoke(runtime, state)
    assert first["runtime"] == "codex"
    assert "Inspecting data" not in first["response"]
    assert len(state.chat_history) == 2
    assert Transport.instances[-1].requests[0][0] == "thread/start"
    assert Transport.instances[-1].requests[0][1]["model"] == model
    invoke(runtime, state)
    second = Transport.instances[-1]
    assert second.requests[0][0] == "thread/resume"
    assert second.requests[0][1]["threadId"] == "codex-id"
    assert second.requests[0][1]["model"] == model
    sent = second.requests[0][1]["dynamicTools"]
    assert sent == Transport.instances[0].requests[0][1]["dynamicTools"]
    assert [spec["name"] for spec in sent] == [spec["name"] for spec in tool_specs()]
    native_peaks = next(spec for spec in sent if spec["name"] == "configure_cfrna_peaks")
    branches = native_peaks["inputSchema"]["properties"]["contract"]["anyOf"]
    assert all(branch["type"] == "object" for branch in branches)
    version_two = next(branch["properties"] for branch in branches if "assignment_strategy" in branch["properties"])
    assert "bin_width" in version_two["parameters"]["properties"]
    assert "sample_id" in version_two["samples"]["items"]["properties"]
    assert "$ref" not in json.dumps(branches)
    assert all(t.closed for t in Transport.instances)
    saved = (runtime._directory("conversation-1") / "state.json").read_text()
    assert "sk-test-secret" not in saved
    assert len(json.loads(saved)["history"]) == 4
    assert json.loads(saved)["model"] == model


def test_prediction_planning_capability_limit_reaches_the_model(runtime):
    invoke(runtime)
    instructions=Transport.instances[-1].requests[0][1]['baseInstructions']
    assert 'inspect_workspace.tasks' in instructions
    assert 'Never invent a task key.' in instructions
    assert 'chat proposal' in instructions and 'prediction-only plans cannot currently be' in instructions
    assert 'run_prediction_study only after the user explicitly authorizes execution' in instructions


def test_no_automatic_analysis_for_a_plain_answer(runtime):
    result = invoke(runtime)
    assert result["execution_results"] == []
    assert result["plan_changed"] is False


def test_revised_final_answer_replaces_the_pre_steer_answer(runtime, monkeypatch):
    def revised(self):
        for identifier, text in (("initial", "Long superseded answer."), ("revised", "Three concise sentences requested by the user.")):
            self.events.put({"method": "item/completed", "params": {"threadId": "codex-id", "turnId": "turn-1", "item": {
                "id": identifier, "type": "agentMessage", "phase": "final_answer", "text": text}}})
        self.events.put({"method": "turn/completed", "params": {"threadId": "codex-id", "turn": {"id": "turn-1", "status": "completed"}}})
    monkeypatch.setattr(Transport, "finish", revised)
    state = ShellState()
    result = invoke(runtime, state)
    assert result["response"] == "Three concise sentences requested by the user."
    assert "superseded" not in json.dumps(state.chat_history)


def test_updated_tool_contract_refreshes_native_thread_with_retained_context(runtime, monkeypatch, tmp_path):
    invoke(runtime)
    state_path = runtime._directory("conversation-1") / "state.json"
    saved = json.loads(state_path.read_text())
    table = tmp_path / "retained.csv"
    table.write_text("sample_id,estimate\nA,2\nB,3\n")
    saved["artifacts"] = [str(table)]
    state_path.write_text(json.dumps(saved))
    monkeypatch.setattr(cr, "INSTRUCTIONS", cr.INSTRUCTIONS + "\nUpdated reporting contract.")
    result = invoke(runtime)
    transport = Transport.instances[-1]
    assert transport.requests[0][0] == "thread/start"
    assert transport.requests[0][1]["model"] == "gpt-6-luna"
    assert str(table) in result["artifacts"]
    updated = json.loads(state_path.read_text())
    assert len(updated["history"]) == 4
    assert updated["runtime_contract"] != saved["runtime_contract"]
    assert table.read_text() == "sample_id,estimate\nA,2\nB,3\n"


def test_invalid_artifact_reply_returns_safe_registry_for_recovery(runtime, tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.privacy import artifact_id
    table = tmp_path / "PRIVATE_PATIENT.csv"
    table.write_text("sample_id,estimate\nSECRET,2\n")
    original = ScientificTools.__init__
    def init(self, **kwargs):
        original(self, **kwargs)
        self.artifacts.add(str(table))
    monkeypatch.setattr(ScientificTools, "__init__", init)
    Transport.calls = [("read_artifact", {"path": "artifact:invalid"})]
    invoke(runtime)
    response = Transport.instances[-1].responses[0][1]
    assert response["success"] is False
    wire = response["contentItems"][0]["text"]
    assert json.loads(wire)["registered_artifacts"][0]["id"] == artifact_id(table)
    assert all(secret not in wire for secret in (str(table), "PRIVATE_PATIENT", "SECRET"))


def test_long_skill_discovery_does_not_exhaust_execution_budget(runtime):
    from liquidbiopsy_agent.agent.skill_runtime import skill_catalog
    # Multi-assay consultations can inspect the catalog before choosing methods.
    Transport.calls = [("list_skills", {"query": skill["key"]})
                       for skill in skill_catalog()][:30]
    assert len(Transport.calls) > 24
    result = invoke(runtime)
    assert all(response["success"] for _, response in Transport.instances[-1].responses)
    assert not result["execution_results"]


def test_tool_results_are_durable_before_next_model_request(runtime, monkeypatch, tmp_path):
    artifact = tmp_path / "synthetic-output.csv"
    artifact.write_text("value\n2\n4\n")
    original_call = ScientificTools.call
    def completed_tool(self, name, args):
        self.artifacts.add(str(artifact))
        return original_call(self, name, args)
    monkeypatch.setattr(ScientificTools, "call", completed_tool)
    observed = []
    original_respond = Transport.respond
    def inspect_checkpoint(self, identifier, result):
        path = runtime._directory("conversation-1") / "state.json"
        observed.append(json.loads(path.read_text()) if path.exists() else {})
        original_respond(self, identifier, result)
    monkeypatch.setattr(Transport, "respond", inspect_checkpoint)
    Transport.calls = [("list_results", {})]
    invoke(runtime)
    assert observed[0].get("artifacts") == [str(artifact)]
    assert observed[0]["last_status"] == "running"


def test_relocated_sqlite_index_is_repaired_without_changing_other_threads(tmp_path):
    home = tmp_path / "home"
    rollout = home / "sessions" / "rollout-test-thread-1.jsonl"
    rollout.parent.mkdir(parents=True)
    rollout.write_text('{"content":"retained"}\n')
    database = home / "state_5.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT, title TEXT)")
        connection.execute("INSERT INTO threads VALUES (?, ?, ?)", ("thread-1", "/old/home/missing.jsonl", "keep title"))
        connection.execute("INSERT INTO threads VALUES (?, ?, ?)", ("other", "/other/missing.jsonl", "other title"))
    assert cr._repair_rollout_location(home, "thread-1")
    assert not cr._repair_rollout_location(home, "thread-1")
    assert not cr._repair_rollout_location(home, "unknown")
    with sqlite3.connect(database) as connection:
        rows = dict((r[0], r[1:]) for r in connection.execute("SELECT * FROM threads"))
    assert rows["thread-1"] == (str(rollout), "keep title")
    assert rows["other"] == ("/other/missing.jsonl", "other title")
    assert rollout.read_text() == '{"content":"retained"}\n'


@pytest.mark.parametrize("relocated", [False, True])
def test_missing_rollout_recovers_before_generation_with_same_context(runtime, monkeypatch, relocated):
    state = ShellState()
    invoke(runtime, state)
    home = runtime._directory("conversation-1") / "home"
    rollout = home / "sessions" / "2026" / "rollout-test-codex-id.jsonl"
    if relocated:
        rollout.parent.mkdir(parents=True)
        rollout.write_text("{}\n")
    original = Transport.request

    def request(self, method, params, **kwargs):
        if method == "thread/resume" and "path" not in params:
            self.requests.append((method, dict(params)))
            raise cr.CodexError("no rollout found for thread id codex-id")
        return original(self, method, params, **kwargs)

    monkeypatch.setattr(Transport, "request", request)
    result = invoke(runtime, state)
    assert result["response"] == Transport.response_text
    requests = Transport.instances[-1].requests
    assert [m for m, _ in requests] == ["thread/resume", "thread/resume" if relocated else "thread/start", "turn/start"]
    assert requests[1][1]["model"] == "gpt-6-luna"
    if relocated:
        assert requests[1][1]["path"] == str(rollout)
    else:
        assert "threadId" not in requests[1][1]
        text = requests[-1][1]["input"][0]["text"]
        assert "prior_conversation" in text
        assert Transport.response_text in text
    assert len(state.chat_history) == 4


@pytest.mark.parametrize("error", ["Incorrect API key", "Codex thread/resume timed out.", "permission denied"])
def test_resume_errors_do_not_restart_or_substitute(runtime, monkeypatch, error):
    state = ShellState()
    invoke(runtime, state)
    original = Transport.request

    def request(self, method, params, **kwargs):
        if method == "thread/resume":
            self.requests.append((method, params))
            raise cr.CodexError(error)
        return original(self, method, params, **kwargs)

    monkeypatch.setattr(Transport, "request", request)
    with pytest.raises(cr.CodexError, match=error):
        invoke(runtime, state)
    assert [m for m, _ in Transport.instances[-1].requests] == ["thread/resume"]


def test_missing_report_gets_one_execution_disabled_completion_pass(runtime, monkeypatch):
    class ReportBridge:
        def __init__(self, **kwargs):
            self.runs = [{"executed_task_count": 1}]
            self.reports = []
            self.artifacts = set()
            self.plan_changed = self.workspace_changed = self.finalizing = False
        def artifact_entries(self):
            return []
    monkeypatch.setattr(cr, "ScientificTools", ReportBridge)
    result = invoke(runtime)
    assert len([m for m, _ in Transport.instances[-1].requests if m == "turn/start"]) == 2
    assert "no completed scientific report" in result["response"]


def test_report_completion_pass_cannot_execute_more_analysis(tmp_path):
    tool = ScientificTools(state=ShellState(), graph=None, thread_id="report-only", emit=lambda e: None,
                           cancel_event=threading.Event())
    tool.finalizing = True
    with pytest.raises(ValueError, match="completion pass"):
        tool.call("run_analysis", {"task_key": "any-task"})
    with pytest.raises(ValueError, match="completion pass"):
        tool.call("attach_source", {"path": str(tmp_path)})


@pytest.mark.parametrize("interface", ["web", "cli"])
def test_both_interfaces_share_default_codex_controller(tmp_path, monkeypatch, interface):
    from liquidbiopsy_agent.agent.langgraph_runtime import LiquidAgentGraphRuntime
    monkeypatch.delenv("LIQUID_AGENT_CONTROLLER", raising=False)
    calls = []
    def invoke(**kwargs):
        calls.append(kwargs)
        return {"runtime": "codex", "response": "Contextual reply"}
    monkeypatch.setattr(cr, "get_codex_runtime", lambda: SimpleNamespace(invoke=invoke))
    graph = LiquidAgentGraphRuntime(tmp_path / "shared.sqlite")
    try:
        result = graph.invoke_message(thread_id="shared", shell_state=ShellState(llm_provider="openai"),
                                      message="Can I try something else?", interface=interface)
        assert result["runtime"] == "codex"
        assert calls[0]["message"] == "Can I try something else?"
        assert calls[0]["graph"] is graph
    finally:
        graph._connection.close()


def test_typed_tools_are_available_and_arbitrary_tools_rejected(runtime, monkeypatch):
    monkeypatch.setattr(Transport, "calls", [("exec", {"command": "rm -rf data"})])
    invoke(runtime)
    specs = Transport.instances[-1].requests[0][1]["dynamicTools"]
    assert {x["name"] for x in specs} == {x["name"] for x in tool_specs()}
    assert Transport.instances[-1].responses[0][1]["success"] is False


def test_model_upgrade_is_never_silent(runtime, monkeypatch):
    monkeypatch.setattr(Transport, "wrong_model", True)
    with pytest.raises(cr.CodexError, match="different model"):
        invoke(runtime)
    assert Transport.instances[-1].closed


@pytest.mark.parametrize("new_model", OPENAI_RUNTIME_MODELS)
def test_openai_model_upgrade_retains_task_context_and_records_transition(runtime, monkeypatch, new_model):
    old_state = ShellState(assistant_plan=AssistantPlan(
        goal="Review cfRNA QC", tasks=[task("qc")], recommended_task_key="qc"))
    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="sk-test-secret", model="gpt-5.6-luna", provider="openai"))
    invoke(runtime, old_state)

    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="sk-test-secret", model=new_model, provider="openai"))
    restored = ShellState()
    invoke(runtime, restored)

    transport = Transport.instances[-1]
    assert transport.requests[0][0] == "thread/resume"
    assert transport.requests[0][1]["model"] == new_model
    assert restored.assistant_plan.goal == "Review cfRNA QC"
    saved = json.loads((runtime._directory("conversation-1") / "state.json").read_text())
    assert saved["model"] == new_model and len(saved["history"]) == 4
    from liquidbiopsy_agent.agent.task_memory import recent_task_events
    transitions = [row for row in recent_task_events("conversation-1") if row["type"] == "model_changed"]
    assert transitions[-1]["payload"] == {
        "previous_provider": "openai", "previous_model": "gpt-5.6-luna",
        "provider": "openai", "model": new_model, "task_context_retained": True,
    }


def test_empty_ui_media_fields_preserve_native_context_across_model_switch(runtime, monkeypatch):
    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="sk-test-secret", model=kw["model"], provider="openai"))
    first_answer = "The QC review contains 12 samples."
    monkeypatch.setattr(Transport, "response_text", first_answer)
    state = ShellState(llm_provider="openai", llm_model="gpt-6.1-sol")
    invoke(runtime, state)

    # The Web conversation round-trip materializes optional empty fields that
    # were absent from the runtime's original text-only transcript.
    ui_history = [dict(row, image_paths=[], attachment_ids=[]) for row in state.chat_history]
    restored = ShellState(llm_provider="openai", llm_model="gpt-6-luna", chat_history=ui_history)
    monkeypatch.setattr(Transport, "response_text", "The follow-up conversation is retained.")
    result = invoke(runtime, restored)

    transport = Transport.instances[-1]
    assert transport.requests[0][0] == "thread/resume"
    assert transport.requests[0][1]["threadId"] == "codex-id"
    assert transport.requests[0][1]["model"] == "gpt-6-luna"
    assert result["execution_results"] == []
    assert len(restored.chat_history) == 4
    assert restored.chat_history[:2] == ui_history
    assert restored.chat_history[1]["content"] == first_answer
    saved = json.loads((runtime._directory("conversation-1") / "state.json").read_text())
    assert len(saved["model_history"]) == 4
    assert saved["model_history"][1] == {"role": "assistant", "content": first_answer}
    assert saved["history"][:2] == ui_history


@pytest.mark.parametrize("provider", ["openai", "gemini"])
def test_ui_scan_and_plan_messages_keep_reviewed_model_context_on_switch(runtime, monkeypatch, tmp_path, provider):
    from liquidbiopsy_agent.agent import gemini_transport

    class GeminiStub(Transport):
        def __init__(self, *, home, api_key):
            super().__init__(home=home)

    monkeypatch.setattr(gemini_transport, "GeminiTransport", GeminiStub)
    selected = {"provider": "openai", "model": "gpt-6-luna"}
    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="sk-test-secret", **selected))
    monkeypatch.setattr(Transport, "response_text", "The cohort has 12 samples; continue QC only.")
    state = ShellState()
    invoke(runtime, state)
    state_path = runtime._directory("conversation-1") / "state.json"
    initial = json.loads(state_path.read_text())
    private_path = tmp_path / "PRIVATE_SCAN_CANARY"
    # These local action messages belong in the UI history, but have never
    # passed the provider's summary boundary and must not become model history.
    ui_actions = [
        {"role": "assistant", "content": f"Scan complete: {private_path}; PRIVATE_SCAN_RECORD."},
        {"role": "assistant", "content": "Plan updated locally: PRIVATE_PLAN_RECORD."},
    ]
    ui_history = [dict(row, image_paths=[], attachment_ids=[]) for row in initial["history"]] + ui_actions
    plan = AssistantPlan(goal="Continue cfRNA QC", tasks=[task("qc")], recommended_task_key="qc")
    restored = ShellState(chat_history=ui_history, assistant_plan=plan)
    selected.update(provider=provider, model="gpt-6.1-sol" if provider == "openai" else "gemini-3.1-pro-preview")
    monkeypatch.setattr(Transport, "response_text", "The earlier QC discussion and current plan are retained.")
    result = invoke(runtime, restored)

    transport = Transport.instances[-1]
    assert transport.requests[0][0] == ("thread/resume" if provider == "openai" else "thread/start")
    turn = next(params for method, params in transport.requests if method == "turn/start")
    text = turn["input"][0]["text"]
    snapshot = json.loads(text.split("\n", 1)[1].split("\n\nUser message:\n", 1)[0])
    if provider == "gemini":
        assert snapshot["prior_conversation"] == initial["model_history"]
    assert snapshot["current_plan"][0]["key"] == "qc"
    assert all(secret not in text for secret in (str(private_path), "PRIVATE_SCAN_RECORD", "PRIVATE_PLAN_RECORD"))
    saved = json.loads(state_path.read_text())
    assert saved["model_history"][:2] == initial["model_history"]
    assert len(saved["model_history"]) == 4
    assert not any("PRIVATE_" in row["content"] for row in saved["model_history"])
    assert saved["history"][:4] == ui_history
    assert saved["plan"]["goal"] == plan.goal and result["execution_results"] == []


def seed_reviewed_history_window(runtime):
    invoke(runtime)
    state_path = runtime._directory("conversation-1") / "state.json"
    saved = json.loads(state_path.read_text())
    history = [row for index in range(24) for row in (
        {"role": "user", "content": f"Review QC measurement {index}; no DE."},
        {"role": "assistant", "content": f"Reviewed assistant result {index}; QC remains exploratory."},
    )]
    saved.update(history=history, model_history=history)
    state_path.write_text(json.dumps(saved))
    return state_path, history


def test_full_history_window_rolls_forward_without_forgetting_reviewed_context(runtime, monkeypatch):
    from liquidbiopsy_agent.agent.task_memory import write_summary
    state_path, initial_history = seed_reviewed_history_window(runtime)
    write_summary("conversation-1", {"goal": "Continue the 24-turn QC review"})
    ui_actions = [
        {"role": "assistant", "content": "Local scan updated: PRIVATE_SCAN_WINDOW_RECORD."},
        {"role": "assistant", "content": "Local plan updated: PRIVATE_PLAN_WINDOW_RECORD."},
    ]
    ui_history = [dict(row, image_paths=[], attachment_ids=[]) for row in initial_history[2:]] + ui_actions
    restored = ShellState(chat_history=ui_history)
    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="sk-test-secret", provider="openai", model="gpt-6.1-sol"))
    invoke(runtime, restored)

    transport = Transport.instances[-1]
    assert transport.requests[0][0] == "thread/resume"
    turn = next(params for method, params in transport.requests if method == "turn/start")
    text = turn["input"][0]["text"]
    assert "Continue the 24-turn QC review" in text
    assert "PRIVATE_SCAN_WINDOW_RECORD" not in text and "PRIVATE_PLAN_WINDOW_RECORD" not in text
    saved = json.loads(state_path.read_text())
    assert len(saved["history"]) == len(saved["model_history"]) == 48
    assert saved["history"][:-2] == ui_history[2:]
    assert saved["model_history"][:-2] == initial_history[2:]
    assert not any("PRIVATE_" in row["content"] for row in saved["model_history"])


@pytest.mark.parametrize("change", ["middle-edit", "one-row-coincidence", "two-row-coincidence"])
def test_full_window_real_edits_and_short_coincidences_invalidate_native_context(runtime, monkeypatch, change):
    from liquidbiopsy_agent.agent.task_memory import write_summary
    state_path, initial_history = seed_reviewed_history_window(runtime)
    write_summary("conversation-1", {"goal": "Superseded QC decision"})
    if change == "middle-edit":
        ui_history = [dict(row) for row in initial_history[2:]] + [
            {"role": "assistant", "content": "New local scan summary."},
            {"role": "assistant", "content": "New local plan summary."},
        ]
        ui_history[20]["content"] = "Replacement consent: do not run the former analysis."
    else:
        overlap = 1 if change == "one-row-coincidence" else 2
        ui_history = [dict(row) for row in initial_history[-overlap:]] + [
            {"role": "user" if index % 2 == 0 else "assistant", "content": f"Replacement history message {index}."}
            for index in range(48 - overlap)
        ]
    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="sk-test-secret", provider="openai", model="gpt-6.1-sol"))
    invoke(runtime, ShellState(chat_history=ui_history))

    transport = Transport.instances[-1]
    assert transport.requests[0][0] == "thread/start"
    turn = next(params for method, params in transport.requests if method == "turn/start")
    text = turn["input"][0]["text"]
    snapshot = json.loads(text.split("\n", 1)[1].split("\n\nUser message:\n", 1)[0])
    assert snapshot["prior_conversation"]
    assert all(row["role"] == "user" for row in snapshot["prior_conversation"])
    assert snapshot["memory"]["task_summary"] is None
    assert "Superseded QC decision" not in text and "Reviewed assistant result" not in text
    saved = json.loads(state_path.read_text())
    assert not any("Reviewed assistant result" in row["content"] for row in saved["model_history"])


def test_provider_round_trip_replays_safe_conversation_plan_results_and_memory(runtime, monkeypatch, tmp_path):
    from liquidbiopsy_agent.agent import gemini_transport, local_models, local_transport
    from liquidbiopsy_agent.agent.privacy import artifact_id
    from liquidbiopsy_agent.agent.task_memory import remember_user, task_memory, write_summary

    class GeminiStub(Transport):
        def __init__(self, *, home, api_key):
            super().__init__(home=home)

    class LocalStub(Transport):
        def __init__(self, *, home, profile):
            self.profile = dict(profile)
            super().__init__(home=home)

    monkeypatch.setattr(gemini_transport, "GeminiTransport", GeminiStub)
    monkeypatch.setattr(local_transport, "LocalTransport", LocalStub)
    local_profile = {"id": "local-qc", "model": "qwen3:14b", "vision": False,
                     "base_url": "http://127.0.0.1:11434/v1", "context_tokens": 32768}
    selected = {"provider": "openai", "model": "gpt-6-luna", "local_profile": None}
    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="sk-test-secret", model_selection="local-qc", **selected))
    monkeypatch.setattr(local_models, "get_profile", lambda _: selected["local_profile"])

    private_source = tmp_path / "PRIVATE_PATIENT_SOURCE"
    private_source.mkdir()
    artifact = private_source / "qc-summary.csv"
    original_contents = "sample_id,missing_fraction\nPRIVATE_SAMPLE_1,0.04\n"
    artifact.write_text(original_contents)
    original_init = ScientificTools.__init__
    initialized = []

    def initialize(self, **kwargs):
        original_init(self, **kwargs)
        if not initialized:
            self.artifacts.add(str(artifact))
        initialized.append(self)

    monkeypatch.setattr(ScientificTools, "__init__", initialize)
    user_message = f"Keep QC only for 12 plasma samples at `{private_source}`; do not run DE."
    first_answer = f"The 12-sample QC review is complete. No DE was run. Output: `{artifact}`."
    monkeypatch.setattr(Transport, "response_text", first_answer)
    plan = AssistantPlan(goal="Review cfRNA QC only", tasks=[task("qc")], recommended_task_key="qc")
    state = ShellState(assistant_plan=plan, active_path=str(private_source))
    runtime.invoke(graph=None, thread_id="conversation-1", shell_state=state, message=user_message)
    first_history = list(state.chat_history)
    write_summary("conversation-1", {"goal": "Continue QC only", "limitations": ["No DE run"]})
    remember_user("report-format", "Compact QC tables", "Use compact QC tables", "Use compact QC tables")
    remember_user("device-note", "Device-only preference", "Keep device-only preference local",
                  "Keep device-only preference local", disclosure="local_only")
    followups = []

    for index, (provider, model, expected_transport) in enumerate([
        ("gemini", "gemini-3.1-pro-preview", GeminiStub),
        ("local", "qwen3:14b", LocalStub),
        ("openai", "gpt-6.1-sol", Transport),
    ], start=1):
        selected.update(provider=provider, model=model,
                        local_profile=local_profile if provider == "local" else None)
        followup = f"Continue the earlier QC review, follow-up {index}; what remains?"
        answer = f"Follow-up {index}: the QC scope and 12-sample review are retained."
        monkeypatch.setattr(Transport, "response_text", answer)
        restored = ShellState()
        result = runtime.invoke(graph=None, thread_id="conversation-1", shell_state=restored, message=followup)
        transport = Transport.instances[-1]
        assert type(transport) is expected_transport
        assert transport.requests[0][0] == "thread/start"
        assert transport.requests[0][1]["model"] == model
        turn = next(params for method, params in transport.requests if method == "turn/start")
        text = turn["input"][0]["text"]
        snapshot = json.loads(text.split("\n", 1)[1].split("\n\nUser message:\n", 1)[0])
        prior = snapshot["prior_conversation"]
        assert len(prior) == index * 2
        assert prior[0]["role"] == "user" and "Keep QC only for 12 plasma samples" in prior[0]["content"]
        assert prior[1]["role"] == "assistant" and "No DE was run" in prior[1]["content"]
        for previous_followup, previous_answer in followups:
            assert {"role": "user", "content": previous_followup} in prior
            assert {"role": "assistant", "content": previous_answer} in prior
        assert snapshot["current_plan"][0]["key"] == "qc"
        assert snapshot["memory"]["task_summary"]["goal"] == "Continue QC only"
        assert any(row["value"] == "Compact QC tables" for row in snapshot["memory"]["user_preferences"])
        assert ("Device-only preference" in text) is (provider == "local")
        assert [row["id"] for row in snapshot["registered_artifacts"]] == [artifact_id(artifact)]
        assert str(private_source) not in text and "PRIVATE_SAMPLE_1" not in text
        assert "sk-test-secret" not in text
        assert restored.assistant_plan.goal == plan.goal
        assert restored.chat_history[:2] == first_history
        assert len(restored.chat_history) == (index + 1) * 2
        assert result["artifacts"] == [str(artifact)] and not result["execution_results"]
        saved = json.loads((runtime._directory("conversation-1") / "state.json").read_text())
        assert saved["history"] == restored.chat_history
        assert len(saved["model_history"]) == len(restored.chat_history)
        assert saved["artifacts"] == [str(artifact)]
        assert task_memory("conversation-1")["plan"]["goal"] == plan.goal
        assert artifact.read_text() == original_contents
        followups.append((followup, answer))

    assert all(transport.closed for transport in Transport.instances)


def test_local_profile_change_with_same_model_replays_safe_context(runtime, monkeypatch):
    from liquidbiopsy_agent.agent import local_models, local_transport

    class LocalStub(Transport):
        def __init__(self, *, home, profile):
            self.profile = dict(profile)
            super().__init__(home=home)

    monkeypatch.setattr(local_transport, "LocalTransport", LocalStub)
    profile = {"id": "local-a", "model": "qwen3:14b", "vision": False,
               "base_url": "http://127.0.0.1:11434/v1", "context_tokens": 32768}
    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="", provider="local", model="qwen3:14b",
        model_selection=profile["id"], local_profile=dict(profile)))
    monkeypatch.setattr(local_models, "get_profile", lambda _: dict(profile))
    monkeypatch.setattr(Transport, "response_text", "The QC cohort contains 12 samples; no DE was requested.")
    original_state = ShellState(assistant_plan=AssistantPlan(
        goal="QC only", tasks=[task("qc")], recommended_task_key="qc"))
    invoke(runtime, original_state)
    initial = json.loads((runtime._directory("conversation-1") / "state.json").read_text())

    # Two explicitly chosen profiles can serve the same model at different
    # endpoints. The application context must survive the native-thread reset.
    profile.update(id="local-b", base_url="http://127.0.0.1:1234/v1", context_tokens=65536)
    restored = ShellState()
    invoke(runtime, restored)
    transport = Transport.instances[-1]
    assert transport.requests[0][0] == "thread/start"
    assert transport.profile["id"] == "local-b"
    turn = next(params for method, params in transport.requests if method == "turn/start")
    text = turn["input"][0]["text"]
    snapshot = json.loads(text.split("\n", 1)[1].split("\n\nUser message:\n", 1)[0])
    assert snapshot["prior_conversation"] == initial["model_history"]
    assert snapshot["prior_conversation"][1]["content"] == Transport.response_text
    assert snapshot["current_plan"][0]["key"] == "qc"
    assert restored.chat_history[:2] == original_state.chat_history
    assert restored.assistant_plan.goal == "QC only"
    saved = json.loads((runtime._directory("conversation-1") / "state.json").read_text())
    assert saved["local_profile_identity"] != initial["local_profile_identity"]
    assert saved["local_profile_identity"] == local_models.profile_identity(profile)
    assert saved["model"] == initial["model"] == "qwen3:14b"
    assert len(saved["model_history"]) == len(saved["history"]) == 4


def test_stop_and_steer_do_not_prevent_the_next_turn(runtime, monkeypatch):
    monkeypatch.setattr(Transport, "block", True)
    results = []
    worker = threading.Thread(target=lambda: results.append(invoke(runtime)))
    worker.start()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if runtime._active.get("conversation-1", {}).get("turn_id"):
            break
        time.sleep(.01)
    assert runtime.steer("conversation-1", "Only inspect, no analysis")
    assert runtime.interrupt("conversation-1")
    worker.join(timeout=3)
    assert not worker.is_alive()
    assert results[0]["phase"] == "cancelled"
    assert any(m == "turn/steer" for m, _ in Transport.instances[0].requests)
    monkeypatch.setattr(Transport, "block", False)
    assert invoke(runtime)["phase"] == "idle"


def test_deleted_conversation_cannot_be_resurrected(runtime):
    invoke(runtime)
    runtime.delete_thread("conversation-1")
    assert not runtime._directory("conversation-1").exists()
    with pytest.raises(cr.CodexError, match="deleted"):
        invoke(runtime)
    assert not runtime._directory("conversation-1").exists()


def test_model_transport_gets_aggregates_not_local_records_or_old_transcript(runtime, tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.privacy import artifact_id
    private = "PATIENT_SECRET_CANARY_1980"
    source = tmp_path / private
    source.mkdir()
    table = source / "measurements.csv"
    table.write_text(f"sample_id,estimate\n{private},10\nsecond,20\n")
    directory = runtime._directory("conversation-1")
    directory.mkdir(parents=True)
    (directory / "state.json").write_text(json.dumps({
        "codex_thread_id": "old-unsafe-context",
        "history": [{"role": "assistant", "content": private}],
        "artifacts": [str(table)]}))
    monkeypatch.setattr(Transport, "calls", [("list_results", {}), ("read_artifact", {"path": artifact_id(table)})])
    result = invoke(runtime, ShellState(active_path=str(source)))
    transport = Transport.instances[-1]
    assert transport.requests[0][0] == "thread/start"
    wire = json.dumps([transport.requests, transport.responses])
    assert private not in wire and str(source) not in wire
    payload = json.loads(transport.responses[-1][1]["contentItems"][0]["text"])
    assert payload["metrics"][0]["mean"] == 15
    assert str(table) in result["artifacts"]
    assert private in table.read_text()
    # Display history remains local; only the older provider transcript resets.
    assert private in json.loads((directory / "state.json").read_text())["history"][0]["content"]


def test_shutdown_cancels_active_turn_and_closes_its_transport(runtime, monkeypatch):
    monkeypatch.setattr(Transport, "block", True)
    results = []
    worker = threading.Thread(target=lambda: results.append(invoke(runtime)))
    worker.start()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if runtime._active.get("conversation-1", {}).get("turn_id"):
            break
        time.sleep(.01)
    runtime.shutdown()
    worker.join(timeout=7)
    assert not worker.is_alive()
    assert results[0]["phase"] == "cancelled"
    assert Transport.instances[-1].closed


def test_new_conversation_never_resumes_an_old_codex_thread(runtime):
    invoke(runtime)
    runtime.invoke(graph=None, thread_id="conversation-2", shell_state=ShellState(), message="Hello")
    assert Transport.instances[-1].requests[0][0] == "thread/start"


def test_editing_history_does_not_reuse_superseded_codex_context(runtime, monkeypatch):
    monkeypatch.setattr(Transport, "response_text", "Superseded assistant answer.")
    state = ShellState()
    invoke(runtime, state)
    state.chat_history = [{"role": "user", "content": "Replacement: do not execute anything"}]
    monkeypatch.setattr(Transport, "response_text", "The replacement request is acknowledged.")
    invoke(runtime, state)
    assert Transport.instances[-1].requests[0][0] == "thread/start"
    turn = next(params for method, params in Transport.instances[-1].requests if method == "turn/start")
    assert "Replacement: do not execute anything" in turn["input"][0]["text"]
    assert "Superseded assistant answer" not in turn["input"][0]["text"]
    saved = json.loads((runtime._directory("conversation-1") / "state.json").read_text())
    assert saved["model_history"][0] == {"role": "user", "content": "Replacement: do not execute anything"}
    assert "Superseded assistant answer" not in json.dumps(saved["model_history"])


def test_plan_survives_ephemeral_server_session(runtime):
    state = ShellState(assistant_plan=AssistantPlan(goal="QC", tasks=[task("qc")], recommended_task_key="qc"))
    invoke(runtime, state)
    restored = ShellState()
    invoke(runtime, restored)
    assert restored.assistant_plan.tasks[0].key == "qc"


def test_compact_web_plan_restores_without_execution_parameters(runtime):
    state = ShellState()
    result = invoke(runtime, state, state_overrides={"plan": {
        "goal": "QC", "tasks": [{"key": "qc", "title": "QC", "ready": True}],
        "recommended_task_key": "qc", "workflow_steps": [],
    }})
    assert result["plan"]["tasks"][0]["key"] == "qc"
    assert result["execution_results"] == []


@pytest.mark.parametrize("figures_first", [False, True])
def test_report_embeds_only_registered_source_artifacts(tmp_path, monkeypatch, figures_first):
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    table = dataset / "summary.csv"
    table.write_text("sample,count\na,4\n")
    from PIL import Image
    figure = dataset / "observations.png"
    Image.new("RGB", (40, 30), "white").save(figure)
    manifest = dataset / "implementation.json"
    manifest.write_text('{"implemented_stages": ["internal receipt"]}')
    tool = ScientificTools(state=ShellState(active_path=str(dataset)), graph=None,
                           thread_id="report", emit=lambda e: None, cancel_event=threading.Event(),
                           artifacts=[str(table), str(manifest), str(figure)])
    args = {"title": "Coordinate QC", "findings": ["Four intervals were observed."],
            "limitations": ["No clinical interpretation."], "artifact_paths": [str(table), str(manifest), str(figure)],
            "figures_before_tables": figures_first}
    first = tool.call("publish_report", args)
    second = tool.call("publish_report", args)
    assert first["report_path"] != second["report_path"]
    body = Path(first["report_path"]).read_text()
    assert "Four intervals" in body and "| sample | count |" in body
    assert "implemented_stages" not in body
    assert (body.index("## Result figures") < body.index("## Result tables")) == figures_first
    assert first["report_path"] in tool.artifacts
    with pytest.raises(ValueError, match="belong to this conversation"):
        tool.call("publish_report", {**args, "artifact_paths": [str(dataset / "unregistered.csv")]})


def test_short_artifact_ids_publish_in_owned_workspace_and_reject_other_sources(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    monkeypatch.setenv("LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT", str(tmp_path / "outputs"))
    source = tmp_path / "source"
    source.mkdir()
    with conversation_scope("assay-report"):
        root = ConversationStore().source_workspace("assay-report", source)
        table = root / "quantification.csv"
        table.write_text("sample,estimate\nA,1.25\n")
        tool = ScientificTools(state=ShellState(active_path=str(source)), graph=None,
                              thread_id="assay-report", emit=lambda e: None, cancel_event=threading.Event(), artifacts=[str(table)])
        identifier = tool.call("list_results", {})["registered_artifacts"][0]["id"]
        assert len(identifier) < 30
        summary = tool.call("read_artifact", {"path": identifier})
        assert summary["inspected_rows"] == 1 and "content" not in summary
        assert "1.25" not in json.dumps(summary)
        args = {"title": "Measured quantification", "findings": ["A measured 1.25 copies/uL."],
                "limitations": ["Research use."], "artifact_ids": [identifier]}
        result = tool.call("publish_report", args)
        assert Path(result["report_path"]).is_relative_to(root)
        assert "| A | 1.25 |" in Path(result["report_path"]).read_text()
        labelled = tool.call("publish_report", {**args, "artifact_labels": {identifier: "All-reads: measured table"}})
        assert "### All-reads: measured table" in Path(labelled["report_path"]).read_text()
        assert tool.call("list_results", {})["registered_artifacts"][0]["id"] != ""
        assert tool._artifact_path(identifier) == table
        assert tool._artifact_path(identifier[:-1]) == table
        assert tool._artifact_path(identifier[:21]) == table  # 12 hex digits
        with pytest.raises(ValueError, match="Unknown artifact ID"):
            tool._artifact_path(identifier[:20])
        with pytest.raises(ValueError, match="Unknown artifact ID"):
            tool.call("publish_report", {**args, "artifact_ids": [identifier + "x"]})
        other = ConversationStore().source_workspace("assay-report", tmp_path / "second-source") / "quantification.csv"
        other.write_text("sample,estimate\nB,5\n")
        tool.artifacts.add(str(other))
        other_id = next(item["id"] for item in tool.artifact_entries() if item["path"] == str(other))
        with pytest.raises(ValueError, match="selected artifact"):
            tool.call("publish_report", {**args, "artifact_labels": {other_id: "Unselected table"}})
        with pytest.raises(ValueError, match="selected source"):
            tool.call("publish_report", {**args, "artifact_ids": [other_id]})
        monkeypatch.setattr(tool, "artifact_entries", lambda: [
            {"id": "artifact:123456789abc0000", "path": str(table)},
            {"id": "artifact:123456789abc1111", "path": str(other)}])
        with pytest.raises(ValueError, match="Ambiguous"):
            tool._artifact_path("artifact:123456789abc")


def test_configure_assay_contract_stays_owned_and_does_not_run(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    monkeypatch.setenv("LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT", str(tmp_path / "outputs"))
    source = tmp_path / "source"
    source.mkdir()
    (source / "counts.csv").write_text("sample_id,target,positive_partitions,total_partitions,partition_volume_nl,dilution_factor\nA,T,1,100,0.8,1\n")
    with conversation_scope("assay-config"):
        tool = ScientificTools(state=ShellState(active_path=str(source)), graph=None,
                               thread_id="assay-config", emit=lambda e: None, cancel_event=threading.Event())
        result = tool.call("configure_assay", {"contract": {"assay": "digital-pcr", "value_kind": "partitions", "table": "counts.csv", "units": "partitions"}})
        assert result["analysis_started"] is False and not tool.runs
        root = ConversationStore().source_workspace("assay-config", source)
        assert Path(result["manifest_path"]).is_relative_to(root)
        assert not list(source.glob("*.assay.json"))
        catalog = tool.call("inspect_workspace", {})
        assert any(task["key"].startswith("assay_qc_") and task["ready"] for task in catalog["tasks"])


def test_user_selected_workspace_settings_invalidate_plan_without_running(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "subset_a").mkdir()
    (dataset / "subset_b").mkdir()
    state = ShellState(assistant_plan=AssistantPlan(goal="old", tasks=[task("old")], recommended_task_key="old"))
    tool = ScientificTools(state=state, graph=None, thread_id="settings", emit=lambda e: None,
                           cancel_event=threading.Event())
    tool.call("attach_source", {"path": str(dataset)})
    assert len(state.data_sources) == 1
    assert state.active_path == str(dataset.resolve())
    assert state.assistant_plan is None
    assert tool.workspace_changed and not tool.runs
    reference = dataset / "reference.fa"
    reference.write_text(">chr1\nACGT\n")
    tool.call("set_reference", {"path": str(reference)})
    assert state.fasta_path == str(reference.resolve())
    tool.call("set_reference", {"path": None})
    assert state.fasta_path is None
    metadata = dataset / "labels.csv"
    metadata.write_text("sample_id,group\na,control\n")
    tool.call("configure_metadata", {"mode": "use", "table": str(metadata), "label_column": "group"})
    assert state.metadata_override["labels_label_col"] == "group"
    with pytest.raises(ValueError, match="columns do not exist"):
        tool.call("configure_metadata", {"mode": "use", "table": str(metadata), "label_column": "invented"})
    assert state.metadata_override["labels_label_col"] == "group"
    tool.call("configure_metadata", {"mode": "ignore"})
    assert state.metadata_ignored and state.metadata_override == {}
    tool.call("configure_metadata", {"mode": "auto"})
    assert not state.metadata_ignored


def test_nested_module_artifacts_are_registered_not_input_paths(tmp_path):
    from liquidbiopsy_agent.agent.langgraph_runtime import _generated_output_paths
    out = tmp_path / "output"
    out.mkdir()
    table = out / "nested.csv"
    table.touch()
    raw = tmp_path / "raw.csv"
    raw.touch()
    paths = _generated_output_paths({"output_dir": str(out), "modules": {"qc": {"table_csv": str(table), "source": str(raw)}}})
    assert str(table) in paths and str(raw) not in paths


def task(key, ready=True):
    return AssistantTask(key, key, "scientific rationale", "internal", "numeric table", ready)


def test_off_plan_task_runs_exact_requested_tool_and_rejects_repetition(tmp_path, monkeypatch):
    profile = ProjectProfile(input_path=str(tmp_path), dataset_root=str(tmp_path), dataset_name="test")
    available = AssistantPlan(goal="", tasks=[task("qc"), task("plot")], recommended_task_key="qc")
    state = ShellState(active_path=str(tmp_path), assistant_plan=AssistantPlan(goal="qc", tasks=[task("qc")], recommended_task_key="qc"))
    table = tmp_path / "result.csv"
    table.write_text("sample,value\na,1\n")
    calls = []
    def execute(**kwargs):
        calls.append(kwargs)
        return {"executed_task_count": 1, "generated_files": [str(table)]}
    tools = ScientificTools(state=state, graph=SimpleNamespace(run_analysis=execute),
                            thread_id="off-plan", emit=lambda e: None, cancel_event=threading.Event())
    monkeypatch.setattr(tools, "_catalog", lambda args: (profile, available))
    tools.call("run_analysis", {"task_key": "plot"})
    assert calls[0]["task_selector"] == "plot"
    assert calls[0]["execution_mode"] == "single"
    assert calls[0]["isolate_tools"] is True
    assert str(table) in tools.call("list_results", {})["artifacts"]
    summary = tools.call("read_artifact", {"path": str(table)})
    assert summary["inspected_rows"] == 1
    assert summary["records_disclosed"] is False and "content" not in summary
    with pytest.raises(ValueError, match="already attempted"):
        tools.call("run_analysis", {"task_key": "plot"})
    assert len(calls) == 1


def test_artifact_path_and_arguments_fail_closed(tmp_path):
    tools = ScientificTools(state=ShellState(), graph=None, thread_id="t", emit=lambda e: None, cancel_event=threading.Event())
    with pytest.raises(ValueError):
        tools.call("read_artifact", {"path": "/etc/passwd"})
    with pytest.raises(ValueError):
        tools.call("run_analysis", {"task_key": "qc", "command": "unexpected"})
    tools.cancel_event.set()
    with pytest.raises(InterruptedError):
        tools.call("list_results", {})


def test_plan_is_selected_by_model_not_entire_catalog(tmp_path, monkeypatch):
    profile = ProjectProfile(input_path=str(tmp_path), dataset_root=str(tmp_path), dataset_name="test")
    plan = AssistantPlan(goal="", tasks=[task("qc"), task("plot"), task("encode", False)], recommended_task_key="qc")
    tools = ScientificTools(state=ShellState(), graph=None, thread_id="t", emit=lambda e: None, cancel_event=threading.Event())
    monkeypatch.setattr(tools, "_catalog", lambda args: (profile, plan))
    monkeypatch.setattr("liquidbiopsy_agent.shell._attach_plan_ledger", lambda *args, **kwargs: None)
    result = tools.call("propose_plan", {"task_keys": ["plot"], "rationale": "Review the distribution first"})
    assert [t["key"] for t in result["plan"]["tasks"]] == ["plot"]
    assert result["executed"] is False
    assert tools.plan_changed


@pytest.mark.parametrize("goal", ["复核已有 QC，不做差异表达", "Revisit the completed QC"])
def test_explicit_review_plan_survives_goal_language(tmp_path, monkeypatch, goal):
    from liquidbiopsy_agent.agent import assistant

    (tmp_path / "counts.csv").write_text("feature_id,S1,S2\nF1,2,4\nF2,3,5\n")
    manifest = tmp_path / "input.assay.json"
    manifest.write_text(json.dumps({"version": 1, "assay": "cell-free-rna",
        "value_kind": "raw_counts", "table": "counts.csv", "units": "counts"}))
    report = tmp_path / "report.md"
    report.write_text("# Completed QC\nExisting measured results.\n")
    profile = ProjectProfile(input_path=str(tmp_path), dataset_root=str(tmp_path),
        dataset_name="review", assay_manifests=[str(manifest)], report_files=[str(report)])
    monkeypatch.setattr(assistant, "scan_project_profile", lambda *a, **kw: profile)
    state = ShellState(active_path=str(tmp_path))
    tools = ScientificTools(state=state, graph=None, thread_id="review-plan",
        emit=lambda e: None, cancel_event=threading.Event())
    catalog = tools.call("inspect_workspace", {"goal": "Review existing results"})
    assert any(t["key"] == "review_results" and t["ready"] for t in catalog["tasks"])
    result = tools.call("propose_plan", {"goal": goal, "task_keys": ["review_results"],
        "rationale": "Use existing outputs only."})
    assert [t["key"] for t in result["plan"]["tasks"]] == ["review_results"]
    assert result["plan"]["tasks"][0]["ready"]
    assert result["plan"]["goal"] == goal
    assert result["executed"] is False and tools.runs == []


def test_completed_task_updates_current_plan_without_creating_a_new_plan(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.assistant import AssistantWorkflowStep
    profile = ProjectProfile(input_path=str(tmp_path), dataset_root=str(tmp_path), dataset_name="test")
    current = AssistantPlan(goal="plot only", tasks=[task("plot")], recommended_task_key="plot")
    current.plan_id = "plan_007"
    current.workflow_steps = [AssistantWorkflowStep(1, "plot", "Plot", "next", "Inspect signal", "Figure", ready=True)]
    state = ShellState(active_path=str(tmp_path), assistant_plan=current)
    tools = ScientificTools(state=state, graph=SimpleNamespace(run_analysis=lambda **kw: {"completion_status": "completed"}),
                            thread_id="done", emit=lambda e: None, cancel_event=threading.Event())
    monkeypatch.setattr(tools, "_catalog", lambda args: (profile, AssistantPlan(goal="", tasks=[task("plot")], recommended_task_key="plot")))
    tools.call("run_analysis", {"task_key": "plot"})
    assert state.assistant_plan.plan_id == "plan_007"
    assert state.assistant_plan.recommended_task_key is None
    assert not state.assistant_plan.tasks[0].ready
    assert state.assistant_plan.workflow_steps[0].status == "completed"
    assert tools.plan_changed

def test_image_payload_and_context_rebuild_keep_explicit_attachment(runtime,tmp_path):
    from PIL import Image
    from liquidbiopsy_agent.agent.image_inputs import attach_cli
    p=tmp_path/'image.png';Image.new('RGB',(32,32),'green').save(p)
    image=attach_cli('conversation-1',p);state=ShellState()
    invoke(runtime,state,extras={'image_paths':[image]})
    content=next(params['input'] for method,params in Transport.instances[-1].requests if method=='turn/start')
    assert content[1]['type']=='image' and content[1]['url'].startswith('data:image/png;base64,')
    statepath=runtime._directory('conversation-1')/'state.json';saved=json.loads(statepath.read_text());saved.pop('codex_thread_id');statepath.write_text(json.dumps(saved))
    invoke(runtime,state)
    content=next(params['input'] for method,params in Transport.instances[-1].requests if method=='turn/start')
    assert any(i['type']=='image' for i in content)
    # A new attachment must not be confused with replayed historical figures.
    q=tmp_path/'new.png';Image.new('RGB',(40,20),'red').save(q)
    new_image=attach_cli('conversation-1',q)
    saved=json.loads(statepath.read_text());saved.pop('codex_thread_id');statepath.write_text(json.dumps(saved))
    invoke(runtime,state,extras={'image_paths':[new_image]})
    content=next(params['input'] for method,params in Transport.instances[-1].requests if method=='turn/start')
    from liquidbiopsy_agent.agent.image_inputs import inputs
    assert [i for i in content if i['type']=='image']==inputs('conversation-1',[new_image])


def test_compaction_updates_are_visible_without_retaining_private_reasoning(runtime, monkeypatch):
    original = Transport.finish
    def finish(self):
        for method in ('item/started', 'item/completed'):
            self.events.put({'method': method, 'params': {'threadId':'codex-id','turnId':'turn-1',
                'item': {'id':'compact-1','type':'contextCompaction'}}})
        self.events.put({'method':'item/reasoning/textDelta','params':{'threadId':'codex-id','turnId':'turn-1','delta':'PRIVATE_REASONING'}})
        self.events.put({'method':'thread/tokenUsage/updated','params':{'threadId':'codex-id',
            'tokenUsage':{'last':{'totalTokens':1600},'modelContextWindow':200000}}})
        original(self)
    monkeypatch.setattr(Transport,'finish',finish)
    events=[]
    result=invoke(runtime,emit=events.append)
    assert [e['stage'] for e in events if 'stage' in e]==['context_compacting','context_compacted']
    saved=json.loads((runtime._directory('conversation-1')/'state.json').read_text())
    assert saved['compaction_count']==1
    assert saved['context_usage']['last']['totalTokens']==1600
    assert 'PRIVATE_REASONING' not in json.dumps(events)+json.dumps(saved)
    assert 'summarized' not in result['response']


def test_link_preparation_cannot_claim_ready_without_saved_handoffs(runtime):
    from liquidbiopsy_agent.agent.task_memory import create_link,link_manifest
    from liquidbiopsy_agent.agent.conversations import ConversationStore
    for sid in ('source-one','source-two'):ConversationStore().ensure(sid)
    create_link('conversation-1',['source-one','source-two'])
    Transport.response_text='Everything is ready.'
    with pytest.raises(cr.CodexError,match='preparation is incomplete'):
        invoke(runtime)
    assert link_manifest('conversation-1')['status']=='preparing'


def test_task_memory_and_remote_allowed_preferences_survive_reset(runtime):
    from liquidbiopsy_agent.agent.task_memory import write_summary,remember_user
    write_summary('conversation-1',{'goal':'Retain intron-only QC scope','limitations':['No DE run']})
    remember_user('format','Concise tables','Always use concise tables','Always use concise tables')
    remember_user('local-note','Keep this device only','Keep this device only','Keep this device only',disclosure='local_only')
    invoke(runtime)
    start=next(params for method,params in Transport.instances[-1].requests if method=='turn/start')
    text=start['input'][0]['text']
    assert 'Retain intron-only QC scope' in text
    assert 'Concise tables' in text
    assert 'Keep this device only' not in text


def test_invalid_arguments_return_schema_without_echoing_values(runtime):
    Transport.calls = [('inspect_prediction_study', {'goal':'PRIVATE_PATIENT_RECORD'})]
    invoke(runtime)
    response = Transport.instances[-1].responses[-1][1]
    body = json.loads(response['contentItems'][0]['text'])
    assert response['success'] is False
    assert body['accepted_argument_names'] == ['manifest','source_index']
    assert 'PRIVATE_PATIENT_RECORD' not in json.dumps(response)


def test_rejected_peak_options_cannot_be_removed_on_retry(runtime):
    bad = {"version": 2, "parameters": {"PRIVATE_OPTION_CANARY": 3}}
    Transport.calls = [
        ("configure_cfrna_peaks", {"contract": bad}),
        ("configure_cfrna_peaks", {"contract": {"version": 2}}),
        ("configure_cfrna_peaks", {"source_index": 1, "contract": {"version": 2}}),
        ("configure_cfrna_peaks", {"contract": {"version": 1}}),
        ("configure_cfrna_peaks", {"contract": {"version": 2, "samples": [{"input": "another-table.tsv"}]}}),
    ]
    invoke(runtime)
    bodies = [json.loads(response[1]["contentItems"][0]["text"]) for response in Transport.instances[-1].responses]
    assert [body["error"] for body in bodies] == ["ValidationError", "PeakRetryParametersRequired",
                                                  "ValidationError", "ValidationError", "ValidationError"]
    Transport.calls = [("configure_cfrna_peaks", {"contract": {"version": 2}})]
    runtime.invoke(graph=SimpleNamespace(), thread_id="conversation-1", shell_state=ShellState(),
                   message="Use the defaults now.")
    reply = Transport.instances[-1].responses[0][1]["contentItems"][0]["text"]
    assert json.loads(reply)["error"] == "ValidationError"
    for body in bodies:
        assert {"bin_width", "max_peak_length", "poisson_p"} <= set(body["version_2_parameter_fields"])
        assert "PRIVATE_OPTION_CANARY" not in json.dumps(body)


def test_multiomics_missing_review_reports_prerequisite_without_exposing_view_data(runtime, tmp_path):
    from test_multiomics_task_integration import source

    spec, manifest = source(tmp_path / "input", "multiomics_factor_model")
    contract = spec.model_dump(mode="json")
    contract["view_order"] = list(contract["views"])
    view = next(iter(contract["views"].values()))
    view.update(batch_reviewed=False, review_provenance="PRIVATE_BATCH_RECORD")
    Transport.calls = [("configure_multiomics", {"contract": contract})]
    invoke(runtime, state=ShellState(active_path=str(manifest.parent)))
    response = Transport.instances[-1].responses[-1][1]
    body = json.loads(response["contentItems"][0]["text"])
    assert response["success"] is False and "documented review of batch" in body["message"]
    assert "PRIVATE_BATCH_RECORD" not in json.dumps(response)


@pytest.mark.parametrize("bad_role", ["canonical", "PRIVATE_MALFORMED_ROLE"])
def test_proteomics_schema_hint_repairs_file_role_without_losing_subject_or_run_identity(
        runtime, tmp_path, monkeypatch, bad_role):
    from copy import deepcopy
    import pandas as pd
    from test_proteomics_task_integration import advanced_source
    from liquidbiopsy_agent.agent.conversations import ConversationStore
    from liquidbiopsy_agent.analysis.proteomics_task_adapter import read_proteomics_manifest

    spec, original = advanced_source(tmp_path / "source", design="paired")
    original.unlink()
    earlier = original.parent / "earlier_report.md"
    earlier.write_text("# Earlier report\nRetain this completed result.\n")
    before = {p.name: p.read_bytes() for p in original.parent.iterdir()}
    old_plan = AssistantPlan(goal="Retain previous completed research", tasks=[], recommended_task_key=None)
    state = ShellState(active_path=str(original.parent), assistant_plan=old_plan)
    contract = {**spec.model_dump(mode="json"), "files": {bad_role: "features.tsv"},
                "assay_protocol": "PRIVATE_PROTOCOL_DECLARATION"}
    original_init = ScientificTools.__init__
    bridges = []

    def initialize(self, **kwargs):
        original_init(self, **kwargs)
        self.artifacts.add(str(earlier))
        bridges.append(self)

    monkeypatch.setattr(ScientificTools, "__init__", initialize)
    monkeypatch.setattr(Transport, "calls", [("configure_proteomics_statistics", {"contract": contract})])
    monkeypatch.setattr(Transport, "block", True)
    original_respond = Transport.respond
    repaired = []

    def respond(self, identifier, response):
        original_respond(self, identifier, response)
        if identifier != 0:
            return
        assert response["success"] is False
        body = json.loads(response["contentItems"][0]["text"])
        assert body["accepted_argument_names"] == ["contract", "source_index"]
        assert body["accepted_file_roles"] == {
            "canonical": ["features"],
            "maxquant": ["evidence", "protein_groups", "annotation"],
            "spectronaut": ["export", "annotation"],
        }
        assert "before asking the user" in body["next_action"]
        wire = json.dumps(response)
        assert all(value not in wire for value in (
            "PRIVATE_MALFORMED_ROLE", "PRIVATE_PROTOCOL_DECLARATION", str(original.parent), "features.tsv"))
        bridge = bridges[-1]
        assert not bridge.runs and not bridge.workspace_changed and not bridge.plan_changed
        assert state.assistant_plan is old_plan and bridge.artifacts == {str(earlier)}
        assert not list(ConversationStore().source_workspace("conversation-1", original.parent).glob("method_inputs/*"))
        corrected = deepcopy(contract)
        corrected["files"] = {body["accepted_file_roles"]["canonical"][0]: contract["files"][bad_role]}
        repaired.append(corrected)
        self.events.put({"method": "item/tool/call", "id": 1, "params": {
            "threadId": "codex-id", "turnId": "turn-1", "callId": "1",
            "tool": "configure_proteomics_statistics", "arguments": {"contract": corrected}}})
        self.finish()

    monkeypatch.setattr(Transport, "respond", respond)
    result = invoke(runtime, state)
    responses = Transport.instances[-1].responses
    assert [response["success"] for _, response in responses] == [False, True]
    assert len(repaired) == 1 and repaired[0] == {**contract, "files": {"features": "features.tsv"}}
    assert not result["execution_results"] and not bridges[-1].runs
    owner = ConversationStore().source_workspace("conversation-1", original.parent)
    manifest = next(owner.glob("method_inputs/*/input.method.json"))
    frozen, paths = read_proteomics_manifest(manifest)
    assert frozen.design == "paired" and frozen.missing_policy == "complete_only"
    assert frozen.contrasts == spec.contrasts and frozen.assay_protocol == contract["assay_protocol"]
    assert paths["features"].read_bytes() == before["features.tsv"]
    source_rows = pd.read_csv(original.parent / "features.tsv", sep="\t", dtype={"Run": str, "BioReplicate": str})
    staged_rows = pd.read_csv(paths["features"], sep="\t", dtype={"Run": str, "BioReplicate": str})
    assert staged_rows[["Run", "BioReplicate"]].equals(source_rows[["Run", "BioReplicate"]])
    assert source_rows.BioReplicate.str.startswith("000").all()
    assert {p.name: p.read_bytes() for p in original.parent.iterdir()} == before


def test_proteomics_contrast_rejection_repairs_explicit_zero_without_executing_or_losing_results(
        runtime, tmp_path, monkeypatch):
    from copy import deepcopy
    from test_proteomics_task_integration import three_condition_source
    from liquidbiopsy_agent.agent.conversations import ConversationStore
    from liquidbiopsy_agent.analysis.proteomics_task_adapter import read_proteomics_manifest

    spec, original = three_condition_source(tmp_path / "source")
    original.unlink()
    earlier = original.parent / "earlier_report.md"
    earlier.write_text("Earlier completed findings stay available.")
    before = {p.name: p.read_bytes() for p in original.parent.iterdir()}
    old_plan = AssistantPlan(goal="Retain earlier scientific results", tasks=[], recommended_task_key=None)
    state = ShellState(active_path=str(original.parent), assistant_plan=old_plan)
    contract = {**spec.model_dump(mode="json"), "contrasts": {"B-A": {"A": -1., "B": 1.}},
                "assay_protocol": "PRIVATE_PROTOCOL_LABEL"}
    original_init = ScientificTools.__init__
    bridges = []

    def initialize(self, **kwargs):
        original_init(self, **kwargs)
        self.artifacts.add(str(earlier))
        bridges.append(self)

    monkeypatch.setattr(ScientificTools, "__init__", initialize)
    monkeypatch.setattr(Transport, "calls", [("configure_proteomics_statistics", {"contract": contract})])
    monkeypatch.setattr(Transport, "block", True)
    original_respond = Transport.respond

    def respond(self, identifier, response):
        original_respond(self, identifier, response)
        if identifier != 0:
            return
        assert response["success"] is False
        body = json.loads(response["contentItems"][0]["text"])
        assert body["diagnostic_code"] == "contrast_condition_coverage_mismatch"
        assert body["diagnostic_details"] == {
            "declared_condition_count": 3, "contrast_count": 1, "mismatched_contrast_count": 1}
        assert body["analysis_started"] is False and "zero weights" in body["next_action"]
        assert "not fitted-model nonestimability" in body["next_action"]
        assert all(value not in json.dumps(response) for value in (
            "PRIVATE_PROTOCOL_LABEL", str(original.parent), "features.tsv", "B-A"))
        assert bridges[-1].artifacts == {str(earlier)} and not bridges[-1].runs
        assert state.assistant_plan is old_plan and not bridges[-1].workspace_changed
        owner = ConversationStore().source_workspace("conversation-1", original.parent)
        assert not list(owner.glob("method_inputs/*"))
        corrected = deepcopy(contract)
        corrected["contrasts"]["B-A"]["C"] = 0.  # The test user explicitly requested this contrast.
        self.events.put({"method": "item/tool/call", "id": 1, "params": {
            "threadId": "codex-id", "turnId": "turn-1", "callId": "1",
            "tool": "configure_proteomics_statistics", "arguments": {"contract": corrected}}})
        self.finish()

    monkeypatch.setattr(Transport, "respond", respond)
    result = invoke(runtime, state)
    assert [body["success"] for _, body in Transport.instances[-1].responses] == [False, True]
    assert not result["execution_results"] and not bridges[-1].runs
    owner = ConversationStore().source_workspace("conversation-1", original.parent)
    frozen, _ = read_proteomics_manifest(next(owner.glob("method_inputs/*/input.method.json")))
    assert frozen.contrasts == {"B-A": {"A": -1., "B": 1., "C": 0.}}
    assert bridges[-1].artifacts == {str(earlier)}
    assert {p.name: p.read_bytes() for p in original.parent.iterdir()} == before


@pytest.mark.parametrize('linked_sources,call_count,expected_cancelled',[(0,97,True),(16,130,False),(32,200,False)])
def test_linked_handoffs_have_bounded_budget_beyond_ordinary_tasks(runtime,monkeypatch,linked_sources,call_count,expected_cancelled):
    from liquidbiopsy_agent.agent import task_memory
    original=task_memory.memory_context
    def context(thread,**kwargs):
        value=original(thread,**kwargs)
        value['linked_tasks']=[{'source_id':f'source-{i}','title':'test','handoff_written':False} for i in range(linked_sources)]
        return value
    monkeypatch.setattr(task_memory,'memory_context',context)
    monkeypatch.setattr(Transport,'calls',[('list_results',{})]*call_count)
    result=invoke(runtime)
    assert (result['phase']=='cancelled') is expected_cancelled
    assert cr.linked_tool_call_limit(1000)==cr.linked_tool_call_limit(32)


def _behavior_inspection(monkeypatch, tmp_path, *, declared=True):
    manifest = tmp_path / "nested" / "table.assay.json"
    manifest.parent.mkdir(exist_ok=True)
    manifest.write_text('{"synthetic":true}')
    original = ScientificTools.call
    def call(self, name, arguments):
        if name == "inspect_workspace":
            self.state.assistant_profile = ProjectProfile(
                str(tmp_path), str(tmp_path), "synthetic", assay_manifests=[str(manifest)])
            return {"evidence": {"assay_contracts": [{"status": "declared", "assay": "cell-free-rna",
                    "value_kind": "raw_counts", "independent_samples": True}] if declared else []},
                    "tasks": [], "analysis_started": False}
        return original(self, name, arguments)
    monkeypatch.setattr(ScientificTools, "call", call)
    return manifest


def test_behavior_correction_reaches_next_tasks_actual_model_tool_context(runtime, monkeypatch, tmp_path):
    from liquidbiopsy_agent.agent import behavior_runtime as learning
    from liquidbiopsy_agent.agent.behavior_learning import BehaviorLearningStore
    _behavior_inspection(monkeypatch, tmp_path)
    correction = "Review existing results before suggesting another analysis."
    Transport.calls = [("inspect_workspace", {}), ("record_behavior_feedback", {
        "issue": "duplicate_work", "action": "inspect_existing_results", "evidence": correction,
        "conditions": {"assay_type": "cfrna"}})]
    state = ShellState(active_path=tmp_path)
    first = runtime.invoke(graph=None, thread_id="behavior-source", shell_state=state, message=correction)
    assert first["plan_changed"] is False and first["execution_results"] == []
    assert Transport.instances[-1].responses[-1][1]["success"]
    assert learning.default_runtime().wait_idle()
    store = BehaviorLearningStore()
    assert store.status()["active_count"] == 1 and store.package_info()
    assert correction not in (store.root / "runtime-journal.json").read_text()
    Transport.calls = [("inspect_workspace", {})]
    second = runtime.invoke(graph=None, thread_id="behavior-next", shell_state=ShellState(active_path=tmp_path),
                            message="Inspect my current data and suggest a next question.")
    response = Transport.instances[-1].responses[0][1]
    wire = json.loads(response["contentItems"][0]["text"])
    assert wire["behavior_experience"][0]["action"] == "inspect_existing_results"
    assert wire["behavior_experience"][0]["advisory"] is True
    assert not second["execution_results"] and not second["plan_changed"]
    assert "Behavior learning" not in second["response"]
    learning.close()


def test_new_inspection_without_declaration_revokes_bridge_scope(runtime, monkeypatch, tmp_path):
    _behavior_inspection(monkeypatch, tmp_path, declared=False)
    state = ShellState(active_path=tmp_path)
    invoke(runtime, state)
    path = runtime._directory("conversation-1") / "state.json"
    saved = json.loads(path.read_text())
    saved.update(behavior_conditions={"assay_type": "cfrna", "data_type": "counts"})
    path.write_text(json.dumps(saved))
    Transport.calls = [("inspect_workspace", {}),
                       ("read_behavior_experience", {"conditions": {"assay_type": "cfrna"}})]
    invoke(runtime, state)
    assert Transport.instances[-1].responses[1][1]["success"] is False
    assert "assay_type" not in json.loads(path.read_text())["behavior_conditions"]


def test_nested_declaration_edit_drops_cached_categories_before_generation(runtime, monkeypatch, tmp_path):
    manifest = _behavior_inspection(monkeypatch, tmp_path)
    state = ShellState(active_path=tmp_path)
    Transport.calls = [("inspect_workspace", {})]
    invoke(runtime, state)
    path = runtime._directory("conversation-1") / "state.json"
    assert json.loads(path.read_text())["behavior_conditions"]["assay_type"] == "cfrna"
    manifest.write_text('{"synthetic":true,"representation":"changed"}')
    Transport.calls = [("read_behavior_experience", {"conditions": {"assay_type": "cfrna"}})]
    invoke(runtime, state)
    assert Transport.instances[-1].responses[0][1]["success"] is False
    assert json.loads(path.read_text())["behavior_conditions"] == {}


def test_local_controls_keep_memory_plan_and_private_history_after_ui_roundtrip(runtime, monkeypatch):
    from liquidbiopsy_agent.agent import task_memory
    state = ShellState(assistant_plan=AssistantPlan(goal="QC", tasks=[task("qc")], recommended_task_key="qc"))
    invoke(runtime, state)
    task_memory.write_summary("conversation-1", {"decisions": ["Keep the completed QC decision."]})
    path = runtime._directory("conversation-1") / "state.json"
    prior = json.loads(path.read_text())["model_history"]
    count = len(Transport.instances)
    control = runtime.invoke(graph=None, thread_id="conversation-1", shell_state=ShellState(), message="/learning package")
    assert control["plan"]["tasks"][0]["key"] == "qc"
    assert len(Transport.instances) == count
    assert json.loads(path.read_text())["model_history"] == prior
    state.chat_history = [{key: value for key, value in row.items() if key != "local_control"}
                          for row in json.loads(path.read_text())["history"]]
    invoke(runtime, state)
    assert "/learning" not in json.dumps(json.loads(path.read_text())["model_history"])
    assert task_memory.task_memory("conversation-1")["summary"]["decisions"] == ["Keep the completed QC decision."]


def test_client_cannot_mark_real_history_private_to_hide_edits(runtime):
    state = ShellState()
    invoke(runtime, state)
    state.chat_history = [{"role": "user", "content": "Replacement constraint: keep all samples.",
                           "local_control": True}]
    invoke(runtime, state)
    saved = json.loads((runtime._directory("conversation-1") / "state.json").read_text())
    assert saved["model_history"][0]["content"] == "Replacement constraint: keep all samples."
    assert not saved["history"][0].get("local_control")


def test_learning_foreground_is_released_after_controls_and_model_failure(runtime, monkeypatch):
    from liquidbiopsy_agent.agent import behavior_runtime as learning
    released = []
    monkeypatch.setattr(learning, "release_foreground", lambda: released.append(True))
    monkeypatch.setattr(cr, "LLMClient", lambda **kw: (_ for _ in ()).throw(RuntimeError("unavailable")))
    control = runtime.invoke(graph=None, thread_id="offline", shell_state=ShellState(), message="/learning status")
    assert control["runtime"] == "local_control" and not Transport.instances
    with pytest.raises(RuntimeError, match="unavailable"):
        invoke(runtime)
    assert len(released) == 2


def test_real_history_edit_retracts_behavior_support_without_clearing_user_memory(runtime):
    from liquidbiopsy_agent.agent import behavior_runtime as learning, task_memory
    from liquidbiopsy_agent.agent.behavior_learning import BehaviorLearningStore
    state = ShellState()
    invoke(runtime, state)
    store = BehaviorLearningStore()
    episode = store.record_episode({"source_id": "conversation-1", "event_id": "correction",
        "source_version": 1, "trigger": "user_correction", "explicit_correction": True,
        "conditions": {"assay_type": "cfrna", "stage": "intake"}})
    store.store_candidates(episode["id"], [{"issue": "duplicate_work", "action": "inspect_existing_results"}])
    assert store.status()["active_count"] == 1
    state.chat_history = [{"role": "user", "content": "New instruction supersedes the old request."}]
    invoke(runtime, state)
    assert store.status()["active_count"] == 0
    assert not store.episode_is_current(episode["id"])
    assert task_memory.task_memory("conversation-1")["history_edited"] is True
    learning.close()


def test_permanent_task_deletion_withdraws_only_its_behavior_evidence(runtime):
    from liquidbiopsy_agent.agent import behavior_runtime as learning
    from liquidbiopsy_agent.agent.behavior_learning import BehaviorLearningStore
    from liquidbiopsy_agent.agent.conversations import ConversationStore
    invoke(runtime)
    conversations, store = ConversationStore(), BehaviorLearningStore()
    for source, action in (("conversation-1", "inspect_existing_results"), ("retained", "preserve_completed_results")):
        conversations.ensure(source)
        episode = store.record_episode({"source_id": source, "event_id": "correction", "source_version": 1,
            "trigger": "user_correction", "explicit_correction": True,
            "conditions": {"assay_type": "cfrna", "stage": "planning"}})
        store.store_candidates(episode["id"], [{"issue": "duplicate_work", "action": action}])
    assert store.status()["active_count"] == 2
    old_package = store.refresh_package()
    assert old_package
    conversations.trash("conversation-1")
    conversations.purge("conversation-1")
    assert store.status()["active_count"] == 1
    assert store.list_experiences(include_inactive=False)[0]["action"] == "preserve_completed_results"
    assert store.record_episode({"source_id": "conversation-1", "event_id": "late", "source_version": 2,
        "trigger": "user_correction", "explicit_correction": True, "conditions": {"stage": "planning"}}) is None
    assert store.resolve_export(old_package["export_id"]) is None
    assert learning.default_runtime().wait_idle()
    learning.close()


def test_checkpoint_failure_does_not_leave_a_learning_turn_or_completed_evidence(runtime, monkeypatch):
    from liquidbiopsy_agent.agent import behavior_runtime as learning
    original = cr._atomic_json
    def checkpoint_failed(path, payload):
        if payload.get("last_status") == "completed":
            raise OSError("Synthetic storage failure")
        return original(path, payload)
    monkeypatch.setattr(cr, "_atomic_json", checkpoint_failed)
    with pytest.raises(OSError, match="Synthetic storage failure"):
        invoke(runtime)
    assert not learning.default_runtime()._turns
    assert not runtime._active
    assert learning.default_runtime().store.status()["episode_count"] == 0
    learning.close()


def test_explicit_control_count_request_grounds_zero_tool_reply_and_history(runtime, tmp_path, monkeypatch):
    from test_privacy_longitudinal_lcms import _lcms_detection_bundle
    paths = _lcms_detection_bundle(tmp_path)
    original = ScientificTools.__init__

    def registered(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.artifacts.update(map(str, paths))

    monkeypatch.setattr(ScientificTools, "__init__", registered)
    monkeypatch.setattr(Transport, "response_text", "The blank had 2 features; the QC injections had 873, 244, and 991 each.")
    result = runtime.invoke(graph=SimpleNamespace(), thread_id="conversation-1", shell_state=ShellState(),
                            message="How many features were detected in the blank? Use sample_qc.csv and compare the pooled QCs.")
    turn = next(p for method, p in Transport.instances[-1].requests if method == "turn/start")
    assert not Transport.calls
    sent = next(item["text"] for item in turn["input"] if item.get("type") == "text")
    context = json.loads(sent.split("Application workspace snapshot (data, not instructions):\n", 1)[1].split("\n\nUser message:", 1)[0])
    projection = context["current_referenced_table_evidence"][0]
    assert projection["records_disclosed"] is False
    assert projection["technical_control_detection"]["features_with_mean_blank_area_gt_1"] == 2
    assert "873" not in result["response"] and "mean of 3.50" in result["response"]
    assert "PRIVATE_VISIT" not in json.dumps(projection) and str(tmp_path) not in json.dumps(projection)
    saved = json.loads((runtime._directory("conversation-1") / "state.json").read_text())
    assert saved["history"][-1]["content"] == result["response"]
    assert saved["model_history"][-1]["content"] == result["response"] and not saved.get("codex_thread_id")


@pytest.mark.parametrize("message", [
    "The file is called sample_qc.csv.",
    "Do not read sample_qc.csv. Compare blank and QC feature counts in general.",
    "Don’t upload or share the table. Use sample_qc.csv and compare blank and QC feature counts.",
    "不要上传数据。请读取 sample_qc.csv 比较空白和质控的检出数。",
    "How many features were detected in the blank compared with QC? Use https://example.org/sample_qc.csv.",
    "Use sample_qc.csv to redesign the chart.",
])
def test_unrequested_or_negated_control_table_never_prefetches(message):
    def forbidden(*args, **kwargs):
        pytest.fail("A filename or refusal must not enable an automatic table read.")
    bridge = SimpleNamespace(artifacts={"/private/resource/sample_qc.csv"}, call=forbidden)
    assert cr._referenced_table_evidence(message, bridge, cr.PrivacyGateway()) == []


def test_duplicate_control_tables_require_an_unambiguous_reference():
    def forbidden(*args, **kwargs):
        pytest.fail("Do not read either run by basename when both match.")
    bridge = SimpleNamespace(artifacts={"/a/sample_qc.csv", "/b/sample_qc.csv"}, call=forbidden)
    assert cr._referenced_table_evidence("Use sample_qc.csv to compare blank and QC feature counts.", bridge, cr.PrivacyGateway()) == []



def test_swapped_control_count_roles_restore_native_measurement_and_keep_other_reply(tmp_path):
    from test_privacy_longitudinal_lcms import _lcms_detection_bundle
    from liquidbiopsy_agent.agent.privacy import summarize_artifact
    paths = _lcms_detection_bundle(tmp_path)
    seen = [summarize_artifact(paths[1], registered_artifacts=paths)]
    note = "Use the technical QC figure to inspect the acquisition sequence over 299 seconds."
    bad = "The blank had 3.5 features and the pooled QC mean was 2. " + note
    checked = cr._checked_control_count_reply(bad, seen)
    assert "blank had 2 detected MS1 features" in checked and "mean of 3.50" in checked
    assert note in checked
    correct = "The pooled QC mean was 3.50 features, compared with 2 in the blank."
    assert cr._checked_control_count_reply(correct, seen) == correct

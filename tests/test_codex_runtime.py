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
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools, tool_specs
from liquidbiopsy_agent.shell import ShellState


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


@pytest.mark.parametrize("model", ["gpt-6-luna", "gpt-6-sol", "gpt-6-astra"])
def test_real_loop_contract_preserves_context_and_omits_progress_from_final(runtime, monkeypatch, model):
    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="sk-test-secret", model=model))
    state = ShellState()
    first = invoke(runtime, state)
    assert first["runtime"] == "codex"
    assert "Inspecting data" not in first["response"]
    assert len(state.chat_history) == 2
    invoke(runtime, state)
    second = Transport.instances[-1]
    assert second.requests[0][0] == "thread/resume"
    assert second.requests[0][1]["threadId"] == "codex-id"
    assert second.requests[0][1]["model"] == model
    assert second.requests[0][1]["dynamicTools"] == tool_specs()
    assert all(t.closed for t in Transport.instances)
    saved = (runtime._directory("conversation-1") / "state.json").read_text()
    assert "sk-test-secret" not in saved
    assert len(json.loads(saved)["history"]) == 4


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


def test_openai_model_upgrade_retains_task_context_and_records_transition(runtime, monkeypatch):
    old_state = ShellState(assistant_plan=AssistantPlan(
        goal="Review cfRNA QC", tasks=[task("qc")], recommended_task_key="qc"))
    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="sk-test-secret", model="gpt-5.6-luna", provider="openai"))
    invoke(runtime, old_state)

    monkeypatch.setattr(cr, "LLMClient", lambda **kw: SimpleNamespace(
        enabled=True, api_key="sk-test-secret", model="gpt-6-luna", provider="openai"))
    restored = ShellState()
    invoke(runtime, restored)

    transport = Transport.instances[-1]
    assert transport.requests[0][0] == "thread/resume"
    assert transport.requests[0][1]["model"] == "gpt-6-luna"
    assert restored.assistant_plan.goal == "Review cfRNA QC"
    saved = json.loads((runtime._directory("conversation-1") / "state.json").read_text())
    assert saved["model"] == "gpt-6-luna" and len(saved["history"]) == 4
    from liquidbiopsy_agent.agent.task_memory import recent_task_events
    transitions = [row for row in recent_task_events("conversation-1") if row["type"] == "model_changed"]
    assert transitions[-1]["payload"] == {
        "previous_provider": "openai", "previous_model": "gpt-5.6-luna",
        "provider": "openai", "model": "gpt-6-luna", "task_context_retained": True,
    }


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


def test_editing_history_does_not_reuse_superseded_codex_context(runtime):
    state = ShellState()
    invoke(runtime, state)
    state.chat_history = [{"role": "user", "content": "Replacement: do not execute anything"}]
    invoke(runtime, state)
    assert Transport.instances[-1].requests[0][0] == "thread/start"
    turn = next(params for method, params in Transport.instances[-1].requests if method == "turn/start")
    assert "Replacement: do not execute anything" in turn["input"][0]["text"]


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

"""Scientific failures remain actionable without forwarding worker traces."""
import hashlib
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from liquidbiopsy_agent.agent.assistant import (
    AssistantPlan, AssistantTask, ProjectProfile, _classify_execution_failure,
    _candidate_recovery_actions,
)
from liquidbiopsy_agent.agent.conversations import ConversationStore
from liquidbiopsy_agent.agent.ledger import PlanLedger
from liquidbiopsy_agent.agent.privacy import PrivacyGateway, execution_failure_diagnostic
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
from liquidbiopsy_agent.shell import ShellState


TASK = "method_lcms_0123456789abcdef"
CANARY = "PRIVATE_PATIENT_APIKEY_AND_SEQUENCE"


def task():
    return AssistantTask(TASK, "LC-MS", "", "", "", True)


@pytest.mark.parametrize("message", [
    "/private/run_1401a403/native_401/table.tsv: backend failed",
    "Processed401 samples and403features before the worker stopped",
    "/private/401/403: scientific backend stopped",
])
def test_digits_inside_paths_and_counts_are_not_authentication(message):
    assert _classify_execution_failure(task(), RuntimeError(message))["category"] == "unknown"


@pytest.mark.parametrize("message", [
    "Gemini API HTTP 401. Request rejected.", "HTTP Error 403: Forbidden",
    "status_code=403", "status: 401", "Authentication failed", "Invalid API key",
])
def test_explicit_authentication_context_remains_authentication(message):
    failure = _classify_execution_failure(task(), RuntimeError(message))
    assert failure["category"] == "auth" and not failure["retryable"]
    assert execution_failure_diagnostic(failure)["code"] == "provider_authentication_failed"


def test_structured_http_status_survives_the_safe_projection():
    error = RuntimeError("The remote request was declined.")
    error.response = SimpleNamespace(status_code=403)
    failure = _classify_execution_failure(task(), error)
    assert failure["category"] == "auth" and failure["http_status"] == 403
    assert execution_failure_diagnostic(failure)["code"] == "provider_authentication_failed"


@pytest.mark.parametrize("message", [
    "Original asari changed the feature schema or sample identities.",
    "Original asari returned duplicate feature/sample column identities.",
    "Original asari returned an inconsistent feature-table row width.",
])
@pytest.mark.parametrize("wrapped", [False, True])
def test_current_asari_structure_rejections_remain_actionable_and_private(message, wrapped):
    if wrapped:
        message = f"/private/{CANARY}/native401a403/output.tsv\nTraceback:\nRuntimeError: {message}"
    failure = _classify_execution_failure(task(), RuntimeError(message))
    assert failure["category"] == "output_integrity" and failure["retryable"] is False
    assert failure["diagnostic_code"] == "lcms_output_structure_mismatch"
    diagnostic = execution_failure_diagnostic(failure)
    assert "row-width" in diagnostic["explanation"]
    assert "not an API-key failure" in diagnostic["explanation"]
    # Reprojected native receipt and later inspection use the same fixed text.
    for name in ("run_analysis", "list_results", "inspect_workspace"):
        output = {"executed_task_count": 0, "failed_task_count": 1, "tasks": [], "evidence": {},
                  "execution_failure_diagnostics": [diagnostic]}
        safe = PrivacyGateway().tool_result(name, output, artifacts=[])
        assert safe["execution_failure_diagnostics"] == [diagnostic]
        assert CANARY not in json.dumps(safe) and "Traceback" not in json.dumps(safe)


def raw_lcms_failure():
    message = (f"/private/{CANARY}/native_401a403/worker.py: processing failed\n"
               "Traceback (most recent call last):\n"
               f"  File '/private/{CANARY}/input.mzML', line403\n"
               "RuntimeError: Original asari changed the sample identity/order.")
    return _classify_execution_failure(task(), RuntimeError(message))


def test_real_worker_failure_is_an_integrity_diagnostic_not_credentials():
    failure = raw_lcms_failure()
    assert failure["category"] == "output_integrity"
    assert failure["diagnostic_code"] == "lcms_sample_identity_mismatch"
    assert failure["retryable"] is False
    assert _candidate_recovery_actions(task=task(), profile=None, failure=failure, goal="LC-MS") == []
    assert CANARY in failure["message"]  # Full detail stays in the local ledger.
    diagnostic = execution_failure_diagnostic(failure)
    assert "not an API-key failure" in diagnostic["explanation"]
    assert CANARY not in json.dumps(diagnostic) and "/private/" not in json.dumps(diagnostic)
    # Earlier receipts with the old broad auth category recover the same
    # narrowly recognised terminal cause without changing their original bytes.
    legacy = {**failure, "category": "auth"}
    legacy.pop("diagnostic_code")
    assert execution_failure_diagnostic(legacy) == diagnostic


@pytest.mark.parametrize("name", ["run_analysis", "list_results", "inspect_workspace"])
def test_safe_cause_is_available_on_execution_and_later_inspection(name):
    failure = raw_lcms_failure()
    output = {"completion_status": "completed_with_skips", "executed_task_count": 0,
              "failed_task_count": 1, "last_result": {"task_key": TASK, "success": False, "failure": failure},
              "execution_failure_diagnostics": [execution_failure_diagnostic(failure)],
              "tasks": [], "evidence": {}}
    safe = PrivacyGateway().tool_result(name, output, artifacts=[])
    assert safe["execution_failure_diagnostics"][0]["code"] == "lcms_sample_identity_mismatch"
    assert CANARY not in json.dumps(safe) and "Traceback" not in json.dumps(safe)
    if name == "run_analysis":
        assert safe["new_scientific_results_available"] is False
        assert safe["executed_task_count"] == 0 and safe["failed_task_count"] == 1


def owned_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("LIQUID_BIOPSY_TASK_STATE_ROOT", str(tmp_path / "state"))
    monkeypatch.setenv("LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT", str(tmp_path / "outputs"))
    monkeypatch.delenv("LIQUID_AGENT_USER_DATA_DIR", raising=False)
    source = tmp_path / "source"
    source.mkdir()
    (source / "input.csv").write_text("feature_id,s1\nf1,1\n")
    store = ConversationStore()
    workspace = store.source_workspace("current", source)
    profile = ProjectProfile(input_path=str(source), dataset_root=str(workspace), dataset_name="bounded")
    plan = AssistantPlan(goal="LC-MS", tasks=[task()], recommended_task_key=TASK)
    calls = []

    def execute(**kwargs):
        calls.append(kwargs)
        return {"completion_status": "completed_with_skips", "executed_task_count": 0,
                "failed_task_count": 1, "last_result": {"task_key": TASK, "success": False,
                                                       "failure": raw_lcms_failure()}, "generated_files": []}

    tools = ScientificTools(state=ShellState(active_path=str(source), assistant_plan=plan),
        graph=SimpleNamespace(run_analysis=execute), thread_id="current", emit=lambda _: None,
        cancel_event=threading.Event())
    monkeypatch.setattr(tools, "_catalog", lambda args: (profile, plan))
    return tools, store, source, workspace, calls


def test_failed_task_receipt_survives_followup_without_rerun_or_foreign_ledger(tmp_path, monkeypatch):
    tools, store, source, workspace, calls = owned_tools(tmp_path, monkeypatch)
    output = tools.call("run_analysis", {"task_key": TASK})
    assert PrivacyGateway().tool_result("run_analysis", output, artifacts=[])["execution_failure_diagnostics"]
    ledger = next((workspace / "assistant/ledger").glob("run_*.json"))
    original_sha = hashlib.sha256(ledger.read_bytes()).hexdigest()
    # Neither an input-side ledger nor another conversation is a result source.
    for foreign in (source, store.source_workspace("other", source)):
        PlanLedger(foreign).write_run(plan_id=None, task_key=TASK, title="private", status="failed",
            summary={"success": False, "failure": {"category": "auth", "message": CANARY}})
    followup = ScientificTools(state=tools.state, graph=None, thread_id="current", emit=lambda _: None,
                              cancel_event=threading.Event())
    local = followup.call("list_results", {})
    safe = PrivacyGateway().tool_result("list_results", local, artifacts=[])
    assert [x["code"] for x in safe["execution_failure_diagnostics"]] == ["lcms_sample_identity_mismatch"]
    assert followup._execution_diagnostics(0) == safe["execution_failure_diagnostics"]
    assert len(calls) == 1 and hashlib.sha256(ledger.read_bytes()).hexdigest() == original_sha
    PlanLedger(workspace).write_run(plan_id=None, task_key=TASK, title="LC-MS", status="completed",
        summary={"task_key": TASK, "success": True}, generated_files=[])
    assert followup.call("list_results", {})["execution_failure_diagnostics"] == []
    assert hashlib.sha256(ledger.read_bytes()).hexdigest() == original_sha


@pytest.mark.parametrize("defect", ["symlink", "oversized", "malformed", "foreign_owner"])
def test_untrusted_or_unbounded_receipt_is_not_a_failure_source(tmp_path, monkeypatch, defect):
    tools, _, _, workspace, _ = owned_tools(tmp_path, monkeypatch)
    tools.call("run_analysis", {"task_key": TASK})
    ledger = next((workspace / "assistant/ledger").glob("run_*.json"))
    if defect == "symlink":
        foreign = tmp_path / "foreign.json"
        ledger.rename(foreign)
        ledger.symlink_to(foreign)
    elif defect == "oversized":
        ledger.write_text(" " * 256001)
    elif defect == "malformed":
        ledger.write_text("{broken}")
    else:
        owned = workspace.parents[2]
        (owned / ".owner.json").write_text(json.dumps({"id": "other"}))
    assert tools.call("list_results", {})["execution_failure_diagnostics"] == []


def test_unrecognised_failure_text_and_codes_never_become_remote_messages():
    failure = {"category": CANARY, "diagnostic_code": CANARY, "message": CANARY,
               "task_key": CANARY, "exception_type": CANARY}
    diagnostic = execution_failure_diagnostic(failure)
    assert diagnostic["code"] == "scientific_execution_failed"
    assert "task_key" not in diagnostic and CANARY not in json.dumps(diagnostic)


def test_latest_receipt_uses_numeric_order_after_run999(tmp_path, monkeypatch):
    tools, _, _, workspace, _ = owned_tools(tmp_path, monkeypatch)
    tools.call("run_analysis", {"task_key": TASK})
    ledger = next((workspace / "assistant/ledger").glob("run_*.json"))
    ledger.rename(ledger.with_name("run_999.json"))
    assert tools.call("list_results", {})["execution_failure_diagnostics"]
    PlanLedger(workspace).write_run(plan_id=None, task_key=TASK, title="LC-MS", status="completed",
        summary={"task_key": TASK, "success": True}, generated_files=[])
    assert (workspace / "assistant/ledger/run_1000.json").is_file()
    assert tools.call("list_results", {})["execution_failure_diagnostics"] == []

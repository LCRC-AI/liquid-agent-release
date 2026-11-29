"""Unsupported method diagnostics never acquire executable product task keys."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import threading
from types import SimpleNamespace

import pytest

from liquidbiopsy_agent.agent.assistant import (
    AssistantPlan, AssistantTask, ProjectProfile, build_liquid_biopsy_data_state,
    execute_assistant_task, plan_assistant_tasks, scan_project_profile,
)
from liquidbiopsy_agent.agent.conversations import conversation_scope
from liquidbiopsy_agent.agent.privacy import PrivacyGateway, workspace_summary
from liquidbiopsy_agent.agent.scientific_tools import Inspect, Run, ScientificTools
from liquidbiopsy_agent.shell import ShellState


CANARY = "PRIVATE_SAMPLE_00819"


def controller(source, graph=None):
    return ScientificTools(state=ShellState(active_path=str(source)), graph=graph,
        thread_id="capability-closure", emit=lambda _: None, cancel_event=threading.Event())


def histogram(source):
    source.mkdir()
    table = source / "histogram.tsv"
    table.write_text("length_bp\tvalue\n" + "".join(
        f"{x}\t{100 / (1 + (x - 90)**2 / 9):.12f}\n" for x in range(80, 101)))
    return dict(method_id="cfdna_size_deconvolution", table=table.name,
        molecular_material="cfDNA", representation="molecular_fragment_length_histogram",
        units="bp", value_kind="frequency", bin_width_bp=1,
        source_kind="synthetic_fixture", centers_bp=[90], max_nfev=100)


@pytest.mark.parametrize("body,code", [
    ({"method_id": "unsupported_" + CANARY}, "unsupported_execution_route"),
    ({"method_id": "cfrna_peak_cnn", "sample_id": CANARY}, "unreleased_cnn_execution"),
    ({"method_id": "cfdna_size_deconvolution", "table": CANARY}, "input_or_resource_validation_required"),
])
def test_actual_invalid_manifests_are_local_diagnostics_not_plannable_tasks(tmp_path, body, code):
    source = tmp_path / CANARY
    source.mkdir()
    manifest = source / (CANARY + ".method.json")
    manifest.write_text(json.dumps(body))
    before = manifest.read_bytes()
    with conversation_scope("capability-closure"):
        tool = controller(source)
        output = tool.call("inspect_workspace", {"goal": "Inspect this method; do not execute."})
        assert not any(t["key"].startswith("method_invalid_") for t in output["tasks"])
        diagnostic = next(c for c in output["evidence"]["scientific_method_contracts"] if c["status"] == "invalid")
        assert "task_key" not in diagnostic
        assert diagnostic["diagnostic_code"] == code and diagnostic["execution_ready"] is False
        assert diagnostic["manifest"] == str(manifest) and diagnostic["error"]
        safe = PrivacyGateway().tool_result("inspect_workspace", output, artifacts=[])
        reviewed = safe["evidence"]["scientific_method_diagnostics"][0]
        assert reviewed["diagnostic_code"] == code and "task_key" not in reviewed
        if code == "unreleased_cnn_execution":
            assert "cannot enable it" in reviewed["explanation"] and "implementation" in reviewed["explanation"]
        assert all(value not in json.dumps(safe) for value in (CANARY, str(source), str(manifest)))
        invalid_key = "method_invalid_" + hashlib.sha256(str(manifest).encode()).hexdigest()[:16]
        with pytest.raises(ValueError, match="available catalog"):
            tool.call("propose_plan", {"task_keys": [invalid_key], "rationale": "Inspect this unavailable route."})
        assert not tool.runs and manifest.read_bytes() == before


def test_corrected_input_reappears_as_real_blocked_method_and_prerequisite_plan_is_retained(tmp_path, monkeypatch):
    from liquidbiopsy_agent.analysis import cfdna_size_deconvolution as size
    source = tmp_path / "source"
    payload = histogram(source)
    manifest = source / "size.method.json"
    manifest.write_text(json.dumps({**payload, "units": CANARY}))
    monkeypatch.setattr(size, "find_spec", lambda _: None)
    calls = []
    with conversation_scope("capability-closure"):
        tool = controller(source, SimpleNamespace(run_analysis=lambda **kw: calls.append(kw)))
        invalid = tool.call("inspect_workspace", {})
        assert invalid["evidence"]["scientific_method_contracts"][0]["status"] == "invalid"
        manifest.write_text(json.dumps(payload))
        output = tool.call("inspect_workspace", {})
        task = next(t for t in output["tasks"] if t["key"].startswith("method_size_"))
        assert task["ready"] is False and task["missing_inputs"]
        assert output["evidence"]["scientific_method_contracts"][0]["status"] == "declared"
        assert not workspace_summary(output["evidence"]).get("scientific_method_diagnostics")
        plan = tool.call("propose_plan", {"task_keys": [task["key"]], "rationale": "Review the missing dependency before execution."})
        assert plan["plan"]["workflow_steps"][0]["status"] == "blocked"
        for rerun in (False, True):
            with pytest.raises(ValueError, match="rerun cannot bypass"):
                tool.call("run_analysis", {"task_key": task["key"], "rerun": rerun})
        assert not calls and not tool.runs and not tool._executed
        assert manifest.read_text() == json.dumps(payload)


def test_explicit_completed_rerun_rescans_real_readiness_and_preserves_previous_output(tmp_path):
    source = tmp_path / "source"
    payload = histogram(source)
    calls = []
    def run(**kw):
        calls.append(kw)
        return {"completion_status": "completed", "executed_task_count": 1, "generated_files": []}
    with conversation_scope("capability-closure"):
        tool = controller(source, SimpleNamespace(run_analysis=run))
        tool.call("configure_size_deconvolution", {"contract": payload})
        profile, available = tool._catalog(Inspect())
        task = next(t for t in available.tasks if t.key.startswith("method_size_"))
        assert task.ready
        result = execute_assistant_task(task, profile=profile)
        old_root = Path(result["output_dir"])
        old_files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in old_root.iterdir() if p.is_file()}
        ordinary_profile, ordinary = tool._catalog(Inspect())
        completed = next(t for t in ordinary.tasks if t.key == task.key)
        assert completed.ready is False and not completed.missing_inputs
        _, rerun_catalog = tool._catalog(Run(task_key=task.key, rerun=True))
        fresh = next(t for t in rerun_catalog.tasks if t.key == task.key)
        assert fresh.ready and fresh.parameters["output_dir"] != str(old_root)
        tool.call("run_analysis", {"task_key": task.key, "rerun": True})
        assert len(calls) == 1 and calls[0]["task_selector"] == task.key
        assert old_files == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in old_root.iterdir() if p.is_file()}
        assert all(p.is_file() for p in old_root.iterdir())


def test_tool_boundary_rejects_invalid_key_even_from_stale_catalog(tmp_path, monkeypatch):
    profile = ProjectProfile(input_path=str(tmp_path), dataset_root=str(tmp_path), dataset_name="fixture")
    invalid = AssistantTask("method_invalid_cnn_0123456789abcdef", "Unreleased CNN", "Unavailable", "", "", True)
    plan = AssistantPlan(goal="", tasks=[invalid], recommended_task_key=None)
    tool = controller(tmp_path)
    monkeypatch.setattr(tool, "_catalog", lambda _: (profile, plan))
    with pytest.raises(ValueError, match="available catalog"):
        tool.call("propose_plan", {"task_keys": [invalid.key], "rationale": "Inspect a stale unavailable route."})
    with pytest.raises(ValueError, match="Task not runnable"):
        tool.call("run_analysis", {"task_key": invalid.key, "rerun": True})
    assert not tool.runs and not tool._executed


@pytest.mark.parametrize("changes", [
    {"schema": CANARY}, {"diagnostic_code": CANARY}, {"execution_ready": True},
    {"status": "declared"}, {"task_key": "method_invalid_0123456789abcdef"},
])
def test_privacy_rejects_noncanonical_diagnostics_and_never_exports_raw_errors(changes):
    row = dict(schema="scientific_method_diagnostic.v1", status="invalid", execution_ready=False,
        diagnostic_code="input_or_resource_validation_required", method_id="cfdna_size_deconvolution",
        error=CANARY, manifest="/Users/private/" + CANARY, missing_inputs=[CANARY])
    safe = workspace_summary({"scientific_method_contracts": [{**row, **changes}]})
    assert "scientific_method_diagnostics" not in safe
    assert CANARY not in json.dumps(safe)


def test_privacy_unknown_method_identifier_is_not_exported_as_capability_metadata():
    row = dict(schema="scientific_method_diagnostic.v1", status="invalid", execution_ready=False,
        diagnostic_code="unsupported_execution_route", method_id=CANARY, error=CANARY)
    safe = workspace_summary({"scientific_method_contracts": [row]})
    assert "method_id" not in safe["scientific_method_diagnostics"][0]
    assert CANARY not in json.dumps(safe)

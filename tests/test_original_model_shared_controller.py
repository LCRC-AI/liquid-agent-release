"""Owned host-scope routing engineering; fixture workers are not model oracles."""
import json
from pathlib import Path
import subprocess
import sys
import threading

import pytest
from test_exai_task_integration import fixture as exai_fixture, capability, mock_worker
from test_genellm_task_integration import lifecycle as genellm_lifecycle, _spec


def controller(source, thread):
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.shell import ShellState
    return ScientificTools(state=ShellState(active_path=str(source)), graph=None,
        thread_id=thread, emit=lambda _: None, cancel_event=threading.Event())


@pytest.mark.parametrize("method", ["exai", "genellm"])
def test_original_routes_require_current_host_scope_and_own_history(tmp_path, monkeypatch, method,
        request):
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task, _workflow_completion_status
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway, summarize_artifact
    from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
    from liquidbiopsy_agent.analysis.method_dispatch import method_completion_valid
    if method == "exai":
        exai_fixture = request.getfixturevalue("exai_fixture")
        from liquidbiopsy_agent.analysis import exai_task_adapter as adapter, cfrna_exai as core
        manifest, config, code = exai_fixture
        source = manifest.parent
        for path in source.glob("*.method.json"): path.unlink()
        monkeypatch.setattr(core, "run_cfrna_exai", mock_worker)
        tool_name = "configure_exai_representation"
    else:
        genellm_lifecycle = request.getfixturevalue("genellm_lifecycle")
        source, curated, _, _ = genellm_lifecycle
        config = _spec().model_dump(mode="json")
        tool_name = "configure_genellm_representation"
    thread = method + "-shared-owner"
    before = {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}
    with conversation_scope(thread):
        tool = controller(source, thread)
        owner = ConversationStore().source_workspace(thread, source)
        if method == "exai":
            _, registry = capability(tmp_path, monkeypatch, exai_fixture, owner)
            monkeypatch.setenv("LIQUID_AGENT_EXAI_SOURCE_ROOT", str(code.resolve()))
            monkeypatch.setenv("LIQUID_AGENT_EXAI_RESOURCE_ROOT", str(source.resolve()))
        else:
            registry = Path(__import__("os").environ["LIQUID_AGENT_REVIEWED_RESOURCE_GRANTS"])
            monkeypatch.setenv("LIQUID_AGENT_GENELLM_RESOURCE_ROOT", str(curated.resolve()))
        receipt = tool.call(tool_name, {"contract": config})
        assert receipt["analysis_started"] is False and not tool.runs
        safe = PrivacyGateway().tool_result(tool_name, receipt, artifacts=[])
        assert safe["configuration_updated"] and str(owner) not in json.dumps(safe)
        profile = scan_project_profile(source)
        task = next(t for t in plan_assistant_tasks(profile, goal="Inspect the explicitly qualified original reference representation.").tasks
            if t.ready and t.key.startswith("method_"+method+"_"))
        assert set(task.parameters) == {"manifest_path", "output_dir"}
        result = execute_assistant_task(task, profile=profile)
        assert verify_task_outputs(task.key, result)["status"] == "pass"
        marker = Path(result["output_dir"]) / "method_completion.json"
        assert method_completion_valid(marker, task.key, owner)
        assert _workflow_completion_status(scan_project_profile(source), task.key) == "complete"
        exported = summarize_artifact(Path(result["output_dir"])/"summary.json")["summary"]
        assert exported["method_id"] == "cfrna_"+method
        assert not any(v in json.dumps(exported) for v in ("Sample1", "patient_private", "draw_private", "aliquot_private", str(owner)))
        registry.unlink()
        assert not method_completion_valid(marker, task.key, owner)
        with pytest.raises(PermissionError): execute_assistant_task(task, profile=profile)
        tool.finalizing = True
        with pytest.raises(ValueError, match="finished"): tool.call(tool_name, {"contract": config})
    with conversation_scope("other-"+thread):
        assert not scan_project_profile(source).scientific_method_completion_files
    assert before == {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}


@pytest.mark.parametrize("command", ["exai-reference", "genellm-research", "genellm-cfrna"])
def test_original_cli_never_grants_scope_from_a_raw_contract(tmp_path, command):
    source = tmp_path/"source"; source.mkdir()
    manifest = source/"input.method.json"; manifest.write_text('{}')
    output = tmp_path/"output"
    result = subprocess.run([sys.executable,"-B","-m","liquidbiopsy_agent.cli",command,str(manifest),"--output",str(output)],
        text=True, capture_output=True, timeout=30)
    assert result.returncode == 1 and "controller-owned" in result.stderr
    assert not output.exists() and manifest.read_text() == '{}'

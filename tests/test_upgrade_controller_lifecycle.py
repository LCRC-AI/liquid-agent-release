"""Actual existing controller lifecycle for new owned D6/D9 routes."""
import json
from pathlib import Path
import subprocess
import sys
import threading
import pytest


def setup_route(tmp_path, route):
    if route == "cna":
        from test_cna_monitoring_task_integration import configuration
        source, config = configuration(tmp_path)
        return source, config, "configure_cna_monitoring", "method_cna_", "cna-monitoring"
    if route == "ddpcr":
        from test_ddpcr_task_integration import source
        config = source(tmp_path / "source")
        return tmp_path / "source", config, "configure_ddpcr_clustering", "method_ddpcr_", "ddpcr-clustering"
    from test_fragmentation_origin_task_integration import source
    config, manifest = source(tmp_path)
    return manifest.parent, config, "configure_fragmentation_origin", "method_origin_", "fragmentation-origin"


@pytest.mark.parametrize("route", ["ddpcr", "origin", "cna"])
def test_typed_tools_actual_executor_artifacts_and_separate_owner_history(tmp_path, route):
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task, _workflow_completion_status
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway, summarize_artifact
    from liquidbiopsy_agent.shell import ShellState
    source, config, configure, prefix, _ = setup_route(tmp_path, route)
    # Remove the scientific fixture's source manifest: user-provided raw input
    # cannot double as another controller-owned task/history contract.
    for path in source.glob("*.method.json"):
        path.unlink()
    before = {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}
    thread = "upgrade-" + route + "-owner"
    with conversation_scope(thread):
        tool = ScientificTools(state=ShellState(active_path=str(source)), graph=None, thread_id=thread,
            emit=lambda _: None, cancel_event=threading.Event())
        receipt = tool.call(configure, {"contract": config.model_dump(mode="json")})
        owner = ConversationStore().source_workspace(thread, source)
        assert Path(receipt["manifest_path"]).is_relative_to(owner) and not tool.runs
        assert not tool.state.assistant_plan
        safe = PrivacyGateway().tool_result(configure, receipt, artifacts=[])
        assert safe["configuration_updated"] is True and str(owner) not in json.dumps(safe)
        profile = scan_project_profile(source)
        task = next(t for t in plan_assistant_tasks(profile, goal="Inspect the explicit declared experimental scientific method.").tasks if t.key.startswith(prefix))
        result = execute_assistant_task(task, profile=profile, cancel_event=threading.Event())
        assert verify_task_outputs(task.key, result)["status"] == "pass"
        assert _workflow_completion_status(scan_project_profile(source), task.key) == "complete"
        summary = summarize_artifact(Path(result["output_dir"]) / "summary.json")["summary"]
        assert summary["validation_level"] == "V1"
        assert not any(identity in json.dumps(summary) for identity in ("S0", "W0", "synthetic-run"))
        if route == "ddpcr":
            assert summary["human_review_completed"] is False
            assert not (Path(result["output_dir"]) / "reviewed_partitions.csv").exists()
        tool.finalizing = True
        with pytest.raises(ValueError, match="finished"):
            tool.call(configure, {"contract": config.model_dump(mode="json")})
    with conversation_scope("different-" + thread):
        assert not scan_project_profile(source).scientific_method_completion_files
    assert before == {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}


@pytest.mark.parametrize("route", ["ddpcr", "origin", "cna"])
def test_actual_cli_stages_raw_contract_without_modifying_source(tmp_path, route):
    source, config, _, _, command = setup_route(tmp_path, route)
    manifest = source / "cli.method.json"
    manifest.write_text(config.model_dump_json(indent=2))
    before = {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}
    output = tmp_path / "cli-result"
    result = subprocess.run([sys.executable, "-B", "-m", "liquidbiopsy_agent.cli", command, str(manifest),
        "--output", str(output)], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert Path(payload["owned_input_manifest"]).is_relative_to(tmp_path / ".liquid-agent-method-inputs")
    assert (output / ".complete.json").is_file()
    assert before == {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}
    repeated = subprocess.run([sys.executable, "-B", "-m", "liquidbiopsy_agent.cli", command, str(manifest),
        "--output", str(output)], capture_output=True, text=True, timeout=30)
    assert repeated.returncode == 1 and "new output" in repeated.stderr


def test_review_cli_cannot_accept_automatic_counts_without_operator_confirmation(tmp_path):
    output = tmp_path / "result"
    result = subprocess.run([sys.executable, "-B", "-m", "liquidbiopsy_agent.cli", "ddpcr-review",
        str(tmp_path / "classification.json"), str(tmp_path / "review.json"), "--output", str(output)],
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 1 and "Actual human review confirmation" in result.stderr
    assert not output.exists()


@pytest.mark.parametrize("route", ["ddpcr", "origin"])
def test_shared_cache_requires_frozen_inputs_and_every_sample_plot(tmp_path, route):
    from liquidbiopsy_agent.analysis.method_dispatch import method_task_specs, write_method_completion, method_completion_valid
    from liquidbiopsy_agent.analysis.ddpcr_task_adapter import stage_ddpcr_contract, run_ddpcr_task, ddpcr_completion_valid
    from liquidbiopsy_agent.analysis.fragmentation_origin_task_adapter import stage_origin_contract, run_origin_task, origin_completion_valid
    source, config, _, _, _ = setup_route(tmp_path, route)
    stage, run, check = (stage_ddpcr_contract, run_ddpcr_task, ddpcr_completion_valid) if route == "ddpcr" else (stage_origin_contract, run_origin_task, origin_completion_valid)
    owner = tmp_path / "owner"
    manifest = Path(stage(source, owner, config)["manifest_path"])
    task = method_task_specs(manifest, owner)[0]
    result = run(**task["parameters"])
    write_method_completion(task["key"], result, manifest_path=manifest, workspace=owner)
    root = Path(result["output_dir"]); marker = root / ".complete.json"; sidecar = root / "method_completion.json"
    assert method_completion_valid(sidecar, task["key"], owner) and check(marker, manifest, owner)
    original_marker, original_sidecar = marker.read_bytes(), sidecar.read_bytes()
    body = json.loads(original_sidecar); body["task_key"] = "method_foreign_" + task["key"].rsplit("_", 1)[1]
    sidecar.write_text(json.dumps(body))
    assert not check(marker, manifest, owner)
    sidecar.write_bytes(original_sidecar)
    plot = next(root.glob("*.png")); image = plot.read_bytes(); plot.unlink()
    native = json.loads(original_marker); del native["artifact_sha256"][plot.name]; marker.write_text(json.dumps(native))
    shared = json.loads(original_sidecar); shared["files"] = [r for r in shared["files"] if r["name"] != plot.name]; sidecar.write_text(json.dumps(shared))
    assert not method_completion_valid(sidecar, task["key"], owner)
    plot.write_bytes(image); marker.write_bytes(original_marker); sidecar.write_bytes(original_sidecar)
    assert method_completion_valid(sidecar, task["key"], owner)
    # A consistent artifact receipt cannot override changed frozen source bytes.
    input_file = next(p for p in manifest.parent.iterdir() if p.suffix in {".csv", ".bed"})
    input_file.write_bytes(input_file.read_bytes() + b"\n")
    assert not method_completion_valid(sidecar, task["key"], owner)


def test_fragle_shared_host_scope_is_separate_and_revocable(tmp_path, monkeypatch):
    from test_fragment_length_tumor_fraction import fixture_manifest
    from test_fragle_task_integration import host_capability
    from liquidbiopsy_agent.analysis import fragle_task_adapter as adapter, fragment_length_tumor_fraction as core
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway, summarize_artifact
    from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
    from liquidbiopsy_agent.analysis.method_dispatch import method_completion_valid
    from liquidbiopsy_agent.shell import ShellState
    manifest, payload, paths = fixture_manifest(tmp_path, monkeypatch)
    source = manifest.parent
    monkeypatch.setattr(adapter, "read_inert", core.read_inert)
    for path in source.glob("*.method.json"): path.unlink()
    before = {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}
    with conversation_scope("fragle-owner"):
        tool = ScientificTools(state=ShellState(active_path=str(source)), graph=None, thread_id="fragle-owner", emit=lambda _: None, cancel_event=threading.Event())
        with pytest.raises(PermissionError, match="trusted host grant"):
            tool.call("configure_fragment_length_tf", {"contract": payload})
        owner = ConversationStore().source_workspace("fragle-owner", source)
        cap, registry = host_capability(tmp_path, monkeypatch, manifest, payload, owner)
        monkeypatch.setenv("LIQUID_AGENT_FRAGLE_RESOURCE_ROOT", str(source.resolve()))
        receipt = tool.call("configure_fragment_length_tf", {"contract": payload})
        assert receipt["analysis_started"] is False and not tool.runs
        assert "trusted" not in json.dumps(PrivacyGateway().tool_result("configure_fragment_length_tf", receipt, artifacts=[]))
        profile = scan_project_profile(source)
        task = next(t for t in plan_assistant_tasks(profile, goal="Inspect the explicit qualified research method.").tasks if t.key.startswith("method_fragle_") and t.ready)
        assert set(task.parameters) == {"manifest_path", "output_dir"}
        result = execute_assistant_task(task, profile=profile)
        assert verify_task_outputs(task.key, result)["status"] == "pass"
        complete = Path(result["output_dir"]) / "method_completion.json"
        assert method_completion_valid(complete, task.key, owner)
        summary = summarize_artifact(Path(result["output_dir"]) / "summary.json")["summary"]
        assert "point_estimates_available" in summary and "sample_id" not in summary
        # Revocation is checked again by the host resolver during cache and run.
        registry.unlink()
        assert not method_completion_valid(complete, task.key, owner)
        with pytest.raises(PermissionError, match="trusted host grant"):
            execute_assistant_task(task, profile=profile)
        tool.finalizing = True
        with pytest.raises(ValueError, match="finished"):
            tool.call("configure_fragment_length_tf", {"contract": payload})
    assert before == {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}


@pytest.mark.parametrize("route", ["ddpcr", "origin"])
@pytest.mark.parametrize("fallback", [False, True])
def test_native_scientific_publish_never_replaces_an_empty_competing_result(tmp_path, monkeypatch, route, fallback):
    from liquidbiopsy_agent.analysis import publication
    from liquidbiopsy_agent.analysis.ddpcr_task_adapter import stage_ddpcr_contract
    from liquidbiopsy_agent.analysis.fragmentation_origin_task_adapter import stage_origin_contract
    from liquidbiopsy_agent.analysis.ddpcr_clustering import run_ddpcr_clustering
    from liquidbiopsy_agent.analysis.fragmentation_cell_origin import run_fragmentation_cell_origin
    source, spec, _, _, _ = setup_route(tmp_path, route)
    stage, run, step = (stage_ddpcr_contract, run_ddpcr_clustering, "droplet_publish") if route == "ddpcr" else (stage_origin_contract, run_fragmentation_cell_origin, "origin_publish")
    manifest = Path(stage(source, tmp_path / "owner", spec)["manifest_path"])
    output = tmp_path / "competing-result"
    if fallback:
        monkeypatch.setattr(publication, "_exclusive_rename", lambda *_: False)
    def compete(event):
        if event.get("stage") == step:
            output.mkdir()
    with pytest.raises(FileExistsError):
        run(manifest.parent / "native.input.json", output, progress_callback=compete)
    assert output.is_dir() and list(output.iterdir()) == []
    assert not list(tmp_path.glob(".competing-result*"))

"""Scientific LC-MS task ownership and completion, beyond adapter fixtures."""
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
from threading import Event

import pytest

from test_lcms_feature_extraction import manifest
from liquidbiopsy_agent.analysis.lcms_feature_extraction import read_manifest
from liquidbiopsy_agent.analysis.lcms_task_adapter import LCMSConfiguration, stage_lcms_contract, lcms_task_specs
from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion, method_task_specs


def test_generated_appledouble_cleanup_is_bounded_and_preserves_pickles(tmp_path):
    from liquidbiopsy_agent.analysis.lcms_feature_extraction import _prepare_asari_pickle_cleanup
    native = tmp_path / "native"; native.mkdir()
    temporary = native / "pickle"; temporary.mkdir()
    main = temporary / "Bio.pickle"; main.write_bytes(b"original generated mass tracks")
    metadata = temporary / "._Bio.pickle"; metadata.write_bytes(b"\x00\x05\x16\x07" + b"metadata")
    assert _prepare_asari_pickle_cleanup({"tmp_pickle_dir": str(temporary)}, native) == 1
    assert main.read_bytes() == b"original generated mass tracks" and not metadata.exists()
    metadata.write_bytes(b"not AppleDouble")
    with pytest.raises(ValueError, match="not AppleDouble"):
        _prepare_asari_pickle_cleanup({"tmp_pickle_dir": str(temporary)}, native)
    assert metadata.exists() and main.exists()
    external = tmp_path / "source"; external.mkdir()
    with pytest.raises(ValueError, match="escapes"):
        _prepare_asari_pickle_cleanup({"tmp_pickle_dir": str(external)}, native)


@pytest.mark.parametrize("pool", [None, "different_pool"])
def test_qc_pool_identity_cannot_be_unknown_or_mixed(tmp_path, pool):
    path = manifest(tmp_path / "inputs", full=True)
    payload = json.loads(path.read_text())
    payload["runs"][2]["qc_pool_id"] = pool
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="pool"):
        read_manifest(path)


def test_lcms_runtime_gate_does_not_turn_guidance_or_missing_asari_into_execution(tmp_path, monkeypatch):
    path = manifest(tmp_path / "inputs")
    monkeypatch.setattr("liquidbiopsy_agent.analysis.lcms_task_adapter.version", lambda _: "1.18.4")
    task = lcms_task_specs(path, tmp_path / "workspace")[0]
    assert not task["ready"] and "asari-metabolomics==1.18.5" in str(task["missing_inputs"])
    assert not (tmp_path / "workspace").exists()


def test_configuration_refuses_false_sha_path_escape_and_cancellation(tmp_path):
    path = manifest(tmp_path / "inputs")
    spec, inputs = read_manifest(path)
    workspace = tmp_path / "workspace"
    bad = spec.model_copy(update={"runs": [spec.runs[0].model_copy(update={"sha256": "0" * 64})]})
    with pytest.raises(ValueError, match="SHA256"):
        stage_lcms_contract(path.parent, workspace, bad)
    assert not workspace.exists()
    for escaped in ("../Bio.mzML", "/tmp/Bio.mzML", "C:\\Bio.mzML"):
        bad = spec.model_copy(update={"runs": [spec.runs[0].model_copy(update={"path": escaped})]})
        with pytest.raises(ValueError):
            stage_lcms_contract(path.parent, workspace, bad)
    stopped = Event(); stopped.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        stage_lcms_contract(path.parent, workspace, spec, cancel_event=stopped)
    assert inputs["Bio"].is_file()


def test_declared_contract_hash_change_blocks_cached_or_new_task(tmp_path):
    path = manifest(tmp_path / "inputs")
    spec, inputs = read_manifest(path)
    staged = stage_lcms_contract(path.parent, tmp_path / "workspace", spec)
    owned = Path(staged["manifest_path"])
    assert not staged["analysis_started"]
    (owned.parent / "Bio.mzML").write_bytes(inputs["Bio"].read_bytes() + b"\n")
    task = method_task_specs(owned, tmp_path / "workspace")[0]
    assert not task["ready"] and task["key"].startswith("method_invalid_")
    assert "SHA256" in task["rationale"]


def test_configuration_computes_hash_without_requiring_user_to_invent_one(tmp_path):
    path = manifest(tmp_path / "inputs", full=True)
    body = json.loads(path.read_text())
    for run in body["runs"]:
        run.pop("sha256")
    config = LCMSConfiguration.model_validate(body)
    result = stage_lcms_contract(path.parent, tmp_path / "workspace", config)
    frozen, inputs = read_manifest(result["manifest_path"])
    import hashlib
    assert all(run.sha256 == hashlib.sha256(inputs[run.sample_id].read_bytes()).hexdigest() for run in frozen.runs)
    assert result["input_sha256"] == {run.sample_id: run.sha256 for run in frozen.runs}
    assert not result["analysis_started"]


def test_a_summary_alone_is_not_a_completed_lcms_analysis(tmp_path):
    output = tmp_path / "outputs"; output.mkdir()
    (output / ".complete.json").write_text("{}")
    (output / "summary.json").write_text('{"feature_count":1}')
    with pytest.raises(ValueError, match="missing required"):
        write_method_completion("method_lcms_test", {"output_dir": str(output),
            "generated_files": [str(output / "summary.json")]})
    assert not (output / "method_completion.json").exists()


def test_typed_configuration_execution_restore_and_other_conversation_isolation(tmp_path):
    try:
        available = version("asari-metabolomics") == "1.18.5"
    except PackageNotFoundError:
        available = False
    if not available:
        pytest.skip("Optional exact original asari runtime is absent; this test never installs it")
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task, _workflow_completion_status
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
    from liquidbiopsy_agent.agent.data_state import build_liquid_biopsy_data_state
    from liquidbiopsy_agent.shell import ShellState
    path = manifest(tmp_path / "source", full=True)
    contract, inputs = read_manifest(path)
    original = {key: value.read_bytes() for key, value in inputs.items()}
    with conversation_scope("lcms-owner"):
        tool = ScientificTools(state=ShellState(active_path=str(path.parent)), graph=None,
            thread_id="lcms-owner", emit=lambda _: None, cancel_event=Event())
        staged = tool.call("configure_lcms_features", {"contract": contract.model_dump(mode="json")})
        assert not staged["analysis_started"] and not tool.runs
        owner = ConversationStore().source_workspace("lcms-owner", path.parent)
        assert Path(staged["manifest_path"]).is_relative_to(owner)
        profile = scan_project_profile(path.parent)
        state = build_liquid_biopsy_data_state(profile)
        assert state["scientific_method_contracts"][0]["execution_ready"]
        task = next(t for t in plan_assistant_tasks(profile, goal="Extract the explicitly declared LC-MS MS1 features.").tasks if t.key.startswith("method_lcms_"))
        assert task.ready
        result = execute_assistant_task(task, profile=profile, cancel_event=Event())
        check = verify_task_outputs(task.key, result)
        assert check["status"] == "pass", check
        assert json.loads((Path(result["output_dir"]) / "summary.json").read_text())["validation_level"] == "V1"
        rescanned = scan_project_profile(path.parent)
        assert _workflow_completion_status(rescanned, task.key) == "complete"
        foreign_receipt = Path(result["output_dir"]) / "method_completion.json"
        from liquidbiopsy_agent.analysis.method_dispatch import method_completion_valid
        assert not method_completion_valid(foreign_receipt, task.key, tmp_path / "another-owner")
        table = Path(result["output_dir"]) / "feature_table.tsv"
        table.write_bytes(table.read_bytes() + b"\n")
        assert _workflow_completion_status(scan_project_profile(path.parent), task.key) is None
    with conversation_scope("lcms-other"):
        assert not scan_project_profile(path.parent).scientific_method_completion_files
    assert all(inputs[key].read_bytes() == value for key, value in original.items())

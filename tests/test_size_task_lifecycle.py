"""Size-method readiness honours the completion boundary before starting work."""
from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
from threading import Event

import pytest

from liquidbiopsy_agent.agent.conversations import conversation_scope
from liquidbiopsy_agent.agent.assistant import scan_project_profile
from liquidbiopsy_agent.agent.langgraph_runtime import LiquidAgentGraphRuntime
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
from liquidbiopsy_agent.analysis.cfdna_size_deconvolution import size_task_specs
from liquidbiopsy_agent.shell import ShellState
from test_cfdna_size_deconvolution import fixture


requires_lmfit = pytest.mark.skipif(find_spec("lmfit") is None, reason="Optional size runtime is not installed")


@requires_lmfit
def test_external_size_candidate_is_blocked_without_changing_identity_or_copying_inputs(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    manifest, table, _, _, _ = fixture(source)
    before = {path: path.read_bytes() for path in (manifest, table)}
    owner = tmp_path / "conversation-workspace"

    external = size_task_specs(manifest, owner)[0]
    native = size_task_specs(manifest, source)[0]

    assert not external["ready"]
    assert any("configure_size_deconvolution" in reason for reason in external["missing_inputs"])
    assert external["key"] == native["key"]
    assert external["parameters"]["manifest_path"] == str(manifest)
    assert native["ready"] and not native["missing_inputs"]
    assert not owner.exists()
    assert not Path(external["parameters"]["output_dir"]).exists()
    assert {path: path.read_bytes() for path in before} == before


@requires_lmfit
def test_configuring_external_declaration_restores_real_owned_size_execution(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    old_manifest, table, contract, _, _ = fixture(source, variant="constrained")
    manifest = old_manifest.rename(source / "reviewed-plasma.method.json")
    before = {path: sha256(path.read_bytes()).hexdigest() for path in (manifest, table)}
    workers = []
    thread = "size-readiness-owner"
    graph = LiquidAgentGraphRuntime(tmp_path / "runtime.sqlite3")
    with conversation_scope(thread):
        tools = ScientificTools(state=ShellState(active_path=str(source), llm_provider="none"),
            graph=graph, thread_id=thread, emit=lambda _: None, cancel_event=Event(),
            register_worker=workers.append)
        inspected = tools.call("inspect_workspace", {"goal": "Inspect the declared synthetic size fit without execution."})
        external = next(task for task in inspected["tasks"] if task["key"].startswith("method_size_"))
        assert not external["ready"]
        assert inspected["evidence"]["scientific_method_contracts"][0]["status"] == "declared"
        for rerun in (False, True):
            with pytest.raises(ValueError, match="configure_size_deconvolution"):
                tools.call("run_analysis", {"task_key": external["key"], "rerun": rerun})
        assert not workers and not tools.runs and not tools._executed
        assert {path: sha256(path.read_bytes()).hexdigest() for path in before} == before

        configured = tools.call("configure_size_deconvolution", {"contract": "attached_declaration"})
        snapshot = Path(configured["manifest_path"])
        assert json.loads(snapshot.read_text())["centers_bp"] == list(contract.centers_bp)
        assert json.loads((snapshot.parent / "source_provenance.json").read_text()) == {
            "source_declaration_sha256": before[manifest], "source_histogram_sha256": before[table]}
        assert all(value not in json.dumps(configured) for value in (manifest.name, before[manifest]))
        assert configured["analysis_started"] is False
        inspected = tools.call("inspect_workspace", {"goal": "Inspect the configured synthetic size fit."})
        owned = next(task for task in inspected["tasks"] if task["key"].startswith("method_size_") and task["ready"])
        assert owned["key"] != external["key"]
        assert not next(task for task in inspected["tasks"] if task["key"] == external["key"])["ready"]
        tools.call("propose_plan", {"task_keys": [owned["key"]], "rationale": "Run only this explicitly configured synthetic size fit."})
        result = tools.call("run_analysis", {"task_key": owned["key"]})
        assert result["completion_status"] == "completed"
        assert owned["key"] in result["completed_task_keys"]
        assert result["executed_task_count"] == 1
        assert result["registered_artifacts"]
        # A current catalog output directory is allocated by the runtime anew;
        # inspect the registered completion instead of guessing its run path.
        receipt_files = [Path(path) for path in scan_project_profile(source).scientific_method_completion_files
                         if json.loads(Path(path).read_text())["task_key"] == owned["key"]]
        assert len(receipt_files) == 1
        completed = receipt_files[0].parent
        assert (completed / "size_fit.png").read_bytes().startswith(b"\x89PNG")
        assert (completed / "components.csv").is_file()
        assert (completed / "curves.csv").is_file()
        assert not list(completed.parents[2].glob("assistant/rollback/*"))
        assert workers and all(not worker.is_alive() for worker in workers if worker is not None)
    assert {path: sha256(path.read_bytes()).hexdigest() for path in before} == before


def test_size_sidecar_selection_stays_inside_attached_source_and_rejects_ambiguity(tmp_path):
    from liquidbiopsy_agent.analysis.cfdna_size_deconvolution import stage_size_contract

    source = tmp_path / "source"
    source.mkdir()
    manifest, table, contract, *_ = fixture(source)
    sidecar = manifest.rename(source / "first.method.json")
    second = source / "second.method.json"
    second.write_bytes(sidecar.read_bytes())
    workspace = tmp_path / "workspace"
    with pytest.raises(ValueError, match="Select one"):
        stage_size_contract(source, workspace, "attached_declaration")
    with pytest.raises(ValueError, match="basename"):
        stage_size_contract(source, workspace, "../first.method.json")
    second.unlink()
    second.symlink_to(sidecar)
    with pytest.raises(ValueError, match="symlink"):
        stage_size_contract(source, workspace, second.name)
    second.unlink()
    bad = contract.model_dump(mode="json")
    bad.pop("method_id")
    second.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="explicitly identify"):
        stage_size_contract(source, workspace, second.name)
    bad["method_id"] = "multiomics_factor_model"
    second.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="not a valid"):
        stage_size_contract(source, workspace, second.name)
    outside = table.rename(tmp_path / "outside.tsv")
    table.symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        stage_size_contract(source, workspace, sidecar.name)
    assert not workspace.exists()
    table.unlink()
    outside.rename(table)
    staged = stage_size_contract(source, workspace, sidecar.name)
    assert Path(staged["manifest_path"]).is_file() and not staged["analysis_started"]

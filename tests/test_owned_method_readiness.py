"""External method declarations cannot advertise an unpublishable worker run."""
from hashlib import sha256
from pathlib import Path
from threading import Event

import pytest

from liquidbiopsy_agent.agent.conversations import conversation_scope
from liquidbiopsy_agent.agent.langgraph_runtime import LiquidAgentGraphRuntime
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
from liquidbiopsy_agent.analysis.lcms_feature_extraction import read_manifest
from liquidbiopsy_agent.analysis.lcms_task_adapter import lcms_task_specs
from liquidbiopsy_agent.analysis.multiomics_task_adapter import multiomics_task_specs
from liquidbiopsy_agent.analysis.proteomics_task_adapter import proteomics_task_specs
from liquidbiopsy_agent.shell import ShellState
from test_lcms_feature_extraction import manifest as lcms_fixture
from test_multiomics_task_integration import source as multiomics_fixture
from test_proteomics_task_integration import source as proteomics_fixture


METHODS = {
    "proteomics": (proteomics_task_specs, "configure_proteomics_statistics", "method_proteomics_"),
    "multiomics": (multiomics_task_specs, "configure_multiomics", "method_multiomics_"),
    "lcms": (lcms_task_specs, "configure_lcms_features", "method_lcms_"),
}


def inputs(kind, source):
    if kind == "proteomics":
        return proteomics_fixture(source)
    if kind == "multiomics":
        return multiomics_fixture(source)
    manifest = lcms_fixture(source, full=True).rename(source / "input.method.json")
    contract, _ = read_manifest(manifest)
    manifest.write_text(contract.model_dump_json(indent=2))
    return contract, manifest


def hashes(source):
    return {path.name: sha256(path.read_bytes()).hexdigest() for path in source.iterdir()}


@pytest.mark.parametrize("kind", METHODS)
def test_external_declared_method_is_blocked_without_changing_native_identity_or_inputs(tmp_path, kind):
    _, manifest = inputs(kind, tmp_path / "source")
    before = hashes(manifest.parent)
    specs, configure, _ = METHODS[kind]
    owner = tmp_path / "conversation-workspace"
    external = specs(manifest, owner)[0]
    native = specs(manifest, manifest.parent)[0]

    assert not external["ready"]
    assert any(configure in reason for reason in external["missing_inputs"])
    assert external["key"] == native["key"]
    assert native["ready"] and not native["missing_inputs"]
    assert not owner.exists()
    assert not Path(external["parameters"]["output_dir"]).exists()
    assert hashes(manifest.parent) == before


@pytest.mark.parametrize("kind", METHODS)
def test_configuring_declared_method_restores_unique_ready_task_and_real_owned_execution(tmp_path, kind):
    contract, manifest = inputs(kind, tmp_path / "source")
    before = hashes(manifest.parent)
    _, configure, prefix = METHODS[kind]
    thread = "owned-method-readiness-" + kind
    workers = []
    graph = LiquidAgentGraphRuntime(tmp_path / "runtime.sqlite3")
    with conversation_scope(thread):
        tools = ScientificTools(state=ShellState(active_path=str(manifest.parent), llm_provider="none"),
            graph=graph, thread_id=thread, emit=lambda _: None, cancel_event=Event(),
            register_worker=workers.append)
        inspected = tools.call("inspect_workspace", {"goal": "Inspect this declared synthetic method only."})
        external = next(task for task in inspected["tasks"] if task["key"].startswith(prefix))
        assert not external["ready"]
        for rerun in (False, True):
            with pytest.raises(ValueError, match=configure):
                tools.call("run_analysis", {"task_key": external["key"], "rerun": rerun})
        assert not workers and not tools.runs and not tools._executed

        configuration = contract.model_dump(mode="json")
        if kind == "multiomics":
            configuration["view_order"] = list(contract.views)
        configured = tools.call(configure, {"contract": configuration})
        assert configured["analysis_started"] is False
        inspected = tools.call("inspect_workspace", {"goal": "Inspect the configured synthetic method."})
        ready = [task for task in inspected["tasks"] if task["key"].startswith(prefix) and task["ready"]]
        assert len(ready) == 1
        owned = ready[0]
        assert owned["key"] != external["key"]
        assert not next(task for task in inspected["tasks"] if task["key"] == external["key"])["ready"]
        tools.call("propose_plan", {"task_keys": [owned["key"]], "rationale": "Run only this configured synthetic method."})
        result = tools.call("run_analysis", {"task_key": owned["key"]})
        assert result["completion_status"] == "completed"
        assert result["executed_task_count"] == 1
        assert result["completed_task_keys"] == [owned["key"]]
        assert result["registered_artifacts"]
        workspace = Path(configured["manifest_path"]).parents[2]
        assert list(workspace.glob("analysis/methods/*/method_completion.json"))
        assert not list(workspace.glob("assistant/rollback/*"))
        assert workers and all(not worker.is_alive() for worker in workers if worker is not None)
    assert hashes(manifest.parent) == before

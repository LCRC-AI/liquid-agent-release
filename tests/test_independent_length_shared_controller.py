"""Actual owned training/inference through shared tools and CLI, synthetic only."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from test_independent_length_task_integration import dataset, fresh_spec, sha


def host_scope(source, owner, spec, registry, monkeypatch):
    from liquidbiopsy_agent.analysis.independent_length_task_adapter import _paths, TRAIN_PURPOSE, INFER_PURPOSE
    from liquidbiopsy_agent.analysis.independent_length_model import _json_bytes
    from liquidbiopsy_agent.methods.resource_access import REVIEWED_PURPOSES
    purpose = TRAIN_PURPOSE if spec.operation == "train" else INFER_PURPOSE
    hashes = {role: sha(path) for role, path in _paths(source, spec, owner).items()}
    hashes["configuration"] = hashlib.sha256(_json_bytes(spec.model_dump())).hexdigest()
    registry.write_text(json.dumps({"version": 1, "grants": [{"method_id": spec.method_id,
        "purpose": purpose, "grant_id": "own-length-synthetic-" + spec.operation,
        "license": "Private synthetic engineering only; separately reviewed exact NC-SA region material, no distribution or clinical use",
        "resource_sha256": hashes, "reviewed_scope": REVIEWED_PURPOSES[purpose][1]}]}))
    registry.chmod(0o600)
    monkeypatch.setenv("LIQUID_AGENT_REVIEWED_RESOURCE_GRANTS", str(registry.resolve()))


def test_actual_shared_owned_train_then_infer_and_cli(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.langgraph_runtime import LiquidAgentGraphRuntime
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway, summarize_artifact
    from liquidbiopsy_agent.agent.toolcards import get_tool_card
    from liquidbiopsy_agent.analysis.method_dispatch import method_completion_valid
    from liquidbiopsy_agent.shell import ShellState
    source, _, spec = dataset(tmp_path)
    before = {p.name: sha(p) for p in source.iterdir()}
    graph = LiquidAgentGraphRuntime(tmp_path / "graph.sqlite3")
    registry = tmp_path / "host-grants.json"
    try:
        with conversation_scope("independent-length-shared"):
            owner = ConversationStore().source_workspace("independent-length-shared", source)
            host_scope(source, owner, spec, registry, monkeypatch)
            tool = ScientificTools(state=ShellState(active_path=str(source)), graph=graph,
                thread_id="independent-length-shared", emit=lambda _: None, cancel_event=threading.Event())
            configured = tool.call("configure_fragment_length_tf", {"contract": spec.model_dump(mode="json")})
            assert configured["analysis_started"] is False and not tool.runs
            assert PrivacyGateway().tool_result("configure_fragment_length_tf", configured, artifacts=[])["configuration_updated"]
            task = next(t for t in tool.call("inspect_workspace", {})["tasks"] if t["ready"] and t["key"].startswith("method_length_own_"))
            tool.call("propose_plan", {"task_keys": [task["key"]], "rationale": "User-authorized synthetic own-model engineering."})
            run = tool.call("run_analysis", {"task_key": task["key"]})
            assert run["completion_status"] == "completed", run
            model = next(Path(p).parent for p in run["generated_files"] if Path(p).name == "model.json")
            assert method_completion_valid(model / "method_completion.json", task["key"], owner)
            summary = summarize_artifact(model / "model.json")["summary"]
            assert summary["synthetic_engineering_only"] and summary["training_sample_count"] == 8
            assert summary["validation_sample_count"] == 2
            assert not any(secret in json.dumps(summary) for secret in (str(owner), "subject_0", '"000"', "Synthetic count-contract"))
            assert get_tool_card(task["key"]).key == "independent_length_regressor"
            inference = fresh_spec(spec, operation="infer", labels=None, label_units=None,
                reference_method=None, label_provenance=None, training_ids=None, validation_ids=None,
                model_directory="owned:" + model.relative_to(owner).as_posix(), model_manifest_sha256=sha(model / "model.json"),
                model_owner_manifest={"path": "owned:" + Path(configured["manifest_path"]).relative_to(owner).as_posix(),
                                      "sha256": sha(configured["manifest_path"])})
            host_scope(source, owner, inference, registry, monkeypatch)
            # A training scope is not reusable after the host selects inference.
            assert not method_completion_valid(model / "method_completion.json", task["key"], owner)
            configured_infer = tool.call("configure_fragment_length_tf", {"contract": inference.model_dump(mode="json")})
            infer_task = next(t for t in tool.call("inspect_workspace", {})["tasks"] if t["ready"] and t["key"].startswith("method_length_own_"))
            tool.call("propose_plan", {"task_keys": [infer_task["key"]], "rationale": "Infer using the actual immutable same-owner synthetic model."})
            inferred = tool.call("run_analysis", {"task_key": infer_task["key"]})
            assert inferred["completion_status"] == "completed", inferred
            result = next(Path(p).parent for p in inferred["generated_files"] if Path(p).name == "summary.json")
            result_summary = json.loads((result / "summary.json").read_text())
            assert result_summary["point_estimates_available"] == 0 and not result_summary["clinical_calibration_available"]
            assert method_completion_valid(result / "method_completion.json", infer_task["key"], owner)
            output = owner / "analysis/methods/independent_cli_inference"
            completed = subprocess.run([sys.executable, "-B", "-m", "liquidbiopsy_agent", "length-model",
                configured_infer["manifest_path"], "--workspace", str(owner), "--output", str(output)],
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True, text=True, timeout=90)
            assert completed.returncode == 0, completed.stderr
            assert (output / "predictions.csv").read_bytes() == (result / "predictions.csv").read_bytes()
            assert method_completion_valid(output / "method_completion.json", infer_task["key"], owner)
            registry.write_text('{"version":1,"grants":[]}')
            assert not method_completion_valid(output / "method_completion.json", infer_task["key"], owner)
            tool.finalizing = True
            with pytest.raises(ValueError, match="finished"):
                tool.call("configure_fragment_length_tf", {"contract": inference.model_dump(mode="json")})
        with conversation_scope("independent-length-foreign"):
            from liquidbiopsy_agent.agent.assistant import scan_project_profile
            assert not scan_project_profile(source).scientific_method_manifests
    finally:
        graph._connection.close()
    assert before == {p.name: sha(p) for p in source.iterdir()}


def test_unreviewed_own_configuration_has_no_snapshot_or_execution(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.conversations import ConversationStore
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.shell import ShellState
    source, _, spec = dataset(tmp_path)
    registry = tmp_path / "no-grants.json"; registry.write_text('{"version":1,"grants":[]}'); registry.chmod(0o600)
    monkeypatch.setenv("LIQUID_AGENT_REVIEWED_RESOURCE_GRANTS", str(registry.resolve()))
    tool = ScientificTools(state=ShellState(active_path=str(source)), graph=None,
        thread_id="unreviewed-own-length", emit=lambda _: None, cancel_event=threading.Event())
    from liquidbiopsy_agent.analysis.independent_length_task_adapter import IndependentLengthGrantUnavailable
    with pytest.raises(IndependentLengthGrantUnavailable, match="capability") as rejected:
        tool.call("configure_fragment_length_tf", {"contract": spec.model_dump(mode="json")})
    assert "own-model training" in rejected.value.safe_reason
    assert str(source) not in rejected.value.safe_reason
    owner = ConversationStore().source_workspace("unreviewed-own-length", source)
    assert not list(owner.glob("method_inputs/independent_length_*"))
    assert not tool.runs

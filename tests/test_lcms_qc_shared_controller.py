"""Real shared worker/CLI routing on synthetic completed-table fixtures.

The parent fixture validates integration and explicit technical correction; it
is not real extraction or an original asari numerical oracle.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading

import pytest
from test_lcms_qc_postprocessing import extracted, policy, source_hashes


def setup_owned(tmp_path, thread, graph=None):
    from liquidbiopsy_agent.agent.conversations import ConversationStore
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.shell import ShellState
    source = tmp_path / "source"
    source.mkdir()
    (source / "README.txt").write_text("Synthetic completed-table routing fixture; not patient evidence.\n")
    owner = ConversationStore().source_workspace(thread, source)
    fixture_root = tmp_path / "fixture"
    fixture_root.mkdir()
    _, native, _, _ = extracted(fixture_root)
    parent = owner / "analysis/methods/lcms_fixture"
    parent.parent.mkdir(parents=True)
    native.rename(parent)
    tool = ScientificTools(state=ShellState(active_path=str(source)), graph=graph,
        thread_id=thread, emit=lambda _: None, cancel_event=threading.Event(),
        artifacts=[str(parent / "feature_table.tsv")])
    return source, owner, parent, tool


@pytest.mark.parametrize("correction", [False, True])
def test_actual_shared_plan_worker_and_cache_retains_parent(tmp_path, correction):
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    from liquidbiopsy_agent.agent.langgraph_runtime import LiquidAgentGraphRuntime
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway, summarize_artifact
    from liquidbiopsy_agent.analysis.method_dispatch import method_completion_valid
    graph = LiquidAgentGraphRuntime(tmp_path / "graph.sqlite3")
    try:
        with conversation_scope("lcms-qc-shared"):
            source, owner, parent, tool = setup_owned(tmp_path, "lcms-qc-shared", graph)
            before = source_hashes(parent)
            source_sha = hashlib.sha256((source / "README.txt").read_bytes()).hexdigest()
            arguments = {"artifact_id": tool.artifact_entries()[0]["id"],
                "configuration": policy(enable=correction).model_dump(mode="json")}
            configured = tool.call("configure_lcms_qc", arguments)
            assert configured["analysis_started"] is False and not tool.runs
            assert PrivacyGateway().tool_result("configure_lcms_qc", configured, artifacts=[])["configuration_updated"]
            inventory = tool.call("inspect_workspace", {"goal": "Inspect the completed extraction under the explicit QC policy."})
            task = next(t for t in inventory["tasks"] if t["ready"] and t["key"].startswith("method_lcms_qc_"))
            planned = tool.call("propose_plan", {"task_keys": [task["key"]],
                "rationale": "The user requested this explicit synthetic technical QC policy."})
            assert not planned["executed"]
            result = tool.call("run_analysis", {"task_key": task["key"]})
            assert result["completion_status"] == "completed", result
            output = next(Path(p).parent for p in result["generated_files"] if Path(p).name == "summary.json")
            summary = json.loads((output / "summary.json").read_text())
            assert summary["drift_correction_applied"] is correction
            assert summary["synthetic"] and summary["validation_level"] == "V1"
            assert (output / "corrected_feature_table.tsv").exists() is correction
            assert method_completion_valid(output / "method_completion.json", task["key"], owner)
            completed_inventory = tool.call("inspect_workspace", {})
            completed_task = next(t for t in completed_inventory["tasks"] if t["key"] == task["key"])
            assert completed_task["completion_status"] == "complete" and not completed_task["ready"]
            before_files = {str(p): p.stat().st_size for p in output.iterdir() if p.is_file()}
            # Replanning the same completed native policy must expose reusable
            # evidence as complete, not mislabel it blocked or run it again.
            reused = tool.call("propose_plan", {"task_keys": [task["key"]],
                "rationale": "Review the already completed policy without rerunning it."})
            assert reused["executed"] is False
            assert reused["plan"]["workflow_steps"][0]["status"] == "complete"
            assert not reused["plan"]["tasks"][0]["ready"] and not reused["plan"]["tasks"][0]["recommended"]
            assert reused["plan"]["recommended_task_key"] is None
            assert before_files == {str(p): p.stat().st_size for p in output.iterdir() if p.is_file()}
            safe = summarize_artifact(output / "summary.json")["summary"]
            assert safe["method_id"] == "lcms_qc_postprocessing"
            assert not any(private in json.dumps(safe) for private in (str(owner), "BioInside", "fixture_pool"))
            assert source_hashes(parent) == before
            assert hashlib.sha256((source / "README.txt").read_bytes()).hexdigest() == source_sha
            (parent / "feature_table.tsv").write_text((parent / "feature_table.tsv").read_text() + "\n")
            assert not method_completion_valid(output / "method_completion.json", task["key"], owner)
            stale_inventory = tool.call("inspect_workspace", {})
            # The immutable parent digest also changes the catalog identity:
            # the old completed task must disappear rather than remain reusable.
            assert not any(t["key"] == task["key"] for t in stale_inventory["tasks"])
            assert not any(t["key"].startswith("method_lcms_qc_") and t["completion_status"] == "complete"
                           for t in stale_inventory["tasks"])
            tool.finalizing = True
            with pytest.raises(ValueError, match="finished"):
                tool.call("configure_lcms_qc", arguments)
        with conversation_scope("unrelated-lcms-qc"):
            from liquidbiopsy_agent.agent.assistant import scan_project_profile
            assert not scan_project_profile(source).scientific_method_manifests
    finally:
        graph._connection.close()


def test_cli_policy_publication_and_foreign_artifact_rejection(tmp_path):
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    from liquidbiopsy_agent.analysis.method_dispatch import method_completion_valid
    with conversation_scope("lcms-qc-cli"):
        _, owner, parent, tool = setup_owned(tmp_path, "lcms-qc-cli")
        with pytest.raises(ValueError, match="Unknown artifact"):
            tool.call("configure_lcms_qc", {"artifact_id": "artifact:" + "0" * 16,
                "configuration": policy().model_dump(mode="json")})
        receipt = tool.call("configure_lcms_qc", {"artifact_id": tool.artifact_entries()[0]["id"],
            "configuration": policy().model_dump(mode="json")})
        task = next(t for t in tool.call("inspect_workspace", {})["tasks"] if t["ready"] and t["key"].startswith("method_lcms_qc_"))
        before = source_hashes(parent)
        output = owner / "analysis/methods/qc_cli"
        result = subprocess.run([sys.executable, "-B", "-m", "liquidbiopsy_agent.cli", "lcms-qc",
            receipt["manifest_path"], "--workspace", str(owner), "--output", str(output)],
            capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stderr
        assert method_completion_valid(output / "method_completion.json", task["key"], owner)
        assert source_hashes(parent) == before


@pytest.mark.parametrize(
    ("excluded", "diagnostic"),
    [
        (["QC0", "QC1", "QC2"], "has 4 after exclusions"),
        (["unknown"], "must name an actual pooled QC injection"),
    ],
)
def test_unavailable_correction_is_blocked_before_planning(tmp_path, excluded, diagnostic):
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    from liquidbiopsy_agent.analysis.lcms_qc_task_adapter import lcms_qc_task_specs

    with conversation_scope("lcms-qc-insufficient"):
        _, owner, parent, tool = setup_owned(tmp_path, "lcms-qc-insufficient")
        config = policy(enable=True, correction={"excluded_qc_sample_ids": excluded})
        receipt = tool.call("configure_lcms_qc", {
            "artifact_id": tool.artifact_entries()[0]["id"],
            "configuration": config.model_dump(mode="json"),
        })
        task, = lcms_qc_task_specs(receipt["manifest_path"], owner)
        assert not task["ready"]
        assert diagnostic in " ".join(task["missing_inputs"])
        assert not task["parameters"]
        assert list(parent.parent.iterdir()) == [parent]

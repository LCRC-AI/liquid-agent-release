"""Scientific lifecycle invariants for the source-derived target route."""
import hashlib
import json
import os
from pathlib import Path
import threading

import pytest

from liquidbiopsy_agent.analysis import target_sequence_task_adapter as adapter
from liquidbiopsy_agent.analysis.method_dispatch import method_task_specs, write_method_completion, method_completion_valid
from liquidbiopsy_agent.agent.privacy import scientific_method_summary, PrivacyGateway
from test_cfrna_target_sequence_detection import resources


def fixture(tmp_path, monkeypatch):
    args = resources(tmp_path)
    exe = tmp_path / "bowtie2"
    exe.write_text("negative-only test: mapper must not be invoked")
    exe.chmod(0o700)
    monkeypatch.setattr(adapter, "native_bowtie2", lambda: exe)
    spec = adapter.TargetSequenceConfiguration.model_validate_json(json.dumps({
        "specimen_type": "plasma", "library_orientation": "R1_forward_R2_reverse",
        "library_protocol": "declared synthetic stranded fixture", "platform": "Illumina fixture",
        "database_version": "fixture-v1", "reference_build": "GRCh38-cds",
        "database_provenance": "explicit synthetic reference only", "source_kind": "synthetic_fixture",
        "read1": "r1.fastq", "read2": "r2.fastq", "gene_map": "genes.tsv",
        "libraries": {"epitope": {"read1_nullomers": "n1.tsv", "read2_nullomers": "n2.tsv",
                                  "annotations": {"IEDB": "IEDB.tsv"}, "index_prefix": "index"}}}))
    return args["read1"].parent, spec


def test_configuration_readonly_identity_and_actual_negative_completion(tmp_path, monkeypatch):
    source, spec = fixture(tmp_path, monkeypatch)
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
    owner = tmp_path / "owned"
    receipt = adapter.stage_target_contract(source, owner, spec)
    assert receipt["analysis_started"] is False and not (owner / "analysis").exists()
    manifest = Path(receipt["manifest_path"])
    frozen = json.loads(manifest.read_text())
    assert frozen["patient_id"] is None and frozen["draw_id"] is None
    assert len(frozen["input_sha256"]) == len(before)
    task = method_task_specs(manifest, owner)[0]
    assert task["ready"] and task["key"].startswith("method_target_")
    result = adapter.run_target_task(**task["parameters"])
    assert result["summary"]["input_pairs"] == 1
    assert result["summary"]["detection_status"] == "no_reportable_candidate_support"
    assert result["summary"]["candidate_counts"] == {"epitope": 0}
    assert result["summary"]["independent_molecule_support"] is None
    write_method_completion(task["key"], result, manifest_path=manifest, workspace=owner)
    complete = Path(result["output_dir"]) / "method_completion.json"
    from liquidbiopsy_agent.visualization.figure_export import source_status
    assert source_status(next(complete.parent.glob("*.png")))["available"]
    assert not (complete.parent / ".figure_sources").exists()
    assert method_completion_valid(complete, task["key"], owner)
    assert not method_completion_valid(complete, task["key"], tmp_path / "foreign")
    unlisted = complete.parent / "unlisted.csv"
    unlisted.write_text("unreviewed result\n")
    assert not method_completion_valid(complete, task["key"], owner)
    unlisted.unlink()
    assert method_completion_valid(complete, task["key"], owner)
    with pytest.raises(ValueError, match="new output"):
        adapter.run_target_task(**task["parameters"])
    (complete.parent / "epitope_candidates.tsv").write_text("changed")
    assert not method_completion_valid(complete, task["key"], owner)
    assert before == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}


def test_resource_changes_and_native_changes_invalidate_task_identity(tmp_path, monkeypatch):
    source, spec = fixture(tmp_path, monkeypatch)
    owner = tmp_path / "owned"
    manifest = Path(adapter.stage_target_contract(source, owner, spec)["manifest_path"])
    first = method_task_specs(manifest, owner)[0]
    adapter.native_bowtie2().write_text("new native capability")
    assert method_task_specs(manifest, owner)[0]["key"] != first["key"]
    (manifest.parent / "read1.fastq").write_text("changed")
    task = method_task_specs(manifest, owner)[0]
    assert not task["ready"] and "SHA256" in task["rationale"]
    with pytest.raises(ValueError, match="SHA256"):
        adapter.run_target_task(manifest, tmp_path / "result")
    assert not (tmp_path / "result").exists()


def test_cancel_snapshot_and_execution_do_not_publish(tmp_path, monkeypatch):
    source, spec = fixture(tmp_path, monkeypatch)
    event = threading.Event(); event.set()
    with pytest.raises(InterruptedError):
        adapter.stage_target_contract(source, tmp_path / "owned", spec, cancel_event=event)
    assert not list((tmp_path / "owned").rglob("*.method.json"))
    manifest = Path(adapter.stage_target_contract(source, tmp_path / "owned", spec)["manifest_path"])
    with pytest.raises(InterruptedError):
        adapter.run_target_task(manifest, tmp_path / "result", cancel_event=event)
    assert not (tmp_path / "result").exists()


def test_host_dependency_and_incompatible_library_are_not_silently_bypassed(tmp_path, monkeypatch):
    source, spec = fixture(tmp_path, monkeypatch)
    owner = tmp_path / "owned"
    manifest = Path(adapter.stage_target_contract(source, owner, spec)["manifest_path"])
    monkeypatch.setattr(adapter, "native_bowtie2", lambda: None)
    assert not method_task_specs(manifest, owner)[0]["ready"]
    with pytest.raises(ValueError, match="Bowtie2"):
        adapter.run_target_task(manifest, tmp_path / "result")
    (source / "n2.tsv").write_text("AAAAAAAAAAAAAAAA\n")
    with pytest.raises(ValueError, match="reverse-complement"):
        adapter.stage_target_contract(source, tmp_path / "another", spec)


@pytest.mark.parametrize("change", [{"molecular_material": "cfDNA"}, {"representation": "gene_matrix"},
    {"library_orientation": "unstranded"}, {"bowtie2_executable": "/usr/bin/true"},
    {"parameters": {"library_policy": "author_fixture_compatibility"}}])
def test_wrong_material_and_executable_grants_rejected(tmp_path, monkeypatch, change):
    _, spec = fixture(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        adapter.TargetSequenceConfiguration.model_validate_json(json.dumps({**spec.model_dump(mode="json"), **change}))


def test_symlink_alias_and_owned_source_overlap_rejected(tmp_path, monkeypatch):
    source, spec = fixture(tmp_path, monkeypatch)
    (source / "alias.fastq").symlink_to(source / "r1.fastq")
    os.link(source / "r1.fastq", source / "hardlink.fastq")
    for body in ({"read2": "r1.fastq"}, {"read2": "alias.fastq"}, {"read2": "hardlink.fastq"}, {"read2": "../outside.fastq"}):
        changed = spec.model_copy(update=body)
        with pytest.raises(ValueError):
            adapter.stage_target_contract(source, tmp_path / "owned", changed)
    with pytest.raises(ValueError, match="outside"):
        adapter.stage_target_contract(source, source / "workspace", spec)


def test_summary_privacy_excludes_identifiers_sequences_and_raw_diagnostics():
    value = {"method_id": adapter.METHOD_ID, "validation_level": "V1", "input_pairs": 5,
        "candidate_counts": {"epitope": 1, "private-target": 500}, "detection_status": "candidate_support",
        "diagnostics": {"private-patient": "ACGTTGCA"}, "library_diagnostics": {"secret": "private"}}
    result = scientific_method_summary(value)
    assert result["candidate_counts"] == {"epitope": 1}
    assert "private" not in json.dumps(result) and "ACGTTGCA" not in json.dumps(result)
    wire = PrivacyGateway().tool_result("configure_cfrna_targets", {"manifest_path": "/private/secret"}, artifacts=[])
    assert wire["configuration_updated"] is True and "secret" not in json.dumps(wire)


def test_typed_configuration_executor_history_is_owned(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task, _workflow_completion_status
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
    from liquidbiopsy_agent.shell import ShellState
    source, spec = fixture(tmp_path, monkeypatch)
    with conversation_scope("target-owner"):
        tool = ScientificTools(state=ShellState(active_path=str(source)), graph=None, thread_id="target-owner",
            emit=lambda _: None, cancel_event=threading.Event())
        payload = tool.call("configure_cfrna_targets", {"contract": spec.model_dump(mode="json")})
        owner = ConversationStore().source_workspace("target-owner", source)
        assert Path(payload["manifest_path"]).is_relative_to(owner) and not tool.runs
        profile = scan_project_profile(source)
        task = next(t for t in plan_assistant_tasks(profile, goal="Inspect cfRNA target sequence evidence.").tasks if t.key.startswith("method_target_"))
        result = execute_assistant_task(task, profile=profile, cancel_event=threading.Event())
        assert verify_task_outputs(task.key, result)["status"] == "pass"
        assert _workflow_completion_status(scan_project_profile(source), task.key) == "complete"
    with conversation_scope("another-target-owner"):
        assert not scan_project_profile(source).scientific_method_completion_files

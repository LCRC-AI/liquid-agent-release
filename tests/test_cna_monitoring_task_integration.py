from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from threading import Event

import numpy as np
import pytest

from test_tumor_informed_cna_monitoring import fixture_manifest
from liquidbiopsy_agent.analysis import cna_monitoring_task_adapter as adapter
from liquidbiopsy_agent.analysis import tumor_informed_cna_monitoring as core


def configuration(tmp_path, *, counts=False):
    manifest, payload = fixture_manifest(tmp_path, counts=counts)
    payload["parameters"].update(max_seconds=600., max_input_bytes=512*1024**2, max_alignments=10000000)
    payload.pop("bin_table_sha256")
    for sample in (payload["baseline"], *payload["queries"]):
        sample.pop("input_sha256")
        sample.pop("bin_resource_sha256")
    return manifest.parent, adapter.CNAConfiguration.model_validate_json(json.dumps(payload))


def stage(tmp_path, **kwargs):
    source, spec = configuration(tmp_path, **kwargs)
    workspace = tmp_path/"workspace"
    receipt = adapter.stage_cna_contract(source, workspace, spec)
    return source, spec, workspace, Path(receipt["manifest_path"])


def test_local_declaration_keeps_reference_hashes_out_of_the_tool_call(tmp_path):
    source, spec = configuration(tmp_path)
    declaration = source / "input.method.json"
    declaration.write_text(spec.model_dump_json())
    receipt = adapter.stage_cna_contract(source, tmp_path / "workspace", declaration.name)
    staged, *_ = adapter.read_cna_manifest(receipt["manifest_path"])
    assert staged.genome_reference_sha256 == spec.genome_reference_sha256
    with pytest.raises(ValueError, match="attached CNA source"):
        adapter.stage_cna_contract(source, tmp_path / "other", "../input.method.json")


def rewrite_vector(source, name, values):
    path = source/(name+".tsv")
    lines = path.read_text().splitlines()
    rows = [lines[0]]
    for line, value in zip(lines[1:], values):
        rows.append("\t".join(line.split("\t")[:3]+[str(value)]))
    path.write_text("\n".join(rows)+"\n")


def bam_configuration(tmp_path, *, defect=None):
    pysam = pytest.importorskip("pysam")
    source, spec = configuration(tmp_path, counts=True)
    payload = spec.model_dump(mode="json")
    for i, sample in enumerate((payload["baseline"], *payload["queries"])):
        header = {"HD": {"VN": "1.6", "SO": "coordinate"}, "SQ": [{"SN": "1", "LN": 400000, "AS": "hg38"}]}
        if i == 1 and defect == "assembly": header["SQ"][0]["AS"] = "hg19"
        if i == 1 and defect == "bounds": header["SQ"][0]["LN"] = 100000
        path = source/(sample["sample_id"]+".bam")
        with pysam.AlignmentFile(path, "wb", header=header) as stream:
            if not (i == 1 and defect == "empty"):
                for position in (0, 50000, 200000, 300000):
                    for copy in range(5 if i == 0 else 2):
                        read = pysam.AlignedSegment(); read.query_name = f"synthetic{position}_{copy}"
                        read.query_sequence = "A"*50; read.flag = 1
                        read.reference_id = read.next_reference_id = 0; read.reference_start = position
                        read.next_reference_start = position+50; read.mapping_quality = 40
                        read.cigar = [(0, 50)]; stream.write(read)
        pysam.index(str(path))
        index = Path(str(path)+".bai")
        if i == 1 and defect == "index": index.write_bytes(b"not-a-bai")
        sample.update(representation="aligned_bam", input=path.name, input_sha256=None,
                      bam_index=index.name, bam_index_sha256=None)
    return source, adapter.CNAConfiguration.model_validate_json(json.dumps(payload))


def test_actual_bam_index_snapshot_and_task_execution_remain_read_only(tmp_path):
    source, spec = bam_configuration(tmp_path)
    initial = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
    workspace = tmp_path/"workspace"
    manifest = Path(adapter.stage_cna_contract(source, workspace, spec)["manifest_path"])
    frozen, paths, hashes, _, _ = adapter.read_cna_manifest(manifest)
    assert set(hashes) == {"bins", "sample_0", "sample_0_index", "sample_1", "sample_1_index"}
    assert frozen.baseline.bam_index_sha256 == hashes["sample_0_index"]
    assert all(p.parent == manifest.parent for p in paths.values())
    assert adapter.cna_task_specs(manifest, workspace)[0]["ready"]
    output = workspace/"result"; adapter.run_cna_task(manifest, output)
    execution = json.loads((output/"execution.json").read_text())
    assert execution["reference_qc"]["qualifying_alignments"] == 20
    assert json.loads((output/"results.json").read_text())[0]["query_qc"]["qualifying_alignments"] == 8
    assert adapter.cna_completion_valid(output/".complete.json", manifest, workspace)
    assert initial == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}


@pytest.mark.parametrize("defect", ["assembly", "bounds", "empty", "index"])
def test_actual_bam_preflight_gates_without_counting_or_fitting(tmp_path, monkeypatch, defect):
    source, spec = bam_configuration(tmp_path, defect=defect)
    workspace = tmp_path/"workspace"
    manifest = Path(adapter.stage_cna_contract(source, workspace, spec)["manifest_path"])
    def forbidden(*_, **__):
        raise AssertionError("Readiness attempted BAM counting or scientific fitting")
    for name in ("count_bam_overlaps", "robust_spline_correction", "pelt_l2", "monitor_pair"):
        monkeypatch.setattr(core, name, forbidden)
    task = adapter.cna_task_specs(manifest, workspace)[0]
    assert not task["ready"] and "hg19" not in task["rationale"]
    with pytest.raises(ValueError): adapter.run_cna_task(manifest, workspace/"result")
    assert not (workspace/"result").exists()


def test_configuration_snapshot_hashes_all_roles_without_fitting(tmp_path, monkeypatch):
    source, spec = configuration(tmp_path)
    initial = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
    def forbidden(*_, **__):
        raise AssertionError("Configuration/readiness invoked scientific fitting")
    for name in ("pelt_l2", "robust_spline_correction", "positive_wls_lasso", "monitor_pair"):
        monkeypatch.setattr(core, name, forbidden)
    workspace = tmp_path/"workspace"
    result = adapter.stage_cna_contract(source, workspace, spec)
    assert result["analysis_started"] is False
    manifest = Path(result["manifest_path"])
    frozen, paths, hashes, _, native = adapter.read_cna_manifest(manifest)
    assert set(hashes) == {"bins", "sample_0", "sample_1"}
    assert frozen.baseline.input_sha256 == hashes["sample_0"]
    assert frozen.queries[0].bin_resource_sha256 == hashes["bins"]
    assert native.is_file() and adapter.cna_task_specs(manifest, workspace)[0]["ready"] is True
    assert initial == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
    assert all(p.parent == manifest.parent for p in paths.values())


def test_normal_task_outputs_marker_privacy_and_complete_cache(tmp_path):
    _, _, workspace, manifest = stage(tmp_path)
    task = adapter.cna_task_specs(manifest, workspace)[0]
    assert task["key"].startswith("method_cna_") and task["ready"]
    output = Path(task["parameters"]["output_dir"])
    result = adapter.run_cna_task(manifest, output)
    assert result["scientific_result_available"] is True
    assert set(p.name for p in map(Path, result["generated_files"])) == adapter.REQUIRED_FILES
    summary = json.loads((output/"summary.json").read_text())
    assert summary["validation_level"] == "V1" and summary["synthetic_engineering_only"]
    assert summary["ctdna_positive"] is summary["cancer_probability"] is summary["clinical_lod"] is None
    assert "synthetic-patient-private" not in "".join(p.read_text() for p in output.iterdir())
    assert adapter.cna_completion_valid(output/".complete.json", manifest, workspace)
    completion = json.loads((output/".complete.json").read_text())
    assert set(completion["artifact_sha256"]) == adapter.REQUIRED_FILES
    with pytest.raises(ValueError, match="new output"):
        adapter.run_cna_task(manifest, output)


def test_neutral_query_is_valid_zero_not_missing_baseline(tmp_path):
    source, spec = configuration(tmp_path)
    rewrite_vector(source, "followup", np.zeros(24))
    workspace = tmp_path/"workspace"
    manifest = Path(adapter.stage_cna_contract(source, workspace, spec)["manifest_path"])
    assert adapter.cna_task_specs(manifest, workspace)[0]["ready"]
    adapter.run_cna_task(manifest, workspace/"result")
    row = json.loads((workspace/"result/results.json").read_text())[0]
    assert row["similarity"] == row["tumor_fraction"] == 0
    assert row["ctdna_positive"] is None


@pytest.mark.parametrize("value", [0, .4])
def test_neutral_or_constant_processed_baseline_not_ready(tmp_path, value):
    source, spec = configuration(tmp_path)
    rewrite_vector(source, "baseline", np.full(24, value))
    workspace = tmp_path/"workspace"
    manifest = Path(adapter.stage_cna_contract(source, workspace, spec)["manifest_path"])
    task = adapter.cna_task_specs(manifest, workspace)[0]
    assert not task["ready"] and "Baseline has no informative" in task["rationale"]
    with pytest.raises(ValueError, match="Baseline has no informative"):
        adapter.run_cna_task(manifest, workspace/"result")
    assert not (workspace/"result").exists()


def test_raw_baseline_nonidentifiable_after_normalization_does_not_publish(tmp_path):
    source, spec = configuration(tmp_path, counts=True)
    rewrite_vector(source, "baseline", np.full(24, 100))
    workspace = tmp_path/"workspace"
    manifest = Path(adapter.stage_cna_contract(source, workspace, spec)["manifest_path"])
    assert adapter.cna_task_specs(manifest, workspace)[0]["ready"]  # Inspect did not fit normalization.
    with pytest.raises(ValueError, match="nonidentifiable after actual"):
        adapter.run_cna_task(manifest, workspace/"result")
    assert not (workspace/"result").exists() and not list(workspace.glob(".*.adapter-*"))


@pytest.mark.parametrize("evolution", ["not_assessed", "suspected_evolution"])
def test_unknown_evolution_is_configured_but_never_ready_or_executed(tmp_path, evolution):
    source, spec = configuration(tmp_path)
    value = spec.model_dump(mode="json"); value["queries"][0]["evolution_review"] = evolution
    spec = adapter.CNAConfiguration.model_validate_json(json.dumps(value))
    workspace = tmp_path/"workspace"
    manifest = Path(adapter.stage_cna_contract(source, workspace, spec)["manifest_path"])
    assert not adapter.cna_task_specs(manifest, workspace)[0]["ready"]
    with pytest.raises(ValueError, match="baseline-clone evolution"):
        adapter.run_cna_task(manifest, workspace/"result")
    assert not (workspace/"result").exists()


@pytest.mark.parametrize("field,value", [("patient_id", None), ("assay_protocol", None), ("molecular_material", "RNA"), ("batch_id", "batch2")])
def test_unknown_or_mismatched_science_cannot_be_inferred(tmp_path, field, value):
    _, spec = configuration(tmp_path)
    payload = spec.model_dump(mode="json"); payload["queries"][0][field] = value
    with pytest.raises(ValueError):
        adapter.CNAConfiguration.model_validate_json(json.dumps(payload))


@pytest.mark.parametrize("mutation", ["relative_traversal", "absolute", "internal_symlink", "hardlink", "wrong_hash", "wrong_bin_hash"])
def test_configuration_paths_aliases_and_hashes_rejected(tmp_path, mutation):
    source, spec = configuration(tmp_path)
    payload = spec.model_dump(mode="json")
    if mutation == "relative_traversal": payload["queries"][0]["input"] = "../source/followup.tsv"
    if mutation == "absolute": payload["queries"][0]["input"] = str(source/"followup.tsv")
    if mutation == "internal_symlink":
        (source/"internal.tsv").symlink_to(source/"followup.tsv"); payload["queries"][0]["input"] = "internal.tsv"
    if mutation == "hardlink":
        (source/"followup.tsv").unlink(); os.link(source/"baseline.tsv", source/"followup.tsv")
    if mutation == "wrong_hash": payload["queries"][0]["input_sha256"] = "c"*64
    if mutation == "wrong_bin_hash": payload["queries"][0]["bin_resource_sha256"] = "c"*64
    spec = adapter.CNAConfiguration.model_validate_json(json.dumps(payload))
    with pytest.raises(ValueError):
        adapter.stage_cna_contract(source, tmp_path/"workspace", spec)
    assert not list((tmp_path/"workspace/method_inputs").glob("*"))


@pytest.mark.parametrize("field,value", [("max_total_bytes", True), ("max_wall_seconds", "60"), ("license_accepted", True)])
def test_strict_typed_configuration_has_no_permission_or_license_escape(tmp_path, field, value):
    _, spec = configuration(tmp_path)
    payload = spec.model_dump(mode="json"); payload[field] = value
    with pytest.raises(ValueError):
        adapter.CNAConfiguration.model_validate_json(json.dumps(payload))


def test_configuration_64kb_and_total_byte_budgets(tmp_path):
    source, spec = configuration(tmp_path)
    payload = spec.model_dump(mode="json"); payload["max_total_bytes"] = 1
    limited = adapter.CNAConfiguration.model_validate_json(json.dumps(payload))
    with pytest.raises(ValueError, match="byte budget"):
        adapter.stage_cna_contract(source, tmp_path/"workspace", limited)
    payload = spec.model_dump(mode="json")
    template = payload["queries"][0]
    payload["queries"] = [{**template, "sample_id": f"q{i}", "draw_id": f"draw{i+2}", "aliquot_id": f"aliquot{i+2}"} for i in range(64)]
    oversized = adapter.CNAConfiguration.model_validate_json(json.dumps(payload))
    assert len(oversized.model_dump_json(indent=2).encode()) > 64000
    with pytest.raises(ValueError, match="64KB"):
        adapter.stage_cna_contract(source, tmp_path/"workspace2", oversized)


def test_configuration_time_budget_and_cancellation_remove_snapshot(tmp_path, monkeypatch):
    source, spec = configuration(tmp_path)
    event = Event(); event.set()
    with pytest.raises(InterruptedError):
        adapter.stage_cna_contract(source, tmp_path/"workspace", spec, cancel_event=event)
    original = adapter.time.monotonic; calls = []
    def elapsed():
        calls.append(1); return original()+(1000 if len(calls) > 1 else 0)
    monkeypatch.setattr(adapter.time, "monotonic", elapsed)
    with pytest.raises(TimeoutError):
        adapter.stage_cna_contract(source, tmp_path/"workspace2", spec)
    assert not list((tmp_path/"workspace2/method_inputs").glob("*"))


@pytest.mark.parametrize("mutation", ["manifest", "native", "receipt", "input"])
def test_controller_snapshot_tampering_not_ready(tmp_path, mutation):
    _, _, workspace, manifest = stage(tmp_path)
    targets = {"manifest": manifest, "native": manifest.parent/"native.input.json", "receipt": manifest.parent/".snapshot.json", "input": manifest.parent/"sample_1.tsv"}
    targets[mutation].write_text("changed")
    assert adapter.cna_task_specs(manifest, workspace)[0]["ready"] is False
    with pytest.raises((ValueError, OSError)):
        adapter.run_cna_task(manifest, workspace/"result")
    assert not (workspace/"result").exists()


def test_symlink_manifest_completion_and_output_rejected(tmp_path):
    _, _, workspace, manifest = stage(tmp_path)
    alias = manifest.parent/"alias.json"; alias.symlink_to(manifest)
    assert not adapter.cna_task_specs(alias, workspace)[0]["ready"]
    output = workspace/"result"; adapter.run_cna_task(manifest, output)
    completion_alias = output/"alias.json"; completion_alias.symlink_to(output/".complete.json")
    assert not adapter.cna_completion_valid(completion_alias, manifest, workspace)
    completion_alias.unlink()
    alias_output = workspace/"output-alias"; alias_output.symlink_to(workspace/"real", target_is_directory=True)
    with pytest.raises(ValueError, match="symlinks"):
        adapter.run_cna_task(manifest, alias_output)


@pytest.mark.parametrize("mutation", ["artifact", "extra", "completion", "input", "parameters"])
def test_completion_cache_detects_every_owned_result_and_input_change(tmp_path, mutation):
    _, _, workspace, manifest = stage(tmp_path)
    output = workspace/"result"; adapter.run_cna_task(manifest, output)
    assert adapter.cna_completion_valid(output/".complete.json", manifest, workspace)
    if mutation == "artifact": (output/"results.json").write_text("[]")
    if mutation == "extra": (output/"unregistered.tsv").write_text("unregistered-content")
    if mutation == "completion": (output/".complete.json").write_text("{}")
    if mutation == "input": (manifest.parent/"sample_1.tsv").write_text("changed")
    if mutation == "parameters":
        payload = json.loads(manifest.read_text()); payload["parameters"]["lasso_lambda"] = .1; manifest.write_text(json.dumps(payload))
    assert not adapter.cna_completion_valid(output/".complete.json", manifest, workspace)


def test_appledouble_sidecar_is_only_ignored_with_matching_primary_and_magic(tmp_path):
    _, _, workspace, manifest = stage(tmp_path)
    output = workspace/"result"; adapter.run_cna_task(manifest, output)
    sidecar = output/"._results.json"; sidecar.write_bytes(b"\x00\x05\x16\x07"+b"metadata")
    assert adapter.cna_completion_valid(output/".complete.json", manifest, workspace)
    sidecar.write_bytes(b"unrecognized")
    assert not adapter.cna_completion_valid(output/".complete.json", manifest, workspace)


@pytest.mark.parametrize("stage_name", ["before", "during", "publish"])
def test_cancel_and_mutated_snapshot_never_publish(tmp_path, stage_name):
    _, _, workspace, manifest = stage(tmp_path)
    output = workspace/"result"; event = Event()
    if stage_name == "before": event.set()
    def callback(message):
        if stage_name == "during" and message["stage"] == "tumor_informed_cna": event.set()
        if stage_name == "publish" and message["stage"] == "cna_task_publish": (manifest.parent/"sample_1.tsv").write_text("changed")
    with pytest.raises((InterruptedError, ValueError)):
        adapter.run_cna_task(manifest, output, cancel_event=event, progress_callback=callback)
    assert not output.exists() and not list(workspace.glob(".*.adapter-*"))


def test_task_time_budget_and_missing_dependency_remain_gates(tmp_path, monkeypatch):
    _, _, workspace, manifest = stage(tmp_path)
    original = adapter.time.monotonic; calls = []
    def elapsed():
        calls.append(1); return original()+(1000 if len(calls) > 1 else 0)
    monkeypatch.setattr(adapter.time, "monotonic", elapsed)
    with pytest.raises(TimeoutError): adapter.run_cna_task(manifest, workspace/"result")
    monkeypatch.setattr(adapter.time, "monotonic", original)
    monkeypatch.setattr(adapter, "find_spec", lambda _: None)
    assert not adapter.cna_task_specs(manifest, workspace)[0]["ready"]


def test_task_publication_forced_exfat_fallback_and_foreign_empty_target(tmp_path, monkeypatch):
    from liquidbiopsy_agent.analysis import publication
    _, _, workspace, manifest = stage(tmp_path)
    monkeypatch.setattr(publication, "_exclusive_rename", lambda *_: False)
    output = workspace/"result"; adapter.run_cna_task(manifest, output)
    assert adapter.cna_completion_valid(output/".complete.json", manifest, workspace)
    foreign = workspace/"foreign"; foreign.mkdir()
    with pytest.raises(ValueError): adapter.run_cna_task(manifest, foreign)
    assert foreign.is_dir() and list(foreign.iterdir()) == []


@pytest.mark.parametrize("kind", ["count", "per_file", "aggregate"])
def test_publication_artifact_budgets_fail_without_completion(tmp_path, monkeypatch, kind):
    _, _, workspace, manifest = stage(tmp_path)
    output = workspace/"result"
    original = adapter._publish
    def oversize(staging, *args, **kwargs):
        if kind == "count":
            for i in range(64): (staging/f"extra{i}.txt").write_text("fixture")
        elif kind == "per_file":
            with (staging/"report.md").open("r+b") as stream: stream.truncate(32*1024**2+1)
        else:
            for i in range(4):
                with (staging/f"large{i}.txt").open("wb") as stream: stream.truncate(32*1024**2)
        return original(staging, *args, **kwargs)
    monkeypatch.setattr(adapter, "_publish", oversize)
    with pytest.raises(ValueError, match="budget"):
        adapter.run_cna_task(manifest, output)
    assert not output.exists() and not list(workspace.glob(".*.adapter-*"))


def test_malformed_numeric_content_is_not_returned_to_agent(tmp_path):
    source, spec = configuration(tmp_path)
    text = (source/"followup.tsv").read_text().replace("-0.04000000000000001", "private-secret-token", 1)
    if text == (source/"followup.tsv").read_text():
        lines = text.splitlines(); fields = lines[1].split("\t"); fields[-1] = "private-secret-token"; lines[1] = "\t".join(fields); text = "\n".join(lines)+"\n"
    (source/"followup.tsv").write_text(text)
    workspace = tmp_path/"workspace"
    manifest = Path(adapter.stage_cna_contract(source, workspace, spec)["manifest_path"])
    task = adapter.cna_task_specs(manifest, workspace)[0]
    assert not task["ready"] and "private-secret-token" not in json.dumps(task)
    with pytest.raises(ValueError) as error:
        adapter.run_cna_task(manifest, workspace/"result")
    assert "private-secret-token" not in str(error.value)

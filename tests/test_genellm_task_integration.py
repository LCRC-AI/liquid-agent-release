from __future__ import annotations

from dataclasses import replace
import gzip
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
from threading import Event
import time

import pytest

from liquidbiopsy_agent.analysis import genellm_task_adapter as adapter


def _fastq(path, sequences, *, mate=None, ids=None):
    names = ids or [f"local_read_{i}" for i in range(len(sequences))]
    text = "".join(f"@{name}{'/' + str(mate) if mate else ''}\n{seq}\n+\n{'I'*len(seq)}\n" for name, seq in zip(names, sequences))
    if path.suffix == ".gz":
        with gzip.open(path, "wt") as stream: stream.write(text)
    else: path.write_text(text)


def _sample(**updates):
    return {"sample_id": "sample1", "patient_id": "patient_private", "draw_id": "draw_private", "aliquot_id": "aliquot_private",
        "read1": {"path": "input.fastq"}, "read_selection": "single_stream", "fastq_quality_kind": "measured_phred33",
        "material": "plasma_cfRNA", "species": "human", "platform": "explicit_synthetic_fixture_platform",
        "library_protocol": "explicit_synthetic_fixture_library", "reference_build": "hg38",
        "preprocessing": "explicit_synthetic_fixture_preprocessing", "strandedness": "unstranded",
        "read_orientation": "stored_read_orientation", "human_mapping": "reviewed_human_mapped",
        "quality_preprocessing": "reviewed", "human_mapping_review_id": "fixture_mapping", "preprocessing_review_id": "fixture_qc", **updates}


def _spec(**updates):
    return adapter.GeneLLMConfiguration.model_validate_json(json.dumps({"source_kind": "synthetic_fixture", "samples": [_sample()], "max_reads": 2, "batch_size": 2, **updates}))


def _registry(path, hashes, monkeypatch):
    path.write_text(json.dumps({"version": 1, "grants": [{"method_id": adapter.METHOD_ID, "purpose": adapter.PURPOSE,
        "grant_id": "ephemeral_test_only", "license": "paper MIT; record CC-BY-4.0; local reference only",
        "resource_sha256": hashes, "reviewed_scope": "unchanged_local_internal_reference_only_no_redistribution_no_clinical_use"}]}))
    path.chmod(0o600); monkeypatch.setenv("LIQUID_AGENT_REVIEWED_RESOURCE_GRANTS", str(path))


@pytest.fixture
def lifecycle(tmp_path, monkeypatch):
    """Tiny explicit lifecycle fixtures, not fake model-conformity evidence."""
    source, curated, workspace = (tmp_path/name for name in ("source", "curated", "workspace"))
    source.mkdir(); curated.mkdir()
    _fastq(source/"input.fastq", ["ACGTACGT", "AAAACCCC"])
    hashes = {}
    for name in adapter.RESOURCE_HASHES:
        payload = ("inert_lifecycle_fixture:"+name).encode(); (curated/name).write_bytes(payload)
        hashes[name] = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(adapter, "RESOURCE_HASHES", hashes)
    _registry(tmp_path/"host-grants.json", hashes, monkeypatch)
    cap = adapter.trusted_genellm_resources(curated, workspace)
    original = adapter._qualified_inputs
    monkeypatch.setattr(adapter, "find_spec", lambda _: object())
    monkeypatch.setattr(adapter, "_qualified_inputs", lambda spec, paths, **kw: original(spec, paths, token_check=False, **kw))
    def no_inference(manifest, destination, spec, budget, **kwargs):
        adapter._cancel(budget)
        rows = []
        for sample in spec.samples:
            counts = [0]*1994; counts[3] = 2
            rows.append({"sample_id": sample.sample_id, "status": "research_representation", "representation": counts,
                "normalized_representation": [count/2 for count in counts], "source_model_scores": {key: 1/6 for key in adapter.SCORE_LABELS} if spec.output_mode == "research_scores" else None,
                "read_statistics": {"candidate_reads": 2, "used_reads": 2, "ambiguous": 0, "short": 0, "sampled_out": 0},
                "input_audit": {"fixture_only": True}, "receipt": {"fixture_only": True, "classifier_executed": False}})
        adapter._json(destination, {"samples": rows, "active_cluster_ids": list(range(1994)), "resource_receipt": {"fixture_only": True}})
        return {"fixture_worker": True}
    monkeypatch.setattr(adapter, "_run_worker", no_inference)
    return source, curated, workspace, cap


def _stage(lifecycle, spec=None):
    source, _, workspace, cap = lifecycle
    result = adapter.stage_genellm_contract(source, workspace, spec or _spec(), trusted_resources=cap)
    return Path(result["manifest_path"])


def test_resource_rights_are_host_only_exact_ephemeral_and_default_blocked(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUID_AGENT_REVIEWED_RESOURCE_GRANTS", str(tmp_path/"absent.json"))
    assert adapter.trusted_genellm_resources(tmp_path, tmp_path/"owner") is None
    with pytest.raises(PermissionError): adapter.stage_genellm_contract(tmp_path, tmp_path/"owner", _spec())
    with pytest.raises(PermissionError): adapter.run_genellm_task(tmp_path/"input.method.json", tmp_path/"out")
    for key in ("research_permission_confirmed", "license_accepted", "trusted_resources"):
        with pytest.raises(ValueError): _spec(**{key: True})
    assert not list(tmp_path.glob("owner/method_inputs/*"))


@pytest.mark.parametrize("mutation", ["expired", "workspace", "hashes", "purpose", "registry"])
def test_exact_host_capability_cannot_be_replayed_or_changed(lifecycle, mutation):
    source, _, workspace, cap = lifecycle
    if mutation == "expired": cap = replace(cap, expires_at=0)
    if mutation == "workspace": cap = replace(cap, workspace_root=workspace.parent/"foreign")
    if mutation == "hashes": cap = replace(cap, resource_hashes=(("voc.pkl", "a"*64),))
    if mutation == "purpose": cap = replace(cap, purpose="clinical")
    if mutation == "registry": Path(os.environ["LIQUID_AGENT_REVIEWED_RESOURCE_GRANTS"]).write_text("{}")
    with pytest.raises(PermissionError): adapter.stage_genellm_contract(source, workspace, _spec(), trusted_resources=cap)
    assert not list(workspace.glob("method_inputs/*"))


def test_owned_snapshot_hashes_fastq_and_all_four_resources_without_inference(lifecycle, monkeypatch):
    source, curated, workspace, cap = lifecycle
    before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for root in (source, curated) for p in root.iterdir()}
    monkeypatch.setattr(adapter, "_run_worker", lambda *_, **__: pytest.fail("Readiness must not infer"))
    manifest = _stage(lifecycle)
    spec, paths, hashes, _, _ = adapter.read_genellm_manifest(manifest)
    assert len(paths) == 5 and all(p.parent == manifest.parent for p in paths.values())
    assert {name: file.sha256 for name, file in spec.resources.items()} == adapter.RESOURCE_HASHES
    task = adapter.genellm_task_specs(manifest, workspace, trusted_resources=cap)[0]
    assert task["ready"] and task["key"].startswith(adapter.TASK_PREFIX)
    assert "trusted_resources" not in task["parameters"] and "host-grants" not in json.dumps(task)
    assert not adapter.genellm_task_specs(manifest, workspace)[0]["ready"]
    assert before == {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for root in (source, curated) for p in root.iterdir()}


@pytest.mark.parametrize("field,value", [("material", "unknown"), ("species", "other"), ("platform", None),
    ("library_protocol", None), ("human_mapping", "unknown"), ("quality_preprocessing", "unknown"), ("strandedness", "unknown")])
def test_unknown_assay_never_invented_for_product_readiness(lifecycle, field, value):
    source, _, workspace, cap = lifecycle
    spec = _spec(samples=[_sample(**{field: value})]); manifest = _stage(lifecycle, spec)
    assert not adapter.genellm_task_specs(manifest, workspace, trusted_resources=cap)[0]["ready"]
    with pytest.raises(ValueError): adapter.run_genellm_task(manifest, workspace/"out", trusted_resources=cap)
    assert not (workspace/"out").exists()


@pytest.mark.parametrize("field", ["platform", "library_protocol", "reference_build", "preprocessing",
    "human_mapping_review_id", "preprocessing_review_id"])
@pytest.mark.parametrize("value", ["unknown", " UNSPECIFIED ", "Not Available", "not_available"])
@pytest.mark.parametrize("output_mode", ["representation", "research_scores"])
def test_exact_unknown_placeholders_never_authorize_observed_assay(lifecycle, field, value, output_mode):
    _, _, workspace, cap = lifecycle
    spec = _spec(source_kind="observed_assay", samples=[_sample(**{field: value})], output_mode=output_mode)
    manifest = _stage(lifecycle, spec)
    assert not adapter.genellm_task_specs(manifest, workspace, trusted_resources=cap)[0]["ready"]
    with pytest.raises(ValueError, match="Actual mapping/QC reviews"):
        adapter.run_genellm_task(manifest, workspace/"out", trusted_resources=cap)
    assert not (workspace/"out").exists()


def test_unknown_words_inside_real_protocol_names_are_not_placeholders(lifecycle):
    _, _, workspace, cap = lifecycle
    manifest = _stage(lifecycle, _spec(samples=[_sample(library_protocol="unknown-transcript depletion protocol v1")]))
    assert adapter.genellm_task_specs(manifest, workspace, trusted_resources=cap)[0]["ready"]


def test_exact_unknown_author_reference_is_representation_only():
    sample = _sample(platform="unknown", library_protocol="unspecified", reference_build="not available",
        preprocessing="NOT_AVAILABLE", human_mapping="released_example_provenance",
        quality_preprocessing="released_example_provenance", fastq_quality_kind="synthetic_container_quality",
        original_example_sha256=adapter.EXAMPLE_HASH, human_mapping_review_id=None, preprocessing_review_id=None)
    spec = _spec(source_kind="author_reference", samples=[sample])
    assert adapter._read_assay(spec.samples[0], spec)["known_assay_fields"] is False
    scored = _spec(source_kind="author_reference", samples=[sample], output_mode="research_scores")
    with pytest.raises(ValueError, match="Unknown reference-example"):
        adapter._read_assay(scored.samples[0], scored)


@pytest.mark.parametrize("content", ["empty", "short", "ambiguous", "duplicate", "lowercase", "quality", "plus", "long", "partial"])
def test_real_fastq_structure_and_eligible_read_gates(lifecycle, content):
    source, _, workspace, cap = lifecycle
    file = source/"input.fastq"
    if content == "empty": file.write_text(" ")
    if content == "short": _fastq(file, ["A", "CC"])
    if content == "ambiguous": _fastq(file, ["AAAAAAN", "CCCCCCN"])
    if content == "duplicate": _fastq(file, ["ACGTACGT", "AAAACCCC"], ids=["same", "same"])
    if content == "lowercase": _fastq(file, ["acgtacgt"])
    if content == "quality": file.write_text("@private_header\nACGTACGT\n+\nII\n")
    if content == "plus": file.write_text("@private_header\nACGTACGT\n+wrong_private_header\nIIIIIIII\n")
    if content == "long": _fastq(file, ["A"*1007])
    if content == "partial": file.write_text("@private_header\nACGTACGT\n+\nIIIIIIII")
    manifest = _stage(lifecycle)
    task = adapter.genellm_task_specs(manifest, workspace, trusted_resources=cap)[0]
    assert not task["ready"] and "private_header" not in json.dumps(task)


@pytest.mark.parametrize("selection", ["read1", "read2"])
def test_paired_fastq_selection_is_explicit_and_mate_ids_checked(lifecycle, selection):
    source, _, workspace, cap = lifecycle
    _fastq(source/"input.fastq", ["ACGTACGT", "AAAACCCC"], mate=1)
    _fastq(source/"mate.fastq.gz", ["GGGGGGGG", "TTTTTTTT"], mate=2)
    spec = _spec(samples=[_sample(read_selection=selection, read2={"path": "mate.fastq.gz"})])
    manifest = _stage(lifecycle, spec); frozen, paths, _, _, _ = adapter.read_genellm_manifest(manifest)
    reads, audit = adapter.read_fastq_prefix(frozen.samples[0], frozen, paths, 0)
    assert reads[0][1] == ("ACGTACGT" if selection == "read1" else "GGGGGGGG")
    assert audit["mates_synchronized_in_inspected_prefix"] and audit["mate_selection"] == selection
    assert adapter.genellm_task_specs(manifest, workspace, trusted_resources=cap)[0]["ready"]
    _fastq(source/"mate.fastq.gz", ["GGGGGGGG", "TTTTTTTT"], mate=2, ids=["different", "local_read_1"])
    another = _stage(lifecycle, spec)
    assert not adapter.genellm_task_specs(another, workspace, trusted_resources=cap)[0]["ready"]


def test_scan_prefix_truncation_and_attention_limits_are_explicit(lifecycle):
    source, _, workspace, cap = lifecycle
    _fastq(source/"input.fastq", ["A"*1006]*4)
    spec = _spec(max_reads=3, max_scan_reads=3, batch_size=3); manifest = _stage(lifecycle, spec)
    frozen, paths, _, _, _ = adapter.read_genellm_manifest(manifest)
    _, audit = adapter.read_fastq_prefix(frozen.samples[0], frozen, paths, 0)
    assert audit["entire_fastq_validated"] is False
    assert not adapter.genellm_task_specs(manifest, workspace, trusted_resources=cap)[0]["ready"]  #3*12*1001² > 32M cells.


@pytest.mark.parametrize("field,value", [("max_reads", 129), ("max_scan_reads", True), ("batch_size", 17),
    ("max_sequence_length", 1007), ("max_wall_seconds", "600"), ("seed", -1), ("max_total_bytes", 1)])
def test_strict_cpu_and_metadata_limits(lifecycle, field, value):
    with pytest.raises(ValueError): _spec(**{field: value})


@pytest.mark.parametrize("mutation", ["traversal", "absolute", "symlink", "hardlink", "wrong_hash", "resource_symlink"])
def test_actual_source_paths_aliases_and_hashes_are_rejected(lifecycle, mutation):
    source, curated, workspace, cap = lifecycle
    sample = _sample()
    if mutation == "traversal": sample["read1"] = {"path": "../source/input.fastq"}
    if mutation == "absolute": sample["read1"] = {"path": str(source/"input.fastq")}
    if mutation == "symlink": (source/"alias.fastq").symlink_to(source/"input.fastq"); sample["read1"] = {"path": "alias.fastq"}
    if mutation == "hardlink": os.link(source/"input.fastq", source/"alias.fastq")
    if mutation == "wrong_hash": sample["read1"] = {"path": "input.fastq", "sha256": "a"*64}
    if mutation == "resource_symlink":
        original = curated/"voc.pkl"; original.rename(curated/"original.pkl"); original.symlink_to(curated/"original.pkl")
    with pytest.raises(ValueError): adapter.stage_genellm_contract(source, workspace, _spec(samples=[sample]), trusted_resources=cap)
    assert not list(workspace.glob("method_inputs/*"))


def _shared_sidecar(output, manifest, workspace):
    marker = json.loads((output/".complete.json").read_text())
    body = {"task_key": adapter.TASK_PREFIX+marker["task_identity"],
        "input_contract": {"path": manifest.relative_to(workspace).as_posix(), "sha256": marker["manifest_sha256"]},
        "files": [{"name": name, "bytes": (output/name).stat().st_size, "sha256": sha} for name, sha in marker["artifact_sha256"].items()]}
    (output/"method_completion.json").write_text(json.dumps(body)); return body


def test_completed_artifacts_plots_privacy_and_valid_shared_sidecar(lifecycle):
    _, _, workspace, cap = lifecycle; manifest = _stage(lifecycle); output = workspace/"result"
    result = adapter.run_genellm_task(manifest, output, trusted_resources=cap)
    assert set(Path(p).name for p in result["generated_files"]) == adapter.BASE_FILES | {"sample_0_read_qc.png"}
    summary = json.loads((output/"summary.json").read_text())
    assert summary["clinical_probability"] is summary["diagnosis"] is None
    all_text = "".join(p.read_text() for p in output.iterdir() if p.suffix != ".png")
    for value in ("patient_private", "draw_private", "aliquot_private", "ACGTACGT", "host-grants.json"):
        assert value not in all_text
    assert adapter.genellm_completion_valid(output/".complete.json", manifest, workspace)
    sidecar = _shared_sidecar(output, manifest, workspace)
    assert adapter.genellm_completion_valid(output/".complete.json", manifest, workspace)
    sidecar["input_contract"]["sha256"] = "f"*64; (output/"method_completion.json").write_text(json.dumps(sidecar))
    assert not adapter.genellm_completion_valid(output/".complete.json", manifest, workspace)


@pytest.mark.parametrize("mutation", ["extra", "plot", "input", "native", "receipt", "result", "sidecar", "manifest_symlink"])
def test_cache_verifies_exact_artifacts_and_frozen_input_lifecycle(lifecycle, mutation):
    _, _, workspace, cap = lifecycle; manifest = _stage(lifecycle); output = workspace/"result"
    adapter.run_genellm_task(manifest, output, trusted_resources=cap)
    if mutation == "extra": (output/"extra.tsv").write_text("unregistered")
    if mutation == "plot": (output/"sample_0_read_qc.png").write_text("not_png")
    if mutation == "input": (manifest.parent/"sample_0_read1.fastq").write_text("changed")
    if mutation == "native": (manifest.parent/"native.input.json").write_text("{}")
    if mutation == "receipt": (manifest.parent/".snapshot.json").write_text("{}")
    if mutation == "result": (output/"representation.tsv").write_text("changed")
    if mutation == "sidecar": (output/"method_completion.json").write_text("{}")
    if mutation == "manifest_symlink":
        alternate = manifest.parent/"alias.json"; alternate.symlink_to(manifest); manifest = alternate
    assert not adapter.genellm_completion_valid(output/".complete.json", manifest, workspace)


def test_cancel_and_changed_owned_input_never_publish(lifecycle):
    _, _, workspace, cap = lifecycle; manifest = _stage(lifecycle)
    event = Event(); event.set()
    with pytest.raises(InterruptedError): adapter.run_genellm_task(manifest, workspace/"out", trusted_resources=cap, cancel_event=event)
    def change(message):
        if message["stage"] == "genellm_publish": (manifest.parent/"sample_0_read1.fastq").write_text("changed")
    with pytest.raises(ValueError): adapter.run_genellm_task(manifest, workspace/"out", trusted_resources=cap, progress_callback=change)
    assert not (workspace/"out").exists() and not list(workspace.glob(".*.adapter-*"))


def test_configuration_cancellation_preserves_originals(lifecycle):
    source, curated, workspace, cap = lifecycle; event = Event(); event.set()
    before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for root in (source, curated) for p in root.iterdir()}
    with pytest.raises(InterruptedError): adapter.stage_genellm_contract(source, workspace, _spec(), trusted_resources=cap, cancel_event=event)
    assert not list(workspace.glob("method_inputs/*"))
    assert before == {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for root in (source, curated) for p in root.iterdir()}


def test_metadata_size_and_missing_cpu_dependencies_remain_gates(lifecycle, monkeypatch):
    _, _, workspace, cap = lifecycle; manifest = _stage(lifecycle)
    original = manifest.read_bytes(); manifest.write_bytes(original+b" "*64000)
    task = adapter.genellm_task_specs(manifest, workspace, trusted_resources=cap)[0]
    assert not task["ready"] and "64 KB" in task["rationale"]
    manifest.write_bytes(original); monkeypatch.setattr(adapter, "find_spec", lambda _: None)
    task = adapter.genellm_task_specs(manifest, workspace, trusted_resources=cap)[0]
    assert not task["ready"] and "dependencies" in task["rationale"]


def test_resources_changing_after_host_review_are_not_snapshotted(lifecycle):
    source, curated, workspace, cap = lifecycle
    (curated/"voc.pkl").write_text("changed")
    with pytest.raises(ValueError, match="SHA256"):
        adapter.stage_genellm_contract(source, workspace, _spec(), trusted_resources=cap)
    assert not list(workspace.glob("method_inputs/*"))


def test_optional_research_scores_are_explicit_and_never_clinical(lifecycle):
    _, _, workspace, cap = lifecycle; manifest = _stage(lifecycle, _spec(output_mode="research_scores"))
    assert adapter.genellm_task_specs(manifest, workspace, trusted_resources=cap)[0]["ready"]
    output = workspace/"result"; adapter.run_genellm_task(manifest, output, trusted_resources=cap)
    body = json.loads((output/"inference.json").read_text())
    assert set(body["samples"][0]["source_model_scores"]) == set(adapter.SCORE_LABELS)
    summary = json.loads((output/"summary.json").read_text())
    assert summary["clinical_probability"] is summary["diagnosis"] is None
    assert "not_unchanged_broken_source_wrapper" in json.loads((output/"provenance.json").read_text())["score_aggregation"]


def test_reference_unknown_assay_and_synthetic_quality_cannot_authorize_scores():
    sample = _sample(platform=None, library_protocol=None, reference_build=None, preprocessing=None, strandedness="unknown",
        human_mapping="released_example_provenance", quality_preprocessing="released_example_provenance",
        fastq_quality_kind="synthetic_container_quality", original_example_sha256=adapter.EXAMPLE_HASH,
        human_mapping_review_id=None, preprocessing_review_id=None)
    spec = _spec(source_kind="author_reference", samples=[sample])
    assert adapter._read_assay(spec.samples[0], spec)["known_assay_fields"] is False
    scored = _spec(source_kind="author_reference", samples=[sample], output_mode="research_scores")
    with pytest.raises(ValueError, match="Unknown reference-example"):
        adapter._read_assay(scored.samples[0], scored)
    other = _spec(samples=[_sample(fastq_quality_kind="synthetic_container_quality")])
    with pytest.raises(ValueError, match="Synthetic FASTQ"):
        adapter._read_assay(other.samples[0], other)


@pytest.mark.parametrize("kind", ["count", "per_file", "aggregate"])
def test_publication_artifact_budgets_never_publish_partial_output(lifecycle, monkeypatch, kind):
    _, _, workspace, cap = lifecycle; manifest = _stage(lifecycle); original = adapter._publish
    def oversized(staging, *args, **kwargs):
        if kind == "count":
            for i in range(64): (staging/f"extra{i}.tsv").write_text("fixture")
        elif kind == "per_file":
            with (staging/"report.md").open("r+b") as stream: stream.truncate(32*1024**2+1)
        else:
            for i in range(4):
                with (staging/f"extra{i}.tsv").open("wb") as stream: stream.truncate(32*1024**2)
        return original(staging, *args, **kwargs)
    monkeypatch.setattr(adapter, "_publish", oversized)
    with pytest.raises(ValueError, match="budget"): adapter.run_genellm_task(manifest, workspace/"out", trusted_resources=cap)
    assert not (workspace/"out").exists() and not list(workspace.glob(".*.adapter-*"))


def test_existing_outputs_and_exfat_fallback_preserve_history(lifecycle, monkeypatch):
    from liquidbiopsy_agent.analysis import publication
    _, _, workspace, cap = lifecycle; manifest = _stage(lifecycle); output = workspace/"out"
    monkeypatch.setattr(publication, "_exclusive_rename", lambda *_: False)
    adapter.run_genellm_task(manifest, output, trusted_resources=cap)
    assert adapter.genellm_completion_valid(output/".complete.json", manifest, workspace)
    original = (output/".complete.json").read_bytes()
    with pytest.raises(ValueError): adapter.run_genellm_task(manifest, output, trusted_resources=cap)
    assert original == (output/".complete.json").read_bytes()


def test_only_verified_appledouble_sidecars_are_ignored(lifecycle):
    _, _, workspace, cap = lifecycle; manifest = _stage(lifecycle); output = workspace/"out"
    adapter.run_genellm_task(manifest, output, trusted_resources=cap)
    sidecar = output/"._read_qc.tsv"; sidecar.write_bytes(b"\x00\x05\x16\x07"+b"metadata")
    assert adapter.genellm_completion_valid(output/".complete.json", manifest, workspace)
    sidecar.write_text("unrecognized")
    assert not adapter.genellm_completion_valid(output/".complete.json", manifest, workspace)


def _sleeping_worker(send, event, manifest, destination):
    time.sleep(30)


def _memory_worker(send, event, manifest, destination):
    memory = bytearray(512*1024**2)
    send.send({"fixture_allocated_bytes": len(memory)})
    time.sleep(30)


@pytest.mark.skipif(os.name != "posix", reason="Bounded POSIX RSS profile only; no Windows enforcement claim.")
@pytest.mark.parametrize("kind", ["cancel", "timeout", "rss"])
def test_actual_spawn_worker_is_stopped_on_cancel_deadline_or_rss(tmp_path, monkeypatch, kind):
    before = {p.pid for p in mp.active_children()}
    spec = _spec(max_rss_bytes=512*1024**2, max_wall_seconds=10.)
    monkeypatch.setattr(adapter, "_worker", _memory_worker if kind == "rss" else _sleeping_worker)
    event = Event(); budget = adapter._WallBudget(event, .3 if kind == "timeout" else 10.)
    def cancel(_): event.set()
    expected = MemoryError if kind == "rss" else TimeoutError if kind == "timeout" else InterruptedError
    with pytest.raises(expected): adapter._run_worker(tmp_path/"manifest", tmp_path/"worker.json", spec, budget, progress_callback=cancel if kind == "cancel" else None)
    assert {p.pid for p in mp.active_children()} <= before
    assert not (tmp_path/"worker.json").exists()


def test_actual_released_example_prefix_and_resources_task_reference(tmp_path, monkeypatch):
    n14_env = os.environ.get("LIQUID_GENELLM_N14_ROOT")
    if not n14_env: pytest.skip("Explicit reviewed original N14 resource root is required for real CPU integration.")
    pytest.importorskip("torch")
    from liquidbiopsy_agent.analysis import cfrna_genellm as core
    from liquidbiopsy_agent.analysis.genellm_serialization import read_example_prefix
    curated = Path(n14_env); source = tmp_path/"source"; source.mkdir(); workspace = tmp_path/"workspace"
    values, prefix = read_example_prefix(curated/"P0230523001003_1_1.pickle.gz", expected_sha256=adapter.EXAMPLE_HASH, max_reads=2)
    _fastq(source/"input.fastq", values)
    fastq_hash = hashlib.sha256((source/"input.fastq").read_bytes()).hexdigest()
    derivation = {"original_example_sha256": adapter.EXAMPLE_HASH, "fastq_sha256": fastq_hash, "prefix_read_count": len(values),
        "synthetic_container_quality": True, "entire_original_sample_decoded": False, "orientation": "stored_read_orientation"}
    (source/"derivation.json").write_text(json.dumps(derivation))
    _registry(tmp_path/"host-grants.json", dict(adapter.RESOURCE_HASHES), monkeypatch)
    cap = adapter.trusted_genellm_resources(curated, workspace)
    sample = _sample(platform=None, library_protocol=None, reference_build=None, preprocessing=None, strandedness="unknown",
        human_mapping="released_example_provenance", quality_preprocessing="released_example_provenance",
        human_mapping_review_id=None, preprocessing_review_id=None, original_example_sha256=adapter.EXAMPLE_HASH,
        fastq_quality_kind="synthetic_container_quality", derivation={"path": "derivation.json"})
    spec = _spec(source_kind="author_reference", samples=[sample]); before = {name: hashlib.sha256((curated/name).read_bytes()).hexdigest() for name in adapter.RESOURCE_HASHES}
    result = adapter.stage_genellm_contract(source, workspace, spec, trusted_resources=cap); manifest = Path(result["manifest_path"])
    assert adapter.genellm_task_specs(manifest, workspace, trusted_resources=cap)[0]["ready"]
    output = workspace/"result"; adapter.run_genellm_task(manifest, output, trusted_resources=cap)
    body = json.loads((output/"inference.json").read_text()); row = body["samples"][0]
    assert row["read_statistics"]["used_reads"] == 2 and row["source_model_scores"] is None
    assert row["receipt"]["classifier_executed"] is False
    assert row["input_audit"]["known_assay_fields"] is False and row["input_audit"]["fastq_quality_kind"] == "synthetic_container_quality"
    assert body["resource_receipt"]["hashes"] == before == adapter.RESOURCE_HASHES
    assert body["resource_receipt"]["worker_cpu_intraop_threads"] == body["resource_receipt"]["worker_cpu_interop_threads"] == 1
    assert body["resource_receipt"]["classifier_parameter_tensors_forward_used"] == 0
    assert adapter.genellm_completion_valid(output/".complete.json", manifest, workspace)
    # Same source core, reads, stored order and exact batch layout: no whole-assay or calibration claim.
    resources = core.load_released_resources(curated, research_permission_confirmed=True, timeout_seconds=300.)
    direct = core.infer_sample([core.GeneLLMRead(f"local_read_{i}", seq, True, True) for i, seq in enumerate(values)], resources,
        assay=core.GeneLLMAssay("plasma_cfRNA", "human", "unknown_public_example_platform", "unknown_public_example_library",
            "unknown_public_example_reference", "unknown_public_example_preprocessing", "stored_read_orientation"), max_reads=2, batch_size=2)
    assert row["representation"] == direct.representation.tolist()
    assert row["normalized_representation"] == direct.normalized_representation.tolist()
    assert before == {name: hashlib.sha256((curated/name).read_bytes()).hexdigest() for name in adapter.RESOURCE_HASHES}
    frozen, _, _, _, _ = adapter.read_genellm_manifest(manifest)
    scored = json.loads(spec.model_dump_json()); scored["output_mode"] = "research_scores"
    scored_manifest = Path(adapter.stage_genellm_contract(source, workspace, adapter.GeneLLMConfiguration.model_validate_json(json.dumps(scored)), trusted_resources=cap)["manifest_path"])
    assert not adapter.genellm_task_specs(scored_manifest, workspace, trusted_resources=cap)[0]["ready"]
    receipt_path = os.environ.get("LIQUID_GENELLM_INTEGRATION_RECEIPT")
    if receipt_path:
        summary = json.loads((output/"summary.json").read_text())
        Path(receipt_path).write_text(json.dumps({"original_example_sha256": adapter.EXAMPLE_HASH, "derivation": derivation, "prefix_receipt": prefix,
            "resource_hashes": before, "used_reads": 2, "representation_exact_equal_to_frozen_core": True,
            "normalized_representation_exact_equal": True, "classifier_executed": False,
            "resource_tensors_checked": body["resource_receipt"], "worker": summary["worker"], "status": "bounded_author_reference_not_full_assay",
            "clinical_validation": False, "raw_sequences_recorded": False}, indent=2)+"\n")

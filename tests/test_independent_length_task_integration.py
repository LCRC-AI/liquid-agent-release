from __future__ import annotations

from dataclasses import replace
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis import independent_length_task_adapter as adapter
from liquidbiopsy_agent.analysis import independent_length_model as persistence
from liquidbiopsy_agent.methods.resource_access import REVIEWED_PURPOSES, reviewed_resource_grant


REGION = os.environ.get("LIQUID_INDEPENDENT_LENGTH_REGION")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def configuration():
    ids = [f"{i:03d}" for i in range(10)]
    return adapter.IndependentLengthConfiguration.model_validate({
        "version": 1, "method_id": adapter.METHOD_ID, "resource_kind": "project_independent_trained_length_regressor",
        "operation": "train", "source_kind": "synthetic_reference", "assay": "cfdna", "specimen_type": "plasma",
        "molecular_material": "cell_free_DNA", "representation": "region_filtered_fragment_length_counts",
        "feature_policy": "Fragle_3212220151_51_400_positive_TLEN", "genome_build": "hg19",
        "platform": "Synthetic count-contract engineering fixture", "library_protocol": "Synthetic fixture, not real plasma assay",
        "value_scale": "integer_fragment_counts", "length_units": "bp",
        "feature_generation_provenance": "SYNTHETIC table with exact acquired original region resource, not actual BAM extraction",
        "counts": {"path": "counts.csv"}, "registration": {"path": "registration.csv"}, "regions": {"path": "regions.csv"},
        "labels": {"path": "labels.csv"}, "label_units": "fraction", "reference_method": "physical_dilution",
        "label_provenance": "SYNTHETIC independent dilution-reference engineering fixture, no empirical TF training/performance",
        "training_ids": ids[:8], "validation_ids": ids[8:], "epochs": 12, "width": 8, "learning_rate": .01,
        "seed": 123, "max_wall_seconds": 60.})


def dataset(root):
    pytest.importorskip("torch")
    if not REGION or not Path(REGION).is_file():
        pytest.skip("Exact previously acquired N15 hg19 region table not available; no download authorized.")
    from liquidbiopsy_agent.analysis.fragment_length_tumor_fraction import ORIGINAL_HASHES
    assert sha(REGION) == ORIGINAL_HASHES["hg19_regions"]
    source = root / "source"; workspace = root / "workspace"
    source.mkdir(); workspace.mkdir()
    shutil.copyfile(REGION, source / "regions.csv")
    ids = [f"{i:03d}" for i in range(10)]; subjects = [f"subject_{i}" for i in range(10)]
    counts = np.stack([np.round(2000 + 20000 * np.exp(-((np.arange(350) - 100 - i * 5) / 25) ** 2)).astype(np.int64) for i in range(10)])
    pd.DataFrame(counts, columns=[f"length_{n}" for n in range(51, 401)]).assign(sample_id=ids).set_index("sample_id").to_csv(source / "counts.csv")
    pd.DataFrame({"sample_id": ids, "subject_id": subjects}).to_csv(source / "registration.csv", index=False)
    pd.DataFrame({"sample_id": ids, "subject_id": subjects, "tumor_fraction": np.linspace(.05, .5, 10),
                  "reference_standard_error": np.full(10, .001)}).to_csv(source / "labels.csv", index=False)
    spec = adapter.IndependentLengthConfiguration.model_validate({
        "version": 1, "method_id": adapter.METHOD_ID, "resource_kind": "project_independent_trained_length_regressor",
        "operation": "train", "source_kind": "synthetic_reference", "assay": "cfdna", "specimen_type": "plasma",
        "molecular_material": "cell_free_DNA", "representation": "region_filtered_fragment_length_counts",
        "feature_policy": "Fragle_3212220151_51_400_positive_TLEN", "genome_build": "hg19",
        "platform": "Synthetic count-contract engineering fixture", "library_protocol": "Synthetic fixture, not real plasma assay",
        "value_scale": "integer_fragment_counts", "length_units": "bp",
        "feature_generation_provenance": "SYNTHETIC table with exact acquired original region resource, not actual BAM extraction",
        "counts": {"path": "counts.csv"}, "registration": {"path": "registration.csv"}, "regions": {"path": "regions.csv"},
        "labels": {"path": "labels.csv"}, "label_units": "fraction", "reference_method": "physical_dilution",
        "label_provenance": "SYNTHETIC independent dilution-reference engineering fixture, no empirical TF training/performance",
        "training_ids": ids[:8], "validation_ids": ids[8:], "epochs": 12, "width": 8, "learning_rate": .01,
        "seed": 123, "max_wall_seconds": 60.})
    return source, workspace, spec


def cap_for(source, workspace, spec, *, purpose=None):
    paths = adapter._paths(source, spec, workspace)
    hashes = {role: sha(path) for role, path in paths.items()}
    hashes["configuration"] = hashlib.sha256(persistence._json_bytes(spec.model_dump())).hexdigest()
    purpose = purpose or (adapter.TRAIN_PURPOSE if spec.operation == "train" else adapter.INFER_PURPOSE)
    registry = workspace / ("test-host-grants-" + uuid4().hex + ".json")
    registry.write_text(json.dumps({"version": 1, "grants": [{"method_id": adapter.METHOD_ID,
        "purpose": purpose, "grant_id": "synthetic-engineering-" + uuid4().hex,
        "license": "Synthetic fixture only; exact NC-SA region bytes reviewed for private engineering test, no redistribution/clinical use",
        "resource_sha256": hashes, "reviewed_scope": REVIEWED_PURPOSES[purpose][1]}]}))
    registry.chmod(0o600)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("LIQUID_AGENT_REVIEWED_RESOURCE_GRANTS", str(registry.resolve()))
        grant = reviewed_resource_grant(adapter.METHOD_ID, hashes, purpose=purpose)
    assert grant is not None
    now = time.time()
    return adapter.TrustedIndependentLengthResources(grant, source.resolve(), workspace.resolve(), now - .01, now + 599.)


def stage(source, workspace, spec, cap):
    return Path(adapter.stage_independent_length_contract(source, workspace, spec, trusted_resources=cap)["manifest_path"])


def fresh_spec(spec, **updates):
    return adapter.IndependentLengthConfiguration.model_validate({**spec.model_dump(), **updates})


@pytest.fixture
def material(tmp_path):
    return dataset(tmp_path)


def test_new_schema_import_is_lightweight_and_never_imports_torch():
    code = "import sys; from liquidbiopsy_agent.analysis import independent_length_task_adapter; assert 'torch' not in sys.modules"
    subprocess.run([sys.executable, "-B", "-c", code], env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                   capture_output=True, text=True, check=True, timeout=20)


@pytest.mark.parametrize("field,value", [("platform", "unknown"), ("library_protocol", "NOT_AVAILABLE"),
    ("genome_build", "unknown"), ("molecular_material", "unknown"), ("specimen_type", "serum"),
    ("value_scale", "normalized_probability"), ("label_units", "percent"), ("reference_method", "Fragle_prediction"),
    ("rights_acknowledged", True), ("model_directory", "HT")])
def test_scientific_json_cannot_invent_assay_labels_or_rights(configuration, field, value):
    with pytest.raises(ValueError): fresh_spec(configuration, **{field: value})


@pytest.mark.parametrize("field,value", [("epochs", 201), ("max_wall_seconds", 601.), ("max_worker_rss_bytes", 255 * 1024**2),
    ("training_ids", ["000"] * 8), ("validation_ids", ["000", "008"]), ("feature_indices", [1, 1]), ("seed", True)])
def test_configuration_strict_resource_and_split_bounds(configuration, field, value):
    with pytest.raises(ValueError): fresh_spec(configuration, **{field: value})


@pytest.mark.parametrize("change", ["none", "original", "expired", "foreign_root", "wrong_hash", "changed_config"])
def test_host_scope_purpose_actual_roles_roots_and_configuration_fail_closed(material, change):
    source, workspace, spec = material
    cap = cap_for(source, workspace, spec, purpose="internal_original_conformity" if change == "original" else None)
    if change == "none": cap = None
    elif change == "expired": cap = replace(cap, issued_at=time.time() - 600, expires_at=time.time() - 1)
    elif change == "foreign_root": cap = replace(cap, workspace_root=source)
    elif change == "wrong_hash": cap = replace(cap, grant=replace(cap.grant, resource_sha256=(("counts", "a" * 64),)))
    elif change == "changed_config": spec = fresh_spec(spec, seed=456)
    with pytest.raises(PermissionError): stage(source, workspace, spec, cap)
    assert not list(workspace.glob("method_inputs/independent_length_*"))


@pytest.mark.parametrize("change", ["subject_leak", "label_subject", "counts_ids", "fractional_counts", "nonfinite_counts",
    "negative_counts", "no_total", "bad_region", "unknown_subject", "duplicate_registration", "bad_label", "model_labels", "missing_split"])
def test_actual_tables_and_regions_not_directory_presence_determine_readiness(material, change):
    source, workspace, spec = material
    if change in {"subject_leak", "unknown_subject", "duplicate_registration"}:
        frame = pd.read_csv(source / "registration.csv", dtype=str)
        if change == "subject_leak": frame.loc[9, "subject_id"] = frame.loc[0, "subject_id"]
        elif change == "unknown_subject": frame.loc[9, "subject_id"] = "unknown"
        else: frame.loc[9, "sample_id"] = frame.loc[0, "sample_id"]
        frame.to_csv(source / "registration.csv", index=False)
    elif change in {"label_subject", "bad_label", "model_labels"}:
        frame = pd.read_csv(source / "labels.csv", dtype={"sample_id": str, "subject_id": str})
        if change == "label_subject": frame.loc[0, "subject_id"] = "other"
        elif change == "bad_label": frame.loc[0, "tumor_fraction"] = 10.
        else: frame.rename(columns={"tumor_fraction": "raw_prediction"}, inplace=True)
        frame.to_csv(source / "labels.csv", index=False)
    elif change == "bad_region": (source / "regions.csv").write_text("chrom,start,end\nchr1,1,2\n")
    elif change == "missing_split": spec = fresh_spec(spec, validation_ids=["008", "absent"])
    else:
        frame = pd.read_csv(source / "counts.csv", dtype={"sample_id": str})
        if change == "counts_ids": frame.loc[0, "sample_id"] = "different"
        elif change == "no_total": frame.iloc[0, 1:] = 0
        else:
            frame["length_51"] = frame["length_51"].astype(float)
            frame.loc[0, "length_51"] = {"fractional_counts": .5, "nonfinite_counts": float("inf"), "negative_counts": -1}[change]
        frame.to_csv(source / "counts.csv", index=False)
    cap = cap_for(source, workspace, spec)
    with pytest.raises(ValueError): stage(source, workspace, spec, cap)
    assert not list(workspace.glob("method_inputs/independent_length_*"))


@pytest.mark.parametrize("change", ["symlink", "hardlink", "traversal", "absolute", "alias", "oversize"])
def test_raw_source_aliases_and_budgets_are_rejected_before_snapshot(material, change):
    source, workspace, spec = material
    if change == "symlink":
        path = source / "labels.csv"; other = source / "labels-real.csv"; path.rename(other); path.symlink_to(other)
    elif change == "hardlink": os.link(source / "labels.csv", source / "alias.csv")
    elif change == "traversal": spec = fresh_spec(spec, labels={"path": "../outside.csv"})
    elif change == "absolute": spec = fresh_spec(spec, labels={"path": str(source / "labels.csv")})
    elif change == "alias": spec = fresh_spec(spec, labels={"path": "counts.csv"})
    else: (source / "labels.csv").write_bytes(b"x" * (4 * 1024**2 + 1))
    with pytest.raises(ValueError): adapter._paths(source, spec, workspace)


def test_readiness_reads_actual_material_without_fit_or_forward_and_freezes_inputs(material, monkeypatch):
    source, workspace, spec = material; cap = cap_for(source, workspace, spec)
    from liquidbiopsy_agent.analysis import fragment_length_tumor_fraction as core
    def forbidden(*args, **kwargs): raise AssertionError("Readiness must not fit or predict")
    monkeypatch.setattr(core, "fit_independent_length_regressor", forbidden)
    monkeypatch.setattr(core, "predict_independent_length_regressor", forbidden)
    before = {name: sha(source / name) for name in ("counts.csv", "registration.csv", "labels.csv", "regions.csv")}
    manifest = stage(source, workspace, spec, cap)
    task = adapter.independent_length_task_specs(manifest, workspace, trusted_resources=cap)[0]
    assert task["ready"] and task["key"].startswith("method_length_own_")
    assert not adapter.independent_length_task_specs(manifest, workspace)[0]["ready"]
    _, paths, hashes, _ = adapter.read_independent_length_task_manifest(manifest, workspace, trusted_resources=cap)
    assert all(path.stat().st_mode & 0o222 == 0 for path in paths.values())
    assert {name: sha(source / name) for name in before} == before
    assert [row["sample_id"] for row in pd.read_csv(paths["registration"], dtype=str).to_dict("records")] == [f"{i:03d}" for i in range(10)]
    assert set(hashes) == {"counts", "registration", "labels", "regions"}


def test_rewritten_manifest_and_snapshot_cannot_escape_reviewed_configuration(material):
    source, workspace, spec = material; cap = cap_for(source, workspace, spec)
    manifest = stage(source, workspace, spec, cap)
    body = json.loads(manifest.read_bytes()); body["epochs"] += 1; manifest.write_bytes(persistence._json_bytes(body))
    receipt_path = manifest.parent / ".snapshot.json"; receipt = json.loads(receipt_path.read_bytes())
    receipt["manifest_sha256"] = sha(manifest); receipt["original_configuration"]["epochs"] += 1
    receipt["configuration_sha256"] = hashlib.sha256(persistence._json_bytes(receipt["original_configuration"])).hexdigest()
    receipt_path.write_bytes(persistence._json_bytes(receipt))
    with pytest.raises(PermissionError): adapter.read_independent_length_task_manifest(manifest, workspace, trusted_resources=cap)
    with pytest.raises(ValueError): adapter.read_independent_length_task_manifest(manifest, source, trusted_resources=cap)


@pytest.fixture(scope="module")
def lifecycle(tmp_path_factory):
    root = tmp_path_factory.mktemp("own-length-actual-worker")
    source, workspace, spec = dataset(root); cap = cap_for(source, workspace, spec)
    manifest = stage(source, workspace, spec, cap)
    output = workspace / "analysis/methods/own_training"
    result = adapter.run_independent_length_task(manifest, output, workspace, trusted_resources=cap)
    (root / "actual-worker-return.json").write_bytes(persistence._json_bytes(result))
    return root, source, workspace, spec, cap, manifest, output, result


def test_actual_spawn_training_persistence_and_inference_never_promote_synthetic_scores(lifecycle):
    root, source, workspace, spec, cap, manifest, output, result = lifecycle
    assert result["validation_level"] == "V1" and not result["scientific_result_available"]
    assert result["worker_peak_rss_bytes"] > 0 and not result["original_Fragle_weights_used"]
    assert adapter.independent_length_completion_valid(manifest, output, workspace, trusted_resources=cap)
    persisted = persistence.inspect_independent_length_model(output)
    assert set(persisted["manifest"].input_sha256) == {"counts", "registration", "labels", "regions"}
    assert persisted["manifest"].diagnostics["reference_uncertainty_supplied"] is True
    assert persisted["manifest"].diagnostics["reference_uncertainty_propagated"] is False
    inference = root / "inference"; inference.mkdir()
    for name in ("counts.csv", "registration.csv", "regions.csv"): shutil.copyfile(source / name, inference / name)
    shutil.copytree(output, inference / "model")
    config = spec.model_dump(); config.update(operation="infer", model_directory="model", model_manifest_sha256=result["model_manifest_sha256"],
        labels=None, label_units=None, reference_method=None, label_provenance=None, training_ids=None, validation_ids=None)
    inferspec = adapter.IndependentLengthConfiguration.model_validate(config)
    infercap = cap_for(inference, workspace, inferspec)
    with pytest.raises(PermissionError): stage(inference, workspace, inferspec, cap)
    infermanifest = stage(inference, workspace, inferspec, infercap)
    inferout = workspace / "analysis/methods/own_inference"
    inferred = adapter.run_independent_length_task(infermanifest, inferout, workspace, trusted_resources=infercap)
    (root / "actual-inference-return.json").write_bytes(persistence._json_bytes(inferred))
    frame = pd.read_csv(inferout / "predictions.csv", dtype={"sample_id": str})
    assert frame.tumor_fraction_estimate.isna().all() and set(frame.status) == {"synthetic_engineering_only"}
    assert not inferred["scientific_result_available"] and inferred["point_estimates_available"] == 0
    from liquidbiopsy_agent.analysis import fragment_length_tumor_fraction as core
    restored = persistence.load_independent_length_model(output, result["model_manifest_sha256"])
    counts = pd.read_csv(inference / "counts.csv", dtype={"sample_id": str})
    direct = core.predict_independent_length_regressor(restored, counts.iloc[:, 1:].to_numpy(), sample_ids=counts.sample_id.tolist())
    np.testing.assert_allclose(frame.raw_prediction, direct.raw_prediction, rtol=0, atol=1e-15)
    assert adapter.independent_length_completion_valid(infermanifest, inferout, workspace, trusted_resources=infercap)
    assert set(p.name for p in inferout.iterdir()) == adapter.INFERENCE_ARTIFACTS | {".complete.json"}
    assert not list((workspace / "analysis/methods").glob(".*.worker-*"))
    assert not multiprocessing.active_children()


def sidecar(output, manifest, workspace):
    receipt = json.loads((output / ".complete.json").read_bytes())
    body = {"task_key": "method_length_own_" + receipt["task_identity"],
        "input_contract": {"path": manifest.relative_to(workspace).as_posix(), "sha256": receipt["manifest_sha256"]},
        "files": [{"name": name, "bytes": (output / name).stat().st_size, "sha256": digest} for name, digest in sorted(receipt["artifact_sha256"].items())]}
    (output / "method_completion.json").write_bytes(persistence._json_bytes(body))


def test_same_workspace_training_sidecar_is_exactly_bound_and_unmatched_sidecar_rejected(lifecycle):
    _, _, workspace, _, cap, manifest, output, _ = lifecycle
    sidecar(output, manifest, workspace)
    try:
        assert adapter.independent_length_completion_valid(manifest, output, workspace, trusted_resources=cap)
        persistence.inspect_independent_length_model(output, completion_context=(manifest, workspace))
        with pytest.raises(ValueError): persistence.inspect_independent_length_model(output)
        body = json.loads((output / "method_completion.json").read_bytes()); body["input_contract"]["sha256"] = "a" * 64
        (output / "method_completion.json").write_bytes(persistence._json_bytes(body))
        assert not adapter.independent_length_completion_valid(manifest, output, workspace, trusted_resources=cap)
    finally:
        (output / "method_completion.json").unlink()


def owned_inference_spec(spec, model, manifest, workspace, model_sha):
    body = spec.model_dump(); body.update(operation="infer", model_directory="owned:" + model.relative_to(workspace).as_posix(),
        model_manifest_sha256=model_sha, model_owner_manifest={"path": "owned:" + manifest.relative_to(workspace).as_posix()},
        labels=None, label_units=None, reference_method=None, label_provenance=None, training_ids=None, validation_ids=None)
    return adapter.IndependentLengthConfiguration.model_validate(body)


def test_same_source_workbench_uses_actual_owned_training_output_without_copying_to_source(lifecycle):
    _, source, workspace, spec, _, manifest, model, result = lifecycle
    sidecar(model, manifest, workspace)
    try:
        infer = owned_inference_spec(spec, model, manifest, workspace, result["model_manifest_sha256"])
        cap = cap_for(source, workspace, infer)
        staged = stage(source, workspace, infer, cap)
        task = adapter.independent_length_task_specs(staged, workspace, trusted_resources=cap)[0]
        assert task["ready"] and "liquid-agent length-model" in task["command_preview"]
        output = workspace / "analysis/methods/same_source_own_inference"
        actual = adapter.run_independent_length_task(staged, output, workspace, trusted_resources=cap)
        assert actual["source_kind"] == "synthetic_reference" and not actual["scientific_result_available"]
        assert actual["resource_kind"] == "project_independent_trained_length_regressor"
        assert not (source / "model").exists()
        assert adapter.independent_length_completion_valid(staged, output, workspace, trusted_resources=cap)
    finally:
        (model / "method_completion.json").unlink()


@pytest.mark.parametrize("change", ["missing_sha", "stale_sha", "missing_owner", "traversal_model", "traversal_owner", "foreign_workspace", "wrong_owner", "raw_owned_counts"])
def test_owned_models_require_exact_same_owner_immutable_training_binding(lifecycle, change):
    _, source, workspace, spec, _, manifest, model, result = lifecycle
    infer = owned_inference_spec(spec, model, manifest, workspace, result["model_manifest_sha256"])
    if change == "missing_sha": infer = fresh_spec(infer, model_manifest_sha256=None)
    elif change == "stale_sha": infer = fresh_spec(infer, model_manifest_sha256="a" * 64)
    elif change == "missing_owner": infer = fresh_spec(infer, model_owner_manifest=None)
    elif change == "traversal_model": infer = fresh_spec(infer, model_directory="owned:analysis/methods/../../../outside")
    elif change == "traversal_owner": infer = fresh_spec(infer, model_owner_manifest={"path": "owned:method_inputs/../../outside"})
    elif change == "foreign_workspace": workspace = source
    elif change == "wrong_owner":
        other = manifest.parent / "other-training.method.json"
        body = json.loads(manifest.read_bytes()); body["seed"] += 1; other.write_bytes(persistence._json_bytes(body))
        infer = fresh_spec(infer, model_owner_manifest={"path": "owned:" + other.relative_to(workspace).as_posix()})
    else: infer = fresh_spec(infer, counts={"path": "owned:method_inputs/counts.csv"})
    with pytest.raises((ValueError, OSError)): adapter._paths(source, infer, workspace)


@pytest.mark.parametrize("field,value", [("source_kind", "observed_research"), ("platform", "A different platform"),
                                       ("library_protocol", "A different library protocol")])
def test_inference_cannot_reclassify_synthetic_model_or_silently_transfer_assay(lifecycle, field, value):
    _, source, workspace, spec, _, manifest, model, result = lifecycle
    infer = owned_inference_spec(spec, model, manifest, workspace, result["model_manifest_sha256"])
    changed = fresh_spec(infer, **{field: value}); cap = cap_for(source, workspace, changed)
    with pytest.raises(ValueError, match="no silent domain transfer"):
        stage(source, workspace, changed, cap)


@pytest.mark.parametrize("change", ["source_kind", "counts_hash", "split", "label_provenance", "normalization", "label_range"])
def test_self_rehashed_model_cannot_rewrite_actual_owner_sources_or_parameters(lifecycle, change):
    _, _, workspace, _, cap, manifest, original, _ = lifecycle
    output = workspace / "analysis/methods" / ("tamper_" + change); shutil.copytree(original, output)
    body = json.loads((output / "model.json").read_bytes())
    if change == "source_kind": body["source_kind"] = "observed_research"
    elif change == "counts_hash": body["input_sha256"]["counts"] = "a" * 64
    elif change == "split": body["diagnostics"]["training_ids"] = list(reversed(body["diagnostics"]["training_ids"]))
    elif change == "label_provenance": body["diagnostics"]["label_provenance"] = "A replaced independent reference declaration"
    elif change == "normalization":
        path = output / "normalization_mean.npy"; value = np.load(path, allow_pickle=False); value[0] += .01; np.save(path, value, allow_pickle=False)
    else: body["diagnostics"]["training_label_range"] = [0., 1.]
    body["array_sha256"] = {name: sha(output / name) for name in persistence.ARRAYS}
    (output / "model.json").write_bytes(persistence._json_bytes(body))
    completion = json.loads((output / ".complete.json").read_bytes())
    completion["model_manifest_sha256"] = sha(output / "model.json")
    completion["artifact_sha256"] = {name: sha(output / name) for name in persistence.ARTIFACTS}
    (output / ".complete.json").write_bytes(persistence._json_bytes(completion))
    persistence.inspect_independent_length_model(output)  # Structurally self-consistent is insufficient.
    assert not adapter.independent_length_completion_valid(manifest, output, workspace, trusted_resources=cap)


def test_worker_cancel_deadline_rss_and_foreign_existing_output_leave_no_publish(material):
    source, workspace, base = material
    for mode in ("cancel", "deadline", "rss"):
        spec = fresh_spec(base, max_wall_seconds=2. if mode == "deadline" else 60.,
            max_worker_rss_bytes=256 * 1024**2 if mode == "rss" else 2 * 1024**3)
        cap = cap_for(source, workspace, spec); manifest = stage(source, workspace, spec, cap)
        output = workspace / "analysis/methods" / mode
        event = threading.Event()
        callback = (lambda value: event.set() if value["stage"] == "worker_started" else None) if mode == "cancel" else None
        error = {"cancel": InterruptedError, "deadline": TimeoutError, "rss": MemoryError}[mode]
        with pytest.raises(error): adapter.run_independent_length_task(manifest, output, workspace,
            trusted_resources=cap, cancel_event=event, progress_callback=callback)
        assert not output.exists() and not multiprocessing.active_children()
        assert not list(output.parent.glob(".*.worker-*"))
    manifest = stage(source, workspace, base, cap_for(source, workspace, base))
    existing = workspace / "analysis/methods/existing"; existing.mkdir(); (existing / "keep").write_text("unchanged")
    with pytest.raises(ValueError): adapter.run_independent_length_task(manifest, existing, workspace)
    with pytest.raises(ValueError): adapter.run_independent_length_task(manifest, source / "foreign", workspace)
    assert (existing / "keep").read_text() == "unchanged"


def test_actual_worker_rechecks_owned_input_hashes_before_publication(material):
    source, workspace, spec = material; cap = cap_for(source, workspace, spec)
    manifest = stage(source, workspace, spec, cap)
    _, paths, _, _ = adapter.read_independent_length_task_manifest(manifest, workspace, trusted_resources=cap)
    original_hashes = {name: sha(source / name) for name in ("counts.csv", "registration.csv", "regions.csv", "labels.csv")}
    def modify_owned_snapshot(value):
        if value["stage"] == "worker_started":
            path = paths["counts"]; path.chmod(0o600)
            frame = pd.read_csv(path, dtype={"sample_id": str}); frame.loc[0, "length_51"] += 1
            frame.to_csv(path, index=False); path.chmod(0o400)
    output = workspace / "analysis/methods/changed_input"
    with pytest.raises(ValueError, match="changed"):
        adapter.run_independent_length_task(manifest, output, workspace, trusted_resources=cap, progress_callback=modify_owned_snapshot)
    assert not output.exists() and not list(output.parent.glob(".*.worker-*")) and not multiprocessing.active_children()
    assert {name: sha(source / name) for name in original_hashes} == original_hashes


@pytest.mark.parametrize("change", ["paired_magic", "bad_magic", "unpaired", "symlink", "hardlink"])
def test_only_verified_paired_appledouble_metadata_is_tolerated(lifecycle, change):
    _, _, workspace, _, cap, manifest, original, _ = lifecycle
    output = workspace / "analysis/methods" / ("metadata_" + change); shutil.copytree(original, output)
    target = output / ("._model.json" if change != "unpaired" else "._unregistered")
    target.write_bytes(b"\x00\x05\x16\x07" + b"synthetic-inert-metadata")
    if change == "bad_magic": target.write_bytes(b"not-AppleDouble")
    elif change == "symlink": target.unlink(); target.symlink_to(original / "model.json")
    elif change == "hardlink": os.link(target, output.parent / "metadata_alias")
    assert adapter.independent_length_completion_valid(manifest, output, workspace, trusted_resources=cap) is (change == "paired_magic")

"""Strict Exai contract and non-executable original tensor-reader tests."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import threading
import zipfile

import numpy as np
import pytest

from liquidbiopsy_agent.analysis import cfrna_exai as exai


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def inputs(tmp_path):
    source = tmp_path / "inputs"; source.mkdir()
    matrix = source / "matrix.tsv"
    with matrix.open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t")
        writer.writerow(["sample_id", *exai.FEATURES])
        writer.writerow(["Sample1", 1.0, *([0.0] * (len(exai.FEATURES) - 1))])
    (source / "architecture.yaml").write_text("{}")
    (source / "weights.pt").write_bytes(b"not a scientific model")
    spec = {"version": 1, "assay": "cfrna", "representation": "exai_smrna_log1p_cpm",
            "molecular_material": "cell_free_RNA", "value_scale": "log1p_CPM",
            "normalization": "author_log1p_CPM", "feature_namespace": "EXAI-smRNA-v1.0.0",
            "rights_scope": "internal_original_conformity", "resource_license": "CC-BY-NC-ND-4.0",
            "code_license": "GPL-3.0-or-later",
            "usage_acknowledgement": "no_default_commercial_use_no_redistribution_no_weight_adaptation",
            "matrix": {"path": matrix.name, "sha256": sha(matrix)},
            "architecture": {"path": "architecture.yaml", "sha256": exai.ARCHITECTURE_SHA256},
            "weights": {"path": "weights.pt", "sha256": exai.WEIGHTS_SHA256},
            "samples": [{"sample_id": "Sample1", "factorized_assay_version": 0,
                         "factorized_biofluid": 0, "specimen_type": "plasma",
                         "assay_protocol": "fixture only, no scientific inference",
                         "feature_generation_provenance": "explicit original smRNA fixture"}]}
    manifest = source / "input.method.json"; manifest.write_text(json.dumps(spec))
    return manifest, spec, matrix


def change_matrix(inputs, header=None, values=None, sample="Sample1"):
    manifest, raw, path = inputs
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t")
        writer.writerow(["sample_id", *(header or exai.FEATURES)])
        writer.writerow([sample, *(values if values is not None else [0.0] * len(exai.FEATURES))])
    raw["matrix"]["sha256"] = sha(path); manifest.write_text(json.dumps(raw))
    return exai.ExaiManifest.model_validate(raw), path


def test_full_vocabulary_preserves_values_and_no_model_import(inputs):
    spec, files = exai.read_manifest(inputs[0])
    matrix, coverage = exai._read_matrix(spec, files["matrix"])
    assert matrix.shape == (1, 7349) and matrix.dtype == np.float64
    assert matrix[0, 0] == 1.0 and coverage["missing_features"] == 0
    assert coverage["normalization_executed"] is False


@pytest.mark.parametrize("field,value", [
    ("representation", "gene_counts"), ("normalization", "log1p"),
    ("feature_namespace", "Ensembl"), ("rights_scope", "commercial"),
    ("resource_license", "GPL-3.0-or-later"), ("molecular_material", "DNA"),
    ("value_scale", "raw_counts"), ("training", True),
])
def test_no_generic_gene_scale_training_or_implicit_rights(inputs, field, value):
    raw = inputs[1]; raw[field] = value
    with pytest.raises(ValueError): exai.ExaiManifest.model_validate(raw)


@pytest.mark.parametrize("names", [
    [*exai.FEATURES[:-1]], [*exai.FEATURES[:-1], "UnknownGene"],
    [*exai.FEATURES[:-1], exai.FEATURES[0]],
])
def test_missing_unknown_duplicate_features_rejected(inputs, names):
    spec, path = change_matrix(inputs, header=names, values=[0.0] * len(names))
    with pytest.raises(ValueError): exai._read_matrix(spec, path)


def test_reorder_needs_explicit_choice_then_exact_mapping(inputs):
    names = list(exai.FEATURES); names[0], names[1] = names[1], names[0]
    values = [1.0, 2.0, *([0.0] * (len(names) - 2))]
    spec, path = change_matrix(inputs, names, values)
    with pytest.raises(ValueError, match="explicit_reorder"): exai._read_matrix(spec, path)
    spec.feature_order_policy = "explicit_reorder"
    result, receipt = exai._read_matrix(spec, path)
    assert result[0, 0] == 2 and result[0, 1] == 1
    assert receipt["explicit_feature_reorder_applied"]


@pytest.mark.parametrize("value", ["", "NA", "NaN", "inf", "-0.1", "100"])
def test_missing_nonfinite_negative_raw_input_rejected(inputs, value):
    spec, path = change_matrix(inputs, values=[value, *([0.0] * 7348)])
    with pytest.raises(ValueError): exai._read_matrix(spec, path)


def test_counts_that_exceed_cpm_rejected(inputs):
    spec, path = change_matrix(inputs, values=[5.0] * 7349)
    with pytest.raises(ValueError, match="total CPM"): exai._read_matrix(spec, path)


def test_row_order_and_sample_count_limits(inputs):
    spec, path = change_matrix(inputs, sample="WrongSample")
    with pytest.raises(ValueError, match="sample order"): exai._read_matrix(spec, path)
    spec, path = change_matrix(inputs)
    spec.limits.max_expanded_bytes = 100
    with pytest.raises(ValueError, match="expanded-byte"): exai._read_matrix(spec, path)


def test_long_text_row_rejected_before_numeric_allocation(inputs):
    spec, path = change_matrix(inputs, values=["1" * 300_001, *([0.0] * 7348)])
    with pytest.raises(ValueError, match="text-record size"): exai._read_matrix(spec, path)


def test_large_qc_uses_all_sample_histograms_without_tall_render(tmp_path):
    pytest.importorskip("matplotlib")
    qc = [{"display_label": f"Run{i}", "zero_input_features": i * 10,
           "reconstruction_mae": i / 1000} for i in range(64)]
    exai._plot_qc(tmp_path, qc)
    from PIL import Image
    with Image.open(tmp_path / "qc.png") as image:
        assert image.width > 1000 and 500 < image.height < 1000


@pytest.mark.parametrize("field,value", [("factorized_assay_version", 13), ("factorized_biofluid", 3),
                                        ("specimen_type", "urine"), ("cancer_diagnosis", 1)])
def test_unknown_conditioning_and_label_leak_rejected(inputs, field, value):
    raw = inputs[1]; raw["samples"][0][field] = value
    with pytest.raises(ValueError): exai.ExaiManifest.model_validate(raw)


def test_serum_code_consistency_and_duplicate_samples(inputs):
    raw = inputs[1]; raw["samples"][0]["factorized_biofluid"] = 2
    with pytest.raises(ValueError, match="serum"): exai.ExaiManifest.model_validate(raw)
    raw["samples"][0]["specimen_type"] = "serum"
    assert exai.ExaiManifest.model_validate(raw).samples[0].factorized_biofluid == 2
    raw["samples"].append(raw["samples"][0])
    with pytest.raises(ValueError, match="unique"): exai.ExaiManifest.model_validate(raw)


@pytest.mark.parametrize("name", ["matrix", "architecture", "weights"])
def test_relative_path_boundaries(inputs, name):
    manifest, raw, _ = inputs; raw[name]["path"] = "../outside"
    manifest.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="relative"): exai.read_manifest(manifest)


def test_resource_hashes_cannot_be_replaced_by_manifest(inputs):
    raw = inputs[1]; raw["weights"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="reviewed"): exai.ExaiManifest.model_validate(raw)


def test_check_only_verifies_hash_and_does_not_load_model(inputs, monkeypatch):
    monkeypatch.setattr(exai, "_build_original_model", lambda *a: pytest.fail("model executed during check-only"))
    with pytest.raises(ValueError, match="architecture input hash"): exai.check_exai_compatibility(inputs[0])


def test_safe_tensor_reader_exact_roundtrip_without_native_pickle(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    source = tmp_path / "state.pt"
    original = {"a": torch.arange(12, dtype=torch.float64).reshape(3, 4), "b": torch.tensor(42, dtype=torch.int64)}
    torch.save(original, source)
    monkeypatch.setattr(torch, "load", lambda *a, **k: pytest.fail("native pickle loader used"))
    actual = exai.load_original_tensor_state(source, require_original_hash=False)
    assert set(actual) == set(original)
    for name in original:
        assert actual[name].dtype == original[name].dtype and actual[name].device.type == "cpu"
        assert torch.equal(actual[name], original[name])


@pytest.mark.parametrize("kind", ["float32", "requires_grad"])
def test_only_reviewed_unhooked_double_storage_supported(tmp_path, kind):
    torch = pytest.importorskip("torch")
    path = tmp_path / "state.pt"
    tensor = torch.ones(3, dtype=torch.float32 if kind == "float32" else torch.float64,
                        requires_grad=kind == "requires_grad")
    torch.save({"a": tensor}, path)
    with pytest.raises(ValueError): exai.load_original_tensor_state(path, require_original_hash=False)


def test_original_file_hash_required_even_for_structurally_valid_state(tmp_path):
    torch = pytest.importorskip("torch")
    path = tmp_path / "state.pt"; torch.save({"a": torch.ones(3, dtype=torch.float64)}, path)
    with pytest.raises(ValueError, match="hash mismatch"): exai.load_original_tensor_state(path)


def test_native_reader_rejects_duplicate_zip_members(tmp_path):
    path = tmp_path / "state.pt"
    with pytest.warns(UserWarning):
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("exai/data.pkl", b"\x80\x02}.")
            archive.writestr("exai/data.pkl", b"\x80\x02}.")
            archive.writestr("exai/version", b"3\n")
    with pytest.raises(ValueError, match="duplicate"): exai.load_original_tensor_state(path, require_original_hash=False)


def test_legacy_pickle_rejected(tmp_path):
    path = tmp_path / "legacy.pt"; path.write_bytes(b"\x80\x02cos\nsystem\n")
    with pytest.raises(ValueError, match="legacy pickle"): exai.load_original_tensor_state(path, require_original_hash=False)


@pytest.mark.parametrize("payload", [b"\x80\x02cos\nsystem\n.", b"\x80\x02cbuiltins\neval\n.",
                                     b"\x80\x04}\x94.", b"\x80\x02}\x00.", b"\x80\x02}.extra"])
def test_unreviewed_executable_pickle_opcodes_never_execute(payload):
    with pytest.raises(ValueError): exai._tensor_descriptors(payload)


def test_archive_path_abuse_rejected(tmp_path):
    path = tmp_path / "state.pt"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("exai/data.pkl", b"\x80\x02}.")
        archive.writestr("exai/version", b"3\n")
        archive.writestr("../escape", b"payload")
    with pytest.raises(ValueError, match="archive member"): exai.load_original_tensor_state(path, require_original_hash=False)


def test_cancel_before_worker_and_no_output(inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(exai, "_verify_original_source", lambda *a: None)
    event = threading.Event(); event.set(); output = tmp_path / "cancelled"
    with pytest.raises(RuntimeError, match="cancelled before"): exai.run_cfrna_exai(inputs[0], output, source_code_dir=tmp_path / "code", cancel_event=event)
    assert not output.exists() and not list(tmp_path.glob(".partial-exai-*"))


def test_existing_and_input_outputs_never_overwritten(inputs, tmp_path, monkeypatch):
    monkeypatch.setattr(exai, "_verify_original_source", lambda *a: None)
    for output in (inputs[0].parent, inputs[0].parent / "new", tmp_path):
        with pytest.raises(ValueError, match="new directory"): exai.run_cfrna_exai(inputs[0], output, source_code_dir=tmp_path / "code")


def test_missing_original_gpl_source_is_an_explicit_gate(tmp_path):
    with pytest.raises(ValueError, match="external original source/license"):
        exai._verify_original_source(tmp_path)


def test_atomic_publish_never_replaces_concurrent_empty_directory(tmp_path):
    staging = tmp_path / "stage"; staging.mkdir(); (staging / "proof").write_text("scientific source")
    existing = tmp_path / "already-created"; existing.mkdir()
    with pytest.raises(OSError): exai._publish_new_directory(staging, existing)
    assert staging.is_dir() and not list(existing.iterdir())
    output = tmp_path / "new-output"; exai._publish_new_directory(staging, output)
    assert (output / "proof").read_text() == "scientific source" and not staging.exists()


@pytest.mark.skipif(os.name == "nt", reason="Native Windows rename already refuses existing targets")
@pytest.mark.parametrize("cancel", [False, True])
def test_unsupported_filesystem_reserves_verifies_and_completes_last(tmp_path, monkeypatch, cancel):
    import ctypes, errno, types
    def unsupported(*args):
        ctypes.set_errno(errno.ENOTSUP); return -1
    library = types.SimpleNamespace(renamex_np=unsupported, renameat2=unsupported)
    monkeypatch.setattr(ctypes, "CDLL", lambda *args, **kwargs: library)
    staging = tmp_path / "stage"; staging.mkdir(); artifact = staging / "proof.txt"
    artifact.write_text("strict completed scientific artifact")
    expected_digest = sha(artifact)
    (staging / ".complete.json").write_text(json.dumps({"artifact_sha256": {"proof.txt": expected_digest}}))
    output = tmp_path / "output"
    seen_uncompleted = []
    def check():
        assert output.is_dir() and not (output / ".complete.json").exists()
        seen_uncompleted.append(True)
        if cancel: raise RuntimeError("owned test cancellation")
    if cancel:
        with pytest.raises(RuntimeError, match="cancellation"):
            exai._publish_new_directory(staging, output, check)
        assert staging.is_dir() and not output.exists()
    else:
        exai._publish_new_directory(staging, output, check)
        assert not staging.exists() and (output / ".complete.json").is_file()
        assert sha(output / "proof.txt") == expected_digest
    assert seen_uncompleted


@pytest.fixture
def official_material():
    root = os.environ.get("LIQUID_EXAI_RESOURCE_ROOT")
    runtime = os.environ.get("LIQUID_EXAI_RUNTIME_PYTHON")
    if not root or not runtime:
        pytest.skip("Opt-in unchanged licensed original Exai source/material and same-Python CPU runtime are not configured.")
    root = Path(root).resolve()
    # Resolving a venv python symlink would invoke its base interpreter and
    # silently discard the isolated dependency overlay being tested.
    runtime = Path(runtime).absolute()
    manifest = root / "internal-validation/original-cpu-20261003/input/cfrna-exai.method.json"
    if not manifest.is_file() or not runtime.is_file():
        pytest.skip("Declared original Exai conformity fixture/runtime is unavailable.")
    return root, runtime, manifest


def test_official_material_real_worker_artifacts_and_identity(official_material, tmp_path):
    root, runtime, manifest = official_material
    before = {p.name: sha(p) for p in (root / "original-resources").iterdir() if p.is_file() and not p.name.startswith("._")}
    output = tmp_path / "official"
    result = exai.run_cfrna_exai(manifest, output, source_code_dir=root / "original-code", runtime_python=runtime)
    assert result["sample_count"] == 18 and result["feature_count"] == 7349
    assert result["embedding_dimensions"] == 32 and result["clinical_score_exposed"] is False
    complete = json.loads((output / ".complete.json").read_text())
    for name, digest in complete["artifact_sha256"].items(): assert sha(output / name) == digest
    qc = json.loads((output / "sample_qc.json").read_text())
    assert len(qc) == 18 and all(q["sample_id"].startswith("EXAI-Sample-") and q["patient_id"] for q in qc)
    assert (output / "qc.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    provenance = json.loads((output / "provenance.json").read_text())
    assert provenance["cpu_only"] and not provenance["trainer_created"] and not provenance["backbone_training"]
    assert provenance["prediction_labels_as_input"] is False and "no pickle/torch.load" in provenance["loader"]
    assert not (output / "mpl-cache").exists()
    after = {p.name: sha(p) for p in (root / "original-resources").iterdir() if p.is_file() and not p.name.startswith("._")}
    assert before == after


def test_active_scientific_worker_cancel_removes_unpublished_staging(official_material, tmp_path):
    root, runtime, manifest = official_material
    event = threading.Event(); output = tmp_path / "cancelled"; saw_inference = []
    def progress(value):
        for partial in tmp_path.glob(".partial-exai-*"):
            log = partial / "worker.log"
            if log.exists() and '"completed_samples"' in log.read_text():
                saw_inference.append(True); event.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        exai.run_cfrna_exai(manifest, output, source_code_dir=root / "original-code",
                            runtime_python=runtime, cancel_event=event, progress_callback=progress)
    assert saw_inference and not output.exists() and not list(tmp_path.glob(".partial-exai-*"))


def test_active_worker_source_mutation_fails_without_publication(official_material, tmp_path):
    root, runtime, original_manifest = official_material
    source = tmp_path / "input"; source.mkdir()
    original_spec = json.loads(original_manifest.read_text())
    for key in ("matrix", "architecture", "weights"):
        shutil.copyfile(original_manifest.parent / original_spec[key]["path"], source / original_spec[key]["path"])
    manifest = source / "input.method.json"; manifest.write_text(json.dumps(original_spec))
    touched = []
    def progress(value):
        if touched: return
        for partial in tmp_path.glob(".partial-exai-*"):
            log = partial / "worker.log"
            if log.exists() and '"completed_samples"' in log.read_text():
                with (source / original_spec["matrix"]["path"]).open("a") as stream: stream.write("\n")
                touched.append(True)
    output = tmp_path / "mutated"
    with pytest.raises(RuntimeError, match="changed"):
        exai.run_cfrna_exai(manifest, output, source_code_dir=root / "original-code", runtime_python=runtime,
                            progress_callback=progress)
    assert touched and not output.exists() and not list(tmp_path.glob(".partial-exai-*"))


def test_timeout_terminates_owned_worker_and_no_completed_output(official_material, tmp_path):
    root, runtime, original_manifest = official_material
    source = tmp_path / "input"; source.mkdir()
    spec = json.loads(original_manifest.read_text()); spec["limits"]["timeout_seconds"] = 1
    for key in ("matrix", "architecture", "weights"):
        shutil.copyfile(original_manifest.parent / spec[key]["path"], source / spec[key]["path"])
    manifest = source / "input.method.json"; manifest.write_text(json.dumps(spec))
    output = tmp_path / "timed"
    with pytest.raises(RuntimeError, match="timeout"):
        exai.run_cfrna_exai(manifest, output, source_code_dir=root / "original-code", runtime_python=runtime)
    assert not output.exists() and not list(tmp_path.glob(".partial-exai-*"))

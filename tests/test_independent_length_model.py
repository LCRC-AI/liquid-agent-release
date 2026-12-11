from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading

import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis import independent_length_model as persistence


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    torch = pytest.importorskip("torch")
    torch.set_num_threads(1)
    from liquidbiopsy_agent.analysis import fragment_length_tumor_fraction as core
    root = tmp_path_factory.mktemp("own-length-persistence")
    ids = [f"{index:03d}" for index in range(10)]
    subjects = [f"subject_{index}" for index in range(10)]
    counts = np.stack([np.round(2000 + 20000 * np.exp(-((np.arange(350) - 100 - index * 5) / 25) ** 2)).astype(np.int64) for index in range(10)])
    labels = root / "labels.csv"
    pd.DataFrame({"sample_id": ids, "subject_id": subjects, "tumor_fraction": np.linspace(.05, .5, 10)}).to_csv(labels, index=False)
    registry = root / "registration.csv"
    pd.DataFrame({"sample_id": ids, "subject_id": subjects}).to_csv(registry, index=False)
    counts_path = root / "counts.csv"
    pd.DataFrame(counts, columns=[f"length_{length}" for length in range(51, 401)]).assign(sample_id=ids).set_index("sample_id").to_csv(counts_path)
    fitted = core.fit_independent_length_regressor(counts, ids, subjects, labels, sha(labels),
        reference_method="physical_dilution", label_provenance="SYNTHETIC generated dilution-reference unit fixture, not empirical plasma training",
        genome_build="hg19", regions_sha256=core.ORIGINAL_HASHES["hg19_regions"],
        feature_generation_provenance="SYNTHETIC region-qualified count-contract engineering fixture, not BAM extraction proof",
        training_ids=ids[:8], validation_ids=ids[8:], epochs=12, width=8, learning_rate=.01)
    kwargs = {"training_contract_sha256": "b" * 64,
        "input_sha256": {"counts": sha(counts_path), "registration": sha(registry), "labels": sha(labels), "regions": core.ORIGINAL_HASHES["hg19_regions"]},
        "sample_registration": [{"sample_id": sid, "subject_id": subject} for sid, subject in zip(ids, subjects)],
        "source_kind": "synthetic_reference",
        "assay_contract": {"assay": "cfdna", "specimen_type": "plasma", "molecular_material": "cell_free_DNA",
            "representation": "region_filtered_fragment_length_counts", "feature_policy": "Fragle_3212220151_51_400_positive_TLEN",
            "genome_build": "hg19", "platform": "Synthetic engineering fixture", "library_protocol": "Synthetic declared count-contract fixture"}}
    saved = persistence.save_independent_length_model(fitted, root / "model", **kwargs)
    return root, fitted, counts, ids, kwargs, saved


def _copy_model(trained, tmp_path):
    target = tmp_path / "model"
    shutil.copytree(trained[0] / "model", target)
    return target


def _rehash(root):
    body = json.loads((root / "model.json").read_text())
    body["array_sha256"] = {name: sha(root / name) for name in persistence.ARRAYS}
    body["validation_predictions_sha256"] = sha(root / "validation_predictions.csv")
    (root / "model.json").write_bytes(persistence._json_bytes(body))
    completion = json.loads((root / ".complete.json").read_text())
    completion["model_manifest_sha256"] = sha(root / "model.json")
    completion["artifact_sha256"] = {name: sha(root / name) for name in persistence.ARTIFACTS}
    (root / ".complete.json").write_bytes(persistence._json_bytes(completion))


def test_cpu_restart_recreates_same_predictions_and_training_only_normalization(trained, tmp_path):
    from liquidbiopsy_agent.analysis import fragment_length_tumor_fraction as core
    root, fitted, counts, ids, kwargs, saved = trained
    restored = persistence.load_independent_length_model(root / "model", saved["model_manifest_sha256"])
    before = core.predict_independent_length_regressor(fitted, counts, sample_ids=ids)
    after = core.predict_independent_length_regressor(restored, counts, sample_ids=ids)
    np.testing.assert_array_equal(before.raw_prediction, after.raw_prediction)
    np.testing.assert_array_equal(fitted["metadata"]["feature_mean"], restored["metadata"]["feature_mean"])
    assert restored["diagnostics"]["training_ids"] == ids[:8]
    assert restored["diagnostics"]["validation_ids"] == ids[8:]
    assert restored["source_kind"] == "synthetic_reference"
    source = tmp_path / "counts.npy"; np.save(source, counts, allow_pickle=False)
    script = """import json,sys,numpy as np,torch
torch.set_num_threads(1)
from liquidbiopsy_agent.analysis.independent_length_model import load_independent_length_model
from liquidbiopsy_agent.analysis.fragment_length_tumor_fraction import predict_independent_length_regressor
fitted=load_independent_length_model(sys.argv[1],sys.argv[2])
frame=predict_independent_length_regressor(fitted,np.load(sys.argv[3],allow_pickle=False),sample_ids=[f'{i:03d}' for i in range(10)])
print(json.dumps(frame.raw_prediction.tolist()))
"""
    result = subprocess.run([sys.executable, "-B", "-c", script, str(root / "model"), saved["model_manifest_sha256"], str(source)],
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "OMP_NUM_THREADS": "1"}, capture_output=True, text=True, check=True, timeout=30)
    np.testing.assert_array_equal(before.raw_prediction, json.loads(result.stdout))


@pytest.mark.parametrize("change", ["shape", "dtype", "nonfinite", "negative_std", "truncated", "object", "huge_header"])
def test_numeric_material_is_checked_even_after_self_declared_hashes_are_recomputed(trained, tmp_path, change):
    root = _copy_model(trained, tmp_path)
    target = root / "hidden1_weight.npy"
    if change == "shape": np.save(target, np.zeros((8, 349), dtype="<f4"), allow_pickle=False)
    elif change == "dtype": np.save(target, np.zeros((8, 350), dtype="<f8"), allow_pickle=False)
    elif change == "nonfinite": np.save(target, np.full((8, 350), np.nan, dtype="<f4"), allow_pickle=False)
    elif change == "negative_std": np.save(root / "normalization_std.npy", np.full(350, -1., dtype="<f8"), allow_pickle=False)
    elif change == "truncated": target.write_bytes(target.read_bytes()[:-4])
    else:
        with target.open("wb") as handle:
            np.lib.format.write_array_header_1_0(handle, {"descr": "|O" if change == "object" else "<f4",
                "fortran_order": False, "shape": (8, 350) if change == "object" else (10**12, 350)})
            handle.write(b"external-pickle-payload-is-never-interpreted")
    _rehash(root)
    with pytest.raises(ValueError): persistence.load_independent_length_model(root)


@pytest.mark.parametrize("change", ["architecture", "original_weights", "clinical", "patient_leak", "feature_indices", "source_kind", "label_hash", "extra_field"])
def test_persisted_provenance_and_fixed_architecture_cannot_be_relabelled(trained, tmp_path, change):
    root = _copy_model(trained, tmp_path); body = json.loads((root / "model.json").read_text())
    if change == "architecture": body["architecture"] = "original_Fragle_HT"
    elif change == "original_weights": body["diagnostics"]["original_Fragle_weights_used"] = True
    elif change == "clinical": body["diagnostics"]["clinical_calibration"] = True
    elif change == "patient_leak": body["sample_registration"][-1]["subject_id"] = body["sample_registration"][0]["subject_id"]
    elif change == "feature_indices": body["diagnostics"]["feature_indices"] = [1, 1]
    elif change == "source_kind": body["source_kind"] = "clinical_validated"
    elif change == "label_hash": body["input_sha256"]["labels"] = "a" * 64
    else: body["model_executable"] = "arbitrary.py"
    (root / "model.json").write_bytes(persistence._json_bytes(body)); _rehash(root)
    with pytest.raises(ValueError): persistence.inspect_independent_length_model(root)


def test_external_manifest_hash_blocks_entire_model_rewrite(trained, tmp_path):
    root = _copy_model(trained, tmp_path)
    body = json.loads((root / "model.json").read_text()); body["diagnostics"]["label_provenance"] += " modified"
    (root / "model.json").write_bytes(persistence._json_bytes(body)); _rehash(root)
    with pytest.raises(ValueError, match="controller"): persistence.load_independent_length_model(root, trained[-1]["model_manifest_sha256"])


def test_load_enforces_fixed_cpu_float32_without_changing_callers_default_dtype(trained):
    import torch
    previous = torch.get_default_dtype()
    try:
        torch.set_default_dtype(torch.float64)
        restored = persistence.load_independent_length_model(trained[0] / "model", trained[-1]["model_manifest_sha256"])
        assert all(p.device.type == "cpu" and p.dtype == torch.float32 for p in restored["model"].parameters())
        assert torch.get_default_dtype() == torch.float64
    finally:
        torch.set_default_dtype(previous)


@pytest.mark.parametrize("change", ["extra", "symlink", "hardlink", "corrupt_png", "bad_validation"])
def test_model_exact_files_links_and_actual_validation_artifacts(trained, tmp_path, change):
    root = _copy_model(trained, tmp_path)
    if change == "extra": (root / "untrusted.py").write_text("raise RuntimeError('never execute')")
    elif change == "symlink":
        target = root / "hidden1_bias.npy"; target.unlink(); target.symlink_to(trained[0] / "model/hidden1_bias.npy")
    elif change == "hardlink": os.link(root / "hidden1_bias.npy", tmp_path / "alias.npy")
    elif change == "corrupt_png": (root / "training_validation.png").write_bytes(b"not a PNG"); _rehash(root)
    else:
        frame = pd.read_csv(root / "validation_predictions.csv", dtype={"sample_id": str}); frame.loc[0, "sample_id"] = "other"
        frame.to_csv(root / "validation_predictions.csv", index=False); _rehash(root)
    with pytest.raises((ValueError, OSError)): persistence.inspect_independent_length_model(root)


def test_cancel_deadline_and_existing_output_never_overwrite_source_model(trained, tmp_path):
    root, fitted, _, _, kwargs, _ = trained
    event = threading.Event(); event.set()
    with pytest.raises(InterruptedError): persistence.save_independent_length_model(fitted, tmp_path / "cancelled", cancel_event=event, **kwargs)
    assert not (tmp_path / "cancelled").exists()
    with pytest.raises(TimeoutError): persistence.inspect_independent_length_model(root / "model", max_wall_seconds=.00001)
    with pytest.raises(FileExistsError): persistence.save_independent_length_model(fitted, root / "model", **kwargs)
    assert not list(tmp_path.glob(".*.staging-*"))


@pytest.mark.parametrize("field, value", [("subject_id", "unknown"), ("sample_id", "not_available"), ("subject_id", " ")])
def test_registration_requires_real_explicit_id_tokens(field, value):
    with pytest.raises(ValueError): persistence.SampleRegistration.model_validate({"sample_id": "001", "subject_id": "009", field: value})

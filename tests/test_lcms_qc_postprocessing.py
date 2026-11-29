"""D4 independent second-stage numerical/ownership checks, synthetic only.

The cheap extraction-shaped fixtures test the owned completion contract, not
asari feature discovery or independent correction performance on real plasma.
"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from threading import Event

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from liquidbiopsy_agent.analysis import lcms_qc_postprocessing as q


def policy(*, enable=False, filtering=False, reference="biological", **overrides):
    payload = {"blank": {"mode": "filter" if filtering else "diagnostic", "reference_role": reference,
        "max_blank_to_reference_ratio": 0.2, "detection_area_threshold": 1.0,
        "min_reference_detection_fraction": 0.5},
        "correction": {"mode": "qc_lowess_median_rescale" if enable else "none"}}
    for key, values in overrides.items(): payload.setdefault(key, {}).update(values)
    return q.LCMSQCConfiguration.model_validate(payload)


def extracted(tmp_path, *, qc_count=7, blanks=1, biological=True, areas=None, mutation=None):
    workspace = tmp_path / "workspace"; workspace.mkdir()
    root = workspace / "extraction"; root.mkdir()
    designs = [(f"QC{i}", "pooled_qc", 2 + i * 4) for i in range(qc_count)]
    if biological: designs += [("BioBefore", "biological", 1), ("BioInside", "biological", 4), ("BioAfter", "biological", 40)]
    designs += [(f"Blank{i}", "blank", 3 + i * 4) for i in range(blanks)]
    runs = [{"sample_id": name, "path": name + ".mzML", "sha256": hashlib.sha256(name.encode()).hexdigest(),
        "role": role, "qc_pool_id": "fixture_pool" if role == "pooled_qc" else None,
        "polarity": "positive", "chromatography_method": "synthetic-HILIC", "batch": "fixture",
        "injection_order": order, "patient_id": None, "draw_id": None, "aliquot_id": None, "technical_replicate": None}
        for name, role, order in designs]
    manifest = {"version": 1, "assay": "plasma-metabolomics", "representation": "centroid_mzml", "specimen_type": "plasma",
        "molecular_material": "small_molecules", "assay_protocol": "Synthetic engineering-only native completed-table contract",
        "value_scale": "raw_detector_intensity", "units": "instrument_intensity", "synthetic": True, "runs": runs}
    manifest = q.LCMSManifest.model_validate(manifest).model_dump()
    order = np.array([r["injection_order"] for r in runs], float)
    if areas is None:
        areas = np.array([1000 * (1 + order / 40), 500 * (1 + order / 30), 800 * (1 + order / 50)], float)
        areas[:, [i for i, r in enumerate(runs) if r["role"] == "blank"]] = 2
    data = {"id_number": [f"F{i}" for i in range(len(areas))]}
    for name in q._SOURCE_COLUMNS[1:]: data[name] = np.full(len(areas), 100.0 if name == "mz" else 10.0)
    for r, column in zip(runs, areas.T): data[r["sample_id"]] = column
    table = pd.DataFrame(data)
    table.to_csv(root / "feature_table.tsv", sep="\t", index=False)
    table.to_csv(root / "preferred_feature_table.tsv", sep="\t", index=False)
    pd.DataFrame([{k: v for k, v in r.items() if k not in {"path", "sha256"}} for r in runs]).to_csv(root / "sample_qc.csv", index=False)
    for name in q.NATIVE_ARTIFACTS - {"summary.json", "provenance.json", "feature_table.tsv", "preferred_feature_table.tsv", "sample_qc.csv"}:
        (root / name).write_text("Synthetic native-contract fixture; not actual extracted material.\n")
    (root / "summary.json").write_text(json.dumps({"engine": "lcms_feature_extraction", "asari_version": "1.18.5",
        "implementation_kind": "original_adapter", "sample_count": len(runs), "feature_count": len(areas)}))
    provenance = {"manifest": manifest, "implementation_kind": "original_adapter", "source_version": "1.18.5",
        "input_manifest_sha256": "a" * 64, "inputs": [{**r, "bytes": 123} for r in manifest["runs"]]}
    (root / "provenance.json").write_text(json.dumps(provenance))
    (root / ".complete.json").write_text(json.dumps({"engine": "lcms_feature_extraction", "version": 1, "asari_version": "1.18.5"}))
    if mutation: mutation(root)
    binding = q.inspect_lcms_completed_output(root, workspace=workspace)
    return workspace, root, binding, table


def source_hashes(root):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.is_file()}


def run(tmp_path, *, config=None, **kwargs):
    workspace, root, binding, table = extracted(tmp_path, **kwargs)
    result = q.run_lcms_qc_postprocessing(binding, workspace / "postprocessed", config or policy())
    return workspace, root, binding, table, result


def test_explicit_policy_and_diagnostic_only(tmp_path):
    workspace, root, binding, table = extracted(tmp_path)
    before = source_hashes(root)
    config = policy()
    result = q.run_lcms_qc_postprocessing(binding, workspace / "diagnostics", config)
    assert source_hashes(root) == before
    assert not result["summary"]["drift_correction_applied"]
    assert not result["summary"]["blank_filter_applied"]
    assert result["summary"]["corrected_feature_count"] == 0
    assert result["summary"]["synthetic"] and result["summary"]["validation_level"] == "V1"
    assert set(result["files"]) == q.REQUIRED_ARTIFACTS
    assert not (workspace / "diagnostics/corrected_feature_table.tsv").exists()
    assert q.verify_lcms_qc_outputs(workspace / "diagnostics", binding=binding, configuration=config)
    diagnostics = pd.read_csv(workspace / "diagnostics/feature_diagnostics.tsv", sep="\t")
    assert set(diagnostics.correction_reason) == {"eligible_design_not_fitted"}


def test_known_linear_positive_drift_corrected_exactly(tmp_path):
    workspace, root, binding, raw, result = run(tmp_path, config=policy(enable=True))
    out = Path(result["output_dir"])
    corrected = pd.read_csv(out / "corrected_feature_table.tsv", sep="\t")
    factors = pd.read_csv(out / "correction_factors.tsv", sep="\t")
    statuses = pd.read_csv(out / "correction_cell_status.tsv", sep="\t")
    qc = [f"QC{i}" for i in range(7)]
    target = np.median(raw[qc], axis=1)
    np.testing.assert_allclose(corrected[qc], np.repeat(target[:, None], 7, axis=1), rtol=1e-12)
    np.testing.assert_allclose(corrected.BioInside, target, rtol=1e-12)
    np.testing.assert_allclose(corrected[qc], raw[qc] * factors[qc], rtol=1e-12)
    assert corrected[["BioBefore", "BioAfter", "Blank0"]].isna().all().all()
    assert set(statuses.BioBefore) == {"outside_qc_order_range"}
    assert set(statuses.Blank0) == {"blank_not_corrected"}
    diagnostics = pd.read_csv(out / "feature_diagnostics.tsv", sep="\t")
    assert (diagnostics.qc_cv_before_percent > 10).all()
    assert (diagnostics.qc_cv_after_percent < 1e-10).all()
    assert (diagnostics.interior_loocv_relative_rmse < 1e-12).all()
    assert (diagnostics.qc_relative_drift_after_percent.abs() < 1e-9).all()
    assert q.verify_lcms_qc_outputs(out, binding=binding, configuration=policy(enable=True))


def test_blank_filter_policy_does_not_replace_original(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path)
    changed = raw.copy(); changed.loc[1, "Blank0"] = 1000
    changed.to_csv(root / "feature_table.tsv", sep="\t", index=False)
    binding = q.inspect_lcms_completed_output(root, workspace=workspace)
    before = source_hashes(root)
    result = q.run_lcms_qc_postprocessing(binding, workspace / "filtered", policy(filtering=True))
    filtered = pd.read_csv(workspace / "filtered/filtered_feature_table.tsv", sep="\t")
    assert list(filtered.id_number) == ["F0", "F2"]
    pd.testing.assert_frame_equal(filtered, changed.loc[[0, 2]].reset_index(drop=True), check_dtype=False)
    assert source_hashes(root) == before
    assert result["summary"]["retained_feature_count"] == 2
    assert not result["summary"]["drift_correction_applied"]


def test_missing_signal_never_imputed(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path)
    raw.loc[0, "QC2"] = 0
    raw.loc[0, "BioInside"] = 0
    raw.to_csv(root / "feature_table.tsv", sep="\t", index=False)
    binding = q.inspect_lcms_completed_output(root, workspace=workspace)
    q.run_lcms_qc_postprocessing(binding, workspace / "corrected", policy(enable=True))
    corrected = pd.read_csv(workspace / "corrected/corrected_feature_table.tsv", sep="\t")
    factors = pd.read_csv(workspace / "corrected/correction_factors.tsv", sep="\t")
    statuses = pd.read_csv(workspace / "corrected/correction_cell_status.tsv", sep="\t")
    assert pd.isna(corrected.loc[0, "QC2"]) and pd.isna(corrected.loc[0, "BioInside"])
    assert pd.isna(factors.loc[0, "QC2"])
    assert statuses.loc[0, "QC2"] == "no_extracted_or_below_threshold"
    assert pd.read_csv(root / "feature_table.tsv", sep="\t").loc[0, "QC2"] == 0


@pytest.mark.parametrize("count", [0, 1, 3, 4])
def test_insufficient_qc_blocks_correction_not_diagnostics(tmp_path, count):
    workspace, root, binding, raw = extracted(tmp_path, qc_count=count)
    result = q.run_lcms_qc_postprocessing(binding, workspace / "diagnose", policy())
    assert result["summary"]["correction_reasons"] == {"insufficient_pooled_qc_injections": 3}
    with pytest.raises(q.LCMSCorrectionUnavailable, match="insufficient_pooled_qc_injections"):
        q.run_lcms_qc_postprocessing(binding, workspace / "correction", policy(enable=True))
    assert not (workspace / "correction").exists()


def test_five_qc_conservative_minimum_and_local_window(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path, qc_count=5)
    good = q.run_lcms_qc_postprocessing(binding, workspace / "valid", policy(enable=True))
    assert good["summary"]["corrected_feature_count"] == 3
    config = policy(enable=True, **{"correction": {"frac": 0.5}})
    with pytest.raises(q.LCMSCorrectionUnavailable, match="insufficient_lowess_window"):
        q.run_lcms_qc_postprocessing(binding, workspace / "unsafe_window", config)


def test_detection_fraction_and_sparse_features(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path)
    raw.loc[0, [f"QC{i}" for i in range(3)]] = 0
    raw.loc[1, "QC1"] = 0
    raw.to_csv(root / "feature_table.tsv", sep="\t", index=False)
    binding = q.inspect_lcms_completed_output(root, workspace=workspace)
    config = policy(enable=True, **{"correction": {"min_qc_detection_fraction": 1.0}})
    result = q.run_lcms_qc_postprocessing(binding, workspace / "subset", config)
    assert result["summary"]["corrected_feature_count"] == 1
    diagnostics = pd.read_csv(workspace / "subset/feature_diagnostics.tsv", sep="\t")
    assert list(diagnostics.correction_reason) == ["insufficient_detected_positive_qc", "qc_detection_below_policy", "eligible"]


def test_unknown_blank_is_not_zero_and_filter_requires_role(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path, blanks=0)
    q.run_lcms_qc_postprocessing(binding, workspace / "diagnose", policy())
    diagnostics = pd.read_csv(workspace / "diagnose/feature_diagnostics.tsv", sep="\t")
    assert diagnostics.blank_to_reference_ratio.isna().all()
    assert set(diagnostics.blank_policy_reason) == {"missing_blank_injections"}
    with pytest.raises(ValueError, match="requires actual blank"):
        q.run_lcms_qc_postprocessing(binding, workspace / "filter", policy(filtering=True))


def test_real_scope_three_qc_and_blank_without_biological(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path, qc_count=3, biological=False)
    result = q.run_lcms_qc_postprocessing(binding, workspace / "pool_diagnostics", policy(reference="pooled_qc"))
    assert result["summary"]["role_counts"] == {"biological": 0, "pooled_qc": 3, "blank": 1}
    assert any("No biological injections" in s for s in result["summary"]["limitations"])
    with pytest.raises(q.LCMSCorrectionUnavailable):
        q.run_lcms_qc_postprocessing(binding, workspace / "invalid_real_claim", policy(enable=True, reference="pooled_qc"))


def test_missing_reference_and_all_filter_failure(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path, biological=False)
    with pytest.raises(ValueError, match="declared reference-role"):
        q.run_lcms_qc_postprocessing(binding, workspace / "filter", policy(filtering=True))
    raw.loc[:, "Blank0"] = 1e6
    raw.to_csv(root / "feature_table.tsv", sep="\t", index=False)
    binding = q.inspect_lcms_completed_output(root, workspace=workspace)
    with pytest.raises(ValueError, match="retained no features"):
        q.run_lcms_qc_postprocessing(binding, workspace / "empty", policy(filtering=True, reference="pooled_qc"))
    assert not (workspace / "empty").exists()


def test_zero_reference_and_detection_guard(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path)
    raw.loc[0, ["BioBefore", "BioInside", "BioAfter"]] = 0
    raw.loc[1, ["BioBefore", "BioInside"]] = 0
    raw.to_csv(root / "feature_table.tsv", sep="\t", index=False)
    binding = q.inspect_lcms_completed_output(root, workspace=workspace)
    q.run_lcms_qc_postprocessing(binding, workspace / "diagnose", policy())
    diagnostics = pd.read_csv(workspace / "diagnose/feature_diagnostics.tsv", sep="\t")
    assert list(diagnostics.blank_policy_reason)[:2] == ["reference_no_extracted_signal", "reference_no_extracted_signal"]
    assert diagnostics.loc[0:1, "blank_to_reference_ratio"].isna().all()


def test_explicit_qc_exclusions_and_no_invented_ids(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path)
    config = policy(enable=True, **{"correction": {"excluded_qc_sample_ids": ["QC0", "QC1", "QC2"]}})
    with pytest.raises(q.LCMSCorrectionUnavailable, match="insufficient_pooled_qc_injections"):
        q.run_lcms_qc_postprocessing(binding, workspace / "blocked", config)
    config = policy(**{"correction": {"excluded_qc_sample_ids": ["BioInside"]}})
    with pytest.raises(ValueError, match="actual pooled QC"):
        q.run_lcms_qc_postprocessing(binding, workspace / "wrong_role", config)


def test_qc_order_gap_stops_correction(tmp_path):
    def mutate(root):
        p = root / "provenance.json"; body = json.loads(p.read_text())
        for records in (body["manifest"]["runs"], body["inputs"]): records[6]["injection_order"] = 1000
        p.write_text(json.dumps(body))
        qc = pd.read_csv(root / "sample_qc.csv"); qc.loc[6, "injection_order"] = 1000; qc.to_csv(root / "sample_qc.csv", index=False)
    workspace, root, binding, raw = extracted(tmp_path, mutation=mutate)
    with pytest.raises(q.LCMSCorrectionUnavailable, match="qc_order_gap_exceeds_policy"):
        q.run_lcms_qc_postprocessing(binding, workspace / "gap", policy(enable=True))


def test_direct_lowess_matches_author_api_at_fixed_settings():
    from statsmodels.nonparametric.smoothers_lowess import lowess
    x = np.arange(1, 22, 3, dtype=float); y = 1000 * (1 + .02 * x + .001 * x**2)
    correction = q.LOWESSCorrection(mode="qc_lowess_median_rescale")
    fitted, score, reason = q._lowess_curve(x, y, correction, q._Budget())
    expected = lowess(y, x, frac=.75, it=3, delta=0, is_sorted=True, missing="raise", return_sorted=False)
    np.testing.assert_array_equal(fitted, expected)
    assert reason == "eligible" and score >= 0


def test_nonpositive_fitting_diagnostics_stop(monkeypatch):
    import statsmodels.nonparametric.smoothers_lowess as low
    monkeypatch.setattr(low, "lowess", lambda y, x, **kwargs: -np.ones(len(y)))
    curve, score, reason = q._lowess_curve(np.arange(7, dtype=float), np.ones(7), q.LOWESSCorrection(), q._Budget())
    assert curve is None and reason == "nonpositive_or_nonfinite_fit"


def test_heldout_quality_guard_prevents_overfit():
    x = np.arange(7, dtype=float); y = np.array([1, 100, 1, 100, 1, 100, 1], dtype=float)
    curve, score, reason = q._lowess_curve(x, y, q.LOWESSCorrection(max_loocv_relative_rmse=.05), q._Budget())
    assert curve is None and reason in {"heldout_qc_error_exceeds_policy", "nonpositive_or_nonfinite_fit", "nonpositive_or_nonfinite_heldout_fit"}


@pytest.mark.parametrize("payload", [
    {}, {"blank": {"reference_role": "biological"}},
    {"blank": {"reference_role": "biological", "max_blank_to_reference_ratio": .2, "detection_area_threshold": 1.0, "min_reference_detection_fraction": .5}, "clinical_labels": [0, 1]},
])
def test_policy_requires_explicit_parameters_and_rejects_labels(payload):
    with pytest.raises(ValidationError): q.LCMSQCConfiguration.model_validate(payload)


@pytest.mark.parametrize("key,value", [("min_qc_points", 4), ("frac", 0.0), ("robust_iterations", 6), ("max_qc_gap_fraction", 0.0), ("max_loocv_relative_rmse", float("nan")), ("excluded_qc_sample_ids", ["QC1", "QC1"])])
def test_correction_parameter_bounds(key, value):
    with pytest.raises(ValidationError): policy(**{"correction": {key: value}})


@pytest.mark.parametrize("key,value", [("max_runs", 33), ("max_features", 50_001), ("max_bytes", 512 * 1024**2 + 1), ("timeout_seconds", 601)])
def test_limits_never_expand(key, value):
    with pytest.raises(ValidationError): policy(**{"limits": {key: value}})


@pytest.mark.parametrize("file", [".complete.json", "feature_table.tsv", "provenance.json", "sample_qc.csv", "qc.png"])
def test_native_missing_artifacts_rejected(tmp_path, file):
    with pytest.raises(ValueError, match="incomplete"):
        extracted(tmp_path, mutation=lambda root: (root / file).unlink())


@pytest.mark.parametrize("mutation", ["marker", "version", "summary_count", "qc_role", "pool", "duplicate_order", "input_sha", "table_order", "negative", "nan", "empty", "duplicate_feature"])
def test_native_binding_rejects_malformed_metadata_and_measurements(tmp_path, mutation):
    def change(root):
        if mutation == "marker":
            path = root / ".complete.json"; obj = json.loads(path.read_text()); obj["engine"] = "other"; path.write_text(json.dumps(obj))
        elif mutation in {"version", "pool", "duplicate_order", "input_sha"}:
            path = root / "provenance.json"; obj = json.loads(path.read_text())
            if mutation == "version": obj["source_version"] = "1.0"
            if mutation == "pool": obj["manifest"]["runs"][1]["qc_pool_id"] = "different"
            if mutation == "duplicate_order": obj["manifest"]["runs"][1]["injection_order"] = obj["manifest"]["runs"][0]["injection_order"]
            if mutation == "input_sha": obj["inputs"][0]["sha256"] = "b" * 64
            path.write_text(json.dumps(obj))
        elif mutation == "summary_count":
            path = root / "summary.json"; obj = json.loads(path.read_text()); obj["feature_count"] = 123; path.write_text(json.dumps(obj))
        elif mutation == "qc_role":
            path = root / "sample_qc.csv"; data = pd.read_csv(path); data.loc[0, "role"] = "biological"; data.to_csv(path, index=False)
        else:
            path = root / "feature_table.tsv"; data = pd.read_csv(path, sep="\t")
            if mutation == "table_order": data = data[list(data.columns[:-2]) + list(data.columns[-2:][::-1])]
            if mutation == "negative": data.loc[0, "QC0"] = -1
            if mutation == "nan": data.loc[0, "QC0"] = np.nan
            if mutation == "empty": data = data.iloc[:0]
            if mutation == "duplicate_feature": data.loc[1, "id_number"] = data.loc[0, "id_number"]
            data.to_csv(path, sep="\t", index=False)
    with pytest.raises((ValueError, ValidationError)): extracted(tmp_path, mutation=change)


def test_native_completion_hash_ledger_checked(tmp_path):
    def mutate(root):
        p = root / ".complete.json"; body = json.loads(p.read_text()); body["artifact_sha256"] = {"feature_table.tsv": "b" * 64}; p.write_text(json.dumps(body))
    with pytest.raises(ValueError, match="ledger"): extracted(tmp_path, mutation=mutate)


def shared_native_receipt(workspace, root, *, legacy=True):
    provenance = json.loads((root / "provenance.json").read_text())
    directory = workspace / "method_inputs/snapshot"; directory.mkdir(parents=True)
    manifest = directory / "input.method.json"
    manifest.write_text(json.dumps(provenance["manifest"], indent=2))
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    provenance["input_manifest_sha256"] = digest
    (root / "provenance.json").write_text(json.dumps(provenance))
    spec = q.LCMSManifest.model_validate(provenance["manifest"])
    identity = hashlib.sha256(json.dumps([str(manifest), spec.model_dump(mode="json"),
        [(r.sample_id, record["bytes"]) for r, record in zip(spec.runs, provenance["inputs"])], "1.18.5", 2], sort_keys=True).encode()).hexdigest()[:16]
    files = [{"name": p.name, "bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        for p in root.iterdir() if p.name != ".complete.json"]
    receipt = {"task_key": "method_lcms_" + identity, "files": files}
    if not legacy: receipt["input_contract"] = {"path": manifest.relative_to(workspace).as_posix(), "sha256": digest}
    (root / "method_completion.json").write_text(json.dumps(receipt))
    return manifest


@pytest.mark.parametrize("legacy", [True, False])
def test_shared_native_legacy_and_explicit_binding_supported(tmp_path, legacy):
    workspace, root, old, raw = extracted(tmp_path)
    manifest = shared_native_receipt(workspace, root, legacy=legacy)
    binding = q.inspect_lcms_completed_output(root, workspace=workspace)
    before = source_hashes(root)
    q.run_lcms_qc_postprocessing(binding, workspace / "diagnose", policy())
    assert source_hashes(root) == before
    assert q.verify_lcms_qc_outputs(workspace / "diagnose", binding=binding, configuration=policy())
    manifest.write_text(manifest.read_text() + " ")
    assert not q.verify_lcms_qc_outputs(workspace / "diagnose", binding=binding, configuration=policy())


@pytest.mark.parametrize("mutation", ["manifest_changed", "manifest_foreign", "manifest_duplicate", "wrong_bytes", "wrong_task", "foreign_contract", "unknown_record"])
def test_native_legacy_receipt_cannot_weaken_ownership(tmp_path, mutation):
    workspace, root, old, raw = extracted(tmp_path)
    manifest = shared_native_receipt(workspace, root)
    p = root / "method_completion.json"; receipt = json.loads(p.read_text())
    if mutation == "manifest_changed": manifest.write_text(manifest.read_text() + " ")
    if mutation == "manifest_foreign": manifest.rename(tmp_path / "foreign.method.json")
    if mutation == "manifest_duplicate":
        other = workspace / "method_inputs/second"; other.mkdir(); (other / "input.method.json").write_bytes(manifest.read_bytes())
    if mutation == "wrong_bytes": receipt["files"][0]["bytes"] += 1
    if mutation == "wrong_task": receipt["task_key"] = "method_lcms_" + "a" * 16
    if mutation == "foreign_contract": receipt["input_contract"] = {"path": str(manifest), "sha256": hashlib.sha256(manifest.read_bytes()).hexdigest()}
    if mutation == "unknown_record": receipt["files"].append({"name": "foreign", "bytes": 1, "sha256": "a" * 64})
    p.write_text(json.dumps(receipt))
    with pytest.raises(ValueError): q.inspect_lcms_completed_output(root, workspace=workspace)


def test_optional_shared_qc_completion_has_strict_policy_binding(tmp_path):
    workspace, root, binding, raw, result = run(tmp_path)
    output = Path(result["output_dir"])
    directory = workspace / "method_inputs/policy"; directory.mkdir(parents=True)
    manifest = directory / "input.method.json"
    manifest.write_text(json.dumps({"method_id": q.METHOD_ID, "completed_output": root.relative_to(workspace).as_posix(),
        "source_binding_sha256": binding.binding_sha256, "configuration": policy().model_dump()}))
    sidecar = {"task_key": "method_lcms_qc_" + "a" * 16,
        "files": [{"name": name, "bytes": (output / name).stat().st_size, "sha256": hashlib.sha256((output / name).read_bytes()).hexdigest()} for name in result["files"]],
        "input_contract": {"path": manifest.relative_to(workspace).as_posix(), "sha256": hashlib.sha256(manifest.read_bytes()).hexdigest()}}
    receipt = output / "method_completion.json"; receipt.write_text(json.dumps(sidecar))
    assert q.verify_lcms_qc_outputs(output, binding=binding, configuration=policy())
    for change in ("no_binding", "bytes", "foreign", "wrong_policy", "source_binding"):
        modified = deepcopy(sidecar)
        if change == "no_binding": modified.pop("input_contract")
        if change == "bytes": modified["files"][0]["bytes"] += 1
        if change == "foreign": modified["input_contract"]["path"] = str(manifest)
        if change in {"wrong_policy", "source_binding"}:
            body = json.loads(manifest.read_text())
            if change == "wrong_policy": body["configuration"]["blank"]["max_blank_to_reference_ratio"] = 0.1
            else: body["source_binding_sha256"] = "b" * 64
            manifest.write_text(json.dumps(body)); modified["input_contract"]["sha256"] = hashlib.sha256(manifest.read_bytes()).hexdigest()
        receipt.write_text(json.dumps(modified))
        assert not q.verify_lcms_qc_outputs(output, binding=binding, configuration=policy())


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "unknown", "fake_metadata"])
def test_native_path_alias_and_unknown_files_rejected(tmp_path, kind):
    def mutate(root):
        if kind in {"symlink", "hardlink"}:
            original = root / "report.md"; saved = root.parent / "saved"; original.rename(saved)
            if kind == "symlink": original.symlink_to(saved)
            else: os.link(saved, original)
        if kind == "unknown": (root / "unregistered.json").write_text("{}")
        if kind == "fake_metadata": (root / "._report.md").write_bytes(b"not metadata")
    with pytest.raises(ValueError): extracted(tmp_path, mutation=mutate)


def test_verified_appledouble_ignored_readonly(tmp_path):
    def mutate(root): (root / "._report.md").write_bytes(b"\x00\x05\x16\x07native metadata")
    workspace, root, binding, raw = extracted(tmp_path, mutation=mutate)
    before = source_hashes(root)
    result = q.run_lcms_qc_postprocessing(binding, workspace / "diagnostics", policy())
    assert source_hashes(root) == before
    provenance = json.loads((Path(result["output_dir"]) / "provenance.json").read_text())
    assert provenance["ignored_verified_appledouble_metadata_count"] == 1


def test_bounded_rows_runs_bytes(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path)
    for limits in [q.LCMSQCLimits(max_features=2), q.LCMSQCLimits(max_runs=2), q.LCMSQCLimits(max_bytes=1)]:
        with pytest.raises(ValueError): q.inspect_lcms_completed_output(root, workspace=workspace, limits=limits)


def test_source_mutation_after_binding_and_before_publication(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path)
    p = root / "report.md"; p.write_text(p.read_text() + "mutation")
    with pytest.raises(ValueError, match="changed after"):
        q.run_lcms_qc_postprocessing(binding, workspace / "stale", policy())
    fresh = q.inspect_lcms_completed_output(root, workspace=workspace)
    def mutate(event):
        if event["stage"] == "lcms_qc_publish": p.write_text("external mutation during processing")
    with pytest.raises(ValueError, match="changed before"):
        q.run_lcms_qc_postprocessing(fresh, workspace / "mutation", policy(), progress_callback=mutate)
    assert not (workspace / "mutation").exists()
    assert not list(workspace.glob(".lcms-qc-staging-*"))


def test_extra_source_artifact_added_at_publish_is_not_ignored(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path)
    def mutate(progress):
        if progress["stage"] == "lcms_qc_publish": (root / "foreign.json").write_text("{}")
    with pytest.raises(ValueError): q.run_lcms_qc_postprocessing(binding, workspace / "new", policy(), progress_callback=mutate)
    assert not (workspace / "new").exists()


def test_qc_cv_and_drift_are_scale_invariant_and_not_overflowing():
    values = np.array([1, 2, 3, 4, 5], float)
    np.testing.assert_allclose(q._cv(values * 1e280), q._cv(values), rtol=1e-14)
    np.testing.assert_allclose(q._drift(np.arange(5), values * 1e280), q._drift(np.arange(5), values), rtol=1e-14)


def test_source_large_integer_order_cannot_collapse_to_duplicate_float(tmp_path):
    def mutate(root):
        p = root / "provenance.json"; body = json.loads(p.read_text())
        for records in (body["manifest"]["runs"], body["inputs"]): records[0]["injection_order"] = 2**53 + 1
        p.write_text(json.dumps(body))
    with pytest.raises(ValueError, match="exactly representable"): extracted(tmp_path, mutation=mutate)


def test_cancellation_and_timeout_cleanup(tmp_path, monkeypatch):
    workspace, root, binding, raw = extracted(tmp_path)
    event = Event(); event.set()
    with pytest.raises(InterruptedError): q.run_lcms_qc_postprocessing(binding, workspace / "pre_cancel", policy(), cancel_event=event)
    event.clear()
    def cancel(progress):
        if progress["stage"] == "lcms_qc_publish": event.set()
    with pytest.raises(InterruptedError): q.run_lcms_qc_postprocessing(binding, workspace / "cancel", policy(), cancel_event=event, progress_callback=cancel)
    assert not (workspace / "cancel").exists() and not list(workspace.glob(".lcms-qc-staging-*"))
    budget = q._Budget(1); budget.deadline = 0
    with pytest.raises(TimeoutError): budget.check()


def test_output_noclobber_ownership_and_path_json_rejection(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path)
    existing = workspace / "exists"; existing.mkdir()
    for output in [existing, root / "nested", root, workspace, tmp_path / "outside"]:
        with pytest.raises(ValueError): q.run_lcms_qc_postprocessing(binding, output, policy())
    alias = workspace / "alias"; alias.symlink_to(root, target_is_directory=True)
    with pytest.raises(ValueError): q.run_lcms_qc_postprocessing(binding, alias / "output", policy())
    with pytest.raises(TypeError): q.run_lcms_qc_postprocessing({"directory": str(root)}, workspace / "not_capability", policy())
    with pytest.raises(ValidationError): q.LCMSQCConfiguration.model_validate({**policy().model_dump(), "source_path": str(root)})


def test_publication_race_never_replaces_foreign_directory(tmp_path):
    workspace, root, binding, raw = extracted(tmp_path)
    destination = workspace / "race"
    def race(progress):
        if progress["stage"] == "lcms_qc_publish": destination.mkdir(); (destination / "foreign").write_text("preserve")
    with pytest.raises(FileExistsError): q.run_lcms_qc_postprocessing(binding, destination, policy(), progress_callback=race)
    assert (destination / "foreign").read_text() == "preserve"
    assert not (destination / ".complete.json").exists()


def test_cache_rejects_changed_outputs_extra_files_source_and_policy(tmp_path):
    workspace, root, binding, raw, result = run(tmp_path)
    output = Path(result["output_dir"])
    assert q.verify_lcms_qc_outputs(output, binding=binding, configuration=policy())
    assert not q.verify_lcms_qc_outputs(output, binding=binding, configuration=policy(filtering=True))
    (output / "extra").write_text("foreign")
    assert not q.verify_lcms_qc_outputs(output, binding=binding, configuration=policy())
    (output / "extra").unlink()
    saved = (output / "report.md").read_text(); (output / "report.md").write_text(saved + "mutated")
    assert not q.verify_lcms_qc_outputs(output, binding=binding, configuration=policy())
    (output / "report.md").write_text(saved)
    (root / "report.md").write_text("source mutated")
    assert not q.verify_lcms_qc_outputs(output, binding=binding, configuration=policy())


def test_plot_decodes_and_report_keeps_scientific_limits(tmp_path):
    from PIL import Image
    workspace, root, binding, raw, result = run(tmp_path, config=policy(enable=True))
    out = Path(result["output_dir"])
    with Image.open(out / "qc_before_after.png") as image:
        image.load(); assert image.size == (1920, 1360)
    report = (out / "report.md").read_text()
    assert "not exact original Dunn" in report and "never imputed" in report
    provenance = json.loads((out / "provenance.json").read_text())
    assert provenance["source_artifact_sha256_before"] == provenance["source_artifact_sha256_after"]
    assert provenance["implementation_kind"] == "independent_algorithm"
    assert not provenance["resource_use"]["rss_cap_enforced"]


def test_schema_loading_does_not_import_optional_scientific_packages():
    import subprocess, sys
    code = """
import sys
import liquidbiopsy_agent.analysis
class Deny:
 def find_spec(self,name,path=None,target=None):
  if name.split('.')[0] in {'numpy','pandas','scipy','statsmodels','matplotlib','asari','torch'}:
   raise ImportError('optional science blocked: '+name)
sys.meta_path.insert(0,Deny())
from liquidbiopsy_agent.analysis.lcms_qc_postprocessing import LCMSQCConfiguration
LCMSQCConfiguration(blank={'reference_role':'biological','max_blank_to_reference_ratio':0.2,'detection_area_threshold':1.0,'min_reference_detection_fraction':0.5})
"""
    result = subprocess.run([sys.executable, "-c", code], text=True, capture_output=True)
    assert result.returncode == 0, result.stderr

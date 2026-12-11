"""Useful result semantics without visit identities, raw values or free prose."""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest

from liquidbiopsy_agent.agent import privacy


CANARY = "PRIVATE_VISIT_PATIENT_CANARY_2039"
SEQUENCE = "ACGT" * 32
STEM = "cfdna_raw_variants__longitudinal_"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key, directory in (
        ("LIQUIDBIOPSY_CONFIG_DIR", "config"), ("LIQUID_BIOPSY_DATA_ROOT", "data"),
        ("LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT", "outputs"), ("LIQUID_BIOPSY_TASK_STATE_ROOT", "state"),
        ("LIQUID_BIOPSY_SKILLS_ROOT", "skills"), ("LIQUID_AGENT_USER_MEMORY_ROOT", "memory"),
        ("MPLCONFIGDIR", "mpl"),
    ):
        monkeypatch.setenv(key, str(tmp_path / directory))
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    for key in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "LIQUIDBIOPSY_LLM_API_KEY"):
        monkeypatch.setenv(key, "")


def _native_shape(tmp_path):
    """Small schema fixture; real plotting conformity is checked separately."""
    audit = tmp_path / (STEM + "availability.json")
    table = tmp_path / (STEM + "summary.csv")
    rows = tmp_path / (STEM + "vaf_rows.csv")
    image = tmp_path / (STEM + "vaf_trajectory.png")
    audit.write_text(json.dumps({"time_mode": "numeric", "n_declared_visits": 6,
        "n_observed_visits": 4, "n_patients_omitted_by_display_limit": 0,
        "availability_counts": {"observed": 4, "qc_failed": 1, "not_collected": 1},
        "interpretation_limits": [CANARY, SEQUENCE], "optional_metadata_columns": [CANARY],
        "private_payload": {CANARY: SEQUENCE}}))
    table.write_text("sample_id,patient_id,time_mode,availability,assay_transition,assay_version,detection_threshold,measured_median_vaf,treatment\n" +
        "\n".join(f"{CANARY}_{i},{CANARY},numeric,{state},{transition},{version},{threshold},0.123456789,{SEQUENCE}" for i, (state, transition, version, threshold) in enumerate([
            ("observed", "False", "A", "0.001"), ("observed", "False", "A", "0.001"),
            ("not_collected", "False", "A", "0.001"), ("qc_failed", "False", "A", "0.001"),
            ("observed", "True", "B", "0.001"), ("observed", "True", "B", "0.002"),
        ])) + "\n")
    rows.write_text(f"patient_id,vaf\n{CANARY},0.123456789\n")
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + CANARY.encode())
    return audit, table, rows, image


def _assert_private(value, paths):
    wire = json.dumps(value)
    for secret in (CANARY, SEQUENCE, "0.123456789", "0.001", "0.002", *map(str, paths)):
        assert secret not in wire
    assert "patient_id" not in wire and "measured_median_vaf" not in wire
    assert value["records_disclosed"] is False


def test_registered_timeline_results_share_only_verified_visit_semantics(tmp_path):
    paths = _native_shape(tmp_path)
    for path in paths:
        result = privacy.summarize_artifact(path, registered_artifacts=paths)
        assert result["summary_available"] is True
        summary = result["summary"]
        assert summary["n_declared_visits"] == 6 and summary["n_observed_visits"] == 4
        assert summary["availability_counts"] == {"not_collected": 1, "observed": 4, "qc_failed": 1}
        assert summary["assay_version_change_visits"] == 1
        assert summary["detection_threshold_change_visits"] == 1
        assert summary["assay_or_threshold_change_visits"] == 2
        assert "clinical MRD" in summary["interpretation_scope"]
        assert result["role"] not in {"figure", "table", "structured-output"}
        _assert_private(result, paths)
    listing = privacy.PrivacyGateway().tool_result("list_results", {}, artifacts=set(map(str, paths)))
    assert len(listing["registered_artifacts"]) == 4
    assert all(entry["role"] not in {"figure", "table", "structured-output"} for entry in listing["registered_artifacts"])
    assert CANARY not in json.dumps(listing)


def test_actual_native_plot_with_zero_missing_qc_failure_and_version_changes(tmp_path):
    from liquidbiopsy_agent.visualization.cfdna_raw_signal_suite import plot_longitudinal_vaf_trajectory
    visits = tmp_path / "visits.csv"
    variants = tmp_path / "variants.csv"
    visits.write_text("sample_id,patient_id,timepoint,visit_status,qc_status,assay_version,detection_threshold,treatment\n"
        f"001,{CANARY},0,collected,pass,A,0.001,{SEQUENCE}\n"
        f"002,{CANARY},7,collected,pass,A,0.001,\n"
        f"003,{CANARY},14,not_collected,,A,0.001,\n"
        f"004,{CANARY},21,collected,failed,A,0.001,\n"
        f"005,{CANARY},28,collected,pass,B,0.001,\n"
        f"006,{CANARY},35,collected,pass,B,0.002,\n")
    variants.write_text("sample_id,gene,vaf\n001,TP53,0.2\n002,TP53,0\n004,TP53,0.4\n005,TP53,0.1\n006,TP53,0.08\n")
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (visits, variants)}
    actual = plot_longitudinal_vaf_trajectory(variant_input=variants, sample_time_table=visits, output_dir=tmp_path / "outputs" / "native")
    paths = [Path(actual[k]) for k in ("availability_audit_json", "summary_csv", "vaf_rows_csv", "trajectory_figure")]
    assert paths[-1].read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    result = privacy.summarize_artifact(paths[0], registered_artifacts=paths)
    assert result["summary_available"] is True
    assert result["summary"]["availability_counts"] == {"not_collected": 1, "observed": 4, "qc_failed": 1}
    assert result["summary"]["assay_or_threshold_change_visits"] == 2
    _assert_private(result, [*paths, visits, variants])
    assert before == {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in before}


@pytest.mark.parametrize("mutation", ["unknown_mode", "boolean_count", "negative_count", "count_mismatch", "observed_mismatch", "unknown_category", "missing_count", "only_arbitrary_counts", "table_state", "table_mode", "table_transition", "duplicate_sample", "malformed_row"])
def test_invalid_native_audit_or_table_fails_closed_without_generic_fallback(tmp_path, mutation):
    paths = _native_shape(tmp_path); audit, table, *_ = paths
    value = json.loads(audit.read_text())
    if mutation == "unknown_mode": value["time_mode"] = CANARY
    elif mutation == "boolean_count": value["n_declared_visits"] = True
    elif mutation == "negative_count": value["n_observed_visits"] = -1
    elif mutation == "count_mismatch": value["n_declared_visits"] = 7
    elif mutation == "observed_mismatch": value["n_observed_visits"] = 5
    elif mutation == "unknown_category": value["availability_counts"][CANARY] = 0
    elif mutation == "missing_count": value.pop("n_observed_visits")
    elif mutation == "only_arbitrary_counts": value = {"sample_count": 999, "notes": CANARY}
    elif mutation == "table_state": table.write_text(table.read_text().replace("qc_failed", "observed"))
    elif mutation == "table_mode": table.write_text(table.read_text().replace("numeric", "categorical"))
    elif mutation == "table_transition": table.write_text(table.read_text().replace("True", "False"))
    elif mutation == "duplicate_sample": table.write_text(table.read_text().replace(CANARY + "_1", CANARY + "_0"))
    elif mutation == "malformed_row": table.write_text(table.read_text() + CANARY + "\n")
    audit.write_text(json.dumps(value))
    result = privacy.summarize_artifact(audit, registered_artifacts=paths)
    assert result["summary_available"] is False and "summary" not in result
    _assert_private(result, paths)


@pytest.mark.parametrize("scope", ["none", "missing_audit", "missing_summary", "missing_requested"])
def test_timeline_audit_requires_current_registered_scope(tmp_path, scope):
    paths = _native_shape(tmp_path)
    registered = None if scope == "none" else [p for i, p in enumerate(paths) if i != {"missing_audit": 0, "missing_summary": 1, "missing_requested": 3}[scope]]
    result = privacy.summarize_artifact(paths[-1], registered_artifacts=registered)
    assert result["summary_available"] is False


@pytest.mark.parametrize("which", [0, 1])
def test_registered_sibling_symlink_is_not_read(tmp_path, monkeypatch, which):
    paths = _native_shape(tmp_path); linked = paths[which]
    foreign = tmp_path / "foreign-private.dat"; foreign.write_bytes(linked.read_bytes())
    linked.unlink(); linked.symlink_to(foreign)
    original = privacy.os.open; opened = []
    def tracked(path, *args, **kwargs):
        opened.append(Path(path)); return original(path, *args, **kwargs)
    monkeypatch.setattr(privacy.os, "open", tracked)
    result = privacy.summarize_artifact(paths[-1], registered_artifacts=paths)
    assert result["summary_available"] is False
    assert linked not in opened and foreign not in opened


def test_registered_result_folder_link_is_not_an_audit_scope(tmp_path):
    actual = tmp_path / "actual"; actual.mkdir()
    paths = _native_shape(actual)
    alias = tmp_path / "linked-result"; alias.symlink_to(actual, target_is_directory=True)
    aliases = [alias / path.name for path in paths]
    result = privacy.summarize_artifact(aliases[-1], registered_artifacts=aliases)
    assert result["summary_available"] is False


def test_unrecognized_json_with_timeline_like_fields_is_not_a_false_summary(tmp_path):
    path = tmp_path / "unknown.json"
    path.write_text(json.dumps({"time_mode": "numeric", "n_declared_visits": 6,
        "availability_counts": {"observed": 6}, "patient_id": CANARY, "vaf": .4}))
    result = privacy.summarize_artifact(path, registered_artifacts=[path])
    assert result["summary_available"] is False and "summary" not in result
    assert CANARY not in json.dumps(result)


def test_wrong_extension_is_not_an_actual_native_timeline_artifact(tmp_path):
    paths = _native_shape(tmp_path)
    fake = tmp_path / (STEM + "vaf_trajectory.txt")
    fake.write_text(CANARY)
    result = privacy.summarize_artifact(fake, registered_artifacts=[*paths, fake])
    assert result["summary_available"] is False and result["role"] == "report"


def test_duplicate_json_fields_and_single_visit_patients_are_not_native_audits(tmp_path):
    paths = _native_shape(tmp_path)
    value = paths[0].read_text()
    paths[0].write_text(value.replace('"n_declared_visits": 6', '"n_declared_visits": 6, "n_declared_visits": 6'))
    assert privacy.summarize_artifact(paths[-1], registered_artifacts=paths)["summary_available"] is False
    paths[0].write_text(value)
    paths[1].write_text(paths[1].read_text().replace(f"{CANARY}_0,{CANARY},", f"{CANARY}_0,ONE_OFF_PATIENT,"))
    assert privacy.summarize_artifact(paths[-1], registered_artifacts=paths)["summary_available"] is False


def test_hardlinked_or_oversized_audit_is_not_read(tmp_path, monkeypatch):
    paths = _native_shape(tmp_path)
    foreign = tmp_path / "hardlink.json"
    foreign.hardlink_to(paths[0])
    assert privacy.summarize_artifact(paths[-1], registered_artifacts=paths)["summary_available"] is False
    foreign.unlink()
    paths[0].write_bytes(b" " * 256001)
    original = privacy.os.open
    opened = []
    def tracked(path, *args, **kwargs):
        opened.append(Path(path)); return original(path, *args, **kwargs)
    monkeypatch.setattr(privacy.os, "open", tracked)
    assert privacy.summarize_artifact(paths[-1], registered_artifacts=paths)["summary_available"] is False
    assert paths[0] not in opened


def test_lcms_actual_diagnostic_columns_get_scientifically_named_finite_aggregates(tmp_path):
    path = tmp_path / "feature_diagnostics.tsv"
    (tmp_path / "summary.json").write_text(json.dumps({"method_id": "lcms_qc_postprocessing"}))
    fields = list(privacy._METRIC_LABELS)
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(["feature_id", "private_annotation", "mz", "qc_order_min", *fields])
        writer.writerow([CANARY, SEQUENCE, 999991, 799991, *([1] * len(fields))])
        writer.writerow([CANARY + "_2", SEQUENCE, 999992, 799992, *([3] * len(fields))])
        writer.writerow([CANARY + "_3", SEQUENCE, 999993, 799993, *(["nan"] * len(fields))])
    result = privacy.summarize_artifact(path, registered_artifacts=[path])
    assert "blank/drift" in result["role"]
    assert {m["metric"] for m in result["metrics"]} == set(fields)
    for metric in result["metrics"]:
        assert metric["finite_count"] == 2 and metric["missing_count"] == 1 and metric["mean"] == 2
        assert metric["scientific_label"] == privacy._METRIC_LABELS[metric["metric"]]
        assert not {"min", "max", "minimum", "maximum", "values", "rows"}.intersection(metric)
    wire = json.dumps(result)
    for secret in (CANARY, SEQUENCE, str(path), "999991", "799991", "private_annotation", "feature_id", "qc_order_min"):
        assert secret not in wire


def test_lcms_single_value_nonfinite_and_text_canaries_are_not_exported(tmp_path):
    path = tmp_path / "feature_diagnostics.tsv"
    path.write_text("feature_id,blank_median_area,qc_cv_before_percent\n".replace(",", "\t") +
        f"{CANARY}\t0.987654321\t{CANARY}\n" + "other\tinf\t10\n")
    result = privacy.summarize_artifact(path)
    assert result["metrics"] == [{"field_id": "column:1", "metric": "blank_median_area", "finite_count": 1,
        "missing_count": 1, "scientific_label": privacy._METRIC_LABELS["blank_median_area"]}]
    assert CANARY not in json.dumps(result) and "0.987654321" not in json.dumps(result)


@pytest.mark.parametrize("status", ["complete", "not_complete", CANARY, "completed", "unknown", None, {}, True])
def test_task_completion_is_exact_enum_independent_of_ready(status):
    result = privacy.PrivacyGateway().tool_result("inspect_workspace", {"evidence": {"input_counts": {"sample_time_tables": 1}},
        "tasks": [{"key": "cfdna_raw_signal_visualization", "title": "cfDNA figures", "ready": False,
                   "completion_status": status, "missing_inputs": []}]}, artifacts=set())
    task = result["tasks"][0]
    assert task["ready"] is False
    if status in ("complete", "not_complete"):
        assert task["completion_status"] == status
    else:
        assert "completion_status" not in task
    assert result["evidence"]["input_counts"] == {"sample_time_tables": 1}
    assert CANARY not in json.dumps(result)


def _lcms_detection_bundle(tmp_path, *, blank_values=(0, 1, 3, 9), blank_counts=(2,), pooled=(3, 4), person=""):
    summary = tmp_path / "summary.json"
    samples = tmp_path / "sample_qc.csv"
    features = tmp_path / "feature_qc.csv"
    summary.write_text(json.dumps({"engine": "lcms_feature_extraction", "sample_count": len(pooled) + len(blank_counts),
                                   "feature_count": len(blank_values), "blank_count": len(blank_counts),
                                   "pooled_qc_count": len(pooled)}))
    with samples.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["sample_id", "role", "patient_id", "detected_features_area_gt_1"])
        for i, n in enumerate(pooled):
            writer.writerow([f"{CANARY}-QC-{i}", "pooled_qc", person, n])
        for i, n in enumerate(blank_counts):
            writer.writerow([f"{CANARY}-blank-{i}", "blank", "", n])
    with features.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["feature_id", "blank_mean_area"])
        for i, value in enumerate(blank_values):
            writer.writerow([f"{CANARY}-ion-{i}", value])
    paths = [summary, samples, features]
    (tmp_path / ".complete.json").write_text(json.dumps({"engine": "lcms_feature_extraction", "version": 1,
        "artifact_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}}))
    return paths


def test_lcms_control_detection_is_registered_fixed_scope_and_never_lists_injections(tmp_path):
    paths = _lcms_detection_bundle(tmp_path)
    for p in paths:
        response = privacy.summarize_artifact(p, registered_artifacts=iter(paths))
        summary = response["technical_control_detection"]
        assert summary["features_with_mean_blank_area_gt_1"] == 2
        assert summary["blank_injections"] == 1
        assert summary["pooled_qc_injections"] == 2
        assert "do not establish repeatability or retention-time stability" in summary["scope"]
        assert summary["mean_detected_features_per_pooled_qc_injection_area_gt_1"] == 3.5
        assert summary["measured_comparison"] == ("At area > 1 the extraction blank had 2 detected MS1 features, "
                                                  "compared with a mean of 3.50 per pooled QC injection (n = 2).")
        assert response["records_disclosed"] is False
        assert CANARY not in json.dumps(response)
    paths[2].write_text(paths[2].read_text() + "tampered,99\n")
    assert "technical_control_detection" not in privacy.summarize_artifact(paths[1], registered_artifacts=paths)


@pytest.mark.parametrize("case", ["unregistered", "lone_pool", "biological_link", "mismatch", "multiple_blanks", "nonfinite", "linked"])
def test_lcms_control_detection_withholds_unsupported_detail(tmp_path, case):
    paths = _lcms_detection_bundle(tmp_path, pooled=(1,) if case == "lone_pool" else (3, 4),
        person=CANARY if case == "biological_link" else "", blank_counts=(1, 3) if case == "multiple_blanks" else
        (3,) if case == "mismatch" else (2,), blank_values=(0, 1, 4, float("nan")) if case == "nonfinite" else (0, 1, 3, 9))
    if case == "linked":
        other = tmp_path / "other.csv"
        paths[2].rename(other)
        paths[2].symlink_to(other)
    result = privacy.summarize_artifact(paths[1], registered_artifacts=paths[1:] if case == "unregistered" else paths)
    if case == "lone_pool":
        assert "mean_detected_features_per_pooled_qc_injection_area_gt_1" not in result["technical_control_detection"]
    elif case == "multiple_blanks":
        summary = result["technical_control_detection"]
        assert summary["features_with_mean_blank_area_gt_1"] == 2 and summary["blank_injections"] == 2
        assert "exactly one blank" in summary["scope"]
    else:
        assert "technical_control_detection" not in result
    assert CANARY not in json.dumps(result)


@pytest.mark.parametrize("mutation", ["valid", "missing_registration", "changed", "mixed_pools", "flat_trace", "short_overlap"])
def test_lcms_tic_agreement_requires_registered_same_pool_native_profiles(tmp_path, mutation):
    from math import cos, sin
    paths = _lcms_detection_bundle(tmp_path, pooled=(2, 3, 4))
    summary, samples, _ = paths
    rows = list(csv.DictReader(samples.read_text().splitlines()))
    for i, row in enumerate(rows):
        row["qc_pool_id"] = ("another" if i == 1 and mutation == "mixed_pools" else CANARY) if row["role"] == "pooled_qc" else ""
    with samples.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    tic = tmp_path / "tic.csv"
    with tic.open("w", newline="") as handle:
        w = csv.writer(handle)
        w.writerow(["sample_id", "rt_seconds", "tic"])
        for i, row in enumerate(rows):
            for t in range(10 if mutation == "short_overlap" else 60):
                wave = sin(t / 5) if i == 0 else cos(t / 5) if i == 1 else sin(t / 5) + cos(t / 5)
                w.writerow([row["sample_id"], t, 100 if mutation == "flat_trace" and i == 1 else 100 + wave])
    paths.append(tic)
    receipt = tmp_path / ".complete.json"
    marker = json.loads(receipt.read_text())
    marker["artifact_sha256"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    receipt.write_text(json.dumps(marker))
    if mutation == "changed":
        tic.write_text(tic.read_text() + "unexpected,100,0\n")
    registered = paths[:-1] if mutation == "missing_registration" else paths
    result = privacy.summarize_artifact(samples, registered_artifacts=registered)
    controls = result["technical_control_detection"]
    assert controls["pooled_qc_detection_count_cv_percent"] == pytest.approx(33.333, abs=1e-3)
    if mutation == "valid":
        check = controls["same_pool_raw_tic_agreement"]
        assert check["common_grid_seconds"] == 60 and check["pooled_qc_pairs"] == 3
        assert .45 < check["mean_pairwise_pearson_r"] < .55
        lo, hi = check["pairwise_r_span_outward_tenths"]
        assert lo <= .1 and hi >= .7
        assert "No pass/fail threshold" in check["scope"]
    else:
        assert "same_pool_raw_tic_agreement" not in controls
    assert CANARY not in json.dumps(result) and result["records_disclosed"] is False

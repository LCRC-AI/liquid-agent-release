"""Actual read-only intake meets an explicit per-role remote-summary boundary."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from liquidbiopsy_agent.agent.privacy import PrivacyGateway, source_intake_review_summary, workspace_summary
from liquidbiopsy_agent.methods.intake_review import review_source_intake


CANARY = "PRIVATE_INTAKE_PATIENT_GENE_CANARY_2039"
SEQUENCE = "ACGT" * 40


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key, directory in (
        ("LIQUIDBIOPSY_CONFIG_DIR", "config"), ("LIQUID_BIOPSY_DATA_ROOT", "data"),
        ("LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT", "outputs"), ("LIQUID_BIOPSY_TASK_STATE_ROOT", "state"),
        ("LIQUID_BIOPSY_SKILLS_ROOT", "skills"), ("LIQUID_AGENT_USER_MEMORY_ROOT", "memory"),
    ):
        monkeypatch.setenv(key, str(tmp_path / directory))
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    for key in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "LIQUIDBIOPSY_LLM_API_KEY"):
        monkeypatch.setenv(key, "")


@pytest.fixture(scope="module")
def builder():
    path = Path(__file__).resolve().parents[1] / "scripts/upgrade_live_skill_fixtures.py"
    spec = importlib.util.spec_from_file_location("private_intake_gateway_fixtures", path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def _envelope(reviews):
    return {"schema": "liquid_source_intake_review_v1", "status": "complete", "analysis_started": False,
        "scientific_provenance_validated": False, "individual_records_disclosed": False,
        "candidate_file_count": len(reviews), "recognized_file_count": len(reviews),
        "unrecognized_file_count": 0, "rejected_file_count": 0, "unsafe_alias_count": 0,
        "scan_depth_limit_reached": False, "reviews": reviews}


def _aggregate(n=2):
    return {"supplied_count": n, "valid_count": n, "missing_count": 0, "invalid_count": 0,
        "mean": .987654321, "sample_sd": .123456789, "rows": [CANARY], "source_path": CANARY}


@pytest.mark.parametrize("case_id,role", [
    ("upgrade-s01-targeted-cfrna-intake", "capture_panel"),
    ("upgrade-s02-multi-mark-hierarchy", "mark_hierarchy"),
    ("upgrade-s03-mrd-design-contract", "mrd_design_metadata"),
    ("upgrade-s05-platelet-material-qc", "platelet_handling_metadata"),
    ("upgrade-s07-breakend-identifiability", "breakend_metadata"),
    ("upgrade-s08-paired-fluid-context", "paired_fluid_metadata"),
])
def test_actual_original_live_fixture_intake_reaches_gateway_without_job_or_mutation(tmp_path, builder, case_id, role):
    source = tmp_path / "data/source"
    repo = Path(__file__).resolve().parents[1]
    builder.build({"id": case_id}, source, repo)
    before = {str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest() for p in source.rglob("*") if p.is_file()}
    actual = review_source_intake(source)
    assert actual["status"] == "complete"
    mapped = PrivacyGateway().tool_result("inspect_workspace", {"evidence": {"source_intake_review": actual}, "tasks": []}, artifacts=set())
    safe = mapped["evidence"]["source_intake_review"]
    record = next(r for r in safe["reviews"] if r["role"] == role)
    original = next(r for r in actual["reviews"] if r["role"] == role)
    assert record["row_count"] == original["row_count"] and record["structural_schema_recognized"] is True
    assert all(safe[k] is False for k in ("analysis_started", "scientific_provenance_validated", "individual_records_disclosed"))
    assert "DEMO_" not in json.dumps(mapped) and str(source) not in json.dumps(mapped)
    assert not list(source.glob("*.assay.json")) and not (source / "analysis").exists()
    assert before == {str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest() for p in source.rglob("*") if p.is_file()}
    if role == "capture_panel":
        assert record["negative_control_targets_present_count"] == original["negative_control_targets_present_count"]
    elif role == "mark_hierarchy":
        assert record["patient_count"] == 2 and record["mark_count"] == 3
    elif role == "mrd_design_metadata":
        assert record["row_count"] == 1 and record["unique_molecules_supplied"]
        assert all(type(value) is bool for key, value in record.items() if key not in {"role", "row_count"})
        assert "3500" not in json.dumps(record) and "18000" not in json.dumps(record)
    elif role == "platelet_handling_metadata":
        assert record["purity_percent"]["mean"] == 92.5 and record["drug_exposure_unknown_count"] == 8
    elif role == "breakend_metadata":
        assert record["reciprocal_duplicate_record_count"] == 1 and record["uncovered_record_count"] == 1
    elif role == "paired_fluid_metadata":
        assert record["synchronous_pair_count"] == 1 and record["asynchronous_pair_count"] == 1
        assert "not only synchronous" in record["interpretation_scope"] and "thresholds" in record["interpretation_scope"]


def test_all_role_maps_strip_identifiers_prose_arrays_unknown_counts_and_mrd_values():
    roles = ["numeric_matrix", "capture_panel", "sample_hierarchy", "mark_hierarchy", "mrd_design_metadata",
             "platelet_handling_metadata", "breakend_metadata", "paired_fluid_metadata"]
    reviews = [{"role": role, "row_count": 2, "structural_schema_recognized": True,
        "patient_id": CANARY, "path": CANARY, "sequence": SEQUENCE, "notes": CANARY,
        "records": [{"sample_count": 90907060504321}], "unknown_patient_number": 90907060504321} for role in roles]
    reviews[0].update(sample_column_count=2, numeric_values=_aggregate(), all_supplied_values_nonnegative_integers=True)
    reviews[1].update(negative_control_targets_present_count=2, negative_control_values=_aggregate())
    reviews[4].update(unique_molecules_supplied=True, unique_molecules_valid=True, unique_molecules=9384756,
                       plasma_volume=4.9876543, mean=3500, input_mass={"mean": 90907060504321}, tracked_loci=[CANARY])
    reviews[5].update(unique_sample_count=2, purity_percent=_aggregate())
    reviews[7].update(patient_count=2, processing_hours=_aggregate())
    raw = _envelope(reviews); raw.update(patient_ids=[CANARY], local_paths=[CANARY], body=SEQUENCE)
    safe = source_intake_review_summary(raw)
    assert len(safe["reviews"]) == 8
    assert all(secret not in json.dumps(safe) for secret in (CANARY, SEQUENCE, "90907060504321", "9384756", "4.9876543", "3500"))
    assert safe["reviews"][4] == {"role": "mrd_design_metadata", "row_count": 2, "structural_schema_recognized": True,
        "unique_molecules_supplied": True, "unique_molecules_valid": True}
    assert safe["reviews"][0]["numeric_values"]["mean"] == .987654321
    assert "raw" not in safe
    assert "rows" not in safe["reviews"][0]["numeric_values"]


@pytest.mark.parametrize("role,count_field,aggregate_field", [
    ("numeric_matrix", "sample_column_count", "numeric_values"),
    ("capture_panel", "negative_control_targets_present_count", "negative_control_values"),
    ("platelet_handling_metadata", "unique_sample_count", "purity_percent"),
    ("paired_fluid_metadata", "patient_count", "processing_hours"),
])
@pytest.mark.parametrize("denominator", [0, 1, CANARY, None, True])
def test_stale_helpers_cannot_export_means_without_distinct_contributor_gates(role, count_field, aggregate_field, denominator):
    row = {"role": role, "row_count": 2, "structural_schema_recognized": True, count_field: denominator, aggregate_field: _aggregate()}
    safe = source_intake_review_summary(_envelope([row]))["reviews"][0]
    assert "mean" not in safe[aggregate_field] and "sample_sd" not in safe[aggregate_field]
    assert CANARY not in json.dumps(safe)


@pytest.mark.parametrize("mutation", ["one_value", "contradictory_counts", "bool_count", "negative_count", "string_mean", "nonfinite_mean", "negative_sd", "oversized_int_mean"])
def test_invalid_or_single_value_aggregates_never_disclose_numbers(mutation):
    item = _aggregate()
    if mutation == "one_value": item.update(valid_count=1, supplied_count=1)
    elif mutation == "contradictory_counts": item["supplied_count"] = 3
    elif mutation == "bool_count": item["valid_count"] = True
    elif mutation == "negative_count": item["missing_count"] = -1
    elif mutation == "string_mean": item["mean"] = CANARY
    elif mutation == "nonfinite_mean": item["mean"] = float("inf")
    elif mutation == "negative_sd": item["sample_sd"] = -1
    elif mutation == "oversized_int_mean": item["mean"] = 2**10000
    row = {"role": "platelet_handling_metadata", "row_count": 2, "structural_schema_recognized": True, "unique_sample_count": 2, "purity_percent": item}
    safe = source_intake_review_summary(_envelope([row]))
    assert "mean" not in safe["reviews"][0].get("purity_percent", {})
    assert CANARY not in json.dumps(safe, allow_nan=False)


@pytest.mark.parametrize("mutation", ["schema", "status", "analysis", "provenance", "disclosure", "reviews_type", "too_many"])
def test_unknown_or_claimed_executed_review_schema_fails_closed(mutation):
    raw = _envelope([])
    if mutation == "schema": raw["schema"] = CANARY
    elif mutation == "status": raw["status"] = CANARY
    elif mutation == "analysis": raw["analysis_started"] = True
    elif mutation == "provenance": raw["scientific_provenance_validated"] = True
    elif mutation == "disclosure": raw["individual_records_disclosed"] = True
    elif mutation == "reviews_type": raw["reviews"] = {"patient_id": CANARY}
    elif mutation == "too_many": raw["reviews"] = [{}] * 33
    assert source_intake_review_summary(raw) == {}
    assert "source_intake_review" not in workspace_summary({"source_intake_review": raw})


@pytest.mark.parametrize("status", ["invalid_budget", "source_unavailable", "source_changed", "cancelled", "bounded_review_incomplete"])
def test_partial_or_failed_reviews_never_reuse_stale_role_results(status):
    raw = _envelope([{"role": "mrd_design_metadata", "row_count": 1, "structural_schema_recognized": True,
                     "unique_molecules_supplied": True}]); raw["status"] = status
    safe = source_intake_review_summary(raw)
    assert safe["status"] == status and safe["reviews"] == []


def test_unreviewed_roles_and_bool_counts_do_not_gain_structural_truth():
    raw = _envelope([{"role": CANARY, "row_count": 2, "structural_schema_recognized": True},
        {"role": "mrd_design_metadata", "row_count": True, "structural_schema_recognized": True},
        {"role": "mark_hierarchy", "row_count": 2, "structural_schema_recognized": False}])
    raw.update(candidate_file_count=CANARY, recognized_file_count=True, scan_depth_limit_reached=CANARY)
    safe = source_intake_review_summary(raw)
    assert safe["reviews"] == []
    assert all(field not in safe for field in ("candidate_file_count", "recognized_file_count", "scan_depth_limit_reached"))
    assert CANARY not in json.dumps(safe)

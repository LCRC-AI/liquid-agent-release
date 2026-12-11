"""Actual synthetic metadata intake, privacy, immutable-source and budget gates."""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import threading

import pytest

from liquidbiopsy_agent.methods import intake_review as intake


PRIVATE = "PRIVATE_PATIENT_ALICE_1980"
SEQUENCE = "ACGT" * 40


def write_table(root, role, rows, name="metadata.csv", header=None):
    path = root / name
    with path.open("x", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t" if path.suffix == ".tsv" else ",")
        writer.writerow(header or intake._HEADERS[role])
        writer.writerows(rows)
    return path


def by_role(result, role):
    return next(review for review in result["reviews"] if review["role"] == role)


def digest_tree(root):
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in root.rglob("*") if path.is_file()}


@pytest.fixture(scope="module")
def fixture_builder():
    path = Path(__file__).resolve().parents[1] / "scripts" / "upgrade_live_skill_fixtures.py"
    spec = importlib.util.spec_from_file_location("private_live_scientific_fixtures", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("case_id,role", [
    ("upgrade-s01-targeted-cfrna-intake", "capture_panel"),
    ("upgrade-s02-multi-mark-hierarchy", "mark_hierarchy"),
    ("upgrade-s03-mrd-design-contract", "mrd_design_metadata"),
    ("upgrade-s05-platelet-material-qc", "platelet_handling_metadata"),
    ("upgrade-s07-breakend-identifiability", "breakend_metadata"),
    ("upgrade-s08-paired-fluid-context", "paired_fluid_metadata"),
])
def test_actual_live_fixtures_are_reviewable_without_contracts_jobs_or_mutation(tmp_path, fixture_builder, case_id, role):
    source = tmp_path / "source"
    fixture_builder.build({"id": case_id}, source, Path(__file__).resolve().parents[1])
    before = digest_tree(source)
    result = intake.review_source_intake(source)
    assert result["status"] == "complete" and result["analysis_started"] is False
    assert result["scientific_provenance_validated"] is False and result["individual_records_disclosed"] is False
    assert by_role(result, role)["structural_schema_recognized"]
    assert digest_tree(source) == before
    assert not list(source.glob("*.assay.json")) and not (source / "analysis").exists()
    wire = json.dumps(result, allow_nan=False)
    assert "DEMO_" not in wire and str(source) not in wire


def test_capture_matrix_control_link_uses_local_ids_and_reviewed_aggregates(tmp_path):
    write_table(tmp_path, "capture_panel", [[PRIVATE, SEQUENCE, True], ["CONTROL_2", SEQUENCE, True], ["TARGET_3", SEQUENCE, False]])
    write_table(tmp_path, "numeric_matrix", [[PRIVATE, 2, 4], ["CONTROL_2", 6, 8], ["TARGET_3", 10, 12]],
                "raw.tsv", ["feature_id", PRIVATE, "SAMPLE_2"])
    result = intake.review_source_intake(tmp_path)
    panel = by_role(result, "capture_panel")
    assert panel["matched_target_count"] == 3 and panel["negative_control_targets_present_count"] == 2
    assert panel["negative_control_values"]["mean"] == 5
    assert panel["negative_control_values"]["sample_sd"] == pytest.approx(math.sqrt(20/3))
    assert by_role(result, "numeric_matrix")["all_supplied_values_nonnegative_integers"]
    assert all(secret not in json.dumps(result) for secret in (PRIVATE, SEQUENCE, "CONTROL_2", "TARGET_3", "SAMPLE_2", "raw.tsv"))


def test_ambiguous_panel_matrix_relation_is_not_guessed(tmp_path):
    write_table(tmp_path, "capture_panel", [["A", "v1", True], ["B", "v1", False]])
    for name in ("one.csv", "two.csv"):
        write_table(tmp_path, "numeric_matrix", [["A", 4, 6], ["B", 8, 10]], name, ["feature_id", "S1", "S2"])
    panel = by_role(intake.review_source_intake(tmp_path), "capture_panel")
    assert panel["matching_matrix_count"] == 2
    assert "negative_control_values" not in panel and "matched_target_count" not in panel


def test_invalid_or_duplicate_panel_flags_prevent_measurement_link(tmp_path):
    write_table(tmp_path, "capture_panel", [["A", "v1", "private maybe"], ["A", "v1", True]])
    write_table(tmp_path, "numeric_matrix", [["A", 4, 6], ["B", 8, 10]], "values.csv", ["feature_id", "S1", "S2"])
    panel = by_role(intake.review_source_intake(tmp_path), "capture_panel")
    assert panel["negative_control_flags_valid"] is False and panel["duplicate_target_row_count"] == 1
    assert "negative_control_values" not in panel


def test_actual_mark_hierarchy_counts_repeated_draws_without_independence_claim(tmp_path, fixture_builder):
    source = tmp_path / "source"
    fixture_builder.build({"id": "upgrade-s02-multi-mark-hierarchy"}, source, tmp_path)
    review = by_role(intake.review_source_intake(source), "mark_hierarchy")
    assert review["row_count"] == 12 and review["patient_count"] == 2 and review["patient_draw_count"] == 4
    assert review["patients_with_repeated_draws_count"] == 2 and review["mark_count"] == 3
    assert review["patient_draws_with_multiple_marks_count"] == 4 and review["distinct_replicate_label_count"] == 1
    assert review["control_role_supplied_count"] == 12
    assert "independent" not in json.dumps(review) and "input" not in json.dumps(review)


def test_mrd_single_design_row_keeps_true_supplied_flags_without_scalar_disclosure(tmp_path):
    write_table(tmp_path, "mrd_design_metadata", [[4, 12, 16, 3500, 1, 18000, "available", ""]])
    review = by_role(intake.review_source_intake(tmp_path), "mrd_design_metadata")
    assert review["row_count"] == 1
    for field in ("plasma_volume", "input_mass", "tracked_loci", "unique_molecules", "negative_mutants", "negative_molecules"):
        assert review[field + "_supplied"] and review[field + "_valid"]
    assert review["matched_wbc_available"] and review["recovery_efficiency_missing"]
    assert review["negative_numerator_within_denominator"]
    assert all(type(value) is bool for key, value in review.items() if key not in {"role", "row_count"})
    assert "3500" not in json.dumps(review) and "18000" not in json.dumps(review)


def test_mrd_invalid_known_fields_do_not_become_unknown_or_calibrated(tmp_path):
    write_table(tmp_path, "mrd_design_metadata", [[-4, "private text", 1.5, "", 20, 10, "unknown", 1.3]])
    review = by_role(intake.review_source_intake(tmp_path), "mrd_design_metadata")
    assert review["plasma_volume_supplied"] and not review["plasma_volume_valid"]
    assert review["input_mass_supplied"] and not review["input_mass_valid"]
    assert not review["tracked_loci_valid"] and not review["unique_molecules_supplied"]
    assert not review["negative_numerator_within_denominator"] and not review["recovery_efficiency_valid"]
    assert review["matched_wbc_declaration_unknown"] and "private text" not in json.dumps(review)


def test_zero_design_volume_targets_or_background_denominator_not_valid(tmp_path):
    write_table(tmp_path, "mrd_design_metadata", [[0, 0, 0, 0, 0, 0, PRIVATE, ""]])
    review = by_role(intake.review_source_intake(tmp_path), "mrd_design_metadata")
    assert review["plasma_volume_supplied"] and not review["plasma_volume_valid"]
    assert not review["input_mass_valid"] and not review["tracked_loci_valid"]
    assert review["unique_molecules_valid"] and not review["negative_molecules_valid"]
    assert not review["negative_numerator_within_denominator"] and review["matched_wbc_declaration_unknown"]
    assert PRIVATE not in json.dumps(review)


def test_platelet_handling_aggregates_and_unknown_drugs(tmp_path, fixture_builder):
    source = tmp_path / "source"
    fixture_builder.build({"id": "upgrade-s05-platelet-material-qc"}, source, tmp_path)
    review = by_role(intake.review_source_intake(source), "platelet_handling_metadata")
    assert review["unique_sample_count"] == 8 and review["drug_exposure_unknown_count"] == 8
    assert review["purity_percent"]["mean"] == 92.5
    assert review["processing_hours"]["mean"] == pytest.approx(1.7)
    assert review["activation_marker"]["mean"] == pytest.approx(.34)
    assert "assay" not in review and "splice" not in review


def test_single_or_duplicate_subject_handling_never_discloses_measurement(tmp_path):
    write_table(tmp_path, "platelet_handling_metadata", [[PRIVATE, 91.7, 3.125, .182, SEQUENCE], [PRIVATE, 91.7, 3.125, .182, SEQUENCE]])
    review = by_role(intake.review_source_intake(tmp_path), "platelet_handling_metadata")
    assert review["duplicate_sample_record_count"] == 1
    assert all("mean" not in review[field] for field in ("purity_percent", "processing_hours", "activation_marker"))
    assert "91.7" not in json.dumps(review) and PRIVATE not in json.dumps(review) and SEQUENCE not in json.dumps(review)


@pytest.mark.parametrize("placeholder", ["not known", "not specified", "unavailable", "missing"])
def test_exact_unknown_placeholders_remain_unknown_across_metadata_roles(tmp_path, placeholder):
    write_table(tmp_path, "platelet_handling_metadata", [["S1", 90, placeholder, .2, f" {placeholder.upper()} "]])
    write_table(tmp_path, "mrd_design_metadata", [[placeholder, 12, 16, 3500, 1, 18000, "available", ""]], "design.csv")
    result = intake.review_source_intake(tmp_path)
    handling = by_role(result, "platelet_handling_metadata")
    assert handling["drug_exposure_unknown_count"] == 1
    assert handling["processing_hours"]["missing_count"] == 1 and handling["processing_hours"]["invalid_count"] == 0
    assert not by_role(result, "mrd_design_metadata")["plasma_volume_supplied"]


def test_unknown_words_inside_legitimate_names_are_not_placeholder_matches(tmp_path):
    write_table(tmp_path, "platelet_handling_metadata", [["S1", 90, 1, .2, "study_not_known_drug_v1"]])
    write_table(tmp_path, "capture_panel", [["F1", "unknown_protocol_v1", True]], "panel.csv")
    result = intake.review_source_intake(tmp_path)
    assert by_role(result, "platelet_handling_metadata")["drug_exposure_unknown_count"] == 0
    assert by_role(result, "capture_panel")["declared_library_count"] == 1


def test_breakend_reciprocal_shared_and_zero_coverage_are_structural_counts(tmp_path, fixture_builder):
    source = tmp_path / "source"
    fixture_builder.build({"id": "upgrade-s07-breakend-identifiability"}, source, tmp_path)
    review = by_role(intake.review_source_intake(source), "breakend_metadata")
    assert review["row_count"] == 4 and review["patient_draw_count"] == 1
    assert review["structural_junction_group_count"] == 3
    assert review["reciprocal_duplicate_group_count"] == 1 and review["reciprocal_duplicate_record_count"] == 1
    assert review["shared_marker_record_count"] == 1 and review["uncovered_record_count"] == 1
    assert review["molecule_count_fields_evaluable_record_count"] == 3 and review["copy_number_unknown_record_count"] == 4
    assert all(value not in json.dumps(review) for value in ("cloneA", "chrDEMO", "burden", "fraction", "1000"))


def test_breakend_reciprocal_across_draws_is_not_duplicate(tmp_path):
    rows = [[PRIVATE, "D1", "B1", "CHR_PRIVATE", 100, "+", "CHR_PRIVATE", 400, "-", "CLONE", 2, 10, "unknown"],
            [PRIVATE, "D2", "B2", "CHR_PRIVATE", 400, "-", "CHR_PRIVATE", 100, "+", "CLONE", 2, 10, "unknown"]]
    write_table(tmp_path, "breakend_metadata", rows)
    review = by_role(intake.review_source_intake(tmp_path), "breakend_metadata")
    assert review["structural_junction_group_count"] == 2 and review["reciprocal_duplicate_record_count"] == 0


def test_fluid_pairing_counts_synchronous_asynchronous_and_incompatible_units(tmp_path, fixture_builder):
    source = tmp_path / "source"
    fixture_builder.build({"id": "upgrade-s08-paired-fluid-context"}, source, tmp_path)
    review = by_role(intake.review_source_intake(source), "paired_fluid_metadata")
    assert review["patients_with_plasma_and_urine_count"] == 2
    assert review["patients_with_synchronous_pair_count"] == 1 and review["patients_with_only_asynchronous_pairs_count"] == 1
    assert review["synchronous_pair_count"] == 1 and review["asynchronous_pair_count"] == 1
    assert review["different_allowlisted_unit_pair_count"] == 2 and review["same_allowlisted_unit_pair_count"] == 0
    assert review["renal_context_unknown_count"] == 2
    assert "concentration" not in review and "threshold" not in review


def test_pair_count_computation_is_bounded_without_cartesian_product(tmp_path):
    rows = [[PRIVATE, "plasma" if i % 2 == 0 else "urine", 0, 1, "counts", 15, "unknown"] for i in range(8000)]
    write_table(tmp_path, "paired_fluid_metadata", rows)
    review = by_role(intake.review_source_intake(tmp_path), "paired_fluid_metadata")
    assert review["synchronous_pair_count"] == 16_000_000
    assert review["same_allowlisted_unit_pair_count"] == 16_000_000
    assert "mean" not in review["processing_hours"]


def test_unknown_units_and_missing_days_remain_unknown(tmp_path):
    write_table(tmp_path, "paired_fluid_metadata", [[PRIVATE, "plasma", "", 2, SEQUENCE, 999, PRIVATE],
                                                   [PRIVATE, "urine", 0, 3, "counts", 100, "unknown"]])
    review = by_role(intake.review_source_intake(tmp_path), "paired_fluid_metadata")
    assert review["unknown_unit_pair_count"] == 1 and review["missing_draw_day_count"] == 1
    assert review["synchronous_pair_count"] == review["asynchronous_pair_count"] == 0
    assert all(secret not in json.dumps(review) for secret in (PRIVATE, SEQUENCE, "999", "100"))


def test_unknown_schema_cannot_export_private_headers_values_or_numeric_lookalikes(tmp_path):
    write_table(tmp_path, "numeric_matrix", [[PRIVATE, SEQUENCE, 1980]], header=["sample_id", PRIVATE, "plasma_ml"])
    result = intake.review_source_intake(tmp_path)
    assert result["unrecognized_file_count"] == 1 and result["reviews"] == []
    assert all(secret not in json.dumps(result) for secret in (PRIVATE, SEQUENCE, "1980", "sample_id", "plasma_ml"))


def test_fixed_schema_accepts_column_reorder_and_tsv_without_assay_inference(tmp_path):
    header = list(reversed(intake._HEADERS["mrd_design_metadata"]))
    write_table(tmp_path, "mrd_design_metadata", [["", "available", 18000, 1, 3500, 16, 12, 4]], "ordinary.tsv", header)
    review = by_role(intake.review_source_intake(tmp_path), "mrd_design_metadata")
    assert review["plasma_volume_supplied"] and review["matched_wbc_available"]


@pytest.mark.parametrize("extra", ["notes", PRIVATE, "sequence"])
def test_extra_arbitrary_fields_prevent_fixed_schema_recognition(tmp_path, extra):
    header = [*intake._HEADERS["mrd_design_metadata"], extra]
    write_table(tmp_path, "mrd_design_metadata", [[4, 12, 16, 3500, 1, 18000, "available", "", SEQUENCE]], header=header)
    result = intake.review_source_intake(tmp_path)
    assert result["reviews"] == [] and result["unrecognized_file_count"] == 1
    assert SEQUENCE not in json.dumps(result) and PRIVATE not in json.dumps(result)


@pytest.mark.parametrize("kind", ["internal_symlink", "outside_symlink", "hardlink"])
def test_file_aliases_are_rejected_including_inside_source(tmp_path, kind):
    source = tmp_path / "source"
    source.mkdir()
    if kind == "internal_symlink":
        target = write_table(source, "mrd_design_metadata", [[4, 12, 16, 3500, 1, 18000, "available", ""]], "original.txt")
        (source / "alias.csv").symlink_to(target)
    else:
        target = write_table(tmp_path, "mrd_design_metadata", [[4, 12, 16, 3500, 1, 18000, "available", ""]])
        if kind == "outside_symlink":
            (source / "alias.csv").symlink_to(target)
        else:
            (source / "alias.csv").hardlink_to(target)
    result = intake.review_source_intake(source)
    assert result["reviews"] == [] and result["unsafe_alias_count"] == 1


def test_directory_and_root_aliases_never_open_sources(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    write_table(real, "mrd_design_metadata", [[4, 12, 16, 3500, 1, 18000, "available", ""]])
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    assert intake.review_source_intake(alias)["status"] == "source_unavailable"
    source = tmp_path / "source"
    source.mkdir()
    (source / "nested").symlink_to(real, target_is_directory=True)
    result = intake.review_source_intake(source)
    assert result["reviews"] == [] and result["unsafe_alias_count"] == 1


def test_known_generated_output_folders_hidden_files_and_deep_inputs_not_ingested(tmp_path):
    for subdir in ("analysis", "reports", ".private", "level1/level2/level3"):
        root = tmp_path / subdir
        root.mkdir(parents=True, exist_ok=True)
        write_table(root, "mrd_design_metadata", [[4, 12, 16, 3500, 1, 18000, "available", ""]])
    result = intake.review_source_intake(tmp_path)
    assert result["reviews"] == [] and result["scan_depth_limit_reached"]


@pytest.mark.parametrize("limit", ["MAX_FILES", "MAX_FILE_BYTES", "MAX_TOTAL_BYTES", "MAX_ROWS", "MAX_COLUMNS", "MAX_CELLS", "MAX_ENTRIES"])
def test_all_resource_bounds_fail_without_partial_numeric_evidence(tmp_path, monkeypatch, limit):
    write_table(tmp_path, "platelet_handling_metadata", [["S1", 90, 1, .2, "unknown"], ["S2", 91, 2, .3, "unknown"]])
    monkeypatch.setattr(intake, limit, 1)
    if limit == "MAX_FILES":
        write_table(tmp_path, "mrd_design_metadata", [[4, 12, 16, 3500, 1, 18000, "available", ""]], "second.csv")
    if limit == "MAX_ENTRIES":
        (tmp_path / "extra.txt").write_text(PRIVATE)
    result = intake.review_source_intake(tmp_path)
    assert result["reviews"] == []
    assert result["status"] == "bounded_review_incomplete" or result["rejected_file_count"] >= 1


def test_actual_hard_limits_are_conservative_and_explicit():
    assert (intake.MAX_FILES, intake.MAX_FILE_BYTES, intake.MAX_TOTAL_BYTES, intake.MAX_ROWS, intake.MAX_COLUMNS, intake.MAX_CELLS) == (32, 2*1024**2, 12*1024**2, 100_000, 2048, 500_000)


def test_cancellation_and_deadline_clear_all_evidence(tmp_path, monkeypatch):
    write_table(tmp_path, "mrd_design_metadata", [[4, 12, 16, 3500, 1, 18000, "available", ""]])
    event = threading.Event()
    event.set()
    result = intake.review_source_intake(tmp_path, cancel_event=event)
    assert result["status"] == "cancelled" and result["reviews"] == []
    counter = iter(range(10000))
    monkeypatch.setattr(intake.time, "monotonic", lambda: next(counter))
    result = intake.review_source_intake(tmp_path, max_wall_seconds=.5)
    assert result["status"] == "bounded_review_incomplete" and result["reviews"] == []


@pytest.mark.parametrize("budget", [float("nan"), float("inf"), 0, 11, True, "3"])
def test_invalid_wall_budget_cannot_relax_limits(tmp_path, budget):
    result = intake.review_source_intake(tmp_path, max_wall_seconds=budget)
    assert result["status"] == "invalid_budget" and result["reviews"] == []


def test_change_after_parse_clears_earlier_reviewed_values(tmp_path, monkeypatch):
    path = write_table(tmp_path, "numeric_matrix", [["F1", 3, 4], ["F2", 5, 6]], header=["feature_id", "S1", "S2"])
    original = intake._matrix
    def mutated(table):
        result = original(table)
        path.write_text("feature_id,S1,S2\nF1,999,999\nF2,999,999\n")
        return result
    monkeypatch.setattr(intake, "_matrix", mutated)
    result = intake.review_source_intake(tmp_path)
    assert result["status"] == "source_changed" and result["reviews"] == []


def test_malformed_duplicate_headers_and_nonfinite_numbers_never_leak(tmp_path):
    (tmp_path / "duplicate.csv").write_text(f"feature_id,{PRIVATE},{PRIVATE}\nF1,1,2\n")
    (tmp_path / "ragged.csv").write_text("feature_id,S1,S2\nF1,1\n")
    write_table(tmp_path, "numeric_matrix", [["F1", "NaN", "inf"], ["F2", PRIVATE, ""]], "safe.csv", ["feature_id", "S1", "S2"])
    result = intake.review_source_intake(tmp_path)
    assert result["rejected_file_count"] == 2
    numeric = by_role(result, "numeric_matrix")["numeric_values"]
    assert numeric["valid_count"] == 0 and numeric["missing_count"] == 1
    assert "mean" not in numeric and PRIVATE not in json.dumps(result, allow_nan=False)


def test_numeric_matrix_single_sample_or_feature_cannot_reconstruct_record(tmp_path):
    write_table(tmp_path, "numeric_matrix", [["F1", 91.7]], header=["feature_id", PRIVATE])
    result = intake.review_source_intake(tmp_path)
    assert "mean" not in by_role(result, "numeric_matrix")["numeric_values"]
    assert "91.7" not in json.dumps(result) and PRIVATE not in json.dumps(result)

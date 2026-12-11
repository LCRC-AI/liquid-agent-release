"""Scored interval intake exposes structure, never signal records or assay truth."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from liquidbiopsy_agent.agent.privacy import PrivacyGateway, source_intake_review_summary
from liquidbiopsy_agent.methods.intake_review import review_source_intake


def _reviews(root):
    result = review_source_intake(root)
    assert result["status"] == "complete" and result["analysis_started"] is False
    return result, [r for r in result["reviews"] if r["role"] == "scored_interval_records"]


def test_actual_multimark_fixture_reports_three_numeric_interval_files_without_assay_inference(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("interval_fixture_builder", repo / "scripts/upgrade_live_skill_fixtures.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = tmp_path / "source"
    module.build({"id": "upgrade-s02-multi-mark-hierarchy"}, source, repo)
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
    result, intervals = _reviews(source)
    assert len(intervals) == 3
    assert [r["row_count"] for r in intervals] == [12, 12, 12]
    assert all(r["numeric_signal_valid_count"] == 12 and r["invalid_signal_count"] == 0 for r in intervals)
    matrices = [r for r in result["reviews"] if r["role"] == "interval_signal_matrix"]
    assert len(matrices) == 3
    assert all((r["row_count"], r["sample_column_count"], r["numeric_signal_valid_count"]) == (12, 4, 48) for r in matrices)
    assert result["recognized_file_count"] == 7 and result["unrecognized_file_count"] == 0
    hierarchy = next(r for r in result["reviews"] if r["role"] == "mark_hierarchy")
    assert (hierarchy["patient_count"], hierarchy["patient_draw_count"], hierarchy["mark_count"]) == (2, 4, 3)
    safe = PrivacyGateway().tool_result("inspect_workspace", {"evidence": {"source_intake_review": result}, "tasks": []}, artifacts=set())
    wire = json.dumps(safe, allow_nan=False)
    assert all(secret not in wire for secret in ("chrDEMO", "DEMO_", "H3K4me3", "H3K27ac", str(source)))
    assert "scored_interval_records" in wire and "task readiness" in wire
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()} == before
    assert not list(source.glob("*.assay.json")) and not (source / "analysis").exists()


@pytest.mark.parametrize("suffix,body", [
    (".bed", "PRIVATE_CHROM\t001\t20\tPRIVATE_RECORD\t90907060504321\nPRIVATE_CHROM\t1\t020\tOTHER_RECORD\t-2.5\n"),
    (".bedgraph", "PRIVATE_CHROM\t001\t20\t90907060504321\nPRIVATE_CHROM\t1\t020\t-2.5\n"),
    (".bed", "PRIVATE_CHROM\t001\t20\tPRIVATE_RECORD\t90907060504321\t+\nPRIVATE_CHROM\t1\t020\tOTHER_RECORD\t-2.5\t-\n"),
])
def test_actual_layout_counts_duplicate_coordinates_without_disclosing_single_record_values(tmp_path, suffix, body):
    (tmp_path / ("PRIVATE_FILE" + suffix)).write_text(body)
    result, rows = _reviews(tmp_path)
    assert len(rows) == 1 and rows[0]["row_count"] == 2
    assert rows[0]["numeric_signal_valid_count"] == 2 and rows[0]["duplicate_interval_record_count"] == 1
    wire = json.dumps(source_intake_review_summary(result))
    assert all(x not in wire for x in ("PRIVATE_", "OTHER_RECORD", "90907060504321", "-2.5", "mean", "sample_sd"))


def test_interval_signal_missing_invalid_and_zero_are_distinct(tmp_path):
    (tmp_path / "intervals.bed").write_text("chrX\t0\t1\tA\t0\nchrX\t1\t2\tB\t.\nchrX\t2\t3\tC\tNaN\nchrX\t3\t4\tD\tinf\nchrX\t4\t5\tE\tNA\n")
    _, rows = _reviews(tmp_path)
    assert (rows[0]["numeric_signal_valid_count"], rows[0]["missing_signal_count"], rows[0]["invalid_signal_count"]) == (1, 2, 2)


@pytest.mark.parametrize('suffix,separator', [('.csv', ','), ('.tsv', '\t')])
def test_headered_regional_matrix_preserves_zero_missing_and_duplicate_structure_without_values(tmp_path, suffix, separator):
    lines = [['chrom', 'start', 'end', 'PRIVATE_SAMPLE_A', 'PRIVATE_SAMPLE_B'],
             ['PRIVATE_CHROM', '001', '020', '0', '.'],
             ['PRIVATE_CHROM', '1', '20', '90907060504321', 'NaN'],
             ['PRIVATE_CHROM', '20', '30', '-2.5', 'NA']]
    path = tmp_path / ('PRIVATE_FILE' + suffix)
    path.write_text('\n'.join(separator.join(row) for row in lines) + '\n')
    before = path.read_bytes()
    raw = review_source_intake(tmp_path)
    row = raw['reviews'][0]
    assert row['role'] == 'interval_signal_matrix'
    assert (row['row_count'], row['sample_column_count'], row['numeric_signal_valid_count'],
            row['missing_signal_count'], row['invalid_signal_count'], row['duplicate_interval_record_count']) == (3, 2, 3, 2, 1, 1)
    wire = json.dumps(source_intake_review_summary(raw))
    assert all(value not in wire for value in ['PRIVATE_', '90907060504321', '-2.5', 'mean', 'sample_sd'])
    assert path.read_bytes() == before


@pytest.mark.parametrize('header,row', [
    ('chrom,start,end,sample,sample', 'chrX,0,1,1,2'),
    ('chrom,start,end,sample', 'chrX,0.5,1,1'),
    ('chrom,start,end,sample', 'chrX,1,1,1'),
    ('chrom,start,end,sample', 'chrX,0,9007199254740992,1'),
    ('chrom,start,end,sample', 'chrX,0,1,1,2'),
])
def test_headered_interval_matrix_rejects_ambiguous_columns_and_bad_coordinates(tmp_path, header, row):
    (tmp_path/'invalid.csv').write_text(header + '\n' + row + '\n')
    review = review_source_intake(tmp_path)
    assert review['rejected_file_count'] == 1 and review['reviews'] == []


@pytest.mark.parametrize("body", [
    "chrX\t0.5\t2\tA\t1\n", "chrX\t-1\t2\tA\t1\n", "chrX\t2\t2\tA\t1\n",
    "chrX\t0\t9007199254740992\tA\t1\n", "chrX\t0\t1\tA\t1\tSECRET\n",
    "chrX\t0\t1\tA\t1\nchrX\t1\t2\tA\t1\t+\n", "chrX\t0\t1\n", "track name=SECRET\n",
])
def test_malformed_coordinate_or_layout_is_not_recognized_as_numeric_intervals(tmp_path, body):
    (tmp_path / "rejected.bed").write_text(body)
    result, rows = _reviews(tmp_path)
    assert not rows and result["rejected_file_count"] == 1


def test_interval_privacy_gateway_drops_forged_values_labels_and_analysis_assertions(tmp_path):
    (tmp_path / "valid.bed").write_text("chrX\t0\t1\tA\t1\n")
    raw, _ = _reviews(tmp_path)
    row = raw["reviews"][0]
    row.update(chrom="PRIVATE_CHROM", mean=90907060504321, signal_values=[91], patient_id="PRIVATE_PATIENT", ready=True,
               numeric_signal_valid_count=True, duplicate_interval_record_count=-1)
    safe = source_intake_review_summary(raw)
    result = safe["reviews"][0]
    assert "numeric_signal_valid_count" not in result and "duplicate_interval_record_count" not in result
    assert all(k not in result for k in ("chrom", "mean", "signal_values", "patient_id", "ready"))
    raw["analysis_started"] = True
    assert source_intake_review_summary(raw) == {}

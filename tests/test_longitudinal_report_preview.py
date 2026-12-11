"""Local report previews preserve the captured six-visit research semantics.

The small source below is the actual native output of the approved synthetic
S04 attempt3, not an author assay or clinical performance fixture.
"""
from __future__ import annotations

import csv
import hashlib
from io import StringIO
from pathlib import Path

import pytest

from liquidbiopsy_agent.shell import _delimited_markdown_preview, _result_table_sections

NATIVE_CSV = 'sample_id,patient_id,draw_id,timepoint,event,visit_status,qc_status,detection_status,assay_version,detection_threshold,treatment,time_label,recorded_order,time_sort,time_mode,n_variants,measured_median_vaf,measured_mean_vaf,measured_max_vaf,n_variant_rows,n_invalid_vaf_rows,n_missing_vaf_rows,availability,median_vaf,mean_vaf,max_vaf,segment_id,break_before_reason,assay_transition,label\nDEMO_V1,DEMO_P01,DEMO_D1,0,surgery,collected,pass,positive,DEMO_v1,0.002,surgery,0,0,0.0,numeric,1,0.009,0.009,0.009,1,0,0,observed,0.009,0.009,0.009,DEMO_P01:segment_1,first_observation,False,Unknown\nDEMO_V2,DEMO_P01,DEMO_D2,28,treatment,collected,pass,positive,DEMO_v1,0.002,treatment,28,1,28.0,numeric,1,0.004,0.004,0.004,1,0,0,observed,0.004,0.004,0.004,DEMO_P01:segment_1,,False,Unknown\nDEMO_V3,DEMO_P01,DEMO_D3,56,draw,collected,pass,not_detected,DEMO_v1,0.002,,56,2,56.0,numeric,1,0.0,0.0,0.0,1,0,0,observed,0.0,0.0,0.0,DEMO_P01:segment_1,,False,Unknown\nDEMO_V4,DEMO_P01,DEMO_D4,84,planned_visit,not_collected,,,DEMO_v1,0.002,,84,3,84.0,numeric,0,,,,0,0,0,not_collected,,,,,not_collected,False,Unknown\nDEMO_V5,DEMO_P01,DEMO_D5,112,draw,collected,failed,unevaluable,DEMO_v2,0.001,,112,4,112.0,numeric,1,0.2,0.2,0.2,1,0,0,qc_failed,,,,,qc_failed,True,Unknown\nDEMO_V6,DEMO_P01,DEMO_D6,140,draw,collected,pass,positive,DEMO_v2,0.001,,140,5,140.0,numeric,1,0.003,0.003,0.003,1,0,0,observed,0.003,0.003,0.003,DEMO_P01:segment_2,after_unavailable_visit,False,Unknown\n'

EXPECTED = ["sample_id", "timepoint", "availability", "median_vaf", "assay_version",
            "detection_threshold", "detection_status", "treatment"]


def _table(lines):
    data = [line for line in lines if line.startswith("|")]
    cells = lambda line: [value.strip() for value in line.strip().strip("|").split("|")]
    return cells(data[0]), [cells(line) for line in data[2:]]


def _source(tmp_path, name="cfdna_raw_variants__longitudinal_sample_summary.csv", content=NATIVE_CSV):
    path = tmp_path / name
    path.write_text(content)
    return path


@pytest.mark.parametrize("name", ["cfdna_raw_variants__longitudinal_sample_summary.csv",
                                 "cfdna_raw_variants__longitudinal_summary.csv"])
def test_actual_six_visit_preview_keeps_zero_missing_qc_and_assay_changes(tmp_path, name):
    path = _source(tmp_path, name)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    columns, rows = _table(_delimited_markdown_preview(path))
    assert columns == EXPECTED
    assert len(rows) == 6
    assert [r[1] for r in rows] == ["0", "28", "56", "84", "112", "140"]
    assert rows[0][2:] == ["observed", "0.009", "DEMO_v1", "0.002", "positive", "surgery"]
    assert rows[1][-1] == "treatment"
    assert rows[2][2:7] == ["observed", "0.0", "DEMO_v1", "0.002", "not_detected"]
    assert rows[3][2:7] == ["not_collected", "", "DEMO_v1", "0.002", ""]
    assert rows[4][2:7] == ["qc_failed", "", "DEMO_v2", "0.001", "unevaluable"]
    assert rows[5][2:7] == ["observed", "0.003", "DEMO_v2", "0.001", "positive"]
    assert "measured_median_vaf" not in columns
    assert "0.2" not in rows[4]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_generic_filename_preserves_original_first_eight_columns(tmp_path):
    path = _source(tmp_path, "ordinary_results.csv")
    columns, rows = _table(_delimited_markdown_preview(path))
    original = list(csv.reader(StringIO(NATIVE_CSV)))
    assert columns == original[0][:8]
    assert rows[0] == original[1][:8]


@pytest.mark.parametrize("missing", ["availability", "segment_id"])
def test_longitudinal_name_without_derived_signature_stays_generic(tmp_path, missing):
    original = list(csv.reader(StringIO(NATIVE_CSV)))
    index = original[0].index(missing)
    stream = StringIO()
    csv.writer(stream).writerows([row[:index] + row[index + 1:] for row in original])
    path = _source(tmp_path, content=stream.getvalue())
    columns, _ = _table(_delimited_markdown_preview(path))
    assert columns == [column for column in original[0] if column != missing][:8]


def test_duplicate_header_does_not_activate_typed_selection(tmp_path):
    content = NATIVE_CSV.replace("draw_id", "sample_id", 1)
    path = _source(tmp_path, content=content)
    columns, _ = _table(_delimited_markdown_preview(path))
    assert columns == next(csv.reader(StringIO(content)))[:8]


def test_longitudinal_preview_respects_requested_row_and_column_bounds(tmp_path):
    path = _source(tmp_path)
    lines = _delimited_markdown_preview(path, max_rows=2, max_cols=4)
    columns, rows = _table(lines)
    assert columns == EXPECTED[:4]
    assert len(rows) == 2
    assert "Preview: up to 2 rows and 4 columns; the source table retains the full results." in lines


def test_default_eight_row_limit_does_not_truncate_the_source(tmp_path):
    original = list(csv.reader(StringIO(NATIVE_CSV)))
    stream = StringIO()
    csv.writer(stream).writerows(original + original[1:5])
    path = _source(tmp_path, content=stream.getvalue())
    before = path.read_bytes()
    columns, rows = _table(_delimited_markdown_preview(path))
    assert len(columns) == 8 and len(rows) == 8
    assert path.read_bytes() == before
    assert len(list(csv.reader(StringIO(path.read_text())))) == 11


def test_report_section_shows_interpretable_values_without_rewriting_history(tmp_path):
    path = _source(tmp_path)
    historical = tmp_path / "previous_report.md"
    historical.write_text("# Existing report\nOld immutable body.\n")
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in [path, historical]}
    lines = _result_table_sections([str(path)], dataset_root=tmp_path)
    columns, rows = _table(lines)
    assert columns == EXPECTED
    assert rows[4][2:6] == ["qc_failed", "", "DEMO_v2", "0.001"]
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in [path, historical]} == before


def test_absent_optional_metadata_is_not_invented(tmp_path):
    rows = list(csv.reader(StringIO(NATIVE_CSV)))
    removed = {"assay_version", "detection_threshold", "treatment"}
    keep = [i for i, column in enumerate(rows[0]) if column not in removed]
    stream = StringIO()
    csv.writer(stream).writerows([[row[i] for i in keep] for row in rows])
    path = _source(tmp_path, content=stream.getvalue())
    columns, preview = _table(_delimited_markdown_preview(path))
    assert not removed.intersection(columns)
    assert columns[:4] == EXPECTED[:4]
    assert preview[4][2:4] == ["qc_failed", ""]

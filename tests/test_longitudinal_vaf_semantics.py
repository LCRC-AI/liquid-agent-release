"""Observed VAF is not missingness, a negative visit, or a clinical MRD call."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from matplotlib.figure import Figure

from liquidbiopsy_agent.visualization.cfdna_raw_signal_suite import (
    _load_longitudinal_visits,
    plot_longitudinal_vaf_trajectory,
)


VISITS = """sample_id,patient_id,timepoint,visit_status,qc_status,detection_status,assay_version,detection_threshold,treatment
001,0007,0,collected,pass,reported_detected,A,0.001,baseline
002,0007,7,collected,pass,reported_not_detected,A,0.001,
003,0007,14,not_collected,,,A,0.001,
004,0007,21,collected,failed,reported_detected,A,0.001,
005,0007,28,collected,pass,reported_detected,A,0.001,drug_x
006,0007,35,collected,pass,reported_detected,B,0.001,
007,0007,42,collected,pass,reported_detected,B,0.002,
008,0007,49,collected,pass,reported_detected,B,0.002,
009,0007,56,collected,pass,,B,0.002,
010,0007,63,unevaluable,pass,,B,0.002,
011,0007,70,unmeasured,,,B,0.002,
012,0007,77,collected,pass,,B,0.002,
013,0007,84,collected,pass,reported_detected,B,0.002,
"""
VARIANTS = """sample_id,gene,vaf
001,TP53,0.10
001,KRAS,0.30
002,TP53,0
004,TP53,0.40
005,TP53,0.20
006,TP53,0.10
007,TP53,0.08
008,TP53,0.04
010,TP53,0.30
011,TP53,0.50
012,TP53,
012,KRAS,1.20
013,TP53,0.02
"""


def _inputs(tmp_path: Path, visits: str = VISITS, variants: str = VARIANTS):
    metadata = tmp_path / "visits.csv"
    measurements = tmp_path / "variants.csv"
    metadata.write_text(visits, encoding="utf-8")
    measurements.write_text(variants, encoding="utf-8")
    return metadata, measurements


def _run(tmp_path: Path, visits: str = VISITS, variants: str = VARIANTS, **kwargs):
    metadata, measurements = _inputs(tmp_path, visits, variants)
    return plot_longitudinal_vaf_trajectory(
        variant_input=measurements, sample_time_table=metadata, output_dir=tmp_path / "output", **kwargs,
    )


def test_every_declared_visit_preserved_and_original_numbers_not_overwritten(tmp_path):
    result = _run(tmp_path)
    df = pd.read_csv(result["summary_csv"], dtype={"sample_id": str, "patient_id": str})
    assert df.sample_id.tolist() == [f"{number:03d}" for number in range(1, 14)]
    assert df.patient_id.unique().tolist() == ["0007"]
    assert result["n_samples"] == 13 and result["n_observed_visits"] == 7
    assert df.availability.tolist() == [
        "observed", "observed", "not_collected", "qc_failed", "observed", "observed", "observed",
        "observed", "no_variant_rows", "unevaluable", "unmeasured", "no_usable_vaf", "observed",
    ]
    by_id = df.set_index("sample_id")
    assert by_id.loc["001", "median_vaf"] == pytest.approx(0.2)
    assert by_id.loc["001", "max_vaf"] == pytest.approx(0.3)
    assert by_id.loc["002", "median_vaf"] == 0.0
    for sample, measured in (("004", 0.4), ("010", 0.3), ("011", 0.5)):
        assert by_id.loc[sample, "measured_median_vaf"] == measured
        assert pd.isna(by_id.loc[sample, "median_vaf"])
        assert pd.isna(by_id.loc[sample, "segment_id"])
    assert pd.isna(by_id.loc["003", "measured_median_vaf"])
    assert pd.isna(by_id.loc["009", "median_vaf"])
    assert by_id.loc["012", "n_invalid_vaf_rows"] == 1
    assert by_id.loc["012", "n_missing_vaf_rows"] == 1
    assert by_id.loc["005", "treatment"] == "drug_x"
    assert by_id.loc["002", "detection_status"] == "reported_not_detected"
    assert by_id.loc["006", "assay_version"] == "B"
    audit = json.loads(Path(result["availability_audit_json"]).read_text())
    assert audit["n_declared_visits"] == 13
    assert audit["availability_counts"]["qc_failed"] == 1
    assert "treatment" in audit["optional_metadata_columns"]
    rows = pd.read_csv(result["vaf_rows_csv"], dtype={"sample_id": str})
    assert len(rows) == 13
    assert rows.loc[rows.sample_id.eq("004"), "vaf"].iloc[0] == 0.4
    assert rows.loc[rows.sample_id.eq("012"), "raw_vaf"].iloc[1] == 1.2


def test_real_plotted_lines_break_at_gaps_qc_and_assay_transitions(tmp_path, monkeypatch):
    captured = {}
    original = Figure.savefig
    def capture(fig, *args, **kwargs):
        captured["axes"] = [
            [(line.get_gid(), line.get_xdata().tolist(), line.get_ydata().tolist())
             for line in axis.lines if line.get_gid()] for axis in fig.axes[:2]
        ]
        captured["status_labels"] = [text.get_text() for text in fig.axes[2].get_legend().get_texts()]
        captured["captions"] = [text.get_text() for text in fig.texts]
        return original(fig, *args, **kwargs)
    monkeypatch.setattr(Figure, "savefig", capture)
    result = _run(tmp_path)
    expected = [[0.0, 7.0], [28.0], [35.0], [42.0, 49.0], [84.0]]
    for axis in captured["axes"]:
        assert [xs for _, xs, _ in axis] == expected
        assert all(np.isfinite(ys).all() for _, _, ys in axis)
    assert "Reported QC failure" in captured["status_labels"]
    assert "No variant rows supplied" in captured["status_labels"]
    assert "Assay/threshold change" in captured["status_labels"]
    assert "A measured zero does not establish MRD negativity." in captured["captions"][0]
    assert Path(result["trajectory_figure"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    summary = pd.read_csv(result["summary_csv"], dtype={"sample_id": str}).set_index("sample_id")
    assert "assay_version_change" in summary.loc["006", "break_before_reason"]
    assert "detection_threshold_change" in summary.loc["007", "break_before_reason"]
    assert summary.loc["007", "segment_id"] == summary.loc["008", "segment_id"]


@pytest.mark.parametrize("times, expected, mode", [
    (["Visit 10", "Visit 2", "Visit 1"], [0, 1, 2], "categorical"),
    (["30", "-3.5", "0"], [-3.5, 0, 30], "numeric"),
    (["2026-02-01", "2026-01-01", "2026-01-03"], [739617, 739619, 739648], "date"),
])
def test_explicit_time_modes_and_recorded_visit_order(tmp_path, times, expected, mode):
    path = tmp_path / "time.tsv"
    path.write_text("sample_id\tpatient_id\ttimepoint\n" + "".join(
        f"{i:03d}\t009\t{time}\n" for i, time in enumerate(times)), encoding="utf-8")
    visits, actual_mode = _load_longitudinal_visits(path, sample_col="sample_id", time_col="timepoint", patient_col="patient_id")
    assert actual_mode == mode
    assert visits.time_sort.tolist() == expected
    if mode == "categorical":
        assert visits.time_label.tolist() == times
    assert all(len(value) == 3 for value in visits.sample_id)


@pytest.mark.parametrize("times", [
    ["0", ""], ["0", "inf"], ["0", "NaN"], ["0", "Visit 2"],
    ["01/02/2026", "02/02/2026"], ["2026-02-30", "2026-03-01"],
    ["2026-01-01", "Visit 2"], ["2026-01-01T12:00:00", "2026-01-02T12:00:00"],
])
def test_no_invented_fallback_time_or_ambiguous_date(tmp_path, times):
    visits = "sample_id,patient_id,timepoint\n001,P," + times[0] + "\n002,P," + times[1] + "\n"
    with pytest.raises(ValueError):
        _run(tmp_path, visits, "sample_id,vaf\n001,0.1\n002,0.2\n")
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize("visits, variants, kwargs, match", [
    ("sample_id,timepoint\n001,0\n002,1\n", "sample_id,vaf\n001,.1\n", {}, "explicit patient"),
    ("sample_id,patient_id,timepoint\n001,unknown,0\n002,P,1\n", "sample_id,vaf\n001,.1\n", {}, "explicitly declared"),
    ("sample_id,patient_id,timepoint\n001,P,0\n001,Q,1\n", "sample_id,vaf\n001,.1\n", {}, "sample IDs"),
    ("sample_id,patient_id,timepoint\n001,P,0\n002,P,0.0\n", "sample_id,vaf\n001,.1\n", {}, "visit times"),
    ("sample_id,patient_id,timepoint\n001,P,Visit A\n002,P,Visit A\n", "sample_id,vaf\n001,.1\n", {}, "visit times"),
    ("sample_id,patient_id,timepoint\n001,P,0\n002,Q,1\n", "sample_id,vaf\n001,.1\n", {}, ">=2 declared"),
    ("sample_id,patient_id,timepoint\n001,P,0\n002,P,1\n", "sample_id,vaf\n003,.1\n", {}, "without declared"),
    ("sample_id,patient_id,timepoint\n001,P,0\n002,P,1\n", "sample_id,patient_id,vaf\n001,Q,.1\n", {}, "patient IDs"),
    ("sample_id,patient_id,timepoint\n001,P,0\n002,P,1\n", "sample_id,timepoint,vaf\n001,5,.1\n", {}, "visit times"),
    ("sample_id,patient_id,timepoint\n001,P,0\n002,P,1\n", "gene,vaf\nTP53,.1\n", {}, "explicit sample IDs"),
    ("sample_id,patient_id,timepoint\n001,P,0\n002,P,1\n", "sample_id,vaf\n001,.1\n", {"time_patient_col": None}, "explicit patient"),
])
def test_rejects_ambiguous_or_conflicting_identity(tmp_path, visits, variants, kwargs, match):
    with pytest.raises(ValueError, match=match):
        _run(tmp_path, visits, variants, **kwargs)


@pytest.mark.parametrize("column, value", [
    ("patient_id", "not available"), ("patient_id", "Not_Specified"),
    ("timepoint", "unknown"), ("timepoint", "N/A"), ("sample_id", "unspecified"),
])
def test_unknown_identity_placeholders_are_not_usable_visit_declarations(tmp_path, column, value):
    rows = [{"sample_id": "001", "patient_id": "P", "timepoint": "0"},
            {"sample_id": "002", "patient_id": "P", "timepoint": "1"}]
    rows[0][column] = value
    visits = pd.DataFrame(rows).to_csv(index=False)
    with pytest.raises(ValueError, match="explicitly declared"):
        _run(tmp_path, visits, "sample_id,vaf\n001,.1\n002,.2\n")


@pytest.mark.parametrize("column, status", [
    ("qc_status", "QC_FAIL"), ("qc_status", "failed"), ("visit_status", "qc_failed"),
    ("visit_status", "not-collected"), ("detection_status", "unevaluable"), ("visit_status", "unmeasured"),
])
def test_only_declared_unavailable_status_masks_measured_vaf(tmp_path, column, status):
    visits = f"sample_id,patient_id,timepoint,{column}\n001,P,0,{status}\n002,P,1,\n"
    result = _run(tmp_path, visits, "sample_id,vaf\n001,.2\n002,.3\n")
    df = pd.read_csv(result["summary_csv"], dtype={"sample_id": str}).set_index("sample_id")
    assert df.loc["001", "measured_median_vaf"] == 0.2
    assert pd.isna(df.loc["001", "median_vaf"])
    assert df.loc["002", "median_vaf"] == 0.3
    assert df.loc["001", column] == status


@pytest.mark.parametrize("variants, extra", [
    ("sample_id,vaf\n001,\n002,\n", ""),
    ("sample_id,vaf\n001,-.2\n002,1.1\n", ""),
    ("sample_id,vaf\n001,.2\n002,.1\n", ",failed"),
])
def test_no_usable_observations_raise_instead_of_negative_trajectory(tmp_path, variants, extra):
    visits = f"sample_id,patient_id,timepoint,qc_status\n001,P,0{extra}\n002,P,1{extra}\n"
    with pytest.raises(ValueError, match="No usable observed VAF"):
        _run(tmp_path, visits, variants)


def test_missing_vcf_format_does_not_inherit_cohort_info_af(tmp_path):
    metadata = tmp_path / "visits.tsv"
    metadata.write_text("sample_id\tpatient_id\ttimepoint\n001\t0009\t0\n002\t0009\t1\n")
    vcf = tmp_path / "variants.vcf"
    vcf.write_text("##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\t001\t002\n"
                   "chr1\t12\t.\tA\tC\t.\tPASS\tAF=0.4\tAF\t0\t.\n")
    result = plot_longitudinal_vaf_trajectory(variant_input=vcf, sample_time_table=metadata, output_dir=tmp_path / "output")
    df = pd.read_csv(result["summary_csv"], dtype={"sample_id": str}).set_index("sample_id")
    assert df.loc["001", "median_vaf"] == 0.0
    assert df.loc["002", "availability"] == "no_usable_vaf"
    assert df.loc["002", "n_missing_vaf_rows"] == 1
    assert pd.isna(df.loc["002", "median_vaf"])


def test_custom_columns_and_labels_preserve_string_ids(tmp_path):
    labels = tmp_path / "labels.tsv"
    labels.write_text("sample_id\ther2_status\n001\treported_positive\n002\treported_negative\n")
    result = _run(tmp_path,
        "specimen,donor,visit\n001,009,Week 2\n002,009,Week 1\n",
        "specimen,donor,visit,AF\n001,009,Week 2,.2\n002,009,Week 1,0\n",
        time_sample_col="specimen", time_patient_col="donor", time_value_col="visit",
        variant_sample_col="specimen", variant_vaf_col="AF", labels_table=labels)
    df = pd.read_csv(result["summary_csv"], dtype={"sample_id": str, "patient_id": str})
    assert df.sample_id.tolist() == ["001", "002"]
    assert df.patient_id.tolist() == ["009", "009"]
    assert df.label.tolist() == ["reported_positive", "reported_negative"]
    assert result["time_mode"] == "categorical"


def test_display_limit_only_limits_figure_and_keeps_all_audit_visits(tmp_path):
    result = _run(tmp_path, "sample_id,patient_id,timepoint\n001,P,0\n002,P,1\n003,Q,0\n004,Q,1\n",
                  "sample_id,vaf\n001,.1\n003,.2\n", max_patients=1)
    df = pd.read_csv(result["summary_csv"])
    audit = json.loads(Path(result["availability_audit_json"]).read_text())
    assert len(df) == 4 and result["n_patients_plotted"] == 1
    assert audit["n_patients_omitted_by_display_limit"] == 1

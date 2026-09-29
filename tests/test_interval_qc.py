import gzip

import pandas as pd
import pytest

from liquidbiopsy_agent.analysis.interval_qc import analyze_interval_inputs
from liquidbiopsy_agent.agent.assistant import AssistantTask, _apply_preprocessing_to_raw_task


def test_interval_qc_counts_real_rows_and_embeddable_figures(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    root = tmp_path / "inputs"
    root.mkdir()
    (root / "one.bed").write_text("chr1\t10\t20\textra\nchr1\t20\t50\nchr2\t0\t100\nchr2\t-1\t2\nbad\n")
    with gzip.open(root / "two.bed.gz", "wt") as handle:
        handle.write("chr1\t30\t50\n")
    result = analyze_interval_inputs(interval_inputs=root, output_dir=tmp_path / "out", plots=True)
    assert result["samples"] == 2
    assert result["valid_intervals"] == 4 and result["invalid_rows"] == 2
    frame = pd.read_csv(result["sample_summary_csv"])
    one = frame.loc[frame.sample_id == "one"].iloc[0]
    assert one.mean_width_bp == pytest.approx(140 / 3)
    assert one.summed_interval_bp == 140
    for key in ["distribution_figure", "representative_figure"]:
        from pathlib import Path
        assert Path(result[key]).read_bytes().startswith(b"\x89PNG")
    assert "not necessarily fragment lengths" in result["interpretation_limit"]


def test_cleaned_intervals_reach_raw_module_without_replacing_direct_inputs(tmp_path):
    (tmp_path / "intervals").mkdir()
    task = AssistantTask("cfdna_raw_signal_analysis", "QC", "QC", "", "", True)
    summary = {"output_dir": str(tmp_path), "signal": "cfchip_seq"}
    assert _apply_preprocessing_to_raw_task(task, summary).parameters["interval_inputs"] == str(tmp_path / "intervals")
    task.parameters = {"browser_track_inputs": ["track.bb"]}
    assert "interval_inputs" not in _apply_preprocessing_to_raw_task(task, summary).parameters


def test_empty_suites_cannot_report_success(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    from liquidbiopsy_agent.analysis.cfdna_raw_signal_analysis import run_cfdna_raw_signal_analysis_suite
    from liquidbiopsy_agent.visualization.cfdna_raw_signal_suite import run_cfdna_raw_signal_suite
    for function in [run_cfdna_raw_signal_analysis_suite, run_cfdna_raw_signal_suite]:
        with pytest.raises(ValueError, match="No supported raw-signal"):
            function(output_dir=tmp_path / "empty")
    assert not list((tmp_path / "empty").glob("*summary.json"))

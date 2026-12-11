from __future__ import annotations

import json
from pathlib import Path
from threading import Event

import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis.assay_tables import read_manifest, run_assay_table
from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task


def manifest(root: Path, assay="digital-pcr", kind="partitions", **kwargs) -> Path:
    path = root / "input.assay.json"
    path.write_text(json.dumps({"version": 1, "assay": assay, "value_kind": kind, "table": "measurements.csv", "units": "declared input units", "synthetic": True, **kwargs}))
    return path


def partitions(root: Path) -> None:
    pd.DataFrame({"sample_id": ["blank", "low", "high", "saturated"], "target": ["A"] * 4,
                  "positive_partitions": [0, 100, 5000, 10000], "total_partitions": [10000] * 4,
                  "partition_volume_nl": [0.85] * 4, "dilution_factor": [1] * 4}).to_csv(root / "measurements.csv", index=False)


def test_partition_zero_saturation_and_report(tmp_path):
    partitions(tmp_path)
    result = run_assay_table(manifest(tmp_path), tmp_path / "result")
    values = pd.read_csv(tmp_path / "result" / "quantification.csv")
    assert values.loc[0, "estimate"] == 0
    assert values.loc[0, "upper_95"] > 0
    assert values.loc[2, "estimate"] == pytest.approx(np.log(2) * 1000 / 0.85)
    assert values.loc[1, "qc_flag"] == "concentration estimated; LoQ not assessed"
    assert values.loc[2, "qc_flag"] == "concentration estimated; LoQ not assessed"
    assert pd.isna(values.loc[3, "estimate"])
    assert "saturated" in values.loc[3, "qc_flag"]
    report = Path(result["report_path"]).read_text()
    assert "![Quantification](quantification.png)" in report
    assert "| sample_id |" in report
    assert "Synthetic" in report
    assert all(Path(p).is_file() for p in result["generated_files"])
    with pytest.raises(ValueError, match="already exists"):
        run_assay_table(manifest(tmp_path), tmp_path / "result")


@pytest.mark.parametrize("column,value", [("positive_partitions", -1), ("total_partitions", 0), ("partition_volume_nl", 0), ("positive_partitions", 0.5), ("dilution_factor", "infinity")])
def test_invalid_partition_inputs_publish_nothing(tmp_path, column, value):
    partitions(tmp_path)
    table = pd.read_csv(tmp_path / "measurements.csv").astype(object)
    table.loc[0, column] = value
    table.to_csv(tmp_path / "measurements.csv", index=False)
    with pytest.raises(ValueError):
        run_assay_table(manifest(tmp_path), tmp_path / "result")
    assert not (tmp_path / "result").exists()
    assert not list(tmp_path.glob(".partial-*"))


def test_ctc_count_intervals(tmp_path):
    pd.DataFrame({"sample_id": ["A", "B"], "cell_count": [0, 10], "volume_ml": [7.5, 5]}).to_csv(tmp_path / "measurements.csv", index=False)
    run_assay_table(manifest(tmp_path, "circulating-tumour-cells", "cell_counts"), tmp_path / "result")
    values = pd.read_csv(tmp_path / "result" / "quantification.csv")
    assert values.loc[1, "estimate"] == 2
    assert values.loc[0, "lower_95"] == 0
    assert values.loc[0, "upper_95"] > 0


@pytest.mark.parametrize("assay,kind", [("cell-free-rna", "raw_counts"), ("small-rna", "raw_counts"), ("plasma-proteomics", "abundance"), ("plasma-metabolomics", "log_abundance"), ("extracellular-vesicles", "abundance"), ("methylation-arrays", "beta"), ("circulating-tumour-cells", "raw_counts")])
def test_matrix_assays_produce_real_figures_and_keep_missing(tmp_path, assay, kind):
    frame = pd.DataFrame({"feature_id": ["F1", "F2", "F3"], "S1": [2, 4, 6], "S2": [3, 4, 8], "S3": [5, 1, 9]})
    if kind == "beta":
        frame = frame.astype({name: float for name in frame.columns[1:]})
        frame.iloc[:, 1:] = frame.iloc[:, 1:] / 10
    if kind != "raw_counts":
        frame.loc[0, "S1"] = np.nan
    frame.to_csv(tmp_path / "measurements.csv", index=False)
    result = run_assay_table(manifest(tmp_path, assay, kind), tmp_path / "result")
    restored = pd.read_csv(tmp_path / "result" / "validated_matrix.csv", index_col=0)
    assert pd.isna(restored.loc["S1", "F1"]) == (kind != "raw_counts")
    assert (tmp_path / "result" / "distributions.png").stat().st_size > 5000
    assert (tmp_path / "result" / "feature_profiles.png").stat().st_size > 5000
    assert "No additional analysis has been started" in Path(result["report_path"]).read_text()


def test_figure_selection_sidecar_is_not_a_region_signal_input(tmp_path):
    sidecar = tmp_path / "feature_profiles.png.regions.json"
    sidecar.write_text(json.dumps({"marks": [{"center": [10, 20], "index": [0, 1]}]}))

    profile = scan_project_profile(tmp_path)

    assert profile.region_signal_tables == []


def test_focused_qc_goal_excludes_differential_expression_tasks(tmp_path):
    pd.DataFrame(
        {
            "feature_id": ["F1", "F2", "F3"],
            "S1": [4, 2, 8],
            "S2": [5, 1, 7],
            "S3": [8, 3, 4],
            "S4": [9, 2, 5],
        }
    ).to_csv(tmp_path / "measurements.csv", index=False)
    pd.DataFrame(
        {"sample_id": ["S1", "S2", "S3", "S4"], "condition": ["control", "control", "case", "case"]}
    ).to_csv(tmp_path / "metadata.csv", index=False)
    manifest(
        tmp_path,
        "cell-free-rna",
        "raw_counts",
        metadata="metadata.csv",
        contrast=["case", "control"],
        independent_samples=True,
    )

    plan = plan_assistant_tasks(
        scan_project_profile(tmp_path),
        goal="Focused QC with PCA and heatmap only; do not run differential expression.",
    )

    assert any(task.key.startswith("assay_qc_") for task in plan.tasks)
    assert not any(task.key.startswith("assay_de_") for task in plan.tasks)


def test_manifest_cannot_escape_source(tmp_path):
    outside = tmp_path / "outside.csv"
    outside.write_text("sample_id,value\nA,1\n")
    source = tmp_path / "source"
    source.mkdir()
    with pytest.raises(ValueError, match="relative"):
        read_manifest(manifest(source, table="../outside.csv"))
    (source / "link.csv").symlink_to(outside)
    with pytest.raises(ValueError, match="inside"):
        read_manifest(manifest(source, table="link.csv"))


def test_cancel_before_run_does_not_publish(tmp_path):
    cancelled = Event()
    cancelled.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        run_assay_table(tmp_path / "absent.assay.json", tmp_path / "output", cancel_event=cancelled)
    assert not (tmp_path / "output").exists()


def test_input_mutation_during_run_cannot_publish_mismatched_provenance(tmp_path):
    partitions(tmp_path)
    path = manifest(tmp_path)
    def mutate(event):
        if event["message"].startswith("Publishing"):
            with (tmp_path / "measurements.csv").open("a") as stream:
                stream.write("unexpected,row\n")
    with pytest.raises(ValueError, match="changed during"):
        run_assay_table(path, tmp_path / "output", progress_callback=mutate)
    assert not (tmp_path / "output").exists()
    assert not list(tmp_path.glob(".partial-*"))


def test_non_rna_counts_cannot_request_rna_model(tmp_path):
    partitions(tmp_path)
    with pytest.raises(ValueError, match="RNA assays only"):
        read_manifest(manifest(tmp_path, "extracellular-vesicles", "raw_counts", contrast=["A", "B"], metadata="measurements.csv", independent_samples=True))


def test_missing_dependency_is_not_advertised_as_ready(tmp_path, monkeypatch):
    from liquidbiopsy_agent.analysis import assay_tables
    partitions(tmp_path)
    path = manifest(tmp_path)
    monkeypatch.setattr(assay_tables, "find_spec", lambda name: None if name == "statsmodels" else object())
    task = assay_tables.assay_task_specs(path, tmp_path)[0]
    assert task["ready"] is False
    assert "statsmodels" in task["missing_inputs"][0]


def test_catalog_execution_completion_and_changed_inputs(monkeypatch, tmp_path):
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    source = tmp_path / "dataset"
    source.mkdir()
    partitions(source)
    manifest(source)
    profile = scan_project_profile(source)
    plan = plan_assistant_tasks(profile)
    task = next(t for t in plan.tasks if t.key.startswith("assay_qc_"))
    assert task.ready
    assert "measurements.csv" in task.title
    from liquidbiopsy_agent.agent.data_state import build_liquid_biopsy_data_state
    evidence = build_liquid_biopsy_data_state(profile)
    assert evidence["readiness"]["has_visible_liquid_biopsy_input"]
    assert "assay:digital-pcr" in evidence["signal_families"]
    assert evidence["input_counts"]["assay_tables"] == 1
    assert evidence["assay_contracts"][0]["inputs"]["table"]["path"].endswith("measurements.csv")
    assert not evidence["blockers"]
    assert all(c["data_situation"] != "no supported analyzable input detected" for c in evidence["minimum_output_contract"])
    execute_assistant_task(task, profile=profile)
    updated = plan_assistant_tasks(scan_project_profile(source))
    assert not next(t for t in updated.tasks if t.key == task.key).ready
    table = pd.read_csv(source / "measurements.csv")
    table.loc[0, "positive_partitions"] = 1
    table.to_csv(source / "measurements.csv", index=False)
    changed = plan_assistant_tasks(scan_project_profile(source))
    assert any(t.key.startswith("assay_qc_") and t.key != task.key and t.ready for t in changed.tasks)


def test_real_pydeseq2_contrast(tmp_path):
    pytest.importorskip("pydeseq2")
    rng = np.random.default_rng(713)
    n_features, n_samples = 100, 8
    counts = rng.negative_binomial(20, .3, (n_features, n_samples))
    counts[:20, 4:] *= 4
    frame = pd.DataFrame(counts, columns=[f"S{i}" for i in range(n_samples)])
    frame.insert(0, "feature_id", [f"F{i}" for i in range(n_features)])
    frame.to_csv(tmp_path / "measurements.csv", index=False)
    pd.DataFrame({"sample_id": [f"S{i}" for i in range(n_samples)], "condition": ["control"] * 4 + ["case"] * 4}).to_csv(tmp_path / "metadata.csv", index=False)
    path = manifest(tmp_path, "cell-free-rna", "raw_counts", metadata="metadata.csv", contrast=["case", "control"], independent_samples=True)
    run_assay_table(path, tmp_path / "qc")
    assert not (tmp_path / "qc" / "differential_expression.csv").exists()
    run_assay_table(path, tmp_path / "de", differential=True)
    results = pd.read_csv(tmp_path / "de" / "differential_expression.csv").set_index("feature_id")
    assert results.loc["F0", "log2FoldChange"] > 1
    assert (results.padj < .05).sum() > 0
    assert (tmp_path / "de" / "differential_expression.png").stat().st_size > 5000
    report = (tmp_path / "de" / "report.md").read_text()
    assert "| feature_id |" in report and "log2FoldChange" in report
    diagnostics = json.loads((tmp_path / "de" / "model_diagnostics.json").read_text())
    assert diagnostics["finite_adjusted_estimates"] > 0
    for warning in diagnostics["warnings"]:
        assert warning in report
    assert "pydeseq2" in json.loads((tmp_path / "de" / "provenance.json").read_text())["package_versions"]


def test_completeness_plot_visibly_distinguishes_complete_and_missing_values():
    from liquidbiopsy_agent.analysis.assay_tables import _plot_completeness
    from matplotlib import pyplot as plt
    import pandas as pd
    import numpy as np
    for values, expected, note in [([[0,1],[2,3]],[1,1],'no missing values'),
                                   ([[0,np.nan],[2,3]],[.5,1],'1 missing values')]:
        fig,ax=plt.subplots()
        _plot_completeness(ax,pd.DataFrame(values,index=['a','b']),2)
        assert [p.get_height() for p in ax.patches[:2]]==expected
        assert any(note in t.get_text() for t in ax.texts)
        assert ax.get_ylim()[1]>1
        if note.startswith('1 '):
            assert [p.get_height() for p in ax.patches[2:]]==[.5,0]
        plt.close(fig)

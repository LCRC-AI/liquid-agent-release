from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.agent.assistant import execute_assistant_task, plan_assistant_tasks, scan_project_profile
from liquidbiopsy_agent.agent.assistant import (
    _detect_label_tables,
    _label_column_candidates,
    build_metadata_profile,
    build_metadata_profile_from_selection,
)
from liquidbiopsy_agent.analysis import analyze_cfdna_signal_matrix, run_cfdna_analysis_suite
from liquidbiopsy_agent.analysis.signal_matrix import load_signal_matrix, pca_projection
from liquidbiopsy_agent.shell import _deterministic_planning_brief
from liquidbiopsy_agent.visualization import run_cfdna_plot_suite


def _write_feature_by_sample_matrix(path: Path) -> None:
    path.write_text(
        "\n".join(
            [
                "gene|length\tCRC-PKU-01-wgs\tCRC-PKU-02-wgs\tNC-PKU-01-wgs\tNC-PKU-02-wgs",
                "GENE_A|100\t10\t11\t2\t3",
                "GENE_B|120\t9\t8\t3\t4",
                "GENE_C|90\t2\t3\t9\t10",
                "GENE_D|80\t5\t6\t5\t6",
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def _write_labeled_feature_matrix(path: Path, n_samples: int = 24) -> None:
    samples = [f"S{i:02d}" for i in range(n_samples)]
    rows = ["feature\t" + "\t".join(samples)]
    for feature_idx in range(8):
        values: list[str] = []
        for sample_idx in range(n_samples):
            is_case = sample_idx >= n_samples // 2
            base = 9 if (is_case and feature_idx < 3) or ((not is_case) and feature_idx >= 3) else 2
            values.append(str(base + (sample_idx % 3)))
        rows.append(f"F{feature_idx}\t" + "\t".join(values))
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def _write_labeled_metadata(path: Path, n_samples: int = 24, suffix: str = ".csv") -> None:
    lines = ["sample_id,condition,batch"]
    for sample_idx in range(n_samples):
        label = "control" if sample_idx < n_samples // 2 else "cancer"
        lines.append(f"S{sample_idx:02d},{label},B{sample_idx % 2}")
    if suffix == ".jsonl":
        import json

        records = [
            {"sample_id": f"S{sample_idx:02d}", "condition": "control" if sample_idx < n_samples // 2 else "cancer"}
            for sample_idx in range(n_samples)
        ]
        path.write_text("\n".join(json.dumps(row) for row in records) + "\n", encoding="utf-8")
    else:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_load_feature_by_sample_matrix_and_infer_labels(tmp_path: Path) -> None:
    matrix_path = tmp_path / "GSE186573_DNA-CNV_CPM_matrix_gene.tsv"
    _write_feature_by_sample_matrix(matrix_path)

    loaded = load_signal_matrix(matrix_path)

    assert loaded.source_kind == "feature_rows_sample_columns"
    assert loaded.matrix.shape == (4, 4)
    assert list(loaded.matrix.index) == ["CRC-PKU-01-wgs", "CRC-PKU-02-wgs", "NC-PKU-01-wgs", "NC-PKU-02-wgs"]

    summary = analyze_cfdna_signal_matrix(
        matrix_table=matrix_path,
        output_dir=tmp_path / "analysis",
        signal_family="cnv_matrix",
    )
    assert summary["label_source"] == "inferred_from_sample_id_tokens"
    assert set(summary["label_classes"]) == {"CRC", "NC"}
    assert Path(summary["sample_summary_csv"]).is_file()
    assert Path(summary["top_feature_effects_csv"]).is_file()


def test_load_gene_count_matrix_ignores_coordinate_annotation_columns(tmp_path: Path) -> None:
    matrix_path = tmp_path / "GSE160314_Raw_gene_counts_matrix.tsv"
    matrix_path.write_text(
        "\n".join(
            [
                "Chromosome\tStart\tStop\tStrand\tGene Symbol\tpt1_ctc\tpt2_ctc\tpt3_ctc",
                "15\t67493005\t67547537\t-\tAAGAB\t2\t1\t0",
                "14\t23527774\t23564824\t-\tACIN1\t0\t0\t1",
                "22\t51176632\t51183768\t+\tACR\t11\t4\t4",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    loaded = load_signal_matrix(matrix_path)

    assert loaded.source_kind == "feature_rows_sample_columns"
    assert loaded.feature_id_column == "Gene Symbol"
    assert list(loaded.matrix.index) == ["pt1_ctc", "pt2_ctc", "pt3_ctc"]
    assert "Start" not in loaded.matrix.index
    assert "Stop" not in loaded.matrix.index
    assert list(loaded.matrix.columns) == ["AAGAB", "ACIN1", "ACR"]


def test_load_epic_like_matrix_as_beta_proxy(tmp_path: Path) -> None:
    matrix_path = tmp_path / "GSE214344_MatrixSignalGEO.tsv"
    matrix_path.write_text(
        "\n".join(
            [
                "ID_REF\tCT14 Unmethylated Signal\tCT14 Methylated Signal\tCT14 Detection Pval\tCT20 Unmethylated Signal\tCT20 Methylated Signal\tCT20 Detection Pval",
                "cg00000029\t100\t50\t0.1\t90\t90\t0.2",
                "cg00000103\t75\t25\t0.2\t40\t60\t0.3",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    loaded = load_signal_matrix(matrix_path)

    assert loaded.source_kind == "feature_rows_epic_methylated_unmethylated_signals"
    assert loaded.value_kind == "beta_proxy"
    assert loaded.matrix.shape == (2, 2)
    assert round(float(loaded.matrix.loc["CT14", "cg00000029"]), 3) == 0.333
    assert round(float(loaded.matrix.loc["CT20", "cg00000029"]), 3) == 0.5


def test_epic_missing_negative_and_zero_total_do_not_become_zero(tmp_path):
    path = tmp_path / "probe_signals.tsv"
    path.write_text("ID_REF\tS1 Unmethylated Signal\tS1 Methylated Signal\tS2 Unmethylated Signal\tS2 Methylated Signal\n"
                    "cg1\t0\t0\t10\t0\ncg2\tNA\t10\t-1\t10\ncg3\t10\t10\t10\t10\n")
    result = load_signal_matrix(path).matrix
    assert pd.isna(result.loc["S1", "cg1"])
    assert pd.isna(result.loc["S1", "cg2"])
    assert pd.isna(result.loc["S2", "cg2"])
    assert result.loc["S2", "cg1"] == 0


def test_matrix_pca_uses_complete_features_and_never_fabricates_missing_data():
    matrix = pd.DataFrame({"complete": [1, 2, 4], "missing": [100, np.nan, 1], "constant": [1, 1, 1]}, index=["A", "B", "C"])
    actual = pca_projection(matrix)
    expected = pca_projection(matrix[["complete"]])
    pd.testing.assert_frame_equal(actual, expected)
    assert pca_projection(matrix[["missing", "constant"]]).empty
    assert pd.isna(matrix.loc["B", "missing"])


def test_duplicate_feature_ids_are_not_silently_renamed(tmp_path):
    path = tmp_path / "signal_matrix.tsv"
    path.write_text("feature_id\tS1\tS2\nF1\t1\t2\nF1\t3\t4\n")
    with pytest.raises(ValueError, match="[Dd]uplicate|unique"):
        load_signal_matrix(path)


def test_agent_detects_supplied_matrices_and_plans_analysis(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE186573"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    matrix_path = suppl / "GSE186573_DNA-CNV_CPM_matrix_gene.tsv"
    _write_feature_by_sample_matrix(matrix_path)

    profile = scan_project_profile(suppl)
    plan = plan_assistant_tasks(profile, goal="plan a first-pass CNV matrix analysis")

    assert profile.cnv_matrix_tables == [str(matrix_path.resolve())]
    analysis_task = next(task for task in plan.tasks if task.key == "cfdna_analysis")
    viz_task = next(task for task in plan.tasks if task.key == "cfdna_visualization")
    assert analysis_task.parameters["cnv_matrix_table"] == str(matrix_path.resolve())
    assert "--cnv_matrix_table" in analysis_task.command_preview
    assert viz_task.parameters["cnv_matrix_table"] == str(matrix_path.resolve())


def test_metadata_profile_detects_jsonl_labels_and_enables_supervised_planning(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE999999"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    matrix_path = suppl / "GSE999999_cfDNA_signal_matrix.tsv"
    metadata_path = suppl / "metadata.jsonl"
    _write_labeled_feature_matrix(matrix_path)
    _write_labeled_metadata(metadata_path, suffix=".jsonl")

    profile = scan_project_profile(suppl)
    plan = plan_assistant_tasks(profile, goal="run a label-aware first-pass analysis")

    assert profile.metadata_profile.available is True
    assert profile.metadata_profile.label_col == "condition"
    assert profile.metadata_profile.supervision_mode == "supervised"
    assert profile.metadata_profile.coverage == 1.0
    analysis_task = next(task for task in plan.tasks if task.key == "cfdna_analysis")
    assert analysis_task.parameters["labels_table"] == str(metadata_path.resolve())
    assert analysis_task.parameters["labels_label_col"] == "condition"
    assert analysis_task.parameters["supervised_modeling"] == "auto"
    assert "--supervised_modeling auto" in analysis_task.command_preview


def test_low_sample_metadata_stays_grouped_without_supervised_training(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE999998"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    matrix_path = suppl / "GSE999998_cfDNA_signal_matrix.tsv"
    metadata_path = suppl / "metadata.csv"
    _write_labeled_feature_matrix(matrix_path, n_samples=8)
    _write_labeled_metadata(metadata_path, n_samples=8)

    profile = scan_project_profile(suppl)
    plan = plan_assistant_tasks(profile, goal="run a grouped first-pass analysis")

    assert profile.metadata_profile.available is True
    assert profile.metadata_profile.supervision_mode == "grouped"
    analysis_task = next(task for task in plan.tasks if task.key == "cfdna_analysis")
    assert analysis_task.parameters["labels_table"] == str(metadata_path.resolve())
    assert analysis_task.parameters["supervised_modeling"] == "off"


def test_metadata_profile_uses_matched_sample_classes_for_supervision(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE999997"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    matrix_path = suppl / "GSE999997_cfDNA_signal_matrix.tsv"
    metadata_path = suppl / "metadata.csv"
    _write_labeled_feature_matrix(matrix_path, n_samples=20)
    rows = ["sample_id,condition"]
    rows.extend(f"S{i:02d},control" for i in range(20))
    rows.extend(f"EXT{i:02d},case" for i in range(20))
    metadata_path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    profile = scan_project_profile(suppl)

    assert profile.metadata_profile.matched_samples == 20
    assert profile.metadata_profile.label_classes == {"control": 20}
    assert profile.metadata_profile.supervision_mode == "unsupervised"


def test_administrative_pairing_columns_are_not_automatic_biological_labels(tmp_path: Path) -> None:
    pairing = tmp_path / "pairing.csv"
    pairing.write_text(
        "sample_id,author_S1_sha256,collection_provenance,identity_kind,role,analysis_split\n"
        + "\n".join(f"S{i},{'a' * 64},Author source audit,registry_alias,{'train' if i < 4 else 'test'},fold_1" for i in range(8))
        + "\n", encoding="utf-8",
    )
    assert _label_column_candidates(str(pairing), id_col="sample_id") == []
    profile = build_metadata_profile(_detect_label_tables(tmp_path))
    assert profile.available is False
    assert profile.label_col is None
    assert profile.coverage == 0.0

    # An explicit selection retains its established behavior; only automatic
    # inference excludes these administrative fields.
    explicit = build_metadata_profile_from_selection(
        labels_table=str(pairing), labels_sample_col="sample_id", labels_label_col="role",
    )
    assert explicit.available is True
    assert explicit.label_classes == {"train": 4, "test": 4}


@pytest.mark.parametrize("suffix", [".csv", ".tsv", ".json", ".jsonl"])
def test_genuine_metadata_formats_and_constant_labels_remain_available(tmp_path: Path, suffix: str) -> None:
    path = tmp_path / f"sample_metadata{suffix}"
    rows = [{"sample_id": f"S{i}", "condition": "control", "author_sha256": "b" * 64} for i in range(8)]
    if suffix == ".json":
        path.write_text(json.dumps({"samples": rows}), encoding="utf-8")
    elif suffix == ".jsonl":
        path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    else:
        pd.DataFrame(rows).to_csv(path, sep="\t" if suffix == ".tsv" else ",", index=False)
    profile = build_metadata_profile(_detect_label_tables(tmp_path), sample_ids=[f"S{i}" for i in range(8)])
    assert profile.available is True
    assert profile.label_col == "condition"
    assert profile.label_classes == {"control": 8}
    assert profile.coverage == 1.0
    assert profile.supervision_mode == "unsupervised"


def test_json_configuration_without_requested_sample_id_is_not_a_sample_label_table(tmp_path: Path) -> None:
    path = tmp_path / "semantic-metadata.json"
    path.write_text(json.dumps({
        "case_id": "categorical_time_technical", "conditions_original_order": ["before", "after"],
        "generation": {"effects": [[0, 0.4], [0, -0.1]]}, "schema": "reference_design_fixture",
    }), encoding="utf-8")
    profile = build_metadata_profile(_detect_label_tables(tmp_path))
    assert profile.available is False
    assert profile.selected_table is None
    assert profile.label_col is None
    assert "conditions_original_order" not in _label_column_candidates(str(path), id_col="case_id")


def test_json_list_and_object_values_cannot_be_inferred_as_categories(tmp_path: Path) -> None:
    path = tmp_path / "metadata.json"
    path.write_text(json.dumps({"samples": [
        {"sample_id": f"S{i}", "conditions_original_order": ["before", "after"],
         "condition_notes": {"category": "case"}, "condition": "case" if i < 4 else "control"}
        for i in range(8)
    ]}), encoding="utf-8")
    assert _label_column_candidates(str(path), id_col="sample_id") == ["condition"]
    profile = build_metadata_profile(_detect_label_tables(tmp_path))
    assert profile.available is True
    assert profile.label_col == "condition"
    assert profile.supervision_mode == "grouped"


def test_biological_identity_labels_and_single_record_json_remain_available(tmp_path: Path) -> None:
    path = tmp_path / "clinical_metadata.json"
    path.write_text(json.dumps({"sample_id": "S1", "tissue_identity": "plasma", "tumour_identity": "CRC"}), encoding="utf-8")
    assert _label_column_candidates(str(path), id_col="sample_id") == ["tissue_identity", "tumour_identity"]
    profile = build_metadata_profile(_detect_label_tables(tmp_path), sample_ids=["S1"])
    assert profile.available is True
    assert profile.coverage == 1.0
    assert profile.label_col in {"tissue_identity", "tumour_identity"}


def test_supervised_cfdna_analysis_writes_exploratory_model_summary(tmp_path: Path) -> None:
    matrix_path = tmp_path / "cfDNA_signal_matrix.tsv"
    metadata_path = tmp_path / "metadata.csv"
    _write_labeled_feature_matrix(matrix_path)
    _write_labeled_metadata(metadata_path)

    summary = run_cfdna_analysis_suite(
        output_dir=tmp_path / "analysis",
        signal_matrix_table=matrix_path,
        labels_table=metadata_path,
        labels_sample_col="sample_id",
        labels_label_col="condition",
        supervised_modeling="auto",
        supervised_backend="sklearn_logistic_regression",
    )
    supervised = summary["modules"]["supervised_modeling"]

    if importlib.util.find_spec("sklearn") is None:
        assert supervised["status"] == "skipped"
        assert "scikit-learn" in supervised["reason"]
    else:
        assert supervised["status"] == "completed"
        assert supervised["backend"] == "sklearn_logistic_regression"
        assert supervised["exploratory_only"] is True
        assert Path(supervised["summary_json"]).is_file()


def test_agent_recommended_matrix_analysis_executes_real_outputs(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE186575"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    matrix_path = suppl / "GSE186575_DNA-Met_CPM_matrix_promoter.tsv"
    _write_feature_by_sample_matrix(matrix_path)

    profile = scan_project_profile(suppl)
    plan = plan_assistant_tasks(profile, goal="run the next real liquid biopsy analysis")
    task = next(task for task in plan.tasks if task.recommended)

    assert task.key == "cfdna_analysis"
    result = execute_assistant_task(task, profile=profile)

    output_dir = Path(result["output_dir"])
    assert output_dir.is_dir()
    assert (output_dir / "cfdna_analysis_summary.json").is_file()
    assert "methylation_matrix" in result["modules"]
    module = result["modules"]["methylation_matrix"]
    assert Path(module["summary_json"]).is_file()
    assert Path(module["sample_summary_csv"]).is_file()


def test_medical_planning_brief_mentions_supplied_matrix(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE186575"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    matrix_path = suppl / "GSE186575_DNA-Met_CPM_matrix_promoter.tsv"
    _write_feature_by_sample_matrix(matrix_path)

    profile = scan_project_profile(suppl)
    plan = plan_assistant_tasks(profile)
    brief = "\n".join(_deterministic_planning_brief(profile, plan, goal=None)).lower()

    assert "methylation signal matrix" in brief
    assert "no immediately actionable" not in brief


def test_wide_pca_scores_are_finite_orthogonal_and_warning_free():
    import warnings
    import numpy as np
    from liquidbiopsy_agent.analysis.signal_matrix import pca_projection
    rng = np.random.default_rng(42)
    matrix = pd.DataFrame(rng.normal(size=(73, 4000)))
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        result = pca_projection(matrix)
    scores = result[["PC1", "PC2"]].to_numpy()
    assert np.isfinite(scores).all()
    np.testing.assert_allclose(scores.mean(axis=0), 0, atol=1e-5)
    assert abs(float((scores[:, 0] * scores[:, 1]).sum())) < .01
    assert (scores[:, 0] ** 2).sum() >= (scores[:, 1] ** 2).sum()
    assert result.sample_id.tolist() == matrix.index.astype(str).tolist()


def test_run_analysis_and_plot_suite_on_supplied_matrix(tmp_path: Path) -> None:
    matrix_path = tmp_path / "GSE186575_DNA-Met_CPM_matrix_promoter.tsv"
    _write_feature_by_sample_matrix(matrix_path)

    analysis = run_cfdna_analysis_suite(
        output_dir=tmp_path / "analysis_suite",
        methylation_matrix_table=matrix_path,
        matrix_max_features=10,
    )
    plots = run_cfdna_plot_suite(
        output_dir=tmp_path / "plot_suite",
        methylation_matrix_table=matrix_path,
        matrix_max_features=10,
    )

    assert "methylation_matrix" in analysis["modules"]
    assert Path(analysis["modules"]["methylation_matrix"]["summary_json"]).is_file()
    assert "methylation_matrix" in plots["modules"]
    module = plots["modules"]["methylation_matrix"]
    assert Path(module["figure"]).is_file()
    assert Path(module["projection_figure"]).is_file()
    if module.get("interactive_projection_html"):
        assert Path(module["interactive_projection_html"]).is_file()

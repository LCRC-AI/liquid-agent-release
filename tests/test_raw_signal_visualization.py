from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pandas as pd
import pytest

from liquidbiopsy_agent.agent.assistant import (
    _browser_track_focus_key,
    plan_assistant_tasks,
    scan_project_profile,
    summarize_project_outputs,
)
from liquidbiopsy_agent.analysis import run_cfdna_browser_track_comparison, run_cfdna_raw_signal_analysis_suite
from liquidbiopsy_agent.visualization import run_cfdna_raw_signal_suite


def test_raw_signal_plot_suite_writes_interactive_html_when_plotly_available(tmp_path: Path) -> None:
    bedgraph = tmp_path / "sample_a.bedGraph"
    bedgraph.write_text(
        "\n".join(
            [
                "chr1\t0\t100\t0.1",
                "chr1\t100\t200\t0.3",
                "chr1\t200\t300\t-0.2",
                "chr2\t0\t100\t0.5",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    summary = run_cfdna_raw_signal_suite(
        output_dir=tmp_path / "visualisation",
        coverage_input=bedgraph,
        coverage_format="bedgraph",
    )

    profile = summary["modules"]["genomewide_signal_profile"]
    heatmap = summary["modules"]["sample_bin_heatmap"]
    assert Path(profile["profile_figure"]).is_file()
    assert Path(heatmap["heatmap_figure"]).is_file()
    if importlib.util.find_spec("plotly") is not None:
        assert Path(profile["interactive_profile_html"]).is_file()
        assert Path(heatmap["interactive_heatmap_html"]).is_file()


def test_agent_keeps_all_compatible_coverage_tracks_from_selected_folder(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE171434"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    large = suppl / "large_track.bigwig"
    small = suppl / "small_track.bigwig"
    large.write_bytes(b"0" * 1024)
    small.write_bytes(b"0" * 10)

    profile = scan_project_profile(suppl)
    plan = plan_assistant_tasks(profile, goal="analyze the selected coverage dataset")
    raw_tasks = [task for task in plan.tasks if task.key in {"cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization"}]

    assert raw_tasks
    for task in raw_tasks:
        assert task.parameters["coverage_input"] == str(suppl.resolve())
        assert any("all 2 compatible tracks" in note for note in task.notes)
        assert "small_track.bigwig" in task.command_preview


def test_raw_signal_variant_vaf_suite_accepts_maf_style_counts(tmp_path: Path) -> None:
    variants = tmp_path / "ctdna_variants.csv"
    variants.write_text(
        "\n".join(
            [
                "Tumor_Sample_Barcode,Hugo_Symbol,t_ref_count,t_alt_count",
                "case_1,ERBB2,90,10",
                "case_1,TP53,80,20",
                "control_1,KRAS,98,2",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    labels = tmp_path / "labels.csv"
    labels.write_text("sample_id,her2_status\ncase_1,positive\ncontrol_1,negative\n", encoding="utf-8")

    visual_summary = run_cfdna_raw_signal_suite(
        output_dir=tmp_path / "visualisation",
        labels_table=labels,
        variant_input=variants,
    )
    analysis_summary = run_cfdna_raw_signal_analysis_suite(
        output_dir=tmp_path / "analysis",
        labels_table=labels,
        variant_input=variants,
    )

    visual_variants = visual_summary["modules"]["variant_vaf_distribution"]
    numeric_variants = analysis_summary["modules"]["variants"]
    assert visual_variants["n_samples"] == 2
    assert visual_variants["n_variants"] == 3
    assert Path(visual_variants["distribution_figure"]).is_file()
    if importlib.util.find_spec("plotly") is not None:
        assert Path(visual_variants["interactive_distribution_html"]).is_file()
    assert Path(visual_variants["sample_summary_csv"]).is_file()
    assert numeric_variants["samples"] == 2
    assert numeric_variants["variants"] == 3
    assert Path(numeric_variants["summary_json"]).is_file()
    assert Path(numeric_variants["gene_summary_csv"]).is_file()


def test_browser_track_followup_writes_markdown_tables_and_figures(tmp_path: Path) -> None:
    track_summary = tmp_path / "cfdna_raw_browser_tracks__bigbed_track_summary.csv"
    track_summary.write_text(
        "\n".join(
            [
                "file_name,file_size_mb,n_chromosomes_with_intervals,n_intervals_counted,total_interval_bp,mean_interval_bp,median_interval_bp,mean_score",
                "A.bb,10,2,1000,50000,50,45,2.0",
                "B.bb,11,2,1500,70000,47,42,3.0",
                "C.bb,12,2,800,30000,38,35,1.5",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    chromosome_summary = tmp_path / "cfdna_raw_browser_tracks__bigbed_chromosome_summary.csv"
    chromosome_summary.write_text(
        "\n".join(
            [
                "file_name,chromosome,chrom_size,n_intervals,total_interval_bp,mean_interval_bp,mean_score",
                "A.bb,chr1,1000000,600,30000,50,2.0",
                "A.bb,chr2,1000000,400,20000,50,2.0",
                "B.bb,chr1,1000000,900,45000,50,3.0",
                "B.bb,chr2,1000000,600,25000,42,3.0",
                "C.bb,chr1,1000000,300,10000,33,1.5",
                "C.bb,chr2,1000000,500,20000,40,1.5",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    density = tmp_path / "cfdna_raw_browser_tracks__bigbed_representative_density.csv"
    density.write_text(
        "\n".join(
            [
                "file_name,chromosome,bin_index,bin_start,bin_end,interval_count,intervals_per_mb,covered_interval_bp",
                "A.bb,chr1,0,0,100000,10,100,1000",
                "A.bb,chr1,1,100000,200000,20,200,2000",
                "B.bb,chr1,0,0,100000,15,150,1500",
                "B.bb,chr1,1,100000,200000,25,250,2500",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    summary = run_cfdna_browser_track_comparison(
        track_summary_csv=track_summary,
        chromosome_summary_csv=chromosome_summary,
        representative_density_csv=density,
        output_dir=tmp_path / "followup",
    )

    assert summary["task"] == "cfdna_browser_track_comparison"
    assert summary["top_track_by_covered_bp"] == "B"
    assert Path(summary["track_metrics_csv"]).is_file()
    assert Path(summary["chromosome_density_csv"]).is_file()
    assert Path(summary["track_correlation_csv"]).is_file()
    assert Path(summary["report_md"]).is_file()
    assert all(Path(path).is_file() for path in summary["figures"])
    report = Path(summary["report_md"]).read_text(encoding="utf-8")
    assert "## Executive conclusion" in report
    assert "![Track interval burden]" in report
    assert "| track_id" in report
    assert "mean_score" not in report
    assert "mean_score" not in pd.read_csv(summary["track_metrics_csv"]).columns
    assert "mean_score" not in pd.read_csv(summary["chromosome_density_csv"]).columns
    assert "Grey/NA" in report
    # Two observed chromosomes cannot support the minimum-three correlation.
    correlations = pd.read_csv(summary["track_correlation_csv"], index_col=0)
    assert correlations.isna().all().all()

    profile = scan_project_profile(tmp_path)
    normal = plan_assistant_tasks(profile, goal="What can I inspect next?")
    completed = next(t for t in normal.tasks if t.key == "cfdna_browser_track_comparison")
    assert not completed.ready
    rerun = plan_assistant_tasks(profile, goal="Explicitly rerun cfdna_browser_track_comparison")
    assert next(t for t in rerun.tasks if t.key == completed.key).ready


def test_comparison_heatmaps_preserve_missing_values(tmp_path: Path, monkeypatch) -> None:
    import numpy as np
    import matplotlib.pyplot as plt
    from liquidbiopsy_agent.analysis.cfdna_browser_track_followup import (
        _save_chromosome_heatmap, _save_similarity_heatmap,
    )
    monkeypatch.setattr(plt, "close", lambda *_: None)
    density = pd.DataFrame({
        "track_id": ["a", "a", "b"], "chromosome": ["chr1", "chr2", "chr1"],
        "intervals_per_mb": [0.0, 2.0, 3.0],
    })
    _save_chromosome_heatmap(density, tmp_path / "density.png")
    values = plt.gcf().axes[0].images[0].get_array()
    assert not np.ma.getmaskarray(values)[0, 0] and values[0, 0] == 0
    assert np.ma.getmaskarray(values)[1, 1]
    _save_similarity_heatmap(pd.DataFrame([[1, np.nan], [np.nan, 1]]), tmp_path / "similarity.png")
    ax = plt.gcf().axes[0]
    assert np.ma.getmaskarray(ax.images[0].get_array())[0, 1]
    assert [text.get_text() for text in ax.texts].count("NA") == 2


def test_agent_plans_browser_track_followup_after_first_pass_outputs(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    analysis_tracks = dataset / "analysis" / "cfdna_raw" / "assistant_001" / "browser_tracks"
    visual_tracks = dataset / "visualisation" / "cfdna_raw" / "assistant_001" / "browser_tracks"
    analysis_tracks.mkdir(parents=True)
    visual_tracks.mkdir(parents=True)
    (dataset / "analysis" / "cfdna_raw" / "assistant_001" / "cfdna_raw_signal_analysis_summary.json").write_text(
        '{"task": "cfdna_raw_signal_analysis"}\n',
        encoding="utf-8",
    )
    (dataset / "visualisation" / "cfdna_raw" / "assistant_001" / "cfdna_raw_signal_summary.json").write_text(
        '{"task": "cfdna_raw_signal_visualization"}\n',
        encoding="utf-8",
    )
    for root in (analysis_tracks, visual_tracks):
        (root / "cfdna_raw_browser_tracks__bigbed_track_summary.csv").write_text(
            "file_name,n_intervals_counted,total_interval_bp\nA.bb,100,1000\nB.bb,200,2000\n",
            encoding="utf-8",
        )
        (root / "cfdna_raw_browser_tracks__bigbed_chromosome_summary.csv").write_text(
            "file_name,chromosome,chrom_size,n_intervals,total_interval_bp\nA.bb,chr1,1000,50,500\nB.bb,chr1,1000,100,1000\n",
            encoding="utf-8",
        )

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="continue from the latest results")

    assert plan.recommended_task_key == "cfdna_browser_track_comparison"
    assert any(task.key == "cfdna_browser_track_comparison" and task.ready for task in plan.tasks)


def test_agent_runs_focused_browser_track_followup_when_user_names_focus(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    visual_tracks = dataset / "visualisation" / "cfdna_raw" / "assistant_001" / "browser_tracks"
    visual_tracks.mkdir(parents=True)
    (dataset / "visualisation" / "cfdna_raw" / "assistant_001" / "cfdna_raw_signal_summary.json").write_text(
        '{"task": "cfdna_raw_signal_visualization"}\n',
        encoding="utf-8",
    )
    (visual_tracks / "cfdna_raw_browser_tracks__bigbed_track_summary.csv").write_text(
        "file_name,n_intervals_counted,total_interval_bp\nA.bb,100,1000\nB.bb,200,2000\n",
        encoding="utf-8",
    )
    (visual_tracks / "cfdna_raw_browser_tracks__bigbed_chromosome_summary.csv").write_text(
        "file_name,chromosome,chrom_size,n_intervals,total_interval_bp\n"
        "A.bb,chrX,1000,50,500\nB.bb,chrX,1000,100,1000\n",
        encoding="utf-8",
    )

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(
        profile,
        goal="Plan a concrete follow-up focused on chrX variability and the strongest browser-track similarity.",
    )

    assert plan.recommended_task_key == "cfdna_browser_track_focused_followup"


def test_review_markdown_embeds_browser_track_report_without_method_advice_false_modalities(
    monkeypatch, tmp_path: Path
) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    source_dir = dataset / "analysis" / "cfdna_raw" / "assistant_001" / "browser_tracks"
    source_dir.mkdir(parents=True)
    track_summary = source_dir / "cfdna_raw_browser_tracks__bigbed_track_summary.csv"
    chromosome_summary = source_dir / "cfdna_raw_browser_tracks__bigbed_chromosome_summary.csv"
    track_summary.write_text(
        "file_name,n_intervals_counted,total_interval_bp\nA.bb,100,1000\nB.bb,200,2000\n",
        encoding="utf-8",
    )
    chromosome_summary.write_text(
        "file_name,chromosome,chrom_size,n_intervals,total_interval_bp\n"
        "A.bb,chr1,1000,50,500\nB.bb,chr1,1000,100,1000\n",
        encoding="utf-8",
    )
    run_cfdna_browser_track_comparison(
        track_summary_csv=track_summary,
        chromosome_summary_csv=chromosome_summary,
        output_dir=dataset / "analysis" / "cfdna_raw_followup" / "assistant_001",
    )
    method_dir = dataset / "analysis" / "method_advisor" / "assistant_001"
    method_dir.mkdir(parents=True)
    (method_dir / "liquid_biopsy_method_advice.json").write_text(
        '{"top_methods": ["variant", "CNV", "fragmentomics", "methylation"]}\n',
        encoding="utf-8",
    )

    profile = scan_project_profile(dataset)
    review = summarize_project_outputs(profile)
    markdown = Path(review["review_md"]).read_text(encoding="utf-8")

    assert "## Integrated analysis results" in markdown
    assert "| track_id |" in markdown
    assert "![Track interval burden]" in markdown
    assert "Variant/VAF evidence" not in markdown
    assert "CNV or arm-level burden evidence" not in markdown
    assert "Fragmentomics evidence" not in markdown
    assert "Methylation evidence" not in markdown


def test_review_markdown_embeds_raw_signal_figures_and_tables(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    visual_tracks = dataset / "visualisation" / "cfdna_raw" / "assistant_001" / "browser_tracks"
    visual_tracks.mkdir(parents=True)
    (dataset / "suppl").mkdir(parents=True)
    (dataset / "suppl" / "GSE71378_A.bb").write_bytes(b"bb")
    (visual_tracks.parent / "cfdna_raw_signal_summary.json").write_text(
        '{"task": "cfdna_raw_signal_visualization", "modules": {"browser_track_bundle": {}}}\n',
        encoding="utf-8",
    )
    (visual_tracks / "cfdna_raw_browser_tracks__bigbed_track_summary.csv").write_text(
        "file_name,n_intervals_counted,total_interval_bp\nA.bb,100,1000\nB.bb,200,2000\n",
        encoding="utf-8",
    )
    (visual_tracks / "cfdna_raw_browser_tracks__bigbed_track_distribution.png").write_bytes(b"fake-png")

    profile = scan_project_profile(dataset)
    review = summarize_project_outputs(profile)
    markdown = Path(review["review_md"]).read_text(encoding="utf-8")

    assert "## Embedded result figures" in markdown
    assert "## Embedded result tables" in markdown
    assert "![Raw Browser Tracks Bigbed Track Distribution]" in markdown
    assert "| file_name | n_intervals_counted | total_interval_bp |" in markdown
    assert "| A.bb | 100 | 1000 |" in markdown


def test_agent_plans_focused_browser_track_followup_after_existing_comparison(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    visual_tracks = dataset / "visualisation" / "cfdna_raw" / "assistant_001" / "browser_tracks"
    followup_dir = dataset / "analysis" / "cfdna_raw_followup" / "assistant_002"
    visual_tracks.mkdir(parents=True)
    followup_dir.mkdir(parents=True)
    (visual_tracks / "cfdna_raw_browser_tracks__bigbed_track_summary.csv").write_text(
        "file_name,n_intervals_counted,total_interval_bp\nA.bb,100,1000\nB.bb,200,2000\n",
        encoding="utf-8",
    )
    (visual_tracks / "cfdna_raw_browser_tracks__bigbed_chromosome_summary.csv").write_text(
        "file_name,chromosome,chrom_size,n_intervals,total_interval_bp\n"
        "A.bb,chrX,1000,50,500\nB.bb,chrX,1000,100,1000\n",
        encoding="utf-8",
    )
    (followup_dir / "cfdna_browser_track_comparison_summary.json").write_text(
        '{"task": "cfdna_browser_track_comparison", "track_count": 2}\n',
        encoding="utf-8",
    )
    (followup_dir / "cfdna_browser_track_comparison_report.md").write_text(
        "# cfDNA Browser-Track Follow-up Report\n",
        encoding="utf-8",
    )

    goal = "Plan a concrete follow-up focused on chrX variability and the strongest browser-track similarity."
    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal=goal)
    focused = next(task for task in plan.tasks if task.key == "cfdna_browser_track_focused_followup")

    assert plan.recommended_task_key == "cfdna_browser_track_focused_followup"
    assert focused.ready
    assert focused.parameters["focus"] == goal
    assert focused.parameters["focus_key"]

    (followup_dir / "cfdna_browser_track_comparison_summary.json").write_text(
        '{"task": "cfdna_browser_track_comparison", "track_count": 2, '
        f'"focus_key": "{focused.parameters["focus_key"]}"}}\n',
        encoding="utf-8",
    )
    profile_after = scan_project_profile(dataset)
    plan_after = plan_assistant_tasks(profile_after, goal=goal)
    focused_after = next(task for task in plan_after.tasks if task.key == "cfdna_browser_track_focused_followup")

    assert not focused_after.ready
    assert plan_after.recommended_task_key != "cfdna_browser_track_focused_followup"


def test_agent_does_not_recommend_completed_browser_track_workflow(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    raw_dir = dataset / "analysis" / "cfdna_raw" / "assistant_001"
    visual_dir = dataset / "visualisation" / "cfdna_raw" / "assistant_001"
    visual_tracks = visual_dir / "browser_tracks"
    followup_dir = dataset / "analysis" / "cfdna_raw_followup" / "assistant_002"
    method_dir = dataset / "analysis" / "method_advisor" / "assistant_001"
    review_dir = dataset / "assistant" / "reviews"
    for path in (raw_dir, visual_tracks, followup_dir, method_dir, review_dir):
        path.mkdir(parents=True)

    goal = "Plan a concrete follow-up focused on chrX variability and the strongest browser-track similarity."
    focus_key = _browser_track_focus_key(goal)

    (visual_tracks / "cfdna_raw_browser_tracks__bigbed_track_summary.csv").write_text(
        "file_name,n_intervals_counted,total_interval_bp\nA.bb,100,1000\nB.bb,200,2000\n",
        encoding="utf-8",
    )
    (visual_tracks / "cfdna_raw_browser_tracks__bigbed_chromosome_summary.csv").write_text(
        "file_name,chromosome,chrom_size,n_intervals,total_interval_bp\n"
        "A.bb,chrX,1000,50,500\nB.bb,chrX,1000,100,1000\n",
        encoding="utf-8",
    )

    (raw_dir / "cfdna_raw_signal_analysis_summary.json").write_text(
        '{"task": "cfdna_raw_signal_analysis"}\n',
        encoding="utf-8",
    )
    (visual_dir / "cfdna_raw_signal_summary.json").write_text(
        '{"task": "cfdna_raw_signal_visualization"}\n',
        encoding="utf-8",
    )
    (followup_dir / "cfdna_browser_track_comparison_summary.json").write_text(
        '{"task": "cfdna_browser_track_comparison", "track_count": 2, '
        f'"focus_key": "{focus_key}"}}\n',
        encoding="utf-8",
    )
    (followup_dir / "cfdna_browser_track_comparison_report.md").write_text(
        "# cfDNA Browser-Track Follow-up Report\n",
        encoding="utf-8",
    )
    (method_dir / "liquid_biopsy_method_advice.json").write_text('{"top_methods": []}\n', encoding="utf-8")
    (review_dir / "assistant_review_20260707.json").write_text('{"top_findings": ["current"]}\n', encoding="utf-8")

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal=goal)

    assert plan.recommended_task_key is None
    completed = {step.task_key: step for step in plan.workflow_steps}
    for task_key in (
        "cfdna_raw_signal_analysis",
        "cfdna_raw_signal_visualization",
        "cfdna_browser_track_comparison",
        "cfdna_browser_track_focused_followup",
    ):
        assert completed[task_key].status == "complete"
        assert completed[task_key].ready is False


def test_agent_reviews_latest_followup_when_existing_review_is_stale(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    suppl = dataset / "suppl"
    raw_dir = dataset / "analysis" / "cfdna_raw" / "assistant_001"
    visual_dir = dataset / "visualisation" / "cfdna_raw" / "assistant_001"
    followup_dir = dataset / "analysis" / "cfdna_raw_followup" / "assistant_002"
    method_dir = dataset / "analysis" / "method_advisor" / "assistant_001"
    review_dir = dataset / "assistant" / "reviews"
    for path in (suppl, raw_dir, visual_dir, followup_dir, method_dir, review_dir):
        path.mkdir(parents=True)

    (suppl / "GSE71378_A.bb").write_bytes(b"bb")
    (raw_dir / "cfdna_raw_signal_analysis_summary.json").write_text(
        '{"task": "cfdna_raw_signal_analysis"}\n',
        encoding="utf-8",
    )
    (visual_dir / "cfdna_raw_signal_summary.json").write_text(
        '{"task": "cfdna_raw_signal_visualization"}\n',
        encoding="utf-8",
    )
    (method_dir / "liquid_biopsy_method_advice.json").write_text(
        '{"top_methods": []}\n',
        encoding="utf-8",
    )
    stale_review = review_dir / "assistant_review_20260101.json"
    stale_review.write_text('{"top_findings": ["old review"]}\n', encoding="utf-8")
    followup_summary = followup_dir / "cfdna_browser_track_comparison_summary.json"
    followup_summary.write_text(
        '{"task": "cfdna_browser_track_comparison", "track_count": 1}\n',
        encoding="utf-8",
    )
    followup_report = followup_dir / "cfdna_browser_track_comparison_report.md"
    followup_report.write_text("# cfDNA Browser-Track Follow-up Report\n", encoding="utf-8")

    os.utime(stale_review, (100, 100))
    os.utime(followup_summary, (200, 200))
    os.utime(followup_report, (200, 200))

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="continue from the latest results")

    assert plan.recommended_task_key == "review_results"
    assert any(task.key == "review_results" and task.ready for task in plan.tasks)
    review_steps = [step for step in plan.workflow_steps if step.task_key == "review_results"]
    assert review_steps
    assert review_steps[0].status in {"next", "ready"}


def test_agent_generates_result_driven_browser_track_followup_after_generic_comparison(
    monkeypatch, tmp_path: Path
) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    raw_dir = dataset / "analysis" / "cfdna_raw" / "assistant_001"
    visual_dir = dataset / "visualisation" / "cfdna_raw" / "assistant_001"
    visual_tracks = visual_dir / "browser_tracks"
    followup_dir = dataset / "analysis" / "cfdna_raw_followup" / "assistant_001"
    for path in (raw_dir, visual_dir, visual_tracks, followup_dir, dataset / "suppl"):
        path.mkdir(parents=True)

    (dataset / "suppl" / "GSE71378_A.bb").write_bytes(b"bb")
    (raw_dir / "cfdna_raw_signal_analysis_summary.json").write_text(
        '{"task": "cfdna_raw_signal_analysis"}\n',
        encoding="utf-8",
    )
    (visual_dir / "cfdna_raw_signal_summary.json").write_text(
        '{"task": "cfdna_raw_signal_visualization"}\n',
        encoding="utf-8",
    )
    (visual_tracks / "cfdna_raw_browser_tracks__bigbed_track_summary.csv").write_text(
        "file_name,n_intervals_counted,total_interval_bp\nA.bb,100,1000\nB.bb,200,2000\n",
        encoding="utf-8",
    )
    (visual_tracks / "cfdna_raw_browser_tracks__bigbed_chromosome_summary.csv").write_text(
        "file_name,chromosome,chrom_size,n_intervals,total_interval_bp\n"
        "A.bb,chrX,1000,50,500\nB.bb,chrX,1000,100,1000\n",
        encoding="utf-8",
    )
    (followup_dir / "cfdna_browser_track_comparison_summary.json").write_text(
        '{"task": "cfdna_browser_track_comparison", "track_count": 2, '
        '"most_variable_chromosome": "chrX", '
        '"highest_similarity_pair": ["A", "B", 0.99], '
        '"top_track_by_covered_bp": "B"}\n',
        encoding="utf-8",
    )
    (followup_dir / "cfdna_browser_track_comparison_report.md").write_text(
        "# cfDNA Browser-Track Follow-up Report\n",
        encoding="utf-8",
    )

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="continue from the latest results")
    focused = next(task for task in plan.tasks if task.key == "cfdna_browser_track_focused_followup")

    assert plan.recommended_task_key == "cfdna_browser_track_focused_followup"
    assert focused.ready
    assert "chrX" in str(focused.parameters["focus"])
    assert "A vs B" in str(focused.parameters["focus"])


def test_final_markdown_report_request_routes_to_review_not_method_advisor(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    raw_dir = dataset / "analysis" / "cfdna_raw" / "assistant_001"
    visual_dir = dataset / "visualisation" / "cfdna_raw" / "assistant_001"
    followup_dir = dataset / "analysis" / "cfdna_raw_followup" / "assistant_001"
    raw_dir.mkdir(parents=True)
    visual_dir.mkdir(parents=True)
    followup_dir.mkdir(parents=True)
    (dataset / "suppl").mkdir(parents=True)
    (dataset / "suppl" / "GSE71378_A.bb").write_bytes(b"bb")
    (raw_dir / "cfdna_raw_signal_analysis_summary.json").write_text(
        '{"task": "cfdna_raw_signal_analysis"}\n',
        encoding="utf-8",
    )
    (visual_dir / "cfdna_raw_signal_summary.json").write_text(
        '{"task": "cfdna_raw_signal_visualization"}\n',
        encoding="utf-8",
    )
    (followup_dir / "cfdna_browser_track_comparison_summary.json").write_text(
        '{"task": "cfdna_browser_track_comparison", "track_count": 2}\n',
        encoding="utf-8",
    )
    (followup_dir / "cfdna_browser_track_comparison_report.md").write_text(
        "# cfDNA Browser-Track Follow-up Report\n\n"
        "| track_id | total_interval_bp |\n"
        "| --- | ---: |\n"
        "| A | 1000 |\n\n"
        "![Track metrics](cfdna_browser_track_comparison__track_metrics.png)\n",
        encoding="utf-8",
    )

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(
        profile,
        goal="Write the integrated final markdown report with the browser-track figures, tables, and conclusions.",
    )

    assert plan.recommended_task_key == "review_results"
    assert plan.recommended_task_key != "liquid_biopsy_method_advisor"

def test_bigwig_coverage_uses_declared_coordinates_and_distinguishes_zero_from_absence(tmp_path, monkeypatch):
    pybigwig = pytest.importorskip("pyBigWig")
    from liquidbiopsy_agent.analysis.cfdna_raw_signal_analysis import analyze_browser_track_inputs
    from liquidbiopsy_agent.agent.privacy import summarize_table
    from liquidbiopsy_agent.visualization.cfdna_raw_signal_suite import _sample_bin_matrix_from_coverage_input

    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    folder = tmp_path / "inputs"
    folder.mkdir()
    for name, zero_only in (("private-donor-X", False), ("private-donor-Y", True)):
        with pybigwig.open(str(folder / (name + ".bw")), "w") as track:
            track.addHeader([("chr1", 250010), ("private-contig", 90)], maxZooms=0)
            if zero_only:
                track.addEntries(["chr1"], [0], ends=[2], values=[0.0])
            else:
                track.addEntries(["chr1", "chr1", "chr1"], [2, 249990, 250007], ends=[5, 250004, 250010],
                                 values=[-1.0, 0.0, 2.5])
    summary = analyze_browser_track_inputs(browser_track_inputs=[folder], output_dir=tmp_path / "qc")
    output = Path(summary["bigwig_coverage_csv"])
    frame = pd.read_csv(output).set_index("file_name")
    assert frame.declared_span_bp.tolist() == [250100, 250100]
    assert frame.declared_contigs.tolist() == [2, 2]
    assert frame.stored_bp.tolist() == [20, 2]
    assert frame.unstored_bp.tolist() == [250080, 250098]
    assert frame.explicit_zero_bp.tolist() == [14, 2]
    assert frame.finite_nonzero_bp.tolist() == [6, 0]
    assert frame.stored_nonfinite_bp.tolist() == [0, 0]
    assert frame.stored_fraction.tolist() == pytest.approx([20/250100, 2/250100])
    # The existing signal interpolation uses recorded widths, not physical gaps.
    matrix, _ = _sample_bin_matrix_from_coverage_input(folder, input_format="bigwig", max_samples=2, target_bins=5)
    assert matrix.loc["private-donor-X"].tolist() == pytest.approx([-1.0, -0.5882352941, 0.0, 1.4705882353, 2.5])
    safe = summarize_table(output)
    wire = json.dumps(safe)
    assert all(private not in wire for private in ("private-donor", "private-contig", str(folder)))
    assert not safe["records_disclosed"]
    assert any(metric.get("mean") == 250100 for metric in safe["metrics"])
    unrelated = tmp_path / "unrelated.csv"
    unrelated.write_bytes(output.read_bytes())
    assert not summarize_table(unrelated)["metrics"]


def test_empty_bigwig_is_distinct_from_unreadable_track(tmp_path, monkeypatch):
    pybigwig = pytest.importorskip("pyBigWig")
    from liquidbiopsy_agent.analysis.cfdna_raw_signal_analysis import analyze_browser_track_inputs

    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    folder = tmp_path / "source"
    folder.mkdir()
    with pybigwig.open(str(folder / "empty.bw"), "w") as track:
        track.addHeader([("chr1", 12)], maxZooms=0)
    (folder / "broken.bw").write_bytes(b"invalid file")
    result = analyze_browser_track_inputs(browser_track_inputs=[folder], output_dir=tmp_path / "results")
    frame = pd.read_csv(result["bigwig_coverage_csv"]).set_index("file_name")
    assert frame.loc["empty.bw", ["declared_span_bp", "stored_bp", "unstored_bp"]].tolist() == [12, 0, 12]
    assert frame.loc["broken.bw", "coverage_status"] == "unavailable"
    assert pd.isna(frame.loc["broken.bw", "stored_bp"])
    assert len(result["warnings"]) == 1

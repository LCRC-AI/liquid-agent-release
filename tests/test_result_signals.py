from __future__ import annotations

import json
from pathlib import Path

from liquidbiopsy_agent.agent.assistant import (
    AssistantTask,
    ProjectProfile,
    ResultPlanningInsights,
    _collect_result_planning_insights,
    _result_signal_followup_task_key,
    plan_assistant_tasks,
    scan_project_profile,
)
from liquidbiopsy_agent.agent.feature_book import build_analysis_concept_novelty_key, build_analysis_concepts_from_results
from liquidbiopsy_agent.agent.ledger import PlanLedger
from liquidbiopsy_agent.agent.result_evaluator import evaluate_project_results
from liquidbiopsy_agent.agent.result_signals import extract_result_signals


def _write_methylation_case(dataset: Path) -> None:
    dataset.mkdir(parents=True, exist_ok=True)
    (dataset / "GSE000000_DNA-Met_CPM_matrix_promoter.tsv").write_text(
        "\n".join(
            [
                "feature\tS01\tS02\tS03\tS04",
                "cg0001\t0.20\t0.25\t0.70\t0.75",
                "cg0002\t0.30\t0.35\t0.60\t0.65",
                "cg0003\t0.50\t0.55\t0.50\t0.52",
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def _write_analysis_outputs(dataset: Path) -> Path:
    out_dir = dataset / "analysis" / "cfdna" / "content_signal_test"
    out_dir.mkdir(parents=True, exist_ok=True)
    effects_csv = out_dir / "cfdna_methylation_proxy__top_feature_effects.csv"
    effects_csv.write_text(
        "feature,effect_size,signed_effect\ncg0001,0.55,0.55\ncg0002,0.30,-0.30\n",
        encoding="utf-8",
    )
    grouped_csv = out_dir / "cfdna_methylation_proxy__grouped_summary.csv"
    grouped_csv.write_text(
        "label,mean_feature_sum,sample_count\nHER2+,1.30,2\nHER2-,0.55,2\n",
        encoding="utf-8",
    )
    sample_csv = out_dir / "cfdna_methylation_proxy__sample_summary.csv"
    sample_csv.write_text(
        "sample_id,feature_sum,feature_sum_outlier_score,is_feature_sum_outlier\n"
        "S01,0.50,0.2,false\nS99,5.00,3.8,true\n",
        encoding="utf-8",
    )
    summary_path = out_dir / "cfdna_analysis_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "modules": {
                    "methylation_proxy": {
                        "samples": 4,
                        "features": 3,
                        "labels_provided": True,
                        "sample_summary_csv": str(sample_csv),
                        "grouped_summary_csv": str(grouped_csv),
                        "top_feature_effects_csv": str(effects_csv),
                        "outlier_samples": ["S99"],
                    }
                },
                "warnings": [],
            }
        ),
        encoding="utf-8",
    )
    return summary_path


def test_extract_result_signals_reads_effect_grouped_and_outlier_tables(tmp_path: Path) -> None:
    dataset = tmp_path / "methylation_case"
    _write_methylation_case(dataset)
    summary_path = _write_analysis_outputs(dataset)
    payload = json.loads(summary_path.read_text(encoding="utf-8"))

    signals = extract_result_signals(dataset_root=dataset, summary_payloads=[(summary_path, payload)])
    kinds = {signal["kind"] for signal in signals}
    modalities = {signal["modality"] for signal in signals}

    assert "label_effect_ranking" in kinds
    assert "label_group_summary" in kinds
    assert "sample_outliers" in kinds
    assert "metadata_labels_used" in kinds
    assert "methylation" in modalities
    assert any("cg0001" in signal["evidence"] for signal in signals)
    assert any("S99" in signal["evidence"] for signal in signals)


def test_extract_result_signals_reads_bigbed_browser_track_tables(tmp_path: Path) -> None:
    dataset = tmp_path / "browser_track_case"
    out_dir = dataset / "visualisation" / "cfdna_raw" / "assistant_demo" / "browser_tracks"
    out_dir.mkdir(parents=True)
    track_summary = out_dir / "cfdna_raw_browser_tracks__bigbed_track_summary.csv"
    track_summary.write_text(
        "\n".join(
            [
                "file_name,n_intervals_counted,total_interval_bp,mean_interval_bp",
                "S01.bb,100,3500,35.0",
                "S02.bb,120,4800,40.0",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    chrom_summary = out_dir / "cfdna_raw_browser_tracks__bigbed_chromosome_summary.csv"
    chrom_summary.write_text(
        "\n".join(
            [
                "file_name,chromosome,n_intervals,total_interval_bp",
                "S01.bb,chr1,40,1400",
                "S01.bb,chr2,60,2100",
                "S02.bb,chr1,50,2000",
                "S02.bb,chr2,70,2800",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    density = out_dir / "cfdna_raw_browser_tracks__bigbed_representative_density.csv"
    density.write_text(
        "\n".join(
            [
                "file_name,chromosome,bin_index,intervals_per_mb",
                "S01.bb,chr2,0,4.2",
                "S02.bb,chr2,0,7.8",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    signals = extract_result_signals(dataset_root=dataset, artifacts=[track_summary, chrom_summary, density])
    kinds = {signal["kind"] for signal in signals}

    assert "browser_track_distribution" in kinds
    assert "chromosome_interval_distribution" in kinds
    assert "representative_density_profile" in kinds
    assert all(signal["modality"] == "browser_track" for signal in signals)
    assert any("220" in signal["evidence"] for signal in signals)


def test_evaluator_treats_browser_tracks_as_raw_signal_inputs(tmp_path: Path) -> None:
    dataset = tmp_path / "browser_track_input_case"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    (suppl / "sample.bb").write_bytes(b"fake-bigbed-placeholder")

    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(profile)

    assert profile.browser_track_inputs
    assert evaluation["scientific_signal"] == "input_ready_no_outputs"
    raw_contract = next(
        item for item in evaluation["minimum_output_contract"] if item["data_situation"] == "raw or near-raw signal"
    )
    assert raw_contract["satisfied"] is False
    assert "cfdna_raw_signal_analysis" in raw_contract["recommended_task_keys"]
    assert any("run raw-signal numeric analysis" in item for item in evaluation["recommended_followups"])


def test_evaluator_and_planner_use_content_derived_result_signals(tmp_path: Path) -> None:
    dataset = tmp_path / "methylation_case"
    _write_methylation_case(dataset)
    _write_analysis_outputs(dataset)

    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(profile, executed_runs=[{"task_key": "cfdna_analysis"}], failed_runs=[])
    assert evaluation["artifact_counts"]["result_signals"] >= 3
    assert evaluation["artifact_counts"]["analysis_concepts"] >= 3
    assert evaluation["artifact_counts"]["pending_analysis_concepts"] >= 1
    assert (
        evaluation["artifact_counts"]["pending_analysis_concepts"]
        + evaluation["artifact_counts"]["actioned_analysis_concepts"]
        == evaluation["artifact_counts"]["analysis_concepts"]
    )
    assert any(signal["kind"] == "label_effect_ranking" for signal in evaluation["result_signals"])
    assert any(concept["modality"] == "methylation" for concept in evaluation["analysis_concepts"])
    pending_keys = {
        item["novelty_key"]
        for item in evaluation["pending_analysis_concepts"]
        if item.get("novelty_key")
    }
    actioned_keys = {
        item["novelty_key"]
        for item in evaluation["actioned_analysis_concepts"]
        if item.get("novelty_key")
    }
    assert pending_keys.isdisjoint(actioned_keys)
    assert any("methylation" in concept["question"].lower() for concept in evaluation["analysis_concepts"])
    assert all(concept.get("novelty_key") for concept in evaluation["analysis_concepts"])
    assert all(concept.get("priority") in {"high", "medium", "low"} for concept in evaluation["analysis_concepts"])
    assert all(concept.get("lifecycle_stage") == "generated" for concept in evaluation["analysis_concepts"])
    assert all(concept.get("refinement_status") == "ready_for_planner" for concept in evaluation["analysis_concepts"])
    assert all(concept.get("required_outputs") for concept in evaluation["analysis_concepts"])
    assert all(concept.get("lifecycle_stage") == "pending_execution" for concept in evaluation["pending_analysis_concepts"])
    assert all(concept.get("execution_status") == "awaiting_ready_task" for concept in evaluation["pending_analysis_concepts"])
    priority_scores = [concept["priority_score"] for concept in evaluation["analysis_concepts"]]
    assert priority_scores == sorted(priority_scores, reverse=True)
    assert any("Content-derived result signals" in finding for finding in evaluation["main_findings"])
    assert any("Result-driven analysis concepts" in finding for finding in evaluation["main_findings"])
    assert evaluation["recommended_followups"]

    PlanLedger(dataset).write_evaluation(evaluation)
    refreshed = scan_project_profile(dataset)
    plan = plan_assistant_tasks(refreshed, goal="Continue from the latest methylation results.")

    assert any("Result-content signals considered" in note for note in plan.notes)
    assert any("Result-driven analysis concepts considered" in note for note in plan.notes)
    assert plan.recommended_task_key in {"cfdna_visualization", "review_results", None}


def test_evaluator_records_actioned_result_driven_concepts(tmp_path: Path) -> None:
    dataset = tmp_path / "methylation_case"
    _write_methylation_case(dataset)
    _write_analysis_outputs(dataset)
    visual_dir = dataset / "visualisation" / "cfdna" / "content_signal_test"
    visual_dir.mkdir(parents=True)
    (visual_dir / "cfdna_visualisation_summary.json").write_text(
        json.dumps({"modules": {"methylation_proxy": {"figures": ["methylation_heatmap.png"]}}}),
        encoding="utf-8",
    )
    (visual_dir / "methylation_heatmap.png").write_bytes(b"fake-png")

    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(
        profile,
        executed_runs=[
            {
                "task_key": "cfdna_visualization",
                "status": "completed",
                "verification": {
                    "status": "pass",
                    "actual_outputs": [str(visual_dir / "methylation_heatmap.png")],
                    "missing_output_kinds": [],
                    "warnings": [],
                },
            }
        ],
        failed_runs=[],
    )

    assert evaluation["artifact_counts"]["actioned_analysis_concepts"] >= 1
    assert evaluation["artifact_counts"]["pending_analysis_concepts"] < evaluation["artifact_counts"]["analysis_concepts"]
    assert evaluation["actioned_analysis_concepts"]
    actioned_keys = {
        item["novelty_key"]
        for item in evaluation["actioned_analysis_concepts"]
        if item.get("novelty_key")
    }
    pending_keys = {
        item["novelty_key"]
        for item in evaluation["pending_analysis_concepts"]
        if item.get("novelty_key")
    }
    assert actioned_keys.isdisjoint(pending_keys)
    assert any(
        "cfdna_visualization" in item["actioned_by_task_keys"]
        for item in evaluation["actioned_analysis_concepts"]
    )
    assert all(item["lifecycle_stage"] == "actioned" for item in evaluation["actioned_analysis_concepts"])
    assert all(item["execution_status"] == "task_completed" for item in evaluation["actioned_analysis_concepts"])
    assert any(item["verification_status"] == "verified" for item in evaluation["actioned_analysis_concepts"])
    assert any(item["actual_outputs"] for item in evaluation["actioned_analysis_concepts"])
    assert any("Result-driven analysis concepts actioned" in item for item in evaluation["main_findings"])
    assert any(item.startswith("concept:") for item in evaluation["do_not_repeat"])


def test_evaluator_recovers_actioned_concepts_from_persisted_run_ledger(tmp_path: Path) -> None:
    dataset = tmp_path / "methylation_restart_case"
    _write_methylation_case(dataset)
    _write_analysis_outputs(dataset)
    visual_dir = dataset / "visualisation" / "cfdna" / "content_signal_test"
    visual_dir.mkdir(parents=True)
    visual_summary = visual_dir / "cfdna_visualisation_summary.json"
    visual_png = visual_dir / "methylation_heatmap.png"
    visual_summary.write_text(
        json.dumps({"modules": {"methylation_proxy": {"figures": [str(visual_png)]}}}),
        encoding="utf-8",
    )
    visual_png.write_bytes(b"fake-png")

    profile = scan_project_profile(dataset)
    ledger = PlanLedger(dataset)
    ledger.write_run(
        plan_id="plan_001",
        task_key="cfdna_visualization",
        title="Visualize cfDNA Outputs",
        status="completed",
        summary={"summary_json": str(visual_summary), "figures": [str(visual_png)]},
        generated_files=[str(visual_summary), str(visual_png)],
        verification={
            "status": "pass",
            "actual_outputs": [str(visual_summary), str(visual_png)],
            "missing_output_kinds": [],
            "warnings": [],
        },
        round_index=2,
    )

    restarted_evaluation = evaluate_project_results(profile)
    ledger.write_evaluation(restarted_evaluation)
    restarted_profile = scan_project_profile(dataset)
    insights = _collect_result_planning_insights(restarted_profile)

    assert restarted_evaluation["actioned_analysis_concepts"]
    assert any(
        "cfdna_visualization" in item["actioned_by_task_keys"]
        for item in restarted_evaluation["actioned_analysis_concepts"]
    )
    assert any(item["verification_status"] == "verified" for item in restarted_evaluation["actioned_analysis_concepts"])
    actioned_keys = {
        item["novelty_key"]
        for item in restarted_evaluation["actioned_analysis_concepts"]
        if item.get("novelty_key")
    }
    pending_keys = {
        item["novelty_key"]
        for item in restarted_evaluation["pending_analysis_concepts"]
        if item.get("novelty_key")
    }
    insight_pending_keys = {
        item["novelty_key"]
        for item in insights.analysis_concepts
        if item.get("novelty_key")
    }
    assert actioned_keys
    assert actioned_keys.isdisjoint(pending_keys)
    assert actioned_keys.isdisjoint(insight_pending_keys)


def test_failed_concept_tasks_mark_concepts_blocked_not_pending(tmp_path: Path) -> None:
    dataset = tmp_path / "methylation_blocked_case"
    _write_methylation_case(dataset)
    _write_analysis_outputs(dataset)

    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(
        profile,
        executed_runs=[],
        failed_runs=[
            {"task_key": "cfdna_visualization", "status": "failed", "message": "plot backend failed"},
            {"task_key": "cfdna_analysis", "status": "failed", "message": "table parser failed"},
            {"task_key": "liquid_biopsy_method_advisor", "status": "failed", "message": "registry unavailable"},
            {"task_key": "review_results", "status": "failed", "message": "review writer failed"},
        ],
    )

    assert evaluation["artifact_counts"]["blocked_analysis_concepts"] >= 1
    assert (
        evaluation["artifact_counts"]["pending_analysis_concepts"]
        + evaluation["artifact_counts"]["actioned_analysis_concepts"]
        + evaluation["artifact_counts"]["blocked_analysis_concepts"]
        == evaluation["artifact_counts"]["analysis_concepts"]
    )
    assert evaluation["blocked_analysis_concepts"]
    assert all(item["lifecycle_stage"] == "blocked" for item in evaluation["blocked_analysis_concepts"])
    assert all(
        item["execution_status"] == "blocked_by_failed_or_incomplete_tasks"
        for item in evaluation["blocked_analysis_concepts"]
    )
    assert all(item["blocked_task_keys"] for item in evaluation["blocked_analysis_concepts"])
    blocked_keys = {
        item["novelty_key"]
        for item in evaluation["blocked_analysis_concepts"]
        if item.get("novelty_key")
    }
    pending_keys = {
        item["novelty_key"]
        for item in evaluation["pending_analysis_concepts"]
        if item.get("novelty_key")
    }
    assert blocked_keys.isdisjoint(pending_keys)
    assert any("blocked by failed or incomplete tasks" in item for item in evaluation["main_findings"])
    assert any("resolve blocker for result-driven concept" in item for item in evaluation["recommended_followups"])
    assert any(item.startswith("blocked_concept:") for item in evaluation["do_not_repeat"])


def test_content_signal_can_drive_followup_after_review_outputs_exist(tmp_path: Path) -> None:
    dataset = tmp_path / "methylation_case"
    _write_methylation_case(dataset)
    _write_analysis_outputs(dataset)
    visual_dir = dataset / "visualisation" / "cfdna" / "content_signal_test"
    visual_dir.mkdir(parents=True)
    (visual_dir / "cfdna_visualisation_summary.json").write_text(
        json.dumps({"modules": {"methylation_proxy": {"figures": ["methylation_heatmap.png"]}}}),
        encoding="utf-8",
    )
    (visual_dir / "methylation_heatmap.png").write_bytes(b"fake-png")
    review_dir = dataset / "assistant" / "reviews"
    review_dir.mkdir(parents=True)
    (review_dir / "assistant_review_test.json").write_text(
        json.dumps({"summary": "Existing review already consolidated the first-pass outputs."}),
        encoding="utf-8",
    )

    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(profile, executed_runs=[{"task_key": "cfdna_analysis"}], failed_runs=[])
    PlanLedger(dataset).write_evaluation(evaluation)

    refreshed = scan_project_profile(dataset)
    plan = plan_assistant_tasks(refreshed, goal="Continue from the latest result signals.")
    method_task = next(task for task in plan.tasks if task.key == "liquid_biopsy_method_advisor")

    assert plan.recommended_task_key == "liquid_biopsy_method_advisor"
    assert "methylation" in method_task.parameters["query"].lower()
    assert "grouped effects" in method_task.parameters["query"].lower()
    assert any("Signal-aware query" in note for note in method_task.notes)
    assert any("Result-content signals considered" in note for note in plan.notes)
    assert any("Result-driven analysis concepts considered" in note for note in plan.notes)

    review_plan = plan_assistant_tasks(refreshed, goal="Review the existing results.")
    assert review_plan.recommended_task_key == "review_results"


def test_analysis_concept_only_can_drive_followup_after_review_outputs_exist(tmp_path: Path) -> None:
    dataset = tmp_path / "methylation_case"
    _write_methylation_case(dataset)
    _write_analysis_outputs(dataset)
    visual_dir = dataset / "visualisation" / "cfdna" / "content_signal_test"
    visual_dir.mkdir(parents=True)
    (visual_dir / "cfdna_visualisation_summary.json").write_text(
        json.dumps({"modules": {"methylation_proxy": {"figures": ["methylation_heatmap.png"]}}}),
        encoding="utf-8",
    )
    (visual_dir / "methylation_heatmap.png").write_bytes(b"fake-png")
    review_dir = dataset / "assistant" / "reviews"
    review_dir.mkdir(parents=True)
    (review_dir / "assistant_review_test.json").write_text(
        json.dumps({"summary": "Existing review already consolidated the first-pass outputs."}),
        encoding="utf-8",
    )

    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(profile, executed_runs=[{"task_key": "cfdna_analysis"}], failed_runs=[])
    assert evaluation["analysis_concepts"]
    evaluation["result_signals"] = []
    evaluation["artifact_counts"]["result_signals"] = 0
    PlanLedger(dataset).write_evaluation(evaluation)

    refreshed = scan_project_profile(dataset)
    plan = plan_assistant_tasks(refreshed, goal="Continue from the latest result-driven concept.")
    method_task = next(task for task in plan.tasks if task.key == "liquid_biopsy_method_advisor")

    assert plan.recommended_task_key == "liquid_biopsy_method_advisor"
    assert "methylation" in method_task.parameters["query"].lower()
    assert any("Result-driven analysis concepts considered" in note for note in plan.notes)
    assert any("result-driven analysis concepts" in note.lower() for note in plan.notes)


def test_analysis_concepts_are_stable_prioritized_and_deduplicated() -> None:
    duplicate_signal = {
        "signal_id": "methyl_effect_a",
        "kind": "label_effect_ranking",
        "modality": "methylation",
        "severity": "follow_up",
        "source_path": "/tmp/run_a/top_feature_effects.csv",
        "evidence": "Top CpG cg0001 separates the groups.",
        "recommended_task_keys": ["cfdna_visualization", "liquid_biopsy_method_advisor"],
    }
    signals = [
        duplicate_signal,
        {**duplicate_signal, "evidence": "Duplicate parser view of the same file."},
        {
            "signal_id": "methyl_labels_a",
            "kind": "metadata_labels_used",
            "modality": "methylation",
            "severity": "info",
            "source_path": "/tmp/run_a/cfdna_analysis_summary.json",
            "evidence": "Labels were used.",
            "recommended_task_keys": ["liquid_biopsy_method_advisor"],
        },
    ]
    concepts = build_analysis_concepts_from_results(result_signals=signals, feature_contracts=[])

    assert len(concepts) == 2
    assert concepts[0]["novelty_key"] == build_analysis_concept_novelty_key(duplicate_signal)
    assert concepts[0]["kind"] == "label_effect_ranking"
    assert concepts[0]["priority"] == "high"
    assert concepts[0]["priority_score"] > concepts[1]["priority_score"]
    assert concepts[0]["novelty_key"] == concepts[0]["concept_id"]
    assert concepts[0]["reason_to_act"]
    assert concepts[0]["lifecycle_stage"] == "generated"
    assert concepts[0]["refinement_status"] == "ready_for_planner"
    assert concepts[0]["execution_status"] == "not_started"
    assert concepts[0]["refined_task_sequence"] == concepts[0]["recommended_task_keys"]


def test_result_followup_routing_prefers_high_priority_concepts_over_parse_order(tmp_path: Path) -> None:
    dataset = tmp_path / "routing_case"
    dataset.mkdir()
    profile = ProjectProfile(input_path=str(dataset), dataset_root=str(dataset), dataset_name="routing_case")
    tasks = [
        AssistantTask(
            key="cfdna_visualization",
            title="Visualize",
            rationale="",
            command_preview="",
            programmatic_api="",
            ready=True,
        ),
        AssistantTask(
            key="cfdna_raw_signal_analysis",
            title="Raw Analysis",
            rationale="",
            command_preview="",
            programmatic_api="",
            ready=True,
        ),
    ]
    insights = ResultPlanningInsights(
        available=True,
        result_signals=[
            {
                "kind": "metadata_labels_used",
                "severity": "info",
                "recommended_task_keys": ["cfdna_visualization"],
            }
        ],
        analysis_concepts=[
            {
                "kind": "label_effect_ranking",
                "priority_score": 86,
                "recommended_task_keys": ["cfdna_raw_signal_analysis"],
            }
        ],
    )

    assert (
        _result_signal_followup_task_key(profile, tasks, intents=[], result_insights=insights)
        == "cfdna_raw_signal_analysis"
    )

    completed_profile = ProjectProfile(
        input_path=str(dataset),
        dataset_root=str(dataset),
        dataset_name="routing_case",
        cfdna_raw_signal_analysis_summary_files=[str(dataset / "analysis" / "cfdna_raw" / "summary.json")],
    )
    assert (
        _result_signal_followup_task_key(completed_profile, tasks, intents=[], result_insights=insights)
        == "cfdna_visualization"
    )


def test_result_followup_routing_skips_already_actioned_concepts(tmp_path: Path) -> None:
    dataset = tmp_path / "routing_case"
    dataset.mkdir()
    profile = ProjectProfile(input_path=str(dataset), dataset_root=str(dataset), dataset_name="routing_case")
    tasks = [
        AssistantTask(
            key="cfdna_visualization",
            title="Visualize",
            rationale="",
            command_preview="",
            programmatic_api="",
            ready=True,
        ),
        AssistantTask(
            key="cfdna_raw_signal_analysis",
            title="Raw Analysis",
            rationale="",
            command_preview="",
            programmatic_api="",
            ready=True,
        ),
    ]
    insights = ResultPlanningInsights(
        available=True,
        result_signals=[
            {
                "kind": "metadata_labels_used",
                "severity": "info",
                "recommended_task_keys": ["cfdna_visualization"],
            }
        ],
        analysis_concepts=[
            {
                "concept_id": "methylation_label_effect_top_feature_effects_csv",
                "novelty_key": "methylation_label_effect_top_feature_effects_csv",
                "kind": "label_effect_ranking",
                "priority_score": 90,
                "recommended_task_keys": ["cfdna_raw_signal_analysis"],
            }
        ],
        actioned_analysis_concepts=[
            {
                "concept_id": "methylation_label_effect_top_feature_effects_csv",
                "novelty_key": "methylation_label_effect_top_feature_effects_csv",
                "actioned_by_task_keys": ["cfdna_raw_signal_analysis"],
            }
        ],
    )

    assert (
        _result_signal_followup_task_key(profile, tasks, intents=[], result_insights=insights)
        == "cfdna_visualization"
    )


def test_result_followup_routing_skips_signals_for_already_actioned_concepts(tmp_path: Path) -> None:
    dataset = tmp_path / "routing_case"
    dataset.mkdir()
    profile = ProjectProfile(input_path=str(dataset), dataset_root=str(dataset), dataset_name="routing_case")
    tasks = [
        AssistantTask(
            key="cfdna_visualization",
            title="Visualize",
            rationale="",
            command_preview="",
            programmatic_api="",
            ready=True,
        )
    ]
    insights = ResultPlanningInsights(
        available=True,
        result_signals=[
            {
                "signal_id": "methyl_effect_a",
                "kind": "label_effect_ranking",
                "modality": "methylation",
                "severity": "follow_up",
                "source_path": "/tmp/run_a/top_feature_effects.csv",
                "recommended_task_keys": ["cfdna_visualization"],
            }
        ],
        actioned_analysis_concepts=[
            {
                "concept_id": "methylation_label_effect_ranking_top_feature_effects_csv",
                "novelty_key": "methylation_label_effect_ranking_top_feature_effects_csv",
                "actioned_by_task_keys": ["cfdna_visualization"],
            }
        ],
    )

    assert _result_signal_followup_task_key(profile, tasks, intents=[], result_insights=insights) is None


def test_result_followup_routing_skips_signals_for_blocked_concepts(tmp_path: Path) -> None:
    dataset = tmp_path / "routing_case"
    dataset.mkdir()
    profile = ProjectProfile(input_path=str(dataset), dataset_root=str(dataset), dataset_name="routing_case")
    tasks = [
        AssistantTask(
            key="cfdna_visualization",
            title="Visualize",
            rationale="",
            command_preview="",
            programmatic_api="",
            ready=True,
        )
    ]
    insights = ResultPlanningInsights(
        available=True,
        result_signals=[
            {
                "signal_id": "methyl_effect_a",
                "kind": "label_effect_ranking",
                "modality": "methylation",
                "severity": "follow_up",
                "source_path": "/tmp/run_a/top_feature_effects.csv",
                "recommended_task_keys": ["cfdna_visualization"],
            }
        ],
        blocked_analysis_concepts=[
            {
                "concept_id": "methylation_label_effect_ranking_top_feature_effects_csv",
                "novelty_key": "methylation_label_effect_ranking_top_feature_effects_csv",
                "blocked_task_keys": ["cfdna_visualization"],
            }
        ],
    )

    assert _result_signal_followup_task_key(profile, tasks, intents=[], result_insights=insights) is None


def test_planner_merges_blocked_concept_memory_from_older_evaluations(tmp_path: Path) -> None:
    dataset = tmp_path / "blocked_memory_case"
    _write_methylation_case(dataset)
    _write_analysis_outputs(dataset)
    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(profile)
    blocked = next(
        concept
        for concept in evaluation["analysis_concepts"]
        if concept.get("kind") == "label_effect_ranking"
    )
    blocked = {
        **blocked,
        "lifecycle_stage": "blocked",
        "execution_status": "blocked_by_failed_or_incomplete_tasks",
        "blocked_task_keys": list(blocked.get("recommended_task_keys") or []),
    }
    ledger = PlanLedger(dataset)
    ledger.write_evaluation(
        {
            "analysis_concepts": evaluation["analysis_concepts"],
            "blocked_analysis_concepts": [blocked],
        }
    )
    matching_signals = [
        signal
        for signal in evaluation["result_signals"]
        if build_analysis_concept_novelty_key(signal) == blocked["novelty_key"]
    ]
    assert matching_signals
    latest_without_blocked = dict(evaluation)
    latest_without_blocked["result_signals"] = matching_signals
    latest_without_blocked["analysis_concepts"] = [blocked]
    latest_without_blocked["blocked_analysis_concepts"] = []
    latest_without_blocked["pending_analysis_concepts"] = [blocked]
    ledger.write_evaluation(latest_without_blocked)

    refreshed = scan_project_profile(dataset)
    insights = _collect_result_planning_insights(refreshed)
    tasks = [
        AssistantTask(
            key="cfdna_visualization",
            title="Visualize",
            rationale="",
            command_preview="",
            programmatic_api="",
            ready=True,
        )
    ]

    assert any(
        item.get("novelty_key") == blocked["novelty_key"]
        for item in insights.blocked_analysis_concepts
    )
    assert (
        _result_signal_followup_task_key(refreshed, tasks, intents=[], result_insights=insights)
        is None
    )


def test_planner_records_actioned_concepts_without_requeueing_them(tmp_path: Path) -> None:
    dataset = tmp_path / "methylation_case"
    _write_methylation_case(dataset)
    _write_analysis_outputs(dataset)

    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(
        profile,
        executed_runs=[{"task_key": "cfdna_visualization", "status": "completed"}],
        failed_runs=[],
    )
    assert evaluation["actioned_analysis_concepts"]
    PlanLedger(dataset).write_evaluation(evaluation)

    refreshed = scan_project_profile(dataset)
    plan = plan_assistant_tasks(refreshed, goal="Continue without repeating already-actioned concepts.")
    insights = _collect_result_planning_insights(refreshed)

    assert any("Already-actioned analysis concepts" in note for note in plan.notes)
    actioned_keys = {
        item["novelty_key"]
        for item in evaluation["actioned_analysis_concepts"]
        if item.get("novelty_key")
    }
    pending_keys = {
        item["novelty_key"]
        for item in insights.analysis_concepts
        if item.get("novelty_key")
    }
    assert actioned_keys.isdisjoint(pending_keys)

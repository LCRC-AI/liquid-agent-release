from __future__ import annotations

import json
from pathlib import Path

from liquidbiopsy_agent.agent.assistant import _latest_result_evaluation_payload, plan_assistant_tasks, scan_project_profile
from liquidbiopsy_agent.agent.data_state import build_liquid_biopsy_data_state, data_state_plan_notes
from liquidbiopsy_agent.agent.ledger import PlanLedger
from liquidbiopsy_agent.agent.result_evaluator import evaluate_project_results


def _write_signal_dataset(root: Path) -> Path:
    dataset = root / "state_case"
    dataset.mkdir()
    (dataset / "GSE000000_DNA-Met_CPM_matrix_promoter.tsv").write_text(
        "\n".join(
            [
                "feature\tS01\tS02\tS03",
                "cg0001\t0.2\t0.3\t0.7",
                "cg0002\t0.4\t0.5\t0.8",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (dataset / "sample.vcf").write_text("##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n", encoding="utf-8")
    (dataset / "metadata.csv").write_text("sample_id,group\nS01,case\nS02,control\nS03,case\n", encoding="utf-8")
    return dataset


def _write_matrix_only_dataset(root: Path, *, with_existing_figure: bool) -> Path:
    dataset = root / ("matrix_with_figure" if with_existing_figure else "matrix_without_figure")
    dataset.mkdir()
    (dataset / "methylation_matrix.tsv").write_text(
        "\n".join(
            [
                "feature\tS01\tS02\tS03",
                "cg0001\t0.2\t0.3\t0.7",
                "cg0002\t0.4\t0.5\t0.8",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    out_dir = dataset / "analysis" / "cfdna" / "assistant_existing"
    out_dir.mkdir(parents=True)
    (out_dir / "cfdna_analysis_summary.json").write_text(
        json.dumps({"modules": {"methylation_matrix": {"samples": 3, "features": 2}}, "warnings": []}),
        encoding="utf-8",
    )
    if with_existing_figure:
        (out_dir / "cfdna_methylation_matrix__heatmap.png").write_bytes(b"fake-png")
    return dataset


def _write_browser_track_dataset(root: Path) -> Path:
    dataset = root / "browser_track_case"
    dataset.mkdir()
    (dataset / "GSE000000_CASE01.bb").write_bytes(b"fake-bigbed-placeholder")
    return dataset


def test_detected_timeline_is_visible_as_a_candidate_without_disclosing_rows(tmp_path: Path) -> None:
    from liquidbiopsy_agent.agent.privacy import workspace_summary
    dataset = tmp_path / "timeline_candidates"
    dataset.mkdir()
    (dataset / "variants.csv").write_text("sample_id,vaf\nPRIVATE_SAMPLE_A,0.12\nPRIVATE_SAMPLE_B,0.09\n")
    timeline = dataset / "patient_timeline.csv"
    timeline.write_text("patient_id,sample_id,time_value,collection_status\nPRIVATE_PATIENT,PRIVATE_SAMPLE_A,0,observed\nPRIVATE_PATIENT,PRIVATE_SAMPLE_B,20,qc_failed\n")
    before = timeline.read_bytes()
    safe = workspace_summary(build_liquid_biopsy_data_state(scan_project_profile(dataset)))
    assert safe["input_counts"]["sample_time_tables"] == 1
    assert all(value not in json.dumps(safe) for value in ("PRIVATE_PATIENT", "PRIVATE_SAMPLE_A", "patient_timeline.csv", str(dataset)))
    assert timeline.read_bytes() == before
    assert not list(dataset.glob("analysis/**"))


def test_browser_track_inputs_are_independent_raw_signal_family(tmp_path: Path) -> None:
    dataset = _write_browser_track_dataset(tmp_path)
    profile = scan_project_profile(dataset)

    state = build_liquid_biopsy_data_state(profile)
    plan = plan_assistant_tasks(profile, goal="Plan from browser track inputs.")
    evaluation = evaluate_project_results(profile, executed_runs=[], failed_runs=[])

    assert profile.browser_track_inputs
    assert "browser_track" in state["signal_families"]
    assert "region_signal" not in state["signal_families"]
    assert state["input_counts"]["browser_track_inputs"] == 1
    assert "cfdna_raw_signal_analysis" in state["next_safe_actions"]
    assert plan.recommended_task_key == "cfdna_raw_signal_analysis"
    assert any("browser_track" in finding for finding in evaluation["main_findings"])


def test_scan_project_profile_recurses_into_symlinked_data_directories(tmp_path: Path) -> None:
    source = tmp_path / "external_source"
    suppl = source / "suppl"
    suppl.mkdir(parents=True)
    track = suppl / "GSE71378_SAMPLE01.bb"
    track.write_bytes(b"fake-bigbed-placeholder")
    dataset = tmp_path / "workspace" / "datasets" / "geo" / "GSE71378"
    dataset.mkdir(parents=True)
    (dataset / "suppl").symlink_to(suppl, target_is_directory=True)

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="Plan from symlinked browser-track inputs.")

    assert profile.scanned_file_count == 1
    assert profile.browser_track_inputs == [str(track.resolve())]
    assert plan.recommended_task_key == "cfdna_raw_signal_analysis"


def test_planner_syncs_stale_result_evaluation_data_state_to_current_scan(tmp_path: Path) -> None:
    dataset = _write_browser_track_dataset(tmp_path)
    PlanLedger(dataset).write_evaluation(
        {
            "main_findings": [
                "Analyzable liquid-biopsy inputs or derived signal tables are visible in the current scan.",
                "Data state includes signal families: region_signal.",
                "Existing result evidence should stay available.",
            ],
            "data_state": {"signal_families": ["region_signal"]},
            "result_signals": [],
            "analysis_concepts": [],
            "minimum_output_contract": [],
            "minimum_output_gaps": [],
        }
    )

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="Plan from current scan.")
    evaluation = _latest_result_evaluation_payload(profile)
    PlanLedger(dataset).write_plan(plan, profile, result_evaluation=evaluation)

    assert evaluation is not None
    assert evaluation["data_state"]["signal_families"] == ["browser_track"]
    assert "Data state includes signal families: browser_track." in evaluation["main_findings"]
    assert "Data state includes signal families: region_signal." not in evaluation["main_findings"]
    assert "Existing result evidence should stay available." in evaluation["main_findings"]
    assert plan.result_evaluation is not None
    assert plan.result_evaluation["data_state"]["signal_families"] == ["browser_track"]
    assert "Data state includes signal families: browser_track." in plan.result_evaluation["main_findings"]
    assert "Data state includes signal families: region_signal." not in plan.result_evaluation["main_findings"]
    assert "Existing result evidence should stay available." in plan.result_evaluation["main_findings"]


def test_liquid_biopsy_data_state_enters_plan_and_ledger(tmp_path: Path) -> None:
    dataset = _write_signal_dataset(tmp_path)
    profile = scan_project_profile(dataset)

    state = build_liquid_biopsy_data_state(profile)
    assert "methylation" in state["signal_families"]
    assert "variant" in state["signal_families"]
    assert state["input_counts"]["methylation_matrices"] == 1
    assert state["input_counts"]["variant_inputs"] >= 1
    assert "cfdna_analysis" in state["next_safe_actions"]
    assert "cfdna_raw_signal_analysis" in state["next_safe_actions"]
    assert state["readiness"]["minimum_output_contract_satisfied"] is False
    gap_situations = {item["data_situation"] for item in state["minimum_output_gaps"]}
    assert "tabular signal matrix" in gap_situations
    assert "variant table" in gap_situations
    matrix_gap = next(item for item in state["minimum_output_gaps"] if item["data_situation"] == "tabular signal matrix")
    assert "sample/feature summary" in matrix_gap["missing_outputs"]
    assert "heatmap or projection" in matrix_gap["missing_outputs"]
    assert any("Data state signals detected" in note for note in data_state_plan_notes(state))
    assert any("Minimum output gaps" in note for note in data_state_plan_notes(state))

    plan = plan_assistant_tasks(profile, goal="Run a first-pass liquid biopsy analysis.")
    record = PlanLedger(profile.dataset_root).write_plan(plan, profile)

    assert plan.data_state["schema"] == "liquid_biopsy_data_state.v1"
    assert plan.data_state["minimum_output_gaps"]
    assert any("Data state signals detected" in note for note in plan.notes)
    assert any("Minimum output gaps" in note for note in plan.notes)
    assert record["data_state"]["signal_families"]
    assert record["data_state"]["minimum_output_gaps"]
    assert "data_state" in record["plan_signature"]
    assert "minimum_output_gaps" in record["plan_signature"]


def test_result_evaluator_reports_liquid_biopsy_data_state(tmp_path: Path) -> None:
    dataset = _write_signal_dataset(tmp_path)
    out_dir = dataset / "analysis" / "cfdna" / "assistant_test"
    out_dir.mkdir(parents=True)
    (out_dir / "cfdna_analysis_summary.json").write_text(
        json.dumps({"modules": {"methylation_matrix": {"samples": 3, "features": 2}}, "warnings": []}),
        encoding="utf-8",
    )
    (out_dir / "cfdna_methylation_matrix__sample_summary.csv").write_text(
        "sample_id,mean_signal\nS01,0.3\nS02,0.4\n",
        encoding="utf-8",
    )
    (out_dir / "cfdna_methylation_matrix__heatmap.png").write_bytes(b"fake-png")

    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(profile, executed_runs=[{"task_key": "cfdna_analysis"}], failed_runs=[])

    assert evaluation["data_state"]["schema"] == "liquid_biopsy_data_state.v1"
    assert "methylation" in evaluation["data_state"]["signal_families"]
    assert evaluation["data_state"]["output_counts"]["standard_analysis"] >= 1
    assert evaluation["data_state"]["artifact_counts"]["figures"] >= 1
    matrix_contract = next(
        item for item in evaluation["minimum_output_contract"] if item["data_situation"] == "tabular signal matrix"
    )
    assert matrix_contract["missing_outputs"] == []
    assert matrix_contract["satisfied"] is True
    assert any("Data state includes signal families" in finding for finding in evaluation["main_findings"])


def test_result_evaluator_promotes_minimum_output_gaps_to_followups(tmp_path: Path) -> None:
    dataset = _write_matrix_only_dataset(tmp_path, with_existing_figure=False)
    profile = scan_project_profile(dataset)

    evaluation = evaluate_project_results(profile, executed_runs=[{"task_key": "cfdna_analysis"}], failed_runs=[])

    assert evaluation["minimum_output_gaps"]
    matrix_gap = next(
        item for item in evaluation["minimum_output_gaps"] if item["data_situation"] == "tabular signal matrix"
    )
    assert "heatmap or projection" in matrix_gap["missing_outputs"]
    assert "cfdna_visualization" in matrix_gap["recommended_task_keys"]
    assert any("Minimum output gap for tabular signal matrix" in finding for finding in evaluation["main_findings"])
    assert any("complete minimum output for tabular signal matrix" in item for item in evaluation["recommended_followups"])
    assert "review-only plan while minimum output gaps remain" in evaluation["do_not_repeat"]


def test_planner_notes_latest_result_evaluation_minimum_output_gaps(tmp_path: Path) -> None:
    dataset = _write_matrix_only_dataset(tmp_path, with_existing_figure=False)
    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(profile, executed_runs=[{"task_key": "cfdna_analysis"}], failed_runs=[])
    PlanLedger(dataset).write_evaluation(evaluation)

    refreshed = scan_project_profile(dataset)
    plan = plan_assistant_tasks(refreshed, goal="Continue from latest results.")

    assert plan.recommended_task_key == "cfdna_visualization"
    assert any("Minimum output gaps from latest result evaluation" in note for note in plan.notes)
    assert any("tabular signal matrix" in note and "heatmap or projection" in note for note in plan.notes)


def test_planner_uses_minimum_output_gap_to_request_missing_visualization(tmp_path: Path) -> None:
    dataset = _write_matrix_only_dataset(tmp_path, with_existing_figure=False)
    profile = scan_project_profile(dataset)

    state = build_liquid_biopsy_data_state(profile)
    plan = plan_assistant_tasks(profile, goal="Continue the liquid biopsy analysis.")

    matrix_gap = next(item for item in state["minimum_output_gaps"] if item["data_situation"] == "tabular signal matrix")
    assert "heatmap or projection" in matrix_gap["missing_outputs"]
    assert plan.recommended_task_key == "cfdna_visualization"


def test_planner_does_not_repeat_visualization_when_contract_figure_exists(tmp_path: Path) -> None:
    dataset = _write_matrix_only_dataset(tmp_path, with_existing_figure=True)
    profile = scan_project_profile(dataset)

    state = build_liquid_biopsy_data_state(profile)
    plan = plan_assistant_tasks(profile, goal="Continue the liquid biopsy analysis.")

    matrix_contract = next(
        item for item in state["minimum_output_contract"] if item["data_situation"] == "tabular signal matrix"
    )
    assert matrix_contract["satisfied"] is True
    assert state["artifact_counts"]["figures"] >= 1
    assert plan.recommended_task_key in {"review_results", "liquid_biopsy_method_advisor", None}
    assert plan.recommended_task_key != "cfdna_visualization"


def test_planner_progresses_from_summary_gap_to_figure_gap_to_no_repeat(tmp_path: Path) -> None:
    dataset = tmp_path / "matrix_e2e_gap_progression"
    dataset.mkdir()
    (dataset / "methylation_matrix.tsv").write_text(
        "feature\tS01\tS02\tS03\ncg0001\t0.2\t0.3\t0.7\ncg0002\t0.4\t0.5\t0.8\n",
        encoding="utf-8",
    )
    ledger = PlanLedger(dataset)

    profile_1 = scan_project_profile(dataset)
    plan_1 = plan_assistant_tasks(profile_1, goal="Run a first-pass liquid biopsy analysis.")
    record_1 = ledger.write_plan(plan_1, profile_1)

    assert plan_1.recommended_task_key == "cfdna_analysis"
    assert "cfdna_analysis" in plan_1.recommendation_audit["minimum_output_gap_task_keys"]
    assert record_1["recommendation_audit"]["final_recommended_task_key"] == "cfdna_analysis"

    out_dir = dataset / "analysis" / "cfdna" / "assistant_run"
    out_dir.mkdir(parents=True)
    (out_dir / "cfdna_analysis_summary.json").write_text(
        json.dumps({"modules": {"methylation_matrix": {"samples": 3, "features": 2}}, "warnings": []}),
        encoding="utf-8",
    )
    (out_dir / "cfdna_methylation_matrix__sample_summary.csv").write_text(
        "sample_id,mean_signal\nS01,0.2\nS02,0.3\nS03,0.7\n",
        encoding="utf-8",
    )

    profile_2 = scan_project_profile(dataset)
    plan_2 = plan_assistant_tasks(profile_2, goal="Continue from latest results.")
    record_2 = ledger.write_plan(plan_2, profile_2)

    assert plan_2.recommended_task_key == "cfdna_visualization"
    assert "cfdna_visualization" in plan_2.recommendation_audit["minimum_output_gap_task_keys"]
    assert record_2["parent_plan_id"] == record_1["plan_id"]
    assert record_2["recommendation_audit"]["final_recommended_task_key"] == "cfdna_visualization"

    (out_dir / "cfdna_methylation_matrix__heatmap.png").write_bytes(b"fake-png")

    profile_3 = scan_project_profile(dataset)
    plan_3 = plan_assistant_tasks(profile_3, goal="Continue from latest results.")
    record_3 = ledger.write_plan(plan_3, profile_3)

    assert plan_3.data_state["readiness"]["minimum_output_contract_satisfied"] is True
    assert plan_3.recommended_task_key not in {"cfdna_analysis", "cfdna_visualization"}
    assert record_3["parent_plan_id"] == record_2["plan_id"]
    assert record_3["recommendation_audit"]["final_recommended_task_key"] == plan_3.recommended_task_key
    assert record_3["plan_signature"] != record_2["plan_signature"]

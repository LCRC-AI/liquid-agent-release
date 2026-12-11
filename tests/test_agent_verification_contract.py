from __future__ import annotations

from pathlib import Path

from liquidbiopsy_agent.agent.assistant import (
    ProjectProfile,
    _latest_repeated_verification_task_keys,
    _workflow_completion_status,
    plan_assistant_tasks,
    scan_project_profile,
)
from liquidbiopsy_agent.agent.ledger import PlanLedger
from liquidbiopsy_agent.agent.result_evaluator import evaluate_project_results
from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
from liquidbiopsy_agent.shell import ShellState, _autopilot_candidate_tasks, _write_autopilot_report


def test_toolcard_verification_rejects_output_dir_only_as_substantive_analysis(tmp_path: Path) -> None:
    output_dir = tmp_path / "analysis" / "cfdna" / "run"
    output_dir.mkdir(parents=True)

    verification = verify_task_outputs("cfdna_analysis", {"output_dir": str(output_dir)}, [])

    assert verification["status"] == "pass_with_warnings"
    assert "summary" in verification["missing_output_kinds"]
    assert "table" in verification["missing_output_kinds"]
    assert verification["useful_artifact_detected"] is False
    assert verification["warnings"]


def test_toolcard_verification_samples_real_files_inside_output_dir(tmp_path: Path) -> None:
    output_dir = tmp_path / "runs" / "assistant_bed_pipeline" / "run_001"
    report_dir = output_dir / "reports"
    table_dir = output_dir / "features" / "frag"
    report_dir.mkdir(parents=True)
    table_dir.mkdir(parents=True)
    (report_dir / "cohort_summary.json").write_text('{"status_counts": {"SUCCESS": 3}}', encoding="utf-8")
    (report_dir / "pipeline_report.md").write_text("# Pipeline report\n", encoding="utf-8")
    (table_dir / "fragment_summary.csv").write_text("sample_id,score\nS1,1.0\n", encoding="utf-8")

    verification = verify_task_outputs("cohort_pipeline", {"run_dir": str(output_dir)}, [])

    assert verification["status"] == "pass"
    assert verification["missing_output_kinds"] == []
    assert {"summary", "table_or_report"}.issubset(set(verification["actual_output_kinds"]))
    assert any(path.endswith("cohort_summary.json") for path in verification["actual_outputs"])
    assert verification["useful_artifact_detected"] is True


def test_toolcard_verification_accepts_real_summary_and_table(tmp_path: Path) -> None:
    output_dir = tmp_path / "analysis" / "cfdna" / "run"
    output_dir.mkdir(parents=True)
    summary_json = output_dir / "cfdna_analysis_summary.json"
    sample_csv = output_dir / "sample_summary.csv"
    summary_json.write_text('{"modules": {"signal_matrix": {"samples": 2}}}', encoding="utf-8")
    sample_csv.write_text("sample_id,score\nS1,1.0\n", encoding="utf-8")

    verification = verify_task_outputs(
        "cfdna_analysis",
        {"summary_json": str(summary_json), "output_dir": str(output_dir)},
        [str(summary_json), str(sample_csv)],
    )

    assert verification["status"] == "pass"
    assert verification["missing_output_kinds"] == []
    assert {"summary", "table"}.issubset(set(verification["actual_output_kinds"]))
    assert verification["useful_artifact_detected"] is True


def test_visualization_verification_warns_when_no_drawable_artifact_exists(tmp_path: Path) -> None:
    output_dir = tmp_path / "visualisation" / "cfdna" / "run"
    output_dir.mkdir(parents=True)
    summary_json = output_dir / "cfdna_visualisation_summary.json"
    summary_json.write_text('{"visualisation_modules": ["matrix"]}', encoding="utf-8")

    verification = verify_task_outputs(
        "cfdna_visualization",
        {"summary_json": str(summary_json), "visualisation_modules": ["matrix"]},
        [str(summary_json)],
    )

    assert verification["status"] == "pass_with_warnings"
    assert "figure_or_table" in verification["missing_output_kinds"]
    assert "summary" in verification["actual_output_kinds"]


def test_autopilot_report_surfaces_verification_warnings(tmp_path: Path) -> None:
    dataset = tmp_path / "demo"
    dataset.mkdir()
    review_dir = dataset / "assistant" / "reviews"
    review_dir.mkdir(parents=True)
    review_json = review_dir / "assistant_review_demo.json"
    review_txt = review_dir / "assistant_review_demo.txt"
    review_json.write_text("{}", encoding="utf-8")
    review_txt.write_text("review", encoding="utf-8")

    state = ShellState(active_path=str(dataset), llm_provider="none")
    profile = ProjectProfile(input_path=str(dataset), dataset_root=str(dataset), dataset_name="demo")
    report_path = _write_autopilot_report(
        state,
        profile=profile,
        executed_runs=[
            {
                "task_key": "cfdna_analysis",
                "title": "Analyze cfDNA Downstream Outputs",
                "summary_excerpt": "Output directory was created.",
                "generated_files": [],
                "verification": {
                    "status": "pass_with_warnings",
                    "warnings": ["Task result is missing expected output kind(s): summary, table."],
                },
            }
        ],
        failed_runs=[],
        review_summary={"review_json": str(review_json), "review_txt": str(review_txt)},
    )

    text = Path(report_path).read_text(encoding="utf-8")
    assert "Verification: `pass_with_warnings`" in text
    assert "Verification warning: Task result is missing expected output kind(s): summary, table." in text


def test_result_evaluator_treats_weak_verification_as_warning_not_complete(tmp_path: Path) -> None:
    dataset = tmp_path / "weak_completion"
    dataset.mkdir()
    (dataset / "GSE000000_DNA-Met_CPM_matrix_promoter.tsv").write_text(
        "feature\tS01\tS02\ncg0001\t0.2\t0.7\n",
        encoding="utf-8",
    )
    output_dir = dataset / "analysis" / "cfdna" / "empty_run"
    output_dir.mkdir(parents=True)
    weak_verification = verify_task_outputs("cfdna_analysis", {"output_dir": str(output_dir)}, [])

    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(
        profile,
        executed_runs=[
            {
                "task_key": "cfdna_analysis",
                "title": "Analyze cfDNA Downstream Outputs",
                "verification": weak_verification,
            }
        ],
        failed_runs=[],
    )

    assert evaluation["qc_status"] == "pass_with_warnings"
    assert evaluation["verification_issues"]
    assert evaluation["verification_issues"][0]["task_key"] == "cfdna_analysis"
    assert "task:cfdna_analysis" not in evaluation["do_not_repeat"]
    assert any("verification" in finding.lower() for finding in evaluation["main_findings"])
    assert any("missing output kind" in followup.lower() for followup in evaluation["recommended_followups"])


def test_planner_reopens_task_with_incomplete_latest_verification(tmp_path: Path) -> None:
    dataset = tmp_path / "weak_completion_replan"
    dataset.mkdir()
    (dataset / "GSE000000_DNA-Met_CPM_matrix_promoter.tsv").write_text(
        "feature\tS01\tS02\ncg0001\t0.2\t0.7\n",
        encoding="utf-8",
    )
    out_dir = dataset / "analysis" / "cfdna" / "weak_run"
    out_dir.mkdir(parents=True)
    (out_dir / "cfdna_analysis_summary.json").write_text(
        '{"modules": {"methylation_matrix": {"samples": 2, "features": 1}}}',
        encoding="utf-8",
    )
    weak_evaluation = {
        "evaluation_id": "result_evaluation_test",
        "qc_status": "pass_with_warnings",
        "verification_issues": [
            {
                "task_key": "cfdna_analysis",
                "status": "pass_with_warnings",
                "missing_output_kinds": ["table"],
                "useful_artifact_detected": True,
            }
        ],
        "recommended_followups": [
            "complete or rerun `cfdna_analysis` because verification is missing output kind(s): table"
        ],
    }
    ledger = PlanLedger(dataset)
    evaluation_record = ledger.write_evaluation(weak_evaluation)

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="Continue from latest results.")
    plan_record = ledger.write_plan(plan, profile, result_evaluation=evaluation_record)

    assert _workflow_completion_status(profile, "cfdna_analysis") is None
    assert plan.recommended_task_key == "cfdna_analysis"
    assert any("ToolCard verification issues considered" in note for note in plan.notes)
    assert any("incomplete ToolCard verification" in note for note in plan.notes)
    assert plan_record["verification_issues"]
    assert "verification_issues" in plan_record["plan_signature"]


def test_repeated_incomplete_verification_pauses_blind_autopilot_rerun(tmp_path: Path) -> None:
    dataset = tmp_path / "repeated_weak_completion"
    dataset.mkdir()
    (dataset / "GSE000000_DNA-Met_CPM_matrix_promoter.tsv").write_text(
        "feature\tS01\tS02\ncg0001\t0.2\t0.7\n",
        encoding="utf-8",
    )
    out_dir = dataset / "analysis" / "cfdna" / "weak_run"
    out_dir.mkdir(parents=True)
    (out_dir / "cfdna_analysis_summary.json").write_text(
        '{"modules": {"methylation_matrix": {"samples": 2, "features": 1}}}',
        encoding="utf-8",
    )
    weak_evaluation = {
        "qc_status": "pass_with_warnings",
        "verification_issues": [
            {
                "task_key": "cfdna_analysis",
                "status": "pass_with_warnings",
                "missing_output_kinds": ["table"],
                "useful_artifact_detected": True,
            }
        ],
        "recommended_followups": [
            "complete or rerun `cfdna_analysis` because verification is missing output kind(s): table"
        ],
    }
    ledger = PlanLedger(dataset)
    ledger.write_evaluation(dict(weak_evaluation))
    ledger.write_evaluation(dict(weak_evaluation))

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="Continue from latest results.")
    candidates = _autopilot_candidate_tasks(plan, profile=profile, executed_keys=set(), failed_keys=set())

    assert "cfdna_analysis" in _latest_repeated_verification_task_keys(profile)
    assert plan.recommended_task_key == "liquid_biopsy_method_advisor"
    assert any("Repeated ToolCard verification guard active" in note for note in plan.notes)
    assert "cfdna_analysis" not in {task.key for task in candidates}
    assert "liquid_biopsy_method_advisor" in {task.key for task in candidates}

    rerun_plan = plan_assistant_tasks(profile, goal="Explicitly rerun from scratch.")
    rerun_candidates = _autopilot_candidate_tasks(rerun_plan, profile=profile, executed_keys=set(), failed_keys=set())

    assert "cfdna_analysis" in {task.key for task in rerun_candidates}

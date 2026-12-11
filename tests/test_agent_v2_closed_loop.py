from __future__ import annotations

import json
from pathlib import Path

from liquidbiopsy_agent.agent.assistant import plan_assistant_tasks, scan_project_profile
from liquidbiopsy_agent.agent.ledger import PlanLedger
from liquidbiopsy_agent.agent.result_evaluator import evaluate_project_results
from liquidbiopsy_agent.agent.skills import summarize_skill_library
from liquidbiopsy_agent.web.assistant_service import scan_and_cache_profile
from liquidbiopsy_agent.web.session_service import WebSession


def _write_bed_dataset(root: Path) -> Path:
    dataset = root / "toy_cfDNA"
    dataset.mkdir(parents=True)
    (dataset / "sample_a.bed").write_text("chr1\t10\t80\nchr1\t120\t180\n", encoding="utf-8")
    return dataset


def test_plan_ledger_persists_skill_aware_plan(tmp_path: Path) -> None:
    dataset = _write_bed_dataset(tmp_path)
    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="run a first-pass liquid-biopsy analysis")

    record = PlanLedger(profile.dataset_root).write_plan(plan, profile)

    assert record["plan_id"] == "plan_001"
    assert Path(record["ledger_path"]).exists()
    assert record["tasks"]
    assert any(task["expected_outputs"] for task in record["tasks"])
    assert plan.plan_id == "plan_001"
    assert plan.skills_used
    assert any(item["skill_id"] == "liquid-biopsy-analysis" for item in plan.skills_used)


def test_plan_ledger_can_reuse_passive_duplicate_without_new_version(tmp_path: Path) -> None:
    dataset = _write_bed_dataset(tmp_path)
    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="run a first-pass liquid-biopsy analysis")
    ledger = PlanLedger(profile.dataset_root)

    first = ledger.write_plan(plan, profile)
    duplicate = ledger.write_plan(plan_assistant_tasks(profile, goal=plan.goal), profile, persist_audit_duplicate=False)

    summary = ledger.summary()
    assert first["plan_id"] == "plan_001"
    assert duplicate["plan_id"] == "plan_001"
    assert duplicate["plan_novelty"]["status"] == "audit_duplicate_reused"
    assert duplicate["suppressed_duplicate_write"] is True
    assert summary["plan_count"] == 1
    assert summary["current_plan_id"] == "plan_001"
    snapshot = summary["plan_history"][0]["snapshot"]
    assert snapshot["goal"] == plan.goal
    assert snapshot["tasks"][0]["key"] == plan.tasks[0].key
    assert snapshot["workflow_steps"]


def test_plan_history_keeps_older_versions_readable(tmp_path: Path) -> None:
    dataset = _write_bed_dataset(tmp_path)
    profile = scan_project_profile(dataset)
    ledger = PlanLedger(dataset)
    for index in range(22):
        ledger.write_plan(plan_assistant_tasks(profile, goal=f"Question {index}"), profile)
    history = ledger.summary()["plan_history"]
    assert len(history) == 22
    assert history[0]["snapshot"]["goal"] == "Question 0"
    assert history[-1]["snapshot"]["goal"] == "Question 21"


def test_plan_ledger_concept_memory_rolls_up_latest_lifecycle_state(tmp_path: Path) -> None:
    dataset = _write_bed_dataset(tmp_path)
    ledger = PlanLedger(dataset)
    initial_profile = scan_project_profile(dataset)
    initial_plan = plan_assistant_tasks(initial_profile, goal="start a first-pass liquid-biopsy analysis")
    initial_record = ledger.write_plan(initial_plan, initial_profile)
    pending_concept = {
        "concept_id": "methylation_label_effect_a",
        "novelty_key": "methylation_label_effect_a",
        "modality": "methylation",
        "kind": "label_effect_ranking",
        "question": "Which methylation features need follow-up?",
        "priority": "high",
        "priority_score": 90,
        "recommended_task_keys": ["cfdna_visualization"],
        "lifecycle_stage": "pending_execution",
        "execution_status": "awaiting_ready_task",
    }
    actioned_concept = {
        "concept_id": "fragmentomics_outlier_b",
        "novelty_key": "fragmentomics_outlier_b",
        "modality": "fragmentomics",
        "kind": "sample_outliers",
        "question": "Which fragmentomics outliers were reviewed?",
        "priority": "medium",
        "priority_score": 60,
        "actioned_by_task_keys": ["cfdna_visualization"],
        "lifecycle_stage": "actioned",
        "execution_status": "task_completed",
        "verification_status": "verified",
    }
    blocked_concept = {
        "concept_id": "copy_number_grouped_c",
        "novelty_key": "copy_number_grouped_c",
        "modality": "copy-number",
        "kind": "label_group_summary",
        "question": "Which CNV group pattern is blocked?",
        "priority": "medium",
        "priority_score": 55,
        "blocked_task_keys": ["cfdna_analysis"],
        "lifecycle_stage": "blocked",
        "execution_status": "blocked_by_failed_or_incomplete_tasks",
    }

    first_eval = ledger.write_evaluation(
        {
            "analysis_concepts": [pending_concept, actioned_concept],
            "pending_analysis_concepts": [pending_concept],
            "actioned_analysis_concepts": [actioned_concept],
        }
    )
    second_eval = ledger.write_evaluation(
        {
            "analysis_concepts": [pending_concept, actioned_concept, blocked_concept],
            "pending_analysis_concepts": [pending_concept],
            "actioned_analysis_concepts": [actioned_concept],
            "blocked_analysis_concepts": [blocked_concept],
        }
    )

    memory = ledger.concept_memory()
    summary = ledger.summary()
    persisted_second_eval = json.loads(Path(second_eval["ledger_path"]).read_text(encoding="utf-8"))

    assert Path(first_eval["analysis_concept_book_path"]).exists()
    assert Path(second_eval["analysis_concept_book_path"]).exists()
    assert persisted_second_eval["analysis_concept_book_path"] == second_eval["analysis_concept_book_path"]
    assert memory["total_unique_concepts"] == 3
    assert memory["counts"]["pending"] == 1
    assert memory["counts"]["actioned"] == 1
    assert memory["counts"]["blocked"] == 1
    assert memory["by_modality"]["methylation"]["pending"] == 1
    assert memory["by_modality"]["fragmentomics"]["actioned"] == 1
    assert memory["by_modality"]["copy-number"]["blocked"] == 1
    assert summary["concept_memory"]["counts"] == memory["counts"]

    book = ledger.write_concept_book()
    book_path = Path(book["book_path"])
    reloaded = json.loads(book_path.read_text(encoding="utf-8"))
    summary_after_book = ledger.summary()

    assert book_path.exists()
    assert reloaded["schema"] == "liquid_agent.analysis_concept_book.v1"
    assert reloaded["summary"]["counts"] == memory["counts"]
    assert reloaded["sections"]["pending"][0]["novelty_key"] == "methylation_label_effect_a"
    assert reloaded["sections"]["actioned"][0]["novelty_key"] == "fragmentomics_outlier_b"
    assert reloaded["sections"]["blocked"][0]["novelty_key"] == "copy_number_grouped_c"
    assert summary_after_book["analysis_concept_book_path"] == str(book_path)

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="continue from latest result-driven memory")
    plan_record = ledger.write_plan(plan, profile, result_evaluation=second_eval)

    assert plan_record["parent_plan_id"] == initial_record["plan_id"]
    assert plan_record["analysis_concept_book_path"] == str(book_path)
    assert str(book_path) in plan_record["evidence_used"]
    assert plan_record["concept_memory"]["counts"] == memory["counts"]
    assert "concept_memory_changed" in plan_record["plan_novelty"]["change_drivers"]
    assert plan_record["plan_novelty"]["concept_memory_delta"]["changed"] is True
    assert plan_record["plan_novelty"]["concept_memory_delta"]["count_changes"]["pending"]["current"] == 1
    assert "methylation_label_effect_a" in plan_record["plan_novelty"]["concept_memory_delta"]["added_concepts"]
    assert "Result-driven concept memory changed" in plan_record["why_this_plan_is_new"]
    assert any(
        item["novelty_key"] == "copy_number_grouped_c" and item["state"] == "blocked"
        for item in plan_record["concept_memory"]["concepts"]
    )
    summary_with_plan_delta = ledger.summary()
    latest_history = summary_with_plan_delta["plan_history"][-1]
    assert latest_history["plan_novelty"]["change_drivers"]
    assert latest_history["plan_novelty"]["concept_memory_delta"]["changed"] is True


def test_result_evaluator_parses_generated_result_content(tmp_path: Path) -> None:
    dataset = _write_bed_dataset(tmp_path)
    out_dir = dataset / "analysis" / "cfdna" / "assistant_test"
    out_dir.mkdir(parents=True)
    summary_path = out_dir / "cfdna_analysis_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "modules": {"methylation_matrix": {"samples": 3, "features": 4}},
                "warnings": ["small cohort"],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (out_dir / "sample_summary.csv").write_text("sample_id,score\na,1.0\nb,2.0\n", encoding="utf-8")
    (out_dir / "overview.png").write_bytes(b"fake-png")

    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(profile, executed_runs=[{"task_key": "cfdna_analysis"}], failed_runs=[])

    assert evaluation["qc_status"] == "pass_with_warnings"
    assert evaluation["artifact_counts"]["summary_json"] >= 1
    assert evaluation["artifact_counts"]["tables"] >= 1
    assert evaluation["artifact_counts"]["figures"] >= 1
    assert "methylation_matrix" in evaluation["module_names"]
    assert "task:cfdna_analysis" in evaluation["do_not_repeat"]


def test_web_scan_plan_payload_includes_plan_ledger(tmp_path: Path) -> None:
    dataset = _write_bed_dataset(tmp_path)
    sess = WebSession(session_id="test-session", active_path=str(dataset), llm_provider="none")

    payload = scan_and_cache_profile(sess, include_plan=True)
    repeated_payload = scan_and_cache_profile(sess, include_plan=True)

    assert payload["plan"] is not None
    assert payload["plan"]["plan_id"] == "plan_001"
    assert payload["ledger"]["plan_count"] == 1
    assert payload["ledger"]["current_plan_id"] == "plan_001"
    assert payload["plan"]["ledger"]["plan_history"]
    assert repeated_payload["plan"] is not None
    assert repeated_payload["plan"]["plan_id"] == "plan_001"
    assert repeated_payload["ledger"]["plan_count"] == 1


def test_default_skill_library_reports_machine_workflows() -> None:
    summary = summarize_skill_library()

    assert summary["workflow_count"] >= 4
    skill_rows = {item["skill_id"]: item for item in summary["skills"]}
    assert skill_rows["liquid-biopsy-analysis"]["has_workflow"] is True

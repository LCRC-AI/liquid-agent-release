from __future__ import annotations

import json
from pathlib import Path

from liquidbiopsy_agent.agent.assistant import plan_assistant_tasks, scan_project_profile
from liquidbiopsy_agent.agent.feature_book import compile_user_analysis_idea, select_feature_specs
from liquidbiopsy_agent.agent.ledger import PlanLedger
from liquidbiopsy_agent.agent.result_evaluator import evaluate_project_results


def _write_methylation_matrix(path: Path) -> None:
    path.write_text(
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


def test_feature_book_compiles_user_idea_and_enters_plan_ledger(tmp_path: Path) -> None:
    dataset = tmp_path / "methylation_case"
    dataset.mkdir()
    matrix_path = dataset / "GSE000000_DNA-Met_CPM_matrix_promoter.tsv"
    _write_methylation_matrix(matrix_path)

    profile = scan_project_profile(dataset)
    goal = "Compare HER2 positive and negative methylation signals and make a figure."
    idea = compile_user_analysis_idea(goal, profile)
    specs = select_feature_specs(profile, goal=goal)
    plan = plan_assistant_tasks(profile, goal=goal)
    record = PlanLedger(profile.dataset_root).write_plan(plan, profile)
    duplicate_record = PlanLedger(profile.dataset_root).write_plan(plan, profile)

    assert idea is not None
    assert "methylation" in idea.modalities
    assert "her2" in idea.label_hints
    assert idea.comparison_requested is True
    assert any(spec.key == "methylation_region_profile" for spec in specs)
    assert any(item["key"] == "methylation_region_profile" for item in plan.feature_book)
    assert plan.user_analysis_idea is not None
    assert plan.recommended_task_key == "cfdna_analysis"
    assert any("Feature book contracts considered" in note for note in plan.notes)
    assert record["feature_book"]
    assert record["user_analysis_idea"]["comparison_requested"] is True
    assert record["plan_novelty"]["status"] == "initial"
    assert duplicate_record["plan_novelty"]["status"] == "audit_duplicate"


def test_result_evaluator_reports_feature_contract_status(tmp_path: Path) -> None:
    dataset = tmp_path / "evaluated_methylation_case"
    dataset.mkdir()
    _write_methylation_matrix(dataset / "GSE000000_DNA-Met_CPM_matrix_promoter.tsv")
    out_dir = dataset / "analysis" / "cfdna" / "assistant_test"
    out_dir.mkdir(parents=True)
    (out_dir / "cfdna_analysis_summary.json").write_text(
        json.dumps(
            {
                "modules": {"methylation_matrix": {"samples": 4, "features": 3}},
                "warnings": [],
            }
        ),
        encoding="utf-8",
    )
    (out_dir / "methylation_sample_summary.csv").write_text("sample_id,mean_beta\nS01,0.3\n", encoding="utf-8")
    (out_dir / "methylation_projection.png").write_bytes(b"fake-png")

    profile = scan_project_profile(dataset)
    evaluation = evaluate_project_results(profile, executed_runs=[{"task_key": "cfdna_analysis"}], failed_runs=[])
    contracts = {item["key"]: item for item in evaluation["feature_contracts"]}

    assert contracts["methylation_region_profile"]["status"] == "satisfied"
    assert contracts["signal_matrix_profile"]["status"] == "satisfied"
    assert any("FeatureBook contracts satisfied" in finding for finding in evaluation["main_findings"])

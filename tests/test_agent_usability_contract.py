from __future__ import annotations

import json
import tarfile
from pathlib import Path
from unittest.mock import Mock

from liquidbiopsy_agent.agent.ledger import PlanLedger
from liquidbiopsy_agent.shell import ShellState, _run_autopilot
from liquidbiopsy_agent.web.output_browser import collect_results


def _write_toy_bed_dataset(root: Path, name: str = "toy_liquid_cfDNA") -> Path:
    dataset = root / name
    dataset.mkdir(parents=True, exist_ok=True)
    (dataset / "metadata.csv").write_text(
        "sample_id,group\nfragments,case\n",
        encoding="utf-8",
    )
    (dataset / "fragments.bed").write_text(
        "\n".join(
            [
                "chr1\t100\t180\tfrag_a\t1",
                "chr1\t240\t315\tfrag_b\t1",
                "chr2\t500\t610\tfrag_c\t1",
                "chr3\t700\t812\tfrag_d\t1",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return dataset


def _read_json(path_value: str | Path) -> dict:
    return json.loads(Path(path_value).read_text(encoding="utf-8"))


def test_autopilot_produces_auditable_closed_loop_outputs(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    dataset = _write_toy_bed_dataset(tmp_path)
    state = ShellState(active_path=str(dataset), llm_provider="none")

    payload = _run_autopilot(Mock(), state, max_rounds=6, max_failed_tasks=2)

    assert payload["completion_status"] in {"completed", "completed_with_skips"}
    assert payload["stop_reason"] in {"workflow_stabilized", "no_safe_candidate"}
    assert payload["stop_summary"]["message"]
    assert payload["executed_task_count"] >= 4
    assert payload["soft_extension_rounds_used"] >= 1
    assert payload["failed_task_count"] == 0
    assert {"blood_preprocessing", "cohort_pipeline", "cfdna_analysis", "cfdna_visualization"}.issubset(
        set(payload["executed_task_keys"])
    )
    assert "liquid_biopsy_method_advisor" in payload["executed_task_keys"]

    report_path = Path(payload["report_path"])
    assert report_path.is_file()
    report_text = report_path.read_text(encoding="utf-8")
    assert "## Completed Workflow" in report_text
    assert "## Stop Reason" in report_text
    assert "Reason:" in report_text
    assert "## Result Evaluation" in report_text
    assert "## Plan Ledger" in report_text
    assert "Analysis concept book:" in report_text
    assert "Concept memory:" in report_text
    assert "## Immediate Next Actions" in report_text
    assert "Generated files:" in report_text
    assert str(dataset) in report_text
    assert "Minimum output contract" in report_text
    assert "FeatureBook contracts" in report_text
    assert str(report_path) in report_text

    ledger = PlanLedger(dataset)
    summary = ledger.summary()
    assert summary["plan_count"] >= 2
    assert summary["run_count"] >= payload["executed_task_count"]
    assert summary["result_evaluation_count"] >= payload["executed_task_count"]
    assert summary["analysis_concept_book_path"]
    assert Path(summary["analysis_concept_book_path"]).is_file()
    assert summary["plan_history"][0]["plan_id"] == "plan_001"
    assert summary["plan_history"][-1]["parent_plan_id"] is not None
    assert summary["plan_history"][-1]["recommended_task_key"] != "cohort_pipeline"
    assert "concept_memory_delta" in summary["plan_history"][-1]["plan_novelty"]

    final_eval = _read_json(payload["result_evaluation_path"])
    concept_book = _read_json(summary["analysis_concept_book_path"])
    assert any(str(report_path) in action for action in payload["next_actions"])
    assert any(str(payload["result_evaluation_path"]) in action for action in payload["next_actions"])
    assert final_eval["analysis_concept_book_path"] == summary["analysis_concept_book_path"]
    assert concept_book["schema"] == "liquid_agent.analysis_concept_book.v1"
    assert concept_book["summary"]["counts"] == summary["concept_memory"]["counts"]
    result_names = {item["name"] for item in collect_results(dataset_path=str(dataset))["artifacts"]}
    assert "analysis_concept_book.json" in result_names
    assert final_eval["qc_status"] in {"pass", "pass_with_warnings"}
    assert final_eval["artifact_counts"]["tables"] >= 1
    assert final_eval["artifact_counts"]["figures"] >= 1
    assert payload["artifact_counts"]["tables"] == final_eval["artifact_counts"]["tables"]
    assert payload["artifact_counts"]["figures"] == final_eval["artifact_counts"]["figures"]
    assert payload["result_main_findings"] == final_eval["main_findings"][:4]
    assert payload["result_recommended_followups"] == final_eval["recommended_followups"][:4]
    assert final_eval["main_findings"]
    assert final_eval["recommended_followups"]
    assert not any(item.get("task_key") == "cohort_pipeline" for item in final_eval.get("verification_issues", []))
    assert "task:cfdna_analysis" in final_eval["do_not_repeat"]
    assert any(item["satisfied"] for item in final_eval["minimum_output_contract"])
    assert any(item["key"] == "fragment_length_profile" for item in final_eval["feature_contracts"])

    run_records = ledger.list_records("run")
    assert all(record["verification"]["status"] in {"pass", "pass_with_warnings"} for record in run_records)
    assert any(record["generated_files"] for record in run_records)


def test_autopilot_extracts_archive_then_continues_beyond_scan_only_plan(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    dataset = tmp_path / "archive_only_cfDNA"
    dataset.mkdir()
    source = tmp_path / "archive_source"
    source_dataset = _write_toy_bed_dataset(source, "inside_archive")
    archive = dataset / "cfDNA_archive.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(source_dataset / "fragments.bed", arcname="sample_pack/fragments.bed")
        tar.add(source_dataset / "metadata.csv", arcname="sample_pack/metadata.csv")

    state = ShellState(active_path=str(dataset), llm_provider="none")
    payload = _run_autopilot(Mock(), state, max_rounds=3, max_failed_tasks=2)

    assert payload["completion_status"] in {"completed", "completed_with_skips"}
    assert payload["stop_summary"]["message"]
    assert payload["executed_task_keys"][0] == "prepare_dataset_archives"
    assert any(task != "prepare_dataset_archives" for task in payload["executed_task_keys"])
    assert (dataset / "raw_extracted").exists()
    assert list((dataset / "raw_extracted").rglob("*.bed"))

    ledger = PlanLedger(dataset)
    plans = ledger.list_records("plan")
    assert len(plans) >= 2
    assert plans[0]["recommended_task_key"] == "prepare_dataset_archives"
    assert any(plan.get("parent_plan_id") for plan in plans[1:])
    assert any("archive" in " ".join(plan.get("evidence_used") or []).lower() for plan in plans)

    final_eval = _read_json(payload["result_evaluation_path"])
    assert final_eval["artifact_counts"]["total"] >= 1
    assert "dataset_scan_only_plan" in final_eval["do_not_repeat"]
    assert any("archive" in finding.lower() for finding in final_eval["main_findings"])

    report_text = Path(payload["report_path"]).read_text(encoding="utf-8")
    assert "prepare compressed dataset archive" in report_text.lower()
    assert "archives=count=1" in report_text
    assert "extracted=2" in report_text
    assert "## Completed Workflow" in report_text

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from liquidbiopsy_agent.cli import cmd_results, parse_args
from liquidbiopsy_agent.shell import ShellState, _ask_about_result_artifact, _collect_results_for_state


def test_cli_parser_exposes_results_command(monkeypatch) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "liquid-agent",
            "results",
            "demo_dataset",
            "--limit",
            "5",
            "--ask",
            "2",
            "--question",
            "what next?",
            "--llm-provider",
            "none",
        ],
    )

    args = parse_args()

    assert args.command == "results"
    assert args.path == "demo_dataset"
    assert args.limit == 5
    assert args.ask == 2
    assert args.question == "what next?"
    assert args.llm_provider == "none"


def test_cli_results_lists_only_agent_outputs(monkeypatch, tmp_path: Path, capsys) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    report_dir = dataset / "assistant" / "reports"
    ledger_dir = dataset / "assistant" / "ledger"
    site_dir = dataset / "assistant" / "site"
    report_dir.mkdir(parents=True)
    ledger_dir.mkdir(parents=True)
    site_dir.mkdir(parents=True)
    (report_dir / "autopilot_report_20260616.md").write_text("# Report\n\nReady.", encoding="utf-8")
    (report_dir / "summary.csv").write_text("sample,value\nA,1\n", encoding="utf-8")
    (ledger_dir / "analysis_concept_book.json").write_text('{"schema":"liquid_agent.analysis_concept_book.v1"}\n', encoding="utf-8")
    (site_dir / "report.html").write_text("<html>external site</html>", encoding="utf-8")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    args = argparse.Namespace(path="demo_dataset", input_path=None, limit=30, json=False)
    code = cmd_results(args)
    captured = capsys.readouterr()

    assert code == 0
    assert "autopilot_report_20260616.md" in captured.out
    assert "summary.csv" in captured.out
    assert "analysis_concept_book.json" in captured.out
    assert "report.html" not in captured.out
    assert captured.err == ""


def test_cli_results_json_contract_excludes_html(monkeypatch, tmp_path: Path, capsys) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    (dataset / "visualisation").mkdir(parents=True)
    (dataset / "visualisation" / "cfdna_projection.png").write_bytes(b"png")
    (dataset / "visualisation" / "plot_interactive.html").write_text("<html></html>", encoding="utf-8")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    args = argparse.Namespace(path=None, input_path=str(dataset), limit=30, json=True)
    code = cmd_results(args)
    payload = json.loads(capsys.readouterr().out)

    assert code == 0
    names = {item["name"] for item in payload["artifacts"]}
    assert "cfdna_projection.png" in names
    assert "plot_interactive.html" not in names


def test_cli_results_ask_interprets_selected_artifact_without_llm(monkeypatch, tmp_path: Path, capsys) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    report = dataset / "assistant" / "reports" / "autopilot_report_cli.md"
    report.parent.mkdir(parents=True)
    report.write_text("# Report\n\nImportant CLI finding.\n", encoding="utf-8")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    args = argparse.Namespace(
        path="demo_dataset",
        input_path=None,
        limit=30,
        json=False,
        ask=1,
        question="What should I do next?",
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
    )
    code = cmd_results(args)
    captured = capsys.readouterr()

    assert code == 0
    assert "Result Follow-up" in captured.out
    assert "Selected result" in captured.out
    assert "autopilot_report_cli.md" in captured.out
    assert "Important CLI finding" in captured.out


def test_cli_results_ask_renders_markdown_in_tty(monkeypatch, tmp_path: Path, capsys) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    report = dataset / "assistant" / "reports" / "autopilot_report_cli.md"
    report.parent.mkdir(parents=True)
    report.write_text("# Report\n\nImportant **CLI** finding.\n", encoding="utf-8")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    args = argparse.Namespace(
        path="demo_dataset",
        input_path=None,
        limit=30,
        json=False,
        ask=1,
        question="What should I do next?",
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
    )
    code = cmd_results(args)
    captured = capsys.readouterr()

    assert code == 0
    assert "Result Follow-up" in captured.out
    assert "Selected result" in captured.out
    assert "autopilot_report_cli.md" in captured.out
    assert "Important CLI finding" in captured.out


def test_cli_results_ask_summarizes_autopilot_report_without_llm(monkeypatch, tmp_path: Path, capsys) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    report = dataset / "assistant" / "reports" / "autopilot_report_20260625.md"
    report.parent.mkdir(parents=True)
    report.write_text(
        "\n".join(
            [
                "# Liquid Agent Autopilot Report",
                "",
                "## Stop Reason",
                "",
                "- Reason: `workflow_stabilized`",
                "- Explanation: All ready tasks completed.",
                "",
                "## Immediate Next Actions",
                "",
                "- Review the structured result evaluation.",
                "- Continue from pending methylation follow-up.",
                "",
                "## Completed Workflow",
                "",
                "1. **Preprocess Blood Signals**",
                "2. **Analyze cfDNA Downstream Outputs**",
                "",
                "## Result Evaluation",
                "",
                "- Scientific signal: `usable_raw_signal`",
                "- QC status: `pass_with_warnings`",
                "- Main findings:",
                "  - Fragmentomics table generated.",
                "",
                "## Plan Ledger",
                "",
                "- Plan versions: 3",
                "- Run records: 5",
                "- Result evaluations: 4",
                "- Concept memory: total=2, pending=1, actioned=1, blocked=0",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    args = argparse.Namespace(
        path="demo_dataset",
        input_path=None,
        limit=30,
        json=False,
        ask=1,
        question="Summarize the report.",
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
    )
    code = cmd_results(args)
    captured = capsys.readouterr()

    assert code == 0
    assert "Autopilot report: final run summary and audit record" in captured.out
    assert "workflow_stabilized" in captured.out
    assert "Immediate next actions" in captured.out
    assert "Preprocess Blood Signals" in captured.out
    assert "usable_raw_signal" in captured.out
    assert "plan versions=3" in captured.out
    assert "continue from the latest results" in captured.out


def test_cli_results_ask_summarizes_json_artifact_without_llm(monkeypatch, tmp_path: Path, capsys) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    summary = dataset / "analysis" / "cfdna" / "assistant_run" / "cfdna_analysis_summary.json"
    summary.parent.mkdir(parents=True)
    summary.write_text(
        json.dumps(
            {
                "output_dir": str(summary.parent),
                "modules": {
                    "fragmentomics": {
                        "samples": 12,
                        "labels_provided": True,
                        "outlier_samples": ["S9"],
                        "summary_json": str(summary.parent / "fragmentomics.json"),
                    },
                    "cnv": {"samples": 12, "bins": 420},
                },
                "summary_json": str(summary),
                "large_trailing_payload": "x" * 5000,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    args = argparse.Namespace(
        path="demo_dataset",
        input_path=None,
        limit=30,
        json=False,
        ask=1,
        question="What does this result say?",
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
    )
    code = cmd_results(args)
    captured = capsys.readouterr()

    assert code == 0
    assert "Modules reported" in captured.out
    assert "fragmentomics" in captured.out
    assert "cnv" in captured.out
    assert "samples=12" in captured.out
    assert "Generated references" in captured.out


def test_cli_results_ask_summarizes_concept_book_without_llm(monkeypatch, tmp_path: Path, capsys) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    concept_book = dataset / "assistant" / "ledger" / "analysis_concept_book.json"
    concept_book.parent.mkdir(parents=True)
    concept_book.write_text(
        json.dumps(
            {
                "schema": "liquid_agent.analysis_concept_book.v1",
                "latest_result_evaluation_id": "result_evaluation_003",
                "summary": {
                    "total_unique_concepts": 2,
                    "counts": {"pending": 1, "actioned": 0, "blocked": 1, "generated": 0},
                },
                "sections": {
                    "blocked": [{"question": "Can the failed methylation follow-up be completed?"}],
                    "pending": [{"question": "Should fragment-size statistics be visualized by group?"}],
                    "actioned": [],
                    "generated": [],
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    args = argparse.Namespace(
        path="demo_dataset",
        input_path=None,
        limit=30,
        json=False,
        ask=1,
        question="What does this audit artifact mean?",
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
    )
    code = cmd_results(args)
    captured = capsys.readouterr()

    assert code == 0
    assert "Analysis concept book" in captured.out
    assert "pending=1" in captured.out
    assert "blocked=1" in captured.out
    assert "failed methylation follow-up" in captured.out
    assert "fragment-size statistics" in captured.out
    assert "result_evaluation_003" in captured.out
    assert "resolve any blocked concepts" in captured.out


def test_cli_results_ask_summarizes_result_evaluation_without_llm(monkeypatch, tmp_path: Path, capsys) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    evaluation = dataset / "assistant" / "ledger" / "result_evaluation_001.json"
    evaluation.parent.mkdir(parents=True)
    evaluation.write_text(
        json.dumps(
            {
                "evaluation_id": "result_evaluation_001",
                "scientific_signal": "usable_raw_signal",
                "qc_status": "pass_with_warnings",
                "artifact_counts": {"tables": 2, "figures": 1, "reports": 1, "summary_json": 3},
                "main_findings": ["Fragment length table generated", "One warning needs review"],
                "recommended_followups": ["Inspect fragmentomics outliers", "Run grouped visualization"],
                "minimum_output_gaps": [
                    {
                        "data_situation": "tabular signal matrix",
                        "missing_outputs": ["heatmap or projection"],
                        "recommended_task_keys": ["cfdna_visualization"],
                    }
                ],
                "analysis_concept_book_path": str(dataset / "assistant" / "ledger" / "analysis_concept_book.json"),
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    args = argparse.Namespace(
        path="demo_dataset",
        input_path=None,
        limit=30,
        json=False,
        ask=1,
        question="What did the evaluation say?",
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
    )
    code = cmd_results(args)
    captured = capsys.readouterr()

    assert code == 0
    assert "Result evaluation `result_evaluation_001`" in captured.out
    assert "usable_raw_signal" in captured.out
    assert "pass_with_warnings" in captured.out
    assert "tables=2" in captured.out
    assert "Fragment length table generated" in captured.out
    assert "Inspect fragmentomics outliers" in captured.out
    assert "Minimum output gaps" in captured.out
    assert "tabular signal matrix" in captured.out
    assert "heatmap or projection" in captured.out
    assert "recommended follow-ups above" in captured.out


def test_cli_results_ask_summarizes_plan_recommendation_audit_without_llm(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    plan_path = dataset / "assistant" / "ledger" / "plan_002.json"
    plan_path.parent.mkdir(parents=True)
    plan_path.write_text(
        json.dumps(
            {
                "plan_id": "plan_002",
                "objective": "continue after matrix summary",
                "recommended_task_key": "cfdna_visualization",
                "tasks": [
                    {"task_key": "cfdna_analysis", "status": "completed"},
                    {"task_key": "cfdna_visualization", "status": "ready"},
                ],
                "recommendation_audit": {
                    "initial_recommended_task_key": "cfdna_analysis",
                    "final_recommended_task_key": "cfdna_visualization",
                    "minimum_output_gap_task_keys": ["cfdna_visualization"],
                    "adjustments": [
                        {
                            "source": "minimum_output_contract",
                            "from": "cfdna_analysis",
                            "to": "cfdna_visualization",
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    args = argparse.Namespace(
        path="demo_dataset",
        input_path=None,
        limit=30,
        json=False,
        ask=1,
        question="Why this plan?",
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
    )
    code = cmd_results(args)
    captured = capsys.readouterr()

    assert code == 0
    assert "Plan `plan_002`" in captured.out
    assert "Recommendation audit" in captured.out
    assert "initial=`cfdna_analysis`" in captured.out
    assert "final=`cfdna_visualization`" in captured.out
    assert "gap_tasks=cfdna_visualization" in captured.out
    assert "minimum_output_contract" in captured.out


def test_cli_results_ask_summarizes_run_record_without_llm(monkeypatch, tmp_path: Path, capsys) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    run_record = dataset / "assistant" / "ledger" / "run_001.json"
    run_record.parent.mkdir(parents=True)
    run_record.write_text(
        json.dumps(
            {
                "run_id": "run_001",
                "plan_id": "plan_002",
                "round_index": 2,
                "task_key": "cfdna_analysis",
                "title": "Analyze cfDNA Downstream Outputs",
                "status": "completed",
                "summary": {
                    "output_dir": str(dataset / "analysis" / "cfdna" / "assistant_run"),
                    "analysis_modules": ["fragmentomics", "cnv"],
                },
                "generated_files": [
                    str(dataset / "analysis" / "cfdna" / "assistant_run" / "summary.csv"),
                    str(dataset / "analysis" / "cfdna" / "assistant_run" / "plot.png"),
                ],
                "verification": {"status": "pass_with_warnings", "warnings": ["small cohort"]},
                "failure": None,
                "recovery_attempts": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    args = argparse.Namespace(
        path="demo_dataset",
        input_path=None,
        limit=30,
        json=False,
        ask=1,
        question="What happened in this run?",
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
    )
    code = cmd_results(args)
    captured = capsys.readouterr()

    assert code == 0
    assert "Run record `run_001`" in captured.out
    assert "cfdna_analysis" in captured.out
    assert "plan=plan_002" in captured.out
    assert "pass_with_warnings" in captured.out
    assert "Generated files (2)" in captured.out
    assert "fragmentomics" in captured.out
    assert "cnv" in captured.out
    assert "review the verification status" in captured.out


def test_shell_results_collects_active_source_outputs(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    (dataset / "assistant" / "reports").mkdir(parents=True)
    (dataset / "assistant" / "reports" / "autopilot_report_shell.md").write_text("shell report", encoding="utf-8")
    (dataset / "assistant" / "reports" / "report.html").write_text("<html></html>", encoding="utf-8")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    state = ShellState(active_path="demo_dataset")
    payload = _collect_results_for_state(state)

    assert payload is not None
    names = {item["name"] for item in payload["artifacts"]}
    assert "autopilot_report_shell.md" in names
    assert "report.html" not in names


def test_shell_result_artifact_uses_local_context_without_llm(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    report = dataset / "assistant" / "reports" / "autopilot_report_context.md"
    report.parent.mkdir(parents=True)
    report.write_text("# Report\n\nImportant finding from the result artifact.\n", encoding="utf-8")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    state = ShellState(active_path="demo_dataset", llm_provider="none")

    _ask_about_result_artifact(None, state, 1, "What should I do next?")

    prompt = state.chat_history[-2]["content"]
    response = state.chat_history[-1]["content"]
    assert prompt.startswith("Liquid Agent result follow-up context.")
    assert "autopilot_report_context.md" in prompt
    assert "Important finding from the result artifact" not in prompt
    assert "Important finding from the result artifact" in response
    assert "What should I do next?" in prompt
    assert "Selected result" in response
    assert "Important finding from the result artifact" in response


def test_shell_result_artifact_uses_chat_when_llm_enabled(monkeypatch, tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    report = dataset / "assistant" / "reports" / "autopilot_report_context.md"
    report.parent.mkdir(parents=True)
    report.write_text("# Report\n\nImportant finding from the result artifact.\n", encoding="utf-8")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))

    class FakeClient:
        enabled = True
        provider = "gemini"
        model = "gemini-test"
        base_url = None
        model_path = None

        def complete(self, _prompt: str) -> str:
            return "LLM artifact interpretation"

        def status(self) -> dict[str, object]:
            return {"enabled": True, "provider": self.provider, "model": self.model}

    monkeypatch.setattr("liquidbiopsy_agent.shell.LLMClient", lambda **_kwargs: FakeClient())
    state = ShellState(active_path="demo_dataset", llm_provider="gemini")

    _ask_about_result_artifact(None, state, 1, "What should I do next?")

    assert "LLM artifact interpretation" in state.chat_history[-1]["content"]

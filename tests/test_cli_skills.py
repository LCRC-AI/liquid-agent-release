from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from liquidbiopsy_agent.cli import cmd_skills, parse_args


def _run_cmd_skills(args: argparse.Namespace, capsys) -> tuple[int, str, str]:
    code = cmd_skills(args)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_cli_parser_exposes_skills_command(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["liquid-agent", "skills", "context", "methylation", "--json"])

    args = parse_args()

    assert args.command == "skills"
    assert args.skills_action == "context"
    assert args.query == ["methylation"]
    assert args.json is True


def test_cli_help_uses_user_facing_program_name(monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", ["liquid-agent", "skills", "--help"])

    try:
        parse_args()
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("expected --help to exit")

    captured = capsys.readouterr()
    assert "usage: liquid-agent skills" in captured.out
    assert "usage: cli.py" not in captured.out


def test_cli_parser_accepts_topic_alias_for_skill_domains(monkeypatch) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "liquid-agent",
            "skills",
            "preference",
            "Show",
            "QC",
            "first.",
            "--topic",
            "fragmentomics",
            "--domain",
            "quality-control",
            "--json",
        ],
    )

    args = parse_args()

    assert args.command == "skills"
    assert args.skills_action == "preference"
    assert args.note == ["Show", "QC", "first."]
    assert args.domain == ["fragmentomics", "quality-control"]
    assert args.json is True


def test_cli_parser_accepts_explicit_note_flag_for_skill_memory(monkeypatch) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "liquid-agent",
            "skills",
            "remember",
            "--topic",
            "fragmentomics",
            "--note",
            "Inspect fragment length QC before interpreting separation.",
            "--memory-type",
            "personal",
            "--json",
        ],
    )

    args = parse_args()

    assert args.command == "skills"
    assert args.skills_action == "remember"
    assert args.note == []
    assert args.note_option == "Inspect fragment length QC before interpreting separation."
    assert args.memory_type == "personal"
    assert args.domain == ["fragmentomics"]
    assert args.json is True


def test_cli_skills_remember_memory_type_personal_routes_to_user_preferences(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))

    args = argparse.Namespace(
        skills_action="remember",
        note=[],
        note_option="Keep investor demos concise and show figures before tables.",
        memory_type="personal",
        domain=["personal preference"],
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
        json=True,
    )

    code, out, err = _run_cmd_skills(args, capsys)

    assert code == 0
    assert err == ""
    assert json.loads(out)["skill_id"] == "user-workflow-preferences"


def test_cli_skills_ingest_rejects_empty_source(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))
    args = argparse.Namespace(
        skills_action="ingest",
        source="  ",
        title=None,
        skill_id=None,
        domain=None,
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
        json=True,
    )

    code, out, err = _run_cmd_skills(args, capsys)

    assert code == 1
    assert out == ""
    assert "skills ingest <path_or_url>" in err


def test_cli_skills_ingest_remember_preference_and_context(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))
    note = tmp_path / "fragmentomics-note.md"
    note.write_text(
        "cfDNA fragmentomics workflows should inspect fragment length QC, copy-number artifacts, "
        "and cohort labels before interpreting exploratory separation.",
        encoding="utf-8",
    )

    ingest_args = argparse.Namespace(
        skills_action="ingest",
        source=str(note),
        title="Fragmentomics Demo Practice",
        skill_id="fragmentomics-demo-practice",
        domain=["fragmentomics", "quality control"],
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
        json=True,
    )
    code, out, err = _run_cmd_skills(ingest_args, capsys)
    payload = json.loads(out)
    assert code == 0
    assert err == ""
    assert payload["skill_id"] == "fragmentomics-demo-practice"
    assert payload["used_llm"] is False

    remember_args = argparse.Namespace(
        skills_action="remember",
        note=["Inspect", "metadata", "labels", "before", "projection", "plots."],
        domain=["professional practice"],
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
        json=True,
    )
    code, out, _err = _run_cmd_skills(remember_args, capsys)
    assert code == 0
    assert json.loads(out)["skill_id"] == "professional-practice-notes"

    preference_args = argparse.Namespace(
        skills_action="preference",
        note=["Show", "figures", "before", "long", "tables."],
        domain=["personal preference"],
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
        json=True,
    )
    code, out, _err = _run_cmd_skills(preference_args, capsys)
    assert code == 0
    assert json.loads(out)["skill_id"] == "user-workflow-preferences"

    list_args = argparse.Namespace(skills_action="list", json=True)
    code, out, _err = _run_cmd_skills(list_args, capsys)
    library = json.loads(out)
    assert code == 0
    assert library["user_count"] == 3
    assert {"fragmentomics-demo-practice", "professional-practice-notes", "user-workflow-preferences"} <= {
        item["skill_id"] for item in library["skills"]
    }

    context_args = argparse.Namespace(skills_action="context", query=["fragmentomics", "projection"], limit=4000, max_docs=6, json=True)
    code, out, _err = _run_cmd_skills(context_args, capsys)
    context = json.loads(out)
    assert code == 0
    assert "Fragmentomics Demo Practice" in context["context"]
    assert "Professional Practice Notes" in context["context"]


def test_cli_skills_show_and_missing_skill(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))
    remember_args = argparse.Namespace(
        skills_action="remember",
        note=["Prefer", "raw-signal", "QC", "before", "interpretation."],
        domain=None,
        llm_provider="none",
        llm_model=None,
        llm_base_url=None,
        llm_model_path=None,
        json=False,
    )
    assert cmd_skills(remember_args) == 0
    capsys.readouterr()

    show_args = argparse.Namespace(skills_action="show", skill_id="professional-practice-notes", json=True)
    code, out, _err = _run_cmd_skills(show_args, capsys)
    payload = json.loads(out)
    assert code == 0
    assert payload["skill_id"] == "professional-practice-notes"
    assert "raw-signal QC" in payload["body"]

    missing_args = argparse.Namespace(skills_action="show", skill_id="missing-skill", json=True)
    code, _out, err = _run_cmd_skills(missing_args, capsys)
    assert code == 1
    assert "Skill not found" in err

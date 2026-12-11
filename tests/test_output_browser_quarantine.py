"""Failed-attempt evidence stays local without masquerading as Web Results."""
import pytest

from liquidbiopsy_agent.web.output_browser import _is_agent_result_artifact, collect_results


def test_results_hide_quarantined_run_but_keep_completed_history_and_audit(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    source = tmp_path / "atlas_source"
    source.mkdir()
    completed = source / "analysis" / "methods" / "size_completed"
    earlier = source / "analysis" / "methods" / "size_earlier"
    failed = source / "assistant" / "rollback" / "failed_attempt" / "size_failed"
    ledger = source / "assistant" / "ledger"
    files = []
    for directory in (completed, earlier, failed):
        directory.mkdir(parents=True)
        for name in ("report.md", "components.csv", "curves.csv", "summary.json", "size_fit.png"):
            path = directory / name
            path.write_bytes(b"Retained local evidence\n")
            files.append(path)
    ledger.mkdir(parents=True)
    audit = ledger / "run_001.json"
    audit.write_text('{"status":"completed_with_skips"}')
    files.append(audit)
    before = {path: path.read_bytes() for path in files}

    payload = collect_results(dataset_path=str(source))
    paths = {item["path"] for item in payload["artifacts"]}

    assert not any("assistant/rollback/" in path for path in paths)
    assert paths == {str(path.relative_to(tmp_path)) for path in files if not path.is_relative_to(failed)}
    assert all(before[path] == path.read_bytes() for path in files)


@pytest.mark.parametrize("relative, expected", [
    ("assistant/rollback/failed/report.md", False),
    ("assistant/rollback/failed/analysis/size_fit.png", False),
    ("nested/Assistant/Rollback/failed/components.csv", False),
    ("analysis/rollback/report.md", True),
    ("assistant/reports/rollback_notes.md", True),
])
def test_quarantine_matches_only_the_owned_assistant_rollback_subtree(tmp_path, relative, expected):
    path = tmp_path / relative
    path.parent.mkdir(parents=True)
    path.write_text("Local evidence remains unchanged.")
    assert _is_agent_result_artifact(path, tmp_path) is expected


def test_external_workspace_under_hidden_ancestor_has_relative_display_scope(tmp_path, monkeypatch):
    data_root = tmp_path / "configured_data"
    data_root.mkdir()
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    workspace = tmp_path / ".codex" / "outputs" / "workspace"
    report = workspace / "assistant" / "reports" / "autopilot_report_scientific.md"
    report.parent.mkdir(parents=True)
    report.write_text("# Engineering fixture\nNot scientific acceptance evidence.\n")
    for relative in ("assistant/.private/report.md", "assistant/rollback/run/report.md", "analysis/inputs/report.md"):
        excluded = workspace / relative
        excluded.parent.mkdir(parents=True)
        excluded.write_text("Retained local diagnostic or input fixture.\n")

    payload = collect_results(dataset_path=str(workspace))

    assert len(payload["artifacts"]) == 1
    artifact = payload["artifacts"][0]
    assert artifact["path"] == str(report.resolve())
    assert artifact["dataset_relative_path"] == "assistant/reports/autopilot_report_scientific.md"
    assert artifact["id"].startswith("artifact:")

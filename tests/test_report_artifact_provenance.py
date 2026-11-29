"""Persistent report relationships disclose handles, never local file content."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest

from liquidbiopsy_agent.agent import privacy
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
from liquidbiopsy_agent.shell import ShellState


@pytest.fixture
def published(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    for key, folder in [
        ("LIQUIDBIOPSY_CONFIG_DIR", "config"),
        ("LIQUID_BIOPSY_DATA_ROOT", "data"),
        ("LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT", "outputs"),
        ("LIQUID_BIOPSY_TASK_STATE_ROOT", "state"),
        ("LIQUID_BIOPSY_SKILLS_ROOT", "skills"),
        ("LIQUID_AGENT_USER_MEMORY_ROOT", "memory"),
    ]:
        monkeypatch.setenv(key, str(root / folder))
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    for key in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "LIQUIDBIOPSY_LLM_API_KEY"):
        monkeypatch.setenv(key, "")
    source = root / "data" / "source-private-name"
    qc = source / "analysis" / "QC"
    qc.mkdir(parents=True)
    table = qc / "sample_qc.csv"
    table.write_text("sample,total_count\nPRIVATE-PARTICIPANT,10\nSECOND-PARTICIPANT,20\n")
    figure = qc / "projection.png"
    figure.write_bytes(b"LOCAL-IMAGE-BYTES-DO-NOT-SEND")
    tools = ScientificTools(
        state=ShellState(active_path=str(source)), graph=None, thread_id="report-provenance",
        emit=lambda event: None, cancel_event=threading.Event(), artifacts=[str(table), str(figure)],
    )
    result = tools.call("publish_report", {
        "title": "LOCAL-REPORT-TITLE-DO-NOT-SEND",
        "findings": ["LOCAL-REPORT-FINDING-DO-NOT-SEND"],
        "limitations": ["A synthetic unit fixture, not a clinical result."],
        "artifact_ids": [privacy.artifact_id(table), privacy.artifact_id(figure)],
    })
    return source, table, figure, Path(result["report_path"]), tools


def test_report_relationship_survives_controller_restart_without_content_disclosure(published, tmp_path):
    source, table, figure, report, tools = published
    sidecar = privacy.report_provenance_path(report)
    assert sidecar.is_file()
    assert str(sidecar) not in tools.artifacts
    receipt = json.loads(sidecar.read_text())
    expected = [privacy.artifact_id(table), privacy.artifact_id(figure)]
    assert receipt == {
        "schema": privacy.REPORT_PROVENANCE_SCHEMA,
        "report_id": privacy.artifact_id(report),
        "embedded_artifact_ids": expected,
    }
    # Re-create the bridge and gateway from disk, with no publication tool output.
    saved = tmp_path / "registered-artifacts.json"
    saved.write_text(json.dumps(sorted(tools.artifacts)))
    restarted = ScientificTools(
        state=ShellState(active_path=str(source)), graph=None, thread_id="report-provenance",
        emit=lambda event: None, cancel_event=threading.Event(), artifacts=json.loads(saved.read_text()),
    )
    read = restarted.call("read_artifact", {"path": privacy.artifact_id(report)})
    assert read["summary_available"] is False and read["records_disclosed"] is False
    assert read["embedded_artifact_ids"] == expected
    assert read["embedded_result_group_ids"] == [privacy.artifact_id(table.parent)]
    assert read["result_group_id"] != read["embedded_result_group_ids"][0]
    gateway = privacy.PrivacyGateway()
    listing = gateway.tool_result("list_results", restarted.call("list_results", {}), artifacts=restarted.artifacts)
    listed = next(item for item in listing["registered_artifacts"] if item["id"] == privacy.artifact_id(report))
    assert listed["embedded_artifact_ids"] == expected
    assert listed["embedded_result_group_ids"] == read["embedded_result_group_ids"]
    assert len(listing["registered_artifacts"]) == 3, "The sidecar must not become a user artifact."
    disclosed = json.dumps([receipt, read, listing])
    for local_only in (str(source), report.name, table.name, figure.name, "PRIVATE-PARTICIPANT",
                       "LOCAL-REPORT-TITLE-DO-NOT-SEND", "LOCAL-REPORT-FINDING-DO-NOT-SEND",
                       "LOCAL-IMAGE-BYTES-DO-NOT-SEND"):
        assert local_only not in disclosed


def test_legacy_report_has_no_guessed_relationship(published):
    _, _, _, report, tools = published
    privacy.report_provenance_path(report).unlink()
    # Even real Markdown figure links are not reverse-inferred as provenance.
    assert "projection.png" in report.read_text()
    read = tools.call("read_artifact", {"path": privacy.artifact_id(report)})
    assert "embedded_artifact_ids" not in read
    assert read["summary_available"] is False and read["records_disclosed"] is False


@pytest.mark.parametrize("corruption", [
    "wrong-schema", "wrong-report", "unregistered-id", "raw-path-id", "extra-path",
    "duplicate", "too-many", "not-json", "oversized",
])
def test_invalid_receipts_fail_closed_without_broadening_artifact_access(published, tmp_path, corruption):
    _, table, _, report, tools = published
    sidecar = privacy.report_provenance_path(report)
    value = json.loads(sidecar.read_text())
    foreign = tmp_path / "unregistered-private.csv"
    foreign.write_text("PRIVATE-FOREIGN-FILE-DO-NOT-OPEN")
    if corruption == "wrong-schema": value["schema"] = "untrusted"
    elif corruption == "wrong-report": value["report_id"] = privacy.artifact_id(foreign)
    elif corruption == "unregistered-id": value["embedded_artifact_ids"] = [privacy.artifact_id(foreign)]
    elif corruption == "raw-path-id": value["embedded_artifact_ids"] = [str(foreign)]
    elif corruption == "extra-path": value["artifact_path"] = str(foreign)
    elif corruption == "duplicate": value["embedded_artifact_ids"] = [privacy.artifact_id(table)] * 2
    elif corruption == "too-many": value["embedded_artifact_ids"] = [privacy.artifact_id(table)] * 25
    sidecar.write_text("not JSON" if corruption == "not-json" else " " * 65537 if corruption == "oversized" else json.dumps(value))
    read = tools.call("read_artifact", {"path": privacy.artifact_id(report)})
    assert "embedded_artifact_ids" not in read
    assert "PRIVATE-FOREIGN-FILE" not in json.dumps(read) and str(foreign) not in json.dumps(read)
    with pytest.raises(ValueError, match="registered artifact"):
        tools.call("read_artifact", {"path": privacy.artifact_id(foreign)})


def test_sidecar_symlink_never_opens_an_external_target(published, tmp_path, monkeypatch):
    _, _, _, report, tools = published
    sidecar = privacy.report_provenance_path(report)
    external = tmp_path / "private-external.json"
    external.write_text(sidecar.read_text())
    sidecar.unlink()
    try: sidecar.symlink_to(external)
    except OSError: pytest.skip("Symlinks unavailable on this platform")
    opened = []
    original = os.open
    def tracked_open(path, flags, *args, **kwargs):
        opened.append(Path(path))
        return original(path, flags, *args, **kwargs)
    monkeypatch.setattr(privacy.os, "open", tracked_open)
    read = tools.call("read_artifact", {"path": privacy.artifact_id(report)})
    assert "embedded_artifact_ids" not in read
    assert sidecar not in opened and external not in opened


def test_relationship_requires_the_current_registered_scope(published):
    _, table, _, report, tools = published
    assert "embedded_artifact_ids" not in privacy.artifact_metadata(report)
    # A missing embedded reference invalidates the whole relationship, not its
    # ownership rule; never expose a foreign ID because it exists in a receipt.
    restricted = {str(report), str(table)}
    assert "embedded_artifact_ids" not in privacy.artifact_metadata(report, registered_artifacts=restricted)
    assert privacy.artifact_metadata(report, registered_artifacts=tools.artifacts)["embedded_artifact_ids"]

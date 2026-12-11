"""Actual source selection and bounded readback through the scientific controller."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import threading

import pytest


@pytest.fixture(scope="module")
def fixture_builder():
    path = Path(__file__).resolve().parents[1] / "scripts/upgrade_live_skill_fixtures.py"
    spec = importlib.util.spec_from_file_location("shared_intake_fixtures", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def hashes(root):
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in root.rglob("*") if path.is_file()}


def controller(source, **options):
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.shell import ShellState
    return ScientificTools(state=ShellState(active_path=str(source), **options), graph=None,
        thread_id="source-intake-owner", emit=lambda _: None, cancel_event=threading.Event())


@pytest.mark.parametrize("case_id,role", [
    ("upgrade-s01-targeted-cfrna-intake", "capture_panel"),
    ("upgrade-s02-multi-mark-hierarchy", "mark_hierarchy"),
    ("upgrade-s03-mrd-design-contract", "mrd_design_metadata"),
    ("upgrade-s05-platelet-material-qc", "platelet_handling_metadata"),
    ("upgrade-s07-breakend-identifiability", "breakend_metadata"),
    ("upgrade-s08-paired-fluid-context", "paired_fluid_metadata"),
])
def test_actual_attached_metadata_is_visible_without_analysis_or_source_mutation(
        tmp_path, fixture_builder, case_id, role):
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway
    from liquidbiopsy_agent.methods.intake_review import review_source_intake
    source = tmp_path / "source"
    fixture_builder.build({"id": case_id}, source, Path(__file__).resolve().parents[1])
    before = hashes(source)
    with conversation_scope("source-intake-owner"):
        tool = controller(source)
        output = tool.call("inspect_workspace", {"goal": "Review the supplied metadata; do not run analysis."})
        expected = review_source_intake(source)
        assert output["evidence"]["source_intake_review"] == expected
        safe = PrivacyGateway().tool_result("inspect_workspace", output, artifacts=[])
        review = next(row for row in safe["evidence"]["source_intake_review"]["reviews"] if row["role"] == role)
        assert review["row_count"] > 0
        assert safe["evidence"]["source_intake_review"]["analysis_started"] is False
        assert tool.runs == [] and not tool.reports and not tool.state.assistant_plan
        assert hashes(source) == before
        wire = json.dumps(safe, allow_nan=False)
        assert str(source) not in wire and "DEMO_" not in wire
        assert not list(source.glob("*.assay.json")) and not (source / "analysis").exists()


def test_only_selected_attachment_is_reviewed_and_reading_survives_finalizing(tmp_path, fixture_builder):
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    first, second = tmp_path / "first", tmp_path / "second"
    fixture_builder.build({"id": "upgrade-s03-mrd-design-contract"}, first, tmp_path)
    fixture_builder.build({"id": "upgrade-s07-breakend-identifiability"}, second, tmp_path)
    before = (hashes(first), hashes(second))
    with conversation_scope("source-intake-owner"):
        tool = controller(first, data_sources=[{"path": str(first)}, {"path": str(second)}])
        tool.finalizing = True
        output = tool.call("inspect_workspace", {"source_index": 1})
        roles = {row["role"] for row in output["evidence"]["source_intake_review"]["reviews"]}
        assert roles == {"breakend_metadata"}
        assert output["source_index"] == 1 and not tool.runs
        assert before == (hashes(first), hashes(second))


def test_single_file_attachment_does_not_scan_unattached_parent_tables(tmp_path, fixture_builder):
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    source = tmp_path / "source"
    fixture_builder.build({"id": "upgrade-s03-mrd-design-contract"}, source, tmp_path)
    attached = source / "ordinary.txt"
    attached.write_text("Only this file is attached.\n")
    before = hashes(source)
    with conversation_scope("source-intake-owner"):
        tool = controller(attached)
        output = tool.call("inspect_workspace", {})
        review = output["evidence"]["source_intake_review"]
        assert review["status"] == "source_unavailable" and not review["reviews"]
        assert before == hashes(source) and not tool.runs


def test_prediction_contract_early_return_preserves_independent_metadata_review(tmp_path, fixture_builder):
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway
    from liquidbiopsy_agent.analysis.prediction_study import PredictionStudy
    source = tmp_path / "source"
    fixture_builder.build({"id": "upgrade-s03-mrd-design-contract"}, source, tmp_path)
    spec = PredictionStudy(assay="cell-free-rna", value_kind="raw_counts",
        train_features="missing_train.csv", validation_features="missing_validation.csv",
        train_metadata="missing_train_metadata.csv", validation_metadata="missing_validation_metadata.csv",
        split_description="Declared research split, actual input tables still unavailable.",
        preprocessing_provenance="Unvalidated fixture declaration; not a completed study.",
        limitations=["No input or clinical validation."])
    (source / "prediction.json").write_text(spec.model_dump_json())
    before = hashes(source)
    with conversation_scope("source-intake-owner"):
        tool = controller(source)
        output = tool.call("inspect_workspace", {})
        assert output["prediction_tools_available"] and output["tasks"] == []
        assert output["evidence"]["prediction_studies"][0]["validated"] is False
        safe = PrivacyGateway().tool_result("inspect_workspace", output, artifacts=[])
        design = next(row for row in safe["evidence"]["source_intake_review"]["reviews"] if row["role"] == "mrd_design_metadata")
        assert design["plasma_volume_supplied"] and design["recovery_efficiency_missing"]
        assert before == hashes(source) and not tool.runs


def test_cancel_before_inspection_has_no_scan_or_job(tmp_path, monkeypatch):
    from liquidbiopsy_agent.methods import intake_review
    tool = controller(tmp_path)
    tool.cancel_event.set()
    monkeypatch.setattr(intake_review, "review_source_intake", lambda *_a, **_kw: pytest.fail("cancelled source was scanned"))
    with pytest.raises(InterruptedError):
        tool.call("inspect_workspace", {})
    assert not tool.runs

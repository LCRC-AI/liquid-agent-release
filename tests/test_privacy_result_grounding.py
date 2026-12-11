"""Bind aggregate interpretation to the exact completed scientific result."""
import hashlib
import json
from pathlib import Path

import pytest

from liquidbiopsy_agent.agent.privacy import (
    PrivacyGateway, artifact_id, artifact_metadata, method_contract_diagnostic,
    scientific_method_diagnostics, summarize_artifact,
)


CANARY = "PRIVATE_PAIR_PATIENT_CONDITION"


def completed_group(root, task="method_multiomics_0123456789abcdef", accuracy=.2222222222222222):
    root.mkdir()
    summary = root / "summary.json"
    summary.write_text(json.dumps({"method_id": "multiomics_supervised_integration", "validation_level": "V1",
        "training_pairs": 26, "paired_rows": 35, "view_count": 2, "component_count": 2,
        "evaluation": {"scope": "held_out", "accuracy": accuracy, "balanced_accuracy": 1 / 3,
                       "unclassified_count": 5, "classes_with_labels": [CANARY]},
        "pairing": {CANARY: CANARY}}))
    audit = root / "pairing_audit.json"
    audit.write_text(json.dumps({CANARY: {"sample_id": CANARY, "condition": CANARY}}))
    receipt = {"task_key": task, "files": [
        {"name": path.name, "bytes": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for path in (summary, audit)], "input_contract": {"path": CANARY, "sha256": "a" * 64}}
    (root / "method_completion.json").write_text(json.dumps(receipt))
    return summary, audit


def test_exact_current_aggregate_is_discoverable_from_private_audit_not_older_run(tmp_path):
    old = completed_group(tmp_path / "old", "method_multiomics_fedcba9876543210", accuracy=0)
    current = completed_group(tmp_path / "current")
    registered = [str(p) for p in (*old, *current)]
    entries = PrivacyGateway().tool_result("list_results", {}, artifacts=registered)["registered_artifacts"]
    current_audit = next(item for item in entries if item["id"] == artifact_id(current[1]))
    assert current_audit["aggregate_summary_artifact_id"] == artifact_id(current[0])
    assert current_audit["task_key"] == "method_multiomics_0123456789abcdef"
    assert current_audit["result_group_id"] != artifact_id(old[0].parent)
    assert "not aggregate model performance" in current_audit["role"]
    audit = summarize_artifact(current[1], registered_artifacts=registered)
    assert not audit["summary_available"] and "Do not borrow numbers" in audit["next_action"]
    measured = summarize_artifact(current[0], registered_artifacts=registered)
    assert measured["summary"]["evaluation"]["accuracy"] == pytest.approx(2 / 9)
    assert measured["summary"]["evaluation"]["unclassified_count"] == 5
    assert "evaluation summary" in measured["role"]
    assert measured["aggregate_summary_artifact_id"] == measured["id"]
    assert all(secret not in json.dumps((entries, audit, measured)) for secret in (CANARY, str(tmp_path)))


@pytest.mark.parametrize("defect", ["unregistered_summary", "unregistered_audit", "changed_summary", "foreign_task", "missing_entry", "duplicate_entry", "symlink_receipt", "oversized_receipt"])
def test_no_unverified_or_foreign_aggregate_binding(tmp_path, defect):
    summary, audit = completed_group(tmp_path / "current")
    registered = [str(summary), str(audit)]
    sidecar = summary.parent / "method_completion.json"
    receipt = json.loads(sidecar.read_text())
    if defect == "unregistered_summary":
        registered.remove(str(summary))
    elif defect == "unregistered_audit":
        registered.remove(str(audit))
    elif defect == "changed_summary":
        summary.write_text(summary.read_text() + " ")
    elif defect == "foreign_task":
        receipt["task_key"] = "assay_qc_0123456789abcdef"
    elif defect == "missing_entry":
        receipt["files"].pop()
    elif defect == "duplicate_entry":
        receipt["files"].append(receipt["files"][0])
    elif defect == "symlink_receipt":
        foreign = tmp_path / "foreign.json"
        sidecar.rename(foreign)
        sidecar.symlink_to(foreign)
    elif defect == "oversized_receipt":
        sidecar.write_text(" " * 64001)
    if defect in {"foreign_task", "missing_entry", "duplicate_entry"}:
        sidecar.write_text(json.dumps(receipt))
    metadata = artifact_metadata(audit, registered_artifacts=registered)
    assert "aggregate_summary_artifact_id" not in metadata and "task_key" not in metadata
    assert CANARY not in json.dumps(metadata)


@pytest.mark.parametrize("method", ["multiomics_factor_model", "multiomics_supervised_integration"])
def test_real_numerical_outputs_and_completion_receipt_bind_aggregate_without_records(tmp_path, method):
    from test_multiomics_task_integration import source
    from liquidbiopsy_agent.analysis.multiomics_task_adapter import stage_multiomics_contract, multiomics_task_specs, run_multiomics_task
    from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion

    spec, original = source(tmp_path / "source", method)
    owner = tmp_path / "owned"
    staged = stage_multiomics_contract(original.parent, owner, spec)
    manifest = Path(staged["manifest_path"])
    task = multiomics_task_specs(manifest, owner)[0]
    result = run_multiomics_task(**task["parameters"])
    write_method_completion(task["key"], result, manifest_path=manifest, workspace=owner)
    root = Path(result["output_dir"])
    registered = result["generated_files"]
    audit = summarize_artifact(root / "pairing_audit.json", registered_artifacts=registered)
    actual = json.loads((root / "summary.json").read_text())
    measured = summarize_artifact(root / "summary.json", registered_artifacts=registered)
    assert audit["aggregate_summary_artifact_id"] == measured["id"]
    assert audit["task_key"] == measured["task_key"] == task["key"]
    assert measured["summary"]["training_pairs"] == actual["training_pairs"] == 12
    assert measured["summary"]["evaluation_scope"] == actual["evaluation"]["scope"]
    for key in ("accuracy", "balanced_accuracy", "unclassified_count", "converged"):
        if key in actual["evaluation"]:
            assert measured["summary"]["evaluation"][key] == actual["evaluation"][key]
    wire = json.dumps((audit, measured))
    assert all(private not in wire for private in (str(owner), "p00", "patient-0", "classes_with_labels", "input_contract"))


def test_zero_completed_tasks_are_not_presented_as_new_scientific_findings(tmp_path):
    earlier = tmp_path / "earlier_report.md"
    earlier.write_text(CANARY)
    output = {"completion_status": "completed_with_skips", "executed_task_count": 0, "failed_task_count": 1,
              "last_result": {"success": False, "failure": {"message": CANARY, "category": CANARY}},
              "generated_files": [str(earlier)]}
    safe = PrivacyGateway().tool_result("run_analysis", output, artifacts=[str(earlier)])
    assert safe["failed_task_count"] == 1 and safe["new_scientific_results_available"] is False
    assert "No scientific task completed" in safe["next_action"]
    assert "not fitted-model nonestimability" in safe["next_action"]
    assert CANARY not in json.dumps(safe) and str(earlier) not in json.dumps(safe)


def test_contrast_diagnostic_only_discloses_allowlisted_counts_and_fixed_guidance():
    code = "contrast_condition_coverage_mismatch"
    details = {"declared_condition_count": 3, "contrast_count": 3, "mismatched_contrast_count": 2,
               "conditions": [CANARY], "raw_error": CANARY, "patient_id": CANARY}
    safe = method_contract_diagnostic(code, details)
    assert safe["diagnostic_details"] == {key: details[key] for key in (
        "declared_condition_count", "contrast_count", "mismatched_contrast_count")}
    assert "zero weights" in safe["next_action"] and "not fitted-model nonestimability" in safe["next_action"]
    diagnostic = scientific_method_diagnostics({"scientific_method_contracts": [{
        "schema": "scientific_method_diagnostic.v1", "status": "invalid", "execution_ready": False,
        "method_id": "proteomics_feature_statistics", "diagnostic_code": code,
        "diagnostic_details": details, "error": CANARY, "manifest": CANARY}]})[0]
    assert diagnostic["diagnostic_details"] == safe["diagnostic_details"]
    assert "task_key" not in diagnostic and CANARY not in json.dumps(diagnostic)
    assert method_contract_diagnostic(CANARY, details) == {}

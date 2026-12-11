"""Verify owned snapshots, bounded execution and scientific branch refusal."""
from hashlib import sha256
import json
from pathlib import Path
from threading import Event

import pandas as pd
import pytest

from liquidbiopsy_agent.analysis.proteomics_task_adapter import (
    ProteomicsStatisticsManifest, ProteomicsContractError, read_proteomics_manifest, stage_proteomics_contract,
    run_proteomics_statistics, proteomics_task_specs,
)


def source(root):
    root.mkdir()
    rows = []
    for protein in ("P1", "P2"):
        for i, value in enumerate((10, 12, 16, 18)):
            for feature in range(2):
                rows.append({"ProteinName": protein, "PeptideSequence": protein + str(feature),
                    "PrecursorCharge": 2, "FragmentIon": None, "ProductCharge": None,
                    "IsotopeLabelType": "L", "Condition": "A" if i < 2 else "B",
                    "BioReplicate": "subject" + str(i), "Run": "run" + str(i),
                    "Intensity": 2.0 ** (value + feature * 2 + (i % 2 if protein == "P2" else 0))})
    table = pd.DataFrame(rows)
    table.to_csv(root / "features.tsv", index=False, sep="\t")
    spec = ProteomicsStatisticsManifest(specimen_type="plasma", assay_protocol="Synthetic MaxQuant feature-level fixture",
        profile="dda_maxquant", input_format="canonical", files={"features": "features.tsv"},
        normalization="none", contrasts={"B-A": {"A": -1.0, "B": 1.0}}, synthetic=True)
    path = root / "input.method.json"
    path.write_text(spec.model_dump_json(indent=2))
    return spec, path


def advanced_source(root, *, design="paired", missing_policy="complete_only", no_estimable=False):
    root.mkdir()
    rows = []
    for subject, (base, effect) in enumerate(zip((10., 20., 14., 18.), (-.5, 1.5, 3.5, 2.5))):
        for condition in ("A", "B"):
            for feature, shift in enumerate((0., 2., 3.5)):
                row = {"ProteinName": "P", "PeptideSequence": f"peptide{feature}", "PrecursorCharge": 2,
                    "FragmentIon": None, "ProductCharge": None, "IsotopeLabelType": "L", "Condition": condition,
                    "BioReplicate": f"000{subject}", "Run": f"{subject}_{condition}",
                    "Intensity": None if no_estimable and condition == "B" else 2. ** (base + shift + (effect if condition == "B" else 0))}
                if design == "time_course":
                    row["Time"] = 0. if condition == "A" else 15.
                rows.append(row)
    pd.DataFrame(rows).to_csv(root / "features.tsv", index=False, sep="\t")
    spec = ProteomicsStatisticsManifest(specimen_type="plasma", assay_protocol="Explicit synthetic repeated-design engineering fixture",
        profile="dda_maxquant", input_format="canonical", files={"features": "features.tsv"},
        normalization="none", contrasts={"B-A": {"A": -1., "B": 1.}}, synthetic=True,
        design=design, time_unit="minutes" if design == "time_course" else None, missing_policy=missing_policy)
    path = root / "input.method.json"
    path.write_text(spec.model_dump_json(indent=2))
    return spec, path


@pytest.mark.parametrize("design", ["paired", "time_course"])
def test_explicit_repeated_design_keeps_numeric_string_patient_ids_and_actual_progress(tmp_path, design):
    spec, original = advanced_source(tmp_path / "source", design=design)
    receipt = stage_proteomics_contract(original.parent, tmp_path / "owned", spec)
    progress = []
    result = run_proteomics_statistics(receipt["manifest_path"], tmp_path / "result", progress_callback=progress.append)
    summary = json.loads((Path(result["output_dir"]) / "summary.json").read_text())
    assert summary["diagnostics"]["branch"] == design
    status = summary["diagnostics"]["branch_status"][design]
    assert "Submitted assays V1, not reference-compared" in status
    assert "sharper" in status and "original-default strict p/q failures retained" in status
    assert "original lmer oracle pending" not in status
    assert "unequal-repeat original pipeline/model correspondence remains unverified" in summary["diagnostics"]["branch_status"]["unbalanced_technical_repeats"]
    assert summary["scoped_method_correspondence"]["default_pipeline_cases_passed"] == 8
    assert summary["scoped_method_correspondence"]["sharper_original_model_cases_passed"] == 2
    assert result["scientific_result_available"] and result["execution_state"] == "complete"
    assert summary["diagnostics"]["run_annotation"][0]["BioReplicate"].startswith("000")
    contrast = pd.read_csv(Path(result["output_dir"]) / "contrasts.csv").iloc[0]
    assert contrast.log2FC == pytest.approx(1.75, abs=1e-8) and contrast.DF == 3
    assert any("completed" in event for event in progress)
    assert (Path(result["output_dir"]) / "feature_availability_qc.csv").is_file()
    if design == "time_course":
        assert summary["diagnostics"]["time_model"] == "categorical GROUP; no continuous slope"
        assert summary["diagnostics"]["time_unit"] == "minutes"


def three_condition_source(root, *, design="time_course"):
    spec, manifest = advanced_source(root, design=design)
    table = pd.read_csv(root / "features.tsv", sep="\t", dtype={"BioReplicate": str, "Run": str})
    third = table.loc[table.Condition == "B"].copy()
    baseline = table.loc[table.Condition == "A", "Intensity"].to_numpy()
    third["Intensity"] = third.Intensity.to_numpy() ** 2 / baseline
    third["Condition"] = "C"
    third["Run"] = third.Run.str.replace("_B", "_C", regex=False)
    if design == "time_course":
        third["Time"] = 30.
    pd.concat([table, third], ignore_index=True).to_csv(root / "features.tsv", sep="\t", index=False)
    spec = ProteomicsStatisticsManifest.model_validate({**spec.model_dump(), "contrasts": {
        "B-A": {"A": -1., "B": 1., "C": 0.},
        "C-A": {"A": -1., "B": 0., "C": 1.},
        "C-B": {"A": 0., "B": -1., "C": 1.},
    }})
    manifest.write_text(spec.model_dump_json(indent=2))
    return spec, manifest


@pytest.mark.parametrize("design", ["paired", "time_course"])
@pytest.mark.parametrize("wrong_coverage", ["missing_zero", "unknown_condition"])
def test_contrast_coverage_blocks_configuration_and_readiness_without_fitting(tmp_path, monkeypatch, design, wrong_coverage):
    from liquidbiopsy_agent.analysis import proteomics_feature_statistics as numerical
    from liquidbiopsy_agent.agent import data_state
    from liquidbiopsy_agent.agent.assistant import scan_project_profile
    from liquidbiopsy_agent.agent.privacy import workspace_summary

    spec, manifest = three_condition_source(tmp_path / "source", design=design)
    weights = {"A": -1., "B": 1.}
    if wrong_coverage == "unknown_condition":
        weights["PRIVATE_UNKNOWN_CONDITION"] = 0.
    invalid = ProteomicsStatisticsManifest.model_validate({**spec.model_dump(), "contrasts": {"B-A": weights}})
    manifest.write_text(invalid.model_dump_json(indent=2))
    before = {p.name: p.read_bytes() for p in manifest.parent.iterdir()}
    def forbidden(*args, **kwargs):
        raise AssertionError("Configuration/readiness must not fit or normalize the assay")
    monkeypatch.setattr(numerical, "analyze_feature_table", forbidden)
    monkeypatch.setattr(numerical, "prepare_log_abundances", forbidden)
    with pytest.raises(ProteomicsContractError) as failure:
        stage_proteomics_contract(manifest.parent, tmp_path / "owned", invalid)
    assert failure.value.code == "contrast_condition_coverage_mismatch"
    assert failure.value.safe_details == {"declared_condition_count": 3, "contrast_count": 1, "mismatched_contrast_count": 1}
    assert "zero weights" in str(failure.value)
    assert "PRIVATE_UNKNOWN_CONDITION" not in str(failure.value)
    assert not (tmp_path / "owned").exists()
    task = proteomics_task_specs(manifest, manifest.parent)[0]
    assert not task["ready"] and task["key"].startswith("method_invalid_")
    assert task["parameters"]["diagnostic_code"] == failure.value.code
    evidence = {"scientific_method_contracts": data_state._method_contracts(scan_project_profile(manifest.parent))}
    diagnostic = evidence["scientific_method_contracts"][0]
    assert diagnostic["diagnostic_code"] == failure.value.code and "task_key" not in diagnostic
    safe = workspace_summary(evidence)["scientific_method_diagnostics"][0]
    assert safe["diagnostic_code"] == failure.value.code
    assert safe["diagnostic_details"] == failure.value.safe_details
    assert "PRIVATE_UNKNOWN_CONDITION" not in json.dumps(safe)
    assert {p.name: p.read_bytes() for p in manifest.parent.iterdir()} == before


@pytest.mark.parametrize("design", ["paired", "time_course"])
def test_explicit_zero_weight_three_condition_contrasts_remain_runnable(tmp_path, design):
    spec, original = three_condition_source(tmp_path / "source", design=design)
    before = (original.parent / "features.tsv").read_bytes()
    receipt = stage_proteomics_contract(original.parent, tmp_path / "owned", spec)
    manifest = Path(receipt["manifest_path"])
    frozen, _ = read_proteomics_manifest(manifest)
    assert frozen.contrasts == spec.contrasts
    assert proteomics_task_specs(manifest, tmp_path / "owned")[0]["ready"]
    result = run_proteomics_statistics(manifest, tmp_path / "result")
    summary = json.loads((Path(result["output_dir"]) / "summary.json").read_text())
    assert summary["execution_state"] == "complete" and summary["diagnostics"]["estimable_contrasts"] == 3
    output = pd.read_csv(Path(result["output_dir"]) / "contrasts.csv").set_index("Label")
    assert output.loc["B-A", "log2FC"] == pytest.approx(1.75, abs=1e-8)
    assert output.loc["C-A", "log2FC"] == pytest.approx(3.5, abs=1e-8)
    assert output.loc["C-B", "log2FC"] == pytest.approx(1.75, abs=1e-8)
    assert len(summary["diagnostics"]["run_annotation"]) == 12
    assert all(row["BioReplicate"].startswith("000") for row in summary["diagnostics"]["run_annotation"])
    assert (original.parent / "features.tsv").read_bytes() == before


def test_no_estimable_contrasts_are_diagnostic_only_not_successful_statistics(tmp_path):
    from liquidbiopsy_agent.agent.privacy import scientific_method_summary
    spec, path = advanced_source(tmp_path / "source", missing_policy="observed_only", no_estimable=True)
    result = run_proteomics_statistics(path, tmp_path / "result")
    summary = json.loads((Path(result["output_dir"]) / "summary.json").read_text())
    assert result["execution_state"] == "no_estimable_contrasts"
    assert not result["scientific_result_available"]
    safe = scientific_method_summary(summary)
    assert safe["execution_state"] == "no_estimable_contrasts" and safe["estimable_contrasts"] == 0
    assert "0000" not in json.dumps(safe) and "run_annotation" not in safe
    assert (Path(result["output_dir"]) / ".complete.json").is_file()


def test_time_and_technical_mixture_options_must_be_explicit_and_valid(tmp_path):
    spec, _ = source(tmp_path / "source")
    values = spec.model_dump()
    with pytest.raises(ValueError, match="time unit"):
        ProteomicsStatisticsManifest.model_validate({**values, "design": "time_course"})
    with pytest.raises(ValueError, match="independent injection"):
        ProteomicsStatisticsManifest.model_validate({**values, "design": "paired", "sample_scope": "controlled_mixture_validation"})
    with pytest.raises(ValueError, match="Time units"):
        ProteomicsStatisticsManifest.model_validate({**values, "time_unit": "minutes"})


def test_actual_censored_aft_wrapper_records_one_imputation_and_availability(tmp_path):
    import numpy as np
    spec, path = source(tmp_path / "source")
    rows = []
    for run in range(6):
        for feature in range(3):
            abundance = 10 + run * .7 + feature * 2 + .15 * np.sin(feature + len(rows))
            rows.append({"ProteinName": "P", "PeptideSequence": f"p{feature}", "PrecursorCharge": 2,
                "FragmentIon": None, "ProductCharge": None, "IsotopeLabelType": "L",
                "Condition": "A" if run < 3 else "B", "BioReplicate": f"s{run}", "Run": f"r{run}", "Intensity": 2. ** abundance})
    table = pd.DataFrame(rows)
    table.loc[0, "Intensity"] = None
    table.to_csv(path.parent / "features.tsv", sep="\t", index=False)
    selected = ProteomicsStatisticsManifest.model_validate({**spec.model_dump(), "missing_policy": "censored_aft", "max_censor_quantile": None})
    path.write_text(selected.model_dump_json(indent=2))
    assert proteomics_task_specs(path, path.parent)[0]["ready"]
    result = run_proteomics_statistics(path, tmp_path / "result")
    features = pd.read_csv(Path(result["output_dir"]) / "normalized_features.csv")
    assert features.Imputed.sum() == 1
    qc = pd.read_csv(Path(result["output_dir"]) / "feature_availability_qc.csv")
    assert qc.imputed_cells.sum() == qc.missing_input_cells.sum() == 1
    assert result["scientific_result_available"]


def test_explicit_controlled_mixture_is_technical_not_biological(tmp_path):
    from liquidbiopsy_agent.agent.privacy import scientific_method_summary
    spec, path = source(tmp_path / "source")
    table = pd.read_csv(path.parent / "features.tsv", sep="\t")
    table["BioReplicate"] = table.Condition + "_mixture"
    table.to_csv(path.parent / "features.tsv", sep="\t", index=False)
    assert not proteomics_task_specs(path, path.parent)[0]["ready"]
    selected = ProteomicsStatisticsManifest.model_validate({**spec.model_dump(), "sample_scope": "controlled_mixture_validation"})
    path.write_text(selected.model_dump_json(indent=2))
    assert proteomics_task_specs(path, path.parent)[0]["ready"]
    result = run_proteomics_statistics(path, tmp_path / "result")
    summary = json.loads((Path(result["output_dir"]) / "summary.json").read_text())
    assert summary["diagnostics"]["branch"] == "controlled_mixture_validation"
    assert scientific_method_summary(summary)["sample_scope"] == "controlled_mixture_validation"


def test_owned_snapshot_results_and_input_hashes(tmp_path):
    spec, original = source(tmp_path / "source")
    before = {p.name: sha256(p.read_bytes()).hexdigest() for p in original.parent.iterdir()}
    receipt = stage_proteomics_contract(original.parent, tmp_path / "owned", spec)
    manifest = Path(receipt["manifest_path"])
    assert not receipt["analysis_started"]
    frozen, _ = read_proteomics_manifest(manifest)
    assert frozen.input_sha256["features"] == before["features.tsv"]
    result = run_proteomics_statistics(manifest, tmp_path / "result")
    output = Path(result["output_dir"])
    assert (output / ".complete.json").is_file()
    assert all(p.stat().st_size for p in output.iterdir())
    assert pd.read_csv(output / "contrasts.csv").set_index("ProteinName").loc["P1", "log2FC"] == pytest.approx(6)
    summary = json.loads((output / "summary.json").read_text())
    assert summary["validation_level"] == "V1"
    assert summary["diagnostics"]["original_version_oracle"] == "scoped_method_correspondence_V2; submitted_input_not_reference_compared"
    evidence = summary["scoped_method_correspondence"]
    assert evidence["level"] == "V2_scoped" and evidence["reference_implementation_revision"] == 4
    assert evidence["applies_to_current_revision"]
    assert evidence["default_pipeline_cases_passed"] == 8 and evidence["sharper_original_model_cases_passed"] == 2
    assert not evidence["default_paired_time_strict_pq_passed"]
    assert not evidence["submitted_input_reference_compared"] and not evidence["unequal_technical_repeats_reference_compared"]
    assert not evidence["clinical_validation"]
    assert json.loads((output / "provenance.json").read_text())["scoped_method_correspondence"] == evidence
    report = (output / "report.md").read_text()
    assert "submitted assay remains V1" in report and "strict p/q comparison failures remain recorded" in report
    assert "original-version numerical stage oracles and real-plasma validation are pending" not in report
    assert "NA withholding" in report and "Legacy raw kernel" in summary["diagnostics"]["oracle_scope_note"]
    assert not summary["diagnostics"]["R_runtime_used"]
    assert {p.name: sha256(p.read_bytes()).hexdigest() for p in original.parent.iterdir()} == before
    with pytest.raises(ValueError, match="preserve result history"):
        run_proteomics_statistics(manifest, output)


def test_typed_task_lifecycle_ownership_verification_and_tamper(tmp_path):
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task, _workflow_completion_status
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
    from liquidbiopsy_agent.analysis.method_dispatch import method_completion_valid
    from liquidbiopsy_agent.shell import ShellState
    spec, original = source(tmp_path / "source")
    before = (original.parent / "features.tsv").read_bytes()
    # A real configure tool owns its snapshot; remove the source contract so
    # discovery proves the staged contract rather than a duplicate source plan.
    original.unlink()
    with conversation_scope("proteomics-owner"):
        tool = ScientificTools(state=ShellState(active_path=str(original.parent)), graph=None,
            thread_id="proteomics-owner", emit=lambda _: None, cancel_event=Event())
        receipt = tool.call("configure_proteomics_statistics", {"contract": spec.model_dump(mode="json")})
        owner = ConversationStore().source_workspace("proteomics-owner", original.parent)
        assert Path(receipt["manifest_path"]).is_relative_to(owner) and not tool.runs
        profile = scan_project_profile(original.parent)
        task = next(t for t in plan_assistant_tasks(profile, goal="Run only the declared feature-level independent proteomics contrast.").tasks if t.key.startswith("method_proteomics_"))
        result = execute_assistant_task(task, profile=profile, cancel_event=Event())
        assert verify_task_outputs(task.key, result)["status"] == "pass"
        assert _workflow_completion_status(scan_project_profile(original.parent), task.key) == "complete"
        root = Path(result["output_dir"])
        assert not method_completion_valid(root / "method_completion.json", task.key, tmp_path / "foreign")
        (root / "contrasts.csv").write_bytes((root / "contrasts.csv").read_bytes() + b"\n")
        assert _workflow_completion_status(scan_project_profile(original.parent), task.key) is None
    with conversation_scope("proteomics-other"):
        assert not scan_project_profile(original.parent).scientific_method_completion_files
    assert (original.parent / "features.tsv").read_bytes() == before


def test_changed_owned_inputs_block_task_and_reuse(tmp_path):
    spec, original = source(tmp_path / "source")
    receipt = stage_proteomics_contract(original.parent, tmp_path / "owned", spec)
    manifest = Path(receipt["manifest_path"])
    before = proteomics_task_specs(manifest, tmp_path / "owned")[0]
    assert before["ready"]
    (manifest.parent / "features.tsv").write_text("changed")
    after = proteomics_task_specs(manifest, tmp_path / "owned")[0]
    assert not after["ready"]
    assert "hashes changed" in after["rationale"]
    with pytest.raises(ValueError, match="hashes changed"):
        run_proteomics_statistics(manifest, tmp_path / "result")
    assert not (tmp_path / "result").exists()


def test_numerical_revision_changes_task_identity_without_reusing_or_mutating_history(tmp_path, monkeypatch):
    """Emulate only the old key formula; the actual fit uses current mathematics."""
    from liquidbiopsy_agent.agent.assistant import (
        scan_project_profile, plan_assistant_tasks, execute_assistant_task,
        _workflow_completion_status,
    )
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.analysis import proteomics_task_adapter as adapter
    from liquidbiopsy_agent.analysis import proteomics_feature_statistics as numerical
    from liquidbiopsy_agent.shell import ShellState

    spec, original = source(tmp_path / "source")
    source_before = (original.parent / "features.tsv").read_bytes()
    original.unlink()
    current_specs = adapter.proteomics_task_specs

    def pre_fix_key_specs(path, workspace):
        tasks = current_specs(path, workspace)
        manifest, inputs = adapter.read_proteomics_manifest(path)
        hashes = {key: sha256(value.read_bytes()).hexdigest() for key, value in inputs.items()}
        identity = sha256(json.dumps([
            str(Path(path).resolve()), manifest.model_dump(mode="json"), hashes,
            3,  # Historical pre-fix adapter revision; emulate its key only, not old mathematics.
        ], sort_keys=True).encode()).hexdigest()[:16]
        current_identity = tasks[0]["key"].removeprefix("method_proteomics_")
        tasks[0]["key"] = "method_proteomics_" + identity
        tasks[0]["parameters"]["output_dir"] = tasks[0]["parameters"]["output_dir"].replace(
            "proteomics_" + current_identity + "_", "proteomics_" + identity + "_",
        )
        return tasks

    with conversation_scope("proteomics-numerical-revision-owner"):
        tools = ScientificTools(state=ShellState(active_path=str(original.parent)), graph=None,
            thread_id="proteomics-numerical-revision-owner", emit=lambda _: None, cancel_event=Event())
        configured = tools.call("configure_proteomics_statistics", {"contract": spec.model_dump(mode="json")})
        monkeypatch.setattr(adapter, "proteomics_task_specs", pre_fix_key_specs)
        profile = scan_project_profile(original.parent)
        old_task = next(task for task in plan_assistant_tasks(profile).tasks
                        if task.key.startswith("method_proteomics_"))
        result = execute_assistant_task(old_task, profile=profile, cancel_event=Event())
        assert _workflow_completion_status(scan_project_profile(original.parent), old_task.key) == "complete"
        output = Path(result["output_dir"])
        history = {str(p.relative_to(output)): sha256(p.read_bytes()).hexdigest()
                   for p in output.rglob("*") if p.is_file()}
        assert json.loads((output / "summary.json").read_text())["implementation_revision"] == numerical.IMPLEMENTATION_VERSION

        monkeypatch.setattr(adapter, "proteomics_task_specs", current_specs)
        refreshed = scan_project_profile(original.parent)
        new_task = next(task for task in plan_assistant_tasks(refreshed).tasks
                        if task.key.startswith("method_proteomics_"))
        assert new_task.key != old_task.key and new_task.ready
        assert _workflow_completion_status(refreshed, old_task.key) is None
        assert _workflow_completion_status(refreshed, new_task.key) is None
        assert {str(p.relative_to(output)): sha256(p.read_bytes()).hexdigest()
                for p in output.rglob("*") if p.is_file()} == history
        assert (original.parent / "features.tsv").read_bytes() == source_before

        # Future numerical revisions must change identity automatically. No
        # second fit is needed to prove admission/cache isolation at this boundary.
        monkeypatch.setattr(numerical, "IMPLEMENTATION_VERSION", numerical.IMPLEMENTATION_VERSION + 1)
        future = current_specs(configured["manifest_path"], Path(configured["manifest_path"]).parents[2])[0]
        assert future["ready"] and future["key"] not in {old_task.key, new_task.key}
        assert {str(p.relative_to(output)): sha256(p.read_bytes()).hexdigest()
                for p in output.rglob("*") if p.is_file()} == history


@pytest.mark.parametrize("mode", ["missing", "paired"])
def test_unsupported_design_is_refused_without_simplification(tmp_path, mode):
    _, manifest = source(tmp_path / "source")
    table = pd.read_csv(manifest.parent / "features.tsv", sep="\t")
    if mode == "missing":
        table.loc[0, "Intensity"] = None
    else:
        table["BioReplicate"] = table["Run"].map({"run0": "s1", "run1": "s2", "run2": "s1", "run3": "s2"})
    table.to_csv(manifest.parent / "features.tsv", sep="\t", index=False)
    with pytest.raises(ValueError):
        run_proteomics_statistics(manifest, tmp_path / "result")
    assert not (tmp_path / "result").exists()
    assert not list(tmp_path.glob(".partial-*"))


def test_cancelled_configuration_and_analysis_publish_nothing(tmp_path):
    spec, manifest = source(tmp_path / "source")
    event = Event(); event.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        stage_proteomics_contract(manifest.parent, tmp_path / "owned", spec, cancel_event=event)
    with pytest.raises(RuntimeError, match="cancelled"):
        run_proteomics_statistics(manifest, tmp_path / "result", cancel_event=event)
    assert not (tmp_path / "result").exists()


@pytest.mark.parametrize("change", [
    {"files": {"features": "../features.tsv"}},
    {"specimen_type": "tissue"}, {"design": "paired"}, {"missing_policy": "impute"},
    {"input_format": "spectronaut"}, {"max_wall_seconds": float("nan")},
    {"contrasts": {"unnamed": {"A": float("nan"), "B": 1.0}}},
])
def test_invalid_contracts_are_not_ready(tmp_path, change):
    spec, manifest = source(tmp_path / "source")
    body = {**spec.model_dump(mode="json"), **change}
    manifest.write_text(json.dumps(body))
    task = proteomics_task_specs(manifest, tmp_path / "workspace")[0]
    assert not task["ready"]

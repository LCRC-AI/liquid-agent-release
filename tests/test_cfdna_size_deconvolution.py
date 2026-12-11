import hashlib
import json
from importlib.util import find_spec
from pathlib import Path
from threading import Event

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from liquidbiopsy_agent.analysis.cfdna_size_deconvolution import (
    SizeHistogramManifest, fit_size_histogram, read_histogram, read_size_manifest,
    run_size_deconvolution,
)


def spec(**changes):
    values = dict(table="histogram.tsv", molecular_material="cfDNA",
                  representation="molecular_fragment_length_histogram", units="bp",
                  value_kind="frequency", bin_width_bp=1, source_kind="synthetic_fixture",
                  centers_bp=(121, 131))
    values.update(changes)
    return SizeHistogramManifest(**values)


def fixture(tmp_path, **changes):
    contract = spec(**changes)
    x = np.arange(80, 180, dtype=float)
    y = 30 / np.pi * 3 / ((x - 121)**2 + 9) + 70 / np.pi * 3 / ((x - 131)**2 + 9)
    table = tmp_path / "histogram.tsv"
    pd.DataFrame({"length_bp": x, "value": y}).to_csv(table, sep="\t", index=False)
    manifest = tmp_path / "size-deconvolution.contract.json"
    manifest.write_text(contract.model_dump_json(indent=2))
    return manifest, table, contract, x, y


@pytest.mark.parametrize("changes", [
    {"molecular_material": "cfRNA"}, {"representation": "coverage_profile"},
    {"units": "kb"}, {"bin_width_bp": 5}, {"centers_bp": (121, 121)},
    {"variant": "author_l2", "centers_bp": (177,)},
])
def test_wrong_scientific_representation_or_parameters_are_rejected(changes):
    with pytest.raises(ValidationError):
        spec(**changes)


@pytest.mark.parametrize("table_name", ["../outside.tsv", "C:\\outside.tsv", "/tmp/outside.tsv"])
def test_manifest_inputs_cannot_escape_selected_source(tmp_path, table_name):
    manifest, _, _, _, _ = fixture(tmp_path, table=table_name)
    with pytest.raises(ValueError):
        read_size_manifest(manifest)


def test_fractional_counts_and_missing_or_irregular_bins_are_rejected(tmp_path):
    _, table, contract, x, y = fixture(tmp_path)
    with pytest.raises(ValueError):
        read_histogram(table, contract.model_copy(update={"value_kind": "counts"}))
    for bad_x, bad_y in [(x[::-1], y), (x * 2, y), (x, -y), (x, y * np.nan)]:
        pd.DataFrame({"length_bp": bad_x, "value": bad_y}).to_csv(table, sep="\t", index=False)
        with pytest.raises(ValueError):
            read_histogram(table, contract)


requires_lmfit = pytest.mark.skipif(find_spec("lmfit") is None, reason="Optional size-deconvolution runtime not installed")


@requires_lmfit
@pytest.mark.parametrize("variant", ["ordinary", "constrained", "author_l2"])
def test_synthetic_known_components_reproduce_width_and_shape(tmp_path, variant):
    _, _, contract, x, y = fixture(tmp_path, variant=variant, regularization_lambda=0)
    result = fit_size_histogram(x, y, contract)
    assert result.diagnostics["success"]
    assert result.diagnostics["unpenalized_rmse_percent"] < 1e-5
    assert np.allclose([c["center_bp"] for c in result.components], [121, 131], atol=1e-3)
    assert np.allclose([c["sigma_bp"] for c in result.components], [3, 3], atol=1e-3)
    if variant != "ordinary":
        assert result.components[1]["width_tied_to_initial_bp"] == 121
        assert result.components[1]["sigma_bp"] == result.components[0]["sigma_bp"]


@requires_lmfit
def test_author_l2_objective_is_reported_as_residual_offset(tmp_path):
    _, _, contract, x, y = fixture(tmp_path, variant="author_l2")
    result = fit_size_histogram(x, y, contract)
    expected_offset = contract.regularization_lambda * result.components[0]["sigma_bp"]**2
    assert result.objective_offset == pytest.approx(expected_offset)
    assert result.diagnostics["chi_square_objective"] == pytest.approx(np.sum((-result.residual + expected_offset)**2))


@requires_lmfit
def test_overlapping_components_show_local_identifiability_limits():
    contract = spec(centers_bp=(120, 123))
    x = np.arange(80, 180, dtype=float)
    y = 30 / np.pi * 3 / ((x - 120)**2 + 9) + 70 / np.pi * 3 / ((x - 123)**2 + 9)
    result = fit_size_histogram(x, y, contract)
    assert result.diagnostics["unpenalized_rmse_percent"] < 1e-5
    assert result.diagnostics["high_local_correlation_count"] > 0
    assert any("weakly identifiable" in notice for notice in result.warnings)
    assert result.diagnostics["observed_length_range_bp"] == [80, 179]
    assert all(abs(row["correlation"]) >= .95 for row in result.diagnostics["highest_local_correlations"])


@requires_lmfit
def test_run_preserves_inputs_history_and_real_output_contract(tmp_path):
    manifest, table, _, _, _ = fixture(tmp_path, variant="constrained")
    initial = table.read_bytes()
    output = tmp_path / "run1"
    result = run_size_deconvolution(manifest, output)
    summary = json.loads((output / "summary.json").read_text())
    assert summary["input_hashes"]["histogram"] == hashlib.sha256(initial).hexdigest()
    assert table.read_bytes() == initial
    assert (output / "size_fit.png").stat().st_size > 10000
    assert (output / ".complete.json").is_file()
    assert len(pd.read_csv(output / "components.csv")) == 2
    assert "synthetic_fixture" in (output / "report.md").read_text()
    assert result["report_path"] == str(output / "report.md")
    with pytest.raises(ValueError, match="already exists"):
        run_size_deconvolution(manifest, output)


def test_pre_cancelled_run_publishes_nothing(tmp_path):
    manifest, _, _, _, _ = fixture(tmp_path)
    cancelled = Event()
    cancelled.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        run_size_deconvolution(manifest, tmp_path / "run", cancel_event=cancelled)
    assert not (tmp_path / "run").exists()
    assert not list(tmp_path.glob(".partial-*"))


@requires_lmfit
def test_changed_input_during_fit_does_not_publish_completed_report(tmp_path):
    manifest, table, _, _, _ = fixture(tmp_path)
    modified = False
    def mutate(_):
        nonlocal modified
        if not modified:
            table.write_bytes(table.read_bytes() + b"\n")
            modified = True
    with pytest.raises(ValueError, match="changed"):
        run_size_deconvolution(manifest, tmp_path / "run", progress_callback=mutate)
    assert modified
    assert not (tmp_path / "run").exists()
    assert not list(tmp_path.glob(".partial-*"))


@requires_lmfit
def test_conversation_configuration_discovery_execution_and_cross_task_isolation(tmp_path):
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task, _workflow_completion_status
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.data_state import build_liquid_biopsy_data_state
    from liquidbiopsy_agent.shell import ShellState
    from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
    source = tmp_path / "source"
    source.mkdir()
    _, table, contract, _, _ = fixture(source, variant="constrained")
    original = table.read_bytes()
    with conversation_scope("size-owner"):
        tool = ScientificTools(state=ShellState(active_path=str(source)), graph=None,
                               thread_id="size-owner", emit=lambda e: None, cancel_event=Event())
        staged = tool.call("configure_size_deconvolution", {"contract": contract.model_dump(mode="json")})
        assert not staged["analysis_started"] and not tool.runs
        owner = ConversationStore().source_workspace("size-owner", source)
        assert Path(staged["manifest_path"]).is_relative_to(owner)
        profile = scan_project_profile(source)
        state = build_liquid_biopsy_data_state(profile)
        assert state["scientific_method_contracts"][0]["execution_ready"]
        assert not any("no supported" in gap for gap in state["blockers"])
        plan = plan_assistant_tasks(profile, goal="Fit the declared molecular fragment-length histogram.")
        task = next(t for t in plan.tasks if t.key.startswith("method_size_"))
        assert task.ready
        assert not Path(task.parameters["output_dir"]).exists()
        result = execute_assistant_task(task, profile=profile)
        assert verify_task_outputs(task.key, result)["status"] == "pass"
        refreshed = scan_project_profile(source)
        assert _workflow_completion_status(refreshed, task.key) == "complete"
        output = Path(result["output_dir"])
        (output / "components.csv").write_text("tampered\n")
        assert _workflow_completion_status(scan_project_profile(source), task.key) is None
    with conversation_scope("other-size-task"):
        other = scan_project_profile(source)
        assert not other.scientific_method_completion_files
        assert _workflow_completion_status(other, task.key) is None
    assert table.read_bytes() == original
    assert not list(source.rglob("input.method.json"))


def test_unimplemented_method_contract_never_creates_a_runnable_task(tmp_path):
    from liquidbiopsy_agent.analysis.method_dispatch import method_task_specs
    path = tmp_path / "unknown.method.json"
    path.write_text(json.dumps({"method_id": "arbitrary_python", "command": "python"}))
    tasks = method_task_specs(path, tmp_path)
    assert not any(t["ready"] for t in tasks)


def test_installed_declaration_is_blocked_when_runtime_is_absent(tmp_path, monkeypatch):
    import liquidbiopsy_agent.analysis.cfdna_size_deconvolution as module
    manifest, _, _, _, _ = fixture(tmp_path)
    original = module.find_spec
    monkeypatch.setattr(module, "find_spec", lambda name: None if name == "lmfit" else original(name))
    tasks = module.size_task_specs(manifest, tmp_path)
    assert not tasks[0]["ready"]


def test_method_completion_does_not_accept_only_a_summary(tmp_path):
    from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion
    (tmp_path / ".complete.json").write_text("{}")
    summary = tmp_path / "summary.json"
    summary.write_text("{}")
    with pytest.raises(ValueError, match="missing required"):
        write_method_completion("method_size_123456789", {"output_dir": str(tmp_path), "generated_files": [str(summary)]})
    assert not (tmp_path / "method_completion.json").exists()

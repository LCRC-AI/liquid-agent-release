"""Molecular block order is a scientific declaration, not JSON object ordering."""
from hashlib import sha256
import json
from pathlib import Path
from threading import Event

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from liquidbiopsy_agent.agent.scientific_tools import ConfigureMultiomics, ScientificTools
from liquidbiopsy_agent.analysis.multiomics_task_adapter import (
    MultiomicsManifest, SOURCE_PROFILE, read_multiomics_manifest,
    multiomics_task_specs, run_multiomics_task, stage_multiomics_contract,
)
from liquidbiopsy_agent.shell import ShellState
from test_multiomics_task_integration import source


def three_view_source(root):
    spec, manifest = source(root)
    rna = pd.read_csv(root / "rna.csv", index_col=0)
    methylation = pd.read_csv(root / "methylation.csv", index_col=0)
    rng = np.random.default_rng(944)
    protein = pd.DataFrame(.4 * rna.to_numpy() - .3 * methylation.to_numpy()
                           + rng.normal(scale=.8, size=rna.shape),
                           index=[f"protein-{i}" for i in range(len(rna))],
                           columns=[f"protein_feature_{i}" for i in range(rna.shape[1])])
    protein.to_csv(root / "protein.csv", index_label="sample_id")
    pairs = pd.read_csv(root / "pairing.csv", dtype=str)
    extra = pairs.loc[pairs.view_id.eq("rna")].copy()
    extra["view_id"] = "protein"
    extra["sample_id"] = protein.index
    extra["aliquot_id"] = [f"protein-aliquot-{i}" for i in range(len(extra))]
    pd.concat([pairs, extra], ignore_index=True).to_csv(root / "pairing.csv", index=False)
    values = spec.model_dump(mode="json")
    protein_decl = {**values["views"]["rna"], "file": "protein.csv", "assay": "synthetic-proteomics", "material": "proteins"}
    values["views"] = {"protein": protein_decl, **values["views"]}
    values.update(view_order=["rna", "protein", "methylation"],
                  design=[[0., .13, .81], [.13, 0., .42], [.81, .42, 0.]],
                  keep_x={name: [3, 2] for name in values["views"]},
                  initialization_profile=SOURCE_PROFILE, max_iterations=1000)
    spec = MultiomicsManifest.model_validate_json(json.dumps(values))
    manifest.write_text(spec.model_dump_json(indent=2))
    return spec, manifest


def test_three_view_asymmetric_design_survives_sorted_json_and_object_permutation(tmp_path):
    spec, original = three_view_source(tmp_path / "source")
    source_before = {p.name: p.read_bytes() for p in original.parent.iterdir()}
    owner = tmp_path / "owned"
    manifest = Path(stage_multiomics_contract(original.parent, owner, spec)["manifest_path"])
    frozen, _, hashes = read_multiomics_manifest(manifest)
    assert frozen.view_order == ["rna", "protein", "methylation"]
    first_key = multiomics_task_specs(manifest, owner)[0]["key"]
    first = Path(run_multiomics_task(manifest, owner / "first")["output_dir"])
    before = {p.name: sha256(p.read_bytes()).hexdigest() for p in first.iterdir() if p.is_file()}
    body = json.loads(manifest.read_text())
    body["views"] = dict(reversed(list(body["views"].items())))
    body["keep_x"] = dict(reversed(list(body["keep_x"].items())))
    manifest.write_text(json.dumps(body, sort_keys=True, indent=2))
    current, _, current_hashes = read_multiomics_manifest(manifest)
    assert list(current.views) != current.view_order
    assert current_hashes == hashes
    assert multiomics_task_specs(manifest, owner)[0]["key"] == first_key
    second = Path(run_multiomics_task(manifest, owner / "second")["output_dir"])
    for name in ("predictions.csv", "confusion.csv", "loadings.csv", "selected_features.json"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    with np.load(first / "model_arrays.npz", allow_pickle=False) as a, np.load(second / "model_arrays.npz", allow_pickle=False) as b:
        assert set(a.files) == set(b.files)
        for name in a.files:
            np.testing.assert_array_equal(a[name], b[name])
    for output in (first, second):
        prediction = json.loads((output / "frozen_prediction.json").read_text())
        assert prediction["view_order"] == spec.view_order
        full_design = np.asarray(prediction["design"])
        np.testing.assert_array_equal(full_design[:3, :3], spec.design)
        np.testing.assert_array_equal(full_design[3, :], [1., 1., 1., 0.])
        np.testing.assert_array_equal(full_design[:, 3], [1., 1., 1., 0.])
        assert json.loads((output / "summary.json").read_text())["view_order"] == spec.view_order
        marker = json.loads((output / ".complete.json").read_text())
        assert marker["adapter_version"] == 3 and marker["view_order"] == spec.view_order
    body["view_order"] = list(reversed(body["view_order"]))
    manifest.write_text(json.dumps(body, sort_keys=True))
    assert multiomics_task_specs(manifest, owner)[0]["key"] != first_key
    assert before == {p.name: sha256(p.read_bytes()).hexdigest() for p in first.iterdir() if p.is_file()}
    assert {p.name: p.read_bytes() for p in original.parent.iterdir()} == source_before


@pytest.mark.parametrize("order", [["rna", "rna"], ["rna", "unknown"], ["rna", "methylation", "extra"]])
def test_view_order_cannot_duplicate_omit_or_invent_an_assay(tmp_path, order):
    spec, _ = source(tmp_path / "source")
    with pytest.raises(ValidationError, match="every declared molecular view exactly once"):
        MultiomicsManifest.model_validate_json(json.dumps({**spec.model_dump(mode="json"), "view_order": order}))


def test_new_tool_requires_order_before_staging_but_legacy_cli_stage_freezes_stored_order(tmp_path):
    spec, original = source(tmp_path / "source")
    body = spec.model_dump(mode="json")
    body.pop("view_order")
    before = {p.name: p.read_bytes() for p in original.parent.iterdir()}
    tool = ScientificTools(state=ShellState(active_path=str(original.parent)), graph=None,
                           thread_id="ordered-configuration", emit=lambda _: None, cancel_event=Event())
    with pytest.raises(ValidationError, match="view_order"):
        tool.call("configure_multiomics", {"contract": body})
    assert not tool.workspace_changed and not tool.plan_changed and not tool.runs
    assert "view_order" in ConfigureMultiomics.model_json_schema()["$defs"]["MultiomicsConfiguration"]["required"]
    # Existing direct CLI/staging callers are not forced to rewrite old declarations.
    assert MultiomicsManifest.model_validate_json(json.dumps(body)).view_order is None
    staged = stage_multiomics_contract(original.parent, tmp_path / "legacy-stage", spec)
    frozen, _, _ = read_multiomics_manifest(staged["manifest_path"])
    assert frozen.view_order == list(spec.views)
    assert {p.name: p.read_bytes() for p in original.parent.iterdir()} == before


def test_legacy_completed_result_keeps_identity_and_manifest_sha_rejects_changed_order(tmp_path):
    from liquidbiopsy_agent.analysis.method_dispatch import write_method_completion, method_completion_valid
    owner = tmp_path / "legacy-owner"
    (owner / "method_inputs").mkdir(parents=True)
    spec, manifest = source(owner / "method_inputs" / "legacy")
    # Serialise the recorded pre-view-order contract shape, including its two
    # optional DIABLO controls. A current model dump also includes newer options.
    legacy_fields = {
        "version", "method_id", "specimen_type", "representation", "views", "pairing", "labels",
        "input_sha256", "source_kind", "components", "seed", "max_iterations", "max_seconds",
        "scale_features", "scale_views", "design", "keep_x", "tuning_candidates", "cv_folds",
        "initialization_profile", "convergence_tolerance",
    }
    body = spec.model_dump(mode="json", include=legacy_fields)
    manifest.write_text(json.dumps(body, indent=2))
    task = multiomics_task_specs(manifest, owner)[0]
    _, _, hashes = read_multiomics_manifest(manifest)
    old_values = {key: value for key, value in body.items() if key not in {"initialization_profile", "convergence_tolerance"}}
    expected = sha256(json.dumps([str(manifest.resolve()), old_values, hashes, 1], sort_keys=True).encode()).hexdigest()[:16]
    assert task["key"] == "method_multiomics_" + expected
    result = run_multiomics_task(manifest, owner / "legacy-result")
    write_method_completion(task["key"], result, manifest_path=manifest, workspace=owner)
    output = Path(result["output_dir"])
    marker = output / "method_completion.json"
    assert method_completion_valid(marker, task["key"], owner)
    assert json.loads((output / ".complete.json").read_text())["adapter_version"] == 1
    before = {p.name: sha256(p.read_bytes()).hexdigest() for p in output.iterdir() if p.is_file()}
    body["views"] = dict(reversed(list(body["views"].items())))
    manifest.write_text(json.dumps(body, indent=2))
    # Historical numerical identities are retained, but changed bytes cannot reuse completion.
    assert multiomics_task_specs(manifest, owner)[0]["key"] == task["key"]
    assert not method_completion_valid(marker, task["key"], owner)
    assert before == {p.name: sha256(p.read_bytes()).hexdigest() for p in output.iterdir() if p.is_file()}
    assert (output / "report.md").read_text().startswith("# Paired Multi-omics")

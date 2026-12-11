"""Inert persistence for the fixed project-owned length regressor, not Fragle weights."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .ddpcr_task_adapter import _safe_path, _regular_file, _WallBudget, _cancel, _hash
from .publication import publish_new_directory, remove_generated_tree

VERSION = 1
MAX_MODEL_BYTES = 4 * 1024**2
ARRAYS = {
    "hidden1_weight.npy": "layers.0.weight", "hidden1_bias.npy": "layers.0.bias",
    "hidden2_weight.npy": "layers.2.weight", "hidden2_bias.npy": "layers.2.bias",
    "output_weight.npy": "layers.4.weight", "output_bias.npy": "layers.4.bias",
    "normalization_mean.npy": "feature_mean", "normalization_std.npy": "feature_std",
}
ARTIFACTS = frozenset((*ARRAYS, "model.json", "validation_predictions.csv", "training_validation.png", "report.md"))
ADAPTER_ID = "independent_length_regressor"


def _paired_appledouble(path: Path, primary_names: frozenset[str]) -> bool:
    """Permit inert filesystem metadata only when paired with a known primary."""
    if (not path.name.startswith("._") or path.name[2:] not in primary_names
        or not _regular_file(_safe_path(path)) or not 4 <= path.stat().st_size <= 64_000):
        return False
    primary = path.parent / path.name[2:]
    if not _regular_file(_safe_path(primary)):
        return False
    with path.open("rb") as handle:
        return handle.read(4) == b"\x00\x05\x16\x07"


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def _json_read(path: Path, maximum: int = 64_000) -> dict:
    if not _regular_file(_safe_path(path)) or not 0 < path.stat().st_size <= maximum:
        raise ValueError("Bounded single-link regular JSON required.")
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result:
                raise ValueError("Duplicate JSON keys are not accepted.")
            result[key] = value
        return result
    value = json.loads(path.read_bytes(), object_pairs_hook=pairs,
                       parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Nonfinite JSON forbidden.")))
    if not isinstance(value, dict):
        raise ValueError("JSON object required.")
    return value


class SampleRegistration(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    sample_id: str = Field(min_length=1, max_length=120)
    subject_id: str = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def explicit(self):
        import re
        for value in (self.sample_id, self.subject_id):
            if re.sub(r"[\s_-]+", " ", value.strip().casefold()) in {
                "", "unknown", "unspecified", "not specified", "not available", "unavailable", "n/a", "na", "none", "null"}:
                raise ValueError("Explicit actual sample/subject identities required.")
        return self


class IndependentAssayContract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    assay: Literal["cfdna"]
    specimen_type: Literal["plasma"]
    molecular_material: Literal["cell_free_DNA"]
    representation: Literal["region_filtered_fragment_length_counts"]
    feature_policy: Literal["Fragle_3212220151_51_400_positive_TLEN"]
    genome_build: Literal["hg19", "GRCh37", "hg38"]
    platform: str = Field(min_length=1, max_length=500)
    library_protocol: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def known(self):
        import re
        for value in (self.platform, self.library_protocol):
            if re.sub(r"[\s_-]+", " ", value.strip().casefold()) in {
                "", "unknown", "unspecified", "not specified", "not available", "unavailable", "n/a", "na", "none", "null"}:
                raise ValueError("Known actual platform/library declarations required.")
        return self


class IndependentModelManifest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    version: Literal[1]
    resource_kind: Literal["project_independent_trained_length_regressor"]
    architecture: Literal["project_length_mlp_two_hidden_relu_sigmoid_v1"]
    source_kind: Literal["observed_research", "synthetic_reference"]
    assay_contract: IndependentAssayContract
    training_contract_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    input_sha256: dict[str, str]
    sample_registration: list[SampleRegistration] = Field(min_length=10, max_length=256)
    diagnostics: dict[str, Any]
    array_sha256: dict[str, str]
    validation_predictions_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def valid(self):
        import re
        hashes = self.input_sha256
        if set(hashes) != {"counts", "registration", "labels", "regions"} or any(
            not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value) for value in hashes.values()
        ):
            raise ValueError("Exact count/registration/label/region source hashes required.")
        if set(self.array_sha256) != set(ARRAYS) or any(
            not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value) for value in self.array_sha256.values()
        ):
            raise ValueError("Only the fixed inert model arrays are accepted.")
        d = self.diagnostics
        if (d.get("resource_kind") != self.resource_kind or d.get("original_Fragle_weights_used") is not False
            or d.get("normalization_fitted_on") != "training_only" or d.get("subject_disjoint") is not True
            or any(d.get(key) is not False for key in ("external_performance_validation", "clinical_calibration", "MRD_LoD_claim"))
            or d.get("label_sha256") != hashes["labels"] or d.get("regions_sha256") != hashes["regions"]):
            raise ValueError("Independent provenance and absence of clinical/original-weight claims required.")
        train, valid = d.get("training_ids"), d.get("validation_ids")
        if not isinstance(train, list) or not isinstance(valid, list) or len(train) < 8 or len(valid) < 2:
            raise ValueError("Complete training/validation split required.")
        registry = {item.sample_id: item.subject_id for item in self.sample_registration}
        if (len(registry) != len(self.sample_registration) or len(set(train)) != len(train)
            or len(set(valid)) != len(valid) or set(train) & set(valid)
            or set(train) | set(valid) != set(registry)
            or {registry[sid] for sid in train} & {registry[sid] for sid in valid}):
            raise ValueError("Sample/subject-disjoint persisted registration required.")
        indices, width, span = d.get("feature_indices"), d.get("width"), d.get("training_label_range")
        if (not isinstance(indices, list) or not 1 <= len(indices) <= 350
            or any(type(value) is not int or not 0 <= value < 350 for value in indices)
            or len(set(indices)) != len(indices) or type(width) is not int or not 8 <= width <= 128
            or not isinstance(span, list) or len(span) != 2 or not all(type(value) in (float, int) for value in span)
            or not np.isfinite(span).all() or not 0 <= span[0] < span[1] <= 1):
            raise ValueError("Fixed architecture dimensions and observed training label range required.")
        if d.get("reference_method") not in {"physical_dilution", "orthogonal_validated_reference"}:
            raise ValueError("Model predictions are not independent TF reference labels.")
        if not isinstance(d.get("label_provenance"), str) or not d["label_provenance"].strip():
            raise ValueError("Independent reference provenance required.")
        if any(not item.sample_id.strip() or not item.subject_id.strip() for item in self.sample_registration):
            raise ValueError("Empty sample/subject declarations are forbidden.")
        if d.get("genome_build") != self.assay_contract.genome_build:
            raise ValueError("Persisted assay build differs from training provenance.")
        losses = d.get("losses")
        if (type(d.get("epochs")) is not int or not 1 <= d["epochs"] <= 500 or not isinstance(losses, list)
            or len(losses) != d["epochs"] or not np.isfinite(losses).all() or any(value < 0 for value in losses)):
            raise ValueError("Finite actual training-loss history required.")
        return self


def _shapes(manifest: IndependentModelManifest):
    width, dimension = manifest.diagnostics["width"], len(manifest.diagnostics["feature_indices"])
    return {"hidden1_weight.npy": (width, dimension), "hidden1_bias.npy": (width,),
            "hidden2_weight.npy": (width, width), "hidden2_bias.npy": (width,),
            "output_weight.npy": (1, width), "output_bias.npy": (1,),
            "normalization_mean.npy": (350,), "normalization_std.npy": (350,)}


def _read_numeric(path: Path, shape: tuple[int, ...], dtype: np.dtype) -> np.ndarray:
    """Check the inert header and exact payload length before allocating any array."""
    with path.open("rb") as handle:
        if np.lib.format.read_magic(handle) != (1, 0):
            raise ValueError("Only the fixed NPY v1 numeric format is accepted.")
        actual_shape, fortran, actual_dtype = np.lib.format.read_array_header_1_0(handle, max_header_size=2048)
        if actual_shape != shape or fortran or actual_dtype != dtype or actual_dtype.hasobject:
            raise ValueError("Inert numeric array dtype/shape differs from the fixed architecture.")
        if path.stat().st_size != handle.tell() + int(np.prod(shape)) * dtype.itemsize:
            raise ValueError("Inert numeric array has truncated or trailing payload.")
    value = np.load(path, allow_pickle=False)
    if not np.isfinite(value).all():
        raise ValueError("Nonfinite model arrays are forbidden.")
    return value


def inspect_independent_length_model(model_dir: str | Path, expected_manifest_sha256: str | None = None,
                                     *, cancel_event=None, max_wall_seconds: float = 600,
                                     completion_context: tuple[Path, Path] | None = None) -> dict:
    """Schema/hash/numeric material inspection only; no model forward or fitting."""
    if not np.isfinite(max_wall_seconds) or not 0 < max_wall_seconds <= 600:
        raise ValueError("Model inspection budget must be positive and at most600s.")
    guard = _WallBudget(cancel_event, max_wall_seconds)
    root = _safe_path(model_dir); _cancel(guard)
    if not root.is_dir():
        raise ValueError("A complete fixed model directory is required.")
    completion = _json_read(root / ".complete.json")
    if (set(completion) != {"model_manifest_sha256", "artifact_sha256", "manifest_sha256", "task_identity", "adapter_id"}
        or completion["adapter_id"] != ADAPTER_ID):
        raise ValueError("Independent model completion schema differs.")
    files = set()
    for path in root.iterdir():
        _cancel(guard)
        if path.name == "method_completion.json" and completion_context is not None:
            from .method_dispatch import valid_method_sidecar
            if valid_method_sidecar(path, completion, *completion_context):
                continue
        if _paired_appledouble(path, ARTIFACTS | {".complete.json"}):
            continue
        if not _regular_file(_safe_path(path)):
            raise ValueError("Only flat, non-alias, single-link model artifacts are accepted.")
        files.add(path.name)
    if files != ARTIFACTS | {".complete.json"}:
        raise ValueError("Model artifacts must match the fixed exact file set.")
    if sum((root / name).stat().st_size for name in files) > MAX_MODEL_BYTES:
        raise ValueError("Independent model exceeds4MiB.")
    hashes = {name: _hash(root / name, guard) for name in ARTIFACTS}
    if hashes != completion.get("artifact_sha256") or hashes["model.json"] != completion["model_manifest_sha256"]:
        raise ValueError("Independent model artifacts were modified.")
    if expected_manifest_sha256 is not None and hashes["model.json"] != expected_manifest_sha256:
        raise ValueError("Independent model manifest does not match the controller's hash.")
    manifest = IndependentModelManifest.model_validate(_json_read(root / "model.json"))
    if completion["manifest_sha256"] != manifest.training_contract_sha256:
        raise ValueError("Independent model training contract binding differs.")
    arrays = {}
    for name, shape in _shapes(manifest).items():
        _cancel(guard)
        if hashes[name] != manifest.array_sha256[name]:
            raise ValueError("Array hashes differ from fixed model metadata.")
        arrays[name] = _read_numeric(root / name, shape, np.dtype("<f8" if name.startswith("normalization_") else "<f4"))
    if (arrays["normalization_std.npy"] <= 0).any():
        raise ValueError("Training normalization standard deviations must be positive.")
    if hashes["validation_predictions.csv"] != manifest.validation_predictions_sha256:
        raise ValueError("Saved validation predictions differ.")
    frame = pd.read_csv(root / "validation_predictions.csv", dtype={"sample_id": str}, nrows=257)
    if (list(frame) != ["sample_id", "reference_TF", "predicted_TF"]
        or frame.sample_id.to_list() != manifest.diagnostics["validation_ids"]
        or not np.isfinite(frame[["reference_TF", "predicted_TF"]].to_numpy(float)).all()
        or not frame[["reference_TF", "predicted_TF"]].ge(0).all().all()
        or not frame[["reference_TF", "predicted_TF"]].le(1).all().all()):
        raise ValueError("Saved validation identity/numeric values differ.")
    for name in ARTIFACTS:
        if _hash(root / name, guard) != hashes[name]:
            raise ValueError("Independent model changed during inspection.")
    from PIL import Image
    with Image.open(root / "training_validation.png") as picture:
        if picture.format != "PNG" or not 1 <= picture.width <= 4096 or not 1 <= picture.height <= 4096:
            raise ValueError("A bounded actual training/validation PNG is required.")
        picture.verify()
    return {"manifest": manifest, "arrays": arrays, "validation_predictions": frame,
            "manifest_sha256": hashes["model.json"], "artifact_sha256": hashes}


def load_independent_length_model(model_dir: str | Path, expected_manifest_sha256: str | None = None,
                                 *, cancel_event=None, max_wall_seconds: float = 600,
                                 completion_context: tuple[Path, Path] | None = None) -> dict:
    checked = inspect_independent_length_model(model_dir, expected_manifest_sha256,
        cancel_event=cancel_event, max_wall_seconds=max_wall_seconds, completion_context=completion_context)
    from . import fragment_length_tumor_fraction as core
    import torch
    m, arrays = checked["manifest"], checked["arrays"]
    # Fork RNG state because construction initializes a module before replacing it.
    with torch.random.fork_rng(devices=[]), torch.device("cpu"):
        model = core.IndependentLengthRegressor(len(m.diagnostics["feature_indices"]), m.diagnostics["width"]).to(dtype=torch.float32)
    state = {key: torch.from_numpy(arrays[name].copy()) for name, key in ARRAYS.items() if not name.startswith("normalization_")}
    model.load_state_dict(state, strict=True); model.eval(); _cancel(cancel_event)
    return {"model": model, "state": {key: value.numpy().copy() for key, value in state.items()},
            "metadata": {"sig_lens": m.diagnostics["feature_indices"], "feature_mean": arrays["normalization_mean.npy"],
                         "feature_std": arrays["normalization_std.npy"], "TF_median": 0., "TF_std": 1.},
            "diagnostics": m.diagnostics, "validation_predictions": checked["validation_predictions"],
            "source_kind": m.source_kind, "model_manifest_sha256": checked["manifest_sha256"]}


def save_independent_length_model(fitted: dict, output_dir: str | Path, *, training_contract_sha256: str,
                                 input_sha256: dict[str, str], sample_registration: list[dict[str, str]],
                                 source_kind: Literal["observed_research", "synthetic_reference"],
                                 assay_contract: dict[str, str],
                                 task_identity: str = "standalone_independent_length_model",
                                 cancel_event=None, max_wall_seconds: float = 600) -> dict:
    from . import fragment_length_tumor_fraction as core
    if type(fitted.get("model")) is not core.IndependentLengthRegressor:
        raise ValueError("Only the fixed project-owned architecture may be persisted.")
    if not np.isfinite(max_wall_seconds) or not 0 < max_wall_seconds <= 600:
        raise ValueError("Model persistence budget must be positive and at most600s.")
    guard = _WallBudget(cancel_event, max_wall_seconds); _cancel(guard)
    output = _safe_path(output_dir)
    if output.exists():
        raise FileExistsError("Independent model output must be a new directory.")
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.parent / ("." + output.name + ".staging-" + uuid4().hex)
    staging.mkdir()
    try:
        actual = fitted["model"].state_dict()
        if any(value.device.type != "cpu" for value in actual.values()):
            raise ValueError("Independent model persistence is CPU-only.")
        if set(actual) != set(ARRAYS.values()) - {"feature_mean", "feature_std"} or set(fitted["state"]) != set(actual):
            raise ValueError("Only the exact fixed network tensors are accepted.")
        hashes = {}
        for name, key in ARRAYS.items():
            _cancel(guard)
            if name.startswith("normalization_"):
                value = np.asarray(fitted["metadata"][key], dtype="<f8")
            else:
                value = np.asarray(fitted["state"][key])
                if value.dtype != np.dtype("float32") or not np.array_equal(value, actual[key].detach().cpu().numpy()):
                    raise ValueError("Saved numeric state differs from the supplied fixed CPU model.")
                value = value.astype("<f4", copy=False)
            np.save(staging / name, np.ascontiguousarray(value), allow_pickle=False)
            hashes[name] = _hash(staging / name, guard)
        if fitted["metadata"].get("TF_median") != 0 or fitted["metadata"].get("TF_std") != 1:
            raise ValueError("Independent model cannot acquire original-model TF scaling.")
        if list(fitted["metadata"]["sig_lens"]) != fitted["diagnostics"]["feature_indices"]:
            raise ValueError("Feature selection differs from frozen training provenance.")
        fitted["validation_predictions"].to_csv(staging / "validation_predictions.csv", index=False)
        manifest = IndependentModelManifest(version=1, resource_kind="project_independent_trained_length_regressor",
            architecture="project_length_mlp_two_hidden_relu_sigmoid_v1", source_kind=source_kind,
            assay_contract=IndependentAssayContract.model_validate(assay_contract),
            training_contract_sha256=training_contract_sha256, input_sha256=input_sha256,
            sample_registration=[SampleRegistration.model_validate(row) for row in sample_registration],
            diagnostics=fitted["diagnostics"], array_sha256=hashes,
            validation_predictions_sha256=_hash(staging / "validation_predictions.csv", guard))
        (staging / "model.json").write_bytes(_json_bytes(manifest.model_dump()))
        from liquidbiopsy_agent.visualization.figure_export import save_figure
        from liquidbiopsy_agent.visualization.figure_style import PRIMARY, plot_context, style_axes
        with plot_context():
            import matplotlib
            matplotlib.use("Agg", force=True)
            import matplotlib.pyplot as plt
            frame = fitted["validation_predictions"]
            fig, axes = plt.subplots(1, 2, figsize=(9, 3.7))
            axes[0].plot(fitted["diagnostics"]["losses"], color=PRIMARY); axes[0].set(xlabel="Training epoch", ylabel="Training MSE")
            axes[1].scatter(frame.reference_TF, frame.predicted_TF, color=PRIMARY, s=24, alpha=.8, linewidths=0)
            axes[1].plot([0, 1], [0, 1], color="gray", linestyle="--")
            axes[1].set(xlabel="Independent reference fraction", ylabel="Own-model prediction")
            for axis in axes: style_axes(axis, grid="y")
            fig.suptitle("Synthetic engineering reference" if source_kind == "synthetic_reference" else "Held-out descriptive research check")
            fig.tight_layout(); save_figure(fig, staging / "training_validation.png", dpi=150); plt.close(fig)
        (staging / "report.md").write_text("# Independently trained length regressor\n\n"
            "Fixed project-owned architecture and training-only normalization. Original Fragle HT/LT/selector weights were not used.\n\n"
            + ("Synthetic engineering reference only; no real-material training or TF accuracy claim.\n\n" if source_kind == "synthetic_reference" else "Internal descriptive holdout only; external performance remains unvalidated.\n\n")
            + "No clinical calibration, propagated reference uncertainty, confidence interval or MRD LoD. Region/data rights remain separate.\n", encoding="utf-8")
        all_hashes = {name: _hash(staging / name, guard) for name in ARTIFACTS}
        (staging / ".complete.json").write_bytes(_json_bytes({"model_manifest_sha256": all_hashes["model.json"],
            "artifact_sha256": all_hashes, "manifest_sha256": training_contract_sha256, "task_identity": task_identity,
            "adapter_id": ADAPTER_ID}))
        inspect_independent_length_model(staging, all_hashes["model.json"], cancel_event=guard)
        _cancel(guard); publish_new_directory(staging, output, lambda: _cancel(guard))
        return {"model_manifest_sha256": all_hashes["model.json"], "output_dir": str(output),
                "artifact_sha256": all_hashes, "source_kind": source_kind, "validation_level": "V1"}
    except BaseException:
        if staging.exists():
            remove_generated_tree(staging)
        raise

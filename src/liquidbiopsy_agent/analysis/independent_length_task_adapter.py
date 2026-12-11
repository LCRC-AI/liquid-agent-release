"""Owned independent length training/inference; never original Fragle HT/LT weights.

Rights are a host capability, not scientific JSON. Independent training and
inference have their own host-reviewed purposes; original conformity is neither.
"""
from __future__ import annotations

from dataclasses import dataclass
from importlib.util import find_spec
import hashlib
import json
import multiprocessing
from pathlib import Path
import re
import shutil
import time
from typing import Literal
from uuid import uuid4

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .ddpcr_task_adapter import _safe_path, _regular_file, _hash, _WallBudget, _cancel
from .independent_length_model import (
    ARTIFACTS, ADAPTER_ID, IndependentAssayContract, SampleRegistration, _json_bytes, _json_read, _paired_appledouble,
    inspect_independent_length_model,
)
from .publication import publish_new_directory, remove_generated_tree
from ..methods.resource_access import ReviewedResourceGrant

ADAPTER_VERSION = 1
MAX_CONTRACT_BYTES = 64_000
MAX_SOURCE_BYTES = 32 * 1024**2
INFERENCE_ARTIFACTS = frozenset({"predictions.csv", "length_inference_qc.png", "summary.json", "provenance.json", "report.md"})
TRAIN_PURPOSE = "internal_independent_length_training"
INFER_PURPOSE = "internal_independent_length_inference"
METHOD_ID = "fragment_length_tumor_fraction"


@dataclass(frozen=True)
class TrustedIndependentLengthResources:
    """Constructed only by reviewed host code; never accepted from a model tool."""
    grant: ReviewedResourceGrant
    source_root: Path
    workspace_root: Path
    issued_at: float
    expires_at: float


class InputFile(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    path: str = Field(min_length=1, max_length=1024)
    sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class IndependentLengthConfiguration(IndependentAssayContract):
    version: Literal[1]
    method_id: Literal["fragment_length_tumor_fraction"]
    resource_kind: Literal["project_independent_trained_length_regressor"]
    operation: Literal["train", "infer"]
    source_kind: Literal["observed_research", "synthetic_reference"]
    value_scale: Literal["integer_fragment_counts"]
    length_units: Literal["bp"]
    feature_generation_provenance: str = Field(min_length=1, max_length=2000)
    counts: InputFile
    registration: InputFile
    regions: InputFile
    labels: InputFile | None = None
    label_units: Literal["fraction"] | None = None
    reference_method: Literal["physical_dilution", "orthogonal_validated_reference"] | None = None
    label_provenance: str | None = Field(default=None, min_length=1, max_length=2000)
    training_ids: list[str] | None = Field(default=None, min_length=8, max_length=30)
    validation_ids: list[str] | None = Field(default=None, min_length=2, max_length=24)
    feature_indices: list[int] | None = Field(default=None, min_length=1, max_length=350)
    epochs: int = Field(default=100, ge=1, le=200)
    width: int = Field(default=64, ge=8, le=128)
    learning_rate: float = Field(default=.001, ge=1e-6, le=.1)
    seed: int = Field(default=123, ge=0, lt=2**31)
    model_directory: str | None = Field(default=None, min_length=1, max_length=1024)
    model_manifest_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    model_owner_manifest: InputFile | None = None
    max_wall_seconds: float = Field(default=600., gt=0, le=600)
    max_worker_rss_bytes: int = Field(default=2 * 1024**3, ge=256 * 1024**2, le=2 * 1024**3)

    @model_validator(mode="after")
    def valid_operation(self):
        if not self.feature_generation_provenance.strip():
            raise ValueError("Actual region/read-filter/length generation provenance required.")
        if self.operation == "train":
            if any(value is None for value in (self.labels, self.label_units, self.reference_method,
                                               self.label_provenance, self.training_ids, self.validation_ids)):
                raise ValueError("Independent labels, fraction units and explicit training/validation split required.")
            if self.model_directory is not None or self.model_manifest_sha256 is not None or self.model_owner_manifest is not None:
                raise ValueError("Training cannot accept another model or original weights.")
            if (not self.label_provenance.strip() or len(set(self.training_ids)) != len(self.training_ids)
                or len(set(self.validation_ids)) != len(self.validation_ids)
                or set(self.training_ids) & set(self.validation_ids)):
                raise ValueError("Explicit independent label provenance and disjoint unique split required.")
        else:
            if self.model_directory is None or any(value is not None for value in (
                self.labels, self.label_units, self.reference_method, self.label_provenance,
                self.training_ids, self.validation_ids, self.feature_indices)):
                raise ValueError("Inference uses one frozen own model, no training labels or feature selection.")
        if self.feature_indices is not None and (len(set(self.feature_indices)) != len(self.feature_indices)
            or any(not 0 <= value < 350 for value in self.feature_indices)):
            raise ValueError("Unique 0..349 feature indices required.")
        return self


def _relative(root: Path, text: str) -> Path:
    relative = Path(text)
    if relative.is_absolute() or ".." in relative.parts or ":" in text or "\\" in text:
        raise ValueError("Only relative contained scientific paths are accepted.")
    result = _safe_path(root / relative)
    if not result.is_relative_to(root):
        raise ValueError("Scientific input escaped its source root.")
    return result


def _owned_reference(workspace: Path, text: str, domain: str) -> Path:
    if not text.startswith("owned:"):
        raise ValueError("Explicit owned: workspace reference required.")
    relative = text[len("owned:"):]
    result = _relative(workspace, relative)
    if not result.is_relative_to(workspace / domain) or result == workspace / domain:
        raise ValueError("Owned reference escaped its declared model/manifest domain.")
    return result


def _paths(root: Path, spec: IndependentLengthConfiguration, workspace: Path, event=None):
    entries = {"counts": spec.counts, "registration": spec.registration, "regions": spec.regions}
    if spec.labels is not None:
        entries["labels"] = spec.labels
    if spec.model_owner_manifest is not None:
        entries["model_owner_manifest"] = spec.model_owner_manifest
    paths = {role: _owned_reference(workspace, entry.path, "method_inputs")
             if role == "model_owner_manifest" and entry.path.startswith("owned:") else _relative(root, entry.path)
             for role, entry in entries.items()}
    if spec.operation == "infer":
        owned = spec.model_directory.startswith("owned:")
        model = _owned_reference(workspace, spec.model_directory, "analysis/methods") if owned else _relative(root, spec.model_directory)
        if owned and (spec.model_manifest_sha256 is None or spec.model_owner_manifest is None
                      or not spec.model_owner_manifest.path.startswith("owned:")):
            raise ValueError("Owned model requires its immutable model SHA and explicit same-owner training manifest.")
        context = None
        if (model / "method_completion.json").exists():
            if "model_owner_manifest" not in paths or not paths["model_owner_manifest"].is_relative_to(workspace):
                raise ValueError("A shared model sidecar requires its actual same-workspace owner manifest.")
            context = (paths["model_owner_manifest"], workspace)
        checked = inspect_independent_length_model(model, spec.model_manifest_sha256, cancel_event=event,
                                                   completion_context=context)
        if owned:
            training = _read_owned_training_contract(paths["model_owner_manifest"], workspace, event)
            _validate_trained_binding(checked, *training, event)
        paths.update({"model/" + name: model / name for name in ARTIFACTS | {".complete.json"}})
    for role, path in paths.items():
        _cancel(event)
        limit = 16 * 1024**2 if role == "regions" else 64_000 if role in {"registration", "model_owner_manifest"} else 4 * 1024**2
        if not _regular_file(_safe_path(path)) or not 0 < path.stat().st_size <= limit:
            raise ValueError("Bounded non-alias single-link regular scientific inputs required.")
        if role in entries and entries[role].sha256 is not None and _hash(path, event) != entries[role].sha256:
            raise ValueError("Declared scientific hash differs from actual bytes.")
    if (len({(path.stat().st_dev, path.stat().st_ino) for path in paths.values()}) != len(paths)
        or sum(path.stat().st_size for path in paths.values()) > MAX_SOURCE_BYTES):
        raise ValueError("Aliased or aggregate-overbudget independent scientific inputs rejected.")
    return paths


class IndependentLengthGrantUnavailable(PermissionError):
    """A fixed diagnostic for the purpose-specific host authorization gate."""

    def __init__(self, operation):
        purpose = "training" if operation == "train" else "inference"
        self.safe_reason = (
            f"No matching independently reviewed host capability was available for own-model {purpose} "
            "with these exact inputs and configuration. The host must review the pinned region and input "
            "rights for this purpose. No analysis was started."
        )
        super().__init__(self.safe_reason)


def _admit(cap, hashes: dict[str, str], source: Path, workspace: Path, spec):
    purpose = TRAIN_PURPOSE if spec.operation == "train" else INFER_PURPOSE
    if type(cap) is not TrustedIndependentLengthResources or type(cap.grant) is not ReviewedResourceGrant:
        raise IndependentLengthGrantUnavailable(spec.operation)
    grant = cap.grant; now = time.time()
    if (grant.method_id != METHOD_ID or grant.purpose != purpose or dict(grant.resource_sha256) != hashes
        or len(dict(grant.resource_sha256)) != len(grant.resource_sha256)
        or not re.fullmatch(r"[a-f0-9]{64}", grant.registry_sha256)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", grant.grant_id)
        or not grant.license.strip() or _safe_path(cap.workspace_root) != workspace
        or _safe_path(cap.source_root) != source
        or not np.isfinite([cap.issued_at, cap.expires_at]).all()
        or not cap.issued_at <= now < cap.expires_at or not 0 < cap.expires_at - cap.issued_at <= 600):
        raise PermissionError("Independent host scope does not match purpose, exact bytes, roots or600s lifetime.")
    return grant.grant_id


def _material(spec, paths, event=None, *, workspace=None):
    """Validate actual tables/regions and frozen arrays without fitting or forward."""
    _cancel(event)
    from . import fragment_length_tumor_fraction as core
    build_key = "hg38_regions" if spec.genome_build == "hg38" else "hg19_regions"
    if _hash(paths["regions"], event) != core.ORIGINAL_HASHES[build_key]:
        raise ValueError("Actual reviewed original assembly-region table must match its fixed hash.")
    regions = core.read_regions(paths["regions"])
    registry = pd.read_csv(paths["registration"], dtype=str, keep_default_na=False, nrows=33)
    if list(registry) != ["sample_id", "subject_id"] or not 1 <= len(registry) <= 32:
        raise ValueError("Exact bounded sample/subject registry required.")
    registered = [SampleRegistration.model_validate(row) for row in registry.to_dict("records")]
    if registry.sample_id.duplicated().any():
        raise ValueError("Duplicate sample registry identities rejected.")
    counts = pd.read_csv(paths["counts"], dtype={"sample_id": str}, keep_default_na=False, nrows=33)
    expected = ["sample_id"] + [f"length_{length}" for length in range(51, 401)]
    if list(counts) != expected or not 1 <= len(counts) <= 32 or counts.sample_id.to_list() != registry.sample_id.to_list():
        raise ValueError("Exact ordered 350-bin count columns and matching sample registration required.")
    values = counts.iloc[:, 1:].apply(pd.to_numeric, errors="raise").to_numpy()
    if (not np.isfinite(values).all() or (values < 0).any() or (values > 10**12).any()
        or (values != np.floor(values)).any() or (values.sum(axis=1) <= 0).any()):
        raise ValueError("Actual positive-total nonnegative integer fragment counts required.")
    ids = registry.sample_id.tolist(); subjects = registry.subject_id.tolist()
    if spec.operation == "train":
        if len(ids) < 10 or set(spec.training_ids) | set(spec.validation_ids) != set(ids):
            raise ValueError("At least8/2 complete matched training/validation samples required.")
        mapping = dict(zip(ids, subjects))
        if {mapping[sid] for sid in spec.training_ids} & {mapping[sid] for sid in spec.validation_ids}:
            raise ValueError("Patient/subject leakage between training and validation rejected.")
        labels = pd.read_csv(paths["labels"], dtype={"sample_id": str, "subject_id": str}, keep_default_na=False, nrows=33)
        if list(labels) not in [["sample_id", "subject_id", "tumor_fraction"],
                               ["sample_id", "subject_id", "tumor_fraction", "reference_standard_error"]]:
            raise ValueError("Independent TF label schema required.")
        if len(labels) != len(ids) or labels.sample_id.duplicated().any() or set(labels.sample_id) != set(ids):
            raise ValueError("Independent labels must match exact registered identities.")
        labels = labels.set_index("sample_id").loc[ids]
        fractions = pd.to_numeric(labels.tumor_fraction, errors="raise").to_numpy(float)
        if (labels.subject_id.to_list() != subjects or not np.isfinite(fractions).all()
            or ((fractions < 0) | (fractions > 1)).any()
            or np.ptp([fractions[ids.index(sid)] for sid in spec.training_ids]) <= 0):
            raise ValueError("Independent finite fraction labels with subject binding and training range required.")
        if "reference_standard_error" in labels:
            errors = pd.to_numeric(labels.reference_standard_error, errors="raise").to_numpy(float)
            if not np.isfinite(errors).all() or (errors < 0).any():
                raise ValueError("Reference errors must be actual finite nonnegative values.")
    else:
        model_root = paths["model/model.json"].parent
        context = (paths["model_owner_manifest"], workspace) if (model_root / "method_completion.json").exists() and workspace is not None else None
        checked = inspect_independent_length_model(model_root, spec.model_manifest_sha256, cancel_event=event,
                                                   completion_context=context)
        model = checked["manifest"]
        assay = IndependentAssayContract.model_validate(spec.model_dump(include=set(IndependentAssayContract.model_fields)))
        if (model.source_kind != spec.source_kind or model.assay_contract != assay
            or model.input_sha256["regions"] != _hash(paths["regions"], event)):
            raise ValueError("Model source kind, actual assay or region contract differs; no silent domain transfer.")
        if "model_owner_manifest" in paths:
            owner = IndependentLengthConfiguration.model_validate(_json_read(paths["model_owner_manifest"]))
            if owner.operation != "train":
                raise ValueError("The supplied model owner is not a training contract.")
            _validate_training_declarations(checked, owner,
                {role: getattr(owner, role).sha256 for role in ("counts", "registration", "labels", "regions")},
                _hash(paths["model_owner_manifest"], event))
    _cancel(event)
    return values.astype(np.int64), ids, subjects, [row.model_dump() for row in registered], len(regions)


def _owned_body(configuration, files, hashes):
    body = configuration.model_dump()
    for role in ("counts", "registration", "regions", "labels", "model_owner_manifest"):
        if role in files:
            body[role] = {"path": files[role], "sha256": hashes[role]}
    if configuration.operation == "infer":
        body["model_directory"] = "model"
        body["model_manifest_sha256"] = hashes["model/model.json"]
    return body


def _read_owned_training_contract(manifest: Path, workspace: Path, event=None):
    """Inspect only an explicitly selected same-owner training snapshot, no fit."""
    manifest = _safe_path(manifest)
    if not manifest.is_relative_to(workspace / "method_inputs"):
        raise ValueError("The model training contract is not owned by this workspace.")
    spec = IndependentLengthConfiguration.model_validate(_json_read(manifest))
    if spec.operation != "train":
        raise ValueError("The model owner must be an actual independent training contract.")
    receipt = _json_read(manifest.parent / ".snapshot.json")
    paths = _paths(manifest.parent, spec, workspace, event)
    hashes = {role: _hash(path, event) for role, path in paths.items()}; digest = _hash(manifest, event)
    if (receipt.get("workspace_root") != str(workspace) or receipt.get("adapter_version") != ADAPTER_VERSION
        or receipt.get("manifest_sha256") != digest or receipt.get("input_sha256") != hashes
        or receipt.get("files") != {role: str(path.relative_to(manifest.parent)) for role, path in paths.items()}):
        raise ValueError("Actual owned model training inputs or manifest binding differ.")
    original = IndependentLengthConfiguration.model_validate(receipt.get("original_configuration"))
    if (receipt.get("configuration_sha256") != hashlib.sha256(_json_bytes(original.model_dump())).hexdigest()
        or spec.model_dump() != _owned_body(original, receipt["files"], hashes)):
        raise ValueError("The owned model training configuration was altered.")
    return spec, paths, hashes, digest


def stage_independent_length_contract(source: str | Path, workspace: str | Path,
    configuration: IndependentLengthConfiguration, *, trusted_resources=None, cancel_event=None) -> dict:
    source, workspace = _safe_path(source), _safe_path(workspace)
    if not source.is_dir() or not workspace.is_dir():
        raise ValueError("Existing attached source and owned workspace directories required.")
    payload = _json_bytes(configuration.model_dump())
    if len(payload) > MAX_CONTRACT_BYTES:
        raise ValueError("Scientific configuration exceeds64KB.")
    budget = _WallBudget(cancel_event, configuration.max_wall_seconds)
    paths = _paths(source, configuration, workspace, budget)
    hashes = {role: _hash(path, budget) for role, path in paths.items()}
    approved = {**hashes, "configuration": hashlib.sha256(payload).hexdigest()}
    _admit(trusted_resources, approved, source, workspace, configuration)
    _material(configuration, paths, budget, workspace=workspace)
    if shutil.disk_usage(workspace).free < 64 * 1024**2 + sum(path.stat().st_size for path in paths.values()):
        raise ValueError("Independent snapshot and working-space reservation unavailable.")
    root = workspace / "method_inputs" / ("independent_length_" + uuid4().hex)
    root.mkdir(parents=True)
    try:
        files = {}
        for index, (role, path) in enumerate(paths.items()):
            _cancel(budget)
            relative = "model/" + path.name if role.startswith("model/") else f"input_{index}" + path.suffix
            target = root / relative; target.parent.mkdir(exist_ok=True)
            shutil.copyfile(path, target)
            if _hash(target, budget) != hashes[role]:
                raise ValueError("Input changed while snapshotting.")
            target.chmod(0o400); files[role] = relative
        body = _owned_body(configuration, files, hashes)
        manifest = root / "independent-length.method.json"
        manifest.write_bytes(_json_bytes(body))
        digest = _hash(manifest, budget)
        (root / ".snapshot.json").write_bytes(_json_bytes({"adapter_version": ADAPTER_VERSION,
            "manifest_sha256": digest, "input_sha256": hashes, "files": files,
            "source_root": str(source), "workspace_root": str(workspace), "grant_id": trusted_resources.grant.grant_id,
            "original_configuration": configuration.model_dump(), "configuration_sha256": approved["configuration"]}))
        if any(_hash(path, budget) != hashes[role] for role, path in paths.items()):
            raise ValueError("Source changed during configuration.")
        _admit(trusted_resources, approved, source, workspace, configuration)
        return {"manifest_path": str(manifest), "input_sha256": hashes, "analysis_started": False,
                "validation_level": "V1", "next": "Inspect the owned task; configuration does not authorize fitting."}
    except BaseException:
        remove_generated_tree(root); raise


def read_independent_length_task_manifest(manifest_path: str | Path, workspace: str | Path,
                                        *, trusted_resources=None, cancel_event=None):
    started = time.monotonic()
    path, workspace = _safe_path(manifest_path), _safe_path(workspace)
    if not path.is_relative_to(workspace / "method_inputs"):
        raise ValueError("Foreign or unowned independent task manifest rejected.")
    body = _json_read(path); spec = IndependentLengthConfiguration.model_validate(body)
    cancel_event = _WallBudget(cancel_event, spec.max_wall_seconds, started)
    receipt = _json_read(path.parent / ".snapshot.json")
    if receipt.get("workspace_root") != str(workspace) or receipt.get("adapter_version") != ADAPTER_VERSION:
        raise ValueError("Independent snapshot ownership/version differs.")
    paths = _paths(path.parent, spec, workspace, cancel_event)
    hashes = {role: _hash(source, cancel_event) for role, source in paths.items()}; digest = _hash(path, cancel_event)
    if (hashes != receipt.get("input_sha256") or digest != receipt.get("manifest_sha256")
        or {role: str(source.relative_to(path.parent)) for role, source in paths.items()} != receipt.get("files")):
        raise ValueError("Independent snapshot inputs or manifest changed.")
    original = IndependentLengthConfiguration.model_validate(receipt["original_configuration"])
    original_hash = hashlib.sha256(_json_bytes(original.model_dump())).hexdigest()
    if receipt.get("configuration_sha256") != original_hash or spec.model_dump() != _owned_body(original, receipt["files"], hashes):
        raise ValueError("Independent frozen parameters differ from the reviewed original configuration.")
    _admit(trusted_resources, {**hashes, "configuration": original_hash}, _safe_path(receipt["source_root"]), workspace, spec)
    if receipt.get("grant_id") != trusted_resources.grant.grant_id:
        raise PermissionError("A different host grant cannot reuse this snapshot.")
    _material(spec, paths, cancel_event, workspace=workspace)
    return spec, paths, hashes, digest


def independent_length_task_specs(manifest_path: str | Path, workspace: str | Path, *, trusted_resources=None):
    try:
        missing = [name for name in ("torch", "psutil", "numpy", "pandas", "matplotlib") if find_spec(name) is None]
        if missing:
            raise ValueError("Missing independent CPU runtime: " + ", ".join(missing))
        spec, paths, hashes, digest = read_independent_length_task_manifest(manifest_path, workspace, trusted_resources=trusted_resources)
        identity = hashlib.sha256(_json_bytes([digest, hashes, ADAPTER_VERSION])).hexdigest()[:16]
        return [{"key": "method_length_own_" + identity, "title": "Independent Length Regressor " + spec.operation.title(),
            "rationale": "V1 engineering/research only; fixed own weights and separate host-reviewed input rights.",
            "command_preview": f"liquid-agent length-model {manifest_path} --workspace {workspace} --output <new-owned-analysis-output>",
            "programmatic_api": "liquidbiopsy_agent.analysis.independent_length_task_adapter.run_independent_length_task",
            "ready": True, "missing_inputs": [], "parameters": {"manifest_path": str(manifest_path),
                "output_dir": str(Path(workspace) / "analysis" / "methods" / ("length_own_" + identity + "_" + uuid4().hex[:10]))},
            "notes": ["Readiness does not fit or run a model forward.", "Synthetic validation is not real TF accuracy or MRD LoD."]}]
    except (OSError, ValueError, PermissionError, RuntimeError) as exc:
        return [{"key": "method_length_own_blocked_" + hashlib.sha256(str(manifest_path).encode()).hexdigest()[:16],
            "title": "Review Independent Length Research Inputs", "rationale": str(exc), "command_preview": "",
            "programmatic_api": "", "ready": False, "missing_inputs": [str(exc)], "parameters": {}, "notes": []}]


def _worker(manifest_path: str, workspace: str, output_dir: str, spec_payload: dict,
            path_payload: dict[str, str], hashes: dict, digest: str, identity: str, connection):
    """Only trusted module code executes. External files are numeric/JSON/CSV, never callables."""
    try:
        import torch
        torch.set_num_threads(1); torch.set_num_interop_threads(1); torch.set_default_device("cpu")
        from . import fragment_length_tumor_fraction as core
        from .independent_length_model import save_independent_length_model, load_independent_length_model
        spec = IndependentLengthConfiguration.model_validate(spec_payload)
        paths = {role: Path(value) for role, value in path_payload.items()}
        values, ids, subjects, registration, _ = _material(spec, paths)
        output = Path(output_dir)
        if spec.operation == "train":
            fitted = core.fit_independent_length_regressor(values, ids, subjects, paths["labels"], hashes["labels"],
                reference_method=spec.reference_method, label_provenance=spec.label_provenance,
                genome_build=spec.genome_build, regions_sha256=hashes["regions"],
                feature_generation_provenance=spec.feature_generation_provenance,
                training_ids=spec.training_ids, validation_ids=spec.validation_ids, feature_indices=spec.feature_indices,
                epochs=spec.epochs, width=spec.width, learning_rate=spec.learning_rate, seed=spec.seed,
                timeout_seconds=spec.max_wall_seconds)
            result = save_independent_length_model(fitted, output, training_contract_sha256=digest,
                input_sha256={role: hashes[role] for role in ("counts", "registration", "labels", "regions")},
                sample_registration=registration, source_kind=spec.source_kind, task_identity=identity,
                assay_contract=spec.model_dump(include=set(IndependentAssayContract.model_fields)))
        else:
            fitted = load_independent_length_model(paths["model/model.json"].parent, spec.model_manifest_sha256)
            frame = core.predict_independent_length_regressor(fitted, values, sample_ids=ids, timeout_seconds=spec.max_wall_seconds)
            if spec.source_kind == "synthetic_reference":
                frame["tumor_fraction_estimate"] = np.nan
                frame["status"] = "synthetic_engineering_only"
            output.mkdir()
            frame.to_csv(output / "predictions.csv", index=False)
            from liquidbiopsy_agent.visualization.figure_export import save_figure
            from liquidbiopsy_agent.visualization.figure_style import PRIMARY, group_styles, plot_context, style_axes
            with plot_context():
                import matplotlib
                matplotlib.use("Agg", force=True)
                import matplotlib.pyplot as plt
                fig, axes = plt.subplots(1, 2, figsize=(9, 3.7))
                styles = group_styles(ids)
                for row, sid in zip(values, ids):
                    style = styles[sid]
                    axes[0].plot(range(51, 401), row / row.sum(), label=sid,
                                 color=style["color"], linestyle=style["linestyle"])
                axes[0].set(xlabel="Region-filtered fragment length (bp)", ylabel="Observed fraction of counted window visits")
                axes[1].bar(range(len(ids)), values.sum(axis=1), color=PRIMARY); axes[1].axhline(250000, color="#D55E00", linestyle="--")
                axes[1].set(xlabel="Declared sample order", ylabel="Counted window visits")
                for axis in axes: style_axes(axis, grid="y")
                fig.suptitle("Own-model inference QC; no clinical calibration"); fig.tight_layout()
                save_figure(fig, output / "length_inference_qc.png", dpi=150); plt.close(fig)
            result = {"method_id": METHOD_ID, "operation": "infer", "samples": len(ids), "source_kind": spec.source_kind,
                "resource_kind": "project_independent_trained_length_regressor",
                "model_manifest_sha256": spec.model_manifest_sha256, "validation_level": "V1",
                "point_estimates_available": int(frame.tumor_fraction_estimate.notna().sum()),
                "clinical_calibration_available": False, "MRD_LoD_claim": False,
                "limitations": ["Own-model uncalibrated research only; no external accuracy or MRD claim.",
                    "Reference uncertainty is retained at training but not propagated.", "Input table generation remains reviewed supplied provenance."]}
            (output / "summary.json").write_bytes(_json_bytes(result))
            (output / "provenance.json").write_bytes(_json_bytes({"manifest_sha256": digest, "input_sha256": hashes,
                "assay_contract": spec.model_dump(include=set(IndependentAssayContract.model_fields)),
                "feature_generation_provenance": spec.feature_generation_provenance, "original_Fragle_weights_used": False}))
            (output / "report.md").write_text("# Independent length research inference\n\n" + "\n\n".join(result["limitations"]) + "\n")
            artifact_hashes = {name: _hash(output / name) for name in INFERENCE_ARTIFACTS}
            (output / ".complete.json").write_bytes(_json_bytes({"task_identity": identity,
                "manifest_sha256": digest, "artifact_sha256": artifact_hashes, "adapter_id": ADAPTER_ID}))
        connection.send_bytes(_json_bytes({"ok": True, "result": result}))
    except BaseException as exc:
        connection.send_bytes(_json_bytes({"ok": False, "kind": type(exc).__name__, "error": str(exc)[:2000]}))
    finally:
        connection.close()


def run_independent_length_task(manifest_path: str | Path, output_dir: str | Path, workspace: str | Path,
                                *, trusted_resources=None, cancel_event=None, progress_callback=None) -> dict:
    workspace = _safe_path(workspace); path = _safe_path(manifest_path); output = _safe_path(output_dir)
    if output.exists() or not output.is_relative_to(workspace / "analysis" / "methods"):
        raise ValueError("New independent output inside the actual owning workspace required.")
    started = time.monotonic(); _cancel(cancel_event)
    spec, paths, hashes, digest = read_independent_length_task_manifest(path, workspace,
        trusted_resources=trusted_resources, cancel_event=cancel_event)
    guard = _WallBudget(cancel_event, spec.max_wall_seconds, started)
    approved = {**hashes, "configuration": _json_read(path.parent / ".snapshot.json")["configuration_sha256"]}
    identity = hashlib.sha256(_json_bytes([digest, hashes, ADAPTER_VERSION])).hexdigest()[:16]
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.parent / ("." + output.name + ".worker-" + uuid4().hex); staging.mkdir()
    generated = staging / "result"
    context = multiprocessing.get_context("spawn"); parent, child = context.Pipe(duplex=False)
    process = context.Process(target=_worker, args=(str(path), str(workspace), str(generated), spec.model_dump(),
        {role: str(source) for role, source in paths.items()}, hashes, digest, identity, child))
    result = None; peak_rss = 0
    try:
        import psutil
        _cancel(guard); process.start(); child.close()
        if progress_callback:
            progress_callback({"stage": "worker_started", "completed": 0, "total": 1})
        while process.is_alive():
            _cancel(guard)
            _admit(trusted_resources, approved, _safe_path(trusted_resources.source_root), workspace, spec)
            try:
                rss = psutil.Process(process.pid).memory_info().rss; peak_rss = max(peak_rss, rss)
                if rss > spec.max_worker_rss_bytes:
                    raise MemoryError("Independent CPU worker exceeded its declared resident-memory budget.")
            except psutil.NoSuchProcess:
                pass
            if parent.poll(.05):
                data = parent.recv_bytes(64_000); result = json.loads(data)
                break
        process.join(timeout=1)
        if result is None and parent.poll(): result = json.loads(parent.recv_bytes(64_000))
        if process.is_alive() or process.exitcode != 0 or result is None:
            raise RuntimeError("Independent CPU worker did not complete cleanly.")
        if result.get("ok") is not True:
            raise ValueError(result.get("error", "Independent CPU worker failed."))
        _cancel(guard)
        if any(_hash(source, guard) != hashes[role] for role, source in paths.items()) or _hash(path, guard) != digest:
            raise ValueError("Independent frozen inputs changed during computation.")
        _admit(trusted_resources, approved, _safe_path(trusted_resources.source_root), workspace, spec)
        if spec.operation == "train":
            checked = inspect_independent_length_model(generated, result["result"]["model_manifest_sha256"], cancel_event=guard)
            _validate_trained_binding(checked, spec, paths, hashes, digest, guard)
        else:
            _verify_inference(generated, digest, identity, guard)
        publish_new_directory(generated, output, lambda: _cancel(guard))
        if progress_callback: progress_callback({"stage": "published", "completed": 1, "total": 1})
        return {**result["result"], "output_dir": str(output), "validation_level": "V1", "worker_peak_rss_bytes": peak_rss,
            "elapsed_seconds": time.monotonic() - started, "original_Fragle_weights_used": False,
            "scientific_result_available": spec.source_kind == "observed_research" and spec.operation == "infer"
                and result["result"].get("point_estimates_available", 0) > 0,
            "generated_files": [str(output / name) for name in sorted(ARTIFACTS if spec.operation == "train" else INFERENCE_ARTIFACTS)]}
    finally:
        if process.is_alive(): process.terminate(); process.join(timeout=2)
        if process.is_alive(): process.kill(); process.join(timeout=2)
        parent.close(); child.close()
        if staging.exists(): remove_generated_tree(staging)


def _verify_inference(output: Path, digest: str, identity: str, event=None, completion_context=None):
    completion = _json_read(output / ".complete.json")
    if (set(completion) != {"adapter_id", "manifest_sha256", "task_identity", "artifact_sha256"}
        or completion.get("adapter_id") != ADAPTER_ID
        or completion.get("manifest_sha256") != digest or completion.get("task_identity") != identity):
        raise ValueError("Inference completion ownership differs.")
    files = set()
    for path in output.iterdir():
        if path.name == "method_completion.json" and completion_context is not None:
            from .method_dispatch import valid_method_sidecar
            if valid_method_sidecar(path, completion, *completion_context):
                continue
        if _paired_appledouble(path, INFERENCE_ARTIFACTS | {".complete.json"}):
            continue
        files.add(path.name)
    if files != INFERENCE_ARTIFACTS | {".complete.json"} or sum((output / name).stat().st_size for name in files) > 8 * 1024**2:
        raise ValueError("Independent inference artifacts exceed the exact set or8MiB.")
    for name in files:
        if not _regular_file(_safe_path(output / name)):
            raise ValueError("Independent outputs cannot be links or directories.")
    hashes = {name: _hash(output / name, event) for name in INFERENCE_ARTIFACTS}
    if hashes != completion.get("artifact_sha256"):
        raise ValueError("Independent inference artifacts changed.")
    from PIL import Image
    with Image.open(output / "length_inference_qc.png") as picture:
        if picture.format != "PNG" or max(picture.size) > 4096:
            raise ValueError("Actual bounded inference QC PNG required.")
        picture.verify()
    return completion


def _validate_training_declarations(checked, spec, hashes, digest):
    model = checked["manifest"]; d = model.diagnostics
    assay = IndependentAssayContract.model_validate(spec.model_dump(include=set(IndependentAssayContract.model_fields)))
    if (model.training_contract_sha256 != digest or model.source_kind != spec.source_kind
        or model.assay_contract != assay or model.input_sha256 != {role: hashes[role] for role in ("counts", "registration", "labels", "regions")}
        or any(d.get(key) != getattr(spec, key) for key in (
            "training_ids", "validation_ids", "reference_method", "label_provenance", "feature_generation_provenance",
            "epochs", "width", "learning_rate", "seed"))
        or d.get("feature_indices") != (spec.feature_indices if spec.feature_indices is not None else list(range(350)))):
        raise ValueError("Persisted own model differs from the actual frozen training source/configuration.")


def _validate_trained_binding(checked, spec, paths, hashes, digest, event=None):
    """A self-rehashed model cannot rewrite its owning source/split contract."""
    _validate_training_declarations(checked, spec, hashes, digest)
    model = checked["manifest"]; d = model.diagnostics
    values, ids, subjects, registration, _ = _material(spec, paths, event)
    if [row.model_dump() for row in model.sample_registration] != registration:
        raise ValueError("Persisted training sample/subject registration differs.")
    from . import fragment_length_tumor_fraction as core
    _, stages = core.prepare_length_features(values, {"sig_lens": list(range(350)), "feature_mean": np.zeros(350),
        "feature_std": np.ones(350), "TF_median": 0., "TF_std": 1.})
    train = [ids.index(sid) for sid in spec.training_ids]
    local = stages["local_standardized_float32"][train]
    mean = local.mean(axis=0, dtype=np.float64); std = local.std(axis=0, dtype=np.float64); std[std == 0] = 1.
    labels = pd.read_csv(paths["labels"], dtype={"sample_id": str}, keep_default_na=False).set_index("sample_id")
    truths = labels.loc[spec.training_ids, "tumor_fraction"].to_numpy(float)
    validation_truths = labels.loc[spec.validation_ids, "tumor_fraction"].to_numpy(float)
    if (not np.array_equal(checked["arrays"]["normalization_mean.npy"], mean)
        or not np.array_equal(checked["arrays"]["normalization_std.npy"], std)
        or d.get("training_label_range") != [float(truths.min()), float(truths.max())]
        or d.get("reference_uncertainty_supplied") != ("reference_standard_error" in labels)
        or not np.array_equal(checked["validation_predictions"].reference_TF.to_numpy(float), validation_truths)):
        raise ValueError("Persisted training-only normalization/reference labels differ from actual frozen inputs.")
    _cancel(event)


def independent_length_completion_valid(manifest_path: str | Path, output_dir: str | Path,
    workspace: str | Path, *, trusted_resources=None, cancel_event=None) -> bool:
    _cancel(cancel_event)
    try:
        spec, paths, hashes, digest = read_independent_length_task_manifest(manifest_path, workspace,
            trusted_resources=trusted_resources, cancel_event=cancel_event)
        identity = hashlib.sha256(_json_bytes([digest, hashes, ADAPTER_VERSION])).hexdigest()[:16]
        output = _safe_path(output_dir)
        if not output.is_relative_to(_safe_path(workspace) / "analysis" / "methods"):
            return False
        if spec.operation == "train":
            checked = inspect_independent_length_model(output, cancel_event=cancel_event,
                completion_context=(_safe_path(manifest_path), _safe_path(workspace)))
            _validate_trained_binding(checked, spec, paths, hashes, digest, cancel_event)
            completion = _json_read(output / ".complete.json")
            return checked["manifest"].training_contract_sha256 == digest and completion.get("task_identity") == identity
        return bool(_verify_inference(output, digest, identity, cancel_event,
            completion_context=(_safe_path(manifest_path), _safe_path(workspace))))
    except InterruptedError:
        raise
    except (OSError, ValueError, PermissionError, RuntimeError, TypeError):
        return False

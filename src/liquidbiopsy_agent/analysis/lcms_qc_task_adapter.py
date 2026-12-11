"""Owned secondary D4 tasks, discovered through the existing controller.

Scientific JSON describes a policy. The controller independently inspects the
completed parent run; JSON cannot supply a trusted extraction capability.
"""
from __future__ import annotations

import hashlib
from importlib.util import find_spec
import json
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .lcms_feature_extraction import LCMSManifest
from .lcms_qc_postprocessing import (
    LCMSQCConfiguration, _regular, _safe_path, inspect_lcms_completed_output,
    run_lcms_qc_postprocessing, verify_lcms_qc_outputs,
)
from .publication import remove_generated_tree


def _hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class LCMSQCPolicy(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    version: Literal[1] = 1
    method_id: Literal["lcms_qc_postprocessing"] = "lcms_qc_postprocessing"
    completed_output: str = Field(min_length=1, max_length=1024)
    source_binding_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    configuration: LCMSQCConfiguration

    @model_validator(mode="after")
    def relative_parent(self):
        relative = Path(self.completed_output)
        if (relative.is_absolute() or ".." in relative.parts or "\\" in self.completed_output
                or ":" in self.completed_output or relative.parts[:2] != ("analysis", "methods")):
            raise ValueError("The D4 parent must be a relative completed result in this owned workspace.")
        return self


def stage_lcms_qc_policy(completed_directory, workspace, configuration, *, cancel_event=None):
    owner = _safe_path(workspace)
    parent = _safe_path(completed_directory)
    if not parent.is_relative_to(owner / "analysis/methods"):
        raise ValueError("Choose an already registered D4 result from this conversation and source.")
    binding = inspect_lcms_completed_output(parent, workspace=owner,
        limits=configuration.limits, cancel_event=cancel_event)
    spec = LCMSQCPolicy(completed_output=parent.relative_to(owner).as_posix(),
        source_binding_sha256=binding.binding_sha256, configuration=configuration)
    root = owner / "method_inputs" / uuid4().hex
    root.mkdir(parents=True, mode=0o700)
    try:
        manifest = root / "input.method.json"
        manifest.write_text(spec.model_dump_json(indent=2) + "\n", encoding="utf-8")
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("LC-MS QC configuration cancelled; no policy was retained.")
        return {"manifest_path": str(manifest), "analysis_started": False,
            "source_binding_sha256": binding.binding_sha256,
            "next": "Inspect the workspace to select this separate QC task. No filtering or correction has run."}
    except BaseException:
        remove_generated_tree(root)
        raise


def read_lcms_qc_policy(manifest_path, workspace, *, cancel_event=None):
    manifest, owner = _safe_path(manifest_path), _safe_path(workspace)
    if (not manifest.is_relative_to(owner / "method_inputs") or not _regular(manifest)
            or not 0 < manifest.stat().st_size <= 64_000):
        raise ValueError("A bounded policy in this conversation's owned method inputs is required.")
    spec = LCMSQCPolicy.model_validate_json(manifest.read_bytes())
    parent = _safe_path(owner / spec.completed_output)
    binding = inspect_lcms_completed_output(parent, workspace=owner,
        limits=spec.configuration.limits, cancel_event=cancel_event)
    if binding.binding_sha256 != spec.source_binding_sha256:
        raise ValueError("The completed D4 run changed since QC policy configuration.")
    correction = spec.configuration.correction
    if correction.mode != "none" or correction.excluded_qc_sample_ids:
        runs = LCMSManifest.model_validate_json(binding.manifest_json).runs
        pooled = {run.sample_id for run in runs if run.role == "pooled_qc"}
        excluded = set(correction.excluded_qc_sample_ids)
        if not excluded.issubset(pooled):
            raise ValueError("Every explicit excluded QC identity must name an actual pooled QC injection.")
        available = len(pooled - excluded)
        if correction.mode != "none" and available < correction.min_qc_points:
            raise ValueError(
                f"QC-only LOWESS correction requires at least {correction.min_qc_points} same-pool QC injections. "
                f"The completed extraction has {available} after exclusions. Diagnostic QC remains available."
            )
    return spec, binding


def _identity(manifest, spec):
    native = Path(__file__).with_name("lcms_qc_postprocessing.py")
    return hashlib.sha256(json.dumps([_hash(manifest), spec.source_binding_sha256,
        _hash(__file__), _hash(native)], sort_keys=True).encode()).hexdigest()[:16]


def lcms_qc_task_specs(manifest_path, workspace):
    manifest = Path(manifest_path)
    try:
        spec, _ = read_lcms_qc_policy(manifest, workspace)
        identity = _identity(manifest, spec)
        missing = []
        if spec.configuration.correction.mode != "none" and find_spec("statsmodels") is None:
            missing.append("QC-only LOWESS correction requires the statsmodels optional runtime.")
        return [{"key": "method_lcms_qc_" + identity, "title": "LC-MS Blank and Drift QC",
            "rationale": "Inspect an unchanged completed MS1 extraction using the explicitly selected blank/correction policy.",
            "command_preview": "Use this registered secondary D4 task through the shared Web or CLI agent.",
            "programmatic_api": "liquidbiopsy_agent.analysis.lcms_qc_task_adapter.run_lcms_qc_task",
            "ready": not missing, "missing_inputs": missing,
            "parameters": {"manifest_path": str(manifest), "workspace": str(Path(workspace)),
                "output_dir": str(Path(workspace) / "analysis/methods" / f"lcms_qc_{identity}_{uuid4().hex[:10]}")},
            "notes": ["Separate independent research postprocessing; original asari tables remain unchanged.",
                "Diagnostic is the default. Filtering and QC-only correction require an explicit policy.",
                "At least five eligible same-pool QCs and interior support are required for correction; no extrapolation or outcome-label tuning."]}]
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        return [{"key": "method_lcms_qc_blocked_" + hashlib.sha256(str(manifest).encode()).hexdigest()[:12],
            "title": "Review LC-MS QC Policy", "ready": False, "missing_inputs": [str(error)],
            "rationale": "Review the owned completed extraction and explicit technical QC policy.",
            "command_preview": "Correct the QC policy or completed parent; no postprocessing has run.",
            "programmatic_api": "liquidbiopsy_agent.analysis.lcms_qc_task_adapter.read_lcms_qc_policy",
            "parameters": {}, "notes": ["No corrected or filtered result is fabricated for an ineligible policy."]}]


def run_lcms_qc_task(manifest_path, workspace, output_dir, *, cancel_event=None, progress_callback=None):
    manifest, owner, output = map(_safe_path, (manifest_path, workspace, output_dir))
    digest = _hash(manifest)
    spec, binding = read_lcms_qc_policy(manifest, owner, cancel_event=cancel_event)
    if not output.is_relative_to(owner / "analysis/methods") or output.exists():
        raise ValueError("Choose a new LC-MS QC result inside this owned analysis workspace.")

    def progress(event):
        if _hash(manifest) != digest:
            raise ValueError("The LC-MS QC policy changed before publication.")
        if progress_callback:
            progress_callback(event)
        if _hash(manifest) != digest:
            raise ValueError("The LC-MS QC policy changed before publication.")

    result = run_lcms_qc_postprocessing(binding, output, spec.configuration,
        cancel_event=cancel_event, progress_callback=progress)
    if not verify_lcms_qc_outputs(output, binding=binding, configuration=spec.configuration):
        raise ValueError("The completed QC result no longer matches its source and policy.")
    summary = result["summary"]
    return {**result, "report_path": str(output / "report.md"),
        "generated_files": [str(output / name) for name in result["files"]],
        "findings": [f"Inspected {summary['feature_count']} unidentified MS1 features across {summary['sample_count']} injections.",
            f"Blank filtering: {summary['blank_filter_applied']}; drift correction: {summary['drift_correction_applied']}."],
        "limitations": summary["limitations"]}


def lcms_qc_completion_valid(marker_path, manifest_path, workspace):
    try:
        marker, manifest, owner = map(_safe_path, (marker_path, manifest_path, workspace))
        spec, binding = read_lcms_qc_policy(manifest, owner)
        receipt_path = marker.parent / "method_completion.json"
        if receipt_path.exists():
            receipt = json.loads(receipt_path.read_bytes())
            if receipt.get("task_key") != "method_lcms_qc_" + _identity(manifest, spec):
                return False
        return verify_lcms_qc_outputs(marker.parent, binding=binding, configuration=spec.configuration)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return False

"""Typed LC-MS configuration and discovery within the existing task lifecycle.

Configuration copies declared inputs into this conversation's workspace. It
does not execute asari, infer acquisition roles, or authorize an analysis.
"""
from __future__ import annotations

import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import shutil
from typing import Any
from uuid import uuid4
from pydantic import Field

from .lcms_feature_extraction import ASARI_VERSION, LCMSManifest, LCMSRun, read_manifest
from liquidbiopsy_agent.methods.contracts import ScientificInputMetadata, assess_execution
from liquidbiopsy_agent.methods.upgrade_contracts import LCMS_EXTRACTION_CONTRACT


class LCMSConfigurationRun(LCMSRun):
    # The controller can establish integrity; a user/model must not invent it.
    sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class LCMSConfiguration(LCMSManifest):
    runs: list[LCMSConfigurationRun] = Field(min_length=1, max_length=32)


def _check_cancel(cancel_event: Any) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("LC-MS configuration cancelled; no contract was retained.")


def _file_hash(path: Path, cancel_event: Any = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            _check_cancel(cancel_event)
            digest.update(chunk)
    return digest.hexdigest()


def stage_lcms_contract(source: str | Path, workspace: str | Path, spec: LCMSManifest | LCMSConfiguration,
                        *, cancel_event: Any = None) -> dict[str, Any]:
    """Make a bounded, hash-verified owned snapshot of explicit mzML runs."""
    source, workspace = Path(source).resolve(), Path(workspace).resolve()
    if source.is_file():
        source = source.parent
    inputs = {}
    snapshot_hashes = {}
    total = 0
    for run in spec.runs:
        relative = Path(run.path)
        if relative.is_absolute() or ".." in relative.parts or ":" in run.path or "\\" in run.path:
            raise ValueError("mzML paths must be relative within the attached source.")
        path = (source / relative).resolve()
        if not path.is_relative_to(source) or not path.is_file() or path.suffix.lower() != ".mzml":
            raise ValueError("Each input must be an existing mzML file inside the attached source.")
        total += path.stat().st_size
        if path.stat().st_size <= 0 or total > spec.limits.max_total_bytes:
            raise ValueError("mzML inputs are empty or exceed the declared byte limit.")
        digest = _file_hash(path, cancel_event)
        if run.sha256 is not None and digest != run.sha256:
            raise ValueError(f"Input SHA256 mismatch for {run.sample_id}.")
        inputs[run.sample_id] = path
        snapshot_hashes[run.sample_id] = digest
    if len(set(inputs.values())) != len(inputs):
        raise ValueError("Multiple injections must not alias the same source file.")
    workspace.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(workspace).free < total + 100 * 1024**2:
        raise ValueError("Insufficient free space for the conversation-owned mzML snapshot.")
    directory = workspace / "method_inputs" / uuid4().hex
    directory.mkdir(parents=True)
    try:
        runs = []
        for run in spec.runs:
            _check_cancel(cancel_event)
            target = directory / (run.sample_id + ".mzML")
            with inputs[run.sample_id].open("rb") as src, target.open("xb") as dst:
                for chunk in iter(lambda: src.read(1024 * 1024), b""):
                    _check_cancel(cancel_event)
                    dst.write(chunk)
            if _file_hash(target, cancel_event) != snapshot_hashes[run.sample_id]:
                raise ValueError("mzML source changed during configuration.")
            runs.append(LCMSRun.model_validate({**run.model_dump(), "path": target.name,
                                              "sha256": snapshot_hashes[run.sample_id]}))
        staged = LCMSManifest.model_validate({**spec.model_dump(), "runs": runs})
        manifest = directory / "input.method.json"
        manifest.write_text(staged.model_dump_json(indent=2), encoding="utf-8")
        read_manifest(manifest)
        if any(_file_hash(inputs[r.sample_id], cancel_event) != snapshot_hashes[r.sample_id] for r in spec.runs):
            raise ValueError("mzML source changed during configuration.")
        _check_cancel(cancel_event)
        return {"manifest_path": str(manifest), "runs": len(runs), "snapshot_bytes": total,
                "input_sha256": snapshot_hashes,
                "analysis_started": False,
                "input_validation": "Schema, acquisition declarations, source bounds and SHA256 only; spectrum CVs and decoded arrays are checked at execution.",
                "next": "Inspect the workspace and select an available task. Source files are unchanged."}
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise


def lcms_execution_readiness(spec: LCMSManifest):
    missing = []
    try:
        if version("asari-metabolomics") != ASARI_VERSION:
            missing.append(f"asari-metabolomics=={ASARI_VERSION}")
    except PackageNotFoundError:
        missing.append(f"asari-metabolomics=={ASARI_VERSION}")
    return assess_execution(LCMS_EXTRACTION_CONTRACT, code_available=True,
        missing_dependencies=tuple(missing), resource_root=Path("."),
        metadata=ScientificInputMetadata(specimen_type=spec.specimen_type,
            molecular_material=spec.molecular_material, representation=spec.representation,
            value_scale=spec.value_scale, units=spec.units))


def lcms_task_specs(manifest: str | Path, workspace: Path) -> list[dict[str, Any]]:
    path = Path(manifest)
    try:
        spec, inputs = read_manifest(path)
        if any(_file_hash(inputs[r.sample_id]) != r.sha256 for r in spec.runs):
            raise ValueError("LC-MS input SHA256 does not match its declared snapshot; existing results cannot be reused.")
        identity = hashlib.sha256(json.dumps([str(path.resolve()), spec.model_dump(mode="json"),
            [(r.sample_id, inputs[r.sample_id].stat().st_size) for r in spec.runs], ASARI_VERSION, 2],
            sort_keys=True).encode()).hexdigest()[:16]
        readiness = lcms_execution_readiness(spec)
        missing_inputs = [f"{g.key}: {g.reason}" for g in readiness.blockers]
        if not path.resolve().is_relative_to(workspace.resolve()):
            missing_inputs.append(
                "Use configure_lcms_features to prepare a conversation-owned input snapshot before execution; the existing external declaration is not an owned task manifest."
            )
        return [{"key": f"method_lcms_{identity}", "title": "LC-MS MS1 Feature Extraction",
            "rationale": "Run the pinned original asari CPU API on explicitly declared centroid mzML injections. " + LCMS_EXTRACTION_CONTRACT.interpretation_limits[0],
            "command_preview": f"liquid-agent lcms-features {path.name} --output <new-run-directory>",
            "programmatic_api": "liquidbiopsy_agent.analysis.lcms_feature_extraction.run_lcms_feature_extraction",
            "ready": readiness.eligible and not missing_inputs, "missing_inputs": missing_inputs,
            "parameters": {"manifest_path": str(path.resolve()),
                "output_dir": str(workspace / "analysis" / "methods" / f"lcms_{identity}_{uuid4().hex[:10]}")},
            "notes": ["Ready means the declared schema and runtime gates allow a requested attempt; execution verifies hashes, spectrum CVs, decoded arrays and resource bounds before extraction.",
                "MS1 features have no confirmed chemical identities. No RAW conversion, blank filtering or drift correction."]}]
    except (OSError, ValueError, RuntimeError) as exc:
        return [{"key": "method_invalid_" + hashlib.sha256(str(path).encode()).hexdigest()[:16],
            "title": "Review LC-MS Input Contract", "rationale": str(exc),
            "command_preview": "Correct the explicit acquisition contract; no analysis was run.",
            "programmatic_api": "liquidbiopsy_agent.analysis.lcms_feature_extraction.read_manifest",
            "ready": False, "missing_inputs": [str(exc)], "parameters": {}, "notes": [path.name]}]

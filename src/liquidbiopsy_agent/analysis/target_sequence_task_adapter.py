"""Owned, typed integration for source-derived cfRNA sequence evidence.

The controller selects a fixed native Bowtie2 capability. A scientific manifest
cannot provide a command, executable, permission grant or clinical classifier.
"""
from __future__ import annotations

import hashlib
from importlib.util import find_spec
import json
import os
from pathlib import Path
import re
import shutil
import time
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .cfrna_target_sequence_detection import (
    INDEX_SUFFIXES, MAX_FASTQ_BYTES, MAX_REFERENCE_BYTES, TargetDetectionOptions,
    TargetSequenceInput, read_nullomer_list, reverse_complement,
)
from .publication import publish_new_directory, remove_generated_tree

METHOD_ID = "cfrna_target_sequence_detection"
ADAPTER_VERSION = 1


class TargetParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    library_policy: Literal["strict", "author_fixture_compatibility"] = "strict"
    nullomer_length: int = Field(default=16, ge=8, le=32)
    min_base_quality: int = Field(default=20, ge=0, le=93)
    min_mapq: int = Field(default=10, ge=0, le=60)
    fusion_min_mapq: int = Field(default=30, ge=0, le=60)
    clip_ratio: float = Field(default=3.0, gt=1, allow_inf_nan=False)
    score_at_35: float = Field(default=64.0, allow_inf_nan=False)
    score_at_150: float = Field(default=277.0, allow_inf_nan=False)
    fusion_min_overlap: int = Field(default=5, ge=1, le=50)
    max_pairs: int = Field(default=250_000, ge=1, le=250_000)
    max_seconds: float = Field(default=600.0, gt=0, le=600, allow_inf_nan=False)
    threads: int = Field(default=1, ge=1, le=4)
    min_report_reads: int = Field(default=2, ge=1, le=100)


class TargetLibrary(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    read1_nullomers: str = Field(min_length=1, max_length=1024)
    read2_nullomers: str = Field(min_length=1, max_length=1024)
    annotations: dict[str, str] = Field(min_length=1, max_length=8)
    index_prefix: str = Field(min_length=1, max_length=1024)

    @model_validator(mode="after")
    def safe_names(self):
        if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) for name in self.annotations):
            raise ValueError("Annotation database keys must be explicit short alphanumeric names.")
        return self


class TargetSequenceConfiguration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1] = 1
    method_id: Literal["cfrna_target_sequence_detection"] = METHOD_ID
    specimen_type: Literal["plasma", "serum"]
    molecular_material: Literal["cfRNA"] = "cfRNA"
    representation: Literal["paired_fastq_reads"] = "paired_fastq_reads"
    library_orientation: Literal["R1_forward_R2_reverse"]
    library_protocol: str = Field(min_length=1, max_length=500)
    platform: str = Field(min_length=1, max_length=500)
    database_version: str = Field(min_length=1, max_length=500)
    reference_build: str = Field(min_length=1, max_length=500)
    database_provenance: str = Field(min_length=1, max_length=500)
    patient_id: str | None = Field(default=None, min_length=1, max_length=120)
    draw_id: str | None = Field(default=None, min_length=1, max_length=120)
    source_kind: Literal["observed_reads", "synthetic_fixture", "author_reference"]
    read1: str = Field(min_length=1, max_length=1024)
    read2: str = Field(min_length=1, max_length=1024)
    libraries: dict[Literal["epitope", "fusion"], TargetLibrary] = Field(min_length=1, max_length=2)
    gene_map: str | None = Field(default=None, min_length=1, max_length=1024)
    input_sha256: dict[str, str] = Field(default_factory=dict, max_length=35)
    parameters: TargetParameters = Field(default_factory=TargetParameters)

    @model_validator(mode="after")
    def consistent(self):
        if any(not v.strip() for v in (self.library_protocol, self.platform, self.database_version,
                                      self.reference_build, self.database_provenance)):
            raise ValueError("Library, platform and reference provenance must be explicit.")
        if any(not re.fullmatch(r"[0-9a-f]{64}", h) for h in self.input_sha256.values()):
            raise ValueError("Expected hashes must be lowercase SHA256 values.")
        if self.parameters.library_policy == "author_fixture_compatibility" and self.source_kind != "author_reference":
            raise ValueError("Defective-library compatibility is restricted to explicit author reference checks.")
        return self


def native_bowtie2() -> Path | None:
    """Host-configured executable only; never populated from model arguments."""
    supplied = os.environ.get("LIQUID_AGENT_BOWTIE2")
    candidates = ([Path(supplied)] if supplied else [])
    if not supplied:
        candidates.append(Path.home() / ".local/share/liquid-agent/native-tools/bowtie2-2.5.4/bin/bowtie2")
        located = shutil.which("bowtie2")
        if located:
            candidates.append(Path(located))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.resolve()
    return None


def _check(event=None):
    if event is not None and event.is_set():
        raise InterruptedError("Target-sequence operation cancelled; no completed result was published.")


def _hash(path: Path, event=None):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024**2), b""):
            _check(event)
            digest.update(chunk)
    return digest.hexdigest()


def _native_receipt(executable: Path, event=None):
    paths = {"wrapper": executable}
    for name in ("bowtie2-align-s", "bowtie2-align-l"):
        candidate = executable.parent / name
        if candidate.is_file():
            paths[name] = candidate
    return {name: _hash(path, event) for name, path in paths.items()}


def _path(root: Path, value: str) -> Path:
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts or ":" in value or "\\" in value:
        raise ValueError("Scientific input paths must be relative within the attached source.")
    candidate = root / relative
    if any((root / Path(*relative.parts[:i])).is_symlink() for i in range(1, len(relative.parts) + 1)):
        raise ValueError("Symlinked scientific inputs cannot establish an owned resource snapshot.")
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root) or not resolved.is_file() or resolved.stat().st_size <= 0:
        raise ValueError("Each declared scientific resource must be a nonempty regular source file.")
    return resolved


def _resources(root: Path, spec: TargetSequenceConfiguration):
    inputs = {"read1": _path(root, spec.read1), "read2": _path(root, spec.read2)}
    if any(p.stat().st_size > MAX_FASTQ_BYTES or not p.name.lower().endswith((".fastq", ".fq", ".fastq.gz", ".fq.gz")) for p in inputs.values()):
        raise ValueError("Each FASTQ mate must be at most 128 MiB; gene matrices are incompatible.")
    for branch, library in spec.libraries.items():
        inputs[branch + "_nullomers_1"] = _path(root, library.read1_nullomers)
        inputs[branch + "_nullomers_2"] = _path(root, library.read2_nullomers)
        for name, value in library.annotations.items():
            inputs[branch + "_annotation_" + name] = _path(root, value)
        for suffix in INDEX_SUFFIXES:
            inputs[branch + "_index" + suffix] = _path(root, library.index_prefix + suffix)
    if spec.gene_map:
        inputs["gene_map"] = _path(root, spec.gene_map)
    physical = {(p.stat().st_dev, p.stat().st_ino) for p in inputs.values()}
    if len(set(inputs.values())) != len(inputs) or len(physical) != len(inputs):
        raise ValueError("Scientific input roles cannot alias one file.")
    if sum(p.stat().st_size for k, p in inputs.items() if k not in {"read1", "read2"}) > MAX_REFERENCE_BYTES:
        raise ValueError("Reference payload exceeds the bounded 800 MiB resource budget.")
    if spec.input_sha256 and set(spec.input_sha256) != set(inputs):
        raise ValueError("Expected integrity hashes must cover every declared scientific resource.")
    return inputs


def _libraries(spec: TargetSequenceConfiguration, inputs, event=None):
    options = TargetDetectionOptions(**spec.parameters.model_dump())
    for branch in spec.libraries:
        _check(event)
        first = read_nullomer_list(inputs[branch + "_nullomers_1"], options)
        second = read_nullomer_list(inputs[branch + "_nullomers_2"], options)
        if options.library_policy == "strict" and {reverse_complement(s) for s in first} != second:
            raise ValueError("R2 nullomer library must exactly reverse-complement the R1 library.")


def read_target_manifest(path: str | Path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 64000:
        raise ValueError("Method contract must be a regular JSON file at most 64 KB.")
    path = path.resolve()
    spec = TargetSequenceConfiguration.model_validate_json(path.read_text(encoding="utf-8"))
    return spec, _resources(path.parent, spec)


def stage_target_contract(source: str | Path, workspace: str | Path,
                          spec: TargetSequenceConfiguration, *, cancel_event=None):
    source, workspace = Path(source).resolve(), Path(workspace).resolve()
    if source.is_file():
        source = source.parent
    inputs = _resources(source, spec)
    hashes = {k: _hash(p, cancel_event) for k, p in inputs.items()}
    if spec.input_sha256 and hashes != spec.input_sha256:
        raise ValueError("Scientific inputs differ from their expected SHA256 values.")
    _libraries(spec, inputs, cancel_event)
    if workspace == source or workspace.is_relative_to(source):
        raise ValueError("Owned snapshots must be outside the read-only attached source.")
    workspace.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(workspace).free < sum(p.stat().st_size for p in inputs.values()) + 768 * 1024**2:
        raise ValueError("Insufficient free space for the owned input and bounded mapping workspace.")
    root = workspace / "method_inputs" / uuid4().hex
    root.mkdir(parents=True)
    try:
        files = {}
        for role, path in inputs.items():
            suffix = ".fastq.gz" if role in {"read1", "read2"} and path.name.lower().endswith(".gz") else ".fastq" if role in {"read1", "read2"} else ".tsv"
            name = role if "_index." in role else role + suffix
            target = root / name
            with path.open("rb") as src, target.open("xb") as dst:
                for chunk in iter(lambda: src.read(1024**2), b""):
                    _check(cancel_event)
                    dst.write(chunk)
            if _hash(target, cancel_event) != hashes[role]:
                raise ValueError("A scientific input changed during snapshot creation.")
            files[role] = name
        libraries = {branch: {"read1_nullomers": files[branch + "_nullomers_1"],
            "read2_nullomers": files[branch + "_nullomers_2"],
            "annotations": {name: files[branch + "_annotation_" + name] for name in library.annotations},
            "index_prefix": branch + "_index"} for branch, library in spec.libraries.items()}
        staged = TargetSequenceConfiguration.model_validate_json(json.dumps({**spec.model_dump(mode="json"),
            "read1": files["read1"], "read2": files["read2"], "libraries": libraries,
            "gene_map": files.get("gene_map"), "input_sha256": hashes}))
        manifest = root / "input.method.json"
        manifest.write_text(staged.model_dump_json(indent=2), encoding="utf-8")
        if manifest.stat().st_size > 64000:
            raise ValueError("Snapshot contract exceeds its 64 KB limit.")
        if any(_hash(p, cancel_event) != hashes[k] for k, p in inputs.items()):
            raise ValueError("A scientific source changed while preparing configuration.")
        _check(cancel_event)
        return {"manifest_path": str(manifest), "analysis_started": False, "validation_level": "V1",
                "next": "Inspect the workspace. Configuration does not authorize mapping or clinical inference."}
    except BaseException:
        remove_generated_tree(root)
        raise


def run_target_task(manifest_path: str | Path, output_dir: str | Path, *, cancel_event=None, progress_callback=None):
    from .cfrna_target_sequence_detection import run_target_sequence_detection
    started = time.monotonic()
    _check(cancel_event)
    spec, inputs = read_target_manifest(manifest_path)
    manifest = Path(manifest_path).resolve()
    out = Path(output_dir).resolve()
    if out.exists() or out.is_relative_to(manifest.parent):
        raise ValueError("Choose a new output directory outside the read-only scientific inputs.")
    executable = native_bowtie2()
    if executable is None:
        raise ValueError("Native Bowtie2 is unavailable. Configure the host dependency; manifests cannot supply executables.")
    class Budget:
        def is_set(self):
            _check(cancel_event)
            if time.monotonic() - started >= spec.parameters.max_seconds:
                raise TimeoutError("Total target-sequence task time budget exceeded.")
            return False
    budget = Budget()
    hashes = {k: _hash(p, budget) for k, p in inputs.items()}
    manifest_hash = _hash(manifest, budget)
    executable_hashes = _native_receipt(executable, budget)
    if spec.input_sha256 and hashes != spec.input_sha256:
        raise ValueError("Scientific resource SHA256 changed; stale results cannot be reused.")
    _libraries(spec, inputs, budget)
    out.parent.mkdir(parents=True, exist_ok=True)
    stage = out.parent / ("." + out.name + ".owned-" + uuid4().hex)
    stage.mkdir()
    try:
        metadata = TargetSequenceInput(**{k: getattr(spec, k) for k in TargetSequenceInput.__dataclass_fields__})
        result = run_target_sequence_detection(inputs["read1"], inputs["read2"], stage / "inner", metadata=metadata,
            nullomer_lists={b: (inputs[b + "_nullomers_1"], inputs[b + "_nullomers_2"]) for b in spec.libraries},
            annotation_files={b: {name: inputs[b + "_annotation_" + name] for name in library.annotations} for b, library in spec.libraries.items()},
            indices={b: manifest.parent / library.index_prefix for b, library in spec.libraries.items()},
            bowtie2_executable=executable, gene_map=inputs.get("gene_map"),
            options=TargetDetectionOptions(**spec.parameters.model_dump()), cancel_event=budget, progress_callback=progress_callback)
        inner = stage / "inner"
        for name in result["artifacts"]:
            artifact = inner / name
            if artifact.stat().st_size > 256 * 1024**2:
                raise ValueError("Generated artifact exceeds the 256 MiB product cache limit.")
            artifact.rename(stage / name)
        remove_generated_tree(inner)
        summary = result["summary"]
        summary.update(source_kind=spec.source_kind, synthetic_engineering_only=spec.source_kind == "synthetic_fixture")
        (stage / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        provenance_path = stage / "provenance.json"
        provenance = json.loads(provenance_path.read_text())
        provenance.update(adapter_version=ADAPTER_VERSION, manifest_sha256=manifest_hash,
                          controller_native_sha256=executable_hashes, source_kind=spec.source_kind)
        provenance_path.write_text(json.dumps(provenance, indent=2) + "\n")
        if _hash(manifest, budget) != manifest_hash or _native_receipt(executable, budget) != executable_hashes or any(_hash(p, budget) != hashes[k] for k, p in inputs.items()):
            raise ValueError("A scientific contract, resource or controller capability changed during execution.")
        artifacts = sorted(p.name for p in stage.iterdir() if p.is_file())
        (stage / ".complete.json").write_text(json.dumps({"method_id": METHOD_ID, "artifacts": artifacts,
            "input_sha256": hashes, "manifest_sha256": manifest_hash, "validation_level": "V1"}, indent=2) + "\n")
        publish_new_directory(stage, out, check=lambda: _check(budget))
    except BaseException:
        remove_generated_tree(stage)
        raise
    return {"output_dir": str(out), "summary": summary, "report_path": str(out / "report.md"),
            "validation_level": "V1", "generated_files": [str(out / name) for name in artifacts],
            "findings": [f"Scanned {summary['input_pairs']} actual paired reads; {sum(summary['candidate_counts'].values())} reportable candidate groups."],
            "limitations": ["Source-derived experimental V1; complete original stagewise conformity and independent clinical validation pending.",
                            "Mapped reads/read pairs are not independent molecules; peptide labels do not establish antigen presentation or treatment utility."]}


def target_task_specs(path: str | Path, workspace: Path):
    path = Path(path).resolve()
    try:
        spec, inputs = read_target_manifest(path)
        hashes = {k: _hash(p) for k, p in inputs.items()}
        if spec.input_sha256 and hashes != spec.input_sha256:
            raise ValueError("Scientific resource SHA256 changed; configure a new valid snapshot.")
        _libraries(spec, inputs)
        executable = native_bowtie2()
        capability_hashes = _native_receipt(executable) if executable is not None else None
        identity = hashlib.sha256(json.dumps([str(path), spec.model_dump(mode="json"), hashes, capability_hashes, ADAPTER_VERSION], sort_keys=True).encode()).hexdigest()[:16]
        missing = [name + " dependency unavailable" for name in ("pysam", "matplotlib") if find_spec(name) is None]
        if executable is None:
            missing.append("Host native Bowtie2 unavailable; the manifest cannot select a command or executable.")
        return [{"key": "method_target_" + identity, "title": "cfRNA Target Sequence Evidence",
            "rationale": "Source-derived V1 stranded paired-read selection, alignment and explicit candidate evidence; no clinical classifier.",
            "command_preview": f"liquid-agent cfrna-targets {path.name} --output <new-run-directory>",
            "programmatic_api": "liquidbiopsy_agent.analysis.target_sequence_task_adapter.run_target_task",
            "ready": not missing, "missing_inputs": missing,
            "parameters": {"manifest_path": str(path), "output_dir": str(workspace / "analysis/methods" / ("target_" + identity + "_" + uuid4().hex[:10]))},
            "notes": ["Actual FASTQ structure, full pair correspondence and reference annotations are checked during execution.",
                      "A negative table does not establish tumour absence; original databases retain their separate rights and provenance."]}]
    except (ValueError, OSError) as exc:
        return [{"key": "method_invalid_" + hashlib.sha256(str(path).encode()).hexdigest()[:16],
            "title": "Review cfRNA Target Contract", "rationale": str(exc), "ready": False,
            "missing_inputs": [str(exc)], "parameters": {}, "command_preview": "Correct the explicit scientific contract; no analysis was run.", "notes": [path.name]}]

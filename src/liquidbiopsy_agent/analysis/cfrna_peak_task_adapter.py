"""Owned task integration for the experimental cfRNA core, with no rights grants.

Configuration computes integrity receipts locally without running discovery.
The CNN contract is recognized but remains blocked until weight rights have a
separately reviewed product resource mechanism; model input cannot grant them.
"""
from __future__ import annotations
import hashlib
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import time
from typing import Any
from uuid import uuid4
from pydantic import Field, model_validator
from .cfrna_peak_calling import PeakManifest, PeakSample, _input_path, sha256_file, _check_cancel
from liquidbiopsy_agent.methods.contracts import SHA256, ScientificInputMetadata, assess_execution
from liquidbiopsy_agent.methods.upgrade_contracts import CFRNA_PEAK_CONTRACT

ADAPTER_VERSION = 1
MAX_TOTAL_BYTES = 512 * 1024**2


def _source_profile_v2(path: str | Path) -> bool:
    """Explicit version dispatch only; historical v1 contracts stay intact."""
    value = Path(path)
    if not value.is_file() or not 0 < value.stat().st_size <= 64000:
        return False
    body = json.loads(value.read_bytes())
    return isinstance(body, dict) and type(body.get("version")) is int and body["version"] == 2


class PeakConfigurationSample(PeakSample):
    input_sha256: SHA256 | None = None
    input_index_sha256: SHA256 | None = None

    @model_validator(mode="after")
    def index_integrity(self):
        if self.input_index_sha256 and not self.input_index:
            raise ValueError("Index integrity cannot be declared without its resource path.")
        return self


class PeakConfiguration(PeakManifest):
    reference_table_sha256: SHA256 | None = None
    fasta_sha256: SHA256 | None = None
    samples: tuple[PeakConfigurationSample, ...] = Field(min_length=1, max_length=32)


def _resources(root: Path, spec: PeakManifest | PeakConfiguration):
    found = {"reference_table": _input_path(root, spec.reference_table, 16 * 1024**2),
             "fasta": _input_path(root, spec.fasta, 64 * 1024**2)}
    expected = {"reference_table": spec.reference_table_sha256, "fasta": spec.fasta_sha256}
    if len(spec.samples) > 32:
        raise ValueError("The product task scope permits at most 32 declared samples.")
    for i, sample in enumerate(spec.samples):
        key = f"sample_{i}"
        found[key] = _input_path(root, sample.input, 256 * 1024**2)
        expected[key] = sample.input_sha256
        if sample.input_index:
            found[key + "_index"] = _input_path(root, sample.input_index, 16 * 1024**2)
            expected[key + "_index"] = sample.input_index_sha256
    if sum(p.stat().st_size for p in found.values()) > MAX_TOTAL_BYTES:
        raise ValueError("Peak resources exceed the aggregate 512 MiB snapshot budget.")
    if len(set(found.values())) != len(found):
        raise ValueError("Distinct sample/reference/index roles cannot alias one source file.")
    return found, expected


def stage_peak_contract(source: str | Path, workspace: str | Path,
                        spec: PeakConfiguration, *, cancel_event: Any = None):
    from .cfrna_peak_source_profile import SourcePeakProfileConfiguration, stage_source_peak_contract
    if isinstance(spec, SourcePeakProfileConfiguration):
        return stage_source_peak_contract(source, workspace, spec, cancel_event=cancel_event)
    source, workspace = Path(source).resolve(), Path(workspace).resolve()
    if source.is_file():
        source = source.parent
    resources, expected = _resources(source, spec)
    hashes = {k: sha256_file(p, cancel_event=cancel_event) for k,p in resources.items()}
    if any(expected[k] is not None and hashes[k] != expected[k] for k in resources):
        raise ValueError("cfRNA resource differs from its supplied expected SHA256.")
    workspace.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(workspace).free < sum(p.stat().st_size for p in resources.values()) + 100 * 1024**2:
        raise ValueError("Insufficient free space for the owned cfRNA snapshot.")
    root = workspace / "method_inputs" / uuid4().hex
    root.mkdir(parents=True)
    try:
        copied = {}
        for key, path in resources.items():
            target = root / (key + path.suffix)
            with path.open("rb") as src, target.open("xb") as dst:
                for chunk in iter(lambda: src.read(1024**2), b""):
                    _check_cancel(cancel_event)
                    dst.write(chunk)
            if sha256_file(target, cancel_event=cancel_event) != hashes[key]:
                raise ValueError("A cfRNA resource changed during configuration.")
            copied[key] = target.name
        samples = []
        for i, sample in enumerate(spec.samples):
            key = f"sample_{i}"
            samples.append({**sample.model_dump(), "input": copied[key], "input_sha256": hashes[key],
                "input_index": copied.get(key + "_index"), "input_index_sha256": hashes.get(key + "_index")})
        frozen = PeakManifest.model_validate({**spec.model_dump(), "samples": tuple(samples),
            "reference_table": copied["reference_table"], "reference_table_sha256": hashes["reference_table"],
            "fasta": copied["fasta"], "fasta_sha256": hashes["fasta"]})
        manifest = root / "input.method.json"
        manifest.write_text(frozen.model_dump_json(indent=2), encoding="utf-8")
        if any(sha256_file(p, cancel_event=cancel_event) != hashes[k] for k,p in resources.items()):
            raise ValueError("A cfRNA source changed while configuration was created.")
        _check_cancel(cancel_event)
        return {"manifest_path": str(manifest), "input_sha256": hashes, "analysis_started": False,
                "validation_level": "V1", "next": "Inspect the owned contract; no peak discovery or CNN inference was executed."}
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise


def _read(path: Path, *, cancel_event: Any = None):
    if not 0 < path.stat().st_size <= 64000:
        raise ValueError("Peak task contract must be at most 64 KB.")
    spec = PeakManifest.model_validate_json(path.read_text(encoding="utf-8"))
    resources, expected = _resources(path.parent, spec)
    if any(sha256_file(p, cancel_event=cancel_event) != expected[k] for k,p in resources.items()):
        raise ValueError("A peak input differs from its frozen SHA256; completed outputs cannot be reused.")
    return spec


def peak_task_specs(manifest: str | Path, workspace: Path):
    try:
        if _source_profile_v2(manifest):
            from .cfrna_peak_source_profile import source_peak_task_specs
            return source_peak_task_specs(manifest, workspace)
    except (OSError, ValueError):
        pass  # Existing v1 invalid-contract behavior remains the fallback.
    path = Path(manifest).resolve()
    try:
        spec = _read(path)
        dependencies = [p for p in ("scipy",) if find_spec(p) is None]
        if spec.representation == "transcript_aligned_bam" and find_spec("pysam") is None:
            dependencies.append("pysam")
        readiness = assess_execution(CFRNA_PEAK_CONTRACT, code_available=True,
            missing_dependencies=tuple(dependencies), resource_root=path.parent,
            metadata=ScientificInputMetadata(molecular_material=spec.molecular_material,
                                             representation=spec.representation))
        identity = hashlib.sha256(json.dumps([str(path), spec.model_dump(mode="json"), ADAPTER_VERSION], sort_keys=True).encode()).hexdigest()[:16]
        return [{"key": "method_peak_" + identity, "title": "cfRNA Peak Analysis (Experimental Core)",
            "rationale": "Independent transcript-aligned core-only discovery and frozen quantification; V1, no CNN or complete cfPeak correspondence.",
            "command_preview": f"liquid-agent cfrna-peaks {path.name} --output <new-run-directory>",
            "programmatic_api": "liquidbiopsy_agent.analysis.cfrna_peak_task_adapter.run_peak_task",
            "ready": readiness.eligible, "missing_inputs": [g.reason for g in readiness.blockers],
            "parameters": {"manifest_path": str(path), "output_dir": str(workspace / "analysis" / "methods" / f"peak_{identity}_{uuid4().hex[:10]}")},
            "notes": list(CFRNA_PEAK_CONTRACT.interpretation_limits)}]
    except (OSError, ValueError, RuntimeError) as exc:
        return [{"key": "method_invalid_" + hashlib.sha256(str(path).encode()).hexdigest()[:16],
            "title": "Review cfRNA Peak Contract", "rationale": str(exc), "command_preview": "Correct declared resources; no analysis was run.",
            "programmatic_api": "liquidbiopsy_agent.analysis.cfrna_peak_task_adapter.peak_task_specs",
            "ready": False, "missing_inputs": [str(exc)], "parameters": {}, "notes": [path.name]}]


def run_peak_task(manifest_path: str | Path, output_dir: str | Path, *, cancel_event: Any = None,
                  progress_callback: Any = None, max_wall_seconds: float = 600):
    """Cooperative progress/time checks; this does not claim a hard RSS limit."""
    if _source_profile_v2(manifest_path):
        from .cfrna_peak_source_profile import run_source_peak_task
        return run_source_peak_task(manifest_path, output_dir, cancel_event=cancel_event,
            progress_callback=progress_callback, max_wall_seconds=max_wall_seconds)
    from .cfrna_peak_calling import run_cfrna_peak_calling
    if not 0 < max_wall_seconds <= 600:
        raise ValueError("Peak task wall budget must be between zero and 600 seconds.")
    spec = _read(Path(manifest_path).resolve(), cancel_event=cancel_event)
    if spec.parameters.iterations > 100 or spec.parameters.max_transcript_nt > 2000000 or spec.parameters.max_group_fragments > 200000:
        raise ValueError("This product profile supports at most 100 permutations, 2M nt/transcript and 200k fragments/group; do not silently change requested parameters.")
    started = time.monotonic()
    def progress(event):
        _check_cancel(cancel_event)
        if time.monotonic() - started > max_wall_seconds:
            raise TimeoutError("Cooperative cfRNA task time budget exceeded; no completed result was published.")
        if progress_callback:
            progress_callback(event)
    return run_cfrna_peak_calling(manifest_path, output_dir, cancel_event=cancel_event, progress_callback=progress)


def blocked_peak_cnn_task(path: Path):
    return [{"key": "method_invalid_cnn_" + hashlib.sha256(str(path).encode()).hexdigest()[:16],
        "title": "Review cfPeak CNN Weight Rights", "rationale": "The CNN branch is unavailable. External weight rights and author class semantics are unresolved.",
        "command_preview": "Use the supported cfPeak count or source-profile workflow when it matches the research question.",
        "programmatic_api": "liquidbiopsy_agent.analysis.cfrna_peak_task_adapter.blocked_peak_cnn_task",
        "ready": False, "missing_inputs": ["Reviewed external weight rights", "Reviewed author class semantics"], "parameters": {}, "notes": [path.name]}]

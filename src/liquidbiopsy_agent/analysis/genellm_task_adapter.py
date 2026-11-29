"""Bounded, host-authorized GeneLLM reference tasks around the frozen core.

Scientific JSON never creates a resource-use grant. FASTQ reads stay local;
the original last-padded-position pooling is retained without a clinical claim.
"""
from __future__ import annotations

from dataclasses import dataclass
import gzip
import hashlib
from importlib.util import find_spec
import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import time
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .ddpcr_task_adapter import (
    ADAPTER_VERSION, _WallBudget, _cancel, _completion_valid, _hash, _identity,
    _json, _new_staging, _publish, _read_snapshot, _role_inputs, _safe_path,
    _stage_snapshot,
)
from .publication import remove_generated_tree
from liquidbiopsy_agent.methods.contracts import SHA256
from liquidbiopsy_agent.methods.resource_access import reviewed_resource_grant

METHOD_ID = "cfrna_genellm"
TASK_PREFIX = "method_genellm_"
PURPOSE = "internal_original_conformity"
RESOURCE_HASHES = {
    "voc.pkl": "f2533744efb8f940f48ff7b5a6d095161dd5bd23d8159eec6ec58b3dcdca8af4",
    "output_model.pt": "c001660f5d41fd06b40c4c67ec92099359474f0efa2222a37512897adec4df9a",
    "kmeans_whole_Centroids.pt": "3c3968b2d8f7d98b0d76e84a113fc21e6ae91dbf04546327e7cf4efab00ffccb",
    "AdversarialTrainingClassifier_ResNet_10_ckpt.pth": "d56a5b068b66beb70155c5f3842f278da10eb5a52ca37e042f42b1eb3c41f8fb",
}
RESOURCE_ROLES = {name.rsplit(".", 1)[0]: name for name in RESOURCE_HASHES}
EXAMPLE_HASH = "bed94f5bb2efa5c06edb323cdc6e7f108e174f439b85baaa791f092df818c27a"
SCORE_LABELS = ("healthy", "colorectal", "gastric", "lung", "liver", "pancreatic")
BASE_FILES = frozenset({"summary.json", "representation.tsv", "read_qc.tsv", "inference.json", "report.md", "provenance.json"})
LIMITS = [
    "External released resources are blocked without a separately reviewed host capability; this is not a redistribution or clinical grant.",
    "Bounded FASTQ prefixes are not a complete assay, patient holdout or clinical validation.",
    "Last batch-padded-position pooling and lack of a padding mask are preserved; batch/order/selection changes can change the representation.",
    "Released ensemble softmax indexing is defective; optional research scores use explicitly repaired mean-of-ten-softmax aggregation.",
    "Source scores are uncalibrated research outputs, never disease probabilities, diagnoses or clinical cutoffs.",
    "The public example does not establish exact platform/library match, raw-to-processed equivalence or patient overlap with pretraining.",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class GeneLLMFile(_Strict):
    path: str = Field(min_length=1, max_length=240)
    sha256: SHA256 | None = None


class GeneLLMSample(_Strict):
    sample_id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,80}$")
    patient_id: str | None = Field(default=None, min_length=1, max_length=120)
    draw_id: str | None = Field(default=None, min_length=1, max_length=120)
    aliquot_id: str | None = Field(default=None, min_length=1, max_length=120)
    read1: GeneLLMFile
    read2: GeneLLMFile | None = Field(default=None,
        description="Omit or null for single_stream. Required for either paired selection read1 or read2; both actual mates are checked.")
    read_selection: Literal["single_stream", "read1", "read2"] = Field(
        description="single_stream uses one actual FASTQ in read1 and no read2. The read1/read2 selections require both actual synchronized mate files and select the named mate. A pair is not required for single_stream.")
    fastq_quality_kind: Literal["measured_phred33", "synthetic_container_quality"]
    derivation: GeneLLMFile | None = None
    material: Literal["plasma_cfRNA", "unknown", "other"]
    species: Literal["human", "unknown", "other"]
    platform: str | None = Field(default=None, min_length=1, max_length=160)
    library_protocol: str | None = Field(default=None, min_length=1, max_length=160)
    reference_build: str | None = Field(default=None, min_length=1, max_length=160)
    preprocessing: str | None = Field(default=None, min_length=1, max_length=240)
    strandedness: Literal["forward", "reverse", "unstranded", "unknown"]
    read_orientation: Literal["stored_read_orientation"]
    human_mapping: Literal["reviewed_human_mapped", "released_example_provenance", "unknown"]
    quality_preprocessing: Literal["reviewed", "released_example_provenance", "unknown"]
    human_mapping_review_id: str | None = Field(default=None, min_length=1, max_length=120)
    preprocessing_review_id: str | None = Field(default=None, min_length=1, max_length=120)
    original_example_sha256: SHA256 | None = None

    @model_validator(mode="after")
    def mate_selection(self):
        if (self.read_selection == "single_stream") != (self.read2 is None):
            raise ValueError("Single-stream input requires one file; paired selection requires both actual mate files.")
        for value in (self.platform, self.library_protocol, self.reference_build, self.preprocessing):
            if value is not None and not value.strip():
                raise ValueError("Whitespace is not an actual assay or preprocessing declaration.")
        return self


class GeneLLMConfiguration(_Strict):
    method_id: Literal["cfrna_genellm"] = METHOD_ID
    source_kind: Literal["observed_assay", "author_reference", "synthetic_fixture"]
    samples: tuple[GeneLLMSample, ...] = Field(min_length=1, max_length=8)
    output_mode: Literal["representation", "research_scores"] = "representation"
    precision: Literal["bfloat16", "float32"] = "bfloat16"
    selection: Literal["stored_order_prefix", "stable_id_hash"] = "stored_order_prefix"
    seed: int = Field(default=0, ge=0, lt=2**32)
    max_reads: int = Field(default=128, ge=1, le=128)
    max_scan_reads: int = Field(default=4096, ge=1, le=4096)
    max_sequence_length: int = Field(default=1006, ge=7, le=1006)
    batch_size: int = Field(default=16, ge=1, le=16)
    max_fastq_bytes: int = Field(default=16*1024**2, ge=1, le=64*1024**2)
    max_expanded_fastq_bytes: int = Field(default=16*1024**2, ge=1, le=64*1024**2)
    max_total_bytes: int = Field(default=1024*1024**2, ge=768*1024**2, le=2*1024**3)
    max_rss_bytes: int = Field(default=2*1024**3, ge=512*1024**2, le=2*1024**3)
    max_wall_seconds: float = Field(default=600., gt=0, le=600)
    resources: dict[str, GeneLLMFile] | None = None

    @model_validator(mode="after")
    def identities(self):
        if len({s.sample_id for s in self.samples}) != len(self.samples):
            raise ValueError("Sample IDs must be unique; patient identity is not inferred from a filename.")
        if self.max_reads > self.max_scan_reads:
            raise ValueError("Requested reads cannot exceed the explicitly inspected FASTQ prefix.")
        if self.resources is not None and set(self.resources) != set(RESOURCE_HASHES):
            raise ValueError("The owned resource map must contain the exact four original resource filenames.")
        return self


@dataclass(frozen=True)
class TrustedGeneLLMResearchResources:
    """Host-created, ephemeral capability, deliberately absent from tool JSON."""
    curated_root: Path
    workspace_root: Path
    grant_id: str
    registry_sha256: str
    resource_hashes: tuple[tuple[str, str], ...]
    license: str
    expires_at: float
    purpose: str = PURPOSE


def trusted_genellm_resources(curated_root: str | Path, workspace: str | Path, *, ttl_seconds: float = 600.):
    """Host factory reads an existing reviewed scope; never writes a grant."""
    if type(ttl_seconds) not in (int, float) or not 0 < ttl_seconds <= 600:
        raise ValueError("Host capability lifetime is bounded at 600 seconds.")
    grant = reviewed_resource_grant(METHOD_ID, dict(RESOURCE_HASHES), purpose=PURPOSE)
    if grant is None:
        return None
    curated, owner = _safe_path(curated_root), _safe_path(workspace)
    if not curated.is_dir() or curated.is_relative_to(owner) or owner.is_relative_to(curated):
        raise ValueError("Curated originals and the owned conversation workspace must be separate trees.")
    return TrustedGeneLLMResearchResources(curated, owner, grant.grant_id, grant.registry_sha256,
        grant.resource_sha256, grant.license, time.monotonic()+ttl_seconds)


def _require_capability(cap, workspace: Path, spec: GeneLLMConfiguration | None = None):
    if type(cap) is not TrustedGeneLLMResearchResources:
        raise PermissionError("Original GeneLLM resources are blocked by default; task JSON cannot provide a host resource capability.")
    if cap.purpose != PURPOSE or time.monotonic() >= cap.expires_at or _safe_path(cap.workspace_root) != _safe_path(workspace):
        raise PermissionError("GeneLLM host capability is expired or bound to another workspace/purpose.")
    grant = reviewed_resource_grant(METHOD_ID, dict(RESOURCE_HASHES), purpose=PURPOSE)
    if grant is None or (grant.grant_id, grant.registry_sha256, grant.resource_sha256, grant.license) != (cap.grant_id, cap.registry_sha256, cap.resource_hashes, cap.license):
        raise PermissionError("The exact reviewed host resource scope is missing or changed.")
    if dict(cap.resource_hashes) != RESOURCE_HASHES or len(cap.resource_hashes) != 4:
        raise PermissionError("GeneLLM capability requires the exact original four-resource hash map.")
    if spec is not None and spec.resources is not None and {name: f.sha256 for name, f in spec.resources.items()} != RESOURCE_HASHES:
        raise PermissionError("Owned GeneLLM resource hashes no longer match the reviewed scope.")
    _safe_path(cap.curated_root)
    return cap


def _fastq_declarations(spec):
    result = {}
    for i, sample in enumerate(spec.samples):
        for mate in ("read1", "read2"):
            item = getattr(sample, mate)
            if item is None:
                continue
            if not item.path.lower().endswith((".fastq", ".fq", ".fastq.gz", ".fq.gz", ".gz")):
                raise ValueError("An actual FASTQ file is required; count matrices and serialized read objects are not product inputs.")
            result[f"sample_{i}_{mate}"] = (item.path, item.sha256, spec.max_fastq_bytes, {".fastq", ".fq", ".gz"})
        if sample.derivation is not None:
            result[f"sample_{i}_derivation"] = (sample.derivation.path, sample.derivation.sha256, 16000, {".json"})
    return result


def _owned_roles(root, spec):
    if spec.resources is None:
        raise ValueError("Controller-owned resource files are missing.")
    declarations = _fastq_declarations(spec)
    for role, name in RESOURCE_ROLES.items():
        item = spec.resources[name]
        declarations[role] = (item.path, item.sha256, 400_000_000 if name != "voc.pkl" else 1_000_000, {Path(name).suffix})
    return _role_inputs(root, declarations, spec.max_total_bytes)


def _freeze(spec, files, hashes):
    value = spec.model_dump(mode="json")
    for i, sample in enumerate(value["samples"]):
        for mate in ("read1", "read2", "derivation"):
            role = f"sample_{i}_{mate}"
            if role in files:
                sample[mate] = {"path": files[role], "sha256": hashes[role]}
    value["resources"] = {name: {"path": files[role], "sha256": hashes[role]} for role, name in RESOURCE_ROLES.items()}
    return GeneLLMConfiguration.model_validate_json(json.dumps(value))


def _native(spec, *, require_ready=False):
    return spec  # The frozen core accepts reads, not a separate file-manifest schema.


def stage_genellm_contract(source, workspace, spec: GeneLLMConfiguration, *, trusted_resources=None, cancel_event=None):
    source, owner = _safe_path(source), _safe_path(workspace)
    cap = _require_capability(trusted_resources, owner)
    if spec.resources is not None:
        raise ValueError("Only the host controller supplies resource files when staging a new configuration.")
    budget = _WallBudget(cancel_event, spec.max_wall_seconds)
    def roles(root, value):
        paths, expected = _role_inputs(root, _fastq_declarations(value), value.max_total_bytes)
        declarations = {role: (name, RESOURCE_HASHES[name], 400_000_000 if name != "voc.pkl" else 1_000_000, {Path(name).suffix}) for role, name in RESOURCE_ROLES.items()}
        resource_paths, resource_hashes = _role_inputs(cap.curated_root, declarations, value.max_total_bytes)
        if sum(p.stat().st_size for p in (*paths.values(), *resource_paths.values())) > value.max_total_bytes:
            raise ValueError("FASTQ plus exact original resources exceed the aggregate snapshot budget.")
        identities = [(p.stat().st_dev, p.stat().st_ino) for p in (*paths.values(), *resource_paths.values())]
        if len(set(identities)) != len(identities):
            raise ValueError("FASTQ and resource roles cannot alias one physical file.")
        capacity_parent = owner
        while not capacity_parent.exists(): capacity_parent = capacity_parent.parent
        need = sum(p.stat().st_size for p in (*paths.values(), *resource_paths.values()))+2*1024**3
        if shutil.disk_usage(capacity_parent).free < need:
            raise ValueError("Snapshot plus a 2 GiB working reserve require more available disk space.")
        return {**paths, **resource_paths}, {**expected, **resource_hashes}
    result = _stage_snapshot(source, owner, spec, roles, _freeze, _native, METHOD_ID, cancel_event=budget)
    try:
        _require_capability(cap, owner)
    except BaseException:
        remove_generated_tree(Path(result["manifest_path"]).parent)
        raise
    return result


def read_genellm_manifest(path, *, cancel_event=None):
    return _read_snapshot(_safe_path(path), GeneLLMConfiguration, _owned_roles, _native, METHOD_ID, cancel_event=cancel_event)


def _known_assay_declaration(value):
    if value is None:
        return False
    normalized = re.sub(r"[\s_-]+", " ", value.strip().casefold())
    return normalized not in {"", "unknown", "unspecified", "not specified", "not available",
                             "unavailable", "not known", "n/a", "na", "none", "null"}


def _read_assay(sample, spec):
    if sample.material != "plasma_cfRNA" or sample.species != "human":
        raise ValueError("Unknown or incompatible material/species cannot become a plasma cfRNA representation.")
    released = (spec.source_kind == "author_reference" and sample.original_example_sha256 == EXAMPLE_HASH
        and sample.human_mapping == sample.quality_preprocessing == "released_example_provenance")
    reviewed = (sample.human_mapping == "reviewed_human_mapped" and sample.quality_preprocessing == "reviewed"
        and _known_assay_declaration(sample.human_mapping_review_id)
        and _known_assay_declaration(sample.preprocessing_review_id))
    known = all(_known_assay_declaration(value) for value in (sample.platform, sample.library_protocol, sample.reference_build, sample.preprocessing)) and sample.strandedness != "unknown"
    if not released and (not reviewed or not known):
        raise ValueError("Actual mapping/QC reviews and known platform/library/reference/preprocessing/strand are required; no assay is invented.")
    if spec.output_mode == "research_scores" and (not reviewed or not known):
        raise ValueError("Unknown reference-example assay information cannot authorize optional research classifier scores.")
    if not released and sample.fastq_quality_kind != "measured_phred33":
        raise ValueError("Synthetic FASTQ container qualities cannot be presented as measured assay QC.")
    return {"released_example_provenance": released, "known_assay_fields": known,
            "human_mapping_status": sample.human_mapping, "preprocessing_status": sample.quality_preprocessing}


def _record(stream, spec, *, mate, event, state):
    _cancel(event)
    header = stream.readline(1024)
    if not header: return None
    sequence = stream.readline(spec.max_sequence_length+3)
    plus = stream.readline(1024)
    quality = stream.readline(spec.max_sequence_length+3)
    state[0] += sum(map(len, (header, sequence, plus, quality)))
    if state[0] > spec.max_expanded_fastq_bytes:
        raise ValueError("Expanded FASTQ prefix exceeds its explicit byte budget.")
    if any(not line.endswith(b"\n") for line in (header, sequence, plus, quality)):
        raise ValueError("FASTQ requires four complete bounded lines per record.")
    header, sequence, plus, quality = (line.rstrip(b"\r\n") for line in (header, sequence, plus, quality))
    if not header.startswith(b"@") or not plus.startswith(b"+") or not 1 <= len(sequence) <= spec.max_sequence_length or len(quality) != len(sequence):
        raise ValueError("Malformed FASTQ structure or sequence/quality length; raw record content is withheld.")
    if set(sequence)-set(b"ACGTN") or any(c < 33 or c > 126 for c in quality):
        raise ValueError("FASTQ contains noncanonical/lowercase bases or invalid Phred+33 characters; no silent conversion.")
    identifier = header[1:].split()[0] if header[1:].split() else b""
    if not identifier or len(identifier) > 200 or any(c < 33 or c > 126 for c in identifier):
        raise ValueError("FASTQ read ID is empty, oversized or non-ASCII.")
    suffix = identifier[-2:]
    if suffix in (b"/1", b"/2"):
        if suffix != (b"/1" if mate == "read1" else b"/2"):
            raise ValueError("Explicit mate selection contradicts FASTQ mate suffixes.")
        identifier = identifier[:-2]
    if plus[1:] and plus[1:].split()[0].removesuffix(b"/1").removesuffix(b"/2") != identifier:
        raise ValueError("FASTQ optional plus-line identifier disagrees with its record.")
    return identifier.decode("ascii"), sequence.decode("ascii")


def read_fastq_prefix(sample, spec, paths, index, *, cancel_event=None):
    from contextlib import ExitStack
    result, seen, expanded, more = [], set(), {}, []
    with ExitStack() as stack:
        streams = {}
        for mate in ("read1", "read2"):
            if getattr(sample, mate) is None: continue
            path = paths[f"sample_{index}_{mate}"]
            stream = gzip.open(path, "rb") if path.suffix == ".gz" else path.open("rb")
            streams[mate] = stack.enter_context(stream); expanded[mate] = [0]
        for _ in range(spec.max_scan_reads):
            records = {mate: _record(stream, spec, mate=mate, event=cancel_event, state=expanded[mate]) for mate, stream in streams.items()}
            if any(row is None for row in records.values()):
                if not all(row is None for row in records.values()):
                    raise ValueError("Paired FASTQ files have unmatched prefix record counts.")
                break
            if len({row[0] for row in records.values()}) != 1:
                raise ValueError("Paired FASTQ record IDs are not synchronized; reads are never merged by row number alone.")
            selected = records["read2" if sample.read_selection == "read2" else "read1"]
            if selected[0] in seen: raise ValueError("Duplicate read ID in the bounded FASTQ prefix.")
            seen.add(selected[0]); result.append(selected)
        else:
            more = [bool(stream.read(1)) for stream in streams.values()]
            if len(set(more)) > 1: raise ValueError("Paired FASTQ files have inconsistent bounded-prefix endings.")
    if not result: raise ValueError("An empty FASTQ is not an executable cfRNA sample.")
    return result, {"inspected_reads": len(result), "entire_fastq_validated": not any(more),
        "input_scope": "bounded_stored_order_fastq_prefix", "expanded_prefix_bytes": {k: v[0] for k, v in expanded.items()},
        "mate_selection": sample.read_selection, "mates_synchronized_in_inspected_prefix": sample.read2 is not None,
        "strand": sample.strandedness, "orientation": "stored_read_orientation_no_extra_reverse_complement"}


def _qualified_inputs(spec, paths, *, cancel_event=None, token_check=True):
    missing = [name for name in ("torch", "numpy", "matplotlib") if find_spec(name) is None]
    if missing: raise ValueError("Missing local CPU dependencies: "+", ".join(missing))
    if os.name != "posix" or shutil.which("ps") is None:
        raise ValueError("This bounded GeneLLM task profile requires tested POSIX worker RSS enforcement; Windows is not claimed supported.")
    vocabulary = None
    if token_check:
        from .cfrna_genellm import load_vocabulary
        vocabulary = load_vocabulary(paths["voc"], expected_sha256=RESOURCE_HASHES["voc.pkl"], cancel_event=cancel_event)
    reads, audits = [], []
    for i, sample in enumerate(spec.samples):
        assay = _read_assay(sample, spec)
        if assay["released_example_provenance"]:
            if sample.derivation is None:
                raise ValueError("Released processed sequences need an owned, explicit FASTQ derivation receipt; their qualities are not raw sequencing QC.")
            derivation = json.loads(paths[f"sample_{i}_derivation"].read_bytes())
            keys = {"original_example_sha256", "fastq_sha256", "prefix_read_count", "synthetic_container_quality", "entire_original_sample_decoded", "orientation"}
            if (not isinstance(derivation, dict) or set(derivation) != keys or derivation["original_example_sha256"] != EXAMPLE_HASH
                or derivation["fastq_sha256"] != sample.read1.sha256 or type(derivation["prefix_read_count"]) is not int
                or not 1 <= derivation["prefix_read_count"] <= 128 or derivation["entire_original_sample_decoded"] is not False
                or derivation["synthetic_container_quality"] is not True or sample.fastq_quality_kind != "synthetic_container_quality"
                or sample.read_selection != "single_stream" or derivation["orientation"] != "stored_read_orientation"):
                raise ValueError("Released-prefix derivation does not identify the actual bounded FASTQ container and source scope.")
        records, audit = read_fastq_prefix(sample, spec, paths, i, cancel_event=cancel_event)
        if assay["released_example_provenance"] and len(records) != derivation["prefix_read_count"]:
            raise ValueError("Released-prefix record count differs from its explicit derivation receipt.")
        eligible = [(name, seq) for name, seq in records if "N" not in seq and len(seq) >= 7]
        if not eligible: raise ValueError("FASTQ prefix has no eligible nonambiguous seven-base-or-longer human cfRNA reads.")
        if spec.selection == "stable_id_hash": eligible.sort(key=lambda row: (hashlib.sha256(f"{spec.seed}:{row[0]}".encode()).digest(), row[0]))
        selected = eligible[:spec.max_reads]
        for start in range(0, len(selected), spec.batch_size):
            batch = selected[start:start+spec.batch_size]
            length = max(len(seq)-6+1 for _, seq in batch)
            if len(batch)*12*length*length > 32_000_000:
                raise ValueError("Actual batch/sequence layout exceeds the original core attention-cell limit; choose an explicit smaller batch.")
        if vocabulary is not None:
            for _, seq in selected:
                _cancel(cancel_event); vocabulary.tokenize(seq)
        reads.append(records); audits.append({**audit, **assay, "eligible_prefix_reads": len(eligible),
            "fastq_quality_kind": sample.fastq_quality_kind,
            "requested_max_reads": spec.max_reads, "source_1000_token_cap": True, "long_reads_rejected_not_silently_truncated": True})
    return reads, audits


def _safe_error(exc):
    if isinstance(exc, ValidationError): return "; ".join(".".join(map(str, e["loc"]))+": "+e["msg"] for e in exc.errors(include_input=False, include_url=False))
    if isinstance(exc, TimeoutError): return "GeneLLM task exceeded its explicit wall-clock budget."
    if isinstance(exc, PermissionError): return str(exc)
    if isinstance(exc, OSError): return "GeneLLM filesystem/stream qualification failed; raw paths and records are withheld."
    return str(exc)


def genellm_task_specs(path, workspace, *, trusted_resources=None):
    path, owner = Path(path), Path(workspace)
    try:
        path, owner = _safe_path(path), _safe_path(owner)
        if not path.is_relative_to(owner): raise ValueError("GeneLLM task requires its owned conversation snapshot.")
        cap = _require_capability(trusted_resources, owner)
        started = time.monotonic()
        if not path.is_file() or not 0 < path.stat().st_size <= 64000: raise ValueError("GeneLLM contract must be a bounded 64 KB file.")
        metadata = GeneLLMConfiguration.model_validate_json(path.read_bytes())
        budget = _WallBudget(seconds=metadata.max_wall_seconds, started=started)
        spec, paths, hashes, _, _ = read_genellm_manifest(path, cancel_event=budget)
        _require_capability(cap, owner, spec)
        _qualified_inputs(spec, paths, cancel_event=budget)
        identity = _identity(path, spec, hashes, METHOD_ID)
        return [{"key": TASK_PREFIX+identity, "title": "GeneLLM cfRNA Research Representation (Experimental)",
            "rationale": "Run bounded CPU inference using the reviewed original resource hashes; no calibrated cancer probability.",
            "ready": True, "missing_inputs": [], "parameters": {"manifest_path": str(path), "output_dir": str(owner/"analysis/methods"/f"genellm_{identity}_{uuid4().hex[:10]}")},
            "command_preview": f"liquid-agent genellm-cfrna {path.name} --output <new-run-directory>",
            "programmatic_api": "liquidbiopsy_agent.analysis.genellm_task_adapter.run_genellm_task",
            "notes": ["A fresh host capability must be injected separately at execution; task parameters contain no rights grant.",
                "Readiness reads real FASTQ and vocabulary but runs no encoder, centroid assignment or classifier.", *LIMITS]}]
    except (OSError, ValueError, RuntimeError) as exc:
        error = _safe_error(exc)
        return [{"key": "method_invalid_"+hashlib.sha256(str(path).encode()).hexdigest()[:16], "title": "Review GeneLLM Research Contract",
            "rationale": error, "ready": False, "missing_inputs": [error], "parameters": {}, "notes": [path.name]}]


def _worker(send, cancel, manifest_path, result_path):
    """Spawned CPU worker. No unsafe loader, upstream script or network call."""
    try:
        from . import cfrna_genellm as core
        # A fresh spawn permits thread limits before tensor work starts. The
        # frozen core's later restoration then remains within this worker limit.
        core.torch.set_num_threads(1)
        core.torch.set_num_interop_threads(1)
        spec, paths, _, _, _ = read_genellm_manifest(manifest_path, cancel_event=cancel)
        if core.RELEASED_HASHES != RESOURCE_HASHES or core.MODEL_LABELS != SCORE_LABELS: raise ValueError("Frozen core/resource/label contract mismatch.")
        reads, audits = _qualified_inputs(spec, paths, cancel_event=cancel)
        resource = core.load_released_resources(Path(manifest_path).parent, research_permission_confirmed=True,
            precision=spec.precision, timeout_seconds=spec.max_wall_seconds, cancel_event=cancel)
        output = []
        for i, (sample, records, audit) in enumerate(zip(spec.samples, reads, audits)):
            known = audit["known_assay_fields"]
            assay = core.GeneLLMAssay(sample.material, sample.species, sample.platform or "unknown_public_example_platform",
                sample.library_protocol or "unknown_public_example_library", sample.reference_build or "unknown_public_example_reference",
                sample.preprocessing or "unknown_public_example_preprocessing", sample.read_orientation)
            value = core.infer_sample([core.GeneLLMRead(name, sequence, True, True) for name, sequence in records], resource,
                assay=assay, max_reads=spec.max_reads, batch_size=spec.batch_size, selection=spec.selection, seed=spec.seed,
                research_scores=spec.output_mode == "research_scores", timeout_seconds=spec.max_wall_seconds, cancel_event=cancel)
            if value.status != "research_representation" or value.normalized_representation is None:
                raise ValueError("No complete nonconstant research representation; no partial scientific output is published.")
            receipt = {k: v for k, v in value.receipt.items() if k != "assay"}
            receipt["assay_fields_known"] = known
            output.append({"sample_id": sample.sample_id, "status": value.status, "representation": value.representation.tolist(),
                "normalized_representation": value.normalized_representation.tolist(), "source_model_scores": value.source_model_scores,
                "read_statistics": value.read_statistics, "input_audit": audit, "receipt": receipt})
        resource_receipt = {**resource.receipt, "encoder_parameter_tensors_forward_used": 148,
            "worker_cpu_intraop_threads": core.torch.get_num_threads(),
            "worker_cpu_interop_threads": core.torch.get_num_interop_threads(),
            "classifier_forward_executed": spec.output_mode == "research_scores",
            "classifier_parameter_tensors_forward_used": 460 if spec.output_mode == "research_scores" else 0}
        _json(Path(result_path), {"samples": output, "active_cluster_ids": list(resource.active_cluster_ids), "resource_receipt": resource_receipt})
        send.send({"status": "complete"})
    except BaseException as exc:
        # Never send an exception's raw FASTQ/header/path payload across worker IPC.
        category = "cancelled" if isinstance(exc, InterruptedError) else "timeout" if isinstance(exc, TimeoutError) else "failed"
        send.send({"status": category, "error_type": type(exc).__name__, "message": "Bounded GeneLLM CPU worker failed; no partial result is valid."})
    finally:
        send.close()


def _rss_bytes(pid):
    process = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, timeout=2)
    if process.returncode not in (0, 1): raise RuntimeError("Worker RSS monitor failed; execution is stopped rather than unbounded.")
    value = process.stdout.strip()
    return int(value)*1024 if value else 0


def _run_worker(manifest, destination, spec, budget, *, progress_callback=None):
    ctx = mp.get_context("spawn"); receive, send = ctx.Pipe(duplex=False); event = ctx.Event()
    worker = ctx.Process(target=_worker, args=(send, event, str(manifest), str(destination)), daemon=True)
    worker.start(); send.close(); peak, outcome, last_progress = 0, None, 0.
    try:
        while worker.is_alive():
            _cancel(budget)
            rss = _rss_bytes(worker.pid); peak = max(peak, rss)
            if rss > spec.max_rss_bytes: raise MemoryError("GeneLLM worker exceeded the explicit RSS limit; no completed output was published.")
            if outcome is None and receive.poll(.1): outcome = receive.recv()
            else: worker.join(timeout=.1)
            if progress_callback and time.monotonic()-last_progress >= 2:
                progress_callback({"stage": "genellm_cpu", "message": "Running a bounded local CPU reference worker; no raw reads are transmitted."})
                last_progress = time.monotonic()
        worker.join(timeout=1)
        if outcome is None and receive.poll(): outcome = receive.recv()
        _cancel(budget)
        if worker.exitcode != 0 or not outcome or outcome.get("status") != "complete":
            if outcome and outcome.get("status") == "cancelled": raise InterruptedError("GeneLLM worker cancelled.")
            if outcome and outcome.get("status") == "timeout": raise TimeoutError("GeneLLM worker timed out.")
            raise ValueError("GeneLLM CPU worker did not produce a complete verified representation.")
        return {"peak_observed_worker_rss_bytes": peak, "rss_sample_interval_seconds": .1,
            "rss_enforcement": "POSIX_ps_parent_monitor_terminate_then_kill", "worker_exitcode": worker.exitcode}
    finally:
        event.set()
        if worker.is_alive(): worker.terminate(); worker.join(timeout=2)
        if worker.is_alive(): worker.kill(); worker.join(timeout=2)
        receive.close(); worker.close()


def _required(spec):
    return BASE_FILES | frozenset(f"sample_{i}_read_qc.png" for i in range(len(spec.samples)))


def _plot(path, row):
    from liquidbiopsy_agent.visualization.figure_export import save_figure
    from liquidbiopsy_agent.visualization.figure_style import PRIMARY, plot_context, style_axes
    with plot_context():
        import matplotlib
        matplotlib.use("Agg")
        from matplotlib import pyplot as plt
        stats = row["read_statistics"]
        fig, ax = plt.subplots(figsize=(6, 3.5))
        keys = ["used_reads", "ambiguous", "short", "sampled_out"]
        ax.bar(["Used", "Ambiguous", "Short", "Sampled out"], [stats[k] for k in keys],
               color=[PRIMARY, "#8895A3", "#8895A3", "#8895A3"])
        ax.set(ylabel="Reads in inspected prefix", title="Bounded cfRNA read coverage")
        style_axes(ax, grid="y")
        fig.tight_layout(); save_figure(fig, path, dpi=120); plt.close(fig)


def run_genellm_task(manifest_path, output_dir, *, trusted_resources=None, cancel_event=None, progress_callback=None):
    manifest, output = _safe_path(manifest_path), _safe_path(output_dir)
    if type(trusted_resources) is not TrustedGeneLLMResearchResources:
        raise PermissionError("GeneLLM execution requires a separate reviewed host capability.")
    owner = _safe_path(trusted_resources.workspace_root)
    cap = _require_capability(trusted_resources, owner)
    if not manifest.is_relative_to(owner) or not output.is_relative_to(owner) or output.is_relative_to(_safe_path(cap.curated_root)):
        raise ValueError("GeneLLM task input/output must belong to the authorized conversation; curated originals are read-only.")
    started = time.monotonic()
    if not manifest.is_file() or not 0 < manifest.stat().st_size <= 64000: raise ValueError("GeneLLM contract must be a bounded 64 KB file.")
    try:
        metadata = GeneLLMConfiguration.model_validate_json(manifest.read_bytes())
        budget = _WallBudget(cancel_event, metadata.max_wall_seconds, started)
        spec, paths, hashes, manifest_hash, _ = read_genellm_manifest(manifest, cancel_event=budget)
        _require_capability(cap, owner, spec)
        _qualified_inputs(spec, paths, cancel_event=budget)
    except (TimeoutError, InterruptedError):
        raise
    except (OSError, ValueError) as exc:
        raise ValueError(_safe_error(exc)) from None
    staging = _new_staging(output, manifest)
    try:
        worker_result = staging/"worker.json"
        execution = _run_worker(manifest, worker_result, spec, budget, progress_callback=progress_callback)
        if not worker_result.is_file() or not 0 < worker_result.stat().st_size <= 32*1024**2:
            raise ValueError("GeneLLM worker returned an invalid bounded result file.")
        body = json.loads(worker_result.read_bytes()); worker_result.unlink()
        if len(body["samples"]) != len(spec.samples): raise ValueError("GeneLLM worker sample identity/count mismatch.")
        active = body["active_cluster_ids"]
        if (not isinstance(active, list) or len(active) != 1994 or len(set(active)) != 1994
            or any(type(i) is not int or not 0 <= i < 2000 for i in active) or active != sorted(active)):
            raise ValueError("Actual active source-centroid identities are invalid.")
        for i, row in enumerate(body["samples"]):
            if row["sample_id"] != spec.samples[i].sample_id or len(row["representation"]) != 1994 or len(row["normalized_representation"]) != 1994:
                raise ValueError("GeneLLM representation dimensions or sample identity mismatch.")
            if spec.output_mode == "representation" and row["source_model_scores"] is not None:
                raise ValueError("Default representation mode must not publish classifier scores.")
            counts, normalized = row["representation"], row["normalized_representation"]
            if (any(type(n) is not int or not 0 <= n <= spec.max_reads for n in counts)
                or any(type(n) not in (int, float) or not math.isfinite(n) or not 0 <= n <= 1 for n in normalized)
                or not 1 <= row["read_statistics"]["used_reads"] <= spec.max_reads or sum(counts) != row["read_statistics"]["used_reads"]):
                raise ValueError("Invalid bounded occupancy or read-coverage values returned by the worker.")
            if spec.output_mode == "research_scores":
                scores = row["source_model_scores"]
                if (not isinstance(scores, dict) or set(scores) != set(SCORE_LABELS)
                    or any(type(v) not in (float, int) or not math.isfinite(v) or not 0 <= v <= 1 for v in scores.values())
                    or not math.isclose(sum(scores.values()), 1., rel_tol=1e-5, abs_tol=1e-5)):
                    raise ValueError("Optional research scores require all six exact source labels and a finite normalized distribution.")
            _cancel(budget); _plot(staging/f"sample_{i}_read_qc.png", row)
        import csv
        with (staging/"representation.tsv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream, delimiter="\t"); writer.writerow(["sample_id", "active_cluster_index", "original_source_cluster_id", "occupancy", "normalized_occupancy"])
            for row in body["samples"]:
                for j, (count, value) in enumerate(zip(row["representation"], row["normalized_representation"])):
                    writer.writerow([row["sample_id"], j, active[j], count, value])
        with (staging/"read_qc.tsv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream, delimiter="\t"); writer.writerow(["sample_id", "candidate_reads", "used_reads", "ambiguous", "short", "sampled_out"])
            for row in body["samples"]: writer.writerow([row["sample_id"], *[row["read_statistics"][k] for k in ("candidate_reads", "used_reads", "ambiguous", "short", "sampled_out")]])
        _json(staging/"inference.json", body)
        findings = [f"Generated {len(spec.samples)} bounded original-model cfRNA research representations.", "Clinical probability and diagnosis are withheld; a prefix is not a whole-sample assay."]
        summary = {"method_id": METHOD_ID, "validation_level": "V1", "execution_state": "experimental_genellm_representation_complete",
            "scientific_result_available": True, "source_kind": spec.source_kind, "sample_count": len(spec.samples),
            "output_mode": spec.output_mode, "clinical_probability": None, "diagnosis": None, "clinical_validation": False,
            "resource_sha256": RESOURCE_HASHES, "manifest_sha256": manifest_hash, "input_sha256": hashes,
            "findings": findings, "limitations": LIMITS, "worker": execution, "wall_seconds": time.monotonic()-started}
        _json(staging/"summary.json", summary)
        _json(staging/"provenance.json", {"method_id": METHOD_ID, "adapter_version": ADAPTER_VERSION, "manifest_sha256": manifest_hash,
            "input_sha256": hashes, "resource_sha256": RESOURCE_HASHES, "host_grant_id": cap.grant_id,
            "host_registry_sha256": cap.registry_sha256, "host_scope": PURPOSE, "source_kind": spec.source_kind,
            "raw_sequences_published": False, "patient_identity_published": False, "full_assay_claimed": False,
            "selection": spec.selection, "seed": spec.seed, "batch_size": spec.batch_size, "precision": spec.precision,
            "max_reads": spec.max_reads, "sequence_limit": spec.max_sequence_length, "pooling": "last_batch_padded_position_no_padding_mask",
            "resource_redistribution_authorized": False, "clinical_use_authorized": False,
            "score_aggregation": "explicit_repair_mean_of_ten_softmax_distributions_not_unchanged_broken_source_wrapper"})
        (staging/"report.md").write_text("# GeneLLM bounded cfRNA research representation\n\nValidation: V1 task integration.\n\n"+"\n".join("- "+line for line in findings+LIMITS)+"\n")
        if progress_callback: progress_callback({"stage": "genellm_publish", "message": "Verifying owned hashes before exclusive publication."})
        _cancel(budget); _require_capability(cap, owner, spec)
        _, _, final_hashes, final_manifest_hash, _ = read_genellm_manifest(manifest, cancel_event=budget)
        if final_hashes != hashes or final_manifest_hash != manifest_hash: raise ValueError("Owned GeneLLM input changed; no completion is published.")
        files = _publish(staging, output, _required(spec), {"adapter_id": METHOD_ID, "adapter_version": ADAPTER_VERSION,
            "method_id": METHOD_ID, "manifest_sha256": manifest_hash, "input_sha256": hashes,
            "task_identity": _identity(manifest, spec, hashes, METHOD_ID), "validation_level": "V1"}, lambda: _cancel(budget))
        return {"output_dir": str(output), "report_path": str(output/"report.md"), "generated_files": files,
            "findings": findings, "limitations": LIMITS, "validation_level": "V1", "scientific_result_available": True,
            "execution_state": "experimental_genellm_representation_complete"}
    except BaseException:
        remove_generated_tree(staging); raise


def genellm_completion_valid(path, manifest, workspace):
    if not _completion_valid(path, manifest, workspace, read_genellm_manifest, METHOD_ID, _required): return False
    try:
        spec, _, _, _, _ = read_genellm_manifest(manifest)
        for i in range(len(spec.samples)):
            figure = _safe_path(Path(path).parent/f"sample_{i}_read_qc.png")
            with figure.open("rb") as stream: header = stream.read(24)
            if len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" or not all(struct.unpack(">II", header[16:24])): return False
            from PIL import Image
            with Image.open(figure) as image:
                if image.format != "PNG" or max(image.size) > 4096: return False
                image.verify()
        return True
    except (OSError, ValueError, TypeError): return False

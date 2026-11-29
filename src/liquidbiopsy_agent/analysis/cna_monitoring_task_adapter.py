"""Controller-owned V1 tumor-informed CNA tasks; configuration never fits.

Unknown identity/material/evolution and missing normalization evidence remain
gates. No original SVM, acceptance-of-license flag or substitute positivity is
introduced. Core mathematics is independently versioned and remains frozen.
"""
from __future__ import annotations

import hashlib
from importlib.util import find_spec
import json
from pathlib import Path
import time
from typing import Any
from uuid import uuid4

import numpy as np
from pydantic import ConfigDict, Field, ValidationError, model_validator

from .tumor_informed_cna_monitoring import CNAParameters, CNASample, CNAManifest, LIMITS, _unsafe_symlink
from liquidbiopsy_agent.methods.contracts import SHA256
from .ddpcr_task_adapter import (
    ADAPTER_VERSION, _cancel, _completion_valid, _flatten_native, _identity, _json,
    _new_staging, _publish, _read_snapshot, _role_inputs, _stage_snapshot, _WallBudget,
)

METHOD_ID = "tumor_informed_cna_monitoring"
TASK_PREFIX = "method_cna_"
REQUIRED_FILES = frozenset({"summary.json", "results.json", "monitoring.tsv", "report.md", "execution.json", "provenance.json"})


class StrictCNAParameters(CNAParameters):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    max_seconds: float = Field(default=600., gt=0, le=600)
    max_input_bytes: int = Field(default=512*1024**2, ge=1024, le=32*1024**3)
    max_alignments: int = Field(default=10000000, ge=1, le=50000000)
    max_segments: int = Field(default=512, ge=2, le=512)


class CNAConfigurationSample(CNASample):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    input_sha256: SHA256 | None = None
    bin_resource_sha256: SHA256 | None = None
    bam_index_sha256: SHA256 | None = None

    @model_validator(mode="after")
    def reference_fraction(self):
        # Only byte hashes become optional during controller configuration.
        # Scientific identity/material/reference assertions are never inferred.
        if (self.specimen == "plasma") != (self.molecular_material == "cfDNA"):
            raise ValueError("Plasma requires explicit cfDNA; tissue requires DNA.")
        if (self.reference_tumor_fraction is None) != (self.reference_tf_method is None):
            raise ValueError("Reference fraction and its assessed method must be supplied together.")
        if self.representation == "reviewed_log2_ratio" and self.normalization_review_id is None:
            raise ValueError("Processed ratios require an explicit normalization review.")
        if self.representation == "aligned_bam":
            if self.bam_index is None:
                raise ValueError("BAM configuration requires its explicit preexisting index path.")
        elif self.bam_index is not None or self.bam_index_sha256 is not None:
            raise ValueError("BAM index cannot be assigned to a bin-table input.")
        return self


class CNAConfiguration(CNAManifest):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    bin_table_sha256: SHA256 | None = None
    baseline: CNAConfigurationSample
    queries: tuple[CNAConfigurationSample, ...] = Field(min_length=1, max_length=64)
    parameters: StrictCNAParameters
    supplied_weights_sha256: SHA256 | None = None
    max_total_bytes: int = Field(default=512*1024**2, ge=1, le=32*1024**3)
    max_wall_seconds: float = Field(default=600., gt=0, le=600)

    @model_validator(mode="after")
    def matched_samples(self):
        samples = (self.baseline, *self.queries)
        if len({s.sample_id for s in samples}) != len(samples) or len({s.aliquot_id for s in samples}) != len(samples):
            raise ValueError("Sample and aliquot identities must be unique.")
        if any(s.sample_id in {"bins", "weights"} or s.sample_id.endswith(".index") for s in samples):
            raise ValueError("Sample identity collides with reserved resource roles.")
        for sample in samples:
            if sample.reference_build != self.reference_build or sample.genome_reference_sha256 != self.genome_reference_sha256:
                raise ValueError("Genome/reference mismatch.")
            if sample.normalization_reference_sha256 != self.normalization_reference_sha256:
                raise ValueError("Normalization reference mismatch.")
            if self.bin_table_sha256 is not None and sample.bin_resource_sha256 is not None and sample.bin_resource_sha256 != self.bin_table_sha256:
                raise ValueError("Provided bin-resource hashes disagree.")
        for query in self.queries:
            if query.patient_id != self.baseline.patient_id:
                raise ValueError("Patient-specific baseline cannot be reused across patients.")
            if query.draw_id == self.baseline.draw_id or query.aliquot_id == self.baseline.aliquot_id:
                raise ValueError("Query needs a separate draw and aliquot.")
            if query.specimen != "plasma" or query.assay_protocol != self.baseline.assay_protocol:
                raise ValueError("Query must be matched-protocol plasma WGS.")
            if query.batch_id != self.baseline.batch_id:
                raise ValueError("Unresolved batch change is not executable.")
            if query.reference_tumor_fraction is not None:
                raise ValueError("Query fraction is an output, not an input answer.")
            ratio = max(query.coverage, self.baseline.coverage)/min(query.coverage, self.baseline.coverage)
            if ratio > self.parameters.maximum_unreviewed_depth_ratio and query.depth_comparison_review_id is None:
                raise ValueError("Depth mismatch needs an explicit matched-depth review.")
            if query.coverage < self.parameters.minimum_query_depth:
                raise ValueError("Query is below the declared research depth gate.")
        processed = self.parameters.normalization == "reviewed_log2_ratio"
        if any((s.representation == "reviewed_log2_ratio") != processed for s in samples):
            raise ValueError("Processed and raw normalization routes cannot be mixed.")
        if not processed and self.neutral_anchor_review_id is None:
            raise ValueError("Raw-count normalization requires reviewed neutral anchors.")
        weighted = self.parameters.weight_mode == "supplied_reviewed"
        if weighted != (self.supplied_weights is not None and self.supplied_weights_review_id is not None):
            raise ValueError("Supplied weights require their declared file and review in exactly that branch.")
        if not weighted and self.supplied_weights_sha256 is not None:
            raise ValueError("A supplied-weight hash cannot enable another branch.")
        return self


def _no_links(path: Path) -> None:
    if _unsafe_symlink(path):
        raise ValueError("Scientific source/workspace/input/output paths cannot contain user-selected symlinks.")


def _cna_resources(root: Path, spec: CNAConfiguration):
    declarations = {"bins": (spec.bin_table, spec.bin_table_sha256, min(spec.parameters.max_input_bytes, 256*1024**2), {".tsv"})}
    for i, sample in enumerate((spec.baseline, *spec.queries)):
        role = f"sample_{i}"
        maximum = spec.parameters.max_input_bytes if sample.representation == "aligned_bam" else min(spec.parameters.max_input_bytes, 64*1024**2)
        declarations[role] = (sample.input, sample.input_sha256, maximum, {".bam"} if sample.representation == "aligned_bam" else {".tsv"})
        if sample.bam_index is not None:
            declarations[role+"_index"] = (sample.bam_index, sample.bam_index_sha256, 256*1024**2, {".bai"})
    if spec.supplied_weights is not None:
        declarations["weights"] = (spec.supplied_weights, spec.supplied_weights_sha256, 32*1024**2, {".json"})
    for relative, _, _, _ in declarations.values():
        _no_links(root/relative)
    return _role_inputs(root, declarations, spec.max_total_bytes)


def _freeze_cna(spec: CNAConfiguration, files: dict[str, str], hashes: dict[str, str]) -> CNAConfiguration:
    value = spec.model_dump(mode="json")
    for sample in (spec.baseline, *spec.queries):
        if sample.bin_resource_sha256 is not None and sample.bin_resource_sha256 != hashes["bins"]:
            raise ValueError("Supplied sample bin-resource hash does not match actual bin bytes.")
    value.update(bin_table=files["bins"], bin_table_sha256=hashes["bins"],
                 supplied_weights=files.get("weights"), supplied_weights_sha256=hashes.get("weights"))
    samples = []
    for i, sample in enumerate((spec.baseline, *spec.queries)):
        role = f"sample_{i}"
        samples.append({**sample.model_dump(mode="json"), "input": files[role], "input_sha256": hashes[role],
                        "bin_resource_sha256": hashes["bins"], "bam_index": files.get(role+"_index"), "bam_index_sha256": hashes.get(role+"_index")})
    value.update(baseline=samples[0], queries=samples[1:])
    return CNAConfiguration.model_validate_json(json.dumps(value))


def _cna_core(spec: CNAConfiguration, *, require_ready: bool = True) -> CNAManifest:
    value = {k: v for k, v in spec.model_dump(mode="json").items() if k not in {"max_total_bytes", "max_wall_seconds"}}
    return CNAManifest.model_validate_json(json.dumps(value))


def stage_cna_contract(source: str | Path, workspace: str | Path, spec: CNAConfiguration | str, *, cancel_event: Any = None):
    if isinstance(spec, str):
        from .ddpcr_task_adapter import MAX_MANIFEST_BYTES, _safe_path
        if spec != "input.method.json":
            raise ValueError("Select the declared input.method.json in the attached CNA source.")
        paths, _ = _role_inputs(_safe_path(source), {"declaration": (spec, None, MAX_MANIFEST_BYTES, {".json"})}, MAX_MANIFEST_BYTES)
        with paths["declaration"].open("rb") as stream:
            declaration = stream.read(MAX_MANIFEST_BYTES + 1)
        if len(declaration) > MAX_MANIFEST_BYTES:
            raise ValueError("The CNA declaration exceeds its metadata budget.")
        spec = CNAConfiguration.model_validate_json(declaration)
    _no_links(Path(source)); _no_links(Path(workspace))
    return _stage_snapshot(source, workspace, spec, _cna_resources, _freeze_cna, _cna_core, METHOD_ID,
                           cancel_event=_WallBudget(cancel_event, spec.max_wall_seconds))


def read_cna_manifest(path: str | Path, *, cancel_event: Any = None):
    path = Path(path)
    _no_links(path)
    for name in (".snapshot.json", "native.input.json"):
        _no_links(path.parent/name)
    return _read_snapshot(path, CNAConfiguration, _cna_resources, _cna_core, METHOD_ID, cancel_event=cancel_event)


def _preflight_cna(spec: CNAConfiguration, paths: dict[str, Path], *, cancel_event: Any = None):
    """Validate actual representation/reference axes only; no spline/PELT/fit."""
    from .tumor_informed_cna_monitoring import read_bin_table, read_sample_vector
    missing = [name for name in ("numpy", "scipy") if find_spec(name) is None]
    if any(s.representation == "aligned_bam" for s in (spec.baseline, *spec.queries)) and find_spec("pysam") is None:
        missing.append("pysam")
    if missing:
        raise ValueError("Missing local dependencies: "+", ".join(missing))
    if any(query.evolution_review != "reviewed_stable" for query in spec.queries):
        raise ValueError("Unknown or suspected baseline-clone evolution requires scientific review; no task fit was performed.")
    _cna_core(spec)
    class QualificationGuard:
        def check(self):
            _cancel(cancel_event)
    guard = QualificationGuard()
    table = read_bin_table(paths["bins"], spec.parameters, guard=guard)
    retained = table.mappability >= spec.parameters.minimum_mappability
    if retained.sum() < 4:
        raise ValueError("Too few actual mappable bins.")
    if spec.parameters.normalization != "reviewed_log2_ratio" and table.neutral_anchor[retained].sum() < 4:
        raise ValueError("Count correction has fewer than four actual reviewed neutral anchors.")
    for i, sample in enumerate((spec.baseline, *spec.queries)):
        _cancel(cancel_event)
        if sample.representation == "aligned_bam":
            import pysam
            index = paths[f"sample_{i}_index"]
            with index.open("rb") as stream:
                if stream.read(4) != b"BAI\x01":
                    raise ValueError("The explicitly declared index is not a BAI file.")
            with pysam.AlignmentFile(paths[f"sample_{i}"], "rb", index_filename=str(index), require_index=True) as bam:
                bam.check_index()
                if bam.header.to_dict().get("HD", {}).get("SO") != "coordinate":
                    raise ValueError("BAM is not actually declared coordinate sorted.")
                contigs = dict(zip(bam.references, bam.lengths))
                builds = {row["AS"] for row in bam.header.to_dict().get("SQ", []) if row.get("AS")}
                if builds and builds != {spec.reference_build}:
                    raise ValueError("Actual BAM assembly tags contradict the declared genome.")
                if any(chrom not in contigs or table.end[j] > contigs[chrom] for j, chrom in enumerate(table.chromosome)):
                    raise ValueError("Actual BAM contigs/bounds do not match the explicit bins.")
                if bam.mapped == 0:
                    raise ValueError("BAM has no mapped alignments; no count profile was computed.")
            continue
        vector = read_sample_vector(paths[f"sample_{i}"], table, counts=sample.representation == "raw_bin_counts", guard=guard)[retained]
        if sample.representation == "raw_bin_counts" and not vector.sum() > 0:
            raise ValueError("Sample has zero actual mapped counts; it is not an adequate neutral control.")
        if i == 0 and sample.representation == "reviewed_log2_ratio":
            burden = float(np.mean(np.abs(vector) >= spec.parameters.minimum_cna_amplitude))
            if burden < spec.parameters.minimum_cna_fraction or np.ptp(vector) < spec.parameters.minimum_cna_amplitude:
                raise ValueError("Baseline has no informative actual CNA signal; neutral queries remain valid with an informative baseline.")
    if "weights" in paths:
        payload = json.loads(paths["weights"].read_bytes())
        if not isinstance(payload, dict) or set(payload) != {"bin_table_sha256", "weights"} or payload["bin_table_sha256"] != spec.bin_table_sha256:
            raise ValueError("Supplied reviewed weights do not identify the matched bin table.")
        weights = np.asarray(payload["weights"], dtype=float)
        if weights.shape != table.start.shape or not np.isfinite(weights).all() or (weights <= 0).any():
            raise ValueError("Supplied weights must be complete positive finite matched-bin values.")
    _cancel(cancel_event)
    return {"bins": len(table.start), "retained_bins": int(retained.sum()), "queries": len(spec.queries), "analysis_started": False}


def _safe_error(exc: BaseException) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(".".join(map(str, e["loc"]))+": "+e["msg"] for e in exc.errors(include_input=False, include_url=False))
    if isinstance(exc, TimeoutError):
        return "CNA qualification exceeded its explicit wall-time budget; no analysis was published."
    if isinstance(exc, OSError):
        return "Scientific input/output filesystem qualification failed; source paths are withheld."
    message = str(exc)
    if message.startswith(("could not convert", "invalid literal")):
        return "Malformed scientific numeric content; raw values are withheld."
    return message


def cna_task_specs(path: str | Path, workspace: Path):
    path, workspace = Path(path), Path(workspace)
    try:
        _no_links(path); _no_links(workspace)
        path, workspace = path.resolve(), workspace.resolve()
        if not path.is_relative_to(workspace):
            raise ValueError("Task requires a controller snapshot inside this conversation workspace.")
        started = time.monotonic()
        if not path.is_file() or not 0 < path.stat().st_size <= 64000:
            raise ValueError("CNA task contract must be a bounded64KB regular file.")
        metadata = CNAConfiguration.model_validate_json(path.read_bytes())
        budget = _WallBudget(seconds=metadata.max_wall_seconds, started=started)
        spec, paths, hashes, _, _ = read_cna_manifest(path, cancel_event=budget)
        _preflight_cna(spec, paths, cancel_event=budget)
        identity = _identity(path, spec, hashes, METHOD_ID)
        return [{"key": TASK_PREFIX+identity, "title": "Tumor-informed CNA Monitoring (Experimental)",
            "rationale": "Run independent matched-bin normalization, reference segmentation and conditional WLS-L1 research estimates; no original SVM or positivity.",
            "command_preview": f"liquid-agent tumor-informed-cna {path.name} --output <new-run-directory>",
            "programmatic_api": "liquidbiopsy_agent.analysis.cna_monitoring_task_adapter.run_cna_task", "ready": True, "missing_inputs": [],
            "parameters": {"manifest_path": str(path), "output_dir": str(workspace/"analysis"/"methods"/f"cna_{identity}_{uuid4().hex[:10]}")},
            "notes": ["V1 independent mathematics; original normalization/defaults/dilution/SVM oracle unavailable.",
                      "Readiness inspects actual files and identity but performs no normalization or statistical fit.",
                      "Reference TF absent means similarity-only. Positivity, disease probability and clinical LOD remain withheld."]}]
    except (OSError, ValueError, RuntimeError) as exc:
        error = _safe_error(exc)
        return [{"key": "method_invalid_"+hashlib.sha256(str(path).encode()).hexdigest()[:16], "title": "Review Tumor-informed CNA Contract",
            "rationale": error, "command_preview": "Correct the actual matched baseline/query contract; no analysis was performed.",
            "ready": False, "missing_inputs": [error], "parameters": {}, "notes": [path.name]}]


def run_cna_task(manifest_path: str | Path, output_dir: str | Path, *, cancel_event: Any = None, progress_callback: Any = None):
    from .tumor_informed_cna_monitoring import run_tumor_informed_cna_monitoring
    from .publication import remove_generated_tree
    manifest, output = Path(manifest_path), Path(output_dir)
    _no_links(manifest); _no_links(output)
    manifest, output = manifest.resolve(), output.resolve()
    started = time.monotonic()
    # Metadata-only read establishes the explicit budget before file hashing.
    if not manifest.is_file() or not 0 < manifest.stat().st_size <= 64000:
        raise ValueError("CNA task contract must be a bounded64KB regular file.")
    try:
        budget_spec = CNAConfiguration.model_validate_json(manifest.read_bytes())
    except ValueError as exc:
        raise ValueError(_safe_error(exc)) from None
    budget = _WallBudget(cancel_event, budget_spec.max_wall_seconds, started=started)
    try:
        spec, paths, hashes, manifest_hash, native = read_cna_manifest(manifest, cancel_event=budget)
        _preflight_cna(spec, paths, cancel_event=budget)
    except (TimeoutError, InterruptedError):
        raise
    except (ValueError, OSError) as exc:
        raise ValueError(_safe_error(exc)) from None
    staging = _new_staging(output, manifest)
    def progress(event):
        _cancel(budget)
        if progress_callback:
            progress_callback(event)
    try:
        run_tumor_informed_cna_monitoring(native, staging/"native", cancel_event=budget, progress_callback=progress)
        completion = _flatten_native(staging, staging/"native")
        rows = json.loads((staging/"results.json").read_bytes())
        if not rows or any(row["status"] == "no_informative_baseline_cna" for row in rows):
            raise ValueError("Baseline is nonidentifiable after actual normalization/segmentation; no completed scientific estimate was published.")
        findings = [f"Analyzed {len(rows)} matched plasma query profiles with independent V1 tumor-informed CNA mathematics.",
                    "Conditional fraction estimates inherit the assessed reference fraction; SVM positivity and disease probability are withheld."]
        summary = {"method_id": METHOD_ID, "adapter_version": ADAPTER_VERSION, "validation_level": "V1",
            "execution_state": "experimental_cna_monitoring_complete", "scientific_result_available": True,
            "source_kind": spec.source_kind, "synthetic_engineering_only": spec.source_kind == "synthetic_fixture",
            "query_count": len(rows), "conditional_fraction_count": sum(row["tumor_fraction"] is not None for row in rows),
            "ctdna_positive": None, "cancer_probability": None, "clinical_lod": None, "findings": findings, "limitations": LIMITS,
            "parameters": spec.parameters.model_dump(mode="json"), "input_sha256": hashes, "manifest_sha256": manifest_hash,
            "wall_seconds": time.monotonic()-started}
        _json(staging/"summary.json", summary)
        _json(staging/"provenance.json", {"method_id": METHOD_ID, "adapter_version": ADAPTER_VERSION, "validation_level": "V1",
            "manifest_sha256": manifest_hash, "input_sha256": hashes, "native_completion": completion,
            "implementation_kind": "independent_paper_mathematics", "source_kind": spec.source_kind,
            "restricted_author_algorithm_or_svm_used": False, "original_method_oracle_available": False})
        import csv
        with (staging/"monitoring.tsv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream, delimiter="\t")
            writer.writerow(["sample_id", "similarity", "conditional_tumor_fraction", "status", "ctdna_positive"])
            for row in rows:
                writer.writerow([row["sample_id"], row["similarity"], row["tumor_fraction"], row["status"], "withheld"])
        progress({"stage": "cna_task_publish", "message": "Verifying owned inputs and publishing conditional CNA research artifacts; positivity remains withheld."})
        _, _, final_hashes, final_manifest_hash, _ = read_cna_manifest(manifest, cancel_event=budget)
        if final_hashes != hashes or final_manifest_hash != manifest_hash:
            raise ValueError("Owned CNA inputs changed during execution; completion was not published.")
        generated = _publish(staging, output, REQUIRED_FILES, {"adapter_id": METHOD_ID, "adapter_version": ADAPTER_VERSION,
            "method_id": METHOD_ID, "manifest_sha256": manifest_hash, "input_sha256": hashes,
            "task_identity": _identity(manifest, spec, hashes, METHOD_ID), "validation_level": "V1"}, lambda: _cancel(budget))
        return {"output_dir": str(output), "report_path": str(output/"report.md"), "generated_files": generated,
            "findings": findings, "limitations": LIMITS, "validation_level": "V1",
            "execution_state": "experimental_cna_monitoring_complete", "scientific_result_available": True}
    except BaseException:
        remove_generated_tree(staging)
        raise


def cna_completion_valid(path: str | Path, manifest: str | Path, workspace: str | Path) -> bool:
    try:
        path, manifest, workspace = Path(path), Path(manifest), Path(workspace)
        _no_links(path); _no_links(manifest); _no_links(workspace)
        if not _completion_valid(path, manifest, workspace, read_cna_manifest, METHOD_ID, REQUIRED_FILES):
            return False
        receipt = json.loads(path.read_bytes())
        expected = set(receipt["artifact_sha256"])
        actual = set()
        for file in path.parent.iterdir():
            if file.name == ".complete.json":
                continue
            if file.name == "method_completion.json":
                from .method_dispatch import valid_method_sidecar
                if valid_method_sidecar(file, receipt, manifest, workspace):
                    continue
                return False
            if file.name.startswith("._") and file.is_file() and not file.is_symlink() and file.name[2:] in expected:
                with file.open("rb") as stream:
                    if stream.read(4) == b"\x00\x05\x16\x07":
                        continue
            if file.is_symlink() or not file.is_file():
                return False
            actual.add(file.name)
        return actual == expected
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return False

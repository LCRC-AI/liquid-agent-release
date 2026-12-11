"""Owned experimental cfDNA WPS/FFT cell-reference ranking tasks.

No expression-only surrogate, inferred fragment length, reference download,
percentage mixture or patient-probability output is introduced by this layer.
"""
from __future__ import annotations

import csv
import hashlib
from importlib.util import find_spec
import json
from pathlib import Path
import time
from typing import Literal
from uuid import uuid4

import numpy as np
from pydantic import ConfigDict, Field, model_validator

from .fragmentation_cell_origin import OriginManifest, OriginSample, OriginParameters, ReferenceDeclaration
from liquidbiopsy_agent.methods.contracts import SHA256, Text
from .ddpcr_task_adapter import (
    ADAPTER_VERSION, _cancel, _completion_valid, _flatten_native, _identity, _json,
    _new_staging, _publish, _read_snapshot, _role_inputs, _stage_snapshot, _safe_path, _WallBudget,
)

METHOD_ID = "fragmentation_cell_origin"
TASK_PREFIX = "method_origin_"
REQUIRED_FILES = frozenset({"summary.json", "origin.json", "cell_ranks.tsv", "gene_intensities.tsv", "report.md", "provenance.json"})


class StrictOriginParameters(OriginParameters):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    max_fragments: int = Field(default=1000000, ge=1, le=1000000)
    max_alignments: int = Field(default=10000000, ge=1, le=10000000)
    bootstrap_replicates: int = Field(default=100, ge=0, le=100)
    permutation_replicates: int = Field(default=100, ge=0, le=100)


class OriginConfigurationSample(OriginSample):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    input_sha256: SHA256 | None = None
    input_index: Text | None = None
    input_index_sha256: SHA256 | None = None

    @model_validator(mode="after")
    def index_role(self):
        if self.input_index is not None and self.representation != "proper_paired_bam":
            raise ValueError("Only a declared BAM can carry an explicit BAI index role.")
        if self.input_index_sha256 is not None and self.input_index is None:
            raise ValueError("An index hash requires its explicit index path.")
        return self


class OriginConfigurationReference(ReferenceDeclaration):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    input_sha256: SHA256 | None = None


class OriginConfiguration(OriginManifest):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    gene_regions_sha256: SHA256 | None = None
    expression_reference: OriginConfigurationReference
    samples: tuple[OriginConfigurationSample, ...] = Field(min_length=1, max_length=32)
    parameters: StrictOriginParameters = Field(default_factory=StrictOriginParameters)
    max_total_bytes: int = Field(default=512*1024**2, ge=1, le=512*1024**2)
    max_gene_sample_pairs: int = Field(default=20000, ge=3, le=20000)
    max_wall_seconds: float = Field(default=600, gt=0, le=600)


def _origin_resources(root,spec):
    declarations={"gene_regions":(spec.gene_regions,spec.gene_regions_sha256,16*1024**2,{".tsv"}),
        "expression_reference":(spec.expression_reference.input,spec.expression_reference.input_sha256,64*1024**2,{".tsv"})}
    for i,sample in enumerate(spec.samples):
        declarations[f"sample_{i}"]=(sample.input,sample.input_sha256,512*1024**2,{".bam"} if sample.representation=="proper_paired_bam" else {".bed"})
        if sample.input_index is not None:
            declarations[f"sample_{i}_index"]=(sample.input_index,sample.input_index_sha256,16*1024**2,{".bai"})
    return _role_inputs(root,declarations,spec.max_total_bytes)


def _freeze_origin(spec,files,hashes):
    values=spec.model_dump(mode="json")
    values.update(gene_regions=files["gene_regions"],gene_regions_sha256=hashes["gene_regions"],
        expression_reference={**spec.expression_reference.model_dump(mode="json"),"input":files["expression_reference"],"input_sha256":hashes["expression_reference"]})
    values["samples"]=[{**sample.model_dump(mode="json"),"input":files[f"sample_{i}"],"input_sha256":hashes[f"sample_{i}"],
        "input_index":files.get(f"sample_{i}_index"),"input_index_sha256":hashes.get(f"sample_{i}_index")} for i,sample in enumerate(spec.samples)]
    return OriginConfiguration.model_validate_json(json.dumps(values))


def _origin_core(spec,*,require_ready=True):
    values={k:v for k,v in spec.model_dump(mode="json").items() if k not in ("max_total_bytes","max_gene_sample_pairs","max_wall_seconds")}
    values["samples"]=[{k:v for k,v in sample.items() if k not in ("input_index","input_index_sha256")} for sample in values["samples"]]
    return OriginManifest.model_validate_json(json.dumps(values))


def _origin_required(spec):
    return REQUIRED_FILES | frozenset("origin-"+hashlib.sha256(s.sample_id.encode()).hexdigest()[:12]+".png" for s in spec.samples)


def stage_origin_contract(source,workspace,spec:OriginConfiguration,*,cancel_event=None):
    return _stage_snapshot(source,workspace,spec,_origin_resources,_freeze_origin,_origin_core,METHOD_ID,cancel_event=cancel_event)


def read_origin_manifest(path,*,cancel_event=None):
    return _read_snapshot(Path(path),OriginConfiguration,_origin_resources,_origin_core,METHOD_ID,cancel_event=cancel_event)


def _preflight_origin(spec,paths,*,cancel_event=None):
    """Inspect real declared format/build/reference axes; no WPS/FFT/fit."""
    from .fragmentation_cell_origin import read_gene_regions,read_expression_reference,read_paired_bam
    dependencies=[name for name in ("numpy","scipy","matplotlib") if find_spec(name) is None]
    if any(s.representation=="proper_paired_bam" for s in spec.samples) and find_spec("pysam") is None:dependencies.append("pysam")
    if dependencies:raise ValueError("Missing local dependencies: "+", ".join(dependencies))
    if (spec.parameters.max_fragments>1000000 or spec.parameters.max_alignments>10000000 or spec.parameters.max_genes>25000 or
        spec.parameters.max_cells>512 or spec.parameters.bootstrap_replicates>100 or spec.parameters.permutation_replicates>100):
        raise ValueError("Product origin profile is bounded to1M fragments/10M alignments/25k genes/512cells/100resamples; requested limits are never silently reduced.")
    genes=read_gene_regions(paths["gene_regions"],spec.parameters)
    if len(genes)*len(spec.samples)>spec.max_gene_sample_pairs:
        raise ValueError("Gene/sample pairs exceed the declared publication/working budget.")
    reference=read_expression_reference(paths["expression_reference"],spec.expression_reference,spec.parameters,cancel_event=cancel_event)
    matching={g.gene_id for g in genes}&set(reference.genes)
    if len(matching)<spec.parameters.minimum_genes or len(matching)/len(reference.genes)<spec.parameters.minimum_reference_fraction:
        raise ValueError("Actual gene/reference overlap fails the declared coverage requirement; no generic signature is substituted.")
    selected=np.asarray([i for i,g in enumerate(reference.genes) if g in matching])
    matrix=reference.values[selected]
    complete=np.isfinite(matrix).all(axis=1)
    if spec.parameters.missing_policy=="common_complete" and (complete.sum()<spec.parameters.minimum_genes or complete.sum()/len(reference.genes)<spec.parameters.minimum_reference_fraction):
        raise ValueError("Actual complete reference coverage below the declared minimum.")
    if not any(np.isfinite(column).sum()>=spec.parameters.minimum_genes and np.nanstd(column)>0 for column in matrix.T):
        raise ValueError("Reference has no usable variable expression profile; no scoring was performed.")
    eligible=[]
    for gene in genes:
        _cancel(cancel_event)
        if gene.end-gene.start<10000 and spec.parameters.short_gene_policy=="exclude":continue
        positions=gene.positions(spec.parameters.coordinate_convention,spec.parameters.short_gene_policy)
        eligible.append((gene,positions))
    if len({g.gene_id for g,_ in eligible}&matching)<spec.parameters.minimum_genes:
        raise ValueError("Declared target policy leaves too few genes with actual reference coverage.")
    if spec.parameters.bootstrap_replicates and len({f"{g.chromosome}:{g.start//1000000}" for g,_ in eligible if g.gene_id in matching})<3:
        raise ValueError("The requested bootstrap needs at least three declared genomic gene blocks.")
    for i,sample in enumerate(spec.samples):
        _cancel(cancel_event);path=paths[f"sample_{i}"]
        if sample.representation=="proper_paired_bam":
            import pysam
            index=paths.get(f"sample_{i}_index")
            if index:
                with index.open("rb") as stream:
                    if stream.read(4)!=b"BAI\x01":raise ValueError("Explicit BAM index is not actual BAI format.")
            with pysam.AlignmentFile(path,"rb",index_filename=str(index) if index else None) as bam:
                if index:bam.check_index()
                contigs=dict(zip(bam.references,bam.lengths))
                declared_builds={row["AS"] for row in bam.header.to_dict().get("SQ",[]) if row.get("AS")}
                if declared_builds and declared_builds!={spec.reference_build}:
                    raise ValueError("Actual BAM assembly tag contradicts the declared reference build.")
                if any(g.chromosome not in contigs or g.end>contigs[g.chromosome] or int(pos.max())+60>contigs[g.chromosome] for g,pos in eligible):
                    raise ValueError("Actual BAM contigs/bounds mismatch the declared gene reference; no aliases/liftover inferred.")
            # Low-level input qualification only: no profile, spectrum,
            # correlation, bootstrap or statistical fit is computed.
            if not read_paired_bam(path,spec.parameters,cancel_event=cancel_event).diagnostics["accepted_fragments"]:
                raise ValueError("BAM has no actual qualified proper-paired mono-nucleosome molecules.")
        else:
            # Read and validate physical lengths without constructing WPS or
            # loading all BED rows in readiness memory.
            accepted=records=0
            with path.open(encoding="utf-8-sig") as stream:
                for line in stream:
                    if line.startswith("#") or not line.strip():continue
                    records+=1
                    if records%8192==1:_cancel(cancel_event)
                    if records>spec.parameters.max_alignments:raise ValueError("BED record budget exceeded.")
                    fields=line.rstrip().split("\t")
                    if len(fields)!=3 or not fields[0]:raise ValueError("Actual molecular-fragment BED requires exactly chromosome/start/end; centre/read coordinates cannot be upgraded.")
                    start,end=int(fields[1]),int(fields[2])
                    if start<0 or end<=start:raise ValueError("Actual BED fragment bounds must be positive half-open lengths.")
                    if spec.parameters.min_fragment_length<=end-start<=spec.parameters.max_fragment_length:accepted+=1
                    if accepted>spec.parameters.max_fragments:raise ValueError("Accepted fragment budget exceeded.")
            if not accepted:raise ValueError("No actual qualified mono-nucleosome fragments are present; no length is inferred.")
    return {"gene_regions":len(genes),"reference_genes":len(reference.genes),"reference_cells":len(reference.cells),"matched_genes":len(matching)}


def origin_task_specs(path,workspace:Path):
    supplied_path=Path(path)
    budget=_WallBudget()
    try:
        path=_safe_path(path);workspace=_safe_path(workspace)
        if not path.is_relative_to(workspace):raise ValueError("Task requires a controller snapshot inside this conversation workspace.")
        spec,paths,hashes,_,_=read_origin_manifest(path,cancel_event=budget)
        budget.seconds=spec.max_wall_seconds
        _cancel(budget);_preflight_origin(spec,paths,cancel_event=budget)
        identity=_identity(path,spec,hashes,METHOD_ID)
        return [{"key":TASK_PREFIX+identity,"title":"cfDNA Fragmentation Cell-reference Ranking (Experimental)",
            "rationale":"Run actual WPS/FFT with the frozen build, gene window and expression reference; V1 rankings, no percentage mixture or primary-site diagnosis.",
            "command_preview":f"liquid-agent fragmentation-origin {path.name} --output <new-run-directory>",
            "programmatic_api":"liquidbiopsy_agent.analysis.fragmentation_origin_task_adapter.run_origin_task","ready":True,"missing_inputs":[],
            "parameters":{"manifest_path":str(path),"output_dir":str(workspace/"analysis"/"methods"/f"origin_{identity}_{uuid4().hex[:10]}")},
            "notes":["V1 experimental; source correlation is not tumour origin, immune support is not contamination diagnosis, and liver support is not metastasis.",
                "No original456Tabula/WGS clinical equivalence or calibrated composition is claimed."]}]
    except (OSError,ValueError,RuntimeError) as exc:
        return [{"key":"method_invalid_"+hashlib.sha256(str(supplied_path).encode()).hexdigest()[:16],"title":"Review Fragmentation Origin Contract","rationale":str(exc),
            "command_preview":"Correct the actual fragment/reference contract; no analysis was performed.","ready":False,"missing_inputs":[str(exc)],"parameters":{},"notes":[supplied_path.name]}]


def run_origin_task(manifest_path,output_dir,*,cancel_event=None,progress_callback=None):
    from .fragmentation_cell_origin import run_fragmentation_cell_origin
    started=time.monotonic()
    budget=_WallBudget(cancel_event,started=started)
    manifest=_safe_path(manifest_path);spec,paths,hashes,manifest_hash,native=read_origin_manifest(manifest,cancel_event=budget)
    budget.seconds=spec.max_wall_seconds
    _cancel(budget);_preflight_origin(spec,paths,cancel_event=budget)
    output=_safe_path(output_dir);staging=_new_staging(output,manifest)
    def progress(event):
        _cancel(budget)
        if progress_callback:progress_callback(event)
    try:
        run_fragmentation_cell_origin(native,staging/"native",cancel_event=budget,progress_callback=progress)
        native_completion=_flatten_native(staging,staging/"native")
        data=json.loads((staging/"origin.json").read_bytes())
        with (staging/"gene_intensities.tsv").open("w",newline="") as stream:
            writer=csv.writer(stream,delimiter="\t");writer.writerow(["sample_id","gene_id","spectral_intensity","fragments_overlapping_body","status","positions"])
            for sample in data["samples"]:
                for qc in sample["gene_qc"]:writer.writerow([sample["sample"]["sample_id"],qc["gene_id"],sample["gene_intensities"].get(qc["gene_id"]),qc["fragments_overlapping_body"],qc["status"],qc["positions"]])
        summary=json.loads((staging/"summary.json").read_bytes());limits=list(summary["limits"])
        findings=[f"Computed cfDNA WPS/FFT and cell-reference ranks for {len(data['samples'])} samples using the declared {spec.reference_build} gene/reference definition."]
        summary.update(adapter_version=ADAPTER_VERSION,execution_state="experimental_ranking_complete",scientific_result_available=True,
            findings=findings,limitations=limits,source_kind=spec.source_kind,synthetic_engineering_only=spec.source_kind=="synthetic_fixture",
            input_sha256=hashes,manifest_sha256=manifest_hash,parameters=spec.model_dump(mode="json"),wall_seconds=time.monotonic()-started)
        _json(staging/"summary.json",summary)
        _json(staging/"provenance.json",{"method_id":METHOD_ID,"adapter_version":ADAPTER_VERSION,"manifest_sha256":manifest_hash,"input_sha256":hashes,
            "native_completion":native_completion,"source_commits":summary["source_commits"],"validation_level":"V1","implementation_kind":"independent_reimplementation",
            "source_kind":spec.source_kind,"reference_id":spec.expression_reference.reference_id,"reference_version":spec.expression_reference.reference_version,
            "reference_build":spec.reference_build,"gene_annotation_version":spec.gene_annotation_version,"reference_licence":spec.expression_reference.licence,
            "index_usage":"Explicit indices are integrity-checked and validated; extraction scans actual read1/TLEN through EOF and does not require an index.","R_runtime_used":False})
        with (staging/"report.md").open("a",encoding="utf-8") as stream:
            stream.write("\n## Owned task results\n\n"+"\n".join(findings)+"\n\nNumeric gene intensities and QC are retained in gene_intensities.tsv; cell-reference ranks are in cell_ranks.tsv. No source percentages or disease probabilities were estimated.\n")
        progress({"stage":"origin_task_publish","message":"Verifying actual reference/fragment hashes and publishing conditional source-ranking research artifacts."})
        _,_,final_hashes,final_manifest_hash,_=read_origin_manifest(manifest,cancel_event=budget)
        if final_hashes!=hashes or final_manifest_hash!=manifest_hash:raise ValueError("Owned fragment/reference inputs changed during execution.")
        generated=_publish(staging,output,_origin_required(spec),{"adapter_id":METHOD_ID,"adapter_version":ADAPTER_VERSION,"method_id":METHOD_ID,
            "manifest_sha256":manifest_hash,"input_sha256":hashes,"task_identity":_identity(manifest,spec,hashes,METHOD_ID),"validation_level":"V1"},lambda:_cancel(budget))
        return {"output_dir":str(output),"report_path":str(output/"report.md"),"generated_files":generated,"findings":findings,
            "limitations":limits,"validation_level":"V1","execution_state":"experimental_ranking_complete","scientific_result_available":True}
    except BaseException:
        from .publication import remove_generated_tree
        remove_generated_tree(staging);raise


def origin_completion_valid(path,manifest,workspace):
    return _completion_valid(path,manifest,workspace,read_origin_manifest,METHOD_ID,_origin_required)

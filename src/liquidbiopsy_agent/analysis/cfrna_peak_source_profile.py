"""Explicit v2 source-convention core profile, separate from historical v1.

The default independent-v1 contract and importer remain unchanged. This owned
profile performs core-only per-sample discovery, then freezes exact discovered
intervals for independently declared all-overlap quantification. Neither that
feature freeze nor library processing is claimed to reproduce author consensus.
"""
from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import asdict
import hashlib
from importlib.util import find_spec
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal
from uuid import uuid4

import numpy as np
from pydantic import ConfigDict, Field, model_validator

from liquidbiopsy_agent.methods.contracts import ContractModel, SHA256, Text
from .cfrna_peak_source_core import SourceRead, SourceCoreParameters, call_source_core, source_depth, ALGORITHM_PROFILE, UPSTREAM_COMMIT
from .cfrna_peak_clam_reassignment import ClamAlignment, ClamParameters, reassign_clam
from .ddpcr_task_adapter import (
    _WallBudget, _cancel, _safe_path, _hash, _json, _role_inputs, _stage_snapshot,
    _read_snapshot, _identity, _new_staging, _publish,
    _completion_valid,
)

METHOD_ID = "cfrna_peak_calling"
ADAPTER_ID = METHOD_ID + "_source_profile_v2"
REQUIRED_FILES = frozenset({"summary.json", "counts.csv", "sample_peaks.csv", "frozen_features.json",
                           "qc.json", "peak_qc.png", "report.md", "provenance.json", "assignments.csv"})


class SourceProfileParameters(ContractModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, str_strip_whitespace=True)
    bin_width: int = Field(default=10, ge=2, le=1000)
    min_coverage: float = Field(default=5, gt=0, le=100000)
    min_peak_length: int = Field(default=10, ge=1, le=100000)
    max_peak_length: int = Field(default=500, ge=1, le=100000)
    decay: float = Field(default=.5, gt=0, le=1)
    permutation_p: float = Field(default=.05, gt=0, lt=1)
    poisson_p: float = Field(default=.05, gt=0, le=1)
    iterations: int = Field(default=100, ge=1, le=100)
    seed: int = Field(default=1234, ge=0, le=2**32-1)
    background_mode: Literal["local", "global"] = "local"
    boundary_mode: Literal["background", "localmaxdecay"] = "background"
    recursive_elimination: bool = True
    clam_window: int = Field(default=50, ge=1, le=10000)
    clam_epsilon: float = Field(default=1e-6, gt=0, lt=1)
    clam_max_iterations: int = Field(default=100, ge=2, le=100)
    clam_tag_method: Literal["median", "start"] = "median"
    clam_unstranded: bool = False

    @model_validator(mode="after")
    def ranges(self):
        if self.min_peak_length > self.max_peak_length:
            raise ValueError("Minimum peak length exceeds maximum peak length.")
        return self


class SourceProfileSample(ContractModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, str_strip_whitespace=True)
    sample_id: Text
    patient_id: Text | None = None
    role: Literal["train", "validation", "test", "descriptive"]
    input: Text
    input_sha256: SHA256 | None = None
    input_index: Text | None = None
    input_index_sha256: SHA256 | None = None


class SourcePeakProfileConfiguration(ContractModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, str_strip_whitespace=True)
    version: Literal[2]
    method_id: Literal["cfrna_peak_calling"] = METHOD_ID
    algorithm_profile: Literal["cfpeak_source_core_2525d38_v2"]
    assignment_strategy: Literal["already_unit_assigned", "clam_source_window_2525d38_v2"]
    candidate_completeness: Literal["not_applicable", "complete_declared_candidates"]
    assignment_provenance: Text
    molecular_material: Literal["cfRNA"]
    representation: Literal["transcript_aligned_fragments", "transcript_aligned_complete_candidates", "transcript_aligned_bam"]
    library_strategy: Text
    assay_protocol: Text
    specimen_type: Literal["plasma", "serum"]
    reference_build: Text
    annotation_version: Text
    strandness: Literal["forward", "reverse", "unstranded"]
    alignment_orientation: Literal["transcript_forward_normalized"]
    molecule_unit: Literal["single_end_read"]
    coordinates: Literal["zero_based_half_open"]
    duplicate_policy: Literal["retained", "position_deduplicated", "umi_deduplicated"]
    purpose: Literal["supervised_train_discovery", "descriptive_all_samples"]
    source_kind: Literal["observed_assay", "synthetic_fixture", "author_reference"]
    reference_table: Text
    reference_table_sha256: SHA256 | None = None
    fasta: Text
    fasta_sha256: SHA256 | None = None
    samples: tuple[SourceProfileSample, ...] = Field(min_length=1, max_length=32)
    parameters: SourceProfileParameters = Field(default_factory=SourceProfileParameters)
    max_total_bytes: int = Field(default=128*1024**2, ge=1, le=128*1024**2)
    max_total_alignments: int = Field(default=200000, ge=1, le=200000)
    max_wall_seconds: float = Field(default=300, gt=0, le=600)

    @model_validator(mode="after")
    def scientific_scope(self):
        ids = [s.sample_id for s in self.samples]
        if len(ids) != len(set(ids)):
            raise ValueError("Explicit sample identities must be unique.")
        if self.assignment_strategy == "clam_source_window_2525d38_v2":
            if self.representation != "transcript_aligned_complete_candidates" or self.candidate_completeness != "complete_declared_candidates":
                raise ValueError("Source CLAM requires an explicitly complete candidate table; primary BAM cannot recover missing hits.")
        elif self.representation == "transcript_aligned_complete_candidates" or self.candidate_completeness != "not_applicable":
            raise ValueError("Already unit-assigned input does not claim unprocessed complete candidates.")
        for s in self.samples:
            if self.representation == "transcript_aligned_bam":
                if not s.input_index:raise ValueError("Each actual BAM requires a declared BAI index.")
            elif s.input_index or s.input_index_sha256:
                raise ValueError("Tabular alignments do not use BAM index roles.")
            if s.input_index_sha256 and not s.input_index:
                raise ValueError("Index SHA requires an actual index role.")
        if self.purpose == "supervised_train_discovery":
            if not any(s.role == "train" for s in self.samples) or any(s.role == "descriptive" or s.patient_id is None for s in self.samples):
                raise ValueError("Supervised discovery requires actual patient identities and training/held-out roles.")
            roles = defaultdict(set)
            for s in self.samples:roles[s.patient_id].add(s.role)
            if any(len(v)>1 for v in roles.values()):raise ValueError("Patient samples cannot cross discovery/held-out partitions.")
        elif any(s.role != "descriptive" for s in self.samples):
            raise ValueError("Descriptive discovery requires every sample to be descriptive.")
        unknown = {"unknown", "unspecified", "not available", "not known", "not specified", "missing", "unavailable", "none", "n/a", "na"}
        if self.source_kind == "observed_assay" and any(getattr(self,k).strip().lower() in unknown for k in ("library_strategy","assay_protocol","reference_build","annotation_version","assignment_provenance")):
            raise ValueError("Observed assay protocol/reference/assignment provenance must be supplied; placeholders do not validate it.")
        return self


def _resources(root, spec):
    roles = {"reference_table": (spec.reference_table,spec.reference_table_sha256,16*1024**2,{".tsv"}),
             "fasta": (spec.fasta,spec.fasta_sha256,64*1024**2,{".fa",".fasta",".fna"})}
    for i,s in enumerate(spec.samples):
        roles[f"sample_{i}"]=(s.input,s.input_sha256,32*1024**2,{".bam"} if spec.representation=="transcript_aligned_bam" else {".csv",".tsv"})
        if s.input_index:roles[f"sample_{i}_index"]=(s.input_index,s.input_index_sha256,16*1024**2,{".bai"})
    return _role_inputs(root,roles,spec.max_total_bytes)


def _freeze(spec,files,hashes):
    value = spec.model_dump(mode="json")
    value.update(reference_table=files["reference_table"],reference_table_sha256=hashes["reference_table"],
                 fasta=files["fasta"],fasta_sha256=hashes["fasta"])
    value["samples"]=[{**s.model_dump(mode="json"),"input":files[f"sample_{i}"],"input_sha256":hashes[f"sample_{i}"],
                       "input_index":files.get(f"sample_{i}_index"),"input_index_sha256":hashes.get(f"sample_{i}_index")} for i,s in enumerate(spec.samples)]
    return SourcePeakProfileConfiguration.model_validate_json(json.dumps(value))


def _no_native(spec,*,require_ready=False):return None


def stage_source_peak_contract(source,workspace,spec,*,cancel_event=None):
    return _stage_snapshot(source,workspace,spec,_resources,_freeze,_no_native,ADAPTER_ID,cancel_event=cancel_event)


def read_source_peak_manifest(path,*,cancel_event=None):
    return _read_snapshot(Path(path),SourcePeakProfileConfiguration,_resources,_no_native,ADAPTER_ID,cancel_event=cancel_event)


def _read_alignments(path,reference,spec,index=None,*,cancel_event=None):
    records=[];seen=set();geometry=set();read_roles=defaultdict(list)
    def add(a):
        _cancel(cancel_event)
        if not a.alignment_id or not a.read_id or a.alignment_id in seen or a.transcript_id not in reference:
            raise ValueError("Alignment identities must be supplied, unique and reference known transcripts.")
        if not 0 <= a.start < a.end <= reference[a.transcript_id]["length_nt"] or a.strand not in {"+","-"}:
            raise ValueError("Actual alignment coordinates/strand do not fit the declared transcript reference.")
        locus=(a.read_id,a.transcript_id,a.start,a.end,a.strand)
        if locus in geometry:raise ValueError("Duplicate same-read candidate geometry cannot gain another unit assignment.")
        seen.add(a.alignment_id);geometry.add(locus);read_roles[a.read_id].append(a.is_unique);records.append(a)
        if len(records)>spec.max_total_alignments:raise ValueError("Actual alignment count exceeds the declared CPU budget.")
    if spec.representation == "transcript_aligned_bam":
        import pysam
        with pysam.AlignmentFile(path,"rb",index_filename=str(index)) as bam:
            if dict(zip(bam.references,bam.lengths)) != {tx:r["length_nt"] for tx,r in reference.items()} or not bam.has_index():
                raise ValueError("BAM/BAI reference identities and lengths must match the actual FASTA/table.")
            for read in bam.fetch():
                if read.is_unmapped or read.is_paired or read.is_secondary or read.is_supplementary or read.is_reverse or not read.cigartuples or any(op!=0 for op,size in read.cigartuples):
                    raise ValueError("This source-core BAM branch requires contiguous normalized-forward standalone unit alignments; raw paired/gapped/alternate hits are not silently repaired.")
                identity=hashlib.sha256(f"{read.query_name}\0{read.reference_name}\0{read.reference_start}\0{read.reference_end}".encode()).hexdigest()
                add(ClamAlignment(identity,read.query_name,read.reference_name,int(read.reference_start),int(read.reference_end),"+",True))
    else:
        with path.open(newline="",encoding="utf-8") as stream:
            reader=csv.DictReader(stream,delimiter="," if path.suffix.lower()==".csv" else "\t")
            required={"alignment_id","read_id","transcript_id","start","end"}
            if spec.assignment_strategy == "clam_source_window_2525d38_v2":required|={"strand","is_unique"}
            names=reader.fieldnames or []
            if not required<=set(names) or len(names)!=len(set(names)) or not set(names)<={*required,"strand","is_unique"}:
                raise ValueError("Alignment table requires exact bounded identity/coordinate columns and explicit strand/is_unique for CLAM.")
            for row in reader:
                if None in row or any(v is None or len(v)>1024 for v in row.values()):raise ValueError("Alignment row is malformed or exceeds its cell bound.")
                if row.get("is_unique","true").lower() not in {"true","false"}:raise ValueError("Unique classification must be explicit true/false, not inferred.")
                add(ClamAlignment(row["alignment_id"],row["read_id"],row["transcript_id"],int(row["start"]),int(row["end"]),row.get("strand","+"),row.get("is_unique","true").lower()=="true"))
    if spec.assignment_strategy == "clam_source_window_2525d38_v2":
        if len(read_roles)>50000 or any(len(v)>100 for v in read_roles.values()):raise ValueError("Complete candidate read/alternative count exceeds source CLAM bounds.")
        if any(any(v) and (len(v)!=1 or not all(v)) for v in read_roles.values()):raise ValueError("A read cannot be both unique and multiply aligned.")
    return records


def _preflight(spec,paths,*,cancel_event=None):
    missing=[n for n in ("numpy","scipy","matplotlib") if find_spec(n) is None]
    if spec.representation=="transcript_aligned_bam" and find_spec("pysam") is None:missing.append("pysam")
    if missing:raise ValueError("Missing source-profile CPU dependencies: "+", ".join(missing))
    from .cfrna_peak_calling import read_reference
    _cancel(cancel_event)
    reference=read_reference(paths["reference_table"],paths["fasta"],SimpleNamespace(max_transcript_nt=2_000_000))
    if any(r["length_nt"]<3 for r in reference.values()):raise ValueError("Source statistical extrema require transcript length at least3.")
    groups=[_read_alignments(paths[f"sample_{i}"],reference,spec,paths.get(f"sample_{i}_index"),cancel_event=cancel_event) for i,s in enumerate(spec.samples)]
    if sum(map(len,groups))>spec.max_total_alignments:raise ValueError("Combined sample alignment budget exceeded; no discovery was run.")
    return reference,groups


def source_peak_task_specs(path,workspace):
    supplied=Path(path);budget=_WallBudget()
    try:
        path=_safe_path(path);workspace=_safe_path(workspace)
        if not path.is_relative_to(workspace):raise ValueError("Source profile requires an actual controller snapshot in this conversation.")
        spec,paths,hashes,_,_=read_source_peak_manifest(path,cancel_event=budget);budget.seconds=spec.max_wall_seconds
        _preflight(spec,paths,cancel_event=budget)
        identity=_identity(path,spec,hashes,ADAPTER_ID)
        return [{"key":"method_peak_"+identity,"title":"cfRNA Peak Analysis (Source-convention Core)",
                 "rationale":"Explicit v2 source-convention statistical core and optional complete-candidate CLAM window EM; no CNN/raw pipeline/author consensus or clinical inference.",
                 "command_preview":f"liquid-agent cfrna-peaks {path.name} --output <new-run-directory>",
                 "programmatic_api":"liquidbiopsy_agent.analysis.cfrna_peak_source_profile.run_source_peak_task",
                 "ready":True,"missing_inputs":[],"parameters":{"manifest_path":str(path),"output_dir":str(workspace/"analysis"/"methods"/f"peak_{identity}_{uuid4().hex[:10]}")},
                 "notes":["V1 per-input research result; scoped V2 numeric function comparisons do not validate every assay.","Probability mass and independently Bernoulli realized unit alignments are separate; no per-read realized mass1 constraint."]}]
    except (OSError,ValueError,RuntimeError,ImportError) as exc:
        return [{"key":"method_invalid_"+hashlib.sha256(str(supplied).encode()).hexdigest()[:16],"title":"Review cfRNA Source-profile Contract","rationale":str(exc),
                 "command_preview":"Correct actual metadata/resources; no analysis was started.","programmatic_api":"liquidbiopsy_agent.analysis.cfrna_peak_source_profile.source_peak_task_specs",
                 "ready":False,"missing_inputs":[str(exc)],"parameters":{},"notes":[supplied.name]}]


def _required(spec):
    return REQUIRED_FILES|frozenset("sample-"+hashlib.sha256(s.sample_id.encode()).hexdigest()[:12]+".png" for s in spec.samples)


def source_peak_completion_valid(marker,manifest,workspace):
    return _completion_valid(marker,manifest,workspace,read_source_peak_manifest,ADAPTER_ID,_required)


def run_source_peak_task(manifest_path,output_dir,*,cancel_event=None,progress_callback=None,max_wall_seconds=600):
    if not 0<max_wall_seconds<=600:raise ValueError("Source-profile task wall budget is bounded at600seconds.")
    budget=_WallBudget(cancel_event,seconds=max_wall_seconds)
    manifest=_safe_path(manifest_path);spec,paths,hashes,manifest_hash,_=read_source_peak_manifest(manifest,cancel_event=budget)
    budget.seconds=min(max_wall_seconds,spec.max_wall_seconds)
    reference,groups=_preflight(spec,paths,cancel_event=budget)
    output=_safe_path(output_dir);staging=_new_staging(output,manifest)
    def progress(stage,message):
        _cancel(budget)
        if progress_callback:progress_callback({"stage":stage,"message":message})
    findings=[];limitations=["Core-only source-convention research, not full cfPeak/CNN/raw-cohort/author consensus correspondence.",
        "Scoped V2 numerical comparisons cover fixed original function branches on bounded inputs; each arbitrary submitted assay remains V1 experimental.",
        "Complete caller-classified candidates do not recover missing alignments, infer unique molecules or validate UMI/library preprocessing.",
        "Original author_end and end-start statistics remain separate from normalized end_exclusive=author_end+1.",
        "Features are exact deduplicated discovered intervals, not reproduced original recurrent consensus; independently declared all-overlap counts may count one unit record in multiple regions.",
        "Source CLAM uses rectangular window density and ordered stopping statistic, not Gaussian KDE; rounded per-candidate Bernoulli realization may yield0 or multiple selected alignments per read.",
        "Pooled empirical permutation/Poisson tails are not cancer probability, clinical sensitivity, BH-FDR or evidence of patient independence."]
    try:
        selected_groups=[];by_sample={};qc={};assignments=[];features={}
        discovery=[s.sample_id for s in spec.samples if spec.purpose=="descriptive_all_samples" or s.role=="train"]
        for sample,records in zip(spec.samples,groups,strict=True):
            progress("peak_source_assignment","Applying only the explicitly declared unit-assignment strategy.")
            if spec.assignment_strategy=="clam_source_window_2525d38_v2":
                p=spec.parameters
                diagnostic=reassign_clam(records,{tx:r["length_nt"] for tx,r in reference.items()},ClamParameters(window=p.clam_window,epsilon=p.clam_epsilon,max_iterations=p.clam_max_iterations,seed=p.seed,tag_method=p.clam_tag_method,unstranded=p.clam_unstranded),cancel_event=budget,progress_callback=progress_callback)
                if any(not c["converged"] for c in diagnostic["components"]):raise ValueError("CLAM did not reach its source stopping threshold; no downstream peak output is published.")
                by_id={a.alignment_id:a for a in records}
                selected=list(diagnostic["unique_alignments"])+[by_id[a["alignment_id"]] for a in diagnostic["assignments"] if a["selected_unit_assignment"]]
                assignment_rows=[{**a,"sample_id":sample.sample_id} for a in diagnostic["assignments"]]
                assignment_rows += [{"sample_id":sample.sample_id,**asdict(a),"probability":1.0,"rounded_source_score":1.0,"selected_unit_assignment":True} for a in diagnostic["unique_alignments"]]
                audit={"candidate_records":len(records),"selected_unit_records":len(selected),"discarded_candidates":len(diagnostic["discarded_candidates"]),
                       "expected_candidate_mass_total":sum(diagnostic["expected_mass_by_read"].values()),"realized_multi_selected_total":sum(diagnostic["realized_selected_count_by_read"].values()),
                       "zero_selected_reads":sum(v==0 for v in diagnostic["realized_selected_count_by_read"].values()),"multiple_selected_reads":sum(v>1 for v in diagnostic["realized_selected_count_by_read"].values()),
                       "components":len(diagnostic["components"])}
            else:
                selected=records
                assignment_rows=[{"sample_id":sample.sample_id,**asdict(a),"probability":None,"rounded_source_score":None,"selected_unit_assignment":True} for a in records]
                audit={"candidate_records":len(records),"selected_unit_records":len(records),"expected_candidate_mass_total":None,"realized_multi_selected_total":None}
            assignments.extend(assignment_rows);by_tx=defaultdict(list)
            for a in selected:by_tx[a.transcript_id].append(SourceRead(a.alignment_id,a.start,a.end))
            selected_groups.append(by_tx);called=[];reuse=0
            if sample.sample_id in discovery:
                p=SourceCoreParameters(**{k:v for k,v in spec.parameters.model_dump().items() if not k.startswith("clam_")})
                for tx,reads in by_tx.items():
                    progress("peak_source_discovery","Calling declared source-convention transcript core peaks.")
                    result=call_source_core(tx,reference[tx]["length_nt"],reads,p,cancel_event=budget,progress_callback=progress_callback)
                    called.extend(result["peaks"]);reuse+=sum(bool(t.get("local_cache_reused")) for t in result["candidate_trace"])
            by_sample[sample.sample_id]=called
            for peak in called:features[(peak.transcript_id,peak.start,peak.end_exclusive)]=None
            if len(features)>10000:raise ValueError("Exact discovered-feature freeze exceeds10000regions.")
            qc[sample.sample_id]={**audit,"role":sample.role,"patient_id":sample.patient_id,"discovery_used":sample.sample_id in discovery,"discovered_peaks":len(called),"local_cache_reuse_count":reuse}
        regions=[{"peak_id":"peak_"+hashlib.sha256(f"{tx}\0{left}\0{right}".encode()).hexdigest()[:16],"transcript_id":tx,"start":left,"end":right} for tx,left,right in sorted(features)]
        frozen={"algorithm_profile":spec.algorithm_profile,"feature_policy":"exact_discovered_intervals_no_author_consensus","reference_sha256":spec.fasta_sha256,"annotation_sha256":spec.reference_table_sha256,"discovery_samples":discovery,"parameters":spec.parameters.model_dump(),"regions":regions}
        feature_hash=hashlib.sha256(json.dumps(frozen,sort_keys=True,allow_nan=False).encode()).hexdigest();frozen["feature_definition_hash"]=feature_hash
        _json(staging/"frozen_features.json",frozen)
        with (staging/"counts.csv").open("w",newline="") as stream:
            writer=csv.writer(stream);writer.writerow(["sample_id",*[r["peak_id"] for r in regions]])
            for sample,by_tx in zip(spec.samples,selected_groups,strict=True):
                row=[]
                for r in regions:
                    _cancel(budget)
                    row.append(sum(a.start<r["end"] and a.end>r["start"] for a in by_tx[r["transcript_id"]]))
                writer.writerow([sample.sample_id,*row]);qc[sample.sample_id]["matrix_count_mass"]=sum(row)
        with (staging/"sample_peaks.csv").open("w",newline="") as stream:
            fields=["sample_id","transcript_id","start","author_end","end_exclusive","author_statistical_length","summit","height","background","permutation_tail","poisson_tail"]
            writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
            for sample in spec.samples:
                for peak in by_sample[sample.sample_id]:writer.writerow({"sample_id":sample.sample_id,**asdict(peak),"end_exclusive":peak.end_exclusive,"author_statistical_length":peak.author_statistical_length})
        with (staging/"assignments.csv").open("w",newline="") as stream:
            fields=["sample_id","alignment_id","read_id","transcript_id","start","end","strand","probability","rounded_source_score","selected_unit_assignment"]
            writer=csv.DictWriter(stream,fieldnames=fields,extrasaction="ignore");writer.writeheader();writer.writerows(assignments)
        _json(staging/"qc.json",qc)
        from liquidbiopsy_agent.visualization.figure_export import save_figure
        from liquidbiopsy_agent.visualization.figure_style import PRIMARY, SECONDARY, plot_context, style_axes
        with plot_context():
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            progress("peak_source_plot","Rendering actual assigned coverage and the declared feature freeze.")
            for sample,by_tx in zip(spec.samples,selected_groups,strict=True):
                fig,ax=plt.subplots(figsize=(8,3.5))
                if by_tx:
                    tx=max(by_tx,key=lambda t:len(by_tx[t]));signal=source_depth(reference[tx]["length_nt"],by_tx[tx]);ax.plot(np.arange(len(signal)),signal,color=PRIMARY)
                    for peak in by_sample[sample.sample_id]:
                        if peak.transcript_id==tx:ax.axvspan(peak.start,peak.end_exclusive,color=SECONDARY,alpha=.18,hatch="//",linewidth=.5)
                    ax.set_title("Observed assigned coverage on one declared transcript")
                else:ax.text(.5,.5,"No unit alignments selected",ha="center",transform=ax.transAxes)
                style_axes(ax, grid="y")
                ax.set(xlabel="Zero-based transcript position (nt)",ylabel="Selected unit-alignment depth");fig.tight_layout();save_figure(fig, staging/("sample-"+hashlib.sha256(sample.sample_id.encode()).hexdigest()[:12]+".png"),dpi=120);plt.close(fig)
            fig,ax=plt.subplots(figsize=(8,3.5));lengths=[p.end_exclusive-p.start for peaks in by_sample.values() for p in peaks]
            if lengths:ax.hist(lengths,bins=min(20,len(set(lengths))),color=PRIMARY)
            else:ax.text(.5,.5,"No peaks passed the declared filters",ha="center",transform=ax.transAxes)
            style_axes(ax, grid="y")
            ax.set(xlabel="Normalized discovered peak length (nt)",ylabel="Core peaks");fig.tight_layout();save_figure(fig, staging/"peak_qc.png",dpi=120);plt.close(fig)
        called_intervals = sum(len(peaks) for peaks in by_sample.values())
        selected_alignments = sum(row["selected_unit_records"] for row in qc.values())
        findings=[f"Discovered {called_intervals} core peaks and froze {len(regions)} exact regions across {len(spec.samples)} declared samples."]
        summary={"method_id":METHOD_ID,"algorithm_profile":spec.algorithm_profile,"assignment_strategy":spec.assignment_strategy,"implementation_kind":"independent_reimplementation","validation_level":"V1",
                 "numerical_reference_validation":"V2_scoped_original_function_comparisons","source_kind":spec.source_kind,"synthetic_engineering_only":spec.source_kind=="synthetic_fixture",
                 "called_sample_peak_intervals":called_intervals,"selected_unit_alignments":selected_alignments,
                 "upstream_commit":UPSTREAM_COMMIT,"device":"cpu","sample_count":len(spec.samples),"consensus_regions":len(regions),"feature_policy":"exact_discovered_intervals_no_author_consensus",
                 "discovery_samples":discovery,"input_sha256":hashes,"manifest_sha256":manifest_hash,"parameters":spec.parameters.model_dump(),"feature_definition_hash":feature_hash,
                 "findings":findings,"limitations":limitations,"cnn":"not_executed"}
        _json(staging/"summary.json",summary);_json(staging/"provenance.json",{**summary,"original_restricted_source_in_product":False,"complete_original_pipeline_executed":False})
        (staging/"report.md").write_text("# cfRNA Source-convention Core Analysis\n\n"+"\n".join(findings)+"\n\n![Observed peak-length QC](peak_qc.png)\n\n"+"\n".join(f"![Observed unit-assignment coverage](sample-{hashlib.sha256(s.sample_id.encode()).hexdigest()[:12]}.png)" for s in spec.samples)+"\n\n## Limits\n\n"+"\n".join("- "+v for v in limitations)+"\n",encoding="utf-8")
        progress("peak_source_publish","Rechecking exact owned sources and publishing a new immutable result directory.")
        _,_,after,after_manifest,_=read_source_peak_manifest(manifest,cancel_event=budget)
        if after!=hashes or after_manifest!=manifest_hash:raise ValueError("Owned source inputs changed during source-core execution.")
        completion={"adapter_id":ADAPTER_ID,"adapter_version":1,"method_id":METHOD_ID,"algorithm_profile":spec.algorithm_profile,"manifest_sha256":manifest_hash,"input_sha256":hashes,"task_identity":_identity(manifest,spec,hashes,ADAPTER_ID),"feature_definition_hash":feature_hash,"validation_level":"V1","artifact_sha256":{p.name:_hash(p,budget) for p in staging.iterdir()}}
        generated=_publish(staging,output,_required(spec),completion,lambda:_cancel(budget))
        return {"output_dir":str(output),"report_path":str(output/"report.md"),"generated_files":generated,"validation_level":"V1","feature_definition_hash":feature_hash,"findings":findings,"limitations":limitations}
    except BaseException:
        from .publication import remove_generated_tree
        remove_generated_tree(staging);raise

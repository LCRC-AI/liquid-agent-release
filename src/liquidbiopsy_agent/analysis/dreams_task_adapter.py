"""Owned V1 DREAMS CPU background training and matched SNV research tasks.

No arbitrary H5, inferred molecules, automatic reference acquisition, indel
fallback or diagnostic threshold is exposed. Mathematical primitives stay in
the frozen DREAMS modules; this layer supplies controller-owned contracts.
"""
from __future__ import annotations

from dataclasses import asdict
import hashlib
from importlib.util import find_spec
import json
from pathlib import Path
from typing import Literal
from uuid import uuid4

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from liquidbiopsy_agent.methods.contracts import SHA256, Text
from .ctdna_read_error_model import AssayContract, NUMERIC_FEATURES, CATEGORICAL_FEATURES, PAPER_FEATURES, SNV_LABELS
from .ddpcr_task_adapter import (
    ADAPTER_VERSION, _WallBudget, _cancel, _completion_valid, _hash, _identity,
    _json, _new_staging, _publish, _read_snapshot, _role_inputs, _safe_path, _stage_snapshot,
)

METHOD_ID = "ctdna_read_error_model"
TASK_PREFIX = "method_dreams_"
BASE_FILES = frozenset({"summary.json", "report.md", "provenance.json", "coverage.tsv",
                        "read_error_probabilities.tsv", "read_features.tsv", "error_qc.png"})
MAX_MODEL_METADATA_BYTES = 4*1024**2


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class AssayConfiguration(StrictModel):
    platform: Text
    panel: Text
    library_protocol: Text
    reference_build: Text
    umi_convention: Literal["fgbio_cd_ce_consensus", "no_umi"]
    molecule_preparation: Literal["consensus_overlap_trimmed", "unique_fragments_overlap_trimmed"]
    material: Literal["cfDNA"]

    @model_validator(mode="after")
    def native_contract(self):
        AssayContract(**self.model_dump())
        return self


class DreamsSample(StrictModel):
    sample_id: Text
    role: Literal["train", "validation", "inference"]
    specimen_type: Literal["plasma", "serum"]
    input: Text
    input_sha256: SHA256 | None = None
    input_index: Text | None = None
    input_index_sha256: SHA256 | None = None

    @model_validator(mode="after")
    def index_role(self):
        if self.input_index_sha256 is not None and self.input_index is None:
            raise ValueError("An index hash requires an explicitly declared BAI path.")
        return self


class DreamsParameters(StrictModel):
    model_features: tuple[Text, ...] = PAPER_FEATURES
    hidden: tuple[int, ...] = (128, 64, 32)
    embedding_dimension: int = Field(default=3, ge=0, le=64)
    epochs: int = Field(default=100, ge=1, le=500)
    batch_size: int = Field(default=512, ge=1, le=4096)
    learning_rate: float = Field(default=.001, gt=0, lt=1)
    l2_regularization: float = Field(default=0, ge=0, lt=1)
    minimum_delta: float = Field(default=0, ge=0, lt=1)
    patience: int = Field(default=0, ge=0, le=1000)
    seed: int = Field(default=0, ge=0, lt=2**32)
    negative_factor: int = Field(default=1, ge=1, le=20)
    mismatch_rate_maximum: float = Field(default=1, gt=0, le=1)
    max_records: int = Field(default=200000, ge=1, le=2000000)
    max_rows: int = Field(default=200000, ge=1, le=200000)
    max_positions: int = Field(default=1000, ge=1, le=10000)
    max_em_iterations: int = Field(default=1000, ge=1, le=10000)

    @model_validator(mode="after")
    def feature_architecture(self):
        supported=NUMERIC_FEATURES | CATEGORICAL_FEATURES | {"trinucleotide_ctx"}
        if not self.model_features or len(set(self.model_features)) != len(self.model_features) or set(self.model_features)-supported:
            raise ValueError("Exactly supported, nonduplicate DREAMS model features must be declared.")
        if not self.hidden or len(self.hidden)>8 or any(not 1<=width<=256 for width in self.hidden):
            raise ValueError("The task profile permits one to eight explicit hidden widths at most256.")
        return self


class DreamsConfiguration(StrictModel):
    version: Literal[1] = 1
    method_id: Literal["ctdna_read_error_model"] = METHOD_ID
    mode: Literal["train_background", "infer_snv"]
    source_kind: Literal["observed_assay", "synthetic_fixture", "author_reference"]
    kind: Literal["snv"] = "snv"
    assay: AssayConfiguration
    samples: tuple[DreamsSample, ...] = Field(min_length=1, max_length=8)
    reference_fasta: Text
    reference_fasta_sha256: SHA256 | None = None
    reference_fai: Text
    reference_fai_sha256: SHA256 | None = None
    panel_positions: Text
    panel_positions_sha256: SHA256 | None = None
    known_variant_exclusions: Text
    known_variant_exclusions_sha256: SHA256 | None = None
    molecule_registration: Text
    molecule_registration_sha256: SHA256 | None = None
    model_metadata: Text | None = None
    model_metadata_sha256: SHA256 | None = None
    model_weights: Text | None = None
    model_weights_sha256: SHA256 | None = None
    model_contract: Text | None = None
    model_contract_sha256: SHA256 | None = None
    mutation_catalog: Text | None = None
    mutation_catalog_sha256: SHA256 | None = None
    evidence_mode: Literal["site", "catalog"] = "site"
    parameters: DreamsParameters = Field(default_factory=DreamsParameters)
    max_total_bytes: int = Field(default=512*1024**2, ge=1, le=512*1024**2)
    max_total_rows: int = Field(default=200000, ge=1, le=200000)
    max_wall_seconds: float = Field(default=600, gt=0, le=600)

    @model_validator(mode="after")
    def declared_routes(self):
        if len({s.sample_id for s in self.samples})!=len(self.samples):raise ValueError("Sample IDs must be unique.")
        roles={s.role for s in self.samples}
        models=(self.model_metadata,self.model_weights,self.model_contract)
        if self.mode=="train_background":
            if roles!={"train","validation"} or any(models) or self.mutation_catalog is not None:
                raise ValueError("Background training requires explicit train/validation BAM partitions and no imported model or mutation catalog.")
        elif roles!={"inference"} or not all(models):
            raise ValueError("SNV inference requires explicit inference BAMs and registered model.json/weights.npz/model contract.")
        for name in ("model_metadata","model_weights","model_contract","mutation_catalog"):
            if getattr(self,name+"_sha256") is not None and getattr(self,name) is None:raise ValueError("A resource hash needs its actual declared path.")
        if self.assay.umi_convention=="no_umi" and set(self.parameters.model_features)&{"umi_count","umi_errors"}:
            raise ValueError("No-UMI assays require an explicit feature list without fabricated family features.")
        return self


class ModelResourceContract(StrictModel):
    version: Literal[1]
    method_id: Literal["ctdna_read_error_model"]
    validation_level: Literal["V1"]
    clinical_validation: Literal[False]
    source_kind: Literal["observed_assay", "synthetic_fixture", "author_reference"]
    model_metadata_sha256: SHA256
    model_weights_sha256: SHA256
    reference_fasta_sha256: SHA256
    reference_fai_sha256: SHA256
    panel_positions_sha256: SHA256
    training_input_sha256: dict[str, SHA256]
    training_manifest_sha256: SHA256
    beta_scope: Literal["training_only_registered_panel_feature_grid"]
    indel_available: Literal[False]


def _fai_role(spec):
    # FastaFile must see the supplied index at FASTA-name.fai; no index creation.
    return "reference_fasta"+Path(spec.reference_fasta).suffix.lower()


def _resources(root,spec):
    roles={"reference_fasta":(spec.reference_fasta,spec.reference_fasta_sha256,512*1024**2,{".fa",".fasta",".fna"}),
        _fai_role(spec):(spec.reference_fai,spec.reference_fai_sha256,4*1024**2,{".fai"}),
        "panel_positions":(spec.panel_positions,spec.panel_positions_sha256,4*1024**2,{".tsv"}),
        "known_variant_exclusions":(spec.known_variant_exclusions,spec.known_variant_exclusions_sha256,4*1024**2,{".tsv"}),
        "molecule_registration":(spec.molecule_registration,spec.molecule_registration_sha256,32*1024**2,{".csv"})}
    for i,sample in enumerate(spec.samples):
        roles[f"sample_{i}"]=(sample.input,sample.input_sha256,512*1024**2,{".bam"})
        if sample.input_index:roles[f"sample_{i}_index"]=(sample.input_index,sample.input_index_sha256,16*1024**2,{".bai"})
    for name,maximum,suffix in (("model_metadata",MAX_MODEL_METADATA_BYTES,{".json"}),("model_weights",32*1024**2,{".npz"}),("model_contract",64000,{".json"}),("mutation_catalog",4*1024**2,{".tsv"})):
        value=getattr(spec,name)
        if value is not None:
            role={"model_metadata":"model","model_weights":"weights"}.get(name,name)
            roles[role]=(value,getattr(spec,name+"_sha256"),maximum,suffix)
    return _role_inputs(root,roles,spec.max_total_bytes)


def _freeze(spec,files,hashes):
    value=spec.model_dump(mode="json")
    for name in ("reference_fasta","reference_fai","panel_positions","known_variant_exclusions","molecule_registration","model_metadata","model_weights","model_contract","mutation_catalog"):
        role=_fai_role(spec) if name=="reference_fai" else {"model_metadata":"model","model_weights":"weights"}.get(name,name)
        if role in files:value.update({name:files[role],name+"_sha256":hashes[role]})
    value["samples"]=[{**sample.model_dump(mode="json"),"input":files[f"sample_{i}"],"input_sha256":hashes[f"sample_{i}"],
        "input_index":files.get(f"sample_{i}_index"),"input_index_sha256":hashes.get(f"sample_{i}_index")} for i,sample in enumerate(spec.samples)]
    return DreamsConfiguration.model_validate_json(json.dumps(value))


def _no_native(spec,*,require_ready=False):
    return None


def stage_dreams_contract(source,workspace,spec:DreamsConfiguration,*,cancel_event=None):
    return _stage_snapshot(source,workspace,spec,_resources,_freeze,_no_native,METHOD_ID,cancel_event=cancel_event)


def read_dreams_manifest(path,*,cancel_event=None):
    values=_read_snapshot(Path(path),DreamsConfiguration,_resources,_no_native,METHOD_ID,cancel_event=cancel_event)
    return (*values[:4],None)


def _positions(path,maximum,*,allow_empty=False):
    table=pd.read_csv(path,sep="\t",dtype={"chr":str},keep_default_na=False)
    if list(table.columns)!=["chr","genomic_pos"] or len(table)>maximum or (not len(table) and not allow_empty):
        raise ValueError("Actual position TSV must contain chr/genomic_pos, within its explicit site budget.")
    if not pd.api.types.is_integer_dtype(table.genomic_pos) or (table.genomic_pos<1).any() or table.chr.eq("").any() or table.duplicated().any():
        if not len(table) and allow_empty:return []
        raise ValueError("Position TSV requires unique positive one-based integer sites; no alias or coordinate conversion.")
    return list(zip(table.chr,table.genomic_pos.astype(int)))


def _registration(path,spec):
    table=pd.read_csv(path,dtype=str,keep_default_na=False)
    columns={"sample_id","qname","read_group","molecule_id","patient_id","role","is_background","known_variants_excluded"}
    if set(table.columns)!=columns or not 0<len(table)<=spec.max_total_rows or table.duplicated(["sample_id","qname","read_group"]).any():
        raise ValueError("Actual CSV must uniquely register sample/read-group/qname to explicit patient, molecule and partition.")
    for field in ("sample_id","qname","patient_id","molecule_id"):
        if table[field].str.len().eq(0).any() or table[field].str.len().gt(256).any():raise ValueError("Registration identities must be explicit bounded nonempty strings.")
    for field in ("is_background","known_variants_excluded"):
        if not table[field].isin(("true","false")).all():raise ValueError("Registration booleans must be explicit lowercase true/false values.")
        table[field]=table[field].eq("true")
    samples={s.sample_id:s.role for s in spec.samples}
    if set(table.sample_id)!=set(samples) or not table.role.eq(table.sample_id.map(samples)).all():raise ValueError("Every registration sample/partition must match an actual declared BAM.")
    if (table.groupby("patient_id").role.nunique()>1).any() or (table.groupby("molecule_id").role.nunique()>1).any():raise ValueError("Patient or molecule leakage across background/evaluation partitions.")
    if (table.groupby("molecule_id").sample_id.nunique()>1).any():raise ValueError("One molecular identity cannot be duplicated across BAM samples.")
    if spec.mode=="train_background" and not table[["is_background","known_variants_excluded"]].all().all():raise ValueError("Actual background/exclusion metadata is required; no tumour/germline/CHIP status is invented.")
    return table


def _model(paths,spec,hashes):
    from .dreams_network import load_dreams_model
    from .ctdna_read_error_model import require_matching_assay
    contract=ModelResourceContract.model_validate_json(paths["model_contract"].read_bytes())
    if contract.model_metadata_sha256!=hashes["model"] or contract.model_weights_sha256!=hashes["weights"] or contract.reference_fasta_sha256!=hashes["reference_fasta"] or contract.reference_fai_sha256!=hashes[_fai_role(spec)] or contract.panel_positions_sha256!=hashes["panel_positions"]:
        raise ValueError("Registered model resources/reference/panel do not match actual supplied file hashes.")
    if contract.source_kind=="synthetic_fixture" and spec.source_kind!="synthetic_fixture":raise ValueError("An engineering model cannot be relabelled as an observed assay model.")
    model=load_dreams_model(paths["model"].parent)
    require_matching_assay(model.assay,AssayContract(**spec.assay.model_dump()))
    if model.kind!="snv" or model.source_scope!="source_architecture_independent_training_V1" or model.calibration_beta is None or not model.training_patient_ids or not model.training_molecule_ids:
        raise ValueError("SNV inference requires actual registered training identities and an explicit training-only beta; indel is unavailable.")
    schema=model.network.schema
    features=set(schema.numeric)|{name for name,_ in schema.categorical}|({"trinucleotide_ctx"} if schema.embedding_dim else set())
    if features!=set(spec.parameters.model_features) or schema.hidden!=spec.parameters.hidden or schema.embedding_dim!=(spec.parameters.embedding_dimension if "trinucleotide_ctx" in features else 0):
        raise ValueError("Declared feature/architecture configuration contradicts the actual registered numeric model.")
    return model


def _preflight(spec,paths,hashes,*,cancel_event=None):
    """Actual bounded inputs/encoding qualification, never a neural/statistical fit."""
    from .ctdna_read_error_model import extract_bam_features
    missing=[name for name in ("numpy","scipy","pandas","pysam","torch","matplotlib") if find_spec(name) is None]
    if missing:raise ValueError("Missing actual local dependencies: "+", ".join(missing))
    import pysam
    positions=_positions(paths["panel_positions"],spec.parameters.max_positions)
    exclusions=set(_positions(paths["known_variant_exclusions"],10000,allow_empty=True))
    registration=_registration(paths["molecule_registration"],spec)
    fasta=paths["reference_fasta"];index=paths[_fai_role(spec)]
    if index!=Path(str(fasta)+".fai"):raise ValueError("The supplied FASTA index must be bound to the owned reference; automatic indexing is forbidden.")
    with pysam.FastaFile(str(fasta)) as reference:
        lengths=dict(zip(reference.references,reference.lengths))
        if any(chrom not in lengths or pos<6 or pos+5>lengths[chrom] for chrom,pos in positions):raise ValueError("Actual panel lacks complete reference context; no missing bases or chromosome aliases are fabricated.")
        if any(chrom not in lengths or pos>lengths[chrom] for chrom,pos in exclusions):raise ValueError("Exclusion coordinates contradict actual FASTA bounds.")
    frames=[];coverage=[];total_rows=0
    for i,sample in enumerate(spec.samples):
        _cancel(cancel_event);bam_path=paths[f"sample_{i}"];bai=paths.get(f"sample_{i}_index")
        if bai and bai.read_bytes()[:4]!=b"BAI\x01":raise ValueError("Explicit BAM index is not an actual BAI.")
        with pysam.AlignmentFile(bam_path,"rb",index_filename=str(bai) if bai else None) as bam:
            if bai:bam.check_index()
            contigs=dict(zip(bam.references,bam.lengths))
            builds={row["AS"] for row in bam.header.to_dict().get("SQ",[]) if row.get("AS")}
            if builds and builds!={spec.assay.reference_build}:raise ValueError("Actual BAM assembly tags contradict the declared assay.")
            if any(chrom not in contigs or contigs[chrom]!=lengths[chrom] for chrom,_ in positions):raise ValueError("Actual BAM/FASTA contigs differ; source mini mismatch is not accepted as a model-ready assay.")
        extracted=extract_bam_features(bam_path,fasta,positions,include_umi=spec.assay.umi_convention=="fgbio_cd_ce_consensus",kind="snv",
            max_records=spec.parameters.max_records,max_rows=spec.parameters.max_rows,timeout_seconds=spec.max_wall_seconds,cancel_event=cancel_event)
        if extracted.warnings:raise ValueError("BAM/reference identity warnings block assay-ready inference/training.")
        local=registration[registration.sample_id.eq(sample.sample_id)]
        frame=extracted.features.merge(local,on=["qname","read_group"],how="left",validate="many_to_one")
        if frame.empty or frame[["patient_id","molecule_id","role"]].isna().any().any():raise ValueError("Each selected molecule needs actual patient/partition registration; empty BAM is unscored, not negative.")
        tagged=frame[frame.source_molecule_tag.ne("")]
        if len(tagged) and (tagged.groupby(["read_group","source_molecule_tag"])[["molecule_id","patient_id"]].nunique()>1).any().any():
            raise ValueError("Actual source MI family tags contradict the explicit molecule/patient registration; independent families cannot be invented.")
        if not frame.ref.isin(SNV_LABELS).all():raise ValueError("Actual reference bases must be unambiguous ATCG for the declared SNV model; numeric features do not resolve unknown alleles.")
        if frame.duplicated(["molecule_id","chr","genomic_pos"]).any() or (frame.base_quality<13).any() or not frame.obs.isin(SNV_LABELS).all():raise ValueError("Overlap/family duplication, low quality or unverified SNV labels require upstream resolution; no independent evidence is invented.")
        frame["original_qname"]=frame.qname;frame["qname"]=sample.sample_id+"::"+frame.qname
        frame=frame[[((c,int(p)) not in exclusions) if sample.role!="inference" else True for c,p in zip(frame.chr,frame.genomic_pos)]].copy()
        if frame.empty:raise ValueError("No registered background remains after explicit exclusions.")
        total_rows+=len(frame)
        if total_rows>spec.max_total_rows:raise ValueError("Combined actual feature rows exceed the explicit CPU/output budget.")
        frames.append(frame);cov=extracted.coverage.copy();cov["sample_id"]=sample.sample_id;coverage.append(cov)
    data=pd.concat(frames,ignore_index=True)
    if data.duplicated(["molecule_id","chr","genomic_pos"]).any():raise ValueError("Duplicate molecular evidence across sample files.")
    model=None;mutations=None
    if spec.mode=="train_background":
        from .dreams_network import DreamsSchema,encode_features
        train=data[data.role.eq("train")];valid=data[data.role.eq("validation")]
        counts=train.assign(_error=train.obs.ne(train.ref)).groupby(["chr","genomic_pos"])._error.agg(["sum","count"])
        allowed=set(counts.index[counts["sum"]/counts["count"]<spec.parameters.mismatch_rate_maximum])
        errors=sum(obs!=ref and (c,int(p)) in allowed for c,p,obs,ref in zip(train.chr,train.genomic_pos,train.obs,train.ref))
        if not errors or not train.obs.eq(train.ref).any() or not len(valid):raise ValueError("Actual background needs error+matching training rows and disjoint nonempty validation; no beta or labels are invented.")
        if errors*(1+spec.parameters.negative_factor)+len(valid)>spec.max_total_rows:raise ValueError("Requested background sampling exceeds the actual aggregate row budget.")
        # Inspect the candidate encoding from training only, without fit_schema,
        # network initialization, sampling, optimizer, calibration or fitting.
        features=set(spec.parameters.model_features)
        if features-set(data.columns):raise ValueError("Declared model features are absent from the actual read/library extraction.")
        categorical=tuple((name,tuple(sorted(set(train[name].tolist())))) for name in sorted(features&CATEGORICAL_FEATURES))
        schema=DreamsSchema(tuple(sorted(features&NUMERIC_FEATURES)),categorical,spec.parameters.embedding_dimension if "trinucleotide_ctx" in features else 0,spec.parameters.hidden,"snv")
        if spec.max_total_rows*schema.input_width>10000000:raise ValueError("Declared encoded input exceeds the CPU matrix budget.")
        identity_metadata={"training_patient_ids":sorted(set(train.patient_id)),"training_molecule_ids":sorted(set(train.molecule_id)),"schema":asdict(schema),"assay":spec.assay.model_dump()}
        if len(json.dumps(identity_metadata).encode())+4096>MAX_MODEL_METADATA_BYTES:raise ValueError("Actual model identity/schema metadata exceeds the reusable4MiB model snapshot budget; no fitting was performed.")
        encode_features(train,schema);encode_features(valid,schema)
    else:
        from .dreams_network import encode_features
        model=_model(paths,spec,hashes)
        if set(data.patient_id)&set(model.training_patient_ids) or set(data.molecule_id)&set(model.training_molecule_ids):raise ValueError("Evaluation shares training patients or molecules; assay-model reuse is not an independent holdout.")
        encode_features(data,model.network.schema)
        if spec.mutation_catalog is not None:
            mutations=pd.read_csv(paths["mutation_catalog"],sep="\t",dtype={"chr":str,"ref":str,"alt":str},keep_default_na=False)
            if list(mutations.columns)!=["chr","genomic_pos","ref","alt"] or not 1<=len(mutations)<=64 or not pd.api.types.is_integer_dtype(mutations.genomic_pos) or mutations.duplicated(["chr","genomic_pos"]).any():raise ValueError("SNV catalog needs unique chr/genomic_pos/ref/alt and at most64 loci.")
            if spec.evidence_mode=="site" and len(mutations)!=1:raise ValueError("Site evidence requires exactly one declared locus.")
            with pysam.FastaFile(str(fasta)) as reference:
                for item in mutations.to_dict("records"):
                    if (item["chr"],int(item["genomic_pos"])) not in positions or item["ref"] not in SNV_LABELS or item["alt"] not in SNV_LABELS or item["ref"]==item["alt"] or reference.fetch(item["chr"],item["genomic_pos"]-1,item["genomic_pos"])!=item["ref"]:raise ValueError("Mutation allele/panel/reference mismatch; indel and clinical diagnostic calls are unavailable.")
            selected=data.merge(mutations[["chr","genomic_pos"]],on=["chr","genomic_pos"])
            if selected.molecule_id.duplicated().any():raise ValueError("Catalog loci share molecules; correlation-aware aggregation is unavailable.")
            for item in mutations.to_dict("records"):
                counter=data[data.chr.eq(item["chr"])&data.genomic_pos.eq(item["genomic_pos"])].copy()
                counter["ref"]=item["alt"]
                encode_features(counter,model.network.schema)
    _cancel(cancel_event)
    return {"data":data,"coverage":pd.concat(coverage,ignore_index=True),"model":model,"mutations":mutations,"exclusions":exclusions}


def _required(spec):
    extra={"model.json","weights.npz","model.contract.json","training_history.tsv","background_calibration.json","background_calibration.tsv"} if spec.mode=="train_background" else {"snv_evidence.json","snv_evidence.tsv"}
    return BASE_FILES | frozenset(extra)


def _safe_error(exc):
    if isinstance(exc,ValidationError):
        return "; ".join(".".join(map(str,e["loc"]))+": "+e["msg"] for e in exc.errors(include_input=False,include_url=False))
    if isinstance(exc,TimeoutError):return "DREAMS qualification exceeded its explicit whole-task wall budget; no result was published."
    if isinstance(exc,OSError):return "Scientific file qualification failed; source filesystem paths are withheld."
    if str(exc).startswith(("could not convert","invalid literal")):return "Malformed scientific numeric content; raw values are withheld."
    return str(exc)


def dreams_task_specs(path,workspace):
    supplied=Path(path);budget=_WallBudget()
    try:
        path=_safe_path(path);workspace=_safe_path(workspace)
        if not path.is_relative_to(workspace):raise ValueError("DREAMS task requires a controller snapshot in this conversation.")
        spec,paths,hashes,_,_=read_dreams_manifest(path,cancel_event=budget);budget.seconds=spec.max_wall_seconds
        _preflight(spec,paths,hashes,cancel_event=budget);identity=_identity(path,spec,hashes,METHOD_ID)
        return [{"key":TASK_PREFIX+identity,"title":"DREAMS Background Training" if spec.mode=="train_background" else "DREAMS Matched SNV Research Evidence",
            "rationale":"Run explicit matched cfDNA read/library/reference inputs on bounded CPU; V1 experimental, no clinical threshold or indel fallback.",
            "command_preview":f"liquid-agent dreams {path.name} --output <new-run-directory>","ready":True,"missing_inputs":[],
            "programmatic_api":"liquidbiopsy_agent.analysis.dreams_task_adapter.run_dreams_task",
            "parameters":{"manifest_path":str(path),"output_dir":str(workspace/"analysis"/"methods"/f"dreams_{identity}_{uuid4().hex[:10]}")},
            "notes":["Indel is unavailable in this product task; author categorical H5 is not an assay model.","Error/likelihood outputs are not cancer, clinical TF or MRD probabilities."]}]
    except (OSError,ValueError,RuntimeError,KeyError,TypeError) as exc:
        error=_safe_error(exc)
        return [{"key":"method_invalid_"+hashlib.sha256(str(supplied).encode()).hexdigest()[:16],"title":"Review DREAMS Assay Contract","rationale":error,
            "command_preview":"Correct actual BAM/reference/model/background inputs; no fitting was performed.","ready":False,"missing_inputs":[error],"parameters":{},"notes":[supplied.name]}]


def _probability_table(data,model,beta,budget,timeout):
    from .ctdna_read_error_model import correct_probabilities
    probabilities=correct_probabilities(model.predict(data,timeout_seconds=timeout,cancel_event=budget),data.ref.tolist(),beta)
    table=data[["sample_id","molecule_id","patient_id","chr","genomic_pos","ref","obs"]].copy()
    for i,label in enumerate(SNV_LABELS):table["p_read_"+label]=probabilities[:,i]
    table["interpretation"]="conditional_read_error_not_cancer_probability"
    return table


def run_dreams_task(manifest_path,output_dir,*,cancel_event=None,progress_callback=None):
    from .ctdna_read_error_model import sample_background_training,evaluate_background_calibration,prepare_locus_evidence,fit_evidence,SOURCE_COMMIT
    budget=_WallBudget(cancel_event);manifest=_safe_path(manifest_path)
    spec,paths,hashes,manifest_hash,_=read_dreams_manifest(manifest,cancel_event=budget);budget.seconds=spec.max_wall_seconds
    prepared=_preflight(spec,paths,hashes,cancel_event=budget);output=_safe_path(output_dir)
    from .dreams_network import train_dreams,save_dreams_model
    staging=_new_staging(output,manifest)
    def progress(stage,message):
        _cancel(budget)
        if progress_callback:progress_callback({"stage":stage,"message":message})
    limits=["V1 source-derived CPU implementation, not executed original R/TensorFlow or clinical validation.",
        "Source mixture parameters, asymptotic p-values and read errors are not cancer/clinical TF/MRD probabilities.",
        "Indel, complex alleles, shared-molecule catalog correction and automatic clinical thresholds are unavailable.",
        "Only supplied panel/registered read feature coverage is modeled; full Rsamtools denominator equality remains pending."]
    try:
        data=prepared["data"];prepared["coverage"].to_csv(staging/"coverage.tsv",sep="\t",index=False)
        data.to_csv(staging/"read_features.tsv",sep="\t",index=False)
        state="matched_snv_research_complete"
        if spec.mode=="train_background":
            progress("dreams_background_sampling","Sampling the registered training partition only; validation remains unsampled.")
            train=data[data.role.eq("train")].copy();valid=data[data.role.eq("validation")].copy()
            counts=train.assign(_error=train.obs.ne(train.ref)).groupby(["chr","genomic_pos"])._error.agg(["sum","count"])
            allowed=set(counts.index[counts["sum"]/counts["count"]<spec.parameters.mismatch_rate_maximum])
            errors=sum(obs!=ref and (c,int(p)) in allowed for c,p,obs,ref in zip(train.chr,train.genomic_pos,train.obs,train.ref))
            sampled,sampling=sample_background_training(train,sampled_matches=int(errors)*spec.parameters.negative_factor,eligible_coverage=len(train),
                excluded_positions=set(),mm_rate_max=spec.parameters.mismatch_rate_maximum,seed=spec.parameters.seed)
            progress("dreams_train","Training the frozen source architecture on actual registered background errors and matches.")
            parameters=spec.parameters
            result=train_dreams(sampled,valid,model_features=parameters.model_features,assay=AssayContract(**spec.assay.model_dump()),
                hidden=parameters.hidden,ctx3_embed_dim=parameters.embedding_dimension,epochs=parameters.epochs,batch_size=parameters.batch_size,
                lr=parameters.learning_rate,l2_reg=parameters.l2_regularization,min_delta=parameters.minimum_delta,patience=parameters.patience,
                seed=parameters.seed,timeout_seconds=spec.max_wall_seconds,cancel_event=budget)
            model=result.model;model.calibration_beta=sampling["beta"]
            # Conservatively exclude the entire qualified training partition,
            # including background molecules not selected by random weighting.
            model.training_patient_ids=frozenset(train.patient_id);model.training_molecule_ids=frozenset(train.molecule_id)
            progress("dreams_calibration","Evaluating descriptive held-out background calibration; no threshold is trained.")
            calibration=evaluate_background_calibration(model.predict(valid,timeout_seconds=spec.max_wall_seconds,cancel_event=budget),valid.ref.tolist(),valid.obs.tolist(),
                beta=model.calibration_beta,training_patient_ids=set(model.training_patient_ids),heldout_patient_ids=valid.patient_id.tolist())
            save_dreams_model(model,staging/"native_model")
            for name in ("model.json","weights.npz"):(staging/"native_model"/name).rename(staging/name)
            (staging/"native_model").rmdir()
            _json(staging/"model.contract.json",{"version":1,"method_id":METHOD_ID,"validation_level":"V1","clinical_validation":False,"source_kind":spec.source_kind,
                "model_metadata_sha256":_hash(staging/"model.json",budget),"model_weights_sha256":_hash(staging/"weights.npz",budget),
                "reference_fasta_sha256":hashes["reference_fasta"],"reference_fai_sha256":hashes[_fai_role(spec)],"panel_positions_sha256":hashes["panel_positions"],
                "training_input_sha256":hashes,"training_manifest_sha256":manifest_hash,"beta_scope":"training_only_registered_panel_feature_grid","indel_available":False})
            pd.DataFrame(result.history).to_csv(staging/"training_history.tsv",sep="\t",index=False)
            _json(staging/"background_calibration.json",{"calibration":calibration,"sampling":sampling,"split":result.split_receipt,"validation_sampling":"none"})
            pd.DataFrame(calibration["bins"]).to_csv(staging/"background_calibration.tsv",sep="\t",index=False)
            probabilities=_probability_table(valid,model,model.calibration_beta,budget,spec.max_wall_seconds)
            state="background_model_trained_unvalidated_clinically"
        else:
            model=prepared["model"]
            progress("dreams_snv_inference","Computing matched conditional read errors; no diagnostic probabilities are produced.")
            probabilities=_probability_table(data,model,model.calibration_beta,budget,spec.max_wall_seconds)
            evidence=[]
            if prepared["mutations"] is not None:
                progress("dreams_likelihood","Fitting the declared molecule-disjoint source SNV likelihood model.")
                loci=prepare_locus_evidence(data,prepared["mutations"],model,model_assay=model.assay,observed_assay=AssayContract(**spec.assay.model_dump()),
                    beta=model.calibration_beta,timeout_seconds=spec.max_wall_seconds,cancel_event=budget)
                groups=[loci] if spec.evidence_mode=="catalog" else [[locus] for locus in loci]
                for group in groups:
                    _cancel(budget);fit=fit_evidence(group,mode=spec.evidence_mode,max_iterations=spec.parameters.max_em_iterations,timeout_seconds=spec.max_wall_seconds,cancel_event=budget)
                    record=asdict(fit);record["source_model_mixture_parameter"]=record.pop("tf_est")
                    record.update(locus_ids=[l.locus_id for l in group],clinical_tumor_fraction=None,cancer_probability=None,diagnostic_threshold=None)
                    evidence.append(record)
            _json(staging/"snv_evidence.json",{"status":"source_likelihood_research" if evidence else "not_requested","mode":spec.evidence_mode,"evidence":evidence,"indel_available":False,"limits":limits})
            rows=[{k:v for k,v in record.items() if k in ("status","source_model_mixture_parameter","r_est","statistic","source_asymptotic_pvalue","converged","iterations")} for record in evidence]
            pd.DataFrame(rows,columns=["status","source_model_mixture_parameter","r_est","statistic","source_asymptotic_pvalue","converged","iterations"]).to_csv(staging/"snv_evidence.tsv",sep="\t",index=False)
        probabilities.to_csv(staging/"read_error_probabilities.tsv",sep="\t",index=False)
        from liquidbiopsy_agent.visualization.figure_export import save_figure
        from liquidbiopsy_agent.visualization.figure_style import PRIMARY, plot_context, style_axes
        with plot_context():
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            fig,ax=plt.subplots(figsize=(7,4))
            predicted=1-probabilities[["p_read_"+base for base in SNV_LABELS]].to_numpy()[np.arange(len(probabilities)),[SNV_LABELS.index(base) for base in probabilities.ref]]
            ax.hist(predicted,bins=20,color=PRIMARY);ax.set(xlabel="Conditional read error probability",ylabel="Registered read-position observations",title="Research read-error QC")
            style_axes(ax, grid="y")
            fig.tight_layout();save_figure(fig, staging/"error_qc.png",dpi=120);plt.close(fig)
        findings=[f"Completed {spec.mode} for {len(spec.samples)} explicitly registered cfDNA BAM samples; {len(data)} read-position observations inspected."]
        summary={"method_id":METHOD_ID,"adapter_version":ADAPTER_VERSION,"execution_state":state,"scientific_result_available":True,"validation_level":"V1",
            "source_kind":spec.source_kind,"synthetic_engineering_only":spec.source_kind=="synthetic_fixture","findings":findings,"limitations":limits,
            "parameters":spec.model_dump(mode="json"),"manifest_sha256":manifest_hash,"input_sha256":hashes,"indel_available":False,"clinical_validation":False}
        if spec.mode == "train_background":
            summary["validation_observation_count"] = calibration["rows"]
            findings.append(f"Held-out calibration used {calibration['rows']} registered read-position observations.")
        _json(staging/"summary.json",summary)
        _json(staging/"provenance.json",{"source_commit":SOURCE_COMMIT,"implementation_kind":"source_derived_python_cpu","validation_level":"V1",
            "manifest_sha256":manifest_hash,"input_sha256":hashes,"assay":spec.assay.model_dump(),"source_kind":spec.source_kind,
            "reference_panel_bound_to_model":True,"clinical_validation":False,"author_H5_used":False,"R_TensorFlow_used":False,
            "actual_model_schema":asdict(model.network.schema),
            "read_identity_deviation":"Original qname retained; sample_id::qname namespaces distinct source BAM sampling groups.","indel_available":False})
        (staging/"report.md").write_text("# DREAMS matched cfDNA research task\n\n"+"\n".join(findings)+"\n\n"+
            "The output contains conditional read errors and, if requested, source likelihood statistics. No cancer probability, clinically calibrated tumor fraction or MRD decision was produced.\n\n"+"\n".join("- "+item for item in limits)+"\n",encoding="utf-8")
        progress("dreams_publish","Verifying registered files and publishing a new owned numeric research result.")
        _,_,final_hashes,final_manifest_hash,_=read_dreams_manifest(manifest,cancel_event=budget)
        if final_hashes!=hashes or final_manifest_hash!=manifest_hash:raise ValueError("Owned DREAMS source/reference/model changed during execution.")
        generated=_publish(staging,output,_required(spec),{"adapter_id":METHOD_ID,"adapter_version":ADAPTER_VERSION,"method_id":METHOD_ID,
            "manifest_sha256":manifest_hash,"input_sha256":hashes,"task_identity":_identity(manifest,spec,hashes,METHOD_ID),"validation_level":"V1"},lambda:_cancel(budget))
        return {"output_dir":str(output),"report_path":str(output/"report.md"),"generated_files":generated,"findings":findings,
            "limitations":limits,"validation_level":"V1","execution_state":state,"scientific_result_available":True}
    except BaseException:
        from .publication import remove_generated_tree
        remove_generated_tree(staging);raise


def dreams_completion_valid(path,manifest,workspace):
    return _completion_valid(path,manifest,workspace,read_dreams_manifest,METHOD_ID,_required)

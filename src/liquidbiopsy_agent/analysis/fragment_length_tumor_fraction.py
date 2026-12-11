"""Opt-in Fragle research conformity and independently fitted length research.

Fixed original resources are CC-BY-NC-SA-4.0 caller-owned external inputs.
They are never bundled, downloaded or enabled by default. Mathematical model
structure is distinguished from original resources and from an independently
trained model; neither is a clinical calibration or MRD detection limit.
Fragle attribution: Guanhua Zhu, Chowdhury Rafeed Rahman, Anders Jacobsen
Skanderup and colleagues; DOI10.1038/s41551-025-01370-3, skandlab/FRAGLE.
The source-informed original-resource adapter is conditional research work,
not an assertion of unrestricted public redistribution or relicensing.
"""
from __future__ import annotations

from bisect import bisect_left
import csv
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any, Literal
from uuid import uuid4

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator
try:
    import torch
    from torch import nn
except ImportError:
    # Contracts and the base workbench can load without this optional extra.
    # This supplies no numerical fallback or executable substitute network.
    torch = None
    class _UnavailableTorchModule:
        def __init__(self, *args, **kwargs):
            raise ImportError("Install the fragment-length-tf extra before constructing a research network.")
    class _UnavailableTorchNamespace:
        Module = _UnavailableTorchModule
    nn = _UnavailableTorchNamespace()

from .fragle_safe_loader import Descriptor, read_inert, read_original_state
from .publication import publish_new_directory, remove_generated_tree


METHOD_ID = 'fragment_length_tumor_fraction'
IMPLEMENTATION_VERSION = 1
FRAGLE_COMMIT = '3212220151e4250cd8eeb5f26f50c17b878a55da'
LENGTHS = np.arange(51, 401)
ORIGINAL_HASHES = {
    'ht_weights': 'ea0717a85ec1cc8926814ec5b114f5e299a12de4d67ccb300dd9d143c3ee4cc4',
    'lt_weights': 'd5134da828adc01284ee54a3c4fd3a885ee87de0871e8e7a72f1aeab6bbbc03c',
    'selector': '2cc7dd0ea3d809d6a9e7797a649fb6c069f4f34941e7fd5f191fdaf258215010',
    'metadata': '7861c414723ba803b3ed52cac3717437ebc8e8a879600e765c3568177103b4d8',
    'hg19_regions': '490cbe73656dcf7be29cf1c552d32ed8515be774386635417178018ed25e4ba4',
    'hg38_regions': '65adb9e88eb6fa7f054a85515d0d2de1a181244f2d16f847bca6d69fd35f87d3',
}


class FragleFile(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    path: str = Field(min_length=1, max_length=1024)
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class FragleSample(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    sample_id: str = Field(pattern=r'^[A-Za-z][A-Za-z0-9_.-]{0,119}$')
    subject_id: str | None = Field(default=None, min_length=1, max_length=120)
    assay_protocol: str = Field(min_length=1, max_length=500)
    feature_generation_provenance: str = Field(min_length=1, max_length=1000)
    bam: FragleFile | None = None
    bai: FragleFile | None = None
    counts: list[int] | None = Field(default=None, min_length=350, max_length=350)


class FragleLimits(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    max_bam_bytes: int = Field(default=2_000_000_000, ge=1, le=20_000_000_000)
    max_samples: int = Field(default=32, ge=1, le=256)
    max_alignment_visits: int = Field(default=100_000_000, ge=1, le=500_000_000)
    timeout_seconds: int = Field(default=600, ge=1, le=7200)


class FragleManifest(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    version: Literal[1]
    method_id: Literal['fragment_length_tumor_fraction'] = METHOD_ID
    assay: Literal['cfdna']
    molecular_material: Literal['cell_free_DNA']
    specimen_type: Literal['plasma']
    representation: Literal['region_filtered_fragment_length_counts']
    feature_policy: Literal['Fragle_3212220151_51_400_positive_TLEN']
    genome_build: Literal['hg19','GRCh37','hg38']
    mode: Literal['wgs','off_target','targeted','histogram']
    resource_kind: Literal['original_research_adapter']
    rights_scope: Literal['internal_original_conformity']
    resource_license: Literal['CC-BY-NC-SA-4.0']
    usage_acknowledgement: Literal['no_default_commercial_use_no_redistribution_no_clinical_calibration']
    metadata: FragleFile
    ht_weights: FragleFile
    lt_weights: FragleFile
    selector: FragleFile
    regions: FragleFile
    target_bed: FragleFile | None = None
    samples: list[FragleSample] = Field(min_length=1, max_length=256)
    ood_max_abs_standardized_feature: float | None = Field(default=None, gt=0, le=100)
    limits: FragleLimits = Field(default_factory=FragleLimits)

    @model_validator(mode='after')
    def consistent(self):
        if len(self.samples)>self.limits.max_samples or len({s.sample_id for s in self.samples})!=len(self.samples):
            raise ValueError('Unique sample IDs within the declared sample budget are required.')
        for name in ['metadata','ht_weights','lt_weights','selector']:
            if getattr(self,name).sha256!=ORIGINAL_HASHES[name]:raise ValueError('Only unchanged pinned research resources are accepted.')
        region='hg38_regions' if self.genome_build=='hg38' else 'hg19_regions'
        if self.regions.sha256!=ORIGINAL_HASHES[region]:raise ValueError('Original assembly-specific regions are required, not an arbitrary histogram region set.')
        if (self.mode=='targeted')!=(self.target_bed is not None):raise ValueError('Targeted mode requires the actual on-target BED; other modes must not supply one.')
        for sample in self.samples:
            if self.mode=='histogram':
                if sample.counts is None or sample.bam is not None or sample.bai is not None:raise ValueError('Histogram mode requires explicit 350-bin counts and generation provenance, no BAM aliases.')
                if any(n<0 or n>10**12 for n in sample.counts):raise ValueError('Counts must be nonnegative bounded integers.')
            elif sample.bam is None or sample.bai is None or sample.counts is not None:
                raise ValueError('BAM modes require both BAM and BAI, no implicit histogram replacement.')
        return self


class Guard:
    def __init__(self, event=None, timeout=600):
        if not np.isfinite(timeout) or not 0<timeout<=7200:raise ValueError('Timeout must be positive and at most7200s.')
        self.event=event;self.deadline=time.monotonic()+timeout
    def check(self):
        if self.event is not None and self.event.is_set():raise InterruptedError('Fragle research operation cancelled.')
        if time.monotonic()>self.deadline:raise TimeoutError('Fragle research operation timed out.')


def _hash(path: Path, check=None) -> str:
    digest=hashlib.sha256()
    with path.open('rb') as reader:
        for chunk in iter(lambda:reader.read(1024**2),b''):
            if check:check()
            digest.update(chunk)
    return digest.hexdigest()


def read_manifest(path: str | Path) -> tuple[FragleManifest,dict[str,Path]]:
    path=Path(path).resolve()
    if not path.is_file() or path.stat().st_size>2_000_000:raise ValueError('Bounded regular method JSON required.')
    spec=FragleManifest.model_validate_json(path.read_text())
    entries={name:getattr(spec,name) for name in ['metadata','ht_weights','lt_weights','selector','regions']}
    if spec.target_bed:entries['target_bed']=spec.target_bed
    for sample in spec.samples:
        if sample.bam:entries['bam:'+sample.sample_id]=sample.bam;entries['bai:'+sample.sample_id]=sample.bai
    files={}
    for name,entry in entries.items():
        rel=Path(entry.path)
        if rel.is_absolute() or '..' in rel.parts:raise ValueError('Source paths must be relative without traversal.')
        source=(path.parent/rel).resolve()
        if not source.is_relative_to(path.parent) or not source.is_file() or not os.access(source,os.R_OK):raise ValueError('Readable sources within manifest root required.')
        limit=spec.limits.max_bam_bytes if name.startswith('bam:') else (16_000_000 if name=='regions' else 8_000_000)
        if not 0<source.stat().st_size<=limit:raise ValueError('Source exceeds declared size budget.')
        files[name]=source
    if len(files)!=len(set(files.values())):raise ValueError('Scientific sources must not alias one another.')
    return spec,files


def read_regions(path: str | Path) -> list[tuple[str,int,int]]:
    path=Path(path)
    if path.stat().st_size>16_000_000:raise ValueError('Region input exceeds16MB.')
    table=pd.read_csv(path)
    if list(table.columns) not in [['contig','start','end'],['chromosome','start','end']] or not 1<=len(table)<=500_000:
        raise ValueError('Reviewed three-column assembly region table required.')
    regions=[]
    for contig,start,end in table.itertuples(index=False,name=None):
        if not isinstance(contig,str) or not contig or not isinstance(start,(int,np.integer)) or not isinstance(end,(int,np.integer)) or not 0<=start<end:
            raise ValueError('Invalid region identity or half-open coordinates.')
        regions.append((contig,int(start),int(end)))
    if len(set(regions))!=len(regions):raise ValueError('Duplicate region windows are not accepted.')
    return regions


def read_target_bed(path: str | Path) -> dict[str,list[tuple[int,int]]]:
    path=Path(path)
    if not path.is_file() or path.stat().st_size>8_000_000:raise ValueError('Bounded actual target BED required.')
    intervals={}
    for line in path.read_text().splitlines():
        if not line.strip() or line.startswith(('#','track','browser')):continue
        fields=line.split('\t')
        if len(fields)<3:raise ValueError('Target BED must be tab-delimited with at least three columns.')
        start,end=int(fields[1]),int(fields[2])
        if not fields[0] or not 0<=start<end:raise ValueError('Invalid target BED interval.')
        intervals.setdefault(fields[0],[]).append((start,end))
    if not intervals or sum(map(len,intervals.values()))>100_000:raise ValueError('Empty or oversized target BED rejected.')
    output={}
    for contig,values in intervals.items():
        merged=[]
        for start,end in sorted(values):
            if merged and start<=merged[-1][1]:merged[-1]=(merged[-1][0],max(end,merged[-1][1]))
            else:merged.append((start,end))
        output[contig]=merged
    return output


def extract_fragment_counts(bam_path: str | Path, bai_path: str | Path, regions: list[tuple[str,int,int]], *,
                            target_intervals=None, cancel_event=None, progress_callback=None,
                            timeout_seconds=600, max_alignment_visits=100_000_000) -> tuple[np.ndarray,dict]:
    """Accumulate source window visits, including boundary repeat visits.

    Source uses each selected window's overlap fetch then positive TLEN; it
    does not use every whole-genome fragment, require read1/proper-pair, remove
    secondary/QC-failed records, merge windows or deduplicate across windows.
    Target BED excludes each overlapping alignment (source samtools -U), not
    both mates of a fragment. Coordinates are passed as stored to pysam.
    """
    import pysam
    guard=Guard(cancel_event,timeout_seconds);guard.check()
    if not 1<=len(regions)<=500_000:raise ValueError('A bounded nonempty assembly region list is required.')
    if type(max_alignment_visits)is not int or not 1<=max_alignment_visits<=500_000_000:raise ValueError('Invalid alignment-visit resource budget.')
    histogram=np.zeros(350,dtype=np.int64)
    visits=selected=target_excluded=0
    target_index={contig:([v[0] for v in values],values) for contig,values in (target_intervals or {}).items()}
    with pysam.AlignmentFile(str(bam_path),'rb',index_filename=str(bai_path)) as bam:
        if not bam.has_index() or bam.header.to_dict().get('HD',{}).get('SO')!='coordinate':raise ValueError('Indexed coordinate-sorted BAM required.')
        has_chr=any(line.startswith('@SQ') and 'chr' in line for line in bam.text.splitlines())
        reference_lengths=dict(zip(bam.references,bam.lengths))
        for index,(name,start,end) in enumerate(regions):
            guard.check();contig=name if has_chr else name[3:]
            if not 0<=start<end or contig not in reference_lengths or end>reference_lengths[contig]:raise ValueError('Region/build and BAM reference mismatch; no contig guessing beyond author chr-prefix rule.')
            for read in bam.fetch(contig,start,end):
                visits+=1
                if visits>max_alignment_visits:raise ValueError('Alignment visits exceed declared resource budget.')
                if visits%2048==0:guard.check()
                if target_intervals is not None:
                    if contig not in target_index:
                        # Exact target naming is validated globally below; absent
                        # contigs are genuinely not targeted, never name-stripped.
                        pass
                    else:
                        starts,intervals=target_index[contig]
                        j=bisect_left(starts,read.reference_end or read.reference_start)
                        if j>0 and intervals[j-1][1]>read.reference_start:
                            target_excluded+=1;continue
                if (read.flag&(4|8|1024|2048)==0 and read.mapping_quality>=30 and read.reference_id==read.next_reference_id
                        and 51<=read.template_length<=400):
                    histogram[read.template_length-51]+=1;selected+=1
            if progress_callback and (index%500==0 or index==len(regions)-1):
                progress_callback({'stage':'fragment_extraction','completed':index+1,'total':len(regions)})
                guard.check()
        if target_intervals is not None and not set(target_intervals)<=set(bam.references):raise ValueError('Target BED contigs must exactly match BAM; no silently ignored on-target region.')
    guard.check()
    return histogram,{'alignment_visits':visits,'counted_window_visits':selected,'target_alignment_visits_excluded':target_excluded,
        'genomic_windows':len(regions),'fragment_count_is_window_visit_sum':True,'source_boundary_overlap_policy':'preserve author per-window repeated visits',
        'author_coverage_proxy':selected/10_000_000,'unique_whole_genome_coverage_claim':False,'positive_TLEN_only':True}


def validate_metadata(value: Any) -> dict:
    if not isinstance(value,dict) or set(value)!={'sig_lens','feature_mean','feature_std','TF_median','TF_std'}:raise ValueError('Exact metadata schema required.')
    indices=value['sig_lens'];mean=np.asarray(value['feature_mean']);std=np.asarray(value['feature_std'])
    if (not isinstance(indices,list) or not indices or len(set(indices))!=len(indices) or any(type(i)is not int or not 0<=i<350 for i in indices)
        or mean.shape!=(350,) or std.shape!=(350,) or not np.isfinite(mean).all() or not np.isfinite(std).all() or (std<=0).any()
        or not np.isfinite(value['TF_median']) or not np.isfinite(value['TF_std']) or value['TF_std']<=0):raise ValueError('Invalid feature normalization/selection/TF scale metadata.')
    return value


def prepare_length_features(counts: np.ndarray, metadata: dict) -> tuple[np.ndarray,dict[str,np.ndarray]]:
    metadata=validate_metadata(metadata);data=np.asarray(counts)
    if data.dtype.kind not in 'iuf' or data.ndim!=2 or data.shape[1]!=350 or not 1<=len(data)<=256 or not np.isfinite(data).all() or (data<0).any() or (data!=np.floor(data)).any():
        raise ValueError('Explicit nonnegative integer 51..400bp counts required, not normalized/global density input.')
    if (data.sum(axis=1)<=0).any():raise ValueError('Empty/no qualifying fragments cannot produce a TF estimate.')
    if (data>10**12).any():raise ValueError('Fragment counts exceed supported range.')
    density=data.astype(np.float64)+1
    density/=density.max(axis=1)[:,None]
    log_signal=np.log10(density)
    padded=np.pad(log_signal,((0,0),(16,16)),mode='edge')
    windows=np.lib.stride_tricks.sliding_window_view(padded,32,axis=1)
    mean=np.mean(windows,axis=2)[:,:-1];std=np.std(windows,axis=2)[:,:-1]
    std=np.where(std==0,1e-6,std)
    local=np.asarray((log_signal-mean)/std,dtype=np.float32)
    standardized=(local-metadata['feature_mean'])/metadata['feature_std']
    selected=standardized[:,metadata['sig_lens']]
    if not np.isfinite(selected).all():raise ValueError('Nonfinite standardized length features rejected.')
    return selected,{'pseudocount_max_density':density,'log10_density':log_signal,'local_mean':mean,'local_std':std,
                     'local_standardized_float32':local,'feature_standardized':standardized,'selected_features':selected}


class _ResidualBlock(nn.Module):
    def __init__(self,width):
        super().__init__();self.linear_layer=nn.Linear(width,width);self.bn=nn.BatchNorm1d(width)
    def forward(self,x):return x+torch.relu(self.bn(self.linear_layer(x)))


class FragleResearchNetwork(nn.Module):
    """Reviewed inference architecture, caller-owned resources remain restricted."""
    def __init__(self,signal_dimension:int):
        super().__init__();width=256
        self.embedding_layer=nn.Linear(signal_dimension,width);self.bn=nn.BatchNorm1d(width)
        self.mlp_layers=nn.ModuleList([_ResidualBlock(width) for _ in range(12)])
        self.dropout_layer=nn.Dropout(.2)
        for branch in ['reg','class']:
            for stage in [2,3]:
                setattr(self,f'embedding_layer_{stage}_{branch}',nn.Linear(width,width))
                setattr(self,f'bn_{stage}_{branch}',nn.BatchNorm1d(width))
        self.regression_layer=nn.Linear(width,1);self.classification_layer=nn.Linear(width,1)
    def forward(self,x,check=None):
        if check:check()
        x=torch.relu(self.bn(self.embedding_layer(x)))
        for block in self.mlp_layers:
            if check:check()
            x=block(x)
        x=self.dropout_layer(x)
        outputs=[]
        for branch,last in [('reg',self.regression_layer),('class',self.classification_layer)]:
            y=x
            for stage in [2,3]:
                y=torch.relu(getattr(self,f'bn_{stage}_{branch}')(getattr(self,f'embedding_layer_{stage}_{branch}')(y)))
            outputs.append(last(y).reshape(-1))
        return tuple(outputs)


def load_research_network(path: str | Path,signal_dimension:int) -> FragleResearchNetwork:
    arrays=read_original_state(path)
    with torch.random.fork_rng(devices=[]):model=FragleResearchNetwork(signal_dimension)
    expected=model.state_dict()
    if set(expected)!=set(arrays) or any(tuple(expected[k].shape)!=arrays[k].shape or expected[k].numpy().dtype!=arrays[k].dtype for k in expected):
        raise ValueError('Exact original parameter names, shape and dtype required.')
    model.load_state_dict({name:torch.from_numpy(value) for name,value in arrays.items()},strict=True)
    model.eval();return model


def selector_predict(selector: Descriptor, points: np.ndarray) -> tuple[np.ndarray,np.ndarray]:
    """Independent binary RBF SVC arithmetic, never construct serialized SVC."""
    if not isinstance(selector,Descriptor) or selector.kind!='svc':raise ValueError('Reviewed inert SVC description required.')
    state=selector.state;values=np.asarray(points,dtype=np.float64)
    support=np.asarray(state.get('support_vectors_'));dual=np.asarray(state.get('dual_coef_'));intercept=np.asarray(state.get('intercept_'))
    if (state.get('kernel')!='rbf' or state.get('_sparse') is not False or state.get('n_features_in_')!=2 or state.get('fit_status_')!=0
        or not np.array_equal(state.get('classes_'),[0,1]) or support.ndim!=2 or support.shape[1]!=2 or len(support)>5000
        or dual.shape!=(1,len(support)) or intercept.shape!=(1,) or values.ndim!=2 or values.shape[1]!=2
        or len(values)>256 or not all(np.isfinite(x).all() for x in [support,dual,intercept,values])
        or not np.isfinite(state.get('_gamma',np.nan)) or state['_gamma']<=0):raise ValueError('Unsupported/nonfinite selector state or input.')
    distances=np.sum((values[:,None,:]-support[None,:,:])**2,axis=2)
    margin=np.exp(-state['_gamma']*distances)@dual[0]+intercept[0]
    # Public sklearn binary margin has opposite sign to libsvm's first-class
    # margin; native zero chooses its second class (1).
    return np.where(margin>=0,1,0),margin


def infer_original_resources(counts: np.ndarray,metadata:dict,ht_model:FragleResearchNetwork,lt_model:FragleResearchNetwork,
                             selector:Descriptor,*,cancel_event=None,timeout_seconds=600,ood_max_abs_z=None) -> tuple[pd.DataFrame,dict]:
    guard=Guard(cancel_event,timeout_seconds);guard.check()
    features,stages=prepare_length_features(counts,metadata)
    ht_model.eval();lt_model.eval();ht=[];lt=[]
    with torch.inference_mode():
        for row in features:
            guard.check();tensor=torch.as_tensor(np.asarray(row,dtype=np.float32)[None,:],device='cpu')
            ht.append(float(ht_model(tensor,guard.check)[0].item())*metadata['TF_std']+metadata['TF_median'])
            lt.append(float(lt_model(tensor,guard.check)[0].item()))
    points=np.column_stack([lt,ht]);chosen,margin=selector_predict(selector,points)
    selected=np.where(chosen==1,ht,lt);totals=np.asarray(counts,dtype=np.float64).sum(axis=1)
    maxima=np.max(np.abs(features),axis=1)
    rows=[]
    for i,value in enumerate(selected):
        status='research_estimate_uncalibrated'
        if totals[i]<250_000:status='insufficient_coverage'
        elif not 0<=value<=1:status='out_of_fraction_range'
        elif ood_max_abs_z is not None and maxima[i]>ood_max_abs_z:status='OOD_screen_failed'
        rows.append({'raw_LT':lt[i],'raw_HT':ht[i],'selector_class':int(chosen[i]),'selector_margin':float(margin[i]),
            'raw_selected_for_internal_conformity':float(value),'tumor_fraction_estimate':float(value) if status=='research_estimate_uncalibrated' else None,
            'status':status,'counted_window_visits':int(totals[i]),'author_coverage_proxy':float(totals[i]/10_000_000),
            'max_abs_standardized_feature':float(maxima[i]),'uncertainty_interval':None,'clinical_calibration_available':False})
    guard.check()
    return pd.DataFrame(rows),{'feature_stages':stages,'coverage_threshold_source':'author proxy count/1e7 < .025 warning; project suppresses TF point below threshold',
        'low_coverage_behavior_deviation':'author emits score despite warning; project only retains raw number for explicit internal conformity',
        'OOD_screen_threshold':ood_max_abs_z,'OOD_screen_scope':'optional caller-declared heuristic, not author-validated calibration or sensitivity',
        'training_label_provenance':'not supplied by original resource bundle','MRD_LoD_claim':False}


class IndependentLengthRegressor(nn.Module):
    """Project-owned compact regressor, not the Fragle HT/LT/selector weights."""
    def __init__(self,dimension:int,width:int=64):
        super().__init__()
        self.layers=nn.Sequential(nn.Linear(dimension,width),nn.ReLU(),nn.Linear(width,width),nn.ReLU(),nn.Linear(width,1),nn.Sigmoid())
    def forward(self,x):return self.layers(x).reshape(-1)


def fit_independent_length_regressor(counts:np.ndarray,sample_ids:list[str],subject_ids:list[str],
                                     label_csv:str|Path,label_sha256:str,*,reference_method:str,
                                     label_provenance:str,genome_build:str,regions_sha256:str,
                                     feature_generation_provenance:str,training_ids:list[str],validation_ids:list[str],
                                     feature_indices:list[int]|None=None,epochs:int=100,width:int=64,
                                     learning_rate:float=.001,seed:int=123,cancel_event=None,
                                     progress_callback=None,timeout_seconds:float=600) -> dict:
    """Fit distinct own weights only with explicit independent TF reference.

    Labels are file-hash verified and identity-matched, never inferred from the
    original model's scores. Subject-disjoint split and training-only feature
    statistics are mandatory. This simple independently specified architecture
    deliberately makes no original Fragle training/performance conformity claim.
    """
    guard=Guard(cancel_event,timeout_seconds);guard.check();path=Path(label_csv)
    region_key='hg38_regions' if genome_build=='hg38' else 'hg19_regions'
    if genome_build not in {'hg19','GRCh37','hg38'} or regions_sha256!=ORIGINAL_HASHES[region_key]:
        raise ValueError('Training requires the declared reviewed assembly region contract, not an arbitrary global histogram.')
    if not isinstance(feature_generation_provenance,str) or not feature_generation_provenance.strip() or len(feature_generation_provenance)>2000:
        raise ValueError('Training requires traceable region/read-filter/length-generation provenance.')
    if reference_method not in {'physical_dilution','orthogonal_validated_reference'}:
        raise ValueError('Independent physical dilution or orthogonal TF reference required; model predictions are not truth.')
    if not isinstance(label_provenance,str) or not label_provenance.strip() or len(label_provenance)>2000:
        raise ValueError('Explicit reference assay, units and limitations are required.')
    if not path.is_file() or not 0<path.stat().st_size<=1_000_000 or _hash(path,guard.check)!=label_sha256:
        raise ValueError('Independent reference label file/hash failed validation.')
    n=len(sample_ids)
    if (not 10<=n<=256 or len(subject_ids)!=n or len(set(sample_ids))!=n or len(set(training_ids))!=len(training_ids)
        or len(set(validation_ids))!=len(validation_ids) or len(training_ids)<8 or len(validation_ids)<2
        or set(training_ids)&set(validation_ids) or set(training_ids)|set(validation_ids)!=set(sample_ids)):
        raise ValueError('Explicit complete, nonoverlapping train/validation split of at least8/2 samples is required.')
    if any(not isinstance(value,str) or not value.strip() for value in sample_ids+subject_ids):raise ValueError('Sample/subject identity cannot be missing.')
    index={value:i for i,value in enumerate(sample_ids)}
    train=np.array([index[value] for value in training_ids]);valid=np.array([index[value] for value in validation_ids])
    if set(np.asarray(subject_ids)[train])&set(np.asarray(subject_ids)[valid]):raise ValueError('Subject leakage between training and validation is rejected.')
    if type(epochs)is not int or not 1<=epochs<=500 or type(width)is not int or not 8<=width<=128 or not np.isfinite(learning_rate) or not 1e-6<=learning_rate<=.1:
        raise ValueError('Independent model epoch/width/learning-rate resource bounds exceeded.')
    if type(seed)is not int or not 0<=seed<2**31:raise ValueError('Explicit nonnegative random seed required.')
    reference=pd.read_csv(path,dtype={'sample_id':str,'subject_id':str})
    if list(reference.columns) not in [['sample_id','subject_id','tumor_fraction'],['sample_id','subject_id','tumor_fraction','reference_standard_error']]:
        raise ValueError('Independent labels require exact sample/subject/TF schema, optional measured reference standard error.')
    if reference.sample_id.duplicated().any() or set(reference.sample_id)!=set(sample_ids):raise ValueError('Reference label identities must match exactly.')
    reference=reference.set_index('sample_id').loc[sample_ids]
    if reference.subject_id.to_list()!=subject_ids:raise ValueError('Reference biological subjects differ from feature declarations.')
    labels=reference.tumor_fraction.to_numpy(float)
    if not np.isfinite(labels).all() or ((labels<0)|(labels>1)).any():raise ValueError('TF reference uses finite fractions0..1, not percentages or model scores.')
    if 'reference_standard_error' in reference:
        errors=reference.reference_standard_error.to_numpy(float)
        if not np.isfinite(errors).all() or (errors<0).any():raise ValueError('Measured reference errors must be finite and nonnegative.')
    if np.ptp(labels[train])<=0:raise ValueError('Training labels have no range; this model cannot learn TF association.')
    indices=list(range(350)) if feature_indices is None else feature_indices
    neutral={'sig_lens':indices,'feature_mean':np.zeros(350),'feature_std':np.ones(350),'TF_median':0.,'TF_std':1.}
    local,stages=prepare_length_features(counts,neutral)
    full_local=stages['local_standardized_float32']
    mean=full_local[train].mean(axis=0,dtype=np.float64);std=full_local[train].std(axis=0,dtype=np.float64)
    constants=std==0;std[constants]=1.
    metadata={**neutral,'feature_mean':mean,'feature_std':std}
    features,_=prepare_length_features(counts,metadata)
    tensor=torch.tensor(features[train],dtype=torch.float32);target=torch.tensor(labels[train],dtype=torch.float32)
    losses=[]
    # Preserve caller RNG state; no global seed/model-resource modification.
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(seed);model=IndependentLengthRegressor(len(indices),width)
        optimizer=torch.optim.Adam(model.parameters(),lr=learning_rate)
        for epoch in range(epochs):
            guard.check();optimizer.zero_grad(set_to_none=True)
            prediction=model(tensor);loss=nn.functional.mse_loss(prediction,target)
            if not torch.isfinite(loss):raise ValueError('Independent training became nonfinite; no completed model.')
            loss.backward();optimizer.step();losses.append(float(loss.detach()))
            if progress_callback:progress_callback({'stage':'independent_training','completed':epoch+1,'total':epochs})
            guard.check()
    model.eval()
    with torch.inference_mode():pred=model(torch.tensor(features[valid],dtype=torch.float32)).numpy()
    truth=labels[valid];residual=pred-truth
    slope=intercept=None
    if np.ptp(truth)>0:
        slope,intercept=np.linalg.lstsq(np.column_stack([truth,np.ones(len(truth))]),pred,rcond=None)[0].tolist()
    metrics={'MAE':float(np.mean(np.abs(residual))),'bias':float(residual.mean()),'RMSE':float(np.sqrt(np.mean(residual**2))),
             'calibration_slope':slope,'calibration_intercept':intercept,
             'calibration_scope':'descriptive held-out samples only; no fitted recalibration, clinical threshold or confidence bound'}
    if _hash(path,guard.check)!=label_sha256:raise ValueError('Independent label file changed during fitting.')
    guard.check()
    return {'model':model,'metadata':metadata,'state':{k:v.detach().numpy().copy() for k,v in model.state_dict().items()},
        'validation_predictions':pd.DataFrame({'sample_id':validation_ids,'reference_TF':truth,'predicted_TF':pred}),
        'diagnostics':{'resource_kind':'project_independent_trained_length_regressor','original_Fragle_weights_used':False,
            'architecture':'compact2hidden sigmoid MLP, explicitly independent; not Fragle HT/LT/select reproduction',
            'reference_method':reference_method,'label_provenance':label_provenance,'label_sha256':label_sha256,
            'genome_build':genome_build,'regions_sha256':regions_sha256,'feature_generation_provenance':feature_generation_provenance,
            'feature_provenance_scope':'caller-declared input contract; this training function does not re-extract BAMs',
            'training_ids':training_ids,'validation_ids':validation_ids,'subject_disjoint':True,'normalization_fitted_on':'training_only',
            'training_label_range':[float(labels[train].min()),float(labels[train].max())],
            'reference_uncertainty_supplied':'reference_standard_error' in reference,
            'reference_uncertainty_propagated':False,'validation_metrics':metrics,'losses':losses,'constant_training_features':np.flatnonzero(constants).tolist(),
            'feature_indices':indices,'epochs':epochs,'width':width,'learning_rate':learning_rate,'seed':seed,
            'external_performance_validation':False,'clinical_calibration':False,'MRD_LoD_claim':False}}


def predict_independent_length_regressor(fitted:dict,counts:np.ndarray,*,sample_ids:list[str],cancel_event=None,timeout_seconds=600) -> pd.DataFrame:
    """Research inference for own trained model; suppress coverage/range failures."""
    guard=Guard(cancel_event,timeout_seconds);guard.check()
    if fitted.get('diagnostics',{}).get('resource_kind')!='project_independent_trained_length_regressor' or not isinstance(fitted.get('model'),IndependentLengthRegressor):
        raise ValueError('A distinct project-trained model and its training provenance are required.')
    features,_=prepare_length_features(counts,fitted['metadata'])
    if len(sample_ids)!=len(features) or len(set(sample_ids))!=len(sample_ids):raise ValueError('Unique matching sample identities required.')
    model=fitted['model'];model.eval()
    with torch.inference_mode():raw=model(torch.tensor(features,dtype=torch.float32)).numpy()
    low,high=fitted['diagnostics']['training_label_range'];totals=np.asarray(counts).sum(1)
    rows=[]
    for i,value in enumerate(raw):
        guard.check();status='independent_research_estimate_uncalibrated'
        if totals[i]<250000:status='insufficient_coverage'
        elif not np.isfinite(value) or value<low or value>high:status='outside_training_label_range'
        rows.append({'sample_id':sample_ids[i],'raw_prediction':float(value),'tumor_fraction_estimate':float(value) if status=='independent_research_estimate_uncalibrated' else None,
            'status':status,'resource_kind':'project_independent_trained_length_regressor','clinical_calibration_available':False,'uncertainty_interval':None})
    return pd.DataFrame(rows)


def run_fragment_length_tumor_fraction(manifest_path: str | Path,output_dir: str | Path,*,cancel_event=None,progress_callback=None) -> dict:
    manifest_source=Path(manifest_path)
    if not manifest_source.is_file() or manifest_source.stat().st_size>2_000_000:raise ValueError('Bounded regular method JSON required.')
    manifest_digest=_hash(manifest_source)
    spec,files=read_manifest(manifest_source);guard=Guard(cancel_event,spec.limits.timeout_seconds);guard.check()
    if _hash(manifest_source,guard.check)!=manifest_digest:raise ValueError('Manifest changed while parsing.')
    output=Path(output_dir).absolute()
    if output.exists() or output.is_symlink():raise FileExistsError('New output directory required; existing/empty/symlink targets are never replaced.')
    if any(path.is_relative_to(output) for path in files.values()):raise ValueError('Output must not contain its own source resources.')
    output.parent.mkdir(parents=True,exist_ok=True)
    staging=output.parent/('.'+output.name+'.staging-'+uuid4().hex);staging.mkdir(mode=0o700)
    try:
        entries={name:getattr(spec,name) for name in ['metadata','ht_weights','lt_weights','selector','regions']}
        if spec.target_bed:entries['target_bed']=spec.target_bed
        for sample in spec.samples:
            if sample.bam:entries['bam:'+sample.sample_id]=sample.bam;entries['bai:'+sample.sample_id]=sample.bai
        for name,path in files.items():
            if _hash(path,guard.check)!=entries[name].sha256:raise ValueError('Scientific source/resource SHA256 differs from manifest.')
        regions=read_regions(files['regions']);targets=read_target_bed(files['target_bed']) if spec.target_bed else None
        metadata=validate_metadata(read_inert(files['metadata'].read_bytes()))
        selector=read_inert(files['selector'].read_bytes(),allow_joblib=True)
        ht=load_research_network(files['ht_weights'],len(metadata['sig_lens']));lt=load_research_network(files['lt_weights'],len(metadata['sig_lens']))
        histograms=[];qc=[]
        for i,sample in enumerate(spec.samples):
            guard.check()
            if spec.mode=='histogram':
                counts=np.asarray(sample.counts,dtype=np.int64);info={'feature_contract':'caller declaration; BAM reconstruction unavailable'}
            else:
                counts,info=extract_fragment_counts(files['bam:'+sample.sample_id],files['bai:'+sample.sample_id],regions,target_intervals=targets,
                    cancel_event=cancel_event,progress_callback=progress_callback,timeout_seconds=max(.001,guard.deadline-time.monotonic()),
                    max_alignment_visits=spec.limits.max_alignment_visits)
            histograms.append(counts);qc.append({'sample_id':sample.sample_id,'display_label':f'Run {i+1}',**info})
            if progress_callback:progress_callback({'stage':'samples','completed':i+1,'total':len(spec.samples)})
            guard.check()
        counts=np.stack(histograms)
        predictions,inference=infer_original_resources(counts,metadata,ht,lt,selector,cancel_event=cancel_event,
            timeout_seconds=max(.001,guard.deadline-time.monotonic()),ood_max_abs_z=spec.ood_max_abs_standardized_feature)
        predictions.insert(0,'sample_id',[s.sample_id for s in spec.samples])
        predictions.to_csv(staging/'predictions.csv',index=False)
        pd.DataFrame(counts,index=predictions.sample_id,columns=LENGTHS).rename_axis('sample_id').to_csv(staging/'fragment_counts.csv')
        pd.DataFrame(inference['feature_stages']['selected_features'],index=predictions.sample_id,columns=[f'length_{51+i}' for i in metadata['sig_lens']]).rename_axis('sample_id').to_csv(staging/'selected_features.csv')
        from liquidbiopsy_agent.visualization.figure_export import save_figure
        from liquidbiopsy_agent.visualization.figure_style import PRIMARY, group_styles, plot_context, style_axes
        with plot_context():
            import matplotlib
            matplotlib.use('Agg')
            import matplotlib.pyplot as plt
            fig,axes=plt.subplots(1,2,figsize=(10,3.8),layout='constrained')
            styles=group_styles([entry['display_label'] for entry in qc[:min(6,len(counts))]])
            for i in range(min(6,len(counts))):
                label=qc[i]['display_label'];style=styles[label]
                axes[0].plot(LENGTHS,counts[i]/counts[i].sum(),linewidth=1,label=label,
                             color=style['color'],linestyle=style['linestyle'])
            axes[0].set(xlabel='Fragment length (bp)',ylabel='Fraction of counted window visits',title='Region-filtered length QC')
            axes[0].legend(fontsize=11)
            plot_count=min(24,len(counts));labels=[entry['display_label'] for entry in qc[:plot_count]]
            axes[1].barh(labels,counts[:plot_count].sum(axis=1),color=PRIMARY)
            axes[1].axvline(250000,color='#D55E00',linewidth=1,linestyle='--',label='Author warning proxy threshold')
            axes[1].set(xlabel='Counted window visits (not independent subjects)',title='Coverage proxy QC')
            axes[1].legend(fontsize=9.5)
            style_axes(axes[0], grid="y");style_axes(axes[1], grid="x")
            save_figure(fig, staging/'fragment_length_qc.png',dpi=150);plt.close(fig)
        summary={'method_id':METHOD_ID,'implementation_version':IMPLEMENTATION_VERSION,'fixed_source_commit':FRAGLE_COMMIT,
            'execution_state':'research_complete' if predictions.tumor_fraction_estimate.notna().all() else 'research_QC_limited',
            'resource_kind':spec.resource_kind,'rights_scope':spec.rights_scope,'resource_license':spec.resource_license,'samples':len(spec.samples),
            'mode':spec.mode,'genome_build':spec.genome_build,'feature_dimensions':len(metadata['sig_lens']),
            'point_estimates_available':int(predictions.tumor_fraction_estimate.notna().sum()),'statuses':predictions.status.value_counts().to_dict(),
            'clinical_calibration_available':False,'uncertainty_available':False,'MRD_LoD_claim':False,'independent_TF_reference_available':False,
            'qc':qc,'inference':{k:v for k,v in inference.items() if k!='feature_stages'},
            'QC_plot_sampling':{'length_curves_first_samples':min(6,len(counts)),'coverage_bars_first_samples':plot_count,'sampling_rule':'declared input order, no outcome selection; complete source/label lookup in qc and full tables'},
            'limits':spec.limits.model_dump(),'hard_OS_memory_limit':False,'R_TF_or_old_runtime_used':False}
        (staging/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n')
        provenance={'resource_sha256':{name:entry.sha256 for name,entry in entries.items()},'manifest_sha256':manifest_digest,
            'implementation_sha256':_hash(Path(__file__),guard.check),
            'inert_loader_sha256':_hash(Path(__file__).with_name('fragle_safe_loader.py'),guard.check),
            'runtime_versions':{'numpy':np.__version__,'pandas':pd.__version__,'torch':torch.__version__},
            'sample_declarations':[sample.model_dump(exclude={'counts'}) for sample in spec.samples],
            'safe_serialization_reader':'bounded inert descriptors; no pickle/joblib/torch.load, constructor or source resource modification',
            'normalization':'pseudocount1/max/log10, edge32 localz float32, fixed feature mean/std and sig_lens',
            'read_selection':'author MAPQ>=30 flags4/8/1024/2048 excluded, same mate contig, positive TLEN51..400',
            'target_mode':'per-alignment BED span exclusion equivalent to source samtools -U; no forced whole-pair deletion',
            'no_resource_bundling':True,'source_hashes_unchanged':True}
        for name,path in files.items():
            if _hash(path,guard.check)!=entries[name].sha256:raise ValueError('Source file changed during research operation.')
        if _hash(manifest_source,guard.check)!=manifest_digest:raise ValueError('Manifest changed during research operation.')
        (staging/'provenance.json').write_text(json.dumps(provenance,indent=2,allow_nan=False)+'\n')
        report=['# Fragle original-resource research conformity','',
            'The caller provided restricted CC-BY-NC-SA research resources. No resource is bundled or enabled for default commercial use.',
            'The point estimate is an uncalibrated research prediction, not an independent TF reference, MRD LoD, clinical assay, or uncertainty interval.',
            'Below the author coverage proxy threshold, the project suppresses the TF point. Raw source scores remain only in the explicitly authorized internal conformity table.','',
            '| Sample | Status | Counted window visits | TF point |','| --- | --- | ---: | ---: |']
        for row in predictions.to_dict('records'):
            point='Unavailable' if pd.isna(row['tumor_fraction_estimate']) else f"{row['tumor_fraction_estimate']:.4g}"
            report.append(f"| {row['sample_id']} | {row['status']} | {row['counted_window_visits']} | {point} |")
        (staging/'report.md').write_text('\n'.join(report)+'\n')
        artifact_hashes={p.name:_hash(p,guard.check) for p in staging.iterdir() if p.is_file() and not p.name.startswith('.')}
        (staging/'.complete.json').write_text(json.dumps({'method_id':METHOD_ID,'artifact_sha256':artifact_hashes},indent=2)+'\n')
        guard.check();publish_new_directory(staging,output,guard.check)
        return {**summary,'output_dir':str(output),'artifacts':sorted(artifact_hashes)}
    finally:
        if staging.exists():remove_generated_tree(staging)

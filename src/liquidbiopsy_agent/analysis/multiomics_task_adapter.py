"""Bounded owned task wrapper for separate MOFA and DIABLO research routes.

Pairing, assay QC and batch review are explicit declarations, never inferred
from row order or numeric labels. Nothing here grants execution authorization.
"""
from __future__ import annotations
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version, PackageNotFoundError
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import time
from typing import Annotated, Any, Literal
from uuid import uuid4
import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

MAX_BYTES = 50 * 1024**2
MAX_CELLS = 500_000
KeepCounts = Annotated[tuple[int, ...], Field(strict=False)]
LEGACY_PROFILE = "legacy_numpy_positive_svd_v1"
SOURCE_PROFILE = "mixomics_6_32_spectra_0_16_k1_no_restart_v1"
DIABLO_NUMERICAL_REVISION = "diablo_source_initializer_1"
VIEW_ORDER_REVISION = "explicit_view_order_1"
HELDOUT_MOFA_REVISION = "frozen_gaussian_heldout_1"
WEIGHTED_DIABLO_REVISION = "training_correlation_vote_1"


class ViewDeclaration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    file: str = Field(min_length=1, max_length=240)
    assay: str = Field(min_length=1, max_length=100)
    material: Literal["cfDNA", "cfRNA", "proteins", "small_molecules"]
    scale: Literal["transformed", "positive_linear", "nonnegative_linear"]
    transform: Literal["identity", "log2", "log1p"]
    qc_passed: bool = False
    batch_reviewed: bool = Field(default=False, description="True only when batch information or its absence was explicitly reviewed. Record unresolved confounding in review_provenance.")
    review_provenance: str = Field(min_length=1, max_length=400)
    metadata_features: tuple[str, ...] = Field(default=(), max_length=100, strict=False)


class TuningCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    design: list[list[float]]
    keep_x: dict[str, KeepCounts]


class MultiomicsManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: Literal[1] = 1
    method_id: Literal["multiomics_factor_model", "multiomics_supervised_integration"]
    specimen_type: Literal["plasma", "serum"]
    representation: Literal["paired_assay_feature_matrices"] = "paired_assay_feature_matrices"
    views: dict[str, ViewDeclaration] = Field(min_length=2, max_length=4)
    view_order: list[str] | None = Field(default=None, min_length=2, max_length=4,
        description="Explicit molecular block order, each views key exactly once. DIABLO design and tuning design rows/columns use this order; JSON object-key order is not a scientific declaration. Omission is retained only for legacy manifests, whose stored object order is preserved.")
    pairing: str = Field(min_length=1, max_length=240)
    labels: str | None = Field(default=None, max_length=240)
    input_sha256: dict[str, str] = Field(default_factory=dict, max_length=6)
    source_kind: Literal["observed_assay", "synthetic_fixture"]
    components: int = Field(default=2, ge=1, le=10)
    seed: int = Field(default=1, ge=0, le=2**32-1)
    max_iterations: int = Field(default=500, ge=10, le=2000)
    max_seconds: float = Field(default=300, gt=0, le=600)
    scale_features: bool | None = None
    scale_views: bool | None = None
    design: list[list[float]] | None = None
    keep_x: dict[str, KeepCounts] | None = None
    tuning_candidates: tuple[TuningCandidate, ...] = Field(default=(), max_length=8, strict=False)
    cv_folds: int | None = Field(default=None, ge=2, le=5)
    initialization_profile: Literal["legacy_numpy_positive_svd_v1", "mixomics_6_32_spectra_0_16_k1_no_restart_v1"] | None = None
    convergence_tolerance: float | None = Field(default=None, gt=0, lt=1)
    infer_heldout_factors: bool = Field(default=False,
        description="MOFA only: freeze the converged Gaussian training posterior and its preprocessing, then infer factors for explicitly held-out subjects without fitting them or updating the model.")
    prediction_vote: Literal["majority", "training_correlation_weighted"] = Field(default="majority",
        description="DIABLO only: preserve majority voting by default, or explicitly use weights derived solely from training component correlations. These research votes are not probabilities.")

    @model_validator(mode="after")
    def branch(self):
        import re
        if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", name) or name in {"pairing", "labels"} for name in self.views):
            raise ValueError("View IDs require distinct safe named molecular assays, not resource/metadata names.")
        if self.view_order is not None and (len(self.view_order) != len(self.views)
                or len(set(self.view_order)) != len(self.view_order) or set(self.view_order) != set(self.views)):
            raise ValueError("view_order must name every declared molecular view exactly once.")
        if not np.isfinite(self.max_seconds):
            raise ValueError("A finite CPU time budget is required.")
        if self.convergence_tolerance is not None and not np.isfinite(self.convergence_tolerance):
            raise ValueError("A finite DIABLO convergence tolerance is required.")
        if any(not v.qc_passed or not v.batch_reviewed for v in self.views.values()):
            raise PydanticCustomError("multiomics_review_required",
                "Every view requires explicit completed assay QC and batch review with provenance; unknown status blocks integration.")
        if self.method_id == "multiomics_factor_model":
            if self.prediction_vote != "majority":
                raise ValueError("MOFA does not accept DIABLO prediction voting rules.")
            if self.labels or self.design is not None or self.keep_x is not None or self.scale_features is not None or self.tuning_candidates or self.cv_folds or self.initialization_profile is not None or self.convergence_tolerance is not None:
                raise ValueError("MOFA discovery does not accept labels, DIABLO design or keepX.")
        else:
            if self.infer_heldout_factors:
                raise ValueError("Frozen Gaussian factor inference is a MOFA branch, not DIABLO prediction.")
            if self.scale_views is not None:
                raise ValueError("DIABLO uses explicit training feature scaling, not MOFA view scaling.")
            if not self.labels or self.design is None or self.keep_x is None or set(self.keep_x) != set(self.views):
                raise ValueError("DIABLO requires explicit labels, ordered view design and keepX for every view.")
            if any(len(v) != self.components or any(type(k) is not int or k < 1 for k in v) for v in self.keep_x.values()):
                raise ValueError("keepX needs one positive integer count per view per component.")
            a = np.asarray(self.design, dtype=float)
            if a.shape != (len(self.views),len(self.views)) or not np.isfinite(a).all() or (a<0).any() or (a>1).any() or not np.allclose(a,a.T) or np.diag(a).any():
                raise ValueError("Design must be a symmetric [0,1] view matrix with zero diagonal, ordered by view_order (stored view order for legacy manifests).")
            if bool(self.tuning_candidates) != (self.cv_folds is not None):
                raise ValueError("Explicit training-only tuning candidates and patient CV folds must be supplied together.")
            for candidate in self.tuning_candidates:
                b = np.asarray(candidate.design, dtype=float)
                if b.shape != a.shape or not np.isfinite(b).all() or (b<0).any() or (b>1).any() or not np.allclose(b,b.T) or np.diag(b).any():
                    raise ValueError("Every tuning design requires the same symmetric ordered view matrix contract.")
                if set(candidate.keep_x) != set(self.views) or any(len(values) != self.components or any(type(k) is not int or k < 1 for k in values) for values in candidate.keep_x.values()):
                    raise ValueError("Every tuning keepX needs a positive count per declared view and component.")
        expected = set(self.views) | {"pairing"} | ({"labels"} if self.labels else set())
        if self.input_sha256 and set(self.input_sha256) != expected:
            raise ValueError("Expected input hashes must cover all view, pairing and label resources.")
        if any(not re.fullmatch(r"[a-f0-9]{64}", h) for h in self.input_sha256.values()):
            raise ValueError("Expected hashes must be lowercase SHA256.")
        return self


class MultiomicsConfiguration(MultiomicsManifest):
    """New model-facing configurations must make block order unambiguous."""
    view_order: list[str] = Field(min_length=2, max_length=4,
        description="Required explicit molecular block order: every views key exactly once. Preserve the requested order, independently of JSON object-key order. DIABLO design and every tuning design matrix use these ordered rows/columns; sequential block updates can change the solution when order changes. Never select an order to improve held-out accuracy.")


def _view_order(spec: MultiomicsManifest):
    return spec.view_order if spec.view_order is not None else list(spec.views)


def _numerical_identity(spec: MultiomicsManifest):
    """Preserve old MOFA/unchanged legacy identities; bind every new numeric path."""
    values = spec.model_dump(mode='json')
    values.pop('initialization_profile')
    values.pop('convergence_tolerance')
    values.pop('view_order')
    values.pop('infer_heldout_factors')
    values.pop('prediction_vote')
    revision = 1
    if spec.method_id == 'multiomics_supervised_integration':
        profile = spec.initialization_profile or LEGACY_PROFILE
        tolerance = 1e-6 if spec.convergence_tolerance is None else spec.convergence_tolerance
        if profile != LEGACY_PROFILE or tolerance != 1e-6:
            values.update(initialization_profile=profile, convergence_tolerance=tolerance)
            revision = DIABLO_NUMERICAL_REVISION
    if spec.view_order is not None:
        values['view_order'] = list(spec.view_order)
        revision = VIEW_ORDER_REVISION if revision == 1 else str(revision) + '+' + VIEW_ORDER_REVISION
    if spec.infer_heldout_factors:
        values['infer_heldout_factors'] = True
        revision = HELDOUT_MOFA_REVISION if revision == 1 else str(revision) + '+' + HELDOUT_MOFA_REVISION
    if spec.prediction_vote != 'majority':
        values['prediction_vote'] = spec.prediction_vote
        revision = WEIGHTED_DIABLO_REVISION if revision == 1 else str(revision) + '+' + WEIGHTED_DIABLO_REVISION
    return values, revision


def _cancel(event):
    if event is not None and event.is_set():
        raise InterruptedError("Multi-omics task cancelled; no completed result was published.")


def _hash(path: Path, event=None):
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024**2),b''):
            _cancel(event);digest.update(block)
    return digest.hexdigest()


def _resources(root: Path, spec: MultiomicsManifest):
    names={k:v.file for k,v in spec.views.items()};names['pairing']=spec.pairing
    if spec.labels:names['labels']=spec.labels
    paths={};total=0
    for key,name in names.items():
        value=Path(name)
        if value.is_absolute() or '..' in value.parts or ':' in name or '\\' in name:
            raise ValueError("Multi-omics inputs must be relative within the attached source.")
        path=(root/value).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in {'.csv','.tsv'}:
            raise ValueError("Multi-omics inputs must be existing CSV/TSV tables inside the source.")
        total+=path.stat().st_size
        if path.stat().st_size<=0 or total>MAX_BYTES:raise ValueError("Inputs exceed the aggregate 50 MiB budget or are empty.")
        paths[key]=path
    if len(set(paths.values()))!=len(paths):raise ValueError("Different molecular, pairing and label roles cannot alias one input file.")
    return paths


def read_multiomics_manifest(path: str|Path, *, cancel_event=None):
    path=Path(path).resolve()
    if not 0<path.stat().st_size<=64000:raise ValueError("Multi-omics contract must be at most 64 KB.")
    spec=MultiomicsManifest.model_validate_json(path.read_text(encoding='utf-8'))
    resources=_resources(path.parent,spec)
    hashes={k:_hash(p,cancel_event) for k,p in resources.items()}
    if spec.input_sha256 and hashes!=spec.input_sha256:raise ValueError("Multi-omics resources differ from their expected SHA256.")
    return spec,resources,hashes


def _reviewed_frozen_mofa(source: Path, declaration: str, cancel_event=None):
    """Read a selected local declaration without sending its private values to the planner."""
    from .ddpcr_task_adapter import MAX_MANIFEST_BYTES, _role_inputs, _safe_path

    if declaration != "input.method.json" or not source.is_dir():
        raise ValueError("Select input.method.json from the attached MOFA source folder.")
    root = _safe_path(source)
    declarations, _ = _role_inputs(root, {"manifest": (declaration, None, MAX_MANIFEST_BYTES, {".json"})}, MAX_MANIFEST_BYTES)
    with declarations["manifest"].open("rb") as stream:
        payload = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(payload) > MAX_MANIFEST_BYTES:
        raise ValueError("The local MOFA declaration exceeds its metadata budget.")
    try:
        spec = MultiomicsConfiguration.model_validate_json(payload)
    except ValueError:
        raise ValueError("Invalid local MOFA declaration. Check the declared view order, assay QC and batch review, transforms, and resource roles.") from None
    if spec.method_id != "multiomics_factor_model" or not spec.infer_heldout_factors:
        raise ValueError("The selected declaration must specify MOFA with frozen held-out inference. Use an explicit reviewed configuration for another mode.")
    names = {key: view.file for key, view in spec.views.items()}
    names["pairing"] = spec.pairing
    resources, _ = _role_inputs(root, {key: (name, None, MAX_BYTES, {".csv", ".tsv"}) for key, name in names.items()}, MAX_BYTES)
    _cancel(cancel_event)
    try:
        _load(resources, spec)
    except ValueError:
        raise ValueError("The declared molecular matrices and pairing table did not pass local preflight. Check sample mappings and explicit training and held-out roles.") from None
    return spec, resources


def stage_multiomics_contract(source: str|Path,workspace: str|Path,spec:MultiomicsManifest|str,*,cancel_event=None):
    if isinstance(spec, str):
        spec, paths = _reviewed_frozen_mofa(Path(source), spec, cancel_event)
    else:
        source = Path(source).resolve()
        if source.is_file():
            source = source.parent
        paths = _resources(source, spec)
    workspace = Path(workspace).resolve()
    hashes = {key: _hash(path, cancel_event) for key, path in paths.items()}
    if spec.input_sha256 and hashes!=spec.input_sha256:raise ValueError("Expected multi-omics hashes do not match source resources.")
    workspace.mkdir(parents=True,exist_ok=True)
    if shutil.disk_usage(workspace).free<sum(p.stat().st_size for p in paths.values())+100*1024**2:
        raise ValueError("Insufficient free space for the owned multi-omics snapshot.")
    root=workspace/'method_inputs'/uuid4().hex;root.mkdir(parents=True)
    try:
        copied={}
        for key,path in paths.items():
            target=root/(key+path.suffix)
            with path.open('rb') as src,target.open('xb') as dst:
                for block in iter(lambda:src.read(1024**2),b''):
                    _cancel(cancel_event);dst.write(block)
            if _hash(target,cancel_event)!=hashes[key]:raise ValueError("An input changed during snapshot creation.")
            copied[key]=target.name
        values=spec.model_dump();values['input_sha256']=hashes;values['pairing']=copied['pairing']
        values['labels']=copied.get('labels')
        values['view_order']=list(_view_order(spec))
        values['views']={k:{**spec.views[k].model_dump(),'file':copied[k]} for k in values['view_order']}
        frozen=MultiomicsManifest.model_validate(values)
        manifest=root/'input.method.json';manifest.write_text(frozen.model_dump_json(indent=2),encoding='utf-8')
        if any(_hash(p,cancel_event)!=hashes[k] for k,p in paths.items()):raise ValueError("A source changed during configuration.")
        _cancel(cancel_event)
        return {'manifest_path':str(manifest),'input_sha256':hashes,'analysis_started':False,
            'next':'Inspect the owned contract; no paired-model training or prediction was executed.'}
    except BaseException:
        shutil.rmtree(root,ignore_errors=True);raise


def _table(path:Path,rows:int,*,all_text:bool=False):
    import csv
    sep=',' if path.suffix.lower()=='.csv' else '\t'
    with path.open(newline='',encoding='utf-8-sig') as stream:header=next(csv.reader(stream,delimiter=sep),[])
    if not header or len(header)!=len(set(header)) or len(header)>5001:raise ValueError("Table headers must be nonempty, unique and bounded.")
    table=pd.read_csv(path,sep=sep,nrows=rows+1,dtype=str if all_text else {header[0]:str})
    if table.empty or len(table)>rows:raise ValueError("Table row count is empty or exceeds the product budget.")
    return table


def _load(paths,spec):
    from .multiomics_factor_model import MultiomicsInputError, ViewSpec, align_paired_views
    views={};specs={}
    for name in _view_order(spec):
        decl=spec.views[name]
        matrix=_table(paths[name],512)
        if matrix.columns[0]!='sample_id':raise ValueError("Each molecular matrix requires sample_id as its first column, followed only by molecular features.")
        views[name]=matrix.set_index('sample_id')
        # ViewSpec.material describes the shared specimen matrix, whereas the
        # declaration's material identifies each assay's molecular analyte.
        specs[name]=ViewSpec(decl.assay,spec.specimen_type,decl.scale,decl.transform,decl.qc_passed,decl.batch_reviewed,decl.metadata_features)
    if sum(v.size for v in views.values())>MAX_CELLS:raise ValueError("Molecular matrices exceed the aggregate 500k-cell product budget.")
    pairing=_table(paths['pairing'],2048,all_text=True)
    for column in ('pair_id','view_id','sample_id','patient_id','draw_id','aliquot_id','role'):
        if column not in pairing:raise ValueError("The explicit patient/draw/aliquot pairing table is incomplete.")
        if pairing[column].isna().any():raise ValueError("Pairing identities/roles cannot be inferred from missing values.")
        pairing[column]=pairing[column].astype(str)
    allow_missing_views = spec.method_id == 'multiomics_factor_model'
    paired=align_paired_views(views,pairing,specs,allow_missing_views=allow_missing_views,max_cells=MAX_CELLS)
    # A registered row can still contain missing measurements. Apply the same
    # complete-data rule as the DIABLO fit before the task enters a plan.
    if not allow_missing_views and any(matrix.isna().any().any() for matrix in paired.matrices.values()):
        raise MultiomicsInputError("DIABLO complete-pair branch rejects feature or view missingness.", paired.audit,
                                  diagnostic_code="multiomics_incomplete_views")
    if spec.infer_heldout_factors and not pairing.role.isin(['validation','test']).any():
        raise ValueError("Frozen MOFA inference requires explicitly held-out validation/test subjects; training factors are not an independent inference result.")
    labels=None
    if spec.labels:
        table=_table(paths['labels'],512,all_text=True)
        if list(table.columns)!=['pair_id','label'] or table.isna().any().any() or table.pair_id.duplicated().any():
            raise ValueError("Labels require unique explicit pair_id,label records.")
        labels=table.set_index('pair_id').label.astype(str)
        if set(labels.index)-set(paired.pairs.index):raise ValueError("Labels contain an unregistered pair.")
        if not set(paired.pairs.index[paired.pairs.role=='train'])<=set(labels.index):raise ValueError("All training pairs require explicit labels.")
    return views,pairing,specs,paired,labels


def _json(value):
    if isinstance(value,dict):return {str(k):_json(v) for k,v in value.items()}
    if isinstance(value,(list,tuple,np.ndarray)):return [_json(v) for v in value]
    if isinstance(value,np.generic):return _json(value.item())
    if isinstance(value,pd.Series):return _json(value.to_dict())
    if isinstance(value,float) and not np.isfinite(value):return None
    return value


def run_multiomics_task(manifest_path:str|Path,output_dir:str|Path,*,cancel_event=None,progress_callback=None):
    manifest=Path(manifest_path).resolve();payload=manifest.read_bytes()
    spec,paths,hashes=read_multiomics_manifest(manifest,cancel_event=cancel_event)
    deadline=time.monotonic()+spec.max_seconds
    def check():
        _cancel(cancel_event)
        if time.monotonic()>=deadline:
            raise TimeoutError("Paired integration CPU time budget exceeded; no completed product result was published.")
    def remaining():
        check();return deadline-time.monotonic()
    output=Path(output_dir).resolve()
    if output.is_relative_to(manifest.parent) or output.exists():raise ValueError("Use a new output directory outside the read-only source; previous runs are preserved.")
    def progress(stage,message):
        check()
        if progress_callback:progress_callback({'stage':stage,'message':message})
    progress('paired_preflight','Verifying actual molecular axes and explicit patient/draw/aliquot pairing.')
    views,pairing,specs,paired,labels=_load(paths,spec)
    output.parent.mkdir(parents=True,exist_ok=True);staging=output.with_name('.'+output.name+'.staging-'+uuid4().hex);staging.mkdir()
    try:
        progress('paired_fit','Fitting the declared CPU training branch; held-out patients do not learn preprocessing.')
        native=spec.method_id=='multiomics_factor_model';evaluation={};model_arrays={};heldout_result=None
        if native:
            from .multiomics_factor_model import fit_mofa,MofaOptions
            result=fit_mofa(views,pairing,specs,MofaOptions(factors=spec.components,seed=spec.seed,max_iterations=spec.max_iterations,scale_views=True if spec.scale_views is None else spec.scale_views,max_seconds=remaining(),max_cells=MAX_CELLS),cancel_event=cancel_event)
            if result.diagnostics['converged'] is not True:
                raise RuntimeError("Native MOFA did not converge within the requested iteration budget; no completed product model was published.")
            scores=result.factors;loadings=result.loadings;diagnostics=result.diagnostics;preprocessing=result.preprocessing
            result.variance_explained.to_csv(staging/'variance_explained.csv',index_label='view_id')
            result.elbo.to_csv(staging/'elbo.csv',index_label='native_statistic_index')
            evaluation={'scope':'train_only_discovery','converged':diagnostics['converged'],'total_variance_explained':result.total_variance_explained.to_dict()}
            for i,v in enumerate(views):
                model_arrays[f'reconstruction_view_{i}']=result.reconstruction[v].to_numpy()
            level='V2';kind='original_adapter'
            if spec.infer_heldout_factors:
                from .multiomics_frozen_mofa import build_frozen_mofa,save_frozen_mofa,load_frozen_mofa,infer_mofa_factors
                progress('frozen_heldout_inference','Freezing the training posterior and applying it to declared held-out subjects without updating the model.')
                frozen=build_frozen_mofa(result,specs,pairing)
                archive=save_frozen_mofa(frozen,staging,cancel_event=cancel_event)
                frozen=load_frozen_mofa(staging,cancel_event=cancel_event)
                held_pairing=pairing.loc[pairing.role.isin(['validation','test'])].copy()
                held_views={v:matrix.reindex(held_pairing.loc[held_pairing.view_id==v,'sample_id'].tolist()).copy()
                    for v,matrix in views.items() if (held_pairing.view_id==v).any()}
                heldout_result=infer_mofa_factors(frozen,held_views,held_pairing,{v:specs[v] for v in held_views},
                    max_cells=MAX_CELLS,max_seconds=remaining(),cancel_event=cancel_event)
                heldout_result.factors.to_csv(staging/'heldout_factors.csv',index_label='pair_id')
                heldout_result.factor_variance.to_csv(staging/'heldout_factor_variance.csv',index_label='pair_id')
                heldout_result.observation_qc.to_csv(staging/'heldout_observation_qc.csv',index=False)
                diagnostics={**diagnostics,'frozen_inference':heldout_result.diagnostics,
                    'frozen_model_sha256':archive['metadata_sha256'],'frozen_arrays_sha256':archive['arrays_sha256']}
                diagnostics['pending']=[item for item in diagnostics.get('pending',[]) if item!='held_out_factor_inference']
                evaluation={**evaluation,'scope':'train_with_frozen_held_out_factors',
                    'held_out_pairs':len(heldout_result.factors),'model_updated_on_heldout':False}
                level='V1';kind='native_training_with_independent_frozen_gaussian_inference'
        else:
            from .multiomics_supervised_integration import fit_diablo,predict_diablo,evaluate_diablo,tune_diablo,DiabloOptions
            train=paired.pairs.index[paired.pairs.role=='train']
            options=DiabloOptions(components=spec.components,scale_features=True if spec.scale_features is None else spec.scale_features,max_iterations=spec.max_iterations,max_seconds=remaining(),max_cells=MAX_CELLS,
                initialization_profile=spec.initialization_profile or LEGACY_PROFILE,
                tolerance=1e-6 if spec.convergence_tolerance is None else spec.convergence_tolerance,
                prediction_vote=spec.prediction_vote)
            design,keep_x=np.asarray(spec.design),spec.keep_x
            if spec.tuning_candidates:
                from dataclasses import replace
                candidates=[{'design':np.asarray(c.design),'keep_x':c.keep_x,'options':options} for c in spec.tuning_candidates]
                tuning=tune_diablo(views,pairing,specs,labels.loc[train],candidates,folds=spec.cv_folds,seed=spec.seed,max_seconds=remaining(),cancel_event=cancel_event)
                (staging/'tuning.json').write_text(json.dumps(_json(tuning),indent=2,allow_nan=False),encoding='utf-8')
                selected=candidates[tuning['selected_candidate']];design,keep_x=selected['design'],selected['keep_x']
                options=replace(options,max_seconds=remaining())
            model=fit_diablo(views,pairing,specs,labels.loc[train],design=design,keep_x=keep_x,options=options,cancel_event=cancel_event)
            prediction=predict_diablo(model,views,pairing,cancel_event=cancel_event)
            scores=pd.concat(model.components,axis=1)
            scores.columns=[f'View{list(views).index(v)+1}_{component}' for v,component in scores.columns]
            loadings=model.loadings;diagnostics=model.diagnostics;preprocessing=model.preprocessing
            prediction.combined_classes.to_csv(staging/'predictions.csv',index_label='pair_id')
            held=paired.pairs.index[paired.pairs.role!='train'].intersection(labels.index)
            selected=held if len(held) else train
            measured=evaluate_diablo(prediction,labels.loc[selected],scope='held_out' if len(held) else 'training_resubstitution')
            measured['confusion'].to_csv(staging/'confusion.csv',index_label='actual_class')
            evaluation={k:v for k,v in measured.items() if k!='confusion'}
            (staging/'selected_features.json').write_text(json.dumps(_json(model.selected_features),indent=2),encoding='utf-8')
            for i,v in enumerate(views):
                model_arrays[f'projection_view_{i}']=model.score_projection[v]
                model_arrays[f'centroids_view_{i}']=model.centroids[v]
                prediction.components[v].to_csv(staging/f'prediction_components_view_{i}.csv',index_label='pair_id')
                model_arrays[f'prediction_distances_view_{i}']=prediction.distances[v]
            prediction_archive={'view_order':list(model.view_names),'classes':list(model.classes),'design':model.design,'keep_x':model.keep_x,'options':asdict(model.options),'probabilities':False}
            if spec.prediction_vote!='majority':
                prediction_archive.update(prediction_vote=spec.prediction_vote,training_vote_weights=model.vote_weights)
            (staging/'frozen_prediction.json').write_text(json.dumps(_json(prediction_archive),indent=2),encoding='utf-8')
            source_profile = options.initialization_profile == SOURCE_PROFILE
            level='V2' if source_profile else 'V1'
            kind='independent_source_compatible_reimplementation' if source_profile else 'independent_reimplementation'
            if spec.prediction_vote!='majority':
                level='V1';kind='independent_training_correlation_weighted_vote'
        scores.to_csv(staging/'latent_components.csv',index_label='pair_id')
        model_arrays['training_scores']=scores.to_numpy()
        long=[]
        for i,(view,weights) in enumerate(loadings.items()):
            model_arrays[f'loadings_view_{i}']=weights.to_numpy()
            for feature,row in weights.iterrows():
                for factor,value in row.items():long.append({'view_id':view,'feature_id':feature,'component':factor,'loading':float(value)})
        pd.DataFrame(long).to_csv(staging/'loadings.csv',index=False)
        np.savez_compressed(staging/'model_arrays.npz',**model_arrays)
        for name,value in [('pairing_audit',paired.audit),('preprocessing',preprocessing),('evaluation',evaluation)]:
            (staging/(name+'.json')).write_text(json.dumps(_json(value),indent=2,allow_nan=False),encoding='utf-8')
        progress('paired_report','Rendering numeric model outputs and scientific limits without disease-probability claims.')
        from liquidbiopsy_agent.visualization.figure_export import save_figure
        from liquidbiopsy_agent.visualization.figure_style import DIVERGING_CMAP, plot_context, style_axes
        with plot_context():
            import matplotlib;matplotlib.use('Agg')
            import matplotlib.pyplot as plt
            fig,ax=plt.subplots(figsize=(8,5),layout='constrained')
            matrix=scores.to_numpy();shown=min(40,len(matrix));image=ax.imshow(matrix[:shown].T,aspect='auto',cmap=DIVERGING_CMAP)
            ax.set(xlabel=f'Training pair index (first {shown}; full mapping retained locally)',ylabel='Latent component',yticks=range(len(scores.columns)),yticklabels=list(scores.columns))
            fig.colorbar(image,ax=ax,label='Posterior mean' if native else 'Training component score')
            style_axes(ax, grid=None)
            save_figure(fig, staging/'qc.png',dpi=140);plt.close(fig)
            if heldout_result is not None:
                fig,ax=plt.subplots(figsize=(7,4));values=heldout_result.factors.to_numpy().T
                image=ax.imshow(values,aspect='auto',interpolation='nearest',cmap=DIVERGING_CMAP)
                ax.set(title='Frozen MOFA held-out factors',xlabel='Held-out pair',ylabel='Factor',
                    yticks=range(values.shape[0]),yticklabels=list(heldout_result.factors.columns))
                fig.colorbar(image,ax=ax,label='Conditional factor mean')
                style_axes(ax, grid=None)
                fig.tight_layout();save_figure(fig, staging/'heldout_factors.png',dpi=140);plt.close(fig)
        limits=['Patient/draw/aliquot pairing and assay QC/batch review are explicit input declarations, not inferred biological independence.',
            'Source, feature axes and raw pairing/labels remain local. Factor signs/order are not biological mechanisms or disease probabilities.',
            'This run requests training-only Gaussian single-group discovery; frozen held-out inference requires an explicit separate option.' if native else 'DIABLO legacy initialization remains independent V1; original-reference squared-distance differences are retained. Distances/votes are not calibrated probabilities.',
            'A synthetic fixture establishes engineering behavior only, regardless of the method native-conformity level.' if spec.source_kind=='synthetic_fixture' else 'Real-assay usability and fair matched-patient single-view baselines have not been established by running this contract alone.']
        if not native and options.initialization_profile == SOURCE_PROFILE:
            limits[2]='Scoped V2: explicit source-compatible first-expansion initialization, complete paired Horst/regression, centroids.dist and non-tied majority. Original mathematical references used 2/3 views, 2 components, keepX=8 and tolerance=1e-12 on TCGA tissue, not a liquid-biopsy assay. Restart/degenerate directions are withheld; ambiguous-token voting differs through conservative abstention. Other reference settings, missing blocks, additional distances and full original weighted-vote parity remain pending; optional training-weighted votes have separate V1 scope. No silent legacy fallback or calibrated probabilities.'
        if heldout_result is not None:
            limits[2]='Scoped V1 frozen Gaussian held-out factor inference: training transforms, weight posterior moments and noise precision are fixed. Mean-field factor variance is not a disease-risk interval or full posterior uncertainty. No label use, held-out model fitting, non-Gaussian or multi-group branch.'
        elif not native and spec.prediction_vote!='majority':
            limits[2]='Scoped V1 training-correlation-weighted complete-view centroid votes. Weights use training component correlations only; ambiguous or tied votes abstain. Negative or degenerate training weights are rejected. Complete original weighted-vote parity, other distances, missing-block prediction and calibrated probabilities are not claimed.'
        summary={'method_id':spec.method_id,'implementation_kind':kind,'validation_level':level,'source_kind':spec.source_kind,'training_pairs':len(scores),'paired_rows':len(paired.pairs),'view_count':len(views),'component_count':spec.components,'evaluation':evaluation,'diagnostics':diagnostics,'limitations':limits}
        if spec.view_order is not None:
            summary['view_order']=list(views)
        if spec.infer_heldout_factors:
            summary['infer_heldout_factors']=True
        if spec.prediction_vote!='majority':
            summary['prediction_vote']=spec.prediction_vote
        (staging/'summary.json').write_text(json.dumps(_json(summary),indent=2,allow_nan=False),encoding='utf-8')
        provenance={'generated_at_utc':datetime.now(timezone.utc).isoformat(),'method_id':spec.method_id,'manifest_sha256':hashlib.sha256(payload).hexdigest(),'input_sha256':hashes,'parameters':spec.model_dump(mode='json'),'algorithm_diagnostics':diagnostics,'safe_model_archive':'Numeric NPZ only; no pickle/joblib deserialization or external code.'}
        (staging/'provenance.json').write_text(json.dumps(_json(provenance),indent=2,allow_nan=False),encoding='utf-8')
        (staging/'report.md').write_text('\n'.join(['# Paired Multi-omics Research Analysis','',f'{spec.method_id}: **{level}**, {kind}.','',f'{len(views)} views; {len(scores)} training pairs; {len(paired.pairs)} registered pairs.','', '![Training component overview](qc.png)','', '## Scope and limits','',*['- '+v for v in limits],'']),encoding='utf-8')
        if heldout_result is not None:
            with (staging/'report.md').open('a',encoding='utf-8') as stream:
                stream.write(
                    '\n\n## Frozen held-out factors\n\n'
                    f'{len(heldout_result.factors)} held-out pairs; the training model and preprocessing were not updated.\n\n'
                    'The heatmap shows conditional factor means for exploratory analysis. The factor values are not disease probabilities.\n\n'
                    '![Frozen-model held-out factor overview](heldout_factors.png)\n'
                )
        check()
        if manifest.read_bytes()!=payload or any(_hash(p,cancel_event)!=hashes[k] for k,p in paths.items()):raise ValueError("Inputs changed during integration; no completed output was published.")
        _, numeric_revision = _numerical_identity(spec)
        completion={'engine':spec.method_id,'adapter_version':3 if spec.view_order is not None else (1 if numeric_revision==1 else 2),'input_sha256':hashes}
        if spec.infer_heldout_factors or spec.prediction_vote!='majority':
            completion['adapter_version']=4
        if numeric_revision != 1:
            completion['numerical_revision']=numeric_revision
            if not native:
                completion.update(initialization_profile=options.initialization_profile,
                    convergence_tolerance=options.tolerance)
        if spec.view_order is not None:
            completion['view_order']=list(views)
        (staging/'.complete.json').write_text(json.dumps(completion),encoding='utf-8')
        from .publication import publish_new_directory
        publish_new_directory(staging, output, check)
        return {'output_dir':str(output),'report_path':str(output/'report.md'),'validation_level':level,'findings':[f'{len(views)} paired molecular views; {len(scores)} training pairs.'],'limitations':limits,'generated_files':[str(p) for p in sorted(output.iterdir()) if not p.name.startswith('.')]}
    except BaseException:
        shutil.rmtree(staging,ignore_errors=True);raise


def multiomics_task_specs(path:str|Path,workspace:Path):
    path=Path(path).resolve()
    try:
        spec,_,hashes=read_multiomics_manifest(path)
        missing=[name for name in ('scipy','threadpoolctl') if find_spec(name) is None]
        if spec.method_id=='multiomics_factor_model':
            try:
                if version('mofapy2')!='0.7.5':missing.append('mofapy2==0.7.5')
            except PackageNotFoundError:missing.append('mofapy2==0.7.5')
        from liquidbiopsy_agent.methods.contracts import ScientificInputMetadata,assess_execution
        from liquidbiopsy_agent.methods.upgrade_contracts import MOFA_CONTRACT,DIABLO_CONTRACT
        contract=MOFA_CONTRACT if spec.method_id=='multiomics_factor_model' else DIABLO_CONTRACT
        readiness=assess_execution(contract,code_available=True,missing_dependencies=tuple(missing),resource_root=path.parent,
            metadata=ScientificInputMetadata(specimen_type=spec.specimen_type,representation=spec.representation))
        _load(_resources(path.parent,spec),spec)
        identity_values, numerical_revision = _numerical_identity(spec)
        identity=hashlib.sha256(json.dumps([str(path),identity_values,hashes,numerical_revision],sort_keys=True).encode()).hexdigest()[:16]
        missing_inputs = [g.reason for g in readiness.blockers]
        if not path.is_relative_to(workspace.resolve()):
            if (path.name == "input.method.json" and spec.method_id == "multiomics_factor_model"
                    and spec.infer_heldout_factors and spec.view_order is not None):
                missing_inputs.append(
                    'For this reviewed frozen MOFA declaration at the attached source root, call configure_multiomics '
                    'with contract="input.method.json" and the selected source_index. It verifies the local declaration '
                    'and registers an owned snapshot. Then inspect the workspace and publish the runnable step for approval.'
                )
            else:
                missing_inputs.append(
                    "Use configure_multiomics to prepare a conversation-owned input snapshot before execution; the existing external declaration is not an owned task manifest."
                )
        return [{'key':'method_multiomics_'+identity,'title':'Paired Multi-omics: '+(('MOFA Discovery and Frozen Held-out Factors' if spec.infer_heldout_factors else 'MOFA Discovery') if spec.method_id=='multiomics_factor_model' else ('DIABLO Training-weighted Integration' if spec.prediction_vote!='majority' else 'DIABLO Supervised Integration')),
            'rationale':(('Train Gaussian single-group MOFA, freeze the training posterior and preprocessing, then infer declared held-out factors without updating the model. No non-Gaussian or multi-group branch.' if spec.infer_heldout_factors else 'Run single-group Gaussian MOFA discovery on training pairs only; missing views remain missing. Held-out factor inference requires an explicit separate option. No non-Gaussian/multi-group branch.')
                if spec.method_id=='multiomics_factor_model' else
                ('Run complete-view DIABLO with frozen centroid distances and explicitly selected training-correlation weights. Ties and ambiguity abstain; no test-derived weights, missing-block prediction or alternative distances.' if spec.prediction_vote!='majority' else 'Run complete paired-view DIABLO with frozen centroid distances and majority votes; training and held-out patients remain separated. No missing-block prediction or alternative distances; training-weighted votes require explicit selection.')),
            'command_preview':f'liquid-agent multiomics {path.name} --output <new-run-directory>',
            'programmatic_api':'liquidbiopsy_agent.analysis.multiomics_task_adapter.run_multiomics_task','ready':readiness.eligible and not missing_inputs,'missing_inputs':missing_inputs,
            'parameters':{'manifest_path':str(path),'output_dir':str(workspace/'analysis'/'methods'/('multiomics_'+identity+'_'+uuid4().hex[:10]))},
            'notes':['Native Gaussian training with independently implemented frozen held-out inference, scoped V1. No disease probability, held-out retraining or full posterior calibration.' if spec.infer_heldout_factors else
                'Independent training-correlation weighted votes, scoped V1; no complete original weighted-vote parity or clinical calibration.' if spec.prediction_vote!='majority' else
                'MOFA native Gaussian subset V2. No V3/V4 or clinical prediction implied.' if spec.method_id=='multiomics_factor_model' else
                'DIABLO explicit source-compatible first-expansion complete-pair centroid route scoped V2; 2/3-view author mathematical reference, not assay validation. Restart/degeneracy, native ambiguous-token votes, other settings and clinical V3 remain pending.' if spec.initialization_profile==SOURCE_PROFILE else
                'DIABLO legacy initialization remains V1; original-reference distance differences retained. No V3/V4 or clinical prediction implied.']}]
    except (OSError,ValueError,RuntimeError) as exc:
        diagnostic_code = getattr(exc, 'diagnostic_code', None)
        parameters = {'diagnostic_code': diagnostic_code} if diagnostic_code else {}
        return [{'key':'method_invalid_'+hashlib.sha256(str(path).encode()).hexdigest()[:16],'title':'Review Paired Multi-omics Contract','rationale':str(exc),'ready':False,'missing_inputs':[str(exc)],'parameters':parameters,'notes':[path.name],'command_preview':'Correct explicit pairing/QC/units before requesting analysis.','programmatic_api':'liquidbiopsy_agent.analysis.multiomics_task_adapter.read_multiomics_manifest'}]

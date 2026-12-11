"""Synthetic contracts/math/safety V1; real N15 conformity receipt is separate."""
from pathlib import Path
import hashlib
import json
import os
import pickle
from threading import Event
import zipfile

import numpy as np
import pandas as pd
import pysam
import pytest
import torch

from liquidbiopsy_agent.analysis.fragle_safe_loader import Descriptor,read_inert,read_original_state
from liquidbiopsy_agent.analysis import fragment_length_tumor_fraction as module
from liquidbiopsy_agent.analysis.fragment_length_tumor_fraction import (
    FragleManifest,FragleResearchNetwork,extract_fragment_counts,read_regions,read_target_bed,
    prepare_length_features,selector_predict,infer_original_resources,read_manifest,
    run_fragment_length_tumor_fraction,fit_independent_length_regressor)


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def metadata(indices=None):
    return {'sig_lens':[0,1,100,349] if indices is None else indices,'feature_mean':np.zeros(350),
            'feature_std':np.ones(350),'TF_median':.035,'TF_std':.034}


def selector():
    return Descriptor('svc',state={'kernel':'rbf','_sparse':False,'n_features_in_':2,'fit_status_':0,
        'classes_':np.array([0,1]),'support_vectors_':np.array([[.2,.3]]),'dual_coef_':np.array([[1.]]),
        'intercept_':np.array([-.5]),'_gamma':10.})


class ConstantModel(torch.nn.Module):
    def __init__(self,value,event=None):super().__init__();self.value=value;self.event=event
    def forward(self,x,check=None):
        if check:check()
        if self.event:self.event.set()
        return torch.full((len(x),),self.value),torch.zeros(len(x))


def make_bam(tmp_path,records=None):
    path=tmp_path/'tiny.bam'
    records=records or [(100,99,51),(120,99,400),(140,147,-100),(160,99,50),(180,99,401)]
    with pysam.AlignmentFile(path,'wb',header={'HD':{'VN':'1.6','SO':'coordinate'},'SQ':[{'SN':'1','LN':2000}]}) as writer:
        for i,(start,flag,length) in enumerate(sorted(records)):
            read=pysam.AlignedSegment();read.query_name=f'r{i}';read.query_sequence='A'*30
            read.flag=flag;read.reference_id=0;read.reference_start=start;read.mapping_quality=30
            read.cigar=[(0,30)];read.next_reference_id=0;read.next_reference_start=start+100;read.template_length=length
            writer.write(read)
    pysam.index(str(path));return path,Path(str(path)+'.bai')


def test_author_length_filter_and_positive_template_endpoint_bins(tmp_path):
    bam,bai=make_bam(tmp_path)
    hist,qc=extract_fragment_counts(bam,bai,[('chr1',0,1000)])
    assert hist.sum()==2 and hist[0]==hist[-1]==1
    assert qc['alignment_visits']==5 and qc['positive_TLEN_only']


@pytest.mark.parametrize('flag,expected',[(99,1),(99|1024,0),(99|2048,0),(99|4,0),(99|8,0),(99|256,1),(99|512,1),(0,1)])
def test_source_flag_subset_does_not_invent_read1_properpair_secondary_filters(tmp_path,flag,expected):
    bam,bai=make_bam(tmp_path,[(100,flag,100)])
    hist,_=extract_fragment_counts(bam,bai,[('chr1',0,1000)])
    assert hist.sum()==expected


def test_source_window_boundary_revisits_are_preserved_not_globally_deduplicated(tmp_path):
    bam,bai=make_bam(tmp_path,[(195,99,100)])
    hist,qc=extract_fragment_counts(bam,bai,[('chr1',100,200),('chr1',200,300)])
    assert hist[49]==2 and qc['alignment_visits']==2
    assert qc['fragment_count_is_window_visit_sum']


def test_targeted_mode_excludes_each_alignment_span_and_requires_actual_bed(tmp_path):
    bam,bai=make_bam(tmp_path,[(100,99,100),(300,99,100)])
    bed=tmp_path/'targets.bed';bed.write_text('1\t100\t110\n1\t105\t115\n')
    intervals=read_target_bed(bed);assert intervals=={'1':[(100,115)]}
    hist,qc=extract_fragment_counts(bam,bai,[('chr1',0,1000)],target_intervals=intervals)
    assert hist.sum()==1 and qc['target_alignment_visits_excluded']==1
    with pytest.raises(ValueError,match='contigs'):
        extract_fragment_counts(bam,bai,[('chr1',0,1000)],target_intervals={'chr1':[(0,200)]})


def test_targeted_exclusion_matches_actual_samtools_U_including_reference_gap_span(tmp_path):
    bam,bai=make_bam(tmp_path,[(100,99,120),(500,99,120)])
    rewritten=tmp_path/'gapped.bam'
    with pysam.AlignmentFile(bam,'rb') as reader,pysam.AlignmentFile(rewritten,'wb',header=reader.header) as writer:
        for read in reader:
            if read.reference_start==100:
                read.query_sequence='A'*20;read.cigar=[(0,10),(3,100),(0,10)]
            writer.write(read)
    pysam.index(str(rewritten))
    bed=tmp_path/'targets.bed';bed.write_text('1\t150\t160\n')
    off=tmp_path/'native-offtarget.bam'
    pysam.view('-b','-h','-o',os.devnull,'-U',str(off),'-L',str(bed),str(rewritten),catch_stdout=False)
    pysam.index(str(off))
    current,_=extract_fragment_counts(rewritten,Path(str(rewritten)+'.bai'),[('chr1',0,1000)],target_intervals=read_target_bed(bed))
    reference,_=extract_fragment_counts(off,Path(str(off)+'.bai'),[('chr1',0,1000)])
    assert np.array_equal(current,reference) and current.sum()==1


def test_build_mismatch_budget_and_active_cancel_return_no_counts(tmp_path):
    bam,bai=make_bam(tmp_path)
    with pytest.raises(ValueError,match='reference mismatch'):extract_fragment_counts(bam,bai,[('chr2',0,1000)])
    with pytest.raises(ValueError,match='resource budget'):extract_fragment_counts(bam,bai,[('chr1',0,1000)],max_alignment_visits=1)
    event=Event()
    def cancel(progress):event.set()
    with pytest.raises(InterruptedError):extract_fragment_counts(bam,bai,[('chr1',0,1000)],cancel_event=event,progress_callback=cancel)


def test_region_coordinates_are_passed_as_stored_and_bed_empty_is_not_accepted(tmp_path):
    regions=tmp_path/'regions.csv';regions.write_text('contig,start,end\nchr1,900001,1000000\n')
    assert read_regions(regions)==[('chr1',900001,1000000)]
    regions.write_text('contig,start,end\nchr1,100,100\n')
    with pytest.raises(ValueError):read_regions(regions)
    bed=tmp_path/'empty.bed';bed.write_text('#nothing\n')
    with pytest.raises(ValueError,match='Empty'):read_target_bed(bed)


def test_preparation_matches_explicit_32wide_edge_windows_and_cast_order():
    counts=np.arange(350,dtype=float)[None,:]+1
    features,stages=prepare_length_features(counts,metadata())
    log=np.log10((counts+1)/(counts+1).max(1)[:,None]);padded=np.pad(log,((0,0),(16,16)),mode='edge')
    mean=np.array([[padded[0,j:j+32].mean() for j in range(350)]])
    std=np.array([[padded[0,j:j+32].std() for j in range(350)]])
    local=((log-mean)/np.where(std==0,1e-6,std)).astype(np.float32)
    assert stages['local_mean']==pytest.approx(mean,abs=0)
    assert stages['local_std']==pytest.approx(std,abs=0)
    assert features==pytest.approx(local[:,[0,1,100,349]],abs=0)
    assert stages['local_standardized_float32'].dtype==np.float32


def test_uniform_nonempty_histogram_has_zero_local_signal_not_nan():
    features,stages=prepare_length_features(np.full((1,350),1000),metadata())
    assert np.array_equal(features,np.zeros((1,4)))
    assert (stages['local_std']==1e-6).all()


@pytest.mark.parametrize('change',['empty','negative','nonintegral','infinite','wrongdimension','boolean','strings'])
def test_invalid_or_empty_length_profiles_do_not_emit_precise_tf(change):
    counts=np.full((1,350),1000.)
    if change=='empty':counts[:]=0
    if change=='negative':counts[0,0]=-1
    if change=='nonintegral':counts[0,0]=1.2
    if change=='infinite':counts[0,0]=np.inf
    if change=='wrongdimension':counts=counts[:,:349]
    if change=='boolean':counts=counts.astype(bool)
    if change=='strings':counts=counts.astype(str)
    with pytest.raises(ValueError):prepare_length_features(counts,metadata())


def test_metadata_rejects_duplicate_or_outofrange_selection_and_zero_scale():
    for change in ['duplicates','out_of_range','std','TFstd']:
        meta=metadata()
        if change=='duplicates':meta['sig_lens']=[0,0]
        if change=='out_of_range':meta['sig_lens']=[350]
        if change=='std':meta['feature_std'][0]=0
        if change=='TFstd':meta['TF_std']=0
        with pytest.raises(ValueError):prepare_length_features(np.full((1,350),1000),meta)


def test_inert_numpy_reader_matches_original_numeric_bytes_without_any_unpickler(monkeypatch):
    monkeypatch.setattr(pickle,'loads',lambda *args,**kwargs: (_ for _ in ()).throw(AssertionError('native loads forbidden')))
    value={'samples':np.arange(700,dtype=np.float64).reshape(2,350),'meta_info':['a','b']}
    parsed=read_inert(pickle.dumps(value,protocol=4))
    assert np.array_equal(parsed['samples'],value['samples']) and parsed['meta_info']==['a','b']
    meta=read_inert(pickle.dumps(metadata(),protocol=4));assert np.array_equal(meta['feature_std'],np.ones(350))


def test_inert_global_reduce_and_constructor_rejection_never_creates_a_side_effect(tmp_path):
    marker=tmp_path/'owned-by-malicious-object'
    class Evil:
        def __reduce__(self):return os.system,(f'touch {marker}',)
    with pytest.raises(ValueError,match='global'):read_inert(pickle.dumps(Evil(),protocol=4),allow_joblib=True)
    assert not marker.exists()
    with pytest.raises(ValueError):read_inert(pickle.dumps(np.array([object()],dtype=object),protocol=4))
    with pytest.raises(ValueError):read_inert(pickle.dumps({'x':1},protocol=4)+b'extra')


def test_safe_torch_raw_storage_reader_never_uses_torch_load(tmp_path,monkeypatch):
    path=tmp_path/'synthetic.pt';values={'x':torch.arange(10,dtype=torch.float32),'step':torch.tensor(1,dtype=torch.int64)}
    torch.save(values,path)
    monkeypatch.setattr(torch,'load',lambda *args,**kwargs: (_ for _ in ()).throw(AssertionError('torch.load forbidden')))
    state=read_original_state(path)
    assert np.array_equal(state['x'],np.arange(10,dtype=np.float32)) and state['step'].item()==1
    bad=tmp_path/'bad.pt'
    with zipfile.ZipFile(bad,'w',compression=zipfile.ZIP_DEFLATED) as z:z.writestr('../data.pkl',b'evil')
    with pytest.raises(ValueError):read_original_state(bad)


def test_rbf_selector_reproduces_known_margin_both_branches_and_native_zero_tie():
    points=np.array([[.2,.3],[.9,.9]])
    classes,margin=selector_predict(selector(),points)
    expected=np.exp(-10*np.sum((points-[.2,.3])**2,axis=1))-.5
    assert margin==pytest.approx(expected,abs=0) and classes.tolist()==[1,0]
    tie=selector();tie.state['intercept_']=np.array([-1.])
    assert selector_predict(tie,points[:1])[0].tolist()==[1]
    bad=selector();bad.state['kernel']='linear'
    with pytest.raises(ValueError):selector_predict(bad,points)


def test_ht_denormalization_and_low_coverage_threshold_suppresses_point_only():
    counts=np.zeros((2,350),dtype=int);counts[:,100]=[249999,250000]
    pred,_=infer_original_resources(counts,metadata(),ConstantModel(2.),ConstantModel(.3),selector())
    assert pred.raw_HT.to_list()==pytest.approx([.103,.103])
    assert pred.loc[0,'status']=='insufficient_coverage' and pd.isna(pred.loc[0,'tumor_fraction_estimate'])
    assert pred.loc[1,'status']=='research_estimate_uncalibrated' and np.isfinite(pred.loc[1,'tumor_fraction_estimate'])
    assert not pred.clinical_calibration_available.any() and pred.uncertainty_interval.isna().all()


def test_explicit_ood_screen_outofrange_and_active_inference_cancel_have_no_model_fallback():
    counts=np.full((1,350),1000);counts[0,0]=2_000_000
    pred,_=infer_original_resources(counts,metadata(),ConstantModel(100.),ConstantModel(2.),selector())
    assert pred.status.to_list()==['out_of_fraction_range'] and pred.tumor_fraction_estimate.isna().all()
    pred,info=infer_original_resources(counts,metadata(),ConstantModel(2.),ConstantModel(.3),selector(),ood_max_abs_z=.001)
    assert pred.status.to_list()==['OOD_screen_failed'] and info['OOD_screen_scope'].startswith('optional')
    event=Event()
    with pytest.raises(InterruptedError):infer_original_resources(counts,metadata(),ConstantModel(2.,event),ConstantModel(.3),selector(),cancel_event=event)


def fixture_manifest(tmp_path,monkeypatch):
    source=tmp_path/'source';source.mkdir()
    resources={'metadata':source/'meta.pkl','ht_weights':source/'ht.pt','lt_weights':source/'lt.pt','selector':source/'selector.pkl','regions':source/'regions.csv'}
    resources['metadata'].write_bytes(pickle.dumps(metadata(),protocol=4))
    # The real SVC descriptor reader is independently tested; use only numeric
    # synthetic weights and monkeypatch the selector descriptor in this fixture.
    resources['selector'].write_bytes(b'synthetic descriptor fixture')
    resources['regions'].write_text('contig,start,end\nchr1,0,1000\n')
    model=FragleResearchNetwork(4)
    with torch.no_grad():
        for parameter in model.parameters():parameter.zero_()
        model.regression_layer.bias.fill_(.2)
    for name in ['ht_weights','lt_weights']:torch.save(model.state_dict(),resources[name])
    for name,path in resources.items():
        if name=='regions':monkeypatch.setitem(module.ORIGINAL_HASHES,'hg19_regions',sha(path))
        else:monkeypatch.setitem(module.ORIGINAL_HASHES,name,sha(path))
    original=module.read_inert
    monkeypatch.setattr(module,'read_inert',lambda payload,**kwargs: selector() if payload==b'synthetic descriptor fixture' else original(payload,**kwargs))
    value={'version':1,'assay':'cfdna','molecular_material':'cell_free_DNA','specimen_type':'plasma',
        'representation':'region_filtered_fragment_length_counts','feature_policy':'Fragle_3212220151_51_400_positive_TLEN',
        'genome_build':'hg19','mode':'histogram','resource_kind':'original_research_adapter','rights_scope':'internal_original_conformity',
        'resource_license':'CC-BY-NC-SA-4.0','usage_acknowledgement':'no_default_commercial_use_no_redistribution_no_clinical_calibration',
        **{name:{'path':path.name,'sha256':sha(path)} for name,path in resources.items()},
        'samples':[{'sample_id':'sampleA','subject_id':'subjectA','assay_protocol':'synthetic V1 fixture, not clinical material',
                    'feature_generation_provenance':'synthetic 350-bin contract fixture; not original author feature validation','counts':[1000]*350}]}
    path=source/'fixture.method.json';path.write_text(json.dumps(value));return path,value,resources


def test_manifest_research_license_pins_sample_and_target_contracts(tmp_path,monkeypatch):
    path,value,resources=fixture_manifest(tmp_path,monkeypatch)
    spec,files=read_manifest(path);assert spec.method_id==module.METHOD_ID and len(files)==5
    for key,changed in [('resource_kind','commercial_product'),('representation','arbitrary_global_histogram'),('genome_build','hg38')]:
        bad={**value,key:changed}
        with pytest.raises(ValueError):FragleManifest.model_validate(bad)
    bad={**value,'mode':'targeted'}
    with pytest.raises(ValueError,match='BED'):FragleManifest.model_validate(bad)
    bad={**value,'samples':value['samples']*2}
    with pytest.raises(ValueError,match='Unique'):FragleManifest.model_validate(bad)


def test_manifest_traversal_alias_and_changed_hash_do_not_execute(tmp_path,monkeypatch):
    path,value,resources=fixture_manifest(tmp_path,monkeypatch)
    value['metadata']['path']='../secret.pkl';path.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='traversal'):read_manifest(path)
    value['metadata']['path']=resources['metadata'].name;path.write_text(json.dumps(value))
    resources['metadata'].write_bytes(b'changed scientific resource')
    with pytest.raises(ValueError,match='SHA256'):run_fragment_length_tumor_fraction(path,tmp_path/'result')
    assert not (tmp_path/'result').exists() and not list(tmp_path.glob('.result.staging-*'))


def test_research_runner_publishes_traceable_nonempty_outputs_without_bundling_resources(tmp_path,monkeypatch):
    path,value,resources=fixture_manifest(tmp_path,monkeypatch);before={k:sha(v) for k,v in resources.items()}
    result=run_fragment_length_tumor_fraction(path,tmp_path/'output')
    output=tmp_path/'output';marker=json.loads((output/'.complete.json').read_text())
    assert result['samples']==1 and len(result['artifacts'])==7
    assert all((output/name).is_file() and sha(output/name)==digest for name,digest in marker['artifact_sha256'].items())
    assert {k:sha(v) for k,v in resources.items()}==before
    assert not any(p.suffix in {'.pt','.pkl','.bam'} for p in output.iterdir())
    assert json.loads((output/'provenance.json').read_text())['no_resource_bundling']
    assert not list(tmp_path.glob('.output.staging-*'))


def test_runner_existing_empty_output_cancel_empty_histogram_fail_without_partial_publication(tmp_path,monkeypatch):
    path,value,resources=fixture_manifest(tmp_path,monkeypatch);output=tmp_path/'output';output.mkdir()
    with pytest.raises(FileExistsError):run_fragment_length_tumor_fraction(path,output)
    output.rmdir();event=Event()
    def cancel(progress):event.set()
    with pytest.raises(InterruptedError):run_fragment_length_tumor_fraction(path,output,cancel_event=event,progress_callback=cancel)
    assert not output.exists() and not list(tmp_path.glob('.output.staging-*'))
    value['samples'][0]['counts']=[0]*350;path.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='Empty'):run_fragment_length_tumor_fraction(path,output)
    assert not output.exists() and not list(tmp_path.glob('.output.staging-*'))


def test_manifest_mutation_during_run_cannot_be_published_under_changed_provenance(tmp_path,monkeypatch):
    path,value,resources=fixture_manifest(tmp_path,monkeypatch)
    def mutate(progress):
        value['samples'][0]['assay_protocol']='changed during execution';path.write_text(json.dumps(value))
    output=tmp_path/'changed-run'
    with pytest.raises(ValueError,match='Manifest changed'):
        run_fragment_length_tumor_fraction(path,output,progress_callback=mutate)
    assert not output.exists() and not list(tmp_path.glob('.changed-run.staging-*'))


def training_fixture(tmp_path):
    ids=[f's{i}' for i in range(10)];subjects=[f'patient{i}' for i in range(10)]
    counts=np.stack([np.round(2000+20000*np.exp(-((np.arange(350)-100-i*5)/25)**2)).astype(int) for i in range(10)])
    reference=tmp_path/'independent_reference.csv'
    pd.DataFrame({'sample_id':ids,'subject_id':subjects,'tumor_fraction':np.linspace(.05,.5,10)}).to_csv(reference,index=False)
    kwargs={'reference_method':'physical_dilution','label_provenance':'SYNTHETIC unit fixture, known generated numbers; no empirical clinical calibration',
            'genome_build':'hg19','regions_sha256':module.ORIGINAL_HASHES['hg19_regions'],
            'feature_generation_provenance':'Synthetic V1 feature-generation contract fixture; no original performance claim',
            'training_ids':ids[:8],'validation_ids':ids[8:],'epochs':20,'width':16,'learning_rate':.01}
    return counts,ids,subjects,reference,kwargs


def test_independent_own_training_uses_reference_file_train_only_stats_and_subject_disjoint_validation(tmp_path):
    counts,ids,subjects,path,kwargs=training_fixture(tmp_path)
    result=fit_independent_length_regressor(counts,ids,subjects,path,sha(path),**kwargs)
    assert result['diagnostics']['losses'][-1]<result['diagnostics']['losses'][0]
    assert result['diagnostics']['normalization_fitted_on']=='training_only'
    assert not result['diagnostics']['original_Fragle_weights_used']
    assert result['validation_predictions'].sample_id.to_list()==ids[8:]
    assert np.isfinite(result['diagnostics']['validation_metrics']['MAE'])
    neutral=metadata(list(range(350)));_,stages=prepare_length_features(counts,neutral)
    assert result['metadata']['feature_mean']==pytest.approx(stages['local_standardized_float32'][:8].mean(0,dtype=np.float64),abs=0)
    assert not result['diagnostics']['clinical_calibration'] and not result['diagnostics']['MRD_LoD_claim']
    altered=counts.copy();altered[8:]=np.roll(altered[8:],50,axis=1)
    changed=fit_independent_length_regressor(altered,ids,subjects,path,sha(path),**kwargs)
    assert np.array_equal(result['metadata']['feature_mean'],changed['metadata']['feature_mean'])
    assert all(np.array_equal(result['state'][name],changed['state'][name]) for name in result['state'])
    prediction=module.predict_independent_length_regressor(result,counts[8:],sample_ids=ids[8:])
    assert prediction.resource_kind.eq('project_independent_trained_length_regressor').all()
    assert not prediction.clinical_calibration_available.any()
    low=module.predict_independent_length_regressor(result,np.full((1,350),1),sample_ids=['low'])
    assert low.status.to_list()==['insufficient_coverage'] and low.tumor_fraction_estimate.isna().all()


@pytest.mark.parametrize('change',['model_truth','subject_leak','unknown_id','percentage','hash','constant_label','budget','regions','provenance'])
def test_independent_training_label_and_split_gates_do_not_fabricate_tf_truth(tmp_path,change):
    counts,ids,subjects,path,kwargs=training_fixture(tmp_path);digest=sha(path)
    if change=='model_truth':kwargs['reference_method']='Fragle_prediction'
    if change=='subject_leak':subjects[-1]=subjects[0]
    if change=='unknown_id':kwargs['validation_ids']=['s8','unknown']
    if change=='percentage':
        data=pd.read_csv(path);data.tumor_fraction*=100;data.to_csv(path,index=False);digest=sha(path)
    if change=='hash':digest='0'*64
    if change=='constant_label':
        data=pd.read_csv(path);data.tumor_fraction=.1;data.to_csv(path,index=False);digest=sha(path)
    if change=='budget':kwargs['epochs']=501
    if change=='regions':kwargs['regions_sha256']='0'*64
    if change=='provenance':kwargs['feature_generation_provenance']=''
    with pytest.raises(ValueError):fit_independent_length_regressor(counts,ids,subjects,path,digest,**kwargs)


def test_independent_training_cancel_and_deadline_leave_no_completed_model(tmp_path,monkeypatch):
    counts,ids,subjects,path,kwargs=training_fixture(tmp_path);event=Event()
    def cancel(progress):event.set()
    with pytest.raises(InterruptedError):fit_independent_length_regressor(counts,ids,subjects,path,sha(path),cancel_event=event,progress_callback=cancel,**kwargs)
    ticks=iter([0.,2.]);monkeypatch.setattr(module.time,'monotonic',lambda:next(ticks))
    with pytest.raises(TimeoutError):prepare=module.Guard(timeout=1);prepare.check()

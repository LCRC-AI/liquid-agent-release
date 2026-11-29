"""Frozen Gaussian factors: source equations, restart persistence and no leakage."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from threading import Event
from unittest.mock import patch
import zipfile
import io

import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis.multiomics_factor_model import MultiomicsInputError, MofaOptions, ViewSpec, fit_mofa
from liquidbiopsy_agent.analysis.multiomics_frozen_mofa import (
    FrozenMofaModel, build_frozen_mofa, save_frozen_mofa, load_frozen_mofa,
    infer_mofa_factors, frozen_mofa_fingerprint, _prepare_query,
)
from test_multiomics_factor_model import paired_fixture, _require_native


def small_model():
    names, factors = ('rna','methylation'), ('Factor1','Factor2')
    means = [np.array([[1.,.2],[-.5,.8]]), np.array([[.2,-1.],[1.2,.1]])]
    weights = {v:pd.DataFrame(a,index=['f1','f2'],columns=factors) for v,a in zip(names,means)}
    moments = {v:w*w+np.array([[.1,.05],[.04,.2]]) for v,w in weights.items()}
    precision = {v:pd.Series([2.,3.],index=['f1','f2'],name='noise_precision') for v in names}
    prep = {v:{'features':['f1','f2'],'dropped':{'constant':'zero_training_variance'},
        'center':{'f1':1.,'f2':2.},'scale':{'f1':1.,'f2':2.},'native_view_scale':2.,
        'transform':'identity','training_pairs':['p0','p1','p2','p3']} for v in names}
    specs={v:ViewSpec(v,'plasma',qc_passed=True,batch_reviewed=True) for v in names}
    return FrozenMofaModel(names,factors,weights,moments,precision,prep,specs,
        ('p0','p1','p2','p3'),('patient0','patient1','patient2','patient3'))


def query(model, n=2):
    views={v:pd.DataFrame([[3.+i,4.+i] for i in range(n)],index=[v+str(i) for i in range(n)],columns=['f1','f2']) for v in model.view_names}
    rows=[dict(pair_id=f'new{i}',view_id=v,sample_id=v+str(i),patient_id=f'newpatient{i}',draw_id=f'draw{i}',aliquot_id=v+str(i),role='test') for i in range(n) for v in model.view_names]
    return views,pd.DataFrame(rows),model.view_specs


def test_stationary_gaussian_equation_includes_loading_uncertainty_and_frozen_transforms():
    model=small_model();views,table,specs=query(model)
    before=frozen_mofa_fingerprint(model);inputs={k:x.copy(deep=True) for k,x in views.items()}
    result=infer_mofa_factors(model,views,table,specs)
    precision=np.eye(2);rhs=np.zeros(2)
    for v in model.view_names:
        w=model.loadings[v].to_numpy();w2=model.loading_second_moments[v].to_numpy();tau=model.noise_precision[v].to_numpy()
        y=np.array([(3.-1.)/2.,(4.-2.)/2./2.])
        precision+=w.T@(tau[:,None]*w)+np.diag((tau[:,None]*(w2-w*w)).sum(axis=0));rhs+=w.T@(tau*y)
    np.testing.assert_allclose(result.factors.loc['new0'],np.linalg.solve(precision,rhs),rtol=1e-14)
    np.testing.assert_allclose(result.factor_variance.loc['new0'],1/np.diag(precision),rtol=1e-14)
    assert frozen_mofa_fingerprint(model)==before
    for v in views:pd.testing.assert_frame_equal(views[v],inputs[v])
    assert result.diagnostics['training_parameters_updated'] is False


def test_frozen_means_and_variances_match_actual_native_Z_node_fixed_posterior_updates():
    _require_native()
    from mofapy2.core.nodes.Z_nodes import Z_Node
    model=small_model();views,table,specs=query(model)
    views['rna'].iloc[0,1]=np.nan
    matrices,pairs,_,_=_prepare_query(model,views,table,specs,500000,None)
    result=infer_mofa_factors(model,views,table,specs)
    n,k=len(pairs),len(model.factor_names)
    node=Z_Node((n,k),pmean=0.,pvar=1.,qmean=0.,qvar=1.,weight_views=False)
    node.precompute({'gpu_mode':False})
    y=[np.nan_to_num(matrices[v].to_numpy()) for v in model.view_names]
    masks=[matrices[v].isna().to_numpy() for v in model.view_names]
    w=[{'E':model.loadings[v].to_numpy(),'E2':model.loading_second_moments[v].to_numpy()} for v in model.view_names]
    tau=[np.tile(model.noise_precision[v].to_numpy(),(n,1)) for v in model.view_names]
    mean,var=np.zeros((n,k)),np.ones((n,k))
    for _ in range(10000):
        previous=mean.copy();updated=node._updateParameters(y,w,tau,np.zeros((n,k)),np.ones((n,k)),mean,var,masks)
        mean,var=updated['Qmean'],updated['Qvar']
        if np.max(np.abs(mean-previous))<1e-13:break
    else:pytest.fail('Pinned fixed-posterior coordinate reference did not converge.')
    np.testing.assert_allclose(result.factors,mean,rtol=1e-10,atol=1e-12)
    np.testing.assert_allclose(result.factor_variance,var,rtol=1e-13,atol=1e-13)


def test_query_batches_permutations_partial_features_and_missing_views_never_relearn():
    model=small_model();views,table,specs=query(model);first=infer_mofa_factors(model,views,table,specs)
    shuffled={v:x.iloc[::-1,::-1] for v,x in reversed(list(views.items()))}
    second=infer_mofa_factors(model,shuffled,table.sample(frac=1,random_state=1),specs)
    pd.testing.assert_frame_equal(first.factors,second.factors,check_exact=True)
    changed={v:x.copy() for v,x in views.items()}
    for v in changed:changed[v].iloc[1]=1e10
    again=infer_mofa_factors(model,changed,table,specs)
    np.testing.assert_array_equal(first.factors.loc['new0'],again.factors.loc['new0'])
    partial={'rna':views['rna'][['f1']].copy()}
    p=infer_mofa_factors(model,partial,table[table.view_id=='rna'],{'rna':specs['rna']})
    assert np.isfinite(p.factors).all().all() and p.diagnostics['observed_cells']==2
    assert p.observation_qc.loc[p.observation_qc.view_id=='methylation','observed_features'].eq(0).all()
    assert partial['rna'].columns.tolist()==['f1']


@pytest.mark.parametrize('fault',['train_role','patient_overlap','pair_overlap','unknown_feature','inf','sentinel','no_observation','duplicate','wrong_scale','unregistered'])
def test_invalid_query_contracts_reject_without_changing_model(fault):
    model=small_model();views,table,specs=query(model);specs=dict(specs);before=frozen_mofa_fingerprint(model)
    if fault=='train_role':table['role']='train'
    if fault=='patient_overlap':table['patient_id']='patient0'
    if fault=='pair_overlap':table.loc[table.pair_id=='new0','pair_id']='p0'
    if fault=='unknown_feature':views['rna']['unknown']=1.
    if fault=='inf':views['rna'].iloc[0,0]=np.inf
    if fault=='sentinel':views['rna'].iloc[0,0]=-2147483648
    if fault=='no_observation':
        for v in views:views[v].iloc[0]=np.nan
    if fault=='duplicate':table=pd.concat([table,table.iloc[[0]]])
    if fault=='wrong_scale':specs['rna']=replace(specs['rna'],scale='positive_linear',transform='log2')
    if fault=='unregistered':views['rna'].loc['extra']=1.
    with pytest.raises(MultiomicsInputError):infer_mofa_factors(model,views,table,specs)
    assert frozen_mofa_fingerprint(model)==before


def test_numeric_archive_roundtrip_restart_and_model_content_hash(tmp_path):
    model=small_model();views,table,specs=query(model)
    save=save_frozen_mofa(model,tmp_path);loaded=load_frozen_mofa(tmp_path)
    assert frozen_mofa_fingerprint(loaded)==frozen_mofa_fingerprint(model)
    pd.testing.assert_frame_equal(infer_mofa_factors(model,views,table,specs).factors,infer_mofa_factors(loaded,views,table,specs).factors,check_exact=True)
    # Independent interpreter: no native fit/worker API is called on reload.
    code='from liquidbiopsy_agent.analysis.multiomics_frozen_mofa import load_frozen_mofa,frozen_mofa_fingerprint;import sys;print(frozen_mofa_fingerprint(load_frozen_mofa(sys.argv[1])))'
    process=subprocess.run([sys.executable,'-B','-c',code,str(tmp_path)],capture_output=True,text=True,check=True)
    assert process.stdout.strip()==frozen_mofa_fingerprint(model)
    with pytest.raises(MultiomicsInputError,match='already exist'):save_frozen_mofa(model,tmp_path)
    assert hashlib.sha256(Path(save['arrays_path']).read_bytes()).hexdigest()==save['arrays_sha256']


@pytest.mark.parametrize('kind',['object','huge_header','legacy'])
def test_unsafe_archive_headers_are_rejected_before_numpy_allocation(tmp_path,kind):
    save_frozen_mofa(small_model(),tmp_path);meta=tmp_path/'frozen_mofa.json';archive=tmp_path/'frozen_mofa.npz'
    with zipfile.ZipFile(archive) as z:members={x.filename:z.read(x) for x in z.infolist()}
    if kind=='legacy':members.pop('W2_0.npy')
    elif kind=='object':
        buffer=io.BytesIO();np.save(buffer,np.array([[object()]],dtype=object),allow_pickle=True);members['W_0.npy']=buffer.getvalue()
    else:
        buffer=io.BytesIO();np.lib.format.write_array_header_1_0(buffer,{'descr':'<f8','fortran_order':False,'shape':(10**12,2)});members['W_0.npy']=buffer.getvalue()
    with zipfile.ZipFile(archive,'w') as z:
        for name,data in members.items():z.writestr(name,data)
    values=json.loads(meta.read_text());values['arrays_sha256']=hashlib.sha256(archive.read_bytes()).hexdigest();meta.write_text(json.dumps(values))
    with patch('numpy.load',side_effect=AssertionError('Unsafe dimensions reached np.load')):
        with pytest.raises(MultiomicsInputError):load_frozen_mofa(tmp_path)


def test_cancellation_and_changed_posterior_never_publish(tmp_path):
    model=small_model();views,pairs,specs=query(model);event=Event();event.set()
    with pytest.raises(RuntimeError):save_frozen_mofa(model,tmp_path,cancel_event=event)
    assert not list(tmp_path.iterdir())
    with pytest.raises(RuntimeError):infer_mofa_factors(model,views,pairs,specs,cancel_event=event)
    model.loading_second_moments['rna'].iloc[0,0]=-1
    with pytest.raises(MultiomicsInputError,match='moments'):infer_mofa_factors(model,views,pairs,specs)


def test_real_native_training_captures_moments_then_freezes_test_only_without_refit(tmp_path):
    _require_native();views,table,specs=paired_fixture(n=20,held=4)
    fitted=fit_mofa(views,table,specs,MofaOptions(factors=2,max_iterations=2000))
    model=build_frozen_mofa(fitted,specs,table)
    save_frozen_mofa(model,tmp_path);loaded=load_frozen_mofa(tmp_path)
    held=table[table.role=='test'];observed={v:m.loc[held.loc[held.view_id==v,'sample_id']] for v,m in views.items()}
    with patch('liquidbiopsy_agent.analysis.multiomics_factor_model.fit_mofa',side_effect=AssertionError('Inference must not fit')):
        inferred=infer_mofa_factors(loaded,observed,held,specs)
    assert inferred.factors.shape==(4,2) and inferred.factor_variance.gt(0).all().all()
    assert fitted.noise_precision and fitted.loading_second_moments
    assert loaded.training_pairs==tuple(fitted.factors.index)
    legacy=replace(fitted,loading_second_moments={},noise_precision={})
    with pytest.raises(MultiomicsInputError):build_frozen_mofa(legacy,specs,table)

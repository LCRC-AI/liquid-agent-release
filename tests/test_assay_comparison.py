from pathlib import Path
import json
import threading

import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis.assay_comparison import FILES, hashes, run_assay_comparison
from liquidbiopsy_agent.agent.privacy import summarize_artifact


def completed_pair(tmp_path):
    folders=[]
    for name in ('left','right'):
        root=tmp_path/name;root.mkdir();folders.append(root)
        frame=pd.DataFrame({'sample_id':['A','B','C'], 'F0':[1,2,5], 'F1':[5,7,2], 'F2':[8,2,7], 'F3':[2,9,1]})
        if name=='right':
            frame=frame.iloc[::-1].copy()
            frame[['F0','F1','F2','F3']]*=2
        frame.to_csv(root/'validated_matrix.csv',index=False)
        pd.DataFrame({'feature_id':['F0','F1','F2','F3'], 'log2FoldChange':[1,2,-1,0],
                      'padj':[.01,.02,.5,np.nan] if name=='left' else [.01,.5,.02,np.nan]}).to_csv(root/'differential_expression.csv',index=False)
        (root/'provenance.json').write_text(json.dumps({'manifest':{'assay':'cell-free-rna','value_kind':'raw_counts','contrast':['case','control']},'inputs':{'metadata':{'sha256':'same'}}}))
        (root/'model_diagnostics.json').write_text('{"model":"PyDESeq2","design":"~condition","contrast":["case","control"]}')
    return folders


def run(folders,out,mode,**kwargs):
    return run_assay_comparison(*map(str,folders),mode,str(out),hashes([p/f for p in folders for f in FILES]),**kwargs)


def test_all_samples_and_features_are_aligned_not_positional(tmp_path):
    folders=completed_pair(tmp_path); before=hashes([p/f for p in folders for f in FILES])
    result=run(folders,tmp_path/'matrix','matrix')
    metrics=json.loads((tmp_path/'matrix/comparison_summary.json').read_text())
    assert metrics['sample_count']==3 and metrics['shared_feature_count']==4 and metrics['matrix_cell_count']==9
    assert metrics['matched_pearson_mean']==pytest.approx(1)
    table=pd.read_csv(tmp_path/'matrix/matched_sample_metrics.csv')
    assert table.count_ratio.tolist()==[2,2,2]
    cross=pd.read_csv(tmp_path/'matrix/cross_sample_correlation.csv',index_col=0)
    assert np.diag(cross).tolist()==pytest.approx([1,1,1])
    assert not np.allclose(cross,1)
    assert all(Path(p).is_file() for p in result['generated_files'])
    assert hashes([p/f for p in folders for f in FILES])==before
    wire=summarize_artifact(tmp_path/'matrix/comparison_summary.json')
    assert wire['summary']['matrix_cell_count']==9
    assert 'sample_id' not in json.dumps(wire)


def test_de_overlap_uses_common_finite_universe(tmp_path):
    folders=completed_pair(tmp_path)
    run(folders,tmp_path/'de','de')
    summary=json.loads((tmp_path/'de/comparison_summary.json').read_text())
    assert summary['common_finite_test_count']==3
    assert summary['excluded_union_count']==1
    assert summary['overlap_count']==1 and summary['union_significant_count']==3
    assert summary['jaccard']==pytest.approx(1/3)
    assert summary['effect_spearman']==pytest.approx(1)
    d=pd.read_csv(tmp_path/'de/matched_differential_effects.csv')
    assert len(d)==4 and not d.loc[3,'included_in_common_test_universe']
    assert pd.isna(d.loc[3,'padj_left'])


@pytest.mark.parametrize('failure',['samples','metadata','duplicate','changed','cancelled'])
def test_invalid_or_interrupted_comparison_never_publishes(tmp_path,failure):
    folders=completed_pair(tmp_path); before=hashes([p/f for p in folders for f in FILES]);cancel=threading.Event()
    if failure=='samples':
        p=folders[1]/'validated_matrix.csv';p.write_text(p.read_text().replace('A,','D,'))
    if failure=='metadata':
        p=folders[1]/'provenance.json';p.write_text(p.read_text().replace('same','other'))
    if failure=='duplicate':
        p=folders[1]/'validated_matrix.csv';p.write_text(p.read_text().replace('B,','A,'))
    if failure=='cancelled':cancel.set()
    expected=before if failure=='changed' else hashes([p/f for p in folders for f in FILES])
    if failure=='changed':
        p=folders[0]/'model_diagnostics.json';p.write_text(p.read_text()+'\n')
    with pytest.raises((ValueError,RuntimeError)):
        run_assay_comparison(*map(str,folders),'matrix',str(tmp_path/'out'),expected,cancel_event=cancel)
    assert not (tmp_path/'out').exists()
    assert not list(tmp_path.glob('.partial-*'))


def test_registered_tasks_complete_and_are_not_runnable_after_rescan(tmp_path, monkeypatch):
    from liquidbiopsy_agent.analysis.assay_tables import assay_task_specs
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task
    monkeypatch.setenv('LIQUID_BIOPSY_DATA_ROOT', str(tmp_path))
    source=tmp_path/'source';source.mkdir()
    folders=completed_pair(source)
    (source/'metadata.csv').write_text('sample_id,condition\nA,case\nB,control\nC,control\n')
    for folder in folders:
        frame=pd.read_csv(folder/'validated_matrix.csv').set_index('sample_id').T
        frame.to_csv(source/f'{folder.name}.csv',index_label='feature_id')
        spec={'assay':'cell-free-rna','value_kind':'raw_counts','contrast':['case','control'],
              'independent_samples':True,'table':f'{folder.name}.csv','metadata':'metadata.csv','units':'counts'}
        manifest=source/f'{folder.name}.assay.json';manifest.write_text(json.dumps(spec))
        de=next(t for t in assay_task_specs(manifest,source) if t['key'].startswith('assay_de_'))
        inputs={role:{'sha256':hashes([source/name])[str(source/name)]}
                for role,name in [('table',spec['table']),('metadata','metadata.csv')]}
        (folder/'provenance.json').write_text(json.dumps({'manifest':spec,'inputs':inputs}))
        (folder/'assay_completion.json').write_text(json.dumps({'task_key':de['key']}))
    before=hashes([p/f for p in folders for f in FILES])
    profile=scan_project_profile(source)
    tasks=[t for t in plan_assistant_tasks(profile).tasks if '_compare_' in t.key]
    assert len(tasks)==2 and all(t.ready for t in tasks)
    for task in tasks:
        execute_assistant_task(task,profile=profile)
    resumed=plan_assistant_tasks(scan_project_profile(source))
    assert all(not next(t for t in resumed.tasks if t.key==old.key).ready for old in tasks)
    assert hashes([p/f for p in folders for f in FILES])==before


@pytest.mark.parametrize('problem',['duplicate_header','unknown_de_feature','design','direction'])
def test_mismatched_feature_or_model_contract_rejected(tmp_path,problem):
    folders=completed_pair(tmp_path)
    if problem=='duplicate_header':
        p=folders[1]/'validated_matrix.csv';p.write_text(p.read_text().replace('F1,','F0,'))
    elif problem=='unknown_de_feature':
        p=folders[1]/'differential_expression.csv';p.write_text(p.read_text().replace('F1,','unknown,'))
    else:
        p=folders[1]/'model_diagnostics.json';data=json.loads(p.read_text())
        data['design' if problem=='design' else 'contrast']='~batch+condition' if problem=='design' else ['control','case']
        p.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        run(folders,tmp_path/'bad','de')
    assert not (tmp_path/'bad').exists()


def test_constant_profile_has_no_invented_correlation(tmp_path):
    folders=completed_pair(tmp_path)
    for folder in folders:
        frame=pd.read_csv(folder/'validated_matrix.csv');frame.iloc[:,1:]=5
        frame.to_csv(folder/'validated_matrix.csv',index=False)
    run(folders,tmp_path/'constant','matrix')
    summary=json.loads((tmp_path/'constant/comparison_summary.json').read_text())
    assert summary['undefined_sample_correlations']==3
    assert summary['matched_pearson_mean'] is None

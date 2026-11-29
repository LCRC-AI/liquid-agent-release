"""Owned paired-model tasks, not biological or clinical validation."""
from pathlib import Path
import json
from threading import Event
import numpy as np
import pandas as pd
import pytest
from liquidbiopsy_agent.analysis.multiomics_task_adapter import MultiomicsManifest, stage_multiomics_contract, run_multiomics_task, multiomics_task_specs
from test_multiomics_supervised_integration import fixture


def source(root, method='multiomics_supervised_integration'):
    root.mkdir()
    views,pairs,_,labels=fixture(n=16,held=4)
    declarations={}
    for name,matrix in views.items():
        matrix.to_csv(root/(name+'.csv'),index_label='sample_id')
        declarations[name]={'file':name+'.csv','assay':name,'material':'cfRNA' if name=='rna' else 'cfDNA',
            'scale':'transformed','transform':'identity','qc_passed':True,'batch_reviewed':True,
            'review_provenance':'Explicit synthetic fixture; no real assay or clinical QC claim.'}
    pairs.to_csv(root/'pairing.csv',index=False)
    values={'method_id':method,'specimen_type':'plasma','views':declarations,'pairing':'pairing.csv',
        'source_kind':'synthetic_fixture','max_iterations':500,'components':2}
    if method=='multiomics_supervised_integration':
        full=pd.concat([labels,pd.Series(['A','B']*2,index=[f'p{i:02d}' for i in range(12,16)])])
        full.rename('label').to_csv(root/'labels.csv',index_label='pair_id')
        values.update(labels='labels.csv',design=[[0.,.2],[.2,0.]],keep_x={v:[3,3] for v in views})
    spec=MultiomicsManifest.model_validate_json(json.dumps(values))
    manifest=root/'input.method.json';manifest.write_text(spec.model_dump_json(indent=2))
    return spec,manifest


@pytest.mark.parametrize('method',['multiomics_factor_model','multiomics_supervised_integration'])
def test_owned_real_model_artifacts_source_unchanged_and_history(method,tmp_path):
    spec,original=source(tmp_path/'source',method)
    before={p.name:p.read_bytes() for p in original.parent.iterdir()}
    receipt=stage_multiomics_contract(original.parent,tmp_path/'owned',spec)
    assert not receipt['analysis_started']
    manifest=Path(receipt['manifest_path'])
    task=multiomics_task_specs(manifest,tmp_path/'owned')[0]
    assert task['ready']
    result=run_multiomics_task(**task['parameters'])
    output=Path(result['output_dir']);summary=json.loads((output/'summary.json').read_text())
    assert summary['training_pairs']==12 and summary['paired_rows']==16 and summary['view_count']==2
    assert (output/'qc.png').read_bytes().startswith(b'\x89PNG')
    assert (output/'.complete.json').is_file()
    arrays=np.load(output/'model_arrays.npz',allow_pickle=False)
    assert arrays['training_scores'].shape[0]==12
    if method=='multiomics_supervised_integration':
        assert summary['evaluation']['scope']=='held_out'
        assert summary['evaluation']['probabilities'] is False
        assert pd.read_csv(output/'predictions.csv').shape[0]==16
        assert summary['validation_level']=='V1'
    else:
        assert summary['validation_level']=='V2' and arrays['reconstruction_view_0'].shape[0]==12
        assert summary['evaluation']['scope']=='train_only_discovery'
    assert {p.name:p.read_bytes() for p in original.parent.iterdir()}==before
    with pytest.raises(ValueError,match='previous runs'):
        run_multiomics_task(**task['parameters'])


def test_unverified_qc_unknown_pairing_metadata_and_hash_block(tmp_path):
    spec,manifest=source(tmp_path/'source')
    body=spec.model_dump(mode='json');body['views']['rna']['qc_passed']=False
    with pytest.raises(ValueError,match='QC'):MultiomicsManifest.model_validate_json(json.dumps(body))
    receipt=stage_multiomics_contract(manifest.parent,tmp_path/'owned',spec)
    owned=Path(receipt['manifest_path']);values=json.loads(owned.read_text())
    (owned.parent/values['views']['rna']['file']).write_text('changed')
    assert not multiomics_task_specs(owned,tmp_path/'owned')[0]['ready']
    with pytest.raises(ValueError,match='SHA256'):run_multiomics_task(owned,tmp_path/'result')
    assert not (tmp_path/'result').exists()


def test_cancel_and_foreign_paths_no_partial_publication(tmp_path):
    spec,manifest=source(tmp_path/'source')
    event=Event();event.set()
    with pytest.raises(InterruptedError):stage_multiomics_contract(manifest.parent,tmp_path/'owned',spec,cancel_event=event)
    assert not list((tmp_path/'owned').rglob('*.method.json'))
    with pytest.raises(InterruptedError):run_multiomics_task(manifest,tmp_path/'result',cancel_event=event)
    assert not (tmp_path/'result').exists()
    body=spec.model_dump(mode='json');body['pairing']='../outside.csv'
    bad=MultiomicsManifest.model_validate_json(json.dumps(body))
    with pytest.raises(ValueError,match='relative'):stage_multiomics_contract(manifest.parent,tmp_path/'owned',bad)


def test_patient_role_leakage_rejected_without_merging(tmp_path):
    _,manifest=source(tmp_path/'source')
    table=pd.read_csv(manifest.parent/'pairing.csv');table.loc[table.role=='test','patient_id']='patient-0'
    table.to_csv(manifest.parent/'pairing.csv',index=False)
    with pytest.raises(ValueError,match='patient'):run_multiomics_task(manifest,tmp_path/'result')
    assert not (tmp_path/'result').exists()


def test_native_nonconvergence_not_published_as_product_completion(tmp_path):
    spec,manifest=source(tmp_path/'source','multiomics_factor_model')
    values=spec.model_dump(mode='json');values['max_iterations']=10
    manifest.write_text(json.dumps(values))
    with pytest.raises(RuntimeError,match='did not converge'):
        run_multiomics_task(manifest,tmp_path/'result')
    assert not (tmp_path/'result').exists()


def test_pair_identity_strings_preserve_leading_zeroes(tmp_path):
    from liquidbiopsy_agent.analysis.multiomics_task_adapter import _load,read_multiomics_manifest
    spec,manifest=source(tmp_path/'source','multiomics_factor_model')
    pairs=pd.read_csv(manifest.parent/'pairing.csv',dtype=str)
    pairs['patient_id']=pairs.patient_id.map(lambda value:'00'+value.split('-')[-1])
    pairs['draw_id']=pairs.draw_id.map(lambda value:'000'+value.split('-')[-1])
    pairs.to_csv(manifest.parent/'pairing.csv',index=False)
    _,resources,_=read_multiomics_manifest(manifest)
    _,_,_,paired,_=_load(resources,spec)
    assert paired.pairs.loc['p00','patient_id']=='000'
    assert paired.pairs.loc['p00','draw_id']=='0000'


def test_typed_task_executor_cache_integrity_and_cross_owner(tmp_path):
    from liquidbiopsy_agent.agent.assistant import scan_project_profile,plan_assistant_tasks,execute_assistant_task,_workflow_completion_status
    from liquidbiopsy_agent.agent.conversations import ConversationStore,conversation_scope
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
    from liquidbiopsy_agent.shell import ShellState
    spec,manifest=source(tmp_path/'source')
    before={p.name:p.read_bytes() for p in manifest.parent.iterdir()}
    manifest.unlink()
    with conversation_scope('multiomics-owner'):
        tool=ScientificTools(state=ShellState(active_path=str(manifest.parent)),graph=None,
            thread_id='multiomics-owner',emit=lambda _:None,cancel_event=Event())
        receipt=tool.call('configure_multiomics',{'contract':{**spec.model_dump(mode='json'),'view_order':list(spec.views)}})
        owner=ConversationStore().source_workspace('multiomics-owner',manifest.parent)
        assert Path(receipt['manifest_path']).is_relative_to(owner) and not tool.runs
        profile=scan_project_profile(manifest.parent)
        task=next(t for t in plan_assistant_tasks(profile,goal='Analyze the explicitly paired molecular views.').tasks if t.key.startswith('method_multiomics_'))
        result=execute_assistant_task(task,profile=profile,cancel_event=Event())
        assert verify_task_outputs(task.key,result)['status']=='pass'
        assert _workflow_completion_status(scan_project_profile(manifest.parent),task.key)=='complete'
        output=Path(result['output_dir']);(output/'loadings.csv').write_bytes((output/'loadings.csv').read_bytes()+b'\n')
        assert _workflow_completion_status(scan_project_profile(manifest.parent),task.key) is None
        tool.finalizing=True
        with pytest.raises(ValueError,match='finished'):
            tool.call('configure_multiomics',{'contract':{**spec.model_dump(mode='json'),'view_order':list(spec.views)}})
    with conversation_scope('unrelated-multiomics-owner'):
        assert not scan_project_profile(manifest.parent).scientific_method_completion_files
    before.pop('input.method.json')
    assert {p.name:p.read_bytes() for p in manifest.parent.iterdir()}==before


def test_training_only_tuning_freezes_selection_without_external_labels(tmp_path):
    spec,manifest=source(tmp_path/'source')
    values=spec.model_dump(mode='json')
    values.update(cv_folds=2,tuning_candidates=[{'design':[[0.,.2],[.2,0.]],'keep_x':{'rna':[2,2],'methylation':[2,2]}},
        {'design':[[0.,.5],[.5,0.]],'keep_x':{'rna':[3,3],'methylation':[3,3]}}])
    manifest.write_text(json.dumps(values))
    first=run_multiomics_task(manifest,tmp_path/'first')
    labels=pd.read_csv(manifest.parent/'labels.csv');held=labels.pair_id.isin(['p12','p13','p14','p15'])
    labels.loc[held,'label']=labels.loc[held,'label'].map({'A':'B','B':'A'})
    labels.to_csv(manifest.parent/'labels.csv',index=False)
    second=run_multiomics_task(manifest,tmp_path/'second')
    roots=[Path(result['output_dir']) for result in (first,second)]
    tuning=[json.loads((root/'tuning.json').read_text()) for root in roots]
    assert tuning[0]==tuning[1] and tuning[0]['held_out_test_labels_used'] is False
    for fold in tuning[0]['fold_audit']:
        assert not set(fold['train_patients']) & set(fold['held_patients'])
    assert (roots[0]/'loadings.csv').read_bytes()==(roots[1]/'loadings.csv').read_bytes()
    assert (roots[0]/'predictions.csv').read_bytes()==(roots[1]/'predictions.csv').read_bytes()
    assert (roots[0]/'frozen_prediction.json').is_file()


def test_multimodal_method_summary_and_configuration_keep_private_records_local(tmp_path):
    from liquidbiopsy_agent.agent.privacy import summarize_artifact,PrivacyGateway
    path=tmp_path/'summary.json'
    path.write_text(json.dumps({'method_id':'multiomics_supervised_integration','validation_level':'V1',
        'source_kind':'synthetic_fixture','training_pairs':12,'paired_rows':16,'view_count':2,'component_count':2,
        'evaluation':{'scope':'held_out','accuracy':.75,'balanced_accuracy':.75,'classes_with_labels':['private-diagnosis']},
        'diagnostics':{'private-patient':'private raw feature'},'parameters':{'labels':'private-labels'}}))
    safe=summarize_artifact(path)
    assert safe['summary']['evaluation']['accuracy']==.75 and safe['summary']['synthetic_engineering_only']
    assert 'private-' not in json.dumps(safe)
    result=PrivacyGateway().tool_result('configure_multiomics',{'manifest_path':str(path),'input_sha256':{'private-patient':'secret'}},artifacts=[])
    assert result['configuration_updated'] and 'private-' not in json.dumps(result) and str(path) not in json.dumps(result)


def test_branch_specific_options_are_not_silently_ignored(tmp_path):
    spec,_=source(tmp_path/'source','multiomics_factor_model')
    values=spec.model_dump(mode='json');values['scale_features']=True
    with pytest.raises(ValueError,match='MOFA'):
        MultiomicsManifest.model_validate_json(json.dumps(values))

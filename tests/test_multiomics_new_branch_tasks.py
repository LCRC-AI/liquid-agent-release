"""Product publication and safe aggregate contracts for the two scoped extensions."""
import hashlib
import json
from pathlib import Path
from threading import Event
import pandas as pd
import pytest
from liquidbiopsy_agent.analysis.multiomics_task_adapter import MultiomicsManifest, multiomics_task_specs, run_multiomics_task
from test_multiomics_task_integration import source


def branch_source(tmp_path, method, **changes):
    spec,manifest=source(tmp_path/'source',method)
    spec=MultiomicsManifest.model_validate({**spec.model_dump(),**changes})
    manifest.write_text(spec.model_dump_json())
    return spec,manifest


@pytest.mark.parametrize('method,changes',[
    ('multiomics_factor_model',{'infer_heldout_factors':True}),
    ('multiomics_supervised_integration',{'prediction_vote':'training_correlation_weighted'}),
])
def test_new_options_bind_task_identity_and_do_not_alias_prior_cache(tmp_path,method,changes):
    spec,manifest=source(tmp_path/'source',method)
    old=multiomics_task_specs(manifest,manifest.parent)[0]['key']
    manifest.write_text(MultiomicsManifest.model_validate({**spec.model_dump(),**changes}).model_dump_json())
    task=multiomics_task_specs(manifest,manifest.parent)[0]
    assert task['ready'] and task['key']!=old


def test_heldout_mofa_product_archive_reports_and_missing_whole_query_view(tmp_path):
    spec,manifest=branch_source(tmp_path,'multiomics_factor_model',infer_heldout_factors=True)
    pairing=pd.read_csv(manifest.parent/'pairing.csv')
    # An unmeasured held-out block stays absent; retain the other view's subjects.
    pairing=pairing.loc[~((pairing.role!='train')&(pairing.view_id=='methylation'))]
    pairing.to_csv(manifest.parent/'pairing.csv',index=False)
    # Matrices cannot include unregistered samples under the existing pairing contract.
    for v in spec.views:
        p=manifest.parent/(v+'.csv');matrix=pd.read_csv(p)
        matrix.loc[matrix.sample_id.isin(pairing.loc[pairing.view_id==v,'sample_id'])].to_csv(p,index=False)
    assert multiomics_task_specs(manifest,manifest.parent)[0]['ready']
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in manifest.parent.iterdir()}
    result=run_multiomics_task(manifest,tmp_path/'result')
    out=Path(result['output_dir']);summary=json.loads((out/'summary.json').read_text())
    assert summary['validation_level']=='V1'
    assert summary['evaluation']['scope']=='train_with_frozen_held_out_factors'
    assert summary['evaluation']['model_updated_on_heldout'] is False
    assert summary['evaluation']['held_out_pairs']==4
    assert len(pd.read_csv(out/'heldout_factors.csv'))==4
    header=(out/'heldout_observation_qc.csv').read_text().splitlines()[0].split(',')
    assert header[0]=='pair_id' and len(header)==len(set(header))
    assert 'held_out_factor_inference' not in summary['diagnostics']['pending']
    assert (out/'heldout_factors.png').read_bytes().startswith(b'\x89PNG')
    assert (out/'frozen_mofa.json').is_file() and (out/'frozen_mofa.npz').is_file()
    assert 'Frozen held-out factors' in (out/'report.md').read_text()
    assert {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in manifest.parent.iterdir()}==before


def test_frozen_option_requires_actual_heldout_roles_before_run(tmp_path):
    _,manifest=branch_source(tmp_path,'multiomics_factor_model',infer_heldout_factors=True)
    p=manifest.parent/'pairing.csv';table=pd.read_csv(p);table['role']='train';table.to_csv(p,index=False)
    assert not multiomics_task_specs(manifest,manifest.parent)[0]['ready']
    with pytest.raises(ValueError,match='explicitly held-out'):run_multiomics_task(manifest,tmp_path/'result')
    assert not (tmp_path/'result').exists()


def test_diablo_weighted_product_persists_training_rule_and_scope(tmp_path):
    _,manifest=branch_source(tmp_path,'multiomics_supervised_integration',prediction_vote='training_correlation_weighted')
    result=run_multiomics_task(manifest,tmp_path/'result')
    out=Path(result['output_dir']);summary=json.loads((out/'summary.json').read_text())
    archive=json.loads((out/'frozen_prediction.json').read_text())
    assert summary['validation_level']=='V1' and summary['prediction_vote']=='training_correlation_weighted'
    assert archive['prediction_vote']=='training_correlation_weighted'
    assert set(archive['training_vote_weights'])=={'rna','methylation'}
    from liquidbiopsy_agent.agent.privacy import scientific_method_summary
    confusion = pd.read_csv(out/'confusion.csv', index_col=0)
    expected_correct = sum(confusion.loc[label, label] for label in confusion.index)
    evaluation = scientific_method_summary(summary)['evaluation']
    assert evaluation['evaluated_pairs'] == confusion.to_numpy().sum()
    assert evaluation['correct_count'] == expected_correct
    assert len(pd.read_csv(out/'predictions.csv'))==16
    assert json.loads((out/'.complete.json').read_text())['adapter_version']==4


def test_diablo_blank_heldout_block_stays_out_of_workspace_catalog_and_plan(tmp_path):
    from liquidbiopsy_agent.agent.assistant import plan_assistant_tasks, scan_project_profile
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.shell import ShellState

    spec, manifest = source(tmp_path / 'source')
    pairing = pd.read_csv(manifest.parent / spec.pairing)
    heldout_sample = pairing.loc[(pairing.role == 'test') & (pairing.view_id == 'rna'), 'sample_id'].iloc[0]
    matrix_path = manifest.parent / spec.views['rna'].file
    matrix = pd.read_csv(matrix_path)
    matrix.loc[matrix.sample_id == heldout_sample, matrix.columns[1:]] = float('nan')
    matrix.to_csv(matrix_path, index=False)
    manifest.unlink()

    thread_id = 'diablo-blank-heldout-block'
    with conversation_scope(thread_id):
        tool = ScientificTools(state=ShellState(active_path=str(manifest.parent)), graph=None,
                               thread_id=thread_id, emit=lambda _: None, cancel_event=Event())
        tool.call('configure_multiomics', {'contract': {**spec.model_dump(mode='json'), 'view_order': list(spec.views)}})
        inspection = tool.call('inspect_workspace', {})
        diagnostic, = inspection['evidence']['scientific_method_contracts']
        assert diagnostic['status'] == 'invalid'
        assert diagnostic['execution_ready'] is False and 'task_key' not in diagnostic
        assert 'feature or view missingness' in diagnostic['error']
        from liquidbiopsy_agent.agent.privacy import workspace_summary
        safe_diagnostic, = workspace_summary(inspection['evidence'])['scientific_method_diagnostics']
        assert safe_diagnostic['diagnostic_code'] == 'multiomics_incomplete_views'
        assert 'missing measurements' in safe_diagnostic['explanation']
        assert heldout_sample not in json.dumps(safe_diagnostic)
        assert not any(task['key'].startswith('method_multiomics_') for task in inspection['tasks'])

        profile = scan_project_profile(manifest.parent)
        plan = plan_assistant_tasks(profile, goal='Run DIABLO on the declared paired assays.')
        assert not any(step.task_key.startswith('method_multiomics_') for step in plan.workflow_steps)
        assert not tool.runs

    pairing_path = manifest.parent / spec.pairing
    bad_pairing = pd.read_csv(pairing_path)
    bad_pairing.loc[0, 'view_id'] = 'private-canary-unknown-view'
    bad_pairing.to_csv(pairing_path, index=False)
    with conversation_scope('diablo-wrong-view-key'):
        tool = ScientificTools(state=ShellState(active_path=str(manifest.parent)), graph=None,
                               thread_id='diablo-wrong-view-key', emit=lambda _: None, cancel_event=Event())
        tool.call('configure_multiomics', {'contract': {**spec.model_dump(mode='json'), 'view_order': list(spec.views)}})
        diagnostics = workspace_summary(tool.call('inspect_workspace', {})['evidence'])['scientific_method_diagnostics']
        assert any(item['diagnostic_code'] == 'multiomics_unknown_view_ids' for item in diagnostics)
        assert 'private-canary' not in json.dumps(diagnostics)


@pytest.mark.parametrize('method,changes',[
    ('multiomics_factor_model',{'prediction_vote':'training_correlation_weighted'}),
    ('multiomics_supervised_integration',{'infer_heldout_factors':True}),
    ('multiomics_factor_model',{'likelihood':'poisson'}),
    ('multiomics_supervised_integration',{'prediction_distance':'mahalanobis'}),
])
def test_unimplemented_or_cross_method_options_not_exposed(tmp_path,method,changes):
    spec,_=source(tmp_path/'source',method)
    with pytest.raises(ValueError):MultiomicsManifest.model_validate({**spec.model_dump(),**changes})


def test_safe_heldout_summary_keeps_aggregate_and_withholds_ids_and_parameters():
    from liquidbiopsy_agent.agent.privacy import scientific_method_summary
    safe=scientific_method_summary({'method_id':'multiomics_factor_model','validation_level':'V1',
        'training_pairs':26,'view_count':2,'paired_rows':35,'component_count':2,
        'infer_heldout_factors':True,'evaluation':{'scope':'train_with_frozen_held_out_factors',
            'held_out_pairs':9,'model_updated_on_heldout':False,'private-patient':'secret'},
        'diagnostics':{'frozen_inference':{'private-label':'secret'},'noise_precision':[123.456]}})
    assert safe['evaluation_scope']=='train_with_frozen_held_out_factors'
    assert safe['evaluation']['held_out_pairs']==9 and safe['evaluation']['model_updated_on_heldout'] is False
    assert safe['infer_heldout_factors'] is True
    assert 'private-' not in json.dumps(safe) and '123.456' not in json.dumps(safe)


def test_openswath_safe_summary_does_not_inherit_converter_reference_claim():
    from liquidbiopsy_agent.agent.privacy import scientific_method_summary
    safe=scientific_method_summary({'method_id':'proteomics_feature_statistics','validation_level':'V1',
        'conversion':{'profile':'dia_openswath','private-run':'secret'},'diagnostics':{'branch':'paired'}})
    assert safe['conversion_profile']=='dia_openswath'
    assert 'outside those earlier converter references' in safe['interpretation_scope']
    assert 'private-run' not in json.dumps(safe)

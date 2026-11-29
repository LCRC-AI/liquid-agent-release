import json
from pathlib import Path
import threading
import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis.prediction_study import load_study, run_prediction_study, score_predictions, _threshold


def study(tmp_path):
    rng=np.random.default_rng(45)
    for split,n in [('train',30),('validation',12)]:
        ids=[f'{split}-{i}' for i in range(n)]
        y=np.arange(n)%2
        x=rng.normal(size=(n,6));x[:,0]+=y*1.5
        data=pd.DataFrame(x,columns=[f'f{i}' for i in range(6)])
        data.insert(0,'sample_id',ids);data.to_csv(tmp_path/f'{split}.csv',index=False)
        pd.DataFrame({'sample_id':ids,'patient_id':ids,'label':y}).to_csv(tmp_path/f'{split}_meta.csv',index=False)
    spec={'assay':'small-rna','value_kind':'log_abundance','train_features':'train.csv',
          'validation_features':'validation.csv','train_metadata':'train_meta.csv',
          'validation_metadata':'validation_meta.csv','models':['logistic'], 'max_features':3,
          'split_description':'Synthetic independent train and validation partitions for a regression test.',
          'preprocessing_provenance':'Synthetic numeric features with no upstream cohort-fitted transforms.',
          'limitations':['Synthetic software test, not biological evidence.']}
    p=tmp_path/'study.prediction.json';p.write_text(json.dumps(spec));return p


def test_patient_leakage_is_rejected(tmp_path):
    p=study(tmp_path)
    m=pd.read_csv(tmp_path/'validation_meta.csv');m.loc[0,'patient_id']='train-0'
    m.to_csv(tmp_path/'validation_meta.csv',index=False)
    with pytest.raises(ValueError,match='overlap'):load_study(p)


def test_train_selection_does_not_depend_on_validation_labels(tmp_path):
    p=study(tmp_path)
    a=run_prediction_study(p,tmp_path/'a')
    metadata=pd.read_csv(tmp_path/'validation_meta.csv');metadata['label']=1-metadata['label']
    metadata.to_csv(tmp_path/'validation_meta.csv',index=False)
    b=run_prediction_study(p,tmp_path/'b')
    left=json.loads((tmp_path/'a/frozen_training.json').read_text())
    right=json.loads((tmp_path/'b/frozen_training.json').read_text())
    assert left['chosen_model']==right['chosen_model']
    assert left['selection'][0]['parameters']==right['selection'][0]['parameters']
    assert left['selection'][0]['threshold']==right['selection'][0]['threshold']
    pd.testing.assert_frame_equal(pd.read_csv(tmp_path/'a/validation_predictions.csv'),pd.read_csv(tmp_path/'b/validation_predictions.csv'))
    assert a['summary']['model_results'][0]['auroc'] == pytest.approx(1-b['summary']['model_results'][0]['auroc'])


def test_rejects_silent_sample_loss(tmp_path):
    p=study(tmp_path)
    m=pd.read_csv(tmp_path/'train_meta.csv').iloc[1:];m.to_csv(tmp_path/'train_meta.csv',index=False)
    with pytest.raises(ValueError,match='match exactly'):load_study(p)


def test_threshold_uses_tie_safe_negative_rule():
    y=np.array([0,0,0,0,1,1]);p=np.array([.1,.2,.2,.8,.4,.9])
    threshold=_threshold(y,p,.75)
    assert np.mean(p[y==0]<threshold)>=.75
    assert score_predictions(y,p,threshold)['sensitivity']==1


def test_cancelled_study_does_not_publish(tmp_path):
    p=study(tmp_path);cancel=threading.Event();cancel.set()
    with pytest.raises(InterruptedError):run_prediction_study(p,tmp_path/'result',cancel_event=cancel)
    assert not (tmp_path/'result').exists()


def test_torch_probe_scaler_fits_only_training_rows(tmp_path, monkeypatch):
    torch = pytest.importorskip('torch')
    from sklearn.preprocessing import StandardScaler
    from sklearn.model_selection import train_test_split
    from liquidbiopsy_agent.analysis.cfdna_analysis import _fit_torch_linear_probe
    x = np.arange(120, dtype=float).reshape(30, 4) ** 2
    labels = pd.Series(['case', 'control'] * 15)
    expected, _, _, _ = train_test_split(x, np.arange(30) % 2,
                                         test_size=.2, random_state=42, stratify=labels)
    original = StandardScaler.fit
    observed = []
    def capture(self, values, *args, **kwargs):
        observed.append(np.asarray(values).copy())
        return original(self, values, *args, **kwargs)
    class StopAfterScaling(Exception):
        pass
    def stop(*args, **kwargs):
        raise StopAfterScaling()
    monkeypatch.setattr(StandardScaler, 'fit', capture)
    monkeypatch.setattr(torch, 'device', stop)
    with pytest.raises(StopAfterScaling):
        _fit_torch_linear_probe(x, labels, output_dir=tmp_path)
    assert len(observed) == 1
    np.testing.assert_array_equal(observed[0], expected)
    assert len(observed[0]) < len(x)


def test_paired_study_comparison_requires_unchanged_predictions(tmp_path):
    from liquidbiopsy_agent.analysis.prediction_study import compare_prediction_studies
    p = study(tmp_path)
    run_prediction_study(p, tmp_path/'first')
    summary = tmp_path/'first/prediction_study_summary.json'
    result = compare_prediction_studies([p,p], [summary,summary], tmp_path/'paired')
    difference = result['summary']['paired_differences'][0]
    assert difference['auroc_difference'] == 0
    assert difference['ci95_low'] == difference['ci95_high'] == 0
    predictions = tmp_path/'first/validation_predictions.csv'
    table = pd.read_csv(predictions); table.loc[0,'logistic'] = .123
    table.to_csv(predictions,index=False)
    with pytest.raises(ValueError,match='predictions changed'):
        compare_prediction_studies([p,p], [summary,summary], tmp_path/'changed')
    assert not (tmp_path/'changed').exists()


def test_agent_comparison_figures_can_be_published_in_source_report(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    from liquidbiopsy_agent.agent.privacy import artifact_id
    from liquidbiopsy_agent.shell import ShellState
    monkeypatch.setenv('LIQUIDBIOPSY_CONFIG_DIR',str(tmp_path/'config'))
    monkeypatch.setenv('LIQUID_BIOPSY_TASK_STATE_ROOT',str(tmp_path/'state'))
    monkeypatch.setenv('LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT',str(tmp_path/'outputs'))
    raw=tmp_path/'data';raw.mkdir();first=study(raw)
    second=raw/'alternative.json';spec=json.loads(first.read_text());spec['max_features']=2
    second.write_text(json.dumps(spec))
    with conversation_scope('comparison-test'):
        bridge=ScientificTools(state=ShellState(active_path=str(raw)),graph=None,thread_id='comparison-test',
                               emit=lambda _:None,cancel_event=threading.Event())
        runs=[bridge.call('run_prediction_study',{'manifest':p.name}) for p in [first,second]]
        refs=[artifact_id(r['summary_path']) for r in runs]
        wrong=bridge.call('compare_prediction_studies',{'studies':[
            {'manifest':first.name,'summary_artifact':refs[1]},
            {'manifest':second.name,'summary_artifact':refs[0]}]})
        assert wrong['completion_status']=='input_correction_required'
        assert wrong['generated_files']==[]
        result=bridge.call('compare_prediction_studies',{'studies':[
            {'manifest':p.name,'summary_artifact':ref} for p,ref in zip([first,second],refs)]})
        figures=[f for f in result['generated_files'] if f.endswith('.png')]
        report=bridge.call('publish_report',{'title':'Paired feature-set study',
            'findings':['Two training-selected pipelines were compared on identical held-out samples.'],
            'limitations':['Synthetic software verification, not clinical evidence.'],
            'artifact_ids':[artifact_id(f) for f in figures]})
        assert '![' in Path(report['report_path']).read_text()


def test_prediction_contract_precedes_legacy_metadata_signal_guess(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway
    from liquidbiopsy_agent.shell import ShellState
    p=study(tmp_path)
    bridge=ScientificTools(state=ShellState(active_path=str(tmp_path)),graph=None,thread_id='inspect-study',
                           emit=lambda _:None,cancel_event=threading.Event())
    def forbidden_catalog(*args):
        raise AssertionError('Explicit study must not fall through to metadata/CNV guessing.')
    monkeypatch.setattr(bridge,'_catalog',forbidden_catalog)
    result=bridge.call('inspect_workspace',{})
    assert result['tasks']==[] and result['prediction_tools_available']
    gateway=PrivacyGateway();wire=gateway.tool_result('inspect_workspace',result,artifacts=set())
    contract=wire['prediction_studies'][0]
    assert contract['assay']=='small-rna'
    assert contract['train_samples']==30 and contract['validation_samples']==12
    assert gateway.resolve(contract['manifest'])==p.name
    assert str(tmp_path) not in json.dumps(wire)


def test_prediction_only_contract_is_inspectable_without_a_generic_plan_key(tmp_path):
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.shell import ShellState
    p=study(tmp_path)
    state=ShellState(active_path=str(tmp_path))
    bridge=ScientificTools(state=state,graph=None,thread_id='prediction-planning-contract',
                           emit=lambda _:None,cancel_event=threading.Event())
    inspected=bridge.call('inspect_prediction_study',{'manifest':p.name})
    assert inspected['validated'] and not inspected['analysis_started']
    assert inspected['independent_patients_confirmed'] is False
    with pytest.raises(ValueError,match='available catalog'):
        bridge.call('propose_plan',{'task_keys':['prediction_study'],
                                  'rationale':'Planning only; fitting is not authorized.'})
    assert state.assistant_plan is None
    assert bridge.runs==[] and not bridge.artifacts


def test_restored_prediction_summary_exposes_selected_metrics_without_patient_rows(tmp_path):
    from liquidbiopsy_agent.agent.privacy import summarize_artifact
    p=study(tmp_path)
    result=run_prediction_study(p,tmp_path/'completed')
    summary_path=Path(result['summary_path'])
    payload=summarize_artifact(summary_path)['summary']
    assert payload['selected_model_metrics']['model']=='logistic'
    assert payload['selected_model_metrics']['specificity']==result['summary']['model_results'][0]['specificity']
    assert payload['prediction_integrity']=='frozen_probability_hash_matches'
    serialized=json.dumps(payload)
    assert 'validation-0' not in serialized and 'sample_id' not in serialized
    # A changed frozen prediction must not be presented as verified performance.
    predictions=summary_path.parent/'validation_predictions.csv'
    table=pd.read_csv(predictions);table.loc[0,'logistic']=.12345;table.to_csv(predictions,index=False)
    changed=summarize_artifact(summary_path)['summary']
    assert changed['prediction_integrity']=='changed'
    assert changed['metrics_withheld'] is True
    assert 'model_metrics' not in changed


def test_invalid_prediction_contract_reports_safe_category_and_valid_alternative(tmp_path):
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway
    from liquidbiopsy_agent.shell import ShellState
    p=study(tmp_path)
    good=tmp_path/'corrected.json';spec=json.loads(p.read_text())
    good_meta=tmp_path/'corrected_validation.csv'
    good_meta.write_bytes((tmp_path/'validation_meta.csv').read_bytes())
    good.write_text(json.dumps({**spec,'validation_metadata':good_meta.name}))
    meta=pd.read_csv(tmp_path/'validation_meta.csv');meta.loc[0,'patient_id']='train-0'
    meta.to_csv(tmp_path/'validation_meta.csv',index=False)
    bridge=ScientificTools(state=ShellState(active_path=str(tmp_path)),graph=None,thread_id='validation-feedback',
                           emit=lambda _:None,cancel_event=threading.Event())
    gateway=PrivacyGateway()
    failed=bridge.call('run_prediction_study',{'manifest':p.name})
    wire=gateway.tool_result('run_prediction_study',failed,artifacts=set())
    assert wire['completion_status']=='input_correction_required'
    assert wire['validation_issue']=='patient_overlap_between_partitions'
    assert 'train-0' not in json.dumps(wire) and not bridge.runs
    inspected=bridge.call('inspect_prediction_study',{'manifest':good.name})
    wire=gateway.tool_result('inspect_prediction_study',inspected,artifacts=set())
    assert wire['validated'] is True and wire['analysis_started'] is False
    assert 'no model was fitted' in wire['next_action']


def test_prediction_discovery_preserves_colocated_assay_plan_and_execution(tmp_path):
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway
    from liquidbiopsy_agent.agent.conversations import conversation_scope
    from liquidbiopsy_agent.shell import ShellState
    from liquidbiopsy_agent.agent.langgraph_runtime import get_liquid_agent_runtime
    raw = tmp_path / 'mixed'; raw.mkdir(); study(raw)
    pd.DataFrame({'sample_id': ['q1', 'q2'], 'cell_count': [0, 8], 'volume_ml': [7.5, 7.5]}).to_csv(raw/'ctc.csv', index=False)
    (raw/'ctc.assay.json').write_text(json.dumps({'version': 1, 'assay': 'circulating-tumour-cells',
        'value_kind': 'cell_counts', 'table': 'ctc.csv', 'units': 'cells', 'synthetic': True}))
    with conversation_scope('mixed-regression'):
        bridge = ScientificTools(state=ShellState(active_path=str(raw)), graph=get_liquid_agent_runtime(),
            thread_id='mixed-regression', emit=lambda _: None, cancel_event=threading.Event())
        result = bridge.call('inspect_workspace', {})
        ready = [t for t in result['tasks'] if t['ready'] and t['key'].startswith('assay_')]
        assert ready, 'Adding a prediction contract must not hide an existing assay task.'
        wire = PrivacyGateway().tool_result('inspect_workspace', result, artifacts=set())
        assert wire['prediction_studies'] and wire['tasks']
        bridge.call('propose_plan', {'task_keys': [ready[0]['key']], 'goal': 'Quantify the existing CTC assay.',
                                    'rationale': 'The explicit CTC input remains available alongside the prediction study.'})
        completed = bridge.call('run_analysis', {'task_key': ready[0]['key']})
        assert bridge.runs and completed


@pytest.mark.parametrize('name,args', [
    ('run_prediction_study', {}),
    ('compare_prediction_studies', {'studies': [
        {'summary_artifact': 'artifact:1234567890123456'},
        {'summary_artifact': 'artifact:abcdef1234567890'}]})])
def test_new_prediction_tools_share_existing_scientific_job_limit(name, args):
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.shell import ShellState
    bridge = ScientificTools(state=ShellState(), graph=None, thread_id='job-budget',
        emit=lambda _: None, cancel_event=threading.Event())
    bridge.runs = [{} for _ in range(6)]
    with pytest.raises(ValueError, match='Six scientific jobs'):
        bridge.call(name, args)


def test_prediction_figure_roles_and_report_captions_cannot_be_swapped(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.privacy import artifact_metadata, artifact_id
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.shell import ShellState
    monkeypatch.setenv('LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT', str(tmp_path / 'outputs'))
    source = tmp_path / 'source'
    source.mkdir()
    with conversation_scope('figure-captions'):
        root = ConversationStore().source_workspace('figure-captions', source)
        folder = root / 'analysis' / 'prediction-test'
        result = run_prediction_study(study(source), folder)
        captions = {'roc': 'Frozen validation ROC', 'precision_recall': 'Frozen validation precision–recall',
                    'calibration': 'Frozen validation calibration'}
        for stem, caption in captions.items():
            for extension in ('png', 'svg'):
                metadata = artifact_metadata(folder / f'{stem}.{extension}')
                assert metadata['role'] == caption
                assert metadata['canonical_caption'] == caption
        tool = ScientificTools(state=ShellState(active_path=str(source)), graph=None,
                               thread_id='figure-captions', emit=lambda e: None,
                               cancel_event=threading.Event(), artifacts=result['generated_files'])
        ids = {stem: artifact_id(str(folder / f'{stem}.png')) for stem in captions}
        report = tool.call('publish_report', {'title': 'Frozen study', 'findings': ['Synthetic fixture.'],
            'limitations': ['Not clinical evidence.'], 'artifact_ids': list(ids.values()),
            'artifact_labels': {ids['roc']: 'Calibration figure', ids['calibration']: 'ROC figure'}})
        text = Path(report['report_path']).read_text()
        for stem, caption in captions.items():
            assert f'![{caption}]({folder / (stem + ".png")})' in text
        assert '### Calibration figure' not in text
        assert '### ROC figure' not in text

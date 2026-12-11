"""Owned task and permission regressions; synthetic V1, no real-library claim."""
import hashlib
import json
from pathlib import Path
import threading
import pytest
from liquidbiopsy_agent.analysis.cfrna_peak_task_adapter import PeakConfiguration, stage_peak_contract, run_peak_task
from liquidbiopsy_agent.analysis.method_dispatch import method_task_specs, write_method_completion, method_completion_valid
from liquidbiopsy_agent.agent.privacy import summarize_artifact, PrivacyGateway
from test_cfrna_peak_calling import fixture_manifest


def staged(tmp_path):
    manifest, data = fixture_manifest(tmp_path)
    for key in ('reference_table_sha256','fasta_sha256'):
        data.pop(key)
    for sample in data['samples']:
        sample.pop('input_sha256')
    config = PeakConfiguration.model_validate_json(json.dumps(data))
    root = tmp_path / 'owned'
    result = stage_peak_contract(manifest.parent, root, config)
    return root, Path(result['manifest_path']), result, manifest


def test_controller_hashes_snapshot_and_never_executes(tmp_path):
    root, manifest, result, original = staged(tmp_path)
    assert result['analysis_started'] is False
    assert manifest.is_relative_to(root)
    assert not (root/'analysis').exists()
    frozen = json.loads(manifest.read_text())
    assert frozen['fasta_sha256'] == hashlib.sha256((original.parent/'reference.fa').read_bytes()).hexdigest()
    assert frozen['samples'][0]['patient_id'] == 'train'
    assert (original.parent/'train.tsv').is_file()


def test_existing_executor_artifacts_and_integrity_cache(tmp_path):
    root, manifest, _, _ = staged(tmp_path)
    task = method_task_specs(manifest, root)[0]
    assert task['ready'] and task['key'].startswith('method_peak_')
    output = run_peak_task(**task['parameters'])
    write_method_completion(task['key'], output, manifest_path=manifest, workspace=root)
    receipt = Path(output['output_dir'])/'method_completion.json'
    assert method_completion_valid(receipt, task['key'], root)
    assert not method_completion_valid(receipt, task['key'], tmp_path/'another-owner')
    before = (receipt.parent/'counts.csv').read_bytes()
    with pytest.raises(FileExistsError):
        run_peak_task(**task['parameters'])
    assert (receipt.parent/'counts.csv').read_bytes() == before
    frozen_input = manifest.parent / json.loads(manifest.read_text())['samples'][0]['input']
    original_input = frozen_input.read_bytes()
    frozen_input.chmod(0o600)
    frozen_input.write_bytes(original_input + b'\n')
    assert not method_completion_valid(receipt, task['key'], root)
    frozen_input.write_bytes(original_input)
    assert method_completion_valid(receipt, task['key'], root)
    (receipt.parent/'counts.csv').write_text('tampered')
    assert not method_completion_valid(receipt, task['key'], root)


def test_changed_input_and_source_alias_are_blocked(tmp_path):
    root, manifest, _, _ = staged(tmp_path)
    data = json.loads(manifest.read_text())
    (manifest.parent/data['samples'][0]['input']).write_text('changed')
    task = method_task_specs(manifest, root)[0]
    assert not task['ready'] and 'SHA256' in task['rationale']


def test_unknown_descriptive_patient_kept_unknown_and_supervised_blocked(tmp_path):
    manifest, data = fixture_manifest(tmp_path)
    data['purpose'] = 'descriptive_all_samples'
    for sample in data['samples']:
        sample.update(patient_id=None, role='descriptive')
        sample.pop('input_sha256')
    config = PeakConfiguration.model_validate_json(json.dumps(data))
    result = stage_peak_contract(manifest.parent, tmp_path/'owned', config)
    assert all(s['patient_id'] is None for s in json.loads(Path(result['manifest_path']).read_text())['samples'])
    data['purpose'] = 'supervised_train_discovery'
    with pytest.raises(ValueError, match='patient'):
        PeakConfiguration.model_validate_json(json.dumps(data))


def test_cancelled_configuration_and_execution_leave_no_completion(tmp_path):
    manifest, data = fixture_manifest(tmp_path)
    event = threading.Event(); event.set()
    config = PeakConfiguration.model_validate_json(json.dumps(data))
    with pytest.raises(InterruptedError):
        stage_peak_contract(manifest.parent, tmp_path/'owned', config, cancel_event=event)
    assert not list((tmp_path/'owned').rglob('*.method.json'))
    with pytest.raises(InterruptedError):
        run_peak_task(manifest, tmp_path/'output', cancel_event=event)
    assert not (tmp_path/'output').exists()


def test_cnn_manifest_cannot_grant_product_weight_rights(tmp_path):
    path = tmp_path/'cnn.method.json'
    path.write_text(json.dumps({'method_id':'cfrna_peak_cnn','research_permission_confirmed':True}))
    task = method_task_specs(path, tmp_path)[0]
    assert not task['ready'] and task['parameters'] == {}
    assert 'rights' in task['rationale'] and 'class' in task['rationale']


def test_peak_summary_and_configuration_exclude_patient_records(tmp_path):
    path = tmp_path/'summary.json'
    path.write_text(json.dumps({'method_id':'cfrna_peak_calling','validation_level':'V1',
        'sample_count':2,'consensus_regions':3,'reference_transcripts':10,'discovery_samples':['private-patient'],
        'input_hashes':{'private-read':'secret'},'em':{'private-patient':{'objective':[1,2]}}}))
    result = summarize_artifact(path)
    assert result['summary']['discovery_sample_count'] == 1
    assert 'private-' not in json.dumps(result) and 'secret' not in json.dumps(result)
    wire = PrivacyGateway().tool_result('configure_cfrna_peaks', {'manifest_path':str(path)}, artifacts=[])
    assert wire['configuration_updated'] is True and str(path) not in json.dumps(wire)


@pytest.mark.parametrize('strategy', ['already_unit_assigned', 'clam_source_window_2525d38_v2'])
def test_source_core_summary_exposes_scope_without_assignment_records(tmp_path, strategy):
    path = tmp_path / 'summary.json'
    secret = 'source-core-private-canary'
    path.write_text(json.dumps({
        'method_id': 'cfrna_peak_calling', 'validation_level': 'V1',
        'algorithm_profile': 'cfpeak_source_core_2525d38_v2',
        'assignment_strategy': strategy, 'source_kind': 'observed_assay',
        'sample_count': 2, 'consensus_regions': 3,
        'discovery_samples': [secret], 'input_sha256': {secret: secret},
        'manifest_sha256': secret, 'feature_definition_hash': secret,
        'assignments': [{'read_id': secret, 'probability': 0.625}],
        'parameters': {'reference': secret}, 'findings': [secret],
    }))
    result = summarize_artifact(path)
    summary = result['summary']
    assert summary['algorithm_profile'] == 'cfpeak_source_core_2525d38_v2'
    assert summary['assignment_strategy'] == strategy
    assert summary['validation_level'] == 'V1'
    assert summary['synthetic_engineering_only'] is False
    assert summary['discovery_sample_count'] == 1
    assert 'not author consensus' in summary['interpretation_scope']
    assert 'scoped V2' in summary['interpretation_scope']
    assert secret not in json.dumps(result)
    assert 'probability' not in summary and 'parameters' not in summary


def test_research_parameters_not_silently_reduced(tmp_path):
    root, manifest, _, _ = staged(tmp_path)
    body = json.loads(manifest.read_text()); body['parameters']['iterations'] = 101
    manifest.write_text(json.dumps(body))
    with pytest.raises(ValueError, match='100 permutations'):
        run_peak_task(manifest, tmp_path/'result')
    assert not (tmp_path/'result').exists()


def test_cooperative_timeout_does_not_publish(tmp_path):
    root, manifest, _, _ = staged(tmp_path)
    with pytest.raises(TimeoutError):
        run_peak_task(manifest, tmp_path/'result', max_wall_seconds=1e-10)
    assert not (tmp_path/'result').exists()


def test_typed_configuration_existing_task_executor_and_cross_owner_history(tmp_path):
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task, _workflow_completion_status
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
    from liquidbiopsy_agent.shell import ShellState
    manifest, data = fixture_manifest(tmp_path)
    before = (manifest.parent/'train.tsv').read_bytes()
    manifest.unlink()
    data.pop('reference_table_sha256'); data.pop('fasta_sha256')
    for sample in data['samples']:
        sample.pop('input_sha256')
    with conversation_scope('peak-owner'):
        tool = ScientificTools(state=ShellState(active_path=str(manifest.parent)), graph=None,
            thread_id='peak-owner', emit=lambda _:None, cancel_event=threading.Event())
        receipt = tool.call('configure_cfrna_peaks', {'contract':data})
        owner = ConversationStore().source_workspace('peak-owner', manifest.parent)
        assert Path(receipt['manifest_path']).is_relative_to(owner) and not tool.runs
        profile = scan_project_profile(manifest.parent)
        task = next(t for t in plan_assistant_tasks(profile, goal='Inspect the declared cfRNA aligned peaks.').tasks if t.key.startswith('method_peak_'))
        result = execute_assistant_task(task, profile=profile, cancel_event=threading.Event())
        assert verify_task_outputs(task.key, result)['status'] == 'pass'
        assert _workflow_completion_status(scan_project_profile(manifest.parent), task.key) == 'complete'
        output = Path(result['output_dir'])
        (output/'counts.csv').write_bytes((output/'counts.csv').read_bytes()+b'\n')
        assert _workflow_completion_status(scan_project_profile(manifest.parent), task.key) is None
    with conversation_scope('another-peak-owner'):
        assert not scan_project_profile(manifest.parent).scientific_method_completion_files
    assert (manifest.parent/'train.tsv').read_bytes() == before

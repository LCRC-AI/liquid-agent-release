"""Real shared DREAMS execution on synthetic BAMs, never clinical evidence."""
from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
from threading import Event

import pytest

from test_dreams_task_integration import fixture, _bam
from liquidbiopsy_agent.analysis import dreams_task_adapter as adapter


def _tool(source, thread, graph=None, events=None):
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.shell import ShellState
    return ScientificTools(state=ShellState(active_path=str(source)), graph=graph,
        thread_id=thread, emit=(events.append if events is not None else lambda _: None),
        cancel_event=Event())


def _inference_configuration(source, training, spec):
    import pandas as pd
    rows = _bam(source / 'inference.bam', 'inference')
    pd.DataFrame(rows).to_csv(source / 'registration-inference.csv', index=False)
    for name in ('model.json', 'weights.npz', 'model.contract.json'):
        (source / name).write_bytes((training / name).read_bytes())
    (source / 'mutations.tsv').write_text('chr\tgenomic_pos\tref\talt\nchr1\t15\tA\tT\n')
    body = spec.model_dump(mode='json')
    body.update(mode='infer_snv', molecule_registration='registration-inference.csv',
        model_metadata='model.json', model_weights='weights.npz', model_contract='model.contract.json',
        mutation_catalog='mutations.tsv', samples=[{'sample_id': 'inference', 'role': 'inference',
            'specimen_type': 'plasma', 'input': 'inference.bam', 'input_index': 'inference.bam.bai'}])
    return adapter.DreamsConfiguration.model_validate_json(json.dumps(body))


def _files(source):
    return {p.name: p.read_bytes() for p in source.iterdir() if p.is_file()}


def _configure_plan(tool, configuration):
    receipt = tool.call('configure_read_error_model', {'contract': configuration.model_dump(mode='json')})
    assert receipt['analysis_started'] is False and tool.state.assistant_plan is None
    inspected = tool.call('inspect_workspace', {'goal': 'Inspect the explicit independent SNV research contract.'})
    task = next(t for t in inspected['tasks'] if t['ready'] and t['key'].startswith('method_dreams_'))
    planned = tool.call('propose_plan', {'task_keys': [task['key']],
        'goal': 'Run only the explicitly configured synthetic engineering study.',
        'rationale': 'The actual BAM, panel, patient and molecule prerequisites are qualified.'})
    assert planned['executed'] is False and len(planned['plan']['tasks']) == 1
    return receipt, task


def _actual_run(tool, task):
    result = tool.call('run_analysis', {'task_key': task['key']})
    assert result['completion_status'] == 'completed', result
    assert result['executed_task_keys'] == [task['key']]
    paths = [Path(p) for p in result['generated_files']]
    output = next(p.parent for p in paths if p.name == 'summary.json')
    # The existing graph result deliberately includes summary.output_dir as
    # well as files. Only that exact owned directory is a valid non-file entry.
    assert all(p.is_file() or p == output and p.is_dir() for p in paths)
    completion = json.loads((output / '.complete.json').read_text())
    assert all((output / name).is_file() for name in completion['artifact_sha256'])
    return result, output


@pytest.mark.skipif(find_spec('torch') is None, reason='Actual CPU Torch training requires the optional ctdna-error-model runtime.')
def test_actual_shared_tool_plan_worker_train_infer_cache_and_owner_history(tmp_path):
    import pandas as pd
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, _workflow_completion_status
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.langgraph_runtime import LiquidAgentGraphRuntime
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway, summarize_artifact
    from liquidbiopsy_agent.analysis.method_dispatch import method_completion_valid
    source, spec = fixture(tmp_path)
    graph = LiquidAgentGraphRuntime(tmp_path / 'graph.sqlite3')
    events = []
    try:
        with conversation_scope('dreams-shared-owner'):
            tool = _tool(source, 'dreams-shared-owner', graph, events)
            before = _files(source)
            receipt, task = _configure_plan(tool, spec)
            owner = ConversationStore().source_workspace(tool.thread_id, source)
            manifest = Path(receipt['manifest_path'])
            assert manifest.is_relative_to(owner) and not tool.runs
            safe = PrivacyGateway().tool_result('configure_read_error_model', receipt, artifacts=[])
            assert safe['configuration_updated'] and str(owner) not in json.dumps(safe)
            _, training = _actual_run(tool, task)
            assert len(tool.runs) == 1 and _files(source) == before
            assert adapter.dreams_completion_valid(training / '.complete.json', manifest, owner)
            assert method_completion_valid(training / 'method_completion.json', task['key'], owner)
            assert _workflow_completion_status(scan_project_profile(source), task['key']) == 'complete'
            assert tool.state.assistant_plan.workflow_steps[0].status == 'completed'
            exported = summarize_artifact(training / 'summary.json')['summary']
            assert exported['method_id'] == adapter.METHOD_ID
            assert not any(private in json.dumps(exported) for private in
                ('train_patient', 'train_m0', str(owner)))
            # A new controller turn sees the native/shared cache and cannot
            # silently run the completed training task again.
            resumed = _tool(source, tool.thread_id, graph, events)
            with pytest.raises(ValueError, match='not runnable'):
                resumed.call('run_analysis', {'task_key': task['key']})
            assert not resumed.runs
            inference_spec = _inference_configuration(source, training, spec)
            before_inference = _files(source)
            infer_receipt, infer_task = _configure_plan(tool, inference_spec)
            assert infer_task['key'] != task['key']
            _, inference = _actual_run(tool, infer_task)
            assert len(tool.runs) == 2 and _files(source) == before_inference
            assert method_completion_valid(inference / 'method_completion.json', infer_task['key'], owner)
            evidence = json.loads((inference / 'snv_evidence.json').read_text())['evidence'][0]
            assert evidence['clinical_tumor_fraction'] is None and evidence['cancer_probability'] is None
            assert 'source_model_mixture_parameter' in evidence and 'tf_est' not in evidence
            # A new input contract with an actual training-patient overlap is
            # discoverable as a non-executable diagnostic, without another worker.
            registration = pd.read_csv(source / 'registration-inference.csv', dtype=str, keep_default_na=False)
            registration['patient_id'] = 'train_patient'
            registration.to_csv(source / 'registration-inference.csv', index=False)
            blocked_before = _files(source)
            blocked = tool.call('configure_read_error_model', {'contract': inference_spec.model_dump(mode='json')})
            inspected = tool.call('inspect_workspace', {})
            diagnostic = next(c for c in inspected['evidence']['scientific_method_contracts']
                if c['status'] == 'invalid' and 'shares training' in c['error'])
            assert diagnostic['execution_ready'] is False and 'task_key' not in diagnostic
            assert not blocked['analysis_started']
            legacy = adapter.dreams_task_specs(Path(blocked['manifest_path']), owner)[0]
            assert legacy['key'].startswith('method_invalid_') and not legacy['ready']
            safe = PrivacyGateway().tool_result('inspect_workspace', inspected, artifacts=tool.artifacts)
            safe_diagnostic = next(d for d in safe['evidence']['scientific_method_diagnostics']
                if d.get('method_id') == adapter.METHOD_ID)
            assert 'task_key' not in safe_diagnostic and legacy['key'] not in json.dumps(safe)
            assert 'train_patient' not in json.dumps(safe_diagnostic) and str(owner) not in json.dumps(safe)
            previous_plan = tool.state.assistant_plan
            from dataclasses import asdict
            plan_before = json.dumps(asdict(previous_plan) if previous_plan is not None else None, sort_keys=True)
            history_before = {str(path): path.read_bytes() for run in (training, inference)
                for path in run.iterdir() if path.is_file()}
            events_before = len(events)
            with pytest.raises(ValueError, match='available catalog'):
                tool.call('propose_plan', {'task_keys': [legacy['key']],
                    'rationale': 'Review the invalid overlapping-patient declaration locally.'})
            for rerun in (False, True):
                with pytest.raises(ValueError, match='Unknown task'):
                    tool.call('run_analysis', {'task_key': legacy['key'], 'rerun': rerun})
            assert tool.state.assistant_plan is previous_plan
            assert json.dumps(asdict(previous_plan) if previous_plan is not None else None, sort_keys=True) == plan_before
            # Rejected calls still emit their ordinary tool-attempt notice;
            # no workflow/worker/scientific progress event may follow it.
            assert all(event.get('kind') == 'agent_step' for event in events[events_before:])
            assert len(tool.runs) == 2 and _files(source) == blocked_before
            assert all(Path(path).read_bytes() == data for path, data in history_before.items())
            # Correcting actual registration, not waiving the holdout gate,
            # produces a qualified new contract again without fitting.
            (source / 'registration-inference.csv').write_bytes(before_inference['registration-inference.csv'])
            recovered = tool.call('configure_read_error_model', {'contract': inference_spec.model_dump(mode='json')})
            assert not recovered['analysis_started'] and len(tool.runs) == 2
            assert any(t['ready'] and t['key'].startswith('method_dreams_')
                for t in tool.call('inspect_workspace', {})['tasks'])
            assert _files(source) == before_inference
            # Cache claims must still reject a missing required numeric model.
            model_path = training / 'weights.npz'; original = model_path.read_bytes(); model_path.unlink()
            assert not method_completion_valid(training / 'method_completion.json', task['key'], owner)
            model_path.write_bytes(original)
            assert method_completion_valid(training / 'method_completion.json', task['key'], owner)
            tool.finalizing = True
            for name, arguments in [('configure_read_error_model', {'contract': spec.model_dump(mode='json')}),
                    ('run_analysis', {'task_key': task['key']})]:
                with pytest.raises(ValueError, match='finished'):
                    tool.call(name, arguments)
            assert len(tool.runs) == 2
        with conversation_scope('unrelated-dreams-owner'):
            other = _tool(source, 'unrelated-dreams-owner')
            assert not scan_project_profile(source).scientific_method_completion_files
            assert not any(t['key'] == task['key'] for t in other.call('inspect_workspace', {})['tasks'])
            with pytest.raises(ValueError, match='Unknown task'):
                other.call('run_analysis', {'task_key': task['key']})
    finally:
        graph._connection.close()


@pytest.mark.skipif(find_spec('torch') is None, reason='Actual raw CLI train/infer needs the optional CPU neural runtime.')
def test_actual_raw_dreams_cli_train_infer_and_readonly_source(tmp_path):
    source, spec = fixture(tmp_path)
    raw = source / 'cli.method.json'; raw.write_text(spec.model_dump_json(indent=2))
    before = _files(source); output = tmp_path / 'cli-training'
    result = subprocess.run([sys.executable, '-B', '-m', 'liquidbiopsy_agent.cli', 'dreams-research',
        str(raw), '--output', str(output)], capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert Path(payload['owned_input_manifest']).is_relative_to(tmp_path / '.liquid-agent-method-inputs')
    assert payload['validation_level'] == 'V1' and (output / 'weights.npz').is_file()
    assert _files(source) == before
    inference = _inference_configuration(source, output, spec)
    raw.write_text(inference.model_dump_json(indent=2)); before = _files(source)
    infer_output = tmp_path / 'cli-inference'
    result = subprocess.run([sys.executable, '-B', '-m', 'liquidbiopsy_agent.cli', 'dreams-research',
        str(raw), '--output', str(infer_output)], capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stderr
    assert (infer_output / 'snv_evidence.tsv').is_file() and _files(source) == before
    repeated = subprocess.run([sys.executable, '-B', '-m', 'liquidbiopsy_agent.cli', 'dreams-research',
        str(raw), '--output', str(infer_output)], capture_output=True, text=True, timeout=30)
    assert repeated.returncode == 1 and 'new output' in repeated.stderr


@pytest.mark.parametrize('change', [{'kind': 'indel'}, {'max_total_rows': 200001}])
def test_shared_invalid_json_blocks_indel_and_excess_rows_without_snapshot(tmp_path, change):
    source, spec = fixture(tmp_path); tool = _tool(source, 'dreams-invalid')
    contract = spec.model_dump(mode='json'); contract.update(change); before = _files(source)
    with pytest.raises(ValueError): tool.call('configure_read_error_model', {'contract': contract})
    assert not tool.runs and _files(source) == before
    raw = source / 'invalid.method.json'; raw.write_text(json.dumps(contract))
    result = subprocess.run([sys.executable, '-B', '-m', 'liquidbiopsy_agent.cli', 'dreams-research',
        str(raw), '--output', str(tmp_path / 'invalid-output')], capture_output=True, text=True, timeout=30)
    assert result.returncode == 1 and not (tmp_path / 'invalid-output').exists()
    assert not (tmp_path / '.liquid-agent-method-inputs').exists()


def test_shared_missing_runtime_is_nonready_and_configuration_never_installs(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway
    from liquidbiopsy_agent.methods.registry import list_liquid_biopsy_methods
    source, spec = fixture(tmp_path); actual_torch = find_spec('torch') is not None
    real_find = adapter.find_spec
    monkeypatch.setattr(adapter, 'find_spec', lambda name: None if name == 'torch' else real_find(name))
    with conversation_scope('dreams-missing-runtime'):
        tool = _tool(source, 'dreams-missing-runtime'); before = _files(source)
        receipt = tool.call('configure_read_error_model', {'contract': spec.model_dump(mode='json')})
        assert not receipt['analysis_started'] and not tool.runs
        inspected = tool.call('inspect_workspace', {})
        diagnostic = next(c for c in inspected['evidence']['scientific_method_contracts']
            if c['status'] == 'invalid' and 'Missing actual local dependencies: torch' in c['error'])
        assert diagnostic['execution_ready'] is False and 'task_key' not in diagnostic
        owner = ConversationStore().source_workspace(tool.thread_id, source)
        legacy = adapter.dreams_task_specs(Path(receipt['manifest_path']), owner)[0]
        assert legacy['key'].startswith('method_invalid_') and not legacy['ready']
        safe = PrivacyGateway().tool_result('inspect_workspace', inspected, artifacts=[])
        safe_diagnostic = safe['evidence']['scientific_method_diagnostics'][0]
        assert 'task_key' not in safe_diagnostic and legacy['key'] not in json.dumps(safe)
        assert str(source) not in json.dumps(safe) and str(owner) not in json.dumps(safe)
        with pytest.raises(ValueError, match='available catalog'):
            tool.call('propose_plan', {'task_keys': [legacy['key']], 'rationale': 'Review the missing local runtime.'})
        for rerun in (False, True):
            with pytest.raises(ValueError, match='Unknown task'):
                tool.call('run_analysis', {'task_key': legacy['key'], 'rerun': rerun})
        assert not tool.runs and tool.state.assistant_plan is None
        assert _files(source) == before
        # Restoring actual dependency detection recovers the qualified route
        # only if that runtime really exists; configuration does not install it.
        monkeypatch.setattr(adapter, 'find_spec', real_find)
        restored = tool.call('inspect_workspace', {})
        assert any(t['ready'] and t['key'].startswith('method_dreams_') for t in restored['tasks']) is actual_torch
        assert not tool.runs and tool.state.assistant_plan is None and _files(source) == before
    method = next(m for m in list_liquid_biopsy_methods() if m.key == adapter.METHOD_ID)
    assert any('ctdna-error-model' in r.install_hint for r in method.requirements)
    if not actual_torch:
        # On the actual clean311 runtime, the raw CLI must also stop before fit.
        raw = source / 'absent.method.json'; raw.write_text(spec.model_dump_json(indent=2))
        result = subprocess.run([sys.executable, '-B', '-m', 'liquidbiopsy_agent.cli', 'dreams-research',
            str(raw), '--output', str(tmp_path / 'absent-output')], capture_output=True, text=True, timeout=30)
        assert result.returncode == 1 and 'Missing actual local dependencies: torch' in result.stderr
        assert not (tmp_path / 'absent-output').exists()

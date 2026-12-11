"""Synthetic Exai lifecycle V1; actual official18 main-runtime receipt is separate.

The mock worker verifies orchestration/output guards, not original inference.
Only task-owned mode600 registries and generated numeric tensor fixtures are used.
"""
from dataclasses import replace
import csv
import json
from pathlib import Path
from threading import Event

import numpy as np
import pytest
import torch
import yaml
from PIL import Image

from liquidbiopsy_agent.analysis import cfrna_exai as core
from liquidbiopsy_agent.analysis import exai_task_adapter as adapter
from liquidbiopsy_agent.methods.resource_access import reviewed_resource_grant

REAL_RUNTIME_GATE = adapter._runtime_gate


def sha(path):return adapter._hash(Path(path))


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    source = tmp_path / 'source'; source.mkdir()
    matrix = source / 'matrix.tsv'
    with matrix.open('w', newline='') as stream:
        writer = csv.writer(stream, delimiter='\t'); writer.writerow(['sample_id', *core.FEATURES])
        writer.writerow(['Sample1', 1., *([0.] * 7348)])
    architecture = source / 'architecture.yaml'; architecture.write_text(yaml.safe_dump({'features': list(core.FEATURES), 'precision': 64, 'transformation': 'log1p_CPM'}))
    weights = source / 'weights.pt'; torch.save({f'tensor{i}': torch.zeros(1, dtype=torch.float64) for i in range(113)}, weights)
    monkeypatch.setattr(core, 'ARCHITECTURE_SHA256', sha(architecture)); monkeypatch.setattr(core, 'WEIGHTS_SHA256', sha(weights))
    code = tmp_path / 'original-code'; code.mkdir()
    for name in core.ORIGINAL_CODE_HASHES:
        path = code / name; path.parent.mkdir(exist_ok=True, parents=True); path.write_text('Synthetic GPL-source-integrity fixture; never compiled.\n' + name)
        monkeypatch.setitem(core.ORIGINAL_CODE_HASHES, name, sha(path))
    payload = {'version': 1, 'assay': 'cfrna', 'representation': 'exai_smrna_log1p_cpm', 'molecular_material': 'cell_free_RNA',
        'value_scale': 'log1p_CPM', 'normalization': 'author_log1p_CPM', 'feature_namespace': 'EXAI-smRNA-v1.0.0',
        'rights_scope': 'internal_original_conformity', 'resource_license': 'CC-BY-NC-ND-4.0', 'code_license': 'GPL-3.0-or-later',
        'usage_acknowledgement': 'no_default_commercial_use_no_redistribution_no_weight_adaptation',
        'matrix': {'path': matrix.name, 'sha256': sha(matrix)}, 'architecture': {'path': architecture.name, 'sha256': sha(architecture)},
        'weights': {'path': weights.name, 'sha256': sha(weights)}, 'reference_scope': 'author_fixture_reference',
        'training_overlap_status': 'unknown', 'overlap_provenance': 'Explicit synthetic engineering fixture, no physical cohort truth.',
        'samples': [{'sample_id': 'Sample1', 'patient_id': None, 'draw_id': None, 'aliquot_id': None,
            'factorized_assay_version': 0, 'factorized_biofluid': 0, 'specimen_type': 'plasma',
            'assay_protocol': 'synthetic-only library declaration', 'feature_generation_provenance': 'explicit complete7349 smRNA fixture, no imputation',
            'sequencing_platform': None, 'library_protocol': None, 'original_split': 'unknown'}]}
    manifest = source / 'input.method.json'; manifest.write_text(json.dumps(payload))
    # Installed-runtime availability has separate actual material validation.
    monkeypatch.setattr(adapter, '_runtime_gate', lambda: None)
    return manifest, payload, code


def capability(tmp_path, monkeypatch, fixture, workspace):
    manifest, payload, code = fixture
    hashes = {'architecture': payload['architecture']['sha256'], 'weights': payload['weights']['sha256'],
        **{'source/' + name: value for name, value in core.ORIGINAL_CODE_HASHES.items()}}
    registry = tmp_path / ('host-' + workspace.name + '.json')
    grant = {'method_id': 'cfrna_exai', 'purpose': 'internal_original_conformity', 'grant_id': 'synthetic-internal-test-only',
        'license': 'CC-BY-NC-ND-4.0', 'resource_sha256': hashes,
        'reviewed_scope': 'unchanged_local_internal_reference_only_no_redistribution_no_clinical_use'}
    registry.write_text(json.dumps({'version': 1, 'grants': [grant]})); registry.chmod(0o600)
    monkeypatch.setenv('LIQUID_AGENT_REVIEWED_RESOURCE_GRANTS', str(registry.resolve()))
    reviewed = reviewed_resource_grant('cfrna_exai', hashes); assert reviewed
    return adapter.TrustedExaiResearchResources(reviewed.grant_id, manifest.parent.resolve(), workspace.resolve(), code.resolve(),
        reviewed.resource_sha256, reviewed.registry_sha256, reviewed.purpose, reviewed.license), registry


def stage(tmp_path, monkeypatch, fixture):
    workspace = tmp_path / 'owner'; cap, registry = capability(tmp_path, monkeypatch, fixture, workspace)
    result = adapter.stage_exai_contract(fixture[0].parent, workspace, adapter.ExaiConfiguration.model_validate(fixture[1]), trusted_resources=cap)
    return Path(result['manifest_path']), workspace, cap, registry, result


def mock_worker(native, output, *, source_code_dir, cancel_event=None, progress_callback=None):
    # No runtime-python can be supplied through adapter/task parameters.
    cancel_event.is_set()
    spec, files = core.read_manifest(native); matrix, coverage = core._read_matrix(spec, files['matrix']); output = Path(output); output.mkdir()
    with (output / 'embedding.csv').open('w', newline='') as stream:
        writer = csv.writer(stream); writer.writerow(['sample_id', *[f'LV{i}' for i in range(32)]])
        for sample in spec.samples:writer.writerow([sample.sample_id, *([.25] * 32)])
    with (output / 'reconstruction.tsv').open('w', newline='') as stream:
        writer = csv.writer(stream, delimiter='\t'); writer.writerow(['sample_id', *core.FEATURES])
        for sample in spec.samples:writer.writerow([sample.sample_id, *([0.] * 7349)])
    qc = [{'sample_id': s.sample_id, 'patient_id': s.patient_id, 'draw_id': s.draw_id,
        'reconstruction_mae': float(np.mean(np.abs(row))), 'reconstruction_rmse': float(np.sqrt(np.mean(row**2)))} for s, row in zip(spec.samples, matrix)]
    (output / 'sample_qc.json').write_text(json.dumps(qc)); (output / 'feature_coverage.json').write_text(json.dumps(coverage))
    Image.new('RGB', (300, 200), '#eef2ef').save(output / 'qc.png')
    (output / 'summary.json').write_text(json.dumps({'engine': 'cfrna_exai', 'sample_count': len(spec.samples), 'feature_count': 7349,
        'embedding_dimensions': 32, 'clinical_score_exposed': False, 'limitations': ['Synthetic mock worker; not original inference or clinical truth.']}))
    (output / 'provenance.json').write_text(json.dumps({'manifest_sha256': sha(native), 'input_sha256': {n: sha(p) for n,p in files.items()},
        'original_code_sha256': core.ORIGINAL_CODE_HASHES, 'adapter_source_sha256': sha(core.__file__),
        'source_code_directory': str(source_code_dir), 'resource_license': 'CC-BY-NC-ND-4.0', 'code_license': 'GPL-3.0-or-later',
        'backbone_training': False, 'trainer_created': False, 'prediction_labels_as_input': False, 'cpu_only': True}))
    (output / 'report.md').write_text('Synthetic engineering representation; no scientific performance.\n')
    (output / 'worker.log').write_text('Synthetic mock native worker; no training or real inference.\n')
    (output / '.complete.json').write_text(json.dumps({'engine': 'cfrna_exai', 'manifest_sha256': sha(native),
        'artifact_sha256': {n: sha(output / n) for n in adapter.NATIVE_ARTIFACTS}}))
    if progress_callback:progress_callback({'stage': 'synthetic_native_done'})
    cancel_event.is_set()
    return {'output_dir': str(output)}


def test_default_resource_scope_blocked_and_no_model_permission_executable_fields(fixture, tmp_path):
    manifest, payload, _ = fixture; owner = tmp_path / 'owner'
    task = adapter.exai_task_specs(manifest, owner)[0]
    assert not task['ready'] and 'trusted host grant' in task['rationale'] and task['parameters'] == {}
    with pytest.raises(PermissionError):adapter.stage_exai_contract(manifest.parent, owner, adapter.ExaiConfiguration.model_validate(payload))
    for name in ['runtime_python', 'source_code_dir', 'trusted_resources', 'permission_granted']:
        with pytest.raises(ValueError):adapter.ExaiConfiguration.model_validate({**payload, name: True})
    assert not owner.exists()


def test_explicit_unknown_identity_platform_and_overlap_are_reference_only(fixture):
    _, payload, _ = fixture
    spec = adapter.ExaiConfiguration.model_validate(payload)
    assert spec.samples[0].patient_id is None and spec.samples[0].sequencing_platform is None
    for name in ['sequencing_platform', 'library_protocol', 'original_split', 'patient_id', 'draw_id', 'aliquot_id']:
        body = json.loads(json.dumps(payload)); body['samples'][0].pop(name)
        with pytest.raises(ValueError):adapter.ExaiConfiguration.model_validate(body)
    with pytest.raises(ValueError, match='reference-only'):
        adapter.ExaiConfiguration.model_validate({**payload, 'reference_scope': 'research_representation'})
    with pytest.raises(ValueError, match='platform/library'):
        adapter.ExaiConfiguration.model_validate({**payload, 'reference_scope': 'research_representation', 'training_overlap_status': 'declared_external_unverified'})
    with pytest.raises(ValueError):adapter.ExaiConfiguration.model_validate({**payload, 'feature_order_policy': 'explicit_reorder'})


def test_actual_snapshot_hashes_and_readiness_do_not_compile_or_forward(fixture, tmp_path, monkeypatch):
    manifest, payload, _ = fixture; owner = tmp_path / 'owner'; cap, _ = capability(tmp_path, monkeypatch, fixture, owner)
    for role in ('matrix', 'architecture', 'weights'):payload[role].pop('sha256')
    monkeypatch.setattr(core, '_build_original_model', lambda *a: (_ for _ in ()).throw(AssertionError('No sourcecompile/readiness NN')))
    result = adapter.stage_exai_contract(manifest.parent, owner, adapter.ExaiConfiguration.model_validate(payload), trusted_resources=cap)
    owned = Path(result['manifest_path']); assert not result['analysis_started'] and (owned.parent / 'native.input.json').is_file()
    task = adapter.exai_task_specs(owned, owner, trusted_resources=cap)[0]
    assert task['ready'] and task['key'].startswith('method_exai_') and set(task['parameters']) == {'manifest_path', 'output_dir'}
    assert result['material_readiness']['model_executed'] is False and not (owner / 'analysis').exists()
    assert set(task) <= {'key', 'title', 'rationale', 'programmatic_api', 'command_preview', 'ready', 'missing_inputs', 'parameters', 'notes'}
    native = json.loads((owned.parent / 'native.input.json').read_text())
    assert 'reference_scope' not in native and 'library_protocol' not in native['samples'][0]


@pytest.mark.parametrize('change', ['purpose', 'hash', 'owner', 'registry', 'license', 'source'])
def test_host_scope_code_hash_and_owner_cannot_be_replaced(fixture, tmp_path, monkeypatch, change):
    manifest, payload, code = fixture; workspace = tmp_path / 'owner'; cap, _ = capability(tmp_path, monkeypatch, fixture, workspace)
    if change == 'purpose':cap = replace(cap, purpose='commercial')
    elif change == 'hash':cap = replace(cap, resource_hashes=(('weights', '0' * 64),))
    elif change == 'owner':cap = replace(cap, workspace_root=tmp_path / 'foreign')
    elif change == 'registry':cap = replace(cap, registry_sha256='model says yes')
    elif change == 'license':cap = replace(cap, license='unrestricted')
    else:(code / 'LICENSE').write_text('different source/license')
    with pytest.raises((PermissionError, ValueError)):
        adapter.stage_exai_contract(manifest.parent, workspace, adapter.ExaiConfiguration.model_validate(payload), trusted_resources=cap)
    assert not workspace.exists()


def test_owned_run_completion_reload_foreign_owner_and_public_identifiers(fixture, tmp_path, monkeypatch):
    owned, workspace, cap, _, _ = stage(tmp_path, monkeypatch, fixture); monkeypatch.setattr(core, 'run_cfrna_exai', mock_worker)
    task = adapter.exai_task_specs(owned, workspace, trusted_resources=cap)[0]
    result = adapter.run_exai_task(**task['parameters'], trusted_resources=cap)
    assert len(result['generated_files']) == 10 and result['reference_only'] and result['independent_validation'] is False
    assert 'Sample1' not in json.dumps(result['public_summary'])
    assert adapter.verify_exai_outputs(result['output_dir'], owned, workspace, trusted_resources=cap) == result['generated_files']
    assert adapter.exai_task_specs(owned, workspace, trusted_resources=cap)[0]['key'] == task['key']
    other = tmp_path / 'other'; foreign = replace(cap, workspace_root=other)
    assert not adapter.exai_task_specs(owned, other, trusted_resources=foreign)[0]['ready']
    with pytest.raises(ValueError):adapter.run_exai_task(**task['parameters'], trusted_resources=cap)
    assert not list(Path(result['output_dir']).parent.glob('.exai-task-*'))


@pytest.mark.parametrize('change', ['symlink', 'hardlink', 'traversal', 'absolute', 'inside_source'])
def test_source_paths_links_aliases_and_workspace_source_boundary(fixture, tmp_path, monkeypatch, change):
    manifest, payload, _ = fixture; workspace = tmp_path / 'owner'; cap, _ = capability(tmp_path, monkeypatch, fixture, workspace)
    if change == 'symlink':
        original = manifest.parent / payload['matrix']['path']; original.rename(original.with_name('actual.tsv')); original.symlink_to(original.with_name('actual.tsv'))
    elif change == 'hardlink':
        import os
        os.link(manifest.parent / payload['matrix']['path'], manifest.parent / 'aliased.tsv')
    elif change == 'traversal':payload['matrix']['path'] = '../data.tsv'
    elif change == 'absolute':payload['matrix']['path'] = '/tmp/data.tsv'
    else:workspace = manifest.parent / 'owned'; cap = replace(cap, workspace_root=workspace)
    with pytest.raises(ValueError):adapter.stage_exai_contract(manifest.parent, workspace, adapter.ExaiConfiguration.model_validate(payload), trusted_resources=cap)
    assert not workspace.exists()


def test_source_snapshot_manifest_native_or_registry_change_blocks_cache(fixture, tmp_path, monkeypatch):
    owned, workspace, cap, _, _ = stage(tmp_path, monkeypatch, fixture)
    native = owned.parent / 'native.input.json'; saved = native.read_text(); data = json.loads(saved); data['samples'][0]['factorized_assay_version'] = 1
    native.write_text(json.dumps(data)); assert not adapter.exai_task_specs(owned, workspace, trusted_resources=cap)[0]['ready']
    native.write_text(saved); assert not adapter.exai_task_specs(owned, workspace, trusted_resources=replace(cap, registry_sha256='a' * 64))[0]['ready']
    input_file = owned.parent / json.loads(owned.read_text())['matrix']['path']; input_file.write_text('changed matrix')
    assert not adapter.exai_task_specs(owned, workspace, trusted_resources=cap)[0]['ready']


def test_cancel_deadline_incomplete_outputs_and_unknown_artifact_are_not_success(fixture, tmp_path, monkeypatch):
    owned, workspace, cap, _, _ = stage(tmp_path, monkeypatch, fixture); monkeypatch.setattr(core, 'run_cfrna_exai', mock_worker)
    output = workspace / 'analysis/methods/result'; event = Event(); event.set()
    with pytest.raises(InterruptedError):adapter.run_exai_task(owned, output, trusted_resources=cap, cancel_event=event)
    event.clear()
    with pytest.raises(InterruptedError):adapter.run_exai_task(owned, output, trusted_resources=cap, cancel_event=event, progress_callback=lambda _: event.set())
    assert not output.exists() and not list(output.parent.glob('.exai-task-*'))
    result = adapter.run_exai_task(owned, output, trusted_resources=cap)
    (output / 'unregistered.csv').write_text('unexpected scientific output')
    with pytest.raises(ValueError, match='extra unregistered'):adapter.verify_exai_outputs(output, owned, workspace, trusted_resources=cap)
    (output / 'unregistered.csv').unlink(); (output / 'embedding.csv').write_text('')
    with pytest.raises(ValueError, match='empty'):adapter.verify_exai_outputs(output, owned, workspace, trusted_resources=cap)


def test_shared_method_completion_only_accepted_if_exact_bound_sidecar(fixture, tmp_path, monkeypatch):
    owned, workspace, cap, _, _ = stage(tmp_path, monkeypatch, fixture); monkeypatch.setattr(core, 'run_cfrna_exai', mock_worker)
    output = workspace / 'analysis/methods/result'; adapter.run_exai_task(owned, output, trusted_resources=cap)
    marker = json.loads((output / '.complete.json').read_text()); sidecar = output / 'method_completion.json'
    body = {'task_key': 'method_exai_' + marker['task_identity'], 'files': [{'name': name, 'bytes': (output / name).stat().st_size, 'sha256': digest} for name,digest in marker['artifact_sha256'].items()],
        'input_contract': {'path': owned.relative_to(workspace).as_posix(), 'sha256': marker['manifest_sha256']}}
    sidecar.write_text(json.dumps(body)); assert len(adapter.verify_exai_outputs(output, owned, workspace, trusted_resources=cap)) == 10
    body['task_key'] = 'method_other_' + marker['task_identity']; sidecar.write_text(json.dumps(body))
    with pytest.raises(ValueError, match='shared completion'):adapter.verify_exai_outputs(output, owned, workspace, trusted_resources=cap)


def test_appledouble_requires_magic_and_actual_primary(fixture, tmp_path, monkeypatch):
    owned, workspace, cap, _, _ = stage(tmp_path, monkeypatch, fixture); monkeypatch.setattr(core, 'run_cfrna_exai', mock_worker)
    output = workspace / 'analysis/methods/result'; adapter.run_exai_task(owned, output, trusted_resources=cap)
    metadata = output / '._embedding.csv'; metadata.write_bytes(b'\x00\x05\x16\x07' + b'owned filesystem metadata')
    assert len(adapter.verify_exai_outputs(output, owned, workspace, trusted_resources=cap)) == 10
    metadata.write_bytes(b'not actual AppleDouble')
    with pytest.raises(ValueError, match='unknown metadata'):adapter.verify_exai_outputs(output, owned, workspace, trusted_resources=cap)

@pytest.mark.parametrize('change', ['expected_hash', 'empty', 'byte_budget', 'expanded_budget', 'manifest_size', 'tensor_count', 'unknown_gene', 'sample_order', 'nonfinite', 'normalization'])
def test_actual_material_and_resource_bounds_fail_before_snapshot(fixture, tmp_path, monkeypatch, change):
    manifest, payload, _ = fixture; workspace = tmp_path / 'owner'
    if change == 'expected_hash':payload['matrix']['sha256'] = 'a' * 64
    elif change == 'empty':(manifest.parent / 'matrix.tsv').write_text('')
    elif change == 'byte_budget':payload['limits'] = {'max_input_bytes': 1}
    elif change == 'expanded_budget':payload['limits'] = {'max_expanded_bytes': 1}
    elif change == 'manifest_size':
        payload['samples'] = [dict(payload['samples'][0], sample_id=f'S{i}', assay_protocol='a' * 1000,
            feature_generation_provenance='b' * 1000, library_protocol='c' * 400) for i in range(32)]
    elif change == 'tensor_count':
        weights = manifest.parent / 'weights.pt'; torch.save({'only_one': torch.zeros(1, dtype=torch.float64)}, weights)
        payload['weights']['sha256'] = sha(weights); monkeypatch.setattr(core, 'WEIGHTS_SHA256', sha(weights))
    else:
        matrix = manifest.parent / 'matrix.tsv'; value = matrix.read_text()
        if change == 'unknown_gene':value = value.replace('EXAI-smRNA-0001', 'UnknownGene', 1)
        elif change == 'sample_order':value = value.replace('Sample1', 'UndeclaredSample', 1)
        elif change == 'nonfinite':value = value.replace('\nSample1\t1.0', '\nSample1\tnan', 1)
        elif change == 'normalization':value = value.replace('\nSample1\t1.0', '\nSample1\t30.0', 1)
        matrix.write_text(value); payload['matrix']['sha256'] = sha(matrix)
    cap, _ = capability(tmp_path, monkeypatch, fixture, workspace)
    with pytest.raises(ValueError):adapter.stage_exai_contract(manifest.parent, workspace, adapter.ExaiConfiguration.model_validate(payload), trusted_resources=cap)
    assert not workspace.exists()


def test_missing_optional_runtime_is_blocked_without_install(fixture, tmp_path, monkeypatch):
    manifest, payload, _ = fixture; workspace = tmp_path / 'owner'; cap, _ = capability(tmp_path, monkeypatch, fixture, workspace)
    monkeypatch.setattr(adapter, '_runtime_gate', REAL_RUNTIME_GATE)
    actual = adapter.find_spec
    monkeypatch.setattr(adapter, 'find_spec', lambda name: None if name == 'torch' else actual(name))
    with pytest.raises(ValueError, match='dependencies unavailable: torch'):
        adapter.stage_exai_contract(manifest.parent, workspace, adapter.ExaiConfiguration.model_validate(payload), trusted_resources=cap)
    assert not workspace.exists()


def test_training_split_cannot_misstate_overlap(fixture):
    _, payload, _ = fixture; payload['samples'][0]['original_split'] = 'training'
    with pytest.raises(ValueError, match='actual author training'):
        adapter.ExaiConfiguration.model_validate(payload)
    spec = adapter.ExaiConfiguration.model_validate({**payload, 'training_overlap_status': 'known_overlap'})
    assert spec.reference_scope == 'author_fixture_reference'


def test_wall_budget_and_manifest_mutation_cancel_unpublished_stage(fixture, tmp_path, monkeypatch):
    owned, workspace, cap, _, _ = stage(tmp_path, monkeypatch, fixture); output = workspace / 'analysis/methods/result'
    def mutated(*args, **kwargs):
        mock_worker(*args, **kwargs)
        path = Path(args[0]); path.write_text(path.read_text() + ' ')
        kwargs['cancel_event'].is_set()
    monkeypatch.setattr(core, 'run_cfrna_exai', mutated)
    with pytest.raises(ValueError, match='changed during execution'):
        adapter.run_exai_task(owned, output, trusted_resources=cap)
    assert not output.exists() and not list(output.parent.glob('.exai-task-*'))
    clock = [0.]; monkeypatch.setattr(adapter.time, 'monotonic', lambda: clock[0])
    budget = adapter._Budget(seconds=1); clock[0] = 2
    with pytest.raises(TimeoutError):budget.check()
    with pytest.raises(ValueError):adapter._Budget(seconds=601)


@pytest.mark.parametrize('change', ['nonfinite', 'extra_row', 'dimension', 'qc_nan', 'coverage', 'training', 'source_path', 'clinical_score'])
def test_invalid_native_math_or_provenance_is_never_published(fixture, tmp_path, monkeypatch, change):
    owned, workspace, cap, _, _ = stage(tmp_path, monkeypatch, fixture); output = workspace / 'analysis/methods/result'
    def bad_native(native, result, **kwargs):
        mock_worker(native, result, **kwargs); result = Path(result)
        if change in {'nonfinite', 'extra_row', 'dimension'}:
            artifact = result / 'embedding.csv'; value = artifact.read_text()
            if change == 'nonfinite':value = value.replace('0.25', 'nan', 1)
            elif change == 'extra_row':value += value.splitlines()[1] + '\n'
            else:value = value.replace('LV31', 'Extra', 1)
            artifact.write_text(value)
        else:
            name = 'sample_qc.json' if change == 'qc_nan' else 'feature_coverage.json' if change == 'coverage' else 'summary.json' if change == 'clinical_score' else 'provenance.json'
            artifact = result / name; body = json.loads(artifact.read_text())
            if change == 'qc_nan':body[0]['reconstruction_mae'] = float('nan')
            elif change == 'coverage':body['coverage'] = .5
            elif change == 'training':body['backbone_training'] = True
            elif change == 'source_path':body['source_code_directory'] = '/untrusted-source'
            else:body['clinical_score_exposed'] = True
            artifact.write_text(json.dumps(body))
        marker = result / '.complete.json'; body = json.loads(marker.read_text())
        body['artifact_sha256'][artifact.name] = sha(artifact); marker.write_text(json.dumps(body))
    monkeypatch.setattr(core, 'run_cfrna_exai', bad_native)
    with pytest.raises(ValueError):adapter.run_exai_task(owned, output, trusted_resources=cap)
    assert not output.exists() and not list(output.parent.glob('.exai-task-*'))


def test_copy_race_does_not_leave_snapshot_receipt(fixture, tmp_path, monkeypatch):
    manifest, payload, _ = fixture; workspace = tmp_path / 'owner'; cap, _ = capability(tmp_path, monkeypatch, fixture, workspace)
    original = adapter._hash
    def changing(path, budget=None):
        result = original(path, budget)
        if path.parent.name not in {'source', 'original-code', 'exai1', 'model', 'utils', 'losses', 'dataset'} and path.name == 'matrix.tsv':
            (manifest.parent / 'matrix.tsv').write_text('source changed during owned copying')
        return result
    monkeypatch.setattr(adapter, '_hash', changing)
    with pytest.raises(ValueError, match='source changed'):
        adapter.stage_exai_contract(manifest.parent, workspace, adapter.ExaiConfiguration.model_validate(payload), trusted_resources=cap)
    assert not list((workspace / 'method_inputs').iterdir())


def test_schema_import_does_not_require_optional_torch_or_lightning(tmp_path):
    import subprocess
    import sys
    script = '''
import importlib.abc, sys
class DenyOptionalML(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'torch', 'pytorch_lightning', 'torchmetrics'}:
            raise AssertionError('Schema import attempted optional ML package: ' + fullname)
sys.meta_path.insert(0, DenyOptionalML())
from liquidbiopsy_agent.analysis.exai_task_adapter import ExaiConfiguration
assert ExaiConfiguration.model_fields['method_id'].default == 'cfrna_exai'
assert 'torch' not in sys.modules
'''
    result = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_valid_large_configuration_is_rejected_at64kb_boundary(fixture, tmp_path, monkeypatch):
    manifest, payload, _ = fixture; workspace = tmp_path / 'owner'; cap, _ = capability(tmp_path, monkeypatch, fixture, workspace)
    payload['samples'] = [dict(payload['samples'][0], sample_id=f'S{i}', assay_protocol='a' * 200,
        feature_generation_provenance='b' * 1000, library_protocol='c' * 400, sequencing_platform='d' * 120,
        patient_id='p' * 120, draw_id='d' * 120, aliquot_id='a' * 120) for i in range(32)]
    spec = adapter.ExaiConfiguration.model_validate(payload)
    assert len(spec.model_dump_json().encode()) > 64000
    with pytest.raises(ValueError, match='configuration exceeds64 KB'):
        adapter.stage_exai_contract(manifest.parent, workspace, spec, trusted_resources=cap)
    assert not workspace.exists()


def test_original_code_parent_symlink_and_output_hardlink_receipt_rejected(fixture, tmp_path, monkeypatch):
    owned, workspace, cap, _, _ = stage(tmp_path, monkeypatch, fixture); monkeypatch.setattr(core, 'run_cfrna_exai', mock_worker)
    link = tmp_path / 'code-alias'; link.symlink_to(cap.source_code_dir, target_is_directory=True)
    assert not adapter.exai_task_specs(owned, workspace, trusted_resources=replace(cap, source_code_dir=link))[0]['ready']
    output = workspace / 'analysis/methods/result'; adapter.run_exai_task(owned, output, trusted_resources=cap)
    import os
    os.link(output / '.complete.json', tmp_path / 'marker-alias.json')
    with pytest.raises(ValueError, match='non-hardlinked receipt'):
        adapter.verify_exai_outputs(output, owned, workspace, trusted_resources=cap)

"""Synthetic lifecycle V1; original N15 numerical/material evidence is separate.

Test-only host registries are isolated tmp_path files. No production grant,
license, default commercial right, model calibration or private source is used.
"""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import os
from threading import Event

import pytest

from test_fragment_length_tumor_fraction import fixture_manifest, make_bam, sha
from liquidbiopsy_agent.analysis import fragment_length_tumor_fraction as core
from liquidbiopsy_agent.analysis import fragle_task_adapter as adapter
from liquidbiopsy_agent.methods.resource_access import reviewed_resource_grant


@pytest.fixture
def resources(tmp_path, monkeypatch):
    manifest, payload, paths = fixture_manifest(tmp_path, monkeypatch)
    monkeypatch.setattr(adapter, 'read_inert', core.read_inert)
    return manifest, payload, paths


def host_capability(tmp_path, monkeypatch, manifest, payload, workspace):
    hashes = {name: payload[name]['sha256'] for name in adapter.RESOURCE_ROLES}
    registry = tmp_path / ('host-' + workspace.name + '.json')
    grant = {'method_id': core.METHOD_ID, 'purpose': 'internal_original_conformity', 'grant_id': 'synthetic-test-only',
             'license': 'CC-BY-NC-SA-4.0', 'resource_sha256': hashes,
             'reviewed_scope': 'unchanged_local_internal_reference_only_no_redistribution_no_clinical_use'}
    registry.write_text(json.dumps({'version': 1, 'grants': [grant]})); registry.chmod(0o600)
    monkeypatch.setenv('LIQUID_AGENT_REVIEWED_RESOURCE_GRANTS', str(registry.resolve()))
    reviewed = reviewed_resource_grant(core.METHOD_ID, hashes)
    assert reviewed is not None
    capability = adapter.TrustedFragleResearchResources(reviewed.grant_id, manifest.parent.resolve(), workspace.resolve(),
        reviewed.resource_sha256, reviewed.registry_sha256, reviewed.purpose, reviewed.license)
    return capability, registry


def staged(tmp_path, monkeypatch, resources, workspace_name='owner'):
    manifest, payload, sources = resources; workspace = tmp_path / workspace_name
    cap, registry = host_capability(tmp_path, monkeypatch, manifest, payload, workspace)
    config = adapter.FragleConfiguration.model_validate(payload)
    result = adapter.stage_fragle_contract(manifest.parent, workspace, config, trusted_resources=cap)
    return Path(result['manifest_path']), workspace, cap, registry, result


def test_default_original_resources_blocked_without_host_capability(resources, tmp_path):
    manifest, payload, _ = resources; workspace = tmp_path / 'owner'
    task = adapter.fragle_task_specs(manifest, workspace)[0]
    assert not task['ready'] and 'trusted host grant' in task['rationale'] and task['parameters'] == {}
    with pytest.raises(PermissionError, match='LLM boolean') as configuration_error:
        adapter.stage_fragle_contract(manifest.parent, workspace, adapter.FragleConfiguration.model_validate(payload))
    with pytest.raises(PermissionError) as execution_error:
        adapter.run_fragle_task(manifest, workspace / 'analysis/methods/result', trusted_resources=True)
    for message in (task['rationale'], str(configuration_error.value), str(execution_error.value)):
        assert 'independent own-model train/infer route is implemented' in message
        assert 'matching assay provenance and its own reviewed host scope' in message
        assert 'training requires independent measured TF reference labels' in message
        assert 'does not authorize use of the restricted original resources' in message
        assert 'not yet available' not in message
    assert not workspace.exists()


@pytest.mark.parametrize("alias", ["symlink", "hardlink"])
def test_input_aliases_cannot_enter_an_owned_fragle_snapshot(resources, tmp_path, monkeypatch, alias):
    manifest, payload, _ = resources; workspace = tmp_path / "owner"
    cap, _ = host_capability(tmp_path, monkeypatch, manifest, payload, workspace)
    original = manifest.parent / payload["metadata"]["path"]
    replacement = manifest.parent / "aliased-metadata.pkl"
    if alias == "symlink": replacement.symlink_to(original)
    else: os.link(original, replacement)
    config = adapter.FragleConfiguration.model_validate({**payload, "metadata": {**payload["metadata"], "path": replacement.name}})
    with pytest.raises(ValueError):
        adapter.stage_fragle_contract(manifest.parent, workspace, config, trusted_resources=cap)
    assert not workspace.exists()


def test_fragle_workspace_cannot_write_inside_the_read_only_source(resources, tmp_path, monkeypatch):
    manifest, payload, _ = resources; workspace = manifest.parent / "bad-owner"
    cap, _ = host_capability(tmp_path, monkeypatch, manifest, payload, workspace)
    with pytest.raises(ValueError, match="outside the read-only"):
        adapter.stage_fragle_contract(manifest.parent, workspace, adapter.FragleConfiguration.model_validate(payload), trusted_resources=cap)
    assert not workspace.exists()


@pytest.mark.parametrize('key', ['trusted_resources', 'rights_granted', 'commercial_permission', 'runtime_python', 'source_code_dir'])
def test_no_model_supplied_permission_or_executable_fields(resources, key):
    _, payload, _ = resources
    with pytest.raises(ValueError):
        adapter.FragleConfiguration.model_validate({**payload, key: True})
    assert 'trusted_resources' not in adapter.FragleConfiguration.model_json_schema()['properties']


def test_configuration_computes_actual_hashes_and_does_not_analyze(resources, tmp_path, monkeypatch):
    manifest, payload, sources = resources; workspace = tmp_path / 'owner'
    cap, _ = host_capability(tmp_path, monkeypatch, manifest, payload, workspace)
    config_payload = json.loads(json.dumps(payload))
    for role in adapter.RESOURCE_ROLES:
        config_payload[role].pop('sha256')
    config = adapter.FragleConfiguration.model_validate(config_payload)
    def forbidden(*args, **kwargs):raise AssertionError('Readiness/configuration may not fit, normalize, infer or extract')
    for name in ['fit_independent_length_regressor', 'prepare_length_features', 'infer_original_resources', 'extract_fragment_counts']:
        monkeypatch.setattr(core, name, forbidden)
    before = {name: sha(path) for name, path in sources.items()}
    result = adapter.stage_fragle_contract(manifest.parent, workspace, config, trusted_resources=cap)
    owned = Path(result['manifest_path'])
    assert owned.is_relative_to(workspace / 'method_inputs') and not result['analysis_started']
    assert result['input_sha256'] == before
    assert not (workspace / 'analysis').exists() and not (owned.parent / '.complete.json').exists()
    task = adapter.fragle_task_specs(owned, workspace, trusted_resources=cap)[0]
    assert task['ready'] and task['key'].startswith('method_fragle_')
    assert set(task['parameters']) == {'manifest_path', 'output_dir'}
    assert 'grant' not in json.dumps(task['parameters']) and 'trusted_resources' not in task['parameters']
    assert {name: sha(path) for name, path in sources.items()} == before
    assert not adapter.fragle_task_specs(manifest, workspace, trusted_resources=cap)[0]['ready']


@pytest.mark.parametrize('change', ['hash', 'workspace', 'purpose', 'license', 'registry', 'curated'])
def test_grant_is_exact_and_bound_to_host_purpose_resources_owner(resources, tmp_path, monkeypatch, change):
    manifest, payload, _ = resources; workspace = tmp_path / 'owner'
    cap, _ = host_capability(tmp_path, monkeypatch, manifest, payload, workspace)
    if change == 'hash':cap = replace(cap, resource_hashes=(('metadata', '0' * 64),))
    elif change == 'workspace':cap = replace(cap, workspace_root=tmp_path / 'foreign')
    elif change == 'purpose':cap = replace(cap, purpose='commercial_inference')
    elif change == 'license':cap = replace(cap, license='unrestricted')
    elif change == 'registry':cap = replace(cap, registry_sha256='model-says-yes')
    else:cap = replace(cap, curated_root=tmp_path / 'unreviewed')
    with pytest.raises(PermissionError):
        adapter.stage_fragle_contract(manifest.parent, workspace, adapter.FragleConfiguration.model_validate(payload), trusted_resources=cap)
    assert not workspace.exists()


def test_actual_cpu_run_reload_owner_isolation_and_hash_completion(resources, tmp_path, monkeypatch):
    owned, workspace, cap, registry, configured = staged(tmp_path, monkeypatch, resources)
    task = adapter.fragle_task_specs(owned, workspace, trusted_resources=cap)[0]
    first_identity = task['key']; before = {k: sha(v) for k, v in resources[2].items()}
    result = adapter.run_fragle_task(**task['parameters'], trusted_resources=cap)
    assert result['validation_level'] == 'V1' and len(result['generated_files']) == 7
    assert adapter.verify_fragle_outputs(result['output_dir']) == result['generated_files']
    assert adapter.fragle_task_specs(owned, workspace, trusted_resources=cap)[0]['key'] == first_identity
    assert {k: sha(v) for k, v in resources[2].items()} == before
    assert not list(Path(result['output_dir']).parent.glob('.*.staging-*'))
    foreign = tmp_path / 'other-owner'
    foreign_cap = replace(cap, workspace_root=foreign)
    assert not adapter.fragle_task_specs(owned, foreign, trusted_resources=foreign_cap)[0]['ready']
    with pytest.raises((ValueError, PermissionError)):
        adapter.run_fragle_task(owned, foreign / 'analysis/methods/result', trusted_resources=foreign_cap)
    with pytest.raises(ValueError, match='new result'):
        adapter.run_fragle_task(**task['parameters'], trusted_resources=cap)
    Path(result['output_dir'], 'fragment_counts.csv').write_text('tampered scientific values')
    with pytest.raises(ValueError, match='hash-changed'):
        adapter.verify_fragle_outputs(result['output_dir'])


def test_source_snapshot_mutation_and_host_registry_replacement_do_not_reuse_ready_task(resources, tmp_path, monkeypatch):
    owned, workspace, cap, registry, _ = staged(tmp_path, monkeypatch, resources)
    frozen = json.loads(owned.read_text()); source = owned.parent / frozen['metadata']['path']; saved = source.read_bytes()
    source.write_bytes(saved + b'x')
    assert not adapter.fragle_task_specs(owned, workspace, trusted_resources=cap)[0]['ready']
    source.write_bytes(saved)
    changed_cap = replace(cap, registry_sha256='f' * 64)
    assert not adapter.fragle_task_specs(owned, workspace, trusted_resources=changed_cap)[0]['ready']
    registry.chmod(0o644)
    assert reviewed_resource_grant(core.METHOD_ID, dict(cap.resource_hashes)) is None
    assert not adapter.fragle_task_specs(owned, workspace)[0]['ready']


@pytest.mark.parametrize('relative', ['../secret.pkl', '/tmp/secret.pkl', 'C:\\secret.pkl'])
def test_path_escape_rejected_before_snapshot(resources, tmp_path, monkeypatch, relative):
    manifest, payload, _ = resources; workspace = tmp_path / 'owner'
    cap, _ = host_capability(tmp_path, monkeypatch, manifest, payload, workspace)
    config = adapter.FragleConfiguration.model_validate({**payload, 'metadata': {'path': relative}})
    with pytest.raises(ValueError, match='relative'):
        adapter.stage_fragle_contract(manifest.parent, workspace, config, trusted_resources=cap)
    assert not workspace.exists()


def test_cancel_before_and_during_execution_and_tiny_budget_publish_nothing(resources, tmp_path, monkeypatch):
    owned, workspace, cap, _, _ = staged(tmp_path, monkeypatch, resources)
    output = workspace / 'analysis/methods/cancelled'; event = Event(); event.set()
    with pytest.raises(InterruptedError):adapter.run_fragle_task(owned, output, trusted_resources=cap, cancel_event=event)
    event.clear()
    with pytest.raises(InterruptedError):
        adapter.run_fragle_task(owned, output, trusted_resources=cap, cancel_event=event, progress_callback=lambda _: event.set())
    assert not output.exists() and not list(output.parent.glob('.*.staging-*'))
    with pytest.raises(TimeoutError):
        adapter.run_fragle_task(owned, output, trusted_resources=cap, max_wall_seconds=1e-9)
    assert not output.exists()


def test_contract_size_aggregate_bytes_empty_counts_and_missing_runtime_block_readiness(resources, tmp_path, monkeypatch):
    manifest, payload, _ = resources
    oversized = manifest.parent / 'oversized.method.json'; oversized.write_bytes(b' ' * 64001)
    with pytest.raises(ValueError, match='64 KB'):adapter.read_fragle_task_manifest(oversized)
    workspace = tmp_path / 'owner'; cap, _ = host_capability(tmp_path, monkeypatch, manifest, payload, workspace)
    empty = json.loads(json.dumps(payload)); empty['samples'][0]['counts'] = [0] * 350
    with pytest.raises(ValueError, match='Empty histogram'):
        adapter.stage_fragle_contract(manifest.parent, workspace, adapter.FragleConfiguration.model_validate(empty), trusted_resources=cap)
    monkeypatch.setattr(adapter, 'MAX_TOTAL_BYTES', 1)
    with pytest.raises(ValueError, match='aggregate'):
        adapter.stage_fragle_contract(manifest.parent, workspace, adapter.FragleConfiguration.model_validate(payload), trusted_resources=cap)
    monkeypatch.setattr(adapter, 'find_spec', lambda name: None if name == 'torch' else object())
    task = adapter.fragle_task_specs(manifest, workspace, trusted_resources=cap)[0]
    assert not task['ready'] and 'torch' in task['rationale']


def test_copy_source_change_removes_owned_partial_snapshot(resources, tmp_path, monkeypatch):
    manifest, payload, sources = resources; workspace = tmp_path / 'owner'
    cap, _ = host_capability(tmp_path, monkeypatch, manifest, payload, workspace)
    original_hash = adapter._hash
    mutated = False
    def changed(path, event=None):
        nonlocal mutated
        value = original_hash(path, event)
        if path.is_relative_to(workspace) and not mutated:
            mutated = True; sources['metadata'].write_bytes(b'changed original scientific source')
        return value
    monkeypatch.setattr(adapter, '_hash', changed)
    with pytest.raises(ValueError, match='source changed'):
        adapter.stage_fragle_contract(manifest.parent, workspace, adapter.FragleConfiguration.model_validate(payload), trusted_resources=cap)
    assert not list((workspace / 'method_inputs').iterdir())


def test_actual_BAM_and_target_schema_readiness_without_feature_extraction(resources, tmp_path, monkeypatch):
    manifest, payload, _ = resources
    bam, bai = make_bam(manifest.parent); bed = manifest.parent / 'targets.bed'; bed.write_text('1\t110\t120\n')
    payload['mode'] = 'targeted'; payload['target_bed'] = {'path': bed.name, 'sha256': sha(bed)}
    payload['samples'][0].pop('counts')
    payload['samples'][0].update(bam={'path': bam.name, 'sha256': sha(bam)}, bai={'path': bai.name, 'sha256': sha(bai)})
    workspace = tmp_path / 'owner'; cap, _ = host_capability(tmp_path, monkeypatch, manifest, payload, workspace)
    monkeypatch.setattr(core, 'extract_fragment_counts', lambda *a, **k: (_ for _ in ()).throw(AssertionError('Readiness must not extract')))
    result = adapter.stage_fragle_contract(manifest.parent, workspace, adapter.FragleConfiguration.model_validate(payload), trusted_resources=cap)
    assert result['material_readiness']['BAM_header_and_index_checked']
    bad_workspace = tmp_path / 'bad-owner'; bad_cap = replace(cap, workspace_root=bad_workspace)
    bed.write_text('chr1\t110\t120\n'); payload['target_bed']['sha256'] = sha(bed)
    with pytest.raises(ValueError, match='target BED'):
        adapter.stage_fragle_contract(manifest.parent, bad_workspace, adapter.FragleConfiguration.model_validate(payload), trusted_resources=bad_cap)
    assert not bad_workspace.exists()


def test_incomplete_or_empty_output_never_counts_as_completion(tmp_path):
    output = tmp_path / 'output'; output.mkdir()
    (output / '.complete.json').write_text(json.dumps({'method_id': core.METHOD_ID, 'artifact_sha256': {'summary.json': 'a' * 64}}))
    (output / 'summary.json').write_text('{}')
    with pytest.raises(ValueError, match='every exact flat'):adapter.verify_fragle_outputs(output)


@pytest.mark.parametrize('change', ['owner', 'grant', 'registry', 'manifest', 'hashes', 'analysis', 'symlink'])
def test_snapshot_receipt_cannot_be_spoofed_or_changed(resources, tmp_path, monkeypatch, change):
    owned, workspace, cap, _, _ = staged(tmp_path, monkeypatch, resources)
    receipt = owned.parent / '.snapshot.json'; body = json.loads(receipt.read_text())
    if change == 'owner':body['owner_workspace'] = str(tmp_path / 'foreign')
    elif change == 'grant':body['trusted_grant_id'] = 'model-authored-grant'
    elif change == 'registry':body['trusted_registry_sha256'] = 'a' * 64
    elif change == 'manifest':body['manifest_sha256'] = 'b' * 64
    elif change == 'hashes':body['input_sha256'] = {}
    elif change == 'analysis':body['analysis_started'] = True
    else:
        foreign = tmp_path / 'foreign-receipt.json'; foreign.write_text(receipt.read_text())
        receipt.unlink(); receipt.symlink_to(foreign)
    if change != 'symlink':receipt.write_text(json.dumps(body))
    assert not adapter.fragle_task_specs(owned, workspace, trusted_resources=cap)[0]['ready']
    with pytest.raises(ValueError, match='snapshot'):
        adapter.run_fragle_task(owned, workspace / 'analysis/methods/result', trusted_resources=cap)
    assert not (workspace / 'analysis').exists()


def test_configuration_cancel_on_copy_cleans_only_owned_partial_snapshot(resources, tmp_path, monkeypatch):
    manifest, payload, _ = resources; workspace = tmp_path / 'owner'
    cap, _ = host_capability(tmp_path, monkeypatch, manifest, payload, workspace)
    event = Event(); original_hash = adapter._hash
    def stop_after_copy(path, cancel=None):
        value = original_hash(path, cancel)
        if path.is_relative_to(workspace):event.set()
        return value
    monkeypatch.setattr(adapter, '_hash', stop_after_copy)
    with pytest.raises(InterruptedError):
        adapter.stage_fragle_contract(manifest.parent, workspace, adapter.FragleConfiguration.model_validate(payload), trusted_resources=cap, cancel_event=event)
    assert not list((workspace / 'method_inputs').iterdir()) and manifest.is_file()


def test_configuration_predeclared_wall_budget_and_large_typed_contract(resources, tmp_path, monkeypatch):
    manifest, payload, _ = resources; workspace = tmp_path / 'owner'
    cap, _ = host_capability(tmp_path, monkeypatch, manifest, payload, workspace)
    config = adapter.FragleConfiguration.model_validate(payload)
    times = iter([0., 601.]); monkeypatch.setattr(adapter.time, 'monotonic', lambda: next(times, 601.))
    with pytest.raises(TimeoutError, match='configuration budget'):
        adapter.stage_fragle_contract(manifest.parent, workspace, config, trusted_resources=cap)
    assert not workspace.exists()
    large = json.loads(json.dumps(payload)); large['samples'] = [dict(large['samples'][0], sample_id=f'sample{i}',
        counts=[999999999999] * 350) for i in range(32)]
    config = adapter.FragleConfiguration.model_validate(large)
    with pytest.raises(ValueError, match='typed configuration'):
        adapter.stage_fragle_contract(manifest.parent, workspace, config, trusted_resources=cap)
    assert not workspace.exists()


def test_protocol_mixing_expected_hash_or_source_alias_cannot_be_silently_accepted(resources, tmp_path, monkeypatch):
    manifest, payload, _ = resources; workspace = tmp_path / 'owner'
    cap, _ = host_capability(tmp_path, monkeypatch, manifest, payload, workspace)
    mixed = json.loads(json.dumps(payload)); mixed['samples'].append(dict(mixed['samples'][0], sample_id='sampleB', assay_protocol='different library'))
    with pytest.raises(ValueError, match='single explicitly declared library'):
        adapter.stage_fragle_contract(manifest.parent, workspace, adapter.FragleConfiguration.model_validate(mixed), trusted_resources=cap)
    changed = json.loads(json.dumps(payload)); changed['metadata']['sha256'] = 'a' * 64
    with pytest.raises(ValueError, match='expected SHA256'):
        adapter.stage_fragle_contract(manifest.parent, workspace, adapter.FragleConfiguration.model_validate(changed), trusted_resources=cap)
    alias = json.loads(json.dumps(payload)); alias['lt_weights']['path'] = alias['ht_weights']['path']
    with pytest.raises(ValueError, match='cannot alias'):
        adapter.stage_fragle_contract(manifest.parent, workspace, adapter.FragleConfiguration.model_validate(alias), trusted_resources=cap)
    assert not workspace.exists()


def test_readiness_input_race_and_result_path_escape_are_rejected(resources, tmp_path, monkeypatch):
    owned, workspace, cap, _, _ = staged(tmp_path, monkeypatch, resources)
    original = adapter._inspect_material
    def mutate(spec, paths, event=None):
        result = original(spec, paths, event); paths['metadata'].write_bytes(b'changed during readiness'); return result
    monkeypatch.setattr(adapter, '_inspect_material', mutate)
    task = adapter.fragle_task_specs(owned, workspace, trusted_resources=cap)[0]
    assert not task['ready'] and 'changed during actual readiness' in task['rationale']
    with pytest.raises(ValueError, match='trusted conversation workspace'):
        adapter.run_fragle_task(owned, tmp_path / 'foreign-results', trusted_resources=cap)


def test_hash_consistent_fake_numerical_table_and_stale_controller_cannot_complete(resources, tmp_path, monkeypatch):
    owned, workspace, cap, _, _ = staged(tmp_path, monkeypatch, resources)
    output = workspace / 'analysis/methods/result'
    adapter.run_fragle_task(owned, output, trusted_resources=cap)
    marker = output / '.complete.json'; body = json.loads(marker.read_text())
    table = output / 'fragment_counts.csv'; table.write_text('sample_id,51\nsampleA,350000\n')
    body['artifact_sha256'][table.name] = sha(table); marker.write_text(json.dumps(body))
    with pytest.raises(ValueError, match='sample/feature identities'):adapter.verify_fragle_outputs(output)
    provenance = output / 'provenance.json'; data = json.loads(provenance.read_text()); data['implementation_sha256'] = 'a' * 64
    provenance.write_text(json.dumps(data)); body['artifact_sha256'][provenance.name] = sha(provenance); marker.write_text(json.dumps(body))
    with pytest.raises(ValueError, match='controller/loader/manifest'):adapter.verify_fragle_outputs(output)


def test_manifest_mutation_on_core_entry_is_detected_before_publication(resources, tmp_path, monkeypatch):
    owned, workspace, cap, _, _ = staged(tmp_path, monkeypatch, resources)
    original = core.run_fragment_length_tumor_fraction
    def mutate_then_run(path, output, **kwargs):
        body = json.loads(Path(path).read_text()); body['samples'][0]['assay_protocol'] = 'changed after readiness'
        Path(path).write_text(json.dumps(body)); return original(path, output, **kwargs)
    monkeypatch.setattr(core, 'run_fragment_length_tumor_fraction', mutate_then_run)
    output = workspace / 'analysis/methods/result'
    with pytest.raises(ValueError, match='frozen manifest changed'):
        adapter.run_fragle_task(owned, output, trusted_resources=cap)
    assert not output.exists() and not list(output.parent.glob('.*.staging-*'))

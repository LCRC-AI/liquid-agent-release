"""Explicit selectable source profile, invented paired molecular inputs only."""
import hashlib
import json
from pathlib import Path
from threading import Event
import pytest

from liquidbiopsy_agent.analysis.multiomics_task_adapter import (
    MultiomicsManifest, _numerical_identity, multiomics_task_specs, SOURCE_PROFILE,
)
from test_multiomics_task_integration import source


@pytest.mark.parametrize('method', ['multiomics_factor_model', 'multiomics_supervised_integration'])
def test_unchanged_legacy_and_mofa_identity_equals_prechange_formula(method, tmp_path):
    spec, manifest = source(tmp_path/'source', method)
    from liquidbiopsy_agent.analysis.multiomics_task_adapter import read_multiomics_manifest
    _, _, hashes = read_multiomics_manifest(manifest)
    old_values = spec.model_dump(mode='json')
    del old_values['initialization_profile']; del old_values['convergence_tolerance']
    del old_values['view_order']
    del old_values['infer_heldout_factors']; del old_values['prediction_vote']
    expected = hashlib.sha256(json.dumps([str(manifest.resolve()), old_values, hashes, 1], sort_keys=True).encode()).hexdigest()[:16]
    assert multiomics_task_specs(manifest, tmp_path/'owner')[0]['key'] == 'method_multiomics_'+expected
    assert _numerical_identity(spec) == (old_values, 1)
    if method == 'multiomics_supervised_integration':
        explicit = MultiomicsManifest.model_validate({**spec.model_dump(),
            'initialization_profile': 'legacy_numpy_positive_svd_v1', 'convergence_tolerance': 1e-6})
        assert _numerical_identity(explicit) == (old_values, 1)


@pytest.mark.parametrize('fields', [
    {'initialization_profile': 'guess'}, {'convergence_tolerance': float('nan')},
    {'convergence_tolerance': float('inf')}, {'convergence_tolerance': True},
    {'convergence_tolerance': 0}, {'convergence_tolerance': 1},
])
def test_typed_invalid_numeric_contracts_are_not_admitted(fields, tmp_path):
    spec, _ = source(tmp_path/'source')
    with pytest.raises(ValueError):
        MultiomicsManifest.model_validate({**spec.model_dump(), **fields})


@pytest.mark.parametrize('fields', [{'initialization_profile': SOURCE_PROFILE}, {'convergence_tolerance': 1e-12}])
def test_mofa_rejects_diablo_only_controls(fields, tmp_path):
    spec, _ = source(tmp_path/'source', 'multiomics_factor_model')
    with pytest.raises(ValueError, match='MOFA discovery'):
        MultiomicsManifest.model_validate({**spec.model_dump(), **fields})


def test_effective_profile_tolerance_each_invalidate_task_identity(tmp_path):
    spec, manifest = source(tmp_path/'source')
    keys = []
    for changes in [{}, {'convergence_tolerance': 1e-12},
                    {'initialization_profile': SOURCE_PROFILE},
                    {'initialization_profile': SOURCE_PROFILE, 'convergence_tolerance': 1e-12}]:
        current = MultiomicsManifest.model_validate({**spec.model_dump(), **changes})
        manifest.write_text(current.model_dump_json())
        keys.append(multiomics_task_specs(manifest, tmp_path/'owned')[0]['key'])
    assert len(set(keys)) == 4


def test_actual_typed_source_profile_execution_cache_history_and_tamper(tmp_path):
    from liquidbiopsy_agent.agent.assistant import scan_project_profile, plan_assistant_tasks, execute_assistant_task, _workflow_completion_status
    from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
    from liquidbiopsy_agent.agent.toolcards import verify_task_outputs
    from liquidbiopsy_agent.shell import ShellState
    spec, manifest = source(tmp_path/'source')
    spec = MultiomicsManifest.model_validate({**spec.model_dump(),
        'initialization_profile': SOURCE_PROFILE, 'convergence_tolerance': 1e-12})
    manifest.unlink()
    original = {p.name: p.read_bytes() for p in manifest.parent.iterdir()}
    with conversation_scope('source-profile-owner'):
        tool = ScientificTools(state=ShellState(active_path=str(manifest.parent)), graph=None,
            thread_id='source-profile-owner', emit=lambda _: None, cancel_event=Event())
        configured = tool.call('configure_multiomics', {'contract': {**spec.model_dump(mode='json'), 'view_order': list(spec.views)}})
        assert not tool.runs
        owned_manifest = Path(configured['manifest_path'])
        assert owned_manifest.is_relative_to(ConversationStore().source_workspace('source-profile-owner', manifest.parent))
        profile = scan_project_profile(manifest.parent)
        task = next(t for t in plan_assistant_tasks(profile, goal='Analyze the declared synthetic paired molecular inputs.').tasks
                    if t.key.startswith('method_multiomics_'))
        result = execute_assistant_task(task, profile=profile, cancel_event=Event())
        output = Path(result['output_dir'])
        assert verify_task_outputs(task.key, result)['status'] == 'pass'
        assert _workflow_completion_status(scan_project_profile(manifest.parent), task.key) == 'complete'
        marker = json.loads((output/'.complete.json').read_text())
        assert marker['adapter_version'] == 3
        assert marker['view_order'] == list(spec.views)
        assert marker['initialization_profile'] == SOURCE_PROFILE
        assert marker['convergence_tolerance'] == 1e-12
        model = json.loads((output/'frozen_prediction.json').read_text())
        assert model['options']['initialization_profile'] == SOURCE_PROFILE
        assert model['options']['tolerance'] == 1e-12
        summary = json.loads((output/'summary.json').read_text())
        assert summary['source_kind'] == 'synthetic_fixture' and summary['evaluation']['probabilities'] is False
        assert summary['validation_level'] == 'V2'
        assert summary['implementation_kind'] == 'independent_source_compatible_reimplementation'
        assert summary['diagnostics']['numerical_validation'] == 'V2_scoped_source_first_expansion_centroids'
        assert 'complete_route_author_V2' not in summary['diagnostics']['pending']
        assert 'native_ambiguous_token_voting' in summary['diagnostics']['pending']
        assert summary['diagnostics']['source_validation_scope']['tested_view_counts'] == [2, 3]
        assert 'not a liquid-biopsy assay' in summary['limitations'][2]
        assert 'synthetic fixture establishes engineering behavior only' in summary['limitations'][3]
        assert len(summary['diagnostics']['initialization']) == 2
        assert summary['diagnostics']['initialization_profile'] == SOURCE_PROFILE
        old_files = {p.name: p.read_bytes() for p in output.iterdir() if p.is_file()}
        # New explicitly legacy task has distinct numeric identity and does not overwrite the new-profile history.
        legacy = MultiomicsManifest.model_validate({**spec.model_dump(), 'initialization_profile': None,
            'convergence_tolerance': None})
        tool.call('configure_multiomics', {'contract': {**legacy.model_dump(mode='json'), 'view_order': list(legacy.views)}})
        refreshed = scan_project_profile(manifest.parent)
        all_keys = {t.key for t in plan_assistant_tasks(refreshed, goal='Inspect the declared paired tasks.').tasks}
        assert task.key in all_keys and len({k for k in all_keys if k.startswith('method_multiomics_')}) == 2
        assert {p.name: p.read_bytes() for p in output.iterdir() if p.is_file()} == old_files
        # Actual controller rejects a changed numeric artifact from its completed cache.
        (output/'loadings.csv').write_bytes((output/'loadings.csv').read_bytes()+b'\n')
        assert _workflow_completion_status(scan_project_profile(manifest.parent), task.key) is None
    with conversation_scope('foreign-source-profile-owner'):
        assert not scan_project_profile(manifest.parent).scientific_method_completion_files
    assert {p.name: p.read_bytes() for p in manifest.parent.iterdir()} == original

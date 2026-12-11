from pathlib import Path
from threading import Event
import hashlib
import json

import pandas as pd
import pytest

from liquidbiopsy_agent.agent.conversations import ConversationStore, conversation_scope
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
from liquidbiopsy_agent.analysis.multiomics_task_adapter import multiomics_task_specs, stage_multiomics_contract
from liquidbiopsy_agent.shell import ShellState
from test_multiomics_task_integration import source


def reviewed_source(root):
    spec, manifest = source(root, 'multiomics_factor_model')
    spec = spec.model_copy(update={'infer_heldout_factors': True, 'view_order': list(spec.views)})
    names = {key: view.file for key, view in spec.views.items()}
    names['pairing'] = spec.pairing
    hashes = {key: hashlib.sha256((root / name).read_bytes()).hexdigest() for key, name in names.items()}
    manifest.write_text(spec.model_copy(update={'input_sha256': hashes}).model_dump_json())
    return manifest, hashes


def test_frozen_mofa_registers_reviewed_local_declaration_without_fitting(tmp_path):
    manifest, hashes = reviewed_source(tmp_path / 'source')
    before = manifest.read_bytes()
    with conversation_scope('reviewed-local-mofa'):
        tool = ScientificTools(state=ShellState(active_path=str(manifest.parent)), graph=None,
                               thread_id='reviewed-local-mofa', emit=lambda _: None, cancel_event=Event())
        workspace = ConversationStore().source_workspace('reviewed-local-mofa', manifest.parent)
        external = multiomics_task_specs(manifest, workspace)[0]
        assert not external['ready'] and 'contract="input.method.json"' in ' '.join(external['missing_inputs'])
        result = tool.call('configure_multiomics', {'source_index': 0, 'contract': 'input.method.json'})
        assert not tool.runs and result['analysis_started'] is False
        owned = Path(result['manifest_path'])
        assert owned.is_relative_to(workspace / 'method_inputs')
        assert multiomics_task_specs(owned, workspace)[0]['ready']
        assert json.loads(owned.read_text())['input_sha256'] == hashes
        assert manifest.read_bytes() == before


@pytest.mark.parametrize('change', ['wrong_method', 'train_only', 'no_holdout', 'digest', 'symlink', 'traversal', 'review', 'order'])
def test_reviewed_mofa_rejects_mismatched_or_unsafe_inputs(tmp_path, change):
    src, owner = tmp_path / 'source', tmp_path / 'owner'
    manifest, _ = reviewed_source(src)
    data = json.loads(manifest.read_text())
    if change == 'wrong_method':
        spec, _ = source(tmp_path / 'other', 'multiomics_supervised_integration')
        data = {**spec.model_dump(mode='json'), 'view_order': list(spec.views)}
    elif change == 'train_only':
        data['infer_heldout_factors'] = False
    elif change == 'no_holdout':
        pairing = src / data['pairing']
        d = pd.read_csv(pairing)
        d['role'] = 'train'
        d.to_csv(pairing, index=False)
        data['input_sha256']['pairing'] = hashlib.sha256(pairing.read_bytes()).hexdigest()
    elif change == 'digest':
        data['input_sha256']['pairing'] = '0' * 64
    elif change == 'review':
        data['views']['rna']['qc_passed'] = False
    elif change == 'order':
        del data['view_order']
    manifest.write_text(json.dumps(data))
    if change == 'symlink':
        outside = tmp_path / 'elsewhere.json'
        manifest.rename(outside)
        manifest.symlink_to(outside)
    selection = '../elsewhere.json' if change == 'traversal' else 'input.method.json'
    with pytest.raises(ValueError):
        stage_multiomics_contract(src, owner, selection)
    assert not (owner / 'method_inputs').exists()

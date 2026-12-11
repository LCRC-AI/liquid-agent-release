"""Publication exports use registered frozen figures from the exact owner only."""
import hashlib
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from liquidbiopsy_agent.agent.conversations import ConversationStore
from liquidbiopsy_agent.visualization.figure_export import save_figure, source_root
from liquidbiopsy_agent.web.app import create_app


@pytest.fixture
def figure_api(tmp_path, monkeypatch):
    monkeypatch.setenv('LIQUIDBIOPSY_CONFIG_DIR', str(tmp_path / 'config'))
    monkeypatch.setenv('LIQUID_BIOPSY_TASK_STATE_ROOT', str(tmp_path / 'state'))
    monkeypatch.setenv('LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT', str(tmp_path / 'outputs'))
    monkeypatch.setenv('LIQUID_BIOPSY_DATA_ROOT', str(tmp_path))
    source = tmp_path / 'source'; source.mkdir()
    store = ConversationStore()
    workspace = store.source_workspace('figure-owner', source)
    run = workspace / 'analysis' / 'completed'; run.mkdir(parents=True)
    image = run / 'projection.png'
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.scatter([1., 2., 3.], [2., 1., 4.]); ax.set(title='Scientific result', xlabel='PC1 score', ylabel='PC2 score')
    save_figure(fig, image); plt.close(fig)
    (run / 'report.md').write_text('# Existing report\n\n![Result](projection.png)\n')
    client = TestClient(create_app())
    sid = client.post('/api/session', json={'conversation_id': 'figure-owner'}).json()['session_id']
    assert client.post(f'/api/session/{sid}/dataset', json={'path': str(source)}).status_code == 200
    return client, sid, store, workspace, image


def export_body(client, sid, image, **updates):
    status = client.get(f'/api/session/{sid}/figure-export', params={'path': str(image), 'thread_id': 'figure-owner'})
    assert status.status_code == 200 and status.json()['available']
    return {'thread_id': 'figure-owner', 'path': str(image), 'scene_sha256': status.json()['scene_sha256'], **updates}


@pytest.mark.parametrize('format', ['png', 'svg', 'pdf'])
def test_export_registers_downloadable_format_in_new_owned_run_without_editing_originals(figure_api, format):
    client, sid, _, workspace, image = figure_api
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in image.parent.iterdir() if p.is_file()}
    response = client.post(f'/api/session/{sid}/figure-export', json=export_body(client, sid, image, format=format))
    assert response.status_code == 200, response.text
    payload = response.json()
    target = Path(payload['output_dir'])
    assert target.parent == workspace / 'analysis' / 'figure_exports'
    assert len(target.name) == 32 and all(c in '0123456789abcdef' for c in target.name)
    assert payload['analysis_started'] is False
    artifact = payload['artifact']
    assert artifact['name'] == f'figure.{format}'
    download = client.get(f'/api/session/{sid}/artifact', params={'path': artifact['path'], 'download': True})
    assert download.status_code == 200
    assert f'figure.{format}' in download.headers['content-disposition']
    results = client.get(f'/api/session/{sid}/results').json()
    assert artifact['path'] in {a['path'] for a in results['artifacts']}
    assert not any('.figure_sources' in a['path'] for a in results['artifacts'])
    assert before == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in image.parent.iterdir() if p.is_file()}
    report = (target / 'report.md').read_text()
    assert f'[figure.{format}](figure.{format})' in report


def test_export_rejects_other_conversation_prefix_identity_raw_input_and_unregistered_paths(figure_api, tmp_path):
    client, sid, store, workspace, image = figure_api
    body = export_body(client, sid, image)
    other_source = tmp_path / 'other'; other_source.mkdir()
    other_workspace = store.source_workspace('figure-other', other_source)
    other = other_workspace / 'analysis' / 'other.png'; other.parent.mkdir()
    other.write_bytes(image.read_bytes())
    raw = tmp_path / 'source' / 'raw.png'; raw.write_bytes(image.read_bytes())
    hidden = workspace / '.figure_sources' / 'hidden.png'; hidden.parent.mkdir(); hidden.write_bytes(image.read_bytes())
    for update in [{'thread_id': 'figure-owner-prefix'}, {'thread_id': 'figure-other'},
                   {'path': str(other)}, {'path': str(raw)}, {'path': str(hidden)}]:
        rejected = client.post(f'/api/session/{sid}/figure-export', json={**body, **update})
        assert rejected.status_code == 400, rejected.text
    assert store.read('figure-owner-prefix') is None
    assert not (workspace / 'analysis' / 'figure_exports').exists()


def test_historical_png_keeps_original_download_and_reports_missing_source(figure_api):
    client, sid, _, workspace, image = figure_api
    historical = image.parent / 'historical.png'
    Image.new('RGB', (100, 60), 'white').save(historical)
    status = client.get(f'/api/session/{sid}/figure-export', params={'path': str(historical), 'thread_id': 'figure-owner'})
    assert status.status_code == 200
    assert status.json()['available'] is False
    assert status.json()['reason'] == 'historical_missing_source'
    assert client.get(f'/api/session/{sid}/artifact', params={'path': str(historical), 'download': True}).status_code == 200
    rejected = client.post(f'/api/session/{sid}/figure-export', json={
        'thread_id': 'figure-owner', 'path': str(historical), 'scene_sha256': '0' * 64})
    assert rejected.status_code == 400
    assert not (workspace / 'analysis' / 'figure_exports').exists()


def test_export_checks_exact_scene_hash_and_refuses_changed_private_source(figure_api):
    client, sid, _, workspace, image = figure_api
    body = export_body(client, sid, image)
    assert client.post(f'/api/session/{sid}/figure-export', json={**body, 'scene_sha256': '0' * 64}).status_code == 400
    wrong_mode = {k: v for k, v in body.items() if k != 'scene_sha256'}
    wrong_mode['image_sha256'] = hashlib.sha256(image.read_bytes()).hexdigest()
    assert client.post(f'/api/session/{sid}/figure-export', json=wrong_mode).status_code == 400
    cached = source_root(image) / (body['scene_sha256'] + '.json.gz')
    cached.write_bytes(b'changed source')
    assert client.post(f'/api/session/{sid}/figure-export', json=body).status_code == 400
    assert not (workspace / 'analysis' / 'figure_exports').exists()


def test_historical_pca_export_uses_saved_scores_and_exact_png_identity_without_reanalysis(figure_api):
    client, sid, _, workspace, image = figure_api
    with Image.open(image) as original:
        original.copy().save(image)  # Historical PNG has no frozen-scene tag.
    scores = image.parent / 'projection.csv'
    scores.write_text('sample_id,PC1,PC2\nsample-A,1,2\nsample-B,2,1\nsample-C,3,4\n')
    before = {p.name: p.read_bytes() for p in image.parent.iterdir() if p.is_file()}
    status = client.get(f'/api/session/{sid}/figure-export', params={'path': str(image), 'thread_id': 'figure-owner'})
    assert status.status_code == 200, status.text
    identity = status.json()
    assert identity['available'] and identity['reason'] == 'legacy_source_available'
    assert identity['image_sha256'] == hashlib.sha256(image.read_bytes()).hexdigest()
    body = {'thread_id': 'figure-owner', 'path': str(image), 'format': 'svg'}
    wrong_mode = client.post(f'/api/session/{sid}/figure-export', json={**body, 'scene_sha256': identity['image_sha256']})
    assert wrong_mode.status_code == 400
    result = client.post(f'/api/session/{sid}/figure-export', json={**body, 'image_sha256': identity['image_sha256']})
    assert result.status_code == 200, result.text
    assert result.json()['analysis_started'] is False
    assert Path(result.json()['output_dir']).parent == workspace / 'analysis' / 'figure_exports'
    assert result.json()['artifact']['name'] == 'figure.svg'
    assert before == {p.name: p.read_bytes() for p in image.parent.iterdir() if p.is_file()}


def test_export_refuses_a_private_cache_alias_outside_the_conversation(figure_api, tmp_path):
    client, sid, _, workspace, image = figure_api
    body = export_body(client, sid, image)
    cache = source_root(image)
    foreign_cache = tmp_path / 'another-conversations-private-cache'
    cache.rename(foreign_cache)
    cache.symlink_to(foreign_cache, target_is_directory=True)
    assert client.post(f'/api/session/{sid}/figure-export', json=body).status_code == 400
    assert not (workspace / 'analysis' / 'figure_exports').exists()


@pytest.mark.parametrize('updates', [{'format': 'tiff'}, {'dpi': 601}, {'dpi': 1200}, {'width_mm': 0},
                                    {'font_size': 3}, {'scene_sha256': 'prefix'}, {'locale': 'zh-CN'},
                                    {'scene_sha256': None}, {'image_sha256': '0' * 64}])
def test_export_parameters_are_bounded_and_interface_locale_is_not_forwarded(figure_api, updates):
    client, sid, _, workspace, image = figure_api
    body = export_body(client, sid, image)
    response = client.post(f'/api/session/{sid}/figure-export', json={**body, **updates})
    assert response.status_code == 422
    assert not (workspace / 'analysis' / 'figure_exports').exists()


@pytest.mark.parametrize('dpi', [300,600,900])
def test_simple_dpi_export_preserves_source_size_and_font(figure_api,dpi):
    import json
    from liquidbiopsy_agent.visualization.figure_export import load_scene
    client,sid,_,_,image=figure_api
    scene,_=load_scene(image)
    response=client.post(f'/api/session/{sid}/figure-export',json=export_body(client,sid,image,dpi=dpi))
    assert response.status_code==200,response.text
    result=response.json();path=Path(result['output_dir'])/result['artifact']['name']
    with Image.open(path) as opened:
        assert abs(opened.info['dpi'][0]-dpi)<.1
        assert abs(opened.width/dpi-scene['crop_pixels'][2]/scene['dpi'])<.01
        assert abs(opened.height/dpi-scene['crop_pixels'][3]/scene['dpi'])<.01
    receipt=json.loads((path.parent/'figure-export.json').read_text())
    assert receipt['font_size_pt'] is None and result['analysis_started'] is False

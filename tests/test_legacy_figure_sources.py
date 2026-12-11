"""Historical assay redraw uses explicit frozen CSVs; never screenshot inference."""
from pathlib import Path
import hashlib
import json

import numpy as np
from PIL import Image
import pytest

from liquidbiopsy_agent.visualization import legacy_figure_sources as legacy
from liquidbiopsy_agent.visualization.figure_export import load_scene


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def originals(folder):
    return {path.name: sha(path) for path in folder.iterdir() if path.is_file()}


def make_source(tmp_path, *, heat=False, mapped=True):
    folder = tmp_path / 'historical'; folder.mkdir()
    image = folder / ('feature_profiles.png' if heat else 'projection.png')
    Image.new('RGB', (180, 120), 'white').save(image)
    (folder / 'validated_matrix.csv').write_text('sample_id,gA,gB,gC\n001,10,11,12\n002,20,21,22\n003,30,31,32\n')
    if heat:
        (folder / 'heatmap_values.csv').write_text('sample_id,gC,gA\n002,4.2,\n001,-1.5,0.0\n')
        indices = [[0, 2], [0, 0], [1, 2], [1, 0]]  # deliberately not display order
    else:
        (folder / 'projection.csv').write_text('sample_id,PC1,PC2\n003,3.0,-1.0\n001,1.0,2.0\n002,2.0,0.0\n')
        indices = [2, 0, 1]
    if mapped:
        mapping = {'version': 1, 'image_sha256': sha(image), 'size': [180, 120],
                   'table': 'validated_matrix.csv', 'table_sha256': sha(folder / 'validated_matrix.csv'),
                   'kind': 'cells' if heat else 'samples', 'value_space': 'original source matrix',
                   'display_transform': 'feature_zscore_brbg' if heat else None,
                   'marks': [{'center': [10.0 + i * 20, 20.0], 'index': index} for i, index in enumerate(indices)]}
        image.with_suffix('.png.regions.json').write_text(json.dumps(mapping))
    return image


def test_projection_without_old_map_is_available_readonly_and_keeps_exact_scores(tmp_path, monkeypatch):
    image = make_source(tmp_path, mapped=False)
    (image.parent / 'validated_matrix.csv').unlink()  # an image-only export needs no invented data link
    before = originals(image.parent)
    assert legacy.legacy_source_available(image)
    assert not (tmp_path / 'cache').exists() and originals(image.parent) == before
    drawn = []
    draw = legacy._draw
    def inspect(source):
        fig, ax = draw(source); drawn.append((fig, ax)); return fig, ax
    monkeypatch.setattr(legacy, '_draw', inspect)
    basis = legacy.prepare_legacy_figure(image, tmp_path / 'cache')
    scene, _ = load_scene(basis)
    assert scene['axes'][0]['title'] == 'Stored PCA scores'
    np.testing.assert_array_equal(drawn[0][1].collections[0].get_offsets(), [[3., -1.], [1., 2.], [2., 0.]])
    assert not basis.with_suffix('.png.regions.json').exists()
    assert not list((tmp_path / 'cache').rglob('*.csv'))
    assert originals(image.parent) == before
    assert legacy.prepare_legacy_figure(image, tmp_path / 'cache') == basis


def test_projection_v3_keeps_original_indices_and_recomputes_final_layout_pixels(tmp_path, monkeypatch):
    image = make_source(tmp_path)
    before = originals(image.parent)
    old = json.loads(image.with_suffix('.png.regions.json').read_text())
    drawn = []; draw = legacy._draw
    def inspect(source):
        fig, ax = draw(source); drawn.append((fig, ax)); return fig, ax
    monkeypatch.setattr(legacy, '_draw', inspect)
    basis = legacy.prepare_legacy_figure(image, tmp_path / 'cache')
    mapping = json.loads(basis.with_suffix('.png.regions.json').read_text())
    assert mapping['version'] == 3
    assert [mark['index'] for mark in mapping['marks']] == [mark['index'] for mark in old['marks']]
    assert mapping['source_figure'] == str(image.resolve()) and mapping['source_figure_sha256'] == sha(image)
    assert mapping['source_mapping_sha256'] == sha(image.with_suffix('.png.regions.json'))
    assert mapping['coordinate_source'] == str(image.with_name('projection.csv').resolve())
    assert mapping['coordinate_sha256'] == sha(image.with_name('projection.csv'))
    assert all(mapping[key] == old[key] for key in ['table', 'table_sha256', 'kind', 'value_space', 'display_transform'])
    xy = drawn[0][1].transData.transform(drawn[0][1].collections[0].get_offsets())
    expected = np.column_stack((xy[:, 0], mapping['size'][1] - xy[:, 1]))
    np.testing.assert_allclose([mark['center'] for mark in mapping['marks']], expected, rtol=0, atol=1e-10)
    assert [mark['center'] for mark in mapping['marks']] != [mark['center'] for mark in old['marks']]
    assert originals(image.parent) == before


def test_heatmap_reuses_frozen_zscores_order_missingness_and_original_cell_indices(tmp_path, monkeypatch):
    image = make_source(tmp_path, heat=True)
    before = originals(image.parent)
    drawn = []; draw = legacy._draw
    def inspect(source):
        fig, ax = draw(source); drawn.append((fig, ax)); return fig, ax
    monkeypatch.setattr(legacy, '_draw', inspect)
    # A visual replay must never estimate a projection or normalize another matrix.
    monkeypatch.setattr(np.linalg, 'svd', lambda *args, **kwargs: pytest.fail('PCA was recomputed'))
    basis = legacy.prepare_legacy_figure(image, tmp_path / 'cache')
    ax = drawn[0][1]
    np.testing.assert_array_equal(np.ma.getdata(ax.images[0].get_array()), [[4.2, np.nan], [-1.5, 0.]])
    np.testing.assert_array_equal(np.ma.getmaskarray(ax.images[0].get_array()), [[False, True], [False, False]])
    assert ax.images[0].get_clim() == (-3, 3)
    assert [label.get_text() for label in ax.get_yticklabels()] == ['002', '001']
    old = json.loads(image.with_suffix('.png.regions.json').read_text())
    mapping = json.loads(basis.with_suffix('.png.regions.json').read_text())
    assert [mark['index'] for mark in mapping['marks']] == [mark['index'] for mark in old['marks']]
    xy = ax.transData.transform([(0., 1.), (1., 1.), (0., 0.), (1., 0.)])
    np.testing.assert_allclose([mark['center'] for mark in mapping['marks']],
                               np.column_stack((xy[:, 0], mapping['size'][1] - xy[:, 1])), rtol=0, atol=1e-10)
    assert mapping['display_transform'] == 'feature_zscore_brbg'
    assert originals(image.parent) == before and not list((tmp_path / 'cache').rglob('*.csv'))
    load_scene(basis)


@pytest.mark.parametrize('change,reason', [
    ('missing_csv', 'coordinate CSV'), ('wrong_columns', 'exactly sample_id'),
    ('nonfinite_pca', 'finite'), ('duplicate_samples', 'unique'), ('changed_image', 'image changed'),
    ('changed_table', 'source CSV changed'), ('bad_indices', 'indices'),
    ('source_identity_mismatch', 'identities'), ('table_traversal', 'beside'),
    ('coordinate_symlink', 'symbolic link'), ('oversized_csv', 'size limit'),
])
def test_ambiguous_changed_or_unsafe_legacy_sources_are_unavailable(tmp_path, change, reason):
    image = make_source(tmp_path)
    coordinate = image.with_name('projection.csv')
    sidecar = image.with_suffix('.png.regions.json')
    mapping = json.loads(sidecar.read_text())
    if change == 'missing_csv': coordinate.unlink()
    elif change == 'wrong_columns': coordinate.write_text('sample_id,x,y\n001,1,2\n')
    elif change == 'nonfinite_pca': coordinate.write_text('sample_id,PC1,PC2\n001,nan,2\n')
    elif change == 'duplicate_samples': coordinate.write_text('sample_id,PC1,PC2\n001,1,2\n001,3,4\n')
    elif change == 'changed_image': Image.new('RGB', (180, 120), 'red').save(image)
    elif change == 'changed_table': image.with_name('validated_matrix.csv').write_text('sample_id,gA\n001,2\n')
    elif change == 'bad_indices': mapping['marks'][0]['index'] = 999; sidecar.write_text(json.dumps(mapping))
    elif change == 'source_identity_mismatch': coordinate.write_text(coordinate.read_text().replace('003,', 'unknown,'))
    elif change == 'table_traversal': mapping['table'] = '../validated_matrix.csv'; sidecar.write_text(json.dumps(mapping))
    elif change == 'coordinate_symlink':
        outside = tmp_path / 'outside.csv'; coordinate.rename(outside); coordinate.symlink_to(outside)
    elif change == 'oversized_csv':
        with coordinate.open('wb') as stream: stream.truncate(legacy.MAX_CSV_BYTES + 1)
    assert not legacy.legacy_source_available(image)
    with pytest.raises(ValueError, match=reason): legacy.prepare_legacy_figure(image, tmp_path / 'cache')
    assert not (tmp_path / 'cache').exists()


@pytest.mark.parametrize('change', ['missing_map', 'wrong_transform', 'duplicate_cell', 'wrong_kind'])
def test_heatmap_requires_explicit_original_display_and_full_cell_mapping(tmp_path, change):
    image = make_source(tmp_path, heat=True)
    sidecar = image.with_suffix('.png.regions.json'); mapping = json.loads(sidecar.read_text())
    if change == 'missing_map': sidecar.unlink()
    elif change == 'wrong_transform': mapping['display_transform'] = None
    elif change == 'duplicate_cell': mapping['marks'][0]['index'] = mapping['marks'][1]['index']
    elif change == 'wrong_kind': mapping['kind'] = 'samples'
    if change != 'missing_map': sidecar.write_text(json.dumps(mapping))
    assert not legacy.legacy_source_available(image)
    with pytest.raises(ValueError): legacy.prepare_legacy_figure(image, tmp_path / 'cache')


def test_existing_unrelated_png_never_gains_a_source_from_a_neighboring_table(tmp_path):
    image = make_source(tmp_path, mapped=False)
    other = image.with_name('historical.png'); image.rename(other)
    assert not legacy.legacy_source_available(other)
    with pytest.raises(ValueError, match='Only stored assay'): legacy.prepare_legacy_figure(other, tmp_path / 'cache')


def test_source_change_during_render_cannot_publish_a_legacy_basis(tmp_path, monkeypatch):
    image = make_source(tmp_path)
    draw = legacy._draw
    def mutate(source):
        result = draw(source)
        source.coordinate.write_text(source.coordinate.read_text().replace('3.0,-1.0', '3.1,-1.0'))
        return result
    monkeypatch.setattr(legacy, '_draw', mutate)
    with pytest.raises(ValueError, match='changed during'): legacy.prepare_legacy_figure(image, tmp_path / 'cache')
    assert not list((tmp_path / 'cache').rglob('basis.png'))
    assert not list((tmp_path / 'cache').glob('*.partial'))


def test_cache_must_stay_outside_original_result_and_inside_its_owner(tmp_path):
    owner = tmp_path / 'owner'; owner.mkdir(); (owner / '.owner.json').write_text('{}')
    image = make_source(owner, mapped=False)
    with pytest.raises(ValueError, match='outside the historical'):
        legacy.prepare_legacy_figure(image, image.parent / 'cache')
    with pytest.raises(ValueError, match='original conversation'):
        legacy.prepare_legacy_figure(image, tmp_path / 'foreign-cache')


@pytest.mark.parametrize('family', ['scatter', 'heatmap'])
def test_real_gallery_v1_v3_v2_selects_the_same_unchanged_source_values(tmp_path, monkeypatch, family):
    """Optional real-cohort acceptance: source locations come from the gallery manifest."""
    import os
    import shutil
    import pandas as pd
    from liquidbiopsy_agent.agent.conversations import ConversationStore
    from liquidbiopsy_agent.agent import figure_selections as selections
    from liquidbiopsy_agent.visualization.figure_export import export_variant, source_root

    gallery = os.environ.get('LIQUID_LEGACY_FIGURE_GALLERY')
    if not gallery:
        pytest.skip('Set LIQUID_LEGACY_FIGURE_GALLERY to the reviewed gallery for real-source acceptance.')
    provenance = json.loads((Path(gallery) / family / 'provenance.json').read_text())
    original = Path(provenance['original_image'])
    old_map = original.with_suffix('.png.regions.json')
    mapping = json.loads(old_map.read_text())
    coordinate = original.with_name('projection.csv' if family == 'scatter' else 'heatmap_values.csv')
    source_table = original.with_name(mapping['table'])
    files = [original, old_map, coordinate, source_table]
    source_hashes = {path: sha(path) for path in files}
    source_names = sorted(path.name for path in original.parent.iterdir())
    assert source_hashes[original] == provenance['original_sha256']
    for record in provenance['frozen_tables']:
        if Path(record['path']) == coordinate:
            assert source_hashes[coordinate] == record['sha256']

    monkeypatch.setenv('LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT', str(tmp_path / 'outputs'))
    monkeypatch.setenv('LIQUID_BIOPSY_TASK_STATE_ROOT', str(tmp_path / 'state'))
    thread = 'legacy-real-' + family
    store = ConversationStore(); store.ensure(thread)
    owned = store.output_root(thread)
    folder = owned / 'analysis' / 'historical'; folder.mkdir(parents=True)
    for path in files:
        shutil.copy2(path, folder / path.name)
    image = folder / original.name
    before = originals(folder)
    assert legacy.legacy_source_available(image) and originals(folder) == before
    monkeypatch.setattr(np.linalg, 'svd', lambda *args, **kwargs: pytest.fail('Real-source PCA was recomputed'))
    basis = legacy.prepare_legacy_figure(image, source_root(image) / 'legacy_sources')
    assert json.loads(basis.with_suffix('.png.regions.json').read_text())['version'] == 3
    output = owned / 'analysis' / 'publication'
    exported = export_variant(image, output, formats=('png',), width_mm=180, dpi=300)
    variant = output / 'figure.png'
    assert exported['analysis_started'] is False
    assert json.loads(variant.with_suffix('.png.regions.json').read_text())['version'] == 2
    maps = [json.loads(path.with_suffix('.png.regions.json').read_text()) for path in (image, basis, variant)]
    assert all([mark['index'] for mark in data['marks']] == [mark['index'] for mark in maps[0]['marks']] for data in maps)
    selected = None
    for index in range(len(maps[0]['marks'])):
        isolated = True
        for data in maps:
            x, y = data['marks'][index]['center']; width, height = data['size']
            within = [i for i, mark in enumerate(data['marks'])
                      if abs(mark['center'][0] - x) <= 2.5 and abs(mark['center'][1] - y) <= 2.5]
            isolated &= within == [index] and 2.5 < x < width - 2.5 and 2.5 < y < height - 2.5
        if isolated:
            selected = index; break
    assert selected is not None, 'Need one isolated actual mark in all three exact mappings.'
    frames = []
    for path, data in zip((image, basis, variant), maps, strict=True):
        x, y = data['marks'][selected]['center']
        crop = selections.crop(thread, path, [x - 2.5, y - 2.5, x + 2.5, y + 2.5])
        assert crop['selection']['selected_marks'] == 1
        record = selections.read(thread, crop['selection']['selection_id'])
        assert record['indices'] == [data['marks'][selected]['index']]
        frames.append(selections.selected_frame(thread, record))
    pd.testing.assert_frame_equal(frames[0], frames[1], check_exact=True)
    pd.testing.assert_frame_equal(frames[0], frames[2], check_exact=True)
    assert originals(folder) == before
    assert {path: sha(path) for path in files} == source_hashes
    assert sorted(path.name for path in original.parent.iterdir()) == source_names
    assert not list((source_root(image) / 'legacy_sources').rglob('*.csv'))

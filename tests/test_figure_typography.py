"""Larger scientific labels retain fixed canvases, data and frozen v1 replay."""
from copy import deepcopy

import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt
from matplotlib.text import Text
import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.visualization.figure_style import apply_plotly_style, plot_context


def test_shared_typography_reaches_axes_ticks_legend_and_colorbar_without_global_mutation():
    before = matplotlib.rcParams.copy()
    with plot_context():
        fig, ax = plt.subplots(figsize=(6, 4), layout='constrained')
        image = ax.imshow([[1, 2], [3, 4]])
        ax.plot([0, 1], [0, 1], label='Observed')
        ax.set(title='Scientific result', xlabel='Declared unit', ylabel='Sample')
        legend = ax.legend()
        colorbar = fig.colorbar(image, ax=ax, label='Measured value')
        fig.canvas.draw()
        assert ax.title.get_fontsize() == 15
        assert ax.xaxis.label.get_fontsize() == ax.yaxis.label.get_fontsize() == 12
        assert ax.get_xticklabels()[0].get_fontsize() == 11
        assert legend.get_texts()[0].get_fontsize() == 11
        assert colorbar.ax.yaxis.label.get_fontsize() == 12
        assert colorbar.ax.get_yticklabels()[0].get_fontsize() == 11
        plt.close(fig)
    assert dict(matplotlib.rcParams) == dict(before)


def test_native_plotly_enlarges_real_text_without_creating_a_monochrome_scatter_colorbar():
    go = pytest.importorskip('plotly.graph_objects')
    fig = go.Figure(go.Scatter(x=[1, 2], y=[3, 4], mode='markers', marker={'color': '#0072B2', 'size': 9}))
    apply_plotly_style(fig)
    marker = fig.to_plotly_json()['data'][0]['marker']
    assert 'colorbar' not in marker and 'coloraxis' not in marker
    assert marker['color'] == '#0072B2'
    assert fig.layout.font.size == 16 and fig.layout.xaxis.tickfont.size == 15
    assert fig.layout.hoverlabel.font.size == 16
    assert list(fig.data[0].x) == [1, 2] and list(fig.data[0].y) == [3, 4]
    heat = go.Figure(go.Heatmap(z=[[1, 2], [3, 4]]))
    apply_plotly_style(heat)
    assert heat.data[0].colorbar.tickfont.size == 15
    assert heat.data[0].colorbar.title.font.size == 17
    numeric = go.Figure(go.Scatter(x=[1, 2], y=[3, 4], marker={'color': [1, 2], 'showscale': True}))
    apply_plotly_style(numeric)
    assert numeric.data[0].marker.colorbar.tickfont.size == 15
    hidden = go.Figure(go.Heatmap(z=[[1, 2], [3, 4]], showscale=False))
    apply_plotly_style(hidden)
    assert hidden.data[0].showscale is False and hidden.data[0].colorbar.tickfont.size is None


def test_frozen_v1_default_font_and_explicit_reference_are_compatible_with_v2(tmp_path):
    from liquidbiopsy_agent.visualization.figure_export import load_scene, replay_scene, save_figure
    with plot_context():
        fig, ax = plt.subplots(figsize=(6, 4))
        ax.plot([1, 2], [3, 4]); ax.set(xlabel='Stored unit', title='Stored title')
        path = tmp_path / 'preview' / 'plot.png'
        save_figure(fig, path); plt.close(fig)
    scene, _ = load_scene(path)
    assert scene['font_reference_size'] == 12 and scene['style_version'] == 'liquid-scientific-2'
    expected = [r['font']['size'] for r in scene['records'] if r['type'] == 'text']
    current = replay_scene(scene, font_size=12)
    assert [text.get_fontsize() for text in current.texts] == pytest.approx(expected)
    legacy = deepcopy(scene); legacy.pop('font_reference_size'); legacy['style_version'] = 'liquid-scientific-1'
    for record in legacy['records']:
        if record['type'] == 'text': record['font']['size'] = 9.
    original = deepcopy(legacy)
    replay = replay_scene(legacy)
    assert all(text.get_fontsize() == 9 for text in replay.texts)
    explicit = replay_scene(legacy, font_size=12)
    assert all(text.get_fontsize() == 12 for text in explicit.texts)
    assert legacy == original
    for figure in (current, replay, explicit): plt.close(figure)


def test_dense_utility_heatmap_keeps_its_8_by_4_canvas_and_all_values(tmp_path, monkeypatch):
    from liquidbiopsy_agent.utils import plotting
    figures = []
    monkeypatch.setattr(plotting, 'save_figure', lambda fig, *a, **kw: figures.append(fig))
    matrix = pd.DataFrame(np.arange(30 * 40).reshape(30, 40),
                          index=[f'participant-{i:02d}-long-plasma-sample-name' for i in range(30)],
                          columns=[f'feature-{i:02d}' for i in range(40)])
    plotting.save_heatmap(matrix, 'Measured feature profile', tmp_path / 'heatmap.png')
    fig, = figures; fig.canvas.draw()
    assert fig.get_size_inches() == pytest.approx([8, 4])
    np.testing.assert_array_equal(np.asarray(fig.axes[0].collections[0].get_array()), matrix.to_numpy())
    pd.testing.assert_frame_equal(pd.read_csv(tmp_path / 'heatmap_values.csv', index_col=0), matrix)
    assert 'all 30 × 40 values retained' in ' '.join(fig.axes[0].get_xlabel().split())
    boxes = [label.get_window_extent(fig.canvas.get_renderer()) for label in fig.axes[0].get_yticklabels()]
    assert all(boxes[i].y0 > boxes[i + 1].y1 for i in range(len(boxes) - 1))
    for text in [fig.axes[0].title, *fig.axes[-1].get_yticklabels(), *fig.axes[0].get_yticklabels()]:
        box = text.get_window_extent(fig.canvas.get_renderer())
        assert box.x0 >= 0 and box.x1 <= fig.bbox.width


def test_dense_utility_pca_keeps_5_by_4_canvas_points_and_readable_identity_callouts():
    from liquidbiopsy_agent.utils.plotting import _pca_figure
    scores = np.column_stack((np.arange(30) / 1e5, np.arange(30) / 1e5))
    ids = [f'participant-{i:02d}-long-plasma-sample-name' for i in range(30)]
    fig, ax = _pca_figure(scores, ids, [.6, .2], 'pca_samples.csv')
    try:
        fig.canvas.draw(); renderer = fig.canvas.get_renderer()
        assert fig.get_size_inches() == pytest.approx([5, 4])
        np.testing.assert_array_equal(ax.collections[0].get_offsets(), scores)
        boxes = [Text.get_window_extent(text, renderer) for text in ax.texts]
        assert all(box.x0 >= 0 and box.y0 >= 0 and box.x1 <= fig.bbox.width and box.y1 <= fig.bbox.height for box in boxes)
        assert all(not a.overlaps(b) for i, a in enumerate(boxes) for b in boxes[i + 1:])
        assert any('All 30 samples' in text.get_text() and 'Full IDs and PC coordinates' in ' '.join(text.get_text().split()) for text in fig.texts)
    finally:
        plt.close(fig)


def test_dense_utility_categories_keep_fixed_canvas_all_values_and_actual_category_order(tmp_path, monkeypatch):
    from liquidbiopsy_agent.utils import plotting
    figures = []
    monkeypatch.setattr(plotting, 'save_figure', lambda fig, *a, **kw: figures.append(fig))
    values = pd.Series(np.arange(16), index=[f'participant-{i:02d}-long-sample-name' for i in range(16)])
    plotting.save_barplot(values, 'Observed count per sample', tmp_path / 'bars.png')
    fig = figures.pop(); fig.canvas.draw()
    assert fig.get_size_inches() == pytest.approx([6, 4])
    assert [bar.get_width() for bar in fig.axes[0].patches] == list(values)
    frame = pd.DataFrame({'category': np.repeat(np.arange(15, -1, -1), 5), 'value': np.tile([1., 2., 3., 4., 5.], 16)})
    plotting.save_violinplot(frame, 'category', 'value', 'Measured distribution per category', tmp_path / 'violins.png')
    fig = figures.pop(); fig.canvas.draw()
    assert fig.get_size_inches() == pytest.approx([9, 4])
    assert len(fig.axes[0].collections) == 16
    identities = pd.read_csv(tmp_path / 'violins_labels.csv')
    assert identities['category'].tolist() == list(range(16))


def test_representative_assay_tight_crops_keep_v1_canvas_and_pixel_dimensions(tmp_path):
    from PIL import Image
    from liquidbiopsy_agent.analysis.assay_tables import _matrix_projection_figure, _matrix_distribution_figure
    from liquidbiopsy_agent.visualization.figure_export import save_figure
    from liquidbiopsy_agent.visualization.figure_regions import save_mapped_figure
    projection = pd.DataFrame({'sample_id': ['a', 'b', 'c'], 'PC1': [1., 2., 4.], 'PC2': [3., 1., 2.]})
    matrix = pd.DataFrame(np.arange(20 * 8).reshape(20, 8), index=[f'Run{i:02}' for i in range(20)])
    reference = {'font.size': 9, 'axes.titlesize': 11, 'axes.titlepad': 12, 'axes.labelsize': 9,
                 'axes.labelpad': 7, 'xtick.labelsize': 8, 'ytick.labelsize': 8,
                 'legend.fontsize': 8, 'legend.title_fontsize': 8}
    sizes = {}
    for baseline in (True, False):
        folder = tmp_path / ('v1-font-reference' if baseline else 'v2'); folder.mkdir()
        with plot_context(), matplotlib.rc_context(reference if baseline else {}):
            fig, ax = (_matrix_projection_figure.__wrapped__ if baseline else _matrix_projection_figure)(projection, 8)
            if baseline: fig._supxlabel.set_fontsize(8)
            projection.to_csv(folder / 'projection.csv', index=False)
            save_mapped_figure(fig, folder / 'projection.png', ax, projection[['PC1', 'PC2']].to_numpy(), [0, 1, 2], folder / 'projection.csv')
            assert fig.get_size_inches() == pytest.approx([6, 5])
            assert ax.title.get_fontsize() == (11 if baseline else 15)
            plt.close(fig)
            fig = (_matrix_distribution_figure.__wrapped__ if baseline else _matrix_distribution_figure)(matrix, matrix, 'Declared abundance unit')
            if baseline:
                for axis in fig.axes:
                    for text in axis.texts: text.set_fontsize(8)
            save_figure(fig, folder / 'distributions.png', dpi=140, bbox_inches='tight')
            assert fig.get_size_inches() == pytest.approx([12, 5.4])
            plt.close(fig)
        for stem in ('projection', 'distributions'):
            with Image.open(folder / (stem + '.png')) as image: sizes[baseline, stem] = image.size
    assert sizes[True, 'projection'] == sizes[False, 'projection']
    assert sizes[True, 'distributions'] == sizes[False, 'distributions']

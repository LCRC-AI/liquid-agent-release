"""Rendering regressions for the specialist adapters; no scientific workers."""
from types import SimpleNamespace

import numpy as np
import pytest


@pytest.fixture
def rendered_figures(monkeypatch):
    """Inspect the real Matplotlib artists before the adapter closes its figure."""
    from liquidbiopsy_agent.visualization import figure_export

    figures = []
    monkeypatch.setattr(figure_export, "save_figure", lambda figure, *args, **kwargs: figures.append(figure))
    return figures


def test_ddpcr_style_preserves_every_event_and_status_overlay(tmp_path, rendered_figures):
    from liquidbiopsy_agent.analysis.ddpcr_clustering import _render

    points = np.array([[1.0, 2.0], [2.0, 3.0], [8.0, 7.0], [9.0, 6.0], [4.0, 4.0]])
    labels = np.array([0, 0, 1, 1, -1])
    statuses = np.array(["initial", "ambiguous", "initial", "rejected", "initial"])
    before = points.copy(), labels.copy(), statuses.copy()
    _render(points, labels, statuses, tmp_path / "droplets.png",
            SimpleNamespace(channel1="FAM", channel2="HEX", well_id="A01"))

    figure, = rendered_figures
    assert figure.get_size_inches() == pytest.approx([7, 5])
    collections = figure.axes[0].collections
    for collection, label in zip(collections[:3], [-1, 0, 1], strict=True):
        np.testing.assert_array_equal(collection.get_offsets(), points[labels == label])
    np.testing.assert_array_equal(collections[3].get_offsets(), points[[1, 3]])
    for actual, original in zip((points, labels, statuses), before, strict=True):
        np.testing.assert_array_equal(actual, original)


def test_large_exai_histograms_keep_all_inputs_and_original_bins(tmp_path, rendered_figures):
    from liquidbiopsy_agent.analysis.cfrna_exai import _plot_qc

    qc = [{"display_label": f"Run {i + 1}", "zero_input_features": i * 10,
           "reconstruction_mae": i / 1000} for i in range(64)]
    _plot_qc(tmp_path, qc)
    figure, = rendered_figures
    assert figure.get_size_inches() == pytest.approx([11, 4.5])
    for axis, key in zip(figure.axes, ["zero_input_features", "reconstruction_mae"], strict=True):
        counts, edges = np.histogram([row[key] for row in qc], bins=30)
        assert [bar.get_height() for bar in axis.patches] == pytest.approx(counts)
        assert [bar.get_x() for bar in axis.patches] == pytest.approx(edges[:-1])
        assert sum(bar.get_height() for bar in axis.patches) == len(qc)


def test_fragmentation_ranking_preserves_sign_order_and_correlation_scale(tmp_path, rendered_figures):
    from liquidbiopsy_agent.analysis.fragmentation_cell_origin import _render

    rows = [{"rank": 1, "cell_id": "Neutrophil reference", "pearson_correlation": -.73},
            {"rank": 2, "cell_id": "B cell reference", "pearson_correlation": -.22},
            {"rank": 3, "cell_id": "Endothelial reference", "pearson_correlation": .31},
            {"rank": None, "cell_id": "Unavailable reference", "pearson_correlation": None}]
    _render(rows, tmp_path / "ranking.png", "Sample 1")
    figure, = rendered_figures
    axis = figure.axes[0]
    assert axis.get_xlim() == pytest.approx((-1, 1))
    assert [bar.get_width() for bar in axis.patches] == pytest.approx([.31, -.22, -.73])
    assert [label.get_text().replace("\n", " ") for label in axis.get_yticklabels()] == [
        "Endothelial reference", "B cell reference", "Neutrophil reference"]


def test_specialist_render_restores_caller_style(tmp_path, rendered_figures):
    import matplotlib as mpl
    from liquidbiopsy_agent.analysis.genellm_task_adapter import _plot

    with mpl.rc_context({"axes.labelsize": 17, "axes.grid": True, "lines.linewidth": 3.25}):
        before = {key: mpl.rcParams[key] for key in ["axes.labelsize", "axes.grid", "lines.linewidth", "axes.prop_cycle"]}
        _plot(tmp_path / "read_qc.png", {"read_statistics": {
            "used_reads": 120, "ambiguous": 7, "short": 3, "sampled_out": 25}})
        assert {key: mpl.rcParams[key] for key in before} == before
    figure, = rendered_figures
    assert [bar.get_height() for bar in figure.axes[0].patches] == [120, 7, 3, 25]

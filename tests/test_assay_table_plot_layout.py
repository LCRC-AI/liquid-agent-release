"""Regression for actual long-unit clipping and clustered PCA label overlap."""
from __future__ import annotations

import hashlib
import json

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis.assay_tables import (
    _matrix_distribution_figure, _matrix_projection_figure, _quantification_figure,
    _matrix_heatmap_figure, _differential_figure, run_assay_table,
)


@pytest.mark.parametrize("units", [
    "log2(1 + abundance in MaxQuant protein-group aggregate intensity, original exported zero encoding)",
    "log2(1 + abundance in " + "X" * 120 + ")",
])
def test_declared_long_units_fit_real_distribution_canvas(units):
    frame = pd.DataFrame(np.arange(20 * 8).reshape(20, 8), index=[f"Run{i:02d}" for i in range(20)])
    fig = _matrix_distribution_figure(np.log2(1 + frame), frame, units)
    try:
        fig.canvas.draw()
        label = fig.axes[0].xaxis.label
        assert "".join(label.get_text().split()) == "".join(units.split())
        box = label.get_window_extent(fig.canvas.get_renderer())
        assert box.x0 >= 0 and box.y0 >= 0
        assert box.x1 <= fig.bbox.width and box.y1 <= fig.bbox.height
        assert fig.axes[0].get_position().height >= .6
    finally:
        plt.close(fig)


def test_many_long_sample_identifiers_have_readable_horizontal_distributions():
    names = [f"participant-{i:02d}-baseline-plasma-replicate-one" for i in range(30)]
    frame = pd.DataFrame(np.arange(30 * 8).reshape(30, 8), index=names)
    fig = _matrix_distribution_figure(np.log2(1 + frame), frame, "log2(1 + relative intensity)")
    try:
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        labels = fig.axes[0].get_yticklabels()
        assert fig.get_size_inches() == pytest.approx([12, max(4, .18 * sum(v.get_text().count('\n') + 1 for v in labels) + 1.8)])
        assert ["".join(v.get_text().split()) for v in labels] == names
        boxes = [v.get_window_extent(renderer) for v in labels]
        assert all(v.x0 >= 0 and v.y0 >= 0 and v.x1 <= fig.bbox.width and v.y1 <= fig.bbox.height for v in boxes)
        assert all(boxes[i].y0 > boxes[i + 1].y1 for i in range(len(boxes) - 1))
        assert not fig.axes[1].get_yticklabels()
    finally:
        plt.close(fig)


def test_quantification_keeps_intervals_and_wraps_long_identifiers():
    names = ["participant-with-a-long-identifier / very-long-target-name", "saturated-target"]
    fig = _quantification_figure(names, np.array([2., np.inf]), np.array([1., 3.]), np.array([4., np.inf]), "copies/uL")
    try:
        fig.canvas.draw()
        ax = fig.axes[0]
        assert fig.get_size_inches() == pytest.approx([8.5, max(3.5, .2 * sum(v.get_text().count('\n') + 1 for v in ax.get_yticklabels()) + 1.5)])
        np.testing.assert_array_equal(ax.lines[0].get_xdata(), [2.])
        np.testing.assert_array_equal(ax.collections[0].get_segments()[0][:, 0], [1., 4.])
        assert any("Saturated" in text.get_text() for text in ax.texts)
        assert ["".join(v.get_text().split()) for v in ax.get_yticklabels()] == ["".join(v.split()) for v in names]
        for label in ax.get_yticklabels():
            assert label.get_window_extent(fig.canvas.get_renderer()).x0 >= 0
    finally:
        plt.close(fig)


def test_heatmap_and_volcano_retain_values_with_redundant_significance_marks():
    heat = pd.DataFrame([[np.nan, -1., 0.], [2., 1., -2.]], index=["sample-A", "sample-B"])
    fig, ax = _matrix_heatmap_figure(heat)
    try:
        assert fig.get_size_inches() == pytest.approx([10, 4])
        np.testing.assert_array_equal(np.ma.getdata(ax.images[0].get_array()), heat.to_numpy())
        np.testing.assert_array_equal(np.ma.getmaskarray(ax.images[0].get_array()), heat.isna().to_numpy())
        assert ax.images[0].get_clim() == (-3, 3)
        assert [v.get_text() for v in ax.get_legend().get_texts()] == ["Missing"]
    finally:
        plt.close(fig)
    result = pd.DataFrame({'log2FoldChange': [-2., 3., .2, np.nan], 'padj': [.01, .02, .6, .03]})
    fig, ax = _differential_figure(result, ("case", "control"))
    try:
        shown = np.concatenate([np.asarray(v.get_offsets()) for v in ax.collections])
        expected = np.column_stack((result.log2FoldChange[:3], -np.log10(result.padj[:3])))
        np.testing.assert_array_equal(shown[np.argsort(shown[:, 0])], expected[np.argsort(expected[:, 0])])
        assert len({v.get_paths()[0].vertices.tobytes() for v in ax.collections}) == 3
    finally:
        plt.close(fig)


def test_clustered_pca_keeps_all_points_without_overlapping_identity_labels():
    projection = pd.DataFrame({"sample_id": [f"sample-{i}" for i in range(20)],
                               "PC1": np.arange(20) / 100000,
                               "PC2": np.arange(20) / 100000})
    fig, ax = _matrix_projection_figure(projection, 17)
    try:
        assert fig.get_size_inches() == pytest.approx([6, 5])
        fig.canvas.draw()
        assert np.array_equal(ax.collections[0].get_offsets(), projection[["PC1", "PC2"]].to_numpy())
        assert not any(text.get_text() in set(projection.sample_id) for text in ax.texts)
        note = next(text for text in fig.texts if "projection.csv" in text.get_text())
        assert note.get_window_extent(fig.canvas.get_renderer()).y1 < ax.bbox.y0
    finally:
        plt.close(fig)


def test_revised_pca_map_selects_exact_original_sample(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.conversations import ConversationStore
    from liquidbiopsy_agent.agent import figure_selections as selection
    monkeypatch.setenv("LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT", str(tmp_path / "outputs"))
    monkeypatch.setenv("LIQUID_BIOPSY_TASK_STATE_ROOT", str(tmp_path / "state"))
    owner = ConversationStore().output_root("plot-layout")
    source = owner / "source"
    source.mkdir()
    frame = pd.DataFrame({"feature_id": ["a", "b", "c"],
                          "one": [2, 3, 9], "two": [7, 5, 2], "three": [11, 1, 4]})
    frame.to_csv(source / "matrix.csv", index=False)
    manifest = source / "input.assay.json"
    manifest.write_text(json.dumps({"assay": "plasma-proteomics", "value_kind": "abundance",
                                    "table": "matrix.csv", "units": "relative intensity"}))
    result = run_assay_table(manifest, source / "result")
    figure = source / "result/projection.png"
    mapped = json.loads(figure.with_suffix(".png.regions.json").read_text())
    assert mapped["version"] == 1 and mapped["kind"] == "samples"
    assert len(mapped["marks"]) == 3
    assert mapped["image_sha256"] == hashlib.sha256(figure.read_bytes()).hexdigest()
    before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
              for path in figure.parent.iterdir() if path.is_file()}
    x, y = mapped["marks"][1]["center"]
    picked = selection.crop("plot-layout", figure, [x - 5, y - 5, x + 5, y + 5])
    record = selection.read("plot-layout", picked["selection"]["selection_id"])
    selected = selection.selected_frame("plot-layout", record)
    assert record["indices"] == [1]
    assert selected.index.tolist() == ["two"]
    assert np.array_equal(selected.to_numpy(), [[7, 5, 2]])
    assert before == {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                      for path in figure.parent.iterdir() if path.is_file()}
    assert "Complete sample identities and scores" in (source / "result/report.md").read_text()
    assert str(figure.with_suffix(".png.regions.json")) in result["generated_files"]

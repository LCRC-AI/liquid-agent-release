"""Presentation changes retain the cfDNA data and original display calculations."""
from pathlib import Path
from types import SimpleNamespace

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.colors import to_rgba
import numpy as np
import pandas as pd
import pytest
import seaborn as sns

from liquidbiopsy_agent.visualization.figure_style import MISSING_COLOR, group_styles, plot_context


def test_group_encodings_match_between_box_observations_and_profiles():
    from liquidbiopsy_agent.visualization.cfdna_plot_suite import _draw_grouped_box_strip
    from liquidbiopsy_agent.visualization.cfdna_raw_signal_suite import _label_lineplot

    data = pd.DataFrame({"label": ["Reference", "Comparison", "Reference", "Comparison"],
                         "position": [1, 1, 2, 2], "value": [0., 2., 1., 3.]})
    styles = group_styles(data.label)
    with plot_context():
        fig, axes = plt.subplots(1, 2)
        plt.sca(axes[0])
        _draw_grouped_box_strip(data, label_col="label", value_col="value")
        _label_lineplot(data, x="position", y="value", ax=axes[1])
        for index, label in enumerate(["Reference", "Comparison"]):
            observations = axes[0].collections[index]
            np.testing.assert_allclose(observations.get_offsets()[:, 1], data.loc[data.label.eq(label), "value"])
            np.testing.assert_allclose(observations.get_facecolors()[0, :3], to_rgba(styles[label]["color"])[:3])
        profiles = {line.get_label(): line for line in axes[1].lines if line.get_label() in styles}
        assert set(profiles) == set(styles)
        for label, line in profiles.items():
            np.testing.assert_allclose(to_rgba(line.get_color()), to_rgba(styles[label]["color"]))
            assert line.get_marker() == styles[label]["marker"]
        plt.close(fig)


def test_vaf_histogram_retains_original_common_bins_and_group_densities(tmp_path, monkeypatch):
    from liquidbiopsy_agent.visualization import cfdna_raw_signal_suite as suite

    data = pd.DataFrame({"sample_id": ["a"] * 5 + ["b"] * 3,
                         "vaf": [0., .01, .05, .2, .8, 0., .02, .4]})
    labeled = data.assign(label=["Reference"] * 5 + ["Comparison"] * 3)
    fig, ax = plt.subplots()
    sns.histplot(data=labeled, x="vaf", hue="label", bins=30, stat="density",
                 common_norm=False, element="step", fill=False, ax=ax)
    original = [(line.get_xdata().copy(), line.get_ydata().copy()) for line in ax.lines]
    plt.close(fig)
    captured = []
    monkeypatch.setattr(suite, "_to_data_path", lambda value, **_: Path(value))
    monkeypatch.setattr(suite, "_load_variant_input", lambda *_, **__: data.copy())
    monkeypatch.setattr(suite, "_load_label_map", lambda *_, **__: (None, {"a": "Reference", "b": "Comparison"}))
    monkeypatch.setattr(suite, "_write_plotly_variant_vaf_distribution", lambda *_, **__: None)
    monkeypatch.setattr(suite, "save_figure", lambda fig, *_, **__: captured.extend(
        (line.get_xdata().copy(), line.get_ydata().copy()) for line in fig.axes[0].lines))
    suite.plot_vaf_distribution(variant_input=tmp_path / "fixture.csv", output_dir=tmp_path / "plots")
    assert len(captured) == len(original) == 2
    for xs, ys in original:
        assert any(np.array_equal(xs, got_x) and np.array_equal(ys, got_y) for got_x, got_y in captured)
    exported = pd.read_csv(tmp_path / "plots/cfdna_raw_variants__vaf_rows.csv")
    np.testing.assert_array_equal(exported.vaf, data.vaf)


def test_interactive_heatmap_keeps_missing_measurements_distinct_from_zero(tmp_path, monkeypatch):
    pytest.importorskip("plotly.express")
    import plotly.graph_objects as go
    from liquidbiopsy_agent.visualization.cfdna_raw_signal_suite import _write_plotly_sample_bin_heatmap

    captured = []
    monkeypatch.setattr(go.Figure, "write_html", lambda self, *_, **__: captured.append(self))
    frame = pd.DataFrame([[0., np.nan], [-1., 2.]], index=["a", "b"], columns=["bin1", "bin2"])
    original = frame.copy(deep=True)
    _write_plotly_sample_bin_heatmap(frame, labels=pd.Series(["Reference", "Comparison"]),
                                    output_dir=tmp_path, source="engineering fixture")
    assert len(captured) == 1
    trace = captured[0].data[0]
    assert np.isnan(np.asarray(trace.z, dtype=float)[0, 1])
    assert np.asarray(trace.z)[0, 0] == 0
    assert trace.hoverongaps is False
    assert captured[0].layout.plot_bgcolor == MISSING_COLOR
    assert any("missing" in annotation.text.lower() for annotation in captured[0].layout.annotations)
    pd.testing.assert_frame_equal(frame, original)


def test_assay_qc_style_keeps_unmeasured_sum_out_of_scatter(tmp_path, monkeypatch):
    from liquidbiopsy_agent.analysis import assay_qc_followup as module

    sample = pd.DataFrame({"observed_features": [2, 2, 0], "observed_sum": [8., 0., np.nan],
                           "missing_fraction": [0., 0., 1.]})
    feature = pd.DataFrame({"missing_fraction": [1 / 3, 1 / 3]})
    captured = []
    monkeypatch.setattr(module, "save_figure", lambda fig, *_, **__: captured.append(
        (fig.axes[0].collections[0].get_offsets().copy(), [text.get_text() for text in fig.axes[0].texts])))
    before = matplotlib.rcParams.copy()
    module._save_sample_qc_overview(sample, feature, SimpleNamespace(units="declared assay units"), tmp_path / "qc.png")
    np.testing.assert_array_equal(captured[0][0], [[8., 0.], [0., 0.]])
    assert any("1 entirely missing" in text for text in captured[0][1])
    assert dict(matplotlib.rcParams) == dict(before)


@pytest.mark.parametrize("kind", ["methylation", "region"])
def test_wide_source_missing_cells_are_masked_without_changing_numerical_matrix(tmp_path, monkeypatch, kind):
    from liquidbiopsy_agent.visualization import cfdna_plot_suite as suite

    source = tmp_path / "input.csv"
    pd.DataFrame({"sample_id": ["a", "b", "c"], "featureA": [1., np.nan, 3.],
                  "featureB": [3., 4., 5.]}).to_csv(source, index=False)
    captured = []
    monkeypatch.setattr(suite, "save_figure", lambda fig, *_, **__: captured.append(
        fig.axes[0].collections[0].get_array().copy()))
    if kind == "methylation":
        result = suite.visualize_methylation_proxy(meth_summary_path=source, output_dir=tmp_path / "out")
    else:
        result = suite.visualize_region_signal_heatmap(region_signal_table=source, output_dir=tmp_path / "out")
    plotted = captured[0]
    assert np.ma.getmaskarray(plotted)[1, 0]
    assert not np.ma.getmaskarray(plotted)[1, 1]
    matrix = pd.read_csv(result["matrix_csv"], index_col=0)
    if kind == "methylation":
        assert matrix.loc["b", "featureA"] == 0  # Original normalization/table contract.
    else:
        expected = np.array([1., 0., 3.])
        expected = (expected - expected.mean()) / expected.std(ddof=1)
        assert matrix.loc["b", "featureA"] == pytest.approx(expected[1])

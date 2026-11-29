"""Frozen prediction display coordinates can be redrawn without fitting."""
import hashlib
import json

import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt
import numpy as np
import pandas as pd
import pytest
from sklearn.calibration import calibration_curve
from sklearn.metrics import precision_recall_curve, roc_curve

from liquidbiopsy_agent.analysis.prediction_study import (
    _CURVE_LABELS, _paired_study_figure, _prediction_curve_data, _prediction_curve_figure,
    _save_prediction_curves,
)


@pytest.mark.parametrize('kind', ['roc', 'precision_recall', 'calibration'])
def test_saved_curve_coordinates_preserve_frozen_values_and_redraw_without_model_access(tmp_path, kind):
    y = np.array([0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1])
    predictions = pd.DataFrame({'logistic': [.1, .7, .3, .8, .6, .8, .2, .6, .4, .4, .9, .9],
                                'rbf_svm': [.2, .8, .1, .9, .3, .9, .2, .7, .5, .6, .7, .8]})
    source = tmp_path / 'validation_predictions.csv'
    predictions.to_csv(source, index=False)
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    metrics = [{'model': name, 'auroc': .8, 'auprc': .75} for name in predictions]
    curves = _prediction_curve_data(kind, y, predictions, metrics)
    x_name, y_name, *_ = _CURVE_LABELS[kind]
    for name in predictions:
        if kind == 'roc':
            xx, yy, _ = roc_curve(y, predictions[name])
        elif kind == 'precision_recall':
            yy, xx, _ = precision_recall_curve(y, predictions[name])
        else:
            yy, xx = calibration_curve(y, predictions[name], n_bins=8, strategy='quantile')
        points = curves[curves.model == name]
        np.testing.assert_array_equal(points[x_name], xx)
        np.testing.assert_array_equal(points[y_name], yy)
    table = tmp_path / (kind + '_curve.csv')
    curves.to_csv(table, index=False)
    restored = pd.read_csv(table, float_precision='round_trip')
    fig = _prediction_curve_figure(restored, kind)
    try:
        assert fig.get_size_inches() == pytest.approx([6.8, 5.7])
        fig.canvas.draw()
        ax = fig.axes[0]
        assert ax.get_xlim() == (0, 1) and ax.get_ylim() == (0, 1)
        for name, line in zip(predictions, ax.lines[:2], strict=True):
            points = curves[curves.model == name]
            np.testing.assert_array_equal(line.get_xdata(), points[x_name])
            np.testing.assert_array_equal(line.get_ydata(), points[y_name])
        assert ax.lines[0].get_marker() != ax.lines[1].get_marker()
        assert ax.lines[0].get_linestyle() != ax.lines[1].get_linestyle()
        legend = ax.get_legend().get_window_extent(fig.canvas.get_renderer())
        assert legend.x0 >= 0 and legend.y0 >= 0
        assert legend.x1 <= fig.bbox.width and legend.y1 <= fig.bbox.height
    finally:
        plt.close(fig)
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before


def test_paired_study_plot_keeps_signed_interval_endpoints_and_long_labels():
    table = pd.DataFrame({'study_a': ['long-study-identifier-one-with-many-features', 'study-2'],
                          'study_b': ['long-study-identifier-two-with-many-features', 'study-3'],
                          'auroc_difference': [-.12, .2], 'ci95_low': [-.24, .1], 'ci95_high': [.01, .3]})
    fig = _paired_study_figure(table)
    try:
        fig.canvas.draw()
        ax = fig.axes[0]
        for index in range(2):
            np.testing.assert_array_equal(ax.lines[2 * index].get_xdata(), table.loc[index, ['ci95_low', 'ci95_high']].to_numpy())
            np.testing.assert_array_equal(ax.lines[2 * index + 1].get_xdata(), [table.loc[index, 'auroc_difference']])
        for label in ax.get_yticklabels():
            assert label.get_window_extent(fig.canvas.get_renderer()).x0 >= 0
    finally:
        plt.close(fig)


def test_prediction_exports_bind_curve_sources_to_frozen_prediction_hash(tmp_path):
    y = np.arange(12) % 2
    predictions = pd.DataFrame({'sample_id': [f'validation-{i}' for i in range(12)],
                                'logistic': [.1, .7, .3, .8, .6, .8, .2, .6, .4, .4, .9, .9]})
    source = tmp_path / 'validation_predictions.csv'
    predictions.to_csv(source, index=False)
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    names = _save_prediction_curves(y, predictions, [{'model': 'logistic', 'auroc': .8, 'auprc': .75}], tmp_path, before)
    assert names == ['roc.png', 'precision_recall.png', 'calibration.png']
    for kind in ['roc', 'precision_recall', 'calibration']:
        saved = json.loads((tmp_path / (kind + '_rendering.json')).read_text())
        table = tmp_path / saved['source_table']
        assert saved['source_table_sha256'] == hashlib.sha256(table.read_bytes()).hexdigest()
        assert saved['predictions_sha256'] == before
        assert saved['frozen_predictions'] == source.name
        for extension in ['png', 'svg']:
            assert (tmp_path / (kind + '.' + extension)).stat().st_size > 1000
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before

from __future__ import annotations

from threading import Event
import multiprocessing
import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis.multiomics_factor_model import MultiomicsCancelled, MultiomicsInputError, ViewSpec
from liquidbiopsy_agent.analysis.multiomics_supervised_integration import (
    DiabloOptions, diablo_component, evaluate_diablo, fit_diablo, keepx_soft_threshold,
    predict_diablo, regression_deflation, tune_diablo,
)


def fixture(n=24, held=4):
    rng = np.random.default_rng(371)
    labels = np.array(["A", "B"] * (n//2))
    contrast = np.where(labels == "A", -1, 1)
    shared = rng.normal(size=n)
    views, rows, specs = {}, [], {}
    for v, sign in [("rna", 1), ("methylation", -1)]:
        a = rng.normal(scale=.7, size=(n, 6))
        a[:, 0] += sign*contrast*2; a[:, 1] += shared*2; a[:, 2] += contrast
        views[v] = pd.DataFrame(a, index=[f"{v}-{i}" for i in range(n)], columns=[f"f{j}" for j in range(6)])
        specs[v] = ViewSpec(v, "plasma", qc_passed=True, batch_reviewed=True)
        for i in range(n):
            rows.append(dict(pair_id=f"p{i:02d}", view_id=v, sample_id=f"{v}-{i}", patient_id=f"patient-{i}",
                             draw_id=f"draw-{i}", aliquot_id=f"{v}-aliquot-{i}", role="test" if i >= n-held else "train"))
    labs = pd.Series(labels[:n-held], index=[f"p{i:02d}" for i in range(n-held)])
    return views, pd.DataFrame(rows), specs, labs


def fit(views, rows, specs, labels, **kw):
    return fit_diablo(views, rows, specs, labels, design=np.array([[0., .2], [.2, 0.]]),
                      keep_x={v: [3, 3] for v in views}, options=DiabloOptions(components=2), **kw)


def test_author_documented_soft_threshold_examples_and_tie_rule():
    np.testing.assert_allclose(keepx_soft_threshold(np.array([.9, -1.2, .23, .11]), 2), [.67, -.97, 0, 0])
    np.testing.assert_allclose(keepx_soft_threshold(np.array([.9, -1.2, .23, .89]), 2), [.01, -.31, 0, 0])
    # Max-rank ties retain all tied maxima, unlike arbitrary top-k truncation.
    np.testing.assert_allclose(keepx_soft_threshold(np.array([2., -2., 2., .5]), 1), [1.5, -1.5, 1.5, 0])


def test_rank_one_exact_joint_component_and_covariance_objective():
    x = np.array([-3., -1., 1., 3.])
    blocks = [x[:, None], (2*x)[:, None], x[:, None]]
    d = np.ones((3, 3))-np.eye(3)
    w, t, crit, converged = diablo_component(blocks, d, [1, 1, 1])
    assert converged
    assert abs(np.corrcoef(t.T)[0, 1]) == pytest.approx(1)
    assert crit[-1] == pytest.approx(np.sum(d * np.cov(t, rowvar=False, ddof=1)))
    assert all(abs(a[0]) == pytest.approx(1) for a in w)


def test_exact_inner_covariance_cancellation_is_explicit_degenerate_gate():
    x = np.array([-3., -1., 1., 3.])
    with pytest.raises(MultiomicsInputError, match="zero covariance"):
        diablo_component([x[:, None], (2*x)[:, None], (-x)[:, None]], np.ones((3,3))-np.eye(3), [1,1,1])


def test_regression_deflation_y_average_is_not_y_self_deflation():
    a = np.array([[-2., 1.], [-1., -1.], [1., -1.], [2., 1.]])
    b = a[:, ::-1].copy()
    y = np.array([[-1., 0.], [-1., 1.], [1., -1.], [1., 0.]])
    t = np.column_stack([a[:, 0], b[:, 0], y[:, 0]])
    r = regression_deflation([a, b, y], t)
    np.testing.assert_allclose(t[:, 0] @ r[0], [0, 0], atol=1e-15)
    expected = np.mean([y - np.outer(t[:, j], t[:, j] @ y/(t[:, j] @ t[:, j])) for j in range(2)], axis=0)
    np.testing.assert_allclose(r[-1], expected)
    assert not np.allclose(r[-1], y - np.outer(t[:, 2], t[:, 2] @ y/(t[:, 2] @ t[:, 2])))


def test_training_projection_reconstructs_scores_and_predictions_are_not_probabilities():
    views, rows, specs, labels = fixture()
    m = fit(views, rows, specs, labels)
    p = predict_diablo(m, views, rows)
    for v in views:
        np.testing.assert_allclose(p.components[v].loc[labels.index], m.components[v], atol=1e-12)
        assert all(len(f) <= 3 for f in m.selected_features[v])
    assert (p.majority_classes.loc[labels.index].iloc[:, -1] == labels).mean() >= .9
    assert m.diagnostics["probabilities"] is False
    assert all(np.all(a >= 0) for a in p.distances.values())
    assert "complete_route_author_V2" in m.diagnostics["pending"]


def test_shuffle_and_heldout_values_cannot_change_model_or_feature_choice():
    views, rows, specs, labels = fixture()
    m = fit(views, rows, specs, labels)
    for v in views:
        ids = rows[(rows.view_id == v) & (rows.role == "test")].sample_id
        views[v].loc[ids] = 1e12
    m2 = fit({v:a.sample(frac=1, random_state=1) for v,a in views.items()}, rows.sample(frac=1), specs, labels.sample(frac=1))
    for v in views:
        np.testing.assert_allclose(m.loadings[v], m2.loadings[v], atol=0, rtol=0)
        assert m.preprocessing[v] == m2.preprocessing[v]


def test_design_coupling_changes_joint_solution():
    views, rows, specs, labels = fixture()
    a = fit_diablo(views, rows, specs, labels, design=np.zeros((2, 2)), keep_x={v:[6] for v in views}, options=DiabloOptions(components=1))
    b = fit_diablo(views, rows, specs, labels, design=np.ones((2, 2))-np.eye(2), keep_x={v:[6] for v in views}, options=DiabloOptions(components=1))
    assert any(not np.allclose(a.loadings[v], b.loadings[v]) for v in views)


@pytest.mark.parametrize("kind", ["missing", "leaked_label", "design", "keep", "nonconverged", "budget"])
def test_invalid_scientific_contracts_are_not_silently_approximated(kind):
    views, rows, specs, labels = fixture()
    kwargs = dict(design=np.zeros((2, 2)), keep_x={v:[3,3] for v in views}, options=DiabloOptions(components=2))
    if kind == "missing": views["rna"].iloc[-1, 0] = np.nan
    if kind == "leaked_label": labels.loc["p23"] = "B"
    if kind == "design": kwargs["design"] = np.array([[0, 2], [2, 0]])
    if kind == "keep": kwargs["keep_x"]["rna"] = [3, 100]
    if kind == "nonconverged": kwargs["options"] = DiabloOptions(components=2, max_iterations=1, tolerance=1e-12)
    if kind == "budget": kwargs["options"] = DiabloOptions(max_memory_bytes=1)
    with pytest.raises(MultiomicsInputError): fit_diablo(views, rows, specs, labels, **kwargs)


def test_prediction_axes_identity_missingness_and_patient_role_gates():
    views, rows, specs, labels = fixture()
    m = fit(views, rows, specs, labels)
    bad = {v: x.copy() for v, x in views.items()}
    bad["rna"] = bad["rna"].drop(columns="f0")
    with pytest.raises(MultiomicsInputError, match="feature axis"): predict_diablo(m, bad, rows)
    changed = rows.copy(); changed.loc[changed.pair_id == "p00", "role"] = "test"
    with pytest.raises(MultiomicsInputError, match="relabel"): predict_diablo(m, views, changed)


def test_centroid_and_vote_ties_remain_explicit_unclassified():
    views, rows, specs, labels = fixture()
    m = fit(views, rows, specs, labels)
    # Exact equal-distance controlled fixture, not a fitted-performance claim.
    for v in views: m.centroids[v][:] = 0
    p = predict_diablo(m, views, rows)
    assert all(x.isna().all().all() for x in p.per_view_classes.values())
    assert p.majority_classes.isna().all().all()


def test_cancel_stops_before_fit():
    views, rows, specs, labels = fixture(); e = Event(); e.set()
    with pytest.raises(MultiomicsCancelled): fit(views, rows, specs, labels, cancel_event=e)


def test_cpu_timeout_discards_result_and_joins_process():
    views, rows, specs, labels = fixture()
    with pytest.raises(MultiomicsCancelled, match="CPU time budget"):
        fit_diablo(views, rows, specs, labels, design=np.zeros((2,2)), keep_x={v:[3] for v in views},
                   options=DiabloOptions(components=1, max_seconds=.001))
    assert not multiprocessing.active_children()


def test_confusion_labels_training_vs_heldout_and_ambiguity_as_error():
    views, rows, specs, labels = fixture()
    m = fit(views, rows, specs, labels); p = predict_diablo(m, views, rows)
    with pytest.raises(MultiomicsInputError, match="Training patients"):
        evaluate_diablo(p, labels)
    r = evaluate_diablo(p, labels, scope="training_resubstitution")
    assert r["accuracy"] >= .9 and r["probabilities"] is False
    held_labels = pd.Series(["A","B","A","B"], index=["p20","p21","p22","p23"])
    p.majority_classes.loc[held_labels.index] = None
    r = evaluate_diablo(p, held_labels)
    assert r["unclassified_count"] == 4 and r["balanced_accuracy"] == 0
    assert r["confusion"]["unclassified"].sum() == 4


def test_tuning_freezes_patient_folds_and_never_reads_external_labels():
    views, rows, specs, labels = fixture(n=24, held=4)
    # Two same-class draws from a single training patient must stay in one fold.
    rows.loc[rows.pair_id == "p02", "patient_id"] = "patient-0"
    candidate = {"design":np.zeros((2,2)), "keep_x":{v:[3] for v in views}, "options":DiabloOptions(components=1)}
    r = tune_diablo(views, rows, specs, labels, [candidate], folds=2, seed=42)
    assert r["held_out_test_labels_used"] is False
    assert r["selected_candidate"] == 0
    assert len(r["results"][0]["fold_balanced_errors"]) == 2
    for fold in r["fold_audit"]:
        assert not set(fold["train_patients"]) & set(fold["held_patients"])
        held_pairs = set(rows.loc[rows.patient_id.isin(fold["held_patients"]), "pair_id"])
        assert all(not set(ids) & held_pairs for ids in fold["preprocessing_training_pairs"].values())
        assert ("p00" in held_pairs) == ("p02" in held_pairs)
    labels.loc["p23"] = "B"
    with pytest.raises(MultiomicsInputError, match="exactly training"):
        tune_diablo(views, rows, specs, labels, [candidate], folds=2)

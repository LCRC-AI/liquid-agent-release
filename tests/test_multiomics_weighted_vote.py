"""Training-frozen DIABLO vote mathematics and legacy prediction compatibility."""
from copy import deepcopy
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis.multiomics_factor_model import MultiomicsInputError
from liquidbiopsy_agent.analysis.multiomics_supervised_integration import (
    DiabloOptions, TRAINING_CORRELATION_WEIGHTED_VOTE, _fit_diablo_local,
    _training_correlation_weights, evaluate_diablo, predict_diablo, tune_diablo,
)
from test_multiomics_supervised_integration import fixture


def _fit(views, pairing, specs, labels, vote="majority"):
    return _fit_diablo_local(views, pairing, specs, labels,
        design=np.array([[0., .2], [.2, 0.]]), keep_x={v: [3, 3] for v in views},
        options=DiabloOptions(components=2, prediction_vote=vote))


def test_training_weights_are_mean_signed_pearson_correlations_not_accuracy():
    # Orthogonal, centered columns make the expected correlations analytic.
    a = np.array([-1., -1., 1., 1.])
    b = np.array([-1., 1., -1., 1.])
    y = np.column_stack([a, b])
    x = np.column_stack([a + .75*b, b + np.sqrt(3)*a])
    weights, correlations = _training_correlation_weights({"rna": pd.DataFrame(7 + 3*x)}, y)
    np.testing.assert_allclose(correlations["rna"], [.8, .5], atol=1e-15)
    assert weights["rna"] == pytest.approx(.65, abs=1e-15)


@pytest.mark.parametrize("kind", ["negative", "zero", "constant_x", "constant_y", "nan", "shape"])
def test_unsupported_weights_never_use_absolute_values_imputation_or_equal_votes(kind):
    a = np.array([-1., -1., 1., 1.])
    b = np.array([-1., 1., -1., 1.])
    y, x = a[:, None], a[:, None].copy()
    if kind == "negative": x *= -1
    if kind == "zero": x = b[:, None]
    if kind == "constant_x": x[:] = 2
    if kind == "constant_y": y = np.ones((4, 1))
    if kind == "nan": x[0] = np.nan
    if kind == "shape": x = np.column_stack([a, b])
    with pytest.raises(MultiomicsInputError):
        _training_correlation_weights({"rna": pd.DataFrame(x)}, y)


def test_weighted_fit_preserves_legacy_latent_solution_and_excludes_heldout_values():
    views, rows, specs, labels = fixture()
    legacy = _fit(views, rows, specs, labels)
    weighted = _fit(views, rows, specs, labels, TRAINING_CORRELATION_WEIGHTED_VOTE)
    assert legacy.vote_weights == {}
    assert legacy.diagnostics["vote"] == "MajorityVote"
    assert "weighted_vote" in legacy.diagnostics["pending"]
    assert weighted.diagnostics["numerical_validation"] == "V1_scoped_training_correlation_weighted_vote"
    scope = weighted.diagnostics["weighted_vote_scope"]
    assert scope["held_out_labels_used"] is False and scope["held_out_values_used"] is False
    assert scope["weight_training_pairs"] == len(labels)
    assert "weighted_vote" not in weighted.diagnostics["pending"]
    for view in views:
        np.testing.assert_array_equal(legacy.loadings[view], weighted.loadings[view])
        np.testing.assert_array_equal(legacy.score_projection[view], weighted.score_projection[view])
        assert weighted.vote_weights[view] == pytest.approx(np.mean(scope["component_correlations"][view]))
        assert 0 <= weighted.vote_weights[view] <= 1
        held_samples = rows.loc[(rows.view_id == view) & (rows.role == "test"), "sample_id"]
        views[view].loc[held_samples] = 1e12
    repeated = _fit({v: a.sample(frac=1, random_state=3) for v, a in views.items()},
                    rows.sample(frac=1, random_state=4), specs, labels.sample(frac=1, random_state=5),
                    TRAINING_CORRELATION_WEIGHTED_VOTE)
    assert repeated.vote_weights == weighted.vote_weights
    assert repeated.preprocessing == weighted.preprocessing


def _disagreeing_model():
    views, rows, specs, labels = fixture()
    model = _fit(views, rows, specs, labels, TRAINING_CORRELATION_WEIGHTED_VOTE)
    # Isolate vote arithmetic after fitting, without claiming fitted performance.
    model.centroids["rna"][0] = 0
    model.centroids["rna"][1] = 1e6
    model.centroids["methylation"][0] = 1e6
    model.centroids["methylation"][1] = 0
    model.vote_weights = {"rna": .75, "methylation": .25}
    return model, views, rows


def test_weighted_vote_resolves_disagreement_and_evaluation_uses_selected_vote():
    model, views, rows = _disagreeing_model()
    prediction = predict_diablo(model, views, rows)
    assert prediction.majority_classes.isna().all().all()
    assert (prediction.weighted_classes == "A").all().all()
    assert prediction.combined_classes is prediction.weighted_classes
    truth = pd.Series("A", index=["p20", "p21", "p22", "p23"])
    measured = evaluate_diablo(prediction, truth)
    assert measured["accuracy"] == 1 and measured["unclassified_count"] == 0
    assert measured["probabilities"] is False


def test_exact_weight_tie_and_any_within_view_tie_remain_unclassified():
    model, views, rows = _disagreeing_model()
    model.vote_weights = {"rna": .5, "methylation": .5}
    assert predict_diablo(model, views, rows).combined_classes.isna().all().all()
    model.vote_weights = {"rna": .75, "methylation": .25}
    model.centroids["methylation"][:] = 0
    prediction = predict_diablo(model, views, rows)
    assert prediction.per_view_classes["methylation"].isna().all().all()
    assert prediction.combined_classes.isna().all().all()


@pytest.mark.parametrize("bad", [{}, {"rna": .7}, {"rna": -.2, "methylation": .7},
    {"rna": 0., "methylation": 0.}, {"rna": float("nan"), "methylation": .7},
    {"rna": 1.5, "methylation": .7},
    {"rna": True, "methylation": .7}, {"rna": .7, "methylation": .3, "other": .1}])
def test_incomplete_or_corrupt_frozen_weights_are_rejected_without_relearning(bad):
    model, views, rows = _disagreeing_model()
    model.vote_weights = bad
    with pytest.raises(MultiomicsInputError, match="Frozen DIABLO training weights"):
        predict_diablo(model, views, rows)


def test_prediction_does_not_relearn_weights_and_default_majority_stays_legacy():
    model, views, rows = _disagreeing_model()
    before = dict(model.vote_weights)
    for scores in model.components.values(): scores[:] = 0
    prediction = predict_diablo(model, views, rows)
    assert model.vote_weights == before
    assert (prediction.combined_classes == "A").all().all()
    legacy = deepcopy(model)
    legacy.options = replace(model.options, prediction_vote="majority")
    legacy.vote_weights = {"bad": float("nan")}
    old = predict_diablo(legacy, views, rows)
    assert old.weighted_classes is None and old.combined_classes is old.majority_classes
    assert old.combined_classes.isna().all().all()


def test_unknown_vote_is_rejected_in_fit_and_frozen_prediction():
    views, rows, specs, labels = fixture()
    with pytest.raises(MultiomicsInputError, match="Unknown DIABLO prediction vote"):
        _fit(views, rows, specs, labels, "automatic")
    model = _fit(views, rows, specs, labels)
    model.options = replace(model.options, prediction_vote="automatic")
    with pytest.raises(MultiomicsInputError, match="Unknown frozen DIABLO prediction vote"):
        predict_diablo(model, views, rows)


def test_weighted_tuning_learns_only_each_patient_fold_and_scores_selected_vote(monkeypatch):
    import liquidbiopsy_agent.analysis.multiomics_supervised_integration as module
    views, rows, specs, labels = fixture()
    fitted = []
    predictions = []
    def fit_fold(*args, **kwargs):
        model = _fit_diablo_local(*args, **kwargs)
        fitted.append(model)
        return model
    original_predict = predict_diablo
    def predict_fold(*args, **kwargs):
        prediction = original_predict(*args, **kwargs)
        predictions.append(prediction)
        # Deliberately disagree with the selected output to detect a stale
        # majority-only tuning read, rather than mirroring its implementation.
        prediction.majority_classes[:] = None
        return prediction
    monkeypatch.setattr(module, "fit_diablo", fit_fold)
    monkeypatch.setattr(module, "predict_diablo", predict_fold)
    candidate = {"design": np.zeros((2, 2)), "keep_x": {v: [3] for v in views},
                 "options": DiabloOptions(components=1, prediction_vote=TRAINING_CORRELATION_WEIGHTED_VOTE)}
    result = tune_diablo(views, rows, specs, labels, [candidate], folds=2, seed=42)
    assert len(fitted) == 2 and result["held_out_test_labels_used"] is False
    for index, (model, prediction, audit) in enumerate(zip(fitted, predictions, result["fold_audit"])):
        scope = model.diagnostics["weighted_vote_scope"]
        assert scope["weight_training_pairs"] == len(model.train_pairs)
        assert set(audit["train_patients"]).isdisjoint(audit["held_patients"])
        held = rows.loc[(rows.role == "train") & rows.patient_id.isin(audit["held_patients"]), "pair_id"].unique()
        truth = labels.reindex(held)
        assigned = prediction.combined_classes.loc[held].iloc[:, -1]
        expected = np.mean([np.mean(assigned[truth == c].to_numpy() != c) for c in sorted(truth.unique())])
        assert result["results"][0]["fold_balanced_errors"][index] == pytest.approx(expected)
        assert expected < 1

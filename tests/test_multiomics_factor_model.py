from __future__ import annotations

import importlib.metadata
import multiprocessing
from threading import Event

import numpy as np
import pandas as pd
import pytest

from liquidbiopsy_agent.analysis.multiomics_factor_model import (
    MofaOptions, MultiomicsCancelled, MultiomicsInputError, ViewSpec,
    align_paired_views, fit_mofa, prepare_training_views,
)


def paired_fixture(n=12, held=4):
    rng = np.random.default_rng(431)
    z = rng.normal(size=(n, 2))
    views, table, specs = {}, [], {}
    for v in ["rna", "methylation"]:
        samples = [f"{v}-sample-{i}" for i in range(n)]
        views[v] = pd.DataFrame(z @ rng.normal(size=(2, 5)) + rng.normal(scale=.2, size=(n, 5)),
                                index=samples, columns=[f"feature-{j}" for j in range(5)])
        specs[v] = ViewSpec(v, "plasma", qc_passed=True, batch_reviewed=True)
        for i, sample in enumerate(samples):
            table.append(dict(pair_id=f"pair-{i:02d}", view_id=v, sample_id=sample, patient_id=f"patient-{i}",
                              draw_id=f"draw-{i}", aliquot_id=f"{v}-aliquot-{i}", role="test" if i >= n-held else "train"))
    return views, pd.DataFrame(table), specs


def test_pairing_is_explicit_order_independent_and_allows_distinct_aliquots():
    views, table, specs = paired_fixture()
    normal = align_paired_views(views, table, specs)
    shuffled = align_paired_views({k: v.sample(frac=1, random_state=2) for k, v in views.items()}, table.sample(frac=1), specs)
    for v in views:
        pd.testing.assert_frame_equal(normal.matrices[v], shuffled.matrices[v])
    assert normal.audit["complete_pair_count"] == 12
    assert normal.audit["role_counts"] == {"train": 8, "test": 4}


@pytest.mark.parametrize("column", ["patient_id", "draw_id", "role"])
def test_conflicting_pair_identity_blocks(column):
    views, table, specs = paired_fixture()
    table.loc[len(table)-1, column] = "train" if column == "role" else "other"
    with pytest.raises(MultiomicsInputError, match="conflicting"):
        align_paired_views(views, table, specs)


@pytest.mark.parametrize("column", ["patient_id", "draw_id", "aliquot_id", "sample_id"])
def test_blank_join_identity_never_inferred(column):
    views, table, specs = paired_fixture()
    table.loc[0, column] = ""
    with pytest.raises(MultiomicsInputError, match="blank"):
        align_paired_views(views, table, specs)


def test_duplicate_join_and_unregistered_rows_have_overlap_audit():
    views, table, specs = paired_fixture()
    with pytest.raises(MultiomicsInputError) as caught:
        align_paired_views(views, pd.concat([table, table.iloc[:1]]), specs)
    assert caught.value.audit["duplicate_pair_views"]
    views["rna"].loc["unregistered"] = 1
    with pytest.raises(MultiomicsInputError) as caught:
        align_paired_views(views, table, specs)
    assert caught.value.audit["unregistered_matrix_samples"]["rna"] == ["unregistered"]


def test_cross_role_patient_leakage_blocks_even_across_draws():
    views, table, specs = paired_fixture()
    table.loc[table.pair_id == "pair-11", "patient_id"] = "patient-0"
    with pytest.raises(MultiomicsInputError, match="patient cannot cross"):
        align_paired_views(views, table, specs)


def test_repeated_assay_aliquot_cannot_masquerade_as_another_pair():
    views, table, specs = paired_fixture()
    first = table[(table.view_id == "rna") & (table.pair_id == "pair-00")].iloc[0]
    idx = table.index[(table.view_id == "rna") & (table.pair_id == "pair-01")][0]
    table.loc[idx, ["patient_id", "draw_id", "aliquot_id"]] = first[["patient_id", "draw_id", "aliquot_id"]].to_numpy()
    with pytest.raises(MultiomicsInputError) as caught:
        align_paired_views(views, table, specs)
    assert caught.value.audit["repeated_assay_aliquots"]


def test_complex_or_boolean_measurements_are_not_cast_to_real_numbers():
    views, table, specs = paired_fixture()
    views["rna"] = views["rna"].astype(complex)
    with pytest.raises(MultiomicsInputError, match="nonnumeric"):
        align_paired_views(views, table, specs)
    views["rna"] = views["rna"].real if hasattr(views["rna"], "real") else views["rna"].apply(lambda s: np.real(s))
    views["rna"]["flag"] = True
    with pytest.raises(MultiomicsInputError, match="nonnumeric"):
        align_paired_views(views, table, specs)


def test_missing_view_stays_nan_and_no_observation_pair_blocks():
    views, table, specs = paired_fixture()
    views["rna"] = views["rna"].drop("rna-sample-0")
    table = table[table.sample_id != "rna-sample-0"]
    with pytest.raises(MultiomicsInputError, match="absent modalities"):
        align_paired_views(views, table, specs)
    paired = align_paired_views(views, table, specs, allow_missing_views=True)
    assert paired.matrices["rna"].loc["pair-00"].isna().all()
    views["methylation"].loc["methylation-sample-0"] = np.nan
    with pytest.raises(MultiomicsInputError, match="no measured feature"):
        align_paired_views(views, table, specs, allow_missing_views=True)


def test_feature_selection_and_scaling_never_use_test_values():
    views, table, specs = paired_fixture()
    views["rna"]["train-constant"] = 7.0
    test_rows = table[(table.view_id == "rna") & (table.role == "test")].sample_id
    views["rna"].loc[test_rows, "train-constant"] = [10, 20, 30, 40]
    prepared = prepare_training_views(align_paired_views(views, table, specs), specs, scale_features=True)
    assert prepared.preprocessing["rna"]["dropped"]["train-constant"] == "zero_training_variance"
    expected = views["rna"].iloc[:8, :5]
    np.testing.assert_allclose(pd.Series(prepared.preprocessing["rna"]["center"]), expected.mean(), atol=2e-15, rtol=0)
    np.testing.assert_allclose(pd.Series(prepared.preprocessing["rna"]["scale"]), expected.std(ddof=1), atol=2e-15, rtol=0)
    views["rna"].loc[test_rows] = 1e20
    again = prepare_training_views(align_paired_views(views, table, specs), specs, scale_features=True)
    assert again.preprocessing == prepared.preprocessing


@pytest.mark.parametrize("kind", ["qc", "batch", "material", "metadata", "infinite", "sentinel", "resource", "nonnumeric"])
def test_contract_and_resource_gates(kind):
    views, table, specs = paired_fixture()
    kw = {}
    if kind == "qc": specs["rna"] = ViewSpec("rna", "plasma", batch_reviewed=True)
    if kind == "batch": specs["rna"] = ViewSpec("rna", "plasma", qc_passed=True)
    if kind == "material": specs["rna"] = ViewSpec("rna", "serum", qc_passed=True, batch_reviewed=True)
    if kind == "metadata": specs["rna"] = ViewSpec("rna", "plasma", qc_passed=True, batch_reviewed=True, metadata_features=("feature-0",))
    if kind == "infinite": views["rna"].iloc[0, 0] = np.inf
    if kind == "sentinel": views["rna"].iloc[0, 0] = -2147483648
    if kind == "resource": kw["max_cells"] = 5
    if kind == "nonnumeric": views["rna"]["bad"] = "class"
    with pytest.raises(MultiomicsInputError): align_paired_views(views, table, specs, **kw)


def test_scale_transform_contract_and_nan_no_zero_imputation():
    views, table, specs = paired_fixture()
    views = {v: np.exp(a) for v, a in views.items()}
    specs = {v: ViewSpec(v, "plasma", scale="positive_linear", transform="log2", qc_passed=True, batch_reviewed=True) for v in views}
    views["rna"].iloc[0, 1] = np.nan
    p = prepare_training_views(align_paired_views(views, table, specs, allow_missing_views=True), specs, allow_nan=True)
    assert np.isnan(p.matrices["rna"].iloc[0, 1])
    views["rna"].iloc[0, 0] = 0
    with pytest.raises(MultiomicsInputError, match="strictly positive"):
        prepare_training_views(align_paired_views(views, table, specs), specs, allow_nan=True)


def test_cancel_and_options_gate_before_optional_engine():
    views, table, specs = paired_fixture()
    event = Event(); event.set()
    with pytest.raises(MultiomicsCancelled): fit_mofa(views, table, specs, cancel_event=event)
    with pytest.raises(MultiomicsInputError, match="Factor count"):
        fit_mofa(views, table, specs, MofaOptions(factors=8))
    with pytest.raises(MultiomicsInputError, match="memory"):
        fit_mofa(views, table, specs, MofaOptions(max_memory_bytes=1))


@pytest.mark.parametrize("options", [MofaOptions(factors=True), MofaOptions(seed=True), MofaOptions(max_iterations=10.5)])
def test_native_scientific_parameters_are_not_silently_coerced(options):
    views, table, specs = paired_fixture()
    with pytest.raises(MultiomicsInputError): fit_mofa(views, table, specs, options)


def _require_native():
    try:
        assert importlib.metadata.version("mofapy2") == "0.7.5"
    except (importlib.metadata.PackageNotFoundError, AssertionError):
        pytest.skip("Optional pinned mofapy2 0.7.5 is not installed in this interpreter.")


def test_native_engine_reconstruction_seed_and_no_global_rng_mutation():
    _require_native()
    views, table, specs = paired_fixture()
    opt = MofaOptions(factors=2, max_iterations=40, scale_views=True, spikeslab_weights=False)
    np.random.seed(71); before = np.random.get_state()
    first = fit_mofa(views, table, specs, opt)
    second = fit_mofa(views, table, specs, opt)
    after = np.random.get_state()
    assert all(np.array_equal(x, y) for x, y in zip(before, after))
    assert list(first.factors.index) == [f"pair-{i:02d}" for i in range(8)]
    assert first.diagnostics["excluded_pairs"] == [f"pair-{i:02d}" for i in range(8, 12)]
    np.testing.assert_allclose(first.factors, second.factors, rtol=0, atol=0)
    assert np.isfinite(first.elbo).all() and len(first.elbo) > 10
    for v in views:
        np.testing.assert_allclose(first.reconstruction[v], first.factors.to_numpy() @ first.loadings[v].to_numpy().T)
    assert not multiprocessing.active_children()


def test_native_missing_view_works_and_bounded_timeout_cleans_child():
    _require_native()
    views, table, specs = paired_fixture()
    views["rna"].loc["rna-sample-0"] = np.nan
    r = fit_mofa(views, table, specs, MofaOptions(factors=2, max_iterations=30, spikeslab_weights=False))
    assert r.diagnostics["missingness"]["rna"]["whole_view_missing_pairs"] == ["pair-00"]
    assert np.isfinite(r.factors).all().all()
    with pytest.raises(MultiomicsCancelled, match="time budget"):
        fit_mofa(views, table, specs, MofaOptions(factors=2, max_iterations=1000, max_seconds=.001))
    assert not multiprocessing.active_children()

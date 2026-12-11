"""Analytic/synthetic V1 tests, deliberately not claimed as an MSstats V2 oracle."""
import math
from threading import Event

import numpy as np
import pandas as pd
import pytest
from scipy import linalg, optimize, stats

from liquidbiopsy_agent.analysis.proteomics_feature_statistics import (
    PendingProteomicsBranch, ProteomicsStatisticsOptions, UnsupportedProteomicsDesign,
    analyze_feature_table, benjamini_hochberg, convert_maxquant, convert_spectronaut,
    fit_gaussian_left_censored_candidate, fit_independent_protein,
    gaussian_left_censored_objective, gaussian_left_censored_information,
    median_polish, prepare_censored_features, prepare_log_abundances,
    fit_protein_model, fit_gaussian_reml, gaussian_reml_objective,
)


def feature_table(*, technical=False, single_feature=False):
    log_values = [9, 11, 13, 15, 15, 17, 19, 21] if technical else [10, 12, 16, 18]
    rows = []
    for protein in ("P1", "P2"):
        for index, log_value in enumerate(log_values):
            group = "A" if index < len(log_values) // 2 else "B"
            subject = (index // 2 if technical else index) + 1
            if protein == "P2":
                log_value = 12 + (index % 2) * 2
            for feature in range(1 if single_feature else 2):
                rows.append(dict(ProteinName=protein, PeptideSequence=f"{protein}_pep{feature}",
                    PrecursorCharge=2, FragmentIon=None, ProductCharge=None, IsotopeLabelType="L",
                    Condition=group, BioReplicate=f"s{subject}", Run=f"r{index + 1}",
                    Intensity=float(2 ** (log_value + 2 * feature))))
    return pd.DataFrame(rows)


def contrast():
    return {"B-A": {"A": -1, "B": 1}}


def options(**changes):
    return ProteomicsStatisticsOptions(profile="dda_maxquant", normalization="none", **changes)


def test_censored_observed_information_matches_independent_gradient_derivatives():
    x = np.column_stack([np.ones(7), [-2, -1, 0, 1, 2, 3, 4]])
    y = np.array([-1.5, -0.7, 0.8, 1.4, 2.7, 2.9, 4.2])
    observed = np.array([False, True, True, False, True, False, True])
    parameters = np.array([0.7, 0.85, math.log(1.3)])
    numeric = np.column_stack([(gaussian_left_censored_objective(parameters + np.eye(3)[i]*1e-6, x, y, observed)[1]
                              - gaussian_left_censored_objective(parameters - np.eye(3)[i]*1e-6, x, y, observed)[1])/2e-6
                              for i in range(3)])
    np.testing.assert_allclose(gaussian_left_censored_information(parameters, x, y, observed), numeric,
                               rtol=2e-7, atol=2e-8)


def test_aft_relative_function_stopping_is_refined_to_analytic_stationarity(monkeypatch):
    from liquidbiopsy_agent.analysis import proteomics_feature_statistics as module
    predictor = np.array([-2., -1., 0., 1., 2.])
    x = np.column_stack([np.ones(5), predictor])
    residual = np.array([1., -2., 2., -2., 1.])
    y = 10 + 3*predictor + residual
    actual_scale = math.sqrt(np.mean(residual**2))
    premature = np.array([10.00003, 2.99998, math.log(actual_scale) + 0.00003])
    monkeypatch.setattr(module.optimize, "minimize", lambda *args, **kwargs: optimize.OptimizeResult(
        success=True, x=premature, fun=gaussian_left_censored_objective(premature,x,y,np.ones(5,bool))[0], nit=1,
        message="CONVERGENCE: RELATIVE REDUCTION OF F"))
    fit = fit_gaussian_left_censored_candidate(y, np.ones(5,bool), x)
    # The exact Gaussian beta score maps to parameter error through the known
    # information inverse; do not demand more precision than the declared score.
    beta_error_bound = 1e-8 * np.abs(np.linalg.inv(x.T@x) * fit.scale**2).sum(axis=1)
    assert np.all(np.abs(fit.coefficients-[10,3]) <= beta_error_bound)
    assert fit.scale == pytest.approx(actual_scale, abs=1e-8)
    assert fit.score_max <= 1e-8 and fit.refinement_iterations > 0


def test_uncensored_aft_covariance_matches_exact_gaussian_observed_information():
    predictor = np.array([-2., -1., 0., 1., 2.])
    x = np.column_stack([np.ones(5), predictor])
    residual = np.array([1., -2., 2., -2., 1.])
    fit = fit_gaussian_left_censored_candidate(10+3*predictor+residual,np.ones(5,bool),x)
    expected = np.zeros((3,3))
    expected[:2,:2] = np.linalg.inv(x.T@x)*np.mean(residual**2)
    expected[2,2] = 1/(2*len(residual))
    np.testing.assert_allclose(fit.covariance,expected,atol=1e-10,rtol=1e-10)
    np.testing.assert_allclose(fit.observed_information@fit.covariance,np.eye(3),atol=1e-10,rtol=0)


def test_complete_feature_statistics_preserves_input_and_matches_analytic_lm():
    table = feature_table()
    original = table.copy(deep=True)
    result = analyze_feature_table(table, contrast(), options())
    pd.testing.assert_frame_equal(table, original)
    assert result.diagnostics["validation_level"] == "V1"
    assert result.diagnostics["original_version_oracle"] == "pending"
    assert not result.diagnostics["R_runtime_used"]
    assert result.protein_summaries.loc[result.protein_summaries.ProteinName.eq("P1"), "LogIntensities"].tolist() == [11, 13, 17, 19]
    row = result.contrasts.set_index("ProteinName").loc["P1"]
    assert row.log2FC == pytest.approx(6)
    assert row.SE == pytest.approx(math.sqrt(2))
    assert row.DF == 2
    assert row.pvalue == pytest.approx(1 - 3 / math.sqrt(10))  # Closed two-sided t tail at df=2.
    assert row.CI_lower == pytest.approx(6 - stats.t.ppf(0.975, 2) * math.sqrt(2))
    assert result.diagnostics["contrast_family_size"] == 2
    assert row["adj.pvalue"] == pytest.approx(2 * row.pvalue)


def test_named_contrast_sign_and_row_column_order_are_stable():
    table = feature_table()
    original = analyze_feature_table(table, contrast(), options()).contrasts
    reordered = analyze_feature_table(table.sample(frac=1, random_state=19),
        {"B-A": {"B": 1, "A": -1}}, options()).contrasts
    pd.testing.assert_frame_equal(original, reordered)
    reversed_result = analyze_feature_table(table, {"A-B": {"B": -1, "A": 1}}, options()).contrasts
    assert np.allclose(original.log2FC, -reversed_result.log2FC)
    assert np.allclose(original.SE, reversed_result.SE)


def test_equalize_medians_uses_the_entire_balanced_feature_family():
    result = analyze_feature_table(feature_table(), contrast(),
        ProteomicsStatisticsOptions(profile="dda_maxquant"))
    offsets = result.normalized_features.groupby("Run").NormalizationOffset.first()
    assert offsets.to_dict() == {"r1": 2.5, "r2": 0.5, "r3": -0.5, "r4": -2.5}
    assert np.allclose(result.normalized_features.groupby("Run").ABUNDANCE.median(), 14.5)
    effects = result.contrasts.set_index("ProteinName").log2FC
    assert effects.to_dict() == {"P1": 3.0, "P2": -3.0}


def test_single_feature_summary_uses_its_measurements_directly():
    result = analyze_feature_table(feature_table(single_feature=True), contrast(), options())
    assert result.protein_summaries.loc[result.protein_summaries.ProteinName.eq("P1"), "LogIntensities"].tolist() == [10, 12, 16, 18]
    assert result.diagnostics["median_polish"]["P1"]["single_feature"]


@pytest.mark.parametrize("change", ["NA", "zero", "one", "absent_cell"])
def test_missing_and_censored_inputs_are_rejected_without_imputation(change):
    table = feature_table()
    if change == "absent_cell":
        table = table.iloc[1:]
    else:
        table.loc[0, "Intensity"] = {"NA": np.nan, "zero": 0, "one": 1}[change]
    with pytest.raises(PendingProteomicsBranch, match="censoring/AFT"):
        analyze_feature_table(table, contrast(), options())


@pytest.mark.parametrize("change", ["negative", "infinity", "duplicate", "matrix", "heavy", "fraction"])
def test_invalid_or_wrong_assay_feature_inputs_are_not_patched_silently(change):
    table = feature_table()
    if change == "negative": table.loc[0, "Intensity"] = -1
    if change == "infinity": table.loc[0, "Intensity"] = np.inf
    if change == "duplicate": table = pd.concat([table, table.iloc[[0]]], ignore_index=True)
    if change == "matrix": table = table[["ProteinName", "Intensity"]]
    if change == "heavy": table["IsotopeLabelType"] = "H"
    if change == "fraction": table["Fraction"] = np.arange(len(table)) % 2
    with pytest.raises(ValueError):
        analyze_feature_table(table, contrast(), options())


@pytest.mark.parametrize("weights", [{"A": 1, "B": 1}, {"A": 0, "B": 0}, {"A": -1, "C": 1}])
def test_invalid_contrast_families_fail_before_fitting(weights):
    with pytest.raises(ValueError):
        analyze_feature_table(feature_table(), {"bad": weights}, options())


def test_paired_subjects_and_mixed_repeat_counts_remain_pending():
    table = feature_table()
    table["BioReplicate"] = table["Run"].map({"r1": "s1", "r2": "s2", "r3": "s1", "r4": "s2"})
    with pytest.raises(PendingProteomicsBranch, match="paired/time-course"):
        analyze_feature_table(table, contrast(), options())
    table = feature_table(technical=True)
    table = table.loc[table.Run.ne("r8")]
    with pytest.raises(PendingProteomicsBranch, match="singleton/repeated"):
        analyze_feature_table(table, contrast(), options())


def test_technical_repeats_use_subject_variance_and_source_df():
    result = analyze_feature_table(feature_table(technical=True), contrast(), options())
    fit = result.model_fits["P1"]
    row = result.contrasts.set_index("ProteinName").loc["P1"]
    assert fit["biological_subjects"] == 4 and fit["runs"] == 8
    assert fit["subject_variance"] == pytest.approx(7)
    assert fit["residual_variance"] == pytest.approx(2)
    assert fit["group_mean_covariance"] == pytest.approx(np.diag([4, 4]))
    assert row.log2FC == pytest.approx(6)
    assert row.SE == pytest.approx(math.sqrt(8))
    assert row.DF == 4  # N-B, not normal inference or treating eight injections as independent subjects.
    assert row.pvalue == pytest.approx(2 * stats.t.sf(6 / math.sqrt(8), 4))


def test_variance_boundary_refits_pooled_residual_variance_without_changing_df():
    data = pd.DataFrame({"Condition": ["A"] * 4 + ["B"] * 4,
        "BioReplicate": ["a1", "a1", "a2", "a2", "b1", "b1", "b2", "b2"],
        "Run": [f"r{i}" for i in range(8)], "LogIntensities": [9, 11, 9, 11, 19, 21, 19, 21]})
    fit = fit_independent_protein(data, ["A", "B"], repeats=2)
    assert fit["subject_variance_boundary"] and fit["subject_variance"] == 0
    assert fit["residual_variance"] == pytest.approx(4 / 3)
    assert fit["group_mean_covariance"] == pytest.approx(np.diag([1 / 3, 1 / 3]))
    assert fit["DF"] == 4


def test_bh_includes_na_family_members_and_preserves_pvalue_ties():
    assert benjamini_hochberg(np.array([0.01, np.nan, 0.04])) == pytest.approx([0.03, np.nan, 0.06], nan_ok=True)
    assert benjamini_hochberg(np.array([0.01, 0.01, 0.03, 1])) == pytest.approx([0.02, 0.02, 0.04, 1])


def test_median_polish_robust_row_summary_and_source_stopping_rule():
    matrix = np.array([[10, 11, 112], [11, 12, 13], [12, 13, 14], [13, 14, 15]], dtype=float)
    result = median_polish(matrix)
    assert result.run_abundance == pytest.approx([11, 12, 13, 14])
    assert result.iterations == 2 and result.converged
    reconstructed = result.overall_effect + result.row_effects[:, None] + result.feature_effects[None, :] + result.residuals
    assert np.allclose(reconstructed, matrix)
    limited = median_polish(matrix, maxiter=1)
    assert limited.iterations == 1 and not limited.converged


def test_median_polish_does_not_turn_a_whole_missing_run_into_a_value():
    with pytest.raises(ValueError, match="Whole missing"):
        median_polish(np.array([[1, 2], [np.nan, np.nan]]))


def test_censor_bounds_are_point99_times_log_abundance_not_raw_intensity():
    table = pd.DataFrame({"ProteinName": ["P"] * 8, "FeatureIdentity": [("p1",)] * 4 + [("p2",)] * 4,
        "Run": ["r1", "r2", "r3", "r4"] * 2,
        "Intensity": [2**10, 2**12, 2**14, np.nan, 2**15, 2**16, 2**17, 2**18],
        "ABUNDANCE": [10, 12, 14, np.nan, 15, 16, 17, 18]})
    output, diagnostics = prepare_censored_features(table)
    assert output.loc[3, "censored"]
    assert output.loc[0, "censored"]  # The default global cutoff also censors the low observed value.
    assert output.loc[3, "newABUNDANCE"] == pytest.approx(0.99 * 12)
    assert output.loc[3, "newABUNDANCE"] != pytest.approx(math.log2(0.99 * 2**12))
    assert output.loc[3, "n_obs_run"] == 1
    assert diagnostics["bound_scale"] == "log2 abundance"
    assert diagnostics["execution_scope"] == "candidate_only"


def test_whole_missing_protein_run_stays_missing_in_censor_candidate():
    table = pd.DataFrame({"ProteinName": ["P"] * 4, "FeatureIdentity": [("p1",)] * 4,
        "Run": ["r1", "r2", "r3", "r4"], "Intensity": [2**10, 2**12, 2**14, np.nan],
        "ABUNDANCE": [10, 12, 14, np.nan]})
    output, _ = prepare_censored_features(table)
    assert output.loc[3, "n_obs_run"] == 0
    assert np.isnan(output.loc[3, "newABUNDANCE"])


def test_zero_iqr_is_rejected_without_algebraic_threshold_shortcut():
    table = pd.DataFrame({"ProteinName": ["P"] * 4, "FeatureIdentity": [("p1",)] * 4,
        "Run": ["r1", "r2", "r3", "r4"], "Intensity": [1024] * 4, "ABUNDANCE": [10] * 4})
    with pytest.raises(ValueError, match="Zero-IQR"):
        prepare_censored_features(table)


def test_log_stage_preserves_missing_origin_and_forces_zero_after_normalization():
    table = pd.DataFrame({"Run": ["r1", "r1", "r2", "r2", "r3", "r3"],
                          "Intensity": [0., 16., 4., 64., np.nan, np.nan]})
    result = prepare_log_abundances(table)
    assert result.OriginalIntensity.iloc[0] == 0
    assert result.Intensity.iloc[0] == 1
    assert result.ABUNDANCE.iloc[0] == 0  # The positive normalization shift cannot revive it.
    assert result.Log2Intensity.iloc[1] == 4
    assert result.loc[result.Run.eq("r3"), "ABUNDANCE"].isna().all()
    assert table.Intensity.iloc[0] == 0


def test_gaussian_censored_likelihood_matches_normal_pdf_cdf_and_numeric_gradient():
    x = np.ones((3, 1))
    y = np.array([1., 0., -1.])
    observed = np.array([True, True, False])
    value, gradient = gaussian_left_censored_objective(np.array([0., 0.]), x, y, observed)
    expected = 0.5 + math.log(2 * math.pi) - math.log(0.5 * math.erfc(1 / math.sqrt(2)))
    assert value == pytest.approx(expected)
    delta = 1e-6
    numerical = []
    for axis in range(2):
        perturb = np.eye(2)[axis] * delta
        high = gaussian_left_censored_objective(perturb, x, y, observed)[0]
        low = gaussian_left_censored_objective(-perturb, x, y, observed)[0]
        numerical.append((high - low) / (2 * delta))
    assert gradient == pytest.approx(numerical, abs=1e-7)


def test_uncensored_aft_candidate_matches_analytic_gaussian_mle_not_zero_fill():
    predictor = np.array([-2, -1, 0, 1, 2], dtype=float)
    x = np.column_stack([np.ones(5), predictor])
    residual = np.array([1, -2, 2, -2, 1])  # Orthogonal to intercept and predictor.
    fit = fit_gaussian_left_censored_candidate(10 + 3 * predictor + residual, np.ones(5, bool), x)
    assert fit.coefficients == pytest.approx([10, 3], abs=1e-7)
    assert fit.scale == pytest.approx(math.sqrt(14 / 5), abs=1e-7)
    assert fit.execution_scope.startswith("candidate_only")


def test_left_censored_candidate_fit_has_stationary_likelihood_and_changes_location():
    x = np.ones((5, 1))
    values, observed = np.array([0., 1., 2., -1., -1.]), np.array([True, True, True, False, False])
    fit = fit_gaussian_left_censored_candidate(values, observed, x)
    assert fit.coefficients[0] < 1
    assert fit.scale > math.sqrt(2 / 3)
    _, score = gaussian_left_censored_objective(np.r_[fit.coefficients, math.log(fit.scale)], x, values, observed)
    assert np.max(np.abs(score)) < 1e-5


def test_aft_rank_failure_has_no_imputation_fallback():
    with pytest.raises(ValueError, match="rank deficient"):
        fit_gaussian_left_censored_candidate(np.arange(5.), np.ones(5, bool), np.ones((5, 2)))
    with pytest.raises(ValueError, match="boolean"):
        fit_gaussian_left_censored_candidate(np.arange(5.), np.array([1, 1, 1, 2, 0]), np.ones((5, 1)))


def maxquant_fixture():
    rows = []
    for index in range(4):
        for peptide in ("_PEPTIDEA_", "_PEPTIDEB_"):
            rows.append({"Protein group IDs": 1, "Modified sequence": peptide, "Charge": 2,
                         "Raw file": f"r{index+1}", "Intensity": 100 + index * 10, "Reverse": ""})
    evidence = pd.DataFrame(rows)
    proteins = pd.DataFrame({"id": [1, 2], "Protein IDs": ["P", "DECOY"], "Reverse": ["", "+"]})
    annotation = pd.DataFrame({"Run": ["r1", "r2", "r3", "r4"], "Condition": ["A", "A", "B", "B"], "BioReplicate": ["s1", "s2", "s3", "s4"]})
    return evidence, proteins, annotation


def test_exact_maxquant_profile_uses_group_identity_and_duplicate_maximum():
    evidence, proteins, annotation = maxquant_fixture()
    duplicated = evidence.iloc[[0]].copy()
    duplicated["Intensity"] = 500
    evidence = pd.concat([evidence, duplicated], ignore_index=True)
    result = convert_maxquant(evidence, proteins, annotation)
    assert len(result.table) == 8
    assert result.table.ProteinName.unique().tolist() == ["P"]
    assert not result.table.PeptideSequence.str.contains("_").any()
    assert result.table.loc[result.table.Run.eq("r1") & result.table.PeptideSequence.eq("PEPTIDEA"), "Intensity"].iloc[0] == 500
    assert result.diagnostics["duplicate_measurements_aggregated"] == 1
    assert result.diagnostics["protein_groups_excluded_rows"] == 1
    assert result.table.FragmentIon.isna().all()


def test_converter_rejects_lossy_run_annotation_collisions():
    evidence, proteins, annotation = maxquant_fixture()
    evidence.loc[evidence["Raw file"].eq("r1"), "Raw file"] = "r.1"
    with pytest.raises(ValueError, match="collide"):
        convert_maxquant(evidence, proteins, annotation)


def test_converter_balances_a_missing_measurement_without_zero_fill():
    evidence, proteins, annotation = maxquant_fixture()
    result = convert_maxquant(evidence.iloc[1:].copy(), proteins, annotation)
    assert len(result.table) == 8
    missing = result.table.loc[result.table.Run.eq("r1") & result.table.PeptideSequence.eq("PEPTIDEA")]
    assert missing.Intensity.isna().all()
    assert missing.MeasurementOrigin.tolist() == ["balanced_missing"]
    assert result.diagnostics["balanced_grid_cells_added"] == 1


def test_label_free_converter_does_not_relabel_tmt_reporter_input():
    evidence, proteins, annotation = maxquant_fixture()
    evidence["Reporter intensity corrected 1"] = 100
    with pytest.raises(UnsupportedProteomicsDesign, match="Reporter/TMT"):
        convert_maxquant(evidence, proteins, annotation)


def test_explicit_time_and_batch_columns_are_not_silently_ignored():
    for column in ("Time", "Batch"):
        table = feature_table()
        table[column] = "declared"
        with pytest.raises(PendingProteomicsBranch, match="metadata will not be discarded"):
            analyze_feature_table(table, contrast(), options())


def test_spectronaut_exact_q_cutoff_na_and_zero_are_distinct():
    rows = []
    for index in range(4):
        for fragment in ("y5", "y6"):
            rows.append({"PG.ProteinGroups": "P", "EG.ModifiedSequence": "PEPTIDE", "FG.Charge": 2,
                "F.FrgIon": fragment, "F.Charge": 1, "R.FileName": f"r{index+1}",
                "R.Condition": "A" if index < 2 else "B", "R.Replicate": f"s{index+1}",
                "F.PeakArea": 100, "EG.Qvalue": 0.01, "PG.Qvalue": 0.01,
                "F.FrgLossType": "noloss", "F.ExcludedFromQuantification": "False"})
    export = pd.DataFrame(rows)
    export.loc[6, "PG.Qvalue"] = 0.0101
    export.loc[7, "EG.Qvalue"] = 0.0101
    result = convert_spectronaut(export)
    last = result.table.loc[result.table.Run.eq("r4")].set_index("FragmentIon")
    assert np.isnan(last.loc["y5", "Intensity"])
    assert last.loc["y6", "Intensity"] == 0
    assert len(result.table) == 8
    assert result.diagnostics["PGQvalue_failed_rows"] == 1
    with pytest.raises(PendingProteomicsBranch):
        analyze_feature_table(result.table, contrast(), ProteomicsStatisticsOptions(profile="dia_spectronaut", normalization="none"))


def test_optional_unsupported_branches_and_scale_cannot_be_enabled_by_options():
    with pytest.raises(PendingProteomicsBranch):
        options(missing_policy="AFT")
    with pytest.raises(UnsupportedProteomicsDesign):
        options(intensity_scale="log2")


def test_cancellation_returns_no_completed_analysis():
    event = Event()
    event.set()
    with pytest.raises(InterruptedError, match="cancelled"):
        analyze_feature_table(feature_table(), contrast(), options(), cancel_event=event)
    with pytest.raises(InterruptedError, match="cancelled"):
        fit_gaussian_left_censored_candidate(np.arange(5.), np.ones(5, bool), np.ones((5, 1)), cancel_event=event)


def paired_summaries(*, technical=False):
    rows = []
    for i, (baseline, change) in enumerate(zip([10., 20., 30., 40.], [-.5, 1.5, 3.5, 2.5])):
        for group, abundance in [('A', baseline), ('B', baseline + change)]:
            for repeat in range(2 if technical else 1):
                rows.append(dict(Condition=group, BioReplicate=f's{i}', Run=f'{i}{group}{repeat}',
                    LogIntensities=abundance + (repeat - .5) * (1 + i * .1) if technical else abundance))
    return pd.DataFrame(rows)


def summaries_to_features(summaries):
    rows = []
    for row in summaries.to_dict('records'):
        for feature in range(3):
            metadata = {k: v for k, v in row.items() if k != 'LogIntensities'}
            rows.append({**metadata, 'ProteinName': 'P', 'PeptideSequence': f'p{feature}',
                'PrecursorCharge': 2, 'FragmentIon': None, 'ProductCharge': None, 'IsotopeLabelType': 'L',
                'Intensity': 2 ** (row['LogIntensities'] + feature * 2 + .15 * np.sin(feature + len(rows)))})
    return pd.DataFrame(rows)


def test_profiled_reml_gradient_matches_independent_finite_differences():
    data = paired_summaries()
    x = np.column_stack([data.Condition.eq('A'), data.Condition.eq('B')]).astype(float)
    y = data.LogIntensities.to_numpy()
    kernel = (data.BioReplicate.to_numpy()[:, None] == data.BioReplicate.to_numpy()[None, :]).astype(float)
    objective, gradient = gaussian_reml_objective(np.array([2.]), x, y, [kernel])
    # An orthonormal error-contrast likelihood gives REML up to the fixed
    # X-dependent Jacobian constant, independently of the GLS residual formula.
    q = linalg.null_space(x.T)
    v = q.T @ (np.eye(len(y)) + 2 * kernel) @ q
    residual = q.T @ y
    df = len(residual)
    scale = residual @ np.linalg.solve(v, residual) / df
    expected = .5 * (np.linalg.slogdet(v)[1] + df * (np.log(scale) + 1 + np.log(2 * np.pi)) + np.linalg.slogdet(x.T @ x)[1])
    assert objective == pytest.approx(expected, abs=1e-10)
    h = 1e-5
    numerical = (gaussian_reml_objective(np.array([2+h]), x, y, [kernel])[0] - gaussian_reml_objective(np.array([2-h]), x, y, [kernel])[0]) / (2*h)
    assert gradient[0] == pytest.approx(numerical, abs=1e-7)


def test_general_reml_matches_preserved_balanced_formula_and_boundary():
    source = feature_table(technical=True)
    summarized = analyze_feature_table(source, contrast(), options()).protein_summaries
    for protein in summarized.ProteinName.unique():
        data = summarized.loc[summarized.ProteinName.eq(protein)]
        closed = fit_independent_protein(data, ['A', 'B'], repeats=2)
        general = fit_protein_model(data, ['A', 'B'], has_technical_repeats=True)
        assert general['group_means'] == pytest.approx(closed['group_means'], abs=1e-8)
        assert general['group_mean_covariance'] == pytest.approx(closed['group_mean_covariance'], abs=2e-6)
        assert general['subject_variance'] == pytest.approx(closed['subject_variance'], abs=2e-6)
        assert general['residual_variance'] == pytest.approx(closed['residual_variance'], abs=2e-6)
        assert general['DF'] == closed['DF'] == 4


def test_unbalanced_independent_fit_matches_error_contrast_reml_reference():
    rows=[]
    for group, means in [('A', [10., 14., 18.]), ('B', [17., 21., 26.])]:
        for subject, (mean, repeats) in enumerate(zip(means, [2, 3, 4])):
            for repeat in range(repeats):
                rows.append(dict(Condition=group, BioReplicate=f'{group}{subject}', Run=f'{group}{subject}_{repeat}',
                    LogIntensities=mean + (repeat - (repeats-1)/2) * .7))
    data=pd.DataFrame(rows)
    result=fit_independent_protein(data, ['A','B'], repeats=0)
    assert result['branch'] == 'unbalanced_technical_repeats'
    assert result['DF'] == len(data)-6
    x=np.column_stack([data.Condition.eq(g) for g in ['A','B']]).astype(float)
    y=data.LogIntensities.to_numpy()
    k=(data.BioReplicate.to_numpy()[:,None] == data.BioReplicate.to_numpy()[None,:]).astype(float)
    q=linalg.null_space(x.T); e=q.T@y
    def independent_objective(log_ratio):
        v=q.T@(np.eye(len(y))+np.exp(log_ratio)*k)@q
        return np.linalg.slogdet(v)[1]+len(e)*np.log(e@np.linalg.solve(v,e)/len(e))
    oracle=optimize.minimize_scalar(independent_objective,bounds=(-15,15),method='bounded',options={'xatol':1e-9})
    assert result['variance_ratios'][0] == pytest.approx(np.exp(oracle.x), rel=2e-6)
    v=np.eye(len(y))+np.exp(oracle.x)*k
    beta=np.linalg.solve(x.T@np.linalg.solve(v,x), x.T@np.linalg.solve(v,y))
    assert result['group_means'] == pytest.approx(beta, abs=1e-7)
    assert result['runs'] == 18 and result['biological_subjects'] == 6


def test_paired_contrast_matches_closed_paired_variance_and_source_df():
    data=paired_summaries()
    fit=fit_protein_model(data,['A','B'],design='paired')
    difference=np.array([-.5,1.5,3.5,2.5])
    c=np.array([-1.,1.])
    assert c@fit['group_means'] == pytest.approx(difference.mean(),abs=1e-10)
    assert c@fit['group_mean_covariance']@c == pytest.approx(difference.var(ddof=1)/4,rel=1e-7)
    assert fit['DF'] == 3 and fit['DF_design_rank'] == 5
    assert fit['subject_variance'] > 0 and fit['converged']


def test_paired_technical_model_preserves_both_random_terms_and_cell_df():
    data=paired_summaries(technical=True)
    fit=fit_protein_model(data,['A','B'],design='paired',has_technical_repeats=True)
    assert fit['formula'] == 'ABUNDANCE ~ GROUP + (1|SUBJECT) + (1|GROUP:SUBJECT)'
    assert set(fit['random_variance_components']) == {'subject','group_subject'}
    assert fit['DF'] == 8  # Sixteen runs minus eight observed subject/condition cells.
    assert fit['group_subject_variance'] > 0
    assert fit['group_means'][1]-fit['group_means'][0] == pytest.approx(1.75,abs=1e-8)
    assert fit['biological_subjects'] == 4 and fit['runs'] == 16


def test_integrated_paired_statistics_retains_identity_and_named_direction():
    data=summaries_to_features(paired_summaries())
    data['PairID']=data.BioReplicate
    result=analyze_feature_table(data,contrast(),options(design='paired'))
    assert result.diagnostics['branch']=='paired'
    assert result.protein_summaries.PairID.nunique()==4
    row=result.contrasts.iloc[0]
    assert row.log2FC > 1 and row.SE > 0 and row.DF==3
    assert row.pvalue==pytest.approx(2*stats.t.sf(abs(row.Tvalue),3))
    assert row.CI_lower < row.log2FC < row.CI_upper
    reverse=analyze_feature_table(data.sample(frac=1,random_state=2),{'A-B':{'A':1,'B':-1}},options(design='paired'))
    assert reverse.contrasts.iloc[0].log2FC==pytest.approx(-row.log2FC,abs=1e-9)
    assert reverse.contrasts.iloc[0].SE==pytest.approx(row.SE,abs=1e-8)


def time_course_features():
    rows=[]
    for subject,base in enumerate([10.,16.,23.]):
        for time in [0.,15.,30.]:
            rows.append(dict(Run=f'{subject}_{time}',Condition=f'T{int(time)}',BioReplicate=f's{subject}',
                Time=time,LogIntensities=base+time/15*(1+subject*.5)+.1*np.cos(subject+time)))
    return summaries_to_features(pd.DataFrame(rows))


def test_time_course_uses_categorical_groups_and_preserves_units_and_subjects():
    result=analyze_feature_table(time_course_features(),{'T30-T0':{'T0':-1,'T15':0,'T30':1}},options(design='time_course',time_unit='minutes'))
    assert result.diagnostics['time_model']=='categorical GROUP; no continuous slope'
    assert result.diagnostics['time_unit']=='minutes'
    assert result.protein_summaries.Time.tolist()==[0,15,30]*3
    assert result.contrasts.iloc[0].DF==4  # 9 - rank(GROUP + SUBJECT)=9-5.
    assert result.contrasts.iloc[0].log2FC > 2


@pytest.mark.parametrize('change',['missing_time','missing_unit','group_multiple_times','different_subject_pair','disconnected','single_subject'])
def test_repeated_design_contract_failures_are_not_reinterpreted(change):
    data=time_course_features()
    opt=options(design='time_course',time_unit='minutes')
    if change=='missing_time':data=data.drop(columns='Time')
    if change=='missing_unit':
        with pytest.raises(ValueError,match='time_unit'):options(design='time_course')
        return
    if change=='group_multiple_times':data.loc[data.Run.eq('0_0.0'),'Time']=7
    if change=='different_subject_pair':
        data['PairID']=data.BioReplicate; data.loc[data.Run.eq('0_0.0'),'PairID']='alien'
    if change=='disconnected':data['BioReplicate']=data.Condition+'_'+data.BioReplicate
    if change=='single_subject':data['BioReplicate']='s0'
    with pytest.raises(ValueError):analyze_feature_table(data,{'T30-T0':{'T0':-1,'T15':0,'T30':1}},opt)


def missing_feature_fixture():
    rows=[]
    for i in range(6):
        rows.append(dict(Run=f'r{i}',Condition='A' if i<3 else 'B',BioReplicate=f's{i}',LogIntensities=10+i*.7))
    return summaries_to_features(pd.DataFrame(rows))


def test_integrated_aft_predicts_gaussian_location_then_tmp_without_mutating_input():
    table=missing_feature_fixture();table.loc[0,'Intensity']=np.nan
    original=table.copy(deep=True)
    result=analyze_feature_table(table,contrast(),options(missing_policy='censored_aft',max_censor_quantile=None))
    pd.testing.assert_frame_equal(table,original)
    assert not result.diagnostics['protein_failures']
    fit=result.diagnostics['median_polish']['P']['AFT']
    assert fit['formula']=='FEATURE + RUN' and fit['converged'] and fit['score_max']<1e-4
    cells=result.normalized_features.loc[result.normalized_features.Imputed]
    assert len(cells)==1
    row=cells.iloc[0]
    assert row.newABUNDANCE==row.predicted and row.predicted > 0
    assert row.ABUNDANCE_cut==pytest.approx(.99*result.normalized_features.loc[result.normalized_features.FeatureIdentity.map(lambda x:x == row.FeatureIdentity)&~result.normalized_features.censored,'ABUNDANCE'].min())
    assert result.protein_summaries.NumImputedFeature.sum()==1
    assert result.contrasts.iloc[0].SE>0 and result.contrasts.iloc[0].DF==4


def test_zero_symbol_does_not_impute_missing_at_random_and_reports_both_origins():
    table=missing_feature_fixture();table.loc[0,'Intensity']=0.;table.loc[4,'Intensity']=np.nan
    result=analyze_feature_table(table,contrast(),options(missing_policy='censored_aft',censored_symbol='0',max_censor_quantile=None))
    cells=result.normalized_features
    zero=cells.loc[cells.OriginalIntensity.eq(0)].iloc[0]
    random_missing=cells.loc[cells.OriginalIntensity.isna()].iloc[0]
    assert zero.censored and zero.Imputed
    assert not random_missing.censored and not random_missing.Imputed and np.isnan(random_missing.newABUNDANCE)
    assert result.protein_summaries.NumImputedFeature.sum()==1


def test_whole_missing_run_and_unusable_feature_do_not_receive_aft_predictions():
    table=missing_feature_fixture()
    table.loc[table.Run.eq('r0'),'Intensity']=np.nan
    extra=table.loc[table.PeptideSequence.eq('p0')].copy();extra.PeptideSequence='single_observation';extra.Intensity=np.nan
    extra.loc[extra.Run.eq('r1'),'Intensity']=2048.
    result=analyze_feature_table(pd.concat([table,extra],ignore_index=True),contrast(),options(missing_policy='censored_aft',max_censor_quantile=None))
    assert 'r0' not in set(result.protein_summaries.Run)
    assert result.normalized_features.loc[result.normalized_features.Run.eq('r0'),'newABUNDANCE'].isna().all()
    assert not result.normalized_features.loc[result.normalized_features.PeptideSequence.eq('single_observation'),'Imputed'].any()
    assert result.diagnostics['median_polish']['P']['wholly_unmeasured_runs']==['r0']
    assert result.contrasts.iloc[0].DF==3  # Observed five runs, original GROUP-only model.


def test_observed_only_handles_partial_matrix_without_mean_or_zero_imputation():
    table=missing_feature_fixture();table=table.iloc[1:].copy()
    result=analyze_feature_table(table,contrast(),options(missing_policy='observed_only'))
    cells=result.normalized_features.loc[result.normalized_features.MeasurementOrigin.eq('balanced_missing')]
    assert len(cells)==1 and cells.newABUNDANCE.isna().all() and not cells.Imputed.any()
    assert result.protein_summaries.NumImputedFeature.sum()==0
    assert result.contrasts.iloc[0].SE>0


def test_unsummarizable_protein_is_retained_as_na_outside_the_summarized_bh_family():
    table=missing_feature_fixture()
    extra=table.copy();extra.ProteinName='all_missing';extra.Intensity=np.nan
    result=analyze_feature_table(pd.concat([table,extra],ignore_index=True),contrast(),options(missing_policy='observed_only'))
    invalid=result.contrasts.loc[result.contrasts.ProteinName.eq('all_missing')].iloc[0]
    valid=result.contrasts.loc[result.contrasts.ProteinName.eq('P')].iloc[0]
    assert np.isnan(invalid.pvalue) and np.isnan(invalid['adj.pvalue']) and not invalid.family_member
    assert valid['adj.pvalue']==valid.pvalue
    assert result.diagnostics['contrast_family_size']==1 and result.diagnostics['input_proteins']==2


def test_missing_contrast_condition_is_nonestimable_and_has_no_infinite_discovery():
    table=missing_feature_fixture();table.loc[table.Condition.eq('B'),'Intensity']=np.nan
    result=analyze_feature_table(table,contrast(),options(missing_policy='observed_only'))
    row=result.contrasts.iloc[0]
    assert np.isnan(row.log2FC) and np.isnan(row.pvalue) and np.isnan(row['adj.pvalue'])
    assert 'no measured' in row.issue and not result.model_fits['P']['converged']


def test_cooperative_cancel_during_summarization_or_optimizer_returns_no_completed_result():
    event=Event()
    def callback(progress):
        if progress['stage']=='summarization' and progress['completed']==1:event.set()
    with pytest.raises(InterruptedError):
        analyze_feature_table(feature_table(),contrast(),options(),cancel_event=event,progress_callback=callback)
    class CountingEvent:
        count=0
        def is_set(self):
            self.count+=1
            return self.count>5
    with pytest.raises(InterruptedError):
        fit_protein_model(paired_summaries(),['A','B'],design='paired',cancel_event=CountingEvent())


def test_execution_deadline_and_resource_budgets_are_explicit(monkeypatch):
    from liquidbiopsy_agent.analysis import proteomics_feature_statistics as module
    ticks=iter([0.,1.])
    monkeypatch.setattr(module.time,'monotonic',lambda: next(ticks))
    with pytest.raises(TimeoutError):analyze_feature_table(feature_table(),contrast(),options(),timeout_seconds=.1)
    monkeypatch.undo()
    with pytest.raises(ValueError,match='run resource budget'):
        analyze_feature_table(missing_feature_fixture(),contrast(),options(max_model_runs=4))
    with pytest.raises(ValueError,match='resource budget'):
        data=missing_feature_fixture();data.loc[0,'Intensity']=np.nan
        analyze_feature_table(data,contrast(),options(missing_policy='censored_aft',max_design_cells=16,max_censor_quantile=None))


def test_variance_and_aft_fit_failures_have_no_silent_statistical_fallback():
    data=paired_summaries();data.LogIntensities=data.Condition.map({'A':10.,'B':20.})
    with pytest.raises(ValueError,match='zero residual'):
        fit_protein_model(data,['A','B'],design='paired')
    table=missing_feature_fixture();table.Intensity=1024.
    with pytest.raises(ValueError,match='Zero-IQR'):
        analyze_feature_table(table,contrast(),options(missing_policy='censored_aft'))


def test_converters_preserve_explicit_pair_and_time_metadata_for_later_design_validation():
    evidence,proteins,annotation=maxquant_fixture()
    annotation['PairID']=['p1','p2','p1','p2'];annotation['Time']=[0.,0.,1.,1.]
    annotation['BioReplicate']=annotation.PairID
    converted=convert_maxquant(evidence,proteins,annotation)
    assert converted.table.groupby('Run').Time.first().tolist()==[0.,0.,1.,1.]
    assert converted.table.PairID.nunique()==2
    with pytest.raises(PendingProteomicsBranch,match='matching design'):
        analyze_feature_table(converted.table,contrast(),options())


def test_selected_401_skips_aft_without_any_eligible_censored_cell(monkeypatch):
    from liquidbiopsy_agent.analysis import proteomics_feature_statistics as module
    def forbidden(*args,**kwargs):raise AssertionError('survreg must not run without censoring')
    monkeypatch.setattr(module,'fit_gaussian_left_censored_candidate',forbidden)
    data=feature_table(single_feature=True)
    result=analyze_feature_table(data,contrast(),options(missing_policy='censored_aft',max_censor_quantile=None))
    assert all(value['AFT'] is None for value in result.diagnostics['median_polish'].values())
    assert not result.normalized_features.Imputed.any()
    assert result.diagnostics['execution_state']=='complete'
    assert result.contrasts.log2FC.to_list()==[6.,0.]


def test_zero_symbol_random_missing_without_censoring_skips_aft(monkeypatch):
    from liquidbiopsy_agent.analysis import proteomics_feature_statistics as module
    monkeypatch.setattr(module,'fit_gaussian_left_censored_candidate',lambda *args,**kwargs: (_ for _ in ()).throw(AssertionError('no censored rows')))
    data=missing_feature_fixture();data.loc[0,'Intensity']=np.nan
    result=analyze_feature_table(data,contrast(),options(missing_policy='censored_aft',censored_symbol='0',max_censor_quantile=None))
    assert result.diagnostics['median_polish']['P']['AFT'] is None
    assert result.normalized_features.newABUNDANCE.isna().sum()==1
    assert not result.normalized_features.Imputed.any()


def test_all_nonestimable_result_is_explicit_and_cannot_be_read_as_completed_statistics():
    data=missing_feature_fixture();data.loc[data.Condition.eq('B'),'Intensity']=np.nan
    result=analyze_feature_table(data,contrast(),options(missing_policy='observed_only'))
    assert result.diagnostics['execution_state']=='no_estimable_contrasts'
    assert result.diagnostics['estimable_contrasts']==0
    assert result.diagnostics['requested_contrasts']==1


def test_controlled_mixture_scope_matches_technical_group_only_lm_and_is_not_default_biology():
    data=feature_table(technical=True)
    data['BioReplicate']=data.Condition+'_mixture'
    with pytest.raises(UnsupportedProteomicsDesign,match='two biological'):
        analyze_feature_table(data,contrast(),options())
    result=analyze_feature_table(data,contrast(),options(sample_scope='controlled_mixture_validation'))
    for protein,block in result.protein_summaries.groupby('ProteinName'):
        x=np.column_stack([block.Condition.eq(g) for g in ['A','B']]).astype(float)
        y=block.LogIntensities.to_numpy();beta=np.linalg.lstsq(x,y,rcond=None)[0]
        residual=y-x@beta;cov=(residual@residual/(len(y)-2))*np.linalg.inv(x.T@x)
        fit=result.model_fits[protein]
        assert fit['formula']=='ABUNDANCE ~ GROUP'
        assert fit['group_means']==pytest.approx(beta)
        assert fit['group_mean_covariance']==pytest.approx(cov)
        assert fit['DF']==len(y)-2
        assert fit['inference_scope']=='technical controlled mixture only'
        assert fit['random_variance_components']=={}
    assert result.diagnostics['sample_scope']=='controlled_mixture_validation'
    assert not result.diagnostics['clinical_claim']
    with pytest.raises(UnsupportedProteomicsDesign):options(design='paired',sample_scope='controlled_mixture_validation')


def test_mixture_scope_does_not_relabel_independent_biological_subjects_as_technical_replicates():
    with pytest.raises(UnsupportedProteomicsDesign,match='one distinct source'):
        analyze_feature_table(feature_table(technical=True),contrast(),options(sample_scope='controlled_mixture_validation'))


@pytest.mark.parametrize('shared_source', [True, False])
def test_controlled_mixtures_preserve_original_source_labels_without_biological_inference(shared_source):
    data = feature_table(technical=True)
    data['BioReplicate'] = 'original-parent' if shared_source else data.Condition + '-parent'
    before = data.copy(deep=True)
    with pytest.raises(UnsupportedProteomicsDesign):
        analyze_feature_table(data, contrast(), options())
    result = analyze_feature_table(data, contrast(), options(sample_scope='controlled_mixture_validation'))
    pd.testing.assert_frame_equal(data, before)
    assert result.diagnostics['biological_subjects'] is None
    assert result.diagnostics['source_label_count'] == (1 if shared_source else 2)
    assert result.diagnostics['controlled_mixtures'] == 2
    assert set(result.protein_summaries.BioReplicate) == set(data.BioReplicate)
    fit = result.model_fits['P1']
    assert fit['group_means'] == pytest.approx([13, 19])
    assert fit['DF'] == 6
    assert fit['residual_variance'] == pytest.approx(20 / 3)
    assert fit['group_mean_covariance'] == pytest.approx(np.eye(2) * 5 / 3)
    assert fit['biological_subjects'] is None
    assert fit['source_label_count'] == (1 if shared_source else 2)
    row = result.contrasts.set_index('ProteinName').loc['P1']
    assert row.log2FC == pytest.approx(6)
    assert row.SE == pytest.approx(math.sqrt(10 / 3))
    assert row.pvalue == pytest.approx(2 * stats.t.sf(6 / math.sqrt(10 / 3), 6))


def test_controlled_shared_source_handles_actual_unequal_injections_without_subject_random_effect():
    summaries = pd.DataFrame({'Run': ['a1', 'a2', 'b1', 'b2', 'b3'],
        'Condition': ['A', 'A', 'B', 'B', 'B'], 'BioReplicate': ['source-original'] * 5,
        'LogIntensities': [10., 12., 15., 17., 19.]})
    before = summaries.copy(deep=True)
    fit = fit_protein_model(summaries, ['A', 'B'], has_technical_repeats=True,
                            sample_scope='controlled_mixture_validation')
    pd.testing.assert_frame_equal(summaries, before)
    assert fit['group_means'] == pytest.approx([11, 17])
    assert fit['DF'] == 3
    assert fit['residual_variance'] == pytest.approx(10 / 3)
    assert fit['group_mean_covariance'] == pytest.approx(np.diag([5 / 3, 10 / 9]))
    assert fit['random_variance_components'] == {}
    assert fit['inference_scope'] == 'technical controlled mixture only'
    with pytest.raises(ValueError, match='two biological'):
        fit_protein_model(summaries, ['A', 'B'], has_technical_repeats=True)


@pytest.mark.parametrize('mutation', ['multiple_sources', 'one_injection', 'paired'])
def test_controlled_shared_source_keeps_narrow_design_rejections(mutation):
    summaries = pd.DataFrame({'Run': ['a1', 'a2', 'b1', 'b2'],
        'Condition': ['A', 'A', 'B', 'B'], 'BioReplicate': ['source-original'] * 4,
        'LogIntensities': [10., 12., 15., 17.]})
    design = 'independent'
    if mutation == 'multiple_sources':
        summaries.loc[1, 'BioReplicate'] = 'another-original-source'
    elif mutation == 'one_injection':
        summaries = summaries.drop(index=1)
    else:
        design = 'paired'
    with pytest.raises(ValueError, match='Controlled-mixture'):
        fit_protein_model(summaries, ['A', 'B'], design=design,
                          sample_scope='controlled_mixture_validation')


@pytest.mark.parametrize('design',['paired','time_course'])
def test_unbalanced_repeated_designs_preserve_actual_injection_cells(design):
    data=paired_summaries(technical=True)
    extra=data.iloc[[0]].copy();extra.Run='extra_injection';extra.LogIntensities+=.6
    data=pd.concat([data,extra],ignore_index=True)
    if design=='time_course':data['Time']=data.Condition.map({'A':0.,'B':15.})
    result=analyze_feature_table(summaries_to_features(data),contrast(),options(design=design,time_unit='minutes' if design=='time_course' else None))
    fit=result.model_fits['P']
    assert fit['runs']==17 and fit['DF']==9
    assert set(fit['random_variance_components'])=={'subject','group_subject'}
    assert len(result.protein_summaries)==17
    assert result.contrasts.iloc[0].SE>0


def test_two_component_reml_gradient_matches_finite_differences():
    data=paired_summaries(technical=True)
    x=np.column_stack([data.Condition.eq(g) for g in ['A','B']]).astype(float)
    subject=(data.BioReplicate.to_numpy()[:,None]==data.BioReplicate.to_numpy()[None,:]).astype(float)
    ids=(data.Condition+'_'+data.BioReplicate).to_numpy()
    cell=(ids[:,None]==ids[None,:]).astype(float)
    theta=np.array([3.,.7]);y=data.LogIntensities.to_numpy()
    _,score=gaussian_reml_objective(theta,x,y,[subject,cell])
    for j in range(2):
        delta=np.zeros(2);delta[j]=1e-5
        numerical=(gaussian_reml_objective(theta+delta,x,y,[subject,cell])[0]-gaussian_reml_objective(theta-delta,x,y,[subject,cell])[0])/2e-5
        assert score[j]==pytest.approx(numerical,abs=2e-7)


def test_model_optimizer_failure_has_no_ols_or_imputation_fallback(monkeypatch):
    from liquidbiopsy_agent.analysis import proteomics_feature_statistics as module
    original=module.optimize.minimize
    def failed(*args,**kwargs):
        fit=original(*args,**kwargs);fit.success=False
        return fit
    monkeypatch.setattr(module.optimize,'minimize',failed)
    with pytest.raises(ValueError,match='converge'):
        fit_protein_model(paired_summaries(),['A','B'],design='paired')
    data=missing_feature_fixture();data.loc[0,'Intensity']=np.nan
    result=analyze_feature_table(data,contrast(),options(missing_policy='censored_aft',max_censor_quantile=None))
    assert result.diagnostics['execution_state']=='no_estimable_contrasts'
    assert result.model_fits['P']['no_model_fallback']
    assert 'no imputation fallback' in result.diagnostics['protein_failures']['P']


def test_unknown_or_explicit_batch_covariates_are_not_dropped():
    data=missing_feature_fixture();data['Batch']='batch1'
    with pytest.raises(PendingProteomicsBranch,match='metadata will not be discarded'):
        analyze_feature_table(data,contrast(),options())
    evidence,proteins,annotation=maxquant_fixture();annotation['ClinicalAge']=[21,32,24,35]
    with pytest.raises(UnsupportedProteomicsDesign,match='annotation'):
        convert_maxquant(evidence,proteins,annotation)


def test_measurement_qc_keeps_missing_low_input_and_imputation_counts_separate():
    data=missing_feature_fixture();data.loc[0,'Intensity']=0.;data.loc[4,'Intensity']=np.nan
    result=analyze_feature_table(data,contrast(),options(missing_policy='censored_aft',censored_symbol='0',max_censor_quantile=None))
    qc=pd.DataFrame(result.diagnostics['feature_qc']).set_index('Run')
    assert qc.loc['r0','zero_or_low_input_cells']==1
    assert qc.loc['r0','censored_cells']==qc.loc['r0','imputed_cells']==1
    assert qc.loc['r1','missing_input_cells']==1 and qc.loc['r1','censored_cells']==qc.loc['r1','imputed_cells']==0
    assert qc.feature_cells.eq(3).all() and qc.summarized_proteins.eq(1).all()

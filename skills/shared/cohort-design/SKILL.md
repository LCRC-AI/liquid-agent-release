---
name: cohort-design
description: Manage sample labels, longitudinal pairing, batches, multi-assay joins, leakage, uncertainty and validation for liquid-biopsy cohorts.
metadata:
  title: Cohort Design and Statistical Validation
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "sample metadata, feature matrices, longitudinal measurements"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
---

# Cohort Design and Statistical Validation

## Establish the analysis unit
Identify patient, draw/timepoint, specimen, aliquot, assay and technical replicate. Require explicit join keys and count unmatched/duplicated keys. Report sample counts and patient counts separately. Never infer clinical labels from short sample codes.

Map the intended question to a design: descriptive QC without labels; paired or longitudinal analysis when repeated patients exist; independent group comparison only for independent observations. A technically mixed folder is not automatically a pooled biological cohort.

## Confounding and missingness
Tabulate missingness, library size, collection timing, batch, treatment and other supplied covariates. If batch and outcome are inseparable, report non-identifiability rather than claiming a correction solved it. Do not impute held-out outcomes or infer absent negatives.

## Statistical and predictive analysis
Define endpoint, effect size, multiplicity family and validation split before fitting. Split by patient before feature selection, scaling, encoding, batch correction and hyperparameter tuning; learn transformations inside training folds. Keep external validation separate. For small cohorts favour transparent descriptive estimates and uncertainty, not optimistic classifiers.

For prediction report discrimination, calibration, confidence intervals, prevalence/threshold assumptions and external validity. A heatmap cluster or PCA separation is exploratory and is not a diagnostic accuracy result. State when power or labels do not support inference.

Distinguish a prespecified test from a newly suggested exploratory comparison. Do not search across tests, exclusions or subgroups until significance appears. Report effect estimates and appropriate uncertainty even when a result is not statistically significant; a large p-value alone does not establish absence of an effect. Report the multiplicity correction and all prespecified comparisons, including inconclusive ones. Do not treat millions of genomic intervals as millions of independent patients.

Select model diagnostics for the actual design, not a universal normality-test checklist. If the user asks only about design or power, answer that question without running unrelated analyses. After data collection, discuss precision or a justified sensitivity calculation rather than circular power computed from the observed effect.

## Deliver
A cohort accounting table, exclusion/missingness summary, design rationale, actual effect estimates when supported, and explicit limitations. After each result, suggest a question resolving an observed uncertainty, not a repeated baseline analysis.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

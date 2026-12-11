---
name: cohort-design
description: Manage sample labels, longitudinal pairing, batches, multi-assay joins, leakage, uncertainty and validation for liquid-biopsy cohorts.
metadata:
  title: Cohort Design and Statistical Validation
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "sample metadata, feature matrices, longitudinal measurements"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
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

A tool's minimum sample count, such as three independent replicates per group for the current two-group RNA contrast, is an execution guard, not evidence of adequate statistical power. Judge precision and detectable effects from the actual variability, design and multiplicity; technical replicates do not increase independent subject counts.

Distinguish a prespecified test from a newly suggested exploratory comparison. Do not search across tests, exclusions or subgroups until significance appears. Report effect estimates and appropriate uncertainty even when a result is not statistically significant; a large p-value alone does not establish absence of an effect. Report the multiplicity correction and all prespecified comparisons, including inconclusive ones. Do not treat millions of genomic intervals as millions of independent patients.

Select model diagnostics for the actual design, not a universal normality-test checklist. If the user asks only about design or power, answer that question without running unrelated analyses. After data collection, discuss precision or a justified sensitivity calculation rather than circular power computed from the observed effect.

## Deliver
A cohort accounting table, exclusion/missingness summary, design rationale, actual effect estimates when supported, and explicit limitations. After each result, suggest a question resolving an observed uncertainty, not a repeated baseline analysis.

## Population transfer and multi-assay leakage

Separate screening-eligible prospective case-control holdouts from general/asymptomatic screening and preserve stage/cancer spectrum, thresholds, prevalence and PPV. The lung-fragmentome study's mortality estimate is a simulation, not observed clinical benefit; multidimensional-fragmentome performance from different populations must not be pooled (C3/C4). Track study/accession/patient overlap across compendia, mirrors and pretraining/evaluation sources (C5).

With a fixed test threshold and unchanged conditional disease/control spectra, a change in prevalence changes PPV and NPV, not sensitivity or specificity. Sensitivity/specificity may change when stage/cancer spectrum, participant selection, measurement or threshold changes; name that source of variation instead of saying prevalence itself changes conditional sensitivity. Do not transfer a case-control PPV to population screening.

For cfRNA distinguish high-risk prediagnostic, symptomatic and independent validation cohorts; normalization-control samples are technical roles, not added cancer/control patients (C10). For paired multi-analyte studies require explicit patient/draw/aliquot joins, unmatched/duplicate accounting and one-patient-one-split. Keep histone marks, cells, molecules, technical replicates and repeated visits nested rather than counting them as independent subjects.

Freeze peak discovery, sequence vocabulary, scaling, feature selection, batch correction, hyperparameters and thresholds within training folds; assess pretraining cohort overlap. Never drop batch/pair/time to pass a two-independent-group engine gate. If that design is unsupported, retain QC and describe the missing model; D5/D10 may take over only when their exact supported schema is implemented and ready.

For MRD timelines use landmarks/time-dependent exposure, event/censoring definitions and treatment confounding with `mrd-longitudinal-interpretation`. Missing draws are not negative. For LC-MS use run order, blanks/QCs/system suitability and before/after drift evidence; outcomes must not choose correction parameters (C16).

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

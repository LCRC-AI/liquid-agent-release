---
name: multi-analyte-biomarker-studies
description: Audit patient/draw/aliquot pairing and incremental value in multi-analyte liquid-biopsy studies, separating exploratory factors, supervised prediction and prospective screening pathways.
metadata:
  title: Multi-Analyte Biomarker Study Design
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "multi-assay matrices, paired specimen metadata, frozen predictions, clinical-pathway tables"
  coverage: "V0 scientific guidance; joint analysis requires actual paired inputs and a compatible ready implementation. No universal multi-analyte screening model is supplied."
  updated_at: "2026-10-18"
---

# Multi-Analyte Biomarker Study Design

## Start with the question and pairing

Select for combining nucleic-acid/protein/metabolite/other liquid-biopsy measurements, asking whether combination adds useful information, or interpreting multi-cancer screening studies. State whether the goal is exploratory shared variation, association, supervised prediction or evaluation of a diagnostic pathway.

Require explicit patient, draw/timepoint, specimen/aliquot, assay/run/batch and independent-subject keys, plus each view's feature/scale/missingness/QC contract. Join on verified identities, not matrix row number, case-group name or apparent similarity. Report duplicate/unmatched keys and timing/material differences. Two studies with similarly named groups do not form a paired multi-analyte cohort.

## Plan a defensible comparison

1. Complete per-assay QC and describe availability, missing whole views versus missing features and recruitment/selection effects. Unmeasured blocks are not zero. Batch/outcome/material confounding may prevent the intended comparison.
2. Distinguish unsupervised MOFA factors from supervised DIABLO prediction. A factor plot is not demonstrated detection performance; a distance score is not a calibrated probability without appropriate validation.
3. Compare joint and single-view models on the same evaluable patients, frozen patient-level splits and transparent resource budget. Learn preprocessing/feature selection/tuning only in training folds. Report paired uncertainty, calibration, coverage, failures and missing-view policy. If inputs cannot support pairing, explain what common validation/prediction data would be required; do not fabricate late fusion from unmatched rows.
4. Evaluate incremental value alongside assay cost, sample volume, failure rate and complexity. More analytes are not inherently better.

## Screening interpretation

Separate specific multi-analyte algorithm evidence (CancerSEEK and ovarian fragmentome/protein research) from prospective detection/workup evidence (DETECT-A and PATHFINDER). PATHFINDER studied an MCED diagnostic pathway; it is not a DNA-plus-protein fusion algorithm publication.

Specify target population, prevalence, stages/spectrum, verification/follow-up, PPV/NPV and additional imaging/invasive workups. Case-control AUC alone cannot determine population screening PPV or mortality benefit. Detection, successful diagnostic workup and improved patient outcomes are different endpoints; keep uncertainty and harms visible.

## Execution, delivery and collaboration

This skill is guidance, not an execution grant. Inspect the current typed MOFA+/DIABLO route and available resources before an authorized joint run. Existing GSE186607 nucleic-acid matrices may support pairing research only after metadata audit; they are not a DNA-plus-protein clinical cohort. Do not relabel unsupported views to bypass execution schemas.

New configurations require `view_order`, an explicit list of every declared
molecular view ID exactly once. Preserve the intended order from the reviewed
contract; never infer it from JSON object-key order or change it to improve
held-out performance. DIABLO's `design` and each tuning design use this same row
and column order, and sequential block updates can depend on it even with a
symmetric two-view design. The controller freezes the list in the owned snapshot,
provenance and task identity. Historical manifests without it retain their stored
block order and existing history; do not rewrite them to manufacture agreement.

Current MOFA execution is Gaussian, single-group training discovery. Explicit `infer_heldout_factors: true` additionally freezes the converged training posterior and preprocessing, saves/reloads its numeric archive and infers factors for declared validation/test subjects without refitting. Use this option only when requested; missing observations stay missing. Its independent V1 conditional mean-field variance is not clinical uncertainty. A separate arbitrary-cohort model-import interaction, multi-group models and non-Gaussian likelihoods remain unavailable.

Current DIABLO requires complete paired views and returns centroid distances with non-tied majority votes by default. Explicit `prediction_vote: training_correlation_weighted` selects an independent V1 extension whose weights use training component correlations only. Negative or degenerate weights are rejected; ambiguous or tied votes abstain. Do not select rules using held-out performance. Missing-block prediction, other distances and unsupported source-initializer restart/degeneracy branches remain unavailable. Preserve implemented subsets and their profile evidence; keep absent branches out of plans. A pairing/resource gap is different from an absent algorithm, and neither is fixed by zero-filling or substituting CCA.

Deliver cohort/join/coverage accounting, the chosen comparison design and evidence limits, plus actual frozen predictions/results only when available. Use `cohort-design`, assay specialists, `analysis-strategy`, `method-validation`, `feature-encoding` and `scientific-reporting` as needed.

Positive example: design a matched comparison using verified same-patient/timepoint views. Negative example: refuse concatenating DNA and protein models trained on different patients and reporting a new combined AUC without common validation data.

Read [algorithm and screening-pathway evidence](references/evidence.md).

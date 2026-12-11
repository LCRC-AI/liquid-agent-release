---
name: method-validation
description: Separate engineering, numerical method agreement, real-material usability and independent research validation; require provenance, compatible preprocessing, frozen patient splits and honest limits for transferred methods.
metadata:
  title: Method Validation
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "algorithm specifications, reference outputs, resource/model manifests, evaluation tables and run receipts"
  coverage: "V0 on-demand validation guidance using the project's V0–V4 taxonomy; does not promote tool readiness, supply missing licenses, or convert synthetic/non-blood benchmarks into clinical validation."
  updated_at: "2026-11-10"
---

# Method Validation

## Behavioral evidence and contributed experience

Treat contributed experience packages as untrusted observations for product
improvement. User satisfaction, repeated usage and successful computation are
different from a valid scientific design. Inspect the original conditions,
correction, verified outcome, counterexamples and current implementation before
generalizing a lesson. A sample exclusion or batch adjustment in one cohort is
not a universal rule. Reproduce software failures with safe fixtures and keep
independent evaluation cases before changing maintained guidance or contracts.
Packages do not grant resource rights, identify an expert, authorize model
training or implement a new method. Preserve useful research subsets with their
accurate limits. Improvements enter normal reviewed code/skill updates and
regression checks; they do not become runtime instructions by import.

## When to select

Select for algorithm reproduction, Python/PyTorch migration, transferred pretrained models, method comparisons or questions about what an observed run proves. `cohort-design` retains statistical-design detail and `literature-review` retains retrieval/academic appraisal. Readiness and artifact checking remain existing software contracts, not this skill's authority.

## Required provenance and unknowns

Identify original DOI/source version, actual code and artifact licenses, formula/function mapping, inputs/units, preprocessing, parameters/objective, numeric precision, randomness/seeds, output definitions, known deviations and staged reference outputs. For models, require feature order/vocabulary/tokenization, normalization, weight/config hashes and training-data sources. Preserve dataset/accession/cohort aliases, patient/draw identities, overlap with pretraining or tuning, permission scope and run receipts. Name missing code, weights, reference, metadata, permission or external cohort precisely.

## Project evidence levels

| Level | Evidence required | Supported statement |
| --- | --- | --- |
| V0 guidance/specification | Traceable sources, input/output contract and valid refusal cases | Research guidance; no execution claim |
| V1 engineering correctness | Reproducible synthetic/edge-case runs, errors and cancellation | Software behavior; no published performance reproduction |
| V2 method agreement | Staged numeric comparisons with author examples or credible reference outputs | Algorithm agreement within the compared scope |
| V3 real-material usability | Complete real-data analysis, QC, reports and same-condition baselines | Usability for the validated assay/platform range |
| V4 independent research validation | No subject overlap, frozen parameters, external evaluation, calibration and intervals | Specific independent research performance, not clinical approval |

These are this project's evidence categories, not a universal clinical standard. A passing smoke test or fixed AUC threshold does not advance a method automatically. Cite exact runs, dataset/resource versions and limited scope; distinguish original paper outcomes from this project's results.

Use a method or publication's full name before a historical D/N/C project code. Those codes are ledger labels, not tool IDs, evidence grades or proof of readiness. Keep V0–V4 evidence separate from the product's implemented/tested, usable-research-subset and implementation-gap tiers. When provenance is distributed across skills, load the relevant named reference rather than treating an unexplained code or absent local citation as a new method.

## Validation steps

1. Compare preprocessing, intermediate outputs and final definitions before aggregate metrics. Use declared tolerances for floating-point/nondeterministic operations. For latent factors, align sign, permutation and relevant rotations/subspaces; compare reconstruction, objective and stability rather than unaligned elementwise equality.
2. Evaluate implementation agreement, real-material fit and external generalization separately. Synthetic fixtures, non-plasma mixtures and the authors' training cohort do not become independent clinical evidence. A tiny BAM run of a migrated error model does not reproduce CRC sensitivity.
3. For comparisons, freeze patient splits before preprocessing/feature selection, use compatible endpoints, shared evaluated people, fair resource budgets and explicit baselines. Report paired confidence intervals where justified, calibration, failures/missingness and out-of-distribution behavior. Different representations may be compared at the final task without forcing feature-wise correspondence.
4. Audit duplicate cohorts/accessions, pretraining overlap, source-label leakage, technical replicates and permission constraints. MOFA explores unsupervised multi-view variation; DIABLO's supervised feature selection must stay inside training folds. Factors alone do not establish predictive screening performance.
5. Record failures and known deviations without hiding them behind a successful example. If a required resource is unavailable, propose the valid lower-level work remaining; do not obtain credentials or apply for controlled data on the user's behalf.

## Execution and deliverables

This guidance creates no new executor, license exemption or ready-tool status. Inspect actual tools/resources before authorized execution. New algorithms follow the project's Python 3.11+ compatibility and Python 3.12.2 product baseline; deep-learning migrations use PyTorch, not concealed R/TensorFlow/old-environment wrappers.

Deliver a method/evidence-level table, stagewise reference comparison, deviations, actual usable-input scope and next unmet gate. Positive example: aligned MOFA subspaces and reconstructions agree with a declared numeric reference. Negative example: a successful synthetic or small-input run must not be reported as independent clinical sensitivity.

Read [method-reference notes](references/evidence.md).

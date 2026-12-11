---
name: feature-encoding
description: Assess and execute compatible blood-signal encoding, embeddings and cross-assay feature integration without confusing intervals with nucleotide sequence.
metadata:
  title: Feature Encoding and Integration
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "FASTA, fragments, interval features, numeric assay matrices"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-10-03"
---

# Feature Encoding and Integration

## Answer the actual request
For 'Can I encode these samples?', explain feasible representations and prerequisites; do not launch. For explicit encoding, inspect the full tool catalog, not just the current plan. Run only an available compatible encoder with its required inputs, expected outputs and resource limits.

## Representation decision
Sequence encoders need real nucleotide sequences, or genomic coordinates plus an explicitly supplied matching FASTA. BED/bigBed coordinates alone contain no A/C/G/T bases. Extracting reference sequence does not reconstruct the individual's sequenced allele. Validate assembly, contig names, bounds, strand and sequence length policy.

For quantitative tracks or matrices, preserve feature definitions, units and sample axis. Choose interval aggregation or numerical representations rather than masquerading values as DNA tokens. DNA, RNA, protein and metabolite embeddings are not interchangeable.

## QC and reproducibility
Record model/checkpoint version, preprocessing, pooling, feature order, sample order, truncation and random seed. Check finite values, shape, constant/duplicate vectors, missing samples and batch structure. Estimate runtime/memory and use bounded batches/checkpoints; completed batches survive Stop.

## Downstream integration
Join by explicit sample/patient identifiers. Keep per-assay missingness visible. Fit normalization and feature selection only in training data. Compare simple baselines before claiming an embedding improved prediction. Output a feature inventory, QC distributions and documented representation limitations; do not claim biological validation from successful tensor creation.

## RNA-specific models and multi-view objectives

For each representation retain molecular origin, feature definition/version/hash, units, feature/sample order, missingness semantics, training-only transform and coverage. cfPeak transcript/genome peak matrices, Exai-1 sequence/abundance vocabulary and GeneLLM read embeddings are different inputs. RNA is not a default DNA encoder branch. Validate special tokens/masks/pooling, unknown/missing/all-zero inputs and plasma/serum/library domain before inference; successful embeddings do not establish a cancer score (D1/D3/D8).

MOFA seeks shared/view-specific unsupervised factors; DIABLO is a supervised sparse multi-block discriminant model. Neither is generic concatenation, CCA or a single-view PLS substitute. Join patient/draw/aliquot keys, preserve block versus feature missingness, and fit supervised transformations/tuning inside patient-level folds. Do not zero-fill an unmeasured assay or turn class distances into uncalibrated probabilities (D10). Use `multi-analyte-biomarker-studies`, `analysis-strategy` or `method-validation` only when relevant to the goal.

The available MOFA route is single-group Gaussian training discovery, optionally followed by explicitly requested frozen held-out factor inference without updating training preprocessing, loadings or noise. That independent V1 extension does not supply multi-group/non-Gaussian fitting or clinical uncertainty. DIABLO requires complete paired views; centroid/non-tied majority is default, with optional training-correlation-weighted votes under separate V1 scope. Missing-block prediction, other distances and unsupported source-initializer restart or degenerate directions remain unavailable. These limits do not remove usable representations or complete-view integration. Explain unavailable extensions as guidance rather than inventing an executable task or silently substituting an encoder/integration algorithm.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

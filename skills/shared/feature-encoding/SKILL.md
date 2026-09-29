---
name: feature-encoding
description: Assess and execute compatible blood-signal encoding, embeddings and cross-assay feature integration without confusing intervals with nucleotide sequence.
metadata:
  title: Feature Encoding and Integration
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "FASTA, fragments, interval features, numeric assay matrices"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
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

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

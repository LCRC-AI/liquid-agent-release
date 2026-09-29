---
name: methylation-bisulfite
description: Interpret base-resolution methylation calls, conversion QC, coverage and DMR prerequisites without mixing methylation assays.
metadata:
  title: Bisulfite and Enzymatic cfDNA Methylation
  parent: assay-routing
  tier: specialist
  formats: "Bismark coverage, cytosine reports, methylated/unmethylated counts, BAM"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
---

# Bisulfite and Enzymatic cfDNA Methylation

## Input contract
Identify bisulfite or enzymatic chemistry, CpG context, coordinate convention, strand treatment, reference and conversion controls. Keep methylated and unmethylated counts with coverage; percentages alone lose precision information.

## QC and preprocessing
Inspect mapping, conversion efficiency, M-bias, duplicates, strand imbalance and per-site coverage. Match filtering to the protocol. A missing cytosine measurement is not unmethylated. Avoid averaging unweighted percentages across sites with very different coverage.

## Analysis
Build a declared comparable site/region universe, minimum coverage and aggregation rule. Show methylation/coverage distributions and representative genomic regions. For group differences, require biological replicates, labels and an appropriate count-aware or documented model with multiple-testing correction.

## Limits
Enrichment counts are not base-level methylation fractions. A deconvolution atlas must match reference, feature definition and relevant cell types; report missing components and uncertainty. Without valid conversion or coverage evidence, do not infer cancer-specific methylation.

## Deliver
Coverage-aware region/site tables, filtered counts, actual signal plots, assay limitations and the next testable hypothesis.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

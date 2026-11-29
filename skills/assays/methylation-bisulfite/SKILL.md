---
name: methylation-bisulfite
description: Interpret base-resolution methylation calls, conversion QC, coverage and DMR prerequisites without mixing methylation assays.
metadata:
  title: Bisulfite and Enzymatic cfDNA Methylation
  parent: assay-routing
  tier: specialist
  formats: "Bismark coverage, cytosine reports, methylated/unmethylated counts, BAM"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-10-03"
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

## Conversion mechanism and preserved sequence

Record bisulfite, enzymatic conversion or TET-assisted pyridine borane sequencing (TAPS) separately: chemical steps, measured modifications, base-restoration assumptions, conversion controls, usable coverage and genetic-sequence interpretation must match the protocol. TAPS is not ordinary WGBS with a universal C-to-T parsing rule. The published deep whole-genome TAPS study does not establish sensitivity for arbitrary shallow libraries (C6).

Methyl-CODEC uses linked strands and conversion-resistant chemistry to preserve sequence while measuring conversion. Require the actual strand linkage, molecular labels, original-base/converted-base decoding and consensus/duplex/conversion identities before resolving a true C>T mutation. A conventional VCF cannot recover missing chemical or linked-strand evidence. Count molecules once, not both strands as independent observations. Library-method agreement is not plasma cancer-diagnostic validation (C7).

Use `raw-sequencing` and `ctdna-variants` to review those identities. Unsupported conversion parsing must remain a specific missing operation, while compatible supplied base-level QC can proceed when authorized.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

---
name: copy-number
description: Assess shallow whole-genome depth, GC/mappability normalization and copy-number/tumour-fraction prerequisites.
metadata:
  title: Low-Pass cfDNA Copy Number
  parent: assay-routing
  tier: specialist
  formats: "low-pass WGS BAM, bin counts, normalized depth, segmentation tables"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
---

# Low-Pass cfDNA Copy Number

## Eligibility
Require suitable genome-wide sequencing depth and a compatible assembly, bins and reference controls. Enrichment peaks, transcript counts and arbitrary genomic interval density are not low-pass WGS depth.

## QC
Inspect usable coverage, bin missingness, GC/mappability effects, chromosome representation and sample noise. Record excluded regions and sex-chromosome handling. Do not interpret technical coverage bias as biological imbalance.

## Inference
For a configured copy-number tool, check all reference and normal-panel inputs and use its declared model assumptions. Retain segmentation, uncertainty and alternative ploidy/purity solutions. A descriptive coverage plot is not an ichorCNA tumour-fraction estimate. If only descriptive internal tools are available, label the result as QC and explain what validated inference still needs.

## Deliver and follow-up
Embed genome-wide depth/segment views and segment tables with thresholds/units. Investigate noisy samples or inconsistent solutions before biological conclusions. Compare repeated draws only after harmonizing assay depth and normalization. Low signal or model ambiguity may legitimately prevent a tumour-fraction conclusion.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

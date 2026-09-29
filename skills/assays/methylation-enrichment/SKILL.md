---
name: methylation-enrichment
description: Handle cfMeDIP-seq, MeDIP and MBD enrichment regions with controls and count normalization rather than interpreting signal as methylation percentage.
metadata:
  title: cfDNA Methylation Enrichment
  parent: assay-routing
  tier: specialist
  formats: "MeDIP BAM, enrichment BED, peak tracks, region count matrices"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
---

# cfDNA Methylation Enrichment

## Eligibility
Confirm immunoprecipitation/capture chemistry, input amount, controls, filler/spike-in design, genomic build and region universe. Do not infer assay identity solely from a 'methylation' filename.

## QC
Inspect enrichment controls, mapping, duplicates, CpG-density dependence, library depth and batch. Separate filler/control sequences from the biological genome. Keep count normalization and exclusions explicit; raw peak number may reflect depth or peak-calling policy.

## Analysis
Use reproducible comparable genomic regions and appropriate abundance normalization. Show representative enrichment tracks and per-sample/region count distributions. Group comparisons need labels, replicate design and confounder checks. Match any tissue/cancer model to the actual assay and feature construction.

## Limits and output
Enrichment is relative capture signal, not direct CpG methylation percentage. Do not run bisulfite conversion QC on this assay. Present region-level effect tables and plots with normalization details; describe potential technical explanations before proposing biological conclusions.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

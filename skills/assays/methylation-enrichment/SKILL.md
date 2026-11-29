---
name: methylation-enrichment
description: Handle cfMeDIP-seq, MeDIP and MBD enrichment regions with controls and count normalization rather than interpreting signal as methylation percentage.
metadata:
  title: cfDNA Methylation Enrichment
  parent: assay-routing
  tier: specialist
  formats: "MeDIP BAM, enrichment BED, peak tracks, region count matrices"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
---

# cfDNA Methylation Enrichment

## Eligibility
Confirm immunoprecipitation/capture chemistry, measured modification, input amount, controls, filler/spike-in design, genomic build and region universe. Distinguish 5mC-directed enrichment from selective 5hmC chemistry such as hMe-Seal; do not infer assay identity solely from a 'methylation' filename.

## QC
Inspect enrichment controls, mapping, duplicates, CpG-density, GC and fragment-length dependence, size selection, library depth and batch. Separate filler/control sequences from the biological genome. Keep count normalization and exclusions explicit; raw peak number may reflect depth or peak-calling policy. A supplied per-sample scale factor is not a fitted feature-dependent GC/CpG/length correction. Read the [normalization evidence](references/evidence.md#2026-11-10-enrichment-bias-and-modification-specificity) before describing such correction or absolute quantification.

## Analysis
Use reproducible comparable genomic regions and appropriate abundance normalization. Show representative enrichment tracks and per-sample/region count distributions. Group comparisons need labels, replicate design and confounder checks. Match any tissue/cancer model to the actual assay and feature construction.

## Limits and output
Enrichment is relative capture signal, not direct CpG methylation percentage. Do not run bisulfite conversion QC on this assay. Present region-level effect tables and plots with normalization details; describe potential technical explanations before proposing biological conclusions.

## Cross-study methylome and fragmentome evidence

The 1,294-profile compendium motivates uniform processing and cross-study checks, not a new automatically executable method (C5). Track study/accession/patient overlap, original enrichment chemistry, source batches and external holdouts before pooling. Different mirrors or representations of one patient are not independent evidence. Source-outcome confounding may be non-identifiable even after normalization. Reuse compatible local processed tables before proposing any new raw download.

Retain capture/enrichment measurement semantics. Without genuine fragment-level inputs, do not derive length/end-motif features from gene-level or enrichment matrices. Even with fragments, enrichment changes sequence/size selection; do not apply an unbiased-WGS fragment model without matched training/validation evidence. For histone-specific cfChIP marks select `cell-free-chromatin`; histone capture is not cfMeDIP DNA methylation.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

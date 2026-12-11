---
name: cell-free-chromatin
description: Review cfChIP histone marks, antibody and control provenance, cross-mark sample pairing and chromatin-source interpretation without treating profiles as independent patients.
metadata:
  title: Cell-Free Chromatin Analysis
  parent: assay-routing
  tier: specialist
  formats: "declared cfChIP BED/bigWig/peaks, region matrices, histone-mark/control metadata"
  coverage: "V0 scientific guidance; compatible ready track/matrix tools may perform bounded QC. No complete cf-EpiTracing state-tracing engine is supplied by this skill."
  updated_at: "2026-11-10"
---

# Cell-Free Chromatin Analysis

## When to select and establish the measurement

Select for plasma cell-free chromatin or histone-mark capture, mark-specific region signals and multi-mark interpretation. Require the actual cfChIP protocol, antibody/mark, specimen/input volume, reference build, region definition and signal/normalization units. Record the actual background/control design and availability: input, mock/IgG, spike-ins or justified protocol-specific alternatives. Do not require all three control types for every sample or assume an absent control was performed. A peak file alone does not prove cfChIP. Histone modification, DNA methylation, accessible chromatin and ordinary cfDNA coverage are different measurements.

Preserve sample–patient–draw–aliquot–mark–run/batch–technical-replicate identity. Three marks from one draw are three measurements of one biological sampling event, not three independent patients. Keep preclinical models separate from human clinical cohorts and retain unknown controls rather than assuming they exist.

## Scientific steps

1. Evaluate quality, background/control specificity, enrichment/coverage and missingness within each mark before cross-mark combination. Use the protocol's relevant negative regions, antibody controls and/or reference profiles; controls are not unimportant because per-sample input is unavailable. State what information is absent, which claims it limits and which descriptive measurements remain meaningful.
2. Match marks by explicit patient/draw/aliquot metadata and coordinate/reference definitions. Quantify unmatched marks, repeated draws, unequal coverage and missing-mark policy. Do not zero-fill an unmeasured mark as biological absence.
3. Interpret activation/repression associations using the specific mark and appropriate reference. Distinguish source similarity, disease-associated contributions and tumour origin. A source score is not automatically a calibrated cell proportion.
4. Interpret longitudinal changes alongside treatment, collection and assay batches. A changing chromatin signature is not itself proof of clinical response or benefit.

## Execution boundary

This is V0 guidance. Inspect the current workspace/catalog and use only compatible ready genomic-track or declared matrix tools for requested QC or constrained region comparisons. Coordinate width, a peak score and coverage are not original fragment lengths or nucleotide sequence. No full 18-state tracing model is provided by loading this package, and a single H3K4me3 profile cannot supply a missing multi-mark state model.

The author cf-EpiTracing workflow includes R/Shell/ChromHMM components and its software license must be verified separately. Do not wrap it as supported software, accept new terms or call an arbitrary command. A separately implemented state model requires explicit inputs, Python implementation and its own V2/V3 numerical/material validation before an executable claim.

## Deliver and collaborate

Return a mark/control/reference compatibility table, independent patient/draw accounting, within-mark QC, join/missing-mark summary and bounded biological interpretation. Use `genomic-tracks`, `genomics-epigenomics`, `cohort-design`, `biofluid-context` and `method-validation` as needed.

Positive example: review paired declared mark matrices and controls and describe justified cross-mark comparisons. Negative examples: reject treating same-draw marks as independent replicates or producing integrated 18-state labels from one mark; retain useful within-mark QC.

Read [evidence and resource notes](references/evidence.md) before extending an assay or clinical claim.

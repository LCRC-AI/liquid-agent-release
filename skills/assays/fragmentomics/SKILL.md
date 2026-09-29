---
name: fragmentomics
description: Analyze true cfDNA fragment lengths, fragment ends, coverage and nucleosome-related signals with explicit library and coordinate provenance.
metadata:
  title: cfDNA Fragmentomics
  parent: assay-routing
  tier: specialist
  formats: "paired alignments, fragment BED, fragment-length tables, end motifs"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
---

# cfDNA Fragmentomics

## Prerequisites
Establish that one row corresponds to a physical fragment or that paired alignments can define one. Document mapping/pair filters, duplicate/UMI policy and reference build. Single-end read length, peak width and arbitrary interval length are not interchangeable with fragment size.

## Analysis
Audit usable fragments, insert-length distribution, sample depth and technical batches. Prespecify size ranges and bin widths for the assay, and report excluded counts. For end motifs, require observed bases or explicitly label reference-derived motifs; preserve strand conventions and handle ambiguous bases. Nucleosome-window analyses need justified genomic annotations and normalization.

Start with per-sample QC, a representative fragment/coverage view and cohort distributions. Then choose a follow-up based on actual effects, such as size-ratio stability or region-specific differences, rather than claiming a cancer classifier from an unlabelled cohort.

## Validation
Check downsampling sensitivity, library preparation and batch effects. Fit any predictive features inside patient-level validation folds. Compare controls only when provided and appropriately matched.

## Report
Give fragment count denominators, filters, sampling, distribution estimates and uncertainty. Separate biological hypotheses from technical explanations. Fragmentation patterns can be informative in research; this does not establish diagnosis for a new dataset.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

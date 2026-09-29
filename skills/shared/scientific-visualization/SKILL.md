---
name: scientific-visualization
description: Create and verify real signal plots, cohort distributions and analysis result tables embedded in liquid-biopsy reports.
metadata:
  title: Scientific Figures and Tables
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "registered numeric tables, genomic tracks, sequence-derived summaries"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
---

# Scientific Figures and Tables

## Select views from the question
Use the assay specialist to select a valid representation. First-round figures should include a representative actual data view and a dataset-level distribution when the data support both. For genomic tracks: labelled genomic windows and chromosome/sample distributions. For variants: VAF/depth distributions with detection limits. For matrices: missingness, sample distributions and appropriate exploratory projections.

Never depict an interval browser plot as sequenced nucleotide bases, interval width as paired-fragment length without provenance, or enrichment intensity as methylation percentage.

## Generate from evidence
Use actual registered numeric outputs. Define axes, units, normalization, cohort/sample counts, selection rule and sampling limits. Preserve sample order and readable labels. Represent missing values distinctly from zero. Avoid misleading dual scales and unsupported significance annotations. Include effect sizes and uncertainty where inferential analysis is justified.

## Publish and verify
Produce deterministic image files and the underlying numeric table. Embed figures and tables into a new Markdown report through publish_report; keep prior reports intact. Reference conversation-owned artifacts only. Check image dimensions, finite plotted values, nonempty tables, image endpoints and browser rendering. A path string, inventory manifest or broken Markdown link is not a visualization.

Caption each view with what is observed, its denominator and an interpretation limit. For large tables embed a labelled preview and provide the complete artifact rather than claiming the preview is exhaustive.

## Evidence-preserving display checks
Use colour with a second cue such as a direct label, marker or line style. Inspect labels, legends and contrast at the actual report size; a named palette alone is not proof of accessibility. Give figures meaningful alternative text and retain their numeric data.

Keep limits consistent across comparable panels. Declare log transformations and the treatment of zero or negative values. Do not connect missing observations as though measured, and name each uncertainty interval (for example SD, confidence interval or posterior interval) with its replication unit. Never select bins, exclusions or scales solely to strengthen a desired conclusion.

These checks can be applied to one requested figure without running a complete analysis workflow. Export metadata checks do not certify scientific validity or journal compliance.

## Interaction
When users request a different plot, address it independently of the next planned task. Reuse compatible numeric outputs; rerun expensive steps only with explicit permission.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

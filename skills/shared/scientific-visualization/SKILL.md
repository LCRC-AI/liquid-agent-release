---
name: scientific-visualization
description: Create and verify liquid-biopsy figures and tables, or export an existing registered figure with supported presentation settings while preserving its scientific result.
metadata:
  title: Scientific Figures and Tables
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "registered numeric tables, genomic tracks, sequence-derived summaries"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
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

## Style and presentation-only exports

Use the shared `liquid-scientific-2` presentation defaults: white background, larger readable typography within the established canvas dimensions, semantic qualitative/sequential/diverging colours and redundant labels, markers or line styles. Keep scientific figure labels English by default, independently of the interface or documentation locale. Preserve the actual values, sample mapping, bins, normalization, fitted coordinates, uncertainty, missingness, axes and interpretation limits when changing appearance.

PNG is the report preview. For an existing registered figure, inspect the current `export_figure` contract and use its supported presentation-only action when requested. Preserve its saved physical dimensions, aspect ratio and font sizes by default; use 300 DPI unless the user chooses 600 or 900 DPI. Supported formats are PNG, SVG and PDF. The quick UI has only format, resolution and one Export action, which uses the browser's Save picker where supported or its native save/download path. Do not ask for width, height or font size for an ordinary export, shrink the figure to a fixed width, or add a separate download step. Additional size/font/palette controls are for explicit requests within the current bounded tool contract, not permission to re-fit a model or recompute statistics. Keep the original palette for continuous/diverging values unless the requested colour change preserves the scale's meaning. Inspect the resulting labels, legends, raster layers and physical dimensions. SVG/PDF can retain raster layers and need not be fully editable.

Export from the verified frozen display source owned by this conversation. Its local private source is separate from the PNG; the PNG carries a source digest, not the raw scene. For historical assay PCA/feature-profile figures, the tool can also verify the explicit stored score/z-score CSVs and required original mapping before creating a private display basis; use its actual availability result. A historical figure without either supported source remains available for viewing and explanation; do not reconstruct exact data or promise a frozen export from its pixels. Preserve its original file. New variants receive separate outputs and retain source provenance. Existing interactive figures remain usable; externally supplied Plotly screenshots or exported PNG/JPEG files follow the ordinary image-discussion path and do not acquire exact numerical provenance through appearance alone.

## Interaction
When users request a different plot, address it independently of the next planned task. Reuse compatible numeric outputs; rerun expensive steps only with explicit permission.

Distinguish `completion_status=complete` from task readiness. A completed task can have `ready=false` because no rerun is required. Use `list_results` and `read_artifact` on its registered opaque IDs, then deliver or publish the existing requested figures with their supporting tables. If a compatible plotting task is ready and plotting was authorized, execute that actual key; do not stop at a plan when the required local inputs are present. A bounded summary may withhold row values while the complete figure/table can still be embedded locally. State unavailable semantic audit evidence precisely instead of claiming the registered plot does not exist.

## New-method figure contracts

Choose figures from actual verified outputs: observed/fitted length curves with residuals and supported uncertainty; RNA peaks with explicit transcript/genome coordinates; two-channel droplet amplitude with proposed/accepted/rain/unresolved labels; LC-MS TIC/EIC and run-order QC drift before/after correction; protein contrast effects with intervals; MOFA factors/loadings/variance; patient-level MRD timelines with treatment and assay changes.

Each view needs its registered numeric source, units, sample/patient denominator, missingness and sampling rule. Do not draw missing blood samples as negative MRD or unsupported uncertainty as zero. A curve/embedding alone does not establish TF, gene expression or a clinical response. Mark migrated results below V2 as experimental and identify the implemented subset. A planned method does not warrant a synthetic figure presented as observed evidence.

For longitudinal VAF, reuse the registered availability audit, visit-summary table, measured VAF rows and trajectory. The local trajectory retains every declared visit, masks plotted values for failed/uncollected/unevaluable samples and breaks lines at missing visits or assay/threshold changes. Numeric time requires explicit units; category visit order is not elapsed time. Availability counts describe reported evaluability, not clinical MRD positivity or clearance. Publish the existing length-fit/residual, reviewed partition-quantification/uncertainty and timeline figures together when that is the user's request; preserve each assay's distinct units and interpretation limits rather than inventing one shared scale or new combined numerical model.

In particular, NGS locus VAF, dPCR mutant fraction and copies per volume need their actual denominators and assay labels. Do not join them into one continuous trend merely because they share a patient or time axis; use separate series/panels unless comparability and any conversion are explicitly justified. Show a conditional count interval as such, not as total assay precision.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

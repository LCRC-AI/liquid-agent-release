---
name: plasma-proteomics
description: Interpret plasma protein abundance from mass spectrometry or affinity platforms with assay-specific QC and identification uncertainty.
metadata:
  title: Plasma Proteomics
  parent: assay-routing
  tier: specialist
  formats: "mzML, mzTab, peptide/protein abundance matrices, affinity assay tables"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
---

# Plasma Proteomics

## Representation
Distinguish spectra, peptide identifications, protein summaries and affinity-platform normalized units. Require platform, feature identifiers, calibration/normalization, batch and sample metadata. Protein groups are not necessarily individual proteins.

## QC and modelling
For mass spectrometry retain identification confidence, peptide-to-protein mapping and missingness mechanism. For affinity assays inspect controls and platform-defined units; do not equate relative signal to molar concentration. Examine dynamic range, missingness, dilution and batch before imputation or differential analysis.

Choose transformations and modelling appropriate to the supplied scale. Preserve a holdout before selecting proteins or imputing/scaling. Report effect sizes, multiple-testing policy and cross-platform limitations.

## Capability and output
Raw spectra require a proteomics engine; do not pass mzML to DNA tools. If unavailable, explain the external processing/export needed. For compatible registered tables, show QC/missingness and abundance views without claiming new protein identification. Biomarker associations require independent validation and cannot establish diagnosis.

## Available table operations

`configure_assay` can stage a `plasma-proteomics` contract with declared `abundance` or `log_abundance` and units, without editing the source or running analysis. The local engine validates a processed feature-by-sample table and generates missingness, distributions, feature profiles and exploratory PCA. Non-detections remain missing. It does not identify peptides from raw spectra, normalize platform controls or fit a protein differential model. Do not label these exploratory displays as protein identification or substitute an RNA count contrast.

## Sources

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

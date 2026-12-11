---
name: circulating-tumour-cells
description: Review blood CTC enumeration and molecular profiles with enrichment bias, detection definition and longitudinal denominators.
metadata:
  title: Circulating Tumour Cell Measurements
  parent: assay-routing
  tier: specialist
  formats: "CTC count tables, marker summaries, CTC molecular matrices"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
---

# Circulating Tumour Cell Measurements

## Define the measurement
Require collection volume, enrichment/platform, identification criteria, viable-cell handling and assay detection limits. Zero detected cells is not proof of no tumour cells. Marker-dependent enrichment can miss biological subpopulations.

## Analysis
Use counts per declared blood volume and distinguish clusters, individual cells and technical replicates. Longitudinal comparisons need patient pairing and consistent platform/volume. Molecular CTC profiles require appropriate single-cell or bulk processing, with dropout/amplification and contamination considered.

## Interpretation
Do not infer tissue identity, malignancy or clinical response from an unvalidated count threshold. Thresholds from another cancer/platform cannot simply transfer. Request source protocol and validation evidence when missing.

For a named clinical platform or treatment-evidence question, read the [CellSearch and trial evidence cards](references/evidence.md#platform-and-intervention-evidence). Preserve epithelial-marker selection, cancer/stage, assay and endpoint. Prognostic enumeration, molecular markers such as AR-V7 and randomized treatment-strategy evidence are different claims. Historical platform cutoffs are context-specific examples, not default thresholds for this count-table engine or instructions to select treatment.

## Product boundary
This skill addresses numeric enumeration and molecular data only. It does not expose an image classifier or claim an installed cell-calling engine. Route molecular features to compatible specialist guidance; when executable support is absent, report an evidence-based assay review and exact prerequisites.

## Deliver
Counts and denominators table, detection/missingness summary, patient-level trends when supported, and platform/selection limitations.

## Available table operations

For supplied accepted counts, the `circulating-tumour-cells` / `cell_counts` contract requires sample_id, cell_count and volume_ml. It produces cells/mL and exact Poisson 95% intervals, including a positive upper bound at zero counts. This does not establish cell identity, recovery efficiency or a clinical threshold. A separate raw-count molecular matrix supports exploratory QC, not automatic RNA inference. `configure_assay` stages the declaration and inputs without running either operation.

## Rare-cell RNA and paired receptor interpretation

SWIFT-seq motivates rare CTC transcriptome/B-cell receptor questions, not an installed single-cell pipeline (C12). Distinguish enumeration, bulk targeted RNA and genuine cell-resolved paired receptor data. Require cell-barcode/molecule identity, enrichment/capture provenance, doublet and ambient-RNA checks, and patient-level nesting before describing clones or dynamics. Multiple cells from one patient are not independent patients; bulk counts cannot establish single-cell receptor pairing.

GSE160314 can exercise CTC material/table routing but is not SWIFT-seq validation. A missing single-cell/receptor-processing tool must be reported explicitly; compatible accepted-count or supplied-matrix QC can still be done within authorization. Keep paired marrow/CTC measurements as repeated evidence, not a doubled cohort.

## Sources

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

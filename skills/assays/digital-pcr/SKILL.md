---
name: digital-pcr
description: Review ddPCR/dPCR partition counts, thresholding, concentration uncertainty and detection/quantification limits.
metadata:
  title: Digital PCR Liquid-Biopsy Assays
  parent: assay-routing
  tier: specialist
  formats: "partition counts, droplet classifications, copies-per-volume tables, VAF assays"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
---

# Digital PCR Liquid-Biopsy Assays

## Required fields
Capture platform, assay target, input/dilution, reaction and analysed volume, total/accepted/positive partitions, control results and threshold policy. Distinguish copies per reaction, per extracted volume and per plasma volume.

## QC and quantification
Review negative/positive controls, partition exclusion, rain/threshold ambiguity, inhibition and saturation. Concentration derives from partition occupancy under the assay's statistical model, not simply percent positive droplets. Retain uncertainty, dilution and conversion factors. For variant assays keep mutant and wild-type evidence and cross-reactivity explicit.

## Detection and reporting
Separate limit of blank, detection and quantification; a detected signal need not be reliably quantified. Zero positives still has an uncertainty bound. Do not invent a universal positive threshold or turn exploratory measurements into a diagnostic conclusion.

## Capability
If the system lacks validated partition fitting, do not recalculate clinical concentrations through unrelated cfDNA tools. Inspect supplied quantified results with provenance, propose necessary validation and clearly label what was and was not computed.

For accepted partition counts, `configure_assay` can stage an explicit `digital-pcr` / `partitions` contract in the conversation workspace. Confirm columns, nL partition volume and dilution; then inspect available tasks. The local assay-table engine computes occupancy concentration and exact-binomial transformed 95% intervals, with zero-positive and saturated flags. Loading guidance or configuring inputs is not authorization to run.

These intervals describe count-sampling uncertainty conditional on accepted partition labels and the supplied volume/dilution values. They do not propagate extraction, pipetting, volume-calibration or between-reaction variability; use appropriate experimental replicates and those error sources when assessing overall precision or small longitudinal changes. A computable estimate is not evidence that the assay's LoQ or LoD has been validated. Read the [uncertainty source note](references/evidence.md#conditional-count-uncertainty) when interpreting these bounds.

This engine cannot inspect raw droplet fluorescence, rain, inhibition, threshold selection or blank/LOD validation from count columns alone. Separate executable numerical checks from missing upstream evidence in the plan and report. Never claim those unavailable checks have passed. Do not substitute a percentage-positive calculation for concentration or equate a zero estimate with absence.

For low-input non-detection or MRD questions, load `mrd-assay-design` and establish amplifiable target molecules, recovery and background when available. Input mass alone does not establish an assay-independent detection limit, and increasing partition count cannot recover molecules absent from the aliquot. Preserve valid count estimates while reporting absent upstream evidence.

## Deliver
Per-sample assay/QC table, actual concentrations with units and intervals when supplied or validly computed, detection-limit annotations and a cautious interpretation.

## Raw amplitude to reviewed accepted partitions

Keep the sequence amplitude CSV/run template and controls → supported clustering/target-label proposal → uncertain/rain/rejected droplets → explicit human review → accepted counts → Poisson concentration. The historical D6 label refers to the ddPCRclust-related clustering route described in the [source notes](references/evidence.md), not a validation grade. A generic k-means/GMM or filename does not establish ddPCRclust reproduction. Confirm actual two-channel/target patterns, negative/single-positive controls, channel identity and cross-talk; do not force overlapping/missing clusters into positive/negative labels.

Preserve proposed and accepted labels, counts, review provenance and versions. Automatic threshold suggestions are not silently accepted. The existing count-based quantifier uses only confirmed accepted partitions and documented volume/dilution; it cannot reconstruct raw fluorescence classification or validate MRD LoB/LOD from counts. Keep zero-positive uncertainty, saturation and unresolved QC visible.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

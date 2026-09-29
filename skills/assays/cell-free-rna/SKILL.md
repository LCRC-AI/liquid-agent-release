---
name: cell-free-rna
description: Assess plasma cfRNA counts and transcript profiles with degradation, contamination, library-strategy and count-model constraints.
metadata:
  title: Cell-Free RNA Transcriptomics
  parent: assay-routing
  tier: specialist
  formats: "RNA FASTQ, aligned RNA BAM, gene/transcript counts, TPM"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
---

# Cell-Free RNA Transcriptomics

## Intake
Identify total/small/poly(A)-selected library strategy, strandedness, read layout, annotation version, spike-ins and specimen handling. Plasma cfRNA composition is not equivalent to tissue bulk RNA. Confirm whether values are counts, TPM, normalized abundance or log transforms.

## QC
Inspect RNA species composition, rRNA/mitochondrial contribution, haemolysis or blood-cell contamination indicators, library complexity and missing genes. Technical differences can dominate tissue-of-origin signals.

## Analysis
Use RNA-appropriate quantification, not DNA encoders or fragment CNV tools. With count matrices, retain integer/count provenance and design information; do not feed TPM/log values as raw counts into count-based models. Filter and normalize by a documented method and fit covariates only when identifiable.

Show sample composition/count distributions, exploratory structure and actual differential results with effect sizes/FDR when labels and replicates support them. For tissue attribution require an appropriate reference and report mixture ambiguity.

## Capability boundary
If the catalog lacks RNA alignment/quantification or differential modelling, say which operation is unavailable and request suitable processed outputs or an explicit integration task. Do not call cfDNA analysis on arbitrary RNA files and report success.

The explicit assay-table engine supports declared `cell-free-rna` matrices. `configure_assay` can stage a contract without editing originals or executing. QC produces distributions, missingness, variable-feature heatmaps and bounded PCA. A separately authorized PyDESeq2 contrast accepts unnormalized integer counts, exactly two declared groups and at least three confirmed independent replicates per group. Patient, batch, paired or time designs require a reviewed multifactor workflow; do not discard covariates to pass the gate. Report effect sizes, adjusted p-values and model warnings. QC does not automatically authorize the contrast.

When two completed count definitions use identical cohort metadata and contrast, `inspect_workspace` can offer separate RNA matrix-concordance and differential-effect-concordance tasks. Choose these only for a relevant user question. They match exact sample and feature IDs, compare all common features using log2(CPM + 1), and compare DE effects/FDR overlap within the common finite-test universe. They reuse completed fits; missing adjusted p-values remain untested. Report the left/right count definitions and inherited fitting warnings. Same-donor concordance is descriptive, never independent validation, and does not adjust cohort confounding.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

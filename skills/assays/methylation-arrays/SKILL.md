---
name: methylation-arrays
description: Assess IDAT/probe beta or M-value matrices, platform annotation, probe QC and batch before differential methylation.
metadata:
  title: Methylation Array and Probe Matrices
  parent: assay-routing
  tier: specialist
  formats: "IDAT, beta matrices, M-value matrices, probe annotations"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
---

# Methylation Array and Probe Matrices

## Identify
Require platform/version, probe identifiers, sample sheet and preprocessing provenance. Raw IDAT needs array-specific processing; a beta-value matrix is already processed and cannot recover raw intensity QC.

Distinguish 450K, EPIC v1 and EPIC v2 with the actual manifest and genome annotation. EPICv2 identifiers can include suffixes distinguishing replicate probes; do not strip them or collapse duplicate CpG targets silently. Current minfi can process EPICv2 with compatible manifest/annotation settings; SeSAMe is another upstream option, not an automatic replacement or installed product capability. Check the actual software version and [EPICv2 notes](references/evidence.md#2026-11-10-array-version-and-probe-semantics) before prescribing raw-array processing.

## QC and analysis
For raw arrays use validated array tools if installed; inspect detection metrics, failed probes/samples and supplied controls. For processed matrices inspect value ranges, missingness, probe duplication, platform compatibility and batch. State unavailable raw-intensity checks.

Keep beta values, M-values and coverage counts distinct. Use platform-aware annotation/filter policy, biological replication and explicit multiple-testing control. Avoid forcing probe data into interval/sequence preprocessing. Do not pool incompatible probe sets without an explicit harmonization strategy.

Review supplied detection/quality masks, SNP-affected and cross-hybridizing probes and an explicit replicate-probe policy. Cell composition can confound blood-derived methylation, but a whole-blood leukocyte reference is not automatically suitable for plasma cfDNA. Use a specimen-compatible reference/design and report missing raw QC or composition evidence rather than fabricating it.

## Deliver
Sample/probe accounting, beta/M-value distributions, labelled exploratory structure and differential tables only when the design supports them. Array data cannot support true paired-fragment or nucleotide-read visualization. If no array adapter is present, provide a precise input/QC review and export requirement, not a fabricated processing result.

## Available table operations

`configure_assay` can stage a `methylation-arrays` / `beta` contract with a processed feature-by-sample table. The local engine checks the [0,1] range, duplicates and missingness, and produces distributions, heatmaps and bounded PCA while preserving missing probes. It does not process raw IDAT, accept M-values as beta, compute DMRs or reconstruct detection p-values. Configuration and skill loading do not authorize execution.

## Sources

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

---
name: methylation-arrays
description: Assess IDAT/probe beta or M-value matrices, platform annotation, probe QC and batch before differential methylation.
metadata:
  title: Methylation Array and Probe Matrices
  parent: assay-routing
  tier: specialist
  formats: "IDAT, beta matrices, M-value matrices, probe annotations"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
---

# Methylation Array and Probe Matrices

## Identify
Require platform/version, probe identifiers, sample sheet and preprocessing provenance. Raw IDAT needs array-specific processing; a beta-value matrix is already processed and cannot recover raw intensity QC.

## QC and analysis
For raw arrays use validated array tools if installed; inspect detection metrics, failed probes/samples and supplied controls. For processed matrices inspect value ranges, missingness, probe duplication, platform compatibility and batch. State unavailable raw-intensity checks.

Keep beta values, M-values and coverage counts distinct. Use platform-aware annotation/filter policy, biological replication and explicit multiple-testing control. Avoid forcing probe data into interval/sequence preprocessing. Do not pool incompatible probe sets without an explicit harmonization strategy.

## Deliver
Sample/probe accounting, beta/M-value distributions, labelled exploratory structure and differential tables only when the design supports them. Array data cannot support true paired-fragment or nucleotide-read visualization. If no array adapter is present, provide a precise input/QC review and export requirement, not a fabricated processing result.

## Available table operations

`configure_assay` can stage a `methylation-arrays` / `beta` contract with a processed feature-by-sample table. The local engine checks the [0,1] range, duplicates and missingness, and produces distributions, heatmaps and bounded PCA while preserving missing probes. It does not process raw IDAT, accept M-values as beta, compute DMRs or reconstruct detection p-values. Configuration and skill loading do not authorize execution.

## Sources

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

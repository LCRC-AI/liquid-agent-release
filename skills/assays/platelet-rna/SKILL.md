---
name: platelet-rna
description: Assess tumour-educated platelet RNA purity, activation, handling and splice/gene representation with platelet-specific study and validation constraints.
metadata:
  title: Platelet RNA and Tumour-Educated Platelets
  parent: assay-routing
  tier: specialist
  formats: "declared platelet RNA FASTQ/BAM, gene/exon/splice matrices, isolation and patient metadata"
  coverage: "V0 scientific guidance; ready table/prediction tools require an explicitly compatible contract. No reproduced TEP swarm classifier or raw splice pipeline is supplied."
  updated_at: "2026-11-10"
---

# Platelet RNA and Tumour-Educated Platelets

## Material first

Select for RNA isolated from platelets or tumour-educated platelet (TEP) studies. Platelet-associated RNA is not plasma cell-free RNA. Distinguish it from EV RNA, PBMC/WBC and CTC RNA using declared isolation/preparation metadata, not a shared blood label or RNA file extension.

## Intake and QC

Establish platelet isolation, purity/counts and leukocyte carryover evidence; activation, collection-to-processing delay, storage, drugs, inflammation and collection sites/batches; library/read layout/strandedness/reference; gene, exon or splice-feature definition and count/normalized/log scale. Keep sample/patient/draw/aliquot/run/technical-repeat hierarchy. Unknown purity or handling cannot be assumed adequate.

Assess measured-feature coverage, library size/composition, missingness, identifiable contaminant/activation indicators and associations with batch/handling when available. Statistical checks may be shared with other RNA workflows, but plasma cfRNA contamination/model assumptions cannot be applied unchanged. Do not claim a purification problem has been corrected by removing a few genes.

## Research analysis

Interpret only the supplied feature level. A gene matrix cannot restore absent junction/exon/splice evidence or read sequences. Establish case/control definition, stages, age/smoking/inflammation/medication and recruitment context. Confounded batch/outcome cannot be made identifiable by a normalization choice.

For a requested classifier, use an actually compatible existing frozen prediction framework and auditable baseline. Split by patient before feature selection, normalization and any swarm search/tuning. Freeze external test transforms/thresholds, report discrimination/calibration/uncertainty and failures. Published case-control thresholds do not establish population-screening performance or transfer directly to a new platform.

Read positive and unsuccessful validation evidence together: the 2019 thromboSeq protocol and 2022 pan-cancer study extend early TEP work, while Liefaard 2023 found poor independent breast-cancer classifier transfer and substantial hospital-associated variation. A published protocol or strong internal AUC does not establish reproducibility at a new site. Conversely, that study does not invalidate every platelet-RNA assay. Preserve cancer/population, handling, feature and validation scope; leukocyte-marker filtering alone is not a demonstrated remedy.

## Execution boundary and output

This package is V0 guidance, not a recreated dedicated TEP classifier. Inspect actual ready typed tools; verify their material/representation schema accepts platelet data before using them. Do not relabel platelet counts as `cell-free-rna` just to satisfy a tool gate. If no compatible execution route exists, state that gap and still complete requested material/QC/design interpretation. Raw splice processing requires a separately implemented, ready typed task.

Deliver material/feature compatibility and purity/handling unknowns, supported QC/design advice and limits of any classification claim. Collaborate with `data-intake`, `cohort-design`, `analysis-strategy`, `method-validation` and `scientific-reporting` as appropriate.

Positive example: inspect a declared platelet gene matrix and metadata for a patient-isolated baseline. Negative examples: reject unchanged plasma-model transfer, reconstruction of junction evidence from genes, or calling GSE160314 CTC reads platelet RNA.

Read [TEP evidence and dataset notes](references/evidence.md).

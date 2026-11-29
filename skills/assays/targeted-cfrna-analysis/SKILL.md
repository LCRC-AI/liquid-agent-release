---
name: targeted-cfrna-analysis
description: Assess targeted plasma cfRNA capture panels, molecular background, library compatibility and expression or fusion evidence without transferring published detection limits to ordinary RNA matrices.
metadata:
  title: Targeted Cell-Free RNA Analysis
  parent: cell-free-rna
  tier: specialist
  formats: "targeted RNA FASTQ/BAM, panel definitions, gene counts, controls, specimen metadata"
  coverage: "V0 scientific guidance; inspect_workspace must expose a compatible ready tool before execution. No complete RARE-seq pipeline or detection-limit validation is supplied by this skill."
  updated_at: "2026-10-03"
---

# Targeted Cell-Free RNA Analysis

## When to select

Select for targeted cfRNA capture, panel-specific expression, resistance-associated transcripts or RNA fusion/variant questions. First distinguish a targeted assay from ordinary total/small/poly(A) RNA profiling. A filename containing RARE does not establish the protocol or panel.

## Required inputs and unknowns

Confirm plasma/serum and collection/processing/storage, platelet and blood-cell carryover, RNA extraction, library chemistry/strandedness/adapters, read layout, capture panel and reference/annotation versions. Establish whether data are raw reads, aligned RNA, unnormalized counts, CPM/TPM or log abundance. Preserve sample, patient, draw, aliquot, assay version, run/batch and technical-replicate identities. Request panel targets, effective molecule evidence if measured, input volume, negative controls, background/error definitions and relevant treatment/timepoint information only as needed for the question. Record unknowns; do not infer them from accessions or filenames.

## Scientific steps

1. State whether the question concerns general count QC, capture-restricted expression, a particular fusion/variant, or feasibility of detection. These require different evidence.
2. Assess measured feature coverage, library complexity/depth, relevant negative background, handling/batch and contamination indicators. Removing highly expressed blood-cell genes is not proof that contamination has been eliminated.
3. Apply only the background correction, feature selection and normalization justified for the declared assay. A changed gene subset is not automatically the published RARE-seq panel. Expression counts do not reconstruct capture efficiency, RNA sequences or effective original molecules.
4. For biological comparison, retain patient independence and covariates. Select features and learn preprocessing inside training folds. Treatment-associated expression may reflect handling, systemic response or mixed sources as well as tumour biology.

## Execution and interpretation boundary

This package provides V0 guidance and input contracts. Read the current method catalog and `inspect_workspace`; use only compatible, actually ready cfRNA QC/count tools within the user's authorized scope. Loading guidance or configuring an assay does not execute or authorize a contrast. If an RNA calling/alignment/capture-specific operation is absent, identify the precise missing input or implementation and continue a valid requested QC/design task. Do not fabricate task keys or use DNA encoders as a substitute.

The published RARE-seq sensitivity is assay-specific. Ordinary plasma gene counts do not validate that detection limit or establish an ultrasensitive fusion/variant call. The complete author expression/pipeline/targeted-caller migration is not implicitly implemented here. New peak/embedding/sequence tools also require their own resource and validation gates.

## Deliver and collaborate

Return a concise panel/library/representation compatibility table, supported measurements, missing conditions, applicable QC and limits of any resistance/source interpretation. Collaborate with `data-intake`, `small-rna`, `cohort-design`, `analysis-strategy` and `method-validation` when relevant, rather than loading all assay skills.

Positive example: inspect declared targeted plasma counts and controls before suggesting a bounded QC route. Negative example: refuse to apply reported RARE-seq detection limits to an ordinary RNA matrix, while explaining the useful QC that remains possible.

Read [evidence and resource notes](references/evidence.md). Sources guide interpretation; they do not validate this dataset or create executable tools.

---
name: cell-free-rna
description: Assess plasma cfRNA counts and transcript profiles with degradation, contamination, library-strategy and count-model constraints.
metadata:
  title: Cell-Free RNA Transcriptomics
  parent: assay-routing
  tier: specialist
  formats: "RNA FASTQ, aligned RNA BAM, gene/transcript counts, TPM"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
---

# Cell-Free RNA Transcriptomics

## Intake
Identify total/small/poly(A)-selected library strategy, strandedness, read layout, annotation version, spike-ins and specimen handling. Plasma cfRNA composition is not equivalent to tissue bulk RNA. Confirm whether values are counts, TPM, normalized abundance or log transforms.

## QC
Inspect RNA species composition, rRNA/mitochondrial contribution, haemolysis, platelet carryover and other blood-cell contamination indicators, library complexity and missing genes. Technical differences can dominate tissue-of-origin signals.

Check residual DNA separately: record DNA-removal steps and evidence of their effectiveness, with no-RT controls when applicable. For compatible alignments inspect splice-junction support, exonic/intronic/intergenic distribution and expected strandedness together. Unspliced RNA, annotation gaps and library chemistry also affect these metrics; no single ratio or universal cutoff proves DNA contamination. A count matrix alone cannot establish read-level purity, and recorded DNase treatment does not by itself prove DNA removal.

## Analysis
Use RNA-appropriate quantification, not DNA encoders or fragment CNV tools. With count matrices, retain integer/count provenance and design information; do not feed TPM/log values as raw counts into count-based models. Filter and normalize by a documented method and fit covariates only when identifiable.

Show sample composition/count distributions, exploratory structure and actual differential results with effect sizes/FDR when labels and replicates support them. For tissue attribution require an appropriate reference and report mixture ambiguity.

## Capability boundary
If the catalog lacks RNA alignment/quantification or differential modelling, say which operation is unavailable and request suitable processed outputs or an explicit integration task. Do not call cfDNA analysis on arbitrary RNA files and report success.

The explicit assay-table engine supports declared `cell-free-rna` matrices. `configure_assay` can stage a contract without editing originals or executing. QC produces distributions, missingness, variable-feature heatmaps and bounded PCA. A separately authorized PyDESeq2 contrast accepts unnormalized integer counts, exactly two declared groups and at least three confirmed independent replicates per group. This is the wrapper's eligibility minimum, not a power or precision recommendation; assess the target effect, variability, desired precision and study design. Patient, batch, paired or time designs require a reviewed multifactor workflow; do not discard covariates to pass the gate. Report effect sizes, adjusted p-values and model warnings. QC does not automatically authorize the contrast.

When two completed count definitions use identical cohort metadata and contrast, `inspect_workspace` can offer separate RNA matrix-concordance and differential-effect-concordance tasks. Choose these only for a relevant user question. They match exact sample and feature IDs, compare all common features using log2(CPM + 1), and compare DE effects/FDR overlap within the common finite-test universe. They reuse completed fits; missing adjusted p-values remain untested. Report the left/right count definitions and inherited fitting warnings. Same-donor concordance is descriptive, never independent validation, and does not adjust cohort confounding.

## Library visibility, repeats and study populations

Record terminal-modification handling, actual phosphorylation/dephosphorylation or other library steps, adapters and read-length selection from the protocol rather than guessing enzymes from a name. Library chemistry changes which RNA species are observed. CPM/TPM cannot restore uncaptured molecules; across library types a missing feature is not automatically biological absence. SLiPiR-seq (C8) is a linear-RNA library strategy, not a capture panel: its 5′-phosphate independence does not remove the 3′-OH requirement or reverse-transcription limitations. Select `targeted-cfrna-analysis` for a verified capture-panel question such as RARE-seq; these are distinct assays.

For repeat-aware COMPLETE-seq interpretation retain repeat reference/annotation version, multi-mapping allocation, family/subfamily aggregation and uncertainty. Gene, repeat, peak and sequence-token representations differ even when derived from the same patients. GSE136651 has processed/normalized payload; its checked RAW.tar contains two gene_abundance TSV.GZ files, not FASTQ. Ordinary gene counts cannot supply missing repeat quantification (C9).

Distinguish prediagnostic high-risk, symptomatic diagnostic and independent validation populations. Preserve handling/normalization controls as technical roles, not extra classification patients. Liver-associated cfRNA can reflect non-tumor tissue response; elevated liver transcripts do not establish liver metastasis. New N13 processed data or raw runs require their own role/overlap review (C10).

Microbiome-derived cfRNA modification work measures special chemical features. Ordinary unmapped reads, microbial alignments or GSE174302 expression counts do not measure those modifications. Record reagent/environmental contamination and assay-appropriate negative controls. This is a knowledge/rejection boundary, not a microbial cancer-classification capability; retracted Poore 2020 is excluded as functional evidence (C11).

## Method-specific RNA representations

The current cfRNA peak tasks accept declared transcript-forward single-end fragments/BAM and matching transcript references, or complete candidate tables for the explicitly selected source/CLAM profile. These peak-input intervals do not establish original RNA molecule lengths without supporting library/read-through evidence. Genome-aligned inputs need verified transcript mapping before this route; they are not an alternative accepted coordinate system. Keep core peak discovery and frozen counting available within that contract. Full raw preprocessing, author consensus and CNN false-peak filtering are not delivered product steps. CNN diagnostics may explain missing rights, class semantics and preprocessing/reference closure, but cannot enter an executable plan; supplying weights alone does not unlock it. Discovery remains training-only for supervised evaluation (D1). Existing gene-matrix QC and supported count contrasts remain separate usable routes.

Exai-1 needs its exact sequence/abundance feature vocabulary, order, normalization, masks and compatible architecture/weights. GeneLLM needs actual eligible read sequences, tokenization, read filtering and sample pooling. Neither accepts an arbitrary gene matrix by relabeling it. Report coverage, unknown/missing/all-zero/OOD status and plasma/serum/library mismatch; embeddings are not a deployable cancer score (D3/D8).

FastNeo-style candidate detection needs real cfRNA reads, a versioned target sequence/database and molecule/read support with mapping/filter provenance. A candidate match is not demonstrated presentation, immunogenicity or treatment benefit (D11). Use the current typed task catalog for availability; guidance does not certify a complete RNA pipeline or permit arbitrary code execution.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

---
name: genomics-epigenomics
description: Genomics and epigenomics skill for genome-wide cfDNA signals, fragmentomics, methylation assay routing, low-pass WGS CNV analysis, region-centered profiles, and assay-aware preprocessing.
license: Project documentation; Apache-2.0 if the repository is distributed under that license.
metadata:
  parent: liquid-biopsy-analysis
  tier: shared
  title: Genomics and Epigenomics Skill
  skill_id: genomics-epigenomics
  domains:
    - genomics
    - epigenomics
    - fragmentomics
    - methylation
    - CNV
  source_type: default_skill
  updated_at: "2026-05-22"
---

# Genomics and Epigenomics Skill

## Scope

Use this skill when interpreting genome-wide cfDNA signals, epigenomic interval data, methylation assays, fragmentomics, copy-number profiles, or region-centered regulatory summaries.

## When To Use

- The dataset contains BED/BED.GZ intervals, BAM/CRAM alignments, bigWig/bedGraph tracks, methylation matrices, or low-pass WGS bins.
- The agent must choose between region aggregation, fragmentomics, methylation-specific processing, or CNV-style analysis.
- A user asks whether one assay can support fragmentomics, methylation, and CNV together.

## Practical Heuristics

- Fragmentomics and CNV can often share genome-wide sequencing inputs; methylation usually requires a dedicated assay or WGBS.
- Region-centered metaprofiles are appropriate for promoter, enhancer, CpG island, TF-binding, or OCR panels.
- MeDIP/MBD enrichment signals need background and bias-aware thinking; array beta values need table-centric analysis.
- LPWGS/ULPWGS copy-number workflows should consider binning, GC/mappability correction, segmentation, and arm-level summaries.
- WGBS can theoretically support methylation, fragmentomics, and coverage/CNV signals, but bisulfite chemistry can bias fragment interpretation.

## Red Flags

- Do not run CNV interpretation on sparse epigenomic peak intervals as if they were unbiased whole-genome coverage.
- Do not compare methylation assays without noting assay family and measurement scale.
- Be cautious when labels or metadata are inferred from filenames rather than explicit sample tables.

## Liquid Agent Workflow Implications

- For interval-style cfChIP/cfMeDIP signals, use preprocessing profiles that preserve assay semantics before encoding.
- For LPWGS, prefer the `lpwgs_cnv_profile` route and standard CNV/arm-burden analysis.
- For methylation expansion datasets, create assay-specific preprocessing probes before treating them as production workflows.

## Evidence Notes

This skill is a starting scaffold. It should be sharpened with dataset-specific papers and local validation notes as new public cohorts are downloaded.

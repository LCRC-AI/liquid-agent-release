---
name: genetics-dna-analysis
description: Genetics and DNA analysis skill for VCF, MAF, ctDNA variants, VAF, somatic filtering, CHIP/germline confounding, annotation-dependent variant features, and cautious variant interpretation.
license: Project documentation; Apache-2.0 if the repository is distributed under that license.
metadata:
  parent: liquid-biopsy-analysis
  tier: shared
  title: Genetics and DNA Analysis Skill
  skill_id: genetics-dna-analysis
  domains:
    - genetics
    - DNA analysis
    - variant interpretation
    - ctDNA
  source_type: default_skill
  updated_at: "2026-11-10"
---

# Genetics and DNA Analysis Skill

## Scope

Use this skill for questions involving VCF, MAF, ctDNA variants, VAF distributions, mutation burden, gene-level recurrence, and variant-effect annotations.

## When To Use

- The user supplies variant tables, VCF/MAF files, or targeted ctDNA panel outputs.
- A workflow needs to decide between simple variant signature features and annotation-dependent effect profiles.
- Results mention mutation recurrence, VAF shifts, resistance mutations, or longitudinal variant trajectories.

## Practical Heuristics

- Treat VAF as a quantitative signal affected by tumor fraction, assay depth, error suppression, and clonal hematopoiesis.
- Prefer strict somatic-style preprocessing when matched normal or PBMC information is available.
- Use `vcf_signature` as a conservative default for sparse variant tables.
- Use `variant_effect_profile` only when effect scores such as CADD, SpliceAI, DeepSEA, or comparable annotations already exist.
- For longitudinal data, distinguish newly emerging variants, persistent variants, and variants with falling VAF.
- Keep gene-level recurrence and sample-level burden separate; they answer different questions.

## Red Flags

- Low-VAF calls without UMI/error suppression can be unstable.
- CHIP-associated genes can create misleading plasma signals without matched-normal filtering.
- Different targeted panels cannot be compared naively without accounting for panel content.
- Lack of coverage or depth metadata limits interpretation.

## Liquid Agent Workflow Implications

- Route raw VCF/MAF inputs through variant preprocessing before downstream summaries.
- Raw-signal variant views should include VAF distribution and, when possible, longitudinal VAF trajectories.
- The standard variant mainline is still lighter than epigenomic and LPWGS paths, so reports should be explicit about what is supported now versus future work.

## Evidence for origin, SV and detectability

Lung-CLiP source evidence reinforces risk-matched controls and matched WBC checks; known cancer genes alone do not distinguish CHIP, germline, technical noise and tumor origin (C18). Without adequate matched leukocyte or validated alternative source-attribution evidence, retain origin uncertainty while allowing supported VAF summaries. Same-patient tumour evidence must be assessed with its normal/background and assay limitations, not treated as proof by annotation alone. Original screening performance cannot be assigned to a different panel or ordinary mutation table.

Use `ctdna-structural-variants-and-clones` for explicit junction/orientation, molecule support and patient-specific clone tracking. SV breakpoints, SNVs and copy-number segments have different evidence; none can be substituted for another. `mrd-assay-design` owns molecule/background detectability, while `mrd-longitudinal-interpretation` owns repeated-draw evidence. Read totals are not unique molecules or validated LOD.

If chemistry transformed bases, preserve original/converted-base and linked-strand decoding with the specialist. Do not claim missing molecular or clinical evidence can be recovered from a VCF.

## Evidence Notes

This skill should be expanded with assay-specific ctDNA papers, panel documentation, and expert review notes.

Read [source notes](references/evidence.md) for actual access and evidence limits.

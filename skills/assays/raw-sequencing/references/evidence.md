# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [SAM/BAM/CRAM specifications](https://samtools.github.io/hts-specs/): Use alignment flags, pairing and reference metadata rather than treating every record as an independent fragment.
- [FastQC documentation](https://www.bioinformatics.babraham.ac.uk/projects/fastqc/): Read-level QC is diagnostic; warnings need interpretation in the context of cfDNA library preparation.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

- C6 provenance is maintained in `load_skill("default:methylation-bisulfite", reference="references/evidence.md")`; do not claim a separate full-paper review or copy the specialist as a forced ancestor.

- C7 provenance is maintained in `load_skill("default:methylation-bisulfite", reference="references/evidence.md")`; do not claim a separate full-paper review or copy the specialist as a forced ancestor.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

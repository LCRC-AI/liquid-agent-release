# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [GA4GH specifications](https://samtools.github.io/hts-specs/): Use the declared format version and reference conventions when validating headers.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

- C9 provenance is maintained in `load_skill("default:cell-free-rna", reference="references/evidence.md")`; do not claim a separate full-paper review or copy the specialist as a forced ancestor.

- C14 provenance is maintained in `load_skill("default:plasma-proteomics", reference="references/evidence.md")`; do not claim a separate full-paper review or copy the specialist as a forced ancestor.

- C15 provenance is maintained in `load_skill("default:small-rna", reference="references/evidence.md")`; do not claim a separate full-paper review or copy the specialist as a forced ancestor.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

## Preanalytical handling

Checked: 2026-11-10. [NCI Biospecimen Evidence-Based Practices: cfDNA collection and processing](https://doi.org/10.17504/protocols.io.kxygxyz7dl8j/v1) provides tube, delay, cell-removal, storage and extraction guidance for plasma cfDNA. Access: the NCI-authored protocols.io v1 PDF's collection/processing instructions were inspected; its linked evidence attachment was not fully reviewed. This supports recording actual handling and departures from a matched SOP, not one universal tube/time rule or retrospective proof of specimen integrity. Existing labels and file hashes do not independently establish patient identity; genomic concordance needs appropriate measured inputs and a compatible validated operation.

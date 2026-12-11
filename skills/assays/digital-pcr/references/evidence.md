# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [dMIQE2020](https://doi.org/10.1093/clinchem/hvaa125): Digital PCR reporting should preserve experiment design, controls and quantitative interpretation requirements.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

D6 planning source: [ddPCRclust primary study](https://pmc.ncbi.nlm.nih.gov/articles/PMC6061851/) and [author repository](https://github.com/bgbrink/ddPCRclust). Tiny DESCRIPTION metadata was observed on master, version 1.0.1, Artistic-2.0. Algorithm/reference classification and payloads were not read or validated here.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

## Conditional count uncertainty

Checked: 2026-11-10. [dMIQE2020, original guideline](https://doi.org/10.1093/clinchem/hvaa125), [open paper PDF](https://www.gene-quantification.com/huggett-et-al-dmiqe-update-2020.pdf), distinguishes theoretical partition-count variance from experimental variability between reactions, including pipetting and sampling. Access: the original paper's quantification/uncertainty passages were inspected; supplementary tables were not reviewed. The current transformed-binomial interval conditions on accepted counts and supplied volume/dilution; it does not propagate all upstream error or validate LoB/LoD/LoQ. Use `mrd-assay-design` for input-molecule/background evaluability rather than a universal mass-based detection claim.

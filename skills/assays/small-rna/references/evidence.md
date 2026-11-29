# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [Cell-free transcriptome study](https://www.nature.com/articles/s41467-021-22444-1): Library strategy and blood-cell background matter for circulating RNA interpretation; do not directly generalize whole-transcriptome performance to small-RNA assays.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

### C15: Blood cell origin of circulating microRNAs: a cautionary note for cancer biomarker studies
- Source: [Blood cell origin of circulating microRNAs: a cautionary note for cancer biomarker studies](https://doi.org/10.1158/1940-6207.CAPR-11-0370); PMID [22158052](https://pubmed.ncbi.nlm.nih.gov/22158052/). Year: 2012 volume;2011 online. Checked: 2026-10-03.
- Evidence/unit: Blood-cell/hemolysis measurements and a transplant longitudinal example;79 literature biomarker entries are not 79 independent study subjects.
- Increment and limit: Blood-cell counts and hemolysis alter miRNA; a cancer-associated miRNA or one QC ratio does not prove tumor origin.
- Actual access: Full indexed abstract/bibliographic record only; platform-specific threshold/reference datasets not obtained.

- C8 provenance is maintained in `load_skill("default:cell-free-rna", reference="references/evidence.md")`; do not claim a separate full-paper review or copy the specialist as a forced ancestor.

- C11 provenance is maintained in `load_skill("default:cell-free-rna", reference="references/evidence.md")`; do not claim a separate full-paper review or copy the specialist as a forced ancestor.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

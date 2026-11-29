# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [Bismark methylation extraction](https://felixkrueger.github.io/Bismark/usage/methylation-extraction/): Coverage and cytosine outputs retain counts and context; inspect format and coordinate conventions.
- [Moss et al., 2018](https://www.nature.com/articles/s41467-018-07466-6): Cell-type methylation atlases enable research deconvolution under a defined reference mixture model.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

### C6: Multimodal cell-free DNA whole-genome TAPS is sensitive and reveals specific cancer signals
- Source: [Multimodal cell-free DNA whole-genome TAPS is sensitive and reveals specific cancer signals](https://doi.org/10.1038/s41467-024-55428-y); PMID [39779727](https://pubmed.ncbi.nlm.nih.gov/39779727/). Year: 2025. Checked: 2026-10-03.
- Evidence/unit: Symptomatic diagnostic-accuracy study using deep 80x whole-genome TAPS; matched tumors serve validation rather than guiding the assay.
- Increment and limit: TAPS preserves a distinct multimodal chemistry/genetic interpretation; deep-library performance cannot be assigned to arbitrary shallow WGBS.
- Actual access: Full indexed abstract/bibliographic record only; conversion decoder and underlying cohort not inspected.

### C7: Methyl- CODEC enables simultaneous methylation and duplex sequencing
- Source: [Methyl- CODEC enables simultaneous methylation and duplex sequencing](https://doi.org/10.1093/nar/gkaf482); PMID [40464685](https://pubmed.ncbi.nlm.nih.gov/40464685/). Year: 2025. Checked: 2026-10-03.
- Evidence/unit: Library-method comparison; abstract does not establish a plasma cancer-screening cohort.
- Increment and limit: Linked strands plus conversion-resistant bases distinguish original sequence from conversion; ordinary VCF lacks that experimental identity.
- Actual access: Full indexed abstract/bibliographic record only; raw strand decoder, supplements and assay fixtures not inspected.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

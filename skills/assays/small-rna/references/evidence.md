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

## 2026-11-10 normalization, annotation and library-bias notes

- [Xiang et al., U6 is not a suitable endogenous control for the quantification of circulating microRNAs, BBRC (2014)](https://doi.org/10.1016/j.bbrc.2014.10.064), [primary abstract](https://pubmed.ncbi.nlm.nih.gov/25450382/): serum measurements found variable U6 and freeze-thaw sensitivity. Original abstract inspected, not full assay data. U6 is snRNA; tissue/cell reference use does not establish stability in plasma/serum. This does not nominate a universal replacement normalizer.
- [Tosar et al., Non-coding RNA fragments account for the majority of annotated piRNAs expressed in somatic non-gonadal tissues, Communications Biology (2018)](https://doi.org/10.1038/s42003-017-0001-7), [primary record and figure descriptions](https://pubmed.ncbi.nlm.nih.gov/30271890/): ncRNA fragments in piRNA databases can dominate apparent plasma/somatic piRNA expression. Original abstract and figure descriptions inspected, not a new local annotation reanalysis. Require overlapping-ncRNA/mapping review; a database hit alone does not establish PIWI association or biogenesis.
- [Giraldez et al., Comprehensive multi-center assessment of small RNA-seq methods for quantitative miRNA profiling, Nature Biotechnology (2018)](https://doi.org/10.1038/nbt.4183): synthetic reference and plasma RNA experiments found protocol- and sequence-dependent bias while relative quantification between samples could be reproducible. Original abstract and selected indexed methods/results passages inspected; supplements and reads not reproduced. This supports preserving kit/adapter identity and common-reference evidence, not declaring every between-sample comparison invalid.

Operational interpretation: inspect RNA-class dominance, haemolysis, sparsity and size-factor behavior. CPM changes with the counted composition; DESeq2 median-of-ratios relies on suitable reference/feature assumptions rather than immunity to every compositional shift. A few very abundant features alone do not prove its failure. The existing raw-count engine remains available within its actual design gates; a minimum replicate gate is not a power guarantee.

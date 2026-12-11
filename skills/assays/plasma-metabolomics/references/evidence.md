# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [mzTab-M specification](https://hupo-psi.github.io/mzTab/2_0-metabolomics-release/mzTab_format_specification_2_0-M_release.pdf): Metabolomics results preserve quantification and identification evidence as distinct layers.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

### C16: Procedures for large-scale metabolic profiling of serum and plasma using gas chromatography and liquid chromatography coupled to mass spectrometry
- Source: [Procedures for large-scale metabolic profiling of serum and plasma using gas chromatography and liquid chromatography coupled to mass spectrometry](https://doi.org/10.1038/nprot.2011.335); PMID [21720319](https://pubmed.ncbi.nlm.nih.gov/21720319/). Year: 2011. Checked: 2026-10-03.
- Evidence/unit: Methods/protocol across analytical batches, not a new cancer diagnostic-validation cohort.
- Increment and limit: QC-based drift correction requires ordered run/QC evidence and before/after assessment, separate from extraction, annotation and outcome evaluation.
- Actual access: Full indexed abstract/bibliographic record only; full protocol defaults and reference numerical outputs not inspected.

### C17: Noninvasive detection of any-stage cancer using free glycosaminoglycans
- Source: [Noninvasive detection of any-stage cancer using free glycosaminoglycans](https://doi.org/10.1073/pnas.2115328119); PMID [36469776](https://pubmed.ncbi.nlm.nih.gov/36469776/). Year: 2022. Checked: 2026-10-03.
- Evidence/unit: 2,064 samples from 1,260 cancer/healthy subjects; urine and plasma models have distinct specimen domains.
- Increment and limit: GAG composition/units and biofluid-specific assay/model identities cannot be inferred from a generic LC-MS feature name.
- Actual access: Full indexed abstract/bibliographic record only; chemical assay, author classifier and exact overlap/payload not inspected.

D4 planning source: [asari](https://doi.org/10.1038/s41467-023-39889-1), [author data](https://github.com/shuzhao-li-lab/data), ST002233/HZV029. mzML/QC roles and original feature-reference agreement require separate real acquisition/tool validation.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

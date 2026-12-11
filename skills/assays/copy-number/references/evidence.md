# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [ichorCNA maintained implementation](https://github.com/broadinstitute/ichorCNA): The tool estimates tumour fraction from ultra-low-pass whole-genome cfDNA using an explicit copy-number model and reference resources.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

D13 planning source: [informCNA](https://doi.org/10.1038/s44321-026-00399-4). The [official dilution record](https://zenodo.org/records/18403944) and API explicitly restrict files; the source LICENSE.txt is academic-use-only. No dilution payload, baseline/paired-input proof or independent numerical reproduction was obtained.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

## 2026-11-10 detection limits and origin confounding

- [ichorCNA author FAQ](https://github.com/broadinstitute/ichorCNA/wiki/FAQ), sections on data quality and tumour presence: the reported 3% lower detection example at 0.1× came from in-silico mixing of metastatic breast/prostate cfDNA with healthy donor cfDNA. The FAQ describes sufficient CNA events, including an arm gain and deletion, and warns that cancer type, coverage and noise affect interpretation. Actual access: the official FAQ sections read on 2026-11-10. This is an assay/benchmark-specific example, not a universal hard cutoff, an MRD-negative rule or a validation claim for Liquid Agent's independent CNA route.
- Tuveri et al., [Copy-number alterations in cell-free DNA can be transient or harbingers of clonal hematopoiesis](https://www.nature.com/articles/s41698-025-00877-x), npj Precision Oncology (2025), DOI [10.1038/s41698-025-00877-x](https://doi.org/10.1038/s41698-025-00877-x). Follow-up of plasma CNAs in apparently healthy people identified persistent low-grade clonal mosaicism as well as transient findings. Actual access: retrieved abstract/brief-communication summary; not complete longitudinal records or supplements.

Germline copy-number variation, haematopoietic mosaic changes and tumour CNAs need origin evidence rather than a label inferred from an abnormal plasma track. Near-diploid/CNA-sparse tumours may provide insufficient information even when ctDNA is present. Preserve descriptive depth/CNA results and uncertainty; do not force a tumour fraction or MRD status. Targeted-panel/off-target callers require their own panel/reference contracts and do not inherit a whole-genome depth benchmark.

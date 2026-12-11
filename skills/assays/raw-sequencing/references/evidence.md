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

## 2026-11-10 cfDNA preanalytics and identity

- Greytak et al., [Harmonizing Cell-Free DNA Collection and Processing Practices through Evidence-Based Guidance](https://pmc.ncbi.nlm.nih.gov/articles/PMC7334102/), Clinical Cancer Research (2020), DOI [10.1158/1078-0432.CCR-19-3015](https://doi.org/10.1158/1078-0432.CCR-19-3015). The NCI-supported guidance distinguishes plasma/serum, EDTA and stabilizing tubes, processing delay, two-step centrifugation, cellular DNA contamination and storage. Its procedure ranges are evidence-based examples, not one universal acceptance threshold for every validated tube, assay or archived dataset. Actual access: retrieved guidance summary and preanalytical recommendation table; not a complete laboratory SOP or validation of this project's inputs.
- [Illumina unique dual indexing guidance](https://www.illumina.com/techniques/sequencing/ngs-library-prep/multiplexing/unique-dual-indexes.html) distinguishes unique dual indexes, which help detect/filter index misassignment, from UMIs used for molecular families and error correction. Review the library's actual index/demultiplexing evidence; this does not establish that all contamination is index hopping or that UDI establishes sample identity. Actual access: official explanatory sections inspected on 2026-11-10.

Sample identity must be established with available molecular/laboratory evidence when consequential to the question; a manifest's matching names do not prove SNP concordance. These are review requirements, not a claim that Liquid Agent has run a fingerprint, contamination estimator or new raw-read pipeline.

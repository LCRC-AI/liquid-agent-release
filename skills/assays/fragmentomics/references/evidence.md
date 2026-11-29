# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [Cristiano et al., 2019](https://www.nature.com/articles/s41586-019-1272-6): Genome-wide cfDNA fragmentation was evaluated for cancer detection in a research cohort; transferring a signal requires matching assay and validation.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

### C1: Inferring gene expression from cell-free DNA fragmentation profiles
- Source: [Inferring gene expression from cell-free DNA fragmentation profiles](https://doi.org/10.1038/s41587-022-01222-4); PMID [35361996](https://pubmed.ncbi.nlm.nih.gov/35361996/). Year: 2022. Checked: 2026-10-03.
- Evidence/unit: 329 blood samples; 201 patients with cancer and 87 healthy adults. Repeated samples are not independent subjects.
- Increment and limit: Targeted promoter fragmentation entropy supports calibrated expression inference, not TPM from an arbitrary entropy.
- Actual access: Full indexed abstract/bibliographic record only; original model/calibration and supplements not inspected.

### C2: Cancer treatment monitoring using cell-free DNA fragmentomes
- Source: [Cancer treatment monitoring using cell-free DNA fragmentomes](https://doi.org/10.1038/s41467-024-53017-7); PMID [39433569](https://pubmed.ncbi.nlm.nih.gov/39433569/). Year: 2024. Checked: 2026-10-03.
- Evidence/unit: Two independent colorectal/lung cancer cohorts; exact subject accounting and training details not established from abstract.
- Increment and limit: DELFI-TF is a method-specific modeled quantity; treatment/prognostic associations do not certify a generic ratio or intervention benefit.
- Actual access: Full indexed abstract/bibliographic record only; no author weights or raw cohort obtained.

### C3: Clinical Validation of a Cell-Free DNA Fragmentome Assay for Augmentation of Lung Cancer Early Detection
- Source: [Clinical Validation of a Cell-Free DNA Fragmentome Assay for Augmentation of Lung Cancer Early Detection](https://doi.org/10.1158/2159-8290.CD-24-0519); PMID [38829053](https://pubmed.ncbi.nlm.nih.gov/38829053/). Year: 2024. Checked: 2026-10-03.
- Evidence/unit: 958 screening-eligible participants; 576 development and 382 held-out case/control participants.
- Increment and limit: Prospective case-control accuracy and an LDCT follow-up pathway differ from a general-population screen; projected deaths prevented came from a5-year model.
- Actual access: Full indexed abstract/bibliographic record only; no clinical outcome trial or classifier payload inspected.

### C4: Early detection of multiple cancer types using multidimensional cell-free DNA fragmentomics
- Source: [Early detection of multiple cancer types using multidimensional cell-free DNA fragmentomics](https://doi.org/10.1038/s41591-025-03735-2); PMID [40425843](https://pubmed.ncbi.nlm.nih.gov/40425843/). Year: 2025. Checked: 2026-10-03.
- Evidence/unit: Internal cancer/control cohort; independent 677 cancer/687 noncancer participants; preliminary 3,724 asymptomatic participants.
- Increment and limit: Preserve population and stage/cancer spectrum; independent case-control results and preliminary prospective screening results are distinct.
- Actual access: Full indexed abstract/bibliographic record only; unreported training/threshold details and resource access unverified.

D2 source: [Cell-free DNA size deconvolution resolves nucleosomal origins and reveals tumor-associated fragmentomic alterations](https://doi.org/10.1038/s41467-026-72925-4), 2026; [pinned MIT author source](https://github.com/nrlab-CRUK/cfDNA_size_deconvolution/tree/4222ad723fcd4cc8e9f805ae83ce6677931ade66). The project now has a bounded 1 bp cfDNA histogram engine. Its recorded author comparison checks ordinary, constrained and author-L2 variants on `example_size.txt`, and author-L2 on `example_size_sWGS.txt`: four passing parameter and binwise component/summed-curve comparisons. This is V2 in that scope, not V3 real-assay usability, independent-patient accuracy, TF or MRD validation. The independent guidance review inspected the staged comparison receipt and input/implementation contracts; it did not rerun those comparisons or read the entire article/supplement. Project receipt: `docs/development/upgrade-2026-10-03/d2-author-comparison.json`.

D9/D12 remain separately gated candidates: DOI 10.1038/s41467-024-46435-0 and DOI 10.1038/s41551-025-01370-3. Source algorithms, weights, reference comparisons and actual ready tools must be checked independently; D2 agreement does not validate either route.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

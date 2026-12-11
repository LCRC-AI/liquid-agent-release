# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [TRIPOD+AI reporting guidance](https://pmc.ncbi.nlm.nih.gov/articles/PMC11019967/): Any predictive claim using CTC measurements needs transparent development and validation; this is not a CTC-specific assay validation source.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

### C12: SWIFT-seq enables comprehensive single-cell transcriptomic profiling of circulating tumor cells in multiple myeloma and its precursors
- Source: [SWIFT-seq enables comprehensive single-cell transcriptomic profiling of circulating tumor cells in multiple myeloma and its precursors](https://doi.org/10.1038/s43018-025-01006-0); PMID [40781193](https://pubmed.ncbi.nlm.nih.gov/40781193/). Year: 2025. Checked: 2026-10-03.
- Evidence/unit: Paired marrow/CTC RNA and BCR from 101 patients and healthy donors; cells and paired materials are nested evidence.
- Increment and limit: Single-cell paired receptors can support clone questions; bulk CTC counts cannot establish receptor pairing or independent cell-level patients.
- Actual access: Full indexed abstract/bibliographic record only; single-cell classifier/raw receptor-processing software not obtained.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

## Platform and intervention evidence

Checked: 2026-11-10. These cards support assay/evidence interpretation, not an installed cell-identification pipeline or treatment recommendation.

- **CellSearch epithelial CTC enumeration.** The [official instructions for use](https://documents.cellsearchctc.com/pdf/e631600001/e631600001_EN.pdf) identify EpCAM+/CK+/DAPI+/CD45− events with morphology review, and distinguish metastatic breast, colorectal and castration-resistant prostate contexts. Its historical risk-stratification examples include 5 CTC/7.5 mL for breast/prostate and 3 for colorectal cancer. Access: intended-use, identification and clinical-interpretation passages inspected; no device experiment performed. These are platform/population-specific prognostic or monitoring examples used with other clinical methods, not universal cancer-positive thresholds.
- **STIC CTC.** [Bidard et al., JAMA Oncology](https://jamanetwork.com/journals/jamaoncology/fullarticle/2772793), DOI [10.1001/jamaoncol.2020.5660](https://doi.org/10.1001/jamaoncol.2020.5660): randomized HR-positive/HER2-negative metastatic breast-cancer strategy choosing chemotherapy versus single-agent endocrine therapy; CTC-driven choice was noninferior for progression-free survival in that setting. Access: original abstract, trial-setting and interpretation passages inspected; supplement not reviewed. Do not transfer this historical treatment comparison to every current regimen or cancer.
- **SWOG S0500.** [Smerage et al., original study](https://doi.org/10.1200/JCO.2014.56.2561): persistent high CTCs after initial chemotherapy were prognostic, but early switching chemotherapy did not improve overall survival. Access: original indexed abstract and trial-design/result passages inspected; full supplement not reviewed. Prognostic association alone does not establish benefit from changing treatment.
- **CTC AR-V7.** [Antonarakis et al., NEJM 2014](https://doi.org/10.1056/NEJMoa1315815): CTC AR-V7 mRNA was associated with resistance to enzalutamide/abiraterone in metastatic castration-resistant prostate cancer. Access: original indexed methods/discussion excerpts inspected; full-text access was restricted and supplements were not reviewed. The study does not establish causation or an all-platform treatment rule; an AR-V7 RNA assay is not ordinary CTC enumeration.

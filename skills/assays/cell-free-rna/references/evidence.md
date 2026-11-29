# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [Cell-free transcriptome characterization, 2021](https://www.nature.com/articles/s41467-021-22444-1): Plasma transcript profiling requires attention to blood-cell background and RNA-species composition.
- [DESeq2 vignette](https://bioconductor.org/packages/release/bioc/vignettes/DESeq2/inst/doc/DESeq2.html): Count-based differential analysis depends on suitable input counts and experimental design.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

### C8: Terminal modifications independent cell-free RNA sequencing enables sensitive early cancer detection and classification
- Source: [Terminal modifications independent cell-free RNA sequencing enables sensitive early cancer detection and classification](https://doi.org/10.1038/s41467-023-44461-y); PMID [38168054](https://pubmed.ncbi.nlm.nih.gov/38168054/). Year: 2024. Chemistry rechecked: 2026-11-10.
- Evidence/unit: Multiple cancer groups and cancer-free participants; exact independent splits not derived here.
- Increment and limit: SLiPiR-seq uses polyadenylation, reverse transcription and splint ligation to cDNA, bypassing RNA 5′-phosphate dependence. It still requires RNA 3′-OH and has reverse-transcription/modified-RNA and circular-RNA limitations. It is not a targeted capture panel; normalization does not restore uncaptured molecules.
- Actual access: The October review was abstract/bibliographic only. The November recheck retrieved selected full-text library-preparation, benchmarking and limitations passages through Europe PMC XML; supplements, classifier code and raw cohorts were not reviewed or reproduced. Do not transfer this chemistry's findings to all terminal modifications or all RNA species.
- Distinct capture source: [Nesselbush et al., An ultrasensitive method for detection of cell-free RNA, Nature (2025)](https://doi.org/10.1038/s41586-025-08834-1) describes RARE-seq. Its assay/panel-specific evidence is maintained in `targeted-cfrna-analysis`, not supplied by C8.

### C9: Profiling of repetitive RNA sequences in the blood plasma of patients with cancer
- Source: [Profiling of repetitive RNA sequences in the blood plasma of patients with cancer](https://doi.org/10.1038/s41551-023-01081-7); PMID [37652985](https://pubmed.ncbi.nlm.nih.gov/37652985/). Year: 2023. Checked: 2026-10-03.
- Evidence/unit: Cancer-plasma repeat-aware profiles; individual repeat elements aggregate to subfamilies, not new patients.
- Increment and limit: Repeat references/multi-mapping and gene/repeat representations differ; locally verified GSE136651 archive contains abundance TSVs rather than reads.
- Actual access: Full indexed abstract/bibliographic record plus bounded local archive headers/filelist; original reference allocation code not inspected.

### C10: Cell free RNA detection of pancreatic cancer in pre diagnostic high risk and symptomatic patients
- Source: [Cell free RNA detection of pancreatic cancer in pre diagnostic high risk and symptomatic patients](https://doi.org/10.1038/s41467-025-62685-y); PMID [40783559](https://pubmed.ncbi.nlm.nih.gov/40783559/). Year: 2025. Checked: 2026-10-03.
- Evidence/unit: 153 pre-EUS derivation samples and 95 independent validation samples in high-risk/symptomatic populations; technical normalization roles remain separate.
- Increment and limit: Preanalytical normalization matters; liver-related signals occurred without liver metastasis, so they do not uniquely establish tumor origin.
- Actual access: Full indexed abstract/bibliographic record only; processed/raw payload and normalization recipe not obtained by this skill update.

### C11: Modifications of microbiome-derived cell-free RNA in plasma discriminates colorectal cancer samples
- Source: [Modifications of microbiome-derived cell-free RNA in plasma discriminates colorectal cancer samples](https://doi.org/10.1038/s41587-025-02731-8); PMID [40629040](https://pubmed.ncbi.nlm.nih.gov/40629040/). Year: 2026 volume;2025-07-08 online. Checked: 2026-10-03.
- Evidence/unit: Special low-input multiple-methylation RNA measurement; subject/sample accounting not supplied by this abstract.
- Increment and limit: Modification-aware chemistry is not microbial alignment abundance; knowledge/rejection only, no microbial cancer classifier.
- Actual access: Full indexed abstract/bibliographic record only; special chemistry, raw data and classifier not reproduced. Retracted Poore 2020 excluded.

D1/D3/D8/D11 input contracts follow the supplied development specifications. Sources: cfPeak DOI 10.1186/s13059-025-03590-x; Exai DOI 10.1038/s42256-025-01148-x; GeneLLM DOI 10.1038/s41467-026-74411-3; FastNeo DOI 10.1093/bioinformatics/btaf138. This note does not certify payloads, inference or complete migrations.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

## 2026-11-10 residual-DNA QC clarification

- [Verwilt et al., When DNA gets in the way: A cautionary note for DNA contamination in extracellular RNA-seq studies, PNAS (2020)](https://pmc.ncbi.nlm.nih.gov/articles/PMC7431080/): a direct reanalysis used genomic-feature distributions, splice-junction support and strandedness to question RNA specificity in particular SILVER-seq data despite reported DNase treatment. Selected original full-text reanalysis passages were inspected; the reanalysis was not rerun here. This supports checking removal efficacy, not rejecting all low-input cfRNA or interpreting every intronic read as DNA.
- [Vorperian et al., Cell types of origin of the cell-free transcriptome, Nature Biotechnology (2022)](https://doi.org/10.1038/s41587-021-01188-9): the published methods include RNA degradation, ribosomal fraction and intron-to-exon QC. Selected original methods text was inspected; its numeric exclusion thresholds are protocol-specific, not new universal product gates. Counts alone cannot reconstruct these read-level metrics.

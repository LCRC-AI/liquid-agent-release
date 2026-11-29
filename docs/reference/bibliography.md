<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Bibliography and Paper Summaries

**Updated: 18 October 2026.** This directory brings together **104 distinct publications** cited by the current liquid-biopsy method registry, maintained Skill evidence notes, component overview and upgrade-method contracts. Each entry includes a short summary and its relevance to Liquid Agent. Research papers, reviews, protocols and reporting statements are included; cited preprint versions are explicitly marked. Software documentation, datasets, model archives and repository links are not counted as papers.

[Download the 104-record BibTeX bibliography](bibliography.bib).

A citation can support method advice, study design or an implemented subset. **It does not establish that the complete published method is executable, clinically validated or licensed for redistribution.** Consult [Capability Matrix](capability-matrix.md), [Upgrade Method Contracts](upgrade-method-contracts.md) and [Research Validation](research-validation.md) for current execution and validation boundaries.

Summaries are original paraphrases of author abstracts retrieved through PubMed/Europe PMC, publisher-deposited Crossref abstracts, or the linked publisher/preprint pages; selected full-text reporting guidance was consulted where an abstract was unavailable. They are reading aids, not claims that every full paper, supplement or dataset has been independently reproduced. Publication year follows the cited journal issue or preprint record; it can differ from the year embedded in a DOI. The count describes this explicit directory scope, not every indirect citation in historical development logs or dependency documentation.

## Overview and reporting

<a id="b001"></a>

**B001. [Liquid Biopsy Based on Cell-Free DNA and RNA](https://doi.org/10.1146/annurev-bioeng-110222-111259)**

Loy C et al. · *Annual review of biomedical engineering* · 2024.

This review surveys cfDNA and cfRNA biology, measurement technologies and applications across cancer and other liquid-biopsy settings. It supports assay routing and background explanations; it is a review rather than direct validation of the system's methods.

[DOI](https://doi.org/10.1146/annurev-bioeng-110222-111259) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38346275/)

<a id="b002"></a>

**B002. [TRIPOD+AI statement: updated guidance for reporting clinical prediction models that use regression or machine learning methods](https://doi.org/10.1136/bmj-2023-078378)**

Collins GS et al. · *BMJ (Clinical research ed.)* · 2024.

TRIPOD+AI provides a 27-item reporting checklist for studies developing or evaluating clinical prediction models using regression or machine learning. It guides transparent reporting of liquid-biopsy prediction research, including data handling, performance, fairness and limitations, rather than certifying a model's clinical readiness.

[DOI](https://doi.org/10.1136/bmj-2023-078378) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38626948/)


## cfDNA fragmentation and chromatin

<a id="b003"></a>

**B003. [Cell-free chromatin state tracing reveals disease origin and therapy responses](https://doi.org/10.1038/s41586-026-10224-0)**

Chen X et al. · *Nature* · 2026.

cf-EpiTracing profiles histone modifications in plasma cell-free chromatin and links chromatin-state patterns to tissue contributions, disease subtypes and treatment dynamics. It informs cell-free chromatin interpretation and assay-context checks; citation does not mean the complete laboratory platform or predictive models are installed.

[DOI](https://doi.org/10.1038/s41586-026-10224-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41781618/)

<a id="b004"></a>

**B004. [Cell-free DNA size deconvolution resolves nucleosomal origins and reveals tumor-associated fragmentomic alterations](https://doi.org/10.1038/s41467-026-72925-4)**

Zhou Z et al. · *Nature communications* · 2026.

The study models cfDNA size distributions as periodic Cauchy–Lorentz components and examines differences in nucleosomal fragmentation across biofluids and disease settings. It informs the bounded histogram-deconvolution route; fitted components alone are not calibrated tumour fraction or MRD results.

[DOI](https://doi.org/10.1038/s41467-026-72925-4) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/42103785/)

<a id="b005"></a>

**B005. [DeepFRAG: a method for cancer detection based on DNA fragmentomics and deep learning](https://doi.org/10.1093/bioadv/vbag024)**

Koch A et al. · *Bioinformatics advances* · 2026.

DeepFRAG combines wavelet-transformed cfDNA length profiles with deep learning and data augmentation to study cancer classification. It informs fragment-length model comparisons, with the reported late-stage cohorts and validation design limiting extrapolation to early screening.

[DOI](https://doi.org/10.1093/bioadv/vbag024) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41816008/)

<a id="b006"></a>

**B006. [A deep-learning model for quantifying circulating tumour DNA from the density distribution of DNA-fragment lengths](https://doi.org/10.1038/s41551-025-01370-3)**

Zhu G et al. · *Nature biomedical engineering* · 2025.

Fragle learns tumour-fraction estimates from cfDNA fragment-length density profiles and examines longitudinal monitoring and research risk stratification. It motivates a resource-gated length-model route, with original weights, assay compatibility and independent fraction references required for interpretation.

[DOI](https://doi.org/10.1038/s41551-025-01370-3) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40055581/)

<a id="b007"></a>

**B007. [A standardized framework for robust fragmentomic feature extraction from cell-free DNA sequencing data](https://doi.org/10.1186/s13059-025-03607-5)**

Wang H et al. · *Genome biology* · 2025.

The authors compare library kits and processing routes to show how technical choices alter cfDNA fragmentomic features, then introduce a standardized extraction framework and cfDNAPro. It informs preprocessing provenance and cross-study comparability rather than assuming that identically named features are interchangeable.

[DOI](https://doi.org/10.1186/s13059-025-03607-5) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40410787/)

<a id="b008"></a>

**B008. [cfDNAFE: Comprehensively extracting multi-omics features of cell-free DNA for noninvasive diagnosis](https://doi.org/10.1016/j.ymeth.2025.05.013)**

Cui W et al. · *Methods (San Diego, Calif.)* · 2025.

cfDNAFE extracts genetic, methylation and fragmentation feature families from aligned cfDNA WGS or WGBS data through a unified toolkit. It informs multi-feature workflow advice and input checks; extraction of a feature does not establish a validated diagnostic model.

[DOI](https://doi.org/10.1016/j.ymeth.2025.05.013) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40472984/)

<a id="b009"></a>

**B009. [Early detection of multiple cancer types using multidimensional cell-free DNA fragmentomics](https://doi.org/10.1038/s41591-025-03735-2)**

Bao H et al. · *Nature medicine* · 2025.

The study integrates genetic and multiple fragmentomic features from plasma whole-genome sequencing and reports retrospective validation plus preliminary asymptomatic-cohort results. It informs multimodal feature design and the distinction between case-control accuracy and prospective screening performance.

[DOI](https://doi.org/10.1038/s41591-025-03735-2) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40425843/)

<a id="b010"></a>

**B010. [Cancer treatment monitoring using cell-free DNA fragmentomes](https://doi.org/10.1038/s41467-024-53017-7)**

van 't Erve I et al. · *Nature communications* · 2024.

DELFI-TF uses genome-wide fragmentation patterns to estimate tumour-associated signal and tracks its association with treatment response and survival. It informs longitudinal fragmentomic interpretation, but published tumour-fraction calibration does not transfer automatically to generic length summaries.

[DOI](https://doi.org/10.1038/s41467-024-53017-7) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39433569/)

<a id="b011"></a>

**B011. [Cell type signatures in cell-free DNA fragmentation profiles reveal disease biology](https://doi.org/10.1038/s41467-024-46435-0)**

Stanley KE et al. · *Nature communications* · 2024.

The study relates cfDNA-inferred nucleosome spacing to single-cell expression references to rank cell-type-associated signals across disease settings. It motivates the system's WPS/FFT and reference-ranking subset; correlation ranks are not calibrated cell proportions or a validated primary-site classifier.

[DOI](https://doi.org/10.1038/s41467-024-46435-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38472221/)

<a id="b012"></a>

**B012. [cfDNA UniFlow: a unified preprocessing pipeline for cell-free DNA data from liquid biopsies](https://doi.org/10.1093/gigascience/giae102)**

Röner S et al. · *GigaScience* · 2024.

cfDNA UniFlow presents a Snakemake workflow for sequencing preprocessing, error filtering, quality control, GC-bias correction, copy-number analysis and regional signal summaries. It provides a reproducibility reference for cfDNA processing, with applicable steps still depending on the input assay, configuration and required resources.

[DOI](https://doi.org/10.1093/gigascience/giae102) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39704700/)

<a id="b013"></a>

**B013. [Clinical Validation of a Cell-Free DNA Fragmentome Assay for Augmentation of Lung Cancer Early Detection](https://doi.org/10.1158/2159-8290.cd-24-0519)**

Mazzone PJ et al. · *Cancer discovery* · 2024.

A prospective case-control study develops and holds out validation data for a low-coverage cfDNA fragmentome test intended to complement lung-cancer CT screening. It informs patient-level separation and intended-use review, while modelled population benefit is not a randomized mortality result.

[DOI](https://doi.org/10.1158/2159-8290.cd-24-0519) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38829053/)

<a id="b014"></a>

**B014. [Development of a deep learning model for cancer diagnosis by inspecting cell-free DNA end-motifs](https://doi.org/10.1038/s41698-024-00635-5)**

Shen H et al. · *NPJ precision oncology* · 2024.

EMIT learns representations from rankings of cfDNA end motifs and evaluates cancer discrimination across sequencing datasets. It informs end-motif method advice, while the learned representation and preprocessing contract are separate from simply reporting motif frequencies.

[DOI](https://doi.org/10.1038/s41698-024-00635-5) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39068267/)

<a id="b015"></a>

**B015. [A framework for clinical cancer subtyping from nucleosome profiling of cell-free DNA](https://doi.org/10.1038/s41467-022-35076-w)**

Doebley AL et al. · *Nature communications* · 2022.

Griffin profiles nucleosome protection and accessibility from cfDNA with fragment-length-aware GC correction and evaluated oestrogen-receptor subtyping in metastatic breast cancer. It informs chromatin-based cfDNA analysis, while the reported subtype performance was evaluated in defined cohorts with detectable tumour fractions.

[DOI](https://doi.org/10.1038/s41467-022-35076-w) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/36463275/)

<a id="b016"></a>

**B016. [Inferring gene expression from cell-free DNA fragmentation profiles](https://doi.org/10.1038/s41587-022-01222-4)**

Esfahani MS et al. · *Nature biotechnology* · 2022.

EPIC-seq uses promoter-fragmentation entropy to infer gene-expression-associated signals and examines cancer subtypes and treatment response. It informs promoter-level fragmentomic interpretation, while inferred expression is distinct from directly measured RNA abundance.

[DOI](https://doi.org/10.1038/s41587-022-01222-4) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/35361996/)

<a id="b017"></a>

**B017. [LIQUORICE: detection of epigenetic signatures in liquid biopsies based on whole-genome sequencing data](https://doi.org/10.1093/bioadv/vbac017)**

Peneder P et al. · *Bioinformatics advances* · 2022.

LIQUORICE estimates bias-corrected cfDNA coverage signatures around predefined genomic regions to study chromatin accessibility and cell-of-origin patterns. It informs regional coverage advice, with the chosen region sets and reference assumptions determining what can be interpreted.

[DOI](https://doi.org/10.1093/bioadv/vbac017) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/36699368/)

<a id="b018"></a>

**B018. [cfDNApipe: a comprehensive quality control and analysis pipeline for cell-free DNA high-throughput sequencing data](https://doi.org/10.1093/bioinformatics/btab413)**

Zhang W et al. · *Bioinformatics (Oxford, England)* · 2021.

cfDNApipe integrates preprocessing, QC and statistical analyses for cfDNA WGS and WGBS, including copy number, methylation and fragment lengths. It informs external workflow selection and reproducibility, with required tools and assay-specific references checked separately.

[DOI](https://doi.org/10.1093/bioinformatics/btab413) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/34042972/)

<a id="b019"></a>

**B019. [Genome-wide cell-free DNA fragmentation in patients with cancer](https://doi.org/10.1038/s41586-019-1272-6)**

Cristiano S et al. · *Nature* · 2019.

DELFI demonstrates that genome-wide cfDNA fragmentation patterns differ between cancer and control groups and can complement mutation-based features. It provides the rationale for fragmentomic summaries and research comparisons, not a diagnostic claim for every locally computed fragment statistic.

[DOI](https://doi.org/10.1038/s41586-019-1272-6) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/31142840/)


## Copy number and tumour-informed monitoring

<a id="b020"></a>

**B020. [BayesCNV: A Bayesian Hierarchical Model for Sensitive and Specific Copy Number Estimation in Cell Free DNA](https://doi.org/10.3390/diagnostics16020280)**

Talbot A et al. · *Diagnostics (Basel, Switzerland)* · 2026.

BayesCNV models targeted-panel read depths against a copy-neutral reference and reports gene-level copy-ratio uncertainty and sample-quality evidence. It informs panel-specific copy-number advice, while reference-material benchmarks do not establish performance across arbitrary assays or patient populations.

[DOI](https://doi.org/10.3390/diagnostics16020280) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41594256/)

<a id="b021"></a>

**B021. [ctDNA monitoring using tumor-informed copy number analysis](https://doi.org/10.1038/s44321-026-00399-4)**

Zhou Z et al. · *EMBO molecular medicine* · 2026.

informCNA uses a tumour or high-signal baseline copy-number profile to improve detection of related signals in subsequent plasma samples. It motivates patient-matched CNA research; the system provides independent normalization and similarity summaries whose interpretation depends on the declared baseline, assay and reference.

[DOI](https://doi.org/10.1038/s44321-026-00399-4) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41857451/)

<a id="b022"></a>

**B022. [WisecondorX: improved copy number detection for routine shallow whole-genome sequencing](https://doi.org/10.1093/nar/gky1263)**

Raman L et al. · *Nucleic acids research* · 2019.

WisecondorX extends within-sample normalisation for copy-number analysis of shallow whole-genome sequencing beyond the original prenatal-testing focus. It informs low-coverage copy-number processing, while tumour detection or other clinical conclusions require evaluation in the intended sample and disease setting.

[DOI](https://doi.org/10.1093/nar/gky1263) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/30566647/)

<a id="b023"></a>

**B023. [Scalable whole-exome sequencing of cell-free DNA reveals high concordance with metastatic tumors](https://doi.org/10.1038/s41467-017-00965-y)**

Adalsteinsson VA et al. · *Nature communications* · 2017.

This study introduced ichorCNA to estimate cfDNA tumour content from shallow whole-genome sequencing and assessed cfDNA–tumour exome concordance in metastatic prostate and breast cancers. It informs tumour-fraction quality assessment and sample selection, with exome concordance evaluated in a selected subset having substantial tumour content.

[DOI](https://doi.org/10.1038/s41467-017-00965-y) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/29109393/)

<a id="b024"></a>

**B024. [CNVkit: Genome-Wide Copy Number Detection and Visualization from Targeted DNA Sequencing](https://doi.org/10.1371/journal.pcbi.1004873)**

Talevich E et al. · *PLoS computational biology* · 2016.

CNVkit combines on-target and off-target sequencing reads with reference normalisation and bias correction to infer and visualise genome-wide copy number. It informs targeted-sequencing copy-number analysis, with achievable resolution and reliability depending on capture design, reference quality and sample composition.

[DOI](https://doi.org/10.1371/journal.pcbi.1004873) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/27100738/)

<a id="b025"></a>

**B025. [FACETS: allele-specific copy number and clonal heterogeneity analysis tool for high-throughput DNA sequencing](https://doi.org/10.1093/nar/gkw520)**

Shen R et al. · *Nucleic acids research* · 2016.

FACETS jointly analyses total and allele-specific sequencing counts to estimate copy number, loss of heterozygosity, purity, ploidy and clonal heterogeneity. It informs allele-aware copy-number interpretation, while its demonstrations in tumour sequencing do not by themselves establish equivalent performance in low-fraction plasma samples.

[DOI](https://doi.org/10.1093/nar/gkw520) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/27270079/)

<a id="b026"></a>

**B026. [CopywriteR: DNA copy number detection from off-target sequence data](https://doi.org/10.1186/s13059-015-0617-1)**

Kuilman T et al. · *Genome biology* · 2015.

CopywriteR infers DNA copy-number information from off-target sequencing reads to reduce problems caused by uneven target capture. It informs copy-number method selection when suitable off-target data exist, while applicability and resolution depend on library design and coverage.

[DOI](https://doi.org/10.1186/s13059-015-0617-1) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/25887352/)

<a id="b027"></a>

**B027. [DNA copy number analysis of fresh and formalin-fixed specimens by shallow whole-genome sequencing with identification and exclusion of problematic regions in the genome assembly](https://doi.org/10.1101/gr.175141.114)**

Scheinin I et al. · *Genome research* · 2014.

QDNAseq combines mappability and GC correction with exclusion of problematic genomic regions for copy-number analysis from shallow whole-genome sequencing. It informs read-depth preprocessing and artefact control, while the paper's extensive tissue-sample evaluation is not direct validation for every cfDNA assay.

[DOI](https://doi.org/10.1101/gr.175141.114) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/25236618/)

<a id="b028"></a>

**B028. [Control-FREEC: a tool for assessing copy number and allelic content using next-generation sequencing data](https://doi.org/10.1093/bioinformatics/btr670)**

Boeva V et al. · *Bioinformatics (Oxford, England)* · 2012.

Control-FREEC normalises and segments sequencing read depth and B-allele frequencies to estimate copy number and allelic changes, using matched normals when available to distinguish somatic events. It informs copy-number and loss-of-heterozygosity analysis, while performance remains dependent on coverage, sample mixture and reference inputs.

[DOI](https://doi.org/10.1093/bioinformatics/btr670) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/22155870/)


## Methylation and deconvolution

<a id="b029"></a>

**B029. [A pan-cancer compendium of 1,294 plasma cell-free DNA methylomes and fragmentomes enabling multicancer detection](https://doi.org/10.1038/s43018-026-01116-3)**

Zeng Y et al. · *Nature cancer* · 2026.

The authors harmonize plasma cfMeDIP-seq studies and combine methylation and fragmentation features to examine multicancer detection across cohorts. The work informs cross-cohort confounder checks and multimodal study design, rather than supplying an automatically transferable classifier.

[DOI](https://doi.org/10.1038/s43018-026-01116-3) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41714824/)

<a id="b030"></a>

**B030. [M-PACT leverages cell-free DNA methylomes to achieve robust classification of pediatric brain tumors](https://doi.org/10.1038/s43018-026-01115-4)**

Smith KS et al. · *Nature cancer* · 2026.

M-PACT studies low-input cerebrospinal-fluid cfDNA methylomes for paediatric CNS tumour classification, with separate benchmark and validation cohorts. It informs fluid- and population-specific method selection; these results cannot be treated as validation for adult plasma classifiers.

[DOI](https://doi.org/10.1038/s43018-026-01115-4) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41703322/)

<a id="b031"></a>

**B031. [cfDecon: Accurate and Interpretable methylation-based cell type deconvolution for cell-free DNA](https://doi.org/10.1101/2025.02.11.637663)**

Wang Y et al. · *bioRxiv / medRxiv* · 2025. **Cited version: preprint.**

This preprint proposes read-level cfDNA methylation deconvolution with a multichannel autoencoder and iterative refinement, including simulated and clinical-dataset evaluations. It informs research-method advice and leakage checks; the cited preprint is not equivalent to an installed or clinically validated workflow.

[DOI](https://doi.org/10.1101/2025.02.11.637663)

<a id="b032"></a>

**B032. [cfMethylPre: deep transfer learning enhances cancer detection based on circulating cell-free DNA methylation profiling](https://doi.org/10.1093/bib/bbaf303)**

Zhang X et al. · *Briefings in bioinformatics* · 2025.

cfMethylPre combines sequence-informed pretrained representations with methylation data and fine-tunes a transfer-learning model for cfDNA cancer research. It informs advanced method advice while requiring explicit training/test separation and matching input representations.

[DOI](https://doi.org/10.1093/bib/bbaf303) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40581983/)

<a id="b033"></a>

**B033. [cfTools: an R/Bioconductor package for deconvolving cell-free DNA via methylation analysis](https://doi.org/10.1093/bioadv/vbaf108)**

Hu R et al. · *Bioinformatics advances* · 2025.

cfTools provides R/Bioconductor preparation and deconvolution functions to infer tissue contributions from preprocessed cfDNA methylation data. It informs external methylation-method advice, with reference atlas and assay compatibility still requiring independent checks.

[DOI](https://doi.org/10.1093/bioadv/vbaf108) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40454229/)

<a id="b034"></a>

**B034. [Methyl-CODEC enables simultaneous methylation and duplex sequencing](https://doi.org/10.1093/nar/gkaf482)**

Liu R et al. · *Nucleic acids research* · 2025.

Methyl-CODEC uses a specialized strand-linking and conversion strategy to measure DNA methylation while retaining duplex-level sequence information. It informs multimodal assay interpretation, while its laboratory preparation and strand information cannot be recreated from generic methylation or variant tables.

[DOI](https://doi.org/10.1093/nar/gkaf482) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40464685/)

<a id="b035"></a>

**B035. [MethylBERT enables read-level DNA methylation pattern identification and tumour deconvolution using a Transformer-based model](https://doi.org/10.1038/s41467-025-55920-z)**

Jeong Y et al. · *Nature communications* · 2025.

MethylBERT combines local sequence and read-level methylation patterns in a Transformer to study tumour-read classification and deconvolution. It informs read-level method selection, while averaged CpG arrays do not contain the same evidence as sequencing reads.

[DOI](https://doi.org/10.1038/s41467-025-55920-z) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39824848/)

<a id="b036"></a>

**B036. [Multimodal cell-free DNA whole-genome TAPS is sensitive and reveals specific cancer signals](https://doi.org/10.1038/s41467-024-55428-y)**

Vavoulis DV et al. · *Nature communications* · 2025.

Whole-genome TAPS combines relatively gentle methylation conversion with genomic and fragment-related signals for tumour-naive ctDNA analysis. It informs joint genomic–epigenomic interpretation, with performance and depth requirements tied to the studied assay and cohorts.

[DOI](https://doi.org/10.1038/s41467-024-55428-y) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39779727/)

<a id="b037"></a>

**B037. [CelFiE-ISH: a probabilistic model for multi-cell type deconvolution from single-molecule DNA methylation haplotypes](https://doi.org/10.1186/s13059-024-03275-x)**

Unterman I et al. · *Genome biology* · 2024.

CelFiE-ISH incorporates methylation haplotypes within individual sequencing reads into probabilistic cell-type deconvolution and examines marker selection. It informs haplotype-aware method selection, which requires within-read methylation information absent from ordinary site-averaged tables.

[DOI](https://doi.org/10.1186/s13059-024-03275-x) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38858759/)

<a id="b038"></a>

**B038. [CpGPT: a Foundation Model for DNA Methylation](https://doi.org/10.1101/2024.10.24.619766)**

de Lima Camillo LP et al. · *bioRxiv / medRxiv* · 2024. **Cited version: preprint.**

The cited CpGPT preprint learns methylation representations from a large collection of datasets and investigates imputation, cross-platform reconstruction and ageing-related tasks. It informs foundation-model research advice, not evidence that an ageing model is a validated liquid-biopsy cancer test.

[DOI](https://doi.org/10.1101/2024.10.24.619766)

<a id="b039"></a>

**B039. [FinaleMe: Predicting DNA methylation by the fragmentation patterns of plasma cell-free DNA](https://doi.org/10.1038/s41467-024-47196-6)**

Liu Y et al. · *Nature communications* · 2024.

FinaleMe uses a non-homogeneous hidden Markov model to infer cfDNA methylation and tissue origins from plasma whole-genome sequencing, assessed against paired bisulfite-sequencing data. It motivates fragment-based epigenetic inference, while inferred methylation remains model-dependent and is not a direct methylation measurement.

[DOI](https://doi.org/10.1038/s41467-024-47196-6) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38555308/)

<a id="b040"></a>

**B040. [MethylGPT: a foundation model for the DNA methylome](https://doi.org/10.1101/2024.10.30.621013)**

Ying K et al. · *bioRxiv / medRxiv* · 2024. **Cited version: preprint.**

The cited MethylGPT preprint trains a Transformer on human methylation profiles and studies reconstruction, missing-data robustness and age or disease prediction. It informs methylome-model advice, with training provenance, input CpGs and external validation remaining essential for any proposed cfDNA application.

[DOI](https://doi.org/10.1101/2024.10.30.621013)

<a id="b041"></a>

**B041. [Systematic evaluation of methylation-based cell type deconvolution methods for plasma cell-free DNA](https://doi.org/10.1186/s13059-024-03456-8)**

Sun T et al. · *Genome biology* · 2024.

This benchmark compares methylation-based deconvolution methods under differing marker sets, sequencing depths and reference-atlas completeness. It informs reference and coverage diagnostics; missing cell types or markers can invalidate an otherwise plausible composition estimate.

[DOI](https://doi.org/10.1186/s13059-024-03456-8) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39702273/)

<a id="b042"></a>

**B042. [MEDIPIPE: an automated and comprehensive pipeline for cfMeDIP-seq data quality control and analysis](https://doi.org/10.1093/bioinformatics/btad423)**

Zeng Y et al. · *Bioinformatics (Oxford, England)* · 2023.

MEDIPIPE provides an automated cfMeDIP-seq workflow covering quality control, methylation quantification and sample aggregation using reproducible workflow environments. It informs assay-specific methylation processing, with enrichment-based quantification requiring appropriate experimental design rather than being interchangeable with bisulfite methylation measurements.

[DOI](https://doi.org/10.1093/bioinformatics/btad423) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37402621/)

<a id="b043"></a>

**B043. [MetDecode: methylation-based deconvolution of cell-free DNA for non-invasive multi-cancer typing](https://doi.org/10.1101/2023.12.29.23300371)**

Sudhakaran D et al. · *bioRxiv / medRxiv* · 2023. **Cited version: preprint.**

The cited MetDecode preprint builds cancer and blood-cell methylation references for cfDNA mixture decomposition and tissue-of-origin research. It informs methylation-method advice, with model availability, reference completeness and prospective validation kept separate from the publication link.

[DOI](https://doi.org/10.1101/2023.12.29.23300371)

<a id="b044"></a>

**B044. [cfNOMe - A single assay for comprehensive epigenetic analyses of cell-free DNA](https://doi.org/10.1186/s13073-020-00750-5)**

Erger F et al. · *Genome medicine* · 2020.

cfNOMe combines non-disruptive enzymatic cytosine conversion with computational analysis to measure cfDNA methylation and nucleosome occupancy in one assay. It informs joint epigenetic and fragmentation study design, but requires compatible experimental data and cannot reconstruct both measurements from an arbitrary cfDNA file.

[DOI](https://doi.org/10.1186/s13073-020-00750-5) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32580754/)

<a id="b045"></a>

**B045. [Preparation of cfMeDIP-seq libraries for methylome profiling of plasma cell-free DNA](https://doi.org/10.1038/s41596-019-0202-2)**

Shen SY et al. · *Nature protocols* · 2019.

This protocol details low-input plasma cfMeDIP-seq library preparation using filler DNA and methylated-DNA enrichment without bisulfite conversion. It informs the experimental provenance and requirements of cfMeDIP-seq data, rather than making the enrichment signal equivalent to base-resolution methylation measurements.

[DOI](https://doi.org/10.1038/s41596-019-0202-2) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/31471598/)

<a id="b046"></a>

**B046. [Comprehensive human cell-type methylation atlas reveals origins of circulating cell-free DNA in health and disease](https://doi.org/10.1038/s41467-018-07466-6)**

Moss J et al. · *Nature communications* · 2018.

A reference methylation atlas of human tissues and cell types enabled deconvolution of cfDNA origins, assessed using simulations, DNA mixtures and disease samples. It informs tissue-contribution estimation, while results depend on the reference atlas and should not be equated with a direct cancer diagnosis.

[DOI](https://doi.org/10.1038/s41467-018-07466-6) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/30498206/)

<a id="b047"></a>

**B047. [Sensitive tumour detection and classification using plasma cell-free DNA methylomes](https://doi.org/10.1038/s41586-018-0703-0)**

Shen SY et al. · *Nature* · 2018.

This study developed low-input cfDNA methylome profiling by immunoprecipitation and evaluated cancer detection and classification across plasma samples from several tumour types. It establishes a research basis for cfMeDIP-seq biomarkers, while performance in selected samples does not establish population-screening benefit.

[DOI](https://doi.org/10.1038/s41586-018-0703-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/30429608/)

<a id="b048"></a>

**B048. [QSEA-modelling of genome-wide DNA methylation from sequencing enrichment experiments](https://doi.org/10.1093/nar/gkw1193)**

Lienhard M et al. · *Nucleic acids research* · 2017.

QSEA models methylated-DNA enrichment counts with a Bayesian framework to estimate methylation levels, using calibration strategies and comparisons with bisulfite data. It informs MeDIP-seq quantification, while absolute methylation estimates depend on calibration data or assumptions and are not direct per-base measurements.

[DOI](https://doi.org/10.1093/nar/gkw1193) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/27913729/)

<a id="b049"></a>

**B049. [Bismark: a flexible aligner and methylation caller for Bisulfite-Seq applications](https://doi.org/10.1093/bioinformatics/btr167)**

Krueger F et al. · *Bioinformatics (Oxford, England)* · 2011.

Bismark integrates bisulfite-read mapping and methylation calling, distinguishing cytosine methylation in CpG, CHG and CHH contexts. It informs bisulfite-sequencing preprocessing for methylation research and requires compatible converted sequencing data rather than ordinary unconverted cfDNA reads.

[DOI](https://doi.org/10.1093/bioinformatics/btr167) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/21493656/)


## cfRNA and sequence representations

<a id="b050"></a>

**B050. [Decoding cancer circulating transcriptomic signatures with language models](https://doi.org/10.1038/s41467-026-74411-3)**

Deng S et al. · *Nature communications* · 2026.

GeneLLM encodes human-mapped cfRNA read sequences and aggregates learned representations rather than relying only on annotated gene counts. It motivates the source-specific read-representation route, which requires matching preprocessing and original resources rather than substitution of an arbitrary count matrix.

[DOI](https://doi.org/10.1038/s41467-026-74411-3) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/42425994/)

<a id="b051"></a>

**B051. [Modifications of microbiome-derived cell-free RNA in plasma discriminates colorectal cancer samples](https://doi.org/10.1038/s41587-025-02731-8)**

Ju CW et al. · *Nature biotechnology* · 2026.

Low-input modification-aware sequencing captures human and microbiome-derived circulating RNAs, including small and transfer RNAs, and explores colorectal-cancer-associated patterns. It informs RNA-species and library-chemistry checks; ordinary expression counts do not reconstruct RNA modification measurements.

[DOI](https://doi.org/10.1038/s41587-025-02731-8) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40629040/)

<a id="b052"></a>

**B052. [A multimodal cell-free RNA language model for liquid biopsy applications](https://doi.org/10.1038/s42256-025-01148-x)**

Karimzadeh Mehran et al. · *Nature Machine Intelligence* · 2025.

Exai-1 combines sequence-informed RNA embeddings with cfRNA abundance in a generative representation model, studying technical variation and transfer across settings. It motivates the original-resource smRNA representation route; arbitrary gene matrices, generated profiles and disease accuracy remain distinct claims.

[DOI](https://doi.org/10.1038/s42256-025-01148-x)

<a id="b053"></a>

**B053. [An ultrasensitive method for detection of cell-free RNA](https://doi.org/10.1038/s41586-025-08834-1)**

Nesselbush MC et al. · *Nature* · 2025.

RARE-seq combines random priming and affinity capture to enrich circulating transcripts and investigates tumour-related RNA detection while addressing platelet contamination. It informs targeted cfRNA design and contamination checks, without implying that its assay enrichment is available from existing bulk counts.

[DOI](https://doi.org/10.1038/s41586-025-08834-1) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40240612/)

<a id="b054"></a>

**B054. [Cell free RNA detection of pancreatic cancer in pre diagnostic high risk and symptomatic patients](https://doi.org/10.1038/s41467-025-62685-y)**

Moore TW et al. · *Nature communications* · 2025.

The study develops preanalytical normalization and a plasma cfRNA biomarker panel for pancreatic cancer in high-risk or symptomatic individuals, with a separate validation cohort. It informs handling-aware RNA analysis and appropriate cohort selection, without establishing general-population screening performance.

[DOI](https://doi.org/10.1038/s41467-025-62685-y) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40783559/)

<a id="b055"></a>

**B055. [Detecting known neoepitopes, gene fusions, transposable elements, and circular RNAs in cell-free RNA](https://doi.org/10.1093/bioinformatics/btaf138)**

Mahajan M et al. · *Bioinformatics (Oxford, England)* · 2025.

FastNeo searches cfRNA for declared neoepitopes and other known sequence targets, with cancer-versus-control evaluations. It motivates bounded target-sequence evidence extraction; detecting a matching sequence does not by itself establish antigen presentation or therapeutic effectiveness.

[DOI](https://doi.org/10.1093/bioinformatics/btaf138) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40315130/)

<a id="b056"></a>

**B056. [Peak analysis of cell-free RNA finds recurrently protected narrow regions with clinical potential](https://doi.org/10.1186/s13059-025-03590-x)**

Bao P et al. · *Genome biology* · 2025.

cfPeak identifies protected narrow cfRNA regions using fragment-position evidence and examines their biological associations and cancer-discrimination potential. It informs the system's scoped peak-analysis route; a gene matrix or the independent core alone cannot reproduce the complete upstream pipeline.

[DOI](https://doi.org/10.1186/s13059-025-03590-x) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40340952/)

<a id="b057"></a>

**B057. [Urine Cell-Free RNA vs Plasma Cell-Free RNA for Monitoring of Kidney Injury and Immune Complications](https://doi.org/10.1093/clinchem/hvaf082)**

Mzava O et al. · *Clinical chemistry* · 2025.

Matched urine and plasma cfRNA profiles show different cellular origins and different sensitivity to renal and systemic complications. This supports preserving biofluid identity and avoiding transfer of plasma signatures or thresholds to urine without separate validation.

[DOI](https://doi.org/10.1093/clinchem/hvaf082) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40796157/)

<a id="b058"></a>

**B058. [Terminal modifications independent cell-free RNA sequencing enables sensitive early cancer detection and classification](https://doi.org/10.1038/s41467-023-44461-y)**

Wang J et al. · *Nature communications* · 2024.

A library strategy insensitive to certain RNA terminal modifications broadens the cfRNA species recovered from small plasma volumes and evaluates cancer-associated expression. It informs library-aware RNA interpretation, because apparent expression differences can reflect which RNA ends the assay captures.

[DOI](https://doi.org/10.1038/s41467-023-44461-y) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38168054/)

<a id="b059"></a>

**B059. [Profiling of repetitive RNA sequences in the blood plasma of patients with cancer](https://doi.org/10.1038/s41551-023-01081-7)**

Reggiardo RE et al. · *Nature biomedical engineering* · 2023.

The study profiles repeat-derived circulating RNAs and finds cancer-associated patterns beyond conventionally annotated genes. It informs repeat-aware cfRNA feature selection, while ordinary gene-count tables cannot establish repeat-family or individual repeat-element abundance.

[DOI](https://doi.org/10.1038/s41551-023-01081-7) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37652985/)

<a id="b060"></a>

**B060. [A comprehensive characterization of the cell-free transcriptome reveals tissue- and subtype-specific biomarkers for cancer detection](https://doi.org/10.1038/s41467-021-22444-1)**

Larson MH et al. · *Nature communications* · 2021.

A transcriptome-wide study of plasma cfRNA from breast cancer, lung cancer and non-cancer participants identified low-background genes with tissue- and cancer-associated expression. It informs cfRNA feature discovery and tissue-origin research, while observations in these cohorts require independent evaluation before broader diagnostic use.

[DOI](https://doi.org/10.1038/s41467-021-22444-1) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/33883548/)

<a id="b061"></a>

**B061. [featureCounts: an efficient general purpose program for assigning sequence reads to genomic features](https://doi.org/10.1093/bioinformatics/btt656)**

Liao Y et al. · *Bioinformatics (Oxford, England)* · 2014.

featureCounts efficiently assigns aligned reads to declared genomic features using annotation-aware summarization for RNA and DNA sequencing. It informs count-generation guidance; assigning reads to genes is distinct from normalization, differential testing or assay-specific biomarker validation.

[DOI](https://doi.org/10.1093/bioinformatics/btt656) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/24227677/)


## Platelets, circulating cells and extracellular vesicles

<a id="b062"></a>

**B062. [EVmiRNA2.0: an updated database for miRNA expression in comprehensive human extracellular vesicles](https://doi.org/10.1093/nar/gkaf1054)**

Xie GY et al. · *Nucleic acids research* · 2026.

EVmiRNA2.0 curates human extracellular-vesicle small-RNA datasets and supports expression comparisons and source-specific exploration. It provides a reference resource for EV-miRNA questions, not evidence that different preparation protocols or sample sources are directly comparable.

[DOI](https://doi.org/10.1093/nar/gkaf1054) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41157914/)

<a id="b063"></a>

**B063. [SWIFT-seq enables comprehensive single-cell transcriptomic profiling of circulating tumor cells in multiple myeloma and its precursors](https://doi.org/10.1038/s43018-025-01006-0)**

Lightbody ED et al. · *Nature cancer* · 2025.

SWIFT-seq profiles rare circulating tumour cells together with paired bone-marrow cells to study myeloma expression, receptor sequences and clonal dynamics. It informs CTC-specific intake and longitudinal interpretation; isolated-cell measurements must remain distinct from cell-free plasma RNA.

[DOI](https://doi.org/10.1038/s43018-025-01006-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40781193/)

<a id="b064"></a>

**B064. [Minimal information for studies of extracellular vesicles (MISEV2023): From basic to advanced approaches](https://doi.org/10.1002/jev2.12404)**

Welsh JA et al. · *Journal of extracellular vesicles* · 2024.

MISEV2023 updates consensus recommendations for extracellular-vesicle terminology, separation, characterization and functional studies across specimen sources. It guides EV interpretation and reporting while requiring evidence for vesicle identity rather than assuming every extracellular particle is an exosome.

[DOI](https://doi.org/10.1002/jev2.12404) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38326288/)

<a id="b065"></a>

**B065. [MIBlood-EV: Minimal information to enhance the quality and reproducibility of blood extracellular vesicle research](https://doi.org/10.1002/jev2.12385)**

Lucien F et al. · *Journal of extracellular vesicles* · 2023.

MIBlood-EV proposes standardized reporting of blood collection, plasma or serum preparation and specimen-quality checks to improve EV research reproducibility. It informs preanalytical intake and confounder review without prescribing that every laboratory replace its existing preparation protocol.

[DOI](https://doi.org/10.1002/jev2.12385) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38063210/)

<a id="b066"></a>

**B066. [sRNAbench and sRNAtoolbox 2022 update: accurate miRNA and sncRNA profiling for model and non-model organisms](https://doi.org/10.1093/nar/gkac363)**

Aparicio-Puerta E et al. · *Nucleic acids research* · 2022.

The 2022 sRNAbench and sRNAtoolbox update expands small-RNA annotation, profiling, differential-analysis support and investigation of unassigned reads against microbial references. It informs small-RNA processing and contamination assessment, while an unassigned or microbial-mapping read alone is not evidence of a disease-specific biomarker.

[DOI](https://doi.org/10.1093/nar/gkac363) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/35556129/)

<a id="b067"></a>

**B067. [Extracellular Vesicle and Particle Biomarkers Define Multiple Human Cancers](https://doi.org/10.1016/j.cell.2020.07.009)**

Hoshino A et al. · *Cell* · 2020.

Proteomic profiling of extracellular vesicles and particles identifies candidate cancer-associated cargo and tissue-related patterns in plasma and other material. It informs EV biomarker guidance while preserving the distinction among plasma vesicles, tissue explants and unseparated plasma proteins.

[DOI](https://doi.org/10.1016/j.cell.2020.07.009) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32795414/)

<a id="b068"></a>

**B068. [Swarm Intelligence-Enhanced Detection of Non-Small-Cell Lung Cancer Using Tumor-Educated Platelets](https://doi.org/10.1016/j.ccell.2017.07.004)**

Best MG et al. · *Cancer cell* · 2017.

This study used particle-swarm optimisation to select platelet RNA panels and evaluated non-small-cell lung cancer detection in early- and late-stage validation cohorts. It supports research on tumour-educated platelet signatures, with reported performance applying to the studied cohorts rather than proving population-screening effectiveness.

[DOI](https://doi.org/10.1016/j.ccell.2017.07.004) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/28810146/)

<a id="b069"></a>

**B069. [RNA-Seq of Tumor-Educated Platelets Enables Blood-Based Pan-Cancer, Multiclass, and Molecular Pathway Cancer Diagnostics](https://doi.org/10.1016/j.ccell.2015.09.018)**

Best MG et al. · *Cancer cell* · 2015.

This study profiled platelet RNA from cancer patients and healthy participants to investigate cancer detection, tumour-type classification and molecular associations. It establishes a research rationale for tumour-educated platelet RNA analysis, while cohort classification results do not establish general screening or treatment-selection validity.

[DOI](https://doi.org/10.1016/j.ccell.2015.09.018) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/26525104/)

<a id="b070"></a>

**B070. [Blood cell origin of circulating microRNAs: a cautionary note for cancer biomarker studies](https://doi.org/10.1158/1940-6207.capr-11-0370)**

Pritchard CC et al. · *Cancer prevention research (Philadelphia, Pa.)* · 2012.

This study showed that many reported circulating miRNA cancer biomarkers are abundant in blood cells and that blood counts and haemolysis can substantially change plasma miRNA levels. It supports checking blood-cell composition and haemolysis before interpreting miRNA differences as tumour-specific signals.

[DOI](https://doi.org/10.1158/1940-6207.capr-11-0370) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/22158052/)


## ctDNA variants and residual-disease assay design

<a id="b071"></a>

**B071. [MobiCT: a UMI-based circulating tumor DNA analysis pipeline](https://doi.org/10.1093/nargab/lqaf212)**

Cabello-Aguilar S et al. · *NAR genomics and bioinformatics* · 2026.

MobiCT integrates UMI processing, alignment and variant calling in a reproducible workflow for low-frequency plasma variants. It informs external UMI workflow advice and provenance checks, rather than replacing missing UMI annotations in already summarized variant tables.

[DOI](https://doi.org/10.1093/nargab/lqaf212) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41503160/)

<a id="b072"></a>

**B072. [Tracking clonal evolution during treatment in ovarian cancer using cell-free DNA](https://doi.org/10.1038/s41586-025-09580-0)**

Williams MJ et al. · *Nature* · 2025.

CloneSeq-SV combines tumour single-cell genome references with serial plasma measurements of clone-specific structural variants to reconstruct treatment-associated clonal dynamics. It informs longitudinal clone evidence requirements; arbitrary plasma VAF changes alone do not identify a valid tumour phylogeny.

[DOI](https://doi.org/10.1038/s41586-025-09580-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41034582/)

<a id="b073"></a>

**B073. [Ultrasensitive Detection and Monitoring of Circulating Tumor DNA Using Structural Variants in Early-Stage Breast Cancer](https://doi.org/10.1158/1078-0432.ccr-24-3472)**

Elliott MJ et al. · *Clinical cancer research : an official journal of the American Association for Cancer Research* · 2025.

The authors retrospectively evaluate tumour-informed structural-variant breakpoints for serial ctDNA detection in early-stage breast cancer. It informs SV-specific assay and longitudinal interpretation, while prospective treatment-benefit trials remain separate from analytical and prognostic evidence.

[DOI](https://doi.org/10.1158/1078-0432.ccr-24-3472) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39785866/)

<a id="b074"></a>

**B074. [Benchmarking UMI-aware and standard variant callers for low frequency ctDNA variant detection](https://doi.org/10.1186/s12864-024-10737-w)**

Maruzani R et al. · *BMC genomics* · 2024.

A benchmark compared four conventional and two UMI-aware callers for low-frequency ctDNA variants, showing different sensitivity and specificity trade-offs in spike-in and ctDNA datasets. It informs caller selection and error assessment, while synthetic UMI experiments do not replace validation with the intended assay and genuine molecular barcodes.

[DOI](https://doi.org/10.1186/s12864-024-10737-w) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39227777/)

<a id="b075"></a>

**B075. [Ultrasensitive plasma-based monitoring of tumor burden using machine-learning-guided signal enrichment](https://doi.org/10.1038/s41591-024-03040-4)**

Widman AJ et al. · *Nature medicine* · 2024.

MRD-EDGE combines learned signal enrichment with genome-wide mutation and copy-number information to improve low-signal tumour-burden monitoring. It informs error-background and multimodal MRD design; a generic variant table does not contain the trained enrichment model or original read evidence.

[DOI](https://doi.org/10.1038/s41591-024-03040-4) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38877116/)

<a id="b076"></a>

**B076. [DREAMS: deep read-level error model for sequencing data applied to low-frequency variant calling and circulating tumor DNA detection](https://doi.org/10.1186/s13059-023-02920-1)**

Christensen MH et al. · *Genome biology* · 2023.

DREAMS learns read-position-specific sequencing-error probabilities and uses them in statistical variant and cancer-signal models. It informs the registered background-error and SNV research route, which requires matched assay references and separated training and validation inputs.

[DOI](https://doi.org/10.1186/s13059-023-02920-1) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37121998/)

<a id="b077"></a>

**B077. [Massively parallel enrichment of low-frequency alleles enables duplex sequencing at low depth](https://doi.org/10.1038/s41551-022-00855-9)**

Gydush G et al. · *Nature biomedical engineering* · 2022.

MAESTRO combines mutation enrichment with duplex sequencing to track thousands of low-frequency variants using fewer reads per locus, including an application to breast cancer residual-disease monitoring. It informs mutation-tracking assay design, but requires the specified enrichment chemistry and does not make equivalent performance available from ordinary sequencing data.

[DOI](https://doi.org/10.1038/s41551-022-00855-9) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/35301450/)

<a id="b078"></a>

**B078. [Enhanced detection of minimal residual disease by targeted sequencing of phased variants in circulating tumor DNA](https://doi.org/10.1038/s41587-021-00981-w)**

Kurtz DM et al. · *Nature biotechnology* · 2021.

PhasED-seq exploits multiple phased mutations on the same DNA fragment to improve detection of very low-level ctDNA, with participant studies centred on B-cell lymphomas and additional solid-tumour examples. It informs sensitive residual-disease assay design, but its reported detection limits depend on suitable phased variants, input molecules and the assay used.

[DOI](https://doi.org/10.1038/s41587-021-00981-w) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/34294911/)

<a id="b079"></a>

**B079. [ctDNA monitoring using patient-specific sequencing and integration of variant reads](https://doi.org/10.1126/scitranslmed.aaz8084)**

Wan JCM et al. · *Science translational medicine* · 2020.

INVAR combines reads across many patient-specific mutations with error suppression and ctDNA feature enrichment, estimating detection limits from informative sequencing reads. It informs personalised cancer-monitoring analysis, while sensitivity depends on the available tumour mutation list, molecular input and sequencing coverage.

[DOI](https://doi.org/10.1126/scitranslmed.aaz8084) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32554709/)

<a id="b080"></a>

**B080. [Genome-wide cell-free DNA mutational integration enables ultra-sensitive cancer monitoring](https://doi.org/10.1038/s41591-020-0915-3)**

Zviran A et al. · *Nature medicine* · 2020.

This study integrated genome-wide somatic mutation signals from cfDNA whole-genome sequencing to track low-burden cancer and investigate postoperative residual disease. It motivates aggregating many weak mutation signals, while the reported sensitivity depends on tumour information, sequencing and sample-specific molecular input.

[DOI](https://doi.org/10.1038/s41591-020-0915-3) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32483360/)

<a id="b081"></a>

**B081. [Integrating genomic features for non-invasive early lung cancer detection](https://doi.org/10.1038/s41586-020-2140-0)**

Chabon JJ et al. · *Nature* · 2020.

Lung-CLiP combines cfDNA molecular features with improved deep sequencing and shows why clonal haematopoiesis and risk-matched controls matter for early lung-cancer studies. It informs background-source checks and cohort design, rather than treating every plasma somatic variant as tumour-derived.

[DOI](https://doi.org/10.1038/s41586-020-2140-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32269342/)

<a id="b082"></a>

**B082. [High-intensity sequencing reveals the sources of plasma circulating cell-free DNA variants](https://doi.org/10.1038/s41591-019-0652-7)**

Razavi P et al. · *Nature medicine* · 2019.

High-intensity sequencing of plasma, matched white blood cells and tumour tissue showed that many plasma variants were consistent with clonal haematopoiesis in cancer patients and controls. It supports accounting for blood-cell-derived variants when interpreting ctDNA, rather than treating every plasma mutation as tumour-derived.

[DOI](https://doi.org/10.1038/s41591-019-0652-7) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/31768066/)

<a id="b083"></a>

**B083. [A review of somatic single nucleotide variant calling algorithms for next-generation sequencing data](https://doi.org/10.1016/j.csbj.2018.01.003)**

Xu C et al. · *Computational and structural biotechnology journal* · 2018.

This review compares somatic single-nucleotide variant callers, their models, input requirements and benchmarking practices, including low-frequency and UMI-based approaches. It guides assay-aware caller selection and interpretation of inconsistent benchmarks rather than identifying one universally superior caller.

[DOI](https://doi.org/10.1016/j.csbj.2018.01.003) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/29552334/)


## Clinical MRD and multicancer studies

<a id="b084"></a>

**B084. [Post-adjuvant chemotherapy in ctDNA-positive patients with resected colorectal cancer: a randomized phase 3 trial](https://doi.org/10.1038/s41591-026-04428-0)**

Bando H et al. · *Nature medicine* · 2026.

ALTAIR tests trifluridine/tipiracil against placebo after ctDNA molecular recurrence without radiological disease and does not meet its primary disease-free-survival endpoint. It informs cautious MRD interpretation: molecular recurrence alone does not prove that an available early intervention improves outcomes.

[DOI](https://doi.org/10.1038/s41591-026-04428-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/42260101/)

<a id="b085"></a>

**B085. [Circulating tumor DNA-guided adjuvant therapy in locally advanced colon cancer: the randomized phase 2/3 DYNAMIC-III trial](https://doi.org/10.1038/s41591-025-04030-w)**

Tie J et al. · *Nature medicine* · 2025.

DYNAMIC-III randomizes stage III colon-cancer management according to postoperative ctDNA; de-escalation did not meet its noninferiority criterion, and treatment escalation did not improve the reported recurrence-free survival. It informs MRD guidance that separates prognostic value from evidence that a particular treatment change benefits patients.

[DOI](https://doi.org/10.1038/s41591-025-04030-w) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41115959/)

<a id="b086"></a>

**B086. [Early Detection of Ovarian Cancer Using Cell-Free DNA Fragmentomes and Protein Biomarkers](https://doi.org/10.1158/2159-8290.cd-24-0393)**

Medina JE et al. · *Cancer discovery* · 2025.

This ovarian-cancer study combines plasma cfDNA fragmentomes with protein biomarkers to investigate detection beyond either analyte alone. It informs same-subject multi-analyte pairing and evaluation; detection accuracy is distinct from evidence of reduced screening mortality.

[DOI](https://doi.org/10.1158/2159-8290.cd-24-0393) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39345137/)

<a id="b087"></a>

**B087. [ctDNA-based molecular residual disease and survival in resectable colorectal cancer](https://doi.org/10.1038/s41591-024-03254-6)**

Nakamura Y et al. · *Nature medicine* · 2024.

The observational GALAXY analysis associates postoperative ctDNA status and sustained clearance with recurrence and survival in resectable colorectal cancer. It informs prognostic and longitudinal MRD discussion while retaining treatment-selection confounding and the distinction from randomized treatment benefit.

[DOI](https://doi.org/10.1038/s41591-024-03254-6) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39284954/)

<a id="b088"></a>

**B088. [Blood-based tests for multicancer early detection (PATHFINDER): a prospective cohort study](https://doi.org/10.1016/s0140-6736(23)01700-2)**

Schrag D et al. · *Lancet (London, England)* · 2023.

PATHFINDER prospectively returns multicancer blood-test results and records the diagnostic work-up needed to resolve positive signals. It informs false-positive burden, diagnostic-resolution time and clinical-utility caveats, rather than proving a screening mortality benefit.

[DOI](https://doi.org/10.1016/s0140-6736(23)01700-2) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37805216/)

<a id="b089"></a>

**B089. [Circulating Tumor DNA Analysis Guiding Adjuvant Therapy in Stage II Colon Cancer](https://doi.org/10.1056/nejmoa2200075)**

Tie J et al. · *The New England journal of medicine* · 2022.

DYNAMIC randomizes stage II colon-cancer management and finds less adjuvant chemotherapy with noninferior two-year recurrence-free survival under the studied ctDNA-guided strategy. It informs stage-specific interpretation of clinical-utility evidence, rather than a universal treatment rule for every ctDNA-positive patient.

[DOI](https://doi.org/10.1056/nejmoa2200075) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/35657320/)

<a id="b090"></a>

**B090. [Feasibility of blood testing combined with PET-CT to screen for cancer and guide intervention](https://doi.org/10.1126/science.abb9601)**

Lennon AM et al. · *Science (New York, N.Y.)* · 2020.

DETECT-A prospectively combines a multicancer blood test with confirmatory PET-CT and records detected cancers and false-positive work-up. It informs staged diagnostic design and downstream burden, without providing a randomized comparison of screening mortality.

[DOI](https://doi.org/10.1126/science.abb9601) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32345712/)

<a id="b091"></a>

**B091. [Detection and localization of surgically resectable cancers with a multi-analyte blood test](https://doi.org/10.1126/science.aar3247)**

Cohen JD et al. · *Science (New York, N.Y.)* · 2018.

CancerSEEK combines circulating protein measurements with cfDNA mutations to study detection and localization of several resectable cancers. It informs multi-analyte study design and pairing requirements; the reported case-control results do not establish population-screening benefit.

[DOI](https://doi.org/10.1126/science.aar3247) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/29348365/)


## Plasma proteomics and metabolomics

<a id="b092"></a>

**B092. [Recent progress in mass spectrometry-based liquid biopsy for cancer detection and analysis: A comprehensive review](https://doi.org/10.1016/j.trac.2025.118291)**

Lu Y et al. · *TrAC Trends in Analytical Chemistry* · 2025.

This review surveys mass-spectrometry-based liquid biopsy for tumour-derived proteins and metabolites, including analytical sensitivity and integration with other approaches. It supports plasma proteomics and metabolomics background guidance, rather than reporting a new independently validated patient classifier.

[DOI](https://doi.org/10.1016/j.trac.2025.118291)

<a id="b093"></a>

**B093. [MSstats Version 4.0: Statistical Analyses of Quantitative Mass Spectrometry-Based Proteomic Experiments with Chromatography-Based Quantification at Scale](https://doi.org/10.1021/acs.jproteome.2c00834)**

Kohler D et al. · *Journal of proteome research* · 2023.

MSstats 4.0 updates quantitative proteomics converters, statistical modelling and computation for diverse mass-spectrometry designs. It underpins source-derived protein statistics and design checks; numerical agreement is limited to the explicitly tested branches, rather than the whole upstream package.

[DOI](https://doi.org/10.1021/acs.jproteome.2c00834) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37018319/)

<a id="b094"></a>

**B094. [Trackable and scalable LC-MS metabolomics data processing using asari](https://doi.org/10.1038/s41467-023-39889-1)**

Li S et al. · *Nature communications* · 2023.

Asari introduces traceable data structures and algorithms for LC-MS mass alignment, feature detection and quantification, with comparisons to other tools. It supports the system's native extraction adapter; an extracted MS1 feature is not automatically an identified metabolite.

[DOI](https://doi.org/10.1038/s41467-023-39889-1) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37433854/)

<a id="b095"></a>

**B095. [Noninvasive detection of any-stage cancer using free glycosaminoglycans](https://doi.org/10.1073/pnas.2115328119)**

Bratulic S et al. · *Proceedings of the National Academy of Sciences of the United States of America* · 2022.

The study measures free glycosaminoglycan profiles in urine and plasma and evaluates them as metabolic signals for multicancer detection. It broadens liquid-biopsy study-design guidance beyond nucleic acids, while the specific assay and trained predictors remain distinct from generic metabolite tables.

[DOI](https://doi.org/10.1073/pnas.2115328119) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/36469776/)

<a id="b096"></a>

**B096. [Plasma Proteome Profiling to detect and avoid sample-related biases in biomarker studies](https://doi.org/10.15252/emmm.201910427)**

Geyer PE et al. · *EMBO molecular medicine* · 2019.

Reference proteomes and spike-in experiments identify blood-cell and sample-processing contributions that can masquerade as plasma protein biomarkers. It informs proteomics QC and confounder review; the paper's full marker panels are not automatically implemented merely because protein intensities are available.

[DOI](https://doi.org/10.15252/emmm.201910427) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/31566909/)

<a id="b097"></a>

**B097. [Procedures for large-scale metabolic profiling of serum and plasma using gas chromatography and liquid chromatography coupled to mass spectrometry](https://doi.org/10.1038/nprot.2011.335)**

Dunn WB et al. · *Nature protocols* · 2011.

This protocol describes serum and plasma GC-MS and UPLC-MS metabolomic workflows, including collection, preparation, acquisition, preprocessing and quality assurance across analytical batches. It informs biofluid metabolomics and QC-based LOESS drift correction, which requires an appropriate quality-control design rather than indiscriminate correction of every dataset.

[DOI](https://doi.org/10.1038/nprot.2011.335) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/21720319/)


## Digital PCR

<a id="b098"></a>

**B098. [The Digital MIQE Guidelines Update: Minimum Information for Publication of Quantitative Digital PCR Experiments for 2020](https://doi.org/10.1093/clinchem/hvaa125)**

dMIQE Group et al. · *Clinical chemistry* · 2020.

dMIQE2020 updates minimum reporting recommendations for digital PCR, including preanalytical processing, threshold setting and experimental information needed to corroborate results. It guides transparent ddPCR quantification and reporting without itself validating a threshold, assay or clinical interpretation.

[DOI](https://doi.org/10.1093/clinchem/hvaa125) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32746458/)

<a id="b099"></a>

**B099. [ddPCRclust: an R package and Shiny app for automated analysis of multiplexed ddPCR data](https://doi.org/10.1093/bioinformatics/bty136)**

Brink BG et al. · *Bioinformatics (Oxford, England)* · 2018.

ddPCRclust automates clustering and visualization of multiplexed Bio-Rad droplet-amplitude data and compares results with manual analysis. It motivates the system's independent clustering suggestions, which remain subject to human review before quantitative partition counts are accepted.

[DOI](https://doi.org/10.1093/bioinformatics/bty136) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/29534153/)


## Multi-omics and genomic encoders

<a id="b100"></a>

**B100. [Nucleotide Transformer: building and evaluating robust foundation models for human genomics](https://doi.org/10.1038/s41592-024-02523-z)**

Dalla-Torre H et al. · *Nature methods* · 2025.

Nucleotide Transformer learns contextual DNA sequence representations through large-scale pretraining and evaluates transfer to genomic prediction tasks. It motivates sequence-encoder selection, but embeddings alone do not establish assay-matched liquid-biopsy accuracy.

[DOI](https://doi.org/10.1038/s41592-024-02523-z) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39609566/)

<a id="b101"></a>

**B101. [DNABERT-2: Efficient Foundation Model and Benchmark For Multi-Species Genome](https://doi.org/10.48550/arxiv.2306.15006)**

Zhou Z et al. · *ICLR 2024; arXiv version 2* · 2024.

DNABERT-2 uses byte-pair tokenization and efficient pretraining for multispecies genomic representations, and introduces a benchmark of genome classification tasks. It supports the optional sequence-encoder rationale; genomic benchmark scores do not constitute liquid-biopsy clinical validation.

[DOI](https://doi.org/10.48550/arxiv.2306.15006)

<a id="b102"></a>

**B102. [MOFA+: a statistical framework for comprehensive integration of multi-modal single-cell data](https://doi.org/10.1186/s13059-020-02015-1)**

Argelaguet R et al. · *Genome biology* · 2020.

MOFA+ uses probabilistic latent factors to represent variation shared across molecular views and sample groups. It underpins the system's bounded unsupervised integration route, while supported likelihoods and held-out inference must follow the actual implemented contract.

[DOI](https://doi.org/10.1186/s13059-020-02015-1) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32393329/)

<a id="b103"></a>

**B103. [DIABLO: an integrative approach for identifying key molecular drivers from multi-omics assays](https://doi.org/10.1093/bioinformatics/bty1054)**

Singh A et al. · *Bioinformatics (Oxford, England)* · 2019.

DIABLO selects correlated molecular features across omics blocks while learning discrimination between phenotype groups. It underpins supervised multi-omics research and leakage-aware evaluation; matching subjects and a declared model profile are required, and absent-block prediction is not inferred from the citation.

[DOI](https://doi.org/10.1093/bioinformatics/bty1054) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/30657866/)

## DIA proteomics

<a id="b104"></a>

**B104. [OpenSWATH enables automated, targeted analysis of data-independent acquisition MS data](https://www.nature.com/articles/nbt.2841)**

Röst HL et al. · *Nature Biotechnology* · 2014.

OpenSWATH uses assay libraries and chromatographic evidence to identify and quantify DIA peptide signals. The paper benchmarks automated analysis against manual chromatogram review. It supports the provenance of the bounded OpenSWATH result-table converter; Liquid Agent does not thereby implement the full upstream acquisition or search workflow.

[DOI](https://doi.org/10.1038/nbt.2841) · [Publisher](https://www.nature.com/articles/nbt.2841)

## Software, standards and source records

For software repositories, package documentation, reference resources and runtime requirements, use [Components and Methods](components-and-methods.md), [Method Advisor](liquid-biopsy-methods.md), [External Tool Runtimes](external-tool-runtimes.md) and [Professional Skill Library](../guides/professional-skills.md). These complementary records keep software and resources separate from published scientific evidence.

Maintenance scope: `src/liquidbiopsy_agent/methods/registry.py`, `skills/**/references/evidence.md`, `docs/reference/components-and-methods.md` and `docs/reference/upgrade-method-contracts.md`. When those sources gain a paper, add one deduplicated entry here, its English and Chinese summary, and the matching BibTeX record. Merge DOI, PMID and PMC links for the same publication rather than counting each URL separately; do not silently substitute a later publication for a specifically cited preprint.

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# 参考文献目录与内容简述

**更新日期：2026 年 10 月 18 日。** 本目录汇集现行液体活检方法注册表、维护中的 Skill 证据记录、组件概览及升级方法契约引用的 **104 篇不同出版物**。每条提供简短内容概括及其与 Liquid Agent 的关联，包含研究论文、综述、实验方案及报告规范；引用的预印本版本单独标识。软件说明、数据集、模型归档和代码仓库链接不混算为论文。

[下载包含 104 条记录的 BibTeX 文献库](bibliography.bib)。

引用可用于方法建议、研究设计或已实现的子集，**并不证明完整原文方法已经可执行、经过临床验证或获准再分发。** 当前执行与验证范围请查阅[能力矩阵](capability-matrix.md)、[升级方法契约](upgrade-method-contracts.md)及[研究验证](research-validation.md)。

各条简述为重新组织语言的内容概括，依据通过 PubMed/Europe PMC 获取的作者摘要、出版商提交给 Crossref 的摘要，或所链接的出版商及预印本页面；摘要缺失的报告规范另查阅相应全文内容。它们用于辅助阅读，不表示每篇全文、补充材料或数据集都已独立复现。年份采用所引期刊卷期或预印本记录，可能与 DOI 中的年份不同。数量仅对应本目录的明确范围，不是历史开发记录或依赖说明中所有间接引用的总和。

## 概览与报告规范

<a id="b001-zh"></a>

**B001. [Liquid Biopsy Based on Cell-Free DNA and RNA](https://doi.org/10.1146/annurev-bioeng-110222-111259)**

Loy C et al. · *Annual review of biomedical engineering* · 2024.

该综述概述 cfDNA 与 cfRNA 生物学、测量技术及其在癌症等液体活检领域的应用。它支持检测路由和背景解释，属于综述而非对本系统方法的直接验证。

[DOI](https://doi.org/10.1146/annurev-bioeng-110222-111259) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38346275/)

<a id="b002-zh"></a>

**B002. [TRIPOD+AI statement: updated guidance for reporting clinical prediction models that use regression or machine learning methods](https://doi.org/10.1136/bmj-2023-078378)**

Collins GS et al. · *BMJ (Clinical research ed.)* · 2024.

TRIPOD+AI 为采用回归或机器学习开发、评估临床预测模型的研究提供了 27 项报告清单。它指导液体活检预测研究透明报告数据处理、性能、公平性与局限，而不是对模型临床可用性作出认证。

[DOI](https://doi.org/10.1136/bmj-2023-078378) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38626948/)


## cfDNA 片段组与染色质

<a id="b003-zh"></a>

**B003. [Cell-free chromatin state tracing reveals disease origin and therapy responses](https://doi.org/10.1038/s41586-026-10224-0)**

Chen X et al. · *Nature* · 2026.

cf-EpiTracing 测量血浆游离染色质的组蛋白修饰，并将染色质状态与组织贡献、疾病亚型及治疗过程联系起来。它用于指导游离染色质解释和检测背景检查；收录论文不代表本系统已安装完整实验平台或预测模型。

[DOI](https://doi.org/10.1038/s41586-026-10224-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41781618/)

<a id="b004-zh"></a>

**B004. [Cell-free DNA size deconvolution resolves nucleosomal origins and reveals tumor-associated fragmentomic alterations](https://doi.org/10.1038/s41467-026-72925-4)**

Zhou Z et al. · *Nature communications* · 2026.

研究将 cfDNA 长度分布分解为具有周期性的 Cauchy–Lorentz 组分，比较不同体液和疾病背景下的核小体片段化差异。它是本系统限定范围长度分解路线的依据；拟合组分本身不等于经过校准的肿瘤比例或 MRD 结果。

[DOI](https://doi.org/10.1038/s41467-026-72925-4) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/42103785/)

<a id="b005-zh"></a>

**B005. [DeepFRAG: a method for cancer detection based on DNA fragmentomics and deep learning](https://doi.org/10.1093/bioadv/vbag024)**

Koch A et al. · *Bioinformatics advances* · 2026.

DeepFRAG 将小波变换后的 cfDNA 长度谱、深度学习和数据增强结合，研究癌症分类。它用于指导长度模型比较；原文晚期队列及验证设计限制了对早期筛查的外推。

[DOI](https://doi.org/10.1093/bioadv/vbag024) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41816008/)

<a id="b006-zh"></a>

**B006. [A deep-learning model for quantifying circulating tumour DNA from the density distribution of DNA-fragment lengths](https://doi.org/10.1038/s41551-025-01370-3)**

Zhu G et al. · *Nature biomedical engineering* · 2025.

Fragle 从 cfDNA 片段长度密度谱学习肿瘤比例估计，并研究纵向监测和研究性风险分层。它支持受资源条件约束的长度模型路线，解释结果需要原始权重、检测兼容性及独立肿瘤比例参考。

[DOI](https://doi.org/10.1038/s41551-025-01370-3) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40055581/)

<a id="b007-zh"></a>

**B007. [A standardized framework for robust fragmentomic feature extraction from cell-free DNA sequencing data](https://doi.org/10.1186/s13059-025-03607-5)**

Wang H et al. · *Genome biology* · 2025.

作者比较建库试剂和处理路线，说明技术选择如何改变 cfDNA 片段特征，并提出标准化提取框架及 cfDNAPro。它用于指导预处理来源追踪和跨研究可比性，避免假设名称相同的特征便可以互换。

[DOI](https://doi.org/10.1186/s13059-025-03607-5) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40410787/)

<a id="b008-zh"></a>

**B008. [cfDNAFE: Comprehensively extracting multi-omics features of cell-free DNA for noninvasive diagnosis](https://doi.org/10.1016/j.ymeth.2025.05.013)**

Cui W et al. · *Methods (San Diego, Calif.)* · 2025.

cfDNAFE 通过统一工具包，从已比对 cfDNA WGS 或 WGBS 数据提取遗传、甲基化和片段特征。它用于指导多特征工作流和输入检查；能够提取特征并不意味着已建立经过验证的诊断模型。

[DOI](https://doi.org/10.1016/j.ymeth.2025.05.013) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40472984/)

<a id="b009-zh"></a>

**B009. [Early detection of multiple cancer types using multidimensional cell-free DNA fragmentomics](https://doi.org/10.1038/s41591-025-03735-2)**

Bao H et al. · *Nature medicine* · 2025.

研究整合血浆全基因组测序的遗传与多维片段特征，报告回顾性验证和无症状队列的初步结果。它用于指导多模态特征设计，并区分病例对照准确性与前瞻性筛查表现。

[DOI](https://doi.org/10.1038/s41591-025-03735-2) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40425843/)

<a id="b010-zh"></a>

**B010. [Cancer treatment monitoring using cell-free DNA fragmentomes](https://doi.org/10.1038/s41467-024-53017-7)**

van 't Erve I et al. · *Nature communications* · 2024.

DELFI-TF 利用全基因组片段模式估计肿瘤相关信号，并研究其与治疗反应和生存的关系。它用于指导纵向片段组解释，但原文的肿瘤比例校准不能自动套用于通用长度汇总。

[DOI](https://doi.org/10.1038/s41467-024-53017-7) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39433569/)

<a id="b011-zh"></a>

**B011. [Cell type signatures in cell-free DNA fragmentation profiles reveal disease biology](https://doi.org/10.1038/s41467-024-46435-0)**

Stanley KE et al. · *Nature communications* · 2024.

研究将 cfDNA 推断的核小体间距与单细胞表达参考关联，在不同疾病背景下排序细胞类型相关信号。它支持本系统 WPS/FFT 及参考排序子集；相关性排序不是校准后的细胞比例，也不是经过验证的原发部位分类器。

[DOI](https://doi.org/10.1038/s41467-024-46435-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38472221/)

<a id="b012-zh"></a>

**B012. [cfDNA UniFlow: a unified preprocessing pipeline for cell-free DNA data from liquid biopsies](https://doi.org/10.1093/gigascience/giae102)**

Röner S et al. · *GigaScience* · 2024.

cfDNA UniFlow 提供基于 Snakemake 的工作流，涵盖测序预处理、误差过滤、质量控制、GC 偏倚校正、拷贝数分析及区域信号汇总。它为 cfDNA 处理的可重复性提供参考，具体适用步骤仍取决于输入实验类型、配置及所需资源。

[DOI](https://doi.org/10.1093/gigascience/giae102) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39704700/)

<a id="b013-zh"></a>

**B013. [Clinical Validation of a Cell-Free DNA Fragmentome Assay for Augmentation of Lung Cancer Early Detection](https://doi.org/10.1158/2159-8290.cd-24-0519)**

Mazzone PJ et al. · *Cancer discovery* · 2024.

一项前瞻性病例对照研究开发低覆盖度 cfDNA 片段组检测，并保留验证数据，目标是辅助肺癌 CT 筛查。它用于指导患者层面的训练验证隔离和预期用途审查；模型推算的人群获益不等于随机试验的死亡率结果。

[DOI](https://doi.org/10.1158/2159-8290.cd-24-0519) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38829053/)

<a id="b014-zh"></a>

**B014. [Development of a deep learning model for cancer diagnosis by inspecting cell-free DNA end-motifs](https://doi.org/10.1038/s41698-024-00635-5)**

Shen H et al. · *NPJ precision oncology* · 2024.

EMIT 从 cfDNA 末端基序的排序中学习表示，并在不同测序数据集中评估癌症区分。它用于指导末端基序方法选择；训练表示及预处理契约与简单报告基序频率属于不同层面。

[DOI](https://doi.org/10.1038/s41698-024-00635-5) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39068267/)

<a id="b015-zh"></a>

**B015. [A framework for clinical cancer subtyping from nucleosome profiling of cell-free DNA](https://doi.org/10.1038/s41467-022-35076-w)**

Doebley AL et al. · *Nature communications* · 2022.

Griffin 通过考虑片段长度的 GC 校正分析 cfDNA 核小体保护和可及性，并评估转移性乳腺癌的雌激素受体亚型分类。它为基于染色质信号的 cfDNA 分析提供参考，但所报告的分型性能来自具有可检出肿瘤成分的特定队列。

[DOI](https://doi.org/10.1038/s41467-022-35076-w) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/36463275/)

<a id="b016-zh"></a>

**B016. [Inferring gene expression from cell-free DNA fragmentation profiles](https://doi.org/10.1038/s41587-022-01222-4)**

Esfahani MS et al. · *Nature biotechnology* · 2022.

EPIC-seq 利用启动子片段化熵推断与基因表达相关的信号，并研究癌症亚型和治疗反应。它用于指导启动子层面的片段组解释，同时区分推断表达与直接测量的 RNA 丰度。

[DOI](https://doi.org/10.1038/s41587-022-01222-4) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/35361996/)

<a id="b017-zh"></a>

**B017. [LIQUORICE: detection of epigenetic signatures in liquid biopsies based on whole-genome sequencing data](https://doi.org/10.1093/bioadv/vbac017)**

Peneder P et al. · *Bioinformatics advances* · 2022.

LIQUORICE 在预定义基因组区域周围估计校正偏倚的 cfDNA 覆盖信号，用于研究染色质可及性和细胞来源模式。它用于指导区域覆盖分析，可解释内容取决于所选区域集合及参考假设。

[DOI](https://doi.org/10.1093/bioadv/vbac017) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/36699368/)

<a id="b018-zh"></a>

**B018. [cfDNApipe: a comprehensive quality control and analysis pipeline for cell-free DNA high-throughput sequencing data](https://doi.org/10.1093/bioinformatics/btab413)**

Zhang W et al. · *Bioinformatics (Oxford, England)* · 2021.

cfDNApipe 整合 cfDNA WGS 和 WGBS 的预处理、QC 及统计分析，涵盖拷贝数、甲基化和片段长度。它用于指导外部工作流选择和可复现性，所需工具及检测专属参考仍须分别检查。

[DOI](https://doi.org/10.1093/bioinformatics/btab413) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/34042972/)

<a id="b019-zh"></a>

**B019. [Genome-wide cell-free DNA fragmentation in patients with cancer](https://doi.org/10.1038/s41586-019-1272-6)**

Cristiano S et al. · *Nature* · 2019.

DELFI 证明癌症与对照的全基因组 cfDNA 片段模式存在差异，并可补充变异特征。它为片段组汇总及研究比较提供依据，但不能为本地计算的每一种片段统计赋予诊断效能。

[DOI](https://doi.org/10.1038/s41586-019-1272-6) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/31142840/)


## 拷贝数与肿瘤知情监测

<a id="b020-zh"></a>

**B020. [BayesCNV: A Bayesian Hierarchical Model for Sensitive and Specific Copy Number Estimation in Cell Free DNA](https://doi.org/10.3390/diagnostics16020280)**

Talbot A et al. · *Diagnostics (Basel, Switzerland)* · 2026.

BayesCNV 将靶向 panel 读深与拷贝数中性参考比较，报告基因层面拷贝比的不确定性及样本质量证据。它用于指导 panel 特定拷贝数分析；参考材料基准不能证明任意检测或患者人群中的性能。

[DOI](https://doi.org/10.3390/diagnostics16020280) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41594256/)

<a id="b021-zh"></a>

**B021. [ctDNA monitoring using tumor-informed copy number analysis](https://doi.org/10.1038/s44321-026-00399-4)**

Zhou Z et al. · *EMBO molecular medicine* · 2026.

informCNA 利用肿瘤或高信号基线的拷贝数谱，提高后续血浆样本中相关信号的检测能力。它支持患者配对 CNA 研究；本系统提供独立标准化与相似性摘要，解释依赖明确的基线、检测与参考。

[DOI](https://doi.org/10.1038/s44321-026-00399-4) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41857451/)

<a id="b022-zh"></a>

**B022. [WisecondorX: improved copy number detection for routine shallow whole-genome sequencing](https://doi.org/10.1093/nar/gky1263)**

Raman L et al. · *Nucleic acids research* · 2019.

WisecondorX 扩展了浅层全基因组测序拷贝数分析的样本内归一化方法，使其超出原有产前检测用途。它为低覆盖拷贝数处理提供参考，但肿瘤检出及其他临床结论仍需在目标样本和疾病场景中评估。

[DOI](https://doi.org/10.1093/nar/gky1263) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/30566647/)

<a id="b023-zh"></a>

**B023. [Scalable whole-exome sequencing of cell-free DNA reveals high concordance with metastatic tumors](https://doi.org/10.1038/s41467-017-00965-y)**

Adalsteinsson VA et al. · *Nature communications* · 2017.

该研究提出 ichorCNA，利用浅层全基因组测序估计 cfDNA 肿瘤成分，并在转移性前列腺癌和乳腺癌中评估血浆与肿瘤外显子组的一致性。它为肿瘤比例评估和样本选择提供参考，但外显子组一致性是在肿瘤成分较高的筛选子集中评估的。

[DOI](https://doi.org/10.1038/s41467-017-00965-y) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/29109393/)

<a id="b024-zh"></a>

**B024. [CNVkit: Genome-Wide Copy Number Detection and Visualization from Targeted DNA Sequencing](https://doi.org/10.1371/journal.pcbi.1004873)**

Talevich E et al. · *PLoS computational biology* · 2016.

CNVkit 结合靶内与靶外测序读段，通过参考归一化和偏倚校正推断、展示全基因组拷贝数。它为靶向测序拷贝数分析提供参考，可达到的分辨率与可靠性取决于捕获设计、参考质量和样本组成。

[DOI](https://doi.org/10.1371/journal.pcbi.1004873) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/27100738/)

<a id="b025-zh"></a>

**B025. [FACETS: allele-specific copy number and clonal heterogeneity analysis tool for high-throughput DNA sequencing](https://doi.org/10.1093/nar/gkw520)**

Shen R et al. · *Nucleic acids research* · 2016.

FACETS 联合分析总读段与等位基因特异计数，估计拷贝数、杂合性缺失、纯度、倍性和克隆异质性。它为结合等位基因信息的拷贝数解释提供参考，但肿瘤测序中的示范不能直接证明低肿瘤比例血浆样本具有同等性能。

[DOI](https://doi.org/10.1093/nar/gkw520) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/27270079/)

<a id="b026-zh"></a>

**B026. [CopywriteR: DNA copy number detection from off-target sequence data](https://doi.org/10.1186/s13059-015-0617-1)**

Kuilman T et al. · *Genome biology* · 2015.

CopywriteR 利用靶外测序读段推断 DNA 拷贝数，以减少靶向捕获不均匀造成的问题。它为具备适用靶外数据时的拷贝数方法选择提供参考，适用性和分辨率仍取决于文库设计与覆盖。

[DOI](https://doi.org/10.1186/s13059-015-0617-1) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/25887352/)

<a id="b027-zh"></a>

**B027. [DNA copy number analysis of fresh and formalin-fixed specimens by shallow whole-genome sequencing with identification and exclusion of problematic regions in the genome assembly](https://doi.org/10.1101/gr.175141.114)**

Scheinin I et al. · *Genome research* · 2014.

QDNAseq 结合可比对性与 GC 校正，并排除问题基因组区域，用于浅层全基因组测序的拷贝数分析。它为读深预处理和伪影控制提供参考，但论文中大量组织样本的评估不能直接验证所有 cfDNA 实验。

[DOI](https://doi.org/10.1101/gr.175141.114) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/25236618/)

<a id="b028-zh"></a>

**B028. [Control-FREEC: a tool for assessing copy number and allelic content using next-generation sequencing data](https://doi.org/10.1093/bioinformatics/btr670)**

Boeva V et al. · *Bioinformatics (Oxford, England)* · 2012.

Control-FREEC 对测序读深和 B 等位基因频率进行归一化与分段，估计拷贝数和等位基因改变，并在有配对正常样本时区分体细胞事件。它为拷贝数及杂合性缺失分析提供参考，性能仍受覆盖、样本混合比例和参考输入影响。

[DOI](https://doi.org/10.1093/bioinformatics/btr670) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/22155870/)


## 甲基化与反卷积

<a id="b029-zh"></a>

**B029. [A pan-cancer compendium of 1,294 plasma cell-free DNA methylomes and fragmentomes enabling multicancer detection](https://doi.org/10.1038/s43018-026-01116-3)**

Zeng Y et al. · *Nature cancer* · 2026.

作者统一处理多项血浆 cfMeDIP-seq 研究，并结合甲基化和片段特征考察跨队列多癌种检测。它用于指导跨队列混杂检查和多模态研究设计，并不提供可直接迁移到任意数据的分类器。

[DOI](https://doi.org/10.1038/s43018-026-01116-3) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41714824/)

<a id="b030-zh"></a>

**B030. [M-PACT leverages cell-free DNA methylomes to achieve robust classification of pediatric brain tumors](https://doi.org/10.1038/s43018-026-01115-4)**

Smith KS et al. · *Nature cancer* · 2026.

M-PACT 研究低输入脑脊液 cfDNA 甲基组在儿童中枢神经系统肿瘤分类中的应用，并设置独立的基准和验证队列。它用于指导按体液和人群选择方法，不能视为成人血浆分类器的验证。

[DOI](https://doi.org/10.1038/s43018-026-01115-4) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41703322/)

<a id="b031-zh"></a>

**B031. [cfDecon: Accurate and Interpretable methylation-based cell type deconvolution for cell-free DNA](https://doi.org/10.1101/2025.02.11.637663)**

Wang Y et al. · *bioRxiv / medRxiv* · 2025. **所引版本为预印本。**

该预印本提出使用多通道自编码器和迭代优化的读段级 cfDNA 甲基化反卷积，并开展模拟与临床数据集评价。它用于指导研究方法选择和防泄漏检查；所引预印本不等同于已安装或经过临床验证的工作流。

[DOI](https://doi.org/10.1101/2025.02.11.637663)

<a id="b032-zh"></a>

**B032. [cfMethylPre: deep transfer learning enhances cancer detection based on circulating cell-free DNA methylation profiling](https://doi.org/10.1093/bib/bbaf303)**

Zhang X et al. · *Briefings in bioinformatics* · 2025.

cfMethylPre 将序列预训练表示与甲基化数据结合，通过迁移学习微调用于 cfDNA 癌症研究的模型。它用于指导高级方法选择，要求明确的训练测试隔离和匹配的输入表示。

[DOI](https://doi.org/10.1093/bib/bbaf303) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40581983/)

<a id="b033-zh"></a>

**B033. [cfTools: an R/Bioconductor package for deconvolving cell-free DNA via methylation analysis](https://doi.org/10.1093/bioadv/vbaf108)**

Hu R et al. · *Bioinformatics advances* · 2025.

cfTools 提供 R/Bioconductor 数据准备及反卷积函数，从预处理 cfDNA 甲基化数据推断组织贡献。它用于指导外部甲基化方法选择，参考图谱及检测兼容性仍需独立检查。

[DOI](https://doi.org/10.1093/bioadv/vbaf108) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40454229/)

<a id="b034-zh"></a>

**B034. [Methyl-CODEC enables simultaneous methylation and duplex sequencing](https://doi.org/10.1093/nar/gkaf482)**

Liu R et al. · *Nucleic acids research* · 2025.

Methyl-CODEC 通过专门的链连接及转化策略，在测量 DNA 甲基化的同时保留双链序列信息。它用于指导多模态检测解释，但通用甲基化表或变异表不能补回其特有实验制备和链信息。

[DOI](https://doi.org/10.1093/nar/gkaf482) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40464685/)

<a id="b035-zh"></a>

**B035. [MethylBERT enables read-level DNA methylation pattern identification and tumour deconvolution using a Transformer-based model](https://doi.org/10.1038/s41467-025-55920-z)**

Jeong Y et al. · *Nature communications* · 2025.

MethylBERT 将局部序列和读段级甲基化模式输入 Transformer，研究肿瘤读段分类及反卷积。它用于指导读段级方法选择；平均 CpG 芯片数据不包含与测序读段相同的证据。

[DOI](https://doi.org/10.1038/s41467-025-55920-z) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39824848/)

<a id="b036-zh"></a>

**B036. [Multimodal cell-free DNA whole-genome TAPS is sensitive and reveals specific cancer signals](https://doi.org/10.1038/s41467-024-55428-y)**

Vavoulis DV et al. · *Nature communications* · 2025.

全基因组 TAPS 将较温和的甲基化转化与基因组及片段相关信号结合，研究无需预先知道肿瘤变异的 ctDNA 检测。它用于指导遗传与表观遗传联合解释，性能及测序深度要求仍受原研究检测和队列限制。

[DOI](https://doi.org/10.1038/s41467-024-55428-y) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39779727/)

<a id="b037-zh"></a>

**B037. [CelFiE-ISH: a probabilistic model for multi-cell type deconvolution from single-molecule DNA methylation haplotypes](https://doi.org/10.1186/s13059-024-03275-x)**

Unterman I et al. · *Genome biology* · 2024.

CelFiE-ISH 将单条测序读段内的甲基化单倍型纳入概率性细胞类型反卷积，并研究标记选择。它用于指导单倍型敏感的方法选择，而普通位点平均值表格不包含所需的读段内甲基化信息。

[DOI](https://doi.org/10.1186/s13059-024-03275-x) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38858759/)

<a id="b038-zh"></a>

**B038. [CpGPT: a Foundation Model for DNA Methylation](https://doi.org/10.1101/2024.10.24.619766)**

de Lima Camillo LP et al. · *bioRxiv / medRxiv* · 2024. **所引版本为预印本。**

所引 CpGPT 预印本从大量数据集学习甲基化表示，研究补值、跨平台重建及衰老相关任务。它用于指导基础模型研究选择，并不证明衰老模型是经过验证的液体活检癌症检测。

[DOI](https://doi.org/10.1101/2024.10.24.619766)

<a id="b039-zh"></a>

**B039. [FinaleMe: Predicting DNA methylation by the fragmentation patterns of plasma cell-free DNA](https://doi.org/10.1038/s41467-024-47196-6)**

Liu Y et al. · *Nature communications* · 2024.

FinaleMe 利用非齐次隐马尔可夫模型，从血浆全基因组测序推断 cfDNA 甲基化及组织来源，并与配对亚硫酸氢盐测序进行比较。该研究为基于片段特征的表观遗传推断提供参考，但推断结果依赖模型，不能等同于直接测量甲基化。

[DOI](https://doi.org/10.1038/s41467-024-47196-6) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38555308/)

<a id="b040-zh"></a>

**B040. [MethylGPT: a foundation model for the DNA methylome](https://doi.org/10.1101/2024.10.30.621013)**

Ying K et al. · *bioRxiv / medRxiv* · 2024. **所引版本为预印本。**

所引 MethylGPT 预印本使用人类甲基化谱训练 Transformer，研究重建、缺失数据稳健性及年龄或疾病预测。它用于指导甲基组模型选择；任何拟议 cfDNA 应用仍须审查训练来源、输入 CpG 和外部验证。

[DOI](https://doi.org/10.1101/2024.10.30.621013)

<a id="b041-zh"></a>

**B041. [Systematic evaluation of methylation-based cell type deconvolution methods for plasma cell-free DNA](https://doi.org/10.1186/s13059-024-03456-8)**

Sun T et al. · *Genome biology* · 2024.

该基准在不同标记集合、测序深度和参考图谱完整度下比较甲基化反卷积方法。它用于指导参考和覆盖度诊断；缺失细胞类型或标记会使看似合理的组成估计失效。

[DOI](https://doi.org/10.1186/s13059-024-03456-8) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39702273/)

<a id="b042-zh"></a>

**B042. [MEDIPIPE: an automated and comprehensive pipeline for cfMeDIP-seq data quality control and analysis](https://doi.org/10.1093/bioinformatics/btad423)**

Zeng Y et al. · *Bioinformatics (Oxford, England)* · 2023.

MEDIPIPE 提供自动化 cfMeDIP-seq 工作流，在可重复的运行环境中完成质量控制、甲基化定量与样本汇总。它为此类实验的专门处理提供参考，但富集信号定量需要适当的实验设计，不能直接与亚硫酸氢盐法甲基化测量互换。

[DOI](https://doi.org/10.1093/bioinformatics/btad423) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37402621/)

<a id="b043-zh"></a>

**B043. [MetDecode: methylation-based deconvolution of cell-free DNA for non-invasive multi-cancer typing](https://doi.org/10.1101/2023.12.29.23300371)**

Sudhakaran D et al. · *bioRxiv / medRxiv* · 2023. **所引版本为预印本。**

所引 MetDecode 预印本建立癌症及血细胞甲基化参考，用于 cfDNA 混合物分解和组织来源研究。它用于指导甲基化方法选择，模型可用性、参考完整性及前瞻性验证仍须与论文链接分别审查。

[DOI](https://doi.org/10.1101/2023.12.29.23300371)

<a id="b044-zh"></a>

**B044. [cfNOMe - A single assay for comprehensive epigenetic analyses of cell-free DNA](https://doi.org/10.1186/s13073-020-00750-5)**

Erger F et al. · *Genome medicine* · 2020.

cfNOMe 将温和的酶促胞嘧啶转化与计算分析结合，在同一实验中测量 cfDNA 甲基化和核小体占据。它为联合表观遗传与片段研究设计提供参考，但需要兼容的实验数据，不能从任意 cfDNA 文件重建这两类测量。

[DOI](https://doi.org/10.1186/s13073-020-00750-5) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32580754/)

<a id="b045-zh"></a>

**B045. [Preparation of cfMeDIP-seq libraries for methylome profiling of plasma cell-free DNA](https://doi.org/10.1038/s41596-019-0202-2)**

Shen SY et al. · *Nature protocols* · 2019.

该方案详细描述低输入量血浆 cfMeDIP-seq 文库制备，通过填充 DNA 和甲基化 DNA 富集避免亚硫酸氢盐转化。它为理解 cfMeDIP-seq 数据的实验来源和要求提供依据，但富集信号不等同于单碱基分辨率的甲基化测量。

[DOI](https://doi.org/10.1038/s41596-019-0202-2) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/31471598/)

<a id="b046-zh"></a>

**B046. [Comprehensive human cell-type methylation atlas reveals origins of circulating cell-free DNA in health and disease](https://doi.org/10.1038/s41467-018-07466-6)**

Moss J et al. · *Nature communications* · 2018.

该研究建立人体组织与细胞类型甲基化参考图谱，并通过模拟、DNA 混合物及疾病样本评估 cfDNA 来源分解。它为组织贡献估计提供依据，但结果依赖参考图谱，不能等同于直接的癌症诊断。

[DOI](https://doi.org/10.1038/s41467-018-07466-6) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/30498206/)

<a id="b047-zh"></a>

**B047. [Sensitive tumour detection and classification using plasma cell-free DNA methylomes](https://doi.org/10.1038/s41586-018-0703-0)**

Shen SY et al. · *Nature* · 2018.

该研究开发基于免疫沉淀的低输入量 cfDNA 甲基化组分析，并在多种肿瘤的血浆样本中评估癌症检测与分类。它为 cfMeDIP-seq 标志物研究提供基础，但筛选样本中的性能不能证明人群筛查获益。

[DOI](https://doi.org/10.1038/s41586-018-0703-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/30429608/)

<a id="b048-zh"></a>

**B048. [QSEA-modelling of genome-wide DNA methylation from sequencing enrichment experiments](https://doi.org/10.1093/nar/gkw1193)**

Lienhard M et al. · *Nucleic acids research* · 2017.

QSEA 采用贝叶斯框架对甲基化 DNA 富集计数建模，并通过校准策略和亚硫酸氢盐数据比较来估计甲基化水平。它为 MeDIP-seq 定量提供参考，但绝对甲基化估计依赖校准数据或假设，不是直接的逐碱基测量。

[DOI](https://doi.org/10.1093/nar/gkw1193) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/27913729/)

<a id="b049-zh"></a>

**B049. [Bismark: a flexible aligner and methylation caller for Bisulfite-Seq applications](https://doi.org/10.1093/bioinformatics/btr167)**

Krueger F et al. · *Bioinformatics (Oxford, England)* · 2011.

Bismark 将亚硫酸氢盐测序读段比对与甲基化判读整合，并区分 CpG、CHG 和 CHH 背景中的胞嘧啶甲基化。它为甲基化研究中的亚硫酸氢盐测序预处理提供参考，需要兼容的转化后测序数据，而不是普通未转化 cfDNA 读段。

[DOI](https://doi.org/10.1093/bioinformatics/btr167) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/21493656/)


## cfRNA 与序列表示

<a id="b050-zh"></a>

**B050. [Decoding cancer circulating transcriptomic signatures with language models](https://doi.org/10.1038/s41467-026-74411-3)**

Deng S et al. · *Nature communications* · 2026.

GeneLLM 对已映射到人类基因组的 cfRNA 读段序列进行编码，再聚合学习到的表示，而非仅依赖已注释基因计数。它支持本系统的源特定读段表示路线，要求匹配的预处理和原始资源，不能用任意计数矩阵替代。

[DOI](https://doi.org/10.1038/s41467-026-74411-3) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/42425994/)

<a id="b051-zh"></a>

**B051. [Modifications of microbiome-derived cell-free RNA in plasma discriminates colorectal cancer samples](https://doi.org/10.1038/s41587-025-02731-8)**

Ju CW et al. · *Nature biotechnology* · 2026.

低输入、修饰敏感的测序同时捕获人源和微生物来源的循环 RNA，包括小 RNA 和 tRNA，并探索与结直肠癌相关的模式。它用于指导 RNA 种类和建库化学检查；普通表达计数不能还原 RNA 修饰测量。

[DOI](https://doi.org/10.1038/s41587-025-02731-8) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40629040/)

<a id="b052-zh"></a>

**B052. [A multimodal cell-free RNA language model for liquid biopsy applications](https://doi.org/10.1038/s42256-025-01148-x)**

Karimzadeh Mehran et al. · *Nature Machine Intelligence* · 2025.

Exai-1 将序列相关 RNA 嵌入与 cfRNA 丰度结合为生成式表示模型，研究技术变化及跨场景迁移。它支持原始资源 smRNA 表示路线；任意基因矩阵、生成谱型与疾病检测准确性仍须分别看待。

[DOI](https://doi.org/10.1038/s42256-025-01148-x)

<a id="b053-zh"></a>

**B053. [An ultrasensitive method for detection of cell-free RNA](https://doi.org/10.1038/s41586-025-08834-1)**

Nesselbush MC et al. · *Nature* · 2025.

RARE-seq 结合随机引物和亲和捕获富集循环转录本，在处理血小板污染的同时研究肿瘤相关 RNA 检测。它用于指导靶向 cfRNA 设计和污染检查，不能从现有总体计数中补出其专属检测富集效果。

[DOI](https://doi.org/10.1038/s41586-025-08834-1) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40240612/)

<a id="b054-zh"></a>

**B054. [Cell free RNA detection of pancreatic cancer in pre diagnostic high risk and symptomatic patients](https://doi.org/10.1038/s41467-025-62685-y)**

Moore TW et al. · *Nature communications* · 2025.

研究针对高风险或有症状人群建立前分析因素校正方法及胰腺癌血浆 cfRNA 标志物组合，并使用独立队列验证。它用于指导关注样本处理影响的 RNA 分析和队列选择，并未证明普通人群筛查效果。

[DOI](https://doi.org/10.1038/s41467-025-62685-y) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40783559/)

<a id="b055-zh"></a>

**B055. [Detecting known neoepitopes, gene fusions, transposable elements, and circular RNAs in cell-free RNA](https://doi.org/10.1093/bioinformatics/btaf138)**

Mahajan M et al. · *Bioinformatics (Oxford, England)* · 2025.

FastNeo 在 cfRNA 中寻找声明的候选新表位和其他已知靶序列，并开展癌症与对照比较。它支持限定范围的靶序列证据提取；检出匹配序列本身不能证明抗原呈递或治疗有效性。

[DOI](https://doi.org/10.1093/bioinformatics/btaf138) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40315130/)

<a id="b056-zh"></a>

**B056. [Peak analysis of cell-free RNA finds recurrently protected narrow regions with clinical potential](https://doi.org/10.1186/s13059-025-03590-x)**

Bao P et al. · *Genome biology* · 2025.

cfPeak 根据片段位置证据识别受到保护的 cfRNA 窄区域，并研究其生物学关联及癌症区分潜力。它支持本系统限定范围的峰分析路线；基因矩阵或独立核心本身不能复现完整上游流程。

[DOI](https://doi.org/10.1186/s13059-025-03590-x) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40340952/)

<a id="b057-zh"></a>

**B057. [Urine Cell-Free RNA vs Plasma Cell-Free RNA for Monitoring of Kidney Injury and Immune Complications](https://doi.org/10.1093/clinchem/hvaf082)**

Mzava O et al. · *Clinical chemistry* · 2025.

配对尿液与血浆 cfRNA 分析显示两种体液具有不同的细胞来源，对肾脏局部与全身并发症的响应也不同。它支持保留体液身份，并避免未经独立验证便把血浆特征或阈值用于尿液。

[DOI](https://doi.org/10.1093/clinchem/hvaf082) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40796157/)

<a id="b058-zh"></a>

**B058. [Terminal modifications independent cell-free RNA sequencing enables sensitive early cancer detection and classification](https://doi.org/10.1038/s41467-023-44461-y)**

Wang J et al. · *Nature communications* · 2024.

一种对部分 RNA 末端修饰不敏感的建库策略扩大了小体积血浆中可检出的 cfRNA 种类，并评估癌症相关表达。它用于指导关注建库方式的 RNA 解释，因为表观表达差异可能来自检测能捕获哪些 RNA 末端。

[DOI](https://doi.org/10.1038/s41467-023-44461-y) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38168054/)

<a id="b059-zh"></a>

**B059. [Profiling of repetitive RNA sequences in the blood plasma of patients with cancer](https://doi.org/10.1038/s41551-023-01081-7)**

Reggiardo RE et al. · *Nature biomedical engineering* · 2023.

研究分析重复序列来源的循环 RNA，发现传统注释基因之外的癌症相关模式。它用于指导考虑重复序列的 cfRNA 特征选择；普通基因计数表不能证明重复家族或单个重复元件的丰度。

[DOI](https://doi.org/10.1038/s41551-023-01081-7) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37652985/)

<a id="b060-zh"></a>

**B060. [A comprehensive characterization of the cell-free transcriptome reveals tissue- and subtype-specific biomarkers for cancer detection](https://doi.org/10.1038/s41467-021-22444-1)**

Larson MH et al. · *Nature communications* · 2021.

该研究对乳腺癌、肺癌和非癌症参与者的血浆 cfRNA 进行转录组分析，发现具有组织和癌症相关表达的低背景基因。它为 cfRNA 特征发现和组织来源研究提供依据，但队列中的发现仍需独立评估后才能推广至更广泛的诊断用途。

[DOI](https://doi.org/10.1038/s41467-021-22444-1) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/33883548/)

<a id="b061-zh"></a>

**B061. [featureCounts: an efficient general purpose program for assigning sequence reads to genomic features](https://doi.org/10.1093/bioinformatics/btt656)**

Liao Y et al. · *Bioinformatics (Oxford, England)* · 2014.

featureCounts 根据注释高效地将已比对 RNA 或 DNA 测序读段分配给声明的基因组特征。它用于指导计数生成；把读段分配给基因与标准化、差异检验或检测专属标志物验证并不是同一件事。

[DOI](https://doi.org/10.1093/bioinformatics/btt656) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/24227677/)


## 血小板、循环细胞与细胞外囊泡

<a id="b062-zh"></a>

**B062. [EVmiRNA2.0: an updated database for miRNA expression in comprehensive human extracellular vesicles](https://doi.org/10.1093/nar/gkaf1054)**

Xie GY et al. · *Nucleic acids research* · 2026.

EVmiRNA2.0 整理人类细胞外囊泡小 RNA 数据，支持表达比较及按来源探索。它为 EV-miRNA 问题提供参考资源，并不证明不同制备方案或样本来源可以直接比较。

[DOI](https://doi.org/10.1093/nar/gkaf1054) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41157914/)

<a id="b063-zh"></a>

**B063. [SWIFT-seq enables comprehensive single-cell transcriptomic profiling of circulating tumor cells in multiple myeloma and its precursors](https://doi.org/10.1038/s43018-025-01006-0)**

Lightbody ED et al. · *Nature cancer* · 2025.

SWIFT-seq 对稀有循环肿瘤细胞及配对骨髓细胞开展分析，研究骨髓瘤表达、受体序列和克隆变化。它用于指导 CTC 专属的数据接收和纵向解释，不能将分离细胞测量混同于血浆游离 RNA。

[DOI](https://doi.org/10.1038/s43018-025-01006-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/40781193/)

<a id="b064-zh"></a>

**B064. [Minimal information for studies of extracellular vesicles (MISEV2023): From basic to advanced approaches](https://doi.org/10.1002/jev2.12404)**

Welsh JA et al. · *Journal of extracellular vesicles* · 2024.

MISEV2023 更新不同样本来源细胞外囊泡的术语、分离、表征和功能研究共识。它用于指导 EV 解释和报告，要求以证据确定囊泡身份，避免将所有细胞外颗粒都称为外泌体。

[DOI](https://doi.org/10.1002/jev2.12404) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38326288/)

<a id="b065-zh"></a>

**B065. [MIBlood-EV: Minimal information to enhance the quality and reproducibility of blood extracellular vesicle research](https://doi.org/10.1002/jev2.12385)**

Lucien F et al. · *Journal of extracellular vesicles* · 2023.

MIBlood-EV 提出标准化报告采血、血浆或血清制备及样本质量检查，以改善 EV 研究的可重复性。它用于指导前分析信息接收和混杂审查，并不要求所有实验室替换原有制备方案。

[DOI](https://doi.org/10.1002/jev2.12385) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38063210/)

<a id="b066-zh"></a>

**B066. [sRNAbench and sRNAtoolbox 2022 update: accurate miRNA and sncRNA profiling for model and non-model organisms](https://doi.org/10.1093/nar/gkac363)**

Aparicio-Puerta E et al. · *Nucleic acids research* · 2022.

2022 年的 sRNAbench 与 sRNAtoolbox 更新扩展了小 RNA 注释、表达分析、差异分析支持，以及对未归类读段的微生物参考比对。它为小 RNA 处理和污染排查提供参考，但未归类或匹配微生物的读段本身不能证明疾病特异性标志物。

[DOI](https://doi.org/10.1093/nar/gkac363) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/35556129/)

<a id="b067-zh"></a>

**B067. [Extracellular Vesicle and Particle Biomarkers Define Multiple Human Cancers](https://doi.org/10.1016/j.cell.2020.07.009)**

Hoshino A et al. · *Cell* · 2020.

细胞外囊泡及颗粒蛋白组分析在血浆和其他材料中寻找癌症相关载荷及组织相关模式。它用于指导 EV 标志物研究，同时区分血浆囊泡、组织外植体与未分离的血浆蛋白。

[DOI](https://doi.org/10.1016/j.cell.2020.07.009) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32795414/)

<a id="b068-zh"></a>

**B068. [Swarm Intelligence-Enhanced Detection of Non-Small-Cell Lung Cancer Using Tumor-Educated Platelets](https://doi.org/10.1016/j.ccell.2017.07.004)**

Best MG et al. · *Cancer cell* · 2017.

该研究采用粒子群优化选择血小板 RNA 标志物组合，并在早期和晚期非小细胞肺癌验证队列中评估检测性能。它支持肿瘤教育血小板特征研究，但所报告的性能限于研究队列，不能据此证明人群筛查有效性。

[DOI](https://doi.org/10.1016/j.ccell.2017.07.004) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/28810146/)

<a id="b069-zh"></a>

**B069. [RNA-Seq of Tumor-Educated Platelets Enables Blood-Based Pan-Cancer, Multiclass, and Molecular Pathway Cancer Diagnostics](https://doi.org/10.1016/j.ccell.2015.09.018)**

Best MG et al. · *Cancer cell* · 2015.

该研究比较癌症患者与健康参与者的血小板 RNA，探索癌症检测、肿瘤类型分类和分子特征关联。它为肿瘤教育血小板 RNA 分析提供研究依据，但队列分类结果不能证明普遍适用的筛查或治疗选择效力。

[DOI](https://doi.org/10.1016/j.ccell.2015.09.018) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/26525104/)

<a id="b070-zh"></a>

**B070. [Blood cell origin of circulating microRNAs: a cautionary note for cancer biomarker studies](https://doi.org/10.1158/1940-6207.capr-11-0370)**

Pritchard CC et al. · *Cancer prevention research (Philadelphia, Pa.)* · 2012.

该研究发现，许多已报道的循环 miRNA 癌症标志物在血细胞中高表达，血细胞计数和溶血可显著改变其血浆水平。它支持在将 miRNA 差异解释为肿瘤特异信号之前，检查血细胞组成和溶血影响。

[DOI](https://doi.org/10.1158/1940-6207.capr-11-0370) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/22158052/)


## ctDNA 变异与残留病灶检测设计

<a id="b071-zh"></a>

**B071. [MobiCT: a UMI-based circulating tumor DNA analysis pipeline](https://doi.org/10.1093/nargab/lqaf212)**

Cabello-Aguilar S et al. · *NAR genomics and bioinformatics* · 2026.

MobiCT 将 UMI 处理、比对和变异检测整合为可复现流程，针对血浆低频变异。它用于指导外部 UMI 工作流选择及来源检查，不能补回汇总变异表中缺失的 UMI 注释。

[DOI](https://doi.org/10.1093/nargab/lqaf212) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41503160/)

<a id="b072-zh"></a>

**B072. [Tracking clonal evolution during treatment in ovarian cancer using cell-free DNA](https://doi.org/10.1038/s41586-025-09580-0)**

Williams MJ et al. · *Nature* · 2025.

CloneSeq-SV 将肿瘤单细胞基因组参考与连续血浆中克隆特异结构变异测量结合，重建治疗相关的克隆变化。它用于指导纵向克隆分析的证据要求；任意血浆 VAF 变化本身不能确定可信的肿瘤系统发育关系。

[DOI](https://doi.org/10.1038/s41586-025-09580-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41034582/)

<a id="b073-zh"></a>

**B073. [Ultrasensitive Detection and Monitoring of Circulating Tumor DNA Using Structural Variants in Early-Stage Breast Cancer](https://doi.org/10.1158/1078-0432.ccr-24-3472)**

Elliott MJ et al. · *Clinical cancer research : an official journal of the American Association for Cancer Research* · 2025.

作者回顾性评估肿瘤知情的结构变异断点，用于早期乳腺癌的连续 ctDNA 检测。它用于指导 SV 专属检测与纵向解释；前瞻性治疗获益试验仍与分析及预后证据属于不同层面。

[DOI](https://doi.org/10.1158/1078-0432.ccr-24-3472) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39785866/)

<a id="b074-zh"></a>

**B074. [Benchmarking UMI-aware and standard variant callers for low frequency ctDNA variant detection](https://doi.org/10.1186/s12864-024-10737-w)**

Maruzani R et al. · *BMC genomics* · 2024.

研究比较了四种常规和两种 UMI 感知变异检测工具，显示它们在低频 ctDNA 检测中的灵敏度与特异度取舍不同。该研究为工具选择和误差评估提供依据，但合成 UMI 实验不能替代目标实验体系和真实分子标签的验证。

[DOI](https://doi.org/10.1186/s12864-024-10737-w) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39227777/)

<a id="b075-zh"></a>

**B075. [Ultrasensitive plasma-based monitoring of tumor burden using machine-learning-guided signal enrichment](https://doi.org/10.1038/s41591-024-03040-4)**

Widman AJ et al. · *Nature medicine* · 2024.

MRD-EDGE 将学习得到的信号增强与全基因组变异和拷贝数信息结合，改善低信号肿瘤负荷监测。它用于指导误差背景及多模态 MRD 设计；通用变异表并不包含训练好的增强模型或原始读段证据。

[DOI](https://doi.org/10.1038/s41591-024-03040-4) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/38877116/)

<a id="b076-zh"></a>

**B076. [DREAMS: deep read-level error model for sequencing data applied to low-frequency variant calling and circulating tumor DNA detection](https://doi.org/10.1186/s13059-023-02920-1)**

Christensen MH et al. · *Genome biology* · 2023.

DREAMS 学习读段位置特异的测序错误概率，并将其用于统计变异和癌症信号模型。它支持本系统登记化的背景误差与 SNV 研究路线，要求匹配检测参考以及隔离的训练和验证输入。

[DOI](https://doi.org/10.1186/s13059-023-02920-1) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37121998/)

<a id="b077-zh"></a>

**B077. [Massively parallel enrichment of low-frequency alleles enables duplex sequencing at low depth](https://doi.org/10.1038/s41551-022-00855-9)**

Gydush G et al. · *Nature biomedical engineering* · 2022.

MAESTRO 将突变富集与双链测序结合，以较少的每位点读段追踪数千个低频变异，并展示了乳腺癌残留病灶监测的应用。它为突变追踪实验设计提供参考，但依赖专门的富集实验流程，普通测序数据不能因此获得同等性能。

[DOI](https://doi.org/10.1038/s41551-022-00855-9) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/35301450/)

<a id="b078-zh"></a>

**B078. [Enhanced detection of minimal residual disease by targeted sequencing of phased variants in circulating tumor DNA](https://doi.org/10.1038/s41587-021-00981-w)**

Kurtz DM et al. · *Nature biotechnology* · 2021.

PhasED-seq 利用同一 DNA 片段上的多个连锁突变提高极低水平 ctDNA 的检出能力，主要研究 B 细胞淋巴瘤，并展示了实体瘤应用。它为高灵敏残留病灶检测设计提供参考，但检出限取决于适用的连锁变异、输入分子数量和具体实验体系。

[DOI](https://doi.org/10.1038/s41587-021-00981-w) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/34294911/)

<a id="b079-zh"></a>

**B079. [ctDNA monitoring using patient-specific sequencing and integration of variant reads](https://doi.org/10.1126/scitranslmed.aaz8084)**

Wan JCM et al. · *Science translational medicine* · 2020.

INVAR 汇聚多个患者特异突变的读段，结合误差抑制和 ctDNA 特征富集，并根据有效读段估计检出限。它为个体化癌症监测分析提供参考，但灵敏度依赖可用的肿瘤突变列表、分子输入量与测序覆盖。

[DOI](https://doi.org/10.1126/scitranslmed.aaz8084) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32554709/)

<a id="b080-zh"></a>

**B080. [Genome-wide cell-free DNA mutational integration enables ultra-sensitive cancer monitoring](https://doi.org/10.1038/s41591-020-0915-3)**

Zviran A et al. · *Nature medicine* · 2020.

该研究整合 cfDNA 全基因组测序中的体细胞突变信号，以追踪低负荷肿瘤并研究术后残留病灶。它为汇聚大量微弱突变信号提供思路，但所报告的灵敏度依赖肿瘤信息、测序条件和样本输入分子数量。

[DOI](https://doi.org/10.1038/s41591-020-0915-3) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32483360/)

<a id="b081-zh"></a>

**B081. [Integrating genomic features for non-invasive early lung cancer detection](https://doi.org/10.1038/s41586-020-2140-0)**

Chabon JJ et al. · *Nature* · 2020.

Lung-CLiP 将 cfDNA 分子特征与改进深测序结合，说明克隆性造血及风险匹配对照对早期肺癌研究的重要性。它用于指导背景来源检查和队列设计，避免将所有血浆体细胞变异认定为肿瘤来源。

[DOI](https://doi.org/10.1038/s41586-020-2140-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32269342/)

<a id="b082-zh"></a>

**B082. [High-intensity sequencing reveals the sources of plasma circulating cell-free DNA variants](https://doi.org/10.1038/s41591-019-0652-7)**

Razavi P et al. · *Nature medicine* · 2019.

该研究对血浆、配对白细胞和肿瘤组织进行高深度测序，发现癌症患者和对照的许多血浆变异符合克隆性造血特征。它支持在 ctDNA 解读中排查血细胞来源变异，而不能将每个血浆突变都视为肿瘤来源。

[DOI](https://doi.org/10.1038/s41591-019-0652-7) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/31768066/)

<a id="b083-zh"></a>

**B083. [A review of somatic single nucleotide variant calling algorithms for next-generation sequencing data](https://doi.org/10.1016/j.csbj.2018.01.003)**

Xu C et al. · *Computational and structural biotechnology journal* · 2018.

该综述比较体细胞单核苷酸变异检测工具的模型、输入要求和基准评估方法，包括低频及 UMI 相关方案。它指导依据实验条件选择工具并理解基准结果的不一致性，而不是认定某个工具普遍最优。

[DOI](https://doi.org/10.1016/j.csbj.2018.01.003) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/29552334/)


## 临床 MRD 与多癌种研究

<a id="b084-zh"></a>

**B084. [Post-adjuvant chemotherapy in ctDNA-positive patients with resected colorectal cancer: a randomized phase 3 trial](https://doi.org/10.1038/s41591-026-04428-0)**

Bando H et al. · *Nature medicine* · 2026.

ALTAIR 在影像学尚无病灶、但 ctDNA 提示分子复发的人群中比较曲氟尿苷/替匹嘧啶与安慰剂，未达到主要无病生存终点。它用于约束 MRD 解释：分子复发本身不能证明某种现有提前干预能够改善结局。

[DOI](https://doi.org/10.1038/s41591-026-04428-0) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/42260101/)

<a id="b085-zh"></a>

**B085. [Circulating tumor DNA-guided adjuvant therapy in locally advanced colon cancer: the randomized phase 2/3 DYNAMIC-III trial](https://doi.org/10.1038/s41591-025-04030-w)**

Tie J et al. · *Nature medicine* · 2025.

DYNAMIC-III 随机比较依据术后 ctDNA 调整的 III 期结肠癌治疗策略；降阶治疗未达到非劣效标准，升阶治疗也未改善所报告的无复发生存。它提醒 MRD 指导必须区分预后价值与某项治疗改变能够使患者获益的证据。

[DOI](https://doi.org/10.1038/s41591-025-04030-w) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/41115959/)

<a id="b086-zh"></a>

**B086. [Early Detection of Ovarian Cancer Using Cell-Free DNA Fragmentomes and Protein Biomarkers](https://doi.org/10.1158/2159-8290.cd-24-0393)**

Medina JE et al. · *Cancer discovery* · 2025.

该卵巢癌研究将血浆 cfDNA 片段组与蛋白标志物结合，考察超出单一分析物的检测能力。它用于指导同一受试者的多分析物配对及评价；检测准确性并不等于筛查能够降低死亡率的证据。

[DOI](https://doi.org/10.1158/2159-8290.cd-24-0393) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39345137/)

<a id="b087-zh"></a>

**B087. [ctDNA-based molecular residual disease and survival in resectable colorectal cancer](https://doi.org/10.1038/s41591-024-03254-6)**

Nakamura Y et al. · *Nature medicine* · 2024.

观察性 GALAXY 分析发现，可切除结直肠癌术后 ctDNA 状态及持续清除与复发和生存相关。它用于指导预后及纵向 MRD 讨论，同时保留治疗选择混杂以及与随机治疗获益证据的区别。

[DOI](https://doi.org/10.1038/s41591-024-03254-6) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39284954/)

<a id="b088-zh"></a>

**B088. [Blood-based tests for multicancer early detection (PATHFINDER): a prospective cohort study](https://doi.org/10.1016/s0140-6736(23)01700-2)**

Schrag D et al. · *Lancet (London, England)* · 2023.

PATHFINDER 前瞻性返回多癌种血液检测结果，记录确认阳性信号所需的诊断检查。它用于提醒假阳性负担、诊断确认时间和临床效用边界，并未证明筛查降低死亡率。

[DOI](https://doi.org/10.1016/s0140-6736(23)01700-2) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37805216/)

<a id="b089-zh"></a>

**B089. [Circulating Tumor DNA Analysis Guiding Adjuvant Therapy in Stage II Colon Cancer](https://doi.org/10.1056/nejmoa2200075)**

Tie J et al. · *The New England journal of medicine* · 2022.

DYNAMIC 随机比较 II 期结肠癌管理，在所研究的 ctDNA 指导策略下减少辅助化疗，并达到两年无复发生存的非劣效结果。它用于指导按分期理解临床效用证据，并非适用于所有 ctDNA 阳性患者的通用治疗规则。

[DOI](https://doi.org/10.1056/nejmoa2200075) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/35657320/)

<a id="b090-zh"></a>

**B090. [Feasibility of blood testing combined with PET-CT to screen for cancer and guide intervention](https://doi.org/10.1126/science.abb9601)**

Lennon AM et al. · *Science (New York, N.Y.)* · 2020.

DETECT-A 前瞻性结合多癌种血液检测与确认性 PET-CT，记录检出癌症及假阳性引发的检查。它用于指导分阶段诊断设计和后续负担评价，并未提供筛查死亡率的随机比较。

[DOI](https://doi.org/10.1126/science.abb9601) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32345712/)

<a id="b091-zh"></a>

**B091. [Detection and localization of surgically resectable cancers with a multi-analyte blood test](https://doi.org/10.1126/science.aar3247)**

Cohen JD et al. · *Science (New York, N.Y.)* · 2018.

CancerSEEK 将循环蛋白测量与 cfDNA 变异结合，研究多种可切除癌症的检测和定位。它用于指导多分析物设计及配对要求；病例对照结果并未证明人群筛查获益。

[DOI](https://doi.org/10.1126/science.aar3247) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/29348365/)


## 血浆蛋白组与代谢组

<a id="b092-zh"></a>

**B092. [Recent progress in mass spectrometry-based liquid biopsy for cancer detection and analysis: A comprehensive review](https://doi.org/10.1016/j.trac.2025.118291)**

Lu Y et al. · *TrAC Trends in Analytical Chemistry* · 2025.

该综述介绍基于质谱的液体活检如何研究肿瘤来源蛋白及代谢物，涉及分析灵敏度及与其他方法的整合。它支持血浆蛋白组和代谢组背景指导，并未报告新的独立验证患者分类器。

[DOI](https://doi.org/10.1016/j.trac.2025.118291)

<a id="b093-zh"></a>

**B093. [MSstats Version 4.0: Statistical Analyses of Quantitative Mass Spectrometry-Based Proteomic Experiments with Chromatography-Based Quantification at Scale](https://doi.org/10.1021/acs.jproteome.2c00834)**

Kohler D et al. · *Journal of proteome research* · 2023.

MSstats 4.0 更新定量蛋白组的数据转换、统计模型和计算实现，以适应不同质谱实验设计。它是本系统源派生蛋白统计及设计检查的依据；数值一致性仅适用于明确测试过的分支，不代表完整上游软件的全部功能。

[DOI](https://doi.org/10.1021/acs.jproteome.2c00834) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37018319/)

<a id="b094-zh"></a>

**B094. [Trackable and scalable LC-MS metabolomics data processing using asari](https://doi.org/10.1038/s41467-023-39889-1)**

Li S et al. · *Nature communications* · 2023.

Asari 提出可追踪的数据结构和算法，处理 LC-MS 质量比对、特征检测及定量，并与其他工具比较。它支持本系统原生提取适配器；提取到的 MS1 特征不自动等于已鉴定代谢物。

[DOI](https://doi.org/10.1038/s41467-023-39889-1) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/37433854/)

<a id="b095-zh"></a>

**B095. [Noninvasive detection of any-stage cancer using free glycosaminoglycans](https://doi.org/10.1073/pnas.2115328119)**

Bratulic S et al. · *Proceedings of the National Academy of Sciences of the United States of America* · 2022.

研究测量尿液和血浆游离糖胺聚糖谱，评估其作为多癌种检测代谢信号的作用。它将液体活检研究设计指导扩展至核酸之外，但专属检测和训练模型仍不能与通用代谢物表格等同。

[DOI](https://doi.org/10.1073/pnas.2115328119) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/36469776/)

<a id="b096-zh"></a>

**B096. [Plasma Proteome Profiling to detect and avoid sample-related biases in biomarker studies](https://doi.org/10.15252/emmm.201910427)**

Geyer PE et al. · *EMBO molecular medicine* · 2019.

参考蛋白组与加标实验识别可能伪装为血浆蛋白标志物的血细胞及样本处理贡献。它用于指导蛋白组 QC 和混杂因素审查；仅有蛋白强度并不意味着本系统已实现原文完整标记组合。

[DOI](https://doi.org/10.15252/emmm.201910427) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/31566909/)

<a id="b097-zh"></a>

**B097. [Procedures for large-scale metabolic profiling of serum and plasma using gas chromatography and liquid chromatography coupled to mass spectrometry](https://doi.org/10.1038/nprot.2011.335)**

Dunn WB et al. · *Nature protocols* · 2011.

该实验方案描述血清与血浆 GC-MS、UPLC-MS 代谢组流程，涵盖采集、制备、采集数据、预处理及跨批次质量保证。它为体液代谢组和基于 QC 的 LOESS 漂移校正提供参考，校正必须具备适当的质控设计，不能对所有数据无差别应用。

[DOI](https://doi.org/10.1038/nprot.2011.335) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/21720319/)


## 数字 PCR

<a id="b098-zh"></a>

**B098. [The Digital MIQE Guidelines Update: Minimum Information for Publication of Quantitative Digital PCR Experiments for 2020](https://doi.org/10.1093/clinchem/hvaa125)**

dMIQE Group et al. · *Clinical chemistry* · 2020.

dMIQE2020 更新了数字 PCR 的最低报告建议，涵盖前分析处理、阈值设置及复核结论所需的实验信息。它指导 ddPCR 定量和报告的透明性，但本身不验证某个阈值、实验体系或临床解释。

[DOI](https://doi.org/10.1093/clinchem/hvaa125) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32746458/)

<a id="b099-zh"></a>

**B099. [ddPCRclust: an R package and Shiny app for automated analysis of multiplexed ddPCR data](https://doi.org/10.1093/bioinformatics/bty136)**

Brink BG et al. · *Bioinformatics (Oxford, England)* · 2018.

ddPCRclust 自动聚类和显示 Bio-Rad 多重液滴幅度数据，并与人工分析比较。它支持本系统独立聚类建议；接受用于定量的分区计数前仍须人工复核。

[DOI](https://doi.org/10.1093/bioinformatics/bty136) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/29534153/)


## 多组学与基因组编码器

<a id="b100-zh"></a>

**B100. [Nucleotide Transformer: building and evaluating robust foundation models for human genomics](https://doi.org/10.1038/s41592-024-02523-z)**

Dalla-Torre H et al. · *Nature methods* · 2025.

Nucleotide Transformer 通过大规模预训练学习具有上下文信息的 DNA 序列表示，并评估向基因组预测任务的迁移。它用于支持序列编码器选择，但嵌入表示本身不能证明与检测匹配的液体活检准确性。

[DOI](https://doi.org/10.1038/s41592-024-02523-z) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/39609566/)

<a id="b101-zh"></a>

**B101. [DNABERT-2: Efficient Foundation Model and Benchmark For Multi-Species Genome](https://doi.org/10.48550/arxiv.2306.15006)**

Zhou Z et al. · *ICLR 2024; arXiv version 2* · 2024.

DNABERT-2 使用字节对分词和高效预训练学习多物种基因组表示，并提出基因组分类任务基准。它为可选序列编码器提供依据；基因组基准得分并不等于液体活检临床验证。

[DOI](https://doi.org/10.48550/arxiv.2306.15006)

<a id="b102-zh"></a>

**B102. [MOFA+: a statistical framework for comprehensive integration of multi-modal single-cell data](https://doi.org/10.1186/s13059-020-02015-1)**

Argelaguet R et al. · *Genome biology* · 2020.

MOFA+ 使用概率潜在因子表示多个分子视图和样本组之间共享的变化。它支持本系统限定范围的无监督整合路线，具体似然及保留集推断必须以实际实现契约为准。

[DOI](https://doi.org/10.1186/s13059-020-02015-1) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/32393329/)

<a id="b103-zh"></a>

**B103. [DIABLO: an integrative approach for identifying key molecular drivers from multi-omics assays](https://doi.org/10.1093/bioinformatics/bty1054)**

Singh A et al. · *Bioinformatics (Oxford, England)* · 2019.

DIABLO 在不同组学数据块之间选择相关分子特征，同时学习表型分组的区分。它支持监督式多组学研究和防泄漏评价，要求受试者配对及明确模型配置，使用这些文献时仍需明确配对和验证设计。

[DOI](https://doi.org/10.1093/bioinformatics/bty1054) · [PubMed](https://pubmed.ncbi.nlm.nih.gov/30657866/)

## DIA 蛋白组学

<a id="b104-zh"></a>

**B104. [OpenSWATH enables automated, targeted analysis of data-independent acquisition MS data](https://www.nature.com/articles/nbt.2841)**

Röst HL et al. · *Nature Biotechnology* · 2014.

OpenSWATH 利用检测谱库与色谱证据识别并定量 DIA 肽段信号，并将自动分析与人工色谱图复核进行比较。它为本系统限定格式的 OpenSWATH 结果表转换器提供来源依据；引用该论文不表示 Liquid Agent 已实现完整的上游采集或检索流程。

[DOI](https://doi.org/10.1038/nbt.2841) · [出版方](https://www.nature.com/articles/nbt.2841)

## 软件、规范与来源记录

软件仓库、软件包说明、参考资源和运行要求见[组件与方法](components-and-methods.md)、[方法顾问](liquid-biopsy-methods.md)、[外部工具运行环境](external-tool-runtimes.md)及[专业技能库](../guides/professional-skills.md)。这些互补记录将软件与资源信息和已发表科学证据分别维护。

维护范围：`src/liquidbiopsy_agent/methods/registry.py`、`skills/**/references/evidence.md`、`docs/reference/components-and-methods.md` 和 `docs/reference/upgrade-method-contracts.md`。以上来源新增论文时，应在此添加去重条目、中英文简述及对应 BibTeX 记录。同一出版物的 DOI、PMID 和 PMC 链接归为一项，不按网址重复计数；对明确引用的预印本版本，不应静默替换成后来发表的版本。

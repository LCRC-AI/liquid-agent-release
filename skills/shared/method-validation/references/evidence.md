# Method comparison and evidence notes

Checked: 2026-10-03. V0 guidance. The V0–V4 categories are project-defined from the upgrade plan. Each publication below supports its method, not an automatic promotion of project software or independent liquid-biopsy validity.

## MOFA+

Argelaguet et al., **MOFA+: a statistical framework for comprehensive integration of multi-modal single-cell data**, Genome Biology (2020), DOI [10.1186/s13059-020-02015-1](https://doi.org/10.1186/s13059-020-02015-1), [primary abstract](https://pubmed.ncbi.nlm.nih.gov/32393329/), [Python source](https://github.com/bioFAM/mofapy2).

Unsupervised multi-view/multi-group factor-method evidence with biological examples; cells, views and groups are not independent clinical patients. Relevant comparisons include model objective, reconstruction and aligned latent subspaces. It does not supply a supervised screening classifier or prove liquid-biopsy performance. Access: original abstract and publisher summary inspected; complete supplements/reference arrays and repository internals not reviewed. Exact example files, version and license require a resource manifest before reproduction.

## DIABLO

Singh et al., **DIABLO: an integrative approach for identifying key molecular drivers from multi-omics assays**, Bioinformatics (2019), DOI [10.1093/bioinformatics/bty1054](https://doi.org/10.1093/bioinformatics/bty1054), [primary abstract](https://pubmed.ncbi.nlm.nih.gov/30657866/), [mixOmics source](https://github.com/mixOmicsTeam/mixOmics).

Supervised multi-block sparse PLS-discriminant method with simulation/biological benchmarks; view counts do not enlarge sample counts. Labels and tuning distinguish it from MOFA; subject pairing and training-only selection are prerequisites. No clinical intervention endpoint is implied. Access: primary abstract and bibliographic metadata inspected, not all numerical supplements. Original R code supplies a possible reference, not an authorized R wrapper or an already validated Python port.

## MSstats 4.0

Kohler et al., **MSstats Version 4.0: Statistical Analyses of Quantitative Mass Spectrometry-Based Proteomic Experiments with Chromatography-Based Quantification at Scale**, Journal of Proteome Research (2023), DOI [10.1021/acs.jproteome.2c00834](https://doi.org/10.1021/acs.jproteome.2c00834), [primary abstract](https://pubmed.ncbi.nlm.nih.gov/37018319/), [manuscript/data-entry tables](https://pmc.ncbi.nlm.nih.gov/articles/PMC10629259/).

Statistical-method benchmarks include known mixtures and biological designs with feature-level quantification. Feature/peptide/protein hierarchy, subject/design linkage, censoring, transformation and contrast definitions determine valid reference comparison. Mixtures may establish numerical agreement, not plasma screening or clinical sensitivity. Access: original abstract/figure descriptions inspected; complete intermediate outputs and repository code not read. RMSV000000249.2/250.2 and later paired/time-course entries are acquisition candidates, not verified local oracle files. Code/data rights and versions must be recorded separately.

## DREAMS

Christensen et al., **DREAMS: deep read-level error model for sequencing data applied to low-frequency variant calling and circulating tumor DNA detection**, Genome Biology (2023), DOI [10.1186/s13059-023-02920-1](https://doi.org/10.1186/s13059-023-02920-1), [primary article](https://pmc.ncbi.nlm.nih.gov/articles/PMC10150536/), [author source](https://github.com/JakobSkouPedersenLab/dreams).

Read-position/genomic-context error modeling and downstream calling/detection research used matched tumour/plasma sequencing from 85 CRC patients. Reads, positions and molecule families are not independent patients or independent repeated evidence by default. The published R implementation and assay-specific study performance are separate from a new Python/PyTorch migration. Access: original abstract and selected method/discussion excerpts inspected; source internals, complete supplements and patient payload not reviewed. The upgrade brief records GPL-3.0 source and controlled original cohort access; exact model/file conditions still need manifest checks. Mini BAM/model fixtures support staged numerical/engineering checks, not independent MRD sensitivity reproduction.

## Model transfers and unavailable inputs

Use `analysis-strategy`'s source notes for Exai-1, GeneLLM and Fragle representation/weight/access conditions; use `mrd-assay-design` for source-specific MRD restrictions. A claimed paper license cannot resolve a conflicting archive/file license without verification. Patient overlap, original training membership and accessible independent labels need positive evidence. A synthetic failure-case fixture validates a contract response; it cannot replace author reference outputs or a real external cohort.

# Platelet RNA evidence notes

Checked: 2026-10-03. V0 guidance. Published proof-of-principle/classification results are not validation of a new dataset or a deployed classifier.

## Initial TEP study

Best et al., **RNA-Seq of Tumor-Educated Platelets Enables Blood-Based Pan-Cancer, Multiclass, and Molecular Pathway Cancer Diagnostics**, Cancer Cell (2015), DOI [10.1016/j.ccell.2015.09.018](https://doi.org/10.1016/j.ccell.2015.09.018), [primary article](https://pmc.ncbi.nlm.nih.gov/articles/PMC4644263/).

Evidence: case/control platelet RNA study with 228 cancer patients and 55 healthy donors; reported training/validation sets are not separate additional people to add to this total. The material is isolated platelet RNA, with gene/splicing-related signals, not generic plasma cfRNA. Local platform, purity, handling and stage-spectrum differences require review before performance transfer. Access: full-text summary and relevant cohort/table/feature passages inspected, not complete supplements or raw data. [GSE68086](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE68086) is the linked dataset target; actual files/rights/metadata still need resource verification.

## Swarm-based NSCLC study

Best et al., **Swarm Intelligence-Enhanced Detection of Non-Small-Cell Lung Cancer Using Tumor-Educated Platelets**, Cancer Cell (2017), DOI [10.1016/j.ccell.2017.07.004](https://doi.org/10.1016/j.ccell.2017.07.004), [primary abstract](https://pubmed.ncbi.nlm.nih.gov/28810146/).

Evidence: platelet RNA panel optimization/classification, with 779 libraries and separate early/late validation analyses reported. Libraries are not automatically independent patients; patient and recruitment overlap must be established from metadata before local evaluation. The method's feature search does not justify searching held-out subjects or copying published cutoffs. Access: original abstract and figure captions inspected; the PMC full-text attempt encountered a browser challenge, supplements/code not reviewed. [GSE89843](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE89843) processed data should be obtained with patient/batch/preparation fields before specific validation claims.

## Routing and implementation limit

GSE160314 is CTC material and is a negative routing case, not a TEP validation resource. Processed matrices can support declared intake/study-design checks; raw splice evidence requires actual reads and a separately validated processing path. The early classifiers are evidence, not a second default black-box tool.

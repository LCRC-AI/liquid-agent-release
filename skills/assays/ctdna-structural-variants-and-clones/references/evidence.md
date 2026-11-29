# SV and clone-tracking evidence

Checked: 2026-10-03. V0 guidance. Patients, single cells, breakpoints and repeated plasma draws are different counting units. Sources do not provide a verified local reconstruction engine.

## CloneSeq-SV

**Tracking clonal evolution during treatment in ovarian cancer using cell-free DNA**, Nature (2025), DOI [10.1038/s41586-025-09580-0](https://doi.org/10.1038/s41586-025-09580-0), [primary article](https://www.nature.com/articles/s41586-025-09580-0).

Longitudinal method/research evidence: 24 patients and 21,916 tumour single cells, not 21,916 independent patients. Single-cell genomic clone references inform clone-specific breakpoint duplex assays; copy-number/ploidy and normal admixture affect interpretation. It does not justify phylogeny from arbitrary plasma VAFs or demonstrate randomized intervention benefit. Access: original methods, results and data/code-availability passages inspected; complete supplement not reviewed. [Author figure code](https://github.com/shahcompbio/spectrum_cfdna_figures), [nucleo](https://github.com/msk-access/nucleo) and [HMMclone](https://github.com/shahcompbio/HMMclone) are provenance links, not installed tools. Raw data: controlled dbGaP phs002857.v3.p1; processed resources: Synapse syn66399325. Credentials, file access and applicable licenses require separate verification.

## Early-stage breast cancer SV monitoring

**Ultrasensitive Detection and Monitoring of Circulating Tumor DNA Using Structural Variants in Early-Stage Breast Cancer**, Clinical Cancer Research (2025), [primary abstract](https://pubmed.ncbi.nlm.nih.gov/39785866/), [manuscript](https://pmc.ncbi.nlm.nih.gov/articles/PMC11994999/).

Retrospective detection/prognostic research: 100 early-stage breast-cancer patients receiving neoadjuvant systemic therapy, with 568 timepoints. Tumour-informed SV assays can track distinctive breakpoints; repeated samples remain nested in participants. This study is not a randomized ctDNA-directed treatment comparison. No prespecified interventional efficacy endpoint or achieved treatment-benefit conclusion is asserted. Access: original abstract and analytical-validation/discussion excerpts inspected; full supplement/protocol not reviewed. Assay-specific input-dependent analytical sensitivity cannot be transferred to ordinary sequencing counts. Individual assay designs, raw patient records and software rights were not acquired; article availability is not an implementation/resource license.

## Intake and validation examples

A small synthetic breakend table can expose reciprocal duplicates, incompatible builds, missing baseline assignments and missing target coverage. It tests scientific-contract reasoning, not clinical sensitivity or clone accuracy. Ordinary MSK-ACCESS SNV/indel tables and CNV segments are useful material-mismatch controls, not substitutes for real patient-specific SV validation.

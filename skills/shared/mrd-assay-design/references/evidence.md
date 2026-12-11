# MRD assay-design evidence notes

Checked: 2026-10-03. V0 guidance. Each source supports an assay-specific distinction; none validates the current files or grants access/execution rights. The independent unit is the patient/donor, not each locus, repeated specimen, molecule or synthetic dilution replicate. No universal sensitivity is copied into product claims.

## INVAR

Wan et al., **ctDNA monitoring using patient-specific sequencing and integration of variant reads**, Science Translational Medicine (2020), DOI [10.1126/scitranslmed.aaz8084](https://doi.org/10.1126/scitranslmed.aaz8084); [author institutional record](https://www.repository.cam.ac.uk/items/0773edec-652c-41ac-8835-3c5b6a1b0f40).

Method/monitoring evidence: 176 plasma specimens from 105 patients across several cancers. Integration uses tumour-genotyped patient-specific loci and error/signal handling. Per-sample informative evidence and input constrain detectability; generic read counts cannot reproduce the assay. Access: author-deposited abstract and metadata inspected; accepted manuscript, supplements, code and patient payload not reviewed.

## PhasED-seq

Kurtz et al., **Enhanced detection of minimal residual disease by targeted sequencing of phased variants in circulating tumor DNA**, Nature Biotechnology (2021), DOI [10.1038/s41587-021-00981-w](https://www.nature.com/articles/s41587-021-00981-w).

Assay-method/clinical research: the abstract distinguishes 678 specimens from 213 B-cell-lymphoma participants and a separate tumour-genome discovery set. The increment is linked somatic variants within individual fragments; unrelated variant calls cannot establish phase. Access: publisher abstract/figure captions and data/code-availability sections inspected, not full methods/supplements. Academic software/source-request conditions require a separate rights check; no software acquisition is implied here.

## MAESTRO

Gydush et al., **Massively parallel enrichment of low-frequency alleles enables duplex sequencing at low depth**, Nature Biomedical Engineering (2022), DOI [10.1038/s41551-022-00855-9](https://www.nature.com/articles/s41551-022-00855-9).

Assay-method evidence includes cell-line experiments and breast-tumour/plasma work from 16 patients. Mutation-selective enrichment and duplex evidence are experimental conditions, not operations recoverable from ordinary VCFs. Access: publisher abstract and data/code-availability sections inspected; full methods/supplements not reviewed. [Official probe designer](https://github.com/broadinstitute/MAESTRO-probe_designer) is a distinct code component; controlled sequencing DUOS-000135 is not public patient-data authorization.

## MRD-EDGE

Widman et al., **Ultrasensitive plasma-based monitoring of tumor burden using machine learning-guided signal enrichment**, Nature Medicine (2024), DOI [10.1038/s41591-024-03040-4](https://doi.org/10.1038/s41591-024-03040-4), [primary manuscript](https://pmc.ncbi.nlm.nih.gov/articles/PMC7616143/).

Genome-wide learning/monitoring research across clinical settings, not a randomized treatment-effect test. Patient and serial-specimen denominators must be resolved per study analysis; no pooled independent count is asserted in this bounded review. Access: manuscript metadata and code-availability section inspected; complete methods and cohort accounting not reviewed. Code/models require an academic non-commercial request through Cornell licensing, not unrestricted execution or redistribution.

## MRDetect

Zviran et al., **Genome-wide cell-free DNA mutational integration enables ultra-sensitive cancer monitoring**, Nature Medicine (2020), DOI [10.1038/s41591-020-0915-3](https://www.nature.com/articles/s41591-020-0915-3).

Method/monitoring background: genome-wide patient-specific signal integration addresses low input and sparse mutation support; multiple cancer/specimen settings are not one transferable clinical validation population. Access: publisher abstract and data/code-availability sections inspected, not full methods/supplements. EGA EGAS00001004406 and non-commercial licensing have separate conditions. This is historical context, not a new executable package.

## Resource and test boundaries

MSK-ACCESS variant tables can test declared fields, not UMI/duplex/phase recovery. Synthetic molecule sampling checks assumptions/software only; ordinary Ion Torrent reads are an assay-mismatch counterexample. Required original assay data, backgrounds and references must be recorded as missing when unavailable. New analytical calculations require an explicit formula, units and numerical tests; this guidance creates no calculation tool.

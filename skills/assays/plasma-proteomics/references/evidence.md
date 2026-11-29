# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [ProteomeXchange guidelines](https://www.proteomexchange.org/docs/guidelines_px.pdf): Proteomics data submissions distinguish raw spectra from identification and quantification evidence.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

### C14: Plasma Proteome Profiling to detect and avoid sample-related biases in biomarker studies
- Source: [Plasma Proteome Profiling to detect and avoid sample-related biases in biomarker studies](https://doi.org/10.15252/emmm.201910427); PMID [31566909](https://pubmed.ncbi.nlm.nih.gov/31566909/). Year: 2019. Checked: 2026-10-03.
- Evidence/unit: Deep blood-component references from 20 individuals; serum/plasma contrasts include repeated aliquots from 4 individuals, not 144 independent patients.
- Increment and limit: Erythrocyte/platelet/coagulation panels can expose handling bias. Complete Table EV2 ID mapping and coverage are required; platform-specific thresholds cannot be transferred automatically.
- Actual access: Indexed abstract and selected full-text marker/coagulation paragraphs read through PMC6835559 XML; complete supplement/payload not obtained. See PXD011749.
- Selected primary text: [Europe PMC full-text XML](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC6835559/fullTextXML); [PXD011749](https://www.ebi.ac.uk/pride/archive/projects/PXD011749). Marker examples remain distinct from an implemented complete panel.

- C13 provenance is maintained in `load_skill("default:extracellular-vesicles", reference="references/evidence.md")`; do not claim a separate full-paper review or copy the specialist as a forced ancestor.

D5 planning source: [MSstats 4.0](https://doi.org/10.1021/acs.jproteome.2c00834), [author benchmark article](https://pmc.ncbi.nlm.nih.gov/articles/PMC10629259/), with separate DDA/DIA and later paired/time-course scopes. Original formula/code/oracle comparison remains a tool implementation deliverable, not a result of this guidance update.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

## 2026-11-10 affinity-scale and normalization notes

- [Olink official NPX FAQ](https://olink.com/knowledge/faq?query=npx): NPX is a relative log2 unit calculated per assay; a one-unit difference corresponds to a twofold relative change for that assay. Valid negative values remain usable. Official FAQ text inspected. Declare existing NPX as `log_abundance`; do not log again, interpret it as molar concentration, compare absolute NPX across assays, or send it to RNA count inference. Across projects, retain actual normalization and suitable overlapping bridge samples; recommendations depend on panels/project design rather than a universal bridge-sample number.
- [SomaScan v4.0/v4.1 Data Standardization, official technical note](https://somalogic.com/wp-content/uploads/2022/07/SL00000442_Rev4_2021-07_-SomaScan-v4.0-and-v4.1-Data-Standardization.pdf): distinguishes hybridization normalization, plate scaling, calibration and ANML reference normalization. Selected indexed technical-note text inspected, not an implementation or exhaustive revision audit. Preserve assay/version, matrix/reference, RFU/transform and pre/post-ANML state rather than treating every delivered table as the same scale.
- [Bahai et al., Comparison of high-throughput plasma proteomic platforms in a multi-ethnic Asian cohort, Genome Biology (2026)](https://doi.org/10.1186/s13059-026-04246-0): the published abstract reports limited overlap/modest cross-platform correlations and attenuation of some biological associations after SomaScan ANML. Publisher abstract/accepted-article metadata inspected; full numeric comparisons/supplements were not reproduced. It supports analyte/version mapping and study-specific normalization sensitivity checks, not a blanket claim that ANML is unsuitable or that cross-platform validation is impossible.

## 2026-11-10 bead-enrichment sample-quality extension

[Korff et al., Pre-analytical drivers of bias in bead-enriched plasma proteomics, EMBO Molecular Medicine (2025)](https://doi.org/10.1038/s44321-025-00309-0), [original-paper PDF](https://d-nb.info/1385208570/34): experiments compared three bead-based workflows, neat plasma and a precipitation workflow with defined cellular spike-ins. Platelet/PBMC contamination can markedly inflate detected protein numbers in susceptible workflows; bead/buffer chemistry, centrifugation and anticoagulants matter. Original abstract and study-overview passages inspected, not the complete supplementary datasets or a local numerical reproduction. This extends, rather than replaces, the 2019 quality-panel evidence. It does not establish identical effects for every bead product, universal contamination cutoffs, or a new contamination-scoring engine.

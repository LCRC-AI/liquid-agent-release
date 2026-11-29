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

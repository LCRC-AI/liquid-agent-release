# Biofluid evidence and access notes

Checked: 2026-10-03. V0 context guidance. These studies motivate specimen-specific interpretation, not a common diagnostic model.

## M-PACT

**M-PACT leverages cell-free DNA methylomes to achieve robust classification of pediatric brain tumors**, Nature Cancer (2026), DOI [10.1038/s43018-026-01115-4](https://doi.org/10.1038/s43018-026-01115-4), [primary article](https://www.nature.com/articles/s43018-026-01115-4).

CSF molecular-classification research with low-input methylomes and CNS/nonmalignant donor cohorts. Reported discovery/benchmark/validation sets must be traced to unique subjects before counting independent patients; tissue reference samples are not CSF donors. The model's reference, fluid and pediatric population differ from generic plasma studies. It is not a randomized treatment-effect trial; no interventional comparator or treatment-benefit endpoint is inferred. Access: original abstract, cohort/results and code/data-availability excerpts inspected, not the entire supplement. GSE292312 includes reference arrays; controlled sequencing is EGAS50000001365. [Author source](https://github.com/kylessmith) and [Zenodo 15091136](https://zenodo.org/records/15091136) are resource leads; exact files, model rights and reproducible local inputs remain to be verified.

## Matched urine and plasma cfRNA

**Urine Cell-Free RNA vs Plasma Cell-Free RNA for Monitoring of Kidney Injury and Immune Complications**, Clinical Chemistry (2025), DOI [10.1093/clinchem/hvaf082](https://doi.org/10.1093/clinchem/hvaf082), [primary abstract](https://pubmed.ncbi.nlm.nih.gov/40796157/), [publisher](https://academic.oup.com/clinchem/article/71/10/1058/8231733).

Comparative biomarker research: 24 hematopoietic stem-cell transplant recipients, 46 immune-checkpoint inhibitor recipients and five healthy participants, with 297 urine/plasma samples. Samples are nested within people. Fluid-specific RNA sources support distinct monitoring interpretations; this is not cancer-screening or universal model-transfer validation. No randomized efficacy endpoint/comparator is asserted. Access: primary abstract and article metadata inspected; full methods/supplements not reviewed. GSE261018 is an upgrade-plan acquisition candidate; its exact sample manifest and files have not been validated here. No private records or controlled-access applications were obtained.

## Local/semantic checks

Use confirmed plasma/serum labels only after inspecting GSE210775 metadata. Synthetic paired-fluid tables may test patient duplication, time mismatch, fluid-specific normalization and unsupported threshold transfer. They do not validate M-PACT, urine cancer classification or independent clinical performance. Keep accessions, source cohort and patient overlap in any later resource manifest.

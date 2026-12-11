# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [Shen et al., 2018](https://www.nature.com/articles/s41586-018-0703-0): cfMeDIP-seq research uses plasma methylome enrichment for cancer detection/classification, not direct per- CpG fraction measurement.
- [cfMeDIP-seq library protocol](https://www.nature.com/articles/s41596-019-0202-2): Low-input preparation and filler DNA distinguish this protocol from generic methylation sequencing.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

### C5: A pan-cancer compendium of 1,294 plasma cell-free DNA methylomes and fragmentomes enabling multicancer detection
- Source: [A pan-cancer compendium of 1,294 plasma cell-free DNA methylomes and fragmentomes enabling multicancer detection](https://doi.org/10.1038/s43018-026-01116-3); PMID [41714824](https://pubmed.ncbi.nlm.nih.gov/41714824/). Year: 2026. Checked: 2026-10-03.
- Evidence/unit: 1,074 profiles across 9 studies and 220 independent validation samples; 1,294 samples are not automatically 1,294 distinct patients.
- Increment and limit: Uniform processing and source/biological confounding need audit; duplicate accessions/mirrors do not create independent evidence.
- Actual access: Full indexed abstract/bibliographic record only; individual-patient overlap, raw payload and full workflow not inspected.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

## 2026-11-10 enrichment bias and modification specificity

- Wilson et al., [Sensitive and reproducible cell-free methylome quantification with synthetic spike-in controls](https://pmc.ncbi.nlm.nih.gov/articles/PMC9499995/), Cell Reports Methods (2022), DOI [10.1016/j.crmeth.2022.100294](https://doi.org/10.1016/j.crmeth.2022.100294): the controls vary fragment length, GC and CpG fraction; experiment-specific regression supports calibrated methylated-DNA quantities and bias adjustment. Depth normalization or one scale factor does not implement that feature-dependent model. Actual access: retrieved summary, control-design results and relevant quantification-model passages; not a complete supplement/code review or this project's numerical reproduction.
- [Song et al., 5-Hydroxymethylcytosine signatures in cell-free DNA provide information about tumor types and stages](https://www.nature.com/articles/cr2017106), Cell Research (2017), DOI [10.1038/cr.2017.106](https://doi.org/10.1038/cr.2017.106): the adapted hMe-Seal method selectively labels/captures 5hmC-containing fragments. Its readout is not a 5mC cfMeDIP measurement or per-CpG methylation percentage. Actual access: retrieved selective-labeling and low-input method passages; not full protocol/clinical performance verification.

The current local enrichment subset provides interval/region summaries and optional supplied per-sample scale factors. It does not fit the cited spike-in GC/CpG/length model. Review fragment features in the context of enrichment and size selection; genuine fragment inputs alone do not establish compatibility with an unbiased-WGS classifier. This guidance does not add a new enrichment, normalization or 5hmC engine.

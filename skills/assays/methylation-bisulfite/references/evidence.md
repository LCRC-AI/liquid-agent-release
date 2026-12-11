# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [Bismark methylation extraction](https://felixkrueger.github.io/Bismark/usage/methylation-extraction/): Coverage and cytosine outputs retain counts and context; inspect format and coordinate conventions.
- [Moss et al., 2018](https://www.nature.com/articles/s41467-018-07466-6): Cell-type methylation atlases enable research deconvolution under a defined reference mixture model.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-10-03 upgrade source notes

This update adds the named inference/input boundaries to earlier general guidance. It does not register an executable method or claim validation of the attached cohort. Actual read scopes below are narrower than full-paper or supplement review.

### C6: Multimodal cell-free DNA whole-genome TAPS is sensitive and reveals specific cancer signals
- Source: [Multimodal cell-free DNA whole-genome TAPS is sensitive and reveals specific cancer signals](https://doi.org/10.1038/s41467-024-55428-y); PMID [39779727](https://pubmed.ncbi.nlm.nih.gov/39779727/). Year: 2025. Checked: 2026-10-03.
- Evidence/unit: Symptomatic diagnostic-accuracy study using deep 80x whole-genome TAPS; matched tumors serve validation rather than guiding the assay.
- Increment and limit: TAPS preserves a distinct multimodal chemistry/genetic interpretation; deep-library performance cannot be assigned to arbitrary shallow WGBS.
- Actual access: Full indexed abstract/bibliographic record only; conversion decoder and underlying cohort not inspected.

### C7: Methyl- CODEC enables simultaneous methylation and duplex sequencing
- Source: [Methyl- CODEC enables simultaneous methylation and duplex sequencing](https://doi.org/10.1093/nar/gkaf482); PMID [40464685](https://pubmed.ncbi.nlm.nih.gov/40464685/). Year: 2025. Checked: 2026-10-03.
- Evidence/unit: Library-method comparison; abstract does not establish a plasma cancer-screening cohort.
- Increment and limit: Linked strands plus conversion-resistant bases distinguish original sequence from conversion; ordinary VCF lacks that experimental identity.
- Actual access: Full indexed abstract/bibliographic record only; raw strand decoder, supplements and assay fixtures not inspected.

Per-file code, data, weight and reference rights must be assessed independently before reuse or redistribution. An accessible abstract or landing page does not establish a downloaded or validated payload.

## 2026-11-10 representation, atlas and chemistry

- [Moss et al. (2018)](https://www.nature.com/articles/s41467-018-07466-6) built a reference of 25 tissues/cell types using array measurements and atlas-based mixture fitting. Retain it as a compatible ratio-based baseline, not the universal reference for every sequencing representation. Actual access in this review: retrieved abstract and atlas construction descriptions.
- [Loyfer et al., A DNA methylation atlas of normal human cell types](https://www.nature.com/articles/s41586-022-05580-6), Nature (2023), DOI [10.1038/s41586-022-05580-6](https://doi.org/10.1038/s41586-022-05580-6): 205 methylomes support 39 cell-type groups; finer primary cell types are grouped in the analysis. Its UXM representation classifies multi-CpG fragments as mostly unmethylated/mixed/methylated and fits mixtures from marker-level fragment proportions. Actual access: retrieved abstract, atlas construction and UXM methods passages; not complete supplements or a newly acquired atlas resource.
- [Caggiano et al., Comprehensive cell type decomposition of circulating cell-free DNA with CelFiE](https://www.nature.com/articles/s41467-021-22901-x), Nature Communications (2021), DOI [10.1038/s41467-021-22901-x](https://doi.org/10.1038/s41467-021-22901-x): CelFiE uses per-CpG methylated/total counts with an expectation-maximization model, including reference uncertainty and unknown components. It is not itself a within-read haplotype method. [CelFEER](https://academic.oup.com/nargab/article/5/2/lqad048/7188752), NAR Genomics and Bioinformatics (2023), DOI [10.1093/nargab/lqad048](https://doi.org/10.1093/nargab/lqad048), changes the representation to discretized read-level averages across regions. Actual access: retrieved abstract and relevant model/representation passages, not full code or independent performance verification.
- [Liu et al., Bisulfite-free direct detection of 5-methylcytosine and 5-hydroxymethylcytosine at base resolution](https://www.nature.com/articles/s41587-019-0041-2), Nature Biotechnology (2019), DOI [10.1038/s41587-019-0041-2](https://doi.org/10.1038/s41587-019-0041-2): harsh bisulfite treatment degrades DNA; original TAPS reads 5mC and 5hmC together, whereas selective derivatives have different readouts. Neither the chemistry name nor nominal read length establishes unaltered native termini. Actual access: retrieved abstract and selective-conversion descriptions; not a full wet-lab protocol review.

Choose site/region counts, ratio matrices or within-read patterns according to measured data, coverage and the question. Averaging cannot recover lost within-fragment correlations; a new atlas is not automatically compatible with existing markers, genome or chemistry. These source distinctions enrich guidance only. They do not install UXM/CelFiE, add an executable deconvolution branch, validate a cancer score or enable native long-read modification analysis.

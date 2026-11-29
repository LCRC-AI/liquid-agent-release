# Evidence Notes

Reviewed: 2026-09-05. Sources below support the indicated methodological distinctions. Operational checks and tool boundaries are Liquid Agent policy, not claims that these publications validated this implementation.

- [minfi vignette](https://bioconductor.org/packages/release/bioc/vignettes/minfi/inst/doc/minfi.html): The maintained array workflow distinguishes raw intensity objects, preprocessing and methylation representations.

Recheck current documentation and primary literature before making a new clinical or version-dependent claim. Abstract-only access must be disclosed; do not infer unreported methods.

## 2026-11-10 array version and probe semantics

- [Official EPICv2 manifest vignette](https://www.bioconductor.org/packages/release/data/annotation/vignettes/IlluminaHumanMethylationEPICv2manifest/inst/doc/IlluminaHumanMethylationEPICv2manifest.html): minfi can use the EPICv2 manifest and compatible genome annotation, with explicit assignment when needed. EPICv2 Illumina IDs preserve suffixes for replicate probes; suffix removal changes the identifier/aggregation problem. Actual access: manual array/annotation assignment, duplicated-probe and wrong-manifest examples read on 2026-11-10. Do not conclude that minfi cannot process EPICv2 or reuse those exact package versions as permanent defaults.
- [SeSAMe official package documentation](https://bioconductor.org/packages/release/bioc/html/sesame.html) and [maintainer masking notes](https://zhou-lab.github.io/sesame-docs/v1.18/supplemental.html) describe generation-aware preprocessing/QC and masks for problematic mapping, polymorphism and other probe properties. Actual access: official package summary and retrieved masking descriptions on 2026-11-10. SeSAMe is a documented upstream option, not universally preferred, automatically installed or a replacement for assay-specific validation.

Use a declared policy for failed detection, cross-hybridization, SNP-affected and replicate probes, with source and missingness retained. Cell-mixture adjustment requires a reference appropriate to the specimen; whole-blood leukocyte proportions and plasma cfDNA tissue contributions are different quantities. Supplied beta matrices cannot restore missing IDAT, detection statistics or molecular fragments. The current product subset remains processed-beta QC/distributions/heatmap/PCA; these notes do not add IDAT preprocessing, M-value inference or a DMR engine.

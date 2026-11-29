---
name: plasma-metabolomics
description: Assess LC/GC-MS and NMR plasma feature tables with QC drift, blanks, units and metabolite identification confidence.
metadata:
  title: Plasma Metabolomics
  parent: assay-routing
  tier: specialist
  formats: "mzML, mzTab-M, peak/intensity tables, NMR concentration tables"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-10-03"
---

# Plasma Metabolomics

## Intake
Identify platform, ionization mode, polarity, acquisition batch, internal standards, pooled QC, blanks and sample handling. Separate m/z-retention-time features from identified metabolites and absolute concentrations.

## QC
Inspect blank contamination, signal drift, pooled-QC variability, missingness and batch. Adducts/isotopes may produce multiple features for one metabolite; do not report each as an independent biological hit. Detection-limit missingness is not uniformly zero or random.

## Analysis
Declare normalization, transformation, drift correction and imputation policies. Avoid leaking outcomes or held-out data into feature selection/correction. Require a specified database/version and confidence level for metabolite identities; pathway claims are weak when annotations are ambiguous.

## Capability and output
Raw spectral processing needs a matching engine. Without one, offer an explicit supported export and evidence review rather than running genomics tools. Produce feature accounting, QC/abundance distributions and cautiously interpreted associations from actual numeric outputs.

## Available table operations

The explicit `plasma-metabolomics` table contract accepts declared abundance or log-abundance and units. Stage it with `configure_assay`, then inspect compatible QC tasks; execution remains a separate user decision. The local engine renders distributions, missingness, feature profiles and PCA without zero-filling absent peaks. It does not perform blank subtraction, run-order correction or identify compounds from m/z alone. Metabolite identification confidence and raw instrument processing remain separate evidence requirements.

## Ordered QC roles and raw-feature contract

Record system-suitability injections, blanks, pooled QCs, internal standards, technical replicates, injection order, batch, drift and carryover as separate roles (C16). Feature extraction, QC-driven drift correction, missingness, annotation and group inference are distinct stages, not one normalization operation. Fit correction only when QC coverage/order/batches support it; show before/after QC metrics and do not tune correction because disease classification improves. A final intensity matrix does not verify original peak extraction or retention-time alignment.

For an asari-compatible extraction candidate require centroid mzML, polarity, chromatography, sample roles/order and documented parameters. Preserve m/z, RT, stable feature IDs, intensity definition, EIC/mass-track linkage and QC. Do not silently combine positive/negative ion modes or methods; MS1 feature extraction is not MS/MS identification or automatic vendor RAW conversion (D4).

Free glycosaminoglycans/GAGomes are a specific analyte class with composition/amount, units and assay/annotation evidence (C17). Plasma and urine models have different thresholds and domains; load `biofluid-context` before transfer. Generic LC-MS feature names do not establish GAG identity, and a compatible declared feature-table QC is not an implemented GAG assay or author cancer classifier.

## Sources

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

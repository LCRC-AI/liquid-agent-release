---
name: biofluid-context
description: Evaluate specimen-specific handling, origin, background and transfer conditions across plasma, serum, urine and CSF without treating shared molecular types or paired draws as interchangeable cohorts.
metadata:
  title: Biofluid Context
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "biofluid/specimen metadata, paired draw tables, liquid-biopsy matrices and assay reports"
  coverage: "V0 material-context guidance; no universal cross-biofluid classifier or unchanged threshold transfer is supplied. Executable scope depends on the actual assay, inputs, resources and validation."
  updated_at: "2026-10-03"
---

# Biofluid Context

## When to select

Select when sample origin, collection site or a proposed transfer between plasma, serum, urine, CSF or other declared liquid specimens changes the research question. Molecular type and biofluid are separate axes: urine cfRNA and plasma cfRNA share a molecular label but can have different sources and backgrounds.

## Required inputs and unknowns

Confirm fluid, anatomical collection site, collection method, volume, processing delay, cell-removal/fractionation, extraction, storage/freeze-thaw, concentration/dilution and assay/library protocol. Preserve patient, draw/timepoint, aliquot and paired-fluid identities and their spatial relation to disease. Include relevant renal/inflammatory/therapy context when needed, reference population, units, feature/annotation version and endpoint. Do not infer a plasma label from a filename, assume serum equals plasma, or label tissue references as liquid samples.

## Scientific steps

1. Separate specimen differences from assay and representation differences. Match handling, input volume, effective molecules, dilution, contamination/background and reference assumptions before comparing values.
2. Establish actual same-patient/timepoint pairing; retain time differences and sampling selection. Two fluids from one participant are paired observations, not two independent patients.
3. Audit transfer of feature definitions, normalization, background, source references, assay limits, population and endpoint. Use matched controls and independent calibration/validation when required. Changing a biofluid label does not make a plasma model or threshold valid in urine or CSF.
4. Distinguish local/organ-proximal signals from systemic signals; explain possible biological and handling alternatives without assigning tumour origin from proximity alone. A tissue-origin similarity score is not an established liquid-mixture proportion.
5. If the model is not transferable, continue the compatible requested intake/QC/design work and state what evidence a new calibrated model would require. Do not generate unvalidated diagnostic scores.

## Execution and interpretation boundary

This package is V0 context guidance. Inspect actual tools and validated specimen scope before execution; do not manufacture a general all-biofluid classifier. Plasma/serum distinctions in GSE210775 can support declared-input checks, but do not establish urine/CSF performance. GSE261018 and M-PACT resources need verified sample manifests and access status. M-PACT is distinct from GSE275598; tissue methylation references cannot be silently counted as CSF validation cases. Public claims must describe only the inputs/tasks actually validated in this project.

## Deliver and collaborate

Deliver a specimen/assay/representation compatibility table, pairing audit, justified QC and explicit reference/threshold-transfer conditions. Load the relevant assay skill alongside `data-intake`, `cohort-design`, `analysis-strategy` or `method-validation` as needed.

Positive example: compare declared same-patient urine/plasma measurements while preserving fluid-specific preparation and units. Negative example: refuse unchanged plasma-threshold application to urine cfRNA, while offering valid urine intake and design checks.

Read [evidence and resource notes](references/evidence.md).

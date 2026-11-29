---
name: extracellular-vesicles
description: Evaluate blood EV isolation, characterization, particle and cargo measurements using MISEV/MIBlood-EV principles.
metadata:
  title: Blood Extracellular Vesicles
  parent: assay-routing
  tier: specialist
  formats: "particle counts, size distributions, marker tables, EV cargo omics"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-10-03"
---

# Blood Extracellular Vesicles

## Establish specimen and preparation
Record plasma/serum, anticoagulant, collection-to-processing, storage/freeze-thaw, depletion and separation method. Distinguish vesicles from co-isolated non-vesicular particles; a size distribution alone does not establish EV identity.

## Characterization
Review positive/negative evidence, controls, assay sensitivity, normalization and sample-input amount. Do not call every preparation 'exosomes' without evidence of biogenesis. Lipoproteins, platelets and soluble components may confound blood EV assays.

## Cargo analysis
Route cargo sequences, proteins or metabolites to the corresponding specialist while retaining EV preparation as a design factor. Particle count, protein mass and cargo abundance are different denominators. Cross-method comparisons need matched isolation and characterization.

## Deliver
Preparation/QC matrix, particle or cargo distributions with method limits, and clearly qualified conclusions. Characterization guidance is not an installed particle-analysis tool; explain missing capability honestly. Clinical utility requires independent evidence.

## Available table operations

An explicit `extracellular-vesicles` assay contract supports processed cargo count or abundance QC. `configure_assay` stages only declared inputs; it does not authorize computation. The engine produces completeness, distributions and exploratory feature/sample displays. Cargo tables alone cannot verify EV isolation, purity, tumour origin or particle enumeration. Do not use an RNA contrast merely because the cargo table contains integers; a reviewed cargo-specific design is required.

## EVP protein evidence and material-specific transfer

The Cell EVP study combines tissue explant, plasma and other-fluid samples; it is not one plasma-only independent-patient cohort (C13). Distinguish purified EVs, mixed vesicle/particle preparations and bulk plasma proteins. Record separation, enrichment, positive/negative characterization and non-vesicular/lipoprotein/soluble-protein carryover before attributing measured proteins to tumor EV cargo.

An exosome filename without isolation evidence is an unverified source claim, not proof of identity. Compatible processed molecular-table QC may still proceed with that limit. Select `plasma-proteomics` for peptide/protein measurements and keep those denominators separate from EV RNA tables; EV RNA is not protein-statistics input. Cross-biofluid transfers additionally require `biofluid-context`.

## Sources

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

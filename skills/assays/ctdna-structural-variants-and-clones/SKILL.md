---
name: ctdna-structural-variants-and-clones
description: Assess patient-specific structural-variant breakpoints and longitudinal clone evidence while distinguishing support reads, unique molecules, copy-number segments and identifiable clone fractions.
metadata:
  title: ctDNA Structural Variants and Clones
  parent: ctdna-variants
  tier: specialist
  formats: "SV/breakend tables, supporting alignment evidence, clone-reference tables, longitudinal metadata"
  coverage: "V0 scientific guidance and SV input interpretation; no complete tumour single-cell reconstruction or CloneSeq-SV execution pipeline is supplied. Actual compatible tools and resources must be inspected."
  updated_at: "2026-10-03"
---

# ctDNA Structural Variants and Clones

## When to select

Select for patient-specific rearrangements, tumour-informed SV monitoring or clone-specific liquid-biopsy measurements. Distinguish breakpoints from SNV/indel calls and copy-number segments. A VCF suffix or a column called variant does not establish trackable SV evidence.

## Required inputs and unknowns

Confirm specimen/assay, reference build, coordinate convention, breakpoint identifiers, both breakends and orientations, event type and target definitions. Inspect split-read/discordant-pair evidence, alignment/filter rules, UMI/duplex or digital-partition evidence where actually measured, effective molecules, coverage, negative background and assay-specific failure criteria. Preserve patient, tumour baseline, draw, aliquot, assay version and technical-replicate linkage. For clone inference, require reliable tumour or other clone references, breakpoint-to-clone assignment, shared markers, copy-number/ploidy and tumour-fraction assumptions. Record missing conditions instead of reconstructing them from ordinary MAF or CNV tables.

## Scientific steps

1. Verify actual SV fields and reference consistency. Normalize duplicate representations carefully: reciprocal breakends and repeated records can describe one event, not independent molecular evidence. Retain ambiguous mappings and excluded targets in the audit.
2. Separate raw support reads, deduplicated or duplex molecules, calibrated detection values and digital-PCR partition estimates. Capture efficiency, target copy number and correlated markers differ; read support is not a clone percentage.
3. Establish each breakpoint's measurable, not detected, detected or QC-failed status. Missing coverage is not absence of the clone. Ordinary SNV/CNV summaries cannot be substituted for patient-specific breakpoint measurements.
4. Use a clone model only when the reference supports identifiable assignments. Shared/absent markers, altered copy number and unknown normal admixture can make clone fractions non-identifiable. A full phylogeny is not justified by a few unrelated VAFs.
5. For longitudinal output, state absolute burden versus relative fraction, denominator, uncertainty, date/treatment context and assay changes. Preserve within-patient repeated measurements; more timepoints do not add independent patients. A prognostic signal does not establish benefit from a treatment change.

## Execution and interpretation boundary

This skill supplies V0 guidance and metadata recognition. Read `inspect_workspace` and the current method catalog; run only compatible ready tools within the user's authorization. Do not invent task keys or route unsupported SV reconstruction through a general variant, copy-number or sequence encoder. The original CloneSeq-SV chain includes specific tumour clone references and duplex measurements; installing a repository or reading a publication does not supply those conditions or validate that chain here.

## Deliver and collaborate

Deliver a breakpoint/reference compatibility summary, per-target evaluability, explicit clone identifiability limits and any supported longitudinal measurement. Collaborate with `mrd-assay-design`, `mrd-longitudinal-interpretation`, `copy-number`, `cohort-design` and `method-validation` as required, not all assay packages.

Positive example: review patient-specific breakends, validated baseline assignments and negative controls to explain what a clone-frequency table measures. Negative example: reject a request to generate a clone tree from ordinary MAF/CNV summaries; offer field inspection and missing-reference guidance without fabricating fractions.

Read [evidence and resource notes](references/evidence.md).

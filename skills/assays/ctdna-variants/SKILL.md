---
name: ctdna-variants
description: Review somatic SNV/indel VAF, depth, error suppression, germline and clonal-haematopoiesis confounding in plasma variant data.
metadata:
  title: ctDNA Variant Analysis
  parent: assay-routing
  tier: specialist
  formats: "VCF, VCF.gz, BCF, MAF, allele-count TSV"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-10-03"
---

# ctDNA Variant Analysis

## Establish provenance
Check sample columns, assembly, caller/filter definitions, normalization, allele representation and sequencing/UMI design. Use allele-specific depth for multi-allelic calls. Missing calls are not zero VAF. Distinguish read-supported from molecule-supported VAF.

## QC and descriptive round
Tabulate PASS/failure counts, depth, alternate support, VAF and missingness by sample. Inspect low-support variants, strand/context artefacts and assay-specific detection limits. Plot VAF versus support and cohort distributions, not just a gene-name word cloud.

## Biological interpretation
Matched leukocyte/normal and tumour evidence help distinguish clonal haematopoiesis, germline and tumour-derived variants. Without them, retain uncertainty. A cancer-associated gene does not prove tumour origin. Do not equate absence of detection with absence of disease.

## Follow-up
Compare longitudinal variants with coverage/detection-limit consistency and patient pairing. If annotation is requested, require a documented versioned source; do not fabricate clinical actionability. For unimplemented somatic calling/UMI consensus, state the exact tool requirement instead of treating a descriptive table as validated calling.

## Deliver
Allele-level evidence table with filters, denominators and provenance, actual VAF/support plots, and cautious conclusions.

## Conversion, CHIP and genomic-feature context

Methyl-CODEC requires verified linked-strand/conversion/duplex identities before interpreting a true C>T mutation. A standard VCF cannot restore absent original-base chemistry, and two strands are not independent molecules (C7).

Lung-CLiP motivates risk-matched controls, matched leukocyte evidence and combined genomic features, not a new package or a screening-performance claim for an ordinary VCF (C18). Check CHIP, germline, technical error and possible tumor origin separately. Without matched WBC, VAF/support summaries may remain valid, but CHIP is not excluded merely by filtering known genes. Keep study population, assay, thresholds and independent validation distinct.

## Read-level errors, MRD and structural variants

A DREAMS-style error model needs assay/platform/panel-matched negative training/background, the actual read/context/quality/position/orientation/molecular-family encoding, compatible weights and held-out calibration. Current typed tasks support experimental background training and registered SNV evidence only; indel calling/training/inference is not delivered and must not enter an executable plan. Review of already called indels in compatible VCF/MAF/allele-count tables, including descriptive VAF and longitudinal summaries, remains available. Read-error probability is not tumor probability. Do not count overlapping reads or UMI-family members as independent evidence or transfer SNV weights to indel classes; assay aggregation and missing UMI/OOD behavior retain their explicit limits (D7).

Use `mrd-assay-design` for molecule/background detectability and `mrd-longitudinal-interpretation` for serial endpoints. Use `ctdna-structural-variants-and-clones` for patient-specific breakpoints and clonal tracking; an SNV table or CNV segmentation is not SV junction evidence. Guidance never authorizes an unimplemented error model or a clinical MRD-negative conclusion.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

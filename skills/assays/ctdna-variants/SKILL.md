---
name: ctdna-variants
description: Review somatic SNV/indel VAF, depth, error suppression, germline and clonal-haematopoiesis confounding in plasma variant data.
metadata:
  title: ctDNA Variant Analysis
  parent: assay-routing
  tier: specialist
  formats: "VCF, VCF.gz, BCF, MAF, allele-count TSV"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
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

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

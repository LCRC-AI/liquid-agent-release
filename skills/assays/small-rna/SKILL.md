---
name: small-rna
description: Evaluate circulating miRNA, isomiR and small-RNA libraries with adapter, length, haemolysis and normalization checks.
metadata:
  title: Circulating Small RNA and miRNA
  parent: assay-routing
  tier: specialist
  formats: "small-RNA FASTQ, miRNA/isomiR count tables, qPCR expression matrices"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
---

# Circulating Small RNA and miRNA

## Identify
Record library kit, adapter sequence, UMI scheme, size-selection, strandedness, miRNA reference/version and specimen. Distinguish sequence count matrices from qPCR cycle thresholds or absolute concentrations.

## Processing and QC
Short inserts make adapter handling critical. Inspect read-length distribution after documented trimming, mapping ambiguity, RNA-class composition and duplicate policy. Do not collapse isomiRs if they are the scientific target. Haemolysis, platelets and blood-cell contamination can influence circulating measurements.

## Analysis
Preserve raw counts alongside normalized values; distinguish normalization to library size, spike-ins or stable references. Do not assume a housekeeping miRNA is universally stable. Count-based inference needs suitable replication and covariates; qPCR requires a compatible assay-specific model instead.

## Deliver
RNA-class and abundance distributions, sample QC/exclusion table, a clearly defined miRNA/isomiR feature universe and differential effects only when supported. Describe annotation and contamination limits. No currently unavailable tool should be presented as executed.

## Available table operations

After explicit assay/scale confirmation, `configure_assay` can stage a `small-rna` contract. The assay-table engine offers count/abundance QC and an independently requested PyDESeq2 contrast for raw counts with two groups and at least three independent replicates each. It does not remove adapters, quantify isomiRs, establish haemolysis status or turn qPCR/normalized values into counts. Do not silently run a contrast after QC; use its results and the user's question to decide what to propose next.

## Sources

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

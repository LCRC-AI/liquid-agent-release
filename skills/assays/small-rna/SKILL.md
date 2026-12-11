---
name: small-rna
description: Evaluate circulating miRNA, isomiR and small-RNA libraries with adapter, length, haemolysis and normalization checks.
metadata:
  title: Circulating Small RNA and miRNA
  parent: assay-routing
  tier: specialist
  formats: "small-RNA FASTQ, miRNA/isomiR count tables, qPCR expression matrices"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
---

# Circulating Small RNA and miRNA

## Identify
Record library kit, adapter sequence, UMI scheme, size-selection, strandedness, miRNA reference/version and specimen. Distinguish sequence count matrices from qPCR cycle thresholds or absolute concentrations.

## Processing and QC
Short inserts make adapter handling critical. Inspect read-length distribution after documented trimming, mapping ambiguity, RNA-class composition and duplicate policy. Do not collapse isomiRs if they are the scientific target. Haemolysis, platelets and blood-cell contamination can influence circulating measurements.

## Analysis
Preserve raw counts alongside normalized values; distinguish normalization to library size, spike-ins or stable references. Do not assume a housekeeping miRNA is universally stable. U6 is a small nuclear RNA, not a default stable reference for plasma/serum miRNA qPCR; require stability evidence in the actual specimen and conditions. Spike-ins monitor defined technical steps, not all biological or contamination variation. Count-based inference needs suitable replication and covariates; qPCR requires a compatible assay-specific model instead.

## Deliver
RNA-class and abundance distributions, sample QC/exclusion table, a clearly defined miRNA/isomiR feature universe and differential effects only when supported. Describe annotation and contamination limits. No currently unavailable tool should be presented as executed.

## Available table operations

After explicit assay/scale confirmation, `configure_assay` can stage a `small-rna` contract. The assay-table engine offers count/abundance QC and an independently requested PyDESeq2 contrast for raw counts with two groups and at least three independent replicates each. That is a software eligibility minimum, not adequate power by itself. It does not remove adapters, quantify isomiRs, establish haemolysis status or turn qPCR/normalized values into counts. Do not silently run a contrast after QC; use its results and the user's question to decide what to propose next.

## Library chemistry, platform and blood-cell origin

Keep terminal chemistry, adapters and length-selection policy with the RNA-class feature definition. Different libraries observe different species; normalization cannot recover uncaptured RNA or justify filling an assay-specific absence with zero. Peak, repeat, gene and sequence/abundance-token definitions are not interchangeable cfPeak/Exai/GeneLLM inputs (C8; D1/D3/D8).

Adapter-ligation bias can be sequence- and protocol-specific. Do not pool kits as equivalent measurements or assume normalization removes their bias; preserve kit/batch identity and use appropriate common-reference evidence. Inspect dominant RNA classes and haemolysis-related composition changes before interpreting CPM or differential effects. A few abundant features do not automatically invalidate DESeq2 median-of-ratios; assess its stable-reference assumptions, sparsity and size-factor behavior for the actual feature universe.

A piRNA-database match alone is not evidence of a bona fide PIWI-associated RNA. Check overlapping tRNA/rRNA/Y-RNA and other ncRNA annotations, mapping ambiguity and reference version; report unresolved fragments as such rather than claiming a piRNA mechanism. This is an annotation check, not a rule that every circulating piRNA annotation is false.

Blood-cell counts, hemolysis and platelet carryover can change circulating miRNA without establishing tumor origin (C15). Examples such as erythrocyte-associated miR-451/miR-486-5p/miR-16 or blood-cell-associated miR-223/miR-150 are prompts for matched blood-cell and handling checks, not universal contamination cutoffs. Verify platform, feature-ID mapping, normalization and independent quality evidence before interpreting them. An unmeasured marker is not proof that contamination is absent.

GSE104251 raw/normalized table labels denote measurement scale, not raw-read availability. GSE137140 is a 3D-Gene miRNA array, not small-RNA sequencing; retain array probe/platform semantics and reject sequence-model input. Do not transfer one library's QC-ratio threshold across kits or platforms.

Microbial RNA chemical modifications need the specialized measurement and negative controls described by their study. Alignment/unmapped-read abundance alone does not measure them; no microbial cancer classifier is provided (C11).

## Sources

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

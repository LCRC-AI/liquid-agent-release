---
name: raw-sequencing
description: Assess FASTQ/BAM/CRAM cfDNA data, read QC, alignment/reference prerequisites and UMI handling before downstream liquid-biopsy analysis.
metadata:
  title: Raw cfDNA Sequencing
  parent: assay-routing
  tier: specialist
  formats: "FASTQ, FASTQ.gz, BAM, CRAM, SAM"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
---

# Raw cfDNA Sequencing

## Required evidence
Confirm library type, paired/single end, UMI design, organism/reference build, sequencing platform and sample manifest. Validate paired read identity, compression integrity and alignment metadata. CRAM decoding may require the matching reference. Never assume all BAMs contain compatible paired cfDNA fragments.

For cfDNA, retain plasma versus serum, collection tube/stabilizer, processing delay, cell-removal/centrifugation, extraction, storage/freeze-thaw and library preparation history. Review available fragment profiles for high-molecular-weight cellular DNA carryover; a long-fragment tail alone does not prove contamination. Use the study's validated collection SOP and tube conditions rather than inventing one time limit for every tube and assay. See [preanalytical evidence](references/evidence.md#2026-11-10-cfdna-preanalytics-and-identity).

Check available identity/contamination evidence across plasma, leukocyte and tumour samples, including SNP concordance or the laboratory's reviewed identity report when present. Explicit sample IDs do not independently prove molecular identity. For multiplexed reads retain index design and demultiplexing/misassignment QC: unique dual indexes can identify many index-hopped reads; UMIs address molecule families and sequencing/PCR errors, not sample identity. Do not claim to have run an identity or contamination test when no compatible tool or evidence exists.

## Workflow choices
Inspect adapter content, quality, read length, duplication and usable depth. Preserve unmodified inputs. Use prepare_raw_sequence_alignment only when exposed as ready and its external aligner/reference requirements are satisfied. Reinspect outputs before fragmentomics, CNV or variants.

UMI consensus generation is assay-specific; coordinate deduplication is not equivalent to molecular consensus. Keep read counts and molecule counts distinct. Do not trim biological fragment ends or remove duplicates under an undocumented blanket rule.

## Outputs and decisions
Per-sample QC table; read/fragment distributions with excluded counts; mapping and reference provenance; specific readiness for the requested downstream analysis. Low quality or discordant reference is a blocker for interpretation, not a reason to invent results.

When no aligner or reference is configured, explain the missing prerequisite and an alternative pre-aligned input. Skills do not install or run an external pipeline implicitly.

## Chemistry and reference-specific routing

For bisulfite, enzymatic and TAPS assays retain conversion mechanism, measured modifications, original-base restoration, coverage and control evidence. Do not apply one default C-to-T interpretation to every converted library. Methyl-CODEC additionally requires strand linkage, conversion-resistant sequence, molecular/duplex identity and a verified decoder; normal VCF/SAM labels alone do not establish those identities (C6/C7).

For RNA reads select `cell-free-rna` or `small-rna` and retain strandedness, RNA-specific annotation, transcript/genome coordinates, adapter/terminal chemistry and multi-mapping policy. DNA alignment or encoding is not an automatic RNA workflow. For mixed-species/xenograft raw reads, resolve organism and reference selection before alignment; a human hg38 FASTA does not by itself establish compatibility.

Report read, consensus, duplex and unique-molecule denominators separately. A special library name is evidence to verify, not permission to run or a claim of ultralow MRD sensitivity.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

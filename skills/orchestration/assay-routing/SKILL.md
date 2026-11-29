---
name: assay-routing
description: Route liquid-biopsy inputs by assay semantics, molecular material and data representation; use when a folder mixes assays or its extension is ambiguous.
metadata:
  title: Assay and Format Routing
  parent: liquid-biopsy-analysis
  tier: group
  formats: "FASTQ, BAM, CRAM, BED, bigBed, bigWig, VCF, matrices, assay tables"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-10-03"
---

# Assay and Format Routing

## Decide from evidence
Inspect the source inventory, assay metadata, headers and available tool prerequisites. A file extension alone is not an assay. Keep a user-selected folder as one displayed source, but preserve cohort, library and assay identities internally.

Select one or more specialist skills:
- Sequencing reads or alignments: raw-sequencing.
- Genomic intervals and quantitative tracks: genomic-tracks.
- Paired cfDNA fragments or fragment end features: fragmentomics.
- Somatic variant calls or allele counts: ctdna-variants.
- Genome-wide low-pass depth: copy-number.
- Cytosine calls with methylated/unmethylated counts: methylation-bisulfite.
- Immunoprecipitation/enrichment counts: methylation-enrichment.
- IDAT, probe beta or M-values: methylation-arrays.
- Transcript abundance: cell-free-rna; short-RNA/isomiR libraries: small-rna.
- Plasma protein abundance: plasma-proteomics; small-molecule intensities: plasma-metabolomics.
- Vesicle particle/cargo assays: extracellular-vesicles.
- Circulating tumour cell enumeration or molecular profiles: circulating-tumour-cells.
- Droplet/partition counts or absolute PCR concentrations: digital-pcr.

## Ambiguity and mixed inputs
Record what evidence supports the choice and what is unknown. Ask one consequential assay question rather than pretending to infer it. For mixed assays, apply each specialist's QC before loading cohort-design and feature-encoding for integration. Do not collapse technical replicates or infer case/control from filenames.

## Capability contract
The specialist describes scientific requirements, not guaranteed installed software. Compare these requirements with inspect_workspace task readiness. Never submit a table to a sequence encoder merely because both are numeric. If no compatible tool is available, explain the exact missing operation and a usable export format instead of launching an unrelated pipeline.

Distinguish a usable implemented subset from an unimplemented branch of the same named method. Keep the usable subset and compatible processed-data review available; an unimplemented branch belongs in feasibility guidance, not an executable plan. Separate missing input/dependency/resource/rights conditions from absent implementation. Do not imply that installing a package or supplying weights completes an unavailable algorithm, invent task keys, or substitute a different method to bypass its boundary.

## Material, measurement and representation axes

Establish specimen/biofluid and cellular versus cell-free material; then measurement chemistry/platform; then raw sequence, coverage/peak, count/abundance, amplitude or feature representation. Ask about consequential unknowns rather than inventing a protocol from an extension. Urine/CSF is not default plasma; select `biofluid-context` when material changes.

Select `platelet-rna` for platelet material, `cell-free-chromatin` for demonstrated histone-mark capture, `targeted-cfrna-analysis` for a verified RNA capture-panel question, and `ctdna-structural-variants-and-clones` for junction/clone evidence. Their knowledge state is independent of an executable task.

Check these counterexamples explicitly: miRNA array is not small-RNA reads; RNA counts are not DNA methylation; cfChIP is not cfMeDIP; CTC is not platelet; SV is not CNV. GSE137140 is a 3D-Gene array. Centroid mzML calls for metabolomics/proteomics platform roles, not DNA preprocessing; droplet amplitude needs reviewed classification before accepted partition quantification. Preserve one displayed source and its internal cohort/assay hierarchy.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

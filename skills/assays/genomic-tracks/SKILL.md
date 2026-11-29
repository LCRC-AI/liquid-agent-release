---
name: genomic-tracks
description: Analyze BED, bigBed, bedGraph and bigWig liquid-biopsy tracks; distinguish interval annotations from quantitative signal and true sequence data.
metadata:
  title: Genomic Interval and Signal Tracks
  parent: assay-routing
  tier: specialist
  formats: "BED, BED.gz, narrowPeak, bigBed, BB, bedGraph, bigWig, BW"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-10-03"
---

# Genomic Interval and Signal Tracks

## Identify semantics
Read headers, chromosome dictionary, column schema and source documentation. BED/bigBed normally describes intervals; bigWig/bedGraph describes a numeric signal over coordinates. A score may be coverage, enrichment, occupancy or a transformed statistic. Establish units before comparing values.

Confirm assembly, coordinate convention, chromosomes and sample identity. Audit malformed, negative, zero-width, overlapping and out-of-range intervals. Do not blindly merge intervals when multiplicity carries biological meaning.

## First round
If ready, run raw signal analysis for counts, widths, coverage and value QC, followed by raw signal visualization when explicitly authorized. Show actual representative loci plus sample/chromosome distributions. Choose loci using a stated reproducible rule, not cherry-picked apparent differences. Record exhaustive versus sampled metrics.

## Follow-up
Compare distributions after checking scales and normalization. A targeted locus or chromosome question should invoke a focused follow-up when available, rather than repeat the entire baseline. Read prior tables, quantify observed differences and qualify confounding.

## Non-inferences
Coordinates alone are not nucleotide sequence. Interval width is not necessarily fragment length. Read-depth imbalance is not a validated CNV call. Nucleosome occupancy or tissue-of-origin claims require suitable signal construction and references, not just colourful tracks.

## Track roles before newer fragment or RNA methods

Separate numeric coverage, capture peaks, fixed fragment-center windows, genuine paired-fragment spans and RNA transcript-aligned positions. Track coordinate/strand/build and generating assay. Center-window or peak width cannot supply physical fragment lengths for D2/D9/Fragle. RNA transcript BED requires verified transcript-to-genome mapping before genomic display; a bigWig cannot reconstruct reads for cfPeak/GeneLLM/FastNeo.

For histone-capture marks load `cell-free-chromatin` and preserve patient/draw/mark/replicate identities; a peak extension does not identify cfChIP or imply cfMeDIP. Show compatible regional QC rather than invent absent sequence, length or cell proportions.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

---
name: fragmentomics
description: Analyze true cfDNA fragment lengths, fragment ends, coverage and nucleosome-related signals with explicit library and coordinate provenance.
metadata:
  title: cfDNA Fragmentomics
  parent: assay-routing
  tier: specialist
  formats: "paired alignments, fragment BED, fragment-length tables, end motifs"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
---

# cfDNA Fragmentomics

## Prerequisites
Establish that one row corresponds to a physical fragment or that paired alignments can define one. Document mapping/pair filters, duplicate/UMI policy and reference build. Ordinary single-end read length, peak width and arbitrary interval length do not establish fragment size. A verified full-insert read-through or full-molecule read may supply a length only when its molecule boundaries, adapter removal, clipping/splitting and library provenance support that interpretation; a long-read platform name alone is insufficient. This scientific distinction does not enable an unsupported input parser or ONT workflow.

## Analysis
Audit usable fragments, insert-length distribution, sample depth and technical batches. Prespecify size ranges and bin widths for the assay, and report excluded counts. For end motifs, require observed bases or explicitly label reference-derived motifs; preserve strand conventions and handle ambiguous bases. Nucleosome-window analyses need justified genomic annotations and normalization.

Review GC-associated coverage/size bias, extraction/capture and physical or computational size selection before comparing fragment features. Selection changes the observed size spectrum and may enrich tumour DNA; a WGS-trained model cannot be transferred to enriched or selected libraries without compatibility evidence. Record end repair, single/double-stranded preparation, adapter/quality trimming and alignment clipping. Specify which strand/end is measured; repaired or clipped termini are not automatically native cleavage sites. Do not impose a universal rule that every 3′ signal is invalid. Read the [fragment measurement and bias notes](references/evidence.md#2026-11-10-fragment-measurement-and-library-bias) when these conditions matter.

Start with per-sample QC, a representative fragment/coverage view and cohort distributions. Then choose a follow-up based on actual effects, such as size-ratio stability or region-specific differences, rather than claiming a cancer classifier from an unlabelled cohort.

## Validation
Check downsampling sensitivity, library preparation and batch effects. Fit any predictive features inside patient-level validation folds. Compare controls only when provided and appropriately matched.

## Report
Give fragment count denominators, filters, sampling, distribution estimates and uncertainty. Separate biological hypotheses from technical explanations. Fragmentation patterns can be informative in research; this does not establish diagnosis for a new dataset.

## Promoter signals and clinical-study context

Promoter fragmentation entropy and TSS profiles are measured features. Before using EPIC-seq terminology, establish the targeted promoter universe, genuine paired-fragment definition, depth, library and validated expression model. A local entropy value is not a gene TPM. Without matched model/panel/calibration, report the actual regional features and limits (C1).

Keep detection score, estimated tumor fraction, short/long ratio and longitudinal delta as different quantities with their actual units, calibration and training domain. A ratio is not DELFI-TF percent. Check library/depth/batch and sampling changes before a treatment trend; a falling TF does not alone prove benefit, and a low TF does not exclude MRD. Use `mrd-longitudinal-interpretation` for the endpoint question (C2).

For early-detection evidence distinguish a prospective case-control holdout from screening in asymptomatic people. The lung fragmentome study augments an LDCT pathway; its mortality benefit was modeled, not observed in a mortality trial. Preserve population, stage/cancer spectrum, frozen threshold and prevalence when discussing PPV. A multidimensional fragmentome paper or compendium is not an installed classifier (C3/C4).

Before pooling a methylome/fragmentome compendium, deduplicate study/accession/patient overlap, audit uniform processing and study-outcome confounding, and keep external validation independent. Enrichment matrices cannot recreate missing molecule-level fragments (C5).

## Distinct fragment-method contracts

For the current D2 length-deconvolution engine, require a CSV/TSV with exactly `length_bp,value`, contiguous positive integer lengths at 1 bp spacing and a typed manifest declaring cfDNA physical-fragment histograms, bp units and `counts` or `frequency`. Counts must be nonnegative integers; values must have a positive total. Read lengths, coverage, peak widths and unimplemented wider-bin/density formats are not accepted substitutes. Record assay, library, range and observed-assay versus synthetic/author-reference provenance.

`configure_size_deconvolution` validates and stages a bounded input snapshot; it does not fit or authorize execution. Then use `inspect_workspace` and select only its exact compatible ready task key for an authorized `run_analysis`. The pinned author reference has V2 numerical agreement; this is not V3 validation on the user's assay. Inspect fitted centers/scales/amplitudes, residuals, convergence, bounds and identifiability; unavailable standard errors are missing, not zero. The author's `author_l2` option adds a scalar width penalty to each residual and must not be described as conventional ridge regression. Truncation, sparse counts or component swapping can defeat a fit. Fitted component weights are not TF, MRD or tissue percentages (D2).

For fragmentation cell-origin analysis require method-matched genome, target/TSS regions, expression/cell signatures and normalization. Report relative support, reference coverage and uncertainty; do not force scores to sum to 100% without a validated proportion model (D9). Fragle TF needs its actual local/global feature definition, matched genome/assay, lawful weights or independent training labels, supported TF range and calibration. A global histogram, DeepFRAG cancer score and D2 component amplitude are not interchangeable substitutes (D12).

Keep the available WPS/FFT/reference-ranking route distinct from full original 456-cell/WGS correspondence or a cell-proportion model, which is not supplied by those ranks. Original Fragle research requires its separately reviewed resources; the own-model train/save/infer route requires actual independent labels and its own contract. Neither supplies a validated real TF model by default. Do not plan missing calibration/clinical branches as executable tasks, turn synthetic scores into qualified TF points, or invent labels to make training ready.

Select `analysis-strategy` for choosing between those goals and `method-validation` for a migration/comparison. Execute only a compatible typed task currently exposed as ready; these contracts neither install those methods nor authorize a run.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

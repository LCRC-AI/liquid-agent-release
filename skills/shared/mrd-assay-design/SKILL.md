---
name: mrd-assay-design
description: Assess molecular residual disease assay inputs, informative molecules, patient-specific targets, background and evaluability; distinguish analytical detection limits from clinical sensitivity.
metadata:
  title: MRD Assay Design and Detectability
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "assay design, tumour/WBC references, variant or partition tables, molecule/background metadata"
  coverage: "V0 scientific guidance; no universal MRD caller or clinical negative result is supplied. Execution requires an actually ready assay-compatible typed tool and authorized scope."
  updated_at: "2026-11-10"
---

# MRD Assay Design and Detectability

## Select the scientific question

Use for residual-disease assay choice, detectability, assay prerequisites and the meaning of non-detection. Distinguish tumour-informed monitoring from tumour-naive detection. Establish cancer/context/endpoint only from supplied information; this is research guidance, not a treatment prescription.

## Necessary evidence

Identify tumour or high-burden baseline, matched WBC/normal evidence, patient-specific mutation/structural-variant list and locus trackability. For the chosen assay establish library/panel/platform, UMI/duplex/phasing if applicable, reference build, controls and actual background/error model. Phasing means multiple variants supported on the same molecule; separate unlinked calls do not establish it.

Build a compact detectability table: plasma volume, cfDNA input/recovery/loss, unique original molecules when measured, effective coverage, evaluable loci, molecular support, sample-level false-positive controls and dependence among loci. Record patient/draw/assay version. Ordinary VCF, total sequencing reads or an Ion Torrent filename cannot provide absent UMI, duplex, phasing or original-molecule evidence.

For low-input dPCR, relate non-detection to the analysed aliquot's amplifiable target molecules and measured background, not input mass alone. Any mass-to-genome-equivalent estimate needs declared organism/ploidy and recovery/target-availability assumptions; it is not a measured unique-molecule count. More partitions do not create additional input molecules. Use `digital-pcr` for the conditional count interval and retain unchecked upstream loss or inhibition; a zero-positive aliquot cannot establish clinical absence.

## Reasoning steps

1. Separate locus VAF, analytical LoB/LoD/LoQ, sample-level detection probability and clinical sensitivity in a defined population. State units, denominator and validation source for each.
2. If offering an idealized sampling estimate, disclose independent-molecule, input/recovery and background assumptions. Never sum overlapping read families or coverage across loci as independent molecules. Ideal binomial/Poisson assumptions are not an experimentally verified LoD.
3. Interpret target loss/heterogeneity, CHIP/germline, sequencing background, limited input, low shedding and controls. A cancer-associated variant does not by itself prove tumour origin.
4. Distinguish detected positive, evaluable negative under a specified assay, unevaluable and quality-insufficient. Missing targets, failed QC or missing samples are not negative. Non-detection never proves absence of residual disease.

## Execution and inference boundary

This skill is V0 guidance; it does not reconstruct all INVAR, PhasED-seq, MAESTRO, MRDetect or MRD-EDGE assays. Inspect actual typed variant/dPCR/model tools and their inputs/readiness before a relevant authorized run. A future read-error model or tumour-informed CNA module needs its own resources/numerical/material validation. A generic mutation table or synthetic molecule fixture does not validate original clinical sensitivity. Do not apply for restricted access, accept special terms or invent a ready task key.

## Deliver and collaborate

Provide the assay-design/evaluability table, the supported versus missing molecular evidence, bounded estimates if justified and the exact unvalidated conditions. Collaborate with `ctdna-variants`, `ctdna-structural-variants-and-clones`, `digital-pcr`, `copy-number`, `cohort-design`, `mrd-longitudinal-interpretation` and `method-validation` as appropriate.

Positive example: assess a declared tumour-informed panel with deduplicated molecule/control metadata. Negative example: 10,000 reads and zero mutant reads do not establish a clinical MRD-negative result. Explain missing molecule/background/target evidence and continue valid design/QC guidance.

Read [method evidence and access notes](references/evidence.md).

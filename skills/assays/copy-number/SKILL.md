---
name: copy-number
description: Assess shallow whole-genome depth, GC/mappability normalization and copy-number/tumour-fraction prerequisites.
metadata:
  title: Low-Pass cfDNA Copy Number
  parent: assay-routing
  tier: specialist
  formats: "low-pass WGS BAM, bin counts, normalized depth, segmentation tables"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
---

# Low-Pass cfDNA Copy Number

## Eligibility
Require suitable genome-wide sequencing depth and a compatible assembly, bins and reference controls. Enrichment peaks, transcript counts and arbitrary genomic interval density are not low-pass WGS depth.

## QC
Inspect usable coverage, bin missingness, GC/mappability effects, chromosome representation and sample noise. Record excluded regions and sex-chromosome handling. Do not interpret technical coverage bias as biological imbalance.

## Inference
For a configured copy-number tool, check all reference and normal-panel inputs and use its declared model assumptions. Retain segmentation, uncertainty and alternative ploidy/purity solutions. A descriptive coverage plot is not an ichorCNA tumour-fraction estimate. If only descriptive internal tools are available, label the result as QC and explain what validated inference still needs.

Low tumour fraction, near-diploid or CNA-sparse tumours and noisy coverage can make tumour content unidentifiable. No detected CNA signal does not exclude ctDNA or establish MRD negativity. The original ichorCNA 3% example at 0.1× is conditional on its benchmark and detectable CNA burden, not a universal threshold or a performance claim for this project's independent implementation; read the [scoped benchmark notes](references/evidence.md#2026-11-10-detection-limits-and-origin-confounding). Consider germline CNVs and haematopoietic clonal mosaic CNAs, including sex-chromosome loss, before assigning a plasma CNA to tumour. Use matched leukocyte/normal evidence when available and retain unresolved origin.

## Deliver and follow-up
Embed genome-wide depth/segment views and segment tables with thresholds/units. Investigate noisy samples or inconsistent solutions before biological conclusions. Compare repeated draws only after harmonizing assay depth and normalization. Low signal or model ambiguity may legitimately prevent a tumour-fraction conclusion.

Targeted-panel amplification and off-target CNV require panel-specific coverage, reference controls and validation; they do not inherit the low-pass WGS contract merely because both outputs are called copy number. Explain available compatible table review separately from an absent panel-specific caller.

## Tumor-informed versus tumor-naive monitoring

For informCNA-style independent research require the same patient's tumor/high-TF baseline and later draws, compatible genome/binning, GC/mappability, reference controls and usable CNA signal (D13). Gene-level CNV CPM/masked-depth matrices are not automatically bin-level read-position inputs. Preserve patient/draw identity; a baseline from another patient is invalid.

Check low CNA burden, evolving clones, altered depth/batch/normalization, reference mismatch and absent baseline before any TF/detection estimate. Tumor-informed longitudinal monitoring and tumor-naive ichorCNA answer different questions; do not substitute one silently. Restricted dilution data and academic-only source/models cannot be treated as acquired or vendored. A published low TF point is not a universal MRD LOD. Current typed-task/resource validation determines actual execution readiness.

The current D13 route provides independent normalization, segmentation diagnostics, similarity and a conditional fraction only with an assessed baseline fraction. It does not implement the complete original informCNA model or trained SVM and cannot return cancer positivity, calibrated probability or MRD status. Those absent branches are not unlocked by adding a model file or reference; keep compatible depth/CNA QC and the declared independent research subset available.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

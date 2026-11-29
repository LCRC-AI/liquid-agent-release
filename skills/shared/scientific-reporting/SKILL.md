---
name: scientific-reporting
description: Write evidence-grounded English liquid-biopsy analysis reports with results, embedded figures/tables, interpretation and limitations rather than execution logs.
metadata:
  title: Liquid-Biopsy Scientific Reporting
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "registered analysis outputs and validated statistical summaries"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
---

# Liquid-Biopsy Scientific Reporting

## Report contract
Read the actual outputs before drafting findings. Write for a bioinformatics researcher, in English unless the user asks otherwise. Separate observed measurements, inferred explanations and unresolved questions. Do not manufacture biological meaning from a successful job.

Use a concise scientific structure: question and samples; methods necessary to interpret measurements; quantitative findings; embedded figures and tables; interpretation; limitations; next question. Put software versions and provenance in a compact methods/evidence section. Keep progress events, internal deliberation, tool manifests and architecture discussion out of the scientific narrative.

## Evidence and language
Every quantitative claim needs a matching artifact, denominator and unit. Describe sampling, exclusions, reference assembly and normalization. Use 'consistent with' for uncertain biological interpretation. Do not claim malignancy, tumour origin, treatment response or clinical utility from exploratory QC. Report negative or inconclusive findings explicitly.

Check the substance of each claimed deliverable, not just its filename or successful tool status. A manifest is not a results table; a nonempty image file is not sufficient evidence that axes, data or captions are correct. If a preview is truncated, disclose its limits and distinguish it from the full table. Do not describe technical completion criteria as biological findings.

## Publication
Call publish_report with registered artifacts and explicit limitations. Verify that tables and images appear in the webpage. A missing figure or failed assay belongs in limitations, never in a fabricated success statement. Preserve older reports; each round answers a new evidence-based question.

For a requested publication figure, reuse the registered result and the supported `export_figure` action rather than repeat completed analysis. Retain the original preview and report; identify the new PNG/SVG/PDF variant and its source. Caption the measurement, units, denominator, transformation, uncertainty and missingness consistently with the original result. Changed size, font or palette is a presentation change, not new evidence or improved validation. Keep figures English by default; the interface locale does not translate their labels or stored reports.

Ordinary exports preserve the saved physical size, aspect ratio and font sizes; default to 300 DPI, with 600 or 900 DPI when requested. The quick UI selects a format and resolution and uses one Export action to open the browser's supported Save picker or native save/download path. Do not request width, height or font size unless the user explicitly asks to change them, and do not shrink the saved figure to a fixed publication width.

Review exported labels, legends and dimensions before delivery. An SVG/PDF may contain raster layers; do not promise full editability, recovered detail or journal compliance. If an old figure has neither a frozen source nor a supported verified stored-coordinate source, describe the retained image and the missing export source honestly. Do not infer a numerical table from a screenshot or publish an apparent redraw as a reanalysis. Source digests and private replay-cache details belong in compact provenance, not the scientific findings.

## Conclusions
A final report may conclude that a signal is measurable and suitable for a defined next experiment, or that limitations prevent the requested inference. 'All tools finished' is not a scientific conclusion. Cite literature only when actually retrieved/read and relevant; distinguish published findings from this dataset's observations.

## Method identity and validation disclosure

Record original method, project adapter/port/independent implementation or additional extension; retain version, parameters, resource/reference hashes, feature contract, supported scope, numerical comparison and actual V0-V4 evidence. Guidance/source notes are V0, synthetic software checks V1, trusted author numerical agreement V2, assay-matched real data V3 and patient-independent frozen research validation V4. None alone is clinical approval.

Expand historical D/N/C method labels on first use; read `method-validation` for the evidence definitions when needed. For dPCR, identify count-based conditional intervals and any separately measured experimental uncertainty. A finite concentration estimate or numerical QC flag alone does not establish an assay's validated LoD/LoQ or justify the label "quantifiable"; use `digital-pcr` for that reporting boundary.

Separate number of measurements/samples from independent patients and original research claims from this run's results. Report absent references/weights, unsupported designs, canceled/failed stages and unresolved calibration without calling an empty folder or log a scientific result. For a local publication use only this conversation's registered artifacts and preserved embedded-artifact lineage; different report folders do not disprove a verified relationship. Do not invent legacy report lineage from its prose.

Interface/Docs language cannot translate stored reports or instruct the model's response language. Honor conversation/user language requests independently; maintain source units/terminology and original result history.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

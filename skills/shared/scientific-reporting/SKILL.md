---
name: scientific-reporting
description: Write evidence-grounded English liquid-biopsy analysis reports with results, embedded figures/tables, interpretation and limitations rather than execution logs.
metadata:
  title: Liquid-Biopsy Scientific Reporting
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "registered analysis outputs and validated statistical summaries"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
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

## Conclusions
A final report may conclude that a signal is measurable and suitable for a defined next experiment, or that limitations prevent the requested inference. 'All tools finished' is not a scientific conclusion. Cite literature only when actually retrieved/read and relevant; distinguish published findings from this dataset's observations.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

---
name: local-data-privacy
description: Use local tools to inspect data and disclose useful aggregate evidence to the remote model without forwarding records, matrices, images or report excerpts.
metadata:
  title: Local Data Inspection and Model Privacy
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "all supported liquid-biopsy inputs and generated results"
  coverage: "Enforced local summary gateway plus professional guidance; not a formal anonymisation guarantee."
  updated_at: "2026-09-05"
---

# Local Data Inspection and Model Privacy

## Why and when
Use this guidance during intake, local inspection, analysis interpretation and
reporting for every assay. The external LLM decides which tools to request; it
does not need the underlying records to choose a scientific next step.

## Division of work
- Local tools read files, validate schemas, measure missingness and distributions,
  fit requested models, generate figures, and retain detailed provenance.
- The local gateway returns assay/value semantics, input availability, aggregate
  counts, numerical QC/statistical summaries, limitations, and operation status.
- The LLM uses that evidence with assay and shared-method skills to reason about
  the user's goal, request a suitable tool, and give a contextual explanation.
- The local renderer embeds the complete registered tables and figures in the
  user's report. An artifact ID selects a local resource; it is not an upload.

## Practical inspection contract
Ask `inspect_workspace` about local input availability. A validated declaration
is not numerical QC. Use `read_artifact` for locally computed result aggregates,
not a file preview. Follow the reported scope and limits: bounded scans are not
exhaustive, missing values are not zero, and an aggregate is not an individual
sample result. If the summary lacks a necessary statistic, request an appropriate
local analysis or explain the missing capability instead of asking for raw rows.

Keep local sample names, patient metadata values, sequences, full matrices, raw
logs, figures and arbitrary report text out of model context. Use returned opaque
resource IDs rather than reconstructing paths. Do not repeat local information
in public literature queries or silently distil it into model-loaded skills.

## Preserve functionality
Do not use privacy as a reason to avoid analysis, figures, useful numerical
summaries, flexible off-plan operations or progressive plans. The gateway does
not grant execution approval and does not choose the workflow. Full local tables
may still support the user's detailed review, even when only their aggregates
are disclosed to the LLM. Never claim to have visually inspected an unseen plot.

## Limits
Data minimisation is not a proof of anonymity: even aggregate information may
be sensitive, especially for small cohorts. User-typed ordinary prose is sent
to the API after basic redaction; do not promise that arbitrary identifiers can
always be detected. No claim of regulatory certification, differential privacy
or provider-side deletion is made. Existing local reports remain available;
older model transcripts are not replayed across the privacy-policy migration.

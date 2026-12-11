---
name: result-region-followup
description: Interpret user-selected result figure regions, verify exact local data provenance, and choose bounded follow-up on selected samples, features or heatmap cells. Use for questions attached to figure crops or later references to those selections.
metadata:
  title: Figure Regions and Data Follow-up
  skill_id: result-region-followup
  tier: shared
  parent: liquid-biopsy-analysis
  domains:
    - liquid biopsy
    - visualization
  source_type: default_skill
  updated_at: "2026-10-28"
---

# Figure Regions and Data Follow-up

A crop is visual evidence, not an inferred list of samples. Use the trusted selection IDs supplied with the current image attachments. Do not substitute a previous attachment or another result with a similar appearance.

## Choose the intended operation

- For visual explanation or a requested plotting style, inspect the supplied image. Distinguish visible patterns from causal, diagnostic or statistical claims. An image-only region can support this conversation without running an analysis.
- For questions about selected measurements, call `analyze_figure_selection` with `execute=false`. Mapped selections include exported mark centres within the rectangle, excluding labels, legends and error-bar intersections. Overlapping centres can select more than one mark. Read the actual count and units.
- If no exact marks are mapped, explain that limitation. Ask for a mapped region or an explicit sample/feature selection when numerical follow-up depends on it. Never use OCR, apparent colour or proximity to invent source rows.
- Only when the user requests analysis, `execute=true` creates a separate local subset, descriptive statistics, provenance and report. Inspect the returned aggregates and publish or identify actual outputs. It does not run a full-cohort analysis or any significance test.

## Preserve meaning and scope

Compare figure_id and source_table_id before relating multiple crops. Different figure IDs refer to different plots, even if their filenames or styles match; different source-table IDs refer to separate tables. Never call two crops the same heatmap without matching provenance. Identical display transforms do not imply identical displayed cohorts, feature sets or normalisation parameters.

Use the selection summary’s display_scale for colour interpretation and value_space for numeric source summaries. Never describe raw-count aggregates as the plotted colour scale. When display_scale is unrecorded, state that the crop alone does not establish it; do not guess from the source table.

Heatmap mappings can refer to original-scale measurements rather than displayed z-scores; read the mapping scope and do not confuse the two. In assay-table plots, PCA marks map to samples in the validated source matrix; volcano marks map to features in that matrix. The original contrast is unchanged: a selected feature is not a newly fitted contrast. Other mapped plots can refer to exported displayed values; use the declared value_space. A selected mark's identity does not establish disease group, patient independence or batch balance.

Multiple crops remain separate selections. Clarify union, intersection or comparison only when that distinction affects the requested computation. Do not silently join incompatible runs, matrices or units. A crop can be explained without configuring or running any scientific workflow.

For a deeper assay-specific workflow, inspect available tasks and load the relevant skill. Establish required raw data, declared cohort, covariates and analysis design before executing a supported task. If current tools cannot perform the requested method, state that boundary; do not substitute descriptive statistics and claim the requested model was fitted. Selection based on an existing plot is exploratory and can bias later hypothesis testing; retain the original cohort, selection provenance and appropriate multiple-testing context.

Changes to source data invalidate the exact mapping. Request a fresh figure/selection rather than silently applying old coordinates to new data. Existing inputs and reports are never overwritten by selection follow-up.

## Exported variants and historical mappings

A requested size/font/palette export can use the current `export_figure` tool on a registered figure without running selection analysis or re-fitting its scientific model. Preserve the original figure and its version-one mapping. A supported exported PNG can carry version-two provenance that references the original figure and its unchanged source table within the same conversation; its mark centres are recalculated for the new pixel geometry. Validate that lineage through the actual selection tool. Never copy old pixel coordinates to a resized image or treat visually similar crops from the original and an export as identical selections.

For an ordinary format/resolution export, retain the saved physical size, aspect ratio and font sizes; use 300 DPI by default, or the requested 600 or 900 DPI. Do not ask the user to enter width, height or font size or impose a fixed width. The quick UI uses one Export action with the browser's supported Save picker or native save/download path. Recalculate mapped pixel centres for the resulting resolution while preserving the same source identities and values.

Frozen display provenance alone does not create a numerical region mapping. Supported historical assay redraws use verified stored score/z-score coordinates and preserve the original source indices through a version-three basis map; subsequent publication exports use version two. Historical unmapped figures, uploaded screenshots and external Plotly PNG/JPEG images can still support visual questions, including comparison with other attached images, but exact selected rows require a verified mapping. If neither a frozen source nor a supported stored-coordinate source is available, keep the historical image and explain that limit rather than inventing source measurements.

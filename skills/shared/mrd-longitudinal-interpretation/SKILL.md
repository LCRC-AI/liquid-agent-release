---
name: mrd-longitudinal-interpretation
description: Interpret serial ctDNA evaluability, clearance and recurrence with assay-version and time-to-event limits; separate prognostic associations from randomized treatment effects.
metadata:
  title: Longitudinal MRD Research Interpretation
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "patient timelines, serial ctDNA values/status, assay versions, treatment/event/censoring metadata"
  coverage: "V0 scientific guidance; no treatment prescription or survival model is supplied. Patient-level analyses require complete data and an actually compatible ready tool."
  updated_at: "2026-10-03"
---

# Longitudinal MRD Research Interpretation

## When to select and what is required

Select for serial ctDNA after surgery/treatment, clearance/reappearance and interpretation of MRD trial evidence. Record patient identity; surgery, treatment and draw dates or verified relative days; assay/version/threshold/units; measured values; positive, evaluable negative, unevaluable and QC-failed status; recurrence definition/event date and follow-up/censoring. Do not impose one universal postoperative sampling window or infer unavailable dates.

## Build the timeline before interpreting outcomes

Separate persistent positivity, documented clearance, reappearance, intermittent detections, missing draws and quality-insufficient results. Uncollected or failed samples are not negative and do not establish clearance. Mark every assay/threshold change; results crossing incompatible versions may not demonstrate biological change. Keep repeated draws within the same patient.

For associations specify the population, endpoint, time origin and risk set. Review landmark selection, time-dependent exposure, immortal-time bias, censoring, competing events where relevant and treatment/confounding. Aggregate trial tables or an image cannot produce new patient-level hazard ratios, survival curves or individual predictions. A prognostic association and a randomized intervention effect answer different questions.

## Preserve the trial's actual result

| Source | Applicable interpretation |
| --- | --- |
| [DYNAMIC (2022)](https://doi.org/10.1056/NEJMoa2200075) | Randomized management strategy in stage II colon cancer; reduced chemotherapy use with noninferior 2-year recurrence-free survival. It is not a randomized proof of every chemotherapy choice for every ctDNA-positive patient. |
| [GALAXY (2024)](https://doi.org/10.1038/s41591-024-03254-6) | Observational resectable colorectal-cancer evidence for prognostic/clearance associations; treatment-selection confounding remains relevant. |
| [DYNAMIC-III (2025)](https://doi.org/10.1038/s41591-025-04030-w) | Stage III colon-cancer trial: ctDNA-negative de-escalation did not meet the noninferiority margin; escalated chemotherapy did not improve the reported RFS outcome. |
| [ALTAIR (2026)](https://doi.org/10.1038/s41591-026-04428-0) | FTD/TPI versus placebo after standard care in ctDNA-positive resected colorectal cancer without radiological disease did not meet the primary DFS endpoint. |

Keep negative/inconclusive trial results, prespecified primary endpoints and population restrictions visible. Do not equate DFS/RFS with overall survival, or transfer one tumour/stage/treatment context to all MRD-positive people. Discuss research evidence and uncertainty; do not prescribe starting/stopping/intensifying treatment.

## Execution, output and collaboration

This is V0 guidance. Only execute a requested compatible longitudinal/statistical operation after inspecting actual tools and complete inputs. If unavailable, produce a bounded timeline/evidence comparison and state the precise limitation, without manufacturing task keys, hazards or survival plots.

For a requested descriptive VAF timeline, inspect the actual source and `cfdna_raw_signal_visualization` task. An available sample-time candidate is not a validated patient timeline; require explicit patient/sample/time declarations and let the local task enforce its input gates. Execute only when the task is ready and the user authorized plotting. A task with `completion_status=complete` and `ready=false` is already completed, not an unavailable capability: reuse its registered results instead of rerunning it.

Read the registered longitudinal availability/summary artifacts for bounded declared-visit counts, time mode and assay/threshold-change counts, then embed the registered trajectory and underlying tables in a new report. These aggregates omit patient identities and individual VAF/time/threshold values, so do not reconstruct visit-level or clinical conclusions from them. Report the retained observed, QC-failed, uncollected and other unavailable categories; zero measured VAF is not automatically an evaluable clinical negative. If the audit is unavailable or inconsistent, state that exact limitation while retaining the actual local figure by ID. Do not infer absence of a timeline from `ready=false` alone. Descriptive VAF plotting does not supply a survival model, calibrated MRD threshold or treatment recommendation.

Deliver a patient-level timeline/evaluability table, assay-change/missingness notes and an evidence card distinguishing prognostic from intervention conclusions. Use `mrd-assay-design`, `cohort-design`, `cancer-research`, `scientific-visualization`, `scientific-reporting` and `method-validation` as needed.

Positive example: describe supplied serial results with missing draws and assay changes before proposing research comparisons. Negative example: reject the claim that all four trials prove additional chemotherapy improves survival whenever ctDNA becomes positive.

Read [trial evidence cards](references/evidence.md) for source access, endpoints and cohort limits.

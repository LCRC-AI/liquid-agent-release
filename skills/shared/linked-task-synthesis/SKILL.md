---
name: linked-task-synthesis
description: Integrate selected task handoffs, preserve independent evidence and maintain a joint research context.
metadata:
  title: Linked Task Synthesis
  skill_id: linked-task-synthesis
  tier: shared
  parent: liquid-biopsy-analysis
  source_type: default_skill
  updated_at: "2026-10-03"
---

# Linked Task Synthesis

Load task-handoff and task-memory guidance. Read and save a separate handoff for every selected source, then write the integrated memory with `complete_link=true`. Only a successful completion receipt permits “ready for combined questions”. Failure must remain visible; resume missing handoffs on retry instead of starting analysis.

Use task-handoff's proactive context consolidation: read, summarize and save one source before processing the next. Build the integrated summary from those saved handoffs, retrieving original context/results only to resolve gaps or verify claims. Do not concatenate all full transcripts or depend on an automatic compaction event to produce a handoff. If synthesis spans a long turn, save provisional integrated progress with `complete_link=false`, including remaining source IDs and unresolved checks. After interruption or compaction, read the saved handoffs/progress and continue. Preserve provenance and disagreements through each level of summarization; nesting must not multiply evidence or erase limitations.

Synthesis should separate shared conclusions, disagreements, evidence gaps, and feasible next questions. Check whether cohorts overlap, whether samples match, whether assays, normalisation, covariates and outcome definitions are comparable. Agreement between two matrices of the same cohort is not independent validation. Different studies cannot automatically be pooled, paired or interpreted as a causal result. No new significance claims follow merely from reading handoffs.

Use the selected source_id and its exact registered result IDs with `read_linked_result` for aggregate evidence. Source status and capture time matter. Missing or changed files limit new claims but do not invalidate the existence of the historical snapshot. Explicit user approval is still needed for new computation. Inspect attached datasets and current executable capabilities before planning a joint analysis; prior result inventories do not mean dependencies have been imported into this task. Never silently rerun parent computations or write into a parent task. If the available tools do not support a requested cross-task computation, explain the actual limitation and propose a supported path.

Save the joint question, source-specific evidence, conflicts, outstanding checks and next steps in this task's memory as work progresses. A later synthesis can itself be linked; retain upstream provenance without recursively treating every ancestor as independent evidence.

## Results and conversation parity

For a user-requested comparison of completed RNA count definitions, use `compare_linked_rna`. Select the exact differential-expression **table** artifact ID for each linked source from its inventory. The tool requires complete hashed result bundles, matching sample identifiers, metadata and contrast, and compatible PyDESeq2 designs. `mode=both` compares paired expression profiles as well as differential-effect direction and adjusted-P overlap. It creates new comparison figures/tables owned by this task without refitting or changing either parent. Read the measured summaries and embed the new figures in an illustrated Results report; identify which definition is left/right. Missing adjusted P-values are excluded from the common finite test universe, not treated as nonsignificant. Retain original fitting warnings. These same-cohort comparisons describe robustness, not independent replication. If parents changed or an older snapshot lacks hashes, create a fresh link after reviewing the completed parents.

Keep the denominators separate: expression-profile correlations use shared input features, while differential-effect correlations and FDR overlap use `effect_correlation_feature_count` / `common_finite_test_count`. Do not substitute the larger shared-feature inventory for the number of compared effects. Review minimum/median paired agreement and count-depth ratios as well as means; strong average concordance can coexist with influential discordant samples and unstable individual significance calls.

A linked task is a full analysis conversation, not a chat-only summary. Use the same judgment as for ordinary tasks: brief results, clarifications and the initial readiness message can stay in chat, including short cross-task comparisons. Decide whether longer results, visual material or findings with lasting summary value benefit from Results; do not apply a rigid word threshold or publish merely because tasks are linked. Honor an explicit report request. When a report is appropriate, load scientific-reporting, verify the relevant original aggregates with `read_linked_result`, and use `publish_report` to save it in this task's workspace. Include source attribution, the comparison and its limitations; give a concise chat summary instead of duplicating the full report. This must not require rerunning analyses merely to populate Results.

When new computations are requested and supported, use the normal analysis/report workflow and include this task's registered tables and figures. Parent result IDs are evidence references, not automatically embeddable local artifacts: do not pass them as this task's `artifact_ids`, invent figures, or copy private outputs to bypass ownership. A synthesis report may contain verified findings without embedded parent figures. Never claim the report is in Results unless publication succeeded; report errors explicitly and retain the useful chat answer.

## Assay and model provenance in synthesis

Preserve cohort/study/accession and patient/draw/aliquot overlap for every linked view, including different encodings or public mirrors. The same patients in gene/repeat/peak matrices or nested handoffs remain one evidence source, not independent validation. Keep specimen, assay chemistry, feature definition/hash, method/resource version, supported scope and V0-V4 evidence with each aggregate claim.

Before a joint method, inspect current compatible tasks/resources and confirm sample joins locally. A prior result/handoff does not import weights, references, raw reads or execution authorization. Retain missing blocks, incompatible scales, source disagreements and unfinished checks instead of presenting a generic joint AUC. Parent originals/reports remain unchanged.

Read [source notes](references/evidence.md) for actual access and evidence limits.

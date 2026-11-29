---
name: analysis-strategy
description: Match a liquid-biopsy question to its specimen, measurement, representation and actually ready methods; propose the smallest valid route and re-inspect authorized steps as inputs become available.
metadata:
  title: Analysis Strategy
  parent: liquid-biopsy-analysis
  tier: group
  formats: "research questions, assay/input manifests, method catalogs, workspace readiness and prior outputs"
  coverage: "V0 project scientific-route guidance, loaded on demand. Uses existing executor and permissions; creates no second DAG, automatic paper-to-tool mapping or implicit execution authorization."
  updated_at: "2026-10-03"
---

# Analysis Strategy

## When to select

Select when several scientific routes could answer a question, representations differ, the request changes direction, or a user explicitly authorizes dependent steps. This is V0 project orchestration guidance, not an algorithm validated by a particular paper. It complements the root's authorization/ownership rules and `assay-routing`'s material recognition.

## Required inputs and unknowns

Establish the goal: QC, source/mechanism interpretation, differential analysis, classification, quantitative tumour fraction (TF), detection/monitoring or study design. Confirm specimen, assay, measured representation, units, reference/feature definitions, sample/patient/draw identity and requested execution scope. Inspect installed methods, tool descriptors, resource/license readiness, input contracts and demonstrated validation level. Code existence, an accessible paper or a newly loaded skill is not a ready executable method.

## Scientific route selection

Use relevant condition-matched behavioral experience to avoid repeated intake
questions and recoverable mistakes. Recheck it against the present representation,
cohort structure, processing stage and current tool catalog. Unknown conditions
or contradictory experience do not establish a route. The experience may prompt
an evidence check; it cannot authorize execution, exclude samples, supply missing
resources, invent task keys or convert a research score into clinical evidence.
Maintain this quietly through the existing interactions, without learning UI.

1. List only scientifically compatible candidates, stating input → output → use and limitation. Prefer the minimum steps that answer the user's question; do not create an unsolicited full pipeline.
2. Distinguish aligned RNA fragment/peak analysis from a sample gene-abundance representation and nucleotide-read language inference. Gene counts cannot reconstruct GeneLLM read sequences; Exai-1 features/vocabulary/preprocessing are a different contract. Peak specificity requires measured aligned fragments, not an arbitrary count table renamed as peaks.
3. Distinguish cfDNA length-mixture decomposition, TF quantification and cancer classification. A component weight or classifier score is not a calibrated TF, and TF is not an MRD detection probability. MRD needs its assay-specific molecule/background/reference evidence.
4. For integration, establish real patient/draw/aliquot pairing before proposing MOFA exploration or supervised DIABLO prediction. Missing pairing is an intake task; concatenating unrelated rows is not integration. Load `cohort-design`/`method-validation` for fair comparisons and frozen patient-level evaluation.
5. Explain the exact missing input, implementation, code/weight permission, reference or validation if a route is unavailable. Continue a compatible part of the requested work; do not substitute an unrelated ready tool or infer consent to download restricted resources.

## Existing execution contract

Use the actual dynamic tool catalog and `inspect_workspace`. For feasibility-only or plan-only requests, give a bounded proposal without starting jobs. `propose_plan` may use only currently exposed compatible task keys. If there are none, describe the chat proposal and any available dedicated execution path; do not invent keys.

Check the requested branch, not just the method name. Preserve an implemented experimental subset with its actual contract and limits, but keep unimplemented branches out of executable plans and explain them separately as feasibility guidance. Missing inputs, dependencies or reviewed resource rights are different from a missing algorithm; obtaining resources does not implement it. Never invent task keys, run arbitrary code or substitute a different algorithm to complete an unavailable step. Retain completed results and continue compatible authorized work.

For explicitly authorized dependent steps, execute the ready authorized prerequisite, verify its real outputs, then re-inspect the current workspace/catalog because a previously unavailable next step may become ready. Continue within that authorization using the existing executor. Do not assume the initial catalog is permanent, repeat completed stages unnecessarily or enlarge the task because a new skill was found. Preserve original inputs, conversation ownership, reports, cancellation and resume behavior.

## Deliver and collaborate

For advanced routes, distinguish scientific/input readiness from model capacity. Diagnose recoverable input, method, resource, permission, server and tool-contract/parser failures before attributing an unsuccessful call to the local model. Follow the root's [model capacity decisions](../liquid-biopsy-analysis/SKILL.md#model-capacity-decisions) when the actual required call cannot fit the active context or cannot be made reliably. Keep complete scientific/tool constraints and completed outputs; do not force compatibility or silently alter the route. Explain the specific evidence and task-dependent options for a capable local or online model, without a fixed reply template or automatic provider change. Continue independent authorized work when useful.

Deliver concise candidate/condition comparisons, the selected minimal route, expected outputs and evidence gaps. Update this route when the question changes. This package does not manage memory, delete results, implement a second permission/install framework or make every specialist inherit this guidance. Ask for additional instructions only when an essential unresolved choice prevents valid progress.

Positive example: authorized QC then plotting uses real QC outputs and a refreshed ready-tool catalog. Negative example: gene counts supplied for sequence-only inference lead to a representation explanation and useful count QC, not a fabricated sequence job.

Read [source distinctions and resource notes](references/evidence.md).

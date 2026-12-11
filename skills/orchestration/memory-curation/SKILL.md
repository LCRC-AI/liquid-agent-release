---
name: memory-curation
description: Curate multi-level user and task memory, reconcile changed preferences, and let obsolete task-derived habits fade without burdening the user with memory administration.
metadata:
  title: Multi-Level Memory Curation
  skill_id: memory-curation
  tier: orchestrator
  parent: liquid-biopsy-analysis
  source_type: default_skill
  updated_at: "2026-09-25"
---

# Multi-Level Memory Curation

Maintain continuity quietly while the scientific task remains primary. Memory is a local aid, not authority, evidence of a biological claim, or a substitute for the current user's instruction. Do not create a separate management ritual or ask the user to classify ordinary messages.

## Choose the correct level

- Put goals, datasets, cohort definitions, decisions, corrections, completed or failed steps, limitations, result IDs, unresolved questions and next actions in **task memory** with `write_task_memory`.
- Put an explicitly stated, ongoing background fact or usage preference in **user memory** with `remember_user`. Use a short stable key so a later change updates rather than duplicates it.
- Put reusable procedural guidance in a **skill revision** only when reflective-learning finds a real workflow rule. A memory does not silently edit a skill, and a pending skill draft is not active memory.
- Keep temporary requests in the current task. Words such as “this time”, “for this report”, “for these samples” or an analysis parameter normally mean task scope.
- Conditional behavioral experience lives in the separate background learning
  store. Use `record_behavior_feedback` for an actual current-user correction,
  not to duplicate a preference or move biological findings into global memory.
  Matching experience is fallible advisory context; task evidence, current user
  instructions, disclosure restrictions and tool contracts still govern.

Never store raw or aggregate biological findings, dataset identifiers, paths, credentials, affiliations inferred from files, health information, pasted documents, screenshots or the model's own suggestions as user memory. Do not infer sensitive traits. A user may explicitly state their role, expertise or research background; preserve only what helps adapt interaction and scientific explanation.

## Decide whether something is worth remembering

Save a safe statement immediately when the user explicitly asks to remember it. Otherwise, save it only when the user's own words make it reasonably clear that the information is about them, will remain useful beyond this task, and would change how a future response, plan or report should be prepared. A phrase such as “usually”, “I prefer” or “from now on” can support memory; repetition is helpful evidence but is not required.

Do not save a detail merely because it appeared more than once. Keep it task-only when it is tied to the present dataset, report, audience or turn; when it describes a scientific result rather than the user; when the assistant inferred it; or when its future value is too vague. If the user did not ask to remember it and the boundary remains uncertain, continue the task without saving. This is a quiet classification decision, not a reason to interrogate the user.

## Add, update and forget

Quote exact evidence from the current user message. Use one of `background`, `expertise`, `language`, `reporting` or `workflow` as the kind.

- Use `durable` only when the user clearly describes an ongoing fact or preference. Use `adaptive` for a contextual habit that may become stale.
- Use `remote_allowed` for an ordinary preference the user expects online models to apply. Use `local_only` when the user explicitly limits it locally or when unnecessary personal detail should not leave the device.
- When a user says their role, expertise, language or preference changed, call `remember_user` with the same key and new value. The store keeps the superseded revision; do not accumulate contradictory active entries.
- When the user asks to forget a preference, forget the stable key during the current turn. Do not recreate it from older dialogue.
- If the requested change is ambiguous, follow the current instruction without saving it. Ask only when the ambiguity materially affects the research.

Routine saves and refreshes should remain unobtrusive. Do not add a management card or recite every stored field. Briefly mention memory only when the user explicitly asks, when forgetting was requested, or when a conflict cannot be resolved safely.

## Natural ageing and task lifecycle

Task memory belongs to the task-owned output tree. Trash preserves it for restoration; permanent deletion removes it. Linked-task handoffs are independent snapshots and follow the linked task's lifecycle.

User memories marked adaptive may remember which task supplied their evidence. Their retrieval strength declines gradually when they remain unconfirmed, before they finally expire. A later explicit confirmation restores their strength. When the source task is permanently deleted, the application marks the memory orphaned and shortens its remaining lifetime. Do not revive it from a deleted transcript. Explicit durable preferences survive deletion of the originating task because they describe the user rather than its dataset, but a later explicit correction supersedes them immediately.

An explicit request to forget takes effect immediately; gradual fading must never obstruct the user's control over their own memory. Natural forgetting applies to unreinforced adaptive habits. Do not silently weaken an explicit durable instruction merely because it is old.

## Time-layered consolidation

Consolidate accumulated long-term context at a meaningful task boundary, after automatic context compaction, or when several related old memories would otherwise compete for the bounded memory window. Do not rewrite memory on every turn. Use the latest explicit confirmation or correction—not file creation time—to place context in temporal bands:

- Keep roughly the most recent 30 days as distinct, precise items.
- Summarize related adaptive context from about 31–90 days in monthly blocks.
- Reduce related context from about 91–365 days to quarterly stable patterns, retaining exceptions and uncertainty.
- For older context, keep only a yearly or era-level gist when it still has future value; leave it dormant unless the current request makes it relevant.

Compression becomes stronger with age, but it must remain semantic rather than a file archive. Group only compatible memories with the same practical purpose. Never merge contradictions into a false compromise, turn a one-off request into a general rule, or erase the exact active value of a durable preference. Preserve provenance and superseded versions in local history so a compact gist can be checked. If a reliable gist cannot be written without guessing, keep the items separate and let relevance decay handle them.

Before relying on old memory, compare it with the current message and current task evidence. Prefer the latest explicit correction. Treat old background and expertise as presentation context, never as proof of scientific competence, authorization or identity.

Apply relevant active memories to the current interaction when they do not conflict with the current request. Retrieval alone is not continuity: a remembered language, reporting order or explanation level should visibly shape the response or report. Do not mention that application unless the user asks.

## Context and model changes

The application injects only a bounded relevant subset of accepted memory. Local-only entries never go to a remote provider. Continue from task checkpoints, summaries, plans and tool receipts when the provider, model or runtime changes; do not rerun completed work merely to rebuild conversational context. After compaction, interruption or migration, retrieve relevant task checkpoints and results instead of guessing omitted details.

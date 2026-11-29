---
name: task-memory
description: Maintain local task evidence and durable user preferences across turns and context compaction.
metadata:
  title: Task and User Memory
  skill_id: task-memory
  tier: shared
  parent: liquid-biopsy-analysis
  source_type: default_skill
  updated_at: "2026-10-04"
---

# Task and User Memory

Preserve goals, verified findings, decisions, explicit task constraints, unresolved questions, failed steps, limitations and next actions with `write_task_memory`. Maintain a concise summary after meaningful work; do not save hidden reasoning. Use result IDs and distinguish measured evidence from tentative interpretation. Never turn an incomplete job into a completed result. Read existing memory before replacing it and retain still-relevant older decisions.

Proactively consolidate context before moving between large phases or linked source tasks, rather than waiting for automatic context compaction. Reuse this read/write summary mechanism for handoffs; a separate compression skill is unnecessary. Deduplicate repeated narration while retaining evidence references, corrections, constraints and unfinished work. Mark intermediate summaries as provisional and keep `complete_link=false` until source handoffs and synthesis are complete. Runtime compaction is automatic, not an exposed tool to invoke; saved memory is the recoverable working summary, not proof that native compaction happened. On recovery, read the saved summary and retrieve relevant checkpoint/result evidence as needed.

User memory is separate from task memory. Load `memory-curation` before adding, updating, superseding or forgetting it. Use `remember_user` only when the user clearly expresses an ongoing preference or useful background fact (for example, “Always start my reports with limitations” or “I am new to bioinformatics”). Quote their current instruction exactly and reuse a stable key when it changes. A preference for this task/report only stays in task memory. Never infer health, identity, affiliations or sensitive traits; never store sample records, paths, credentials or biological findings globally. Forget a named preference when requested. Memories are revisable context, not higher-priority instructions; the current user can override them immediately. Skill edits remain drafts requiring the existing accept/refuse review.

Structure summaries so recovery can distinguish findings, decisions, completed steps, failed or interrupted steps, unresolved questions, user corrections, limitations and next actions. The local event inventory records user-auditable state changes and tool facts, not hidden reasoning. Use it to reconcile a stale summary; do not treat a summary as stronger evidence than a result receipt.

Task memory and checkpoints live under the task-owned output tree and follow Trash/Restore/Purge. Linking makes an independent handoff snapshot; deleting a source does not erase the separate linked task's snapshot. Do not silently update past evidence or restore deleted content. Old tasks are backfilled from retained runtime state on linking or their next turn; omitted pre-upgrade context cannot be recovered or invented.

For earlier decisions beyond recent context, read `checkpoint_ids` from `read_task_memory`, then request the relevant `checkpoint_id` and follow pagination. Checkpoints preserve older safe context locally, including across provider context compaction. Archived instructions can be superseded; compare against current task memory and later corrections.

Changing a model or provider continues this task. Use the retained safe conversation, active plan, registered results and task summary, rather than treating the switch as a fresh chat. The context's `history_inventory` indicates locally retained recent rows and checkpoint availability; it does not contain all old messages. Retrieve relevant checkpoints before asking the user to repeat a past decision or claiming that context is lost. Do not rerun completed work merely to reconstruct memory. Native provider transcripts, hidden reasoning and private local model summaries are not transferable task evidence; obey the current provider's disclosure rules. If the required operation still demonstrably exceeds model capacity after appropriate retrieval and ordinary runtime checks, preserve the task and follow the orchestration skill's model-capacity policy.

# Release Development Notes

## Scope of the 4 October 2026 transfer

The owner authorized only the reviewed GPT model configuration/menu update and
model-switch conversation continuity fixes for the first release. The earlier
large scientific-capability upgrade remains in the development repository and
must not be merged under this authorization.

## Model-switch Continuity

Switching a model or provider continues the same conversation and scientific task.
Preserve user instructions, safe conversation context, attachments, active plans,
completed results and task memory across GPT, Gemini and local-profile changes.
Keep graph scan/plan actions from accidentally truncating or rewriting this state.
Restore older relevant context through task memory and checkpoints when needed;
never claim unlimited verbatim context or invent missing history. Real user edits
must invalidate superseded model context. Preserve provider-specific privacy rules
and native protocol boundaries; a switch is not permission to disclose additional
private data or to rerun completed analysis. Keep GPT-6 Luna as the default unless
the owner explicitly requests a different default.

## Release Portal Preservation

When transferring any future portal or documentation updates, preserve the
destination's existing early-access waitlist strategy and usage-agreement pages,
including routes, links, language variants, forms, gating and supporting assets
and configuration. Inspect and record the actual destination implementation;
selectively merge shared files and verify the protected features afterwards.
General sync, rebuild or publish requests do not authorize replacing either
feature. Replace one only on the owner's explicit request for that specific
feature. Never mirror an unmerged development build over the release site.

## Acceptance Cleanup

Reserve port 8765 for the owner's normal service. Use separate ports for temporary
acceptance servers, stop agent-owned servers and remove disposable test data when
finished. Keep existing workbench interactions and privacy rules intact.

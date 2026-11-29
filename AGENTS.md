# Release Development Notes

## Selective Release Transfers

This standing owner instruction applies to every future development-to-release
transfer. Merge only the functional changes explicitly selected by the owner,
with their necessary supporting code and focused documentation/tests. Use scoped
file and hunk comparisons; do not replace the release repository with a development
snapshot or include unrelated updates because they share a file.

Preserve release-specific installation, native packaging, resource discovery,
application version/update handling and release entry points. Modify those parts
only when they are explicitly included in the owner's requested scope. Build and
validate the merged release sources, and verify that unrelated destination
implementation remains intact. The 3 October 2026 and subsequent large updates
remain excluded until the owner separately authorizes their transfer.

## Scope of the 4 October 2026 transfer

The owner authorized only the reviewed GPT model configuration/menu update and
model-switch conversation continuity fixes for the first release. The earlier
large scientific-capability upgrade remains in the development repository and
must not be merged under this authorization.

## Scope of the 11 October 2026 transfer

The owner additionally authorized today's focused local-model updates: seven
cross-platform Ollama catalog additions, existing Qwen/Muse download eligibility
repairs, local-model selection feedback and compact layout, and aligned sidebar
dropdown arrows. Keep the eleven-entry catalog's actual model files separate from
inference admission; check supported platform and disk for downloads, and memory
when explicitly selecting a model. Preserve existing model profiles, conversation
continuity, privacy and cloud configuration. Linux/WSL2-only managed recipes are
excluded at the owner's request.

The 3 October and subsequent large scientific/product updates remain excluded.
Apply focused patches to shared files; preserve the release workbench entry point,
external portal destination, native packaging and update mechanisms. This local
repository transfer does not authorize rebuilding or publishing release installers
or changing the separate public portal.

## Scope of the 13 October 2026 transfer

The owner authorized today's focused Gemini model/API updates and named API-key
management: four reviewed Gemini choices, provider-specific named key libraries
with one explicit default, legacy-key migration, direct model switching without
repeated key dialogs, and the provider-select arrow spacing fix. Include only
their necessary supporting code, documentation and focused regression tests.

Preserve GPT-6 Luna as the overall default, existing local-model support,
conversation continuity and all release-specific installation, packaging,
resource discovery, version/update handling and entry points. The 3 October and
subsequent large scientific/product updates remain excluded. This transfer does
not authorize rebuilding or publishing installers or changing the separate
public portal.

## Scope of the 29 November 2026 V0.2 source transfer

The owner selected the V0.2 product and its V0.2-261128 update for receipt.
The [V0.2 version record](docs/releases/v0.2.md) describes the selected
scientific methods, workbench, local learning, figures and model catalog.
Historical October transfer limits above describe those earlier deliveries.
The owner subsequently included the 10 November skills review as V0.2-261110.
It covers the reviewed analysis guidance, evidence, routing and related runtime
changes. V0.2-261128 retains its model and workbench updates. Private promotional
materials and development validation records remain in the development repository.
Binary signing, release tags and updater versions follow the established release process.

## Model-switch Continuity

Switching a model or provider continues the same conversation and scientific task.
Preserve user instructions, safe conversation context, attachments, active plans,
completed results and task memory across GPT, Gemini and local-profile changes.
Keep graph scan/plan actions from accidentally truncating or rewriting this state.
Restore older relevant context through task memory and checkpoints when needed;
never claim unlimited verbatim context or invent missing history. Real user edits
must invalidate superseded model context. Preserve provider-specific privacy rules
and native protocol boundaries; a switch is not permission to disclose additional
private data or to rerun completed analysis. Use the defaults recorded for the selected product version and preserve
explicit user model selections.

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

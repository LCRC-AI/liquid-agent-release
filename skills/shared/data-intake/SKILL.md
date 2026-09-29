---
name: data-intake
description: Inspect and safely prepare attached liquid-biopsy files, archives, sample manifests and provenance before analysis.
metadata:
  title: Data Intake and Provenance
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "archives, manifests, all supported assay formats"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-09-05"
---

# Data Intake and Provenance

## Intake
Load `local-data-privacy` before inspecting attached data. Inspection happens in
local tools; only useful aggregate evidence is returned to the model. Full local
headers, records and reports are not model context.

Record the selected source, file type/count/size, assay, organism, reference assembly, sample identity and available metadata. Inspect representative headers and nonempty content. Distinguish raw inputs, supplied processed measurements and this conversation's generated outputs.

Archives may contain many subsets: list members first, check expected uncompressed size and free space, reject traversal/absolute paths and unsafe links, then extract only into the conversation workspace. Never expand a large archive speculatively or modify the original.

## First useful round
Offer a bounded first analysis appropriate to the input: input QC, a representative signal view, and a dataset-wide distribution with clearly stated sampling. Do not require every modality to pass through the same preprocessing. If user asks a question only, answer it without starting expensive work.

## Provenance record
For each artifact retain source identity, task parameters, software/reference versions, sample counts, exclusions and whether coverage was exhaustive or sampled. Hash manageable files; for very large inputs record size/mtime and the fingerprint method rather than claiming a checksum not computed.

## Restart and reuse
Reuse only verified outputs belonging to this conversation and compatible parameters. A new chat starts with raw/supplied inputs, not deleted-chat ledgers. Incomplete files are not completed tasks. Resume at a validated sample/checkpoint; explain which work must repeat. Purge deletes owned outputs only, never attached source files.

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

---
name: data-intake
description: Inspect and safely prepare attached liquid-biopsy files, archives, sample manifests and provenance before analysis.
metadata:
  title: Data Intake and Provenance
  parent: liquid-biopsy-analysis
  tier: shared
  formats: "archives, manifests, all supported assay formats"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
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

## File roles and resource readiness

Retain sample/patient/draw/aliquot, specimen, assay/mark, run/batch and technical-replicate identity locally. Record molecular material, representation, value scale/units, genome/annotation, feature vocabulary/order/hash and the method's actual required fields. Unknown identities stay unknown; lightweight QC need not invent a full clinical manifest.

For blood-derived measurements, record available collection-tube/additive, processing delay and temperature, centrifugation/cell-removal steps, extraction, storage/freeze-thaw and library-selection details. For cfDNA, retain available high-molecular-weight cellular-DNA contamination evidence. Compare handling with the actual assay/tube protocol; do not impose one EDTA or stabilizing-tube time limit across products. Missing metadata limits the affected interpretation, not every compatible inventory or processed-table QC operation. Read the [preanalytical source note](references/evidence.md#preanalytical-handling) when handling differences affect a conclusion.

Declared matching IDs do not independently verify specimen identity. When suitable measured genotypes and a compatible tool are available, consider SNP-fingerprint concordance for plasma/WBC/tumour pairs, sample swaps and cross-sample contamination. Keep index/barcode and extraction/run provenance when relevant; a file checksum is not a biological fingerprint. Report unavailable checks as unchecked, without fabricating genotypes or requiring a new identity-analysis workflow for every supplied table.

Distinguish directory presence, metadata-only, partial payload, verified processed/raw inputs and method-specific reference/weight readiness. Check signature rather than suffix, cached and actual archive manifests where bounded, expected files/roles, declared bytes and computed versus publisher hashes. A historical integrity receipt is not a present payload. GSE136651 RAW.tar contains gene-abundance TSVs; GSE182824 contains BW tracks; GSE137140 is a miRNA array. Do not infer read readiness from RAW naming.

For large raw/matrix resources inspect bounded local metadata and role summaries first. No blanket recursive load, speculative extraction, mutation of originals or raw table upload. For protein studies retain platform-matched erythrocyte/platelet/clotting marker coverage and sample handling with `plasma-proteomics`; unmeasured markers do not certify cleanliness (C14).

## References

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

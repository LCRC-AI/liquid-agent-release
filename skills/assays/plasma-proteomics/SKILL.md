---
name: plasma-proteomics
description: Interpret plasma protein abundance from mass spectrometry or affinity platforms with assay-specific QC and identification uncertainty.
metadata:
  title: Plasma Proteomics
  parent: assay-routing
  tier: specialist
  formats: "mzML, mzTab, peptide/protein abundance matrices, affinity assay tables"
  coverage: "Professional guidance; execution requires a compatible ready tool from inspect_workspace."
  updated_at: "2026-11-10"
---

# Plasma Proteomics

## Representation
Distinguish spectra, peptide identifications, protein summaries and affinity-platform normalized units. Require platform, feature identifiers, calibration/normalization, batch and sample metadata. Protein groups are not necessarily individual proteins.

## QC and modelling
For mass spectrometry retain identification confidence, peptide-to-protein mapping and missingness mechanism. For affinity assays inspect controls and platform-defined units; do not equate relative signal to molar concentration. Examine dynamic range, missingness, dilution and batch before imputation or differential analysis.

Choose transformations and modelling appropriate to the supplied scale. Preserve a holdout before selecting proteins or imputing/scaling. Report effect sizes, multiple-testing policy and cross-platform limitations.

Olink NPX is already a relative log2 measurement: declare `log_abundance` with NPX units, retain valid negative values, and do not log it again or treat it as RNA counts. Compare the same assay across compatible samples; equal NPX across different assays is not equal concentration. Keep assay/reagent IDs, platform/panel versions and normalization provenance. A shared protein name or UniProt ID does not make Olink, SomaScan and MS values directly interchangeable; cross-platform combination needs analyte mapping and appropriate calibration/validation.

For Olink across projects/batches, check the delivered normalization and overlapping bridge-sample design rather than assuming NPX is aligned. For SomaScan, record assay version, matrix, RFU/transform and whether data are pre- or post-ANML, including reference and QC/scale factors. ANML can reduce technical variation but can also attenuate biological associations in some populations; use study-appropriate sensitivity checks, not a universal instruction to apply or discard it. Neither bridging nor ANML is implemented by generic matrix QC.

## Capability and output
Raw spectra require a proteomics engine; do not pass mzML to DNA tools. If unavailable, explain the external processing/export needed. For compatible registered tables, show QC/missingness and abundance views without claiming new protein identification. Biomarker associations require independent validation and cannot establish diagnosis.

## Available table operations

`configure_assay` can stage a `plasma-proteomics` contract with declared `abundance` or `log_abundance` and units, without editing the source or running analysis. The local engine validates a processed feature-by-sample table and generates missingness, distributions, feature profiles and exploratory PCA. Non-detections remain missing. It does not identify peptides from raw spectra, normalize platform controls or fit a protein differential model. Do not label these exploratory displays as protein identification or substitute an RNA count contrast.

## Checkable sample-quality sources

Review erythrocyte, platelet and coagulation panels using the source study's versioned Table EV2 identifiers and platform mapping (C14). Verified illustrative erythrocyte markers include HBA1/HBB/HBD and CA1/CA2; platelet examples include TLN1/MYH9/ACTN1; clotting-associated FGA/FGB/FGG, PPBP/THBS1 and PF4V1 have source-dependent direction and overlapping biology. These are examples, not the full reference panel or universal cutoffs. Report measured-marker coverage, missing markers, plasma/serum handling, batch and relevant independent quality evidence. Absence from the platform is not absence of contamination. Biological inflammation can also affect a coagulation marker.

Use the complete supported reference panel rather than cherry-picking the strongest candidate. Verify gene/protein/protein-group mapping; do not copy an MS intensity/ratio threshold into Olink/SomaScan units. Current matrix QC may describe supplied measurements but does not itself implement the author's contamination index. N07 must establish the requisite quantitative/metadata layer before numeric reproduction.

For bead-enriched workflows, also retain bead/buffer chemistry, centrifugation, anticoagulant and platelet/PBMC contamination evidence. The 2025 comparative study shows that some enriched workflows can amplify cellular carryover into many additional protein detections. More detected proteins do not alone prove cleaner or deeper circulating biology; these workflow-specific findings neither replace the 2019 quality panels nor establish a universal bead-method cutoff.

EV/particle-enriched proteins differ from bulk plasma proteins and from EV RNA; preserve isolation/non-vesicular contamination and peptide-to-protein identities with `extracellular-vesicles` (C13).

## Peptide-feature statistics contract

For MSstats-derived Python work preserve peptide/precursor/transition identity, protein group, run, condition, subject, technical replicate, scale, missing/censoring and reference role. A protein matrix cannot recover peptide evidence. Normalization, protein summarization, missingness/AFT assumptions and contrast inference require declared supported designs and numerical reference checks. Do not replace missing values with arbitrary zero, silently discard subject/batch/time, or label generic MixedLM p-values as MSstats 4.0 (D5).

DDA/DIA, independent/paired/time-course designs and original-version versus later-version behavior have separate validation scopes. If the current typed engine supports only QC or a narrower contrast, report that precise boundary and continue compatible authorized work. Neither guide text nor package installation establishes V2 method agreement.

Use `configure_proteomics_statistics` for the implemented feature-statistics subset.
Read its current typed contract before configuring; the file-role keys are internal
tool arguments, not scientific information the user needs to supply:

- `input_format="canonical"`: `files={"features": "local:<returned handle>"}`.
- `input_format="maxquant"`: `files={"evidence": "local:<returned handle>", "protein_groups": "local:<returned handle>", "annotation": "local:<returned handle>"}`.
- `input_format="spectronaut"`: `files={"export": "local:<returned handle>", "annotation": "local:<returned handle>"}`.

Each value must use its own actual returned handle or relative source filename;
the placeholders above are not usable handles. `canonical` names the format,
while `features` names its file role. If validation rejects argument structure,
correct it from the schema and safe role hints before asking the user about
internal keys. Keep declared Run, BioReplicate, design, normalization, missingness
and contrasts unchanged; ask the user when scientific declarations are genuinely
missing. Configuration stages inputs without fitting or authorizing execution.

Every named contrast must explicitly map every measured `Condition`, including
`0.0` for conditions uninvolved in that comparison. For three conditions, a
two-condition comparison still needs all three keys. Inspect actual condition
identities before configuration; never drop a condition, infer a new comparison
or silently fill a missing scientific weight. A contrast coverage diagnostic is
an input-contract correction, not evidence of model non-estimability or residual
degrees-of-freedom failure. Correct the contract and inspect readiness before
proposing execution.

## Sources

Read [source notes](references/evidence.md) for applicability and provenance. These sources inform guidance; they do not establish validation of the current dataset.

## Bounded OpenSWATH result-table conversion

Select `profile: dia_openswath` and `input_format: openswath` with `files: {export, annotation}` only for an actual OpenSWATH aggregate transition-area TSV and explicit physical-filename Run/Condition/BioReplicate annotation. Expand matched fragment annotation/area vectors; preserve original opaque transition IDs and unavailable product charge as NA. Fixed target-only `m_score <= 0.01` filtering retains missing/filtered cells as NA, never zero. Do not invent subjects, fractions, time intervals or infer charges from transition strings. Bounded complete-protein/run research subsets are not the full study. This independent V1 converter does not inherit prior converter V2 claims and does not run OpenSWATH, PyProphet, TRIC or spectrum identification. Existing design, input and contrast gates still apply.

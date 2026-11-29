---
name: cancer-research
description: Cancer research interpretation skill for liquid-biopsy grouped comparisons, subtype labels, HER2-like analyses, response monitoring, biomarker framing, and cautious result reporting.
license: Project documentation; Apache-2.0 if the repository is distributed under that license.
metadata:
  parent: liquid-biopsy-analysis
  tier: shared
  title: Cancer Research Interpretation Skill
  skill_id: cancer-research
  domains:
    - cancer research
    - oncology
    - biomarker analysis
    - translational research
  source_type: default_skill
  updated_at: "2026-10-03"
---

# Cancer Research Interpretation Skill

## Scope

Use this skill when Liquid Agent summarizes cancer-related liquid-biopsy analyses, grouped comparisons, HER2-like subtype work, response monitoring, or biomarker-oriented cfDNA/ctDNA outputs.

## When To Use

- The user asks what analysis results mean biologically or clinically.
- A report must describe group separation, subtype association, outliers, or candidate biomarkers.
- The agent must suggest next analyses after seeing cfDNA, ctDNA, fragmentomics, methylation, CNV, or variant outputs.

## Practical Heuristics

- State whether evidence concerns exploration, cohort association, independent prediction validation, or clinical utility studied by the source; current research outputs do not become clinically actionable by wording.
- Prefer language such as "consistent with", "suggests", or "worth follow-up" for exploratory results.
- For cancer subtype questions, check label provenance and class balance before interpreting separation.
- If the analysis uses HER2 or another receptor/subtype label, keep assay source and label ambiguity visible.
- Suggest validation on independent cohorts before treating an observed separation as a biomarker.

## Red Flags

- Overinterpreting UMAP/t-SNE/PCA separation without quantitative validation.
- Ignoring class imbalance when a minority clinical group drives model behavior.
- Treating exploratory liquid-biopsy signatures as clinically validated without external testing.
- Reporting patient-level conclusions from dataset-level exploratory analysis.

## Liquid Agent Workflow Implications

- Result interpretation should stay grounded in generated summaries, figures, and metadata.
- Autopilot follow-ups should be justified by observed signals, such as outliers, strong group differences, CNV burden, VAF patterns, or raw-signal anomalies.
- Reports should clearly list output locations and blockers so a biomedical collaborator can audit the run.

## Diagnosis, prognosis and intervention are different evidence

Preserve study population, collection setting, specimen/assay, stage spectrum, comparator, threshold, follow-up and endpoint. Case-control discrimination, asymptomatic screening PPV, prognostic association and treatment benefit answer different questions. A modeled mortality benefit is not an observed mortality trial (C3); fragmentome TF decline is not proof of therapeutic efficacy (C2). For serial MRD use `mrd-longitudinal-interpretation`, including neutral/negative intervention trials rather than citing prognostic positivity as proof of benefit.

For cfRNA interpretation, host-organ response can contribute disease-associated transcripts; liver-associated RNA does not by itself prove liver metastasis (C10). Multi-analyte incremental performance needs `multi-analyte-biomarker-studies`, patient-independent validation and fair single-view comparators. A paper's cancer score or performance is never this dataset's measured result.

## Evidence Notes

This skill should absorb future expert habits through `/skills remember` and paper-derived updates through `/skills ingest`.

Read [source notes](references/evidence.md) for actual access and evidence limits.

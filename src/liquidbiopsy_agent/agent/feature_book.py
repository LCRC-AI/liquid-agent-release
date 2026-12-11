from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence


@dataclass(frozen=True)
class FeatureSpec:
    key: str
    title: str
    modality: str
    description: str
    input_signals: tuple[str, ...]
    profile_attrs: tuple[str, ...]
    task_sequence: tuple[str, ...]
    expected_artifacts: tuple[str, ...]
    qc_checks: tuple[str, ...]
    interpretation_limits: tuple[str, ...]
    trigger_terms: tuple[str, ...]
    priority: int = 100


@dataclass(frozen=True)
class UserAnalysisIdea:
    objective: str
    modalities: tuple[str, ...]
    label_hints: tuple[str, ...]
    comparison_requested: bool
    requested_outputs: tuple[str, ...]
    task_bias: tuple[str, ...]
    confidence: float


_FEATURE_SPECS: tuple[FeatureSpec, ...] = (
    FeatureSpec(
        key="archive_inventory",
        title="Archive inventory and safe extraction",
        modality="dataset-preparation",
        description="Confirm compressed dataset contents before any biological interpretation.",
        input_signals=("tar", "tar.gz", "tgz", "zip"),
        profile_attrs=("compressed_archives",),
        task_sequence=("prepare_dataset_archives",),
        expected_artifacts=("archive extraction record", "raw_extracted files", "explicit skipped-member count"),
        qc_checks=("unsafe archive paths rejected", "supported liquid-biopsy files counted", "original archives preserved"),
        interpretation_limits=("Archive preparation is not biological analysis; it only makes hidden inputs visible."),
        trigger_terms=("archive", "compressed", "tar", "zip", "extract"),
        priority=0,
    ),
    FeatureSpec(
        key="fragment_length_profile",
        title="Fragment length and fragmentomics profile",
        modality="fragmentomics",
        description="Summarize cfDNA fragment length structure and related fragmentomics signals.",
        input_signals=("bed", "bed.gz", "bam", "cram", "fragment table", "frag_summary"),
        profile_attrs=("frag_dirs", "blood_candidates"),
        task_sequence=("blood_preprocessing", "cohort_pipeline", "cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization"),
        expected_artifacts=("fragment length summary", "fragment length plot", "sample-level fragmentomics table"),
        qc_checks=("minimum fragment count", "empty or malformed intervals", "sample-level missingness"),
        interpretation_limits=("Fragment-size shifts are exploratory unless validated against assay and cohort context."),
        trigger_terms=("fragment", "fragmentomics", "fragment length", "length profile", "bed"),
        priority=10,
    ),
    FeatureSpec(
        key="cnv_burden_profile",
        title="Copy-number and arm-burden profile",
        modality="copy-number",
        description="Summarize low-pass WGS, coverage-derived, or supplied CNV matrix signals.",
        input_signals=("lpwgs", "ulpwgs", "cnv matrix", "coverage", "bin counts"),
        profile_attrs=("cnv_dirs", "cnv_matrix_tables", "preprocessed_bin_dirs", "coverage_inputs", "arm_annotation_tables"),
        task_sequence=("blood_preprocessing", "cohort_pipeline", "cfdna_analysis", "cfdna_visualization", "cfdna_raw_signal_analysis"),
        expected_artifacts=("CNV summary", "arm burden table", "genome-wide or matrix heatmap"),
        qc_checks=("bin coverage", "GC or mappability caveat", "arm annotation availability", "batch and sample coverage"),
        interpretation_limits=("Coverage-like signals should not be interpreted as tumor fraction without a validated CNV model."),
        trigger_terms=("cnv", "copy number", "copy-number", "lpwgs", "ulpwgs", "arm burden", "coverage"),
        priority=20,
    ),
    FeatureSpec(
        key="methylation_region_profile",
        title="Methylation and region-signal profile",
        modality="methylation",
        description="Summarize cfDNA methylation, MeDIP-like, EPIC-like, or region-centered signal tables.",
        input_signals=("methylation matrix", "MeDIP", "cfMeDIP", "region signal", "CpG"),
        profile_attrs=("meth_summary_files", "methylation_matrix_tables", "region_signal_tables"),
        task_sequence=("blood_preprocessing", "cfdna_analysis", "cfdna_visualization", "cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization"),
        expected_artifacts=("methylation matrix summary", "region signal summary", "heatmap or projection"),
        qc_checks=("assay family and value scale", "CpG or region coverage", "missingness", "label coverage if grouped"),
        interpretation_limits=("Do not compare methylation assays without noting assay family, scale, and region design."),
        trigger_terms=("methyl", "methylation", "medip", "cfmedip", "cpg", "region signal", "beta"),
        priority=30,
    ),
    FeatureSpec(
        key="variant_vaf_profile",
        title="Variant and VAF profile",
        modality="variant",
        description="Summarize ctDNA variant tables, VAF distributions, and gene/sample burden.",
        input_signals=("vcf", "maf", "variant table", "VAF"),
        profile_attrs=("variant_inputs", "matched_normal_variant_inputs"),
        task_sequence=("blood_preprocessing", "cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization", "cfdna_analysis"),
        expected_artifacts=("VAF summary", "gene/sample burden table", "VAF plot"),
        qc_checks=("VAF column availability", "depth and panel caveat", "matched-normal or CHIP caveat"),
        interpretation_limits=("Variant presence should not be treated as tumor origin without assay, depth, and matched-normal context."),
        trigger_terms=("variant", "vaf", "mutation", "maf", "vcf", "ctdna"),
        priority=40,
    ),
    FeatureSpec(
        key="signal_matrix_profile",
        title="Supplied signal-matrix profile",
        modality="matrix",
        description="Treat supplied numeric matrices as first-class analyzable liquid-biopsy inputs.",
        input_signals=("CNV matrix", "methylation matrix", "signal matrix"),
        profile_attrs=("cnv_matrix_tables", "methylation_matrix_tables", "signal_matrix_tables"),
        task_sequence=("cfdna_analysis", "cfdna_visualization"),
        expected_artifacts=("sample summary", "feature summary", "heatmap or projection"),
        qc_checks=("sample axis detection", "feature count", "missingness", "label coverage if grouped"),
        interpretation_limits=("Matrix projections are exploratory unless tied to validated labels or independent cohorts."),
        trigger_terms=("matrix", "table", "heatmap", "projection", "umap", "tsne", "pca"),
        priority=50,
    ),
    FeatureSpec(
        key="metadata_group_context",
        title="Metadata and grouped comparison context",
        modality="metadata",
        description="Use sample labels for colouring, grouped summaries, or supervised exploratory models when coverage is adequate.",
        input_signals=("metadata", "labels", "clinical table"),
        profile_attrs=("metadata_profile", "label_tables"),
        task_sequence=("cfdna_analysis", "cfdna_visualization", "cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization"),
        expected_artifacts=("label coverage summary", "grouped table", "label-coloured plot when drawable"),
        qc_checks=("sample ID match rate", "class balance", "label provenance", "supervised-vs-grouped mode"),
        interpretation_limits=("Grouped separation is exploratory and must report class balance and sample coverage."),
        trigger_terms=("metadata", "label", "group", "condition", "status", "her2", "subtype", "response"),
        priority=60,
    ),
)


_MODALITY_TERMS: dict[str, tuple[str, ...]] = {
    "fragmentomics": ("fragment", "fragmentomics", "fragment length", "length profile"),
    "copy-number": ("cnv", "copy number", "copy-number", "lpwgs", "ulpwgs", "arm burden", "coverage"),
    "methylation": ("methyl", "methylation", "medip", "cfmedip", "cpg", "beta"),
    "variant": ("variant", "vaf", "mutation", "maf", "vcf", "ctdna"),
    "matrix": ("matrix", "heatmap", "projection", "umap", "tsne", "pca"),
}


_LABEL_HINT_TERMS = (
    "label",
    "labels",
    "metadata",
    "condition",
    "status",
    "group",
    "class",
    "subtype",
    "response",
    "her2",
    "erbb2",
    "cancer",
    "control",
)


def list_feature_specs() -> list[dict[str, Any]]:
    return [asdict(spec) for spec in _FEATURE_SPECS]


def _profile_count(profile: Any, attr: str) -> int:
    value = getattr(profile, attr, None)
    if attr == "metadata_profile":
        return 1 if bool(getattr(value, "available", False)) else 0
    if isinstance(value, dict):
        return len(value)
    if isinstance(value, (list, tuple, set)):
        return len(value)
    return 1 if value else 0


def _blood_candidate_signals(profile: Any) -> set[str]:
    signals: set[str] = set()
    for candidate in getattr(profile, "blood_candidates", []) or []:
        for item in getattr(candidate, "signal_candidates", []) or []:
            signal = str(item.get("signal") if isinstance(item, dict) else item).strip().lower()
            if signal:
                signals.add(signal)
        for fmt in getattr(candidate, "format_counts", {}) or {}:
            fmt_text = str(fmt).strip().lower()
            if fmt_text:
                signals.add(fmt_text)
    return signals


def _matches_profile(spec: FeatureSpec, profile: Any) -> bool:
    if any(_profile_count(profile, attr) for attr in spec.profile_attrs):
        if spec.key == "metadata_group_context":
            metadata = getattr(profile, "metadata_profile", None)
            return bool(getattr(metadata, "available", False))
        return True
    candidate_signals = _blood_candidate_signals(profile)
    if not candidate_signals:
        return False
    if spec.key == "fragment_length_profile":
        return bool(candidate_signals & {"bed", "bed.gz", "narrowpeak", "narrowpeak.gz", "broadpeak", "broadpeak.gz", "bam", "cram"})
    if spec.key == "cnv_burden_profile":
        return bool(candidate_signals & {"lpwgs", "ulpwgs", "cnv_parquet", "bedgraph", "bedgraph.gz", "bigwig", "bw", "bam", "cram"})
    if spec.key == "methylation_region_profile":
        return bool(candidate_signals & {"cfmedip_seq", "medip_seq"})
    if spec.key == "variant_vaf_profile":
        return bool(candidate_signals & {"ctdna_variant", "variant", "vcf", "vcf.gz", "maf", "maf.gz", "maf.tsv", "maf.tsv.gz"})
    return False


def _matches_text(spec: FeatureSpec, text: str) -> bool:
    lowered = text.lower()
    return any(term in lowered for term in spec.trigger_terms)


def _result_text(result_evaluation: dict[str, Any] | None) -> str:
    if not result_evaluation:
        return ""
    parts: list[str] = []
    for key in ("scientific_signal", "main_findings", "recommended_followups", "module_names", "warnings"):
        value = result_evaluation.get(key)
        if isinstance(value, list):
            parts.extend(str(item) for item in value)
        elif value:
            parts.append(str(value))
    return "\n".join(parts)


def select_feature_specs(
    profile: Any,
    *,
    goal: str = "",
    result_evaluation: dict[str, Any] | None = None,
    limit: int = 8,
) -> list[FeatureSpec]:
    text = f"{goal}\n{_result_text(result_evaluation)}"
    matches: list[tuple[int, FeatureSpec]] = []
    for spec in _FEATURE_SPECS:
        profile_match = _matches_profile(spec, profile)
        text_match = _matches_text(spec, text)
        if profile_match or text_match:
            score = spec.priority
            if text_match:
                score -= 5
            if profile_match:
                score -= 10
            matches.append((score, spec))
    matches.sort(key=lambda item: (item[0], item[1].priority, item[1].key))
    return [spec for _, spec in matches[: max(0, limit)]]


def feature_book_summary(specs: Sequence[FeatureSpec], *, max_specs: int = 6) -> list[dict[str, Any]]:
    return [
        {
            "key": spec.key,
            "title": spec.title,
            "modality": spec.modality,
            "description": spec.description,
            "task_sequence": list(spec.task_sequence),
            "expected_artifacts": list(spec.expected_artifacts),
            "qc_checks": list(spec.qc_checks),
            "interpretation_limits": list(spec.interpretation_limits),
        }
        for spec in list(specs)[:max_specs]
    ]


def feature_book_plan_notes(specs: Sequence[FeatureSpec]) -> list[str]:
    if not specs:
        return []
    selected = list(specs)[:4]
    notes = [
        "Feature book contracts considered: "
        + ", ".join(f"{spec.title} ({spec.modality})" for spec in selected)
        + "."
    ]
    qc_focus = list(dict.fromkeys(check for spec in selected for check in spec.qc_checks[:2]))
    if qc_focus:
        notes.append("Feature-level verification focus: " + "; ".join(qc_focus[:4]) + ".")
    limits = list(dict.fromkeys(limit for spec in selected for limit in spec.interpretation_limits[:1]))
    if limits:
        notes.append("Interpretation boundary: " + limits[0])
    return notes


def feature_task_bias(specs: Sequence[FeatureSpec]) -> list[str]:
    out: list[str] = []
    for spec in specs:
        for task_key in spec.task_sequence:
            if task_key not in out:
                out.append(task_key)
    return out


def compile_user_analysis_idea(goal: str, profile: Any | None = None) -> UserAnalysisIdea | None:
    text = str(goal or "").strip()
    if not text:
        return None
    lowered = text.lower()
    modalities: list[str] = []
    for modality, terms in _MODALITY_TERMS.items():
        if any(term in lowered for term in terms):
            modalities.append(modality)
    label_hints = [term for term in _LABEL_HINT_TERMS if re.search(rf"\b{re.escape(term)}\b", lowered)]
    comparison_requested = any(
        token in lowered
        for token in (
            "compare",
            "comparison",
            "different",
            "difference",
            "versus",
            " vs ",
            "group",
            "grouped",
            "positive",
            "negative",
            "+/-",
            "差异",
            "比较",
            "分组",
        )
    )
    requested_outputs: list[str] = []
    if any(token in lowered for token in ("plot", "visual", "figure", "heatmap", "scatter", "umap", "tsne", "pca", "图")):
        requested_outputs.append("figures")
    if any(token in lowered for token in ("summary", "table", "statistics", "numeric", "report", "表", "报告")):
        requested_outputs.append("tables/reports")
    if not modalities and profile is not None:
        modalities = [spec.modality for spec in select_feature_specs(profile, goal=goal) if spec.modality not in {"dataset-preparation", "metadata"}][:3]
    if not modalities and not label_hints and not comparison_requested and not requested_outputs:
        return None
    task_bias = feature_task_bias(select_feature_specs(profile, goal=goal) if profile is not None else [])
    confidence = 0.35
    confidence += min(0.35, 0.12 * len(modalities))
    confidence += 0.15 if comparison_requested else 0.0
    confidence += 0.1 if label_hints else 0.0
    return UserAnalysisIdea(
        objective=text,
        modalities=tuple(dict.fromkeys(modalities)),
        label_hints=tuple(dict.fromkeys(label_hints)),
        comparison_requested=comparison_requested,
        requested_outputs=tuple(dict.fromkeys(requested_outputs)),
        task_bias=tuple(task_bias),
        confidence=round(min(confidence, 0.95), 3),
    )


def _artifact_text(artifacts: Sequence[Path], module_names: Sequence[str]) -> str:
    names = [path.name for path in artifacts[:300]]
    names.extend(str(item) for item in module_names)
    return "\n".join(names).lower()


def _spec_output_evidence(spec: FeatureSpec, artifacts: Sequence[Path], module_names: Sequence[str]) -> list[str]:
    text = _artifact_text(artifacts, module_names)
    keywords_by_key = {
        "archive_inventory": ("archive", "raw_extracted", "filelist"),
        "fragment_length_profile": ("fragment", "frag", "length_hist", "fragment_length"),
        "cnv_burden_profile": ("cnv", "copy", "arm_burden", "bin_counts", "coverage"),
        "methylation_region_profile": ("methyl", "meth", "cpg", "region_signal", "beta"),
        "variant_vaf_profile": ("variant", "vaf", "mutation", "maf", "vcf"),
        "signal_matrix_profile": ("matrix", "sample_summary", "feature_summary", "heatmap", "projection"),
        "metadata_group_context": ("label", "group", "metadata", "supervised", "condition"),
    }
    keywords = keywords_by_key.get(spec.key, spec.trigger_terms)
    evidence: list[str] = []
    for keyword in keywords:
        if keyword in text:
            evidence.append(keyword)
    return evidence[:8]


def evaluate_feature_contracts(
    profile: Any,
    artifacts: Sequence[Path],
    *,
    module_names: Sequence[str] = (),
    goal: str = "",
) -> list[dict[str, Any]]:
    contracts: list[dict[str, Any]] = []
    for spec in select_feature_specs(profile, goal=goal):
        input_available = _matches_profile(spec, profile) or _matches_text(spec, goal)
        output_evidence = _spec_output_evidence(spec, artifacts, module_names)
        if output_evidence:
            status = "satisfied"
        elif input_available:
            status = "pending_outputs"
        else:
            status = "not_applicable"
        contracts.append(
            {
                "key": spec.key,
                "title": spec.title,
                "modality": spec.modality,
                "status": status,
                "input_available": input_available,
                "output_evidence": output_evidence,
                "expected_artifacts": list(spec.expected_artifacts),
                "qc_checks": list(spec.qc_checks),
                "interpretation_limits": list(spec.interpretation_limits),
                "task_sequence": list(spec.task_sequence),
            }
        )
    return contracts


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "concept"


def _normalise_modality(value: str) -> str:
    text = value.strip().lower().replace("_", "-")
    aliases = {
        "copy-number": "copy-number",
        "copy-number-profile": "copy-number",
        "copy-number-burden": "copy-number",
        "copy-number-signal": "copy-number",
        "copy-number-variation": "copy-number",
        "copy-number-variant": "copy-number",
        "copy-number variants": "copy-number",
        "copy-number burden": "copy-number",
        "copy-number signal": "copy-number",
        "copy-number profile": "copy-number",
        "copy-number alteration": "copy-number",
        "copy-number alterations": "copy-number",
        "copy-number changes": "copy-number",
        "copy-number change": "copy-number",
        "copy-number data": "copy-number",
        "copy-number matrix": "copy-number",
        "copy-number table": "copy-number",
        "copy-number plot": "copy-number",
        "copy-number plots": "copy-number",
        "copy number": "copy-number",
        "copy_number": "copy-number",
        "cnv": "copy-number",
        "cnv-burden": "copy-number",
        "cnv-burden-profile": "copy-number",
        "liquid-biopsy": "liquid-biopsy",
        "liquid biopsy": "liquid-biopsy",
        "signal-matrix": "matrix",
        "signal matrix": "matrix",
        "region-signal": "methylation",
        "region signal": "methylation",
    }
    return aliases.get(text, text)


def build_analysis_concept_novelty_key(signal: dict[str, Any], *, fallback_index: int | None = None) -> str:
    """Return the stable concept key used for result-signal follow-up dedupe."""

    modality = _normalise_modality(str(signal.get("modality") or "liquid-biopsy"))
    kind = str(signal.get("kind") or "result_signal")
    source_name = Path(str(signal.get("source_path") or "")).name
    identity = source_name or str(signal.get("signal_id") or (fallback_index if fallback_index is not None else ""))
    return _slug(f"{modality}_{kind}_{identity}")


def _spec_for_modality(modality: str) -> FeatureSpec | None:
    normalised = _normalise_modality(modality)
    if normalised == "copy-number":
        normalised = "copy-number"
    for spec in _FEATURE_SPECS:
        if spec.modality == normalised:
            return spec
    if normalised == "methylation":
        return next((spec for spec in _FEATURE_SPECS if spec.key == "methylation_region_profile"), None)
    if normalised == "fragmentomics":
        return next((spec for spec in _FEATURE_SPECS if spec.key == "fragment_length_profile"), None)
    if normalised == "variant":
        return next((spec for spec in _FEATURE_SPECS if spec.key == "variant_vaf_profile"), None)
    if normalised == "matrix":
        return next((spec for spec in _FEATURE_SPECS if spec.key == "signal_matrix_profile"), None)
    if normalised == "metadata":
        return next((spec for spec in _FEATURE_SPECS if spec.key == "metadata_group_context"), None)
    return None


def _concept_question(modality: str, kind: str) -> str:
    normalised = _normalise_modality(modality)
    kind_text = kind.replace("_", " ").strip() or "signal"
    questions = {
        "fragmentomics": "Which fragment-length or fragmentomics patterns should be inspected next?",
        "methylation": "Which methylation or region-signal features should be inspected next?",
        "copy-number": "Which CNV burden, arm-level, or genome-wide copy-number patterns should be inspected next?",
        "variant": "Which VAF, gene-level, or sample-level variant patterns should be inspected next?",
        "matrix": "Which supplied signal-matrix structures should be summarized or visualized next?",
        "metadata": "Which label or metadata grouping should be checked before interpretation?",
    }
    return questions.get(normalised, f"Which {normalised.replace('-', ' ')} {kind_text} should be followed up next?")


def _concept_priority_score(signal: dict[str, Any], contract: dict[str, Any] | None) -> int:
    kind = str(signal.get("kind") or "").strip()
    severity = str(signal.get("severity") or "").strip()
    score = 10
    if severity == "follow_up":
        score += 35
    if kind == "label_effect_ranking":
        score += 30
    elif kind == "sample_outliers":
        score += 25
    elif kind == "label_group_summary":
        score += 18
    elif kind == "metadata_labels_used":
        score += 12
    if str(signal.get("evidence") or "").strip():
        score += 5
    if signal.get("recommended_task_keys"):
        score += 5
    if isinstance(contract, dict):
        status = str(contract.get("status") or "").strip()
        if status == "pending_outputs":
            score += 8
        elif status == "satisfied":
            score += 4
    return score


def _priority_label(score: int) -> str:
    if score >= 75:
        return "high"
    if score >= 45:
        return "medium"
    return "low"


def _concept_reason_to_act(signal: dict[str, Any], recommended_task_keys: Sequence[str]) -> str:
    kind = str(signal.get("kind") or "result_signal").replace("_", " ").strip()
    evidence = str(signal.get("evidence") or "").strip()
    task_text = ", ".join(recommended_task_keys[:3]) if recommended_task_keys else "a focused follow-up"
    if evidence:
        return f"{kind} evidence is available ({evidence}); next safe task family: {task_text}."
    return f"{kind} evidence is available; next safe task family: {task_text}."


def build_analysis_concepts_from_results(
    *,
    result_signals: Sequence[dict[str, Any]],
    feature_contracts: Sequence[dict[str, Any]],
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Convert parsed result content into auditable liquid-biopsy analysis concepts.

    These are not new UI concepts or free-form LLM inventions. They are compact
    backend records that preserve the professional question, evidence, suggested
    task family, quality checks, and interpretation limits behind a follow-up.
    """

    concepts: list[dict[str, Any]] = []
    seen: set[str] = set()
    contract_by_key = {
        str(item.get("key") or ""): item
        for item in feature_contracts
        if isinstance(item, dict) and item.get("key")
    }
    contract_by_modality = {
        _normalise_modality(str(item.get("modality") or "")): item
        for item in feature_contracts
        if isinstance(item, dict) and item.get("modality")
    }
    for signal in result_signals:
        if not isinstance(signal, dict):
            continue
        modality = _normalise_modality(str(signal.get("modality") or "liquid-biopsy"))
        kind = str(signal.get("kind") or "result_signal")
        novelty_key = build_analysis_concept_novelty_key(signal, fallback_index=len(concepts))
        if novelty_key in seen:
            continue
        seen.add(novelty_key)
        spec = _spec_for_modality(modality)
        contract = contract_by_modality.get(modality) or (contract_by_key.get(spec.key) if spec else None)
        qc_checks = list(contract.get("qc_checks") or []) if isinstance(contract, dict) else []
        interpretation_limits = list(contract.get("interpretation_limits") or []) if isinstance(contract, dict) else []
        signal_limit = str(signal.get("interpretation_limit") or "").strip()
        if signal_limit:
            interpretation_limits.insert(0, signal_limit)
        recommended_task_keys = [str(item) for item in signal.get("recommended_task_keys") or [] if str(item).strip()]
        if not recommended_task_keys and spec is not None:
            recommended_task_keys = list(spec.task_sequence)
        expected_outputs = (
            list(contract.get("expected_artifacts") or [])
            if isinstance(contract, dict)
            else (list(spec.expected_artifacts) if spec is not None else [])
        )
        if not expected_outputs:
            expected_outputs = ["focused follow-up summary", "explicit blocker if no compatible output can be produced"]
        evidence = str(signal.get("evidence") or "").strip()
        followup = str(signal.get("recommended_followup") or "").strip()
        priority_score = _concept_priority_score(signal, contract if isinstance(contract, dict) else None)
        concepts.append(
            {
                "concept_id": novelty_key,
                "novelty_key": novelty_key,
                "modality": modality,
                "kind": kind,
                "question": _concept_question(modality, kind),
                "evidence": evidence,
                "source_path": str(signal.get("source_path") or ""),
                "recommended_followup": followup,
                "recommended_task_keys": recommended_task_keys[:6],
                "refined_task_sequence": recommended_task_keys[:6],
                "required_outputs": expected_outputs[:6],
                "priority": _priority_label(priority_score),
                "priority_score": priority_score,
                "reason_to_act": _concept_reason_to_act(signal, recommended_task_keys),
                "verification_standard": list(dict.fromkeys(qc_checks[:4] + ["confirm generated tables/figures before interpretation"])),
                "interpretation_limits": list(dict.fromkeys(item for item in interpretation_limits if str(item).strip()))[:4],
                "feature_contract_key": str(contract.get("key") or "") if isinstance(contract, dict) else (spec.key if spec else ""),
                "lifecycle_stage": "generated",
                "refinement_status": "ready_for_planner" if recommended_task_keys else "needs_method_advice",
                "execution_status": "not_started",
            }
        )
    concepts.sort(
        key=lambda item: (
            -int(item.get("priority_score") or 0),
            str(item.get("modality") or ""),
            str(item.get("kind") or ""),
            str(item.get("novelty_key") or ""),
        )
    )
    return concepts[:limit]

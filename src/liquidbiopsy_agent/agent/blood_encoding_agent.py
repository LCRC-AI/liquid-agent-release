from __future__ import annotations
from .privacy import summary_prompt

import json
import re
import sys
from getpass import getpass
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from liquidbiopsy_agent.encoding_catalog import (
    MODEL_KEY_TO_LOCAL_SUBDIR, SUPPORTED_MODEL_KEYS, list_supported_blood_signal_specs,
)
from liquidbiopsy_agent.utils.storage import get_data_root, get_models_root, resolve_data_path

from .llm import LLMClient, safe_parse_json
from .followup import build_followup_advice, build_result_interpretation


def encode_blood_signal_dataset(**kwargs):
    from liquidbiopsy_agent.multimodal.blood_signal_encoding import encode_blood_signal_dataset as encode
    return encode(**kwargs)


def encode_cfdna_bed_feature_dataset(**kwargs):
    from liquidbiopsy_agent.multimodal.blood_signal_encoding import encode_cfdna_bed_feature_dataset as encode
    return encode(**kwargs)


_FORMAT_SUFFIXES: tuple[tuple[str, str], ...] = (
    (".fastq.gz", "fastq.gz"),
    (".fq.gz", "fq.gz"),
    (".maf.tsv.gz", "maf.tsv.gz"),
    (".bedgraph.gz", "bedgraph.gz"),
    (".narrowpeak.gz", "narrowpeak.gz"),
    (".broadpeak.gz", "broadpeak.gz"),
    (".gappedpeak.gz", "gappedpeak.gz"),
    (".vcf.gz", "vcf.gz"),
    (".maf.gz", "maf.gz"),
    (".wig.gz", "wig.gz"),
    (".bed.gz", "bed.gz"),
    (".maf.tsv", "maf.tsv"),
    (".narrowpeak", "narrowpeak"),
    (".broadpeak", "broadpeak"),
    (".gappedpeak", "gappedpeak"),
    (".bedgraph", "bedgraph"),
    (".bigwig", "bigwig"),
    (".parquet", "cnv_parquet"),
    (".cram", "cram"),
    (".bam", "bam"),
    (".fastq", "fastq"),
    (".fq", "fq"),
    (".vcf", "vcf"),
    (".maf", "maf"),
    (".wig", "wig"),
    (".bw", "bw"),
    (".bed", "bed"),
)

_INTERVAL_TEXT_FORMATS = {
    "bed",
    "bed.gz",
    "narrowpeak",
    "narrowpeak.gz",
    "broadpeak",
    "broadpeak.gz",
    "gappedpeak",
    "gappedpeak.gz",
}
_INTERVAL_FORMATS = {
    *_INTERVAL_TEXT_FORMATS,
    "bam",
    "cram",
}
_ALIGNMENT_FORMATS = {"bam", "cram"}
_COVERAGE_FORMATS = {"bedgraph", "bedgraph.gz", "wig", "wig.gz", "bigwig", "bw"}
_VARIANT_FORMATS = {"vcf", "vcf.gz", "maf", "maf.gz", "maf.tsv", "maf.tsv.gz"}
_RAW_SEQUENCE_FORMATS = {"fastq", "fastq.gz", "fq", "fq.gz"}
_FOUNDATION_ENCODER_KEYS = tuple(str(key).lower() for key in SUPPORTED_MODEL_KEYS)


def foundation_encoder_local_model_available(encoder: str, *, model_root: str | Path | None = None) -> bool:
    """Return whether a foundation encoder has an explicit local model directory.

    Autopilot uses this as a deterministic readiness check so demos do not
    accidentally depend on online HuggingFace downloads.
    """
    encoder_key = str(encoder or "").strip().lower()
    if encoder_key not in set(_FOUNDATION_ENCODER_KEYS):
        return True
    root = resolve_data_path(model_root, path_kind="foundation model root", must_exist=False) if model_root else get_models_root(must_exist=False)
    local_dir = root / MODEL_KEY_TO_LOCAL_SUBDIR.get(encoder_key, encoder_key)
    if not local_dir.is_dir():
        return False
    return any(
        (local_dir / name).exists()
        for name in (
            "config.json",
            "tokenizer.json",
            "tokenizer_config.json",
            "pytorch_model.bin",
            "model.safetensors",
        )
    )


def _append_encoding_recovery_history(
    history: list[dict[str, Any]] | None,
    *,
    recovered: bool,
    failure: dict[str, Any] | None,
    attempts: list[dict[str, Any]],
    plan: EncodingPlan,
) -> None:
    if history is None:
        return
    history.append(
        {
            "task_key": "blood_encoding",
            "recovered": recovered,
            "failure": failure,
            "attempts": attempts,
            "signal": plan.signal,
            "encoder": plan.encoder,
        }
    )
    if len(history) > 30:
        del history[:-30]


def _recent_failed_encoding_actions(
    history: list[dict[str, Any]] | None,
    *,
    category: str,
) -> set[str]:
    if not history:
        return set()
    blocked: set[str] = set()
    for item in reversed(history[-12:]):
        if str(item.get("task_key") or "") != "blood_encoding":
            continue
        if item.get("recovered"):
            continue
        failure = item.get("failure") or {}
        if str(failure.get("category") or "") != category:
            continue
        for attempt in item.get("attempts") or []:
            action = str(attempt.get("action") or "").strip()
            if action:
                blocked.add(action)
    return blocked


@dataclass
class DetectedInputProfile:
    input_path: str
    is_file: bool
    file_count: int
    format_counts: dict[str, int]
    sample_files: list[str]
    signal_candidates: list[dict[str, Any]]
    generic_foundation_candidate: bool
    annotated_variant_scores_detected: bool
    fasta_candidate: str | None = None
    notes: list[str] = field(default_factory=list)


@dataclass
class EncodingPlan:
    plan_kind: str
    signal: str | None
    script_name: str
    input_format: str
    encoder: str
    rationale: str
    confidence: float
    fasta_path: str | None = None
    peak_mode: str | None = None
    device: str = "auto"
    allow_model_download: bool = False
    output_dir: str | None = None
    user_preference: str = ""
    feasible_encoders: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _friendly_rel(path: Path) -> str:
    root = get_data_root()
    try:
        return str(path.resolve().relative_to(root))
    except Exception:
        return str(path.resolve())


def _dedupe_strs(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


def _detect_input_format(path: Path) -> str | None:
    lower = path.name.lower()
    for suffix, format_name in _FORMAT_SUFFIXES:
        if lower.endswith(suffix):
            return format_name
    return None


def _strip_known_input_suffix(file_name: str) -> str:
    lower = file_name.lower()
    for suffix, _ in _FORMAT_SUFFIXES:
        if lower.endswith(suffix):
            return file_name[: -len(suffix)]
    return Path(file_name).stem


def _iter_input_files(input_path: Path) -> list[Path]:
    if input_path.is_file():
        return [input_path]
    files = [
        p
        for p in input_path.rglob("*")
        if p.is_file() and not p.name.startswith("._") and not p.name.startswith(".")
    ]
    return sorted(files)


def _sample_file_lines(path: Path, *, n: int = 8) -> list[str]:
    import gzip

    if str(path).lower().endswith(".gz"):
        opener = gzip.open
    else:
        opener = open
    lines: list[str] = []
    with opener(path, "rt", encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            lines.append(s)
            if len(lines) >= n:
                break
    return lines


def _detect_annotated_variant_scores(files: list[Path]) -> bool:
    for path in files[:3]:
        fmt = _detect_input_format(path)
        if fmt not in _VARIANT_FORMATS:
            continue
        for line in _sample_file_lines(path, n=12):
            lower = line.lower()
            if any(token in lower for token in ("cadd", "spliceai", "deepsea", "ds_ag", "ds_dl")):
                return True
    return False


def _score_signal_candidates(
    files: list[Path],
    format_counts: dict[str, int],
    *,
    context_text: str = "",
) -> list[dict[str, Any]]:
    joined = " ".join(part for part in (context_text.lower().strip(), " ".join(p.name.lower() for p in files[:200])) if part)
    scores: dict[str, float] = {}
    reasons: dict[str, list[str]] = {}

    def add(signal: str, score: float, reason: str) -> None:
        scores[signal] = scores.get(signal, 0.0) + float(score)
        reasons.setdefault(signal, []).append(reason)

    if any(fmt in _VARIANT_FORMATS for fmt in format_counts):
        add("ctdna_variant", 5.0, "Variant-style formats detected (VCF/MAF).")
    if any(fmt in _RAW_SEQUENCE_FORMATS for fmt in format_counts):
        if re.search(r"(target|panel|amplicon|capp|variant|vaf|mutation)", joined):
            add(
                "ctdna_variant",
                2.5,
                "Raw FASTQ reads with targeted/variant-like naming; alignment and variant calling are required before analysis.",
            )
        else:
            add(
                "lpwgs",
                2.5,
                "Raw FASTQ reads detected; alignment/materialization is required before cfDNA WGS-style analysis.",
            )
    if "cnv_parquet" in format_counts:
        add("lpwgs", 5.0, "CNV parquet detected.")
    if any(fmt in _COVERAGE_FORMATS for fmt in format_counts):
        if re.search(r"(lpwgs|ulpwgs|wgs|cnv|coverage)", joined):
            add("lpwgs", 3.0, "Coverage-style files with LPWGS/CNV-like naming.")
        else:
            add("cfchip_seq", 1.5, "Coverage-style files can represent enrichment tracks.")
            add("cfmedip_seq", 1.5, "Coverage-style files can represent methylation-enrichment tracks.")

    if any(fmt in _INTERVAL_FORMATS for fmt in format_counts):
        if re.search(r"(k27|k4|panar|h3k|chip|acetyl)", joined):
            add("cfchip_seq", 4.0, "Filename tokens suggest histone-mark / cfChIP assay.")
        if re.search(r"(medip|methyl|5mc|5hmc|mechip|cpg)", joined):
            add("cfmedip_seq", 4.0, "Filename tokens suggest methylation-enrichment assay.")
        if re.search(r"(lpwgs|ulpwgs|wgs|cnv|copy)", joined):
            add("lpwgs", 4.0, "Filename tokens suggest LPWGS/CNV assay.")

    ranked = sorted(
        (
            {
                "signal": signal,
                "score": round(score, 3),
                "reasons": reasons.get(signal, []),
            }
            for signal, score in scores.items()
        ),
        key=lambda x: x["score"],
        reverse=True,
    )
    return ranked


def detect_blood_input_profile(
    input_path: str | Path,
    *,
    fasta_path: str | Path | None = None,
) -> DetectedInputProfile:
    resolved = resolve_data_path(input_path, path_kind="blood agent input path", must_exist=True)
    files = _iter_input_files(resolved)
    format_counts: dict[str, int] = {}
    typed_files: list[Path] = []
    for path in files:
        fmt = _detect_input_format(path)
        if fmt is None:
            continue
        format_counts[fmt] = format_counts.get(fmt, 0) + 1
        typed_files.append(path)

    if not typed_files:
        raise ValueError(f"No supported blood-signal files found in: {resolved}")

    annotated_variant_scores = _detect_annotated_variant_scores(typed_files)
    ranked = _score_signal_candidates(typed_files, format_counts, context_text=str(resolved))
    notes: list[str] = []
    generic_foundation_candidate = any(fmt in _INTERVAL_TEXT_FORMATS for fmt in format_counts)
    if not ranked and generic_foundation_candidate:
        notes.append("Interval-style files found, but signal family is ambiguous; generic cfDNA foundation encoding is still feasible.")
    if len(ranked) > 1 and ranked[0]["score"] - ranked[1]["score"] < 1.0:
        notes.append("Signal-family detection is somewhat ambiguous; natural-language confirmation is recommended.")
    if any(fmt in {"cram"} for fmt in format_counts) and not fasta_path:
        notes.append("CRAM input detected; FASTA will be required at execution time.")
    if any(fmt in _RAW_SEQUENCE_FORMATS for fmt in format_counts):
        notes.append(
            "Raw FASTQ/FQ reads detected. Current internal preprocessing starts from BAM/CRAM or interval files, so reads must be aligned/materialized before downstream analysis."
        )

    fasta_candidate = None
    if fasta_path:
        fasta_candidate = str(resolve_data_path(fasta_path, path_kind="reference FASTA", must_exist=True))
    else:
        for candidate in (
            get_data_root() / "genome" / "hg38.fa",
            get_data_root() / "reference" / "hg38.fa",
        ):
            if candidate.exists():
                fasta_candidate = str(candidate.resolve())
                break

    return DetectedInputProfile(
        input_path=str(resolved),
        is_file=resolved.is_file(),
        file_count=len(typed_files),
        format_counts=dict(sorted(format_counts.items())),
        sample_files=[p.name for p in typed_files[:12]],
        signal_candidates=ranked,
        generic_foundation_candidate=generic_foundation_candidate,
        annotated_variant_scores_detected=annotated_variant_scores,
        fasta_candidate=fasta_candidate,
        notes=notes,
    )


def _choose_primary_format(format_counts: dict[str, int]) -> str:
    return sorted(format_counts.items(), key=lambda x: (x[1], x[0]), reverse=True)[0][0]


def _default_script_name(signal: str | None, *, plan_kind: str) -> str:
    if plan_kind == "cfdna_foundation":
        return "scripts/encode_cfdna_foundation_features.py"
    signal_key = str(signal or "").strip().lower()
    if signal_key in {"cfchip_seq", "cfmedip_seq", "medip_seq"}:
        return "scripts/encode_epigenomic_signal_features.py"
    if signal_key in {"lpwgs", "ulpwgs"}:
        return "scripts/encode_lpwgs_features.py"
    if signal_key in {"ctdna_variant", "variant"}:
        return "scripts/encode_variant_features.py"
    raise ValueError(f"Unsupported signal for script mapping: {signal}")


def _normalise_plan(profile: DetectedInputProfile, plan: EncodingPlan) -> EncodingPlan:
    updated = EncodingPlan(**asdict(plan))
    updated.input_format = str(updated.input_format).strip().lower()
    updated.encoder = str(updated.encoder).strip().lower()
    updated.notes = list(updated.notes)

    if updated.plan_kind == "cfdna_foundation":
        updated.signal = None
        updated.script_name = _default_script_name(None, plan_kind="cfdna_foundation")
        updated.feasible_encoders = list(_FOUNDATION_ENCODER_KEYS)
        if updated.input_format not in _INTERVAL_TEXT_FORMATS:
            raise ValueError(
                "Generic cfDNA foundation mode only supports BED/peak interval files "
                "(bed, narrowPeak, broadPeak, gappedPeak, optionally gzipped)."
            )
        if updated.encoder not in set(_FOUNDATION_ENCODER_KEYS):
            raise ValueError(
                f"Encoder '{updated.encoder}' is not a supported DNA foundation encoder. "
                f"Supported: {list(_FOUNDATION_ENCODER_KEYS)}"
            )
        if not updated.peak_mode:
            updated.peak_mode = (
                "direct_narrow_peak" if "narrowpeak" in updated.input_format else "mask_from_raw"
            )
        if not updated.fasta_path:
            updated.fasta_path = profile.fasta_candidate
        if not updated.fasta_path:
            updated.notes.append("Reference FASTA is required before execution.")
        return updated

    spec_map = list_supported_blood_signal_specs()
    signal_key = str(updated.signal or "").strip().lower()
    if signal_key not in spec_map:
        raise ValueError(f"Unsupported signal '{updated.signal}'. Supported: {sorted(spec_map.keys())}")
    spec = spec_map[signal_key]
    updated.signal = signal_key
    updated.script_name = _default_script_name(signal_key, plan_kind="blood_signal")
    updated.feasible_encoders = list(spec.encoder_options)

    if updated.input_format not in set(spec.input_formats):
        raise ValueError(
            f"Input format '{updated.input_format}' is not valid for signal '{signal_key}'. "
            f"Supported: {list(spec.input_formats)}"
        )

    if updated.encoder == "variant_signature":
        updated.encoder = "vcf_signature"
    if updated.encoder == "annotated_variant_effect":
        updated.encoder = "variant_effect_profile"
    if updated.encoder not in set(spec.encoder_options):
        raise ValueError(
            f"Encoder '{updated.encoder}' is not supported for signal '{signal_key}'. "
            f"Supported: {list(spec.encoder_options)}"
        )

    if signal_key in {"cfchip_seq", "cfmedip_seq", "medip_seq"}:
        if updated.input_format in _COVERAGE_FORMATS:
            if updated.encoder != "coverage_profile":
                raise ValueError(
                    f"Coverage-style input '{updated.input_format}' requires encoder 'coverage_profile'."
                )
        else:
            if updated.encoder == "coverage_profile":
                raise ValueError(
                    f"Encoder 'coverage_profile' only applies to bedGraph/WIG/bigWig inputs, not '{updated.input_format}'."
                )
            if updated.encoder not in set(_FOUNDATION_ENCODER_KEYS):
                raise ValueError(
                    f"Signal '{signal_key}' expects a DNA foundation encoder for '{updated.input_format}'."
                )
            if not updated.peak_mode:
                updated.peak_mode = (
                    "direct_narrow_peak" if "narrowpeak" in updated.input_format else "mask_from_raw"
                )
            if updated.input_format == "cram" and not updated.fasta_path:
                updated.fasta_path = profile.fasta_candidate
            if not updated.fasta_path:
                updated.notes.append("Reference FASTA is required before execution.")
        return updated

    if signal_key in {"lpwgs", "ulpwgs"}:
        if updated.input_format in _COVERAGE_FORMATS:
            if updated.encoder != "coverage_profile":
                raise ValueError(
                    f"Coverage-style input '{updated.input_format}' requires encoder 'coverage_profile'."
                )
            return updated
        if updated.encoder == "coverage_profile":
            raise ValueError(
                f"Encoder 'coverage_profile' only applies to coverage tracks, not '{updated.input_format}'."
            )
        if updated.encoder == "lpwgs_cnv_profile":
            if updated.input_format not in {"bed", "bed.gz", "cnv_parquet", "bam", "cram"}:
                raise ValueError(
                    f"Encoder 'lpwgs_cnv_profile' does not support '{updated.input_format}'."
                )
            if updated.input_format == "cram" and not updated.fasta_path:
                updated.fasta_path = profile.fasta_candidate
            if updated.input_format == "cram" and not updated.fasta_path:
                updated.notes.append("CRAM-based LPWGS execution needs a reference FASTA.")
            return updated
        if updated.encoder not in set(_FOUNDATION_ENCODER_KEYS):
            raise ValueError(
                f"LPWGS encoder '{updated.encoder}' is unsupported. "
                f"Use 'lpwgs_cnv_profile', 'coverage_profile', or one of {list(_FOUNDATION_ENCODER_KEYS)}."
            )
        if updated.input_format not in (_INTERVAL_TEXT_FORMATS | _ALIGNMENT_FORMATS):
            raise ValueError(
                f"LPWGS foundation encoding only supports BED/peak or BAM/CRAM inputs, not '{updated.input_format}'."
            )
        if not updated.peak_mode:
            updated.peak_mode = (
                "direct_narrow_peak" if "narrowpeak" in updated.input_format else "mask_from_raw"
            )
        if not updated.fasta_path:
            updated.fasta_path = profile.fasta_candidate
        if not updated.fasta_path:
            updated.notes.append("Reference FASTA is required before execution.")
        updated.notes.append(
            "LPWGS with a sequence foundation encoder is exploratory; lpwgs_cnv_profile remains the correctness-first default."
        )
        return updated

    if signal_key in {"ctdna_variant", "variant"}:
        if updated.encoder == "variant_effect_profile" and not profile.annotated_variant_scores_detected:
            updated.notes.append(
                "No clear CADD/SpliceAI/DeepSEA-style annotations were detected in the sampled files; variant_effect_profile may add little."
            )
        return updated

    raise ValueError(f"Unsupported signal '{signal_key}'.")


def recommend_encoding_plan(profile: DetectedInputProfile) -> EncodingPlan:
    primary_format = _choose_primary_format(profile.format_counts)
    top_signal = profile.signal_candidates[0]["signal"] if profile.signal_candidates else None
    top_score = float(profile.signal_candidates[0]["score"]) if profile.signal_candidates else 0.0

    if primary_format in _VARIANT_FORMATS:
        encoder = "variant_effect_profile" if profile.annotated_variant_scores_detected else "vcf_signature"
        rationale = (
            "Annotated effect-model scores were detected, so variant_effect_profile is preferred."
            if encoder == "variant_effect_profile"
            else "Variant tables were detected without strong effect-annotation evidence, so vcf_signature is preferred."
        )
        plan = EncodingPlan(
            plan_kind="blood_signal",
            signal="ctdna_variant",
            script_name="scripts/encode_variant_features.py",
            input_format=primary_format,
            encoder=encoder,
            rationale=rationale,
            confidence=0.95,
        )
        return _normalise_plan(profile, plan)

    if top_signal in {"lpwgs", "ulpwgs"}:
        if primary_format in _COVERAGE_FORMATS:
            plan = EncodingPlan(
                plan_kind="blood_signal",
                signal="lpwgs",
                script_name="scripts/encode_lpwgs_features.py",
                input_format=primary_format,
                encoder="coverage_profile",
                rationale="Coverage-style LPWGS input is better matched to coverage_profile than to sequence encoders.",
                confidence=max(0.65, min(0.95, top_score / 5.0)),
            )
            return _normalise_plan(profile, plan)
        plan = EncodingPlan(
            plan_kind="blood_signal",
            signal="lpwgs",
            script_name="scripts/encode_lpwgs_features.py",
            input_format=primary_format,
            encoder="lpwgs_cnv_profile",
            rationale="LPWGS/CNV-like input is best handled by the correctness-first LPWGS profile encoder.",
            confidence=max(0.65, min(0.95, top_score / 5.0)),
            fasta_path=profile.fasta_candidate if primary_format == "cram" else None,
        )
        return _normalise_plan(profile, plan)

    if top_signal in {"cfchip_seq", "cfmedip_seq", "medip_seq"}:
        if primary_format in _COVERAGE_FORMATS:
            plan = EncodingPlan(
                plan_kind="blood_signal",
                signal=top_signal,
                script_name="scripts/encode_epigenomic_signal_features.py",
                input_format=primary_format,
                encoder="coverage_profile",
                rationale="Continuous enrichment tracks should use coverage_profile.",
                confidence=max(0.6, min(0.95, top_score / 5.0)),
            )
            return _normalise_plan(profile, plan)
        peak_mode = "direct_narrow_peak" if "narrowpeak" in primary_format else "mask_from_raw"
        encoder = "epibert" if top_signal in {"cfmedip_seq", "medip_seq"} or "narrowpeak" in primary_format else "ntv2"
        rationale = (
            "Peak/interval epigenomic input detected; regulatory sequence encoders are preferred."
            if encoder == "epibert"
            else "Interval-style epigenomic input detected; ntv2 is a stable general-purpose foundation default."
        )
        plan = EncodingPlan(
            plan_kind="blood_signal",
            signal=top_signal,
            script_name="scripts/encode_epigenomic_signal_features.py",
            input_format=primary_format,
            encoder=encoder,
            rationale=rationale,
            confidence=max(0.6, min(0.95, top_score / 5.0)),
            fasta_path=profile.fasta_candidate,
            peak_mode=peak_mode,
        )
        return _normalise_plan(profile, plan)

    if profile.generic_foundation_candidate:
        peak_mode = "direct_narrow_peak" if "narrowpeak" in primary_format else "mask_from_raw"
        plan = EncodingPlan(
            plan_kind="cfdna_foundation",
            signal=None,
            script_name="scripts/encode_cfdna_foundation_features.py",
            input_format=primary_format,
            encoder="ntv2",
            rationale="Signal family is ambiguous, but generic cfDNA foundation encoding is feasible for interval-style input.",
            confidence=0.55,
            fasta_path=profile.fasta_candidate,
            peak_mode=peak_mode,
        )
        return _normalise_plan(profile, plan)

    raise ValueError("Unable to construct an encoding plan from detected input profile.")


def _heuristic_preference_overrides(plan: EncodingPlan, text: str) -> EncodingPlan:
    raw = str(text).strip().lower()
    if not raw:
        return plan

    updated = EncodingPlan(**asdict(plan))
    updated.user_preference = text
    if any(token in raw for token in ("快", "faster", "fast", "light", "轻量")):
        if updated.plan_kind == "cfdna_foundation" or updated.signal in {"cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs"}:
            updated.encoder = "ntv2"
    if any(token in raw for token in ("稳", "robust", "stable", "默认", "default")):
        pass
    if any(token in raw for token in ("epibert", "epi bert")):
        updated.encoder = "epibert"
    if any(token in raw for token in ("epcot",)):
        updated.encoder = "epcot"
    if any(token in raw for token in ("enformer",)):
        updated.encoder = "enformer"
    if any(token in raw for token in ("hyena", "hyenadna")):
        updated.encoder = "hyenadna"
    if any(token in raw for token in ("dnabert",)):
        updated.encoder = "dnabert2"
    if any(token in raw for token in ("ntv2", "nucleotide transformer")):
        updated.encoder = "ntv2"
    if any(token in raw for token in ("coverage", "覆盖")):
        updated.encoder = "coverage_profile"
    if any(token in raw for token in ("cnv", "copy number")):
        updated.encoder = "lpwgs_cnv_profile"
        updated.signal = "lpwgs"
        updated.script_name = "scripts/encode_lpwgs_features.py"
        updated.plan_kind = "blood_signal"
    if any(token in raw for token in ("variant effect", "注释变异", "spliceai", "cadd", "deepsea")):
        updated.encoder = "variant_effect_profile"
        updated.signal = "ctdna_variant"
        updated.script_name = "scripts/encode_variant_features.py"
        updated.plan_kind = "blood_signal"
    if any(token in raw for token in ("signature", "基线变异")):
        updated.encoder = "vcf_signature"
    if "direct_narrow_peak" in raw or "narrowpeak" in raw:
        updated.peak_mode = "direct_narrow_peak"
    if "mask_from_raw" in raw or "raw bed" in raw:
        updated.peak_mode = "mask_from_raw"
    if "cuda" in raw or "gpu" in raw:
        updated.device = "cuda:0"
    if "mps" in raw:
        updated.device = "mps"
    if "cpu" in raw:
        updated.device = "cpu"
    if any(token in raw for token in ("allow download", "允许下载", "下载模型")):
        updated.allow_model_download = True
    if any(token in raw for token in ("不要下载", "no download", "local only", "本地模型")):
        updated.allow_model_download = False
    return updated


def _llm_preference_overrides(
    profile: DetectedInputProfile,
    plan: EncodingPlan,
    text: str,
    *,
    llm_client: LLMClient | None = None,
) -> EncodingPlan:
    client = llm_client or LLMClient()
    if not client.enabled or not str(text).strip():
        return plan
    payload = {
        "detected_profile": asdict(profile),
        "current_plan": asdict(plan),
        "allowed_foundation_encoders": list(SUPPORTED_MODEL_KEYS),
        "allowed_variant_encoders": ["vcf_signature", "variant_effect_profile"],
        "allowed_lpwgs_encoders": ["lpwgs_cnv_profile", "coverage_profile"] + list(SUPPORTED_MODEL_KEYS),
        "allowed_epigenomic_encoders": ["coverage_profile"] + list(SUPPORTED_MODEL_KEYS),
        "user_preference": text,
    }
    prompt = (
        "You are selecting a blood-biopsy encoding plan. "
        "Return strict JSON with keys signal, script_name, encoder, peak_mode, device, "
        "allow_model_download, notes. Keep the choice within the allowed options. "
        "If the user's preference does not require a change, keep the current plan.\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    parsed = safe_parse_json(client.complete(summary_prompt(
        "Select a compatible blood-biopsy encoding configuration from the supplied catalog and user preference. Return JSON signal, script_name, encoder, peak_mode, device, allow_model_download, notes. Do not invent sequences, labels or consent to download. Keep unchanged fields when evidence is insufficient.",
        context={"profile": asdict(profile), "plan": asdict(plan)}, message=text)))
    if not parsed:
        return plan
    updated = EncodingPlan(**asdict(plan))
    if parsed.get("signal") not in {None, "", "null"}:
        updated.signal = str(parsed["signal"])
    if parsed.get("script_name"):
        updated.script_name = str(parsed["script_name"])
    if parsed.get("encoder"):
        updated.encoder = str(parsed["encoder"])
    if parsed.get("peak_mode") not in {None, "", "null"}:
        updated.peak_mode = str(parsed["peak_mode"])
    if parsed.get("device"):
        updated.device = str(parsed["device"])
    if "allow_model_download" in parsed:
        updated.allow_model_download = bool(parsed["allow_model_download"])
    updated.user_preference = text
    return updated


def apply_user_preference(
    profile: DetectedInputProfile,
    plan: EncodingPlan,
    text: str,
    *,
    llm_client: LLMClient | None = None,
) -> EncodingPlan:
    updated = _heuristic_preference_overrides(plan, text)
    updated = _llm_preference_overrides(profile, updated, text, llm_client=llm_client)
    try:
        normalised = _normalise_plan(profile, updated)
        if asdict(normalised) != asdict(plan):
            normalised.rationale = "Adjusted from the default recommendation based on the user's stated preference."
            normalised.notes = _dedupe_strs(
                list(normalised.notes) + [f"User preference applied: {text.strip()}"]
            )
        return normalised
    except Exception as exc:
        fallback = EncodingPlan(**asdict(plan))
        fallback.user_preference = text
        fallback.notes = _dedupe_strs(list(plan.notes) + [f"Preference not applied: {exc}"])
        return fallback


def _plan_summary_lines(profile: DetectedInputProfile, plan: EncodingPlan) -> list[str]:
    lines = [
        f"Input path: {_friendly_rel(Path(profile.input_path))}",
        f"Detected files: {profile.file_count}",
        f"Formats: {profile.format_counts}",
    ]
    if profile.sample_files:
        sample_preview = ", ".join(profile.sample_files[:5])
        if len(profile.sample_files) > 5:
            sample_preview += ", ..."
        lines.append(f"Sample files: {sample_preview}")
    if profile.signal_candidates:
        lines.append(
            "Signal candidates: "
            + ", ".join(f"{x['signal']}({x['score']})" for x in profile.signal_candidates[:3])
        )
    if profile.notes:
        lines.append("Notes:")
        lines.extend(f"  - {note}" for note in profile.notes)
    lines.extend(
        [
            "Recommended plan:",
            f"  - script: {plan.script_name}",
            f"  - encoder: {plan.encoder}",
            f"  - input_format: {plan.input_format}",
            f"  - signal: {plan.signal or 'generic_cfdna_foundation'}",
            f"  - rationale: {plan.rationale}",
            f"  - confidence: {plan.confidence:.2f}",
        ]
    )
    if plan.feasible_encoders:
        lines.append(f"  - feasible_encoders: {', '.join(plan.feasible_encoders)}")
    if plan.fasta_path:
        lines.append(f"  - fasta_path: {_friendly_rel(Path(plan.fasta_path))}")
    if plan.peak_mode:
        lines.append(f"  - peak_mode: {plan.peak_mode}")
    if plan.notes:
        lines.append("Plan notes:")
        lines.extend(f"  - {note}" for note in plan.notes)
    return lines


def _plan_to_command(plan: EncodingPlan, input_path: Path) -> str:
    if plan.plan_kind == "cfdna_foundation":
        input_arg = input_path if input_path.is_dir() else input_path.parent
        parts = [
            "python",
            plan.script_name,
            "--input_dir",
            _friendly_rel(input_arg),
            "--fasta",
            _friendly_rel(Path(plan.fasta_path)) if plan.fasta_path else "<reference_fasta>",
            "--model",
            plan.encoder,
        ]
        if input_path.is_file():
            parts.extend(["--sample_id", _strip_known_input_suffix(input_path.name)])
        if plan.peak_mode:
            parts.extend(["--peak_mode", plan.peak_mode])
    else:
        parts = [
            "python",
            plan.script_name,
            "--signal",
            str(plan.signal),
            "--input_format",
            plan.input_format,
            "--input_dir",
            _friendly_rel(input_path),
            "--encoder",
            plan.encoder,
        ]
        if plan.fasta_path:
            parts.extend(["--fasta_path", _friendly_rel(Path(plan.fasta_path))])
        if plan.peak_mode:
            parts.extend(["--peak_mode", plan.peak_mode])
    if plan.device and plan.device != "auto":
        parts.extend(["--device", plan.device])
    if plan.allow_model_download:
        parts.append("--allow_model_download")
    return " ".join(parts)


def _session_log_path(input_path: Path) -> Path:
    root = get_data_root()
    resolved = input_path.resolve()
    try:
        dataset_name = resolved.relative_to(root).parts[0]
    except Exception:
        dataset_name = "tmp"
    log_dir = (root / dataset_name / "log").resolve()
    log_dir.mkdir(parents=True, exist_ok=True)
    timestamp = __import__("datetime").datetime.now().strftime("%Y%m%d_%H%M%S")
    return log_dir / f"blood_agent_session_{timestamp}.json"


def _write_session_log(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _print_plan(profile: DetectedInputProfile, plan: EncodingPlan, *, heading: str = "Recommended plan") -> None:
    print()
    if heading:
        print(f"{heading}:")
    for line in _plan_summary_lines(profile, plan):
        print(line)
    print()
    print("Suggested command:")
    print(f"  {_plan_to_command(plan, Path(profile.input_path))}")
    print()


def _print_llm_status(llm_client: LLMClient) -> None:
    print()
    print("LLM status:")
    print(json.dumps(llm_client.status(), ensure_ascii=False, indent=2))
    print()


def _print_agent_help() -> None:
    print()
    print("Agent commands:")
    print("  run / execute / continue / <Enter>  execute the current plan")
    print("  quit / stop / exit                  stop after planning")
    print("  status / plan                       print the current plan again")
    print("  encoders / options                  show feasible encoder choices")
    print("  llm                                 show current LLM backend status")
    print("  help                                show this help")
    print("  anything else                       treat as a natural-language preference")
    print()


def _interactive_agent_loop(
    *,
    profile: DetectedInputProfile,
    plan: EncodingPlan,
    llm_client: LLMClient,
) -> tuple[EncodingPlan, bool, list[dict[str, Any]]]:
    history: list[dict[str, Any]] = []
    _print_agent_help()
    while True:
        answer = input("agent> ").strip()
        lowered = answer.lower()
        if lowered in {"", "run", "execute", "continue", "go"}:
            history.append({"event": "execute_current_plan"})
            return plan, True, history
        if lowered in {"print", "stop", "quit", "exit", "q", "no"}:
            history.append({"event": "stop_after_planning"})
            return plan, False, history
        if lowered in {"status", "plan", "show"}:
            history.append({"event": "show_plan"})
            _print_plan(profile, plan, heading="Current plan")
            continue
        if lowered in {"encoders", "options", "models"}:
            history.append({"event": "show_encoders"})
            print()
            print("Feasible encoders:")
            for encoder_key in plan.feasible_encoders:
                print(f"  - {encoder_key}")
            print()
            continue
        if lowered in {"llm", "llm status"}:
            history.append({"event": "show_llm_status"})
            _print_llm_status(llm_client)
            continue
        if lowered in {"help", "?"}:
            history.append({"event": "show_help"})
            _print_agent_help()
            continue

        updated = apply_user_preference(profile, plan, answer, llm_client=llm_client)
        history.append(
            {
                "event": "preference",
                "text": answer,
                "changed": asdict(updated) != asdict(plan),
                "encoder": updated.encoder,
                "signal": updated.signal,
            }
        )
        plan = updated
        _print_plan(profile, plan, heading="Updated plan")


def execute_encoding_plan(
    input_path: str | Path,
    plan: EncodingPlan,
    *,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    resolved = resolve_data_path(input_path, path_kind="blood agent execution input", must_exist=True)
    verbose = progress_callback is None
    if plan.plan_kind == "cfdna_foundation":
        if not plan.fasta_path:
            raise ValueError("FASTA path is required for cfDNA foundation execution.")
        allowed_sample_ids = None
        effective_input = resolved
        if resolved.is_file():
            allowed_sample_ids = {_strip_known_input_suffix(resolved.name)}
            effective_input = resolved.parent
        return encode_cfdna_bed_feature_dataset(
            input_dir=effective_input,
            fasta_path=plan.fasta_path,
            model_key=plan.encoder,
            peak_mode=plan.peak_mode or "mask_from_raw",
            local_files_only=not plan.allow_model_download,
            device=plan.device,
            verbose=verbose,
            allowed_sample_ids=allowed_sample_ids,
            progress_callback=progress_callback,
        )
    return encode_blood_signal_dataset(
        signal=str(plan.signal),
        input_dir=resolved,
        input_format=plan.input_format,
        encoder=plan.encoder,
        fasta_path=plan.fasta_path,
        peak_mode=plan.peak_mode or "mask_from_raw",
        local_files_only=not plan.allow_model_download,
        device=plan.device,
        verbose=verbose,
        progress_callback=progress_callback,
    )


def _classify_encoding_failure(plan: EncodingPlan, exc: Exception) -> dict[str, Any]:
    message = str(exc).strip()
    lowered = message.lower()
    category = "unknown"
    retryable = False
    if "fasta path is required" in lowered:
        category = "missing_fasta"
        retryable = True
    elif isinstance(exc, (PermissionError,)) or "permission denied" in lowered:
        category = "permission_denied"
        retryable = False
    elif "api key" in lowered or "authentication" in lowered or "unauthorized" in lowered or "401" in lowered or "403" in lowered:
        category = "auth"
        retryable = False
    elif isinstance(exc, (ModuleNotFoundError, ImportError)) or "no module named" in lowered:
        category = "missing_dependency"
        retryable = False
    elif "cuda" in lowered and ("not available" in lowered or "out of memory" in lowered):
        category = "device_unavailable"
        retryable = True
    elif "mps" in lowered and ("not available" in lowered or "out of memory" in lowered or "unsupported" in lowered):
        category = "device_unavailable"
        retryable = True
    elif isinstance(exc, TimeoutError) or "timed out" in lowered or "connection reset" in lowered or "temporarily unavailable" in lowered:
        category = "transient_runtime"
        retryable = True
    elif isinstance(exc, FileNotFoundError) or "no such file" in lowered or "does not exist" in lowered:
        category = "missing_path"
        retryable = True
    elif "unsupported" in lowered or "mismatch" in lowered or "incompatible" in lowered:
        category = "invalid_configuration"
        retryable = True
    elif isinstance(exc, ValueError):
        category = "value_error"
        retryable = True
    return {
        "plan_kind": plan.plan_kind,
        "signal": plan.signal,
        "encoder": plan.encoder,
        "category": category,
        "exception_type": type(exc).__name__,
        "message": message,
        "retryable": retryable,
    }


def _llm_choose_encoding_recovery_action(
    *,
    profile: DetectedInputProfile,
    plan: EncodingPlan,
    failure: dict[str, Any],
    candidates: list[dict[str, Any]],
    llm_client: LLMClient | None,
    recovery_history: list[dict[str, Any]] | None = None,
) -> str | None:
    if llm_client is None or not llm_client.enabled or len(candidates) <= 1:
        return None
    prompt = (
        "You are selecting a single safe automatic recovery action after a blood-encoding failure. "
        "Choose only from the candidate action keys below. "
        "Return JSON only with keys action_key and reason. "
        "Prefer the most conservative action that can recover without user input.\n"
        f"Profile: {json.dumps(asdict(profile), ensure_ascii=False)}\n"
        f"Plan: {json.dumps(asdict(plan), ensure_ascii=False)}\n"
        f"Failure: {json.dumps(failure, ensure_ascii=False)}\n"
        f"Recent recovery history: {json.dumps((recovery_history or [])[-8:], ensure_ascii=False)}\n"
        f"Candidates: {json.dumps(candidates, ensure_ascii=False)}"
    )
    parsed = safe_parse_json(llm_client.complete(summary_prompt(
        "Select at most one conservative encoding recovery action from the candidate keys. Return JSON action_key and reason. Request local error review if the aggregate evidence is insufficient.",
        context={"profile": asdict(profile), "plan": asdict(plan), "failure": failure, "candidates": candidates})))
    if not isinstance(parsed, dict):
        return None
    action_key = str(parsed.get("action_key") or "").strip()
    if action_key and any(item.get("key") == action_key for item in candidates):
        return action_key
    return None


def _candidate_encoding_recovery_actions(
    *,
    profile: DetectedInputProfile,
    plan: EncodingPlan,
    failure: dict[str, Any],
    recovery_history: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    category = str(failure.get("category") or "")
    if category == "missing_fasta" and profile.fasta_candidate:
        actions.append(
            {
                "key": "inject_profile_fasta",
                "description": f"Use discovered FASTA: {profile.fasta_candidate}",
                "safe_auto": True,
                "fasta_path": profile.fasta_candidate,
            }
        )
    if category == "device_unavailable":
        actions.append(
            {
                "key": "fallback_device_cpu",
                "description": "Retry the encoding plan with device=cpu.",
                "safe_auto": True,
            }
        )
    if category in {"missing_path", "invalid_configuration", "value_error"}:
        actions.append(
            {
                "key": "redetect_and_replan",
                "description": "Redetect the input profile and rebuild the encoding plan from current files.",
                "safe_auto": True,
            }
        )
    blocked = _recent_failed_encoding_actions(
        recovery_history,
        category=category,
    )
    if blocked:
        actions = [item for item in actions if str(item.get("key") or "") not in blocked] or actions
    return actions


def _apply_encoding_recovery_action(
    *,
    input_path: str | Path,
    profile: DetectedInputProfile,
    plan: EncodingPlan,
    action_key: str,
    llm_client: LLMClient | None = None,
) -> tuple[DetectedInputProfile, EncodingPlan, dict[str, Any]]:
    if action_key == "inject_profile_fasta":
        updated = EncodingPlan(**asdict(plan))
        updated.fasta_path = profile.fasta_candidate
        updated.notes = _dedupe_strs(list(updated.notes) + [f"Auto-recovery injected FASTA path: {profile.fasta_candidate}"])
        return profile, updated, {"action": action_key, "fasta_path": profile.fasta_candidate}
    if action_key == "fallback_device_cpu":
        updated = EncodingPlan(**asdict(plan))
        updated.device = "cpu"
        updated.notes = _dedupe_strs(list(updated.notes) + ["Auto-recovery retried with device=cpu."])
        return profile, updated, {"action": action_key, "device": "cpu"}
    if action_key == "redetect_and_replan":
        fasta_hint = plan.fasta_path or profile.fasta_candidate
        refreshed = detect_blood_input_profile(input_path, fasta_path=fasta_hint or None)
        rebuilt = recommend_encoding_plan(refreshed)
        if plan.user_preference:
            rebuilt = apply_user_preference(refreshed, rebuilt, plan.user_preference, llm_client=llm_client)
        else:
            if plan.device:
                rebuilt.device = plan.device
            rebuilt.allow_model_download = plan.allow_model_download
        rebuilt.notes = _dedupe_strs(list(rebuilt.notes) + ["Auto-recovery rebuilt the encoding plan from the current input path."])
        return refreshed, rebuilt, {"action": action_key}
    raise ValueError(f"Unsupported encoding recovery action: {action_key}")


def execute_encoding_plan_with_recovery(
    input_path: str | Path,
    profile: DetectedInputProfile,
    plan: EncodingPlan,
    *,
    llm_client: LLMClient | None = None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    max_auto_retries: int = 2,
    recovery_history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    current_profile = profile
    current_plan = plan
    attempts: list[dict[str, Any]] = []
    tried_actions: set[str] = set()

    for _ in range(max_auto_retries + 1):
        try:
            summary = execute_encoding_plan(
                input_path,
                current_plan,
                progress_callback=progress_callback,
            )
            if attempts:
                summary = dict(summary)
                summary["auto_recovery"] = {
                    "attempts": attempts,
                    "recovered": True,
                }
            _append_encoding_recovery_history(
                recovery_history,
                recovered=bool(attempts),
                failure=None,
                attempts=attempts,
                plan=current_plan,
            )
            return summary
        except Exception as exc:
            failure = _classify_encoding_failure(current_plan, exc)
            candidates = [
                item
                for item in _candidate_encoding_recovery_actions(
                    profile=current_profile,
                    plan=current_plan,
                    failure=failure,
                    recovery_history=recovery_history,
                )
                if str(item.get("key") or "") not in tried_actions and item.get("safe_auto")
            ]
            if not failure.get("retryable") or not candidates:
                _append_encoding_recovery_history(
                    recovery_history,
                    recovered=False,
                    failure=failure,
                    attempts=attempts,
                    plan=current_plan,
                )
                raise RuntimeError(
                    json.dumps(
                        {
                            "failure": failure,
                            "recovery_attempts": attempts,
                        },
                        ensure_ascii=False,
                    )
                ) from exc
            chosen_key = _llm_choose_encoding_recovery_action(
                profile=current_profile,
                plan=current_plan,
                failure=failure,
                candidates=candidates,
                llm_client=llm_client,
                recovery_history=recovery_history,
            ) or str(candidates[0].get("key") or "")
            chosen = next((item for item in candidates if str(item.get("key") or "") == chosen_key), None)
            if chosen is None:
                _append_encoding_recovery_history(
                    recovery_history,
                    recovered=False,
                    failure=failure,
                    attempts=attempts,
                    plan=current_plan,
                )
                raise RuntimeError(
                    json.dumps(
                        {
                            "failure": failure,
                            "recovery_attempts": attempts,
                        },
                        ensure_ascii=False,
                    )
                ) from exc
            tried_actions.add(chosen_key)
            try:
                current_profile, current_plan, applied = _apply_encoding_recovery_action(
                    input_path=input_path,
                    profile=current_profile,
                    plan=current_plan,
                    action_key=chosen_key,
                    llm_client=llm_client,
                )
            except Exception as recovery_exc:
                attempts.append(
                    {
                        "error": failure,
                        "action": chosen_key,
                        "recovery_error": f"{type(recovery_exc).__name__}: {recovery_exc}",
                    }
                )
                _append_encoding_recovery_history(
                    recovery_history,
                    recovered=False,
                    failure=failure,
                    attempts=attempts,
                    plan=current_plan,
                )
                raise RuntimeError(
                    json.dumps(
                        {
                            "failure": failure,
                            "recovery_attempts": attempts,
                        },
                        ensure_ascii=False,
                    )
                ) from recovery_exc
            attempts.append(
                {
                    "error": failure,
                    "action": chosen_key,
                    "applied": applied,
                }
            )
    _append_encoding_recovery_history(
        recovery_history,
        recovered=False,
        failure={"category": "retry_limit_reached", "message": "Automatic recovery retry limit reached."},
        attempts=attempts,
        plan=current_plan,
    )
    raise RuntimeError(
        json.dumps(
            {
                "failure": {
                    "category": "retry_limit_reached",
                    "message": "Automatic recovery retry limit reached.",
                },
                "recovery_attempts": attempts,
            },
            ensure_ascii=False,
        )
    )


def run_blood_encoding_agent(
    *,
    input_path: str | None,
    preference: str = "",
    execute: bool = False,
    print_only: bool = False,
    fasta_path: str | None = None,
    llm_provider: str | None = None,
    llm_model: str | None = None,
    llm_base_url: str | None = None,
    llm_model_path: str | None = None,
    llm_api_key: str | None = None,
    prompt_llm_api_key: bool = False,
) -> int:
    interactive_stdin = sys.stdin.isatty()
    path_value = input_path
    if not path_value:
        path_value = input("Data path> ").strip()
    if not path_value:
        raise ValueError("Input path is required.")

    llm_client = LLMClient(
        provider=llm_provider,
        model=llm_model,
        model_path=llm_model_path,
        base_url=llm_base_url,
        api_key=llm_api_key,
    )
    if prompt_llm_api_key and interactive_stdin and not llm_client.enabled:
        status = llm_client.status()
        if status["disable_reason"] == "missing api key":
            entered = getpass(f"{status['provider']} API key> ").strip()
            if entered:
                llm_client = LLMClient(
                    provider=llm_provider,
                    model=llm_model,
                    model_path=llm_model_path,
                    base_url=llm_base_url,
                    api_key=entered,
                )

    profile = detect_blood_input_profile(path_value, fasta_path=fasta_path)
    plan = recommend_encoding_plan(profile)
    interaction_history: list[dict[str, Any]] = []
    recovery_history: list[dict[str, Any]] = []
    _print_plan(profile, plan)
    _print_llm_status(llm_client)

    pref_text = preference
    if not pref_text and not print_only and interactive_stdin:
        pref_text = input(
            "Tell me any preference in plain language, or just press Enter to continue with the recommendation> "
        ).strip()
    if pref_text:
        interaction_history.append({"event": "initial_preference", "text": pref_text})
        plan = apply_user_preference(profile, plan, pref_text, llm_client=llm_client)
        _print_plan(profile, plan, heading="Updated plan")

    execute_now = bool(execute)
    if not print_only and not execute_now:
        if not interactive_stdin:
            print("Non-interactive stdin detected; stopping after planning.")
        else:
            plan, execute_now, repl_history = _interactive_agent_loop(
                profile=profile,
                plan=plan,
                llm_client=llm_client,
            )
            interaction_history.extend(repl_history)

    session_payload = {
        "profile": asdict(profile),
        "plan": asdict(plan),
        "command_preview": _plan_to_command(plan, Path(profile.input_path)),
        "execute_requested": bool(execute_now and not print_only),
        "llm": llm_client.status(),
        "interaction_history": interaction_history,
        "recovery_history": recovery_history,
    }
    session_log = _session_log_path(Path(profile.input_path))
    _write_session_log(session_log, session_payload)
    print(f"Session log: {session_log}")

    if print_only:
        return 0

    if not execute_now:
        return 0

    try:
        summary = execute_encoding_plan_with_recovery(
            profile.input_path,
            profile,
            plan,
            llm_client=llm_client,
            recovery_history=recovery_history,
        )
    except Exception as exc:
        payload: dict[str, Any]
        try:
            payload = json.loads(str(exc))
        except Exception:
            payload = {"failure": {"message": f"{type(exc).__name__}: {exc}"}, "recovery_attempts": []}
        session_payload["execution_summary"] = payload
        _write_session_log(session_log, session_payload)
        print()
        print("Execution failed after automatic recovery attempts:")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1

    session_payload["execution_summary"] = summary
    _write_session_log(session_log, session_payload)
    print()
    print("Execution summary:")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    interpretation = build_result_interpretation(
        task_key="blood_encoding",
        summary=summary,
        llm_client=llm_client,
        active_path=profile.input_path,
        goal=preference or "",
    )
    if interpretation:
        print()
        print("Result interpretation:")
        print(interpretation)
    next_steps = build_followup_advice(
        task_key="blood_encoding",
        summary=summary,
        llm_client=llm_client,
        active_path=profile.input_path,
        goal=preference or "",
    )
    if next_steps:
        print()
        print("Suggested next steps:")
        for line in next_steps:
            print(f"- {line}")
    return 0

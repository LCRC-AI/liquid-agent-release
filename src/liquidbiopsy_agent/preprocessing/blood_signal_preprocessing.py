from __future__ import annotations

import gzip
import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

import numpy as np
import pandas as pd

from liquidbiopsy_agent.preprocessing.epigenomic_preprocessing import (
    load_scale_factors,
    summarise_region_signal_from_interval_file,
)
from liquidbiopsy_agent.preprocessing.lpwgs_preprocessing import correct_and_segment_lpwgs_bins
from liquidbiopsy_agent.preprocessing.signal_inputs import _materialize_alignment_fragments_to_bed_dir
from liquidbiopsy_agent.utils.io import write_csv, write_json
from liquidbiopsy_agent.utils.storage import get_preprocessing_root, resolve_data_path


_INTERVAL_TEXT_INPUT_FORMATS = {
    "bed",
    "bed.gz",
    "narrowpeak",
    "narrowpeak.gz",
    "broadpeak",
    "broadpeak.gz",
    "gappedpeak",
    "gappedpeak.gz",
}
_ALIGNMENT_INPUT_FORMATS = {"bam", "cram"}
_VARIANT_INPUT_FORMATS = {
    "vcf",
    "vcf.gz",
    "maf",
    "maf.gz",
    "maf.tsv",
    "maf.tsv.gz",
    "csv",
    "tsv",
    "tsv.gz",
    "parquet",
}

_CHIP_GENE_SET = (
    "ASXL1",
    "BCOR",
    "CBL",
    "CREBBP",
    "DNMT3A",
    "GNAS",
    "IDH1",
    "IDH2",
    "JAK2",
    "KRAS",
    "NRAS",
    "PIK3CA",
    "PPM1D",
    "SF3B1",
    "SRSF2",
    "TET2",
    "TP53",
)


class PreprocessingCancelled(RuntimeError):
    """Raised when a user cancels a long-running preprocessing task."""
_CANONICAL_CHROMS = tuple([f"chr{i}" for i in range(1, 23)] + ["chrX", "chrY", "chrM"])


@dataclass(frozen=True)
class PreprocessingStepSpec:
    key: str
    label: str
    summary: str
    applies_to: tuple[str, ...]
    implementation_status: str
    notes: str = ""


@dataclass(frozen=True)
class BloodPreprocessingSpec:
    signal: str
    default_profile: str
    supported_input_formats: tuple[str, ...]
    default_steps: tuple[str, ...]
    optional_steps: tuple[str, ...]
    notes: str


@dataclass(frozen=True)
class PreprocessingProfileOption:
    key: str
    label: str
    summary: str
    applies_to: tuple[str, ...]
    required_parameters: tuple[str, ...] = ()
    default_overrides: dict[str, Any] | None = None


_STEP_SPECS: dict[str, PreprocessingStepSpec] = {
    "interval_schema_cleanup": PreprocessingStepSpec(
        key="interval_schema_cleanup",
        label="Interval Schema Cleanup",
        summary="Normalize chromosome / start / end columns and drop malformed intervals.",
        applies_to=("cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs"),
        implementation_status="implemented",
    ),
    "canonical_chromosome_filter": PreprocessingStepSpec(
        key="canonical_chromosome_filter",
        label="Canonical Chromosome Filter",
        summary="Restrict intervals to chr1-22, chrX, chrY, chrM by default.",
        applies_to=("cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs"),
        implementation_status="implemented",
    ),
    "focus_region_selection": PreprocessingStepSpec(
        key="focus_region_selection",
        label="Focus Region Selection",
        summary="Restrict or clip signals to priority regions such as promoters, OCRs, or custom panels.",
        applies_to=("cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs"),
        implementation_status="implemented",
        notes="Current lightweight implementation supports overlap, midpoint, and clip policies for BED-like interval inputs.",
    ),
    "alignment_fragment_filtering": PreprocessingStepSpec(
        key="alignment_fragment_filtering",
        label="Alignment Fragment Filtering",
        summary="Materialize BAM/CRAM into fragment intervals after skipping unmapped, duplicate, secondary, and supplementary reads.",
        applies_to=("cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs"),
        implementation_status="implemented",
        notes="This reuses the current alignment-to-fragment materialization already present in the blood encoding layer.",
    ),
    "fragment_length_selection": PreprocessingStepSpec(
        key="fragment_length_selection",
        label="Fragment Length Selection",
        summary="Optionally keep only a target fragment-length band, e.g. short fragments for enrichment.",
        applies_to=("cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs"),
        implementation_status="implemented",
        notes="Literature supports optional in-silico size selection, but it should stay optional for CNV-sensitive LPWGS workflows.",
    ),
    "genomewide_binning": PreprocessingStepSpec(
        key="genomewide_binning",
        label="Genome-wide Binning",
        summary="Convert cleaned fragment intervals into fixed-width genome bins for CNV-aware preprocessing.",
        applies_to=("lpwgs", "ulpwgs"),
        implementation_status="implemented",
    ),
    "gc_mappability_correction": PreprocessingStepSpec(
        key="gc_mappability_correction",
        label="GC / Mappability Correction",
        summary="Correct genome-wide bin counts for GC and mappability bias before downstream CNV inference.",
        applies_to=("lpwgs", "ulpwgs"),
        implementation_status="implemented",
        notes="Current implementation applies a lightweight linear correction when a bin-annotation table provides GC and/or mappability columns.",
    ),
    "segmentation_and_burden": PreprocessingStepSpec(
        key="segmentation_and_burden",
        label="Segmentation and Burden Estimation",
        summary="Segment corrected copy-ratio profiles and derive arm-level / aneuploidy metrics.",
        applies_to=("lpwgs", "ulpwgs"),
        implementation_status="implemented",
    ),
    "region_signal_aggregation": PreprocessingStepSpec(
        key="region_signal_aggregation",
        label="Region Signal Aggregation",
        summary="Aggregate cleaned intervals onto promoter, enhancer, OCR, or custom region panels before encoding or comparison.",
        applies_to=("cfchip_seq", "cfmedip_seq", "medip_seq"),
        implementation_status="implemented",
    ),
    "background_signal_normalization": PreprocessingStepSpec(
        key="background_signal_normalization",
        label="Background-Aware Signal Normalization",
        summary="Estimate local background and extract signal-over-background at promoter / enhancer / gene-body windows.",
        applies_to=("cfchip_seq",),
        implementation_status="implemented",
        notes="Current implementation normalizes target-region counts against a supplied background-region panel.",
    ),
    "spikein_bias_normalization": PreprocessingStepSpec(
        key="spikein_bias_normalization",
        label="Spike-in Bias Normalization",
        summary="Apply declared per-sample spike-in or control scale factors to region counts; feature-specific length/GC/CpG bias is not fitted.",
        applies_to=("cfmedip_seq", "medip_seq"),
        implementation_status="implemented",
        notes="Current implementation consumes a per-sample scale-factor table as a practical spike-in / control normalization hook.",
    ),
    "problematic_region_filtering": PreprocessingStepSpec(
        key="problematic_region_filtering",
        label="Problematic Region Filtering",
        summary="Filter blacklist, repetitive, and low-mappability regions before region-level comparison.",
        applies_to=("cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs"),
        implementation_status="implemented",
        notes="Implemented via interval-level blacklist filtering and optional LPWGS bin-level blacklist / mappability filtering.",
    ),
    "variant_table_qc": PreprocessingStepSpec(
        key="variant_table_qc",
        label="Variant Table QC",
        summary="Normalize variant fields, keep per-sample summaries, and apply optional QUAL / VAF thresholds.",
        applies_to=("ctdna_variant", "variant"),
        implementation_status="implemented",
    ),
    "chip_gene_filtering": PreprocessingStepSpec(
        key="chip_gene_filtering",
        label="CHIP Gene Filtering",
        summary="Optionally exclude variants in a declared CHIP-associated gene list; this does not exclude all hematopoietic variants or establish tumour origin.",
        applies_to=("ctdna_variant", "variant"),
        implementation_status="implemented",
    ),
    "umi_error_suppression": PreprocessingStepSpec(
        key="umi_error_suppression",
        label="UMI / Error Suppression",
        summary="Collapse UMI families or ingest already error-suppressed variant tables.",
        applies_to=("ctdna_variant", "variant"),
        implementation_status="planned",
    ),
    "matched_normal_filtering": PreprocessingStepSpec(
        key="matched_normal_filtering",
        label="Matched-Normal / PBMC Filtering",
        summary="Use PBMC or WBC matched sequencing to remove CHIP or germline-confounded variants.",
        applies_to=("ctdna_variant", "variant"),
        implementation_status="implemented",
        notes="Current implementation removes exact chrom/pos/ref/alt matches from a matched-normal variant table or directory.",
    ),
}


_SPEC_MAP: dict[str, BloodPreprocessingSpec] = {
    "cfchip_seq": BloodPreprocessingSpec(
        signal="cfchip_seq",
        default_profile="cfchip_interval_cleanup",
        supported_input_formats=tuple(sorted(_INTERVAL_TEXT_INPUT_FORMATS | _ALIGNMENT_INPUT_FORMATS)),
        default_steps=("interval_schema_cleanup", "canonical_chromosome_filter"),
        optional_steps=(
            "alignment_fragment_filtering",
            "focus_region_selection",
            "fragment_length_selection",
            "problematic_region_filtering",
            "region_signal_aggregation",
            "background_signal_normalization",
        ),
        notes=(
            "Default keeps cfChIP preprocessing lightweight and loss-minimizing. "
            "Optional region aggregation plus background-region normalization now covers the most common panel-style cfChIP preprocessing path."
        ),
    ),
    "cfmedip_seq": BloodPreprocessingSpec(
        signal="cfmedip_seq",
        default_profile="cfmedip_interval_cleanup",
        supported_input_formats=tuple(sorted(_INTERVAL_TEXT_INPUT_FORMATS | _ALIGNMENT_INPUT_FORMATS)),
        default_steps=("interval_schema_cleanup", "canonical_chromosome_filter"),
        optional_steps=(
            "alignment_fragment_filtering",
            "focus_region_selection",
            "fragment_length_selection",
            "problematic_region_filtering",
            "region_signal_aggregation",
            "spikein_bias_normalization",
        ),
        notes=(
            "Current executable subset performs interval cleanup and optional focus-region selection. "
            "Region aggregation, blacklist filtering, and per-sample spike-in scale normalization are now available for methylation-enrichment style preprocessing."
        ),
    ),
    "medip_seq": BloodPreprocessingSpec(
        signal="medip_seq",
        default_profile="medip_interval_cleanup",
        supported_input_formats=tuple(sorted(_INTERVAL_TEXT_INPUT_FORMATS | _ALIGNMENT_INPUT_FORMATS)),
        default_steps=("interval_schema_cleanup", "canonical_chromosome_filter"),
        optional_steps=(
            "alignment_fragment_filtering",
            "focus_region_selection",
            "fragment_length_selection",
            "problematic_region_filtering",
            "region_signal_aggregation",
            "spikein_bias_normalization",
        ),
        notes="Alias of cfMeDIP preprocessing policy for methylation-enrichment interval signals.",
    ),
    "lpwgs": BloodPreprocessingSpec(
        signal="lpwgs",
        default_profile="lpwgs_interval_cleanup",
        supported_input_formats=("bed", "bed.gz", "bam", "cram"),
        default_steps=("interval_schema_cleanup", "canonical_chromosome_filter", "genomewide_binning", "segmentation_and_burden"),
        optional_steps=("alignment_fragment_filtering", "fragment_length_selection", "problematic_region_filtering", "gc_mappability_correction"),
        notes=(
            "For correctness, default LPWGS preprocessing does not apply in-silico size selection. "
            "The executable subset now includes genome-wide binning and lightweight segmentation; GC / mappability correction becomes active when bin annotations are supplied."
        ),
    ),
    "ulpwgs": BloodPreprocessingSpec(
        signal="ulpwgs",
        default_profile="ulpwgs_interval_cleanup",
        supported_input_formats=("bed", "bed.gz", "bam", "cram"),
        default_steps=("interval_schema_cleanup", "canonical_chromosome_filter", "genomewide_binning", "segmentation_and_burden"),
        optional_steps=("alignment_fragment_filtering", "fragment_length_selection", "problematic_region_filtering", "gc_mappability_correction"),
        notes="Alias of LPWGS preprocessing policy for ultra-low-pass whole-genome data.",
    ),
    "ctdna_variant": BloodPreprocessingSpec(
        signal="ctdna_variant",
        default_profile="variant_table_qc",
        supported_input_formats=tuple(sorted(_VARIANT_INPUT_FORMATS)),
        default_steps=("variant_table_qc",),
        optional_steps=("chip_gene_filtering", "umi_error_suppression", "matched_normal_filtering"),
        notes=(
            "Current executable subset normalizes fields and supports optional QUAL / VAF / CHIP-gene filtering. "
            "Matched-normal filtering is now available when matched normal variant tables are supplied. UMI consensus remains upstream of this layer."
        ),
    ),
    "variant": BloodPreprocessingSpec(
        signal="variant",
        default_profile="variant_table_qc",
        supported_input_formats=tuple(sorted(_VARIANT_INPUT_FORMATS)),
        default_steps=("variant_table_qc",),
        optional_steps=("chip_gene_filtering", "umi_error_suppression", "matched_normal_filtering"),
        notes="Alias of ctDNA variant preprocessing policy.",
    ),
}


_PROFILE_OPTIONS: dict[str, tuple[PreprocessingProfileOption, ...]] = {
    "cfchip_seq": (
        PreprocessingProfileOption(
            key="cfchip_interval_cleanup",
            label="Cleanup Only",
            summary="Canonical interval cleanup without region-panel summarization.",
            applies_to=("cfchip_seq",),
        ),
        PreprocessingProfileOption(
            key="cfchip_panel_summary",
            label="Panel Summary",
            summary="Clean intervals and aggregate signal over a supplied promoter / enhancer / OCR panel.",
            applies_to=("cfchip_seq",),
            required_parameters=("region_set_bed",),
        ),
        PreprocessingProfileOption(
            key="cfchip_background_aware",
            label="Background-Aware Panel",
            summary="Aggregate over a supplied region panel and normalize against supplied background regions.",
            applies_to=("cfchip_seq",),
            required_parameters=("region_set_bed", "background_regions_bed"),
        ),
    ),
    "cfmedip_seq": (
        PreprocessingProfileOption(
            key="cfmedip_interval_cleanup",
            label="Cleanup Only",
            summary="Canonical interval cleanup without region-panel summarization.",
            applies_to=("cfmedip_seq",),
        ),
        PreprocessingProfileOption(
            key="cfmedip_panel_summary",
            label="Panel Summary",
            summary="Clean intervals and aggregate signal over a supplied methylation-focused region panel.",
            applies_to=("cfmedip_seq",),
            required_parameters=("region_set_bed",),
        ),
        PreprocessingProfileOption(
            key="cfmedip_scale_normalized_panel",
            label="Scale-Normalized Panel",
            summary="Region-panel aggregation with sample-level spike-in / control scale normalization.",
            applies_to=("cfmedip_seq",),
            required_parameters=("region_set_bed", "scale_table"),
        ),
    ),
    "medip_seq": (
        PreprocessingProfileOption(
            key="medip_interval_cleanup",
            label="Cleanup Only",
            summary="Canonical interval cleanup without region-panel summarization.",
            applies_to=("medip_seq",),
        ),
        PreprocessingProfileOption(
            key="medip_panel_summary",
            label="Panel Summary",
            summary="Clean intervals and aggregate signal over a supplied methylation-focused region panel.",
            applies_to=("medip_seq",),
            required_parameters=("region_set_bed",),
        ),
        PreprocessingProfileOption(
            key="medip_scale_normalized_panel",
            label="Scale-Normalized Panel",
            summary="Region-panel aggregation with sample-level spike-in / control scale normalization.",
            applies_to=("medip_seq",),
            required_parameters=("region_set_bed", "scale_table"),
        ),
    ),
    "lpwgs": (
        PreprocessingProfileOption(
            key="lpwgs_interval_cleanup",
            label="Default CNV-Ready",
            summary="Clean intervals, emit genome bins, and derive segmentation-ready CNV summaries.",
            applies_to=("lpwgs",),
            default_overrides={"emit_bin_counts": True},
        ),
        PreprocessingProfileOption(
            key="lpwgs_cleanup_only",
            label="Cleanup Only",
            summary="Only clean intervals and skip downstream genome binning / CNV summarization.",
            applies_to=("lpwgs",),
            default_overrides={"emit_bin_counts": False},
        ),
        PreprocessingProfileOption(
            key="lpwgs_gc_corrected",
            label="GC-Corrected CNV",
            summary="CNV-ready preprocessing with lightweight GC / mappability-aware correction.",
            applies_to=("lpwgs",),
            required_parameters=("bin_annotation_table",),
            default_overrides={"emit_bin_counts": True},
        ),
    ),
    "ulpwgs": (
        PreprocessingProfileOption(
            key="ulpwgs_interval_cleanup",
            label="Default CNV-Ready",
            summary="Clean intervals, emit genome bins, and derive segmentation-ready CNV summaries.",
            applies_to=("ulpwgs",),
            default_overrides={"emit_bin_counts": True},
        ),
        PreprocessingProfileOption(
            key="ulpwgs_cleanup_only",
            label="Cleanup Only",
            summary="Only clean intervals and skip downstream genome binning / CNV summarization.",
            applies_to=("ulpwgs",),
            default_overrides={"emit_bin_counts": False},
        ),
        PreprocessingProfileOption(
            key="ulpwgs_gc_corrected",
            label="GC-Corrected CNV",
            summary="CNV-ready preprocessing with lightweight GC / mappability-aware correction.",
            applies_to=("ulpwgs",),
            required_parameters=("bin_annotation_table",),
            default_overrides={"emit_bin_counts": True},
        ),
    ),
    "ctdna_variant": (
        PreprocessingProfileOption(
            key="variant_table_qc",
            label="Variant QC",
            summary="Normalize fields and keep preprocessing conservative.",
            applies_to=("ctdna_variant",),
        ),
        PreprocessingProfileOption(
            key="variant_strict_somatic",
            label="Strict Somatic Filter",
            summary="Apply stricter somatic-style filtering with CHIP exclusion and conservative QUAL/VAF defaults.",
            applies_to=("ctdna_variant",),
            default_overrides={"exclude_chip_genes": True, "min_vaf": 0.005, "min_qual": 30.0},
        ),
        PreprocessingProfileOption(
            key="variant_matched_normal",
            label="Matched-Normal Aware",
            summary="Use matched-normal overlap filtering in addition to conservative somatic-style filtering.",
            applies_to=("ctdna_variant",),
            required_parameters=("matched_normal_dir",),
            default_overrides={"exclude_chip_genes": True, "min_vaf": 0.005, "min_qual": 30.0},
        ),
    ),
    "variant": (
        PreprocessingProfileOption(
            key="variant_table_qc",
            label="Variant QC",
            summary="Normalize fields and keep preprocessing conservative.",
            applies_to=("variant",),
        ),
        PreprocessingProfileOption(
            key="variant_strict_somatic",
            label="Strict Somatic Filter",
            summary="Apply stricter somatic-style filtering with CHIP exclusion and conservative QUAL/VAF defaults.",
            applies_to=("variant",),
            default_overrides={"exclude_chip_genes": True, "min_vaf": 0.005, "min_qual": 30.0},
        ),
        PreprocessingProfileOption(
            key="variant_matched_normal",
            label="Matched-Normal Aware",
            summary="Use matched-normal overlap filtering in addition to conservative somatic-style filtering.",
            applies_to=("variant",),
            required_parameters=("matched_normal_dir",),
            default_overrides={"exclude_chip_genes": True, "min_vaf": 0.005, "min_qual": 30.0},
        ),
    ),
}


def list_supported_blood_preprocessing_specs() -> dict[str, BloodPreprocessingSpec]:
    return dict(_SPEC_MAP)


def list_supported_blood_preprocessing_profiles(signal: str | None = None) -> dict[str, list[dict[str, Any]]]:
    if signal is None:
        return {
            key: [asdict(option) for option in options]
            for key, options in _PROFILE_OPTIONS.items()
        }
    signal_key = str(signal).strip().lower()
    return {signal_key: [asdict(option) for option in _PROFILE_OPTIONS.get(signal_key, ())]}


def _resolve_preprocessing_profile_option(signal_key: str, preprocess_profile: str | None) -> PreprocessingProfileOption:
    options = _PROFILE_OPTIONS.get(signal_key, ())
    if not options:
        raise ValueError(f"No preprocessing profiles registered for signal '{signal_key}'.")
    requested = str(preprocess_profile or _SPEC_MAP[signal_key].default_profile).strip().lower()
    for option in options:
        if option.key == requested:
            return option
    supported = ", ".join(option.key for option in options)
    raise ValueError(f"Unsupported preprocessing profile '{requested}' for signal '{signal_key}'. Supported: {supported}")


def plan_blood_preprocessing(
    *,
    signal: str,
    input_format: str,
    preprocess_profile: str | None = None,
    focus_regions_bed: str | Path | None = None,
    blacklist_regions_bed: str | Path | None = None,
    region_set_bed: str | Path | None = None,
    background_regions_bed: str | Path | None = None,
    scale_table: str | Path | None = None,
    min_length: int | None = None,
    max_length: int | None = None,
    emit_bin_counts: bool = True,
    bin_annotation_table: str | Path | None = None,
    min_mappability: float | None = None,
    arm_annotation_table: str | Path | None = None,
    min_vaf: float | None = None,
    min_qual: float | None = None,
    exclude_chip_genes: bool = False,
    matched_normal_dir: str | Path | None = None,
) -> dict[str, Any]:
    signal_key = str(signal).strip().lower()
    in_fmt = str(input_format).strip().lower()
    if signal_key not in _SPEC_MAP:
        raise ValueError(f"Unsupported blood preprocessing signal: {signal}")
    spec = _SPEC_MAP[signal_key]
    profile_option = _resolve_preprocessing_profile_option(signal_key, preprocess_profile)
    if in_fmt not in spec.supported_input_formats:
        raise ValueError(
            f"Input format '{input_format}' is not supported for preprocessing signal '{signal}'. "
            f"Supported: {', '.join(spec.supported_input_formats)}"
        )
    override_map = dict(profile_option.default_overrides or {})
    if "emit_bin_counts" in override_map:
        emit_bin_counts = bool(override_map["emit_bin_counts"])
    if "exclude_chip_genes" in override_map and not exclude_chip_genes:
        exclude_chip_genes = bool(override_map["exclude_chip_genes"])
    if "min_vaf" in override_map and min_vaf is None:
        min_vaf = float(override_map["min_vaf"])
    if "min_qual" in override_map and min_qual is None:
        min_qual = float(override_map["min_qual"])
    missing_required = [
        param_name
        for param_name in profile_option.required_parameters
        if locals().get(param_name) is None
    ]
    if missing_required:
        raise ValueError(
            f"Preprocessing profile '{profile_option.key}' for signal '{signal_key}' requires: {', '.join(missing_required)}"
        )
    steps = list(spec.default_steps)
    if in_fmt in _ALIGNMENT_INPUT_FORMATS and "alignment_fragment_filtering" not in steps:
        steps.insert(0, "alignment_fragment_filtering")
    if focus_regions_bed is not None and "focus_region_selection" not in steps:
        steps.append("focus_region_selection")
    if blacklist_regions_bed is not None and signal_key in {"cfchip_seq", "cfmedip_seq", "medip_seq", "lpwgs", "ulpwgs"}:
        steps.append("problematic_region_filtering")
    if min_length is not None or max_length is not None:
        steps.append("fragment_length_selection")
    if signal_key in {"cfchip_seq", "cfmedip_seq", "medip_seq"} and region_set_bed is not None:
        steps.append("region_signal_aggregation")
    if signal_key == "cfchip_seq" and region_set_bed is not None and background_regions_bed is not None:
        steps.append("background_signal_normalization")
    if signal_key in {"cfmedip_seq", "medip_seq"} and region_set_bed is not None and scale_table is not None:
        steps.append("spikein_bias_normalization")
    if signal_key in {"lpwgs", "ulpwgs"} and emit_bin_counts:
        if "genomewide_binning" not in steps:
            steps.append("genomewide_binning")
        if "segmentation_and_burden" not in steps:
            steps.append("segmentation_and_burden")
    if signal_key in {"lpwgs", "ulpwgs"} and bin_annotation_table is not None:
        steps.append("gc_mappability_correction")
    if signal_key in {"lpwgs", "ulpwgs"} and min_mappability is not None and "problematic_region_filtering" not in steps:
        steps.append("problematic_region_filtering")
    if signal_key in {"ctdna_variant", "variant"} and exclude_chip_genes:
        steps.append("chip_gene_filtering")
    if signal_key in {"ctdna_variant", "variant"} and matched_normal_dir is not None:
        steps.append("matched_normal_filtering")
    steps = list(dict.fromkeys(steps))
    plan = {
        "signal": signal_key,
        "input_format": in_fmt,
        "default_profile": spec.default_profile,
        "preprocess_profile": profile_option.key,
        "profile_label": profile_option.label,
        "profile_summary": profile_option.summary,
        "implemented_steps": [s for s in steps if _STEP_SPECS[s].implementation_status == "implemented"],
        "available_optional_steps": [s for s in spec.optional_steps if _STEP_SPECS[s].implementation_status == "implemented" and s not in steps],
        "planned_future_steps": [s for s in spec.optional_steps if _STEP_SPECS[s].implementation_status != "implemented"],
        "available_profiles": [asdict(option) for option in _PROFILE_OPTIONS.get(signal_key, ())],
        "parameter_hints": {
            "preprocess_profile": profile_option.key,
            "focus_regions_bed": str(focus_regions_bed) if focus_regions_bed is not None else None,
            "blacklist_regions_bed": str(blacklist_regions_bed) if blacklist_regions_bed is not None else None,
            "region_set_bed": str(region_set_bed) if region_set_bed is not None else None,
            "background_regions_bed": str(background_regions_bed) if background_regions_bed is not None else None,
            "scale_table": str(scale_table) if scale_table is not None else None,
            "min_length": min_length,
            "max_length": max_length,
            "emit_bin_counts": bool(emit_bin_counts),
            "bin_annotation_table": str(bin_annotation_table) if bin_annotation_table is not None else None,
            "min_mappability": min_mappability,
            "arm_annotation_table": str(arm_annotation_table) if arm_annotation_table is not None else None,
            "min_vaf": min_vaf,
            "min_qual": min_qual,
            "exclude_chip_genes": bool(exclude_chip_genes),
            "matched_normal_dir": str(matched_normal_dir) if matched_normal_dir is not None else None,
        },
        "notes": spec.notes,
        "step_details": {k: asdict(_STEP_SPECS[k]) for k in steps},
    }
    return plan


def _open_text(path: Path):
    if path.name.lower().endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="ignore")
    return path.open("r", encoding="utf-8", errors="ignore")


def _collect_input_files(input_path: Path, suffixes: Sequence[str]) -> list[Path]:
    suffixes_norm = tuple(str(s).lower() for s in suffixes)
    if input_path.is_file():
        return [input_path] if input_path.name.lower().endswith(suffixes_norm) else []
    if not input_path.is_dir():
        raise NotADirectoryError(f"Input path is neither a file nor a directory: {input_path}")
    return sorted(
        p
        for p in input_path.iterdir()
        if p.is_file() and not p.name.startswith("._") and not p.name.startswith(".") and p.name.lower().endswith(suffixes_norm)
    )


def _normalise_chrom(chrom: str) -> str:
    c = str(chrom).strip()
    if not c:
        return c
    if c.lower().startswith("chr"):
        return "chr" + c[3:]
    return f"chr{c}"


def _sample_id_from_path(path: Path) -> str:
    lowered = path.name.lower()
    for suffix in (
        ".bed.gz",
        ".narrowpeak.gz",
        ".broadpeak.gz",
        ".gappedpeak.gz",
        ".vcf.gz",
        ".maf.tsv.gz",
        ".maf.gz",
        ".tsv.gz",
        ".csv.gz",
        ".bed",
        ".narrowpeak",
        ".broadpeak",
        ".gappedpeak",
        ".vcf",
        ".maf.tsv",
        ".maf",
        ".csv",
        ".tsv",
        ".parquet",
        ".bam",
        ".cram",
    ):
        if lowered.endswith(suffix):
            return path.name[: -len(suffix)]
    return path.stem


def _default_preprocessing_output_dir(signal: str, input_path: Path, profile_name: str) -> Path:
    return (get_preprocessing_root(input_path, must_exist=False) / signal / profile_name).resolve()


def _load_focus_regions(path: Path) -> dict[str, list[tuple[int, int]]]:
    regions: dict[str, list[tuple[int, int]]] = {}
    with _open_text(path) as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("track") or s.startswith("browser"):
                continue
            parts = s.split("\t")
            if len(parts) < 3:
                continue
            chrom = _normalise_chrom(parts[0])
            try:
                start = int(float(parts[1]))
                end = int(float(parts[2]))
            except ValueError:
                continue
            if end <= start:
                continue
            regions.setdefault(chrom, []).append((start, end))
    for chrom, spans in regions.items():
        regions[chrom] = sorted(spans)
    return regions


def _row_overlaps_focus(chrom: str, start: int, end: int, regions: dict[str, list[tuple[int, int]]], focus_policy: str) -> list[tuple[int, int]]:
    spans = regions.get(chrom, [])
    if not spans:
        return []
    overlaps: list[tuple[int, int]] = []
    if focus_policy == "midpoint":
        mid = (start + end) // 2
        for rs, re in spans:
            if rs <= mid < re:
                overlaps.append((start, end))
                break
        return overlaps
    for rs, re in spans:
        ov_start = max(start, rs)
        ov_end = min(end, re)
        if ov_end <= ov_start:
            continue
        if focus_policy == "clip":
            overlaps.append((ov_start, ov_end))
        else:
            overlaps.append((start, end))
            break
    return overlaps


def _cancel_event_is_set(cancel_event: Any | None) -> bool:
    return bool(cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)())


def _iter_interval_chunks(
    path: Path,
    prefer_cols: Sequence[int] | None = None,
    *,
    chunksize: int = 10_000,
    cancel_event: Any | None = None,
) -> Iterable[pd.DataFrame]:
    usecols = None
    with _open_text(path) as f:
        reader = pd.read_csv(f, sep="\t", header=None, comment="#", chunksize=int(chunksize), dtype={0: str})
        for chunk in reader:
            if _cancel_event_is_set(cancel_event):
                raise PreprocessingCancelled(f"Preprocessing cancelled by user while reading {path.name}.")
            if len(chunk.columns) < 3:
                continue
            if prefer_cols is not None and len(chunk.columns) > max(prefer_cols):
                selected = chunk.iloc[:, list(prefer_cols[:3])].copy()
            else:
                selected = chunk.iloc[:, :3].copy()
            selected.columns = ["chrom", "start", "end"]
            selected["chrom"] = selected["chrom"].astype(str).map(_normalise_chrom)
            selected["start"] = pd.to_numeric(selected["start"], errors="coerce")
            selected["end"] = pd.to_numeric(selected["end"], errors="coerce")
            selected = selected.dropna(subset=["chrom", "start", "end"])
            if selected.empty:
                continue
            selected["start"] = selected["start"].astype(np.int64)
            selected["end"] = selected["end"].astype(np.int64)
            selected = selected[selected["end"] > selected["start"]]
            if not selected.empty:
                if _cancel_event_is_set(cancel_event):
                    raise PreprocessingCancelled(f"Preprocessing cancelled by user while preparing {path.name}.")
                yield selected


def _preprocess_interval_file(
    *,
    src: Path,
    dest: Path,
    keep_canonical_chromosomes: bool,
    min_length: int | None,
    max_length: int | None,
    focus_regions: dict[str, list[tuple[int, int]]] | None,
    blacklist_regions: dict[str, list[tuple[int, int]]] | None,
    focus_policy: str,
    cancel_event: Any | None = None,
) -> dict[str, Any]:
    def _cancelled() -> bool:
        return bool(cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)())

    stats = {
        "sample_id": _sample_id_from_path(src),
        "source_file": src.name,
        "rows_in": 0,
        "rows_written": 0,
        "rows_focus_selected": 0,
        "rows_blacklist_filtered": 0,
        "len_min": None,
        "len_max": None,
        "len_median": None,
    }
    lengths: list[int] = []
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.with_name(f"{dest.name}.partial")
    if tmp_dest.exists():
        tmp_dest.unlink()
    try:
        with gzip.open(tmp_dest, "wt", encoding="utf-8") as out_f:
            for chunk in _iter_interval_chunks(src, cancel_event=cancel_event):
                if _cancelled():
                    raise PreprocessingCancelled(f"Preprocessing cancelled by user while processing {src.name}.")
                stats["rows_in"] += int(len(chunk))
                if keep_canonical_chromosomes:
                    chunk = chunk[chunk["chrom"].isin(_CANONICAL_CHROMS)].copy()
                if chunk.empty:
                    continue
                chunk["length"] = chunk["end"] - chunk["start"]
                if min_length is not None:
                    chunk = chunk[chunk["length"] >= int(min_length)].copy()
                if max_length is not None:
                    chunk = chunk[chunk["length"] <= int(max_length)].copy()
                if chunk.empty:
                    continue
                if blacklist_regions:
                    keep_rows: list[bool] = []
                    filtered = 0
                    for row in chunk.itertuples(index=False):
                        if _cancelled():
                            raise PreprocessingCancelled(f"Preprocessing cancelled by user while filtering {src.name}.")
                        overlaps = _row_overlaps_focus(row.chrom, int(row.start), int(row.end), blacklist_regions, "overlap")
                        blocked = bool(overlaps)
                        if blocked:
                            filtered += 1
                        keep_rows.append(not blocked)
                    stats["rows_blacklist_filtered"] += int(filtered)
                    chunk = chunk.loc[keep_rows].copy()
                if chunk.empty:
                    continue
                if focus_regions:
                    written_rows: list[tuple[str, int, int]] = []
                    for row in chunk.itertuples(index=False):
                        if _cancelled():
                            raise PreprocessingCancelled(f"Preprocessing cancelled by user while selecting regions for {src.name}.")
                        overlaps = _row_overlaps_focus(row.chrom, int(row.start), int(row.end), focus_regions, focus_policy)
                        for out_start, out_end in overlaps:
                            written_rows.append((row.chrom, int(out_start), int(out_end)))
                    if not written_rows:
                        continue
                    stats["rows_focus_selected"] += len(written_rows)
                    out_df = pd.DataFrame(written_rows, columns=["chrom", "start", "end"])
                    out_df.to_csv(out_f, sep="\t", header=False, index=False)
                    lens = (out_df["end"] - out_df["start"]).astype(int).tolist()
                    lengths.extend(lens)
                    stats["rows_written"] += len(out_df)
                else:
                    out_df = chunk[["chrom", "start", "end"]]
                    out_df.to_csv(out_f, sep="\t", header=False, index=False)
                    lens = (chunk["length"]).astype(int).tolist()
                    lengths.extend(lens)
                    stats["rows_written"] += len(out_df)
        tmp_dest.replace(dest)
    except Exception:
        if tmp_dest.exists():
            tmp_dest.unlink()
        raise
    if lengths:
        arr = np.array(lengths, dtype=np.int64)
        stats["len_min"] = int(arr.min())
        stats["len_max"] = int(arr.max())
        stats["len_median"] = float(np.median(arr))
    return stats


def _bin_interval_bed_file(path: Path, *, bin_size: int, cancel_event: Any | None = None) -> pd.DataFrame:
    def _raise_if_cancelled() -> None:
        if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
            raise PreprocessingCancelled(f"Preprocessing cancelled by user while binning {path.name}.")

    records: list[pd.DataFrame] = []
    for chunk in _iter_interval_chunks(path, prefer_cols=(0, 1, 2), cancel_event=cancel_event):
        _raise_if_cancelled()
        mid = (chunk["start"] + chunk["end"]) // 2
        bins = (mid // int(bin_size)).astype(np.int64)
        records.append(pd.DataFrame({"chrom": chunk["chrom"], "bin": bins}))
    if not records:
        return pd.DataFrame(columns=["chrom", "start", "end", "count"])
    df = pd.concat(records, ignore_index=True)
    grouped = df.groupby(["chrom", "bin"]).size().reset_index(name="count")
    grouped["start"] = grouped["bin"] * int(bin_size)
    grouped["end"] = grouped["start"] + int(bin_size)
    return grouped[["chrom", "start", "end", "count"]].sort_values(["chrom", "start"])


def _read_table(path: Path) -> pd.DataFrame:
    lowered = path.name.lower()
    if lowered.endswith(".parquet") or lowered.endswith(".pq"):
        return pd.read_parquet(path)
    if lowered.endswith(".csv") or lowered.endswith(".csv.gz"):
        return pd.read_csv(path)
    compression = "gzip" if lowered.endswith(".gz") else None
    return pd.read_csv(path, sep="\t", compression=compression)


def _read_variant_table(path: Path, *, cancel_event: Any | None = None) -> pd.DataFrame:
    def _raise_if_cancelled() -> None:
        if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
            raise PreprocessingCancelled(f"Preprocessing cancelled by user while reading {path.name}.")

    lowered = path.name.lower()
    _raise_if_cancelled()
    if lowered.endswith(".parquet") or lowered.endswith(".pq") or lowered.endswith(".csv") or lowered.endswith(".csv.gz"):
        df = _read_table(path)
        _raise_if_cancelled()
        return df
    sep = "\t"
    compression = "gzip" if lowered.endswith(".gz") else None
    if lowered.endswith(".vcf") or lowered.endswith(".vcf.gz"):
        rows: list[dict[str, Any]] = []
        with _open_text(path) as f:
            for line in f:
                _raise_if_cancelled()
                if line.startswith("##"):
                    continue
                if line.startswith("#CHROM"):
                    continue
                s = line.strip()
                if not s:
                    continue
                parts = s.split("\t")
                if len(parts) < 8:
                    continue
                info_pairs: dict[str, str] = {}
                for token in parts[7].split(";"):
                    if "=" in token:
                        k, v = token.split("=", 1)
                        info_pairs[k] = v
                rows.append(
                    {
                        "sample_id": _sample_id_from_path(path),
                        "chrom": parts[0],
                        "pos": parts[1],
                        "ref": parts[3],
                        "alt": parts[4],
                        "qual": parts[5],
                        "filter": parts[6],
                        "gene": info_pairs.get("GENE") or info_pairs.get("SYMBOL") or info_pairs.get("GENE_NAME"),
                        "vaf": info_pairs.get("VAF") or info_pairs.get("AF"),
                    }
                )
        return pd.DataFrame(rows)
    df = pd.read_csv(path, sep=sep, compression=compression)
    _raise_if_cancelled()
    return df


def _pick_first_column(df: pd.DataFrame, candidates: Sequence[str]) -> str | None:
    name_map = {str(c).strip().lower(): str(c) for c in df.columns}
    for candidate in candidates:
        if candidate.lower() in name_map:
            return name_map[candidate.lower()]
    return None


def _normalise_variant_table(df: pd.DataFrame, fallback_sample_id: str) -> pd.DataFrame:
    out = df.copy()
    sample_col = _pick_first_column(out, ("sample_id", "tumor_sample_barcode", "sample", "case_id"))
    gene_col = _pick_first_column(out, ("gene", "hugo_symbol", "gene_symbol", "symbol"))
    chrom_col = _pick_first_column(out, ("chrom", "chromosome", "#chrom"))
    pos_col = _pick_first_column(out, ("pos", "start_position", "position"))
    qual_col = _pick_first_column(out, ("qual", "quality", "tumor_qual"))
    vaf_col = _pick_first_column(out, ("vaf", "af", "tumor_vaf", "tumor_af", "variant_allele_frequency"))

    if sample_col is None:
        out["sample_id"] = fallback_sample_id
        sample_col = "sample_id"
    if gene_col is None:
        out["gene"] = None
        gene_col = "gene"
    if chrom_col is None:
        out["chrom"] = None
        chrom_col = "chrom"
    if pos_col is None:
        out["pos"] = None
        pos_col = "pos"
    if qual_col is None:
        out["qual"] = None
        qual_col = "qual"
    if vaf_col is None:
        out["vaf"] = None
        vaf_col = "vaf"

    norm = pd.DataFrame(
        {
            "sample_id": out[sample_col].astype(str),
            "gene": out[gene_col].astype(str).replace({"nan": None}),
            "chrom": out[chrom_col].astype(str).replace({"nan": None}),
            "pos": pd.to_numeric(out[pos_col], errors="coerce"),
            "qual": pd.to_numeric(out[qual_col], errors="coerce"),
            "vaf": pd.to_numeric(out[vaf_col], errors="coerce"),
        }
    )
    if "ref" in out.columns:
        norm["ref"] = out["ref"].astype(str)
    elif "reference_allele" in out.columns:
        norm["ref"] = out["reference_allele"].astype(str)
    else:
        norm["ref"] = None
    if "alt" in out.columns:
        norm["alt"] = out["alt"].astype(str)
    elif "tumor_seq_allele2" in out.columns:
        norm["alt"] = out["tumor_seq_allele2"].astype(str)
    else:
        norm["alt"] = None
    return norm


def _variant_key_set(df: pd.DataFrame) -> set[tuple[str, int, str, str]]:
    keys: set[tuple[str, int, str, str]] = set()
    for row in df.dropna(subset=["chrom", "pos"]).itertuples(index=False):
        chrom = str(row.chrom)
        try:
            pos = int(row.pos)
        except Exception:
            continue
        ref = "" if row.ref is None else str(row.ref)
        alt = "" if row.alt is None else str(row.alt)
        keys.add((chrom, pos, ref, alt))
    return keys


def _collect_matched_normal_candidates(path_value: Path | None, input_format: str) -> list[Path]:
    if path_value is None:
        return []
    if path_value.is_file():
        return [path_value]
    suffix_map = {
        "vcf": (".vcf",),
        "vcf.gz": (".vcf.gz",),
        "maf": (".maf",),
        "maf.gz": (".maf.gz",),
        "maf.tsv": (".maf.tsv",),
        "maf.tsv.gz": (".maf.tsv.gz",),
        "csv": (".csv",),
        "tsv": (".tsv",),
        "tsv.gz": (".tsv.gz",),
        "parquet": (".parquet",),
    }
    suffixes = suffix_map.get(input_format, ())
    return _collect_input_files(path_value, suffixes) if suffixes else []


def _resolve_matched_normal_file(path_value: Path | None, *, sample_id: str, input_format: str) -> Path | None:
    candidates = _collect_matched_normal_candidates(path_value, input_format)
    if not candidates:
        return None
    sample_lower = sample_id.lower()
    exact = [p for p in candidates if _sample_id_from_path(p).lower() == sample_lower]
    if exact:
        return exact[0]
    contains = [p for p in candidates if sample_lower in _sample_id_from_path(p).lower()]
    if contains:
        return contains[0]
    if len(candidates) == 1:
        return candidates[0]
    return None


def _preprocess_variant_file(
    *,
    src: Path,
    dest: Path,
    input_format: str,
    min_vaf: float | None,
    min_qual: float | None,
    exclude_chip_genes: bool,
    chip_gene_set: set[str],
    matched_normal_input: Path | None,
    cancel_event: Any | None = None,
) -> dict[str, Any]:
    def _raise_if_cancelled() -> None:
        if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
            raise PreprocessingCancelled(f"Preprocessing cancelled by user while processing {src.name}.")

    _raise_if_cancelled()
    raw_df = _read_variant_table(src, cancel_event=cancel_event)
    sample_id = _sample_id_from_path(src)
    df = _normalise_variant_table(raw_df, fallback_sample_id=sample_id)
    _raise_if_cancelled()
    rows_in = int(len(df))
    if min_qual is not None:
        df = df[df["qual"].fillna(-np.inf) >= float(min_qual)]
    if min_vaf is not None:
        df = df[df["vaf"].fillna(-np.inf) >= float(min_vaf)]
    chip_filtered = 0
    if exclude_chip_genes:
        genes = df["gene"].fillna("").astype(str).str.upper()
        keep_mask = ~genes.isin(chip_gene_set)
        chip_filtered = int((~keep_mask).sum())
        df = df[keep_mask]
    matched_normal_filtered = 0
    matched_normal_file = _resolve_matched_normal_file(matched_normal_input, sample_id=sample_id, input_format=input_format)
    if matched_normal_file is not None:
        normal_df = _normalise_variant_table(_read_variant_table(matched_normal_file, cancel_event=cancel_event), fallback_sample_id=_sample_id_from_path(matched_normal_file))
        normal_keys = _variant_key_set(normal_df)
        _raise_if_cancelled()
        keep_mask = ~df.apply(
            lambda row: (
                str(row["chrom"]),
                int(row["pos"]) if pd.notna(row["pos"]) else -1,
                "" if row["ref"] is None else str(row["ref"]),
                "" if row["alt"] is None else str(row["alt"]),
            )
            in normal_keys,
            axis=1,
        )
        matched_normal_filtered = int((~keep_mask).sum())
        df = df.loc[keep_mask].copy()
    _raise_if_cancelled()
    write_csv(df, dest)
    summary = {
        "sample_id": sample_id,
        "source_file": src.name,
        "rows_in": rows_in,
        "rows_written": int(len(df)),
        "chip_filtered_rows": chip_filtered,
        "matched_normal_filtered_rows": matched_normal_filtered,
        "matched_normal_file": str(matched_normal_file) if matched_normal_file is not None else None,
        "median_vaf": None if df["vaf"].dropna().empty else float(df["vaf"].dropna().median()),
        "max_vaf": None if df["vaf"].dropna().empty else float(df["vaf"].dropna().max()),
        "qual_nonnull": int(df["qual"].notna().sum()),
    }
    return summary


def preprocess_blood_signal_dataset(
    *,
    signal: str,
    input_dir: str | Path,
    input_format: str,
    preprocess_profile: str | None = None,
    output_dir: str | Path | None = None,
    focus_regions_bed: str | Path | None = None,
    blacklist_regions_bed: str | Path | None = None,
    region_set_bed: str | Path | None = None,
    background_regions_bed: str | Path | None = None,
    scale_table: str | Path | None = None,
    focus_policy: str = "overlap",
    region_count_mode: str = "midpoint",
    keep_canonical_chromosomes: bool = True,
    min_length: int | None = None,
    max_length: int | None = None,
    min_vaf: float | None = None,
    min_qual: float | None = None,
    exclude_chip_genes: bool = False,
    matched_normal_dir: str | Path | None = None,
    fasta_path: str | Path | None = None,
    emit_bin_counts: bool = True,
    bin_size: int = 1_000_000,
    bin_annotation_table: str | Path | None = None,
    min_mappability: float | None = None,
    arm_annotation_table: str | Path | None = None,
    segmentation_threshold: float = 0.35,
    verbose: bool = True,
    plan_only: bool = False,
    progress_callback: Any | None = None,
    cancel_event: Any | None = None,
) -> dict[str, Any]:
    """Preprocess a blood-biopsy dataset into cleaner, assay-aware intermediate artifacts.

    Signal-specific behavior:
      - `cfchip_seq` / `cfmedip_seq` / `medip_seq`:
        clean intervals, optional blacklist/focus filtering, and optional region-panel
        aggregation; cfChIP can also compute signal-over-background, while cfMeDIP/MeDIP
        can consume a per-sample scale-factor table.
      - `lpwgs` / `ulpwgs`:
        clean intervals, emit fixed-width bin counts, and optionally apply lightweight
        GC/mappability-aware correction plus segmentation and arm-level burden summaries.
      - `ctdna_variant` / `variant`:
        normalize table fields, apply optional QUAL/VAF/CHIP filters, and optionally
        subtract overlapping matched-normal variants.
    """
    signal_key = str(signal).strip().lower()
    in_fmt = str(input_format).strip().lower()
    input_path = resolve_data_path(input_dir, path_kind="blood preprocessing input", must_exist=True)
    plan = plan_blood_preprocessing(
        signal=signal_key,
        input_format=in_fmt,
        preprocess_profile=preprocess_profile,
        focus_regions_bed=focus_regions_bed,
        blacklist_regions_bed=blacklist_regions_bed,
        region_set_bed=region_set_bed,
        background_regions_bed=background_regions_bed,
        scale_table=scale_table,
        min_length=min_length,
        max_length=max_length,
        emit_bin_counts=emit_bin_counts,
        bin_annotation_table=bin_annotation_table,
        min_mappability=min_mappability,
        arm_annotation_table=arm_annotation_table,
        min_vaf=min_vaf,
        min_qual=min_qual,
        exclude_chip_genes=exclude_chip_genes,
        matched_normal_dir=matched_normal_dir,
    )
    plan["parameter_hints"]["bin_size"] = int(bin_size)
    plan["parameter_hints"]["region_count_mode"] = str(region_count_mode)
    plan["parameter_hints"]["segmentation_threshold"] = float(segmentation_threshold)
    spec = _SPEC_MAP[signal_key]
    selected_profile = str(plan.get("preprocess_profile") or spec.default_profile)
    out_path = (
        resolve_data_path(output_dir, path_kind="blood preprocessing output directory", must_exist=False)
        if output_dir is not None
        else _default_preprocessing_output_dir(signal_key, input_path, selected_profile)
    )
    if plan_only:
        return {
            "planned_only": True,
            "input_path": str(input_path),
            "output_dir": str(out_path),
            "preprocess_profile": selected_profile,
            "plan": plan,
        }

    out_path.mkdir(parents=True, exist_ok=True)
    run_state_path = out_path / "preprocessing_run_state.json"
    resume_completed_samples: set[str] = set()
    if run_state_path.exists():
        try:
            previous_state = json.loads(run_state_path.read_text(encoding="utf-8"))
            if str(previous_state.get("status") or "").strip().lower() != "completed":
                resume_completed_samples = {
                    str(item)
                    for item in previous_state.get("samples_completed", [])
                    if str(item).strip()
                }
        except Exception:
            resume_completed_samples = set()

    def _cancelled() -> bool:
        return bool(cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)())

    def _emit(stage: str, **payload: Any) -> None:
        if progress_callback is not None:
            progress_callback({"stage": stage, **payload})

    focus_regions = (
        _load_focus_regions(resolve_data_path(focus_regions_bed, path_kind="focus regions BED", must_exist=True))
        if focus_regions_bed is not None
        else None
    )
    blacklist_regions = (
        _load_focus_regions(resolve_data_path(blacklist_regions_bed, path_kind="blacklist regions BED", must_exist=True))
        if blacklist_regions_bed is not None
        else None
    )
    resolved_region_set_bed = (
        resolve_data_path(region_set_bed, path_kind="region-set BED", must_exist=True)
        if region_set_bed is not None
        else None
    )
    resolved_background_regions_bed = (
        resolve_data_path(background_regions_bed, path_kind="background regions BED", must_exist=True)
        if background_regions_bed is not None
        else None
    )
    resolved_scale_table = (
        resolve_data_path(scale_table, path_kind="scale table", must_exist=True)
        if scale_table is not None
        else None
    )
    scale_factors = load_scale_factors(resolved_scale_table) if resolved_scale_table is not None else {}
    resolved_bin_annotation_table = (
        resolve_data_path(bin_annotation_table, path_kind="LPWGS bin annotation table", must_exist=True)
        if bin_annotation_table is not None
        else None
    )
    resolved_arm_annotation_table = (
        resolve_data_path(arm_annotation_table, path_kind="arm annotation table", must_exist=True)
        if arm_annotation_table is not None
        else None
    )
    resolved_matched_normal_dir = (
        resolve_data_path(matched_normal_dir, path_kind="matched normal input", must_exist=True)
        if matched_normal_dir is not None
        else None
    )

    records: list[dict[str, Any]] = []
    region_tables: list[pd.DataFrame] = []
    executed_format = in_fmt
    materialized_dir: Path | None = None

    def _write_run_state(status: str, *, current_file: str | None = None, extra: dict[str, Any] | None = None) -> None:
        completed_samples = sorted(
            {
                *resume_completed_samples,
                *[str(item.get("sample_id")) for item in records if item.get("sample_id")],
            }
        )
        payload: dict[str, Any] = {
            "status": status,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "signal": signal_key,
            "preprocess_profile": selected_profile,
            "input_path": str(input_path),
            "input_format": in_fmt,
            "executed_format": executed_format,
            "output_dir": str(out_path),
            "current_file": current_file,
            "samples_completed": completed_samples,
            "sample_count": len(records),
            "safe_to_resume": status != "completed",
            "resume_hint": "Run again normally to reuse completed sample-level outputs and continue from the next unfinished file.",
            "restart_hint": "Ask to restart from scratch or rerun preprocessing to ignore this checkpoint and create a fresh output directory.",
            "partial_files_policy": "Completed sample outputs are preserved. The current in-progress .partial file is removed on cancellation or failure.",
        }
        if extra:
            payload.update(extra)
        write_json(run_state_path, payload)

    def _raise_if_cancelled(current_file: str | None = None) -> None:
        if _cancelled():
            _write_run_state("cancelled", current_file=current_file)
            raise PreprocessingCancelled("Preprocessing cancelled by user. Completed sample outputs were preserved for resume.")

    _write_run_state("running")

    if in_fmt in _ALIGNMENT_INPUT_FORMATS:
        _raise_if_cancelled()
        materialized_dir = out_path / "_materialized_fragments"
        _materialize_alignment_fragments_to_bed_dir(
            input_path=input_path,
            input_format=in_fmt,
            output_dir=materialized_dir,
            fasta_path=fasta_path,
            verbose=verbose,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )
        input_path = materialized_dir
        executed_format = "bed.gz"
        _write_run_state("running")

    if executed_format in _INTERVAL_TEXT_INPUT_FORMATS:
        suffix_map = {
            "bed": (".bed",),
            "bed.gz": (".bed.gz",),
            "narrowpeak": (".narrowpeak",),
            "narrowpeak.gz": (".narrowpeak.gz",),
            "broadpeak": (".broadpeak",),
            "broadpeak.gz": (".broadpeak.gz",),
            "gappedpeak": (".gappedpeak",),
            "gappedpeak.gz": (".gappedpeak.gz",),
        }
        files = _collect_input_files(input_path, suffix_map[executed_format])
        if not files:
            raise ValueError(f"No '*.{executed_format}' files found for preprocessing in: {input_path}")
        processed_dir = out_path / "intervals"
        _write_run_state("running", extra={"files_total": len(files)})
        for file_index, src in enumerate(files, start=1):
            _raise_if_cancelled(src.name)
            sample_id = _sample_id_from_path(src)
            dest = processed_dir / f"{sample_id}.bed.gz"
            if sample_id in resume_completed_samples and dest.exists() and dest.stat().st_size > 0:
                if verbose:
                    print(f"[PREPROCESS] Resume: keeping existing interval cleanup for {src.name}")
                sample_summary = {
                    "sample_id": sample_id,
                    "source_file": src.name,
                    "status": "skipped_existing",
                    "output_file": str(dest),
                }
                records.append(sample_summary)
                _emit("preprocess_sample_skipped", sample_id=sample_id, file_index=file_index, files_total=len(files), output_file=str(dest))
                _write_run_state("running", current_file=src.name, extra={"files_total": len(files), "file_index": file_index})
                continue
            if verbose:
                print(f"[PREPROCESS] Interval cleanup: {src.name} -> {dest.name}")
            _emit("preprocess_sample_started", sample_id=sample_id, file_index=file_index, files_total=len(files), source_file=str(src), output_file=str(dest))
            try:
                sample_summary = _preprocess_interval_file(
                    src=src,
                    dest=dest,
                    keep_canonical_chromosomes=keep_canonical_chromosomes,
                    min_length=min_length,
                    max_length=max_length,
                    focus_regions=focus_regions,
                    blacklist_regions=blacklist_regions,
                    focus_policy=focus_policy,
                    cancel_event=cancel_event,
                )
            except PreprocessingCancelled:
                _write_run_state("cancelled", current_file=src.name, extra={"files_total": len(files), "file_index": file_index})
                raise
            sample_summary["status"] = "completed"
            sample_summary["output_file"] = str(dest)
            if signal_key in {"cfchip_seq", "cfmedip_seq", "medip_seq"} and resolved_region_set_bed is not None:
                _raise_if_cancelled(src.name)
                region_payload = summarise_region_signal_from_interval_file(
                    interval_path=dest,
                    region_set_bed=resolved_region_set_bed,
                    background_regions_bed=resolved_background_regions_bed if signal_key == "cfchip_seq" else None,
                    count_mode=region_count_mode,
                    scale_factor=scale_factors.get(sample_id),
                    cancel_event=cancel_event,
                )
                region_dir = out_path / "regions" / "per_sample"
                region_dir.mkdir(parents=True, exist_ok=True)
                region_table = region_payload["region_table"].copy()
                region_table.insert(0, "sample_id", sample_id)
                region_csv = region_dir / f"{sample_id}_region_signal.csv"
                write_csv(region_table, region_csv)
                region_tables.append(region_table)
                sample_summary["region_signal_csv"] = str(region_csv)
                sample_summary.update(
                    {
                        "n_regions": int(region_payload["summary"]["n_regions"]),
                        "total_region_counts": int(region_payload["summary"]["total_region_counts"]),
                        "background_reference_count": region_payload["summary"].get("background_reference_count"),
                        "scale_factor": region_payload["summary"].get("scale_factor"),
                    }
                )
            if signal_key in {"lpwgs", "ulpwgs"} and emit_bin_counts:
                _raise_if_cancelled(src.name)
                bin_dir = out_path / "bins"
                bin_dir.mkdir(parents=True, exist_ok=True)
                bin_df = _bin_interval_bed_file(dest, bin_size=bin_size, cancel_event=cancel_event)
                bin_csv = bin_dir / f"{sample_id}_bin_counts.csv"
                write_csv(bin_df, bin_csv)
                sample_summary["bin_counts_csv"] = str(bin_csv)
                sample_summary["bin_size"] = int(bin_size)
                sample_summary["n_bins"] = int(len(bin_df))
                lpwgs_payload = correct_and_segment_lpwgs_bins(
                    bin_df,
                    bin_annotation_table=resolved_bin_annotation_table,
                    arm_annotation_table=resolved_arm_annotation_table,
                    min_mappability=min_mappability,
                    segmentation_threshold=segmentation_threshold,
                )
                corrected_dir = out_path / "corrected_bins"
                corrected_dir.mkdir(parents=True, exist_ok=True)
                corrected_csv = corrected_dir / f"{sample_id}_corrected_bins.csv"
                write_csv(lpwgs_payload["corrected_bins"], corrected_csv)
                sample_summary["corrected_bins_csv"] = str(corrected_csv)
                sample_summary.update(lpwgs_payload["summary"])
                segments = lpwgs_payload["segments"]
                if not segments.empty:
                    segment_dir = out_path / "segments"
                    segment_dir.mkdir(parents=True, exist_ok=True)
                    segment_csv = segment_dir / f"{sample_id}_segments.csv"
                    write_csv(segments, segment_csv)
                    sample_summary["segments_csv"] = str(segment_csv)
                arm_burden = lpwgs_payload["arm_burden"]
                if not arm_burden.empty:
                    arm_dir = out_path / "arm_burden"
                    arm_dir.mkdir(parents=True, exist_ok=True)
                    arm_csv = arm_dir / f"{sample_id}_arm_burden.csv"
                    write_csv(arm_burden, arm_csv)
                    sample_summary["arm_burden_csv"] = str(arm_csv)
            records.append(sample_summary)
            _emit("preprocess_sample_completed", sample_id=sample_id, file_index=file_index, files_total=len(files), output_file=str(dest))
            _write_run_state("running", current_file=src.name, extra={"files_total": len(files), "file_index": file_index})
            _raise_if_cancelled(src.name)
        _raise_if_cancelled()
        if region_tables:
            region_root = out_path / "regions"
            region_root.mkdir(parents=True, exist_ok=True)
            region_long = pd.concat(region_tables, ignore_index=True)
            long_csv = region_root / "region_signal_long.csv"
            write_csv(region_long, long_csv)
            summary_value_col = next(
                (
                    col
                    for col in ("signal_over_background", "scaled_rpm", "scaled_count", "rpm", "count")
                    if col in region_long.columns
                ),
                "count",
            )
            region_matrix = (
                region_long.pivot_table(index="sample_id", columns="region_id", values=summary_value_col, fill_value=0.0)
                .reset_index()
            )
            matrix_csv = region_root / "region_signal_matrix.csv"
            write_csv(region_matrix, matrix_csv)
    elif signal_key in {"ctdna_variant", "variant"} and executed_format in _VARIANT_INPUT_FORMATS:
        suffix_map = {
            "vcf": (".vcf",),
            "vcf.gz": (".vcf.gz",),
            "maf": (".maf",),
            "maf.gz": (".maf.gz",),
            "maf.tsv": (".maf.tsv",),
            "maf.tsv.gz": (".maf.tsv.gz",),
            "csv": (".csv",),
            "tsv": (".tsv",),
            "tsv.gz": (".tsv.gz",),
            "parquet": (".parquet",),
        }
        files = _collect_input_files(input_path, suffix_map[executed_format])
        if not files:
            raise ValueError(f"No variant files for format '{executed_format}' found in: {input_path}")
        processed_dir = out_path / "variants"
        chip_gene_set = set(_CHIP_GENE_SET)
        _write_run_state("running", extra={"files_total": len(files)})
        for file_index, src in enumerate(files, start=1):
            _raise_if_cancelled(src.name)
            sample_id = _sample_id_from_path(src)
            dest = processed_dir / f"{sample_id}_preprocessed.csv"
            if sample_id in resume_completed_samples and dest.exists() and dest.stat().st_size > 0:
                records.append({"sample_id": sample_id, "source_file": src.name, "status": "skipped_existing", "output_file": str(dest)})
                _emit("preprocess_sample_skipped", sample_id=sample_id, file_index=file_index, files_total=len(files), output_file=str(dest))
                _write_run_state("running", current_file=src.name, extra={"files_total": len(files), "file_index": file_index})
                continue
            if verbose:
                print(f"[PREPROCESS] Variant table QC: {src.name} -> {dest.name}")
            _emit("preprocess_sample_started", sample_id=sample_id, file_index=file_index, files_total=len(files), source_file=str(src), output_file=str(dest))
            sample_summary = _preprocess_variant_file(
                src=src,
                dest=dest,
                input_format=executed_format,
                min_vaf=min_vaf,
                min_qual=min_qual,
                exclude_chip_genes=exclude_chip_genes,
                chip_gene_set=chip_gene_set,
                matched_normal_input=resolved_matched_normal_dir,
                cancel_event=cancel_event,
            )
            sample_summary["status"] = "completed"
            sample_summary["output_file"] = str(dest)
            records.append(sample_summary)
            _emit("preprocess_sample_completed", sample_id=sample_id, file_index=file_index, files_total=len(files), output_file=str(dest))
            _write_run_state("running", current_file=src.name, extra={"files_total": len(files), "file_index": file_index})
            _raise_if_cancelled(src.name)
    else:
        raise NotImplementedError(
            f"Executable preprocessing is not yet implemented for signal='{signal_key}' and input_format='{input_format}'. "
            "The planning layer is ready, but this modality still needs a heavier assay-specific implementation."
        )

    summary = {
        "signal": signal_key,
        "preprocess_profile": selected_profile,
        "input_path": str(resolve_data_path(input_dir, path_kind="blood preprocessing input", must_exist=True)),
        "input_format": in_fmt,
        "executed_format": executed_format,
        "output_dir": str(out_path),
        "materialized_alignment_dir": str(materialized_dir) if materialized_dir is not None else None,
        "samples_processed": len(records),
        "plan": plan,
    }
    if region_tables:
        summary["region_signal_long_csv"] = str(out_path / "regions" / "region_signal_long.csv")
        summary["region_signal_matrix_csv"] = str(out_path / "regions" / "region_signal_matrix.csv")
    if records:
        summary_df = pd.DataFrame(records)
        write_csv(summary_df, out_path / "preprocessing_summary.csv")
        summary["summary_csv"] = str(out_path / "preprocessing_summary.csv")
        status_counts = {
            "rows_in_total": int(summary_df["rows_in"].fillna(0).sum()) if "rows_in" in summary_df.columns else None,
            "rows_written_total": int(summary_df["rows_written"].fillna(0).sum()) if "rows_written" in summary_df.columns else None,
        }
        summary["totals"] = status_counts
    write_json(out_path / "preprocessing_summary.json", summary)
    summary["summary_json"] = str(out_path / "preprocessing_summary.json")
    _write_run_state("completed", extra={"summary_json": summary["summary_json"], "summary_csv": summary.get("summary_csv")})
    return summary

#!/usr/bin/env python
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from liquidbiopsy_agent.preprocessing import (
    list_supported_blood_preprocessing_profiles,
    list_supported_blood_preprocessing_specs,
    preprocess_blood_signal_dataset,
)

_SUPPORTED_SIGNALS = ("lpwgs", "ulpwgs")


def _build_parser() -> argparse.ArgumentParser:
    spec_map = {k: v for k, v in list_supported_blood_preprocessing_specs().items() if k in _SUPPORTED_SIGNALS}
    profile_map = {k: v for k, v in list_supported_blood_preprocessing_profiles().items() if k in _SUPPORTED_SIGNALS}
    profile_help = [
        (
            f"{signal}: default={spec.default_profile}; inputs={', '.join(spec.supported_input_formats)}\n"
            f"    {spec.notes}\n"
            f"    profiles: {', '.join(option['key'] for option in profile_map.get(signal, []))}"
        )
        for signal, spec in spec_map.items()
    ]
    parser = argparse.ArgumentParser(
        description=(
            "Preprocess LPWGS / ULPWGS blood-biopsy signals before encoding or CNV analysis. "
            "Executable coverage now includes fragment cleanup, fixed-bin export, lightweight GC/mappability-aware correction, "
            "segmentation, and optional arm-level burden summaries."
        ),
        epilog="Profiles by signal:\n  " + "\n  ".join(profile_help),
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument("--signal", required=True, choices=list(_SUPPORTED_SIGNALS))
    parser.add_argument("--input_format", required=True, help="bed / bed.gz / bam / cram")
    parser.add_argument("--input_dir", required=True, help="Input file or directory under data root.")
    parser.add_argument("--preprocess_profile", default=None, help="Optional named preprocessing profile for this signal family.")
    parser.add_argument("--output_dir", default=None, help="Optional explicit output directory.")
    parser.add_argument("--min_length", default=None, type=int, help="Optional in-silico size-selection lower bound.")
    parser.add_argument("--max_length", default=None, type=int, help="Optional in-silico size-selection upper bound.")
    parser.add_argument("--blacklist_regions_bed", default=None, help="Optional BED file of blacklist / problematic intervals to exclude before binning.")
    parser.add_argument("--bin_size", default=1_000_000, type=int, help="Bin size for emitted LPWGS bin-count tables.")
    parser.add_argument("--no_bin_counts", action="store_true", help="Disable bin-level count export from cleaned intervals.")
    parser.add_argument("--bin_annotation_table", default=None, help="Optional table with chrom/start/end and GC / mappability annotations.")
    parser.add_argument("--min_mappability", default=None, type=float, help="Optional lower mappability cutoff for annotated bins.")
    parser.add_argument("--arm_annotation_table", default=None, help="Optional chrom-arm annotation table for arm-level burden summaries.")
    parser.add_argument("--segmentation_threshold", default=0.35, type=float, help="Breakpoint threshold on smoothed log2-ratio between adjacent bins.")
    parser.add_argument("--fasta_path", default=None, help="Reference FASTA required for CRAM.")
    parser.add_argument("--keep_noncanonical_chromosomes", action="store_true")
    parser.add_argument("--plan_only", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    return parser


def main() -> None:
    args = _build_parser().parse_args()
    summary = preprocess_blood_signal_dataset(
        signal=args.signal,
        input_dir=args.input_dir,
        input_format=args.input_format,
        preprocess_profile=args.preprocess_profile,
        output_dir=args.output_dir,
        blacklist_regions_bed=args.blacklist_regions_bed,
        keep_canonical_chromosomes=not args.keep_noncanonical_chromosomes,
        min_length=args.min_length,
        max_length=args.max_length,
        fasta_path=args.fasta_path,
        emit_bin_counts=not args.no_bin_counts,
        bin_size=args.bin_size,
        bin_annotation_table=args.bin_annotation_table,
        min_mappability=args.min_mappability,
        arm_annotation_table=args.arm_annotation_table,
        segmentation_threshold=args.segmentation_threshold,
        verbose=not args.quiet,
        plan_only=args.plan_only,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

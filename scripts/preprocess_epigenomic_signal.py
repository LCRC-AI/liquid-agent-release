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

_SUPPORTED_SIGNALS = ("cfchip_seq", "cfmedip_seq", "medip_seq")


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
            "Preprocess epigenomic blood-biopsy signals before encoding. "
            "Executable coverage now includes interval cleanup, optional focus/blacklist filtering, "
            "region-panel aggregation, cfChIP background normalization, and optional scale-factor normalization for enrichment assays."
        ),
        epilog="Profiles by signal:\n  " + "\n  ".join(profile_help),
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument("--signal", required=True, choices=list(_SUPPORTED_SIGNALS))
    parser.add_argument("--input_format", required=True, help="bed / bed.gz / narrowpeak(.gz) / broadpeak(.gz) / gappedpeak(.gz) / bam / cram")
    parser.add_argument("--input_dir", required=True, help="Input file or directory under data root.")
    parser.add_argument("--preprocess_profile", default=None, help="Optional named preprocessing profile for this signal family.")
    parser.add_argument("--output_dir", default=None, help="Optional explicit output directory.")
    parser.add_argument("--focus_regions_bed", default=None, help="Optional BED file of priority regions.")
    parser.add_argument("--blacklist_regions_bed", default=None, help="Optional BED file of blacklist / problematic regions to exclude.")
    parser.add_argument("--region_set_bed", default=None, help="Optional BED panel for region-level signal aggregation.")
    parser.add_argument("--background_regions_bed", default=None, help="Optional background BED for cfChIP signal-over-background summaries.")
    parser.add_argument("--scale_table", default=None, help="Optional table with sample_id + scale_factor for spike-in/control normalization.")
    parser.add_argument("--focus_policy", default="overlap", choices=("overlap", "midpoint", "clip"))
    parser.add_argument("--region_count_mode", default="midpoint", choices=("midpoint", "overlap"))
    parser.add_argument("--min_length", default=None, type=int)
    parser.add_argument("--max_length", default=None, type=int)
    parser.add_argument("--fasta_path", default=None, help="Reference FASTA required for CRAM.")
    parser.add_argument("--keep_noncanonical_chromosomes", action="store_true")
    parser.add_argument("--plan_only", action="store_true", help="Only print the recommended preprocessing plan.")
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
        focus_regions_bed=args.focus_regions_bed,
        blacklist_regions_bed=args.blacklist_regions_bed,
        region_set_bed=args.region_set_bed,
        background_regions_bed=args.background_regions_bed,
        scale_table=args.scale_table,
        focus_policy=args.focus_policy,
        region_count_mode=args.region_count_mode,
        keep_canonical_chromosomes=not args.keep_noncanonical_chromosomes,
        min_length=args.min_length,
        max_length=args.max_length,
        fasta_path=args.fasta_path,
        verbose=not args.quiet,
        plan_only=args.plan_only,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

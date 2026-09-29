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

_SUPPORTED_SIGNALS = ("ctdna_variant", "variant")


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
            "Preprocess ctDNA variant inputs before encoding or downstream interpretation. "
            "Executable coverage now includes table normalization, optional QUAL/VAF/CHIP filtering, "
            "and matched-normal / PBMC overlap filtering when companion variant tables are available."
        ),
        epilog="Profiles by signal:\n  " + "\n  ".join(profile_help),
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument("--signal", default="ctdna_variant", choices=list(_SUPPORTED_SIGNALS))
    parser.add_argument("--input_format", required=True, help="vcf / vcf.gz / maf / maf.gz / maf.tsv / maf.tsv.gz / csv / tsv / tsv.gz / parquet")
    parser.add_argument("--input_dir", required=True, help="Input file or directory under data root.")
    parser.add_argument("--preprocess_profile", default=None, help="Optional named preprocessing profile for this signal family.")
    parser.add_argument("--output_dir", default=None, help="Optional explicit output directory.")
    parser.add_argument("--min_vaf", default=None, type=float, help="Optional minimum VAF / AF threshold.")
    parser.add_argument("--min_qual", default=None, type=float, help="Optional minimum QUAL threshold.")
    parser.add_argument("--exclude_chip_genes", action="store_true", help="Exclude a conservative built-in CHIP gene list.")
    parser.add_argument("--matched_normal_dir", default=None, help="Optional matched-normal variant file or directory for overlap filtering.")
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
        min_vaf=args.min_vaf,
        min_qual=args.min_qual,
        exclude_chip_genes=args.exclude_chip_genes,
        matched_normal_dir=args.matched_normal_dir,
        verbose=not args.quiet,
        plan_only=args.plan_only,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

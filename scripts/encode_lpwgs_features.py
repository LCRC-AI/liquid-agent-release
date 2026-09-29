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

from liquidbiopsy_agent.multimodal.blood_signal_encoding import (
    encode_blood_signal_dataset,
    list_supported_blood_signal_specs,
)

_SUPPORTED_SIGNALS = ("lpwgs", "ulpwgs")


def _build_parser() -> argparse.ArgumentParser:
    spec_map = {k: v for k, v in list_supported_blood_signal_specs().items() if k in _SUPPORTED_SIGNALS}
    encoder_help_lines = [
        f"{signal}: default={spec.default_encoder}; options={', '.join(spec.encoder_options)}\n    {spec.notes}"
        for signal, spec in spec_map.items()
    ]
    parser = argparse.ArgumentParser(
        description=(
            "Encode LPWGS / ULPWGS blood-biopsy signals. "
            "Supports BED, BAM/CRAM, CNV parquet, and coverage-track inputs."
        ),
        epilog="Encoder options by signal:\n  " + "\n  ".join(encoder_help_lines),
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument("--signal", required=True, choices=list(_SUPPORTED_SIGNALS), help="LPWGS signal type.")
    parser.add_argument(
        "--input_format",
        required=True,
        type=str,
        help="Input format: bed / bed.gz / bam / cram / cnv_parquet / bedgraph(.gz) / wig(.gz) / bigwig / bw.",
    )
    parser.add_argument(
        "--input_dir",
        required=True,
        type=str,
        help="Input directory, or for some formats a single input file, under data root.",
    )
    parser.add_argument("--output_dir", default=None, type=str, help="Optional explicit output directory.")
    parser.add_argument(
        "--encoder",
        default=None,
        type=str,
        help="Encoder key. Examples: lpwgs_cnv_profile / coverage_profile / ntv2 / hyenadna.",
    )
    parser.add_argument(
        "--fasta_path",
        default=None,
        type=str,
        help="Reference FASTA path. Required for CRAM inputs and sequence foundation encoding.",
    )
    parser.add_argument("--model_name", default=None, type=str, help="Optional explicit model path/name.")
    parser.add_argument("--model_root", default="models", type=str, help="Model root under data root.")
    parser.add_argument(
        "--feature_enhancer_dir",
        default=None,
        type=str,
        help="Optional pathology-enhanced blood adapter directory under models/.",
    )
    parser.add_argument("--peak_mode", default="mask_from_raw", type=str, help="Peak mode for exploratory sequence encoding.")
    parser.add_argument("--window_size", default=None, type=int, help="Interval sequence window size.")
    parser.add_argument("--max_intervals_per_file", default=None, type=int, help="Max sampled intervals per file.")
    parser.add_argument("--batch_size", default=None, type=int, help="Batch size for model inference.")
    parser.add_argument("--bin_size", default=1_000_000, type=int, help="Bin size for LPWGS bed -> CNV bins.")
    parser.add_argument(
        "--target_bins",
        default=256,
        type=int,
        help="Target contour bins for LPWGS profile or coverage_profile vectors.",
    )
    parser.add_argument("--seed", default=42, type=int, help="Random seed for interval sampling.")
    parser.add_argument("--device", default="auto", type=str, help="Torch device (auto/cpu/cuda/mps).")
    parser.add_argument(
        "--allow_model_download",
        action="store_true",
        help="Allow model download if local model files are missing.",
    )
    parser.add_argument("--quiet", action="store_true", help="Disable progress logs.")
    return parser


def main() -> None:
    args = _build_parser().parse_args()
    summary = encode_blood_signal_dataset(
        signal=args.signal,
        input_dir=args.input_dir,
        input_format=args.input_format,
        output_dir=args.output_dir,
        encoder=args.encoder,
        fasta_path=args.fasta_path,
        model_name=args.model_name,
        model_root=args.model_root,
        peak_mode=args.peak_mode,
        window_size=args.window_size,
        max_intervals_per_file=args.max_intervals_per_file,
        batch_size=args.batch_size,
        bin_size=args.bin_size,
        target_bins=args.target_bins,
        seed=args.seed,
        local_files_only=not args.allow_model_download,
        trust_remote_code=True,
        device=args.device,
        verbose=not args.quiet,
        feature_enhancer_dir=args.feature_enhancer_dir,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

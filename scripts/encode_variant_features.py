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

_SUPPORTED_SIGNALS = ("ctdna_variant", "variant")


def _build_parser() -> argparse.ArgumentParser:
    spec_map = {k: v for k, v in list_supported_blood_signal_specs().items() if k in _SUPPORTED_SIGNALS}
    encoder_help_lines = [
        f"{signal}: default={spec.default_encoder}; options={', '.join(spec.encoder_options)}\n    {spec.notes}"
        for signal, spec in spec_map.items()
    ]
    parser = argparse.ArgumentParser(
        description=(
            "Encode ctDNA variant signals from VCF / MAF tables. "
            "Supports baseline signature encoding and annotated effect-profile encoding."
        ),
        epilog="Encoder options by signal:\n  " + "\n  ".join(encoder_help_lines),
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument("--signal", default="ctdna_variant", choices=list(_SUPPORTED_SIGNALS), help="Variant signal type.")
    parser.add_argument(
        "--input_format",
        required=True,
        type=str,
        help="Input format: vcf / vcf.gz / maf / maf.gz / maf.tsv / maf.tsv.gz.",
    )
    parser.add_argument(
        "--input_dir",
        required=True,
        type=str,
        help="Input directory, or a single variant file, under data root.",
    )
    parser.add_argument("--output_dir", default=None, type=str, help="Optional explicit output directory.")
    parser.add_argument(
        "--encoder",
        default=None,
        type=str,
        help="Encoder key. Examples: vcf_signature / variant_effect_profile.",
    )
    parser.add_argument(
        "--feature_enhancer_dir",
        default=None,
        type=str,
        help="Optional pathology-enhanced blood adapter directory under models/.",
    )
    parser.add_argument("--device", default="auto", type=str, help="Torch device (auto/cpu/cuda/mps).")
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
        device=args.device,
        verbose=not args.quiet,
        feature_enhancer_dir=args.feature_enhancer_dir,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

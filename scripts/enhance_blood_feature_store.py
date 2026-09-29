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

from liquidbiopsy_agent.multimodal.blood_feature_enhancer import (
    apply_pathology_enhanced_encoder_to_feature_store,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Apply a pathology-enhanced blood adapter to an existing blood/cfDNA "
            "feature-store directory. The adapter must match the original base encoder."
        )
    )
    parser.add_argument(
        "--input_features_dir",
        required=True,
        type=str,
        help="Existing blood or cfDNA feature-store directory under data root.",
    )
    parser.add_argument(
        "--enhancer_dir",
        required=True,
        type=str,
        help="Pathology-enhanced blood adapter directory under models/ or an absolute path.",
    )
    parser.add_argument(
        "--output_dir",
        default=None,
        type=str,
        help="Optional output feature-store directory. Default appends __enhanced-<name>.",
    )
    parser.add_argument("--device", default="cpu", type=str, help="Torch device for adapter inference.")
    parser.add_argument("--quiet", action="store_true", help="Disable resume/progress logs.")
    return parser


def main() -> None:
    args = _build_parser().parse_args()
    summary = apply_pathology_enhanced_encoder_to_feature_store(
        input_features_dir=args.input_features_dir,
        enhancer_dir=args.enhancer_dir,
        output_dir=args.output_dir,
        device=args.device,
        verbose=not args.quiet,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

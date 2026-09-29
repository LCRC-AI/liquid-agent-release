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

from liquidbiopsy_agent.analysis import run_cfdna_browser_track_comparison


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Second-pass comparison for generated cfDNA browser-track raw-signal summaries."
    )
    parser.add_argument("--track_summary_csv", required=True, type=str)
    parser.add_argument("--chromosome_summary_csv", required=True, type=str)
    parser.add_argument("--representative_density_csv", default=None, type=str)
    parser.add_argument("--output_dir", required=True, type=str)
    parser.add_argument("--focus", default=None, type=str)
    parser.add_argument("--focus_key", default=None, type=str)
    return parser


def main() -> None:
    args = _build_parser().parse_args()
    summary = run_cfdna_browser_track_comparison(
        track_summary_csv=args.track_summary_csv,
        chromosome_summary_csv=args.chromosome_summary_csv,
        representative_density_csv=args.representative_density_csv,
        output_dir=args.output_dir,
        focus=args.focus,
        focus_key=args.focus_key,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

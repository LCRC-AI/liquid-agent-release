#!/usr/bin/env python
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from liquidbiopsy_agent.methods import write_method_advice_report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Write a liquid-biopsy method/tool advice report for a dataset or natural-language method question."
    )
    parser.add_argument("--input", default=None, help="Optional dataset, file, or directory to scan before advice")
    parser.add_argument("--query", default="", help="Natural-language method question or focus terms")
    parser.add_argument("--output_dir", required=True, help="Directory for liquid_biopsy_method_advice.json/.md")
    parser.add_argument("--limit", type=int, default=16, help="Maximum number of matched methods to include")
    return parser.parse_args()


def _scan_profile(input_path: str | None) -> Any | None:
    if not input_path:
        return None
    try:
        from liquidbiopsy_agent.agent.assistant import scan_project_profile

        return scan_project_profile(input_path)
    except Exception:
        return None


def main() -> None:
    args = parse_args()
    profile = _scan_profile(args.input)
    summary = write_method_advice_report(
        output_dir=Path(args.output_dir),
        query=args.query,
        input_path=args.input,
        profile=profile,
        limit=args.limit,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

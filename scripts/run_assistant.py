#!/usr/bin/env python
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from liquidbiopsy_agent.agent.assistant import run_liquidbiopsy_assistant


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Interactive LiquidBiopsy assistant. "
            "Profiles the selected dataset, plans suitable tasks, and can execute the recommended workflow."
        )
    )
    parser.add_argument("--input", default=None, type=str, help="Dataset path, file, or directory under the data root.")
    parser.add_argument("--goal", default="", type=str, help="Optional high-level goal in natural language.")
    parser.add_argument("--fasta-path", default=None, type=str, help="Optional reference FASTA path.")
    parser.add_argument("--execute", action="store_true", help="Execute the recommended task immediately.")
    parser.add_argument("--print-only", action="store_true", help="Only print the profile and plan.")
    parser.add_argument("--llm-provider", default=None, type=str, help="Optional LLM provider override.")
    parser.add_argument("--llm-model", default=None, type=str, help="Optional LLM model override.")
    parser.add_argument("--llm-base-url", default=None, type=str, help="Optional OpenAI-compatible base URL override.")
    parser.add_argument("--llm-model-path", default=None, type=str, help="Optional local GGUF model path.")
    parser.add_argument(
        "--prompt-llm-api-key",
        action="store_true",
        help="Prompt securely for the LLM API key if the selected provider needs one.",
    )
    return parser


def main() -> None:
    args = _build_parser().parse_args()
    raise SystemExit(
        run_liquidbiopsy_assistant(
            input_path=args.input,
            goal=args.goal,
            execute=args.execute,
            print_only=args.print_only,
            fasta_path=args.fasta_path,
            llm_provider=args.llm_provider,
            llm_model=args.llm_model,
            llm_base_url=args.llm_base_url,
            llm_model_path=args.llm_model_path,
            prompt_llm_api_key=args.prompt_llm_api_key,
        )
    )


if __name__ == "__main__":
    main()

#!/usr/bin/env python
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from liquidbiopsy_agent.agent.blood_encoding_agent import run_blood_encoding_agent


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Interactive blood-biopsy encoding agent. "
            "Detects supported file types, recommends an encoder, accepts natural-language preferences, "
            "and can execute the selected plan."
        )
    )
    parser.add_argument("--input", default=None, type=str, help="Input file or directory under the data root.")
    parser.add_argument(
        "--preference",
        default="",
        type=str,
        help="Optional natural-language preference, e.g. 'use the fastest local model and do not download anything'.",
    )
    parser.add_argument(
        "--fasta-path",
        default=None,
        type=str,
        help="Optional reference FASTA path; useful for CRAM or sequence foundation execution.",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Execute immediately after planning instead of asking for a final confirmation.",
    )
    parser.add_argument(
        "--print-only",
        action="store_true",
        help="Only print the detected plan and suggested command, then stop.",
    )
    parser.add_argument("--llm-provider", default=None, type=str, help="Optional LLM provider override.")
    parser.add_argument("--llm-model", default=None, type=str, help="Optional LLM model override.")
    parser.add_argument(
        "--llm-base-url",
        default=None,
        type=str,
        help="Optional OpenAI-compatible base URL override.",
    )
    parser.add_argument(
        "--llm-model-path",
        default=None,
        type=str,
        help="Optional local GGUF model path for local_llama_cpp.",
    )
    parser.add_argument(
        "--prompt-llm-api-key",
        action="store_true",
        help="Prompt securely for the LLM API key if the selected online provider needs one.",
    )
    return parser


def main() -> None:
    args = _build_parser().parse_args()
    raise SystemExit(
        run_blood_encoding_agent(
            input_path=args.input,
            preference=args.preference,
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

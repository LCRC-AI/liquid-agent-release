from __future__ import annotations

import argparse

from liquidbiopsy_agent.shell import run_liquid_agent_shell


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Launch the liquid-agent interactive shell")
    parser.add_argument("--input", default=None, help="Optional active dataset path for the shell session")
    parser.add_argument(
        "--mode",
        default="assistant",
        choices=("assistant", "blood", "chat"),
        help="Default plain-text dispatch mode inside the shell",
    )
    parser.add_argument("--fasta-path", default=None, help="Optional default reference FASTA path")
    parser.add_argument("--llm-provider", default=None, help="Optional LLM provider override")
    parser.add_argument("--llm-model", default=None, help="Optional LLM model override")
    parser.add_argument("--llm-base-url", default=None, help="Optional OpenAI-compatible base URL override")
    parser.add_argument("--llm-model-path", default=None, help="Optional local GGUF model path for local_llama_cpp")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    raise SystemExit(
        run_liquid_agent_shell(
            input_path=args.input,
            mode=args.mode,
            fasta_path=args.fasta_path,
            llm_provider=args.llm_provider,
            llm_model=args.llm_model,
            llm_base_url=args.llm_base_url,
            llm_model_path=args.llm_model_path,
        )
    )

#!/usr/bin/env python3
"""Launch the real Node/Web application with disposable conversation state.

Uses the configured OpenAI key in process memory, never copies credential files.
The root must be a new QA directory. Close the page to exercise normal shutdown.
"""
import argparse
import os
from pathlib import Path
import sys

from liquidbiopsy_agent.agent.llm import LLMClient


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--port", type=int, default=8877)
    parser.add_argument("--resume", action="store_true", help="Reuse an existing disposable QA workspace after a service restart.")
    parser.add_argument("--cli", action="store_true", help="Launch the npm interactive shell instead of the Web service.")
    parser.add_argument("--input", type=Path, help="Optional source for --cli; never modified by the launcher.")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.resume:
        if not root.is_dir() or not any(path.is_dir() for path in (root / "config", root / "data" / ".liquid-agent")):
            parser.error("--resume requires an existing QA root with configuration or task state.")
    else:
        root.mkdir(parents=True, exist_ok=False)
    client = LLMClient(provider="openai", model="auto")
    env = dict(os.environ)
    env.update(LIQUIDBIOPSY_CONFIG_DIR=str(root / "config"),
               LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT=str(root / "outputs"),
               LIQUID_BIOPSY_DATA_ROOT=str(root / "data"),
               LIQUID_BIOPSY_SKILLS_ROOT=str(root / "user-skills"),
               LIQUIDBIOPSY_LLM_PROVIDER="openai", OPENAI_API_KEY=client.api_key,
               PYTHON=sys.executable, LIQUID_AGENT_NO_OPEN="1", PORT=str(args.port))
    repo = Path(__file__).resolve().parents[1]
    if args.cli:
        env["LIQUID_AGENT_PYTHON"] = sys.executable
        command = ["node", str(repo / "frontend" / "bin" / "liquid-agent.mjs"), "shell", "--llm-model", "auto"]
        if args.input:
            command += ["--input", str(args.input.resolve(strict=True))]
        print(f"Acceptance CLI: isolated state: {root}", flush=True)
        os.execvpe("node", command, env)
    print(f"Acceptance service: http://127.0.0.1:{args.port}; isolated state: {root}", flush=True)
    os.execvpe("node", ["node", str(repo / "frontend" / "scripts" / "run-agent.mjs")], env)

#!/usr/bin/env python3
"""Opt-in Codex smoke test; no source accession is embedded in the product.

Optionally extract bounded bigBed windows into a disposable benchmark dataset.
The samples are test fixtures, not a full-cohort biological analysis.
"""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from liquidbiopsy_agent.agent.codex_runtime import CodexConversationRuntime
from liquidbiopsy_agent.agent.langgraph_runtime import LiquidAgentGraphRuntime
from liquidbiopsy_agent.shell import ShellState


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample-bigbed", type=Path, help="Read-only folder of bigBed inputs")
    parser.add_argument("--fixture-output", type=Path, help="New empty fixture folder; no GPT call in this mode")
    parser.add_argument("--dataset", type=Path, help="Optional dataset to inspect, never execute")
    args = parser.parse_args()
    if args.sample_bigbed:
        if not args.fixture_output:
            parser.error("--fixture-output is required for sampling")
        output = args.fixture_output.resolve()
        output.mkdir(parents=True, exist_ok=False)
        import pyBigWig
        inventory = []
        for source in sorted(args.sample_bigbed.glob("*.bb"))[:5]:
            with pyBigWig.open(str(source)) as reader:
                chrom = next(iter(reader.chroms()))
                end = min(100000, reader.chroms(chrom))
                entries = (reader.entries(chrom, 0, end) or [])[:2000]
            fixture = output / f"{source.stem}.bed"
            fixture.write_text("".join(f"{chrom}\t{start}\t{stop}\n" for start, stop, _ in entries))
            inventory.append({"input": str(source), "chromosome": chrom, "window_end": end, "rows": len(entries)})
        (output / "sampling.json").write_text(json.dumps({"purpose": "Bounded software test only, not full-cohort inference", "inputs": inventory}, indent=2))
        print(json.dumps(inventory, indent=2))
        return
    with tempfile.TemporaryDirectory(prefix="liquid-codex-live-") as temporary:
        root = Path(temporary)
        runtime = CodexConversationRuntime(root / "codex")
        graph = LiquidAgentGraphRuntime(root / "graph.sqlite")
        state = ShellState(active_path=str(args.dataset.resolve()) if args.dataset else None,
                           llm_provider="openai", llm_model="auto")
        prompts = ["Briefly explain whether BED intervals contain A/C/G/T bases. Do not run any analysis.",
                   "What extra input would I need to obtain those bases? Keep it short; do not execute anything."]
        if args.dataset:
            prompts = ["Inspect my attached data using your tools. Can I encode these samples? Answer with the actual prerequisites; do not execute or create a plan."]
        try:
            for prompt in prompts:
                result = runtime.invoke(graph=graph, thread_id="smoke", shell_state=state, message=prompt)
                assert not result["execution_results"]
                print(json.dumps({"prompt": prompt, "reply": result["response"], "model": result["model"], "runtime": result["runtime"]}, indent=2))
        finally:
            graph._connection.close()


if __name__ == "__main__":
    main()

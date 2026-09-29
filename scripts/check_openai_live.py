"""Opt-in, small live GPT checks without datasets or scientific tool execution."""
from __future__ import annotations

import argparse
import json
from types import SimpleNamespace

from liquidbiopsy_agent.agent.langgraph_runtime import _classify_with_llm
from liquidbiopsy_agent.agent.llm import LLMClient


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Authorize three small billable OpenAI requests")
    parser.add_argument("--model", default="auto")
    args = parser.parse_args()
    if not args.live:
        parser.error("Pass --live to authorize small real API calls. No datasets are transmitted.")
    client = LLMClient(provider="openai", model=args.model)
    if not client.enabled:
        print(json.dumps({"enabled": False, "reason": client.disable_reason}))
        return 1
    cases = [
        ("Please go ahead with the QC step we just discussed, but nothing else.", {"run_next", "run_task"}),
        ("Before running anything, can you explain whether encoding these samples would need a reference genome?", {"chat"}),
    ]
    evidence = []
    for message, expected in cases:
        state = {
            "active_path": "/synthetic/example", "assistant_goal": "Inspect interval QC first",
            "plan": {"recommended_task_key": "cfdna_raw_signal_analysis", "tasks": [{
                "key": "cfdna_raw_signal_analysis", "title": "Analyze cfDNA Raw Signals",
                "ready": True, "recommended": True,
            }]},
            "chat_history": [{"role": "assistant", "content": "I propose the raw-signal QC step. Shall I run that step only?"}],
            "user_message": message,
        }
        decision = _classify_with_llm(state, SimpleNamespace(llm_client=lambda: client))
        passed = bool(decision and decision["intent"] in expected and client.last_response_model)
        evidence.append({"message": message, "decision": decision, "passed": passed,
                         "response_model": client.last_response_model, "usage": client.last_usage,
                         "error": client.last_error or None})
    from liquidbiopsy_agent.agent.privacy import summary_prompt
    answer = client.complete(summary_prompt("In one sentence, explain why a BED interval is not a nucleotide sequence. Do not call tools."))
    evidence.append({"answer": answer, "passed": bool(answer and client.last_response_model),
                     "response_model": client.last_response_model, "usage": client.last_usage,
                     "error": client.last_error or None})
    print(json.dumps(evidence, indent=2))
    return 0 if all(item["passed"] for item in evidence) else 1


if __name__ == "__main__":
    raise SystemExit(main())

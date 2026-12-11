"""Opt-in, isolated multi-step acceptance using the real GPT controller.

Reads an explicitly selected dataset without changing it or user settings. Pricing is an estimate, not a
billing cap; request-boundary usage notifications cannot stop an in-flight charge.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--output", type=Path, required=True, help="New QA folder")
    parser.add_argument("--dataset", type=Path, help="Read-only real dataset; default creates synthetic inputs")
    parser.add_argument("--prompt-file", type=Path, help="Explicit authorized scientific request")
    parser.add_argument("--budget-usd", type=float, default=.06, help="Estimated request-boundary stop threshold")
    parser.add_argument("--minimum-jobs", type=int, default=2)
    parser.add_argument("--required-task-prefix", action="append", default=[])
    parser.add_argument("--resume", action="store_true", help="Continue the same QA conversation with retained results")
    parser.add_argument("--report-only", action="store_true", help="Validate continuation from retained outputs without another scientific job")
    parser.add_argument("--stop-after-task", help="Exercise cancellation after this completed task")
    args = parser.parse_args()
    if not args.live:
        parser.error("--live is required to authorize billable requests")
    if args.report_only and (not args.resume or args.stop_after_task):
        parser.error("--report-only requires --resume and cannot be combined with --stop-after-task")
    from liquidbiopsy_agent.agent.llm import LLMClient
    client = LLMClient(provider="openai", model="gpt-6-luna")
    if not client.enabled:
        print(json.dumps({"status": "blocked", "reason": "Existing OpenAI key unavailable"}))
        return 1
    root = args.output.resolve()
    if args.resume and not (root / "evidence.json").is_file():
        parser.error("--resume requires an existing QA evidence.json")
    root.mkdir(parents=True, exist_ok=args.resume)
    for variable, folder in {
        "LIQUIDBIOPSY_CONFIG_DIR": "config", "LIQUID_BIOPSY_DATA_ROOT": "data",
        "LIQUID_BIOPSY_TASK_STATE_ROOT": "state", "LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT": "outputs",
        "LIQUID_BIOPSY_SKILLS_ROOT": "skills",
    }.items():
        os.environ[variable] = str(root / folder)
    os.environ["LIQUID_AGENT_TURN_TIMEOUT"] = "1800"
    os.environ["LIQUIDBIOPSY_LLM_PROVIDER"] = "none"
    dataset = args.dataset.resolve(strict=True) if args.dataset else root / "data" / "synthetic-coverage"
    if not args.dataset:
        dataset.mkdir(parents=True)
        for sample in range(3):
            (dataset / f"synthetic_{sample}.bedGraph").write_text("".join(
                f"chr1\t{i * 100}\t{(i + 1) * 100}\t{1 + sample + i % 7}\n" for i in range(80)))
    def fingerprints():
        result = {}
        for p in dataset.rglob("*"):
            if p.is_file():
                with p.open("rb") as stream:
                    result[str(p.relative_to(dataset))] = hashlib.file_digest(stream, "sha256").hexdigest()
        return result
    before = fingerprints()
    if args.resume and before != json.loads((root / "evidence.json").read_text())["input_hashes"]:
        raise ValueError("QA input changed since the initial run; refusing implicit reuse")

    from liquidbiopsy_agent.agent.codex_transport import CodexTransport
    from liquidbiopsy_agent.agent.codex_runtime import CodexConversationRuntime
    from liquidbiopsy_agent.agent.langgraph_runtime import LiquidAgentGraphRuntime
    from liquidbiopsy_agent.shell import ShellState
    cancel = threading.Event()
    usage = {}
    class MeteredTransport(CodexTransport):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            original = self.events.get
            def get(*pos, **kw):
                event = original(*pos, **kw)
                if event.get("method") == "thread/tokenUsage/updated":
                    totals = (event.get("params", {}).get("tokenUsage") or {}).get("total") or {}
                    usage.update(totals)
                    usage["provider_thread_id"] = event.get("params", {}).get("threadId")
                    # Cache-write tokens are charged at 1.25x input price.
                    cached = totals.get("cachedInputTokens", 0)
                    estimate = ((totals.get("inputTokens", 0) - cached) * .25
                                + cached * .02 + totals.get("outputTokens", 0) * 1.2) / 1e6
                    usage["estimated_usd_upper"] = estimate
                    if estimate >= args.budget_usd:
                        cancel.set()
                return event
            self.events.get = get
    runtime = CodexConversationRuntime(root / "codex", transport_factory=MeteredTransport)
    graph = LiquidAgentGraphRuntime(root / "graph.sqlite3")
    shell = ShellState(active_path=str(dataset), llm_provider="openai",
                       llm_model="gpt-6-luna", llm_api_key=client.api_key)
    events = []
    def emit(event):
        events.append(event)
        if args.stop_after_task and event.get("kind") == "task_completed" and event.get("task_key") == args.stop_after_task:
            cancel.set()
        if event.get("kind") in {"agent_step", "task_completed", "task_failed", "local_tool_error"}:
            print(json.dumps({k: event[k] for k in ("kind", "message", "tool", "task_key") if k in event}), flush=True)
    start = time.monotonic()
    evidence = {"model": client.model, "synthetic": not bool(args.dataset), "input_hashes": before, "pricing_source":
        "https://developers.openai.com/api/docs/models/gpt-6-luna"}
    try:
        result = runtime.invoke(graph=graph, thread_id="synthetic-long-live", shell_state=shell,
            cancel_event=cancel, emit=emit, message=args.prompt_file.read_text() if args.prompt_file else (
                "This is an isolated software acceptance test using synthetic cfDNA coverage tracks, "
                "not clinical data. Please autonomously inspect the attached data, load suitable skills, "
                "publish a focused plan, execute both the raw coverage numerical analysis and its "
                "visualization, inspect actual numerical outputs and figures, and publish an English "
                "scientific report embedding the generated table and figure. I authorize those two "
                "analysis jobs now. Do not encode or download anything, use literature search, or rerun "
                "completed jobs. Keep explanations concise, use at most 20 tool calls. Clearly label "
                "synthetic evidence and any unsupported biological inference."))
        evidence["result"] = result
        completed = {key for run in result.get("execution_results", []) for key in run.get("completed_task_keys", [])}
        required = args.required_task_prefix or ["cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization"]
        checkpoint = json.loads((runtime._directory("synthetic-long-live") / "state.json").read_text())
        evidence["passed"] = (result.get("phase") == "idle" and len(completed) >= args.minimum_jobs
            and all(any(key.startswith(prefix) for key in completed) for prefix in required)
            and any(e.get("kind") == "scientific_report" for e in events)
            and bool(checkpoint.get("skill_usage"))
            and not any(e.get("kind") in {"task_failed", "local_tool_error"} for e in events))
        if args.report_only:
            evidence["passed"] = (result.get("phase") == "idle" and not result.get("execution_results")
                and any(e.get("kind") == "scientific_report" for e in events)
                and not any(e.get("kind") in {"task_failed", "local_tool_error"} for e in events))
        if args.stop_after_task:
            evidence["expected_interruption"] = True
            evidence["passed"] = (result.get("phase") == "cancelled" and completed == {args.stop_after_task}
                                  and bool(result.get("artifacts")))
    except Exception as exc:
        evidence.update(passed=False, error=str(exc).replace(client.api_key, "[redacted]"))
    finally:
        runtime.shutdown()
        graph._connection.close()
    evidence.update(elapsed_seconds=round(time.monotonic() - start, 2), usage=usage,
        inputs_unchanged=before == fingerprints(),
        events=events)
    filename = f"evidence-{datetime.now():%Y%m%d-%H%M%S}.json" if args.resume else "evidence.json"
    (root / filename).write_text(json.dumps(evidence, indent=2, default=str))
    print(json.dumps({k: evidence[k] for k in ("passed", "elapsed_seconds", "usage", "inputs_unchanged")}))
    return 0 if evidence["passed"] and evidence["inputs_unchanged"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

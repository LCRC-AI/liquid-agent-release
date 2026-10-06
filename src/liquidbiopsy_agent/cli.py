from __future__ import annotations

import argparse
import json
import sys
import warnings
from getpass import getpass
from pathlib import Path

from liquidbiopsy_agent.utils.storage import resolve_data_path

warnings.filterwarnings(
    "ignore",
    message=r"resource_tracker: There appear to be \d+ leaked semaphore objects to clean up at shutdown",
    category=UserWarning,
    module=r"multiprocessing\.resource_tracker",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="liquid-agent", description="LiquidBiopsy Agent pipeline")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("local-models", help="Install, configure, test and switch local models (use local-models --help)")

    assay_p = sub.add_parser("assay", help="Run an explicit assay-table contract without an LLM")
    assay_p.add_argument("manifest", help="Path to a *.assay.json input contract")
    assay_p.add_argument("--output", required=True, help="New output directory; existing runs are never overwritten")
    assay_p.add_argument("--differential", action="store_true", help="Run the explicitly declared independent-sample RNA count contrast")

    shell_p = sub.add_parser(
        "shell",
        help="Launch the top-level interactive liquid-agent shell",
    )
    shell_p.add_argument("--input", default=None, help="Optional active dataset path for the shell session")
    shell_p.add_argument(
        "--mode",
        default="assistant",
        choices=("assistant", "blood", "chat"),
        help="Default plain-text dispatch mode inside the shell",
    )
    shell_p.add_argument("--fasta-path", default=None, help="Optional default reference FASTA path")
    shell_p.add_argument("--llm-provider", default=None, choices=["openai", "gemini", "local", "none"], help=argparse.SUPPRESS)
    shell_p.add_argument("--llm-model", default=None, help="OpenAI GPT model ID, or auto for the economical tier")
    shell_p.add_argument("--llm-base-url", default=None, help=argparse.SUPPRESS)
    shell_p.add_argument("--llm-model-path", default=None, help=argparse.SUPPRESS)

    run_p = sub.add_parser("run", help="Run pipeline")
    run_p.add_argument("--input", required=True, help="Input directory or tar")
    run_p.add_argument("--output", required=True, help="Output directory")
    run_p.add_argument("--config", default="configs/default.yaml", help="Config YAML")
    run_p.add_argument("--instruction", default="", help="Natural language instruction for agent")

    status_p = sub.add_parser("status", help="Show status")
    status_p.add_argument("--run-dir", required=True, help="Run directory")

    resume_p = sub.add_parser("resume", help="Resume failed nodes")
    resume_p.add_argument("--run-dir", required=True, help="Run directory")
    resume_p.add_argument("--config", default="configs/default.yaml", help="Config YAML")
    resume_p.add_argument("--instruction", default="", help="Natural language instruction for agent")

    clean_p = sub.add_parser("clean-cache", help="Clean cache")
    clean_p.add_argument("--run-dir", required=True, help="Run directory")

    blood_agent_p = sub.add_parser(
        "blood-agent",
        help="Interactive blood-signal encoding assistant",
    )
    blood_agent_p.add_argument("--input", default=None, help="Input file or directory under the data root")
    blood_agent_p.add_argument(
        "--preference",
        default="",
        help="Natural-language preference, e.g. 'use the fastest local option and do not download models'",
    )
    blood_agent_p.add_argument("--fasta-path", default=None, help="Optional reference FASTA path")
    blood_agent_p.add_argument(
        "--execute",
        action="store_true",
        help="Execute immediately after planning instead of asking for confirmation",
    )
    blood_agent_p.add_argument(
        "--print-only",
        action="store_true",
        help="Only print the recommended plan and command preview",
    )
    blood_agent_p.add_argument("--llm-provider", default=None, choices=["openai", "gemini", "local", "none"], help=argparse.SUPPRESS)
    blood_agent_p.add_argument("--llm-model", default=None, help="OpenAI GPT model ID, or auto for the economical tier")
    blood_agent_p.add_argument("--llm-base-url", default=None, help=argparse.SUPPRESS)
    blood_agent_p.add_argument("--llm-model-path", default=None, help=argparse.SUPPRESS)
    blood_agent_p.add_argument(
        "--prompt-llm-api-key",
        action="store_true",
        help="Prompt securely for the LLM API key if the selected online provider needs one and none is configured",
    )

    assistant_p = sub.add_parser(
        "assistant",
        help="Interactive project-level assistant for profiling, planning, and executing workflows",
    )
    assistant_p.add_argument("--input", default=None, help="Dataset path, file, or directory under the data root")
    assistant_p.add_argument("--goal", default="", help="Optional high-level goal in natural language")
    assistant_p.add_argument("--fasta-path", default=None, help="Optional reference FASTA path")
    assistant_p.add_argument("--execute", action="store_true", help="Execute the recommended task immediately")
    assistant_p.add_argument("--print-only", action="store_true", help="Only print the profile and task plan")
    assistant_p.add_argument("--llm-provider", default=None, choices=["openai", "gemini", "local", "none"], help=argparse.SUPPRESS)
    assistant_p.add_argument("--llm-model", default=None, help="OpenAI GPT model ID, or auto for the economical tier")
    assistant_p.add_argument("--llm-base-url", default=None, help=argparse.SUPPRESS)
    assistant_p.add_argument("--llm-model-path", default=None, help=argparse.SUPPRESS)
    assistant_p.add_argument(
        "--prompt-llm-api-key",
        action="store_true",
        help="Prompt securely for the LLM API key if the selected online provider needs one and none is configured",
    )

    methods_p = sub.add_parser(
        "methods",
        help="Recommend mature liquid-biopsy methods/tools for a dataset or question",
    )
    methods_p.add_argument("--input", default=None, help="Optional dataset, file, or directory to scan before method advice")
    methods_p.add_argument("--query", default="", help="Natural-language method question, e.g. 'fragmentomics CNV methylation'")
    methods_p.add_argument("--output-dir", default=None, help="If set, write JSON and Markdown method-advice reports here")
    methods_p.add_argument("--limit", type=int, default=12, help="Maximum number of matched methods to return")
    methods_p.add_argument("--json", action="store_true", help="Print machine-readable JSON instead of text lines")

    results_p = sub.add_parser(
        "results",
        help="List generated agent result artifacts for a local dataset",
    )
    results_p.add_argument("path", nargs="?", default=None, help="Dataset folder path or dataset name")
    results_p.add_argument("--input", "-i", dest="input_path", default=None, help="Dataset folder path or dataset name")
    results_p.add_argument("--limit", type=int, default=30, help="Maximum number of artifacts to print")
    results_p.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    results_p.add_argument("--ask", type=int, default=None, metavar="INDEX", help="Ask the agent to interpret result artifact #INDEX")
    results_p.add_argument("--question", default="", help="Optional question to ask about the selected result artifact")
    results_p.add_argument("--llm-provider", default=None, choices=["openai", "gemini", "local", "none"], help=argparse.SUPPRESS)
    results_p.add_argument("--llm-model", default=None, help="OpenAI GPT model ID, or auto for the economical tier for --ask")
    results_p.add_argument("--llm-base-url", default=None, help=argparse.SUPPRESS)
    results_p.add_argument("--llm-model-path", default=None, help=argparse.SUPPRESS)

    demo_check_p = sub.add_parser(
        "demo-check",
        help="Validate local release/demo datasets, generated results, and skill readiness",
    )
    demo_check_p.add_argument("--data-root", default=None, help="Optional data root override for this check")
    demo_check_p.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    demo_check_p.add_argument("--strict", action="store_true", help="Exit non-zero when required demo assets are missing")

    skills_p = sub.add_parser(
        "skills",
        help="List, inspect, ingest, and remember reusable liquid-biopsy skills",
    )
    skills_sub = skills_p.add_subparsers(dest="skills_action")

    skills_list_p = skills_sub.add_parser("list", help="List default and user-learned skills")
    skills_list_p.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    skills_tree_p = skills_sub.add_parser("tree", help="Inspect the hierarchical professional skill catalog")
    skills_tree_p.add_argument("query", nargs="*", help="Optional topic for metadata ranking")
    skills_tree_p.add_argument("--json", action="store_true")
    skills_load_p = skills_sub.add_parser("load", help="Read full guidance and its ancestors or a listed reference")
    skills_load_p.add_argument("key", help="Qualified skill key, such as default:genomic-tracks")
    skills_load_p.add_argument("reference", nargs="?", help="Listed references/ file")
    skills_load_p.add_argument("--json", action="store_true")

    skills_root_p = skills_sub.add_parser("root", help="Show the local user skill directory")
    skills_root_p.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    skills_show_p = skills_sub.add_parser("show", help="Print one skill document")
    skills_show_p.add_argument("skill_id", help="Skill id or title slug")
    skills_show_p.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    skills_context_p = skills_sub.add_parser("context", help="Show skill context injected for a topic")
    skills_context_p.add_argument("query", nargs="*", help="Topic or question to retrieve skill context for")
    skills_context_p.add_argument("--limit", type=int, default=6000, help="Maximum context characters")
    skills_context_p.add_argument("--max-docs", type=int, default=8, help="Maximum skill documents to include")
    skills_context_p.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    skills_ingest_p = skills_sub.add_parser("ingest", help="Distill a local file, folder, URL, or paper into a reusable skill")
    skills_ingest_p.add_argument("source", help="Source file, folder, URL, or PDF")
    skills_ingest_p.add_argument("--title", default=None, help="Optional skill title")
    skills_ingest_p.add_argument("--skill-id", default=None, help="Optional stable skill id")
    skills_ingest_p.add_argument("--domain", "--topic", dest="domain", action="append", default=None, help="Domain/topic tag; can be passed multiple times")
    skills_ingest_p.add_argument("--llm-provider", default=None, choices=["openai", "gemini", "local", "none"], help=argparse.SUPPRESS)
    skills_ingest_p.add_argument("--llm-model", default=None, help="OpenAI GPT model ID, or auto for the economical tier")
    skills_ingest_p.add_argument("--llm-base-url", default=None, help=argparse.SUPPRESS)
    skills_ingest_p.add_argument("--llm-model-path", default=None, help=argparse.SUPPRESS)
    skills_ingest_p.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    skills_remember_p = skills_sub.add_parser("remember", help="Save a reusable professional practice observation")
    skills_remember_p.add_argument("note", nargs="*", help="Observation text")
    skills_remember_p.add_argument(
        "--note",
        "--text",
        dest="note_option",
        default=None,
        help="Observation text; useful for scripts and demos where an explicit flag is clearer",
    )
    skills_remember_p.add_argument("--domain", "--topic", dest="domain", action="append", default=None, help="Domain/topic tag; can be passed multiple times")
    skills_remember_p.add_argument(
        "--memory-type",
        "--type",
        dest="memory_type",
        default="professional",
        choices=("professional", "expert", "practice", "personal", "preference", "user"),
        help="Route remember notes to professional practice memory or personal user preference memory",
    )
    skills_remember_p.add_argument("--llm-provider", default=None, choices=["openai", "gemini", "local", "none"], help=argparse.SUPPRESS)
    skills_remember_p.add_argument("--llm-model", default=None, help="OpenAI GPT model ID, or auto for the economical tier")
    skills_remember_p.add_argument("--llm-base-url", default=None, help=argparse.SUPPRESS)
    skills_remember_p.add_argument("--llm-model-path", default=None, help=argparse.SUPPRESS)
    skills_remember_p.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    skills_preference_p = skills_sub.add_parser("preference", help="Save a private user workflow preference")
    skills_preference_p.add_argument("note", nargs="*", help="Preference text")
    skills_preference_p.add_argument(
        "--note",
        "--text",
        dest="note_option",
        default=None,
        help="Preference text; useful for scripts and demos where an explicit flag is clearer",
    )
    skills_preference_p.add_argument("--domain", "--topic", dest="domain", action="append", default=None, help="Domain/topic tag; can be passed multiple times")
    skills_preference_p.add_argument("--llm-provider", default=None, choices=["openai", "gemini", "local", "none"], help=argparse.SUPPRESS)
    skills_preference_p.add_argument("--llm-model", default=None, help="OpenAI GPT model ID, or auto for the economical tier")
    skills_preference_p.add_argument("--llm-base-url", default=None, help=argparse.SUPPRESS)
    skills_preference_p.add_argument("--llm-model-path", default=None, help=argparse.SUPPRESS)
    skills_preference_p.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    copywriter_proxy_p = sub.add_parser(
        "copywriter-proxy",
        help="Run the internal CopywriteR-like off-target/bin-count CNV compatibility proxy",
    )
    copywriter_proxy_p.add_argument("--input", required=True, help="BED/TSV/CSV/Parquet file or directory with intervals or bin-count tables")
    copywriter_proxy_p.add_argument("--output-dir", required=True, help="Output directory for proxy CNV tables and summary files")
    copywriter_proxy_p.add_argument("--input-format", default="auto", help="auto, bed, intervals, fragments, bins, bin_counts, or count_table")
    copywriter_proxy_p.add_argument("--sample-id", default=None, help="Optional sample id when --input is a single file")
    copywriter_proxy_p.add_argument("--exclude-regions", default=None, help="Optional BED/TSV regions to exclude, such as panel targets or peaks")
    copywriter_proxy_p.add_argument("--bin-size", type=int, default=1_000_000, help="Genome bin size in bp for interval inputs")
    copywriter_proxy_p.add_argument("--amp-z", type=float, default=3.0, help="Robust z-score threshold for gain-like bins")
    copywriter_proxy_p.add_argument("--del-z", type=float, default=-3.0, help="Robust z-score threshold for loss-like bins")
    copywriter_proxy_p.add_argument("--json", action="store_true", help="Print machine-readable JSON; currently always prints JSON")

    tools_p = sub.add_parser(
        "tools",
        help="Manage callable external liquid-biopsy tools integrated with the agent",
    )
    tools_sub = tools_p.add_subparsers(dest="tools_action")

    tools_status_p = tools_sub.add_parser("status", help="Show external tool installation/callability status")
    tools_status_p.add_argument("--tool", default=None, help="Optional tool key to inspect")
    tools_status_p.add_argument("--output-dir", default=None, help="If set, write JSON/Markdown status reports")
    tools_status_p.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    tools_bootstrap_p = tools_sub.add_parser("bootstrap", help="One-command setup for external tool runtimes")
    tools_bootstrap_p.add_argument("--profile", default="core", choices=("core", "all"), help="core installs stable high-value runtimes; all prepares every auto-installable runtime")
    tools_bootstrap_p.add_argument("--execute", action="store_true", help="Actually run installation commands; omitted means dry-run")
    tools_bootstrap_p.add_argument("--timeout", type=int, default=1800, help="Per-command timeout in seconds")
    tools_bootstrap_p.add_argument("--skip-smoke", action="store_true", help="Do not run smoke tests after successful installs")
    tools_bootstrap_p.add_argument("--json", action="store_true", help="Accepted for consistency; bootstrap already prints JSON")

    tools_install_p = tools_sub.add_parser("install", help="Install or prepare an external tool runtime")
    tools_install_p.add_argument("tool", nargs="?", default=None, help="Tool key, e.g. methylbert, cnvkit, finaletoolkit, emit")
    tools_install_p.add_argument("--all", action="store_true", help="Install every auto-installable runtime; equivalent to bootstrap --profile all")
    tools_install_p.add_argument("--profile", default="all", choices=("core", "all"), help="Profile used with --all")
    tools_install_p.add_argument("--execute", action="store_true", help="Actually run installation commands; omitted means dry-run")
    tools_install_p.add_argument("--timeout", type=int, default=1800, help="Per-command timeout in seconds")
    tools_install_p.add_argument("--skip-smoke", action="store_true", help="Do not run smoke tests with --all")
    tools_install_p.add_argument("--json", action="store_true", help="Accepted for consistency; install already prints JSON")

    tools_smoke_p = tools_sub.add_parser("smoke", help="Run a minimal smoke test for an external tool")
    tools_smoke_p.add_argument("tool", help="Tool key")
    tools_smoke_p.add_argument("--timeout", type=int, default=120, help="Per-command timeout in seconds")

    tools_run_p = tools_sub.add_parser("run", help="Run an installed external tool command through the agent wrapper")
    tools_run_p.add_argument("tool", help="Tool key")
    tools_run_p.add_argument("tool_args", nargs=argparse.REMAINDER, help="Command arguments after --, e.g. -- cnvkit.py --help")
    tools_run_p.add_argument("--timeout", type=int, default=3600, help="Command timeout in seconds")

    llm_status_p = sub.add_parser("llm-status", help="Show the resolved LLM backend configuration")
    llm_status_p.add_argument("--llm-provider", default=None, choices=["openai", "gemini", "local", "none"], help=argparse.SUPPRESS)
    llm_status_p.add_argument("--llm-model", default=None, help="OpenAI GPT model ID, or auto for the economical tier")
    llm_status_p.add_argument("--llm-base-url", default=None, help=argparse.SUPPRESS)
    llm_status_p.add_argument("--llm-model-path", default=None, help=argparse.SUPPRESS)

    llm_config_p = sub.add_parser("llm-configure", help="Configure the default LLM backend for future agent runs")
    llm_config_p.add_argument("--llm-provider", default=None, choices=["openai", "gemini", "local", "none"], help=argparse.SUPPRESS)
    llm_config_p.add_argument("--llm-model", default=None, help="Model to save as default")
    llm_config_p.add_argument("--llm-base-url", default=None, help=argparse.SUPPRESS)
    llm_config_p.add_argument("--llm-model-path", default=None, help=argparse.SUPPRESS)
    llm_config_p.add_argument("--api-key", default=None, help="Optional API key to save locally")
    llm_config_p.add_argument(
        "--prompt-api-key",
        action="store_true",
        help="Prompt securely for an API key during configuration",
    )
    llm_config_p.add_argument(
        "--save-api-key",
        action="store_true",
        help="Save the provided API key into the local config file",
    )
    llm_config_p.add_argument(
        "--list-keys",
        action="store_true",
        help="List locally saved LLM provider keys without printing secret values",
    )
    llm_config_p.add_argument(
        "--delete-provider",
        default=None,
        help="Delete the saved local configuration for one provider",
    )
    llm_config_p.add_argument(
        "--clear",
        action="store_true",
        help="Remove the saved local LLM configuration",
    )

    return parser.parse_args()


def cmd_run(args: argparse.Namespace) -> int:
    from liquidbiopsy_agent.config import Config
    from liquidbiopsy_agent.logging import setup_logging
    from liquidbiopsy_agent.pipeline.pipeline import build_pipeline

    cfg = Config.load(Path(args.config))
    input_path = resolve_data_path(args.input, path_kind="pipeline input", must_exist=True)
    output_dir = resolve_data_path(args.output, path_kind="pipeline output directory", must_exist=False)
    pipeline = build_pipeline(input_path, output_dir, cfg, instruction=args.instruction)
    setup_logging(pipeline.run_dir / "logs")
    pipeline.run()
    print(f"Run directory: {pipeline.run_dir}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    run_dir = resolve_data_path(args.run_dir, path_kind="run directory", must_exist=True)
    state_path = run_dir / "logs" / "state.json"
    if not state_path.exists():
        print("No state found", file=sys.stderr)
        return 1
    import json

    with open(state_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    for name, rec in data.items():
        print(f"{name}: {rec['status']}")
    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    from liquidbiopsy_agent.config import Config
    from liquidbiopsy_agent.logging import setup_logging
    from liquidbiopsy_agent.pipeline.pipeline import resume_pipeline

    cfg = Config.load(Path(args.config))
    run_dir = resolve_data_path(args.run_dir, path_kind="run directory", must_exist=True)
    pipeline = resume_pipeline(run_dir, cfg, instruction=args.instruction)
    setup_logging(run_dir / "logs")
    pipeline.run(resume_failed_only=True)
    return 0


def cmd_clean(args: argparse.Namespace) -> int:
    run_dir = resolve_data_path(args.run_dir, path_kind="run directory", must_exist=True)
    import shutil

    cache_dir = run_dir / "logs" / "nodes"
    if cache_dir.exists():
        shutil.rmtree(cache_dir)
        print("Cache cleared")
    else:
        print("No cache found")
    return 0


def cmd_blood_agent(args: argparse.Namespace) -> int:
    from liquidbiopsy_agent.agent.blood_encoding_agent import run_blood_encoding_agent

    return run_blood_encoding_agent(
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


def cmd_assistant(args: argparse.Namespace) -> int:
    from liquidbiopsy_agent.agent.assistant import run_liquidbiopsy_assistant

    return run_liquidbiopsy_assistant(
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


def cmd_methods(args: argparse.Namespace) -> int:
    from liquidbiopsy_agent.methods import (
        format_method_advice_lines,
        recommend_liquid_biopsy_methods,
        write_method_advice_report,
    )

    profile = None
    input_path = args.input
    if input_path:
        try:
            from liquidbiopsy_agent.agent.assistant import scan_project_profile

            profile = scan_project_profile(input_path)
        except Exception:
            profile = None
    if args.output_dir:
        summary = write_method_advice_report(
            output_dir=args.output_dir,
            query=args.query,
            input_path=input_path,
            profile=profile,
            limit=args.limit,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    advice = recommend_liquid_biopsy_methods(
        query=args.query,
        input_path=input_path,
        profile=profile,
        limit=args.limit,
    )
    if args.json:
        print(json.dumps(advice, ensure_ascii=False, indent=2))
    else:
        print("\n".join(format_method_advice_lines(advice, max_methods=args.limit)))
    return 0


def cmd_demo_check(args: argparse.Namespace) -> int:
    from liquidbiopsy_agent.demo_readiness import (
        dump_demo_readiness_json,
        format_demo_readiness_report,
        run_demo_readiness_check,
    )

    payload = run_demo_readiness_check(data_root=args.data_root)
    if args.json:
        print(dump_demo_readiness_json(payload))
    else:
        print(format_demo_readiness_report(payload))
    if args.strict and payload["status"] != "ok":
        return 1
    return 0


def _skill_llm_client(args: argparse.Namespace):
    from liquidbiopsy_agent.agent.llm import LLMClient

    return LLMClient(
        provider=getattr(args, "llm_provider", None),
        model=getattr(args, "llm_model", None),
        base_url=getattr(args, "llm_base_url", None),
        model_path=getattr(args, "llm_model_path", None),
    )


def _note_from_remainder(parts: list[str] | tuple[str, ...] | None) -> str:
    tokens = list(parts or [])
    if tokens and tokens[0] == "--":
        tokens = tokens[1:]
    return " ".join(tokens).strip()


def cmd_skills(args: argparse.Namespace) -> int:
    from liquidbiopsy_agent.agent.skills import (
        get_skill_context,
        get_user_skill_root,
        ingest_skill_source,
        read_skill_document,
        remember_professional_observation,
        remember_user_preference,
        summarize_skill_library,
    )

    action = args.skills_action or "list"
    if action in {"tree", "load"}:
        from liquidbiopsy_agent.agent.skill_runtime import load_skill, skill_catalog
        try:
            payload = (skill_catalog(" ".join(args.query)) if action == "tree"
                       else load_skill(args.key, reference=args.reference))
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        elif action == "tree":
            for item in payload:
                print(f"{item['key']} [{item['tier']}] <- {item['parent'] or 'root'}")
        else:
            print(payload.get("content") or "\n\n".join(item["instructions"] for item in payload["skills"]))
        return 0
    if action == "list":
        payload = summarize_skill_library()
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        print(f"User skill root: {payload['user_skill_root']}")
        print(f"Skills: {payload['count']} total ({payload['default_count']} default, {payload['user_count']} user)")
        for item in payload["skills"]:
            domains = ", ".join(item.get("domains") or []) or "general"
            print(f"- {item['skill_id']} [{item['source']}; {domains}]: {item['title']}")
        return 0
    if action == "root":
        payload = {"user_skill_root": str(get_user_skill_root())}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(payload["user_skill_root"])
        return 0
    if action == "show":
        doc = read_skill_document(args.skill_id)
        if doc is None:
            print(f"Skill not found: {args.skill_id}", file=sys.stderr)
            return 1
        payload = {
            "skill_id": doc.skill_id,
            "title": doc.title,
            "source": doc.source,
            "domains": list(doc.domains),
            "path": str(doc.path),
            "summary": doc.summary,
            "body": doc.body,
        }
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(doc.body)
        return 0
    if action == "context":
        query = " ".join(args.query or []).strip()
        # Explicit local inspection: this command prints to the terminal only.
        context = get_skill_context(query=query, limit=args.limit, max_docs=args.max_docs, include_user=True)
        payload = {"query": query, "context": context}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(context or "No professional skill context is available yet.")
        return 0
    if action == "ingest":
        source = str(args.source or "").strip()
        if not source:
            print("Usage: liquid-agent skills ingest <path_or_url>", file=sys.stderr)
            return 1
        result = ingest_skill_source(
            source,
            llm_client=_skill_llm_client(args),
            skill_id=args.skill_id,
            title=args.title,
            domains=args.domain,
        )
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"Skill ingested: {result['skill_id']}")
            print(f"Path: {result['path']}")
            print(f"LLM used: {result['used_llm']}")
        return 0
    if action == "remember":
        note = str(getattr(args, "note_option", "") or "").strip() or _note_from_remainder(args.note)
        if not note:
            print(
                "Usage: liquid-agent skills remember <observation> or --note <observation> "
                "[--memory-type professional|personal]",
                file=sys.stderr,
            )
            return 1
        memory_type = str(getattr(args, "memory_type", "professional") or "professional").strip().lower()
        if memory_type in {"personal", "preference", "user"}:
            result = remember_user_preference(
                note,
                llm_client=_skill_llm_client(args),
                domains=args.domain,
            )
            saved_label = "User preference"
        else:
            result = remember_professional_observation(
                note,
                llm_client=_skill_llm_client(args),
                domains=args.domain,
            )
            saved_label = "Professional observation"
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"{saved_label} saved: {result['skill_id']}")
            print(f"Path: {result['path']}")
        return 0
    if action == "preference":
        note = str(getattr(args, "note_option", "") or "").strip() or _note_from_remainder(args.note)
        if not note:
            print("Usage: liquid-agent skills preference <personal workflow preference> or --note <personal workflow preference>", file=sys.stderr)
            return 1
        result = remember_user_preference(
            note,
            llm_client=_skill_llm_client(args),
            domains=args.domain,
        )
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"User preference saved: {result['skill_id']}")
            print(f"Path: {result['path']}")
        return 0
    print(f"Unknown skills action: {action}", file=sys.stderr)
    return 1


def cmd_copywriter_proxy(args: argparse.Namespace) -> int:
    from liquidbiopsy_agent.analysis import run_copywriter_like_cnv_proxy

    summary = run_copywriter_like_cnv_proxy(
        input_path=args.input,
        output_dir=args.output_dir,
        input_format=args.input_format,
        sample_id=args.sample_id,
        exclude_regions=args.exclude_regions,
        bin_size=args.bin_size,
        amp_z=args.amp_z,
        del_z=args.del_z,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _strip_remainder_separator(args: list[str]) -> tuple[str, ...]:
    if args and args[0] == "--":
        return tuple(args[1:])
    return tuple(args)


def cmd_tools(args: argparse.Namespace) -> int:
    from dataclasses import asdict

    from liquidbiopsy_agent.methods import (
        external_tool_status,
        bootstrap_external_tools,
        install_external_tool,
        list_external_tool_statuses,
        run_external_tool_command,
        smoke_external_tool,
        write_external_tool_status_report,
    )

    action = args.tools_action or "status"
    if action == "status":
        if args.output_dir:
            report = write_external_tool_status_report(args.output_dir)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        payload = asdict(external_tool_status(args.tool)) if args.tool else [asdict(item) for item in list_external_tool_statuses()]
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        statuses = payload if isinstance(payload, list) else [payload]
        print("Liquid-biopsy external tool status:")
        for item in statuses:
            missing = ", ".join(item.get("missing") or []) or "none"
            auto = "auto-installable" if item.get("auto_installable") else "manual"
            print(
                f"- {item['key']} ({item['title']}): installed={item['installed']} ready={item['ready']} "
                f"[{item['runtime_kind']}, {auto}] missing={missing}"
            )
            reason = item.get("cannot_auto_install_reason")
            if reason:
                print(f"  reason: {reason}")
            if item.get("reimplementation_candidate"):
                print("  reimplementation candidate: yes")
            if item.get("compatibility_proxy_cli"):
                print(f"  internal compatibility proxy: {item['compatibility_proxy_cli']}")
        return 0
    if action == "install":
        if args.all:
            result = bootstrap_external_tools(
                profile=args.profile,
                execute=args.execute,
                timeout=args.timeout,
                smoke=not args.skip_smoke,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if not args.tool:
            print("Provide a tool key or use --all. Example: liquid-agent tools install purecn --execute", file=sys.stderr)
            return 1
        result = install_external_tool(args.tool, execute=args.execute, timeout=args.timeout)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("installable") or not args.execute else 1
    if action == "bootstrap":
        result = bootstrap_external_tools(
            profile=args.profile,
            execute=args.execute,
            timeout=args.timeout,
            smoke=not args.skip_smoke,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if action == "smoke":
        result = smoke_external_tool(args.tool, timeout=args.timeout)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if action == "run":
        tool_args = _strip_remainder_separator(list(args.tool_args or ()))
        result = run_external_tool_command(args.tool, tool_args, timeout=args.timeout)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        rc = ((result.get("result") or {}).get("returncode") if result.get("executed") else 0)
        return int(rc or 0)
    print(f"Unknown tools action: {action}", file=sys.stderr)
    return 1


def cmd_llm_status(args: argparse.Namespace) -> int:
    from liquidbiopsy_agent.agent.llm import LLMClient

    client = LLMClient(
        provider=args.llm_provider,
        model=args.llm_model,
        base_url=args.llm_base_url,
        model_path=args.llm_model_path,
    )
    print(json.dumps(client.status(), ensure_ascii=False, indent=2))
    return 0


def _prompt_with_default(prompt: str, default: str) -> str:
    raw = input(f"{prompt} [{default}]> ").strip()
    return raw or default


def _print_provider_brief(provider_meta: dict) -> None:
    print()
    print(f"Provider: {provider_meta.get('provider')} ({provider_meta.get('label')})")
    if provider_meta.get("aliases"):
        print(f"Aliases: {', '.join(provider_meta['aliases'])}")
    if provider_meta.get("default_model"):
        print(f"Default model: {provider_meta['default_model']}")
    if provider_meta.get("base_url"):
        print(f"Base URL: {provider_meta['base_url']}")
    if provider_meta.get("api_key_envs"):
        print(f"API key envs: {', '.join(provider_meta['api_key_envs'])}")
    if provider_meta.get("suggested_models"):
        print(f"Suggested models: {', '.join(provider_meta['suggested_models'])}")
    if provider_meta.get("notes"):
        print(f"Notes: {provider_meta['notes']}")
    print()


def cmd_llm_configure(args: argparse.Namespace) -> int:
    from liquidbiopsy_agent.agent.llm import (
        LLMClient,
        build_llm_settings_payload,
        clear_saved_llm_settings,
        delete_saved_provider_settings,
        describe_llm_provider,
        get_saved_provider_settings,
        get_saved_llm_config_path,
        get_supported_llm_provider_catalog,
        load_saved_llm_settings,
        save_llm_settings,
    )

    if args.clear:
        path = clear_saved_llm_settings()
        print(f"Cleared saved LLM config: {path}")
        return 0

    if args.delete_provider:
        path = delete_saved_provider_settings(args.delete_provider)
        print(f"Deleted saved LLM provider '{args.delete_provider}' from: {path}")
        return 0

    saved = load_saved_llm_settings()

    if args.list_keys:
        providers = saved.get("providers") if isinstance(saved.get("providers"), dict) else {}
        print(f"Saved LLM config: {get_saved_llm_config_path()}")
        print(f"Active provider: {saved.get('active_provider')}")
        if not providers:
            print("No provider keys are saved.")
            return 0
        for provider, entry in providers.items():
            if not isinstance(entry, dict):
                continue
            configured = "key saved" if entry.get("api_key") else "no key saved"
            model = str(entry.get("model") or "").strip()
            suffix = f" | model: {model}" if model else ""
            print(f"- {provider}: {configured}{suffix}")
        return 0

    interactive = sys.stdin.isatty()

    provider = args.llm_provider or str(saved.get("active_provider", "openai"))
    saved_provider = get_saved_provider_settings(provider)
    model = args.llm_model or str(saved_provider.get("model", ""))
    base_url = args.llm_base_url or str(saved_provider.get("base_url", ""))
    model_path = args.llm_model_path or str(saved_provider.get("model_path", ""))
    api_key = args.api_key or ""
    save_api_key = bool(args.save_api_key or args.api_key)

    if interactive:
        from liquidbiopsy_agent.agent.llm import get_llm_model_choices
        print(f"{provider} models:")
        print(describe_llm_provider(provider)["notes"])
        for choice in get_llm_model_choices(provider):
            print(f"  {choice['model']}: {choice['label']} ({choice['resolved_model']})")
        model = _prompt_with_default("Model ID (auto uses the provider default)", model or "auto")
        if provider != "local" and (args.prompt_api_key or not api_key):
            entered = getpass(f"{provider} API key (leave blank to keep the current key)> ").strip()
            if entered:
                api_key = entered
                save_api_key = input("Save this API key locally with owner-only access? [y/N]> ").strip().lower() in {"y", "yes"}

    payload = build_llm_settings_payload(
        provider=provider,
        model=model,
        base_url=base_url,
        model_path=model_path,
        api_key=api_key if save_api_key else "",
    )
    path = save_llm_settings(payload)
    client = LLMClient(provider=provider)
    print(f"Saved LLM config: {path}")
    print(json.dumps(client.status(), ensure_ascii=False, indent=2))
    _print_provider_brief(describe_llm_provider(client.status()["provider"]))
    if api_key and not save_api_key:
        print("API key was not saved locally; configure it via environment variables or --prompt-llm-api-key when running the agent.")
    return 0


def _format_size(size_bytes: Any) -> str:
    try:
        value = float(size_bytes)
    except (TypeError, ValueError):
        return ""
    units = ("B", "KB", "MB", "GB")
    for unit in units:
        if value < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _artifact_kind(name: str, mime: str = "") -> str:
    suffix = Path(name).suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".svg"}:
        return "figure"
    if suffix in {".csv", ".tsv", ".parquet"}:
        return "table"
    if suffix in {".md", ".txt"}:
        return "report"
    if suffix == ".json":
        return "json"
    if mime.startswith("image/"):
        return "figure"
    return suffix.lstrip(".") or "file"


def cmd_results(args: argparse.Namespace) -> int:
    from datetime import datetime

    from liquidbiopsy_agent.web.output_browser import collect_results

    dataset_path = (args.input_path or args.path or "").strip()
    if not dataset_path:
        print("Usage: liquid-agent results <dataset_folder> or liquid-agent results --input <dataset_folder>", file=sys.stderr)
        return 1

    payload = collect_results(dataset_path=dataset_path)
    artifacts = list(payload.get("artifacts") or [])
    limit = max(0, int(getattr(args, "limit", 30) or 30))

    ask_index = getattr(args, "ask", None)
    if ask_index is not None:
        if getattr(args, "json", False):
            print("--ask cannot be combined with --json; run without --json to get Markdown interpretation.", file=sys.stderr)
            return 1
        if not artifacts:
            print("No generated agent result artifacts found yet.", file=sys.stderr)
            return 1
        from liquidbiopsy_agent.shell import ShellState, _ask_about_result_artifact, _build_console

        state = ShellState(
            active_path=dataset_path,
            llm_provider=getattr(args, "llm_provider", None),
            llm_model=getattr(args, "llm_model", None),
            llm_base_url=getattr(args, "llm_base_url", None),
            llm_model_path=getattr(args, "llm_model_path", None),
        )
        console = _build_console() if sys.stdout.isatty() else None
        _ask_about_result_artifact(console, state, int(ask_index), str(getattr(args, "question", "") or ""))
        return 0

    if getattr(args, "json", False):
        if limit and len(artifacts) > limit:
            payload = dict(payload)
            payload["artifacts"] = artifacts[:limit]
            payload["artifact_count"] = len(artifacts)
            payload["truncated"] = True
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return 0

    if not artifacts:
        print(f"Dataset: {payload.get('dataset_resolved')}")
        print(f"Analysis root: {payload.get('analysis_root')}")
        print(f"Visualisation root: {payload.get('visualisation_root')}")
        print("No generated agent result artifacts found yet.")
        return 0
    shown = artifacts[:limit] if limit else artifacts
    if sys.stdout.isatty():
        try:
            from rich.console import Console
            from rich.table import Table
        except Exception:
            pass
        else:
            console = Console(highlight=False)
            table = Table(title="Liquid Agent Results")
            table.add_column("#", justify="right", no_wrap=True)
            table.add_column("Name", overflow="fold")
            table.add_column("Kind", no_wrap=True)
            table.add_column("Size", no_wrap=True)
            table.add_column("Modified", no_wrap=True)
            table.add_column("Path", overflow="fold")
            for idx, item in enumerate(shown, start=1):
                try:
                    modified = datetime.fromtimestamp(float(item.get("modified_time") or 0)).strftime("%Y-%m-%d %H:%M")
                except Exception:
                    modified = ""
                table.add_row(
                    str(idx),
                    str(item.get("name") or ""),
                    _artifact_kind(str(item.get("name") or ""), str(item.get("mime") or "")),
                    _format_size(item.get("size_bytes")),
                    modified,
                    str(item.get("path") or ""),
                )
            console.print(f"Dataset: {payload.get('dataset_resolved')}")
            console.print(f"Analysis root: {payload.get('analysis_root')}")
            console.print(f"Visualisation root: {payload.get('visualisation_root')}")
            console.print(f"Artifacts: {len(artifacts)}" + (f" (showing {len(shown)})" if len(shown) != len(artifacts) else ""))
            console.print(table)
            return 0

    print(f"Dataset: {payload.get('dataset_resolved')}")
    print(f"Analysis root: {payload.get('analysis_root')}")
    print(f"Visualisation root: {payload.get('visualisation_root')}")
    print(f"Artifacts: {len(artifacts)}" + (f" (showing {len(shown)})" if len(shown) != len(artifacts) else ""))
    for idx, item in enumerate(shown, start=1):
        modified = ""
        try:
            modified = datetime.fromtimestamp(float(item.get("modified_time") or 0)).strftime("%Y-%m-%d %H:%M")
        except Exception:
            modified = ""
        kind = _artifact_kind(str(item.get("name") or ""), str(item.get("mime") or ""))
        size = _format_size(item.get("size_bytes"))
        meta = " · ".join(part for part in (kind, size, modified) if part)
        print(f"{idx:>2}. {item.get('name')} [{meta}]")
        print(f"    {item.get('path')}")
    return 0


def cmd_shell(args: argparse.Namespace) -> int:
    from liquidbiopsy_agent.shell import run_liquid_agent_shell

    return run_liquid_agent_shell(
        input_path=args.input,
        mode=args.mode,
        fasta_path=args.fasta_path,
        llm_provider=args.llm_provider,
        llm_model=args.llm_model,
        llm_base_url=args.llm_base_url,
        llm_model_path=args.llm_model_path,
    )


def main() -> None:
    from liquidbiopsy_agent.resources import is_packaged
    if is_packaged() and len(sys.argv) > 1 and sys.argv[1] in {"update", "uninstall"}:
        from liquidbiopsy_agent.packaged import main as packaged_main
        sys.exit(packaged_main(sys.argv[1:]))
    if len(sys.argv) > 1 and sys.argv[1] == "uninstall":
        from liquidbiopsy_agent.install_lifecycle import main as uninstall_main
        sys.exit(uninstall_main(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "update":
        from liquidbiopsy_agent.update import main as update_main
        sys.exit(update_main(sys.argv[2:]))
    from liquidbiopsy_agent.user_storage import initialize
    initialize()
    if len(sys.argv) > 1 and sys.argv[1] == "local-models":
        from liquidbiopsy_agent.local_setup import main as local_main
        sys.exit(local_main(sys.argv[2:]))
    args = parse_args()
    if args.command == "assay":
        from liquidbiopsy_agent.analysis.assay_tables import run_assay_table
        try:
            print(json.dumps(run_assay_table(args.manifest, args.output, differential=args.differential), indent=2))
        except (ValueError, OSError, ImportError) as exc:
            print(f"Assay analysis could not run: {exc}", file=sys.stderr)
            sys.exit(1)
        sys.exit(0)
    if not args.command:
        if sys.stdin.isatty() and sys.stdout.isatty():
            from liquidbiopsy_agent.shell import run_liquid_agent_shell

            sys.exit(run_liquid_agent_shell())
        print("No command provided", file=sys.stderr)
        sys.exit(1)
    if args.command == "shell":
        sys.exit(cmd_shell(args))
    if args.command == "run":
        sys.exit(cmd_run(args))
    if args.command == "status":
        sys.exit(cmd_status(args))
    if args.command == "resume":
        sys.exit(cmd_resume(args))
    if args.command == "clean-cache":
        sys.exit(cmd_clean(args))
    if args.command == "blood-agent":
        sys.exit(cmd_blood_agent(args))
    if args.command == "assistant":
        sys.exit(cmd_assistant(args))
    if args.command == "methods":
        sys.exit(cmd_methods(args))
    if args.command == "results":
        sys.exit(cmd_results(args))
    if args.command == "demo-check":
        sys.exit(cmd_demo_check(args))
    if args.command == "skills":
        sys.exit(cmd_skills(args))
    if args.command == "copywriter-proxy":
        sys.exit(cmd_copywriter_proxy(args))
    if args.command == "tools":
        sys.exit(cmd_tools(args))
    if args.command == "llm-status":
        sys.exit(cmd_llm_status(args))
    if args.command == "llm-configure":
        sys.exit(cmd_llm_configure(args))


if __name__ == "__main__":
    main()

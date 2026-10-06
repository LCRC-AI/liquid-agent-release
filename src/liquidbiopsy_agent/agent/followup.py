from __future__ import annotations
from .privacy import summary_prompt

import json
import re
from collections.abc import Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from .llm import LLMClient
from .skills import get_skill_context, refresh_skill_cache
from liquidbiopsy_agent.resources import application_root


def _repo_root() -> Path:
    return application_root()


def _iter_project_doc_sources() -> list[tuple[str, Path]]:
    repo = _repo_root()
    sources: list[tuple[str, Path]] = []
    preferred = [
        ("Full README", repo / "README.full.md"),
        ("README", repo / "README.md"),
        ("Scripts Guide", repo / "scripts" / "README.md"),
    ]
    for label, path in preferred:
        if path.exists():
            sources.append((label, path))
    docs_root = repo / "docs"
    if docs_root.exists():
        for path in sorted(docs_root.rglob("*.md")):
            sources.append((f"Docs/{path.relative_to(docs_root)}", path))
    return sources


def _clean_markdown_excerpt(text: str, *, limit: int = 320) -> str:
    lines: list[str] = []
    in_code_block = False
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if line.strip().startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block or not line.strip():
            continue
        if line.strip().startswith("<") and line.strip().endswith(">"):
            continue
        compact = re.sub(r"\s+", " ", line.strip())
        lines.append(compact)
    if not lines:
        return ""
    kept: list[str] = []
    total = 0
    for line in lines:
        projected = total + len(line) + (1 if kept else 0)
        if projected > limit:
            break
        kept.append(line)
        total = projected
    excerpt = "\n".join(kept).strip()
    if len(kept) < len(lines):
        excerpt += "\n..."
    return excerpt


@lru_cache(maxsize=1)
def _load_doc_summaries() -> tuple[tuple[str, str], ...]:
    summaries: list[tuple[str, str]] = []
    for title, path in _iter_project_doc_sources():
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        summary = _clean_markdown_excerpt(text, limit=280)
        if summary:
            summaries.append((title, summary))
    return tuple(summaries)


def get_project_docs_overview(*, limit: int = 4000) -> str:
    parts: list[str] = []
    total = 0
    for title, summary in _load_doc_summaries():
        block = f"{title}\n{summary}"
        projected = total + len(block) + (2 if parts else 0)
        if projected > limit:
            break
        parts.append(block)
        total = projected
    skill_context = get_skill_context(limit=min(1600, max(600, limit // 3)))
    if skill_context:
        block = f"Professional Skill Context\n{skill_context}"
        projected = total + len(block) + (2 if parts else 0)
        if projected <= limit:
            parts.append(block)
    return "\n\n".join(parts) if parts else "No project documentation overview is available."


def refresh_project_docs_cache() -> None:
    _load_doc_summaries.cache_clear()
    refresh_skill_cache()


def _summary_digest(summary: Any, *, limit: int = 3000) -> str:
    try:
        text = json.dumps(summary, ensure_ascii=False, indent=2, default=str)
    except Exception:
        text = str(summary)
    text = text.strip()
    if len(text) > limit:
        return text[:limit] + "\n..."
    return text


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _as_sequence(value: Any) -> list[Any]:
    if isinstance(value, (str, bytes, bytearray)) or value is None:
        return []
    if isinstance(value, Sequence):
        return list(value)
    return []


def _find_first_value(summary: Any, candidate_keys: set[str]) -> Any:
    if isinstance(summary, Mapping):
        for key, value in summary.items():
            if str(key) in candidate_keys and value not in (None, "", [], {}):
                return value
        for value in summary.values():
            found = _find_first_value(value, candidate_keys)
            if found not in (None, "", [], {}):
                return found
    elif isinstance(summary, Sequence) and not isinstance(summary, (str, bytes, bytearray)):
        for item in summary:
            found = _find_first_value(item, candidate_keys)
            if found not in (None, "", [], {}):
                return found
    return None


def _count_path_like_items(summary: Any) -> int:
    count = 0
    if isinstance(summary, Mapping):
        for value in summary.values():
            count += _count_path_like_items(value)
    elif isinstance(summary, Sequence) and not isinstance(summary, (str, bytes, bytearray)):
        for item in summary:
            count += _count_path_like_items(item)
    elif isinstance(summary, str):
        lowered = summary.lower()
        if "/" in summary and any(
            lowered.endswith(suffix)
            for suffix in (
                ".json",
                ".csv",
                ".tsv",
                ".parquet",
                ".png",
                ".jpg",
                ".jpeg",
                ".svg",
                ".pt",
                ".html",
                ".pdf",
                ".bed",
                ".bed.gz",
                ".vcf",
                ".vcf.gz",
            )
        ):
            count += 1
    return count


def _collect_module_names(task_key: str, summary: dict[str, Any] | None) -> list[str]:
    if not isinstance(summary, dict):
        return []
    modules: list[str] = []
    for key in ("analysis_modules", "visualisation_modules", "visualization_modules", "modules"):
        value = summary.get(key)
        if isinstance(value, Mapping):
            modules.extend(str(name) for name in value.keys())
        elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
            modules.extend(str(name) for name in value if str(name).strip())
    if modules:
        seen: set[str] = set()
        deduped: list[str] = []
        for name in modules:
            if name not in seen:
                deduped.append(name)
                seen.add(name)
        return deduped
    if task_key == "cfdna_analysis":
        return ["feature_space", "fragmentomics", "methylation_proxy", "cnv"]
    if task_key == "cfdna_visualization":
        return ["feature_space", "fragmentomics", "methylation_proxy", "cnv"]
    if task_key == "cfdna_raw_signal_analysis":
        raw_modules = _as_mapping(summary.get("modules"))
        return [str(name) for name in raw_modules.keys()]
    if task_key == "cfdna_raw_signal_visualization":
        raw_modules = _as_mapping(summary.get("modules"))
        return [str(name) for name in raw_modules.keys()]
    return []


def extract_result_facts(
    *,
    task_key: str,
    summary: dict[str, Any] | None,
    active_path: str | None = None,
) -> dict[str, Any]:
    payload = summary if isinstance(summary, dict) else {}
    status_counts = _as_mapping(payload.get("status_counts"))
    if not status_counts:
        status_counts = _as_mapping(payload.get("totals"))
    facts: dict[str, Any] = {
        "task_key": task_key,
        "active_path": active_path or "",
        "output_dir": str(payload.get("output_dir") or ""),
        "modules": _collect_module_names(task_key, payload),
        "files_processed": payload.get("files_processed"),
        "samples_processed": payload.get("samples_processed"),
        "sample_count": payload.get("sample_count"),
        "status_counts": dict(status_counts) if status_counts else {},
        "auto_recovery_attempts": len(_as_sequence(_as_mapping(payload.get("auto_recovery")).get("attempts"))),
        "summary_json": str(payload.get("summary_json") or ""),
        "artifact_count": _count_path_like_items(payload),
    }
    report_path = _find_first_value(payload, {"report_path", "report_html", "index_html"})
    if report_path:
        facts["report_path"] = str(report_path)
    feature_store_dir = _find_first_value(payload, {"feature_store_dir", "features_dir", "output_features_dir"})
    if feature_store_dir:
        facts["feature_store_dir"] = str(feature_store_dir)
    if task_key == "feature_contrastive":
        enhancer_dir = _find_first_value(payload, {"blood_enhancer_dir", "feature_enhancer_dir"})
        if enhancer_dir:
            facts["blood_enhancer_dir"] = str(enhancer_dir)
    if task_key == "blood_preprocessing":
        selected_profile = payload.get("selected_profile") or payload.get("profile")
        if selected_profile:
            facts["selected_profile"] = str(selected_profile)
    if task_key == "blood_encoding":
        encoder = payload.get("encoder") or _find_first_value(payload, {"encoder", "encoder_key", "model_key"})
        signal = payload.get("signal") or _find_first_value(payload, {"signal", "signal_key"})
        if encoder:
            facts["encoder"] = str(encoder)
        if signal:
            facts["signal"] = str(signal)
    warnings: list[str] = []
    failed_total = 0
    for key, value in facts["status_counts"].items():
        if isinstance(value, (int, float)) and any(token in str(key).lower() for token in ("fail", "error")):
            failed_total += int(value)
    if failed_total:
        warnings.append(f"{failed_total} item(s) were marked failed or errored in the task summary.")
    skipped_total = 0
    for key, value in facts["status_counts"].items():
        if isinstance(value, (int, float)) and "skip" in str(key).lower():
            skipped_total += int(value)
    if skipped_total:
        warnings.append(f"{skipped_total} item(s) were skipped.")
    if facts["auto_recovery_attempts"]:
        warnings.append(f"The task needed {facts['auto_recovery_attempts']} automatic recovery attempt(s) before it completed.")
    facts["warnings"] = warnings
    return facts


def _format_status_counts(status_counts: Mapping[str, Any]) -> str:
    parts = [
        f"{key}={value}"
        for key, value in sorted(status_counts.items())
        if value not in (None, "", [], {})
    ]
    return ", ".join(parts)


def _heuristic_result_interpretation(
    *,
    task_key: str,
    facts: Mapping[str, Any],
) -> str:
    sentences: list[str] = []
    modules = [str(item) for item in _as_sequence(facts.get("modules")) if str(item).strip()]
    output_dir = str(facts.get("output_dir") or "").strip()
    files_processed = facts.get("files_processed")
    samples_processed = facts.get("samples_processed")
    sample_count = facts.get("sample_count")
    status_counts = _as_mapping(facts.get("status_counts"))
    selected_profile = str(facts.get("selected_profile") or "").strip()
    encoder = str(facts.get("encoder") or "").strip()
    signal = str(facts.get("signal") or "").strip()

    if task_key == "blood_preprocessing":
        if selected_profile:
            sentences.append(f"Preprocessing completed with the `{selected_profile}` profile.")
        else:
            sentences.append("Preprocessing completed successfully.")
    elif task_key == "blood_encoding":
        detail = []
        if signal:
            detail.append(signal)
        if encoder:
            detail.append(f"encoder `{encoder}`")
        if detail:
            sentences.append(f"Blood-signal encoding completed for {' with '.join([detail[0], *detail[1:]])}.")
        else:
            sentences.append("Blood-signal encoding completed successfully.")
    elif task_key in {"cfdna_analysis", "cfdna_visualization", "cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization"}:
        if modules:
            sentences.append(f"This run covered the following modules: {', '.join(modules)}.")
        else:
            sentences.append("The cfDNA task completed successfully.")
    elif task_key == "review_results":
        sentences.append("Project review completed and summarized the currently detected outputs.")
    elif task_key == "cohort_pipeline":
        sentences.append("The cohort pipeline completed successfully.")
    else:
        sentences.append("The task completed successfully.")

    count_sentence_parts: list[str] = []
    if isinstance(files_processed, (int, float)):
        count_sentence_parts.append(f"files_processed={int(files_processed)}")
    if isinstance(samples_processed, (int, float)):
        count_sentence_parts.append(f"samples_processed={int(samples_processed)}")
    elif isinstance(sample_count, (int, float)):
        count_sentence_parts.append(f"sample_count={int(sample_count)}")
    if count_sentence_parts:
        sentences.append("Observed workload summary: " + ", ".join(count_sentence_parts) + ".")

    if status_counts:
        sentences.append(f"Status counts were { _format_status_counts(status_counts) }.")

    warnings = [str(item) for item in _as_sequence(facts.get("warnings")) if str(item).strip()]
    if warnings:
        sentences.extend(warnings[:2])

    if output_dir:
        sentences.append(f"Outputs were written under {output_dir}.")

    return " ".join(sentence.strip() for sentence in sentences if sentence.strip())


def build_result_interpretation(
    *,
    task_key: str,
    summary: dict[str, Any] | None,
    llm_client: LLMClient | None,
    active_path: str | None = None,
    goal: str | None = None,
) -> str | None:
    facts = extract_result_facts(task_key=task_key, summary=summary, active_path=active_path)
    heuristic = _heuristic_result_interpretation(task_key=task_key, facts=facts).strip()
    if llm_client is None or not llm_client.enabled:
        return heuristic or None
    prompt = (
        "You are Liquid Agent. Explain the just-completed task result to the user.\n"
        "Requirements:\n"
        "- stay fully grounded in the supplied facts\n"
        "- use natural, direct language\n"
        "- do not use bullets, headings, or a rigid template\n"
        "- do not praise the user or the system\n"
        "- mention notable warnings if they exist\n"
        "- keep it to 2 to 5 sentences\n"
        "- if the result is straightforward, be brief\n"
        "- vary the phrasing naturally; do not sound like a canned report\n"
        f"Task key: {task_key}\n"
        f"User goal: {goal or ''}\n"
        f"Grounded facts:\n{json.dumps(facts, ensure_ascii=False, indent=2, default=str)}\n"
        f"Project docs overview:\n{get_project_docs_overview(limit=2600)}\n"
        f"Fallback grounded interpretation:\n{heuristic}"
    )
    response = (llm_client.complete(summary_prompt(
        "Explain the completed liquid-biopsy task using the local aggregate facts, in two to five natural sentences. Distinguish measured findings from unavailable evidence; never claim to have read records or visually inspected figures.",
        context={"task_key": task_key, "facts": facts}, message=goal or "")) or "").strip()
    if not response:
        return heuristic or None
    compact = re.sub(r"\n{2,}", "\n", response).strip()
    return compact or heuristic or None


def _heuristic_followup_lines(task_key: str, summary: dict[str, Any] | None, active_path: str | None) -> list[str]:
    lines: list[str] = []
    output_dir = None if not isinstance(summary, dict) else summary.get("output_dir")
    if task_key == "blood_preprocessing":
        lines = [
            "Use the preprocessed outputs as the new input for blood-signal encoding.",
            "If this dataset is cfDNA-focused, run standard cfDNA analysis or raw-signal analysis next.",
        ]
    elif task_key == "blood_encoding":
        lines = [
            "Run standard cfDNA analysis or visualisation on the newly generated blood features.",
            "Use metadata labels, when available, to colour feature-space views and quantify group differences.",
        ]
    elif task_key in {"cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization"}:
        lines = [
            "Move on to standard cfDNA analysis/visualisation for cohort-level summaries and feature-space views.",
            "If the raw-signal summaries look acceptable, continue to blood-signal encoding for downstream analysis.",
        ]
    elif task_key in {"cfdna_analysis", "cfdna_visualization"}:
        lines = [
            "Pair the standard analysis with the complementary cfDNA plotting or numeric suite if only one side has been run.",
            "If group structure is visible, follow it with a numeric group-comparison table rather than relying only on the plot.",
        ]
    elif task_key == "cohort_pipeline":
        lines = [
            "Run cfDNA raw-signal or standard cfDNA analysis on the generated cohort outputs.",
            "Use the generated cohort summaries to decide whether fragmentomics, methylation-style, CNV, or variant follow-up is most relevant.",
        ]
    elif task_key == "review_results":
        lines = [
            "Pick the most obvious missing artifact from the review and run that next.",
            "If preprocessing or encoding is still missing, fix that before moving deeper into downstream analysis.",
        ]
    else:
        lines = [
            "Inspect the generated outputs and choose the next downstream task that consumes them directly.",
            "If the next task is unclear, run a project review so the assistant can summarize missing and available liquid-biopsy outputs.",
        ]
    if output_dir:
        lines.append(f"Verify the outputs under: {output_dir}")
    elif active_path:
        lines.append(f"Use the current dataset path as the base for the next task: {active_path}")
    return lines[:3]


def _parse_bullet_lines(text: str | None) -> list[str]:
    if not text:
        return []
    lines: list[str] = []
    for raw in str(text).splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        stripped = re.sub(r"^[\-\*\d\.\)\s]+", "", stripped).strip()
        if stripped:
            lines.append(stripped)
    return lines[:4]


def build_followup_advice(
    *,
    task_key: str,
    summary: dict[str, Any] | None,
    llm_client: LLMClient | None,
    active_path: str | None = None,
    goal: str | None = None,
) -> list[str]:
    heuristic = _heuristic_followup_lines(task_key, summary, active_path)
    if llm_client is None or not llm_client.enabled:
        return heuristic
    prompt = (
        "You are Liquid Agent, giving the user the next concrete actions after a task just finished. "
        "Respond in the user's working language when obvious from the goal; otherwise use English. "
        "Return 2 to 4 short bullet points only. Be concrete and workflow-oriented. "
        "Do not repeat generic praise. Use the project docs overview as context for what this project can do next.\n"
        f"Task key: {task_key}\n"
        f"User goal: {goal or ''}\n"
        f"Active path: {active_path or ''}\n"
        f"Execution summary:\n{_summary_digest(summary)}\n"
        f"Project docs overview:\n{get_project_docs_overview(limit=3200)}\n"
        f"Heuristic next-step baseline:\n{json.dumps(heuristic, ensure_ascii=False, default=str)}"
    )
    response = llm_client.complete(summary_prompt(
        "Suggest two to four concrete, result-driven liquid-biopsy follow-up questions. Do not repeat completed tasks or invent results. Describe evidence still needed.",
        context={"task_key": task_key, "summary": summary or {}}, message=goal or ""))
    parsed = _parse_bullet_lines(response)
    return parsed or heuristic

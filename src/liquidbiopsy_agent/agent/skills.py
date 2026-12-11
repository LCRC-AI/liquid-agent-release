from __future__ import annotations
from .privacy import SummaryPrompt, summary_prompt, user_text

import hashlib
import html
import json
import os
import re
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from .llm import LLMClient
from liquidbiopsy_agent.resources import application_root


SKILLS_ROOT_ENV = "LIQUID_BIOPSY_SKILLS_ROOT"
_SUPPORTED_TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".rst", ".csv", ".tsv", ".json", ".html", ".htm", ".xml"}
_SUPPORTED_SOURCE_SUFFIXES = _SUPPORTED_TEXT_SUFFIXES | {".pdf"}
_MAX_SOURCE_CHARS = 180_000
_MAX_FILE_CHARS = 80_000
_SKILL_RANKING_STOP_TERMS = {
    "agent",
    "analysis",
    "biopsy",
    "cfdna",
    "control",
    "data",
    "dataset",
    "liquid",
    "planning",
    "quality",
    "workflow",
}


@dataclass(frozen=True)
class SkillDocument:
    skill_id: str
    title: str
    path: Path
    source: str
    domains: tuple[str, ...]
    summary: str
    body: str
    updated_at: str | None = None


@dataclass(frozen=True)
class SkillWorkflow:
    skill_id: str
    title: str
    path: Path
    source: str
    triggers: tuple[str, ...]
    workflow: tuple[str, ...]
    required_outputs: tuple[str, ...]
    quality_checks: tuple[str, ...]
    task_priorities: tuple[str, ...] = ()
    domains: tuple[str, ...] = ()


def _repo_root() -> Path:
    return application_root()


def get_default_skill_root() -> Path:
    return _repo_root() / "skills"


def get_user_skill_root() -> Path:
    if os.environ.get('LIQUID_AGENT_USER_DATA_DIR'):
        from liquidbiopsy_agent.user_storage import config_root
        return config_root() / 'skills'
    override = os.environ.get(SKILLS_ROOT_ENV, "").strip()
    if override:
        return Path(override).expanduser().resolve()
    from liquidbiopsy_agent.user_storage import config_root
    return config_root() / 'skills'


def ensure_user_skill_root() -> Path:
    root = get_user_skill_root()
    from liquidbiopsy_agent.user_storage import private_directory
    private_directory(root)
    return root


def _slugify(value: str, *, fallback: str = "skill") -> str:
    lowered = value.strip().lower()
    lowered = re.sub(r"[^a-z0-9]+", "-", lowered)
    lowered = re.sub(r"-+", "-", lowered).strip("-")
    return lowered or fallback


def _clean_text(text: str) -> str:
    text = html.unescape(text)
    text = re.sub(r"<script\b[^>]*>.*?</script>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<style\b[^>]*>.*?</style>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _read_pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("PDF ingestion requires the optional dependency `pypdf`; install `liquidbiopsy-agent[skills]`.") from exc
    reader = PdfReader(str(path))
    pages: list[str] = []
    for page in reader.pages[:80]:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            continue
        if sum(len(item) for item in pages) >= _MAX_FILE_CHARS:
            break
    return _clean_text("\n\n".join(pages))


def _read_source_file(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _read_pdf_text(path)
    if suffix not in _SUPPORTED_TEXT_SUFFIXES:
        raise ValueError(f"Unsupported skill source file type: {path.suffix}")
    data = path.read_text(encoding="utf-8", errors="replace")
    return _clean_text(data[:_MAX_FILE_CHARS])


def _read_url_text(url: str) -> tuple[str, str]:
    request = urllib.request.Request(url, headers={"User-Agent": "liquidbiopsy-agent/0.1"})
    with urllib.request.urlopen(request, timeout=30) as response:  # nosec B310 - user-requested source ingestion
        content_type = str(response.headers.get("content-type", "")).lower()
        raw = response.read(8_000_000)
    if "pdf" in content_type or url.lower().split("?")[0].endswith(".pdf"):
        tmp = ensure_user_skill_root() / "_tmp_ingested_source.pdf"
        try:
            tmp.write_bytes(raw)
            return _read_pdf_text(tmp), "url_pdf"
        finally:
            try:
                tmp.unlink()
            except Exception:
                pass
    charset_match = re.search(r"charset=([A-Za-z0-9_.-]+)", content_type)
    encoding = charset_match.group(1) if charset_match else "utf-8"
    return _clean_text(raw.decode(encoding, errors="replace")[:_MAX_SOURCE_CHARS]), "url"


def read_skill_source(source: str | Path) -> tuple[str, list[str], str]:
    raw = str(source).strip()
    if raw.startswith(("http://", "https://")):
        text, source_type = _read_url_text(raw)
        return text, [raw], source_type
    path = Path(raw).expanduser().resolve()
    if path.is_dir():
        chunks: list[str] = []
        sources: list[str] = []
        for child in sorted(path.rglob("*")):
            if not child.is_file() or child.suffix.lower() not in _SUPPORTED_SOURCE_SUFFIXES:
                continue
            try:
                text = _read_source_file(child)
            except Exception:
                continue
            if not text:
                continue
            sources.append(str(child))
            chunks.append(f"# Source: {child.name}\n\n{text}")
            if sum(len(item) for item in chunks) >= _MAX_SOURCE_CHARS:
                break
        if not chunks:
            raise ValueError(f"No supported text, markdown, HTML, JSON, CSV, TSV, XML, or PDF sources found under: {path}")
        return "\n\n".join(chunks)[:_MAX_SOURCE_CHARS], sources, "directory"
    if not path.exists():
        raise FileNotFoundError(f"Skill source not found: {path}")
    text = _read_source_file(path)
    return text[:_MAX_SOURCE_CHARS], [str(path)], "file"


def _frontmatter_value(text: str, key: str) -> str | None:
    data = _frontmatter_dict(text)
    value = data.get(key)
    if value is None and isinstance(data.get("metadata"), dict):
        value = data["metadata"].get(key)
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    return str(value).strip().strip("'\"")


def _frontmatter_list(text: str, key: str) -> tuple[str, ...]:
    data = _frontmatter_dict(text)
    raw_value = data.get(key)
    if raw_value is None and isinstance(data.get("metadata"), dict):
        raw_value = data["metadata"].get(key)
    if isinstance(raw_value, (list, tuple)):
        return tuple(str(item).strip() for item in raw_value if str(item).strip())
    value = _frontmatter_value(text, key)
    if not value:
        return ()
    if value.startswith("[") and value.endswith("]"):
        return tuple(item.strip().strip("'\"") for item in value[1:-1].split(",") if item.strip())
    return tuple(item.strip() for item in value.split(",") if item.strip())


def _frontmatter_dict(text: str) -> dict[str, Any]:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    front = text[3:end]
    try:
        parsed = yaml.safe_load(front) or {}
    except Exception:
        parsed = {}
    return parsed if isinstance(parsed, dict) else {}


def _strip_frontmatter(text: str) -> str:
    if not text.startswith("---"):
        return text.strip()
    end = text.find("\n---", 3)
    return text[end + 4 :].strip() if end >= 0 else text.strip()


def _first_heading(text: str, fallback: str) -> str:
    match = re.search(r"^#\s+(.+)$", text, flags=re.M)
    return match.group(1).strip() if match else fallback


def _first_paragraph(text: str, *, limit: int = 360) -> str:
    body = _strip_frontmatter(text)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip() and not p.strip().startswith("#")]
    if not paragraphs:
        return ""
    compact = re.sub(r"\s+", " ", paragraphs[0])
    return compact[:limit].rstrip()


def _load_skill_document(path: Path, *, source: str) -> SkillDocument | None:
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return None
    body = _strip_frontmatter(text)
    parent_id = path.parent.name if path.name == "SKILL.md" else path.stem
    skill_id = _frontmatter_value(text, "skill_id") or _frontmatter_value(text, "name") or _slugify(parent_id)
    title = _frontmatter_value(text, "title") or _first_heading(body, skill_id.replace("-", " ").title())
    domains = _frontmatter_list(text, "domains")
    updated_at = _frontmatter_value(text, "updated_at")
    summary = _frontmatter_value(text, "summary") or _frontmatter_value(text, "description") or _first_paragraph(body)
    return SkillDocument(
        skill_id=_slugify(skill_id),
        title=title,
        path=path,
        source=source,
        domains=domains,
        summary=summary,
        body=body,
        updated_at=updated_at,
    )


def list_skill_documents(*, include_user: bool = True, include_defaults: bool = True) -> list[SkillDocument]:
    docs: list[SkillDocument] = []
    if include_defaults:
        for root in (get_default_skill_root(), _repo_root() / "docs" / "skills"):
            if root.exists():
                for path in _iter_skill_files(root, include_legacy_md=True):
                    if path.is_relative_to(get_default_skill_root() / "user"):
                        continue
                    doc = _load_skill_document(path, source="default")
                    if doc:
                        docs.append(doc)
    if include_user:
        root = get_user_skill_root()
        if root.exists():
            for path in _iter_skill_files(root, include_legacy_md=False):
                doc = _load_skill_document(path, source="user")
                if doc:
                    docs.append(doc)
    seen: set[str] = set()
    unique: list[SkillDocument] = []
    for doc in docs:
        key = f"{doc.source}:{doc.skill_id}"
        if key in seen:
            continue
        seen.add(key)
        unique.append(doc)
    return unique


def _load_skill_workflow(path: Path, *, source: str) -> SkillWorkflow | None:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None

    def _tuple(name: str) -> tuple[str, ...]:
        value = payload.get(name) or ()
        if isinstance(value, str):
            return (value,)
        if isinstance(value, (list, tuple)):
            return tuple(str(item).strip() for item in value if str(item).strip())
        return ()

    skill_id = _slugify(str(payload.get("skill_id") or path.parent.name))
    return SkillWorkflow(
        skill_id=skill_id,
        title=str(payload.get("title") or skill_id.replace("-", " ").title()).strip(),
        path=path,
        source=source,
        triggers=_tuple("triggers"),
        workflow=_tuple("workflow"),
        required_outputs=_tuple("required_outputs"),
        quality_checks=_tuple("quality_checks"),
        task_priorities=_tuple("task_priorities"),
        domains=_tuple("domains"),
    )


def list_skill_workflows(*, include_user: bool = True, include_defaults: bool = True) -> list[SkillWorkflow]:
    workflows: list[SkillWorkflow] = []
    roots: list[tuple[Path, str]] = []
    if include_defaults:
        roots.append((get_default_skill_root(), "default"))
    if include_user:
        roots.append((get_user_skill_root(), "user"))
    for root, source in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("workflow.yaml")) + sorted(root.rglob("workflow.yml")):
            if source == "default" and path.is_relative_to(get_default_skill_root() / "user"):
                continue
            workflow = _load_skill_workflow(path, source=source)
            if workflow is not None:
                workflows.append(workflow)
    seen: set[str] = set()
    unique: list[SkillWorkflow] = []
    for workflow in workflows:
        key = f"{workflow.source}:{workflow.skill_id}"
        if key in seen:
            continue
        seen.add(key)
        unique.append(workflow)
    return unique


def _workflow_match_score(workflow: SkillWorkflow, terms: set[str], query: str) -> int:
    haystack = " ".join(
        [
            workflow.skill_id,
            workflow.title,
            " ".join(workflow.domains),
            " ".join(workflow.triggers),
            " ".join(workflow.workflow),
            " ".join(workflow.required_outputs),
        ]
    ).lower()
    score = 0
    for term in terms:
        if len(term) > 2 and term in haystack:
            score += 2 if term in workflow.skill_id or term in workflow.title.lower() else 1
    lowered_query = query.lower()
    for trigger in workflow.triggers:
        trigger_terms = [item for item in re.findall(r"[a-zA-Z0-9_+-]+", trigger.lower()) if len(item) > 3]
        if trigger_terms and any(term in lowered_query for term in trigger_terms):
            score += 2
    if score and workflow.source == "user":
        score += 20
    elif score and workflow.source == "default":
        score += 1
    return score


def match_skill_workflows(*, query: str = "", limit: int = 4) -> list[SkillWorkflow]:
    workflows = list_skill_workflows()
    if not workflows:
        return []
    terms = set(re.findall(r"[a-zA-Z0-9_+-]+", query.lower()))
    scored = [(workflow, _workflow_match_score(workflow, terms, query)) for workflow in workflows]
    positive = [(workflow, score) for workflow, score in scored if score > 0]
    ranked = sorted(positive or scored, key=lambda item: (-item[1], item[0].source, item[0].title))
    return [workflow for workflow, _score in ranked[: max(0, limit)]]


def explain_skill_workflow_matches(*, query: str = "", limit: int = 4) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for workflow in match_skill_workflows(query=query, limit=limit):
        out.append(
            {
                "skill_id": workflow.skill_id,
                "title": workflow.title,
                "source": workflow.source,
                "path": str(workflow.path),
                "domains": list(workflow.domains),
                "triggers": list(workflow.triggers),
                "workflow": list(workflow.workflow),
                "required_outputs": list(workflow.required_outputs),
                "quality_checks": list(workflow.quality_checks),
                "task_priorities": list(workflow.task_priorities),
            }
        )
    return out


def list_skills(*, include_user: bool = True, include_defaults: bool = True) -> list[SkillDocument]:
    """Backward-compatible alias for public Python API examples."""
    return list_skill_documents(include_user=include_user, include_defaults=include_defaults)


def _iter_skill_files(root: Path, *, include_legacy_md: bool = True) -> list[Path]:
    standard = sorted(root.rglob("SKILL.md"))
    if not include_legacy_md:
        return standard
    legacy = sorted(path for path in root.glob("*.md") if path.name != "README.md")
    return standard + legacy


def read_skill_document(skill_id: str) -> SkillDocument | None:
    wanted = _slugify(skill_id)
    for doc in list_skill_documents():
        if _slugify(doc.skill_id) == wanted or _slugify(doc.title) == wanted:
            return doc
    return None


def _score_skill(doc: SkillDocument, terms: set[str]) -> int:
    active_terms = {term for term in terms if len(term) > 2 and term not in _SKILL_RANKING_STOP_TERMS}
    if not active_terms:
        active_terms = {term for term in terms if len(term) > 2}
    haystack = f"{doc.skill_id} {doc.title} {' '.join(doc.domains)} {doc.summary} {doc.body[:4000]}".lower()
    score = 0
    for term in active_terms:
        if term and term in haystack:
            score += 3 if term in doc.title.lower() or term in doc.skill_id.lower() else 1
    if score and doc.source == "user":
        score += 30
    if score and doc.source == "default":
        score += 1
    return score


def get_skill_context(*, query: str = "", limit: int = 4000, max_docs: int = 6, include_user: bool = False) -> str:
    docs = list_skill_documents()
    if not include_user:
        docs = [doc for doc in docs if doc.source == "default"]
    if not docs:
        return ""
    terms = set(re.findall(r"[a-zA-Z0-9_+-]+", query.lower()))
    if terms:
        scored = [(doc, _score_skill(doc, terms)) for doc in docs]
        positive = [(doc, score) for doc, score in scored if score > 0]
        ranked = [doc for doc, _score in sorted(positive or scored, key=lambda item: (-item[1], item[0].source, item[0].title))]
    else:
        ranked = sorted(docs, key=lambda doc: (0 if doc.source == "default" else 1, doc.title))
    blocks: list[str] = []
    total = 0
    for doc in ranked:
        excerpt = _clean_text(doc.body)
        if len(excerpt) > 900:
            excerpt = excerpt[:900].rstrip() + "\n..."
        block = "\n".join(
            [
                f"Skill: {doc.title} [{doc.skill_id}; {doc.source}]",
                f"Domains: {', '.join(doc.domains) if doc.domains else 'general'}",
                f"Summary: {doc.summary}",
                excerpt,
            ]
        )
        projected = total + len(block) + (2 if blocks else 0)
        if projected > limit or len(blocks) >= max_docs:
            if not blocks and len(block) > limit:
                head = "\n".join(
                    [
                        f"Skill: {doc.title} [{doc.skill_id}; {doc.source}]",
                        f"Domains: {', '.join(doc.domains) if doc.domains else 'general'}",
                        f"Summary: {doc.summary}",
                    ]
                )
                remaining = max(0, limit - len(head) - 8)
                if remaining:
                    blocks.append(head + "\n" + excerpt[:remaining].rstrip() + "\n...")
            break
        blocks.append(block)
        total = projected
    return "\n\n".join(blocks)


def refresh_skill_cache() -> None:
    # Placeholder for future indexed retrieval. Current reads are file-backed and fresh.
    return None


def _heuristic_skill_doc(
    *,
    title: str,
    source_text: str,
    sources: list[str],
    domains: list[str],
    source_type: str,
) -> str:
    cleaned = _clean_text(source_text)
    sentences = re.split(r"(?<=[.!?])\s+", cleaned)
    high_value = [
        sentence.strip()
        for sentence in sentences
        if any(
            token in sentence.lower()
            for token in (
                "cfdna",
                "cell-free dna",
                "fragment",
                "methyl",
                "copy number",
                "variant",
                "ctdna",
                "cancer",
                "genomic",
                "liquid biopsy",
            )
        )
    ][:12]
    if not high_value:
        high_value = sentences[:8]
    source_lines = "\n".join(f"- {item}" for item in sources[:20])
    evidence_lines = "\n".join(f"- {item}" for item in high_value if item)
    return f"""# {title}

## Scope

This skill was distilled from {source_type} material for use inside Liquid Agent's liquid-biopsy reasoning layer.

## Practical Heuristics

{evidence_lines or '- Treat this source as background context until a human reviews and sharpens the extracted heuristics.'}

## Red Flags

- Check assay type before choosing a workflow; methylation, fragmentomics, copy-number, and variant signals are not interchangeable.
- Do not infer clinical conclusions from exploratory plots without cohort metadata, quality control, and appropriate validation.

## Liquid Agent Workflow Implications

- Prefer preprocessing and raw-signal inspection before model-based interpretation when the input assay is unfamiliar.
- Use generated analysis summaries and figures as evidence for follow-up planning, not as standalone clinical claims.

## Sources

{source_lines}
"""


def _llm_skill_doc(
    *,
    title: str,
    source_text: str,
    sources: list[str],
    domains: list[str],
    source_type: str,
    llm_client: LLMClient,
) -> str | None:
    if not llm_client.enabled:
        return None
    prompt = (
        "Distill the supplied biomedical source material into a reusable Liquid Agent professional skill document.\n"
        "Audience: a liquid-biopsy analysis agent supporting genetics, genomics, biology, and cancer research workflows.\n"
        "Requirements:\n"
        "- write Markdown only\n"
        "- do not invent claims beyond the supplied material\n"
        "- keep it practical for workflow planning, QC, interpretation, and follow-up analysis\n"
        "- include sections exactly named: Scope, When To Use, Practical Heuristics, Red Flags, Liquid Agent Workflow Implications, Evidence Notes, Sources\n"
        "- keep it concise enough to fit into future LLM context\n"
        f"Requested title: {title}\n"
        f"Domains: {', '.join(domains) if domains else 'liquid biopsy, genetics, genomics, cancer research'}\n"
        f"Source type: {source_type}\n"
        f"Sources: {json.dumps(sources[:20], ensure_ascii=False)}\n"
        f"Source material:\n{source_text[:60_000]}"
    )
    # Public materials explicitly retrieved by the user are knowledge, not
    # dataset records. Local source documents are distilled locally, never sent.
    if source_type not in {"url", "url_pdf"}:
        return None
    response = _clean_distilled_skill_note(llm_client.complete(SummaryPrompt(prompt)) or "")
    if not response or len(response) < 200:
        return None
    return response


def _write_skill_file(
    *,
    skill_id: str,
    title: str,
    domains: list[str],
    source_type: str,
    sources: list[str],
    body: str,
) -> Path:
    root = ensure_user_skill_root()
    now = datetime.now().isoformat(timespec="seconds")
    digest = hashlib.sha1("\n".join(sources).encode("utf-8")).hexdigest()[:10]
    base_slug = _slugify(skill_id or title)
    slug = base_slug
    skill_dir = root / slug
    if (skill_dir / "SKILL.md").exists():
        existing_sources = _read_skill_reference_sources(skill_dir / "references" / "source-list.md")
        if set(existing_sources) != set(sources):
            slug = f"{base_slug}-{digest}"
            skill_dir = root / slug
    skill_dir.mkdir(parents=True, exist_ok=True)
    reference_dir = skill_dir / "references"
    reference_dir.mkdir(exist_ok=True)
    path = skill_dir / "SKILL.md"
    source_list_path = reference_dir / "source-list.md"
    source_list_path.write_text(
        "# Source List\n\n"
        f"- Source type: {source_type}\n"
        f"- Created at: {now}\n\n"
        + "\n".join(f"- {item}" for item in sources[:100])
        + "\n",
        encoding="utf-8",
    )
    description = _clean_text(_first_paragraph(body, limit=850) or f"Distilled biomedical professional skill for {title}.")
    frontmatter: dict[str, Any] = {
        "name": slug,
        "description": description[:1024],
        "license": "User-provided source material; verify source rights before redistribution.",
        "metadata": {
            "title": title,
            "skill_id": slug,
            "domains": domains,
            "source_type": source_type,
            "source_count": str(len(sources)),
            "created_at": now,
            "updated_at": now,
        },
    }
    lines = ["---", yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True).strip(), "---", "", body.strip(), ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _read_skill_reference_sources(path: Path) -> list[str]:
    if not path.exists():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return []
    sources: list[str] = []
    in_sources = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line == "# Source List":
            continue
        if line.startswith("- Source type:") or line.startswith("- Created at:"):
            continue
        if line.startswith("- "):
            value = line[2:].strip()
            if value:
                in_sources = True
                sources.append(value)
        elif in_sources:
            break
    return sources


def ingest_skill_source(
    source: str | Path,
    *,
    llm_client: LLMClient | None = None,
    skill_id: str | None = None,
    title: str | None = None,
    domains: list[str] | None = None,
) -> dict[str, Any]:
    source_text, sources, source_type = read_skill_source(source)
    if not source_text.strip():
        raise ValueError("The selected source did not contain readable text.")
    domains = domains or ["liquid biopsy", "genomics", "cancer research"]
    inferred_title = title or f"Distilled Skill: {Path(str(sources[0])).stem if sources else 'Biomedical Source'}"
    body = None
    used_llm = False
    if llm_client is not None:
        body = _llm_skill_doc(
            title=inferred_title,
            source_text=source_text,
            sources=sources,
            domains=domains,
            source_type=source_type,
            llm_client=llm_client,
        )
        used_llm = bool(body)
    if not body:
        body = _heuristic_skill_doc(
            title=inferred_title,
            source_text=source_text,
            sources=sources,
            domains=domains,
            source_type=source_type,
        )
    path = _write_skill_file(
        skill_id=skill_id or inferred_title,
        title=inferred_title,
        domains=domains,
        source_type=source_type,
        sources=sources,
        body=body,
    )
    return {
        "skill_id": Path(path).parent.name,
        "title": inferred_title,
        "path": str(path),
        "source_type": source_type,
        "sources": sources,
        "domains": domains,
        "used_llm": used_llm,
    }


def remember_professional_observation(
    note: str,
    *,
    llm_client: LLMClient | None = None,
    domains: list[str] | None = None,
) -> dict[str, Any]:
    note = note.strip()
    if not note:
        raise ValueError("Observation note is empty.")
    return _remember_observation_impl(note, llm_client=llm_client, domains=domains)


def remember_expert_note(
    note: str,
    *,
    llm_client: LLMClient | None = None,
    domains: list[str] | None = None,
) -> dict[str, Any]:
    """Backward-compatible alias for expert-observation skill memory."""
    return remember_professional_observation(note, llm_client=llm_client, domains=domains)


def remember_user_preference(
    note: str,
    *,
    llm_client: LLMClient | None = None,
    domains: list[str] | None = None,
) -> dict[str, Any]:
    note = note.strip()
    if not note:
        raise ValueError("Preference note is empty.")
    return _remember_observation_impl(
        note,
        llm_client=llm_client,
        domains=domains or ["personal preference", "liquid biopsy"],
        skill_id="user-workflow-preferences",
        title="User Workflow Preferences",
        heading="User Workflow Preferences",
        description="Private user-specific workflow preferences learned during Liquid Agent use.",
        intro="These notes capture this user's recurring preferences, display choices, and workflow habits.",
        source_type="user_preference",
        section_label="Preference",
        distill_prompt_prefix="Turn this personal workflow preference into one concise reusable Liquid Agent preference cue.",
    )


def _clean_distilled_skill_note(text: str) -> str:
    """Remove chat-style wrapping from LLM-distilled skill notes."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    cleaned = re.sub(r"^```(?:markdown|md|text)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    cleaned = re.sub(
        r"^(?:here(?:'s| is)\s+(?:the\s+)?(?:liquid agent\s+)?(?:skill\s+)?note:|sure[:,]?\s*|of course[:,]?\s*)\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    return cleaned


def _remember_observation_impl(
    note: str,
    *,
    llm_client: LLMClient | None = None,
    domains: list[str] | None = None,
    skill_id: str = "professional-practice-notes",
    title: str = "Professional Practice Notes",
    heading: str = "Professional Practice Notes",
    description: str = "Reusable professional observations, expert habits, and workflow preferences learned during Liquid Agent use.",
    intro: str = "These notes capture recurring expert preferences, reasoning habits, and workflow lessons observed during real Liquid Agent use.",
    source_type: str = "user_observation",
    section_label: str = "Observation",
    distill_prompt_prefix: str = "Turn this user/professional workflow observation into one concise reusable Liquid Agent skill note.",
) -> dict[str, Any]:
    root = ensure_user_skill_root()
    skill_dir = root / skill_id
    skill_dir.mkdir(parents=True, exist_ok=True)
    path = skill_dir / "SKILL.md"
    now = datetime.now().isoformat(timespec="seconds")
    if path.exists():
        existing = path.read_text(encoding="utf-8")
    else:
        frontmatter = {
            "name": skill_id,
            "description": description,
            "license": "Private user memory unless the user chooses to share it.",
            "metadata": {
                "title": title,
                "skill_id": skill_id,
                "domains": domains or ["professional practice", "liquid biopsy"],
                "source_type": source_type,
                "created_at": now,
                "updated_at": now,
            },
        }
        existing = (
            "---\n"
            + yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True).strip()
            + "\n---\n\n"
            f"# {heading}\n\n"
            f"{intro}\n"
        )
    addition = f"\n\n## {section_label} {now}\n\n{note.strip()}\n"
    distilled = ""
    if llm_client is not None and llm_client.enabled:
        prompt = (
            f"{distill_prompt_prefix} "
            "Keep it grounded, practical, and no longer than five bullets.\n"
            f"Note:\n{note}"
        )
        # Observations may be generated from a sample-level report. Only an
        # explicit user preference is a conversational instruction to the LLM.
        if source_type == "user_preference":
            distilled = _clean_distilled_skill_note(llm_client.complete(summary_prompt(
                "Turn the user's workflow preference into a concise reusable instruction. Do not add scientific claims or data records.",
                message=user_text(note))) or "")
    if distilled:
        addition += f"\n### Distilled Practice Cue\n\n{distilled}\n"
    path.write_text(existing.rstrip() + addition + "\n", encoding="utf-8")
    return {
        "skill_id": skill_id,
        "title": title,
        "path": str(path),
        "domains": domains or ["professional practice", "liquid biopsy"],
        "used_llm": bool(distilled),
    }


def summarize_skill_library() -> dict[str, Any]:
    from .skill_runtime import skill_catalog
    docs = list_skill_documents()
    workflows = list_skill_workflows()
    workflow_ids = {f"{workflow.source}:{workflow.skill_id}" for workflow in workflows}
    return {
        "catalog": skill_catalog(),
        "user_skill_root": str(get_user_skill_root()),
        "default_skill_root": str(get_default_skill_root()),
        "count": len(docs),
        "default_count": sum(1 for doc in docs if doc.source == "default"),
        "user_count": sum(1 for doc in docs if doc.source == "user"),
        "workflow_count": len(workflows),
        "skills": [
            {
                "skill_id": doc.skill_id,
                "title": doc.title,
                "source": doc.source,
                "domains": list(doc.domains),
                "path": str(doc.path),
                "summary": doc.summary,
                "has_workflow": f"{doc.source}:{doc.skill_id}" in workflow_ids,
            }
            for doc in docs
        ],
    }

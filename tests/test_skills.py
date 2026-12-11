from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from liquidbiopsy_agent.agent.skills import (
    get_skill_context,
    ingest_skill_source,
    list_skill_documents,
    list_skills,
    read_skill_document,
    remember_expert_note,
    remember_professional_observation,
    remember_user_preference,
    summarize_skill_library,
)
from liquidbiopsy_agent.agent.assistant import ProjectProfile, _format_plan_lines, plan_assistant_tasks


class _SkillSourceHandler(BaseHTTPRequestHandler):
    html = ""

    def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
        body = self.html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args: object) -> None:
        return None


def _serve_skill_source_html(html: str) -> tuple[ThreadingHTTPServer, str]:
    _SkillSourceHandler.html = html
    server = ThreadingHTTPServer(("127.0.0.1", 0), _SkillSourceHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}/paper.html"


def test_default_agent_skills_are_discoverable(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "user-skills"))

    docs = list_skill_documents()
    ids = {doc.skill_id for doc in docs}

    assert "liquid-biopsy-analysis" in ids
    assert "genomics-epigenomics" in ids
    assert read_skill_document("cancer-research") is not None


def test_ingest_source_creates_standard_skill_directory(monkeypatch, tmp_path: Path) -> None:
    user_root = tmp_path / "skills"
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(user_root))
    source = tmp_path / "fragmentomics_note.txt"
    source.write_text(
        "cfDNA fragmentomics can use fragment length, genome-wide coverage, methylation-aware context, "
        "and copy number variation summaries, but clinical claims need validation.",
        encoding="utf-8",
    )

    result = ingest_skill_source(source, title="Fragmentomics Practice Note", skill_id="fragmentomics-practice-note")

    skill_path = Path(result["path"])
    assert skill_path.name == "SKILL.md"
    assert skill_path.parent.name == "fragmentomics-practice-note"
    assert skill_path.exists()
    assert (skill_path.parent / "references" / "source-list.md").exists()
    assert "fragmentomics-practice-note" in {doc.skill_id for doc in list_skill_documents()}


def test_ingest_url_literature_html_creates_clean_retrievable_skill(monkeypatch, tmp_path: Path) -> None:
    user_root = tmp_path / "skills"
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(user_root))
    server, url = _serve_skill_source_html(
        """
        <html>
          <head>
            <style>.hidden { display: none; }</style>
            <script>window.bad = "do not keep";</script>
          </head>
          <body>
            <article>
              <h1>cfDNA methylation fragmentomics review</h1>
              <p>Liquid biopsy cfDNA studies should inspect methylation assay family,
              fragment length quality control, copy number artifacts, and cohort labels
              before interpreting exploratory separation.</p>
            </article>
          </body>
        </html>
        """
    )
    try:
        result = ingest_skill_source(
            url,
            title="URL Literature Skill",
            skill_id="url-literature-skill",
            domains=["methylation", "fragmentomics"],
        )
    finally:
        server.shutdown()
        server.server_close()

    skill_path = Path(result["path"])
    body = skill_path.read_text(encoding="utf-8")
    source_list = (skill_path.parent / "references" / "source-list.md").read_text(encoding="utf-8")
    context = get_skill_context(query="methylation fragmentomics cohort labels", limit=2500, max_docs=3, include_user=True)

    assert result["source_type"] == "url"
    assert result["sources"] == [url]
    assert "fragment length quality control" in body
    assert "window.bad" not in body
    assert url in source_list
    assert "URL Literature Skill" in context


def test_ingest_source_updates_same_skill_instead_of_duplication(monkeypatch, tmp_path: Path) -> None:
    user_root = tmp_path / "skills"
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(user_root))
    source = tmp_path / "methylation_note.txt"
    source.write_text(
        "cfDNA methylation matrix analysis should inspect promoter-level QC before heatmaps.",
        encoding="utf-8",
    )

    first = ingest_skill_source(source, title="Methylation QC Notes", skill_id="methylation-qc-notes")
    source.write_text(
        "cfDNA methylation matrix analysis should inspect promoter-level QC, labels, and assay family before heatmaps.",
        encoding="utf-8",
    )
    second = ingest_skill_source(source, title="Methylation QC Notes", skill_id="methylation-qc-notes")

    assert first["skill_id"] == "methylation-qc-notes"
    assert second["skill_id"] == "methylation-qc-notes"
    user_docs = [doc for doc in list_skill_documents(include_defaults=False) if doc.source == "user"]
    assert [doc.skill_id for doc in user_docs] == ["methylation-qc-notes"]
    assert "assay family" in Path(second["path"]).read_text(encoding="utf-8")


def test_ingest_same_title_with_different_source_keeps_distinct_skill(monkeypatch, tmp_path: Path) -> None:
    user_root = tmp_path / "skills"
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(user_root))
    source_a = tmp_path / "note_a.txt"
    source_b = tmp_path / "note_b.txt"
    source_a.write_text("cfDNA fragmentomics should inspect raw-signal QC.", encoding="utf-8")
    source_b.write_text("cfDNA variant analysis should inspect VAF and metadata labels.", encoding="utf-8")

    first = ingest_skill_source(source_a, title="Shared Skill Title", skill_id="shared-skill-title")
    second = ingest_skill_source(source_b, title="Shared Skill Title", skill_id="shared-skill-title")

    assert first["skill_id"] == "shared-skill-title"
    assert second["skill_id"].startswith("shared-skill-title-")
    user_ids = {doc.skill_id for doc in list_skill_documents(include_defaults=False)}
    assert first["skill_id"] in user_ids
    assert second["skill_id"] in user_ids


def test_ingest_source_reports_llm_usage_only_when_llm_output_is_used(monkeypatch, tmp_path: Path) -> None:
    class EmptyClient:
        enabled = True

        def complete(self, _prompt: str) -> str | None:
            return None

    user_root = tmp_path / "skills"
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(user_root))
    source = tmp_path / "variant_note.txt"
    source.write_text(
        "ctDNA variant workflows should inspect VAF distribution, metadata labels, and assay limits before interpretation.",
        encoding="utf-8",
    )

    result = ingest_skill_source(
        source,
        title="Variant Practice Note",
        skill_id="variant-practice-note",
        llm_client=EmptyClient(),  # type: ignore[arg-type]
    )

    assert result["used_llm"] is False
    body = Path(result["path"]).read_text(encoding="utf-8")
    assert "Practical Heuristics" in body
    assert "VAF distribution" in body


def test_ingest_source_cleans_chatty_llm_markdown_wrapping(monkeypatch, tmp_path: Path) -> None:
    class ChattyClient:
        enabled = True

        def complete(self, _prompt: str) -> str:
            return (
                "```markdown\n"
                "Here's the Liquid Agent skill note:\n\n"
                "# Learned Fragmentomics QC Skill\n\n"
                "## Scope\n\n"
                "Use this for cfDNA fragmentomics planning and QC review.\n\n"
                "## When To Use\n\n"
                "- Use before exploratory projection or grouped interpretation.\n\n"
                "## Practical Heuristics\n\n"
                "- Inspect fragment length QC, metadata labels, and copy-number artifacts before interpretation.\n\n"
                "## Red Flags\n\n"
                "- Do not overinterpret exploratory separation without cohort validation.\n\n"
                "## Liquid Agent Workflow Implications\n\n"
                "- Prefer raw-signal review before final summaries.\n\n"
                "## Evidence Notes\n\n"
                "- Grounded in the supplied source note.\n\n"
                "## Sources\n\n"
                "- supplied note\n"
                "```"
            )

    user_root = tmp_path / "skills"
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(user_root))
    source = tmp_path / "fragmentomics_note.md"
    source.write_text("cfDNA fragmentomics planning requires fragment length QC and metadata label checks.", encoding="utf-8")
    monkeypatch.setattr("liquidbiopsy_agent.agent.skills.read_skill_source", lambda _: (
        source.read_text(), ["https://example.org/public-methods-note"], "url"))

    result = ingest_skill_source(
        source,
        title="Fragmentomics LLM Note",
        skill_id="fragmentomics-llm-note",
        llm_client=ChattyClient(),  # type: ignore[arg-type]
    )

    body = Path(result["path"]).read_text(encoding="utf-8")
    assert result["used_llm"] is True
    assert "```" not in body
    assert "Here's the Liquid Agent skill note" not in body
    assert "# Learned Fragmentomics QC Skill" in body
    assert "fragment length QC" in body


def test_user_skill_root_ignores_loose_markdown_sources(monkeypatch, tmp_path: Path) -> None:
    skill_root = tmp_path / "skills"
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(skill_root))
    skill_root.mkdir(parents=True)
    (skill_root / "source-note.md").write_text(
        "# Loose source note\n\nThis is raw source material, not an installed Liquid Agent skill.",
        encoding="utf-8",
    )
    remember_user_preference("Show concise briefs before tables.", domains=["personal preference"])

    docs = list_skill_documents(include_defaults=False)
    context = get_skill_context(query="loose source note", max_docs=10)

    assert {doc.skill_id for doc in docs} == {"user-workflow-preferences"}
    assert "Loose source note" not in context


def test_remember_professional_observation_updates_skill_memory(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))

    result = remember_professional_observation(
        "If the assay family is unclear, inspect raw signal summaries before choosing an encoder.",
    )

    path = Path(result["path"])
    assert path.name == "SKILL.md"
    assert path.parent.name == "professional-practice-notes"
    assert "raw signal summaries" in path.read_text(encoding="utf-8")
    summary = summarize_skill_library()
    assert summary["user_count"] == 1


def test_user_preference_distillation_removes_chatty_llm_wrapping(monkeypatch, tmp_path: Path) -> None:
    class ChattyClient:
        enabled = True

        def complete(self, _prompt: str) -> str:
            return "```markdown\nHere's the Liquid Agent skill note:\n\n- Check bin-level QC before calling CNV arm burden.\n```"

    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))

    result = remember_user_preference(
        "For low-depth CNV demos, check bin-level QC before interpreting arm burden.",
        llm_client=ChattyClient(),  # type: ignore[arg-type]
        domains=["cnv"],
    )

    body = Path(result["path"]).read_text(encoding="utf-8")
    assert result["used_llm"] is True
    assert "Here's the Liquid Agent skill note" not in body
    assert "```" not in body
    assert "- Check bin-level QC before calling CNV arm burden." in body


def test_legacy_python_skill_api_aliases_remain_supported(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))

    result = remember_expert_note("Inspect methylation QC before interpreting an encoder result.")
    docs = list_skills()

    assert result["skill_id"] == "professional-practice-notes"
    assert any(doc.skill_id == "professional-practice-notes" for doc in docs)


def test_user_preference_memory_uses_separate_private_skill(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))

    expert = remember_professional_observation("Experts should inspect methylation QC before group interpretation.")
    personal = remember_user_preference("My preference is to keep demo explanations concise and show figures first.")

    assert expert["skill_id"] == "professional-practice-notes"
    assert personal["skill_id"] == "user-workflow-preferences"
    personal_doc = read_skill_document("user-workflow-preferences")
    assert personal_doc is not None
    assert "figures first" in personal_doc.body
    assert "personal preference" in personal_doc.domains
    user_ids = {doc.skill_id for doc in list_skill_documents(include_defaults=False)}
    assert {"professional-practice-notes", "user-workflow-preferences"} <= user_ids


def test_irrelevant_user_preference_does_not_displace_relevant_skill_context(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))
    remember_user_preference("My preference is to see figures before tables during investor demos.")

    context = get_skill_context(query="methylation promoter epigenomic QC", limit=1200, max_docs=1)

    assert "User Workflow Preferences" not in context
    assert "methylation" in context.lower() or "epigenomic" in context.lower()


def test_relevant_user_preference_remains_retrievable(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))
    remember_user_preference("My preference is to see figures before tables during investor demos.")

    context = get_skill_context(query="figures demo presentation", limit=1600, max_docs=2, include_user=True)

    assert "User Workflow Preferences" in context
    assert "figures before tables" in context


def test_private_skill_memory_is_not_automatically_added_to_planning_notes(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))
    remember_professional_observation(
        "For methylation matrices, review promoter-level QC before projection plots or heatmaps.",
        domains=["methylation", "quality control"],
    )
    dataset = tmp_path / "GSE_SKILL_DEMO"
    matrix = dataset / "suppl" / "methylation_matrix.tsv"
    matrix.parent.mkdir(parents=True)
    matrix.write_text("gene\tcase_a\tcontrol_a\nA\t1\t0\n", encoding="utf-8")
    profile = ProjectProfile(
        input_path=str(dataset),
        dataset_root=str(dataset),
        dataset_name=dataset.name,
        methylation_matrix_tables=[str(matrix)],
    )

    plan = plan_assistant_tasks(profile, goal="Plan methylation analysis with QC first")
    plan_text = "\n".join(_format_plan_lines(plan))

    assert "Professional skill context used for planning" in plan_text
    assert "Professional Practice Notes" not in plan_text
    assert "Skill-guided planning cue" in plan_text
    assert "promoter-level QC" not in plan_text

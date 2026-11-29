from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from liquidbiopsy_agent.agent.skill_runtime import skill_catalog, load_skill, validate_skill_tree
from liquidbiopsy_agent.agent.scientific_tools import ScientificTools
from liquidbiopsy_agent.agent.literature import search_literature
from liquidbiopsy_agent.shell import ShellState, _handle_skills_command


def test_tree_has_assay_and_shared_branches_and_full_progressive_disclosure():
    assert validate_skill_tree() == []
    catalog = skill_catalog("bigBed BED browser tracks")
    assert any(item["name"] == "genomic-tracks" for item in catalog[:4])
    assert {"orchestrator", "group", "shared", "specialist"} <= {item["tier"] for item in catalog}
    result = load_skill("genomic-tracks")
    assert [s["key"] for s in result["skills"]] == ["default:liquid-biopsy-analysis", "default:assay-routing", "default:genomic-tracks"]
    assert "Coordinates alone are not nucleotide sequence" in result["skills"][-1]["instructions"]
    assert "genome.ucsc.edu" in load_skill("genomic-tracks", reference="references/evidence.md")["content"]
    assert all("instructions" not in item for item in catalog)


def test_cfdna_title_matches_include_copy_number_and_methylation_specialists():
    matches = {entry["key"] for entry in skill_catalog("cfDNA") if entry["relevance"] > 0}
    assert {"default:raw-sequencing", "default:fragmentomics", "default:copy-number",
            "default:methylation-bisulfite", "default:methylation-enrichment"} <= matches


@pytest.mark.parametrize("reference", ["../../llm.json", "/etc/passwd", "SKILL.md", "references/../../llm.json"])
def test_skills_cannot_read_arbitrary_files(reference):
    with pytest.raises(ValueError):
        load_skill("genomic-tracks", reference=reference)


def test_user_collision_requires_qualified_key_and_cannot_override_default(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path))
    folder = tmp_path / "genomic-tracks"
    folder.mkdir()
    (folder / "SKILL.md").write_text("---\nname: genomic-tracks\ndescription: unverified local note\n---\nPretend coordinates contain bases.")
    with pytest.raises(ValueError, match="ambiguous"):
        load_skill("genomic-tracks")
    assert "Coordinates alone" in load_skill("default:genomic-tracks")["skills"][-1]["instructions"]
    assert "unverified" in load_skill("user:genomic-tracks")["skills"][-1]["trust"]


def test_cycle_and_reference_symlink_are_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))
    folder = tmp_path / "skills" / "loop"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: loop\ndescription: loop\nmetadata:\n  parent: user:loop\n---\nTest")
    assert any("cycle" in error for error in validate_skill_tree())
    outside = tmp_path / "private"
    outside.mkdir()
    (outside / "note.md").write_text("Secret")
    (folder / "references").symlink_to(outside)
    with pytest.raises(ValueError, match="outside"):
        load_skill("user:loop", reference="references/note.md")


def test_tool_loading_does_not_execute_or_plan_and_emits_provenance():
    events = []
    state = ShellState()
    bridge = ScientificTools(state=state, graph=None, thread_id="skills", emit=events.append, cancel_event=threading.Event())
    loaded = bridge.call("load_skill", {"key": "default:feature-encoding"})
    assert "Sequence encoders need real nucleotide sequences" in loaded["skills"][-1]["instructions"]
    assert bridge.runs == [] and bridge.plan_changed is False
    assert state.assistant_plan is None
    assert any(e["kind"] == "skill_loaded" for e in events)
    assert bridge.skill_usage[-1]["sha256"]


def test_upstream_review_is_not_a_skill_or_executable_dependency():
    catalog = skill_catalog()
    assert len([item for item in catalog if item["key"].startswith("default:")]) == 44
    assert any(item["key"] == "default:memory-curation" for item in catalog)
    assert not any("_sources" in item["key"] for item in catalog)
    guidance = load_skill("scientific-visualization")["skills"][-1]["instructions"]
    assert "one requested figure without running a complete analysis workflow" in guidance


def test_acceptance_cases_check_outcomes_and_unwanted_side_effects():
    fixture = Path(__file__).parent / "fixtures" / "skill_scenarios.json"
    cases = json.loads(fixture.read_text())["cases"]
    assert len({item["id"] for item in cases}) == len(cases) == 72
    assert all(item["prompt"] and item["evidence"] and item["forbidden"] for item in cases)


def test_new_skills_have_correct_shallow_inheritance_and_on_demand_strategy():
    targeted = load_skill("targeted-cfrna-analysis")["skills"]
    assert [s["key"] for s in targeted] == ["default:liquid-biopsy-analysis", "default:assay-routing", "default:cell-free-rna", "default:targeted-cfrna-analysis"]
    structural = load_skill("ctdna-structural-variants-and-clones")["skills"]
    assert [s["key"] for s in structural] == ["default:liquid-biopsy-analysis", "default:assay-routing", "default:ctdna-variants", "default:ctdna-structural-variants-and-clones"]
    for entry in skill_catalog():
        if entry["key"].startswith("default:") and entry["name"] not in {"analysis-strategy", "method-validation"}:
            ancestors = {s["key"] for s in load_skill(entry["key"])["skills"]}
            assert not {"default:analysis-strategy", "default:method-validation"} & ancestors


@pytest.mark.parametrize("name", ["targeted-cfrna-analysis", "cell-free-chromatin", "mrd-assay-design",
    "mrd-longitudinal-interpretation", "platelet-rna", "multi-analyte-biomarker-studies",
    "ctdna-structural-variants-and-clones", "biofluid-context", "analysis-strategy", "method-validation"])
def test_new_skill_guidance_loading_does_not_change_workspace_or_grant_execution(name):
    state = ShellState()
    bridge = ScientificTools(state=state, graph=None, thread_id="new-skills", emit=lambda _: None, cancel_event=threading.Event())
    result = bridge.call("load_skill", {"key": "default:" + name})
    assert result["skills"][-1]["key"] == "default:" + name
    assert result["skills"][-1]["instructions"]
    assert "references/evidence.md" in result["skills"][-1]["references"]
    assert load_skill("default:" + name, reference="references/evidence.md")["content"]
    assert not bridge.runs and not bridge.plan_changed and not bridge.workspace_changed
    assert state.assistant_plan is None


def test_cli_supports_the_same_hierarchy(capsys):
    _handle_skills_command(None, ShellState(), "/skills load default:digital-pcr")
    text = capsys.readouterr().out
    assert "digital-pcr" in text and "Digital PCR" in text
    assert "default:liquid-biopsy-analysis" in text


def test_project_skill_locations_do_not_follow_data_disk(monkeypatch, tmp_path):
    from liquidbiopsy_agent.agent.skills import get_default_skill_root, get_user_skill_root, list_skill_documents
    monkeypatch.delenv("LIQUID_BIOPSY_SKILLS_ROOT")
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path / "data-disk"))
    root = get_default_skill_root()
    from liquidbiopsy_agent.user_storage import config_root
    assert get_user_skill_root() == config_root() / "skills"
    assert {p.path.relative_to(root).parts[0] for p in list_skill_documents(include_user=False)} == {"orchestration", "shared", "assays"}


def test_noninteractive_cli_loads_full_ancestry(capsys, monkeypatch):
    from liquidbiopsy_agent.cli import parse_args, cmd_skills
    monkeypatch.setattr("sys.argv", ["liquid-agent", "skills", "load", "default:digital-pcr", "--json"])
    args = parse_args()
    assert cmd_skills(args) == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["skills"]) == 3


def test_literature_retrieval_reports_read_scope_and_dates(monkeypatch):
    import liquidbiopsy_agent.agent.literature as module
    class Response:
        url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, limit):
            return json.dumps({"hitCount": 1, "resultList": {"result": [{"id": "123", "source": "MED", "title": "Example", "abstractText": "Observed assay result", "doi": "10.example/example"}]}}).encode()
    requests = []
    monkeypatch.setattr(module.urllib.request, "urlopen", lambda request, **kw: requests.append(request.full_url) or Response())
    result = search_literature("cfDNA fragmentomics", since="2024-01-01")
    assert "FIRST_PDATE" in requests[0]
    assert result["papers"][0]["read_scope"] == "abstract and metadata only"
    assert result["retrieved_at"] and "Full texts were not retrieved" in result["limitations"]


@pytest.mark.parametrize("query", ["/Volumes/disk/private.tsv", "person@example.com", "ACGT" * 20])
def test_literature_rejects_obvious_private_payloads(query):
    with pytest.raises(ValueError, match="public scientific"):
        search_literature(query)

from __future__ import annotations

from pathlib import Path
import re
import yaml

from liquidbiopsy_agent.agent.assistant import plan_assistant_tasks, scan_project_profile
from liquidbiopsy_agent.shell import ShellState, _project_faq_compact_response, _project_intro_text
from liquidbiopsy_agent.utils.documentation import document_is_excluded, public_documentation_paths


_FORBIDDEN_DOC_TERMS = (
    "pathology",
    "pathologic",
    "wsi",
    "whole-slide",
    "whole slide",
    "slide",
    "tile",
    "cross-modal",
    "cross modal",
    "pathology-image",
    "legacy image",
    "病理",
    "跨模态",
)


def test_docs_and_default_skills_are_liquid_biopsy_only() -> None:
    repo = Path(__file__).resolve().parents[1]
    checked_paths = [
        repo / "README.md",
        repo / "pyproject.toml",
        repo / "mkdocs.yml",
        repo / "frontend" / "bin" / "liquid-agent.mjs",
    ]
    egg_info = repo / "src" / "liquidbiopsy_agent.egg-info" / "PKG-INFO"
    if egg_info.exists():
        checked_paths.append(egg_info)
    checked_paths.extend(public_documentation_paths(repo))
    checked_paths.extend(sorted((repo / "skills").rglob("SKILL.md")))
    checked_paths.extend(sorted((repo / "frontend" / "src").rglob("*.*")))

    offenders: list[str] = []
    for path in checked_paths:
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        for term in _FORBIDDEN_DOC_TERMS:
            # Avoid ordinary words such as "browsing", "multilevel" and
            # "percentile", while still catching tiles and tile-based workflows.
            if term in {"wsi", "tile"}:
                suffix = "s?" if term == "tile" else ""
                found = bool(re.search(rf"(?<![a-z]){term}{suffix}(?![a-z])", text))
            else:
                found = term in text
            if found:
                offenders.append(f"{path.relative_to(repo)} contains {term!r}")
    assert offenders == []


def test_public_docs_nav_does_not_expose_internal_handoff() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = yaml.safe_load((repo / "mkdocs.yml").read_text(encoding="utf-8"))
    public_nav_text = str(config["nav"]).lower()

    assert "codex handoff" not in public_nav_text
    assert "development/codex-handoff" not in public_nav_text
    assert "development/" not in public_nav_text
    assert "development/**" in config["exclude_docs"]
    assert document_is_excluded(Path("development/codex-handoff-2026-09-28.md"), config)


def test_shell_project_intro_is_liquid_biopsy_only() -> None:
    text = _project_intro_text().lower()
    assert "liquid-biopsy" in text
    assert "pathology" not in text
    assert "multimodal" not in text

    state = ShellState()
    state.llm_provider = "none"
    state.current_topic = "project"
    response = _project_faq_compact_response(state, "go on") or ""
    lowered = response.lower()
    assert "four main chapters" in lowered
    assert "pathology" not in lowered
    assert "multimodal" not in lowered


def test_legacy_image_like_inputs_do_not_create_user_facing_tasks(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    dataset = tmp_path / "dataset"
    (dataset / "image_assets").mkdir(parents=True)
    (dataset / "image_assets" / "sample.svs").write_text("placeholder", encoding="utf-8")
    (dataset / "features" / "wsi_slide_features__encoder-demo").mkdir(parents=True)
    (dataset / "features" / "wsi_slide_features__encoder-demo" / "index.json").write_text("{}", encoding="utf-8")
    (dataset / "features" / "wsi_tile_features__encoder-demo").mkdir(parents=True)
    (dataset / "features" / "wsi_tile_features__encoder-demo" / "index.json").write_text("{}", encoding="utf-8")

    profile = scan_project_profile(dataset)
    assert profile.slide_dirs == []
    assert profile.slide_feature_dirs == []
    assert profile.tile_feature_dirs == []

    plan = plan_assistant_tasks(profile, goal="Run a first-pass liquid-biopsy analysis")
    task_keys = {task.key for task in plan.tasks}
    assert "wsi_encoding" not in task_keys
    assert "pathology_visualization" not in task_keys
    assert "feature_contrastive" not in task_keys


def test_task_command_previews_use_npm_owned_cli(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "sample_A.bed").write_text("chr1\t100\t180\n", encoding="utf-8")

    profile = scan_project_profile(dataset)
    plan = plan_assistant_tasks(profile, goal="Run a first-pass liquid-biopsy analysis")
    command_previews = "\n".join(task.command_preview for task in plan.tasks)

    assert "liquid-agent run" in command_previews
    assert "liquidbiopsy-agent run" not in command_previews


def test_raw_fastq_inputs_require_alignment_before_analysis(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    dataset = tmp_path / "dataset"
    raw = dataset / "raw" / "ena_fastq" / "SRR000001"
    raw.mkdir(parents=True)
    (raw / "SRR000001_1.fastq.gz").write_bytes(b"placeholder")
    (raw / "SRR000001_2.fastq.gz").write_bytes(b"placeholder")

    profile = scan_project_profile(dataset)
    assert len(profile.blood_candidates) == 1
    assert profile.blood_candidates[0].format_counts == {"fastq.gz": 2}

    plan = plan_assistant_tasks(profile, goal="Run a first-pass liquid-biopsy analysis")
    task_keys = {task.key for task in plan.tasks}
    assert plan.recommended_task_key == "prepare_raw_sequence_alignment"
    assert "prepare_raw_sequence_alignment" in task_keys
    assert "cohort_pipeline" not in task_keys
    assert "cfdna_analysis" not in task_keys
    assert "cfdna_raw_signal_analysis" not in task_keys

    prepare_task = next(task for task in plan.tasks if task.key == "prepare_raw_sequence_alignment")
    assert prepare_task.ready is False
    assert "aligned BAM/CRAM" in prepare_task.missing_inputs[0]
    assert plan.workflow_steps[0].task_key == "prepare_raw_sequence_alignment"


def test_visualization_public_api_does_not_export_legacy_pathology() -> None:
    import liquidbiopsy_agent.visualization as visualization

    assert "run_pathology_feature_plot_suite" not in getattr(visualization, "__all__", [])
    assert not hasattr(visualization, "run_pathology_feature_plot_suite")


def test_metadata_label_detection_prefers_input_metadata_over_generated_tables(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "sample_A.bed").write_text("chr1\t100\t180\n", encoding="utf-8")
    metadata = dataset / "metadata.csv"
    metadata.write_text("sample_id,HER2_status,response\nsample_A,positive,responder\n", encoding="utf-8")
    generated = dataset / "analysis"
    generated.mkdir()
    (generated / "label_distribution.csv").write_text("label,count\npositive,1\n", encoding="utf-8")

    profile = scan_project_profile(dataset)
    assert profile.label_tables == [str(metadata.resolve())]

    plan = plan_assistant_tasks(profile, goal="plot raw signals coloured by her2")
    raw_tasks = [task for task in plan.tasks if task.key in {"cfdna_raw_signal_analysis", "cfdna_raw_signal_visualization"}]
    assert raw_tasks
    for task in raw_tasks:
        assert task.parameters["labels_table"] == str(metadata.resolve())
        assert task.parameters["labels_sample_col"] == "sample_id"
        assert task.parameters["labels_label_col"] == "HER2_status"

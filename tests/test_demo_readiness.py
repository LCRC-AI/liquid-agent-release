from __future__ import annotations

from argparse import Namespace
from pathlib import Path

from liquidbiopsy_agent.cli import cmd_demo_check
from liquidbiopsy_agent.demo_readiness import (
    DemoDatasetSpec,
    _node_cli_smoke_report,
    _product_scope_report,
    _select_showcase_artifacts,
    _web_backend_smoke_report,
    _web_ui_report,
    format_demo_readiness_report,
    run_demo_readiness_check,
)


def test_scope_audit_allows_chart_questions_but_rejects_legacy_analysis(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text("Ask multimodal questions about cfRNA QC figures. 多模态图表提问。")
    assert _product_scope_report(tmp_path)["status"] == "ok"
    readme.write_text("Multi-level memory keeps ordinary task context available.")
    assert _product_scope_report(tmp_path)["status"] == "ok"
    for forbidden in ("pathology-image workflows", "WSI encoding", "病理图像分析", "whole-slide analysis"):
        readme.write_text(forbidden)
        assert _product_scope_report(tmp_path)["status"] == "failed"


def test_demo_readiness_accepts_agent_outputs_and_filters_external_pages(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "user-skills"))
    data_root = tmp_path / "data"
    dataset = data_root / "datasets" / "geo" / "GSE999999"
    result_dir = dataset / "visualisation" / "cfdna" / "matrix"
    analysis_dir = dataset / "analysis" / "cfdna"
    assistant_report_dir = dataset / "assistant" / "reports"
    landing_dir = dataset / "landing_pages"
    source_site_dir = dataset / "source_site"
    publication_pages_dir = dataset / "publication_pages"
    web_pages_dir = dataset / "webpages"
    supplementary_dir = dataset / "supplementary"
    pubmed_cache_dir = dataset / "analysis" / "cfdna" / "pubmed_cache"
    article_archive_dir = dataset / "visualisation" / "cfdna" / "article_archive"
    suppl_dir = dataset / "suppl"
    result_dir.mkdir(parents=True)
    analysis_dir.mkdir(parents=True)
    assistant_report_dir.mkdir(parents=True)
    landing_dir.mkdir(parents=True)
    source_site_dir.mkdir(parents=True)
    publication_pages_dir.mkdir(parents=True)
    web_pages_dir.mkdir(parents=True)
    supplementary_dir.mkdir(parents=True)
    pubmed_cache_dir.mkdir(parents=True)
    article_archive_dir.mkdir(parents=True)
    suppl_dir.mkdir(parents=True)
    (result_dir / "cfdna_methylation_matrix__projection_interactive.html").write_text("<html>plot</html>", encoding="utf-8")
    (result_dir / "cfdna_methylation_matrix__heatmap.png").write_text("fake png placeholder", encoding="utf-8")
    (analysis_dir / "cfdna_methylation_matrix__sample_summary.csv").write_text("sample,value\nS1,1\n", encoding="utf-8")
    (assistant_report_dir / "autopilot_report_20260613_120000.md").write_text("# Autopilot report\n", encoding="utf-8")
    (landing_dir / "GEO_GSE999999.html").write_text("<html>external</html>", encoding="utf-8")
    (source_site_dir / "study_home.html").write_text("<html>external site</html>", encoding="utf-8")
    (publication_pages_dir / "pubmed_record.html").write_text("<html>pubmed</html>", encoding="utf-8")
    (web_pages_dir / "ncbi_project.html").write_text("<html>ncbi</html>", encoding="utf-8")
    (supplementary_dir / "supplement_table.html").write_text("<html>supplement</html>", encoding="utf-8")
    (pubmed_cache_dir / "projection_interactive.html").write_text("<html>cached external plot</html>", encoding="utf-8")
    (article_archive_dir / "cfdna_article_interactive.html").write_text("<html>article cache</html>", encoding="utf-8")
    (suppl_dir / "input_matrix.csv").write_text("feature,S1\nA,1\n", encoding="utf-8")

    spec = DemoDatasetSpec(
        key="methylation",
        label="Methylation matrix",
        relative_path="datasets/geo/GSE999999",
        expected_any=("cfdna_methylation_matrix__heatmap.png",),
    )

    payload = run_demo_readiness_check(data_root=data_root, specs=(spec,))

    assert payload["status"] == "ok"
    assert payload["ready_dataset_count"] == 1
    assert payload["failed_dataset_count"] == 0
    assert payload["presentation_ready"] is True
    assert payload["routes"] == ["#/gallery/methylation", "#/gallery/joint", "#/gallery/skills"]
    assert payload["summary"]["ready_dataset_count"] == 1
    assert payload["summary"]["presentation_ready"] is True
    assert payload["presentation"]["ready"] is True
    assert payload["presentation"]["headline"] == "Ready for a live Liquid Agent demo."
    assert "liquid-agent web" in payload["presentation"]["recommended_commands"]
    assert payload["product_scope"]["status"] == "ok"
    assert payload["summary"]["product_scope_status"] == "ok"
    assert payload["web_ui"]["status"] == "ok"
    assert payload["summary"]["web_ui_status"] == "ok"
    assert payload["web_backend"]["status"] == "ok"
    assert payload["summary"]["web_backend_status"] == "ok"
    assert payload["node_cli"]["status"] == "ok"
    assert payload["summary"]["node_cli_status"] == "ok"
    assert len(payload["presentation"]["gallery_routes"]) == 3
    route = payload["presentation"]["gallery_routes"][0]
    assert route["key"] == "methylation"
    assert route["label"] == "Methylation matrix"
    assert route["route"] == "#/gallery/methylation"
    assert route["artifact_count"] == 3
    assert route["dataset_path"] == str(dataset.resolve())
    supporting_routes = {item["key"]: item for item in payload["presentation"]["gallery_routes"][1:]}
    assert supporting_routes["joint"]["route"] == "#/gallery/joint"
    assert supporting_routes["joint"]["evidence"]["smoke"] == "joint_autopilot"
    assert supporting_routes["skills"]["route"] == "#/gallery/skills"
    assert supporting_routes["skills"]["evidence"]["smoke"] == "skill_learning_smoke"
    dataset_report = payload["datasets"][0]
    assert dataset_report["artifact_count"] == 3
    assert dataset_report["matched_expectations"] == ["cfdna_methylation_matrix__heatmap.png"]
    assert dataset_report["unexpected_external_artifacts"] == []
    showcase = dataset_report["showcase_artifacts"]
    showcase_kinds = {item["kind"] for item in showcase}
    showcase_names = {item["name"] for item in showcase}
    showcase_paths = {item["path"] for item in showcase}
    assert {"report", "table", "figure"}.issubset(showcase_kinds)
    assert "autopilot_report_20260613_120000.md" in showcase_names
    assert "cfdna_methylation_matrix__sample_summary.csv" in showcase_names
    assert "cfdna_methylation_matrix__heatmap.png" in showcase_names
    assert "cfdna_methylation_matrix__projection_interactive.html" not in showcase_names
    assert not any("pubmed_cache" in path or "article_archive" in path for path in showcase_paths)
    assert route["showcase_artifacts"] == showcase
    assert payload["skills"]["status"] == "ok"
    assert payload["capability_smokes"]["joint_autopilot"]["status"] == "ok"
    assert payload["capability_smokes"]["joint_autopilot"]["demo_entrypoints"]["cli"].startswith("liquid-agent -> /use")
    assert "Sources" in payload["capability_smokes"]["joint_autopilot"]["demo_entrypoints"]["web"]
    assert "assistant/joint_reports/joint_autopilot_report_*.md" in payload["capability_smokes"]["joint_autopilot"]["artifact_contract"]
    assert payload["capability_checks"] == payload["capability_smokes"]
    assert payload["summary"]["failed_capability_count"] == 0
    text = format_demo_readiness_report(payload)
    assert "showcase: report: autopilot_report_20260613_120000.md" in text
    assert "show: report=autopilot_report_20260613_120000.md" in text
    assert "Joint sources: #/gallery/joint" in text
    assert "Skill memory: #/gallery/skills" in text
    assert "CLI: liquid-agent -> /use <source_a> <source_b>" in text
    assert "Web: #/agent -> Sources -> add two dataset folders -> Start run" in text
    assert "- live demo flow:" in text
    assert "1. Preview the public homepage with `liquid-agent portal`." in text
    assert "Attach a second dataset folder to demonstrate joint-source planning and reporting." in text


def test_demo_showcase_excludes_html_site_artifacts() -> None:
    artifacts = [
        {
            "name": "index.html",
            "path": "demo/source_site/index.html",
            "mime": "text/html; charset=utf-8",
            "size_bytes": 100,
            "modified_time": 3.0,
        },
        {
            "name": "plot.htm",
            "path": "demo/visualisation/cfdna/plot.htm",
            "mime": "application/octet-stream",
            "size_bytes": 100,
            "modified_time": 2.0,
        },
        {
            "name": "cfdna_summary.csv",
            "path": "demo/analysis/cfdna_summary.csv",
            "mime": "text/csv",
            "size_bytes": 100,
            "modified_time": 1.0,
        },
    ]

    showcase = _select_showcase_artifacts(artifacts)

    assert [item["name"] for item in showcase] == ["cfdna_summary.csv"]


def test_demo_readiness_reports_missing_required_dataset(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "user-skills"))
    spec = DemoDatasetSpec(
        key="missing",
        label="Missing dataset",
        relative_path="datasets/geo/GSE000000",
        expected_any=("cfdna_missing_output",),
    )

    payload = run_demo_readiness_check(data_root=tmp_path / "data", specs=(spec,))
    text = format_demo_readiness_report(payload)

    assert payload["status"] == "failed"
    assert payload["ready_dataset_count"] == 0
    assert payload["failed_dataset_count"] == 1
    assert payload["presentation_ready"] is False
    assert payload["routes"] == ["#/gallery/joint", "#/gallery/skills"]
    assert payload["summary"]["failed_dataset_count"] == 1
    assert payload["summary"]["presentation_ready"] is False
    assert payload["presentation"]["ready"] is False
    assert payload["presentation"]["headline"] == "Demo is not ready yet."
    assert "Mount or generate required demo datasets" in payload["presentation"]["next_actions"][0]
    assert payload["summary"]["product_scope_status"] == "ok"
    assert payload["summary"]["web_ui_status"] == "ok"
    assert payload["summary"]["web_backend_status"] == "ok"
    assert payload["summary"]["node_cli_status"] == "ok"
    assert payload["capability_smokes"]["joint_autopilot"]["status"] == "ok"
    assert "missing: missing" in text
    assert "joint_autopilot: ok" in text
    assert "Presentation:" in text
    assert "Demo is not ready yet." in text


def test_demo_check_cli_strict_exits_nonzero_for_missing_demo_root(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "user-skills"))
    args = Namespace(data_root=str(tmp_path / "empty-data-root"), json=True, strict=True)

    assert cmd_demo_check(args) == 1


def test_product_scope_report_blocks_legacy_user_facing_claims(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    docs = repo / "docs"
    docs.mkdir(parents=True)
    (repo / "README.md").write_text("Liquid Agent supports WSI pathology demos.\n", encoding="utf-8")
    (docs / "index.md").write_text("Liquid-biopsy only.\n", encoding="utf-8")

    report = _product_scope_report(repo)

    assert report["status"] == "failed"
    assert report["checked_file_count"] == 2
    assert any("README.md contains 'pathology'" in item for item in report["offenders"])
    assert any("README.md contains 'wsi'" in item for item in report["offenders"])


def test_product_scope_allows_browsing_but_blocks_legacy_acronym(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text("Browse by browsing the public documentation.\n", encoding="utf-8")
    assert _product_scope_report(tmp_path)["status"] == "ok"
    readme.write_text("Enable the wsi_workflow.\n", encoding="utf-8")
    assert _product_scope_report(tmp_path)["status"] == "failed"


def test_scope_audit_uses_publication_exclusions_and_still_blocks_public_claims(tmp_path):
    docs = tmp_path / "docs"
    private = docs / "development/upgrade-2026-10-03/audit.md"
    private.parent.mkdir(parents=True)
    private.write_text("Private audit: legacy WSI pathology code must stay disabled.")
    public = docs / "index.md"
    public.write_text("Liquid-biopsy analysis only.")
    (tmp_path / "mkdocs.yml").write_text("exclude_docs: |\n  development/upgrade-2026-10-03/**\n")
    assert _product_scope_report(tmp_path)["status"] == "ok"
    public.write_text("Enable WSI pathology analysis.")
    report = _product_scope_report(tmp_path)
    assert report["status"] == "failed"
    assert any("docs/index.md" in offender for offender in report["offenders"])
    assert not any("audit.md" in offender for offender in report["offenders"])
    # Removing the publication exclusion makes the source part of the audit.
    (tmp_path / "mkdocs.yml").write_text("site_name: test\n")
    assert any("audit.md" in offender for offender in _product_scope_report(tmp_path)["offenders"])


def test_web_ui_report_accepts_built_frontend(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    dist = repo / "frontend" / "dist"
    assets = dist / "assets"
    launcher = repo / "frontend" / "bin" / "liquid-agent.mjs"
    assets.mkdir(parents=True)
    launcher.parent.mkdir(parents=True)
    (dist / "index.html").write_text(
        '<div id="root"></div><script type="module" src="/assets/index-demo.js"></script>'
        '<link rel="stylesheet" href="/assets/index-demo.css">',
        encoding="utf-8",
    )
    (assets / "index-demo.js").write_text("console.log('portal')\n", encoding="utf-8")
    (assets / "index-demo.css").write_text("body{}\n", encoding="utf-8")
    (dist / "liquid-biopsy.png").write_bytes(b"png")
    (dist / "liquid-agent-drop-logo-v3.png").write_bytes(b"png")
    launcher.write_text(
        "liquid-agent web\nliquid-agent client\nliquid-agent demo-check\nLIQUID_AGENT_NO_OPEN\n",
        encoding="utf-8",
    )
    (repo / "frontend" / "package.json").write_text('{"name":"liquid-agent"}\n', encoding="utf-8")

    report = _web_ui_report(repo)

    assert report["status"] == "ok"
    assert report["js_asset_count"] == 1
    assert report["css_asset_count"] == 1
    assert report["missing"] == []
    assert report["missing_references"] == []


def test_web_ui_report_flags_missing_frontend_assets(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    dist = repo / "frontend" / "dist"
    launcher = repo / "frontend" / "bin" / "liquid-agent.mjs"
    dist.mkdir(parents=True)
    launcher.parent.mkdir(parents=True)
    (dist / "index.html").write_text('<script src="/assets/missing.js"></script>', encoding="utf-8")
    launcher.write_text("liquid-agent web\n", encoding="utf-8")

    report = _web_ui_report(repo)

    assert report["status"] == "failed"
    assert "frontend/dist/assets" in report["missing"]
    assert "frontend/dist/liquid-biopsy.png" in report["missing"]
    assert "/assets/missing.js" in report["missing_references"]
    assert report["launcher_checks"]["client_command"] is False


def test_web_backend_smoke_report_exercises_static_session_and_skills() -> None:
    report = _web_backend_smoke_report()

    assert report["status"] == "ok", {
        "failed_checks": [name for name, passed in report.get("checks", {}).items() if not passed],
        "details": report.get("details"),
        "error": report.get("error"),
    }
    checks = report["checks"]
    assert checks["health"] is True
    assert checks["public_health_cors_probe"] is True
    assert checks["public_health_cors_preflight"] is True
    assert checks["public_health_cors_limited_to_health"] is True
    assert checks["static_index"] is True
    assert checks["background_image"] is True
    assert checks["logo"] is True
    assert checks["favicon"] is True
    assert checks["session_create"] is True
    assert checks["session_llm_disabled"] is True
    assert checks["skills_endpoint"] is True
    assert checks["source_attach_absolute_path"] is True
    assert checks["source_scan"] is True
    assert checks["autopilot_job_completed"] is True
    assert checks["autopilot_results_artifacts"] is True
    assert checks["skills_ingest_endpoint"] is True
    assert checks["skills_remember_professional_endpoint"] is True
    assert checks["skills_remember_personal_endpoint"] is True
    assert checks["skills_library_updates"] is True
    assert checks["page_lifecycle"] is True


def test_node_cli_smoke_report_exercises_npm_owned_terminal_commands() -> None:
    report = _node_cli_smoke_report()

    assert report["status"] == "ok"
    checks = report["checks"]
    assert checks["launcher_env_inference"] is True
    assert checks["installer_shims_generated"] is True
    assert checks["installer_shim_help"] is True
    assert checks["installer_conda_env_capture"] is True
    assert checks["help"] is True
    assert checks["llm_status"] is True
    assert checks["skills_root"] is True
    assert checks["skills_list"] is True
    assert checks["skills_show"] is True
    assert checks["skills_ingest"] is True
    assert checks["skills_remember"] is True
    assert checks["skills_preference"] is True
    assert checks["skills_context"] is True
    assert checks["methods_json"] is True
    assert checks["assistant_planning"] is True
    assert checks["assistant_joint_planning"] is True

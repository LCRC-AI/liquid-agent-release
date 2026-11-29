from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import Any, Iterable

from liquidbiopsy_agent.agent.skills import (
    SKILLS_ROOT_ENV,
    ensure_user_skill_root,
    get_skill_context,
    ingest_skill_source,
    list_skill_documents,
    read_skill_document,
    remember_professional_observation,
    remember_user_preference,
)
from liquidbiopsy_agent.utils.storage import DATA_ROOT_ENV, get_data_root
from liquidbiopsy_agent.utils.documentation import public_documentation_paths
from liquidbiopsy_agent.web.output_browser import collect_results


@dataclass(frozen=True)
class DemoDatasetSpec:
    key: str
    label: str
    relative_path: str
    expected_any: tuple[str, ...]
    required: bool = True


DEFAULT_DEMO_DATASETS: tuple[DemoDatasetSpec, ...] = (
    DemoDatasetSpec(
        key="fragmentomics",
        label="Fragmentomics / raw signal",
        relative_path="datasets/geo/GSE171434",
        expected_any=(
            "cfdna_raw_signal__sample_summary",
            "cfdna_raw_signal__sample_bin_heatmap.png",
            "cfdna_raw_signal__genomewide_profile.png",
        ),
    ),
    DemoDatasetSpec(
        key="cnv",
        label="CNV matrix",
        relative_path="datasets/geo/GSE186573",
        expected_any=(
            "cfdna_cnv_matrix__sample_summary",
            "cfdna_cnv_matrix__heatmap.png",
        ),
    ),
    DemoDatasetSpec(
        key="methylation",
        label="Methylation matrix",
        relative_path="datasets/geo/GSE186575",
        expected_any=(
            "cfdna_methylation_matrix__sample_summary",
            "cfdna_methylation_matrix__heatmap.png",
        ),
    ),
    DemoDatasetSpec(
        key="methylation-array",
        label="Methylation array",
        relative_path="datasets/geo/GSE214344",
        expected_any=(
            "cfdna_methylation_matrix__sample_summary",
            "cfdna_methylation_matrix__heatmap.png",
        ),
    ),
    DemoDatasetSpec(
        key="variant",
        label="Variant / ctDNA panel",
        relative_path="datasets/project/msk_access_2021",
        expected_any=(
            "cfdna_raw_variants__sample_summary",
            "cfdna_raw_variants__vaf_distribution.png",
            "cfdna_raw_variants__gene_recurrence",
        ),
    ),
)

_DEMO_GALLERY_ROUTES = {
    "fragmentomics": "#/gallery/fragmentomics",
    "cnv": "#/gallery/cnv",
    "methylation": "#/gallery/methylation",
    "methylation-array": "#/gallery/methylation-array",
    "variant": "#/gallery/variant",
}

_SUPPORTING_GALLERY_ROUTES = {
    "joint": {
        "key": "joint",
        "label": "Joint sources",
        "route": "#/gallery/joint",
        "dataset_path": "temporary two-source joint autopilot smoke",
        "showcase_artifacts": [
            {
                "kind": "report",
                "name": "joint_autopilot_report.md",
                "path": "assistant/joint_reports/joint_autopilot_report_*.md",
                "mime": "text/markdown",
                "size_bytes": 0,
            },
            {
                "kind": "table",
                "name": "joint_source_inventory.csv",
                "path": "assistant/joint_reports/joint_source_inventory_*.csv",
                "mime": "text/csv",
                "size_bytes": 0,
            },
            {
                "kind": "metadata",
                "name": "joint_source_inventory.json",
                "path": "assistant/joint_reports/joint_source_inventory_*.json",
                "mime": "application/json",
                "size_bytes": 0,
            },
        ],
    },
    "skills": {
        "key": "skills",
        "label": "Skill memory",
        "route": "#/gallery/skills",
        "dataset_path": "temporary skill-learning smoke",
        "showcase_artifacts": [
            {
                "kind": "report",
                "name": "learned_skill/SKILL.md",
                "path": "skills/demo-skill-smoke/SKILL.md",
                "mime": "text/markdown",
                "size_bytes": 0,
            },
            {
                "kind": "metadata",
                "name": "skill_context_trace.json",
                "path": "skill_context_trace.json",
                "mime": "application/json",
                "size_bytes": 0,
            },
            {
                "kind": "report",
                "name": "skill_guided_plan.md",
                "path": "skill_guided_plan.md",
                "mime": "text/markdown",
                "size_bytes": 0,
            },
        ],
    },
}

EXPECTED_DEFAULT_SKILLS = {
    "liquid-biopsy-analysis",
    "genomics-epigenomics",
    "genetics-dna-analysis",
    "cancer-research",
}

_FORBIDDEN_PRODUCT_SCOPE_TERMS = (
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

_EXTERNAL_RESULT_MARKERS = (
    "/article_archive/",
    "/article-archive/",
    "/cached_page/",
    "/cached-page/",
    "/landing_pages/",
    "/landing-page/",
    "/landing_site/",
    "/landing-site/",
    "/external_pages/",
    "/external-pages/",
    "/external_sites/",
    "/downloaded_pages/",
    "/downloaded-pages/",
    "/cached_pages/",
    "/browser_cache/",
    "/browser-cache/",
    "/external_html/",
    "/external-html/",
    "/html_pages/",
    "/html-pages/",
    "/metadata/",
    "/publication_pages/",
    "/publication-pages/",
    "/publication_site/",
    "/publication-site/",
    "/pubmed_cache/",
    "/pubmed-cache/",
    "/source_pages/",
    "/source-pages/",
    "/source_site/",
    "/source-site/",
    "/source_sites/",
    "/source-sites/",
    "/site/",
    "/sites/",
    "/suppl/",
    "/supplement/",
    "/supplements/",
    "/supplementary/",
    "/soft/",
    "/webpage/",
    "/webpages/",
    "/website/",
    "/websites/",
)

_SHOWCASE_KIND_ORDER = ("report", "table", "figure", "interactive", "metadata")

_SHOWCASE_NAME_PRIORITIES: tuple[tuple[str, int], ...] = (
    ("autopilot_report", 0),
    ("assistant_review", 2),
    ("liquid_biopsy_method_advice", 4),
    ("analysis_summary", 8),
    ("sample_summary", 10),
    ("grouped_summary", 12),
    ("source_inventory", 14),
    ("joint_run_summary", 16),
    ("projection_interactive", 20),
    ("heatmap_interactive", 22),
    ("vaf_distribution_interactive", 24),
    ("sample_bin_heatmap_interactive", 26),
    ("genomewide_profile_interactive", 28),
    ("heatmap", 30),
    ("boxplot", 32),
    ("length_distribution", 34),
    ("gene_recurrence", 36),
    ("metric_rank", 40),
    ("manifest", 44),
)


class _NullConsole:
    def print(self, *_args: Any, **_kwargs: Any) -> None:
        return None


@contextmanager
def _temporary_data_root(data_root: str | Path | None) -> Iterable[None]:
    if data_root is None:
        yield
        return
    previous = os.environ.get(DATA_ROOT_ENV)
    os.environ[DATA_ROOT_ENV] = str(Path(data_root).expanduser().resolve())
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(DATA_ROOT_ENV, None)
        else:
            os.environ[DATA_ROOT_ENV] = previous


@contextmanager
def _quiet_runtime_output() -> Iterable[StringIO]:
    """Capture noisy smoke-test output while preserving warning/error logs."""
    stream = StringIO()
    previous_disable_level = logging.root.manager.disable
    logging.disable(logging.INFO)
    try:
        with redirect_stdout(stream), redirect_stderr(stream):
            yield stream
    finally:
        logging.disable(previous_disable_level)


def _looks_like_external_artifact(path: str) -> bool:
    normalized = "/" + path.replace("\\", "/").lstrip("/")
    if any(marker in normalized for marker in _EXTERNAL_RESULT_MARKERS):
        return True
    name = Path(path).name.lower()
    return name.startswith("geo_") or any(
        marker in name
        for marker in (
            "article",
            "external",
            "landing",
            "ncbi",
            "paper",
            "pmc",
            "publication",
            "pubmed",
            "supplement",
            "webpage",
            "website",
        )
    )


def _project_root_from_source() -> Path | None:
    root = Path(__file__).resolve().parents[2]
    if (root / "pyproject.toml").exists() and (root / "src" / "liquidbiopsy_agent").exists():
        return root
    return None


def _iter_product_scope_files(repo_root: Path) -> Iterable[Path]:
    direct_paths = (
        "README.md",
        "README.full.md",
        "pyproject.toml",
        "scripts/README.md",
        "mkdocs.yml",
        "frontend/bin/liquid-agent.mjs",
        "src/liquidbiopsy_agent.egg-info/PKG-INFO",
    )
    for rel in direct_paths:
        path = repo_root / rel
        if path.exists():
            yield path
    for folder, pattern in (
        ("skills", "SKILL.md"),
        ("frontend/src", "*.*"),
    ):
        base = repo_root / folder
        if base.exists():
            yield from sorted(path for path in base.rglob(pattern) if path.is_file())
    yield from public_documentation_paths(repo_root)


def _product_scope_report(repo_root: Path | None = None) -> dict[str, Any]:
    root = repo_root or _project_root_from_source()
    if root is None:
        return {
            "status": "skipped",
            "reason": "source repository files are not available in this installation",
            "checked_file_count": 0,
            "offenders": [],
        }
    offenders: list[str] = []
    checked = 0
    for path in _iter_product_scope_files(root):
        checked += 1
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        for term in _FORBIDDEN_PRODUCT_SCOPE_TERMS:
            # Match ASCII capability words as tokens.  Short terms such as
            # ``tile`` and ``slide`` otherwise produce false positives in
            # ordinary product copy and filenames (for example ``multilevel``).
            # Hyphenated legacy names still match because ``-`` is a boundary.
            if term == "pathologic":
                matched = bool(re.search(r"(?<![a-z])pathologic(?:al)?(?![a-z])", text))
            elif term.isascii():
                matched = bool(re.search(rf"(?<![a-z]){re.escape(term)}(?![a-z])", text))
            else:
                matched = term in text
            if matched:
                offenders.append(f"{path.relative_to(root)} contains {term!r}")
    return {
        "status": "failed" if offenders else "ok",
        "checked_file_count": checked,
        "offenders": offenders[:50],
    }


def _web_ui_report(repo_root: Path | None = None) -> dict[str, Any]:
    root = repo_root or _project_root_from_source()
    if root is None:
        return {
            "status": "skipped",
            "reason": "source repository files are not available in this installation",
            "dist": "",
            "missing": [],
            "asset_count": 0,
        }

    frontend = root / "frontend"
    dist = frontend / "dist"
    index = dist / "index.html"
    assets_dir = dist / "assets"
    launcher = frontend / "bin" / "liquid-agent.mjs"
    package_json = frontend / "package.json"
    required = [
        index,
        assets_dir,
        dist / "liquid-biopsy.png",
        dist / "liquid-agent-drop-logo-v3.png",
        launcher,
        package_json,
    ]
    missing = [str(path.relative_to(root)) for path in required if not path.exists()]
    asset_files = sorted(path for path in assets_dir.glob("*") if path.is_file()) if assets_dir.is_dir() else []
    js_assets = [path for path in asset_files if path.suffix == ".js"]
    css_assets = [path for path in asset_files if path.suffix == ".css"]
    if not js_assets:
        missing.append("frontend/dist/assets/*.js")
    if not css_assets:
        missing.append("frontend/dist/assets/*.css")

    referenced_assets: list[str] = []
    missing_references: list[str] = []
    if index.is_file():
        text = index.read_text(encoding="utf-8", errors="ignore")
        referenced_assets = sorted(set(re.findall(r"/assets/[^\"']+", text)))
        for asset in referenced_assets:
            target = dist / asset.lstrip("/")
            if not target.is_file():
                missing_references.append(asset)
    else:
        text = ""
    launcher_text = launcher.read_text(encoding="utf-8", errors="ignore") if launcher.is_file() else ""
    launcher_checks = {
        "web_command": "liquid-agent web" in launcher_text,
        "client_command": "liquid-agent client" in launcher_text,
        "demo_check_command": "liquid-agent demo-check" in launcher_text,
        "auto_open_control": "LIQUID_AGENT_NO_OPEN" in launcher_text,
    }
    if not all(launcher_checks.values()):
        missing.append("frontend/bin/liquid-agent.mjs expected browser command help")

    return {
        "status": "failed" if missing or missing_references else "ok",
        "dist": str(dist),
        "missing": missing[:50],
        "missing_references": missing_references[:50],
        "asset_count": len(asset_files),
        "js_asset_count": len(js_assets),
        "css_asset_count": len(css_assets),
        "referenced_assets": referenced_assets[:20],
        "launcher_checks": launcher_checks,
    }


_WEB_SMOKE_JOB_TIMEOUT_SECONDS = 90


def _web_backend_smoke_report() -> dict[str, Any]:
    """Exercise the local FastAPI app without binding a network port."""
    try:
        from fastapi.testclient import TestClient

        from liquidbiopsy_agent.web.app import create_app

        checks: dict[str, bool] = {}
        details: dict[str, Any] = {}

        with tempfile.TemporaryDirectory(prefix="liquid-agent-web-backend-smoke-") as tmp, _temporary_skill_root() as skill_root:
            tmp_path = Path(tmp).resolve()
            data_root = tmp_path / "data-root"
            source_dir = tmp_path / "selected-source"
            data_root.mkdir(parents=True, exist_ok=True)
            source_dir.mkdir(parents=True, exist_ok=True)
            (source_dir / "fragments.bed").write_text("chr1\t10\t80\nchr1\t120\t180\n", encoding="utf-8")
            (source_dir / "metadata.csv").write_text("sample_id,group\nfragments,A\n", encoding="utf-8")
            skill_source = tmp_path / "web_skill_note.txt"
            skill_source.write_text(
                "For cfDNA fragmentomics review, inspect fragment-size QC and generated figures before interpretation.",
                encoding="utf-8",
            )
            details["temporary_data_root"] = str(data_root)
            details["temporary_source_dir"] = str(source_dir)
            details["temporary_skill_root"] = str(skill_root)

            with _temporary_data_root(data_root):
                client = TestClient(create_app())

                health = client.get("/api/system/health")
                details["health_status_code"] = health.status_code
                health_payload = health.json() if health.status_code == 200 else {}
                checks["health"] = health.status_code == 200 and health_payload.get("app") == "liquidbiopsy-agent-web"

                public_health = client.get("/api/system/health", headers={"Origin": "https://portal.example"})
                public_health_payload = public_health.json() if public_health.status_code == 200 else {}
                details["public_health_status_code"] = public_health.status_code
                details["public_health_cors_origin"] = public_health.headers.get("access-control-allow-origin")
                checks["public_health_cors_probe"] = (
                    public_health.status_code == 200
                    and public_health_payload.get("status") == "ok"
                    and public_health_payload.get("app") == "liquidbiopsy-agent-web"
                    and public_health.headers.get("access-control-allow-origin") == "*"
                    and "access-control-allow-credentials" not in public_health.headers
                )

                public_health_preflight = client.options(
                    "/api/system/health",
                    headers={
                        "Origin": "https://portal.example",
                        "Access-Control-Request-Method": "GET",
                    },
                )
                details["public_health_preflight_status_code"] = public_health_preflight.status_code
                details["public_health_preflight_origin"] = public_health_preflight.headers.get("access-control-allow-origin")
                details["public_health_preflight_methods"] = public_health_preflight.headers.get("access-control-allow-methods", "")
                checks["public_health_cors_preflight"] = (
                    public_health_preflight.status_code == 204
                    and public_health_preflight.headers.get("access-control-allow-origin") == "*"
                    and "GET" in public_health_preflight.headers.get("access-control-allow-methods", "")
                    and "OPTIONS" in public_health_preflight.headers.get("access-control-allow-methods", "")
                    and "access-control-allow-credentials" not in public_health_preflight.headers
                )

                non_health_cors_probe = client.post("/api/session", json={}, headers={"Origin": "https://portal.example"})
                details["non_health_cors_probe_status_code"] = non_health_cors_probe.status_code
                details["non_health_cors_probe_origin"] = non_health_cors_probe.headers.get("access-control-allow-origin")
                checks["public_health_cors_limited_to_health"] = (
                    non_health_cors_probe.status_code == 403
                    and non_health_cors_probe.headers.get("access-control-allow-origin") != "*"
                )

                root = client.get("/")
                details["root_status_code"] = root.status_code
                details["root_content_type"] = root.headers.get("content-type", "")
                checks["static_index"] = root.status_code == 200 and "text/html" in details["root_content_type"]

                background = client.get("/liquid-biopsy.png")
                logo = client.get("/liquid-agent-drop-logo-v3.png")
                favicon = client.get("/favicon.ico")
                checks["background_image"] = background.status_code == 200 and background.headers.get("content-type", "").startswith("image/")
                checks["logo"] = logo.status_code == 200 and logo.headers.get("content-type", "").startswith("image/png")
                checks["favicon"] = favicon.status_code == 200 and favicon.headers.get("content-type", "").startswith("image/png")
                details["static_status_codes"] = {
                    "liquid-biopsy.png": background.status_code,
                    "liquid-agent-drop-logo-v3.png": logo.status_code,
                    "favicon.ico": favicon.status_code,
                }

                session = client.post("/api/session", json={"data_root": str(data_root)})
                session_payload = session.json() if session.status_code == 200 else {}
                session_id = str(session_payload.get("session_id") or "")
                details["session_status_code"] = session.status_code
                checks["session_create"] = (
                    session.status_code == 200
                    and bool(session_id)
                    and bool(session_payload.get("llm_provider"))
                    and bool(session_payload.get("llm_model"))
                )

                patched = client.patch(f"/api/session/{session_id}", json={"llm_provider": "none", "llm_model": None}) if session_id else None
                details["session_patch_status_code"] = getattr(patched, "status_code", None)
                patched_payload = patched.json() if getattr(patched, "status_code", None) == 200 else {}
                checks["session_llm_disabled"] = (
                    getattr(patched, "status_code", None) == 200
                    and patched_payload.get("llm_provider") == "none"
                )

                skills = client.get("/api/skills")
                skills_payload = skills.json() if skills.status_code == 200 else {}
                details["skills_status_code"] = skills.status_code
                checks["skills_endpoint"] = skills.status_code == 200 and isinstance(skills_payload, dict)

                added_source = client.post(f"/api/session/{session_id}/sources", json={"path": str(source_dir)}) if session_id else None
                added_source_payload = added_source.json() if getattr(added_source, "status_code", None) == 200 else {}
                details["source_attach_status_code"] = getattr(added_source, "status_code", None)
                checks["source_attach_absolute_path"] = (
                    getattr(added_source, "status_code", None) == 200
                    and (added_source_payload.get("sources") or [{}])[0].get("path") == str(source_dir)
                )

                scanned = client.post(f"/api/session/{session_id}/scan") if session_id else None
                scanned_payload = scanned.json() if getattr(scanned, "status_code", None) == 200 else {}
                details["scan_status_code"] = getattr(scanned, "status_code", None)
                checks["source_scan"] = (
                    getattr(scanned, "status_code", None) == 200
                    and bool((scanned_payload.get("profile") or {}).get("dataset_name"))
                    and bool((scanned_payload.get("plan") or {}).get("tasks"))
                )

                started_autopilot = (
                    client.post(f"/api/session/{session_id}/autopilot?max_steps=2")
                    if session_id
                    else None
                )
                started_autopilot_payload = started_autopilot.json() if getattr(started_autopilot, "status_code", None) == 200 else {}
                job_id = str(started_autopilot_payload.get("job_id") or "")
                details["autopilot_start_status_code"] = getattr(started_autopilot, "status_code", None)
                details["autopilot_job_id"] = job_id
                job_payload: dict[str, Any] = {}
                if job_id:
                    wait_started = time.monotonic()
                    deadline = wait_started + _WEB_SMOKE_JOB_TIMEOUT_SECONDS
                    details["autopilot_wait_timed_out"] = False
                    while True:
                        job_response = client.get(f"/api/jobs/{job_id}")
                        details["autopilot_poll_status_code"] = job_response.status_code
                        if job_response.status_code != 200:
                            break
                        job_payload = job_response.json()
                        if job_payload.get("status") in {"completed", "failed", "cancelled"}:
                            break
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            details["autopilot_wait_timed_out"] = True
                            # This job belongs to the smoke's temporary source.
                            cancelled = client.post(f"/api/jobs/{job_id}/cancel?force=true", json={})
                            details["autopilot_cancel_status_code"] = cancelled.status_code
                            break
                        time.sleep(min(0.25, remaining))
                    details["autopilot_wait_seconds"] = round(time.monotonic() - wait_started, 3)
                details["autopilot_job_status"] = job_payload.get("status")
                autopilot_result = job_payload.get("result") or {}
                checks["autopilot_job_completed"] = (
                    getattr(started_autopilot, "status_code", None) == 200
                    and job_payload.get("status") == "completed"
                    and Path(str(autopilot_result.get("report_path") or "")).is_file()
                    and int(autopilot_result.get("failed_task_count") or 0) == 0
                )

                results_after_run = client.get(f"/api/session/{session_id}/results") if session_id else None
                results_payload = results_after_run.json() if getattr(results_after_run, "status_code", None) == 200 else {}
                result_artifacts = results_payload.get("artifacts") or []
                result_names = {str(item.get("name") or "") for item in result_artifacts}
                result_paths = {str(item.get("path") or "") for item in result_artifacts}
                details["results_after_autopilot_status_code"] = getattr(results_after_run, "status_code", None)
                details["results_after_autopilot_count"] = len(result_artifacts)
                checks["autopilot_results_artifacts"] = (
                    getattr(results_after_run, "status_code", None) == 200
                    and any(name.startswith("autopilot_report_") for name in result_names)
                    and any("cfdna_" in path or "cohort_summary" in path for path in result_paths)
                )

                ingested = client.post(
                    f"/api/session/{session_id}/skills/ingest",
                    json={
                        "source": str(skill_source),
                        "title": "Web Backend Skill Smoke",
                        "skill_id": "web-backend-skill-smoke",
                        "domains": ["fragmentomics"],
                    },
                ) if session_id else None
                ingested_payload = ingested.json() if getattr(ingested, "status_code", None) == 200 else {}
                details["skills_ingest_status_code"] = getattr(ingested, "status_code", None)
                checks["skills_ingest_endpoint"] = (
                    getattr(ingested, "status_code", None) == 200
                    and (ingested_payload.get("skill") or {}).get("skill_id") == "web-backend-skill-smoke"
                    and (ingested_payload.get("skill") or {}).get("used_llm") is False
                    and Path(str((ingested_payload.get("skill") or {}).get("path") or "")).is_file()
                )

                remembered = client.post(
                    f"/api/session/{session_id}/skills/remember",
                    json={
                        "note": "Inspect fragment-size summaries before interpreting projection plots.",
                        "domains": ["fragmentomics", "professional practice"],
                    },
                ) if session_id else None
                remembered_payload = remembered.json() if getattr(remembered, "status_code", None) == 200 else {}
                details["skills_remember_professional_status_code"] = getattr(remembered, "status_code", None)
                checks["skills_remember_professional_endpoint"] = (
                    getattr(remembered, "status_code", None) == 200
                    and (remembered_payload.get("skill") or {}).get("skill_id") == "professional-practice-notes"
                )

                preference = client.post(
                    f"/api/session/{session_id}/skills/remember",
                    json={
                        "note": "My preference is to show figures before long tables during demos.",
                        "domains": ["personal preference", "demo"],
                        "memory_type": "personal",
                    },
                ) if session_id else None
                preference_payload = preference.json() if getattr(preference, "status_code", None) == 200 else {}
                details["skills_remember_personal_status_code"] = getattr(preference, "status_code", None)
                checks["skills_remember_personal_endpoint"] = (
                    getattr(preference, "status_code", None) == 200
                    and (preference_payload.get("skill") or {}).get("skill_id") == "user-workflow-preferences"
                )

                library_after = client.get("/api/skills")
                library_after_payload = library_after.json() if library_after.status_code == 200 else {}
                learned_ids = {item.get("skill_id") for item in library_after_payload.get("skills", []) if item.get("source") == "user"}
                details["skills_library_after_status_code"] = library_after.status_code
                details["skills_library_user_ids"] = sorted(str(item) for item in learned_ids)
                checks["skills_library_updates"] = (
                    library_after.status_code == 200
                    and {"web-backend-skill-smoke", "professional-practice-notes", "user-workflow-preferences"}.issubset(learned_ids)
                )

                page_open = client.post("/api/system/page-open", json={"client_id": "demo-check"})
                heartbeat = client.post("/api/system/heartbeat", json={"client_id": "demo-check"})
                page_close = client.post("/api/system/page-close", json={"client_id": "demo-check"})
                checks["page_lifecycle"] = (
                    page_open.status_code == 200
                    and heartbeat.status_code == 200
                    and page_close.status_code == 200
                    and page_close.json().get("status") == "ok"
                )

        return {
            "status": "ok" if all(checks.values()) else "failed",
            "checks": checks,
            "details": details,
        }
    except Exception as exc:
        return {
            "status": "failed",
            "error": str(exc),
            "checks": {},
            "details": {},
        }


def _node_cli_smoke_report(repo_root: Path | None = None) -> dict[str, Any]:
    """Exercise npm-owned non-interactive CLI commands through the Node launcher."""
    root = repo_root or _project_root_from_source()
    if root is None:
        return {
            "status": "skipped",
            "reason": "source repository files are not available in this installation",
            "checks": {},
            "details": {},
        }

    node = shutil.which("node")
    if node is None:
        sibling_node = Path(sys.executable).resolve().parent / "node"
        if sibling_node.is_file() and os.access(sibling_node, os.X_OK):
            node = str(sibling_node)
    launcher = root / "frontend" / "bin" / "liquid-agent.mjs"
    if not launcher.is_file():
        return {
            "status": "failed",
            "error": f"Node launcher not found: {launcher}",
            "checks": {},
            "details": {"launcher": str(launcher)},
        }
    if node is None:
        return {
            "status": "failed",
            "error": "node is not available on PATH",
            "checks": {},
            "details": {"launcher": str(launcher)},
        }

    with tempfile.TemporaryDirectory(prefix="liquid-agent-node-cli-smoke-") as tmp:
        tmp_path = Path(tmp).resolve()
        skill_root = tmp_path / "skills"
        data_root = tmp_path / "data"
        data_root.mkdir(parents=True, exist_ok=True)
        env = {
            **os.environ,
            "PATH": f"{Path(node).parent}{os.pathsep}{os.environ.get('PATH', '')}",
            "LIQUID_AGENT_NO_BANNER": "1",
            "LIQUID_AGENT_PYTHON": sys.executable,
            "LIQUIDBIOPSY_LLM_PROVIDER": "none",
            "LIQUID_BIOPSY_SKILLS_ROOT": str(skill_root),
            "LIQUID_BIOPSY_DATA_ROOT": str(data_root),
        }

        details: dict[str, Any] = {
            "node": node,
            "launcher": str(launcher),
            "temporary_skill_root": str(skill_root),
        }
        checks: dict[str, bool] = {}
        planning_dataset = data_root / "cli_planning_demo"
        planning_dataset.mkdir(parents=True, exist_ok=True)
        (planning_dataset / "sample_a.bed").write_text("chr1\t10\t80\nchr1\t120\t180\n", encoding="utf-8")
        (planning_dataset / "metadata.csv").write_text("sample_id,group\nsample_a,A\n", encoding="utf-8")
        joint_parent = data_root / "cli_joint_demo"
        joint_a = joint_parent / "cohort_a"
        joint_b = joint_parent / "cohort_b"
        joint_a.mkdir(parents=True, exist_ok=True)
        joint_b.mkdir(parents=True, exist_ok=True)
        (joint_a / "cohort_a.bed").write_text("chr1\t10\t80\nchr1\t120\t180\n", encoding="utf-8")
        (joint_a / "metadata.csv").write_text("sample_id,group\ncohort_a,A\n", encoding="utf-8")
        (joint_b / "cohort_b.bed").write_text("chr1\t20\t90\nchr1\t140\t220\n", encoding="utf-8")
        (joint_b / "metadata.csv").write_text("sample_id,group\ncohort_b,B\n", encoding="utf-8")
        skill_source = tmp_path / "liquid_biopsy_paper_note.md"
        skill_source.write_text(
            (
                "cfDNA fragmentomics papers emphasize fragment length QC, assay-family checks, "
                "copy-number artifact review, and conservative interpretation before claiming "
                "group separation from exploratory plots."
            ),
            encoding="utf-8",
        )

        def run_cli(*args: str, timeout: int = 25) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [node, str(launcher), *args],
                cwd=root,
                env=env,
                text=True,
                capture_output=True,
                check=False,
                timeout=timeout,
            )

        def parse_json(result: subprocess.CompletedProcess[str]) -> Any:
            return json.loads(result.stdout)

        try:
            fake_env_bin = tmp_path / "miniconda3" / "envs" / "demo_env" / "bin"
            fake_env_bin.mkdir(parents=True, exist_ok=True)
            fake_launcher = fake_env_bin / "liquid-agent.mjs"
            fake_launcher.write_text(launcher.read_text(encoding="utf-8"), encoding="utf-8")
            launcher_debug_env = {
                key: value
                for key, value in env.items()
                if key
                not in {
                    "CONDA_DEFAULT_ENV",
                    "CONDA_PREFIX",
                    "LIQUID_AGENT_ALREADY_IN_ENV",
                    "LIQUID_AGENT_ENV",
                    "LIQUID_AGENT_PYTHON",
                }
            }
            launcher_debug_env["LIQUID_AGENT_LAUNCH_DEBUG"] = "1"
            launcher_debug_result = subprocess.run(
                [node, str(fake_launcher)],
                cwd=root,
                env=launcher_debug_env,
                text=True,
                capture_output=True,
                check=False,
                timeout=20,
            )
            details["launcher_env_inference_returncode"] = launcher_debug_result.returncode
            details["launcher_env_inference_stdout"] = launcher_debug_result.stdout
            checks["launcher_env_inference"] = (
                launcher_debug_result.returncode == 0 and '"envName": "demo_env"' in launcher_debug_result.stdout
            )

            install_script = root / "scripts" / "install_liquid_agent_cli.sh"
            shim_bin = tmp_path / "installed-bin"
            install_env = {
                **env,
                "LIQUID_AGENT_GLOBAL_BIN": str(shim_bin),
                "LIQUID_AGENT_SKIP_DEPENDENCY_INSTALL": "1",
            }
            install_result = subprocess.run(
                ["bash", str(install_script), "--user-data-dir", str(tmp_path / "installed-user-data")],
                cwd=root,
                env=install_env,
                text=True,
                capture_output=True,
                check=False,
                timeout=45,
            )
            details["installer_returncode"] = install_result.returncode
            details["installer_stdout_excerpt"] = install_result.stdout[-1000:]
            details["installer_stderr_excerpt"] = install_result.stderr[-1000:]
            expected_shims = ["liquid-agent", "liq", "liquid-web", "liquid-portal", "liquid-client", "liquidbiopsy-agent"]
            shim_contents: dict[str, str] = {}
            for command_name in expected_shims:
                shim_path = shim_bin / command_name
                if shim_path.is_file():
                    shim_contents[command_name] = shim_path.read_text(encoding="utf-8", errors="replace")
            details["installer_shims"] = sorted(shim_contents)
            checks["installer_shims_generated"] = (
                install_result.returncode == 0
                and set(expected_shims).issubset(shim_contents)
                and all("LIQUID_AGENT_INVOKED_AS" in text for text in shim_contents.values())
                and all("liquid-agent-launch.mjs" in text for text in shim_contents.values())
                and "frontend/bin/liquid-agent.mjs" in (shim_bin / "liquid-agent-launch.mjs").read_text()
            )

            installed_help = subprocess.run(
                [str(shim_bin / "liquid-agent"), "--help"],
                cwd=root,
                env={**install_env, "LIQUID_AGENT_NO_BANNER": "1"},
                text=True,
                capture_output=True,
                check=False,
                timeout=45,
            ) if checks["installer_shims_generated"] else None
            details["installer_help_returncode"] = getattr(installed_help, "returncode", None)
            checks["installer_shim_help"] = (
                getattr(installed_help, "returncode", None) == 0
                and "liquid-agent web" in str(getattr(installed_help, "stdout", ""))
                and "starting local web console" not in (
                    str(getattr(installed_help, "stdout", "")) + str(getattr(installed_help, "stderr", ""))
                )
            )

            fake_conda = tmp_path / "fake-miniconda" / "bin" / "conda"
            fake_conda.parent.mkdir(parents=True, exist_ok=True)
            fake_conda.write_text("#!/usr/bin/env bash\necho fake conda should not run >&2\nexit 99\n", encoding="utf-8")
            fake_conda.chmod(0o755)
            conda_shim_bin = tmp_path / "installed-conda-bin"
            conda_install_env = {
                key: value
                for key, value in env.items()
                if key
                not in {
                    "CONDA_DEFAULT_ENV",
                    "CONDA_EXE",
                    "CONDA_PREFIX",
                    "LIQUID_AGENT_ENV",
                    "LIQUID_AGENT_PYTHON",
                }
            }
            conda_install_env.update(
                {
                    "CONDA_EXE": str(fake_conda),
                    "CONDA_DEFAULT_ENV": "demo_user_env",
                    "CONDA_PREFIX": sys.prefix,
                    "LIQUID_AGENT_PYTHON": sys.executable,
                    "LIQUID_AGENT_GLOBAL_BIN": str(conda_shim_bin),
                    "LIQUID_AGENT_SKIP_DEPENDENCY_INSTALL": "1",
                }
            )
            conda_install_result = subprocess.run(
                ["bash", str(install_script), "--user-data-dir", str(tmp_path / "installed-conda-user-data")],
                cwd=root,
                env=conda_install_env,
                text=True,
                capture_output=True,
                check=False,
                timeout=45,
            )
            conda_shim_text = (
                (conda_shim_bin / "liquid-agent-launch.mjs").read_text(encoding="utf-8", errors="replace")
                if (conda_shim_bin / "liquid-agent-launch.mjs").is_file()
                else ""
            )
            details["installer_conda_env_capture_returncode"] = conda_install_result.returncode
            details["installer_conda_env_capture_stdout_excerpt"] = conda_install_result.stdout[-1000:]
            checks["installer_conda_env_capture"] = (
                conda_install_result.returncode == 0
                and json.dumps(str(fake_conda)) in conda_shim_text
                and json.dumps(sys.prefix) in conda_shim_text
                and "'--prefix', config.prefix" in conda_shim_text
            )

            help_result = run_cli("--help")
            details["help_returncode"] = help_result.returncode
            checks["help"] = (
                help_result.returncode == 0
                and "Usage" in help_result.stdout
                and "liquid-agent client" in help_result.stdout
                and "liquid-agent skills" in help_result.stdout
            )

            llm_result = run_cli("llm-status")
            details["llm_status_returncode"] = llm_result.returncode
            llm_payload = parse_json(llm_result) if llm_result.returncode == 0 else {}
            checks["llm_status"] = (
                llm_result.returncode == 0
                and llm_payload.get("provider") == "none"
                and llm_payload.get("enabled") is False
            )

            root_result = run_cli("skills", "root", "--json")
            details["skills_root_returncode"] = root_result.returncode
            root_payload = parse_json(root_result) if root_result.returncode == 0 else {}
            checks["skills_root"] = root_result.returncode == 0 and root_payload.get("user_skill_root") == str(skill_root)

            list_result = run_cli("skills", "list", "--json")
            details["skills_list_returncode"] = list_result.returncode
            list_payload = parse_json(list_result) if list_result.returncode == 0 else {}
            checks["skills_list"] = (
                list_result.returncode == 0
                and int(list_payload.get("default_count") or 0) >= len(EXPECTED_DEFAULT_SKILLS)
                and EXPECTED_DEFAULT_SKILLS.issubset({item.get("skill_id") for item in list_payload.get("skills", [])})
            )

            show_result = run_cli("skills", "show", "liquid-biopsy-analysis", "--json")
            details["skills_show_returncode"] = show_result.returncode
            show_payload = parse_json(show_result) if show_result.returncode == 0 else {}
            checks["skills_show"] = (
                show_result.returncode == 0
                and show_payload.get("skill_id") == "liquid-biopsy-analysis"
                and "cfDNA" in str(show_payload.get("body") or "")
            )

            ingest_result = run_cli(
                "skills",
                "ingest",
                str(skill_source),
                "--title",
                "Node CLI Paper Note",
                "--skill-id",
                "node-cli-paper-note",
                "--domain",
                "fragmentomics",
                "--json",
            )
            details["skills_ingest_returncode"] = ingest_result.returncode
            ingest_payload = parse_json(ingest_result) if ingest_result.returncode == 0 else {}
            checks["skills_ingest"] = (
                ingest_result.returncode == 0
                and ingest_payload.get("skill_id") == "node-cli-paper-note"
                and ingest_payload.get("used_llm") is False
                and Path(str(ingest_payload.get("path") or "")).is_file()
            )

            remember_result = run_cli(
                "skills",
                "remember",
                "Inspect fragment-size summaries before interpretation.",
                "--domain",
                "fragmentomics",
                "--json",
            )
            details["skills_remember_returncode"] = remember_result.returncode
            remember_payload = parse_json(remember_result) if remember_result.returncode == 0 else {}
            checks["skills_remember"] = (
                remember_result.returncode == 0
                and remember_payload.get("skill_id") == "professional-practice-notes"
                and Path(str(remember_payload.get("path") or "")).is_file()
            )

            preference_result = run_cli(
                "skills",
                "preference",
                "Show figures before long text during investor demos.",
                "--domain",
                "demo",
                "--json",
            )
            details["skills_preference_returncode"] = preference_result.returncode
            preference_payload = parse_json(preference_result) if preference_result.returncode == 0 else {}
            checks["skills_preference"] = (
                preference_result.returncode == 0
                and preference_payload.get("skill_id") == "user-workflow-preferences"
                and Path(str(preference_payload.get("path") or "")).is_file()
            )

            context_result = run_cli("skills", "context", "fragmentomics", "demo", "--json")
            details["skills_context_returncode"] = context_result.returncode
            context_payload = parse_json(context_result) if context_result.returncode == 0 else {}
            context_text = str(context_payload.get("context") or "")
            checks["skills_context"] = (
                context_result.returncode == 0
                and ("Liquid Biopsy Analysis Skill" in context_text or "fragmentomics; default" in context_text)
                and ("Node CLI Paper Note" in context_text or "node-cli-paper-note" in context_text)
                and ("Professional Practice Notes" in context_text or "User Workflow Preferences" in context_text)
            )

            methods_result = run_cli("methods", "--query", "fragmentomics", "--limit", "3", "--json", timeout=40)
            details["methods_returncode"] = methods_result.returncode
            methods_payload = parse_json(methods_result) if methods_result.returncode == 0 else {}
            checks["methods_json"] = (
                methods_result.returncode == 0
                and methods_payload.get("query") == "fragmentomics"
                and len(methods_payload.get("methods") or []) >= 1
            )

            assistant_plan_result = run_cli(
                "assistant",
                "--input",
                "cli_planning_demo",
                "--goal",
                "plan a safe cfDNA analysis demo",
                "--print-only",
                timeout=45,
            )
            details["assistant_plan_returncode"] = assistant_plan_result.returncode
            assistant_text = assistant_plan_result.stdout
            checks["assistant_planning"] = (
                assistant_plan_result.returncode == 0
                and "Project profile:" in assistant_text
                and "Task plan:" in assistant_text
                and "Preprocess Blood Signals" in assistant_text
                and "Run BED Cohort Pipeline" in assistant_text
                and "Skill-guided planning cue" in assistant_text
                and '"provider": "none"' in assistant_text
            )

            joint_plan_result = run_cli(
                "assistant",
                "--input",
                "cli_joint_demo",
                "--goal",
                "joint cfDNA analysis across cohorts",
                "--print-only",
                timeout=45,
            )
            details["assistant_joint_plan_returncode"] = joint_plan_result.returncode
            joint_text = joint_plan_result.stdout
            checks["assistant_joint_planning"] = (
                joint_plan_result.returncode == 0
                and "Joint source profile:" in joint_text
                and "Joint task plan:" in joint_text
                and "Joint source count: 2" in joint_text
                and "cohort_a" in joint_text
                and "cohort_b" in joint_text
                and "Feasible source-specific steps" in joint_text
                and '"provider": "none"' in joint_text
            )
        except Exception as exc:
            return {
                "status": "failed",
                "error": str(exc),
                "checks": checks,
                "details": details,
            }

        return {
            "status": "ok" if all(checks.values()) else "failed",
            "checks": checks,
            "details": details,
        }


def _artifact_showcase_kind(artifact: dict[str, Any]) -> str:
    name = str(artifact.get("name") or "").lower()
    mime = str(artifact.get("mime") or "").lower()
    suffix = Path(name).suffix.lower()
    if suffix in {".html", ".htm"} or "text/html" in mime:
        return "external"
    if suffix in {".csv", ".tsv", ".parquet"} or mime in {"text/csv", "text/tab-separated-values"}:
        return "table"
    if suffix in {".png", ".jpg", ".jpeg", ".svg", ".webp", ".pdf"} or mime.startswith("image/"):
        return "figure"
    if suffix in {".md", ".txt"}:
        return "report"
    if suffix == ".json":
        return "metadata"
    return "metadata"


def _showcase_priority(artifact: dict[str, Any]) -> tuple[int, int, float, str]:
    kind = _artifact_showcase_kind(artifact)
    name = str(artifact.get("name") or "").lower()
    path = str(artifact.get("path") or "").lower()
    kind_rank = _SHOWCASE_KIND_ORDER.index(kind) if kind in _SHOWCASE_KIND_ORDER else len(_SHOWCASE_KIND_ORDER)
    name_rank = min((rank for marker, rank in _SHOWCASE_NAME_PRIORITIES if marker in name or marker in path), default=90)
    modified = float(artifact.get("modified_time") or 0.0)
    return (kind_rank, name_rank, -modified, path)


def _select_showcase_artifacts(artifacts: list[dict[str, Any]], *, per_kind: int = 2, total: int = 8) -> list[dict[str, Any]]:
    """Pick a compact presenter-facing set of generated outputs."""
    by_kind: dict[str, list[dict[str, Any]]] = {kind: [] for kind in _SHOWCASE_KIND_ORDER}
    seen_names: set[tuple[str, str]] = set()
    for artifact in sorted(artifacts, key=_showcase_priority):
        kind = _artifact_showcase_kind(artifact)
        if kind not in by_kind:
            continue
        name = str(artifact.get("name") or "")
        identity = (kind, name.lower())
        if identity in seen_names:
            continue
        if len(by_kind[kind]) >= per_kind:
            continue
        seen_names.add(identity)
        by_kind[kind].append(
            {
                "kind": kind,
                "name": name,
                "path": str(artifact.get("path") or ""),
                "mime": str(artifact.get("mime") or "application/octet-stream"),
                "size_bytes": int(artifact.get("size_bytes") or 0),
            }
        )
    selected: list[dict[str, Any]] = []
    for index in range(per_kind):
        for kind in _SHOWCASE_KIND_ORDER:
            if len(by_kind[kind]) > index:
                selected.append(by_kind[kind][index])
    return selected[:total]


@contextmanager
def _temporary_skill_root() -> Iterable[Path]:
    previous = os.environ.get(SKILLS_ROOT_ENV)
    with tempfile.TemporaryDirectory(prefix="liquid-agent-skill-smoke-") as tmp:
        os.environ[SKILLS_ROOT_ENV] = str(Path(tmp).resolve())
        try:
            yield Path(tmp).resolve()
        finally:
            if previous is None:
                os.environ.pop(SKILLS_ROOT_ENV, None)
            else:
                os.environ[SKILLS_ROOT_ENV] = previous


def _dataset_report(data_root: Path, spec: DemoDatasetSpec) -> dict[str, Any]:
    dataset_path = (data_root / spec.relative_path).resolve()
    report: dict[str, Any] = {
        "key": spec.key,
        "label": spec.label,
        "path": str(dataset_path),
        "relative_path": spec.relative_path,
        "required": spec.required,
        "exists": dataset_path.exists(),
        "artifact_count": 0,
        "matched_expectations": [],
        "missing_expectations": list(spec.expected_any),
        "unexpected_external_artifacts": [],
        "status": "missing",
    }
    if not dataset_path.exists():
        if not spec.required:
            report["status"] = "optional-missing"
        return report

    payload = collect_results(dataset_path=str(dataset_path))
    artifacts = payload.get("artifacts", [])
    paths = [str(item.get("path", "")) for item in artifacts]
    matched = [needle for needle in spec.expected_any if any(needle in path for path in paths)]
    unexpected = [path for path in paths if _looks_like_external_artifact(path)]
    report.update(
        {
            "artifact_count": len(paths),
            "matched_expectations": matched,
            "missing_expectations": [] if matched else list(spec.expected_any),
            "unexpected_external_artifacts": unexpected[:20],
            "sample_artifacts": paths[:8],
            "showcase_artifacts": _select_showcase_artifacts(artifacts),
        }
    )
    if unexpected:
        report["status"] = "failed"
    elif matched:
        report["status"] = "ok"
    else:
        report["status"] = "incomplete"
    return report


def _skills_report() -> dict[str, Any]:
    default_docs = list_skill_documents(include_user=False, include_defaults=True)
    default_ids = {doc.skill_id for doc in default_docs}
    missing_defaults = sorted(EXPECTED_DEFAULT_SKILLS - default_ids)
    user_root = ensure_user_skill_root()
    writable = os.access(user_root, os.W_OK)
    smoke = _skill_learning_smoke_report()
    status = "ok" if not missing_defaults and writable and smoke["status"] == "ok" else "failed"
    return {
        "status": status,
        "default_skill_count": len(default_docs),
        "default_skill_ids": sorted(default_ids),
        "missing_default_skills": missing_defaults,
        "user_skill_root": str(user_root),
        "user_skill_root_writable": writable,
        "skill_learning_smoke": smoke,
    }


def _write_smoke_bed_dataset(root: Path, name: str) -> Path:
    dataset = root / name
    dataset.mkdir(parents=True, exist_ok=True)
    (dataset / f"{name}.bed").write_text("chr1\t10\t80\nchr1\t120\t180\n", encoding="utf-8")
    return dataset


def _joint_autopilot_smoke_report() -> dict[str, Any]:
    """Run a tiny source-aware autopilot without touching user data."""
    try:
        from liquidbiopsy_agent.shell import ShellState, _run_autopilot, _set_active_path

        with tempfile.TemporaryDirectory(prefix="liquid-agent-joint-smoke-") as tmp:
            data_root = Path(tmp).resolve() / "data"
            data_root.mkdir(parents=True, exist_ok=True)
            _write_smoke_bed_dataset(data_root, "cohort_a")
            _write_smoke_bed_dataset(data_root, "cohort_b")
            with _temporary_data_root(data_root):
                state = ShellState(llm_provider="none")
                _set_active_path(state, str(data_root))
                stream = StringIO()
                with redirect_stdout(stream), redirect_stderr(stream):
                    payload = _run_autopilot(_NullConsole(), state, max_rounds=2, max_failed_tasks=2)
                source_payloads = payload.get("source_payloads") or []
                checks = {
                    "completion_status": payload.get("completion_status") == "completed_with_joint_report",
                    "source_count": payload.get("source_count") == 2,
                    "per_source_payloads": len(source_payloads) == 2,
                    "state_last_completed": state.last_completed_task_key == "joint_autopilot",
                    "report_exists": Path(str(payload.get("report_path", ""))).is_file(),
                    "inventory_csv_exists": Path(str(payload.get("source_inventory_csv", ""))).is_file(),
                    "inventory_json_exists": Path(str(payload.get("source_inventory_json", ""))).is_file(),
                    "per_source_reports_exist": all(
                        Path(str((item.get("payload") or {}).get("report_path", ""))).is_file()
                        for item in source_payloads
                    ),
                    "per_source_failures_zero": all(
                        int((item.get("payload") or {}).get("failed_task_count") or 0) == 0
                        for item in source_payloads
                    ),
                }
                return {
                    "status": "ok" if all(checks.values()) else "failed",
                    "checks": checks,
                    "source_count": payload.get("source_count"),
                    "completion_status": payload.get("completion_status"),
                    "demo_entrypoints": {
                        "cli": "liquid-agent -> /use <source_a> <source_b> -> approve source-aware autopilot",
                        "web": "#/agent -> Sources -> add two dataset folders -> Start run",
                    },
                    "artifact_contract": [
                        "assistant/joint_reports/joint_autopilot_report_*.md",
                        "assistant/joint_reports/joint_source_inventory_*.csv",
                        "assistant/joint_reports/joint_source_inventory_*.json",
                    ],
                    "executed_task_keys_by_source": [
                        (item.get("payload") or {}).get("executed_task_keys") or []
                        for item in source_payloads
                    ],
                }
    except Exception as exc:
        return {
            "status": "failed",
            "error": str(exc),
            "checks": {},
        }


def _skill_learning_smoke_report() -> dict[str, Any]:
    """Exercise skill ingestion, expert memory, personal preference memory, and retrieval without touching real user skills."""
    try:
        with _temporary_skill_root() as skill_root:
            source = skill_root / "demo_liquid_biopsy_note.txt"
            source.write_text(
                "cfDNA fragmentomics and methylation analyses should inspect raw-signal QC, "
                "sample labels, assay family, and generated summary tables before model-driven interpretation.",
                encoding="utf-8",
            )
            ingested = ingest_skill_source(
                source,
                title="Demo Skill Smoke",
                skill_id="demo-skill-smoke",
                domains=["fragmentomics", "methylation", "liquid biopsy"],
            )
            remembered = remember_professional_observation(
                "Before encoder selection, inspect raw-signal summaries, fragment-size distributions, and methylation QC.",
                domains=["fragmentomics", "methylation"],
            )
            preference = remember_user_preference(
                "My preference is to show generated figures before long explanatory text during demos.",
                domains=["personal preference", "demo"],
            )
            ingested_doc = read_skill_document("demo-skill-smoke")
            memory_doc = read_skill_document("professional-practice-notes")
            preference_doc = read_skill_document("user-workflow-preferences")
            context = get_skill_context(query="demo skill smoke professional practice personal preference figures fragmentomics methylation raw-signal QC encoder", limit=5000, max_docs=10, include_user=True)
            checks = {
                "ingested_skill_id": ingested.get("skill_id") == "demo-skill-smoke",
                "ingested_file_exists": Path(str(ingested.get("path", ""))).is_file(),
                "remembered_skill_id": remembered.get("skill_id") == "professional-practice-notes",
                "preference_skill_id": preference.get("skill_id") == "user-workflow-preferences",
                "ingested_doc_readable": ingested_doc is not None and "raw-signal QC" in ingested_doc.body,
                "memory_doc_readable": memory_doc is not None and "fragment-size distributions" in memory_doc.body,
                "preference_doc_readable": preference_doc is not None and "figures before" in preference_doc.body,
                "context_mentions_ingested_skill": "Demo Skill Smoke" in context or "demo-skill-smoke" in context,
                "context_mentions_professional_memory": "Professional Practice Notes" in context or "professional-practice-notes" in context,
                "context_mentions_personal_preference": "User Workflow Preferences" in context or "user-workflow-preferences" in context,
            }
            return {
                "status": "ok" if all(checks.values()) else "failed",
                "checks": checks,
                "temporary_skill_root": str(skill_root),
            }
    except Exception as exc:
        return {
            "status": "failed",
            "error": str(exc),
            "checks": {},
        }


def run_demo_readiness_check(
    *,
    data_root: str | Path | None = None,
    specs: tuple[DemoDatasetSpec, ...] = DEFAULT_DEMO_DATASETS,
) -> dict[str, Any]:
    """Check whether the local installation has demo-ready data, outputs, and skills."""
    with _temporary_data_root(data_root):
        root = get_data_root()
        dataset_reports = [_dataset_report(root, spec) for spec in specs]
        skills = _skills_report()
        capability_smokes = {
            "joint_autopilot": _joint_autopilot_smoke_report(),
        }
        product_scope = _product_scope_report()
        web_ui = _web_ui_report()
        with _quiet_runtime_output() as web_backend_stream:
            web_backend = _web_backend_smoke_report()
        web_backend_details = web_backend.get("details")
        if isinstance(web_backend_details, dict):
            captured = web_backend_stream.getvalue()
            web_backend_details["captured_output_lines"] = len([line for line in captured.splitlines() if line.strip()])
        node_cli = _node_cli_smoke_report()

    required = [item for item in dataset_reports if item["required"]]
    ok_count = sum(1 for item in required if item["status"] == "ok")
    failed = [
        item
        for item in dataset_reports
        if item["status"] in {"failed", "missing", "incomplete"} and item["required"]
    ]
    failed_capabilities = [key for key, item in capability_smokes.items() if item.get("status") != "ok"]
    product_scope_failed = product_scope.get("status") == "failed"
    web_ui_failed = web_ui.get("status") == "failed"
    web_backend_failed = web_backend.get("status") == "failed"
    node_cli_failed = node_cli.get("status") == "failed"
    status = (
        "ok"
        if not failed
        and skills["status"] == "ok"
        and not failed_capabilities
        and not product_scope_failed
        and not web_ui_failed
        and not web_backend_failed
        and not node_cli_failed
        else "failed"
    )
    presentation = _presentation_readiness_payload(
        status=status,
        data_root=root,
        dataset_reports=dataset_reports,
        skills=skills,
        capability_smokes=capability_smokes,
        product_scope=product_scope,
        web_ui=web_ui,
        web_backend=web_backend,
        node_cli=node_cli,
    )
    summary = {
        "required_dataset_count": len(required),
        "ready_dataset_count": ok_count,
        "failed_dataset_count": len(failed),
        "skill_status": skills["status"],
        "failed_capability_count": len(failed_capabilities),
        "product_scope_status": product_scope.get("status", "unknown"),
        "web_ui_status": web_ui.get("status", "unknown"),
        "web_backend_status": web_backend.get("status", "unknown"),
        "node_cli_status": node_cli.get("status", "unknown"),
        "presentation_ready": presentation["ready"],
    }
    return {
        "status": status,
        "data_root": str(root),
        "presentation_ready": summary["presentation_ready"],
        "ready_dataset_count": summary["ready_dataset_count"],
        "failed_dataset_count": summary["failed_dataset_count"],
        "routes": [item.get("route") for item in presentation.get("gallery_routes", [])],
        "datasets": dataset_reports,
        "skills": skills,
        "capability_smokes": capability_smokes,
        "capability_checks": capability_smokes,
        "product_scope": product_scope,
        "web_ui": web_ui,
        "web_backend": web_backend,
        "node_cli": node_cli,
        "presentation": presentation,
        "summary": summary,
    }


def _presentation_readiness_payload(
    *,
    status: str,
    data_root: Path,
    dataset_reports: list[dict[str, Any]],
    skills: dict[str, Any],
    capability_smokes: dict[str, Any],
    product_scope: dict[str, Any],
    web_ui: dict[str, Any],
    web_backend: dict[str, Any],
    node_cli: dict[str, Any],
) -> dict[str, Any]:
    ready_datasets = [item for item in dataset_reports if item.get("status") == "ok"]
    failed_datasets = [item for item in dataset_reports if item.get("required") and item.get("status") != "ok"]
    failed_capabilities = [key for key, item in capability_smokes.items() if item.get("status") != "ok"]
    gallery_routes = [
        {
            "key": item["key"],
            "label": item["label"],
            "route": _DEMO_GALLERY_ROUTES.get(item["key"], "#/gallery"),
            "artifact_count": item.get("artifact_count", 0),
            "dataset_path": item.get("path", ""),
            "showcase_artifacts": item.get("showcase_artifacts", []),
        }
        for item in ready_datasets
    ]
    gallery_routes.extend(_supporting_gallery_routes(skills=skills, capability_smokes=capability_smokes))
    next_actions: list[str] = []
    if failed_datasets:
        missing = ", ".join(item["relative_path"] for item in failed_datasets[:4])
        next_actions.append(f"Mount or generate required demo datasets under {data_root}: {missing}.")
    if skills.get("status") != "ok":
        next_actions.append("Fix default/user skill library readiness before demonstrating skill memory.")
    if failed_capabilities:
        next_actions.append(f"Fix failed capability smokes: {', '.join(failed_capabilities)}.")
    if product_scope.get("status") == "failed":
        next_actions.append("Remove hidden legacy pathology/WSI/multimodal claims from user-facing product surfaces.")
    if web_ui.get("status") == "failed":
        next_actions.append("Rebuild the web UI with `cd frontend && npm run build` before demonstrating the browser client.")
    if web_backend.get("status") == "failed":
        next_actions.append("Fix the local web backend smoke before demonstrating Portal, Client, Results, or Skill memory.")
    if node_cli.get("status") == "failed":
        next_actions.append("Fix npm CLI smoke failures before demonstrating terminal commands or skill memory from the command line.")
    if not next_actions:
        next_actions.append("Open the portal, use Gallery examples first, then switch to the local client for live data attachment and runs.")
    return {
        "ready": status == "ok",
        "headline": "Ready for a live Liquid Agent demo." if status == "ok" else "Demo is not ready yet.",
        "recommended_commands": [
            "liquid-agent demo-check --strict",
            "liquid-agent web",
            "liquid-agent client",
            "liquid-agent skills list",
        ],
        "gallery_routes": gallery_routes,
        "live_demo_flow": [
            "Preview the public homepage with `liquid-agent portal`.",
            "Use Gallery routes to show completed public-dataset-style runs.",
            "Open the workspace directly with `liquid-agent web` or `liquid-agent client`.",
            "Attach one demo dataset folder, review the generated plan, run autopilot, and inspect Results.",
            "Attach a second dataset folder to demonstrate joint-source planning and reporting.",
            "Use Skill memory to save one professional note and one personal preference.",
        ],
        "next_actions": next_actions,
    }


def _supporting_gallery_routes(*, skills: dict[str, Any], capability_smokes: dict[str, Any]) -> list[dict[str, Any]]:
    """Return Gallery routes backed by capability smokes rather than fixed public datasets."""
    routes: list[dict[str, Any]] = []
    joint = capability_smokes.get("joint_autopilot", {})
    if joint.get("status") == "ok":
        route = dict(_SUPPORTING_GALLERY_ROUTES["joint"])
        route["artifact_count"] = len(route["showcase_artifacts"])
        route["evidence"] = {
            "smoke": "joint_autopilot",
            "source_count": joint.get("source_count"),
            "completion_status": joint.get("completion_status"),
        }
        routes.append(route)

    skill_smoke = skills.get("skill_learning_smoke") or {}
    if skills.get("status") == "ok" and skill_smoke.get("status") == "ok":
        route = dict(_SUPPORTING_GALLERY_ROUTES["skills"])
        route["artifact_count"] = len(route["showcase_artifacts"])
        route["evidence"] = {
            "smoke": "skill_learning_smoke",
            "default_skill_count": skills.get("default_skill_count"),
            "learned_checks": skill_smoke.get("checks", {}),
        }
        routes.append(route)
    return routes


def format_demo_readiness_report(payload: dict[str, Any]) -> str:
    lines = [
        "Liquid Agent demo readiness",
        f"Status: {payload['status']}",
        f"Data root: {payload['data_root']}",
        "",
        "Datasets:",
    ]
    for item in payload.get("datasets", []):
        lines.append(
            f"- {item['key']}: {item['status']} "
            f"({item['artifact_count']} result artifacts; {item['relative_path']})"
        )
        if item.get("missing_expectations") and item["status"] != "ok":
            lines.append(f"  missing expected outputs: {', '.join(item['missing_expectations'][:4])}")
        if item.get("unexpected_external_artifacts"):
            lines.append(f"  external artifacts leaked into results: {len(item['unexpected_external_artifacts'])}")
        showcase = item.get("showcase_artifacts") or []
        if showcase:
            parts = [f"{artifact.get('kind')}: {artifact.get('name')}" for artifact in showcase[:6]]
            lines.append(f"  showcase: {'; '.join(parts)}")
    skills = payload.get("skills", {})
    lines.extend(
        [
            "",
            "Skills:",
            f"- status: {skills.get('status', 'unknown')}",
            f"- default skills: {skills.get('default_skill_count', 0)}",
            f"- user skill root: {skills.get('user_skill_root', '')}",
            f"- skill learning smoke: {skills.get('skill_learning_smoke', {}).get('status', 'unknown')}",
        ]
    )
    if skills.get("missing_default_skills"):
        lines.append(f"- missing defaults: {', '.join(skills['missing_default_skills'])}")
    capability_smokes = payload.get("capability_smokes", {})
    if capability_smokes:
        lines.extend(["", "Capability checks:"])
        for key, item in capability_smokes.items():
            detail = ""
            if key == "joint_autopilot" and item.get("source_count"):
                detail = f" ({item.get('source_count')} sources; {item.get('completion_status', 'unknown')})"
            lines.append(f"- {key}: {item.get('status', 'unknown')}{detail}")
            if key == "joint_autopilot" and item.get("demo_entrypoints"):
                entrypoints = item.get("demo_entrypoints") or {}
                lines.append(f"  - CLI: {entrypoints.get('cli', '')}")
                lines.append(f"  - Web: {entrypoints.get('web', '')}")
    product_scope = payload.get("product_scope", {})
    if product_scope:
        lines.extend(
            [
                "",
                "Product scope:",
                f"- status: {product_scope.get('status', 'unknown')}",
                f"- checked files: {product_scope.get('checked_file_count', 0)}",
            ]
        )
        offenders = product_scope.get("offenders") or []
        if offenders:
            lines.append("- blocked user-facing terms:")
            for offender in offenders[:6]:
                lines.append(f"  - {offender}")
    web_ui = payload.get("web_ui", {})
    if web_ui:
        lines.extend(
            [
                "",
                "Web UI:",
                f"- status: {web_ui.get('status', 'unknown')}",
                f"- dist: {web_ui.get('dist', '')}",
                f"- assets: {web_ui.get('asset_count', 0)} total; {web_ui.get('js_asset_count', 0)} js; {web_ui.get('css_asset_count', 0)} css",
            ]
        )
        missing = list(web_ui.get("missing") or []) + list(web_ui.get("missing_references") or [])
        if missing:
            lines.append("- missing web assets:")
            for item in missing[:6]:
                lines.append(f"  - {item}")
    web_backend = payload.get("web_backend", {})
    if web_backend:
        checks = web_backend.get("checks") or {}
        passed = sum(1 for value in checks.values() if value)
        total = len(checks)
        lines.extend(
            [
                "",
                "Web backend:",
                f"- status: {web_backend.get('status', 'unknown')}",
                f"- checks: {passed}/{total}",
            ]
        )
        failed_checks = [key for key, value in checks.items() if not value]
        if failed_checks:
            lines.append(f"- failed checks: {', '.join(failed_checks[:8])}")
    node_cli = payload.get("node_cli", {})
    if node_cli:
        checks = node_cli.get("checks") or {}
        passed = sum(1 for value in checks.values() if value)
        total = len(checks)
        lines.extend(
            [
                "",
                "Node CLI:",
                f"- status: {node_cli.get('status', 'unknown')}",
                f"- checks: {passed}/{total}",
            ]
        )
        failed_checks = [key for key, value in checks.items() if not value]
        if failed_checks:
            lines.append(f"- failed checks: {', '.join(failed_checks[:8])}")
        if node_cli.get("error"):
            lines.append(f"- error: {node_cli['error']}")
    presentation = payload.get("presentation", {})
    if presentation:
        lines.extend(
            [
                "",
                "Presentation:",
                f"- {presentation.get('headline', 'unknown')}",
                "- commands: " + "; ".join(presentation.get("recommended_commands", [])[:4]),
            ]
        )
        routes = presentation.get("gallery_routes", [])
        if routes:
            lines.append("- gallery routes:")
            for route in routes:
                lines.append(f"  - {route.get('label')}: {route.get('route')} ({route.get('artifact_count', 0)} artifacts)")
                showcase = route.get("showcase_artifacts") or []
                if showcase:
                    parts = [f"{artifact.get('kind')}={artifact.get('name')}" for artifact in showcase[:6]]
                    lines.append(f"    show: {'; '.join(parts)}")
        live_demo_flow = presentation.get("live_demo_flow", [])
        if live_demo_flow:
            lines.append("- live demo flow:")
            for index, step in enumerate(live_demo_flow[:8], start=1):
                lines.append(f"  {index}. {step}")
        next_actions = presentation.get("next_actions", [])
        if next_actions:
            lines.append("- next actions:")
            for action in next_actions[:4]:
                lines.append(f"  - {action}")
    lines.extend(
        [
            "",
            "Use --json for machine-readable output. Use --strict in automation to fail on missing demo assets.",
        ]
    )
    return "\n".join(lines)


def dump_demo_readiness_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)

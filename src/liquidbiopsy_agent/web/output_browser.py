from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Any

from liquidbiopsy_agent.utils.storage import (
    dataset_root_from_path,
    get_analysis_root,
    get_data_root,
    get_experiments_root,
    get_models_root,
    get_preprocessing_root,
    get_visualisation_root,
    resolve_data_path,
)
from liquidbiopsy_agent.agent.ledger import PlanLedger
from liquidbiopsy_agent.agent.privacy import artifact_id

_AGENT_RESULT_DIRS = {
    "analysis",
    "visualisation",
    "visualization",
    "preprocessing",
    "assistant",
    "reports",
    "reviews",
    "features",
    "feature_store",
    "feature-store",
    "experiments",
}

_NON_RESULT_DIRS = {
    "cache",
    "cached_pages",
    "browser_cache",
    "browser-cache",
    "downloaded",
    "download-page",
    "download-pages",
    "download_page",
    "download_pages",
    "downloaded-page",
    "downloaded_page",
    "landing_pages",
    "landing-page",
    "landing_page",
    "landing_site",
    "landing-sites",
    "landing-site",
    "external_pages",
    "external-pages",
    "external_page",
    "external-page",
    "downloaded_pages",
    "downloaded-pages",
    "external_sites",
    "external-site",
    "external_site",
    "external_html",
    "external-html",
    "html_pages",
    "html-pages",
    "html_page",
    "html-page",
    "input",
    "inputs",
    "input_files",
    "metadata",
    "matrix",
    "pages",
    "publication_pages",
    "publication-pages",
    "publication_page",
    "publication-page",
    "publication-site",
    "publication_site",
    "publication-sites",
    "raw",
    "source_pages",
    "source-pages",
    "source_page",
    "source-page",
    "source-site",
    "source_sites",
    "source_site",
    "source-sites",
    "soft",
    "site",
    "sites",
    "static-site",
    "static_site",
    "suppl",
    "supplement",
    "supplements",
    "supplementary",
    "webpage",
    "webpages",
    "web-page",
    "web-pages",
    "web_page",
    "web_pages",
    "web-site",
    "web_site",
    "website",
    "websites",
}

_NON_RESULT_DIRS_ANYWHERE = {
    "cache",
    "cached_pages",
    "browser_cache",
    "browser-cache",
    "downloaded",
    "download-page",
    "download-pages",
    "download_page",
    "download_pages",
    "downloaded-page",
    "downloaded_page",
    "landing_pages",
    "landing-page",
    "landing_page",
    "landing_site",
    "landing-sites",
    "landing-site",
    "external_pages",
    "external-pages",
    "external_page",
    "external-page",
    "downloaded_pages",
    "downloaded-pages",
    "external_sites",
    "external-site",
    "external_site",
    "external_html",
    "external-html",
    "html_pages",
    "html-pages",
    "html_page",
    "html-page",
    "input",
    "inputs",
    "input_files",
    "metadata",
    "pages",
    "publication_pages",
    "publication-pages",
    "publication_page",
    "publication-page",
    "publication-site",
    "publication_site",
    "publication-sites",
    "source_pages",
    "source-pages",
    "source_page",
    "source-page",
    "source-site",
    "source_sites",
    "source_site",
    "source-sites",
    "soft",
    "site",
    "sites",
    "static-site",
    "static_site",
    "suppl",
    "supplement",
    "supplements",
    "supplementary",
    "webpage",
    "webpages",
    "web-page",
    "web-pages",
    "web_page",
    "web_pages",
    "web-site",
    "web_site",
    "website",
    "websites",
}

_AGENT_RESULT_NAMES = {
    "liquid_biopsy_method_advice.json",
    "liquid_biopsy_method_advice.md",
    "joint_source_inventory.tsv",
    "joint_run_summary.md",
    "source_comparison_matrix.tsv",
}

_AGENT_RESULT_PREFIXES = (
    "autopilot_report_",
    "assistant_review_",
    "cfdna_",
    "cohort_summary",
    "fragment_",
    "cnv_",
)


def _safe_rel(path: Path, root: Path) -> str | None:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path.resolve())


def _is_agent_result_artifact(path: Path, dataset_root: Path) -> bool:
    """Return true for generated agent outputs, not cached external source pages."""
    try:
        parts = tuple(part.lower() for part in path.resolve().relative_to(dataset_root.resolve()).parts)
    except ValueError:
        return False
    if not parts:
        return False
    if any(part.startswith(".") or part.startswith("._") for part in parts):
        return False
    # Failed runs are retained for local diagnosis, not as scientific results.
    # A quarantined report/figure must not reappear merely because its path
    # still contains the otherwise valid `assistant` result directory.
    if any(parts[index:index + 2] == ("assistant", "rollback") for index in range(len(parts) - 1)):
        return False
    if parts[-1].startswith("geo_"):
        return False
    if parts[0] in _NON_RESULT_DIRS:
        return False
    if any(part in _NON_RESULT_DIRS_ANYWHERE for part in parts[:-1]):
        return False
    name = parts[-1]
    if name.endswith((".html", ".htm")):
        # HTML artifacts often behave like standalone mini-sites in the compact
        # local client. Keep Results focused on durable agent outputs: reports,
        # tables, JSON, and static figures.
        return False
    if any(part in _AGENT_RESULT_DIRS for part in parts[:-1]):
        return True
    if name in _AGENT_RESULT_NAMES:
        return True
    return any(name.startswith(prefix) for prefix in _AGENT_RESULT_PREFIXES)


def collect_results(*, dataset_path: str) -> dict[str, Any]:
    """Summarise likely output locations for the active dataset."""
    root = get_data_root()
    selected = resolve_data_path(dataset_path, path_kind="dataset", must_exist=False)
    ds = dataset_root_from_path(selected)
    out: dict[str, Any] = {
        "data_root": str(root),
        "dataset_resolved": str(ds),
        "analysis_root": str(get_analysis_root(ds, must_exist=False)),
        "visualisation_root": str(get_visualisation_root(ds, must_exist=False)),
        "preprocessing_root": str(get_preprocessing_root(ds, must_exist=False)),
        "experiments_root": str(get_experiments_root(ds, must_exist=False)),
        "models_root": str(get_models_root(must_exist=False)),
        "artifacts": [],
        "ledger": None,
        "latest_result_evaluation": None,
    }
    if not ds.exists():
        return out
    try:
        ledger = PlanLedger(ds)
        out["ledger"] = ledger.summary()
        out["latest_result_evaluation"] = ledger.latest_evaluation()
    except Exception:
        out["ledger"] = None
        out["latest_result_evaluation"] = None

    patterns = (
        "analysis/figure_exports/**/*",
        "**/autopilot_report_*.md",
        "**/assistant/ledger/plan_*.json",
        "**/assistant/ledger/run_*.json",
        "**/assistant/ledger/result_evaluation_*.json",
        "**/*.md",
        "**/*.json",
        "**/*.png",
        "**/*.svg",
        "**/*.pdf",
        "**/*.csv",
        "**/*.tsv",
        "**/*.txt",
        "**/*.parquet",
    )
    seen: set[str] = set()
    for pattern in patterns:
        candidates = ds.glob(pattern)
        if pattern == "analysis/figure_exports/**/*":
            # Keep freshly requested publication files discoverable even when
            # older analysis runs already fill the bounded Results preview.
            candidates = iter(sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True))
        for p in candidates:
            if not p.is_file():
                continue
            if p.name.startswith(".") or p.name.startswith("._"):
                continue
            if not _is_agent_result_artifact(p, ds):
                continue
            rel = _safe_rel(p, root)
            if rel is None or rel in seen:
                continue
            if len(seen) > 200:
                break
            seen.add(rel)
            stat = p.stat()
            mime, _ = mimetypes.guess_type(str(p))
            out["artifacts"].append(
                {
                    "id": artifact_id(p),
                    "path": rel,
                    "dataset_relative_path": str(p.resolve().relative_to(ds.resolve())),
                    "name": p.name,
                    "size_bytes": stat.st_size,
                    "modified_time": stat.st_mtime,
                    "mime": mime or "application/octet-stream",
                }
            )
    out["artifacts"].sort(key=lambda x: (-float(x.get("modified_time") or 0.0), x["path"]))
    return out


def read_text_file(*, rel_path: str, max_bytes: int = 2_000_000) -> dict[str, Any]:
    path = resolve_data_path(rel_path, path_kind="file", must_exist=True)
    if not path.is_file():
        raise ValueError("Not a file")
    data = path.read_bytes()
    if len(data) > max_bytes:
        data = data[:max_bytes]
        truncated = True
    else:
        truncated = False
    text = data.decode("utf-8", errors="replace")
    return {"path": rel_path, "truncated": truncated, "content": text}

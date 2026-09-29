from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from liquidbiopsy_agent.utils.storage import resolve_data_path

from .assistant import ProjectProfile, scan_project_profile

_GENERATED_OR_SUPPORT_DIR_NAMES = {
    ".git",
    ".pytest_cache",
    "__pycache__",
    "analysis",
    "assistant",
    "docs",
    "experiments",
    "features",
    "logs",
    "models",
    "node_modules",
    "plots",
    "preprocessed",
    "preprocessing",
    "qc",
    "reports",
    "runs",
    "scripts",
    "site",
    "tmp",
    "visualisation",
    "visualization",
}


@dataclass
class DatasetSource:
    """A data folder associated with the current assistant task.

    Removing a DatasetSource only detaches it from the current session. It never
    deletes or mutates the underlying data directory.
    """

    source_id: str
    name: str
    path: str
    origin: str = "manual"
    detected_from: str | None = None
    notes: list[str] = field(default_factory=list)


def _slug(value: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "source").strip()).strip("-._")
    return clean[:48] or "source"


def _source_id_for(path: Path, *, name: str | None = None) -> str:
    resolved = str(path.resolve())
    digest = hashlib.sha1(resolved.encode("utf-8")).hexdigest()[:8]
    return f"{_slug(name or path.name)}-{digest}"


def source_from_path(path: str | Path, *, origin: str = "manual", detected_from: str | None = None, notes: list[str] | None = None) -> DatasetSource:
    resolved = resolve_data_path(path, path_kind="dataset source", must_exist=True)
    from liquidbiopsy_agent.user_storage import reject_private_source
    reject_private_source(resolved)
    return DatasetSource(
        source_id=_source_id_for(resolved),
        name=resolved.name or _slug(str(resolved)),
        path=str(resolved),
        origin=origin,
        detected_from=detected_from,
        notes=list(notes or []),
    )


def source_to_dict(source: DatasetSource) -> dict[str, Any]:
    return asdict(source)


def source_from_dict(payload: DatasetSource | dict[str, Any]) -> DatasetSource:
    if isinstance(payload, DatasetSource):
        return payload
    path_value = str(payload.get("path") or "").strip()
    name = str(payload.get("name") or Path(path_value).name or "source")
    source_id = str(payload.get("source_id") or "").strip() or _source_id_for(Path(path_value), name=name)
    return DatasetSource(
        source_id=source_id,
        name=name,
        path=path_value,
        origin=str(payload.get("origin") or "manual"),
        detected_from=payload.get("detected_from"),
        notes=[str(item) for item in (payload.get("notes") or [])],
    )


def dedupe_sources(sources: list[DatasetSource | dict[str, Any]]) -> list[DatasetSource]:
    out: list[DatasetSource] = []
    seen_paths: set[str] = set()
    for raw in sources:
        source = source_from_dict(raw)
        try:
            key = str(Path(source.path).resolve())
        except Exception:
            key = source.path
        if key in seen_paths:
            continue
        seen_paths.add(key)
        out.append(source)
    return out


def _is_ignored_dir(path: Path) -> bool:
    return path.name.startswith(".") or path.name.lower() in _GENERATED_OR_SUPPORT_DIR_NAMES


_ACTIONABLE_PROFILE_PATH_FIELDS = (
    "cfdna_feature_dirs",
    "blood_feature_dirs",
    "frag_dirs",
    "meth_summary_files",
    "cnv_dirs",
    "cnv_matrix_tables",
    "methylation_matrix_tables",
    "signal_matrix_tables",
    "coverage_inputs",
    "preprocessed_bin_dirs",
    "variant_inputs",
    "region_signal_tables",
    "sample_time_tables",
    "arm_annotation_tables",
    "end_motif_tables",
    "loci_tables",
    "browser_track_inputs",
    "compressed_archives",
    "archive_manifest_files",
    "preprocessing_summary_files",
    "cfdna_analysis_summary_files",
    "cfdna_raw_signal_analysis_summary_files",
    "visualization_summary_files",
    "cfdna_raw_signal_summary_files",
    "cfdna_browser_track_comparison_summary_files",
    "cfdna_browser_track_comparison_report_files",
    "assistant_report_files",
    "assistant_review_files",
)


def _iter_profile_asset_paths(profile: ProjectProfile) -> list[Path]:
    paths: list[Path] = []
    for candidate in profile.blood_candidates:
        if candidate.input_path:
            paths.append(Path(candidate.input_path))
        for signal in candidate.signal_candidates or []:
            for value in signal.values():
                if isinstance(value, str):
                    paths.append(Path(value))
                elif isinstance(value, list):
                    paths.extend(Path(item) for item in value if isinstance(item, str))
    for field_name in _ACTIONABLE_PROFILE_PATH_FIELDS:
        paths.extend(Path(item) for item in getattr(profile, field_name, []) or [])
    return paths


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except Exception:
        return False


def _profile_has_actionable_liquid_assets(profile: ProjectProfile, *, under: Path | None = None) -> bool:
    if under is None:
        return bool(profile.blood_candidates or _iter_profile_asset_paths(profile))
    return any(
        _is_under(path, under)
        for path in _iter_profile_asset_paths(profile)
    )


def _safe_scan(path: Path, *, fasta_path: str | Path | None = None, require_assets_under_path: bool = False) -> ProjectProfile | None:
    try:
        profile = scan_project_profile(path, fasta_path=fasta_path)
    except Exception:
        return None
    if not _profile_has_actionable_liquid_assets(profile, under=path if require_assets_under_path else None):
        return None
    return profile


def discover_dataset_sources(
    root_path: str | Path,
    *,
    fasta_path: str | Path | None = None,
    max_children: int = 80,
) -> list[DatasetSource]:
    """Resolve a user path into one or more task-level liquid-biopsy sources.

    If a selected folder looks like a container with multiple actionable child
    datasets, the children are returned. Otherwise the selected path itself is
    returned when it contains actionable liquid-biopsy assets.
    """

    resolved = resolve_data_path(root_path, path_kind="dataset source root", must_exist=True)
    if resolved.is_file():
        return [source_from_path(resolved, origin="manual")]

    child_sources: list[DatasetSource] = []
    children = [child for child in sorted(resolved.iterdir()) if child.is_dir() and not _is_ignored_dir(child)]
    for child in children[:max_children]:
        profile = _safe_scan(child, fasta_path=fasta_path, require_assets_under_path=True)
        if profile is None:
            continue
        child_sources.append(
            source_from_path(
                child,
                origin="auto_child",
                detected_from=str(resolved),
                notes=["Detected as an actionable liquid-biopsy dataset inside the selected folder."],
            )
        )

    if len(child_sources) >= 2:
        return dedupe_sources(child_sources)

    selected_profile = _safe_scan(resolved, fasta_path=fasta_path)
    if selected_profile is not None:
        notes = []
        if child_sources:
            notes.append("The selected folder also contains one actionable child dataset; keeping the selected folder as the source to preserve existing single-folder behavior.")
        return [source_from_path(resolved, origin="manual", notes=notes)]
    if child_sources:
        return dedupe_sources(child_sources)
    return [source_from_path(resolved, origin="manual", notes=["No actionable liquid-biopsy assets were detected yet; keeping this path as a user-provided source."])]


def active_sources_from_state(active_path: str | None, data_sources: list[DatasetSource | dict[str, Any]] | None) -> list[DatasetSource]:
    sources = dedupe_sources(list(data_sources or []))
    if sources:
        return sources
    if not active_path:
        return []
    try:
        return [source_from_path(active_path, origin="active_path")]
    except Exception:
        return [
            DatasetSource(
                source_id=_source_id_for(Path(active_path)),
                name=Path(active_path).name or "source",
                path=str(active_path),
                origin="active_path",
                notes=["The path is recorded in session state but could not be resolved during source normalization."],
            )
        ]


def remove_source(sources: list[DatasetSource | dict[str, Any]], selector: str) -> tuple[list[DatasetSource], DatasetSource | None]:
    value = str(selector or "").strip()
    if not value:
        return dedupe_sources(sources), None
    current = dedupe_sources(sources)
    idx: int | None = None
    if value.isdigit():
        maybe = int(value) - 1
        if 0 <= maybe < len(current):
            idx = maybe
    if idx is None:
        norm = value.lower()
        for pos, source in enumerate(current):
            candidates = {
                source.source_id.lower(),
                source.name.lower(),
                source.path.lower(),
                str(Path(source.path).name).lower(),
            }
            try:
                candidates.add(str(Path(source.path).resolve()).lower())
            except Exception:
                pass
            if norm in candidates:
                idx = pos
                break
    if idx is None:
        return current, None
    removed = current.pop(idx)
    return current, removed


def primary_signal(profile: ProjectProfile) -> str:
    if profile.blood_candidates and profile.blood_candidates[0].signal_candidates:
        return str(profile.blood_candidates[0].signal_candidates[0].get("signal") or "unknown")
    if profile.blood_candidates:
        return "blood-signal input (assay family not yet specific)"
    if profile.variant_inputs:
        return "variant"
    if profile.methylation_matrix_tables:
        return "methylation signal matrix"
    if profile.cnv_matrix_tables:
        return "CNV signal matrix"
    if profile.signal_matrix_tables:
        return "liquid-biopsy signal matrix"
    if profile.cnv_dirs or profile.coverage_inputs:
        return "copy-number / coverage"
    if profile.meth_summary_files or profile.region_signal_tables:
        return "methylation / region signal"
    if profile.frag_dirs:
        return "fragmentomics"
    if profile.cfdna_feature_dirs or profile.blood_feature_dirs:
        return "encoded features"
    return "undetermined"


def source_inventory_row(source: DatasetSource, profile: ProjectProfile | None) -> dict[str, Any]:
    row: dict[str, Any] = {
        "source_id": source.source_id,
        "source_name": source.name,
        "source_path": source.path,
        "origin": source.origin,
        "detected_from": source.detected_from or "",
        "source_notes": " | ".join(source.notes),
    }
    if profile is None:
        row.update(
            {
                "dataset_name": "",
                "primary_signal": "scan_failed_or_unavailable",
                "blood_raw_candidates": 0,
                "raw_file_count": 0,
                "feature_store_count": 0,
                "fragmentomics_dirs": 0,
                "methylation_summary_files": 0,
                "cnv_dirs": 0,
                "coverage_inputs": 0,
                "variant_inputs": 0,
                "label_tables": 0,
                "preprocessing_summaries": 0,
                "analysis_summaries": 0,
                "visualisation_summaries": 0,
            }
        )
        return row
    raw_file_count = sum(item.file_count for item in profile.blood_candidates)
    row.update(
        {
            "dataset_name": profile.dataset_name,
            "primary_signal": primary_signal(profile),
            "blood_raw_candidates": len(profile.blood_candidates),
            "raw_file_count": raw_file_count,
            "feature_store_count": len(profile.cfdna_feature_dirs) + len(profile.blood_feature_dirs),
            "fragmentomics_dirs": len(profile.frag_dirs),
            "methylation_summary_files": len(profile.meth_summary_files),
            "cnv_dirs": len(profile.cnv_dirs),
            "coverage_inputs": len(profile.coverage_inputs),
            "variant_inputs": len(profile.variant_inputs),
            "label_tables": len(profile.label_tables),
            "preprocessing_summaries": len(profile.preprocessing_summary_files),
            "analysis_summaries": len(profile.cfdna_analysis_summary_files)
            + len(profile.cfdna_raw_signal_analysis_summary_files)
            + len(profile.cfdna_browser_track_comparison_summary_files),
            "visualisation_summaries": len(profile.visualization_summary_files) + len(profile.cfdna_raw_signal_summary_files),
        }
    )
    return row


def joint_workspace_root(sources: list[DatasetSource], *, active_path: str | None = None) -> Path:
    paths: list[Path] = []
    for source in sources:
        try:
            paths.append(Path(source.path).resolve())
        except Exception:
            continue
    if len(paths) == 1:
        return paths[0]
    if active_path:
        candidate = Path(active_path).expanduser()
        if candidate.exists() and candidate.is_dir():
            resolved_candidate = candidate.resolve()
            if len(paths) <= 1 or resolved_candidate not in paths:
                return resolved_candidate
    if not paths:
        return Path.cwd().resolve()
    try:
        common = Path(os.path.commonpath([str(path) for path in paths]))
    except Exception:
        return paths[0].parent.resolve()
    broad_roots = {
        Path(common.anchor).resolve(),
        Path(tempfile.gettempdir()).resolve(),
        Path.home().resolve(),
    }
    first_workspace = paths[0] if paths[0].is_dir() else paths[0].parent
    if (
        any(common == path for path in paths)
        or not common.exists()
        or common.resolve() in broad_roots
        or common.name.lower() in {"tmp", "temp", "var", "private"}
    ):
        return first_workspace.resolve()
    return common.resolve()


def write_joint_source_inventory(
    *,
    output_root: str | Path,
    sources: list[DatasetSource],
    profiles_by_id: dict[str, ProjectProfile | None],
    token: str,
) -> dict[str, str]:
    out_dir = Path(output_root).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = [source_inventory_row(source, profiles_by_id.get(source.source_id)) for source in sources]
    json_path = out_dir / f"joint_source_inventory_{token}.json"
    csv_path = out_dir / f"joint_source_inventory_{token}.csv"
    json_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    fieldnames = list(rows[0].keys()) if rows else []
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return {"json": str(json_path), "csv": str(csv_path)}

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from liquidbiopsy_agent.multimodal.feature_store import (
    load_feature_store_payloads,
    resolve_feature_store_dir,
)
from liquidbiopsy_agent.utils.storage import resolve_data_path
from liquidbiopsy_agent.visualization.projection import project_2d


sns.set_style("whitegrid")


def _to_data_path(path_value: str | Path, *, path_kind: str, must_exist: bool) -> Path:
    return resolve_data_path(path_value, path_kind=path_kind, must_exist=must_exist)


def _read_table(path: Path) -> pd.DataFrame:
    suffixes = [s.lower() for s in path.suffixes]
    if ".parquet" in suffixes or path.suffix.lower() in {".pq"}:
        return pd.read_parquet(path)
    if path.suffix.lower() == ".tsv":
        return pd.read_csv(path, sep="\t")
    return pd.read_csv(path)


def _load_label_map(
    labels_table: Path | None,
    *,
    slide_id_col: str,
    label_col: str | None,
) -> tuple[pd.DataFrame | None, dict[str, str], str | None]:
    if labels_table is None:
        return None, {}, None
    labels_df = _read_table(labels_table)
    if slide_id_col not in labels_df.columns:
        raise ValueError(f"labels_table missing slide id column: {slide_id_col}")
    selected_label_col = str(label_col).strip() if label_col else ""
    if not selected_label_col:
        candidates = [
            str(column)
            for column in labels_df.columns
            if str(column) != slide_id_col and str(column).lower() != slide_id_col.lower() and not str(column).lower().endswith("_id")
        ]
        if "her2_status" in candidates:
            selected_label_col = "her2_status"
        elif len(candidates) == 1:
            selected_label_col = candidates[0]
        elif candidates:
            selected_label_col = candidates[0]
    if not selected_label_col or selected_label_col not in labels_df.columns:
        raise ValueError(f"labels_table missing usable label column: {label_col}")
    labels_df = labels_df.dropna(subset=[slide_id_col, selected_label_col]).copy()
    labels_df[slide_id_col] = labels_df[slide_id_col].astype(str)
    labels_df[selected_label_col] = labels_df[selected_label_col].astype(str)
    label_map = dict(zip(labels_df[slide_id_col].tolist(), labels_df[selected_label_col].tolist()))
    return labels_df, label_map, selected_label_col


def _zscore_columns(x: np.ndarray) -> np.ndarray:
    mean = x.mean(axis=0, keepdims=True)
    std = x.std(axis=0, keepdims=True)
    std = np.where(std < 1e-6, 1.0, std)
    return (x - mean) / std


def _extract_feature(value: Any) -> np.ndarray:
    if isinstance(value, dict):
        value = value.get("feature", value)
    arr = np.asarray(value, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        raise ValueError("Empty feature vector encountered.")
    return arr


def _load_slide_feature_map(store_dir: Path) -> dict[str, np.ndarray]:
    payload = load_feature_store_payloads(store_dir)
    out: dict[str, np.ndarray] = {}
    for slide_id, value in payload.items():
        out[str(slide_id)] = _extract_feature(value)
    dims = sorted({arr.shape[0] for arr in out.values()})
    if not out:
        raise ValueError(f"No usable slide vectors in: {store_dir}")
    if len(dims) != 1:
        raise ValueError(f"Inconsistent slide feature dimensions: {dims}")
    return out


def _load_tile_feature_map(
    store_dir: Path,
) -> dict[str, list[tuple[np.ndarray, tuple[tuple[int, int], tuple[int, int]]]]]:
    payload = load_feature_store_payloads(store_dir)
    out: dict[str, list[tuple[np.ndarray, tuple[tuple[int, int], tuple[int, int]]]]] = {}
    for slide_id, entries in payload.items():
        key = str(slide_id)
        parsed: list[tuple[np.ndarray, tuple[tuple[int, int], tuple[int, int]]]] = []
        if isinstance(entries, dict) and "tile_features" in entries:
            feats = np.asarray(entries.get("tile_features"), dtype=np.float32)
            coords = np.asarray(entries.get("tile_coords")) if entries.get("tile_coords") is not None else None
            if feats.ndim != 2 or feats.shape[0] == 0:
                continue
            if coords is None or coords.ndim != 2 or coords.shape[0] != feats.shape[0]:
                coords = np.zeros((feats.shape[0], 4), dtype=np.int32)
            for idx in range(feats.shape[0]):
                raw = np.asarray(coords[idx]).reshape(-1)
                if raw.shape[0] >= 4:
                    coord = ((int(raw[0]), int(raw[1])), (int(raw[2]), int(raw[3])))
                else:
                    coord = ((0, 0), (0, 0))
                parsed.append((np.asarray(feats[idx], dtype=np.float32).reshape(-1), coord))
        elif isinstance(entries, (list, tuple)):
            for item in entries:
                if not isinstance(item, (list, tuple)) or not item:
                    continue
                feat = np.asarray(item[0], dtype=np.float32).reshape(-1)
                coord = ((0, 0), (0, 0))
                if len(item) >= 2 and isinstance(item[1], (list, tuple)) and len(item[1]) == 2:
                    p1, p2 = item[1]
                    if isinstance(p1, (list, tuple)) and isinstance(p2, (list, tuple)) and len(p1) >= 2 and len(p2) >= 2:
                        coord = ((int(p1[0]), int(p1[1])), (int(p2[0]), int(p2[1])))
                parsed.append((feat, coord))
        if parsed:
            out[key] = parsed
    if not out:
        raise ValueError(f"No usable tile features in: {store_dir}")
    dims = sorted({entry[0].shape[0] for items in out.values() for entry in items})
    if len(dims) != 1:
        raise ValueError(f"Inconsistent tile feature dimensions: {dims}")
    return out


def _fit_linear_boundary(
    projected_df: pd.DataFrame,
    *,
    labels_path: Path | None,
    uniq_labels: list[str],
    random_seed: int,
) -> tuple[dict[str, Any], np.ndarray]:
    clf_summary: dict[str, Any] = {
        "hyperplane_drawn": False,
        "reason": None,
        "acc_2d": None,
        "auc_2d": None,
    }
    decision_score = np.full((len(projected_df),), np.nan, dtype=np.float32)
    if labels_path is None:
        clf_summary["reason"] = "No labels_table provided."
        return clf_summary, decision_score
    if len(uniq_labels) != 2:
        clf_summary["reason"] = f"Need binary labels for hyperplane; got {len(uniq_labels)} classes."
        return clf_summary, decision_score
    try:
        from sklearn.metrics import roc_auc_score
        from sklearn.svm import LinearSVC

        y = np.array([0 if v == uniq_labels[0] else 1 for v in projected_df["label"].tolist()], dtype=np.int64)
        clf = LinearSVC(random_state=random_seed, dual="auto")
        clf.fit(projected_df[["pc1", "pc2"]].to_numpy(), y)
        pred = clf.predict(projected_df[["pc1", "pc2"]].to_numpy())
        score = clf.decision_function(projected_df[["pc1", "pc2"]].to_numpy()).astype(np.float32)
        decision_score = score
        clf_summary["hyperplane_drawn"] = True
        clf_summary["acc_2d"] = float((pred == y).mean())
        clf_summary["auc_2d"] = float(roc_auc_score(y, score))
        return clf_summary, decision_score
    except Exception as exc:
        clf_summary["reason"] = f"Hyperplane fit failed: {type(exc).__name__}: {exc}"
        return clf_summary, decision_score


def _draw_scatter_with_optional_hyperplane(
    projected_df: pd.DataFrame,
    *,
    out_path: Path,
    title: str,
    axis_prefix: str,
    labels_path: Path | None,
    random_seed: int,
    draw_hyperplane: bool,
    alpha: float = 0.8,
    size: int = 40,
) -> dict[str, Any]:
    uniq_labels = sorted(set(projected_df["label"].astype(str).tolist()))
    palette = sns.color_palette("tab10", n_colors=max(1, len(uniq_labels)))
    plt.figure(figsize=(8, 6))
    for idx, label in enumerate(uniq_labels):
        mask = projected_df["label"] == label
        plt.scatter(
            projected_df.loc[mask, "pc1"],
            projected_df.loc[mask, "pc2"],
            s=size,
            alpha=alpha,
            label=label,
            color=palette[idx],
        )
    clf_summary = {
        "hyperplane_drawn": False,
        "reason": "Hyperplane disabled.",
        "acc_2d": None,
        "auc_2d": None,
    }
    decision_score = np.full((len(projected_df),), np.nan, dtype=np.float32)
    if draw_hyperplane:
        clf_summary, decision_score = _fit_linear_boundary(
            projected_df,
            labels_path=labels_path,
            uniq_labels=uniq_labels,
            random_seed=random_seed,
        )
        if clf_summary.get("hyperplane_drawn"):
            xs = projected_df["pc1"].to_numpy()
            x_min, x_max = float(xs.min()), float(xs.max())
            if abs(x_max - x_min) < 1e-6:
                x_min -= 1.0
                x_max += 1.0
            try:
                from sklearn.svm import LinearSVC

                y = np.array([0 if v == uniq_labels[0] else 1 for v in projected_df["label"].tolist()], dtype=np.int64)
                clf = LinearSVC(random_state=random_seed, dual="auto")
                clf.fit(projected_df[["pc1", "pc2"]].to_numpy(), y)
                w = clf.coef_[0]
                b = clf.intercept_[0]
                if abs(float(w[1])) > 1e-8:
                    xs_line = np.linspace(x_min, x_max, 256)
                    ys = -(float(w[0]) * xs_line + float(b)) / float(w[1])
                    plt.plot(xs_line, ys, color="black", linewidth=2.0, label="Linear hyperplane")
                else:
                    x0 = -float(b) / float(w[0])
                    plt.axvline(x=x0, color="black", linewidth=2.0, label="Linear hyperplane")
            except Exception:
                pass
    plt.title(title)
    plt.xlabel(f"{axis_prefix}-1")
    plt.ylabel(f"{axis_prefix}-2")
    plt.legend(loc="best", fontsize=8)
    plt.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_path, dpi=180)
    plt.close()
    return {
        "figure": str(out_path),
        "labels_provided": labels_path is not None,
        "label_classes": uniq_labels,
        "classifier": clf_summary,
        "decision_score_available": bool(np.isfinite(decision_score).any()),
    }


def visualize_slide_feature_space(
    *,
    slide_features_dir: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    labels_slide_col: str = "slide_id",
    labels_label_col: str | None = None,
    projection: str = "auto",
    random_seed: int = 42,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="pathology slide viz output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    features_dir = resolve_feature_store_dir(
        slide_features_dir,
        path_kind="pathology slide feature directory",
        must_exist=True,
    )
    labels_path = (
        _to_data_path(labels_table, path_kind="pathology labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    _, label_map, selected_label_col = _load_label_map(
        labels_path,
        slide_id_col=labels_slide_col,
        label_col=labels_label_col,
    )
    feature_map = _load_slide_feature_map(features_dir)
    slide_ids = sorted(feature_map.keys())
    x = _zscore_columns(np.stack([feature_map[sid] for sid in slide_ids], axis=0))
    proj, projection_meta = project_2d(x, method=projection, random_seed=random_seed)
    actual_projection = str(projection_meta.get("method") or projection).strip().lower()
    axis_prefix = actual_projection.upper()
    labels = [label_map.get(sid, "Unknown") for sid in slide_ids]
    projected_df = pd.DataFrame(
        {
            "slide_id": slide_ids,
            "pc1": proj[:, 0],
            "pc2": proj[:, 1],
            "label": labels,
        }
    )
    fig_path = out_dir / f"pathology_slide_feature_space__{actual_projection}2d__linear_hyperplane.png"
    scatter_summary = _draw_scatter_with_optional_hyperplane(
        projected_df,
        out_path=fig_path,
        title=(
            f"Pathology Slide Feature Space ({axis_prefix} 2D, coloured by {selected_label_col})"
            if labels_path is not None and selected_label_col
            else f"Pathology Slide Feature Space ({axis_prefix} 2D)"
        ),
        axis_prefix=axis_prefix,
        labels_path=labels_path,
        random_seed=random_seed,
        draw_hyperplane=True,
    )
    csv_path = out_dir / "pathology_slide_feature_space__projected_points.csv"
    projected_df.to_csv(csv_path, index=False)
    return {
        "feature_store_dir": str(features_dir),
        "n_slides": int(len(slide_ids)),
        "label_column": selected_label_col if labels_path is not None else None,
        "projected_points_csv": str(csv_path),
        "projection_method": actual_projection,
        "projection_fallback_reason": projection_meta.get("fallback_reason"),
        "pc1_var_ratio": projection_meta.get("pc1_var_ratio"),
        "pc2_var_ratio": projection_meta.get("pc2_var_ratio"),
        **scatter_summary,
    }


def visualize_tile_feature_space(
    *,
    tile_features_dir: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    labels_slide_col: str = "slide_id",
    labels_label_col: str | None = None,
    projection: str = "auto",
    random_seed: int = 42,
    max_tiles_total: int = 4000,
    max_tiles_per_slide: int = 128,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="pathology tile viz output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    features_dir = resolve_feature_store_dir(
        tile_features_dir,
        path_kind="pathology tile feature directory",
        must_exist=True,
    )
    labels_path = (
        _to_data_path(labels_table, path_kind="pathology labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    _, label_map, selected_label_col = _load_label_map(
        labels_path,
        slide_id_col=labels_slide_col,
        label_col=labels_label_col,
    )
    tile_map = _load_tile_feature_map(features_dir)
    rng = np.random.default_rng(random_seed)

    centroid_rows: list[dict[str, Any]] = []
    sampled_rows: list[dict[str, Any]] = []
    for slide_id in sorted(tile_map.keys()):
        entries = tile_map[slide_id]
        feats = np.stack([item[0] for item in entries], axis=0)
        centroid = feats.mean(axis=0)
        centroid_rows.append(
            {
                "slide_id": slide_id,
                "label": label_map.get(slide_id, "Unknown"),
                "vector": centroid,
                "n_tiles": int(len(entries)),
            }
        )
        take = min(int(max_tiles_per_slide), len(entries))
        indices = rng.choice(len(entries), size=take, replace=False) if len(entries) > take else np.arange(len(entries))
        for idx in indices.tolist():
            feat, coord = entries[idx]
            sampled_rows.append(
                {
                    "slide_id": slide_id,
                    "tile_index": int(idx),
                    "label": label_map.get(slide_id, "Unknown"),
                    "coord_x1": int(coord[0][0]),
                    "coord_y1": int(coord[0][1]),
                    "coord_x2": int(coord[1][0]),
                    "coord_y2": int(coord[1][1]),
                    "vector": feat,
                }
            )

    if len(sampled_rows) > max_tiles_total:
        sampled_idx = rng.choice(len(sampled_rows), size=int(max_tiles_total), replace=False)
        sampled_rows = [sampled_rows[int(i)] for i in sampled_idx.tolist()]

    centroid_vectors = _zscore_columns(np.stack([row["vector"] for row in centroid_rows], axis=0))
    centroid_proj, centroid_meta = project_2d(centroid_vectors, method=projection, random_seed=random_seed)
    centroid_projection = str(centroid_meta.get("method") or projection).strip().lower()
    centroid_axis_prefix = centroid_projection.upper()
    centroid_df = pd.DataFrame(
        {
            "slide_id": [row["slide_id"] for row in centroid_rows],
            "n_tiles": [row["n_tiles"] for row in centroid_rows],
            "pc1": centroid_proj[:, 0],
            "pc2": centroid_proj[:, 1],
            "label": [row["label"] for row in centroid_rows],
        }
    )
    centroid_fig = out_dir / f"pathology_tile_centroids__{centroid_projection}2d__linear_hyperplane.png"
    centroid_summary = _draw_scatter_with_optional_hyperplane(
        centroid_df,
        out_path=centroid_fig,
        title=(
            f"Representative Tile Centroids ({centroid_axis_prefix} 2D, coloured by {selected_label_col})"
            if labels_path is not None and selected_label_col
            else f"Representative Tile Centroids ({centroid_axis_prefix} 2D)"
        ),
        axis_prefix=centroid_axis_prefix,
        labels_path=labels_path,
        random_seed=random_seed,
        draw_hyperplane=True,
        alpha=0.9,
        size=48,
    )
    centroid_csv = out_dir / "pathology_tile_centroids__projected_points.csv"
    centroid_df.to_csv(centroid_csv, index=False)

    sampled_vectors = _zscore_columns(np.stack([row["vector"] for row in sampled_rows], axis=0))
    sampled_proj, sampled_meta = project_2d(sampled_vectors, method=projection, random_seed=random_seed)
    sampled_projection = str(sampled_meta.get("method") or projection).strip().lower()
    sampled_axis_prefix = sampled_projection.upper()
    sampled_df = pd.DataFrame(
        {
            "slide_id": [row["slide_id"] for row in sampled_rows],
            "tile_index": [row["tile_index"] for row in sampled_rows],
            "coord_x1": [row["coord_x1"] for row in sampled_rows],
            "coord_y1": [row["coord_y1"] for row in sampled_rows],
            "coord_x2": [row["coord_x2"] for row in sampled_rows],
            "coord_y2": [row["coord_y2"] for row in sampled_rows],
            "pc1": sampled_proj[:, 0],
            "pc2": sampled_proj[:, 1],
            "label": [row["label"] for row in sampled_rows],
        }
    )
    sampled_fig = out_dir / f"pathology_tile_feature_space__{sampled_projection}2d__sampled_tiles.png"
    sampled_summary = _draw_scatter_with_optional_hyperplane(
        sampled_df,
        out_path=sampled_fig,
        title=(
            f"Representative Tile Features (Sampled, {sampled_axis_prefix} 2D, coloured by {selected_label_col})"
            if labels_path is not None and selected_label_col
            else f"Representative Tile Features (Sampled, {sampled_axis_prefix} 2D)"
        ),
        axis_prefix=sampled_axis_prefix,
        labels_path=labels_path,
        random_seed=random_seed,
        draw_hyperplane=False,
        alpha=0.45,
        size=16,
    )
    sampled_csv = out_dir / "pathology_tile_feature_space__projected_points.csv"
    sampled_df.to_csv(sampled_csv, index=False)

    return {
        "feature_store_dir": str(features_dir),
        "n_slides": int(len(centroid_rows)),
        "n_tiles_projected": int(len(sampled_rows)),
        "label_column": selected_label_col if labels_path is not None else None,
        "centroid_projection": {
            "projected_points_csv": str(centroid_csv),
            "projection_method": centroid_projection,
            "projection_fallback_reason": centroid_meta.get("fallback_reason"),
            "pc1_var_ratio": centroid_meta.get("pc1_var_ratio"),
            "pc2_var_ratio": centroid_meta.get("pc2_var_ratio"),
            **centroid_summary,
        },
        "sampled_tile_projection": {
            "projected_points_csv": str(sampled_csv),
            "projection_method": sampled_projection,
            "projection_fallback_reason": sampled_meta.get("fallback_reason"),
            "pc1_var_ratio": sampled_meta.get("pc1_var_ratio"),
            "pc2_var_ratio": sampled_meta.get("pc2_var_ratio"),
            **sampled_summary,
        },
    }


def run_pathology_feature_plot_suite(
    *,
    output_dir: str | Path,
    slide_features_dir: str | Path | None = None,
    tile_features_dir: str | Path | None = None,
    labels_table: str | Path | None = None,
    labels_slide_col: str = "slide_id",
    labels_label_col: str | None = None,
    pathology_level: str = "auto",
    projection: str = "auto",
    random_seed: int = 42,
    max_tiles_total: int = 4000,
    max_tiles_per_slide: int = 128,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="pathology visualization output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {
        "output_dir": str(out_dir),
        "modules": {},
        "pathology_level": pathology_level,
        "requested_projection": projection,
    }
    selected_level = str(pathology_level or "auto").strip().lower()
    if selected_level not in {"auto", "slide", "tile", "both"}:
        raise ValueError(f"Unsupported pathology_level: {pathology_level}")
    run_slide = False
    run_tile = False
    if selected_level == "both":
        run_slide = slide_features_dir is not None
        run_tile = tile_features_dir is not None
    elif selected_level == "slide":
        run_slide = slide_features_dir is not None
    elif selected_level == "tile":
        run_tile = tile_features_dir is not None
    else:
        if tile_features_dir is not None:
            run_tile = True
        elif slide_features_dir is not None:
            run_slide = True
    if run_slide:
        summary["modules"]["slide_feature_space"] = visualize_slide_feature_space(
            slide_features_dir=slide_features_dir,
            output_dir=out_dir / "slide_feature_space",
            labels_table=labels_table,
            labels_slide_col=labels_slide_col,
            labels_label_col=labels_label_col,
            projection=projection,
            random_seed=random_seed,
        )
    if run_tile:
        summary["modules"]["tile_feature_space"] = visualize_tile_feature_space(
            tile_features_dir=tile_features_dir,
            output_dir=out_dir / "tile_feature_space",
            labels_table=labels_table,
            labels_slide_col=labels_slide_col,
            labels_label_col=labels_label_col,
            projection=projection,
            random_seed=random_seed,
            max_tiles_total=max_tiles_total,
            max_tiles_per_slide=max_tiles_per_slide,
        )
    if not summary["modules"]:
        raise ValueError("No pathology feature-space view could be produced. Check slide_features_dir, tile_features_dir, and pathology_level.")
    summary_path = out_dir / "pathology_feature_visualisation_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    summary["summary_json"] = str(summary_path)
    return summary

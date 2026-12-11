from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg", force=True)
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from liquidbiopsy_agent.multimodal.feature_store import (
    load_feature_store_payloads,
    resolve_feature_store_dir,
)
from liquidbiopsy_agent.analysis.signal_matrix import (
    infer_label_map_from_sample_ids,
    load_signal_matrix,
    matrix_summary_payload,
    pca_projection,
    zscore_matrix_columns,
)
from liquidbiopsy_agent.visualization.figure_style import (
    DIVERGING_CMAP, MISSING_COLOR, PRIMARY, SEQUENTIAL_CMAP,
    apply_plotly_style, group_styles, scientific_plot, wrap_label,
)
from liquidbiopsy_agent.visualization.figure_export import save_figure

from liquidbiopsy_agent.utils.storage import resolve_data_path
from liquidbiopsy_agent.visualization.projection import project_2d


def _to_data_path(path_value: str | Path, *, path_kind: str, must_exist: bool) -> Path:
    return resolve_data_path(path_value, path_kind=path_kind, must_exist=must_exist)


def _read_table(path: Path) -> pd.DataFrame:
    suffixes = [s.lower() for s in path.suffixes]
    if ".parquet" in suffixes or path.suffix.lower() in {".pq"}:
        return pd.read_parquet(path)
    if path.suffix.lower() in {".jsonl", ".ndjson"}:
        return pd.read_json(path, lines=True)
    if path.suffix.lower() == ".json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, list):
            return pd.DataFrame(payload)
        if isinstance(payload, dict):
            for key in ("samples", "metadata", "records", "data", "rows"):
                value = payload.get(key)
                if isinstance(value, list):
                    return pd.DataFrame(value)
            return pd.json_normalize(payload)
    if path.suffix.lower() in {".xlsx", ".xls"}:
        return pd.read_excel(path)
    if path.suffix.lower() == ".tsv":
        return pd.read_csv(path, sep="\t")
    return pd.read_csv(path)


def _draw_grouped_box_strip(df: pd.DataFrame, *, label_col: str, value_col: str) -> None:
    plot_df = df[[label_col, value_col]].copy()
    plot_df[value_col] = pd.to_numeric(plot_df[value_col], errors="coerce")
    plot_df = plot_df.dropna(subset=[label_col, value_col])
    if plot_df.empty:
        plt.text(0.5, 0.5, "No numeric values", ha="center", va="center")
        return
    labels = [str(label) for label in pd.unique(plot_df[label_col].astype(str))]
    grouped_values = [
        plot_df.loc[plot_df[label_col].astype(str) == label, value_col].to_numpy(dtype=float)
        for label in labels
    ]
    styles = group_styles(labels)
    positions = np.arange(1, len(labels) + 1)
    artists = plt.boxplot(
        grouped_values,
        positions=positions,
        orientation="vertical",
        tick_labels=[wrap_label(label) for label in labels],
        patch_artist=True,
        showfliers=False,
        boxprops={"edgecolor": "#607080", "linewidth": 1.0},
        medianprops={"color": "#1f2937", "linewidth": 1.4},
        whiskerprops={"color": "#6d7f95"},
        capprops={"color": "#6d7f95"},
    )
    for box, label in zip(artists["boxes"], labels):
        box.set_facecolor(styles[label]["color"])
        box.set_alpha(0.2)
    for x_pos, values, label in zip(positions, grouped_values, labels):
        if len(values) == 0:
            continue
        jitter = np.linspace(-0.12, 0.12, len(values)) if len(values) > 1 else np.array([0.0])
        plt.scatter(np.full(len(values), x_pos) + jitter, values, color=styles[label]["color"],
                    marker=styles[label]["marker"], s=20, alpha=0.8, zorder=3,
                    edgecolor="white", linewidth=0.3)


def _heatmap(*args, **kwargs):
    """Keep absent measurements visually separate from the scale's zero."""
    kwargs["cmap"] = plt.get_cmap(kwargs.get("cmap", SEQUENTIAL_CMAP)).with_extremes(bad=MISSING_COLOR)
    values = np.asarray(args[0] if args else kwargs["data"], dtype=float)
    if not np.isfinite(values).any():
        kwargs.setdefault("vmin", 0)
        kwargs.setdefault("vmax", 1)
        kwargs["cbar"] = False
    ax = sns.heatmap(*args, **kwargs)
    ax.set_facecolor(MISSING_COLOR)
    ax.set_xticklabels([wrap_label(label.get_text(), width=22) for label in ax.get_xticklabels()])
    ax.set_yticklabels([wrap_label(label.get_text(), width=40) for label in ax.get_yticklabels()])
    if not np.isfinite(values).all():
        ax.text(1, 1.01, "Grey: missing measurements", transform=ax.transAxes,
                ha="right", va="bottom", fontsize=9.5, color="#4B5963")
    if not np.isfinite(values).any():
        ax.text(.5, .5, "No observed values", transform=ax.transAxes, ha="center", va="center")
    return ax


def _load_label_map(
    labels_table: Path | None,
    *,
    sample_id_col: str,
    label_col: str,
) -> tuple[pd.DataFrame | None, dict[str, str]]:
    if labels_table is None:
        return None, {}
    labels_df = _read_table(labels_table)
    if sample_id_col not in labels_df.columns:
        raise ValueError(f"labels_table missing sample id column: {sample_id_col}")
    if label_col not in labels_df.columns:
        raise ValueError(f"labels_table missing label column: {label_col}")
    labels_df = labels_df.dropna(subset=[sample_id_col, label_col]).copy()
    labels_df[sample_id_col] = labels_df[sample_id_col].astype(str)
    labels_df[label_col] = labels_df[label_col].astype(str)
    label_map = dict(zip(labels_df[sample_id_col].tolist(), labels_df[label_col].tolist()))
    return labels_df, label_map


def _load_cfdna_feature_map(cfdna_features_dir: Path) -> dict[str, np.ndarray]:
    payload = load_feature_store_payloads(cfdna_features_dir)
    out: dict[str, np.ndarray] = {}
    for sid, value in payload.items():
        if isinstance(value, dict):
            value = value.get("feature", value)
        arr = np.asarray(value)
        arr = np.asarray(arr, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            continue
        out[str(sid)] = arr
    if not out:
        raise ValueError(f"No usable sample vectors in: {cfdna_features_dir}")
    dims = sorted({v.shape[0] for v in out.values()})
    if len(dims) != 1:
        raise ValueError(f"Inconsistent feature dimensions in cfDNA feature store: {dims}")
    return out


def _load_cnv_signal_series(file_path: Path) -> tuple[str, pd.Series] | None:
    lower = file_path.name.lower()
    if lower.endswith("_bin_counts.parquet"):
        sid = file_path.name[: -len("_bin_counts.parquet")]
        df = pd.read_parquet(file_path)
        needed = {"chrom", "start", "end", "count"}
        if df.empty or not needed.issubset(set(df.columns)):
            return None
        key = df["chrom"].astype(str) + ":" + df["start"].astype(str) + "-" + df["end"].astype(str)
        counts = df["count"].astype(float).to_numpy()
        norm = np.log2((counts + 1.0) / (counts.mean() + 1.0))
        return sid, pd.Series(norm, index=key)
    if lower.endswith("_corrected_bins.csv") or lower.endswith("_bin_counts.csv"):
        suffix = "_corrected_bins.csv" if lower.endswith("_corrected_bins.csv") else "_bin_counts.csv"
        sid = file_path.name[: -len(suffix)]
        df = pd.read_csv(file_path)
        needed = {"chrom", "start", "end"}
        if df.empty or not needed.issubset(set(df.columns)):
            return None
        value_col = next(
            (
                col
                for col in ("smoothed_log2_ratio", "log2_ratio", "corrected_count", "count")
                if col in df.columns
            ),
            None,
        )
        if value_col is None:
            return None
        key = df["chrom"].astype(str) + ":" + df["start"].astype(str) + "-" + df["end"].astype(str)
        values = pd.to_numeric(df[value_col], errors="coerce").fillna(0.0).to_numpy(dtype=float)
        if value_col in {"corrected_count", "count"}:
            values = np.log2((values + 1.0) / (np.mean(values) + 1.0))
        return sid, pd.Series(values, index=key)
    return None


def _pick_first_column(df: pd.DataFrame, candidates: tuple[str, ...]) -> str | None:
    mapping = {str(c).strip().lower(): str(c) for c in df.columns}
    for candidate in candidates:
        if candidate.lower() in mapping:
            return mapping[candidate.lower()]
    return None


def _infer_cnv_aux_dir(cnv_dir: Path, dirname: str) -> Path | None:
    candidates = [
        cnv_dir / dirname,
        cnv_dir.parent / dirname,
    ]
    for candidate in candidates:
        if candidate.exists() and candidate.is_dir():
            return candidate
    return None


def _load_region_signal_matrix(region_signal_table: Path, *, max_features: int) -> tuple[pd.DataFrame, str]:
    source = region_signal_table
    if region_signal_table.is_dir():
        matrix_csv = region_signal_table / "region_signal_matrix.csv"
        long_csv = region_signal_table / "region_signal_long.csv"
        if matrix_csv.exists():
            source = matrix_csv
        elif long_csv.exists():
            source = long_csv
        else:
            raise ValueError(f"No region_signal_matrix.csv or region_signal_long.csv found in: {region_signal_table}")
    df = _read_table(source)
    sample_col = _pick_first_column(df, ("sample_id", "sample", "Sample", "Tumor_Sample_Barcode"))
    if sample_col is None:
        raise ValueError(f"region signal table missing sample column: {source}")
    region_col = _pick_first_column(df, ("region_id", "region", "feature", "gene", "panel_region"))
    value_col = _pick_first_column(
        df,
        (
            "signal_over_background",
            "scaled_rpm",
            "scaled_count",
            "rpm",
            "count",
            "signal",
            "value",
            "coverage",
            "score",
            "enrichment",
        ),
    )
    numeric_cols = [c for c in df.columns if c != sample_col and pd.api.types.is_numeric_dtype(df[c])]
    if region_col is not None and value_col is not None and region_col != value_col:
        work = df[[sample_col, region_col, value_col]].copy()
        work[sample_col] = work[sample_col].astype(str)
        work[region_col] = work[region_col].astype(str)
        work[value_col] = pd.to_numeric(work[value_col], errors="coerce")
        work = work.dropna(subset=[sample_col, region_col, value_col])
        matrix = work.pivot_table(index=sample_col, columns=region_col, values=value_col, fill_value=0.0).sort_index()
        source_kind = "long_table"
    else:
        if not numeric_cols:
            raise ValueError(f"No numeric region-signal features found in: {source}")
        matrix = df[[sample_col] + numeric_cols].copy()
        matrix[sample_col] = matrix[sample_col].astype(str)
        matrix = matrix.drop_duplicates(subset=[sample_col], keep="last").set_index(sample_col).sort_index()
        source_kind = "matrix_table"
    if matrix.empty:
        raise ValueError(f"No usable region-signal matrix rows parsed from: {source}")
    if matrix.shape[1] > int(max_features):
        keep = matrix.var(axis=0).sort_values(ascending=False).head(int(max_features)).index
        matrix = matrix.loc[:, keep]
    # Preserve the established numerical matrix and normalization. Only true
    # missing entries still available in a supplied wide matrix are retained as
    # display metadata; structural long-table gaps keep their existing meaning.
    missing_cells = [(str(matrix.index[row]), str(matrix.columns[column]))
                     for row, column in zip(*np.where(matrix.isna().to_numpy()))] if source_kind == "matrix_table" else []
    result = matrix.astype(float).fillna(0.0)
    result.attrs["display_missing_cells"] = missing_cells
    return result, source_kind


def _load_arm_burden_table(arm_burden_dir: Path) -> pd.DataFrame:
    files = sorted(
        p for p in arm_burden_dir.glob("*_arm_burden.csv") if p.is_file() and not p.name.startswith(("._", "."))
    )
    rows: list[pd.DataFrame] = []
    for path in files:
        sample_id = path.name[: -len("_arm_burden.csv")]
        df = pd.read_csv(path)
        arm_col = _pick_first_column(df, ("arm", "arm_label", "chrom_arm"))
        value_col = _pick_first_column(df, ("mean_log2_ratio", "abs_mean_log2_ratio"))
        if arm_col is None or value_col is None:
            continue
        part = df.copy()
        part["sample_id"] = sample_id
        part[arm_col] = part[arm_col].astype(str)
        part[value_col] = pd.to_numeric(part[value_col], errors="coerce")
        part = part.dropna(subset=[arm_col, value_col])
        if part.empty:
            continue
        part = part.rename(columns={arm_col: "arm", value_col: "arm_signal"})
        rows.append(part[["sample_id", "arm", "arm_signal"]])
    if not rows:
        return pd.DataFrame(columns=["sample_id", "arm", "arm_signal"])
    return pd.concat(rows, ignore_index=True)


def _load_segments_table(segments_dir: Path) -> pd.DataFrame:
    files = sorted(
        p for p in segments_dir.glob("*_segments.csv") if p.is_file() and not p.name.startswith(("._", "."))
    )
    rows: list[pd.DataFrame] = []
    for path in files:
        sample_id = path.name[: -len("_segments.csv")]
        df = pd.read_csv(path)
        if df.empty:
            continue
        part = df.copy()
        part["sample_id"] = sample_id
        if "mean_log2_ratio" in part.columns:
            part["mean_log2_ratio"] = pd.to_numeric(part["mean_log2_ratio"], errors="coerce")
        rows.append(part)
    if not rows:
        return pd.DataFrame(columns=["sample_id", "segment_id", "mean_log2_ratio"])
    return pd.concat(rows, ignore_index=True)


def _zscore_columns(x: np.ndarray) -> np.ndarray:
    mean = x.mean(axis=0, keepdims=True)
    std = x.std(axis=0, keepdims=True)
    std = np.where(std < 1e-8, 1.0, std)
    return (x - mean) / std


def _pca_2d(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    if x.ndim != 2:
        raise ValueError(f"PCA input must be 2D, got {x.shape}")
    centered = x - x.mean(axis=0, keepdims=True)
    _, _, vt = np.linalg.svd(centered, full_matrices=False)
    n_comp = min(2, vt.shape[0])
    basis = vt[:n_comp].T
    proj = centered @ basis
    if n_comp < 2:
        proj = np.concatenate([proj, np.zeros((proj.shape[0], 2 - n_comp), dtype=proj.dtype)], axis=1)
    return proj.astype(np.float32), basis.astype(np.float32)


def _cosine_similarity_matrix(x: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    norms = np.where(norms < 1e-8, 1.0, norms)
    unit = x / norms
    return unit @ unit.T


@scientific_plot
def plot_feature_space_with_hyperplane(
    *,
    cfdna_features_dir: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    projection: str = "auto",
    random_seed: int = 42,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA viz output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)

    features_dir = resolve_feature_store_dir(
        cfdna_features_dir,
        path_kind="cfDNA feature directory",
        must_exist=True,
    )
    labels_path = (
        _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    _, label_map = _load_label_map(
        labels_path,
        sample_id_col=sample_id_col,
        label_col=label_col,
    )
    feature_map = _load_cfdna_feature_map(features_dir)
    sample_ids = sorted(feature_map.keys())
    x = np.stack([feature_map[sid] for sid in sample_ids], axis=0)
    x = _zscore_columns(x)
    proj, projection_meta = project_2d(x, method=projection, random_seed=random_seed)
    actual_projection = str(projection_meta.get("method") or projection)

    labels = [label_map.get(sid, "Unknown") for sid in sample_ids]
    uniq_labels = sorted(set(labels))
    label_ids = np.array([uniq_labels.index(v) for v in labels], dtype=np.int64)

    projected_df = pd.DataFrame(
        {
            "sample_id": sample_ids,
            "pc1": proj[:, 0],
            "pc2": proj[:, 1],
            "label": labels,
            "label_id": label_ids,
        }
    )

    clf_summary: dict[str, Any] = {
        "hyperplane_drawn": False,
        "reason": None,
        "acc_2d": None,
        "auc_2d": None,
    }
    decision_score = np.full((len(sample_ids),), np.nan, dtype=np.float32)

    fig_path = out_dir / f"cfdna_feature_space__{actual_projection}2d__linear_hyperplane.png"
    plt.figure(figsize=(8, 6))
    styles = group_styles(uniq_labels)
    for i, label in enumerate(uniq_labels):
        mask = projected_df["label"] == label
        plt.scatter(
            projected_df.loc[mask, "pc1"],
            projected_df.loc[mask, "pc2"],
            s=40,
            alpha=0.8,
            label=label,
            color=styles[str(label)]["color"],
            marker=styles[str(label)]["marker"],
            edgecolors="white", linewidths=0.6,
        )

    if labels_path is not None and len(uniq_labels) == 2:
        try:
            from sklearn.metrics import roc_auc_score
            from sklearn.svm import LinearSVC

            y = np.array([0 if v == uniq_labels[0] else 1 for v in labels], dtype=np.int64)
            clf = LinearSVC(random_state=random_seed, dual="auto")
            clf.fit(proj, y)
            pred = clf.predict(proj)
            acc = float((pred == y).mean())
            score = clf.decision_function(proj).astype(np.float32)
            decision_score = score
            auc = float(roc_auc_score(y, score))
            clf_summary["hyperplane_drawn"] = True
            clf_summary["acc_2d"] = acc
            clf_summary["auc_2d"] = auc

            w = clf.coef_[0]
            b = float(clf.intercept_[0])
            x_min, x_max = float(projected_df["pc1"].min()), float(projected_df["pc1"].max())
            xs = np.linspace(x_min - 0.2, x_max + 0.2, 300)
            if abs(float(w[1])) > 1e-8:
                ys = -(w[0] * xs + b) / w[1]
                ys_m_pos = -(w[0] * xs + b - 1.0) / w[1]
                ys_m_neg = -(w[0] * xs + b + 1.0) / w[1]
                plt.plot(xs, ys, color="black", linewidth=2.0, label="Linear hyperplane")
                plt.plot(xs, ys_m_pos, color="black", linewidth=1.0, linestyle="--", alpha=0.7)
                plt.plot(xs, ys_m_neg, color="black", linewidth=1.0, linestyle="--", alpha=0.7)
            else:
                x0 = -(b / w[0]) if abs(float(w[0])) > 1e-8 else 0.0
                plt.axvline(x=x0, color="black", linewidth=2.0, label="Linear hyperplane")

            plt.title(f"cfDNA Feature Space ({actual_projection.upper()} 2D) | ACC={acc:.3f} AUC={auc:.3f}")
        except Exception as exc:
            clf_summary["reason"] = f"Hyperplane skipped: {type(exc).__name__}: {exc}"
            warnings.warn(clf_summary["reason"], stacklevel=2)
            plt.title(f"cfDNA Feature Space ({actual_projection.upper()} 2D)")
    else:
        if labels_path is None:
            clf_summary["reason"] = "No labels_table provided."
        else:
            clf_summary["reason"] = f"Need binary labels for hyperplane; got {len(uniq_labels)} classes."
        plt.title(f"cfDNA Feature Space ({actual_projection.upper()} 2D)")

    plt.xlabel(f"{actual_projection.upper()}-1")
    plt.ylabel(f"{actual_projection.upper()}-2")
    plt.legend(loc="best", fontsize=11)
    plt.tight_layout()
    save_figure(plt.gcf(), fig_path)
    plt.close()

    projected_df["decision_score"] = decision_score
    projected_csv = out_dir / "cfdna_feature_space__projected_points.csv"
    projected_df.to_csv(projected_csv, index=False)

    norm_df = pd.DataFrame(
        {
            "sample_id": sample_ids,
            "label": labels,
            "feature_norm": np.linalg.norm(x, axis=1),
        }
    )
    norm_csv = out_dir / "cfdna_feature_space__feature_norms.csv"
    norm_df.to_csv(norm_csv, index=False)

    norm_fig = out_dir / "cfdna_feature_space__feature_norm_distribution.png"
    plt.figure(figsize=(8, 5))
    if len(set(labels)) > 1:
        _draw_grouped_box_strip(norm_df, label_col="label", value_col="feature_norm")
    else:
        sns.histplot(norm_df["feature_norm"], bins=min(20, max(5, len(norm_df))), kde=False, color=PRIMARY)
    plt.title("cfDNA Feature Norm Distribution")
    plt.xlabel("Label" if len(set(labels)) > 1 else "Feature norm")
    plt.ylabel("Feature norm" if len(set(labels)) > 1 else "Count")
    plt.tight_layout()
    save_figure(plt.gcf(), norm_fig)
    plt.close()

    cosine = _cosine_similarity_matrix(x)
    order = np.argsort(np.array(labels, dtype=object).astype(str))
    ordered_ids = [sample_ids[idx] for idx in order]
    ordered_labels = [labels[idx] for idx in order]
    cosine_ordered = cosine[np.ix_(order, order)]
    cosine_df = pd.DataFrame(cosine_ordered, index=ordered_ids, columns=ordered_ids)
    cosine_csv = out_dir / "cfdna_feature_space__cosine_similarity.csv"
    cosine_df.to_csv(cosine_csv)

    heatmap_fig = out_dir / "cfdna_feature_space__cosine_similarity_heatmap.png"
    plt.figure(figsize=(max(7, 0.35 * len(ordered_ids)), max(6, 0.35 * len(ordered_ids))))
    _heatmap(cosine_df, cmap=DIVERGING_CMAP, center=0.0, cbar_kws={"label": "cosine similarity"})
    plt.title("cfDNA Feature Cosine Similarity")
    plt.xlabel("Samples")
    plt.ylabel("Samples")
    plt.tight_layout()
    save_figure(plt.gcf(), heatmap_fig)
    plt.close()

    return {
        "figure": str(fig_path),
        "projected_csv": str(projected_csv),
        "feature_norm_csv": str(norm_csv),
        "feature_norm_figure": str(norm_fig),
        "cosine_similarity_csv": str(cosine_csv),
        "cosine_similarity_figure": str(heatmap_fig),
        "samples": int(len(sample_ids)),
        "feature_dim": int(x.shape[1]),
        "projection_method": actual_projection,
        "projection_fallback_reason": projection_meta.get("fallback_reason"),
        "pc1_var_ratio": projection_meta.get("pc1_var_ratio"),
        "pc2_var_ratio": projection_meta.get("pc2_var_ratio"),
        "labels_provided": labels_path is not None,
        "label_classes": uniq_labels,
        "ordered_labels": ordered_labels,
        "hyperplane": clf_summary,
    }


@scientific_plot
def visualize_fragmentomics(
    *,
    frag_dir: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    max_samples_for_overlay: int = 40,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA viz output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    frag_path = _to_data_path(frag_dir, path_kind="fragmentomics dir", must_exist=True)
    if not frag_path.is_dir():
        raise NotADirectoryError(f"fragmentomics dir is not a folder: {frag_path}")

    labels_path = (
        _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    _, label_map = _load_label_map(
        labels_path,
        sample_id_col=sample_id_col,
        label_col=label_col,
    )

    hist_files = sorted(p for p in frag_path.glob("*_length_hist.parquet") if p.is_file())
    if not hist_files:
        raise ValueError(f"No *_length_hist.parquet found in: {frag_path}")

    sampled_files = hist_files[: max(1, int(max_samples_for_overlay))]
    rows: list[pd.DataFrame] = []
    for f in sampled_files:
        sid = f.name.replace("_length_hist.parquet", "")
        df = pd.read_parquet(f)
        if df.empty:
            continue
        part = df.copy()
        part["sample_id"] = sid
        part["label"] = label_map.get(sid, "Unknown")
        part["bin_mid"] = (part["bin_start"] + part["bin_end"]) / 2.0
        rows.append(part)

    if not rows:
        raise ValueError(f"No valid histogram rows loaded from: {frag_path}")

    hist_df = pd.concat(rows, ignore_index=True)
    agg = (
        hist_df.groupby(["label", "bin_mid"], as_index=False)["count"]
        .sum()
        .sort_values(["label", "bin_mid"])
        .reset_index(drop=True)
    )
    agg["density"] = agg.groupby("label")["count"].transform(lambda s: s / (s.sum() + 1e-9))

    fig_dist = out_dir / "cfdna_fragmentomics__length_distribution_by_label.png"
    plt.figure(figsize=(9, 5))
    styles = group_styles(agg["label"].astype(str))
    for label, part in agg.groupby("label"):
        style = styles[str(label)]
        plt.plot(part["bin_mid"], part["density"], linewidth=1.8, label=wrap_label(label),
                 color=style["color"], linestyle=style["linestyle"], marker=style["marker"],
                 markersize=4, markevery=max(1, len(part) // 12))
    plt.title("Fragment Length Distribution (Grouped)")
    plt.xlabel("Fragment length")
    plt.ylabel("Density")
    plt.legend(loc="best", fontsize=11)
    plt.tight_layout()
    save_figure(plt.gcf(), fig_dist)
    plt.close()

    short_ratio_fig = None
    short_ratio_csv = None
    frag_summary_path = frag_path / "frag_summary.parquet"
    if frag_summary_path.exists():
        summary_df = pd.read_parquet(frag_summary_path)
        if "sample_id" in summary_df.columns and "short_100_150_ratio" in summary_df.columns:
            summary_df = summary_df.copy()
            summary_df["sample_id"] = summary_df["sample_id"].astype(str)
            summary_df["label"] = summary_df["sample_id"].map(label_map).fillna("Unknown")
            short_ratio_csv = out_dir / "cfdna_fragmentomics__short_fragment_ratio_table.csv"
            summary_df.to_csv(short_ratio_csv, index=False)

            short_ratio_fig = out_dir / "cfdna_fragmentomics__short_fragment_ratio_boxplot.png"
            plt.figure(figsize=(8, 5))
            _draw_grouped_box_strip(summary_df, label_col="label", value_col="short_100_150_ratio")
            plt.title("Short Fragment Ratio (100-150bp)")
            plt.xlabel("Label")
            plt.ylabel("short_100_150_ratio")
            plt.tight_layout()
            save_figure(plt.gcf(), short_ratio_fig)
            plt.close()

            candidate_metrics = [
                metric
                for metric in (
                    "len_median",
                    "mono_peak_strength_proxy",
                    "di_ratio_proxy",
                    "frag_entropy",
                )
                if metric in summary_df.columns
            ]
            metric_boxplot_fig = None
            metric_summary_csv = None
            if candidate_metrics:
                selected_metric = candidate_metrics[0]
                metric_boxplot_fig = out_dir / f"cfdna_fragmentomics__{selected_metric}_boxplot.png"
                plt.figure(figsize=(8, 5))
                _draw_grouped_box_strip(summary_df, label_col="label", value_col=selected_metric)
                plt.title(f"Fragmentomics Metric: {selected_metric}")
                plt.xlabel("Label")
                plt.ylabel(selected_metric)
                plt.tight_layout()
                save_figure(plt.gcf(), metric_boxplot_fig)
                plt.close()

                metric_summary = summary_df.groupby("label", as_index=False)[candidate_metrics].mean(numeric_only=True)
                metric_summary_csv = out_dir / "cfdna_fragmentomics__label_metric_summary.csv"
                metric_summary.to_csv(metric_summary_csv, index=False)

    density_csv = out_dir / "cfdna_fragmentomics__length_density_by_label.csv"
    agg.to_csv(density_csv, index=False)

    return {
        "hist_files_used": int(len(sampled_files)),
        "density_csv": str(density_csv),
        "distribution_figure": str(fig_dist),
        "short_ratio_csv": str(short_ratio_csv) if short_ratio_csv else None,
        "short_ratio_figure": str(short_ratio_fig) if short_ratio_fig else None,
        "label_metric_summary_csv": str(metric_summary_csv) if "metric_summary_csv" in locals() and metric_summary_csv else None,
        "metric_boxplot_figure": str(metric_boxplot_fig) if "metric_boxplot_fig" in locals() and metric_boxplot_fig else None,
    }


@scientific_plot
def visualize_methylation_proxy(
    *,
    meth_summary_path: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    max_features: int = 50,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA viz output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = _to_data_path(meth_summary_path, path_kind="meth summary table", must_exist=True)
    df = _read_table(summary_path)
    if "sample_id" not in df.columns:
        raise ValueError("meth summary table must contain column: sample_id")

    labels_path = (
        _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    _, label_map = _load_label_map(
        labels_path,
        sample_id_col=sample_id_col,
        label_col=label_col,
    )

    value_cols = [c for c in df.columns if c.endswith("_mean_count")]
    if not value_cols:
        value_cols = [c for c in df.columns if c != "sample_id" and pd.api.types.is_numeric_dtype(df[c])]
    if not value_cols:
        raise ValueError("No numeric methylation-proxy columns found.")

    work = df[["sample_id"] + value_cols].copy()
    work["sample_id"] = work["sample_id"].astype(str)
    if len(value_cols) > int(max_features):
        variances = work[value_cols].var(axis=0).sort_values(ascending=False)
        keep_cols = variances.head(int(max_features)).index.tolist()
    else:
        keep_cols = value_cols

    matrix = work.set_index("sample_id")[keep_cols].astype(float)
    missing = matrix.isna()
    matrix = (matrix - matrix.mean(axis=0)) / matrix.std(axis=0).replace(0.0, 1.0)
    matrix = matrix.fillna(0.0)

    row_labels = pd.Series(matrix.index, index=matrix.index).map(label_map).fillna("Unknown")
    order = row_labels.sort_values().index
    matrix = matrix.loc[order]
    row_labels = row_labels.loc[order]

    fig_path = out_dir / "cfdna_methylation_proxy__heatmap.png"
    plt.figure(figsize=(max(8, 0.25 * matrix.shape[1]), max(6, 0.25 * matrix.shape[0])))
    _heatmap(matrix.mask(missing.loc[order]), cmap=DIVERGING_CMAP, center=0.0, cbar_kws={"label": "z-score"})
    plt.title("Methylation Proxy Heatmap")
    plt.xlabel("Features")
    plt.ylabel("Samples")
    plt.tight_layout()
    save_figure(plt.gcf(), fig_path)
    plt.close()

    out_matrix = matrix.copy()
    out_matrix.insert(0, "label", row_labels.values)
    matrix_csv = out_dir / "cfdna_methylation_proxy__matrix.csv"
    out_matrix.to_csv(matrix_csv)

    top_effects_csv = None
    top_effects_fig = None
    unique_labels = sorted(set(row_labels.astype(str).tolist()))
    if len(unique_labels) >= 2:
        label_frame = work[["sample_id"] + keep_cols].copy()
        label_frame["label"] = label_frame["sample_id"].map(label_map).fillna("Unknown")
        label_means = label_frame.groupby("label")[keep_cols].mean(numeric_only=True)
        if len(label_means.index) >= 2:
            if len(label_means.index) == 2:
                effect = label_means.loc[label_means.index[1]] - label_means.loc[label_means.index[0]]
            else:
                effect = label_means.max(axis=0) - label_means.min(axis=0)
            effect_df = (
                pd.DataFrame({"feature": effect.index.astype(str), "effect_size": effect.abs().to_numpy(), "signed_effect": effect.to_numpy()})
                .sort_values("effect_size", ascending=False)
                .head(min(20, len(effect)))
                .reset_index(drop=True)
            )
            top_effects_csv = out_dir / "cfdna_methylation_proxy__top_feature_effects.csv"
            effect_df.to_csv(top_effects_csv, index=False)

            top_effects_fig = out_dir / "cfdna_methylation_proxy__top_feature_effects.png"
            plt.figure(figsize=(9, max(4, 0.3 * len(effect_df))))
            sns.barplot(data=effect_df, x="signed_effect", y="feature", orient="h", color=PRIMARY)
            plt.title("Top Methylation-Proxy Feature Differences")
            plt.xlabel("Signed effect")
            plt.ylabel("Feature")
            plt.tight_layout()
            save_figure(plt.gcf(), top_effects_fig)
            plt.close()

    return {
        "samples": int(matrix.shape[0]),
        "features": int(matrix.shape[1]),
        "matrix_csv": str(matrix_csv),
        "figure": str(fig_path),
        "top_feature_effects_csv": str(top_effects_csv) if top_effects_csv else None,
        "top_feature_effects_figure": str(top_effects_fig) if top_effects_fig else None,
    }


@scientific_plot
def visualize_region_signal_heatmap(
    *,
    region_signal_table: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    max_features: int = 80,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA region-signal viz output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    region_path = _to_data_path(region_signal_table, path_kind="region signal table", must_exist=True)
    matrix, source_kind = _load_region_signal_matrix(region_path, max_features=max_features)

    labels_path = (
        _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    _, label_map = _load_label_map(
        labels_path,
        sample_id_col=sample_id_col,
        label_col=label_col,
    )

    work = matrix.copy()
    work.index = work.index.astype(str)
    z_matrix = (work - work.mean(axis=0)) / work.std(axis=0).replace(0.0, 1.0)
    z_matrix = z_matrix.fillna(0.0)
    row_labels = pd.Series(z_matrix.index, index=z_matrix.index).map(label_map).fillna("Unknown")
    order = row_labels.sort_values().index
    z_matrix = z_matrix.loc[order]
    row_labels = row_labels.loc[order]
    display_matrix = z_matrix.copy()
    for sample, feature in matrix.attrs.get("display_missing_cells", []):
        display_matrix.loc[sample, feature] = np.nan

    fig_path = out_dir / "cfdna_region_signal__heatmap.png"
    plt.figure(figsize=(max(8, 0.28 * z_matrix.shape[1]), max(6, 0.25 * z_matrix.shape[0])))
    _heatmap(display_matrix, cmap=DIVERGING_CMAP, center=0.0, cbar_kws={"label": "z-score"})
    plt.title("cfDNA Region-Signal Heatmap")
    plt.xlabel("Regions")
    plt.ylabel("Samples")
    plt.tight_layout()
    save_figure(plt.gcf(), fig_path)
    plt.close()

    out_matrix = z_matrix.copy()
    out_matrix.insert(0, "label", row_labels.values)
    matrix_csv = out_dir / "cfdna_region_signal__matrix.csv"
    out_matrix.to_csv(matrix_csv)

    top_effects_csv = None
    top_effects_fig = None
    unique_labels = sorted(set(row_labels.astype(str).tolist()))
    if len(unique_labels) >= 2:
        label_frame = work.copy()
        label_frame.insert(0, "label", pd.Series(work.index, index=work.index).map(label_map).fillna("Unknown"))
        label_means = label_frame.groupby("label")[list(work.columns)].mean(numeric_only=True)
        if len(label_means.index) >= 2:
            if len(label_means.index) == 2:
                effect = label_means.loc[label_means.index[1]] - label_means.loc[label_means.index[0]]
            else:
                effect = label_means.max(axis=0) - label_means.min(axis=0)
            effect_df = (
                pd.DataFrame({"region": effect.index.astype(str), "effect_size": effect.abs().to_numpy(), "signed_effect": effect.to_numpy()})
                .sort_values("effect_size", ascending=False)
                .head(min(20, len(effect)))
                .reset_index(drop=True)
            )
            top_effects_csv = out_dir / "cfdna_region_signal__top_region_effects.csv"
            effect_df.to_csv(top_effects_csv, index=False)

            top_effects_fig = out_dir / "cfdna_region_signal__top_region_effects.png"
            plt.figure(figsize=(9, max(4, 0.3 * len(effect_df))))
            sns.barplot(data=effect_df, x="signed_effect", y="region", orient="h", color=PRIMARY)
            plt.title("Top Region-Signal Differences")
            plt.xlabel("Signed effect")
            plt.ylabel("Region")
            plt.tight_layout()
            save_figure(plt.gcf(), top_effects_fig)
            plt.close()

    return {
        "source_kind": source_kind,
        "samples": int(z_matrix.shape[0]),
        "regions": int(z_matrix.shape[1]),
        "matrix_csv": str(matrix_csv),
        "figure": str(fig_path),
        "top_region_effects_csv": str(top_effects_csv) if top_effects_csv else None,
        "top_region_effects_figure": str(top_effects_fig) if top_effects_fig else None,
    }


@scientific_plot
def visualize_cnv_heatmap(
    *,
    cnv_dir: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    max_bins: int = 1200,
    max_samples: int | None = None,
    arm_burden_dir: str | Path | None = None,
    segments_dir: str | Path | None = None,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA viz output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    cnv_path = _to_data_path(cnv_dir, path_kind="cnv dir", must_exist=True)
    if not cnv_path.is_dir():
        raise NotADirectoryError(f"cnv dir is not a folder: {cnv_path}")
    arm_burden_path = (
        _to_data_path(arm_burden_dir, path_kind="arm burden dir", must_exist=True)
        if arm_burden_dir is not None
        else _infer_cnv_aux_dir(cnv_path, "arm_burden")
    )
    segments_path = (
        _to_data_path(segments_dir, path_kind="segments dir", must_exist=True)
        if segments_dir is not None
        else _infer_cnv_aux_dir(cnv_path, "segments")
    )

    labels_path = (
        _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    _, label_map = _load_label_map(
        labels_path,
        sample_id_col=sample_id_col,
        label_col=label_col,
    )

    bin_files = sorted(
        p
        for pattern in ("*_bin_counts.parquet", "*_corrected_bins.csv", "*_bin_counts.csv")
        for p in cnv_path.glob(pattern)
        if p.is_file() and not p.name.startswith(("._", "."))
    )
    if not bin_files:
        raise ValueError(f"No supported CNV bin tables found in: {cnv_path}")
    if max_samples is not None:
        bin_files = bin_files[: max(1, int(max_samples))]

    sample_series: dict[str, pd.Series] = {}
    for f in bin_files:
        parsed = _load_cnv_signal_series(f)
        if parsed is None:
            continue
        sid, series = parsed
        sample_series[sid] = series

    if not sample_series:
        raise ValueError(f"No valid CNV bin matrices parsed from: {cnv_path}")

    matrix = pd.DataFrame.from_dict(sample_series, orient="index").fillna(0.0)
    if matrix.shape[1] > int(max_bins):
        top_bins = matrix.var(axis=0).sort_values(ascending=False).head(int(max_bins)).index
        matrix = matrix.loc[:, top_bins]

    row_labels = pd.Series(matrix.index, index=matrix.index).map(label_map).fillna("Unknown")
    order = row_labels.sort_values().index
    matrix = matrix.loc[order]
    row_labels = row_labels.loc[order]

    fig_path = out_dir / "cfdna_cnv__heatmap.png"
    plt.figure(figsize=(max(8, 0.008 * matrix.shape[1]), max(6, 0.25 * matrix.shape[0])))
    _heatmap(matrix, cmap=DIVERGING_CMAP, center=0.0, cbar_kws={"label": "log2 normalized count"})
    plt.title("CNV Heatmap")
    plt.xlabel("Genomic bins")
    plt.ylabel("Samples")
    plt.tight_layout()
    save_figure(plt.gcf(), fig_path)
    plt.close()

    out_matrix = matrix.copy()
    out_matrix.insert(0, "label", row_labels.values)
    matrix_csv = out_dir / "cfdna_cnv__matrix.csv"
    out_matrix.to_csv(matrix_csv)

    cnv_summary_csv = None
    cnv_summary_fig = None
    summary_path = cnv_path / "cnv_summary.parquet"
    summary_csv_path = cnv_path / "cnv_summary.csv"
    if summary_path.exists() or summary_csv_path.exists():
        summary_df = pd.read_parquet(summary_path) if summary_path.exists() else pd.read_csv(summary_csv_path)
        if "sample_id" in summary_df.columns:
            summary_df = summary_df.copy()
            summary_df["sample_id"] = summary_df["sample_id"].astype(str)
            summary_df["label"] = summary_df["sample_id"].map(label_map).fillna("Unknown")
            candidate_metrics = [
                metric
                for metric in ("aneuploidy_score_proxy", "cnv_mad", "amp_burden", "del_burden", "seg_count")
                if metric in summary_df.columns
            ]
            if candidate_metrics:
                selected_metric = candidate_metrics[0]
                cnv_summary_fig = out_dir / f"cfdna_cnv__{selected_metric}_boxplot.png"
                plt.figure(figsize=(8, 5))
                _draw_grouped_box_strip(summary_df, label_col="label", value_col=selected_metric)
                plt.title(f"CNV Metric: {selected_metric}")
                plt.xlabel("Label")
                plt.ylabel(selected_metric)
                plt.tight_layout()
                save_figure(plt.gcf(), cnv_summary_fig)
                plt.close()

                cnv_summary = summary_df.groupby("label", as_index=False)[candidate_metrics].mean(numeric_only=True)
                cnv_summary_csv = out_dir / "cfdna_cnv__label_metric_summary.csv"
                cnv_summary.to_csv(cnv_summary_csv, index=False)

    arm_matrix_csv = None
    arm_heatmap_fig = None
    if arm_burden_path is not None:
        arm_df = _load_arm_burden_table(arm_burden_path)
        if not arm_df.empty:
            arm_df = arm_df.copy()
            arm_df["label"] = arm_df["sample_id"].map(label_map).fillna("Unknown")
            arm_matrix = arm_df.pivot_table(index="sample_id", columns="arm", values="arm_signal", fill_value=0.0)
            if not arm_matrix.empty:
                row_labels_arm = pd.Series(arm_matrix.index, index=arm_matrix.index).map(label_map).fillna("Unknown")
                arm_order = row_labels_arm.sort_values().index
                arm_matrix = arm_matrix.loc[arm_order]
                out_arm = arm_matrix.copy()
                out_arm.insert(0, "label", row_labels_arm.loc[arm_order].values)
                arm_matrix_csv = out_dir / "cfdna_cnv__arm_burden_matrix.csv"
                out_arm.to_csv(arm_matrix_csv)

                arm_heatmap_fig = out_dir / "cfdna_cnv__arm_burden_heatmap.png"
                plt.figure(figsize=(max(8, 0.3 * arm_matrix.shape[1]), max(6, 0.25 * arm_matrix.shape[0])))
                _heatmap(arm_matrix, cmap=DIVERGING_CMAP, center=0.0, cbar_kws={"label": "mean arm log2 ratio"})
                plt.title("CNV Arm-Burden Heatmap")
                plt.xlabel("Chromosome arms")
                plt.ylabel("Samples")
                plt.tight_layout()
                save_figure(plt.gcf(), arm_heatmap_fig)
                plt.close()

    segment_metric_csv = None
    segment_metric_fig = None
    if segments_path is not None:
        segments_df = _load_segments_table(segments_path)
        if not segments_df.empty and "mean_log2_ratio" in segments_df.columns:
            segment_sample = (
                segments_df.groupby("sample_id", as_index=False)
                .agg(
                    segment_count=("segment_id", "nunique"),
                    mean_abs_segment_log2=("mean_log2_ratio", lambda s: float(np.abs(pd.to_numeric(s, errors="coerce")).mean())),
                )
            )
            segment_sample["label"] = segment_sample["sample_id"].map(label_map).fillna("Unknown")
            segment_metric_csv = out_dir / "cfdna_cnv__segment_metrics.csv"
            segment_sample.to_csv(segment_metric_csv, index=False)
            metric = "segment_count" if "segment_count" in segment_sample.columns else "mean_abs_segment_log2"
            segment_metric_fig = out_dir / f"cfdna_cnv__{metric}_boxplot.png"
            plt.figure(figsize=(8, 5))
            _draw_grouped_box_strip(segment_sample, label_col="label", value_col=metric)
            plt.title(f"CNV Segment Metric: {metric}")
            plt.xlabel("Label")
            plt.ylabel(metric)
            plt.tight_layout()
            save_figure(plt.gcf(), segment_metric_fig)
            plt.close()

    return {
        "samples": int(matrix.shape[0]),
        "bins": int(matrix.shape[1]),
        "matrix_csv": str(matrix_csv),
        "figure": str(fig_path),
        "label_metric_summary_csv": str(cnv_summary_csv) if cnv_summary_csv else None,
        "metric_boxplot_figure": str(cnv_summary_fig) if cnv_summary_fig else None,
        "arm_burden_matrix_csv": str(arm_matrix_csv) if arm_matrix_csv else None,
        "arm_burden_heatmap_figure": str(arm_heatmap_fig) if arm_heatmap_fig else None,
        "segment_metric_csv": str(segment_metric_csv) if segment_metric_csv else None,
        "segment_metric_figure": str(segment_metric_fig) if segment_metric_fig else None,
    }


def _write_plotly_signal_matrix_views(
    *,
    heatmap_matrix: pd.DataFrame,
    projection_df: pd.DataFrame,
    out_dir: Path,
    signal_family: str,
) -> tuple[str | None, str | None]:
    try:
        import plotly.express as px
    except Exception:
        return None, None

    heatmap_html = None
    scatter_html = None
    try:
        fig = px.imshow(
            heatmap_matrix,
            aspect="auto",
            color_continuous_scale="BrBG",
            zmin=-3,
            zmax=3,
            labels={"x": "Feature", "y": "Sample", "color": "z-score"},
            title=f"{signal_family.replace('_', ' ').title()} Heatmap",
        )
        apply_plotly_style(fig)
        heatmap_html_path = out_dir / f"cfdna_{signal_family}__heatmap_interactive.html"
        fig.write_html(heatmap_html_path, include_plotlyjs="cdn", full_html=True)
        heatmap_html = str(heatmap_html_path)
    except Exception:
        heatmap_html = None

    try:
        if not projection_df.empty:
            fig = px.scatter(
                projection_df,
                x="PC1",
                y="PC2",
                color="label" if "label" in projection_df.columns else None,
                symbol="label" if "label" in projection_df.columns else None,
                color_discrete_map={label: style["color"] for label, style in group_styles(projection_df.get("label", [])).items()},
                symbol_map={label: {"o": "circle", "s": "square", "D": "diamond", "^": "triangle-up",
                                    "v": "triangle-down", "P": "cross", "X": "x", "*": "star",
                                    "<": "triangle-left", ">": "triangle-right", "h": "hexagon"}.get(style["marker"], "circle")
                            for label, style in group_styles(projection_df.get("label", [])).items()},
                hover_name="sample_id",
                title=f"{signal_family.replace('_', ' ').title()} PCA Projection",
            )
            apply_plotly_style(fig)
            scatter_html_path = out_dir / f"cfdna_{signal_family}__projection_interactive.html"
            fig.write_html(scatter_html_path, include_plotlyjs="cdn", full_html=True)
            scatter_html = str(scatter_html_path)
    except Exception:
        scatter_html = None
    return heatmap_html, scatter_html


@scientific_plot
def visualize_signal_matrix(
    *,
    matrix_table: str | Path,
    output_dir: str | Path,
    signal_family: str = "signal_matrix",
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    max_features: int = 1000,
    max_source_rows: int | None = 50000,
    max_heatmap_features: int = 80,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA supplied matrix viz output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    matrix_path = _to_data_path(matrix_table, path_kind="cfDNA supplied signal matrix", must_exist=True)
    loaded = load_signal_matrix(matrix_path, max_features=max_features, max_source_rows=max_source_rows)
    matrix = loaded.matrix.astype(float)

    labels_path = (
        _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    label_source = "not_provided"
    if labels_path is not None:
        _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)
        label_source = "labels_table"
    else:
        label_map, inferred_source = infer_label_map_from_sample_ids(matrix.index.astype(str).tolist())
        if inferred_source:
            label_source = inferred_source

    z_matrix = zscore_matrix_columns(matrix)
    if z_matrix.shape[1] > int(max_heatmap_features):
        keep = matrix.var(axis=0).sort_values(ascending=False).head(int(max_heatmap_features)).index
        z_matrix = z_matrix.loc[:, keep]
    row_labels = pd.Series(z_matrix.index, index=z_matrix.index).map(label_map).fillna("Unknown")
    order = row_labels.sort_values().index
    z_matrix = z_matrix.loc[order]
    row_labels = row_labels.loc[order]

    fig_path = out_dir / f"cfdna_{signal_family}__heatmap.png"
    plt.figure(figsize=(max(8, 0.22 * z_matrix.shape[1]), max(6, 0.25 * z_matrix.shape[0])))
    _heatmap(
        z_matrix,
        cmap=DIVERGING_CMAP,
        center=0.0,
        cbar_kws={"label": "z-score"},
        yticklabels=[f"{sid} | {label}" for sid, label in zip(z_matrix.index.astype(str), row_labels.astype(str), strict=False)],
    )
    plt.title(f"{signal_family.replace('_', ' ').title()} Heatmap")
    plt.xlabel("Features")
    plt.ylabel("Samples")
    plt.tight_layout()
    save_figure(plt.gcf(), fig_path)
    plt.close()

    matrix_csv = out_dir / f"cfdna_{signal_family}__heatmap_matrix.csv"
    out_matrix = z_matrix.copy()
    out_matrix.insert(0, "label", row_labels.values)
    out_matrix.to_csv(matrix_csv)

    projection_df = pca_projection(matrix)
    if not projection_df.empty:
        projection_df["label"] = projection_df["sample_id"].map(label_map).fillna("Unknown")
    projection_csv = out_dir / f"cfdna_{signal_family}__projection.csv"
    projection_df.to_csv(projection_csv, index=False)

    projection_fig = None
    if not projection_df.empty:
        projection_fig = out_dir / f"cfdna_{signal_family}__projection.png"
        plt.figure(figsize=(7, 6))
        styles = group_styles(projection_df["label"].astype(str))
        sns.scatterplot(data=projection_df, x="PC1", y="PC2", hue="label", style="label", s=55,
                        palette={label: style["color"] for label, style in styles.items()},
                        markers={label: style["marker"] for label, style in styles.items()},
                        edgecolor="white", linewidth=0.6)
        plt.title(f"{signal_family.replace('_', ' ').title()} PCA Projection")
        plt.tight_layout()
        save_figure(plt.gcf(), projection_fig)
        plt.close()

    top_effects_csv = None
    top_effects_fig = None
    labels = pd.Series(matrix.index.astype(str), index=matrix.index).map(label_map).fillna("Unknown")
    unique_labels = sorted(set(labels.astype(str).tolist()))
    if len(unique_labels) >= 2:
        label_frame = matrix.copy()
        label_frame.insert(0, "label", labels.astype(str).to_numpy())
        label_means = label_frame.groupby("label")[list(matrix.columns)].mean(numeric_only=True)
        if len(label_means.index) >= 2:
            if len(label_means.index) == 2:
                effect = label_means.loc[label_means.index[1]] - label_means.loc[label_means.index[0]]
            else:
                effect = label_means.max(axis=0) - label_means.min(axis=0)
            effect_df = (
                pd.DataFrame({"feature": effect.index.astype(str), "effect_size": effect.abs().to_numpy(), "signed_effect": effect.to_numpy()})
                .sort_values("effect_size", ascending=False)
                .head(min(30, len(effect)))
                .reset_index(drop=True)
            )
            if not effect_df.empty:
                top_effects_csv = out_dir / f"cfdna_{signal_family}__top_feature_effects.csv"
                effect_df.to_csv(top_effects_csv, index=False)
                top_effects_fig = out_dir / f"cfdna_{signal_family}__top_feature_effects.png"
                plt.figure(figsize=(9, max(4, 0.28 * len(effect_df))))
                sns.barplot(data=effect_df, x="signed_effect", y="feature", orient="h", color=PRIMARY)
                plt.title(f"Top {signal_family.replace('_', ' ').title()} Feature Differences")
                plt.tight_layout()
                save_figure(plt.gcf(), top_effects_fig)
                plt.close()

    heatmap_html, scatter_html = _write_plotly_signal_matrix_views(
        heatmap_matrix=z_matrix,
        projection_df=projection_df,
        out_dir=out_dir,
        signal_family=signal_family,
    )

    return {
        **matrix_summary_payload(loaded, signal_family=signal_family, source_path=matrix_path),
        "label_source": label_source,
        "label_classes": sorted({str(value) for value in row_labels.astype(str).tolist()}),
        "matrix_csv": str(matrix_csv),
        "figure": str(fig_path),
        "interactive_heatmap_html": heatmap_html,
        "projection_csv": str(projection_csv),
        "projection_figure": str(projection_fig) if projection_fig else None,
        "interactive_projection_html": scatter_html,
        "top_feature_effects_csv": str(top_effects_csv) if top_effects_csv else None,
        "top_feature_effects_figure": str(top_effects_fig) if top_effects_fig else None,
    }


def run_cfdna_plot_suite(
    *,
    output_dir: str | Path,
    cfdna_features_dir: str | Path | None = None,
    labels_table: str | Path | None = None,
    labels_sample_col: str = "sample_id",
    labels_label_col: str = "her2_status",
    projection: str = "auto",
    frag_dir: str | Path | None = None,
    meth_summary_path: str | Path | None = None,
    cnv_dir: str | Path | None = None,
    region_signal_table: str | Path | None = None,
    cnv_matrix_table: str | Path | None = None,
    methylation_matrix_table: str | Path | None = None,
    signal_matrix_table: str | Path | None = None,
    matrix_max_features: int = 1000,
    matrix_max_source_rows: int | None = 50000,
    arm_burden_dir: str | Path | None = None,
    segments_dir: str | Path | None = None,
    random_seed: int = 42,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA viz output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)

    # TODO(superhy): after data disk is mounted, validate these visualizations on full cohort
    # and tune default plotting scales for publication-quality output.
    summary: dict[str, Any] = {
        "output_dir": str(out_dir),
        "modules": {},
    }

    if cfdna_features_dir is not None:
        summary["modules"]["feature_space"] = plot_feature_space_with_hyperplane(
            cfdna_features_dir=cfdna_features_dir,
            output_dir=out_dir / "feature_space",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            projection=projection,
            random_seed=random_seed,
        )

    if frag_dir is not None:
        summary["modules"]["fragmentomics"] = visualize_fragmentomics(
            frag_dir=frag_dir,
            output_dir=out_dir / "fragmentomics",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
        )

    if meth_summary_path is not None:
        summary["modules"]["methylation_proxy"] = visualize_methylation_proxy(
            meth_summary_path=meth_summary_path,
            output_dir=out_dir / "methylation_proxy",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
        )

    if region_signal_table is not None:
        summary["modules"]["region_signal"] = visualize_region_signal_heatmap(
            region_signal_table=region_signal_table,
            output_dir=out_dir / "region_signal",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
        )

    if cnv_dir is not None:
        summary["modules"]["cnv"] = visualize_cnv_heatmap(
            cnv_dir=cnv_dir,
            output_dir=out_dir / "cnv",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            arm_burden_dir=arm_burden_dir,
            segments_dir=segments_dir,
        )

    if cnv_matrix_table is not None:
        summary["modules"]["cnv_matrix"] = visualize_signal_matrix(
            matrix_table=cnv_matrix_table,
            output_dir=out_dir / "cnv_matrix",
            signal_family="cnv_matrix",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            max_features=matrix_max_features,
            max_source_rows=matrix_max_source_rows,
        )

    if methylation_matrix_table is not None:
        summary["modules"]["methylation_matrix"] = visualize_signal_matrix(
            matrix_table=methylation_matrix_table,
            output_dir=out_dir / "methylation_matrix",
            signal_family="methylation_matrix",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            max_features=matrix_max_features,
            max_source_rows=matrix_max_source_rows,
        )

    if signal_matrix_table is not None:
        summary["modules"]["signal_matrix"] = visualize_signal_matrix(
            matrix_table=signal_matrix_table,
            output_dir=out_dir / "signal_matrix",
            signal_family="signal_matrix",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            max_features=matrix_max_features,
            max_source_rows=matrix_max_source_rows,
        )

    summary_path = out_dir / "cfdna_visualisation_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    summary["summary_json"] = str(summary_path)
    return summary


def run_cfdna_visualization_suite(
    *,
    output_dir: str | Path,
    cfdna_features_dir: str | Path | None = None,
    labels_table: str | Path | None = None,
    labels_sample_col: str = "sample_id",
    labels_label_col: str = "her2_status",
    projection: str = "auto",
    frag_dir: str | Path | None = None,
    meth_summary_path: str | Path | None = None,
    cnv_dir: str | Path | None = None,
    region_signal_table: str | Path | None = None,
    cnv_matrix_table: str | Path | None = None,
    methylation_matrix_table: str | Path | None = None,
    signal_matrix_table: str | Path | None = None,
    matrix_max_features: int = 1000,
    matrix_max_source_rows: int | None = 50000,
    arm_burden_dir: str | Path | None = None,
    segments_dir: str | Path | None = None,
    random_seed: int = 42,
) -> dict[str, Any]:
    """Alias for run_cfdna_plot_suite()."""
    return run_cfdna_plot_suite(
        output_dir=output_dir,
        cfdna_features_dir=cfdna_features_dir,
        labels_table=labels_table,
        labels_sample_col=labels_sample_col,
        labels_label_col=labels_label_col,
        projection=projection,
        frag_dir=frag_dir,
        meth_summary_path=meth_summary_path,
        cnv_dir=cnv_dir,
        region_signal_table=region_signal_table,
        cnv_matrix_table=cnv_matrix_table,
        methylation_matrix_table=methylation_matrix_table,
        signal_matrix_table=signal_matrix_table,
        matrix_max_features=matrix_max_features,
        matrix_max_source_rows=matrix_max_source_rows,
        arm_burden_dir=arm_burden_dir,
        segments_dir=segments_dir,
        random_seed=random_seed,
    )

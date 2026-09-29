from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


def _read_table(path: Path) -> pd.DataFrame:
    lowered = path.name.lower()
    if lowered.endswith(".parquet") or lowered.endswith(".pq"):
        return pd.read_parquet(path)
    if lowered.endswith(".csv") or lowered.endswith(".csv.gz"):
        return pd.read_csv(path)
    compression = "gzip" if lowered.endswith(".gz") else None
    return pd.read_csv(path, sep="\t", compression=compression)


def _pick_first_column(df: pd.DataFrame, candidates: tuple[str, ...]) -> str | None:
    mapping = {str(c).strip().lower(): str(c) for c in df.columns}
    for candidate in candidates:
        if candidate.lower() in mapping:
            return mapping[candidate.lower()]
    return None


def load_bin_annotation_table(path: str | Path) -> pd.DataFrame:
    df = _read_table(Path(path))
    chrom_col = _pick_first_column(df, ("chrom", "chromosome"))
    start_col = _pick_first_column(df, ("start", "bin_start"))
    end_col = _pick_first_column(df, ("end", "bin_end"))
    if chrom_col is None or start_col is None or end_col is None:
        raise ValueError("Bin annotation table must contain chrom/start/end columns.")
    out = pd.DataFrame(
        {
            "chrom": df[chrom_col].astype(str),
            "start": pd.to_numeric(df[start_col], errors="coerce"),
            "end": pd.to_numeric(df[end_col], errors="coerce"),
        }
    )
    for key, candidates in {
        "gc": ("gc", "gc_content", "gc_fraction"),
        "mappability": ("mappability", "map", "map_score", "mapability"),
        "arm": ("arm", "chrom_arm", "arm_label"),
        "is_blacklist": ("is_blacklist", "blacklist", "bad_bin", "exclude"),
    }.items():
        col = _pick_first_column(df, candidates)
        if col is not None:
            out[key] = df[col]
    out["start"] = out["start"].astype("Int64")
    out["end"] = out["end"].astype("Int64")
    out = out.dropna(subset=["chrom", "start", "end"]).copy()
    out["start"] = out["start"].astype(int)
    out["end"] = out["end"].astype(int)
    if "gc" in out.columns:
        out["gc"] = pd.to_numeric(out["gc"], errors="coerce")
    if "mappability" in out.columns:
        out["mappability"] = pd.to_numeric(out["mappability"], errors="coerce")
    if "is_blacklist" in out.columns:
        out["is_blacklist"] = out["is_blacklist"].fillna(False).astype(bool)
    return out.sort_values(["chrom", "start"]).reset_index(drop=True)


def load_arm_annotation_table(path: str | Path) -> pd.DataFrame:
    df = _read_table(Path(path))
    chrom_col = _pick_first_column(df, ("chrom", "chromosome"))
    start_col = _pick_first_column(df, ("start", "arm_start"))
    end_col = _pick_first_column(df, ("end", "arm_end"))
    arm_col = _pick_first_column(df, ("arm", "arm_label", "chrom_arm"))
    if chrom_col is None or start_col is None or end_col is None or arm_col is None:
        raise ValueError("Arm annotation table must contain chrom/start/end/arm columns.")
    out = pd.DataFrame(
        {
            "chrom": df[chrom_col].astype(str),
            "start": pd.to_numeric(df[start_col], errors="coerce"),
            "end": pd.to_numeric(df[end_col], errors="coerce"),
            "arm": df[arm_col].astype(str),
        }
    )
    out = out.dropna(subset=["chrom", "start", "end", "arm"]).copy()
    out["start"] = out["start"].astype(int)
    out["end"] = out["end"].astype(int)
    return out.sort_values(["chrom", "start"]).reset_index(drop=True)


def _merge_bin_annotations(
    bin_df: pd.DataFrame,
    *,
    annotation_df: pd.DataFrame | None,
    arm_df: pd.DataFrame | None,
) -> pd.DataFrame:
    out = bin_df.copy()
    if annotation_df is not None and not annotation_df.empty:
        cols = ["chrom", "start", "end"] + [c for c in ("gc", "mappability", "arm", "is_blacklist") if c in annotation_df.columns]
        out = out.merge(annotation_df[cols], on=["chrom", "start", "end"], how="left")
    if "arm" not in out.columns or out["arm"].isna().all():
        if arm_df is not None and not arm_df.empty:
            out["arm"] = _assign_arm_labels(out, arm_df)
    return out


def _assign_arm_labels(df: pd.DataFrame, arm_df: pd.DataFrame) -> pd.Series:
    lookup: dict[str, list[tuple[int, int, str]]] = {}
    for row in arm_df.itertuples(index=False):
        lookup.setdefault(str(row.chrom), []).append((int(row.start), int(row.end), str(row.arm)))
    for chrom in lookup:
        lookup[chrom] = sorted(lookup[chrom])
    labels: list[str | None] = []
    for row in df.itertuples(index=False):
        assigned = None
        for start, end, arm in lookup.get(str(row.chrom), []):
            if start <= int(row.start) < end:
                assigned = arm
                break
        labels.append(assigned)
    return pd.Series(labels, index=df.index, dtype="object")


def _segment_bins(df: pd.DataFrame, *, threshold: float) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=["segment_id", "chrom", "start", "end", "n_bins", "mean_log2_ratio", "median_log2_ratio"])
    work = df.sort_values(["chrom", "start"]).reset_index(drop=True).copy()
    seg_ids: list[int] = []
    current = 0
    prev_chrom = None
    prev_value = None
    for row in work.itertuples(index=False):
        value = float(row.smoothed_log2_ratio)
        chrom = str(row.chrom)
        if prev_chrom is None:
            current = 1
        elif chrom != prev_chrom or abs(value - float(prev_value)) >= float(threshold):
            current += 1
        seg_ids.append(current)
        prev_chrom = chrom
        prev_value = value
    work["segment_id"] = seg_ids
    grouped = work.groupby(["segment_id", "chrom"], as_index=False).agg(
        start=("start", "min"),
        end=("end", "max"),
        n_bins=("start", "size"),
        mean_log2_ratio=("smoothed_log2_ratio", "mean"),
        median_log2_ratio=("smoothed_log2_ratio", "median"),
    )
    return grouped


def correct_and_segment_lpwgs_bins(
    bin_df: pd.DataFrame,
    *,
    bin_annotation_table: str | Path | None = None,
    arm_annotation_table: str | Path | None = None,
    min_mappability: float | None = None,
    segmentation_threshold: float = 0.35,
) -> dict[str, Any]:
    annotation_df = load_bin_annotation_table(bin_annotation_table) if bin_annotation_table is not None else None
    arm_df = load_arm_annotation_table(arm_annotation_table) if arm_annotation_table is not None else None
    annotated = _merge_bin_annotations(bin_df, annotation_df=annotation_df, arm_df=arm_df)
    annotated["count"] = pd.to_numeric(annotated["count"], errors="coerce").fillna(0.0)

    keep_mask = pd.Series(True, index=annotated.index)
    if "is_blacklist" in annotated.columns:
        keep_mask &= ~annotated["is_blacklist"].fillna(False).astype(bool)
    if min_mappability is not None and "mappability" in annotated.columns:
        keep_mask &= annotated["mappability"].fillna(-np.inf) >= float(min_mappability)

    work = annotated.loc[keep_mask].copy()
    if work.empty:
        return {
            "corrected_bins": pd.DataFrame(columns=list(annotated.columns) + ["corrected_count", "log2_ratio", "smoothed_log2_ratio"]),
            "segments": pd.DataFrame(columns=["segment_id", "chrom", "start", "end", "n_bins", "mean_log2_ratio", "median_log2_ratio"]),
            "arm_burden": pd.DataFrame(columns=["arm", "n_bins", "mean_log2_ratio", "abs_mean_log2_ratio"]),
            "summary": {
                "n_bins_input": int(len(annotated)),
                "n_bins_kept": 0,
                "n_bins_filtered": int(len(annotated)),
                "correction_features": [],
                "n_segments": 0,
                "amp_burden_bins": None,
                "del_burden_bins": None,
                "aneuploidy_score_proxy": None,
            },
        }

    work["raw_log_count"] = np.log1p(work["count"].clip(lower=0.0))
    feature_cols: list[str] = []
    design_terms: list[np.ndarray] = [np.ones(len(work), dtype=float)]
    for col in ("gc", "mappability"):
        if col in work.columns and work[col].notna().sum() > 5:
            values = pd.to_numeric(work[col], errors="coerce")
            med = float(values.median())
            centered = values.fillna(med).astype(float).to_numpy()
            centered = centered - float(np.mean(centered))
            design_terms.append(centered)
            feature_cols.append(col)
    if feature_cols:
        x = np.column_stack(design_terms)
        y = work["raw_log_count"].to_numpy(dtype=float)
        beta, *_ = np.linalg.lstsq(x, y, rcond=None)
        pred = x @ beta
        corrected_log = y - (pred - float(np.median(pred)))
    else:
        corrected_log = work["raw_log_count"].to_numpy(dtype=float)

    baseline = float(np.median(corrected_log))
    work["corrected_count"] = np.expm1(corrected_log)
    work["log2_ratio"] = (corrected_log - baseline) / np.log(2)
    work["smoothed_log2_ratio"] = (
        work.sort_values(["chrom", "start"])
        .groupby("chrom")["log2_ratio"]
        .transform(lambda s: s.rolling(window=5, min_periods=1, center=True).median())
    )
    work = work.sort_values(["chrom", "start"]).reset_index(drop=True)
    segments = _segment_bins(work, threshold=float(segmentation_threshold))

    arm_burden = pd.DataFrame(columns=["arm", "n_bins", "mean_log2_ratio", "abs_mean_log2_ratio"])
    if "arm" in work.columns and work["arm"].notna().any():
        arm_burden = (
            work.dropna(subset=["arm"])
            .groupby("arm", as_index=False)
            .agg(
                n_bins=("start", "size"),
                mean_log2_ratio=("smoothed_log2_ratio", "mean"),
            )
        )
        arm_burden["abs_mean_log2_ratio"] = arm_burden["mean_log2_ratio"].abs()

    summary = {
        "n_bins_input": int(len(annotated)),
        "n_bins_kept": int(len(work)),
        "n_bins_filtered": int(len(annotated) - len(work)),
        "correction_features": feature_cols,
        "n_segments": int(len(segments)),
        "amp_burden_bins": float((work["smoothed_log2_ratio"] > 0.25).mean()),
        "del_burden_bins": float((work["smoothed_log2_ratio"] < -0.25).mean()),
        "aneuploidy_score_proxy": float(work["smoothed_log2_ratio"].abs().mean()),
    }
    if not arm_burden.empty:
        summary["amp_burden_arms"] = float((arm_burden["mean_log2_ratio"] > 0.2).mean())
        summary["del_burden_arms"] = float((arm_burden["mean_log2_ratio"] < -0.2).mean())
    return {
        "corrected_bins": work,
        "segments": segments,
        "arm_burden": arm_burden,
        "summary": summary,
    }

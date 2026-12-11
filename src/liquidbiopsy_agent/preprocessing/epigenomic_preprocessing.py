from __future__ import annotations

import gzip
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


def _open_text(path: Path):
    if path.name.lower().endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="ignore")
    return path.open("r", encoding="utf-8", errors="ignore")


def _normalise_chrom(chrom: str) -> str:
    c = str(chrom).strip()
    if not c:
        return c
    if c.lower().startswith("chr"):
        return "chr" + c[3:]
    return f"chr{c}"


def _iter_interval_chunks(path: Path):
    with _open_text(path) as f:
        reader = pd.read_csv(f, sep="\t", header=None, comment="#", chunksize=200_000, dtype={0: str})
        for chunk in reader:
            if len(chunk.columns) < 3:
                continue
            selected = chunk.iloc[:, :3].copy()
            selected.columns = ["chrom", "start", "end"]
            selected["chrom"] = selected["chrom"].astype(str).map(_normalise_chrom)
            selected["start"] = pd.to_numeric(selected["start"], errors="coerce")
            selected["end"] = pd.to_numeric(selected["end"], errors="coerce")
            selected = selected.dropna(subset=["chrom", "start", "end"])
            if selected.empty:
                continue
            selected["start"] = selected["start"].astype(np.int64)
            selected["end"] = selected["end"].astype(np.int64)
            selected = selected[selected["end"] > selected["start"]]
            if not selected.empty:
                yield selected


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


def load_region_bed(path: str | Path, *, default_prefix: str = "region") -> pd.DataFrame:
    src = Path(path)
    rows: list[dict[str, Any]] = []
    with _open_text(src) as f:
        for idx, line in enumerate(f, start=1):
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("track") or s.startswith("browser"):
                continue
            parts = s.split("\t")
            if len(parts) < 3:
                continue
            try:
                start = int(float(parts[1]))
                end = int(float(parts[2]))
            except ValueError:
                continue
            if end <= start:
                continue
            region_id = parts[3].strip() if len(parts) >= 4 and parts[3].strip() else f"{default_prefix}_{idx:06d}"
            rows.append(
                {
                    "region_id": region_id,
                    "chrom": _normalise_chrom(parts[0]),
                    "start": start,
                    "end": end,
                }
            )
    if not rows:
        return pd.DataFrame(columns=["region_id", "chrom", "start", "end"])
    return pd.DataFrame(rows)


def load_scale_factors(path: str | Path) -> dict[str, float]:
    df = _read_table(Path(path))
    sample_col = _pick_first_column(df, ("sample_id", "sample", "tumor_sample_barcode", "case_id"))
    factor_col = _pick_first_column(df, ("scale_factor", "spikein_scale", "normalization_factor", "norm_factor", "factor"))
    if sample_col is None or factor_col is None:
        raise ValueError(
            "Scale table must contain sample and factor columns, e.g. sample_id + scale_factor."
        )
    out: dict[str, float] = {}
    for row in df[[sample_col, factor_col]].itertuples(index=False):
        sample_id = str(row[0]).strip()
        if not sample_id:
            continue
        try:
            out[sample_id] = float(row[1])
        except Exception:
            continue
    return out


def _build_region_lookup(df: pd.DataFrame) -> dict[str, list[tuple[int, int, str]]]:
    lookup: dict[str, list[tuple[int, int, str]]] = {}
    if df.empty:
        return lookup
    for row in df.itertuples(index=False):
        lookup.setdefault(str(row.chrom), []).append((int(row.start), int(row.end), str(row.region_id)))
    for chrom, spans in lookup.items():
        lookup[chrom] = sorted(spans)
    return lookup


def _region_hits_for_interval(
    chrom: str,
    start: int,
    end: int,
    lookup: dict[str, list[tuple[int, int, str]]],
    *,
    count_mode: str,
) -> list[str]:
    spans = lookup.get(chrom, [])
    if not spans:
        return []
    hits: list[str] = []
    if count_mode == "midpoint":
        pos = (start + end) // 2
        for rs, re, region_id in spans:
            if rs > pos:
                break
            if rs <= pos < re:
                hits.append(region_id)
        return hits
    for rs, re, region_id in spans:
        if rs >= end:
            break
        if re > start and rs < end:
            hits.append(region_id)
    return hits


def summarise_region_signal_from_interval_file(
    *,
    interval_path: str | Path,
    region_set_bed: str | Path,
    background_regions_bed: str | Path | None = None,
    count_mode: str = "midpoint",
    scale_factor: float | None = None,
    cancel_event: Any | None = None,
) -> dict[str, Any]:
    def _raise_if_cancelled() -> None:
        if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
            raise RuntimeError("Task cancelled by user while summarising region signal.")

    interval_src = Path(interval_path)
    _raise_if_cancelled()
    target_df = load_region_bed(region_set_bed, default_prefix="target")
    if target_df.empty:
        raise ValueError(f"Region-set BED contains no usable regions: {region_set_bed}")
    target_lookup = _build_region_lookup(target_df)
    background_df = (
        load_region_bed(background_regions_bed, default_prefix="background")
        if background_regions_bed is not None
        else pd.DataFrame(columns=["region_id", "chrom", "start", "end"])
    )
    background_lookup = _build_region_lookup(background_df)

    target_counts = {region_id: 0 for region_id in target_df["region_id"].astype(str)}
    background_counts = {region_id: 0 for region_id in background_df["region_id"].astype(str)}
    total_intervals = 0

    for chunk in _iter_interval_chunks(interval_src):
        _raise_if_cancelled()
        total_intervals += int(len(chunk))
        for row in chunk.itertuples(index=False):
            _raise_if_cancelled()
            for region_id in _region_hits_for_interval(
                row.chrom,
                int(row.start),
                int(row.end),
                target_lookup,
                count_mode=count_mode,
            ):
                target_counts[region_id] += 1
            if background_lookup:
                for region_id in _region_hits_for_interval(
                    row.chrom,
                    int(row.start),
                    int(row.end),
                    background_lookup,
                    count_mode=count_mode,
                ):
                    background_counts[region_id] += 1

    total_intervals = max(total_intervals, 1)
    out = target_df.copy()
    out["count"] = out["region_id"].map(target_counts).fillna(0).astype(int)
    out["rpm"] = out["count"].astype(float) * 1_000_000.0 / float(total_intervals)

    if scale_factor is not None:
        out["scale_factor"] = float(scale_factor)
        out["scaled_count"] = out["count"].astype(float) * float(scale_factor)
        out["scaled_rpm"] = out["rpm"].astype(float) * float(scale_factor)

    background_reference = None
    if background_lookup:
        background_signal = background_df.copy()
        background_signal["background_count"] = background_signal["region_id"].map(background_counts).fillna(0).astype(int)
        if set(background_signal["region_id"]).intersection(set(out["region_id"])):
            out = out.merge(
                background_signal[["region_id", "background_count"]],
                on="region_id",
                how="left",
            )
        else:
            background_reference = float(background_signal["background_count"].mean()) if not background_signal.empty else 0.0
            out["background_count"] = background_reference
        out["background_count"] = out["background_count"].fillna(0.0)
        out["signal_over_background"] = (out["count"].astype(float) + 0.5) / (out["background_count"].astype(float) + 0.5)
        out["signal_minus_background"] = out["count"].astype(float) - out["background_count"].astype(float)

    summary = {
        "total_intervals": int(total_intervals),
        "n_regions": int(len(out)),
        "total_region_counts": int(out["count"].sum()),
        "median_region_count": float(out["count"].median()) if not out.empty else 0.0,
        "max_region_count": int(out["count"].max()) if not out.empty else 0,
        "scale_factor": None if scale_factor is None else float(scale_factor),
        "background_reference_count": background_reference,
    }
    return {"region_table": out, "summary": summary}

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from liquidbiopsy_agent.utils.storage import resolve_data_path


BED_EXTENSIONS = (".bed", ".bed.gz", ".tsv", ".tsv.gz")


def _first_data_line(path: Path) -> str:
    opener = gzip.open if "".join(path.suffixes).lower().endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as handle:  # type: ignore[arg-type]
        for line in handle:
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                return stripped
    return ""


def _looks_like_header(line: str) -> bool:
    parts = line.split("\t") if "\t" in line else line.split(",")
    if len(parts) < 3:
        return False
    return any(part.strip().lower() in {"chrom", "chr", "start", "end", "count", "sample_id", "sample"} for part in parts[:6])


def _read_table(path: Path) -> pd.DataFrame:
    suffixes = "".join(path.suffixes).lower()
    if suffixes.endswith(".parquet"):
        return pd.read_parquet(path)
    if suffixes.endswith(".csv"):
        return pd.read_csv(path)
    if suffixes.endswith(".csv.gz"):
        return pd.read_csv(path, compression="gzip")
    compression = "gzip" if suffixes.endswith(".gz") else None
    header = 0 if _looks_like_header(_first_data_line(path)) else None
    return pd.read_csv(path, sep="\t", comment="#", header=header, compression=compression)


def _normalise_interval_table(df: pd.DataFrame, *, source: Path) -> pd.DataFrame:
    work = df.copy()
    if {"chrom", "start", "end"}.issubset(work.columns):
        out = work.loc[:, ["chrom", "start", "end"]].copy()
    else:
        if work.shape[1] < 3:
            raise ValueError(f"Interval input needs at least 3 columns: {source}")
        out = work.iloc[:, :3].copy()
        out.columns = ["chrom", "start", "end"]
    out["chrom"] = out["chrom"].astype(str)
    out["start"] = pd.to_numeric(out["start"], errors="coerce")
    out["end"] = pd.to_numeric(out["end"], errors="coerce")
    out = out.dropna(subset=["chrom", "start", "end"])
    out["start"] = out["start"].astype(np.int64)
    out["end"] = out["end"].astype(np.int64)
    out = out[out["end"] > out["start"]]
    return out.reset_index(drop=True)


def _normalise_bin_table(df: pd.DataFrame, *, source: Path, sample_id: str | None) -> pd.DataFrame:
    work = df.copy()
    lower_map = {str(col).lower(): col for col in work.columns}
    chrom_col = lower_map.get("chrom") or lower_map.get("chr")
    start_col = lower_map.get("start")
    end_col = lower_map.get("end")
    count_col = lower_map.get("count") or lower_map.get("reads") or lower_map.get("depth")
    sample_col = lower_map.get("sample_id") or lower_map.get("sample") or lower_map.get("sampleid")
    if chrom_col is None or start_col is None or end_col is None or count_col is None:
        raise ValueError(f"Pre-binned CNV input needs chrom/start/end/count columns: {source}")
    out = work.loc[:, [chrom_col, start_col, end_col, count_col]].copy()
    out.columns = ["chrom", "start", "end", "count"]
    out["sample_id"] = work[sample_col].astype(str).to_numpy() if sample_col is not None else (sample_id or source.stem)
    out["chrom"] = out["chrom"].astype(str)
    for col in ("start", "end", "count"):
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.dropna(subset=["chrom", "start", "end", "count"])
    out["start"] = out["start"].astype(np.int64)
    out["end"] = out["end"].astype(np.int64)
    out["count"] = out["count"].astype(float)
    out = out[out["end"] > out["start"]]
    return out.loc[:, ["sample_id", "chrom", "start", "end", "count"]].reset_index(drop=True)


def _strip_known_extensions(path: Path) -> str:
    name = path.name
    for suffix in (".bed.gz", ".tsv.gz", ".csv.gz", ".parquet", ".bed", ".tsv", ".csv"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return path.stem


def _discover_input_files(input_path: Path) -> list[Path]:
    if input_path.is_file():
        return [input_path]
    patterns = ("*.bed", "*.bed.gz", "*.tsv", "*.tsv.gz", "*.csv", "*.csv.gz", "*.parquet")
    files: list[Path] = []
    for pattern in patterns:
        files.extend(sorted(input_path.glob(pattern)))
    return sorted(set(files))


def _load_exclude_regions(path: Path | None) -> dict[str, list[tuple[int, int]]]:
    if path is None:
        return {}
    df = _normalise_interval_table(_read_table(path), source=path)
    regions: dict[str, list[tuple[int, int]]] = {}
    for chrom, part in df.groupby("chrom"):
        intervals = sorted((int(row.start), int(row.end)) for row in part.itertuples(index=False))
        regions[str(chrom)] = intervals
    return regions


def _filter_excluded(intervals: pd.DataFrame, exclude_regions: dict[str, list[tuple[int, int]]]) -> pd.DataFrame:
    if intervals.empty or not exclude_regions:
        return intervals
    keep = np.ones(intervals.shape[0], dtype=bool)
    starts = intervals["start"].to_numpy(dtype=np.int64)
    ends = intervals["end"].to_numpy(dtype=np.int64)
    chroms = intervals["chrom"].astype(str).to_numpy()
    for idx, chrom in enumerate(chroms):
        for ex_start, ex_end in exclude_regions.get(chrom, ()):
            if starts[idx] < ex_end and ends[idx] > ex_start:
                keep[idx] = False
                break
    return intervals.loc[keep].reset_index(drop=True)


def _bin_intervals(intervals: pd.DataFrame, *, sample_id: str, bin_size: int) -> pd.DataFrame:
    if intervals.empty:
        return pd.DataFrame(columns=["sample_id", "chrom", "start", "end", "count"])
    mids = ((intervals["start"].to_numpy(dtype=np.int64) + intervals["end"].to_numpy(dtype=np.int64)) // 2).astype(np.int64)
    bins = mids // int(bin_size)
    work = pd.DataFrame({"chrom": intervals["chrom"].astype(str), "bin": bins})
    grouped = work.groupby(["chrom", "bin"], as_index=False).size().rename(columns={"size": "count"})
    grouped["sample_id"] = sample_id
    grouped["start"] = grouped["bin"].astype(np.int64) * int(bin_size)
    grouped["end"] = grouped["start"] + int(bin_size)
    return grouped.loc[:, ["sample_id", "chrom", "start", "end", "count"]].sort_values(["chrom", "start"]).reset_index(drop=True)


def _load_counts(input_path: Path, *, input_format: str, sample_id: str | None, bin_size: int, exclude_regions: dict[str, list[tuple[int, int]]]) -> pd.DataFrame:
    files = _discover_input_files(input_path)
    if not files:
        raise ValueError(f"No supported interval/bin-count files found in: {input_path}")

    records: list[pd.DataFrame] = []
    for file_path in files:
        fmt = input_format.lower()
        table = _read_table(file_path)
        current_sample = sample_id if input_path.is_file() and sample_id else _strip_known_extensions(file_path)
        if fmt == "auto":
            named_cols = {str(col).lower() for col in table.columns}
            fmt = "bins" if {"chrom", "start", "end", "count"}.issubset(named_cols) else "bed"
        if fmt in {"bins", "bin_counts", "count_table"}:
            records.append(_normalise_bin_table(table, source=file_path, sample_id=current_sample))
            continue
        if fmt not in {"bed", "intervals", "fragments"}:
            raise ValueError(f"Unsupported input_format={input_format!r}; use auto, bed, intervals, fragments, or bins.")
        intervals = _normalise_interval_table(table, source=file_path)
        intervals = _filter_excluded(intervals, exclude_regions)
        records.append(_bin_intervals(intervals, sample_id=current_sample, bin_size=bin_size))
    if not records:
        return pd.DataFrame(columns=["sample_id", "chrom", "start", "end", "count"])
    counts = pd.concat(records, ignore_index=True)
    counts["sample_id"] = counts["sample_id"].astype(str)
    return counts.groupby(["sample_id", "chrom", "start", "end"], as_index=False)["count"].sum()


def _complete_bin_grid(counts: pd.DataFrame) -> pd.DataFrame:
    if counts.empty:
        return counts
    samples = sorted(counts["sample_id"].astype(str).unique())
    bins = counts.loc[:, ["chrom", "start", "end"]].drop_duplicates().sort_values(["chrom", "start"]).reset_index(drop=True)
    grid = bins.merge(pd.DataFrame({"sample_id": samples}), how="cross")
    merged = grid.merge(counts, on=["sample_id", "chrom", "start", "end"], how="left")
    merged["count"] = merged["count"].fillna(0.0).astype(float)
    return merged.loc[:, ["sample_id", "chrom", "start", "end", "count"]].sort_values(["sample_id", "chrom", "start"]).reset_index(drop=True)


def _segment_sample(sample_df: pd.DataFrame, *, amp_z: float, del_z: float) -> pd.DataFrame:
    work = sample_df.sort_values(["chrom", "start"]).copy()
    call = np.where(work["robust_z"] >= amp_z, "gain", np.where(work["robust_z"] <= del_z, "loss", "neutral"))
    work["call"] = call
    segment_ids: list[int] = []
    current = -1
    previous_key: tuple[str, str] | None = None
    for row in work.itertuples(index=False):
        key = (str(row.chrom), str(getattr(row, "call")))
        if key != previous_key:
            current += 1
            previous_key = key
        segment_ids.append(current)
    work["segment_id"] = segment_ids
    seg_mean = work.groupby("segment_id")["log2_ratio"].transform("mean")
    work["segment_mean_log2"] = seg_mean.astype(float)
    return work


def _normalise_counts(counts: pd.DataFrame, *, amp_z: float, del_z: float) -> pd.DataFrame:
    if counts.empty:
        return counts
    work = _complete_bin_grid(counts)
    work["sample_total"] = work.groupby("sample_id")["count"].transform("sum").replace(0, np.nan)
    work["depth_norm"] = work["count"] / work["sample_total"] * 1_000_000.0
    cohort = work.groupby(["chrom", "start", "end"])["depth_norm"].median().rename("cohort_expected").reset_index()
    work = work.merge(cohort, on=["chrom", "start", "end"], how="left")
    work["cohort_expected"] = work["cohort_expected"].replace(0, np.nan)
    single_sample = work["sample_id"].nunique() == 1
    if single_sample:
        expected = work.groupby("sample_id")["depth_norm"].transform("median").replace(0, np.nan)
        work["cohort_expected"] = expected
    ratio = (work["depth_norm"] + 1.0) / (work["cohort_expected"] + 1.0)
    work["log2_ratio"] = np.log2(ratio.astype(float))
    median_by_sample = work.groupby("sample_id")["log2_ratio"].transform("median")
    mad_by_sample = work.groupby("sample_id")["log2_ratio"].transform(lambda s: float(np.median(np.abs(s - np.median(s))))).replace(0, np.nan)
    work["robust_z"] = (work["log2_ratio"] - median_by_sample) / (1.4826 * mad_by_sample.fillna(work["log2_ratio"].std(ddof=0) or 1.0))
    work["robust_z"] = work["robust_z"].replace([np.inf, -np.inf], np.nan).fillna(0.0)
    segmented = [_segment_sample(part, amp_z=amp_z, del_z=del_z) for _, part in work.groupby("sample_id", sort=True)]
    return pd.concat(segmented, ignore_index=True).sort_values(["sample_id", "chrom", "start"]).reset_index(drop=True)


def _sample_summary(signal: pd.DataFrame) -> pd.DataFrame:
    if signal.empty:
        return pd.DataFrame()
    rows: list[dict[str, Any]] = []
    for sample_id, part in signal.groupby("sample_id", sort=True):
        total_bins = max(int(part.shape[0]), 1)
        rows.append(
            {
                "sample_id": str(sample_id),
                "bins": total_bins,
                "total_counts": float(part["count"].sum()),
                "median_log2_ratio": float(part["log2_ratio"].median()),
                "mad_log2_ratio": float(np.median(np.abs(part["log2_ratio"] - part["log2_ratio"].median()))),
                "gain_bin_fraction": float((part["call"] == "gain").sum() / total_bins),
                "loss_bin_fraction": float((part["call"] == "loss").sum() / total_bins),
                "non_neutral_bin_fraction": float((part["call"] != "neutral").sum() / total_bins),
                "segment_count": int(part["segment_id"].nunique()),
            }
        )
    return pd.DataFrame(rows)


def run_copywriter_like_cnv_proxy(
    *,
    input_path: str | Path,
    output_dir: str | Path,
    input_format: str = "auto",
    sample_id: str | None = None,
    exclude_regions: str | Path | None = None,
    bin_size: int = 1_000_000,
    amp_z: float = 3.0,
    del_z: float = -3.0,
) -> dict[str, Any]:
    """Run a lightweight off-target/bin-count CNV proxy for legacy CopywriteR-like use cases.

    This is a conservative compatibility proxy, not a full CopywriteR port. It
    provides deterministic bin counting, optional target/peak exclusion,
    within-sample/cohort normalisation, simple robust outlier calls, and
    contiguous segment summaries that are safe to run in the main Python kernel.
    """

    input_root = resolve_data_path(input_path, path_kind="CopywriteR-like CNV input", must_exist=True)
    out_dir = resolve_data_path(output_dir, path_kind="CopywriteR-like CNV proxy output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    exclude_path = resolve_data_path(exclude_regions, path_kind="target/peak exclusion BED", must_exist=True) if exclude_regions else None

    exclude_map = _load_exclude_regions(exclude_path)
    counts = _load_counts(
        input_root,
        input_format=input_format,
        sample_id=sample_id,
        bin_size=int(bin_size),
        exclude_regions=exclude_map,
    )
    if counts.empty:
        raise ValueError("No usable intervals or bin counts remained after loading/exclusion.")

    signal = _normalise_counts(counts, amp_z=float(amp_z), del_z=float(del_z))
    summary_df = _sample_summary(signal)

    counts_csv = out_dir / "copywriter_like__bin_counts.csv"
    signal_csv = out_dir / "copywriter_like__bin_signal.csv"
    sample_csv = out_dir / "copywriter_like__sample_summary.csv"
    summary_json = out_dir / "copywriter_like__analysis_summary.json"
    summary_txt = out_dir / "copywriter_like__analysis_summary.txt"
    notes_md = out_dir / "copywriter_like__README.md"

    counts.to_csv(counts_csv, index=False)
    signal.to_csv(signal_csv, index=False)
    summary_df.to_csv(sample_csv, index=False)

    payload = {
        "method": "copywriter_like_cnv_proxy",
        "scope": "lightweight internal compatibility proxy for off-target/bin-count CNV screening",
        "not_equivalent_to": "Full CopywriteR R/Bioconductor workflow",
        "input_path": str(input_root),
        "input_format": input_format,
        "exclude_regions": str(exclude_path) if exclude_path else None,
        "bin_size": int(bin_size),
        "samples": int(summary_df.shape[0]),
        "bins": int(signal.loc[:, ["chrom", "start", "end"]].drop_duplicates().shape[0]),
        "bin_counts_csv": str(counts_csv),
        "bin_signal_csv": str(signal_csv),
        "sample_summary_csv": str(sample_csv),
    }
    summary_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    summary_txt.write_text(
        "\n".join(
            [
                "CopywriteR-like CNV proxy completed.",
                f"Samples: {payload['samples']}",
                f"Bins: {payload['bins']}",
                f"Bin signal: {signal_csv}",
                "Interpret as a first-pass CNV screening proxy, not as full CopywriteR output.",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    notes_md.write_text(
        "\n".join(
            [
                "# CopywriteR-like CNV Proxy",
                "",
                "This output was generated by Liquid Agent's internal compatibility proxy for legacy CopywriteR-like off-target CNV screening.",
                "",
                "It intentionally does not claim full equivalence to the original CopywriteR R/Bioconductor workflow. Use it for first-pass bin-count normalisation, robust gain/loss screening, and agent planning when the archived dependency stack is not suitable for ordinary users.",
                "",
                "For publication-grade CopywriteR analyses, validate against the original workflow or use a maintained modern CNV method such as CNVkit, PureCN, FACETS, or an assay-specific LPWGS route.",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    payload["summary_json"] = str(summary_json)
    payload["summary_txt"] = str(summary_txt)
    payload["notes_md"] = str(notes_md)
    return payload

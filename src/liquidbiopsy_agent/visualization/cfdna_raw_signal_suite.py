from __future__ import annotations

import gzip
import json
import math
import re
import warnings
from datetime import date
from pathlib import Path
from typing import Any, Iterable

import matplotlib

matplotlib.use("Agg", force=True)
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from liquidbiopsy_agent.preprocessing.signal_inputs import _load_coverage_rows
from liquidbiopsy_agent.visualization.figure_style import (
    DIVERGING_CMAP, MISSING_COLOR, PRIMARY, SECONDARY, SEQUENTIAL_CMAP,
    apply_plotly_style, group_styles, scientific_plot, wrap_label,
)
from liquidbiopsy_agent.visualization.figure_export import save_figure

from liquidbiopsy_agent.utils.storage import resolve_data_path


_ALLOWED_TRACK_SUFFIXES = (
    ".bigwig",
    ".bw",
    ".bedgraph",
    ".bedgraph.gz",
    ".wig",
    ".wig.gz",
    ".bam",
    ".cram",
    ".bigbed",
    ".bb",
    ".vcf.gz",
    ".bcf",
)

_TRACK_TYPE_MAP = {
    ".bigwig": "bigWig",
    ".bw": "bigWig",
    ".bedgraph": "bedGraph",
    ".bedgraph.gz": "bedGraph",
    ".wig": "wig",
    ".wig.gz": "wig",
    ".bam": "bam",
    ".cram": "cram",
    ".bigbed": "bigBed",
    ".bb": "bigBed",
    ".vcf.gz": "vcfTabix",
    ".bcf": "vcfTabix",
}

_BIGBED_SUFFIXES = (".bigbed", ".bb")


def _heatmap(*args, **kwargs):
    kwargs["cmap"] = plt.get_cmap(kwargs.get("cmap", SEQUENTIAL_CMAP)).with_extremes(bad=MISSING_COLOR)
    ax = sns.heatmap(*args, **kwargs)
    ax.set_facecolor(MISSING_COLOR)
    ax.set_xticklabels([wrap_label(label.get_text(), width=22) for label in ax.get_xticklabels()])
    ax.set_yticklabels([wrap_label(label.get_text(), width=40) for label in ax.get_yticklabels()])
    values = np.asarray(args[0] if args else kwargs["data"], dtype=float)
    if not np.isfinite(values).all():
        ax.text(1, 1.01, "Grey: missing measurements", transform=ax.transAxes,
                ha="right", va="bottom", fontsize=9.5, color="#4B5963")
    return ax


def _group_hatch(style):
    return {"o": "", "s": "//", "^": "\\\\", "D": "..", "v": "xx",
            "P": "++", "X": "oo", "<": "--", ">": "||", "h": "**"}[style["marker"]]


def _label_lineplot(data: pd.DataFrame, *, x: str, y: str, ax=None, linewidth: float = 1.8):
    """Use the same redundant group encoding in every cfDNA profile panel."""
    if data.empty:
        return ax if ax is not None else plt.gca()
    styles = group_styles(data["label"].astype(str))
    dash_patterns = {"-": "", "--": (4, 2), ":": (1, 2), "-.": (4, 2, 1, 2)}
    return sns.lineplot(
        data=data, x=x, y=y, hue="label", style="label", ax=ax, linewidth=linewidth,
        palette={label: style["color"] for label, style in styles.items()},
        markers={label: style["marker"] for label, style in styles.items()},
        dashes={label: dash_patterns.get(style["linestyle"], "") for label, style in styles.items()},
        markersize=4, markevery=max(1, int(data.groupby("label").size().max()) // 12),
    )


def _to_data_path(path_value: str | Path, *, path_kind: str, must_exist: bool) -> Path:
    return resolve_data_path(path_value, path_kind=path_kind, must_exist=must_exist)


def _is_bigbed_path(path: Path) -> bool:
    return path.name.lower().endswith(_BIGBED_SUFFIXES)


def _summarize_bigbed_track_files(
    track_files: list[Path],
    *,
    max_width_samples_per_chrom: int = 2_000,
) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Read bigBed interval counts when pyBigWig is available.

    This scans every chromosome instead of stopping at the first N intervals.
    The raw interval rows are still not materialized globally; each chromosome
    is read, summarized, and discarded. Median widths are estimated from a
    deterministic per-chromosome sample so large files remain bounded in memory.
    """

    bigbed_files = [path for path in track_files if _is_bigbed_path(path)]
    if not bigbed_files:
        return pd.DataFrame(), pd.DataFrame(), []
    try:
        import pyBigWig  # type: ignore[import-not-found]
    except Exception as exc:
        return pd.DataFrame(), pd.DataFrame(), [f"pyBigWig unavailable; skipped bigBed interval statistics: {exc}"]

    track_rows: list[dict[str, Any]] = []
    chrom_rows: list[dict[str, Any]] = []
    warnings_out: list[str] = []
    for path in bigbed_files:
        width_samples: list[int] = []
        score_sum = 0.0
        score_count = 0
        width_sum = 0
        intervals_counted = 0
        total_interval_bp = 0
        try:
            handle = pyBigWig.open(str(path))
        except Exception as exc:
            warnings_out.append(f"Could not open {path.name} as bigBed: {exc}")
            continue
        try:
            if not handle.isBigBed():
                warnings_out.append(f"{path.name} is not a bigBed file according to pyBigWig.")
                continue
            chroms = handle.chroms() or {}
            for chrom, chrom_size in sorted(chroms.items(), key=lambda item: _chrom_sort_key(item[0])):
                try:
                    entries = handle.entries(chrom, 0, int(chrom_size)) or []
                except Exception as exc:
                    warnings_out.append(f"Could not read {path.name}:{chrom}: {exc}")
                    continue
                if not entries:
                    continue
                widths = np.fromiter(
                    (max(0, int(end) - int(start)) for start, end, _ in entries),
                    dtype=np.int64,
                    count=len(entries),
                )
                scores: list[float] = []
                for _, _, rest in entries:
                    fields = str(rest or "").split("\t")
                    if len(fields) >= 2:
                        try:
                            scores.append(float(fields[1]))
                        except Exception:
                            pass
                n_intervals = len(widths)
                chrom_bp = int(sum(widths))
                intervals_counted += n_intervals
                total_interval_bp += chrom_bp
                width_sum += chrom_bp
                if n_intervals:
                    take = min(int(max_width_samples_per_chrom), n_intervals)
                    sample_idx = np.linspace(0, n_intervals - 1, num=take, dtype=int)
                    width_samples.extend(widths[sample_idx].astype(int).tolist())
                if scores:
                    score_sum += float(np.sum(scores))
                    score_count += len(scores)
                chrom_rows.append(
                    {
                        "file_name": path.name,
                        "chromosome": chrom,
                        "chrom_size": int(chrom_size),
                        "n_intervals": int(n_intervals),
                        "total_interval_bp": chrom_bp,
                        "mean_interval_bp": float(np.mean(widths)) if n_intervals else 0.0,
                        "mean_score": float(np.mean(scores)) if scores else None,
                    }
                )
        finally:
            try:
                handle.close()
            except Exception:
                pass
        file_size_mb = path.stat().st_size / (1024 * 1024) if path.exists() else 0.0
        track_rows.append(
            {
                "file_name": path.name,
                "local_path": str(path),
                "file_size_mb": round(float(file_size_mb), 3),
                "track_type": "bigBed",
                "n_chromosomes_with_intervals": len({row["chromosome"] for row in chrom_rows if row["file_name"] == path.name}),
                "n_intervals_counted": int(intervals_counted),
                "total_interval_bp": int(total_interval_bp),
                "mean_interval_bp": float(width_sum / intervals_counted) if intervals_counted else 0.0,
                "median_interval_bp": float(np.median(width_samples)) if width_samples else 0.0,
                "median_interval_bp_method": "deterministic_per_chromosome_sample" if width_samples else "not_available",
                "mean_score": float(score_sum / score_count) if score_count else None,
                "truncated": False,
            }
        )
    return pd.DataFrame(track_rows), pd.DataFrame(chrom_rows), warnings_out


@scientific_plot
def _write_bigbed_interval_overview_plot(chrom_summary: pd.DataFrame, *, output_dir: Path) -> str | None:
    if chrom_summary.empty or not {"file_name", "chromosome", "n_intervals"}.issubset(chrom_summary.columns):
        return None
    pivot = chrom_summary.pivot_table(
        index="file_name",
        columns="chromosome",
        values="n_intervals",
        aggfunc="sum",
        fill_value=0,
    )
    if pivot.empty:
        return None
    ordered_chroms = sorted(pivot.columns.tolist(), key=_chrom_sort_key)
    if not ordered_chroms:
        return None
    plot_df = pivot.loc[:, ordered_chroms[:32]]
    height = max(3.4, 0.58 * len(plot_df.index) + 2.0)
    fig, ax = plt.subplots(figsize=(12, height))
    styles = group_styles(plot_df.columns.astype(str))
    plot_df.plot(kind="barh", stacked=True, ax=ax,
                 color=[styles[str(label)]["color"] for label in plot_df.columns],
                 edgecolor="white", linewidth=0.4)
    for label, container in zip(plot_df.columns, ax.containers):
        for patch in container:
            patch.set_hatch(_group_hatch(styles[str(label)]))
    ax.set_xlabel("interval count")
    ax.set_ylabel("track")
    ax.set_title("Whole-dataset bigBed interval distribution by chromosome")
    ax.legend(title="chromosome", bbox_to_anchor=(1.02, 1), loc="upper left", fontsize=9.5)
    fig.tight_layout()
    fig_path = output_dir / "cfdna_raw_browser_tracks__bigbed_chromosome_counts.png"
    save_figure(fig, fig_path, dpi=180)
    plt.close(fig)
    return str(fig_path)


@scientific_plot
def _write_bigbed_track_overview_plot(track_summary: pd.DataFrame, *, output_dir: Path) -> str | None:
    if track_summary.empty or not {"file_name", "n_intervals_counted", "total_interval_bp"}.issubset(track_summary.columns):
        return None
    plot_df = track_summary.sort_values("n_intervals_counted", ascending=True).copy()
    height = max(3.4, 0.55 * len(plot_df.index) + 2.0)
    fig, axes = plt.subplots(1, 2, figsize=(12, height), sharey=True)
    axes[0].barh(plot_df["file_name"], plot_df["n_intervals_counted"], color=PRIMARY, alpha=0.9)
    axes[0].set_xlabel("interval count")
    axes[0].set_title("Intervals per track")
    axes[1].barh(plot_df["file_name"], plot_df["total_interval_bp"], color=SECONDARY, alpha=0.9, hatch="//")
    axes[1].set_xlabel("covered interval bp")
    axes[1].set_title("Covered bases per track")
    for ax in axes:
        ax.grid(axis="x", alpha=0.22)
        ax.set_ylabel("")
    fig.suptitle("Whole-dataset browser-track distribution", y=1.02, fontsize=16, fontweight="bold")
    fig.tight_layout()
    fig_path = output_dir / "cfdna_raw_browser_tracks__bigbed_track_distribution.png"
    save_figure(fig, fig_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return str(fig_path)


@scientific_plot
def _write_bigbed_density_profile(
    track_files: list[Path],
    chrom_summary: pd.DataFrame,
    *,
    output_dir: Path,
    bins: int = 240,
) -> tuple[str | None, str | None, str | None]:
    if chrom_summary.empty or not {"file_name", "chromosome", "n_intervals"}.issubset(chrom_summary.columns):
        return None, None, None
    bigbed_files = [path for path in track_files if _is_bigbed_path(path)]
    if not bigbed_files:
        return None, None, None
    try:
        import pyBigWig  # type: ignore[import-not-found]
    except Exception:
        return None, None, None

    chrom_totals = chrom_summary.groupby("chromosome", as_index=False)["n_intervals"].sum()
    if chrom_totals.empty:
        return None, None, None
    standard = [chrom for chrom in chrom_totals["chromosome"].astype(str).tolist() if _chrom_sort_key(chrom)[0] <= 2]
    candidate_df = chrom_totals[chrom_totals["chromosome"].isin(standard)] if standard else chrom_totals
    representative_chrom = str(candidate_df.sort_values("n_intervals", ascending=False).iloc[0]["chromosome"])
    rows: list[dict[str, Any]] = []
    for path in bigbed_files:
        try:
            handle = pyBigWig.open(str(path))
        except Exception:
            continue
        try:
            chrom_size = int((handle.chroms() or {}).get(representative_chrom) or 0)
            if chrom_size <= 0:
                continue
            entries = handle.entries(representative_chrom, 0, chrom_size) or []
            counts = np.zeros((bins,), dtype=np.int64)
            covered_bp = np.zeros((bins,), dtype=np.float64)
            for start, end, _ in entries:
                start_i = max(0, int(start))
                end_i = min(chrom_size, int(end))
                if end_i <= start_i:
                    continue
                mid = (start_i + end_i) / 2.0
                bin_index = min(bins - 1, max(0, int((mid / chrom_size) * bins)))
                counts[bin_index] += 1
                covered_bp[bin_index] += end_i - start_i
            bin_edges = np.linspace(0, chrom_size, num=bins + 1)
            bin_width_mb = max(float(chrom_size) / bins / 1_000_000.0, 1e-9)
            for idx in range(bins):
                rows.append(
                    {
                        "file_name": path.name,
                        "chromosome": representative_chrom,
                        "bin_index": idx,
                        "bin_start": int(bin_edges[idx]),
                        "bin_end": int(bin_edges[idx + 1]),
                        "interval_count": int(counts[idx]),
                        "intervals_per_mb": float(counts[idx] / bin_width_mb),
                        "covered_interval_bp": float(covered_bp[idx]),
                    }
                )
        finally:
            try:
                handle.close()
            except Exception:
                pass
    if not rows:
        return None, None, representative_chrom

    density_df = pd.DataFrame(rows)
    density_csv = output_dir / "cfdna_raw_browser_tracks__bigbed_representative_density.csv"
    density_df.to_csv(density_csv, index=False)
    fig, ax = plt.subplots(figsize=(12, 5.2))
    styles = group_styles(density_df["file_name"].astype(str))
    for file_name, part in density_df.groupby("file_name", sort=False):
        style = styles[str(file_name)]
        ax.plot(part["bin_index"], part["intervals_per_mb"], linewidth=1.6, alpha=0.9, label=wrap_label(file_name),
                color=style["color"], linestyle=style["linestyle"], marker=style["marker"],
                markersize=3.5, markevery=max(1, len(part) // 12))
    ax.set_title(f"Representative bigBed interval-density profile ({representative_chrom})")
    ax.set_xlabel(f"{representative_chrom} genomic bins")
    ax.set_ylabel("intervals per Mb")
    ax.grid(alpha=0.22)
    ax.legend(loc="upper right", fontsize=9.5, frameon=True)
    fig.tight_layout()
    fig_path = output_dir / "cfdna_raw_browser_tracks__bigbed_representative_density.png"
    save_figure(fig, fig_path, dpi=180)
    plt.close(fig)
    return str(density_csv), str(fig_path), representative_chrom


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
    if path.name.lower().endswith((".maf", ".maf.gz", ".maf.tsv", ".maf.tsv.gz")):
        return pd.read_csv(path, sep="\t", comment="#")
    return pd.read_csv(path)


def _open_text(path: Path):
    if path.name.lower().endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="ignore")
    return path.open("r", encoding="utf-8", errors="ignore")


def _write_plotly_genomewide_profile(matrix_df: pd.DataFrame, *, output_dir: Path, source: str) -> str | None:
    try:
        import plotly.express as px
    except Exception:
        return None

    profile_df = matrix_df.copy()
    profile_df.index = profile_df.index.astype(str)
    profile_df.index.name = "sample_id"
    long_df = profile_df.reset_index().melt(id_vars="sample_id", var_name="bin_index", value_name="signal")
    long_df["bin_index"] = (
        long_df["bin_index"]
        .astype(str)
        .str.extract(r"(\d+)", expand=False)
        .pipe(pd.to_numeric, errors="coerce")
    )
    long_df["signal"] = pd.to_numeric(long_df["signal"], errors="coerce")
    long_df = long_df.dropna(subset=["bin_index", "signal"])
    if long_df.empty:
        return None
    fig = px.line(
        long_df,
        x="bin_index",
        y="signal",
        color="sample_id",
        line_dash="sample_id",
        color_discrete_map={label: style["color"] for label, style in group_styles(long_df["sample_id"]).items()},
        line_dash_map={label: {"-": "solid", "--": "dash", ":": "dot", "-.": "dashdot"}.get(style["linestyle"], "solid")
                       for label, style in group_styles(long_df["sample_id"]).items()},
        title=f"Interactive cfDNA raw genome-wide signal profile ({source})",
        labels={"bin_index": "normalized genome-wide bin index", "signal": "normalized signal"},
    )
    fig.update_layout(legend_title_text="sample_id")
    apply_plotly_style(fig)
    html_path = output_dir / "cfdna_raw_signal__genomewide_profile_interactive.html"
    fig.write_html(html_path, include_plotlyjs="cdn", full_html=True)
    return str(html_path)


def _write_plotly_sample_bin_heatmap(
    matrix_values: pd.DataFrame,
    *,
    labels: pd.Series,
    output_dir: Path,
    source: str,
) -> str | None:
    try:
        import plotly.express as px
    except Exception:
        return None

    values = matrix_values.apply(pd.to_numeric, errors="coerce")
    if values.empty:
        return None
    y_labels = [
        f"{sample_id} | {label}"
        for sample_id, label in zip(values.index.astype(str), labels.astype(str), strict=False)
    ]
    fig = px.imshow(
        values.to_numpy(dtype=float),
        x=[str(col) for col in values.columns],
        y=y_labels,
        color_continuous_scale="BrBG",
        color_continuous_midpoint=0.0,
        aspect="auto",
        title=f"Interactive cfDNA raw sample-by-bin heatmap ({source})",
        labels={"x": "normalized genome-wide bin index", "y": "sample_id | label", "color": "normalized signal"},
    )
    apply_plotly_style(fig)
    fig.update_traces(hoverongaps=False)
    fig.update_layout(plot_bgcolor=MISSING_COLOR)
    if values.isna().any().any():
        fig.add_annotation(text="Grey cells: missing measurements", x=0, y=1.08,
                           xref="paper", yref="paper", showarrow=False, xanchor="left")
    html_path = output_dir / "cfdna_raw_signal__sample_bin_heatmap_interactive.html"
    fig.write_html(html_path, include_plotlyjs="cdn", full_html=True)
    return str(html_path)


def _write_plotly_variant_vaf_distribution(
    variants: pd.DataFrame,
    *,
    output_dir: Path,
) -> str | None:
    try:
        import plotly.express as px
    except Exception:
        return None

    plot_df = variants.copy()
    plot_df["vaf"] = pd.to_numeric(plot_df["vaf"], errors="coerce")
    plot_df = plot_df.dropna(subset=["vaf"])
    if plot_df.empty:
        return None
    fig = px.histogram(
        plot_df,
        x="vaf",
        color="label" if "label" in plot_df.columns else None,
        pattern_shape="label" if "label" in plot_df.columns else None,
        color_discrete_map={label: style["color"] for label, style in group_styles(plot_df.get("label", [])).items()},
        pattern_shape_map={label: {"o": "", "s": "/", "^": "\\", "D": ".", "v": "x",
                                   "P": "+", "X": "x", "<": "-", ">": "|", "h": "+"}[style["marker"]]
                           for label, style in group_styles(plot_df.get("label", [])).items()},
        nbins=40,
        histnorm="density",
        marginal="rug",
        title="Interactive cfDNA variant allele-frequency distribution",
        labels={"vaf": "variant allele frequency", "label": "label"},
    )
    fig.update_layout(barmode="overlay")
    apply_plotly_style(fig)
    fig.update_traces(opacity=0.7)
    html_path = output_dir / "cfdna_raw_variants__vaf_distribution_interactive.html"
    fig.write_html(html_path, include_plotlyjs="cdn", full_html=True)
    return str(html_path)


def _strip_known_suffix(path: Path) -> str:
    lower = path.name.lower()
    for suffix in (
        "_corrected_bins.csv",
        "_bin_counts.csv",
        ".bed.gz",
        ".bed",
        ".bedgraph.gz",
        ".bedgraph",
        ".wig.gz",
        ".wig",
        ".bigwig",
        ".bw",
        ".vcf.gz",
        ".vcf",
        ".maf.tsv.gz",
        ".maf.tsv",
        ".maf.gz",
        ".maf",
        ".tsv.gz",
        ".tsv",
        ".csv.gz",
        ".csv",
        ".parquet",
        ".pq",
        ".bam",
        ".cram",
        ".bigbed",
        ".bb",
    ):
        if lower.endswith(suffix):
            return path.name[: -len(suffix)]
    return path.stem


def _guess_column(df: pd.DataFrame, candidates: tuple[str, ...]) -> str | None:
    lower_to_col = {str(c).lower(): str(c) for c in df.columns}
    for candidate in candidates:
        if candidate.lower() in lower_to_col:
            return lower_to_col[candidate.lower()]
    return None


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
    return labels_df, dict(zip(labels_df[sample_id_col].tolist(), labels_df[label_col].tolist()))


def _chrom_sort_key(chrom: str) -> tuple[int, str]:
    c = str(chrom).strip()
    c_norm = c[3:] if c.lower().startswith("chr") else c
    if c_norm.isdigit():
        return (0, f"{int(c_norm):03d}")
    if c_norm in {"X", "x"}:
        return (1, "X")
    if c_norm in {"Y", "y"}:
        return (2, "Y")
    if c_norm in {"M", "MT", "m", "mt"}:
        return (3, "M")
    return (4, c_norm)


def _collect_track_files(path_value: Path) -> list[Path]:
    if path_value.is_file():
        return [path_value]
    if not path_value.is_dir():
        raise NotADirectoryError(f"track input is neither a file nor a directory: {path_value}")
    out: list[Path] = []
    for p in path_value.rglob("*"):
        if not p.is_file() or p.name.startswith("._") or p.name.startswith("."):
            continue
        lower = p.name.lower()
        if lower.endswith(_ALLOWED_TRACK_SUFFIXES):
            out.append(p)
    return sorted(out)


def _normalize_rows_to_bins(df: pd.DataFrame, *, value_col: str, target_bins: int) -> np.ndarray:
    if df.empty:
        return np.zeros((target_bins,), dtype=np.float32)
    ordered = df.sort_values(["chrom_order", "start", "end"]).copy()
    spans = np.maximum(1.0, ordered["end"].to_numpy(dtype=np.float64) - ordered["start"].to_numpy(dtype=np.float64))
    values = ordered[value_col].to_numpy(dtype=np.float64)
    total_span = float(spans.sum())
    if total_span <= 0:
        return np.zeros((target_bins,), dtype=np.float32)
    mid = (np.cumsum(spans) - (spans / 2.0)) / total_span
    return np.interp(
        np.linspace(0.0, 1.0, num=target_bins, dtype=np.float64),
        mid,
        values,
    ).astype(np.float32)


def _sample_bin_matrix_from_cnv_dir(
    cnv_dir: Path,
    *,
    max_samples: int,
    target_bins: int,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    bin_files = sorted(p for p in cnv_dir.glob("*_bin_counts.parquet") if p.is_file())
    if not bin_files:
        raise ValueError(f"No *_bin_counts.parquet found in: {cnv_dir}")
    bin_files = bin_files[: max(1, int(max_samples))]

    rows: list[pd.DataFrame] = []
    matrix_rows: list[np.ndarray] = []
    sample_ids: list[str] = []
    for file_path in bin_files:
        sid = file_path.name.replace("_bin_counts.parquet", "")
        df = pd.read_parquet(file_path)
        needed = {"chrom", "start", "end", "count"}
        if df.empty or not needed.issubset(set(df.columns)):
            continue
        work = df.loc[:, ["chrom", "start", "end", "count"]].copy()
        work["count"] = pd.to_numeric(work["count"], errors="coerce")
        work["start"] = pd.to_numeric(work["start"], errors="coerce")
        work["end"] = pd.to_numeric(work["end"], errors="coerce")
        work = work.dropna(subset=["chrom", "start", "end", "count"])
        if work.empty:
            continue
        work["chrom"] = work["chrom"].astype(str)
        work["chrom_order"] = work["chrom"].map(lambda x: _chrom_sort_key(x))
        counts = work["count"].to_numpy(dtype=np.float64)
        norm = np.log2((counts + 1.0) / (counts.mean() + 1.0))
        work["signal"] = norm.astype(np.float32)
        matrix_rows.append(_normalize_rows_to_bins(work, value_col="signal", target_bins=target_bins))
        sample_ids.append(sid)
        rows.append(work.assign(sample_id=sid))

    if not matrix_rows:
        raise ValueError(f"No valid CNV bin tables parsed from: {cnv_dir}")

    matrix_df = pd.DataFrame(
        np.stack(matrix_rows, axis=0),
        index=sample_ids,
        columns=[f"bin_{i:04d}" for i in range(target_bins)],
    )
    long_df = pd.concat(rows, ignore_index=True)
    return matrix_df, long_df


def _sample_bin_matrix_from_coverage_input(
    input_path: Path,
    *,
    input_format: str,
    max_samples: int,
    target_bins: int,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    fmt = str(input_format).strip().lower()
    suffix_map = {
        "bedgraph": (".bedgraph",),
        "bedgraph.gz": (".bedgraph.gz",),
        "wig": (".wig",),
        "wig.gz": (".wig.gz",),
        "bigwig": (".bigwig", ".bw"),
        "bw": (".bw", ".bigwig"),
        "bin_csv": ("_corrected_bins.csv", "_bin_counts.csv"),
    }
    suffixes = suffix_map.get(fmt)
    if suffixes is None:
        raise ValueError(f"Unsupported coverage input format: {input_format}")

    files: list[Path]
    if input_path.is_file():
        files = [input_path]
    else:
        if fmt == "bin_csv":
            files = sorted(
                p
                for p in input_path.iterdir()
                if p.is_file() and not p.name.startswith("._") and not p.name.startswith(".") and p.name.lower().endswith(suffixes)
            )
        else:
            files = sorted(
                p for p in input_path.iterdir() if p.is_file() and not p.name.startswith("._") and p.name.lower().endswith(suffixes)
            )
    if not files:
        raise ValueError(f"No '*{suffixes[0]}' files found in: {input_path}")
    files = files[: max(1, int(max_samples))]

    matrix_rows: list[np.ndarray] = []
    row_tables: list[pd.DataFrame] = []
    sample_ids: list[str] = []
    for path in files:
        sid = _strip_known_suffix(path)
        if fmt == "bin_csv":
            df = _read_table(path)
            needed = {"chrom", "start", "end"}
            if df.empty or not needed.issubset(set(df.columns)):
                continue
            signal_col = next(
                (
                    col
                    for col in ("smoothed_log2_ratio", "log2_ratio", "corrected_count", "count")
                    if col in df.columns
                ),
                None,
            )
            if signal_col is None:
                continue
            df = df.loc[:, ["chrom", "start", "end", signal_col]].copy()
            df.columns = ["chrom", "start", "end", "signal"]
            if signal_col in {"corrected_count", "count"}:
                counts = pd.to_numeric(df["signal"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
                df["signal"] = np.log2((counts + 1.0) / (counts.mean() + 1.0)).astype(np.float32)
            else:
                df["signal"] = pd.to_numeric(df["signal"], errors="coerce")
                df = df.dropna(subset=["signal"])
        else:
            rows = _load_coverage_rows(path, input_format=fmt)
            if not rows:
                continue
            df = pd.DataFrame(rows, columns=["chrom", "start", "end", "signal"])
        df["chrom"] = df["chrom"].astype(str)
        df["chrom_order"] = df["chrom"].map(lambda x: _chrom_sort_key(x))
        matrix_rows.append(_normalize_rows_to_bins(df, value_col="signal", target_bins=target_bins))
        sample_ids.append(sid)
        row_tables.append(df.assign(sample_id=sid))

    if not matrix_rows:
        raise ValueError(f"No usable coverage tracks parsed from: {input_path}")

    matrix_df = pd.DataFrame(
        np.stack(matrix_rows, axis=0),
        index=sample_ids,
        columns=[f"bin_{i:04d}" for i in range(target_bins)],
    )
    long_df = pd.concat(row_tables, ignore_index=True)
    return matrix_df, long_df


@scientific_plot
def plot_fragment_size_distribution(
    *,
    frag_dir: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    periodicity_window: tuple[int, int] = (80, 240),
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw fragment output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    frag_path = _to_data_path(frag_dir, path_kind="fragmentomics dir", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    hist_files = sorted(p for p in frag_path.glob("*_length_hist.parquet") if p.is_file())
    if not hist_files:
        raise ValueError(f"No *_length_hist.parquet found in: {frag_path}")

    rows: list[pd.DataFrame] = []
    for hist_path in hist_files:
        sid = hist_path.name.replace("_length_hist.parquet", "")
        df = pd.read_parquet(hist_path)
        if df.empty or not {"bin_start", "bin_end", "count"}.issubset(set(df.columns)):
            continue
        work = df.loc[:, ["bin_start", "bin_end", "count"]].copy()
        work["bin_start"] = pd.to_numeric(work["bin_start"], errors="coerce")
        work["bin_end"] = pd.to_numeric(work["bin_end"], errors="coerce")
        work["count"] = pd.to_numeric(work["count"], errors="coerce")
        work = work.dropna(subset=["bin_start", "bin_end", "count"])
        if work.empty:
            continue
        work["sample_id"] = sid
        work["label"] = label_map.get(sid, "Unknown")
        work["bin_mid"] = (work["bin_start"] + work["bin_end"]) / 2.0
        total = float(work["count"].sum())
        work["density"] = work["count"] / max(total, 1.0)
        rows.append(work)
    if not rows:
        raise ValueError(f"No usable fragment histograms in: {frag_path}")

    long_df = pd.concat(rows, ignore_index=True)
    density_by_label = (
        long_df.groupby(["label", "bin_mid"], as_index=False)["density"].mean().sort_values(["label", "bin_mid"])
    )
    density_csv = out_dir / "cfdna_raw_fragment__length_density_by_label.csv"
    density_by_label.to_csv(density_csv, index=False)

    fig_dist = out_dir / "cfdna_raw_fragment__length_distribution_overlay.png"
    plt.figure(figsize=(9, 5))
    _label_lineplot(density_by_label, x="bin_mid", y="density")
    plt.xlabel("Fragment length (bp)")
    plt.ylabel("Mean normalized density")
    plt.title("cfDNA raw fragment-length distribution")
    plt.tight_layout()
    save_figure(plt.gcf(), fig_dist)
    plt.close()

    lo, hi = periodicity_window
    periodicity_df = density_by_label[(density_by_label["bin_mid"] >= lo) & (density_by_label["bin_mid"] <= hi)].copy()
    periodicity_csv = out_dir / "cfdna_raw_fragment__periodicity_window.csv"
    periodicity_df.to_csv(periodicity_csv, index=False)
    periodicity_fig = out_dir / "cfdna_raw_fragment__periodicity_window.png"
    plt.figure(figsize=(10, 4))
    _label_lineplot(periodicity_df, x="bin_mid", y="density")
    for pos in range(int(lo), int(hi) + 1, 10):
        plt.axvline(pos, color="#bbbbbb", linewidth=0.8, alpha=0.35)
    plt.xlabel("Fragment length (bp)")
    plt.ylabel("Mean normalized density")
    plt.title(f"cfDNA periodicity window ({lo}-{hi} bp)")
    plt.tight_layout()
    save_figure(plt.gcf(), periodicity_fig)
    plt.close()

    sample_rows: list[dict[str, Any]] = []
    for sample_id, group in long_df.groupby("sample_id", sort=False):
        total_count = max(float(group["count"].sum()), 1.0)
        sample_rows.append(
            {
                "sample_id": sample_id,
                "label": str(group["label"].iloc[0]),
                "mean_length": float(np.average(group["bin_mid"], weights=group["count"])),
                "short_fragment_ratio": float(group.loc[(group["bin_mid"] >= 100) & (group["bin_mid"] <= 150), "count"].sum() / total_count),
                "mono_nucleosome_ratio": float(group.loc[(group["bin_mid"] >= 150) & (group["bin_mid"] <= 190), "count"].sum() / total_count),
            }
        )
    sample_summary = pd.DataFrame(sample_rows)
    sample_csv = out_dir / "cfdna_raw_fragment__sample_summary.csv"
    sample_summary.to_csv(sample_csv, index=False)

    return {
        "module": "fragment_raw",
        "n_samples": int(sample_summary.shape[0]),
        "density_csv": str(density_csv),
        "distribution_figure": str(fig_dist),
        "periodicity_csv": str(periodicity_csv),
        "periodicity_figure": str(periodicity_fig),
        "sample_summary_csv": str(sample_csv),
    }


@scientific_plot
def plot_genomewide_signal_profile(
    *,
    output_dir: str | Path,
    cnv_dir: str | Path | None = None,
    coverage_input: str | Path | None = None,
    coverage_format: str | None = None,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    max_samples: int = 8,
    target_bins: int = 512,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw genomewide output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    source: str
    if cnv_dir is not None:
        matrix_df, long_df = _sample_bin_matrix_from_cnv_dir(
            _to_data_path(cnv_dir, path_kind="cnv dir", must_exist=True),
            max_samples=max_samples,
            target_bins=target_bins,
        )
        source = "cnv"
    elif coverage_input is not None and coverage_format is not None:
        matrix_df, long_df = _sample_bin_matrix_from_coverage_input(
            _to_data_path(coverage_input, path_kind="coverage input", must_exist=True),
            input_format=coverage_format,
            max_samples=max_samples,
            target_bins=target_bins,
        )
        source = str(coverage_format)
    else:
        raise ValueError("Provide either cnv_dir or both coverage_input and coverage_format.")

    matrix_df.index.name = "sample_id"
    matrix_csv = out_dir / "cfdna_raw_signal__sample_bin_matrix.csv"
    matrix_df.to_csv(matrix_csv)

    profile_rows = []
    fig, axes = plt.subplots(max(1, matrix_df.shape[0]), 1, figsize=(11, 2.3 * max(1, matrix_df.shape[0])), sharex=True)
    if matrix_df.shape[0] == 1:
        axes = [axes]
    for ax, (sample_id, row) in zip(axes, matrix_df.iterrows(), strict=False):
        values = row.to_numpy(dtype=np.float32)
        label = label_map.get(str(sample_id), "Unknown")
        style = group_styles([str(sample_id)])[str(sample_id)]
        ax.plot(np.arange(values.shape[0]), values, linewidth=1.2, color=style["color"], linestyle=style["linestyle"])
        ax.axhline(0.0, color="#666666", linewidth=0.8, alpha=0.5)
        ax.set_ylabel(str(sample_id), rotation=0, labelpad=34, ha="right", va="center")
        ax.set_title(f"label={label}", fontsize=12, loc="right")
        profile_rows.append({"sample_id": str(sample_id), "label": label, "mean_signal": float(values.mean()), "std_signal": float(values.std())})
    axes[-1].set_xlabel("normalized genome-wide bin index")
    fig.suptitle(f"cfDNA raw genome-wide signal profile ({source})", y=0.995)
    fig.tight_layout()
    profile_fig = out_dir / "cfdna_raw_signal__genomewide_profile.png"
    save_figure(plt.gcf(), profile_fig)
    plt.close(fig)
    interactive_profile_html = _write_plotly_genomewide_profile(matrix_df, output_dir=out_dir, source=source)

    summary_csv = out_dir / "cfdna_raw_signal__profile_summary.csv"
    pd.DataFrame(profile_rows).to_csv(summary_csv, index=False)

    detail_csv = out_dir / "cfdna_raw_signal__interval_rows_preview.csv"
    long_preview = long_df.head(20000).copy()
    long_preview.to_csv(detail_csv, index=False)

    return {
        "module": "genomewide_signal_profile",
        "source": source,
        "n_samples": int(matrix_df.shape[0]),
        "matrix_csv": str(matrix_csv),
        "profile_figure": str(profile_fig),
        "interactive_profile_html": interactive_profile_html,
        "profile_summary_csv": str(summary_csv),
        "interval_rows_preview_csv": str(detail_csv),
    }


@scientific_plot
def plot_sample_bin_heatmap(
    *,
    output_dir: str | Path,
    cnv_dir: str | Path | None = None,
    coverage_input: str | Path | None = None,
    coverage_format: str | None = None,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    max_samples: int = 60,
    target_bins: int = 256,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw heatmap output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    if cnv_dir is not None:
        matrix_df, _ = _sample_bin_matrix_from_cnv_dir(
            _to_data_path(cnv_dir, path_kind="cnv dir", must_exist=True),
            max_samples=max_samples,
            target_bins=target_bins,
        )
        source = "cnv"
    elif coverage_input is not None and coverage_format is not None:
        matrix_df, _ = _sample_bin_matrix_from_coverage_input(
            _to_data_path(coverage_input, path_kind="coverage input", must_exist=True),
            input_format=coverage_format,
            max_samples=max_samples,
            target_bins=target_bins,
        )
        source = str(coverage_format)
    else:
        raise ValueError("Provide either cnv_dir or both coverage_input and coverage_format.")

    matrix_df = matrix_df.copy()
    matrix_df.insert(0, "label", [label_map.get(str(idx), "Unknown") for idx in matrix_df.index])
    label_order = matrix_df["label"].astype(str)
    matrix_values = matrix_df.drop(columns=["label"])
    matrix_csv = out_dir / "cfdna_raw_signal__heatmap_matrix.csv"
    matrix_df.to_csv(matrix_csv)

    fig_path = out_dir / "cfdna_raw_signal__sample_bin_heatmap.png"
    plt.figure(figsize=(12, max(4, 0.25 * matrix_values.shape[0] + 2)))
    _heatmap(matrix_values, cmap=DIVERGING_CMAP, center=0.0, cbar_kws={"label": "normalized signal"}, yticklabels=[f"{sid} | {lab}" for sid, lab in zip(matrix_values.index.astype(str), label_order.astype(str), strict=False)])
    plt.xlabel("normalized genome-wide bin index")
    plt.ylabel("sample_id | label")
    plt.title(f"cfDNA raw sample-by-bin heatmap ({source})")
    plt.tight_layout()
    from .figure_regions import save_mapped_figure
    save_mapped_figure(plt.gcf(),fig_path,plt.gca(),
        [(c+0.5,r+0.5) for r in range(len(matrix_values)) for c in range(len(matrix_values.columns))],
        [[r,c+1] for r in range(len(matrix_values)) for c in range(len(matrix_values.columns))],
        matrix_csv,kind='cells')
    plt.close()
    interactive_heatmap_html = _write_plotly_sample_bin_heatmap(
        matrix_values,
        labels=label_order,
        output_dir=out_dir,
        source=source,
    )

    return {
        "module": "sample_bin_heatmap",
        "source": source,
        "n_samples": int(matrix_values.shape[0]),
        "matrix_csv": str(matrix_csv),
        "heatmap_figure": str(fig_path),
        "interactive_heatmap_html": interactive_heatmap_html,
    }


@scientific_plot
def plot_region_metaprofile(
    *,
    region_signal_table: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    region_sample_col: str = "sample_id",
    region_position_col: str = "relative_position",
    region_signal_col: str = "signal",
    region_group_col: str | None = "region_group",
    max_groups: int = 6,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA region metaprofile output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    table_path = _to_data_path(region_signal_table, path_kind="region signal table", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    df = _read_table(table_path)
    sample_col = region_sample_col if region_sample_col in df.columns else _guess_column(df, ("sample_id", "Sample", "sample", "Tumor_Sample_Barcode"))
    pos_col = region_position_col if region_position_col in df.columns else _guess_column(df, ("relative_position", "position", "relative_bin", "offset_bp", "bin"))
    signal_col = region_signal_col if region_signal_col in df.columns else _guess_column(df, ("signal", "value", "coverage", "score", "enrichment"))
    if sample_col is None or pos_col is None or signal_col is None:
        raise ValueError(
            "region_signal_table must contain sample, position, and signal columns. "
            f"Resolved: sample={sample_col}, position={pos_col}, signal={signal_col}"
        )
    group_col = region_group_col if region_group_col and region_group_col in df.columns else _guess_column(df, ("region_group", "group", "panel", "region_set"))

    work = df.copy()
    work[sample_col] = work[sample_col].astype(str)
    work[pos_col] = pd.to_numeric(work[pos_col], errors="coerce")
    work[signal_col] = pd.to_numeric(work[signal_col], errors="coerce")
    work = work.dropna(subset=[sample_col, pos_col, signal_col])
    if work.empty:
        raise ValueError(f"No usable rows in region signal table: {table_path}")
    work["label"] = work[sample_col].map(lambda sid: label_map.get(str(sid), "Unknown"))
    if group_col is None:
        work["__region_group"] = "all_regions"
        group_col = "__region_group"
    else:
        work[group_col] = work[group_col].astype(str).fillna("unknown_group")

    grouped = (
        work.groupby([group_col, "label", pos_col], as_index=False)[signal_col]
        .mean(numeric_only=True)
        .sort_values([group_col, "label", pos_col])
    )
    grouped_csv = out_dir / "cfdna_raw_regions__metaprofile_by_group_and_label.csv"
    grouped.to_csv(grouped_csv, index=False)

    top_groups = (
        work[group_col].value_counts().head(max(1, int(max_groups))).index.astype(str).tolist()
    )
    panel_df = grouped[grouped[group_col].astype(str).isin(top_groups)].copy()

    fig_path = out_dir / "cfdna_raw_regions__metaprofile.png"
    n_groups = max(1, len(top_groups))
    ncols = 2 if n_groups > 1 else 1
    nrows = int(math.ceil(n_groups / ncols))
    fig, axes = plt.subplots(nrows, ncols, figsize=(11, 3.6 * nrows), sharex=False, sharey=False)
    axes_arr = np.atleast_1d(axes).reshape(-1)
    for ax, group_name in zip(axes_arr, top_groups, strict=False):
        part = panel_df[panel_df[group_col].astype(str) == group_name]
        _label_lineplot(part, x=pos_col, y=signal_col, ax=ax)
        ax.set_title(str(group_name))
        ax.set_xlabel("relative position / bin")
        ax.set_ylabel("mean signal")
    for ax in axes_arr[len(top_groups):]:
        ax.axis("off")
    fig.suptitle("cfDNA region-centered metaprofile", y=0.995)
    fig.tight_layout()
    save_figure(plt.gcf(), fig_path)
    plt.close(fig)

    return {
        "module": "region_metaprofile",
        "n_rows": int(work.shape[0]),
        "n_groups_plotted": int(len(top_groups)),
        "grouped_csv": str(grouped_csv),
        "metaprofile_figure": str(fig_path),
    }


def _extract_info_value(info_field: str, key: str) -> str | None:
    prefix = f"{key}="
    for token in info_field.split(";"):
        if token.startswith(prefix):
            return token[len(prefix):]
    return None


def _parse_vcf_rows(path: Path) -> pd.DataFrame:
    sample_names: list[str] = []
    rows: list[dict[str, Any]] = []
    with _open_text(path) as f:
        for line in f:
            if line.startswith("##"):
                continue
            if line.startswith("#CHROM"):
                cols = line.rstrip("\n").split("\t")
                if len(cols) > 9:
                    sample_names = [str(v) for v in cols[9:]]
                continue
            s = line.strip()
            if not s:
                continue
            parts = s.split("\t")
            if len(parts) < 8:
                continue
            chrom, pos, _vid, ref, alt, _qual, _flt, info = parts[:8]
            gene = _extract_info_value(info, "GENE") or _extract_info_value(info, "SYMBOL") or _extract_info_value(info, "HUGO_SYMBOL")
            info_af = _extract_info_value(info, "AF")
            if len(parts) >= 10:
                fmt_keys = parts[8].split(":")
                sample_values = parts[9:]
                for idx, sample_blob in enumerate(sample_values):
                    sample_id = sample_names[idx] if idx < len(sample_names) else _strip_known_suffix(path)
                    values = sample_blob.split(":")
                    fmt_map = {k: values[i] if i < len(values) else "" for i, k in enumerate(fmt_keys)}
                    vaf = None
                    if fmt_map.get("AF") not in {None, "", "."}:
                        try:
                            vaf = float(str(fmt_map["AF"]).split(",")[0])
                        except ValueError:
                            vaf = None
                    if vaf is None and fmt_map.get("AD") not in {None, "", "."}:
                        try:
                            ad = [float(x) for x in str(fmt_map["AD"]).split(",")[:2]]
                            if len(ad) == 2 and sum(ad) > 0:
                                vaf = ad[1] / sum(ad)
                        except ValueError:
                            vaf = None
                    if vaf is None and info_af not in {None, "", "."}:
                        try:
                            vaf = float(str(info_af).split(",")[0])
                        except ValueError:
                            vaf = None
                    if vaf is None:
                        continue
                    rows.append(
                        {
                            "sample_id": str(sample_id),
                            "gene": str(gene) if gene else None,
                            "chrom": str(chrom),
                            "pos": int(pos),
                            "ref": str(ref),
                            "alt": str(alt),
                            "vaf": float(vaf),
                        }
                    )
            else:
                if info_af in {None, "", "."}:
                    continue
                try:
                    vaf = float(str(info_af).split(",")[0])
                except ValueError:
                    continue
                rows.append(
                    {
                        "sample_id": _strip_known_suffix(path),
                        "gene": str(gene) if gene else None,
                        "chrom": str(chrom),
                        "pos": int(pos),
                        "ref": str(ref),
                        "alt": str(alt),
                        "vaf": float(vaf),
                    }
                )
    return pd.DataFrame(rows)


def _parse_variant_table(
    path: Path,
    *,
    sample_id_col: str | None = None,
    gene_col: str | None = None,
    vaf_col: str | None = None,
) -> pd.DataFrame:
    df = _read_table(path)
    if df.empty:
        return pd.DataFrame(columns=["sample_id", "gene", "vaf"])

    sid_col = sample_id_col if sample_id_col and sample_id_col in df.columns else _guess_column(
        df,
        ("sample_id", "Tumor_Sample_Barcode", "tumor_sample_barcode", "blood_sample_id", "Sample"),
    )
    gene_name_col = gene_col if gene_col and gene_col in df.columns else _guess_column(
        df,
        ("Hugo_Symbol", "gene", "Gene", "SYMBOL", "gene_symbol"),
    )
    vaf_name_col = vaf_col if vaf_col and vaf_col in df.columns else _guess_column(
        df,
        ("vaf", "VAF", "tumor_vaf", "AF", "tumor_AF", "i_TumorVAF_WU", "TumorVAF"),
    )

    work = df.copy()
    if sid_col is None:
        work["sample_id"] = _strip_known_suffix(path)
        sid_col = "sample_id"
    if vaf_name_col is None:
        ref_col = _guess_column(work, ("t_ref_count", "ref_count", "refCount"))
        alt_col = _guess_column(work, ("t_alt_count", "alt_count", "altCount"))
        if ref_col and alt_col:
            ref = pd.to_numeric(work[ref_col], errors="coerce")
            alt = pd.to_numeric(work[alt_col], errors="coerce")
            denom = ref + alt
            work["__derived_vaf"] = np.where(denom > 0, alt / denom, np.nan)
            vaf_name_col = "__derived_vaf"
    if vaf_name_col is None:
        raise ValueError(f"Could not resolve a VAF column from: {path}")

    out = pd.DataFrame(
        {
            "sample_id": work[sid_col].astype(str),
            "gene": work[gene_name_col].astype(str) if gene_name_col else None,
            "vaf": pd.to_numeric(work[vaf_name_col], errors="coerce"),
        }
    )
    out = out.dropna(subset=["sample_id", "vaf"])
    out = out[(out["vaf"] >= 0.0) & (out["vaf"] <= 1.0)]
    return out.reset_index(drop=True)


def _load_variant_input(
    variant_input: Path,
    *,
    sample_id_col: str | None = None,
    gene_col: str | None = None,
    vaf_col: str | None = None,
) -> pd.DataFrame:
    files: list[Path]
    if variant_input.is_file():
        files = [variant_input]
    else:
        files = sorted(
            p
            for p in variant_input.iterdir()
            if p.is_file() and not p.name.startswith("._") and p.name.lower().endswith((".vcf", ".vcf.gz", ".maf", ".maf.gz", ".maf.tsv", ".maf.tsv.gz", ".tsv", ".csv", ".parquet"))
        )
    if not files:
        raise ValueError(f"No supported variant files found in: {variant_input}")

    frames: list[pd.DataFrame] = []
    for path in files:
        lower = path.name.lower()
        if lower.endswith((".vcf", ".vcf.gz")):
            df = _parse_vcf_rows(path)
        else:
            df = _parse_variant_table(path, sample_id_col=sample_id_col, gene_col=gene_col, vaf_col=vaf_col)
        if not df.empty:
            frames.append(df)
    if not frames:
        raise ValueError(f"No usable variant rows parsed from: {variant_input}")
    return pd.concat(frames, ignore_index=True)


@scientific_plot
def plot_vaf_distribution(
    *,
    variant_input: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    variant_sample_col: str | None = None,
    variant_gene_col: str | None = None,
    variant_vaf_col: str | None = None,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw variant output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    variant_path = _to_data_path(variant_input, path_kind="variant input", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    variants = _load_variant_input(
        variant_path,
        sample_id_col=variant_sample_col,
        gene_col=variant_gene_col,
        vaf_col=variant_vaf_col,
    )
    variants["label"] = variants["sample_id"].map(lambda sid: label_map.get(str(sid), "Unknown"))

    variant_csv = out_dir / "cfdna_raw_variants__vaf_rows.csv"
    variants.to_csv(variant_csv, index=False)

    fig_path = out_dir / "cfdna_raw_variants__vaf_distribution.png"
    plt.figure(figsize=(8, 5))
    # Keep the original common 30-bin edges while allowing a distinct dash for
    # each group; density normalization remains independent within each label.
    edges = np.histogram_bin_edges(variants["vaf"].dropna(), bins=30)
    styles = group_styles(variants["label"].astype(str))
    for label, part in variants.groupby("label", sort=False):
        style = styles[str(label)]
        sns.histplot(data=part, x="vaf", bins=edges, stat="density", common_norm=False,
                     element="step", fill=False, label=wrap_label(label), color=style["color"],
                     linestyle=style["linestyle"], linewidth=1.6)
    plt.legend(title="Label")
    plt.xlabel("variant allele frequency")
    plt.ylabel("density")
    plt.title("cfDNA raw variant allele-frequency distribution")
    plt.tight_layout()
    save_figure(plt.gcf(), fig_path)
    plt.close()
    interactive_html = _write_plotly_variant_vaf_distribution(variants, output_dir=out_dir)

    sample_summary = (
        variants.groupby("sample_id", as_index=False)
        .agg(
            label=("label", "first"),
            n_variants=("vaf", "count"),
            median_vaf=("vaf", "median"),
            mean_vaf=("vaf", "mean"),
            max_vaf=("vaf", "max"),
        )
        .sort_values("sample_id")
        .reset_index(drop=True)
    )
    sample_csv = out_dir / "cfdna_raw_variants__sample_summary.csv"
    sample_summary.to_csv(sample_csv, index=False)

    top_gene_csv = None
    if "gene" in variants.columns and variants["gene"].notna().any():
        gene_summary = (
            variants.dropna(subset=["gene"])
            .groupby("gene", as_index=False)
            .agg(n_variants=("vaf", "count"), mean_vaf=("vaf", "mean"), max_vaf=("vaf", "max"))
            .sort_values(["n_variants", "mean_vaf"], ascending=[False, False])
            .head(30)
        )
        top_gene_csv = out_dir / "cfdna_raw_variants__top_genes.csv"
        gene_summary.to_csv(top_gene_csv, index=False)

    return {
        "module": "variant_vaf_distribution",
        "n_samples": int(sample_summary.shape[0]),
        "n_variants": int(variants.shape[0]),
        "vaf_rows_csv": str(variant_csv),
        "distribution_figure": str(fig_path),
        "interactive_distribution_html": str(interactive_html) if interactive_html else None,
        "sample_summary_csv": str(sample_csv),
        "top_genes_csv": str(top_gene_csv) if top_gene_csv else None,
    }


def export_browser_track_bundle(
    *,
    track_inputs: list[str | Path],
    output_dir: str | Path,
    genome: str = "hg38",
    url_base: str | None = None,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="browser track bundle output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    hub_dir = out_dir / "ucsc_track_hub_template"
    hub_dir.mkdir(parents=True, exist_ok=True)

    files: list[Path] = []
    for raw in track_inputs:
        resolved = _to_data_path(raw, path_kind="browser track input", must_exist=True)
        files.extend(_collect_track_files(resolved))
    deduped = sorted({p.resolve() for p in files})
    if not deduped:
        raise ValueError("No supported track files were found for browser-track export.")

    rows: list[dict[str, Any]] = []
    track_lines: list[str] = []
    for idx, path in enumerate(deduped, start=1):
        lower = path.name.lower()
        suffix = next((s for s in _TRACK_TYPE_MAP if lower.endswith(s)), None)
        if suffix is None:
            continue
        track_type = _TRACK_TYPE_MAP[suffix]
        track_name = f"track_{idx:03d}_{_strip_known_suffix(path)}"
        big_data_url = f"{url_base.rstrip('/')}/{path.name}" if url_base else f"<set-url-base-here>/{path.name}"
        rows.append(
            {
                "track_name": track_name,
                "track_type": track_type,
                "file_name": path.name,
                "local_path": str(path),
                "big_data_url": big_data_url,
            }
        )
        stanza = [
            f"track {track_name}",
            f"shortLabel {track_name[:17]}",
            f"longLabel {path.name}",
            f"type {track_type}",
            f"bigDataUrl {big_data_url}",
        ]
        if track_type in {"bigWig", "bedGraph", "wig"}:
            stanza.append("visibility full")
        elif track_type in {"bam", "cram"}:
            stanza.append("visibility pack")
        else:
            stanza.append("visibility dense")
        track_lines.append("\n".join(stanza))

    manifest_df = pd.DataFrame(rows)
    manifest_csv = out_dir / "cfdna_raw_browser_tracks__manifest.csv"
    manifest_json = out_dir / "cfdna_raw_browser_tracks__manifest.json"
    manifest_df.to_csv(manifest_csv, index=False)
    manifest_json.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    bigbed_track_summary, bigbed_chrom_summary, bigbed_warnings = _summarize_bigbed_track_files(deduped)
    bigbed_track_summary_csv: Path | None = None
    bigbed_chrom_summary_csv: Path | None = None
    bigbed_overview_figure: str | None = None
    bigbed_track_figure: str | None = None
    bigbed_density_csv: str | None = None
    bigbed_density_figure: str | None = None
    bigbed_density_chrom: str | None = None
    if not bigbed_track_summary.empty:
        bigbed_track_summary_csv = out_dir / "cfdna_raw_browser_tracks__bigbed_track_summary.csv"
        bigbed_track_summary.to_csv(bigbed_track_summary_csv, index=False)
        bigbed_track_figure = _write_bigbed_track_overview_plot(bigbed_track_summary, output_dir=out_dir)
    if not bigbed_chrom_summary.empty:
        bigbed_chrom_summary_csv = out_dir / "cfdna_raw_browser_tracks__bigbed_chromosome_summary.csv"
        bigbed_chrom_summary.to_csv(bigbed_chrom_summary_csv, index=False)
        bigbed_overview_figure = _write_bigbed_interval_overview_plot(bigbed_chrom_summary, output_dir=out_dir)
        bigbed_density_csv, bigbed_density_figure, bigbed_density_chrom = _write_bigbed_density_profile(
            deduped,
            bigbed_chrom_summary,
            output_dir=out_dir,
        )

    (hub_dir / "hub.txt").write_text(
        "\n".join(
            [
                "hub liquid-agent-cfdna-raw",
                "shortLabel liquid-agent-cfdna-raw",
                "longLabel Liquid Agent cfDNA raw-signal browser tracks",
                f"genomesFile {str((hub_dir / 'genomes.txt').name)}",
                "email your_email@example.com",
                "",
            ]
        ),
        encoding="utf-8",
    )
    (hub_dir / "genomes.txt").write_text(
        "\n".join([f"genome {genome}", f"trackDb {str((hub_dir / 'trackDb.txt').name)}", ""]),
        encoding="utf-8",
    )
    (hub_dir / "trackDb.txt").write_text("\n\n".join(track_lines).rstrip() + "\n", encoding="utf-8")
    (hub_dir / "README.txt").write_text(
        (
            "This folder is a UCSC track-hub template generated by Liquid Agent.\n\n"
            "Notes:\n"
            "- UCSC Genome Browser requires bigDataUrl files to be hosted over HTTP(S).\n"
            "- Replace <set-url-base-here> with the public base URL where these files are hosted.\n"
            "- For IGV/local review, the manifest CSV/JSON can be used directly with the original local paths.\n"
        ),
        encoding="utf-8",
    )

    summary = {
        "module": "browser_track_bundle",
        "n_tracks": int(manifest_df.shape[0]),
        "manifest_csv": str(manifest_csv),
        "manifest_json": str(manifest_json),
        "hub_dir": str(hub_dir),
    }
    if bigbed_track_summary_csv is not None:
        summary["bigbed_track_summary_csv"] = str(bigbed_track_summary_csv)
    if bigbed_chrom_summary_csv is not None:
        summary["bigbed_chromosome_summary_csv"] = str(bigbed_chrom_summary_csv)
    if bigbed_overview_figure is not None:
        summary["bigbed_overview_figure"] = bigbed_overview_figure
    if bigbed_track_figure is not None:
        summary["bigbed_track_distribution_figure"] = bigbed_track_figure
    if bigbed_density_csv is not None:
        summary["bigbed_representative_density_csv"] = bigbed_density_csv
    if bigbed_density_figure is not None:
        summary["bigbed_representative_density_figure"] = bigbed_density_figure
    if bigbed_density_chrom is not None:
        summary["bigbed_representative_chromosome"] = bigbed_density_chrom
    if bigbed_warnings:
        summary["warnings"] = bigbed_warnings
    return summary


def _safe_token(value: str) -> str:
    text = str(value).strip()
    if not text:
        return "unknown"
    text = text.replace("+", "_plus_").replace("-", "_minus_")
    return "".join(ch if ch.isalnum() else "_" for ch in text).strip("_") or "unknown"


def _load_sample_time_table(
    sample_time_table: Path,
    *,
    sample_col: str,
    time_col: str,
    patient_col: str | None,
) -> pd.DataFrame:
    df = _read_table(sample_time_table)
    if sample_col not in df.columns:
        raise ValueError(f"sample_time_table missing sample column: {sample_col}")
    if time_col not in df.columns:
        raise ValueError(f"sample_time_table missing time column: {time_col}")
    work = df.copy()
    work[sample_col] = work[sample_col].astype(str)
    work["sample_id"] = work[sample_col]
    work["time_label"] = work[time_col].astype(str)
    numeric_time = pd.to_numeric(work[time_col], errors="coerce")
    if numeric_time.notna().any():
        filled = numeric_time.copy()
        fallback = float(np.nanmax(numeric_time.to_numpy(dtype=np.float64))) + 1.0
        filled = filled.fillna(fallback)
        work["time_sort"] = filled.astype(np.float32)
    else:
        ordered = sorted({str(v) for v in work["time_label"].tolist()})
        rank_map = {value: float(idx) for idx, value in enumerate(ordered)}
        work["time_sort"] = work["time_label"].map(rank_map).astype(np.float32)
    if patient_col and patient_col in work.columns:
        work["patient_id"] = work[patient_col].astype(str)
    else:
        work["patient_id"] = work["sample_id"]
    return work.loc[:, ["sample_id", "patient_id", "time_label", "time_sort"]].drop_duplicates(subset=["sample_id"])


def _load_interval_annotation_table(
    annotation_table: Path,
    *,
    chrom_col: str,
    start_col: str,
    end_col: str,
    name_col: str,
    path_kind: str,
) -> pd.DataFrame:
    df = _read_table(annotation_table)
    required = {chrom_col, start_col, end_col, name_col}
    if not required.issubset(set(df.columns)):
        missing = ", ".join(sorted(required - set(df.columns)))
        raise ValueError(f"{path_kind} missing required columns: {missing}")
    work = df.loc[:, [chrom_col, start_col, end_col, name_col]].copy()
    work[chrom_col] = work[chrom_col].astype(str)
    work[start_col] = pd.to_numeric(work[start_col], errors="coerce")
    work[end_col] = pd.to_numeric(work[end_col], errors="coerce")
    work[name_col] = work[name_col].astype(str)
    work = work.dropna(subset=[chrom_col, start_col, end_col, name_col])
    work = work[work[end_col] > work[start_col]].copy()
    if work.empty:
        raise ValueError(f"{path_kind} contains no valid intervals: {annotation_table}")
    return work.rename(
        columns={
            chrom_col: "chrom",
            start_col: "start",
            end_col: "end",
            name_col: "name",
        }
    ).reset_index(drop=True)


def _load_cnv_signal_tables(
    cnv_dir: Path,
    *,
    max_samples: int | None = None,
) -> dict[str, pd.DataFrame]:
    bin_files = sorted(p for p in cnv_dir.glob("*_bin_counts.parquet") if p.is_file())
    if not bin_files:
        raise ValueError(f"No *_bin_counts.parquet found in: {cnv_dir}")
    if max_samples is not None:
        bin_files = bin_files[: max(1, int(max_samples))]
    out: dict[str, pd.DataFrame] = {}
    for file_path in bin_files:
        sid = file_path.name.replace("_bin_counts.parquet", "")
        df = pd.read_parquet(file_path)
        if df.empty or not {"chrom", "start", "end", "count"}.issubset(set(df.columns)):
            continue
        work = df.loc[:, ["chrom", "start", "end", "count"]].copy()
        work["start"] = pd.to_numeric(work["start"], errors="coerce")
        work["end"] = pd.to_numeric(work["end"], errors="coerce")
        work["count"] = pd.to_numeric(work["count"], errors="coerce")
        work = work.dropna(subset=["chrom", "start", "end", "count"])
        work = work[work["end"] > work["start"]].copy()
        if work.empty:
            continue
        work["chrom"] = work["chrom"].astype(str)
        counts = work["count"].to_numpy(dtype=np.float64)
        work["signal"] = np.log2((counts + 1.0) / (counts.mean() + 1.0)).astype(np.float32)
        out[sid] = work.loc[:, ["chrom", "start", "end", "signal"]].reset_index(drop=True)
    if not out:
        raise ValueError(f"No usable CNV signal tables parsed from: {cnv_dir}")
    return out


def _load_coverage_signal_tables(
    coverage_input: Path,
    *,
    input_format: str,
    max_samples: int | None = None,
) -> dict[str, pd.DataFrame]:
    fmt = str(input_format).strip().lower()
    suffix_map = {
        "bedgraph": (".bedgraph",),
        "bedgraph.gz": (".bedgraph.gz",),
        "wig": (".wig",),
        "wig.gz": (".wig.gz",),
        "bigwig": (".bigwig", ".bw"),
        "bw": (".bw", ".bigwig"),
    }
    suffixes = suffix_map.get(fmt)
    if suffixes is None:
        raise ValueError(f"Unsupported coverage input format: {input_format}")
    if coverage_input.is_file():
        files = [coverage_input]
    else:
        files = sorted(
            p
            for p in coverage_input.iterdir()
            if p.is_file() and not p.name.startswith("._") and p.name.lower().endswith(suffixes)
        )
    if not files:
        raise ValueError(f"No coverage files found in: {coverage_input}")
    if max_samples is not None:
        files = files[: max(1, int(max_samples))]
    out: dict[str, pd.DataFrame] = {}
    for path in files:
        rows = _load_coverage_rows(path, input_format=fmt)
        if not rows:
            continue
        sid = _strip_known_suffix(path)
        out[sid] = pd.DataFrame(rows, columns=["chrom", "start", "end", "signal"])
    if not out:
        raise ValueError(f"No usable coverage signal tables parsed from: {coverage_input}")
    return out


def _summarize_signal_over_annotations(
    signal_tables: dict[str, pd.DataFrame],
    annotation_df: pd.DataFrame,
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for sample_id, signal_df in signal_tables.items():
        if signal_df.empty:
            continue
        by_chrom = {chrom: part.copy() for chrom, part in signal_df.groupby("chrom")}
        for ann in annotation_df.itertuples(index=False):
            chrom = str(ann.chrom)
            part = by_chrom.get(chrom)
            if part is None or part.empty:
                continue
            starts = part["start"].to_numpy(dtype=np.float64)
            ends = part["end"].to_numpy(dtype=np.float64)
            signal = part["signal"].to_numpy(dtype=np.float64)
            overlap = np.minimum(ends, float(ann.end)) - np.maximum(starts, float(ann.start))
            keep = overlap > 0
            if not np.any(keep):
                continue
            weights = overlap[keep]
            values = signal[keep]
            interval_len = max(float(ann.end) - float(ann.start), 1.0)
            rows.append(
                {
                    "sample_id": str(sample_id),
                    "region_name": str(ann.name),
                    "chrom": chrom,
                    "start": float(ann.start),
                    "end": float(ann.end),
                    "mean_signal": float(np.average(values, weights=weights)),
                    "mean_abs_signal": float(np.average(np.abs(values), weights=weights)),
                    "coverage_fraction": float(weights.sum() / interval_len),
                }
            )
    if not rows:
        raise ValueError("No overlaps were found between signal tables and the supplied annotation intervals.")
    return pd.DataFrame(rows)


@scientific_plot
def plot_region_signal_heatmap(
    *,
    region_signal_table: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    region_sample_col: str = "sample_id",
    region_position_col: str = "relative_position",
    region_signal_col: str = "signal",
    region_group_col: str | None = "region_group",
    region_id_col: str | None = "region_id",
    max_rows: int = 60,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA region heatmap output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    table_path = _to_data_path(region_signal_table, path_kind="region signal table", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    df = _read_table(table_path)
    sample_col = region_sample_col if region_sample_col in df.columns else _guess_column(df, ("sample_id", "Sample", "sample"))
    pos_col = region_position_col if region_position_col in df.columns else _guess_column(df, ("relative_position", "position", "relative_bin", "offset_bp", "bin"))
    signal_col = region_signal_col if region_signal_col in df.columns else _guess_column(df, ("signal", "value", "coverage", "score", "enrichment"))
    row_col = region_id_col if region_id_col and region_id_col in df.columns else None
    if row_col is None and region_group_col and region_group_col in df.columns:
        row_col = region_group_col
    if sample_col is None or pos_col is None or signal_col is None:
        raise ValueError(
            "region_signal_table must contain sample, position, and signal columns. "
            f"Resolved: sample={sample_col}, position={pos_col}, signal={signal_col}"
        )
    work = df.copy()
    work[sample_col] = work[sample_col].astype(str)
    work[pos_col] = pd.to_numeric(work[pos_col], errors="coerce")
    work[signal_col] = pd.to_numeric(work[signal_col], errors="coerce")
    work = work.dropna(subset=[sample_col, pos_col, signal_col])
    if work.empty:
        raise ValueError(f"No usable rows in region signal table: {table_path}")
    work["label"] = work[sample_col].map(lambda sid: label_map.get(str(sid), "Unknown"))
    if row_col is None:
        work["__row_key"] = "all_regions"
        row_col = "__row_key"
    else:
        work[row_col] = work[row_col].astype(str).fillna("unknown")

    grouped = (
        work.groupby(["label", row_col, pos_col], as_index=False)[signal_col]
        .mean(numeric_only=True)
        .sort_values(["label", row_col, pos_col])
    )
    grouped_csv = out_dir / "cfdna_raw_regions__heatmap_grouped.csv"
    grouped.to_csv(grouped_csv, index=False)

    row_score = grouped.groupby(row_col)[signal_col].apply(lambda s: float(np.mean(np.abs(s.to_numpy(dtype=np.float32)))))
    keep_rows = row_score.sort_values(ascending=False).head(max(1, int(max_rows))).index.astype(str).tolist()
    labels = sorted({str(v) for v in grouped["label"].astype(str).tolist()})

    fig, axes = plt.subplots(len(labels), 1, figsize=(11, max(4, 0.24 * len(keep_rows) * len(labels) + 2.0)), squeeze=False)
    matrix_paths: list[str] = []
    for row_idx, label_name in enumerate(labels):
        ax = axes[row_idx, 0]
        part = grouped[(grouped["label"].astype(str) == label_name) & (grouped[row_col].astype(str).isin(keep_rows))]
        pivot = part.pivot(index=row_col, columns=pos_col, values=signal_col).fillna(0.0)
        pivot = pivot.reindex(keep_rows).fillna(0.0)
        matrix_path = out_dir / f"cfdna_raw_regions__heatmap_matrix__{_safe_token(label_name)}.csv"
        pivot.to_csv(matrix_path)
        matrix_paths.append(str(matrix_path))
        _heatmap(pivot, cmap=DIVERGING_CMAP, center=0.0, ax=ax, cbar_kws={"label": "mean signal"})
        ax.set_title(f"label={label_name}")
        ax.set_xlabel("relative position / bin")
        ax.set_ylabel("region/group")
    fig.suptitle("cfDNA region-centered raw-signal heatmap", y=0.995)
    fig.tight_layout()
    fig_path = out_dir / "cfdna_raw_regions__heatmap.png"
    save_figure(plt.gcf(), fig_path)
    plt.close(fig)

    return {
        "module": "region_signal_heatmap",
        "n_rows": int(grouped.shape[0]),
        "n_heatmap_rows": int(len(keep_rows)),
        "grouped_csv": str(grouped_csv),
        "matrix_csvs": matrix_paths,
        "heatmap_figure": str(fig_path),
    }


def _read_longitudinal_table(path: Path) -> pd.DataFrame:
    """Preserve textual identifiers rather than coercing 001 into 1."""
    name = path.name.lower()
    if name.endswith((".tsv", ".tsv.gz", ".maf", ".maf.gz")):
        return pd.read_csv(path, sep="\t", dtype=str, keep_default_na=False, comment="#")
    if name.endswith((".csv", ".csv.gz")):
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    return _read_table(path)


def _longitudinal_text(value: Any) -> str:
    return "" if pd.isna(value) else str(value).strip()


def _longitudinal_identity(value: Any, role: str) -> str:
    text = _longitudinal_text(value)
    normalized = re.sub(r"[\s_-]+", " ", text.casefold())
    if normalized in {"", "unknown", "unspecified", "not specified", "not available", "unavailable", "not known", "none", "null", "nan", "n/a", "na"}:
        raise ValueError(f"Longitudinal {role} must be explicitly declared, not missing or unknown.")
    return text


def _load_longitudinal_visits(
    path: Path, *, sample_col: str, time_col: str, patient_col: str | None,
) -> tuple[pd.DataFrame, str]:
    """Visit declarations, never an inferred patient or a synthetic elapsed time."""
    df = _read_longitudinal_table(path)
    if not patient_col or patient_col not in df.columns:
        raise ValueError("Longitudinal plotting requires an explicit patient column.")
    if sample_col not in df.columns or time_col not in df.columns:
        raise ValueError("sample_time_table must contain its declared sample and time columns.")
    if len({sample_col, time_col, patient_col}) != 3:
        raise ValueError("Longitudinal sample, patient and time columns must be distinct.")
    if df.empty:
        raise ValueError("No declared longitudinal visits.")
    work = df.copy()
    for canonical, column in (("sample_id", sample_col), ("patient_id", patient_col)):
        values = work[column].map(lambda value: _longitudinal_identity(value, canonical))
        if canonical in work and canonical != column:
            alternate = work[canonical].map(lambda value: _longitudinal_identity(value, canonical))
            if not values.equals(alternate):
                raise ValueError(f"Conflicting longitudinal {canonical} columns.")
        work[canonical] = values
    reserved = {
        "time_label", "time_sort", "recorded_order", "time_mode", "availability",
        "segment_id", "break_before_reason", "assay_transition", "median_vaf", "mean_vaf",
        "max_vaf", "n_variants", "n_variant_rows", "n_invalid_vaf_rows", "n_missing_vaf_rows",
        "measured_median_vaf", "measured_mean_vaf", "measured_max_vaf", "label",
    }
    if reserved.intersection(df.columns):
        raise ValueError("Visit metadata contains reserved longitudinal output columns.")
    if work["sample_id"].duplicated().any():
        raise ValueError("Duplicate or conflicting longitudinal sample IDs.")
    labels = work[time_col].map(lambda value: _longitudinal_identity(value, "time or visit label"))
    work["time_label"] = labels
    work["recorded_order"] = np.arange(len(work))
    numeric = pd.to_numeric(labels, errors="coerce")
    numeric_like = labels.map(lambda value: bool(re.fullmatch(
        r"[+-]?(?:(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|inf(?:inity)?|nan)", value, re.I)))
    iso_dates = labels.map(lambda value: bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)))
    if numeric_like.any():
        if not numeric_like.all() or not np.isfinite(numeric.to_numpy(dtype=float)).all():
            raise ValueError("Numeric visit times must all be explicitly finite; mixed time types are unsupported.")
        work["time_sort"] = numeric.astype(float)
        mode = "numeric"
    elif iso_dates.any():
        if not iso_dates.all():
            raise ValueError("Do not mix ISO dates with other visit labels.")
        try:
            work["time_sort"] = labels.map(lambda value: float(date.fromisoformat(value).toordinal()))
        except ValueError as exc:
            raise ValueError("Invalid ISO visit date.") from exc
        mode = "date"
    else:
        if labels.str.match(r"^\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}(?:T|\s|$)").any():
            raise ValueError("Ambiguous visit dates are unsupported; use YYYY-MM-DD.")
        # Each patient's recorded order is an ordinal visit coordinate, not elapsed time.
        work["time_sort"] = work.groupby("patient_id", sort=False).cumcount().astype(float)
        mode = "categorical"
    if work.duplicated(["patient_id", "time_label"]).any() or (
        mode != "categorical" and work.duplicated(["patient_id", "time_sort"]).any()
    ):
        raise ValueError("Duplicate or conflicting within-patient visit times.")
    work["time_mode"] = mode
    return work.sort_values(["patient_id", "time_sort", "recorded_order"], kind="stable").reset_index(drop=True), mode


def _load_longitudinal_variants(
    path: Path, *, sample_col: str | None, gene_col: str | None, vaf_col: str | None,
) -> pd.DataFrame:
    files = [path] if path.is_file() else sorted(
        item for item in path.iterdir() if item.is_file() and not item.name.startswith("._")
        and item.name.lower().endswith((".vcf", ".vcf.gz", ".maf", ".maf.gz", ".tsv", ".tsv.gz", ".csv", ".csv.gz", ".maf.tsv", ".maf.tsv.gz", ".parquet"))
    )
    if not files:
        raise ValueError("No supported longitudinal variant files.")
    frames = []
    for item in files:
        if item.name.lower().endswith((".vcf", ".vcf.gz")):
            # Preserve missing FORMAT measurements as rows, rather than deleting their visit.
            rows, samples = [], []
            with _open_text(item) as handle:
                for line in handle:
                    if line.startswith("#CHROM"):
                        samples = line.rstrip("\r\n").split("\t")[9:]
                    elif line.strip() and not line.startswith("#"):
                        parts = line.rstrip("\r\n").split("\t")
                        if len(parts) < 10 or not samples or len(parts[9:]) != len(samples):
                            raise ValueError("Longitudinal VCF requires explicit sample columns and complete records.")
                        keys = parts[8].split(":")
                        for sid, blob in zip(samples, parts[9:]):
                            fields = dict(zip(keys, blob.split(":")))
                            value = fields.get("AF", "")
                            if "," in parts[4] or "," in value:
                                raise ValueError("Longitudinal VCF requires unambiguous biallelic, sample-specific VAF.")
                            if value in {"", "."} and fields.get("AD", "") not in {"", "."}:
                                try:
                                    ref, alt = map(float, fields["AD"].split(",")[:2])
                                    value = str(alt / (ref + alt)) if ref >= 0 and alt >= 0 and ref + alt > 0 else ""
                                except ValueError:
                                    value = ""
                            rows.append({"sample_id": sid, "gene": _extract_info_value(parts[7], "GENE"),
                                         "chrom": parts[0], "pos": parts[1], "ref": parts[3], "alt": parts[4],
                                         "raw_vaf": value})
            work = pd.DataFrame(rows, columns=["sample_id", "gene", "chrom", "pos", "ref", "alt", "raw_vaf"])
        else:
            df = _read_longitudinal_table(item)
            sid = sample_col if sample_col and sample_col in df else _guess_column(df, (
                "sample_id", "Tumor_Sample_Barcode", "tumor_sample_barcode", "blood_sample_id", "Sample"))
            if sid is None:
                raise ValueError("Longitudinal variant rows require explicit sample IDs.")
            value_col = vaf_col if vaf_col and vaf_col in df else _guess_column(df, (
                "vaf", "VAF", "tumor_vaf", "AF", "tumor_AF", "i_TumorVAF_WU", "TumorVAF"))
            work = df.copy()
            if "sample_id" in df and sid != "sample_id" and not df[sid].map(_longitudinal_text).equals(df["sample_id"].map(_longitudinal_text)):
                raise ValueError("Conflicting variant sample ID columns.")
            work["sample_id"] = df[sid]
            if value_col is not None:
                work["raw_vaf"] = df[value_col]
            else:
                ref_col = _guess_column(df, ("t_ref_count", "ref_count", "refCount"))
                alt_col = _guess_column(df, ("t_alt_count", "alt_count", "altCount"))
                if not ref_col or not alt_col:
                    raise ValueError("Could not resolve longitudinal VAF or allele counts.")
                ref, alt = pd.to_numeric(df[ref_col], errors="coerce"), pd.to_numeric(df[alt_col], errors="coerce")
                work["raw_vaf"] = (alt / (ref + alt)).where((ref >= 0) & (alt >= 0) & (ref + alt > 0))
            name_col = gene_col if gene_col and gene_col in df else _guess_column(df, ("Hugo_Symbol", "gene", "Gene", "SYMBOL", "gene_symbol"))
            if name_col is not None:
                work["gene"] = df[name_col]
        work["sample_id"] = work["sample_id"].map(lambda value: _longitudinal_identity(value, "variant sample ID"))
        raw = work["raw_vaf"].map(_longitudinal_text)
        numbers = pd.to_numeric(raw, errors="coerce")
        valid = np.isfinite(numbers.to_numpy(dtype=float)) & numbers.between(0, 1).to_numpy()
        work["vaf"] = numbers.where(valid)
        work["vaf_row_status"] = np.where(valid, "measured", np.where(raw.isin(["", "."]), "missing_vaf", "invalid_vaf"))
        frames.append(work)
    return pd.concat(frames, ignore_index=True, sort=False)


def _longitudinal_availability(row: pd.Series) -> str:
    def status(column: str) -> str:
        return re.sub(r"[\s_-]+", " ", _longitudinal_text(row.get(column)).casefold())
    states = {status(column) for column in ("visit_status", "qc_status", "detection_status")}
    if states.intersection({"qc fail", "qc failed", "qc failure", "failed qc", "fail qc", "quality control failed"}) or status("qc_status") in {"fail", "failed", "failure", "rejected", "invalid", "not passed"}:
        return "qc_failed"
    if states.intersection({"not collected", "notcollected", "uncollected", "no sample", "missed"}):
        return "not_collected"
    if states.intersection({"unevaluable", "not evaluable", "not evaluated", "unassessable"}):
        return "unevaluable"
    if states.intersection({"unmeasured", "not measured", "not assayed", "missing", "unavailable"}):
        return "unmeasured"
    if not row["n_variant_rows"]:
        return "no_variant_rows"
    return "observed" if row["n_variants"] else "no_usable_vaf"


def _segment_longitudinal_visits(visits: pd.DataFrame) -> pd.DataFrame:
    work = visits.copy()
    for column in ("median_vaf", "mean_vaf", "max_vaf"):
        work[column] = work[f"measured_{column}"].where(work["availability"].eq("observed"))
    work["segment_id"] = pd.Series(pd.NA, index=work.index, dtype="string")
    work["break_before_reason"] = ""
    work["assay_transition"] = False
    for patient, part in work.groupby("patient_id", sort=False):
        previous, segment = None, 0
        for idx, row in part.iterrows():
            changes = []
            if previous is not None:
                for column in ("assay_version", "detection_threshold"):
                    if _longitudinal_text(row.get(column)) != _longitudinal_text(previous.get(column)):
                        changes.append(f"{column}_change")
            work.at[idx, "assay_transition"] = bool(changes)
            if row["availability"] != "observed":
                work.at[idx, "break_before_reason"] = row["availability"]
            else:
                reasons = changes[:]
                if previous is None:
                    reasons.insert(0, "first_observation")
                elif previous["availability"] != "observed":
                    reasons.insert(0, "after_unavailable_visit")
                if reasons:
                    segment += 1
                work.at[idx, "segment_id"] = f"{patient}:segment_{segment}"
                work.at[idx, "break_before_reason"] = ";".join(reasons)
            previous = row
    return work


@scientific_plot
def plot_longitudinal_vaf_trajectory(
    *,
    variant_input: str | Path,
    sample_time_table: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    time_sample_col: str = "sample_id",
    time_value_col: str = "timepoint",
    time_patient_col: str | None = "patient_id",
    variant_sample_col: str | None = None,
    variant_gene_col: str | None = None,
    variant_vaf_col: str | None = None,
    max_patients: int = 24,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA longitudinal variant output dir", must_exist=False)
    variant_path = _to_data_path(variant_input, path_kind="variant input", must_exist=True)
    time_path = _to_data_path(sample_time_table, path_kind="sample time table", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    label_map = {}
    if labels_path is not None:
        label_df = _read_longitudinal_table(labels_path)
        if sample_id_col not in label_df or label_col not in label_df:
            raise ValueError("Longitudinal labels table must contain its declared sample and label columns.")
        identifiers = label_df[sample_id_col].map(lambda value: _longitudinal_identity(value, "label sample ID"))
        if identifiers.duplicated().any():
            raise ValueError("Duplicate or conflicting label sample IDs.")
        label_map = dict(zip(identifiers, label_df[label_col].map(_longitudinal_text)))

    variants = _load_longitudinal_variants(
        variant_path, sample_col=variant_sample_col, gene_col=variant_gene_col, vaf_col=variant_vaf_col,
    )
    time_df, time_mode = _load_longitudinal_visits(
        time_path,
        sample_col=time_sample_col,
        time_col=time_value_col,
        patient_col=time_patient_col,
    )
    if not variants["sample_id"].isin(time_df["sample_id"]).all():
        raise ValueError("Variant sample IDs without declared patient visits are unsupported.")
    for patient_column in dict.fromkeys(column for column in ("patient_id", time_patient_col) if column):
        if patient_column not in variants:
            continue
        expected = time_df.set_index("sample_id")["patient_id"]
        declared = variants[patient_column].map(_longitudinal_text).ne("")
        actual = variants.loc[declared, patient_column].map(lambda value: _longitudinal_identity(value, "variant patient ID"))
        if not actual.eq(variants.loc[declared, "sample_id"].map(expected)).all():
            raise ValueError("Conflicting variant and visit patient IDs.")
    if time_value_col in variants.columns:
        expected_time = time_df.set_index("sample_id")["time_label"]
        declared_time = variants[time_value_col].map(_longitudinal_text).ne("")
        actual_time = variants.loc[declared_time, time_value_col].map(_longitudinal_text)
        expected_time = variants.loc[declared_time, "sample_id"].map(expected_time)
        if time_mode == "numeric":
            actual_time, expected_time = pd.to_numeric(actual_time, errors="coerce"), pd.to_numeric(expected_time)
        if not actual_time.eq(expected_time).all():
            raise ValueError("Conflicting variant and declared visit times.")
    measured = (
        variants.groupby("sample_id", as_index=False)
        .agg(
            n_variants=("vaf", "count"),
            measured_median_vaf=("vaf", "median"),
            measured_mean_vaf=("vaf", "mean"),
            measured_max_vaf=("vaf", "max"),
            n_variant_rows=("vaf_row_status", "size"),
            n_invalid_vaf_rows=("vaf_row_status", lambda values: int(values.eq("invalid_vaf").sum())),
            n_missing_vaf_rows=("vaf_row_status", lambda values: int(values.eq("missing_vaf").sum())),
        )
    )
    sample_summary = time_df.merge(measured, on="sample_id", how="left", validate="one_to_one")
    for column in ("n_variants", "n_variant_rows", "n_invalid_vaf_rows", "n_missing_vaf_rows"):
        sample_summary[column] = sample_summary[column].fillna(0).astype(int)
    sample_summary["availability"] = sample_summary.apply(_longitudinal_availability, axis=1)
    sample_summary = _segment_longitudinal_visits(sample_summary)
    sample_summary["label"] = sample_summary["sample_id"].map(lambda sid: label_map.get(str(sid), "Unknown"))
    patient_counts = sample_summary.groupby("patient_id", sort=False).size()
    if patient_counts.lt(2).any():
        raise ValueError("Every longitudinal patient requires >=2 declared visits.")
    if not sample_summary["availability"].eq("observed").any():
        raise ValueError("No usable observed VAF data after visit/QC masking.")
    if isinstance(max_patients, bool) or int(max_patients) != max_patients or max_patients < 1:
        raise ValueError("max_patients must be a positive integer.")
    keep_patients = patient_counts.index.astype(str).tolist()[:int(max_patients)]
    plot_df = sample_summary[sample_summary["patient_id"].astype(str).isin(keep_patients)].copy()
    if not plot_df["availability"].eq("observed").any():
        raise ValueError("The selected patient display limit contains no usable observed VAF.")
    fig, axes = plt.subplots(3, 1, figsize=(12, 8.4 + 0.21 * len(keep_patients)), sharex=True,
                             gridspec_kw={"height_ratios": [2.2, 2.2, max(1.2, 0.24 * len(keep_patients))]})
    styles = group_styles(keep_patients)
    for patient in keep_patients:
        style = styles[str(patient)]
        part = plot_df[plot_df["patient_id"].eq(patient)]
        for axis, column in zip(axes[:2], ("median_vaf", "max_vaf")):
            for _, segment in part.dropna(subset=["segment_id"]).groupby("segment_id", sort=False):
                line, = axis.plot(segment["time_sort"], segment[column], marker=style["marker"],
                                  color=style["color"], linestyle=style["linestyle"],
                                  linewidth=1.5, markersize=4.5, clip_on=False)
                line.set_gid(str(segment["segment_id"].iloc[0]))
            axis.plot([], [], color=style["color"], marker=style["marker"],
                      linestyle=style["linestyle"], label=wrap_label(patient, width=22))
            axis.set_ylim(bottom=0)
    axes[0].legend(title="Declared patient", fontsize=11, title_fontsize=11, ncol=min(4, len(keep_patients)), loc="upper right")
    axes[0].set_ylabel("median VAF")
    axes[0].set_title("Longitudinal median VAF of available variant rows")
    axes[1].set_ylabel("max VAF")
    axes[1].set_title("Longitudinal maximum VAF of available variant rows")
    status_styles = {
        "observed": ("#26756b", "o", "Observed VAF"), "qc_failed": ("#bd433b", "X", "Reported QC failure"),
        "not_collected": ("#8863a2", "s", "Reported not collected"), "unevaluable": ("#cb8730", "D", "Reported unevaluable"),
        "unmeasured": ("#697886", "v", "Reported unmeasured"), "no_variant_rows": ("#858585", "x", "No variant rows supplied"),
        "no_usable_vaf": ("#aa6b50", "^", "No usable VAF in supplied rows"),
    }
    for y, patient in enumerate(keep_patients):
        part = plot_df[plot_df["patient_id"].eq(patient)]
        axes[2].plot(part["time_sort"], [y] * len(part), color="#d6d6d6", linewidth=0.7, zorder=1)
        for state, (color, marker, _) in status_styles.items():
            selected = part[part["availability"].eq(state)]
            axes[2].scatter(selected["time_sort"], [y] * len(selected), color=color, marker=marker, s=55, zorder=3)
        transitions = part[part["assay_transition"]]
        axes[2].scatter(transitions["time_sort"], [y + 0.22] * len(transitions), marker="|", color="#333333", s=70)
    present_states = set(plot_df["availability"])
    for state, (color, marker, label) in status_styles.items():
        if state in present_states:
            axes[2].scatter([], [], color=color, marker=marker, s=40, label=label)
    if plot_df["assay_transition"].any():
        axes[2].scatter([], [], marker="|", color="#333333", s=70, label="Assay/threshold change")
    axes[2].set_yticks(range(len(keep_patients)), keep_patients)
    axes[2].set_ylim(-0.6, len(keep_patients) - 0.35)
    axes[2].set_title("Declared visits and measurement availability")
    axes[2].set_ylabel("patient")
    status_legend = axes[2].legend(loc="lower left", bbox_to_anchor=(0.06, 0.105),
                                   bbox_transform=fig.transFigure, ncol=3, fontsize=11)
    status_legend.set_in_layout(False)
    if time_mode == "categorical":
        ticks = sorted(plot_df["time_sort"].unique())
        tick_labels = []
        for position in ticks:
            names = list(dict.fromkeys(plot_df.loc[plot_df["time_sort"].eq(position), "time_label"]))
            tick_labels.append(names[0] if len(names) == 1 else f"Recorded visit {int(position) + 1}")
        axes[2].set_xticks(ticks, tick_labels, rotation=30 if len(ticks) > 8 else 0)
        axes[2].set_xlabel("Recorded visit order (ordinal, not elapsed time); original labels retained in CSV")
    elif time_mode == "date":
        ticks = sorted(plot_df["time_sort"].unique())
        if len(ticks) > 16:
            ticks = ticks[::math.ceil(len(ticks) / 16)]
        axes[2].set_xticks(ticks, [date.fromordinal(int(value)).isoformat() for value in ticks], rotation=30)
        axes[2].set_xlabel("Declared visit date (ISO calendar date)")
    else:
        axes[2].set_xlabel(f"Declared numeric {time_value_col} (units not inferred)")
    caption = (
        "Gaps and assay/threshold changes break VAF lines. Missing results are never zero-filled.\n"
        "Statuses are reported metadata, not clinical truth. A measured zero does not establish MRD negativity.\n"
        "Variant sets may differ between visits; summaries are descriptive, not matched-clone trajectories."
    )
    fig.text(0.08, 0.02, caption, fontsize=12, va="bottom", color="#444444")
    fig.tight_layout(rect=(0, 0.23, 1, 1), h_pad=1.5)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_csv = out_dir / "cfdna_raw_variants__longitudinal_summary.csv"
    sample_summary.to_csv(summary_csv, index=False)
    rows_csv = out_dir / "cfdna_raw_variants__longitudinal_vaf_rows.csv"
    variants.to_csv(rows_csv, index=False)
    audit_path = out_dir / "cfdna_raw_variants__longitudinal_availability.json"
    audit = {"time_mode": time_mode, "n_declared_visits": len(sample_summary),
             "n_observed_visits": int(sample_summary["availability"].eq("observed").sum()),
             "availability_counts": {str(key): int(value) for key, value in sample_summary["availability"].value_counts().items()},
             "n_patients_omitted_by_display_limit": len(patient_counts) - len(keep_patients),
             "interpretation_limits": caption.split("\n"),
             "optional_metadata_columns": [column for column in time_df if column not in {
                 "sample_id", "patient_id", "time_label", "time_sort", "recorded_order", "time_mode", time_sample_col, time_value_col, time_patient_col}]}
    audit_path.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    fig_path = out_dir / "cfdna_raw_variants__longitudinal_vaf_trajectory.png"
    save_figure(fig, fig_path, dpi=160)
    plt.close(fig)

    return {
        "module": "longitudinal_vaf_trajectory",
        "n_samples": int(sample_summary.shape[0]),
        "n_patients_plotted": int(len(keep_patients)),
        "n_observed_visits": audit["n_observed_visits"],
        "time_mode": time_mode,
        "summary_csv": str(summary_csv),
        "vaf_rows_csv": str(rows_csv),
        "availability_audit_json": str(audit_path),
        "trajectory_figure": str(fig_path),
    }


@scientific_plot
def plot_arm_level_burden(
    *,
    cnv_dir: str | Path,
    arm_annotation_table: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    arm_chrom_col: str = "chrom",
    arm_start_col: str = "start",
    arm_end_col: str = "end",
    arm_label_col: str = "arm",
    max_samples: int = 48,
    max_arms: int = 30,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA arm-level CNV output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    cnv_path = _to_data_path(cnv_dir, path_kind="cnv dir", must_exist=True)
    arm_path = _to_data_path(arm_annotation_table, path_kind="arm annotation table", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    signal_tables = _load_cnv_signal_tables(cnv_path, max_samples=max_samples)
    arm_df = _load_interval_annotation_table(
        arm_path,
        chrom_col=arm_chrom_col,
        start_col=arm_start_col,
        end_col=arm_end_col,
        name_col=arm_label_col,
        path_kind="arm annotation table",
    )
    summary_df = _summarize_signal_over_annotations(signal_tables, arm_df)
    summary_df["label"] = summary_df["sample_id"].map(lambda sid: label_map.get(str(sid), "Unknown"))
    summary_csv = out_dir / "cfdna_raw_cnv__arm_level_summary.csv"
    summary_df.to_csv(summary_csv, index=False)

    matrix = summary_df.pivot(index="sample_id", columns="region_name", values="mean_signal").fillna(0.0)
    top_arms = matrix.var(axis=0).sort_values(ascending=False).head(max(1, int(max_arms))).index.astype(str).tolist()
    matrix = matrix.loc[:, top_arms]
    matrix_csv = out_dir / "cfdna_raw_cnv__arm_level_matrix.csv"
    matrix.to_csv(matrix_csv)

    fig_heat = out_dir / "cfdna_raw_cnv__arm_level_heatmap.png"
    plt.figure(figsize=(12, max(4, 0.28 * matrix.shape[0] + 2)))
    _heatmap(matrix, cmap=DIVERGING_CMAP, center=0.0, cbar_kws={"label": "mean arm-level signal"})
    plt.xlabel("chromosome arm")
    plt.ylabel("sample_id")
    plt.title("cfDNA arm-level CNV burden heatmap")
    plt.tight_layout()
    save_figure(plt.gcf(), fig_heat)
    plt.close()

    grouped = (
        summary_df[summary_df["region_name"].isin(top_arms)]
        .groupby(["label", "region_name"], as_index=False)["mean_abs_signal"]
        .mean(numeric_only=True)
    )
    grouped_csv = out_dir / "cfdna_raw_cnv__arm_level_grouped_summary.csv"
    grouped.to_csv(grouped_csv, index=False)

    fig_bar = out_dir / "cfdna_raw_cnv__arm_level_grouped_barplot.png"
    plt.figure(figsize=(12, 5))
    styles = group_styles(grouped["label"].astype(str))
    hue_order = list(pd.unique(grouped["label"].astype(str)))
    ax = sns.barplot(data=grouped, x="region_name", y="mean_abs_signal", hue="label",
                     hue_order=hue_order, palette={label: style["color"] for label, style in styles.items()})
    for label, container in zip(hue_order, ax.containers):
        for patch in container:
            patch.set_hatch(_group_hatch(styles[label]))
            patch.set_edgecolor("white")
            patch.set_linewidth(0.5)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(facecolor=styles[label]["color"], edgecolor="white",
                             hatch=_group_hatch(styles[label]), label=wrap_label(label)) for label in hue_order],
              title="Label")
    plt.xticks(rotation=60, ha="right")
    plt.xlabel("chromosome arm")
    plt.ylabel("mean absolute signal")
    plt.title("cfDNA arm-level CNV burden by label")
    plt.tight_layout()
    save_figure(plt.gcf(), fig_bar)
    plt.close()

    return {
        "module": "arm_level_burden",
        "n_samples": int(matrix.shape[0]),
        "n_arms": int(len(top_arms)),
        "summary_csv": str(summary_csv),
        "matrix_csv": str(matrix_csv),
        "heatmap_figure": str(fig_heat),
        "grouped_summary_csv": str(grouped_csv),
        "grouped_barplot_figure": str(fig_bar),
    }


@scientific_plot
def plot_end_motif_heatmap(
    *,
    end_motif_table: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    motif_sample_col: str = "sample_id",
    motif_col: str = "motif",
    motif_value_col: str = "count",
    max_motifs: int = 32,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA end motif output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    motif_path = _to_data_path(end_motif_table, path_kind="end motif table", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    df = _read_table(motif_path)
    sample_col = motif_sample_col if motif_sample_col in df.columns else _guess_column(df, ("sample_id", "Sample", "sample"))
    motif_name_col = motif_col if motif_col in df.columns else _guess_column(df, ("motif", "kmer", "end_motif"))
    value_col = motif_value_col if motif_value_col in df.columns else _guess_column(df, ("count", "fraction", "proportion", "freq", "value"))
    if sample_col is None or motif_name_col is None or value_col is None:
        raise ValueError(
            "end_motif_table must contain sample, motif, and value columns. "
            f"Resolved: sample={sample_col}, motif={motif_name_col}, value={value_col}"
        )
    work = df.loc[:, [sample_col, motif_name_col, value_col]].copy()
    work[sample_col] = work[sample_col].astype(str)
    work[motif_name_col] = work[motif_name_col].astype(str)
    work[value_col] = pd.to_numeric(work[value_col], errors="coerce")
    work = work.dropna(subset=[sample_col, motif_name_col, value_col])
    if work.empty:
        raise ValueError(f"No usable motif rows in: {motif_path}")

    matrix = work.pivot_table(index=sample_col, columns=motif_name_col, values=value_col, aggfunc="sum", fill_value=0.0)
    matrix = matrix.div(np.maximum(matrix.sum(axis=1), 1e-8), axis=0)
    top_motifs = matrix.var(axis=0).sort_values(ascending=False).head(max(1, int(max_motifs))).index.astype(str).tolist()
    matrix = matrix.loc[:, top_motifs]
    matrix_csv = out_dir / "cfdna_raw_end_motifs__sample_matrix.csv"
    matrix.to_csv(matrix_csv)

    fig_path = out_dir / "cfdna_raw_end_motifs__sample_heatmap.png"
    plt.figure(figsize=(12, max(4, 0.25 * matrix.shape[0] + 2)))
    _heatmap(matrix, cmap=SEQUENTIAL_CMAP, cbar_kws={"label": "normalized motif fraction"})
    plt.xlabel("end motif")
    plt.ylabel("sample_id")
    plt.title("cfDNA fragment end-motif heatmap")
    plt.tight_layout()
    save_figure(plt.gcf(), fig_path)
    plt.close()

    label_matrix_csv = None
    label_heatmap_fig = None
    labels = [label_map.get(str(sid), "Unknown") for sid in matrix.index.astype(str).tolist()]
    label_df = matrix.copy()
    label_df.insert(0, "label", labels)
    grouped = label_df.groupby("label", as_index=True).mean(numeric_only=True)
    if not grouped.empty:
        label_matrix_csv = out_dir / "cfdna_raw_end_motifs__label_matrix.csv"
        grouped.to_csv(label_matrix_csv)
        label_heatmap_fig = out_dir / "cfdna_raw_end_motifs__label_heatmap.png"
        plt.figure(figsize=(12, max(3, 0.35 * grouped.shape[0] + 1.5)))
        _heatmap(grouped, cmap=SEQUENTIAL_CMAP, cbar_kws={"label": "mean normalized motif fraction"})
        plt.xlabel("end motif")
        plt.ylabel("label")
        plt.title("cfDNA fragment end motifs by label")
        plt.tight_layout()
        save_figure(plt.gcf(), label_heatmap_fig)
        plt.close()

    return {
        "module": "end_motif_heatmap",
        "n_samples": int(matrix.shape[0]),
        "n_motifs": int(matrix.shape[1]),
        "sample_matrix_csv": str(matrix_csv),
        "sample_heatmap_figure": str(fig_path),
        "label_matrix_csv": str(label_matrix_csv) if label_matrix_csv else None,
        "label_heatmap_figure": str(label_heatmap_fig) if label_heatmap_fig else None,
    }


@scientific_plot
def plot_browser_locus_snapshots(
    *,
    output_dir: str | Path,
    loci_table: str | Path,
    cnv_dir: str | Path | None = None,
    coverage_input: str | Path | None = None,
    coverage_format: str | None = None,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    locus_id_col: str = "locus_id",
    locus_chrom_col: str = "chrom",
    locus_start_col: str = "start",
    locus_end_col: str = "end",
    max_samples: int = 8,
    max_loci: int = 6,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA browser locus snapshot output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    loci_path = _to_data_path(loci_table, path_kind="loci table", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    if cnv_dir is not None:
        signal_tables = _load_cnv_signal_tables(_to_data_path(cnv_dir, path_kind="cnv dir", must_exist=True), max_samples=max_samples)
        source = "cnv"
    elif coverage_input is not None and coverage_format is not None:
        signal_tables = _load_coverage_signal_tables(
            _to_data_path(coverage_input, path_kind="coverage input", must_exist=True),
            input_format=coverage_format,
            max_samples=max_samples,
        )
        source = str(coverage_format)
    else:
        raise ValueError("Provide either cnv_dir or both coverage_input and coverage_format for locus snapshots.")

    loci_df = _load_interval_annotation_table(
        loci_path,
        chrom_col=locus_chrom_col,
        start_col=locus_start_col,
        end_col=locus_end_col,
        name_col=locus_id_col,
        path_kind="loci table",
    ).head(max(1, int(max_loci)))

    extracted_rows: list[dict[str, Any]] = []
    styles = group_styles([str(sample_id) for sample_id in signal_tables])
    fig, axes = plt.subplots(len(loci_df), 1, figsize=(11, max(3, 2.8 * len(loci_df))), sharex=False)
    axes_arr = np.atleast_1d(axes).reshape(-1)
    for ax, locus in zip(axes_arr, loci_df.itertuples(index=False), strict=False):
        has_signal = False
        for sample_id, signal_df in signal_tables.items():
            part = signal_df[signal_df["chrom"].astype(str) == str(locus.chrom)].copy()
            if part.empty:
                continue
            overlap = np.minimum(part["end"].to_numpy(dtype=np.float64), float(locus.end)) - np.maximum(
                part["start"].to_numpy(dtype=np.float64), float(locus.start)
            )
            keep = overlap > 0
            if not np.any(keep):
                continue
            keep_df = part.loc[keep, :].copy()
            keep_df["relative_mid"] = ((np.maximum(keep_df["start"], float(locus.start)) + np.minimum(keep_df["end"], float(locus.end))) / 2.0) - float(locus.start)
            keep_df = keep_df.sort_values("relative_mid")
            label = label_map.get(str(sample_id), "Unknown")
            style = styles[str(sample_id)]
            ax.plot(keep_df["relative_mid"], keep_df["signal"], marker=style["marker"], linewidth=1.2,
                    color=style["color"], linestyle=style["linestyle"], markersize=4,
                    label=wrap_label(f"{sample_id} | {label}", width=30))
            has_signal = True
            for row in keep_df.itertuples(index=False):
                extracted_rows.append(
                    {
                        "locus_id": str(locus.name),
                        "sample_id": str(sample_id),
                        "label": label,
                        "chrom": str(locus.chrom),
                        "locus_start": float(locus.start),
                        "locus_end": float(locus.end),
                        "relative_mid": float(row.relative_mid),
                        "signal": float(row.signal),
                    }
                )
        if not has_signal:
            ax.text(0.5, 0.5, "no overlapping signal", transform=ax.transAxes, ha="center", va="center")
        ax.set_title(f"{locus.name} ({locus.chrom}:{int(locus.start)}-{int(locus.end)})")
        ax.set_xlabel("relative position within locus")
        ax.set_ylabel("signal")
        if has_signal and len(signal_tables) <= 8:
            ax.legend(loc="best", fontsize=9.5)
    fig.suptitle(f"cfDNA browser-style locus snapshots ({source})", y=0.995)
    fig.tight_layout()
    fig_path = out_dir / "cfdna_raw_browser_tracks__locus_snapshots.png"
    save_figure(plt.gcf(), fig_path)
    plt.close(fig)

    extracted_csv = out_dir / "cfdna_raw_browser_tracks__locus_rows.csv"
    pd.DataFrame(extracted_rows).to_csv(extracted_csv, index=False)

    return {
        "module": "browser_locus_snapshots",
        "source": source,
        "n_loci": int(loci_df.shape[0]),
        "n_samples": int(len(signal_tables)),
        "locus_rows_csv": str(extracted_csv),
        "snapshot_figure": str(fig_path),
    }


@scientific_plot
def plot_timeline_aligned_signal_heatmap(
    *,
    output_dir: str | Path,
    sample_time_table: str | Path,
    cnv_dir: str | Path | None = None,
    coverage_input: str | Path | None = None,
    coverage_format: str | None = None,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    time_sample_col: str = "sample_id",
    time_value_col: str = "timepoint",
    time_patient_col: str | None = "patient_id",
    target_bins: int = 256,
    max_samples: int = 64,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA timeline heatmap output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    time_path = _to_data_path(sample_time_table, path_kind="sample time table", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)
    time_df = _load_sample_time_table(
        time_path,
        sample_col=time_sample_col,
        time_col=time_value_col,
        patient_col=time_patient_col,
    )

    if cnv_dir is not None:
        matrix_df, _ = _sample_bin_matrix_from_cnv_dir(
            _to_data_path(cnv_dir, path_kind="cnv dir", must_exist=True),
            max_samples=max_samples,
            target_bins=target_bins,
        )
        source = "cnv"
    elif coverage_input is not None and coverage_format is not None:
        matrix_df, _ = _sample_bin_matrix_from_coverage_input(
            _to_data_path(coverage_input, path_kind="coverage input", must_exist=True),
            input_format=coverage_format,
            max_samples=max_samples,
            target_bins=target_bins,
        )
        source = str(coverage_format)
    else:
        raise ValueError("Provide either cnv_dir or both coverage_input and coverage_format for timeline heatmaps.")

    meta = time_df[time_df["sample_id"].astype(str).isin(matrix_df.index.astype(str))].copy()
    if meta.empty:
        raise ValueError("No overlapping sample_ids between sample_time_table and the supplied signal inputs.")
    meta["label"] = meta["sample_id"].map(lambda sid: label_map.get(str(sid), "Unknown"))
    meta = meta.sort_values(["patient_id", "time_sort", "sample_id"]).reset_index(drop=True)
    matrix_sorted = matrix_df.loc[meta["sample_id"].tolist(), :].copy()

    meta_csv = out_dir / "cfdna_raw_timeline__sample_order.csv"
    meta.to_csv(meta_csv, index=False)
    matrix_csv = out_dir / "cfdna_raw_timeline__heatmap_matrix.csv"
    matrix_sorted.to_csv(matrix_csv)

    fig_path = out_dir / "cfdna_raw_timeline__signal_heatmap.png"
    plt.figure(figsize=(12, max(4, 0.25 * matrix_sorted.shape[0] + 2)))
    ylabels = [
        f"{row.patient_id} | {row.time_label} | {row.sample_id} | {row.label}"
        for row in meta.itertuples(index=False)
    ]
    _heatmap(matrix_sorted, cmap=DIVERGING_CMAP, center=0.0, yticklabels=ylabels, cbar_kws={"label": "normalized signal"})
    plt.xlabel("normalized genome-wide bin index")
    plt.ylabel("patient | time | sample | label")
    plt.title(f"cfDNA timeline-aligned raw-signal heatmap ({source})")
    plt.tight_layout()
    save_figure(plt.gcf(), fig_path)
    plt.close()

    return {
        "module": "timeline_aligned_signal_heatmap",
        "source": source,
        "n_samples": int(matrix_sorted.shape[0]),
        "sample_order_csv": str(meta_csv),
        "matrix_csv": str(matrix_csv),
        "heatmap_figure": str(fig_path),
    }


def run_cfdna_raw_signal_suite(
    *,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    labels_sample_col: str = "sample_id",
    labels_label_col: str = "her2_status",
    frag_dir: str | Path | None = None,
    cnv_dir: str | Path | None = None,
    coverage_input: str | Path | None = None,
    coverage_format: str | None = None,
    region_signal_table: str | Path | None = None,
    region_sample_col: str = "sample_id",
    region_position_col: str = "relative_position",
    region_signal_col: str = "signal",
    region_group_col: str | None = "region_group",
    region_id_col: str | None = "region_id",
    variant_input: str | Path | None = None,
    variant_sample_col: str | None = None,
    variant_gene_col: str | None = None,
    variant_vaf_col: str | None = None,
    sample_time_table: str | Path | None = None,
    time_sample_col: str = "sample_id",
    time_value_col: str = "timepoint",
    time_patient_col: str | None = "patient_id",
    arm_annotation_table: str | Path | None = None,
    arm_chrom_col: str = "chrom",
    arm_start_col: str = "start",
    arm_end_col: str = "end",
    arm_label_col: str = "arm",
    end_motif_table: str | Path | None = None,
    motif_sample_col: str = "sample_id",
    motif_col: str = "motif",
    motif_value_col: str = "count",
    loci_table: str | Path | None = None,
    locus_id_col: str = "locus_id",
    locus_chrom_col: str = "chrom",
    locus_start_col: str = "start",
    locus_end_col: str = "end",
    browser_track_inputs: list[str | Path] | None = None,
    browser_track_genome: str = "hg38",
    browser_track_url_base: str | None = None,
    interval_inputs: str | Path | None = None,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw-signal output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)

    summary: dict[str, Any] = {
        "output_dir": str(out_dir),
        "modules": {},
        "implemented_stages": {
            "stage_1": [
                "fragment-length distributions",
                "genome-wide signal profiles",
                "sample-by-bin heatmaps",
                "region metaprofiles",
                "variant VAF distributions",
                "browser-track bundle export",
            ],
            "stage_2": [
                "region-centered raw signal heatmaps",
                "longitudinal VAF trajectories",
                "arm-level CNV burden plots",
            ],
            "stage_3": [
                "fragment end-motif heatmaps",
                "browser locus snapshots",
                "timeline-aligned raw-signal heatmaps",
            ],
        },
    }

    if frag_dir is not None:
        summary["modules"]["fragment_raw"] = plot_fragment_size_distribution(
            frag_dir=frag_dir,
            output_dir=out_dir / "fragmentomics",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
        )

    if cnv_dir is not None or (coverage_input is not None and coverage_format is not None):
        common_signal_kwargs = {
            "cnv_dir": cnv_dir,
            "coverage_input": coverage_input,
            "coverage_format": coverage_format,
            "labels_table": labels_table,
            "sample_id_col": labels_sample_col,
            "label_col": labels_label_col,
        }
        summary["modules"]["genomewide_signal_profile"] = plot_genomewide_signal_profile(
            output_dir=out_dir / "genomewide_profiles",
            **common_signal_kwargs,
        )
        summary["modules"]["sample_bin_heatmap"] = plot_sample_bin_heatmap(
            output_dir=out_dir / "sample_bin_heatmaps",
            **common_signal_kwargs,
        )

    if region_signal_table is not None:
        summary["modules"]["region_metaprofile"] = plot_region_metaprofile(
            region_signal_table=region_signal_table,
            output_dir=out_dir / "regions",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            region_sample_col=region_sample_col,
            region_position_col=region_position_col,
            region_signal_col=region_signal_col,
            region_group_col=region_group_col,
        )
        summary["modules"]["region_signal_heatmap"] = plot_region_signal_heatmap(
            region_signal_table=region_signal_table,
            output_dir=out_dir / "regions_heatmap",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            region_sample_col=region_sample_col,
            region_position_col=region_position_col,
            region_signal_col=region_signal_col,
            region_group_col=region_group_col,
            region_id_col=region_id_col,
        )

    if variant_input is not None:
        summary["modules"]["variant_vaf_distribution"] = plot_vaf_distribution(
            variant_input=variant_input,
            output_dir=out_dir / "variants",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            variant_sample_col=variant_sample_col,
            variant_gene_col=variant_gene_col,
            variant_vaf_col=variant_vaf_col,
        )
        if sample_time_table is not None:
            summary["modules"]["longitudinal_vaf_trajectory"] = plot_longitudinal_vaf_trajectory(
                variant_input=variant_input,
                sample_time_table=sample_time_table,
                output_dir=out_dir / "variants_longitudinal",
                labels_table=labels_table,
                sample_id_col=labels_sample_col,
                label_col=labels_label_col,
                time_sample_col=time_sample_col,
                time_value_col=time_value_col,
                time_patient_col=time_patient_col,
                variant_sample_col=variant_sample_col,
                variant_gene_col=variant_gene_col,
                variant_vaf_col=variant_vaf_col,
            )

    if cnv_dir is not None and arm_annotation_table is not None:
        summary["modules"]["arm_level_burden"] = plot_arm_level_burden(
            cnv_dir=cnv_dir,
            arm_annotation_table=arm_annotation_table,
            output_dir=out_dir / "arm_level_burden",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            arm_chrom_col=arm_chrom_col,
            arm_start_col=arm_start_col,
            arm_end_col=arm_end_col,
            arm_label_col=arm_label_col,
        )

    if end_motif_table is not None:
        summary["modules"]["end_motif_heatmap"] = plot_end_motif_heatmap(
            end_motif_table=end_motif_table,
            output_dir=out_dir / "end_motifs",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            motif_sample_col=motif_sample_col,
            motif_col=motif_col,
            motif_value_col=motif_value_col,
        )

    if loci_table is not None and (cnv_dir is not None or (coverage_input is not None and coverage_format is not None)):
        summary["modules"]["browser_locus_snapshots"] = plot_browser_locus_snapshots(
            output_dir=out_dir / "browser_locus_snapshots",
            loci_table=loci_table,
            cnv_dir=cnv_dir,
            coverage_input=coverage_input,
            coverage_format=coverage_format,
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            locus_id_col=locus_id_col,
            locus_chrom_col=locus_chrom_col,
            locus_start_col=locus_start_col,
            locus_end_col=locus_end_col,
        )

    if sample_time_table is not None and (cnv_dir is not None or (coverage_input is not None and coverage_format is not None)):
        summary["modules"]["timeline_aligned_signal_heatmap"] = plot_timeline_aligned_signal_heatmap(
            output_dir=out_dir / "timeline_heatmaps",
            sample_time_table=sample_time_table,
            cnv_dir=cnv_dir,
            coverage_input=coverage_input,
            coverage_format=coverage_format,
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            time_sample_col=time_sample_col,
            time_value_col=time_value_col,
            time_patient_col=time_patient_col,
        )

    if browser_track_inputs:
        summary["modules"]["browser_track_bundle"] = export_browser_track_bundle(
            track_inputs=browser_track_inputs,
            output_dir=out_dir / "browser_tracks",
            genome=browser_track_genome,
            url_base=browser_track_url_base,
        )

    if interval_inputs is not None:
        from liquidbiopsy_agent.analysis.interval_qc import analyze_interval_inputs
        summary["modules"]["interval_qc"] = analyze_interval_inputs(
            interval_inputs=interval_inputs, output_dir=out_dir / "interval_qc", plots=True)
    if not summary["modules"]:
        raise ValueError("No supported raw-signal inputs reached a plotting module. No visualization was completed.")

    summary_path = out_dir / "cfdna_raw_signal_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    summary["summary_json"] = str(summary_path)
    return summary

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from liquidbiopsy_agent.visualization.figure_style import (
    DIVERGING_CMAP, MISSING_COLOR, PRIMARY, SECONDARY, SEQUENTIAL_CMAP,
    group_styles, scientific_plot, wrap_label,
)
from liquidbiopsy_agent.visualization.figure_export import save_figure

from liquidbiopsy_agent.utils.storage import resolve_data_path


def _chrom_sort_key(value: Any) -> tuple[int, int | str]:
    text = str(value).strip().lower()
    if text.startswith("chr"):
        text = text[3:]
    if text.isdigit():
        return (0, int(text))
    if text == "x":
        return (1, 23)
    if text == "y":
        return (1, 24)
    if text in {"m", "mt"}:
        return (1, 25)
    return (2, text)


def _read_csv(path_value: str | Path, *, path_kind: str) -> pd.DataFrame:
    path = resolve_data_path(path_value, path_kind=path_kind, must_exist=True)
    if path.name.startswith("._"):
        raise ValueError(f"Refusing to read macOS AppleDouble metadata file: {path}")
    df = pd.read_csv(path)
    if df.empty:
        raise ValueError(f"Input table is empty: {path}")
    return df


def _numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def _display_track_name(value: Any) -> str:
    name = Path(str(value)).name
    for suffix in (".bb", ".bigbed", ".bigBed", ".bw", ".bigwig", ".bigWig"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return Path(name).stem or name


def _prepare_track_metrics(track_df: pd.DataFrame, chrom_df: pd.DataFrame) -> pd.DataFrame:
    required = {"file_name", "n_intervals_counted", "total_interval_bp"}
    missing = sorted(required.difference(track_df.columns))
    if missing:
        raise ValueError(f"Track summary is missing required columns: {missing}")
    work = track_df.copy()
    work["track_id"] = work["file_name"].map(_display_track_name)
    for column in (
        "file_size_mb",
        "n_intervals_counted",
        "total_interval_bp",
        "mean_interval_bp",
        "median_interval_bp",
        "mean_score",
        "n_chromosomes_with_intervals",
    ):
        if column in work.columns:
            work[column] = _numeric(work[column])
    genome_sizes = (
        chrom_df.assign(chrom_size=_numeric(chrom_df.get("chrom_size", pd.Series(dtype=float))))
        .dropna(subset=["chrom_size"])
        .groupby("file_name", dropna=False)["chrom_size"]
        .sum()
        .rename("observed_genome_bp")
    )
    work = work.merge(genome_sizes, left_on="file_name", right_index=True, how="left")
    work["observed_genome_bp"] = work["observed_genome_bp"].replace({0: np.nan})
    work["covered_bp_fraction"] = work["total_interval_bp"] / work["observed_genome_bp"]
    work["intervals_per_mb_observed"] = work["n_intervals_counted"] / (work["observed_genome_bp"] / 1_000_000.0)
    med_covered = float(work["total_interval_bp"].median()) if work["total_interval_bp"].notna().any() else np.nan
    med_intervals = float(work["n_intervals_counted"].median()) if work["n_intervals_counted"].notna().any() else np.nan
    work["covered_bp_vs_median"] = work["total_interval_bp"] / med_covered if med_covered else np.nan
    work["interval_count_vs_median"] = work["n_intervals_counted"] / med_intervals if med_intervals else np.nan
    work["rank_by_covered_bp"] = work["total_interval_bp"].rank(method="min", ascending=False).astype("Int64")
    work["rank_by_interval_count"] = work["n_intervals_counted"].rank(method="min", ascending=False).astype("Int64")
    ordered = [
        "track_id",
        "file_name",
        "file_size_mb",
        "n_chromosomes_with_intervals",
        "n_intervals_counted",
        "total_interval_bp",
        "covered_bp_fraction",
        "intervals_per_mb_observed",
        "mean_interval_bp",
        "median_interval_bp",
        "covered_bp_vs_median",
        "interval_count_vs_median",
        "rank_by_covered_bp",
        "rank_by_interval_count",
    ]
    return work[[column for column in ordered if column in work.columns]].sort_values("rank_by_covered_bp")


def _prepare_chromosome_density(chrom_df: pd.DataFrame) -> pd.DataFrame:
    required = {"file_name", "chromosome", "chrom_size", "n_intervals", "total_interval_bp"}
    missing = sorted(required.difference(chrom_df.columns))
    if missing:
        raise ValueError(f"Chromosome summary is missing required columns: {missing}")
    work = chrom_df.copy()
    work["track_id"] = work["file_name"].map(_display_track_name)
    for column in ("chrom_size", "n_intervals", "total_interval_bp", "mean_interval_bp", "mean_score"):
        if column in work.columns:
            work[column] = _numeric(work[column])
    work["chromosome"] = work["chromosome"].astype(str)
    denominator = work["chrom_size"].where(work["chrom_size"] > 0)
    work["intervals_per_mb"] = work["n_intervals"] / (denominator / 1_000_000.0)
    work["covered_bp_fraction"] = work["total_interval_bp"] / work["chrom_size"].replace({0: np.nan})
    # This comparison describes interval density, not uncalibrated track scores.
    work = work.drop(columns=["mean_score"], errors="ignore")
    return work.sort_values(["track_id", "chromosome"], key=lambda col: col.map(_chrom_sort_key) if col.name == "chromosome" else col)


@scientific_plot
def _save_track_metrics_plot(metrics: pd.DataFrame, output_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt

    labels = metrics["track_id"].astype(str).tolist()
    x = np.arange(len(labels))
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9.5, 7), sharex=True, layout="constrained")
    ax1.bar(x, metrics["n_intervals_counted"] / 1_000_000.0, color=PRIMARY, width=0.7)
    ax1.set_ylabel("Intervals counted (millions)")
    ax2.set_xticks(x)
    ax2.set_xticklabels([wrap_label(label, width=24) for label in labels], rotation=25, ha="right")
    ax2.bar(x, metrics["total_interval_bp"] / 1_000_000.0, color=SECONDARY, hatch="//", width=0.7)
    ax2.set_ylabel("Total interval bp (Mb)")
    ax1.set_title("cfDNA browser-track interval burden")
    save_figure(fig, output_path, dpi=180)
    plt.close(fig)


@scientific_plot
def _save_chromosome_heatmap(density: pd.DataFrame, output_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt

    pivot = density.pivot_table(index="track_id", columns="chromosome", values="intervals_per_mb", aggfunc="mean")
    ordered_cols = sorted(pivot.columns, key=_chrom_sort_key)
    pivot = pivot.loc[:, ordered_cols]
    values = np.ma.masked_invalid(np.log10(pivot.to_numpy(dtype=float) + 1.0))
    fig, ax = plt.subplots(figsize=(11, 4.8))
    image = ax.imshow(values, aspect="auto", interpolation="nearest", cmap=plt.get_cmap(SEQUENTIAL_CMAP).with_extremes(bad=MISSING_COLOR))
    ax.set_title("Chromosome-level interval density (log10 intervals/Mb + 1)")
    ax.set_yticks(np.arange(len(pivot.index)))
    ax.set_yticklabels([wrap_label(label, width=28) for label in pivot.index])
    ax.set_xticks(np.arange(len(pivot.columns)))
    ax.set_xticklabels(pivot.columns.astype(str), rotation=45, ha="right")
    fig.colorbar(image, ax=ax, fraction=0.025, pad=0.02)
    fig.tight_layout()
    save_figure(fig, output_path, dpi=180)
    plt.close(fig)


@scientific_plot
def _save_similarity_heatmap(correlation: pd.DataFrame, output_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt

    values = correlation.to_numpy(dtype=float)
    fig, ax = plt.subplots(figsize=(6.2, 5.4))
    image = ax.imshow(np.ma.masked_invalid(values), vmin=-1.0, vmax=1.0, interpolation="nearest",
                      cmap=plt.get_cmap(DIVERGING_CMAP).with_extremes(bad=MISSING_COLOR))
    ax.set_title("Track similarity by chromosome interval density")
    ax.set_xticks(np.arange(len(correlation.columns)))
    ax.set_xticklabels([wrap_label(label, width=22) for label in correlation.columns], rotation=35, ha="right")
    ax.set_yticks(np.arange(len(correlation.index)))
    ax.set_yticklabels([wrap_label(label, width=22) for label in correlation.index])
    for i in range(values.shape[0]):
        for j in range(values.shape[1]):
            label = f"{values[i, j]:.2f}" if np.isfinite(values[i, j]) else "NA"
            ax.text(j, i, label, ha="center", va="center", fontsize=11,
                    color="white" if np.isfinite(values[i, j]) and abs(values[i, j]) > 0.65 else "#20262D")
    fig.colorbar(image, ax=ax, fraction=0.046, pad=0.04)
    fig.tight_layout()
    save_figure(fig, output_path, dpi=180)
    plt.close(fig)


@scientific_plot
def _save_density_profile(density_df: pd.DataFrame, output_path: Path) -> tuple[pd.DataFrame, str | None]:
    import matplotlib

    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt

    needed = {"file_name", "chromosome", "bin_index", "intervals_per_mb"}
    if density_df.empty or not needed.issubset(density_df.columns):
        return pd.DataFrame(), None
    work = density_df.copy()
    work["track_id"] = work["file_name"].map(_display_track_name)
    work["bin_index"] = _numeric(work["bin_index"])
    work["intervals_per_mb"] = _numeric(work["intervals_per_mb"])
    work = work.dropna(subset=["bin_index", "intervals_per_mb"])
    if work.empty:
        return pd.DataFrame(), None
    top_chr = (
        work.groupby("chromosome", dropna=False)["intervals_per_mb"]
        .mean()
        .sort_values(ascending=False)
        .index.astype(str)
        .tolist()[0]
    )
    subset = work[work["chromosome"].astype(str) == str(top_chr)].copy()
    highlight = subset.sort_values("intervals_per_mb", ascending=False).head(12)
    fig, ax = plt.subplots(figsize=(10.5, 4.8))
    styles = group_styles(subset["track_id"].astype(str))
    for track_id, group in subset.groupby("track_id", sort=True):
        group = group.sort_values("bin_index")
        style = styles[str(track_id)]
        ax.plot(group["bin_index"], group["intervals_per_mb"], linewidth=1.5, alpha=0.9,
                label=wrap_label(track_id), color=style["color"], marker=style["marker"],
                linestyle=style["linestyle"], markersize=3.5, markevery=max(1, len(group) // 12))
    ax.set_title(f"Representative density profile on {top_chr}")
    ax.set_xlabel("Genome-bin index")
    ax.set_ylabel("Intervals per Mb")
    ax.legend(loc="upper right", fontsize=11)
    fig.tight_layout()
    save_figure(fig, output_path, dpi=180)
    plt.close(fig)
    return highlight, str(top_chr)


def _markdown_table(df: pd.DataFrame, columns: list[str], *, max_rows: int = 8) -> str:
    display = df.loc[:, [column for column in columns if column in df.columns]].head(max_rows).copy()
    if display.empty:
        return "_No rows available._"
    for column in display.columns:
        if pd.api.types.is_numeric_dtype(display[column]):
            display[column] = display[column].map(lambda value: "" if pd.isna(value) else f"{float(value):.3g}")
    headers = [str(column) for column in display.columns]
    rows = [[str(value) for value in row] for row in display.to_numpy()]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return "\n".join(lines)


def run_cfdna_browser_track_comparison(
    *,
    track_summary_csv: str | Path,
    chromosome_summary_csv: str | Path,
    output_dir: str | Path,
    representative_density_csv: str | Path | None = None,
    focus: str | None = None,
    focus_key: str | None = None,
) -> dict[str, Any]:
    """Compare first-pass browser-track summaries and write a second-pass report.

    This intentionally consumes Liquid Agent's own first-pass raw-signal CSVs,
    so the planner can move from "we made plots" to "what do the plots imply?".
    """

    out_dir = resolve_data_path(output_dir, path_kind="cfDNA browser-track comparison output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    track_df = _read_csv(track_summary_csv, path_kind="browser-track summary CSV")
    chrom_df = _read_csv(chromosome_summary_csv, path_kind="browser-track chromosome summary CSV")
    density_df = (
        _read_csv(representative_density_csv, path_kind="representative browser-track density CSV")
        if representative_density_csv
        else pd.DataFrame()
    )

    metrics = _prepare_track_metrics(track_df, chrom_df)
    density = _prepare_chromosome_density(chrom_df)
    pivot = density.pivot_table(index="track_id", columns="chromosome", values="intervals_per_mb", aggfunc="mean")
    pivot = pivot.loc[:, sorted(pivot.columns, key=_chrom_sort_key)]
    correlation = pivot.T.corr(method="pearson", min_periods=3)

    metrics_csv = out_dir / "cfdna_browser_track_comparison__track_metrics.csv"
    chromosome_csv = out_dir / "cfdna_browser_track_comparison__chromosome_interval_density.csv"
    correlation_csv = out_dir / "cfdna_browser_track_comparison__track_correlation.csv"
    density_highlights_csv = out_dir / "cfdna_browser_track_comparison__density_highlights.csv"
    metrics.to_csv(metrics_csv, index=False)
    density.to_csv(chromosome_csv, index=False)
    correlation.to_csv(correlation_csv)

    metrics_png = out_dir / "cfdna_browser_track_comparison__track_metrics.png"
    chromosome_png = out_dir / "cfdna_browser_track_comparison__chromosome_heatmap.png"
    similarity_png = out_dir / "cfdna_browser_track_comparison__track_similarity.png"
    density_png: Path | None = out_dir / "cfdna_browser_track_comparison__representative_density.png"
    _save_track_metrics_plot(metrics, metrics_png)
    _save_chromosome_heatmap(density, chromosome_png)
    _save_similarity_heatmap(correlation, similarity_png)
    density_highlights, representative_chromosome = _save_density_profile(density_df, density_png)
    if density_highlights.empty:
        density_png = None
    else:
        density_highlights.to_csv(density_highlights_csv, index=False)

    top_covered = metrics.sort_values("total_interval_bp", ascending=False).iloc[0].to_dict()
    top_interval = metrics.sort_values("n_intervals_counted", ascending=False).iloc[0].to_dict()
    chromosome_variability = (
        density.groupby("chromosome")["intervals_per_mb"].std().sort_values(ascending=False)
        if not density.empty
        else pd.Series(dtype=float)
    )
    most_variable_chromosome = str(chromosome_variability.index[0]) if not chromosome_variability.empty else None
    highest_similarity_pair: tuple[str, str, float] | None = None
    if correlation.shape[0] > 1:
        stacked = correlation.where(~np.eye(correlation.shape[0], dtype=bool)).stack().sort_values(ascending=False)
        if not stacked.empty:
            highest_similarity_pair = (str(stacked.index[0][0]), str(stacked.index[0][1]), float(stacked.iloc[0]))

    report_md = out_dir / "cfdna_browser_track_comparison_report.md"
    generated_files = [
        metrics_csv,
        chromosome_csv,
        correlation_csv,
        metrics_png,
        chromosome_png,
        similarity_png,
    ]
    if density_png is not None:
        generated_files.extend([density_highlights_csv, density_png])
    conclusion = (
        f"{len(metrics)} browser tracks were compared. "
        f"{top_covered['track_id']} had the largest total interval footprint, while "
        f"{top_interval['track_id']} had the highest interval count. "
    )
    if most_variable_chromosome:
        conclusion += f"The most variable chromosome-level interval density was observed on {most_variable_chromosome}. "
    if highest_similarity_pair:
        conclusion += (
            f"The strongest chromosome-profile similarity was {highest_similarity_pair[0]} vs "
            f"{highest_similarity_pair[1]} (r={highest_similarity_pair[2]:.2f}). "
        )
    conclusion += "These are exploratory raw-signal summaries, not diagnostic calls."
    focus_text = str(focus or "").strip()
    focus_key_text = str(focus_key or "").strip()

    report_lines = [
        "# cfDNA Browser-Track Follow-up Report",
        "",
        "## Executive conclusion",
        "",
        conclusion,
        *(
            [
                "",
                "## Focused question",
                "",
                focus_text,
                "",
                "This focused pass reuses the first-pass browser-track summaries and interprets them against the user-specified question.",
                *([f"Focus key: `{focus_key_text}`."] if focus_key_text else []),
            ]
            if focus_text
            else []
        ),
        "",
        "## Track-level distribution",
        "",
        _markdown_table(
            metrics,
            [
                "track_id",
                "n_intervals_counted",
                "total_interval_bp",
                "covered_bp_fraction",
                "intervals_per_mb_observed",
            ],
        ),
        "",
        f"![Track interval burden]({metrics_png})",
        "",
        "## Chromosome-level distribution",
        "",
        f"Most variable chromosome by interval density: `{most_variable_chromosome or 'not available'}`.",
        "",
        f"![Chromosome interval density]({chromosome_png})",
        "",
        "## Track similarity",
        "",
        "Pearson correlation uses jointly observed chromosomes (at least three). Grey/NA cells indicate missing density or undefined correlation, not zero. Correlation is descriptive and does not establish biological equivalence.",
        "",
        f"![Track similarity heatmap]({similarity_png})",
    ]
    if density_png is not None:
        report_lines.extend(
            [
                "",
                "## Representative density profile",
                "",
                f"Representative chromosome: `{representative_chromosome}`.",
                "",
                _markdown_table(density_highlights, ["track_id", "chromosome", "bin_index", "intervals_per_mb"], max_rows=8),
                "",
                f"![Representative density profile]({density_png})",
            ]
        )
    report_lines.extend(
        [
            "",
            "## Next recommended analysis",
            "",
            "- If sample metadata becomes available, rerun the raw-signal summaries with grouped labels and compare track/chromosome burdens by group.",
            "- If these tracks represent biological or technical conditions, inspect the highest-burden tracks and chromosomes before model-level interpretation.",
            "- If no labels exist, keep this as an unsupervised distribution review and avoid clinical claims.",
            "- Interval bp sums may count overlaps more than once; their ratio to chromosome size is interval burden, not union genome coverage. Observed-chromosome denominators are not necessarily the complete genome.",
            "",
            "## Generated files",
            "",
            *[f"- `{path}`" for path in generated_files],
            "",
            "## Inputs",
            "",
            f"- Track summary: `{resolve_data_path(track_summary_csv, path_kind='browser-track summary CSV', must_exist=True)}`",
            f"- Chromosome summary: `{resolve_data_path(chromosome_summary_csv, path_kind='browser-track chromosome summary CSV', must_exist=True)}`",
            *(
                [
                    f"- Representative density: `{resolve_data_path(representative_density_csv, path_kind='representative browser-track density CSV', must_exist=True)}`"
                ]
                if representative_density_csv
                else []
            ),
        ]
    )
    report_md.write_text("\n".join(report_lines).rstrip() + "\n", encoding="utf-8")

    summary_json = out_dir / "cfdna_browser_track_comparison_summary.json"
    summary = {
        "task": "cfdna_browser_track_comparison",
        "output_dir": str(out_dir),
        "analysis_modules": ["browser_track_second_pass_comparison"],
        "summary_excerpt": conclusion,
        "track_count": int(len(metrics)),
        "chromosome_count": int(density["chromosome"].nunique()) if "chromosome" in density.columns else 0,
        "top_track_by_covered_bp": str(top_covered["track_id"]),
        "top_track_by_interval_count": str(top_interval["track_id"]),
        "most_variable_chromosome": most_variable_chromosome,
        "highest_similarity_pair": highest_similarity_pair,
        "focus": focus_text,
        "focus_key": focus_key_text,
        "track_metrics_csv": str(metrics_csv),
        "chromosome_density_csv": str(chromosome_csv),
        "track_correlation_csv": str(correlation_csv),
        "report_md": str(report_md),
        "figures": [str(path) for path in [metrics_png, chromosome_png, similarity_png, density_png] if path is not None],
        "generated_files": [str(path) for path in [*generated_files, report_md, summary_json]],
    }
    summary_json.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary

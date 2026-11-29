"""Streaming coordinate-level QC; interval widths are not assumed to be fragments."""
from __future__ import annotations

import gzip
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from liquidbiopsy_agent.utils.storage import resolve_data_path
from liquidbiopsy_agent.visualization.figure_style import PRIMARY, group_styles, scientific_plot, wrap_label
from liquidbiopsy_agent.visualization.figure_export import save_figure


def analyze_interval_inputs(*, interval_inputs: str | Path, output_dir: str | Path,
                            plots: bool = False) -> dict:
    root = resolve_data_path(interval_inputs, path_kind="interval QC input", must_exist=True)
    out = resolve_data_path(output_dir, path_kind="interval QC output", must_exist=False)
    files = [root] if root.is_file() else sorted(p for p in root.iterdir() if p.is_file() and p.name.lower().endswith((".bed", ".bed.gz")))
    if not files:
        raise ValueError("No BED intervals available for coordinate-level QC.")
    out.mkdir(parents=True, exist_ok=True)
    summaries, widths, chromosomes, density = [], [], [], []
    edges = np.unique(np.geomspace(1, 1_000_000_000, 100).astype(np.int64))
    for path in files:
        sample = path.name.removesuffix(".gz").removesuffix(".bed")
        valid = invalid = span = 0
        minimum, maximum = None, 0
        bins = np.zeros(len(edges), dtype=np.int64)
        chrom_counts, start_counts = Counter(), Counter()
        locus_chrom, locus_start = None, 0
        opener = gzip.open if path.name.endswith(".gz") else open
        with opener(path, "rt") as handle:
            for line in handle:
                if not line.strip() or line.startswith(("#", "track", "browser")):
                    continue
                fields = line.split()
                try:
                    chrom, start, end = fields[0], int(fields[1]), int(fields[2])
                    if start < 0 or end <= start:
                        raise ValueError("invalid interval")
                except (ValueError, IndexError):
                    invalid += 1
                    continue
                width = end - start
                valid += 1
                span += width
                minimum = width if minimum is None else min(minimum, width)
                maximum = max(maximum, width)
                bins[min(int(np.searchsorted(edges, width, side="right")) - 1, len(bins) - 1)] += 1
                chrom_counts[chrom] += 1
                if locus_chrom is None:
                    locus_chrom, locus_start = chrom, (start // 1_000_000) * 1_000_000
                if chrom == locus_chrom and locus_start <= start < locus_start + 1_000_000:
                    start_counts[(start - locus_start) // 1000] += 1
        if not valid:
            raise ValueError(f"No valid intervals in {path.name}; no successful QC result can be reported.")
        summaries.append(dict(sample_id=sample, valid_intervals=valid, invalid_rows=invalid,
                              summed_interval_bp=span, mean_width_bp=span / valid,
                              min_width_bp=minimum, max_width_bp=maximum, chromosomes=len(chrom_counts)))
        widths.extend(dict(sample_id=sample, bin_start_bp=int(edges[i]),
                           bin_end_bp=int(edges[i + 1]) if i + 1 < len(edges) else None,
                           count=int(count)) for i, count in enumerate(bins))
        chromosomes.extend(dict(sample_id=sample, chromosome=c, intervals=n) for c, n in sorted(chrom_counts.items()))
        density.extend(dict(sample_id=sample, chromosome=locus_chrom,
                            bin_start_bp=locus_start + i * 1000, interval_starts=start_counts[i])
                       for i in range(1000))
    frames = {"sample_summary": pd.DataFrame(summaries), "width_distribution": pd.DataFrame(widths),
              "chromosome_counts": pd.DataFrame(chromosomes), "representative_density": pd.DataFrame(density)}
    result = {"samples": len(files), "valid_intervals": sum(r["valid_intervals"] for r in summaries),
              "invalid_rows": sum(r["invalid_rows"] for r in summaries),
              "interpretation_limit": "Coordinate-level QC only. Interval widths are not necessarily fragment lengths; summed spans double-count overlaps. No nucleotide sequences, genome-wide representativeness, labels or clinical conclusions are inferred."}
    for name, frame in frames.items():
        target = out / f"interval_qc__{name}.csv"
        frame.to_csv(target, index=False)
        result[name + "_csv"] = str(target)
    if plots:
        _save_interval_figures(frames, out, result)
    return result


@scientific_plot
def _save_interval_figures(frames, out, result):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5), constrained_layout=True)
    stats = frames["sample_summary"]
    axes[0].bar(stats.sample_id, stats.valid_intervals, color=PRIMARY, edgecolor="white", linewidth=0.6)
    axes[0].set_xticks(range(len(stats)), [wrap_label(sample, width=22) for sample in stats.sample_id])
    axes[0].tick_params(axis="x", labelrotation=45, labelsize=11)
    axes[0].set(title="Interval counts per input", ylabel="Valid intervals")
    styles = group_styles(stats.sample_id.astype(str))
    for sample, frame in frames["width_distribution"].groupby("sample_id"):
        style = styles[str(sample)]
        axes[1].step(frame.bin_start_bp, frame["count"] / frame["count"].sum(), where="post", label=wrap_label(sample),
                     color=style["color"], linestyle=style["linestyle"], linewidth=1.6)
    axes[1].set(xscale="log", xlim=(max(1, stats.min_width_bp.min() / 2), stats.max_width_bp.max() * 2),
                title="Interval-width distributions", xlabel="Width (bp, log scale)", ylabel="Fraction of intervals")
    axes[1].legend(fontsize=9.5)
    target = out / "interval_qc__distributions.png"
    save_figure(fig, target, dpi=140)
    plt.close(fig)
    result["distribution_figure"] = str(target)
    fig, ax = plt.subplots(figsize=(10, 4), constrained_layout=True)
    for sample, frame in frames["representative_density"].groupby("sample_id"):
        if len(ax.lines) >= 5:
            break
        active = frame.loc[frame.interval_starts > 0]
        end = active.bin_start_bp.max() + 1000
        frame = frame.loc[frame.bin_start_bp <= end]
        style = styles[str(sample)]
        ax.step(frame.bin_start_bp, frame.interval_starts, where="post", label=wrap_label(f"{sample} ({frame.chromosome.iloc[0]})"),
                color=style["color"], linestyle=style["linestyle"], linewidth=1.5)
    ax.set(title="Representative coordinate window (up to five inputs)", xlabel="Genomic start coordinate (bp)", ylabel="Interval starts / 1 kb")
    ax.legend(fontsize=9.5)
    target = out / "interval_qc__representative_window.png"
    save_figure(fig, target, dpi=140)
    plt.close(fig)
    result["representative_figure"] = str(target)

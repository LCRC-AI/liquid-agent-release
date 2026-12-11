from __future__ import annotations

import base64
from pathlib import Path
from typing import List

import matplotlib

matplotlib.use("Agg", force=True)
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from liquidbiopsy_agent.visualization.figure_style import (
    MISSING_COLOR, PRIMARY, SEQUENTIAL_CMAP, group_styles, scientific_plot, wrap_label,
)
from liquidbiopsy_agent.visualization.figure_export import save_figure


@scientific_plot
def save_histogram(series: pd.Series, title: str, xlabel: str, path: Path, bins: int = 50) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    plt.figure(figsize=(6, 4))
    sns.histplot(series, bins=bins, kde=False, color=PRIMARY, edgecolor="white", linewidth=0.6)
    plt.title(title)
    plt.xlabel(xlabel)
    plt.ylabel("Count")
    plt.tight_layout()
    save_figure(plt.gcf(), path)
    plt.close()


@scientific_plot
def save_barplot(data: pd.Series, title: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    labels = [wrap_label(label, width=26) for label in data.index]
    horizontal = max((len(str(label)) for label in data.index), default=0) > 18
    plt.figure(figsize=(6, 4))
    data.plot(kind="barh" if horizontal else "bar", color=PRIMARY, edgecolor="white", linewidth=0.6)
    capacity = max(1, int(170 / (max((label.count("\n") + 1 for label in labels), default=1) * 14))) if horizontal else 12
    stride = max(1, int(np.ceil(len(data) / capacity)))
    shown = np.arange(0, len(data), stride)
    if horizontal:
        plt.yticks(shown, [labels[i] for i in shown])
    else:
        plt.xticks(shown, [labels[i] for i in shown], rotation=35, ha="right")
    plt.title(wrap_label(title, width=40))
    if stride > 1:
        source = path.with_name(path.stem + "_values.csv")
        data.to_csv(source)
        plt.gcf().supxlabel(wrap_label(f"Every {stride}th label shown; all {len(data)} bars retained. Full labels: {source.name}", width=52), fontsize=11)
        plt.tight_layout(rect=(0, .14, 1, 1))
    else:
        plt.tight_layout()
    save_figure(plt.gcf(), path)
    plt.close()


@scientific_plot
def save_boxplot(df: pd.DataFrame, value_col: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    plt.figure(figsize=(6, 4))
    values = pd.to_numeric(df[value_col], errors="coerce").dropna()
    plt.boxplot(values.to_numpy(), orientation="vertical", tick_labels=[wrap_label(value_col)],
                patch_artist=True, boxprops={"facecolor": PRIMARY, "alpha": 0.22},
                medianprops={"color": "#20262D", "linewidth": 1.4})
    plt.title(value_col)
    plt.tight_layout()
    save_figure(plt.gcf(), path)
    plt.close()


def embed_image_base64(path: Path) -> str:
    with open(path, "rb") as f:
        encoded = base64.b64encode(f.read()).decode()
    return f"data:image/png;base64,{encoded}"


@scientific_plot
def save_scatter(x: pd.Series, y: pd.Series, title: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    plt.figure(figsize=(5, 4))
    plt.scatter(x, y, alpha=0.75, s=30, color=PRIMARY, edgecolor="white", linewidth=0.5)
    plt.title(title)
    plt.tight_layout()
    save_figure(plt.gcf(), path)
    plt.close()


@scientific_plot
def pca_plot(df: pd.DataFrame, sample_col: str, path: Path) -> None:
    try:
        from sklearn.decomposition import PCA
    except ImportError:
        return
    numeric = df.select_dtypes(include=["number"])
    if numeric.empty or len(numeric) < 2:
        return
    pca = PCA(n_components=2)
    comps = pca.fit_transform(numeric)
    path.parent.mkdir(parents=True, exist_ok=True)
    table = path.with_name(path.stem + "_samples.csv")
    pd.DataFrame({"sample_id": df[sample_col].astype(str).to_numpy(),
                  "PC1": comps[:, 0], "PC2": comps[:, 1]}).to_csv(table, index=False)
    fig, _ = _pca_figure(comps, df[sample_col].astype(str).tolist(), pca.explained_variance_ratio_, table.name)
    save_figure(fig, path)
    plt.close(fig)


@scientific_plot
def _pca_figure(comps, sample_ids, variance, table_name):
    """Keep a fixed canvas, readable identity callouts and all saved scores."""
    labels = [wrap_label(sid, width=20) for sid in sample_ids]
    capacity = max(1, min(6, int(140 / (max((label.count("\n") + 1 for label in labels), default=1) * 12))))
    stride = max(1, int(np.ceil(len(labels) / capacity)))
    selected = np.argsort(comps[:, 1], kind="stable")[::stride]
    fig, ax = plt.subplots(figsize=(5, 4), layout="constrained")
    ax.scatter(comps[:, 0], comps[:, 1], alpha=0.8, s=30, color=PRIMARY, edgecolor="white", linewidth=0.5)
    for rank, index in enumerate(selected):
        ax.annotate(labels[index], comps[index, :2], xytext=(1.04, .06 + .88 * rank / max(1, len(selected) - 1)),
                    textcoords="axes fraction", ha="left", va="center", fontsize=9.5,
                    arrowprops={"arrowstyle": "-", "color": "#9EA9B1", "linewidth": .6}, annotation_clip=False)
    ax.set(title="PCA (features)", xlabel=f"PC1 ({variance[0]:.1%} variance)",
           ylabel=f"PC2 ({variance[1]:.1%} variance)")
    note = f"All {len(labels)} samples; {len(selected)} identity callouts. Full IDs and PC coordinates: {table_name}."
    fig.supxlabel(wrap_label(note, width=52), fontsize=11, color="#4B5963")
    return fig, ax


@scientific_plot
def save_lineplot(x: pd.Series, y: pd.Series, title: str, xlabel: str, ylabel: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    plt.figure(figsize=(7, 3))
    plt.plot(x, y, linewidth=1.5, color=PRIMARY)
    plt.title(title)
    plt.xlabel(xlabel)
    plt.ylabel(ylabel)
    plt.tight_layout()
    save_figure(plt.gcf(), path)
    plt.close()


@scientific_plot
def save_heatmap(df: pd.DataFrame, title: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    row_labels = [wrap_label(label, width=28) for label in df.index]
    row_capacity = max(1, int(160 / (max((label.count("\n") + 1 for label in row_labels), default=1) * 14)))
    row_stride = max(1, int(np.ceil(len(df.index) / row_capacity)))
    row_positions = np.arange(0, len(df.index), row_stride)
    column_capacity = max(1, min(18, int(300 / (max((min(20, len(str(label))) for label in df.columns), default=1) * 3 + 15))))
    column_stride = max(1, int(np.ceil(len(df.columns) / column_capacity)))
    column_positions = np.arange(0, len(df.columns), column_stride)
    fig, ax = plt.subplots(figsize=(8, 4), layout="constrained")
    sns.heatmap(df, ax=ax, xticklabels=False, yticklabels=False,
                cmap=plt.get_cmap(SEQUENTIAL_CMAP).with_extremes(bad=MISSING_COLOR))
    ax.set_facecolor(MISSING_COLOR)
    ax.set_xticks(column_positions + .5, [wrap_label(df.columns[i], width=20) for i in column_positions], rotation=60, ha="right")
    ax.set_yticks(row_positions + .5, [row_labels[i] for i in row_positions], rotation=0)
    ax.set_title(wrap_label(title, width=60))
    if column_stride > 1 or row_stride > 1:
        source = path.with_name(path.stem + "_values.csv")
        df.to_csv(source)
        ax.set_xlabel(wrap_label(f"Labels: every {row_stride}th row / {column_stride}th column; all {len(df.index)} × {len(df.columns)} values retained. Full identities: {source.name}", width=60))
    save_figure(fig, path)
    plt.close(fig)


@scientific_plot
def save_multi_hist(data: List[pd.Series], labels: List[str], title: str, xlabel: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    plt.figure(figsize=(7, 4))
    styles = group_styles(labels)
    for series, label in zip(data, labels):
        style = styles[str(label)]
        sns.histplot(series, bins=60, kde=False, stat="density", label=wrap_label(label),
                     element="step", fill=False, color=style["color"], linestyle=style["linestyle"], linewidth=1.6)
    plt.title(title)
    plt.xlabel(xlabel)
    plt.legend()
    plt.tight_layout()
    save_figure(plt.gcf(), path)
    plt.close()


@scientific_plot
def save_violinplot(df: pd.DataFrame, x_col: str, y_col: str, title: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    labels = list(dict.fromkeys(df[x_col].astype(str)))
    horizontal = max((len(label) for label in labels), default=0) > 18 or len(labels) > 14
    plt.figure(figsize=(9, 4))
    sns.violinplot(data=df, x=y_col if horizontal else x_col, y=x_col if horizontal else y_col,
                   orient="h" if horizontal else "v", inner="quartile", cut=0, color=PRIMARY, linewidth=1.1)
    plt.title(wrap_label(title, width=60))
    stride = 1
    if horizontal:
        # Respect Seaborn's actual categorical ordering, including numeric IDs.
        labels = [tick.get_text() for tick in plt.gca().get_yticklabels()]
        wrapped = [wrap_label(label, width=28) for label in labels]
        capacity = max(1, int(160 / (max((label.count("\n") + 1 for label in wrapped), default=1) * 14)))
        stride = max(1, int(np.ceil(len(labels) / capacity)))
        shown = np.arange(0, len(labels), stride)
        plt.yticks(shown, [wrapped[i] for i in shown])
        if stride > 1:
            source = path.with_name(path.stem + "_labels.csv")
            pd.DataFrame({"category_position": np.arange(len(labels)), "category": labels}).to_csv(source, index=False)
            plt.gcf().supxlabel(wrap_label(f"Every {stride}th category label shown; all {len(labels)} distributions retained. Full labels: {source.name}", width=72), fontsize=11)
    else:
        plt.xticks(rotation=45, ha="right")
    plt.tight_layout(rect=(0, .16 if horizontal and stride > 1 else 0, 1, 1))
    save_figure(plt.gcf(), path)
    plt.close()


@scientific_plot
def save_cnv_chrom_plot(df: pd.DataFrame, path: Path, title: str) -> None:
    if df.empty:
        return
    df = df.sort_values(["chrom", "start"]).reset_index(drop=True)
    df["norm"] = df["count"] / (df["count"].mean() + 1e-6)
    chrom_changes = df["chrom"].ne(df["chrom"].shift()).to_numpy()
    boundaries = df.index[chrom_changes].tolist()
    labels = df.loc[boundaries, "chrom"].tolist()
    x = df.index.to_numpy()
    y = df["norm"].to_numpy()

    path.parent.mkdir(parents=True, exist_ok=True)
    plt.figure(figsize=(9, 3))
    plt.plot(x, y, linewidth=1.0, color=PRIMARY)
    for b in boundaries:
        plt.axvline(b, color="grey", linewidth=0.5, alpha=0.5)
    if boundaries:
        plt.xticks(boundaries, labels, rotation=90, fontsize=8)
    plt.title(title)
    plt.ylabel("Normalised count")
    plt.xlabel("Genomic bins (by chromosome)")
    plt.tight_layout()
    save_figure(plt.gcf(), path)
    plt.close()

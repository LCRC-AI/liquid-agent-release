"""Explicit assay-table contracts and bounded, reproducible research analyses.

No assay, units, sample labels or zero/missing semantics are inferred from names.
The agent selects these capabilities; a manifest never authorizes execution.
"""
from __future__ import annotations

import csv
import hashlib
from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
import json
import shutil
import textwrap
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from liquidbiopsy_agent.visualization.figure_style import (
    DIVERGING_CMAP, MISSING_COLOR, PRIMARY, SECONDARY, scientific_plot,
    style_axes, wrap_label,
)


class AssayManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    assay: Literal["cell-free-rna", "small-rna", "plasma-proteomics", "plasma-metabolomics",
                   "extracellular-vesicles", "circulating-tumour-cells", "methylation-arrays", "digital-pcr"]
    table: str
    value_kind: Literal["raw_counts", "abundance", "log_abundance", "beta", "partitions", "cell_counts"]
    units: str = Field(min_length=1, max_length=120)
    metadata: str | None = None
    group_column: str = "condition"
    contrast: tuple[str, str] | None = None
    independent_samples: bool = False
    synthetic: bool = False

    @model_validator(mode="after")
    def compatible(self) -> "AssayManifest":
        allowed = {
            "digital-pcr": {"partitions"}, "circulating-tumour-cells": {"cell_counts", "raw_counts"},
            "methylation-arrays": {"beta"}, "cell-free-rna": {"raw_counts", "abundance", "log_abundance"},
            "small-rna": {"raw_counts", "abundance", "log_abundance"},
            "plasma-proteomics": {"abundance", "log_abundance"},
            "plasma-metabolomics": {"abundance", "log_abundance"},
            "extracellular-vesicles": {"raw_counts", "abundance", "log_abundance"},
        }
        if self.value_kind not in allowed[self.assay]:
            raise ValueError("The declared assay and value_kind are incompatible.")
        if self.contrast and (self.value_kind != "raw_counts" or not self.metadata or not self.independent_samples):
            raise ValueError("Differential expression needs raw_counts, metadata and explicit independent_samples=true.")
        if self.contrast and self.contrast[0] == self.contrast[1]:
            raise ValueError("Contrast must contain two different groups: numerator, denominator.")
        if self.contrast and self.assay not in {"cell-free-rna", "small-rna"}:
            raise ValueError("This differential wrapper supports declared RNA assays only; other count assays need an assay-specific reviewed model.")
        return self


def _input_path(parent: Path, value: str) -> Path:
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Manifest input paths must be relative, without '..'.")
    path = (parent / relative).resolve()
    if not path.is_relative_to(parent.resolve()) or not path.is_file():
        raise ValueError("Manifest input must be an existing file inside its source folder.")
    if path.suffix.lower() not in {".csv", ".tsv"}:
        raise ValueError("Assay tables currently require CSV or TSV inputs.")
    return path


def read_manifest(path: str | Path) -> tuple[AssayManifest, dict[str, Path]]:
    path = Path(path).resolve()
    if path.stat().st_size > 64_000:
        raise ValueError("Assay manifest exceeds the 64 KB limit.")
    spec = AssayManifest.model_validate_json(path.read_text(encoding="utf-8"))
    inputs = {"table": _input_path(path.parent, spec.table)}
    if spec.metadata:
        inputs["metadata"] = _input_path(path.parent, spec.metadata)
    return spec, inputs


def assay_task_specs(manifest: str | Path, dataset_root: Path) -> list[dict[str, Any]]:
    """Expose validated capabilities, not a prescribed plan or implicit run."""
    path = Path(manifest)
    try:
        spec, inputs = read_manifest(path)
        fingerprint = json.dumps([str(path.resolve()), spec.model_dump(),
                                  [(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in inputs.values()]], sort_keys=True)
        identity = hashlib.sha256(fingerprint.encode()).hexdigest()[:16]
    except (OSError, ValueError) as exc:
        return [{"key": "assay_invalid_" + hashlib.sha256(str(path).encode()).hexdigest()[:16],
                 "title": "Review Assay Input Contract", "rationale": str(exc), "command_preview": "Correct the assay manifest; no analysis was run.",
                 "programmatic_api": "liquidbiopsy_agent.analysis.assay_tables.read_manifest", "ready": False,
                 "missing_inputs": [str(exc)], "parameters": {}, "notes": [path.name]}]
    tasks = []
    for differential in ([False, True] if spec.contrast else [False]):
        key = f"assay_{'de' if differential else 'qc'}_{identity}"
        dependencies = ["matplotlib"]
        if spec.value_kind == "partitions":
            dependencies.append("statsmodels")
        elif spec.value_kind == "cell_counts":
            dependencies.append("scipy")
        if differential:
            dependencies.append("pydeseq2")
        missing = [name for name in dependencies if find_spec(name) is None]
        tasks.append({"key": key, "title": f"{spec.assay.replace('-', ' ').title()}: {'Differential Expression' if differential else 'Quantification and QC'} · {inputs['table'].name}",
                      "rationale": "Analyze the explicitly declared assay table with real numerical outputs, figures and a scientific report. " +
                                   ("Uses the declared independent-sample contrast in PyDESeq2." if differential else "Does not execute a subsequent contrast or another workflow."),
                      "command_preview": f"liquid-agent assay {path.name}" + (" --differential" if differential else ""),
                      "programmatic_api": "liquidbiopsy_agent.analysis.assay_tables.run_assay_table", "ready": not missing,
                      "missing_inputs": [f"Python dependency: {name}; install the assay-tables extra in the agent runtime." for name in missing],
                      "parameters": {"manifest_path": str(path), "output_dir": str(dataset_root / "analysis" / "assay_tables" / f"{key}_{uuid4().hex[:10]}"), "differential": differential},
                      "notes": [f"Input contract: {path.name}; values: {spec.value_kind}; units: {spec.units}.",
                                "Research-use analysis. The user decides whether to run QC, a contrast, or another task."]})
    return tasks


def stage_assay_contract(source: str | Path, workspace: str | Path, spec: AssayManifest, *, cancel_event: Any = None) -> dict[str, Any]:
    """Copy declared inputs into an owned source snapshot without editing originals."""
    source, workspace = Path(source).resolve(), Path(workspace).resolve()
    if not source.is_dir():
        source = source.parent
    inputs = {"table": _input_path(source, spec.table)}
    if spec.metadata:
        inputs["metadata"] = _input_path(source, spec.metadata)
    # Read/validate headers and bounds before creating a persistent contract.
    previews = {key: _read_table(path).shape for key, path in inputs.items()}
    directory = workspace / "assay_inputs" / uuid4().hex
    directory.mkdir(parents=True)
    updates: dict[str, str] = {}
    try:
        for key, path in inputs.items():
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Assay configuration was cancelled.")
            target = directory / (key + path.suffix.lower())
            with path.open("rb") as incoming, target.open("xb") as outgoing:
                while chunk := incoming.read(1024 * 1024):
                    if cancel_event is not None and cancel_event.is_set():
                        raise InterruptedError("Assay configuration was cancelled.")
                    outgoing.write(chunk)
            updates[key] = target.name
        manifest = directory / "input.assay.json"
        manifest.write_text(spec.model_copy(update=updates).model_dump_json(indent=2), encoding="utf-8")
        return {"manifest_path": str(manifest), "input_shapes": previews, "analysis_started": False,
                "next": "Inspect the workspace to choose an available assay operation. The original source is unchanged."}
    except BaseException:
        shutil.rmtree(directory, ignore_errors=True)
        raise


def _read_table(path: Path) -> pd.DataFrame:
    if path.stat().st_size > 256_000_000:
        raise ValueError("Table exceeds the 256 MB interactive limit; provide a declared subset or an external workflow.")
    sep = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header = next(csv.reader(stream, delimiter=sep), [])
    if not header or len(set(header)) != len(header) or any(not h.strip() for h in header):
        raise ValueError("Column names must be nonempty and unique.")
    table = pd.read_csv(path, sep=sep, dtype=str, keep_default_na=False)
    if table.empty:
        raise ValueError("Assay table contains no rows.")
    return table


def _numbers(frame: pd.DataFrame, *, missing: bool = False) -> pd.DataFrame:
    text = frame.replace({"": np.nan, "NA": np.nan, "NaN": np.nan, "nan": np.nan})
    values = text.apply(pd.to_numeric, errors="raise").astype(float)
    if np.isinf(values.to_numpy()).any() or (not missing and values.isna().any().any()):
        raise ValueError("Numeric values must be finite; missing values are not allowed for this count assay.")
    return values


def _ids(values: pd.Series, label: str) -> None:
    if values.astype(str).str.strip().eq("").any() or values.duplicated().any():
        raise ValueError(f"{label} must be nonempty and unique; no silent merging or duplicate removal.")


def _markdown_table(frame: pd.DataFrame, limit: int = 8) -> str:
    def cell(value: Any) -> str:
        if pd.isna(value):
            return "not estimable"
        return str(value).replace("|", "\\|").replace("\n", " ").replace("<", "&lt;").replace(">", "&gt;")
    selected = frame.iloc[:limit, :8]
    rows = ["| " + " | ".join(map(cell, selected.columns)) + " |",
            "| " + " | ".join("---" for _ in selected.columns) + " |"]
    rows += ["| " + " | ".join(map(cell, row)) + " |" for row in selected.itertuples(index=False, name=None)]
    return "\n".join(rows)


def _save_figure(fig: Any, output: Path, name: str, mapping=None) -> str:
    from matplotlib import pyplot as plt
    try:
        if mapping:
            from liquidbiopsy_agent.visualization.figure_regions import save_mapped_figure
            save_mapped_figure(fig, output / name, **mapping)
        else:
            from liquidbiopsy_agent.visualization.figure_export import save_figure
            save_figure(fig, output / name, dpi=140, bbox_inches="tight", facecolor="white")
    finally:
        plt.close(fig)
    return name


def _identity_label(value: Any, width: int = 28) -> str:
    """Prefer identifier delimiters to splitting an assay/sample name mid-word."""
    return textwrap.fill(str(value), width=width, break_long_words=True, break_on_hyphens=True)


def _count_assay(spec: AssayManifest, table: pd.DataFrame, out: Path) -> tuple[list[str], list[str], list[str]]:
    if spec.value_kind == "partitions":
        from statsmodels.stats.proportion import proportion_confint
        columns = ["positive_partitions", "total_partitions", "partition_volume_nl", "dilution_factor"]
        required = ["sample_id", "target", *columns]
        if not set(required) <= set(table):
            raise ValueError(f"Digital PCR requires columns: {', '.join(required)}.")
        if table["sample_id"].str.strip().eq("").any() or table["target"].str.strip().eq("").any():
            raise ValueError("Sample and target identifiers are required.")
        if table.duplicated(["sample_id", "target"]).any():
            raise ValueError("Duplicate sample/target partitions need an explicit replicate aggregation policy.")
        values = _numbers(table[columns])
        k, n, volume, dilution = (values[c].to_numpy() for c in columns)
        if ((k < 0) | (n <= 0) | (k > n) | (k != np.floor(k)) | (n != np.floor(n)) | (volume <= 0) | (dilution <= 0)).any():
            raise ValueError("Partition counts must be integers with 0 <= positive <= total, total > 0; volume and dilution must be positive.")
        lo, hi = proportion_confint(k, n, alpha=0.05, method="beta")
        def concentration(p: np.ndarray) -> np.ndarray:
            with np.errstate(divide="ignore"):
                return -np.log1p(-p) * 1000 / volume * dilution
        point, lower, upper = concentration(k / n), concentration(lo), concentration(hi)
        flags = np.where(k == n, "saturated; upper bound unbounded", np.where(k == 0, "no positive partitions", "concentration estimated; LoQ not assessed"))
        summary = table[["sample_id", "target"]].copy()
        summary["positive_fraction"] = k / n
        unit = "copies/uL (input, dilution corrected)"
        limitations = ["Exact binomial 95% intervals are transformed through Poisson occupancy. They do not include partition-volume, pipetting, gating or false-positive uncertainty.",
                       "Zero positives is not proof of absence. Fully positive wells are saturated and have no finite point estimate or upper bound. No detection threshold or clinical status is inferred."]
        labels = (table["sample_id"] + " / " + table["target"]).tolist()
    else:
        from scipy.stats import chi2
        required = ["sample_id", "cell_count", "volume_ml"]
        if not set(required) <= set(table):
            raise ValueError(f"Cell counts require columns: {', '.join(required)}.")
        _ids(table["sample_id"], "Sample IDs")
        values = _numbers(table[["cell_count", "volume_ml"]])
        k, volume = values["cell_count"].to_numpy(), values["volume_ml"].to_numpy()
        if ((k < 0) | (k != np.floor(k)) | (volume <= 0)).any():
            raise ValueError("Cell counts must be nonnegative integers and volume_ml must be positive.")
        point = k / volume
        lower = np.where(k == 0, 0, chi2.ppf(0.025, 2 * k) / 2) / volume
        upper = chi2.ppf(0.975, 2 * (k + 1)) / 2 / volume
        flags = np.where(k == 0, "zero observed cells", "counted")
        summary = table[["sample_id"]].copy()
        labels = table["sample_id"].tolist()
        unit = "cells/mL"
        limitations = ["Exact Poisson count intervals assume independent counts and known sampled volume; recovery efficiency and enrichment bias are not corrected.",
                       "Cell identity must have been established upstream. These counts do not establish a tumour diagnosis or a prognostic threshold."]
    summary["estimate"] = np.where(np.isfinite(point), point, np.nan)
    summary["lower_95"] = lower
    summary["upper_95"] = np.where(np.isfinite(upper), upper, np.nan)
    summary["qc_flag"] = flags
    summary.to_csv(out / "quantification.csv", index=False)
    finite = np.isfinite(point) & np.isfinite(lower) & np.isfinite(upper)
    fig = _quantification_figure(labels, point, lower, upper, unit)
    figure = _save_figure(fig, out, "quantification.png")
    findings = [f"Quantified {len(summary)} sample/target observations in {unit}; {int((~finite).sum())} could not be reported with finite bounds.",
                "The table contains every observation. The figure shows the first 30 observations when more are supplied."]
    (out / "table_preview.md").write_text(_markdown_table(summary), encoding="utf-8")
    return findings, limitations, [figure]


@scientific_plot
def _quantification_figure(labels: list[str], point: np.ndarray, lower: np.ndarray,
                           upper: np.ndarray, unit: str) -> Any:
    """Render the saved count estimates without changing their interval model."""
    from matplotlib import pyplot as plt
    shown = np.arange(min(len(labels), 30))
    wrapped = [_identity_label(labels[i], width=30) for i in shown]
    height = max(3.5, .2 * sum(label.count("\n") + 1 for label in wrapped) + 1.5)
    fig, ax = plt.subplots(figsize=(8.5, height), layout="constrained")
    finite = np.isfinite(point) & np.isfinite(lower) & np.isfinite(upper)
    valid = shown[finite[shown]]
    ax.errorbar(point[valid], valid, xerr=[point[valid] - lower[valid], upper[valid] - point[valid]],
                fmt="o", color=PRIMARY, markersize=5, linewidth=1.3, capsize=3)
    for i in shown[~finite[shown]]:
        ax.text(0.02, i, "Saturated: dilute and repeat", transform=ax.get_yaxis_transform(),
                fontsize=12, color="#8B4B00", va="center")
    ax.set(yticks=shown, yticklabels=wrapped, xlabel=wrap_label(unit, width=58),
           title="Quantification with 95% intervals")
    ax.set_ylim(-.65, len(shown) - .35)
    ax.invert_yaxis()
    style_axes(ax, grid="x")
    return fig


def _plot_completeness(ax: Any, matrix: pd.DataFrame, shown: int, *, horizontal: bool = False) -> None:
    """Show observed measurements explicitly, including the all-complete case."""
    from matplotlib.ticker import PercentFormatter
    missing = matrix.isna().mean(axis=1).iloc[:shown]
    positions = np.arange(len(missing))
    bars = ax.barh if horizontal else ax.bar
    bars(positions, 1 - missing, color=SECONDARY, label="Observed", edgecolor="white", linewidth=.35)
    if missing.gt(0).any():
        bars(positions, missing, **({"left": 1 - missing} if horizontal else {"bottom": 1 - missing}),
             color=MISSING_COLOR, label="Missing", hatch="///", edgecolor="#7B8791", linewidth=.35)
        ax.legend(loc="upper left", bbox_to_anchor=(1.01, 1), fontsize=11, frameon=False,
                  borderaxespad=0)
    total_missing = int(matrix.isna().sum().sum())
    note = (f"All {len(matrix)} samples: no missing values" if total_missing == 0
            else f"{total_missing:,} missing values across {len(matrix)} samples")
    note_style = {"fontsize": 11, "bbox": {"facecolor": "white", "alpha": .94, "edgecolor": "none", "pad": 4}}
    if horizontal:
        ax.annotate(wrap_label(note, width=45), xy=(.02, 0), xycoords="axes fraction",
                    xytext=(0, -42), textcoords="offset points", va="top", **note_style)
    else:
        ax.text(.02, .03, wrap_label(note, width=45), transform=ax.transAxes, **note_style)
    if horizontal:
        ax.set(yticks=positions, yticklabels=[_identity_label(v) for v in matrix.index[:shown]],
               xlabel="Observed fraction", xlim=(0, 1.08), xticks=[0, .25, .5, .75, 1],
               title="Measurement completeness")
        ax.xaxis.set_major_formatter(PercentFormatter(1))
        style_axes(ax, grid="x")
    else:
        ax.set(xticks=positions, xticklabels=matrix.index[:shown], ylabel="Observed fraction",
               ylim=(0, 1.08), yticks=[0, .25, .5, .75, 1], title="Measurement completeness")
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.tick_params(axis="x", rotation=60)
        style_axes(ax, grid="y")


@scientific_plot
def _matrix_distribution_figure(view: pd.DataFrame, matrix: pd.DataFrame, display_unit: str) -> Any:
    """Keep declared units readable without changing display values or scale."""
    from matplotlib import pyplot as plt
    shown = min(30, len(view))
    horizontal = shown > 12 or max(map(lambda v: len(str(v)), view.index[:shown]), default=0) > 18
    wrapped = [_identity_label(v) for v in view.index[:shown]]
    height = max(4, .18 * sum(v.count("\n") + 1 for v in wrapped) + 1.8) if horizontal else 4.6
    fig, axes = plt.subplots(1, 2, figsize=(12, height), layout="constrained", sharey=horizontal,
                             gridspec_kw={"width_ratios": [1.4, 1]})
    axes[0].boxplot([view.iloc[i].dropna() for i in range(shown)], positions=np.arange(shown),
                    tick_labels=wrapped, showfliers=False, patch_artist=True,
                    orientation="horizontal" if horizontal else "vertical",
                    boxprops={"facecolor": "#D8EAF4", "edgecolor": PRIMARY, "linewidth": .9},
                    medianprops={"color": "#202A32", "linewidth": 1.3},
                    whiskerprops={"color": PRIMARY, "linewidth": .9},
                    capprops={"color": PRIMARY, "linewidth": .9})
    axes[0].set(title="Sample distributions")
    if horizontal:
        axes[0].set_xlabel(wrap_label(display_unit, width=46))
        style_axes(axes[0], grid="x")
    else:
        axes[0].set_ylabel(textwrap.fill(display_unit, width=38, break_on_hyphens=False))
        axes[0].tick_params(axis="x", rotation=60)
        style_axes(axes[0], grid="y")
    _plot_completeness(axes[1], matrix, shown, horizontal=horizontal)
    if horizontal:
        axes[1].tick_params(axis="y", labelleft=False)
        axes[0].invert_yaxis()
    return fig


@scientific_plot
def _matrix_projection_figure(projection: pd.DataFrame, feature_count: int) -> tuple[Any, Any]:
    """Plot every score; identify points through the table and exact region map."""
    from matplotlib import pyplot as plt
    fig, ax = plt.subplots(figsize=(6, 5), layout="constrained")
    ax.scatter(projection.PC1, projection.PC2, color=PRIMARY, s=38, marker="o",
               edgecolor="white", linewidth=.55, zorder=3)
    ax.set(xlabel="PC1 score", ylabel="PC2 score", title=f"Exploratory PCA ({feature_count} complete features)")
    fig.supxlabel("Sample identities and scores: projection.csv", fontsize=11, color="#4d575b")
    style_axes(ax, grid="both")
    return fig, ax


@scientific_plot
def _matrix_heatmap_figure(heat: pd.DataFrame) -> tuple[Any, Any]:
    """Draw already computed z-scores; missing cells have their own legend."""
    from matplotlib import pyplot as plt
    from matplotlib.patches import Patch
    cmap = plt.get_cmap(DIVERGING_CMAP).copy()
    cmap.set_bad(MISSING_COLOR)
    labels = [_identity_label(v, width=30) for v in heat.index]
    height = max(4, .2 * sum(v.count("\n") + 1 for v in labels) + 1.5)
    fig, ax = plt.subplots(figsize=(10, height), layout="constrained")
    img = ax.imshow(np.ma.masked_invalid(heat.to_numpy()), aspect="auto", cmap=cmap,
                    vmin=-3, vmax=3, interpolation="nearest")
    ax.set(yticks=np.arange(len(heat)), yticklabels=labels, xticks=[],
           xlabel="Most variable features (up to 40); identities in heatmap_values.csv",
           title="Exploratory feature profiles")
    fig.colorbar(img, ax=ax, label="Feature z-score (displayed samples)", shrink=.8)
    if heat.isna().any().any():
        ax.legend(handles=[Patch(facecolor=MISSING_COLOR, edgecolor="#7B8791", label="Missing")],
                  loc="upper left", bbox_to_anchor=(0, -.09), fontsize=11, frameon=False)
    style_axes(ax, grid=None)
    return fig, ax


@scientific_plot
def _differential_figure(results: pd.DataFrame, contrast: tuple[str, str]) -> tuple[Any, Any]:
    """Keep every finite effect/test pair and encode significance redundantly."""
    from matplotlib import pyplot as plt
    finite = np.isfinite(results.log2FoldChange) & np.isfinite(results.padj)
    significant = finite & (results.padj < .05)
    fig, ax = plt.subplots(figsize=(7, 5.5), layout="constrained")
    for selected, color, marker, label in [
        (finite & ~significant, "#7B8791", "o", "Adjusted p ≥ 0.05"),
        (significant & (results.log2FoldChange < 0), PRIMARY, "v", "Adjusted p < 0.05; negative"),
        (significant & (results.log2FoldChange >= 0), "#D55E00", "^", "Adjusted p < 0.05; nonnegative"),
    ]:
        if selected.any():
            ax.scatter(results.loc[selected, "log2FoldChange"], -np.log10(results.loc[selected, "padj"].clip(lower=1e-300)),
                       color=color, marker=marker, s=22, linewidths=.3, edgecolors="white", label=label)
    ax.axhline(-np.log10(.05), color="#6D7780", linestyle=":", linewidth=1)
    ax.set(xlabel=wrap_label(f"log2 fold change ({contrast[0]} / {contrast[1]})", width=65),
           ylabel="−log10(adjusted p)", title="Exploratory differential expression")
    ax.legend(fontsize=11, frameon=False, loc="upper left", bbox_to_anchor=(0, -.2),
              borderaxespad=0)
    style_axes(ax, grid="y")
    return fig, ax


def _matrix(spec: AssayManifest, table: pd.DataFrame, out: Path, inputs: dict[str, Path], check: Any, differential: bool) -> tuple[list[str], list[str], list[str]]:
    if table.columns[0] != "feature_id" or table.shape[1] < 3:
        raise ValueError("Matrix schema: feature_id as the first column, followed by at least two sample columns.")
    _ids(table["feature_id"], "Feature IDs")
    matrix = _numbers(table.iloc[:, 1:], missing=spec.value_kind != "raw_counts")
    matrix.index = table["feature_id"]
    matrix = matrix.T
    values = matrix.to_numpy()
    observed = values[np.isfinite(values)]
    if not len(observed) or (matrix.notna().sum(axis=1) == 0).any():
        raise ValueError("Every sample must contain at least one observed measurement.")
    if spec.value_kind != "log_abundance" and (observed < 0).any():
        raise ValueError("Negative values conflict with the declared value_kind.")
    if spec.value_kind == "raw_counts" and ((observed != np.floor(observed)).any() or (observed > 2**31 - 1).any()):
        raise ValueError("Raw counts must be nonnegative integers within the supported 32-bit range, not TPM/CPM or normalized values.")
    if spec.value_kind == "beta" and (observed > 1).any():
        raise ValueError("Methylation beta values must be between zero and one.")
    matrix.to_csv(out / "validated_matrix.csv", index_label="sample_id")
    sample = pd.DataFrame({"sample_id": matrix.index, "observed_features": matrix.notna().sum(axis=1),
                           "missing_fraction": matrix.isna().mean(axis=1), "median": matrix.median(axis=1),
                           "observed_sum": matrix.sum(axis=1, min_count=1)})
    sample.to_csv(out / "sample_qc.csv", index=False)
    feature = pd.DataFrame({"feature_id": matrix.columns, "missing_fraction": matrix.isna().mean(), "mean": matrix.mean(), "std": matrix.std()})
    feature.to_csv(out / "feature_qc.csv", index=False)
    findings = [f"Measured {matrix.shape[1]} features across {matrix.shape[0]} samples; {int(matrix.isna().sum().sum())} measurements are missing."]
    limitations = ["This is exploratory assay-table analysis, not raw-instrument preprocessing or clinical validation. Missing values remain missing, and no sample labels are inferred from names."]
    if spec.assay == "extracellular-vesicles":
        limitations.append("Molecular profiles alone do not demonstrate vesicle identity, purity, cellular origin or tumour specificity.")
    if spec.value_kind == "raw_counts":
        if (matrix.sum(axis=1) == 0).any():
            raise ValueError("Zero-library samples cannot be normalized; review their upstream QC.")
        view = np.log2(1 + matrix.div(matrix.sum(axis=1), axis=0) * 1e6)
        display_unit = "log2(CPM + 1), display only"
    elif spec.value_kind == "abundance":
        view = np.log2(1 + matrix)
        display_unit = f"log2(1 + abundance in {spec.units})"
    else:
        view, display_unit = matrix, spec.units
    check("Rendering distributions and missingness")
    fig = _matrix_distribution_figure(view, matrix, display_unit)
    figures = [_save_figure(fig, out, "distributions.png")]
    chosen = view.var().dropna().sort_values(ascending=False).head(40).index
    heat = view.loc[:, chosen].iloc[:30]
    if not heat.empty:
        scale = heat.std().replace(0, 1)
        heat = (heat - heat.mean()) / scale
        fig, ax = _matrix_heatmap_figure(heat)
        heat.to_csv(out / "heatmap_values.csv", index_label="sample_id")
        figures.append(_save_figure(fig, out, "feature_profiles.png", dict(ax=ax, xy=[(c,r) for r in range(len(heat)) for c in range(len(heat.columns))], indices=[[matrix.index.get_loc(heat.index[r]), matrix.columns.get_loc(heat.columns[c])] for r in range(len(heat)) for c in range(len(heat.columns))], table=out/"heatmap_values.csv", matrix=out/"validated_matrix.csv", kind="cells", display_transform="feature_zscore_brbg")))
    from .signal_matrix import pca_projection
    complete = view.dropna(axis=1)
    complete = complete.loc[:, complete.std() > 0]
    projection_features = complete.var().sort_values(ascending=False).head(2000).index
    projection = pca_projection(complete.loc[:, projection_features])
    if not projection.empty:
        projection.to_csv(out / "projection.csv", index=False)
        fig, ax = _matrix_projection_figure(projection, len(projection_features))
        figures.append(_save_figure(fig, out, "projection.png", dict(ax=ax, xy=projection[["PC1","PC2"]].to_numpy(), indices=[int(matrix.index.get_loc(v)) for v in projection.sample_id], table=out/"projection.csv", matrix=out/"validated_matrix.csv", kind="samples")))
        limitations.append("PCA point labels are omitted to avoid overlap. Complete sample identities and scores are in projection.csv; the figure selection map retains every plotted sample.")
    else:
        limitations.append("PCA was omitted because no complete variable features were available; no synthetic zero projection is shown.")
    limitations.append(f"Tables cover all supplied rows. Distribution/heatmap figures show at most 30 samples and 40 variable features; PCA uses all samples and the {len(projection_features)} most variable complete features (maximum 2000), standardised per feature.")
    if differential:
        check("Fitting the declared RNA count contrast with PyDESeq2")
        differential_findings, fit_warnings = _differential(spec, matrix, inputs, out)
        findings.extend(differential_findings)
        limitations.extend(f"Model-fitting warning: {message}" for message in fit_warnings)
        figures.append("differential_expression.png")
        limitations.append("Exploratory negative-binomial Wald tests with Benjamini-Hochberg adjusted p-values; no batch/patient covariates are fitted by this single-factor wrapper. Independent biological replicates must be confirmed upstream.")
    else:
        (out / "table_preview.md").write_text(_markdown_table(sample), encoding="utf-8")
    return findings, limitations, figures


def _differential(spec: AssayManifest, matrix: pd.DataFrame, inputs: dict[str, Path], out: Path) -> tuple[list[str], list[str]]:
    if not spec.contrast or not spec.independent_samples or spec.value_kind != "raw_counts":
        raise ValueError("Differential expression needs an explicit independent-sample count contrast.")
    from pydeseq2.dds import DeseqDataSet
    from pydeseq2.ds import DeseqStats
    metadata = _read_table(inputs["metadata"])
    if not {"sample_id", spec.group_column} <= set(metadata):
        raise ValueError("Metadata must contain sample_id and the declared group_column.")
    _ids(metadata.sample_id, "Metadata sample IDs")
    metadata = metadata.set_index("sample_id")
    if set(metadata.index) != set(matrix.index):
        raise ValueError("Metadata must match every matrix sample exactly; no samples are silently dropped.")
    metadata = metadata.loc[matrix.index]
    groups = metadata[spec.group_column]
    if set(groups) != set(spec.contrast) or (groups.value_counts() < 3).any():
        raise ValueError("This wrapper requires exactly the two declared groups with at least three independent samples each.")
    for col in metadata:
        if col != spec.group_column and any(token in col.lower() for token in ("patient", "subject", "batch", "paired", "time")):
            raise ValueError("Patient/batch/time covariates require a reviewed multifactor workflow, not this single-factor wrapper.")
    counts = matrix.loc[:, matrix.sum() >= 10].astype(int)
    if counts.shape[1] < 10:
        raise ValueError("At least ten features with total count >= 10 are required for this dispersion-fitting workflow.")
    design = pd.DataFrame({"condition": groups}, index=matrix.index)
    with warnings.catch_warnings(record=True) as captured:
        warnings.simplefilter("always")
        dds = DeseqDataSet(counts=counts, metadata=design, design="~condition", refit_cooks=True, n_cpus=1, quiet=True)
        dds.deseq2()
        stats = DeseqStats(dds, contrast=["condition", *spec.contrast], n_cpus=1, quiet=True)
        stats.summary()
    fit_warnings = list(dict.fromkeys(str(item.message) for item in captured))
    results = stats.results_df.rename_axis("feature_id").reset_index()
    results.to_csv(out / "differential_expression.csv", index=False)
    finite = np.isfinite(results.log2FoldChange) & np.isfinite(results.padj)
    if not finite.any():
        raise ValueError("The count model produced no finite adjusted-p-value/effect estimates; no completed contrast was published.")
    significant = finite & (results.padj < 0.05)
    (out / "table_preview.md").write_text(_markdown_table(results.sort_values("padj", na_position="last")), encoding="utf-8")
    (out / "model_diagnostics.json").write_text(json.dumps({"model": "PyDESeq2", "design": "~condition", "contrast": spec.contrast,
        "fitted_features": len(results), "finite_adjusted_estimates": int(finite.sum()), "warnings": fit_warnings}, indent=2), encoding="utf-8")
    fig, ax = _differential_figure(results, spec.contrast)
    _save_figure(fig, out, "differential_expression.png", dict(ax=ax, xy=np.column_stack((results.loc[finite,"log2FoldChange"], -np.log10(results.loc[finite,"padj"].clip(lower=1e-300)))), indices=[int(matrix.columns.get_loc(v)) for v in results.loc[finite,"feature_id"]], table=out/"differential_expression.csv", matrix=out/"validated_matrix.csv", kind="columns"))
    return [f"PyDESeq2 fitted {counts.shape[1]} count features; {int(significant.sum())} had adjusted p < 0.05 for {spec.contrast[0]} versus {spec.contrast[1]}. {int((~finite).sum())} features had no finite adjusted effect/test estimate. This is not evidence of clinical diagnostic performance."], fit_warnings


def run_assay_table(manifest_path: str | Path, output_dir: str | Path, *, differential: bool = False,
                    cancel_event: Any = None, progress_callback: Any = None) -> dict[str, Any]:
    import matplotlib
    matplotlib.use("Agg")
    def check(message: str) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Assay analysis cancelled; no completed output was published.")
        if progress_callback:
            progress_callback({"stage": "assay_analysis", "message": message})
    check("Validating the declared assay and input schema")
    spec, inputs = read_manifest(manifest_path)
    def input_hashes() -> dict[str, str]:
        hashes = {}
        for name, path in inputs.items():
            with path.open("rb") as stream:
                hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        return hashes
    initial_hashes = input_hashes()
    out = Path(output_dir).resolve()
    if out.exists():
        raise ValueError("Output directory already exists; use a new run directory to preserve report history.")
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = out.parent / f".partial-{uuid4().hex}"
    staging.mkdir()
    try:
        table = _read_table(inputs["table"])
        if spec.value_kind in {"partitions", "cell_counts"}:
            if differential:
                raise ValueError("Count quantification does not support RNA differential expression.")
            findings, limitations, figures = _count_assay(spec, table, staging)
        else:
            findings, limitations, figures = _matrix(spec, table, staging, inputs, check, differential)
        check("Publishing the scientific report and its figures")
        if input_hashes() != initial_hashes:
            raise ValueError("Input tables changed during analysis; no completed report was published. Reinspect the source before retrying.")
        packages = {}
        for package in ("numpy", "pandas", "scipy", "statsmodels", "matplotlib", "pydeseq2"):
            try:
                packages[package] = version(package)
            except PackageNotFoundError:
                continue
        provenance: dict[str, Any] = {"manifest": spec.model_dump(), "inputs": {}, "package_versions": packages,
                                      "generated_at": datetime.now(timezone.utc).isoformat()}
        for name, path in inputs.items():
            provenance["inputs"][name] = {"name": path.name, "sha256": initial_hashes[name]}
        (staging / "provenance.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
        title = spec.assay.replace("-", " ").title() + (" Differential Expression" if differential else " Quantification and QC")
        lines = [f"# {title}", "", *( ["**Synthetic tutorial data. Not a patient or clinical result.**", ""] if spec.synthetic else []),
                 "## Findings", "", *[f"- {item}" for item in findings], "", "## Measurements", "",
                 (staging / "table_preview.md").read_text(), "", ("Preview: eight features ranked by adjusted p-value; full effect estimates and test results are in differential_expression.csv." if differential else "Preview: first eight observations; complete measurements are available in the CSV outputs."), "", "## Figures", ""]
        for name in figures:
            lines += [f"![{name.removesuffix('.png').replace('_', ' ').title()}]({name})", ""]
        lines += ["## Interpretation Limits", "", *[f"- {item}" for item in limitations], "", "## Next Question", "",
                  "Review sample completeness and experimental design before choosing a contrast or follow-up assay. No additional analysis has been started.", ""]
        (staging / "report.md").write_text("\n".join(lines), encoding="utf-8")
        (staging / "table_preview.md").unlink()
        (staging / ".complete.json").write_text(json.dumps({"engine": "assay_tables", "version": 1}), encoding="utf-8")
        staging.rename(out)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {"output_dir": str(out), "report_path": str(out / "report.md"), "findings": findings,
            "limitations": limitations, "generated_files": [str(p) for p in sorted(out.iterdir()) if not p.name.startswith(".")]}

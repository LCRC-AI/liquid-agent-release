from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from liquidbiopsy_agent.utils.storage import resolve_data_path
from liquidbiopsy_agent.visualization.cfdna_raw_signal_suite import (
    _guess_column,
    _load_cnv_signal_tables,
    _load_coverage_signal_tables,
    _load_interval_annotation_table,
    _load_label_map,
    _load_longitudinal_variants,
    _load_longitudinal_visits,
    _load_sample_time_table,
    _load_variant_input,
    _longitudinal_availability,
    _longitudinal_identity,
    _longitudinal_text,
    _read_longitudinal_table,
    _read_table,
    _sample_bin_matrix_from_cnv_dir,
    _sample_bin_matrix_from_coverage_input,
    _summarize_signal_over_annotations,
    _summarize_bigbed_track_files,
    _segment_longitudinal_visits,
)

from .cfdna_analysis import _group_numeric_summary, _rank_feature_effects, _robust_z


def _to_data_path(path_value: str | Path, *, path_kind: str, must_exist: bool) -> Path:
    return resolve_data_path(path_value, path_kind=path_kind, must_exist=must_exist)


def _write_summary_text(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def analyze_cfdna_raw_fragmentomics(
    *,
    frag_dir: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw fragment analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    frag_path = _to_data_path(frag_dir, path_kind="fragmentomics dir", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    hist_files = sorted(p for p in frag_path.glob("*_length_hist.parquet") if p.is_file())
    if not hist_files:
        raise ValueError(f"No *_length_hist.parquet found in: {frag_path}")

    rows: list[dict[str, Any]] = []
    for hist_path in hist_files:
        sid = hist_path.name.replace("_length_hist.parquet", "")
        df = pd.read_parquet(hist_path)
        needed = {"bin_start", "bin_end", "count"}
        if df.empty or not needed.issubset(set(df.columns)):
            continue
        work = df.loc[:, ["bin_start", "bin_end", "count"]].copy()
        work["bin_start"] = pd.to_numeric(work["bin_start"], errors="coerce")
        work["bin_end"] = pd.to_numeric(work["bin_end"], errors="coerce")
        work["count"] = pd.to_numeric(work["count"], errors="coerce")
        work = work.dropna(subset=["bin_start", "bin_end", "count"])
        if work.empty:
            continue
        mids = ((work["bin_start"] + work["bin_end"]) / 2.0).to_numpy(dtype=np.float32)
        counts = work["count"].to_numpy(dtype=np.float32)
        total = float(max(counts.sum(), 1.0))
        rows.append(
            {
                "sample_id": sid,
                "label": label_map.get(sid, "Unknown"),
                "mean_length": float(np.average(mids, weights=counts)),
                "short_fragment_ratio": float(counts[(mids >= 100) & (mids <= 150)].sum() / total),
                "mono_nucleosome_ratio": float(counts[(mids >= 150) & (mids <= 190)].sum() / total),
                "di_nucleosome_ratio": float(counts[(mids >= 300) & (mids <= 380)].sum() / total),
                "periodicity_window_mass": float(counts[(mids >= 80) & (mids <= 240)].sum() / total),
                "n_hist_bins": int(work.shape[0]),
            }
        )
    if not rows:
        raise ValueError(f"No usable fragment histograms in: {frag_path}")

    sample_summary = pd.DataFrame(rows).sort_values("sample_id").reset_index(drop=True)
    sample_summary["fragment_burden_outlier_score"] = _robust_z(sample_summary["short_fragment_ratio"].to_numpy(dtype=np.float32))
    sample_summary["is_fragment_outlier"] = np.abs(sample_summary["fragment_burden_outlier_score"]) >= 3.0
    grouped = _group_numeric_summary(
        sample_summary,
        label_col="label",
        numeric_cols=[
            "mean_length",
            "short_fragment_ratio",
            "mono_nucleosome_ratio",
            "di_nucleosome_ratio",
            "periodicity_window_mass",
        ],
    )

    sample_csv = out_dir / "cfdna_raw_fragment__sample_summary.csv"
    grouped_csv = out_dir / "cfdna_raw_fragment__grouped_summary.csv"
    sample_summary.to_csv(sample_csv, index=False)
    if not grouped.empty:
        grouped.to_csv(grouped_csv, index=False)

    summary = {
        "samples": int(sample_summary.shape[0]),
        "labels_provided": labels_path is not None,
        "sample_summary_csv": str(sample_csv),
        "grouped_summary_csv": str(grouped_csv) if not grouped.empty else None,
        "outlier_samples": sample_summary.loc[sample_summary["is_fragment_outlier"], "sample_id"].astype(str).tolist(),
    }
    summary_json = out_dir / "cfdna_raw_fragment__analysis_summary.json"
    summary_txt = out_dir / "cfdna_raw_fragment__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(
        summary_txt,
        [
            f"Samples: {summary['samples']}",
            f"Labels provided: {summary['labels_provided']}",
            f"Outliers: {len(summary['outlier_samples'])}",
        ],
    )
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def analyze_cfdna_raw_genomewide_signal(
    *,
    output_dir: str | Path,
    cnv_dir: str | Path | None = None,
    coverage_input: str | Path | None = None,
    coverage_format: str | None = None,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    max_samples: int = 80,
    target_bins: int = 256,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw genomewide analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    source: str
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

    matrix = matrix_df.copy()
    values = matrix.to_numpy(dtype=np.float32)
    sample_summary = pd.DataFrame(
        {
            "sample_id": matrix.index.astype(str),
            "label": pd.Series(matrix.index, index=matrix.index).map(label_map).fillna("Unknown").to_numpy(),
            "mean_signal": values.mean(axis=1),
            "mean_abs_signal": np.abs(values).mean(axis=1),
            "std_signal": values.std(axis=1),
            "max_signal": values.max(axis=1),
            "min_signal": values.min(axis=1),
        }
    )
    sample_summary["signal_outlier_score"] = _robust_z(sample_summary["mean_abs_signal"].to_numpy(dtype=np.float32))
    sample_summary["is_signal_outlier"] = np.abs(sample_summary["signal_outlier_score"]) >= 3.0

    grouped = _group_numeric_summary(
        sample_summary,
        label_col="label",
        numeric_cols=["mean_signal", "mean_abs_signal", "std_signal", "max_signal", "min_signal"],
    )

    top_bins = matrix.var(axis=0).sort_values(ascending=False).head(min(50, matrix.shape[1]))
    top_bin_df = pd.DataFrame({"bin": top_bins.index.astype(str), "variance": top_bins.to_numpy(dtype=np.float32)})
    matrix_with_label = matrix.copy()
    matrix_with_label.insert(0, "label", sample_summary.set_index("sample_id").loc[matrix.index, "label"].astype(str).to_numpy())
    for label_name, part in matrix_with_label.groupby("label"):
        means = part.drop(columns=["label"]).mean(axis=0)
        top_bin_df[f"mean__{label_name}"] = top_bin_df["bin"].map(means.to_dict())

    sample_csv = out_dir / "cfdna_raw_signal__sample_summary.csv"
    grouped_csv = out_dir / "cfdna_raw_signal__grouped_summary.csv"
    top_bins_csv = out_dir / "cfdna_raw_signal__top_variable_bins.csv"
    matrix_csv = out_dir / "cfdna_raw_signal__sample_bin_matrix.csv"
    sample_summary.to_csv(sample_csv, index=False)
    matrix.to_csv(matrix_csv)
    if not grouped.empty:
        grouped.to_csv(grouped_csv, index=False)
    top_bin_df.to_csv(top_bins_csv, index=False)

    summary = {
        "source": source,
        "samples": int(sample_summary.shape[0]),
        "bins": int(matrix.shape[1]),
        "labels_provided": labels_path is not None,
        "sample_summary_csv": str(sample_csv),
        "grouped_summary_csv": str(grouped_csv) if not grouped.empty else None,
        "top_variable_bins_csv": str(top_bins_csv),
        "sample_bin_matrix_csv": str(matrix_csv),
        "outlier_samples": sample_summary.loc[sample_summary["is_signal_outlier"], "sample_id"].astype(str).tolist(),
    }
    summary_json = out_dir / "cfdna_raw_signal__analysis_summary.json"
    summary_txt = out_dir / "cfdna_raw_signal__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(
        summary_txt,
        [
            f"Source: {source}",
            f"Samples: {summary['samples']}",
            f"Bins retained: {summary['bins']}",
        ],
    )
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def analyze_cfdna_raw_regions(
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
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw region analysis output dir", must_exist=False)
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

    sample_region = (
        work.groupby([sample_col, "label", row_col], as_index=False)[signal_col]
        .mean(numeric_only=True)
        .rename(columns={sample_col: "sample_id", row_col: "region_id", signal_col: "mean_signal"})
    )
    region_summary = (
        sample_region.groupby("region_id", as_index=False)
        .agg(
            n_samples=("sample_id", "nunique"),
            mean_signal=("mean_signal", "mean"),
            std_signal=("mean_signal", lambda s: float(pd.to_numeric(s, errors="coerce").std(ddof=0))),
            mean_abs_signal=("mean_signal", lambda s: float(np.abs(pd.to_numeric(s, errors="coerce")).mean())),
        )
        .sort_values(["mean_abs_signal", "n_samples"], ascending=[False, False])
        .reset_index(drop=True)
    )
    grouped = _group_numeric_summary(sample_region, label_col="label", numeric_cols=["mean_signal"])
    effect_df = _rank_feature_effects(
        sample_region.pivot_table(index=["sample_id", "label"], columns="region_id", values="mean_signal", fill_value=0.0).reset_index(),
        label_col="label",
        value_cols=[c for c in sample_region["region_id"].astype(str).unique().tolist()],
        max_features=40,
    )

    sample_csv = out_dir / "cfdna_raw_regions__sample_region_summary.csv"
    region_csv = out_dir / "cfdna_raw_regions__region_summary.csv"
    grouped_csv = out_dir / "cfdna_raw_regions__grouped_summary.csv"
    effects_csv = out_dir / "cfdna_raw_regions__top_region_effects.csv"
    sample_region.to_csv(sample_csv, index=False)
    region_summary.to_csv(region_csv, index=False)
    if not grouped.empty:
        grouped.to_csv(grouped_csv, index=False)
    if not effect_df.empty:
        effect_df.to_csv(effects_csv, index=False)

    summary = {
        "samples": int(sample_region["sample_id"].nunique()),
        "regions": int(region_summary.shape[0]),
        "labels_provided": labels_path is not None,
        "sample_region_summary_csv": str(sample_csv),
        "region_summary_csv": str(region_csv),
        "grouped_summary_csv": str(grouped_csv) if not grouped.empty else None,
        "top_region_effects_csv": str(effects_csv) if not effect_df.empty else None,
    }
    summary_json = out_dir / "cfdna_raw_regions__analysis_summary.json"
    summary_txt = out_dir / "cfdna_raw_regions__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(summary_txt, [f"Samples: {summary['samples']}", f"Regions: {summary['regions']}"])
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def analyze_cfdna_raw_variants(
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
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw variant analysis output dir", must_exist=False)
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
    grouped = _group_numeric_summary(sample_summary, label_col="label", numeric_cols=["n_variants", "median_vaf", "mean_vaf", "max_vaf"])

    gene_summary = pd.DataFrame()
    if "gene" in variants.columns and variants["gene"].notna().any():
        gene_summary = (
            variants.dropna(subset=["gene"])
            .groupby("gene", as_index=False)
            .agg(n_variants=("vaf", "count"), mean_vaf=("vaf", "mean"), max_vaf=("vaf", "max"))
            .sort_values(["n_variants", "mean_vaf"], ascending=[False, False])
            .head(50)
        )

    sample_csv = out_dir / "cfdna_raw_variants__sample_summary.csv"
    grouped_csv = out_dir / "cfdna_raw_variants__grouped_summary.csv"
    gene_csv = out_dir / "cfdna_raw_variants__gene_summary.csv"
    variant_csv = out_dir / "cfdna_raw_variants__vaf_rows.csv"
    variants.to_csv(variant_csv, index=False)
    sample_summary.to_csv(sample_csv, index=False)
    if not grouped.empty:
        grouped.to_csv(grouped_csv, index=False)
    if not gene_summary.empty:
        gene_summary.to_csv(gene_csv, index=False)

    summary = {
        "samples": int(sample_summary.shape[0]),
        "variants": int(variants.shape[0]),
        "labels_provided": labels_path is not None,
        "sample_summary_csv": str(sample_csv),
        "grouped_summary_csv": str(grouped_csv) if not grouped.empty else None,
        "gene_summary_csv": str(gene_csv) if not gene_summary.empty else None,
        "vaf_rows_csv": str(variant_csv),
    }
    summary_json = out_dir / "cfdna_raw_variants__analysis_summary.json"
    summary_txt = out_dir / "cfdna_raw_variants__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(summary_txt, [f"Samples: {summary['samples']}", f"Variants: {summary['variants']}"])
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def analyze_cfdna_raw_longitudinal_vaf(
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
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw longitudinal variant analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    variant_path = _to_data_path(variant_input, path_kind="variant input", must_exist=True)
    time_path = _to_data_path(sample_time_table, path_kind="sample time table", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    label_map = {}
    if labels_path is not None:
        labels = _read_longitudinal_table(labels_path)
        if sample_id_col not in labels or label_col not in labels:
            raise ValueError("Longitudinal labels table must contain its declared sample and label columns.")
        identifiers = labels[sample_id_col].map(lambda value: _longitudinal_identity(value, "label sample ID"))
        if identifiers.duplicated().any():
            raise ValueError("Duplicate or conflicting label sample IDs.")
        label_map = dict(zip(identifiers, labels[label_col].map(_longitudinal_text)))

    # Reuse the strict trajectory input and evaluability conventions without
    # producing a figure or treating reported statuses as clinical truth.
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
    if time_value_col in variants:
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
        .agg(n_variants=("vaf", "count"),
             measured_median_vaf=("vaf", "median"), measured_mean_vaf=("vaf", "mean"), measured_max_vaf=("vaf", "max"),
             n_variant_rows=("vaf_row_status", "size"),
             n_invalid_vaf_rows=("vaf_row_status", lambda values: int(values.eq("invalid_vaf").sum())),
             n_missing_vaf_rows=("vaf_row_status", lambda values: int(values.eq("missing_vaf").sum())))
    )
    sample_summary = time_df.merge(measured, on="sample_id", how="left", validate="one_to_one")
    for column in ("n_variants", "n_variant_rows", "n_invalid_vaf_rows", "n_missing_vaf_rows"):
        sample_summary[column] = sample_summary[column].fillna(0).astype(int)
    sample_summary["availability"] = sample_summary.apply(_longitudinal_availability, axis=1)
    sample_summary = _segment_longitudinal_visits(sample_summary)
    patient_counts = sample_summary.groupby("patient_id", sort=False).size()
    if patient_counts.lt(2).any():
        raise ValueError("Every longitudinal patient requires >=2 declared visits.")
    if not sample_summary["availability"].eq("observed").any():
        raise ValueError("No usable observed VAF data after visit/QC masking.")
    sample_summary["label"] = sample_summary["sample_id"].map(lambda sid: label_map.get(str(sid), "Unknown"))

    patient_rows: list[dict[str, Any]] = []
    for patient_id, part in sample_summary.groupby("patient_id"):
        ordered = part.sort_values(["time_sort", "sample_id"]).reset_index(drop=True)
        declared_assay = False
        if {"assay_version", "detection_threshold"}.issubset(ordered):
            try:
                ordered["assay_version"].map(lambda value: _longitudinal_identity(value, "assay version"))
                threshold = pd.to_numeric(ordered["detection_threshold"], errors="coerce")
                declared_assay = bool(np.isfinite(threshold.to_numpy(dtype=float)).all() and threshold.between(0, 1).all())
            except ValueError:
                pass
        continuous = bool(ordered["availability"].eq("observed").all() and ordered["segment_id"].nunique() == 1)
        comparable = declared_assay and continuous
        patient_rows.append(
            {
                "patient_id": str(patient_id),
                "n_timepoints": int(ordered.shape[0]),
                "n_observed_timepoints": int(ordered["availability"].eq("observed").sum()),
                "n_unavailable_timepoints": int(ordered["availability"].ne("observed").sum()),
                "n_assay_transitions": int(ordered["assay_transition"].sum()),
                "first_time": str(ordered.loc[0, "time_label"]),
                "last_time": str(ordered.loc[ordered.shape[0] - 1, "time_label"]),
                "delta_median_vaf": float(ordered.iloc[-1]["median_vaf"] - ordered.iloc[0]["median_vaf"]) if comparable else np.nan,
                "delta_max_vaf": float(ordered.iloc[-1]["max_vaf"] - ordered.iloc[0]["max_vaf"]) if comparable else np.nan,
                "delta_evaluability": ("same_continuous_assay_segment" if comparable else
                                       "withheld_assay_comparability_not_declared" if not declared_assay else
                                       "withheld_unavailable_visit_or_assay_change"),
            }
        )
    patient_summary = pd.DataFrame(patient_rows).sort_values("patient_id").reset_index(drop=True) if patient_rows else pd.DataFrame()

    # Canonical files share the registered, bounded availability proof used by
    # visualization. Legacy CSV names remain available to existing callers.
    canonical_csv = out_dir / "cfdna_raw_variants__longitudinal_summary.csv"
    rows_csv = out_dir / "cfdna_raw_variants__longitudinal_vaf_rows.csv"
    audit_path = out_dir / "cfdna_raw_variants__longitudinal_availability.json"
    limits = ["Missing results are never zero-filled; measured zero does not establish MRD negativity.",
              "Statuses are reported metadata, not clinical truth; numeric time units are not inferred.",
              "Unavailable visits and assay/threshold changes break comparable segments.",
              "Variant sets may differ between visits; summaries are descriptive, not matched-clone trajectories.",
              "Endpoint deltas require reported known assay version and finite 0-1 detection-threshold metadata across one continuous segment; these declarations do not establish clinical calibration."]
    audit = {"time_mode": time_mode, "n_declared_visits": len(sample_summary),
             "n_observed_visits": int(sample_summary["availability"].eq("observed").sum()),
             "availability_counts": {str(key): int(value) for key, value in sample_summary["availability"].value_counts().items()},
             "n_patients_omitted_by_display_limit": 0, "interpretation_limits": limits,
             "optional_metadata_columns": [column for column in time_df if column not in {
                 "sample_id", "patient_id", "time_label", "time_sort", "recorded_order", "time_mode", time_sample_col, time_value_col, time_patient_col}]}
    sample_summary.to_csv(canonical_csv, index=False)
    variants.to_csv(rows_csv, index=False)
    audit_path.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    sample_csv = out_dir / "cfdna_raw_variants__longitudinal_sample_summary.csv"
    patient_csv = out_dir / "cfdna_raw_variants__longitudinal_patient_summary.csv"
    sample_summary.to_csv(sample_csv, index=False)
    if not patient_summary.empty:
        patient_summary.to_csv(patient_csv, index=False)

    summary = {
        "samples": int(sample_summary.shape[0]),
        "n_declared_visits": audit["n_declared_visits"],
        "n_observed_visits": audit["n_observed_visits"],
        "time_mode": time_mode,
        "patients_with_multiple_timepoints": int(patient_summary.shape[0]),
        "patients_with_comparable_endpoint_delta": int(patient_summary["delta_evaluability"].eq("same_continuous_assay_segment").sum()),
        "sample_summary_csv": str(sample_csv),
        "patient_summary_csv": str(patient_csv) if not patient_summary.empty else None,
        "summary_csv": str(canonical_csv),
        "vaf_rows_csv": str(rows_csv),
        "availability_audit_json": str(audit_path),
        "interpretation_limits": limits,
    }
    summary_json = out_dir / "cfdna_raw_variants__longitudinal_analysis_summary.json"
    summary_txt = out_dir / "cfdna_raw_variants__longitudinal_analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(
        summary_txt,
        [
            f"Samples: {summary['samples']}",
            f"Patients with >=2 timepoints: {summary['patients_with_multiple_timepoints']}",
        ],
    )
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def analyze_cfdna_raw_arm_level_burden(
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
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw arm analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    cnv_path = _to_data_path(cnv_dir, path_kind="cnv dir", must_exist=True)
    ann_path = _to_data_path(arm_annotation_table, path_kind="arm annotation table", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    signal_tables = _load_cnv_signal_tables(cnv_path)
    annotation_df = _load_interval_annotation_table(
        ann_path,
        chrom_col=arm_chrom_col,
        start_col=arm_start_col,
        end_col=arm_end_col,
        name_col=arm_label_col,
        path_kind="arm annotation table",
    )
    overlaps = _summarize_signal_over_annotations(signal_tables, annotation_df)
    overlaps["label"] = overlaps["sample_id"].map(lambda sid: label_map.get(str(sid), "Unknown"))
    grouped = _group_numeric_summary(overlaps, label_col="label", numeric_cols=["mean_signal", "mean_abs_signal", "coverage_fraction"])

    arm_summary = (
        overlaps.groupby("region_name", as_index=False)
        .agg(
            n_samples=("sample_id", "nunique"),
            mean_signal=("mean_signal", "mean"),
            mean_abs_signal=("mean_abs_signal", "mean"),
            mean_coverage_fraction=("coverage_fraction", "mean"),
        )
        .sort_values(["mean_abs_signal", "n_samples"], ascending=[False, False])
        .reset_index(drop=True)
    )
    pivot = overlaps.pivot_table(index=["sample_id", "label"], columns="region_name", values="mean_signal", fill_value=0.0).reset_index()
    effect_df = _rank_feature_effects(
        pivot,
        label_col="label",
        value_cols=[c for c in pivot.columns if c not in {"sample_id", "label"}],
        max_features=40,
    )

    overlap_csv = out_dir / "cfdna_raw_arm_level__sample_arm_summary.csv"
    arm_csv = out_dir / "cfdna_raw_arm_level__arm_summary.csv"
    grouped_csv = out_dir / "cfdna_raw_arm_level__grouped_summary.csv"
    effects_csv = out_dir / "cfdna_raw_arm_level__top_arm_effects.csv"
    overlaps.to_csv(overlap_csv, index=False)
    arm_summary.to_csv(arm_csv, index=False)
    if not grouped.empty:
        grouped.to_csv(grouped_csv, index=False)
    if not effect_df.empty:
        effect_df.to_csv(effects_csv, index=False)

    summary = {
        "samples": int(overlaps["sample_id"].nunique()),
        "arms": int(arm_summary.shape[0]),
        "sample_arm_summary_csv": str(overlap_csv),
        "arm_summary_csv": str(arm_csv),
        "grouped_summary_csv": str(grouped_csv) if not grouped.empty else None,
        "top_arm_effects_csv": str(effects_csv) if not effect_df.empty else None,
    }
    summary_json = out_dir / "cfdna_raw_arm_level__analysis_summary.json"
    summary_txt = out_dir / "cfdna_raw_arm_level__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(summary_txt, [f"Samples: {summary['samples']}", f"Arms: {summary['arms']}"])
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def analyze_cfdna_raw_end_motifs(
    *,
    end_motif_table: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    motif_sample_col: str = "sample_id",
    motif_col: str = "motif",
    motif_value_col: str = "count",
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw end-motif analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    motif_path = _to_data_path(end_motif_table, path_kind="end motif table", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    df = _read_table(motif_path)
    required = {motif_sample_col, motif_col, motif_value_col}
    if not required.issubset(set(df.columns)):
        missing = ", ".join(sorted(required - set(df.columns)))
        raise ValueError(f"end_motif_table missing required columns: {missing}")
    work = df.loc[:, [motif_sample_col, motif_col, motif_value_col]].copy()
    work[motif_sample_col] = work[motif_sample_col].astype(str)
    work[motif_col] = work[motif_col].astype(str)
    work[motif_value_col] = pd.to_numeric(work[motif_value_col], errors="coerce")
    work = work.dropna(subset=[motif_sample_col, motif_col, motif_value_col])
    if work.empty:
        raise ValueError(f"No usable rows in end motif table: {motif_path}")
    work["label"] = work[motif_sample_col].map(lambda sid: label_map.get(str(sid), "Unknown"))
    work["sample_total"] = work.groupby(motif_sample_col)[motif_value_col].transform("sum")
    work["normalized_value"] = work[motif_value_col] / work["sample_total"].clip(lower=1.0)

    motif_summary = (
        work.groupby(motif_col, as_index=False)
        .agg(
            n_samples=(motif_sample_col, "nunique"),
            total_value=(motif_value_col, "sum"),
            mean_normalized_value=("normalized_value", "mean"),
        )
        .sort_values(["mean_normalized_value", "total_value"], ascending=[False, False])
        .reset_index(drop=True)
    )
    pivot = work.pivot_table(index=[motif_sample_col, "label"], columns=motif_col, values="normalized_value", fill_value=0.0).reset_index()
    effect_df = _rank_feature_effects(
        pivot,
        label_col="label",
        value_cols=[c for c in pivot.columns if c not in {motif_sample_col, "label"}],
        max_features=40,
    )

    motif_rows_csv = out_dir / "cfdna_raw_end_motifs__rows.csv"
    motif_summary_csv = out_dir / "cfdna_raw_end_motifs__motif_summary.csv"
    effects_csv = out_dir / "cfdna_raw_end_motifs__top_motif_effects.csv"
    work.to_csv(motif_rows_csv, index=False)
    motif_summary.to_csv(motif_summary_csv, index=False)
    if not effect_df.empty:
        effect_df.to_csv(effects_csv, index=False)

    summary = {
        "samples": int(work[motif_sample_col].nunique()),
        "motifs": int(motif_summary.shape[0]),
        "motif_rows_csv": str(motif_rows_csv),
        "motif_summary_csv": str(motif_summary_csv),
        "top_motif_effects_csv": str(effects_csv) if not effect_df.empty else None,
    }
    summary_json = out_dir / "cfdna_raw_end_motifs__analysis_summary.json"
    summary_txt = out_dir / "cfdna_raw_end_motifs__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(summary_txt, [f"Samples: {summary['samples']}", f"Motifs: {summary['motifs']}"])
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def analyze_cfdna_raw_timeline_signal(
    *,
    sample_time_table: str | Path,
    output_dir: str | Path,
    cnv_dir: str | Path | None = None,
    coverage_input: str | Path | None = None,
    coverage_format: str | None = None,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    time_sample_col: str = "sample_id",
    time_value_col: str = "timepoint",
    time_patient_col: str | None = "patient_id",
    max_samples: int = 120,
    target_bins: int = 128,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw timeline analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    time_path = _to_data_path(sample_time_table, path_kind="sample time table", must_exist=True)
    labels_path = _to_data_path(labels_table, path_kind="labels table", must_exist=True) if labels_table else None
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    source: str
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

    time_df = _load_sample_time_table(
        time_path,
        sample_col=time_sample_col,
        time_col=time_value_col,
        patient_col=time_patient_col,
    )
    meta = time_df[time_df["sample_id"].astype(str).isin(matrix_df.index.astype(str))].copy()
    if meta.empty:
        raise ValueError("No overlapping sample_ids between sample_time_table and the supplied signal inputs.")
    meta["label"] = meta["sample_id"].map(lambda sid: label_map.get(str(sid), "Unknown"))
    meta = meta.sort_values(["patient_id", "time_sort", "sample_id"]).reset_index(drop=True)
    matrix_sorted = matrix_df.loc[meta["sample_id"].tolist(), :].copy()
    values = matrix_sorted.to_numpy(dtype=np.float32)
    sample_summary = meta.copy()
    sample_summary["mean_signal"] = values.mean(axis=1)
    sample_summary["mean_abs_signal"] = np.abs(values).mean(axis=1)
    sample_summary["std_signal"] = values.std(axis=1)

    patient_rows: list[dict[str, Any]] = []
    for patient_id, part in sample_summary.groupby("patient_id"):
        ordered = part.sort_values(["time_sort", "sample_id"]).reset_index(drop=True)
        if ordered.shape[0] < 2:
            continue
        patient_rows.append(
            {
                "patient_id": str(patient_id),
                "n_timepoints": int(ordered.shape[0]),
                "delta_mean_abs_signal": float(ordered.loc[ordered.shape[0] - 1, "mean_abs_signal"] - ordered.loc[0, "mean_abs_signal"]),
                "delta_std_signal": float(ordered.loc[ordered.shape[0] - 1, "std_signal"] - ordered.loc[0, "std_signal"]),
            }
        )
    patient_summary = pd.DataFrame(patient_rows).sort_values("patient_id").reset_index(drop=True) if patient_rows else pd.DataFrame()

    sample_csv = out_dir / "cfdna_raw_timeline__sample_summary.csv"
    patient_csv = out_dir / "cfdna_raw_timeline__patient_summary.csv"
    matrix_csv = out_dir / "cfdna_raw_timeline__sample_bin_matrix.csv"
    sample_summary.to_csv(sample_csv, index=False)
    matrix_sorted.to_csv(matrix_csv)
    if not patient_summary.empty:
        patient_summary.to_csv(patient_csv, index=False)

    summary = {
        "source": source,
        "samples": int(sample_summary.shape[0]),
        "patients_with_multiple_timepoints": int(patient_summary.shape[0]),
        "sample_summary_csv": str(sample_csv),
        "patient_summary_csv": str(patient_csv) if not patient_summary.empty else None,
        "sample_bin_matrix_csv": str(matrix_csv),
    }
    summary_json = out_dir / "cfdna_raw_timeline__analysis_summary.json"
    summary_txt = out_dir / "cfdna_raw_timeline__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(
        summary_txt,
        [
            f"Source: {source}",
            f"Samples: {summary['samples']}",
            f"Patients with >=2 timepoints: {summary['patients_with_multiple_timepoints']}",
        ],
    )
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def _bigwig_coverage(path: Path) -> dict[str, Any]:
    from math import isfinite
    from liquidbiopsy_agent.preprocessing.signal_inputs import _require_pybigwig

    with _require_pybigwig().open(str(path)) as track:
        if not track.isBigWig():
            raise ValueError("The file header does not identify a BigWig.")
        chroms = track.chroms()
        span = sum(chroms.values())
        stored = track.header()["nBasesCovered"]
        if not 0 <= stored <= span or not span:
            raise ValueError("The stored base count is incompatible with the declared reference span.")
        zero = nonzero = nonfinite = 0
        # Tiled interval reads bound memory for dense tracks. Clip records that
        # straddle adjacent tiles so one stored base contributes only once.
        for chrom, length in chroms.items():
            for start in range(0, length, 250_000):
                stop = min(length, start + 250_000)
                previous_end = start
                for left, right, value in track.intervals(chrom, start, stop) or ():
                    left, right = max(start, left), min(stop, right)
                    if left < previous_end or right <= left:
                        raise ValueError("Overlapping or invalid BigWig intervals prevent a disjoint coverage summary.")
                    previous_end = right
                    if not isfinite(value):
                        nonfinite += right - left
                    elif value == 0:
                        zero += right - left
                    else:
                        nonzero += right - left
        if zero + nonzero + nonfinite != stored:
            raise ValueError("BigWig interval coverage disagrees with its header.")
    return {"file_name": path.name, "declared_contigs": len(chroms), "declared_span_bp": span,
            "stored_bp": stored, "unstored_bp": span - stored, "stored_fraction": stored / span,
            "explicit_zero_bp": zero, "finite_nonzero_bp": nonzero, "stored_nonfinite_bp": nonfinite, "coverage_status": "verified"}


def analyze_browser_track_inputs(
    *,
    browser_track_inputs: list[str | Path],
    output_dir: str | Path,
) -> dict[str, Any]:
    from liquidbiopsy_agent.visualization.cfdna_raw_signal_suite import _TRACK_TYPE_MAP, _collect_track_files

    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw browser-track analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)

    files: list[Path] = []
    for raw in browser_track_inputs:
        resolved = _to_data_path(raw, path_kind="browser track input", must_exist=True)
        files.extend(_collect_track_files(resolved))
    deduped = sorted({p.resolve() for p in files})
    if not deduped:
        raise ValueError("No supported browser-track inputs were found.")

    rows: list[dict[str, Any]] = []
    for path in deduped:
        lower = path.name.lower()
        suffix = next((s for s in _TRACK_TYPE_MAP if lower.endswith(s)), None)
        rows.append(
            {
                "file_name": path.name,
                "local_path": str(path),
                "track_type": _TRACK_TYPE_MAP.get(suffix, "unknown"),
            }
        )
    manifest = pd.DataFrame(rows)
    type_summary = manifest.groupby("track_type", as_index=False).agg(n_files=("file_name", "count")).sort_values("n_files", ascending=False)
    bigbed_track_summary, bigbed_chrom_summary, bigbed_warnings = _summarize_bigbed_track_files(deduped)

    manifest_csv = out_dir / "cfdna_raw_browser_tracks__manifest.csv"
    type_csv = out_dir / "cfdna_raw_browser_tracks__type_summary.csv"
    manifest.to_csv(manifest_csv, index=False)
    type_summary.to_csv(type_csv, index=False)
    coverage_rows = []
    coverage_warnings = []
    for path in deduped:
        if path.suffix.lower() in {".bw", ".bigwig"}:
            try:
                coverage_rows.append(_bigwig_coverage(path))
            except (ImportError, OSError, RuntimeError, ValueError):
                coverage_rows.append({"file_name": path.name, "coverage_status": "unavailable"})
                coverage_warnings.append("A BigWig could not be summarized. Check the local coverage table, file format, header and pyBigWig installation.")
    coverage_csv = out_dir / "cfdna_raw_browser_tracks__bigwig_coverage.csv"
    if coverage_rows:
        pd.DataFrame(coverage_rows, columns=[
            "file_name", "declared_contigs", "declared_span_bp", "stored_bp", "unstored_bp", "stored_fraction",
            "explicit_zero_bp", "finite_nonzero_bp", "stored_nonfinite_bp", "coverage_status",
        ]).to_csv(coverage_csv, index=False)
    bigbed_track_summary_csv: Path | None = None
    bigbed_chrom_summary_csv: Path | None = None
    if not bigbed_track_summary.empty:
        bigbed_track_summary_csv = out_dir / "cfdna_raw_browser_tracks__bigbed_track_summary.csv"
        bigbed_track_summary.to_csv(bigbed_track_summary_csv, index=False)
    if not bigbed_chrom_summary.empty:
        bigbed_chrom_summary_csv = out_dir / "cfdna_raw_browser_tracks__bigbed_chromosome_summary.csv"
        bigbed_chrom_summary.to_csv(bigbed_chrom_summary_csv, index=False)

    summary = {
        "tracks": int(manifest.shape[0]),
        "track_types": int(type_summary.shape[0]),
        "manifest_csv": str(manifest_csv),
        "type_summary_csv": str(type_csv),
        "bigbed_tracks_summarized": int(bigbed_track_summary.shape[0]) if not bigbed_track_summary.empty else 0,
    }
    if bigbed_track_summary_csv is not None:
        summary["bigbed_track_summary_csv"] = str(bigbed_track_summary_csv)
    if bigbed_chrom_summary_csv is not None:
        summary["bigbed_chromosome_summary_csv"] = str(bigbed_chrom_summary_csv)
    if coverage_rows:
        summary["bigwig_coverage_csv"] = str(coverage_csv)
        summary["bigwig_coverage_scope"] = (
            "Coverage uses the sum of contig lengths declared by each file. Stored bases include explicit zero "
            "values. Unstored bases have no signal record. The existing fixed-bin signal profile interpolates "
            "over finite stored intervals on their cumulative width axis and omits gaps. The raw-profile pipeline "
            "skips tracks with no finite intervals. Older standalone coverage feature vectors may encode an "
            "empty input as an all-zero placeholder; that placeholder does not indicate measured zero coverage."
        )
    if bigbed_warnings or coverage_warnings:
        summary["warnings"] = [*bigbed_warnings, *coverage_warnings]
    summary_json = out_dir / "cfdna_raw_browser_tracks__analysis_summary.json"
    summary_txt = out_dir / "cfdna_raw_browser_tracks__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(
        summary_txt,
        [
            f"Tracks: {summary['tracks']}",
            f"Track types: {summary['track_types']}",
            f"bigBed tracks summarized: {summary['bigbed_tracks_summarized']}",
            *([f"BigWig coverage tracks: {len(coverage_rows)}", summary["bigwig_coverage_scope"]] if coverage_rows else []),
        ],
    )
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def run_cfdna_raw_signal_analysis_suite(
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
    browser_track_inputs: list[str | Path] | None = None,
    interval_inputs: str | Path | None = None,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA raw-signal analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)

    summary: dict[str, Any] = {
        "output_dir": str(out_dir),
        "modules": {},
    }

    common_label_kwargs = {
        "labels_table": labels_table,
        "sample_id_col": labels_sample_col,
        "label_col": labels_label_col,
    }

    if frag_dir is not None:
        summary["modules"]["fragmentomics"] = analyze_cfdna_raw_fragmentomics(
            frag_dir=frag_dir,
            output_dir=out_dir / "fragmentomics",
            **common_label_kwargs,
        )

    if cnv_dir is not None or (coverage_input is not None and coverage_format is not None):
        summary["modules"]["genomewide_signal"] = analyze_cfdna_raw_genomewide_signal(
            output_dir=out_dir / "genomewide_signal",
            cnv_dir=cnv_dir,
            coverage_input=coverage_input,
            coverage_format=coverage_format,
            **common_label_kwargs,
        )

    if region_signal_table is not None:
        summary["modules"]["regions"] = analyze_cfdna_raw_regions(
            region_signal_table=region_signal_table,
            output_dir=out_dir / "regions",
            region_sample_col=region_sample_col,
            region_position_col=region_position_col,
            region_signal_col=region_signal_col,
            region_group_col=region_group_col,
            region_id_col=region_id_col,
            **common_label_kwargs,
        )

    if variant_input is not None:
        summary["modules"]["variants"] = analyze_cfdna_raw_variants(
            variant_input=variant_input,
            output_dir=out_dir / "variants",
            variant_sample_col=variant_sample_col,
            variant_gene_col=variant_gene_col,
            variant_vaf_col=variant_vaf_col,
            **common_label_kwargs,
        )
        if sample_time_table is not None:
            summary["modules"]["longitudinal_vaf"] = analyze_cfdna_raw_longitudinal_vaf(
                variant_input=variant_input,
                sample_time_table=sample_time_table,
                output_dir=out_dir / "variants_longitudinal",
                time_sample_col=time_sample_col,
                time_value_col=time_value_col,
                time_patient_col=time_patient_col,
                variant_sample_col=variant_sample_col,
                variant_gene_col=variant_gene_col,
                variant_vaf_col=variant_vaf_col,
                **common_label_kwargs,
            )

    if cnv_dir is not None and arm_annotation_table is not None:
        summary["modules"]["arm_level_burden"] = analyze_cfdna_raw_arm_level_burden(
            cnv_dir=cnv_dir,
            arm_annotation_table=arm_annotation_table,
            output_dir=out_dir / "arm_level_burden",
            arm_chrom_col=arm_chrom_col,
            arm_start_col=arm_start_col,
            arm_end_col=arm_end_col,
            arm_label_col=arm_label_col,
            **common_label_kwargs,
        )

    if end_motif_table is not None:
        summary["modules"]["end_motifs"] = analyze_cfdna_raw_end_motifs(
            end_motif_table=end_motif_table,
            output_dir=out_dir / "end_motifs",
            motif_sample_col=motif_sample_col,
            motif_col=motif_col,
            motif_value_col=motif_value_col,
            **common_label_kwargs,
        )

    if sample_time_table is not None and (cnv_dir is not None or (coverage_input is not None and coverage_format is not None)):
        summary["modules"]["timeline_signal"] = analyze_cfdna_raw_timeline_signal(
            sample_time_table=sample_time_table,
            output_dir=out_dir / "timeline_signal",
            cnv_dir=cnv_dir,
            coverage_input=coverage_input,
            coverage_format=coverage_format,
            time_sample_col=time_sample_col,
            time_value_col=time_value_col,
            time_patient_col=time_patient_col,
            **common_label_kwargs,
        )

    if browser_track_inputs:
        summary["modules"]["browser_tracks"] = analyze_browser_track_inputs(
            browser_track_inputs=browser_track_inputs,
            output_dir=out_dir / "browser_tracks",
        )

    if interval_inputs is not None:
        from .interval_qc import analyze_interval_inputs
        summary["modules"]["interval_qc"] = analyze_interval_inputs(
            interval_inputs=interval_inputs, output_dir=out_dir / "interval_qc")
    if not summary["modules"]:
        raise ValueError("No supported raw-signal inputs reached an analysis module. No analysis was completed.")
    summary_path = out_dir / "cfdna_raw_signal_analysis_summary.json"
    summary_txt = out_dir / "cfdna_raw_signal_analysis_summary.txt"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [f"Modules run: {', '.join(summary['modules'].keys()) if summary['modules'] else 'none'}"]
    for name, module_summary in summary["modules"].items():
        items = ", ".join(
            f"{k}={v}"
            for k, v in module_summary.items()
            if isinstance(v, (str, int, float, bool)) and not str(k).endswith(("csv", "json", "txt"))
        )
        lines.append(f"- {name}: {items}")
    _write_summary_text(summary_txt, lines)
    summary["summary_json"] = str(summary_path)
    summary["summary_txt"] = str(summary_txt)
    return summary

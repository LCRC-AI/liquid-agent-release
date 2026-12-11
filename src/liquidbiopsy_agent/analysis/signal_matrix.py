from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


_SAMPLE_ID_COLUMNS = ("sample_id", "sample", "sampleid", "sample name", "sample_name", "id")
_FEATURE_ID_COLUMNS = (
    "id_ref",
    "id",
    "probe",
    "probe_id",
    "cpg",
    "cpg_id",
    "gene",
    "gene_id",
    "gene_symbol",
    "gene symbol",
    "symbol",
    "feature",
    "feature_id",
    "region",
    "region_id",
)
_FEATURE_ROW_METADATA_COLUMNS = {
    "chromosome",
    "chrom",
    "chr",
    "start",
    "stop",
    "end",
    "strand",
    "gene",
    "geneid",
    "genesymbol",
    "symbol",
    "id",
    "idref",
    "probe",
    "probeid",
    "cpg",
    "cpgid",
    "feature",
    "featureid",
    "region",
    "regionid",
    "name",
    "description",
    "annotation",
}
_KNOWN_LABEL_TOKENS = {
    "crc": "CRC",
    "nc": "NC",
    "normal": "Normal",
    "control": "Control",
    "healthy": "Healthy",
    "tumor": "Tumor",
    "tumour": "Tumor",
    "cancer": "Cancer",
    "hcc": "HCC",
    "pdac": "PDAC",
    "ct": "CT",
}


@dataclass
class LoadedSignalMatrix:
    matrix: pd.DataFrame
    source_kind: str
    value_kind: str
    feature_id_column: str | None
    source_rows_read: int
    source_columns_read: int
    notes: list[str]


def read_table_auto(path: Path, *, nrows: int | None = None) -> pd.DataFrame:
    suffixes = [suffix.lower() for suffix in path.suffixes]
    if ".parquet" in suffixes or path.suffix.lower() == ".pq":
        return pd.read_parquet(path)
    if path.suffix.lower() in {".xlsx", ".xls"}:
        return pd.read_excel(path, nrows=nrows)
    sep = "\t" if any(suffix in {".tsv", ".txt"} for suffix in suffixes) else ","
    return pd.read_csv(path, sep=sep, nrows=nrows)


def infer_signal_matrix_kind(path: str | Path) -> str:
    lower = Path(path).name.lower()
    if any(token in lower for token in ("cnv", "copy", "copynumber", "copy_number", "maskeddepth", "depth")):
        return "cnv_matrix"
    if any(token in lower for token in ("met", "meth", "methyl", "matrixsignalgeo", "epic", "450k", "850k")):
        return "methylation_matrix"
    return "signal_matrix"


def looks_like_signal_matrix_file(path: Path) -> bool:
    lower = path.name.lower()
    if lower.startswith(".") or lower.startswith("._"):
        return False
    if "series_matrix" in lower or "family.soft" in lower:
        return False
    if not lower.endswith((".csv", ".tsv", ".txt", ".csv.gz", ".tsv.gz", ".txt.gz", ".parquet", ".pq", ".xlsx", ".xls")):
        return False
    matrix_tokens = ("matrix", "cpm", "maskeddepth", "depth", "signalgeo", "signal")
    biology_tokens = ("cnv", "copy", "met", "meth", "methyl", "promoter", "gene", "epic", "matrixsignalgeo", "cfdna", "dna")
    return any(token in lower for token in matrix_tokens) and any(token in lower for token in biology_tokens)


def _normalise_column_name(name: str) -> str:
    return re.sub(r"\s+", " ", str(name).strip()).lower()


def _compact_column_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(name).strip().lower())


def _feature_row_metadata_column(name: str) -> bool:
    return _compact_column_name(name) in _FEATURE_ROW_METADATA_COLUMNS


def _safe_feature_names(values: pd.Series, *, fallback_prefix: str = "feature") -> list[str]:
    names = values.astype(str).str.strip()
    if values.isna().any() or names.eq("").any() or names.duplicated().any():
        raise ValueError("Feature IDs must be present and unique; supply an explicit aggregation or identifier policy for duplicate rows.")
    return names.tolist()


def _feature_id_from_coordinate_columns(df: pd.DataFrame) -> tuple[str, pd.Series] | None:
    compact_to_col = {_compact_column_name(col): col for col in df.columns}
    chrom_col = next((compact_to_col[key] for key in ("chromosome", "chrom", "chr") if key in compact_to_col), None)
    start_col = compact_to_col.get("start")
    end_col = compact_to_col.get("end") or compact_to_col.get("stop")
    if chrom_col is None or start_col is None or end_col is None:
        return None
    values = (
        df[chrom_col].astype(str).str.strip()
        + ":"
        + df[start_col].astype(str).str.strip()
        + "-"
        + df[end_col].astype(str).str.strip()
    )
    return "genomic_interval", values


def _feature_id_series_for_feature_rows(df: pd.DataFrame, sample_cols: list[str]) -> tuple[str, pd.Series, list[str]]:
    notes: list[str] = []
    sample_col_set = {str(col) for col in sample_cols}
    normalised_to_col = {_normalise_column_name(col): col for col in df.columns}
    compact_to_col = {_compact_column_name(col): col for col in df.columns}
    for candidate in _FEATURE_ID_COLUMNS:
        col = normalised_to_col.get(candidate) or compact_to_col.get(_compact_column_name(candidate))
        if col is not None and str(col) not in sample_col_set:
            return str(col), df[col], notes

    coordinate_feature = _feature_id_from_coordinate_columns(df)
    if coordinate_feature is not None:
        notes.append("Feature IDs were synthesized from chromosome/start/end coordinate columns.")
        return coordinate_feature[0], coordinate_feature[1], notes

    for col in df.columns:
        if str(col) not in sample_col_set:
            return str(col), df[col], notes
    return str(df.columns[0]), df.iloc[:, 0], notes


def _load_epic_signal_matrix(df: pd.DataFrame, *, max_features: int) -> LoadedSignalMatrix | None:
    columns = [str(col) for col in df.columns]
    id_col = columns[0] if columns else None
    if id_col is None:
        return None
    pairs: list[tuple[str, str, str]] = []
    by_sample: dict[str, dict[str, str]] = {}
    for col in columns[1:]:
        match = re.match(r"(.+?)\s+(Unmethylated|Methylated)\s+Signal(?:\.\d+)?$", col, flags=re.IGNORECASE)
        if not match:
            continue
        sample = re.sub(r"\s+", " ", match.group(1).strip())
        kind = match.group(2).lower()
        by_sample.setdefault(sample, {})[kind] = col
    for sample, parts in by_sample.items():
        if "methylated" in parts and "unmethylated" in parts:
            pairs.append((sample, parts["methylated"], parts["unmethylated"]))
    if not pairs:
        return None

    feature_names = _safe_feature_names(df[id_col], fallback_prefix="cpg")
    values: dict[str, np.ndarray] = {}
    for sample, meth_col, unmeth_col in pairs:
        meth = pd.to_numeric(df[meth_col], errors="coerce").to_numpy(dtype=np.float64)
        unmeth = pd.to_numeric(df[unmeth_col], errors="coerce").to_numpy(dtype=np.float64)
        denom = meth + unmeth
        valid = np.isfinite(denom) & (meth >= 0) & (unmeth >= 0) & (denom > 0)
        values[sample] = np.divide(meth, denom, out=np.full_like(meth, np.nan), where=valid)
    matrix = pd.DataFrame.from_dict(values, orient="index", columns=feature_names)
    if matrix.shape[1] > int(max_features):
        keep = matrix.var(axis=0).sort_values(ascending=False).head(int(max_features)).index
        matrix = matrix.loc[:, keep]
    return LoadedSignalMatrix(
        matrix=matrix,
        source_kind="feature_rows_epic_methylated_unmethylated_signals",
        value_kind="beta_proxy",
        feature_id_column=id_col,
        source_rows_read=int(df.shape[0]),
        source_columns_read=int(df.shape[1]),
        notes=["Computed beta-like signal as methylated / (methylated + unmethylated). Missing, negative or zero-total intensities remain missing; this is not an array-normalization pipeline."],
    )


def _load_sample_rows_matrix(df: pd.DataFrame, *, max_features: int) -> LoadedSignalMatrix | None:
    if df.empty:
        return None
    column_map = {_normalise_column_name(col): str(col) for col in df.columns}
    sample_col = next((column_map[key] for key in _SAMPLE_ID_COLUMNS if key in column_map), None)
    if sample_col is None:
        return None
    numeric_cols = [col for col in df.columns if str(col) != sample_col and pd.api.types.is_numeric_dtype(df[col])]
    if len(numeric_cols) < 2:
        return None
    matrix = df[[sample_col] + numeric_cols].copy()
    if matrix[sample_col].isna().any() or matrix[sample_col].astype(str).duplicated().any():
        raise ValueError("Sample IDs must be present and unique; duplicate rows cannot be silently discarded.")
    matrix[sample_col] = matrix[sample_col].astype(str)
    matrix = matrix.set_index(sample_col)[numeric_cols].astype(float).replace([np.inf, -np.inf], np.nan)
    if matrix.shape[1] > int(max_features):
        keep = matrix.var(axis=0).sort_values(ascending=False).head(int(max_features)).index
        matrix = matrix.loc[:, keep]
    return LoadedSignalMatrix(
        matrix=matrix,
        source_kind="sample_rows_feature_columns",
        value_kind="numeric_signal",
        feature_id_column=None,
        source_rows_read=int(df.shape[0]),
        source_columns_read=int(df.shape[1]),
        notes=[],
    )


def _load_feature_rows_matrix(df: pd.DataFrame, *, max_features: int) -> LoadedSignalMatrix | None:
    if df.empty or df.shape[1] < 3:
        return None
    sample_cols = []
    for col in df.columns:
        if _feature_row_metadata_column(str(col)):
            continue
        converted = pd.to_numeric(df[col], errors="coerce")
        if int(converted.notna().sum()) > 0:
            sample_cols.append(col)
    if len(sample_cols) < 2:
        return None
    feature_col, feature_values, notes = _feature_id_series_for_feature_rows(df, [str(col) for col in sample_cols])
    feature_names = _safe_feature_names(feature_values, fallback_prefix="feature")
    values = df[sample_cols].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    values.index = feature_names
    matrix = values.T
    matrix.index = matrix.index.astype(str)
    if matrix.shape[1] > int(max_features):
        keep = matrix.var(axis=0).sort_values(ascending=False).head(int(max_features)).index
        matrix = matrix.loc[:, keep]
    return LoadedSignalMatrix(
        matrix=matrix.astype(float),
        source_kind="feature_rows_sample_columns",
        value_kind="numeric_signal",
        feature_id_column=feature_col,
        source_rows_read=int(df.shape[0]),
        source_columns_read=int(df.shape[1]),
        notes=notes,
    )


def load_signal_matrix(
    matrix_table: str | Path,
    *,
    max_features: int = 1000,
    max_source_rows: int | None = 50000,
) -> LoadedSignalMatrix:
    path = Path(matrix_table)
    df = read_table_auto(path, nrows=max_source_rows)
    if df.empty:
        raise ValueError(f"Signal matrix is empty: {path}")
    for col in df.columns:
        if col == df.columns[0]:
            continue
        try:
            converted = pd.to_numeric(df[col], errors="raise")
        except Exception:
            continue
        df[col] = converted

    loaded = _load_epic_signal_matrix(df, max_features=max_features)
    if loaded is not None:
        if max_source_rows is not None:
            loaded.notes.append(f"Matrix was read with max_source_rows={int(max_source_rows)} for responsive local analysis.")
        return loaded

    loaded = _load_sample_rows_matrix(df, max_features=max_features)
    if loaded is None:
        loaded = _load_feature_rows_matrix(df, max_features=max_features)
    if loaded is None:
        raise ValueError(f"Could not infer a sample-feature matrix orientation for: {path}")
    if max_source_rows is not None:
        loaded.notes.append(f"Matrix was read with max_source_rows={int(max_source_rows)} for responsive local analysis.")
    return loaded


def infer_label_map_from_sample_ids(sample_ids: list[str]) -> tuple[dict[str, str], str | None]:
    labels: dict[str, str] = {}
    for sid in sample_ids:
        tokens = [token for token in re.split(r"[^A-Za-z0-9]+", str(sid)) if token]
        if not tokens:
            continue
        first = tokens[0].lower()
        label = _KNOWN_LABEL_TOKENS.get(first)
        if label is None and len(tokens) >= 2:
            second = tokens[1].lower()
            label = _KNOWN_LABEL_TOKENS.get(second)
        if label is None:
            label = tokens[0]
        labels[str(sid)] = str(label)
    counts = pd.Series(labels).value_counts() if labels else pd.Series(dtype=int)
    if counts.shape[0] < 2 or counts.shape[0] > 12:
        return {}, None
    if int(counts.min()) < 2 and len(sample_ids) >= 6:
        return {}, None
    return labels, "inferred_from_sample_id_tokens"


def zscore_matrix_columns(matrix: pd.DataFrame) -> pd.DataFrame:
    work = matrix.astype(float)
    return (work - work.mean(axis=0)) / work.std(axis=0).replace(0.0, 1.0)


def pca_projection(matrix: pd.DataFrame) -> pd.DataFrame:
    # Complete features only: an absent measurement is not a measured zero.
    complete = matrix.replace([np.inf, -np.inf], np.nan).dropna(axis=1)
    complete = complete.loc[:, complete.std(axis=0) > 0]
    if complete.empty or complete.shape[0] < 2:
        return pd.DataFrame(columns=["sample_id", "PC1", "PC2"])
    values = zscore_matrix_columns(complete).to_numpy(dtype=np.float32)
    if values.ndim != 2 or values.shape[0] == 0:
        return pd.DataFrame(columns=["sample_id", "PC1", "PC2"])
    centered = values - values.mean(axis=0, keepdims=True)
    u, singular_values, _ = np.linalg.svd(centered, full_matrices=False)
    n_comp = min(2, len(singular_values))
    # PCA scores are already U*S. Avoid a redundant wide matrix product,
    # which also emits spurious floating-point warnings on macOS BLAS.
    proj = u[:, :n_comp] * singular_values[:n_comp]
    if not np.isfinite(proj).all():
        raise ValueError("PCA produced non-finite coordinates; review input scaling before interpreting a plot.")
    if n_comp < 2:
        proj = np.concatenate([proj, np.zeros((proj.shape[0], 2 - n_comp), dtype=proj.dtype)], axis=1)
    return pd.DataFrame({"sample_id": matrix.index.astype(str), "PC1": proj[:, 0], "PC2": proj[:, 1]})


def matrix_summary_payload(loaded: LoadedSignalMatrix, *, signal_family: str, source_path: str | Path) -> dict[str, Any]:
    return {
        "source_path": str(source_path),
        "signal_family": signal_family,
        "source_kind": loaded.source_kind,
        "value_kind": loaded.value_kind,
        "feature_id_column": loaded.feature_id_column,
        "source_rows_read": int(loaded.source_rows_read),
        "source_columns_read": int(loaded.source_columns_read),
        "samples": int(loaded.matrix.shape[0]),
        "features_considered": int(loaded.matrix.shape[1]),
        "missing_values": int(loaded.matrix.isna().sum().sum()),
        "projection_policy": "Exploratory PCA uses complete, variable features only; no zero imputation.",
        "notes": list(loaded.notes),
    }

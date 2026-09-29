from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from liquidbiopsy_agent.multimodal.feature_store import (
    load_feature_store_payloads,
    resolve_feature_store_dir,
)
from liquidbiopsy_agent.analysis.signal_matrix import (
    infer_label_map_from_sample_ids,
    load_signal_matrix,
    matrix_summary_payload,
    pca_projection,
)
from liquidbiopsy_agent.utils.storage import resolve_data_path


def _to_data_path(path_value: str | Path, *, path_kind: str, must_exist: bool) -> Path:
    return resolve_data_path(path_value, path_kind=path_kind, must_exist=must_exist)


def _read_table(path: Path) -> pd.DataFrame:
    suffixes = [s.lower() for s in path.suffixes]
    if ".parquet" in suffixes or path.suffix.lower() == ".pq":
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
    return pd.read_csv(path)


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
    label_map = dict(zip(labels_df[sample_id_col].tolist(), labels_df[label_col].tolist()))
    return labels_df, label_map


def _load_cfdna_feature_map(cfdna_features_dir: Path) -> dict[str, np.ndarray]:
    payload = load_feature_store_payloads(cfdna_features_dir)
    out: dict[str, np.ndarray] = {}
    for sid, value in payload.items():
        if isinstance(value, dict):
            value = value.get("feature", value)
        arr = np.asarray(value, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            continue
        out[str(sid)] = arr
    if not out:
        raise ValueError(f"No usable sample vectors in: {cfdna_features_dir}")
    dims = sorted({v.shape[0] for v in out.values()})
    if len(dims) != 1:
        raise ValueError(f"Inconsistent feature dimensions in cfDNA feature store: {dims}")
    return out


def _zscore_columns(x: np.ndarray) -> np.ndarray:
    mean = x.mean(axis=0, keepdims=True)
    std = x.std(axis=0, keepdims=True)
    std = np.where(std < 1e-8, 1.0, std)
    return (x - mean) / std


def _cosine_similarity_matrix(x: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    norms = np.where(norms < 1e-8, 1.0, norms)
    unit = x / norms
    return unit @ unit.T


def _pairwise_euclidean_matrix(x: np.ndarray) -> np.ndarray:
    sq = np.sum(x * x, axis=1, keepdims=True)
    dist_sq = np.maximum(sq + sq.T - 2.0 * (x @ x.T), 0.0)
    return np.sqrt(dist_sq, dtype=np.float32)


def _series_summary(series: pd.Series) -> dict[str, float | int | None]:
    clean = pd.to_numeric(series, errors="coerce").dropna()
    if clean.empty:
        return {
            "count": 0,
            "mean": None,
            "std": None,
            "median": None,
            "min": None,
            "max": None,
        }
    return {
        "count": int(clean.shape[0]),
        "mean": float(clean.mean()),
        "std": float(clean.std(ddof=0)),
        "median": float(clean.median()),
        "min": float(clean.min()),
        "max": float(clean.max()),
    }


def _robust_z(values: np.ndarray) -> np.ndarray:
    arr = np.asarray(values, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return arr
    median = np.median(arr)
    mad = np.median(np.abs(arr - median))
    if mad < 1e-8:
        return np.zeros_like(arr)
    return 0.6745 * (arr - median) / mad


def _group_numeric_summary(
    df: pd.DataFrame,
    *,
    label_col: str,
    numeric_cols: list[str],
) -> pd.DataFrame:
    if label_col not in df.columns or not numeric_cols:
        return pd.DataFrame()
    parts: list[pd.DataFrame] = []
    for label, part in df.groupby(label_col, dropna=False):
        row: dict[str, Any] = {"label": str(label), "n_samples": int(len(part))}
        for col in numeric_cols:
            values = pd.to_numeric(part[col], errors="coerce")
            row[f"{col}__mean"] = float(values.mean()) if values.notna().any() else None
            row[f"{col}__median"] = float(values.median()) if values.notna().any() else None
            row[f"{col}__std"] = float(values.std(ddof=0)) if values.notna().any() else None
        parts.append(pd.DataFrame([row]))
    if not parts:
        return pd.DataFrame()
    return pd.concat(parts, ignore_index=True)


def _rank_feature_effects(
    df: pd.DataFrame,
    *,
    label_col: str,
    value_cols: list[str],
    max_features: int = 30,
) -> pd.DataFrame:
    if label_col not in df.columns or len(value_cols) == 0:
        return pd.DataFrame()
    labels = sorted({str(v) for v in df[label_col].dropna().astype(str).tolist()})
    if len(labels) < 2:
        return pd.DataFrame()

    rows: list[dict[str, Any]] = []
    grouped = df.groupby(label_col)
    for col in value_cols:
        means = grouped[col].mean(numeric_only=True)
        means = means.dropna()
        if means.empty:
            continue
        if len(labels) == 2 and set(labels).issubset(set(means.index.astype(str).tolist())):
            effect = float(means.loc[labels[1]] - means.loc[labels[0]])
        else:
            effect = float(means.max() - means.min())
        row = {
            "feature": col,
            "effect_size": abs(effect),
            "signed_effect": effect,
        }
        for label_name, value in means.items():
            row[f"mean__{label_name}"] = float(value)
        rows.append(row)
    if not rows:
        return pd.DataFrame()
    out = pd.DataFrame(rows).sort_values("effect_size", ascending=False).reset_index(drop=True)
    return out.head(max(1, int(max_features)))


def _load_supervised_feature_matrix(
    *,
    cfdna_features_dir: str | Path | None,
    cnv_matrix_table: str | Path | None,
    methylation_matrix_table: str | Path | None,
    signal_matrix_table: str | Path | None,
    max_features: int,
    max_source_rows: int | None,
) -> tuple[pd.DataFrame | None, str, str | None]:
    if cfdna_features_dir is not None:
        features_dir = resolve_feature_store_dir(cfdna_features_dir, path_kind="cfDNA feature directory", must_exist=True)
        feature_map = _load_cfdna_feature_map(features_dir)
        rows = []
        for sid in sorted(feature_map):
            rows.append(pd.Series(feature_map[sid], name=str(sid)))
        if rows:
            matrix = pd.DataFrame(rows)
            matrix.columns = [f"feature_{idx}" for idx in range(matrix.shape[1])]
            return matrix, "feature_store", str(features_dir)
    for table, source_kind in (
        (methylation_matrix_table, "methylation_matrix"),
        (cnv_matrix_table, "cnv_matrix"),
        (signal_matrix_table, "signal_matrix"),
    ):
        if table is None:
            continue
        matrix_path = _to_data_path(table, path_kind=f"{source_kind} table", must_exist=True)
        loaded = load_signal_matrix(matrix_path, max_features=max_features, max_source_rows=max_source_rows)
        return loaded.matrix.astype(float), source_kind, str(matrix_path)
    return None, "none", None


def _supervised_readiness(
    *,
    labels: pd.Series,
    min_samples: int = 20,
    min_per_class: int = 5,
) -> tuple[bool, str, dict[str, int]]:
    clean = labels.dropna().astype(str)
    counts = {str(k): int(v) for k, v in clean.value_counts().sort_index().items()}
    if len(counts) < 2:
        return False, "Need at least two label classes for supervised classification.", counts
    if len(counts) > 5:
        return False, f"Too many label classes for the automatic v1 classifier: {len(counts)}.", counts
    if int(clean.shape[0]) < min_samples:
        return False, f"Need at least {min_samples} labeled samples for automatic supervised modeling.", counts
    if min(counts.values()) < min_per_class:
        return False, f"Need at least {min_per_class} samples in every class for stratified validation.", counts
    return True, "ready", counts


def _fit_sklearn_classifier(x: np.ndarray, labels: pd.Series, *, feature_names: list[str], output_dir: Path) -> dict[str, Any]:
    try:
        from sklearn.linear_model import LogisticRegression
        from sklearn.metrics import balanced_accuracy_score, confusion_matrix, roc_auc_score
        from sklearn.model_selection import StratifiedKFold, cross_val_predict
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import LabelEncoder, StandardScaler
    except Exception as exc:
        return {"status": "skipped", "backend": "sklearn_logistic_regression", "reason": f"scikit-learn unavailable: {exc}"}

    y_text = labels.astype(str).to_numpy()
    encoder = LabelEncoder()
    y = encoder.fit_transform(y_text)
    class_names = [str(value) for value in encoder.classes_]
    min_class = min(np.bincount(y))
    n_splits = max(2, min(5, int(min_class)))
    model = make_pipeline(
        StandardScaler(),
        LogisticRegression(max_iter=1000, class_weight="balanced"),
    )
    cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
    pred = cross_val_predict(model, x, y, cv=cv)
    summary: dict[str, Any] = {
        "status": "completed",
        "backend": "sklearn_logistic_regression",
        "validation": "stratified_cross_validation",
        "n_splits": n_splits,
        "samples": int(x.shape[0]),
        "features": int(x.shape[1]),
        "classes": class_names,
        "balanced_accuracy": float(balanced_accuracy_score(y, pred)),
    }
    try:
        proba = cross_val_predict(model, x, y, cv=cv, method="predict_proba")
        if len(class_names) == 2:
            summary["roc_auc"] = float(roc_auc_score(y, proba[:, 1]))
        else:
            summary["roc_auc_ovr_weighted"] = float(roc_auc_score(y, proba, multi_class="ovr", average="weighted"))
    except Exception as exc:
        summary["roc_auc_reason"] = f"not available: {type(exc).__name__}: {exc}"

    cm = confusion_matrix(y, pred)
    cm_df = pd.DataFrame(cm, index=[f"true__{c}" for c in class_names], columns=[f"pred__{c}" for c in class_names])
    cm_path = output_dir / "supervised_confusion_matrix.csv"
    cm_df.to_csv(cm_path)
    summary["confusion_matrix_csv"] = str(cm_path)

    model.fit(x, y)
    logistic = model.named_steps.get("logisticregression")
    coef = getattr(logistic, "coef_", None)
    effect_rows: list[dict[str, Any]] = []
    if coef is not None:
        coef_arr = np.asarray(coef)
        if coef_arr.ndim == 1:
            coef_arr = coef_arr.reshape(1, -1)
        importance = np.max(np.abs(coef_arr), axis=0)
        top_idx = np.argsort(-importance)[:50]
        for idx in top_idx:
            row: dict[str, Any] = {"feature": feature_names[int(idx)], "importance": float(importance[int(idx)])}
            for class_idx, class_name in enumerate(class_names[: coef_arr.shape[0]]):
                row[f"coef__{class_name}"] = float(coef_arr[class_idx, int(idx)])
            effect_rows.append(row)
    if effect_rows:
        coef_path = output_dir / "supervised_top_coefficients.csv"
        pd.DataFrame(effect_rows).to_csv(coef_path, index=False)
        summary["top_coefficients_csv"] = str(coef_path)
    return summary


def _fit_torch_linear_probe(x: np.ndarray, labels: pd.Series, *, output_dir: Path) -> dict[str, Any]:
    try:
        import torch
        from sklearn.metrics import balanced_accuracy_score, confusion_matrix
        from sklearn.model_selection import train_test_split
        from sklearn.preprocessing import LabelEncoder, StandardScaler
    except Exception as exc:
        return {"status": "skipped", "backend": "pytorch_linear_probe", "reason": f"PyTorch/sklearn backend unavailable: {exc}"}

    y_text = labels.astype(str).to_numpy()
    encoder = LabelEncoder()
    y = encoder.fit_transform(y_text)
    class_names = [str(value) for value in encoder.classes_]
    x_train, x_val, y_train, y_val = train_test_split(
        x,
        y,
        test_size=0.2,
        random_state=42,
        stratify=y,
    )
    scaler = StandardScaler()
    x_train = scaler.fit_transform(x_train).astype(np.float32)
    x_val = scaler.transform(x_val).astype(np.float32)
    device = torch.device("cpu")
    torch.manual_seed(42)
    model = torch.nn.Sequential(
        torch.nn.Linear(x_train.shape[1], min(64, max(8, x_train.shape[1] // 2))),
        torch.nn.ReLU(),
        torch.nn.Linear(min(64, max(8, x_train.shape[1] // 2)), len(class_names)),
    ).to(device)
    counts = np.bincount(y_train, minlength=len(class_names)).astype(np.float32)
    weights = counts.sum() / np.maximum(counts, 1.0)
    loss_fn = torch.nn.CrossEntropyLoss(weight=torch.tensor(weights, dtype=torch.float32, device=device))
    opt = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
    xt = torch.tensor(x_train, dtype=torch.float32, device=device)
    yt = torch.tensor(y_train, dtype=torch.long, device=device)
    xv = torch.tensor(x_val, dtype=torch.float32, device=device)
    best_state: dict[str, Any] | None = None
    best_loss = float("inf")
    patience = 12
    stale = 0
    for epoch in range(1, 101):
        model.train()
        opt.zero_grad()
        loss = loss_fn(model(xt), yt)
        loss.backward()
        opt.step()
        model.eval()
        with torch.no_grad():
            val_logits = model(xv)
            val_loss = float(loss_fn(val_logits, torch.tensor(y_val, dtype=torch.long, device=device)).item())
        if val_loss < best_loss - 1e-5:
            best_loss = val_loss
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            stale = 0
        else:
            stale += 1
        if stale >= patience:
            break
    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    with torch.no_grad():
        pred = torch.argmax(model(xv), dim=1).cpu().numpy()
    cm = confusion_matrix(y_val, pred)
    cm_df = pd.DataFrame(cm, index=[f"true__{c}" for c in class_names], columns=[f"pred__{c}" for c in class_names])
    cm_path = output_dir / "supervised_torch_confusion_matrix.csv"
    cm_df.to_csv(cm_path)
    return {
        "status": "completed",
        "backend": "pytorch_linear_probe",
        "validation": "stratified_holdout",
        "epochs_trained": epoch,
        "samples": int(x.shape[0]),
        "features": int(x.shape[1]),
        "classes": class_names,
        "balanced_accuracy": float(balanced_accuracy_score(y_val, pred)),
        "confusion_matrix_csv": str(cm_path),
    }


def run_supervised_modeling(
    *,
    output_dir: str | Path,
    labels_table: str | Path | None,
    labels_sample_col: str,
    labels_label_col: str,
    cfdna_features_dir: str | Path | None = None,
    cnv_matrix_table: str | Path | None = None,
    methylation_matrix_table: str | Path | None = None,
    signal_matrix_table: str | Path | None = None,
    matrix_max_features: int = 1000,
    matrix_max_source_rows: int | None = 50000,
    backend: str = "auto",
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="supervised modeling output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    if labels_table is None:
        return {"status": "skipped", "reason": "No labels_table provided.", "backend": "none"}
    labels_path = _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
    labels_df, label_map = _load_label_map(labels_path, sample_id_col=labels_sample_col, label_col=labels_label_col)
    matrix, source_kind, source_path = _load_supervised_feature_matrix(
        cfdna_features_dir=cfdna_features_dir,
        cnv_matrix_table=cnv_matrix_table,
        methylation_matrix_table=methylation_matrix_table,
        signal_matrix_table=signal_matrix_table,
        max_features=matrix_max_features,
        max_source_rows=matrix_max_source_rows,
    )
    if matrix is None:
        return {"status": "skipped", "reason": "No supervised feature matrix or feature store was available.", "backend": "none"}

    labels = pd.Series(matrix.index.astype(str), index=matrix.index).map(label_map)
    usable = labels.notna()
    x_df = matrix.loc[usable].apply(pd.to_numeric, errors="coerce")
    if not np.isfinite(x_df.to_numpy(dtype=float)).all():
        return {"status": "skipped", "backend": "none", "reason": "Missing or nonfinite features require a reviewed, training-fold-only imputation policy. Values were not replaced by zero."}
    y = labels.loc[usable].astype(str)
    ready, reason, class_counts = _supervised_readiness(labels=y)
    summary_base: dict[str, Any] = {
        "label_table": str(labels_path),
        "sample_id_col": labels_sample_col,
        "label_col": labels_label_col,
        "source_kind": source_kind,
        "source_path": source_path,
        "labeled_samples": int(y.shape[0]),
        "class_counts": class_counts,
        "unmatched_feature_samples": int((~usable).sum()),
        "exploratory_only": True,
    }
    if not ready:
        summary = {"status": "skipped", "backend": "none", "reason": reason, **summary_base}
    else:
        requested = str(backend or "auto").strip().lower()
        actual_backend = requested
        if requested in {"auto", ""}:
            actual_backend = "pytorch_linear_probe" if int(y.shape[0]) >= 100 else "sklearn_logistic_regression"
        if actual_backend in {"pytorch", "torch", "pytorch_linear_probe"}:
            summary = _fit_torch_linear_probe(x_df.to_numpy(dtype=np.float32), y, output_dir=out_dir)
            if summary.get("status") != "completed":
                fallback = _fit_sklearn_classifier(
                    x_df.to_numpy(dtype=np.float32),
                    y,
                    feature_names=[str(col) for col in x_df.columns],
                    output_dir=out_dir,
                )
                fallback["fallback_from"] = summary
                summary = fallback
        else:
            summary = _fit_sklearn_classifier(
                x_df.to_numpy(dtype=np.float32),
                y,
                feature_names=[str(col) for col in x_df.columns],
                output_dir=out_dir,
            )
        summary = {**summary_base, **summary}

    summary_json = out_dir / "supervised_model_summary.json"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    summary["summary_json"] = str(summary_json)
    return summary


def _pick_first_column(df: pd.DataFrame, candidates: tuple[str, ...]) -> str | None:
    mapping = {str(c).strip().lower(): str(c) for c in df.columns}
    for candidate in candidates:
        if candidate.lower() in mapping:
            return mapping[candidate.lower()]
    return None


def _infer_cnv_aux_dir(cnv_dir: Path, dirname: str) -> Path | None:
    candidates = [
        cnv_dir / dirname,
        cnv_dir.parent / dirname,
    ]
    for candidate in candidates:
        if candidate.exists() and candidate.is_dir():
            return candidate
    return None


def _load_region_signal_matrix(
    region_signal_table: Path,
    *,
    max_features: int,
) -> tuple[pd.DataFrame, str]:
    source = region_signal_table
    if region_signal_table.is_dir():
        matrix_csv = region_signal_table / "region_signal_matrix.csv"
        long_csv = region_signal_table / "region_signal_long.csv"
        if matrix_csv.exists():
            source = matrix_csv
        elif long_csv.exists():
            source = long_csv
        else:
            raise ValueError(f"No region_signal_matrix.csv or region_signal_long.csv found in: {region_signal_table}")
    df = _read_table(source)
    sample_col = _pick_first_column(df, ("sample_id", "sample", "Sample", "Tumor_Sample_Barcode"))
    if sample_col is None:
        raise ValueError(f"region signal table missing sample column: {source}")

    region_col = _pick_first_column(df, ("region_id", "region", "feature", "gene", "panel_region"))
    value_col = _pick_first_column(
        df,
        (
            "signal_over_background",
            "scaled_rpm",
            "scaled_count",
            "rpm",
            "count",
            "signal",
            "value",
            "coverage",
            "score",
            "enrichment",
        ),
    )

    numeric_cols = [
        c
        for c in df.columns
        if c != sample_col and pd.api.types.is_numeric_dtype(df[c])
    ]
    if region_col is not None and value_col is not None and region_col != value_col:
        work = df[[sample_col, region_col, value_col]].copy()
        work[sample_col] = work[sample_col].astype(str)
        work[region_col] = work[region_col].astype(str)
        work[value_col] = pd.to_numeric(work[value_col], errors="coerce")
        work = work.dropna(subset=[sample_col, region_col, value_col])
        matrix = (
            work.pivot_table(index=sample_col, columns=region_col, values=value_col, fill_value=0.0)
            .sort_index()
        )
        source_kind = "long_table"
    else:
        if not numeric_cols:
            raise ValueError(f"No numeric region-signal features found in: {source}")
        matrix = df[[sample_col] + numeric_cols].copy()
        matrix[sample_col] = matrix[sample_col].astype(str)
        matrix = matrix.drop_duplicates(subset=[sample_col], keep="last").set_index(sample_col).sort_index()
        source_kind = "matrix_table"

    if matrix.empty:
        raise ValueError(f"No usable region-signal matrix rows parsed from: {source}")
    if matrix.shape[1] > int(max_features):
        keep = matrix.var(axis=0).sort_values(ascending=False).head(int(max_features)).index
        matrix = matrix.loc[:, keep]
    return matrix.astype(float).fillna(0.0), source_kind


def _load_arm_burden_table(arm_burden_dir: Path) -> pd.DataFrame:
    files = sorted(
        p for p in arm_burden_dir.glob("*_arm_burden.csv") if p.is_file() and not p.name.startswith(("._", "."))
    )
    rows: list[pd.DataFrame] = []
    for path in files:
        sample_id = path.name[: -len("_arm_burden.csv")]
        df = pd.read_csv(path)
        arm_col = _pick_first_column(df, ("arm", "arm_label", "chrom_arm"))
        value_col = _pick_first_column(df, ("mean_log2_ratio", "abs_mean_log2_ratio"))
        if arm_col is None or value_col is None:
            continue
        part = df.copy()
        part["sample_id"] = sample_id
        part[arm_col] = part[arm_col].astype(str)
        part[value_col] = pd.to_numeric(part[value_col], errors="coerce")
        part = part.dropna(subset=[arm_col, value_col])
        if part.empty:
            continue
        part = part.rename(columns={arm_col: "arm", value_col: "arm_signal"})
        rows.append(part[["sample_id", "arm", "arm_signal"]])
    if not rows:
        return pd.DataFrame(columns=["sample_id", "arm", "arm_signal"])
    return pd.concat(rows, ignore_index=True)


def _load_segments_table(segments_dir: Path) -> pd.DataFrame:
    files = sorted(
        p for p in segments_dir.glob("*_segments.csv") if p.is_file() and not p.name.startswith(("._", "."))
    )
    rows: list[pd.DataFrame] = []
    for path in files:
        sample_id = path.name[: -len("_segments.csv")]
        df = pd.read_csv(path)
        if df.empty:
            continue
        part = df.copy()
        part["sample_id"] = sample_id
        for col in ("n_bins", "mean_log2_ratio", "median_log2_ratio"):
            if col in part.columns:
                part[col] = pd.to_numeric(part[col], errors="coerce")
        rows.append(part)
    if not rows:
        return pd.DataFrame(columns=["sample_id", "segment_id", "chrom", "start", "end", "n_bins", "mean_log2_ratio", "median_log2_ratio"])
    return pd.concat(rows, ignore_index=True)


def _write_summary_text(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def _load_cnv_signal_series(file_path: Path) -> tuple[str, pd.Series] | None:
    lower = file_path.name.lower()
    if lower.endswith("_bin_counts.parquet"):
        sid = file_path.name[: -len("_bin_counts.parquet")]
        df = pd.read_parquet(file_path)
        needed = {"chrom", "start", "end", "count"}
        if df.empty or not needed.issubset(set(df.columns)):
            return None
        key = df["chrom"].astype(str) + ":" + df["start"].astype(str) + "-" + df["end"].astype(str)
        counts = df["count"].astype(float).to_numpy()
        norm = np.log2((counts + 1.0) / (counts.mean() + 1.0))
        return sid, pd.Series(norm, index=key)
    if lower.endswith("_corrected_bins.csv") or lower.endswith("_bin_counts.csv"):
        suffix = "_corrected_bins.csv" if lower.endswith("_corrected_bins.csv") else "_bin_counts.csv"
        sid = file_path.name[: -len(suffix)]
        df = pd.read_csv(file_path)
        needed = {"chrom", "start", "end"}
        if df.empty or not needed.issubset(set(df.columns)):
            return None
        value_col = next(
            (
                col
                for col in ("smoothed_log2_ratio", "log2_ratio", "corrected_count", "count")
                if col in df.columns
            ),
            None,
        )
        if value_col is None:
            return None
        key = df["chrom"].astype(str) + ":" + df["start"].astype(str) + "-" + df["end"].astype(str)
        values = pd.to_numeric(df[value_col], errors="coerce").fillna(0.0).to_numpy(dtype=float)
        if value_col in {"corrected_count", "count"}:
            values = np.log2((values + 1.0) / (np.mean(values) + 1.0))
        return sid, pd.Series(values, index=key)
    return None


def _cnv_matrix_from_dir(
    cnv_dir: Path,
    *,
    max_bins: int,
    max_samples: int | None,
) -> pd.DataFrame:
    bin_files = sorted(
        p
        for pattern in ("*_bin_counts.parquet", "*_corrected_bins.csv", "*_bin_counts.csv")
        for p in cnv_dir.glob(pattern)
        if p.is_file() and not p.name.startswith(("._", "."))
    )
    if not bin_files:
        raise ValueError(f"No supported CNV bin tables found in: {cnv_dir}")
    if max_samples is not None:
        bin_files = bin_files[: max(1, int(max_samples))]

    sample_series: dict[str, pd.Series] = {}
    for file_path in bin_files:
        parsed = _load_cnv_signal_series(file_path)
        if parsed is None:
            continue
        sid, series = parsed
        sample_series[sid] = series

    if not sample_series:
        raise ValueError(f"No valid CNV bin matrices parsed from: {cnv_dir}")

    matrix = pd.DataFrame.from_dict(sample_series, orient="index").fillna(0.0)
    if matrix.shape[1] > int(max_bins):
        keep = matrix.var(axis=0).sort_values(ascending=False).head(int(max_bins)).index
        matrix = matrix.loc[:, keep]
    return matrix


def analyze_cfdna_feature_space(
    *,
    cfdna_features_dir: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    top_k_neighbors: int = 5,
    matrix_write_max_samples: int = 250,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    features_dir = resolve_feature_store_dir(
        cfdna_features_dir,
        path_kind="cfDNA feature directory",
        must_exist=True,
    )
    labels_path = (
        _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)
    feature_map = _load_cfdna_feature_map(features_dir)
    sample_ids = sorted(feature_map.keys())
    raw_x = np.stack([feature_map[sid] for sid in sample_ids], axis=0)
    x = _zscore_columns(raw_x)

    feature_norm = np.linalg.norm(x, axis=1)
    centroid = x.mean(axis=0, keepdims=True)
    centroid_distance = np.linalg.norm(x - centroid, axis=1)
    outlier_score = _robust_z(centroid_distance)
    outlier_flag = np.abs(outlier_score) >= 3.0

    cosine = _cosine_similarity_matrix(x)
    euclidean = _pairwise_euclidean_matrix(x)
    np.fill_diagonal(cosine, -np.inf)
    np.fill_diagonal(euclidean, np.inf)

    neighbor_count = min(max(1, int(top_k_neighbors)), max(0, len(sample_ids) - 1))
    rows: list[dict[str, Any]] = []
    for idx, sid in enumerate(sample_ids):
        nearest_idx = np.argsort(euclidean[idx])[:neighbor_count] if neighbor_count > 0 else np.array([], dtype=np.int64)
        row = {
            "sample_id": sid,
            "label": label_map.get(sid, "Unknown"),
            "feature_norm": float(feature_norm[idx]),
            "centroid_distance": float(centroid_distance[idx]),
            "outlier_score": float(outlier_score[idx]),
            "is_outlier": bool(outlier_flag[idx]),
        }
        if nearest_idx.size > 0:
            first = int(nearest_idx[0])
            row["nearest_neighbor_id"] = sample_ids[first]
            row["nearest_neighbor_distance"] = float(euclidean[idx, first])
            row["nearest_neighbor_cosine"] = float(cosine[idx, first])
        rows.append(row)
    sample_summary = pd.DataFrame(rows)

    nn_rows: list[dict[str, Any]] = []
    for idx, sid in enumerate(sample_ids):
        nearest_idx = np.argsort(euclidean[idx])[:neighbor_count] if neighbor_count > 0 else np.array([], dtype=np.int64)
        for rank, jdx in enumerate(nearest_idx, start=1):
            nn_rows.append(
                {
                    "sample_id": sid,
                    "label": label_map.get(sid, "Unknown"),
                    "neighbor_rank": rank,
                    "neighbor_sample_id": sample_ids[int(jdx)],
                    "neighbor_label": label_map.get(sample_ids[int(jdx)], "Unknown"),
                    "euclidean_distance": float(euclidean[idx, int(jdx)]),
                    "cosine_similarity": float(cosine[idx, int(jdx)]),
                }
            )
    nearest_neighbors = pd.DataFrame(nn_rows)

    sample_summary_csv = out_dir / "cfdna_feature_space__sample_summary.csv"
    sample_summary.to_csv(sample_summary_csv, index=False)
    nearest_neighbors_csv = out_dir / "cfdna_feature_space__nearest_neighbors.csv"
    nearest_neighbors.to_csv(nearest_neighbors_csv, index=False)

    cosine_matrix_csv = None
    euclidean_matrix_csv = None
    matrix_written = len(sample_ids) <= int(matrix_write_max_samples)
    if matrix_written:
        cosine_export = cosine.copy()
        np.fill_diagonal(cosine_export, 1.0)
        cosine_df = pd.DataFrame(cosine_export, index=sample_ids, columns=sample_ids)
        euclidean_export = euclidean.copy()
        np.fill_diagonal(euclidean_export, 0.0)
        euclidean_df = pd.DataFrame(euclidean_export, index=sample_ids, columns=sample_ids)
        cosine_matrix_csv = out_dir / "cfdna_feature_space__cosine_similarity.csv"
        euclidean_matrix_csv = out_dir / "cfdna_feature_space__euclidean_distance.csv"
        cosine_df.to_csv(cosine_matrix_csv)
        euclidean_df.to_csv(euclidean_matrix_csv)

    label_centroids_csv = None
    label_distance_csv = None
    pairwise_label_summary_csv = None
    label_classes = sorted({label_map.get(sid, "Unknown") for sid in sample_ids})
    if labels_path is not None:
        frame = pd.DataFrame(x, index=sample_ids)
        frame.insert(0, "label", [label_map.get(sid, "Unknown") for sid in sample_ids])
        centroid_table = frame.groupby("label").mean(numeric_only=True)
        if not centroid_table.empty:
            centroids = centroid_table.to_numpy(dtype=np.float32)
            centroid_dist = _pairwise_euclidean_matrix(centroids)
            label_centroids_csv = out_dir / "cfdna_feature_space__label_centroids.csv"
            label_distance_csv = out_dir / "cfdna_feature_space__label_centroid_distance.csv"
            centroid_table.to_csv(label_centroids_csv)
            pd.DataFrame(
                centroid_dist,
                index=centroid_table.index,
                columns=centroid_table.index,
            ).to_csv(label_distance_csv)

        pair_rows: list[dict[str, Any]] = []
        for i in range(len(sample_ids)):
            for j in range(i + 1, len(sample_ids)):
                same = label_map.get(sample_ids[i], "Unknown") == label_map.get(sample_ids[j], "Unknown")
                pair_rows.append(
                    {
                        "pair_type": "same_label" if same else "different_label",
                        "cosine_similarity": float(cosine[i, j]),
                        "euclidean_distance": float(euclidean[i, j]),
                    }
                )
        if pair_rows:
            pair_df = pd.DataFrame(pair_rows)
            grouped = pair_df.groupby("pair_type", as_index=False).agg(
                pair_count=("pair_type", "size"),
                cosine_mean=("cosine_similarity", "mean"),
                cosine_median=("cosine_similarity", "median"),
                euclidean_mean=("euclidean_distance", "mean"),
                euclidean_median=("euclidean_distance", "median"),
            )
            pairwise_label_summary_csv = out_dir / "cfdna_feature_space__pairwise_label_summary.csv"
            grouped.to_csv(pairwise_label_summary_csv, index=False)

    summary = {
        "samples": int(len(sample_ids)),
        "feature_dim": int(x.shape[1]),
        "labels_provided": labels_path is not None,
        "label_classes": label_classes,
        "outlier_samples": sample_summary.loc[sample_summary["is_outlier"], "sample_id"].astype(str).tolist(),
        "sample_summary_csv": str(sample_summary_csv),
        "nearest_neighbors_csv": str(nearest_neighbors_csv),
        "cosine_matrix_csv": str(cosine_matrix_csv) if cosine_matrix_csv else None,
        "euclidean_matrix_csv": str(euclidean_matrix_csv) if euclidean_matrix_csv else None,
        "label_centroids_csv": str(label_centroids_csv) if label_centroids_csv else None,
        "label_distance_csv": str(label_distance_csv) if label_distance_csv else None,
        "pairwise_label_summary_csv": str(pairwise_label_summary_csv) if pairwise_label_summary_csv else None,
        "matrix_written": bool(matrix_written),
        "matrix_write_max_samples": int(matrix_write_max_samples),
        "feature_norm": _series_summary(sample_summary["feature_norm"]),
        "centroid_distance": _series_summary(sample_summary["centroid_distance"]),
    }
    summary_json = out_dir / "cfdna_feature_space__analysis_summary.json"
    summary_txt = out_dir / "cfdna_feature_space__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(
        summary_txt,
        [
            f"Samples: {summary['samples']}",
            f"Feature dimension: {summary['feature_dim']}",
            f"Labels provided: {summary['labels_provided']}",
            f"Outlier samples: {len(summary['outlier_samples'])}",
            f"Nearest-neighbor table: {nearest_neighbors_csv.name}",
        ],
    )
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def analyze_cfdna_fragmentomics(
    *,
    frag_dir: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    frag_path = _to_data_path(frag_dir, path_kind="fragmentomics dir", must_exist=True)
    if not frag_path.is_dir():
        raise NotADirectoryError(f"fragmentomics dir is not a folder: {frag_path}")

    labels_path = (
        _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    summary_path = frag_path / "frag_summary.parquet"
    if summary_path.exists():
        sample_df = pd.read_parquet(summary_path)
    else:
        rows: list[dict[str, Any]] = []
        for hist_path in sorted(frag_path.glob("*_length_hist.parquet")):
            sid = hist_path.name.replace("_length_hist.parquet", "")
            hist_df = pd.read_parquet(hist_path)
            if hist_df.empty:
                continue
            mids = ((hist_df["bin_start"] + hist_df["bin_end"]) / 2.0).astype(float)
            counts = hist_df["count"].astype(float)
            total = float(counts.sum())
            if total <= 0:
                continue
            rows.append(
                {
                    "sample_id": sid,
                    "len_mean_proxy": float((mids * counts).sum() / total),
                    "frag_total_count": total,
                    "frag_peak_bin_mid": float(mids.iloc[int(counts.argmax())]),
                }
            )
        sample_df = pd.DataFrame(rows)

    if sample_df.empty:
        raise ValueError(f"No usable fragmentomics summaries found in: {frag_path}")
    if "sample_id" not in sample_df.columns:
        raise ValueError("fragmentomics summary must contain sample_id")

    sample_df = sample_df.copy()
    sample_df["sample_id"] = sample_df["sample_id"].astype(str)
    sample_df["label"] = sample_df["sample_id"].map(label_map).fillna("Unknown")
    numeric_cols = [c for c in sample_df.columns if c not in {"sample_id", "label"} and pd.api.types.is_numeric_dtype(sample_df[c])]
    if numeric_cols:
        metric = numeric_cols[0]
        scores = _robust_z(sample_df[metric].to_numpy(dtype=np.float32))
        sample_df["primary_metric"] = metric
        sample_df["primary_metric_outlier_score"] = scores
        sample_df["is_primary_metric_outlier"] = np.abs(scores) >= 3.0
    grouped = _group_numeric_summary(sample_df, label_col="label", numeric_cols=numeric_cols)

    feature_rank = pd.DataFrame()
    if numeric_cols:
        rank_rows = []
        for col in numeric_cols:
            values = pd.to_numeric(sample_df[col], errors="coerce")
            rank_rows.append(
                {
                    "metric": col,
                    "variance": float(values.var(ddof=0)) if values.notna().any() else None,
                    "mean": float(values.mean()) if values.notna().any() else None,
                }
            )
        feature_rank = pd.DataFrame(rank_rows).sort_values("variance", ascending=False)

    sample_csv = out_dir / "cfdna_fragmentomics__sample_summary.csv"
    grouped_csv = out_dir / "cfdna_fragmentomics__grouped_summary.csv"
    ranked_csv = out_dir / "cfdna_fragmentomics__metric_rank.csv"
    sample_df.to_csv(sample_csv, index=False)
    if not grouped.empty:
        grouped.to_csv(grouped_csv, index=False)
    if not feature_rank.empty:
        feature_rank.to_csv(ranked_csv, index=False)

    summary = {
        "samples": int(sample_df.shape[0]),
        "labels_provided": labels_path is not None,
        "metrics": numeric_cols,
        "sample_summary_csv": str(sample_csv),
        "grouped_summary_csv": str(grouped_csv) if not grouped.empty else None,
        "metric_rank_csv": str(ranked_csv) if not feature_rank.empty else None,
        "outlier_samples": sample_df.loc[sample_df.get("is_primary_metric_outlier", False), "sample_id"].astype(str).tolist() if "is_primary_metric_outlier" in sample_df.columns else [],
    }
    summary_json = out_dir / "cfdna_fragmentomics__analysis_summary.json"
    summary_txt = out_dir / "cfdna_fragmentomics__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(
        summary_txt,
        [
            f"Samples: {summary['samples']}",
            f"Metrics: {', '.join(numeric_cols) if numeric_cols else 'none'}",
            f"Labels provided: {summary['labels_provided']}",
        ],
    )
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def analyze_cfdna_methylation_proxy(
    *,
    meth_summary_path: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    max_features: int = 50,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = _to_data_path(meth_summary_path, path_kind="meth summary table", must_exist=True)
    df = _read_table(summary_path)
    if "sample_id" not in df.columns:
        raise ValueError("meth summary table must contain column: sample_id")

    labels_path = (
        _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    value_cols = [c for c in df.columns if c.endswith("_mean_count")]
    if not value_cols:
        value_cols = [c for c in df.columns if c != "sample_id" and pd.api.types.is_numeric_dtype(df[c])]
    if not value_cols:
        raise ValueError("No numeric methylation-proxy columns found.")

    work = df[["sample_id"] + value_cols].copy()
    work["sample_id"] = work["sample_id"].astype(str)
    work["label"] = work["sample_id"].map(label_map).fillna("Unknown")

    if len(value_cols) > int(max_features):
        variances = work[value_cols].var(axis=0).sort_values(ascending=False)
        keep_cols = variances.head(int(max_features)).index.tolist()
    else:
        keep_cols = value_cols

    sample_stats = pd.DataFrame(
        {
            "sample_id": work["sample_id"],
            "label": work["label"],
            "feature_mean": work[keep_cols].mean(axis=1),
            "feature_std": work[keep_cols].std(axis=1),
            "feature_sum": work[keep_cols].sum(axis=1),
        }
    )
    sample_stats["feature_sum_outlier_score"] = _robust_z(sample_stats["feature_sum"].to_numpy(dtype=np.float32))
    sample_stats["is_feature_sum_outlier"] = np.abs(sample_stats["feature_sum_outlier_score"]) >= 3.0

    feature_stats_rows = []
    for col in keep_cols:
        values = pd.to_numeric(work[col], errors="coerce")
        feature_stats_rows.append(
            {
                "feature": col,
                "mean": float(values.mean()) if values.notna().any() else None,
                "std": float(values.std(ddof=0)) if values.notna().any() else None,
                "variance": float(values.var(ddof=0)) if values.notna().any() else None,
                "missing_fraction": float(values.isna().mean()),
            }
        )
    feature_stats = pd.DataFrame(feature_stats_rows).sort_values("variance", ascending=False)
    grouped = _group_numeric_summary(work, label_col="label", numeric_cols=keep_cols)
    top_effects = _rank_feature_effects(work, label_col="label", value_cols=keep_cols)

    sample_csv = out_dir / "cfdna_methylation_proxy__sample_summary.csv"
    feature_stats_csv = out_dir / "cfdna_methylation_proxy__feature_stats.csv"
    grouped_csv = out_dir / "cfdna_methylation_proxy__grouped_summary.csv"
    effects_csv = out_dir / "cfdna_methylation_proxy__top_feature_effects.csv"
    sample_stats.to_csv(sample_csv, index=False)
    feature_stats.to_csv(feature_stats_csv, index=False)
    if not grouped.empty:
        grouped.to_csv(grouped_csv, index=False)
    if not top_effects.empty:
        top_effects.to_csv(effects_csv, index=False)

    summary = {
        "samples": int(work.shape[0]),
        "features_considered": int(len(keep_cols)),
        "labels_provided": labels_path is not None,
        "sample_summary_csv": str(sample_csv),
        "feature_stats_csv": str(feature_stats_csv),
        "grouped_summary_csv": str(grouped_csv) if not grouped.empty else None,
        "top_feature_effects_csv": str(effects_csv) if not top_effects.empty else None,
        "outlier_samples": sample_stats.loc[sample_stats["is_feature_sum_outlier"], "sample_id"].astype(str).tolist(),
    }
    summary_json = out_dir / "cfdna_methylation_proxy__analysis_summary.json"
    summary_txt = out_dir / "cfdna_methylation_proxy__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(
        summary_txt,
        [
            f"Samples: {summary['samples']}",
            f"Features considered: {summary['features_considered']}",
            f"Labels provided: {summary['labels_provided']}",
        ],
    )
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def analyze_cfdna_region_signals(
    *,
    region_signal_table: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    max_features: int = 120,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA region-signal analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    region_path = _to_data_path(region_signal_table, path_kind="region signal table", must_exist=True)
    matrix, source_kind = _load_region_signal_matrix(region_path, max_features=max_features)

    labels_path = (
        _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    work = matrix.copy()
    work.index = work.index.astype(str)
    sample_stats = pd.DataFrame(
        {
            "sample_id": work.index.astype(str),
            "label": pd.Series(work.index, index=work.index).map(label_map).fillna("Unknown").to_numpy(),
            "region_signal_mean": work.mean(axis=1).to_numpy(dtype=np.float32),
            "region_signal_std": work.std(axis=1).to_numpy(dtype=np.float32),
            "region_signal_sum": work.sum(axis=1).to_numpy(dtype=np.float32),
        }
    )
    sample_stats["region_signal_outlier_score"] = _robust_z(sample_stats["region_signal_sum"].to_numpy(dtype=np.float32))
    sample_stats["is_region_signal_outlier"] = np.abs(sample_stats["region_signal_outlier_score"]) >= 3.0

    feature_stats_rows = []
    for col in work.columns:
        values = pd.to_numeric(work[col], errors="coerce")
        feature_stats_rows.append(
            {
                "region": str(col),
                "mean": float(values.mean()) if values.notna().any() else None,
                "std": float(values.std(ddof=0)) if values.notna().any() else None,
                "variance": float(values.var(ddof=0)) if values.notna().any() else None,
                "missing_fraction": float(values.isna().mean()),
            }
        )
    feature_stats = pd.DataFrame(feature_stats_rows).sort_values("variance", ascending=False)

    grouped = _group_numeric_summary(
        sample_stats,
        label_col="label",
        numeric_cols=["region_signal_mean", "region_signal_std", "region_signal_sum"],
    )
    labeled = work.copy()
    labeled.insert(0, "label", pd.Series(work.index, index=work.index).map(label_map).fillna("Unknown"))
    top_effects = _rank_feature_effects(labeled, label_col="label", value_cols=list(work.columns), max_features=30)

    sample_csv = out_dir / "cfdna_region_signal__sample_summary.csv"
    feature_stats_csv = out_dir / "cfdna_region_signal__feature_stats.csv"
    grouped_csv = out_dir / "cfdna_region_signal__grouped_summary.csv"
    effects_csv = out_dir / "cfdna_region_signal__top_region_effects.csv"
    matrix_csv = out_dir / "cfdna_region_signal__matrix.csv"
    sample_stats.to_csv(sample_csv, index=False)
    feature_stats.to_csv(feature_stats_csv, index=False)
    work.to_csv(matrix_csv)
    if not grouped.empty:
        grouped.to_csv(grouped_csv, index=False)
    if not top_effects.empty:
        top_effects.to_csv(effects_csv, index=False)

    summary = {
        "source_kind": source_kind,
        "samples": int(work.shape[0]),
        "regions_considered": int(work.shape[1]),
        "labels_provided": labels_path is not None,
        "sample_summary_csv": str(sample_csv),
        "feature_stats_csv": str(feature_stats_csv),
        "matrix_csv": str(matrix_csv),
        "grouped_summary_csv": str(grouped_csv) if not grouped.empty else None,
        "top_region_effects_csv": str(effects_csv) if not top_effects.empty else None,
        "outlier_samples": sample_stats.loc[sample_stats["is_region_signal_outlier"], "sample_id"].astype(str).tolist(),
    }
    summary_json = out_dir / "cfdna_region_signal__analysis_summary.json"
    summary_txt = out_dir / "cfdna_region_signal__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(
        summary_txt,
        [
            f"Source kind: {source_kind}",
            f"Samples: {summary['samples']}",
            f"Regions considered: {summary['regions_considered']}",
            f"Labels provided: {summary['labels_provided']}",
        ],
    )
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def analyze_cfdna_cnv(
    *,
    cnv_dir: str | Path,
    output_dir: str | Path,
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    max_bins: int = 1200,
    max_samples: int | None = None,
    arm_burden_dir: str | Path | None = None,
    segments_dir: str | Path | None = None,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    cnv_path = _to_data_path(cnv_dir, path_kind="cnv dir", must_exist=True)
    if not cnv_path.is_dir():
        raise NotADirectoryError(f"cnv dir is not a folder: {cnv_path}")
    arm_burden_path = (
        _to_data_path(arm_burden_dir, path_kind="arm burden dir", must_exist=True)
        if arm_burden_dir is not None
        else _infer_cnv_aux_dir(cnv_path, "arm_burden")
    )
    segments_path = (
        _to_data_path(segments_dir, path_kind="segments dir", must_exist=True)
        if segments_dir is not None
        else _infer_cnv_aux_dir(cnv_path, "segments")
    )

    labels_path = (
        _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)

    matrix = _cnv_matrix_from_dir(cnv_path, max_bins=max_bins, max_samples=max_samples)
    sample_summary = pd.DataFrame(
        {
            "sample_id": matrix.index.astype(str),
            "label": pd.Series(matrix.index, index=matrix.index).map(label_map).fillna("Unknown").to_numpy(),
            "mean_abs_log2": np.abs(matrix.to_numpy()).mean(axis=1),
            "std_log2": matrix.to_numpy().std(axis=1),
            "amp_bin_fraction": (matrix.to_numpy() > 1.0).mean(axis=1),
            "del_bin_fraction": (matrix.to_numpy() < -1.0).mean(axis=1),
        }
    )
    sample_summary["cnv_burden_outlier_score"] = _robust_z(sample_summary["mean_abs_log2"].to_numpy(dtype=np.float32))
    sample_summary["is_cnv_burden_outlier"] = np.abs(sample_summary["cnv_burden_outlier_score"]) >= 3.0

    summary_path = cnv_path / "cnv_summary.parquet"
    summary_csv_path = cnv_path / "cnv_summary.csv"
    if summary_path.exists() or summary_csv_path.exists():
        cnv_summary_df = pd.read_parquet(summary_path) if summary_path.exists() else pd.read_csv(summary_csv_path)
        if "sample_id" in cnv_summary_df.columns:
            cnv_summary_df = cnv_summary_df.copy()
            cnv_summary_df["sample_id"] = cnv_summary_df["sample_id"].astype(str)
            sample_summary = sample_summary.merge(cnv_summary_df, on="sample_id", how="left", suffixes=("", "__reported"))

    arm_sample_csv = None
    arm_grouped_csv = None
    top_arms_csv = None
    if arm_burden_path is not None:
        arm_df = _load_arm_burden_table(arm_burden_path)
        if not arm_df.empty:
            arm_sample = (
                arm_df.groupby("sample_id", as_index=False)
                .agg(
                    arm_count=("arm", "nunique"),
                    arm_mean_abs_signal=("arm_signal", lambda s: float(np.abs(pd.to_numeric(s, errors="coerce")).mean())),
                    arm_max_abs_signal=("arm_signal", lambda s: float(np.abs(pd.to_numeric(s, errors="coerce")).max())),
                )
            )
            sample_summary = sample_summary.merge(arm_sample, on="sample_id", how="left")
            arm_matrix = arm_df.pivot_table(index="sample_id", columns="arm", values="arm_signal", fill_value=0.0)
            top_arms = arm_matrix.var(axis=0).sort_values(ascending=False).head(min(30, arm_matrix.shape[1]))
            top_arm_df = pd.DataFrame({"arm": top_arms.index.astype(str), "variance": top_arms.to_numpy(dtype=np.float32)})
            for label_name, part in arm_df.assign(label=arm_df["sample_id"].map(label_map).fillna("Unknown")).groupby("label"):
                means = part.groupby("arm")["arm_signal"].mean()
                top_arm_df[f"mean__{label_name}"] = top_arm_df["arm"].map(means.to_dict())
            arm_grouped = _group_numeric_summary(
                sample_summary,
                label_col="label",
                numeric_cols=[col for col in ("arm_count", "arm_mean_abs_signal", "arm_max_abs_signal") if col in sample_summary.columns],
            )
            arm_sample_csv = out_dir / "cfdna_cnv__arm_sample_summary.csv"
            top_arms_csv = out_dir / "cfdna_cnv__top_variable_arms.csv"
            arm_sample.to_csv(arm_sample_csv, index=False)
            top_arm_df.to_csv(top_arms_csv, index=False)
            if not arm_grouped.empty:
                arm_grouped_csv = out_dir / "cfdna_cnv__arm_grouped_summary.csv"
                arm_grouped.to_csv(arm_grouped_csv, index=False)

    segment_sample_csv = None
    if segments_path is not None:
        segments_df = _load_segments_table(segments_path)
        if not segments_df.empty:
            segment_sample = (
                segments_df.groupby("sample_id", as_index=False)
                .agg(
                    segment_count=("segment_id", "nunique"),
                    mean_segment_bins=("n_bins", "mean"),
                    mean_abs_segment_log2=("mean_log2_ratio", lambda s: float(np.abs(pd.to_numeric(s, errors="coerce")).mean())),
                    max_abs_segment_log2=("mean_log2_ratio", lambda s: float(np.abs(pd.to_numeric(s, errors="coerce")).max())),
                )
            )
            sample_summary = sample_summary.merge(segment_sample, on="sample_id", how="left")
            segment_sample_csv = out_dir / "cfdna_cnv__segment_sample_summary.csv"
            segment_sample.to_csv(segment_sample_csv, index=False)

    numeric_cols = [c for c in sample_summary.columns if c not in {"sample_id", "label"} and pd.api.types.is_numeric_dtype(sample_summary[c])]
    grouped = _group_numeric_summary(sample_summary, label_col="label", numeric_cols=numeric_cols)

    top_bins = matrix.var(axis=0).sort_values(ascending=False).head(min(50, matrix.shape[1]))
    top_bin_df = pd.DataFrame({"bin": top_bins.index, "variance": top_bins.to_numpy()})
    labels = sorted({str(v) for v in sample_summary["label"].tolist()})
    if labels:
        matrix_with_label = matrix.copy()
        matrix_with_label.insert(0, "label", sample_summary.set_index("sample_id").loc[matrix.index, "label"].astype(str).to_numpy())
        for label_name, part in matrix_with_label.groupby("label"):
            means = part.drop(columns=["label"]).mean(axis=0)
            top_bin_df[f"mean__{label_name}"] = top_bin_df["bin"].map(means.to_dict())

    sample_csv = out_dir / "cfdna_cnv__sample_summary.csv"
    grouped_csv = out_dir / "cfdna_cnv__grouped_summary.csv"
    top_bins_csv = out_dir / "cfdna_cnv__top_variable_bins.csv"
    sample_summary.to_csv(sample_csv, index=False)
    if not grouped.empty:
        grouped.to_csv(grouped_csv, index=False)
    top_bin_df.to_csv(top_bins_csv, index=False)

    summary = {
        "samples": int(sample_summary.shape[0]),
        "bins": int(matrix.shape[1]),
        "labels_provided": labels_path is not None,
        "sample_summary_csv": str(sample_csv),
        "grouped_summary_csv": str(grouped_csv) if not grouped.empty else None,
        "top_variable_bins_csv": str(top_bins_csv),
        "arm_sample_summary_csv": str(arm_sample_csv) if arm_sample_csv else None,
        "arm_grouped_summary_csv": str(arm_grouped_csv) if arm_grouped_csv else None,
        "top_variable_arms_csv": str(top_arms_csv) if top_arms_csv else None,
        "segment_sample_summary_csv": str(segment_sample_csv) if segment_sample_csv else None,
        "outlier_samples": sample_summary.loc[sample_summary["is_cnv_burden_outlier"], "sample_id"].astype(str).tolist(),
    }
    summary_json = out_dir / "cfdna_cnv__analysis_summary.json"
    summary_txt = out_dir / "cfdna_cnv__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(
        summary_txt,
        [
            f"Samples: {summary['samples']}",
            f"Bins retained: {summary['bins']}",
            f"Labels provided: {summary['labels_provided']}",
        ],
    )
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def analyze_cfdna_signal_matrix(
    *,
    matrix_table: str | Path,
    output_dir: str | Path,
    signal_family: str = "signal_matrix",
    labels_table: str | Path | None = None,
    sample_id_col: str = "sample_id",
    label_col: str = "her2_status",
    max_features: int = 1000,
    max_source_rows: int | None = 50000,
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA supplied matrix analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)
    matrix_path = _to_data_path(matrix_table, path_kind="cfDNA supplied signal matrix", must_exist=True)
    loaded = load_signal_matrix(matrix_path, max_features=max_features, max_source_rows=max_source_rows)
    matrix = loaded.matrix.astype(float)

    labels_path = (
        _to_data_path(labels_table, path_kind="cfDNA labels table", must_exist=True)
        if labels_table is not None
        else None
    )
    label_source = "not_provided"
    if labels_path is not None:
        _, label_map = _load_label_map(labels_path, sample_id_col=sample_id_col, label_col=label_col)
        label_source = "labels_table"
    else:
        label_map, inferred_source = infer_label_map_from_sample_ids(matrix.index.astype(str).tolist())
        if inferred_source:
            label_source = inferred_source

    labels = pd.Series(matrix.index.astype(str), index=matrix.index).map(label_map).fillna("Unknown")
    values = matrix.to_numpy(dtype=np.float32)
    sample_stats = pd.DataFrame(
        {
            "sample_id": matrix.index.astype(str),
            "label": labels.to_numpy(),
            "matrix_signal_mean": matrix.mean(axis=1).to_numpy(),
            "matrix_signal_std": matrix.std(axis=1, ddof=0).to_numpy(),
            "matrix_signal_sum": matrix.sum(axis=1, min_count=1).to_numpy(),
            "matrix_abs_signal_mean": matrix.abs().mean(axis=1).to_numpy(),
            "missing_fraction": matrix.isna().mean(axis=1).to_numpy(),
        }
    )
    sample_stats["matrix_signal_outlier_score"] = _robust_z(sample_stats["matrix_abs_signal_mean"].to_numpy(dtype=np.float32))
    sample_stats["is_matrix_signal_outlier"] = np.abs(sample_stats["matrix_signal_outlier_score"]) >= 3.0

    feature_rows: list[dict[str, Any]] = []
    for col in matrix.columns:
        series = pd.to_numeric(matrix[col], errors="coerce")
        feature_rows.append(
            {
                "feature": str(col),
                "mean": float(series.mean()) if series.notna().any() else None,
                "std": float(series.std(ddof=0)) if series.notna().any() else None,
                "variance": float(series.var(ddof=0)) if series.notna().any() else None,
                "missing_fraction": float(series.isna().mean()),
            }
        )
    feature_stats = pd.DataFrame(feature_rows).sort_values("variance", ascending=False)
    numeric_cols = [
        "matrix_signal_mean",
        "matrix_signal_std",
        "matrix_signal_sum",
        "matrix_abs_signal_mean",
    ]
    grouped = _group_numeric_summary(sample_stats, label_col="label", numeric_cols=numeric_cols)

    labeled_matrix = matrix.copy()
    labeled_matrix.insert(0, "label", labels.astype(str).to_numpy())
    top_effects = _rank_feature_effects(labeled_matrix, label_col="label", value_cols=list(matrix.columns), max_features=50)

    projection = pca_projection(matrix)
    if not projection.empty:
        projection["label"] = projection["sample_id"].map(label_map).fillna("Unknown")

    sample_csv = out_dir / f"cfdna_{signal_family}__sample_summary.csv"
    feature_stats_csv = out_dir / f"cfdna_{signal_family}__feature_stats.csv"
    grouped_csv = out_dir / f"cfdna_{signal_family}__grouped_summary.csv"
    effects_csv = out_dir / f"cfdna_{signal_family}__top_feature_effects.csv"
    projection_csv = out_dir / f"cfdna_{signal_family}__projection.csv"
    matrix_csv = out_dir / f"cfdna_{signal_family}__matrix.csv"
    sample_stats.to_csv(sample_csv, index=False)
    feature_stats.to_csv(feature_stats_csv, index=False)
    matrix.to_csv(matrix_csv)
    if not grouped.empty:
        grouped.to_csv(grouped_csv, index=False)
    if not top_effects.empty:
        top_effects.to_csv(effects_csv, index=False)
    if not projection.empty:
        projection.to_csv(projection_csv, index=False)

    summary = {
        **matrix_summary_payload(loaded, signal_family=signal_family, source_path=matrix_path),
        "labels_provided": labels_path is not None,
        "label_source": label_source,
        "label_classes": sorted({str(value) for value in labels.astype(str).tolist()}),
        "sample_summary_csv": str(sample_csv),
        "feature_stats_csv": str(feature_stats_csv),
        "grouped_summary_csv": str(grouped_csv) if not grouped.empty else None,
        "top_feature_effects_csv": str(effects_csv) if not top_effects.empty else None,
        "projection_csv": str(projection_csv) if not projection.empty else None,
        "matrix_csv": str(matrix_csv),
        "outlier_samples": sample_stats.loc[sample_stats["is_matrix_signal_outlier"], "sample_id"].astype(str).tolist(),
    }
    summary_json = out_dir / f"cfdna_{signal_family}__analysis_summary.json"
    summary_txt = out_dir / f"cfdna_{signal_family}__analysis_summary.txt"
    summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_summary_text(
        summary_txt,
        [
            f"Signal family: {signal_family}",
            f"Samples: {summary['samples']}",
            f"Features considered: {summary['features_considered']}",
            f"Label source: {summary['label_source']}",
            f"Source kind: {summary['source_kind']}",
        ],
    )
    summary["summary_json"] = str(summary_json)
    summary["summary_txt"] = str(summary_txt)
    return summary


def run_cfdna_analysis_suite(
    *,
    output_dir: str | Path,
    cfdna_features_dir: str | Path | None = None,
    labels_table: str | Path | None = None,
    labels_sample_col: str = "sample_id",
    labels_label_col: str = "her2_status",
    frag_dir: str | Path | None = None,
    meth_summary_path: str | Path | None = None,
    cnv_dir: str | Path | None = None,
    region_signal_table: str | Path | None = None,
    cnv_matrix_table: str | Path | None = None,
    methylation_matrix_table: str | Path | None = None,
    signal_matrix_table: str | Path | None = None,
    matrix_max_features: int = 1000,
    matrix_max_source_rows: int | None = 50000,
    arm_burden_dir: str | Path | None = None,
    segments_dir: str | Path | None = None,
    supervised_modeling: str = "auto",
    supervised_backend: str = "auto",
) -> dict[str, Any]:
    out_dir = _to_data_path(output_dir, path_kind="cfDNA analysis output dir", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)

    # TODO(superhy): after the data disk is mounted, validate this suite on the full
    # GSE243474 cohort and tune the ranking heuristics against real label distributions.
    summary: dict[str, Any] = {
        "output_dir": str(out_dir),
        "modules": {},
    }

    if cfdna_features_dir is not None:
        summary["modules"]["feature_space"] = analyze_cfdna_feature_space(
            cfdna_features_dir=cfdna_features_dir,
            output_dir=out_dir / "feature_space",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
        )

    if frag_dir is not None:
        summary["modules"]["fragmentomics"] = analyze_cfdna_fragmentomics(
            frag_dir=frag_dir,
            output_dir=out_dir / "fragmentomics",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
        )

    if meth_summary_path is not None:
        summary["modules"]["methylation_proxy"] = analyze_cfdna_methylation_proxy(
            meth_summary_path=meth_summary_path,
            output_dir=out_dir / "methylation_proxy",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
        )

    if region_signal_table is not None:
        summary["modules"]["region_signal"] = analyze_cfdna_region_signals(
            region_signal_table=region_signal_table,
            output_dir=out_dir / "region_signal",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
        )

    if cnv_dir is not None:
        summary["modules"]["cnv"] = analyze_cfdna_cnv(
            cnv_dir=cnv_dir,
            output_dir=out_dir / "cnv",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            arm_burden_dir=arm_burden_dir,
            segments_dir=segments_dir,
        )

    if cnv_matrix_table is not None:
        summary["modules"]["cnv_matrix"] = analyze_cfdna_signal_matrix(
            matrix_table=cnv_matrix_table,
            output_dir=out_dir / "cnv_matrix",
            signal_family="cnv_matrix",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            max_features=matrix_max_features,
            max_source_rows=matrix_max_source_rows,
        )

    if methylation_matrix_table is not None:
        summary["modules"]["methylation_matrix"] = analyze_cfdna_signal_matrix(
            matrix_table=methylation_matrix_table,
            output_dir=out_dir / "methylation_matrix",
            signal_family="methylation_matrix",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            max_features=matrix_max_features,
            max_source_rows=matrix_max_source_rows,
        )

    if signal_matrix_table is not None:
        summary["modules"]["signal_matrix"] = analyze_cfdna_signal_matrix(
            matrix_table=signal_matrix_table,
            output_dir=out_dir / "signal_matrix",
            signal_family="signal_matrix",
            labels_table=labels_table,
            sample_id_col=labels_sample_col,
            label_col=labels_label_col,
            max_features=matrix_max_features,
            max_source_rows=matrix_max_source_rows,
        )

    if str(supervised_modeling or "auto").lower() not in {"off", "false", "0", "none"}:
        supervised_summary = run_supervised_modeling(
            output_dir=out_dir / "supervised_modeling",
            labels_table=labels_table,
            labels_sample_col=labels_sample_col,
            labels_label_col=labels_label_col,
            cfdna_features_dir=cfdna_features_dir,
            cnv_matrix_table=cnv_matrix_table,
            methylation_matrix_table=methylation_matrix_table,
            signal_matrix_table=signal_matrix_table,
            matrix_max_features=matrix_max_features,
            matrix_max_source_rows=matrix_max_source_rows,
            backend=supervised_backend,
        )
        summary["modules"]["supervised_modeling"] = supervised_summary

    summary_path = out_dir / "cfdna_analysis_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    summary_txt = out_dir / "cfdna_analysis_summary.txt"
    lines = [f"Modules run: {', '.join(summary['modules'].keys()) if summary['modules'] else 'none'}"]
    for name, module_summary in summary["modules"].items():
        module_items = ", ".join(f"{k}={v}" for k, v in module_summary.items() if isinstance(v, (str, int, float, bool)) and not str(k).endswith(("csv", "json", "txt")))
        lines.append(f"- {name}: {module_items}")
    _write_summary_text(summary_txt, lines)
    summary["summary_json"] = str(summary_path)
    summary["summary_txt"] = str(summary_txt)
    return summary

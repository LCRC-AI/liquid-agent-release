from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any, Iterable

_TABLE_SUFFIXES = {".csv", ".tsv"}
_EFFECT_HINTS = ("effect", "top_feature", "top_region", "top_arm", "top_motif", "label_metric")
_GROUP_HINTS = ("grouped_summary", "label_metric_summary", "pairwise_label_summary")
_SAMPLE_HINTS = ("sample_summary", "patient_summary", "summary")
_BIGBED_HINTS = ("bigbed_track_summary", "bigbed_chromosome_summary", "bigbed_representative_density")
_NUMERIC_EFFECT_PRIORITY = (
    "effect_size",
    "signed_effect",
    "abs_effect",
    "mean_difference",
    "difference",
    "delta",
    "log2fc",
    "score",
)
_ID_COLUMN_PRIORITY = (
    "feature",
    "region",
    "gene",
    "arm",
    "motif",
    "metric",
    "chromosome",
    "sample_id",
    "patient_id",
    "label",
    "group",
)


def _iter_json_nodes(value: Any, *, limit: int = 5000) -> Iterable[Any]:
    stack = [value]
    seen = 0
    while stack and seen < limit:
        node = stack.pop()
        seen += 1
        yield node
        if isinstance(node, dict):
            stack.extend(reversed(list(node.values())))
        elif isinstance(node, list):
            stack.extend(reversed(node))


def _coerce_path(value: Any, *, base_dir: Path, dataset_root: Path) -> Path | None:
    if not isinstance(value, (str, Path)):
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "null", "false"}:
        return None
    path = Path(text).expanduser()
    candidates = [path] if path.is_absolute() else [base_dir / path, dataset_root / path]
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except Exception:
            continue
        if resolved.is_file() and resolved.suffix.lower() in _TABLE_SUFFIXES:
            return resolved
    return None


def _infer_modality(text: str) -> str:
    lowered = text.lower()
    if any(token in lowered for token in ("bigbed", "big bed", "browser_track", "browser track", "track_summary")):
        return "browser_track"
    if any(token in lowered for token in ("meth", "methyl", "cpg", "beta")):
        return "methylation"
    if any(token in lowered for token in ("cnv", "copy", "arm", "segment", "log2", "aneuploid")):
        return "copy_number"
    if any(token in lowered for token in ("fragment", "frag", "motif", "wps", "nucleosome")):
        return "fragmentomics"
    if any(token in lowered for token in ("variant", "vaf", "mutation", "maf", "snv")):
        return "variant"
    if "region" in lowered:
        return "region_signal"
    if any(token in lowered for token in ("matrix", "feature_space", "projection")):
        return "signal_matrix"
    return "liquid_biopsy"



def _task_keys_for(modality: str, kind: str) -> list[str]:
    if modality == "browser_track":
        return ["cfdna_raw_signal_visualization", "cfdna_raw_signal_analysis", "liquid_biopsy_method_advisor", "review_results"]
    if kind == "sample_outliers":
        if modality == "variant":
            return ["cfdna_raw_signal_visualization", "cfdna_raw_signal_analysis", "liquid_biopsy_method_advisor", "review_results"]
        return ["cfdna_visualization", "cfdna_raw_signal_visualization", "liquid_biopsy_method_advisor", "review_results"]
    if modality == "variant":
        return ["cfdna_raw_signal_visualization", "cfdna_raw_signal_analysis", "liquid_biopsy_method_advisor", "review_results"]
    if modality in {"methylation", "copy_number", "fragmentomics", "region_signal", "signal_matrix"}:
        return ["cfdna_visualization", "cfdna_analysis", "liquid_biopsy_method_advisor", "review_results"]
    return ["liquid_biopsy_method_advisor", "review_results"]

def _followup_for(modality: str, kind: str) -> str:
    if kind == "sample_outliers":
        return "inspect flagged samples before using the result for biological interpretation"
    if modality == "browser_track":
        return "compare browser-track coverage, chromosome distribution, and representative density before biological interpretation"
    if modality == "methylation":
        return "review top methylation regions/features with grouped plots and metadata coverage checks"
    if modality == "copy_number":
        return "inspect CNV burden, arm-level summaries, and label-stratified copy-number plots"
    if modality == "fragmentomics":
        return "inspect fragment-length, end-motif, and grouped fragmentomics summaries"
    if modality == "variant":
        return "inspect VAF, gene/sample summaries, and potential low-frequency variant follow-up"
    if modality == "region_signal":
        return "inspect top regions with grouped signal plots and input-region annotations"
    return "review the content-derived signal and decide whether a focused follow-up analysis is warranted"


def _safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(str(value).strip())
    except Exception:
        return None
    if not math.isfinite(number):
        return None
    return number


def _truthy_cell(value: Any) -> bool:
    text = str(value or "").strip().lower()
    return text in {"1", "true", "t", "yes", "y", "outlier"}


def _read_table(path: Path, *, max_rows: int = 200) -> tuple[list[str], list[dict[str, str]]] | None:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    try:
        with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.DictReader(handle, delimiter=delimiter)
            header = [str(item or "").strip() for item in (reader.fieldnames or [])]
            rows: list[dict[str, str]] = []
            for row in reader:
                rows.append({str(key or "").strip(): str(value or "").strip() for key, value in row.items()})
                if len(rows) >= max_rows:
                    break
    except Exception:
        return None
    if not header:
        return None
    return header, rows


def _preferred_column(columns: list[str], priority: tuple[str, ...]) -> str | None:
    lowered = {column.lower(): column for column in columns}
    for token in priority:
        if token in lowered:
            return lowered[token]
    for token in priority:
        for column in columns:
            if token in column.lower():
                return column
    return None


def _effect_signal(path: Path, header: list[str], rows: list[dict[str, str]], *, hint: str) -> dict[str, Any] | None:
    numeric_cols: list[str] = []
    for preferred in _NUMERIC_EFFECT_PRIORITY:
        column = _preferred_column(header, (preferred,))
        if column and column not in numeric_cols:
            numeric_cols.append(column)
    for column in header:
        if column in numeric_cols:
            continue
        if any(_safe_float(row.get(column)) is not None for row in rows[:20]):
            numeric_cols.append(column)
    if not numeric_cols or not rows:
        return None
    best: tuple[float, float, str, dict[str, str]] | None = None
    for column in numeric_cols:
        for row in rows:
            value = _safe_float(row.get(column))
            if value is None:
                continue
            score = abs(value)
            if best is None or score > best[0]:
                best = (score, value, column, row)
    if best is None:
        return None
    abs_value, signed_value, metric, row = best
    label_col = _preferred_column(header, _ID_COLUMN_PRIORITY)
    label = str(row.get(label_col or "", "")).strip() if label_col else ""
    modality = _infer_modality(f"{path.name} {hint} {' '.join(header)}")
    top_label = f" `{label}`" if label else ""
    return {
        "signal_id": f"{kind_slug(modality)}_effect_{path.stem}",
        "kind": "label_effect_ranking",
        "modality": modality,
        "severity": "follow_up" if abs_value > 0 else "info",
        "source_path": str(path),
        "metric": metric,
        "value": signed_value,
        "evidence": f"Ranked effect table `{path.name}` has top{top_label} {metric}={signed_value:.4g} across {len(rows)} previewed row(s).",
        "recommended_followup": _followup_for(modality, "label_effect_ranking"),
        "recommended_task_keys": _task_keys_for(modality, "label_effect_ranking"),
        "interpretation_limit": "Effect tables rank group separation in this dataset; they are not validated biomarkers without metadata QC and independent validation.",
    }


def _grouped_signal(path: Path, header: list[str], rows: list[dict[str, str]], *, hint: str) -> dict[str, Any] | None:
    if not rows:
        return None
    modality = _infer_modality(f"{path.name} {hint} {' '.join(header)}")
    group_col = _preferred_column(header, ("label", "group", "class", "condition", "status"))
    labels: list[str] = []
    if group_col:
        labels = sorted({str(row.get(group_col, "")).strip() for row in rows if str(row.get(group_col, "")).strip()})
    label_text = f" across {len(labels)} group(s)" if labels else ""
    return {
        "signal_id": f"{kind_slug(modality)}_grouped_{path.stem}",
        "kind": "label_group_summary",
        "modality": modality,
        "severity": "info",
        "source_path": str(path),
        "metric": "rows",
        "value": len(rows),
        "evidence": f"Grouped summary `{path.name}` contains {len(rows)} previewed row(s){label_text}.",
        "recommended_followup": _followup_for(modality, "label_group_summary"),
        "recommended_task_keys": _task_keys_for(modality, "label_group_summary"),
        "interpretation_limit": "Grouped summaries require label coverage and sample-balance checks before biological interpretation.",
    }


def _outlier_signal(path: Path, header: list[str], rows: list[dict[str, str]], *, hint: str) -> dict[str, Any] | None:
    if not rows:
        return None
    outlier_flag_cols = [column for column in header if "outlier" in column.lower() and column.lower().startswith("is_")]
    outlier_score_cols = [column for column in header if "outlier_score" in column.lower()]
    sample_col = _preferred_column(header, ("sample_id", "sample", "patient_id", "patient", "case_id"))
    flagged: list[str] = []
    max_score: float | None = None
    max_sample = ""
    for row in rows:
        sample = str(row.get(sample_col or "", "")).strip() if sample_col else ""
        if any(_truthy_cell(row.get(column)) for column in outlier_flag_cols):
            flagged.append(sample or f"row_{len(flagged) + 1}")
        for column in outlier_score_cols:
            score = _safe_float(row.get(column))
            if score is None:
                continue
            if max_score is None or abs(score) > abs(max_score):
                max_score = score
                max_sample = sample
            if abs(score) >= 3.0 and sample:
                flagged.append(sample)
    flagged = list(dict.fromkeys(item for item in flagged if item))
    if not flagged and (max_score is None or abs(max_score) < 3.0):
        return None
    modality = _infer_modality(f"{path.name} {hint} {' '.join(header)}")
    evidence_detail = ", ".join(flagged[:8]) if flagged else (max_sample or "one row")
    value = len(flagged) if flagged else max_score
    return {
        "signal_id": f"{kind_slug(modality)}_outliers_{path.stem}",
        "kind": "sample_outliers",
        "modality": modality,
        "severity": "follow_up",
        "source_path": str(path),
        "metric": "outlier_samples" if flagged else "max_outlier_score",
        "value": value,
        "evidence": f"Sample summary `{path.name}` flags potential outlier sample(s): {evidence_detail}.",
        "recommended_followup": _followup_for(modality, "sample_outliers"),
        "recommended_task_keys": _task_keys_for(modality, "sample_outliers"),
        "interpretation_limit": "Outlier flags are QC prompts; they do not by themselves prove biological abnormality.",
    }


def _bigbed_track_signal(path: Path, header: list[str], rows: list[dict[str, str]], *, hint: str) -> dict[str, Any] | None:
    if not rows:
        return None
    interval_col = _preferred_column(header, ("n_intervals_counted", "n_intervals", "interval_count"))
    covered_col = _preferred_column(header, ("total_interval_bp", "covered_interval_bp", "covered_bp"))
    track_col = _preferred_column(header, ("file_name", "track", "sample_id"))
    if not interval_col and not covered_col:
        return None
    total_intervals = 0.0
    total_covered = 0.0
    best_track = ""
    best_covered = -1.0
    for row in rows:
        intervals = _safe_float(row.get(interval_col or "")) or 0.0
        covered = _safe_float(row.get(covered_col or "")) or 0.0
        total_intervals += intervals
        total_covered += covered
        if covered > best_covered:
            best_covered = covered
            best_track = str(row.get(track_col or "", "")).strip()
    track_text = f"; largest covered-bp track is `{best_track}`" if best_track and best_covered >= 0 else ""
    return {
        "signal_id": f"browser_track_bigbed_track_{path.stem}",
        "kind": "browser_track_distribution",
        "modality": "browser_track",
        "severity": "follow_up",
        "source_path": str(path),
        "metric": "n_intervals_counted",
        "value": total_intervals,
        "evidence": (
            f"bigBed track summary `{path.name}` contains {len(rows)} track(s), "
            f"{total_intervals:,.0f} counted intervals and {total_covered:,.0f} covered interval bp{track_text}."
        ),
        "recommended_followup": _followup_for("browser_track", "browser_track_distribution"),
        "recommended_task_keys": _task_keys_for("browser_track", "browser_track_distribution"),
        "interpretation_limit": "Browser-track interval counts summarize genomic signal coverage only; sample biology requires metadata and assay context.",
    }


def _bigbed_chromosome_signal(path: Path, header: list[str], rows: list[dict[str, str]], *, hint: str) -> dict[str, Any] | None:
    if not rows:
        return None
    chrom_col = _preferred_column(header, ("chromosome", "chrom"))
    interval_col = _preferred_column(header, ("n_intervals", "n_intervals_counted", "interval_count"))
    if not chrom_col or not interval_col:
        return None
    by_chrom: dict[str, float] = {}
    for row in rows:
        chrom = str(row.get(chrom_col, "")).strip()
        if not chrom:
            continue
        by_chrom[chrom] = by_chrom.get(chrom, 0.0) + (_safe_float(row.get(interval_col)) or 0.0)
    if not by_chrom:
        return None
    top_chrom, top_count = sorted(by_chrom.items(), key=lambda item: item[1], reverse=True)[0]
    return {
        "signal_id": f"browser_track_bigbed_chrom_{path.stem}",
        "kind": "chromosome_interval_distribution",
        "modality": "browser_track",
        "severity": "follow_up",
        "source_path": str(path),
        "metric": "n_intervals",
        "value": top_count,
        "evidence": (
            f"bigBed chromosome summary `{path.name}` covers {len(by_chrom)} chromosome(s); "
            f"highest interval count is on `{top_chrom}` ({top_count:,.0f} intervals across tracks)."
        ),
        "recommended_followup": _followup_for("browser_track", "chromosome_interval_distribution"),
        "recommended_task_keys": _task_keys_for("browser_track", "chromosome_interval_distribution"),
        "interpretation_limit": "Chromosome-level interval load is a coverage/QC pattern unless interpreted with matched sample metadata and assay design.",
    }


def _bigbed_density_signal(path: Path, header: list[str], rows: list[dict[str, str]], *, hint: str) -> dict[str, Any] | None:
    if not rows:
        return None
    chrom_col = _preferred_column(header, ("chromosome", "chrom"))
    density_col = _preferred_column(header, ("intervals_per_mb", "density", "interval_count"))
    track_col = _preferred_column(header, ("file_name", "track", "sample_id"))
    if not density_col:
        return None
    max_density = -1.0
    max_track = ""
    chrom = ""
    for row in rows:
        density = _safe_float(row.get(density_col))
        if density is None or density <= max_density:
            continue
        max_density = density
        max_track = str(row.get(track_col or "", "")).strip()
        chrom = str(row.get(chrom_col or "", "")).strip()
    if max_density < 0:
        return None
    locus_text = f" on `{chrom}`" if chrom else ""
    track_text = f" in `{max_track}`" if max_track else ""
    return {
        "signal_id": f"browser_track_bigbed_density_{path.stem}",
        "kind": "representative_density_profile",
        "modality": "browser_track",
        "severity": "follow_up",
        "source_path": str(path),
        "metric": density_col,
        "value": max_density,
        "evidence": (
            f"Representative bigBed density table `{path.name}` reports a maximum of "
            f"{max_density:,.2f} intervals/Mb{track_text}{locus_text}."
        ),
        "recommended_followup": _followup_for("browser_track", "representative_density_profile"),
        "recommended_task_keys": _task_keys_for("browser_track", "representative_density_profile"),
        "interpretation_limit": "Representative density profiles are useful for QC and track comparison, not standalone diagnostic evidence.",
    }


def _bigbed_table_signal(path: Path, header: list[str], rows: list[dict[str, str]], *, hint: str) -> dict[str, Any] | None:
    hint_text = f"{hint} {path.name}".lower()
    if "bigbed_track_summary" in hint_text:
        return _bigbed_track_signal(path, header, rows, hint=hint)
    if "bigbed_chromosome_summary" in hint_text:
        return _bigbed_chromosome_signal(path, header, rows, hint=hint)
    if "bigbed_representative_density" in hint_text:
        return _bigbed_density_signal(path, header, rows, hint=hint)
    return None


def kind_slug(value: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in value.lower()).strip("_") or "signal"


def _summary_outlier_signals(path: Path, payload: Any) -> list[dict[str, Any]]:
    signals: list[dict[str, Any]] = []
    for node in _iter_json_nodes(payload):
        if not isinstance(node, dict):
            continue
        value = node.get("outlier_samples") or node.get("outliers")
        if not isinstance(value, list) or not value:
            continue
        samples = [str(item).strip() for item in value[:20] if str(item).strip()]
        if not samples:
            continue
        node_text = f"{path.name} " + " ".join(str(key) for key in node.keys())
        modality = _infer_modality(node_text)
        signals.append(
            {
                "signal_id": f"{kind_slug(modality)}_outliers_{path.stem}",
                "kind": "sample_outliers",
                "modality": modality,
                "severity": "follow_up",
                "source_path": str(path),
                "metric": "outlier_samples",
                "value": len(samples),
                "evidence": f"Summary `{path.name}` reports potential outlier sample(s): {', '.join(samples[:8])}.",
                "recommended_followup": _followup_for(modality, "sample_outliers"),
                "recommended_task_keys": _task_keys_for(modality, "sample_outliers"),
                "interpretation_limit": "Outlier flags are QC prompts; they do not by themselves prove biological abnormality.",
            }
        )
    return signals


def _summary_label_signal(path: Path, payload: Any) -> dict[str, Any] | None:
    labels_used = False
    effect_or_group_reference = False
    modality_text = path.name
    for node in _iter_json_nodes(payload):
        if not isinstance(node, dict):
            continue
        if bool(node.get("labels_provided")):
            labels_used = True
            modality_text += " " + " ".join(str(key) for key in node.keys())
        for key, value in node.items():
            key_text = str(key).lower()
            if isinstance(value, str) and ("effect" in key_text or "grouped" in key_text or "label_metric" in key_text):
                effect_or_group_reference = True
                modality_text += f" {key_text} {value}"
    if not labels_used or not effect_or_group_reference:
        return None
    modality = _infer_modality(modality_text)
    return {
        "signal_id": f"{kind_slug(modality)}_labels_{path.stem}",
        "kind": "metadata_labels_used",
        "modality": modality,
        "severity": "info",
        "source_path": str(path),
        "metric": "labels_provided",
        "value": True,
        "evidence": f"Summary `{path.name}` indicates metadata labels were used for grouped/effect outputs.",
        "recommended_followup": "check label coverage and class balance before interpreting grouped liquid-biopsy results",
        "recommended_task_keys": _task_keys_for(modality, "metadata_labels_used"),
        "interpretation_limit": "Label-aware outputs depend on metadata quality, class balance, and sample matching.",
    }


def _candidate_tables_from_payload(path: Path, payload: Any, *, dataset_root: Path) -> list[tuple[Path, str]]:
    candidates: list[tuple[Path, str]] = []
    base_dir = path.parent
    for node in _iter_json_nodes(payload):
        if not isinstance(node, dict):
            continue
        for key, value in node.items():
            key_text = str(key).lower()
            if "csv" not in key_text and "tsv" not in key_text:
                continue
            values = value if isinstance(value, list) else [value]
            for item in values:
                candidate = _coerce_path(item, base_dir=base_dir, dataset_root=dataset_root)
                if candidate is not None:
                    candidates.append((candidate, key_text))
    return candidates


def _candidate_tables_from_artifacts(artifacts: list[Path]) -> list[tuple[Path, str]]:
    candidates: list[tuple[Path, str]] = []
    for path in artifacts:
        if path.suffix.lower() not in _TABLE_SUFFIXES:
            continue
        name = path.name.lower()
        if any(token in name for token in (*_EFFECT_HINTS, *_GROUP_HINTS, *_SAMPLE_HINTS, *_BIGBED_HINTS)):
            candidates.append((path, name))
    return candidates


def _dedupe_signals(signals: list[dict[str, Any]], *, max_signals: int) -> list[dict[str, Any]]:
    severity_rank = {"warning": 0, "follow_up": 1, "info": 2}
    ordered = sorted(
        signals,
        key=lambda item: (
            severity_rank.get(str(item.get("severity") or "info"), 3),
            str(item.get("kind") or ""),
        ),
    )
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for signal in ordered:
        signal_id = str(signal.get("signal_id") or "").strip()
        if signal_id:
            key = (signal_id, str(signal.get("kind") or ""), str(signal.get("metric") or ""))
        else:
            key = (
                str(signal.get("kind") or ""),
                str(signal.get("source_path") or ""),
                str(signal.get("metric") or ""),
            )
        if key in seen:
            continue
        seen.add(key)
        out.append(signal)
        if len(out) >= max_signals:
            break
    return out


def extract_result_signals(
    *,
    dataset_root: str | Path,
    summary_payloads: list[tuple[str | Path, Any]] | None = None,
    artifacts: list[str | Path] | None = None,
    max_signals: int = 40,
) -> list[dict[str, Any]]:
    """Extract conservative, content-derived signals from generated liquid-biopsy outputs.

    The output is intentionally descriptive rather than diagnostic. These signals are used by
    the planner and reports to decide what should be inspected next.
    """

    root = Path(dataset_root).expanduser().resolve()
    payloads = [(Path(path).expanduser().resolve(), payload) for path, payload in (summary_payloads or [])]
    artifact_paths = [Path(path).expanduser().resolve() for path in (artifacts or [])]

    signals: list[dict[str, Any]] = []
    table_candidates: list[tuple[Path, str]] = []
    for path, payload in payloads:
        signals.extend(_summary_outlier_signals(path, payload))
        label_signal = _summary_label_signal(path, payload)
        if label_signal is not None:
            signals.append(label_signal)
        table_candidates.extend(_candidate_tables_from_payload(path, payload, dataset_root=root))
    table_candidates.extend(_candidate_tables_from_artifacts(artifact_paths))

    seen_tables: set[tuple[str, str]] = set()
    for path, hint in table_candidates:
        key = (str(path), hint)
        if key in seen_tables:
            continue
        seen_tables.add(key)
        parsed = _read_table(path)
        if parsed is None:
            continue
        header, rows = parsed
        hint_text = f"{hint} {path.name}".lower()
        bigbed_signal = _bigbed_table_signal(path, header, rows, hint=hint)
        if bigbed_signal is not None:
            signals.append(bigbed_signal)
        if any(token in hint_text for token in _EFFECT_HINTS):
            signal = _effect_signal(path, header, rows, hint=hint)
            if signal is not None:
                signals.append(signal)
        if any(token in hint_text for token in _GROUP_HINTS):
            signal = _grouped_signal(path, header, rows, hint=hint)
            if signal is not None:
                signals.append(signal)
        if any(token in hint_text for token in _SAMPLE_HINTS):
            signal = _outlier_signal(path, header, rows, hint=hint)
            if signal is not None:
                signals.append(signal)

    return _dedupe_signals(signals, max_signals=max_signals)

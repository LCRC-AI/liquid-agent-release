from __future__ import annotations

"""
Unified blood-signal encoding core.

Correctness-first routing policy:
- cfChIP / cfMeDIP / MeDIP
  - BED/peak/BAM/CRAM -> DNA foundation encoders
  - bedGraph/WIG/bigWig -> coverage_profile
- LPWGS / ULPWGS
  - BED/BAM/CRAM/CNV parquet -> lpwgs_cnv_profile by default
  - bedGraph/WIG/bigWig -> coverage_profile
  - DNA foundation encoders are allowed only as an exploratory branch on
    fragment-like interval inputs
- ctDNA variant tables
  - VCF/MAF -> vcf_signature by default
  - annotated VCF/MAF with CADD / SpliceAI / DeepSEA style scores ->
    variant_effect_profile

This module is the reusable service layer. User-facing scripts such as
`encode_epigenomic_signal_features.py`, `encode_lpwgs_features.py`, and
`encode_variant_features.py` should stay thin wrappers around this routing
logic instead of reimplementing it.
"""

import gzip
import json
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable, Iterable

import numpy as np
import pandas as pd
import torch

from liquidbiopsy_agent.preprocessing.signal_inputs import (
    _load_coverage_rows, _open_text_track, _chrom_sort_key,
    _collect_input_files, _materialize_alignment_fragments_to_bed_dir, _sample_id_from_path,
)
from liquidbiopsy_agent.pipeline.nodes.cnv import bin_counts
from liquidbiopsy_agent.utils.storage import get_data_root, resolve_data_path

from .bed_embedding import _strip_bed_suffix, encode_bed_folder_to_embeddings
from .blood_feature_enhancer import (
    load_pathology_enhanced_blood_encoder,
    resolve_pathology_enhanced_blood_encoder_dir,
    transform_blood_feature_vector,
)
from liquidbiopsy_agent.encoding_catalog import (
    BloodSignalEncoderSpec, list_supported_blood_signal_specs,
    _INTERVAL_SIGNALS,
    _LPWGS_SIGNALS,
    _VARIANT_SIGNALS,
    _FOUNDATION_SEQUENCE_SIGNALS,
    _INTERVAL_TEXT_INPUT_FORMATS,
    _ALIGNMENT_INPUT_FORMATS,
    _COVERAGE_INPUT_FORMATS,
    _LPWGS_PROFILE_INPUT_FORMATS,
    _VARIANT_INPUT_FORMATS,
    _SUPPORTED_SIGNALS,
    _FOUNDATION_ENCODERS,
    _FOUNDATION_ENCODER_OPTIONS,
    _COVERAGE_ENCODERS,
    _VARIANT_ENCODER_ALIASES,
    _VARIANT_EFFECT_ENCODER_ALIASES
)
from .feature_store import (
    ensure_feature_store_dir,
    feature_payload_path,
    load_feature_payload_if_valid,
    load_feature_store_payloads,
    remove_legacy_pack_file,
    write_feature_payload,
    write_feature_store_index,
)

ProgressCallback = Callable[[dict[str, Any]], None]


def _emit_progress(progress_callback: ProgressCallback | None, event: str, **payload: Any) -> None:
    if progress_callback is None:
        return
    try:
        progress_callback({"event": event, **payload})
    except Exception:
        return


def _coerce_vector_feature(value: Any) -> np.ndarray:
    if isinstance(value, torch.Tensor):
        arr = value.detach().cpu().numpy()
    else:
        arr = np.asarray(value)
    arr = np.asarray(arr, dtype=np.float32)
    if arr.ndim != 1 or int(arr.shape[0]) == 0:
        raise ValueError(f"Expected 1D blood feature vector, got shape={arr.shape}")
    return arr


def _is_resumable_blood_payload(
    payload: Any,
    *,
    expected_signal: str,
    expected_encoder: str,
    expected_feature_enhancer_name: str | None = None,
) -> bool:
    if not isinstance(payload, dict):
        return False
    if str(payload.get("sample_id", "")).strip() == "":
        return False
    if str(payload.get("signal", "")).strip().lower() != str(expected_signal).strip().lower():
        return False
    if str(payload.get("encoder", "")).strip().lower() != str(expected_encoder).strip().lower():
        return False
    actual_enhancer = str(
        payload.get("feature_enhancer_name", payload.get("enhancer_name", ""))
    ).strip()
    expected_enhancer = str(expected_feature_enhancer_name or "").strip()
    if actual_enhancer != expected_enhancer:
        return False
    try:
        _coerce_vector_feature(payload.get("feature"))
    except Exception:
        return False
    return True


def _resolve_input_path(path_value: str | Path, *, path_kind: str) -> Path:
    resolved = resolve_data_path(path_value, path_kind=path_kind, must_exist=True)
    if not resolved.exists():
        raise FileNotFoundError(f"{path_kind} does not exist: {resolved}")
    return resolved


def _dataset_root_for_input(input_path: Path) -> Path:
    data_root = get_data_root()
    resolved = input_path.resolve()
    try:
        rel = resolved.relative_to(data_root)
    except ValueError:
        return data_root
    if not rel.parts:
        return data_root
    return (data_root / rel.parts[0]).resolve()


def _encode_coverage_rows(
    rows: list[tuple[str, int, int, float]],
    *,
    target_bins: int,
) -> np.ndarray:
    if not rows:
        return np.zeros((8 + target_bins,), dtype=np.float32)
    ordered = sorted(rows, key=lambda x: (_chrom_sort_key(x[0]), int(x[1]), int(x[2])))
    spans = np.asarray([max(1, int(end - start)) for _, start, end, _ in ordered], dtype=np.float64)
    values = np.asarray([float(v) for _, _, _, v in ordered], dtype=np.float64)
    total_span = float(spans.sum())
    weighted_mean = float(np.average(values, weights=spans))
    weighted_var = float(np.average((values - weighted_mean) ** 2, weights=spans))
    weighted_std = float(np.sqrt(max(0.0, weighted_var)))
    abs_mean = float(np.average(np.abs(values), weights=spans))
    q10 = float(np.quantile(values, 0.10))
    q90 = float(np.quantile(values, 0.90))
    nonzero_frac = float(spans[values != 0].sum() / total_span) if total_span > 0 else 0.0
    positive_frac = float(spans[values > 0].sum() / total_span) if total_span > 0 else 0.0
    high_frac = float(spans[values > (weighted_mean + weighted_std)].sum() / total_span) if total_span > 0 else 0.0
    cum_mid = (np.cumsum(spans) - (spans / 2.0)) / max(total_span, 1.0)
    contour = np.interp(
        np.linspace(0.0, 1.0, num=target_bins, dtype=np.float64),
        cum_mid,
        values,
    ).astype(np.float32, copy=False)
    base = np.asarray(
        [weighted_mean, weighted_std, abs_mean, q10, q90, nonzero_frac, positive_frac, high_frac],
        dtype=np.float32,
    )
    return np.concatenate([base, contour], axis=0).astype(np.float32, copy=False)


def encode_cfdna_bed_feature_dataset(
    *,
    input_dir: str | Path,
    fasta_path: str | Path,
    output_dir: str | Path | None = None,
    model_key: str = "ntv2",
    model_name: str | None = None,
    model_root: str | Path | None = None,
    window_size: int | None = None,
    max_intervals_per_file: int | None = None,
    batch_size: int | None = None,
    seed: int = 42,
    local_files_only: bool = True,
    trust_remote_code: bool = True,
    device: str = "auto",
    verbose: bool = True,
    preview_samples: int = 3,
    preview_dims: int = 8,
    peak_mode: str = "mask_from_raw",
    allowed_sample_ids: set[str] | None = None,
    pt_only: bool = False,
    feature_enhancer_dir: str | Path | None = None,
    progress_callback: ProgressCallback | None = None,
) -> dict[str, Any]:
    """
    Unified entry for the historical cfDNA BED encoder.

    This keeps the original BED-specific extraction logic and cfDNA storage
    convention intact, but lets higher-level blood-signal interfaces call one
    shared module instead of importing `bed_embedding` directly.
    """
    return encode_bed_folder_to_embeddings(
        input_dir=input_dir,
        fasta_path=fasta_path,
        output_dir=output_dir,
        model_key=model_key,
        model_name=model_name,
        model_root=model_root,
        window_size=window_size,
        max_intervals_per_file=max_intervals_per_file,
        batch_size=batch_size,
        seed=seed,
        local_files_only=local_files_only,
        trust_remote_code=trust_remote_code,
        device=device,
        verbose=verbose,
        preview_samples=preview_samples,
        preview_dims=preview_dims,
        peak_mode=peak_mode,
        allowed_sample_ids=allowed_sample_ids,
        pt_only=pt_only,
        feature_enhancer_dir=feature_enhancer_dir,
        progress_callback=progress_callback,
    )


class BaseBloodSignalEncoder(ABC):
    """Base class for blood-signal encoders."""

    @property
    @abstractmethod
    def encoder_key(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def supported_signals(self) -> tuple[str, ...]:
        raise NotImplementedError

    @property
    @abstractmethod
    def supported_input_formats(self) -> tuple[str, ...]:
        raise NotImplementedError

    @abstractmethod
    def encode(self, **kwargs) -> dict[str, Any]:
        raise NotImplementedError


class IntervalFoundationEncoder(BaseBloodSignalEncoder):
    """
    ONLY for interval-region signals represented as BED-like genomic regions.

    Applicable:
      - cfChIP-seq region/peak BED(.gz)
      - cfMeDIP-seq / MeDIP-seq region/peak BED(.gz)
      - BAM/CRAM alignments that can be converted into fragment intervals
      - LPWGS/ULPWGS BED(.gz) fragment intervals (sequence-window embedding view; exploratory use)

    Not applicable:
      - VCF variant lists

    Notes:
      - For LPWGS, this captures sequence context around fragments and is exploratory.
      - For LPWGS production copy-number semantics, use `lpwgs_cnv_profile`.
    """

    @property
    def encoder_key(self) -> str:
        return "dna_foundation"

    @property
    def supported_signals(self) -> tuple[str, ...]:
        return tuple(sorted(_FOUNDATION_SEQUENCE_SIGNALS))

    @property
    def supported_input_formats(self) -> tuple[str, ...]:
        return tuple(sorted(_INTERVAL_TEXT_INPUT_FORMATS | _ALIGNMENT_INPUT_FORMATS))

    def encode(
        self,
        *,
        signal: str,
        input_dir: str | Path,
        input_format: str = "bed.gz",
        fasta_path: str | Path,
        output_dir: str | Path | None = None,
        model_key: str = "ntv2",
        model_name: str | None = None,
        model_root: str | Path | None = "models",
        peak_mode: str = "mask_from_raw",
        window_size: int | None = None,
        max_intervals_per_file: int | None = None,
        batch_size: int | None = None,
        seed: int = 42,
        local_files_only: bool = True,
        trust_remote_code: bool = True,
        device: str = "auto",
        verbose: bool = True,
        feature_enhancer_dir: str | Path | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        signal_norm = _normalize_signal(signal)
        if signal_norm not in _FOUNDATION_SEQUENCE_SIGNALS:
            raise ValueError(
                f"Signal '{signal}' is not supported by interval encoder. "
                f"Supported: {sorted(_FOUNDATION_SEQUENCE_SIGNALS)}"
            )
        input_path = _resolve_input_path(input_dir, path_kind="interval input path")
        in_fmt = str(input_format).strip().lower()
        if in_fmt in _ALIGNMENT_INPUT_FORMATS:
            derived_dir = _default_output_dir(
                input_path=input_path,
                signal=signal_norm,
                encoder="_derived_fragments_from_alignment",
                mode=in_fmt,
            )
            interval_input_dir = _materialize_alignment_fragments_to_bed_dir(
                input_path=input_path,
                input_format=in_fmt,
                output_dir=derived_dir,
                fasta_path=fasta_path,
                verbose=verbose,
                progress_callback=progress_callback,
            )
        else:
            interval_input_dir = input_path
        if not interval_input_dir.is_dir():
            raise NotADirectoryError(
                f"Interval foundation encoding currently expects a directory of files, got: {interval_input_dir}"
            )

        out_dir = (
            _default_output_dir(
                input_path=input_path,
                signal=signal_norm,
                encoder=f"dnafm-{model_key}",
                mode=peak_mode,
                feature_enhancer_name=Path(feature_enhancer_dir).name if feature_enhancer_dir else None,
            )
            if output_dir is None
            else resolve_data_path(output_dir, path_kind="blood signal output dir", must_exist=False)
        )
        out_dir.mkdir(parents=True, exist_ok=True)

        summary = encode_cfdna_bed_feature_dataset(
            input_dir=interval_input_dir,
            fasta_path=resolve_data_path(fasta_path, path_kind="reference fasta", must_exist=True),
            output_dir=out_dir,
            model_key=model_key,
            model_name=model_name,
            model_root=model_root,
            window_size=window_size,
            max_intervals_per_file=max_intervals_per_file,
            batch_size=batch_size,
            seed=seed,
            local_files_only=local_files_only,
            trust_remote_code=trust_remote_code,
            device=device,
            verbose=verbose,
            peak_mode=peak_mode,
            feature_enhancer_dir=feature_enhancer_dir,
            progress_callback=progress_callback,
        )

        safe_signal = _safe_token(signal_norm)
        safe_encoder = _safe_token(model_key)
        safe_mode = _safe_token(peak_mode)
        enhancer_name = str(summary.get("feature_enhancer_name", "") or "").strip()
        safe_enhancer = _safe_token(enhancer_name) if enhancer_name else ""
        if safe_enhancer:
            out_pack = (
                out_dir
                / f"blood_features__signal-{safe_signal}__encoder-{safe_encoder}__enhancer-{safe_enhancer}__mode-{safe_mode}.pt"
            )
        else:
            out_pack = out_dir / f"blood_features__signal-{safe_signal}__encoder-{safe_encoder}__mode-{safe_mode}.pt"
        out_store_dir = ensure_feature_store_dir(out_pack)
        remove_legacy_pack_file(out_pack)
        feature_index: dict[str, str] = {}
        source_dir = summary.get("cfdna_features_dir")
        if source_dir:
            source_payloads = load_feature_store_payloads(source_dir)
            for sample_id, payload in source_payloads.items():
                existing_payload = load_feature_payload_if_valid(
                    out_store_dir,
                    feature_id=str(sample_id),
                    validator=lambda x: _is_resumable_blood_payload(
                        x,
                        expected_signal=signal_norm,
                        expected_encoder=model_key,
                        expected_feature_enhancer_name=enhancer_name,
                    ),
                )
                if existing_payload is not None:
                    feature_index[str(sample_id)] = feature_payload_path(
                        out_store_dir,
                        feature_id=str(sample_id),
                    ).name
                    if verbose:
                        print(f"[RESUME] Skip existing blood sample_id={sample_id}")
                    continue
                if isinstance(payload, dict):
                    sample_payload = dict(payload)
                else:
                    sample_payload = {"sample_id": str(sample_id), "feature": payload}
                sample_payload["signal"] = signal_norm
                sample_payload["encoder"] = model_key
                sample_payload["base_encoder_key"] = model_key
                sample_payload["feature_store_kind"] = "blood_signal_enhanced" if enhancer_name else "blood_signal"
                feature_index[str(sample_id)] = write_feature_payload(
                    out_store_dir,
                    feature_id=str(sample_id),
                    payload=sample_payload,
                )
            write_feature_store_index(out_store_dir, index=feature_index)

        summary["blood_feature_pack_dir"] = str(out_store_dir) if feature_index else None
        summary["signal"] = signal_norm
        summary["encoder"] = model_key
        summary["feature_enhancer_name"] = enhancer_name or None
        summary["feature_enhancer_dir"] = str(feature_enhancer_dir) if feature_enhancer_dir is not None else None
        return summary


class LpWgsCnvProfileEncoder(BaseBloodSignalEncoder):
    """
    ONLY for LPWGS/ULPWGS copy-number profile encoding.

    Applicable:
      - LPWGS BED(.gz) fragment coordinates (will be binned)
      - LPWGS BAM/CRAM alignments (converted to fragment intervals then binned)
      - Precomputed CNV bin tables: *_bin_counts.parquet

    Not applicable:
      - Peak-centric enrichment signals (cfChIP/cfMeDIP/MeDIP)
      - VCF variant records

    Notes:
      - This is a deterministic profile encoder (not a pretrained foundation model),
        because a generally adopted pretrained LPWGS foundation encoder is not yet
        standard in production workflows.
    """

    @property
    def encoder_key(self) -> str:
        return "lpwgs_cnv_profile"

    @property
    def supported_signals(self) -> tuple[str, ...]:
        return tuple(sorted(_LPWGS_SIGNALS))

    @property
    def supported_input_formats(self) -> tuple[str, ...]:
        return tuple(sorted(_LPWGS_PROFILE_INPUT_FORMATS))

    def encode(
        self,
        *,
        signal: str,
        input_dir: str | Path,
        output_dir: str | Path | None = None,
        input_format: str = "bed.gz",
        fasta_path: str | Path | None = None,
        bin_size: int = 1_000_000,
        target_bins: int = 256,
        device: str = "auto",
        verbose: bool = True,
        feature_enhancer_dir: str | Path | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        signal_norm = _normalize_signal(signal)
        if signal_norm not in _LPWGS_SIGNALS:
            raise ValueError(
                f"Signal '{signal}' is not supported by LPWGS encoder. "
                f"Supported: {sorted(_LPWGS_SIGNALS)}"
            )
        if target_bins <= 8:
            raise ValueError("target_bins must be > 8")
        if bin_size <= 0:
            raise ValueError("bin_size must be > 0")

        src_path = _resolve_input_path(input_dir, path_kind="LPWGS input path")
        in_fmt = str(input_format).strip().lower()
        if in_fmt in _ALIGNMENT_INPUT_FORMATS:
            derived_dir = _default_output_dir(
                input_path=src_path,
                signal=signal_norm,
                encoder="_derived_fragments_from_alignment",
                mode=in_fmt,
            )
            src_dir = _materialize_alignment_fragments_to_bed_dir(
                input_path=src_path,
                input_format=in_fmt,
                output_dir=derived_dir,
                fasta_path=fasta_path,
                verbose=verbose,
                progress_callback=progress_callback,
            )
            in_fmt = "bed.gz"
        else:
            src_dir = src_path
        out_dir = (
            _default_output_dir(
                input_path=src_path,
                signal=signal_norm,
                encoder=self.encoder_key,
                mode=f"bin{int(bin_size)}_tb{int(target_bins)}",
                feature_enhancer_name=Path(feature_enhancer_dir).name if feature_enhancer_dir else None,
            )
            if output_dir is None
            else resolve_data_path(output_dir, path_kind="LPWGS output dir", must_exist=False)
        )
        out_dir.mkdir(parents=True, exist_ok=True)

        enhancer_model = None
        enhancer_metadata: dict[str, Any] | None = None
        enhancer_name = ""
        enhancer_resolved_dir = ""
        if feature_enhancer_dir is not None:
            enhancer_model, enhancer_metadata, _ = load_pathology_enhanced_blood_encoder(
                feature_enhancer_dir,
                device=device,
            )
            enhancer_name = str(enhancer_metadata.get("enhancer_name", "")).strip()
            enhancer_resolved_dir = str(
                resolve_pathology_enhanced_blood_encoder_dir(feature_enhancer_dir, must_exist=True)
            )

        if in_fmt == "cnv_parquet":
            files = _collect_input_files(src_dir, suffixes=("_bin_counts.parquet", ".parquet"))
        else:
            files = _collect_input_files(
                src_dir,
                suffixes=(".bed", ".bed.gz", ".narrowpeak", ".narrowpeak.gz", ".broadpeak", ".broadpeak.gz", ".gappedpeak", ".gappedpeak.gz"),
            )

        if not files:
            raise ValueError(f"No valid input files found in: {src_dir}")
        _emit_progress(
            progress_callback,
            "stage",
            stage="preparing_encoder",
            message="Preparing LPWGS profile encoding.",
            signal=signal_norm,
            encoder=self.encoder_key,
            input_dir=str(src_path),
            output_dir=str(out_dir),
            files_total=len(files),
            input_format=in_fmt,
        )

        safe_signal = _safe_token(signal_norm)
        safe_mode = _safe_token(f"bin{int(bin_size)}_tb{int(target_bins)}")
        safe_enhancer = _safe_token(enhancer_name) if enhancer_name else ""
        if safe_enhancer:
            pack_pt = (
                out_dir
                / f"blood_features__signal-{safe_signal}__encoder-{self.encoder_key}__enhancer-{safe_enhancer}__mode-{safe_mode}.pt"
            )
        else:
            pack_pt = out_dir / f"blood_features__signal-{safe_signal}__encoder-{self.encoder_key}__mode-{safe_mode}.pt"
        pack_dir = ensure_feature_store_dir(pack_pt)
        remove_legacy_pack_file(pack_pt)
        rows: list[dict[str, Any]] = []
        feature_store_index: dict[str, str] = {}
        status_counts = {"ok": 0, "skipped_existing": 0}
        _emit_progress(
            progress_callback,
            "stage",
            stage="encoding_files",
            message="Encoding LPWGS samples.",
            files_total=len(files),
            output_dir=str(out_dir),
            encoder=self.encoder_key,
        )
        for idx, path in enumerate(files, start=1):
            sid = _sample_id_from_path(path)
            existing_payload = load_feature_payload_if_valid(
                pack_dir,
                feature_id=sid,
                validator=lambda x: _is_resumable_blood_payload(
                    x,
                    expected_signal=signal_norm,
                    expected_encoder=self.encoder_key,
                    expected_feature_enhancer_name=enhancer_name,
                ),
            )
            if existing_payload is not None:
                rows.append(
                    {
                        "sample_id": sid,
                        "source_file": str(existing_payload.get("source_file", path.name)),
                        "input_format": str(existing_payload.get("input_format", in_fmt)),
                        "bin_size": int(existing_payload.get("bin_size", bin_size)),
                        "target_bins": int(existing_payload.get("target_bins", target_bins)),
                        "feature_dim": int(_coerce_vector_feature(existing_payload.get("feature")).shape[0]),
                        "n_cnv_rows": int(existing_payload.get("n_cnv_rows", 0)),
                    }
                )
                feature_store_index[sid] = feature_payload_path(pack_dir, feature_id=sid).name
                if verbose:
                    print(f"[RESUME] Skip existing LPWGS sample_id={sid}")
                status_counts["skipped_existing"] += 1
                _emit_progress(
                    progress_callback,
                    "item",
                    stage="encoding_files",
                    current=idx,
                    total=len(files),
                    sample_id=sid,
                    source_file=path.name,
                    status="skipped_existing",
                    feature_dim=int(rows[-1]["feature_dim"]),
                )
                continue
            try:
                if in_fmt == "cnv_parquet":
                    df = pd.read_parquet(path)
                else:
                    df = bin_counts(path, bin_size=bin_size)
                base_vec = _encode_cnv_dataframe(df, target_bins=target_bins)
                vec = (
                    transform_blood_feature_vector(
                        base_vec,
                        enhancer_model=enhancer_model,
                        enhancer_metadata=enhancer_metadata or {},
                        device=device,
                        base_encoder_key=self.encoder_key,
                        feature_store_kind="blood_signal",
                        signal=signal_norm,
                        context=f"sample_id={sid}",
                    )
                    if enhancer_model is not None and enhancer_metadata is not None
                    else base_vec
                )
                row = {
                    "sample_id": sid,
                    "source_file": path.name,
                    "input_format": in_fmt,
                    "bin_size": int(bin_size),
                    "target_bins": int(target_bins),
                    "feature_dim": int(vec.shape[0]),
                    "base_feature_dim": int(base_vec.shape[0]),
                    "n_cnv_rows": int(df.shape[0]),
                }
                rows.append(row)
                feature_store_index[sid] = write_feature_payload(
                    pack_dir,
                    feature_id=sid,
                    payload={
                        **row,
                        "feature": torch.from_numpy(vec.copy()),
                        "signal": signal_norm,
                        "encoder": self.encoder_key,
                        "base_encoder_key": self.encoder_key,
                        "effective_encoder_key": (
                            f"{self.encoder_key}+{enhancer_name}" if enhancer_name else self.encoder_key
                        ),
                        "feature_enhancer_name": enhancer_name,
                        "feature_enhancer_dir": enhancer_resolved_dir,
                        "feature_store_kind": "blood_signal_enhanced" if enhancer_name else "blood_signal",
                    },
                )
                if verbose:
                    print(f"[LPWGS] {sid}: feature_dim={vec.shape[0]} n_cnv_rows={df.shape[0]}")
                status_counts["ok"] += 1
                _emit_progress(
                    progress_callback,
                    "item",
                    stage="encoding_files",
                    current=idx,
                    total=len(files),
                    sample_id=sid,
                    source_file=path.name,
                    status="ok",
                    feature_dim=int(vec.shape[0]),
                    n_rows=int(df.shape[0]),
                )
            except Exception as exc:
                _emit_progress(
                    progress_callback,
                    "item",
                    stage="encoding_files",
                    current=idx,
                    total=len(files),
                    sample_id=sid,
                    source_file=path.name,
                    status="error",
                    error_msg=f"{type(exc).__name__}: {exc}",
                )
                raise

        meta_csv = out_dir / "metadata.csv"
        sample_index_json = out_dir / "sample_id_to_row.json"
        _emit_progress(
            progress_callback,
            "stage",
            stage="saving_outputs",
            message="Writing LPWGS metadata and feature-store index.",
            output_dir=str(out_dir),
        )
        write_feature_store_index(pack_dir, index=feature_store_index)
        meta_df = pd.DataFrame(rows).sort_values("sample_id").reset_index(drop=True)
        meta_df.to_csv(meta_csv, index=False)
        sample_index = {str(sid): int(i) for i, sid in enumerate(meta_df["sample_id"].tolist())}
        sample_index_json.write_text(json.dumps(sample_index, ensure_ascii=False, indent=2), encoding="utf-8")

        summary = {
            "signal": signal_norm,
            "encoder": self.encoder_key,
            "input_dir": str(src_path),
            "output_dir": str(out_dir),
            "files_processed": len(files),
            "feature_dim": int(rows[0]["feature_dim"]),
            "status_counts": status_counts,
            "blood_feature_pack_dir": str(pack_dir),
            "metadata_csv": str(meta_csv),
            "sample_id_to_row_json": str(sample_index_json),
            "feature_enhancer_name": enhancer_name or None,
            "feature_enhancer_dir": enhancer_resolved_dir or None,
        }
        _emit_progress(
            progress_callback,
            "done",
            stage="done",
            message="LPWGS profile encoding finished.",
            summary=summary,
            status_counts=status_counts,
        )
        return summary


class CoverageTrackProfileEncoder(BaseBloodSignalEncoder):
    """
    ONLY for continuous genomic signal tracks.

    Applicable:
      - cfChIP/cfMeDIP/MeDIP enrichment tracks in bedGraph/WIG/bigWig
      - LPWGS coverage tracks in bedGraph/WIG/bigWig

    Not applicable:
      - raw fragment BED/BAM/CRAM
      - VCF/MAF variant lists

    Notes:
      - This is a deterministic signal-profile encoder.
      - It preserves the semantics of continuous coverage/enrichment signals
        instead of forcing them through sequence foundation encoders.
    """

    @property
    def encoder_key(self) -> str:
        return "coverage_profile"

    @property
    def supported_signals(self) -> tuple[str, ...]:
        return tuple(sorted(_INTERVAL_SIGNALS | _LPWGS_SIGNALS))

    @property
    def supported_input_formats(self) -> tuple[str, ...]:
        return tuple(sorted(_COVERAGE_INPUT_FORMATS))

    def encode(
        self,
        *,
        signal: str,
        input_dir: str | Path,
        output_dir: str | Path | None = None,
        input_format: str,
        target_bins: int = 256,
        device: str = "auto",
        verbose: bool = True,
        feature_enhancer_dir: str | Path | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        signal_norm = _normalize_signal(signal)
        if signal_norm not in self.supported_signals:
            raise ValueError(
                f"Signal '{signal}' is not supported by coverage_profile. "
                f"Supported: {sorted(self.supported_signals)}"
            )
        if target_bins <= 8:
            raise ValueError("target_bins must be > 8")

        src_path = _resolve_input_path(input_dir, path_kind="coverage signal input path")
        out_dir = (
            _default_output_dir(
                input_path=src_path,
                signal=signal_norm,
                encoder=self.encoder_key,
                mode=f"tb{int(target_bins)}",
                feature_enhancer_name=Path(feature_enhancer_dir).name if feature_enhancer_dir else None,
            )
            if output_dir is None
            else resolve_data_path(output_dir, path_kind="coverage output dir", must_exist=False)
        )
        out_dir.mkdir(parents=True, exist_ok=True)

        in_fmt = str(input_format).strip().lower()
        suffix_map = {
            "bedgraph": (".bedgraph",),
            "bedgraph.gz": (".bedgraph.gz",),
            "wig": (".wig",),
            "wig.gz": (".wig.gz",),
            "bigwig": (".bigwig", ".bw"),
            "bw": (".bw", ".bigwig"),
        }
        files = _collect_input_files(src_path, suffixes=suffix_map[in_fmt])
        if not files:
            raise ValueError(f"No valid '{in_fmt}' files found in: {src_path}")
        _emit_progress(
            progress_callback,
            "stage",
            stage="preparing_encoder",
            message="Preparing coverage-track encoding.",
            signal=signal_norm,
            encoder=self.encoder_key,
            input_dir=str(src_path),
            output_dir=str(out_dir),
            files_total=len(files),
            input_format=in_fmt,
        )

        enhancer_model = None
        enhancer_metadata: dict[str, Any] | None = None
        enhancer_name = ""
        enhancer_resolved_dir = ""
        if feature_enhancer_dir is not None:
            enhancer_model, enhancer_metadata, _ = load_pathology_enhanced_blood_encoder(
                feature_enhancer_dir,
                device=device,
            )
            enhancer_name = str(enhancer_metadata.get("enhancer_name", "")).strip()
            enhancer_resolved_dir = str(
                resolve_pathology_enhanced_blood_encoder_dir(feature_enhancer_dir, must_exist=True)
            )

        safe_signal = _safe_token(signal_norm)
        safe_mode = _safe_token(f"tb{int(target_bins)}")
        safe_enhancer = _safe_token(enhancer_name) if enhancer_name else ""
        if safe_enhancer:
            pack_pt = (
                out_dir
                / f"blood_features__signal-{safe_signal}__encoder-{self.encoder_key}__enhancer-{safe_enhancer}__mode-{safe_mode}.pt"
            )
        else:
            pack_pt = out_dir / f"blood_features__signal-{safe_signal}__encoder-{self.encoder_key}__mode-{safe_mode}.pt"
        pack_dir = ensure_feature_store_dir(pack_pt)
        remove_legacy_pack_file(pack_pt)

        rows: list[dict[str, Any]] = []
        feature_store_index: dict[str, str] = {}
        status_counts = {"ok": 0, "skipped_existing": 0}
        _emit_progress(
            progress_callback,
            "stage",
            stage="encoding_files",
            message="Encoding coverage-track samples.",
            files_total=len(files),
            output_dir=str(out_dir),
            encoder=self.encoder_key,
        )
        for idx, path in enumerate(files, start=1):
            sid = _sample_id_from_path(path)
            existing_payload = load_feature_payload_if_valid(
                pack_dir,
                feature_id=sid,
                validator=lambda x: _is_resumable_blood_payload(
                    x,
                    expected_signal=signal_norm,
                    expected_encoder=self.encoder_key,
                    expected_feature_enhancer_name=enhancer_name,
                ),
            )
            if existing_payload is not None:
                rows.append(
                    {
                        "sample_id": sid,
                        "source_file": str(existing_payload.get("source_file", path.name)),
                        "input_format": str(existing_payload.get("input_format", in_fmt)),
                        "feature_dim": int(_coerce_vector_feature(existing_payload.get("feature")).shape[0]),
                        "n_track_rows": int(existing_payload.get("n_track_rows", 0)),
                    }
                )
                feature_store_index[sid] = feature_payload_path(pack_dir, feature_id=sid).name
                if verbose:
                    print(f"[RESUME] Skip existing coverage sample_id={sid}")
                status_counts["skipped_existing"] += 1
                _emit_progress(
                    progress_callback,
                    "item",
                    stage="encoding_files",
                    current=idx,
                    total=len(files),
                    sample_id=sid,
                    source_file=path.name,
                    status="skipped_existing",
                    feature_dim=int(rows[-1]["feature_dim"]),
                )
                continue
            try:
                track_rows = _load_coverage_rows(path, input_format=in_fmt)
                base_vec = _encode_coverage_rows(track_rows, target_bins=target_bins)
                vec = (
                    transform_blood_feature_vector(
                        base_vec,
                        enhancer_model=enhancer_model,
                        enhancer_metadata=enhancer_metadata or {},
                        device=device,
                        base_encoder_key=self.encoder_key,
                        feature_store_kind="blood_signal",
                        signal=signal_norm,
                        context=f"sample_id={sid}",
                    )
                    if enhancer_model is not None and enhancer_metadata is not None
                    else base_vec
                )
                row = {
                    "sample_id": sid,
                    "source_file": path.name,
                    "input_format": in_fmt,
                    "feature_dim": int(vec.shape[0]),
                    "base_feature_dim": int(base_vec.shape[0]),
                    "n_track_rows": int(len(track_rows)),
                }
                rows.append(row)
                feature_store_index[sid] = write_feature_payload(
                    pack_dir,
                    feature_id=sid,
                    payload={
                        **row,
                        "feature": torch.from_numpy(vec.copy()),
                        "signal": signal_norm,
                        "encoder": self.encoder_key,
                        "base_encoder_key": self.encoder_key,
                        "effective_encoder_key": (
                            f"{self.encoder_key}+{enhancer_name}" if enhancer_name else self.encoder_key
                        ),
                        "feature_enhancer_name": enhancer_name,
                        "feature_enhancer_dir": enhancer_resolved_dir,
                        "feature_store_kind": "blood_signal_enhanced" if enhancer_name else "blood_signal",
                    },
                )
                if verbose:
                    print(f"[COVERAGE] {sid}: feature_dim={vec.shape[0]} rows={len(track_rows)}")
                status_counts["ok"] += 1
                _emit_progress(
                    progress_callback,
                    "item",
                    stage="encoding_files",
                    current=idx,
                    total=len(files),
                    sample_id=sid,
                    source_file=path.name,
                    status="ok",
                    feature_dim=int(vec.shape[0]),
                    n_rows=int(len(track_rows)),
                )
            except Exception as exc:
                _emit_progress(
                    progress_callback,
                    "item",
                    stage="encoding_files",
                    current=idx,
                    total=len(files),
                    sample_id=sid,
                    source_file=path.name,
                    status="error",
                    error_msg=f"{type(exc).__name__}: {exc}",
                )
                raise

        meta_csv = out_dir / "metadata.csv"
        sample_index_json = out_dir / "sample_id_to_row.json"
        _emit_progress(
            progress_callback,
            "stage",
            stage="saving_outputs",
            message="Writing coverage metadata and feature-store index.",
            output_dir=str(out_dir),
        )
        write_feature_store_index(pack_dir, index=feature_store_index)
        meta_df = pd.DataFrame(rows).sort_values("sample_id").reset_index(drop=True)
        meta_df.to_csv(meta_csv, index=False)
        sample_index = {str(sid): int(i) for i, sid in enumerate(meta_df["sample_id"].tolist())}
        sample_index_json.write_text(json.dumps(sample_index, ensure_ascii=False, indent=2), encoding="utf-8")
        summary = {
            "signal": signal_norm,
            "encoder": self.encoder_key,
            "input_dir": str(src_path),
            "output_dir": str(out_dir),
            "files_processed": len(files),
            "feature_dim": int(rows[0]["feature_dim"]),
            "status_counts": status_counts,
            "blood_feature_pack_dir": str(pack_dir),
            "metadata_csv": str(meta_csv),
            "sample_id_to_row_json": str(sample_index_json),
            "feature_enhancer_name": enhancer_name or None,
            "feature_enhancer_dir": enhancer_resolved_dir or None,
        }
        _emit_progress(
            progress_callback,
            "done",
            stage="done",
            message="Coverage-track encoding finished.",
            summary=summary,
            status_counts=status_counts,
        )
        return summary


class VariantSignatureEncoder(BaseBloodSignalEncoder):
    """
    ONLY for ctDNA variant-call tables (VCF/MAF-like records).

    Applicable:
      - VCF text files (*.vcf, *.vcf.gz)
      - MAF tables (*.maf, *.maf.gz, *.maf.tsv, *.maf.tsv.gz)

    Not applicable:
      - BED peak signals
      - LPWGS copy-number bin signals

    Notes:
      - This is a compact baseline signature encoder from VCF/MAF fields.
      - TODO(superhy): integrate DeepSEA/SpliceAI/CADD-style effect encoders when
        dedicated model assets are prepared in local models/ and benchmark labels exist.
    """

    @property
    def encoder_key(self) -> str:
        return "vcf_signature"

    @property
    def supported_signals(self) -> tuple[str, ...]:
        return tuple(sorted(_VARIANT_SIGNALS))

    @property
    def supported_input_formats(self) -> tuple[str, ...]:
        return tuple(sorted(_VARIANT_INPUT_FORMATS))

    def encode(
        self,
        *,
        signal: str,
        input_dir: str | Path,
        output_dir: str | Path | None = None,
        verbose: bool = True,
        device: str = "auto",
        feature_enhancer_dir: str | Path | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        signal_norm = _normalize_signal(signal)
        if signal_norm not in _VARIANT_SIGNALS:
            raise ValueError(
                f"Signal '{signal}' is not supported by variant encoder. "
                f"Supported: {sorted(_VARIANT_SIGNALS)}"
            )

        src_path = _resolve_input_path(input_dir, path_kind="variant input path")
        in_fmt = str(getattr(self, "_runtime_input_format", "vcf")).strip().lower()
        out_dir = (
            _default_output_dir(
                input_path=src_path,
                signal=signal_norm,
                encoder=self.encoder_key,
                mode="baseline",
                feature_enhancer_name=Path(feature_enhancer_dir).name if feature_enhancer_dir else None,
            )
            if output_dir is None
            else resolve_data_path(output_dir, path_kind="variant output dir", must_exist=False)
        )
        out_dir.mkdir(parents=True, exist_ok=True)

        enhancer_model = None
        enhancer_metadata: dict[str, Any] | None = None
        enhancer_name = ""
        enhancer_resolved_dir = ""
        if feature_enhancer_dir is not None:
            enhancer_model, enhancer_metadata, _ = load_pathology_enhanced_blood_encoder(
                feature_enhancer_dir,
                device=device,
            )
            enhancer_name = str(enhancer_metadata.get("enhancer_name", "")).strip()
            enhancer_resolved_dir = str(
                resolve_pathology_enhanced_blood_encoder_dir(feature_enhancer_dir, must_exist=True)
            )

        suffix_map = {
            "vcf": (".vcf",),
            "vcf.gz": (".vcf.gz",),
            "maf": (".maf",),
            "maf.gz": (".maf.gz",),
            "maf.tsv": (".maf.tsv",),
            "maf.tsv.gz": (".maf.tsv.gz",),
        }
        files = _collect_input_files(src_path, suffixes=suffix_map[in_fmt])
        if not files:
            raise ValueError(f"No valid '{in_fmt}' files found in: {src_path}")
        _emit_progress(
            progress_callback,
            "stage",
            stage="preparing_encoder",
            message="Preparing variant-signature encoding.",
            signal=signal_norm,
            encoder=self.encoder_key,
            input_dir=str(src_path),
            output_dir=str(out_dir),
            files_total=len(files),
            input_format=in_fmt,
        )

        rows: list[dict[str, Any]] = []
        feature_store_index: dict[str, str] = {}
        safe_signal = _safe_token(signal_norm)
        safe_enhancer = _safe_token(enhancer_name) if enhancer_name else ""
        if safe_enhancer:
            pack_pt = (
                out_dir
                / f"blood_features__signal-{safe_signal}__encoder-{self.encoder_key}__enhancer-{safe_enhancer}__mode-baseline.pt"
            )
        else:
            pack_pt = out_dir / f"blood_features__signal-{safe_signal}__encoder-{self.encoder_key}__mode-baseline.pt"
        pack_dir = ensure_feature_store_dir(pack_pt)
        remove_legacy_pack_file(pack_pt)
        if in_fmt in {"maf", "maf.gz", "maf.tsv", "maf.tsv.gz"}:
            maf_map = _encode_maf_directory(files)
            items = [(sample_id, vec, stat, source_files) for sample_id, (vec, stat, source_files) in maf_map.items()]
        else:
            items = []
            for path in files:
                vec, stat = _encode_vcf_file(path)
                items.append((_sample_id_from_path(path), vec, stat, [path.name]))
        if not items:
            raise ValueError(f"No usable variant records found in: {src_path}")

        status_counts = {"ok": 0, "skipped_existing": 0}
        _emit_progress(
            progress_callback,
            "stage",
            stage="encoding_files",
            message="Encoding variant samples.",
            files_total=len(files),
            items_total=len(items),
            output_dir=str(out_dir),
            encoder=self.encoder_key,
        )
        for idx, (sid, base_vec, stat, source_files) in enumerate(items, start=1):
            existing_payload = load_feature_payload_if_valid(
                pack_dir,
                feature_id=sid,
                validator=lambda x: _is_resumable_blood_payload(
                    x,
                    expected_signal=signal_norm,
                    expected_encoder=self.encoder_key,
                    expected_feature_enhancer_name=enhancer_name,
                ),
            )
            if existing_payload is not None:
                stat_keys = (
                    "n_variants",
                    "n_snv",
                    "n_ins",
                    "n_del",
                    "n_other",
                )
                row = {
                    "sample_id": sid,
                    "source_file": str(existing_payload.get("source_file", source_files[0])),
                    "feature_dim": int(_coerce_vector_feature(existing_payload.get("feature")).shape[0]),
                }
                for key in stat_keys:
                    if key in existing_payload:
                        row[key] = existing_payload.get(key)
                rows.append(row)
                feature_store_index[sid] = feature_payload_path(pack_dir, feature_id=sid).name
                if verbose:
                    print(f"[RESUME] Skip existing variant sample_id={sid}")
                status_counts["skipped_existing"] += 1
                _emit_progress(
                    progress_callback,
                    "item",
                    stage="encoding_files",
                    current=idx,
                    total=len(items),
                    sample_id=sid,
                    source_file=source_files[0],
                    status="skipped_existing",
                    feature_dim=int(row["feature_dim"]),
                )
                continue
            try:
                vec = (
                    transform_blood_feature_vector(
                        base_vec,
                        enhancer_model=enhancer_model,
                        enhancer_metadata=enhancer_metadata or {},
                        device=device,
                        base_encoder_key=self.encoder_key,
                        feature_store_kind="blood_signal",
                        signal=signal_norm,
                        context=f"sample_id={sid}",
                    )
                    if enhancer_model is not None and enhancer_metadata is not None
                    else base_vec
                )
                row = {
                    "sample_id": sid,
                    "source_file": source_files[0],
                    "source_files": ",".join(source_files),
                    "feature_dim": int(vec.shape[0]),
                    "base_feature_dim": int(base_vec.shape[0]),
                    **stat,
                }
                rows.append(row)
                feature_store_index[sid] = write_feature_payload(
                    pack_dir,
                    feature_id=sid,
                    payload={
                        **row,
                        "feature": torch.from_numpy(vec.copy()),
                        "signal": signal_norm,
                        "encoder": self.encoder_key,
                        "base_encoder_key": self.encoder_key,
                        "effective_encoder_key": (
                            f"{self.encoder_key}+{enhancer_name}" if enhancer_name else self.encoder_key
                        ),
                        "feature_enhancer_name": enhancer_name,
                        "feature_enhancer_dir": enhancer_resolved_dir,
                        "feature_store_kind": "blood_signal_enhanced" if enhancer_name else "blood_signal",
                    },
                )
                if verbose:
                    print(f"[VARIANT] {sid}: n_var={stat['n_variants']} feature_dim={vec.shape[0]}")
                status_counts["ok"] += 1
                _emit_progress(
                    progress_callback,
                    "item",
                    stage="encoding_files",
                    current=idx,
                    total=len(items),
                    sample_id=sid,
                    source_file=source_files[0],
                    status="ok",
                    feature_dim=int(vec.shape[0]),
                    n_variants=int(stat["n_variants"]),
                )
            except Exception as exc:
                _emit_progress(
                    progress_callback,
                    "item",
                    stage="encoding_files",
                    current=idx,
                    total=len(items),
                    sample_id=sid,
                    source_file=source_files[0],
                    status="error",
                    error_msg=f"{type(exc).__name__}: {exc}",
                )
                raise

        meta_csv = out_dir / "metadata.csv"
        sample_index_json = out_dir / "sample_id_to_row.json"
        _emit_progress(
            progress_callback,
            "stage",
            stage="saving_outputs",
            message="Writing variant metadata and feature-store index.",
            output_dir=str(out_dir),
        )
        write_feature_store_index(pack_dir, index=feature_store_index)
        meta_df = pd.DataFrame(rows).sort_values("sample_id").reset_index(drop=True)
        meta_df.to_csv(meta_csv, index=False)
        sample_index = {str(sid): int(i) for i, sid in enumerate(meta_df["sample_id"].tolist())}
        sample_index_json.write_text(json.dumps(sample_index, ensure_ascii=False, indent=2), encoding="utf-8")

        summary = {
            "signal": signal_norm,
            "encoder": self.encoder_key,
            "input_dir": str(src_path),
            "output_dir": str(out_dir),
            "files_processed": len(files),
            "samples_processed": len(rows),
            "feature_dim": int(rows[0]["feature_dim"]),
            "status_counts": status_counts,
            "blood_feature_pack_dir": str(pack_dir),
            "metadata_csv": str(meta_csv),
            "sample_id_to_row_json": str(sample_index_json),
            "feature_enhancer_name": enhancer_name or None,
            "feature_enhancer_dir": enhancer_resolved_dir or None,
        }
        _emit_progress(
            progress_callback,
            "done",
            stage="done",
            message="Variant-signature encoding finished.",
            summary=summary,
            status_counts=status_counts,
        )
        return summary


def encode_blood_signal_dataset(
    *,
    signal: str,
    input_dir: str | Path,
    input_format: str,
    output_dir: str | Path | None = None,
    encoder: str | None = None,
    fasta_path: str | Path | None = None,
    model_name: str | None = None,
    model_root: str | Path | None = "models",
    peak_mode: str = "mask_from_raw",
    window_size: int | None = None,
    max_intervals_per_file: int | None = None,
    batch_size: int | None = None,
    bin_size: int = 1_000_000,
    target_bins: int = 256,
    seed: int = 42,
    local_files_only: bool = True,
    trust_remote_code: bool = True,
    device: str = "auto",
    verbose: bool = True,
    feature_enhancer_dir: str | Path | None = None,
    progress_callback: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Encode one blood-signal cohort with correctness-first dispatch.

    High-level routing:
    - interval/peak/alignment epigenomic signals -> IntervalFoundationEncoder
      or CoverageTrackProfileEncoder depending on input format
    - LPWGS/ULPWGS -> LpWgsCnvProfileEncoder by default, CoverageTrackProfile
      for continuous tracks, IntervalFoundationEncoder only when explicitly
      requested for exploratory fragment-sequence encoding
    - VCF/MAF variant signals -> VariantSignatureEncoder by default, or
      VariantEffectProfileEncoder for already annotated effect-score tables

    All branches optionally support pathology-enhanced second-stage adapters via
    `feature_enhancer_dir`, with strict metadata compatibility checks.
    """
    signal_norm = _normalize_signal(signal)
    in_fmt = str(input_format).strip().lower()
    spec_map = list_supported_blood_signal_specs()
    if signal_norm not in spec_map:
        raise ValueError(f"Unsupported signal '{signal}'. Supported: {sorted(spec_map.keys())}")
    spec = spec_map[signal_norm]
    if in_fmt not in spec.input_formats:
        raise ValueError(
            f"Input format '{input_format}' is not supported for signal '{signal_norm}'. "
            f"Supported: {list(spec.input_formats)}"
        )

    selected_encoder = (encoder or spec.default_encoder).strip().lower()
    if (
        selected_encoder not in set(spec.encoder_options)
        and selected_encoder not in _VARIANT_ENCODER_ALIASES
        and selected_encoder not in _VARIANT_EFFECT_ENCODER_ALIASES
    ):
        raise ValueError(
            f"Encoder '{selected_encoder}' is not supported for signal '{signal_norm}'. "
            f"Supported: {list(spec.encoder_options)}"
        )
    if signal_norm in _INTERVAL_SIGNALS:
        if in_fmt in _COVERAGE_INPUT_FORMATS:
            if selected_encoder not in _COVERAGE_ENCODERS:
                raise ValueError(
                    f"Input format '{in_fmt}' is a continuous coverage track. "
                    "Use --encoder coverage_profile instead of a sequence foundation encoder."
                )
            coverage_encoder = CoverageTrackProfileEncoder()
            return coverage_encoder.encode(
                signal=signal_norm,
                input_dir=input_dir,
                input_format=in_fmt,
                output_dir=output_dir,
                target_bins=target_bins,
                device=device,
                verbose=verbose,
                feature_enhancer_dir=feature_enhancer_dir,
                progress_callback=progress_callback,
            )
        if fasta_path is None:
            raise ValueError("fasta_path is required for interval/alignment sequence encoding.")
        interval_encoder = IntervalFoundationEncoder()
        return interval_encoder.encode(
            signal=signal_norm,
            input_dir=input_dir,
            input_format=in_fmt,
            fasta_path=fasta_path,
            output_dir=output_dir,
            model_key=selected_encoder,
            model_name=model_name,
            model_root=model_root,
            peak_mode=peak_mode,
            window_size=window_size,
            max_intervals_per_file=max_intervals_per_file,
            batch_size=batch_size,
            seed=seed,
            local_files_only=local_files_only,
            trust_remote_code=trust_remote_code,
            device=device,
            verbose=verbose,
            feature_enhancer_dir=feature_enhancer_dir,
            progress_callback=progress_callback,
        )

    if signal_norm in _LPWGS_SIGNALS:
        # Correctness-first policy:
        # - Default/recommended: lpwgs_cnv_profile (CNV semantics preserved).
        # - Optional exploratory branch: DNA foundation encoders on LPWGS BED intervals.
        if in_fmt in _COVERAGE_INPUT_FORMATS:
            if selected_encoder not in _COVERAGE_ENCODERS:
                raise ValueError(
                    f"Input format '{in_fmt}' is a continuous coverage track. "
                    "Use --encoder coverage_profile instead of lpwgs_cnv_profile or a sequence foundation encoder."
                )
            coverage_encoder = CoverageTrackProfileEncoder()
            return coverage_encoder.encode(
                signal=signal_norm,
                input_dir=input_dir,
                input_format=in_fmt,
                output_dir=output_dir,
                target_bins=target_bins,
                device=device,
                verbose=verbose,
                feature_enhancer_dir=feature_enhancer_dir,
                progress_callback=progress_callback,
            )
        if selected_encoder == "lpwgs_cnv_profile":
            lpwgs_encoder = LpWgsCnvProfileEncoder()
            return lpwgs_encoder.encode(
                signal=signal_norm,
                input_dir=input_dir,
                output_dir=output_dir,
                input_format=in_fmt,
                fasta_path=fasta_path,
                bin_size=bin_size,
                target_bins=target_bins,
                device=device,
                verbose=verbose,
                feature_enhancer_dir=feature_enhancer_dir,
                progress_callback=progress_callback,
            )

        if selected_encoder in _FOUNDATION_ENCODERS:
            if in_fmt not in (_INTERVAL_TEXT_INPUT_FORMATS | _ALIGNMENT_INPUT_FORMATS):
                raise ValueError(
                    f"LPWGS foundation encoding expects BED/BAM/CRAM fragment-like inputs, got '{in_fmt}'. "
                    "Use bed.gz / bam / cram, or switch encoder to lpwgs_cnv_profile / coverage_profile."
                )
            if fasta_path is None:
                raise ValueError("fasta_path is required for LPWGS foundation encoding.")
            if verbose:
                print(
                    "[WARN] LPWGS + foundation encoder is exploratory sequence-context encoding. "
                    "For CNV-focused production use, prefer --encoder lpwgs_cnv_profile."
                )
            interval_encoder = IntervalFoundationEncoder()
            return interval_encoder.encode(
                signal=signal_norm,
                input_dir=input_dir,
                input_format=in_fmt,
                fasta_path=fasta_path,
                output_dir=output_dir,
                model_key=selected_encoder,
                model_name=model_name,
                model_root=model_root,
                peak_mode=peak_mode,
                window_size=window_size,
                max_intervals_per_file=max_intervals_per_file,
                batch_size=batch_size,
                seed=seed,
                local_files_only=local_files_only,
                trust_remote_code=trust_remote_code,
                device=device,
                verbose=verbose,
                feature_enhancer_dir=feature_enhancer_dir,
                progress_callback=progress_callback,
            )

        raise ValueError(
            f"Signal '{signal_norm}' encoder '{selected_encoder}' is unsupported. "
            f"Use one of foundation encoders {sorted(_FOUNDATION_ENCODERS)} or 'lpwgs_cnv_profile'."
        )

    if signal_norm in _VARIANT_SIGNALS:
        if selected_encoder not in _VARIANT_ENCODER_ALIASES:
            if selected_encoder in _VARIANT_EFFECT_ENCODER_ALIASES:
                effect_encoder = VariantEffectProfileEncoder()
                setattr(effect_encoder, "_runtime_input_format", in_fmt)
                return effect_encoder.encode(
                    signal=signal_norm,
                    input_dir=input_dir,
                    output_dir=output_dir,
                    verbose=verbose,
                    device=device,
                    feature_enhancer_dir=feature_enhancer_dir,
                    progress_callback=progress_callback,
                )
            raise ValueError(
                f"Signal '{signal_norm}' currently supports encoders {list(spec.encoder_options)}, "
                f"got '{selected_encoder}'."
            )
        var_encoder = VariantSignatureEncoder()
        setattr(var_encoder, "_runtime_input_format", in_fmt)
        return var_encoder.encode(
            signal=signal_norm,
            input_dir=input_dir,
            output_dir=output_dir,
            verbose=verbose,
            device=device,
            feature_enhancer_dir=feature_enhancer_dir,
            progress_callback=progress_callback,
        )

    raise RuntimeError(f"Unsupported signal: {signal_norm}")


def _default_output_dir(
    *,
    input_path: str | Path,
    signal: str,
    encoder: str,
    mode: str,
    feature_enhancer_name: str | None = None,
) -> Path:
    dataset_root = _dataset_root_for_input(Path(input_path))
    encoder_token = encoder
    if feature_enhancer_name:
        encoder_token = f"{encoder}__enhanced-{_safe_token(feature_enhancer_name)}"
    return (dataset_root / "features" / signal / encoder_token / mode).resolve()


def _normalize_signal(signal: str) -> str:
    key = str(signal).strip().lower()
    if key not in _SUPPORTED_SIGNALS:
        raise ValueError(f"Unsupported blood signal '{signal}'. Supported: {_SUPPORTED_SIGNALS}")
    return key


def _safe_token(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", s)


def _stable_downsample_vector(values: np.ndarray, target_bins: int) -> np.ndarray:
    if values.size == 0:
        return np.zeros((target_bins,), dtype=np.float32)
    if values.size == target_bins:
        return values.astype(np.float32, copy=False)
    src_x = np.linspace(0.0, 1.0, num=values.size, dtype=np.float32)
    dst_x = np.linspace(0.0, 1.0, num=target_bins, dtype=np.float32)
    out = np.interp(dst_x, src_x, values.astype(np.float32, copy=False))
    return out.astype(np.float32, copy=False)


def _encode_cnv_dataframe(df: pd.DataFrame, *, target_bins: int) -> np.ndarray:
    if df.empty or "count" not in df.columns:
        base = np.zeros((6,), dtype=np.float32)
        contour = np.zeros((target_bins,), dtype=np.float32)
        return np.concatenate([base, contour], axis=0)

    work = df.copy()
    sort_cols = [c for c in ("chrom", "start", "end") if c in work.columns]
    if sort_cols:
        work = work.sort_values(sort_cols)
    counts = work["count"].to_numpy(dtype=np.float32)
    mean = float(np.mean(counts))
    std = float(np.std(counts))
    mad = float(np.median(np.abs(counts - np.median(counts))))
    p90 = float(np.percentile(counts, 90))
    p10 = float(np.percentile(counts, 10))
    cv = float(std / (mean + 1e-6))
    z = (counts - np.median(counts)) / (mad + 1e-6)
    amp_frac = float((z > 3.0).mean()) if z.size else 0.0
    del_frac = float((z < -3.0).mean()) if z.size else 0.0
    norm = counts / (mean + 1e-6)
    contour = _stable_downsample_vector(norm.astype(np.float32, copy=False), target_bins=target_bins)
    base = np.asarray([mean, std, cv, p10, p90, amp_frac - del_frac], dtype=np.float32)
    return np.concatenate([base, contour], axis=0).astype(np.float32, copy=False)


def _parse_info_field(info: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in info.split(";"):
        if not part:
            continue
        if "=" in part:
            k, v = part.split("=", 1)
            out[k] = v
        else:
            out[part] = "1"
    return out


def _variant_vector_from_records(
    records: Iterable[tuple[str, str, float | None, float | None]],
) -> tuple[np.ndarray, dict[str, Any]]:
    n_var = 0
    n_snv = 0
    n_ins = 0
    n_del = 0
    n_other = 0
    quals: list[float] = []
    afs: list[float] = []
    transition_pairs = {
        ("A", "G"),
        ("G", "A"),
        ("C", "T"),
        ("T", "C"),
    }
    n_transition = 0
    n_transversion = 0
    c_to_t = 0

    for ref, alt, qual, af in records:
        ref = str(ref).strip().upper()
        alt = str(alt).strip().upper()
        if not ref or not alt or alt == ".":
            continue
        n_var += 1
        if qual is not None and np.isfinite(float(qual)):
            quals.append(float(qual))
        if af is not None and np.isfinite(float(af)):
            afs.append(float(af))
        if len(ref) == 1 and len(alt) == 1:
            n_snv += 1
            pair = (ref, alt)
            if pair in transition_pairs:
                n_transition += 1
            else:
                n_transversion += 1
            if pair == ("C", "T"):
                c_to_t += 1
        elif len(ref) < len(alt):
            n_ins += 1
        elif len(ref) > len(alt):
            n_del += 1
        else:
            n_other += 1

    if n_var == 0:
        vec = np.zeros((10,), dtype=np.float32)
    else:
        ti_tv = float(n_transition / max(1, n_transversion))
        c_to_t_frac = float(c_to_t / max(1, n_snv))
        af_mean = float(np.mean(afs)) if afs else 0.0
        af_std = float(np.std(afs)) if afs else 0.0
        qual_mean = float(np.mean(quals)) if quals else 0.0
        qual_std = float(np.std(quals)) if quals else 0.0
        vec = np.asarray(
            [
                float(n_var),
                float(n_snv),
                float(n_ins),
                float(n_del),
                float(n_other),
                ti_tv,
                c_to_t_frac,
                af_mean,
                af_std,
                qual_mean + qual_std,
            ],
            dtype=np.float32,
        )
    stat = {
        "n_variants": int(n_var),
        "n_snv": int(n_snv),
        "n_ins": int(n_ins),
        "n_del": int(n_del),
        "n_other": int(n_other),
    }
    return vec, stat


def _iter_vcf_rows(path: Path) -> Iterable[tuple[str, str, str, str, str]]:
    if str(path).lower().endswith(".gz"):
        import gzip

        opener = gzip.open
    else:
        opener = open
    with opener(path, "rt", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not line or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 8:
                continue
            yield parts[0], parts[3], parts[4], parts[5], parts[7]


def _encode_vcf_file(path: Path) -> tuple[np.ndarray, dict[str, Any]]:
    records: list[tuple[str, str, float | None, float | None]] = []
    for _, ref, alt, qual, info in _iter_vcf_rows(path):
        info_map = _parse_info_field(info)
        af_values: list[float | None] = []
        if "AF" in info_map:
            try:
                af_values = [float(x) for x in str(info_map["AF"]).split(",") if x]
            except ValueError:
                af_values = []
        qual_value: float | None = None
        if qual not in {".", ""}:
            try:
                qual_value = float(qual)
            except ValueError:
                qual_value = None
        alt_alleles = [a for a in alt.split(",") if a and a != "."]
        for idx, alt_allele in enumerate(alt_alleles):
            af_value = af_values[idx] if idx < len(af_values) else (af_values[0] if af_values else None)
            records.append((ref, alt_allele, qual_value, af_value))
    return _variant_vector_from_records(records)


def _iter_maf_rows(path: Path) -> Iterable[dict[str, Any]]:
    with _open_text_track(path) as f:
        df = pd.read_csv(f, sep="\t", comment="#", dtype=str)
    if df.empty:
        return []
    return df.to_dict(orient="records")


def _encode_maf_directory(paths: list[Path]) -> dict[str, tuple[np.ndarray, dict[str, Any], list[str]]]:
    grouped: dict[str, list[tuple[str, str, float | None, float | None]]] = {}
    source_files: dict[str, list[str]] = {}
    for path in paths:
        rows = _iter_maf_rows(path)
        for row in rows:
            sample_id = str(
                row.get("Tumor_Sample_Barcode")
                or row.get("Sample")
                or row.get("sample_id")
                or _sample_id_from_path(path)
            ).strip()
            if not sample_id:
                continue
            ref = str(row.get("Reference_Allele") or row.get("Ref") or "").strip()
            alt = str(
                row.get("Tumor_Seq_Allele2")
                or row.get("Tumor_Seq_Allele1")
                or row.get("Alt")
                or ""
            ).strip()
            qual_value: float | None = None
            af_value: float | None = None
            for qual_key in ("QUAL", "Score", "quality"):
                raw = row.get(qual_key)
                if raw not in {None, "", "."}:
                    try:
                        qual_value = float(raw)
                        break
                    except ValueError:
                        pass
            ref_count = row.get("t_ref_count")
            alt_count = row.get("t_alt_count")
            if ref_count not in {None, "", "."} and alt_count not in {None, "", "."}:
                try:
                    ref_n = float(ref_count)
                    alt_n = float(alt_count)
                    af_value = float(alt_n / max(ref_n + alt_n, 1.0))
                except ValueError:
                    af_value = None
            grouped.setdefault(sample_id, []).append((ref, alt, qual_value, af_value))
            source_files.setdefault(sample_id, []).append(path.name)

    out: dict[str, tuple[np.ndarray, dict[str, Any], list[str]]] = {}
    for sample_id, records in grouped.items():
        vec, stat = _variant_vector_from_records(records)
        out[sample_id] = (vec, stat, sorted(set(source_files.get(sample_id, []))))
    return out


def _iter_float_tokens(raw: Any) -> list[float]:
    if raw in {None, "", "."}:
        return []
    values: list[float] = []
    for token in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", str(raw)):
        try:
            values.append(float(token))
        except ValueError:
            continue
    return [v for v in values if np.isfinite(v)]


def _extract_variant_effect_scores_from_info(info_map: dict[str, str]) -> dict[str, float]:
    score_map: dict[str, float] = {}
    cadd_raw_values: list[float] = []
    cadd_phred_values: list[float] = []
    deepsea_values: list[float] = []
    spliceai_values: list[float] = []
    for key, raw in info_map.items():
        key_norm = str(key).strip().lower()
        values = _iter_float_tokens(raw)
        if not values:
            continue
        if key_norm in {"cadd_raw", "caddraw"}:
            cadd_raw_values.extend(values)
        elif key_norm in {"cadd_phred", "caddphred", "phred_cadd"}:
            cadd_phred_values.extend(values)
        elif key_norm in {"deepsea", "deepsea_score", "deepsea_functional_significance"}:
            deepsea_values.extend(values)
        elif key_norm in {"spliceai", "spliceai_max", "ds_ag", "ds_al", "ds_dg", "ds_dl"}:
            spliceai_values.extend(values)
    if cadd_raw_values:
        score_map["cadd_raw"] = float(max(cadd_raw_values))
    if cadd_phred_values:
        score_map["cadd_phred"] = float(max(cadd_phred_values))
    if deepsea_values:
        score_map["deepsea"] = float(max(deepsea_values))
    if spliceai_values:
        score_map["spliceai"] = float(max(spliceai_values))
    return score_map


def _extract_variant_effect_scores_from_maf_row(row: dict[str, Any]) -> dict[str, float]:
    score_map: dict[str, float] = {}
    key_aliases = {
        "cadd_raw": ("CADD_raw", "CADD_RAW", "cadd_raw"),
        "cadd_phred": ("CADD_phred", "CADD_PHRED", "cadd_phred", "PHRED"),
        "deepsea": ("DeepSEA", "DEEPSEA", "deepsea", "deepsea_score"),
        "spliceai": (
            "SpliceAI",
            "SPLICEAI",
            "spliceai",
            "spliceai_max",
            "DS_AG",
            "DS_AL",
            "DS_DG",
            "DS_DL",
        ),
    }
    for canonical_key, aliases in key_aliases.items():
        values: list[float] = []
        for alias in aliases:
            values.extend(_iter_float_tokens(row.get(alias)))
        if values:
            score_map[canonical_key] = float(max(values))
    return score_map


def _variant_effect_profile_vector(
    effect_rows: list[dict[str, float]],
) -> tuple[np.ndarray, dict[str, Any]]:
    n_records = len(effect_rows)
    families = ("cadd_raw", "cadd_phred", "spliceai", "deepsea")
    family_values: dict[str, list[float]] = {family: [] for family in families}
    for row in effect_rows:
        for family in families:
            value = row.get(family)
            if value is not None and np.isfinite(float(value)):
                family_values[family].append(float(value))
    n_annotated = int(sum(1 for row in effect_rows if row))
    if n_records == 0 or n_annotated == 0:
        raise ValueError(
            "No supported effect-annotation columns found. "
            "variant_effect_profile expects pre-annotated CADD / SpliceAI / DeepSEA scores."
        )

    def _stats(values: list[float], *, threshold: float | None = None) -> tuple[float, float, float]:
        if not values:
            return 0.0, 0.0, 0.0
        arr = np.asarray(values, dtype=np.float32)
        frac = float((arr >= threshold).mean()) if threshold is not None else 0.0
        return float(arr.mean()), float(np.percentile(arr, 90)), frac

    cadd_raw_mean, cadd_raw_p90, _ = _stats(family_values["cadd_raw"])
    cadd_phred_mean, cadd_phred_p90, _ = _stats(family_values["cadd_phred"])
    spliceai_mean, spliceai_p90, spliceai_frac = _stats(family_values["spliceai"], threshold=0.2)
    deepsea_mean, deepsea_p90, deepsea_frac = _stats(family_values["deepsea"], threshold=0.5)
    vec = np.asarray(
        [
            float(n_records),
            float(n_annotated),
            cadd_raw_mean,
            cadd_raw_p90,
            cadd_phred_mean,
            cadd_phred_p90,
            spliceai_mean,
            spliceai_p90,
            spliceai_frac,
            deepsea_mean,
            deepsea_p90,
            deepsea_frac,
        ],
        dtype=np.float32,
    )
    stat = {
        "n_variants": int(n_records),
        "n_annotated_variants": int(n_annotated),
        "n_cadd_raw": int(len(family_values["cadd_raw"])),
        "n_cadd_phred": int(len(family_values["cadd_phred"])),
        "n_spliceai": int(len(family_values["spliceai"])),
        "n_deepsea": int(len(family_values["deepsea"])),
    }
    return vec, stat


def _encode_variant_effect_vcf_file(path: Path) -> tuple[np.ndarray, dict[str, Any]]:
    effect_rows: list[dict[str, float]] = []
    for _, _, _, _, info in _iter_vcf_rows(path):
        info_map = _parse_info_field(info)
        effect_scores = _extract_variant_effect_scores_from_info(info_map)
        effect_rows.append(effect_scores)
    return _variant_effect_profile_vector(effect_rows)


def _encode_variant_effect_maf_directory(
    paths: list[Path],
) -> dict[str, tuple[np.ndarray, dict[str, Any], list[str]]]:
    grouped: dict[str, list[dict[str, float]]] = {}
    source_files: dict[str, list[str]] = {}
    for path in paths:
        rows = _iter_maf_rows(path)
        for row in rows:
            sample_id = str(
                row.get("Tumor_Sample_Barcode")
                or row.get("Sample")
                or row.get("sample_id")
                or _sample_id_from_path(path)
            ).strip()
            if not sample_id:
                continue
            grouped.setdefault(sample_id, []).append(_extract_variant_effect_scores_from_maf_row(row))
            source_files.setdefault(sample_id, []).append(path.name)

    out: dict[str, tuple[np.ndarray, dict[str, Any], list[str]]] = {}
    for sample_id, effect_rows in grouped.items():
        vec, stat = _variant_effect_profile_vector(effect_rows)
        out[sample_id] = (vec, stat, sorted(set(source_files.get(sample_id, []))))
    return out


class VariantEffectProfileEncoder(BaseBloodSignalEncoder):
    """
    ONLY for already annotated ctDNA variant-call tables.

    Applicable:
      - VCF / MAF records that already contain published effect-model scores,
        such as CADD, SpliceAI, or DeepSEA columns / INFO fields

    Not applicable:
      - Raw unannotated VCF / MAF files
      - BED / BAM / CRAM / coverage-track signal modalities

    Notes:
      - This encoder does not run CADD / SpliceAI / DeepSEA itself.
      - It aggregates precomputed effect-model outputs into a sample-level
        feature vector, which is the safest route until local variant-effect
        model assets are wired into the project.
    """

    @property
    def encoder_key(self) -> str:
        return "variant_effect_profile"

    @property
    def supported_signals(self) -> tuple[str, ...]:
        return tuple(sorted(_VARIANT_SIGNALS))

    @property
    def supported_input_formats(self) -> tuple[str, ...]:
        return tuple(sorted(_VARIANT_INPUT_FORMATS))

    def encode(
        self,
        *,
        signal: str,
        input_dir: str | Path,
        output_dir: str | Path | None = None,
        verbose: bool = True,
        device: str = "auto",
        feature_enhancer_dir: str | Path | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        signal_norm = _normalize_signal(signal)
        if signal_norm not in _VARIANT_SIGNALS:
            raise ValueError(
                f"Signal '{signal}' is not supported by variant effect encoder. "
                f"Supported: {sorted(_VARIANT_SIGNALS)}"
            )

        src_path = _resolve_input_path(input_dir, path_kind="annotated variant input path")
        in_fmt = str(getattr(self, "_runtime_input_format", "vcf")).strip().lower()
        out_dir = (
            _default_output_dir(
                input_path=src_path,
                signal=signal_norm,
                encoder=self.encoder_key,
                mode="annotated_effect",
                feature_enhancer_name=Path(feature_enhancer_dir).name if feature_enhancer_dir else None,
            )
            if output_dir is None
            else resolve_data_path(output_dir, path_kind="annotated variant output dir", must_exist=False)
        )
        out_dir.mkdir(parents=True, exist_ok=True)

        enhancer_model = None
        enhancer_metadata: dict[str, Any] | None = None
        enhancer_name = ""
        enhancer_resolved_dir = ""
        if feature_enhancer_dir is not None:
            enhancer_model, enhancer_metadata, _ = load_pathology_enhanced_blood_encoder(
                feature_enhancer_dir,
                device=device,
            )
            enhancer_name = str(enhancer_metadata.get("enhancer_name", "")).strip()
            enhancer_resolved_dir = str(
                resolve_pathology_enhanced_blood_encoder_dir(feature_enhancer_dir, must_exist=True)
            )

        suffix_map = {
            "vcf": (".vcf",),
            "vcf.gz": (".vcf.gz",),
            "maf": (".maf",),
            "maf.gz": (".maf.gz",),
            "maf.tsv": (".maf.tsv",),
            "maf.tsv.gz": (".maf.tsv.gz",),
        }
        files = _collect_input_files(src_path, suffixes=suffix_map[in_fmt])
        if not files:
            raise ValueError(f"No valid '{in_fmt}' files found in: {src_path}")
        _emit_progress(
            progress_callback,
            "stage",
            stage="preparing_encoder",
            message="Preparing annotated-variant effect encoding.",
            signal=signal_norm,
            encoder=self.encoder_key,
            input_dir=str(src_path),
            output_dir=str(out_dir),
            files_total=len(files),
            input_format=in_fmt,
        )

        safe_signal = _safe_token(signal_norm)
        safe_enhancer = _safe_token(enhancer_name) if enhancer_name else ""
        if safe_enhancer:
            pack_pt = (
                out_dir
                / f"blood_features__signal-{safe_signal}__encoder-{self.encoder_key}__enhancer-{safe_enhancer}__mode-annotated_effect.pt"
            )
        else:
            pack_pt = out_dir / f"blood_features__signal-{safe_signal}__encoder-{self.encoder_key}__mode-annotated_effect.pt"
        pack_dir = ensure_feature_store_dir(pack_pt)
        remove_legacy_pack_file(pack_pt)

        if in_fmt in {"maf", "maf.gz", "maf.tsv", "maf.tsv.gz"}:
            effect_items = [
                (sample_id, vec, stat, source_files)
                for sample_id, (vec, stat, source_files) in _encode_variant_effect_maf_directory(files).items()
            ]
        else:
            effect_items = []
            for path in files:
                vec, stat = _encode_variant_effect_vcf_file(path)
                effect_items.append((_sample_id_from_path(path), vec, stat, [path.name]))
        if not effect_items:
            raise ValueError(
                "No usable annotated variant records found. "
                "variant_effect_profile expects CADD / SpliceAI / DeepSEA annotations."
            )

        rows: list[dict[str, Any]] = []
        feature_store_index: dict[str, str] = {}
        status_counts = {"ok": 0, "skipped_existing": 0}
        _emit_progress(
            progress_callback,
            "stage",
            stage="encoding_files",
            message="Encoding annotated variant samples.",
            files_total=len(files),
            items_total=len(effect_items),
            output_dir=str(out_dir),
            encoder=self.encoder_key,
        )
        for idx, (sid, base_vec, stat, source_files) in enumerate(effect_items, start=1):
            existing_payload = load_feature_payload_if_valid(
                pack_dir,
                feature_id=sid,
                validator=lambda x: _is_resumable_blood_payload(
                    x,
                    expected_signal=signal_norm,
                    expected_encoder=self.encoder_key,
                    expected_feature_enhancer_name=enhancer_name,
                ),
            )
            if existing_payload is not None:
                row = {
                    "sample_id": sid,
                    "source_file": str(existing_payload.get("source_file", source_files[0])),
                    "feature_dim": int(_coerce_vector_feature(existing_payload.get("feature")).shape[0]),
                }
                for key in (
                    "n_variants",
                    "n_annotated_variants",
                    "n_cadd_raw",
                    "n_cadd_phred",
                    "n_spliceai",
                    "n_deepsea",
                ):
                    if key in existing_payload:
                        row[key] = existing_payload.get(key)
                rows.append(row)
                feature_store_index[sid] = feature_payload_path(pack_dir, feature_id=sid).name
                if verbose:
                    print(f"[RESUME] Skip existing annotated variant sample_id={sid}")
                status_counts["skipped_existing"] += 1
                _emit_progress(
                    progress_callback,
                    "item",
                    stage="encoding_files",
                    current=idx,
                    total=len(effect_items),
                    sample_id=sid,
                    source_file=source_files[0],
                    status="skipped_existing",
                    feature_dim=int(row["feature_dim"]),
                )
                continue

            try:
                vec = (
                    transform_blood_feature_vector(
                        base_vec,
                        enhancer_model=enhancer_model,
                        enhancer_metadata=enhancer_metadata or {},
                        device=device,
                        base_encoder_key=self.encoder_key,
                        feature_store_kind="blood_signal",
                        signal=signal_norm,
                        context=f"sample_id={sid}",
                    )
                    if enhancer_model is not None and enhancer_metadata is not None
                    else base_vec
                )
                row = {
                    "sample_id": sid,
                    "source_file": source_files[0],
                    "source_files": ",".join(source_files),
                    "feature_dim": int(vec.shape[0]),
                    "base_feature_dim": int(base_vec.shape[0]),
                    **stat,
                }
                rows.append(row)
                feature_store_index[sid] = write_feature_payload(
                    pack_dir,
                    feature_id=sid,
                    payload={
                        **row,
                        "feature": torch.from_numpy(vec.copy()),
                        "signal": signal_norm,
                        "encoder": self.encoder_key,
                        "base_encoder_key": self.encoder_key,
                        "effective_encoder_key": (
                            f"{self.encoder_key}+{enhancer_name}" if enhancer_name else self.encoder_key
                        ),
                        "feature_enhancer_name": enhancer_name,
                        "feature_enhancer_dir": enhancer_resolved_dir,
                        "feature_store_kind": "blood_signal_enhanced" if enhancer_name else "blood_signal",
                    },
                )
                if verbose:
                    print(
                        f"[VARIANT_EFFECT] {sid}: annotated={stat['n_annotated_variants']} "
                        f"feature_dim={vec.shape[0]}"
                    )
                status_counts["ok"] += 1
                _emit_progress(
                    progress_callback,
                    "item",
                    stage="encoding_files",
                    current=idx,
                    total=len(effect_items),
                    sample_id=sid,
                    source_file=source_files[0],
                    status="ok",
                    feature_dim=int(vec.shape[0]),
                    n_annotated_variants=int(stat["n_annotated_variants"]),
                )
            except Exception as exc:
                _emit_progress(
                    progress_callback,
                    "item",
                    stage="encoding_files",
                    current=idx,
                    total=len(effect_items),
                    sample_id=sid,
                    source_file=source_files[0],
                    status="error",
                    error_msg=f"{type(exc).__name__}: {exc}",
                )
                raise

        meta_csv = out_dir / "metadata.csv"
        sample_index_json = out_dir / "sample_id_to_row.json"
        _emit_progress(
            progress_callback,
            "stage",
            stage="saving_outputs",
            message="Writing annotated variant metadata and feature-store index.",
            output_dir=str(out_dir),
        )
        write_feature_store_index(pack_dir, index=feature_store_index)
        meta_df = pd.DataFrame(rows).sort_values("sample_id").reset_index(drop=True)
        meta_df.to_csv(meta_csv, index=False)
        sample_index = {str(sid): int(i) for i, sid in enumerate(meta_df["sample_id"].tolist())}
        sample_index_json.write_text(json.dumps(sample_index, ensure_ascii=False, indent=2), encoding="utf-8")
        summary = {
            "signal": signal_norm,
            "encoder": self.encoder_key,
            "input_dir": str(src_path),
            "output_dir": str(out_dir),
            "files_processed": len(files),
            "samples_processed": len(rows),
            "feature_dim": int(rows[0]["feature_dim"]),
            "status_counts": status_counts,
            "blood_feature_pack_dir": str(pack_dir),
            "metadata_csv": str(meta_csv),
            "sample_id_to_row_json": str(sample_index_json),
            "feature_enhancer_name": enhancer_name or None,
            "feature_enhancer_dir": enhancer_resolved_dir or None,
        }
        _emit_progress(
            progress_callback,
            "done",
            stage="done",
            message="Annotated variant encoding finished.",
            summary=summary,
            status_counts=status_counts,
        )
        return summary

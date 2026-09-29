from __future__ import annotations

import gzip
import json
import random
import re
import zlib
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd
import torch
from pyfaidx import Fasta
from tqdm import tqdm

from .dna_foundation_encoders import BaseDNAFoundationEncoder, build_dna_foundation_encoder
from .blood_feature_enhancer import (
    load_pathology_enhanced_blood_encoder,
    transform_blood_feature_vector,
    validate_blood_enhancer_match,
)
from .feature_store import (
    ensure_feature_store_dir,
    feature_payload_path,
    load_feature_payload_if_valid,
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


def _strip_bed_suffix(file_name: str) -> str:
    lower = file_name.lower()
    for suffix in (
        ".bed.gz",
        ".narrowpeak.gz",
        ".broadpeak.gz",
        ".gappedpeak.gz",
        ".bed",
        ".narrowpeak",
        ".broadpeak",
        ".gappedpeak",
    ):
        if lower.endswith(suffix):
            return file_name[: -len(suffix)]
    return Path(file_name).stem


def _extract_gsm_and_alias(file_name: str) -> tuple[str, str]:
    """Extract GSM id and a likely sample alias from a BED filename."""
    base = _strip_bed_suffix(file_name)
    m = re.match(r"^(GSM\d+)", base, flags=re.IGNORECASE)
    gsm = m.group(1) if m else ""
    body = re.sub(r"(?i)^GSM\d+[_-]?", "", base)

    alias_patterns = [
        re.compile(r"(BC\d+[A-Za-z0-9]*)", re.IGNORECASE),
        re.compile(r"(mPC\d+)", re.IGNORECASE),
        re.compile(r"(advPC[_-]?\d+)", re.IGNORECASE),
    ]
    for p in alias_patterns:
        mm = p.search(body)
        if mm:
            return gsm, mm.group(1)

    first_seg = re.split(r"[_-]+", body)[0] if body else ""
    return gsm, first_seg


def _coerce_feature_vector(value: Any) -> np.ndarray:
    if isinstance(value, torch.Tensor):
        arr = value.detach().cpu().numpy()
    else:
        arr = np.asarray(value)
    arr = np.asarray(arr, dtype=np.float32)
    if arr.ndim != 1 or int(arr.shape[0]) == 0:
        raise ValueError(f"Expected 1D feature vector, got shape={arr.shape}")
    return arr


def _is_resumable_cfdna_payload(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    if str(payload.get("sample_id", "")).strip() == "":
        return False
    if str(payload.get("status", "")).strip().lower() != "ok":
        return False
    try:
        _coerce_feature_vector(payload.get("feature"))
    except Exception:
        return False
    return True


def _rows_from_cfdna_payload(payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], np.ndarray]:
    emb_vec = _coerce_feature_vector(payload.get("feature"))
    sample_id = str(payload.get("sample_id", "")).strip()
    file_name = str(payload.get("file_name", "")).strip()
    gsm = str(payload.get("gsm", "")).strip()
    alias = str(payload.get("alias", "")).strip()
    meta_row = {
        "sample_id": sample_id,
        "file_name": file_name,
        "GSM": gsm,
        "alias": alias,
        "num_intervals_used": int(payload.get("num_intervals_used", 0)),
        "num_intervals_seen": int(payload.get("num_intervals_seen", 0)),
        "window_size_used": int(payload.get("window_size_used", 0)),
        "batch_size_used": int(payload.get("batch_size_used", 0)),
        "peak_mode": str(payload.get("peak_mode", "")).strip(),
        "input_kind_selected": str(payload.get("input_kind_selected", "")).strip(),
        "requested_model_key": str(payload.get("requested_model_key", "")).strip(),
        "resolved_model_key": str(payload.get("resolved_model_key", "")).strip(),
        "effective_encoder_key": str(payload.get("effective_encoder_key", "")).strip(),
        "feature_enhancer_name": str(payload.get("feature_enhancer_name", "")).strip(),
        "feature_enhancer_dir": str(payload.get("feature_enhancer_dir", "")).strip(),
        "base_embedding_dim": int(payload.get("base_embedding_dim", emb_vec.shape[0])),
        "output_embedding_dim": int(payload.get("output_embedding_dim", emb_vec.shape[0])),
        "status": str(payload.get("status", "")).strip(),
        "error_msg": str(payload.get("error_msg", "")).strip(),
    }
    emb_row = {"sample_id": sample_id}
    for i, v in enumerate(emb_vec):
        emb_row[f"emb_{i:04d}"] = float(v) if np.isfinite(v) else np.nan
    return emb_row, meta_row, emb_vec


def _open_text_auto(path: Path):
    if path.suffix.lower() == ".gz" or str(path).lower().endswith(".bed.gz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="ignore")
    return path.open("r", encoding="utf-8", errors="ignore")


def _is_narrow_peak_file(file_name: str) -> bool:
    return bool(re.search(r"(narrowpeak|sorted_peaks)", file_name, flags=re.IGNORECASE))


def _collect_bed_files(
    input_path: Path,
    peak_mode: str,
    *,
    allowed_sample_ids: set[str] | None = None,
) -> tuple[list[Path], str]:
    interval_pattern = re.compile(r"\.(bed|narrowpeak|broadpeak|gappedpeak)(\.gz)?$", re.I)
    all_bed = sorted(
        [
            p
            for p in input_path.iterdir()
            if p.is_file()
            and not p.name.startswith("._")
            and interval_pattern.search(p.name)
            and (allowed_sample_ids is None or _strip_bed_suffix(p.name) in allowed_sample_ids)
        ]
    )
    if not all_bed:
        return [], "none"

    narrow = [p for p in all_bed if _is_narrow_peak_file(p.name)]
    raw = [p for p in all_bed if not _is_narrow_peak_file(p.name)]

    if peak_mode == "direct_narrow_peak":
        if narrow:
            return narrow, "narrow_peak"
        return all_bed, "all_bed_fallback"

    if raw:
        return raw, "raw_bed"
    return all_bed, "all_bed_fallback"


def _reservoir_sample_intervals(
    bed_path: Path,
    max_intervals: int,
    seed: int,
) -> tuple[list[tuple[str, int, int]], int]:
    """Reservoir-sample BED intervals and return sampled + total valid count."""
    sampled: list[tuple[str, int, int]] = []
    valid_count = 0
    rng = random.Random(seed)

    with _open_text_auto(bed_path) as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("track") or s.startswith("browser"):
                continue
            parts = s.split("\t")
            if len(parts) < 3:
                continue
            chrom = parts[0].strip()
            try:
                start = int(parts[1])
                end = int(parts[2])
            except ValueError:
                continue
            if not chrom or end <= start:
                continue

            valid_count += 1
            item = (chrom, start, end)
            if len(sampled) < max_intervals:
                sampled.append(item)
            else:
                j = rng.randint(0, valid_count - 1)
                if j < max_intervals:
                    sampled[j] = item

    return sampled, valid_count


def _build_chrom_resolver(fasta_obj: Fasta):
    names = set(str(k) for k in fasta_obj.keys())
    cache: dict[str, str | None] = {}

    def resolve(chrom: str) -> str | None:
        if chrom in cache:
            return cache[chrom]
        c = chrom
        out = None
        if c in names:
            out = c
        elif c.startswith("chr") and c[3:] in names:
            out = c[3:]
        elif (not c.startswith("chr")) and f"chr{c}" in names:
            out = f"chr{c}"
        elif c == "MT" and "chrM" in names:
            out = "chrM"
        elif c == "chrM" and "MT" in names:
            out = "MT"
        cache[chrom] = out
        return out

    return resolve


def _fetch_fixed_window_sequence(
    fasta_obj: Fasta,
    chrom_resolver,
    chrom: str,
    start: int,
    end: int,
    window_size: int,
) -> tuple[str, tuple[int, int]] | None:
    """
    Fetch fixed-length sequence around interval center.

    Boundary strategy:
      - Clamp coordinates to chromosome bounds
      - Pad with 'N' to keep fixed window length
    """
    resolved = chrom_resolver(chrom)
    if resolved is None:
        return None

    center = (start + end) // 2
    half = window_size // 2
    raw_w_start = center - half
    w_start = raw_w_start
    w_end = w_start + window_size

    chrom_len = len(fasta_obj[resolved])
    left_pad = max(0, -w_start)
    right_pad = max(0, w_end - chrom_len)
    w_start = max(0, w_start)
    w_end = min(chrom_len, w_end)

    raw_seq = fasta_obj[resolved][w_start:w_end]
    if hasattr(raw_seq, "seq"):
        seq = str(raw_seq.seq).upper()
    else:
        seq = str(raw_seq).upper()
    seq = re.sub(r"[^ACGTN]", "N", seq)
    seq = ("N" * left_pad) + seq + ("N" * right_pad)
    if len(seq) < window_size:
        seq += "N" * (window_size - len(seq))
    elif len(seq) > window_size:
        seq = seq[:window_size]
    rel_start = max(0, start - raw_w_start)
    rel_end = min(window_size, end - raw_w_start)
    if rel_end < rel_start:
        rel_end = rel_start
    return seq, (rel_start, rel_end)


def encode_bed_folder_to_embeddings(
    input_dir: str | Path,
    fasta_path: str | Path,
    output_dir: str | Path | None = None,
    *,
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
    Encode each BED/BED.GZ file in a folder into one fixed-size embedding vector.

    Returns a summary dict and writes:
      - default mode: CSV/parquet sidecar tables + per-sample feature-store directory
      - pt_only mode: only the per-sample feature-store directory
    """
    input_path = Path(input_dir)
    fasta_file = Path(fasta_path)
    if output_dir is None:
        output_path = input_path / "embeddings"
    else:
        output_path = Path(output_dir)

    if not input_path.exists() or not input_path.is_dir():
        raise FileNotFoundError(f"Input directory not found or invalid: {input_path}")
    if not fasta_file.exists():
        raise FileNotFoundError(f"FASTA file not found: {fasta_file}")
    peak_mode_norm = str(peak_mode).strip().lower()
    if peak_mode_norm not in {"direct_narrow_peak", "mask_from_raw"}:
        raise ValueError("peak_mode must be one of: direct_narrow_peak, mask_from_raw")
    output_path.mkdir(parents=True, exist_ok=True)

    encoder: BaseDNAFoundationEncoder = build_dna_foundation_encoder(
        model_key=model_key,
        model_name=model_name,
        model_root=model_root,
        local_files_only=local_files_only,
        trust_remote_code=trust_remote_code,
        device=device,
        force_peak_focus_mask=(peak_mode_norm == "mask_from_raw"),
    )
    effective_window_size = window_size if window_size and window_size > 0 else encoder.input_profile.default_window_size
    effective_max_intervals = (
        max_intervals_per_file
        if max_intervals_per_file and max_intervals_per_file > 0
        else encoder.input_profile.default_max_intervals_per_file
    )
    effective_batch_size = (
        batch_size
        if batch_size and batch_size > 0
        else encoder.input_profile.default_batch_size
    )
    base_embedding_dim = encoder.embedding_dim
    enhancer_model = None
    enhancer_metadata: dict[str, Any] | None = None
    enhancer_name = ""
    if feature_enhancer_dir is not None:
        enhancer_model, enhancer_metadata, _ = load_pathology_enhanced_blood_encoder(
            feature_enhancer_dir,
            device=device,
        )
        validate_blood_enhancer_match(
            enhancer_metadata,
            base_feature_dim=int(base_embedding_dim),
            base_encoder_key=str(encoder.model_key),
            feature_store_kind="cfdna",
            signal="cfdna",
            peak_mode=peak_mode_norm,
            context="cfDNA foundation encoder",
        )
        enhancer_name = str(enhancer_metadata.get("enhancer_name", "")).strip()
    embedding_dim = (
        int(enhancer_metadata.get("enhanced_blood_output_dim", base_embedding_dim))
        if enhancer_metadata is not None
        else int(base_embedding_dim)
    )

    if verbose:
        print(f"[INFO] Input dir: {input_path}")
        print(f"[INFO] FASTA: {fasta_file}")
        print(f"[INFO] Output dir: {output_path}")
        print(f"[INFO] Device: {encoder.device}")
        print(f"[INFO] Requested model key: {model_key}")
        print(f"[INFO] Model key: {encoder.model_key}")
        print(f"[INFO] Loaded model: {encoder.model_name}")
        print(f"[INFO] Base embedding dim: {base_embedding_dim}")
        print(f"[INFO] Output embedding dim: {embedding_dim}")
        print(f"[INFO] Window size: {effective_window_size}")
        print(f"[INFO] Max intervals/file: {effective_max_intervals}")
        print(f"[INFO] Batch size: {effective_batch_size}")
        if enhancer_metadata is not None:
            print(f"[INFO] Feature enhancer: {enhancer_name}")
            print(f"[INFO] Feature enhancer dir: {feature_enhancer_dir}")

    fasta_obj = Fasta(str(fasta_file), as_raw=True, sequence_always_upper=True)
    chrom_resolver = _build_chrom_resolver(fasta_obj)

    files, selected_input_kind = _collect_bed_files(
        input_path,
        peak_mode=peak_mode_norm,
        allowed_sample_ids=allowed_sample_ids,
    )
    if not files:
        if allowed_sample_ids:
            raise ValueError(
                f"No .bed/.bed.gz files matched the requested sample allowlist in: {input_path}"
            )
        raise ValueError(f"No .bed/.bed.gz files found in: {input_path}")
    if peak_mode_norm == "mask_from_raw":
        encoder.set_runtime_peak_focus_mask(True)
    if verbose:
        print(f"[INFO] Peak mode: {peak_mode_norm}")
        print(f"[INFO] Input kind selected: {selected_input_kind}")
        print(f"[INFO] Files selected: {len(files)}")
    _emit_progress(
        progress_callback,
        "stage",
        stage="preparing_encoder",
        message="Preparing cfDNA foundation encoder.",
        input_dir=str(input_path),
        output_dir=str(output_path),
        files_total=len(files),
        peak_mode=peak_mode_norm,
        input_kind_selected=selected_input_kind,
        model_key=str(encoder.model_key),
        requested_model_key=str(model_key),
        embedding_dim=int(embedding_dim),
    )

    safe_model = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(encoder.model_key))
    safe_mode = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(peak_mode_norm))
    safe_enhancer = re.sub(r"[^A-Za-z0-9_.-]+", "-", enhancer_name) if enhancer_name else ""
    if safe_enhancer:
        cfdna_pack_pt = output_path / f"cfdna_features__encoder-{safe_model}__enhancer-{safe_enhancer}__mode-{safe_mode}.pt"
        emb_by_sample_pt = output_path / f"embeddings_by_sample__model-{safe_model}__enhancer-{safe_enhancer}__mode-{safe_mode}.pt"
    else:
        cfdna_pack_pt = output_path / f"cfdna_features__encoder-{safe_model}__mode-{safe_mode}.pt"
        emb_by_sample_pt = output_path / f"embeddings_by_sample__model-{safe_model}__mode-{safe_mode}.pt"
    emb_by_sample_pt_legacy = output_path / "embeddings_by_sample.pt"
    cfdna_store_dir = ensure_feature_store_dir(cfdna_pack_pt)
    remove_legacy_pack_file(cfdna_pack_pt)
    remove_legacy_pack_file(emb_by_sample_pt)
    remove_legacy_pack_file(emb_by_sample_pt_legacy)

    emb_rows: list[dict[str, Any]] = []
    meta_rows: list[dict[str, Any]] = []
    preview_rows: list[dict[str, Any]] = []
    feature_store_index: dict[str, str] = {}
    iterator = tqdm(files, desc="Encoding BED files") if verbose else files
    _emit_progress(
        progress_callback,
        "stage",
        stage="encoding_files",
        message="Encoding cfDNA interval files.",
        files_total=len(files),
        output_dir=str(output_path),
        model_key=str(encoder.model_key),
    )

    for idx, bed_path in enumerate(iterator, start=1):
        file_name = bed_path.name
        gsm, alias = _extract_gsm_and_alias(file_name)
        sample_id = _strip_bed_suffix(file_name)
        existing_payload = load_feature_payload_if_valid(
            cfdna_store_dir,
            feature_id=sample_id,
            validator=_is_resumable_cfdna_payload,
        )
        if existing_payload is not None:
            emb_row, meta_row, emb_vec = _rows_from_cfdna_payload(existing_payload)
            meta_row["resume_status"] = "skipped_existing"
            emb_rows.append(emb_row)
            meta_rows.append(meta_row)
            feature_store_index[sample_id] = feature_payload_path(
                cfdna_store_dir,
                feature_id=sample_id,
            ).name
            if preview_samples > 0 and len(preview_rows) < preview_samples:
                head_dims = max(1, int(preview_dims))
                emb_head = emb_vec[:head_dims].astype(np.float32, copy=False)
                preview_rows.append(
                    {
                        "sample_id": sample_id,
                        "file_name": file_name,
                        "status": meta_row["status"],
                        "num_intervals_used": int(meta_row["num_intervals_used"]),
                        "embedding_dim": int(emb_vec.shape[0]),
                        "embedding_head": emb_head,
                    }
                )
            if verbose:
                print(f"[RESUME] Skip existing sample_id={sample_id}")
            _emit_progress(
                progress_callback,
                "item",
                stage="encoding_files",
                current=idx,
                total=len(files),
                sample_id=sample_id,
                source_file=file_name,
                status="skipped_existing",
                num_intervals_used=int(meta_row["num_intervals_used"]),
            )
            continue
        status = "ok"
        error_msg = ""
        num_intervals_used = 0
        num_intervals_seen = 0

        try:
            file_seed = seed + int(zlib.crc32(file_name.encode("utf-8")) & 0xFFFFFFFF)
            sampled_intervals, total_valid = _reservoir_sample_intervals(
                bed_path=bed_path,
                max_intervals=effective_max_intervals,
                seed=file_seed,
            )
            num_intervals_seen = int(total_valid)

            seqs: list[str] = []
            interval_spans: list[tuple[int, int]] = []
            for chrom, start, end in sampled_intervals:
                fetched = _fetch_fixed_window_sequence(
                    fasta_obj=fasta_obj,
                    chrom_resolver=chrom_resolver,
                    chrom=chrom,
                    start=start,
                    end=end,
                    window_size=effective_window_size,
                )
                if fetched:
                    seq, span = fetched
                    seqs.append(seq)
                    interval_spans.append(span)

            if not seqs:
                status = "no_valid_intervals"
                error_msg = "No usable intervals after sampling/FASTA lookup."
                emb_vec = np.full((embedding_dim,), np.nan, dtype=np.float32)
            else:
                interval_embeddings = encoder.encode_sequences(
                    seqs,
                    batch_size=effective_batch_size,
                    interval_spans=interval_spans,
                )
                base_emb_vec = interval_embeddings.mean(axis=0).astype(np.float32)
                if enhancer_model is not None and enhancer_metadata is not None:
                    emb_vec = transform_blood_feature_vector(
                        base_emb_vec,
                        enhancer_model=enhancer_model,
                        enhancer_metadata=enhancer_metadata,
                        device=device,
                        base_encoder_key=str(encoder.model_key),
                        feature_store_kind="cfdna",
                        signal="cfdna",
                        peak_mode=peak_mode_norm,
                        context=f"sample_id={sample_id}",
                    )
                else:
                    emb_vec = base_emb_vec
                num_intervals_used = int(interval_embeddings.shape[0])

        except Exception as exc:
            status = "error"
            error_msg = f"{type(exc).__name__}: {exc}"
            emb_vec = np.full((embedding_dim,), np.nan, dtype=np.float32)
            if verbose:
                print(f"[WARN] {file_name}: {error_msg}")

        meta_rows.append(
            {
                "sample_id": sample_id,
                "file_name": file_name,
                "GSM": gsm,
                "alias": alias,
                "num_intervals_used": num_intervals_used,
                "num_intervals_seen": num_intervals_seen,
                "window_size_used": effective_window_size,
                "batch_size_used": effective_batch_size,
                "peak_mode": peak_mode_norm,
                "input_kind_selected": selected_input_kind,
                "requested_model_key": model_key,
                "resolved_model_key": encoder.model_key,
                "effective_encoder_key": (
                    f"{encoder.model_key}+{enhancer_name}" if enhancer_name else str(encoder.model_key)
                ),
                "feature_enhancer_name": enhancer_name,
                "feature_enhancer_dir": str(feature_enhancer_dir) if feature_enhancer_dir is not None else "",
                "base_embedding_dim": int(base_embedding_dim),
                "output_embedding_dim": int(embedding_dim),
                "status": status,
                "error_msg": error_msg,
                "resume_status": "computed",
            }
        )
        row = {"sample_id": sample_id}
        for i, v in enumerate(emb_vec):
            row[f"emb_{i:04d}"] = float(v) if np.isfinite(v) else np.nan
        emb_rows.append(row)

        feature_store_index[sample_id] = write_feature_payload(
            cfdna_store_dir,
            feature_id=sample_id,
            payload={
                "sample_id": sample_id,
                "feature": torch.from_numpy(np.asarray(emb_vec, dtype=np.float32)),
                "file_name": file_name,
                "gsm": gsm,
                "alias": alias,
                "num_intervals_used": int(num_intervals_used),
                "num_intervals_seen": int(num_intervals_seen),
                "window_size_used": int(effective_window_size),
                "batch_size_used": int(effective_batch_size),
                "peak_mode": peak_mode_norm,
                "input_kind_selected": selected_input_kind,
                "requested_model_key": str(model_key),
                "resolved_model_key": str(encoder.model_key),
                "effective_encoder_key": (
                    f"{encoder.model_key}+{enhancer_name}" if enhancer_name else str(encoder.model_key)
                ),
                "feature_enhancer_name": enhancer_name,
                "feature_enhancer_dir": str(feature_enhancer_dir) if feature_enhancer_dir is not None else "",
                "base_embedding_dim": int(base_embedding_dim),
                "output_embedding_dim": int(embedding_dim),
                "status": status,
                "error_msg": error_msg,
                "feature_store_kind": "cfdna_enhanced" if enhancer_name else "cfdna",
            },
        )
        if preview_samples > 0 and len(preview_rows) < preview_samples:
            head_dims = max(1, int(preview_dims))
            emb_head = emb_vec[:head_dims].astype(np.float32, copy=False)
            preview_rows.append(
                {
                    "sample_id": sample_id,
                    "file_name": file_name,
                    "status": status,
                    "num_intervals_used": num_intervals_used,
                    "embedding_dim": int(emb_vec.shape[0]),
                    "embedding_head": emb_head,
                }
            )
        _emit_progress(
            progress_callback,
            "item",
            stage="encoding_files",
            current=idx,
            total=len(files),
            sample_id=sample_id,
            source_file=file_name,
            status=status,
            num_intervals_used=int(num_intervals_used),
            num_intervals_seen=int(num_intervals_seen),
            error_msg=error_msg,
        )

    emb_df = pd.DataFrame(emb_rows)
    meta_df = pd.DataFrame(meta_rows)

    emb_parquet = output_path / "embeddings.parquet"
    emb_csv = output_path / "embeddings.csv"
    meta_csv = output_path / "metadata.csv"
    emb_by_sample_parquet = output_path / "embeddings_by_sample.parquet"
    emb_by_sample_csv = output_path / "embeddings_by_sample.csv"
    sample_index_json = output_path / "sample_id_to_row.json"

    emb_by_sample_df = emb_df.sort_values("sample_id").reset_index(drop=True)

    parquet_ok = False
    by_sample_parquet_ok = False
    emb_csv_path: str | None = None
    emb_by_sample_csv_path: str | None = None
    meta_csv_path: str | None = None
    sample_index_json_path: str | None = None

    if not pt_only:
        _emit_progress(
            progress_callback,
            "stage",
            stage="saving_outputs",
            message="Writing cfDNA feature tables and indexes.",
            output_dir=str(output_path),
        )
        parquet_ok = True
        try:
            emb_df.to_parquet(emb_parquet, index=False)
        except Exception as exc:
            parquet_ok = False
            if verbose:
                print(f"[WARN] Failed to write parquet ({exc}), fallback to CSV only.")
        emb_df.to_csv(emb_csv, index=False)
        meta_df.to_csv(meta_csv, index=False)

        by_sample_parquet_ok = True
        try:
            emb_by_sample_df.to_parquet(emb_by_sample_parquet, index=False)
        except Exception as exc:
            by_sample_parquet_ok = False
            if verbose:
                print(f"[WARN] Failed to write sample-indexed parquet ({exc}), fallback to CSV only.")
        emb_by_sample_df.to_csv(emb_by_sample_csv, index=False)
        sample_to_row = {str(sid): int(i) for i, sid in enumerate(emb_by_sample_df["sample_id"].tolist())}
        sample_index_json.write_text(json.dumps(sample_to_row, ensure_ascii=False, indent=2), encoding="utf-8")

        emb_csv_path = str(emb_csv)
        emb_by_sample_csv_path = str(emb_by_sample_csv)
        meta_csv_path = str(meta_csv)
        sample_index_json_path = str(sample_index_json)

    feature_store_ok = True
    feature_store_dir_path: str | None = None
    feature_store_index_path: str | None = None
    try:
        feature_store_index_path = str(
            write_feature_store_index(
                cfdna_store_dir,
                index=feature_store_index,
            )
        )
        feature_store_dir_path = str(cfdna_store_dir)
    except Exception as exc:
        feature_store_ok = False
        if verbose:
            print(f"[WARN] Failed to finalize feature store ({exc}).")

    status_counts = meta_df["status"].value_counts(dropna=False).to_dict()
    summary = {
        "input_dir": str(input_path),
        "fasta_path": str(fasta_file),
        "output_dir": str(output_path),
        "model_name": encoder.model_name,
        "requested_model_key": model_key,
        "model_key": encoder.model_key,
        "base_embedding_dim": int(base_embedding_dim),
        "embedding_dim": int(embedding_dim),
        "window_size": effective_window_size,
        "max_intervals_per_file": effective_max_intervals,
        "batch_size": effective_batch_size,
        "peak_mode": peak_mode_norm,
        "input_kind_selected": selected_input_kind,
        "feature_enhancer_name": enhancer_name or None,
        "feature_enhancer_dir": str(feature_enhancer_dir) if feature_enhancer_dir is not None else None,
        "files_processed": len(files),
        "pt_only": bool(pt_only),
        "status_counts": status_counts,
        "embeddings_parquet": str(emb_parquet) if parquet_ok else None,
        "embeddings_csv": emb_csv_path,
        "embeddings_by_sample_parquet": str(emb_by_sample_parquet) if by_sample_parquet_ok else None,
        "embeddings_by_sample_csv": emb_by_sample_csv_path,
        "cfdna_features_dir": feature_store_dir_path if feature_store_ok else None,
        "cfdna_features_index_json": feature_store_index_path,
        "sample_id_to_row_json": sample_index_json_path,
        "metadata_csv": meta_csv_path,
        "preview_samples_printed": len(preview_rows),
    }
    _emit_progress(
        progress_callback,
        "done",
        stage="done",
        message="cfDNA foundation encoding finished.",
        summary=summary,
        status_counts=status_counts,
    )

    if verbose:
        if preview_rows:
            print("[PREVIEW] First encoded samples (truncated):")
            for idx, item in enumerate(preview_rows, start=1):
                head_str = np.array2string(
                    item["embedding_head"],
                    precision=4,
                    separator=", ",
                    max_line_width=240,
                )
                print(
                    f"[PREVIEW] #{idx} sample_id={item['sample_id']} "
                    f"status={item['status']} intervals={item['num_intervals_used']} "
                    f"emb_size={item['embedding_dim']} head={head_str}"
                )
        print("[DONE] Encoding complete.")
        print(f"[DONE] files_processed: {summary['files_processed']}")
        print(f"[DONE] status_counts: {summary['status_counts']}")
        if summary["pt_only"]:
            print("[DONE] pt_only=True")
        if summary["embeddings_parquet"]:
            print(f"[DONE] embeddings_parquet: {summary['embeddings_parquet']}")
        if summary["embeddings_csv"]:
            print(f"[DONE] embeddings_csv: {summary['embeddings_csv']}")
        if summary["embeddings_by_sample_parquet"]:
            print(f"[DONE] embeddings_by_sample_parquet: {summary['embeddings_by_sample_parquet']}")
        if summary["embeddings_by_sample_csv"]:
            print(f"[DONE] embeddings_by_sample_csv: {summary['embeddings_by_sample_csv']}")
        if summary["cfdna_features_dir"]:
            print(f"[DONE] cfdna_features_dir: {summary['cfdna_features_dir']}")
        if summary["cfdna_features_index_json"]:
            print(f"[DONE] cfdna_features_index_json: {summary['cfdna_features_index_json']}")
        if summary["sample_id_to_row_json"]:
            print(f"[DONE] sample_id_to_row_json: {summary['sample_id_to_row_json']}")
        if summary["metadata_csv"]:
            print(f"[DONE] metadata_csv: {summary['metadata_csv']}")

    return summary

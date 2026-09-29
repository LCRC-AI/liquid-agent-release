from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import torch

from liquidbiopsy_agent.utils.device import resolve_torch_device
from liquidbiopsy_agent.utils.storage import get_models_root, resolve_data_path

from .extractors import BloodFoundationExtractor, ResidualFeatureAdapter
from .feature_store import (
    ensure_feature_store_dir,
    feature_payload_path,
    load_feature_payload_file,
    load_feature_payload_if_valid,
    load_feature_store_index,
    remove_legacy_pack_file,
    resolve_feature_store_dir,
    write_feature_payload,
    write_feature_store_index,
)


SELF_TRAINED_BLOOD_MODELS_DIRNAME = "_pathology_enhanced_blood_encoders"
ENHANCER_BUNDLE_FILENAME = "_adapter_bundle.pt"
ENHANCER_METADATA_FILENAME = "_adapter_metadata.json"
ENHANCER_SUMMARY_FILENAME = "_summary.json"
ENHANCER_CHECKPOINT_FILENAME = "best_model.pt"


def _safe_token(value: object) -> str:
    text = str(value).strip()
    if not text:
        return "unknown"
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", text)


def _private_name(name: str) -> str:
    safe = _safe_token(name)
    if not safe.startswith("_"):
        safe = f"_{safe}"
    return safe


def _extract_feature_vector(value: Any) -> np.ndarray:
    if isinstance(value, Mapping):
        for key in ("feature", "embedding", "vector", "tensor"):
            if key in value:
                value = value[key]
                break
    if isinstance(value, torch.Tensor):
        arr = value.detach().cpu().numpy()
    else:
        arr = np.asarray(value)
    arr = np.asarray(arr, dtype=np.float32).reshape(-1)
    if arr.ndim != 1 or int(arr.shape[0]) == 0:
        raise ValueError(f"Expected 1D blood feature vector, got shape={arr.shape}")
    return arr


def _payload_encoder_keys(payload: Mapping[str, Any]) -> list[str]:
    keys = []
    for key in ("resolved_model_key", "encoder", "requested_model_key", "base_encoder_key"):
        value = str(payload.get(key, "")).strip()
        if value and value not in keys:
            keys.append(value)
    return keys


def _feature_store_kind(payload: Mapping[str, Any]) -> str:
    return str(payload.get("feature_store_kind", "")).strip()


def _signal_name(payload: Mapping[str, Any]) -> str:
    signal = str(payload.get("signal", "")).strip()
    if signal:
        return signal
    kind = _feature_store_kind(payload)
    if kind.startswith("cfdna"):
        return "cfdna"
    return ""


def _peak_mode(payload: Mapping[str, Any]) -> str:
    return str(payload.get("peak_mode", "")).strip()


def _load_first_payload(store_dir: Path) -> tuple[str, Mapping[str, Any] | Any]:
    index = load_feature_store_index(store_dir)
    first_feature_id = sorted(index.keys())[0]
    payload = load_feature_payload_file(store_dir / index[first_feature_id])
    return str(first_feature_id), payload


def inspect_blood_feature_store_metadata(store_dir: str | Path) -> dict[str, Any]:
    resolved = resolve_feature_store_dir(
        store_dir,
        path_kind="blood feature store directory",
        must_exist=True,
    )
    sample_id, payload = _load_first_payload(resolved)
    payload_map = payload if isinstance(payload, Mapping) else {}
    vector = _extract_feature_vector(payload)
    encoder_keys = _payload_encoder_keys(payload_map)
    return {
        "sample_id_example": sample_id,
        "feature_dim": int(vector.shape[0]),
        "feature_store_kind": _feature_store_kind(payload_map),
        "signal": _signal_name(payload_map),
        "peak_mode": _peak_mode(payload_map),
        "base_encoder_keys": encoder_keys,
        "primary_base_encoder_key": encoder_keys[0] if encoder_keys else "",
        "store_dir": str(resolved),
    }


def inspect_tissue_feature_store_metadata(
    store_dir: str | Path,
    *,
    feature_mode: str,
) -> dict[str, Any]:
    resolved = resolve_feature_store_dir(
        store_dir,
        path_kind="tissue feature store directory",
        must_exist=True,
    )
    slide_id, payload = _load_first_payload(resolved)
    payload_map = payload if isinstance(payload, Mapping) else {}
    meta = {
        "slide_id_example": slide_id,
        "feature_store_kind": _feature_store_kind(payload_map),
        "feature_mode": str(feature_mode).strip().lower(),
        "store_dir": str(resolved),
    }
    feature_mode_norm = meta["feature_mode"]
    if feature_mode_norm == "slide":
        meta["tissue_encoder_name"] = str(payload_map.get("slide_encoder_name", "")).strip()
        meta["tissue_mode_name"] = str(payload_map.get("slide_mode_name", "")).strip()
        meta["descriptor"] = (
            f"slide_{_safe_token(meta['tissue_encoder_name'])}_{_safe_token(meta['tissue_mode_name'])}"
        )
    else:
        meta["tissue_encoder_name"] = str(payload_map.get("tile_encoder_name", "")).strip()
        meta["tissue_selection_method"] = str(payload_map.get("method", "")).strip()
        meta["descriptor"] = (
            f"tile_{_safe_token(meta['tissue_selection_method'])}_{_safe_token(meta['tissue_encoder_name'])}"
        )
    return meta


def build_default_enhancer_name(
    *,
    base_blood_encoder_key: str,
    tissue_descriptor: str,
    label_column: str,
) -> str:
    return _private_name(
        f"{_safe_token(base_blood_encoder_key)}__enhanced_by_{_safe_token(tissue_descriptor)}__label_{_safe_token(label_column)}"
    )


def resolve_pathology_enhanced_blood_encoder_dir(
    path_value: str | Path,
    *,
    must_exist: bool = True,
) -> Path:
    raw = Path(path_value).expanduser()
    candidates: list[Path] = []
    if raw.is_absolute():
        candidates.append(raw)
    else:
        if len(raw.parts) == 1:
            candidates.append(get_models_root(must_exist=False) / SELF_TRAINED_BLOOD_MODELS_DIRNAME / raw)
        candidates.append(resolve_data_path(raw, path_kind="pathology-enhanced blood encoder dir", must_exist=False))

    for cand in candidates:
        if cand.exists():
            return cand.resolve()
    if must_exist:
        candidate_str = ", ".join(str(c.resolve()) for c in candidates)
        raise FileNotFoundError(
            f"Pathology-enhanced blood encoder dir not found. Checked: {candidate_str}"
        )
    return candidates[0].resolve()


def export_pathology_enhanced_blood_encoder(
    *,
    adapter: torch.nn.Module,
    adapter_architecture: Mapping[str, Any],
    blood_feature_dir: str | Path,
    tissue_feature_dir: str | Path,
    feature_mode: str,
    label_column: str,
    models_root: str | Path | None = None,
    export_name: str | None = None,
    projection_head: torch.nn.Module | None = None,
    projection_head_config: Mapping[str, Any] | None = None,
    best_checkpoint_path: str | Path | None = None,
    extra_metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    blood_meta = inspect_blood_feature_store_metadata(blood_feature_dir)
    tissue_meta = inspect_tissue_feature_store_metadata(tissue_feature_dir, feature_mode=feature_mode)

    base_blood_encoder_key = blood_meta["primary_base_encoder_key"] or "blood"
    auto_name = build_default_enhancer_name(
        base_blood_encoder_key=base_blood_encoder_key,
        tissue_descriptor=tissue_meta["descriptor"],
        label_column=label_column,
    )
    enhancer_name = _private_name(export_name or auto_name)

    if models_root is None or str(models_root).strip() in {"", "models"}:
        model_root = get_models_root(must_exist=False)
    else:
        model_root = resolve_data_path(models_root, path_kind="models root", must_exist=False)
    export_dir = model_root / SELF_TRAINED_BLOOD_MODELS_DIRNAME / enhancer_name
    export_dir.mkdir(parents=True, exist_ok=True)

    metadata = {
        "enhancer_name": enhancer_name,
        "enhancer_kind": "pathology_contrastive_blood_adapter",
        "feature_mode": str(feature_mode).strip().lower(),
        "label_column": str(label_column).strip(),
        "base_blood_input_dim": int(adapter_architecture.get("input_dim", 0)),
        "enhanced_blood_output_dim": int(adapter_architecture.get("output_dim", 0)),
        "base_blood_encoder_keys": list(blood_meta.get("base_encoder_keys", [])),
        "base_blood_encoder_key": str(base_blood_encoder_key),
        "base_blood_feature_store_kind": str(blood_meta.get("feature_store_kind", "")).strip(),
        "base_blood_signal": str(blood_meta.get("signal", "")).strip(),
        "base_blood_peak_mode": str(blood_meta.get("peak_mode", "")).strip(),
        "blood_feature_dir": str(blood_meta.get("store_dir", "")),
        "tissue_feature_dir": str(tissue_meta.get("store_dir", "")),
        "tissue_feature_store_kind": str(tissue_meta.get("feature_store_kind", "")).strip(),
        "tissue_encoder_name": str(tissue_meta.get("tissue_encoder_name", "")).strip(),
        "tissue_mode_name": str(tissue_meta.get("tissue_mode_name", "")).strip(),
        "tissue_selection_method": str(tissue_meta.get("tissue_selection_method", "")).strip(),
        "tissue_descriptor": str(tissue_meta.get("descriptor", "")).strip(),
    }
    if extra_metadata:
        metadata.update(dict(extra_metadata))

    checkpoint_copy_path: Path | None = None
    resolved_checkpoint_path: Path | None = None
    if best_checkpoint_path is not None:
        resolved_checkpoint_path = resolve_data_path(
            best_checkpoint_path,
            path_kind="feature-contrastive best checkpoint",
            must_exist=True,
        )
        checkpoint_copy_path = export_dir / ENHANCER_CHECKPOINT_FILENAME
        shutil.copy2(resolved_checkpoint_path, checkpoint_copy_path)
        metadata["source_best_checkpoint_path"] = str(resolved_checkpoint_path)
        metadata["exported_best_checkpoint_path"] = str(checkpoint_copy_path)

    bundle = {
        "format_version": 1,
        "adapter_architecture": dict(adapter_architecture),
        "adapter_state_dict": {k: v.detach().cpu() for k, v in adapter.state_dict().items()},
        "projection_head_state_dict": (
            {k: v.detach().cpu() for k, v in projection_head.state_dict().items()}
            if projection_head is not None
            else None
        ),
        "projection_head_config": dict(projection_head_config or {}),
        "metadata": metadata,
    }

    bundle_path = export_dir / ENHANCER_BUNDLE_FILENAME
    metadata_path = export_dir / ENHANCER_METADATA_FILENAME
    summary_path = export_dir / ENHANCER_SUMMARY_FILENAME
    torch.save(bundle, bundle_path)
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = {
        "enhancer_name": enhancer_name,
        "export_dir": str(export_dir),
        "bundle_path": str(bundle_path),
        "metadata_path": str(metadata_path),
        "feature_mode": metadata["feature_mode"],
        "base_blood_encoder_key": metadata["base_blood_encoder_key"],
        "tissue_descriptor": metadata["tissue_descriptor"],
    }
    if resolved_checkpoint_path is not None and checkpoint_copy_path is not None:
        summary["source_checkpoint_path"] = str(resolved_checkpoint_path)
        summary["exported_checkpoint_path"] = str(checkpoint_copy_path)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def load_pathology_enhanced_blood_encoder(
    enhancer_dir: str | Path,
    *,
    device: str = "cpu",
) -> tuple[torch.nn.Module, dict[str, Any], dict[str, Any]]:
    resolved_dir = resolve_pathology_enhanced_blood_encoder_dir(enhancer_dir, must_exist=True)
    bundle_path = resolved_dir / ENHANCER_BUNDLE_FILENAME
    if not bundle_path.exists():
        raise FileNotFoundError(f"Enhancer bundle not found: {bundle_path}")

    bundle = torch.load(bundle_path, map_location="cpu", weights_only=False)
    architecture = dict(bundle.get("adapter_architecture", {}))
    adapter_type = str(architecture.get("adapter_type", "residual_mlp")).strip().lower()
    input_dim = int(architecture.get("input_dim", 0))
    hidden_dims = [int(x) for x in architecture.get("hidden_dims", [])]
    dropout = float(architecture.get("dropout", 0.0))

    if adapter_type == "residual_mlp":
        model = ResidualFeatureAdapter(
            input_dim=input_dim,
            hidden_dims=hidden_dims,
            dropout=dropout,
            use_layer_norm=bool(architecture.get("use_layer_norm", True)),
            residual_scale=float(architecture.get("residual_scale", 1.0)),
            freeze=False,
        )
    elif adapter_type == "mlp":
        model = BloodFoundationExtractor(
            input_dim=input_dim,
            hidden_dims=hidden_dims,
            output_dim=None,
            dropout=dropout,
            freeze=False,
        )
    else:
        raise ValueError(f"Unsupported adapter_type in enhancer bundle: {adapter_type}")

    model.load_state_dict(bundle["adapter_state_dict"])
    model.to(resolve_torch_device(device))
    model.eval()
    metadata = dict(bundle.get("metadata", {}))
    metadata.setdefault("enhancer_name", resolved_dir.name)
    metadata.setdefault("enhancer_dir", str(resolved_dir))
    return model, metadata, bundle


def validate_blood_enhancer_match(
    enhancer_metadata: Mapping[str, Any],
    *,
    base_feature_dim: int,
    base_encoder_key: str | None = None,
    feature_store_kind: str | None = None,
    signal: str | None = None,
    peak_mode: str | None = None,
    context: str = "blood feature",
) -> None:
    expected_dim = int(enhancer_metadata.get("base_blood_input_dim", 0))
    if expected_dim > 0 and int(base_feature_dim) != expected_dim:
        raise ValueError(
            f"{context} dim mismatch with enhancer '{enhancer_metadata.get('enhancer_name', '')}': "
            f"expected input_dim={expected_dim}, got {int(base_feature_dim)}."
        )

    expected_keys = [str(x).strip().lower() for x in enhancer_metadata.get("base_blood_encoder_keys", []) if str(x).strip()]
    actual_key = str(base_encoder_key or "").strip().lower()
    if expected_keys:
        if not actual_key:
            raise ValueError(
                f"{context} is missing base encoder metadata, but enhancer "
                f"'{enhancer_metadata.get('enhancer_name', '')}' expects one of {expected_keys}."
            )
        if actual_key not in expected_keys:
            raise ValueError(
                f"{context} base encoder mismatch for enhancer '{enhancer_metadata.get('enhancer_name', '')}': "
                f"expected one of {expected_keys}, got '{actual_key}'."
            )

    expected_kind = str(enhancer_metadata.get("base_blood_feature_store_kind", "")).strip().lower()
    actual_kind = str(feature_store_kind or "").strip().lower()
    if expected_kind and actual_kind and expected_kind != actual_kind:
        raise ValueError(
            f"{context} feature_store_kind mismatch for enhancer '{enhancer_metadata.get('enhancer_name', '')}': "
            f"expected '{expected_kind}', got '{actual_kind}'."
        )

    expected_signal = str(enhancer_metadata.get("base_blood_signal", "")).strip().lower()
    actual_signal = str(signal or "").strip().lower()
    if expected_signal and actual_signal and expected_signal != actual_signal:
        raise ValueError(
            f"{context} signal mismatch for enhancer '{enhancer_metadata.get('enhancer_name', '')}': "
            f"expected '{expected_signal}', got '{actual_signal}'."
        )

    expected_peak_mode = str(enhancer_metadata.get("base_blood_peak_mode", "")).strip().lower()
    actual_peak_mode = str(peak_mode or "").strip().lower()
    if expected_peak_mode and actual_peak_mode and expected_peak_mode != actual_peak_mode:
        raise ValueError(
            f"{context} peak_mode mismatch for enhancer '{enhancer_metadata.get('enhancer_name', '')}': "
            f"expected '{expected_peak_mode}', got '{actual_peak_mode}'."
        )


def transform_blood_feature_vector(
    feature_vector: np.ndarray | torch.Tensor | list[float],
    *,
    enhancer_model: torch.nn.Module,
    enhancer_metadata: Mapping[str, Any],
    device: str = "cpu",
    base_encoder_key: str | None = None,
    feature_store_kind: str | None = None,
    signal: str | None = None,
    peak_mode: str | None = None,
    context: str = "blood feature",
) -> np.ndarray:
    arr = _extract_feature_vector(feature_vector)
    validate_blood_enhancer_match(
        enhancer_metadata,
        base_feature_dim=int(arr.shape[0]),
        base_encoder_key=base_encoder_key,
        feature_store_kind=feature_store_kind,
        signal=signal,
        peak_mode=peak_mode,
        context=context,
    )
    resolved_device = resolve_torch_device(device)
    with torch.inference_mode():
        x = torch.from_numpy(arr.astype(np.float32, copy=False)).unsqueeze(0).to(resolved_device)
        out = enhancer_model(x)
    return out.squeeze(0).detach().cpu().numpy().astype(np.float32, copy=False)


def _is_resumable_enhanced_payload(payload: Any, *, enhancer_name: str) -> bool:
    if not isinstance(payload, Mapping):
        return False
    if str(payload.get("sample_id", payload.get("blood_sample_id", ""))).strip() == "":
        return False
    if str(payload.get("enhancer_name", "")).strip() != str(enhancer_name).strip():
        return False
    try:
        _extract_feature_vector(payload)
    except Exception:
        return False
    return True


def apply_pathology_enhanced_encoder_to_feature_store(
    *,
    input_features_dir: str | Path,
    enhancer_dir: str | Path,
    output_dir: str | Path | None = None,
    device: str = "cpu",
    verbose: bool = True,
) -> dict[str, Any]:
    source_dir = resolve_feature_store_dir(
        input_features_dir,
        path_kind="input blood feature store",
        must_exist=True,
    )
    enhancer_model, enhancer_metadata, _ = load_pathology_enhanced_blood_encoder(
        enhancer_dir,
        device=device,
    )
    enhancer_name = str(enhancer_metadata.get("enhancer_name", "enhanced")).strip() or "enhanced"
    default_output_dir = source_dir.parent / f"{source_dir.name}__enhanced-{_safe_token(enhancer_name)}"
    target_dir = ensure_feature_store_dir(
        resolve_feature_store_dir(
            output_dir or default_output_dir,
            path_kind="enhanced blood feature store output dir",
            must_exist=False,
        )
    )
    remove_legacy_pack_file(target_dir)

    index = load_feature_store_index(source_dir)
    feature_index: dict[str, str] = {}
    samples_written = 0
    samples_skipped_existing = 0

    for feature_id, file_name in sorted(index.items()):
        existing_payload = load_feature_payload_if_valid(
            target_dir,
            feature_id=str(feature_id),
            validator=lambda x: _is_resumable_enhanced_payload(x, enhancer_name=enhancer_name),
        )
        if existing_payload is not None:
            feature_index[str(feature_id)] = feature_payload_path(target_dir, feature_id=str(feature_id)).name
            samples_skipped_existing += 1
            if verbose:
                print(f"[RESUME] Skip existing enhanced sample_id={feature_id}")
            continue

        payload = load_feature_payload_file(source_dir / file_name)
        payload_map = dict(payload) if isinstance(payload, Mapping) else {}
        base_vec = _extract_feature_vector(payload)
        actual_encoder_keys = _payload_encoder_keys(payload_map)
        enhanced_vec = transform_blood_feature_vector(
            base_vec,
            enhancer_model=enhancer_model,
            enhancer_metadata=enhancer_metadata,
            device=device,
            base_encoder_key=actual_encoder_keys[0] if actual_encoder_keys else None,
            feature_store_kind=_feature_store_kind(payload_map) or None,
            signal=_signal_name(payload_map) or None,
            peak_mode=_peak_mode(payload_map) or None,
            context=f"sample_id={feature_id}",
        )

        out_payload = dict(payload_map)
        out_payload["sample_id"] = str(payload_map.get("sample_id", feature_id))
        out_payload["feature"] = torch.from_numpy(enhanced_vec.astype(np.float32, copy=False))
        out_payload["enhancer_name"] = enhancer_name
        out_payload["enhancer_dir"] = str(resolve_pathology_enhanced_blood_encoder_dir(enhancer_dir, must_exist=True))
        out_payload["base_feature_store_kind"] = _feature_store_kind(payload_map)
        out_payload["base_encoder_key"] = actual_encoder_keys[0] if actual_encoder_keys else ""
        out_payload["effective_encoder_key"] = (
            f"{actual_encoder_keys[0]}+{enhancer_name}" if actual_encoder_keys else enhancer_name
        )
        out_payload["enhanced_feature_dim"] = int(enhanced_vec.shape[0])
        out_payload["enhancement_method"] = "pathology_contrastive_blood_adapter"
        kind = _feature_store_kind(payload_map)
        if kind == "cfdna":
            out_payload["feature_store_kind"] = "cfdna_enhanced"
        elif kind:
            out_payload["feature_store_kind"] = f"{kind}_enhanced"
        else:
            out_payload["feature_store_kind"] = "blood_feature_enhanced"

        feature_index[str(feature_id)] = write_feature_payload(
            target_dir,
            feature_id=str(feature_id),
            payload=out_payload,
        )
        samples_written += 1

    write_feature_store_index(target_dir, index=feature_index)
    summary = {
        "input_features_dir": str(source_dir),
        "enhancer_dir": str(resolve_pathology_enhanced_blood_encoder_dir(enhancer_dir, must_exist=True)),
        "output_dir": str(target_dir),
        "enhancer_name": enhancer_name,
        "samples_total": int(len(index)),
        "samples_written": int(samples_written),
        "samples_skipped_existing": int(samples_skipped_existing),
        "enhanced_feature_dim": int(enhancer_metadata.get("enhanced_blood_output_dim", 0)),
    }
    (target_dir / ENHANCER_SUMMARY_FILENAME).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return summary

from __future__ import annotations

import importlib
import json
import os
import pickle
import platform
import re
import shutil
import subprocess
import sys
import warnings
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import pandas as pd
import torch
from torch.utils.data import DataLoader, Dataset
from tqdm import tqdm

from liquidbiopsy_agent.utils.device import resolve_torch_device
from liquidbiopsy_agent.utils.storage import get_models_root, resolve_data_path
from .feature_store import (
    ensure_feature_store_dir,
    feature_payload_path,
    load_feature_payload_file,
    load_feature_payload_if_valid,
    load_feature_store_index,
    remove_legacy_pack_file,
    write_feature_payload,
    write_feature_store_index,
)

TRIDENT_REPO_URL = "https://github.com/mahmoodlab/TRIDENT.git"
TANGLE_REPO_URL = "https://github.com/mahmoodlab/TANGLE.git"
UNI_V2_REPO_ID = "MahmoodLab/UNI2-h"
UNI_V2_CKPT_FILENAME = "pytorch_model.bin"
TANGLE_PRETRAINED_DRIVE_URL = "https://drive.google.com/drive/folders/1IKEuRULUz-Uvb8ZL8vvYw0Z49aD_Qp_4"


def _run_command(cmd: Sequence[str], *, cwd: Path | None = None) -> None:
    env = os.environ.copy()
    # Reduce AppleDouble metadata files creation on mounted volumes.
    env.setdefault("COPYFILE_DISABLE", "1")
    subprocess.run(list(cmd), check=True, cwd=str(cwd) if cwd is not None else None, env=env)


def _cleanup_appledouble_files(root_dir: Path) -> None:
    if not root_dir.exists():
        return
    for p in root_dir.rglob("._*"):
        if p.is_file():
            try:
                p.unlink()
            except OSError:
                pass


def _remove_tree(root_dir: Path) -> None:
    if not root_dir.exists():
        return
    if root_dir.is_file() or root_dir.is_symlink():
        try:
            root_dir.unlink()
        except OSError:
            pass
        return
    shutil.rmtree(root_dir, ignore_errors=True)


def _remove_path_if_exists(path_value: str | Path | None) -> None:
    if path_value is None:
        return
    path = Path(path_value)
    if not path.exists():
        return
    _remove_tree(path)


def _cleanup_stale_lock_files(root_dir: Path) -> int:
    if not root_dir.exists():
        return 0
    removed = 0
    for lock_path in root_dir.rglob("*.lock"):
        if not lock_path.is_file():
            continue
        try:
            lock_path.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def _resolve_models_root(models_root: str | Path | None) -> Path:
    if models_root is None:
        root = get_models_root(must_exist=False)
    else:
        root = resolve_data_path(models_root, path_kind="models root", must_exist=False)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _resolve_repo_dir(path_value: str | Path | None, default_dir: Path) -> Path:
    if path_value is None:
        target = default_dir
    else:
        target = Path(path_value).expanduser().resolve()
    return target


def _ensure_git_repo(repo_dir: Path, repo_url: str, *, update: bool = False) -> Path:
    if (repo_dir / ".git").exists():
        _cleanup_appledouble_files(repo_dir)
        if update:
            _run_command(["git", "-C", str(repo_dir), "fetch", "--all", "--tags", "--prune"])
            _run_command(["git", "-C", str(repo_dir), "pull", "--ff-only"])
        _cleanup_appledouble_files(repo_dir / ".git")
        return repo_dir

    repo_dir.parent.mkdir(parents=True, exist_ok=True)
    _run_command(["git", "clone", "--depth", "1", repo_url, str(repo_dir)])
    _cleanup_appledouble_files(repo_dir / ".git")
    return repo_dir


def _prepend_sys_path(path: Path) -> None:
    path_str = str(path)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)


def ensure_wsi_repositories(
    *,
    models_root: str | Path | None = None,
    trident_repo_dir: str | Path | None = None,
    tangle_repo_dir: str | Path | None = None,
    update_repos: bool = False,
    require_trident: bool = True,
    require_tangle: bool = True,
) -> dict[str, Path]:
    root = _resolve_models_root(models_root)
    third_party_root = root / "third_party"

    out: dict[str, Path] = {
        "models_root": root,
    }
    if require_trident:
        trident_dir = _resolve_repo_dir(trident_repo_dir, third_party_root / "TRIDENT")
        trident_dir = _ensure_git_repo(trident_dir, TRIDENT_REPO_URL, update=update_repos)
        out["trident_repo_dir"] = trident_dir
    if require_tangle:
        tangle_dir = _resolve_repo_dir(tangle_repo_dir, third_party_root / "TANGLE")
        tangle_dir = _ensure_git_repo(tangle_dir, TANGLE_REPO_URL, update=update_repos)
        out["tangle_repo_dir"] = tangle_dir
    return out


def ensure_uni_v2_checkpoint(
    *,
    models_root: str | Path | None = None,
    checkpoint_path: str | Path | None = None,
    allow_download: bool = True,
    hf_token: str | None = None,
) -> Path:
    if checkpoint_path is not None:
        ckpt = Path(checkpoint_path).expanduser().resolve()
        if not ckpt.exists():
            raise FileNotFoundError(f"UNI-V2 checkpoint not found: {ckpt}")
        return ckpt

    root = _resolve_models_root(models_root)
    target_dir = root / "uni_v2"
    target_dir.mkdir(parents=True, exist_ok=True)
    ckpt = target_dir / UNI_V2_CKPT_FILENAME
    if ckpt.exists():
        return ckpt

    if not allow_download:
        raise FileNotFoundError(
            f"UNI-V2 checkpoint missing at {ckpt}. Enable download or pass --uni_v2_ckpt_path."
        )

    token = hf_token or os.getenv("HUGGINGFACE_HUB_TOKEN") or os.getenv("HF_TOKEN")
    try:
        from huggingface_hub import hf_hub_download

        downloaded = hf_hub_download(
            repo_id=UNI_V2_REPO_ID,
            filename=UNI_V2_CKPT_FILENAME,
            local_dir=str(target_dir),
            token=token,
        )
    except Exception as exc:  # pragma: no cover
        raise RuntimeError(
            "Failed to download UNI-V2 checkpoint from Hugging Face. "
            "Ensure you accepted model access terms and configured a valid token if required."
        ) from exc

    return Path(downloaded).expanduser().resolve()


def _discover_tangle_checkpoints(root_dir: Path) -> list[Path]:
    if not root_dir.exists():
        return []
    candidates: list[Path] = []
    for model_pt in root_dir.rglob("model.pt"):
        cfg = model_pt.parent / "config.json"
        if cfg.exists():
            candidates.append(model_pt.parent.resolve())
    return sorted(set(candidates))


def _select_tangle_checkpoint(
    candidates: Sequence[Path],
    *,
    preferred_keyword: str | None,
) -> Path:
    if not candidates:
        raise FileNotFoundError("No TANGLE checkpoint directories with model.pt + config.json were found.")

    if preferred_keyword:
        needle = preferred_keyword.lower()
        filtered = [p for p in candidates if needle in str(p).lower()]
        if filtered:
            return sorted(filtered)[0]

    brca_like = [p for p in candidates if "brca" in str(p).lower()]
    if brca_like:
        return sorted(brca_like)[0]

    return sorted(candidates)[0]


def ensure_tangle_checkpoint(
    *,
    models_root: str | Path | None = None,
    checkpoint_dir: str | Path | None = None,
    pretrained_root_dir: str | Path | None = None,
    allow_download: bool = True,
    drive_folder_url: str = TANGLE_PRETRAINED_DRIVE_URL,
    preferred_keyword: str | None = "tangle_brca",
) -> Path:
    if checkpoint_dir is not None:
        target = Path(checkpoint_dir).expanduser().resolve()
        if not (target / "model.pt").exists() or not (target / "config.json").exists():
            raise FileNotFoundError(
                f"Invalid TANGLE checkpoint dir: {target}. Expected model.pt and config.json."
            )
        return target

    root = _resolve_models_root(models_root)
    if pretrained_root_dir is None:
        pretrained_root = root / "tangle_pretrained"
    else:
        pretrained_root = Path(pretrained_root_dir).expanduser().resolve()
    pretrained_root.mkdir(parents=True, exist_ok=True)

    candidates = _discover_tangle_checkpoints(pretrained_root)
    if not candidates and allow_download:
        try:
            import gdown

            gdown.download_folder(url=drive_folder_url, output=str(pretrained_root), quiet=False, remaining_ok=True)
        except Exception:
            # Some folders may fail while enough checkpoints are already downloaded.
            pass
        candidates = _discover_tangle_checkpoints(pretrained_root)
        if not candidates:
            raise RuntimeError(
                "Failed to download TANGLE pretrained checkpoints from Google Drive. "
                "Please pass --tangle_checkpoint_dir manually."
            )

    return _select_tangle_checkpoint(candidates, preferred_keyword=preferred_keyword)


def _import_trident_modules(trident_repo_dir: Path):
    _prepend_sys_path(trident_repo_dir)
    trident = importlib.import_module("trident")
    seg_load = importlib.import_module("trident.segmentation_models.load")
    patch_load = importlib.import_module("trident.patch_encoder_models.load")
    return trident, seg_load, patch_load


def _to_data_path(path_value: str | Path, *, path_kind: str, must_exist: bool) -> Path:
    return resolve_data_path(path_value, path_kind=path_kind, must_exist=must_exist)


def _safe_path_token(value: Any) -> str:
    token = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(value).strip())
    token = token.strip("-")
    return token or "default"


def _float_token(value: float, *, force_decimal: bool = False) -> str:
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    if text == "":
        text = "0"
    if force_decimal and "." not in text:
        text = f"{text}.0"
    return text


def _build_trident_tiling_token(
    *,
    mag: float,
    patch_size: int,
    overlap: int,
    min_tissue_proportion: float,
) -> str:
    token = f"{_float_token(mag, force_decimal=True)}x_{int(patch_size)}px_{int(overlap)}px_overlap"
    if float(min_tissue_proportion) > 0.0:
        token = f"{token}__min-tissue-{_float_token(min_tissue_proportion)}"
    return token


def _build_trident_preprocess_dir(
    *,
    slides_path: Path,
    reader_type: str,
    segmenter: str,
    seg_conf_thresh: float,
    remove_holes: bool,
    remove_artifacts: bool,
    remove_penmarks: bool,
) -> Path:
    dataset_root = slides_path.parent
    preprocess_name = "__".join(
        (
            f"reader-{_safe_path_token(reader_type)}",
            f"segmenter-{_safe_path_token(segmenter)}",
            f"segconf-{_float_token(seg_conf_thresh)}",
            f"holes-{'removed' if remove_holes else 'kept'}",
            f"artifacts-{'on' if remove_artifacts else 'off'}",
            f"penmarks-{'on' if remove_penmarks else 'off'}",
        )
    )
    return dataset_root / "trident_preprocessed" / preprocess_name


def _build_patch_feature_store_dir(
    *,
    output_root: Path,
    patch_encoder_name: str,
    tiling_token: str,
) -> Path:
    return output_root / _build_patch_feature_store_name(
        patch_encoder_name=patch_encoder_name,
        tiling_token=tiling_token,
    )


def _build_patch_feature_store_name(
    *,
    patch_encoder_name: str,
    tiling_token: str,
) -> str:
    return (
        f"wsi_patch_features__encoder-{_safe_path_token(patch_encoder_name)}"
        f"__tiling-{_safe_path_token(tiling_token)}"
    )


def _feature_store_has_pt_payloads(store_dir: Path) -> bool:
    if not store_dir.exists() or not store_dir.is_dir():
        return False
    return any(p.is_file() and p.suffix.lower() == ".pt" for p in store_dir.iterdir())


def _discover_reusable_patch_feature_store(
    *,
    slides_path: Path,
    output_root: Path | None,
    patch_encoder_name: str,
    tiling_token: str,
) -> Path | None:
    dataset_features_root = _to_data_path(
        slides_path.parent / "features",
        path_kind="dataset features root",
        must_exist=False,
    )
    store_name = _build_patch_feature_store_name(
        patch_encoder_name=patch_encoder_name,
        tiling_token=tiling_token,
    )
    candidate_paths: list[Path] = [dataset_features_root / store_name]

    if output_root is not None:
        output_local_store = Path(output_root) / store_name
        if output_local_store not in candidate_paths:
            candidate_paths.append(output_local_store)

        legacy_deep_store = (
            Path(output_root) / "trident_uni_v2" / tiling_token / f"features_{patch_encoder_name}"
        )
        if legacy_deep_store not in candidate_paths:
            candidate_paths.append(legacy_deep_store)

    for candidate in candidate_paths:
        if _feature_store_has_pt_payloads(candidate):
            return candidate

    for candidate in sorted(dataset_features_root.glob(f"*/{store_name}")):
        if _feature_store_has_pt_payloads(candidate):
            return candidate
    return None


def _normalize_custom_wsi_list_csv(
    *,
    custom_list_of_wsis: str | Path | None,
    slides_path: Path,
    job_path: Path,
    fallback_mpp: float | None = None,
) -> tuple[Path | None, Path | None]:
    if custom_list_of_wsis is None:
        return None, None

    raw_path = _to_data_path(
        custom_list_of_wsis,
        path_kind="custom WSI list csv",
        must_exist=True,
    )
    df = pd.read_csv(raw_path, dtype=str)
    if df.empty:
        raise ValueError(f"Custom WSI list csv is empty: {raw_path}")

    slide_paths_by_name = {
        p.name: p
        for p in slides_path.rglob("*")
        if p.is_file() and not p.name.startswith("._")
    }
    file_names = sorted(slide_paths_by_name)
    if "wsi" in df.columns:
        values = df["wsi"].fillna("").astype(str).str.strip().tolist()
    elif "slide_filename" in df.columns:
        values = df["slide_filename"].fillna("").astype(str).str.strip().tolist()
    elif "slide_id" in df.columns:
        values = []
        for slide_id in df["slide_id"].fillna("").astype(str).str.strip().tolist():
            if not slide_id:
                continue
            matches = [name for name in file_names if name.startswith(f"{slide_id}.")]
            if not matches:
                continue
            values.extend(matches)
    else:
        raise ValueError(
            f"Unsupported custom WSI list csv format: {raw_path}. "
            "Expected one of columns: wsi, slide_filename, slide_id."
        )

    cleaned = [v for v in values if v and v in file_names]
    if not cleaned:
        raise ValueError(f"No slide filenames from {raw_path} matched files under {slides_path}")

    ordered_unique = list(dict.fromkeys(cleaned))
    normalized = pd.DataFrame({"wsi": ordered_unique})
    if fallback_mpp is not None:
        try:
            import openslide
        except Exception as exc:  # pragma: no cover
            raise RuntimeError(
                "openslide-python is required to materialize MPP values for the custom WSI list."
            ) from exc

        mpp_values: list[float] = []
        mpp_sources: list[str] = []
        fallback_count = 0
        for file_name in ordered_unique:
            slide_path = slide_paths_by_name[file_name]
            detected_mpp: float | None = None
            detected_from = "embedded_or_objective"
            try:
                slide = openslide.OpenSlide(str(slide_path))
                props = slide.properties
                mpp_x = props.get("openslide.mpp-x") or props.get("aperio.MPP")
                mpp_y = props.get("openslide.mpp-y") or props.get("aperio.MPP")
                if mpp_x is not None and mpp_y is not None:
                    detected_mpp = (float(mpp_x) + float(mpp_y)) / 2.0
                elif mpp_x is not None:
                    detected_mpp = float(mpp_x)
                elif mpp_y is not None:
                    detected_mpp = float(mpp_y)
                else:
                    objective_power = props.get("openslide.objective-power") or props.get("aperio.AppMag")
                    if objective_power is not None:
                        objective_value = float(objective_power)
                        if objective_value > 0:
                            detected_mpp = 10.0 / objective_value
                slide.close()
            except Exception:
                detected_mpp = None

            if detected_mpp is None:
                detected_mpp = float(fallback_mpp)
                fallback_count += 1
                detected_from = "fallback"
            mpp_values.append(round(float(detected_mpp), 6))
            mpp_sources.append(detected_from)

        normalized["mpp"] = mpp_values
        normalized["mpp_source"] = mpp_sources
        if fallback_count:
            warnings.warn(
                f"Applied fallback MPP={fallback_mpp} to {fallback_count} slides from {raw_path.name}.",
                stacklevel=2,
            )
    normalized_path = job_path / "_normalized_custom_wsi_list.csv"
    normalized.to_csv(normalized_path, index=False)
    return normalized_path, normalized_path


def _force_trident_serial_wsi_dataloaders(*, enabled: bool) -> bool:
    if not enabled:
        return False

    zero_workers: Callable[..., int] = lambda *args, **kwargs: 0
    trident_io = importlib.import_module("trident.IO")
    wsi_module = importlib.import_module("trident.wsi_objects.WSI")
    trident_io.get_num_workers = zero_workers
    wsi_module.get_num_workers = zero_workers
    return True


def _prepare_wsi_patch_dataset(*, wsi: Any, coords_path: Path, patch_transforms: Any) -> tuple[dict[str, Any], np.ndarray, Any]:
    trident_io = importlib.import_module("trident.IO")
    read_coords = trident_io.read_coords
    read_coords_legacy = trident_io.read_coords_legacy
    patcher_mod = importlib.import_module("trident.wsi_objects.WSIPatcher")
    dataset_mod = importlib.import_module("trident.wsi_objects.WSIPatcherDataset")

    coords_attrs: dict[str, Any]
    coords_np: np.ndarray
    try:
        coords_attrs, coords = read_coords(str(coords_path))
        patch_size = coords_attrs.get("patch_size", None)
        level0_magnification = coords_attrs.get("level0_magnification", None)
        target_magnification = coords_attrs.get("target_magnification", None)
        if None in (patch_size, level0_magnification, target_magnification):
            raise KeyError("Missing attributes in coords_attrs.")

        patcher = wsi.create_patcher(
            patch_size=patch_size,
            src_mag=level0_magnification,
            dst_mag=target_magnification,
            custom_coords=coords,
            coords_only=False,
            pil=True,
        )
        coords_np = np.asarray(coords, dtype=np.int64)
    except (KeyError, FileNotFoundError, ValueError) as exc:
        warnings.warn(
            f"Cannot read coords using TRIDENT format for '{coords_path.name}' ({exc}). "
            "Trying with CLAM/Fishing-Rod legacy format.",
            stacklevel=2,
        )
        patch_size, patch_level, custom_downsample, coords = read_coords_legacy(str(coords_path))
        patcher = patcher_mod.WSIPatcher.from_legacy_coords_file(
            wsi,
            str(coords_path),
            coords_only=False,
            pil=True,
        )
        coords_np = np.asarray(coords, dtype=np.int64)
        coords_attrs = {
            "patch_size": patch_size,
            "patch_level": patch_level,
            "custom_downsample": custom_downsample,
            "name": wsi.name,
        }

    dataset = dataset_mod.WSIPatcherDataset(patcher, patch_transforms)
    return coords_attrs, coords_np, dataset


def _extract_tcga_slide_id(value: str) -> str:
    text = str(value).strip()
    match = re.match(r"^(TCGA-[A-Z0-9]{2}-[A-Z0-9]{4}-\d{2}[A-Z]-\d{2}-[A-Z0-9]{3})", text)
    return match.group(1) if match else text


def _as_tensor_2d(value: Any, *, dtype: torch.dtype) -> torch.Tensor:
    if isinstance(value, torch.Tensor):
        tensor = value.detach().cpu()
    else:
        tensor = torch.as_tensor(value)
    tensor = tensor.to(dtype=dtype)
    if tensor.ndim != 2:
        raise ValueError(f"Expected 2D tensor, got shape={tuple(tensor.shape)}")
    return tensor


def _build_xyxy_coords(coords_xy: torch.Tensor, *, patch_size: int) -> torch.Tensor:
    coords_xy = coords_xy.to(dtype=torch.int64)
    if coords_xy.ndim != 2 or int(coords_xy.shape[1]) < 2:
        raise ValueError(f"Expected Nx2 coords tensor, got shape={tuple(coords_xy.shape)}")
    x1 = coords_xy[:, 0:1]
    y1 = coords_xy[:, 1:2]
    size = max(0, int(patch_size))
    x2 = x1 + size
    y2 = y1 + size
    return torch.cat((x1, y1, x2, y2), dim=1)


def _validate_patch_feature_payload(payload: Any) -> bool:
    if not isinstance(payload, Mapping):
        return False
    if str(payload.get("slide_id", "")).strip() == "":
        return False
    try:
        tile_features = _as_tensor_2d(payload.get("tile_features"), dtype=torch.float32)
        tile_coords = _as_tensor_2d(payload.get("tile_coords"), dtype=torch.int64)
    except Exception:
        return False
    if int(tile_coords.shape[0]) != int(tile_features.shape[0]):
        return False
    if int(tile_coords.shape[1]) < 2:
        return False
    return True


def _validate_selected_tile_payload(payload: Any) -> bool:
    if not _validate_patch_feature_payload(payload):
        return False
    if not isinstance(payload, Mapping):
        return False
    selected_indices = payload.get("selected_indices")
    selection_scores = payload.get("selection_scores")
    try:
        selected_indices_t = torch.as_tensor(selected_indices).detach().cpu()
        selection_scores_t = torch.as_tensor(selection_scores).detach().cpu()
    except Exception:
        return False
    if selected_indices_t.ndim != 1 or selection_scores_t.ndim != 1:
        return False
    if int(selected_indices_t.shape[0]) != int(selection_scores_t.shape[0]):
        return False
    if int(selected_indices_t.shape[0]) != int(_as_tensor_2d(payload.get("tile_features"), dtype=torch.float32).shape[0]):
        return False
    return True


def _validate_slide_feature_payload(payload: Any) -> bool:
    if not isinstance(payload, Mapping):
        return False
    if str(payload.get("slide_id", "")).strip() == "":
        return False
    feature = payload.get("feature")
    if isinstance(feature, torch.Tensor):
        tensor = feature.detach().cpu()
    else:
        try:
            tensor = torch.as_tensor(feature)
        except Exception:
            return False
    return tensor.ndim == 1 and int(tensor.shape[0]) > 0


def _extract_patch_feature_tensors(payload: Any) -> tuple[torch.Tensor, torch.Tensor]:
    if not _validate_patch_feature_payload(payload):
        raise ValueError("Invalid WSI patch-feature payload.")
    if not isinstance(payload, Mapping):
        raise TypeError(f"Expected mapping payload, got {type(payload).__name__}")
    tile_features = _as_tensor_2d(payload.get("tile_features"), dtype=torch.float32)
    tile_coords = _as_tensor_2d(payload.get("tile_coords"), dtype=torch.int64)
    return tile_features, tile_coords


def _feature_store_entries(store_dir: Path) -> list[tuple[str, Path]]:
    entries: list[tuple[str, Path]] = []
    for feature_id, file_name in sorted(load_feature_store_index(store_dir).items(), key=lambda item: str(item[0])):
        file_path = store_dir / str(file_name)
        if not file_path.exists() or not file_path.is_file():
            continue
        entries.append((str(feature_id), file_path))
    return entries


def _write_json_file(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


def _build_wsi_error_record(
    *,
    stage: str,
    wsi: Any,
    exc: Exception,
    coords_path: Path | None = None,
) -> dict[str, Any]:
    slide_id = str(getattr(wsi, "name", "") or "")
    slide_ext = str(getattr(wsi, "ext", "") or "")
    slide_filename = f"{slide_id}{slide_ext}" if slide_id or slide_ext else None
    tcga_slide_id = _extract_tcga_slide_id(slide_filename) if slide_filename else None
    return {
        "stage": str(stage),
        "slide_id": slide_id or None,
        "tcga_slide_id": tcga_slide_id,
        "slide_filename": slide_filename,
        "coords_path": str(coords_path) if coords_path is not None else None,
        "error_type": type(exc).__name__,
        "error": str(exc),
    }


def _write_patch_feature_extraction_summary(
    *,
    summary_path: Path,
    coords_root: Path,
    coords_dir: str,
    patch_features_dir: Path,
    patch_encoder_name: str,
    skip_errors: bool,
    total_slides: int,
    slides_computed: int,
    slides_skipped_existing: int,
    feature_store_index: Mapping[str, str],
    missing_coords: Sequence[Mapping[str, Any]],
    failed_slides: Sequence[Mapping[str, Any]],
    log_path: Path,
) -> None:
    _write_json_file(
        summary_path,
        {
            "coords_root": str(coords_root),
            "coords_dir": str(coords_dir),
            "patch_features_dir": str(patch_features_dir),
            "patch_encoder_name": str(patch_encoder_name),
            "skip_errors": bool(skip_errors),
            "n_slides_total": int(total_slides),
            "n_slides_with_features": int(len(feature_store_index)),
            "n_slides_computed": int(slides_computed),
            "n_slides_skipped_existing": int(slides_skipped_existing),
            "n_slides_missing_coords": int(len(missing_coords)),
            "n_slides_failed": int(len(failed_slides)),
            "missing_coords_examples": list(missing_coords[:10]),
            "failed_examples": list(failed_slides[:10]),
            "missing_coords_slides": list(missing_coords),
            "failed_slides": list(failed_slides),
            "log_path": str(log_path),
        },
    )


class _PatchFeatureStoreSlideDataset(Dataset[tuple[torch.Tensor, str]]):
    def __init__(self, store_dir: Path):
        self.store_dir = Path(store_dir)
        self.entries = _feature_store_entries(self.store_dir)

    def __len__(self) -> int:
        return len(self.entries)

    def __getitem__(self, index: int) -> tuple[torch.Tensor, str]:
        slide_id, file_path = self.entries[index]
        payload = load_feature_payload_file(file_path)
        tile_features, _ = _extract_patch_feature_tensors(payload)
        return tile_features, slide_id


def _extract_wsi_patch_features_for_single_wsi(
    *,
    wsi: Any,
    coords_path: Path,
    output_store_dir: Path,
    feature_id: str,
    patch_encoder: torch.nn.Module,
    device: str,
    batch_limit: int,
    progress_position: int = 1,
) -> int:
    wsi._lazy_initialize()
    patch_encoder.to(device)
    patch_encoder.eval()
    precision = getattr(patch_encoder, "precision", torch.float32)
    patch_transforms = patch_encoder.eval_transforms

    coords_attrs, _, dataset = _prepare_wsi_patch_dataset(
        wsi=wsi,
        coords_path=coords_path,
        patch_transforms=patch_transforms,
    )
    n_tiles = len(dataset)
    save_dir = ensure_feature_store_dir(output_store_dir)
    patch_size = int(coords_attrs.get("patch_size", 0) or 0)
    slide_filename = f"{wsi.name}{wsi.ext}"

    if n_tiles == 0:
        embedding_dim = int(getattr(patch_encoder, "embedding_dim", 0) or 0)
        write_feature_payload(
            save_dir,
            feature_id=feature_id,
            payload={
                "slide_id": str(feature_id),
                "tcga_slide_id": _extract_tcga_slide_id(slide_filename),
                "slide_filename": slide_filename,
                "tile_features": torch.empty((0, embedding_dim), dtype=torch.float32),
                "tile_coords": torch.empty((0, 4), dtype=torch.int64),
                "n_tiles": 0,
                "tile_feature_dim": embedding_dim,
                "patch_encoder_name": str(getattr(patch_encoder, "enc_name", "")),
                "coords_path": str(coords_path),
                "coords_attrs": dict(coords_attrs),
                "feature_store_kind": "wsi_patch",
            },
        )
        return 0

    loader = DataLoader(
        dataset,
        batch_size=max(1, int(batch_limit)),
        num_workers=0,
        pin_memory=False,
        shuffle=False,
    )

    inner_bar = tqdm(
        total=n_tiles,
        desc=f"Tiles {wsi.name}",
        unit="tile",
        position=progress_position,
        leave=False,
    )

    feature_chunks: list[torch.Tensor] = []
    coord_chunks: list[torch.Tensor] = []
    try:
        for tile_imgs, (xcoords, ycoords) in loader:
            coords_xy = torch.stack((xcoords, ycoords), dim=1).detach().cpu().to(dtype=torch.int64)
            coords_xyxy = _build_xyxy_coords(coords_xy, patch_size=patch_size)
            imgs = tile_imgs.to(device)
            with torch.autocast(
                device_type=str(device).split(":")[0],
                dtype=precision,
                enabled=(precision != torch.float32),
            ):
                batch_features = patch_encoder(imgs)
            feature_chunks.append(batch_features.detach().cpu().to(dtype=torch.float32))
            coord_chunks.append(coords_xyxy)
            inner_bar.update(int(tile_imgs.shape[0]))
    finally:
        inner_bar.close()

    tile_features = torch.cat(feature_chunks, dim=0) if feature_chunks else torch.empty((0, 0), dtype=torch.float32)
    tile_coords = torch.cat(coord_chunks, dim=0) if coord_chunks else torch.empty((0, 4), dtype=torch.int64)
    write_feature_payload(
        save_dir,
        feature_id=feature_id,
        payload={
            "slide_id": str(feature_id),
            "tcga_slide_id": _extract_tcga_slide_id(slide_filename),
            "slide_filename": slide_filename,
            "tile_features": tile_features,
            "tile_coords": tile_coords,
            "n_tiles": int(tile_features.shape[0]),
            "tile_feature_dim": int(tile_features.shape[1]) if tile_features.ndim == 2 else 0,
            "patch_encoder_name": str(getattr(patch_encoder, "enc_name", "")),
            "coords_path": str(coords_path),
            "coords_attrs": dict(coords_attrs),
            "feature_store_kind": "wsi_patch",
        },
    )

    return n_tiles


def _run_patch_feature_extraction_job_with_progress(
    *,
    processor: Any,
    coords_job_path: Path,
    coords_dir: str,
    output_store_dir: Path,
    patch_encoder: torch.nn.Module,
    device: str,
    batch_limit: int,
) -> dict[str, Any]:
    trident_io = importlib.import_module("trident.IO")
    create_lock = trident_io.create_lock
    is_locked = trident_io.is_locked
    remove_lock = trident_io.remove_lock
    update_log = trident_io.update_log

    save_dir = ensure_feature_store_dir(output_store_dir)
    feature_store_index: dict[str, str] = {}

    local_attrs = {
        "coords_root": str(coords_job_path),
        "coords_dir": coords_dir,
        "device": device,
        "saveas": "pt_feature_store",
        "batch_limit": batch_limit,
        "output_store_dir": str(save_dir),
    }
    processor.save_config(
        saveto=str(save_dir / f"_config_patch_features_{patch_encoder.enc_name}.json"),
        local_attrs=local_attrs,
        ignore=["patch_encoder", "loop", "valid_slides", "wsis"],
    )

    log_fp = save_dir / f"_logs_patch_features_{patch_encoder.enc_name}.txt"
    summary_fp = save_dir / f"_summary_patch_features_{patch_encoder.enc_name}.json"
    failed_slides: list[dict[str, Any]] = []
    missing_coords: list[dict[str, Any]] = []
    slides_computed = 0
    slides_skipped_existing = 0
    slide_bar = tqdm(
        processor.wsis,
        desc=f"Extracting patch features from coords in {coords_dir}",
        total=len(processor.wsis),
        position=0,
    )
    for wsi in slide_bar:
        feature_id = str(wsi.name)
        wsi_feats_fp = feature_payload_path(save_dir, feature_id=feature_id)
        existing_payload = load_feature_payload_if_valid(
            save_dir,
            feature_id=feature_id,
            validator=_validate_patch_feature_payload,
        )
        if existing_payload is not None and not is_locked(str(wsi_feats_fp)):
            slide_bar.set_postfix_str(f"Features already extracted for {wsi.name}.")
            update_log(str(log_fp), f"{wsi.name}{wsi.ext}", "Features extracted.")
            feature_store_index[feature_id] = wsi_feats_fp.name
            slides_skipped_existing += 1
            continue

        coords_path = coords_job_path / coords_dir / "patches" / f"{wsi.name}_patches.h5"
        if not coords_path.exists():
            slide_bar.set_postfix_str(f"Coords not found for {wsi.name}.")
            update_log(str(log_fp), f"{wsi.name}{wsi.ext}", "Coords not found.")
            missing_coords.append(
                {
                    "stage": "patch_feature_extraction",
                    "slide_id": str(wsi.name),
                    "tcga_slide_id": _extract_tcga_slide_id(f"{wsi.name}{wsi.ext}"),
                    "slide_filename": f"{wsi.name}{wsi.ext}",
                    "coords_path": str(coords_path),
                    "error_type": "MissingCoords",
                    "error": "Patch coordinate file not found.",
                }
            )
            _write_patch_feature_extraction_summary(
                summary_path=summary_fp,
                coords_root=coords_job_path,
                coords_dir=coords_dir,
                patch_features_dir=save_dir,
                patch_encoder_name=str(getattr(patch_encoder, "enc_name", "")),
                skip_errors=bool(processor.skip_errors),
                total_slides=len(processor.wsis),
                slides_computed=slides_computed,
                slides_skipped_existing=slides_skipped_existing,
                feature_store_index=feature_store_index,
                missing_coords=missing_coords,
                failed_slides=failed_slides,
                log_path=log_fp,
            )
            continue

        if is_locked(str(wsi_feats_fp)):
            slide_bar.set_postfix_str(f"{wsi.name} is locked. Skipping...")
            continue

        try:
            slide_bar.set_postfix_str(f"Extracting features from {wsi.name}{wsi.ext}")
            create_lock(str(wsi_feats_fp))
            update_log(str(log_fp), f"{wsi.name}{wsi.ext}", "LOCKED. Extracting features...")

            n_tiles = _extract_wsi_patch_features_for_single_wsi(
                wsi=wsi,
                coords_path=coords_path,
                output_store_dir=save_dir,
                feature_id=feature_id,
                patch_encoder=patch_encoder,
                device=device,
                batch_limit=batch_limit,
                progress_position=1,
            )

            remove_lock(str(wsi_feats_fp))
            update_log(str(log_fp), f"{wsi.name}{wsi.ext}", f"Features extracted. n_tiles={n_tiles}")
            feature_store_index[feature_id] = wsi_feats_fp.name
            slides_computed += 1
        except Exception as exc:
            remove_lock(str(wsi_feats_fp))
            try:
                wsi.release()
            except Exception:
                pass
            _remove_path_if_exists(wsi_feats_fp)
            failed_slides.append(
                _build_wsi_error_record(
                    stage="patch_feature_extraction",
                    wsi=wsi,
                    exc=exc,
                    coords_path=coords_path,
                )
            )
            _write_patch_feature_extraction_summary(
                summary_path=summary_fp,
                coords_root=coords_job_path,
                coords_dir=coords_dir,
                patch_features_dir=save_dir,
                patch_encoder_name=str(getattr(patch_encoder, "enc_name", "")),
                skip_errors=bool(processor.skip_errors),
                total_slides=len(processor.wsis),
                slides_computed=slides_computed,
                slides_skipped_existing=slides_skipped_existing,
                feature_store_index=feature_store_index,
                missing_coords=missing_coords,
                failed_slides=failed_slides,
                log_path=log_fp,
            )
            if processor.skip_errors:
                update_log(str(log_fp), f"{wsi.name}{wsi.ext}", f"ERROR: {exc}")
                continue
            raise
        finally:
            try:
                wsi.release()
            except Exception:
                pass

    slide_bar.close()
    if feature_store_index:
        write_feature_store_index(save_dir, index=feature_store_index)
    _write_patch_feature_extraction_summary(
        summary_path=summary_fp,
        coords_root=coords_job_path,
        coords_dir=coords_dir,
        patch_features_dir=save_dir,
        patch_encoder_name=str(getattr(patch_encoder, "enc_name", "")),
        skip_errors=bool(processor.skip_errors),
        total_slides=len(processor.wsis),
        slides_computed=slides_computed,
        slides_skipped_existing=slides_skipped_existing,
        feature_store_index=feature_store_index,
        missing_coords=missing_coords,
        failed_slides=failed_slides,
        log_path=log_fp,
    )
    return {
        "patch_features_dir": str(save_dir),
        "summary_path": str(summary_fp),
        "log_path": str(log_fp),
        "n_slides_total": int(len(processor.wsis)),
        "n_slides_with_features": int(len(feature_store_index)),
        "n_slides_computed": int(slides_computed),
        "n_slides_skipped_existing": int(slides_skipped_existing),
        "n_slides_missing_coords": int(len(missing_coords)),
        "n_slides_failed": int(len(failed_slides)),
        "failed_examples": failed_slides[:10],
    }


def run_trident_uni_v2_patch_encoding(
    *,
    slides_dir: str | Path,
    preprocess_dir: str | Path | None = None,
    patch_features_output_dir: str | Path | None = None,
    device: str = "auto",
    models_root: str | Path | None = None,
    trident_repo_dir: str | Path | None = None,
    uni_v2_ckpt_path: str | Path | None = None,
    hf_token: str | None = None,
    allow_model_download: bool = True,
    reader_type: str = "openslide",
    segmenter: str = "hest",
    seg_conf_thresh: float = 0.5,
    remove_holes: bool = False,
    remove_artifacts: bool = True,
    remove_penmarks: bool = False,
    mag: float = 20.0,
    patch_size: int = 256,
    overlap: int = 0,
    min_tissue_proportion: float = 0.0,
    seg_batch_size: int = 16,
    feat_batch_size: int = 256,
    max_workers: int | None = None,
    skip_errors: bool = True,
    search_nested: bool = False,
    custom_list_of_wsis: str | Path | None = None,
    fallback_mpp: float | None = None,
) -> dict[str, Any]:
    resolved_device = resolve_torch_device(device)
    resolved_device_str = str(resolved_device)
    artifact_requested = bool(remove_artifacts or remove_penmarks)
    artifact_effective = artifact_requested

    # TRIDENT upstream currently routes artifact-removal segmentation through a CUDA default path.
    # On non-CUDA environments (MPS/CPU), force-disable this branch to prevent runtime failures.
    if artifact_requested and resolved_device.type != "cuda":
        warnings.warn(
            "TRIDENT artifact removal is auto-disabled on non-CUDA devices "
            f"(resolved device: {resolved_device_str}).",
            stacklevel=2,
        )
        remove_artifacts = False
        remove_penmarks = False
        artifact_effective = False

    models_root_path = _resolve_models_root(models_root)
    trident_home = models_root_path / "trident_cache"
    os.environ.setdefault("TRIDENT_HOME", str(trident_home))

    slides_path = _to_data_path(slides_dir, path_kind="WSI slides directory", must_exist=True)
    if not slides_path.is_dir():
        raise NotADirectoryError(f"WSI slides directory is not a folder: {slides_path}")
    _cleanup_appledouble_files(slides_path)

    repos = ensure_wsi_repositories(
        models_root=models_root_path,
        trident_repo_dir=trident_repo_dir,
        tangle_repo_dir=None,
        update_repos=False,
        require_trident=True,
        require_tangle=False,
    )
    trident_repo = repos["trident_repo_dir"]

    uni_ckpt = ensure_uni_v2_checkpoint(
        models_root=models_root_path,
        checkpoint_path=uni_v2_ckpt_path,
        allow_download=allow_model_download,
        hf_token=hf_token,
    )

    preprocess_path = (
        _to_data_path(preprocess_dir, path_kind="TRIDENT preprocess directory", must_exist=False)
        if preprocess_dir is not None
        else _build_trident_preprocess_dir(
            slides_path=slides_path,
            reader_type=reader_type,
            segmenter=segmenter,
            seg_conf_thresh=seg_conf_thresh,
            remove_holes=remove_holes,
            remove_artifacts=remove_artifacts,
            remove_penmarks=remove_penmarks,
        )
    )
    preprocess_path.mkdir(parents=True, exist_ok=True)
    _cleanup_appledouble_files(preprocess_path)
    removed_stale_preprocess_locks = _cleanup_stale_lock_files(preprocess_path)

    custom_list_path, generated_custom_list_path = _normalize_custom_wsi_list_csv(
        custom_list_of_wsis=custom_list_of_wsis,
        slides_path=slides_path,
        job_path=preprocess_path,
        fallback_mpp=fallback_mpp,
    )

    trident_mod, seg_load, patch_load = _import_trident_modules(trident_repo)
    forced_serial_wsi_dataloaders = _force_trident_serial_wsi_dataloaders(
        enabled=(platform.system() == "Darwin" and reader_type == "openslide")
    )
    Processor = trident_mod.Processor
    segmentation_model_factory = seg_load.segmentation_model_factory
    encoder_factory = patch_load.encoder_factory

    tiling_token = _build_trident_tiling_token(
        mag=mag,
        patch_size=patch_size,
        overlap=overlap,
        min_tissue_proportion=min_tissue_proportion,
    )
    default_feature_root = _to_data_path(
        slides_path.parent / "features",
        path_kind="dataset features root",
        must_exist=False,
    )
    patch_features_path = (
        _to_data_path(
            patch_features_output_dir,
            path_kind="TRIDENT patch feature output directory",
            must_exist=False,
        )
        if patch_features_output_dir is not None
        else _build_patch_feature_store_dir(
            output_root=default_feature_root,
            patch_encoder_name="uni_v2",
            tiling_token=tiling_token,
        )
    )
    patch_features_path.mkdir(parents=True, exist_ok=True)
    _cleanup_appledouble_files(patch_features_path)
    removed_stale_patch_feature_locks = _cleanup_stale_lock_files(patch_features_path)

    processor = Processor(
        job_dir=str(preprocess_path),
        wsi_source=str(slides_path),
        skip_errors=skip_errors,
        custom_list_of_wsis=str(custom_list_path) if custom_list_path is not None else None,
        max_workers=max_workers,
        reader_type=reader_type,
        search_nested=search_nested,
    )

    seg_model = segmentation_model_factory(segmenter, confidence_thresh=seg_conf_thresh)
    if resolved_device.type != "cuda" and hasattr(seg_model, "precision"):
        seg_model.precision = torch.float32

    if remove_artifacts or remove_penmarks:
        artifact_model = segmentation_model_factory(
            "grandqc_artifact",
            remove_penmarks_only=(remove_penmarks and not remove_artifacts),
        )
        if resolved_device.type != "cuda" and hasattr(artifact_model, "precision"):
            artifact_model.precision = torch.float32
    else:
        artifact_model = None

    seg_device = "cpu" if segmenter == "otsu" else resolved_device_str

    try:
        contours_dir = processor.run_segmentation_job(
            segmentation_model=seg_model,
            seg_mag=seg_model.target_mag,
            holes_are_tissue=not remove_holes,
            batch_size=seg_batch_size,
            artifact_remover_model=artifact_model,
            device=seg_device,
        )

        coords_subdir = f"coords__{tiling_token}"
        coords_dir = processor.run_patching_job(
            target_magnification=mag,
            patch_size=patch_size,
            overlap=overlap,
            saveto=coords_subdir,
            min_tissue_proportion=min_tissue_proportion,
        )

        patch_encoder = encoder_factory("uni_v2", weights_path=str(uni_ckpt))
        if resolved_device.type != "cuda" and hasattr(patch_encoder, "precision"):
            # TRIDENT currently hardcodes autocast device_type='cuda' in patch extraction;
            # forcing float32 disables autocast so MPS/CPU paths remain usable.
            patch_encoder.precision = torch.float32

        patch_feature_result = _run_patch_feature_extraction_job_with_progress(
            processor=processor,
            coords_job_path=preprocess_path,
            coords_dir=coords_subdir,
            output_store_dir=patch_features_path,
            patch_encoder=patch_encoder,
            device=resolved_device_str,
            batch_limit=feat_batch_size,
        )
        patch_features_dir = patch_feature_result["patch_features_dir"]
        _cleanup_appledouble_files(Path(patch_features_dir))
    finally:
        try:
            processor.release()
        except Exception:
            pass
        _remove_path_if_exists(generated_custom_list_path)

    if int(patch_feature_result["n_slides_with_features"]) == 0:
        raise RuntimeError(
            "Patch feature extraction did not produce any valid slide outputs. "
            f"See {patch_feature_result['summary_path']} for per-slide failures."
        )

    return {
        "device": resolved_device_str,
        "slides_dir": str(slides_path),
        "preprocess_dir": str(preprocess_path),
        "contours_dir": str(contours_dir),
        "coords_dir": str(coords_dir),
        "patch_features_dir": str(patch_features_dir),
        "patch_feature_extraction": patch_feature_result,
        "uni_v2_ckpt": str(uni_ckpt),
        "trident_repo_dir": str(trident_repo),
        "artifact_removal_requested": artifact_requested,
        "artifact_removal_enabled": artifact_effective,
        "artifact_removal_auto_disabled": artifact_requested and not artifact_effective,
        "forced_serial_wsi_dataloaders": forced_serial_wsi_dataloaders,
        "custom_list_fallback_mpp": fallback_mpp,
        "removed_stale_lock_files": int(removed_stale_preprocess_locks + removed_stale_patch_feature_locks),
        "removed_stale_preprocess_lock_files": int(removed_stale_preprocess_locks),
        "removed_stale_patch_feature_lock_files": int(removed_stale_patch_feature_locks),
        "tiling_token": tiling_token,
    }


def _import_tangle_modules(tangle_repo_dir: Path):
    _prepend_sys_path(tangle_repo_dir)
    mmssl_mod = importlib.import_module("core.models.mmssl")
    dataset_mod = importlib.import_module("core.dataset.dataset")
    return mmssl_mod, dataset_mod


def _restore_tangle_state_dict(model: torch.nn.Module, state_dict_obj: Any) -> torch.nn.Module:
    state_dict = state_dict_obj
    if isinstance(state_dict_obj, dict) and "state_dict" in state_dict_obj:
        state_dict = state_dict_obj["state_dict"]

    if not isinstance(state_dict, dict):
        raise TypeError("Invalid TANGLE checkpoint format: expected a state dict dictionary.")

    keys = list(state_dict.keys())
    has_module_prefix = any(k.startswith("module.") for k in keys)
    if has_module_prefix:
        cleaned = {k[len("module.") :]: v for k, v in state_dict.items()}
        model.load_state_dict(cleaned, strict=True)
    else:
        model.load_state_dict(state_dict, strict=True)
    return model


def _collate_slide_batch(batch):
    features, slide_ids = zip(*batch)
    return torch.stack(features, dim=0), list(slide_ids)


def _adapt_feature_dim(features: torch.Tensor, expected_dim: int, policy: str) -> torch.Tensor:
    observed_dim = int(features.shape[-1])
    if observed_dim == expected_dim:
        return features

    if observed_dim > expected_dim:
        if policy in {"truncate", "truncate_or_pad"}:
            return features[..., :expected_dim]
        raise ValueError(
            f"Observed patch feature dim {observed_dim} > expected {expected_dim}, "
            f"but policy='{policy}' does not allow truncation."
        )

    if policy in {"pad", "truncate_or_pad"}:
        pad_dim = expected_dim - observed_dim
        return torch.nn.functional.pad(features, (0, pad_dim), mode="constant", value=0.0)

    raise ValueError(
        f"Observed patch feature dim {observed_dim} < expected {expected_dim}, "
        f"but policy='{policy}' does not allow zero-padding."
    )


def _discover_patch_feature_files(patch_features_dir: Path, extension: str) -> list[Path]:
    extension_norm = str(extension).strip().lower()
    if extension_norm != ".pt":
        raise ValueError(
            "WSI patch feature stores now use per-slide .pt payloads only. "
            f"Unsupported extension: {extension}"
        )
    return [file_path for _, file_path in _feature_store_entries(patch_features_dir)]


def _load_patch_feature_file(feature_file: Path) -> tuple[np.ndarray, np.ndarray | None, str, str | None]:
    payload = load_feature_payload_file(feature_file)
    tile_features, tile_coords = _extract_patch_feature_tensors(payload)
    return (
        tile_features.detach().cpu().numpy().astype(np.float32, copy=False),
        tile_coords.detach().cpu().numpy().astype(np.int64, copy=False),
        "tile_features",
        "tile_coords",
    )


def _safe_l2_normalize(features: np.ndarray, eps: float = 1e-8) -> np.ndarray:
    norms = np.linalg.norm(features, axis=1, keepdims=True)
    norms = np.maximum(norms, eps)
    return features / norms


def _build_candidate_pool(
    n_tiles: int,
    *,
    max_input_tiles: int | None,
    rng: np.random.Generator,
) -> np.ndarray:
    all_indices = np.arange(n_tiles, dtype=np.int64)
    if max_input_tiles is None or n_tiles <= max_input_tiles:
        return all_indices
    sampled = rng.choice(all_indices, size=max_input_tiles, replace=False)
    sampled.sort()
    return sampled.astype(np.int64)


def _select_tiles_random(
    features: np.ndarray,
    *,
    top_k: int,
    rng: np.random.Generator,
    splice_alpha: float,
) -> tuple[np.ndarray, np.ndarray]:
    _ = splice_alpha
    n_tiles = int(features.shape[0])
    k = min(int(top_k), n_tiles)
    selected = np.sort(rng.choice(n_tiles, size=k, replace=False).astype(np.int64))
    scores = np.ones(k, dtype=np.float32)
    return selected, scores


def _select_tiles_fps(
    features: np.ndarray,
    *,
    top_k: int,
    rng: np.random.Generator,
    splice_alpha: float,
) -> tuple[np.ndarray, np.ndarray]:
    _ = splice_alpha
    norm_features = _safe_l2_normalize(features.astype(np.float32, copy=False))
    n_tiles = int(norm_features.shape[0])
    k = min(int(top_k), n_tiles)

    first_idx = int(rng.integers(0, n_tiles))
    selected = [first_idx]
    selected_scores = [1.0]
    picked = np.zeros(n_tiles, dtype=bool)
    picked[first_idx] = True

    min_cosine_dist = 1.0 - np.clip(norm_features @ norm_features[first_idx], -1.0, 1.0)
    min_cosine_dist[first_idx] = -np.inf

    while len(selected) < k:
        next_idx = int(np.argmax(min_cosine_dist))
        if picked[next_idx]:
            break
        selected.append(next_idx)
        selected_scores.append(float(min_cosine_dist[next_idx]))
        picked[next_idx] = True
        next_dist = 1.0 - np.clip(norm_features @ norm_features[next_idx], -1.0, 1.0)
        min_cosine_dist = np.minimum(min_cosine_dist, next_dist)
        min_cosine_dist[picked] = -np.inf

    return np.asarray(selected, dtype=np.int64), np.asarray(selected_scores, dtype=np.float32)


def _select_tiles_splice(
    features: np.ndarray,
    *,
    top_k: int,
    rng: np.random.Generator,
    splice_alpha: float,
) -> tuple[np.ndarray, np.ndarray]:
    _ = rng
    alpha = float(np.clip(splice_alpha, 0.0, 1.0))
    norm_features = _safe_l2_normalize(features.astype(np.float32, copy=False))
    n_tiles = int(norm_features.shape[0])
    k = min(int(top_k), n_tiles)

    centroid = norm_features.mean(axis=0, keepdims=True)
    centroid = _safe_l2_normalize(centroid)[0]
    representativeness = np.clip(norm_features @ centroid, -1.0, 1.0)

    first_idx = int(np.argmax(representativeness))
    selected = [first_idx]
    selected_scores = [float(representativeness[first_idx])]
    picked = np.zeros(n_tiles, dtype=bool)
    picked[first_idx] = True

    novelty = 1.0 - np.clip(norm_features @ norm_features[first_idx], -1.0, 1.0)
    novelty[first_idx] = 0.0

    while len(selected) < k:
        combined = alpha * representativeness + (1.0 - alpha) * novelty
        combined[picked] = -np.inf
        next_idx = int(np.argmax(combined))
        if picked[next_idx]:
            break

        selected.append(next_idx)
        selected_scores.append(float(combined[next_idx]))
        picked[next_idx] = True

        next_dist = 1.0 - np.clip(norm_features @ norm_features[next_idx], -1.0, 1.0)
        novelty = np.minimum(novelty, next_dist)

    return np.asarray(selected, dtype=np.int64), np.asarray(selected_scores, dtype=np.float32)


TileSelectorFn = Callable[
    [np.ndarray, int, np.random.Generator, float],
    tuple[np.ndarray, np.ndarray],
]

_TILE_SELECTOR_REGISTRY: dict[str, TileSelectorFn] = {
    "splice": lambda feats, top_k, rng, alpha: _select_tiles_splice(
        feats, top_k=top_k, rng=rng, splice_alpha=alpha
    ),
    "fps": lambda feats, top_k, rng, alpha: _select_tiles_fps(
        feats, top_k=top_k, rng=rng, splice_alpha=alpha
    ),
    "random": lambda feats, top_k, rng, alpha: _select_tiles_random(
        feats, top_k=top_k, rng=rng, splice_alpha=alpha
    ),
}


def list_supported_tile_selection_methods() -> tuple[str, ...]:
    return tuple(sorted(_TILE_SELECTOR_REGISTRY.keys()))


def _build_slide_output_name(feature_file: Path, patch_features_root: Path, extension: str) -> tuple[str, str]:
    relative = feature_file.relative_to(patch_features_root)
    rel_str = relative.as_posix()
    if rel_str.endswith(extension):
        rel_trim = rel_str[: -len(extension)]
    else:
        rel_trim = relative.stem
    leaf_name = Path(rel_trim).name
    slide_id = leaf_name
    output_name = rel_trim.replace("/", "__")
    return slide_id, output_name


def run_representative_tile_selection(
    *,
    patch_features_dir: str | Path,
    output_dir: str | Path,
    method: str = "splice",
    top_k: int = 32,
    extension: str = ".pt",
    max_input_tiles: int | None = 4096,
    splice_alpha: float = 0.7,
    random_seed: int = 0,
    tile_encoder_name: str = "uni_v2",
    tile_patch_size: int = 256,
    pt_only: bool = False,
) -> dict[str, Any]:
    patch_features_path = _to_data_path(
        patch_features_dir,
        path_kind="patch feature directory for tile selection",
        must_exist=True,
    )
    if not patch_features_path.is_dir():
        raise NotADirectoryError(f"Patch feature directory is not a folder: {patch_features_path}")

    out_dir = _to_data_path(output_dir, path_kind="tile selection output directory", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)

    method_l = str(method).strip().lower()
    if method_l not in _TILE_SELECTOR_REGISTRY:
        raise ValueError(
            f"Unsupported tile selection method '{method}'. "
            f"Choose from: {', '.join(list_supported_tile_selection_methods())}"
        )
    if int(top_k) <= 0:
        raise ValueError(f"top_k must be positive, got {top_k}")
    if max_input_tiles is not None and int(max_input_tiles) <= 0:
        raise ValueError(f"max_input_tiles must be positive when set, got {max_input_tiles}")

    selector = _TILE_SELECTOR_REGISTRY[method_l]
    feature_files = _discover_patch_feature_files(patch_features_path, extension=extension)
    if not feature_files:
        raise ValueError(
            f"No patch feature files with extension '{extension}' found in: {patch_features_path}"
        )

    safe_selector = re.sub(r"[^A-Za-z0-9_.-]+", "-", method_l)
    safe_encoder = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(tile_encoder_name).strip().lower())
    packed_pt_path = out_dir / f"wsi_tile_features__selector-{safe_selector}__encoder-{safe_encoder}.pt"
    tile_store_dir = ensure_feature_store_dir(packed_pt_path)
    remove_legacy_pack_file(packed_pt_path)

    records: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    feature_store_index: dict[str, str] = {}

    for file_idx, feature_file in enumerate(feature_files):
        slide_id, output_name = _build_slide_output_name(feature_file, patch_features_path, extension)
        try:
            existing_payload = load_feature_payload_if_valid(
                tile_store_dir,
                feature_id=slide_id,
                validator=_validate_selected_tile_payload,
            )
            if existing_payload is not None:
                selected_features_t, _ = _extract_patch_feature_tensors(existing_payload)
                selected_indices_t = torch.as_tensor(existing_payload.get("selected_indices")).detach().cpu()
                feature_store_index[slide_id] = feature_payload_path(tile_store_dir, feature_id=slide_id).name
                records.append(
                    {
                        "slide_id": slide_id,
                        "source_file": str(existing_payload.get("source_file", feature_file)),
                        "features_key": "tile_features",
                        "coords_key": "tile_coords",
                        "n_tiles_total": int(existing_payload.get("n_tiles_total", selected_features_t.shape[0])),
                        "n_tiles_candidate_pool": int(existing_payload.get("n_tiles_candidate_pool", selected_features_t.shape[0])),
                        "n_tiles_selected": int(selected_indices_t.shape[0]),
                        "resume_status": "skipped_existing",
                    }
                )
                continue
            features, coords, features_key, coords_key = _load_patch_feature_file(feature_file)
            if features.ndim != 2:
                raise ValueError(f"Feature array must be 2D, got shape={features.shape}")
            n_tiles = int(features.shape[0])
            if n_tiles == 0:
                raise ValueError("Feature array is empty")

            rng = np.random.default_rng(int(random_seed) + file_idx)
            candidate_indices = _build_candidate_pool(
                n_tiles,
                max_input_tiles=max_input_tiles,
                rng=rng,
            )
            candidate_features = features[candidate_indices]
            local_selected, selected_scores = selector(
                candidate_features,
                int(top_k),
                rng,
                float(splice_alpha),
            )
            selected_indices = candidate_indices[local_selected]
            selected_features = features[selected_indices].astype(np.float32, copy=False)

            selected_coords_array = np.zeros((int(selected_indices.shape[0]), 4), dtype=np.int32)
            for row_i, _ in enumerate(selected_features):
                if coords is not None:
                    raw_coord = coords[selected_indices[row_i]]
                    raw_coord = np.asarray(raw_coord).reshape(-1)
                    if raw_coord.shape[0] >= 4:
                        x1, y1, x2, y2 = [int(v) for v in raw_coord[:4].tolist()]
                    elif raw_coord.shape[0] >= 2:
                        x1, y1 = [int(v) for v in raw_coord[:2].tolist()]
                        x2 = int(x1 + int(tile_patch_size))
                        y2 = int(y1 + int(tile_patch_size))
                    else:
                        x1 = y1 = x2 = y2 = 0
                else:
                    x1 = y1 = x2 = y2 = 0
                selected_coords_array[row_i] = np.asarray([x1, y1, x2, y2], dtype=np.int32)
            feature_store_index[slide_id] = write_feature_payload(
                tile_store_dir,
                feature_id=slide_id,
                payload={
                    "slide_id": slide_id,
                    "tcga_slide_id": _extract_tcga_slide_id(slide_id),
                    "source_file": str(feature_file),
                    "method": method_l,
                    "tile_encoder_name": str(tile_encoder_name),
                    "tile_patch_size": int(tile_patch_size),
                    "tile_features": torch.from_numpy(selected_features.astype(np.float32, copy=False)),
                    "tile_coords": torch.from_numpy(selected_coords_array.astype(np.int64, copy=False)),
                    "selected_indices": torch.from_numpy(selected_indices.astype(np.int64, copy=False)),
                    "selection_scores": torch.from_numpy(selected_scores.astype(np.float32, copy=False)),
                    "n_tiles_total": n_tiles,
                    "n_tiles_candidate_pool": int(candidate_indices.shape[0]),
                    "feature_store_kind": "wsi_selected_tiles",
                },
            )

            records.append(
                {
                    "slide_id": slide_id,
                    "source_file": str(feature_file),
                    "features_key": features_key,
                    "coords_key": coords_key,
                    "n_tiles_total": n_tiles,
                    "n_tiles_candidate_pool": int(candidate_indices.shape[0]),
                    "n_tiles_selected": int(selected_indices.shape[0]),
                    "resume_status": "computed",
                }
            )
        except Exception as exc:
            failed.append({"source_file": str(feature_file), "error": str(exc)})

    if not records:
        raise RuntimeError(
            "Representative tile selection failed for all slides. "
            f"First error: {failed[0]['error'] if failed else 'unknown'}"
        )

    records_df = pd.DataFrame(records)
    csv_path = out_dir / "selected_tiles_index.csv"
    parquet_path = out_dir / "selected_tiles_index.parquet"
    summary_path = out_dir / "summary.json"

    write_feature_store_index(tile_store_dir, index=feature_store_index)
    if not pt_only:
        records_df.to_csv(csv_path, index=False)
        records_df.to_parquet(parquet_path, index=False)

    summary = {
        "patch_features_dir": str(patch_features_path),
        "method": method_l,
        "tile_encoder_name": str(tile_encoder_name),
        "top_k": int(top_k),
        "extension": extension,
        "max_input_tiles": int(max_input_tiles) if max_input_tiles is not None else None,
        "splice_alpha": float(splice_alpha),
        "random_seed": int(random_seed),
        "tile_patch_size": int(tile_patch_size),
        "n_feature_files": len(feature_files),
        "n_slides_succeeded": len(records),
        "n_slides_failed": len(failed),
        "failed_examples": failed[:10],
        "pt_only": bool(pt_only),
        "tile_features_dir": str(tile_store_dir),
        "index_csv": None if pt_only else str(csv_path),
        "index_parquet": None if pt_only else str(parquet_path),
    }
    if not pt_only:
        with summary_path.open("w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)

    return summary


def run_tangle_slide_embedding(
    *,
    patch_features_dir: str | Path,
    output_dir: str | Path,
    device: str = "auto",
    models_root: str | Path | None = None,
    tangle_repo_dir: str | Path | None = None,
    tangle_checkpoint_dir: str | Path | None = None,
    tangle_pretrained_root_dir: str | Path | None = None,
    allow_model_download: bool = True,
    tangle_drive_url: str = TANGLE_PRETRAINED_DRIVE_URL,
    tangle_checkpoint_keyword: str = "tangle_brca",
    extension: str = ".pt",
    batch_size: int = 1,
    num_workers: int = 0,
    feature_dim_policy: str = "truncate_or_pad",
    slide_encoder_name: str = "tangle",
    slide_mode_name: str = "slide_level",
) -> dict[str, Any]:
    if batch_size != 1:
        raise ValueError("TANGLE inference currently requires batch_size=1 due variable token counts per slide.")

    resolved_device = resolve_torch_device(device)
    resolved_device_str = str(resolved_device)

    patch_features_path = _to_data_path(
        patch_features_dir,
        path_kind="patch feature directory",
        must_exist=True,
    )
    if not patch_features_path.is_dir():
        raise NotADirectoryError(f"Patch feature directory is not a folder: {patch_features_path}")

    out_dir = _to_data_path(output_dir, path_kind="slide embedding output directory", must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)

    models_root_path = _resolve_models_root(models_root)
    repos = ensure_wsi_repositories(
        models_root=models_root_path,
        trident_repo_dir=None,
        tangle_repo_dir=tangle_repo_dir,
        update_repos=False,
        require_trident=False,
        require_tangle=True,
    )
    tangle_repo = repos["tangle_repo_dir"]

    checkpoint_dir = ensure_tangle_checkpoint(
        models_root=models_root_path,
        checkpoint_dir=tangle_checkpoint_dir,
        pretrained_root_dir=tangle_pretrained_root_dir,
        allow_download=allow_model_download,
        drive_folder_url=tangle_drive_url,
        preferred_keyword=tangle_checkpoint_keyword,
    )

    _cleanup_appledouble_files(patch_features_path)

    if str(extension).strip().lower() != ".pt":
        raise ValueError(
            "TANGLE slide embedding now reads per-slide .pt patch feature payloads only. "
            f"Unsupported extension: {extension}"
        )

    mmssl_mod, _ = _import_tangle_modules(tangle_repo)
    MMSSL = mmssl_mod.MMSSL

    with (checkpoint_dir / "config.json").open("r", encoding="utf-8") as f:
        config = json.load(f)

    if not isinstance(config, dict):
        raise TypeError(f"Invalid TANGLE config format in {checkpoint_dir / 'config.json'}")

    n_tokens_rna = int(config.get("rna_token_dim", 4999))
    model = MMSSL(config=config, n_tokens_rna=n_tokens_rna)
    ckpt_obj = torch.load(checkpoint_dir / "model.pt", map_location="cpu")
    model = _restore_tangle_state_dict(model, ckpt_obj)
    model.to(resolved_device)
    model.eval()

    dataset = _PatchFeatureStoreSlideDataset(patch_features_path)
    if len(dataset) == 0:
        raise ValueError(
            f"No patch feature files with extension '{extension}' found in: {patch_features_path}"
        )

    policy = str(feature_dim_policy).strip().lower()
    allowed_policies = {"strict", "truncate", "pad", "truncate_or_pad"}
    if policy not in allowed_policies:
        raise ValueError(f"feature_dim_policy must be one of {sorted(allowed_policies)}, got '{feature_dim_policy}'")

    # Validate patch feature dimension against checkpoint config when available.
    sample_features, _ = dataset[0]
    expected_dim = config.get("embedding_dim", None)
    observed_dim = None
    feature_dim_adapted = False
    if sample_features.ndim >= 2:
        observed_dim = int(sample_features.shape[-1])

    if isinstance(expected_dim, int) and observed_dim is not None and observed_dim != int(expected_dim):
        if policy == "strict":
            raise ValueError(
                "Patch feature dimension mismatch between TRIDENT and TANGLE checkpoint: "
                f"observed={observed_dim}, expected={int(expected_dim)}. "
                "Use a compatible checkpoint or set feature_dim_policy "
                "to truncate/pad for compatibility."
            )
        feature_dim_adapted = True

    slide_ids: list[str] = []
    embeddings: list[np.ndarray] = []

    parquet_path = out_dir / "slide_embeddings.parquet"
    csv_path = out_dir / "slide_embeddings.csv"
    pkl_path = out_dir / "slide_embeddings.pkl"
    safe_encoder = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(slide_encoder_name).strip().lower())
    safe_mode = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(slide_mode_name).strip().lower())
    slide_features_pt = out_dir / f"wsi_slide_features__encoder-{safe_encoder}__mode-{safe_mode}.pt"
    slide_feature_store_dir = ensure_feature_store_dir(slide_features_pt)
    remove_legacy_pack_file(slide_features_pt)
    summary_path = out_dir / "summary.json"
    feature_store_index: dict[str, str] = {}
    slides_skipped_existing = 0

    slide_bar = tqdm(dataset.entries, desc="TANGLE slide embedding", total=len(dataset.entries))
    with torch.inference_mode():
        for slide_id, file_path in slide_bar:
            existing_payload = load_feature_payload_if_valid(
                slide_feature_store_dir,
                feature_id=str(slide_id),
                validator=_validate_slide_feature_payload,
            )
            if existing_payload is not None:
                feature_tensor = existing_payload.get("feature")
                if isinstance(feature_tensor, torch.Tensor):
                    emb_vec = feature_tensor.detach().cpu().numpy().astype(np.float32, copy=False)
                else:
                    emb_vec = np.asarray(feature_tensor, dtype=np.float32)
                slide_ids.append(str(slide_id))
                embeddings.append(emb_vec)
                feature_store_index[str(slide_id)] = feature_payload_path(
                    slide_feature_store_dir,
                    feature_id=str(slide_id),
                ).name
                slides_skipped_existing += 1
                continue

            payload = load_feature_payload_file(file_path)
            tile_features, _ = _extract_patch_feature_tensors(payload)
            features = tile_features.unsqueeze(0).to(resolved_device)
            if isinstance(expected_dim, int):
                features = _adapt_feature_dim(features, int(expected_dim), policy=policy)
            out = model.get_features(features)
            emb_vec = out[0].float().cpu().numpy().astype(np.float32, copy=False)
            slide_ids.append(str(slide_id))
            embeddings.append(emb_vec)
            feature_store_index[str(slide_id)] = write_feature_payload(
                slide_feature_store_dir,
                feature_id=str(slide_id),
                payload={
                    "slide_id": str(slide_id),
                    "tcga_slide_id": _extract_tcga_slide_id(str(slide_id)),
                    "feature": torch.from_numpy(np.asarray(emb_vec, dtype=np.float32)),
                    "slide_encoder_name": str(slide_encoder_name),
                    "slide_mode_name": str(slide_mode_name),
                    "patch_features_dir": str(patch_features_path),
                    "feature_store_kind": "wsi_slide",
                },
            )
    slide_bar.close()

    embeds_np = np.asarray(embeddings, dtype=np.float32)
    emb_dim = int(embeds_np.shape[1])
    emb_cols = [f"z_{d}" for d in range(emb_dim)]
    emb_df = pd.DataFrame(embeds_np, columns=emb_cols)
    emb_df.insert(0, "slide_id", slide_ids)

    emb_df.to_parquet(parquet_path, index=False)
    emb_df.to_csv(csv_path, index=False)

    with pkl_path.open("wb") as f:
        pickle.dump({"slide_ids": slide_ids, "embeds": embeds_np}, f)
    write_feature_store_index(slide_feature_store_dir, index=feature_store_index)

    summary = {
        "device": resolved_device_str,
        "patch_features_dir": str(patch_features_path),
        "tangle_repo_dir": str(tangle_repo),
        "tangle_checkpoint_dir": str(checkpoint_dir),
        "n_slides": len(slide_ids),
        "embedding_dim": emb_dim,
        "slide_encoder_name": str(slide_encoder_name),
        "slide_mode_name": str(slide_mode_name),
        "patch_feature_dim_observed": observed_dim,
        "patch_feature_dim_expected": int(expected_dim) if isinstance(expected_dim, int) else None,
        "feature_dim_policy": policy,
        "feature_dim_adapted": feature_dim_adapted,
        "slides_skipped_existing": int(slides_skipped_existing),
        "parquet": str(parquet_path),
        "csv": str(csv_path),
        "pkl": str(pkl_path),
        "slide_features_dir": str(slide_feature_store_dir),
    }
    with summary_path.open("w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    return summary


def encode_wsi_dataset(
    *,
    slides_dir: str | Path = "TCGA-BRCA/slides",
    output_root: str | Path = "TCGA-BRCA/wsi_embeddings",
    device: str = "auto",
    models_root: str | Path | None = "models",
    trident_repo_dir: str | Path | None = None,
    tangle_repo_dir: str | Path | None = None,
    uni_v2_ckpt_path: str | Path | None = None,
    hf_token: str | None = None,
    tangle_checkpoint_dir: str | Path | None = None,
    tangle_pretrained_root_dir: str | Path | None = None,
    allow_model_download: bool = True,
    tangle_drive_url: str = TANGLE_PRETRAINED_DRIVE_URL,
    tangle_checkpoint_keyword: str = "tangle_brca",
    run_trident: bool = True,
    run_tangle: bool = True,
    run_tile_selection: bool = False,
    patch_features_dir: str | Path | None = None,
    reader_type: str = "openslide",
    segmenter: str = "hest",
    seg_conf_thresh: float = 0.5,
    remove_holes: bool = False,
    remove_artifacts: bool = True,
    remove_penmarks: bool = False,
    mag: float = 20.0,
    patch_size: int = 256,
    overlap: int = 0,
    min_tissue_proportion: float = 0.0,
    seg_batch_size: int = 16,
    feat_batch_size: int = 256,
    max_workers: int | None = None,
    skip_errors: bool = True,
    search_nested: bool = False,
    custom_list_of_wsis: str | Path | None = None,
    fallback_mpp: float | None = None,
    extension: str = ".pt",
    tangle_num_workers: int = 0,
    feature_dim_policy: str = "truncate_or_pad",
    tile_selection_method: str = "splice",
    tile_selection_top_k: int = 32,
    tile_selection_output_dir: str | Path | None = None,
    tile_selection_max_input_tiles: int | None = 4096,
    tile_selection_splice_alpha: float = 0.7,
    tile_selection_seed: int = 0,
    tile_encoder_name: str = "uni_v2",
    slide_encoder_name: str = "tangle",
    slide_mode_name: str = "slide_level",
    tile_pt_only: bool = False,
    cleanup_intermediates_after_tile_pt: bool = False,
    write_pipeline_summary: bool = True,
) -> dict[str, Any]:
    out_root = _to_data_path(output_root, path_kind="WSI output root", must_exist=False)
    out_root.mkdir(parents=True, exist_ok=True)
    slides_path = _to_data_path(slides_dir, path_kind="WSI slides directory", must_exist=True)
    dataset_features_root = _to_data_path(
        slides_path.parent / "features",
        path_kind="dataset features root",
        must_exist=False,
    )

    summary: dict[str, Any] = {
        "device": str(resolve_torch_device(device)),
        "output_root": str(out_root),
    }
    reused_patch_features = False

    if run_trident:
        tiling_token = _build_trident_tiling_token(
            mag=mag,
            patch_size=patch_size,
            overlap=overlap,
            min_tissue_proportion=min_tissue_proportion,
        )
        reusable_patch_features_dir = _discover_reusable_patch_feature_store(
            slides_path=slides_path,
            output_root=out_root,
            patch_encoder_name=tile_encoder_name,
            tiling_token=tiling_token,
        )
        shared_patch_features_dir = _build_patch_feature_store_dir(
            output_root=dataset_features_root,
            patch_encoder_name=tile_encoder_name,
            tiling_token=tiling_token,
        )
        reused_patch_features = reusable_patch_features_dir is not None
        trident_result = run_trident_uni_v2_patch_encoding(
            slides_dir=slides_dir,
            preprocess_dir=_build_trident_preprocess_dir(
                slides_path=slides_path,
                reader_type=reader_type,
                segmenter=segmenter,
                seg_conf_thresh=seg_conf_thresh,
                remove_holes=remove_holes,
                remove_artifacts=remove_artifacts,
                remove_penmarks=remove_penmarks,
            ),
            patch_features_output_dir=reusable_patch_features_dir or shared_patch_features_dir,
            device=device,
            models_root=models_root,
            trident_repo_dir=trident_repo_dir,
            uni_v2_ckpt_path=uni_v2_ckpt_path,
            hf_token=hf_token,
            allow_model_download=allow_model_download,
            reader_type=reader_type,
            segmenter=segmenter,
            seg_conf_thresh=seg_conf_thresh,
            remove_holes=remove_holes,
            remove_artifacts=remove_artifacts,
            remove_penmarks=remove_penmarks,
            mag=mag,
            patch_size=patch_size,
            overlap=overlap,
            min_tissue_proportion=min_tissue_proportion,
            seg_batch_size=seg_batch_size,
            feat_batch_size=feat_batch_size,
            max_workers=max_workers,
            skip_errors=skip_errors,
            search_nested=search_nested,
            custom_list_of_wsis=custom_list_of_wsis,
            fallback_mpp=fallback_mpp,
        )
        summary["trident"] = trident_result
        effective_patch_features_dir = trident_result["patch_features_dir"]
    else:
        if patch_features_dir is not None:
            effective_patch_features_dir = str(
                _to_data_path(patch_features_dir, path_kind="patch feature directory", must_exist=True)
            )
            reused_patch_features = True
        else:
            tiling_token = _build_trident_tiling_token(
                mag=mag,
                patch_size=patch_size,
                overlap=overlap,
                min_tissue_proportion=min_tissue_proportion,
            )
            reusable_patch_features_dir = _discover_reusable_patch_feature_store(
                slides_path=slides_path,
                output_root=out_root,
                patch_encoder_name=tile_encoder_name,
                tiling_token=tiling_token,
            )
            if reusable_patch_features_dir is None:
                raise ValueError(
                    "patch_features_dir was not provided and no reusable full-tile patch-feature store was found."
                )
            effective_patch_features_dir = str(reusable_patch_features_dir)
            reused_patch_features = True

    summary["full_tile_patch_features_dir"] = effective_patch_features_dir
    summary["full_tile_patch_features_reused"] = bool(reused_patch_features)

    if run_tile_selection:
        tile_selection_out_dir = (
            out_root / "selected_tile_features"
            if tile_selection_output_dir is None
            else _to_data_path(
                tile_selection_output_dir,
                path_kind="tile selection output directory",
                must_exist=False,
            )
        )
        tile_selection_result = run_representative_tile_selection(
            patch_features_dir=effective_patch_features_dir,
            output_dir=tile_selection_out_dir,
            method=tile_selection_method,
            top_k=tile_selection_top_k,
            extension=extension,
            max_input_tiles=tile_selection_max_input_tiles,
            splice_alpha=tile_selection_splice_alpha,
            random_seed=tile_selection_seed,
            tile_encoder_name=tile_encoder_name,
            tile_patch_size=patch_size,
            pt_only=tile_pt_only,
        )
        summary["tile_selection"] = tile_selection_result
        if cleanup_intermediates_after_tile_pt and not run_tangle:
            summary["cleanup_intermediates_after_tile_pt_requested"] = True
            summary["patch_features_preserved_for_reuse"] = True

    if run_tangle:
        tangle_result = run_tangle_slide_embedding(
            patch_features_dir=effective_patch_features_dir,
            output_dir=out_root / "slide_features",
            device=device,
            models_root=models_root,
            tangle_repo_dir=tangle_repo_dir,
            tangle_checkpoint_dir=tangle_checkpoint_dir,
            tangle_pretrained_root_dir=tangle_pretrained_root_dir,
            allow_model_download=allow_model_download,
            tangle_drive_url=tangle_drive_url,
            tangle_checkpoint_keyword=tangle_checkpoint_keyword,
            extension=extension,
            batch_size=1,
            num_workers=tangle_num_workers,
            feature_dim_policy=feature_dim_policy,
            slide_encoder_name=slide_encoder_name,
            slide_mode_name=slide_mode_name,
        )
        summary["tangle"] = tangle_result

    if write_pipeline_summary:
        with (out_root / "pipeline_summary.json").open("w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)

    return summary


def encode_tcga_brca_wsi(*args, **kwargs) -> dict[str, Any]:
    warnings.warn(
        "encode_tcga_brca_wsi is deprecated; use encode_wsi_dataset instead.",
        DeprecationWarning,
        stacklevel=2,
    )
    return encode_wsi_dataset(*args, **kwargs)

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping

from liquidbiopsy_agent.utils.storage import resolve_data_path


FEATURE_STORE_INDEX_FILENAME = "index.json"
FeaturePayloadValidator = Callable[[Any], bool]


def _is_feature_payload_file(path: Path) -> bool:
    return (
        path.is_file()
        and path.suffix.lower() == ".pt"
        and not path.name.startswith("._")
        and not path.name.startswith(".")
    )


def feature_store_dir_from_path(path_value: str | Path) -> Path:
    path = Path(path_value)
    if path.suffix.lower() == ".pt":
        return path.with_suffix("")
    return path


def resolve_feature_store_dir(
    path_value: str | Path,
    *,
    path_kind: str,
    must_exist: bool = False,
) -> Path:
    resolved = resolve_data_path(path_value, path_kind=path_kind, must_exist=False)
    store_dir = feature_store_dir_from_path(resolved)
    if must_exist and not store_dir.exists():
        raise FileNotFoundError(f"{path_kind} does not exist: {store_dir}")
    return store_dir


def remove_legacy_pack_file(path_value: str | Path) -> None:
    path = Path(path_value)
    if path.exists() and path.is_file():
        path.unlink()


def _feature_file_name(feature_id: str) -> str:
    raw = str(feature_id).strip()
    if not raw:
        raise ValueError("feature_id cannot be empty")

    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", raw).rstrip(". ")
    if safe in {"", ".", ".."}:
        safe = "feature"
    if safe != raw:
        digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
        safe = f"{safe}__{digest}"
    return f"{safe}.pt"


def ensure_feature_store_dir(path_value: str | Path) -> Path:
    store_dir = feature_store_dir_from_path(path_value)
    store_dir.mkdir(parents=True, exist_ok=True)
    return store_dir


def feature_payload_path(store_dir: str | Path, *, feature_id: str) -> Path:
    target_dir = ensure_feature_store_dir(store_dir)
    return target_dir / _feature_file_name(feature_id)


def load_feature_payload_file(file_path: str | Path) -> Any:
    import torch
    return torch.load(
        Path(file_path),
        map_location="cpu",
        weights_only=False,
    )


def write_feature_payload(
    store_dir: str | Path,
    *,
    feature_id: str,
    payload: Any,
) -> str:
    target_dir = ensure_feature_store_dir(store_dir)
    file_name = _feature_file_name(feature_id)
    target_path = target_dir / file_name
    temp_path = target_dir / f".{file_name}.tmp-{os.getpid()}-{uuid.uuid4().hex}"
    import torch
    torch.save(payload, temp_path)
    temp_path.replace(target_path)
    return file_name


def write_feature_store_index(
    store_dir: str | Path,
    *,
    index: Mapping[str, str],
) -> Path:
    target_dir = ensure_feature_store_dir(store_dir)
    index_path = target_dir / FEATURE_STORE_INDEX_FILENAME
    temp_path = target_dir / f".{FEATURE_STORE_INDEX_FILENAME}.tmp-{os.getpid()}-{uuid.uuid4().hex}"
    temp_path.write_text(
        json.dumps(dict(index), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temp_path.replace(index_path)
    return index_path


def load_feature_store_index(store_dir: str | Path) -> dict[str, str]:
    target_dir = Path(store_dir)
    if not target_dir.exists() or not target_dir.is_dir():
        raise FileNotFoundError(f"Feature store directory not found: {target_dir}")

    index_path = target_dir / FEATURE_STORE_INDEX_FILENAME
    if index_path.exists():
        raw_index = json.loads(index_path.read_text(encoding="utf-8"))
        file_index = {str(key): str(value) for key, value in dict(raw_index).items()}
        for feature_file in sorted(p for p in target_dir.glob("*.pt") if _is_feature_payload_file(p)):
            file_index.setdefault(feature_file.stem, feature_file.name)
    else:
        feature_files = sorted(p for p in target_dir.glob("*.pt") if _is_feature_payload_file(p))
        file_index = {p.stem: p.name for p in feature_files}

    if not file_index:
        raise ValueError(f"No feature payload files found in: {target_dir}")
    return file_index


def load_feature_payload_if_valid(
    store_dir: str | Path,
    *,
    feature_id: str,
    validator: FeaturePayloadValidator | None = None,
) -> Any | None:
    file_path = feature_payload_path(store_dir, feature_id=feature_id)
    if not file_path.exists() or not file_path.is_file():
        return None
    try:
        payload = load_feature_payload_file(file_path)
    except Exception:
        return None
    if validator is not None and not validator(payload):
        return None
    return payload


def load_feature_store_payloads(store_dir: str | Path) -> dict[str, Any]:
    target_dir = Path(store_dir)
    file_index = load_feature_store_index(target_dir)

    out: dict[str, Any] = {}
    for feature_id, file_name in file_index.items():
        file_path = target_dir / file_name
        if not file_path.exists():
            raise FileNotFoundError(
                f"Feature payload listed in index is missing: {file_path}"
            )
        out[str(feature_id)] = load_feature_payload_file(file_path)
    return out

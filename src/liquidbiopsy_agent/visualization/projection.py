from __future__ import annotations

from typing import Any

import numpy as np


def _pca_2d(x: np.ndarray) -> tuple[np.ndarray, dict[str, Any]]:
    if x.ndim != 2:
        raise ValueError(f"PCA input must be 2D, got {x.shape}")
    centered = x - x.mean(axis=0, keepdims=True)
    _, s, vt = np.linalg.svd(centered, full_matrices=False)
    n_comp = min(2, vt.shape[0])
    basis = vt[:n_comp].T
    proj = centered @ basis
    if n_comp < 2:
        proj = np.concatenate([proj, np.zeros((proj.shape[0], 2 - n_comp), dtype=proj.dtype)], axis=1)
    denom = float((s ** 2).sum()) if s.size else 0.0
    var_ratio = (
        [float((s[i] ** 2) / denom) if i < len(s) and denom > 0 else 0.0 for i in range(min(2, len(s)))]
        if denom > 0
        else [0.0, 0.0]
    )
    while len(var_ratio) < 2:
        var_ratio.append(0.0)
    return proj.astype(np.float32), {
        "method": "pca",
        "requested_method": "pca",
        "pc1_var_ratio": var_ratio[0],
        "pc2_var_ratio": var_ratio[1],
        "fallback_reason": None,
    }


def _tsne_2d(x: np.ndarray, *, random_seed: int) -> tuple[np.ndarray, dict[str, Any]]:
    from sklearn.manifold import TSNE

    n_samples = x.shape[0]
    perplexity = float(min(30.0, max(1.0, (n_samples - 1) / 3.0)))
    proj = TSNE(
        n_components=2,
        random_state=random_seed,
        init="pca",
        learning_rate="auto",
        perplexity=perplexity,
    ).fit_transform(x)
    return proj.astype(np.float32), {
        "method": "tsne",
        "requested_method": "tsne",
        "pc1_var_ratio": None,
        "pc2_var_ratio": None,
        "fallback_reason": None,
    }


def _umap_2d(x: np.ndarray, *, random_seed: int) -> tuple[np.ndarray, dict[str, Any]]:
    import umap

    n_samples = x.shape[0]
    n_neighbors = int(min(15, max(2, n_samples - 1)))
    reducer = umap.UMAP(
        n_components=2,
        random_state=random_seed,
        n_neighbors=n_neighbors,
        min_dist=0.1,
    )
    proj = reducer.fit_transform(x)
    return proj.astype(np.float32), {
        "method": "umap",
        "requested_method": "umap",
        "pc1_var_ratio": None,
        "pc2_var_ratio": None,
        "fallback_reason": None,
    }


def project_2d(
    x: np.ndarray,
    *,
    method: str = "auto",
    random_seed: int = 42,
) -> tuple[np.ndarray, dict[str, Any]]:
    if x.ndim != 2:
        raise ValueError(f"Projection input must be 2D, got {x.shape}")
    if x.shape[0] < 2:
        return np.zeros((x.shape[0], 2), dtype=np.float32), {
            "method": "degenerate",
            "requested_method": method,
            "pc1_var_ratio": 0.0,
            "pc2_var_ratio": 0.0,
            "fallback_reason": "Need at least two samples for 2D projection.",
        }
    requested = str(method or "auto").strip().lower()
    if requested not in {"auto", "umap", "tsne", "pca"}:
        raise ValueError(f"Unsupported projection method: {method}")
    if requested == "pca":
        return _pca_2d(x)
    if requested == "tsne":
        proj, meta = _tsne_2d(x, random_seed=random_seed)
        meta["requested_method"] = requested
        return proj, meta
    if requested == "umap":
        try:
            proj, meta = _umap_2d(x, random_seed=random_seed)
            meta["requested_method"] = requested
            return proj, meta
        except Exception as exc:
            proj, meta = _tsne_2d(x, random_seed=random_seed)
            meta["requested_method"] = requested
            meta["fallback_reason"] = f"UMAP unavailable, fell back to t-SNE: {type(exc).__name__}: {exc}"
            return proj, meta
    try:
        proj, meta = _umap_2d(x, random_seed=random_seed)
        meta["requested_method"] = requested
        return proj, meta
    except Exception as umap_exc:
        try:
            proj, meta = _tsne_2d(x, random_seed=random_seed)
            meta["requested_method"] = requested
            meta["fallback_reason"] = f"UMAP unavailable, fell back to t-SNE: {type(umap_exc).__name__}: {umap_exc}"
            return proj, meta
        except Exception as tsne_exc:
            proj, meta = _pca_2d(x)
            meta["requested_method"] = requested
            meta["fallback_reason"] = (
                "UMAP and t-SNE unavailable, fell back to PCA: "
                f"{type(umap_exc).__name__}: {umap_exc}; {type(tsne_exc).__name__}: {tsne_exc}"
            )
            return proj, meta

"""Machine-owned release tools and project-isolated build caches.

The repository retains build recipes, but interpreters, compiler caches, staged
artifacts and acceptance scratch data live outside its workspace.  These helpers
only compute and validate paths; they do not create, delete or migrate anything.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re


REPO = Path(__file__).resolve().parents[2]
TOOLS_ENV = "LCRC_RELEASE_TOOLS_DIR"
WORK_ENV = "LCRC_RELEASE_WORK_DIR"


def _home_directory() -> Path:
    return Path.home()


def _absolute_without_links(value: str | Path, label: str) -> Path:
    """Reject lexical symlink ancestors before normalizing ``..`` components."""
    path = Path(value).expanduser().absolute()
    for ancestor in (path, *path.parents):
        if ancestor.is_symlink() or (hasattr(ancestor, "is_junction") and ancestor.is_junction()):
            raise ValueError(f"{label} must not have symbolic-link ancestors or junction ancestors: {ancestor}")
    # resolve(strict=False) handles non-existing descendants and normalizes '..'.
    return path.resolve()


def _external_directory(
    value: str | Path, repo: Path, label: str, public_dir: Path | None = None,
) -> Path:
    path = _absolute_without_links(value, label)
    selected_repo = Path(repo).expanduser().resolve()
    if (path.is_relative_to(selected_repo) or selected_repo.is_relative_to(path)
            or path in {_home_directory().resolve(), Path(path.anchor)}):
        raise ValueError(f"{label} must be a dedicated directory outside the project workspace.")
    if public_dir is not None:
        public = Path(public_dir).expanduser().resolve()
        if path.is_relative_to(public) or public.is_relative_to(path):
            raise ValueError(f"{label} must be separate from the public distribution directory.")
    if path.exists() and not path.is_dir():
        raise ValueError(f"{label} must be a directory: {path}")
    return path


def _configured_directory(name: str, default: Path) -> str | Path:
    if name not in os.environ:
        return default
    value = os.environ[name]
    if not value.strip():
        raise ValueError(f"{name} must name a non-empty dedicated directory.")
    return value


def _target_component(target: str) -> str:
    if not isinstance(target, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", target):
        raise ValueError("Release target must be a safe single directory component.")
    return target


def project_cache_key(repo: Path = REPO) -> str:
    """Identify a checkout without sharing its caches with another checkout."""
    selected_repo = Path(repo).expanduser().resolve()
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", selected_repo.name).strip(".-") or "project"
    fingerprint = hashlib.sha256(os.fsencode(str(selected_repo))).hexdigest()[:16]
    return f"{name[:64]}-{fingerprint}"


def build_tool_root(repo: Path = REPO, *, public_dir: Path | None = None) -> Path:
    """Shared tool storage, overridden by ``LCRC_RELEASE_TOOLS_DIR``."""
    default = _home_directory() / ".local" / "share" / "lcrc-release-tools"
    value = _configured_directory(TOOLS_ENV, default)
    return _external_directory(value, repo, "Release tools", public_dir)


def build_work_root(
    repo: Path = REPO, target: str | None = None, *, public_dir: Path | None = None,
) -> Path:
    """Project build cache, optionally followed by a target directory.

    ``LCRC_RELEASE_WORK_DIR`` overrides this project's work root directly.  The
    default is ``~/.cache/lcrc-release-build/<project-name>-<checkout-hash>``;
    callers may append ``artifacts``, ``diagnostics`` or other private subtrees.
    """
    default = _home_directory() / ".cache" / "lcrc-release-build" / project_cache_key(repo)
    value = _configured_directory(WORK_ENV, default)
    root = _external_directory(value, repo, "Release work", public_dir)
    if target is not None:
        root = _external_directory(root / _target_component(target), repo, "Release work", public_dir)
    return root


def default_release_environment(
    repo: Path = REPO, target: str = "macos-arm64", *, public_dir: Path | None = None,
) -> Path:
    """Shared, independently prepared Python environment for a native target."""
    path = build_tool_root(repo, public_dir=public_dir) / "python" / _target_component(target) / "venv"
    return _external_directory(path, repo, "Release Python environment", public_dir)

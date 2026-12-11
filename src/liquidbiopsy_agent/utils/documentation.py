"""The documentation publication boundary shared by builds and audits."""
from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path

import yaml


def document_is_excluded(relative_path: Path, config: dict) -> bool:
    name = relative_path.as_posix()
    return any(fnmatchcase(name, pattern.strip())
               for pattern in config.get("exclude_docs", "").splitlines()
               if pattern.strip())


def public_documentation_paths(repo_root: Path):
    """Audit the same source pages that the bilingual site actually publishes."""
    config_path = repo_root / "mkdocs.yml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
    config = config or {}
    docs = repo_root / "docs"
    if docs.is_dir():
        for path in sorted(docs.rglob("*.md")):
            if path.is_file() and not document_is_excluded(path.relative_to(docs), config):
                yield path

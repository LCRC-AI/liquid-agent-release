"""Read-only runtime resources shared by source and compiled installations."""
from __future__ import annotations

import importlib.metadata
import json
import os
from pathlib import Path
import sys
import tomllib


def is_packaged() -> bool:
    """Recognize a compiled runtime without treating its executable as Python."""
    return bool(
        globals().get("__compiled__")
        or getattr(sys, "frozen", False)
        or os.getenv("LIQUID_AGENT_PACKAGED") == "1"
        or os.getenv("LIQUID_AGENT_RESOURCE_ROOT")
        or os.getenv("LIQUID_AGENT_PACKAGED_ROOT")
    )


def application_root() -> Path:
    """Return the repository or the release's Resources/liquid-agent folder."""
    override = os.getenv("LIQUID_AGENT_RESOURCE_ROOT") or os.getenv("LIQUID_AGENT_PACKAGED_ROOT")
    if override:
        root = Path(override).expanduser()
        if not root.is_absolute():
            raise ValueError("LIQUID_AGENT_RESOURCE_ROOT must be an absolute directory.")
        return root.resolve()

    if is_packaged():
        for executable in (Path(sys.executable), Path(sys.argv[0])):
            executable = executable.expanduser().resolve()
            for parent in executable.parents:
                if parent.name == "Contents" and parent.parent.suffix == ".app":
                    return parent / "Resources" / "liquid-agent"
                if (parent / "build-info.json").is_file():
                    return parent
        # Standalone layouts also put resources next to the native directory.
        binary_root = Path(sys.executable).resolve().parent
        return binary_root.parent if binary_root.name == "native" else binary_root
    return Path(__file__).resolve().parents[2]


def build_information() -> dict:
    try:
        value = json.loads((application_root() / "build-info.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def application_version() -> str:
    """Use release metadata even when Python distribution metadata is absent."""
    if is_packaged():
        version = build_information().get("version")
        if isinstance(version, str) and version.strip():
            return version.strip()
    try:
        return importlib.metadata.version("liquidbiopsy-agent")
    except importlib.metadata.PackageNotFoundError:
        try:
            value = tomllib.loads((application_root() / "pyproject.toml").read_text(encoding="utf-8"))
            return str(value["project"]["version"])
        except (OSError, ValueError, KeyError, TypeError):
            return "0.1.0"

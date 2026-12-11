"""Data-root storage for task state; credentials and skills stay separate."""
from __future__ import annotations

import os
import json
import shutil
import tempfile
import threading
from pathlib import Path

from .llm import get_user_config_dir
from liquidbiopsy_agent.utils.storage import get_data_root

_MIGRATION_LOCK = threading.RLock()


class TaskStorageUnavailable(FileNotFoundError):
    """The selected task store is offline; never fall back to another disk."""


def task_state_root() -> Path:
    if os.getenv('LIQUID_AGENT_USER_DATA_DIR'):
        return get_user_config_dir() / 'tasks'
    explicit = os.getenv("LIQUID_BIOPSY_TASK_STATE_ROOT")
    if explicit:
        return Path(explicit).expanduser().resolve()
    if any(os.getenv(key) for key in ("LIQUID_BIOPSY_DATA_ROOT", "LIQUID_BIOPSY_DATA_ROOT_MACOS",
                                      "LIQUID_BIOPSY_DATA_ROOT_WINDOWS", "LIQUID_BIOPSY_DATA_ROOT_UBUNTU")):
        return get_data_root() / ".liquid-agent"
    # Remember the chosen disk, rather than silently starting a new local store
    # when a previously selected removable disk is disconnected.
    location = get_user_config_dir() / "task-storage-location.json"
    with _MIGRATION_LOCK:
        if location.is_file():
            root = Path(json.loads(location.read_text())["data_root"])
            if not root.is_dir():
                raise TaskStorageUnavailable(
                    f"The task data disk is unavailable: {root}. Reconnect it and retry. "
                    "No conversation or output files were changed."
                )
        else:
            # New installations keep app state on the local user disk. Each
            # conversation independently records the input folders it selects.
            return get_user_config_dir() / 'tasks'
        return root / ".liquid-agent"


def runtime_state_dir(name: str) -> Path:
    """Move a legacy runtime directory once, when starting the new service."""
    if name not in {"codex-runtime", "langgraph"}:
        raise ValueError("Unknown task runtime directory.")
    target = task_state_root() / name
    legacy = get_user_config_dir() / name
    with _MIGRATION_LOCK:
        if not target.exists() and legacy.is_dir():
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = Path(tempfile.mkdtemp(dir=target.parent, prefix=f".migrate-{name}-"))
            try:
                shutil.copytree(legacy, temporary, dirs_exist_ok=True)
                os.replace(temporary, target)
                shutil.rmtree(legacy)
            finally:
                if temporary.exists():
                    shutil.rmtree(temporary)
    return target

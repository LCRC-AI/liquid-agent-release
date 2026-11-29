"""Conversation ownership for generated data, independent of input directories."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

from .llm import get_user_config_dir
from .task_storage import task_state_root


_CURRENT: ContextVar[str | None] = ContextVar("liquid_conversation", default=None)
_LOCK = threading.RLock()


def remove_generated_tree(path: Path) -> None:
    """Remove an already-owned tree, tolerating disappearing macOS sidecars.

    exFAT can remove ._name when name is removed. Python 3.12's rmtree may
    still have that sidecar in its directory snapshot. Permission and I/O
    failures must propagate; only an already absent entry is successful.
    """
    def onerror(function, name, error):
        if not isinstance(error[1], FileNotFoundError):
            raise error[1]
    shutil.rmtree(_filesystem_path(path, force=True), onerror=onerror)


def identity(value: str) -> str:
    if not value or len(value) > 256:
        raise ValueError("A conversation ID of 1-256 characters is required.")
    return hashlib.sha256(value.encode()).hexdigest()


def _filesystem_path(path: str | Path, *, force: bool = False) -> str:
    value = os.path.abspath(path)
    if os.name != "nt" or value.startswith("\\\\?\\") or (not force and len(value) < 248):
        return value
    if value.startswith("\\\\"):
        return "\\\\?\\UNC\\" + value[2:]
    return "\\\\?\\" + value


def _atomic(path: Path, payload: dict[str, Any]) -> None:
    parent = Path(_filesystem_path(path.parent))
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(dir=parent, prefix=".pending-")
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(payload, stream, ensure_ascii=False)
        os.replace(_filesystem_path(temporary), _filesystem_path(path))
    finally:
        Path(temporary).unlink(missing_ok=True)


def current_conversation() -> str | None:
    return _CURRENT.get()


class ConversationStore:
    def __init__(self) -> None:
        self.root = task_state_root() / "conversation-index"
        self.legacy_root = get_user_config_dir() / "conversations"

    def _path(self, thread_id: str, status: str = "active") -> Path:
        folder = {"active": "active", "trashed": "trash", "deleted": "deleted"}[status]
        return self.root / folder / (identity(thread_id) + ".json")

    def _save(self, record: dict[str, Any]) -> None:
        target = self._path(record["id"], record["status"])
        _atomic(target, record if record["status"] != "deleted" else {"status": "deleted"})
        for status in ("active", "trashed", "deleted"):
            path = self._path(record["id"], status)
            if path != target:
                path.unlink(missing_ok=True)

    def _migrate(self, thread_id: str) -> None:
        legacy = self.legacy_root / (identity(thread_id) + ".json")
        if not legacy.is_file():
            return
        # A data-disk record (especially a deletion guard) always wins over old caches.
        if not any(self._path(thread_id, state).exists() for state in ("active", "trashed", "deleted")):
            record = json.loads(legacy.read_text())
            if record.get("id") != thread_id:
                raise ValueError("Conversation record identity mismatch.")
            self._save(record)
        legacy.unlink()

    def read(self, thread_id: str) -> dict[str, Any] | None:
        with _LOCK:
            self._migrate(thread_id)
            # Prefer a deletion/Trash record if a crash interrupted an index move.
            for status in ("deleted", "trashed", "active"):
                path = self._path(thread_id, status)
                if not path.exists():
                    continue
                if status == "deleted":
                    return {"id": thread_id, "status": "deleted"}
                value = json.loads(path.read_text())
                if value.get("id") != thread_id:
                    raise ValueError("Conversation record identity mismatch.")
                return value
            return None

    def ensure(self, thread_id: str) -> dict[str, Any]:
        with _LOCK:
            record = self.read(thread_id)
            if record is None:
                output_base = (self.root.parent / "conversations" if os.getenv('LIQUID_AGENT_USER_DATA_DIR') else
                               Path(os.environ.get("LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT") or
                                    self.root.parent / "conversations")).expanduser().resolve()
                record = {"id": thread_id, "status": "active", "sources": [],
                          "created_at": datetime.now(timezone.utc).isoformat(),
                          "output_root": str(output_base / identity(thread_id))}
                self._save(record)
            if record["status"] != "active":
                raise ValueError("This conversation is in Trash or permanently deleted. Restore it or start a new chat.")
            return record

    def source_workspace(self, thread_id: str, source: str | Path) -> Path:
        source_path = str(Path(source).expanduser().resolve())
        with _LOCK:
            record = self.ensure(thread_id)
            for item in record["sources"]:
                if item["path"] == source_path:
                    return Path(item["workspace"])
            owned = Path(record["output_root"])
            owned.mkdir(parents=True, exist_ok=True, mode=0o700)
            _atomic(owned / ".owner.json", {"id": thread_id})
            workspace = owned / "sources" / hashlib.sha256(source_path.encode()).hexdigest()[:20] / "workspace"
            workspace.mkdir(parents=True, exist_ok=True)
            record["sources"].append({"path": source_path, "workspace": str(workspace)})
            self._save(record)
            return workspace

    def output_root(self, thread_id: str) -> Path:
        with _LOCK:
            root = Path(self.ensure(thread_id)["output_root"])
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            _atomic(root / ".owner.json", {"id": thread_id})
            return root

    def workspaces(self, thread_id: str) -> list[Path]:
        return [Path(item["workspace"]) for item in self.ensure(thread_id)["sources"]]

    def list(self, *, status: str = "active") -> list[dict[str, Any]]:
        with _LOCK:
            for legacy in self.legacy_root.glob("*.json"):
                if not re.fullmatch(r"[0-9a-f]{64}", legacy.stem):
                    continue
                value = json.loads(legacy.read_text())
                if legacy.stem == identity(value["id"]):
                    self._migrate(value["id"])
            folder = {"active": "active", "trashed": "trash", "deleted": "deleted"}[status]
            records = []
            for path in sorted((self.root / folder).glob("*.json")):
                # macOS creates binary AppleDouble sidecars on external data disks.
                if not re.fullmatch(r"[0-9a-f]{64}", path.stem):
                    continue
                value = json.loads(path.read_text())
                if "id" in value:
                    current = self.read(value["id"])
                    if current and current["status"] == status:
                        records.append(current)
            return records

    def for_source(self, source: str | Path) -> list[str]:
        path = str(Path(source).expanduser().resolve())
        return [r["id"] for r in self.list() if any(s["path"] == path for s in r["sources"])]

    @staticmethod
    def _validate_owned(path: Path, thread_id: str) -> None:
        marker = path / ".owner.json"
        if (path.resolve() != path or path.name != identity(thread_id)
                or not marker.is_file() or marker.is_symlink()):
            raise ValueError("Refusing to move or delete an unowned output directory.")
        if json.loads(marker.read_text()).get("id") != thread_id:
            raise ValueError("Output ownership mismatch; nothing was deleted.")

    def trash(self, thread_id: str, snapshot: dict[str, Any] | None = None,
              *, move_outputs: bool = True) -> dict[str, Any]:
        with _LOCK:
            record = self.read(thread_id) or self.ensure(thread_id)
            if record["status"] == "deleted":
                raise ValueError("This conversation was permanently deleted.")
            record.update(status="trashed", deleted_at=datetime.now(timezone.utc).isoformat())
            if snapshot is not None:
                if snapshot.get("id") != thread_id:
                    raise ValueError("Conversation snapshot identity mismatch.")
                record["snapshot"] = snapshot
            self._save(record)
            return self.finish_trash(thread_id) if move_outputs else record

    def finish_trash(self, thread_id: str) -> dict[str, Any]:
        """Move the entire owned tree, after the caller has drained its writers.

        Persist the destination before renaming. Retrying after a disconnect or
        process crash can then distinguish a completed move from missing data.
        Keep original paths in snapshots/checkpoints so Restore needs no rewrites.
        """
        with _LOCK:
            record = self.read(thread_id)
            if not record or record["status"] != "trashed":
                raise ValueError("Only a trashed conversation can move its outputs.")
            if record.get("purge_started"):
                raise ValueError("Permanent deletion has started. Retry permanent deletion to finish.")
            owned = Path(record["output_root"])
            target = owned.parent.parent / "trash" / "conversations" / identity(thread_id)
            if record.get("trash_output_root") not in (None, str(target)):
                raise ValueError("Trash output location mismatch.")
            if "trash_output_root" not in record:
                if owned.exists() or owned.is_symlink():
                    self._validate_owned(owned, thread_id)
                record["trash_output_root"] = str(target)
                record["trash_outputs_present"] = owned.exists() or bool(record.get("sources"))
                self._save(record)
            if target.exists() or target.is_symlink():
                self._validate_owned(target, thread_id)
                if owned.exists() or owned.is_symlink():
                    raise ValueError("Both original and Trash outputs exist. Nothing was overwritten.")
            elif owned.exists() or owned.is_symlink():
                self._validate_owned(owned, thread_id)
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                if target.parent.resolve() != target.parent:
                    raise ValueError("Refusing to move outputs through a symlink.")
                owned.rename(target)
            elif record["trash_outputs_present"]:
                raise FileNotFoundError("Conversation outputs are unavailable. Reconnect their disk and retry.")
            return record

    def restore(self, thread_id: str) -> dict[str, Any]:
        with _LOCK:
            record = self.read(thread_id)
            if record is None or record["status"] != "trashed":
                raise ValueError("Only a trashed conversation can be restored.")
            record = self.finish_trash(thread_id)
            owned = Path(record["output_root"])
            target = Path(record["trash_output_root"])
            if target.exists():
                self._validate_owned(target, thread_id)
                if owned.exists() or owned.is_symlink():
                    raise ValueError("Original outputs already exist. Nothing was overwritten.")
                owned.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                if owned.parent.resolve() != owned.parent:
                    raise ValueError("Refusing to restore outputs through a symlink.")
                target.rename(owned)
            record["status"] = "active"
            record.pop("deleted_at", None)
            record.pop("trash_output_root", None)
            record.pop("trash_outputs_present", None)
            self._save(record)
            return record

    def begin_purge(self, thread_id: str) -> dict[str, Any]:
        """Make deletion intent durable before deleting either runtime or outputs."""
        with _LOCK:
            record = self.read(thread_id)
            if record is None or record["status"] != "trashed":
                raise ValueError("Move the conversation to Trash before permanent deletion.")
            if not record.get("purge_started"):
                record = self.finish_trash(thread_id)
                record["purge_started"] = True
                self._save(record)
            return record

    def purge(self, thread_id: str) -> None:
        with _LOCK:
            record = self.begin_purge(thread_id)
            from liquidbiopsy_agent.user_storage import config_root
            if (config_root() / "behavior-learning").exists():
                from .behavior_runtime import cancel_background, release_foreground
                from .behavior_learning import invalidate_source
                cancel_background()
                try:
                    invalidate_source(thread_id, permanent=True)
                finally:
                    release_foreground()
            owned = Path(record["trash_output_root"])
            if owned.exists() or owned.is_symlink():
                marker = owned / ".owner.json"
                if marker.exists() or marker.is_symlink():
                    self._validate_owned(owned, thread_id)
                    # Keep the ownership marker until every payload is gone so
                    # an interrupted purge can safely resume.
                    for child in owned.iterdir():
                        if child.name == ".owner.json":
                            continue
                        if child.is_dir() and not child.is_symlink():
                            remove_generated_tree(child)
                        else:
                            child.unlink(missing_ok=True)
                    marker.unlink()
                elif owned.resolve() != owned or owned.name != identity(thread_id) or any(owned.iterdir()):
                    raise ValueError("Refusing to delete unowned remaining outputs.")
                owned.rmdir()
            elif record.get("trash_outputs_present") and not owned.parent.is_dir():
                raise FileNotFoundError("Trash disk is unavailable. Reconnect it and retry permanent deletion.")
            # The full index is removed. Only an opaque hash guard blocks late writers.
            self._save({"id": thread_id, "status": "deleted"})


@contextmanager
def conversation_scope(thread_id: str) -> Iterator[None]:
    ConversationStore().ensure(thread_id)
    token = _CURRENT.set(thread_id)
    try:
        yield
    finally:
        _CURRENT.reset(token)


def scoped_thread(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with conversation_scope(kwargs["thread_id"]):
            return function(*args, **kwargs)
    return wrapped


def new_conversation(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with conversation_scope(str(uuid4())):
            return function(*args, **kwargs)
    return wrapped

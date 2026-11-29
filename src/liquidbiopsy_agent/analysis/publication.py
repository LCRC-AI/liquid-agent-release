"""Publish exclusively owned flat scientific outputs without replacing a run.

macOS ExFAT does not support exclusive directory rename. Its fallback reserves
the destination exclusively, copies verified artifacts, and publishes the
completion marker last. Consumers must require that marker and artifact hashes.
"""
from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Callable
from uuid import uuid4


def remove_generated_tree(path: Path) -> None:
    """Only for a caller-owned generated tree, never an input or shared root."""
    path = Path(path).absolute()
    if path.is_symlink():
        raise ValueError("Generated tree cleanup does not follow symlinks.")
    def onerror(function, filename, info):
        # ExFAT can remove an AppleDouble sidecar when its primary is unlinked.
        if not isinstance(info[1], FileNotFoundError) or not Path(filename).absolute().is_relative_to(path):
            raise info[1]
    if path.exists():
        shutil.rmtree(path, onerror=onerror)
        if path.exists() or path.is_symlink():
            raise RuntimeError("The owned generated tree was not completely removed.")


def _hash(path: Path, check: Callable[[], None] | None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024**2), b""):
            if check:
                check()
            digest.update(chunk)
    return digest.hexdigest()


def _exclusive_rename(source: Path, target: Path) -> bool:
    """Return False only for an unavailable filesystem/platform primitive."""
    if os.name == "nt":
        os.rename(source, target)
        return True
    library = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin" and hasattr(library, "renamex_np"):
        function = library.renamex_np
        function.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        function.restype = ctypes.c_int
        result = function(os.fsencode(source), os.fsencode(target), 0x00000004)
    elif sys.platform.startswith("linux") and hasattr(library, "renameat2"):
        function = library.renameat2
        function.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        function.restype = ctypes.c_int
        result = function(-100, os.fsencode(source), -100, os.fsencode(target), 1)
    else:
        return False
    if result == 0:
        return True
    code = ctypes.get_errno()
    if code in (errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP):
        return False
    raise OSError(code, os.strerror(code), str(target))


def publish_new_directory(staging: Path, output: Path, check: Callable[[], None] | None = None) -> None:
    """Publish a new flat output; existing targets, including empty ones, fail."""
    staging, output = Path(staging).absolute(), Path(output).absolute()
    if staging.is_symlink() or not staging.is_dir() or staging == output or output.is_relative_to(staging):
        raise ValueError("Publication requires a distinct caller-owned staging directory.")
    marker = staging / ".complete.json"
    if marker.is_symlink() or not marker.is_file() or not 0 < marker.stat().st_size <= 64000:
        raise ValueError("A bounded regular completion marker is required.")
    completion = json.loads(marker.read_text(encoding="utf-8"))
    if not isinstance(completion, dict):
        raise ValueError("Completion metadata must be an object.")
    paths = {}
    for path in staging.iterdir():
        if path == marker:
            continue
        if path.name.startswith("._") and path.is_file() and not path.is_symlink():
            primary = staging / path.name[2:]
            with path.open("rb") as stream:
                sidecar = primary.is_file() and stream.read(4) == b"\x00\x05\x16\x07"
            if sidecar:
                path.unlink()
                continue
        if path.name.startswith(".") or path.is_symlink() or not path.is_file():
            raise ValueError("Only flat regular scientific artifacts may be published.")
        paths[path.name] = path
    if not 1 <= len(paths) <= 64 or sum(p.stat().st_size for p in paths.values()) > 3 * 1024**3:
        raise ValueError("Scientific publication exceeds its artifact/byte budget.")
    hashes = {name: _hash(path, check) for name, path in paths.items()}
    if completion.get("artifact_sha256") is not None and completion["artifact_sha256"] != hashes:
        raise RuntimeError("Artifacts differ from the reviewed completion hashes.")
    completion["artifact_sha256"] = hashes
    marker.write_text(json.dumps(completion, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if check:
        check()
    if _exclusive_rename(staging, output):
        return
    output.mkdir(mode=0o700)  # Atomic exclusive reservation, including ExFAT.
    owned = []
    try:
        for name, digest in hashes.items():
            source, target = paths[name], output / name
            if source.is_symlink() or _hash(source, check) != digest:
                raise RuntimeError("A staged scientific artifact changed before publication.")
            with source.open("rb") as reader, target.open("xb") as writer:
                owned.append(target)
                for chunk in iter(lambda: reader.read(1024**2), b""):
                    if check:
                        check()
                    writer.write(chunk)
            if _hash(target, check) != digest:
                raise RuntimeError("A published scientific artifact failed hash verification.")
        if check:
            check()
        pending = output / (".complete.publish-" + uuid4().hex)
        with pending.open("xb") as stream:
            owned.append(pending)
            stream.write(marker.read_bytes())
            stream.flush()
            os.fsync(stream.fileno())
        final = output / ".complete.json"
        if final.exists() or final.is_symlink():
            raise RuntimeError("A completion marker unexpectedly appeared in the owned destination.")
        # The reserved directory has one writer; completion becomes visible last.
        pending.rename(final)
        owned.append(final)
        remove_generated_tree(staging)
    except BaseException:
        for path in reversed(owned):
            path.unlink(missing_ok=True)
        try:
            output.rmdir()
        except OSError:
            pass  # Preserve unexpected foreign files; never recursively delete.
        raise

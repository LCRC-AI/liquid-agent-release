"""Record and retire exact, project-owned Nuitka output after accepted export."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import time

from release_paths import _external_directory, project_cache_key


REPO = Path(__file__).resolve().parents[2]
PRODUCT = "ai.lcrc.liquid-agent.compiler-output"
MARKER = ".liquid-agent-compiler-output.json"


def digest(path: Path) -> str:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"Compiler record must be an ordinary file: {path}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def output_root(work_dir: Path) -> Path:
    raw = Path(work_dir).expanduser().absolute()
    for path in (raw, *raw.parents, raw / "nuitka"):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("Compiler output must not have symlink/junction ancestors.")
    return _external_directory(raw, REPO, "Compiler work") / "nuitka"


def project_identity() -> dict:
    return {"repository": str(REPO.resolve()), "cache_key": project_cache_key(REPO),
            "recipes": {name: digest(REPO / "scripts/release" / name)
                        for name in ("build_macos.py", "entry.py")}}


def read_marker(path: Path) -> dict:
    digest(path)
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Compiler output ownership marker must be a JSON mapping.")
    return value


def nuitka_static_source_root() -> Path | None:
    """Locate support source from this interpreter's installed Nuitka only."""
    spec = importlib.util.find_spec("nuitka")
    locations = list(spec.submodule_search_locations or ()) if spec is not None else []
    if len(locations) != 1:
        return None
    source = Path(locations[0]) / "build/static_src"
    return source.resolve() if source.is_dir() else None


def inventory(root: Path) -> list[dict]:
    allowed = {"entry.build", "entry.dist", MARKER}
    if not root.is_dir() or not {"entry.build", "entry.dist"}.issubset({path.name for path in root.iterdir()}):
        raise ValueError("Owned compiler output requires entry.build and entry.dist.")
    if any(path.name not in allowed for path in root.iterdir()):
        raise ValueError("Compiler output contains unowned root entries; all files were preserved.")
    for name in ("entry.build", "entry.dist"):
        if not stat.S_ISDIR((root / name).lstat().st_mode):
            raise ValueError("Compiler build/dist roots must be ordinary directories.")
    records = []
    pending = list(root.iterdir())
    while pending:
        path = pending.pop()
        if path == root / MARKER:
            continue
        if hasattr(path, "is_junction") and path.is_junction():
            raise ValueError("Compiler output contains a junction; all files were preserved.")
        info = path.lstat()
        record = {"path": path.relative_to(root).as_posix(), "mode": info.st_mode & 0o777}
        if stat.S_ISLNK(info.st_mode):
            try:
                target = path.resolve()
                confined = target.is_relative_to(root) and path.exists()
            except (RuntimeError, OSError) as error:
                raise ValueError("Compiler output contains an invalid symbolic link.") from error
            if not confined:
                # Nuitka links these generated-build support files to its own
                # installed source. Permit only files at this exact boundary;
                # do not read, inventory or descend into the external target.
                source = nuitka_static_source_root() if path.is_relative_to(root / "entry.build/static_src") else None
                if (source is None or not target.is_relative_to(source) or not target.exists()
                        or not stat.S_ISREG(target.lstat().st_mode)):
                    raise ValueError("Compiler output contains an escaping or broken symbolic link.")
                record["nuitka_static_source"] = True
            record.update(type="symlink", target=os.readlink(path))
        elif stat.S_ISDIR(info.st_mode):
            record["type"] = "directory"
            pending.extend(path.iterdir())
        elif stat.S_ISREG(info.st_mode):
            record.update(type="file", bytes=info.st_size, sha256=digest(path))
        else:
            raise ValueError("Compiler output contains an unsupported file type.")
        records.append(record)
    return sorted(records, key=lambda record: record["path"])


def record_compiler_output(work_dir: Path, dist: Path, metadata_dir: Path) -> dict:
    root = output_root(work_dir)
    if Path(os.path.abspath(Path(dist).expanduser())) != root / "entry.dist":
        return {"status": "skipped", "reason": "Explicit dist is outside owned compiler output.", "path": str(root)}
    records = inventory(root)
    binaries = [root / "entry.dist" / name for name in ("liquid-agent", "liquid-agent.exe")
                if (root / "entry.dist" / name).exists()]
    if len(binaries) != 1:
        raise ValueError("Owned compiler output must contain exactly one native executable.")
    marker = root / MARKER
    identity = project_identity()
    if marker.exists() or marker.is_symlink():
        previous = read_marker(marker)
        if (previous.get("product") != PRODUCT or previous.get("schema_version") != 1 or previous.get("root") != str(root)
                or not isinstance(previous.get("project"), dict) or previous["project"].get("repository") != identity["repository"]):
            raise ValueError("Existing compiler marker does not own this output.")
    result = {"schema_version": 1, "product": PRODUCT, "root": str(root), "project": identity,
              "binary": binaries[0].relative_to(root).as_posix(), "native_sha256": digest(binaries[0]),
              "inventory": records, "compiler_metadata": {name: digest(Path(metadata_dir) / name) for name in
                  ("compile-command.json", "compile-source-fingerprint.json", "nuitka-report.xml")}}
    temporary = marker.with_name(marker.name + ".staging-" + str(time.time_ns()))
    try:
        temporary.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, marker)
    finally:
        temporary.unlink(missing_ok=True)
    return result | {"status": "recorded", "marker": str(marker)}


def cleanup_compiler_output(work_dir: Path, expected_native_sha256: str) -> dict:
    root = output_root(work_dir)
    marker = root / MARKER
    if not marker.exists() and not marker.is_symlink():
        return {"status": "skipped", "reason": "No owned compiler output marker.", "path": str(root)}
    value = read_marker(marker)
    if (value.get("schema_version") != 1 or value.get("product") != PRODUCT or value.get("root") != str(root)
            or value.get("project") != project_identity()):
        raise ValueError("Compiler ownership, project or recipe identity changed; all files were preserved.")
    if not isinstance(expected_native_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_native_sha256):
        raise ValueError("Accepted native SHA256 must be provided before compiler cleanup.")
    if value.get("binary") not in {"entry.dist/liquid-agent", "entry.dist/liquid-agent.exe"}:
        raise ValueError("Compiler marker does not identify an owned native executable.")
    records = inventory(root)
    if records != value.get("inventory") or digest(root / value["binary"]) != expected_native_sha256 or value.get("native_sha256") != expected_native_sha256:
        raise ValueError("Compiler output changed or does not match the accepted native executable; all files were preserved.")
    result = {"status": "removed", "path": str(root), "native_sha256": expected_native_sha256,
              "bytes_removed": sum(record.get("bytes", 0) for record in records), "project": value["project"]}
    shutil.rmtree(root)
    return result

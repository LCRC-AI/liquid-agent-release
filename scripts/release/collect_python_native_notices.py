#!/usr/bin/env python3
"""Extract only upstream native license texts from a verified PBS full archive.

The install-only Python download omits its native component metadata. Keep this
matching full archive as a build input, never as a delivered application payload.
No interpreter, object library or Python source is extracted by this helper.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tarfile


def archive_members(archive: Path):
    import zstandard

    with archive.open("rb") as raw, zstandard.ZstdDecompressor().stream_reader(raw) as stream:
        with tarfile.open(fileobj=stream, mode="r|") as tar:
            for member in tar:
                yield tar, member


def read_regular(tar: tarfile.TarFile, member: tarfile.TarInfo) -> bytes:
    if not member.isfile() or member.size > 4 * 1024 * 1024:
        raise ValueError(f"License/metadata must be a small regular file: {member.name}")
    stream = tar.extractfile(member)
    if stream is None:
        raise ValueError(f"Unreadable archive member: {member.name}")
    content = stream.read()
    content.decode("utf-8")
    return content


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--python-version", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--allow-missing-license", action="append", default=[], help="Exact reviewed upstream missing reference; recorded, never fabricated")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{64}", args.sha256):
        parser.error("Expected a reviewed SHA-256 hex digest.")
    with args.archive.open("rb") as archive_stream:
        actual = hashlib.file_digest(archive_stream, "sha256").hexdigest()
    if actual != args.sha256:
        parser.error("Upstream archive SHA-256 mismatch; nothing was extracted.")
    metadata = None
    metadata_bytes = None
    for tar, member in archive_members(args.archive):
        if member.name == "python/PYTHON.json":
            metadata_bytes = read_regular(tar, member)
            metadata = json.loads(metadata_bytes)
            break
    if not metadata or metadata.get("python_version") != args.python_version or metadata.get("target_triple") != args.target:
        parser.error("The upstream metadata does not match the release interpreter/target.")
    paths = set()

    def collect_paths(value: object) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if key in {"license_path", "license_paths"}:
                    paths.update([child] if isinstance(child, str) else child or [])
                else:
                    collect_paths(child)
        elif isinstance(value, list):
            for child in value:
                collect_paths(child)

    collect_paths(metadata)
    for name in paths:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or path.suffix.lower() in {".py", ".pyc", ".c", ".h", ".so", ".dylib", ".a"}:
            parser.error(f"Unsafe license reference: {name}")
    output = args.output_dir.resolve()
    if output == Path(output.anchor) or output == Path.home() or output == Path(__file__).resolve().parents[2]:
        parser.error("Use a dedicated notice directory.")
    output.mkdir(parents=True, exist_ok=True)
    extracted = {}
    for tar, member in archive_members(args.archive):
        name = member.name.removeprefix("python/")
        if name not in paths:
            continue
        content = read_regular(tar, member)
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.read_bytes() != content:
            parser.error(f"Existing notice differs; review before replacing: {target}")
        target.write_bytes(content)
        extracted[name] = {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    missing = paths - set(extracted)
    if missing != set(args.allow_missing_license):
        parser.error(f"Missing upstream license files require an exact explicit review: {sorted(missing)}")
    # Preserve the original distribution map to expose built-in/static extension
    # linkage and licenses which pip's distribution metadata cannot inventory.
    (output / "PBS-PYTHON.json").write_bytes(metadata_bytes)
    inventory = {
        "schema": 1, "upstream": "astral-sh/python-build-standalone",
        "source_url": args.source_url, "archive_sha256": actual,
        "python_version": args.python_version, "target_triple": args.target,
        "full_distribution_inventory_not_shipped_module_list": True,
        "license_files": extracted,
        "missing_upstream_license_references": sorted(missing),
        "note": "Includes notices for the complete matching Python distribution, including optional components not shipped. Native linkage still requires per-target auditing.",
    }
    (output / "native-runtime-notices.json").write_text(json.dumps(inventory, indent=2) + "\n", encoding="utf-8")
    print(f"Preserved {len(extracted)} exact upstream native license texts in {output}")


if __name__ == "__main__":
    main()

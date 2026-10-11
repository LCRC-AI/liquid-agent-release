#!/usr/bin/env python3
"""Prune identified build artifacts after the verified user package succeeds."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import plistlib
import re
import shutil
import tempfile
import time

from build_distribution import _directory, _inventory, _ordinary_path, _read_json, _verified_file, digest
from finalize_release import artifact_binding, validate_posix_kit
from release_paths import build_work_root


REPO = Path(__file__).resolve().parents[2]
PLATFORMS = {"macos-arm64", "linux-x64", "linux-arm64", "windows-x64", "windows-arm64"}


def _tree(root: Path) -> dict:
    """Exact files/directories, allowing only contained non-dangling links."""
    _ordinary_path(root)
    if not root.is_dir():
        raise ValueError(f"Expected an ordinary generated directory: {root}")
    records = {}
    # Check each entry before descending: rglob can follow Windows junctions,
    # and sorting its complete result would inspect their external targets.
    pending = list(root.iterdir())
    while pending:
        path = pending.pop()
        name = path.relative_to(root).as_posix()
        if hasattr(path, "is_junction") and path.is_junction():
            raise ValueError(f"Generated junction was preserved: {path}")
        if path.is_symlink():
            target = path.resolve()
            if not path.exists() or not target.is_relative_to(root):
                raise ValueError(f"Escaping/dangling generated link was preserved: {path}")
            records[name] = ("link", target.relative_to(root).as_posix())
        elif path.is_file():
            records[name] = ("file", digest(path))
        elif path.is_dir():
            records[name] = ("directory",)
            pending.extend(path.iterdir())
        else:
            raise ValueError(f"Unsupported generated special file was preserved: {path}")
    return records


def _simple_name(name: object) -> str:
    if (not isinstance(name, str) or not name or name in {".", ".."} or Path(name).name != name
            or "\\" in name or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        raise ValueError("Generated artifact names must be simple safe filenames.")
    return name


def _kit_export(path: Path, expected: dict | None = None) -> tuple[Path, dict, list[Path]]:
    _ordinary_path(path)
    record = _read_json(path / "manifest.json")
    kit = path / _simple_name(Path(str(record.get("kit", ""))).name)
    inner = validate_posix_kit(kit)
    if inner.get("release_id") != record.get("release_id"):
        raise ValueError("Private kit export identity changed; all files were preserved.")
    if expected is not None and artifact_binding(kit) != expected:
        raise ValueError("Private exploded kit differs from the accepted release; all files were preserved.")
    archives = []
    records = record.get("archives")
    if not isinstance(records, dict) or not records:
        raise ValueError("Private kit export lacks an owned archive inventory.")
    for name, checksum in records.items():
        name = _simple_name(name)
        if not name.endswith((".zip", ".tar.gz")):
            raise ValueError("Private kit inventory contains an unexpected archive.")
        archives.append(_verified_file(path, name, checksum))
    allowed = {kit.name, "manifest.json", "SHA256SUMS", *records}
    for item in path.iterdir():
        if item.is_symlink() or (item.name not in allowed and not (item.name == ".DS_Store" and item.is_file())):
            raise ValueError("Private kit output contains unrelated paths; all files were preserved.")
    return kit, inner, archives


def _app(app: Path, runtime_trees: list[dict], version: str, platform_name: str) -> None:
    _ordinary_path(app)
    runtime = app / "Contents/Resources/liquid-agent"
    info = _read_json(runtime / "build-info.json")
    if info.get("name") != "LIQUID-Agent" or info.get("version") != version or info.get("platform") != platform_name:
        raise ValueError("Application backup ownership did not match; all files were preserved.")
    if _tree(runtime) not in runtime_trees:
        raise ValueError("Application runtime has no matching immutable kit inventory; all files were preserved.")
    plist = app / "Contents/Info.plist"
    _ordinary_path(plist)
    with plist.open("rb") as source:
        metadata = plistlib.load(source)
    if metadata.get("CFBundleIdentifier") != "ai.lcrc.liquid-agent" or metadata.get("CFBundleShortVersionString") != version:
        raise ValueError("Application bundle ownership did not match; all files were preserved.")
    allowed = {"Contents", "Contents/Info.plist", "Contents/MacOS", "Contents/MacOS/liquid-agent",
               "Contents/Resources", "Contents/Resources/LIQUID-Agent.icns", "Contents/_CodeSignature",
               *["Contents/_CodeSignature/" + name for name in ("CodeResources", "CodeDirectory", "CodeSignature", "CodeRequirements")]}
    for item in app.rglob("*"):
        name = item.relative_to(app).as_posix()
        if name == "Contents/Resources/liquid-agent" or name.startswith("Contents/Resources/liquid-agent/"):
            continue
        if name not in allowed or item.is_symlink() or not (item.is_dir() or item.is_file()):
            raise ValueError("Application bundle contains unrelated paths; all files were preserved.")


def _history(path: Path, receipt: dict) -> None:
    _ordinary_path(path)
    inventories = {row["path"]: row["files"] for row in receipt.get("distribution_history", [])}
    for item in path.iterdir():
        if item.name == ".DS_Store" and item.is_file() and not item.is_symlink():
            continue
        _ordinary_path(item)
        expected = inventories.get(str(item))
        if expected is None and _inventory(item) == receipt["files"]:
            expected = receipt["files"]
        if expected is None or _inventory(item) != expected:
            raise ValueError("Unrecorded or changed distribution history was preserved.")


def _owned_empty_previous_checksum(path: Path, manifest: dict) -> bool:
    """Recognize the exact no-app-archives candidate emitted before finalize.

    build_macos writes one newline for its empty archive list. Finalization
    preserves that original record under a numeric history name. This is not a
    general blank-line exception: the accepted checksum file still needs real
    records, and only one same-native, empty Mac candidate may support history.
    """
    if (not re.fullmatch(r"SHA256SUMS\.previous-[0-9]+", path.name)
            or manifest.get("platform") != "macos-arm64" or path.read_bytes() != b"\n"):
        return False
    binding = manifest.get("artifact_binding")
    native = binding.get("native_sha256") if isinstance(binding, dict) else None
    if not isinstance(native, str) or not re.fullmatch(r"[0-9a-f]{64}", native):
        return False
    empty_checksums, candidates = [], []
    for item in path.parent.iterdir():
        if re.fullmatch(r"SHA256SUMS\.previous-[0-9]+", item.name):
            _ordinary_path(item)
            if item.is_file() and item.read_bytes() == b"\n":
                empty_checksums.append(item)
        elif re.fullmatch(r"manifest\.json\.previous-[0-9]+", item.name):
            previous = _read_json(item)
            if (previous.get("name") == "LIQUID-Agent"
                    and previous.get("version") == manifest.get("version")
                    and previous.get("platform") == "macos-arm64"
                    and previous.get("native_app") == "LIQUID-Agent.app"
                    and "release_status" not in previous
                    and previous.get("files") == []
                    and previous.get("compiled_native_input_sha256") == native):
                candidates.append(item)
    return empty_checksums == [path] and len(candidates) == 1


def cleanup_release_build(internal_output: Path, destination: Path, receipt: dict, *, records_dir: Path | None = None,
                          extra_intermediates: tuple[Path, ...] = (), preserve_names: tuple[str, ...] = ()) -> dict:
    """Save small evidence and delete only preflight-verified generated paths."""
    internal_output, destination = _directory(internal_output), _directory(destination)
    if internal_output == destination or internal_output.is_relative_to(destination) or destination.is_relative_to(internal_output):
        raise ValueError("Private build cleanup must remain separate from public downloads.")
    if extra_intermediates:
        raise ValueError("Extra compiler/tool paths require separate ownership assessment; they were preserved.")
    if (not isinstance(receipt, dict) or receipt.get("destination") != str(destination)
            or not isinstance(receipt.get("files"), list) or len(receipt["files"]) != 3
            or _inventory(destination) != receipt["files"]):
        raise ValueError("Public distribution differs from its successful export receipt; nothing was removed.")
    manifest = _read_json(internal_output / "manifest.json")
    version, platform_name = manifest.get("version"), manifest.get("platform")
    if (manifest.get("release_status") != "accepted" or platform_name not in PLATFORMS
            or not isinstance(version, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", version)
            or receipt.get("version") != version or receipt.get("platform") != platform_name
            or receipt.get("release_id") != manifest.get("cli_kit_release_id")):
        raise ValueError("Cleanup requires the successfully exported finalized build identity.")
    if receipt.get("accepted_manifest_sha256") and digest(internal_output / "manifest.json") != receipt["accepted_manifest_sha256"]:
        raise ValueError("Accepted private build metadata changed after export; nothing was removed.")
    records_root = _directory(records_dir or build_work_root(REPO) / "release-records")
    for source in (internal_output, destination):
        if records_root == source or records_root.is_relative_to(source) or source.is_relative_to(records_root):
            raise ValueError("Small release records must remain outside disposable artifacts and public downloads.")
    keep = {_simple_name(name) for name in preserve_names}
    files = manifest.get("files", [])
    verified_archives = {_verified_file(internal_output, row.get("name"), row.get("sha256")) for row in files if isinstance(row, dict)}
    if not verified_archives:
        raise ValueError("Accepted build has no verified generated archive inventory.")
    evidence = [(internal_output / "manifest.json", Path("manifest.json"))]
    kit_roots, runtime_trees = [], []
    generated, handled = [], {"manifest.json"}
    windows = platform_name.startswith("windows-")
    if windows:
        from build_windows_distribution import validate_windows_kit, windows_artifact_binding
        export = _read_json(internal_output / "windows-kit.json")
        kit = internal_output / _simple_name(Path(str(export.get("kit", ""))).name)
        inner = validate_windows_kit(kit)
        if windows_artifact_binding(kit) != manifest.get("artifact_binding") or inner.get("release_id") != export.get("release_id"):
            raise ValueError("Windows exploded kit differs from the accepted release.")
        for name, checksum in export.get("archives", {}).items():
            if _verified_file(internal_output, _simple_name(name), checksum) not in verified_archives:
                raise ValueError("Windows duplicate archive is not identified by the accepted build.")
        kit_roots.append(kit)
        runtime_trees.append(_tree(kit / "runtime"))
        evidence.extend((kit / name, Path("kit-records") / name) for name in ("manifest.json", "SHA256SUMS", "payload-manifest.json"))
        evidence.append((internal_output / "windows-kit.json", Path("windows-kit.json")))
        generated.append(kit)
        handled.update({kit.name, "windows-kit.json"})
    else:
        candidates = sorted([path for path in internal_output.iterdir() if path.name == "cli-kit" or re.fullmatch(r"cli-kit\.previous-[0-9]+", path.name)],
                            key=lambda path: (path.name != "cli-kit", path.name))
        for candidate in candidates:
            kit, inner, archives = _kit_export(candidate, manifest.get("artifact_binding") if candidate.name == "cli-kit" else None)
            if inner.get("version") != version or inner.get("platform") != platform_name:
                raise ValueError("Previous kit ownership does not match this release.")
            kit_roots.append(kit)
            runtime_trees.append(_tree(kit / "runtime"))
            evidence.extend((candidate / name, Path(candidate.name) / name) for name in ("manifest.json", "SHA256SUMS"))
            evidence.extend((kit / name, Path(candidate.name) / "kit-records" / name) for name in ("manifest.json", "SHA256SUMS", "RUNTIME-INVENTORY", ".liquid-agent-cli-release"))
            generated.append(candidate)
            handled.add(candidate.name)
        if not any(path.name == "cli-kit" for path in candidates):
            raise ValueError("Cleanup requires the identified accepted exploded kit.")
    runtime = kit_roots[0] / "runtime"
    # These files are generated by the app installer template, rather than
    # scientific results. Verify exact bytes before considering them disposable.
    mac_user_files = {}
    if platform_name == "macos-arm64":
        from build_macos import write_user_files
        with tempfile.TemporaryDirectory(prefix="liquid-cleanup-template-") as temporary:
            write_user_files(Path(temporary), version)
            mac_user_files = {path.name: path.read_bytes() for path in Path(temporary).iterdir()}
    for item in internal_output.iterdir():
        name = item.name
        if name in handled:
            continue
        _ordinary_path(item)
        if name == "build-reports":
            if not item.is_dir():
                raise ValueError("Build reports are not an ordinary directory.")
            for report in item.rglob("*"):
                if "distribution-history" in report.relative_to(item).parts:
                    continue
                _ordinary_path(report)
                if report.is_file():
                    if report.stat().st_size > 64 * 1024 * 1024:
                        raise ValueError("Build reports contain a large unidentified artifact; it was preserved.")
                    evidence.append((report, report.relative_to(internal_output)))
                elif not report.is_dir():
                    raise ValueError("Build reports contain an unsupported file.")
            history = item / "distribution-history"
            if history.exists():
                _history(history, receipt)
            generated.append(item)
        elif name == "distribution-history":
            _history(item, receipt)
            generated.append(item)
        elif name == "LIQUID-Agent.app" or re.fullmatch(r"LIQUID-Agent\.app\.previous-[0-9]+", name):
            _app(item, runtime_trees, version, platform_name)
            generated.append(item)
        elif name == "native-resources" or re.fullmatch(r"native-resources\.previous-[0-9]+", name):
            if _tree(item) not in runtime_trees:
                raise ValueError("Native resources contain unowned or changed content; they were preserved.")
            generated.append(item)
        elif name == "third-party-licenses":
            if _tree(item) != _tree(runtime / name):
                raise ValueError("Duplicate third-party licenses changed; they were preserved.")
            generated.append(item)
        elif name in {"EARLY-ACCESS-AGREEMENT.md", "THIRD-PARTY-NOTICES.txt", "build-dependencies.json"}:
            if not item.is_file() or not (runtime / name).is_file() or digest(item) != digest(runtime / name):
                raise ValueError("Duplicate runtime metadata changed; it was preserved.")
            evidence.append((item, Path(name)))
        elif name in mac_user_files:
            if not item.is_file() or item.read_bytes() != mac_user_files[name]:
                raise ValueError("Generated app installer files changed; they were preserved.")
            evidence.append((item, Path(name)))
        elif item in verified_archives:
            generated.append(item)
        elif name == "SHA256SUMS" or re.fullmatch(r"SHA256SUMS\.previous-[0-9]+", name):
            if not item.is_file():
                raise ValueError("Generated checksum evidence is not an ordinary file.")
            lines = item.read_text(encoding="utf-8").splitlines()
            if not lines or any(not re.fullmatch(r"[0-9a-f]{64}  .+", line) for line in lines):
                if not _owned_empty_previous_checksum(item, manifest):
                    raise ValueError("Generated checksum evidence is malformed; it was preserved.")
            evidence.append((item, Path(name)))
        elif re.fullmatch(r"manifest\.json\.previous-[0-9]+", name):
            previous = _read_json(item)
            if previous.get("name") != "LIQUID-Agent" or previous.get("version") != version or previous.get("platform") != platform_name:
                raise ValueError("Previous manifest ownership did not match; it was preserved.")
            evidence.append((item, Path(name)))
        elif name == ".DS_Store" and item.is_file():
            generated.append(item)
        else:
            raise ValueError(f"Unexpected private build path was preserved; cleanup made no deletions: {name}")
        handled.add(name)
    if not keep.issubset({path.name for path in verified_archives if path.parent == internal_output}):
        raise ValueError("Only explicitly identified optional top-level archives can be retained.")
    # Complete preflight before copying evidence or deleting anything. Evidence
    # is retained byte-for-byte; assembled runtimes and duplicate archives are
    # actually removed, rather than renamed into another large backup.
    planned_paths = list(internal_output.iterdir())
    record_output = records_root / ("v" + version) / platform_name / str(time.time_ns())
    record_output.mkdir(parents=True)
    for source, relative in evidence:
        target = record_output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    cleanup = {"status": "planned", "version": version, "platform": platform_name, "release_id": receipt["release_id"],
               "destination": str(destination), "public_files": receipt["files"], "records": str(record_output),
               "removed": [str(path) for path in planned_paths if path.name not in keep], "preserved": sorted(keep)}
    cleanup_path = record_output / "cleanup-receipt.json"
    cleanup_path.write_text(json.dumps(cleanup, indent=2) + "\n", encoding="utf-8")
    try:
        if set(internal_output.iterdir()) != set(planned_paths) or _inventory(destination) != receipt["files"]:
            raise RuntimeError("Public downloads or private artifact paths changed before cleanup.")
        for item in planned_paths:
            if item.name in keep:
                continue
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()
        if not keep:
            internal_output.rmdir()
        if _inventory(destination) != receipt["files"]:
            raise RuntimeError("Public files changed concurrently during cleanup.")
        cleanup["status"] = "completed"
    except Exception:
        cleanup["status"] = "failed"
        raise
    finally:
        cleanup_path.write_text(json.dumps(cleanup, indent=2) + "\n", encoding="utf-8")
    return cleanup


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--records-dir", type=Path)
    parser.add_argument("--preserve-name", action="append", default=[])
    args = parser.parse_args()
    print(json.dumps(cleanup_release_build(args.build_dir, args.output_dir, _read_json(args.receipt),
                                          records_dir=args.records_dir, preserve_names=tuple(args.preserve_name)), indent=2))


if __name__ == "__main__":
    main()

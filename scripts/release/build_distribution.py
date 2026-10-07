#!/usr/bin/env python3
"""Export three download files from an accepted private POSIX release build."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile
import time

try:
    from release_paths import build_work_root
except ModuleNotFoundError:
    from scripts.release.release_paths import build_work_root


REPO = Path(__file__).resolve().parents[2]
PRODUCT = "liquid-agent-distribution-v1"
PLATFORMS = {"macos-arm64", "linux-x64", "linux-arm64"}


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _ordinary_path(path: Path) -> Path:
    # Inspect the lexical ancestors first: normalizing alias/../output before
    # this check would erase an existing alias symlink from the path.
    path = Path(path).absolute()
    for ancestor in (path, *path.parents):
        if ancestor.is_symlink() or (hasattr(ancestor, "is_junction") and ancestor.is_junction()):
            raise ValueError(f"Symbolic-link or junction paths were preserved: {ancestor}")
    return path.resolve(strict=False)


def _directory(path: Path) -> Path:
    path = _ordinary_path(path)
    if path in {REPO, Path.home(), Path(path.anchor)} or REPO.is_relative_to(path):
        raise ValueError("Use a dedicated distribution/build directory, not a workspace/home ancestor.")
    if path.exists() and not path.is_dir():
        raise ValueError(f"An unrelated non-directory was preserved: {path}")
    return path


def _read_json(path: Path) -> dict:
    _ordinary_path(path)
    if not path.is_file():
        raise ValueError(f"Expected an ordinary JSON record: {path}")
    record = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict):
        raise ValueError(f"Expected a JSON mapping: {path}")
    return record


def _relative_file(root: Path, name: object) -> Path:
    if not isinstance(name, str) or not name or "\\" in name or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError("Release records must use safe relative file paths.")
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Release records must remain inside the private build.")
    path = _ordinary_path(root / str(relative))
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"Release record file is missing or unsafe: {name}")
    return path


def _verified_file(root: Path, name: object, checksum: object) -> Path:
    if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise ValueError("Release record has an invalid SHA-256 checksum.")
    path = _relative_file(root, name)
    if digest(path) != checksum:
        raise ValueError(f"Accepted release file changed: {path.name}")
    return path


def _acceptance(root: Path, manifest: dict, build: dict) -> None:
    records = manifest.get("release_acceptance", {})
    first = "app" if manifest["platform"] == "macos-arm64" else "native"
    required = (first, "installed_cli_kit", "installation_lifecycle")
    binding = manifest.get("artifact_binding")
    if not isinstance(binding, dict) or not binding or binding.get("kit_release_id") != manifest.get("cli_kit_release_id"):
        raise ValueError("Accepted release is missing its exact kit artifact binding.")
    for name in required:
        record = records.get(name) if isinstance(records, dict) else None
        if not isinstance(record, dict) or record.get("status") != "passed":
            raise ValueError(f"Accepted release requires a passed {name} report.")
        path = _verified_file(root, record.get("report"), record.get("sha256"))
        report = _read_json(path)
        if report.get("status") != "passed":
            raise ValueError(f"Actual {name} acceptance report did not pass.")
        generation = report.get("model_generation_requests_sent", 0 if name == "installation_lifecycle" else None)
        credentials = report.get("real_api_credentials_used", False if name == "installation_lifecycle" else None)
        if generation != 0 or credentials is not False:
            raise ValueError("Acceptance must preserve no generation and no real credentials.")
        if name != "installation_lifecycle" and (report.get("temporary_data_removed") is not True or report.get("agent_owned_services_stopped") is not True):
            raise ValueError("Native acceptance cleanup is incomplete.")
        if name != "installation_lifecycle":
            doctor = report.get("doctor", {})
            if doctor.get("status") != "ok" or doctor.get("packaged") is not True:
                raise ValueError("Native acceptance does not identify a healthy packaged runtime.")
            for field in ("version", "platform", "built_at", "compilation_inputs_sha256", "source_tree_sha256"):
                if not build.get(field) or doctor.get("build", {}).get(field) != build[field]:
                    raise ValueError(f"The {name} acceptance belongs to a different compiled build: {field}")
        if name != first and any(report.get("artifact_binding", {}).get(key) != value for key, value in binding.items()):
            raise ValueError(f"The {name} report belongs to a different kit.")


def _archive_info(archive: Path, kit_name: str, manifest: dict) -> dict:
    """Validate paths/links before the dependency-free wrapper extracts tar."""
    binding = manifest.get("artifact_binding")
    if not isinstance(binding, dict):
        raise ValueError("Accepted archive is missing its exact artifact binding.")
    bound_files = {"manifest.json": "kit_manifest_sha256", "runtime/build-info.json": "runtime_build_info_sha256",
                   "runtime/native/liquid-agent": "native_sha256", "bin/liquid-agent": "launcher_sha256"}
    if any(not isinstance(binding.get(key), str) or not re.fullmatch(r"[0-9a-f]{64}", binding[key]) for key in bound_files.values()):
        raise ValueError("Accepted archive binding has missing or invalid SHA-256 records.")
    hashes, metadata = {}, {}
    with tarfile.open(archive, "r:gz") as stream:
        members = {}
        for entry in stream:
            name = entry.name.rstrip("/")
            path = PurePosixPath(name)
            if (not name or path.is_absolute() or ".." in path.parts or "\\" in name
                    or any(ord(c) < 32 or ord(c) == 127 for c in name)
                    or path.parts[0] != kit_name or str(path) != name or name in members):
                raise ValueError("Accepted archive contains an unsafe or duplicate extraction path.")
            if not (entry.isfile() or entry.isdir() or entry.issym() or entry.islnk()):
                raise ValueError("Accepted archive contains an unsupported special file.")
            members[name] = entry
            relative = name.removeprefix(kit_name + "/")
            if relative in bound_files or relative == "install.sh":
                if not entry.isfile():
                    raise ValueError("Accepted archive identity files must be ordinary files.")
                source = stream.extractfile(entry)
                assert source is not None
                if relative in {"manifest.json", "runtime/build-info.json"}:
                    if entry.size > 1024 * 1024:
                        raise ValueError("Accepted archive build metadata is unexpectedly large.")
                    content = source.read()
                    metadata[relative] = json.loads(content)
                    hashes[relative] = hashlib.sha256(content).hexdigest()
                else:
                    hashes[relative] = hashlib.file_digest(source, "sha256").hexdigest()
        if kit_name not in members or not members[kit_name].isdir():
            raise ValueError("Accepted archive has no ordinary kit root directory.")

        def resolve(path: PurePosixPath) -> str:
            pending = list(path.parts)
            parts = []
            hops = 0
            while pending:
                part = pending.pop(0)
                if part == ".":
                    continue
                if part == "..":
                    if len(parts) <= 1:
                        raise ValueError("Accepted archive contains an escaping symbolic link.")
                    parts.pop()
                    continue
                parts.append(part)
                if parts[0] != kit_name:
                    raise ValueError("Accepted archive link leaves its kit root.")
                current = members.get("/".join(parts))
                if current and (current.issym() or current.islnk()):
                    hops += 1
                    if hops > 40:
                        raise ValueError("Accepted archive contains a cyclic symbolic link.")
                    target = PurePosixPath(current.linkname)
                    if target.is_absolute() or "\\" in current.linkname or any(ord(c) < 32 or ord(c) == 127 for c in current.linkname):
                        raise ValueError("Accepted archive contains an unsafe link target.")
                    if current.islnk():
                        parts = []
                    else:
                        parts.pop()
                    pending = list(target.parts) + pending
            return "/".join(parts)

        for name, entry in members.items():
            for parent in PurePosixPath(name).parents:
                ancestor = members.get(str(parent))
                if ancestor and (ancestor.issym() or ancestor.islnk()):
                    raise ValueError("Accepted archive contains entries beneath a symbolic link.")
            if entry.issym() or entry.islnk():
                target = resolve(PurePosixPath(name))
                if target not in members:
                    raise ValueError("Accepted archive contains a dangling link.")
                if entry.islnk() and not members[target].isfile():
                    raise ValueError("Accepted archive hard links must target regular files.")

        installer = members.get(kit_name + "/install.sh")
        inner = members.get(kit_name + "/manifest.json")
        if not installer or not installer.isfile() or not inner or not inner.isfile():
            raise ValueError("Accepted archive lacks an ordinary installer or manifest.")
        for relative, field in bound_files.items():
            if hashes.get(relative) != binding[field]:
                raise ValueError(f"Accepted archive differs from its exact kit binding: {relative}")
        inner_record = metadata["manifest.json"]
        if (not isinstance(inner_record, dict) or inner_record.get("release_id") != manifest["cli_kit_release_id"]
                or inner_record.get("version") != manifest["version"] or inner_record.get("platform") != manifest["platform"]
                or hashes["manifest.json"] != manifest["artifact_binding"].get("kit_manifest_sha256")):
            raise ValueError("Accepted archive manifest differs from the accepted kit identity.")
        build = metadata["runtime/build-info.json"]
        if not isinstance(build, dict) or build.get("version") != manifest["version"] or build.get("platform") != manifest["platform"]:
            raise ValueError("Accepted archive runtime build identity is invalid.")
        field = "compiled_native_input_sha256"
        for record in (manifest, build):
            if field in record and (not isinstance(record[field], str) or not re.fullmatch(r"[0-9a-f]{64}", record[field])):
                raise ValueError("Compiled native input identity has an invalid SHA-256 record.")
        if field in manifest and manifest[field] != build.get(field, binding["native_sha256"]):
            raise ValueError("Finalized compiled native input identity differs from the accepted archive.")
    return {"installer_sha256": hashes["install.sh"], "build": build}


def _wrapper(archive_name: str, archive_sha: str, kit_name: str, installer_sha: str) -> str:
    return f'''#!/bin/sh
# LIQUID-Agent verified distribution installer.
set -eu
HERE=$(CDPATH= cd -- "$(/usr/bin/dirname -- "$0")" && pwd -P)
ARCHIVE="$HERE/{archive_name}"
EXPECTED_ARCHIVE_SHA256='{archive_sha}'
EXPECTED_INSTALLER_SHA256='{installer_sha}'
fail() {{ printf '%s\\n' "$*" >&2; exit 1; }}
digest() {{
  if [ -x /usr/bin/shasum ]; then /usr/bin/shasum -a 256 "$1";
  elif [ -x /usr/bin/sha256sum ]; then /usr/bin/sha256sum "$1";
  else fail 'A SHA-256 verifier (shasum or sha256sum) is required.'; fi | /usr/bin/awk '{{print $1}}'
}}
[ -f "$ARCHIVE" ] && [ ! -L "$ARCHIVE" ] || fail 'Keep the original installation archive beside this installer.'
[ -x /usr/bin/tar ] || fail 'The system tar utility is required.'
TEMP_ROOT=$(/usr/bin/mktemp -d "${{TMPDIR:-/tmp}}/liquid-agent-install.XXXXXX")
cleanup() {{
  if [ -n "$TEMP_ROOT" ] && [ -d "$TEMP_ROOT" ] && [ ! -L "$TEMP_ROOT" ]; then
    /bin/rm -rf -- "$TEMP_ROOT"
  fi
}}
trap cleanup 0
trap 'exit 1' 1 2 15
# Verify the private snapshot that will be extracted, avoiding changes to the
# downloaded file between verification and extraction.
/bin/cp "$ARCHIVE" "$TEMP_ROOT/package.tar.gz"
[ "$(digest "$TEMP_ROOT/package.tar.gz")" = "$EXPECTED_ARCHIVE_SHA256" ] || fail 'Installation archive checksum failed. No application was installed.'
/bin/mkdir "$TEMP_ROOT/extracted"
/usr/bin/tar -xzf "$TEMP_ROOT/package.tar.gz" -C "$TEMP_ROOT/extracted"
KIT="$TEMP_ROOT/extracted/{kit_name}"
[ -d "$KIT" ] && [ ! -L "$KIT" ] || fail 'Extracted installation kit is missing or unsafe.'
[ -f "$KIT/install.sh" ] && [ ! -L "$KIT/install.sh" ] || fail 'Extracted installer is missing or unsafe.'
[ "$(digest "$KIT/install.sh")" = "$EXPECTED_INSTALLER_SHA256" ] || fail 'Extracted installer checksum failed. No application was installed.'
/bin/sh "$KIT/install.sh" "$@"
'''


def _instructions(manifest: dict, archive_name: str, command_name: str, archive_sha: str) -> str:
    title = {"macos-arm64": "macOS Apple Silicon", "linux-x64": "Linux x86_64", "linux-arm64": "Linux ARM64"}[manifest["platform"]]
    launch = "Double-click `Install.command`, or run" if manifest["platform"] == "macos-arm64" else "Run"
    compatibility = ""
    if manifest["platform"] == "macos-arm64":
        floor = manifest.get("minimum_macos_from_binary_headers")
        tested = manifest.get("minimum_macos_tested") or manifest.get("build_macos_version")
        compatibility = (f"Binary headers require macOS {floor} or newer. " if floor else "The minimum macOS version from binary headers is not recorded. ")
        compatibility += (f"This build was locally tested on macOS {tested}. " if tested else "A local macOS test version is not recorded. ")
        compatibility += "The binary-header minimum is a compatibility floor; it does not mean installation was tested on that version or every newer macOS version.\n\n"
        signing = manifest.get("signing")
        if signing == "ad-hoc":
            security = "This build uses ad-hoc signing, without an Apple Developer ID publisher signature."
        elif signing:
            security = f"Recorded signing status: {signing}."
        else:
            security = "Publisher signing status is not recorded in this build manifest."
        if manifest.get("notarized") is True:
            security += " The build manifest records Apple notarization."
        elif manifest.get("notarized") is False:
            security += " This build has not been Apple notarized."
        else:
            security += " Apple notarization status is not recorded in this build manifest."
        security += " Follow macOS Privacy & Security prompts if shown."
    else:
        signing = manifest.get("signing")
        security = f"Recorded signing status: {signing}." if signing else "Publisher signing status is not recorded in this build manifest."
    return f'''# LIQUID-Agent {manifest["version"]} — {title}

Keep these three files together: `{archive_name}`, `{command_name}`, and `INSTALL.md`.
The archive includes the complete compiled Web workspace and scientific CLI, all required runtime resources, the early-access agreement, and third-party licenses.

{compatibility}{launch} the following command from this folder:

```sh
sh {command_name}
```

The installer verifies and temporarily extracts the archive, runs its original verified installer, then removes its temporary files. You do not need to extract the archive manually or install Python, Node, npm, or conda.

The default installation is `~/.local/bin/liquid-agent` and `~/.local/share/liquid-agent`.
Start the Web workspace with `~/.local/bin/liquid-agent`; start the interactive CLI with `~/.local/bin/liquid-agent cli`.
The installer displays PATH instructions and preserves your shell configuration.
For a dedicated location, use `sh {command_name} --prefix /absolute/dedicated/prefix`.

To upgrade, quit LIQUID-Agent and run the new version's installer. Previous versions are retained.
Use `liquid-agent update --rollback` to restore the previous version and `liquid-agent uninstall` to uninstall.
User data, credentials, models, and research files remain in their independent locations.
Optional external scientific tools and local model weights are installed separately.

{security} The installer does not bypass operating-system security controls.
Early-access eligibility and the existing usage agreement continue to apply; the agreement and notices remain inside the archive and installed runtime.

Archive SHA-256: `{archive_sha}`
'''


def _inventory(directory: Path) -> list[dict]:
    files = []
    for path in sorted(directory.iterdir()):
        if path.is_symlink() or not path.is_file():
            raise ValueError("Existing public distribution contains unrelated files/directories; it was preserved.")
        if path.name == ".DS_Store":
            # Finder adds this ordinary view-preference file when the owner
            # browses the folder. A history move still preserves it privately.
            continue
        files.append({"name": path.name, "bytes": path.stat().st_size, "sha256": digest(path), "mode": path.stat().st_mode & 0o777})
    return files


def export_distribution(internal_output: Path, destination: Path, *, history_dir: Path | None = None,
                        receipt_dir: Path | None = None) -> dict:
    """Copy an immutable accepted archive and safely replace only owned outputs."""
    internal_output, destination = _directory(internal_output), _directory(destination)
    if internal_output == destination or internal_output.is_relative_to(destination) or destination.is_relative_to(internal_output):
        raise ValueError("Public distribution and private build must be separate directories.")
    history_dir = _directory(history_dir or internal_output / "build-reports/distribution-history")
    if history_dir == destination or history_dir.is_relative_to(destination) or destination.is_relative_to(history_dir):
        raise ValueError("Distribution history must be outside the public distribution.")
    for parent in (destination, *destination.parents):
        if parent.name == "release-artifacts" and history_dir.is_relative_to(parent):
            raise ValueError("Distribution history must remain outside release-artifacts.")
    manifest = _read_json(internal_output / "manifest.json")
    version, platform_name = manifest.get("version"), manifest.get("platform")
    if (manifest.get("release_status") != "accepted" or platform_name not in PLATFORMS
            or not isinstance(version, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", version)):
        raise ValueError("Only finalized accepted POSIX builds can be distributed.")
    kit_name = f"LiquidAgent-v{version}-{platform_name}-kit"
    archive_name = kit_name + ".tar.gz"
    selected = [entry for entry in manifest.get("files", []) if isinstance(entry, dict) and PurePosixPath(str(entry.get("name", ""))).name == archive_name]
    if len(selected) != 1:
        raise ValueError("Accepted build must identify exactly one matching installation TAR.GZ archive.")
    entry = selected[0]
    archive = _verified_file(internal_output, entry.get("name"), entry.get("sha256"))
    if entry.get("bytes") != archive.stat().st_size:
        raise ValueError("Accepted installation archive size changed.")
    info = _archive_info(archive, kit_name, manifest)
    _acceptance(internal_output, manifest, info["build"])
    command_name = "Install.command" if platform_name == "macos-arm64" else "install.sh"
    report_dir = _directory(internal_output / "build-reports")
    receipt_root = _directory(receipt_dir or build_work_root(REPO) / "distribution-records")
    if (receipt_root == destination or receipt_root.is_relative_to(destination) or destination.is_relative_to(receipt_root)
            or receipt_root == internal_output or receipt_root.is_relative_to(internal_output)):
        raise ValueError("Distribution receipts must survive outside the public distribution and private build output.")
    for parent in (destination, *destination.parents):
        if parent.name == "release-artifacts" and receipt_root.is_relative_to(parent):
            raise ValueError("Distribution receipts must remain outside release-artifacts.")
    receipt_name = "distribution-" + hashlib.sha256(os.fsencode(destination)).hexdigest()[:16] + ".json"
    receipt_path = receipt_root / receipt_name
    previous_receipt = _read_json(receipt_path) if receipt_path.exists() or receipt_path.is_symlink() else None
    legacy_receipt_path = report_dir / receipt_name
    if previous_receipt is None and (legacy_receipt_path.exists() or legacy_receipt_path.is_symlink()):
        previous_receipt = _read_json(legacy_receipt_path)
    if destination.exists() and any(destination.iterdir()):
        if (not previous_receipt or previous_receipt.get("product") != PRODUCT
                or previous_receipt.get("destination") != str(destination)
                or previous_receipt.get("files") != _inventory(destination)):
            raise ValueError("Existing public distribution is unowned or changed; all files were preserved.")
    report_dir.mkdir(parents=True, exist_ok=True)
    receipt_root.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".distribution-stage-", dir=report_dir))
    receipt_temp = None
    previous = None
    try:
        shutil.copy2(archive, stage / archive_name)
        if digest(stage / archive_name) != entry["sha256"]:
            raise ValueError("Archive changed while preparing the distribution; no public files were replaced.")
        wrapper = stage / command_name
        wrapper.write_text(_wrapper(archive_name, entry["sha256"], kit_name, info["installer_sha256"]), encoding="utf-8")
        wrapper.chmod(0o755)
        subprocess.run(["/bin/sh", "-n", str(wrapper)], check=True)
        (stage / "INSTALL.md").write_text(_instructions(manifest, archive_name, command_name, entry["sha256"]), encoding="utf-8")
        receipt = {"schema_version": 1, "product": PRODUCT, "version": version, "platform": platform_name,
                   "release_id": manifest["cli_kit_release_id"], "destination": str(destination), "files": _inventory(stage),
                   "accepted_manifest_sha256": digest(internal_output / "manifest.json")}
        if destination.exists():
            history_dir.mkdir(parents=True, exist_ok=True)
            previous = history_dir / (destination.name + "-" + str(time.time_ns()))
            receipt["previous_distribution"] = str(previous)
            if previous_receipt is not None:
                history = list(previous_receipt.get("distribution_history", []))
                history.append({"path": str(previous), "files": previous_receipt["files"]})
                receipt["distribution_history"] = history
        receipt_temp = receipt_root / (receipt_path.name + ".staging-" + str(time.time_ns()))
        receipt_temp.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if previous is not None:
            destination.rename(previous)
        try:
            # Atomic within the usual project filesystem. A cross-filesystem
            # destination is rejected rather than partially copied over it.
            stage.rename(destination)
            os.replace(receipt_temp, receipt_path)
        except Exception:
            if destination.exists() and not stage.exists():
                destination.rename(stage)
            if previous is not None and previous.exists():
                previous.rename(destination)
            raise
        return receipt | {"receipt": str(receipt_path)}
    finally:
        if stage.exists():
            shutil.rmtree(stage)
        if receipt_temp is not None and receipt_temp.exists():
            receipt_temp.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True, help="Finalized accepted private build directory")
    parser.add_argument("--output-dir", type=Path, required=True, help="Public download directory (three files only)")
    parser.add_argument("--history-dir", type=Path, help="Private recoverable directory for previous distributions")
    parser.add_argument("--receipt-dir", type=Path, help="Stable private ownership records, outside the disposable build output")
    args = parser.parse_args()
    print(json.dumps(export_distribution(args.build_dir, args.output_dir, history_dir=args.history_dir,
                                         receipt_dir=args.receipt_dir), indent=2))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Export one verified Windows kit ZIP, Install.cmd and INSTALL.md.

This only consumes reports from the matching native runner. Offline metadata
validation, including fixtures on macOS, never constitutes Windows acceptance.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import time
import zipfile

from finalize_release import digest, read_json, require_passed_report, validate_build_binding
from release_paths import build_work_root

REPO = Path(__file__).resolve().parents[2]


def safe_relative(value: str) -> PurePosixPath:
    if not isinstance(value, str):
        raise ValueError("Windows artifact relative path must be text.")
    path = PurePosixPath(value)
    if (not value or path.is_absolute() or ".." in path.parts
            or "\\" in value or ":" in value or any(ord(char) < 32 for char in value)):
        raise ValueError("Windows artifact contains an unsafe relative path.")
    return path


def ordinary(path: Path) -> None:
    if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
        raise ValueError(f"Windows artifact contains a link/junction: {path}")


def directory(path: Path) -> Path:
    path = path.absolute()
    for component in (path, *path.parents):
        ordinary(component)
        if component.exists() and not component.is_dir():
            raise ValueError("Distribution directory contains a non-directory component.")
    path = path.resolve()
    if path in {REPO, Path.home(), Path(path.anchor)} or path in REPO.parents:
        raise ValueError("Use a dedicated distribution/build/history directory.")
    return path


def validate_windows_kit(kit: Path) -> dict:
    ordinary(kit)
    if not kit.is_dir():
        raise ValueError("Windows kit must be an ordinary existing directory.")
    for path in kit.rglob("*"):
        ordinary(path)
        if not path.is_file() and not path.is_dir():
            raise ValueError("Windows kit contains a non-file payload.")
    manifest = read_json(kit / "manifest.json")
    payload = read_json(kit / "payload-manifest.json")
    version, target = manifest.get("version"), manifest.get("platform")
    if (not isinstance(version, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", version)
            or target not in {"windows-x64", "windows-arm64"}
            or payload.get("schema_version") != 1 or payload.get("package_id") != "ai.lcrc.liquid-agent.native"
            or payload.get("version") != version or payload.get("platform") != target
            or not re.fullmatch(r"v" + re.escape(version) + r"-[0-9a-f]{16}", str(payload.get("build_id", "")))
            or manifest.get("release_id") != payload.get("build_id")):
        raise ValueError("Windows kit identity and payload manifest do not match.")
    files = {}
    for row in payload.get("files", []):
        relative = row["path"]
        safe_relative(relative)
        path = kit / "runtime" / relative
        if (relative in files or not path.is_file() or not re.fullmatch(r"[0-9a-f]{64}", str(row.get("sha256", "")))
                or digest(path) != row["sha256"] or path.stat().st_size != row.get("bytes")):
            raise ValueError("Windows runtime checksum/inventory changed.")
        files[relative] = row["sha256"]
    actual = {path.relative_to(kit / "runtime").as_posix() for path in (kit / "runtime").rglob("*") if path.is_file()}
    if not files or set(files) != actual:
        raise ValueError("Windows runtime contains missing or unexpected files.")
    directories = payload.get("directories")
    if not isinstance(directories, list):
        raise ValueError("Windows runtime lacks an exact directory inventory.")
    for relative in directories:
        safe_relative(relative)
    actual_directories = {path.relative_to(kit / "runtime").as_posix() for path in (kit / "runtime").rglob("*") if path.is_dir()}
    if len(directories) != len(set(directories)) or set(directories) != actual_directories:
        raise ValueError("Windows runtime directory inventory changed.")
    build = read_json(kit / "runtime/build-info.json")
    if build.get("version") != version or build.get("platform") != target:
        raise ValueError("Windows runtime build does not match its payload manifest.")
    checksums = {}
    for line in (kit / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        if not re.fullmatch(r"[0-9a-f]{64}  .+", line):
            raise ValueError("Windows kit checksum record is malformed.")
        checksum, relative = line.split("  ", 1)
        safe_relative(relative)
        path = kit / relative
        if relative in checksums or not path.is_file() or digest(path) != checksum:
            raise ValueError("Windows installer or payload checksum changed.")
        checksums[relative] = checksum
    actual = {path.relative_to(kit).as_posix() for path in kit.rglob("*") if path.is_file() and path != kit / "SHA256SUMS"}
    if actual != set(checksums):
        raise ValueError("Windows kit has missing or unexpected installer files.")
    for name in ("install.cmd", "install.ps1", "uninstall.cmd", "uninstall.ps1", "installer-common.ps1", "launch.ps1", "bin/liquid-agent.cmd", "bin/liquid-agent.ps1"):
        if name not in checksums:
            raise ValueError(f"Windows kit is missing its existing installer/launcher: {name}")
    return manifest


def windows_artifact_binding(kit: Path) -> dict:
    manifest = read_json(kit / "manifest.json")
    return {
        "kit_release_id": manifest["release_id"], "kit_manifest_sha256": digest(kit / "manifest.json"),
        "runtime_build_info_sha256": digest(kit / "runtime/build-info.json"),
        "native_sha256": digest(kit / "runtime/native/liquid-agent.exe"),
        "launcher_sha256": digest(kit / "launch.ps1"),
        "payload_manifest_sha256": digest(kit / "payload-manifest.json"),
        "installer_sha256": digest(kit / "install.ps1"),
        "portable_launcher_sha256": digest(kit / "bin/liquid-agent.ps1"),
        "portable_command_sha256": digest(kit / "bin/liquid-agent.cmd"),
    }


def validate_windows_archive(archive: Path, kit: Path, checksum: str) -> None:
    if (archive.name != Path(archive.name).name or not archive.name.endswith(".zip")
            or not re.fullmatch(r"[0-9a-f]{64}", str(checksum))):
        raise ValueError("Windows archive record is invalid.")
    ordinary(archive)
    if not archive.is_file() or digest(archive) != checksum:
        raise ValueError("Accepted Windows ZIP changed or is missing.")
    expected = {path.relative_to(kit.parent).as_posix(): path for path in kit.rglob("*")}
    seen = set()
    with zipfile.ZipFile(archive) as stream:
        for entry in stream.infolist():
            name = entry.filename.rstrip("/")
            safe_relative(name)
            if name == kit.name and entry.is_dir():
                continue
            if name in seen or name not in expected:
                raise ValueError("Windows ZIP contains unexpected or repeated entries.")
            seen.add(name)
            original = expected[name]
            if entry.is_dir() != original.is_dir():
                raise ValueError("Windows ZIP entry type differs from its kit.")
            if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("Windows ZIP contains a symbolic link.")
            if original.is_file():
                with stream.open(entry) as source:
                    if hashlib.file_digest(source, "sha256").hexdigest() != digest(original):
                        raise ValueError("Windows ZIP content differs from its accepted kit.")
    if seen != set(expected):
        raise ValueError("Windows ZIP omits payload files or empty directories.")


def install_command(archive_name: str, checksum: str, kit_name: str) -> str:
    """A batch launcher embeds PowerShell so no fourth sidecar is necessary."""
    script = r'''$ErrorActionPreference = 'Stop'
$Archive = Join-Path $env:LIQUID_AGENT_DOWNLOAD_DIR '__ARCHIVE__'
if ((Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne '__SHA__') { throw 'Installation package SHA256 did not match. Download it again from the release publisher.' }
$Temporary = Join-Path ([IO.Path]::GetTempPath()) ('liquid-agent-install-' + [Guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $Temporary) { throw 'Temporary extraction path already exists.' }
[IO.Directory]::CreateDirectory($Temporary) | Out-Null
try {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $Zip = [IO.Compression.ZipFile]::OpenRead($Archive)
    try {
        foreach ($Entry in $Zip.Entries) {
            if ($Entry.FullName -match '(^/|\\|:|(^|/)\.\.(/|$))' -or ($Entry.FullName -split '/')[0] -ne '__KIT__') { throw 'Installation archive contains an unsafe path.' }
        }
    } finally { $Zip.Dispose() }
    [IO.Compression.ZipFile]::ExtractToDirectory($Archive, $Temporary)
    $Kit = Join-Path $Temporary '__KIT__'
    $Parameters = @()
    if ($env:LIQUID_AGENT_INSTALL_PREFIX) { $Parameters += @('-Prefix', $env:LIQUID_AGENT_INSTALL_PREFIX) }
    if ($env:LIQUID_AGENT_INSTALL_NOPATH -eq '1') { $Parameters += '-NoPath' }
    if ($env:LIQUID_AGENT_INSTALL_UNINSTALL -eq '1') {
        if ($env:LIQUID_AGENT_INSTALL_DATA -or $env:LIQUID_AGENT_INSTALL_ROLLBACK) { throw 'Uninstall cannot be combined with DataDirectory or Rollback.' }
        & (Join-Path $Kit 'uninstall.cmd') @Parameters
    } else {
        if ($env:LIQUID_AGENT_INSTALL_DATA) { $Parameters += @('-DataDirectory', $env:LIQUID_AGENT_INSTALL_DATA) }
        if ($env:LIQUID_AGENT_INSTALL_ROLLBACK -eq '1') { $Parameters += '-Rollback' }
        & (Join-Path $Kit 'install.cmd') @Parameters
    }
    if ($LASTEXITCODE -ne 0) { throw 'LIQUID-Agent installer command failed.' }
} finally {
    if (Test-Path -LiteralPath $Temporary) { Remove-Item -LiteralPath $Temporary -Recurse -Force }
}
'''.replace("__ARCHIVE__", archive_name).replace("__SHA__", checksum).replace("__KIT__", kit_name)
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    return r'''@echo off
setlocal
set "LIQUID_AGENT_DOWNLOAD_DIR=%~dp0"
set "LIQUID_AGENT_INSTALL_PREFIX="
set "LIQUID_AGENT_INSTALL_DATA="
set "LIQUID_AGENT_INSTALL_ROLLBACK="
set "LIQUID_AGENT_INSTALL_NOPATH="
set "LIQUID_AGENT_INSTALL_UNINSTALL="
:parse
if "%~1"=="" goto install
if /I "%~1"=="-Prefix" goto prefix
if /I "%~1"=="-DataDirectory" goto data
if /I "%~1"=="-Rollback" goto rollback
if /I "%~1"=="-NoPath" goto nopath
if /I "%~1"=="-Uninstall" goto uninstall
echo Unknown installer option: %~1
exit /b 2
:prefix
if "%~2"=="" exit /b 2
set "LIQUID_AGENT_INSTALL_PREFIX=%~2"
shift
shift
goto parse
:data
if "%~2"=="" exit /b 2
set "LIQUID_AGENT_INSTALL_DATA=%~2"
shift
shift
goto parse
:rollback
set "LIQUID_AGENT_INSTALL_ROLLBACK=1"
shift
goto parse
:nopath
set "LIQUID_AGENT_INSTALL_NOPATH=1"
shift
goto parse
:uninstall
set "LIQUID_AGENT_INSTALL_UNINSTALL=1"
shift
goto parse
:install
powershell.exe -NoProfile -EncodedCommand __ENCODED__
exit /b %errorlevel%
'''.replace("__ENCODED__", encoded).replace("\n", "\r\n")


def inventory(directory: Path) -> list[dict]:
    records = []
    for path in sorted(directory.iterdir()):
        ordinary(path)
        if not path.is_file():
            raise ValueError("Existing public distribution contains unrelated directories; it was preserved.")
        if path.name == ".DS_Store":
            continue
        records.append({"name": path.name, "bytes": path.stat().st_size, "sha256": digest(path),
                        "mode": path.stat().st_mode & 0o777})
    return records


def export_distribution(internal_output: Path, destination: Path, *, history_dir: Path | None = None,
                        receipt_dir: Path | None = None) -> dict:
    internal_output, destination = directory(internal_output), directory(destination)
    if destination.is_relative_to(internal_output) or internal_output.is_relative_to(destination):
        raise ValueError("Use separate dedicated private artifact and public distribution directories.")
    manifest = read_json(internal_output / "manifest.json")
    if manifest.get("release_status") != "accepted" or manifest.get("platform") not in {"windows-x64", "windows-arm64"}:
        raise ValueError("Only a fully accepted native Windows release can be distributed.")
    exported = read_json(internal_output / "windows-kit.json")
    kit = Path(exported["kit"]).resolve()
    if not kit.is_relative_to(internal_output) or kit == internal_output:
        raise ValueError("Windows kit points outside private output.")
    inner = validate_windows_kit(kit)
    if any(manifest.get(field) != inner.get(field) for field in ("version", "platform")):
        raise ValueError("Accepted Windows release and kit identities differ.")
    if exported.get("release_id") != inner["release_id"] or manifest.get("cli_kit_release_id") != inner["release_id"]:
        raise ValueError("Accepted Windows release IDs differ.")
    reference = manifest.get("cli_kit_manifest", {})
    safe_relative(reference.get("file", ""))
    if (internal_output / reference["file"]).resolve() != kit / "manifest.json" or reference.get("sha256") != digest(kit / "manifest.json"):
        raise ValueError("Accepted Windows kit manifest changed.")
    binding = windows_artifact_binding(kit)
    if manifest.get("artifact_binding") != binding:
        raise ValueError("Accepted Windows artifact binding changed.")
    build = read_json(kit / "runtime/build-info.json")
    compiled_input = build.get("compiled_native_input_sha256", binding["native_sha256"])
    if (not isinstance(compiled_input, str) or not re.fullmatch(r"[0-9a-f]{64}", compiled_input)
            or manifest.get("compiled_native_input_sha256", compiled_input) != compiled_input):
        raise ValueError("Windows compilation input differs from its accepted runtime build identity.")
    reports = {}
    for name in ("native", "installed_cli_kit", "installation_lifecycle"):
        record = manifest.get("release_acceptance", {}).get(name, {})
        safe_relative(record.get("report", ""))
        path = internal_output / record["report"]
        if not path.resolve().is_relative_to(internal_output):
            raise ValueError("Accepted Windows report points outside private output.")
        if record.get("status") != "passed" or record.get("sha256") != digest(path):
            raise ValueError("Accepted Windows report checksum or status changed.")
        report = read_json(path)
        if name != "installation_lifecycle":
            require_passed_report(path)
            validate_build_binding(report, read_json(kit / "runtime/build-info.json"))
        if name != "native" and any(report.get("artifact_binding", {}).get(key) != value for key, value in binding.items()):
            raise ValueError("Windows installed acceptance belongs to a different kit.")
        reports[name] = report
    lifecycle = reports["installation_lifecycle"]
    if (lifecycle.get("status") != "passed" or lifecycle.get("model_generation_requests_sent") != 0
            or lifecycle.get("real_api_credentials_used") is not False
            or lifecycle.get("cleanup", {}).get("temporary_root_removed") is not True
            or lifecycle.get("installation", {}).get("install_passed") is not True
            or lifecycle.get("installation", {}).get("same_version_reinstall_passed") is not True
            or lifecycle.get("uninstall", {}).get("passed") is not True
            or lifecycle.get("uninstall", {}).get("independent_user_data_preserved") is not True
            or lifecycle.get("full_entry_acceptance", {}).get("sha256") != manifest["release_acceptance"]["installed_cli_kit"]["sha256"]):
        raise ValueError("Windows installation lifecycle acceptance is incomplete.")
    archives = exported.get("archives", {})
    if not isinstance(archives, dict) or len(archives) != 1:
        raise ValueError("Accepted Windows release must have one current ZIP.")
    name, checksum = next(iter(archives.items()))
    safe_relative(name)
    if Path(name).name != name:
        raise ValueError("Windows ZIP must use a simple filename.")
    archive = internal_output / name
    validate_windows_archive(archive, kit, checksum)
    matching = [row for row in manifest.get("files", []) if row.get("name") == name]
    if len(matching) != 1 or matching[0].get("sha256") != checksum or matching[0].get("bytes") != archive.stat().st_size:
        raise ValueError("Accepted Windows archive inventory changed.")
    history_dir = directory(history_dir or internal_output / "distribution-history")
    if history_dir.is_relative_to(destination) or destination.is_relative_to(history_dir):
        raise ValueError("Distribution history must remain outside the public directory.")
    receipt_dir = directory(receipt_dir or build_work_root(REPO, public_dir=destination) / "distribution-records")
    if receipt_dir.is_relative_to(destination) or destination.is_relative_to(receipt_dir):
        raise ValueError("Distribution receipts must remain outside the public directory.")
    for parent in (destination, *destination.parents):
        if parent.name == "release-artifacts" and any(path.is_relative_to(parent) for path in (history_dir, receipt_dir)):
            raise ValueError("Distribution history and receipts must remain outside release-artifacts.")
    receipt_path = receipt_dir / ("windows-distribution-" + hashlib.sha256(os.fsencode(destination)).hexdigest()[:16] + ".json")
    prior = read_json(receipt_path) if receipt_path.exists() or receipt_path.is_symlink() else None
    if destination.exists() and any(destination.iterdir()):
        if (not prior or prior.get("product") != "ai.lcrc.liquid-agent.windows-distribution"
                or prior.get("destination") != str(destination) or prior.get("files") != inventory(destination)):
            raise ValueError("Existing public distribution is unowned or changed; all files were preserved.")
    receipt_dir.mkdir(parents=True, exist_ok=True)
    package_name = f"LIQUID-Agent-v{inner['version']}-{inner['platform']}.zip"
    staged = Path(tempfile.mkdtemp(prefix=".liquid-distribution-", dir=receipt_dir))
    previous = None
    receipt_temp = None
    try:
        shutil.copy2(archive, staged / package_name)
        (staged / "Install.cmd").write_text(install_command(package_name, checksum, kit.name), encoding="utf-8", newline="")
        (staged / "INSTALL.md").write_text(f'''# LIQUID-Agent {inner['version']} ({inner['platform']})

Keep these three files together and double-click `Install.cmd`, or run it from
Command Prompt. The command verifies the ZIP SHA-256, extracts it temporarily,
and uses the existing user-scoped installer. Python and Node are not required.

Open a new terminal and run `liquid-agent` for the full browser workspace or
`liquid-agent cli` for the terminal workbench. Install a newer version the same
way. Run `Install.cmd -Rollback` to roll back, and `Install.cmd -Uninstall` to
remove the owned application while preserving data. Add the same `-Prefix`
argument if you used a custom installation prefix.

Optional installation arguments:
`Install.cmd -Prefix "D:\\Dedicated\\LIQUID-Agent" -NoPath`
or `Install.cmd -DataDirectory "D:\\Dedicated\\LIQUID-Agent-Data"`.

The archive includes the original early-access agreement and third-party
notices/licenses. Third-party components remain subject to their supplied
licences and terms, including the Microsoft Visual C++ runtime. Provider privacy
rules continue to apply. This unsigned test
release requires normal Windows security checks; do not disable them.

Package SHA-256: `{checksum}`
''', encoding="utf-8")
        if digest(staged / package_name) != checksum:
            raise ValueError("Public Windows package copy changed.")
        receipt = {"schema_version": 1, "product": "ai.lcrc.liquid-agent.windows-distribution",
                   "version": inner["version"], "platform": inner["platform"], "destination": str(destination),
                   "release_id": inner["release_id"], "files": inventory(staged),
                   "accepted_manifest_sha256": digest(internal_output / "manifest.json")}
        if destination.exists():
            if not destination.is_dir():
                raise ValueError("Public distribution destination must be a directory.")
            history_dir.mkdir(parents=True, exist_ok=True)
            previous = history_dir / f"previous-{time.time_ns()}"
            receipt["previous_distribution"] = str(previous)
            receipt["distribution_history"] = (prior or {}).get("distribution_history", []) + [
                {"path": str(previous), "files": inventory(destination)}
            ]
        receipt_temp = receipt_dir / (receipt_path.name + ".staging-" + str(time.time_ns()))
        receipt_temp.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if previous is not None:
            destination.rename(previous)
        try:
            staged.rename(destination)
            os.replace(receipt_temp, receipt_path)
        except Exception:
            if destination.exists() and not staged.exists():
                destination.rename(staged)
            if previous is not None and previous.exists():
                previous.rename(destination)
            raise
        return receipt | {"receipt": str(receipt_path)}
    finally:
        if staged.exists():
            shutil.rmtree(staged)
        if receipt_temp is not None and receipt_temp.exists():
            receipt_temp.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--internal-output", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--history-dir", type=Path)
    parser.add_argument("--receipt-dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(export_distribution(args.internal_output, args.output_dir, history_dir=args.history_dir,
                                        receipt_dir=args.receipt_dir), indent=2))


if __name__ == "__main__":
    main()

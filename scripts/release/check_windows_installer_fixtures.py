#!/usr/bin/env python3
"""Exercise installer ownership using disposable files, never Windows binaries.

PowerShell/.NET can run these filesystem guards on macOS/Linux. That is not
Windows native application acceptance, and no .exe fixture is executed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import build_native
from fixture_paths import directory_link, remove_directory_link
from release_paths import build_work_root


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pwsh", type=Path, required=True)
    args = parser.parse_args()
    pwsh = args.pwsh.resolve()
    scripts = Path(__file__).resolve().parent
    work = build_work_root(scripts.parents[1]) / "fixtures"
    work.mkdir(parents=True, exist_ok=True)
    count = 0
    with tempfile.TemporaryDirectory(prefix="windows-ownership-fixtures-", dir=work) as temporary:
        root = Path(temporary).resolve()
        kit = root / "kit"
        kit.mkdir()
        for source, target in (("windows_common.ps1", "installer-common.ps1"),
                               ("windows_install.ps1", "install.ps1"),
                               ("windows_uninstall.ps1", "uninstall.ps1")):
            shutil.copy2(scripts / source, kit / target)
        prefix = root / "installation"
        managed = prefix / "share/liquid-agent"
        versions = managed / "versions"
        versions.mkdir(parents=True)
        nonce = "a" * 32
        ids = []
        for version in ("0.0.9", "0.1.0"):
            stage = root / ("fixture-runtime-" + version)
            (stage / "native").mkdir(parents=True)
            (stage / "native/liquid-agent.exe").write_bytes(b"FIXTURE ONLY: not an executable; never run\n")
            write_json(stage / "build-info.json", {"version": version, "platform": "windows-x64", "fixture": True})
            manifest = build_native.payload_manifest(stage, version, "windows-x64")
            version_root = versions / manifest["build_id"]
            version_root.mkdir()
            stage.rename(version_root / "runtime")
            write_json(version_root / "payload-manifest.json", manifest)
            write_json(version_root / ".liquid-agent-version-owner.json", {
                "package_id": "ai.lcrc.liquid-agent.native", "installation_nonce": nonce,
                "build_id": manifest["build_id"], "platform": "windows-x64",
                "manifest_sha256": hashlib.sha256((version_root / "payload-manifest.json").read_bytes()).hexdigest(),
            })
            ids.append(manifest["build_id"])
        (managed / "current-version.txt").write_text(ids[1] + "\n", encoding="utf-8")
        (managed / "previous-version.txt").write_text(ids[0] + "\n", encoding="utf-8")
        launcher = managed / "launch.ps1"
        launcher.write_text("# Ownership fixture, never used to start an application.\n", encoding="utf-8")
        shim = prefix / "bin/liquid-agent.cmd"
        shim.parent.mkdir()
        shim.write_text("@echo off\nREM LIQUID-AGENT-SHIM " + nonce + "\n", encoding="utf-8")
        write_json(managed / ".liquid-agent-owner.json", {
            "owner": "ai.lcrc.liquid-agent.native", "schema_version": 1, "prefix": str(prefix),
            "platform": "windows-x64", "nonce": nonce, "path_added": False,
            "shim_sha256": hashlib.sha256(shim.read_bytes()).hexdigest(),
            "launcher_sha256": hashlib.sha256(launcher.read_bytes()).hexdigest(),
        })
        env = os.environ.copy()
        profile, local, roaming = root / "synthetic-profile", root / "synthetic-local", root / "synthetic-roaming"
        for path in (profile, local, roaming):
            path.mkdir()
        env.update(USERPROFILE=str(profile), HOME=str(profile), LOCALAPPDATA=str(local), APPDATA=str(roaming))
        # Do not inherit a different PowerShell edition's or real user's
        # module paths. The chosen host owns its original builtin modules.
        env.pop("PSModulePath", None)
        modules = pwsh.parent / "Modules"
        if modules.is_dir():
            env["PSModulePath"] = str(modules)
        # Negative guard tests must fail for ownership reasons, rather than
        # an unrelated missing checksum cmdlet in the synthetic profile.
        subprocess.run([str(pwsh), "-NoLogo", "-NoProfile", "-Command",
                        "Get-Command Get-FileHash -ErrorAction Stop | Out-Null"],
                       env=env, check=True, capture_output=True, text=True, timeout=45)

        def run(script: str, *, rollback: bool = False, should_pass: bool = False) -> subprocess.CompletedProcess:
            nonlocal count
            command = [str(pwsh), "-NoLogo", "-NoProfile", "-File", str(kit / script), "-Prefix", str(prefix), "-NoPath"]
            if rollback:
                command.append("-Rollback")
            result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=45)
            if should_pass != (result.returncode == 0):
                raise AssertionError(f"Unexpected result for {script}: {result.stdout}\n{result.stderr}")
            count += 1
            return result

        def reject(extra: Path, *, directory: bool = False, script: str = "uninstall.ps1") -> None:
            original = (managed / "current-version.txt").read_bytes()
            if directory:
                extra.mkdir()
            else:
                extra.write_text("Disposable fixture user data: preserve in place.\n", encoding="utf-8")
            run(script, rollback=(script == "install.ps1"))
            assert extra.exists() and managed.exists()
            assert (managed / "current-version.txt").read_bytes() == original
            if directory:
                extra.rmdir()
            else:
                extra.unlink()

        reject(managed / "unexpected-private-table.csv")
        reject(versions / ids[1] / "unexpected-private-table.csv")
        reject(versions / ids[1] / "runtime/private-table.csv")
        reject(versions / ids[1] / "runtime/private-empty-folder", directory=True)
        reject(versions / ids[0] / "runtime/private-table.csv", script="install.ps1")
        previous_root = versions / ids[0]
        receipt_path = previous_root / ".liquid-agent-version-owner.json"
        receipt_bytes = receipt_path.read_bytes()
        receipt = json.loads(receipt_bytes)
        receipt["installation_nonce"] = "b" * 32
        write_json(receipt_path, receipt)
        run("install.ps1", rollback=True)
        assert (managed / "current-version.txt").read_text().strip() == ids[1]
        receipt_path.write_bytes(receipt_bytes)
        manifest_path = previous_root / "payload-manifest.json"
        manifest_bytes = manifest_path.read_bytes()
        manifest = json.loads(manifest_bytes)
        manifest["package_id"] = "fixture.foreign.application"
        write_json(manifest_path, manifest)
        run("install.ps1", rollback=True)
        assert (managed / "current-version.txt").read_text().strip() == ids[1]
        manifest_path.write_bytes(manifest_bytes)
        payload = previous_root / "runtime/native/liquid-agent.exe"
        payload_bytes = payload.read_bytes()
        payload.write_bytes(b"changed fixture content")
        run("install.ps1", rollback=True)
        payload.write_bytes(payload_bytes)
        previous_shim = shim.read_bytes()
        shim.write_text("Unrelated command: do not remove.\n", encoding="utf-8")
        run("uninstall.ps1")
        assert shim.exists() and managed.exists()
        shim.write_bytes(previous_shim)
        bin_directory = prefix / "bin"
        real_bin = prefix / "bin-real"
        bin_directory.rename(real_bin)
        try:
            directory_link(bin_directory, real_bin)
            run("uninstall.ps1")
            assert managed.exists() and (real_bin / "liquid-agent.cmd").exists()
        finally:
            if bin_directory.is_symlink() or (hasattr(bin_directory, "is_junction") and bin_directory.is_junction()):
                remove_directory_link(bin_directory)
            real_bin.rename(bin_directory)
        external = root / "external-recovery"
        external.mkdir()
        retired_parent = prefix / "uninstalled"
        directory_link(retired_parent, external)
        try:
            run("uninstall.ps1")
            assert managed.exists() and shim.exists() and not list(external.iterdir())
        finally:
            remove_directory_link(retired_parent)
        run("install.ps1", rollback=True, should_pass=True)
        assert (managed / "current-version.txt").read_text().strip() == ids[0]
        private_data = prefix / "private-research-data.txt"
        private_data.write_text("External to managed application: preserve.\n", encoding="utf-8")
        run("uninstall.ps1", should_pass=True)
        assert not managed.exists() and not shim.exists() and private_data.is_file()
        assert len(list((prefix / "uninstalled").glob("*/liquid-agent"))) == 1
    print(f"{count} PowerShell/.NET ownership fixtures passed; all disposable data cleaned.")
    print("No Windows native application binary was built, launched or claimed accepted.")


if __name__ == "__main__":
    main()

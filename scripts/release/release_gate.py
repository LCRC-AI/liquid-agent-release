#!/usr/bin/env python3
"""Require fresh, full native acceptance before exporting installation kits."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile


REPO = Path(__file__).resolve().parents[2]


def require_runtime_acceptance(
    report_directory: Path, *, app: Path | None = None,
    binary: Path | None = None, resources: Path | None = None,
    report_name: str | None = None,
    installed_user_data_dir: Path | None = None, installed_temp_dir: Path | None = None,
) -> Path:
    """Run the real app, not source imports or an earlier candidate's report.

    No bypass is offered by the high-level release entry. Lower-level compile
    and assembly commands can still create explicit intermediate candidates.
    The acceptance runner owns its synthetic inputs, provider checks with no
    model generation and no real credentials,
    isolated configuration, temporary ports and service cleanup.
    """
    if (app is not None and (binary is not None or resources is not None)) or (
        app is None and (binary is None or resources is None)
    ):
        raise ValueError("Pass either app, or both binary and resources, for native acceptance.")
    if (installed_user_data_dir is None) != (installed_temp_dir is None):
        raise ValueError("Pass both installed storage paths together.")
    script = REPO / "scripts/release_acceptance.py"
    if not script.is_file():
        raise RuntimeError("The full native acceptance runner is missing; no installer can be exported.")
    report_directory.mkdir(parents=True, exist_ok=True)
    name = report_name or ("app-acceptance.json" if app else "native-acceptance.json")
    if Path(name).name != name or not name.endswith(".json"):
        raise ValueError("Acceptance report name must be a simple JSON filename.")
    report = report_directory / name
    # Never accept stale success after a new runner failure/crash. Preserve an
    # earlier report for diagnosis rather than silently overwriting its history.
    if report.exists():
        if report.is_symlink() or not report.is_file():
            raise RuntimeError("Acceptance report path must be an ordinary file.")
        report.rename(report.with_name(report.name + ".previous-" + str(time.time_ns())))
    command = [sys.executable, str(script)]
    if app:
        command.extend(["--app", str(app.resolve())])
    else:
        command.extend(["--binary", str(binary.resolve()), "--resources", str(resources.resolve())])
    command.extend(["--report", str(report.resolve())])
    if installed_user_data_dir is not None:
        command.extend(["--installed-user-data-dir", str(installed_user_data_dir),
                        "--installed-temp-dir", str(installed_temp_dir)])
    print("Full native release acceptance (synthetic data; no generation; isolated ports):", flush=True)
    print("+ " + " ".join(command), flush=True)
    # Each child operation is bounded and cleaned up by the acceptance runner.
    # An outer subprocess timeout could kill that runner before its finally
    # cleanup, so the parent waits for its explicit pass/fail result instead.
    subprocess.run(command, cwd=REPO, check=True)
    if not report.is_file() or report.is_symlink():
        raise RuntimeError("Native acceptance did not write a fresh ordinary report; no installer was exported.")
    result = json.loads(report.read_text(encoding="utf-8"))
    if result.get("status") != "passed":
        raise RuntimeError("Native acceptance did not pass; no installer was exported.")
    if result.get("model_generation_requests_sent") != 0 or result.get("real_api_credentials_used") is not False:
        raise RuntimeError("Native acceptance did not preserve the no-generation/no-real-credentials boundary.")
    if result.get("temporary_data_removed") is not True or result.get("agent_owned_services_stopped") is not True:
        raise RuntimeError("Native acceptance cleanup was incomplete; no installer was exported.")
    if installed_user_data_dir is not None and (
        result.get("installed_storage", {}).get("user_data") != str(installed_user_data_dir)
        or result.get("installed_storage", {}).get("temporary") != str(installed_temp_dir)
    ):
        raise RuntimeError("Native acceptance did not use the explicitly selected installed storage.")
    return report


def require_installed_posix_kit_acceptance(cli_output: Path, report_directory: Path) -> tuple[Path, Path]:
    """Install an extracted archive at an isolated prefix, then test its shim.

    This is a real native installation/reinstallation/uninstallation, not a
    source fixture. It never uses the owner's default prefix or credentials.
    The high-level caller can retain candidate archives outside final outputs
    until this stage succeeds.
    """
    from finalize_release import (artifact_binding, digest, read_json,
                                  validate_archive_records, validate_posix_kit)
    cli_output, report_directory = cli_output.resolve(), report_directory.resolve()
    outer = read_json(cli_output / "manifest.json")
    original = Path(outer["kit"]).resolve()
    if not original.is_relative_to(cli_output) or original == cli_output:
        raise ValueError("Candidate kit must remain inside its dedicated output directory.")
    manifest = validate_posix_kit(original)
    if manifest["release_id"] != outer["release_id"]:
        raise ValueError("Candidate kit/export identities do not match.")
    archives = validate_archive_records(cli_output, outer)
    if sys.platform == "darwin" and manifest.get("platform") == "macos-arm64":
        archive = next(path for path in archives if path.suffix == ".zip")
    elif sys.platform == "linux" and str(manifest.get("platform", "")).startswith("linux-"):
        archive = next(path for path in archives if path.name.endswith(".tar.gz"))
    else:
        raise ValueError("Installed POSIX acceptance requires the matching actual macOS/Linux host.")
    binding = artifact_binding(original)
    lifecycle = {"schema_version": 1, "status": "running", "artifact_binding": binding,
                 "archive": archive.name, "archive_sha256": digest(archive),
                 "model_generation_requests_sent": 0, "real_api_credentials_used": False}
    report_directory.mkdir(parents=True, exist_ok=True)
    lifecycle_path = report_directory / "cli-install-acceptance.json"
    if lifecycle_path.exists():
        if lifecycle_path.is_symlink() or not lifecycle_path.is_file():
            raise ValueError("Installation report path must be an ordinary file.")
        lifecycle_path.rename(lifecycle_path.with_name(lifecycle_path.name + ".previous-" + str(time.time_ns())))
    installed_report = report_directory / "installed-kit-acceptance.json"
    try:
        with tempfile.TemporaryDirectory(prefix="liquid-installed-kit-acceptance-") as scratch:
            task_root = Path(scratch).resolve()
            extracted, prefix = task_root / "extracted", task_root / "isolated-prefix"
            extracted.mkdir()
            if archive.suffix == ".zip":
                with zipfile.ZipFile(archive) as stream:
                    for entry in stream.infolist():
                        path = Path(entry.filename)
                        if path.is_absolute() or ".." in path.parts or "\\" in entry.filename or any(ord(char) < 32 for char in entry.filename):
                            raise ValueError("Candidate ZIP contains an unsafe extraction path.")
                subprocess.run(["/usr/bin/ditto", "-x", "-k", str(archive), str(extracted)], check=True)
            else:
                with tarfile.open(archive) as stream:
                    stream.extractall(extracted, filter="data")
            kit = extracted / original.name
            validate_posix_kit(kit)
            if artifact_binding(kit) != binding:
                raise ValueError("Extracted archive differs from the immutable candidate kit.")
            # Keep system tools for the installer only. The scientific harness
            # independently replaces PATH and isolates every runtime directory.
            env = {key: value for key, value in os.environ.items() if key in {"HOME", "USER", "LANG", "LC_ALL"}}
            env.update(PATH=os.defpath, TMPDIR=str(task_root), LIQUID_AGENT_NO_OPEN="1")
            sentinel = task_root / "independent-user-data/sentinel.txt"
            sentinel.parent.mkdir()
            sentinel.write_text("Synthetic private data survives application removal.\n", encoding="utf-8")
            sentinel_sha = digest(sentinel)
            command = ["/bin/sh", str(kit / "install.sh"), "--prefix", str(prefix)]
            subprocess.run(command, cwd=kit, env=env, check=True, capture_output=True, text=True)
            managed = prefix / "share/liquid-agent"
            owner, current, shim = managed / ".liquid-agent-cli-owner", managed / "current", prefix / "bin/liquid-agent"
            if current.read_text().strip() != manifest["release_id"]:
                raise ValueError("Actual installer selected the wrong candidate version.")
            installed = managed / "versions" / manifest["release_id"]
            if artifact_binding(installed) != binding:
                raise ValueError("Actual installed runtime/launcher differs from the candidate kit.")
            snapshots = {"owner": digest(owner), "current": digest(current), "shim": digest(shim)}
            subprocess.run(command, cwd=kit, env=env, check=True, capture_output=True, text=True)
            if snapshots != {"owner": digest(owner), "current": digest(current), "shim": digest(shim)} or digest(sentinel) != sentinel_sha:
                raise ValueError("Same-version reinstallation changed ownership, shim, version or independent data.")
            lifecycle["installation"] = {"install_passed": True, "same_version_reinstall_passed": True,
                                         "ownership_marker_unchanged": True, "current_pointer_unchanged": True}
            require_runtime_acceptance(report_directory, binary=shim, resources=installed / "runtime",
                                       report_name="installed-kit-acceptance.json")
            if artifact_binding(installed) != binding or digest(shim) != snapshots["shim"]:
                raise ValueError("Full runtime acceptance changed the installed application or command shim.")
            accepted = read_json(installed_report)
            accepted["artifact_binding"] = binding | {"kit_path": str(original), "installed_shim_sha256": snapshots["shim"],
                                                     "installed_version_files_match_original_kit": True}
            installed_report.write_text(json.dumps(accepted, indent=2) + "\n", encoding="utf-8")
            subprocess.run(["/bin/sh", str(kit / "uninstall.sh"), "--prefix", str(prefix)], cwd=kit, env=env,
                           check=True, capture_output=True, text=True)
            if managed.exists() or shim.exists() or digest(sentinel) != sentinel_sha:
                raise ValueError("Actual uninstall did not retire the owned app/shim while preserving independent data.")
            lifecycle["uninstall"] = {"passed": True, "independent_user_data_preserved": True}
            lifecycle["full_entry_acceptance"] = {"status": "passed", "report": installed_report.name, "sha256": digest(installed_report)}
        lifecycle["cleanup"] = {"temporary_root_removed": True}
        lifecycle["status"] = "passed"
    except Exception as error:
        lifecycle["status"] = "failed"
        lifecycle["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        lifecycle_path.write_text(json.dumps(lifecycle, indent=2) + "\n", encoding="utf-8")
    return installed_report, lifecycle_path

#!/usr/bin/env python3
"""Finalize existing macOS artifacts only after app and installed-kit acceptance."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import time

from build_cli_kit import runtime_inventory_text, validate_runtime


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path: Path) -> dict:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Expected an ordinary JSON record: {path}")
    result = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(result, dict):
        raise ValueError(f"Expected a JSON mapping: {path}")
    return result


def require_passed_report(path: Path) -> dict:
    report = read_json(path)
    if report.get("status") != "passed":
        raise ValueError(f"Actual runtime acceptance did not pass: {path}")
    if report.get("model_generation_requests_sent") != 0 or report.get("real_api_credentials_used") is not False:
        raise ValueError("Acceptance must record no model generation and no real credentials.")
    if report.get("temporary_data_removed") is not True or report.get("agent_owned_services_stopped") is not True:
        raise ValueError("Acceptance cleanup must have completed.")
    if not report.get("path_without_python_node"):
        raise ValueError("Acceptance did not exercise a PATH without development Python/Node.")
    for name in ("cli_analysis", "cli_rna_contrast", "cli_matrix_ml", "codex", "web", "restart", "browser_close"):
        if not report.get(name):
            raise ValueError(f"Full runtime acceptance is missing {name}: {path}")
    return report


def validate_archive_records(output: Path, manifest: dict) -> list[Path]:
    records = manifest.get("archives")
    if not isinstance(records, dict) or not records:
        raise ValueError("Current kit export has no archive inventory.")
    archives = []
    for name, checksum in records.items():
        if not isinstance(name, str) or Path(name).name != name or not name.endswith((".zip", ".tar.gz")):
            raise ValueError("Kit archive inventory must contain only simple ZIP/tar.gz names.")
        if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
            raise ValueError("Kit archive inventory contains an invalid SHA256.")
        archive = output / name
        if not archive.is_file() or archive.is_symlink() or digest(archive) != checksum:
            raise ValueError(f"Current exported archive changed or is missing: {archive}")
        archives.append(archive)
    return archives


def validate_posix_kit(kit: Path) -> dict:
    """Verify immutable downloaded payload, including empty dirs and links."""
    if not kit.is_dir() or kit.is_symlink():
        raise ValueError("CLI kit must be an ordinary existing directory.")
    validate_runtime(kit / "runtime")
    expected = (kit / "RUNTIME-INVENTORY").read_text(encoding="utf-8")
    if runtime_inventory_text(kit / "runtime") != expected:
        raise ValueError("CLI runtime inventory changed or contains unexpected files.")
    records = {}
    for line in (kit / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        if not re.fullmatch(r"[0-9a-f]{64}  .+", line):
            raise ValueError("CLI payload checksum record is malformed.")
        checksum, relative = line.split("  ", 1)
        path = PurePosixPath(relative)
        if path.is_absolute() or ".." in path.parts or relative in records or "\\" in relative:
            raise ValueError("CLI payload checksum path is unsafe or repeated.")
        original = kit / relative
        if not original.is_file() or not original.resolve().is_relative_to(kit.resolve()) or digest(original) != checksum:
            raise ValueError(f"CLI payload checksum failed: {relative}")
        records[relative] = checksum
    actual = {path.relative_to(kit).as_posix() for path in kit.rglob("*") if path.is_file() and path != kit / "SHA256SUMS"}
    if actual != set(records):
        raise ValueError("CLI kit contains missing or unexpected files outside its immutable checksum set.")
    return read_json(kit / "manifest.json")


def artifact_binding(kit: Path) -> dict:
    manifest = read_json(kit / "manifest.json")
    return {
        "kit_release_id": manifest["release_id"],
        "kit_manifest_sha256": digest(kit / "manifest.json"),
        "runtime_build_info_sha256": digest(kit / "runtime/build-info.json"),
        "native_sha256": digest(kit / "runtime/native/liquid-agent"),
        "launcher_sha256": digest(kit / "bin/liquid-agent"),
    }


def validate_build_binding(report: dict, build: dict) -> None:
    doctor = report.get("doctor", {})
    if doctor.get("status") != "ok" or doctor.get("packaged") is not True:
        raise ValueError("The accepted runtime doctor is not a complete packaged runtime.")
    recorded = doctor.get("build", {})
    for field in ("version", "platform", "built_at", "compilation_inputs_sha256", "source_tree_sha256"):
        if not build.get(field) or recorded.get(field) != build[field]:
            raise ValueError(f"Acceptance belongs to a different compiled build: {field}")


def replace_record(path: Path, text: str) -> None:
    if path.exists():
        if path.is_symlink() or not path.is_file():
            raise ValueError("Final metadata target must be an ordinary file.")
        shutil.copy2(path, path.with_name(path.name + ".previous-" + str(time.time_ns())))
    temporary = path.with_name(path.name + ".staging-" + str(time.time_ns()))
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def finalize(output: Path, cli_output: Path, app_report: Path, installed_report: Path,
             *, installer_report: Path | None = None, app_archives: list[Path] | None = None) -> dict:
    output, cli_output = output.resolve(), cli_output.resolve()
    base = read_json(output / "manifest.json")
    if base.get("platform") != "macos-arm64":
        raise ValueError("This finalizer currently handles actual macOS arm64 app + POSIX-kit builds only.")
    exported = read_json(cli_output / "manifest.json")
    kit = Path(exported["kit"]).resolve()
    if not kit.is_relative_to(cli_output) or kit == cli_output:
        raise ValueError("Current kit manifest refers outside its dedicated CLI output directory.")
    inner = validate_posix_kit(kit)
    if exported.get("release_id") != inner.get("release_id") or inner.get("version") != base.get("version") or inner.get("platform") != base.get("platform"):
        raise ValueError("Top-level build and current kit identities do not match.")
    archives = validate_archive_records(cli_output, exported)
    app_root = output / base.get("native_app", "LIQUID-Agent.app") / "Contents/Resources/liquid-agent"
    build = read_json(app_root / "build-info.json")
    if digest(app_root / "build-info.json") != digest(kit / "runtime/build-info.json") or digest(app_root / "native/liquid-agent") != digest(kit / "runtime/native/liquid-agent"):
        raise ValueError("CLI kit did not preserve the accepted compiled app's runtime/build identity.")
    app_result, installed_result = require_passed_report(app_report), require_passed_report(installed_report)
    validate_build_binding(app_result, build)
    validate_build_binding(installed_result, build)
    expected_binding = artifact_binding(kit)
    compiled_input = build.get("compiled_native_input_sha256", expected_binding["native_sha256"])
    if (not isinstance(compiled_input, str) or not re.fullmatch(r"[0-9a-f]{64}", compiled_input)
            or base.get("compiled_native_input_sha256", compiled_input) != compiled_input):
        raise ValueError("Recorded compilation input differs from the accepted runtime build identity.")
    if any(installed_result.get("artifact_binding", {}).get(key) != value for key, value in expected_binding.items()):
        raise ValueError("Installed full-runtime acceptance is not bound to this exact kit and launcher.")
    installation = None
    if installer_report:
        installation = read_json(installer_report)
        if installation.get("status") != "passed":
            raise ValueError("Actual installation/reinstallation/uninstallation acceptance did not pass.")
        if any(installation.get("artifact_binding", {}).get(key) != value for key, value in expected_binding.items()):
            raise ValueError("Installation lifecycle report is not bound to the exact final kit.")
    for archive in app_archives or []:
        archive = archive.resolve()
        if not archive.is_relative_to(output) or not archive.is_file() or archive.is_symlink() or not archive.name.endswith((".zip", ".dmg")):
            raise ValueError("Optional app archives must be explicit ordinary files inside this output.")
        archives.append(archive)
    def label(path: Path) -> str:
        return path.relative_to(output).as_posix() if path.is_relative_to(output) else str(path)
    def acceptance_record(path: Path) -> dict:
        return {"status": "passed", "report": label(path.resolve()), "sha256": digest(path)}
    files = [{"name": label(path), "bytes": path.stat().st_size, "sha256": digest(path)} for path in archives]
    manifest = base | {
        "release_status": "accepted", "finalized_at": datetime.now(timezone.utc).isoformat(),
        "primary_installer": "complete Web + CLI kit", "cli_kit_release_id": inner["release_id"],
        "cli_kit_manifest": {"file": label(kit / "manifest.json"), "sha256": digest(kit / "manifest.json")},
        "release_acceptance": {"app": acceptance_record(app_report), "installed_cli_kit": acceptance_record(installed_report)},
        "files": files, "artifact_binding": expected_binding,
        "compiled_native_input_sha256": compiled_input,
        "acceptance_boundary": {"model_generation_requests_sent": 0, "real_api_credentials_used": False, "external_api_traffic": "not monitored"},
    }
    if installation is not None:
        manifest["release_acceptance"]["installation_lifecycle"] = acceptance_record(installer_report)
    # All validation happens before any record changes. Archives/runtime remain
    # immutable; only this tool's metadata records are atomically replaced.
    replace_record(output / "SHA256SUMS", "".join(f"{row['sha256']}  {row['name']}\n" for row in files))
    replace_record(output / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="Private compiled-build directory containing acceptance evidence")
    parser.add_argument("--cli-output-dir", type=Path)
    parser.add_argument("--app-report", type=Path)
    parser.add_argument("--installed-report", type=Path)
    parser.add_argument("--installer-report", type=Path)
    parser.add_argument("--app-archive", type=Path, action="append", default=[])
    args = parser.parse_args()
    output = args.output_dir.resolve()
    result = finalize(output, args.cli_output_dir or output / "cli-kit",
                      args.app_report or output / "build-reports/app-acceptance.json",
                      args.installed_report or output / "build-reports/installed-kit-acceptance.json",
                      installer_report=args.installer_report, app_archives=args.app_archive)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

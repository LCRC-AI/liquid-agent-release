"""Windows distribution metadata fixtures; no Windows binary is executed."""

from __future__ import annotations

import argparse
import base64
import importlib
import json
import os
from pathlib import Path
import sys
import zipfile

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/release"))
try:
    NATIVE = importlib.import_module("build_native")
    DIST = importlib.import_module("build_windows_distribution")
    from fixture_paths import directory_link
    from cleanup_release_build import cleanup_release_build
finally:
    sys.path.pop(0)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def export(internal, destination):
    return DIST.export_distribution(internal, destination, receipt_dir=internal.parent.parent / "receipts")


@pytest.fixture
def accepted_windows(tmp_path):
    internal = tmp_path / "private/windows-x64"
    resources = internal / "native-resources"
    resources.mkdir(parents=True)
    build = {"version": "0.1.0", "platform": "windows-x64", "built_at": "fixture-only",
             "compilation_inputs_sha256": "a" * 64, "source_tree_sha256": "b" * 64}
    write_json(resources / "build-info.json", build)
    (resources / "native").mkdir()
    (resources / "native/liquid-agent.exe").write_text("Synthetic fixture; never execute.\n")
    (resources / "empty-resource-directory").mkdir()
    (resources / "EARLY-ACCESS-AGREEMENT.md").write_text("Synthetic unchanged agreement fixture.\n")
    (resources / "THIRD-PARTY-NOTICES.txt").write_text("Synthetic third-party notice fixture.\n")
    args = argparse.Namespace(output_dir=internal, version="0.1.0", target="windows-x64")
    archive = NATIVE.windows_kit(args, resources, internal / "build-reports")[0]
    exported = DIST.read_json(internal / "windows-kit.json")
    kit = Path(exported["kit"])
    binding = DIST.windows_artifact_binding(kit)
    records = {}
    for name in ("native", "installed_cli_kit", "installation_lifecycle"):
        report = {"status": "passed", "fixture_only": True, "model_generation_requests_sent": 0,
                  "real_api_credentials_used": False, "temporary_data_removed": True,
                  "agent_owned_services_stopped": True, "path_without_python_node": ["fixture-path"],
                  "doctor": {"status": "ok", "packaged": True, "build": build}}
        for field in ("cli_analysis", "cli_rna_contrast", "cli_matrix_ml", "codex", "web", "restart", "browser_close"):
            report[field] = {"fixture_only": True}
        if name != "native":
            report["artifact_binding"] = binding
        if name == "installation_lifecycle":
            report.update(installation={"install_passed": True, "same_version_reinstall_passed": True},
                          uninstall={"passed": True, "independent_user_data_preserved": True},
                          cleanup={"temporary_root_removed": True},
                          full_entry_acceptance={"status": "passed", "sha256": records["installed_cli_kit"]["sha256"]})
        path = internal / "build-reports" / (name + ".json")
        write_json(path, report)
        records[name] = {"status": "passed", "report": path.relative_to(internal).as_posix(), "sha256": DIST.digest(path)}
    manifest = {"name": "LIQUID-Agent", "version": "0.1.0", "platform": "windows-x64", "release_status": "accepted",
                "cli_kit_release_id": binding["kit_release_id"], "artifact_binding": binding,
                "cli_kit_manifest": {"file": (kit / "manifest.json").relative_to(internal).as_posix(),
                                     "sha256": DIST.digest(kit / "manifest.json")},
                "release_acceptance": records,
                "files": [{"name": archive.name, "sha256": DIST.digest(archive), "bytes": archive.stat().st_size}]}
    write_json(internal / "manifest.json", manifest)
    return internal, kit, archive, manifest


def test_three_public_files_preserve_zip_and_embedded_integrity(tmp_path, accepted_windows):
    internal, kit, archive, manifest = accepted_windows
    destination = tmp_path / "public/windows-x64"
    result = export(internal, destination)
    assert {row["name"] for row in result["files"]} == {"LIQUID-Agent-v0.1.0-windows-x64.zip", "Install.cmd", "INSTALL.md"}
    assert Path(result["receipt"]).is_file()
    assert not Path(result["receipt"]).is_relative_to(internal)
    assert DIST.digest(destination / "LIQUID-Agent-v0.1.0-windows-x64.zip") == DIST.digest(archive)
    command = (destination / "Install.cmd").read_text()
    encoded = command.split("-EncodedCommand ", 1)[1].splitlines()[0]
    powershell = base64.b64decode(encoded).decode("utf-16le")
    assert DIST.digest(archive) in powershell
    assert "Get-FileHash -LiteralPath $Archive" in powershell
    assert "Join-Path $Kit 'install.cmd'" in powershell
    assert "finally" in powershell and "Remove-Item -LiteralPath $Temporary" in powershell
    assert max(map(len, command.splitlines())) < 8191
    assert "-NoPath" in command and "-DataDirectory" in command and "-Rollback" in command
    with zipfile.ZipFile(archive) as stream:
        assert kit.name + "/runtime/empty-resource-directory/" in stream.namelist()
        assert kit.name + "/runtime/EARLY-ACCESS-AGREEMENT.md" in stream.namelist()
        assert kit.name + "/runtime/THIRD-PARTY-NOTICES.txt" in stream.namelist()


@pytest.mark.parametrize("report_name", ["native", "installed_cli_kit", "installation_lifecycle"])
def test_stale_report_blocks_export_without_touching_public(tmp_path, accepted_windows, report_name):
    internal, _, _, manifest = accepted_windows
    report = internal / manifest["release_acceptance"][report_name]["report"]
    report.write_text(report.read_text() + "\n")
    destination = tmp_path / "public/windows-x64"
    destination.mkdir(parents=True)
    (destination / "old-download.zip").write_text("Existing download preserved.\n")
    with pytest.raises(ValueError, match="report checksum"):
        export(internal, destination)
    assert list(destination.iterdir()) == [destination / "old-download.zip"]


def test_tampered_zip_blocks_export(tmp_path, accepted_windows):
    internal, _, archive, _ = accepted_windows
    archive.write_bytes(archive.read_bytes() + b"changed")
    destination = tmp_path / "public/windows-x64"
    with pytest.raises(ValueError, match="ZIP changed"):
        export(internal, destination)
    assert not destination.exists()


def test_compiled_input_must_match_accepted_runtime_metadata(tmp_path, accepted_windows):
    internal, _, _, manifest = accepted_windows
    manifest["compiled_native_input_sha256"] = "a" * 64
    write_json(internal / "manifest.json", manifest)
    destination = tmp_path / "public/windows-x64"
    with pytest.raises(ValueError, match="compilation input differs"):
        export(internal, destination)
    assert not destination.exists()


def test_modified_installer_blocks_export(tmp_path, accepted_windows):
    internal, kit, _, _ = accepted_windows
    (kit / "install.ps1").write_text("Modified fixture; never execute.\n")
    with pytest.raises(ValueError, match="installer or payload checksum"):
        export(internal, tmp_path / "public/windows-x64")


def test_lifecycle_missing_private_data_check_blocks_export(tmp_path, accepted_windows):
    internal, _, _, manifest = accepted_windows
    record = manifest["release_acceptance"]["installation_lifecycle"]
    report_path = internal / record["report"]
    report = DIST.read_json(report_path)
    del report["uninstall"]["independent_user_data_preserved"]
    write_json(report_path, report)
    record["sha256"] = DIST.digest(report_path)
    write_json(internal / "manifest.json", manifest)
    with pytest.raises(ValueError, match="lifecycle acceptance is incomplete"):
        export(internal, tmp_path / "public/windows-x64")


def test_existing_distribution_is_preserved_in_private_history(tmp_path, accepted_windows):
    internal, _, _, _ = accepted_windows
    destination = tmp_path / "public/windows-x64"
    original = export(internal, destination)
    result = export(internal, destination)
    previous = Path(result["previous_distribution"])
    assert previous.is_relative_to(internal / "distribution-history")
    assert DIST.inventory(previous) == original["files"]
    assert len(list(destination.iterdir())) == 3


def test_public_symlink_ancestor_is_rejected(tmp_path, accepted_windows):
    internal, _, _, _ = accepted_windows
    target = tmp_path / "actual-public"
    target.mkdir()
    linked = tmp_path / "linked-public"
    directory_link(linked, target)
    with pytest.raises(ValueError, match="link/junction"):
        export(internal, linked / "windows-x64")
    assert not list(target.iterdir())


def test_native_build_directory_symlink_is_rejected(tmp_path):
    target = tmp_path / "actual-build"
    target.mkdir()
    linked = tmp_path / "linked-build"
    directory_link(linked, target)
    with pytest.raises(ValueError, match="symlink or junction"):
        NATIVE.dedicated_directory(linked / "intermediate", "private build")


def native_options():
    return argparse.Namespace(output_dir=None, build_dir=None, work_dir=None, native_notices_dir=None,
                              codex_notices_dir=None, version="0.1.0", target="windows-x64")


def test_native_defaults_use_external_tools_and_project_cache(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    work = tmp_path / "external-work"
    tools = tmp_path / "external-tools"
    monkeypatch.setattr(NATIVE, "REPO", project)
    monkeypatch.setenv("LCRC_RELEASE_WORK_DIR", str(work))
    monkeypatch.setenv("LCRC_RELEASE_TOOLS_DIR", str(tools))
    args = native_options()
    NATIVE.configure_build_paths(args)
    assert args.distribution_dir == project / "release-artifacts/v0.1.0/windows-x64"
    assert args.work_dir == work / "windows-x64"
    assert args.output_dir == work / "artifacts/v0.1.0/windows-x64"
    assert args.tool_root == tools
    assert args.native_notices_dir == tools / "native-notices/windows-x64"
    assert args.codex_notices_dir == tools / "tools"
    assert not work.exists() and not tools.exists()


@pytest.mark.parametrize("option", ["work_dir", "build_dir"])
def test_explicit_private_build_paths_inside_project_are_rejected(tmp_path, monkeypatch, option):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(NATIVE, "REPO", project)
    monkeypatch.setenv("LCRC_RELEASE_WORK_DIR", str(tmp_path / "external-work"))
    monkeypatch.setenv("LCRC_RELEASE_TOOLS_DIR", str(tmp_path / "external-tools"))
    args = native_options()
    setattr(args, option, project / "private-intermediate")
    with pytest.raises(ValueError, match="outside the project workspace"):
        NATIVE.configure_build_paths(args)
    assert not (project / "private-intermediate").exists()


def test_explicit_work_path_enclosing_project_is_rejected(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(NATIVE, "REPO", project)
    monkeypatch.setenv("LCRC_RELEASE_WORK_DIR", str(tmp_path / "external-work"))
    monkeypatch.setenv("LCRC_RELEASE_TOOLS_DIR", str(tmp_path / "external-tools"))
    args = native_options()
    args.work_dir = tmp_path
    with pytest.raises(ValueError, match="dedicated|outside the project workspace"):
        NATIVE.configure_build_paths(args)


def test_windows_default_receipt_is_external(tmp_path, accepted_windows, monkeypatch):
    internal, _, _, _ = accepted_windows
    work = tmp_path / "external-work"
    monkeypatch.setenv("LCRC_RELEASE_WORK_DIR", str(work))
    result = DIST.export_distribution(internal, tmp_path / "public/windows-x64")
    assert Path(result["receipt"]).parent == work / "distribution-records"


def test_unowned_destination_is_preserved(tmp_path, accepted_windows):
    internal, _, _, _ = accepted_windows
    destination = tmp_path / "public/windows-x64"
    destination.mkdir(parents=True)
    (destination / "research-data.txt").write_text("Unrelated fixture is preserved.\n")
    with pytest.raises(ValueError, match="unowned or changed"):
        export(internal, destination)
    assert (destination / "research-data.txt").read_text() == "Unrelated fixture is preserved.\n"


def test_windows_cleanup_removes_owned_private_build_preserving_public_and_receipt(tmp_path, accepted_windows):
    internal, _, archive, _ = accepted_windows
    destination = tmp_path / "public/windows-x64"
    receipt = export(internal, destination)
    original = DIST.inventory(destination)
    result = cleanup_release_build(internal, destination, receipt, records_dir=tmp_path / "release-records")
    assert result["status"] == "completed"
    assert not internal.exists() and not archive.exists()
    assert DIST.inventory(destination) == original
    assert Path(receipt["receipt"]).is_file()
    records = Path(result["records"])
    assert (records / "cleanup-receipt.json").is_file()
    assert (records / "kit-records/payload-manifest.json").is_file()
    assert not list(records.rglob("*.zip"))


@pytest.mark.parametrize("mutation", ["public-file", "unknown-private-file", "duplicate-runtime", "kit-runtime", "private-junction"])
def test_windows_cleanup_rejects_changed_or_unowned_content_before_deletion(tmp_path, accepted_windows, mutation):
    internal, kit, archive, _ = accepted_windows
    destination = tmp_path / "public/windows-x64"
    receipt = export(internal, destination)
    external = tmp_path / "external-private-data"
    external.mkdir()
    sentinel = external / "preserve.txt"
    sentinel.write_text("Synthetic private data stays outside cleanup.\n")
    if mutation == "public-file":
        (destination / "INSTALL.md").write_text("User modification must survive.\n")
    elif mutation == "unknown-private-file":
        (internal / "research.csv").write_text("Synthetic user data must survive.\n")
    elif mutation == "duplicate-runtime":
        (internal / "native-resources/unknown.csv").write_text("Unowned duplicate-runtime data.\n")
    elif mutation == "kit-runtime":
        (kit / "runtime/native/liquid-agent.exe").write_text("Changed fixture native content.\n")
    else:
        directory_link(internal / "native-resources/private-link", external)
    names = {path.name for path in internal.iterdir()}
    with pytest.raises(ValueError):
        cleanup_release_build(internal, destination, receipt, records_dir=tmp_path / "release-records")
    assert {path.name for path in internal.iterdir()} == names
    assert archive.exists() and kit.exists() and sentinel.is_file()
    assert not (tmp_path / "release-records").exists()


def test_windows_cleanup_rejects_reparse_build_ancestor(tmp_path, accepted_windows):
    internal, kit, archive, _ = accepted_windows
    destination = tmp_path / "public/windows-x64"
    receipt = export(internal, destination)
    link = tmp_path / "private-link"
    directory_link(link, internal)
    with pytest.raises(ValueError, match="Symbolic-link|junction"):
        cleanup_release_build(link, destination, receipt, records_dir=tmp_path / "release-records")
    assert archive.is_file() and kit.is_dir()


@pytest.mark.parametrize("changed", [False, True])
def test_windows_cleanup_verifies_previous_distribution_history(tmp_path, accepted_windows, changed):
    internal, kit, archive, _ = accepted_windows
    destination = tmp_path / "public/windows-x64"
    export(internal, destination)
    receipt = export(internal, destination)
    previous = Path(receipt["previous_distribution"])
    if changed:
        (previous / "unowned.txt").write_text("Unowned history data must survive.\n")
        with pytest.raises(ValueError, match="distribution history"):
            cleanup_release_build(internal, destination, receipt, records_dir=tmp_path / "release-records")
        assert previous.is_dir() and archive.is_file() and kit.is_dir()
    else:
        result = cleanup_release_build(internal, destination, receipt, records_dir=tmp_path / "release-records")
        assert result["status"] == "completed" and not previous.exists() and not internal.exists()
    assert len(list(destination.iterdir())) == 3


@pytest.mark.skipif(os.name == "nt", reason="This guard specifically checks a non-Windows test host.")
def test_installed_windows_gate_rejects_non_native_host(tmp_path):
    with pytest.raises(ValueError, match="actual matching Windows runner"):
        NATIVE.require_installed_windows_kit_acceptance(tmp_path, tmp_path / "reports")

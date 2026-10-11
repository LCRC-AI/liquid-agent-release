"""Cleanup fixtures use tiny synthetic packages and never invoke native apps."""

from __future__ import annotations

import json
import os
from pathlib import Path
import plistlib
import shutil
import sys
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/release"))
import build_cli_kit as KIT
import build_distribution as DIST
import build_macos as MAC
import cleanup_release_build as CLEAN
from finalize_release import artifact_binding
from fixture_paths import directory_link, file_symlink, posix_syntax_run
sys.path.pop(0)


def write_json(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


@pytest.fixture
def build(tmp_path, monkeypatch):
    if os.name == "nt":
        # These are POSIX package metadata fixtures, never application runs.
        # Retain actual shell syntax validation through Git for Windows.
        proxy = SimpleNamespace(run=posix_syntax_run)
        monkeypatch.setattr(KIT, "subprocess", proxy)
        monkeypatch.setattr(DIST, "subprocess", proxy)
    external_work = tmp_path / "external-work"
    external_tools = tmp_path / "external-tools"
    tool = external_tools / "venv/bin/python"
    tool.parent.mkdir(parents=True)
    tool.write_text("Synthetic retained toolchain fixture.\n")
    monkeypatch.setattr(CLEAN, "build_work_root", lambda _: external_work)

    def create(platform="macos-arm64", optional_archive=False):
        internal = external_work / "artifacts/v0.1.0" / platform
        app = internal / "LIQUID-Agent.app"
        source = app / "Contents/Resources/liquid-agent" if platform == "macos-arm64" else internal / "native-resources"
        info = {"name": "LIQUID-Agent", "version": "0.1.0", "platform": platform, "built_at": "2026-10-06T00:00:00Z",
                "source_tree_sha256": "synthetic-source-fixture", "compilation_inputs_sha256": "synthetic-inputs-fixture"}
        contents = {"native/liquid-agent": "#!/bin/sh\nexit 0\n", "frontend/dist/index.html": "Synthetic workbench fixture.\n",
                    "configs/default.yaml": "synthetic_fixture: true\n", "templates/report.html.j2": "Synthetic template fixture.\n",
                    "EARLY-ACCESS-AGREEMENT.md": "Synthetic agreement fixture.\n", "THIRD-PARTY-NOTICES.txt": "Synthetic notices fixture.\n",
                    "build-dependencies.json": "{\"synthetic_fixture\": true}\n", "third-party-licenses/fixture.txt": "Synthetic third-party license fixture.\n"}
        for name, content in contents.items():
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        for name in ("skills", "ref", "frontend/dist/docs"):
            (source / name).mkdir(parents=True)
        (source / "native/liquid-agent").chmod(0o755)
        if not file_symlink(source / "third-party-licenses/alias", "fixture.txt"):
            (source / "third-party-licenses/alias").write_bytes((source / "third-party-licenses/fixture.txt").read_bytes())
        write_json(source / "build-info.json", info)
        if platform == "macos-arm64":
            plist = app / "Contents/Info.plist"
            with plist.open("wb") as target:
                plistlib.dump({"CFBundleIdentifier": "ai.lcrc.liquid-agent", "CFBundleShortVersionString": "0.1.0"}, target)
            (app / "Contents/MacOS").mkdir()
            (app / "Contents/MacOS/liquid-agent").write_text("Synthetic app launcher fixture.\n")
            (app / "Contents/Resources/LIQUID-Agent.icns").write_text("Synthetic icon fixture.\n")
            exported = KIT.create_kit(app, internal / "cli-kit", no_tar=False)
            MAC.write_user_files(internal, "0.1.0")
            for name in ("EARLY-ACCESS-AGREEMENT.md", "THIRD-PARTY-NOTICES.txt", "build-dependencies.json"):
                shutil.copy2(source / name, internal / name)
            shutil.copytree(source / "third-party-licenses", internal / "third-party-licenses", symlinks=True)
        else:
            exported = KIT.create_kit(None, internal / "cli-kit", resources=source, platform_name=platform, no_tar=False)
        kit = Path(exported["kit"])
        binding = artifact_binding(kit)
        reports = {}
        first = "app" if platform == "macos-arm64" else "native"
        for name in (first, "installed_cli_kit", "installation_lifecycle"):
            report = {"status": "passed", "model_generation_requests_sent": 0, "real_api_credentials_used": False,
                      "temporary_data_removed": True, "agent_owned_services_stopped": True,
                      "doctor": {"status": "ok", "packaged": True, "build": info}}
            if name != first:
                report["artifact_binding"] = binding
            path = internal / "build-reports" / (name + ".json")
            write_json(path, report)
            reports[name] = {"status": "passed", "report": path.relative_to(internal).as_posix(), "sha256": DIST.digest(path)}
        files = [{"name": "cli-kit/" + name, "sha256": checksum, "bytes": (internal / "cli-kit" / name).stat().st_size}
                 for name, checksum in exported["archives"].items()]
        if optional_archive:
            archive = internal / "LiquidAgent-v0.1.0-macos-arm64.dmg"
            archive.write_bytes(b"Synthetic optional app archive fixture.")
            files.append({"name": archive.name, "sha256": DIST.digest(archive), "bytes": archive.stat().st_size})
        manifest = {"name": "LIQUID-Agent", "version": "0.1.0", "platform": platform, "release_status": "accepted",
                    "cli_kit_release_id": exported["release_id"], "artifact_binding": binding, "release_acceptance": reports, "files": files}
        write_json(internal / "manifest.json", manifest)
        (internal / "SHA256SUMS").write_text("".join(f"{row['sha256']}  {row['name']}\n" for row in files))
        destination = tmp_path / "release-artifacts/v0.1.0" / platform
        receipt = DIST.export_distribution(internal, destination, receipt_dir=external_work / "distribution-records")
        return internal, destination, receipt, tool
    return create


def test_prunes_large_intermediates_preserves_public_three_and_external_tools(build):
    internal, destination, receipt, tool = build()
    public = {path.name: path.read_bytes() for path in destination.iterdir()}
    evidence = (internal / "build-reports/app.json").read_bytes()
    result = CLEAN.cleanup_release_build(internal, destination, receipt)
    assert result["status"] == "completed"
    assert not internal.exists()
    assert {path.name: path.read_bytes() for path in destination.iterdir()} == public
    records = Path(result["records"])
    assert (records / "build-reports/app.json").read_bytes() == evidence
    assert (records / "manifest.json").is_file()
    assert (records / "cli-kit/kit-records/RUNTIME-INVENTORY").is_file()
    assert (records / "cleanup-receipt.json").is_file()
    assert not list(records.rglob("*.zip"))
    assert not list(records.rglob("*.tar.gz"))
    assert tool.read_text() == "Synthetic retained toolchain fixture.\n"
    assert Path(receipt["receipt"]).is_file()


@pytest.mark.parametrize("problem", ["modified-download", "symlink-download", "unrelated-download", "unrelated-file", "unrelated-directory", "extra-runtime-file", "extra-app-file", "escaping-app-link"])
def test_unsafe_or_changed_paths_refuse_cleanup_before_deletions(build, problem):
    internal, destination, receipt, tool = build()
    if problem == "modified-download":
        (destination / "INSTALL.md").write_text("Synthetic user modification.\n")
    elif problem == "symlink-download":
        target = destination / "INSTALL.md"
        target.unlink()
        if not file_symlink(target, tool):
            pytest.skip("Windows account cannot create file symlinks; public hash changes and real directory reparse guards are covered separately.")
    elif problem == "unrelated-download":
        (destination / "research.txt").write_text("Synthetic user research fixture.\n")
    elif problem == "unrelated-file":
        (internal / "research.txt").write_text("Synthetic research fixture.\n")
    elif problem == "unrelated-directory":
        (internal / "research-results").mkdir()
    elif problem == "extra-runtime-file":
        kit = next((internal / "cli-kit").glob("*-kit"))
        (kit / "runtime/unexpected-research.txt").write_text("Synthetic research fixture.\n")
    elif problem == "extra-app-file":
        (internal / "LIQUID-Agent.app/Contents/unexpected-research.txt").write_text("Synthetic research fixture.\n")
    else:
        directory_link(internal / "LIQUID-Agent.app/Contents/Resources/liquid-agent/outside", tool.parent)
    names = {path.name for path in internal.iterdir()}
    with pytest.raises(ValueError):
        CLEAN.cleanup_release_build(internal, destination, receipt)
    assert {path.name for path in internal.iterdir()} == names
    assert (internal / "cli-kit").is_dir()
    assert (internal / "LIQUID-Agent.app").is_dir()
    assert not (internal.parents[2] / "release-records").exists()
    assert tool.exists()


def test_top_level_symlink_build_path_is_never_followed(tmp_path, build):
    internal, destination, receipt, _ = build()
    link = tmp_path / "build-link"
    directory_link(link, internal)
    with pytest.raises(ValueError, match="Symbolic-link"):
        CLEAN.cleanup_release_build(link, destination, receipt)
    assert (internal / "LIQUID-Agent.app").is_dir()


def test_cleanup_rejects_symlink_ancestor_hidden_by_parent_traversal(tmp_path, build):
    internal, destination, receipt, _ = build()
    target = tmp_path / "actual-target/inner"
    target.mkdir(parents=True)
    alias = tmp_path / "alias"
    directory_link(alias, target)
    with pytest.raises(ValueError, match="Symbolic-link"):
        CLEAN.cleanup_release_build(internal, alias / ".." / "public", receipt)
    assert (internal / "LIQUID-Agent.app").is_dir()
    assert DIST._inventory(destination) == receipt["files"]
    assert not (tmp_path / "public").exists()
    assert not (target.parent / "public").exists()


def test_modified_private_manifest_and_archives_are_preserved(build):
    internal, destination, receipt, _ = build()
    manifest = json.loads((internal / "manifest.json").read_text())
    manifest["source"] = "Synthetic metadata modification."
    write_json(internal / "manifest.json", manifest)
    with pytest.raises(ValueError, match="metadata changed"):
        CLEAN.cleanup_release_build(internal, destination, receipt)
    assert (internal / "cli-kit").is_dir()


def test_finder_metadata_is_disposable_but_public_metadata_is_preserved(build):
    internal, destination, receipt, _ = build()
    (internal / ".DS_Store").write_bytes(b"Synthetic private Finder preferences.")
    (destination / ".DS_Store").write_bytes(b"Synthetic public Finder preferences.")
    CLEAN.cleanup_release_build(internal, destination, receipt)
    assert not internal.exists()
    assert (destination / ".DS_Store").read_bytes() == b"Synthetic public Finder preferences."


def test_known_prior_public_output_is_deleted_using_receipt_inventory(build):
    internal, destination, receipt, _ = build()
    receipt = DIST.export_distribution(internal, destination, receipt_dir=Path(receipt["receipt"]).parent)
    previous = Path(receipt["previous_distribution"])
    assert previous.exists()
    CLEAN.cleanup_release_build(internal, destination, receipt)
    assert not previous.exists()
    assert not internal.exists()


def test_changed_prior_public_output_refuses_cleanup(build):
    internal, destination, receipt, _ = build()
    receipt = DIST.export_distribution(internal, destination, receipt_dir=Path(receipt["receipt"]).parent)
    previous = Path(receipt["previous_distribution"])
    (previous / "research.txt").write_text("Synthetic private research fixture.\n")
    with pytest.raises(ValueError):
        CLEAN.cleanup_release_build(internal, destination, receipt)
    assert previous.exists()
    assert (internal / "LIQUID-Agent.app").exists()


def test_explicit_optional_app_archive_is_retained_outside_public(build):
    internal, destination, receipt, _ = build(optional_archive=True)
    name = "LiquidAgent-v0.1.0-macos-arm64.dmg"
    result = CLEAN.cleanup_release_build(internal, destination, receipt, preserve_names=(name,))
    assert result["status"] == "completed"
    assert [path.name for path in internal.iterdir()] == [name]
    assert len(list(destination.iterdir())) == 3


def test_tools_or_compiler_extras_require_separate_assessment(build):
    internal, destination, receipt, tool = build()
    with pytest.raises(ValueError, match="separate ownership assessment"):
        CLEAN.cleanup_release_build(internal, destination, receipt, extra_intermediates=(tool.parent.parent,))
    assert tool.exists()
    assert (internal / "LIQUID-Agent.app").exists()


def test_linux_resources_are_removed_without_using_a_macos_app(build):
    internal, destination, receipt, tool = build("linux-x64")
    result = CLEAN.cleanup_release_build(internal, destination, receipt)
    assert result["status"] == "completed"
    assert not internal.exists()
    assert tool.exists()
    assert {path.name for path in destination.iterdir()} == {"LiquidAgent-v0.1.0-linux-x64-kit.tar.gz", "install.sh", "INSTALL.md"}


def empty_app_archive_history(internal):
    accepted = json.loads((internal / "manifest.json").read_text())
    previous = {"name": "LIQUID-Agent", "version": accepted["version"], "platform": accepted["platform"],
                "native_app": "LIQUID-Agent.app", "files": [],
                "compiled_native_input_sha256": accepted["artifact_binding"]["native_sha256"]}
    checksum = internal / "SHA256SUMS.previous-100"
    checksum.write_bytes(b"\n")
    record = internal / "manifest.json.previous-101"
    write_json(record, previous)
    return checksum, record, previous


def test_no_app_archives_history_is_preserved_byte_for_byte(build):
    internal, destination, receipt, _ = build()
    checksum, record, _ = empty_app_archive_history(internal)
    original = record.read_bytes()
    public = DIST._inventory(destination)
    result = CLEAN.cleanup_release_build(internal, destination, receipt)
    assert result["status"] == "completed"
    records = Path(result["records"])
    assert (records / checksum.name).read_bytes() == b"\n"
    assert (records / record.name).read_bytes() == original
    assert DIST._inventory(destination) == public
    assert not internal.exists()


@pytest.mark.parametrize("data", [b"", b"\n", b"\n\n", b" \n", b"0" * 64 + b"  archive.zip\n\n"])
def test_current_empty_or_blank_checksum_is_never_accepted(build, data):
    internal, destination, receipt, _ = build()
    empty_app_archive_history(internal)
    (internal / "SHA256SUMS").write_bytes(data)
    names = {path.name for path in internal.iterdir()}
    public = DIST._inventory(destination)
    with pytest.raises(ValueError, match="checksum evidence is malformed"):
        CLEAN.cleanup_release_build(internal, destination, receipt)
    assert {path.name for path in internal.iterdir()} == names
    assert DIST._inventory(destination) == public
    assert not (internal.parents[2] / "release-records").exists()


@pytest.mark.parametrize("problem", ["missing-manifest", "wrong-product", "wrong-version", "wrong-platform",
                                     "wrong-native", "nonempty-files", "missing-files", "accepted-manifest",
                                     "wrong-app", "ambiguous-manifests", "ambiguous-checksums", "empty-bytes",
                                     "double-newline", "space", "blank-after-record", "linux"])
def test_unowned_or_ambiguous_blank_history_is_preserved_without_cleanup(build, problem):
    internal, destination, receipt, _ = build("linux-x64" if problem == "linux" else "macos-arm64")
    checksum, record, previous = empty_app_archive_history(internal)
    if problem == "missing-manifest":
        record.unlink()
    elif problem == "wrong-product":
        previous["name"] = "Other application"
    elif problem == "wrong-version":
        previous["version"] = "0.2.0"
    elif problem == "wrong-platform":
        previous["platform"] = "linux-x64"
    elif problem == "wrong-native":
        previous["compiled_native_input_sha256"] = "0" * 64
    elif problem == "nonempty-files":
        previous["files"] = [{"name": "unexpected.zip", "sha256": "0" * 64}]
    elif problem == "missing-files":
        del previous["files"]
    elif problem == "accepted-manifest":
        previous["release_status"] = "accepted"
    elif problem == "wrong-app":
        previous["native_app"] = "Other.app"
    elif problem == "ambiguous-manifests":
        write_json(internal / "manifest.json.previous-102", previous)
    elif problem == "ambiguous-checksums":
        (internal / "SHA256SUMS.previous-102").write_bytes(b"\n")
    elif problem in {"empty-bytes", "double-newline", "space", "blank-after-record"}:
        checksum.write_bytes({"empty-bytes": b"", "double-newline": b"\n\n", "space": b" \n",
                              "blank-after-record": b"0" * 64 + b"  archive.zip\n\n"}[problem])
    if problem != "missing-manifest":
        write_json(record, previous)
    names = {path.name for path in internal.iterdir()}
    public = DIST._inventory(destination)
    with pytest.raises(ValueError):
        CLEAN.cleanup_release_build(internal, destination, receipt)
    assert {path.name for path in internal.iterdir()} == names
    assert checksum.exists()
    assert DIST._inventory(destination) == public
    assert not (internal.parents[2] / "release-records").exists()

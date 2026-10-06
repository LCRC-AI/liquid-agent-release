"""Small fixtures for verified public downloads; never build or run the app."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("liquid_release_distribution", ROOT / "scripts/release/build_distribution.py")
assert SPEC and SPEC.loader
DIST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DIST)


@pytest.fixture(autouse=True)
def isolated_receipts(tmp_path, monkeypatch):
    monkeypatch.setattr(DIST, "REPO", tmp_path / "workspace")
    monkeypatch.setattr(DIST, "build_work_root", lambda _: tmp_path / "external-build-work")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


@pytest.fixture
def accepted_build(tmp_path):
    def create(platform="macos-arm64", compiled_native_input_sha256=None):
        internal = tmp_path / "private" / platform
        kit_name = f"LiquidAgent-v0.1.0-{platform}-kit"
        kit = internal / "cli-kit" / kit_name
        kit.mkdir(parents=True)
        installer = kit / "install.sh"
        installer.write_text('''#!/bin/sh
set -eu
if [ "${OUTER_FIXTURE_FAIL:-0}" = 1 ]; then exit 7; fi
printf '%s\\n' "$@" > "$OUTER_FIXTURE_MARKER"
''', encoding="utf-8")
        installer.chmod(0o755)
        inner = {"version": "0.1.0", "platform": platform, "release_id": "0.1.0-123456abcdef"}
        write_json(kit / "manifest.json", inner)
        (kit / "runtime").mkdir()
        (kit / "runtime/native").mkdir()
        (kit / "runtime/native/liquid-agent").write_text("Synthetic native fixture.\n")
        (kit / "bin").mkdir()
        (kit / "bin/liquid-agent").write_text("Synthetic launcher fixture.\n")
        build = {"version": "0.1.0", "platform": platform, "built_at": "2026-10-05T20:39:59Z",
                 "compilation_inputs_sha256": "synthetic-compile-fixture", "source_tree_sha256": "synthetic-source-fixture"}
        if compiled_native_input_sha256 is not None:
            build["compiled_native_input_sha256"] = compiled_native_input_sha256
        write_json(kit / "runtime/build-info.json", build)
        (kit / "runtime/EARLY-ACCESS-AGREEMENT.md").write_text("Synthetic agreement fixture.\n")
        (kit / "runtime/THIRD-PARTY-NOTICES.txt").write_text("Synthetic license fixture.\n")
        (kit / "runtime/license-alias").symlink_to("THIRD-PARTY-NOTICES.txt")
        archive = kit.parent / (kit_name + ".tar.gz")
        with tarfile.open(archive, "w:gz") as stream:
            stream.add(kit, arcname=kit_name)
        binding = {"kit_release_id": inner["release_id"], "kit_manifest_sha256": DIST.digest(kit / "manifest.json"),
                   "launcher_sha256": DIST.digest(kit / "bin/liquid-agent"),
                   "native_sha256": DIST.digest(kit / "runtime/native/liquid-agent"),
                   "runtime_build_info_sha256": DIST.digest(kit / "runtime/build-info.json")}
        reports = {}
        first = "app" if platform == "macos-arm64" else "native"
        for name in (first, "installed_cli_kit", "installation_lifecycle"):
            report = {"status": "passed", "model_generation_requests_sent": 0, "real_api_credentials_used": False,
                      "temporary_data_removed": True, "agent_owned_services_stopped": True,
                      "doctor": {"status": "ok", "packaged": True, "build": build}}
            if name != first:
                report["artifact_binding"] = binding
            # Preserve the shape of historical accepted lifecycle evidence.
            if name == "installation_lifecycle":
                report["cleanup"] = {"status": "completed", "temporary_original_path_removed": True}
            path = internal / "build-reports" / (name + ".json")
            write_json(path, report)
            reports[name] = {"status": "passed", "report": path.relative_to(internal).as_posix(), "sha256": DIST.digest(path)}
        manifest = {"version": "0.1.0", "platform": platform, "release_status": "accepted",
                    "cli_kit_release_id": inner["release_id"], "artifact_binding": binding, "release_acceptance": reports,
                    "files": [{"name": archive.relative_to(internal).as_posix(), "bytes": archive.stat().st_size, "sha256": DIST.digest(archive)}]}
        if compiled_native_input_sha256 is not None:
            manifest["compiled_native_input_sha256"] = compiled_native_input_sha256
        write_json(internal / "manifest.json", manifest)
        return internal, archive, manifest
    return create


def public_destination(tmp_path):
    return tmp_path / "release-artifacts/v0.1.0/macos-arm64"


def run_wrapper(destination, tmp_path, *arguments, fail=False):
    temporary = tmp_path / "installer-temporary"
    temporary.mkdir(exist_ok=True)
    marker = tmp_path / "delegated-arguments.txt"
    environment = dict(os.environ, TMPDIR=str(temporary), OUTER_FIXTURE_MARKER=str(marker), OUTER_FIXTURE_FAIL="1" if fail else "0")
    result = subprocess.run(["/bin/sh", str(destination / "Install.command"), *arguments],
                            capture_output=True, text=True, env=environment, timeout=20)
    return result, marker, temporary


def test_three_files_preserve_archive_and_private_evidence(tmp_path, accepted_build):
    internal, archive, manifest = accepted_build()
    evidence = {path: path.read_bytes() for path in (internal / "build-reports").glob("*.json")}
    destination = public_destination(tmp_path)
    receipt = DIST.export_distribution(internal, destination)
    assert set(path.name for path in destination.iterdir()) == {archive.name, "Install.command", "INSTALL.md"}
    assert (destination / archive.name).read_bytes() == archive.read_bytes()
    assert manifest["files"][0]["sha256"] in (destination / "Install.command").read_text()
    assert "EARLY" not in set(path.name for path in destination.iterdir())
    with tarfile.open(destination / archive.name) as stream:
        assert any(path.endswith("runtime/EARLY-ACCESS-AGREEMENT.md") for path in stream.getnames())
        assert any(path.endswith("runtime/THIRD-PARTY-NOTICES.txt") for path in stream.getnames())
    assert Path(receipt["receipt"]).parent == DIST.build_work_root(DIST.REPO) / "distribution-records"
    assert all(path.read_bytes() == content for path, content in evidence.items())
    assert not list((internal / "build-reports").glob(".distribution-stage-*"))


def test_wrapper_verifies_extracts_forwards_spaced_arguments_and_cleans(tmp_path, accepted_build):
    internal, _, _ = accepted_build()
    destination = public_destination(tmp_path)
    DIST.export_distribution(internal, destination)
    result, marker, temporary = run_wrapper(destination, tmp_path, "--prefix", str(tmp_path / "prefix with spaces"), "--rollback")
    assert result.returncode == 0, result.stdout + result.stderr
    assert marker.read_text().splitlines() == ["--prefix", str(tmp_path / "prefix with spaces"), "--rollback"]
    assert list(temporary.iterdir()) == []


def test_wrapper_retains_failure_status_and_cleans(tmp_path, accepted_build):
    internal, _, _ = accepted_build()
    destination = public_destination(tmp_path)
    DIST.export_distribution(internal, destination)
    result, marker, temporary = run_wrapper(destination, tmp_path, fail=True)
    assert result.returncode == 7
    assert not marker.exists()
    assert list(temporary.iterdir()) == []


def test_wrapper_rejects_tampered_archive_before_delegation(tmp_path, accepted_build):
    internal, archive, _ = accepted_build()
    destination = public_destination(tmp_path)
    DIST.export_distribution(internal, destination)
    with (destination / archive.name).open("ab") as stream:
        stream.write(b"Synthetic corruption fixture.\n")
    result, marker, temporary = run_wrapper(destination, tmp_path)
    assert result.returncode != 0
    assert "checksum failed" in result.stderr
    assert not marker.exists()
    assert list(temporary.iterdir()) == []


def test_wrapper_rejects_missing_or_symlink_archive(tmp_path, accepted_build):
    internal, archive, _ = accepted_build()
    destination = public_destination(tmp_path)
    DIST.export_distribution(internal, destination)
    downloaded = destination / archive.name
    downloaded.unlink()
    result, marker, temporary = run_wrapper(destination, tmp_path)
    assert result.returncode != 0
    assert not marker.exists()
    downloaded.symlink_to(archive)
    result, marker, temporary = run_wrapper(destination, tmp_path)
    assert result.returncode != 0
    assert not marker.exists()
    assert list(temporary.iterdir()) == []


def test_repeat_export_recovers_previous_outside_public_tree(tmp_path, accepted_build):
    internal, _, _ = accepted_build()
    destination = public_destination(tmp_path)
    first = DIST.export_distribution(internal, destination)
    second = DIST.export_distribution(internal, destination)
    previous = Path(second["previous_distribution"])
    assert previous.parent == internal / "build-reports/distribution-history"
    assert DIST._inventory(previous) == first["files"]
    assert DIST._inventory(destination) == second["files"]
    assert set(path.name for path in destination.parent.iterdir()) == {destination.name}


def test_stable_ownership_survives_replaced_private_build_reports(tmp_path, accepted_build):
    internal, _, _ = accepted_build()
    destination = public_destination(tmp_path)
    first = DIST.export_distribution(internal, destination)
    old_reports = internal / "build-reports"
    old_reports.rename(internal / "historical-reports")
    # New accepted reports are copied into the recreated disposable build.
    import shutil
    shutil.copytree(internal / "historical-reports", old_reports)
    assert Path(first["receipt"]).exists()
    second = DIST.export_distribution(internal, destination)
    assert Path(second["previous_distribution"]).exists()


def test_receipts_inside_disposable_build_are_rejected(tmp_path, accepted_build):
    internal, _, _ = accepted_build()
    with pytest.raises(ValueError, match="receipts must survive"):
        DIST.export_distribution(internal, public_destination(tmp_path), receipt_dir=internal / "receipts")


def test_finder_metadata_does_not_block_repeat_export(tmp_path, accepted_build):
    internal, archive, _ = accepted_build()
    destination = public_destination(tmp_path)
    DIST.export_distribution(internal, destination)
    finder_metadata = b"Synthetic Finder view preferences."
    (destination / ".DS_Store").write_bytes(finder_metadata)
    receipt = DIST.export_distribution(internal, destination)
    assert set(path.name for path in destination.iterdir()) == {archive.name, "Install.command", "INSTALL.md"}
    assert (Path(receipt["previous_distribution"]) / ".DS_Store").read_bytes() == finder_metadata


def test_symlink_finder_metadata_is_preserved_and_rejected(tmp_path, accepted_build):
    internal, _, _ = accepted_build()
    destination = public_destination(tmp_path)
    DIST.export_distribution(internal, destination)
    (destination / ".DS_Store").symlink_to(internal / "manifest.json")
    with pytest.raises(ValueError, match="preserved"):
        DIST.export_distribution(internal, destination)
    assert (destination / ".DS_Store").is_symlink()


@pytest.mark.parametrize("changed", ["unknown-file", "modified-installer", "directory", "symlink"])
def test_changed_owned_distribution_is_preserved(tmp_path, accepted_build, changed):
    internal, _, _ = accepted_build()
    destination = public_destination(tmp_path)
    DIST.export_distribution(internal, destination)
    if changed == "unknown-file":
        (destination / "research.txt").write_text("Synthetic user research fixture.\n")
    elif changed == "modified-installer":
        with (destination / "Install.command").open("a") as stream:
            stream.write("# Synthetic local user modification.\n")
    elif changed == "directory":
        (destination / "user-data").mkdir()
    else:
        (destination / "research-link").symlink_to(tmp_path)
    names = {path.name for path in destination.iterdir()}
    with pytest.raises(ValueError, match="preserved"):
        DIST.export_distribution(internal, destination)
    assert {path.name for path in destination.iterdir()} == names
    assert not (internal / "build-reports/distribution-history").exists()


def test_unowned_nonempty_destination_and_symbolic_ancestors_are_preserved(tmp_path, accepted_build):
    internal, _, _ = accepted_build()
    destination = public_destination(tmp_path)
    destination.mkdir(parents=True)
    sentinel = destination / "owner-file.txt"
    sentinel.write_text("Synthetic unrelated file.\n")
    with pytest.raises(ValueError, match="preserved"):
        DIST.export_distribution(internal, destination)
    assert sentinel.read_text() == "Synthetic unrelated file.\n"
    link = tmp_path / "output-link"
    link.symlink_to(destination.parent, target_is_directory=True)
    with pytest.raises(ValueError, match="Symbolic-link"):
        DIST.export_distribution(internal, link / "elsewhere")
    assert not (destination.parent / "elsewhere").exists()


def test_symlink_ancestor_before_parent_traversal_is_rejected_without_mutation(tmp_path, accepted_build):
    internal, _, _ = accepted_build()
    target = tmp_path / "actual-target/inner"
    target.mkdir(parents=True)
    alias = tmp_path / "alias"
    alias.symlink_to(target, target_is_directory=True)
    destination = alias / ".." / "public"
    with pytest.raises(ValueError, match="Symbolic-link"):
        DIST.export_distribution(internal, destination)
    assert not (tmp_path / "public").exists()
    assert not (target.parent / "public").exists()
    assert not (internal / "build-reports/distribution-history").exists()
    assert not DIST.build_work_root(DIST.REPO).exists()


@pytest.mark.parametrize("problem", ["pending", "missing-report", "changed-report", "wrong-binding", "wrong-runtime-build", "changed-archive"])
def test_unaccepted_or_changed_build_does_not_create_public_output(tmp_path, accepted_build, problem):
    internal, archive, manifest = accepted_build()
    if problem == "pending":
        manifest["release_status"] = "pending_full_acceptance"
    elif problem == "missing-report":
        del manifest["release_acceptance"]["installation_lifecycle"]
    elif problem == "changed-report":
        (internal / manifest["release_acceptance"]["app"]["report"]).write_text("{}\n")
    elif problem == "wrong-binding":
        record = manifest["release_acceptance"]["installed_cli_kit"]
        path = internal / record["report"]
        report = json.loads(path.read_text())
        report["artifact_binding"] = {"kit_release_id": "foreign-version"}
        write_json(path, report)
        record["sha256"] = DIST.digest(path)
    elif problem == "wrong-runtime-build":
        record = manifest["release_acceptance"]["app"]
        path = internal / record["report"]
        report = json.loads(path.read_text())
        report["doctor"]["build"]["built_at"] = "Synthetic different build time."
        write_json(path, report)
        record["sha256"] = DIST.digest(path)
    else:
        with archive.open("ab") as stream:
            stream.write(b"Synthetic archive modification.\n")
    write_json(internal / "manifest.json", manifest)
    destination = public_destination(tmp_path)
    with pytest.raises(ValueError):
        DIST.export_distribution(internal, destination)
    assert not destination.exists()


@pytest.mark.parametrize("platform", ["linux-x64", "linux-arm64"])
def test_linux_distribution_uses_shell_command_and_same_archive(tmp_path, accepted_build, platform):
    internal, archive, _ = accepted_build(platform)
    destination = tmp_path / "release-artifacts/v0.1.0" / platform
    receipt = DIST.export_distribution(internal, destination)
    assert set(path.name for path in destination.iterdir()) == {archive.name, "install.sh", "INSTALL.md"}
    assert receipt["platform"] == platform


def test_install_instructions_record_actual_macos_floor_test_and_signing(tmp_path, accepted_build):
    internal, _, manifest = accepted_build()
    manifest.update(minimum_macos_from_binary_headers="15.0", minimum_macos_tested="27.0.1", signing="ad-hoc", notarized=False)
    write_json(internal / "manifest.json", manifest)
    destination = public_destination(tmp_path)
    DIST.export_distribution(internal, destination)
    instructions = (destination / "INSTALL.md").read_text()
    assert "Binary headers require macOS 15.0 or newer" in instructions
    assert "locally tested on macOS 27.0.1" in instructions
    assert "does not mean installation was tested on that version or every newer macOS version" in instructions
    assert "ad-hoc signing" in instructions
    assert "has not been Apple notarized" in instructions


def test_future_publisher_signing_and_notarization_are_not_misrepresented(tmp_path, accepted_build):
    internal, _, manifest = accepted_build()
    manifest.update(build_macos_version="27.1", signing="Developer ID identity", notarized=True)
    write_json(internal / "manifest.json", manifest)
    destination = public_destination(tmp_path)
    DIST.export_distribution(internal, destination)
    instructions = (destination / "INSTALL.md").read_text()
    assert "Developer ID identity" in instructions
    assert "records Apple notarization" in instructions
    assert "without an Apple Developer ID" not in instructions
    assert "has not been Apple notarized" not in instructions
    assert "locally tested on macOS 27.1" in instructions


def test_raw_compiler_identity_is_distinct_from_signed_native_and_bound_to_archive(tmp_path, accepted_build):
    raw_sha = hashlib.sha256(b"Synthetic raw compiler input before signing.").hexdigest()
    internal, _, manifest = accepted_build(compiled_native_input_sha256=raw_sha)
    assert raw_sha != manifest["artifact_binding"]["native_sha256"]
    destination = public_destination(tmp_path)
    DIST.export_distribution(internal, destination)
    manifest["compiled_native_input_sha256"] = manifest["artifact_binding"]["native_sha256"]
    write_json(internal / "manifest.json", manifest)
    with pytest.raises(ValueError, match="input identity differs"):
        DIST.export_distribution(internal, destination)
    assert len(list(destination.iterdir())) == 3


def test_legacy_archive_compiler_identity_uses_native_fallback(tmp_path, accepted_build):
    internal, _, manifest = accepted_build()
    manifest["compiled_native_input_sha256"] = manifest["artifact_binding"]["native_sha256"]
    write_json(internal / "manifest.json", manifest)
    DIST.export_distribution(internal, public_destination(tmp_path))


def test_malformed_compiler_identity_is_rejected_before_export(tmp_path, accepted_build):
    internal, _, manifest = accepted_build()
    manifest["compiled_native_input_sha256"] = "not-a-checksum"
    write_json(internal / "manifest.json", manifest)
    with pytest.raises(ValueError, match="invalid SHA-256"):
        DIST.export_distribution(internal, public_destination(tmp_path))


def test_overlapping_build_distribution_or_public_history_is_rejected(tmp_path, accepted_build):
    internal, _, _ = accepted_build()
    with pytest.raises(ValueError, match="separate"):
        DIST.export_distribution(internal, internal / "public")
    destination = public_destination(tmp_path)
    with pytest.raises(ValueError, match="outside release-artifacts"):
        DIST.export_distribution(internal, destination, history_dir=tmp_path / "release-artifacts/history")


@pytest.mark.parametrize("unsafe", ["traversal", "escaping-link", "symlink-parent", "special-file"])
def test_accepted_tar_with_unsafe_members_is_rejected_before_export(tmp_path, accepted_build, unsafe):
    internal, archive, manifest = accepted_build()
    kit_name = archive.name.removesuffix(".tar.gz")
    # Repackage only tiny synthetic fixture members, then bind its checksum to
    # show that safe extraction is checked independently of the outer checksum.
    with tarfile.open(archive) as source:
        entries = [(entry, source.extractfile(entry).read() if entry.isfile() else None) for entry in source]
    with tarfile.open(archive, "w:gz") as target:
        for entry, content in entries:
            target.addfile(entry, io.BytesIO(content) if content is not None else None)
        entry = tarfile.TarInfo(kit_name + "/unsafe")
        if unsafe == "traversal":
            entry.name = kit_name + "/../../outside"
        elif unsafe == "escaping-link":
            entry.type, entry.linkname = tarfile.SYMTYPE, "../../outside"
        elif unsafe == "symlink-parent":
            entry.type, entry.linkname = tarfile.SYMTYPE, "runtime"
            target.addfile(entry)
            entry = tarfile.TarInfo(kit_name + "/unsafe/nested-file")
        else:
            entry.type = tarfile.FIFOTYPE
        target.addfile(entry)
    manifest["files"][0].update(sha256=DIST.digest(archive), bytes=archive.stat().st_size)
    write_json(internal / "manifest.json", manifest)
    destination = public_destination(tmp_path)
    with pytest.raises(ValueError, match="archive"):
        DIST.export_distribution(internal, destination)
    assert not destination.exists()

"""Small, synthetic macOS setup build/export safety fixtures.

No native application, DMG tool, GUI, real patient input, model download or
installation is run. Real compiled/installed and GUI gates remain separate.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tarfile
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts/release"
sys.path.insert(0, str(SCRIPTS))
try:
    SPEC = importlib.util.spec_from_file_location("tested_macos_setup_builder", SCRIPTS / "build_macos_setup.py")
    assert SPEC and SPEC.loader
    BUILDER = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(BUILDER)
finally:
    sys.path.pop(0)


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


@pytest.fixture(autouse=True)
def isolated_paths(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    monkeypatch.setattr(BUILDER, "REPO", root / "workspace")
    monkeypatch.setattr(BUILDER, "build_work_root", lambda _: root / "receipt-storage")
    monkeypatch.setattr(BUILDER, "APPLICATION_ROOT", root / "applications/LIQUID-Agent")
    return root


@pytest.fixture
def accepted_original(isolated_paths):
    root = isolated_paths
    records, public = root / "accepted-records", root / "old-public"
    kit_name = "LiquidAgent-v0.1.0-macos-arm64-kit"
    kit = root / "kit-input" / kit_name
    build = {"version": "0.1.0", "platform": "macos-arm64", "built_at": "2026-10-05T20:39:59Z",
             "compilation_inputs_sha256": "a" * 64, "source_tree_sha256": "b" * 64}
    inner = {"version": "0.1.0", "platform": "macos-arm64", "release_id": "0.1.0-123456abcdef"}
    write_json(kit / "manifest.json", inner)
    write_json(kit / "runtime/build-info.json", build)
    (kit / "runtime/native").mkdir()
    (kit / "runtime/native/liquid-agent").write_bytes(b"synthetic accepted native; not executable\n")
    (kit / "bin").mkdir()
    (kit / "bin/liquid-agent").write_bytes(b"synthetic accepted launcher; not executable\n")
    (kit / "install.sh").write_bytes(b"#!/bin/sh\nexit 99\n")
    binding = {"kit_release_id": inner["release_id"], "kit_manifest_sha256": BUILDER.digest(kit / "manifest.json"),
               "runtime_build_info_sha256": BUILDER.digest(kit / "runtime/build-info.json"),
               "native_sha256": BUILDER.digest(kit / "runtime/native/liquid-agent"),
               "launcher_sha256": BUILDER.digest(kit / "bin/liquid-agent")}
    reports = {}
    for name in ("app", "installed_cli_kit", "installation_lifecycle"):
        report = {"status": "passed", "model_generation_requests_sent": 0, "real_api_credentials_used": False,
                  "agent_owned_services_stopped": True, "temporary_data_removed": True,
                  "doctor": {"status": "ok", "packaged": True, "build": build}}
        if name != "app":
            report["artifact_binding"] = copy.deepcopy(binding)
        if name == "installation_lifecycle":
            report["cleanup"] = {"status": "completed", "temporary_original_path_removed": True}
        path = records / "build-reports" / f"{name}.json"
        write_json(path, report)
        reports[name] = {"status": "passed", "report": path.relative_to(records).as_posix(), "sha256": BUILDER.digest(path)}
    public.mkdir()
    archive = public / f"{kit_name}.tar.gz"
    with tarfile.open(archive, "w:gz") as stream:
        stream.add(kit, arcname=kit_name)
    (public / "Install.command").write_bytes(b"synthetic outer installer\n")
    (public / "INSTALL.md").write_text("Synthetic instructions.\n")
    manifest = {"version": "0.1.0", "platform": "macos-arm64", "release_status": "accepted",
                "cli_kit_release_id": inner["release_id"], "artifact_binding": binding, "release_acceptance": reports,
                "minimum_macos_from_binary_headers": "15.0", "minimum_macos_tested": "27.0.1"}
    write_json(records / "manifest.json", manifest)
    receipt_path = root / "old-distribution-receipt.json"
    receipt = {"product": "liquid-agent-distribution-v1", "destination": str(public), "platform": "macos-arm64",
               "accepted_manifest_sha256": BUILDER.digest(records / "manifest.json"),
               "files": BUILDER.public_inventory(public)}
    write_json(receipt_path, receipt)
    return SimpleNamespace(public=public, records=records, receipt=receipt_path, manifest=manifest,
                           binding=binding, build=build, archive=archive)


def bind_modified_original(original) -> None:
    write_json(original.records / "manifest.json", original.manifest)
    receipt = BUILDER.read_json(original.receipt)
    receipt["accepted_manifest_sha256"] = BUILDER.digest(original.records / "manifest.json")
    write_json(original.receipt, receipt)


def rewrite_original_report(original, name: str, mutate) -> None:
    row = original.manifest["release_acceptance"][name]
    path = original.records / row["report"]
    report = BUILDER.read_json(path)
    mutate(report)
    write_json(path, report)
    row["sha256"] = BUILDER.digest(path)
    bind_modified_original(original)


def test_inventory_records_actual_bytes_permissions_and_internal_links(isolated_paths):
    payload = isolated_paths / "payload"
    (payload / "bundle").mkdir(parents=True)
    file = payload / "bundle/runtime"
    file.write_bytes(b"synthetic payload")
    file.chmod(0o755)
    (payload / "bundle/alias").symlink_to("runtime")
    rows = {row["path"]: row for row in BUILDER.inventory(payload)}
    assert rows["bundle/runtime"] == {"path": "bundle/runtime", "type": "file", "mode": 0o755,
                                      "size": len(b"synthetic payload"), "sha256": hashlib.sha256(b"synthetic payload").hexdigest()}
    assert rows["bundle/alias"]["type"] == "symlink"
    assert rows["bundle/alias"]["target"] == "runtime"
    assert rows["bundle"]["type"] == "directory"


def test_installer_models_match_their_web_entries_and_total_parameter_order(monkeypatch):
    monkeypatch.setattr(BUILDER, "REPO", ROOT)
    from liquidbiopsy_agent.local_model_downloads import _catalog_specs
    rows = BUILDER.models()
    assert [row["tag"] for row in rows] == [
        "qwen3.5:4b", "gemma4:e2b-it-q4_K_M", "gemma4:e4b-it-q4_K_M",
        "qwen3.5:9b", "gemma4:12b-it-q4_K_M", "gemma4:26b-a4b-it-q4_K_M",
        "qwen3.8:27b", "muse-glimmer:30b-q4_K_M", "gemma4:31b-it-q4_K_M",
        "nemotron3:33b-q4_K_M", "qwen3.6:35b-a3b-q4_K_M",
    ]
    assert [row["parameters_b"] for row in rows] == [4, 5.1, 8, 9, 11.95, 25.2, 27, 30, 30.7, 31, 35]
    tags = {row["tag"] for row in rows}
    web = [spec for spec in _catalog_specs() if spec["model"] in tags]
    assert [(row["id"], row["tag"], row["parameters_b"]) for row in rows] == [
        (spec["id"], spec["model"], spec["parameters_b"]) for spec in web]
    # Download sizes differ from total model sizes: Muse must follow Qwen27.
    assert rows[6]["weights_gib"] > rows[7]["weights_gib"]


def test_models_include_all_eleven_unique_reviewed_download_identities(monkeypatch):
    monkeypatch.setattr(BUILDER, "REPO", ROOT)
    rows = BUILDER.models()
    assert len(rows) == len({row["id"] for row in rows}) == len({row["tag"] for row in rows}) == 11
    for row in rows:
        assert set(row) == {"id", "tag", "name", "parameters_b", "weights_gib", "working_gib"}
        assert row["id"].startswith("local-") and row["name"]
        assert row["parameters_b"] > 0 and row["working_gib"] >= row["weights_gib"] > 0


@pytest.mark.parametrize("target", ("/etc/passwd", "../outside", "missing"))
def test_inventory_rejects_escaping_absolute_or_dangling_links(isolated_paths, target):
    payload = isolated_paths / "payload"
    payload.mkdir()
    (isolated_paths / "outside").write_bytes(b"do not follow")
    (payload / "alias").symlink_to(target)
    with pytest.raises(ValueError, match="Escaping or dangling"):
        BUILDER.inventory(payload)


def test_inventory_rejects_hardlinks(isolated_paths):
    payload = isolated_paths / "payload"
    payload.mkdir()
    (payload / "a").write_bytes(b"same inode")
    os.link(payload / "a", payload / "b")
    with pytest.raises(ValueError, match="hardlinks"):
        BUILDER.inventory(payload)


def test_inventory_rejects_special_files(isolated_paths):
    payload = isolated_paths / "payload"
    payload.mkdir()
    os.mkfifo(payload / "fifo")
    with pytest.raises(ValueError, match="Special"):
        BUILDER.inventory(payload)


def test_accepted_original_binds_exact_archive_native_and_receipt(accepted_original):
    original = accepted_original
    result = BUILDER.accepted_input(original.public, original.records, original.receipt)
    assert result["archive_sha256"] == BUILDER.digest(original.archive)
    assert result["native_sha256"] == original.binding["native_sha256"]
    assert result["manifest_sha256"] == BUILDER.digest(original.records / "manifest.json")
    assert result["receipt_sha256"] == BUILDER.digest(original.receipt)


@pytest.mark.parametrize("name", ("app", "installed_cli_kit", "installation_lifecycle"))
def test_accepted_original_requires_every_acceptance_report(accepted_original, name):
    original = accepted_original
    original.manifest["release_acceptance"].pop(name)
    bind_modified_original(original)
    with pytest.raises(ValueError):
        BUILDER.accepted_input(original.public, original.records, original.receipt)


@pytest.mark.parametrize("mutation", ("generation", "real-credentials", "cleanup", "wrong-doctor", "wrong-build", "wrong-artifact"))
def test_accepted_original_rejects_failed_privacy_build_or_byte_binding(accepted_original, mutation):
    original = accepted_original
    def modify(report):
        if mutation == "generation": report["model_generation_requests_sent"] = 1
        elif mutation == "real-credentials": report["real_api_credentials_used"] = True
        elif mutation == "cleanup": report["temporary_data_removed"] = False
        elif mutation == "wrong-doctor": report["doctor"]["packaged"] = False
        elif mutation == "wrong-build": report["doctor"]["build"]["source_tree_sha256"] = "c" * 64
        else: report["artifact_binding"]["native_sha256"] = "c" * 64
    rewrite_original_report(original, "installed_cli_kit", modify)
    with pytest.raises(ValueError):
        BUILDER.accepted_input(original.public, original.records, original.receipt)


def test_accepted_original_rejects_path_escaping_report_even_if_hash_matches(accepted_original, isolated_paths):
    original = accepted_original
    outside = isolated_paths / "unrelated-passed.json"
    write_json(outside, {"status": "passed"})
    original.manifest["release_acceptance"]["app"] = {"status": "passed", "report": "../unrelated-passed.json", "sha256": BUILDER.digest(outside)}
    bind_modified_original(original)
    with pytest.raises(ValueError):
        BUILDER.accepted_input(original.public, original.records, original.receipt)


def test_accepted_original_rejects_changed_public_bytes(accepted_original):
    original = accepted_original
    with original.archive.open("ab") as stream:
        stream.write(b"not the accepted original")
    with pytest.raises(ValueError, match="checksum/size"):
        BUILDER.accepted_input(original.public, original.records, original.receipt)


def test_accepted_original_rejects_empty_acceptance_chain(accepted_original):
    original = accepted_original
    original.manifest["release_acceptance"] = {}
    bind_modified_original(original)
    with pytest.raises(ValueError):
        BUILDER.accepted_input(original.public, original.records, original.receipt)


@pytest.fixture
def candidate(isolated_paths):
    work = isolated_paths / "candidate"
    work.mkdir()
    owner = {"product": BUILDER.PRODUCT, "root": str(work), "device": work.stat().st_dev,
             "inode": work.stat().st_ino, "run_id": "a" * 32}
    write_json(work / ".setup-build-owner.json", owner)
    installer = work / "dmg-source/LIQUID-Agent Installer 0.1.0.app"
    resources = installer / "Contents/Resources"
    resources.mkdir(parents=True)
    (resources / "runtime.tar.gz").write_bytes(b"synthetic payload; not installable")
    write_json(resources / "payload-manifest.json", {"schema": 1, "synthetic": True})
    (resources / "launcher").write_bytes(b"synthetic final signed launcher")
    native_sha = hashlib.sha256(b"synthetic immutable native").hexdigest()
    config = {"product": "LIQUID-Agent", "platform": "macos-arm64", "version": "0.1.0",
              "archive_sha256": BUILDER.digest(resources / "runtime.tar.gz"),
              "manifest_sha256": BUILDER.digest(resources / "payload-manifest.json"),
              "launcher_sha256": BUILDER.digest(resources / "launcher"), "native_sha256": native_sha,
              "installation_root": "/Applications/LIQUID-Agent", "uninstall_ui": False, "minimum_macos": "15.0",
              "models": BUILDER.models()}
    write_json(resources / "installer-config.json", config)
    dmg = work / "LIQUID-Agent-0.1.0-macos-arm64.dmg"
    dmg.write_bytes(b"synthetic DMG fixture; not a real disk image")
    build = {"version": "0.1.0", "platform": "macos-arm64", "built_at": "2026-10-05T20:39:59Z",
             "compilation_inputs_sha256": "b" * 64, "source_tree_sha256": "c" * 64}
    record = {"schema_version": 1, "product": BUILDER.PRODUCT, "status": "candidate", "version": "0.1.0",
              "platform": "macos-arm64", "build_dir": str(work), "installer_app": str(installer), "dmg": str(dmg),
              "dmg_sha256": BUILDER.digest(dmg), "dmg_bytes": dmg.stat().st_size,
              "payload_sha256": config["archive_sha256"], "manifest_sha256": config["manifest_sha256"],
              "config_sha256": BUILDER.digest(resources / "installer-config.json"), "native_sha256": native_sha,
              "launcher_sha256": config["launcher_sha256"], "native_original_build_info": build,
              "installer_inventory": BUILDER.inventory(installer), "minimum_macos": "15.0", "tested_macos": "27.0.1",
              "fixed_destination": "/Applications/LIQUID-Agent", "uninstall_ui": False, "signing": "ad-hoc", "notarized": False}
    record["cleanup_targets"] = [BUILDER.cleanup_target(work / "dmg-source"), BUILDER.cleanup_target(dmg)]
    write_json(work / "setup-build.json", record)
    cleanup = {"status": "passed", "installed_test_container_removed": True, "shell_profiles_restored": True,
               "actual_dmg_detached": True, "agent_owned_services_stopped": True, "temporary_data_removed": True}
    state = {"build_owner_run": owner["run_id"], "run_id": "d" * 32, "root_was_absent": True, "cleanup": cleanup}
    write_json(work / "setup-acceptance-controller.json", state)
    reports = {}
    binding = BUILDER.setup_artifact_binding(record)
    interactive_report = work / "build-reports/interactive-cli-acceptance.json"
    write_json(interactive_report, {"status": "passed", "artifact_binding": copy.deepcopy(binding), "actual_pty": True,
        "cli_help_command_processed": True, "cli_exit_command_processed": True,
        "model_generation_requests_sent": 0, "real_api_credentials_used": False,
        "agent_owned_services_stopped": True, "temporary_data_removed": True})
    for name in ("native", "installed", "lifecycle", "gui"):
        report = {"status": "passed", "artifact_binding": copy.deepcopy(binding), "model_generation_requests_sent": 0,
                  "real_api_credentials_used": False, "agent_owned_services_stopped": True, "temporary_data_removed": True,
                  "doctor": {"status": "ok", "packaged": True, "build": build}, "native_original_build_info": build,
                  "actual_dmg_mounted": True, "mounted_installer_inventory_verified": True,
                  "dmg_sha256": record["dmg_sha256"], "manifest_sha256": record["manifest_sha256"]}
        if name in {"gui", "lifecycle"}:
            required = BUILDER.GUI_CHECKS if name == "gui" else BUILDER.LIFECYCLE_CHECKS
            report.update(checks={key: True for key in required}, controller_cleanup=cleanup,
                          controller_cleanup_sha256=BUILDER.digest(work / "setup-acceptance-controller.json"))
        if name == "gui":
            report["interactive_cli_report_sha256"] = BUILDER.digest(interactive_report)
        if name == "lifecycle":
            report.update(model_download_dry_runs_preserved_private_metadata=True,
                reviewed_model_download_plans=[{"id": row["id"], "tag": row["tag"],
                    "models_dir": str(BUILDER.APPLICATION_ROOT / "Data/models"), "eligible": True,
                    "already_registered": False, "platform_system": "Darwin", "runtime_supported": True,
                    "platform_supported": True, "required_free_gib": round(6 + float(row["weights_gib"]) * 1.2, 3),
                    "disk_free_gib": 100, "memory_admission_performed": False, "inference_started": False}
                    for row in config["models"]])
        reports[name] = work / "build-reports" / f"{name}-acceptance.json"
        write_json(reports[name], report)
    args = SimpleNamespace(export_build=work, output_dir=isolated_paths / "public/macos-arm64-setup",
                           **{name + "_report": path for name, path in reports.items()})
    return SimpleNamespace(work=work, record=record, reports=reports, args=args, dmg=dmg, installer=installer)


def change_report(candidate, name, mutate):
    path = candidate.reports[name]
    report = BUILDER.read_json(path)
    mutate(report)
    write_json(path, report)


def test_export_exact_two_files_with_stable_byte_bound_receipt(candidate):
    result = BUILDER.export_candidate(candidate.args)
    assert {path.name for path in candidate.args.output_dir.iterdir()} == {candidate.dmg.name, "INSTALL.md"}
    assert (candidate.args.output_dir / candidate.dmg.name).read_bytes() == candidate.dmg.read_bytes()
    receipt = BUILDER.read_json(Path(result["receipt"]))
    assert receipt["files"] == BUILDER.public_inventory(candidate.args.output_dir)
    assert receipt["artifact_binding"] == BUILDER.setup_artifact_binding(candidate.record)
    assert set(receipt["acceptance"]) == {"native", "installed", "lifecycle", "gui"}
    assert all(row["bytes"] > 0 and len(row["sha256"]) == 64 for row in receipt["acceptance"].values())
    assert not Path(result["receipt"]).is_relative_to(candidate.work)
    instructions = (candidate.args.output_dir / "INSTALL.md").read_text()
    assert "no directory" in instructions and "no Uninstall button" in instructions
    assert "/Applications/LIQUID-Agent" in instructions


@pytest.mark.parametrize("kind", ("missing", "empty", "ten", "duplicate-id", "wrong-tag", "wrong-root", "memory", "inference", "readonly", "ram-ineligible", "platform", "inconsistent-platform", "nan-disk", "boolean-disk", "infinite-required", "wrong-required", "integer-eligible"))
def test_export_requires_complete_reviewed_download_evidence_not_only_passed_flag(candidate, kind):
    def mutate(report):
        rows = report["reviewed_model_download_plans"]
        if kind == "missing": report.pop("reviewed_model_download_plans")
        elif kind == "empty": report["reviewed_model_download_plans"] = []
        elif kind == "ten": rows.pop()
        elif kind == "duplicate-id": rows[1]["id"] = rows[0]["id"]
        elif kind == "wrong-tag": rows[0]["tag"] = "unreviewed:tag"
        elif kind == "wrong-root": rows[0]["models_dir"] = "/private/foreign/models"
        elif kind == "memory": rows[0]["memory_admission_performed"] = True
        elif kind == "inference": rows[0]["inference_started"] = True
        elif kind == "readonly": report["model_download_dry_runs_preserved_private_metadata"] = False
        elif kind == "ram-ineligible": rows[0]["eligible"] = False
        elif kind == "platform": rows[0]["platform_supported"] = False
        elif kind == "inconsistent-platform": rows[0].update(runtime_supported=False, platform_supported=False, eligible=False)
        elif kind == "nan-disk": rows[0]["disk_free_gib"] = float("nan")
        elif kind == "boolean-disk": rows[0]["disk_free_gib"] = True
        elif kind == "infinite-required": rows[0]["required_free_gib"] = float("inf")
        elif kind == "wrong-required": rows[0]["required_free_gib"] = 1
        else: rows[0]["eligible"] = 1
    change_report(candidate, "lifecycle", mutate)
    with pytest.raises(ValueError, match="[Ll]ifecycle model-download"):
        BUILDER.export_candidate(candidate.args)
    assert not candidate.args.output_dir.exists()


@pytest.mark.parametrize("name", ("native", "installed", "lifecycle", "gui"))
@pytest.mark.parametrize("field", ("dmg_sha256", "payload_sha256", "manifest_sha256", "config_sha256", "native_sha256",
                                    "installer_inventory_sha256", "launcher_sha256"))
def test_export_rejects_each_report_bound_to_wrong_bytes(candidate, name, field):
    change_report(candidate, name, lambda report: report["artifact_binding"].update({field: "e" * 64}))
    with pytest.raises(ValueError, match="exact signed candidate"):
        BUILDER.export_candidate(candidate.args)
    assert not candidate.args.output_dir.exists()


@pytest.mark.parametrize("name", ("native", "installed", "lifecycle", "gui"))
@pytest.mark.parametrize("field,value", (("model_generation_requests_sent", 1), ("real_api_credentials_used", True),
                                        ("temporary_data_removed", False), ("agent_owned_services_stopped", False)))
def test_export_requires_privacy_and_finished_cleanup_for_every_report(candidate, name, field, value):
    change_report(candidate, name, lambda report: report.update({field: value}))
    with pytest.raises(ValueError):
        BUILDER.export_candidate(candidate.args)


@pytest.mark.parametrize("name", ("native", "installed"))
def test_export_rejects_doctor_from_different_immutable_backend(candidate, name):
    change_report(candidate, name, lambda report: report["doctor"]["build"].update(source_tree_sha256="f" * 64))
    with pytest.raises(ValueError, match="different compiled build"):
        BUILDER.export_candidate(candidate.args)


@pytest.mark.parametrize("name", ("gui", "lifecycle"))
@pytest.mark.parametrize("field", ("actual_dmg_mounted", "mounted_installer_inventory_verified"))
def test_export_does_not_replace_actual_dmg_acceptance_with_headless_report(candidate, name, field):
    change_report(candidate, name, lambda report: report.update({field: False}))
    with pytest.raises(ValueError, match="actual mounted DMG"):
        BUILDER.export_candidate(candidate.args)


@pytest.mark.parametrize("name,check", [("gui", name) for name in BUILDER.GUI_CHECKS] + [("lifecycle", name) for name in BUILDER.LIFECYCLE_CHECKS])
def test_export_requires_each_real_gui_and_lifecycle_check(candidate, name, check):
    change_report(candidate, name, lambda report: report["checks"].pop(check))
    with pytest.raises(ValueError, match="required real checks"):
        BUILDER.export_candidate(candidate.args)


@pytest.mark.parametrize("mutation", ("wrong-owner-run", "wrong-cleanup-hash", "wrong-cleanup", "unsafe-run-id", "not-detached"))
def test_export_requires_bound_actual_gui_controller_cleanup(candidate, mutation):
    state_path = candidate.work / "setup-acceptance-controller.json"
    state = BUILDER.read_json(state_path)
    if mutation == "wrong-owner-run": state["build_owner_run"] = "b" * 32
    elif mutation == "unsafe-run-id": state["run_id"] = "../unowned"
    elif mutation == "not-detached": state["cleanup"]["actual_dmg_detached"] = False
    else:
        change_report(candidate, "gui", lambda report: report.update(
            {"controller_cleanup_sha256": "b" * 64} if mutation == "wrong-cleanup-hash" else {"controller_cleanup": {"status": "passed"}}))
    write_json(state_path, state)
    with pytest.raises(ValueError, match="controller cleanup"):
        BUILDER.export_candidate(candidate.args)


def test_repeat_export_only_replaces_owned_unchanged_two_file_delivery(candidate):
    first = BUILDER.export_candidate(candidate.args)
    first_bytes = Path(first["receipt"]).read_bytes()
    second = BUILDER.export_candidate(candidate.args)
    previous = Path(second["previous_distribution"])
    assert BUILDER.public_inventory(previous) == first["files"]
    assert BUILDER.public_inventory(candidate.args.output_dir) == second["files"]
    assert Path(second["receipt"]).read_bytes() != first_bytes
    assert BUILDER.read_json(Path(second["receipt"]))["previous_distribution"] == str(previous)


def test_export_preserves_modified_previous_delivery(candidate):
    first = BUILDER.export_candidate(candidate.args)
    package = candidate.args.output_dir / candidate.dmg.name
    package.write_bytes(b"user-modified delivery")
    old_receipt = Path(first["receipt"]).read_bytes()
    with pytest.raises(ValueError, match="modified prior delivery"):
        BUILDER.export_candidate(candidate.args)
    assert package.read_bytes() == b"user-modified delivery"
    assert Path(first["receipt"]).read_bytes() == old_receipt


def test_atomic_receipt_failure_restores_previous_delivery_and_exact_receipt(candidate, monkeypatch):
    first = BUILDER.export_candidate(candidate.args)
    previous_receipt = Path(first["receipt"]).read_bytes()
    previous_files = BUILDER.public_inventory(candidate.args.output_dir)
    replace = os.replace
    def fault(source, destination):
        if Path(source).name.startswith(".macos-setup-receipt-"):
            raise OSError("synthetic receipt promotion failure")
        return replace(source, destination)
    monkeypatch.setattr(BUILDER.os, "replace", fault)
    with pytest.raises(OSError, match="synthetic receipt"):
        BUILDER.export_candidate(candidate.args)
    assert BUILDER.public_inventory(candidate.args.output_dir) == previous_files
    assert Path(first["receipt"]).read_bytes() == previous_receipt
    receipt_directory = Path(first["receipt"]).parent
    assert not list(receipt_directory.glob(".macos-setup-stage-*"))
    assert not list(receipt_directory.glob(".*.lock"))


def test_post_replace_failure_also_restores_old_receipt_bytes(candidate, monkeypatch):
    first = BUILDER.export_candidate(candidate.args)
    previous_receipt = Path(first["receipt"]).read_bytes()
    previous_files = BUILDER.public_inventory(candidate.args.output_dir)
    replace = os.replace
    def fault(source, destination):
        result = replace(source, destination)
        if Path(source).name.startswith(".macos-setup-receipt-"):
            raise OSError("synthetic failure after atomic receipt replacement")
        return result
    monkeypatch.setattr(BUILDER.os, "replace", fault)
    with pytest.raises(OSError, match="after atomic receipt"):
        BUILDER.export_candidate(candidate.args)
    assert BUILDER.public_inventory(candidate.args.output_dir) == previous_files
    assert Path(first["receipt"]).read_bytes() == previous_receipt


def test_cleanup_removes_only_immutable_declared_inputs_and_keeps_evidence(candidate):
    receipt = BUILDER.export_candidate(candidate.args)
    args = SimpleNamespace(cleanup_build=candidate.work, delivery_receipt=Path(receipt["receipt"]))
    report_bytes = {path: path.read_bytes() for path in candidate.reports.values()}
    result = BUILDER.cleanup_build(args)
    assert result["status"] == "completed"
    assert not candidate.dmg.exists() and not candidate.installer.parent.exists()
    assert (candidate.work / "setup-build.json").exists()
    assert (candidate.work / ".setup-build-owner.json").exists()
    assert all(path.read_bytes() == contents for path, contents in report_bytes.items())
    assert BUILDER.public_inventory(candidate.args.output_dir) == receipt["files"]
    assert BUILDER.cleanup_build(args) == result


def test_cleanup_rejects_modified_disposable_tree_before_removing_anything(candidate):
    receipt = BUILDER.export_candidate(candidate.args)
    foreign = candidate.installer / "user-file.txt"
    foreign.write_text("preserve user edit")
    args = SimpleNamespace(cleanup_build=candidate.work, delivery_receipt=Path(receipt["receipt"]))
    with pytest.raises(ValueError, match="all targets preserved"):
        BUILDER.cleanup_build(args)
    assert candidate.dmg.exists()
    assert foreign.read_text() == "preserve user edit"


def test_cleanup_rejects_changed_public_delivery(candidate):
    receipt = BUILDER.export_candidate(candidate.args)
    (candidate.args.output_dir / "INSTALL.md").write_text("owner-edited")
    args = SimpleNamespace(cleanup_build=candidate.work, delivery_receipt=Path(receipt["receipt"]))
    with pytest.raises(ValueError, match="receipt changed"):
        BUILDER.cleanup_build(args)
    assert candidate.dmg.exists() and candidate.installer.exists()


@pytest.mark.parametrize("version", ("../0.1.0", "", "0.1.0/name", "0.1.0\nother", "/absolute"))
def test_export_rejects_unsafe_version_before_constructing_output_paths(candidate, version):
    candidate.record["version"] = version
    write_json(candidate.work / "setup-build.json", candidate.record)
    with pytest.raises(ValueError, match="Unsafe version"):
        BUILDER.export_candidate(candidate.args)
    assert not candidate.args.output_dir.exists()


def test_export_rejects_changed_candidate_root_entity(candidate):
    owner_path = candidate.work / ".setup-build-owner.json"
    owner = BUILDER.read_json(owner_path)
    owner["inode"] += 1
    write_json(owner_path, owner)
    with pytest.raises(ValueError, match="ownership"):
        BUILDER.export_candidate(candidate.args)


def test_export_rejects_linked_receipt_directory(candidate, isolated_paths):
    external = isolated_paths / "external-unrelated"
    external.mkdir()
    receipt_root = isolated_paths / "receipt-storage"
    receipt_root.mkdir()
    (receipt_root / "distribution-records").symlink_to(external, target_is_directory=True)
    with pytest.raises(ValueError, match="linked paths"):
        BUILDER.export_candidate(candidate.args)
    assert list(external.iterdir()) == []


def test_export_rejects_acceptance_changed_while_copying_candidate(candidate, monkeypatch):
    original_copy = BUILDER.shutil.copy2
    def change_during_copy(source, destination, *args, **kwargs):
        result = original_copy(source, destination, *args, **kwargs)
        if Path(source) == candidate.dmg:
            change_report(candidate, "installed", lambda report: report.update(status="failed"))
        return result
    monkeypatch.setattr(BUILDER.shutil, "copy2", change_during_copy)
    with pytest.raises(ValueError, match="evidence changed"):
        BUILDER.export_candidate(candidate.args)
    assert not candidate.args.output_dir.exists()


def test_export_rechecks_staged_dmg_bytes(candidate, monkeypatch):
    original_copy = BUILDER.shutil.copy2
    def change_during_copy(source, destination, *args, **kwargs):
        result = original_copy(source, destination, *args, **kwargs)
        if Path(source) == candidate.dmg:
            Path(destination).write_bytes(b"synthetic copy failure or external edit")
        return result
    monkeypatch.setattr(BUILDER.shutil, "copy2", change_during_copy)
    with pytest.raises(ValueError, match="DMG changed while preparing"):
        BUILDER.export_candidate(candidate.args)
    assert not candidate.args.output_dir.exists()


def test_inventory_rejects_case_collisions_and_link_cycles(isolated_paths):
    payload = isolated_paths / "payload"
    payload.mkdir()
    (payload / "cycle-a").symlink_to("cycle-b")
    (payload / "cycle-b").symlink_to("cycle-a")
    with pytest.raises(ValueError, match="Escaping or dangling"):
        BUILDER.inventory(payload)


def make_unaccepted(candidate):
    (candidate.work / "setup-acceptance-controller.json").unlink()
    for path in candidate.reports.values():
        path.unlink()
    return SimpleNamespace(abandon_build=candidate.work)


def test_abandonment_cleans_owned_candidate_without_claiming_acceptance(candidate):
    args = make_unaccepted(candidate)
    result = BUILDER.abandon_build(args)
    assert result["status"] == "completed"
    assert result["cleanup_mode"] == "abandoned-unaccepted"
    assert result["acceptance_status"] == "not accepted; never exported"
    assert not candidate.dmg.exists() and not candidate.installer.exists()
    assert BUILDER.read_json(candidate.work / "setup-build.json")["status"] == "candidate"
    assert not candidate.args.output_dir.exists()
    assert BUILDER.abandon_build(args) == result


def test_abandonment_refuses_a_controller_or_active_mount(candidate):
    with pytest.raises(ValueError, match="controller/mount"):
        BUILDER.abandon_build(SimpleNamespace(abandon_build=candidate.work))
    assert candidate.dmg.exists()


def test_abandonment_does_not_touch_a_real_existing_installation(candidate):
    args = make_unaccepted(candidate)
    BUILDER.APPLICATION_ROOT.mkdir(parents=True)
    sentinel = BUILDER.APPLICATION_ROOT / "data.txt"
    sentinel.write_text("real owner data")
    with pytest.raises(ValueError, match="installation"):
        BUILDER.abandon_build(args)
    assert sentinel.read_text() == "real owner data"
    assert candidate.dmg.exists()


def test_abandonment_refuses_exported_candidate_even_without_a_controller(candidate):
    BUILDER.export_candidate(candidate.args)
    args = make_unaccepted(candidate)
    with pytest.raises(ValueError, match="exported candidate"):
        BUILDER.abandon_build(args)
    assert candidate.dmg.exists()


def make_closed_unaccepted(candidate, *, missing=("gui", "lifecycle")):
    path = candidate.work / "setup-acceptance-controller.json"
    state = BUILDER.read_json(path)
    state.update(schema_version=1, installed_root_identity="10:20", mountpoint=str(candidate.work / "mounted-dmg"))
    state["cleanup_progress"] = {"schema_version": 1, "phase": "completed", "run_id": state["run_id"],
        "root": str(BUILDER.APPLICATION_ROOT), "root_identity": "10:20",
        "artifact_binding": BUILDER.setup_artifact_binding(candidate.record)}
    write_json(path, state)
    path.chmod(0o600)
    for name in missing:
        candidate.reports[name].unlink()
    return SimpleNamespace(abandon_build=candidate.work)


def test_closed_unaccepted_abandonment_removes_inputs_and_retains_truthful_partial_evidence(candidate):
    args = make_closed_unaccepted(candidate)
    kept = {path: path.read_bytes() for path in (candidate.work / "setup-acceptance-controller.json",
        candidate.reports["native"], candidate.reports["installed"], candidate.work / "setup-build.json")}
    result = BUILDER.abandon_build(args)
    assert result["status"] == "completed" and result["acceptance_status"] == "not accepted; never exported"
    assert result["closure_status"].endswith("never exported")
    assert set(result["retained_partial_acceptance"]) == {"native", "installed"}
    assert all(path.read_bytes() == value for path, value in kept.items())
    assert not candidate.dmg.exists() and not candidate.installer.exists() and not candidate.args.output_dir.exists()
    assert not candidate.reports["gui"].exists() and not candidate.reports["lifecycle"].exists()
    assert BUILDER.abandon_build(args) == result


@pytest.mark.parametrize("key", ["installed_test_container_removed", "shell_profiles_restored", "actual_dmg_detached",
                                 "agent_owned_services_stopped", "temporary_data_removed"])
def test_closed_abandonment_requires_every_actual_controller_cleanup_flag(candidate, key):
    args = make_closed_unaccepted(candidate)
    path = candidate.work / "setup-acceptance-controller.json"
    state = BUILDER.read_json(path); state["cleanup"][key] = False
    write_json(path, state); path.chmod(0o600)
    with pytest.raises(ValueError, match="bound cleanup"):
        BUILDER.abandon_build(args)
    assert candidate.dmg.exists() and candidate.installer.exists()


@pytest.mark.parametrize("field", ["dmg_sha256", "payload_sha256", "manifest_sha256", "config_sha256", "native_sha256",
                                  "launcher_sha256", "installer_inventory_sha256"])
def test_closed_abandonment_requires_all_seven_candidate_identities(candidate, field):
    args = make_closed_unaccepted(candidate)
    path = candidate.work / "setup-acceptance-controller.json"
    state = BUILDER.read_json(path); state["cleanup_progress"]["artifact_binding"][field] = "f" * 64
    write_json(path, state); path.chmod(0o600)
    with pytest.raises(ValueError, match="bound cleanup"):
        BUILDER.abandon_build(args)
    assert candidate.dmg.exists()


@pytest.mark.parametrize("mutation", ["owner-run", "test-run", "root-identity", "root-path", "phase", "mount-appeared", "mount-path"])
def test_closed_abandonment_preserves_invalid_or_reappeared_lifecycle(candidate, mutation, isolated_paths):
    args = make_closed_unaccepted(candidate)
    path = candidate.work / "setup-acceptance-controller.json"
    state = BUILDER.read_json(path)
    if mutation == "owner-run": state["build_owner_run"] = "b" * 32
    elif mutation == "test-run": state["cleanup_progress"]["run_id"] = "b" * 32
    elif mutation == "root-identity": state["cleanup_progress"]["root_identity"] = "10:30"
    elif mutation == "root-path": state["cleanup_progress"]["root"] = str(isolated_paths)
    elif mutation == "phase": state["cleanup_progress"]["phase"] = "detaching_dmg"
    elif mutation == "mount-appeared": (candidate.work / "mounted-dmg").mkdir()
    else: state["mountpoint"] = str(isolated_paths / "outside-mount")
    write_json(path, state); path.chmod(0o600)
    with pytest.raises(ValueError): BUILDER.abandon_build(args)
    assert candidate.dmg.exists() and candidate.installer.exists()


def test_closed_abandonment_keeps_failed_report_as_failed_and_never_exports(candidate):
    args = make_closed_unaccepted(candidate, missing=("gui",))
    change_report(candidate, "lifecycle", lambda report: report.update(status="failed", error="Synthetic blocked shell fixture"))
    before = candidate.reports["lifecycle"].read_bytes()
    result = BUILDER.abandon_build(args)
    assert result["retained_partial_acceptance"]["lifecycle"]["status"] == "failed"
    assert candidate.reports["lifecycle"].read_bytes() == before
    assert not candidate.args.output_dir.exists()


def test_closed_abandonment_refuses_full_pass_and_exported_candidates(candidate):
    args = make_closed_unaccepted(candidate, missing=())
    with pytest.raises(ValueError, match="full acceptance reports"):
        BUILDER.abandon_build(args)
    assert candidate.dmg.exists()


def test_closed_abandonment_rechecks_every_input_before_removing_any(candidate):
    args = make_closed_unaccepted(candidate)
    candidate.dmg.write_bytes(b"Unknown changed candidate")
    with pytest.raises(ValueError): BUILDER.abandon_build(args)
    assert candidate.installer.exists() and candidate.dmg.read_bytes() == b"Unknown changed candidate"


def make_never_installed_closed(candidate):
    args = make_closed_unaccepted(candidate)
    path = candidate.work / "setup-acceptance-controller.json"
    state = BUILDER.read_json(path)
    state["installed_root_identity"] = None
    state["cleanup_progress"].update(root_identity=None, never_installed=True)
    state["cleanup"].update(never_installed=True, installation_absent=True,
                            installed_test_container_removed=False, full_gui_acceptance_passed=False)
    write_json(path, state); path.chmod(0o600)
    return args


def test_abandonment_accepts_verified_cancelled_never_installed_controller_without_spoofing_root(candidate):
    args = make_never_installed_closed(candidate)
    result = BUILDER.abandon_build(args)
    assert result["never_installed"] is True and result["acceptance_status"] == "not accepted; never exported"
    state = BUILDER.read_json(candidate.work / "setup-acceptance-controller.json")
    assert state["installed_root_identity"] is None and state["cleanup"]["installed_test_container_removed"] is False
    assert not candidate.dmg.exists() and not candidate.args.output_dir.exists()


@pytest.mark.parametrize("mutation", ["nonce", "method", "fake-identity", "missing-absence", "claim-removal", "gui-pass"])
def test_never_installed_abandonment_refuses_spoofed_installation_or_unfinished_closure(candidate, mutation):
    args = make_never_installed_closed(candidate)
    path = candidate.work / "setup-acceptance-controller.json"
    state = BUILDER.read_json(path)
    if mutation == "nonce": state["installation_nonce"] = "01234567-89AB-CDEF-0123-456789ABCDEF"
    elif mutation == "method": state["initial_install_method"] = "CLI"
    elif mutation == "fake-identity": state["installed_root_identity"] = "10:20"
    elif mutation == "missing-absence": state["cleanup"].pop("installation_absent")
    elif mutation == "claim-removal": state["cleanup"]["installed_test_container_removed"] = True
    else:
        write_json(candidate.reports["gui"], {"status": "passed", "artifact_binding": BUILDER.setup_artifact_binding(candidate.record)})
    write_json(path, state); path.chmod(0o600)
    with pytest.raises(ValueError): BUILDER.abandon_build(args)
    assert candidate.dmg.exists() and candidate.installer.exists()


@pytest.mark.parametrize("field", ("acceptance", "build_owner_run"))
def test_accepted_cleanup_requires_complete_receipt_proof(candidate, field):
    receipt = BUILDER.export_candidate(candidate.args)
    path = Path(receipt["receipt"])
    value = BUILDER.read_json(path)
    value.pop(field)
    write_json(path, value)
    with pytest.raises(ValueError, match="all accepted evidence"):
        BUILDER.cleanup_build(SimpleNamespace(cleanup_build=candidate.work, delivery_receipt=path))
    assert candidate.dmg.exists()


def mutate_interactive_report(candidate, mutate, *, rebind_gui=True):
    path = candidate.work / "build-reports/interactive-cli-acceptance.json"
    report = BUILDER.read_json(path)
    mutate(report)
    write_json(path, report)
    if rebind_gui:
        change_report(candidate, "gui", lambda gui: gui.update(interactive_cli_report_sha256=BUILDER.digest(path)))


@pytest.mark.parametrize("field,value", (("status", "failed"), ("actual_pty", False), ("cli_help_command_processed", False),
    ("cli_exit_command_processed", False), ("agent_owned_services_stopped", False), ("temporary_data_removed", False),
    ("model_generation_requests_sent", 1), ("real_api_credentials_used", True)))
def test_export_requires_exact_real_interactive_cli_pass_and_privacy_cleanup(candidate, field, value):
    mutate_interactive_report(candidate, lambda report: report.update({field: value}))
    with pytest.raises(ValueError, match="real-PTY"):
        BUILDER.export_candidate(candidate.args)
    assert not candidate.args.output_dir.exists()


@pytest.mark.parametrize("field", ("dmg_sha256", "payload_sha256", "manifest_sha256", "config_sha256", "native_sha256",
    "installer_inventory_sha256", "launcher_sha256"))
def test_interactive_cli_report_must_bind_all_seven_same_candidate_bytes(candidate, field):
    mutate_interactive_report(candidate, lambda report: report["artifact_binding"].update({field: "e" * 64}))
    with pytest.raises(ValueError, match="real-PTY"):
        BUILDER.export_candidate(candidate.args)


def test_export_rejects_interactive_report_with_gui_hash_mismatch(candidate):
    mutate_interactive_report(candidate, lambda report: report.update(extra="Changed after GUI observation"), rebind_gui=False)
    with pytest.raises(ValueError, match="real-PTY"):
        BUILDER.export_candidate(candidate.args)


def test_export_rejects_missing_referenced_interactive_report(candidate):
    (candidate.work / "build-reports/interactive-cli-acceptance.json").unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        BUILDER.export_candidate(candidate.args)
    assert not candidate.args.output_dir.exists()


def test_export_rechecks_interactive_report_after_copy_before_public_promotion(candidate, monkeypatch):
    original_copy = BUILDER.shutil.copy2
    def change_during_copy(source, destination, *args, **kwargs):
        result = original_copy(source, destination, *args, **kwargs)
        if Path(source) == candidate.dmg:
            mutate_interactive_report(candidate, lambda report: report.update(extra="late edit"), rebind_gui=False)
        return result
    monkeypatch.setattr(BUILDER.shutil, "copy2", change_during_copy)
    with pytest.raises(ValueError, match="evidence changed"):
        BUILDER.export_candidate(candidate.args)
    assert not candidate.args.output_dir.exists()

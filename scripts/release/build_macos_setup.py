#!/usr/bin/env python3
"""Build a fixed-Applications AppKit installer around a verified Mac runtime.

Build produces a private candidate. Export is a separate, receipt-bound action
after native, installed-runtime, lifecycle and actual GUI/DMG acceptance. Nothing
here uploads, notarizes, changes the portal or installs the product automatically.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import platform
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import time
import unicodedata
import uuid

import build_macos as common
from build_distribution import _acceptance, _archive_info
from finalize_release import validate_build_binding
from release_paths import build_work_root

REPO = common.REPO
PRODUCT = "ai.lcrc.liquid-agent.macos-setup"
APPLICATION_ROOT = Path("/Applications/LIQUID-Agent")
LOGO = REPO / "assets/images/liquid-agent-drop-logo-v3.png"
WORDMARK = REPO / "assets/images/liquid-agent-wordmark.png"
BRAND_HASHES = {
    LOGO.name: "222509ad46862c6ca174719f525358e0498bc4a8ef9de688e67c859d9c302b02",
    WORDMARK.name: "43f85fa46f2b4a17a3d668e89801115fb14247d94c72517492285fb0f9ba9e19",
}
# Identities in the signed Setup model picker. The workbench catalogue can grow independently.
INSTALLER_MODEL_TAGS = (
    "qwen3.5:4b", "gemma4:e2b-it-q4_K_M", "gemma4:e4b-it-q4_K_M",
    "qwen3.5:9b", "gemma4:12b-it-q4_K_M", "gemma4:26b-a4b-it-q4_K_M",
    "qwen3.8:27b", "muse-glimmer:30b-q4_K_M", "gemma4:31b-it-q4_K_M",
    "nemotron3:33b-q4_K_M", "qwen3.6:35b-a3b-q4_K_M",
)
GUI_CHECKS = ("english_branded_window", "fixed_applications_destination", "eleven_models_default_unchecked",
              "model_size_order_matches_web",
              "model_scrollbar_drags_and_controls_visible",
              "no_directory_selector_or_uninstall", "actual_install_click", "success_visible",
              "folder_logo_visible", "application_logo_visible", "default_browser_opened",
              "two_actual_pages_close_exit", "interactive_cli_help_exit")
LIFECYCLE_CHECKS = ("initial_install", "reinstall_preserves_data_temp", "active_launch_refuses_reinstall",
                    "fresh_shell_path", "fresh_login_interactive_shell_path", "fresh_nonlogin_interactive_shell_path",
                    "cli_and_web_same_installation", "auto_free_port_excludes_8765",
                    "production_test_flags_rejected", "corrupt_payload_preserved", "unknown_destination_preserved",
                    "symlink_destination_preserved", "path_rollback_preserved",
                    "reviewed_download_plans_all_models")


def safe_version(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", value):
        raise ValueError("Unsafe version.")
    return value


def maximum_macos(*versions: str) -> str:
    if any(not isinstance(value, str) or not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", value) for value in versions):
        raise ValueError("Invalid macOS compatibility floor.")
    return max(versions, key=lambda value: tuple(map(int, value.split("."))) + (0,) * (3 - len(value.split("."))))


def digest(path: Path) -> str:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Expected ordinary file: {path}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def ordinary(path: Path) -> Path:
    path = path.expanduser().absolute()
    for parent in (path, *path.parents):
        if parent.is_symlink():
            raise ValueError(f"Refuse linked paths: {parent}")
    if ".." in path.parts:
        raise ValueError("Use canonical absolute paths.")
    return path


def read_json(path: Path) -> dict:
    ordinary(path)
    if not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Expected small ordinary JSON record.")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Expected JSON object.")
    return value


def run(argv: list[str], *, cwd: Path | None = None) -> str:
    print("+ " + " ".join(map(str, argv)), flush=True)
    result = subprocess.run(argv, cwd=cwd, check=True, capture_output=True, text=True)
    return result.stdout


def inventory(root: Path) -> list[dict]:
    """Inventory links as links; never read a target outside the payload."""
    root = ordinary(root)
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise ValueError("Expected ordinary payload directory.")
    entries, folded = [], set()
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        normalized = unicodedata.normalize("NFC", relative)
        if (normalized != relative or "\\" in relative or any(ord(c) < 32 or ord(c) == 127 for c in relative)
                or relative.casefold() in folded):
            raise ValueError("Unsafe, normalization or case-colliding payload path.")
        folded.add(relative.casefold())
        info = path.lstat()
        row = {"path": relative, "mode": stat.S_IMODE(info.st_mode)}
        if path.is_symlink():
            target = os.readlink(path)
            try:
                valid = not Path(target).is_absolute() and path.resolve().is_relative_to(root) and path.exists()
            except RuntimeError:
                valid = False
            if not valid:
                raise ValueError(f"Escaping or dangling payload link: {relative}")
            row.update(type="symlink", target=target)
        elif stat.S_ISDIR(info.st_mode):
            row.update(type="directory")
        elif stat.S_ISREG(info.st_mode):
            if info.st_nlink != 1:
                raise ValueError("Payload hardlinks are not supported.")
            row.update(type="file", size=info.st_size, sha256=digest(path))
        else:
            raise ValueError(f"Special payload entry: {relative}")
        entries.append(row)
    return entries


def accepted_input(public: Path, records: Path, receipt_path: Path) -> dict:
    public, records, receipt_path = ordinary(public), ordinary(records), ordinary(receipt_path)
    receipt, manifest = read_json(receipt_path), read_json(records / "manifest.json")
    if (receipt.get("product") != "liquid-agent-distribution-v1" or receipt.get("destination") != str(public) or receipt.get("platform") != "macos-arm64"
            or receipt.get("accepted_manifest_sha256") != digest(records / "manifest.json")
            or manifest.get("release_status") != "accepted" or manifest.get("platform") != "macos-arm64"):
        raise ValueError("Original Mac public output and accepted records are not bound.")
    version = safe_version(manifest.get("version"))
    kit = f"LiquidAgent-v{version}-macos-arm64-kit"
    expected = receipt.get("files")
    names = {kit + ".tar.gz", "Install.command", "INSTALL.md"}
    if (not isinstance(expected, list) or len(expected) != 3 or any(not isinstance(row, dict) for row in expected)
            or {row.get("name") for row in expected} != names or {p.name for p in public.iterdir()} != names):
        raise ValueError("Original three-file distribution changed.")
    for row in expected:
        name = row["name"]
        if (Path(name).name != name or digest(public / name) != row.get("sha256")
                or type(row.get("bytes")) is not int or (public / name).stat().st_size != row["bytes"]):
            raise ValueError("Original distribution checksum/size differs.")
    archive = public / (kit + ".tar.gz")
    info = _archive_info(archive, kit, manifest)
    _acceptance(records, manifest, info["build"])
    return {"version": version, "kit": kit, "archive": str(archive), "archive_sha256": digest(archive),
            "records": str(records), "manifest_sha256": digest(records / "manifest.json"),
            "receipt_sha256": digest(receipt_path), "native_sha256": manifest["artifact_binding"]["native_sha256"],
            "release_id": manifest["cli_kit_release_id"],
            "minimum_macos": manifest["minimum_macos_from_binary_headers"],
            "tested_macos": manifest["minimum_macos_tested"], "artifact_binding": manifest["artifact_binding"],
            "build": info["build"], "reuse": "immutable accepted native; independently rebuilt wrappers"}


def make_icon(output: Path, work: Path) -> None:
    iconset = work / "LIQUID-Agent.iconset"
    iconset.mkdir()
    for dimension, scale in ((16,1),(16,2),(32,1),(32,2),(128,1),(128,2),(256,1),(256,2),(512,1),(512,2)):
        name = f"icon_{dimension}x{dimension}" + ("@2x" if scale == 2 else "") + ".png"
        run(["/usr/bin/sips", "-z", str(dimension * scale), str(dimension * scale), str(LOGO), "--out", str(iconset / name)])
    run(["/usr/bin/iconutil", "-c", "icns", "-o", str(output), str(iconset)])
    shutil.rmtree(iconset)


def compile_swift(source: Path, output: Path, work: Path, *, testing: bool = False) -> dict:
    command = ["/usr/bin/xcrun", "swiftc", "-swift-version", "5", "-O", "-target", "arm64-apple-macosx15.0",
               "-module-cache-path", str(work / "swift-module-cache")]
    if testing:
        command += ["-D", "RELEASE_TESTING"]
    command += [str(source), "-o", str(output)]
    run(command)
    output.chmod(0o755)
    run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", str(output)])
    run(["/usr/bin/codesign", "--verify", "--strict", str(output)])
    if run(["/usr/bin/lipo", "-archs", str(output)]).strip() != "arm64":
        raise ValueError("Wrapper is not arm64.")
    return {"source": source.relative_to(REPO).as_posix(), "source_sha256": digest(source),
            "binary_sha256": digest(output), "command": command, "testing": testing}


def models() -> list[dict]:
    sys.path.insert(0, str(REPO / "src"))
    from liquidbiopsy_agent.local_model_downloads import _catalog_specs
    from liquidbiopsy_agent.local_setup import display_name
    catalog = {row["model"]: row for row in _catalog_specs()}
    reviewed = [catalog[tag] for tag in INSTALLER_MODEL_TAGS]
    return [{"id": row["id"], "tag": row["model"],
             "name": row.get("display_name") or display_name(row["model"]),
             "parameters_b": row["parameters_b"], "weights_gib": row["weights_gib"],
             "working_gib": row["working_gib"]} for row in reviewed]


def validate_reviewed_download_plans(report: dict, *, model_root: Path | None = None) -> None:
    """Require complete, file-only compiled-plan evidence, not a passed checkbox."""
    expected = models()
    evidence = report.get("reviewed_model_download_plans")
    if (report.get("model_download_dry_runs_preserved_private_metadata") is not True
            or not isinstance(evidence, list) or len(evidence) != 11
            or any(not isinstance(row, dict) for row in evidence)
            or [(row.get("id"), row.get("tag")) for row in evidence] != [(row["id"], row["tag"]) for row in expected]):
        raise ValueError("Lifecycle model-download evidence must cover all eleven reviewed identities and readonly metadata.")
    root = str(model_root if model_root is not None else APPLICATION_ROOT / "Data/models")
    platforms = set()
    for row, spec in zip(evidence, expected):
        if (row.get("models_dir") != root or row.get("memory_admission_performed") is not False
                or row.get("inference_started") is not False
                or any(type(row.get(key)) is not bool for key in ("eligible", "already_registered", "runtime_supported", "platform_supported"))
                or not isinstance(row.get("platform_system"), str) or not row["platform_system"]):
            raise ValueError("Lifecycle model-download evidence does not prove file-only platform admission.")
        platforms.add((row["platform_system"], row["runtime_supported"]))
        supported = row["runtime_supported"] and row["platform_system"] in {"Darwin", "Linux", "Windows"}
        required, free = row.get("required_free_gib"), row.get("disk_free_gib")
        if (any(type(value) not in (int, float) or not math.isfinite(value) or value < 0 for value in (required, free))
                or required != (0 if row["already_registered"] else round(6 + float(spec["weights_gib"]) * 1.2, 3))
                or row["platform_supported"] is not supported
                or row["eligible"] is not (row["already_registered"] or (supported and free >= required))):
            raise ValueError("Lifecycle model-download eligibility differs from reviewed platform/disk requirements.")
    if len(platforms) != 1:
        raise ValueError("Lifecycle model-download plans must share one actual native hardware probe.")


def make_candidate(args) -> dict:
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise ValueError("Use native macOS Apple Silicon.")
    work = ordinary(args.build_dir)
    if work.exists() or work.is_relative_to(REPO) or work in {Path.home(), Path(work.anchor)} or REPO.is_relative_to(work):
        raise ValueError("Use a fresh dedicated external build directory.")
    binding = accepted_input(args.public_dir, args.accepted_records, args.distribution_receipt)
    portal = common.protected_portal_hashes(ordinary(args.portal_path))
    for asset in (LOGO, WORDMARK):
        if digest(asset) != BRAND_HASHES[asset.name]:
            raise ValueError("Approved original branding changed.")
    work.mkdir(parents=True, mode=0o700)
    common.write_json(work / ".setup-build-owner.json", {"product": PRODUCT, "root": str(work),
                      "device": work.stat().st_dev, "inode": work.stat().st_ino, "run_id": os.urandom(16).hex()})
    reports = work / "build-reports"
    reports.mkdir()
    common.write_json(reports / "original-accepted-input.json", binding)
    common.write_json(reports / "protected-portal-before.json", portal)
    extracted = work / "original-kit"
    extracted.mkdir()
    with tarfile.open(binding["archive"], "r:gz") as stream:
        stream.extractall(extracted, filter="data")
    runtime = extracted / binding["kit"] / "runtime"
    if digest(runtime / "native/liquid-agent") != binding["native_sha256"]:
        raise ValueError("Extracted native differs from immutable accepted input.")
    before = inventory(runtime)
    version = binding["version"]
    native_info = read_json(runtime / "build-info.json")
    payload = work / "payload"
    app = payload / "LIQUID-Agent.app"
    resources = app / "Contents/Resources"
    executable_dir = app / "Contents/MacOS"
    executable_dir.mkdir(parents=True)
    resources.mkdir()
    shutil.copytree(runtime, resources / "liquid-agent", symlinks=True)
    wrapper_records = {}
    launcher = work / "launcher"
    wrapper_records["launcher"] = compile_swift(REPO / "scripts/release/macos_launcher.swift", launcher, work)
    shutil.copy2(launcher, executable_dir / "liquid-agent")
    plist = {"CFBundleIdentifier": "ai.lcrc.liquid-agent", "CFBundleName": "LIQUID-Agent",
             "CFBundleDisplayName": "LIQUID-Agent", "CFBundleExecutable": "liquid-agent",
             "CFBundlePackageType": "APPL", "CFBundleShortVersionString": version, "CFBundleVersion": version,
             "CFBundleIconFile": "LIQUID-Agent.icns", "LSMinimumSystemVersion": maximum_macos(binding["minimum_macos"], "15.0"),
             "LSApplicationCategoryType": "public.app-category.productivity", "NSHighResolutionCapable": True}
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps(plist))
    make_icon(resources / "LIQUID-Agent.icns", work)
    shutil.copy2(LOGO, resources / LOGO.name)
    linkage = common.audit_macos_linkage(app, reports / "runtime-app", normalize_ids=False)
    plist["LSMinimumSystemVersion"] = maximum_macos(plist["LSMinimumSystemVersion"], linkage["minimum_macos_from_binary_headers"])
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps(plist))
    run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", str(app)])
    run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app)])
    if inventory(resources / "liquid-agent") != before:
        raise ValueError("Wrapper assembly or signing changed the original accepted native payload.")
    # Bundle signing binds a different code identifier and can change the main
    # Mach-O bytes. The standalone command must match the final signed app main,
    # not the pre-bundle compilation output.
    wrapper_records["launcher"]["pre_bundle_sign_binary_sha256"] = wrapper_records["launcher"]["binary_sha256"]
    shutil.copy2(executable_dir / "liquid-agent", launcher)
    wrapper_records["launcher"]["binary_sha256"] = digest(launcher)
    manifest = {"schema": 1, "product": "LIQUID-Agent", "platform": "macos-arm64", "files": inventory(payload)}
    raw_manifest = work / "payload-manifest.json"
    common.write_json(raw_manifest, manifest)
    payload_archive = work / "runtime.tar.gz"
    with tarfile.open(payload_archive, "w:gz", format=tarfile.PAX_FORMAT, dereference=False) as stream:
        stream.add(app, arcname=app.name)
    installer_name = f"LIQUID-Agent Installer {version}.app"
    dmg_source = work / "dmg-source"
    installer = dmg_source / installer_name
    installer_resources = installer / "Contents/Resources"
    installer_bins = installer_resources / "bin"
    installer_bins.mkdir(parents=True)
    installer_macos = installer / "Contents/MacOS"
    installer_macos.mkdir()
    wrapper_records["engine"] = compile_swift(REPO / "scripts/release/macos_install_engine.swift", installer_bins / "install-engine", work)
    wrapper_records["gui"] = compile_swift(REPO / "scripts/release/macos_setup.swift", installer_macos / "LIQUID-Agent Installer", work)
    shutil.copy2(payload_archive, installer_resources / "runtime.tar.gz")
    shutil.copy2(raw_manifest, installer_resources / raw_manifest.name)
    shutil.copy2(launcher, installer_resources / "launcher")
    shutil.copy2(resources / "LIQUID-Agent.icns", installer_resources / "LIQUID-Agent.icns")
    for asset in (LOGO, WORDMARK):
        shutil.copy2(asset, installer_resources / asset.name)
    config = {"schema_version": 1, "version": version, "platform": "macos-arm64", "product": "LIQUID-Agent",
              "build_id": binding["release_id"], "archive_sha256": digest(payload_archive),
              "manifest_sha256": digest(raw_manifest), "launcher_path": "launcher", "launcher_sha256": digest(launcher),
              "logo_path": LOGO.name, "logo_sha256": digest(LOGO), "wordmark_sha256": digest(WORDMARK),
              "minimum_macos": plist["LSMinimumSystemVersion"], "native_sha256": binding["native_sha256"],
              "native_binary": "LIQUID-Agent.app/Contents/Resources/liquid-agent/native/liquid-agent",
              "resource_dir": "LIQUID-Agent.app/Contents/Resources/liquid-agent", "models": models(),
              "installation_root": "/Applications/LIQUID-Agent", "uninstall_ui": False}
    common.write_json(installer_resources / "installer-config.json", config)
    installer_plist = dict(plist, CFBundleIdentifier=PRODUCT, CFBundleName=f"LIQUID-Agent Installer {version}",
                           CFBundleDisplayName=f"LIQUID-Agent Installer {version}", CFBundleExecutable="LIQUID-Agent Installer")
    (installer / "Contents/Info.plist").write_bytes(plistlib.dumps(installer_plist))
    installer_linkage = common.audit_macos_linkage(installer, reports / "installer-app", normalize_ids=False)
    config["minimum_macos"] = maximum_macos(config["minimum_macos"], installer_linkage["minimum_macos_from_binary_headers"])
    installer_plist["LSMinimumSystemVersion"] = config["minimum_macos"]
    (installer / "Contents/Info.plist").write_bytes(plistlib.dumps(installer_plist))
    common.write_json(installer_resources / "installer-config.json", config)
    run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", str(installer)])
    run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(installer)])
    wrapper_records["gui"]["pre_bundle_sign_binary_sha256"] = wrapper_records["gui"]["binary_sha256"]
    wrapper_records["gui"]["binary_sha256"] = digest(installer_macos / "LIQUID-Agent Installer")
    wrapper_records["engine"]["binary_sha256"] = digest(installer_bins / "install-engine")
    describe = json.loads(run([str(installer_macos / "LIQUID-Agent Installer"), "--describe"]))
    common.write_json(reports / "gui-contract.json", describe)
    (dmg_source / "READ-ME-FIRST.txt").write_text("LIQUID-Agent complete Web + CLI\n\nDouble-click the LIQUID-Agent Installer app.\nIt installs only into /Applications/LIQUID-Agent.\nNo developer Python or Node is required.\nNo models are downloaded unless selected.\nDelete the installed LIQUID-Agent folder to remove it; back up its Data first.\n", encoding="utf-8")
    dmg = work / f"LIQUID-Agent-{version}-macos-arm64.dmg"
    run(["/usr/bin/hdiutil", "create", "-volname", f"LIQUID-Agent {version}", "-srcfolder", str(dmg_source),
         "-format", "UDZO", "-ov", str(dmg)])
    run(["/usr/bin/hdiutil", "verify", str(dmg)])
    after_portal = common.protected_portal_hashes(args.portal_path)
    if after_portal != portal:
        raise ValueError("Protected release portal changed.")
    common.write_json(reports / "protected-portal-after.json", after_portal)
    record = {"schema_version": 1, "product": PRODUCT, "status": "candidate", "version": version,
              "platform": "macos-arm64", "signing": "ad-hoc", "notarized": False,
              "build_dir": str(work), "installer_app": str(installer), "dmg": str(dmg), "dmg_sha256": digest(dmg), "dmg_bytes": dmg.stat().st_size,
              "payload_sha256": digest(payload_archive), "manifest_sha256": digest(raw_manifest),
              "config_sha256": digest(installer_resources / "installer-config.json"), "native_sha256": binding["native_sha256"],
              "launcher_sha256": digest(launcher),
              "original_native": binding, "native_original_build_info": native_info,
              "wrapper_source": common.source_fingerprint(), "wrappers": wrapper_records,
              "minimum_macos": config["minimum_macos"], "tested_macos": platform.mac_ver()[0],
              "brand": BRAND_HASHES, "installer_inventory": inventory(installer),
              "fixed_destination": "/Applications/LIQUID-Agent", "uninstall_ui": False}
    record["cleanup_targets"] = [cleanup_target(work / name) for name in (
        "original-kit", "payload", "dmg-source", "runtime.tar.gz", "payload-manifest.json", "launcher",
        "swift-module-cache", dmg.name) if (work / name).exists()]
    common.write_json(work / "setup-build.json", record)
    return record


def public_inventory(directory: Path) -> list[dict]:
    rows = []
    for path in sorted(directory.iterdir()):
        if path.is_symlink() or not path.is_file():
            raise ValueError("Delivery contains a nonordinary file or directory.")
        rows.append({"name": path.name, "bytes": path.stat().st_size, "sha256": digest(path)})
    return rows


def setup_artifact_binding(record: dict) -> dict:
    """Exact signed candidate identities shared by all four acceptance reports."""
    keys = ("dmg_sha256", "payload_sha256", "manifest_sha256", "config_sha256", "native_sha256", "launcher_sha256")
    if any(not isinstance(record.get(key), str) or not re.fullmatch(r"[0-9a-f]{64}", record[key]) for key in keys):
        raise ValueError("Setup candidate has missing or invalid byte identities.")
    if not isinstance(record.get("installer_inventory"), list) or not record["installer_inventory"]:
        raise ValueError("Setup installer inventory is missing.")
    encoded = json.dumps(record["installer_inventory"], sort_keys=True, separators=(",", ":")).encode()
    return {key: record[key] for key in keys} | {"installer_inventory_sha256": hashlib.sha256(encoded).hexdigest()}


def directory_identity(path: Path) -> tuple[int, int]:
    ordinary(path)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError("Expected current-user ordinary managed directory.")
    return info.st_dev, info.st_ino


def build_owner(work: Path) -> dict:
    owner = read_json(work / ".setup-build-owner.json")
    device, inode = directory_identity(work)
    if (owner.get("product") != PRODUCT or owner.get("root") != str(work)
            or owner.get("device") != device or owner.get("inode") != inode
            or not re.fullmatch(r"[0-9a-f]{32}", str(owner.get("run_id", "")))):
        raise ValueError("Setup build ownership changed or is missing.")
    return owner


def verify_candidate(work: Path, record: dict) -> dict:
    build_owner(work)
    version = safe_version(record.get("version"))
    expected_installer = work / "dmg-source" / f"LIQUID-Agent Installer {version}.app"
    dmg = work / f"LIQUID-Agent-{version}-macos-arm64.dmg"
    if (record.get("status") != "candidate" or record.get("product") != PRODUCT
            or record.get("platform") != "macos-arm64" or record.get("build_dir") != str(work)
            or record.get("installer_app") != str(expected_installer) or record.get("dmg") != str(dmg)
            or record.get("fixed_destination") != "/Applications/LIQUID-Agent" or record.get("uninstall_ui") is not False
            or record.get("signing") != "ad-hoc" or record.get("notarized") is not False):
        raise ValueError("Current candidate identity, fixed destination or signing state changed.")
    binding = setup_artifact_binding(record)
    if (type(record.get("dmg_bytes")) is not int or dmg.stat().st_size != record["dmg_bytes"]
            or digest(dmg) != binding["dmg_sha256"] or inventory(expected_installer) != record["installer_inventory"]):
        raise ValueError("Current candidate binding changed.")
    resources = expected_installer / "Contents/Resources"
    for name, key in (("runtime.tar.gz", "payload_sha256"), ("payload-manifest.json", "manifest_sha256"),
                      ("installer-config.json", "config_sha256"), ("launcher", "launcher_sha256")):
        if digest(ordinary(resources / name)) != binding[key]:
            raise ValueError("Current candidate embedded byte identity changed: " + name)
    config = read_json(resources / "installer-config.json")
    if (config.get("version") != version or config.get("platform") != "macos-arm64" or config.get("product") != "LIQUID-Agent"
            or config.get("installation_root") != "/Applications/LIQUID-Agent" or config.get("uninstall_ui") is not False
            or config.get("archive_sha256") != binding["payload_sha256"] or config.get("manifest_sha256") != binding["manifest_sha256"]
            or config.get("native_sha256") != binding["native_sha256"] or config.get("launcher_sha256") != binding["launcher_sha256"]
            or config.get("minimum_macos") != record.get("minimum_macos")):
        raise ValueError("Candidate configuration does not match its exact signed payload.")
    if config.get("models") != models():
        raise ValueError("Candidate configuration does not contain the exact reviewed eleven-model catalog.")
    maximum_macos(record["minimum_macos"])
    return binding


def verified_acceptance(args, record: dict, binding: dict) -> dict:
    reports = {}
    for name in ("native", "installed", "lifecycle", "gui"):
        interactive_binding = None
        path = ordinary(getattr(args, name + "_report"))
        report = read_json(path)
        if report.get("status") != "passed" or report.get("artifact_binding") != binding:
            raise ValueError(f"{name} acceptance has not passed for this exact signed candidate.")
        if report.get("model_generation_requests_sent") != 0 or report.get("real_api_credentials_used") is not False:
            raise ValueError("Acceptance did not preserve privacy boundary.")
        if report.get("agent_owned_services_stopped") is not True or report.get("temporary_data_removed") is not True:
            raise ValueError("Acceptance cleanup incomplete.")
        if name in {"native", "installed"}:
            validate_build_binding(report, record["native_original_build_info"])
            if report.get("native_original_build_info") != record["native_original_build_info"]:
                raise ValueError("Native acceptance source/build binding differs.")
        else:
            if report.get("actual_dmg_mounted") is not True or report.get("mounted_installer_inventory_verified") is not True:
                raise ValueError(f"{name} report did not verify the actual mounted DMG.")
            required = GUI_CHECKS if name == "gui" else LIFECYCLE_CHECKS
            checks = report.get("checks", {})
            if not isinstance(checks, dict) or any(checks.get(key) is not True for key in required):
                raise ValueError(f"{name} acceptance is missing required real checks.")
            if name == "lifecycle":
                validate_reviewed_download_plans(report)
            work = ordinary(Path(record["build_dir"]))
            owner = build_owner(work)
            controller_path = work / "setup-acceptance-controller.json"
            controller = read_json(controller_path)
            cleanup = controller.get("cleanup", {})
            if (controller.get("build_owner_run") != owner["run_id"]
                    or not re.fullmatch(r"[0-9a-f]{32}", str(controller.get("run_id", "")))
                    or controller.get("root_was_absent") is not True or cleanup.get("status") != "passed"
                    or any(cleanup.get(key) is not True for key in ("installed_test_container_removed", "shell_profiles_restored",
                        "actual_dmg_detached", "agent_owned_services_stopped", "temporary_data_removed"))
                    or report.get("controller_cleanup") != cleanup
                    or report.get("controller_cleanup_sha256") != digest(controller_path)):
                raise ValueError(f"{name} actual-DMG controller cleanup is incomplete or belongs to another run.")
            if name == "gui":
                interactive_path = ordinary(work / "build-reports/interactive-cli-acceptance.json")
                interactive = read_json(interactive_path)
                interactive_sha = digest(interactive_path)
                if (report.get("interactive_cli_report_sha256") != interactive_sha
                        or interactive.get("status") != "passed" or interactive.get("artifact_binding") != binding
                        or any(interactive.get(key) is not True for key in ("actual_pty", "cli_help_command_processed",
                            "cli_exit_command_processed", "agent_owned_services_stopped", "temporary_data_removed"))
                        or interactive.get("model_generation_requests_sent") != 0
                        or interactive.get("real_api_credentials_used") is not False):
                    raise ValueError("GUI acceptance is missing exact successful real-PTY interactive CLI evidence.")
                interactive_binding = {"path": str(interactive_path), "sha256": interactive_sha,
                                       "bytes": interactive_path.stat().st_size}
        reports[name] = {"path": str(path), "sha256": digest(path), "bytes": path.stat().st_size}
        if interactive_binding is not None:
            reports[name]["interactive_cli"] = interactive_binding
    return reports


def exclusive_json(path: Path, value: dict) -> None:
    data = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def cleanup_target(path: Path) -> dict:
    """Snapshot a builder-owned disposable target without following its links."""
    path = ordinary(path)
    info = path.lstat()
    base = {"name": path.name, "device": info.st_dev, "inode": info.st_ino}
    if stat.S_ISDIR(info.st_mode):
        directory_identity(path)
        return base | {"type": "directory", "inventory": inventory(path)}
    if stat.S_ISREG(info.st_mode):
        return base | {"type": "file", "bytes": info.st_size, "sha256": digest(path)}
    raise ValueError("Disposable build target is not an owned ordinary file/directory.")


def cleanup_build(args) -> dict:
    """Remove only immutable, ledger-bound build inputs after accepted export.

    Small build/acceptance/linkage/ownership records remain outside the public
    two-file delivery. Original accepted inputs and shared tool caches are not
    targets of this command. Controller-owned fixture cleanup is independent.
    """
    work = ordinary(args.cleanup_build)
    owner = build_owner(work)
    record_path = work / "setup-build.json"
    record = read_json(record_path)
    receipt_path = ordinary(args.delivery_receipt)
    if receipt_path.is_relative_to(work):
        raise ValueError("Cleanup requires the stable external delivery receipt.")
    receipt = read_json(receipt_path)
    destination = ordinary(Path(receipt.get("destination", "")))
    if (receipt.get("product") != PRODUCT or receipt.get("candidate_record_sha256") != digest(record_path)
            or receipt.get("artifact_binding") != setup_artifact_binding(record)
            or receipt.get("files") != public_inventory(destination)
            or directory_identity(destination) != (receipt.get("destination_device"), receipt.get("destination_inode"))):
        raise ValueError("Exported delivery or stable cleanup receipt changed; preserved.")
    if receipt.get("build_owner_run") != owner["run_id"] or set(receipt.get("acceptance", {})) != {"native", "installed", "lifecycle", "gui"}:
        raise ValueError("Cleanup receipt is not bound to this build and all accepted evidence.")
    acceptance_args = argparse.Namespace(**{name + "_report": Path(row["path"]) for name, row in receipt["acceptance"].items()})
    accepted_rows = verified_acceptance(acceptance_args, record, receipt["artifact_binding"])
    if accepted_rows != receipt["acceptance"]:
        raise ValueError("Accepted evidence changed before build cleanup.")
    for row in receipt["acceptance"].values():
        path = ordinary(Path(row["path"]))
        if digest(path) != row.get("sha256") or path.stat().st_size != row.get("bytes"):
            raise ValueError("Accepted evidence changed before build cleanup.")
    return remove_disposable_inputs(work, owner, record, {"cleanup_mode": "accepted-export",
        "delivery_receipt_sha256": digest(receipt_path)})


def closed_unaccepted_proof(work: Path, owner: dict, record: dict) -> dict:
    """Allow only a finished test lifecycle to close an unaccepted candidate."""
    path = ordinary(work / "setup-acceptance-controller.json")
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o600):
        raise ValueError("Candidate controller/mount record is not a private owned ordinary file.")
    state = read_json(path)
    binding = setup_artifact_binding(record)
    progress, cleanup = state.get("cleanup_progress", {}), state.get("cleanup", {})
    root_identity = state.get("installed_root_identity")
    never_installed = (progress.get("never_installed") is True and root_identity is None
        and not state.get("installation_nonce") and not state.get("initial_install_method")
        and not state.get("gui_install_binding") and cleanup.get("never_installed") is True
        and cleanup.get("installation_absent") is True and cleanup.get("installed_test_container_removed") is False
        and cleanup.get("full_gui_acceptance_passed") is False)
    identity_valid = (never_installed or
        (progress.get("never_installed") is not True and
         bool(re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*", str(root_identity)))
         and cleanup.get("installed_test_container_removed") is True))
    if (state.get("schema_version") != 1 or state.get("build_owner_run") != owner["run_id"]
            or not re.fullmatch(r"[0-9a-f]{32}", str(state.get("run_id", "")))
            or not identity_valid
            or state.get("root_was_absent") is not True
            or progress.get("schema_version") != 1 or progress.get("phase") != "completed"
            or progress.get("run_id") != state["run_id"] or progress.get("root") != str(APPLICATION_ROOT)
            or progress.get("root_identity") != root_identity or progress.get("artifact_binding") != binding
            or cleanup.get("status") != "passed"
            or any(cleanup.get(key) is not True for key in ("shell_profiles_restored",
                "actual_dmg_detached", "agent_owned_services_stopped", "temporary_data_removed"))):
        raise ValueError("Candidate controller/mount has not completed its bound cleanup; preserved.")
    mount = ordinary(Path(state.get("mountpoint", "")))
    if (mount != work / "mounted-dmg" or mount.exists() or mount.is_symlink() or os.path.ismount(mount)
            or APPLICATION_ROOT.exists() or APPLICATION_ROOT.is_symlink()):
        raise ValueError("Candidate controller/mount or installation remains; preserved.")
    controller_sha = digest(path)
    reports, complete = {}, {}
    for name in ("native", "installed", "lifecycle", "gui"):
        report_path = work / "build-reports" / (name + "-acceptance.json")
        if not report_path.exists() and not report_path.is_symlink():
            complete[name] = False
            continue
        ordinary(report_path)
        report_info = report_path.lstat()
        if (not stat.S_ISREG(report_info.st_mode) or report_info.st_uid != os.getuid() or report_info.st_nlink != 1):
            raise ValueError("Partial acceptance evidence is not an owned ordinary record; preserved.")
        report = read_json(report_path)
        if report.get("artifact_binding") != binding or report.get("status") not in {"passed", "failed", "blocked"}:
            raise ValueError("Partial acceptance belongs to another candidate or has unknown status; preserved.")
        if never_installed and name in {"gui", "lifecycle"} and report.get("status") == "passed":
            raise ValueError("Never-installed controller conflicts with a claimed installed/GUI lifecycle pass; preserved.")
        if report.get("status") == "passed" and (report.get("model_generation_requests_sent") != 0
                or report.get("real_api_credentials_used") is not False):
            raise ValueError("Passed partial evidence violated the privacy boundary; preserved.")
        required = GUI_CHECKS if name == "gui" else LIFECYCLE_CHECKS if name == "lifecycle" else ()
        checks = report.get("checks", {})
        complete[name] = (report.get("status") == "passed" and isinstance(checks, dict)
            and all(checks.get(key) is True for key in required))
        reports[name] = {"path": str(report_path), "sha256": digest(report_path), "bytes": report_info.st_size,
                         "status": report["status"]}
    if complete.get("gui") and complete.get("lifecycle") and all(complete.values()):
        raise ValueError("All full acceptance reports claim a pass; use verified export/accepted cleanup, not abandonment.")
    if digest(path) != controller_sha:
        raise ValueError("Closed controller changed during verification; preserved.")
    proof = {"closed_controller_sha256": controller_sha, "retained_partial_acceptance": reports,
             "closure_status": "test installation cleaned; full acceptance incomplete; never exported"}
    if never_installed:
        proof.update(never_installed=True,
            closure_status="no installation occurred; owned media cleaned; full acceptance incomplete; never exported")
    return proof


def abandon_build(args) -> dict:
    """Clean an unaccepted candidate, without creating an acceptance claim."""
    work = ordinary(args.abandon_build)
    owner = build_owner(work)
    record_path = work / "setup-build.json"
    record = read_json(record_path)
    if APPLICATION_ROOT.exists() or APPLICATION_ROOT.is_symlink():
        raise ValueError("Stop and remove the controlled acceptance installation first; no installation is deleted by abandonment.")
    record_sha = digest(record_path)
    receipts = ordinary(build_work_root(REPO) / "distribution-records")
    if receipts.exists():
        for path in receipts.glob("macos-setup-*.json"):
            existing = read_json(path)
            if existing.get("product") == PRODUCT and existing.get("candidate_record_sha256") == record_sha:
                raise ValueError("An exported candidate cannot be treated as an unaccepted abandoned build.")
    closed_proof = {}
    controller_path = work / "setup-acceptance-controller.json"
    if controller_path.exists() or controller_path.is_symlink():
        closed_proof = closed_unaccepted_proof(work, owner, record)
    elif ((work / "mounted-dmg").exists() or (work / "mounted-dmg").is_symlink()
            or any((work / "build-reports" / (name + "-acceptance.json")).exists()
                   or (work / "build-reports" / (name + "-acceptance.json")).is_symlink()
                   for name in ("native", "installed", "gui", "lifecycle"))):
        raise ValueError("Candidate has a controller/mount/acceptance record; preserve it and complete its proper lifecycle cleanup.")
    cleanup_record = work / "setup-build-cleanup.json"
    if not cleanup_record.exists():
        verify_candidate(work, record)
    return remove_disposable_inputs(work, owner, record, {"cleanup_mode": "abandoned-unaccepted",
        "acceptance_status": "not accepted; never exported", "abandoned_candidate_record_sha256": record_sha} | closed_proof)


def remove_disposable_inputs(work: Path, owner: dict, record: dict, proof: dict) -> dict:
    cleanup_record = work / "setup-build-cleanup.json"
    if cleanup_record.exists():
        previous = read_json(cleanup_record)
        if (previous.get("status") == "completed" and previous.get("build_owner_run") == owner["run_id"]
                and all(previous.get(key) == value for key, value in proof.items())):
            if any((work / name).exists() or (work / name).is_symlink() for name in previous.get("removed", [])):
                raise ValueError("A cleaned target reappeared; it is not automatically owned.")
            return previous
        raise ValueError("Existing incomplete cleanup evidence preserved for inspection.")
    targets = record.get("cleanup_targets")
    if not isinstance(targets, list) or not targets:
        raise ValueError("Candidate lacks a bound disposable-input ledger.")
    seen = set()
    for row in targets:
        name = row.get("name") if isinstance(row, dict) else None
        if (not isinstance(name, str) or Path(name).name != name or name in {"", ".", "..", "build-reports", "setup-build.json", ".setup-build-owner.json"}
                or name in seen or name.startswith("setup-acceptance")):
            raise ValueError("Unsafe or duplicate disposable input target.")
        seen.add(name)
        if cleanup_target(work / name) != row:
            raise ValueError("Disposable build input changed; all targets preserved: " + name)
        target = work / name
        if os.path.ismount(target) or target.lstat().st_dev != work.lstat().st_dev:
            raise ValueError("Disposable target is a mount/different filesystem; preserved.")
    result = {"schema_version": 1, "product": PRODUCT, "status": "running", "build_owner_run": owner["run_id"],
              "removed": [],
              "retained": ["setup-build.json", ".setup-build-owner.json", "build-reports", "setup-acceptance-controller.json"]} | proof
    exclusive_json(cleanup_record, result)
    for row in targets:
        target = work / row["name"]
        if cleanup_target(target) != row:
            raise ValueError("Disposable target changed during cleanup; remaining targets preserved: " + str(target))
        if row["type"] == "directory":
            if not shutil.rmtree.avoids_symlink_attacks:
                raise ValueError("This Python cannot safely remove the bound directory without following links.")
            shutil.rmtree(target)
        else:
            target.unlink()
        result["removed"].append(row["name"])
        temporary = work / (".cleanup-progress-" + uuid.uuid4().hex + ".json")
        exclusive_json(temporary, result)
        os.replace(temporary, cleanup_record)
    result["status"] = "completed"
    result["temporary_builder_inputs_removed"] = True
    temporary = work / (".cleanup-progress-" + uuid.uuid4().hex + ".json")
    exclusive_json(temporary, result)
    os.replace(temporary, cleanup_record)
    return result


def export_candidate(args) -> dict:
    work = ordinary(args.export_build)
    record = read_json(work / "setup-build.json")
    candidate_record_sha = digest(work / "setup-build.json")
    binding = verify_candidate(work, record)
    dmg = Path(record["dmg"])
    report_bindings = verified_acceptance(args, record, binding)
    destination = ordinary(args.output_dir or REPO / "release-artifacts" / ("v" + record["version"]) / "macos-arm64-setup")
    if (destination in {REPO, Path.home(), Path(destination.anchor)} or REPO.is_relative_to(destination)
            or destination.is_relative_to(work) or work.is_relative_to(destination)
            or (destination.is_relative_to(REPO) and not destination.is_relative_to(REPO / "release-artifacts"))):
        raise ValueError("Unsafe delivery destination.")
    receipt_dir = ordinary(build_work_root(REPO) / "distribution-records")
    if (receipt_dir.is_relative_to(work) or work.is_relative_to(receipt_dir)
            or receipt_dir.is_relative_to(destination) or destination.is_relative_to(receipt_dir)
            or receipt_dir.is_relative_to(REPO / "release-artifacts")):
        raise ValueError("Stable receipts must remain outside build and public delivery.")
    receipt_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    receipt_identity = directory_identity(receipt_dir)
    existing_parent = destination.parent
    while not existing_parent.exists():
        existing_parent = existing_parent.parent
    if existing_parent.stat().st_dev != receipt_identity[0]:
        raise ValueError("Atomic delivery staging, history and destination must share a filesystem.")
    receipt_path = receipt_dir / ("macos-setup-" + hashlib.sha256(os.fsencode(destination)).hexdigest()[:16] + ".json")
    previous, old_bytes, destination_identity = None, None, None
    if receipt_path.exists() or receipt_path.is_symlink():
        previous = read_json(receipt_path)
        old_bytes = receipt_path.read_bytes()
    if destination.exists():
        previous = read_json(receipt_path)
        if previous.get("product") != PRODUCT or previous.get("destination") != str(destination) or public_inventory(destination) != previous.get("files"):
            raise ValueError("Unknown or modified prior delivery preserved.")
        destination_identity = directory_identity(destination)
    lock = receipt_dir / ("." + receipt_path.stem + ".lock")
    lock.mkdir(mode=0o700)
    lock_identity = directory_identity(lock)
    stage = receipt_dir / (".macos-setup-stage-" + uuid.uuid4().hex)
    stage.mkdir(mode=0o700)
    stage_identity = directory_identity(stage)
    receipt_temp = receipt_dir / (".macos-setup-receipt-" + uuid.uuid4().hex + ".json")
    stage_files, old, promoted = None, None, False
    try:
        shutil.copy2(dmg, stage / dmg.name)
        if digest(stage / dmg.name) != binding["dmg_sha256"] or (stage / dmg.name).stat().st_size != record["dmg_bytes"]:
            raise ValueError("DMG changed while preparing delivery; no public files were replaced.")
        (stage / "INSTALL.md").write_text(installation_instructions(record), encoding="utf-8")
        stage_files = public_inventory(stage)
        receipt = {"schema_version": 1, "product": PRODUCT, "destination": str(destination), "version": record["version"],
                   "platform": "macos-arm64", "files": stage_files, "candidate_record_sha256": candidate_record_sha,
                   "artifact_binding": binding, "acceptance": report_bindings, "minimum_macos": record["minimum_macos"],
                   "signing": "ad-hoc", "notarized": False,
                   "build_owner_run": build_owner(work)["run_id"],
                   "destination_device": stage_identity[0], "destination_inode": stage_identity[1]}
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            history = ordinary(receipt_dir / "macos-setup-history")
            history.mkdir(mode=0o700, exist_ok=True)
            directory_identity(history)
            old = history / ("previous-" + uuid.uuid4().hex)
            receipt["previous_distribution"] = str(old)
            receipt["previous_files"] = previous["files"]
            receipt["previous_device"], receipt["previous_inode"] = destination_identity
        exclusive_json(receipt_temp, receipt)
        if digest(work / "setup-build.json") != candidate_record_sha or verify_candidate(work, record) != binding:
            raise ValueError("Candidate changed during delivery staging; preserved.")
        evidence = list(report_bindings.values())
        if report_bindings["gui"].get("interactive_cli"):
            evidence.append(report_bindings["gui"]["interactive_cli"])
        for row in evidence:
            path = ordinary(Path(row["path"]))
            if digest(path) != row["sha256"] or path.stat().st_size != row["bytes"]:
                raise ValueError("Acceptance evidence changed during delivery staging; preserved.")
        if directory_identity(receipt_dir) != receipt_identity or directory_identity(stage) != stage_identity:
            raise ValueError("Delivery staging/receipt directory identity changed.")
        ordinary(destination)
        if old_bytes is not None and receipt_path.read_bytes() != old_bytes:
            raise ValueError("Previous delivery receipt changed concurrently.")
        if old_bytes is None and (receipt_path.exists() or receipt_path.is_symlink()):
            raise ValueError("A conflicting delivery receipt appeared.")
        if destination.exists():
            if (destination_identity is None or directory_identity(destination) != destination_identity
                    or public_inventory(destination) != previous["files"]
                    or previous.get("destination_device") != destination_identity[0]
                    or previous.get("destination_inode") != destination_identity[1]):
                raise ValueError("Previous delivery changed concurrently; preserved.")
            assert old is not None
            destination.rename(old)
        try:
            if destination.exists() or destination.is_symlink():
                raise ValueError("An unrelated destination appeared before promotion.")
            stage.rename(destination)
            promoted = True
            if public_inventory(destination) != stage_files:
                raise ValueError("Promoted delivery changed before receipt commit.")
            os.replace(receipt_temp, receipt_path)
        except Exception as primary:
            try:
                if promoted:
                    if directory_identity(destination) != stage_identity or public_inventory(destination) != stage_files:
                        raise ValueError("Promoted delivery changed; recovery was preserved, not forced.")
                    destination.rename(stage)
                    promoted = False
                if old is not None:
                    if public_inventory(old) != previous["files"] or destination.exists() or destination.is_symlink():
                        raise ValueError("Previous delivery backup changed; recovery was not forced.")
                    old.rename(destination)
                # Atomic replace normally leaves the previous receipt untouched
                # on failure. Preserve/restore its exact bytes even under an
                # injected post-write failure; never regenerate old metadata.
                if old_bytes is not None and (not receipt_path.exists() or receipt_path.read_bytes() != old_bytes):
                    restore = receipt_dir / (".macos-setup-restore-" + uuid.uuid4().hex + ".json")
                    descriptor = os.open(restore, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(descriptor, "wb") as stream:
                        stream.write(old_bytes); stream.flush(); os.fsync(stream.fileno())
                    os.replace(restore, receipt_path)
                elif old_bytes is None and receipt_path.exists():
                    if read_json(receipt_path) != receipt:
                        raise ValueError("Unexpected receipt preserved during recovery.")
                    receipt_path.unlink()
            except Exception as recovery:
                raise RuntimeError(f"Delivery failed: {primary}; recovery was not confirmed: {recovery}. Preserve {stage} and {old}.") from primary
            raise
        return receipt | {"receipt": str(receipt_path)}
    finally:
        # Diagnostic cleanup must never erase unknown changes or mask the
        # original promotion/recovery error with a secondary cleanup exception.
        try:
            if receipt_temp.exists() and not receipt_temp.is_symlink():
                receipt_temp.unlink()
            if stage.exists():
                if directory_identity(stage) == stage_identity and (not any(stage.iterdir()) or (stage_files is not None and public_inventory(stage) == stage_files)):
                    shutil.rmtree(stage)
                else:
                    print(f"Preserved incomplete/modified delivery staging for diagnosis: {stage}", file=sys.stderr)
            if directory_identity(lock) == lock_identity and not any(lock.iterdir()):
                lock.rmdir()
        except Exception as cleanup:
            print(f"Delivery cleanup deferred; owned paths preserved: {stage}, {lock}: {cleanup}", file=sys.stderr)


def installation_instructions(record: dict) -> str:
    return f'''# LIQUID-Agent {record["version"]} macOS Apple Silicon

Open `LIQUID-Agent-{record["version"]}-macos-arm64.dmg`, then double-click
`LIQUID-Agent Installer {record["version"]}.app`. The English branded installer
installs the complete production Web workspace, documentation and CLI into
`/Applications/LIQUID-Agent`. The destination is fixed; there is no directory
selector or uninstall operation. Python, Node, npm and conda are not required.

The installed folder and its `LIQUID-Agent.app` use the original LIQUID-Agent logo.
The eleven optional local-model choices are sorted by total model parameter size,
in the same order as the Web Models page, and are all unchecked. With no model selected the
application installation needs no model downloads. Selected models use the same
native download manager as the Web Models page; downloads check supported platform
and free disk space without loading a model. Working memory is checked when a
model is selected for inference. Model files may require substantial disk/network.
If optional setup fails, the installer distinguishes the installed application
from the unfinished model stage; it does not erase Data.

After installation, open a new terminal:

```sh
liquid-agent
liquid-agent cli
```

The first command chooses an available local loopback Web port (not 8765), prints
the URL and opens your browser when ready. Closing the last normal workbench page
allows its service to stop. CLI remains interactive. The full command path is
`/Applications/LIQUID-Agent/bin/liquid-agent`; no desktop shortcut is created.
Current-user supported shell PATH configuration is automatic and guarded by an
installation-owned block; existing terminals must be reopened.
If another `liquid-agent` command is detected, the installer asks before making
the release command take precedence. Cancel leaves the existing command alone.
Choosing Use Release Command retains the other executable and shell settings;
you can still use the other executable's full path. A later explicit conda
environment activation can change PATH again. An alias/function or a new,
unconfirmed conflicting command is not silently replaced; use the full release
command path and resolve that conflict deliberately.

To update, stop LIQUID-Agent and run a newer installer. Only the identified app
and command program are replaced; `Data` and `Temp` stay outside that program.
Private settings, credentials, work, results and models live in
`/Applications/LIQUID-Agent/Data`; managed models use `Data/models/ollama`.
Temporary/cache files and installer logs use `/Applications/LIQUID-Agent/Temp`.

To remove LIQUID-Agent, quit it and delete `/Applications/LIQUID-Agent` in Finder.
This also deletes the Data, Temp, saved settings and downloaded models inside
that folder. Back up anything you need first; unrelated datasets outside the
folder are not removed. There is no Uninstall button or complete-uninstall box.
The shell PATH block checks that its directory exists, so it adds nothing after
the folder is removed; no background cleanup or system shell change is installed.

This early-access build uses ad-hoc signing, not Apple Developer ID/notarization.
Follow standard macOS per-application security approval prompts if shown. Do not
disable Gatekeeper or remove quarantine globally. This package is ARM64 only.
Binary headers require macOS {record["minimum_macos"]} or newer; actual test host
is macOS {record["tested_macos"]}. Older versions and Intel Macs are not claimed
to have been tested. The embedded early-access agreement and original third-party
licenses remain applicable. Optional external scientific tools/weights are separate.

The scientific backend is compiled and accepted before it is embedded in this
installer, preserving its original build/source records. The installer and native
launcher are independently rebuilt and accepted. Eleven-model UI and download
eligibility are checked without downloading tens of GB or claiming real model
inference. A genuinely different native-version upgrade
requires another accepted native version and is not claimed by same-version tests.

DMG SHA-256: `{record["dmg_sha256"]}`
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-dir", type=Path)
    parser.add_argument("--accepted-records", type=Path)
    parser.add_argument("--distribution-receipt", type=Path)
    parser.add_argument("--build-dir", type=Path)
    parser.add_argument("--portal-path", type=Path, default=REPO.parent / "liquid-agent-wiki")
    parser.add_argument("--export-build", type=Path)
    parser.add_argument("--cleanup-build", type=Path)
    parser.add_argument("--abandon-build", type=Path, help="Safely discard owned, unaccepted candidate inputs; never assert acceptance")
    parser.add_argument("--delivery-receipt", type=Path)
    parser.add_argument("--output-dir", type=Path)
    for name in ("native", "installed", "lifecycle", "gui"):
        parser.add_argument("--" + name + "-report", type=Path)
    args = parser.parse_args()
    if sum(bool(value) for value in (args.export_build, args.cleanup_build, args.abandon_build)) > 1:
        parser.error("Choose exactly one of export, accepted cleanup or abandonment.")
    required = () if args.abandon_build else ("delivery_receipt",) if args.cleanup_build else ("native_report", "installed_report", "lifecycle_report", "gui_report") if args.export_build else (
        "public_dir", "accepted_records", "distribution_receipt", "build_dir")
    if any(getattr(args, name) is None for name in required):
        parser.error("Missing required arguments: " + ", ".join(required))
    result = abandon_build(args) if args.abandon_build else cleanup_build(args) if args.cleanup_build else export_candidate(args) if args.export_build else make_candidate(args)
    if result.get("status") == "candidate":
        # The complete record contains large byte/cleanup inventories. Keep
        # stdout useful while preserving that immutable evidence on disk.
        summary = {key: result[key] for key in ("product", "status", "version", "platform", "dmg", "dmg_sha256", "dmg_bytes",
            "native_sha256", "launcher_sha256", "minimum_macos", "tested_macos", "signing", "notarized", "fixed_destination")}
        summary.update(record=str(Path(result["build_dir"]) / "setup-build.json"),
                       installer_entry_count=len(result["installer_inventory"]),
                       disposable_target_count=len(result["cleanup_targets"]))
        result = summary
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

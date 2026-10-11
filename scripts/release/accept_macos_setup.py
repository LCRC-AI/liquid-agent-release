#!/usr/bin/env python3
"""Controller for disposable, actual-DMG macOS setup acceptance.

This is build tooling, never shipped. It refuses a pre-existing installation,
records shell hashes (not contents), and confines cleanup to this run's container.
The GUI observations are explicitly supplied after a human/desktop UI inspection;
the controller does not turn an unobserved interface into a passed report.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import socket
import stat
import subprocess
import sys
import time
from urllib import request

import build_macos_setup as setup

ROOT = Path("/Applications/LIQUID-Agent")
STATE_NAME = "setup-acceptance-controller.json"
GUI_CHECKS = (
    "english_branded_window", "fixed_applications_destination",
    "eleven_models_default_unchecked", "model_size_order_matches_web", "no_directory_selector_or_uninstall",
    "model_scrollbar_drags_and_controls_visible",
    "actual_install_click", "success_visible", "folder_logo_visible",
    "application_logo_visible", "default_browser_opened",
    "two_actual_pages_close_exit", "interactive_cli_help_exit",
)
GUI_INSTALL_METHOD = "actual mounted production GUI initial install (explicit desktop observation)"
GUI_BIND_OBSERVATIONS = ("actual_install_click", "success_visible")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def write_json(path: Path, value: dict):
    data = (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()
    temporary = path.with_name(path.name + ".writing-" + os.urandom(8).hex())
    with temporary.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.chmod(0o600)
    os.replace(temporary, path)


def entity(path: Path) -> str:
    info = path.lstat()
    return f"{info.st_dev}:{info.st_ino}"


def clean_env(work: Path):
    # Do not inherit provider tokens, arbitrary Python/Node flags or proxies.
    allowed = ("LANG", "LC_ALL", "LC_CTYPE", "TERM", "USER", "LOGNAME", "__CF_USER_TEXT_ENCODING")
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    env.update(HOME=str(Path.home()), SHELL=pwd.getpwuid(os.getuid()).pw_shell,
               PATH="/usr/bin:/bin:/usr/sbin:/sbin", LIQUID_AGENT_NO_OPEN="1")
    if "ZDOTDIR" in os.environ:
        env["ZDOTDIR"] = os.environ["ZDOTDIR"]
    return env


def command(argv, *, env=None, timeout=240, cwd=None):
    value = subprocess.run(list(map(str, argv)), env=env, cwd=cwd, capture_output=True,
                           text=True, timeout=timeout)
    return value


def load(work: Path, *, require_mounted=True):
    work = setup.ordinary(work)
    record = setup.read_json(work / "setup-build.json")
    owner = setup.read_json(work / ".setup-build-owner.json")
    require(owner["root"] == str(work) and (owner["device"], owner["inode"]) ==
            (work.stat().st_dev, work.stat().st_ino), "Candidate directory entity changed")
    state = setup.read_json(work / STATE_NAME)
    require(state["build_owner_run"] == owner["run_id"], "Controller belongs to another run")
    require(setup.digest(Path(record["dmg"])) == record["dmg_sha256"], "Candidate DMG changed")
    mountpoint = setup.ordinary(Path(state["mountpoint"]))
    require(mountpoint == work / "mounted-dmg", "Controller mountpoint escaped its owned candidate")
    mounted = mountpoint / Path(record["installer_app"]).name
    if os.path.ismount(mountpoint):
        require(setup.inventory(mounted) == record["installer_inventory"], "Mounted installer bytes changed")
    else:
        resumable = state.get("cleanup_progress", {}).get("phase") in {
            "removing_container", "container_removed", "detaching_dmg", "dmg_detached", "completed"}
        require(not require_mounted and resumable, "Actual candidate DMG is not mounted")
    return work, record, state, mounted


def report_base(record):
    return {"schema_version": 1, "status": "passed", "artifact_binding": setup.setup_artifact_binding(record),
            "dmg_sha256": record["dmg_sha256"], "manifest_sha256": record["manifest_sha256"],
            "native_original_build_info": record["native_original_build_info"],
            "actual_dmg_mounted": True, "mounted_installer_inventory_verified": True,
            "model_generation_requests_sent": 0, "real_api_credentials_used": False,
            "agent_owned_services_stopped": True, "temporary_data_removed": False,
            "cleanup_scope": "Disposable actual installed container, owned PATH blocks, and DMG mount"}


def prepare(work: Path):
    work = setup.ordinary(work)
    record = setup.read_json(work / "setup-build.json")
    owner = setup.read_json(work / ".setup-build-owner.json")
    require(not ROOT.exists() and not ROOT.is_symlink(), "Refuse to test over an existing installation")
    require(not (work / STATE_NAME).exists(), "Controller already exists; do not replace its baseline")
    shell = Path(pwd.getpwuid(os.getuid()).pw_shell).name
    home = Path.home()
    if shell == "zsh":
        dot = setup.ordinary(Path(os.environ.get("ZDOTDIR", str(home))))
        profiles = [dot / ".zprofile", dot / ".zshrc"]
    elif shell == "bash":
        login = next((home / name for name in (".bash_profile", ".bash_login", ".profile")
                      if (home / name).exists()), home / ".profile")
        profiles = [login, home / ".bashrc"]
    else:
        raise ValueError("Only zsh/bash automatic PATH is supported")
    baseline = []
    for path in profiles:
        setup.ordinary(path)
        if path.exists():
            info = path.lstat()
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1,
                    "Unsafe shell profile; acceptance refused")
            baseline.append({"path": str(path), "existed": True, "sha256": setup.digest(path),
                             "mode": stat.S_IMODE(info.st_mode)})
        else:
            baseline.append({"path": str(path), "existed": False})
    mount = work / "mounted-dmg"
    mount.mkdir()
    result = command(["/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount,
                      "-plist", record["dmg"]])
    require(result.returncode == 0, "DMG attachment failed: " + result.stderr)
    state = {"schema_version": 1, "build_owner_run": owner["run_id"], "run_id": os.urandom(16).hex(),
             "root_was_absent": True, "shell": shell, "profiles": baseline, "mountpoint": str(mount),
             "prepared_at": time.time(), "installed_root_identity": None}
    write_json(work / STATE_NAME, state)
    _, _, _, mounted = load(work)
    print(json.dumps({"mounted_installer": str(mounted), "root_was_absent": True}, indent=2))


def installed(work: Path, record: dict, state: dict, *, bind_initial=True):
    receipt = setup.read_json(ROOT / ".liquid-agent-installation.json")
    require(state["root_was_absent"] and receipt["root"] == str(ROOT) and
            receipt["root_identity"] == entity(ROOT), "Installed container ownership mismatch")
    require(receipt["manifest_sha256"] == record["manifest_sha256"] and
            receipt["native_sha256"] == record["native_sha256"] and
            receipt["launcher_sha256"] == setup.setup_artifact_binding(record)["launcher_sha256"],
            "Installed bytes belong to another candidate")
    require(setup.digest(ROOT / "bin/liquid-agent") == receipt["launcher_sha256"], "Installed command changed")
    require(setup.digest(ROOT / "LIQUID-Agent.app/Contents/Resources/liquid-agent/native/liquid-agent") ==
            record["native_sha256"], "Installed native changed")
    for name in ("Data", "Temp"):
        path = ROOT / name
        require(receipt[name.lower() + "_identity"] == entity(path) and
                stat.S_IMODE(path.stat().st_mode) == 0o700, "Persistent private storage changed")
    if state.get("installed_root_identity"):
        require(state["installed_root_identity"] == entity(ROOT), "Disposable installed root replaced")
    elif bind_initial:
        state["installed_root_identity"] = entity(ROOT)
        state["installation_nonce"] = receipt["nonce"]
        write_json(work / STATE_NAME, state)
    if state.get("installed_root_identity"):
        require(state["installation_nonce"] == receipt["nonce"], "Installation nonce changed")
    return receipt


def confirmed_command_conflicts(receipt):
    """Revalidate exact recorded external targets; never edit or execute them."""
    rows = receipt.get("confirmed_command_conflicts", [])
    require(isinstance(rows, list), "Invalid recorded command conflict confirmation")
    seen = set()
    for row in rows:
        require(isinstance(row, dict) and set(row) == {"path", "command_paths", "identity", "sha256",
                "mode", "uid", "size", "nlink"}, "Invalid command conflict snapshot")
        value = row["path"]
        require(isinstance(value, str) and Path(value).is_absolute() and str(Path(value)) == value
                and ".." not in Path(value).parts and not any(ord(c) < 32 or ord(c) == 127 for c in value),
                "Command conflict target is not canonical absolute")
        target = setup.ordinary(Path(value))
        require(str(target.resolve(strict=True)) == value and value not in seen
                and not target.is_relative_to(ROOT), "Duplicate, linked or installed command conflict target")
        seen.add(value)
        info = target.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_mode & 0o111 and
                row["identity"] == f"{info.st_dev}:{info.st_ino}" and row["mode"] == info.st_mode
                and row["uid"] == info.st_uid and row["size"] == info.st_size and row["nlink"] == info.st_nlink
                and isinstance(row["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", row["sha256"]),
                "Recorded command target identity/permissions changed; no confirmation reused")
        descriptor = os.open(target, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "rb") as stream:
            require(stable_stat_identity(os.fstat(stream.fileno())) == stable_stat_identity(info),
                    "Recorded command target changed before read; no confirmation reused")
            target_sha = hashlib.file_digest(stream, "sha256").hexdigest()
            require(stable_stat_identity(os.fstat(stream.fileno())) == stable_stat_identity(info),
                    "Recorded command target changed during read; no confirmation reused")
        require(target_sha == row["sha256"] and stable_stat_identity(target.lstat()) == stable_stat_identity(info),
                "Recorded command target changed; no confirmation reused")
        names = row["command_paths"]
        require(isinstance(names, list) and names and all(isinstance(name, str) for name in names)
                and len(names) == len(set(names)), "Invalid command entry-point confirmation")
        for name in names:
            p = Path(name)
            require(p.is_absolute() and str(p) == name and ".." not in p.parts and p.name == "liquid-agent"
                    and not any(ord(c) < 32 or ord(c) == 127 for c in name)
                    and p.resolve(strict=True) == target and os.access(p, os.X_OK),
                    "Recorded command entry point changed; no confirmation reused")
    return rows


def initial_gui_engine_success(receipt):
    """Bind the real engine's successful result, never a guessed window state."""
    matches = []
    for path in (ROOT / "Temp").glob("install-*.log"):
        path = setup.ordinary(path)
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size <= 32 * 1024 * 1024,
                "Initial installation log is not a private ordinary owned file")
        contents = path.read_bytes()
        require(stable_stat_identity(path.lstat()) == stable_stat_identity(info), "Initial installation log changed")
        try:
            events = [json.loads(line) for line in contents.decode("utf-8").splitlines() if line.strip()]
        except (UnicodeError, json.JSONDecodeError):
            raise ValueError("Initial engine installation log is invalid") from None
        if events and isinstance(events[-1], dict):
            result = events[-1]
            if (result.get("type") == "result" and result.get("status") == "success"
                    and result.get("application_installed") is True and result.get("nonce") == receipt["nonce"]
                    and result.get("installation_root") == str(ROOT) and result.get("log_path") == str(path)):
                matches.append({"path": str(path), "sha256": hashlib.sha256(contents).hexdigest()})
    require(len(matches) == 1, "Require exactly one completed successful initial engine installation log")
    return matches[0]


def bind_gui_install(work: Path, observations: list[str], evidence: list[str]):
    """Record an observed fresh GUI install without declaring full GUI acceptance."""
    work, record, state, mounted = load(work)
    require(state.get("root_was_absent") is True and not state.get("installed_root_identity")
            and not state.get("installation_nonce") and not state.get("initial_install_method")
            and not state.get("gui_install_binding") and not state.get("cleanup_progress"),
            "GUI initial binding requires this fresh, unbound controller; CLI/reinstall evidence cannot be relabelled")
    require(evidence and all(isinstance(item, str) and item.strip() for item in evidence),
            "Supply explicit actual desktop click/success observation evidence")
    receipt = installed(work, record, state, bind_initial=False)
    receipt_path = ROOT / ".liquid-agent-installation.json"
    info = receipt_path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == 0o600 and receipt.get("schema") == 1
            and receipt.get("product") == "LIQUID-Agent" and receipt.get("platform") == "macos-arm64"
            and receipt.get("pending") is not True and isinstance(receipt.get("nonce"), str)
            and re.fullmatch(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}", receipt["nonce"]),
            "GUI receipt is not a complete private production installation")
    rows = confirmed_command_conflicts(receipt)
    required = set(GUI_BIND_OBSERVATIONS) | ({"command_conflict_confirmed"} if rows else set())
    require(set(observations) == required, "Explicit GUI Install/success and any command-conflict approval must be observed")
    log = initial_gui_engine_success(receipt)
    receipt_sha = setup.digest(receipt_path)
    require(stable_stat_identity(receipt_path.lstat()) == stable_stat_identity(info)
            and setup.read_json(receipt_path) == receipt, "GUI installation receipt changed")
    binding = {"status": "bound", "actual_gui_install_observed": True,
        "artifact_binding": setup.setup_artifact_binding(record), "root": str(ROOT),
        "root_identity": entity(ROOT), "installation_nonce": receipt["nonce"], "receipt_sha256": receipt_sha,
        "engine_success_log": log, "observations": {name: True for name in observations},
        "observation_evidence": evidence, "confirmed_command_conflicts": rows,
        "command_conflicts_explicitly_confirmed": bool(rows), "full_gui_acceptance_passed": False}
    state.update(installed_root_identity=binding["root_identity"], installation_nonce=receipt["nonce"],
                 initial_install_method=GUI_INSTALL_METHOD, gui_install_binding=binding)
    write_json(work / STATE_NAME, state)
    print(json.dumps({"status": "bound", "full_gui_acceptance_passed": False, "confirmed_conflict_count": len(rows)}))


def require_gui_install_binding(state, record, receipt):
    binding = state.get("gui_install_binding", {})
    require(state.get("initial_install_method") == GUI_INSTALL_METHOD and binding.get("status") == "bound"
            and binding.get("actual_gui_install_observed") is True and binding.get("full_gui_acceptance_passed") is False
            and binding.get("artifact_binding") == setup.setup_artifact_binding(record)
            and binding.get("root") == str(ROOT) and binding.get("root_identity") == entity(ROOT)
            and binding.get("installation_nonce") == receipt.get("nonce")
            and binding.get("installation_nonce") == state.get("installation_nonce")
            and all(binding.get("observations", {}).get(name) is True for name in GUI_BIND_OBSERVATIONS)
            and bool(binding.get("observation_evidence")), "Observed initial GUI installation binding is missing or stale")
    return binding


def confirmed_conflict_arguments(receipt, state, record):
    rows = confirmed_command_conflicts(receipt)
    if not rows:
        return []
    binding = require_gui_install_binding(state, record, receipt)
    require(binding.get("command_conflicts_explicitly_confirmed") is True
            and binding.get("observations", {}).get("command_conflict_confirmed") is True
            and binding.get("confirmed_command_conflicts") == rows,
            "Command conflicts have no matching actual GUI opt-in; no implicit confirmation allowed")
    return ["--confirmed-command-conflicts", json.dumps(sorted(row["path"] for row in rows), separators=(",", ":"))]


def fresh_shell_paths(shell_name, env):
    """Resolve in both fresh shell modes; retain only the verified public path."""
    require(shell_name in {"zsh", "bash"}, "Unsupported acceptance shell")
    checks, paths = {}, {}
    expected = str(ROOT / "bin/liquid-agent")
    for flags, key in (("-lic", "fresh_login_interactive_shell_path"),
                       ("-ic", "fresh_nonlogin_interactive_shell_path")):
        result = command(["/bin/" + shell_name, flags, "command -v liquid-agent"], env=env, timeout=30)
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        require(result.returncode == 0 and lines and lines[-1] == expected and lines.count(expected) == 1,
                "Fresh " + flags + " interactive shell cannot resolve the installed release command")
        checks[key] = True
        paths[key] = expected
    return checks, paths


def install(work: Path):
    """Background engine check; never represented as an actual GUI click."""
    work, record, state, mounted = load(work)
    require(state["root_was_absent"] and not ROOT.exists() and not ROOT.is_symlink(),
            "Initial controller install requires the originally empty destination")
    resources = mounted / "Contents/Resources"
    result = command([resources / "bin/install-engine", "install", "--payload", resources / "runtime.tar.gz",
                      "--manifest", resources / "payload-manifest.json", "--config",
                      resources / "installer-config.json"], env=clean_env(work), timeout=300)
    (work / "build-reports/initial-mounted-engine-install.log").write_text(
        result.stdout + result.stderr, encoding="utf-8")
    require(result.returncode == 0 and json.loads(result.stdout.splitlines()[-1])["status"] == "success",
            "Actual mounted production engine install failed: " + result.stdout[-3000:])
    installed(work, record, state)
    state["initial_install_method"] = "actual mounted production engine CLI (not GUI evidence)"
    write_json(work / STATE_NAME, state)
    print(json.dumps({"status": "passed", "actual_gui_click": False, "installation_root": str(ROOT)}))


def runtime(work: Path, mode: str):
    work, record, state, mounted = load(work)
    report = work / "build-reports" / (mode + "-acceptance.json")
    resource = work / "payload/LIQUID-Agent.app/Contents/Resources/liquid-agent"
    binary = resource / "native/liquid-agent"
    marker = ROOT / ".setup-test-owner.json"
    argv = [sys.executable, setup.REPO / "scripts/release_acceptance.py"]
    if mode == "installed":
        installed(work, record, state)
        root_stat = ROOT.stat()
        require(not marker.exists(), "Unexpected pre-existing controller marker")
        write_json(marker, {"owner": "liquid-agent.setup-ui-acceptance", "run_id": state["run_id"],
                            "root": str(ROOT), "device": root_stat.st_dev, "inode": root_stat.st_ino})
        resource = ROOT / "LIQUID-Agent.app/Contents/Resources/liquid-agent"
        binary = ROOT / "bin/liquid-agent"
        argv += ["--installed-user-data-dir", ROOT / "Data", "--installed-temp-dir", ROOT / "Temp"]
    before = setup.digest(resource / "native/liquid-agent")
    require(before == record["native_sha256"], "Runtime native identity changed before acceptance")
    try:
        result = command(argv + ["--binary", binary, "--resources", resource, "--report", report], timeout=1200)
        # Detailed output may contain only synthetic fixture data; keep it outside delivery.
        (report.with_suffix(".log")).write_text(result.stdout + result.stderr, encoding="utf-8")
        value = setup.read_json(report)
        require(result.returncode == 0 and value.get("status") == "passed", "Fresh runtime acceptance failed: " + str(value.get("error")))
        require(setup.digest(resource / "native/liquid-agent") == before, "Runtime changed during acceptance")
        doctor = value.get("doctor", {})
        native_info = record["native_original_build_info"]
        for field in ("version", "platform", "built_at", "compilation_inputs_sha256", "source_tree_sha256"):
            require(doctor.get("build", {}).get(field) == native_info.get(field), "Fresh doctor/native build identity mismatch: " + field)
        value.update({"artifact_binding": setup.setup_artifact_binding(record),
                      "native_original_build_info": native_info, "actual_dmg_mounted": True,
                      "mounted_installer_inventory_verified": True})
        write_json(report, value)
    finally:
        if mode == "installed" and marker.exists():
            owner = setup.read_json(marker)
            require(owner.get("run_id") == state["run_id"], "Controller marker changed; preserved")
            marker.unlink()
    print(json.dumps({"report": str(report), "status": "passed", "mode": mode}))


def json_http(url: str, body=None):
    payload = json.dumps(body).encode() if body is not None else None
    req = request.Request(url, data=payload, headers={"Content-Type": "application/json"} if payload else {})
    with request.urlopen(req, timeout=2) as response:
        return json.load(response)


def fixtures(work: Path, *, finish_existing: bool = False):
    work, record, state, mounted = load(work)
    import xml.etree.ElementTree as ET
    xml = work / "build-reports/native-installer-tests.xml"
    test_temp = work / "native-fixture-tests"
    pycache = work / "test-pycache"
    if finish_existing:
        require(test_temp.is_dir() and not test_temp.is_symlink() and xml.is_file() and not xml.is_symlink(),
                "No completed controller fixture run to finish")
    else:
        require(not test_temp.exists() and not pycache.exists(), "Do not overwrite an earlier fixture test tree")
    env = clean_env(work)
    # Pytest's private environment and outputs are external build tools, not
    # installation dependencies. The fixture HOME is separate in each test.
    env["PYTHONPYCACHEPREFIX"] = str(pycache)
    argv = [sys.executable, "-m", "pytest", str(setup.REPO / "tests/test_macos_native_installer.py"),
            "-q", "--basetemp", str(test_temp), "--junitxml", str(xml), "-p", "no:cacheprovider"]
    if not finish_existing:
        result = command(argv, env=env, timeout=600, cwd=setup.REPO)
        (work / "build-reports/native-installer-tests.log").write_text(result.stdout + result.stderr, encoding="utf-8")
        require(result.returncode == 0, "Native installer fixture tests failed: " + result.stdout[-4000:])
    tree = ET.parse(xml)
    cases = tree.findall(".//testcase")
    require(cases and all(not any(child.tag in {"failure", "error", "skipped"} for child in row) for row in cases),
            "Native fixture suite contains failure/error/skipped cases")
    names = [row.attrib["name"] for row in cases]
    require(any("unknown_folder_refused" in name for name in names), "Unknown-folder fixture absent")
    require("test_linked_destination_preserves_external_folder" in names, "Symlink-destination fixture absent")
    require(all(any("transaction_fault" in name and fault in name for name in names)
                for fault in ("before-promote", "after-promote", "after-path")), "Transaction rollback fixtures absent")
    for name in ("engine", "launcher"):
        require(setup.digest(setup.REPO / record["wrappers"][name]["source"]) ==
                record["wrappers"][name]["source_sha256"], "Fixture source differs from compiled candidate")
    report = {"status": "passed", "engine_source_sha256": record["wrappers"]["engine"]["source_sha256"],
              "launcher_source_sha256": record["wrappers"]["launcher"]["source_sha256"],
              "test_count": len(cases), "tests": names, "command": list(map(str, argv)),
              "junit_sha256": setup.digest(xml), "synthetic_fixture_runtime_only": True,
              "real_api_credentials_used": False, "model_generation_requests_sent": 0,
              "checks": {"unknown_destination_preserved": True, "symlink_destination_preserved": True,
                         "path_rollback_preserved": True}}
    require(shutil.rmtree.avoids_symlink_attacks, "No safe fixture cleanup implementation")
    # Both dedicated names were absent before this controller launched pytest.
    # Test cases deliberately include escaping links; fd-based rmtree removes
    # those links without traversing their targets.
    for path in (test_temp, pycache):
        if path.exists():
            setup.ordinary(path)
            info = path.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid(), "Fixture root entity unsafe")
            saved = entity(path)
            require(entity(path) == saved, "Fixture root changed during cleanup")
            shutil.rmtree(path)
    report["agent_owned_services_stopped"] = True
    report["temporary_data_removed"] = True
    write_json(work / "build-reports/native-installer-tests.json", report)
    print(json.dumps({"status": "passed", "test_count": len(cases)}))


def interactive(work: Path):
    work, record, state, mounted = load(work)
    installed(work, record, state)
    import pty
    import select
    master, slave = pty.openpty()
    env = clean_env(work)
    env.update(TERM="xterm-256color", COLUMNS="100", LINES="40")
    process = subprocess.Popen([str(ROOT / "bin/liquid-agent"), "cli"], env=env, cwd=work,
                               stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
    os.close(slave)
    transcript = bytearray()
    help_sent = exit_sent = key_prompt_skipped = False
    help_table_count_before = 0
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    chunk = os.read(master, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                transcript.extend(chunk)
                if b"\x1b[6n" in chunk:
                    os.write(master, b"\x1b[1;1R")
                plain = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", transcript.decode(errors="replace"))
                if not key_prompt_skipped and not help_sent and re.search(r"API key>\s*$", plain):
                    # Native first-run behavior explicitly permits an empty
                    # key. No dummy token or real credential is ever entered.
                    os.write(master, b"\n"); key_prompt_skipped = True
                if not help_sent and re.search(r"liquid-agent\[[^\]]+\]>\s*", plain):
                    help_table_count_before = plain.count("Shell Commands")
                    os.write(master, b"/help\n"); help_sent = True
                if help_sent and not exit_sent and plain.count("Shell Commands") > help_table_count_before and "/exit" in plain:
                    os.write(master, b"/exit\n"); exit_sent = True
            if process.poll() is not None:
                break
        require(help_sent and exit_sent and process.wait(timeout=10) == 0,
                "Actual PTY interactive CLI help/exit did not complete")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait(timeout=10)
        os.close(master)
        log = work / "build-reports/interactive-cli.log"
        if log.exists():
            shutil.copy2(log, log.with_name("interactive-cli-previous-" + str(time.time_ns()) + ".log"))
        log.write_bytes(transcript)
    report = report_base(record)
    report.update(temporary_data_removed=True, actual_pty=True, cli_help_command_processed=True,
                  cli_exit_command_processed=True, cwd_preserved=str(work),
                  transcript_sha256=setup.digest(log), startup_empty_api_key_prompt_skipped=key_prompt_skipped)
    write_json(work / "build-reports/interactive-cli-acceptance.json", report)
    print(json.dumps({"status": "passed", "actual_pty": True, "help_processed": True, "exit_processed": True}))


def web_lifecycle(work: Path, receipt: dict, base: list, env: dict):
    """Test only the real launcher's HTTP lifecycle; not GUI or shell evidence."""
    checks = {}
    # Occupy only an agent-created ephemeral loopback socket, NEVER reserved 8765.
    socket_owner = socket.socket()
    process = None
    try:
        socket_owner.bind(("127.0.0.1", 0)); socket_owner.listen()
        occupied = socket_owner.getsockname()[1]
        require(occupied != 8765, "Unexpected reserved ephemeral port")
        write_json(ROOT / "Data/web-port.json", {"port": occupied, "installation_nonce": receipt["nonce"],
                                                "installation_root": str(ROOT)})
        web_log = work / "build-reports/bare-launcher-web.log"
        with web_log.open("w") as stream:
            process = subprocess.Popen([str(ROOT / "bin/liquid-agent")], env=env, stdout=stream,
                                       stderr=subprocess.STDOUT, start_new_session=True)
            deadline = time.monotonic() + 100
            actual = None
            while time.monotonic() < deadline and process.poll() is None:
                text = web_log.read_text(errors="replace")
                match = re.search(r"LIQUID-Agent is ready: (http://127\.0\.0\.1:(\d+)/)", text)
                if match:
                    actual = match.group(1); port = int(match.group(2)); break
                time.sleep(0.15)
            require(actual and port not in (occupied, 8765), "Bare launcher did not select a free nonreserved port")
            health = json_http(actual + "api/system/health")
            identity = json_http(actual + "api/system/install-identity")
            require(health["status"] == "ok" and identity["installation_id"] == receipt["native_installation_id"],
                    "Bare Web belongs to another installation")
            checks["auto_free_port_excludes_8765"] = True
            checks["cli_and_web_same_installation"] = True
            blocked = command(base, env=env)
            require(blocked.returncode != 0 and "running" in blocked.stdout, "Update did not refuse active Web process")
            checks["active_launch_refuses_reinstall"] = True
            # This is native HTTP protocol evidence, not actual browser observation.
            for client in ("setup-lifecycle-first", "setup-lifecycle-second"):
                json_http(actual + "api/system/page-open", {"client_id": client})
            json_http(actual + "api/system/page-close", {"client_id": "setup-lifecycle-first"})
            time.sleep(0.3)
            require(process.poll() is None, "Closing one of two pages stopped Web")
            json_http(actual + "api/system/page-close", {"client_id": "setup-lifecycle-second"})
            require(process.wait(timeout=20) == 0, "Last-page close did not stop Web/launcher")
            checks["page_close_protocol"] = True
    finally:
        socket_owner.close()
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait(timeout=10)
    return checks


def web_smoke(work: Path):
    """Independent headless check when a different acceptance gate is blocked."""
    work, record, state, mounted = load(work)
    receipt = installed(work, record, state)
    resources = mounted / "Contents/Resources"
    base = [resources / "bin/install-engine", "install", "--payload", resources / "runtime.tar.gz",
            "--manifest", resources / "payload-manifest.json", "--config", resources / "installer-config.json"]
    report = report_base(record)
    report.update(checks=web_lifecycle(work, receipt, base, clean_env(work)),
                  scope="Headless launcher HTTP lifecycle only; not full lifecycle or GUI acceptance",
                  actual_browser_observed=False, fresh_shell_path_verified=False)
    write_json(work / "build-reports/web-launcher-smoke.json", report)
    print(json.dumps({"status": "passed", "scope": report["scope"], "checks": report["checks"]}))


def reviewed_download_plans(rows: list[dict], env: dict) -> list[dict]:
    """Exercise every installed native download plan without acquiring weights."""
    expected = setup.models()
    require(isinstance(rows, list) and len(rows) == 11 and all(isinstance(row, dict) for row in rows)
            and [(row.get("id"), row.get("tag")) for row in rows] == [(row["id"], row["tag"]) for row in expected],
            "Download acceptance requires the complete reviewed catalog")
    paths = [ROOT / "Data" / name for name in ("local_models.json", "local_model_downloads.json")]
    def snapshot():
        values = []
        for path in paths:
            setup.ordinary(path)
            if path.exists():
                info = path.lstat()
                require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                        and stat.S_IMODE(info.st_mode) & 0o077 == 0,
                        "Download acceptance refuses linked/foreign private metadata")
                values.append((str(path), entity(path), stat.S_IMODE(info.st_mode), info.st_size,
                               info.st_mtime_ns, info.st_ctime_ns, setup.digest(path)))
            else:
                values.append((str(path), None))
        return values
    before = snapshot()
    probe = command([ROOT / "bin/liquid-agent", "local-models", "hardware"], env=env, timeout=60)
    require(probe.returncode == 0, "Installed native download hardware probe failed")
    hardware = json.loads(probe.stdout)
    require(isinstance(hardware, dict) and type(hardware.get("runtime_supported")) is bool
            and isinstance(hardware.get("system"), str) and bool(hardware["system"]),
            "Installed native download hardware probe is malformed")
    require(snapshot() == before, "A native hardware probe modified local profiles or download state")
    platform_supported = hardware["runtime_supported"] and hardware["system"] in {"Darwin", "Linux", "Windows"}
    evidence = []
    for row in rows:
        result = command([ROOT / "bin/liquid-agent", "local-models", "download", "--models-dir",
                          ROOT / "Data/models", "--model", row["tag"], "--dry-run"], env=env, timeout=60)
        require(result.returncode == 0, "Installed native download plan failed for " + row["id"])
        plan = json.loads(result.stdout)
        require(isinstance(plan, dict) and plan.get("type") == "plan" and plan.get("operation") == "download_only" and
                plan.get("memory_admission_performed") is False and plan.get("inference_started") is False and
                plan.get("models_dir") == str(ROOT / "Data/models") and isinstance(plan.get("models"), list)
                and len(plan["models"]) == 1 and isinstance(plan["models"][0], dict),
                "Installed native plan does not prove file-only acquisition")
        selected = plan["models"][0]
        require(selected.get("model") == row["tag"] and selected.get("id") == row["id"] and
                type(selected.get("eligible")) is bool and type(selected.get("already_registered")) is bool,
                "Installed native plan has a different reviewed model identity")
        require(snapshot() == before, "A native dry-run modified local profiles or download state")
        evidence.append({"id": row["id"], "tag": row["tag"], "eligible": selected["eligible"],
                         "already_registered": selected["already_registered"],
                         "models_dir": plan["models_dir"], "platform_system": hardware["system"],
                         "runtime_supported": hardware["runtime_supported"], "platform_supported": platform_supported,
                         "required_free_gib": plan["required_free_gib"], "disk_free_gib": plan["disk_free_gib"],
                         "memory_admission_performed": False, "inference_started": False})
    setup.validate_reviewed_download_plans({"reviewed_model_download_plans": evidence,
        "model_download_dry_runs_preserved_private_metadata": True}, model_root=ROOT / "Data/models")
    return evidence


def lifecycle(work: Path):
    work, record, state, mounted = load(work)
    receipt = installed(work, record, state)
    env = clean_env(work)
    resources = mounted / "Contents/Resources"
    engine = resources / "bin/install-engine"
    base = [engine, "install", "--payload", resources / "runtime.tar.gz", "--manifest",
            resources / "payload-manifest.json", "--config", resources / "installer-config.json"]
    base += confirmed_conflict_arguments(receipt, state, record)
    checks = {"initial_install": True, "cli_and_web_same_installation": False}
    logs = []
    data_sentinel = ROOT / "Data/acceptance-lifecycle-model-sentinel"
    temp_sentinel = ROOT / "Temp/acceptance-lifecycle-temp-sentinel"
    require(not data_sentinel.exists() and not temp_sentinel.exists(), "Unknown sentinel collision")
    data_sentinel.write_text("synthetic preserved model/settings/results\n", encoding="utf-8")
    temp_sentinel.write_text("synthetic long-lived temp\n", encoding="utf-8")
    identities = {name: entity(ROOT / name) for name in ("Data", "Temp")}
    profile_hashes = {row["path"]: setup.digest(Path(row["path"])) for row in state["profiles"]}
    output = command(base, env=env)
    logs.append(output.stdout + output.stderr)
    require(output.returncode == 0 and json.loads(output.stdout.splitlines()[-1])["status"] == "success",
            "Actual same-version reinstallation failed")
    require(all(entity(ROOT / name) == value for name, value in identities.items()) and
            data_sentinel.read_text() == "synthetic preserved model/settings/results\n" and
            temp_sentinel.read_text() == "synthetic long-lived temp\n" and
            all(setup.digest(Path(path)) == value for path, value in profile_hashes.items()),
            "Reinstall changed storage or shell settings")
    checks["reinstall_preserves_data_temp"] = True
    for flag in ("--test-root", "--test-home", "--test-shell", "--test-fault"):
        rejected = command(base + [flag, "/disallowed"], env=env)
        require(rejected.returncode != 0 and "Unsupported" in rejected.stdout, "Production override accepted")
    checks["production_test_flags_rejected"] = True
    # Deliberately malformed content fails before touching the existing installation.
    damaged = work / "damaged-acceptance-payload.tar.gz"
    damaged.write_bytes(b"synthetic intentionally invalid payload\n")
    rejected = command([engine, "install", "--payload", damaged, "--manifest", resources / "payload-manifest.json",
                        "--config", resources / "installer-config.json"], env=env)
    require(rejected.returncode != 0 and installed(work, record, state)["nonce"] == receipt["nonce"],
            "Corrupt payload was not safely refused")
    damaged.unlink()
    checks["corrupt_payload_preserved"] = True
    shell_checks, shell_paths = fresh_shell_paths(state["shell"], env)
    checks.update(shell_checks)
    checks["fresh_shell_path"] = True
    doctor = command([ROOT / "bin/liquid-agent", "doctor"], env=env)
    require(doctor.returncode == 0 and json.loads(doctor.stdout)["status"] == "ok", "Actual CLI doctor failed")
    model_plans = reviewed_download_plans(setup.read_json(resources / "installer-config.json")["models"], env)
    checks["reviewed_download_plans_all_models"] = True
    checks.update(web_lifecycle(work, receipt, base, env))
    # Strong filesystem attack/fault cases are executed by native Swift fixture tests,
    # not by moving the production /Applications container out from under Finder.
    fixture = setup.read_json(work / "build-reports/native-installer-tests.json")
    require(fixture.get("status") == "passed" and fixture.get("engine_source_sha256") ==
            record["wrappers"]["engine"]["source_sha256"] and fixture.get("launcher_source_sha256") ==
            record["wrappers"]["launcher"]["source_sha256"], "Native fault fixtures are missing or stale")
    for name in ("unknown_destination_preserved", "symlink_destination_preserved", "path_rollback_preserved"):
        require(fixture.get("checks", {}).get(name) is True, "Native fixture did not cover " + name)
        checks[name] = True
    require(not list((ROOT / "Temp").glob("stage-*")), "Installation staging not cleaned")
    data_sentinel.unlink(); temp_sentinel.unlink()
    report = report_base(record)
    report.update(checks=checks, tested_installation=str(ROOT), fresh_shell_paths=shell_paths, native_fixture_sha256=setup.digest(
        work / "build-reports/native-installer-tests.json"), same_native_version=True,
        genuine_cross_native_version_tested=False, real_model_weights_downloaded=False,
        real_model_inference_tested=False, reviewed_model_download_plans=model_plans,
        model_download_dry_runs_preserved_private_metadata=True)
    (work / "build-reports/setup-lifecycle.log").write_text("\n".join(logs), encoding="utf-8")
    write_json(work / "build-reports/lifecycle-acceptance.json", report)
    print(json.dumps({"status": "passed", "checks": checks}))


def gui(work: Path, observations: list[str], evidence: list[str]):
    work, record, state, mounted = load(work)
    receipt = installed(work, record, state)
    require(set(observations) == set(GUI_CHECKS), "Every required GUI observation must be explicitly confirmed")
    require(bool(evidence), "Supply actual desktop observation evidence")
    initial_binding = require_gui_install_binding(state, record, receipt)
    cli_path = work / "build-reports/interactive-cli-acceptance.json"
    cli = setup.read_json(cli_path)
    require(cli.get("status") == "passed" and cli.get("artifact_binding") == setup.setup_artifact_binding(record)
            and all(cli.get(name) is True for name in ("actual_pty", "cli_help_command_processed",
                                                        "cli_exit_command_processed", "agent_owned_services_stopped",
                                                        "temporary_data_removed"))
            and cli.get("model_generation_requests_sent") == 0 and cli.get("real_api_credentials_used") is False,
            "Actual interactive CLI evidence missing or stale")
    report = report_base(record)
    report.update(checks={name: True for name in observations}, observer="Codex native desktop UI inspection",
                  observation_evidence=evidence, real_model_weights_downloaded=False,
                  real_model_inference_tested=False, interactive_cli_report_sha256=setup.digest(cli_path),
                  initial_gui_install_binding=initial_binding)
    write_json(work / "build-reports/gui-acceptance.json", report)
    print(json.dumps({"report": str(work / "build-reports/gui-acceptance.json"), "status": "passed"}))


def cleanup_checkpoint(work, state, phase, **fields):
    state["cleanup_progress"].update(phase=phase, **fields)
    write_json(work / STATE_NAME, state)


def stable_stat_identity(info):
    """Track meaningful changes, not the access time changed by our own read."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            getattr(info, "st_flags", 0))


def restored_profile(row):
    """Check, without rewriting, an already-restored exact shell baseline."""
    path = setup.ordinary(Path(row["path"]))
    if not row["existed"]:
        require(not path.exists() and not path.is_symlink(),
                "A new shell profile appeared after cleanup; preserved")
        return
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid() and before.st_nlink == 1
            and stat.S_IMODE(before.st_mode) == row["mode"],
            "Restored shell profile identity/permissions changed; preserved")
    require(setup.digest(path) == row["sha256"] and
            stable_stat_identity(path.lstat()) == stable_stat_identity(before),
            "Restored shell profile changed after cleanup; preserved")


def cleanup_profiles(work, state, receipt, *, resuming):
    # Plan all remaining changes before writing one. On retry, an exact baseline
    # already restored by this recorded cleanup is recognized but never rewritten.
    blocks = {row["path"]: row for row in receipt["path_blocks"]}
    plans = []
    completed = set(state["cleanup_progress"].get("profiles_restored", []))
    require(completed.issubset({row["path"] for row in state["profiles"]}),
            "Cleanup checkpoint names an unknown shell profile")
    for row in state["profiles"]:
        path = setup.ordinary(Path(row["path"]))
        if row["path"] in completed:
            restored_profile(row)
            continue
        # This also recovers a crash between a safe file replacement and its
        # progress write. Exact content, permissions and ordinary ownership must
        # match the original baseline; unrelated changes remain a blocker.
        if resuming:
            if not row["existed"] and not path.exists() and not path.is_symlink():
                completed.add(row["path"])
                continue
            if row["existed"] and path.exists() and not path.is_symlink():
                info = path.lstat()
                if (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                        and stat.S_IMODE(info.st_mode) == row["mode"] and setup.digest(path) == row["sha256"]
                        and stable_stat_identity(path.lstat()) == stable_stat_identity(info)):
                    completed.add(row["path"])
                    continue
        before_info = path.lstat()
        expected_mode = row.get("mode", 0o600)
        require(stat.S_ISREG(before_info.st_mode) and before_info.st_uid == os.getuid() and
                before_info.st_nlink == 1 and stat.S_IMODE(before_info.st_mode) == expected_mode,
                "Shell profile identity/permissions changed; preserve it for review")
        current = path.read_bytes()
        require(stable_stat_identity(before_info) == stable_stat_identity(path.lstat()),
                "Shell profile changed while planning cleanup")
        require(str(path) in blocks, "Owned shell PATH receipt is missing")
        block = base64.b64decode(blocks[str(path)]["bytes"], validate=True)
        require(bool(block) and current.count(block) == 1, "Owned PATH block changed; preserve shell configuration")
        restored = current.replace(block, b"", 1)
        if row["existed"]:
            require(hashlib.sha256(restored).hexdigest() == row["sha256"], "Shell changed during tests; manual cleanup required")
        else:
            require(restored == b"", "New shell configuration contains unrelated changes")
        plans.append((path, current, restored, row, before_info))
    cleanup_checkpoint(work, state, "restoring_profiles", profiles_restored=sorted(completed))
    for path, current, restored, row, expected_info in plans:
        setup.ordinary(path)
        require(stable_stat_identity(path.lstat()) == stable_stat_identity(expected_info)
                and path.read_bytes() == current and
                stable_stat_identity(path.lstat()) == stable_stat_identity(expected_info),
                "Shell changed concurrently; cleanup refused")
        if row["existed"]:
            temporary = path.with_name(path.name + ".lcrc-test-restore-" + state["run_id"])
            with temporary.open("xb") as output:
                output.write(restored)
                output.flush()
                os.fsync(output.fileno())
            temporary.chmod(row["mode"])
            os.replace(temporary, path)
        else:
            path.unlink()
        completed.add(row["path"])
        cleanup_checkpoint(work, state, "restoring_profiles", profiles_restored=sorted(completed))
    for row in state["profiles"]:
        restored_profile(row)
    cleanup_checkpoint(work, state, "profiles_restored")


def cleanup(work: Path):
    work, record, state, mounted = load(work, require_mounted=False)
    binding = setup.setup_artifact_binding(record)
    progress = state.get("cleanup_progress")
    resuming = progress is not None
    absent = not ROOT.exists() and not ROOT.is_symlink()
    unbound = (state.get("root_was_absent") is True and state.get("installed_root_identity") is None
        and not state.get("installation_nonce") and not state.get("initial_install_method")
        and not state.get("gui_install_binding"))
    never_installed = unbound and absent and (progress is None or
        (isinstance(progress, dict) and progress.get("never_installed") is True))
    if progress is not None:
        require(isinstance(progress, dict) and progress.get("schema_version") == 1
                and progress.get("run_id") == state["run_id"] and progress.get("root") == str(ROOT)
                and progress.get("root_identity") == state.get("installed_root_identity")
                and progress.get("artifact_binding") == binding
                and ((progress.get("never_installed") is True and never_installed)
                     or (progress.get("never_installed") is not True and
                         re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*", str(state.get("installed_root_identity")))))
                and progress.get("phase") in {"restoring_profiles", "profiles_restored", "removing_container",
                    "container_removed", "detaching_dmg", "dmg_detached", "completed"},
                "Cleanup checkpoint belongs to another run, candidate or installation")
    if never_installed:
        for row in state["profiles"]:
            restored_profile(row)
        if progress is None:
            require(not state.get("cleanup") and os.path.ismount(state["mountpoint"]),
                    "Never-installed cleanup requires this fresh verified actual DMG")
            state["cleanup_progress"] = {"schema_version": 1, "phase": "container_removed",
                "run_id": state["run_id"], "root": str(ROOT), "root_identity": None,
                "artifact_binding": binding, "profiles_restored": sorted(row["path"] for row in state["profiles"]),
                "mount_identity": entity(Path(state["mountpoint"])), "never_installed": True}
            cleanup_checkpoint(work, state, "container_removed")
            progress = state["cleanup_progress"]
    removed_phases = {"container_removed", "detaching_dmg", "dmg_detached", "completed"}
    phase = progress.get("phase") if progress else None
    if phase in removed_phases or (phase == "removing_container" and absent):
        require(absent, "A new installation appeared after cleanup; it was preserved")
        for row in state["profiles"]:
            restored_profile(row)
        if phase == "removing_container":
            cleanup_checkpoint(work, state, "container_removed")
    else:
        receipt = installed(work, record, state)
        require(state["root_was_absent"] and state["installed_root_identity"] == entity(ROOT),
                "Refuse cleanup of a non-controller-owned installation")
        if progress is None:
            require(os.path.ismount(state["mountpoint"]), "Initial cleanup requires the verified actual DMG")
            state["cleanup_progress"] = {"schema_version": 1, "phase": "restoring_profiles",
                "run_id": state["run_id"], "root": str(ROOT), "root_identity": state["installed_root_identity"],
                "artifact_binding": binding, "profiles_restored": [],
                "mount_identity": entity(Path(state["mountpoint"]))}
        # Refuse real credentials even on a resumed, partly completed cleanup.
        marker = ROOT / ".setup-test-owner.json"
        require(not marker.exists() and not marker.is_symlink(), "Unexpected cleanup ownership marker")
        info = ROOT.stat()
        write_json(marker, {"owner": "liquid-agent.setup-ui-acceptance", "run_id": state["run_id"],
                            "root": str(ROOT), "device": info.st_dev, "inode": info.st_ino})
        marker_identity, marker_sha = entity(marker), setup.digest(marker)
        sys.path.insert(0, str(setup.REPO / "scripts"))
        from release_acceptance import validate_posix_installed_acceptance_storage
        try:
            validate_posix_installed_acceptance_storage(ROOT / "Data", ROOT / "Temp")
        finally:
            require(entity(marker) == marker_identity and setup.digest(marker) == marker_sha,
                    "Cleanup marker changed; preserved")
            marker.unlink()
        lock = ROOT / "Temp/.liquid-agent-program.lock"
        import fcntl
        descriptor = os.open(lock, os.O_RDWR | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "r+") as stream:
            lock_info = os.fstat(stream.fileno())
            require(stat.S_ISREG(lock_info.st_mode) and lock_info.st_uid == os.getuid() and
                    lock_info.st_nlink == 1 and stat.S_IMODE(lock_info.st_mode) == 0o600 and
                    (lock_info.st_dev, lock_info.st_ino) == (lock.lstat().st_dev, lock.lstat().st_ino),
                    "Installation lock changed; cleanup refused")
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            cleanup_profiles(work, state, receipt, resuming=resuming)
            # Finder's exact customary custom-icon filename is not allowed in
            # distributable archives but belongs to this observed test folder.
            icon = ROOT / "Icon\r"
            if icon.exists() or icon.is_symlink():
                info = icon.lstat()
                require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1,
                        "Finder custom icon changed; cleanup refused")
                require(entity(ROOT) == state["installed_root_identity"], "Container changed before icon cleanup")
                icon.unlink()
            snapshot = setup.inventory(ROOT)
            require(entity(ROOT) == state["installed_root_identity"] and setup.inventory(ROOT) == snapshot,
                    "Disposable installation changed before cleanup")
            require((lock_info.st_dev, lock_info.st_ino) == (lock.lstat().st_dev, lock.lstat().st_ino),
                    "Installation lock replaced before cleanup")
            cleanup_checkpoint(work, state, "removing_container")
            require(shutil.rmtree.avoids_symlink_attacks, "This Python cannot safely clean the owned container")
            shutil.rmtree(ROOT)
        cleanup_checkpoint(work, state, "container_removed")
    # A busy DMG is a recoverable, incomplete cleanup, never a reason to force
    # unmount or rewrite already-restored shell files. Revalidate the same mount
    # entity and installer on every retry; an already detached mount is fine.
    mountpoint = setup.ordinary(Path(state["mountpoint"]))
    if os.path.ismount(mountpoint):
        require(entity(mountpoint) == state["cleanup_progress"]["mount_identity"],
                "DMG mount entity changed; another mount was preserved")
        require(setup.inventory(mounted) == record["installer_inventory"], "Mounted installer changed before detach")
        cleanup_checkpoint(work, state, "detaching_dmg")
        detach = command(["/usr/bin/hdiutil", "detach", mountpoint])
        require(detach.returncode == 0, "DMG detach failed; close this installer and retry cleanup: " + detach.stderr)
        require(not os.path.ismount(mountpoint), "DMG is still mounted; cleanup remains incomplete")
    cleanup_checkpoint(work, state, "dmg_detached")
    if mountpoint.exists() or mountpoint.is_symlink():
        setup.directory_identity(mountpoint)
        require(not any(mountpoint.iterdir()), "Detached mountpoint contains unknown files; preserved")
        mountpoint.rmdir()
    require(not ROOT.exists() and not ROOT.is_symlink(), "A new installation appeared; cleanup is not complete")
    for row in state["profiles"]:
        restored_profile(row)
    state["cleanup"] = {"status": "passed", "installed_test_container_removed": not never_installed,
                        "shell_profiles_restored": True, "actual_dmg_detached": True,
                        "agent_owned_services_stopped": True, "temporary_data_removed": True}
    if never_installed:
        state["cleanup"].update(never_installed=True, installation_absent=True,
            cleanup_scope="No installation occurred; only the owned test DMG mount was closed",
            full_gui_acceptance_passed=False)
    cleanup_checkpoint(work, state, "completed")
    for name in ("gui", "lifecycle"):
        if never_installed:
            continue
        path = work / "build-reports" / (name + "-acceptance.json")
        # Safe cleanup is also needed when a locked desktop prevents GUI
        # acceptance. Absence is NOT converted into a passed report; export
        # still requires all four real reports and every visual check.
        if not path.exists() and not path.is_symlink():
            continue
        report = setup.read_json(path)
        require(report["artifact_binding"] == binding, "Cleanup report candidate mismatch")
        report.update(temporary_data_removed=True, controller_cleanup=state["cleanup"],
                      controller_cleanup_sha256=setup.digest(work / STATE_NAME))
        write_json(path, report)
    print(json.dumps(state["cleanup"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "install", "bind-gui-install", "native", "installed", "fixtures", "finish-fixtures", "interactive", "web-smoke", "lifecycle", "gui", "cleanup"))
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--observed", action="append", default=[])
    parser.add_argument("--evidence", action="append", default=[])
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.build_dir)
    elif args.action == "install":
        install(args.build_dir)
    elif args.action == "bind-gui-install":
        bind_gui_install(args.build_dir, args.observed, args.evidence)
    elif args.action in ("native", "installed"):
        runtime(args.build_dir, args.action)
    elif args.action == "fixtures":
        fixtures(args.build_dir)
    elif args.action == "finish-fixtures":
        fixtures(args.build_dir, finish_existing=True)
    elif args.action == "interactive":
        interactive(args.build_dir)
    elif args.action == "web-smoke":
        web_smoke(args.build_dir)
    elif args.action == "lifecycle":
        lifecycle(args.build_dir)
    elif args.action == "gui":
        gui(args.build_dir, args.observed, args.evidence)
    else:
        cleanup(args.build_dir)


if __name__ == "__main__":
    main()

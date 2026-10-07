#!/usr/bin/env python3
"""Exercise a built release without importing its development Python package.

All data is synthetic and disposable. The application and its public Codex
runtime run with a restricted PATH, isolated settings, no real API credentials,
and no model generation requests. Port 8765 is never used.
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import plistlib
import queue
import random
import re
import secrets
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from urllib import error, parse, request


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def free_port():
    while True:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            selected = sock.getsockname()[1]
        if selected != 8765:
            return selected


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def windows_system_tools(environment):
    root_value = environment.get("SYSTEMROOT") or environment.get("WINDIR")
    require(root_value, "Windows SystemRoot is unavailable")
    root = Path(root_value)
    require(root.is_absolute(), "Windows SystemRoot is not absolute")
    system = root / "System32"
    powershell = system / "WindowsPowerShell/v1.0"
    for executable in (system / "cmd.exe", system / "taskkill.exe", powershell / "powershell.exe"):
        require(executable.is_file(), f"Required Windows OS executable is unavailable: {executable}")
    return root, system, powershell


def stop_process(process):
    if process is None or process.poll() is not None:
        return
    try:
        if os.name == "nt":
            # A .cmd launcher owns a PowerShell/native child tree. Terminating
            # only cmd.exe would leave the acceptance service alive.
            _, system, _ = windows_system_tools(os.environ)
            subprocess.run([str(system / "taskkill.exe"), "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
        else:
            os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=10)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        if process.poll() is None:
            if os.name == "nt":
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=10)


def clean_environment(task_root, resources, *, windows=None):
    windows = os.name == "nt" if windows is None else windows
    # Inherit platform essentials only. In particular, never inherit API keys,
    # Python paths, source-worktree settings or the owner's Codex home.
    env = {(key.upper() if windows else key): value for key, value in os.environ.items() if key.upper() in {
        "HOME", "USER", "USERPROFILE", "LANG", "LC_ALL", "SYSTEMROOT", "WINDIR", "COMSPEC",
        "SSL_CERT_FILE", "SSL_CERT_DIR",
    }}
    if windows:
        # Keep complete OS runtime directories. Copying one PowerShell exe is
        # not sufficient, and ordinary Windows users lack symlink privileges.
        root, system, powershell = windows_system_tools(env)
        path_directories = (system, powershell)
        restricted_path = ";".join(str(path) for path in path_directories)
        env.update(SYSTEMROOT=str(root), WINDIR=str(root), COMSPEC=str(system / "cmd.exe"),
                   PATHEXT=".COM;.EXE;.BAT;.CMD",
                   APPDATA=str(task_root / "windows-roaming"), LOCALAPPDATA=str(task_root / "windows-local"))
    else:
        system_bin = task_root / "system-bin"
        system_bin.mkdir()
        # A few OS tools remain available; Python, Node, npm and conda do not.
        for name in ("sh", "bash", "zsh", "dirname", "cat", "sleep", "open", "uname", "sw_vers", "sysctl", "ps", "kill", "lsof", "env", "which"):
            source = shutil.which(name, path=os.defpath)
            if source:
                (system_bin / name).symlink_to(source)
        path_directories = (system_bin,)
        restricted_path = str(system_bin)
    env.update(
        PATH=restricted_path, TMPDIR=str(task_root), TEMP=str(task_root), TMP=str(task_root),
        LIQUID_AGENT_RESOURCE_ROOT=str(resources), LIQUID_AGENT_PACKAGED_ROOT=str(resources),
        LIQUID_AGENT_USER_DATA_DIR=str(task_root / "user-data"),
        LIQUIDBIOPSY_CONFIG_DIR=str(task_root / "user-data"),
        LIQUID_AGENT_USER_MEMORY_ROOT=str(task_root / "user-data/memory"),
        LIQUID_BIOPSY_SKILLS_ROOT=str(task_root / "user-data/skills"),
        LIQUID_BIOPSY_DATA_ROOT=str(task_root / "datasets"),
        LIQUID_AGENT_EXIT_ON_PAGE_CLOSE="0", LIQUIDBIOPSY_LLM_PROVIDER="none",
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
        DO_NOT_TRACK="1", MPLBACKEND="Agg", CODEX_HOME=str(task_root / "codex-private"),
        MPLCONFIGDIR=str(task_root / "matplotlib-cache"),
        XDG_CACHE_HOME=str(task_root / "cache"), JOBLIB_TEMP_FOLDER=str(task_root / "joblib-cache"),
        PYTHONDONTWRITEBYTECODE="1",
        LIQUID_AGENT_VAULT_KEY=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
    )
    for name in ("python", "python3", "node", "npm", "conda"):
        if windows:
            exposed = any((directory / (name + suffix)).is_file()
                          for directory in path_directories for suffix in ("", ".exe", ".com", ".cmd", ".bat"))
        else:
            exposed = shutil.which(name, path=env["PATH"]) is not None
        require(not exposed, f"Acceptance PATH exposes {name}")
    return env


def validate_posix_installed_acceptance_storage(data, temporary):
    """Bind selected storage to one private, controller-owned POSIX container.

    The test marker owns LIQUID-Agent itself, never its shared Applications or
    other parent directory. Production installations without this disposable
    controller marker are not adopted. Reads follow no symlinks, including in
    ancestors, and never decrypt or migrate saved credentials.
    """
    require(os.name == "posix" and sys.platform in {"darwin", "linux"},
            "POSIX installed storage acceptance is supported only on macOS and Linux")
    data, temporary = Path(data), Path(temporary)
    root = data.parent
    require(data.is_absolute() and temporary.is_absolute()
            and ".." not in data.parts and ".." not in temporary.parts
            and data.name == "Data" and temporary.name == "Temp"
            and temporary.parent == root and root.name == "LIQUID-Agent"
            and len(root.parts) >= 3 and root != Path.home().resolve(),
            "POSIX installed acceptance requires exact LIQUID-Agent/Data and Temp children of a disposable container")
    uid = os.geteuid()
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    file_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    directory_entities = {}

    def directory_descriptor(path):
        """Walk from the filesystem root using no-follow, directory-only FDs."""
        require(path.is_absolute() and ".." not in path.parts,
                "POSIX installed acceptance requires canonical absolute paths")
        descriptor = os.open(path.anchor, directory_flags)
        try:
            for component in path.parts[1:]:
                next_descriptor = os.open(component, directory_flags, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = next_descriptor
            info = os.fstat(descriptor)
            lexical_info = os.lstat(path)
            require(stat.S_ISDIR(info.st_mode) and stat.S_ISDIR(lexical_info.st_mode)
                    and (info.st_dev, info.st_ino) == (lexical_info.st_dev, lexical_info.st_ino)
                    and path.resolve(strict=True) == path,
                    "POSIX installed acceptance refuses a linked, changed or noncanonical directory")
            return descriptor
        except BaseException:
            os.close(descriptor)
            raise

    for path in (root, data, temporary):
        descriptor = directory_descriptor(path)
        try:
            info = os.fstat(descriptor)
            require(info.st_uid == uid and stat.S_IMODE(info.st_mode) == 0o700,
                    "POSIX installed acceptance requires private 0700 current-user-owned storage")
            directory_entities[path] = (info.st_dev, info.st_ino)
        finally:
            os.close(descriptor)

    def ordinary_json(path):
        require(path.is_relative_to(root),
                "POSIX installed acceptance refuses settings outside the owned container")
        parent = directory_descriptor(path.parent)
        descriptor = None
        try:
            before = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1
                    and before.st_uid == uid and before.st_mode & 0o077 == 0
                    and before.st_size <= 262144,
                    "POSIX installed acceptance requires a small private singly linked ownership/settings file")
            descriptor = os.open(path.name, file_flags, dir_fd=parent)
            opened = os.fstat(descriptor)
            identity = lambda info: (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                                     info.st_ctime_ns, info.st_mode, info.st_uid, info.st_nlink)
            require(identity(before) == identity(opened) and stat.S_ISREG(opened.st_mode)
                    and opened.st_nlink == 1 and opened.st_uid == uid
                    and opened.st_mode & 0o077 == 0,
                    "POSIX installed acceptance refuses a changed ownership/settings file")
            with os.fdopen(descriptor, encoding="utf-8-sig") as stream:
                descriptor = None
                try:
                    contents = stream.read(262145)
                    require(len(contents) <= 262144,
                            "POSIX installed acceptance refuses oversized ownership/settings JSON")
                    value = json.loads(contents)
                except (UnicodeError, json.JSONDecodeError):
                    raise AssertionError("POSIX installed acceptance requires valid ownership/settings JSON") from None
                after = os.fstat(stream.fileno())
            lexical_after = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            require(identity(opened) == identity(after) == identity(lexical_after)
                    and after.st_nlink == lexical_after.st_nlink == 1
                    and stat.S_ISREG(lexical_after.st_mode),
                    "POSIX installed acceptance refuses modified ownership/settings JSON")
            require(isinstance(value, dict),
                    "POSIX installed acceptance ownership/settings must be a JSON object")
            return value
        finally:
            if descriptor is not None:
                os.close(descriptor)
            os.close(parent)

    owner = ordinary_json(root / ".setup-test-owner.json")
    require(set(owner) in ({"owner", "run_id", "root", "device", "inode"},
                          {"owner", "run_id", "root", "device", "inode", "schema_version"})
            and type(owner.get("schema_version", 1)) is int and owner.get("schema_version", 1) == 1
            and owner.get("owner") == "liquid-agent.setup-ui-acceptance"
            and isinstance(owner.get("run_id"), str) and re.fullmatch(r"[a-f0-9]{32}", owner["run_id"])
            and owner.get("root") == str(root)
            and type(owner.get("device")) is int and type(owner.get("inode")) is int,
            "The selected POSIX storage is not owned by this disposable setup test")
    require(directory_entities[root] == (owner["device"], owner["inode"]),
            "The selected disposable POSIX setup container entity changed")
    data_marker = ordinary_json(data / ".liquid-agent-user-data.json")
    require(data_marker == {"schema_version": 1, "path": str(data)}
            and type(data_marker.get("schema_version")) is int,
            "The application's selected-data ownership marker differs")
    installation = ordinary_json(data / ".liquid-agent-installation.json")
    require(set(installation) == {"schema_version", "installation_id"}
            and type(installation.get("schema_version")) is int and installation["schema_version"] == 1
            and isinstance(installation.get("installation_id"), str)
            and re.fullmatch(r"[a-f0-9]{32}", installation["installation_id"]),
            "The application's installed-data identity is invalid")

    def contains_credential(value):
        if isinstance(value, dict):
            return any((key in {"api_key", "api_key_encrypted", "access_token", "refresh_token"} and bool(item))
                       or contains_credential(item) for key, item in value.items())
        if isinstance(value, list):
            return any(contains_credential(item) for item in value)
        return False

    credentials = data / "credentials"
    if credentials.exists() or credentials.is_symlink():
        descriptor = directory_descriptor(credentials)
        try:
            info = os.fstat(descriptor)
            require(info.st_uid == uid and stat.S_IMODE(info.st_mode) == 0o700,
                    "POSIX installed acceptance requires private current-user-owned credentials storage")
        finally:
            os.close(descriptor)
    for config in (credentials / "llm_config.json", data / "llm_config.json"):
        try:
            os.lstat(config)
        except FileNotFoundError:
            continue
        require(not contains_credential(ordinary_json(config)),
                "Credential-free acceptance refuses saved provider credentials; the original file was preserved")
    for path, identity in directory_entities.items():
        descriptor = directory_descriptor(path)
        try:
            info = os.fstat(descriptor)
            require((info.st_dev, info.st_ino) == identity and info.st_uid == uid
                    and stat.S_IMODE(info.st_mode) == 0o700,
                    "The selected disposable POSIX storage entity or permissions changed")
        finally:
            os.close(descriptor)
    return {"data": data, "temporary": temporary, "root": root, "owner": owner,
            "storage_layout": "nested"}


def validate_installed_acceptance_storage(data, temporary):
    """Bind explicit production storage to one disposable Windows GUI test.

    This option never adopts ordinary user installations. The parent controller
    must own the exact root entity and the application must already have created
    its selected-data identity. Saved real credentials are refused without
    decrypting, migrating or modifying them.
    """
    if os.name != "nt":
        return validate_posix_installed_acceptance_storage(data, temporary)
    data, temporary = Path(data), Path(temporary)
    nested = (data.name == "Data" and temporary.name == "Temp"
              and data.parent == temporary.parent and data.parent.name == "LIQUID-Agent")
    legacy = (data.name == "LIQUID-Agent-Data" and temporary.name == "LIQUID-Agent-Temp"
              and data.parent == temporary.parent)
    root = data.parent.parent if nested else data.parent
    require(data.is_absolute() and temporary.is_absolute()
            and re.fullmatch(r"[A-Za-z]:", data.drive) and re.fullmatch(r"[A-Za-z]:", temporary.drive)
            and ".." not in data.parts and ".." not in temporary.parts
            and (nested or legacy) and root != Path(data.anchor),
            "Installed acceptance requires exact LIQUID-Agent/Data and Temp children or legacy siblings of a disposable test root")
    for path in (data, temporary):
        for ancestor in (path, *path.parents):
            info = os.lstat(_windows_extended_cleanup_path(ancestor))
            require(stat.S_ISDIR(info.st_mode) and not info.st_file_attributes & (
                stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_READONLY),
                "Installed acceptance refuses a reparse, readonly or nonordinary storage ancestor")
    def ordinary_json(path):
        for ancestor in path.parents:
            ancestor_info = os.lstat(_windows_extended_cleanup_path(ancestor))
            require(stat.S_ISDIR(ancestor_info.st_mode)
                    and not ancestor_info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                    "Installed acceptance refuses a reparse or nonordinary ownership/settings ancestor")
        info = os.lstat(_windows_extended_cleanup_path(path))
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                and info.st_size <= 262144, "Installed acceptance requires a small ordinary ownership/settings file")
        with open(_windows_extended_cleanup_path(path), encoding="utf-8-sig") as stream:
            value = json.load(stream)
        require(isinstance(value, dict), "Installed acceptance ownership/settings must be a JSON object")
        return value

    owner = ordinary_json(root / ".setup-test-owner.json")
    require(set(owner) in ({"owner", "run_id", "root", "device", "inode"},
                          {"owner", "run_id", "root", "device", "inode", "schema_version"})
            and owner.get("schema_version", 1) == 1
            and owner.get("owner") == "liquid-agent.setup-ui-acceptance"
            and re.fullmatch(r"[a-f0-9]{32}", str(owner.get("run_id", "")))
            and owner.get("root") == str(root), "The selected storage is not owned by this disposable setup test")
    info = os.lstat(_windows_extended_cleanup_path(root))
    require((info.st_dev, info.st_ino) == (owner["device"], owner["inode"]),
            "The selected disposable setup root entity changed")
    require(ordinary_json(data / ".liquid-agent-user-data.json") == {
        "schema_version": 1, "path": str(data)}, "The application's selected-data ownership marker differs")
    installation = ordinary_json(data / ".liquid-agent-installation.json")
    require(set(installation) == {"schema_version", "installation_id"}
            and installation["schema_version"] == 1
            and re.fullmatch(r"[a-f0-9]{32}", str(installation["installation_id"])),
            "The application's installed-data identity is invalid")

    def contains_credential(value):
        if isinstance(value, dict):
            return any((key in {"api_key", "api_key_encrypted", "access_token", "refresh_token"} and bool(item))
                       or contains_credential(item) for key, item in value.items())
        if isinstance(value, list):
            return any(contains_credential(item) for item in value)
        return False

    for config in (data / "credentials/llm_config.json", data / "llm_config.json"):
        try:
            os.lstat(_windows_extended_cleanup_path(config))
        except FileNotFoundError:
            continue
        require(not contains_credential(ordinary_json(config)),
                "Credential-free acceptance refuses saved provider credentials; the original file was preserved")
    return {"data": data, "temporary": temporary, "root": root, "owner": owner,
            "storage_layout": "nested" if nested else "legacy-siblings"}


def environment_for_installed_storage(environment, storage):
    """Use the actual installed storage while retaining the clean test process."""
    require(not any(environment.get(key) for key in (
        "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "LIQUID_AGENT_INHERITED_OPENAI_API_KEY")),
        "Credential-free acceptance cannot inherit a real provider key")
    env = dict(environment)
    data, temporary = storage["data"], storage["temporary"]
    env.update(TEMP=str(temporary), TMP=str(temporary), TMPDIR=str(temporary),
               MPLCONFIGDIR=str(temporary / "matplotlib-cache"),
               XDG_CACHE_HOME=str(temporary / "cache"), JOBLIB_TEMP_FOLDER=str(temporary / "joblib-cache"),
               LIQUID_AGENT_USER_DATA_DIR=str(data), LIQUIDBIOPSY_CONFIG_DIR=str(data),
               LIQUID_AGENT_USER_MEMORY_ROOT=str(data / "memory"), LIQUID_BIOPSY_SKILLS_ROOT=str(data / "skills"))
    return env


def application_command(binary, arguments, env, *, windows=None):
    windows = os.name == "nt" if windows is None else windows
    argv = [str(binary), *(str(value) for value in arguments)]
    if not windows or binary.suffix.lower() not in {".cmd", ".bat"}:
        return argv
    _, system, _ = windows_system_tools(env)
    # This is a controlled synthetic test, not a general-purpose CMD escaping
    # API. Reject expansion/newline characters; quote every argument, disable
    # registry AutoRun and delayed expansion. A string avoids CRT re-escaping
    # the inner CMD quotes (cmd /s /c strips the single outer quote pair).
    require(not any(any(char in value for char in '\x00\r\n"%') for value in argv),
            "The Windows acceptance command contains CMD expansion or quote characters")
    command = " ".join('"' + value + '"' for value in argv)
    return '"' + str(system / "cmd.exe") + '" /d /v:off /s /c "' + command + '"'


def run_application(binary, arguments, *, cwd, env, timeout):
    process = subprocess.Popen(application_command(binary, arguments, env), cwd=cwd, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               start_new_session=os.name != "nt")
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        stop_process(process)
        process.communicate()
        raise
    return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)


def bundled_codex(resources, *, windows=None):
    windows = os.name == "nt" if windows is None else windows
    name = "codex.exe" if windows else "codex"
    for candidate in (resources / "tools" / name, resources / "tools/codex-vendor/bin" / name):
        if candidate.is_file():
            return candidate
    raise AssertionError("Public Codex runtime is missing")


class LocalAPI:
    def __init__(self, port):
        self.base = f"http://127.0.0.1:{port}"
        self.opener = request.build_opener(request.ProxyHandler({}))

    def call(self, route, *, method="GET", body=None, raw=False, timeout=120):
        payload = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        req = request.Request(self.base + route, data=payload, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=timeout) as response:
                value = response.read()
                return value if raw else json.loads(value)
        except error.HTTPError as exc:
            raise AssertionError(f"{method} {route} returned {exc.code}: {exc.read().decode(errors='replace')}") from exc


def start_web(binary, env, task_root, *, sequence, port=None):
    port = free_port() if port is None else port
    require(port != 8765, "The owner's service port is reserved")
    log_path = task_root / f"web-{sequence}.log"
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            application_command(binary, ["web", "--port", str(port), "--no-open", "--user-data-dir", env["LIQUID_AGENT_USER_DATA_DIR"]], env),
            cwd=task_root, env=env, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=os.name != "nt",
        )
    api = LocalAPI(port)
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError(f"Packaged service exited: {log_path.read_text(errors='replace')[-16000:]}")
        try:
            health = api.call("/api/system/health", timeout=2)
            require(health.get("status") == "ok", "Unexpected health response")
            return process, api
        except (OSError, AssertionError):
            time.sleep(.2)
    stop_process(process)
    raise AssertionError(f"Packaged service startup timed out: {log_path.read_text(errors='replace')[-16000:]}")


def inspect_resources(binary, resources):
    require(binary.is_file(), "Built executable is missing")
    require((resources / "frontend/dist/index.html").is_file(), "Production UI is missing")
    docs = resources / "frontend/dist/docs"
    require((docs / "en/index.html").is_file(), "English documentation is missing")
    require((resources / "skills").is_dir(), "Built-in runtime skills are missing")
    bundled_codex(resources)
    suspicious = []
    roots = {resources, binary.parent}
    for root in roots:
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(root)
            own_python = "liquidbiopsy_agent" in relative.parts and path.suffix in {".py", ".pyc", ".pyo"}
            if own_python or path.suffix == ".map" or path.name in {".env", "llm_config.json", "AGENTS.md"} or ".git" in relative.parts:
                suspicious.append(str(relative))
    require(not suspicious, f"Source or private development files in release: {suspicious[:30]}")
    return {path.relative_to(docs).as_posix(): digest(path) for path in docs.rglob("*") if path.is_file()}


def exercise_codex(resources, env, task_root):
    binary = bundled_codex(resources)
    home = task_root / "codex-private"
    home.mkdir(mode=0o700)
    options = [str(binary), "app-server", "-c", "web_search=\"disabled\"", "-c", "project_doc_max_bytes=0", "-c", "features.code_mode_host=true", "-c", "features.skip_host_skill_discovery=true", "-c", "model_provider=\"liquid_openai\"", "-c", 'model_providers.liquid_openai={name="OpenAI",base_url="https://api.openai.com/v1",env_key="LIQUID_CODEX_API_KEY",wire_api="responses"}']
    for feature in ("shell_tool", "shell_snapshot", "code_mode", "apps", "plugins", "remote_plugin", "memories", "multi_agent", "browser_use", "computer_use", "hooks", "skill_search", "workspace_dependencies", "view_image", "image_generation"):
        options += ["-c", f"features.{feature}=false"]
    runtime_env = dict(env, LIQUID_CODEX_API_KEY="sk-synthetic-acceptance-not-a-real-key")
    stderr_path = task_root / "codex.log"
    with stderr_path.open("w") as log:
        process = subprocess.Popen(options, cwd=home, env=runtime_env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, start_new_session=os.name != "nt")
    received = queue.Queue()
    def read_messages():
        for line in process.stdout:
            try:
                received.put(json.loads(line))
            except ValueError:
                pass
    reader = threading.Thread(target=read_messages, daemon=True)
    reader.start()
    def rpc(identifier, method, params):
        process.stdin.write(json.dumps({"id": identifier, "method": method, "params": params}) + "\n")
        process.stdin.flush()
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            try:
                value = received.get(timeout=max(.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            if value.get("id") == identifier:
                require("result" in value and "error" not in value, f"Codex {method} failed: {value}")
                return value["result"]
        raise AssertionError(f"Codex {method} timed out: {stderr_path.read_text()[-4000:]}")
    try:
        rpc(1, "initialize", {"clientInfo": {"name": "liquid_release_acceptance", "version": "0.1.0"}, "capabilities": {"experimentalApi": True}})
        process.stdin.write(json.dumps({"method": "initialized", "params": {}}) + "\n")
        process.stdin.flush()
        started = rpc(2, "thread/start", {"model": "gpt-6-luna", "modelProvider": "liquid_openai", "baseInstructions": "Only the synthetic acceptance capability is authorized.", "developerInstructions": "Do not generate or call a model; no turn is requested.", "sandbox": "read-only", "approvalPolicy": "never", "dynamicTools": [{"name": "acceptance_echo", "description": "Echo synthetic acceptance data", "inputSchema": {"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"]}}], "cwd": str(home)})
        require(started.get("thread", {}).get("id") and started.get("model") == "gpt-6-luna", "Bundled Codex did not create the pinned scientific conversation")
        host = binary.resolve().with_name("codex-code-mode-host.exe" if os.name == "nt" else "codex-code-mode-host")
        require(host.is_file(), "Public Codex capability execution host missing")
        checked_host = subprocess.run([str(host), "--help"], cwd=home, env=runtime_env, capture_output=True, text=True, timeout=15)
        require(checked_host.returncode == 0 and "--listen" in checked_host.stdout, "Bundled Codex capability host cannot start")
        dispatch = exercise_code_mode_host(host, runtime_env, task_root)
        return {"initialize": "passed", "thread_start": "passed", "capability_host_start": "passed", "model": started["model"], "model_generation_requests_sent": 0, "real_api_credentials_used": False, "external_api_traffic": "not monitored", "native_capability_dispatch": dispatch, "model_tool_dispatch": "not exercised; no model turn requested"}
    finally:
        stop_process(process)


def exercise_code_mode_host(host, env, task_root):
    """Use upstream V1 IPC to test JavaScript-to-host tools without an LLM.

    Wire format and operation shapes come from openai/codex's public
    codex-rs/code-mode-protocol/src/host/{codec,message,payload}.rs.
    The only delegated capability is a synthetic arithmetic echo.
    """
    log_path = task_root / "codex-code-mode-host.log"
    with log_path.open("wb") as log:
        process = subprocess.Popen([str(host), "--listen", "stdio"], cwd=task_root, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, start_new_session=os.name != "nt")
    incoming = queue.Queue()
    def reader():
        try:
            while prefix := process.stdout.read(4):
                require(len(prefix) == 4, "Truncated code-mode IPC prefix")
                length = struct.unpack("<I", prefix)[0]
                require(length <= 64 * 1024 * 1024, "Oversized code-mode IPC frame")
                payload = process.stdout.read(length)
                require(len(payload) == length, "Truncated code-mode IPC frame")
                incoming.put(json.loads(payload))
        except Exception as exc:
            incoming.put({"ipc_error": str(exc)})
    threading.Thread(target=reader, daemon=True).start()
    def send(value):
        payload = json.dumps(value, separators=(",", ":")).encode()
        process.stdin.write(struct.pack("<I", len(payload)) + payload)
        process.stdin.flush()
    def receive():
        try:
            value = incoming.get(timeout=25)
        except queue.Empty as exc:
            raise AssertionError(f"Native capability host IPC timed out: {log_path.read_text(errors='replace')[-5000:]}") from exc
        require("ipc_error" not in value, f"Native capability host IPC failed: {value}")
        return value
    try:
        send({"type": "connection/hello", "supportedVersions": [1], "requiredCapabilities": [], "optionalCapabilities": []})
        ready = receive()
        require(ready.get("type") == "connection/ready" and ready.get("selectedVersion") == 1, f"Native capability host protocol negotiation failed: {ready}")
        send({"type": "operation/request", "id": 1, "request": {"method": "session/open", "sessionId": "synthetic-acceptance"}})
        opened = receive()
        require(opened.get("result", {}).get("status") == "ok", f"Native capability session failed: {opened}")
        capability = {"name": "acceptance_echo", "tool_name": {"name": "acceptance_echo", "namespace": None}, "description": "Echo synthetic arithmetic", "kind": "function", "input_schema": None, "output_schema": None}
        send({"type": "operation/request", "id": 2, "request": {"method": "session/execute", "sessionId": "synthetic-acceptance", "request": {"tool_call_id": "synthetic-cell", "enabled_tools": [capability], "source": "const value = await tools.acceptance_echo({value: 2 + 3}); text(value.value);", "yield_time_ms": 1000, "max_output_tokens": 100}}})
        dispatches = 0
        while True:
            value = receive()
            if value.get("type") == "delegate/request":
                delegated = value["request"]
                require(delegated["type"] == "tool/invoke", "Unexpected capability-host delegate")
                invocation = delegated["invocation"]
                require(invocation["tool_name"]["name"] == "acceptance_echo" and invocation["input"] == {"value": 5}, "Native JS capability arguments are incorrect")
                dispatches += 1
                send({"type": "delegate/response", "id": value["id"], "result": {"status": "ok", "value": {"type": "tool/result", "result": {"value": 5}}}})
            elif value.get("type") == "execute/initialResponse":
                result = value["result"]
                require(result["status"] == "ok", f"Native JS capability execution failed: {result}")
                final = result["value"].get("Result")
                require(final and final.get("error_text") is None and dispatches == 1, f"Native JS capability did not finish: {result}")
                require(final["content_items"] == [{"type": "input_text", "text": "5"}], "Native JS capability result is incorrect")
                break
        send({"type": "operation/request", "id": 3, "request": {"method": "session/shutdown", "sessionId": "synthetic-acceptance"}})
        return {"javascript_execution": "passed", "synthetic_tool_delegate": "passed", "tool_calls": dispatches, "model_generation_requests_sent": 0}
    finally:
        stop_process(process)


def synthetic_dataset(task_root):
    source = task_root / "datasets" / "synthetic-dpcr"
    source.mkdir(parents=True)
    (source / "measurements.csv").write_text(
        "sample_id,target,positive_partitions,total_partitions,partition_volume_nl,dilution_factor\n"
        "blank,A,0,10000,0.85,1\nlow,A,100,10000,0.85,1\nhigh,A,5000,10000,0.85,1\nsaturated,A,10000,10000,0.85,1\n", encoding="utf-8")
    manifest = source / "input.assay.json"
    manifest.write_text(json.dumps({"version": 1, "assay": "digital-pcr", "value_kind": "partitions", "table": "measurements.csv", "units": "copies/uL", "synthetic": True}), encoding="utf-8")
    return source, manifest


def check_quantification(output):
    with (output / "quantification.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    require(float(rows[0]["estimate"]) == 0, "Zero-positive estimate changed")
    require(float(rows[0]["upper_95"]) > 0, "Zero-positive confidence interval is absent")
    require(math.isclose(float(rows[2]["estimate"]), math.log(2) * 1000 / .85, rel_tol=1e-8), "Half-positive Poisson estimate is incorrect")
    require(rows[3]["estimate"] in {"", "nan", "NaN"} and "saturated" in rows[3]["qc_flag"], "Saturated specimen has invented estimate")
    require((output / "quantification.png").stat().st_size > 5000, "Scientific plot is missing or empty")
    require("Synthetic" in (output / "report.md").read_text(), "Synthetic-data report label missing")


def exercise_cli_assay(binary, env, task_root, manifest):
    # Scientific CLI paths belong to the caller, not the installed runtime.
    # Both the working directory and relative output include spaces, and the
    # manifest's own measurements.csv reference must still resolve beside it.
    caller = task_root / "scientist working directory"
    caller.mkdir()
    dataset = caller / "dataset"
    shutil.copytree(manifest.parent, dataset)
    input_hashes = {path.name: digest(path) for path in dataset.iterdir() if path.is_file()}
    output = caller / "analysis output"
    relative_manifest = "./dataset/" + manifest.name
    result = run_application(binary, ["assay", relative_manifest, "--output", "./analysis output"], cwd=caller, env=env, timeout=180)
    require(result.returncode == 0, f"Packaged scientific CLI failed: {result.stdout[-4000:]} {result.stderr[-10000:]}")
    check_quantification(output)
    require(manifest.is_file(), "Analysis removed input contract")
    require(all(digest(dataset / name) == value for name, value in input_hashes.items()), "Relative-path analysis changed supplied inputs")
    return {"kind": "synthetic digital PCR", "zero_and_saturation": "passed", "relative_manifest_from_arbitrary_cwd": "passed", "working_and_output_directories_with_spaces": "passed", "half_positive_expected": math.log(2) * 1000 / .85}


def synthetic_rna_dataset(task_root):
    source = task_root / "datasets/synthetic-rna-counts"
    source.mkdir()
    samples = [f"S{i}" for i in range(8)]
    rng = random.Random(713)
    with (source / "measurements.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["feature_id", *samples])
        for gene in range(100):
            baseline = 40 + gene % 30
            values = [max(1, round(rng.gauss(baseline, baseline * .18))) for sample in samples]
            if gene < 20:
                values[4:] = [value * 4 for value in values[4:]]
            writer.writerow([f"F{gene}", *values])
    (source / "metadata.csv").write_text("sample_id,condition\n" + "".join(f"{sample},{'control' if index < 4 else 'case'}\n" for index, sample in enumerate(samples)))
    manifest = source / "input.assay.json"
    manifest.write_text(json.dumps({"version": 1, "assay": "cell-free-rna", "value_kind": "raw_counts", "table": "measurements.csv", "metadata": "metadata.csv", "contrast": ["case", "control"], "independent_samples": True, "units": "counts", "synthetic": True}))
    return manifest


def check_rna_contrast(output):
    with (output / "differential_expression.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    require(len(rows) == 100, "RNA contrast silently dropped count features")
    first = next(row for row in rows if row["feature_id"] == "F0")
    require(float(first["log2FoldChange"]) > 1, "Known synthetic RNA effect direction was lost")
    significant = sum(bool(row["padj"]) and math.isfinite(float(row["padj"])) and float(row["padj"]) < .05 for row in rows)
    require(significant >= 10, "Known strong synthetic RNA count contrast did not produce finite adjusted estimates")
    diagnostics = json.loads((output / "model_diagnostics.json").read_text())
    require(diagnostics["model"] == "PyDESeq2" and diagnostics["finite_adjusted_estimates"] > 0, "RNA model diagnostics are incomplete")
    require((output / "differential_expression.png").stat().st_size > 5000, "RNA effect figure was not produced")
    provenance = json.loads((output / "provenance.json").read_text())
    require("pydeseq2" in provenance["package_versions"], "RNA runtime version is not recorded")
    return {"fitted_features": len(rows), "finite_significant_synthetic_features": significant, "known_effect_direction": "passed", "model": "PyDESeq2"}


def exercise_cli_rna(binary, env, task_root):
    manifest = synthetic_rna_dataset(task_root)
    output = task_root / "cli-rna-output"
    result = run_application(binary, ["assay", str(manifest), "--output", str(output), "--differential"], cwd=task_root, env=env, timeout=300)
    require(result.returncode == 0, f"Compiled RNA count contrast failed: {result.stdout[-5000:]} {result.stderr[-12000:]}")
    return check_rna_contrast(output)


def synthetic_matrix_dataset(task_root):
    source = task_root / "datasets/synthetic-cfdna-matrix"
    source.mkdir()
    samples = [f"S{i:02d}" for i in range(24)]
    with (source / "synthetic_cfDNA_signal_matrix.tsv").open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t")
        writer.writerow(["feature", *samples])
        for feature in range(8):
            values = []
            for sample in range(24):
                case = sample >= 12
                baseline = 9 if (case and feature < 3) or (not case and feature >= 3) else 2
                values.append(baseline + sample % 3)
            writer.writerow([f"F{feature}", *values])
    (source / "metadata.csv").write_text("sample_id,condition\n" + "".join(f"{sample},{'control' if index < 12 else 'cancer'}\n" for index, sample in enumerate(samples)))
    return source


def check_matrix_model(summary_path):
    summary = json.loads(summary_path.read_text())
    require("signal_matrix" in summary["modules"], "Compiled matrix analysis did not run")
    supervised = summary["modules"]["supervised_modeling"]
    require(supervised["status"] == "completed", f"Compiled sklearn scientific task was skipped: {supervised}")
    require(supervised["backend"] == "sklearn_logistic_regression", "Small synthetic study changed its backend")
    require(supervised["samples"] == 24 and supervised["features"] == 8, "Synthetic supervised sample/feature counts are incorrect")
    require(supervised["balanced_accuracy"] >= .9 and supervised["roc_auc"] >= .9, "Known synthetic feature classes were not recovered")
    require(supervised.get("exploratory_only"), "Exploratory scientific result lost its limitation")
    require(Path(supervised["confusion_matrix_csv"]).is_file(), "Scientific validation table is absent")
    return {"samples": 24, "features": 8, "backend": supervised["backend"], "balanced_accuracy": supervised["balanced_accuracy"], "roc_auc": supervised["roc_auc"], "exploratory_only": True}


def exercise_cli_matrix(binary, env, task_root):
    source = synthetic_matrix_dataset(task_root)
    user_data = Path(env["LIQUID_AGENT_USER_DATA_DIR"])
    prior = {path for root in (source, user_data) for path in root.rglob("cfdna_analysis_summary.json")}
    result = run_application(binary, ["assistant", "--input", str(source), "--goal", "Run a label-aware first-pass supplied cfDNA signal matrix analysis.", "--execute", "--llm-provider", "none"], cwd=task_root, env=env, timeout=300)
    require(result.returncode == 0, f"Compiled matrix/ML workflow failed: {result.stdout[-6000:]} {result.stderr[-12000:]}")
    matches = [path for root in (source, user_data) for path in root.rglob("cfdna_analysis_summary.json")
               if path not in prior]
    require(matches, f"CLI did not execute the supplied signal matrix task: {result.stdout[-10000:]}")
    return check_matrix_model(matches[0])


def check_packaged_update(api, binary, env, task_root):
    status = api.call("/api/system/update")
    require(status.get("status") == "manual_install" and status.get("installation_type") == "compiled", "Packaged updater still follows the source-install workflow")
    result = run_application(binary, ["update"], cwd=task_root, env=env, timeout=20)
    require("package" in (result.stdout + result.stderr).lower(), "Compiled CLI did not explain package-based updates")
    require("pip install" not in result.stdout + result.stderr, "Compiled updater tried to install source dependencies")
    return {"strategy": "manual application package installation", "source_updates_blocked": True}


def _acceptance_diagnostic_value(value):
    """Keep synthetic failure evidence without ever serializing credentials."""
    if isinstance(value, dict):
        return {key: ("[redacted]" if any(token in str(key).lower() for token in
                    ("api_key", "authorization", "access_token", "refresh_token", "vault_key"))
                    else _acceptance_diagnostic_value(item)) for key, item in value.items()}
    if isinstance(value, list):
        return [_acceptance_diagnostic_value(item) for item in value]
    if isinstance(value, str):
        return re.sub(r"sk-[A-Za-z0-9_.*-]+|AIza[A-Za-z0-9_-]+", "[redacted]", value)
    return value


def acceptance_output_diagnostics(user_data):
    """Compare verifier path visibility before owned synthetic data is removed.

    The normal discovery remains the release gate. Extended-path inspection is
    diagnostic only and never turns a failed scientific-output check into a pass.
    No contents of settings, credentials or conversation histories are read.
    """
    root = Path(user_data)
    result = {"root": str(root), "normal_quantification": [], "extended_quantification": [],
              "normal_errors": [], "extended_errors": [], "directories_checked": 0,
              "files_checked": 0, "longest_file_path_characters": 0, "capped": False}
    if os.name == "nt":
        try:
            require(root.is_absolute(), "Output diagnostics require an absolute owned data root")
            for ancestor in (root, *root.parents):
                info = os.lstat(_windows_extended_cleanup_path(ancestor))
                require(stat.S_ISDIR(info.st_mode)
                        and not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                        "Output diagnostics refuse a reparse or nonordinary ancestor: " + str(ancestor))
        except (OSError, AssertionError) as exc:
            result["extended_errors"].append(_acceptance_diagnostic_value(str(exc)))
            return result
    try:
        result["normal_quantification"] = sorted(str(path.relative_to(root))
                                                  for path in root.rglob("quantification.csv"))
    except OSError as exc:
        result["normal_errors"].append(_acceptance_diagnostic_value(str(exc)))
    if os.name != "nt":
        return result
    pending = [root]
    while pending:
        parent = pending.pop()
        try:
            with os.scandir(_windows_extended_cleanup_path(parent)) as entries:
                children = list(entries)
        except OSError as exc:
            result["extended_errors"].append(_acceptance_diagnostic_value(str(exc)))
            continue
        result["directories_checked"] += 1
        if result["directories_checked"] + result["files_checked"] > 20000:
            result["capped"] = True
            break
        for entry in children:
            path = parent / entry.name
            try:
                info = entry.stat(follow_symlinks=False)
                if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    result["extended_errors"].append("Reparse entry preserved: " + str(path))
                elif stat.S_ISDIR(info.st_mode):
                    pending.append(path)
                elif stat.S_ISREG(info.st_mode):
                    result["files_checked"] += 1
                    result["longest_file_path_characters"] = max(
                        result["longest_file_path_characters"], len(str(path)))
                    if path.name == "quantification.csv":
                        with open(_windows_extended_cleanup_path(path), "rb") as stream:
                            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
                        result["extended_quantification"].append({
                            "path": str(path.relative_to(root)), "bytes": info.st_size,
                            "sha256": checksum, "path_characters": len(str(path))})
            except OSError as exc:
                result["extended_errors"].append(_acceptance_diagnostic_value(str(exc)))
    result["extended_quantification"].sort(key=lambda row: row["path"])
    result["normal_and_extended_discovery_agree"] = (
        set(result["normal_quantification"]) == {row["path"] for row in result["extended_quantification"]})
    return result


def exercise_web(api, source, docs_hashes, *, diagnostics=None, conversation_id="release-acceptance-synthetic"):
    diagnostics = {} if diagnostics is None else diagnostics
    index = api.call("/", raw=True).decode()
    require("<html" in index.lower(), "Packaged UI did not serve HTML")
    assets = ["/" + value.removeprefix("./").lstrip("/") for value in re.findall(r'(?:src|href)="((?:\./|/)?assets/[^\"]+)"', index)]
    require(assets, "UI does not reference production assets")
    for asset in assets:
        require(len(api.call(asset, raw=True)) > 0, f"Empty production asset: {asset}")
    checked_docs = []
    for route in docs_hashes:
        if route.endswith("/index.html") and (route.count("/") == 1 or "agreement" in route or "terms" in route):
            body = api.call("/docs/" + route[:-10], raw=True)
            require(hashlib.sha256(body).hexdigest() == docs_hashes[route], f"Documentation content changed in serving: {route}")
            checked_docs.append(route)
    config = api.call("/api/llm/config")
    require(config["catalog"]["openai"]["default_model"] == "auto", "Default GPT selection changed")
    choices = config["model_choices"]
    luna = next(row for row in choices if row.get("provider") == "openai" and row.get("model") == "auto")
    require(luna["resolved_model"] == "gpt-6-luna", "Reviewed GPT-6 Luna default changed")
    for provider in config["providers"].values():
        require(not provider.get("api_key_configured"), "Acceptance unexpectedly inherited a provider credential")
    session = api.call("/api/session", method="POST", body={"data_root": str(source.parent), "conversation_id": conversation_id})
    sid = session["session_id"]
    diagnostics.update(sid=sid, conversation_id=session["conversation_id"])
    api.call(f"/api/session/{sid}/sources", method="POST", body={"path": str(source)})
    goal = "Synthetic acceptance: quantify digital PCR only and preserve this instruction across model switches."
    api.call(f"/api/session/{sid}", method="PATCH", body={"assistant_goal": goal, "chat_history": [{"role": "user", "content": goal}]})
    scanned = api.call(f"/api/session/{sid}/scan", method="POST")
    plan = scanned["plan"]
    diagnostics["scan"] = _acceptance_diagnostic_value(scanned)
    require(plan and plan["plan_id"], "Packaged task plan was not checkpointed")
    task = next(row for row in plan["tasks"] if row["key"].startswith("assay_qc_") and row["ready"])
    gemini = next(row["model"] for row in choices if row.get("provider") == "gemini")
    api.call("/api/llm/local", method="POST", body={"id": "acceptance-local", "model": "synthetic-config-only", "base_url": f"http://127.0.0.1:{free_port()}/v1", "context_tokens": 8192})
    for provider, model in [("openai", "gpt-6.1-sol"), ("gemini", gemini), ("local", "acceptance-local"), ("openai", "auto")]:
        changed = api.call(f"/api/session/{sid}", method="PATCH", body={"llm_provider": provider, "llm_model": model})
        require(changed["conversation_id"] == session["conversation_id"], "Model switch changed conversation identity")
        require(changed["assistant_goal"] == goal and changed["active_path"], "Model switch dropped task instructions or attachment")
        state = api.call(f"/api/session/{sid}")
        require(state["plan"]["plan_id"] == plan["plan_id"], "Model switch dropped active plan")
    result = api.call(f"/api/session/{sid}/tasks/{parse.quote(task['key'], safe='')}/run", method="POST", timeout=240)
    diagnostics["task_run"] = _acceptance_diagnostic_value(result)
    require(result.get("success", True), f"Packaged HTTP scientific task failed: {result}")
    snapshot = api.call(f"/api/session/{sid}")
    diagnostics["session_after_task"] = _acceptance_diagnostic_value(snapshot)
    require(snapshot["conversation_id"] == session["conversation_id"] and snapshot["plan"]["plan_id"], "Analysis lost conversation or refreshed task plan")
    memory = api.call(f"/api/conversations/{session['conversation_id']}/memory")
    require(memory.get("updated_at") or memory.get("summary"), "Task memory was not persisted")
    return {"sid": sid, "conversation_id": session["conversation_id"], "plan_id": snapshot["plan"]["plan_id"], "executed_plan_id": plan["plan_id"], "task_key": task["key"], "goal": goal, "documentation_routes": checked_docs, "model_switches": 4, "local_profile": "synthetic configuration only; no inference", "model_generation_requests_sent": 0}


def check_restart(api, source, prior):
    session = api.call("/api/session", method="POST", body={"data_root": str(source.parent), "conversation_id": prior["conversation_id"]})
    sid = session["session_id"]
    api.call(f"/api/session/{sid}/sources", method="POST", body={"path": str(source)})
    restored = api.call(f"/api/session/{sid}/scan?include_plan=0", method="POST")
    require(restored["plan"]["plan_id"] == prior["plan_id"], "Restart did not restore original task plan")
    require(restored["plan"].get("restored_from_ledger"), "Task plan was regenerated instead of restored")
    task = next(row for row in restored["plan"]["tasks"] if row["key"] == prior["task_key"])
    require(not task["ready"], "Restart offered to rerun a completed analysis")
    return {"plan_restored": True, "completed_analysis_not_rerun": True}


def check_browser_close(api, process):
    api.call("/api/system/page-close-mode", method="POST", body={"enabled": True})
    for identifier in ("acceptance-first-page", "acceptance-second-page"):
        api.call("/api/system/page-open", method="POST", body={"client_id": identifier})
    api.call("/api/system/page-close", method="POST", body={"client_id": "acceptance-first-page"})
    time.sleep(1.5)
    require(process.poll() is None and api.call("/api/system/health")["status"] == "ok", "Closing one of two pages stopped an active workbench")
    api.call("/api/system/page-close", method="POST", body={"client_id": "acceptance-second-page"})
    try:
        code = process.wait(timeout=12)
    except subprocess.TimeoutExpired as exc:
        raise AssertionError("Closing the final browser page left the packaged service running") from exc
    require(code == 0, f"Final-page close exited with unexpected code {code}")
    return {"kept_alive_with_second_page": True, "last_page_shutdown": True}



def acceptance_temporary_prefix():
    return "lra-" if os.name == "nt" else "liquid-release-acceptance-"


def _windows_extended_cleanup_path(path):
    value = str(path)
    if value.startswith("\\\\?\\"):
        return value
    if value.startswith("\\\\"):
        return "\\\\?\\UNC\\" + value[2:]
    return "\\\\?\\" + value


def remove_acceptance_temporary_data(task_root, *, expected_prefix=None):
    """Remove only this invocation's ordinary synthetic mkdtemp directory.

    Windows I/O uses its extended native absolute path; process arguments and
    logical TEMP paths remain unchanged. Validate all reparse boundaries before
    any deletion, and let every file-removal error fail acceptance.
    """
    prefix = acceptance_temporary_prefix() if expected_prefix is None else expected_prefix
    require(prefix in {"liquid-release-acceptance-", "lra-", "lwa-"},
            "Temporary cleanup prefix must be an explicit fixed acceptance prefix")
    if os.name != "nt":
        shutil.rmtree(task_root)
        return
    root = Path(task_root)
    require(root.is_absolute() and root.name.startswith(prefix)
            and root.name != prefix and root != Path(root.anchor),
            "Temporary cleanup requires this invocation's absolute acceptance root")
    for ancestor in (root, *root.parents):
        info = os.lstat(_windows_extended_cleanup_path(ancestor))
        require(stat.S_ISDIR(info.st_mode) and not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                f"Acceptance temporary cleanup preserves a nonordinary or reparse ancestor: {ancestor}")
    native = _windows_extended_cleanup_path(root)
    original = os.lstat(native)
    pending = [native]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                require(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                        f"Acceptance temporary cleanup preserves an unknown reparse entry: {entry.path}")
                if stat.S_ISDIR(info.st_mode):
                    pending.append(entry.path)
                else:
                    require(stat.S_ISREG(info.st_mode),
                            f"Acceptance temporary cleanup preserves a nonordinary entry: {entry.path}")
    current = os.lstat(native)
    require(not current.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and stat.S_ISDIR(current.st_mode)
            and (current.st_dev, current.st_ino) == (original.st_dev, original.st_ino),
            "Acceptance temporary root changed during cleanup validation")
    shutil.rmtree(native)
    try:
        os.lstat(native)
    except FileNotFoundError:
        return
    raise RuntimeError("Acceptance temporary root still exists after removal")


def finish_acceptance_cleanup(report, process, task_root):
    report["temporary_data_removed"] = False
    report["agent_owned_services_stopped"] = False
    try:
        stop_process(process)
        report["agent_owned_services_stopped"] = True
        remove_acceptance_temporary_data(task_root)
    except Exception as exc:
        report["status"] = "failed"
        report["cleanup_error"] = f"{type(exc).__name__}: {exc}"
        report.setdefault("error", report["cleanup_error"])
        report["preserved_temporary_data"] = str(task_root)
    else:
        report["temporary_data_removed"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, help="Built macOS .app directory")
    parser.add_argument("--binary", type=Path, help="Built native application executable")
    parser.add_argument("--resources", type=Path, help="Release runtime resource root")
    parser.add_argument("--report", type=Path, help="Write machine-readable acceptance summary")
    parser.add_argument("--installed-user-data-dir", type=Path,
                        help="Actual LIQUID-Agent/Data of a controller-owned disposable setup test; POSIX marker binds the container itself (Windows legacy siblings also supported)")
    parser.add_argument("--installed-temp-dir", type=Path,
                        help="Actual selected LIQUID-Agent/Temp child; must accompany --installed-user-data-dir")
    args = parser.parse_args()
    if bool(args.installed_user_data_dir) != bool(args.installed_temp_dir):
        parser.error("Pass both installed storage paths together")
    storage = (validate_installed_acceptance_storage(args.installed_user_data_dir, args.installed_temp_dir)
               if args.installed_user_data_dir is not None else None)
    original_app = None
    if args.app:
        app = args.app.expanduser().resolve()
        info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
        executable = app / "Contents/MacOS" / info["CFBundleExecutable"]
        require(executable is not None, "No executable in .app/Contents/MacOS")
        binary = args.binary.resolve() if args.binary else executable
        resources = args.resources.resolve() if args.resources else app / "Contents/Resources/liquid-agent"
        if not args.binary and not args.resources:
            original_app = app
    else:
        parser.error("Pass --app or both --binary and --resources") if not (args.binary and args.resources) else None
        binary, resources = args.binary.expanduser().resolve(), args.resources.expanduser().resolve()
    report = {"status": "running", "host_platform": sys.platform, "binary": str(binary), "resources": str(resources), "model_generation_requests_sent": 0, "real_api_credentials_used": False, "external_api_traffic": "not monitored", "real_patient_inputs": 0}
    process = None
    task_root = Path(tempfile.mkdtemp(prefix=acceptance_temporary_prefix(), dir=storage["temporary"])) if storage else Path(
        tempfile.mkdtemp(prefix=acceptance_temporary_prefix()))
    if storage:
        report["installed_storage"] = {"user_data": str(storage["data"]), "temporary": str(storage["temporary"]),
                                       "owner_root": str(storage["root"]), "owner_run_id": storage["owner"]["run_id"],
                                       "storage_layout": storage["storage_layout"],
                                       "cleanup": "Only this invocation's synthetic temporary case is removed; installed data is preserved."}
    try:
        if original_app:
            installed_app = task_root / "Applications" / original_app.name
            shutil.copytree(original_app, installed_app, symlinks=True)
            binary = installed_app / binary.relative_to(original_app)
            resources = installed_app / resources.relative_to(original_app)
            report["installed_from_app_copy"] = True
        hashes = inspect_resources(binary, resources)
        env = clean_environment(task_root, resources)
        if storage:
            env = environment_for_installed_storage(env, storage)
        source, manifest = synthetic_dataset(task_root)
        before = digest(source / "measurements.csv")
        doctor = run_application(binary, ["doctor"], cwd=task_root, env=env, timeout=60)
        require(doctor.returncode == 0, f"Compiled runtime self-check failed: {doctor.stdout[-8000:]} {doctor.stderr[-4000:]}")
        report["doctor"] = json.loads(doctor.stdout)
        require(report["doctor"].get("packaged") and report["doctor"].get("status") == "ok", "Runtime self-check is incomplete")
        report["codex"] = exercise_codex(resources, env, task_root)
        report["cli_analysis"] = exercise_cli_assay(binary, env, task_root, manifest)
        report["cli_rna_contrast"] = exercise_cli_rna(binary, env, task_root)
        report["cli_matrix_ml"] = exercise_cli_matrix(binary, env, task_root)
        process, api = start_web(binary, env, task_root, sequence=1)
        report["updates"] = check_packaged_update(api, binary, env, task_root)
        report["web_diagnostics"] = {}
        report["web"] = exercise_web(api, source, hashes, diagnostics=report["web_diagnostics"],
                                    **({"conversation_id": "release-acceptance-synthetic-" + secrets.token_hex(16)}
                                       if storage else {}))
        user_data = Path(env["LIQUID_AGENT_USER_DATA_DIR"])
        sentinel = user_data / "acceptance-user-data.txt"
        sentinel.write_text("User data must survive application replacement.")
        output_scope = (user_data / "tasks/conversations" / hashlib.sha256(
            report["web"]["conversation_id"].encode()).hexdigest()) if storage else user_data
        generated = list(output_scope.rglob("quantification.csv"))
        require(generated, "Web task did not publish owned scientific outputs")
        for output in generated:
            check_quantification(output.parent)
        saved_outputs = {str(path.relative_to(user_data)): digest(path) for path in user_data.rglob("*") if path.is_file() and path.suffix in {".png", ".csv", ".md"}}
        restart_port = parse.urlsplit(api.base).port
        stop_process(process)
        process = None
        if original_app:
            # Replace only the disposable installed app; data is a sibling.
            # This verifies same-version reinstallation. A cross-version upgrade
            # needs a second release artifact and is not claimed by this test.
            shutil.rmtree(installed_app)
            shutil.copytree(original_app, installed_app, symlinks=True)
            report["same_version_reinstallation"] = "passed"
        process, api = start_web(binary, env, task_root, sequence=2, port=restart_port)
        report["same_port_restart"] = "passed"
        report["restart"] = check_restart(api, source, report["web"])
        require(sentinel.read_text() == "User data must survive application replacement.", "Restart removed user data")
        require(all(digest(user_data / name) == value for name, value in saved_outputs.items()), "Restart changed completed outputs")
        require(digest(source / "measurements.csv") == before, "Acceptance modified synthetic research input")
        docs = resources / "frontend/dist/docs"
        require(all(digest(docs / name) == value for name, value in hashes.items()), "Runtime modified protected documentation")
        if os.name != "nt":
            require(user_data.stat().st_mode & 0o077 == 0, "User settings directory permissions are too broad")
        report["browser_close"] = check_browser_close(api, process)
        process = None
        report["resource_integrity"] = {"files_checked": len(hashes), "unchanged": True}
        report["path_without_python_node"] = True
        report["status"] = "passed"
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = f"{type(exc).__name__}: {exc}"
        try:
            report["owned_output_diagnostics"] = acceptance_output_diagnostics(
                storage["data"] if storage else task_root / "user-data")
        except Exception as diagnostic_error:
            report["output_diagnostic_error"] = _acceptance_diagnostic_value(
                f"{type(diagnostic_error).__name__}: {diagnostic_error}")
        report["logs"] = {path.name: path.read_text(errors="replace")[-20000:] for path in task_root.glob("*.log")}
    finally:
        finish_acceptance_cleanup(report, process, task_root)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

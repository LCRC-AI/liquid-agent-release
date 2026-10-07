#!/usr/bin/env python3
"""Build the full Web + CLI kit natively on Windows or Linux runners.

This is not cross compilation. A macOS host cannot emit or claim to test a
Windows/Linux application. See README.md for prepared runner prerequisites.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
import zipfile

import build_macos as common
from windows_crt import normalize_windows_shared_crt
from release_gate import require_runtime_acceptance, require_installed_posix_kit_acceptance
from release_paths import build_tool_root, build_work_root


REPO = common.REPO


def dedicated_directory(path: Path, label: str) -> Path:
    """Check the caller's path before resolution can hide a link/junction."""
    path = path.absolute()
    for component in (path, *path.parents):
        if component.is_symlink() or (hasattr(component, "is_junction") and component.is_junction()):
            raise ValueError(f"{label} must not contain a symlink or junction.")
        if component.exists() and not component.is_dir():
            raise ValueError(f"{label} must contain only directory components.")
    path = path.resolve()
    if path in {REPO, Path.home(), Path(path.anchor)} or path in REPO.parents:
        raise ValueError(f"Use a dedicated {label} directory.")
    return path


def private_directory(path: Path, label: str) -> Path:
    path = dedicated_directory(path, label)
    if path.is_relative_to(REPO) or REPO.is_relative_to(path):
        raise ValueError(f"{label} must be outside the project workspace.")
    return path


def configure_build_paths(args: argparse.Namespace) -> None:
    """Resolve public delivery separately from external tools and build caches."""
    args.distribution_dir = dedicated_directory(args.output_dir or REPO / "release-artifacts" / ("v" + args.version) / args.target, "public output")
    args.tool_root = private_directory(build_tool_root(REPO, public_dir=args.distribution_dir), "release tools")
    work_root = build_work_root(REPO, public_dir=args.distribution_dir)
    args.work_dir = private_directory(args.work_dir or build_work_root(REPO, args.target, public_dir=args.distribution_dir), "build work")
    args.output_dir = private_directory(args.build_dir or work_root / "artifacts" / ("v" + args.version) / args.target, "private build")
    if any(path.is_relative_to(args.distribution_dir) or args.distribution_dir.is_relative_to(path)
           for path in (args.output_dir, args.work_dir, args.tool_root)):
        raise ValueError("Use separate dedicated private build and public distribution directories.")
    args.native_notices_dir = (args.native_notices_dir or args.tool_root / "native-notices" / args.target).resolve()
    args.codex_notices_dir = (args.codex_notices_dir or args.tool_root / "tools").resolve()


def native_platform() -> str:
    system = {"linux": "linux", "win32": "windows", "darwin": "macos"}.get(sys.platform)
    architecture = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower())
    if system is None or architecture is None:
        raise RuntimeError(f"Unsupported native build host: {sys.platform} {platform.machine()}")
    return system + "-" + architecture


def validate_platform(requested: str) -> None:
    actual = native_platform()
    if requested != actual:
        raise ValueError(f"Requested {requested}, but this host is {actual}. Use a native runner for the requested target.")
    if requested.startswith("macos"):
        raise ValueError("Use package_macos.py for the macOS build pipeline.")


def binary_target(path: Path) -> str:
    """Read PE/ELF architecture without executing an unverified binary."""
    with path.open("rb") as stream:
        header = stream.read(64)
        if header.startswith(b"MZ") and len(header) >= 64:
            stream.seek(struct.unpack_from("<I", header, 60)[0])
            signature = stream.read(6)
            if signature[:4] != b"PE\0\0":
                raise ValueError(f"Invalid Windows PE signature: {path}")
            machine = struct.unpack_from("<H", signature, 4)[0]
            suffix = {0x8664: "x64", 0xAA64: "arm64"}.get(machine)
            if suffix:
                return "windows-" + suffix
        elif header.startswith(b"\x7fELF") and len(header) >= 20:
            endian = "<" if header[5] == 1 else ">"
            machine = struct.unpack_from(endian + "H", header, 18)[0]
            suffix = {62: "x64", 183: "arm64"}.get(machine)
            if suffix:
                return "linux-" + suffix
    raise ValueError(f"Binary is not a supported native Windows/Linux image: {path}")


def copy_codex_vendor(source: Path, root: Path, target: str, notices: Path) -> dict:
    suffix = ".exe" if target.startswith("windows") else ""
    expected_public_target = {
        "linux-x64": "x86_64-unknown-linux-musl", "linux-arm64": "aarch64-unknown-linux-musl",
        "windows-x64": "x86_64-pc-windows-msvc", "windows-arm64": "aarch64-pc-windows-msvc",
    }[target]
    metadata = json.loads((source / "codex-package.json").read_text(encoding="utf-8"))
    if metadata.get("target") != expected_public_target:
        raise ValueError(f"Public Codex vendor target does not match {target}.")
    selected = (
        "bin/codex" + suffix, "bin/codex-code-mode-host" + suffix,
        "codex-path/rg" + suffix, "codex-package.json",
    )
    optional = "codex-resources/zsh/bin/zsh"
    copied = {}
    destination = root / "tools/codex-vendor"
    for relative in selected + ((optional,) if (source / optional).is_file() else ()):
        original = source / relative
        if not original.is_file():
            raise RuntimeError(f"Required public {target} Codex resource is missing: {original}")
        if relative.startswith("bin/") or relative.startswith("codex-path/"):
            if binary_target(original) != target:
                raise ValueError(f"Public Codex binary does not match {target}: {original}")
        path = destination / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(original, path)
        if os.name != "nt" and path.suffix != ".json":
            path.chmod(0o755)
        copied[relative] = common.sha256(path)
    if not target.startswith("windows"):
        (root / "tools/codex").symlink_to("codex-vendor/bin/codex")
    # Windows launchers set LIQUID_AGENT_CODEX_BIN to vendor/bin/codex.exe;
    # no privileged Windows symlink is needed, and host/resource siblings stay
    # in their upstream relative locations.
    for original in notices.iterdir():
        if original.is_file() and re.search(r"license|notice|runtime.*json", original.name, re.I):
            shutil.copy2(original, root / "tools" / original.name)
    return copied


def payload_manifest(root: Path, version: str, target: str) -> dict:
    records = [{"path": path.relative_to(root).as_posix(), "sha256": common.sha256(path), "bytes": path.stat().st_size}
               for path in sorted(root.rglob("*")) if path.is_file()]
    content_id = hashlib_of_json(records)[:16]
    directories = [path.relative_to(root).as_posix() for path in sorted(root.rglob("*")) if path.is_dir()]
    return {"schema_version": 1, "package_id": "ai.lcrc.liquid-agent.native", "version": version,
            "platform": target, "build_id": f"v{version}-{content_id}", "files": records, "directories": directories}


def hashlib_of_json(value: object) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def write_windows_launchers(kit: Path) -> None:
    script_root = Path(__file__).parent
    for source, destination in (
        ("windows_install.ps1", "install.ps1"), ("windows_uninstall.ps1", "uninstall.ps1"),
        ("windows_launch.ps1", "launch.ps1"),
        ("windows_common.ps1", "installer-common.ps1"),
    ):
        shutil.copy2(script_root / source, kit / destination)
    for name in ("install", "uninstall"):
        (kit / (name + ".cmd")).write_text(
            '@echo off\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0' + name + '.ps1" %*\r\n', encoding="utf-8",
        )
    binary = kit / "bin"
    binary.mkdir()
    (binary / "liquid-agent.cmd").write_text(
        '@echo off\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0liquid-agent.ps1" %*\r\n', encoding="utf-8",
    )
    (binary / "liquid-agent.ps1").write_text('''# Portable launcher for the complete compiled Web + CLI kit.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$Kit = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
$Runtime = Join-Path $Kit 'runtime'
$env:LIQUID_AGENT_RESOURCE_ROOT = $Runtime
$env:LIQUID_AGENT_PACKAGED_ROOT = $Runtime
$env:LIQUID_AGENT_PACKAGED = '1'
$env:LIQUID_AGENT_CODEX_BIN = Join-Path $Runtime 'tools\\codex-vendor\\bin\\codex.exe'
$env:MPLBACKEND = 'Agg'
& (Join-Path $Runtime 'native\\liquid-agent.exe') @args
exit $LASTEXITCODE
''', encoding="utf-8")


def windows_kit(args: argparse.Namespace, root: Path, metadata_dir: Path) -> list[Path]:
    kit = args.output_dir / f"LiquidAgent-v{args.version}-{args.target}-cli"
    if kit.exists():
        kit.rename(kit.with_name(kit.name + ".previous-" + str(int(time.time()))))
    kit.mkdir()
    shutil.copytree(root, kit / "runtime")
    write_windows_launchers(kit)
    manifest = payload_manifest(kit / "runtime", args.version, args.target)
    common.write_json(kit / "payload-manifest.json", manifest)
    common.write_json(kit / "manifest.json", {
        "name": "LIQUID-Agent", "version": args.version, "platform": args.target,
        "release_id": manifest["build_id"], "installation": "Windows native CLI kit",
    })
    for name in ("EARLY-ACCESS-AGREEMENT.md", "THIRD-PARTY-NOTICES.txt"):
        shutil.copy2(root / name, kit / name)
    (kit / "README.txt").write_text(f'''LIQUID-Agent {args.version} — Windows 完整 Web + CLI 原生套件

解压后，在 PowerShell 中运行 .\\install.ps1，或双击 install.cmd。
打开新终端，运行 liquid-agent 启动完整本地浏览器工作区；
运行 liquid-agent cli 启动终端交互模式。用户无需安装开发版 Python/Node。
未安装也可运行 .\\bin\\liquid-agent.cmd。请选择匹配 CPU 的套件。

默认安装到用户 LOCALAPPDATA 中的 LIQUID-Agent 专属目录，无需管理员。
可用 -Prefix 指定独立安装位置，-DataDirectory 指定外置/独立数据位置，
或 -NoPath 保持用户 PATH 不变。数据位置须为专用目录，并保持可访问。
升级再次运行新版本 install.ps1；旧版本保留，-Rollback 可切换回上一版。
uninstall.ps1 只将受标记的应用及命令入口移到可恢复的 uninstalled 目录，
保留研究数据、凭证、模型以及安装前的其它文件。

本套件需在原生 Windows {args.target} runner 构建并验收，Mac 不进行
跨编译。尚未对未测试的 Windows 版本声明兼容。可选外部科研工具、
本地模型运行器和权重另行安装；现有服务商隐私协议继续适用。
安装会检查完整 payload 校验和，并运行编译后的 --self-check。
本包尚未使用发行商 Windows 代码签名，系统可能显示未知发行商提示。
不要求关闭防病毒软件或系统安全检查。

参见 EARLY-ACCESS-AGREEMENT.md 的原双语协议及 THIRD-PARTY-NOTICES.txt。
运行所需 Markdown skills/浏览器资源可读，未分发自有 Python/TS 源码。
''', encoding="utf-8")
    hashes = [(path.relative_to(kit).as_posix(), common.sha256(path))
              for path in sorted(kit.rglob("*")) if path.is_file()]
    (kit / "SHA256SUMS").write_text("".join(f"{checksum}  {relative}\n" for relative, checksum in hashes), encoding="utf-8")
    archive = args.output_dir / (kit.name + ".zip")
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as stream:
        for path in sorted(kit.rglob("*")):
            # Windows' exact payload inventory includes empty directories.
            stream.write(path, path.relative_to(kit.parent).as_posix())
    common.write_json(args.output_dir / "windows-kit.json", {
        "kit": str(kit), "release_id": manifest["build_id"],
        "archives": {archive.name: common.sha256(archive)},
    })
    return [archive]


def require_installed_windows_kit_acceptance(output: Path, report_directory: Path) -> tuple[Path, Path]:
    """Test the actual Windows archive in an isolated prefix, without changing PATH."""
    if os.name != "nt" or not native_platform().startswith("windows-"):
        raise ValueError("Windows installed acceptance requires an actual matching Windows runner.")
    from contextlib import contextmanager
    import importlib.util

    acceptance_spec = importlib.util.spec_from_file_location(
        "_liquid_agent_release_acceptance_cleanup", REPO / "scripts/release_acceptance.py")
    if acceptance_spec is None or acceptance_spec.loader is None:
        raise RuntimeError("Cannot load the repository's acceptance cleanup helper.")
    acceptance_module = importlib.util.module_from_spec(acceptance_spec)
    acceptance_spec.loader.exec_module(acceptance_module)
    remove_acceptance_temporary_data = acceptance_module.remove_acceptance_temporary_data

    @contextmanager
    def installed_workspace():
        # Keep ordinary paths for CMD, PowerShell and ownership records. Only
        # the shared cleanup helper uses Windows native extended file I/O.
        temporary_root = Path(tempfile.mkdtemp(prefix="lwa-")).resolve()
        try:
            yield str(temporary_root)
        finally:
            remove_acceptance_temporary_data(temporary_root, expected_prefix="lwa-")

    from build_windows_distribution import (safe_relative, validate_windows_kit, windows_artifact_binding,
                                             validate_windows_archive)
    from finalize_release import read_json
    exported = read_json(output / "windows-kit.json")
    original = Path(exported["kit"]).resolve()
    if not original.is_relative_to(output.resolve()) or original == output.resolve():
        raise ValueError("Windows candidate kit must remain in its private output directory.")
    manifest = validate_windows_kit(original)
    if manifest["platform"] != native_platform() or manifest["release_id"] != exported["release_id"]:
        raise ValueError("Windows candidate identity does not match the actual native runner.")
    records = exported["archives"]
    if len(records) != 1:
        raise ValueError("Windows acceptance requires exactly one candidate ZIP.")
    name, checksum = next(iter(records.items()))
    safe_relative(name)
    if Path(name).name != name:
        raise ValueError("Windows acceptance archive must use a simple filename.")
    archive = output / name
    validate_windows_archive(archive, original, checksum)
    binding = windows_artifact_binding(original)
    report_directory.mkdir(parents=True, exist_ok=True)
    installed_report = report_directory / "installed-kit-acceptance.json"
    lifecycle_path = report_directory / "cli-install-acceptance.json"
    if lifecycle_path.exists():
        if lifecycle_path.is_symlink() or not lifecycle_path.is_file():
            raise ValueError("Installation report path must be an ordinary file.")
        lifecycle_path.rename(lifecycle_path.with_name(lifecycle_path.name + ".previous-" + str(time.time_ns())))
    lifecycle = {"schema_version": 1, "status": "running", "artifact_binding": binding,
                 "archive": name, "archive_sha256": checksum,
                 "model_generation_requests_sent": 0, "real_api_credentials_used": False}
    try:
        with installed_workspace() as scratch:
            task_root = Path(scratch).resolve()
            extracted, prefix = task_root / "extracted", task_root / "isolated-prefix"
            with zipfile.ZipFile(archive) as stream:
                stream.extractall(extracted)
            kit = extracted / original.name
            validate_windows_kit(kit)
            if windows_artifact_binding(kit) != binding:
                raise ValueError("Extracted Windows kit differs from the immutable candidate.")
            env = {key: value for key, value in os.environ.items() if key.upper() in {
                "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "LANG", "LC_ALL"}}
            system = Path(env.get("SYSTEMROOT", env.get("SystemRoot", r"C:\Windows"))) / "System32"
            powershell = system / "WindowsPowerShell/v1.0/powershell.exe"
            profile = task_root / "synthetic-profile"
            for directory in (profile, task_root / "synthetic-local", task_root / "synthetic-roaming"):
                directory.mkdir()
            env.update(LIQUID_AGENT_NO_OPEN="1", TEMP=str(task_root), TMP=str(task_root), HOME=str(profile),
                       USERPROFILE=str(profile), LOCALAPPDATA=str(task_root / "synthetic-local"),
                       APPDATA=str(task_root / "synthetic-roaming"), PATH=os.pathsep.join((str(system), str(powershell.parent))))
            # NoPath avoids changing the runner account's registry/PATH.
            def installer_command(name: str) -> str:
                # Use the original CMD launcher and its existing PowerShell
                # policy. Do not introduce a different installer mechanism.
                argv = [str(kit / name), "-Prefix", str(prefix), "-NoPath"]
                if any(any(char in value for char in '\x00\r\n"%') for value in argv):
                    raise ValueError("Synthetic Windows installer path contains CMD expansion characters.")
                quoted = " ".join('"' + value + '"' for value in argv)
                return '"' + str(system / "cmd.exe") + '" /d /v:off /s /c "' + quoted + '"'
            def run_installer(command: str, phase: str) -> None:
                """Preserve each real install command's raw output before raising."""
                import uuid
                if phase not in {"initial-install", "same-version-reinstall", "uninstall"}:
                    raise ValueError("Unknown Windows installer acceptance phase.")
                for directory in (report_directory, *report_directory.parents):
                    if (directory.is_symlink() or directory.is_junction()
                            or directory.lstat().st_file_attributes & 0x400
                            or not directory.is_dir()):
                        raise ValueError("Installer diagnostic metadata needs an ordinary external directory.")
                run_id = phase + "-" + uuid.uuid4().hex
                stem = "windows-installer-" + run_id
                stdout_path = report_directory / (stem + ".stdout.bin")
                stderr_path = report_directory / (stem + ".stderr.bin")
                launch_path = report_directory / (stem + ".launch.json")
                result_path = report_directory / (stem + ".result.json")
                launch = {"schema_version": 1, "phase": phase, "command": command,
                          "cwd": str(kit), "NoPath": True, "artifact_binding": binding,
                          "model_generation_requests_sent": 0, "real_api_credentials_used": False}
                # Reserve new output paths before invoking the original command.
                # Raw bytes retain the original Windows output encoding.
                with stdout_path.open("xb") as stdout_file, stderr_path.open("xb") as stderr_file:
                    with launch_path.open("x", encoding="utf-8", newline="\n") as stream:
                        json.dump(launch, stream, indent=2)
                        stream.write("\n")
                    completed = subprocess.run(command, cwd=kit, env=env, check=False, capture_output=True)
                    stdout_file.write(completed.stdout)
                    stderr_file.write(completed.stderr)
                record = launch | {"exit_code": completed.returncode,
                    "stdout": {"file": stdout_path.name, "bytes": len(completed.stdout), "sha256": common.sha256(stdout_path)},
                    "stderr": {"file": stderr_path.name, "bytes": len(completed.stderr), "sha256": common.sha256(stderr_path)}}
                with result_path.open("x", encoding="utf-8", newline="\n") as stream:
                    json.dump(record, stream, indent=2)
                    stream.write("\n")
                lifecycle.setdefault("installer_commands", []).append({"phase": phase,
                    "exit_code": completed.returncode, "result": result_path.name,
                    "result_sha256": common.sha256(result_path)})
                print(f"Windows installer {phase} output preserved: {result_path}", flush=True)
                completed.check_returncode()

            command = installer_command("install.cmd")
            sentinel = task_root / "independent-user-data/sentinel.txt"
            sentinel.parent.mkdir()
            sentinel.write_text("Synthetic private data survives application removal.\n", encoding="utf-8")
            sentinel_sha = common.sha256(sentinel)
            run_installer(command, "initial-install")
            managed = prefix / "share/liquid-agent"
            owner, current, shim = managed / ".liquid-agent-owner.json", managed / "current-version.txt", prefix / "bin/liquid-agent.cmd"
            if current.read_text().strip() != manifest["release_id"]:
                raise ValueError("Windows installer selected the wrong candidate version.")
            installed = managed / "versions" / manifest["release_id"]
            for relative in ("payload-manifest.json", "runtime/build-info.json", "runtime/native/liquid-agent.exe"):
                if common.sha256(installed / relative) != common.sha256(kit / relative):
                    raise ValueError("Installed Windows build differs from its accepted kit.")
            snapshots = {"owner": common.sha256(owner), "current": common.sha256(current), "shim": common.sha256(shim)}
            run_installer(command, "same-version-reinstall")
            if snapshots != {"owner": common.sha256(owner), "current": common.sha256(current), "shim": common.sha256(shim)} or common.sha256(sentinel) != sentinel_sha:
                raise ValueError("Windows reinstallation changed ownership, command, current version or independent data.")
            lifecycle["installation"] = {"install_passed": True, "same_version_reinstall_passed": True,
                                         "ownership_marker_unchanged": True, "current_pointer_unchanged": True}
            require_runtime_acceptance(report_directory, binary=shim, resources=installed / "runtime",
                                       report_name="installed-kit-acceptance.json")
            if common.sha256(shim) != snapshots["shim"]:
                raise ValueError("Runtime acceptance changed the installed Windows command.")
            for relative in ("payload-manifest.json", "runtime/build-info.json", "runtime/native/liquid-agent.exe"):
                if common.sha256(installed / relative) != common.sha256(kit / relative):
                    raise ValueError("Runtime acceptance changed the installed Windows build.")
            accepted = read_json(installed_report)
            accepted["artifact_binding"] = binding | {"installed_shim_sha256": snapshots["shim"],
                                                      "installed_version_files_match_original_kit": True}
            common.write_json(installed_report, accepted)
            run_installer(installer_command("uninstall.cmd"), "uninstall")
            if managed.exists() or shim.exists() or common.sha256(sentinel) != sentinel_sha:
                raise ValueError("Windows uninstall did not retire its app/command while preserving independent data.")
            lifecycle["uninstall"] = {"passed": True, "independent_user_data_preserved": True}
            lifecycle["full_entry_acceptance"] = {"status": "passed", "report": installed_report.name,
                                                  "sha256": common.sha256(installed_report)}
        lifecycle["cleanup"] = {"temporary_root_removed": True}
        lifecycle["status"] = "passed"
    except Exception as error:
        lifecycle["status"] = "failed"
        lifecycle["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        common.write_json(lifecycle_path, lifecycle)
    return installed_report, lifecycle_path


def assemble_resources(args: argparse.Namespace, dist: Path, metadata_dir: Path) -> Path:
    if binary_target(dist / args.binary_name) != args.target:
        raise ValueError("The compiled standalone executable does not match the requested native target.")
    from audit_nuitka_modules import audit as audit_module_inclusion
    audit_module_inclusion(metadata_dir / "nuitka-report.xml", metadata_dir / "nuitka-lazy-module-audit.json")
    root = args.output_dir / "native-resources"
    if root.exists():
        root.rename(root.with_name(root.name + ".previous-" + str(int(time.time()))))
    root.mkdir()
    protected = common.protected_portal_hashes(args.portal_path)
    common.write_json(metadata_dir / "protected-portal-before.json", protected)
    shutil.copytree(dist, root / "native", symlinks=True)
    crt = None
    if getattr(args, "windows_crt_dir", None):
        crt = normalize_windows_shared_crt(
            source_dir=args.windows_crt_dir, evidence=args.windows_crt_evidence,
            dist=dist, root=root, metadata_dir=metadata_dir,
            native_notices_dir=args.native_notices_dir, target=args.target,
        )
    common.copy_resources(root)
    if not (root / "frontend/dist/docs/index.html").is_file():
        raise RuntimeError("Production documentation is missing. Run the complete npm frontend build before assembly.")
    shutil.copy2(args.portal_path / "docs/release-terms.md", root / "EARLY-ACCESS-AGREEMENT.md")
    codex_files = copy_codex_vendor(args.codex_vendor, root, args.target, args.codex_notices_dir)
    source = common.source_fingerprint()
    common.write_json(root / "source-fingerprint.json", source)
    common.write_json(metadata_dir / "assembled-source-fingerprint.json", source)
    compiled_snapshot = metadata_dir / "compile-source-fingerprint.json"
    compile_source = json.loads(compiled_snapshot.read_text(encoding="utf-8")) if compiled_snapshot.is_file() else {}
    if compile_source and compile_source.get("compilation_inputs_sha256") != source["compilation_inputs_sha256"]:
        raise RuntimeError("Compiled source changed after compilation; recompile before exporting.")
    common.write_json(root / "build-info.json", {
        "name": "LIQUID-Agent", "version": args.version, "platform": args.target,
        "python": platform.python_version(), "build_os": platform.platform(),
        "built_at": datetime.now(timezone.utc).isoformat(),
        "base_commit": source["base_commit"], "dirty_source": source["dirty_source"],
        "source_tree_sha256": source["source_tree_sha256"], "source_inventory": "source-fingerprint.json",
        "compilation_inputs_sha256": source["compilation_inputs_sha256"],
        "compile_source_snapshot_available": bool(compile_source),
        "compiled_native_input_sha256": common.sha256(dist / args.binary_name),
        "compiled_backend": "Nuitka standalone", "bundled_codex": True,
        "codex_files": codex_files, "optional_model_weights_included": False,
        "extras": common.EXTRAS.split(","),
        "windows_crt_replacement": (
            {"report": "windows-crt-replacement.json",
             "sha256": common.sha256(root / "windows-crt-replacement.json")}
            if crt else None
        ),
    })
    common.collect_notices(root, common.dependency_records(), args.native_notices_dir)
    common.audit_payload(root, metadata_dir)
    common.write_json(metadata_dir / "resource-hashes.json", common.source_resource_hashes())
    after = common.protected_portal_hashes(args.portal_path)
    common.write_json(metadata_dir / "protected-portal-after.json", after)
    if protected != after:
        raise RuntimeError("Protected destination portal files changed during assembly.")
    env = os.environ.copy()
    env.update(LIQUID_AGENT_RESOURCE_ROOT=str(root), LIQUID_AGENT_PACKAGED="1", MPLBACKEND="Agg")
    check = subprocess.run([str(root / "native" / args.binary_name), "--self-check"], cwd=root, env=env, capture_output=True, text=True, timeout=180)
    (metadata_dir / "packaged-self-check.stdout.txt").write_text(check.stdout, encoding="utf-8")
    (metadata_dir / "packaged-self-check.stderr.txt").write_text(check.stderr, encoding="utf-8")
    if check.returncode:
        raise RuntimeError("Native packaged self-check failed; no release kit was exported.")
    common.write_json(metadata_dir / "packaged-self-check.json", json.loads(check.stdout))
    return root


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("linux-x64", "linux-arm64", "windows-x64", "windows-arm64"), required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--compile-only", action="store_true")
    modes.add_argument("--assemble-only", action="store_true")
    parser.add_argument("--version", default=common.release_version())
    parser.add_argument("--work-dir", type=Path)
    parser.add_argument("--output-dir", type=Path, help="Public distribution directory (package + install command + INSTALL.md)")
    parser.add_argument("--build-dir", type=Path, help="Private intermediate artifacts and acceptance reports")
    parser.add_argument("--dist-dir", type=Path)
    parser.add_argument("--codex-vendor", type=Path)
    parser.add_argument("--codex-notices-dir", type=Path)
    parser.add_argument("--native-notices-dir", type=Path, help="Verified matching CPython/PBS native notice input")
    parser.add_argument("--windows-crt-dir", type=Path, help="Explicit reviewed original Windows x64 shared CRT source directory")
    parser.add_argument("--windows-crt-evidence", type=Path, help="Exact independently reviewed source/hash/license evidence paired with --windows-crt-dir")
    parser.add_argument("--portal-path", type=Path, default=REPO.parent / "liquid-agent-wiki")
    parser.add_argument("--jobs", type=int, default=min(os.cpu_count() or 4, 4))
    args = parser.parse_args()
    if bool(args.windows_crt_dir) != bool(args.windows_crt_evidence):
        parser.error("--windows-crt-dir and --windows-crt-evidence must be provided together.")
    if args.windows_crt_dir and args.target != "windows-x64":
        parser.error("The reviewed CRT source profile is supported only for native Windows x64.")
    try:
        validate_platform(args.target)
    except ValueError as error:
        parser.error(str(error))
    if sys.version_info[:2] != (3, 12):
        parser.error("Use the independently prepared Python 3.12 release environment.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", args.version):
        parser.error("Version must be a safe filename component.")
    try:
        configure_build_paths(args)
    except ValueError as error:
        parser.error(str(error))
    for directory in (args.work_dir, args.output_dir):
        if directory in {REPO, Path.home(), Path(directory.anchor)}:
            parser.error("Use dedicated build/output directories.")
        directory.mkdir(parents=True, exist_ok=True)
    args.portal_path = args.portal_path.resolve()
    args.binary_name = "liquid-agent.exe" if args.target.startswith("windows") else "liquid-agent"
    metadata_dir = args.output_dir / "build-reports"
    metadata_dir.mkdir(exist_ok=True)
    records = common.dependency_records()
    (metadata_dir / "requirements.lock.txt").write_text("\n".join(f"{row['name']}=={row['version']}" for row in records if row["name"].lower() != "liquidbiopsy-agent") + "\n", encoding="utf-8")
    common.write_json(metadata_dir / "build-environment.json", {
        "python": platform.python_version(), "os": platform.platform(), "architecture": platform.machine(),
        "target": args.target, "nuitka": importlib.metadata.version("nuitka"),
        "native_runner": True,
    })
    dist = args.dist_dir.resolve() if args.dist_dir else args.work_dir / "nuitka/entry.dist"
    if not args.assemble_only:
        dist = common.compile_application(args, metadata_dir)
    if args.compile_only:
        print(f"Compiled native {args.target} standalone: {dist}")
        return
    if args.codex_vendor is None:
        parser.error("Assembly requires the corresponding public native --codex-vendor directory.")
    args.codex_vendor = args.codex_vendor.resolve()
    root = assemble_resources(args, dist, metadata_dir)
    if args.assemble_only:
        print(f"Native {args.target} intermediate resources assembled; not an accepted release kit: {root}")
        return
    acceptance = require_runtime_acceptance(metadata_dir, binary=root / "native" / args.binary_name, resources=root)
    if args.target.startswith("windows"):
        archives = windows_kit(args, root, metadata_dir)
        installed_report, installer_report = require_installed_windows_kit_acceptance(args.output_dir, metadata_dir)
        from build_windows_distribution import export_distribution, windows_artifact_binding
        from finalize_release import read_json
        exported = read_json(args.output_dir / "windows-kit.json")
        kit = Path(exported["kit"])
        inner = read_json(kit / "manifest.json")
        binding = windows_artifact_binding(kit)
    else:
        cli_output = args.output_dir / "cli-kit"
        subprocess.run([sys.executable, str(REPO / "scripts/release/build_cli_kit.py"), "--resources", str(root), "--output-dir", str(cli_output), "--version", args.version, "--platform", args.target], cwd=REPO, check=True)
        installed_report, installer_report = require_installed_posix_kit_acceptance(cli_output, metadata_dir)
        from build_distribution import export_distribution
        from finalize_release import artifact_binding, read_json
        exported = read_json(cli_output / "manifest.json")
        archives = [cli_output / name for name in exported["archives"]]
        kit = Path(exported["kit"])
        inner = read_json(kit / "manifest.json")
        binding = artifact_binding(kit)
    compiled_native_input = common.sha256(dist / args.binary_name)
    (args.output_dir / "SHA256SUMS").write_text("\n".join(f"{common.sha256(path)}  {path.relative_to(args.output_dir).as_posix()}" for path in archives) + "\n", encoding="utf-8")
    common.write_json(args.output_dir / "manifest.json", {
        "name": "LIQUID-Agent", "version": args.version, "platform": args.target,
        "build_os": platform.platform(), "python": platform.python_version(),
        "web_included": True, "cli_included": True, "native_self_check": "build-reports/packaged-self-check.json",
        "files": [{"name": path.relative_to(args.output_dir).as_posix(), "bytes": path.stat().st_size, "sha256": common.sha256(path)} for path in archives],
        "native_acceptance": {"status": "passed", "report": acceptance.relative_to(args.output_dir).as_posix()},
        "release_status": "accepted", "cli_kit_release_id": inner["release_id"],
        "compiled_native_input_sha256": compiled_native_input,
        "cli_kit_manifest": {"file": (kit / "manifest.json").relative_to(args.output_dir).as_posix(),
                             "sha256": common.sha256(kit / "manifest.json")},
        "artifact_binding": binding,
        "release_acceptance": {
            name: {"status": "passed", "report": report.relative_to(args.output_dir).as_posix(), "sha256": common.sha256(report)}
            for name, report in (("native", acceptance), ("installed_cli_kit", installed_report),
                                 ("installation_lifecycle", installer_report))
        },
    })
    receipt = export_distribution(args.output_dir, args.distribution_dir, history_dir=args.output_dir / "distribution-history")
    from cleanup_release_build import cleanup_release_build
    cleanup = cleanup_release_build(args.output_dir, args.distribution_dir, receipt)
    from compiler_output import cleanup_compiler_output
    compiler = cleanup_compiler_output(args.work_dir, compiled_native_input)
    common.write_json(Path(cleanup["records"]) / "compiler-cleanup.json", compiler)
    print(f"Full Web + CLI {args.target} kit passed native and installed acceptance and was exported: {args.distribution_dir}")


if __name__ == "__main__":
    main()

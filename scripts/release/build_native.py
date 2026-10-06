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
import time
from datetime import datetime, timezone
import zipfile

import build_macos as common
from release_gate import require_runtime_acceptance


REPO = common.REPO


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
    archive = args.output_dir / (kit.name + ".zip")
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as stream:
        for path in sorted(kit.rglob("*")):
            if path.is_file():
                stream.write(path, path.relative_to(kit.parent).as_posix())
    return [archive]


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
        "compiled_backend": "Nuitka standalone", "bundled_codex": True,
        "codex_files": codex_files, "optional_model_weights_included": False,
        "extras": common.EXTRAS.split(","),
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
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--dist-dir", type=Path)
    parser.add_argument("--codex-vendor", type=Path)
    parser.add_argument("--codex-notices-dir", type=Path)
    parser.add_argument("--native-notices-dir", type=Path, help="Verified matching CPython/PBS native notice input")
    parser.add_argument("--portal-path", type=Path, default=REPO.parent / "liquid-agent-wiki")
    parser.add_argument("--jobs", type=int, default=min(os.cpu_count() or 4, 4))
    args = parser.parse_args()
    try:
        validate_platform(args.target)
    except ValueError as error:
        parser.error(str(error))
    if sys.version_info[:2] != (3, 12):
        parser.error("Use the independently prepared Python 3.12 release environment.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", args.version):
        parser.error("Version must be a safe filename component.")
    args.work_dir = (args.work_dir or REPO / ".release-build" / args.target).resolve()
    args.native_notices_dir = (args.native_notices_dir or args.work_dir / "native-notices").resolve()
    args.output_dir = (args.output_dir or REPO / "release-artifacts" / ("v" + args.version) / args.target).resolve()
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
    args.codex_notices_dir = (args.codex_notices_dir or args.work_dir / "tools").resolve()
    root = assemble_resources(args, dist, metadata_dir)
    if args.assemble_only:
        print(f"Native {args.target} intermediate resources assembled; not an accepted release kit: {root}")
        return
    acceptance = require_runtime_acceptance(metadata_dir, binary=root / "native" / args.binary_name, resources=root)
    if args.target.startswith("windows"):
        archives = windows_kit(args, root, metadata_dir)
    else:
        cli_output = args.output_dir / "cli-kit"
        subprocess.run([sys.executable, str(REPO / "scripts/release/build_cli_kit.py"), "--resources", str(root), "--output-dir", str(cli_output), "--version", args.version], cwd=REPO, check=True)
        archives = sorted([*cli_output.glob("*.zip"), *cli_output.glob("*.tar.gz")])
    (args.output_dir / "SHA256SUMS").write_text("\n".join(f"{common.sha256(path)}  {path.relative_to(args.output_dir).as_posix()}" for path in archives) + "\n", encoding="utf-8")
    common.write_json(args.output_dir / "manifest.json", {
        "name": "LIQUID-Agent", "version": args.version, "platform": args.target,
        "build_os": platform.platform(), "python": platform.python_version(),
        "web_included": True, "cli_included": True, "native_self_check": "build-reports/packaged-self-check.json",
        "files": [{"name": path.relative_to(args.output_dir).as_posix(), "bytes": path.stat().st_size, "sha256": common.sha256(path)} for path in archives],
        "native_acceptance": {"status": "passed", "report": acceptance.relative_to(args.output_dir).as_posix()},
    })
    print(f"Full Web + CLI {args.target} kit passed native acceptance and was exported: {args.output_dir}")


if __name__ == "__main__":
    main()

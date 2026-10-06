#!/usr/bin/env python3
"""One-command, pinned build using the prepared independent release toolchain."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time

import build_macos as common
from finalize_release import finalize, read_json, validate_archive_records
from release_gate import require_installed_posix_kit_acceptance, require_runtime_acceptance


REPO = Path(__file__).resolve().parents[2]
WORK = REPO / ".release-build"


def run(command: list[str], cwd: Path, env: dict[str, str]) -> None:
    print("+ " + " ".join(command), flush=True)
    subprocess.run(command, cwd=cwd, env=env, check=True)


def promote_accepted_kit(candidate: Path, destination: Path) -> None:
    """Recoverably replace only this pipeline's identified output directory."""
    destination = destination.absolute()
    if destination in {REPO, WORK, Path.home(), Path(destination.anchor)} or REPO.is_relative_to(destination):
        raise ValueError("CLI output must be a dedicated artifact directory, not a workspace/home ancestor.")
    for ancestor in (destination, *destination.parents):
        if ancestor.is_symlink():
            raise ValueError("CLI output/ancestors must not be symbolic links.")
    new_record = read_json(candidate / "manifest.json")
    new_kit = Path(new_record["kit"])
    if new_kit.parent.resolve() != candidate.resolve():
        raise ValueError("Candidate export does not identify its own immediate kit directory.")
    if destination.exists():
        old = read_json(destination / "manifest.json")
        old_kit = Path(old["kit"]).resolve()
        if old_kit.parent != destination.resolve() or not old_kit.is_dir():
            raise ValueError("Existing CLI destination is not an owned release output; it was preserved.")
        validate_archive_records(destination, old)
        allowed = {"manifest.json", "SHA256SUMS", old_kit.name, *old["archives"]}
        if any(path.name not in allowed for path in destination.iterdir()):
            raise ValueError("Existing CLI destination contains unexpected files; it was preserved.")
        previous = destination.with_name(destination.name + ".previous-" + str(time.time_ns()))
        destination.rename(previous)
    else:
        previous = None
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(candidate), str(destination))
        new_record["kit"] = str((destination / new_kit.name).resolve())
        common.write_json(destination / "manifest.json", new_record)
    except Exception:
        if previous is not None and not destination.exists():
            previous.rename(destination)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", type=Path, help="Independent, redistributable Python 3.12 interpreter")
    parser.add_argument("--npm", type=Path, help="npm executable from the build-only Node installation")
    parser.add_argument("--skip-setup", action="store_true", help="Reuse the already installed, pinned environment")
    parser.add_argument("--skip-frontend", action="store_true", help="Reuse the reviewed production frontend/dist")
    parser.add_argument("--with-app-installer", action="store_true", help="Also export the optional app ZIP/DMG")
    parser.add_argument("--cli-output-dir", type=Path)
    parser.add_argument("build_arguments", nargs=argparse.REMAINDER, help="Arguments after -- are forwarded to build_macos.py")
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("This package entry builds macOS Apple Silicon only.")
    python = WORK / "venv/bin/python"
    env = os.environ.copy()
    if not python.is_file():
        base = args.python
        if base is None and sys.version_info[:2] == (3, 12):
            base = Path(getattr(sys, "_base_executable", sys.executable))
        if base is None and (installed := shutil.which("python3.12")):
            base = Path(installed)
        if base is None or not base.is_file():
            parser.error("Prepare an independent Python 3.12 installation and pass --python; see scripts/release/README.md.")
        run([str(base), "-m", "venv", str(WORK / "venv")], REPO, env)
    version = subprocess.check_output([str(python), "-c", "import sys; print('.'.join(map(str, sys.version_info[:2])))"], text=True).strip()
    if version != "3.12":
        parser.error("The dedicated release environment must use Python 3.12.")
    env["PATH"] = str(python.parent) + os.pathsep + env.get("PATH", "")
    env["LIQUID_AGENT_PYTHON"] = str(python)
    env["PYTHON"] = str(python)
    if not args.skip_setup:
        run([str(python), "-m", "pip", "install", "-r", str(REPO / "scripts/release/requirements-macos-arm64.lock")], REPO, env)
        run([str(python), "-m", "pip", "install", "--no-deps", ".[web,docs,ml,assay-tables,tools,skills,local]"], REPO, env)
        run([str(python), "-m", "pip", "check"], REPO, env)
    if not args.skip_frontend:
        npm = args.npm
        prepared_node = WORK / "node-v22.23.3-darwin-arm64/bin/npm"
        if npm is None and prepared_node.is_file():
            npm = prepared_node
        if npm is None and (installed := shutil.which("npm")):
            npm = Path(installed)
        if npm is None or not npm.is_file():
            parser.error("Prepare build-only Node/npm and pass --npm; users of the resulting app do not need Node.")
        # Do not resolve the npm symlink: its bin directory also contains Node.
        npm = npm.absolute()
        env["PATH"] = str(npm.parent) + os.pathsep + env["PATH"]
        run([str(npm), "ci"], REPO / "frontend", env)
        run([str(npm), "run", "build"], REPO / "frontend", env)
    build_arguments = args.build_arguments
    if build_arguments[:1] == ["--"]:
        build_arguments = build_arguments[1:]
    def forwarded_value(name: str, default: str) -> str:
        for index, argument in enumerate(build_arguments):
            if argument == name and index + 1 < len(build_arguments):
                return build_arguments[index + 1]
            if argument.startswith(name + "="):
                return argument.split("=", 1)[1]
        return default
    import tomllib
    with (REPO / "pyproject.toml").open("rb") as stream:
        version = str(tomllib.load(stream)["project"]["version"])
    version = forwarded_value("--version", version)
    output_dir = Path(forwarded_value("--output-dir", str(REPO / "release-artifacts" / ("v" + version) / "macos-arm64"))).resolve()
    # Even optional app archives are exported only after the full acceptance
    # gate; build_macos first produces an explicitly internal candidate.
    if "--no-app-archives" not in build_arguments:
        build_arguments.append("--no-app-archives")
    if not any(argument == option or argument.startswith(option + "=")
               for argument in build_arguments for option in ("--codex-vendor", "--codex-bin")):
        vendor = WORK / "tools/codex-npm/node_modules/@openai/codex-darwin-arm64/vendor/aarch64-apple-darwin"
        if not vendor.is_dir():
            parser.error("Public Codex arm64 vendor resources are missing; prepare them as described in README.md.")
        build_arguments.extend(["--codex-vendor", str(vendor)])
    run([str(python), str(REPO / "scripts/release/build_macos.py"), *build_arguments], REPO, env)
    if "--compile-only" not in build_arguments:
        app = output_dir / "LIQUID-Agent.app"
        report = require_runtime_acceptance(output_dir / "build-reports", app=app)
        cli_output = (args.cli_output_dir or output_dir / "cli-kit").resolve()
        if cli_output == output_dir or cli_output.is_relative_to(app) or app.is_relative_to(cli_output):
            parser.error("Choose a dedicated CLI-kit output, separate from the app and enclosing build directory.")
        candidate_parent = Path(forwarded_value("--work-dir", str(WORK))).resolve() / "kit-candidates"
        candidate_parent.mkdir(parents=True, exist_ok=True)
        candidate = Path(tempfile.mkdtemp(prefix="candidate-", dir=candidate_parent))
        run([
            str(python), str(REPO / "scripts/release/build_cli_kit.py"),
            "--app", str(output_dir / "LIQUID-Agent.app"),
            "--output-dir", str(candidate), "--version", version,
        ], REPO, env)
        installed_report, lifecycle_report = require_installed_posix_kit_acceptance(candidate, output_dir / "build-reports")
        promote_accepted_kit(candidate, cli_output)
        archives = []
        if args.with_app_installer:
            archive_args = argparse.Namespace(
                version=version, output_dir=output_dir,
                work_dir=Path(forwarded_value("--work-dir", str(WORK))).resolve(),
                no_dmg="--no-dmg" in build_arguments,
                dmg_timeout=int(forwarded_value("--dmg-timeout", "300")),
            )
            archives = common.export_archives(archive_args, app, output_dir / "build-reports")
        finalize(output_dir, cli_output, report, installed_report, installer_report=lifecycle_report, app_archives=archives)


if __name__ == "__main__":
    main()

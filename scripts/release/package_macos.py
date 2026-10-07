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
from build_distribution import export_distribution
from cleanup_release_build import cleanup_release_build
from compiler_output import cleanup_compiler_output
from finalize_release import finalize, read_json, validate_archive_records
from release_gate import require_installed_posix_kit_acceptance, require_runtime_acceptance
from release_paths import build_tool_root, build_work_root


REPO = Path(__file__).resolve().parents[2]
WORK = build_work_root(REPO)
TOOLS = build_tool_root(REPO)


def build_layout(arguments: list[str], version: str, build_dir: Path | None = None) -> tuple[Path, Path, list[str]]:
    """Keep compiler/acceptance output separate from the three public files."""
    import re
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", version):
        raise ValueError("Version must be a safe filename component.")
    forwarded = []
    public = REPO / "release-artifacts" / ("v" + version) / "macos-arm64"
    work = WORK
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument in {"--output-dir", "--work-dir"}:
            if index + 1 == len(arguments):
                raise ValueError(f"{argument} requires a directory.")
            value = arguments[index + 1]
            index += 2
        elif argument.startswith(("--output-dir=", "--work-dir=")):
            argument, value = argument.split("=", 1)
            index += 1
        else:
            forwarded.append(argument)
            index += 1
            continue
        if argument == "--output-dir":
            public = Path(value)
        else:
            work = Path(value)
    internal = (build_dir or work / "artifacts" / ("v" + version) / "macos-arm64").absolute()
    public = public.absolute()
    for directory in (internal, public, work.absolute()):
        for ancestor in (directory, *directory.parents):
            if ancestor.is_symlink() or (hasattr(ancestor, "is_junction") and ancestor.is_junction()):
                raise ValueError("Build/distribution directories must not have symbolic-link ancestors or junction ancestors.")
        if directory in {REPO, Path.home(), Path(directory.anchor)} or REPO.is_relative_to(directory):
            raise ValueError("Use dedicated build and distribution directories.")
    if internal == work.absolute():
        raise ValueError("Private artifacts must have their own directory below the build work root.")
    internal, public = internal.resolve(), public.resolve()
    if work.resolve().is_relative_to(REPO) or work.resolve().is_relative_to(public) or public.is_relative_to(work.resolve()):
        raise ValueError("Compiler work files must stay outside the project and public distribution directory.")
    if internal == public or internal.is_relative_to(public) or public.is_relative_to(internal):
        raise ValueError("Private build and public distribution directories must be separate.")
    if internal.is_relative_to(REPO):
        raise ValueError("Private build output must be outside the project workspace.")
    forwarded.extend(["--work-dir", str(work.resolve()), "--output-dir", str(internal)])
    return internal, public, forwarded


def run(command: list[str], cwd: Path, env: dict[str, str]) -> None:
    print("+ " + " ".join(command), flush=True)
    subprocess.run(command, cwd=cwd, env=env, check=True)


def promote_accepted_kit(candidate: Path, destination: Path) -> None:
    """Recoverably replace only this pipeline's identified output directory."""
    destination = destination.absolute()
    if destination in {REPO, WORK, Path.home(), Path(destination.anchor)} or REPO.is_relative_to(destination):
        raise ValueError("CLI output must be a dedicated artifact directory, not a workspace/home ancestor.")
    for ancestor in (destination, *destination.parents):
        if ancestor.is_symlink() or (hasattr(ancestor, "is_junction") and ancestor.is_junction()):
            raise ValueError("CLI output/ancestors must not be symbolic links or junctions.")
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
    parser.add_argument("--with-app-installer", action="store_true", help="Retain optional app ZIP/DMG in the private build directory")
    parser.add_argument("--cli-output-dir", type=Path, help="Private kit path (must be <build-dir>/cli-kit; use --build-dir to relocate)")
    parser.add_argument("--build-dir", type=Path, help="Private app, kit and acceptance output (outside release-artifacts)")
    parser.add_argument("build_arguments", nargs=argparse.REMAINDER, help="Arguments after -- are forwarded to build_macos.py")
    args = parser.parse_args()
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("This package entry builds macOS Apple Silicon only.")
    python = TOOLS / "python/macos-arm64/venv/bin/python"
    env = os.environ.copy()
    if not python.is_file():
        base = args.python
        if base is None and sys.version_info[:2] == (3, 12):
            base = Path(getattr(sys, "_base_executable", sys.executable))
        if base is None and (installed := shutil.which("python3.12")):
            base = Path(installed)
        if base is None or not base.is_file():
            parser.error("Prepare an independent Python 3.12 installation and pass --python; see scripts/release/README.md.")
        python.parent.parent.parent.mkdir(parents=True, exist_ok=True)
        run([str(base), "-m", "venv", str(python.parent.parent)], REPO, env)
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
        prepared_node = TOOLS / "node-v22.23.3-darwin-arm64/bin/npm"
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
        selected = default
        for index, argument in enumerate(build_arguments):
            if argument == name and index + 1 < len(build_arguments):
                selected = build_arguments[index + 1]
            if argument.startswith(name + "="):
                selected = argument.split("=", 1)[1]
        return selected
    import tomllib
    with (REPO / "pyproject.toml").open("rb") as stream:
        version = str(tomllib.load(stream)["project"]["version"])
    version = forwarded_value("--version", version)
    try:
        output_dir, distribution_dir, build_arguments = build_layout(build_arguments, version, args.build_dir)
    except ValueError as error:
        parser.error(str(error))
    raw_cli_output = (args.cli_output_dir or output_dir / "cli-kit").absolute()
    if any(path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())
           for path in (raw_cli_output, *raw_cli_output.parents)):
        parser.error("Intermediate CLI-kit paths must not have symbolic-link ancestors.")
    cli_output = raw_cli_output.resolve()
    if cli_output != output_dir / "cli-kit":
        parser.error("CLI-kit output must be <build-dir>/cli-kit; use --build-dir to relocate all private artifacts.")
    # Even optional app archives are exported only after the full acceptance
    # gate; build_macos first produces an explicitly internal candidate.
    if "--no-app-archives" not in build_arguments:
        build_arguments.append("--no-app-archives")
    if not any(argument == option or argument.startswith(option + "=")
               for argument in build_arguments for option in ("--codex-vendor", "--codex-bin")):
        vendor = TOOLS / "tools/codex-npm/node_modules/@openai/codex-darwin-arm64/vendor/aarch64-apple-darwin"
        if not vendor.is_dir():
            parser.error("Public Codex arm64 vendor resources are missing; prepare them as described in README.md.")
        build_arguments.extend(["--codex-vendor", str(vendor)])
    run([str(python), str(REPO / "scripts/release/build_macos.py"), *build_arguments], REPO, env)
    if "--compile-only" not in build_arguments:
        app = output_dir / "LIQUID-Agent.app"
        report = require_runtime_acceptance(output_dir / "build-reports", app=app)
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
        accepted = finalize(output_dir, cli_output, report, installed_report, installer_report=lifecycle_report, app_archives=archives)
        receipt = export_distribution(output_dir, distribution_dir)
        cleanup = cleanup_release_build(output_dir, distribution_dir, receipt,
                                        preserve_names=tuple(path.name for path in archives))
        compiler = cleanup_compiler_output(Path(forwarded_value("--work-dir", str(WORK))),
                                           accepted.get("compiled_native_input_sha256", accepted["artifact_binding"]["native_sha256"]))
        common.write_json(Path(cleanup["records"]) / "compiler-cleanup.json", compiler)
        print(f"Final distribution (archive + installation command + INSTALL.md): {distribution_dir}")


if __name__ == "__main__":
    main()

"""Prepare per-user tools for the interactive source installer."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import install
from liquidbiopsy_agent import install_lifecycle

NODE_VERSION = "24.24.0"
# Official nodejs.org/dist/v24.24.0/SHASUMS256.txt.
NODE_SHA256 = {
    "darwin-arm64": "a729e07b7a04780eaf657544ab0a6d6c25a64a06f835cbc4caf50d9fe4126e14",
    "darwin-x64": "584e8ea7a28ae61bd74d550c23883026b6febf7c0def35588a0ff62128875272",
    "linux-arm64": "b6f6681e3560e4d61ffbcd6686e25640624276f4b6b28015647bbeee0fb9a5a8",
    "linux-x64": "dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937",
    "win-arm64": "e182bd1026a6811c5ef22d8380dcc0bbb78006f752ee911f830f9b418e0da22f",
    "win-x64": "97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc",
}
CODEX_VERSION = "0.160.1"


def node_tools(runtime: Path) -> tuple[Path, Path]:
    system = "win" if os.name == "nt" else sys.platform
    machine = platform.machine().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "amd64": "x64", "x86_64": "x64"}.get(machine)
    target = f"{system}-{arch}"
    if target not in NODE_SHA256:
        raise ValueError("Use the manual Python and Node.js installation guide for this platform.")
    folder = f"node-v{NODE_VERSION}-{target}"
    destination = runtime / folder
    node = destination / ("node.exe" if os.name == "nt" else "bin/node")
    npm = node.with_name("npm.cmd" if os.name == "nt" else "npm")
    if not destination.exists():
        print("Preparing Node.js and npm...", flush=True)
        suffix = ".zip" if os.name == "nt" else ".tar.gz"
        url = f"https://nodejs.org/dist/v{NODE_VERSION}/{folder}{suffix}"
        with tempfile.TemporaryDirectory(dir=runtime) as stage:
            archive = Path(stage) / ("node" + suffix)
            subprocess.run(["curl.exe" if os.name == "nt" else "curl", "--fail", "--location",
                            "--proto", "=https", "--retry", "2", "--output", str(archive), url], check=True)
            with archive.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != NODE_SHA256[target]:
                    raise ValueError("Node.js download verification failed. Check your connection and retry.")
            if os.name == "nt":
                with zipfile.ZipFile(archive) as source:
                    source.extractall(stage)
            else:
                with tarfile.open(archive) as source:
                    source.extractall(stage, filter="data")
            (Path(stage) / folder).rename(destination)
    if not node.is_file() or not npm.is_file():
        raise ValueError(f"Incomplete Node.js installation in {destination}.")
    return node, npm


def install_codex(prefix: Path, npm: Path, env: dict[str, str]) -> None:
    print("Preparing the OpenAI runtime. No login is needed for setup.", flush=True)
    install.run([npm, "install", "--prefix", prefix, "--include=optional",
                 "--ignore-scripts", "--no-audit", "--no-fund", "--no-save",
                 f"@openai/codex@{CODEX_VERSION}"], env)
    subprocess.run([str(codex_binary(prefix)), "--version"], env=env, check=True)


def codex_tool(runtime: Path, npm: Path, env: dict[str, str]) -> Path:
    destination = runtime / f"codex-{CODEX_VERSION}"
    if sys.platform == "win32":
        # Windows can briefly hold handles to the native executable after
        # npm or the version check exits. Install at its final path under
        # the setup lock; leave the marker on failure so a retry repairs it.
        pending = runtime / f".{destination.name}.installing"
        if pending.exists() or not destination.exists():
            pending.touch()
            destination.mkdir(exist_ok=True)
            install_codex(destination, npm, env)
            pending.unlink()
    elif not destination.exists():
        with tempfile.TemporaryDirectory(dir=runtime) as stage:
            prefix = Path(stage) / "codex"
            prefix.mkdir()
            install_codex(prefix, npm, env)
            prefix.rename(destination)
    return codex_binary(destination)


def codex_binary(prefix: Path) -> Path:
    name = "codex.exe" if os.name == "nt" else "codex"
    matches = list((prefix / "node_modules/@openai").glob(f"codex-*/vendor/*/bin/{name}"))
    if len(matches) != 1 or not matches[0].is_file():
        raise ValueError("The OpenAI runtime is missing. Check your npm connection and retry.")
    return matches[0]


def select_data(previous: dict) -> str:
    default = previous.get("user_data_dir") or str(Path.home() / "LIQUID-Agent-Data")
    print("Choose a private folder for settings, conversations and models. Keep it outside the source folder.")
    choice = input(f"Press Enter to use {default}, or type a full folder path: ").strip()
    if len(choice) >= 2 and choice[0] == choice[-1] and choice[0] in "'\"":
        choice = choice[1:-1]
    return install.arguments(["--user-data-dir", choice or default]).user_data_dir


def setup(runtime: Path) -> tuple[Path, Path]:
    commands = install_lifecycle.command_directory()
    environment = runtime / "environment"
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    try:
        previous = install_lifecycle.assert_command_ownership(commands, python)
    except ValueError as exc:
        raise ValueError(f"{exc} If you already installed from source, follow the update guide.") from exc
    data = select_data(previous)
    selected = Path(data)
    if selected == runtime or selected.is_relative_to(runtime) or runtime.is_relative_to(selected):
        raise ValueError("Keep your personal data folder separate from the downloaded tools.")
    if previous and previous.get("user_data_dir") != data:
        raise ValueError("An installation already uses another data folder. Keep that folder when reinstalling.")
    # Re-running ensurepip also repairs an interrupted first setup.
    venv.create(environment, with_pip=True)
    node, npm = node_tools(runtime)
    env = dict(os.environ)
    for key in ("PYTHONHOME", "PYTHONPATH", "LIQUID_AGENT_ENV", "CONDA_PREFIX", "CONDA_DEFAULT_ENV"):
        env.pop(key, None)
    env.update(PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_PROGRESS_BAR="off",
               npm_config_update_notifier="false", npm_config_progress="false",
               LIQUID_AGENT_NODE=str(node), LIQUID_AGENT_NPM=str(npm), VIRTUAL_ENV=str(environment),
               PATH=os.pathsep.join([str(node.parent), str(python.parent), env.get("PATH", "")]))
    env["LIQUID_AGENT_MANAGED_CODEX"] = str(codex_tool(runtime, npm, env))
    print("Installing dependencies and building the workbench and guides. This may take several minutes.", flush=True)
    subprocess.run([str(python), str(SCRIPTS / "install.py"), "--user-data-dir", data], env=env, check=True)
    return node, commands


def main(runtime: Path) -> int:
    # Only one setup may modify the user's environment and generated commands.
    lock = runtime / "setup.lock"
    try:
        lock.mkdir()
    except FileExistsError:
        raise ValueError(f"Another setup may be running. If setup was interrupted, remove the empty {lock} and retry.")
    try:
        node, commands = setup(runtime)
    finally:
        lock.rmdir()
    print("Installation complete. Opening the workbench. Keep this terminal open while you work.", flush=True)
    if os.name == "nt":
        os.environ.setdefault("LIQUID_AGENT_CODEX_BIN", str(codex_binary(runtime / f"codex-{CODEX_VERSION}")))
        return subprocess.call([str(node), str(commands / "liquid-agent-launch.mjs"), "web"],
                               env={**os.environ, "LIQUID_AGENT_INVOKED_AS": "liquid-agent"})
    os.execv(commands / "liquid-agent", ["liquid-agent", "web"])


if __name__ == "__main__":
    try:
        raise SystemExit(main(Path(sys.argv[1])))
    except (OSError, ValueError, EOFError, subprocess.SubprocessError, tarfile.TarError, zipfile.BadZipFile) as exc:
        print(f"Setup stopped: {exc}", file=sys.stderr)
        raise SystemExit(1)

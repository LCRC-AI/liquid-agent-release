"""Compiled application entry point; never installs or updates source code."""
from __future__ import annotations

import argparse
import importlib
import json
import multiprocessing
import os
from pathlib import Path
import platform
import re
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.request
import uuid
import webbrowser

from .resources import application_root, application_version, build_information, is_packaged

_USER_DATA_MARKER = ".liquid-agent-user-data.json"
_INSTALLATION_MARKER = ".liquid-agent-installation.json"
_LAUNCHER_CONFIG = "packaged-launcher.json"
_USER_DATA_ENTRIES = {
    "credentials", "memory", "skills", "tasks", "models", "local_models.json",
    "llm_config.json", "task-storage-location.json", "conversations", "codex-runtime",
    "langgraph", _USER_DATA_MARKER, _INSTALLATION_MARKER,
}


def _atomic_json(destination: Path, value: dict) -> None:
    from .user_storage import private_directory
    private_directory(destination.parent)
    fd, temporary = tempfile.mkstemp(prefix=".liquid-launcher-", dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2)
            stream.write("\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _read_json(path: Path) -> dict:
    if path.is_symlink():
        raise ValueError(f"Application settings must not be a symbolic link: {path}")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Invalid application settings: {path}")
    return value


def _validate_user_data_directory(value: str, *, previously_selected: bool = False) -> Path:
    requested = Path(value).expanduser()
    if not requested.is_absolute() or requested.is_symlink():
        raise ValueError("--user-data-dir must be an absolute, non-symlink directory.")
    root = requested.resolve()
    app = application_root().resolve()
    for parent in (app, *app.parents):
        if parent.suffix == ".app":
            app = parent
            break
    if (root == Path(root.anchor) or root == Path.home().resolve()
            or len(root.parts) < (2 if os.name == "nt" else 3)
            or root == app or root.is_relative_to(app) or app.is_relative_to(root)):
        raise ValueError("Choose a dedicated user data directory outside the application and home root.")
    if root.parts[:2] == ("/", "Volumes") and (
            len(root.parts) < 3 or not Path(*root.parts[:3]).is_mount()):
        raise FileNotFoundError("The selected user data volume is unavailable. Reconnect it before starting LIQUID-Agent.")
    marker = root / _USER_DATA_MARKER
    expected = {"schema_version": 1, "path": str(root)}
    if previously_selected and (not root.is_dir() or not marker.is_file()):
        raise FileNotFoundError("The selected user data directory is unavailable or incomplete. Reconnect it before starting LIQUID-Agent.")
    if root.exists() and not root.is_dir():
        raise ValueError("The user data path must be a directory.")
    if marker.exists() or marker.is_symlink():
        if _read_json(marker) != expected:
            raise ValueError("The user data directory has a conflicting ownership marker.")
    elif root.is_dir() and (unexpected := {p.name for p in root.iterdir()} - _USER_DATA_ENTRIES):
        raise ValueError(f"Choose an empty, dedicated user data directory; unexpected entries: {sorted(unexpected)}")
    return root


def _choose_macos_user_data_directory() -> str:
    # AppleScript's folder picker returns only a parent location. The application
    # creates a dedicated child instead of adopting the parent's unrelated files.
    script = ('set selectedFolder to choose folder with prompt '
              '"Choose where LIQUID-Agent should keep private settings, conversations and local models. '
              'A LIQUID-Agent Data folder will be created there."\n'
              'return POSIX path of selectedFolder')
    result = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True)
    if result.returncode:
        raise ValueError("Storage selection was cancelled. Start again or pass --user-data-dir /absolute/directory.")
    selected = result.stdout.strip()
    if not selected:
        raise ValueError("No user data directory was selected.")
    return str(Path(selected) / "LIQUID-Agent Data")


def configure_user_storage(value: str | None = None, *, interactive: bool = False) -> Path:
    """Keep the selected data location outside the app across reinstalls."""
    from .user_storage import config_root, initialize, private_directory

    # Determine the small launcher record before selecting the application's
    # private data directory. It contains no credentials or conversation data.
    supplied = value or os.getenv("LIQUID_AGENT_USER_DATA_DIR")
    existing_env = os.environ.pop("LIQUID_AGENT_USER_DATA_DIR", None)
    try:
        launcher_record = config_root() / _LAUNCHER_CONFIG
    finally:
        if existing_env is not None:
            os.environ["LIQUID_AGENT_USER_DATA_DIR"] = existing_env
    saved = _read_json(launcher_record) if launcher_record.is_file() or launcher_record.is_symlink() else {}
    if saved and saved.get("schema_version") != 1:
        raise ValueError("The saved LIQUID-Agent launcher configuration is invalid.")
    previously_selected = False
    if supplied:
        selected = supplied
        previously_selected = os.getenv("LIQUID_AGENT_INSTALLED_USER_DATA") == "1"
    elif saved.get("user_data_dir"):
        selected = str(saved["user_data_dir"])
        previously_selected = True
    elif interactive and platform.system() == "Darwin":
        selected = _choose_macos_user_data_directory()
    else:
        # CLI and --no-open runs have a deterministic default with no dialog.
        selected = str(launcher_record.parent / "LIQUID-Agent Data")
    root = _validate_user_data_directory(selected, previously_selected=previously_selected)
    private_directory(root)
    marker = root / _USER_DATA_MARKER
    if not marker.exists():
        _atomic_json(marker, {"schema_version": 1, "path": str(root)})
    os.environ["LIQUID_AGENT_USER_DATA_DIR"] = str(root)
    os.environ["LIQUID_AGENT_INSTALLED_USER_DATA"] = "1"
    initialize()
    installation = root / _INSTALLATION_MARKER
    if installation.exists() or installation.is_symlink():
        identity = _read_json(installation)
        if identity.get("schema_version") != 1 or not _valid_installation_id(identity.get("installation_id")):
            raise ValueError("The application installation identity is incomplete or conflicting.")
    else:
        _atomic_json(installation, {"schema_version": 1, "installation_id": uuid.uuid4().hex})
    # Explicit paths are useful for acceptance and portable execution; only
    # default/interactive selections change the remembered location.
    if not supplied:
        _atomic_json(launcher_record, {
            "schema_version": 1, "user_data_dir": str(root),
            "installation_id": current_installation_id(),
        })
    return root


def _valid_installation_id(value: object) -> bool:
    return isinstance(value, str) and len(value) == 32 and all(ch in "0123456789abcdef" for ch in value)


def current_installation_id() -> str | None:
    """Expose a stable random identity, never the user-data location."""
    from .user_storage import config_root
    marker = config_root() / _INSTALLATION_MARKER
    try:
        value = _read_json(marker)
    except (OSError, ValueError):
        return None
    identity = value.get("installation_id")
    return identity if value.get("schema_version") == 1 and _valid_installation_id(identity) else None


def packaged_update_status() -> dict:
    return {
        "current_version": application_version(), "latest_version": None,
        "available": False, "release_url": None, "status": "manual_install",
        "installation_type": "compiled",
        "message": "Install a new LIQUID-Agent application package from the publisher. Your private user data is stored separately.",
    }


def _dependency_import_error(exc: ImportError) -> dict:
    """Keep useful loader diagnostics without credentials or private paths."""
    message = str(exc)
    for key, value in os.environ.items():
        if len(value) >= 4 and any(part in key.upper() for part in ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")):
            message = message.replace(value, "<redacted>")
    # Diagnostics can contain quoted paths with spaces or unquoted library
    # paths. No traceback, file contents or process environment is returned.
    message = re.sub(r'''(['"])(?:[A-Za-z]:[\\/]|/).*?\1''', "<path>", message)
    message = re.sub(r'''(?<!\w)(?:[A-Za-z]:[\\/]|/)[^\s'";,\]\)]*''', "<path>", message)
    message = " ".join(message.split())[:1000]
    module = getattr(exc, "name", None)
    if not isinstance(module, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", module):
        module = None
    return {"type": type(exc).__name__, "missing_module": module, "message": message}


def doctor() -> dict:
    """Inspect this installation without reading credentials or creating state."""
    root = application_root()
    resources = {
        "frontend": (root / "frontend/dist/index.html").is_file(),
        "skills": (root / "skills").is_dir(),
        "configuration": (root / "configs/default.yaml").is_file(),
        "report_template": (root / "templates/report.html.j2").is_file(),
        "reference_panels": (root / "ref/region_sets").is_dir(),
    }
    dependencies = {}
    dependency_errors = {}
    for name in ("numpy", "pandas", "pyarrow", "fastapi", "uvicorn", "langgraph", "langgraph.store.memory", "cryptography", "jinja2", "anndata", "deprecated", "wrapt"):
        try:
            importlib.import_module(name)
            dependencies[name] = True
        except ImportError as exc:
            dependencies[name] = False
            dependency_errors[name] = _dependency_import_error(exc)
    return {
        "status": "ok" if all(resources.values()) and all(dependencies.values()) else "incomplete",
        "version": application_version(), "packaged": is_packaged(),
        "platform": platform.system(), "architecture": platform.machine(),
        "resource_root": str(root), "resources": resources, "dependencies": dependencies,
        "dependency_errors": dependency_errors,
        "build": build_information(),
        "updates": "manual application package installation",
    }


def _open_browser_when_ready(url: str, stopped: threading.Event) -> None:
    for _ in range(100):
        if stopped.wait(0.1):
            return
        try:
            with urllib.request.urlopen(url + "api/system/health", timeout=0.5) as response:
                if response.status == 200:
                    webbrowser.open(url)
                    return
        except OSError:
            continue


def _web(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="liquid-agent web", description="Start the local LIQUID-Agent workbench.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-open", action="store_true", help="Serve without opening a browser or showing first-run dialogs")
    parser.add_argument("--user-data-dir", help="Absolute private directory for settings, conversations and models")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    configure_user_storage(args.user_data_dir, interactive=not args.no_open)
    # Check availability before loading the workbench. Never silently use an
    # unrelated server that already happens to occupy the selected port.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        # Windows SO_REUSEADDR can bind another listener's address. Require an
        # exclusive probe there; POSIX reuse permits reopening after TIME_WAIT
        # while an actual listening process still remains a conflict.
        option = socket.SO_EXCLUSIVEADDRUSE if os.name == "nt" else socket.SO_REUSEADDR
        probe.setsockopt(socket.SOL_SOCKET, option, 1)
        try:
            probe.bind(("127.0.0.1", args.port))
        except OSError as exc:
            raise ValueError(f"Port {args.port} is already in use. Close that service or start LIQUID-Agent with --port NUMBER.") from exc
    from .web.app import create_app
    import uvicorn

    app = create_app()
    stopped = threading.Event()
    url = f"http://127.0.0.1:{args.port}/"
    if not args.no_open:
        threading.Thread(target=_open_browser_when_ready, args=(url, stopped), daemon=True).start()
    print(f"LIQUID-Agent {application_version()}: {url}", flush=True)
    try:
        uvicorn.run(app, host="127.0.0.1", port=args.port, reload=False)
    finally:
        stopped.set()
    return 0


def _forward_cli(argv: list[str]) -> int:
    if argv and argv[0] in {"update", "uninstall"}:
        return main(argv)
    from .cli import main as cli_main, parse_args
    old_argv = sys.argv
    try:
        sys.argv = [old_argv[0], *(argv or ["shell"])]
        if any(argument in {"--help", "-h"} for argument in argv):
            # cli.main initializes storage before parsing. Help is read-only:
            # use the same command parsers without invoking either initializer.
            if argv and argv[0] == "local-models":
                from .local_setup import parser as local_parser
                local_parser().parse_args(argv[1:])
            else:
                parse_args()
            return 0
        configure_user_storage()
        cli_main()
    except SystemExit as exc:
        return int(exc.code or 0)
    finally:
        sys.argv = old_argv
    return 0


def _show_startup_error(message: str) -> None:
    if platform.system() == "Darwin" and os.getenv("LIQUID_AGENT_GUI_LAUNCH") == "1":
        escaped = message.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "")
        try:
            subprocess.run(["/usr/bin/osascript", "-e",
                            f'display alert "LIQUID-Agent could not start" message "{escaped}" as critical'],
                           capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            pass


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in {"--version", "version"}:
        print(application_version())
        return 0
    if args and args[0] in {"doctor", "--self-check"}:
        result = doctor()
        print(json.dumps(result, indent=2))
        return 0 if result["status"] == "ok" else 1
    if args and args[0] in {"update", "uninstall"}:
        if args[0] == "update":
            print(json.dumps(packaged_update_status(), indent=2))
        else:
            print("Quit LIQUID-Agent and move the application to Trash to uninstall it. Your private user data is preserved separately.")
        return 0
    if args and args[0] in {"--help", "-h"}:
        print("LIQUID-Agent compiled application\n\n"
              "  liquid-agent [web] [--port NUMBER] [--no-open] [--user-data-dir ABSOLUTE_PATH]\n"
              "  liquid-agent cli [COMMAND ...]     Interactive shell or existing scientific commands\n"
              "  liquid-agent doctor               Inspect runtime dependencies and resources\n"
              "  liquid-agent --version\n"
              "  liquid-agent update | uninstall   Show packaged application instructions\n")
        return 0
    try:
        if not args or args[0] == "web" or args[0].startswith("--"):
            return _web(args[1:] if args and args[0] == "web" else args)
        return _forward_cli(args[1:] if args[0] == "cli" else args)
    except (OSError, ValueError) as exc:
        print(f"LIQUID-Agent could not start: {exc}", file=sys.stderr)
        _show_startup_error(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

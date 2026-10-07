from __future__ import annotations

import json
import os
from pathlib import Path
import socket
from types import SimpleNamespace

import pytest

from liquidbiopsy_agent import packaged, resources
from scripts.release.fixture_paths import directory_link, file_symlink


@pytest.fixture(autouse=True)
def restore_launcher_environment(monkeypatch):
    # The launcher intentionally updates process-wide storage selection. Track
    # those keys before a test so subsequent source-runtime tests stay isolated.
    monkeypatch.setenv("LIQUID_AGENT_USER_DATA_DIR", "")
    monkeypatch.setenv("LIQUID_AGENT_INSTALLED_USER_DATA", "")


def _release_resources(tmp_path, monkeypatch):
    root = tmp_path / "LIQUID-Agent.app/Contents/Resources/liquid-agent"
    for directory in ("frontend/dist", "skills", "templates", "configs", "ref/region_sets"):
        (root / directory).mkdir(parents=True)
    (root / "frontend/dist/index.html").write_text("<html>Compiled workbench</html>")
    (root / "templates/report.html.j2").write_text("Report")
    (root / "configs/default.yaml").write_text("pipeline:\n  retries: 2\n")
    (root / "build-info.json").write_text(json.dumps({"version": "0.1.0-early-access", "build": "test"}))
    monkeypatch.setenv("LIQUID_AGENT_RESOURCE_ROOT", str(root))
    monkeypatch.delenv("LIQUID_AGENT_PACKAGED_ROOT", raising=False)
    return root


def test_source_and_packaged_roots(tmp_path, monkeypatch):
    monkeypatch.delenv("LIQUID_AGENT_RESOURCE_ROOT", raising=False)
    monkeypatch.delenv("LIQUID_AGENT_PACKAGED_ROOT", raising=False)
    monkeypatch.delenv("LIQUID_AGENT_PACKAGED", raising=False)
    assert resources.application_root() == Path(__file__).resolve().parents[1]
    assert not resources.is_packaged()
    root = _release_resources(tmp_path, monkeypatch)
    assert resources.application_root() == root
    assert resources.is_packaged()
    assert resources.application_version() == "0.1.0-early-access"


def test_resources_discovered_inside_bundle(tmp_path, monkeypatch):
    root = _release_resources(tmp_path, monkeypatch)
    monkeypatch.delenv("LIQUID_AGENT_RESOURCE_ROOT")
    monkeypatch.setenv("LIQUID_AGENT_PACKAGED", "1")
    monkeypatch.setattr(resources.sys, "executable", str(root / "native/liquid-agent"))
    assert resources.application_root() == root


def test_resource_root_rejects_relative_override(monkeypatch):
    monkeypatch.setenv("LIQUID_AGENT_RESOURCE_ROOT", "relative/resources")
    with pytest.raises(ValueError, match="absolute"):
        resources.application_root()


def test_packaged_config_resolves_without_source_checkout(tmp_path, monkeypatch):
    from liquidbiopsy_agent.config import Config
    _release_resources(tmp_path, monkeypatch)
    elsewhere = tmp_path / "outside-checkout"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert Config.load(Path("configs/default.yaml")).get("pipeline.retries") == 2


@pytest.mark.parametrize("fallback", ["../outside.yaml", "configs/outside-link.yaml"])
def test_packaged_config_fallback_cannot_escape_resolved_resource_root(tmp_path, monkeypatch, fallback):
    from liquidbiopsy_agent.config import Config
    root = _release_resources(tmp_path, monkeypatch)
    external = root.parent / "outside.yaml"
    external.write_text("synthetic_outside_fixture: true\n")
    if fallback == "configs/outside-link.yaml" and not file_symlink(root / "configs/outside-link.yaml", external):
        # Exercise the same resolved-root boundary with a real Windows
        # directory junction when this account cannot create file symlinks.
        directory_link(root / "configs/outside-directory-link", external.parent)
        fallback = "configs/outside-directory-link/outside.yaml"
    caller = tmp_path / "outside-checkout"
    caller.mkdir()
    monkeypatch.chdir(caller)
    with pytest.raises(ValueError, match="inside application resources"):
        Config.load(Path(fallback))
    assert external.read_text() == "synthetic_outside_fixture: true\n"


def test_packaged_config_keeps_explicit_existing_custom_files_and_internal_aliases(tmp_path, monkeypatch):
    from liquidbiopsy_agent.config import Config
    root = _release_resources(tmp_path, monkeypatch)
    alias = Path("configs/alias.yaml")
    if not file_symlink(root / alias, "default.yaml"):
        directory_link(root / "configs/alias-directory", root / "configs")
        alias = Path("configs/alias-directory/default.yaml")
    caller = tmp_path / "outside-checkout"
    caller.mkdir()
    custom = caller / "custom.yaml"
    custom.write_text("pipeline:\n  retries: 7\n")
    monkeypatch.chdir(caller)
    assert Config.load(alias).get("pipeline.retries") == 2
    assert Config.load(Path("custom.yaml")).get("pipeline.retries") == 7
    assert Config.load(custom).get("pipeline.retries") == 7


def test_packaged_skill_resources_use_bundle(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent.skills import get_default_skill_root
    root = _release_resources(tmp_path, monkeypatch)
    assert get_default_skill_root() == root / "skills"


def test_packaged_web_serves_bundle_and_does_not_query_source_updates(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from liquidbiopsy_agent.web.app import create_app
    root = _release_resources(tmp_path, monkeypatch)
    (root / "frontend/dist/assets").mkdir()
    import liquidbiopsy_agent.update as updater
    monkeypatch.setattr(updater, "check_for_update", lambda: pytest.fail("Packaged updates must not query source releases"))
    client = TestClient(create_app())
    assert client.get("/").text == "<html>Compiled workbench</html>"
    assert client.get("/api/system/health").json()["version"] == "0.1.0-early-access"
    result = client.get("/api/system/update").json()
    assert result["status"] == "manual_install"
    assert result["installation_type"] == "compiled"


def test_private_storage_explicit_path_and_marker(tmp_path, monkeypatch):
    _release_resources(tmp_path, monkeypatch)
    root = tmp_path / "private/user-data"
    configured = packaged.configure_user_storage(str(root))
    assert configured == root
    assert json.loads((root / packaged._USER_DATA_MARKER).read_text()) == {
        "schema_version": 1, "path": str(root),
    }
    assert (root / "credentials").is_dir()
    assert (root / "tasks").is_dir()
    assert (root / "skills").is_dir()
    original_identity = packaged.current_installation_id()
    assert original_identity and str(root) not in original_identity
    packaged.configure_user_storage(str(root))
    assert packaged.current_installation_id() == original_identity
    assert not (Path(__import__("os").environ["LIQUIDBIOPSY_CONFIG_DIR"]) / packaged._LAUNCHER_CONFIG).exists()


def test_storage_rejects_unrelated_or_bundle_directories(tmp_path, monkeypatch):
    root = _release_resources(tmp_path, monkeypatch)
    foreign = tmp_path / "research"
    foreign.mkdir()
    (foreign / "important.csv").write_text("patient,measurement\n")
    with pytest.raises(ValueError, match="dedicated"):
        packaged.configure_user_storage(str(foreign))
    with pytest.raises(ValueError, match="outside"):
        packaged.configure_user_storage(str(root.parent / "data"))
    assert (foreign / "important.csv").exists()


def test_saved_data_directory_missing_never_falls_back(tmp_path, monkeypatch):
    _release_resources(tmp_path, monkeypatch)
    monkeypatch.delenv("LIQUID_AGENT_USER_DATA_DIR", raising=False)
    monkeypatch.delenv("LIQUID_AGENT_INSTALLED_USER_DATA", raising=False)
    from liquidbiopsy_agent.user_storage import config_root
    record = config_root() / packaged._LAUNCHER_CONFIG
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"schema_version": 1, "user_data_dir": str(tmp_path / "missing/user-data")}))
    with pytest.raises(FileNotFoundError, match="unavailable"):
        packaged.configure_user_storage()
    assert not (record.parent / "LIQUID-Agent Data").exists()


@pytest.mark.parametrize("command", ["update", "uninstall"])
@pytest.mark.parametrize("prefix", [[], ["cli"]])
def test_packaged_lifecycle_never_runs_source_commands(monkeypatch, capsys, command, prefix):
    from liquidbiopsy_agent import cli
    monkeypatch.setattr(cli, "main", lambda: pytest.fail("Source lifecycle must not be called"))
    assert packaged.main([*prefix, command]) == 0
    output = capsys.readouterr().out
    assert "package" in output if command == "update" else "user data" in output


@pytest.mark.parametrize("arguments", [
    ["cli", "--help"], ["cli", "-h"], ["cli", "assay", "--help"],
    ["cli", "shell", "--help"], ["shell", "-h"],
    ["cli", "local-models", "--help"], ["cli", "local-models", "setup", "--help"],
])
def test_packaged_cli_help_does_not_initialize_or_create_storage(tmp_path, monkeypatch, capsys, arguments):
    _release_resources(tmp_path, monkeypatch)
    from liquidbiopsy_agent import user_storage
    monkeypatch.setattr(packaged, "configure_user_storage", lambda *args, **kwargs: pytest.fail("Help must not select storage"))
    monkeypatch.setattr(user_storage, "initialize", lambda *args, **kwargs: pytest.fail("Help must not initialize storage"))
    assert packaged.main(arguments) == 0
    assert "usage:" in capsys.readouterr().out
    assert not (tmp_path / "user-config").exists()
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize("dependency,missing_module", [
    ("pandas", "pydoc"), ("jinja2", "jinja2.tests"),
    ("langgraph.store.memory", "langchain_core.embeddings.embeddings"),
    ("anndata", "deprecated"),
])
def test_doctor_preserves_safe_per_dependency_import_diagnostics(tmp_path, monkeypatch, dependency, missing_module):
    _release_resources(tmp_path, monkeypatch)
    synthetic_secret = "synthetic-test-secret-not-a-real-key"
    monkeypatch.setenv("SYNTHETIC_API_KEY", synthetic_secret)
    def import_dependency(name):
        if name == dependency:
            raise ModuleNotFoundError(
                f"No module named '{missing_module}'; library '/synthetic/private path/module.py'; token={synthetic_secret}",
                name=missing_module,
            )
        return SimpleNamespace()
    monkeypatch.setattr(packaged.importlib, "import_module", import_dependency)
    result = packaged.doctor()
    assert result["status"] == "incomplete"
    assert result["dependencies"][dependency] is False
    assert result["dependencies"]["numpy"] is True
    assert result["dependencies"]["jinja2"] is (dependency != "jinja2")
    assert result["dependencies"]["anndata"] is (dependency != "anndata")
    assert result["dependencies"]["deprecated"] is True
    assert result["dependencies"]["wrapt"] is True
    error = result["dependency_errors"][dependency]
    assert error["type"] == "ModuleNotFoundError"
    assert error["missing_module"] == missing_module
    assert missing_module in error["message"]
    assert synthetic_secret not in error["message"]
    assert "/synthetic/private path" not in error["message"]
    assert "<path>" in error["message"] and "<redacted>" in error["message"]


def test_doctor_ordinary_dependency_imports_leave_private_storage_and_font_cache_uncreated(tmp_path, monkeypatch):
    _release_resources(tmp_path, monkeypatch)
    from liquidbiopsy_agent import user_storage
    monkeypatch.setattr(user_storage, "initialize", lambda *args, **kwargs: pytest.fail("Doctor must not initialize storage"))
    monkeypatch.setattr(packaged, "configure_user_storage", lambda *args, **kwargs: pytest.fail("Doctor must not configure storage"))
    font_cache = tmp_path / "uncreated-font-cache"
    monkeypatch.setenv("MPLCONFIGDIR", str(font_cache))
    result = packaged.doctor()
    assert all(result["dependencies"][name] for name in ("anndata", "deprecated", "wrapt")), result["dependency_errors"]
    assert not (tmp_path / "user-config").exists()
    assert not (tmp_path / "data").exists()
    assert not font_cache.exists()


def test_macos_first_run_chooses_dedicated_child(monkeypatch):
    observed = []
    def run(command, **kwargs):
        observed.append(command)
        return SimpleNamespace(returncode=0, stdout="/Users/test/Research/\n")
    monkeypatch.setattr(packaged.subprocess, "run", run)
    assert packaged._choose_macos_user_data_directory() == str(Path("/Users/test/Research") / "LIQUID-Agent Data")
    assert observed[0][0] == "/usr/bin/osascript"


def test_no_open_server_uses_explicit_port_and_storage(tmp_path, monkeypatch):
    _release_resources(tmp_path, monkeypatch)
    configured = []
    observed = []
    monkeypatch.setattr(packaged, "configure_user_storage", lambda path, interactive: configured.append((path, interactive)))
    import uvicorn
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: observed.append(kwargs))
    monkeypatch.setattr(packaged.webbrowser, "open", lambda *args: pytest.fail("--no-open must not launch a browser"))
    assert packaged.main(["web", "--port", "19387", "--no-open", "--user-data-dir", str(tmp_path / "private")]) == 0
    assert configured == [(str(tmp_path / "private"), False)]
    assert observed == [{"host": "127.0.0.1", "port": 19387, "reload": False}]


def test_web_reopens_port_after_clean_tcp_shutdown(tmp_path, monkeypatch):
    _release_resources(tmp_path, monkeypatch)
    monkeypatch.setattr(packaged, "configure_user_storage", lambda *args, **kwargs: None)
    import uvicorn
    started = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: started.append(kwargs))
    # Reproduce the server side of a graceful connection shutdown rather than
    # mocking socket.bind: the old port is free but still has a TIME_WAIT peer.
    with socket.socket() as listener, socket.socket() as client:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        assert port != 8765
        listener.listen()
        client.connect(("127.0.0.1", port))
        connection, _ = listener.accept()
        with connection:
            connection.shutdown(socket.SHUT_WR)
            assert client.recv(1) == b""
        client.close()
        listener.close()
    if os.name != "nt":
        # POSIX exposes this TIME_WAIT conflict without reuse. Windows can
        # release it sooner; both platforms still exercise the real reopen.
        with socket.socket() as old_probe:
            with pytest.raises(OSError):
                old_probe.bind(("127.0.0.1", port))
    assert packaged.main(["web", "--port", str(port), "--no-open"]) == 0
    assert started == [{"host": "127.0.0.1", "port": port, "reload": False}]


def test_web_reuse_does_not_take_port_from_live_service(tmp_path, monkeypatch):
    _release_resources(tmp_path, monkeypatch)
    monkeypatch.setattr(packaged, "configure_user_storage", lambda *args, **kwargs: None)
    import uvicorn
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: pytest.fail("Must not launch on another service's port"))
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        assert port != 8765
        listener.listen()
        with pytest.raises(ValueError, match="already in use"):
            packaged._web(["--port", str(port), "--no-open"])

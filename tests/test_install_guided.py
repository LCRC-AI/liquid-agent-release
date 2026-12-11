"""Checks for source ZIP setup. The optional full download runs on dedicated CI workers."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def guided(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import install_guided
    return install_guided


def _entry():
    if os.name == "nt":
        return ["cmd.exe", "/d", "/c", "install_liquid_agent_windows.cmd"]
    # The Finder wrapper uses the existing manual path when stdin is redirected.
    return ["bash", "scripts/install_guided.sh"]


def _environment(tmp_path):
    home = tmp_path / "Test Home"
    home.mkdir()
    return dict(os.environ, HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home / "Local"),
                LIQUID_AGENT_GLOBAL_BIN=str(home / "commands"), LIQUID_AGENT_NO_OPEN="1",
                LIQUID_AGENT_ENV="", LIQUID_AGENT_PYTHON="")


def test_decline_does_not_install(tmp_path):
    env = _environment(tmp_path)
    result = subprocess.run(_entry(), cwd=ROOT, env=env, input="n\n", capture_output=True,
                            text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "Setup cancelled" in result.stdout
    assert not Path(env["LIQUID_AGENT_GLOBAL_BIN"]).exists()
    assert not (Path(env["HOME"]) / ".local/share/liquid-agent/runtime").exists()
    assert not (Path(env["LOCALAPPDATA"]) / "liquidbiopsy_agent/runtime").exists()


def test_failed_node_verification_does_not_install(guided, tmp_path, monkeypatch):
    def corrupt(args, **_):
        Path(args[args.index("--output") + 1]).write_bytes(b"damaged archive")
    monkeypatch.setattr(subprocess, "run", corrupt)
    with pytest.raises(ValueError, match="verification failed"):
        guided.node_tools(tmp_path)
    assert not list(tmp_path.iterdir())


def test_windows_codex_retries_at_its_final_path(guided, tmp_path, monkeypatch):
    destination = tmp_path / f"codex-{guided.CODEX_VERSION}"
    attempts = []
    def prepare(prefix, npm, env):
        attempts.append(prefix)
        assert prefix == destination and prefix.is_dir()
        if len(attempts) == 1:
            raise OSError("interrupted installation")
        (prefix / "codex.exe").touch()

    monkeypatch.setattr(guided.sys, "platform", "win32")
    monkeypatch.setattr(guided, "install_codex", prepare)
    monkeypatch.setattr(guided, "codex_binary", lambda prefix: prefix / "codex.exe")
    with pytest.raises(OSError, match="interrupted"):
        guided.codex_tool(tmp_path, Path("npm.cmd"), {})
    for _ in range(2):
        assert guided.codex_tool(tmp_path, Path("npm.cmd"), {}).is_file()
    assert attempts == [destination, destination]
    assert list(tmp_path.iterdir()) == [destination]


def test_reuse_data_and_reject_unrelated_directory(guided, tmp_path, monkeypatch):
    selected = tmp_path.resolve() / "My Data"
    (selected / "behavior-learning").mkdir(parents=True)
    (selected / "local_model_downloads.json").write_text("{}")
    history = selected / "shell_history.txt"
    history.write_text("+/help\n")
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert guided.select_data({"user_data_dir": str(selected)}) == str(selected)
    assert history.read_text() == "+/help\n"
    history.unlink()
    history.mkdir()
    with pytest.raises(SystemExit):
        guided.select_data({"user_data_dir": str(selected)})
    history.rmdir()
    (selected / "unrelated").touch()
    monkeypatch.setattr("builtins.input", lambda _: f'"{selected}"')
    with pytest.raises(SystemExit):
        guided.select_data({})


def test_reject_other_checkout_before_dependencies(guided, tmp_path, monkeypatch):
    commands = tmp_path / "commands"
    commands.mkdir()
    monkeypatch.delenv("LIQUID_AGENT_COMMAND_DIR", raising=False)
    monkeypatch.setenv("LIQUID_AGENT_GLOBAL_BIN", str(commands))
    receipt = commands / ".liquid-agent-install.json"
    original = '{"schema_version":1,"repo_root":"another checkout"}'
    receipt.write_text(original)
    with pytest.raises(ValueError, match="update guide"):
        guided.main(tmp_path)
    assert receipt.read_text() == original
    assert not (tmp_path / "setup.lock").exists()
    assert not (tmp_path / "environment").exists()


def test_python_version_does_not_require_setup():
    from liquidbiopsy_agent.resources import application_version
    result = subprocess.run([sys.executable, "-m", "liquidbiopsy_agent.cli", "--version"],
                            capture_output=True, text=True, check=True, timeout=30)
    assert result.stdout.strip() == application_version()


def test_installed_commands_keep_private_tools_after_update(guided, tmp_path, monkeypatch):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js required")
    commands = tmp_path / "command directory"
    source = tmp_path / "test source"
    launcher = source / "frontend/bin/liquid-agent.mjs"
    launcher.parent.mkdir(parents=True)
    launcher.write_text("""import {delimiter} from 'node:path';
console.log(JSON.stringify([process.env.LIQUID_AGENT_CODEX_BIN,
  process.env.LIQUID_AGENT_PYTHON, ...process.env.PATH.split(delimiter).slice(0, 2)]));
""")
    monkeypatch.setattr(guided.install, "ROOT", source)
    monkeypatch.setenv("LIQUID_AGENT_GLOBAL_BIN", str(commands))
    codex = str(tmp_path / "private tools" / "codex")
    data = str(tmp_path / "data")
    guided.install.bind_commands(node, {"LIQUID_AGENT_USER_DATA_DIR": data,
                                        "LIQUID_AGENT_MANAGED_CODEX": codex})
    (commands / ".liquid-agent-install.json").write_text(json.dumps(
        dict(schema_version=1, repo_root=str(source), python=sys.executable, user_data_dir=data)))
    env = os.environ.copy()
    env.pop("LIQUID_AGENT_CODEX_BIN", None)
    call = (["cmd", "/d", "/c", "liquid-agent.cmd"] if os.name == "nt" else [str(commands / "liquid-agent")])
    for updated in (False, True):
        if updated:
            shutil.copy2(ROOT / "scripts/update_launcher.mjs", commands / "liquid-agent-launch.mjs")
        for override in ("", "custom-codex"):
            result = subprocess.run(call, cwd=commands, env={**env, "LIQUID_AGENT_CODEX_BIN": override},
                                    capture_output=True, text=True, check=True, timeout=30)
            actual, python, node_bin, python_bin = json.loads(result.stdout)
            assert actual == (override or codex)
            assert Path(python) == Path(sys.executable)
            assert Path(node_bin).resolve() in {Path(node).parent.resolve(), Path(node).resolve().parent}
            assert Path(python_bin) == Path(sys.executable).parent


@pytest.mark.skipif(os.getenv("LIQUID_AGENT_TEST_DOWNLOADS") != "1", reason="full network setup on disposable CI")
def test_download_install_and_open_workbench(tmp_path):
    env = _environment(tmp_path)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    assert port != 8765
    base = f"http://127.0.0.1:{port}"
    log = tmp_path / "setup.log"
    with log.open("wb") as stream, subprocess.Popen(
        _entry(), cwd=ROOT, env={**env, "PORT": str(port)}, stdin=subprocess.PIPE,
        stdout=stream, stderr=subprocess.STDOUT,
    ) as process:
        try:
            deadline = time.monotonic() + 1200
            for prompt, answer in [("Continue with the download", b"y\n"), ("Press Enter to use", b"\n"),
                                   ("browser auto-open disabled", None)]:
                while prompt not in log.read_text(errors="replace"):
                    if process.poll() is not None or time.monotonic() > deadline:
                        pytest.fail(log.read_text(errors="replace")[-4000:])
                    time.sleep(0.25)
                if answer:
                    process.stdin.write(answer)
                    process.stdin.flush()
            with urllib.request.urlopen(base + "/api/system/health", timeout=10) as response:
                from liquidbiopsy_agent.resources import application_version
                assert json.load(response)["version"] == application_version()
            for language in ("en", "zh"):
                with urllib.request.urlopen(base + f"/docs/{language}/getting-started/installation/", timeout=10) as response:
                    assert response.status == 200
            urllib.request.urlopen(base + "/api/system/page-close?client_id=test", timeout=10).close()
            assert process.wait(timeout=120) == 0
        finally:
            if process.poll() is None:
                process.kill()

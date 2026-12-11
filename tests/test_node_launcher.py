from __future__ import annotations

import os
import pty
import select
import signal
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.request
from pathlib import Path

import pytest


def _node_path() -> str:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not available")
    return node


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def test_version_matches_python_package_without_starting_a_service():
    root = _repo_root()
    version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    result = subprocess.run(
        [_node_path(), str(root / "frontend/bin/liquid-agent.mjs"), "--version"],
        cwd=root.parent,
        env={**os.environ, "LIQUID_AGENT_PYTHON": "/missing/python"},
        capture_output=True, text=True, timeout=10, check=True,
    )
    assert result.stdout.strip() == version


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _port_is_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", int(port))) == 0


def _launcher_env(*, invoked_as: str | None = None) -> dict[str, str]:
    env = {
        **os.environ,
        "LIQUID_AGENT_NO_BANNER": "1",
        "LIQUID_AGENT_PYTHON": os.environ.get("LIQUID_AGENT_PYTHON", sys.executable),
    }
    if invoked_as:
        env["LIQUID_AGENT_INVOKED_AS"] = invoked_as
    return env


def _wait_for_health(port: int, *, timeout: float = 35.0) -> None:
    deadline = time.time() + timeout
    url = f"http://127.0.0.1:{port}/api/system/health"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise AssertionError(f"Timed out waiting for {url}")


def _wait_for_log_line(log_path: Path, needle: str, *, timeout: float = 10.0) -> str:
    deadline = time.time() + timeout
    while time.time() < deadline:
        text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        for line in text.splitlines():
            if needle in line:
                return line
        time.sleep(0.2)
    raise AssertionError(f"Timed out waiting for {needle!r} in {log_path}")


def _terminate_process_group(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if hasattr(os, "killpg"):
        os.killpg(process.pid, signal.SIGTERM)
    else:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        if hasattr(os, "killpg"):
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        process.wait(timeout=5)


def _read_pty_until(master_fd: int, process: subprocess.Popen[bytes], needles: tuple[str, ...], *, timeout: float) -> str:
    chunks = bytearray()
    deadline = time.time() + timeout
    while time.time() < deadline:
        ready, _, _ = select.select([master_fd], [], [], 0.2)
        if master_fd in ready:
            try:
                chunk = os.read(master_fd, 8192)
            except OSError:
                break
            if not chunk:
                break
            chunks.extend(chunk)
            text = chunks.decode("utf-8", errors="replace")
            if any(needle in text for needle in needles):
                return text
        if process.poll() is not None:
            break
    return chunks.decode("utf-8", errors="replace")


def _start_launcher(
    *args: str,
    port: int | None = None,
    invoked_as: str | None = None,
    extra_env: dict[str, str] | None = None,
) -> tuple[subprocess.Popen[str], Path]:
    repo = _repo_root()
    log_file = tempfile.NamedTemporaryFile(prefix=f"liquid-agent-launch-{port}-", suffix=".log", delete=False)
    log_path = Path(log_file.name)
    log_file.close()
    env = {
        **_launcher_env(invoked_as=invoked_as),
        "LIQUID_AGENT_NO_OPEN": "1",
        "LIQUIDBIOPSY_LLM_PROVIDER": "none",
        **(extra_env or {}),
    }
    port_args = ["--port", str(port)] if port is not None else []
    process = subprocess.Popen(
        [_node_path(), str(repo / "frontend" / "bin" / "liquid-agent.mjs"), *args, *port_args],
        cwd=repo,
        env=env,
        text=True,
        stdout=log_path.open("w", encoding="utf-8"),
        stderr=subprocess.STDOUT,
        start_new_session=hasattr(os, "killpg"),
    )
    return process, log_path


def _run_launcher(*args: str, invoked_as: str | None = None) -> subprocess.CompletedProcess[str]:
    repo = _repo_root()
    return subprocess.run(
        [_node_path(), str(repo / "frontend" / "bin" / "liquid-agent.mjs"), *args],
        cwd=repo,
        env=_launcher_env(invoked_as=invoked_as),
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )


def _write_fake_conda(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\necho fake conda should not run >&2\nexit 99\n", encoding="utf-8")
    path.chmod(0o755)


@pytest.mark.parametrize(
    "args",
    [
        ("--help",),
        ("web", "--help"),
        ("wiki", "--help"),
        ("client", "--help"),
    ],
)
def test_node_launcher_help_exits_without_starting_services(args: tuple[str, ...]) -> None:
    result = _run_launcher(*args)

    assert result.returncode == 0
    assert "Usage" in result.stdout
    assert "liquid-agent client" in result.stdout
    assert "liquid-agent skills" in result.stdout
    assert "unknown browser arguments" not in result.stderr
    assert "starting local web console" not in result.stdout + result.stderr


def test_node_launcher_alias_help_exits_without_starting_services() -> None:
    result = _run_launcher("--help", invoked_as="liquid-client")

    assert result.returncode == 0
    assert "Usage" in result.stdout
    assert "liquid-client" in result.stdout
    assert "starting local web console" not in result.stdout + result.stderr


def test_node_launcher_supports_assistant_plan_alias(tmp_path: Path) -> None:
    dataset = tmp_path / "demo_dataset"
    dataset.mkdir()
    (dataset / "fragments.bed").write_text("chr1\t10\t90\tS1\nchr1\t110\t190\tS2\n", encoding="utf-8")

    repo = _repo_root()
    result = subprocess.run(
        [
            _node_path(),
            str(repo / "frontend" / "bin" / "liquid-agent.mjs"),
            "assistant",
            "plan",
            str(dataset),
            "--no-execute",
            "--llm-provider",
            "none",
        ],
        cwd=repo,
        env={**_launcher_env(), "LIQUIDBIOPSY_LLM_PROVIDER": "none"},
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Task plan:" in result.stdout
    assert "Non-interactive stdin detected; stopping after planning." not in result.stderr
    assert "unrecognized arguments" not in result.stderr


def test_node_launcher_infers_conda_env_from_entrypoint_path(tmp_path: Path) -> None:
    repo = _repo_root()
    fake_bin = tmp_path / "miniconda3" / "envs" / "demo_env" / "bin"
    fake_bin.mkdir(parents=True)
    launcher_copy = fake_bin / "liquid-agent.mjs"
    launcher_copy.write_text((repo / "frontend" / "bin" / "liquid-agent.mjs").read_text(encoding="utf-8"), encoding="utf-8")

    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "CONDA_DEFAULT_ENV",
            "CONDA_PREFIX",
            "LIQUID_AGENT_ALREADY_IN_ENV",
            "LIQUID_AGENT_ENV",
            "LIQUID_AGENT_PYTHON",
        }
    }
    env["LIQUID_AGENT_LAUNCH_DEBUG"] = "1"
    result = subprocess.run(
        [_node_path(), str(launcher_copy)],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )

    assert result.returncode == 0
    assert '"envName": "demo_env"' in result.stdout
    assert '"directPythonConfigured": false' in result.stdout


@pytest.mark.parametrize("args", [("client", "--no-open"), ("llm-configure", "--list-keys")])
def test_node_launcher_preserves_caller_key_across_conda(tmp_path: Path, args: tuple[str, ...]) -> None:
    repo = _repo_root()
    fake_conda = tmp_path / "conda"
    fake_conda.write_text(
        f"#!{sys.executable}\n"
        "import os\n"
        "os.environ['OPENAI_API_KEY'] = 'stale-conda-key'\n"
        "from liquidbiopsy_agent.agent.llm import LLMClient\n"
        "assert LLMClient(provider='openai').api_key == 'caller-test-key'\n"
        "print('caller key preserved without logging its value')\n",
        encoding="utf-8",
    )
    fake_conda.chmod(0o755)
    env = {key: value for key, value in os.environ.items() if key not in {
        "LIQUID_AGENT_PYTHON", "LIQUID_AGENT_ALREADY_IN_ENV", "CONDA_PREFIX",
        "CONDA_DEFAULT_ENV", "LIQUID_AGENT_INHERITED_OPENAI_API_KEY",
    }}
    env.update({
        "CONDA_EXE": str(fake_conda), "LIQUID_AGENT_ENV": "test_env",
        "LIQUIDBIOPSY_CONFIG_DIR": str(tmp_path / "config"),
        "PYTHONPATH": str(repo / "src"), "OPENAI_API_KEY": "caller-test-key",
    })
    result = subprocess.run(
        [_node_path(), str(repo / "frontend" / "bin" / "liquid-agent.mjs"), *args],
        cwd=repo, env=env, text=True, capture_output=True, timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert "caller key preserved" in result.stdout
    assert "caller-test-key" not in result.stdout + result.stderr


def test_install_script_writes_node_owned_command_shims(tmp_path: Path) -> None:
    repo = _repo_root()
    target_bin = tmp_path / "bin"
    env = {
        **os.environ,
        "LIQUID_AGENT_GLOBAL_BIN": str(target_bin),
        "LIQUID_AGENT_SKIP_DEPENDENCY_INSTALL": "1",
        "LIQUID_AGENT_NO_BANNER": "1",
    }
    if "LIQUID_AGENT_ENV" not in env and env.get("CONDA_DEFAULT_ENV") in {None, "", "base"}:
        env["LIQUID_AGENT_PYTHON"] = sys.executable

    installed = subprocess.run(
        ["bash", str(repo / "scripts" / "install_liquid_agent_cli.sh"), "--user-data-dir", str(tmp_path / "user-data")],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )

    assert installed.returncode == 0, installed.stdout + installed.stderr
    assert "Skipping dependency installation" in installed.stdout
    for command_name in ["liquid-agent", "liquid-agt", "liq", "liquid-web", "liquid-portal", "liquid-client", "liquidbiopsy-agent"]:
        shim = target_bin / command_name
        assert shim.is_file(), command_name
        text = shim.read_text(encoding="utf-8")
        assert "LIQUID_AGENT_INVOKED_AS" in text
        assert "liquid-agent-launch.mjs" in text
        assert "frontend/bin/liquid-agent.mjs" in (target_bin / "liquid-agent-launch.mjs").read_text()

    result = subprocess.run(
        [str(target_bin / "liquid-agent"), "--help"],
        cwd=repo,
        env={**env, "LIQUID_AGENT_NO_BANNER": "1"},
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0
    assert "liquid-agent web" in result.stdout
    assert "starting local web console" not in result.stdout + result.stderr


def test_install_script_captures_active_conda_env_in_global_shim(tmp_path: Path) -> None:
    repo = _repo_root()
    target_bin = tmp_path / "bin"
    fake_conda = tmp_path / "miniconda3" / "bin" / "conda"
    fake_prefix = Path(sys.prefix)
    _write_fake_conda(fake_conda)

    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "CONDA_DEFAULT_ENV",
            "CONDA_EXE",
            "CONDA_PREFIX",
            "LIQUID_AGENT_ENV",
            "LIQUID_AGENT_PYTHON",
        }
    }
    env.update(
        {
            "CONDA_EXE": str(fake_conda),
            "CONDA_DEFAULT_ENV": "investor_demo_env",
            "CONDA_PREFIX": str(fake_prefix),
            "LIQUID_AGENT_GLOBAL_BIN": str(target_bin),
            "LIQUID_AGENT_SKIP_DEPENDENCY_INSTALL": "1",
        }
    )

    installed = subprocess.run(
        ["bash", str(repo / "scripts" / "install_liquid_agent_cli.sh"), "--user-data-dir", str(tmp_path / "user-data")],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )

    assert installed.returncode == 0, installed.stdout + installed.stderr
    assert f"Environment: {fake_prefix}" in installed.stdout
    shim = target_bin / "liquid-agent-launch.mjs"
    text = shim.read_text(encoding="utf-8")
    assert str(fake_conda) in text and str(fake_prefix) in text
    assert "'--prefix', config.prefix" in text


def test_install_script_explicit_env_overrides_current_conda_env(tmp_path: Path) -> None:
    repo = _repo_root()
    target_bin = tmp_path / "bin"
    fake_conda = tmp_path / "miniconda3" / "bin" / "conda"
    _write_fake_conda(fake_conda)

    # Simulate conda's environment selection and execute the real shared installer.
    fake_conda.write_text(
        f'#!{sys.executable}\nimport os,sys\n'
        'assert sys.argv[1:5] == ["run", "--no-capture-output", "-n", "chosen_user_env"]\n'
        'os.environ["CONDA_DEFAULT_ENV"] = "chosen_user_env"\n'
        f'os.environ["CONDA_PREFIX"] = {sys.prefix!r}\n'
        f'os.execv({sys.executable!r}, [{sys.executable!r}] + sys.argv[6:])\n', encoding='utf-8')

    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"CONDA_DEFAULT_ENV", "CONDA_EXE", "CONDA_PREFIX", "LIQUID_AGENT_ENV", "LIQUID_AGENT_PYTHON"}
    }
    env.update(
        {
            "CONDA_EXE": str(fake_conda),
            "CONDA_DEFAULT_ENV": "wrong_current_env",
            "CONDA_PREFIX": str(tmp_path / "miniconda3" / "envs" / "wrong_current_env"),
            "LIQUID_AGENT_ENV": "chosen_user_env",
            "LIQUID_AGENT_GLOBAL_BIN": str(target_bin),
            "LIQUID_AGENT_SKIP_DEPENDENCY_INSTALL": "1",
        }
    )

    installed = subprocess.run(
        ["bash", str(repo / "scripts" / "install_liquid_agent_cli.sh"), "--user-data-dir", str(tmp_path / "user-data")],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )

    assert installed.returncode == 0, installed.stdout + installed.stderr
    assert f"Environment: {sys.prefix}" in installed.stdout
    shim_text = (target_bin / "liquid-agent-launch.mjs").read_text(encoding="utf-8")
    assert str(fake_conda) in shim_text
    assert "wrong_current_env" not in shim_text


@pytest.mark.parametrize(
    ("label", "args", "invoked_as", "expects_agent_hash"),
    [
        ("liquid-agent", (), None, True),
        ("liquid-agt", (), "liquid-agt", True),
        ("liq", (), "liq", True),
        ("liquid-agent web", ("web",), None, True),
        ("liquid-agent web --no-open", ("web", "--no-open"), None, True),
        ("liquid-agent portal", ("portal",), None, False),
        ("liquid-agent wiki", ("wiki",), None, False),
        ("liquid-agt wiki", ("wiki",), "liquid-agt", False),
        ("liq wiki", ("wiki",), "liq", False),
        ("liquid-portal", (), "liquid-portal", False),
        ("liquid-agent client", ("client",), None, True),
        ("liquid-web", (), "liquid-web", True),
        ("liquid-client", (), "liquid-client", True),
    ],
)
def test_node_launcher_browser_commands_open_expected_routes(
    label: str,
    args: tuple[str, ...],
    invoked_as: str | None,
    expects_agent_hash: bool,
) -> None:
    port = _free_port()
    process, log_path = _start_launcher(*args, port=port if expects_agent_hash else None, invoked_as=invoked_as)
    try:
        if not expects_agent_hash:
            assert process.wait(timeout=15) == 0
            assert "https://lcrc-ai.github.io/liquid-agent-wiki/" in _wait_for_log_line(log_path, "[liquid-agent] open ")
            assert not _port_is_open(port)
            return
        _wait_for_health(port)
        line = _wait_for_log_line(log_path, "browser auto-open disabled; open")
        assert f"http://127.0.0.1:{port}/?fresh=" in line, label
        assert ("#/agent" in line) is expects_agent_hash, line
    finally:
        _terminate_process_group(process)
        log_path.unlink(missing_ok=True)


def test_hosted_wiki_keeps_existing_local_service_running() -> None:
    port = _free_port()
    service, service_log = _start_launcher("web", port=port)
    wiki = None
    wiki_log = None
    try:
        _wait_for_health(port)
        wiki, wiki_log = _start_launcher(
            "wiki", extra_env={"LIQUID_AGENT_RETURN_AFTER_OPEN": "1"},
        )
        assert wiki.wait(timeout=15) == 0
        line = _wait_for_log_line(wiki_log, "[liquid-agent] open ")
        assert "https://lcrc-ai.github.io/liquid-agent-wiki/" in line
        assert service.poll() is None
        _wait_for_health(port)
    finally:
        if wiki is not None:
            _terminate_process_group(wiki)
        if wiki_log is not None:
            wiki_log.unlink(missing_ok=True)
        _terminate_process_group(service)
        service_log.unlink(missing_ok=True)


def test_node_launcher_keeps_service_alive_until_page_watch_disconnects() -> None:
    port = _free_port()
    process, log_path = _start_launcher("client", port=port)
    response = None
    try:
        _wait_for_health(port)
        response = urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/system/page-watch?client_id=lifecycle-test",
            timeout=5,
        )
        assert response.status == 200

        time.sleep(6)
        assert process.poll() is None, "service exited while the page-watch connection was still open"

        response.close()
        deadline = time.time() + 12
        while time.time() < deadline and process.poll() is None:
            time.sleep(0.25)
        assert process.poll() is not None, "service did not exit after the only page disconnected"
    finally:
        if response is not None:
            response.close()
        _terminate_process_group(process)
        log_path.unlink(missing_ok=True)


def test_node_launcher_exits_after_explicit_page_close_without_page_watch() -> None:
    port = _free_port()
    process, log_path = _start_launcher("client", port=port)
    try:
        _wait_for_health(port)
        urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/system/page-close?client_id=unload-only",
            timeout=5,
        ).close()

        deadline = time.time() + 12
        while time.time() < deadline and process.poll() is None:
            time.sleep(0.25)
        assert process.poll() is not None, "service did not exit after an explicit page-close beacon"
    finally:
        _terminate_process_group(process)
        log_path.unlink(missing_ok=True)


def test_node_launcher_sigterm_stops_python_backend() -> None:
    port = _free_port()
    process, log_path = _start_launcher("client", port=port)
    try:
        _wait_for_health(port)
        os.kill(process.pid, signal.SIGTERM)

        deadline = time.time() + 12
        while time.time() < deadline and process.poll() is None:
            time.sleep(0.25)
        assert process.poll() is not None, "launcher did not exit after SIGTERM"

        deadline = time.time() + 8
        while time.time() < deadline and _port_is_open(port):
            time.sleep(0.25)
        assert not _port_is_open(port), "Python backend stayed alive after launcher SIGTERM"
    finally:
        _terminate_process_group(process)
        log_path.unlink(missing_ok=True)


def test_node_launcher_stale_page_record_does_not_block_last_live_page_close() -> None:
    port = _free_port()
    process, log_path = _start_launcher("client", port=port, extra_env={"LIQUID_AGENT_PAGE_STALE_SECONDS": "8"})
    response = None
    try:
        _wait_for_health(port)
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/system/page-open?client_id=stale-record",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(request, timeout=5).close()
        response = urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/system/page-watch?client_id=live-page",
            timeout=5,
        )
        assert response.status == 200

        time.sleep(10)
        assert process.poll() is None, "service treated an active page-watch connection as user inactivity"

        response.close()
        deadline = time.time() + 12
        while time.time() < deadline and process.poll() is None:
            time.sleep(0.25)
        assert process.poll() is not None, "stale page record blocked shutdown after the last live page closed"
    finally:
        if response is not None:
            response.close()
        _terminate_process_group(process)
        log_path.unlink(missing_ok=True)


def test_node_launcher_attach_mode_preserves_page_close_shutdown() -> None:
    port = _free_port()
    process, log_path = _start_launcher("web", port=port)
    attach_log = tempfile.NamedTemporaryFile(prefix=f"liquid-agent-attach-{port}-", suffix=".log", delete=False)
    attach_log_path = Path(attach_log.name)
    attach_log.close()
    attach_process: subprocess.Popen[str] | None = None
    try:
        _wait_for_health(port)
        repo = _repo_root()
        attach_process = subprocess.Popen(
            [
                _node_path(),
                str(repo / "frontend" / "bin" / "liquid-agent.mjs"),
                "web",
                "--port",
                str(port),
            ],
            cwd=repo,
            env={
                **_launcher_env(),
                "LIQUID_AGENT_NO_OPEN": "1",
                "LIQUIDBIOPSY_LLM_PROVIDER": "none",
            },
            text=True,
            stdout=attach_log_path.open("w", encoding="utf-8"),
            stderr=subprocess.STDOUT,
            start_new_session=hasattr(os, "killpg"),
        )
        _wait_for_log_line(attach_log_path, "attached to the existing web console", timeout=15)

        response = urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/system/page-watch?client_id=attach-lifecycle",
            timeout=5,
        )
        response.close()

        deadline = time.time() + 14
        while time.time() < deadline and (process.poll() is None or attach_process.poll() is None or _port_is_open(port)):
            time.sleep(0.25)

        assert process.poll() is not None, "existing service did not stop after attach-mode page close"
        assert attach_process.poll() is not None, "attach-mode launcher did not exit after the service stopped"
    finally:
        if attach_process is not None:
            _terminate_process_group(attach_process)
        _terminate_process_group(process)
        log_path.unlink(missing_ok=True)
        attach_log_path.unlink(missing_ok=True)


def test_node_launcher_attach_sigterm_stops_existing_service() -> None:
    port = _free_port()
    process, log_path = _start_launcher("web", port=port)
    attach_log = tempfile.NamedTemporaryFile(prefix=f"liquid-agent-attach-sigterm-{port}-", suffix=".log", delete=False)
    attach_log_path = Path(attach_log.name)
    attach_log.close()
    attach_process: subprocess.Popen[str] | None = None
    try:
        _wait_for_health(port)
        repo = _repo_root()
        attach_process = subprocess.Popen(
            [
                _node_path(),
                str(repo / "frontend" / "bin" / "liquid-agent.mjs"),
                "web",
                "--port",
                str(port),
            ],
            cwd=repo,
            env={
                **_launcher_env(),
                "LIQUID_AGENT_NO_OPEN": "1",
                "LIQUIDBIOPSY_LLM_PROVIDER": "none",
            },
            text=True,
            stdout=attach_log_path.open("w", encoding="utf-8"),
            stderr=subprocess.STDOUT,
            start_new_session=hasattr(os, "killpg"),
        )
        _wait_for_log_line(attach_log_path, "attached to the existing web console", timeout=15)

        if hasattr(os, "killpg"):
            os.killpg(attach_process.pid, signal.SIGTERM)
        else:
            attach_process.terminate()

        deadline = time.time() + 12
        while time.time() < deadline and (process.poll() is None or attach_process.poll() is None or _port_is_open(port)):
            time.sleep(0.25)

        assert attach_process.poll() is not None, "attach-mode launcher did not exit after SIGTERM"
        assert process.poll() is not None, "existing service stayed alive after attach-mode SIGTERM"
        assert not _port_is_open(port), "backend port stayed open after attach-mode SIGTERM"
    finally:
        if attach_process is not None:
            _terminate_process_group(attach_process)
        _terminate_process_group(process)
        log_path.unlink(missing_ok=True)
        attach_log_path.unlink(missing_ok=True)


def test_node_launcher_does_not_exit_before_any_page_opens() -> None:
    port = _free_port()
    process, log_path = _start_launcher("client", port=port)
    try:
        _wait_for_health(port)
        _wait_for_log_line(log_path, "browser auto-open disabled; open")

        time.sleep(8)

        assert process.poll() is None, "service exited even though no browser page had opened or closed"
    finally:
        _terminate_process_group(process)
        log_path.unlink(missing_ok=True)


@pytest.mark.skipif(not hasattr(os, "setsid"), reason="pty shell smoke requires POSIX process groups")
@pytest.mark.parametrize("command", ["cli", "shell"])
def test_node_launcher_terminal_shell_smoke_guides_and_exits(command: str) -> None:
    repo = _repo_root()
    master, slave = pty.openpty()
    env = {
        **_launcher_env(),
        "LIQUIDBIOPSY_LLM_PROVIDER": "none",
        "LIQUID_AGENT_STARTUP_VERBOSE": "0",
        "TERM": "xterm-256color",
    }
    process: subprocess.Popen[bytes] | None = None
    output = ""
    try:
        process = subprocess.Popen(
            [_node_path(), str(repo / "frontend" / "bin" / "liquid-agent.mjs"), command],
            cwd=repo,
            env=env,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            start_new_session=True,
        )
        os.close(slave)
        slave = -1
        output += _read_pty_until(master, process, ("Liquid Agent Ready", "liquid-agent[assistant]>"), timeout=30)
        os.write(master, b"hello\r")
        output += _read_pty_until(master, process, ("Suggested next step", "active workspace", "dataset folder"), timeout=30)
        os.write(master, b"/exit\r")
        deadline = time.time() + 10
        while time.time() < deadline and process.poll() is None:
            output += _read_pty_until(master, process, ("__no_such_marker__",), timeout=0.5)
        if process.poll() is None:
            _terminate_process_group(process)
        returncode = process.wait(timeout=5)
    finally:
        if slave != -1:
            os.close(slave)
        try:
            os.close(master)
        except OSError:
            pass
        if process is not None:
            _terminate_process_group(process)

    assert returncode == 0
    assert "Liquid Agent Ready" in output
    assert "Hello, I am Liquid Agent" in output
    assert "dataset folder" in output or "active workspace" in output
    assert "usage: cli.py" not in output

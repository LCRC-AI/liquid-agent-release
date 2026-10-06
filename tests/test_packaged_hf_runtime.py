from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from liquidbiopsy_agent import hf_local, hf_server, resources
from liquidbiopsy_agent.agent import codex_transport


@pytest.fixture
def acceptance_script():
    path = Path(__file__).resolve().parents[1] / "scripts/release_acceptance.py"
    spec = importlib.util.spec_from_file_location("release_acceptance_tests", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def windows_os_fixture(tmp_path):
    root = tmp_path / "mock Windows"
    system = root / "System32"
    powershell = system / "WindowsPowerShell/v1.0"
    powershell.mkdir(parents=True)
    for executable in (system / "cmd.exe", system / "taskkill.exe", powershell / "powershell.exe"):
        executable.write_text("non-executable OS-path fixture; not a native Windows test")
    return root, system, powershell


def test_acceptance_windows_environment_preserves_os_runtime_without_symlinks(
    acceptance_script, windows_os_fixture, monkeypatch, tmp_path,
):
    root, system, powershell = windows_os_fixture
    monkeypatch.setenv("SYSTEMROOT", str(root))
    monkeypatch.setenv("USERPROFILE", "unchanged-owner-profile")
    monkeypatch.setenv("HOME", "unchanged-owner-home")
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-inherit-owner-secret")
    task = tmp_path / "acceptance"
    task.mkdir()
    env = acceptance_script.clean_environment(task, tmp_path / "runtime", windows=True)
    assert env["PATH"] == str(system) + ";" + str(powershell)
    assert env["USERPROFILE"] == "unchanged-owner-profile"
    assert env["HOME"] == "unchanged-owner-home"
    assert env["APPDATA"] == str(task / "windows-roaming")
    assert env["LOCALAPPDATA"] == str(task / "windows-local")
    assert env["CODEX_HOME"] == str(task / "codex-private")
    assert "OPENAI_API_KEY" not in env
    assert not (task / "system-bin").exists()
    assert not any(path.is_symlink() for path in task.rglob("*"))


@pytest.mark.parametrize("name", ["python.exe", "python3.exe", "node.exe", "npm.cmd", "conda.bat"])
def test_acceptance_windows_rejects_external_language_runtime_in_os_path(
    name, acceptance_script, windows_os_fixture, monkeypatch, tmp_path,
):
    root, system, _ = windows_os_fixture
    monkeypatch.setenv("SYSTEMROOT", str(root))
    (system / name).write_text("unexpected runtime fixture")
    task = tmp_path / "acceptance"
    task.mkdir()
    with pytest.raises(AssertionError, match="Acceptance PATH exposes"):
        acceptance_script.clean_environment(task, tmp_path / "runtime", windows=True)


def test_acceptance_windows_cmd_quotes_controlled_arguments_without_autorun(
    acceptance_script, windows_os_fixture, tmp_path,
):
    root, system, _ = windows_os_fixture
    launcher = tmp_path / "installed CLI" / "liquid-agent.cmd"
    command = acceptance_script.application_command(
        launcher, ["assay", "./dataset/input.assay.json", "--output", "./analysis output"],
        {"SYSTEMROOT": str(root)}, windows=True,
    )
    assert command.startswith('"' + str(system / "cmd.exe") + '" /d /v:off /s /c "')
    assert command.endswith('"assay" "./dataset/input.assay.json" "--output" "./analysis output""')
    assert '"' + str(launcher) + '"' in command
    with pytest.raises(AssertionError, match="CMD expansion"):
        acceptance_script.application_command(launcher, ["%OWNER_SECRET%"], {"SYSTEMROOT": str(root)}, windows=True)


def test_acceptance_native_executables_keep_argv_not_shell(acceptance_script, tmp_path):
    launcher = tmp_path / "native executable"
    arguments = ["assay", "./dataset/input.assay.json", "--output", "./analysis output"]
    assert acceptance_script.application_command(launcher, arguments, {}, windows=False) == [str(launcher), *arguments]


def test_acceptance_windows_public_codex_vendor_layout_without_symlink(acceptance_script, tmp_path):
    executable = tmp_path / "tools/codex-vendor/bin/codex.exe"
    executable.parent.mkdir(parents=True)
    executable.write_text("public binary path fixture, never executed")
    assert acceptance_script.bundled_codex(tmp_path, windows=True) == executable


def test_embedded_hf_server_preserves_exact_reviewed_helper():
    source = Path(hf_server.__file__).read_text(encoding="utf-8")
    reviewed = source[source.index("from __future__ import annotations"):].strip()
    assert hf_local._HF_SERVER_SCRIPT.strip() == reviewed


def test_packaged_hf_requires_explicit_python_before_install(monkeypatch, tmp_path):
    monkeypatch.setattr(resources, "is_packaged", lambda: True)
    monkeypatch.delenv("LIQUID_AGENT_HF_PYTHON", raising=False)
    monkeypatch.setattr(hf_local.subprocess, "run", lambda *a, **k: pytest.fail("App must not execute itself as Python"))
    with pytest.raises(ValueError, match="LIQUID_AGENT_HF_PYTHON"):
        hf_local.prepare_runtime(tmp_path, install=True)


def test_packaged_hf_rejects_app_as_python(monkeypatch, tmp_path):
    app = tmp_path / "LiquidAgent"
    app.write_text("fixture")
    app.chmod(0o755)
    monkeypatch.setattr(resources, "is_packaged", lambda: True)
    monkeypatch.setattr(hf_local.sys, "executable", str(app))
    monkeypatch.setenv("LIQUID_AGENT_HF_PYTHON", str(app))
    monkeypatch.setattr(hf_local.subprocess, "run", lambda *a, **k: pytest.fail("App must not execute itself as Python"))
    with pytest.raises(ValueError, match="separate Python interpreter"):
        hf_local.prepare_runtime(tmp_path, install=True)


def test_packaged_hf_uses_explicit_interpreter_and_keeps_pinned_version(monkeypatch, tmp_path):
    python = tmp_path / "hf-python"
    python.write_text("fixture")
    python.chmod(0o755)
    monkeypatch.setattr(resources, "is_packaged", lambda: True)
    monkeypatch.setenv("LIQUID_AGENT_HF_PYTHON", str(python))
    calls = []
    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0, stdout=hf_local.TRANSFORMERS_VERSION)
    monkeypatch.setattr(hf_local.subprocess, "run", run)
    assert hf_local.prepare_runtime(tmp_path, install=True) == python
    assert calls[0][0][:4] == [str(python), "-m", "pip", "install"]
    assert f"transformers[serving]=={hf_local.TRANSFORMERS_VERSION}" in calls[0][0]
    assert calls[1][0][:2] == [str(python), "-c"]


def test_packaged_hf_starts_embedded_helper_not_missing_source(monkeypatch, tmp_path):
    from liquidbiopsy_agent import local_setup
    python = tmp_path / "hf-python"
    python.write_text("fixture")
    python.chmod(0o755)
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setattr(resources, "is_packaged", lambda: True)
    monkeypatch.setattr(local_setup, "models_directory", lambda path: models)
    monkeypatch.setattr(hf_local, "offline_environment", lambda root: {"HF_HUB_OFFLINE": "1"})
    calls = []
    process = SimpleNamespace(poll=lambda: None)
    def popen(args, **kwargs):
        calls.append((args, kwargs))
        return process
    class Client:
        def __init__(self, **kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def get(self, url):
            return SimpleNamespace(is_success=True)
    monkeypatch.setattr(hf_local.subprocess, "Popen", popen)
    monkeypatch.setattr(hf_local.httpx, "Client", Client)
    assert hf_local.start_server({"python": str(python), "models_dir": str(models), "port": 0}) is process
    assert calls[0][0] == [str(python), "-c", hf_local._HF_SERVER_SCRIPT, "0"]
    assert calls[0][1]["env"]["HF_HUB_OFFLINE"] == "1"


def test_source_hf_keeps_current_interpreter_when_unconfigured(monkeypatch, tmp_path):
    monkeypatch.setattr(resources, "is_packaged", lambda: False)
    monkeypatch.delenv("LIQUID_AGENT_HF_PYTHON", raising=False)
    monkeypatch.setattr(hf_local.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=hf_local.TRANSFORMERS_VERSION))
    assert hf_local.prepare_runtime(tmp_path) == Path(hf_local.sys.executable).absolute()


def test_embedded_hf_gate_rejects_browser_before_inference():
    namespace = {"__name__": "reviewed_liquid_hf_helper"}
    exec(hf_local._HF_SERVER_SCRIPT, namespace)
    async def app(*args):
        pytest.fail("Browser request reached model runtime")
    gate = namespace["OneModelGate"](app, lambda: pytest.fail("Browser request reset model"))
    async def check(headers):
        events = []
        async def receive():
            pytest.fail("Untrusted body read")
        async def send(event):
            events.append(event)
        await gate({"type": "http", "method": "POST", "path": "/v1/chat/completions", "headers": headers}, receive, send)
        assert events[0]["status"] == 403
    for headers in [[(b"origin", b"https://foreign.example")], [(b"host", b"foreign.example")], [(b"sec-fetch-site", b"cross-site")]]:
        asyncio.run(check(headers))


def test_embedded_hf_gate_serializes_model_switches():
    namespace = {"__name__": "reviewed_liquid_hf_helper"}
    exec(hf_local._HF_SERVER_SCRIPT, namespace)
    events = []
    async def app(scope, receive, send):
        model = json.loads((await receive())["body"])["model"]
        events.append("start:" + model)
        await asyncio.sleep(.001)
        events.append("end:" + model)
        await send({"type": "http.response.body", "body": b"ok"})
    gate = namespace["OneModelGate"](app, lambda: events.append("unload"))
    async def request(model):
        async def receive():
            return {"type": "http.request", "body": json.dumps({"model": model}).encode()}
        async def send(event):
            pass
        await gate({"type": "http", "method": "POST", "path": "/v1/chat/completions"}, receive, send)
    async def run():
        await asyncio.gather(request("one"), request("two"))
    asyncio.run(run())
    assert events == ["start:one", "end:one", "unload", "start:two", "end:two"]


def test_packaged_codex_prefers_release_binary_over_user_path(monkeypatch, tmp_path):
    binary = tmp_path / "tools" / "codex"
    binary.parent.mkdir()
    binary.write_text("fixture")
    binary.chmod(0o755)
    monkeypatch.setattr(resources, "is_packaged", lambda: True)
    monkeypatch.setattr(resources, "application_root", lambda: tmp_path)
    monkeypatch.delenv("LIQUID_AGENT_CODEX_BIN", raising=False)
    monkeypatch.setattr(codex_transport.shutil, "which", lambda name: "/user/other/codex")
    assert codex_transport.find_codex() == str(binary)

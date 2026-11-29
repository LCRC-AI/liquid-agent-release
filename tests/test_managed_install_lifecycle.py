"""Owned Ollama resource handoff regressions with mocked processes and GPUs.

No weights, GPU inference, serving process or network connection is real here.
Only the existing cross-platform Ollama runtime remains in the managed catalog.
"""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from liquidbiopsy_agent import local_model_downloads as downloads
from liquidbiopsy_agent.agent import llm, local_models as lm


LEGACY_LARGE_IDS = [downloads.local_setup.model_spec(model)["id"] for model in (
    "qwen3.5:9b", "qwen3.8:27b", downloads.local_setup.MUSE_MODEL,
)]
ALL_MANAGED_IDS = [spec["id"] for spec in downloads._catalog_specs()]
SWITCHES = [
    ("local-gemma4-e2b", "local-gemma4-e4b"),
    ("local-gemma4-e2b", LEGACY_LARGE_IDS[0]),
    (LEGACY_LARGE_IDS[0], LEGACY_LARGE_IDS[1]),
    (LEGACY_LARGE_IDS[1], LEGACY_LARGE_IDS[2]),
    (LEGACY_LARGE_IDS[2], "local-gemma4-e2b"),
]


class Process:
    def __init__(self, name):
        self.name, self.running = name, True

    def poll(self):
        return None if self.running else 0


class OfflineOllama:
    def __init__(self, **_kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def get(self, *_args, **_kwargs):
        raise httpx.ConnectError("synthetic owned runtime is stopped")


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "private"))
    value = downloads.LocalModelDownloadManager(test_mode=False)
    yield value
    value.shutdown()


def hardware(free):
    return {"system": "Linux", "machine": "x86_64", "memory_gib": 192,
            "available_gib": 180, "runtime_supported": True,
            "gpus": [{"name": "Synthetic H200", "memory_gib": 141, "free_gib": free}]}


def ollama_profile(manager, identifier):
    spec = manager._spec(identifier)
    lm.save_profile({"id": identifier, "model": downloads.local_setup.ollama_alias(spec),
                     "display_name": spec.get("display_name") or downloads.local_setup.display_name(spec["model"]),
                     "runtime": "ollama", "vision": True,
                     "base_url": "http://127.0.0.1:11435/v1", "context_tokens": spec["context_tokens"]})
    settings = {"binary": "/synthetic/ollama", "models_dir": str(manager.root / "ollama"), "port": 11435,
                "runtime_version": downloads.local_setup.RUNTIME_VERSION}
    with lm._LOCK:
        data = lm.read_config()
        data["managed"] = settings
        lm.write_config(data)
    return settings


def occupy_owned(manager, settings, identifier):
    process = Process(identifier)
    manager._serving_process = process
    manager._serving_identifier = "ollama"
    manager._serving_profile_identifier = identifier
    manager._serving_settings = settings
    return process


@pytest.mark.parametrize("target", ALL_MANAGED_IDS)
def test_dead_same_model_runtime_requires_fresh_memory_admission(manager, monkeypatch, target):
    settings = ollama_profile(manager, target)
    process = occupy_owned(manager, settings, target)
    process.running = False
    stops = []
    monkeypatch.setattr(downloads.local_setup, "detect_hardware", lambda: hardware(2))
    monkeypatch.setattr(downloads.local_setup, "start_managed", lambda *_a: pytest.fail("A dead runtime must not bypass admission"))
    monkeypatch.setattr(downloads.local_setup, "stop_managed", stops.append)
    monkeypatch.setattr(lm, "ollama_preflight", lambda *_a: pytest.fail("Insufficient memory must prevent inference"))
    monkeypatch.setattr(downloads.httpx, "Client", OfflineOllama)
    before = lm.config_path().read_bytes()
    try:
        with pytest.raises(ValueError, match="not loaded"):
            manager.ensure_ready(target)
        assert not stops and manager._serving_process is process
        assert lm.config_path().read_bytes() == before
    finally:
        manager._serving_process = None


def test_live_same_model_runtime_does_not_double_count_owned_memory(manager, monkeypatch):
    target = "local-gemma4-e2b"
    settings = ollama_profile(manager, target)
    process = occupy_owned(manager, settings, target)
    monkeypatch.setattr(downloads.local_setup, "detect_hardware", lambda: pytest.fail("A live same-model runtime is already admitted"))
    monkeypatch.setattr(downloads.local_setup, "start_managed", lambda *_a: pytest.fail("A live runtime needs no restart"))
    monkeypatch.setattr(downloads.httpx, "Client", OfflineOllama)
    before = lm.config_path().read_bytes()
    manager.ensure_ready(target)
    assert manager._serving_process is process and lm.config_path().read_bytes() == before
    manager._serving_process = None


@pytest.mark.parametrize("old,target", SWITCHES)
def test_owned_model_switch_checks_memory_after_releasing_only_owned_runtime(manager, monkeypatch, old, target):
    settings = ollama_profile(manager, old)
    ollama_profile(manager, target)
    old_process = occupy_owned(manager, settings, old)
    gpu = {"free": 2.0}
    events = []

    def stop(process):
        assert process is old_process
        process.running = False
        gpu["free"] = 141
        events.append("stop")

    def start(value):
        assert value == settings and gpu["free"] == 141
        events.append("start")
        return Process("new owned Ollama")

    monkeypatch.setattr(downloads.local_setup, "detect_hardware", lambda: hardware(gpu["free"]))
    monkeypatch.setattr(downloads.local_setup, "stop_managed", stop)
    monkeypatch.setattr(downloads.local_setup, "start_managed", start)
    monkeypatch.setattr(downloads.httpx, "Client", OfflineOllama)
    monkeypatch.setattr(lm, "ollama_preflight", lambda value: events.append("preflight"))
    before = lm.config_path().read_bytes()
    manager.ensure_ready(target)
    assert events == ["stop", "start", "preflight"]
    assert manager._serving_identifier == "ollama" and manager._serving_profile_identifier == target
    assert lm.config_path().read_bytes() == before
    # Exclude the fixture's routine shutdown from the switch event assertions.
    manager._serving_process = None


@pytest.mark.parametrize("target", ALL_MANAGED_IDS)
def test_external_gpu_consumers_prevent_selection_without_any_kill(manager, monkeypatch, target):
    ollama_profile(manager, target)
    stops = []
    monkeypatch.setattr(downloads.local_setup, "detect_hardware", lambda: hardware(2))
    monkeypatch.setattr(downloads.local_setup, "stop_managed", stops.append)
    monkeypatch.setattr(downloads.local_setup, "start_managed", lambda *_a: pytest.fail("Insufficient GPU memory must prevent startup"))
    before = lm.config_path().read_bytes()
    with pytest.raises(ValueError, match="not loaded"):
        manager.ensure_ready(target)
    assert not stops and lm.config_path().read_bytes() == before


@pytest.mark.parametrize("old,target", SWITCHES)
def test_failed_model_switch_restores_previous_owned_ollama_runtime(manager, monkeypatch, old, target):
    settings = ollama_profile(manager, old)
    ollama_profile(manager, target)
    old_process = occupy_owned(manager, settings, old)
    gpu = {"free": 2.0}
    restored = Process("restored owned Ollama")
    events = []

    def stop(process):
        assert process is old_process
        process.running = False
        gpu["free"] = 141
        events.append("stop")

    def start(value):
        assert value == settings and gpu["free"] == 141
        if "failed start" not in events:
            events.append("failed start")
            raise ValueError("synthetic startup failure")
        events.append("restore")
        return restored

    monkeypatch.setattr(downloads.local_setup, "detect_hardware", lambda: hardware(gpu["free"]))
    monkeypatch.setattr(downloads.local_setup, "stop_managed", stop)
    monkeypatch.setattr(downloads.local_setup, "start_managed", start)
    monkeypatch.setattr(downloads.httpx, "Client", OfflineOllama)
    before = lm.config_path().read_bytes()
    with pytest.raises(ValueError, match="synthetic startup failure"):
        manager.ensure_ready(target)
    assert events == ["stop", "failed start", "restore"]
    assert manager._serving_process is restored and manager._serving_identifier == "ollama"
    assert lm.config_path().read_bytes() == before
    manager._serving_process = None


@pytest.mark.parametrize("target", ["local-gemma4-e2b", *LEGACY_LARGE_IDS])
def test_running_user_ollama_is_reused_without_claiming_or_stopping_process(manager, monkeypatch, target):
    ollama_profile(manager, target)

    class OnlineOllama(OfflineOllama):
        def get(self, *_args, **_kwargs):
            return httpx.Response(200, json={"version": downloads.local_setup.RUNTIME_VERSION})

    probes = []
    monkeypatch.setattr(downloads.local_setup, "detect_hardware", lambda: hardware(141))
    monkeypatch.setattr(downloads.local_setup, "stop_managed", lambda *_a: pytest.fail("A user daemon must not be stopped"))
    monkeypatch.setattr(downloads.local_setup, "start_managed", lambda *_a: pytest.fail("A running user daemon needs no replacement"))
    monkeypatch.setattr(downloads.httpx, "Client", OnlineOllama)
    monkeypatch.setattr(lm, "ollama_preflight", lambda value: probes.append(value["id"]))
    manager.ensure_ready(target)
    assert probes == [target] and manager._serving_process is None


def test_runtime_upgrade_restarts_same_profile_only_when_manager_owns_process(manager, monkeypatch):
    target = "local-gemma4-e2b"
    settings = ollama_profile(manager, target)
    old = occupy_owned(manager, {**settings, "binary": "/previous/ollama", "runtime_version": "v0.34.2"}, target)
    stopped, started = [], []
    monkeypatch.setattr(downloads.local_setup, "detect_hardware", lambda: hardware(141))
    monkeypatch.setattr(downloads.local_setup, "stop_managed", stopped.append)
    monkeypatch.setattr(downloads.local_setup, "start_managed", lambda value: started.append(value) or Process("new"))
    monkeypatch.setattr(downloads.httpx, "Client", OfflineOllama)
    monkeypatch.setattr(lm, "ollama_preflight", lambda value: None)
    manager.ensure_ready(target)
    assert stopped == [old] and started == [settings]
    assert manager._serving_settings == settings
    manager._serving_process = None


def test_stale_listening_user_ollama_does_not_receive_an_incompatible_profile(manager, monkeypatch):
    target = "local-gemma4-e2b"
    ollama_profile(manager, target)
    data = lm.read_config()
    data["managed"]["runtime_version"] = downloads.local_setup.RUNTIME_VERSION
    lm.write_config(data)

    class StaleOllama(OfflineOllama):
        def get(self, *_args, **_kwargs):
            return httpx.Response(200, json={"version": "0.34.2"})

    monkeypatch.setattr(downloads.httpx, "Client", StaleOllama)
    monkeypatch.setattr(downloads.local_setup, "detect_hardware", lambda: hardware(141))
    monkeypatch.setattr(downloads.local_setup, "start_managed", lambda *_: pytest.fail("Started over a user server"))
    monkeypatch.setattr(downloads.local_setup, "stop_managed", lambda *_: pytest.fail("Stopped a user server"))
    monkeypatch.setattr(lm, "ollama_preflight", lambda *_: pytest.fail("Used an incompatible user server"))
    with pytest.raises(ValueError, match="running Ollama server reports 0.34.2"):
        manager.ensure_ready(target)


@pytest.mark.parametrize("target", ["local-gemma4-e2b", *LEGACY_LARGE_IDS])
def test_private_compatible_profile_needs_no_owned_runtime_or_gpu_admission(manager, monkeypatch, target):
    lm.save_profile({"id": target, "model": "existing-private-alias", "runtime": "compatible",
                     "base_url": "http://127.0.0.1:19231/v1", "vision": True,
                     "api_key": "synthetic-private-key"})
    before = lm.config_path().read_bytes()
    monkeypatch.setattr(downloads.local_setup, "detect_hardware", lambda: pytest.fail("Private profile ownership must be preserved"))
    monkeypatch.setattr(downloads.local_setup, "start_managed", lambda *_a: pytest.fail("A private server must not be replaced"))
    manager.ensure_ready(target)
    assert manager._serving_process is None and lm.config_path().read_bytes() == before


def test_use_admission_respects_existing_profile_context_instead_of_catalog_default(manager, monkeypatch):
    target = downloads.local_setup.model_spec("qwen3.5:4b")["id"]
    settings = ollama_profile(manager, target)
    with lm._LOCK:
        data = lm.read_config()
        data["profiles"][target]["context_tokens"] = 24576
        lm.write_config(data)
    capacity = {"system": "Windows", "machine": "amd64", "memory_gib": 32,
                "available_gib": 24, "runtime_supported": True, "unified_memory": False,
                "gpus": [{"name": "Synthetic 4060", "memory_gib": 8, "free_gib": 7.5}]}
    assert not downloads.local_setup.make_plan(capacity, [manager._spec(target)], disk_free_gib=100)["models"][0]["eligible"]
    started, probes = [], []
    monkeypatch.setattr(downloads.local_setup, "detect_hardware", lambda: capacity)
    monkeypatch.setattr(downloads.local_setup, "start_managed", lambda value: started.append(value) or Process("owned runtime"))
    monkeypatch.setattr(downloads.httpx, "Client", OfflineOllama)
    monkeypatch.setattr(lm, "ollama_preflight", lambda value: probes.append(value["context_tokens"]))
    before = lm.config_path().read_bytes()
    manager.ensure_ready(target)
    assert started == [settings] and probes == [24576]
    assert lm.config_path().read_bytes() == before
    manager._serving_process = None


@pytest.mark.parametrize("target", LEGACY_LARGE_IDS)
def test_legacy_large_use_api_checks_memory_preserves_provider_history_and_installed_files(tmp_path, monkeypatch, target):
    """A downloadable model is not automatically an admissible inference run."""
    monkeypatch.setenv("LIQUID_AGENT_LOCAL_MODEL_TEST_MODE", "0")
    monkeypatch.setenv("LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR", "1")
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_PROVIDER", raising=False)
    monkeypatch.setattr(downloads.local_setup, "detect_hardware", lambda: {
        "system": "Darwin", "machine": "arm64", "memory_gib": 16,
        "available_gib": 3, "gpus": [], "unified_memory": True, "runtime_supported": True,
    })
    monkeypatch.setattr(downloads.local_setup, "disk_free", lambda *_args: 100)
    monkeypatch.setattr(downloads.local_setup, "stop_managed", lambda *_args: pytest.fail("No owned runtime must be killed"))
    monkeypatch.setattr(downloads.local_setup, "start_managed", lambda *_args: pytest.fail("Insufficient memory must prevent startup"))
    monkeypatch.setattr(lm, "ollama_preflight", lambda *_args: pytest.fail("Insufficient memory must prevent inference"))
    from liquidbiopsy_agent.web.app import create_app
    from liquidbiopsy_agent.web.session_service import SessionService

    sessions = []
    create_session = SessionService.create

    def recording_session(service, **kwargs):
        value = create_session(service, **kwargs)
        value.chat_history = [
            {"role": "user", "content": "Keep the completed liquid-biopsy QC and do not rerun it."},
            {"role": "assistant", "content": "The completed QC is retained."},
        ]
        value.assistant_goal = "Preserve the completed QC results."
        value.last_result_excerpt = "Synthetic completed QC: 12 samples, no missing counts."
        value.plan_dict = {"steps": [{"task": "qc", "status": "completed"}]}
        sessions.append(value)
        return value

    monkeypatch.setattr(SessionService, "create", recording_session)
    llm.save_llm_settings({"provider": "openai", "model": "gpt-6-luna", "api_key": "synthetic-cloud-key"})
    cloud_before = llm.get_saved_llm_config_path().read_bytes()
    with TestClient(create_app()) as client:
        manager = client.app.state.local_model_downloads
        ollama_profile(manager, target)
        profile_before = lm.config_path().read_bytes()
        marker = manager.root / "ollama" / "blobs" / "synthetic-owned-model"
        marker.parent.mkdir(parents=True)
        marker.write_bytes(b"Existing installed files must be retained.")
        sid = client.post("/api/session", json={}).json()["session_id"]
        session_before = client.get(f"/api/session/{sid}").json()
        history_before = list(sessions[0].chat_history)
        plan_before = sessions[0].plan_dict.copy()
        result_before = sessions[0].last_result_excerpt
        response = client.post("/api/llm/config", json={"provider": "local", "model": target})
        assert response.status_code == 400 and "not loaded" in response.json()["detail"]
        assert llm.get_saved_llm_config_path().read_bytes() == cloud_before
        assert lm.config_path().read_bytes() == profile_before
        assert client.get("/api/llm/config").json()["active_provider"] == "openai"
        assert client.get(f"/api/session/{sid}").json() == session_before
        assert sessions[0].chat_history == history_before and sessions[0].plan_dict == plan_before
        assert sessions[0].last_result_excerpt == result_before
        assert marker.read_bytes() == b"Existing installed files must be retained."

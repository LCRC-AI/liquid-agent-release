import time
import json
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from liquidbiopsy_agent import local_setup
from liquidbiopsy_agent import local_model_downloads as downloads
from liquidbiopsy_agent.local_model_downloads import LocalModelDownloadManager


def wait_for(manager, identifier, statuses, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        row = next(model for model in manager.catalog()["models"] if model["id"] == identifier)
        if row["status"] in statuses:
            return row
        time.sleep(.03)
    raise AssertionError(f"{identifier} did not reach {statuses}: {row}")


def test_parallel_pause_resume_abandon_complete_and_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "private"))
    monkeypatch.setenv("LIQUID_AGENT_LOCAL_MODEL_TEST_BYTES", str(5 * 1024 * 1024))
    manager = LocalModelDownloadManager(test_mode=True)
    four = local_setup.model_spec("qwen3.5:4b")["id"]
    twenty_seven = local_setup.model_spec("qwen3.8:27b")["id"]

    manager.start(four)
    manager.start(twenty_seven)
    first = wait_for(manager, four, {"downloading"})
    wait_for(manager, twenty_seven, {"downloading"})
    manager.pause(four)
    paused = wait_for(manager, four, {"paused"})
    assert paused["completed_bytes"] >= first["completed_bytes"]
    assert manager.catalog()["multiple_downloads"] is True

    manager.abandon(twenty_seven)
    abandoned = wait_for(manager, twenty_seven, {"not_installed"})
    assert abandoned["completed_bytes"] == 0
    assert not (manager.root / ".downloads" / twenty_seven).exists()

    manager.resume(four)
    completed = wait_for(manager, four, {"installed"})
    assert completed["progress"] == 1 and completed["completion_unread"] is True
    manager.acknowledge(four)
    acknowledged = wait_for(manager, four, {"installed"})
    assert acknowledged["completion_unread"] is False

    manager.purge_test_artifacts()
    assert not manager.root.exists()
    assert all(model["status"] == "not_installed" for model in manager.catalog()["models"])


def test_web_download_endpoints_keep_model_jobs_independent(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "private"))
    monkeypatch.setenv("LIQUID_AGENT_LOCAL_MODEL_TEST_MODE", "1")
    monkeypatch.setenv("LIQUID_AGENT_LOCAL_MODEL_TEST_BYTES", str(6 * 1024 * 1024))
    monkeypatch.setenv("LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR", "1")
    from liquidbiopsy_agent.web.app import create_app

    with TestClient(create_app()) as client:
        rows = client.get("/api/llm/local/catalog").json()["models"]
        four = next(row for row in rows if row["model"] == "qwen3.5:4b")
        twenty_seven = next(row for row in rows if row["model"] == "qwen3.8:27b")
        assert four["eligible"] and twenty_seven["eligible"]
        assert client.post(f"/api/llm/local/catalog/{four['id']}/install").status_code == 200
        assert client.post(f"/api/llm/local/catalog/{twenty_seven['id']}/install").status_code == 200
        time.sleep(.12)
        paused = client.post(f"/api/llm/local/catalog/{four['id']}/pause")
        assert paused.status_code == 200
        assert next(row for row in paused.json()["models"] if row["id"] == four["id"])["status"] == "paused"
        assert client.delete(f"/api/llm/local/catalog/{twenty_seven['id']}/download").status_code == 200
        assert client.post(f"/api/llm/local/catalog/{four['id']}/resume").status_code == 200
        manager = client.app.state.local_model_downloads
        completed = wait_for(manager, four["id"], {"installed"})
        assert completed["completion_unread"]
        selected = client.post("/api/llm/config", json={"provider": "local", "model": four["id"]})
        assert selected.status_code == 200
        assert selected.json()["active_provider"] == "local"
        assert client.post(f"/api/llm/local/catalog/{four['id']}/acknowledge").json()["models"]
        manager.purge_test_artifacts()


def test_service_shutdown_preserves_partial_download_for_later_resume(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "private"))
    monkeypatch.setenv("LIQUID_AGENT_LOCAL_MODEL_TEST_BYTES", str(20 * 1024 * 1024))
    identifier = local_setup.model_spec("qwen3.5:4b")["id"]

    first = LocalModelDownloadManager(test_mode=True)
    first.start(identifier)
    downloading = wait_for(first, identifier, {"downloading"})
    assert downloading["completed_bytes"] > 0
    first.shutdown()

    second = LocalModelDownloadManager(test_mode=True)
    paused = wait_for(second, identifier, {"paused"})
    assert paused["completed_bytes"] >= downloading["completed_bytes"]
    assert (second.root / ".downloads" / identifier / "model.part").exists()
    second.resume(identifier)
    assert wait_for(second, identifier, {"installed"})["progress"] == 1
    second.purge_test_artifacts()


def test_selecting_reviewed_install_starts_owned_runtime_once(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "private"))
    manager = LocalModelDownloadManager(test_mode=True)
    manager.test_mode = False
    identifier = local_setup.model_spec("qwen3.5:4b")["id"]
    profile = {"id": identifier, "model": "liquid-test:managed", "display_name": "Qwen 3.5 4B",
               "base_url": "http://127.0.0.1:11435/v1", "runtime": "ollama", "vision": True,
               "context_tokens": 32768}
    settings = {"binary": "/private/test/ollama", "models_dir": str(manager.root / "ollama"), "port": 11435}
    monkeypatch.setattr(downloads.local_models, "read_config", lambda: {"version": 1, "profiles": {identifier: profile}, "managed": settings})

    class OfflineClient:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def get(self, *_args, **_kwargs): raise httpx.ConnectError("not running")

    class Process:
        def poll(self): return None

    process = Process()
    starts, stops, probes = [], [], []
    monkeypatch.setattr(downloads.httpx, "Client", lambda **_kwargs: OfflineClient())
    monkeypatch.setattr(downloads.local_setup, "start_managed", lambda value: starts.append(value) or process)
    monkeypatch.setattr(downloads.local_setup, "stop_managed", stops.append)
    monkeypatch.setattr(downloads.local_models, "ollama_preflight", lambda value: probes.append(value))
    monkeypatch.setattr(local_setup, "detect_hardware", lambda: {
        "system": "Darwin", "machine": "arm64", "memory_gib": 192,
        "available_gib": 180, "gpus": [], "unified_memory": True, "runtime_supported": True,
    })

    manager.ensure_ready(identifier)
    manager.ensure_ready(identifier)
    assert starts == [settings]
    assert len(probes) == 1
    manager.shutdown()
    assert stops == [process]


@pytest.mark.parametrize("tag,version", [
    ("qwen3.5:4b", None), ("mimo-v2.6:9b-q4_K_M", "0.40.19"), ("mimo-v2.6:9b-q4_K_M", "0.34.2"),
])
def test_production_download_validates_in_staging_before_merge(tmp_path, monkeypatch, tag, version):
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "private"))
    manager = LocalModelDownloadManager(test_mode=True)
    manager.test_mode = False
    spec = local_setup.model_spec(tag)
    stage_models = manager.root / ".downloads" / spec["id"] / "ollama"
    stage_models.mkdir(parents=True)
    (stage_models / "blobs" / "sha256-test").parent.mkdir(parents=True)
    (stage_models / "blobs" / "sha256-test").write_bytes(b"verified")
    (stage_models / "liquid-ollama.log").write_text("second staging daemon")
    (stage_models / "runtime-home").mkdir()
    (stage_models / "runtime-home" / "private-key").write_text("staging-only fixture")
    (stage_models / "manifests-v2").mkdir()
    (stage_models / "manifests-v2" / "alias").write_text("model reference")
    store = manager.root / "ollama"
    store.mkdir()
    (store / "liquid-ollama.log").write_text("existing log")
    order = []

    class Process:
        def poll(self): return None

    class Stream:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def raise_for_status(self): return None
        def iter_lines(self):
            yield json.dumps({"status": "downloading", "digest": "weights", "total": 8, "completed": 8})
            yield json.dumps({"status": "downloading", "digest": "metadata", "total": 2, "completed": 2})
            yield json.dumps({"status": "success"})

    class Client:
        def __init__(self, **_kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def get(self, url):
            assert url.endswith("/api/version")
            order.append("version")
            return httpx.Response(200, json={"version": version})
        def stream(self, *_args, **_kwargs):
            order.append("pull")
            return Stream()
        def post(self, url, **_kwargs):
            if url.endswith("/api/create"):
                order.append("create")
                return httpx.Response(200, json={"status": "success"})
            order.append("show")
            return httpx.Response(200, json={"capabilities": ["completion", "tools", "vision"]})

    process = Process()
    monkeypatch.setattr(downloads, "_free_port", lambda: 11991)
    monkeypatch.setattr(downloads.local_setup, "detect_hardware", lambda: {})
    monkeypatch.setattr(downloads.local_setup, "install_runtime", lambda *_args, **_kwargs: tmp_path / "ollama")
    monkeypatch.setattr(downloads.local_setup, "start_managed", lambda _settings: order.append("start") or process)
    monkeypatch.setattr(downloads.local_setup, "stop_managed", lambda _process: order.append("stop"))
    monkeypatch.setattr(downloads.httpx, "Client", Client)
    saved = []
    written = []
    monkeypatch.setattr(downloads.local_models, "save_profile", lambda profile: saved.append(profile))
    monkeypatch.setattr(downloads.local_models, "read_config", lambda: {"version": 1, "profiles": {}, "managed": {}})
    monkeypatch.setattr(downloads.local_models, "write_config", written.append)

    if version == "0.34.2":
        with pytest.raises(ValueError, match="requires stable Ollama 0.40.15"):
            manager._ollama_download(spec, threading.Event(), threading.Event())
        assert order == ["start", "version", "stop"]
        assert not saved and not written
        return
    manager._ollama_download(spec, threading.Event(), threading.Event())

    expected_prefix = ["start", "version"] if version else ["start"]
    assert order == [*expected_prefix, "pull", "create", "show", "stop"]
    assert manager._states[spec["id"]]["total_bytes"] == 10
    assert manager._states[spec["id"]]["completed_bytes"] == 10
    assert (manager.root / "ollama" / "blobs" / "sha256-test").read_bytes() == b"verified"
    assert (store / "liquid-ollama.log").read_text() == "existing log"
    assert (store / "manifests-v2" / "alias").read_text() == "model reference"
    assert not (store / "runtime-home").exists()
    assert saved[0]["display_name"] == local_setup.display_name(tag)
    assert written[0]["managed"]["models_dir"] == str(manager.root / "ollama")
    assert not (manager.root / ".downloads" / spec["id"]).exists()


@pytest.mark.parametrize("system,machine", [("Darwin", "arm64"), ("Windows", "amd64"), ("Linux", "x86_64")])
def test_all_downloads_need_disk_and_supported_platform_not_inference_memory(tmp_path, monkeypatch, system, machine):
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "private"))
    manager = LocalModelDownloadManager(test_mode=False)
    hardware = {"system": system, "machine": machine, "memory_gib": 16, "available_gib": 3, "gpus": [],
                "unified_memory": system == "Darwin", "runtime_supported": True}
    four = local_setup.model_spec("qwen3.5:4b")
    large = local_setup.model_spec("qwen3.8:27b")
    specs = downloads._catalog_specs()
    assert {spec["id"] for spec in specs} >= {"local-mimo-v26-distill-9b", "local-inkling2-mini", four["id"]}
    for spec in specs:
        assert manager._compatibility(spec, hardware=hardware, disk_free_gib=100)[0], spec["id"]
        assert not manager._compatibility(spec, hardware=hardware, disk_free_gib=6)[0], spec["id"]
        assert not manager._compatibility(spec, hardware={**hardware, "runtime_supported": False}, disk_free_gib=100)[0]
        assert not manager._compatibility(spec, hardware={**hardware, "system": "FreeBSD"}, disk_free_gib=100)[0]
    # Do not weaken the existing inference/setup free-memory check.
    assert not local_setup.make_plan(hardware, [four], disk_free_gib=100)["models"][0]["eligible"]
    assert hardware["available_gib"] == 3
    gpu = {**hardware, "gpus": [{"memory_gib": 32, "free_gib": 2}]}
    assert manager._compatibility(large, hardware=gpu, disk_free_gib=100)[0]
    assert gpu["gpus"][0]["free_gib"] == 2
    manager.shutdown()


@pytest.mark.parametrize("model", ["qwen3.5:9b", "qwen3.8:27b", local_setup.MUSE_MODEL])
def test_existing_large_downloads_are_available_through_api_on_low_memory_machine(tmp_path, monkeypatch, model):
    """Exercise real admission and dispatch; replace only the weight transfer."""
    monkeypatch.setenv("LIQUID_AGENT_LOCAL_MODEL_TEST_MODE", "0")
    monkeypatch.setenv("LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR", "1")
    monkeypatch.setattr(local_setup, "detect_hardware", lambda: {
        "system": "Darwin", "machine": "arm64", "memory_gib": 16,
        "available_gib": 3, "gpus": [], "unified_memory": True, "runtime_supported": True,
    })
    monkeypatch.setattr(local_setup, "disk_free", lambda *_args: 100)
    started = threading.Event()
    dispatched = []

    def mocked_transfer(_manager, spec, _pause, cancel):
        dispatched.append(spec["id"])
        started.set()
        assert cancel.wait(timeout=5), "The test must cancel the simulated transfer."
        raise downloads.DownloadCancelled()

    monkeypatch.setattr(LocalModelDownloadManager, "_ollama_download", mocked_transfer)
    from liquidbiopsy_agent.web.app import create_app

    with TestClient(create_app()) as client:
        rows = client.get("/api/llm/local/catalog").json()["models"]
        row = next(row for row in rows if row["model"] == model)
        assert row["eligible"] and row["status"] == "not_installed"
        response = client.post(f"/api/llm/local/catalog/{row['id']}/install")
        assert response.status_code == 200, response.text
        assert started.wait(timeout=2)
        assert dispatched == [row["id"]]
        assert client.delete(f"/api/llm/local/catalog/{row['id']}/download").status_code == 200
        manager = client.app.state.local_model_downloads
        assert wait_for(manager, row["id"], {"not_installed"})["completed_bytes"] == 0
        assert not downloads.local_models.read_config()["profiles"]

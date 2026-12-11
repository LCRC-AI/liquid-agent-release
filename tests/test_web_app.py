from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import threading
import time
from collections import deque
from types import SimpleNamespace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from liquidbiopsy_agent.agent.skills import remember_professional_observation
from liquidbiopsy_agent.agent.conversations import ConversationStore
from liquidbiopsy_agent.web import app as web_app
from liquidbiopsy_agent.web import assistant_service
from liquidbiopsy_agent.web.job_manager import JobManager

create_app = web_app.create_app


def stage_owned_outputs(thread_id: str, source: Path) -> Path:
    """Place generated test fixtures where a conversation's executor writes them."""
    workspace = ConversationStore().source_workspace(thread_id, source)
    for name in ("assistant", "analysis", "visualisation"):
        if (source / name).is_dir():
            shutil.copytree(source / name, workspace / name, dirs_exist_ok=True)
    return workspace


def test_codex_reply_is_not_modified_by_legacy_no_data_template(monkeypatch) -> None:
    from liquidbiopsy_agent.agent import langgraph_runtime
    monkeypatch.setattr(langgraph_runtime, "get_liquid_agent_runtime", lambda: SimpleNamespace(
        invoke_message=lambda **kwargs: {"runtime": "codex", "route": "chat", "response": "A personalized answer.", "phase": "idle"}))
    client = TestClient(create_app())
    sid = client.post("/api/session", json={}).json()["session_id"]
    result = client.post(f"/api/session/{sid}/message", json={"message": "Explain cfDNA"})
    assert result.status_code == 200
    assert result.json()["reply"] == "A personalized answer."


def test_agent_turn_job_streams_and_returns_real_payload(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    def handle(sess, message, **kwargs):
        assert kwargs["thread_id"] == "chat-test"
        assert kwargs["register_worker_process"]
        kwargs["emit"]({"kind": "agent_text_delta", "item_id": "i", "delta": "Inspecting"})
        return {"reply": "Actual result", "route": "chat", "runtime": "codex"}
    monkeypatch.setattr(assistant_service, "handle_message", handle)
    client = TestClient(create_app())
    sid = client.post("/api/session", json={}).json()["session_id"]
    response = client.post(f"/api/session/{sid}/message/job", json={"message": "Inspect", "thread_id": "chat-test"})
    assert response.status_code == 200
    jid = response.json()["job_id"]
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        job = client.get(f"/api/jobs/{jid}").json()
        if job["status"] == "completed":
            break
        time.sleep(.01)
    assert job["result"]["reply"] == "Actual result"
    events = client.get(f"/api/jobs/{jid}/events").text
    assert "agent_text_delta" in events and '"done"' in events


def test_agent_force_stop_keeps_service_and_waits_for_turn_exit(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    started, release = threading.Event(), threading.Event()
    def handle(sess, message, **kwargs):
        if message == "wait":
            started.set()
            assert kwargs["cancel_event"].wait(3)
            release.wait(3)
        return {"reply": "Still available", "route": "chat"}
    monkeypatch.setattr(assistant_service, "handle_message", handle)
    client = TestClient(create_app())
    sid = client.post("/api/session", json={}).json()["session_id"]
    url = f"/api/session/{sid}/message/job"
    jid = client.post(url, json={"message": "wait"}).json()["job_id"]
    assert started.wait(1)
    try:
        assert client.post(url, json={"message": "duplicate"}).status_code == 409
        assert client.post(f"/api/jobs/{jid}/cancel?force=true", json={}).status_code == 200
        assert client.get("/api/system/health").status_code == 200
        assert client.post(url, json={"message": "too early"}).status_code == 409
    finally:
        release.set()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if client.get(f"/api/jobs/{jid}").json()["status"] == "cancelled":
            break
        time.sleep(.01)
    assert client.post(url, json={"message": "continue"}).status_code == 200


def test_exclusive_job_reservation_is_atomic() -> None:
    manager = JobManager()
    barrier = threading.Barrier(2)
    outcomes = []
    def reserve():
        barrier.wait()
        try:
            outcomes.append(manager.create_job(session_id="same", kind="agent_turn", exclusive=True))
        except ValueError:
            outcomes.append(None)
    workers = [threading.Thread(target=reserve) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(1)
    assert sum(outcome is not None for outcome in outcomes) == 1


def test_job_heartbeat_payload_is_non_persistent_status_feedback() -> None:
    payload = web_app.job_heartbeat_payload(status="running", elapsed_seconds=6.8)

    assert payload["kind"] == "job_heartbeat"
    assert payload["status"] == "running"
    assert payload["elapsed_seconds"] == 6
    assert payload["non_persistent"] is True
    assert "Still working" in payload["message"]


def test_job_terminal_status_payloads_end_late_event_streams() -> None:
    payloads = web_app.job_terminal_status_payloads(status="completed")

    assert payloads == [
        {"kind": "job_status", "status": "completed"},
        {"kind": "done", "job_status": "completed"},
    ]


def test_job_terminal_status_payloads_include_finished_result_summary() -> None:
    payloads = web_app.job_terminal_status_payloads(
        status="completed",
        result={"completion_status": "completed", "report_path": "/tmp/report.md"},
    )

    assert payloads[0] == {
        "kind": "autopilot_finished",
        "completion_status": "completed",
        "report_path": "/tmp/report.md",
    }
    assert payloads[-1] == {"kind": "done", "job_status": "completed"}


def test_job_terminal_status_payloads_detect_joint_result_summary() -> None:
    payloads = web_app.job_terminal_status_payloads(
        status="completed",
        result={"completion_status": "completed_with_joint_report", "source_count": 2},
    )

    assert payloads[0]["kind"] == "joint_autopilot_finished"
    assert payloads[0]["source_count"] == 2


def test_job_manager_emits_running_status_when_thread_starts() -> None:
    manager = JobManager()
    job = manager.create_job(session_id="session-1", kind="autopilot")
    started = threading.Event()
    release = threading.Event()

    def target(_job) -> None:
        started.set()
        release.wait(timeout=2.0)

    manager.run_in_thread(job, target)

    assert started.wait(timeout=1.0)
    events, _cursor = manager.snapshot_events(job, 0)
    assert {"kind": "job_status", "status": "running"} in events

    release.set()
    assert job.thread is not None
    job.thread.join(timeout=2.0)


def test_job_event_snapshot_survives_bounded_queue_overflow() -> None:
    manager = JobManager()
    job = manager.create_job(session_id="session-1", kind="autopilot")
    job.events = deque(maxlen=3)

    for idx in range(3):
        manager.append_event(job, {"kind": "progress", "idx": idx})
    initial_events, cursor = manager.snapshot_events(job, 0)
    assert [item["idx"] for item in initial_events] == [0, 1, 2]
    assert cursor == 3

    for idx in range(3, 7):
        manager.append_event(job, {"kind": "progress", "idx": idx})
    manager.append_event(job, {"kind": "done", "job_status": "completed"})

    resumed_events, resumed_cursor = manager.snapshot_events(job, cursor)

    assert resumed_cursor == 8
    assert resumed_events[-1] == {"kind": "done", "job_status": "completed"}
    assert [item.get("idx") for item in resumed_events[:-1]] == [5, 6]


def test_create_and_get_session() -> None:
    client = TestClient(create_app())
    r = client.post("/api/session", json={})
    assert r.status_code == 200
    sid = r.json()["session_id"]
    assert r.json()["llm_provider"]
    assert r.json()["llm_model"]
    g = client.get(f"/api/session/{sid}")
    assert g.status_code == 200
    assert g.json()["session_id"] == sid


def test_web_llm_fallback_distinguishes_provider_overload() -> None:
    class FakeClient:
        def status(self) -> dict[str, object]:
            return {
                "provider": "gemini",
                "model": "gemini-3.1-flash-lite",
                "last_error": "InternalServerError: Error code: 503 - model experiencing high demand",
                "last_error_kind": "transient",
            }

    message = assistant_service._llm_fallback_notice(FakeClient())

    assert "does not establish an API key or balance problem" in message
    assert "Please check the API key, quota, and network" not in message


def test_directory_browser_is_scoped_and_does_not_read_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "data"
    root.mkdir()
    (root / "GSE123").mkdir()
    (root / ".private").mkdir()
    (root / "outside-link").symlink_to(tmp_path, target_is_directory=True)
    (root / "measurements.csv").write_text("not a folder")
    monkeypatch.setattr(web_app, "get_data_root", lambda: root)
    client = TestClient(create_app())
    listing = client.get("/api/system/directories").json()
    assert listing["parent"] == "/"
    assert listing["entries"] == [{"name": "GSE123", "path": str(root / "GSE123")}]
    assert client.get("/api/system/directories", params={"path": str(root / "GSE123")}).json()["parent"] == str(root)
    assert client.get("/api/system/directories", params={"path": str(tmp_path)}).status_code == 403
    assert client.get("/api/system/directories", params={"path": str(root / "outside-link")}).status_code == 403
    assert client.get("/api/system/directories", params={"path": str(root / "missing")}).status_code == 404


def test_directory_browser_offers_home_and_mounted_volumes_without_configured_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(web_app, "get_data_root", lambda: tmp_path / "missing")
    client = TestClient(create_app())
    listing = client.get("/api/system/directories").json()
    assert listing["path"] == "/"
    assert listing["root"] == "/"
    assert {entry["name"]: entry["path"] for entry in listing["entries"]}["Home"] == str(Path.home().resolve())
    if Path("/Volumes").is_dir():
        assert {entry["name"] for entry in listing["entries"]} == {"Home", "Volumes"}
    home = client.get("/api/system/directories", params={"path": str(Path.home())}).json()
    assert home["root"] == str(Path.home().resolve())
    assert home["parent"] == "/"
    assert client.get("/api/system/directories", params={"path": "/"}).json()["entries"] == listing["entries"]


def test_static_background_image_is_served() -> None:
    client = TestClient(create_app())
    r = client.get("/liquid-biopsy.png")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/")


def test_static_logo_and_favicon_are_served() -> None:
    client = TestClient(create_app())
    logo = client.get("/liquid-agent-drop-logo-v3.png")
    assert logo.status_code == 200
    assert logo.headers["content-type"].startswith("image/png")
    favicon = client.get("/favicon.ico")
    assert favicon.status_code == 200
    assert favicon.headers["content-type"].startswith("image/png")


def test_static_ui_is_not_cached() -> None:
    client = TestClient(create_app())
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["cache-control"].startswith("no-store")
    head = client.head("/")
    assert head.status_code == 200
    assert head.headers["cache-control"].startswith("no-store")


def test_heartbeat_endpoint_is_available() -> None:
    client = TestClient(create_app())
    r = client.post("/api/system/heartbeat")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_llm_config_preserves_saved_key_and_bootstraps_sessions(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "openai")
    monkeypatch.setattr("liquidbiopsy_agent.agent.llm.get_user_config_dir", lambda: tmp_path / "config")
    client = TestClient(create_app())

    saved = client.post(
        "/api/llm/config",
        json={"provider": "openai", "model": "gpt-5.4-mini", "api_key": "sk-test"},
    )
    assert saved.status_code == 200
    assert saved.json()["providers"]["openai"]["api_key_configured"] is True

    selected_again = client.post(
        "/api/llm/config",
        json={"provider": "openai", "model": "gpt-5.4-mini"},
    )
    assert selected_again.status_code == 200
    payload = selected_again.json()
    assert payload["active_provider"] == "openai"
    assert payload["providers"]["openai"]["api_key_configured"] is True

    session = client.post("/api/session", json={}).json()
    assert session["llm_provider"] == "openai"
    assert session["llm_model"] == "gpt-5.4-mini"


def test_llm_config_empty_key_update_does_not_forget_saved_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("liquidbiopsy_agent.agent.llm.get_user_config_dir", lambda: tmp_path / "config")
    client = TestClient(create_app())

    saved = client.post(
        "/api/llm/config",
        json={"provider": "openai", "model": "gpt-5.4-mini", "api_key": "sk-test"},
    )
    assert saved.status_code == 200

    selected_again = client.post(
        "/api/llm/config",
        json={"provider": "openai", "model": "gpt-5.4-nano", "api_key": ""},
    )

    assert selected_again.status_code == 200
    payload = selected_again.json()
    assert payload["active_provider"] == "openai"
    assert payload["providers"]["openai"]["model"] == "gpt-5.4-nano"
    assert payload["providers"]["openai"]["api_key_configured"] is True


def test_llm_config_can_save_update_and_delete_openai_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("liquidbiopsy_agent.agent.llm.get_user_config_dir", lambda: tmp_path / "config")
    client = TestClient(create_app())

    saved = client.post(
        "/api/llm/config",
        json={"provider": "openai", "model": "gpt-6-luna", "api_key": "openai-test-1"},
    )
    assert saved.status_code == 200
    payload = saved.json()
    assert payload["active_provider"] == "openai"
    assert payload["providers"]["openai"]["api_key_configured"] is True
    assert "api_key" not in payload["providers"]["openai"]

    updated = client.post(
        "/api/llm/config",
        json={"provider": "openai", "model": "gpt-6-sol", "api_key": "openai-test-2"},
    )
    assert updated.status_code == 200
    assert updated.json()["providers"]["openai"]["model"] == "gpt-6-sol"

    deleted = client.delete("/api/llm/config/openai")
    assert deleted.status_code == 200
    assert "openai" not in deleted.json()["providers"]


def test_llm_client_prefers_saved_key_over_stale_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from liquidbiopsy_agent.agent.llm import LLMClient, save_llm_settings

    monkeypatch.setattr("liquidbiopsy_agent.agent.llm.get_user_config_dir", lambda: tmp_path / "config")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-stale-env")
    save_llm_settings({"provider": "openai", "model": "gpt-5.4-mini", "api_key": "sk-saved-good"})

    client = LLMClient(provider="openai")

    assert client.api_key == "sk-saved-good"
    assert client.status()["saved_provider_key"] is True


def test_health_endpoint_identifies_liquid_agent_web() -> None:
    client = TestClient(create_app())
    r = client.get("/api/system/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["app"] == "liquidbiopsy-agent-web"


def test_runtime_document_has_identity_without_an_api_probe(monkeypatch, tmp_path: Path) -> None:
    dist = tmp_path / "frontend" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><html><body>Local portal</body></html>", encoding="utf-8")
    monkeypatch.setattr(web_app, "application_root", lambda: tmp_path)
    client = TestClient(create_app())
    document = client.get("/")
    assert document.status_code == 200
    assert "Local portal" in document.text
    assert document.headers["X-Liquid-Agent-Service"] == "liquidbiopsy-agent-web"
    assert client.head("/").headers["X-Liquid-Agent-Service"] == "liquidbiopsy-agent-web"
    # Reading the marker must not enable shutdown or register an application page.
    assert client.get("/api/system/health").json()["page_close_exit_enabled"] is False


def test_health_endpoint_is_cross_origin_probeable_without_opening_api() -> None:
    client = TestClient(create_app())
    health = client.get("/api/system/health", headers={"Origin": "https://portal.example"})
    assert health.status_code == 200
    assert health.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in health.headers
    assert health.json()["app"] == "liquidbiopsy-agent-web"

    session = client.post("/api/session", json={}, headers={"Origin": "https://portal.example"})
    assert session.status_code == 403
    assert session.headers.get("access-control-allow-origin") != "*"


def test_health_preflight_is_cross_origin_probeable_without_opening_api() -> None:
    client = TestClient(create_app())
    health = client.options(
        "/api/system/health",
        headers={
            "Origin": "https://portal.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert health.status_code == 204
    assert health.headers["access-control-allow-origin"] == "*"
    assert "GET" in health.headers["access-control-allow-methods"]
    assert "HEAD" in health.headers["access-control-allow-methods"]
    assert "OPTIONS" in health.headers["access-control-allow-methods"]
    assert "access-control-allow-credentials" not in health.headers

    session = client.options(
        "/api/session",
        headers={
            "Origin": "https://portal.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert session.headers.get("access-control-allow-origin") != "*"


def test_page_lifecycle_endpoints_are_available(monkeypatch) -> None:
    monkeypatch.setenv("LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR", "1")
    client = TestClient(create_app())
    assert client.get("/api/system/health").json()["page_close_exit_enabled"] is False
    assert client.post("/api/system/page-close-mode", json={"enabled": True}).json() == {
        "status": "ok",
        "page_close_exit_enabled": True,
    }
    assert client.get("/api/system/health").json()["page_close_exit_enabled"] is True
    assert client.post("/api/system/page-open", json={"client_id": "test-page"}).json() == {"status": "ok"}
    assert client.post("/api/system/heartbeat", json={"client_id": "test-page"}).json() == {"status": "ok"}
    assert client.post("/api/system/page-close", json={"client_id": "test-page"}).json() == {"status": "ok"}
    assert client.post("/api/system/page-open?client_id=query-page").json() == {"status": "ok"}
    assert client.post("/api/system/page-close?client_id=query-page").json() == {"status": "ok"}
    assert client.get("/api/system/page-close?client_id=query-page").json() == {"status": "ok"}


@pytest.mark.parametrize("codex_fails", [False, True])
def test_closing_one_page_does_not_close_other_pages_or_workers(monkeypatch, caplog, codex_fails) -> None:
    from liquidbiopsy_agent.agent import codex_runtime
    from liquidbiopsy_agent import local_setup
    monkeypatch.delenv("LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR", raising=False)
    callbacks, exits, cleaned = [], [], []
    real_thread = threading.Thread
    def thread_factory(*args, **kwargs):
        if kwargs.get("name") == "liquid-web-page-close-exit":
            callbacks.append(kwargs["target"])
            return SimpleNamespace(start=lambda: None)
        return real_thread(*args, **kwargs)
    monkeypatch.setattr(web_app.threading, "Thread", thread_factory)
    monkeypatch.setattr(web_app.os, "_exit", lambda code: exits.append(code))
    def stop_codex():
        cleaned.append("codex")
        if codex_fails:
            raise OSError("Synthetic worker cleanup failure")
    monkeypatch.setattr(codex_runtime, "shutdown_codex_runtime", stop_codex)
    monkeypatch.setattr(local_setup, "request_managed_ollama_stop", lambda: cleaned.append("ollama"))
    jobs = JobManager()
    job = jobs.create_job(session_id="page-test", kind="analysis")
    monkeypatch.setattr(web_app, "JobManager", lambda: jobs)
    monkeypatch.setattr(jobs, "terminate_worker_process", lambda active: cleaned.append(active.job_id))
    client = TestClient(create_app())
    monkeypatch.setattr(client.app.state.local_model_downloads, "shutdown", lambda: cleaned.append("downloads"))
    client.post("/api/system/page-close-mode", json={"enabled": True})
    for page in ("closed-tab", "open-tab"):
        client.post("/api/system/page-open", json={"client_id": page})
    client.post("/api/system/page-close", json={"client_id": "closed-tab"})
    with monkeypatch.context() as clock:
        clock.setattr(web_app, "time", SimpleNamespace(time=lambda: time.time() + 5, sleep=lambda delay: None))
        callbacks.pop(0)()
    assert not exits and not cleaned and not job.cancel_event.is_set()
    client.post("/api/system/page-close", json={"client_id": "open-tab"})
    with monkeypatch.context() as clock:
        clock.setattr(web_app, "time", SimpleNamespace(time=lambda: time.time() + 5, sleep=lambda delay: None))
        callbacks.pop(0)()
    assert job.cancel_event.is_set()
    assert exits == [0] and cleaned == [job.job_id, "codex", "downloads", "ollama"]
    assert ("Could not stop Codex runtime during shutdown" in caplog.text) == codex_fails


@pytest.mark.parametrize("codex", [None, SimpleNamespace()])
def test_idle_shutdown_leaves_unused_or_importing_codex_alone(monkeypatch, caplog, codex) -> None:
    from liquidbiopsy_agent import local_setup
    # An unavailable or partially imported optional module owns no active runtime.
    monkeypatch.setitem(sys.modules, "liquidbiopsy_agent.agent.codex_runtime", codex)
    closed = []
    monkeypatch.setattr(local_setup, "request_managed_ollama_stop", lambda: closed.append("ollama"))
    app = create_app()
    monkeypatch.setattr(app.state.local_model_downloads, "shutdown", lambda: closed.append("downloads"))
    with TestClient(app):
        pass
    assert closed == ["downloads", "ollama"]
    assert "during shutdown" not in caplog.text


def test_set_dataset_requires_existing_path() -> None:
    if importlib.util.find_spec("torch") is None:
        pytest.skip("assistant scan requires torch")
    client = TestClient(create_app())
    sid = client.post("/api/session", json={}).json()["session_id"]
    client.post(f"/api/session/{sid}/dataset", json={"path": "nonexistent_dataset_xyz"})
    s = client.post(f"/api/session/{sid}/scan")
    assert s.status_code == 400


def test_artifact_endpoint_serves_file_from_data_root(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    report_dir = dataset / "assistant" / "reports"
    external_site_dir = dataset / "site"
    report_dir.mkdir(parents=True)
    external_site_dir.mkdir(parents=True)
    artifact = report_dir / "autopilot_report_smoke.md"
    ordinary_file = dataset / "hello.txt"
    external_html = external_site_dir / "report.html"
    artifact.write_text("agent report", encoding="utf-8")
    ordinary_file.write_text("hello web ui", encoding="utf-8")
    external_html.write_text("<html>external mirrored site</html>", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    client.post(f"/api/session/{sid}/dataset", json={"path": "demo_dataset"})
    owned = stage_owned_outputs(sid, dataset)
    r = client.get(f"/api/session/{sid}/artifact", params={"path": str(owned / "assistant/reports/autopilot_report_smoke.md")})
    plain = client.get(f"/api/session/{sid}/artifact", params={"path": "demo_dataset/hello.txt"})
    external = client.get(f"/api/session/{sid}/artifact", params={"path": "demo_dataset/site/report.html"})
    external_text = client.get(f"/api/session/{sid}/file", params={"path": "demo_dataset/site/report.html"})

    assert r.status_code == 200
    assert r.text == "agent report"
    assert plain.status_code == 400
    assert external.status_code == 400
    assert external_text.status_code == 400


def test_delete_results_removes_report_and_associated_generated_files(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    report_dir = dataset / "assistant" / "reports"
    review_dir = dataset / "assistant" / "reviews"
    raw_dir = dataset / "raw"
    report_dir.mkdir(parents=True)
    review_dir.mkdir(parents=True)
    raw_dir.mkdir(parents=True)
    report = report_dir / "autopilot_report_20260619_120000.md"
    review_json = review_dir / "assistant_review_20260619_115959.json"
    review_txt = review_dir / "assistant_review_20260619_115959.txt"
    raw_note = raw_dir / "do_not_delete.md"
    review_json.write_text('{"ok": true}\n', encoding="utf-8")
    review_txt.write_text("review text\n", encoding="utf-8")
    raw_note.write_text("raw note\n", encoding="utf-8")
    report.write_text(
        "\n".join(
            [
                "# Report",
                "",
                "## Associated Generated Files",
                "",
                "<!-- liquid-agent-associated-files-v1 -->",
                f"- `{report}`",
                f"- `{review_json}`",
                f"- `{review_txt}`",
                f"- `{raw_note}`",
                "",
            ]
        ),
        encoding="utf-8",
    )

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    client.post(f"/api/session/{sid}/dataset", json={"path": "demo_dataset"})
    owned = stage_owned_outputs(sid, dataset)
    report = owned / report.relative_to(dataset)
    review_json = owned / review_json.relative_to(dataset)
    review_txt = owned / review_txt.relative_to(dataset)
    text = report.read_text().replace(str(dataset / "assistant"), str(owned / "assistant"))
    report.write_text(text)

    deleted = client.request(
        "DELETE",
        f"/api/session/{sid}/results",
        json={"path": str(report)},
    )

    assert deleted.status_code == 200, deleted.text
    payload = deleted.json()
    assert str(report) in payload["deleted"]
    assert str(review_json) in payload["deleted"]
    assert str(review_txt) in payload["deleted"]
    assert any(str(raw_note) in item for item in payload["skipped"])
    assert not report.exists()
    assert not review_json.exists()
    assert not review_txt.exists()
    assert raw_note.exists()


def test_unowned_dataset_wide_deletion_is_disabled(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    raw_dir = dataset / "suppl"
    generated_dirs = [
        dataset / "assistant" / "reports",
        dataset / "analysis" / "cfdna_raw",
        dataset / "visualisation" / "cfdna_raw",
        dataset / "log",
    ]
    raw_dir.mkdir(parents=True)
    (raw_dir / "sample.bb").write_text("raw browser track placeholder\n", encoding="utf-8")
    for directory in generated_dirs:
        directory.mkdir(parents=True)
        (directory / "generated.txt").write_text("generated\n", encoding="utf-8")

    client = TestClient(create_app())
    deleted = client.request("DELETE", "/api/workspace-generated", json={"path": str(dataset)})

    assert deleted.status_code == 410, deleted.text
    assert raw_dir.exists()
    assert (raw_dir / "sample.bb").exists()
    for directory in generated_dirs:
        assert directory.exists()


def test_results_for_nested_dataset_subdir_resolve_to_accession_root(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "geo" / "GSE999999"
    selected_subdir = dataset / "suppl"
    landing_dir = dataset / "landing_pages"
    metadata_dir = dataset / "metadata"
    mirror_dir = dataset / "publication_site"
    site_dir = dataset / "site"
    source_site_dir = dataset / "source_site"
    publication_pages_dir = dataset / "publication_pages"
    publication_page_variant_dir = dataset / "analysis" / "publication-page"
    webpage_dir = dataset / "webpages"
    web_page_variant_dir = dataset / "visualisation" / "web-page"
    supplementary_dir = dataset / "supplementary"
    external_page_variant_dir = dataset / "visualisation" / "external_page"
    source_page_variant_dir = dataset / "source-page"
    download_page_variant_dir = dataset / "download-page"
    pubmed_cache_variant_dir = dataset / "analysis" / "cfdna" / "pubmed_cache"
    article_archive_variant_dir = dataset / "visualisation" / "cfdna" / "article_archive"
    nested_site_dir = dataset / "visualisation" / "site"
    nested_publication_site_dir = dataset / "visualisation" / "publication_site"
    result_dir = dataset / "visualisation" / "cfdna" / "matrix"
    latest_result_dir = dataset / "visualisation" / "cfdna" / "latest_run"
    internal_report_dir = dataset / "analysis" / "run_20260613_120000" / "reports"
    report_dir = dataset / "assistant" / "reports"
    ledger_dir = dataset / "assistant" / "ledger"
    selected_subdir.mkdir(parents=True)
    landing_dir.mkdir(parents=True)
    metadata_dir.mkdir(parents=True)
    mirror_dir.mkdir(parents=True)
    site_dir.mkdir(parents=True)
    source_site_dir.mkdir(parents=True)
    publication_pages_dir.mkdir(parents=True)
    publication_page_variant_dir.mkdir(parents=True)
    webpage_dir.mkdir(parents=True)
    web_page_variant_dir.mkdir(parents=True)
    supplementary_dir.mkdir(parents=True)
    external_page_variant_dir.mkdir(parents=True)
    source_page_variant_dir.mkdir(parents=True)
    download_page_variant_dir.mkdir(parents=True)
    pubmed_cache_variant_dir.mkdir(parents=True)
    article_archive_variant_dir.mkdir(parents=True)
    nested_site_dir.mkdir(parents=True)
    nested_publication_site_dir.mkdir(parents=True)
    result_dir.mkdir(parents=True)
    latest_result_dir.mkdir(parents=True)
    internal_report_dir.mkdir(parents=True)
    report_dir.mkdir(parents=True)
    ledger_dir.mkdir(parents=True)
    (selected_subdir / "input_matrix.csv").write_text("feature,S1\nA,1\n", encoding="utf-8")
    (landing_dir / "GEO_GSE999999.html").write_text("<html>external geo page</html>", encoding="utf-8")
    (metadata_dir / "catalog_record.json").write_text('{"source":"geo"}', encoding="utf-8")
    (mirror_dir / "report.html").write_text("<html>external mirrored publication report</html>", encoding="utf-8")
    (site_dir / "report.html").write_text("<html>external mirrored site report</html>", encoding="utf-8")
    (source_site_dir / "study_home.html").write_text("<html>external study site</html>", encoding="utf-8")
    (publication_pages_dir / "pubmed_record.html").write_text("<html>pubmed</html>", encoding="utf-8")
    (publication_page_variant_dir / "plot_interactive.html").write_text("<html>publication mirror</html>", encoding="utf-8")
    (webpage_dir / "ncbi_project.html").write_text("<html>ncbi</html>", encoding="utf-8")
    (web_page_variant_dir / "summary_interactive.html").write_text("<html>web page mirror</html>", encoding="utf-8")
    (supplementary_dir / "supplement_table.html").write_text("<html>supplement</html>", encoding="utf-8")
    (external_page_variant_dir / "projection_interactive.html").write_text("<html>external mirror</html>", encoding="utf-8")
    (source_page_variant_dir / "figure_interactive.html").write_text("<html>source mirror</html>", encoding="utf-8")
    (download_page_variant_dir / "analysis_interactive.html").write_text("<html>downloaded page</html>", encoding="utf-8")
    (pubmed_cache_variant_dir / "projection_interactive.html").write_text("<html>pubmed-like cached plot</html>", encoding="utf-8")
    (article_archive_variant_dir / "cfdna_article_interactive.html").write_text("<html>article cache</html>", encoding="utf-8")
    (nested_site_dir / "index.html").write_text("<html>nested external site</html>", encoding="utf-8")
    (nested_publication_site_dir / "index.html").write_text("<html>nested publication site</html>", encoding="utf-8")
    old_projection = result_dir / "projection_interactive.html"
    latest_projection = latest_result_dir / "projection_interactive.html"
    external_looking_interactive = latest_result_dir / "publication_interactive.html"
    generic_site_widget = latest_result_dir / "plot_interactive.html"
    generic_html_report = latest_result_dir / "report.html"
    internal_html_report = internal_report_dir / "report.html"
    report = report_dir / "autopilot_report_20260613_120000.md"
    concept_book = ledger_dir / "analysis_concept_book.json"
    old_projection.write_text("<html>old plot</html>", encoding="utf-8")
    latest_projection.write_text("<html>latest plot</html>", encoding="utf-8")
    external_looking_interactive.write_text("<html>external publication widget</html>", encoding="utf-8")
    generic_site_widget.write_text("<html>generic embedded site widget</html>", encoding="utf-8")
    generic_html_report.write_text("<html>generic html report</html>", encoding="utf-8")
    internal_html_report.write_text("<html>agent pipeline report</html>", encoding="utf-8")
    report.write_text("# Agent report\n", encoding="utf-8")
    concept_book.write_text('{"schema":"liquid_agent.analysis_concept_book.v1"}\n', encoding="utf-8")
    (result_dir / "._projection_interactive.html").write_text("hidden macOS sidecar", encoding="utf-8")
    now = time.time()
    os.utime(old_projection, (now - 200, now - 200))
    os.utime(report, (now - 100, now - 100))
    os.utime(latest_projection, (now, now))

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    selected = client.post(f"/api/session/{sid}/dataset", json={"path": "geo/GSE999999/suppl"})
    assert selected.status_code == 200
    assert client.get(f"/api/session/{sid}/results").json()["artifacts"] == []
    owned = stage_owned_outputs(sid, dataset)

    results = client.get(f"/api/session/{sid}/results")

    assert results.status_code == 200
    payload = results.json()
    assert payload["dataset_resolved"] == str(owned)
    artifact_names = {item["name"] for item in payload["artifacts"]}
    assert "autopilot_report_20260613_120000.md" in artifact_names
    assert "analysis_concept_book.json" in artifact_names
    assert not any(item["name"].lower().endswith((".html", ".htm")) for item in payload["artifacts"])
    assert "._projection_interactive.html" not in artifact_names
    assert "GEO_GSE999999.html" not in artifact_names
    assert "index.html" not in artifact_names
    assert "publication_interactive.html" not in artifact_names
    assert "plot_interactive.html" not in artifact_names
    assert "input_matrix.csv" not in artifact_names
    assert "catalog_record.json" not in artifact_names
    assert not any("publication_site/report.html" in item["path"] for item in payload["artifacts"])
    assert not any("source_site/study_home.html" in item["path"] for item in payload["artifacts"])
    assert not any("publication_pages/pubmed_record.html" in item["path"] for item in payload["artifacts"])
    assert not any("publication-page/plot_interactive.html" in item["path"] for item in payload["artifacts"])
    assert not any("webpages/ncbi_project.html" in item["path"] for item in payload["artifacts"])
    assert not any("web-page/summary_interactive.html" in item["path"] for item in payload["artifacts"])
    assert not any("supplementary/supplement_table.html" in item["path"] for item in payload["artifacts"])
    assert not any("external_page/projection_interactive.html" in item["path"] for item in payload["artifacts"])
    assert not any("source-page/figure_interactive.html" in item["path"] for item in payload["artifacts"])
    assert not any("download-page/analysis_interactive.html" in item["path"] for item in payload["artifacts"])
    assert not any("pubmed_cache/projection_interactive.html" in item["path"] for item in payload["artifacts"])
    assert not any("article_archive/cfdna_article_interactive.html" in item["path"] for item in payload["artifacts"])
    assert not any("visualisation/cfdna/latest_run/report.html" in item["path"] for item in payload["artifacts"])
    assert not any("visualisation/site/index.html" in item["path"] for item in payload["artifacts"])
    assert not any("visualisation/publication_site/index.html" in item["path"] for item in payload["artifacts"])
    assert not any("analysis/run_20260613_120000/reports/report.html" in item["path"] for item in payload["artifacts"])
    assert all(isinstance(item["modified_time"], float) for item in payload["artifacts"])
    concept_book_artifact = next(item for item in payload["artifacts"] if item["name"] == "analysis_concept_book.json")
    fetched = client.get(f"/api/session/{sid}/artifact", params={"path": concept_book_artifact["path"]})
    assert fetched.status_code == 200
    assert "liquid_agent.analysis_concept_book.v1" in fetched.text


def test_results_for_joint_parent_include_joint_and_source_reports(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    joint_dir = data_root / "assistant" / "joint_reports"
    source_a_report_dir = data_root / "cohort_a" / "assistant" / "reports"
    source_b_report_dir = data_root / "cohort_b" / "assistant" / "reports"
    external_site = data_root / "landing_pages"
    joint_dir.mkdir(parents=True)
    source_a_report_dir.mkdir(parents=True)
    source_b_report_dir.mkdir(parents=True)
    external_site.mkdir(parents=True)
    (joint_dir / "joint_autopilot_report_20260613_120000.md").write_text("# Joint report\n", encoding="utf-8")
    (joint_dir / "joint_source_inventory_20260613_120000.csv").write_text("source_id,name\n1,cohort_a\n", encoding="utf-8")
    (joint_dir / "joint_source_inventory_20260613_120000.json").write_text('[{"name":"cohort_a"}]\n', encoding="utf-8")
    (source_a_report_dir / "autopilot_report_20260613_120001.md").write_text("# Source A\n", encoding="utf-8")
    (source_b_report_dir / "autopilot_report_20260613_120002.md").write_text("# Source B\n", encoding="utf-8")
    (external_site / "GEO_GSE000000.html").write_text("<html>external</html>\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    selected = client.post(f"/api/session/{sid}/dataset", json={"path": str(data_root)})
    assert selected.status_code == 200
    assert client.get(f"/api/session/{sid}/results").json()["artifacts"] == []
    stage_owned_outputs(sid, data_root)
    for source in (data_root / "cohort_a", data_root / "cohort_b"):
        stage_owned_outputs(sid, source)

    results = client.get(f"/api/session/{sid}/results")

    assert results.status_code == 200
    artifact_paths = {item["path"] for item in results.json()["artifacts"]}
    assert any("assistant/joint_reports/joint_autopilot_report_" in path for path in artifact_paths)
    assert any("assistant/joint_reports/joint_source_inventory_" in path for path in artifact_paths)
    assert any(path.endswith("autopilot_report_20260613_120001.md") for path in artifact_paths)
    assert any(path.endswith("autopilot_report_20260613_120002.md") for path in artifact_paths)
    assert not any("landing_pages/GEO_GSE000000.html" in path for path in artifact_paths)


def test_results_for_attached_sources_include_each_source_when_active_path_is_narrow(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_root = tmp_path / "data_root"
    data_root.mkdir()
    source_a = tmp_path / "drive_a" / "cohort_a"
    source_b = tmp_path / "drive_b" / "cohort_b"
    for source, title in ((source_a, "Source A"), (source_b, "Source B")):
        report_dir = source / "assistant" / "reports"
        report_dir.mkdir(parents=True)
        (source / f"{source.name}.bed").write_text("chr1\t10\t80\n", encoding="utf-8")
        (report_dir / f"autopilot_report_{source.name}.md").write_text(f"# {title}\n", encoding="utf-8")

    def first_source_workspace(sources: list[object], **_kwargs: object) -> Path:
        return Path(str(getattr(sources[0], "path"))).resolve()

    monkeypatch.setattr("liquidbiopsy_agent.shell.joint_workspace_root", first_source_workspace)

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.post(f"/api/session/{sid}/sources", json={"path": str(source_a)}).status_code == 200
    added_b = client.post(f"/api/session/{sid}/sources", json={"path": str(source_b)})
    assert added_b.status_code == 200
    assert added_b.json()["session"]["active_path"] == str(source_a.resolve())
    stage_owned_outputs(sid, source_a)
    stage_owned_outputs(sid, source_b)

    results = client.get(f"/api/session/{sid}/results")

    assert results.status_code == 200
    artifact_paths = {item["path"] for item in results.json()["artifacts"]}
    assert any(path.endswith("autopilot_report_cohort_a.md") for path in artifact_paths)
    assert any(path.endswith("autopilot_report_cohort_b.md") for path in artifact_paths)


def test_message_endpoint_routes_greeting_to_shell_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")

    def fake_run_chat(_console: object, state: object, text: str) -> None:
        state.chat_history.append({"role": "user", "content": text})
        state.chat_history.append({"role": "assistant", "content": "Hi from the existing shell chat logic."})
        state.current_phase = "chatting"

    monkeypatch.setattr(assistant_service, "_run_chat", fake_run_chat)
    client = TestClient(create_app())
    sid = client.post("/api/session", json={}).json()["session_id"]

    r = client.post(f"/api/session/{sid}/message", json={"message": "hello"})

    assert r.status_code == 200
    payload = r.json()
    assert payload["route"] == "chat"
    assert "Hi from the existing shell chat logic." in payload["reply"]
    assert "new chat" in payload["reply"].lower()
    assert "dataset path" in payload["reply"].lower()
    assert payload["session"]["active_path"] is None
    assert payload["session"]["current_phase"] == "idle"


def test_message_endpoint_keeps_shell_replies_question_specific(monkeypatch: pytest.MonkeyPatch) -> None:
    from liquidbiopsy_agent.shell import _chat_fallback_response

    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")

    def fake_run_chat(_console: object, state: object, text: str) -> None:
        state.chat_history.append({"role": "user", "content": text})
        state.chat_history.append({"role": "assistant", "content": _chat_fallback_response(state, text)})
        state.current_phase = "chatting"

    monkeypatch.setattr(assistant_service, "_run_chat", fake_run_chat)
    client = TestClient(create_app())
    sid = client.post("/api/session", json={}).json()["session_id"]

    attach = client.post(f"/api/session/{sid}/message", json={"message": "how do I attach a dataset folder?"})
    vaf = client.post(f"/api/session/{sid}/message", json={"message": "what is VAF?"})

    assert attach.status_code == 200
    assert vaf.status_code == 200
    assert attach.json()["reply"] != vaf.json()["reply"]
    assert "dataset folder" in attach.json()["reply"].lower()
    assert "variant allele fraction" in vaf.json()["reply"].lower()


def test_message_endpoint_returns_concise_no_data_web_guidance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")

    def fail_if_shell_chat_runs(_console: object, _state: object, _text: str) -> None:
        raise AssertionError("generic no-data web guidance should not dump shell documentation excerpts")

    monkeypatch.setattr(assistant_service, "_run_chat", fail_if_shell_chat_runs)
    client = TestClient(create_app())
    sid = client.post("/api/session", json={}).json()["session_id"]

    r = client.post(f"/api/session/{sid}/message", json={"message": "I have no data drive right now. What can I do first?"})

    assert r.status_code == 200
    payload = r.json()
    reply = payload["reply"].lower()
    assert payload["route"] == "chat"
    assert "plain chat" in reply
    assert "sources" in reply
    assert "project documentation" not in reply
    assert payload["session"]["current_phase"] == "idle"


def test_message_endpoint_keeps_dataset_capability_question_as_chat(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    data_root = tmp_path / "data_root"
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    (suppl / "GSE71378_SAMPLE01.bb").write_text("browser track placeholder\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)}).status_code == 200

    r = client.post(f"/api/session/{sid}/message", json={"message": "Can I encode these samples?"})

    assert r.status_code == 200
    payload = r.json()
    assert payload["route"] == "chat"
    assert "Plan updated" not in payload["reply"]


def test_message_endpoint_task_title_request_starts_run_route(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    data_root = tmp_path / "data_root"
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    (suppl / "GSE71378_SAMPLE01.bb").write_text("browser track placeholder\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)}).status_code == 200

    r = client.post(f"/api/session/{sid}/message", json={"message": "Create cfDNA Raw-Signal Plots"})

    assert r.status_code == 200
    payload = r.json()
    assert payload["route"] == "run"
    assert payload["task_key"] == "cfdna_raw_signal_visualization"
    assert "Create cfDNA Raw-Signal Plots" in payload["reply"]


def test_message_endpoint_run_it_starts_recommended_task(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    data_root = tmp_path / "data_root"
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    (suppl / "GSE71378_SAMPLE01.bb").write_text("browser track placeholder\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)}).status_code == 200

    r = client.post(f"/api/session/{sid}/message", json={"message": "run it"})

    assert r.status_code == 200
    payload = r.json()
    assert payload["route"] == "run"
    assert payload["task_key"]
    assert "recommended step" in payload["reply"]
    assert "Plan updated" not in payload["reply"]


def test_message_plan_goal_is_used_when_running_selected_task(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    data_root = tmp_path / "data_root"
    dataset = data_root / "datasets" / "geo" / "GSE71378"
    visual_tracks = dataset / "visualisation" / "cfdna_raw" / "assistant_001" / "browser_tracks"
    visual_tracks.mkdir(parents=True)
    (visual_tracks / "cfdna_raw_browser_tracks__bigbed_track_summary.csv").write_text(
        "file_name,n_intervals_counted,total_interval_bp\nA.bb,100,1000\nB.bb,200,2000\n",
        encoding="utf-8",
    )
    (visual_tracks / "cfdna_raw_browser_tracks__bigbed_chromosome_summary.csv").write_text(
        "file_name,chromosome,chrom_size,n_intervals,total_interval_bp\n"
        "A.bb,chrX,1000,50,500\nB.bb,chrX,1000,100,1000\n",
        encoding="utf-8",
    )

    seen: dict[str, str] = {}

    def fake_execute(task: object, **kwargs: object) -> object:
        seen["task_key"] = str(getattr(task, "key", ""))
        seen["goal"] = str(kwargs.get("goal") or "")
        return SimpleNamespace(
            success=True,
            summary={"task": seen["task_key"], "summary_excerpt": "focused task ran"},
            failure=None,
            recovery_attempts=[],
        )

    monkeypatch.setattr(assistant_service, "execute_assistant_task_with_recovery", fake_execute)

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)}).status_code == 200

    goal = (
        "Plan a concrete follow-up focused on chrX variability and the strongest browser-track similarity. "
        "I want a new analysis, not a repeat review."
    )
    stage_owned_outputs(sid, dataset)
    message = client.post(f"/api/session/{sid}/message", json={"message": goal})

    assert message.status_code == 200
    assert message.json()["plan"]["recommended_task_key"] == "cfdna_browser_track_focused_followup"

    run = client.post(f"/api/session/{sid}/tasks/cfdna_browser_track_focused_followup/run")

    assert run.status_code == 200
    assert run.json()["success"] is True
    assert seen == {"task_key": "cfdna_browser_track_focused_followup", "goal": goal}


def test_message_endpoint_uses_llm_first_without_dataset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIQUID_AGENT_CONTROLLER", "langgraph")  # Legacy adapter contract.
    class FakeClient:
        enabled = True
        provider = "gemini"
        model = "gemini-test"
        base_url = None
        model_path = None

        def complete(self, prompt: str) -> str:
            assert "User message:" in prompt
            return "LLM-first answer: ask a question, then attach a local dataset folder when ready."

        def status(self) -> dict[str, object]:
            return {"enabled": True, "provider": self.provider, "model": self.model}

    monkeypatch.setattr("liquidbiopsy_agent.shell.LLMClient", lambda **_kwargs: FakeClient())
    client = TestClient(create_app())
    sid = client.post("/api/session", json={}).json()["session_id"]

    r = client.post(f"/api/session/{sid}/message", json={"message": "I have no data drive right now. What can I do first?"})

    assert r.status_code == 200
    payload = r.json()
    assert payload["reply"].startswith("LLM-first answer")
    assert "Below is local fallback guidance" not in payload["reply"]


def test_message_endpoint_reports_llm_failure_before_no_data_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIQUID_AGENT_CONTROLLER", "langgraph")  # Explicit rollback mode only.
    class FailingClient:
        enabled = True
        provider = "openai"
        model = "gpt-test"
        base_url = None
        model_path = None
        last_error = ""
        last_error_kind = ""

        def complete(self, _prompt: str) -> str:
            type(self).last_error = "RuntimeError: 401 unauthorized"
            type(self).last_error_kind = "auth_or_quota"
            raise RuntimeError("401 unauthorized")

        def status(self) -> dict[str, object]:
            return {
                "enabled": True,
                "provider": self.provider,
                "model": self.model,
                "last_error": type(self).last_error,
                "last_error_kind": type(self).last_error_kind,
            }

    monkeypatch.setattr("liquidbiopsy_agent.shell.LLMClient", lambda **_kwargs: FailingClient())
    client = TestClient(create_app())
    sid = client.post("/api/session", json={}).json()["session_id"]

    r = client.post(f"/api/session/{sid}/message", json={"message": "I have no data drive right now. What can I do first?"})

    assert r.status_code == 200
    reply = r.json()["reply"].lower()
    assert "api key" in reply
    assert "billing" in reply
    assert "quota" in reply
    assert "local fallback" in reply
    assert "plain chat" in reply


def test_message_endpoint_applies_dataset_path_from_shell_parser(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LIQUID_AGENT_CONTROLLER", "langgraph")
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    dataset.mkdir(parents=True)

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]

    r = client.post(f"/api/session/{sid}/message", json={"message": f"use dataset {dataset}"})

    assert r.status_code == 200
    payload = r.json()
    assert payload["route"] == "attach_source"
    assert payload["session"]["active_path"] == str(dataset.resolve())
    assert payload["dataset_path"] == str(dataset.resolve())
    assert payload["session"]["current_phase"] == "idle"


def test_message_endpoint_does_not_bind_result_followup_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    report = dataset / "assistant" / "reports" / "autopilot_report.md"
    report.parent.mkdir(parents=True)
    report.write_text("# Report\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    added = client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)})
    assert added.status_code == 200

    message = (
        "Liquid Agent result follow-up context.\n\n"
        "Review this selected result.\n\n"
        f"Artifact path: {report}\n\n"
        "Artifact excerpt:\n```\n"
        f"Input path: {dataset}\n"
        "```\n"
    )
    r = client.post(f"/api/session/{sid}/message", json={"message": message})

    assert r.status_code == 200
    payload = r.json()
    assert payload.get("dataset_path") is None
    assert payload["session"]["active_path"] == str(dataset.resolve())
    assert payload["session"]["active_path"] != str(report.resolve())
    assert "Selected result" in payload["reply"]
    assert "autopilot_report.md" in payload["reply"]


def test_message_endpoint_result_followup_summarizes_autopilot_report_locally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    report = dataset / "assistant" / "reports" / "autopilot_report.md"
    report.parent.mkdir(parents=True)
    report.write_text(
        "\n".join(
            [
                "# Liquid Agent Autopilot Report",
                "",
                "## Stop Reason",
                "",
                "- Reason: `workflow_stabilized`",
                "- Explanation: All ready tasks completed.",
                "",
                "## Immediate Next Actions",
                "",
                "- Inspect the structured result evaluation.",
                "- Continue from pending fragmentomics follow-up.",
                "",
                "## Completed Workflow",
                "",
                "1. **Analyze cfDNA Downstream Outputs**",
                "",
                "## Result Evaluation",
                "",
                "- Scientific signal: `usable_signal_matrix`",
                "- QC status: `pass`",
                "",
                "## Plan Ledger",
                "",
                "- Plan versions: 2",
                "- Run records: 3",
                "- Result evaluations: 2",
            ]
        ),
        encoding="utf-8",
    )

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    added = client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)})
    assert added.status_code == 200

    message = (
        "Liquid Agent result follow-up context.\n\n"
        "Review this selected result.\n\n"
        "Artifact name: autopilot_report.md\n"
        f"Artifact path: {report}\n\n"
        "Artifact excerpt:\n```markdown\n"
        f"{report.read_text(encoding='utf-8')}\n"
        "```\n"
    )
    r = client.post(f"/api/session/{sid}/message", json={"message": message})

    assert r.status_code == 200
    payload = r.json()
    assert "Autopilot report: final run summary and audit record" in payload["reply"]
    assert "workflow_stabilized" in payload["reply"]
    assert "Immediate next actions" in payload["reply"]
    assert "Analyze cfDNA Downstream Outputs" in payload["reply"]
    assert "usable_signal_matrix" in payload["reply"]
    assert "plan versions=2" in payload["reply"]
    assert "continue from the latest results" in payload["reply"]


def test_message_endpoint_result_followup_summarizes_json_locally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    summary = dataset / "analysis" / "cfdna" / "assistant_run" / "cfdna_analysis_summary.json"
    summary.parent.mkdir(parents=True)
    summary.write_text(
        json.dumps(
            {
                "modules": {
                    "fragmentomics": {"samples": 9, "labels_provided": True, "outlier_samples": []},
                    "cnv": {"samples": 9, "bins": 128},
                },
                "summary_json": str(summary),
            }
        ),
        encoding="utf-8",
    )

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    added = client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)})
    assert added.status_code == 200

    message = (
        "Liquid Agent result follow-up context.\n\n"
        "Review this selected result.\n\n"
        "Artifact name: cfdna_analysis_summary.json\n"
        f"Artifact path: {summary}\n\n"
        "Artifact excerpt:\n```json\n"
        f"{summary.read_text(encoding='utf-8')}\n"
        "```\n"
    )
    r = client.post(f"/api/session/{sid}/message", json={"message": message})

    assert r.status_code == 200
    payload = r.json()
    assert "Modules reported" in payload["reply"]
    assert "fragmentomics" in payload["reply"]
    assert "cnv" in payload["reply"]
    assert "samples=9" in payload["reply"]
    assert "Generated references" in payload["reply"]


def test_message_endpoint_result_followup_summarizes_concept_book_locally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    concept_book = dataset / "assistant" / "ledger" / "analysis_concept_book.json"
    concept_book.parent.mkdir(parents=True)
    concept_book.write_text(
        json.dumps(
            {
                "schema": "liquid_agent.analysis_concept_book.v1",
                "latest_result_evaluation_id": "result_evaluation_004",
                "summary": {
                    "total_unique_concepts": 2,
                    "counts": {"pending": 1, "actioned": 0, "blocked": 1, "generated": 0},
                },
                "sections": {
                    "blocked": [{"question": "Can the blocked CNV follow-up be completed?"}],
                    "pending": [{"question": "Should methylation features be plotted by group?"}],
                    "actioned": [],
                    "generated": [],
                },
            }
        ),
        encoding="utf-8",
    )

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    added = client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)})
    assert added.status_code == 200

    message = (
        "Liquid Agent result follow-up context.\n\n"
        "Review this selected result.\n\n"
        "Artifact name: analysis_concept_book.json\n"
        f"Artifact path: {concept_book}\n\n"
        "Artifact excerpt:\n```json\n"
        f"{concept_book.read_text(encoding='utf-8')}\n"
        "```\n"
    )
    r = client.post(f"/api/session/{sid}/message", json={"message": message})

    assert r.status_code == 200
    payload = r.json()
    assert "Analysis concept book" in payload["reply"]
    assert "pending=1" in payload["reply"]
    assert "blocked=1" in payload["reply"]
    assert "blocked CNV follow-up" in payload["reply"]
    assert "methylation features" in payload["reply"]
    assert "result_evaluation_004" in payload["reply"]
    assert "resolve any blocked concepts" in payload["reply"]


def test_message_endpoint_result_followup_summarizes_plan_ledger_locally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    plan_path = dataset / "assistant" / "ledger" / "plan_002.json"
    plan_path.parent.mkdir(parents=True)
    plan_path.write_text(
        json.dumps(
            {
                "plan_id": "plan_002",
                "objective": "continue liquid-biopsy analysis after first outputs",
                "recommended_task_key": "cfdna_visualization",
                "why_this_plan_is_new": "Result-driven concept memory changed.",
                "tasks": [
                    {"task_key": "cfdna_analysis", "status": "completed"},
                    {"task_key": "cfdna_visualization", "status": "ready"},
                    {"task_key": "liquid_biopsy_method_advisor", "status": "blocked"},
                ],
                "plan_novelty": {
                    "change_drivers": ["concept_memory_changed", "result_evaluation_recorded"],
                },
                "recommendation_audit": {
                    "initial_recommended_task_key": "review_results",
                    "final_recommended_task_key": "cfdna_visualization",
                    "minimum_output_gap_task_keys": ["cfdna_visualization"],
                    "adjustments": [
                        {
                            "source": "minimum_output_contract",
                            "from": "review_results",
                            "to": "cfdna_visualization",
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    added = client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)})
    assert added.status_code == 200

    message = (
        "Liquid Agent result follow-up context.\n\n"
        "Review this selected result.\n\n"
        "Artifact name: plan_002.json\n"
        f"Artifact path: {plan_path}\n\n"
        "Artifact excerpt:\n```json\n"
        f"{plan_path.read_text(encoding='utf-8')}\n"
        "```\n"
    )
    r = client.post(f"/api/session/{sid}/message", json={"message": message})

    assert r.status_code == 200
    payload = r.json()
    assert "Plan `plan_002`" in payload["reply"]
    assert "cfdna_visualization" in payload["reply"]
    assert "Result-driven concept memory changed" in payload["reply"]
    assert "Task status counts" in payload["reply"]
    assert "Ready tasks" in payload["reply"]
    assert "concept_memory_changed" in payload["reply"]
    assert "Recommendation audit" in payload["reply"]
    assert "initial=`review_results`" in payload["reply"]
    assert "final=`cfdna_visualization`" in payload["reply"]
    assert "gap_tasks=cfdna_visualization" in payload["reply"]
    assert "minimum_output_contract" in payload["reply"]
    assert "run the recommended or ready task" in payload["reply"]


def test_message_endpoint_result_followup_summarizes_run_record_locally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    run_path = dataset / "assistant" / "ledger" / "run_001.json"
    run_path.parent.mkdir(parents=True)
    run_path.write_text(
        json.dumps(
            {
                "run_id": "run_001",
                "plan_id": "plan_002",
                "round_index": 3,
                "task_key": "cfdna_visualization",
                "title": "Create cfDNA Plots",
                "status": "failed",
                "summary": {},
                "generated_files": [],
                "verification": {"status": "blocked", "missing_output_kinds": ["figure"]},
                "failure": {"category": "missing_input", "message": "metadata labels were not available"},
                "recovery_attempts": [{"action": "rescan_and_replan"}],
            }
        ),
        encoding="utf-8",
    )

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    added = client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)})
    assert added.status_code == 200

    message = (
        "Liquid Agent result follow-up context.\n\n"
        "Review this selected result.\n\n"
        "Artifact name: run_001.json\n"
        f"Artifact path: {run_path}\n\n"
        "Artifact excerpt:\n```json\n"
        f"{run_path.read_text(encoding='utf-8')}\n"
        "```\n"
    )
    r = client.post(f"/api/session/{sid}/message", json={"message": message})

    assert r.status_code == 200
    payload = r.json()
    assert "Run record `run_001`" in payload["reply"]
    assert "cfdna_visualization" in payload["reply"]
    assert "status: `failed`" in payload["reply"]
    assert "missing=figure" in payload["reply"]
    assert "metadata labels were not available" in payload["reply"]
    assert "rescan_and_replan" in payload["reply"]
    assert "fix the recorded blocker" in payload["reply"]


def test_message_endpoint_result_followup_anchors_generic_llm_reply(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("LIQUID_AGENT_CONTROLLER", "langgraph")
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    report = dataset / "assistant" / "reports" / "autopilot_report.md"
    report.parent.mkdir(parents=True)
    report.write_text("# Report\n", encoding="utf-8")

    class GenericClient:
        enabled = True
        provider = "gemini"
        model = "gemini-test"
        base_url = None
        model_path = None

        def complete(self, _prompt: str) -> str:
            return "This output should be reviewed before running the next analysis step."

        def status(self) -> dict[str, object]:
            return {"enabled": True, "provider": self.provider, "model": self.model}

    monkeypatch.setattr("liquidbiopsy_agent.shell.LLMClient", lambda **_kwargs: GenericClient())

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    added = client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)})
    assert added.status_code == 200

    message = (
        "Liquid Agent result follow-up context.\n\n"
        "Review this selected result.\n\n"
        "Artifact name: autopilot_report.md\n"
        f"Artifact path: {report}\n\n"
        "Artifact excerpt:\n```\n# Report\n```\n"
    )
    r = client.post(f"/api/session/{sid}/message", json={"message": message})

    assert r.status_code == 200
    payload = r.json()
    assert "Selected result" in payload["reply"]
    assert "autopilot_report.md" in payload["reply"]
    assert "This output should be reviewed" in payload["reply"]


def test_message_endpoint_uses_llm_first_with_attached_dataset(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_AGENT_CONTROLLER", "langgraph")
    data_root = tmp_path / "data"
    dataset = data_root / "GSE_LLM_FIRST"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    (suppl / "methylation_matrix.tsv").write_text("gene\tcase_a\tcontrol_a\nA\t10\t2\nB\t9\t3\n", encoding="utf-8")

    prompts: list[str] = []

    class FakeClient:
        enabled = True
        provider = "gemini"
        model = "gemini-test"
        base_url = None
        model_path = None

        def complete(self, prompt: str) -> str:
            prompts.append(prompt)
            return "LLM dataset answer: GSE_LLM_FIRST contains methylation signal that can be summarized and plotted."

        def status(self) -> dict[str, object]:
            return {"enabled": True, "provider": self.provider, "model": self.model}

    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    monkeypatch.setattr("liquidbiopsy_agent.shell.LLMClient", lambda **_kwargs: FakeClient())
    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    added = client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)})
    assert added.status_code == 200

    r = client.post(f"/api/session/{sid}/message", json={"message": "What can you do with this dataset?"})

    assert r.status_code == 200
    payload = r.json()
    assert payload["reply"].startswith("LLM dataset answer")
    assert prompts
    assert "detected_signal" in prompts[-1]
    assert "Below is local fallback guidance" not in payload["reply"]


def test_message_endpoint_uses_attached_source_context(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))
    remember_professional_observation(
        "For methylation matrices, review promoter-level QC before projection plots or heatmaps.",
        domains=["methylation", "quality control"],
    )
    dataset = data_root / "datasets" / "geo" / "GSE186575"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    (suppl / "GSE186575_DNA-Met_CPM_matrix_promoter.tsv").write_text(
        "\n".join(
            [
                "gene|length\tCRC-PKU-01-wgs\tCRC-PKU-02-wgs\tNC-PKU-01-wgs\tNC-PKU-02-wgs",
                "GENE_A|100\t10\t11\t2\t3",
                "GENE_B|120\t9\t8\t3\t4",
                "GENE_C|90\t2\t3\t9\t10",
                "GENE_D|80\t5\t6\t5\t6",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    patched = client.patch(f"/api/session/{sid}", json={"llm_provider": "none", "llm_model": None})
    assert patched.status_code == 200
    added = client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)})
    assert added.status_code == 200

    r = client.post(
        f"/api/session/{sid}/message",
        json={"message": "What can you do with this dataset? Please inspect the current source."},
    )

    assert r.status_code == 200
    payload = r.json()
    reply = payload["reply"].lower()
    assert payload["route"] == "chat"
    assert "gse186575" in reply
    assert "methylation" in reply
    assert "planning cues" in reply
    assert "skill-guided planning cue" in reply
    assert "promoter-level qc" not in reply  # Unreviewed private memory stays local.
    assert "next safe step" in reply
    assert payload["session"]["current_phase"] == "idle"
    assert payload["plan"]["tasks"]
    assert payload["profile"]["methylation_matrix_tables"]


def test_web_metadata_commands_update_scan_and_plan(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    dataset = data_root / "GSE_METADATA"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    samples = [f"S{i:02d}" for i in range(20)]
    (suppl / "GSE_METADATA_cfDNA_signal_matrix.tsv").write_text(
        "\n".join(
            [
                "feature\t" + "\t".join(samples),
                "F1\t" + "\t".join("10" if index >= 10 else "2" for index in range(20)),
                "F2\t" + "\t".join("3" if index >= 10 else "8" for index in range(20)),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (suppl / "metadata.json").write_text(
        json.dumps(
            [{"sample_id": f"S{i:02d}", "condition": "control" if i < 10 else "case"} for i in range(20)]
        ),
        encoding="utf-8",
    )

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.patch(f"/api/session/{sid}", json={"llm_provider": "none", "llm_model": None}).status_code == 200
    assert client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)}).status_code == 200

    scan = client.post(f"/api/session/{sid}/scan")
    assert scan.status_code == 200
    payload = scan.json()
    assert payload["profile"]["metadata_profile"]["label_col"] == "condition"
    assert payload["profile"]["metadata_profile"]["supervision_mode"] == "supervised"
    task = next(item for item in payload["plan"]["tasks"] if item["key"] == "cfdna_analysis")
    assert task["parameters"]["supervised_modeling"] == "auto"

    ignored = client.post(f"/api/session/{sid}/message", json={"message": "/metadata ignore"})
    assert ignored.status_code == 200
    ignored_payload = ignored.json()
    assert ignored_payload["route"] == "metadata"
    assert ignored_payload["profile"]["metadata_profile"]["supervision_mode"] == "ignored"
    ignored_task = next(item for item in ignored_payload["plan"]["tasks"] if item["key"] == "cfdna_analysis")
    assert ignored_task["parameters"]["supervised_modeling"] == "off"

    restored = client.post(f"/api/session/{sid}/message", json={"message": "/metadata rescan"})
    assert restored.status_code == 200
    assert restored.json()["profile"]["metadata_profile"]["supervision_mode"] == "supervised"


def test_message_endpoint_prefers_dataset_context_for_learned_skill_question(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data_root = tmp_path / "liquid-agent-data"
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(data_root))
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))
    source_note = tmp_path / "skill_note.txt"
    source_note.write_text(
        "For cfDNA methylation matrix planning, promoter-level QC and metadata label confirmation must happen before heatmap interpretation.",
        encoding="utf-8",
    )
    dataset = data_root / "GSE_SKILL_PLAN"
    suppl = dataset / "suppl"
    suppl.mkdir(parents=True)
    (suppl / "methylation_matrix.tsv").write_text("gene\tcase_a\tcontrol_a\nA\t10\t2\nB\t9\t3\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    patched = client.patch(f"/api/session/{sid}", json={"llm_provider": "none", "llm_model": None})
    assert patched.status_code == 200
    learned = client.post(
        f"/api/session/{sid}/skills/ingest",
        json={"source": str(source_note), "title": "Methylation planning caution", "skill_id": "methylation-planning-caution"},
    )
    assert learned.status_code == 200
    added = client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)})
    assert added.status_code == 200

    r = client.post(
        f"/api/session/{sid}/message",
        json={"message": "What should we do with this methylation dataset? Use your learned skills."},
    )

    assert r.status_code == 200
    payload = r.json()
    reply = payload["reply"].lower()
    assert payload["route"] == "chat"
    assert "gse_skill_plan" in reply
    assert "planning cues" in reply
    assert "promoter-level qc" not in reply  # An ingested note is not permission to disclose it.
    assert "attach data" not in reply
    assert payload["plan"]["notes"]


def test_web_session_sources_can_be_managed(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    for name in ("cohort_a", "cohort_b"):
        dataset = data_root / name
        dataset.mkdir()
        (dataset / f"{name}.bed").write_text("chr1\t10\t80\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]

    selected = client.post(f"/api/session/{sid}/dataset", json={"path": str(data_root)})
    assert selected.status_code == 200
    assert len(selected.json()["data_sources"]) == 2

    listed = client.get(f"/api/session/{sid}/sources")
    assert listed.status_code == 200
    assert {source["name"] for source in listed.json()["sources"]} == {"cohort_a", "cohort_b"}

    removed = client.delete(f"/api/session/{sid}/sources/1")
    assert removed.status_code == 200
    assert len(removed.json()["sources"]) == 1


def test_web_source_can_be_absolute_path_outside_data_root(tmp_path: Path) -> None:
    data_root = tmp_path / "data_root"
    data_root.mkdir()
    outside = tmp_path / "user_selected_folder"
    outside.mkdir()
    (outside / "sample.bed").write_text("chr1\t10\t80\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]

    added = client.post(f"/api/session/{sid}/sources", json={"path": str(outside)})

    assert added.status_code == 200
    assert added.json()["sources"][0]["path"] == str(outside.resolve())


def test_web_source_reports_missing_path_clearly(tmp_path: Path) -> None:
    data_root = tmp_path / "data_root"
    data_root.mkdir()

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]

    added = client.post(f"/api/session/{sid}/sources", json={"path": "not_a_real_dataset"})

    assert added.status_code == 400
    assert "does not exist" in added.json()["detail"]


def test_web_autopilot_cancel_endpoint_stops_running_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIQUID_AGENT_CANCEL_ESCALATION_SECONDS", "0.5")
    data_root = tmp_path / "data"
    data_root.mkdir()
    dataset = data_root / "cohort"
    dataset.mkdir()
    (dataset / "sample.bed").write_text("chr1\t10\t80\n", encoding="utf-8")

    def fake_autopilot(_console: object, _state: object, **kwargs: object) -> dict[str, object]:
        cancel_event = kwargs["cancel_event"]
        event_callback = kwargs.get("event_callback")
        if callable(event_callback):
            event_callback({"kind": "phase", "message": "fake long run"})
        deadline = time.time() + 3
        while time.time() < deadline and not cancel_event.is_set():
            time.sleep(0.02)
        return {"completion_status": "cancelled" if cancel_event.is_set() else "completed"}

    monkeypatch.setattr("liquidbiopsy_agent.web.assistant_service._run_autopilot", fake_autopilot)

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)}).status_code == 200
    started = client.post(f"/api/session/{sid}/autopilot")
    assert started.status_code == 200
    job_id = started.json()["job_id"]

    cancelled = client.post(f"/api/jobs/{job_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelling"
    assert client.get(f"/api/jobs/{job_id}").json()["status"] in {"cancelling", "cancelled"}

    final = None
    for _ in range(80):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"completed", "failed", "cancelled"}:
            final = job
            break
        time.sleep(0.05)

    assert final is not None
    assert final["status"] == "cancelled"


def test_web_autopilot_force_cancel_cancels_run_without_backend_exit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    dataset = data_root / "cohort"
    dataset.mkdir()
    (dataset / "sample.bed").write_text("chr1\t10\t80\n", encoding="utf-8")

    def fake_autopilot(_console: object, _state: object, **kwargs: object) -> dict[str, object]:
        cancel_event = kwargs["cancel_event"]
        deadline = time.time() + 3
        while time.time() < deadline and not cancel_event.is_set():
            time.sleep(0.02)
        return {"completion_status": "cancelled" if cancel_event.is_set() else "completed"}

    monkeypatch.setattr("liquidbiopsy_agent.web.assistant_service._run_autopilot", fake_autopilot)

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)}).status_code == 200
    started = client.post(f"/api/session/{sid}/autopilot")
    assert started.status_code == 200
    job_id = started.json()["job_id"]

    cancelled = client.post(f"/api/jobs/{job_id}/cancel?force=1", json={"force": True})

    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "cancelled"
    assert client.get("/api/system/health").json()["status"] == "ok"


def test_web_autopilot_safe_cancel_escalates_when_worker_ignores_stop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LIQUID_AGENT_DISABLE_HARD_EXIT", "1")
    monkeypatch.setenv("LIQUID_AGENT_CANCEL_ESCALATION_SECONDS", "0.05")
    data_root = tmp_path / "data"
    data_root.mkdir()
    dataset = data_root / "cohort"
    dataset.mkdir()
    (dataset / "sample.bed").write_text("chr1\t10\t80\n", encoding="utf-8")

    def fake_autopilot(_console: object, _state: object, **_kwargs: object) -> dict[str, object]:
        time.sleep(2.0)
        return {"completion_status": "completed"}

    monkeypatch.setattr("liquidbiopsy_agent.web.assistant_service._run_autopilot", fake_autopilot)

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)}).status_code == 200
    started = client.post(f"/api/session/{sid}/autopilot")
    assert started.status_code == 200
    job_id = started.json()["job_id"]

    cancelled = client.post(f"/api/jobs/{job_id}/cancel")
    assert cancelled.status_code == 200

    escalated = None
    for _ in range(40):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] == "cancelled":
            escalated = job
            break
        time.sleep(0.025)

    assert escalated is not None


def test_web_scan_returns_joint_plan_for_multiple_sources(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    for name in ("cohort_a", "cohort_b"):
        dataset = data_root / name
        dataset.mkdir()
        (dataset / f"{name}.bed").write_text("chr1\t10\t80\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    client.post(f"/api/session/{sid}/dataset", json={"path": str(data_root)})

    scanned = client.post(f"/api/session/{sid}/scan")

    assert scanned.status_code == 200
    payload = scanned.json()
    assert payload["profile"]["joint"] is True
    assert payload["plan"]["joint"] is True
    assert payload["plan"]["source_count"] == 2
    assert any("cohort_a" in line for line in payload["plan_lines"])
    assert any("cohort_b" in line for line in payload["plan_lines"])
    assert payload["session"]["current_phase"] == "idle"


def test_web_plan_endpoint_returns_to_idle_after_sync_refresh(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "cohort"
    dataset.mkdir(parents=True)
    (dataset / "sample.bed").write_text("chr1\t10\t80\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    client.post(f"/api/session/{sid}/dataset", json={"path": str(dataset)})

    planned = client.post(f"/api/session/{sid}/plan", json={"goal": "make a first pass plan"})

    assert planned.status_code == 200
    payload = planned.json()
    assert payload["plan"] is not None
    assert payload["session"]["current_phase"] == "idle"


def test_web_scan_only_restores_same_conversations_ledger(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "cohort"
    dataset.mkdir(parents=True)
    (dataset / "sample.bed").write_text("chr1\t10\t80\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)}).status_code == 200

    first = client.post(f"/api/session/{sid}/scan")

    assert first.status_code == 200
    first_plan = first.json()["plan"]
    assert first_plan["plan_id"]

    restored_sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.post(f"/api/session/{restored_sid}/sources", json={"path": str(dataset)}).status_code == 200

    restored = client.post(f"/api/session/{restored_sid}/scan?include_plan=0")

    assert restored.status_code == 200
    payload = restored.json()
    assert payload["plan"] is None
    assert payload["plan_lines"] == []
    # Reconnecting the original conversation, unlike a new chat, restores it.
    restored_sid = client.post("/api/session", json={"data_root": str(data_root), "conversation_id": sid}).json()["session_id"]
    assert client.post(f"/api/session/{restored_sid}/sources", json={"path": str(dataset)}).status_code == 200
    payload = client.post(f"/api/session/{restored_sid}/scan?include_plan=0").json()
    assert payload["plan"]["plan_id"] == first_plan["plan_id"]
    assert payload["plan"]["restored_from_ledger"] is True
    assert payload["session"]["current_phase"] == "idle"

    session_snapshot = client.get(f"/api/session/{restored_sid}").json()
    assert session_snapshot["plan"]["plan_id"] == first_plan["plan_id"]


def test_web_scan_can_return_profile_without_generating_plan(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "cohort"
    dataset.mkdir(parents=True)
    (dataset / "sample.bed").write_text("chr1\t10\t80\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)})

    scanned = client.post(f"/api/session/{sid}/scan", params={"include_plan": "0"})

    assert scanned.status_code == 200
    payload = scanned.json()
    assert payload["profile"]["dataset_name"] == "cohort"
    assert payload["plan"] is None
    assert payload["plan_lines"] == []
    assert payload["session"]["current_phase"] == "idle"


def test_web_joint_autopilot_job_writes_joint_results_for_multiple_sources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LIQUID_AGENT_DISABLE_TOOL_ISOLATION", "1")
    data_root = tmp_path / "data"
    data_root.mkdir()
    for name in ("cohort_a", "cohort_b"):
        dataset = data_root / name
        dataset.mkdir()
        (dataset / f"{name}.bed").write_text("chr1\t10\t80\nchr1\t120\t180\n", encoding="utf-8")
        (dataset / "metadata.csv").write_text("sample_id,group\nsample_a,A\nsample_b,B\n", encoding="utf-8")

    def fake_task_executor(_task: object, *, profile: object, **_kwargs: object) -> SimpleNamespace:
        source_path = Path(str(getattr(profile, "input_path")))
        report_dir = Path(str(getattr(profile, "dataset_root"))) / "assistant" / "reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        report_path = report_dir / "autopilot_report_web_joint.md"
        report_path.write_text(f"# Source report for {source_path.name}\n", encoding="utf-8")
        return SimpleNamespace(
            success=True,
            summary={"report_path": str(report_path)},
            failure=None,
        )

    monkeypatch.setattr(assistant_service, "execute_assistant_task_with_recovery", fake_task_executor)

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.patch(f"/api/session/{sid}", json={"llm_provider": "none", "llm_model": None}).status_code == 200
    selected = client.post(f"/api/session/{sid}/dataset", json={"path": str(data_root)})
    assert selected.status_code == 200
    assert len(selected.json()["data_sources"]) == 2

    started = client.post(f"/api/session/{sid}/autopilot")
    assert started.status_code == 200
    job_id = started.json()["job_id"]

    job: dict[str, object] = {}
    for _ in range(240):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.1)

    assert job["status"] == "completed", job
    result = job["result"]
    assert isinstance(result, dict)
    assert result["completion_status"] == "completed_with_joint_report"
    assert result["source_count"] == 2
    assert result["executed_task_count"] >= 2
    assert result["failed_task_count"] == 0
    assert result["artifact_counts"]["reports"] >= 3
    assert len(result["source_summaries"]) == 2
    assert result["top_findings"]
    assert result["next_actions"]
    assert Path(str(result["report_path"])).is_file()
    assert Path(str(result["source_inventory_csv"])).is_file()

    session = client.get(f"/api/session/{sid}").json()
    assert session["active_path"] == str(data_root.resolve())
    assert session["last_result_excerpt"] and "joint_autopilot_report_" in session["last_result_excerpt"]

    results = client.get(f"/api/session/{sid}/results")
    assert results.status_code == 200
    artifact_paths = {item["path"] for item in results.json()["artifacts"]}
    assert any("assistant/joint_reports/joint_autopilot_report_" in path for path in artifact_paths)
    assert any("assistant/joint_reports/joint_source_inventory_" in path for path in artifact_paths)
    assert sum(path.endswith("autopilot_report_web_joint.md") for path in artifact_paths) == 2


def test_message_endpoint_formats_joint_source_chat_cleanly(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    data_root.mkdir()
    for name in ("cohort_a", "cohort_b"):
        dataset = data_root / name
        dataset.mkdir()
        (dataset / f"{name}.bed").write_text("chr1\t10\t80\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    assert client.patch(
        f"/api/session/{sid}",
        json={"llm_provider": "none", "llm_model": None},
    ).status_code == 200
    client.post(f"/api/session/{sid}/dataset", json={"path": str(data_root)})

    r = client.post(f"/api/session/{sid}/message", json={"message": "What can we do with these two sources together?"})

    assert r.status_code == 200
    payload = r.json()
    assert payload["route"] == "chat"
    assert "2 attached source" in payload["reply"]
    assert "source-level outputs" in payload["reply"]
    assert "- -" not in payload["reply"]
    assert payload["session"]["current_phase"] == "idle"


def test_skill_api_lists_and_ingests_user_skill(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "skills"))
    source = tmp_path / "methylation_note.txt"
    source.write_text("cfDNA methylation assays need assay-aware preprocessing and cautious cancer subtype interpretation.", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={}).json()["session_id"]

    listed = client.get("/api/skills")
    assert listed.status_code == 200
    assert listed.json()["default_count"] >= 4

    created = client.post(
        f"/api/session/{sid}/skills/ingest",
        json={"source": str(source), "title": "Methylation Practice", "skill_id": "methylation-practice"},
    )
    assert created.status_code == 200
    assert created.json()["skill"]["skill_id"] == "methylation-practice"

    fetched = client.get("/api/skills/methylation-practice")
    assert fetched.status_code == 200
    assert "methylation" in fetched.json()["body"].lower()

    remembered = client.post(
        f"/api/session/{sid}/skills/remember",
        json={
            "note": "Inspect fragment-size and methylation QC summaries before choosing an encoder.",
            "domains": ["fragmentomics", "methylation"],
        },
    )
    assert remembered.status_code == 200
    assert remembered.json()["skill"]["skill_id"] == "professional-practice-notes"

    memory = client.get("/api/skills/professional-practice-notes")
    assert memory.status_code == 200
    assert "fragment-size" in memory.json()["body"].lower()

    personal = client.post(
        f"/api/session/{sid}/skills/remember",
        json={
            "note": "My preference is to keep demo explanations concise and show result figures first.",
            "domains": ["personal preference", "demo"],
            "memory_type": "personal",
        },
    )
    assert personal.status_code == 200
    assert personal.json()["skill"]["skill_id"] == "user-workflow-preferences"

    preference = client.get("/api/skills/user-workflow-preferences")
    assert preference.status_code == 200
    assert "figures first" in preference.json()["body"].lower()


def test_method_api_returns_advice_and_writes_session_report(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "demo_dataset"
    dataset.mkdir(parents=True)
    (dataset / "fragments.bed").write_text("chr1\t10\t80\n", encoding="utf-8")

    client = TestClient(create_app())
    listed = client.get("/api/methods", params={"query": "fragmentomics CNV", "limit": 6})
    assert listed.status_code == 200
    assert listed.json()["methods"]

    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    client.post(f"/api/session/{sid}/dataset", json={"path": "demo_dataset"})
    advised = client.post(
        f"/api/session/{sid}/methods/advice",
        json={"query": "fragmentomics CNV tools", "write_report": True, "limit": 6},
    )
    assert advised.status_code == 200
    payload = advised.json()
    assert payload["advice"]["methods"]
    assert Path(payload["report"]["summary_json"]).is_file()


def test_web_external_tool_status_endpoint_is_read_only() -> None:
    client = TestClient(create_app())

    listed = client.get("/api/tools")
    one = client.get("/api/tools/copywriter")
    missing = client.get("/api/tools/not_a_real_tool")

    assert listed.status_code == 200
    assert any(tool["key"] == "copywriter" for tool in listed.json()["tools"])
    assert one.status_code == 200
    assert one.json()["tool"]["reimplementation_candidate"] is True
    assert missing.status_code == 404


def test_method_api_source_only_session_writes_under_owned_workspace(tmp_path: Path) -> None:
    data_root = tmp_path / "global_root"
    dataset = tmp_path / "external_source"
    dataset.mkdir(parents=True)
    (dataset / "fragments.bed").write_text("chr1\t10\t80\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    added = client.post(f"/api/session/{sid}/sources", json={"path": str(dataset)})
    assert added.status_code == 200

    advised = client.post(
        f"/api/session/{sid}/methods/advice",
        json={"query": "fragmentomics CNV tools", "write_report": True, "limit": 6},
    )
    assert advised.status_code == 200
    report = Path(advised.json()["report"]["summary_json"])
    assert report.is_file()
    assert report.is_relative_to(ConversationStore().source_workspace(sid, dataset) / "analysis")
    assert not (dataset / "analysis").exists()

    results = client.get(f"/api/session/{sid}/results")
    assert results.status_code == 200
    artifacts = results.json()["artifacts"]
    artifact_names = {item["name"] for item in artifacts}
    assert "liquid_biopsy_method_advice.json" in artifact_names
    assert "liquid_biopsy_method_advice.md" in artifact_names
    report_artifact = next(item for item in artifacts if item["name"] == "liquid_biopsy_method_advice.md")
    fetched = client.get(f"/api/session/{sid}/artifact", params={"path": report_artifact["path"]})
    assert fetched.status_code == 200
    assert "Liquid-Biopsy Method Advice" in fetched.text


def test_web_autopilot_job_runs_to_report_from_bed_dataset(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    dataset = data_root / "web_autopilot_demo"
    dataset.mkdir(parents=True)
    (dataset / "sample_a.bed").write_text("chr1\t10\t80\nchr1\t120\t180\n", encoding="utf-8")
    (dataset / "sample_b.bed").write_text("chr1\t20\t90\nchr1\t140\t220\n", encoding="utf-8")
    (dataset / "metadata.csv").write_text("sample_id,group\nsample_a,A\nsample_b,B\n", encoding="utf-8")

    client = TestClient(create_app())
    sid = client.post("/api/session", json={"data_root": str(data_root)}).json()["session_id"]
    patched = client.patch(f"/api/session/{sid}", json={"llm_provider": "none", "llm_model": None})
    assert patched.status_code == 200
    selected = client.post(f"/api/session/{sid}/dataset", json={"path": "web_autopilot_demo"})
    assert selected.status_code == 200
    scanned = client.post(f"/api/session/{sid}/scan")
    assert scanned.status_code == 200
    scan_payload = scanned.json()
    assert scan_payload["profile"]["dataset_name"] == "web_autopilot_demo"
    blood_encoding_task = next(task for task in scan_payload["plan"]["tasks"] if task["key"] == "blood_encoding")
    assert blood_encoding_task["ready"] is False
    assert "local foundation encoder model" in " ".join(blood_encoding_task["missing_inputs"])

    def run_autopilot_once() -> dict:
        started = client.post(f"/api/session/{sid}/autopilot?max_steps=6")
        assert started.status_code == 200
        job_id = started.json()["job_id"]

        job = {}
        for _ in range(240):
            job = client.get(f"/api/jobs/{job_id}").json()
            if job["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.25)
        return job

    job = run_autopilot_once()
    assert job["status"] == "completed", job
    result = job["result"]
    assert result is not None
    assert {"cfdna_analysis", "cfdna_raw_signal_analysis", "cohort_pipeline"}.intersection(
        result["executed_task_keys"]
    )
    assert "blood_encoding" not in result["failed_task_keys"]
    assert result["failed_task_count"] == 0
    assert not any("Run blood-signal encoding first" in str(action) for action in result["next_actions"])
    assert Path(result["report_path"]).is_file()

    rerun_job = run_autopilot_once()
    assert rerun_job["status"] == "completed", rerun_job
    rerun_result = rerun_job["result"]
    assert rerun_result is not None
    assert "blood_preprocessing" not in rerun_result["failed_task_keys"]
    assert rerun_result["failed_task_count"] == 0

    results = client.get(f"/api/session/{sid}/results")
    assert results.status_code == 200
    artifacts = results.json()["artifacts"]
    assert any(item["name"].startswith("autopilot_report_") for item in artifacts)

import importlib

from fastapi.testclient import TestClient

from liquidbiopsy_agent.web.job_manager import JobManager
from liquidbiopsy_agent.web.session_service import SessionService


def test_activity_tracks_task_owners_sources_and_terminal_states(monkeypatch):
    module = importlib.import_module("liquidbiopsy_agent.web.app")
    jobs, sessions = JobManager(), SessionService()
    monkeypatch.setattr(module, "JobManager", lambda: jobs)
    monkeypatch.setattr(module, "SessionService", lambda: sessions)
    client = TestClient(module.create_app())
    one = sessions.create(data_root=None, conversation_id="first")
    two = sessions.create(data_root=None, conversation_id="second")
    one.data_sources = [{"path": "/data/A"}, {"path": "/data/B"}, {"path": "/data/A"}]
    one.llm_api_key = "must-not-leak"
    one.chat_history = [{"content": "private conversation"}]
    two.active_path = "/data/C"
    first = jobs.create_job(session_id=one.session_id, kind="agent_turn")
    second = jobs.create_job(session_id=two.session_id, kind="task_run")
    assert client.get("/api/activity").json()["tasks"] == [
        {"conversation_id": "first", "job_id": first.job_id, "status": "queued", "source_paths": ["/data/A", "/data/B"]},
        {"conversation_id": "second", "job_id": second.job_id, "status": "queued", "source_paths": ["/data/C"]},
    ]
    for status in ("running", "cancelling", "force_stopping"):
        first.status = status
        assert client.get("/api/activity").json()["tasks"][0]["status"] == status
    for status in ("completed", "failed", "cancelled", "blocked", "completed_with_skips"):
        first.status = status
        payload = client.get("/api/activity").json()
        assert [item["conversation_id"] for item in payload["tasks"]] == ["second"]
    sessions.forget_conversation("second")
    assert client.get("/api/activity").json() == {"tasks": [], "completed": []}


def test_activity_completion_exposes_only_notification_metadata(monkeypatch):
    module = importlib.import_module("liquidbiopsy_agent.web.app")
    jobs, sessions = JobManager(), SessionService()
    monkeypatch.setattr(module, "JobManager", lambda: jobs)
    monkeypatch.setattr(module, "SessionService", lambda: sessions)
    client = TestClient(module.create_app())
    session = sessions.create(data_root=None, conversation_id="finished-task")
    job = jobs.create_job(session_id=session.session_id, kind="agent_turn")
    job.status = "completed"
    job.finished_at = "2026-09-14T12:00:00+00:00"
    job.result = {"private": "must not be included"}
    assert client.get("/api/activity").json() == {"tasks": [], "completed": [{
        "conversation_id": "finished-task", "job_id": job.job_id,
        "status": "completed", "finished_at": job.finished_at,
    }]}

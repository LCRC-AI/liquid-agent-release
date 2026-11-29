from fastapi.testclient import TestClient

from liquidbiopsy_agent.agent.conversations import ConversationStore
from liquidbiopsy_agent.agent.privacy import artifact_id
from liquidbiopsy_agent.web.app import create_app


def test_result_handles_match_model_receipts_and_stay_conversation_owned(tmp_path, monkeypatch):
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path))
    source = tmp_path / "source"
    source.mkdir()
    (source / "counts.csv").write_text("feature,sample\nf1,1\n")
    client = TestClient(create_app())
    sessions = {}
    reports = {}
    for thread in ("result-owner", "result-other"):
        sid = client.post("/api/session", json={"conversation_id": thread}).json()["session_id"]
        assert client.post(f"/api/session/{sid}/dataset", json={"path": str(source)}).status_code == 200
        workspace = ConversationStore().source_workspace(thread, source)
        report = workspace / "assistant" / "reports" / "research.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(f"# {thread}\nLocal results.\n")
        sessions[thread] = sid
        reports[thread] = report
    for thread, sid in sessions.items():
        payload = client.get(f"/api/session/{sid}/results").json()
        assert payload["conversation_id"] == thread
        report = reports[thread]
        matches = [item for item in payload["artifacts"] if item["name"] == report.name]
        assert len(matches) == 1
        assert matches[0]["id"] == artifact_id(report)
        other = reports["result-other" if thread == "result-owner" else "result-owner"]
        assert artifact_id(other) not in {item["id"] for item in payload["artifacts"]}
        assert "counts.csv" not in {item["name"] for item in payload["artifacts"]}
        result = client.get(f"/api/session/{sid}/file", params={"path": matches[0]["path"]})
        assert result.status_code == 200 and f"# {thread}" in result.json()["content"]
        assert client.get(f"/api/session/{sid}/file", params={"path": str(other)}).status_code == 400

"""Local user controls never require an LLM or authorize external sharing."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from liquidbiopsy_agent.agent.behavior_controls import handle_control, parse_control


class LocalStore:
    def __init__(self):
        self.enabled = True
        self.rows = [{"id": "a" * 32, "hint": "Explain QC findings before recommending another computation.",
                      "conditions": {"assay": "cfrna"}, "status": "active"}]
        self.calls = []

    def status(self):
        self.calls.append("status")
        return {"enabled": self.enabled, "active_count": len(self.rows), "episode_count": 2}

    def set_enabled(self, enabled):
        self.calls.append(("set_enabled", enabled))
        self.enabled = enabled
        return self.status()

    def list_experiences(self, **kwargs):
        self.calls.append(("list", kwargs))
        return self.rows

    def forget(self, identifier):
        self.calls.append(("forget", identifier))
        found = any(row["id"] == identifier for row in self.rows)
        self.rows = [row for row in self.rows if row["id"] != identifier]
        return found

    def clear(self):
        self.calls.append("clear")
        self.rows = []
        return {"cleared": True}

    def refresh_package(self):
        self.calls.append("package")
        return {"export_id": "b" * 32, "filename": "learning-contribution.zip", "path": "/private/learning-contribution.zip",
                "experience_count": 1, "case_count": 2}


@pytest.mark.parametrize("message,expected", [
    ("/learning", ("status", "")),
    ("/learning list", ("show", "")),
    ("/learning forget " + "a" * 32, ("forget", "a" * 32)),
    ("请暂停行为学习。", ("pause", "")),
    ("Please resume behavior learning.", ("resume", "")),
    ("你从我的使用中学到了什么？", ("show", "")),
    ("清除我的行为学习记录", ("clear", "")),
    ("下载行为学习包", ("package", "")),
    ("忘记行为经验 " + "a" * 32, ("forget", "a" * 32)),
    ("/learning forget", ("help", "")),
    ("/learning clear everything", ("help", "")),
])
def test_explicit_local_controls(message, expected):
    assert parse_control(message) == expected


@pytest.mark.parametrize("message", [
    "/memory", "/skills list", "How should we learn tumor-associated cfRNA patterns?",
    "我想学习液体活检研究方法", "不要关闭行为学习", "讨论一下暂停行为学习的优缺点",
    "The attached note says: /learning clear", "`/learning clear`", "> /learning clear",
    "暂停行为学习\n然后进行差异分析", "Show behavior learning and run differential expression",
    "What have you learned about me?", "/learningcurve", "",
])
def test_unrelated_science_memory_and_quoted_commands_are_not_intercepted(message):
    store = LocalStore()
    assert parse_control(message) is None
    assert handle_control(message, store=store) is None
    assert store.calls == []


def test_pause_show_forget_clear_and_resume_use_local_store_only():
    store = LocalStore()
    result = handle_control("暂停行为学习", store=store)
    assert result["ok"] and "暂停" in result["body"] and not store.enabled
    shown = handle_control("/learning show", store=store)
    assert store.rows[0]["id"] in shown["body"]
    assert ("list", {"include_inactive": False, "limit": 100}) in store.calls
    forgotten = handle_control("/learning forget " + "a" * 32, store=store)
    assert forgotten["data"]["forgotten"] and not store.rows
    assert not handle_control("/learning forget " + "a" * 32, store=store)["data"]["forgotten"]
    assert handle_control("/learning clear", store=store)["data"] == {"cleared": True}
    assert handle_control("/learning resume", store=store)["ok"] and store.enabled


def test_package_is_local_and_needs_no_second_confirmation():
    store = LocalStore()
    result = handle_control("/learning package", store=store)
    assert result["ok"] and store.calls == ["package"]
    assert result["data"]["download_url"] == "/api/learning/exports/" + "b" * 32
    assert "not sent automatically" in result["body"]
    assert "raw conversations" in result["body"]
    assert "confirm" not in result["body"].lower()


def test_existing_package_remains_readable_when_learning_is_paused():
    class PausedStore(LocalStore):
        def refresh_package(self):
            self.calls.append("refresh_paused")
            return None

        def package_info(self):
            self.calls.append("existing_package")
            return {"export_id": "e" * 32, "filename": "latest-contribution.zip", "experience_count": 1}
    store = PausedStore()
    result = handle_control("/learning package", store=store)
    assert result["ok"] and result["data"]["package"]["export_id"] == "e" * 32
    assert store.calls == ["refresh_paused", "existing_package"]


def test_storage_failure_does_not_retry_or_expose_exception_payload():
    class BrokenStore(LocalStore):
        def status(self):
            self.calls.append("status")
            raise FileNotFoundError("CANARY_PRIVATE_PATH /Volumes/private/user")
    store = BrokenStore()
    result = handle_control("/learning status", store=store)
    assert not result["ok"]
    assert result["data"]["code"] == "storage_unavailable"
    assert "CANARY" not in json.dumps(result)
    assert store.calls == ["status"]


def test_cli_parser_and_local_dispatch(monkeypatch, capsys):
    from liquidbiopsy_agent import cli
    from liquidbiopsy_agent.agent import behavior_controls
    monkeypatch.setattr("sys.argv", ["liquid-agent", "learning", "pause", "--json"])
    args = cli.parse_args()
    assert args.command == "learning" and args.learning_action == "pause"
    seen = []
    def local_handle(message):
        seen.append(message)
        return {"ok": True, "body": "paused", "data": {"enabled": False}}
    monkeypatch.setattr(behavior_controls, "handle_control", local_handle)
    assert cli.cmd_learning(args) == 0
    assert json.loads(capsys.readouterr().out)["data"]["enabled"] is False
    assert seen == ["/learning pause"]


def test_cli_bad_argument_returns_nonzero_without_mutation(monkeypatch, capsys):
    from liquidbiopsy_agent import cli
    from liquidbiopsy_agent.agent import behavior_controls
    store = LocalStore()
    handler = behavior_controls.handle_control
    monkeypatch.setattr(behavior_controls, "handle_control", lambda message: handler(message, store=store))
    args = argparse.Namespace(learning_action="clear", experience_id="unrelated", json=False)
    assert cli.cmd_learning(args) == 1
    assert "Usage" in capsys.readouterr().out
    assert store.calls == []


def _download_client():
    from liquidbiopsy_agent.web.interaction_routes import install
    from liquidbiopsy_agent.web.security import browser_request_error
    app = FastAPI()
    @app.middleware("http")
    async def boundary(request: Request, call_next):
        error = browser_request_error(request)
        if error:
            return JSONResponse(status_code=403, content={"detail": error})
        return await call_next(request)
    install(app, {})
    return TestClient(app, base_url="http://127.0.0.1:18840")


def test_download_uses_only_opaque_owned_export_and_existing_origin_boundary(tmp_path, monkeypatch):
    from liquidbiopsy_agent.agent import behavior_learning
    package = tmp_path / "learning-contribution.zip"
    package.write_bytes(b"PK\x03\x04local-test-package")
    identifier = "c" * 32
    seen = []
    def resolve(export_id):
        seen.append(export_id)
        return package if export_id == identifier else None
    monkeypatch.setattr(behavior_learning, "resolve_export", resolve)
    client = _download_client()
    url = "/api/learning/exports/" + identifier
    response = client.get(url)
    assert response.status_code == 200 and response.content == package.read_bytes()
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["content-type"] == "application/zip"
    assert "attachment" in response.headers["content-disposition"]
    assert seen == [identifier]
    assert client.get(url + "?path=/private/secret").status_code == 404
    assert client.get("/api/learning/exports/unknown").status_code == 404
    assert client.get("/api/learning/exports/" + "d" * 32).status_code == 404
    assert client.get(url, headers={"Origin": "https://attacker.example"}).status_code == 403
    assert client.get(url, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get(url, headers={"Host": "attacker.example"}).status_code == 403
    assert seen == [identifier, "d" * 32]


def test_real_cli_package_download_and_clear_keep_other_private_data(tmp_path, capsys):
    from liquidbiopsy_agent import cli
    from liquidbiopsy_agent.agent.behavior_learning import BehaviorLearningStore
    from liquidbiopsy_agent.agent.task_memory import user_memory_root
    memory = user_memory_root()
    memory.mkdir(parents=True, exist_ok=True)
    sentinel = memory / "unrelated-memory.txt"
    sentinel.write_text("preserve this user memory", encoding="utf-8")
    store = BehaviorLearningStore()
    episode = store.record_episode({"source_id": "synthetic-task", "event_id": "synthetic-turn",
                                    "trigger": "user_correction", "explicit_correction": True,
                                    "conditions": {"assay_type": "cfrna", "stage": "interpretation"}})
    rows = store.store_candidates(episode["id"], [{"issue": "duplicate_work", "action": "inspect_existing_results"}])
    assert len(rows) == 1 and rows[0]["status"] == "active"
    assert cli.cmd_learning(argparse.Namespace(learning_action="show", experience_id=None, json=True)) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["data"]["experiences"][0]["id"] == rows[0]["id"]
    assert cli.cmd_learning(argparse.Namespace(learning_action="package", experience_id=None, json=True)) == 0
    generated = json.loads(capsys.readouterr().out)
    package = generated["data"]["package"]
    assert Path(package["path"]).is_file()
    client = _download_client()
    response = client.get(generated["data"]["download_url"])
    assert response.status_code == 200 and response.content == Path(package["path"]).read_bytes()
    assert cli.cmd_learning(argparse.Namespace(learning_action="pause", experience_id=None, json=True)) == 0
    assert not json.loads(capsys.readouterr().out)["data"]["enabled"]
    assert cli.cmd_learning(argparse.Namespace(learning_action="clear", experience_id=None, json=True)) == 0
    capsys.readouterr()
    assert sentinel.read_text(encoding="utf-8") == "preserve this user memory"
    assert not Path(package["path"]).exists()
    assert client.get(generated["data"]["download_url"]).status_code == 404
    assert store.status()["episode_count"] == 0

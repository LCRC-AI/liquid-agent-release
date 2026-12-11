from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from liquidbiopsy_agent.agent import codex_runtime as cr
from liquidbiopsy_agent.agent import credential_vault
from liquidbiopsy_agent.agent import gemini_transport as gt
from liquidbiopsy_agent.agent import llm
from liquidbiopsy_agent.agent.privacy import summary_prompt
from liquidbiopsy_agent.shell import ShellState


@pytest.fixture(autouse=True)
def active_provider(monkeypatch):
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_PROVIDER")
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_MODEL", raising=False)
    llm._REMOTE_FAILURE_COOLDOWN_UNTIL.clear()
    llm._REMOTE_FAILURE_LAST_ERROR.clear()
    llm._REMOTE_FAILURE_LAST_KIND.clear()


@pytest.fixture
def web_client():
    from liquidbiopsy_agent.web.app import create_app
    with TestClient(create_app()) as client:
        yield client


def metadata(provider):
    return llm.provider_api_key_metadata(llm.get_saved_provider_settings(provider))


def add(provider, name, secret):
    llm.add_saved_api_key(provider, name, secret)
    return next(row["id"] for row in metadata(provider) if row["name"] == name.strip())


@pytest.mark.parametrize("provider,model", [("openai", "gpt-6.1-sol"), ("gemini", "gemini-3.6-flash")])
def test_single_saved_key_migrates_encrypted_and_stable(provider, model):
    path = llm.get_saved_llm_config_path()
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"schema_version": 3, "active_provider": provider,
        "providers": {provider: {"provider": provider, "model": model, "api_key": "legacy-fixture-secret"}}}))
    saved = llm.load_saved_llm_settings()
    assert saved["active_provider"] == provider
    assert saved["providers"][provider]["model"] == model
    assert saved["providers"][provider]["api_key"] == "legacy-fixture-secret"
    row = metadata(provider)[0]
    assert row == {"id": saved["providers"][provider]["default_api_key_id"], "name": "Saved key", "is_default": True}
    durable = path.read_bytes()
    assert b"legacy-fixture-secret" not in durable
    assert durable.count(b"api_key_encrypted") == 1
    assert llm.load_saved_llm_settings() == saved
    assert path.read_bytes() == durable
    assert path.stat().st_mode & 0o077 == 0


def test_multi_key_vault_initializes_once_per_operation_and_never_caches_globally(monkeypatch):
    calls = []
    original = credential_vault._fernet
    def tracked(*, create):
        calls.append(create)
        return original(create=create)
    monkeypatch.setattr(credential_vault, "_fernet", tracked)
    data = {"providers": {"gemini": {"api_keys": [
        {"id": "one", "name": "Primary", "api_key": "fixture-vault-one"},
        {"id": "two", "name": "Spare", "api_key": "fixture-vault-two"}]},
        "openai": {"api_keys": [{"id": "three", "name": "Primary", "api_key": "fixture-vault-three"}]}}}
    encrypted = credential_vault.seal(data)
    assert calls == [True]
    assert "fixture-vault" not in json.dumps(encrypted)
    assert "api_key_encrypted" not in json.dumps(data)
    assert credential_vault.unseal(encrypted) == data
    assert calls == [True, False]
    # A second call independently resolves the vault again, even in one process.
    credential_vault.seal(data)
    assert calls == [True, False, True]
    calls.clear()
    assert credential_vault.seal({"metadata": "no keys"}) == {"metadata": "no keys"}
    assert credential_vault.unseal({"metadata": "no keys"}) == {"metadata": "no keys"}
    assert calls == []


def test_multi_key_vault_failure_preserves_complete_ciphertext(monkeypatch):
    from cryptography.fernet import Fernet
    add("gemini", "Primary", "first-vault-secret")
    add("gemini", "Spare", "second-vault-secret")
    path = llm.get_saved_llm_config_path()
    ciphertext = path.read_bytes()
    monkeypatch.setenv("LIQUID_AGENT_VAULT_KEY", Fernet.generate_key().decode())
    with pytest.raises(ValueError, match="cannot be decrypted"):
        llm.load_saved_llm_settings()
    assert path.read_bytes() == ciphertext
    assert path.stat().st_mode & 0o077 == 0


def test_add_default_and_rename_are_provider_neutral_and_isolated():
    llm.save_llm_settings({"provider": "openai", "model": "gpt-6-sol"})
    first = add("gemini", "Lab account", "gemini-first")
    second = add("gemini", "Personal account", "gemini-second")
    other = add("openai", "Lab account", "openai-first")
    assert llm.load_saved_llm_settings()["active_provider"] == "openai"
    assert llm.LLMClient(provider="openai").model == "gpt-6-sol"
    assert llm.LLMClient(provider="gemini").api_key == "gemini-first"
    assert sum(row["is_default"] for row in metadata("gemini")) == 1
    llm.update_saved_api_key("gemini", second, {"name": "Research account", "is_default": True})
    assert llm.LLMClient(provider="gemini").api_key == "gemini-second"
    assert metadata("gemini") == [
        {"id": first, "name": "Lab account", "is_default": False},
        {"id": second, "name": "Research account", "is_default": True}]
    assert metadata("openai") == [{"id": other, "name": "Lab account", "is_default": True}]
    assert llm.LLMClient(provider="openai").api_key == "openai-first"


def test_delete_default_clears_selection_without_account_or_environment_fallback(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "environment-account")
    first = add("gemini", "Primary", "primary-account")
    second = add("gemini", "Spare", "spare-account")
    client = llm.LLMClient(provider="gemini")
    llm.delete_saved_api_key("gemini", first)
    saved = llm.get_saved_provider_settings("gemini")
    assert saved["default_api_key_id"] is None
    assert metadata("gemini") == [{"id": second, "name": "Spare", "is_default": False}]
    assert not llm.LLMClient(provider="gemini", api_key="stale-session-key").enabled
    assert client.complete(summary_prompt("Do not transmit using an undeclared account.")) is None
    assert not client.api_key
    third = add("gemini", "Third", "third-account")
    assert not llm.LLMClient(provider="gemini").enabled
    assert not any(row["is_default"] for row in metadata("gemini"))
    llm.update_saved_api_key("gemini", second, {"is_default": True})
    assert llm.LLMClient(provider="gemini").api_key == "spare-account"
    llm.delete_saved_api_key("gemini", third)
    assert llm.LLMClient(provider="gemini").api_key == "spare-account"
    llm.delete_saved_api_key("gemini", second)
    assert not llm.LLMClient(provider="gemini").api_key
    add("gemini", "Replacement", "new-explicit-account")
    assert llm.LLMClient(provider="gemini").api_key == "new-explicit-account"


def test_legacy_save_rotates_only_default_and_model_changes_keep_library():
    first = add("gemini", "Primary", "gemini-primary")
    second = add("gemini", "Spare", "gemini-spare")
    llm.update_saved_api_key("gemini", second, {"is_default": True})
    before = metadata("gemini")
    llm.save_llm_settings({"provider": "gemini", "api_key": "gemini-rotated"})
    assert metadata("gemini") == before
    saved = llm.get_saved_provider_settings("gemini")
    assert next(key["api_key"] for key in saved["api_keys"] if key["id"] == first) == "gemini-primary"
    for model in ("gemini-3.1-pro-preview", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"):
        llm.save_llm_settings({"provider": "gemini", "model": model, "api_key": ""})
        assert metadata("gemini") == before
        assert llm.LLMClient().api_key == "gemini-rotated"
        assert llm.LLMClient().model == model


def test_existing_summary_clients_use_new_default_and_rotated_secret(monkeypatch):
    captured = []
    class SDK:
        def __init__(self, **kwargs):
            captured.append(kwargs["api_key"])
            self.responses = self
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def create(self, **kwargs):
            return SimpleNamespace(output_text="fixture answer", model=kwargs["model"])
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=SDK))
    first = add("openai", "Primary", "first-secret")
    second = add("openai", "Spare", "second-secret")
    client = llm.LLMClient(provider="openai")
    llm.update_saved_api_key("openai", second, {"is_default": True})
    assert client.complete(summary_prompt("A synthetic question")) == "fixture answer"
    llm.update_saved_api_key("openai", second, {"api_key": "rotated-secret"})
    assert client.complete(summary_prompt("A second synthetic question")) == "fixture answer"
    llm.delete_saved_api_key("openai", first)
    assert client.complete(summary_prompt("A third synthetic question")) == "fixture answer"
    assert captured == ["second-secret", "rotated-secret", "rotated-secret"]


@pytest.mark.parametrize("name", ["", "   ", "a" * 65, "bad\nname", "bad\tname", "bad\x7fname", "\nLab", "bad\x85name", None, 3])
def test_invalid_names_rejected_without_writing(name):
    with pytest.raises(ValueError):
        llm.add_saved_api_key("gemini", name, "fixture-secret")
    assert not llm.get_saved_llm_config_path().exists()


def test_unicode_names_trim_and_duplicates_rejected_case_insensitively():
    first = add("gemini", "  研究账号  ", "fixture-secret")
    second = add("gemini", "Lab Account", "second-secret")
    durable = llm.get_saved_llm_config_path().read_bytes()
    with pytest.raises(ValueError, match="already exists"):
        add("gemini", "lab account", "duplicate-secret")
    with pytest.raises(ValueError, match="already exists"):
        llm.update_saved_api_key("gemini", first, {"name": "LAB ACCOUNT"})
    assert llm.get_saved_llm_config_path().read_bytes() == durable
    llm.update_saved_api_key("gemini", second, {"name": " lab account "})
    assert metadata("gemini")[1]["name"] == "lab account"


def test_web_crud_metadata_no_secrets_default_selection_and_env_status(web_client, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "environment-fixture-secret")
    initial = web_client.get("/api/llm/config").json()
    assert initial["providers"]["gemini"]["environment_key_configured"]
    assert initial["providers"]["gemini"]["api_keys"] == []
    response = web_client.post("/api/llm/keys", json={"provider": "gemini", "name": "Lab", "api_key": "lab-fixture-secret"})
    assert response.status_code == 200
    config = response.json()
    assert config["active_provider"] == "openai"
    first = config["providers"]["gemini"]["default_api_key_id"]
    assert config["providers"]["gemini"]["api_keys"] == [{"id": first, "name": "Lab", "is_default": True}]
    assert not config["providers"]["gemini"]["environment_key_configured"]
    response = web_client.post("/api/llm/keys", json={"provider": "gemini", "name": "Spare", "api_key": "spare-fixture-secret"})
    second = response.json()["providers"]["gemini"]["api_keys"][1]["id"]
    response = web_client.patch(f"/api/llm/keys/gemini/{second}", json={"name": "Personal", "is_default": True})
    assert response.status_code == 200
    assert response.json()["providers"]["gemini"]["default_api_key_id"] == second
    response = web_client.patch(f"/api/llm/keys/gemini/{second}", json={"api_key": "rotated-fixture-secret"})
    assert response.status_code == 200
    response = web_client.delete(f"/api/llm/keys/gemini/{second}")
    config = response.json()
    assert response.status_code == 200
    assert config["providers"]["gemini"]["default_api_key_id"] is None
    assert not config["providers"]["gemini"]["api_key_configured"]
    assert not config["providers"]["gemini"]["environment_key_configured"]
    serialized = json.dumps(config)
    assert "fixture-secret" not in serialized
    assert "api_key_encrypted" not in serialized
    assert '"api_key":' not in serialized
    assert web_client.delete(f"/api/llm/keys/gemini/{second}").status_code == 404
    assert web_client.patch(f"/api/llm/keys/openai/{first}", json={"is_default": True}).status_code == 404


@pytest.mark.parametrize("method,path,body", [
    ("post", "/api/llm/keys", {"provider": "local", "name": "Invalid", "api_key": "secret"}),
    ("post", "/api/llm/keys", {"provider": "gemini", "name": "", "api_key": "secret"}),
    ("post", "/api/llm/keys", {"provider": "gemini", "name": "Lab", "api_key": ""}),
    ("post", "/api/llm/keys", {"provider": "gemini", "name": "Lab", "api_key": 5}),
    ("post", "/api/llm/keys", {"provider": "gemini", "name": "Lab", "api_key": "x", "is_default": True}),
    ("patch", "/api/llm/keys/gemini/unknown", {"is_default": False}),
    ("patch", "/api/llm/keys/gemini/unknown", {"is_default": 1}),
    ("patch", "/api/llm/keys/gemini/unknown", {"model": "gemini-3.8-flash"}),
    ("patch", "/api/llm/keys/gemini/unknown", {}),
])
def test_web_rejects_invalid_key_operations(web_client, method, path, body):
    assert getattr(web_client, method)(path, json=body).status_code == 400


def test_web_model_selection_and_new_sessions_share_provider_default(web_client):
    first = web_client.post("/api/llm/keys", json={"provider": "gemini", "name": "Lab", "api_key": "lab-secret"}).json()["providers"]["gemini"]["default_api_key_id"]
    second = web_client.post("/api/llm/keys", json={"provider": "gemini", "name": "Spare", "api_key": "spare-secret"}).json()["providers"]["gemini"]["api_keys"][1]["id"]
    web_client.patch(f"/api/llm/keys/gemini/{second}", json={"is_default": True})
    for model in ("gemini-3.1-pro-preview", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"):
        response = web_client.post("/api/llm/config", json={"provider": "gemini", "model": model, "api_key": ""})
        assert response.status_code == 200
        assert response.json()["providers"]["gemini"]["default_api_key_id"] == second
        assert {row["id"] for row in response.json()["providers"]["gemini"]["api_keys"]} == {first, second}
        session = web_client.post("/api/session", json={}).json()
        assert session["llm_provider"] == "gemini" and session["llm_model"] == model
        assert llm.LLMClient().api_key == "spare-secret"


def test_shared_controller_default_rotation_preserves_history(tmp_path, monkeypatch):
    requests = []
    async def handler(request):
        data = json.loads(request.content)
        requests.append((request.headers.get("x-goog-api-key"), data))
        return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {
            "role": "model", "parts": [{"text": "Synthetic answer"}]}}]})
    transport = gt.GeminiTransport
    monkeypatch.setattr(gt, "GeminiTransport", lambda **kwargs: transport(**kwargs, http_transport=httpx.MockTransport(handler)))
    first = add("gemini", "Primary", "first-controller-key")
    second = add("gemini", "Spare", "second-controller-key")
    runtime = cr.CodexConversationRuntime(tmp_path / "controller")
    state = ShellState(llm_provider="gemini", llm_model="gemini-3.8-flash")
    runtime.invoke(graph=SimpleNamespace(), thread_id="named-key-continuity", shell_state=state,
                   message="Remember the synthetic label KEY-CONTEXT-42.")
    llm.update_saved_api_key("gemini", second, {"is_default": True})
    state.llm_model = "gemini-3.6-flash"
    runtime.invoke(graph=SimpleNamespace(), thread_id="named-key-continuity", shell_state=state,
                   message="What label did I ask you to remember?")
    assert [row[0] for row in requests] == ["first-controller-key", "second-controller-key"]
    assert "KEY-CONTEXT-42" in json.dumps(requests[-1][1])
    llm.update_saved_api_key("gemini", second, {"api_key": "rotated-controller-key"})
    llm.delete_saved_api_key("gemini", first)
    runtime.invoke(graph=SimpleNamespace(), thread_id="named-key-continuity", shell_state=state,
                   message="Continue using the existing label.")
    assert requests[-1][0] == "rotated-controller-key"
    assert "KEY-CONTEXT-42" in json.dumps(requests[-1][1])
    llm.delete_saved_api_key("gemini", second)
    with pytest.raises(cr.CodexError, match="missing api key"):
        runtime.invoke(graph=SimpleNamespace(), thread_id="named-key-continuity", shell_state=state,
                       message="This must not transmit.")
    assert len(requests) == 3

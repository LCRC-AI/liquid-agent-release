from __future__ import annotations
from liquidbiopsy_agent.agent.privacy import summary_prompt

import json
import sys
from types import SimpleNamespace

import pytest

from liquidbiopsy_agent.agent import llm
from liquidbiopsy_agent.agent.openai_models import DEFAULT_GPT_MODEL, OPENAI_BASE_URL


ORDERED_GPT_CHOICES = (
    ("auto", "GPT-6.1 Terra"),
    ("gpt-6.2-astra", "GPT-6.2 Astra"),
    ("gpt-6.2-sol", "GPT-6.2 Sol"),
    ("gpt-6-luna", "GPT-6 Luna"),
    ("gpt-6.2-astra-healthcare", "GPT-6.2 Astra Healthcare"),
    ("gpt-6.2-sol-healthcare", "GPT-6.2 Sol Healthcare"),
    ("gpt-6-astra-healthcare", "GPT-6 Astra Healthcare"),
    ("gpt-6.1-sol-healthcare", "GPT-6.1 Sol Healthcare"),
)
HISTORICAL_GPT_PINS = ("gpt-6.1-sol", "gpt-6-astra", "gpt-6-sol")
GPT_SELECTIONS = tuple(model for model, _ in ORDERED_GPT_CHOICES)
EXPLICIT_GPT_PINS = (*GPT_SELECTIONS[1:], DEFAULT_GPT_MODEL, *HISTORICAL_GPT_PINS)


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_MODEL", raising=False)
    monkeypatch.delenv("LIQUID_AGENT_INHERITED_OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-env-key")
    llm._REMOTE_FAILURE_COOLDOWN_UNTIL.clear()
    llm._REMOTE_FAILURE_LAST_ERROR.clear()
    llm._REMOTE_FAILURE_LAST_KIND.clear()


def fake_sdk(monkeypatch, result=None, error=None):
    calls = []

    class Client:
        def __init__(self, **kwargs):
            calls.append(kwargs)
            self.responses = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def create(self, **kwargs):
            calls.append(kwargs)
            if error:
                raise RuntimeError(error)
            return result or SimpleNamespace(output_text="A specific answer", model=kwargs["model"])

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=Client))
    return calls


def test_default_and_pinned_models():
    assert llm.LLMClient().model == DEFAULT_GPT_MODEL == "gpt-6.1-terra"
    llm.save_llm_settings({"provider": "openai", "model": "gpt-6-sol"})
    assert llm.LLMClient().model == "gpt-6-sol"
    llm.save_llm_settings({"provider": "openai", "model": "auto"})
    assert llm.LLMClient().model_selection == "auto"
    assert llm.LLMClient().model == DEFAULT_GPT_MODEL


@pytest.mark.parametrize("model", EXPLICIT_GPT_PINS)
def test_explicit_model_preserves_keys_and_other_provider(model):
    llm.save_llm_settings({"provider": "gemini", "model": "gemini-3.5-flash-lite", "api_key": "gemini-kept"})
    llm.save_llm_settings({"provider": "openai", "model": "auto", "api_key": "openai-kept"})
    llm.save_llm_settings({"provider": "openai", "model": model})
    client = llm.LLMClient()
    assert client.model == model and client.api_key == "openai-kept"
    llm.save_llm_settings({"provider": "openai", "api_key": "openai-rotated"})
    assert llm.LLMClient().model == model
    assert llm.LLMClient(provider="gemini").api_key == "gemini-kept"
    llm.save_llm_settings({"provider": "openai", "model": "auto"})
    assert llm.LLMClient().model == "gpt-6.1-terra"
    assert llm.LLMClient().api_key == "openai-rotated"


def test_config_migration_keeps_only_openai_credentials():
    legacy = {"active_provider": "gemini", "providers": {
        "gemini": {"model": "gemini-test", "api_key": "foreign-secret"},
        "openai": {"model": "gpt-5.4-mini", "api_key": "openai-secret", "base_url": "https://wrong.example"},
    }}
    # Fixture data, not application configuration.
    llm.get_saved_llm_config_path().parent.mkdir(parents=True, exist_ok=True)
    llm.get_saved_llm_config_path().write_text(json.dumps(legacy))
    client = llm.LLMClient()
    assert client.provider == "openai"
    assert client.api_key == "openai-secret"
    assert client.model == "gpt-5.4-mini"  # Explicit choices are never silently upgraded.
    assert client.base_url == OPENAI_BASE_URL
    disk = llm.get_saved_llm_config_path().read_text()
    assert "foreign-secret" not in disk
    assert "wrong.example" not in disk
    assert "gemini" not in disk
    assert llm.get_saved_llm_config_path().stat().st_mode & 0o777 == 0o600


def test_credentials_update_and_delete_apply_to_existing_clients(monkeypatch):
    calls = fake_sdk(monkeypatch)
    llm.save_llm_settings({"provider": "openai", "api_key": "first-key"})
    client = llm.LLMClient()
    llm.save_llm_settings({"provider": "openai", "api_key": "replacement-key"})
    assert client.complete(summary_prompt("question")) == "A specific answer"
    assert calls[0]["api_key"] == "replacement-key"
    llm.delete_saved_provider_settings("openai")
    assert client.complete(summary_prompt("must not send")) is None
    assert len(calls) == 2
    assert not llm.LLMClient(api_key="stale-session-key").enabled
    assert llm.get_saved_provider_settings("openai") == {}
    llm.save_llm_settings({"provider": "openai", "api_key": "new-key"})
    assert llm.LLMClient().enabled


def test_explicit_key_is_used_until_saved_credentials_change(monkeypatch):
    calls = fake_sdk(monkeypatch)
    llm.save_llm_settings({"provider": "openai", "api_key": "saved-key"})
    client = llm.LLMClient(api_key="explicit-key")
    assert client.complete(summary_prompt("question"))
    assert calls[0]["api_key"] == "explicit-key"
    llm.save_llm_settings({"provider": "openai", "api_key": "replacement-key"})
    assert client.complete(summary_prompt("next question"))
    assert calls[2]["api_key"] == "replacement-key"


def test_shell_can_replace_a_deleted_key(monkeypatch):
    from liquidbiopsy_agent import shell

    llm.delete_saved_provider_settings("openai")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(shell, "getpass", lambda _: "replacement-key")
    monkeypatch.setattr("builtins.input", lambda _: "")
    monkeypatch.setattr(shell, "_refresh_project_docs_context", lambda *a, **kw: None)
    messages = []
    monkeypatch.setattr(shell, "_print_info", lambda console, message: messages.append(message))
    state = shell.ShellState(llm_provider="openai", llm_model="auto")
    assert shell._prompt_llm_api_key(None, state)
    assert state.llm_client().enabled
    assert llm.get_saved_provider_settings("openai")["api_key"] == "replacement-key"
    assert "replacement-key" not in str(messages)


def test_legacy_assistant_help_includes_optional_gemini(capsys):
    from liquidbiopsy_agent.agent.assistant import _print_assistant_help, _print_llm_provider_catalog

    _print_assistant_help()
    _print_llm_provider_catalog()
    output = capsys.readouterr().out
    assert "llm use <auto|gpt-model>" in output
    assert DEFAULT_GPT_MODEL in output
    assert "<provider>" not in output
    assert "llm use gemini" in output.lower()


def test_shell_model_catalog_lists_new_and_existing_models(capsys):
    from liquidbiopsy_agent import shell

    shell._show_llm_providers(None, shell.ShellState())
    output = capsys.readouterr().out
    for model in (*GPT_SELECTIONS, DEFAULT_GPT_MODEL):
        assert model in output
    assert "gemini-" in output
    assert "Explicit model IDs remain pinned" in output


def test_legacy_generic_environment_cannot_route_or_supply_keys(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_API_KEY", "foreign-key")
    monkeypatch.setenv("GEMINI_API_KEY", "another-foreign-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://wrong.example/v1")
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_BASE_URL", "https://wrong.example/v1")
    assert not llm.LLMClient().enabled
    assert llm.LLMClient().base_url == OPENAI_BASE_URL


def test_caller_key_survives_conda_activation_and_saved_key_still_wins(monkeypatch):
    monkeypatch.setenv("LIQUID_AGENT_INHERITED_OPENAI_API_KEY", "caller-key")
    monkeypatch.setenv("OPENAI_API_KEY", "stale-conda-key")
    assert llm.LLMClient().api_key == "caller-key"
    llm.save_llm_settings({"provider": "openai", "api_key": "ui-saved-key"})
    assert llm.LLMClient().api_key == "ui-saved-key"
    llm.delete_saved_provider_settings("openai")
    assert not llm.LLMClient().enabled


def test_explicitly_empty_caller_environment_does_not_restore_conda_key(monkeypatch):
    monkeypatch.setenv("LIQUID_AGENT_INHERITED_OPENAI_API_KEY", "")
    assert not llm.LLMClient().enabled


@pytest.mark.parametrize("model", ("auto", *EXPLICIT_GPT_PINS))
def test_responses_contract_no_temperature_or_chat_fallback(monkeypatch, model):
    calls = fake_sdk(monkeypatch)
    assert llm.LLMClient(model=model).complete(summary_prompt("Use the supplied liquid-biopsy context"))
    assert calls[1]["model"] == (DEFAULT_GPT_MODEL if model == "auto" else model)
    assert calls[0]["base_url"] == OPENAI_BASE_URL
    assert calls[1]["store"] is False
    assert calls[1]["reasoning"] == {"effort": "low"}
    assert calls[1]["max_output_tokens"] == 2400
    assert "temperature" not in calls[1]
    assert "top_p" not in calls[1] and "logprobs" not in calls[1]
    assert "tools" not in calls[1]


@pytest.mark.parametrize("model", ("auto", *EXPLICIT_GPT_PINS))
def test_error_does_not_switch_model_and_redacts_key(monkeypatch, model):
    calls = fake_sdk(monkeypatch, error="401 invalid_api_key: test-env-key sk-secret-123456")
    client = llm.LLMClient(model=model)
    assert client.complete(summary_prompt("question")) is None
    assert len(calls) == 2
    assert "test-env-key" not in str(client.status())
    assert "sk-secret" not in str(client.status())
    assert client.model == (DEFAULT_GPT_MODEL if model == "auto" else model)


def test_incomplete_response_is_not_passed_to_agent(monkeypatch):
    fake_sdk(monkeypatch, result=SimpleNamespace(output_text='{"action":', status="incomplete"))
    client = llm.LLMClient()
    assert client.complete(summary_prompt("route this request")) is None
    assert "incomplete" in client.last_error


@pytest.mark.parametrize("kwargs", [
    {"provider": "gemini", "model": "gemini-unreviewed"}, {"provider": "openrouter"},
    {"provider": "openai", "model": "gemini-test"},
    {"provider": "openai", "base_url": "https://proxy.example/v1"},
    {"provider": "openai", "model_path": "/tmp/model.gguf"},
])
def test_unsupported_configuration_is_rejected(kwargs):
    with pytest.raises(ValueError):
        llm.build_llm_settings_payload(**kwargs)


def test_web_config_catalog_and_validation(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from liquidbiopsy_agent.web.app import create_app

    client = TestClient(create_app())
    config = client.get("/api/llm/config").json()
    assert list(config["catalog"]) == ["openai", "gemini", "local"]
    assert not config["catalog"]["local"]["requires_api_key"]
    assert config["status"]["provider"] != "local"  # registration is opt-in
    openai_choices = [c for c in config["model_choices"] if c["provider"] == "openai"]
    assert [(c["model"], c["label"]) for c in openai_choices] == list(ORDERED_GPT_CHOICES)
    assert next(c for c in openai_choices if c["model"] == "auto")["resolved_model"] == DEFAULT_GPT_MODEL
    assert {c["model"] for c in openai_choices} == {model for model, _ in ORDERED_GPT_CHOICES}
    assert len(openai_choices) == len(ORDERED_GPT_CHOICES)
    for choice in openai_choices:
        assert choice["resolved_model"] == (DEFAULT_GPT_MODEL if choice["model"] == "auto" else choice["model"])
    assert client.post("/api/llm/config", json={"provider": "gemini", "model": "gemini-unreviewed", "api_key": "bad"}).status_code == 400
    assert client.post("/api/llm/config", json={"model": "gpt-6-sol", "api_key": "ui-key"}).status_code == 200
    assert client.post("/api/llm/config", json={"model": "gpt-6-astra"}).status_code == 200
    current = client.get("/api/llm/config").json()
    assert current["status"]["model"] == "gpt-6-astra"
    assert current["status"]["api_key_configured"] and "ui-key" not in json.dumps(current)
    response = client.delete("/api/llm/config/openai")
    assert response.status_code == 200
    assert not response.json()["status"]["api_key_configured"]
    assert "ui-key" not in response.text


@pytest.mark.parametrize("model", (*EXPLICIT_GPT_PINS, "gpt-5.4-mini"))
def test_web_config_preserves_explicit_model_after_key_update(monkeypatch, tmp_path, model):
    from fastapi.testclient import TestClient
    from liquidbiopsy_agent.web.app import create_app

    client = TestClient(create_app())
    assert client.post("/api/llm/config", json={"provider": "gemini", "model": "gemini-3.5-flash-lite", "api_key": "gemini-kept"}).status_code == 200
    assert client.post("/api/llm/config", json={"provider": "openai", "model": model, "api_key": "openai-kept"}).status_code == 200
    assert client.post("/api/llm/config", json={"provider": "openai", "api_key": "openai-rotated"}).status_code == 200
    current = client.get("/api/llm/config").json()
    assert current["active_provider"] == "openai"
    assert current["status"]["model_selection"] == current["status"]["model"] == model
    assert current["status"]["api_key_configured"]
    assert llm.LLMClient(provider="gemini").api_key == "gemini-kept"
    assert "openai-rotated" not in json.dumps(current) and "gemini-kept" not in json.dumps(current)


@pytest.mark.parametrize('model', ['gpt-5.6', 'gpt-5.6-sol', 'gpt-5.6-terra', 'gpt-5.6-luna', 'gpt-5.6-terra-2026-09-01'])
def test_retired_saved_pin_is_preserved_but_never_sent_or_silently_replaced(monkeypatch, model):
    calls = fake_sdk(monkeypatch)
    path = llm.get_saved_llm_config_path(); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'schema_version': 4, 'active_provider': 'openai', 'providers': {
        'openai': {'model': model, 'api_key': 'historical-openai-key'},
        'gemini': {'model': 'gemini-3.8-flash', 'api_key': 'gemini-kept'},
    }}))
    client = llm.LLMClient()
    assert client.model_selection == client.model == model
    assert not client.enabled and 'no longer selectable' in client.disable_reason
    assert 'Choose a current model explicitly' in client.disable_reason
    assert client.complete(summary_prompt('Continue the same scientific task')) is None
    assert calls == []
    assert llm.load_saved_llm_settings()['providers']['openai']['model'] == model
    llm.save_llm_settings({'provider': 'openai', 'api_key': 'rotated-openai-key'})
    assert llm.LLMClient().model == model and not llm.LLMClient().enabled
    assert llm.LLMClient(provider='gemini').model == 'gemini-3.8-flash'
    assert llm.LLMClient(provider='gemini').api_key == 'gemini-kept'
    assert not any(choice['model'].startswith('gpt-5.6') for choice in llm.get_llm_model_choices('openai'))
    with pytest.raises(ValueError, match='no longer selectable'):
        llm.save_llm_settings({'provider': 'openai', 'model': model})
    assert llm.load_saved_llm_settings()['providers']['openai']['model'] == model
    llm.save_llm_settings({'provider': 'openai', 'model': 'gpt-6.1-terra'})
    assert llm.LLMClient().model == 'gpt-6.1-terra' and llm.LLMClient().enabled
    assert llm.LLMClient().api_key == 'rotated-openai-key'


def test_retired_pin_remains_visible_in_web_status_until_user_chooses_a_current_model():
    from fastapi.testclient import TestClient
    from liquidbiopsy_agent.web.app import create_app

    path = llm.get_saved_llm_config_path(); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'schema_version': 4, 'active_provider': 'openai', 'providers': {
        'openai': {'model': 'gpt-5.6-sol', 'api_key': 'historical-openai-key'},
    }}))
    client = TestClient(create_app())
    current = client.get('/api/llm/config').json()
    assert current['status']['model_selection'] == current['status']['model'] == 'gpt-5.6-sol'
    assert not current['status']['enabled'] and 'no longer selectable' in current['status']['disable_reason']
    assert current['providers']['openai']['model'] == 'gpt-5.6-sol'
    assert current['model_choices'][0]['model'] == 'auto'
    assert current['model_choices'][0]['resolved_model'] == 'gpt-6.1-terra'
    assert client.post('/api/llm/config', json={'provider': 'openai', 'model': 'gpt-5.6-sol'}).status_code == 400
    assert llm.load_saved_llm_settings()['providers']['openai']['model'] == 'gpt-5.6-sol'
    assert client.post('/api/llm/config', json={'provider': 'openai', 'model': 'gpt-6.1-terra'}).status_code == 200
    assert client.get('/api/llm/config').json()['status']['model'] == 'gpt-6.1-terra'

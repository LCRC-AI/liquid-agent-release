from __future__ import annotations

import argparse

from liquidbiopsy_agent.agent.llm import LLMClient, get_saved_provider_settings
from liquidbiopsy_agent.cli import cmd_llm_configure


def _llm_config_args(**overrides: object) -> argparse.Namespace:
    values: dict[str, object] = {
        "clear": False,
        "delete_provider": None,
        "list_keys": False,
        "llm_provider": None,
        "llm_model": None,
        "llm_base_url": None,
        "llm_model_path": None,
        "api_key": None,
        "prompt_api_key": False,
        "save_api_key": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_cli_llm_config_saves_lists_and_deletes_provider_key(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_API_KEY", raising=False)

    code = cmd_llm_configure(
        _llm_config_args(
            llm_provider="openai",
            llm_model="gpt-test",
            api_key="sk-local-test-secret",
        )
    )
    saved_output = capsys.readouterr().out

    assert code == 0
    assert "Saved LLM config" in saved_output
    assert "sk-local-test-secret" not in saved_output
    assert get_saved_provider_settings("openai")["api_key"] == "sk-local-test-secret"
    status = LLMClient(provider="openai").status()
    assert status["enabled"] is True
    assert status["api_key_configured"] is True
    assert status["saved_provider_key"] is True

    code = cmd_llm_configure(_llm_config_args(list_keys=True))
    list_output = capsys.readouterr().out

    assert code == 0
    assert "- openai: key saved | model: gpt-test" in list_output
    assert "sk-local-test-secret" not in list_output

    code = cmd_llm_configure(_llm_config_args(delete_provider="openai"))
    delete_output = capsys.readouterr().out

    assert code == 0
    assert "Deleted saved LLM provider 'openai'" in delete_output
    assert get_saved_provider_settings("openai") == {}
    status_after_delete = LLMClient(provider="openai").status()
    assert status_after_delete["enabled"] is False
    assert status_after_delete["disable_reason"] == "missing api key"


def test_cli_llm_config_model_update_preserves_saved_key(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_API_KEY", raising=False)

    assert cmd_llm_configure(
        _llm_config_args(
            llm_provider="openai",
            llm_model="gpt-old",
            api_key="sk-local-test-secret",
        )
    ) == 0
    capsys.readouterr()

    assert cmd_llm_configure(
        _llm_config_args(
            llm_provider="openai",
            llm_model="gpt-new",
            api_key="",
        )
    ) == 0
    output = capsys.readouterr().out

    saved = get_saved_provider_settings("openai")
    assert saved["model"] == "gpt-new"
    assert saved["api_key"] == "sk-local-test-secret"
    assert "sk-local-test-secret" not in output
    status = LLMClient(provider="openai").status()
    assert status["api_key_configured"] is True
    assert status["saved_provider_key"] is True

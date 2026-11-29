"""Keep regression tests away from user credentials and persistent conversations."""
from __future__ import annotations

import pytest
from cryptography.fernet import Fernet


@pytest.fixture(autouse=True)
def isolated_user_configuration(tmp_path, monkeypatch):
    monkeypatch.delenv("LIQUID_AGENT_USER_DATA_DIR", raising=False)
    monkeypatch.delenv("LIQUID_AGENT_INSTALLED_USER_DATA", raising=False)
    # Disposable encryption key, inherited by subprocesses; never touch OS keychains.
    monkeypatch.setenv("LIQUID_AGENT_VAULT_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("LIQUID_BIOPSY_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("LIQUIDBIOPSY_CONFIG_DIR", str(tmp_path / "user-config"))
    monkeypatch.setenv("LIQUID_AGENT_USER_MEMORY_ROOT", str(tmp_path / "user-memory"))
    monkeypatch.setenv("LIQUID_BIOPSY_TASK_STATE_ROOT", str(tmp_path / "task-state"))
    monkeypatch.setenv("LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT", str(tmp_path / "conversation-outputs"))
    monkeypatch.setenv("LIQUID_BIOPSY_SKILLS_ROOT", str(tmp_path / "user-skills"))
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_PROVIDER", "none")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_API_KEY", raising=False)
    monkeypatch.delenv("LIQUID_AGENT_INHERITED_OPENAI_API_KEY", raising=False)

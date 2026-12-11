from __future__ import annotations

import os

import pytest

from liquidbiopsy_agent.agent import codex_transport as transport


def test_find_codex_uses_current_chatgpt_desktop_layout(tmp_path, monkeypatch):
    binary = tmp_path / "ChatGPT.app" / "Contents" / "Resources" / "codex-cli" / "bin" / "codex"
    binary.parent.mkdir(parents=True)
    binary.write_text("#!/bin/sh\nexit 0\n")
    binary.chmod(0o755)
    monkeypatch.delenv("LIQUID_AGENT_CODEX_BIN", raising=False)
    monkeypatch.setattr(transport.shutil, "which", lambda command: None)
    monkeypatch.setattr(transport, "_bundled_codex_candidates", lambda: (binary,))

    assert transport.find_codex() == str(binary)


def test_find_codex_rejects_invalid_explicit_runtime(tmp_path, monkeypatch):
    invalid = tmp_path / "codex"
    invalid.write_text("not executable")
    invalid.chmod(0o644)
    monkeypatch.setenv("LIQUID_AGENT_CODEX_BIN", str(invalid))
    monkeypatch.setattr(transport.shutil, "which", lambda command: None)

    with pytest.raises(transport.CodexError, match="does not point to an executable"):
        transport.find_codex()


def test_find_codex_prefers_explicit_executable(tmp_path, monkeypatch):
    binary = tmp_path / "codex-custom"
    binary.write_text("#!/bin/sh\nexit 0\n")
    binary.chmod(0o755)
    monkeypatch.setenv("LIQUID_AGENT_CODEX_BIN", str(binary))

    assert os.access(binary, os.X_OK)
    assert transport.find_codex() == str(binary)

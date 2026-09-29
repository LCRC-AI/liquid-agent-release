from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch
import os
import subprocess
import sys

import pytest

from liquidbiopsy_agent import shell


@pytest.mark.parametrize("mode", ["assistant", "blood", "chat"])
def test_wiki_opens_homepage_and_keeps_shell_available(mode):
    with ExitStack() as stack:
        for name in (
            "_build_console", "_print_banner", "_show_startup_summary",
            "_show_startup_llm_gate", "_maybe_prompt_startup_llm_api_key",
            "_refresh_project_docs_context", "_build_prompt_session",
        ):
            stack.enter_context(patch.object(shell, name))
        prompt = stack.enter_context(patch.object(shell, "_prompt_line", side_effect=["wiki", "/wiki", "/quit"]))
        wiki = stack.enter_context(patch.object(shell, "_open_project_wiki"))
        dispatch = stack.enter_context(patch.object(shell, "_dispatch_plain_text"))
        assert shell.run_liquid_agent_shell(mode=mode, llm_provider="none") == 0
        assert wiki.call_count == 2
        assert prompt.call_count == 3
        dispatch.assert_not_called()


def test_wiki_starts_independent_launcher_with_current_python(tmp_path, monkeypatch):
    monkeypatch.setattr(shell.tempfile, "tempdir", str(tmp_path))
    with patch.object(shell.shutil, "which", return_value="/test/node"), \
         patch.object(shell.subprocess, "Popen") as spawn, \
         patch.object(shell.threading, "Thread") as monitor, \
         patch.object(shell, "_print_info"):
        shell._open_project_wiki(Mock())
    args, kwargs = spawn.call_args
    assert args[0] == ["/test/node", str(Path(shell.__file__).resolve().parents[2] / "frontend/bin/liquid-agent.mjs"), "wiki"]
    assert kwargs["env"]["LIQUID_AGENT_PYTHON"] == sys.executable
    assert kwargs["env"]["LIQUID_AGENT_RETURN_AFTER_OPEN"] == "1"
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert kwargs["start_new_session"] == (os.name != "nt")
    spawn.return_value.wait.assert_not_called()
    monitor.return_value.start.assert_called_once()


def test_wiki_reports_missing_launcher_without_crashing():
    with patch.object(shell.shutil, "which", return_value=None), \
         patch.object(shell.subprocess, "Popen") as spawn, \
         patch.object(shell, "_print_info") as info:
        shell._open_project_wiki(Mock())
    spawn.assert_not_called()
    assert "Cannot open the homepage" in info.call_args.args[1]

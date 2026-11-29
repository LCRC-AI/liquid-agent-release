from contextlib import ExitStack
from unittest.mock import Mock, patch
import webbrowser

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


def test_wiki_opens_hosted_homepage(monkeypatch):
    monkeypatch.delenv("LIQUID_AGENT_PORTAL_URL", raising=False)
    with patch.object(webbrowser, "open", return_value=True) as open_site, patch.object(shell, "_print_info") as info:
        shell._open_project_wiki(Mock())
    url = "https://lcrc-ai.github.io/liquid-agent-wiki/"
    open_site.assert_called_once_with(url)
    assert url in info.call_args.args[1]


@pytest.mark.parametrize("error", [None, webbrowser.Error("Browser unavailable")])
def test_wiki_gives_configured_url_when_browser_cannot_open(monkeypatch, error):
    url = "https://example.org/project/"
    monkeypatch.setenv("LIQUID_AGENT_PORTAL_URL", url)
    with patch.object(webbrowser, "open", return_value=False, side_effect=error) as open_site, patch.object(shell, "_print_info") as info:
        shell._open_project_wiki(Mock())
    open_site.assert_called_once_with(url)
    assert f"Open {url} in your browser." in info.call_args.args[1]

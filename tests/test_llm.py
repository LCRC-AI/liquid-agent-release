from __future__ import annotations

import sys
from types import SimpleNamespace

from liquidbiopsy_agent.agent.llm import LLMClient, classify_llm_error, llm_failure_hint
from liquidbiopsy_agent.agent import llm as llm_module
from liquidbiopsy_agent.agent.privacy import summary_prompt


def test_remote_llm_failure_enters_cooldown(monkeypatch) -> None:
    llm_module._REMOTE_FAILURE_COOLDOWN_UNTIL.clear()
    llm_module._REMOTE_FAILURE_LAST_ERROR.clear()
    llm_module._REMOTE_FAILURE_LAST_KIND.clear()
    calls: list[dict[str, object]] = []

    class FakeCompletions:
        def create(self, **kwargs):
            calls.append({"kind": "create", **kwargs})
            raise RuntimeError("quota exhausted")

    class FakeOpenAI:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def __init__(self, **kwargs):
            calls.append({"kind": "client", **kwargs})
            self.responses = FakeCompletions()

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_TIMEOUT", "0.5")
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_MAX_RETRIES", "0")
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_FAILURE_COOLDOWN_SECONDS", "60")

    client = LLMClient(provider="openai", model="gpt-test", api_key="test-key")

    assert client.enabled is True
    assert client.complete(summary_prompt("first prompt")) is None
    assert "quota exhausted" in str(client.status()["last_error"])
    assert len(calls) == 2
    assert calls[0]["timeout"] == 0.5
    assert calls[0]["max_retries"] == 0

    assert client.complete(summary_prompt("second prompt")) is None
    assert "quota exhausted" in str(client.status()["last_error"])
    assert len(calls) == 2

    fresh_client = LLMClient(provider="openai", model="gpt-test", api_key="test-key")
    assert "quota exhausted" in str(fresh_client.status()["last_error"])

    other_key_client = LLMClient(provider="openai", model="gpt-test", api_key="other-test-key")
    assert other_key_client.status()["last_error"] is None
    assert other_key_client.complete(summary_prompt("third prompt")) is None
    assert len(calls) == 4


def test_llm_error_classification_and_hint() -> None:
    high_demand = (
        "InternalServerError: Error code: 503 - This model is currently experiencing high demand. "
        "Please try again later."
    )
    quota = "RateLimitError: Error code: 429 - insufficient_quota: please check billing"
    model_access = "NotFoundError: Error code: 404 - organization must be verified to use this model"

    assert classify_llm_error(high_demand) == "transient"
    assert "does not establish an API key or balance problem" in llm_failure_hint("transient")
    assert classify_llm_error(quota) == "auth_or_quota"
    assert classify_llm_error(model_access) == "model_access"


def test_remote_llm_transient_failure_retries_and_clears(monkeypatch) -> None:
    llm_module._REMOTE_FAILURE_COOLDOWN_UNTIL.clear()
    llm_module._REMOTE_FAILURE_LAST_ERROR.clear()
    llm_module._REMOTE_FAILURE_LAST_KIND.clear()
    calls: list[dict[str, object]] = []

    class FakeCompletions:
        def __init__(self) -> None:
            self.count = 0

        def create(self, **kwargs):
            self.count += 1
            calls.append({"kind": "create", "count": self.count, **kwargs})
            if self.count < 3:
                raise RuntimeError("InternalServerError: Error code: 503 - high demand")
            return SimpleNamespace(
                output_text="OK"
            )

    fake_completions = FakeCompletions()

    class FakeOpenAI:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def __init__(self, **kwargs):
            calls.append({"kind": "client", **kwargs})
            self.responses = fake_completions

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_RETRY_ATTEMPTS", "2")
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_RETRY_BASE_SECONDS", "0")

    client = LLMClient(provider="openai", model="gpt-test", api_key="test-key")

    assert client.complete(summary_prompt("prompt")) == "OK"
    assert [call["kind"] for call in calls] == ["client", "create", "create", "create"]
    assert client.status()["last_error"] is None
    assert client.status()["last_error_kind"] is None


def test_remote_llm_defaults_fit_interactive_planning(monkeypatch) -> None:
    llm_module._REMOTE_FAILURE_COOLDOWN_UNTIL.clear()
    llm_module._REMOTE_FAILURE_LAST_ERROR.clear()
    llm_module._REMOTE_FAILURE_LAST_KIND.clear()
    calls: list[dict[str, object]] = []

    class FakeCompletions:
        def __init__(self) -> None:
            self.count = 0

        def create(self, **kwargs):
            self.count += 1
            calls.append({"kind": "create", "count": self.count, **kwargs})
            if self.count == 1:
                raise RuntimeError("APITimeoutError: Request timed out.")
            return SimpleNamespace(
                output_text="OK"
            )

    fake_completions = FakeCompletions()

    class FakeOpenAI:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def __init__(self, **kwargs):
            calls.append({"kind": "client", **kwargs})
            self.responses = fake_completions

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_TIMEOUT", raising=False)
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_RETRY_ATTEMPTS", raising=False)
    monkeypatch.setenv("LIQUIDBIOPSY_LLM_RETRY_BASE_SECONDS", "0")

    client = LLMClient(provider="openai", model="gpt-test", api_key="test-key")

    assert client.complete(summary_prompt("planning prompt")) == "OK"
    assert calls[0]["timeout"] == 30.0
    assert [call["kind"] for call in calls] == ["client", "create", "create"]

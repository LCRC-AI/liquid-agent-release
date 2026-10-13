from __future__ import annotations

import asyncio
import json
import threading
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from liquidbiopsy_agent.agent import codex_runtime as cr
from liquidbiopsy_agent.agent import gemini_transport as gt
from liquidbiopsy_agent.agent import llm
from liquidbiopsy_agent.agent.gemini_models import DEFAULT_GEMINI_MODEL, GEMINI_BASE_URL, MODEL_CHOICES, validate_model_selection
from liquidbiopsy_agent.agent.privacy import summary_prompt
from liquidbiopsy_agent.agent.scientific_tools import tool_specs
from liquidbiopsy_agent.shell import ShellState


def answer(*parts):
    return httpx.Response(200, json={"candidates": [{"finishReason": "STOP", "content": {
        "role": "model", "parts": list(parts)}}]})


def start(transport, method="thread/start", thread_id=None):
    return transport.request(method, {"model": DEFAULT_GEMINI_MODEL, "threadId": thread_id,
        "baseInstructions": "Use only the supplied tools.", "dynamicTools": tool_specs()})["thread"]["id"]


def turn(transport, thread_id, text="Plan a synthetic test"):
    return transport.request("turn/start", {"threadId": thread_id, "input": [{"type": "text", "text": text}]})["turn"]["id"]


def completed(transport):
    events = []
    while True:
        event = transport.events.get(timeout=5)
        events.append(event)
        if event["method"] == "turn/completed":
            return events


def test_reviewed_default_and_existing_gemini_pin_keep_separate_keys(monkeypatch):
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_PROVIDER")
    assert validate_model_selection("auto") == "gemini-3.8-flash"
    llm.save_llm_settings({"provider": "openai", "model": "gpt-test", "api_key": "openai-kept"})
    llm.save_llm_settings({"provider": "gemini", "model": "gemini-3.5-flash-lite", "api_key": "gemini-kept"})
    original = llm.get_saved_llm_config_path().read_bytes()
    assert llm.LLMClient().model == "gemini-3.5-flash-lite"
    assert llm.get_saved_llm_config_path().read_bytes() == original
    # Rotating a key must not upgrade the pinned model.
    llm.save_llm_settings({"provider": "gemini", "api_key": "gemini-rotated"})
    assert llm.LLMClient().model == "gemini-3.5-flash-lite"
    llm.save_llm_settings({"provider": "gemini", "model": DEFAULT_GEMINI_MODEL})
    assert llm.LLMClient().model == "gemini-3.8-flash"
    assert llm.LLMClient().api_key == "gemini-rotated"
    assert llm.LLMClient(provider="openai").api_key == "openai-kept"
    assert llm.LLMClient(provider="openai").model_selection == "gpt-test"
    with pytest.raises(ValueError, match="reviewed Gemini"):
        validate_model_selection("gemini-99-pro")


def test_provider_keys_crud_isolated_and_deletion_blocks_environment(monkeypatch):
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_PROVIDER")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-environment")
    llm.save_llm_settings({"provider": "openai", "model": "gpt-test", "api_key": "openai-saved"})
    assert llm.LLMClient().provider == "openai"
    assert llm.LLMClient(provider="gemini").api_key == "gemini-environment"
    llm.save_llm_settings({"provider": "gemini", "api_key": "gemini-saved"})
    client = llm.LLMClient()
    assert client.provider == "gemini"
    assert client.base_url == GEMINI_BASE_URL and client.api_key == "gemini-saved"
    llm.save_llm_settings({"provider": "gemini", "model": DEFAULT_GEMINI_MODEL})
    assert llm.LLMClient().api_key == "gemini-saved"
    llm.delete_saved_provider_settings("gemini")
    assert not llm.LLMClient(provider="gemini").enabled
    assert client.complete(summary_prompt("A synthetic question")) is None
    assert llm.LLMClient(provider="openai").api_key == "openai-saved"
    llm.save_llm_settings({"provider": "gemini", "api_key": "gemini-replaced"})
    llm.delete_saved_provider_settings("openai")
    assert llm.LLMClient(provider="gemini").api_key == "gemini-replaced"
    assert llm.get_saved_llm_config_path().stat().st_mode & 0o777 == 0o600
    llm.clear_saved_llm_settings()
    assert llm.load_saved_llm_settings()["providers"] == {}
    assert not llm.LLMClient(provider="gemini").api_key
    assert not llm.LLMClient(provider="openai").api_key


def test_migration_endpoint_validation_and_raw_prompt_gate():
    legacy = {"schema_version": 2, "key_disabled": True, "providers": {
        "openai": {"model": "gpt-pinned", "api_key": "deleted"}}}
    normalized = llm._normalize_saved_llm_settings(legacy)
    assert normalized["providers"]["openai"]["model"] == "gpt-pinned"
    assert "api_key" not in normalized["providers"]["openai"]
    assert not llm.provider_key_disabled(normalized, "gemini")
    with pytest.raises(ValueError):
        llm.build_llm_settings_payload(provider="gemini", base_url="https://api.openai.com/v1")
    with pytest.raises(ValueError):
        llm.build_llm_settings_payload(provider="openai", model=DEFAULT_GEMINI_MODEL)
    client = llm.LLMClient(provider="gemini", api_key="fake")
    assert client.complete("raw dataset rows") is None
    assert client.last_error_kind == "privacy_boundary"


@pytest.mark.parametrize("model", [choice["model"] for choice in MODEL_CHOICES])
def test_native_tools_preserve_signatures_and_resume(tmp_path, model):
    requests = []
    signature = {"functionCall": {"name": "list_results", "args": {}, "id": "call-1"}, "thoughtSignature": "opaque-signature"}
    async def handler(request):
        requests.append(json.loads(request.content))
        assert str(request.url) == f"{GEMINI_BASE_URL}/models/{model}:generateContent"
        assert request.headers["x-goog-api-key"] == "gemini-only"
        return answer(signature) if len(requests) == 1 else answer({"text": "Reviewed the outputs."})
    transport = gt.GeminiTransport(home=tmp_path, api_key="gemini-only", http_transport=httpx.MockTransport(handler))
    try:
        thread_id = transport.request("thread/start", {"model": model,
            "baseInstructions": "Use only the supplied tools.", "dynamicTools": tool_specs()})["thread"]["id"]
        turn(transport, thread_id)
        call = transport.events.get(timeout=3)
        assert call["method"] == "item/tool/call"
        transport.respond(call["id"], {"success": True, "contentItems": [{"type": "inputText", "text": '{"count": 0}'}]})
        assert completed(transport)[-1]["params"]["turn"]["status"] == "completed"
    finally:
        transport.close()
    assert signature in requests[1]["contents"][1]["parts"]
    assert requests[1]["contents"][2]["parts"][0]["functionResponse"]["id"] == "call-1"
    saved = (tmp_path / "gemini.json").read_text()
    assert "gemini-only" not in saved
    resumed = gt.GeminiTransport(home=tmp_path, api_key="gemini-only", http_transport=httpx.MockTransport(handler))
    try:
        resumed.request("thread/resume", {"model": model, "threadId": thread_id,
            "baseInstructions": "Use only the supplied tools.", "dynamicTools": tool_specs()})
        turn(resumed, thread_id, "Explain those outputs, do not run anything")
        completed(resumed)
        assert signature in requests[-1]["contents"][1]["parts"]
        assert requests[-1]["contents"][-1]["parts"][0]["text"].startswith("Explain")
    finally:
        resumed.close()


@pytest.mark.parametrize("code", [400, 401, 403, 404, 429, 503])
def test_failures_never_retry_or_switch_provider(tmp_path, code):
    requests = []
    async def handler(request):
        requests.append(request)
        return httpx.Response(code, json={"error": {"message": "secret echoed"}})
    transport = gt.GeminiTransport(home=tmp_path, api_key="secret", http_transport=httpx.MockTransport(handler))
    try:
        turn(transport, start(transport))
        result = completed(transport)[-1]["params"]["turn"]
        assert result["status"] == "failed" and f"HTTP {code}" in result["error"]
        assert "secret" not in result["error"] and len(requests) == 1
        assert not (tmp_path / "gemini.json").exists()
    finally:
        transport.close()


def test_cancel_http_then_start_new_turn(tmp_path):
    started, cancelled = threading.Event(), threading.Event()
    requests = []
    async def handler(request):
        requests.append(request)
        if len(requests) == 1:
            started.set()
            try:
                await asyncio.sleep(100)
            except asyncio.CancelledError:
                cancelled.set()
                raise
        return answer({"text": "Ready for the next question."})
    transport = gt.GeminiTransport(home=tmp_path, api_key="fake", http_transport=httpx.MockTransport(handler))
    try:
        thread_id = start(transport)
        turn_id = turn(transport, thread_id)
        assert started.wait(2)
        transport.request("turn/interrupt", {"threadId": thread_id, "turnId": turn_id})
        assert completed(transport)[-1]["params"]["turn"]["status"] == "interrupted"
        assert cancelled.wait(2)
        turn(transport, thread_id, "Continue")
        assert completed(transport)[-1]["params"]["turn"]["status"] == "completed"
    finally:
        transport.close()
    assert not transport._worker.is_alive()


def test_shared_controller_uses_skills_and_privacy_not_a_template(tmp_path, monkeypatch):
    llm.save_llm_settings({"provider": "gemini", "api_key": "fake"})
    requests = []
    async def handler(request):
        data = json.loads(request.content)
        requests.append(data)
        assert "/private/" not in request.content.decode()
        if len(requests) == 1:
            return answer({"functionCall": {"name": "list_skills", "args": {"query": "privacy"}}})
        return answer({"text": "Skills guide local inspection; your files stay local."})
    transport_class = gt.GeminiTransport
    monkeypatch.setattr(gt, "GeminiTransport", lambda **kw: transport_class(**kw, http_transport=httpx.MockTransport(handler)))
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    state = ShellState(llm_provider="gemini", active_path=tmp_path / "private" / "patient-records")
    result = runtime.invoke(graph=SimpleNamespace(), thread_id="gemini-user", shell_state=state,
                            message="Which skill can inspect /private/sensitive.csv locally?")
    assert result["response"] == "Skills guide local inspection; your files stay local."
    assert not result["execution_results"]
    assert requests[-1]["contents"][-1]["parts"][0]["functionResponse"]["response"]["success"]


def test_web_config_is_provider_scoped_and_never_returns_keys(monkeypatch):
    from liquidbiopsy_agent.web.app import create_app
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_PROVIDER")
    client = TestClient(create_app())
    initial = client.get("/api/llm/config").json()
    assert initial["status"]["provider"] == "openai"
    choices = [c for c in initial["model_choices"] if c["provider"] == "gemini"]
    assert [c["model"] for c in choices] == [
        "gemini-3.1-pro-preview", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
    for provider, key in [("openai", "openai-secret"), ("gemini", "gemini-secret")]:
        result = client.post("/api/llm/config", json={"provider": provider, "api_key": key})
        assert result.status_code == 200 and key not in result.text
    config = client.get("/api/llm/config").json()
    assert all(config["providers"][p]["api_key_configured"] for p in ("openai", "gemini"))
    sid = client.post("/api/session", json={}).json()["session_id"]
    session = client.get(f"/api/session/{sid}").json()
    assert session["llm_provider"] == "gemini"
    assert session["llm_model"] == "gemini-3.8-flash"
    client.delete("/api/llm/config/gemini")
    config = client.get("/api/llm/config").json()
    assert "gemini" not in config["providers"]
    assert config["providers"]["openai"]["api_key_configured"]


def test_steering_is_sent_before_the_next_model_request(tmp_path):
    requests = []
    async def handler(request):
        data = json.loads(request.content)
        requests.append(data)
        return (answer({"functionCall": {"name": "list_results", "args": {}}})
                if len(requests) == 1 else answer({"text": "I will explain, without running an analysis."}))
    transport = gt.GeminiTransport(home=tmp_path, api_key="fake", http_transport=httpx.MockTransport(handler))
    try:
        thread_id = start(transport)
        turn_id = turn(transport, thread_id)
        call = transport.events.get(timeout=3)
        transport.request("turn/steer", {"threadId": thread_id, "expectedTurnId": turn_id,
            "input": [{"text": "Only explain the results; do not execute."}]})
        transport.respond(call["id"], {"success": True, "contentItems": [{"type": "inputText", "text": "{}"}]})
        completed(transport)
        assert requests[-1]["contents"][-1]["parts"][0]["text"].startswith("Only explain")
        with pytest.raises(cr.CodexError, match="already ended"):
            transport.request("turn/steer", {"threadId": thread_id, "expectedTurnId": turn_id, "input": []})
    finally:
        transport.close()


@pytest.mark.parametrize("override", [{"finishReason": "MAX_TOKENS"}, {"modelVersion": "gemini-expensive-other"},
                                     {"modelVersion": "gemini-3.5-flash-lite"}])
def test_partial_or_unapproved_model_cannot_dispatch_tools(tmp_path, override):
    async def handler(request):
        payload = json.loads(answer({"functionCall": {"name": "run_analysis", "args": {}}}).content)
        if "finishReason" in override:
            payload["candidates"][0].update(override)
        else:
            payload.update(override)
        return httpx.Response(200, json=payload)
    transport = gt.GeminiTransport(home=tmp_path, api_key="fake", http_transport=httpx.MockTransport(handler))
    try:
        turn(transport, start(transport))
        events = completed(transport)
        assert all(event["method"] != "item/tool/call" for event in events)
        assert events[-1]["params"]["turn"]["status"] == "failed"
    finally:
        transport.close()


def test_delete_active_gemini_key_interrupts_only_its_turn(tmp_path, monkeypatch):
    llm.save_llm_settings({"provider": "openai", "api_key": "openai-kept"})
    llm.save_llm_settings({"provider": "gemini", "api_key": "gemini-deleted"})
    started = threading.Event()
    async def handler(request):
        started.set()
        await asyncio.sleep(100)
    transport_class = gt.GeminiTransport
    monkeypatch.setattr(gt, "GeminiTransport", lambda **kw: transport_class(**kw, http_transport=httpx.MockTransport(handler)))
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    results = []
    worker = threading.Thread(target=lambda: results.append(runtime.invoke(
        graph=SimpleNamespace(), thread_id="delete-test", shell_state=ShellState(llm_provider="gemini"), message="Explain cfDNA")))
    worker.start()
    try:
        assert started.wait(3)
        llm.delete_saved_provider_settings("gemini")
        worker.join(timeout=4)
        assert not worker.is_alive()
        assert results[0]["phase"] == "cancelled"
        assert llm.LLMClient(provider="openai").api_key == "openai-kept"
    finally:
        runtime.shutdown()
        worker.join(timeout=3)


@pytest.mark.parametrize("model", [choice["model"] for choice in MODEL_CHOICES])
def test_all_reviewed_gemini_selections_keep_their_pin_and_provider_credentials(monkeypatch, model):
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_PROVIDER")
    llm.save_llm_settings({"provider": "openai", "model": "gpt-6-luna", "api_key": "openai-kept"})
    llm.save_llm_settings({"provider": "gemini", "model": model, "api_key": "gemini-kept"})
    saved = llm.get_saved_llm_config_path().read_bytes()
    assert validate_model_selection(model) == model
    assert llm.LLMClient().model == model
    assert llm.get_saved_llm_config_path().read_bytes() == saved
    llm.save_llm_settings({"provider": "gemini", "api_key": "gemini-rotated"})
    assert llm.LLMClient().model == model
    assert llm.LLMClient().api_key == "gemini-rotated"
    assert llm.LLMClient(provider="openai").api_key == "openai-kept"
    assert llm.LLMClient(provider="openai").model == "gpt-6-luna"
    llm.save_llm_settings({"provider": "gemini", "model": "auto"})
    assert llm.LLMClient().model == DEFAULT_GEMINI_MODEL == "gemini-3.8-flash"
    assert llm.LLMClient().api_key == "gemini-rotated"


def test_reviewed_gemini_catalog_orders_pro_flash_lite_without_changing_the_default():
    assert [choice["model"] for choice in MODEL_CHOICES] == [
        "gemini-3.1-pro-preview", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
    assert validate_model_selection("auto") == DEFAULT_GEMINI_MODEL == "gemini-3.8-flash"
    assert DEFAULT_GEMINI_MODEL != MODEL_CHOICES[0]["model"]
    assert all("testing" not in choice["label"].lower() for choice in MODEL_CHOICES)
    for model in ("gemini-3.7-flash", "gemini-unreviewed-pro"):
        with pytest.raises(ValueError, match="reviewed Gemini"):
            validate_model_selection(model)


def test_gemini_is_a_provider_with_explicit_billing_terms_not_a_testing_only_backend():
    provider = llm.get_supported_llm_provider_catalog()["gemini"]
    assert provider["label"] == "Gemini"
    assert provider["default_model"] == "gemini-3.8-flash"
    assert provider["suggested_models"] == [choice["model"] for choice in MODEL_CHOICES]
    notice = provider["notes"].lower()
    assert "billing" in notice and "paid" in notice and "quota" in notice
    assert "no automatic provider switch or paid upgrade" in notice
    assert "free-only testing" not in notice


@pytest.mark.parametrize("model", [choice["model"] for choice in MODEL_CHOICES])
def test_each_reviewed_gemini_summary_uses_the_exact_native_model_and_one_request(monkeypatch, model):
    requests = []
    client_class = httpx.Client

    def handler(request):
        requests.append(request)
        payload = json.loads(answer({"text": "Reviewed synthetic findings."}).content)
        payload["modelVersion"] = model
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(gt.httpx, "Client", lambda **kw:
                        client_class(**kw, transport=httpx.MockTransport(handler)))
    prompt = summary_prompt("Explain only these synthetic findings")
    text, response_model, usage = gt.generate_summary("gemini-only", model, prompt)
    assert text == "Reviewed synthetic findings." and response_model == model
    assert usage == {}
    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == f"{GEMINI_BASE_URL}/models/{model}:generateContent"
    assert request.headers["x-goog-api-key"] == "gemini-only"
    assert "authorization" not in request.headers
    body = json.loads(request.content)
    assert body["contents"] == [{"role": "user", "parts": [{"text": str(prompt)}]}]
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW"}


@pytest.mark.parametrize("model", [choice["model"] for choice in MODEL_CHOICES])
def test_gemini_model_redirect_cannot_execute_tools_or_upgrade_selection(tmp_path, model):
    requests = []

    async def handler(request):
        requests.append(request)
        payload = json.loads(answer({"functionCall": {"name": "run_analysis", "args": {}}}).content)
        payload["modelVersion"] = "gemini-3.7-flash"
        return httpx.Response(200, json=payload)

    transport = gt.GeminiTransport(home=tmp_path, api_key="gemini-only", http_transport=httpx.MockTransport(handler))
    try:
        thread_id = transport.request("thread/start", {"model": model,
            "baseInstructions": "Use only the supplied tools.", "dynamicTools": tool_specs()})["thread"]["id"]
        turn(transport, thread_id)
        events = completed(transport)
        assert events[-1]["params"]["turn"]["status"] == "failed"
        assert "different model" in events[-1]["params"]["turn"]["error"]
        assert all(event["method"] != "item/tool/call" for event in events)
        assert len(requests) == 1
        assert str(requests[0].url) == f"{GEMINI_BASE_URL}/models/{model}:generateContent"
        assert not (tmp_path / "gemini.json").exists()
    finally:
        transport.close()


def test_switching_gemini_choices_retains_safe_history_without_replaying_native_signatures(tmp_path, monkeypatch):
    llm.save_llm_settings({"provider": "gemini", "api_key": "gemini-only"})
    requests = []
    signature = {"functionCall": {"name": "list_results", "args": {}, "id": "first-model-call"},
                 "thoughtSignature": "first-model-private-signature"}

    async def handler(request):
        body = json.loads(request.content)
        requests.append((str(request.url), body))
        assert request.headers["x-goog-api-key"] == "gemini-only"
        if len(requests) == 1:
            return answer(signature)
        return answer({"text": "The earlier review covers 12 plasma samples. QC only; no DE was run."})

    transport_class = gt.GeminiTransport
    monkeypatch.setattr(gt, "GeminiTransport", lambda **kw:
                        transport_class(**kw, http_transport=httpx.MockTransport(handler)))
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    state = ShellState(llm_provider="gemini")
    thread_id = "gemini-catalog-switch"
    followups = []
    try:
        for index, choice in enumerate(MODEL_CHOICES):
            model = choice["model"]
            state.llm_model = model
            llm.save_llm_settings({"provider": "gemini", "model": model})
            message = ("Review the existing QC outputs for 12 plasma samples; do not run DE."
                       if index == 0 else f"Continue the earlier QC review, follow-up {index}; do not run analysis.")
            begin = len(requests)
            result = runtime.invoke(graph=SimpleNamespace(), thread_id=thread_id,
                                    shell_state=state, message=message)
            assert result["model"] == model
            assert not result["execution_results"]
            current_requests = requests[begin:]
            assert all(url == f"{GEMINI_BASE_URL}/models/{model}:generateContent"
                       for url, _ in current_requests)
            if index == 0:
                assert len(current_requests) == 2
                assert signature in current_requests[1][1]["contents"][1]["parts"]
                receipt = current_requests[1][1]["contents"][2]["parts"][0]["functionResponse"]
                assert receipt["id"] == "first-model-call" and receipt["response"]["success"]
            else:
                assert len(current_requests) == 1
                body = current_requests[0][1]
                snapshot_text = body["contents"][0]["parts"][0]["text"]
                snapshot = json.loads(snapshot_text.split("\n", 1)[1].split("\n\nUser message:\n", 1)[0])
                prior = snapshot["prior_conversation"]
                assert len(prior) == index * 2
                for previous_message, previous_answer in followups:
                    assert {"role": "user", "content": previous_message} in prior
                    assert {"role": "assistant", "content": previous_answer} in prior
                assert "first-model-private-signature" not in json.dumps(body)
                assert "first-model-call" not in json.dumps(body)
            followups.append((message, result["response"]))
        saved = json.loads((runtime._directory(thread_id) / "state.json").read_text())
        assert len(saved["model_history"]) == len(MODEL_CHOICES) * 2
        assert saved["model"] == MODEL_CHOICES[-1]["model"]
        assert llm.LLMClient(provider="gemini").api_key == "gemini-only"
    finally:
        runtime.shutdown()

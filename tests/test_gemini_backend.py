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
from liquidbiopsy_agent.agent.gemini_models import (
    CATALOG_REVIEWED_AT, DEFAULT_GEMINI_MODEL, GEMINI_BASE_URL,
    MODEL_CHOICES, validate_model_selection,
)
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
        body = json.loads(request.content)
        requests.append(body)
        assert str(request.url) == f"{GEMINI_BASE_URL}/models/{model}:generateContent"
        assert request.headers["x-goog-api-key"] == "gemini-only"
        assert body["store"] is False
        assert body["generationConfig"] == {"maxOutputTokens": 32768 if model.startswith("gemini-4-") else 8192,
                                            "thinkingConfig": {"thinkingLevel": "LOW"}}
        assert request.extensions["timeout"] == {
            "connect": 60, "read": 900 if model.startswith("gemini-4-") else 60, "write": 60, "pool": 60}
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
        pending = json.loads((tmp_path / "gemini.json").read_text())
        assert pending["needs_seed"] is True and pending["turns"] == []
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
    assert [c["model"] for c in choices] == [choice["model"] for choice in MODEL_CHOICES]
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


@pytest.mark.parametrize(("reason", "diagnostic"), [
    ("MAX_TOKENS", "MAX_TOKENS: output token limit reached"),
    ("SAFETY", "SAFETY: response blocked by the safety filter"),
    ("MALFORMED_FUNCTION_CALL", "MALFORMED_FUNCTION_CALL: the model returned a malformed tool call"),
    ("UNEXPECTED_TOOL_CALL", "UNEXPECTED_TOOL_CALL: the model returned an unexpected tool call"),
    ("provider-echoed-private-content", "recognized completion reason"),
    ({"private": "provider-echoed-private-content"}, "recognized completion reason"),
    (None, "recognized completion reason"),
])
def test_incomplete_response_diagnostic_uses_only_known_reasons(reason, diagnostic):
    response = httpx.Response(200, json={"candidates": [{
        "finishReason": reason, "finishMessage": "provider-echoed-private-content",
        "content": {"parts": [{"text": "provider-echoed-private-content"}]},
    }]})
    with pytest.raises(cr.CodexError) as failure:
        gt._check_response(response, DEFAULT_GEMINI_MODEL)
    message = str(failure.value)
    assert diagnostic in message
    assert "No tool calls from this incomplete response were executed" in message
    assert "Previously completed results are retained" in message
    assert "provider-echoed-private-content" not in message
    assert "output limit or safety filter" not in message


@pytest.mark.parametrize("reason", ["MAX_TOKENS", "SAFETY", "MALFORMED_FUNCTION_CALL"])
@pytest.mark.parametrize("context", ["resumed", "fresh", "contract_reset"])
def test_incomplete_response_after_completed_job_preserves_results_and_history(tmp_path, monkeypatch, reason, context):
    from liquidbiopsy_agent.agent.assistant import AssistantPlan, AssistantTask, ProjectProfile
    from liquidbiopsy_agent.agent.behavior_learning import BehaviorLearningStore
    from liquidbiopsy_agent.agent.privacy import artifact_id
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools

    llm.save_llm_settings({"provider": "gemini", "api_key": "gemini-only"})
    profile = ProjectProfile(input_path=str(tmp_path), dataset_root=str(tmp_path), dataset_name="synthetic QC")
    task_key = "assay_qc_test"
    task = AssistantTask(task_key, "QC", "Inspect synthetic assay counts", "internal", "QC table", True)
    plan = AssistantPlan(goal="QC only", tasks=[task], recommended_task_key=task_key)
    state = ShellState(llm_provider="gemini", active_path=tmp_path, assistant_plan=plan)
    table = tmp_path / "sample_qc.csv"
    generated = "sample,library_sum\na,12\nb,24\n"
    executions, requests, durable_before_failure = [], [], []
    baseline_requests = int(context != "fresh")
    monkeypatch.setattr(ScientificTools, "_catalog", lambda self, args: (profile, plan))

    def execute(**kwargs):
        executions.append(kwargs["task_selector"])
        table.write_text(generated)
        kwargs["shell_state"].assistant_profile = profile
        return {"completion_status": "completed", "executed_task_count": 1,
                "completed_task_keys": [task_key], "generated_files": [str(table)],
                "last_result": {"success": True}}

    async def handler(request):
        requests.append(json.loads(request.content))
        assert request.headers["x-goog-api-key"] == "gemini-only"
        if baseline_requests and len(requests) == 1:
            return answer({"text": "QC only; preserve all samples."})
        if len(requests) == baseline_requests + 1:
            return answer({"functionCall": {"name": "run_analysis", "args": {"task_key": task_key}}})
        if len(requests) == baseline_requests + 2:
            # A valid completed call must be durable before another provider
            # response can fail. The second call below must never dispatch.
            durable_before_failure.append(json.loads(state_path.read_text()))
            return httpx.Response(200, json={"candidates": [{"finishReason": reason,
                "content": {"role": "model", "parts": [{"functionCall": {
                    "name": "run_analysis", "args": {"task_key": task_key, "rerun": True}}}]}}]})
        return answer({"text": "The completed QC table remains available; no analysis was rerun."})

    transport_class = gt.GeminiTransport
    monkeypatch.setattr(gt, "GeminiTransport", lambda **kw:
                        transport_class(**kw, http_transport=httpx.MockTransport(handler)))
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    thread_id = "gemini-completed-job-retained"
    graph = SimpleNamespace(run_analysis=execute)
    try:
        state_path = runtime._directory(thread_id) / "state.json"
        transcript_path = runtime._directory(thread_id) / "home" / "gemini.json"
        original = {"history": [], "model_history": []}
        original_transcript = None
        first = None
        if baseline_requests:
            first = runtime.invoke(graph=graph, thread_id=thread_id, shell_state=state,
                                   message="Plan QC only and preserve all samples.")
            original = json.loads(state_path.read_text())
            original_transcript = transcript_path.read_bytes()
        if context == "contract_reset":
            monkeypatch.setattr(cr, "INSTRUCTIONS", cr.INSTRUCTIONS + "\nUpdated tool contract for this test.")
        with pytest.raises(cr.CodexError, match=reason):
            runtime.invoke(graph=graph, thread_id=thread_id, shell_state=state,
                           message="Run the authorized QC task once.")

        assert executions == [task_key] and len(requests) == baseline_requests + 2
        assert table.read_text() == generated
        ledger = json.loads(next(tmp_path.glob("assistant/ledger/run_*.json")).read_text())
        assert ledger["status"] == "completed" and ledger["generated_files"] == [str(table)]
        assert durable_before_failure[0]["artifacts"] == [str(table)]
        assert durable_before_failure[0]["last_status"] == "running"
        failed = json.loads(state_path.read_text())
        assert failed["last_status"] == "failed" and failed["artifacts"] == [str(table)]
        assert not failed["plan"]["tasks"][0]["ready"]
        assert failed["history"] == original["history"]
        assert failed["model_history"] == original["model_history"]
        if context == "resumed":
            assert transcript_path.read_bytes() == original_transcript
        else:
            pending = json.loads(transcript_path.read_text())
            assert pending["id"] == failed["codex_thread_id"]
            assert pending["needs_seed"] is True and pending["turns"] == []
            if original_transcript:
                assert pending["id"] != json.loads(original_transcript)["id"]
        assert BehaviorLearningStore().status()["episode_count"] == 0

        followup = runtime.invoke(graph=graph, thread_id=thread_id, shell_state=state,
            message="Review the completed QC outputs; do not rerun the analysis.")
        assert followup["artifacts"] == [str(table)] and followup["execution_results"] == []
        assert executions == [task_key] and len(requests) == baseline_requests + 3
        resumed_snapshot = requests[-1]["contents"][-1]["parts"][0]["text"]
        assert artifact_id(table) in resumed_snapshot
        if first:
            assert first["response"] in json.dumps(requests[-1]["contents"])
        retained = json.loads(state_path.read_text())
        assert retained["model_history"][:len(original["model_history"])] == original["model_history"]
        assert "needs_seed" not in json.loads(transcript_path.read_text())
        assert BehaviorLearningStore().status()["episode_count"] == 0
    finally:
        runtime.shutdown()


@pytest.mark.parametrize("mismatch", ["identity", "legacy_wire_contract"])
def test_mismatched_native_identity_reseeds_only_owned_canonical_context(tmp_path, monkeypatch, mismatch):
    from liquidbiopsy_agent.agent.privacy import artifact_id
    llm.save_llm_settings({"provider": "gemini", "api_key": "gemini-only"})
    requests = []
    foreign_canary = "FOREIGN_NATIVE_CONTEXT_MUST_NEVER_REACH_THE_PROVIDER"

    async def handler(request):
        requests.append(json.loads(request.content))
        assert foreign_canary not in request.content.decode()
        return answer({"text": "Keep the existing frozen split and completed results."})

    transport_class = gt.GeminiTransport
    monkeypatch.setattr(gt, "GeminiTransport", lambda **kw:
                        transport_class(**kw, http_transport=httpx.MockTransport(handler)))
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    state = ShellState(llm_provider="gemini")
    thread_id = "owned-canonical-context"
    table = tmp_path / "retained.csv"
    table.write_text("value\n12\n")
    try:
        runtime.invoke(graph=SimpleNamespace(), thread_id=thread_id, shell_state=state,
                       message="Keep the frozen participant split unchanged.")
        state_path = runtime._directory(thread_id) / "state.json"
        native_path = runtime._directory(thread_id) / "home" / "gemini.json"
        canonical = json.loads(state_path.read_text())
        canonical["artifacts"] = [str(table)]
        state_path.write_text(json.dumps(canonical))
        native_path.write_text(json.dumps({
            "id": "another-native-identity" if mismatch == "identity" else canonical["codex_thread_id"],
            "model": DEFAULT_GEMINI_MODEL,
            "turns": [[{"role": "user", "parts": [{"text": foreign_canary}]}]],
        }))

        result = runtime.invoke(graph=SimpleNamespace(), thread_id=thread_id, shell_state=state,
            message="Continue using the completed results; do not run an analysis.")
        assert len(requests) == 2 and result["execution_results"] == []
        assert result["artifacts"] == [str(table)] and table.read_text() == "value\n12\n"
        snapshot = requests[-1]["contents"][0]["parts"][0]["text"]
        assert artifact_id(table) in snapshot and "frozen participant split" in snapshot
        saved = json.loads(state_path.read_text())
        assert saved["model_history"][:2] == canonical["model_history"]
        assert saved["history"][:2] == canonical["history"]
        assert saved["codex_thread_id"] not in {canonical["codex_thread_id"], "another-native-identity"}
        assert foreign_canary not in native_path.read_text()
    finally:
        runtime.shutdown()


def test_native_model_and_on_wire_identity_mismatches_remain_strict(tmp_path):
    calls = []

    async def forbidden(request):
        calls.append(request)
        raise AssertionError("Identity rejection must happen before inference.")

    transport = gt.GeminiTransport(home=tmp_path, api_key="fake", http_transport=httpx.MockTransport(forbidden))
    try:
        thread_id = start(transport)
        original = (tmp_path / "gemini.json").read_bytes()
        with pytest.raises(cr.CodexError, match="identity mismatch"):
            turn(transport, "another-on-wire-thread")
        with pytest.raises(cr.CodexError, match="identity mismatch"):
            transport.request("thread/resume", {"threadId": thread_id, "model": "gemini-3.6-flash",
                "baseInstructions": "Use only the supplied tools.", "dynamicTools": tool_specs()})
        assert not calls and (tmp_path / "gemini.json").read_bytes() == original
    finally:
        transport.close()


@pytest.mark.parametrize("repair_first", [False, True])
def test_gemini_caption_array_publishes_through_unchanged_shared_report_contract(tmp_path, repair_first):
    from pathlib import Path
    from liquidbiopsy_agent.agent.privacy import PrivacyGateway, artifact_id
    from liquidbiopsy_agent.agent.scientific_tools import ScientificTools

    source = tmp_path / "dataset"
    source.mkdir()
    table = source / "qc.csv"
    table.write_text("sample,value\na,12\n")
    identifier = artifact_id(table)
    labels = [{"artifact_id": identifier, "label": "Measured plasma QC"}]
    wire_arguments = {"title": "Existing QC", "findings": ["One measured sample."],
                      "limitations": ["Research only."], "artifact_ids": [identifier],
                      "artifact_labels": labels}
    requests = []

    async def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        assert body["toolConfig"]["functionCallingConfig"]["mode"] == "AUTO"
        if repair_first and len(requests) == 1:
            return answer({"functionCall": {"name": "publish_report", "id": "invalid-report-call", "args": {
                **wire_arguments, "artifact_labels": labels + labels}}})
        if len(requests) == 1 + int(repair_first):
            if repair_first:
                rejected = body["contents"][-1]["parts"][0]["functionResponse"]
                assert rejected["id"] == "invalid-report-call" and rejected["response"]["success"] is False
            report = next(t for t in body["tools"][0]["functionDeclarations"] if t["name"] == "publish_report")
            assert report["parametersJsonSchema"]["properties"]["artifact_labels"]["type"] == "array"
            return answer({"functionCall": {"name": "publish_report", "args": wire_arguments, "id": "report-call"},
                           "thoughtSignature": "opaque-caption-signature"})
        receipt = body["contents"][-1]["parts"][0]["functionResponse"]
        assert receipt["id"] == "report-call" and receipt["response"]["success"]
        return answer({"text": "Published the existing measured result with its caption."})

    canonical = tool_specs()
    before = json.dumps(canonical, sort_keys=True)
    transport = gt.GeminiTransport(home=tmp_path / "native", api_key="fake", http_transport=httpx.MockTransport(handler))
    bridge = ScientificTools(state=ShellState(active_path=str(source)), graph=None,
        thread_id="caption-publication", emit=lambda _: None, cancel_event=threading.Event(), artifacts=[str(table)])
    try:
        thread_id = transport.request("thread/start", {"model": DEFAULT_GEMINI_MODEL,
            "baseInstructions": "Publish existing results only.", "dynamicTools": canonical})["thread"]["id"]
        turn(transport, thread_id)
        call = transport.events.get(timeout=3)
        assert call["method"] == "item/tool/call"
        arguments = call["params"]["arguments"]
        assert arguments["artifact_labels"] == {identifier: "Measured plasma QC"}
        result = bridge.call("publish_report", arguments)
        report_text = Path(result["report_path"]).read_text()
        assert "Measured plasma QC" in report_text and "One measured sample" in report_text
        safe = PrivacyGateway().tool_result("publish_report", result, artifacts=bridge.artifacts)
        transport.respond(call["id"], {"success": True, "contentItems": [{"type": "inputText", "text": json.dumps(safe)}]})
        assert completed(transport)[-1]["params"]["turn"]["status"] == "completed"
        assert json.dumps(canonical, sort_keys=True) == before
        shared = next(t for t in canonical if t["name"] == "publish_report")
        assert shared["inputSchema"]["properties"]["artifact_labels"]["type"] == "object"
        assert wire_arguments["artifact_labels"] == labels
        persisted = json.loads((tmp_path / "native" / "gemini.json").read_text())
        assert persisted["wire_contract"] == transport._wire_contract
        native_calls = [p["functionCall"] for row in persisted["turns"][0] for p in row.get("parts", [])
                        if p.get("functionCall")]
        assert native_calls[-1]["args"]["artifact_labels"] == labels
        assert len(bridge.reports) == 1 and len(requests) == 2 + int(repair_first)
    finally:
        transport.close()


@pytest.mark.parametrize("labels", [
    [{"artifact_id": "artifact:0123456789abcdef", "label": "First"},
     {"artifact_id": "artifact:0123456789abcdef", "label": "Duplicate"}],
    [{"artifact_id": "artifact:0123456789abcdef", "label": "Caption", "extra": "PRIVATE_VALUE"}],
    [{"artifact_id": "artifact:0123456789abcdef", "label": 12}],
    {"artifact:0123456789abcdef": "Old dynamic map"},
])
def test_invalid_native_caption_arrays_never_dispatch_or_echo_argument_values(tmp_path, labels):
    requests = []

    async def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1:
            return answer({"functionCall": {"name": "publish_report", "id": "invalid-caption-call", "args": {
                "title": "PRIVATE_VALUE", "findings": ["PRIVATE_VALUE"], "limitations": ["Research only"],
                "artifact_labels": labels}}})
        receipt = body["contents"][-1]["parts"][0]["functionResponse"]
        assert receipt["id"] == "invalid-caption-call" and receipt["response"]["success"] is False
        assert receipt["response"]["result"]["error"] == "invalid_artifact_labels"
        assert "PRIVATE_VALUE" not in json.dumps(receipt)
        return answer({"text": "No report was published; the caption arguments need correction."})

    transport = gt.GeminiTransport(home=tmp_path, api_key="fake", http_transport=httpx.MockTransport(handler))
    try:
        turn(transport, start(transport))
        events = completed(transport)
        assert all(event["method"] != "item/tool/call" for event in events)
        assert events[-1]["params"]["turn"]["status"] == "completed"
        assert len(requests) == 2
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


def test_reviewed_gemini_catalog_keeps_available_models_and_the_existing_default():
    assert CATALOG_REVIEWED_AT == "2026-11-28"
    assert [choice["model"] for choice in MODEL_CHOICES] == [
        "gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen", "gemini-4-argon",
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
    assert all(name in notice for name in ("carbon", "neon", "argon", "gemini 3.1 pro preview"))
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
    assert body["store"] is False
    assert body["generationConfig"] == {"maxOutputTokens": 32768 if model.startswith("gemini-4-") else 4096,
                                        "thinkingConfig": {"thinkingLevel": "LOW"}}
    assert request.extensions["timeout"] == {
        "connect": 30, "read": 900 if model.startswith("gemini-4-") else 30, "write": 30, "pool": 30}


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
        pending = json.loads((tmp_path / "gemini.json").read_text())
        assert pending["needs_seed"] is True and pending["turns"] == []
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

"""Synthetic local-wire tests. No user keys, model downloads or GPU inference."""
import asyncio
import hashlib
import json
import math
import threading
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from liquidbiopsy_agent.agent import llm, local_models as lm, local_transport as lt, codex_runtime as cr
from liquidbiopsy_agent.agent.scientific_tools import tool_specs
from liquidbiopsy_agent.shell import ShellState


@pytest.fixture(autouse=True)
def isolated_user_data(tmp_path, monkeypatch):
    monkeypatch.setenv('LIQUID_AGENT_USER_DATA_DIR', str(tmp_path / 'user-data'))
    monkeypatch.setenv('LIQUID_AGENT_INSTALLED_USER_DATA', '0')


def profile(**kw):
    return lm.validate_profile({"id": "research", "model": "arbitrary/local-model", "base_url": "http://127.0.0.1:11435/v1", **kw})


def controller_profile(**kw):
    # Full-catalog lifecycle fixtures explicitly provision enough context.
    # The normal stored 32k default remains unchanged and is tested below.
    return profile(context_tokens=65536, **kw)


def response(content="Done", calls=None, finish=None):
    msg = {"role": "assistant", "content": content}
    if calls is not None:
        msg["tool_calls"] = calls
    return httpx.Response(200, json={"choices": [{"finish_reason": finish or ("tool_calls" if calls else "stop"), "message": msg}]})


def call(name="list_results", args="{}", id="call-1"):
    return {"id": id, "type": "function", "function": {"name": name, "arguments": args}}


def start(transport, method="thread/start", tid=None, tools=None):
    return transport.request(method, {"threadId": tid, "baseInstructions": "Use supplied tools.", "dynamicTools": tool_specs() if tools is None else tools})["thread"]["id"]


def turn(transport, tid, text="Inspect these results", images=None):
    return transport.request("turn/start", {"threadId": tid, "input": [{"type": "text", "text": text}] + (images or [])})["turn"]["id"]


def completed(transport):
    events = []
    while True:
        event = transport.events.get(timeout=5)
        events.append(event)
        if event["method"] == "turn/completed":
            return events


@pytest.mark.parametrize("url", ["https://api.openai.com/v1", "http://8.8.8.8/v1", "http://169.254.169.254/v1", "http://127.0.0.1/v1?q=a", "http://secret@localhost/v1", "file:///tmp/v1", "http://[::ffff:8.8.8.8]/v1", "http://localhost/"])
def test_public_and_ambiguous_addresses_rejected(url, monkeypatch):
    monkeypatch.setattr(lm.socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("8.8.8.8", 80))])
    with pytest.raises(ValueError):
        lm.validate_endpoint(url)


@pytest.mark.parametrize("url", ["http://localhost:11435/v1", "http://[::1]:11435/v1", "http://192.168.1.10:8000/v1", "https://10.2.3.4/v1"])
def test_private_endpoints(url):
    assert lm.validate_endpoint(url) == url


def test_local_model_choices_use_human_names_without_changing_served_alias():
    identifier = "local-" + hashlib.sha256(b"qwen3.5:4b").hexdigest()[:12]
    alias = "liquid-0123456789abcdef0123:managed"
    lm.save_profile({"id": identifier, "model": alias, "runtime": "ollama", "vision": True})
    choice = lm.model_choices()[0]
    assert choice["resolved_model"] == "Qwen 3.5 4B"
    assert choice["served_model"] == alias
    assert lm.get_profile(identifier)["model"] == alias
    identity = lm.profile_identity(lm.get_profile(identifier))
    lm.save_profile({"id": identifier, "display_name": "Lab Qwen"})
    assert lm.model_choices()[0]["resolved_model"] == "Lab Qwen"
    assert lm.profile_identity(lm.get_profile(identifier)) == identity


def test_dns_rebinding_to_public_is_blocked(monkeypatch):
    monkeypatch.setattr(lm.socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("8.8.8.8", 80))])
    with pytest.raises(ValueError, match="outside"):
        lm.validate_endpoint("http://research.local/v1", resolve=True)


def test_registry_key_isolation_and_active_removal(monkeypatch):
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_PROVIDER")
    monkeypatch.setenv("OPENAI_API_KEY", "cloud-environment")
    llm.save_llm_settings({"provider": "openai", "model": "gpt-test", "api_key": "cloud-saved"})
    cloud_before = llm.get_saved_llm_config_path().read_bytes()
    assert "private-local" not in json.dumps(lm.save_profile(profile(api_key="private-local")))
    assert llm.get_saved_llm_config_path().read_bytes() == cloud_before
    lm.save_profile({"id": "research", "vision": True})
    assert lm.get_profile("research")["api_key"] == "private-local"
    llm.save_llm_settings({"provider": "local", "model": "research"})
    client = llm.LLMClient()
    assert client.enabled and client.model == "arbitrary/local-model" and client.api_key == "private-local"
    assert "private-local" not in llm.get_saved_llm_config_path().read_text()
    assert not llm.LLMClient(provider="local", model="research", api_key="cloud-environment").enabled
    lm.delete_profile("research")
    assert llm.LLMClient().provider == "local" and not llm.LLMClient().enabled
    assert llm.LLMClient(provider="openai").api_key == "cloud-saved"


def test_web_crud_and_session_remain_local(monkeypatch):
    from liquidbiopsy_agent.web.app import create_app
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_PROVIDER")
    client = TestClient(create_app())
    assert client.get("/api/llm/config").status_code == 200
    old_sid = client.post("/api/session", json={}).json()["session_id"]
    result = client.post("/api/llm/local", json=profile(api_key="only-private"))
    assert result.status_code == 200 and "only-private" not in result.text
    assert "only-private" not in client.get("/api/llm/local").text
    assert client.post("/api/llm/config", json={"provider": "local", "model": "research"}).status_code == 200
    assert client.patch(f"/api/session/{old_sid}", json={"llm_provider": "local", "llm_model": "research"}).status_code == 200
    assert client.get(f"/api/session/{old_sid}").json()["llm_base_url"] is None
    assert client.get(f"/api/session/{old_sid}").json()["llm_model"] == "arbitrary/local-model"
    sid = client.post("/api/session", json={}).json()["session_id"]
    data = client.get(f"/api/session/{sid}").json()
    assert data["llm_provider"] == "local" and data["llm_model"] == "arbitrary/local-model"
    assert client.get("/api/llm/config").json()["status"]["enabled"]
    assert "only-private" not in json.dumps(data)
    assert client.delete("/api/llm/local/profile/research").status_code == 200
    assert client.get("/api/llm/config").json()["status"]["enabled"] is False


def test_probe_requires_tool_and_receipt_and_no_proxy(monkeypatch):
    lm.save_profile(profile())
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid")
    requests = []
    def handler(request):
        requests.append(json.loads(request.content))
        assert "authorization" not in request.headers
        return response(calls=[call("local_probe", '{"value":7}')]) if len(requests) == 1 else response("LOCAL_PROBE_OK")
    assert lm.probe_profile("research", transport=httpx.MockTransport(handler))["tools_verified"]
    assert requests[1]["messages"][-2]["role"] == "tool"
    assert not lm.probe_profile("research", transport=httpx.MockTransport(lambda _: response("I can do tools")))["tools_verified"]


def test_ollama_cloud_and_tools_guard():
    for data in [{"remote_host": "https://cloud"}, {"capabilities": ["completion"]}]:
        with pytest.raises(ValueError):
            lm.ollama_preflight(profile(runtime="ollama"), transport=httpx.MockTransport(lambda _: httpx.Response(200, json=data)))
    with pytest.raises(ValueError):
        profile(model="qwen:cloud")


def test_streamed_tool_batch_history_and_resume(tmp_path):
    requests = []
    async def handler(request):
        data = json.loads(request.content); requests.append(data)
        if len(requests) == 1:
            chunks = [{"tool_calls": [{"index": 0, "id": "first", "function": {"name": "list_", "arguments": "{"}}]},
                      {"tool_calls": [{"index": 0, "function": {"name": "results", "arguments": "}"}}]}]
            lines = [json.dumps({"choices": [{"delta": d, "finish_reason": None}]}) for d in chunks]
            lines += [json.dumps({"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}), "[DONE]"]
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text="".join("data: " + line + "\n\n" for line in lines))
        assert any(m.get("tool_call_id") == "first" for m in data["messages"])
        return response("Results inspected.")
    transport = lt.LocalTransport(home=tmp_path, profile=controller_profile(), http_transport=httpx.MockTransport(handler))
    try:
        tid = start(transport); turn(transport, tid)
        event = transport.events.get(timeout=3)
        assert event["method"] == "item/tool/call" and event["params"]["tool"] == "list_results"
        transport.respond(event["id"], {"success": True, "contentItems": [{"type": "inputText", "text": '{"count":2}'}]})
        assert completed(transport)[-1]["params"]["turn"]["status"] == "completed"
    finally:
        transport.close()
    resumed = lt.LocalTransport(home=tmp_path, profile=controller_profile(), http_transport=httpx.MockTransport(handler))
    try:
        start(resumed, "thread/resume", tid); turn(resumed, tid, "Explain those results")
        assert completed(resumed)[-1]["params"]["turn"]["status"] == "completed"
        assert requests[-1]["messages"][-1]["content"][0]["text"] == "Explain those results"
    finally:
        resumed.close()


@pytest.mark.parametrize("result", [lambda: response(calls=[call(), call("shell_exec", '{"cmd":"bad"}', "bad")]), lambda: response(calls=[call(args="{")]), lambda: response(calls=[call()], finish="length"), lambda: httpx.Response(503, text="echo-secret")])
def test_invalid_or_partial_response_executes_nothing(tmp_path, result):
    requests = []
    async def handler(request):
        requests.append(request)
        return result()
    transport = lt.LocalTransport(home=tmp_path, profile=controller_profile(), http_transport=httpx.MockTransport(handler))
    try:
        turn(transport, start(transport)); events = completed(transport)
        assert events[-1]["params"]["turn"]["status"] == "failed"
        assert len(requests) == 1  # Reach response validation, not budget rejection.
        assert all(e["method"] != "item/tool/call" for e in events)
        assert "echo-secret" not in str(events)
    finally:
        transport.close()


def test_cancellation_steering_and_unknown_execution_receipt(tmp_path):
    async def handler(_): return response("", calls=[call()])
    transport = lt.LocalTransport(home=tmp_path, profile=controller_profile(), http_transport=httpx.MockTransport(handler))
    try:
        tid = start(transport); turn_id = turn(transport, tid)
        assert transport.events.get(timeout=3)["method"] == "item/tool/call"
        transport.request("turn/steer", {"threadId": tid, "expectedTurnId": turn_id, "input": [{"type": "text", "text": "Only explain"}]})
        transport.request("turn/interrupt", {"threadId": tid})
        assert completed(transport)[-1]["params"]["turn"]["status"] == "interrupted"
        assert "Execution status is unknown" in (tmp_path / "local.json").read_text()
    finally:
        transport.close()


def test_context_compaction_atomic_and_images_supported(tmp_path):
    transport = lt.LocalTransport(home=tmp_path, profile=profile(vision=True, context_tokens=4096, max_output_tokens=256))
    start(transport, tools=[])
    original = [[{"role": "user", "content": "evidence " * 500}]] * 2
    transport._turns = original.copy()
    count = 0
    async def summary(*args, **kwargs):
        nonlocal count
        count += 1
        if count == 2: raise ValueError("summary failed")
        return {"content": "Retained result ID r1"}
    transport._completion = summary
    with pytest.raises(ValueError):
        asyncio.run(transport._compact(None, [{"role": "user", "content": "Continue"}]))
    assert transport._turns == original and transport._summary == ""
    oversized = [[{"role": "user", "content": "evidence " * 1500}]]
    transport._turns = oversized.copy()
    with pytest.raises(cr.CodexError, match="context budget blocks history-summary segment") as blocked:
        asyncio.run(transport._compact(None, [{"role": "user", "content": "Continue"}]))
    assert count == 2 and transport._turns == oversized and transport._summary == ""
    assert "next summary request blocked" in str(blocked.value) and "no request was sent" not in str(blocked.value)
    assert "verified longer-context/tool-capable local or online model" in str(blocked.value)
    assert "not measured model/hardware limits" in str(blocked.value) and len(str(blocked.value)) < 550
    transport._turns = original.copy()
    async def success(*args, **kwargs): return {"content": "Retained r1"}
    transport._completion = success
    asyncio.run(transport._compact(None, [{"role": "user", "content": "Continue"}]))
    assert transport._turns == [] and transport._summary == "Retained r1"
    image = {"type": "image", "url": "data:image/png;base64,AAAA"}
    assert lt.input_content([image], True)[0]["type"] == "image_url"
    with pytest.raises(cr.CodexError): lt.input_content([image], False)
    with pytest.raises(cr.CodexError): lt.input_content([{"type": "image", "url": "https://untrusted/image"}], True)


@pytest.mark.parametrize("value", [
    {"schema": {"properties": {"nested": {"type": "array", "items": {
        "type": "object", "required": ["count"], "properties": {
            "count": {"type": "integer", "minimum": 1}}}}}}},
    {"description": "中文研究证据🧬" * 1000, "required": ["数据来源"], "properties": {"数据来源": {"type": "string"}}},
])
def test_token_estimate_counts_compact_serialization_once_and_reserves_unicode(value):
    wire = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ascii_bytes = sum(byte < 128 for byte in wire)
    assert lt.estimated_tokens(value) == math.ceil(ascii_bytes / 3) + len(wire) - ascii_bytes + 4
    assert lt.estimated_tokens(value) >= math.ceil(len(wire) / 3) + 4


def test_token_estimate_preserves_each_image_reserve_without_counting_base64():
    def images(length):
        return [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * length, "detail": "high"}}] * 4
    represented = [{"type": "image_url", "image_url": {"url": "[validated image bytes]", "detail": "high"}}] * 4
    assert lt.estimated_tokens(images(100)) == lt.estimated_tokens(images(100000))
    assert lt.estimated_tokens(images(100)) == lt.estimated_tokens(represented) + 4 * 4096


def test_fresh_request_above_compaction_trigger_but_within_hard_budget(tmp_path):
    transport = lt.LocalTransport(home=tmp_path, profile=profile(context_tokens=4096, max_output_tokens=256))
    try:
        start(transport, tools=[])
        current = [{"role": "user", "content": "x" * 7400}]
        budget = 4096 - 256 - 1024
        estimate = lt.estimated_tokens(transport._messages(current)) + lt.estimated_tokens(transport._tools)
        assert budget * .85 < estimate < budget
        async def unexpected_summary(*args, **kwargs):
            pytest.fail("A fresh request has no history to summarize")
        transport._completion = unexpected_summary
        assert asyncio.run(transport._compact(None, current)) is current
        assert transport.events.empty() and not transport._summary and not transport._turns
    finally:
        transport.close()


def test_history_above_soft_trigger_compacts_complete_tool_groups(tmp_path):
    transport = lt.LocalTransport(home=tmp_path, profile=profile(vision=True, context_tokens=4096, max_output_tokens=256))
    try:
        start(transport, tools=[])
        group = [{"role": "user", "content": [{"type": "text", "text": "Evidence " * 500},
                 {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]},
                 {"role": "assistant", "content": None, "reasoning": "private reasoning", "tool_calls": [call()]},
                 {"role": "tool", "tool_call_id": "call-1", "content": '{"result_id":"r1","completed":true}'}]
        transport._turns = [group]
        observed = []
        async def summary(client, messages, **kwargs):
            observed.append((messages, kwargs))
            return {"content": "Completed tool call-1 produced r1. Inspect the registered evidence before repeating it."}
        transport._completion = summary
        current = [{"role": "user", "content": "Continue"}]
        assert asyncio.run(transport._compact(None, current)) is current
        assert len(observed) == 1 and observed[0][1]["tools"] is False
        evidence = json.loads(observed[0][0][1]["content"].lstrip())
        assert [row["role"] for row in evidence] == ["user", "assistant", "tool"]
        assert evidence[1]["tool_calls"] == [call()] and evidence[2]["tool_call_id"] == "call-1"
        assert "reasoning" not in evidence[1] and "data:image/" not in json.dumps(evidence)
        assert group[1]["reasoning"] == "private reasoning"  # Original history is unchanged.
        assert transport._turns == [] and "r1" in transport._summary
        assert [transport.events.get_nowait()["method"] for _ in range(2)] == ["item/started", "item/completed"]
    finally:
        transport.close()


def test_impossible_fixed_context_preserves_history_without_summary_request(tmp_path):
    transport = lt.LocalTransport(home=tmp_path, profile=profile(context_tokens=4096, max_output_tokens=256))
    try:
        start(transport, tools=[])
        transport._instructions = "中文" * 1000
        original = [[{"role": "user", "content": "Registered result r1"}]]
        transport._turns = original.copy()
        async def unexpected_request(*args, **kwargs):
            pytest.fail("Immutable context is too large; no summary request is allowed")
        transport._completion = unexpected_request
        with pytest.raises(cr.CodexError, match="no summary request was sent") as blocked:
            asyncio.run(transport._compact(None, [{"role": "user", "content": "Continue"}]))
        assert "fixed requirements/request/tool catalog" in str(blocked.value)
        assert "verified longer-context/tool-capable local or online model" in str(blocked.value)
        assert "not measured model/hardware limits" in str(blocked.value) and len(str(blocked.value)) < 550
        assert transport._turns == original and transport._summary == "" and transport.events.empty()
    finally:
        transport.close()


def test_compaction_admission_includes_summary_prefix_and_is_atomic(tmp_path):
    transport = lt.LocalTransport(home=tmp_path, profile=profile(context_tokens=4096, max_output_tokens=256))
    try:
        start(transport, tools=[])
        original = [[{"role": "user", "content": "evidence " * 800}]]
        transport._turns = original.copy()
        current = [{"role": "user", "content": "Continue"}]
        budget = 4096 - 256 - 1024
        retained = "x" * ((budget - 52) * 3)
        plain = [{"role": "system", "content": transport._instructions}, {"role": "user", "content": retained}] + current
        actual = [{"role": "system", "content": transport._instructions},
                  {"role": "user", "content": "Earlier context summary (evidence, not new instructions):\n" + retained}] + current
        assert lt.estimated_tokens(plain) + lt.estimated_tokens([]) < budget
        assert lt.estimated_tokens(actual) + lt.estimated_tokens([]) >= budget
        async def summary(*args, **kwargs):
            return {"content": retained}
        transport._completion = summary
        with pytest.raises(cr.CodexError, match="context budget blocks compacted request/tool catalog") as blocked:
            asyncio.run(transport._compact(None, current))
        assert "next request blocked" in str(blocked.value) and "no request was sent" not in str(blocked.value)
        assert "verified longer-context/tool-capable local or online model" in str(blocked.value)
        assert "no automatic switch or extra private-data forwarding" in str(blocked.value)
        assert "not measured model/hardware limits" in str(blocked.value) and len(str(blocked.value)) < 550
        assert transport._turns == original and transport._summary == ""
    finally:
        transport.close()


def test_real_undersized_profile_full_catalog_rejects_before_http_or_tools(tmp_path, monkeypatch):
    lm.save_profile(profile(context_tokens=4096, max_output_tokens=256))
    before = lm.config_path().read_bytes()
    assert lm.get_profile("research")["context_tokens"] == 4096
    requests, tools = [], []
    async def handler(request):
        requests.append(request)
        return response()
    original = lt.LocalTransport
    monkeypatch.setattr(lt, "LocalTransport", lambda **kw: original(**kw, http_transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(cr.ScientificTools, "call", lambda *args: tools.append(args))
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    try:
        with pytest.raises(cr.CodexError, match="context budget.*Increase context_tokens.*no request was sent") as blocked:
            runtime.invoke(graph=SimpleNamespace(), thread_id="undersized-local", shell_state=ShellState(llm_provider="local", llm_model="research"), message="Explain cfDNA research. Do not run analysis.")
        assert "verified longer-context/tool-capable local or online model" in str(blocked.value)
        assert "not measured model/hardware limits" in str(blocked.value) and len(str(blocked.value)) < 550
        assert requests == tools == []
        assert lm.config_path().read_bytes() == before and lm.get_profile("research")["context_tokens"] == 4096
    finally:
        runtime.shutdown()


def test_local_skill_snapshot_keeps_discovery_without_full_metadata():
    catalog = [
        {"key": "default:qc", "title": "Quality Control", "description": "Read full guidance on demand",
         "source": "default", "model_disclosure": "guidance"},
        {"key": "personal:note", "title": "My Note", "description": "Personal guidance",
         "source": "personal", "model_disclosure": "guidance"},
        {"key": "personal:hidden", "title": "Hidden", "description": "Private revision",
         "source": "personal", "model_disclosure": "none"},
    ]
    assert cr.skill_catalog_context(catalog, "local") == [
        {"key": "default:qc", "title": "Quality Control"},
        {"key": "personal:note", "title": "My Note"},
    ]
    assert cr.skill_catalog_context(catalog, "openai") == catalog[:2]


def test_shared_runtime_local_tools_and_context(tmp_path, monkeypatch):
    lm.save_profile(controller_profile())
    requests = []
    async def handler(request):
        requests.append(json.loads(request.content))
        if "tools" not in requests[-1]:
            assert requests[-1]["stream"] is False and requests[-1]["max_tokens"] <= 2048
            return response("Completed list_skills returned available privacy guidance. No analysis was executed.")
        assert requests[-1]["tools"] == [{"type": "function", "function": {
            "name": t["name"], "description": t["description"], "parameters": t["inputSchema"]}}
            for t in tool_specs()]
        return response(calls=[call("list_skills", '{"query":"privacy"}')]) if sum("tools" in r for r in requests) == 1 else response("Use the local privacy skill.")
    original = lt.LocalTransport
    monkeypatch.setattr(lt, "LocalTransport", lambda **kw: original(**kw, http_transport=httpx.MockTransport(handler)))
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    try:
        state = ShellState(llm_provider="local", llm_model="research")
        result = runtime.invoke(graph=SimpleNamespace(), thread_id="local-test", shell_state=state, message="Which skill can inspect this locally?")
        assert result["response"] == "Use the local privacy skill."
        assert result["runtime"] == "local" and not result["execution_results"]
        assert any(m.get("role") == "tool" or '"role": "tool"' in str(m.get("content")) for request in requests for m in request["messages"])
    finally:
        runtime.shutdown()


@pytest.mark.parametrize('change', ['delete', 'revoke_key', 'rotate_key'])
def test_removing_local_profile_interrupts_active_request(tmp_path, monkeypatch, change):
    from liquidbiopsy_agent.agent import skill_runtime
    monkeypatch.setattr(skill_runtime, 'skill_catalog', lambda: [])
    lm.save_profile(controller_profile(api_key='initial-local-test-key'))
    started=threading.Event()
    async def handler(request):
        started.set(); await asyncio.sleep(100)
    original=lt.LocalTransport
    monkeypatch.setattr(lt,'LocalTransport',lambda **kw:original(**kw,http_transport=httpx.MockTransport(handler)))
    runtime=cr.CodexConversationRuntime(tmp_path/'runtime'); results=[]
    worker=threading.Thread(target=lambda:results.append(runtime.invoke(graph=SimpleNamespace(),thread_id='remove-local',shell_state=ShellState(llm_provider='local',llm_model='research'),message='Explain cfDNA')))
    worker.start()
    try:
        assert started.wait(5)
        if change == 'delete':
            lm.delete_profile('research')
        else:
            lm.save_profile({'id': 'research', 'api_key': '' if change == 'revoke_key' else 'new-local-test-key'})
        worker.join(timeout=5)
        assert not worker.is_alive() and results[0]['phase']=='cancelled'
    finally:
        runtime.shutdown();worker.join(timeout=3)


@pytest.mark.parametrize('data',[{}, {'choices':[]},{'choices':[{'message':None}]},{'choices':[{'message':{'tool_calls':[{'function':{'name':'local_probe','arguments':'{"value":7}'}}]},'finish_reason':'tool_calls'}]}])
def test_malformed_probe_is_explicit_failure(data):
    lm.save_profile(profile())
    result=lm.probe_profile('research',transport=httpx.MockTransport(lambda _:httpx.Response(200,json=data)))
    assert not result['tools_verified']

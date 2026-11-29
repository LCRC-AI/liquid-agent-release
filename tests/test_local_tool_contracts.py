"""Actual catalog and local controller protocol; no trained/paid inference."""
import asyncio
from copy import deepcopy
import json
import threading
from types import SimpleNamespace

import httpx
import pytest

from liquidbiopsy_agent.agent import local_models as lm, local_transport as lt, codex_runtime as cr
from liquidbiopsy_agent.agent.local_tool_contracts import DESCRIPTOR_NAME, LocalToolContracts
from liquidbiopsy_agent.agent.scientific_tools import tool_specs
from liquidbiopsy_agent.shell import ShellState


def catalog():
    return [{"type": "function", "function": {
        "name": t["name"], "description": t["description"], "parameters": t["inputSchema"]}} for t in tool_specs()]


NAMES = tuple(t["function"]["name"] for t in catalog() if t["function"]["name"].startswith("configure_"))


def profile(**changes):
    return lm.validate_profile({"id": "contract-test", "model": "synthetic/local-model",
        "base_url": "http://127.0.0.1:11435/v1", **changes})


def call(name, arguments=None, identifier="call-1"):
    return {"id": identifier, "type": "function", "function": {
        "name": name, "arguments": json.dumps(arguments or {})}}


def response(calls=None, text="Synthetic contract review complete."):
    return httpx.Response(200, json={"choices": [{"finish_reason": "tool_calls" if calls else "stop",
        "message": {"role": "assistant", "content": None if calls else text, **({"tool_calls": calls} if calls else {})}}]})


def start(transport, method="thread/start", tid=None, specs=None):
    return transport.request(method, {"threadId": tid, "baseInstructions": cr.INSTRUCTIONS,
        "dynamicTools": tool_specs() if specs is None else specs})["thread"]["id"]


def finish(transport, tid, text="Inspect this research contract only.", respond=False):
    transport.request("turn/start", {"threadId": tid, "input": [{"type": "text", "text": text}]})
    events = []
    while True:
        event = transport.events.get(timeout=5); events.append(event)
        if event["method"] == "item/tool/call" and respond:
            transport.respond(event["id"], {"success": True, "contentItems": [{"type": "inputText", "text": "Synthetic controller receipt; no analysis was performed."}]})
        if event["method"] == "turn/completed":
            return events


def test_staged_catalog_preserves_all_descriptions_and_ordinary_exact_schemas():
    original = catalog(); contracts = LocalToolContracts(original)
    staged = {t["function"]["name"]: t for t in contracts.wire_tools()}
    assert set(staged) == {t["function"]["name"] for t in original} | {DESCRIPTOR_NAME}
    for tool in original:
        name = tool["function"]["name"]
        assert staged[name]["function"]["description"] == tool["function"]["description"]
        if name not in NAMES:
            assert staged[name] == tool
        else:
            assert staged[name]["function"]["parameters"]["additionalProperties"] is False
    descriptor = staged[DESCRIPTOR_NAME]["function"]["parameters"]
    assert descriptor["required"] == ["tool_name"] and descriptor["additionalProperties"] is False
    assert descriptor["properties"]["tool_name"]["enum"] == list(NAMES)
    assert original == catalog()  # No mutation of the authoritative catalog.


@pytest.mark.parametrize("name", NAMES)
def test_each_actual_configure_contract_activates_exactly_and_fits_32k(tmp_path, name):
    requests = []
    expected = next(t for t in catalog() if t["function"]["name"] == name)
    expected_hash = LocalToolContracts(catalog()).schema_sha256(name)

    def check_receipt(receipt):
        assert receipt["result"]["input_schema"] == expected["function"]["parameters"]
        assert receipt["result"]["description"] == expected["function"]["description"]
        assert receipt["result"]["schema_sha256"] == expected_hash
        assert "authorization" in receipt["result"]["scope"]

    def handler(request):
        body = json.loads(request.content); requests.append(body)
        if len(requests) == 1:
            return response([call(DESCRIPTOR_NAME, {"tool_name": name})])
        if "tools" not in body:
            # A larger exact schema may legitimately cross the proactive 85%
            # threshold. Validate the complete receipt before the same-model
            # summary; the active executable schema must still be exact below.
            assert lt.estimated_tokens(body["messages"]) <= 32768 - 2048 - 1024
            previous, _, evidence = body["messages"][-1]["content"].partition("\n")
            if summaries:
                assert previous.startswith("Discovered ")
            group = json.loads(evidence)
            assert group[-2]["tool_calls"] == [call(DESCRIPTOR_NAME, {"tool_name": name})]
            check_receipt(json.loads(group[-1]["content"]))
            return response(text=f"Contract {name} was discovered with schema {expected_hash}; no configuration or analysis was performed.")
        actual = next(t for t in body["tools"] if t["function"]["name"] == name)
        assert actual == expected
        assert lt.estimated_tokens(body["messages"]) + lt.estimated_tokens(body["tools"]) <= 32768 - 2048 - 1024
        if body["messages"][-1]["role"] == "tool":
            check_receipt(json.loads(body["messages"][-1]["content"]))
        else:
            assert name in body["messages"][-2]["content"]
            assert expected_hash in body["messages"][-2]["content"]
            assert body["messages"][-1]["content"].startswith("Continue the current task")
        for tool in body["tools"]:
            key = tool["function"]["name"]
            if key in NAMES and key != name:
                assert tool["function"]["parameters"]["properties"] == {}
        return response()
    configured = profile()
    transport = lt.LocalTransport(home=tmp_path, profile=configured, http_transport=httpx.MockTransport(handler))
    try:
        events = finish(transport, start(transport))
        assert events[-1]["params"]["turn"]["status"] == "completed", events[-1]["params"]["turn"]
        summary_requests = [r for r in requests if "tools" not in r]
        assert len(summary_requests) <= 1 and len(requests) == 2 + len(summary_requests)
        assert not any(e["method"] == "item/tool/call" for e in events)
        assert transport.profile == configured and configured["context_tokens"] == 32768
        saved = json.loads((tmp_path / "local.json").read_text())
        assert saved["tool_contracts"]["active_name"] == name and "input_schema" not in saved["tool_contracts"]
    finally:
        transport.close()


@pytest.mark.parametrize("batch", [
    [call("list_results"), call(NAMES[0], {}, "inactive")],
    [call(DESCRIPTOR_NAME, {"tool_name": NAMES[0]}), call(NAMES[0], {}, "inactive")],
    [call(DESCRIPTOR_NAME, {"tool_name": NAMES[0]}), call("list_results", {}, "ordinary")],
])
def test_inactive_or_mixed_descriptor_batch_has_zero_dispatch(tmp_path, batch):
    requests = []
    def handler(request):
        requests.append(request)
        return response(batch)
    transport = lt.LocalTransport(home=tmp_path, profile=profile(), http_transport=httpx.MockTransport(handler))
    try:
        events = finish(transport, start(transport))
        assert events[-1]["params"]["turn"]["status"] == "failed"
        assert "no partial batch" in events[-1]["params"]["turn"]["error"]
        assert not any(e["method"] == "item/tool/call" for e in events) and len(requests) == 1
        assert transport._contracts.active_name is None
    finally:
        transport.close()


@pytest.mark.parametrize("arguments", [{}, {"tool_name": True}, {"tool_name": "shell_exec"},
    {"tool_name": NAMES[0], "authorized": True}, {"tool_name": NAMES[0], "schema": {"type": "object"}}])
def test_descriptor_rejects_unknown_names_and_extra_permissions(arguments):
    contracts = LocalToolContracts(catalog())
    with pytest.raises(cr.CodexError):
        contracts.validate_batch([call(DESCRIPTOR_NAME, arguments)])
    assert contracts.active_name is None


def test_contract_switch_and_active_dispatch_use_only_latest_exact_schema(tmp_path):
    first, second = NAMES[:2]; requests = []; summaries = []
    def handler(request):
        body = json.loads(request.content)
        if "tools" not in body:
            # Complete discovery/dispatch history can legitimately trigger
            # same-model compaction within this unchanged 32K profile.
            assert lt.estimated_tokens(body["messages"]) <= 32768 - 2048 - 1024
            previous, _, evidence = body["messages"][-1]["content"].partition("\n")
            if summaries:
                assert previous.startswith("Discovered ")
            group = json.loads(evidence)
            calls = {c["id"] for row in group for c in row.get("tool_calls", [])}
            receipts = {row["tool_call_id"] for row in group if row["role"] == "tool"}
            assert calls and calls == receipts
            summaries.append(body)
            return response(text=f"Discovered {first}, then {second}. Latest exact schema is {second}; retained controller receipt. No scientific analysis was performed.")
        requests.append(body)
        assert lt.estimated_tokens(body["messages"]) + lt.estimated_tokens(body["tools"]) <= 32768 - 2048 - 1024
        if len(requests) <= 2:
            return response([call(DESCRIPTOR_NAME, {"tool_name": [first, second][len(requests)-1]}, f"describe-{len(requests)}")])
        assert next(t for t in body["tools"] if t["function"]["name"] == first)["function"]["parameters"]["properties"] == {}
        assert next(t for t in body["tools"] if t["function"]["name"] == second) == next(t for t in catalog() if t["function"]["name"] == second)
        if len(requests) == 3:
            return response([call(second, {"invalid_fixture": "controller must still validate"}, "active-config")])
        return response()
    transport = lt.LocalTransport(home=tmp_path, profile=profile(), http_transport=httpx.MockTransport(handler))
    try:
        events = finish(transport, start(transport), respond=True)
        assert events[-1]["params"]["turn"]["status"] == "completed", events[-1]["params"]["turn"]
        assert len(requests) == 4
        dispatched = [e for e in events if e["method"] == "item/tool/call"]
        assert [e["params"]["tool"] for e in dispatched] == [second]
        assert transport._contracts.active_name == second
        with pytest.raises(cr.CodexError):
            transport._contracts.validate_batch([call(first)])
    finally:
        transport.close()


def _saved_contract(tmp_path):
    transport = lt.LocalTransport(home=tmp_path, profile=profile())
    try:
        tid = start(transport)
        transport._contracts.activate(NAMES[0]); transport._tools = transport._contracts.wire_tools()
        transport._save([{"role": "user", "content": "Retained research evidence, no authorization."}])
        return tid, json.loads((tmp_path / "local.json").read_text())
    finally:
        transport.close()


@pytest.mark.parametrize("field,value", [("thread_id", "foreign"), ("profile", "foreign"),
    ("catalog_sha256", "0"*64), ("schema_sha256", "0"*64), ("active_name", "shell_exec"), ("protocol", "old")])
def test_resume_tampered_activation_becomes_inactive(tmp_path, field, value):
    tid, saved = _saved_contract(tmp_path); saved["tool_contracts"][field] = value
    (tmp_path / "local.json").write_text(json.dumps(saved))
    transport = lt.LocalTransport(home=tmp_path, profile=profile())
    try:
        start(transport, "thread/resume", tid)
        assert transport._contracts.active_name is None
        with pytest.raises(cr.CodexError): transport._contracts.validate_batch([call(NAMES[0])])
    finally:
        transport.close()


def test_resume_rebuilds_exact_schema_and_ignores_arbitrary_saved_schema(tmp_path):
    tid, saved = _saved_contract(tmp_path)
    saved["tool_contracts"]["input_schema"] = {"type": "object", "properties": {"command": {"type": "string"}}}
    saved["tool_contracts"]["resource_grants"] = {"authorized": True}
    saved["tools"] = [{"name": "shell_exec"}]
    (tmp_path / "local.json").write_text(json.dumps(saved))
    transport = lt.LocalTransport(home=tmp_path, profile=profile())
    try:
        start(transport, "thread/resume", tid)
        assert transport._contracts.active_name == NAMES[0]
        assert next(t for t in transport._tools if t["function"]["name"] == NAMES[0]) == next(t for t in catalog() if t["function"]["name"] == NAMES[0])
        assert "shell_exec" not in {t["function"]["name"] for t in transport._tools}
    finally:
        transport.close()


def test_catalog_change_invalidates_activation_without_losing_history(tmp_path):
    tid, _ = _saved_contract(tmp_path); changed = deepcopy(tool_specs()); changed[0]["description"] += " Updated authoritative constraints."
    transport = lt.LocalTransport(home=tmp_path, profile=profile())
    try:
        start(transport, "thread/resume", tid, changed)
        assert transport._contracts.active_name is None
        assert transport._turns[0][0]["content"] == "Retained research evidence, no authorization."
    finally:
        transport.close()


def test_cancellation_before_descriptor_commit_does_not_activate(tmp_path):
    transport = lt.LocalTransport(home=tmp_path, profile=profile(), http_transport=httpx.MockTransport(
        lambda request: response([call(DESCRIPTOR_NAME, {"tool_name": NAMES[0]})])))
    try:
        tid = start(transport); original = transport._contracts.describe
        def describe(arguments):
            result = original(arguments); transport._cancel.set(); return result
        transport._contracts.describe = describe
        events = finish(transport, tid)
        assert events[-1]["params"]["turn"]["status"] == "interrupted"
        assert transport._contracts.active_name is None
        assert not any(e["method"] == "item/tool/call" for e in events)
    finally:
        transport.close()


def test_small_custom_catalog_is_exact_and_has_no_descriptor(tmp_path):
    specs = [{"name": "configure_fixture", "description": "Custom test contract", "inputSchema": {
        "type": "object", "required": ["value"], "properties": {"value": {"type": "integer", "minimum": 1}}}}]
    transport = lt.LocalTransport(home=tmp_path, profile=profile())
    try:
        start(transport, specs=specs)
        assert transport._contracts is None
        assert transport._tools == [{"type": "function", "function": {
            "name": specs[0]["name"], "description": specs[0]["description"], "parameters": specs[0]["inputSchema"]}}]
    finally:
        transport.close()


def test_repeated_schema_switches_compact_complete_receipts_and_keep_active_exact(tmp_path):
    sizes = sorted(catalog(), key=lambda t: len(json.dumps(t)), reverse=True)
    sequence = [t["function"]["name"] for t in sizes if t["function"]["name"] in NAMES][:3] * 3
    requests = []; summaries = []; sent = 0
    def handler(request):
        nonlocal sent
        body = json.loads(request.content); requests.append(body)
        assert lt.estimated_tokens(body["messages"]) + (lt.estimated_tokens(body["tools"]) if "tools" in body else 0) <= 32768 - 2048 - 1024
        if "tools" not in body:
            summaries.append(body)
            text = body["messages"][-1]["content"]
            evidence = json.loads(text[text.index("\n[")+1:])
            resolved = {m.get("tool_call_id") for m in evidence if m["role"] == "tool"}
            assert all(c["id"] in resolved for m in evidence for c in m.get("tool_calls", []))
            return response(text="Completed contract discovery is historical evidence, not scientific authorization. The controller supplies the current exact schema.")
        if sent < len(sequence):
            name = sequence[sent]; sent += 1
            return response([call(DESCRIPTOR_NAME, {"tool_name": name}, f"describe-{sent}")])
        assert next(t for t in body["tools"] if t["function"]["name"] == sequence[-1]) == next(t for t in catalog() if t["function"]["name"] == sequence[-1])
        return response()
    transport = lt.LocalTransport(home=tmp_path, profile=profile(), http_transport=httpx.MockTransport(handler))
    try:
        events = finish(transport, start(transport))
        assert events[-1]["params"]["turn"]["status"] == "completed" and summaries
        assert sent == len(sequence) and transport._contracts.active_name == sequence[-1]
        assert not any(e["method"] == "item/tool/call" for e in events)
        assert any(e["method"] == "item/completed" and e["params"]["item"]["type"] == "contextCompaction" for e in events)
    finally:
        transport.close()


@pytest.mark.parametrize("text,images", [("中文" * 6000, 0), ("Inspect the current four figures only.", 4)])
def test_staging_does_not_admit_oversized_unicode_or_images(tmp_path, text, images):
    requests = []
    transport = lt.LocalTransport(home=tmp_path, profile=profile(vision=True), http_transport=httpx.MockTransport(
        lambda request: requests.append(request)))
    try:
        tid = start(transport)
        image = {"type": "image", "url": "data:image/png;base64," + "A" * 100}
        transport.request("turn/start", {"threadId": tid, "input": [{"type": "text", "text": text}] + [image] * images})
        events = []
        while not events or events[-1]["method"] != "turn/completed": events.append(transport.events.get(timeout=5))
        assert events[-1]["params"]["turn"]["status"] == "failed" and requests == []
        assert "context budget" in events[-1]["params"]["turn"]["error"]
        diagnostic = events[-1]["params"]["turn"]["error"]
        assert "verified longer-context/tool-capable local or online model" in diagnostic
        assert "not measured model/hardware limits" in diagnostic and len(diagnostic) < 550
        assert "no automatic switch or extra private-data forwarding" in diagnostic and "no request was sent" in diagnostic
        assert not any(e["method"] == "item/tool/call" for e in events) and transport._contracts.active_name is None
    finally:
        transport.close()


def test_actual_default_32k_shared_runtime_ordinary_chat_has_unchanged_profile(tmp_path, monkeypatch):
    lm.save_profile(profile()); before = lm.config_path().read_bytes(); requests = []
    def handler(request):
        body = json.loads(request.content); requests.append(body)
        assert len(body["tools"]) == len(tool_specs()) + 1
        assert lt.estimated_tokens(body["messages"]) + lt.estimated_tokens(body["tools"]) <= 32768 - 2048 - 1024
        return response(text="Synthetic local cfDNA explanation; no analysis performed.")
    original = lt.LocalTransport
    monkeypatch.setattr(lt, "LocalTransport", lambda **kw: original(**kw, http_transport=httpx.MockTransport(handler)))
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    try:
        result = runtime.invoke(graph=SimpleNamespace(), thread_id="actual-32k", shell_state=ShellState(llm_provider="local", llm_model="contract-test"), message="Explain cfDNA research. Do not run analysis.")
        assert result["runtime"] == "local" and result["response"].startswith("Synthetic local")
        assert not result["execution_results"] and len(requests) == 1
        assert lm.config_path().read_bytes() == before and lm.get_profile("contract-test")["context_tokens"] == 32768
    finally:
        runtime.shutdown()


@pytest.mark.parametrize("name", NAMES)
def test_actual_32k_active_schema_still_requires_real_controller_validation(tmp_path, monkeypatch, name):
    lm.save_profile(profile()); before = lm.config_path().read_bytes()
    requests = []; completions = []; summaries = []; attempted = []; events = []
    rejected_receipts = {}; controller_validation_errors = []
    expected = next(t for t in catalog() if t["function"]["name"] == name)

    def verify_rejection(receipt):
        assert receipt["success"] is False
        rejected = json.loads(receipt["result"])
        assert rejected["error"] == "ValidationError" and "accepted_argument_names" in rejected
        assert "not_an_allowed_argument" not in receipt["result"]
        if "invalid-config" in rejected_receipts:
            assert rejected_receipts["invalid-config"] == receipt
        rejected_receipts["invalid-config"] = receipt

    def handler(request):
        body = json.loads(request.content); requests.append(body)
        assert lt.estimated_tokens(body["messages"]) + (lt.estimated_tokens(body["tools"]) if "tools" in body else 0) <= 32768 - 2048 - 1024
        if "tools" not in body:
            summaries.append(body)
            text = body["messages"][-1]["content"]
            evidence = json.loads(text[text.index("\n[") + 1:])
            tool_rows = {row["tool_call_id"]: row for row in evidence if row["role"] == "tool"}
            assert all(call["id"] in tool_rows for row in evidence for call in row.get("tool_calls", []))
            for row in tool_rows.values():
                receipt = json.loads(row["content"])
                if row["tool_call_id"] == "call-1":
                    assert receipt["result"]["input_schema"] == expected["function"]["parameters"]
                    assert receipt["result"]["description"] == expected["function"]["description"]
                elif row["tool_call_id"] == "invalid-config":
                    verify_rejection(receipt)
            return response(text=("The exact configure contract was discovered; discovery grants no scientific permission. "
                + ("Strict controller validation rejected the invalid input. " if rejected_receipts else "Configuration has not been attempted. ")
                + "No study was configured or analysis executed. Continue the requested contract review only."))
        completions.append(body)
        if len(completions) == 1:
            return response([call(DESCRIPTOR_NAME, {"tool_name": name})])
        assert next(t for t in body["tools"] if t["function"]["name"] == name) == expected
        if len(completions) == 2:
            return response([call(name, {"not_an_allowed_argument": True}, "invalid-config")])
        assert len(completions) == 3
        if body["messages"][-1]["role"] == "tool":
            verify_rejection(json.loads(body["messages"][-1]["content"]))
        assert rejected_receipts
        return response(text="Contract discovered; invalid input was rejected and no study was configured.")
    original = lt.LocalTransport; actual_call = cr.ScientificTools.call
    monkeypatch.setattr(lt, "LocalTransport", lambda **kw: original(**kw, http_transport=httpx.MockTransport(handler)))
    def observe_call(self, tool, arguments):
        attempted.append(tool)
        from pydantic import ValidationError
        try:
            return actual_call(self, tool, arguments)
        except ValidationError as error:
            controller_validation_errors.append(type(error))
            raise
    monkeypatch.setattr(cr.ScientificTools, "call", observe_call)
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    try:
        result = runtime.invoke(graph=SimpleNamespace(), thread_id="strict-32k", shell_state=ShellState(llm_provider="local", llm_model="contract-test"), message="Inspect the tool contract only. Do not configure or execute analysis.", emit=events.append)
        assert result["runtime"] == "local" and len(completions) == 3 and attempted == [name]
        assert len(requests) == len(completions) + len(summaries)
        assert len(controller_validation_errors) == 1 and set(rejected_receipts) == {"invalid-config"}
        assert bool(summaries) == any(e.get("stage") == "context_compacted" for e in events)
        assert not result["execution_results"] and not result["artifacts"]
        assert any(e.get("kind") == "local_tool_error" and e.get("tool") == name for e in events)
        assert not list(tmp_path.rglob("*.method.json")) and not list(tmp_path.rglob(".complete"))
        assert lm.config_path().read_bytes() == before
    finally:
        runtime.shutdown()


@pytest.mark.parametrize("change", ["delete", "revoke_key", "rotate_key"])
def test_staged_32k_credential_change_interrupts_actual_request(tmp_path, monkeypatch, change):
    lm.save_profile(profile(api_key="synthetic-initial-key")); started = threading.Event(); results = []; failures = []
    async def handler(request):
        body = json.loads(request.content)
        assert any(t["function"]["name"] == DESCRIPTOR_NAME for t in body["tools"])
        started.set(); await asyncio.sleep(100)
    original = lt.LocalTransport
    monkeypatch.setattr(lt, "LocalTransport", lambda **kw: original(**kw, http_transport=httpx.MockTransport(handler)))
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    def invoke():
        try:
            results.append(runtime.invoke(graph=SimpleNamespace(), thread_id="staged-credential", shell_state=ShellState(llm_provider="local", llm_model="contract-test"), message="Explain cfRNA. Do not run analysis."))
        except Exception as exc: failures.append(type(exc).__name__)
    worker = threading.Thread(target=invoke); worker.start()
    try:
        assert started.wait(5)
        if change == "delete": lm.delete_profile("contract-test")
        else: lm.save_profile({"id": "contract-test", "api_key": "" if change == "revoke_key" else "synthetic-new-key"})
        worker.join(timeout=5)
        assert not worker.is_alive() and failures == [] and results[0]["phase"] == "cancelled"
    finally:
        runtime.shutdown(); worker.join(timeout=3)


@pytest.mark.parametrize("change", ["delete", "revoke_key", "rotate_key"])
def test_credential_change_after_activation_stops_next_inference_and_persists_no_grant(tmp_path, monkeypatch, change):
    lm.save_profile(profile(api_key="synthetic-initial-key")); started = threading.Event(); results = []; failures = []; requests = []
    selected = NAMES[0]
    expected = next(t for t in catalog() if t["function"]["name"] == selected)
    schema_hash = LocalToolContracts(catalog()).schema_sha256(selected)
    completions = []; summaries = []
    async def handler(request):
        body = json.loads(request.content); requests.append(body)
        if "tools" not in body:
            # The expanded real catalog may legitimately trigger same-model
            # compaction after contract activation. Preserve the full discovery
            # receipt before testing revocation during the next tool inference.
            summaries.append(body)
            assert len(summaries) == 1
            assert lt.estimated_tokens(body["messages"]) <= 32768 - 2048 - 1024
            previous, _, evidence = body["messages"][-1]["content"].partition("\n")
            if summaries:
                assert previous.startswith("Discovered ")
            group = json.loads(evidence)
            assert group[-2]["tool_calls"] == [call(DESCRIPTOR_NAME, {"tool_name": selected})]
            receipt = json.loads(group[-1]["content"])
            assert receipt["result"]["input_schema"] == expected["function"]["parameters"]
            assert receipt["result"]["schema_sha256"] == schema_hash
            return response(text=f"Contract {selected} with schema {schema_hash} was discovered only. No scientific operation was authorized or executed; the next call must use the current exact contract.")
        completions.append(body)
        if len(completions) == 1:
            return response([call(DESCRIPTOR_NAME, {"tool_name": selected})])
        assert len(completions) == 2
        assert next(t for t in body["tools"] if t["function"]["name"] == selected) == expected
        assert lt.estimated_tokens(body["messages"]) + lt.estimated_tokens(body["tools"]) <= 32768 - 2048 - 1024
        started.set(); await asyncio.sleep(100)
    original = lt.LocalTransport
    monkeypatch.setattr(lt, "LocalTransport", lambda **kw: original(**kw, http_transport=httpx.MockTransport(handler)))
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    def invoke():
        try:
            results.append(runtime.invoke(graph=SimpleNamespace(), thread_id="active-credential", shell_state=ShellState(llm_provider="local", llm_model="contract-test"), message="Describe the scientific contract only. Do not configure or execute it."))
        except Exception as exc: failures.append(type(exc).__name__)
    worker = threading.Thread(target=invoke); worker.start()
    try:
        assert started.wait(5), {
            "requests": [{"has_tools": "tools" in body, "message_count": len(body.get("messages", []))} for body in requests],
            "failures": failures,
            "result_phases": [result.get("phase") for result in results],
        }
        if change == "delete": lm.delete_profile("contract-test")
        else: lm.save_profile({"id": "contract-test", "api_key": "" if change == "revoke_key" else "synthetic-new-key"})
        worker.join(timeout=5)
        assert not worker.is_alive() and failures == [] and results[0]["phase"] == "cancelled"
        assert len(completions) == 2 and len(requests) == 2 + len(summaries) and not results[0]["execution_results"]
        saved_path = next((tmp_path / "runtime").rglob("local.json"))
        saved = json.loads(saved_path.read_text())
        assert saved["tool_contracts"]["active_name"] == selected
        assert set(saved["tool_contracts"]) == {"protocol", "thread_id", "profile", "catalog_sha256", "active_name", "schema_sha256"}
        assert "synthetic-initial-key" not in saved_path.read_text() and "synthetic-new-key" not in saved_path.read_text()
        assert not list(tmp_path.rglob("*.method.json"))
    finally:
        runtime.shutdown(); worker.join(timeout=3)

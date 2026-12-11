"""Synthetic preset acceptance: no model weights, public endpoints or inference GPU.

These tests certify the private OpenAI wire contract and registration lifecycle,
not any model's actual scientific, image-understanding or hardware performance.
"""
from __future__ import annotations

import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from liquidbiopsy_agent import hf_local, local_model_catalog as catalog, local_setup
from liquidbiopsy_agent.agent import llm, local_models as lm, local_transport as lt
from liquidbiopsy_agent.local_model_downloads import LocalModelDownloadManager


PRESETS = catalog.connection_presets()
IMAGE = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jP1sAAAAASUVORK5CYII="
)


@pytest.fixture(autouse=True)
def isolated_presets(monkeypatch):
    monkeypatch.setenv("LIQUID_AGENT_LOCAL_MODEL_TEST_MODE", "1")
    monkeypatch.setenv("LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR", "1")
    monkeypatch.delenv("LIQUIDBIOPSY_LLM_PROVIDER", raising=False)


def reply(content="LOCAL_PROBE_OK", calls=None, finish=None):
    message = {"role": "assistant", "content": content}
    if calls is not None:
        message["tool_calls"] = calls
    return httpx.Response(200, json={"choices": [{
        "message": message, "finish_reason": finish or ("tool_calls" if calls else "stop"),
    }]})


def function_call(name="local_probe", arguments='{"value":7}', identifier="probe-1"):
    return {"id": identifier, "type": "function", "function": {
        "name": name, "arguments": arguments,
    }}


def probe_server(seen):
    def handle(request):
        assert request.url.host == "127.0.0.1"
        assert request.url.path == "/v1/chat/completions"
        body = json.loads(request.content)
        seen.append(body)
        if any(message.get("role") == "tool" for message in body["messages"]):
            receipt = next(message for message in body["messages"] if message.get("role") == "tool")
            assert receipt["tool_call_id"] == "probe-1"
            assert json.loads(receipt["content"])["receipt"] == "LOCAL_PROBE_OK"
            assert "tools" not in body
            return reply()
        assert body["tools"][0]["function"]["name"] == "local_probe"
        return reply(None, [function_call()])
    return httpx.MockTransport(handle)


def next_event(transport, method):
    while True:
        event = transport.events.get(timeout=5)
        if event["method"] == method:
            return event
        if event["method"] == "turn/completed":
            pytest.fail(f"Turn ended before {method}: {event}")


def test_catalog_keeps_existing_installations_and_sorts_full_parameter_sizes():
    manager = LocalModelDownloadManager(test_mode=True)
    try:
        rows = manager.catalog()["models"]
        october = {preset["id"] for preset in PRESETS if preset["reviewed_on"] == "2026-10-10"}
        assert october == {
            "local-gemma4-e2b", "local-gemma4-e4b", "local-gemma4-12b", "local-gemma4-26b-a4b",
            "local-gemma4-31b", "local-qwen36-35b-a3b", "local-nemotron3-nano-omni",
        }
        assert len(rows) == len(PRESETS) + 4
        assert len({row["id"] for row in rows}) == len(rows)
        sizes = [row["parameters_b"] for row in rows]
        assert sizes == sorted(sizes)
        assert {row["model"] for row in rows if row["id"] not in {p["id"] for p in PRESETS}} == {
            "qwen3.5:4b", "qwen3.5:9b", "qwen3.8:27b", local_setup.MUSE_MODEL,
        }
        for preset in PRESETS:
            row = next(row for row in rows if row["id"] == preset["id"])
            assert row["status"] == "not_installed" and not row["installed"]
            assert row["setup_mode"] == "install"
            assert row["parameters_b"] == preset["parameters_b"]
            assert row["vision"] is True
        omni = catalog.connection_preset("local-nemotron3-nano-omni")
        assert omni["model"] == "nemotron3:33b-q4_K_M"
        assert "Nemotron-3-Nano-Omni" in omni["hf_model"]
    finally:
        manager.shutdown()


@pytest.mark.parametrize("preset", PRESETS, ids=lambda preset: preset["id"])
def test_cli_hf_and_exact_tag_plans_share_the_reviewed_web_model(preset):
    routed, = hf_local.route_specs([preset["hf_model"]])
    assert routed["requested_hf_model"] == preset["hf_model"]
    for requested in (routed, preset["model"]):
        spec = local_setup.model_spec(requested)
        assert spec["id"] == preset["id"] and spec["model"] == preset["model"]
        assert spec["context_tokens"] == preset["estimate_context_tokens"]
        assert local_setup.display_name(spec["model"]) == preset["display_name"]
        assert local_setup.generation_settings(spec)["request_options"] == preset["ollama_request_options"]
        assert spec["vision"] and spec["working_gib"] > spec["weights_gib"] > 0
        if spec["min_ollama_version"]:
            local_setup.verify_server_version(local_setup.RUNTIME_VERSION, minimum=spec["min_ollama_version"])


def test_explicit_cli_sampling_settings_survive_reviewed_tag_lookup():
    model = "mimo-v2.6:9b-q4_K_M"
    row = local_setup.model_spec({"model": model, "request_options": {"temperature": 0.25}})
    assert local_setup.generation_settings(row)["request_options"] == {"temperature": 0.25}
    with pytest.raises(ValueError, match="request options"):
        local_setup.model_spec({"model": model, "request_options": {"messages": []}})


@pytest.mark.parametrize("preset", PRESETS, ids=lambda preset: preset["id"])
def test_all_presets_probe_unsaved_server_alias_then_register_without_switching(preset):
    llm.save_llm_settings({"provider": "openai", "model": "gpt-6-luna", "api_key": "synthetic-cloud-key"})
    before_cloud = llm.get_saved_llm_config_path().read_bytes()
    manager = LocalModelDownloadManager(test_mode=True)
    seen = []
    served_alias = "lab/" + preset["id"]
    try:
        result = manager.connect(preset["id"], {
            "base_url": "http://127.0.0.1:18877/v1", "model": served_alias,
            "api_key": "synthetic-private-key",
        }, transport=probe_server(seen))
        assert len(seen) == 2 and all(body["model"] == served_alias for body in seen)
        profile = lm.get_profile(preset["id"])
        assert profile["runtime"] == "compatible" and profile["vision"] is True
        assert profile["model"] == served_alias
        assert profile["request_options"] == preset.get("request_options", {})
        assert profile["api_key"] == "synthetic-private-key"
        assert llm.get_saved_llm_config_path().read_bytes() == before_cloud
        row = next(row for row in result["models"] if row["id"] == preset["id"])
        assert row["status"] == "installed" and row["installed"]
        assert "synthetic-private-key" not in json.dumps(result)
        assert "synthetic-cloud-key" not in json.dumps(seen)
    finally:
        manager.shutdown()


@pytest.mark.parametrize("preset", PRESETS, ids=lambda preset: preset["id"])
def test_every_preset_native_image_streamed_tools_reasoning_and_history(preset, tmp_path):
    manager = LocalModelDownloadManager(test_mode=True)
    manager.connect(preset["id"], {
        "base_url": "http://127.0.0.1:18877/v1", "model": preset.get("hf_model", preset["model"]),
    }, transport=probe_server([]))
    manager.shutdown()
    profile = lm.get_profile(preset["id"])
    seen = []

    async def handle(request):
        body = json.loads(request.content)
        seen.append(body)
        assert body["model"] == profile["model"] and body["stream"] is True
        for name, value in profile["request_options"].items():
            assert body[name] == value
        if len(seen) == 1:
            assert body["messages"][-1]["content"][1] == {"type": "image_url", "image_url": {"url": IMAGE}}
            chunks = [
                {"reasoning_content": "Private synthetic visual reasoning."},
                {"tool_calls": [{"index": 0, "id": "results-1", "function": {"name": "list_", "arguments": "{"}}]},
                {"tool_calls": [{"index": 0, "function": {"name": "results", "arguments": "}"}}]},
            ]
            lines = [json.dumps({"choices": [{"delta": delta, "finish_reason": None}]}) for delta in chunks]
            lines += [json.dumps({"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}), "[DONE]"]
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  text="".join("data: " + line + "\n\n" for line in lines))
        tool = next(message for message in body["messages"] if message.get("role") == "tool")
        assert tool["tool_call_id"] == "results-1" and "synthetic-result-1" in tool["content"]
        thought = next(message for message in body["messages"] if message.get("tool_calls"))
        assert thought["reasoning_content"] == "Private synthetic visual reasoning."
        return reply("Registered synthetic result retained.")

    transport = lt.LocalTransport(home=tmp_path / "transcript", profile=profile, http_transport=httpx.MockTransport(handle))
    try:
        tid = transport.request("thread/start", {
            "baseInstructions": "Inspect registered research results and retain task constraints.",
            "dynamicTools": [{"name": "list_results", "description": "List registered results",
                              "inputSchema": {"type": "object", "properties": {}}}],
        })["thread"]["id"]
        transport.request("turn/start", {"threadId": tid, "input": [
            {"type": "text", "text": "Inspect this synthetic research plot. Do not rerun analysis."},
            {"type": "image", "url": IMAGE},
        ]})
        event = next_event(transport, "item/tool/call")
        assert event["params"]["tool"] == "list_results" and event["params"]["arguments"] == {}
        transport.respond(event["id"], {"success": True, "contentItems": [
            {"type": "inputText", "text": '{"result_id":"synthetic-result-1","completed":true}'},
        ]})
        assert next_event(transport, "turn/completed")["params"]["turn"]["status"] == "completed"
        transport.request("turn/start", {"threadId": tid, "input": [{"type": "text", "text": "Explain the retained result."}]})
        assert next_event(transport, "turn/completed")["params"]["turn"]["status"] == "completed"
        assert len(seen) == 3
        assert "Do not rerun analysis" in json.dumps(seen[-1]["messages"])
        assert seen[-1]["messages"][-1]["content"][0]["text"] == "Explain the retained result."
        assert IMAGE in json.dumps(seen[-1]["messages"])
    finally:
        transport.close()


@pytest.mark.parametrize("bad_reply", [
    lambda: reply("I can call tools."),
    lambda: reply(None, [function_call(arguments="{")]),
    lambda: reply(None, [function_call()], finish="length"),
    lambda: reply(None, [function_call(identifier="")]),
    lambda: httpx.Response(503, text="echoed-secret"),
])
def test_failed_connection_does_not_replace_working_profile_or_other_models(bad_reply):
    preset = PRESETS[0]
    manager = LocalModelDownloadManager(test_mode=True)
    try:
        manager.connect(preset["id"], {"base_url": "http://127.0.0.1:18877/v1"}, transport=probe_server([]))
        lm.save_profile({"id": "existing-custom", "model": "local/custom", "base_url": "http://127.0.0.1:18879/v1"})
        before = lm.config_path().read_bytes()
        with pytest.raises(ValueError):
            manager.connect(preset["id"], {"base_url": "http://127.0.0.1:18878/v1", "model": "replacement"},
                            transport=httpx.MockTransport(lambda request: bad_reply()))
        assert lm.config_path().read_bytes() == before
        assert lm.get_profile("existing-custom")["model"] == "local/custom"
    finally:
        manager.shutdown()


def test_wrong_final_tool_receipt_does_not_register_or_switch_provider():
    manager = LocalModelDownloadManager(test_mode=True)
    seen = []
    def handle(request):
        seen.append(json.loads(request.content))
        return reply(None, [function_call()]) if len(seen) == 1 else reply("Tool finished, but no receipt retained.")
    try:
        with pytest.raises(ValueError, match="round trip"):
            manager.connect(PRESETS[0]["id"], {"base_url": "http://127.0.0.1:18877/v1"},
                            transport=httpx.MockTransport(handle))
        assert len(seen) == 2 and not lm.read_config()["profiles"]
        assert not llm.get_saved_llm_config_path().exists()
    finally:
        manager.shutdown()


def test_reconnect_without_key_preserves_saved_private_secret():
    manager = LocalModelDownloadManager(test_mode=True)
    preset = PRESETS[0]
    try:
        manager.connect(preset["id"], {"base_url": "http://127.0.0.1:18877/v1", "api_key": "synthetic-private-key"},
                        transport=probe_server([]))
        seen = []
        server = probe_server(seen)
        def handle(request):
            assert request.headers["authorization"] == "Bearer synthetic-private-key"
            return server.handle_request(request)
        manager.connect(preset["id"], {"base_url": "http://127.0.0.1:18878/v1", "model": "updated-server-alias"},
                        transport=httpx.MockTransport(handle))
        assert len(seen) == 2 and lm.get_profile(preset["id"])["api_key"] == "synthetic-private-key"
        assert lm.get_profile(preset["id"])["model"] == "updated-server-alias"
    finally:
        manager.shutdown()


@pytest.mark.parametrize("override", [{"runtime": "ollama"}, {"vision": False}, {"request_options": {"messages": []}}])
def test_preset_connection_cannot_override_protocol_or_tool_contract(override):
    manager = LocalModelDownloadManager(test_mode=True)
    try:
        with pytest.raises(ValueError, match="Unsupported connection options"):
            manager.connect(PRESETS[0]["id"], {"base_url": "http://127.0.0.1:18877/v1", **override},
                            transport=httpx.MockTransport(lambda request: pytest.fail("Protocol override must not reach HTTP")))
        assert not lm.read_config()["profiles"]
    finally:
        manager.shutdown()


def test_preset_context_above_model_limit_is_rejected_before_probe_and_preserves_profile():
    preset = catalog.connection_preset("local-gemma4-e2b")
    manager = LocalModelDownloadManager(test_mode=True)
    try:
        manager.connect(preset["id"], {"base_url": "http://127.0.0.1:18877/v1"}, transport=probe_server([]))
        before = lm.config_path().read_bytes()
        with pytest.raises(ValueError, match="context"):
            manager.connect(preset["id"], {
                "base_url": "http://127.0.0.1:18878/v1", "context_tokens": 131073,
            }, transport=httpx.MockTransport(lambda request: pytest.fail("Oversized preset context must be rejected before HTTP")))
        assert lm.config_path().read_bytes() == before
    finally:
        manager.shutdown()


@pytest.mark.parametrize("endpoint", [
    "https://api.openai.com/v1", "http://8.8.8.8/v1", "http://169.254.169.254/v1",
    "http://127.0.0.1/v1?token=secret", "http://secret@localhost/v1",
])
def test_preset_connection_rejects_non_private_endpoints_before_http(endpoint):
    manager = LocalModelDownloadManager(test_mode=True)
    try:
        with pytest.raises(ValueError):
            manager.connect(PRESETS[0]["id"], {"base_url": endpoint},
                            transport=httpx.MockTransport(lambda request: pytest.fail("Rejected endpoint must receive no request")))
        assert not lm.read_config()["profiles"]
    finally:
        manager.shutdown()


def test_preset_connect_api_keeps_conversation_and_cloud_settings_until_explicit_selection(monkeypatch):
    from liquidbiopsy_agent.web.app import create_app
    seen = []
    probe = lm.probe_profile_value
    monkeypatch.setattr(lm, "probe_profile_value", lambda value, **kwargs: probe(value, transport=probe_server(seen)))
    llm.save_llm_settings({"provider": "openai", "model": "gpt-6-luna", "api_key": "synthetic-cloud-key"})
    cloud_before = llm.get_saved_llm_config_path().read_bytes()
    preset = PRESETS[0]
    with TestClient(create_app()) as client:
        sid = client.post("/api/session", json={}).json()["session_id"]
        session_before = client.get(f"/api/session/{sid}").json()
        response = client.post(f"/api/llm/local/catalog/{preset['id']}/connect", json={"base_url": "http://127.0.0.1:18877/v1"})
        assert response.status_code == 200, response.text
        assert len(seen) == 2 and "synthetic-cloud-key" not in response.text
        assert llm.get_saved_llm_config_path().read_bytes() == cloud_before
        assert client.get(f"/api/session/{sid}").json() == session_before
        assert client.get("/api/llm/config").json()["active_provider"] == "openai"
        selected = client.post("/api/llm/config", json={"provider": "local", "model": preset["id"]})
        assert selected.status_code == 200, selected.text
        assert selected.json()["active_provider"] == "local"


def wait_for(manager, identifier, statuses, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        row = next(row for row in manager.catalog()["models"] if row["id"] == identifier)
        if row["status"] in statuses:
            return row
        time.sleep(.01)
    pytest.fail(f"{identifier} did not reach {statuses}: {row}")


@pytest.mark.parametrize("preset", PRESETS, ids=lambda preset: preset["id"])
def test_every_new_model_managed_sandbox_pause_resume_install_acknowledge(preset, monkeypatch):
    monkeypatch.setenv("LIQUID_AGENT_LOCAL_MODEL_TEST_BYTES", str(2 * 1024 * 1024))
    llm.save_llm_settings({"provider": "openai", "model": "gpt-6-luna", "api_key": "synthetic-cloud-key"})
    before_cloud = llm.get_saved_llm_config_path().read_bytes()
    manager = LocalModelDownloadManager(test_mode=True)
    try:
        initial = next(row for row in manager.catalog()["models"] if row["id"] == preset["id"])
        assert initial["status"] == "not_installed" and initial["setup_mode"] == "install"
        manager.start(preset["id"])
        downloading = wait_for(manager, preset["id"], {"downloading"})
        assert 0 <= downloading["completed_bytes"] < downloading["total_bytes"]
        assert not downloading["installed"] and not downloading["completion_unread"]
        manager.pause(preset["id"])
        paused = wait_for(manager, preset["id"], {"paused"})
        assert paused["completed_bytes"] >= downloading["completed_bytes"]
        manager.resume(preset["id"])
        installed = wait_for(manager, preset["id"], {"installed"})
        assert installed["installed"] and installed["completion_unread"]
        assert installed["completed_bytes"] == installed["total_bytes"] == 2 * 1024 * 1024
        assert installed["progress"] == 1
        profile = lm.get_profile(preset["id"])
        assert profile["display_name"] == preset["display_name"]
        assert profile["vision"] is True
        assert profile["context_tokens"] == preset["context_tokens"]
        assert profile["max_output_tokens"] == preset["max_output_tokens"]
        assert preset["runtime"] == profile["runtime"] == "ollama"
        assert profile["request_options"] == preset.get("ollama_request_options", preset["request_options"])
        assert llm.get_saved_llm_config_path().read_bytes() == before_cloud
        manager.acknowledge(preset["id"])
        acknowledged = wait_for(manager, preset["id"], {"installed"})
        assert not acknowledged["completion_unread"]
        assert not (manager.root / ".downloads" / preset["id"]).exists()
        manager.purge_test_artifacts()
        assert not manager.root.exists()
        assert wait_for(manager, preset["id"], {"not_installed"})["installed"] is False
    finally:
        manager.shutdown()


def test_install_action_does_not_overwrite_existing_compatible_preset_profile():
    manager = LocalModelDownloadManager(test_mode=True)
    preset = PRESETS[0]
    try:
        lm.save_profile({"id": preset["id"], "model": "private-existing-alias",
                         "display_name": "Existing local research model", "runtime": "compatible",
                         "base_url": "http://127.0.0.1:18877/v1", "api_key": "synthetic-private-key"})
        before = lm.config_path().read_bytes()
        result = manager.start(preset["id"])
        assert lm.config_path().read_bytes() == before and not manager._threads
        assert lm.get_profile(preset["id"])["model"] == "private-existing-alias"
        assert next(row for row in result["models"] if row["id"] == preset["id"])["status"] == "installed"
    finally:
        manager.shutdown()


def test_parallel_new_model_downloads_keep_all_profiles_and_existing_custom_model(monkeypatch):
    monkeypatch.setenv("LIQUID_AGENT_LOCAL_MODEL_TEST_BYTES", str(1024 * 1024))
    lm.save_profile({"id": "existing-custom", "model": "private-existing-alias",
                     "base_url": "http://127.0.0.1:18877/v1", "api_key": "synthetic-private-key"})
    existing = lm.get_profile("existing-custom")
    manager = LocalModelDownloadManager(test_mode=True)
    try:
        for preset in PRESETS:
            manager.start(preset["id"])
        assert manager.catalog()["multiple_downloads"] is True
        for preset in PRESETS:
            assert wait_for(manager, preset["id"], {"installed"})["installed"]
        settings = lm.read_config()
        assert {preset["id"] for preset in PRESETS}.issubset(settings["profiles"])
        assert all(settings["profiles"][preset["id"]]["runtime"] == "ollama" for preset in PRESETS)
        assert lm.get_profile("existing-custom") == existing
        manager.purge_test_artifacts()
        assert lm.get_profile("existing-custom") == existing
        assert not lm.read_config().get("managed_models", {})
    finally:
        manager.shutdown()


WITHDRAWN_MODELS = (
    "local-glm46v-flash-9b", "local-ministral3-reasoning-8b",
    "local-ministral3-reasoning-14b", "local-step3-vl-10b",
)


@pytest.mark.parametrize("identifier", WITHDRAWN_MODELS)
def test_withdrawn_models_have_no_catalog_or_executable_managed_actions(identifier):
    manager = LocalModelDownloadManager(test_mode=True)
    try:
        assert catalog.connection_preset(identifier) is None
        assert identifier not in {row["id"] for row in manager.catalog()["models"]}
        with pytest.raises(ValueError, match="Unknown reviewed local model"):
            manager.start(identifier)
        with pytest.raises(ValueError, match="Unknown reviewed local model"):
            manager.connect(identifier, {"base_url": "http://127.0.0.1:18877/v1"},
                transport=httpx.MockTransport(lambda _request: pytest.fail("A removed preset must make no HTTP request")))
        assert not manager._threads
    finally:
        manager.shutdown()


@pytest.mark.parametrize("system,machine", [("Darwin", "arm64"), ("Windows", "x86_64"), ("Linux", "x86_64")])
@pytest.mark.parametrize("preset", PRESETS, ids=lambda preset: preset["id"])
def test_retained_presets_use_existing_cross_platform_runtime_admission(preset, system, machine):
    assert preset["runtime"] == "ollama"
    assert (system, machine) in local_setup.ASSETS
    capacity = {"system": system, "machine": machine, "memory_gib": 192,
                "available_gib": 180, "runtime_supported": True,
                "unified_memory": system == "Darwin", "gpus": [] if system == "Darwin" else [
                    {"name": "Synthetic supported GPU", "memory_gib": 96, "free_gib": 90}]}
    manager = LocalModelDownloadManager(test_mode=False)
    try:
        assert manager._compatibility(preset, hardware=capacity, disk_free_gib=200)[0]
        assert local_setup.make_plan(capacity, [preset], disk_free_gib=200)["models"][0]["eligible"]
        assert not manager._compatibility(preset, hardware={**capacity, "runtime_supported": False}, disk_free_gib=200)[0]
    finally:
        manager.shutdown()


@pytest.mark.parametrize("identifier", WITHDRAWN_MODELS)
def test_withdrawn_owned_profiles_are_hidden_and_rejected_without_deleting_user_state(identifier):
    profile = {"id": identifier, "model": "original/reviewed-model", "runtime": "compatible",
               "base_url": "http://127.0.0.1:19231/v1", "vision": True,
               "api_key": "synthetic-private-key"}
    lm.save_profile(profile)
    with lm._LOCK:
        data = lm.read_config()
        data["managed_models"] = {identifier: {"runtime": "vllm", "served_model": profile["model"],
                                               "port": 19231, "model_dir": "/retained/owned/snapshot"}}
        lm.write_config(data)
    before = lm.config_path().read_bytes()
    assert identifier not in {choice["model"] for choice in lm.model_choices()}
    with pytest.raises(ValueError, match="withdrawn.*Linux/WSL2"):
        lm.get_profile(identifier)
    assert lm.config_path().read_bytes() == before
    assert identifier in lm.read_config()["profiles"] and identifier in lm.read_config()["managed_models"]


@pytest.mark.parametrize("identifier", WITHDRAWN_MODELS)
@pytest.mark.parametrize("stale_receipt", [False, True])
def test_private_profiles_with_retired_id_are_preserved_without_owned_endpoint_match(identifier, stale_receipt):
    profile = {"id": identifier, "model": "user/configured-model", "runtime": "compatible",
               "base_url": "http://127.0.0.1:19232/v1", "vision": True,
               "api_key": "synthetic-private-key"}
    lm.save_profile(profile)
    if stale_receipt:
        with lm._LOCK:
            data = lm.read_config()
            data["managed_models"] = {identifier: {"runtime": "vllm", "served_model": "original/reviewed-model", "port": 19231}}
            lm.write_config(data)
    before = lm.config_path().read_bytes()
    assert lm.get_profile(identifier)["model"] == "user/configured-model"
    assert identifier in {choice["model"] for choice in lm.model_choices()}
    assert lm.config_path().read_bytes() == before

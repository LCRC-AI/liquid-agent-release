"""Muse installation/protocol regressions; no trained-model inference or weights."""
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from liquidbiopsy_agent import hf_local as hf, local_setup as setup
from liquidbiopsy_agent.agent import llm, local_models as lm, local_transport as lt
from liquidbiopsy_agent.agent import codex_runtime as cr
from liquidbiopsy_agent.agent.scientific_tools import tool_specs
from liquidbiopsy_agent.shell import ShellState

REPO = "meta-models/Muse-Glimmer-30B"


def hardware(system="Darwin", ram=32, *, free_gpu=None):
    return {"system": system, "machine": "arm64" if system == "Darwin" else "x86_64",
            "memory_gib": ram, "unified_memory": system == "Darwin", "runtime_supported": True,
            "gpus": [] if free_gpu is None else [{"memory_gib": 32, "free_gib": free_gpu}]}


def spec():
    return setup.model_spec(hf.route_specs([{"id": "muse", "model": REPO}])[0])


def test_official_repo_routes_offline_to_explicit_quantization(monkeypatch):
    monkeypatch.setattr(hf, "inspect_model", lambda *a, **k: pytest.fail("Mapped model fetched HF weights/metadata"))
    row = spec()
    assert row["runtime"] == "ollama" and row["model"] == setup.MUSE_MODEL
    assert row["requested_hf_model"] == REPO and "quantized" in row["route_reason"]
    assert row["vision"] and row["context_tokens"] == 65536
    assert row["max_output_tokens"] == 8192 and row["timeout_seconds"] == 900
    assert row["request_options"] == {"temperature": 1.0, "top_p": .95, "reasoning_effort": "high"}
    assert "muse-glimmer" in setup.ollama_alias(row)


@pytest.mark.parametrize("tag", sorted(setup.MUSE_TAGS))
def test_direct_tags_get_same_memory_and_generation_settings(tag):
    row = setup.model_spec(hf.route_specs([tag])[0])
    assert row["model"] == tag and row["weights_gib"] == 17 and row["working_gib"] == 22
    assert row["vision"] and row["max_context"] == 131072


@pytest.mark.parametrize("machine,eligible", [
    (hardware(ram=16), False), (hardware(), True),
    (hardware("Linux", 64, free_gpu=31), True),
    (hardware("Windows", 64, free_gpu=31), True),
    (hardware("Linux", 64, free_gpu=20), False),
])
def test_target_hardware_capacity(machine, eligible):
    plan = setup.make_plan(machine, [spec()], disk_free_gib=100)
    assert plan["estimated_only"] and plan["models"][0]["eligible"] is eligible
    if not eligible:
        assert "not downloaded" in plan["models"][0]["reason"]


def test_context_disk_and_existing_default_selection():
    assert setup.make_plan(hardware(), None, disk_free_gib=100)["models"][0]["model"] == "qwen3.5:9b"
    assert not setup.make_plan(hardware(), [spec()], disk_free_gib=20)["models"][0]["eligible"]
    large_context = setup.make_plan(hardware(), [{**spec(), "context_tokens": 131072}], disk_free_gib=100)["models"][0]
    assert not large_context["eligible"] and "memory" in large_context["reason"]
    impossible = setup.make_plan(hardware(), [{**spec(), "context_tokens": 262144}], disk_free_gib=100)["models"][0]
    assert not impossible["eligible"] and "model card" in impossible["reason"]


@pytest.mark.parametrize("selection", [{"runtime": "transformers"}, {"revision": "b" * 40}])
def test_original_checkpoint_and_pinned_revision_never_become_quantized_tag(monkeypatch, selection):
    inspected = []
    def inspect(repo, **kwargs):
        inspected.append((repo, kwargs))
        return {"revision": "b" * 40, "custom_code": False, "library_name": "transformers",
                "pipeline_tag": "image-text-to-text", "weights_gib": 55.5, "working_gib": 78}
    monkeypatch.setattr(hf, "inspect_model", inspect)
    row = hf.route_specs([{"model": REPO, **selection}])[0]
    assert row["runtime"] == "transformers" and row["model"] == REPO
    assert inspected[0][1]["revision"] == selection.get("revision", "main")
    assert not setup.make_plan(hardware(), [row], disk_free_gib=200)["models"][0]["eligible"]


def test_checked_in_configuration_and_real_cli_dry_run(tmp_path, monkeypatch, capsys):
    config = Path(__file__).parents[1] / "configs/local-models-muse.json"
    monkeypatch.setattr(setup, "detect_hardware", lambda: hardware(ram=16))
    monkeypatch.setattr(setup, "provision", lambda *a, **k: pytest.fail("Dry run installed weights"))
    directory = tmp_path / "weights"
    assert setup.main(["setup", "--models-list", str(config), "--models-dir", str(directory), "--dry-run"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert not plan["models"][0]["eligible"] and plan["models"][0]["id"] == "muse"
    assert not directory.exists() and not lm.config_path().exists()


@pytest.mark.parametrize("version,passes", [("0.32.6", False), ("0.32.7", True), ("v0.34.2", True),
                                          ("0.34.2-rc1", False), ("unknown", False)])
def test_minimum_runtime_version_before_download(version, passes):
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"version": version}))) as client:
        if passes:
            setup.check_runtime_version(client, 11435, "0.32.7")
        else:
            with pytest.raises(ValueError, match="no weights were downloaded"):
                setup.check_runtime_version(client, 11435, "0.32.7")


@pytest.mark.parametrize("version,valid_tool,expected", [("0.34.2", True, "installed"),
                                                       ("0.32.6", True, "failed"),
                                                       ("0.34.2", False, "failed")])
def test_full_provision_validates_tool_round_trip_and_preserves_cloud(tmp_path, monkeypatch, version, valid_tool, expected):
    llm.save_llm_settings({"provider": "openai", "model": "gpt-test", "api_key": "synthetic-cloud"})
    before = llm.get_saved_llm_config_path().read_bytes()
    monkeypatch.setattr(setup, "start_managed", lambda _: "owned")
    monkeypatch.setattr(setup, "disk_free", lambda _: 100)  # The synthetic pull never writes weights.
    monkeypatch.setattr(setup, "install_runtime", lambda *a: tmp_path / "ollama")
    stopped = []
    monkeypatch.setattr(setup, "stop_managed", stopped.append)
    original = httpx.Client
    requests = []
    def handler(request):
        body = json.loads(request.content) if request.content else {}
        requests.append((request.url.path, body))
        assert "authorization" not in request.headers
        if request.url.path == "/api/version": return httpx.Response(200, json={"version": version})
        if request.url.path == "/api/pull": return httpx.Response(200, text='{"status":"success"}\n')
        if request.url.path == "/api/create": return httpx.Response(200, json={"status": "success"})
        if request.url.path == "/api/show": return httpx.Response(200, json={"capabilities": ["completion", "tools", "vision"]})
        if request.url.path == "/v1/chat/completions":
            assert body["temperature"] == 1 and body["top_p"] == .95 and body["reasoning_effort"] == "high"
            message = {"role": "assistant", "content": "LOCAL_PROBE_OK"}
            if body.get("tools") and valid_tool:
                message["tool_calls"] = [{"id": "probe", "type": "function", "function": {
                    "name": "local_probe", "arguments": '{"value":7}'}}]
            return httpx.Response(200, json={"choices": [{"message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}]})
        return httpx.Response(200, json={"done": True})
    monkeypatch.setattr(httpx, "Client", lambda **kw: original(**{**kw, "transport": httpx.MockTransport(handler)}))
    plan = setup.make_plan(hardware(), [spec()], disk_free_gib=100)
    result = setup.provision(plan, tmp_path, install_engine=True)
    assert len(result[expected]) == 1 and stopped == ["owned"]
    assert llm.get_saved_llm_config_path().read_bytes() == before
    if expected == "installed":
        saved = lm.get_profile("muse")
        assert saved["vision"] and saved["max_output_tokens"] == 8192 and saved["timeout_seconds"] == 900
        create = next(body for path, body in requests if path == "/api/create")
        assert create["from"] == setup.MUSE_MODEL and create["parameters"]["num_ctx"] == 65536
        with pytest.raises(ValueError, match="already exists"):
            setup.provision(plan, tmp_path, install_engine=True)
    else:
        assert "muse" not in lm.read_config()["profiles"]
    if version == "0.32.6":
        assert not any(path in {"/api/pull", "/api/create", "/v1/chat/completions"} for path, _ in requests)


def test_muse_streamed_reasoning_tools_two_images_and_resume(tmp_path):
    row = spec()
    profile = lm.validate_profile({"id": "muse", "model": setup.ollama_alias(row), "runtime": "ollama",
                                   "vision": True, "context_tokens": row["context_tokens"], **setup.generation_settings(row)})
    requests = []
    def handler(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "tools", "vision"]})
        body = json.loads(request.content); requests.append(body)
        assert body["model"] == profile["model"] and body["max_tokens"] == 8192
        assert body["reasoning_effort"] == "high" and body["temperature"] == 1 and body["top_p"] == .95
        if len(requests) == 1:
            assert sum(c["type"] == "image_url" for c in body["messages"][-1]["content"]) == 2
            deltas = [{"reasoning": "Private synthetic reasoning"},
                      {"tool_calls": [{"index": 0, "id": "inspect", "type": "function", "function": {"name": "list_results", "arguments": "{}"}}]}]
            lines = [json.dumps({"choices": [{"delta": delta, "finish_reason": None}]}) for delta in deltas]
            lines += [json.dumps({"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}), "[DONE]"]
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text="".join("data: " + line + "\n\n" for line in lines))
        assert any(m.get("tool_call_id") == "inspect" for m in body["messages"])
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "Synthetic comparison complete."}, "finish_reason": "stop"}]})
    params = {"baseInstructions": "Inspect the user's figures with supplied tools.", "dynamicTools": [
        {"name": "list_results", "description": "Inspect available results", "inputSchema": {"type": "object", "properties": {}}}]}
    transport = lt.LocalTransport(home=tmp_path, profile=profile, http_transport=httpx.MockTransport(handler))
    def finish(t):
        events = []
        while True:
            event = t.events.get(timeout=5); events.append(event)
            if event["method"] == "item/tool/call":
                assert event["params"]["tool"] == "list_results"
                t.respond(event["id"], {"success": True, "contentItems": [{"type": "inputText", "text": '{"count":2}'}]})
            if event["method"] == "turn/completed":
                assert event["params"]["turn"]["status"] == "completed"
                assert "Private synthetic reasoning" not in json.dumps(events)
                return
    try:
        tid = transport.request("thread/start", params)["thread"]["id"]
        image = {"type": "image", "url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a2uoAAAAASUVORK5CYII="}
        transport.request("turn/start", {"threadId": tid, "input": [{"type": "text", "text": "Compare these two figures."}, image, image]})
        finish(transport)
    finally:
        transport.close()
    resumed = lt.LocalTransport(home=tmp_path, profile=profile, http_transport=httpx.MockTransport(handler))
    try:
        resumed.request("thread/resume", {**params, "threadId": tid})
        resumed.request("turn/start", {"threadId": tid, "input": [{"type": "text", "text": "Which evidence supports that comparison?"}]})
        finish(resumed)
        assert requests[-1]["messages"][-1]["content"][0]["text"].startswith("Which evidence")
    finally:
        resumed.close()


@pytest.mark.parametrize("image_count,context_tokens", [(0, 65536), (4, 131072)])
def test_muse_profile_runs_shared_controller_with_full_tool_catalog(tmp_path, monkeypatch, image_count, context_tokens):
    # The four-image wire fixture explicitly provisions 128k. This is not a
    # claim that the normal 64k Muse profile or a 32 GiB machine can fit it.
    row = spec()
    assert row["context_tokens"] == 65536
    lm.save_profile({"id": "muse", "model": setup.ollama_alias(row), "runtime": "ollama",
                     "vision": True, "context_tokens": context_tokens, **setup.generation_settings(row)})
    before = lm.config_path().read_bytes()
    requests = []
    def handler(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion", "tools", "vision"]})
        body = json.loads(request.content); requests.append(body)
        if "tools" not in body:
            assert body["max_tokens"] <= 2048 and body["stream"] is False
            evidence = json.loads(body["messages"][-1]["content"].lstrip())
            assert any(m.get("role") == "tool" and m.get("tool_call_id") == "skills" for m in evidence)
            return httpx.Response(200, json={"choices": [{"message": {
                "role": "assistant", "content": "Completed list_skills returned privacy skill guidance; no analysis was executed."}, "finish_reason": "stop"}]})
        assert body["reasoning_effort"] == "high" and body["max_tokens"] == 8192
        assert body["tools"] == [{"type": "function", "function": {
            "name": t["name"], "description": t["description"], "parameters": t["inputSchema"]}}
            for t in tool_specs()]
        message = {"role": "assistant", "content": "Synthetic Muse protocol: use the privacy skill for local inspection."}
        if sum("tools" in r for r in requests) == 1:
            message = {"role": "assistant", "content": None, "tool_calls": [{"id": "skills", "type": "function",
                "function": {"name": "list_skills", "arguments": '{"query":"privacy"}'}}]}
        return httpx.Response(200, json={"choices": [{"message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}]})
    original = lt.LocalTransport
    monkeypatch.setattr(lt, "LocalTransport", lambda **kw: original(**kw, http_transport=httpx.MockTransport(handler)))
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    from PIL import Image
    from liquidbiopsy_agent.agent.image_inputs import attach_cli
    images = []
    for index in range(image_count):
        path = tmp_path / f"synthetic-{index}.png"
        Image.new("RGB", (32, 32), (40 * index, 80, 120)).save(path)
        images.append(attach_cli("muse-shared-test", path))
    try:
        result = runtime.invoke(graph=SimpleNamespace(), thread_id="muse-shared-test",
            shell_state=ShellState(llm_provider="local", llm_model="muse"),
            message="Which skill guides a local cfRNA data inspection? Do not run analysis.",
            extras={"image_paths": images})
        assert result["runtime"] == "local" and result["response"].startswith("Synthetic Muse protocol:")
        assert sum("tools" in r for r in requests) == 2 and not result["execution_results"]
        assert any(m.get("role") == "tool" for r in requests for m in r["messages"]) or any("tools" not in r for r in requests)
        assert sum(c.get("type") == "image_url" for m in requests[0]["messages"]
                   if isinstance(m.get("content"), list) for c in m["content"]) == image_count
        assert lm.config_path().read_bytes() == before
        assert lm.get_profile("muse")["context_tokens"] == context_tokens
    finally:
        runtime.shutdown()


def test_standard_muse_full_catalog_and_four_images_is_honestly_budget_blocked(tmp_path, monkeypatch):
    row = spec()
    lm.save_profile({"id": "muse", "model": setup.ollama_alias(row), "runtime": "ollama",
                     "vision": True, "context_tokens": row["context_tokens"], **setup.generation_settings(row)})
    before = lm.config_path().read_bytes()
    requests, preflight, tools = [], [], []
    def handler(request):
        if request.url.path == "/api/show":
            preflight.append(request.url.path)
            return httpx.Response(200, json={"capabilities": ["completion", "tools", "vision"]})
        requests.append(request.url.path)
        pytest.fail("An over-budget request must not reach inference")
    original = lt.LocalTransport
    monkeypatch.setattr(lt, "LocalTransport", lambda **kw: original(**kw, http_transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(cr.ScientificTools, "call", lambda *args: tools.append(args))
    from PIL import Image
    from liquidbiopsy_agent.agent.image_inputs import attach_cli
    images = []
    for index in range(4):
        path = tmp_path / f"synthetic-budget-{index}.png"
        Image.new("RGB", (32, 32), (40 * index, 80, 120)).save(path)
        images.append(attach_cli("muse-budget-test", path))
    runtime = cr.CodexConversationRuntime(tmp_path / "runtime")
    try:
        with pytest.raises(cr.CodexError, match="context budget.*Increase context_tokens.*no request was sent"):
            runtime.invoke(graph=SimpleNamespace(), thread_id="muse-budget-test", shell_state=ShellState(llm_provider="local", llm_model="muse"), message="Compare these four attached scientific figures. Do not run analysis.", extras={"image_paths": images})
        assert preflight == ["/api/show"] and requests == tools == []
        assert lm.config_path().read_bytes() == before and lm.get_profile("muse")["context_tokens"] == 65536
    finally:
        runtime.shutdown()

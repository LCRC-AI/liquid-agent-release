"""Installation simulations, distinct from actual device/model certification."""
import io
import json
import os
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import psutil
import pytest
from liquidbiopsy_agent import local_setup as setup, hf_local as hf
from liquidbiopsy_agent.agent import local_models as lm


@pytest.fixture(autouse=True)
def isolated_user_data(tmp_path, monkeypatch):
    monkeypatch.setenv('LIQUID_AGENT_USER_DATA_DIR', str(tmp_path / 'user-data'))
    monkeypatch.setenv('LIQUID_AGENT_INSTALLED_USER_DATA', '0')


def hardware(system="Darwin", machine="arm64", ram=32, gpu=None):
    return {"system": system, "machine": machine, "memory_gib": ram, "available_gib": None,
            "unified_memory": system == "Darwin" and machine == "arm64", "gpus": gpu or [], "runtime_supported": (system, machine) in setup.ASSETS}


@pytest.mark.parametrize("system,machine", list(setup.ASSETS))
def test_each_supported_platform_has_checksum_and_capacity_plan(system, machine):
    name, digest = setup.ASSETS[(system, machine)]
    assert len(digest) == 64 and all(c in "0123456789abcdef" for c in digest)
    plan = setup.make_plan(hardware(system, machine), None, disk_free_gib=100)
    assert plan["models"][0]["eligible"] and plan["estimated_only"]


def test_three_target_devices_and_multi_model_fit():
    air = setup.make_plan(hardware(ram=16), None, disk_free_gib=100)
    assert air["models"][0]["model"] == "qwen3.5:4b"
    mini = setup.make_plan(hardware(), None, disk_free_gib=100)
    assert mini["models"][0]["model"] == "qwen3.5:9b"
    gpu = hardware("Linux", "x86_64", 64, [{"memory_gib":32,"free_gib":31,"name":"5090"}])
    assert setup.make_plan(gpu, None, disk_free_gib=100)["models"][0]["model"] == "qwen3.8:27b"
    rows = setup.make_plan(hardware(ram=16), ["qwen3.5:4b", "qwen3.8:27b", "unknown:latest"], disk_free_gib=100)["models"]
    assert [r["eligible"] for r in rows] == [True, False, False]
    assert "unknown" in rows[-1]["reason"].lower()
    rows = setup.make_plan(hardware(), ["qwen3.5:4b", "qwen3.5:9b"], disk_free_gib=15)["models"]
    assert [r["eligible"] for r in rows] == [True, False]
    assert not setup.make_plan(hardware(ram=16), [{"model":"qwen3.5:4b","context_tokens":131072}], disk_free_gib=100)["models"][0]["eligible"]


def test_reduced_context_can_fit_eight_gib_gpu_without_scaling_model_weights():
    gpu = hardware('Windows', 'x86_64', 32, [{'memory_gib': 8, 'free_gib': 7.5, 'name': '4060'}])
    default = setup.make_plan(gpu, ['qwen3.5:4b'], disk_free_gib=100)['models'][0]
    too_short = setup.make_plan(gpu, [{'model': 'qwen3.5:4b', 'context_tokens': 16384}], disk_free_gib=100)['models'][0]
    reduced = setup.make_plan(gpu, [{'model': 'qwen3.5:4b', 'context_tokens': 24576}], disk_free_gib=100)['models'][0]
    assert not default['eligible'] and default['estimated_working_gib'] == 7
    assert not too_short['eligible'] and 'full Liquid Agent workbench' in too_short['reason']
    assert reduced['eligible'] and reduced['estimated_working_gib'] == 6.12


def test_unknown_custom_model_estimates_and_no_moe_active_parameter_shortcut():
    custom = {"model": "research/custom:Q4", "weights_gib": 8, "working_gib": 11}
    assert setup.make_plan(hardware(), [custom], disk_free_gib=100)["models"][0]["eligible"]
    assert not setup.make_plan(hardware(), [{**custom,"weights_gib":200}], disk_free_gib=1000)["models"][0]["eligible"]
    for model in ["foo:cloud", "../a", ";bad"]:
        with pytest.raises(ValueError): setup.model_spec(model)
    with pytest.raises(ValueError): setup.make_plan(hardware(), ["qwen3.5:4b"] * 2, disk_free_gib=100)


@pytest.mark.parametrize("size", ["0.6", "1.7", "4", "8", "14", "32"])
def test_retired_text_only_models_skip_even_with_explicit_memory_estimates(size):
    for name in [f"hf.co/Qwen/Qwen3-{size}B-GGUF:Q4_K_M", f"Qwen/Qwen3-{size}B", f"qwen3:{size}b"]:
        row = setup.make_plan(hardware(), [{"model": name, "weights_gib": 1, "working_gib": 2,
            "vision": True}], disk_free_gib=100)["models"][0]
        assert not row["eligible"] and "text-only" in row["reason"]


def test_retained_multimodal_menu_preserves_existing_context_and_model_settings():
    from liquidbiopsy_agent.hf_gguf import choose, retired_reason
    selected = []
    for index in range(1, 5):
        row = choose(input_fn=lambda _, n=index: str(n), output=lambda _: None)
        assert row["vision"] and row["model_card"].startswith("https://huggingface.co/")
        assert row["reviewed_on"] == "2026-09-23" and retired_reason(row["model"]) is None
        assert row["context_tokens"] == (65536 if row["model"] == setup.MUSE_MODEL else 32768)
        selected.append(row["model"])
    assert set(selected) == {r["model"] for r in setup.RECOMMENDATIONS} | {setup.MUSE_MODEL}


def test_archive_traversal_and_symlinks(tmp_path):
    zip_path = tmp_path / "engine.zip"
    with zipfile.ZipFile(zip_path, "w") as z: z.writestr("../outside", "bad")
    with pytest.raises(ValueError): setup.safe_extract(zip_path, tmp_path / "unpacked")
    tar_path = tmp_path / "engine.tgz"
    with tarfile.open(tar_path, "w:gz") as t:
        item = tarfile.TarInfo("escape"); item.type=tarfile.SYMTYPE; item.linkname="../../outside"; t.addfile(item)
    with pytest.raises(ValueError): setup.safe_extract(tar_path, tmp_path / "unpacked")
    assert not (tmp_path / "outside").exists()
    with zipfile.ZipFile(zip_path, "w") as z: z.writestr("bin/ollama", "valid")
    setup.safe_extract(zip_path, tmp_path / "valid")
    assert (tmp_path / "valid/bin/ollama").read_text() == "valid"


def test_managed_environment_no_cloud_or_proxies(monkeypatch, tmp_path):
    for name in ["OPENAI_API_KEY", "GEMINI_API_KEY", "HF_TOKEN", "HTTPS_PROXY", "OLLAMA_HOST"]: monkeypatch.setenv(name, "untrusted")
    env = setup.managed_environment({"models_dir":str(tmp_path),"port":11435})
    assert env["OLLAMA_NO_CLOUD"] == "1" and env["OLLAMA_HOST"] == "127.0.0.1:11435"
    assert not any(k in env for k in ["OPENAI_API_KEY", "GEMINI_API_KEY", "HF_TOKEN", "HTTPS_PROXY"])
    offline = hf.offline_environment(tmp_path)
    assert offline["HF_HUB_OFFLINE"] == offline["HF_HUB_DISABLE_TELEMETRY"] == "1"


def test_offline_dry_run_never_installs_or_changes_pins(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(setup, "detect_hardware", lambda: hardware())
    monkeypatch.setattr(setup, "provision", lambda *a, **k: pytest.fail("dry-run installed models"))
    assert setup.main(["setup", "--models-dir", str(tmp_path / "weights"), "--dry-run"]) == 0
    assert not (tmp_path / "weights").exists() and not lm.config_path().exists()
    assert "estimated_only" in capsys.readouterr().out


def test_cli_local_profile_accepts_separate_display_name():
    args = setup.parser().parse_args(["add", "--id", "lab", "--model", "served-alias", "--display-name", "Lab Qwen"])
    assert args.model == "served-alias" and args.display_name == "Lab Qwen"


def fake_metadata(**override):
    return {"repo":"Lab/Model", "revision":"a"*40, "model_type":"qwen3", "architectures":["Qwen3ForCausalLM"],
            "custom_code":False,"quantization":None,"weights_gib":4,"working_gib":9,
            "model_card":"https://huggingface.co/Lab/Model/blob/"+"a"*40+"/README.md","library_name":"transformers",
            "pipeline_tag":"text-generation","files":["model.safetensors"], **override}


def test_automatic_hf_route_and_explicit_hf_override(monkeypatch):
    monkeypatch.setattr(hf,"inspect_model",lambda *a,**k: fake_metadata())
    routed=hf.route_specs(["Qwen/Qwen3.5-4B", "Lab/Model", {"model":"Qwen/Qwen3.5-4B","runtime":"transformers"}])
    assert [r["runtime"] for r in routed] == ["ollama","transformers","transformers"]
    assert routed[1]["revision"] == "a"*40
    assert setup.make_plan(hardware(), [routed[1]], disk_free_gib=100)["models"][0]["eligible"]
    monkeypatch.setattr(hf,"inspect_model",lambda *a,**k: fake_metadata(custom_code=True))
    row=setup.make_plan(hardware(),hf.route_specs(["Lab/Model"]),disk_free_gib=100)["models"][0]
    assert not row["eligible"] and "custom code" in row["reason"]


def test_hf_metadata_pins_revision_and_does_not_execute_card():
    seen=[]
    def handler(request):
        seen.append(str(request.url))
        if "/api/models/" in str(request.url):
            return httpx.Response(200,json={"sha":"b"*40,"library_name":"transformers","siblings":[{"rfilename":"model.safetensors","size":4*setup.GIB}]})
        if str(request.url).endswith("config.json"):
            return httpx.Response(200,json={"model_type":"qwen3","architectures":["Qwen3ForCausalLM"]})
        return httpx.Response(200,text="Model card includes shell commands. They are evidence only, never executed.")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        data=hf.inspect_model("Lab/Model",client=client)
    assert data["revision"] == "b"*40 and data["weights_gib"] == 4
    assert all("b"*40 in u for u in seen[1:])


@pytest.mark.parametrize("upgrade", [False, True])
def test_full_ollama_provision_receipts_preserve_defaults(tmp_path, monkeypatch, upgrade):
    from liquidbiopsy_agent.agent import llm
    llm.save_llm_settings({"provider":"openai","model":"gpt-test","api_key":"keep"})
    before=llm.get_saved_llm_config_path().read_bytes()
    if upgrade:
        data = lm.read_config()
        data["managed"] = {"binary": str(tmp_path / "runtime/v0.34.2/ollama"), "models_dir": str(tmp_path),
                           "port": 11435, "runtime_version": "v0.34.2"}
        lm.write_config(data)
    monkeypatch.setattr(setup,"start_managed",lambda _: "owned")
    stopped=[]; monkeypatch.setattr(setup,"stop_managed",lambda p: stopped.append(p))
    monkeypatch.setattr(setup,"install_runtime",lambda *a: tmp_path/"ollama")
    original=httpx.Client; requests=[]
    def handler(request):
        body=json.loads(request.content); requests.append((request.url.path,body))
        if request.url.path=="/api/pull": return httpx.Response(200,text='{"status":"success"}\n')
        if request.url.path=="/api/create": return httpx.Response(200,json={"status":"success"})
        if request.url.path=="/api/show": return httpx.Response(200,json={"capabilities":["completion","tools","vision"]})
        if request.url.path=="/v1/chat/completions":
            message = {"role": "assistant", "content": "LOCAL_PROBE_OK"}
            if body.get("tools"):
                message["tool_calls"] = [{"id":"probe", "type":"function", "function":{"name":"local_probe", "arguments":'{"value":7}'}}]
            return httpx.Response(200, json={"choices":[{"message":message,"finish_reason":"tool_calls" if body.get("tools") else "stop"}]})
        return httpx.Response(200,json={"done":True})
    monkeypatch.setattr(httpx,"Client",lambda **kw: original(**{**kw,"transport":httpx.MockTransport(handler)}))
    plan=setup.make_plan(hardware(),["qwen3.5:4b","qwen3.8:27b"],disk_free_gib=100)
    report=setup.provision(plan,tmp_path,install_engine=True)
    assert len(report["installed"])==1 and report["skipped"]==1 and not report["failed"]
    assert lm.read_config()["managed"]["runtime_version"] == setup.RUNTIME_VERSION
    assert next(body for path,body in requests if path=="/api/create")["parameters"]["num_ctx"]==32768
    assert lm.get_profile(setup.model_spec("qwen3.5:4b")["id"])["display_name"] == "Qwen 3.5 4B"
    assert stopped==["owned"] and llm.get_saved_llm_config_path().read_bytes()==before
    assert (tmp_path/"liquid-local-install-report.json").exists()
    assert len([path for path,_ in requests if path=="/api/pull"])==1


def test_upgrade_preserves_existing_runtime_on_wrong_store_port_or_ownership(tmp_path):
    old = {"binary": str(tmp_path / "runtime/v0.34.2/bin/ollama"), "models_dir": str(tmp_path),
           "port": 11435, "runtime_version": "v0.34.2"}
    new = {**old, "runtime_version": setup.RUNTIME_VERSION, "binary": str(tmp_path / "runtime" / setup.RUNTIME_VERSION / "bin/ollama")}
    assert setup.same_managed_installation(old, new)
    for conflict in ({"models_dir": str(tmp_path.parent)}, {"port": 11436}, {"binary": "/external/ollama"},
                     {"runtime_version": "user-installed"}):
        assert not setup.same_managed_installation({**old, **conflict}, new)


def test_managed_control_listener_starts_without_dns(monkeypatch):
    def unexpected_lookup(host):
        pytest.fail(f"Loopback control listener tried to resolve {host}")

    monkeypatch.setattr(setup.socket, "getfqdn", unexpected_lookup)
    with setup._owned_control_server(threading.Event(), "test-token") as server:
        assert server.server_name == "127.0.0.1"
        assert server.server_port == server.server_address[1] > 0


def test_web_shutdown_stops_only_authenticated_managed_ollama(tmp_path, monkeypatch):
    managed = {"models_dir": str(tmp_path), "port": 11435}
    monkeypatch.setattr(lm, "read_config", lambda: {"managed": managed})
    halt = threading.Event()

    class WaitingProcess:
        def wait(self, timeout=None):
            time.sleep(0.01)
            if halt.is_set():
                return 0
            raise subprocess.TimeoutExpired("ollama", timeout)

    stopped = []
    monkeypatch.setattr(setup, "start_managed", lambda _: WaitingProcess())
    monkeypatch.setattr(setup, "stop_managed", stopped.append)
    result = []
    worker = threading.Thread(target=lambda: result.append(setup.serve()))
    worker.start()
    marker = lm.config_path().parent / setup.CONTROL_FILE
    try:
        for _ in range(1000):
            if marker.exists():
                break
            time.sleep(0.01)
        assert marker.exists()
        control = json.loads(marker.read_text())
        with httpx.Client(trust_env=False) as client:
            denied = client.post(f"http://127.0.0.1:{control['port']}/stop", headers={"Authorization": "Bearer wrong"})
        assert denied.status_code == 403 and worker.is_alive()
        assert setup.request_managed_ollama_stop()
        worker.join(timeout=4)
        assert not worker.is_alive() and result == [0] and len(stopped) == 1
        assert not marker.exists()
        assert not setup.request_managed_ollama_stop()
    finally:
        halt.set()
        setup.request_managed_ollama_stop()
        worker.join(timeout=4)


@pytest.mark.skipif(os.name != 'nt', reason='Windows managed process tree')
def test_windows_managed_stop_reaps_child_process():
    parent = subprocess.Popen([sys.executable, '-c',
        'import subprocess,sys,time; child=subprocess.Popen([sys.executable,"-c","import time;time.sleep(120)"]); '
        'print(child.pid,flush=True); time.sleep(120)'], stdout=subprocess.PIPE, text=True,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    child_pid = int(parent.stdout.readline().strip())
    try:
        setup.stop_managed(parent)
        for _ in range(50):
            if not psutil.pid_exists(child_pid):
                break
            time.sleep(.1)
        assert parent.poll() is not None
        assert not psutil.pid_exists(child_pid)
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait(timeout=5)
        if psutil.pid_exists(child_pid):
            psutil.Process(child_pid).kill()


def test_hf_architecture_rejection_precedes_weight_download(tmp_path, monkeypatch):
    monkeypatch.setattr(hf,'prepare_runtime',lambda *a,**k:tmp_path/'python')
    calls=[]
    def command(args,**kw):
        calls.append(args)
        return SimpleNamespace(returncode=2)
    monkeypatch.setattr(hf.subprocess,'run',command)
    row=setup.model_spec({'model':'Lab/Model','runtime':'transformers','revision':'a'*40,'hf_metadata':fake_metadata()})
    result=hf.provision([row],tmp_path,port=11436,install_runtime=False)
    assert len(result['failed'])==1 and not result['installed']
    model_calls = [args for args in calls if args[0] == str(tmp_path / 'python')]
    assert len(model_calls)==1 and 'CONFIG_MAPPING_NAMES' in model_calls[0][2]
    assert not lm.read_config()['profiles']


def test_hf_provision_pinned_download_then_offline_probe(tmp_path, monkeypatch):
    monkeypatch.setattr(hf,'prepare_runtime',lambda *a,**k:tmp_path/'python')
    calls=[]
    def command(args,**kw): calls.append((args,kw));return SimpleNamespace(returncode=0)
    monkeypatch.setattr(hf.subprocess,'run',command)
    monkeypatch.setattr(hf,'start_server',lambda settings:'hf-owned')
    stopped=[];monkeypatch.setattr(setup,'stop_managed',lambda process:stopped.append(process))
    monkeypatch.setattr(lm,'probe_profile',lambda identifier:{'tools_verified':True,'vision_verified':False})
    row=setup.model_spec({'model':'Lab/Model','runtime':'transformers','revision':'a'*40,'hf_metadata':fake_metadata()})
    result=hf.provision([row],tmp_path,port=11436,install_runtime=False,token='synthetic-download-token')
    assert result['installed'] and not result['failed'] and stopped==['hf-owned']
    download = next(args for args, _ in calls if args[0] == str(tmp_path / 'python') and 'snapshot_download' in args[2])
    assert 'a'*40 in download[-1]
    assert 'synthetic-download-token' not in str(download)
    assert 'synthetic-download-token' not in lm.config_path().read_text()
    assert lm.get_profile(row['id'])['runtime']=='transformers'


def test_owned_aliases_do_not_collide_for_case_or_context():
    row={'id':'Test','model':'example','context_tokens':32768}
    assert setup.ollama_alias(row)!=setup.ollama_alias({**row,'id':'test'})
    assert setup.ollama_alias(row)!=setup.ollama_alias({**row,'context_tokens':65536})


def test_hf_gate_serializes_streams_and_unloads_only_on_switch():
    import asyncio
    from liquidbiopsy_agent.hf_server import OneModelGate
    events=[]
    async def app(scope,receive,send):
        body=json.loads((await receive())['body']); events.append('start:'+body['model'])
        await asyncio.sleep(.01)
        events.append('end:'+body['model'])
        await send({'type':'http.response.body','body':b'ok'})
    gate=OneModelGate(app,lambda:events.append('unload'))
    async def request(model):
        async def receive():return {'type':'http.request','body':json.dumps({'model':model}).encode()}
        async def send(_):pass
        await gate({'type':'http','method':'POST','path':'/v1/chat/completions'},receive,send)
    async def run():
        await asyncio.gather(request('a'),request('b'))
        await request('b')
    asyncio.run(run())
    assert events==['start:a','end:a','unload','start:b','end:b','start:b','end:b']


def test_hf_gate_blocks_browser_and_rebound_host_before_model_loading():
    import asyncio
    from liquidbiopsy_agent.hf_server import OneModelGate
    async def app(*_): pytest.fail('Untrusted request reached inference')
    gate = OneModelGate(app, lambda: pytest.fail('Untrusted request reset models'))
    async def check(headers):
        events = []
        async def receive(): pytest.fail('Untrusted request body read')
        async def send(event): events.append(event)
        await gate({'type':'http', 'method':'POST', 'path':'/v1/chat/completions', 'headers':headers}, receive, send)
        assert events[0]['status'] == 403
    for headers in [[(b'origin', b'https://foreign.example')], [(b'host', b'foreign.example')],
                    [(b'sec-fetch-site', b'cross-site')]]:
        asyncio.run(check(headers))


def test_older_macos_is_screened_before_download(monkeypatch):
    monkeypatch.setattr(setup.platform,'system',lambda:'Darwin')
    monkeypatch.setattr(setup.platform,'machine',lambda:'arm64')
    monkeypatch.setattr(setup.platform,'mac_ver',lambda:('13.6',(),''))
    monkeypatch.setattr(setup,'command_output',lambda args:str(32*setup.GIB) if args[0]=='sysctl' else '')
    info=setup.detect_hardware()
    assert not info['runtime_supported']
    assert not setup.make_plan(info,None,disk_free_gib=100)['models'][0]['eligible']

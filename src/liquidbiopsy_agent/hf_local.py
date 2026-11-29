"""Official Hugging Face Transformers serving path for non-Ollama models.

Only model metadata is inspected online during setup. Model card code is never
scraped/evaluated. A separate environment runs the pinned official server.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx

from .agent import local_models as lm
from .local_model_catalog import CONNECTION_PRESETS

TRANSFORMERS_VERSION = "5.17.0"  # Official release/Serve contract reviewed 2026-09-20.
# Standalone helper embedded into the compiled application, not shipped as a
# Python source resource. Its exact agreement with hf_server.py is regression
# tested so the browser-origin and single-model admission gates cannot drift.
_HF_SERVER_SCRIPT = r'''
from __future__ import annotations

import asyncio
import ipaddress
import json
import sys
from urllib.parse import urlsplit


class OneModelGate:
    def __init__(self, app, reset_models):
        self.app, self.reset_models = app, reset_models
        self.lock = asyncio.Lock()
        self.model = None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope.get("headers", []))
            # This loopback daemon is called by the backend, never directly by
            # web pages. Reject browser origins and rebound Host names before
            # a request can load a model or consume GPU memory.
            host = headers.get(b"host")
            try:
                name = urlsplit("http://" + host.decode("ascii")).hostname if host else None
                trusted = name is None or name == "localhost" or ipaddress.ip_address(name).is_loopback
            except (ValueError, UnicodeError):
                trusted = False
            if not trusted or b"origin" in headers or headers.get(b"sec-fetch-site") in {b"cross-site", b"same-site"}:
                return await self.error(send, 403, "Direct browser access to local inference is blocked.")
        if scope["type"] != "http" or scope.get("method") != "POST":
            return await self.app(scope, receive, send)
        if scope.get("path") != "/v1/chat/completions":
            return await self.error(send, 404, "Use the local Chat Completions endpoint.")
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > 64 * 1024 * 1024:
                return await self.error(send, 413, "Local request too large.")
            if not message.get("more_body"):
                break
        try:
            model = json.loads(body)["model"]
            if not isinstance(model, str) or not model:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            return await self.error(send, 400, "A local model name is required.")
        sent = False
        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type":"http.request", "body":bytes(body), "more_body":False}
            return await receive()
        # Hold admission through the final streaming body, not just headers.
        async with self.lock:
            if self.model is not None and self.model != model:
                await asyncio.to_thread(self.reset_models)
            self.model = model
            return await self.app(scope, replay, send)

    @staticmethod
    async def error(send, status, message):
        await send({"type":"http.response.start", "status":status, "headers":[(b"content-type", b"application/json")]})
        await send({"type":"http.response.body", "body":json.dumps({"error":message}).encode()})


def main():
    from transformers.cli.serve import Serve
    class LocalServe(Serve):
        def start_server(self):
            # Serve calls this hook before uvicorn has loaded the ASGI app.
            self.server.config.app = OneModelGate(self.server.config.app, self._model_manager.shutdown)
            self.server.run()
    LocalServe(host="127.0.0.1", port=int(sys.argv[1]), model_timeout=-1,
               trust_remote_code=False, non_blocking=True)


if __name__ == "__main__":
    main()
'''
# These mappings refer to the same published family/size, not arbitrary fallback models.
OLLAMA_EQUIVALENTS = {"Qwen/Qwen3.5-4B": "qwen3.5:4b", "Qwen/Qwen3.5-9B": "qwen3.5:9b", "Qwen/Qwen3.8-27B": "qwen3.8:27b",
                      "meta-models/Muse-Glimmer-30B": "muse-glimmer:30b-q4_K_M",
                      **{preset["hf_model"]: preset["model"] for preset in CONNECTION_PRESETS}}


def inspect_model(repo: str, *, revision="main", token=None, client=None) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or ".." in repo:
        raise ValueError("Use a Hugging Face repository ID such as organisation/model.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", revision):
        raise ValueError("Invalid Hugging Face revision.")
    owned = client is None
    client = client or httpx.Client(timeout=30, follow_redirects=True)
    auth = {"Authorization": "Bearer " + token} if token else {}
    try:
        response = client.get(f"https://huggingface.co/api/models/{repo}/revision/{revision}?blobs=true", headers=auth)
        if not response.is_success:
            raise ValueError(f"Hugging Face metadata HTTP {response.status_code}; check repository access and license. No weights downloaded.")
        info = response.json()
        sha = info.get("sha", "")
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ValueError("Model metadata did not provide an immutable revision.")
        config_response = client.get(f"https://huggingface.co/{repo}/resolve/{sha}/config.json", headers=auth)
        config_response.raise_for_status()
        config = config_response.json()
        card_response = client.get(f"https://huggingface.co/{repo}/resolve/{sha}/README.md", headers=auth)
        card = card_response.text if card_response.is_success else ""
        files = info.get("siblings", [])
        weights = [f for f in files if f.get("rfilename", "").endswith(".safetensors")]
        size = sum(f.get("size", (f.get("lfs") or {}).get("size", 0)) or 0 for f in weights)
        quant = config.get("quantization_config") or {}
        # Quantized checkpoints may expand or require device-specific kernels.
        # Do not infer RAM from their compressed file size alone.
        gib = size / (1024 ** 3) if size and all(f.get("size") or (f.get("lfs") or {}).get("size") for f in weights) else None
        return {"repo": repo, "revision": sha, "model_type": config.get("model_type"),
                "architectures": config.get("architectures", []), "custom_code": bool(config.get("auto_map")),
                "max_context": (config.get("text_config") or config).get("max_position_embeddings"),
                "quantization": quant.get("quant_method"), "weights_gib": gib,
                "working_gib": (gib * 1.35 + 3) if gib and not quant else None,
                "model_card": f"https://huggingface.co/{repo}/blob/{sha}/README.md",
                "model_card_sha256": hashlib.sha256(card.encode()).hexdigest(),
                "library_name": info.get("library_name"), "pipeline_tag": info.get("pipeline_tag"),
                "license": (info.get("cardData") or {}).get("license"),
                "files": [f["rfilename"] for f in weights]}
    finally:
        if owned:
            client.close()


def route_specs(models, *, token=None):
    """Resolve an explicit HF selection before downloads or scientific inference.

    OOM/auth/network failures never trigger a different model or provider.
    runtime=transformers explicitly requests the official HF checkpoint instead
    of its reviewed Ollama counterpart.
    """
    if models is None:
        return None
    routed = []
    for item in models:
        raw = {"model": item} if isinstance(item, str) else dict(item)
        model = str(raw.get("model", ""))
        if raw.get("runtime") == "transformers" or ("/" in model and not model.startswith(("hf.co/", "ollama/")) and not ":" in model):
            if (model in OLLAMA_EQUIVALENTS and raw.get("runtime", "auto") == "auto"
                    and not raw.get("revision")):
                raw.update(model=OLLAMA_EQUIVALENTS[model], runtime="ollama", requested_hf_model=model,
                           route_reason="Reviewed Ollama counterpart available; preferred local engine. The plan names the selected quantized tag, not the original HF weights.")
            else:
                info = inspect_model(model, revision=raw.get("revision", "main"), token=token)
                raw = {**info, **raw, "revision": info["revision"], "runtime": "transformers", "hf_metadata": info,
                       "route_reason": ("Explicit Transformers runtime or HF revision; preserve the original checkpoint."
                                        if model in OLLAMA_EQUIVALENTS else
                                        "No reviewed Ollama counterpart; route this checkpoint to official Transformers serving.")}
                raw.setdefault("vision", info["pipeline_tag"] == "image-text-to-text")
                if info["custom_code"]:
                    raw["blocked_reason"] = "Model requires repository custom code. Review its pinned model card and use a separately audited local server; no code was executed."
                elif info["library_name"] not in {None, "transformers"}:
                    raw["blocked_reason"] = "The model card declares a different runtime. Follow its official local serving recipe and add a compatible endpoint."
        else:
            raw["runtime"] = "ollama"
        routed.append(raw)
    return routed


def offline_environment(cache: Path) -> dict:
    from .local_setup import managed_environment
    env = managed_environment({"models_dir": str(cache), "port": 11435})
    env.update(HF_HOME=str(cache), HF_HUB_CACHE=str(cache / "hub"), HF_HUB_OFFLINE="1",
               TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1")
    return env


def prepare_runtime(root: Path, *, install=False) -> Path:
    """Keep Python runtime dependencies in the interpreter chosen by the user."""
    from .resources import is_packaged
    configured = os.environ.get("LIQUID_AGENT_HF_PYTHON", "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        selected = str(candidate) if candidate.is_file() else shutil.which(configured)
        if not selected or not os.access(selected, os.X_OK):
            raise ValueError("LIQUID_AGENT_HF_PYTHON must point to an executable Python interpreter for the optional Hugging Face runtime.")
        python = Path(selected).absolute()
        if is_packaged() and python.resolve() == Path(sys.executable).resolve():
            raise ValueError("LIQUID_AGENT_HF_PYTHON must select a separate Python interpreter, not the LIQUID-Agent application executable.")
    elif is_packaged():
        raise ValueError("The packaged application is not a Python interpreter. For the optional Transformers runtime, set LIQUID_AGENT_HF_PYTHON to a separate compatible Python environment. Ollama and configured local endpoints remain available; no model or provider fallback was used.")
    else:
        python = Path(sys.executable).absolute()
    if install:
        subprocess.run([str(python), "-m", "pip", "install", f"transformers[serving]=={TRANSFORMERS_VERSION}", "torch>=2.6", "accelerate>=1"], check=True)
    probe = subprocess.run([str(python), "-c", "import transformers, torch; from transformers.cli.serve import Serve; print(transformers.__version__)"], capture_output=True, text=True)
    if probe.returncode or probe.stdout.strip() != TRANSFORMERS_VERSION:
        raise ValueError("HF runtime is incomplete or has a different version in the selected Python environment. Review dependency compatibility, then use --install-runtime to install it here.")
    return python


def start_server(settings: dict, *, profile: dict | None = None):
    from .local_setup import stop_managed, models_directory
    models_directory(settings["models_dir"])
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", settings["port"]))
        except OSError:
            raise ValueError("HF local server port is occupied; no existing daemon was changed.") from None
    from .resources import is_packaged
    python = Path(settings["python"]).expanduser().absolute()
    if is_packaged():
        if python.resolve() == Path(sys.executable).resolve():
            raise ValueError("The packaged application cannot run HF inference as a Python interpreter. Configure LIQUID_AGENT_HF_PYTHON to a separate compatible environment.")
        args = [str(python), "-c", _HF_SERVER_SCRIPT, str(settings["port"])]
    else:
        args = [str(python), str(Path(__file__).with_name("hf_server.py")), str(settings["port"])]
    root = Path(settings["models_dir"])
    with (root / "liquid-transformers.log").open("ab") as log:
        process = subprocess.Popen(args, env=offline_environment(root / "huggingface"), stdout=log, stderr=log)
    try:
        with httpx.Client(timeout=2, trust_env=False) as client:
            for _ in range(120):
                if process.poll() is not None:
                    raise ValueError("HF local server exited. Inspect liquid-transformers.log (architecture/device dependencies may be unavailable).")
                try:
                    if client.get(f"http://127.0.0.1:{settings['port']}/v1/models").is_success:
                        return process
                except httpx.HTTPError:
                    pass
                time.sleep(.5)
        raise ValueError("HF local server startup timed out.")
    except BaseException:
        stop_managed(process)
        raise


def provision(rows: list, root: Path, *, port: int, install_runtime: bool, token=None, progress=print) -> dict:
    from .local_setup import generation_settings, stop_managed
    python = prepare_runtime(root, install=install_runtime)
    cache = root / "huggingface"
    cache.mkdir(parents=True, exist_ok=True)
    settings = {"python": str(python), "models_dir": str(root), "port": port, "version": TRANSFORMERS_VERSION}
    old = lm.read_config().get("managed_hf")
    if old and old != settings:
        raise ValueError("Another managed HF runtime is configured; existing model storage was kept.")
    installed, failed = [], []
    for row in rows:
        if row["id"] in lm.read_config()["profiles"]:
            raise ValueError("An HF profile ID already exists; choose another ID to preserve the pinned model.")
        info = row["hf_metadata"]
        # Check the installed official runtime before downloading any weights.
        supported = subprocess.run([str(python), "-c", "from transformers.models.auto.configuration_auto import CONFIG_MAPPING_NAMES; import sys; sys.exit(0 if sys.argv[1] in CONFIG_MAPPING_NAMES else 2)", str(info.get("model_type") or "")], capture_output=True)
        if supported.returncode:
            failed.append({"id": row["id"], "model": row["model"], "error": "Architecture is not supported by the pinned Transformers runtime. No weights were downloaded; use the model card's official specialised local server."})
            continue
        progress(f"Downloading {row['model']} at {row['revision']} using the official Hugging Face client.")
        # Pass tokens only in the child environment, never argv, reports or profiles.
        env = {**os.environ, "HF_HOME": str(cache), "HF_HUB_CACHE": str(cache / "hub"), "HF_HUB_DISABLE_TELEMETRY": "1", "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1"}
        env.pop("HF_HUB_OFFLINE", None)
        env.pop("TRANSFORMERS_OFFLINE", None)
        if token:
            env["LIQUID_HF_DOWNLOAD_TOKEN"] = token
        recipe = {"repo": row["model"], "revision": row["revision"], "files": info["files"]}
        script = "from huggingface_hub import snapshot_download; import json,os,sys; p=json.loads(sys.argv[1]); snapshot_download(p['repo'], revision=p['revision'], token=os.getenv('LIQUID_HF_DOWNLOAD_TOKEN',False), allow_patterns=p['files']+['*.json','*.jinja','*.model','tokenizer.*','vocab.*','merges.txt','README.md'])"
        process = None
        try:
            subprocess.run([str(python), "-c", script, json.dumps(recipe)], env=env, check=True)
            process = start_server(settings)
            lm.save_profile({"id": row["id"], "model": row["model"] + "@" + row["revision"], "runtime": "transformers",
                             "base_url": f"http://127.0.0.1:{port}/v1", "vision": row["vision"], "context_tokens": row["context_tokens"], "timeout_seconds": 600,
                             **generation_settings(row)})
            probe = lm.probe_profile(row["id"])
            if not probe["tools_verified"]:
                raise ValueError(probe["message"])
            installed.append({"id": row["id"], "model": row["model"], "revision": row["revision"], "probe": probe})
        except (ValueError, subprocess.SubprocessError, httpx.HTTPError):
            lm.delete_profile(row["id"])
            failed.append({"id": row["id"], "model": row["model"], "error": "HF download/load/tool probe failed. See local logs; no cloud or model fallback was used."})
        finally:
            if process:
                stop_managed(process)
    data = lm.read_config()
    data["managed_hf"] = settings
    lm.write_config(data)
    return {"installed": installed, "failed": failed}

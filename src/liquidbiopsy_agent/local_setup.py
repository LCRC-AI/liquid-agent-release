"""Hardware-aware, opt-in local model provisioning; no LLM/API key is needed.

Ollama is the managed cross-platform runtime. Arbitrary other engines connect
through local profiles; architecture-specific Hugging Face code runs in those
engines, never inside the scientific Python environment.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import hmac
import json
import os
import platform
import re
import secrets
import shutil
import signal
import socket
import socketserver
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

from .agent import local_models as lm
from .local_model_catalog import preset_for_tag

GIB = 1024 ** 3
RUNTIME_VERSION = "v0.40.19"  # Official release + platform SHA256 reviewed 2026-11-28.
MIN_WORKBENCH_CONTEXT_TOKENS = 24576
CONTROL_FILE = ".liquid-ollama-control.json"
ASSETS = {
    ("Darwin", "arm64"): ("ollama-darwin.tgz", "c335802128e9ac33fc0599fa9da661c3d44fbe0dc0176bb6a2f4134386205942"),
    ("Darwin", "x86_64"): ("ollama-darwin.tgz", "c335802128e9ac33fc0599fa9da661c3d44fbe0dc0176bb6a2f4134386205942"),
    ("Linux", "x86_64"): ("ollama-linux-amd64.tar.zst", "8eb99f9dd91c82f4c51a2c891415bfbdf07bd43f627d82514c47dfd613d2070f"),
    ("Linux", "arm64"): ("ollama-linux-arm64.tar.zst", "29e1dd8826628d73c49655b497c70cb3f3c40f7d0d43ca8f8a150a4e6e4dbc72"),
    ("Windows", "x86_64"): ("ollama-windows-amd64.zip", "0114b9f103d783b96f14390cf7f11d0fa360040b3ee9941f370fdee503cca308"),
    ("Windows", "arm64"): ("ollama-windows-arm64.zip", "8f082879da3dca04b04941f4a1f949a1f5ac760bd4ee94461bae42947492c491"),
}
# Conservative single-user estimates, not measured device certifications. The
# chosen engine must still pass a synthetic function-call probe after download.
RECOMMENDATIONS = [
    {"model": "qwen3.8:27b", "weights_gib": 18.0, "working_gib": 24.0, "vision": True,
     "model_card": "https://huggingface.co/Qwen/Qwen3.8-27B", "reviewed_on": "2026-09-23", "max_context": 262144},
    {"model": "qwen3.5:9b", "weights_gib": 7.0, "working_gib": 12.0, "vision": True,
     "model_card": "https://huggingface.co/Qwen/Qwen3.5-9B", "reviewed_on": "2026-09-23", "max_context": 262144},
    {"model": "qwen3.5:4b", "weights_gib": 3.5, "working_gib": 7.0, "vision": True,
     "model_card": "https://huggingface.co/Qwen/Qwen3.5-4B", "reviewed_on": "2026-09-23", "max_context": 262144},
]
# Explicit opt-in: do not change the existing automatic recommendations. Reviewed
# 2026-09-23 against Meta's model card/cookbook and Ollama's official manifest.
# Q4_K_M includes 16,756,681,056 bytes of text weights + 1,400,328,928 bytes of
# vision weights (~16.91 GiB); the 22 GiB working estimate reserves ~5 GiB for
# context/vision/runtime at 64K (hybrid sliding/global attention, 2 KV heads).
# This is a capacity estimate, not a benchmark.
MUSE_MODEL = "muse-glimmer:30b-q4_K_M"
MUSE_TAGS = {MUSE_MODEL, "muse-glimmer:30b", "muse-glimmer:latest", "muse-glimmer"}
MUSE_SPEC = {
    "model": MUSE_MODEL, "weights_gib": 17.0, "working_gib": 22.0,
    "vision": True, "context_tokens": 65536, "max_context": 131072,
    "estimate_context_tokens": 65536,
    "max_output_tokens": 8192, "timeout_seconds": 900,
    "request_options": {"temperature": 1.0, "top_p": 0.95, "reasoning_effort": "high"},
    # top_k=64 is inherited from the official Ollama model parameters; it is not
    # an OpenAI-compatible request option in this Ollama release.
    "min_ollama_version": "0.32.7",
    "model_card": "https://huggingface.co/meta-models/Muse-Glimmer-30B",
    "runtime_recipe": "https://github.com/meta-models/meta-oss-cookbook/blob/main/inference-server/ollama.md",
    "reviewed_on": "2026-09-23",
}


def display_name(model: str) -> str:
    """Human-facing name for reviewed managed models; never used for routing."""
    preset = preset_for_tag(model)
    return preset["display_name"] if preset else lm.model_display_name(identifier=model, model=model)


def generation_settings(spec: dict) -> dict:
    """Carry reviewed/user settings into both managed inference profiles."""
    settings = {key: spec[key] for key in ("max_output_tokens", "timeout_seconds", "request_options") if key in spec}
    if "ollama_request_options" in spec and spec.get("runtime") == "ollama":
        settings["request_options"] = spec["ollama_request_options"]
    return settings


def command_output(args):
    try:
        return subprocess.check_output(args, text=True, timeout=8, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def detect_hardware() -> dict:
    system = platform.system()
    machine = {"AMD64": "x86_64", "aarch64": "arm64", "ARM64": "arm64"}.get(platform.machine(), platform.machine())
    total, available = 0, None
    if system == "Darwin":
        total = int(command_output(["sysctl", "-n", "hw.memsize"]) or 0)
    elif system == "Linux":
        try:
            values = {k: int(v.split()[0]) * 1024 for k, v in (line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())}
            total, available = values.get("MemTotal", 0), values.get("MemAvailable")
        except (OSError, ValueError):
            pass
    elif system == "Windows":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in
                ("total", "available", "total_page", "available_page", "total_virtual", "available_virtual", "extended")]
        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            total, available = status.total, status.available
    gpus = []
    for line in command_output(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"]).splitlines():
        try:
            name, size, free = line.rsplit(",", 2)
            gpus.append({"name": name.strip(), "memory_gib": float(size) / 1024, "free_gib": float(free) / 1024})
        except ValueError:
            continue
    version = platform.mac_ver()[0] if system == "Darwin" else platform.version()
    if available is None:
        import psutil
        memory = psutil.virtual_memory()
        total, available = memory.total, memory.available
    supported = (system, machine) in ASSETS
    if system == "Darwin":
        supported = supported and bool(version) and int(version.split(".")[0]) >= 14
    if system == "Windows":
        parts = version.split(".")
        supported = supported and len(parts) >= 3 and int(parts[2]) >= 19045
    return {"system": system, "machine": machine, "os_version": version, "memory_gib": round(total / GIB, 2),
            "available_gib": round(available / GIB, 2) if available is not None else None,
            "unified_memory": system == "Darwin" and machine == "arm64", "gpus": gpus,
            "runtime_supported": supported}


def memory_budget(hardware: dict) -> tuple[float, str]:
    total = hardware["memory_gib"]
    if hardware.get("gpus"):
        return max(0, max(min(g["memory_gib"] * .85, g["free_gib"] - 1) for g in hardware["gpus"])), "GPU"
    budget = max(0, total - max(5, total * .3))
    if hardware.get("available_gib") is not None:
        budget = min(budget, max(0, hardware["available_gib"] - 2))
    return budget, "unified memory" if hardware.get("unified_memory") else "CPU memory (slower)"


def model_spec(value) -> dict:
    if not isinstance(value, (str, dict)):
        raise ValueError("Each model entry must be a model name or a JSON object.")
    raw = {"model": value} if isinstance(value, str) else dict(value)
    name = str(raw.get("model", ""))
    if (not name or len(name) > 240 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@+-]*", name)
            or ".." in name or re.search(r"(?:^|[:/-])cloud(?:$|[:/-])", name, re.I)):
        raise ValueError("Use a local Ollama model tag or supported hf.co GGUF reference, without a cloud tag.")
    from .hf_gguf import catalog, retired_reason
    known = MUSE_SPEC if name in MUSE_TAGS else preset_for_tag(name)
    if not known:
        known = next((p for p in [*RECOMMENDATIONS, *catalog()] if p["model"] == name), {})
    spec = {**known, **raw}
    if known.get("expanded_managed") and "request_options" in raw and "ollama_request_options" not in raw:
        # A CLI model list may explicitly override the preset's generation settings.
        spec["ollama_request_options"] = raw["request_options"]
    if retired_reason(name):
        spec["blocked_reason"] = retired_reason(name)
    if spec.get('hf_file'):
        if not known.get('hf_file') or any(spec.get(key) != known[key] for key in
                ('hf_repo', 'hf_file', 'revision', 'sha256', 'download_bytes', 'weights_gib', 'working_gib', 'estimate_context_tokens', 'vision', 'runtime')):
            raise ValueError('Installer HF downloads must match the reviewed file, revision, checksum and memory estimate.')
    spec.setdefault("id", "local-" + hashlib.sha256(name.encode()).hexdigest()[:12])
    spec.setdefault("context_tokens", 32768)
    spec.setdefault("vision", False)
    spec.setdefault("runtime", "ollama")
    if spec["runtime"] not in {"ollama", "transformers"}:
        raise ValueError("Managed setup supports Ollama or the official Transformers fallback.")
    for field in ("weights_gib", "working_gib"):
        value = spec.get(field)
        if value is not None and (not isinstance(value, (int, float)) or not 0 < value < 100000):
            raise ValueError(f"{field} must be a positive finite memory estimate in GiB.")
    estimate_context = spec.get("estimate_context_tokens", 32768)
    if not isinstance(estimate_context, int) or isinstance(estimate_context, bool) or not 4096 <= estimate_context <= 1048576:
        raise ValueError("estimate_context_tokens must be an integer between 4096 and 1048576.")
    lm.validate_profile({"id": spec["id"], "model": name, "context_tokens": spec["context_tokens"],
                         "vision": spec["vision"], **generation_settings(spec)})
    return spec


def make_plan(hardware: dict, models: list | None, *, disk_free_gib: float) -> dict:
    budget, device = memory_budget(hardware)
    requested = models if models is not None else [next((p for p in RECOMMENDATIONS if p["working_gib"] <= budget), RECOMMENDATIONS[-1])]
    rows, seen = [], set()
    remaining = max(0, disk_free_gib - 6)  # Runtime, temporary files and filesystem reserve.
    for item in requested:
        spec = model_spec(item)
        if spec["id"] in seen:
            raise ValueError("Each local model profile ID must be unique.")
        seen.add(spec["id"])
        weights, working = spec.get("weights_gib"), spec.get("working_gib")
        estimated_working = None
        if weights is not None and working is not None and working >= weights:
            context_ratio = spec["context_tokens"] / spec.get("estimate_context_tokens", 32768)
            estimated_working = (working * context_ratio if context_ratio >= 1 else
                                 weights + (working - weights) * max(.25, context_ratio))
        reason = spec.get("blocked_reason")
        if reason:
            pass
        elif not hardware.get("runtime_supported"):
            reason = "Managed runtime is not available for this OS/CPU/version (macOS 14+ or Windows 10 22H2+ required). Connect an existing compatible server instead."
        elif spec["runtime"] == "transformers" and not spec.get("hf_metadata"):
            reason = "Resolve this HF model through setup before provisioning it."
        elif isinstance(spec.get("max_context"), int) and spec["context_tokens"] > spec["max_context"]:
            reason = "Requested context exceeds the model card/configuration limit. Reduce context or choose another model."
        elif spec["context_tokens"] < MIN_WORKBENCH_CONTEXT_TOKENS:
            reason = (f"The full Liquid Agent workbench needs at least {MIN_WORKBENCH_CONTEXT_TOKENS} context tokens "
                      "for its instructions and scientific tools; a short model probe alone is insufficient.")
        elif weights is None or working is None:
            reason = "Memory requirements are unknown. Supply weights_gib and working_gib in the model list after checking its quantized model card; not downloaded."
        elif working < weights:
            reason = "working_gib must include weights, context cache and runtime overhead."
        elif estimated_working > budget:
            reason = f"Estimated working memory exceeds the {budget:.1f} GiB {device} budget; not downloaded. Reduce context, use a smaller quantization/model, or free resources."
        elif weights * (2.3 if spec.get('hf_file') else 1.2) > remaining:
            reason = "Insufficient free space for this model plus the previously selected downloads."
        if reason is None:
            remaining -= weights * (2.3 if spec.get('hf_file') else 1.2)
        rows.append({**spec, "estimated_working_gib": round(estimated_working, 2) if estimated_working is not None else None,
                     "eligible": reason is None, "reason": reason or "Estimated fit; synthetic load/tool test is still required."})
    return {"hardware": hardware, "device": device, "memory_budget_gib": round(budget, 2), "models": rows,
            "mode": "one model loaded at a time", "estimated_only": True,
            "skill": "default:local-model-setup", "runtime_version": RUNTIME_VERSION}


def models_directory(value: str, *, create=False) -> Path:
    if not value or not Path(value).expanduser().is_absolute():
        raise ValueError("Choose an absolute model storage directory, including its drive or volume.")
    path = Path(value).expanduser().resolve()
    # Never recreate an absent mounted disk as an ordinary directory.
    if path.parts[:2] == ("/", "Volumes") and (len(path.parts) < 3 or not Path(*path.parts[:3]).is_mount()):
        raise ValueError("The selected macOS data volume is not mounted.")
    if create:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=path):
            pass
    return path


def disk_free(path: Path) -> float:
    while not path.exists() and path != path.parent:
        path = path.parent
    return shutil.disk_usage(path).free / GIB


def safe_extract(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    def target(name):
        result = (root / name).resolve()
        if "\\" in name or not result.is_relative_to(root) or Path(name).is_absolute():
            raise ValueError("Unsafe runtime archive path.")
        return result
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as bundle:
            for item in bundle.infolist():
                target(item.filename)
                if (item.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Runtime ZIP contains an unsupported symbolic link.")
            bundle.extractall(root)
    else:
        import contextlib
        with contextlib.ExitStack() as stack:
            if archive.suffix == ".zst":
                try:
                    import zstandard
                except ImportError:
                    raise ValueError("Install the local extra in your chosen environment: python -m pip install -e '.[local]'") from None
                reader = stack.enter_context(zstandard.ZstdDecompressor().stream_reader(stack.enter_context(archive.open("rb"))))
                bundle = stack.enter_context(tarfile.open(fileobj=reader, mode="r|"))
            else:
                bundle = stack.enter_context(tarfile.open(archive, "r:gz"))
            for item in bundle:
                path = target(item.name)
                if item.issym():
                    link = (path.parent / item.linkname).resolve()
                    if not link.is_relative_to(root):
                        raise ValueError("Unsafe runtime archive link.")
                elif not (item.isfile() or item.isdir()):
                    raise ValueError("Unsupported runtime archive entry.")
                bundle.extract(item, root, filter="data")


def install_runtime(root: Path, hardware: dict, progress=print, *, checkpoint=None) -> Path:
    name, expected = ASSETS[(hardware["system"], hardware["machine"])]
    dest = root / "runtime" / RUNTIME_VERSION
    binary_name = "ollama.exe" if hardware["system"] == "Windows" else "ollama"
    candidates = [Path("bin") / binary_name, Path(binary_name)]
    if (dest / ".verified-sha256").is_file() and (dest / ".verified-sha256").read_text() == expected:
        for binary in candidates:
            if (dest / binary).is_file():
                return dest / binary
    progress(f"Downloading official Ollama {RUNTIME_VERSION} for {hardware['system']}/{hardware['machine']}.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".runtime-", dir=dest.parent) as temporary:
        archive = Path(temporary) / name
        digest = hashlib.sha256()
        with httpx.Client(timeout=120, follow_redirects=True) as client, client.stream("GET", f"https://github.com/ollama/ollama/releases/download/{RUNTIME_VERSION}/{name}") as response:
            response.raise_for_status()
            with archive.open("wb") as stream:
                for chunk in response.iter_bytes(1024 * 1024):
                    if checkpoint is not None:
                        checkpoint()
                    digest.update(chunk)
                    stream.write(chunk)
        if digest.hexdigest() != expected:
            raise ValueError("Runtime checksum mismatch; nothing was installed.")
        unpacked = Path(temporary) / "unpacked"
        safe_extract(archive, unpacked)
        binary = next((name for name in candidates if (unpacked / name).is_file()), None)
        if binary is None:
            raise ValueError("Official runtime archive did not contain the expected executable.")
        if dest.exists():
            raise ValueError("Unverified runtime directory already exists. Move it aside before reinstalling.")
        executable = unpacked / binary
        executable.chmod(executable.stat().st_mode | 0o700)
        (unpacked / ".verified-sha256").write_text(expected)
        os.replace(unpacked, dest)
    return dest / binary


def managed_environment(settings: dict) -> dict:
    # The owned daemon must never inherit proxy settings or cloud provider keys.
    env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "USER", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "SystemRoot", "WINDIR", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "LANG", "CUDA_VISIBLE_DEVICES"}}
    # Ollama writes a signing key to its home on first launch. Keep that key
    # inside the installer-owned model directory so a model purge can remove it
    # without touching an unrelated ~/.ollama or Windows user profile.
    runtime_home = Path(settings["models_dir"]) / 'runtime-home'
    runtime_home.mkdir(mode=0o700, parents=True, exist_ok=True)
    env['USERPROFILE' if os.name == 'nt' else 'HOME'] = str(runtime_home)
    env.update(OLLAMA_MODELS=settings["models_dir"], OLLAMA_HOST=f"127.0.0.1:{settings['port']}",
               OLLAMA_NO_CLOUD="1", OLLAMA_MAX_LOADED_MODELS="1", OLLAMA_NUM_PARALLEL="1", OLLAMA_CONTEXT_LENGTH="32768")
    return env


def start_managed(settings: dict):
    models_directory(settings["models_dir"], create=True)
    # Never attach to an unknown existing daemon: its storage and cloud policy
    # cannot be proved from a successful /api/version request.
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", settings["port"]))
        except OSError:
            raise ValueError("Managed Ollama port is occupied. Stop that server or select a different --port; no existing daemon was changed.") from None
    root = Path(settings["models_dir"])
    log = (root / "liquid-ollama.log").open("ab")
    kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    process = subprocess.Popen([settings["binary"], "serve"], env=managed_environment(settings), stdout=log, stderr=log, **kwargs)
    log.close()
    url = f"http://127.0.0.1:{settings['port']}"
    try:
        with httpx.Client(timeout=2, trust_env=False) as client:
            for _ in range(60):
                if process.poll() is not None:
                    raise ValueError("Managed Ollama exited. Inspect liquid-ollama.log in the model directory.")
                try:
                    response = client.get(url + "/api/version")
                    if response.is_success:
                        verify_server_version(lm.check_http(response).get("version"), pinned=settings.get("runtime_version"))
                        return process
                except httpx.RequestError:
                    pass
                time.sleep(.5)
        raise ValueError("Managed Ollama did not become ready within 30 seconds.")
    except BaseException:
        stop_managed(process)
        raise


def stop_managed(process):
    if process.poll() is None:
        if os.name == "nt":
            # Ollama's runner is a child process and survives terminate() on Windows.
            result = subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=subprocess.CREATE_NO_WINDOW, check=False)
            if result.returncode == 0:
                process.wait(timeout=5)
                return
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def request_managed_ollama_stop() -> bool:
    """Ask this installation's managed server to exit; never kill a process by name.

    A separately installed or user-started Ollama has no authenticated control
    endpoint and is left alone. The control file contains no cloud credentials.
    """
    try:
        managed = lm.read_config().get("managed") or {}
        if not managed.get("models_dir"):
            return False
        path = lm.config_path().parent / CONTROL_FILE
        if path.is_symlink():
            return False
        control = json.loads(path.read_text(encoding="utf-8"))
        port, token = control.get("port"), control.get("token")
        if not isinstance(port, int) or not 1024 <= port <= 65535 or not isinstance(token, str) or len(token) != 64:
            return False
        with httpx.Client(timeout=2, trust_env=False) as client:
            response = client.post(f"http://127.0.0.1:{port}/stop", headers={"Authorization": f"Bearer {token}"})
        return response.status_code == 200
    except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError):
        return False


def _owned_control_server(stop_event: threading.Event, token: str) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            supplied = self.headers.get("Authorization", "")
            if self.path != "/stop" or not hmac.compare_digest(supplied, f"Bearer {token}"):
                self.send_error(403)
                return
            self.send_response(200)
            self.end_headers()
            stop_event.set()

        def log_message(self, *_args):
            return

    class LoopbackControlServer(ThreadingHTTPServer):
        def server_bind(self):
            # Bind the numeric loopback address without waiting for reverse DNS.
            socketserver.TCPServer.server_bind(self)
            self.server_name, self.server_port = self.server_address[:2]

    return LoopbackControlServer(("127.0.0.1", 0), Handler)


def _write_control_file(path: Path, payload: dict) -> None:
    fd, temporary = tempfile.mkstemp(prefix=".liquid-control-", dir=path.parent)
    try:
        if os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def ollama_alias(row: dict) -> str:
    identity = json.dumps([row["id"], row["model"], row["context_tokens"]])
    # Keep the model-specific prefix recognisable in the menu.
    prefix = "liquid-muse-glimmer-" if row["model"] in MUSE_TAGS else "liquid-"
    # Ollama v0.34.2 accepts an alias tagged :local at create time but resolves
    # /api/show and inference requests for that tag as :latest (HTTP 404).
    return prefix + hashlib.sha256(identity.encode()).hexdigest()[:20] + ":managed"


def verify_server_version(version: str | None, *, minimum: str | None = None, pinned: str | None = None) -> None:
    version = str(version or "").removeprefix("v")
    if pinned and pinned != "user-installed" and version != pinned.removeprefix("v"):
        raise ValueError(f"The running Ollama server reports {version or 'an unknown version'}; the selected installation uses {pinned}. "
                         "Stop the other server or select its own local profile.")
    if not minimum:
        return
    # Unknown and prerelease builds need explicit verification; do not download
    # large weights into a daemon that cannot load this architecture.
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if not match or tuple(map(int, match.groups())) < tuple(map(int, minimum.split("."))):
        raise ValueError(f"This model requires stable Ollama {minimum} or later. Update Ollama or use --install-runtime; no weights were downloaded.")


def check_runtime_version(client: httpx.Client, port: int, minimum: str) -> None:
    data = lm.check_http(client.get(f"http://127.0.0.1:{port}/api/version"))
    verify_server_version(data.get("version"), minimum=minimum)


def same_managed_installation(previous: dict, current: dict) -> bool:
    """Allow an official binary upgrade in place, preserving the existing model store and port."""
    if not previous or previous == current:
        return True
    old_version = str(previous.get("runtime_version") or "")
    if current["runtime_version"] != RUNTIME_VERSION or not re.fullmatch(r"v\d+\.\d+\.\d+", old_version):
        return False
    if tuple(map(int, old_version[1:].split("."))) > tuple(map(int, RUNTIME_VERSION[1:].split("."))):
        return False
    if previous.get("models_dir") != current["models_dir"] or previous.get("port") != current["port"]:
        return False
    old_binary = Path(previous.get("binary") or "")
    store = Path(current["models_dir"])
    # CLI keeps binaries inside its model store; Web keeps them one level above.
    roots = [store / "runtime" / old_version, store.parent / "runtime" / old_version]
    return any(old_binary == base / relative for base in roots for relative in
               ("ollama", "bin/ollama", "ollama.exe", "bin/ollama.exe"))


def provision(plan: dict, directory: Path, *, port=11435, install_engine=False, progress=print) -> dict:
    rows = [dict(row) for row in plan["models"]]
    eligible = [row for row in rows if row["eligible"] and row.get("runtime", "ollama") == "ollama"]
    hf_rows = [row for row in rows if row["eligible"] and row.get("runtime") == "transformers"]
    hf_result = {"installed": [], "failed": []}
    if hf_rows:
        from .hf_local import provision as provision_hf
        directory = models_directory(str(directory), create=True)
        hf_result = provision_hf(hf_rows, directory, port=port + 1, install_runtime=install_engine, token=os.getenv("HF_TOKEN"), progress=progress)
    if not eligible:
        result = {"models": rows, **hf_result, "skipped": len(rows) - len(hf_rows)}
        if hf_rows:
            (directory / "liquid-local-install-report.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result
    directory = models_directory(str(directory), create=True)
    for row in eligible:
        previous = lm.read_config()["profiles"].get(row["id"])
        if previous:
            raise ValueError(f"Profile {row['id']} already exists. Existing model pins are not overwritten; use a different ID or update the profile explicitly.")
    binary = install_runtime(directory, plan["hardware"], progress) if install_engine else shutil.which("ollama")
    if not binary:
        raise ValueError("Ollama is not installed. Add --install-runtime to download the verified runtime, or install Ollama yourself.")
    managed = {"binary": str(binary), "models_dir": str(directory), "port": port, "runtime_version": RUNTIME_VERSION if install_engine else "user-installed"}
    previous_managed = lm.read_config().get("managed", {})
    if not same_managed_installation(previous_managed, managed):
        raise ValueError("A different managed runtime is already configured. Keep its directory/port or use an external server profile; existing model storage is not relocated.")
    process = start_managed(managed)
    installed, failed = hf_result["installed"], hf_result["failed"]
    previous_install_count = len(installed)
    try:
        with httpx.Client(timeout=httpx.Timeout(600, connect=10), trust_env=False, follow_redirects=False) as client:
            for row in eligible:
                try:
                    if row.get("min_ollama_version"):
                        check_runtime_version(client, port, row["min_ollama_version"])
                    if disk_free(directory) < row["weights_gib"] * (2.3 if row.get('hf_file') else 1.2) + 2:
                        raise ValueError("Free disk space changed; this download was skipped.")
                    progress(f"Downloading {row['model']} to {directory}.")
                    if row.get('hf_file'):
                        from .hf_gguf import download
                        model_file = download(row, directory, progress=progress)
                        blob = 'sha256:' + row['sha256']
                        with model_file.open('rb') as stream:
                            response = client.post(f'http://127.0.0.1:{port}/api/blobs/{blob}', content=iter(lambda: stream.read(1024 * 1024), b''))
                            response.raise_for_status()
                        source = {'files': {row['hf_file']: blob}}
                    else:
                        source = {'from': row['model']}
                    success = False
                    last_progress = 0
                    if row.get('hf_file'):
                        success = True
                    else:
                        with client.stream("POST", f"http://127.0.0.1:{port}/api/pull", json={"model": row["model"], "stream": True}) as response:
                            response.raise_for_status()
                            for line in response.iter_lines():
                                if not line:
                                    continue
                                event = json.loads(line)
                                if event.get("error"):
                                    raise ValueError("Ollama could not download this model; check its tag, license/access requirements and runtime compatibility.")
                                success = event.get("status") == "success"
                                if time.monotonic() - last_progress >= 5:
                                    progress(f"  {event.get('status', 'Downloading')} {event.get('completed', 0)}/{event.get('total', 0)} bytes")
                                    last_progress = time.monotonic()
                    if not success:
                        raise ValueError("Model download ended without a success receipt.")
                    # Bind the planned context to a distinct owned Ollama alias.
                    alias = ollama_alias(row)
                    parameters = {**row.get("ollama_parameters", {}), "num_ctx": row["context_tokens"]}
                    created = client.post(f"http://127.0.0.1:{port}/api/create", json={"model": alias, **source, "parameters": parameters, "stream": False})
                    if lm.check_http(created).get("status") != "success":
                        raise ValueError("Could not bind the planned context size to the local model.")
                    profile = {"id": row["id"], "model": alias, "display_name": display_name(row["model"]),
                               "base_url": f"http://127.0.0.1:{port}/v1",
                               "runtime": "ollama", "vision": row["vision"], "context_tokens": row["context_tokens"],
                               **generation_settings(row)}
                    lm.save_profile(profile)
                    # Small models can miss a synthetic tool call during their
                    # first load. Require one complete round trip, allowing a
                    # few independent attempts before rejecting the install.
                    for _ in range(3):
                        probe = lm.probe_profile(row["id"])
                        if probe["tools_verified"]:
                            break
                    if not probe["tools_verified"]:
                        raise ValueError(probe["message"])
                    installed.append({"id": row["id"], "model": row["model"], "probe": probe})
                except (ValueError, httpx.HTTPError) as exc:
                    lm.delete_profile(row["id"])
                    failed.append({"id": row["id"], "model": row["model"], "error": str(exc) if isinstance(exc, ValueError) else "Local download or inference request failed; no fallback was used."})
                    progress(f"Skipped {row['model']}: {failed[-1]['error']}")
                finally:
                    try:
                        client.post(f"http://127.0.0.1:{port}/api/generate", json={"model": ollama_alias(row), "keep_alive": 0})
                    except httpx.HTTPError:
                        pass
        if len(installed) > previous_install_count:
            with lm._LOCK:
                data = lm.read_config()
                data["managed"] = managed
                lm.write_config(data)
    finally:
        stop_managed(process)
    result = {"models": rows, "installed": installed, "failed": failed, "skipped": len(rows) - len(eligible) - len(hf_rows)}
    (directory / "liquid-local-install-report.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def serve(runtime="ollama") -> int:
    managed = lm.read_config().get("managed_hf" if runtime == "transformers" else "managed")
    if not managed:
        raise ValueError("No managed local runtime. Run local-models setup first or start your external engine.")
    if runtime == "transformers":
        from .hf_local import start_server
        process = start_server(managed)
    else:
        process = start_managed(managed)
    stop_event = threading.Event()
    control_server = None
    control_thread = None
    control_path = None
    control_token = None
    old_handlers = {}
    try:
        if runtime == "ollama":
            control_token = secrets.token_hex(32)
            control_server = _owned_control_server(stop_event, control_token)
            control_thread = threading.Thread(target=control_server.serve_forever, name="liquid-ollama-control", daemon=True)
            control_thread.start()
            from liquidbiopsy_agent.user_storage import private_directory
            control_path = private_directory(lm.config_path().parent) / CONTROL_FILE
            _write_control_file(control_path, {"port": control_server.server_port, "token": control_token, "pid": os.getpid()})
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                old_handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, lambda _signum, _frame: stop_event.set())
        stop_advice = "Closing the Web workspace or pressing Ctrl+C" if runtime == "ollama" else "Pressing Ctrl+C"
        print(f"Local models ready at http://127.0.0.1:{managed['port']}/v1. {stop_advice} stops this owned server.")
        while not stop_event.is_set():
            try:
                return process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                continue
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        for sig, handler in old_handlers.items():
            signal.signal(sig, handler)
        if control_server is not None:
            control_server.shutdown()
            control_server.server_close()
        if control_thread is not None:
            control_thread.join(timeout=2)
        if control_path is not None:
            try:
                current = json.loads(control_path.read_text(encoding="utf-8"))
                if current.get("token") == control_token:
                    control_path.unlink()
            except (OSError, ValueError):
                pass
        stop_managed(process)


def _download_profile_metadata() -> dict:
    """Read only IDs/runtime metadata; never decrypt or migrate credentials."""
    path = lm.config_path()
    if path.is_symlink():
        raise ValueError("Existing local model configuration is linked and was preserved.")
    try:
        before = path.lstat()
    except FileNotFoundError:
        return {"profiles": {}, "managed": {}}
    if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > 32 * 1024 * 1024
            or (os.name != "nt" and (before.st_uid != os.getuid() or before.st_mode & 0o077))):
        raise ValueError("Existing local model configuration is not an owned ordinary file and was preserved.")
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
            opened = os.fstat(stream.fileno())
            if (opened.st_dev, opened.st_ino, opened.st_mtime_ns, opened.st_ctime_ns) != (
                    before.st_dev, before.st_ino, before.st_mtime_ns, before.st_ctime_ns):
                raise ValueError("Existing local model configuration changed before the read.")
            data = json.load(stream)
    except (OSError, ValueError):
        raise ValueError("Existing local model configuration is unreadable and was preserved.") from None
    after = path.lstat()
    if (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_ctime_ns) != (
            after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns):
        raise ValueError("Existing local model configuration changed during the read and was preserved.")
    if (not isinstance(data, dict) or type(data.get("version")) is not int or data.get("version") != 1 or not isinstance(data.get("profiles"), dict)
            or not isinstance(data.get("managed", {}), dict)
            or any(not isinstance(identifier, str) or not isinstance(profile, dict)
                   or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", identifier)
                   or profile.get("id") != identifier for identifier, profile in data["profiles"].items())):
        raise ValueError("Existing local model configuration is malformed and was preserved.")
    return {"profiles": dict.fromkeys(data["profiles"]), "managed": data.get("managed", {})}


def reviewed_download_plan(models: list[str], models_dir: str) -> dict:
    """Plan reviewed file acquisition, never inference or arbitrary model input."""
    from .local_model_downloads import _catalog_specs
    from .user_storage import config_root

    catalog = {row["model"]: row for row in _catalog_specs()}
    if (not isinstance(models, list) or not models or len(models) > len(catalog)
            or any(not isinstance(tag, str) for tag in models) or len(set(models)) != len(models)):
        raise ValueError(f"Choose unique reviewed model tags (1–{len(catalog)} entries).")
    if any(not isinstance(tag, str) or tag not in catalog for tag in models):
        raise ValueError("Only reviewed local model catalog tags can be downloaded.")
    if not isinstance(models_dir, str) or not models_dir:
        raise ValueError("Choose the current user-data models directory.")
    requested = Path(models_dir).expanduser()
    root = config_root()
    expected = root / "models"
    if not requested.is_absolute() or ".." in requested.parts or requested != expected:
        raise ValueError("Reviewed downloads must use the current user-data models directory.")
    for path in (expected, *expected.parents):
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError("Reviewed model storage cannot contain linked or non-directory ancestors.")
    data = _download_profile_metadata()
    profiles = data.get("profiles", {})
    managed = data.get("managed", {})
    if not isinstance(profiles, dict) or not isinstance(managed, dict):
        raise ValueError("Existing local model configuration was preserved; restore it before downloading.")
    existing = set(profiles)
    specs = [catalog[tag] for tag in models]
    missing = [row for row in specs if row["id"] not in existing]
    # An existing user/private runtime is not permission to overwrite its store.
    if missing and managed:
        executable = "ollama.exe" if os.name == "nt" else "ollama"
        binaries = {str(expected / "runtime" / RUNTIME_VERSION / executable),
                    str(expected / "runtime" / RUNTIME_VERSION / "bin" / executable)}
        if (set(managed) != {"binary", "models_dir", "port", "runtime_version"}
                or managed.get("models_dir") != str(expected / "ollama")
                or managed.get("port") != 11435 or managed.get("runtime_version") != RUNTIME_VERSION
                or not isinstance(managed.get("binary"), str) or managed.get("binary") not in binaries):
            raise ValueError("Existing managed runtime uses a different store, port or version and was preserved. "
                             "Use the application's Models page to review its configuration.")
    hardware = detect_hardware()
    free = disk_free(expected)
    required = 6 + sum(float(row["weights_gib"]) * 1.2 for row in missing) if missing else 0
    platform_ok = hardware.get("runtime_supported") is True and hardware.get("system") in {"Darwin", "Linux", "Windows"}
    space_ok = free >= required
    rows = []
    for spec in specs:
        registered = spec["id"] in existing
        reason = ("Already registered; its existing profile and files are preserved." if registered else
                  "Managed downloads are not supported on this OS/CPU/version." if not platform_ok else
                  "Insufficient free disk space for the complete selected download set." if not space_ok else
                  "Files can be downloaded; memory is checked only when explicitly selecting inference.")
        rows.append({"model": spec["model"], "id": spec["id"], "eligible": registered or (platform_ok and space_ok),
                     "already_registered": registered, "weights_gib": spec["weights_gib"], "reason": reason})
    return {"type": "plan", "operation": "download_only", "models_dir": str(expected), "models": rows,
            "required_free_gib": round(required, 3), "disk_free_gib": round(free, 3),
            "already_registered": [{"id": row["id"], "model": row["model"]} for row in rows if row["already_registered"]],
            "memory_admission_performed": False, "inference_started": False}


def download_reviewed_models(models: list[str], models_dir: str, *, dry_run: bool = False, yes: bool = False) -> int:
    """Installer bridge to the same resumable downloader used by the Web page."""
    from .local_model_downloads import LocalModelDownloadManager

    def emit(value):
        print(json.dumps(value, ensure_ascii=False), flush=True)

    plan = reviewed_download_plan(models, models_dir)
    emit(plan)
    if dry_run:
        return 0
    if not yes:
        raise ValueError("Review --dry-run, then use --yes to authorize these file downloads.")
    if not all(row["eligible"] for row in plan["models"]):
        raise ValueError("The complete selected download set failed platform or disk checks; nothing was downloaded.")
    missing = [row for row in plan["models"] if not row["already_registered"]]
    result = {"type": "result", "operation": "download_only", "installed": [], "failed": [],
              "skipped": len(plan["already_registered"]), "already_registered": plan["already_registered"],
              "inference_started": False, "partial_downloads_preserved": True}
    if not missing:
        emit(result)
        return 0
    # Dry runs never construct the manager (its constructor persists state).
    # The production bridge cannot honor the Web test-download environment.
    manager = LocalModelDownloadManager(test_mode=False)
    handlers = {}
    current = None
    interrupted = False
    try:
        if threading.current_thread() is threading.main_thread():
            def interrupt(_number, _frame):
                raise KeyboardInterrupt
            for number in (signal.SIGINT, signal.SIGTERM):
                handlers[number] = signal.getsignal(number)
                signal.signal(number, interrupt)
        for row in missing:
            current = row
            manager.start(row["id"])
            previous = None
            while True:
                snapshots = manager.catalog()["models"]
                snapshot = next((item for item in snapshots if item["id"] == row["id"]), None)
                if snapshot is None:
                    raise ValueError("The reviewed download manager returned no selected model state.")
                progress = {"type": "progress", "operation": "download_only", "id": row["id"], "model": row["model"],
                            "status": snapshot.get("status"), "completed_bytes": snapshot.get("completed_bytes", 0),
                            "total_bytes": snapshot.get("total_bytes", 0)}
                if progress != previous:
                    emit(progress)
                    previous = progress
                if snapshot.get("status") == "installed" and snapshot.get("installed") is True:
                    if row["id"] not in lm.read_config().get("profiles", {}):
                        raise ValueError("Downloaded files did not register the expected stable model identity.")
                    result["installed"].append({"id": row["id"], "model": row["model"]})
                    break
                if snapshot.get("status") in {"failed", "paused", "not_installed"}:
                    raise ValueError("Optional model download did not finish; existing files and partial downloads were preserved.")
                time.sleep(.2)
    except KeyboardInterrupt:
        interrupted = True
        result["failed"].append({"id": current["id"] if current else None, "reason": "Download interrupted; partial files were preserved."})
    except (ValueError, OSError, httpx.HTTPError, subprocess.SubprocessError):
        result["failed"].append({"id": current["id"] if current else None, "reason": "Download failed; existing profiles and partial files were preserved."})
    finally:
        # shutdown marks active transfers preserve-on-cancel and stops only its
        # transient owned downloader processes; it never probes/loads inference.
        # Ignore a second termination request only while finishing owned cleanup.
        for number in handlers:
            signal.signal(number, signal.SIG_IGN)
        try:
            manager.shutdown()
        finally:
            for number, handler in handlers.items():
                signal.signal(number, handler)
    emit(result)
    return 130 if interrupted else (1 if result["failed"] else 0)


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="liquid-agent local-models", description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("hardware", help="Detect RAM, GPU memory and supported runtime")
    sub.add_parser("list", help="List local profiles without secrets")
    add = sub.add_parser("add", help="Register any OpenAI-compatible local model server")
    add.add_argument("--id", required=True)
    add.add_argument("--model", required=True)
    add.add_argument("--display-name", default="", help="Human-facing name shown in Web and CLI menus")
    add.add_argument("--base-url", default=lm.DEFAULT_ENDPOINT)
    add.add_argument("--runtime", choices=["compatible", "ollama", "transformers"], default="compatible")
    add.add_argument("--vision", action="store_true")
    add.add_argument("--context-tokens", type=int, default=32768)
    add.add_argument("--max-output-tokens", type=int, default=2048)
    add.add_argument("--timeout-seconds", type=int, default=300)
    add.add_argument("--api-key-env", help="Name of environment variable for optional local authentication; never use a cloud key")
    add.add_argument("--request-options", type=Path, help="JSON file with model-specific sampling/chat-template settings")
    for action in ("remove", "probe", "use"):
        cmd = sub.add_parser(action)
        cmd.add_argument("id")
    setup = sub.add_parser("setup", help="Plan/download suitable models, leaving existing defaults and keys unchanged")
    setup.add_argument("--models-dir", required=True)
    setup.add_argument("--model", action="append", dest="models")
    setup.add_argument("--models-list", type=Path, help="JSON array of model tags or model/memory specification objects")
    setup.add_argument("--dry-run", action="store_true")
    setup.add_argument("--yes", action="store_true")
    setup.add_argument("--interactive", action="store_true", help="Choose a reviewed multimodal candidate in the installer menu")
    setup.add_argument("--install-runtime", action="store_true")
    setup.add_argument("--port", type=int, default=11435)
    download = sub.add_parser("download", help="Download reviewed model files without loading inference")
    download.add_argument("--models-dir", required=True)
    download.add_argument("--model", action="append", dest="models", required=True)
    download.add_argument("--dry-run", action="store_true")
    download.add_argument("--yes", action="store_true")
    serve_cmd = sub.add_parser("serve", help="Run installed local models; keep this terminal open")
    serve_cmd.add_argument("--runtime", choices=["ollama", "transformers"], default="ollama")
    return p


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.action == "download":
            return download_reviewed_models(args.models, args.models_dir, dry_run=args.dry_run, yes=args.yes)
        if args.action == "hardware":
            result = detect_hardware()
        elif args.action == "list":
            result = {"profiles": [lm.public_profile(p) for p in lm.read_config()["profiles"].values()], "managed": lm.read_config().get("managed", {})}
        elif args.action == "add":
            profile = {k: getattr(args, k) for k in ("id", "model", "display_name", "base_url", "runtime", "vision", "context_tokens", "max_output_tokens", "timeout_seconds")}
            if args.api_key_env:
                if args.api_key_env in {"OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "LIQUID_AGENT_INHERITED_OPENAI_API_KEY"}:
                    raise ValueError("Use a separate environment variable for local authentication.")
                if not os.getenv(args.api_key_env):
                    raise ValueError("The named local authentication variable is empty.")
                profile["api_key"] = os.environ[args.api_key_env]
            if args.request_options:
                profile["request_options"] = json.loads(args.request_options.read_text(encoding="utf-8"))
            result = lm.save_profile(profile)
        elif args.action == "remove":
            lm.delete_profile(args.id)
            result = {"removed": args.id, "model_files_deleted": False}
        elif args.action == "probe":
            result = lm.probe_profile(args.id)
            print(json.dumps(result, indent=2))
            return 0 if result["tools_verified"] else 1
        elif args.action == "use":
            from .agent.llm import save_llm_settings
            save_llm_settings({"provider": "local", "model": args.id})
            result = {"active_provider": "local", "profile": args.id}
        elif args.action == "serve":
            return serve(args.runtime)
        else:
            if args.models and args.models_list:
                raise ValueError("Choose --model or --models-list, not both.")
            if not 1024 <= args.port <= 65534:
                raise ValueError("Choose a local port between 1024 and 65535.")
            models = json.loads(args.models_list.read_text(encoding="utf-8")) if args.models_list else args.models
            if args.interactive:
                if models is not None:
                    raise ValueError('Interactive selection cannot be combined with --model/--models-list.')
                if not sys.stdin.isatty():
                    raise ValueError('Open a terminal to choose a local model, or use --model/--models-list with --yes.')
                from .hf_gguf import choose
                models = [choose()]
            if models is not None and (not isinstance(models, list) or not models or len(models) > 50):
                raise ValueError("Model list must contain 1–50 entries.")
            directory = models_directory(args.models_dir)
            from .hf_local import route_specs
            models = route_specs(models, token=os.getenv("HF_TOKEN"))
            plan = make_plan(detect_hardware(), models, disk_free_gib=disk_free(directory))
            print(json.dumps(plan, indent=2))
            if args.dry_run:
                return 0
            if not any(row['eligible'] for row in plan['models']):
                raise ValueError('The selected model does not fit this machine or disk. Choose a smaller model or free resources; nothing was downloaded.')
            if not args.yes and not args.interactive:
                if not sys.stdin.isatty():
                    raise ValueError("Review --dry-run, then use --yes to authorize the displayed local downloads.")
                if input("Download the eligible models into this directory? [y/N] ").strip().lower() not in {"y", "yes"}:
                    return 0
            result = provision(plan, directory, port=args.port, install_engine=args.install_runtime)
            print(json.dumps(result, indent=2))
            print("Start inference: liquid-agent local-models serve\nSelect a profile: liquid-agent local-models use <id>\nThen open: liquid-agent")
            return 0 if result["installed"] and not result["failed"] else 1
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (ValueError, OSError, httpx.HTTPError, subprocess.SubprocessError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Local setup failed. Check the filesystem, available disk space and server/network connectivity."
        print(message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

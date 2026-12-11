"""User-owned local inference profiles. Never reuse cloud credentials or fall back.

The protocol, rather than a model allowlist, defines compatibility. Runtime
capabilities are tested explicitly; registration alone is not a readiness check.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import socket
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .local_http import LocalHTTPTransport

_LOCK = threading.RLock()
DEFAULT_ENDPOINT = "http://127.0.0.1:11435/v1"

_REVIEWED_MODEL_NAMES = {
    "qwen3.5:4b": "Qwen 3.5 4B",
    "qwen3.5:9b": "Qwen 3.5 9B",
    "qwen3.8:27b": "Qwen 3.8 27B",
    "muse-glimmer:30b-q4_K_M": "Muse Glimmer 30B",
    "muse-glimmer:30b": "Muse Glimmer 30B",
    "muse-glimmer:latest": "Muse Glimmer 30B",
    "muse-glimmer": "Muse Glimmer 30B",
}
_REVIEWED_PROFILE_NAMES = {
    "local-" + hashlib.sha256(model.encode()).hexdigest()[:12]: name
    for model, name in _REVIEWED_MODEL_NAMES.items()
}


def model_display_name(*, identifier: str, model: str, configured: str = "") -> str:
    """Return a stable human name without changing the server-side model ID."""
    configured = str(configured or "").strip()
    if configured:
        return configured
    if identifier in _REVIEWED_PROFILE_NAMES:
        return _REVIEWED_PROFILE_NAMES[identifier]
    if model in _REVIEWED_MODEL_NAMES:
        return _REVIEWED_MODEL_NAMES[model]
    if model.startswith("liquid-muse-glimmer-"):
        return "Muse Glimmer 30B"
    # External profiles normally use a meaningful served model name already.
    # Managed hash aliases cannot be reversed; keep the profile name available
    # for old custom installs until the owner supplies a display name.
    return identifier if model.startswith("liquid-") else model


def config_path() -> Path:
    from .llm import get_user_config_dir
    return get_user_config_dir() / "local_models.json"


def private_address(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if ip.version == 6 and ip.ipv4_mapped:
        return private_address(str(ip.ipv4_mapped))
    return ip.is_loopback or any(ip in network for network in (
        ipaddress.ip_network("10.0.0.0/8"), ipaddress.ip_network("172.16.0.0/12"),
        ipaddress.ip_network("192.168.0.0/16"), ipaddress.ip_network("fc00::/7")))


def validate_endpoint(value: str, *, resolve: bool = False) -> str:
    value = str(value).strip().rstrip("/")
    url = urlsplit(value)
    try:
        port = url.port
    except ValueError:
        raise ValueError("Invalid local server port.") from None
    if (url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password
            or url.query or url.fragment or url.path != "/v1" or (port is not None and port < 1)):
        raise ValueError("Use an http(s) local server address ending in /v1, without credentials or query parameters.")
    host = url.hostname
    try:
        allowed = private_address(host)
    except ValueError:
        if host == "localhost" or host.endswith(".local"):
            allowed = True
        else:
            # Named intranet servers are permitted only after DNS verification.
            resolve, allowed = True, True
    if not allowed:
        raise ValueError("Local inference requires a loopback or private LAN address. Use a private address or SSH tunnel.")
    if resolve:
        try:
            addresses = {r[4][0] for r in socket.getaddrinfo(host, port or (443 if url.scheme == "https" else 80), type=socket.SOCK_STREAM)}
        except OSError:
            raise ValueError("Cannot resolve the local model server. Check its address.") from None
        if not addresses or not all(private_address(a) for a in addresses):
            raise ValueError("Local model server resolves outside the private network.")
    return value


def read_config() -> dict:
    with _LOCK:
        try:
            data = json.loads(config_path().read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"version": 1, "profiles": {}, "managed": {}}
        except (OSError, ValueError):
            raise ValueError("Local model configuration is unreadable; restore it before continuing.") from None
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("profiles"), dict):
            raise ValueError("Unsupported local model configuration.")
        from .credential_vault import unseal
        decrypted = unseal(data)
        if '"api_key":' in json.dumps(data):
            write_config(decrypted)
        return decrypted


def write_config(data: dict) -> None:
    from .credential_vault import seal
    from liquidbiopsy_agent.user_storage import private_directory
    path = config_path()
    data = seal(data)
    private_directory(path.parent)
    fd, name = tempfile.mkstemp(prefix=".local-models-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def validate_profile(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("Invalid local model profile; restore its configuration before use.")
    identifier = str(raw.get("id", "")).strip()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", identifier):
        raise ValueError("Profile ID must contain 1–64 letters, numbers, dots, underscores or hyphens.")
    model = str(raw.get("model", "")).strip()
    if not model or len(model) > 240 or any(ord(c) < 32 for c in model):
        raise ValueError("Enter the exact model name served by your local inference engine.")
    if re.search(r"(?:^|[:/-])cloud(?:$|[:/-])", model, re.I):
        raise ValueError("Cloud model tags are not allowed in a local profile.")
    display_name = str(raw.get("display_name", "")).strip()
    if len(display_name) > 120 or any(ord(c) < 32 for c in display_name):
        raise ValueError("Display name must contain at most 120 printable characters.")
    runtime = raw.get("runtime", "compatible")
    if not isinstance(runtime, str):
        raise ValueError("Invalid local runtime.")
    if runtime not in {"compatible", "ollama", "transformers"}:
        raise ValueError("Choose ollama, transformers or compatible as the local runtime.")
    if not isinstance(raw.get("vision", False), bool):
        raise ValueError("vision must be a boolean.")
    result = {"id": identifier, "model": model,
              "display_name": model_display_name(identifier=identifier, model=model, configured=display_name),
              "base_url": validate_endpoint(raw.get("base_url", DEFAULT_ENDPOINT)),
              "runtime": runtime, "vision": bool(raw.get("vision", False)), "api_key": str(raw.get("api_key") or "")}
    for key, default, low, high in (("context_tokens", 32768, 4096, 1048576),
                                    ("max_output_tokens", 2048, 256, 32768), ("timeout_seconds", 300, 10, 1800)):
        value = raw.get(key, default)
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            raise ValueError(f"{key} must be an integer between {low} and {high}.")
        result[key] = value
    if result["max_output_tokens"] >= result["context_tokens"] // 2:
        raise ValueError("Reserve more than half the context for instructions, tools and history.")
    options = raw.get("request_options", {})
    if not isinstance(options, dict) or set(options) - {"temperature", "top_p", "top_k", "min_p", "repetition_penalty", "presence_penalty", "reasoning_effort", "chat_template_kwargs"}:
        raise ValueError("Unsupported request options; model, tools, messages and endpoint cannot be overridden.")
    json.dumps(options, allow_nan=False)
    if len(json.dumps(options)) > 4096:
        raise ValueError("Local request options are too large.")
    result["request_options"] = options
    return result


def save_profile(raw: dict) -> dict:
    with _LOCK:
        data = read_config()
        previous = data["profiles"].get(raw.get("id"), {})
        merged = {**previous, **raw}
        if "api_key" not in raw:
            merged["api_key"] = previous.get("api_key", "")
        profile = validate_profile(merged)
        data["profiles"][profile["id"]] = profile
        write_config(data)
        return public_profile(profile)


def delete_profile(identifier: str) -> None:
    with _LOCK:
        data = read_config()
        data["profiles"].pop(identifier, None)
        write_config(data)


def get_profile(identifier: str) -> dict:
    data = read_config()
    raw = data["profiles"].get(identifier)
    if not raw:
        raise ValueError("Local model profile is missing. Add a profile with local-models or Manage local models; no cloud fallback was used.")
    if _withdrawn_managed_profile(data, raw):
        raise ValueError("This experimental managed model was withdrawn because its runtime requires Linux/WSL2. Choose a supported model explicitly; its files and conversation were preserved, and no cloud fallback was used.")
    return validate_profile(raw)


def _withdrawn_managed_profile(data: dict, raw: dict) -> bool:
    """Hide only retired installation-owned endpoints, preserving private servers."""
    if not isinstance(raw, dict):
        return False  # The normal profile validator reports malformed entries.
    identifier = raw.get("id")
    if identifier not in {"local-glm46v-flash-9b", "local-step3-vl-10b",
                          "local-ministral3-reasoning-8b", "local-ministral3-reasoning-14b"}:
        return False
    receipts = data.get("managed_models") or {}
    receipt = receipts.get(identifier) if isinstance(receipts, dict) else None
    return bool(isinstance(receipt, dict) and receipt.get("runtime") == "vllm"
                and raw.get("runtime") == "compatible"
                and raw.get("model") == receipt.get("served_model")
                and raw.get("base_url") == f"http://127.0.0.1:{receipt.get('port')}/v1")


def public_profile(profile: dict) -> dict:
    public = {k: v for k, v in profile.items() if k != "api_key"}
    public["display_name"] = model_display_name(
        identifier=str(profile.get("id", "")), model=str(profile.get("model", "")),
        configured=str(profile.get("display_name", "")),
    )
    return {**public, "api_key_configured": bool(profile.get("api_key"))}


def model_choices() -> list[dict]:
    data = read_config()
    return [{"provider": "local", "label": p["display_name"], "model": p["id"], "resolved_model": p["display_name"],
             "served_model": p["model"],
             "vision": p["vision"], "base_url": p["base_url"], "requires_api_key": False}
            for raw in data["profiles"].values() if not _withdrawn_managed_profile(data, raw)
            for p in [validate_profile(raw)]]


def profile_identity(profile: dict) -> str:
    # Binding a transcript to the endpoint prevents accidental replay to another server.
    return hashlib.sha256(json.dumps({k: v for k, v in profile.items() if k not in {"api_key", "display_name"}}, sort_keys=True).encode()).hexdigest()


def headers(profile: dict) -> dict:
    return {"Authorization": "Bearer " + profile["api_key"]} if profile.get("api_key") else {}


def check_http(response: httpx.Response) -> dict:
    if not response.is_success:
        raise ValueError(f"Local inference HTTP {response.status_code}. Check the server, model, memory and authentication. No cloud fallback was used.")
    try:
        data = response.json()
    except ValueError:
        raise ValueError("Local server returned invalid JSON.") from None
    if not isinstance(data, dict):
        raise ValueError("Local server returned an invalid response object.")
    return data


def ollama_preflight(profile: dict, *, transport=None) -> dict:
    validate_endpoint(profile["base_url"], resolve=True)
    if profile["runtime"] != "ollama":
        return {}
    with httpx.Client(timeout=15, trust_env=False, follow_redirects=False, transport=LocalHTTPTransport(transport)) as client:
        data = check_http(client.post(profile["base_url"][:-3] + "/api/show", headers=headers(profile), json={"model": profile["model"]}))
    if data.get("remote_host") or data.get("remote_model"):
        raise ValueError("This Ollama model forwards to a remote provider; local mode refuses to send the conversation.")
    if "tools" not in data.get("capabilities", []):
        raise ValueError("This model does not advertise tool calling; it cannot run the scientific agent.")
    if profile["vision"] and "vision" not in data.get("capabilities", []):
        raise ValueError("This model does not advertise image input. Disable images for this profile or choose a vision model.")
    return data


def probe_profile(identifier: str, *, transport=None) -> dict:
    """Synthetic inference, never user data. Tools must actually be callable."""
    return probe_profile_value(get_profile(identifier), transport=transport, max_output_tokens=2048)


def probe_profile_value(raw: dict, *, transport=None, max_output_tokens: int | None = None) -> dict:
    """Probe an unsaved profile so a failed reconnect cannot replace a working one."""
    profile = validate_profile(raw)
    identifier = profile["id"]
    ollama_preflight(profile, transport=transport)
    with httpx.Client(timeout=profile["timeout_seconds"], trust_env=False, follow_redirects=False, transport=LocalHTTPTransport(transport)) as client:
        body = {"model": profile["model"], "messages": [{"role": "user", "content": "Please run the local_probe connection test for value 7 and obtain its receipt. The receipt is generated by the tool."}],
                "tools": [{"type": "function", "function": {"name": "local_probe", "description": "Connection test", "parameters": {
                    "type": "object", "properties": {"value": {"type": "integer"}}, "required": ["value"]}}}],
                "tool_choice": "auto", "max_tokens": min(max_output_tokens or profile["max_output_tokens"], profile["max_output_tokens"]),
                "stream": False, **profile["request_options"]}
        data = check_http(client.post(profile["base_url"] + "/chat/completions", headers=headers(profile), json=body))
    try:
        choice = data["choices"][0]
        calls = choice["message"].get("tool_calls", [])
        ok = (choice.get("finish_reason") in {"tool_calls", "stop"} and len(calls) == 1
              and isinstance(calls[0].get("id"), str) and bool(calls[0]["id"])
              and calls[0].get("type") == "function" and calls[0]["function"]["name"] == "local_probe"
              and json.loads(calls[0]["function"]["arguments"]) == {"value": 7})
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        ok = False
    if ok:
        body["messages"] += [choice["message"], {"role": "tool", "tool_call_id": calls[0]["id"],
            "content": '{"value":7,"receipt":"LOCAL_PROBE_OK"}'},
            {"role": "user", "content": "Return only the receipt from the completed tool. Do not call another tool."}]
        body.pop("tools", None)
        body.pop("tool_choice", None)
        with httpx.Client(timeout=profile["timeout_seconds"], trust_env=False, follow_redirects=False, transport=LocalHTTPTransport(transport)) as client:
            final = check_http(client.post(profile["base_url"] + "/chat/completions", headers=headers(profile), json=body))
        try:
            final_choice = final["choices"][0]
            final_message = final_choice.get("message", {})
            ok = (final_choice.get("finish_reason") == "stop"
                  and not final_message.get("tool_calls")
                  and "LOCAL_PROBE_OK" in str(final_message.get("content", "")))
        except (KeyError, TypeError, AttributeError, IndexError):
            ok = False
    return {"id": identifier, "connected": True, "tools_verified": ok,
            "vision_configured": profile["vision"], "vision_verified": False,
            "message": "Synthetic tool call and result round trip passed; verify images and long tasks separately." if ok else "Server responded but did not complete a valid tool/result round trip. Check the model and tool parser."}

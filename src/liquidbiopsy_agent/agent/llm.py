from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import tempfile
import threading
import time
import uuid
import unicodedata
from pathlib import Path
from typing import Any, Dict, Optional

from . import gemini_models
from .openai_models import (DEFAULT_GPT_MODEL, OPENAI_BASE_URL, MODEL_CHOICES,
                            is_retired_model, resolve_model, retired_model_notice,
                            validate_model_selection)

_SAVED_LLM_CONFIG_FILENAME = "llm_config.json"
_DEFAULT_REMOTE_PROVIDER = "openai"
_DEFAULT_LLM_TIMEOUT_SECONDS = "30"
_DEFAULT_LLM_RETRY_ATTEMPTS = "1"
_CONFIG_LOCK = threading.RLock()
_REMOTE_FAILURE_COOLDOWN_UNTIL: dict[str, float] = {}
_REMOTE_FAILURE_LAST_ERROR: dict[str, str] = {}
_REMOTE_FAILURE_LAST_KIND: dict[str, str] = {}


def _normalize_provider(provider: Optional[str]) -> str:
    value = str(provider or "").strip().lower()
    return "none" if value in {"", "none", "off", "disabled", "heuristic"} else value


def get_supported_llm_provider_catalog() -> Dict[str, Dict[str, Any]]:
    return {"openai": {
        "provider": "openai", "label": "OpenAI", "default_model": "auto",
        "base_url": OPENAI_BASE_URL, "api_key_envs": ["OPENAI_API_KEY"],
        "requires_api_key": True, "portal_url": "https://platform.openai.com/api-keys",
        "notes": "OpenAI GPT. Auto uses GPT-6.1 Terra; explicit models remain pinned. Retired IDs require an explicit new selection.",
        "suggested_models": [c["resolved_model"] for c in MODEL_CHOICES],
        "aliases": [],
    }, "gemini": {
        "provider": "gemini", "label": "Gemini",
        "default_model": gemini_models.DEFAULT_GEMINI_MODEL,
        "base_url": gemini_models.GEMINI_BASE_URL,
        "api_key_envs": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
        "requires_api_key": True, "portal_url": "https://aistudio.google.com/api-keys",
        "notes": gemini_models.GEMINI_NOTICE,
        "suggested_models": [choice["model"] for choice in gemini_models.MODEL_CHOICES], "aliases": [],
    }, "local": {
        "provider": "local", "label": "Local models", "default_model": "",
        "base_url": "", "api_key_envs": [], "requires_api_key": False, "portal_url": "",
        "notes": "User-selected local model profiles. No cloud fallback; configure with local-models or Manage local models.",
        "suggested_models": [], "aliases": [],
    }}


def get_llm_model_choices(provider: str | None = None) -> list[dict]:
    from .local_models import model_choices
    choices = [dict(c, provider="openai") for c in MODEL_CHOICES] + list(gemini_models.MODEL_CHOICES)
    if provider in {None, "local"}:
        try:
            choices += model_choices()
        except ValueError:
            # A broken optional registry must not disable the cloud controls.
            # The local manager and pinned local client expose the repair error.
            pass
    return [c for c in choices if provider is None or c["provider"] == provider]


def validate_provider_model(provider: str, model: str) -> str:
    describe_llm_provider(provider)
    if provider == "local":
        from .local_models import get_profile
        return get_profile(model)["id"]
    return gemini_models.validate_model_selection(model) if provider == "gemini" else validate_model_selection(model)


def provider_key_disabled(settings: dict, provider: str) -> bool:
    return bool(settings.get("disabled_providers", {}).get(provider, False))


def describe_llm_provider(provider: str) -> Dict[str, Any]:
    if _normalize_provider(provider) == "none":
        return {"provider": "none", "label": "Offline diagnostics", "default_model": "",
                "base_url": "", "api_key_envs": [], "requires_api_key": False,
                "portal_url": "", "notes": "No LLM calls.", "suggested_models": []}
    if _normalize_provider(provider) not in get_supported_llm_provider_catalog():
        raise ValueError("Choose OpenAI GPT, Gemini, or a local model profile.")
    return dict(get_supported_llm_provider_catalog()[_normalize_provider(provider)])


def _resolve_api_key(provider: str, explicit_api_key: Optional[str] = None,
                     saved_api_key: Optional[str] = None) -> str:
    if provider == "openai":
        environment_key = os.environ.get("LIQUID_AGENT_INHERITED_OPENAI_API_KEY", os.getenv("OPENAI_API_KEY", ""))
    elif provider == "gemini":
        environment_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY", "")
    else:
        return ""
    return str(explicit_api_key or saved_api_key or environment_key).strip()


def get_user_config_dir() -> "Path":
    from liquidbiopsy_agent.user_storage import config_root
    return config_root()


def get_saved_llm_config_path() -> "Path":
    return get_user_config_dir() / "credentials" / _SAVED_LLM_CONFIG_FILENAME


def _legacy_saved_llm_config_path() -> "Path":
    return get_user_config_dir() / _SAVED_LLM_CONFIG_FILENAME


def _compact_error_message(exc: BaseException | str, *, limit: int = 600) -> str:
    text = str(exc).strip()
    if not isinstance(exc, str):
        text = f"{type(exc).__name__}: {text}" if text else type(exc).__name__
    text = re.sub(r"sk-[A-Za-z0-9_.*-]+|AIza[A-Za-z0-9_-]+", "[redacted]", text)
    text = " ".join(text.split())
    if len(text) > limit:
        return text[: limit - 1].rstrip() + "..."
    return text


def classify_llm_error(error: BaseException | str | None) -> str:
    """Classify provider failures so UI guidance does not mislabel outages as key issues."""
    text = _compact_error_message(error or "").lower()
    if not text:
        return ""
    model_access_markers = (
        "model_not_found",
        "model not found",
        "model does not exist",
        "does not exist",
        "must be verified",
        "not have access",
        "unsupported model",
        "not supported",
        "404",
    )
    auth_quota_markers = (
        "invalid_api_key",
        "incorrect api key",
        "invalid api key",
        "valid api key",
        "unauthorized",
        "authentication",
        "permission_denied",
        "permission denied",
        "forbidden",
        "insufficient_quota",
        "exceeded your current quota",
        "billing",
        "credit balance",
        "no credit",
        "quota exhausted",
        "401",
        "403",
    )
    transient_markers = (
        "internalservererror",
        "internal server error",
        "server error",
        "service unavailable",
        "temporarily unavailable",
        "temporary",
        "high demand",
        "overloaded",
        "unavailable",
        "try again later",
        "timeout",
        "timed out",
        "rate limit",
        "too many requests",
        "resource exhausted",
        "500",
        "502",
        "503",
        "504",
        "429",
    )
    if any(marker in text for marker in model_access_markers):
        return "model_access"
    if any(marker in text for marker in auth_quota_markers):
        return "auth_or_quota"
    if any(marker in text for marker in transient_markers):
        return "transient"
    if "empty response" in text:
        return "empty_response"
    return "remote_error"


def llm_failure_hint(kind: str) -> str:
    if kind == "transient":
        return (
            "This looks like temporary provider-side load or an upstream service outage, "
            "or a network timeout; this alone does not establish an API key or balance problem. "
            "retry shortly or switch models if it persists."
        )
    if kind == "model_access":
        return (
            "The selected model may not be enabled for this API account or organization. "
            "Choose another model or complete the provider's required account/model verification."
        )
    if kind == "auth_or_quota":
        return "Please check the API key, billing, quota, selected organization, and network connection for this provider."
    if kind == "empty_response":
        return "The provider returned an empty response. I will use local fallback guidance for now."
    return "Please check provider status, network connectivity, and the selected model configuration."


def _api_key_fingerprint(api_key: str) -> str:
    text = str(api_key or "").strip()
    if not text:
        return "none"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _remote_cooldown_key(provider: str, base_url: str, model: str, api_key: str) -> str:
    return f"{provider}|{base_url}|{model}|key:{_api_key_fingerprint(api_key)}"


def _extract_openai_response_text(resp: Any) -> str:
    direct = str(getattr(resp, "output_text", "") or "").strip()
    if direct:
        return direct
    chunks: list[str] = []
    for item in getattr(resp, "output", []) or []:
        for content in getattr(item, "content", []) or []:
            text = getattr(content, "text", None)
            if text:
                chunks.append(str(text))
                continue
            if isinstance(content, dict) and content.get("text"):
                chunks.append(str(content["text"]))
        if isinstance(item, dict):
            for content in item.get("content", []) or []:
                if isinstance(content, dict) and content.get("text"):
                    chunks.append(str(content["text"]))
    return "\n".join(chunk.strip() for chunk in chunks if chunk.strip()).strip()


def _normalize_saved_llm_settings(data: Dict[str, Any] | None) -> Dict[str, Any]:
    data = data if isinstance(data, dict) else {}
    disabled = dict(data.get("disabled_providers") or {})
    if int(data.get("schema_version") or 0) < 3 and data.get("key_disabled"):
        disabled["openai"] = True
    active = data.get("active_provider", "openai") if int(data.get("schema_version") or 0) >= 3 else "openai"
    normalized: Dict[str, Any] = {
        "schema_version": 4,
        "active_provider": active if active in {"openai", "gemini", "local"} else "openai",
        "providers": {}, "disabled_providers": disabled,
        # Retain this legacy OpenAI-only flag for old readers.
        "key_disabled": bool(disabled.get("openai")),
    }
    providers = data.get("providers", {})
    for provider in ("openai", "gemini", "local"):
        if provider == "local":
            raw = providers.get(provider, {}) if isinstance(providers, dict) else {}
            if isinstance(raw, dict) and raw.get("model"):
                # Retain a missing profile ID so removal never changes provider/model.
                normalized["providers"][provider] = {"provider": "local", "model": str(raw["model"])}
            continue
        if provider == "gemini" and int(data.get("schema_version") or 0) < 3:
            continue  # Never revive credentials removed by the earlier OpenAI-only migration.
        raw = providers.get(provider, {}) if isinstance(providers, dict) else {}
        if not raw and data.get("provider") == provider:
            raw = data
        if not isinstance(raw, dict) or not raw:
            continue
        entry = {"provider": provider}
        try:
            stored_model = str(raw.get("model") or "auto")
            entry["model"] = (validate_model_selection(stored_model, allow_retired=True)
                              if provider == "openai" and is_retired_model(stored_model)
                              else validate_provider_model(provider, stored_model))
        except ValueError:
            entry["model"] = validate_provider_model(provider, "auto")
        keys = []
        if "api_keys" in raw:
            if not isinstance(raw["api_keys"], list):
                raise ValueError("Stored API key library is invalid; existing credentials were preserved.")
            identifiers = set()
            for key in raw["api_keys"]:
                if not isinstance(key, dict) or not key.get("id") or not key.get("api_key"):
                    raise ValueError("Stored API key library is invalid; existing credentials were preserved.")
                identifier = str(key["id"])
                if identifier in identifiers:
                    raise ValueError("Stored API key identifiers are duplicated; existing credentials were preserved.")
                identifiers.add(identifier)
                keys.append({"id": identifier, "name": _validate_api_key_name(key.get("name")),
                             "api_key": str(key["api_key"]).strip()})
            default = raw.get("default_api_key_id")
            if default is not None and default not in identifiers:
                raise ValueError("Stored default API key is missing; existing credentials were preserved.")
        elif raw.get("api_key") and not provider_key_disabled(normalized, provider):
            # Persist this identifier during migration; subsequent reads are stable.
            default = uuid.uuid4().hex
            keys = [{"id": default, "name": "Saved key", "api_key": str(raw["api_key"]).strip()}]
        else:
            default = None
        if keys or "api_keys" in raw:
            entry["api_keys"] = keys
            entry["default_api_key_id"] = default
            if keys and default is None:
                # Never revive an environment credential after deleting a default.
                normalized["disabled_providers"][provider] = True
            if default is not None and not provider_key_disabled(normalized, provider):
                entry["api_key"] = next(key["api_key"] for key in keys if key["id"] == default)
        normalized["providers"][provider] = entry
    normalized["key_disabled"] = provider_key_disabled(normalized, "openai")
    return normalized


def _validate_api_key_name(name: Any) -> str:
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 64:
        raise ValueError("Give the API key a name of 1 to 64 characters.")
    if any(unicodedata.category(char) == "Cc" for char in name):
        raise ValueError("API key names must not contain control characters.")
    return name.strip()


def _validate_api_key_secret(api_key: Any) -> str:
    if not isinstance(api_key, str) or not api_key.strip() or len(api_key.strip()) > 4096:
        raise ValueError("Enter a non-empty API key.")
    if any(char.isspace() for char in api_key.strip()):
        raise ValueError("API keys must not contain whitespace.")
    return api_key.strip()


def _stored_settings(data: Dict[str, Any]) -> Dict[str, Any]:
    """Remove the derived compatibility key before sealing/comparing durable data."""
    import copy
    stored = copy.deepcopy(data)
    for entry in stored.get("providers", {}).values():
        if isinstance(entry, dict) and "api_keys" in entry:
            entry.pop("api_key", None)
    return stored


def _write_settings(data: Dict[str, Any]) -> Path:
    from .credential_vault import seal
    from liquidbiopsy_agent.user_storage import private_directory
    path = get_saved_llm_config_path()
    data = seal(_stored_settings(data))  # Encrypt before replacing existing settings.
    private_directory(path.parent)
    fd, temporary = tempfile.mkstemp(prefix=".llm-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return path


def load_saved_llm_settings() -> Dict[str, Any]:
    with _CONFIG_LOCK:
        path = get_saved_llm_config_path()
        legacy = _legacy_saved_llm_config_path()
        source = path if path.exists() else legacy
        try:
            data = json.loads(source.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return _normalize_saved_llm_settings({})
        except (OSError, ValueError):
            raise ValueError("Provider settings are unreadable; restore the configuration before continuing. Existing credentials were preserved.") from None
        if not isinstance(data, dict):
            raise ValueError("Provider settings must be a JSON object; existing credentials were preserved.")
        from .credential_vault import unseal
        decrypted = unseal(data)
        normalized = _normalize_saved_llm_settings(decrypted)
        if source == legacy:
            # Read and decrypt before migrating; never remove the only copy of
            # a credential when the OS vault is locked or a file is damaged.
            _write_settings(normalized)
            legacy.unlink()
        elif _stored_settings(normalized) != _stored_settings(decrypted) or '"api_key":' in json.dumps(data):
            # Persist migration so unused provider credentials are removed from disk too.
            _write_settings(normalized)
        return normalized


def get_saved_provider_settings(provider: str) -> Dict[str, Any]:
    return dict(load_saved_llm_settings()["providers"].get(_normalize_provider(provider), {}))


def save_llm_settings(settings: Dict[str, Any]) -> Path:
    with _CONFIG_LOCK:
        if "providers" in settings:
            normalized = _normalize_saved_llm_settings(settings)
        else:
            build_llm_settings_payload(**{k: settings.get(k, "") for k in
                                       ("provider", "model", "base_url", "model_path", "api_key")})
            normalized = load_saved_llm_settings()
            provider = _normalize_provider(settings.get("provider"))
            entry = dict(normalized["providers"].get(provider) or {"provider": provider, "model": validate_provider_model(provider, settings.get("model") or "auto")})
            if settings.get("model"):
                entry["model"] = validate_provider_model(provider, settings["model"])
            if str(settings.get("api_key") or "").strip():
                secret = _validate_api_key_secret(settings["api_key"])
                keys = entry.setdefault("api_keys", [])
                default = entry.get("default_api_key_id")
                if default:
                    next(key for key in keys if key["id"] == default)["api_key"] = secret
                else:
                    default = uuid.uuid4().hex
                    names = {key["name"].casefold() for key in keys}
                    name = "Saved key"
                    suffix = 2
                    while name.casefold() in names:
                        name = f"Saved key {suffix}"
                        suffix += 1
                    keys.append({"id": default, "name": name, "api_key": secret})
                entry["default_api_key_id"] = default
                entry["api_key"] = secret
                normalized["disabled_providers"][provider] = False
            if provider == "local":
                normalized["disabled_providers"][provider] = False
            normalized["key_disabled"] = provider_key_disabled(normalized, "openai")
            normalized["providers"][provider] = entry
            normalized["active_provider"] = provider
        return _write_settings(normalized)


def clear_saved_llm_settings() -> Path:
    with _CONFIG_LOCK:
        normalized = load_saved_llm_settings()
        normalized["providers"] = {}
        normalized["disabled_providers"] = {p: True for p in get_supported_llm_provider_catalog()}
        normalized["key_disabled"] = True
        return _write_settings(normalized)


def _cloud_key_provider(provider: str) -> str:
    provider = describe_llm_provider(provider)["provider"]
    if provider not in {"openai", "gemini"}:
        raise ValueError("Choose OpenAI or Gemini when managing API keys.")
    return provider


def provider_api_key_metadata(entry: Dict[str, Any]) -> list[dict[str, Any]]:
    return [{"id": key["id"], "name": key["name"],
             "is_default": key["id"] == entry.get("default_api_key_id")}
            for key in entry.get("api_keys", [])]


def _unique_api_key_name(keys: list[dict[str, Any]], name: str, key_id: str = "") -> None:
    if any(key["id"] != key_id and key["name"].casefold() == name.casefold() for key in keys):
        raise ValueError("An API key with this name already exists for this provider.")


def add_saved_api_key(provider: str, name: str, api_key: str) -> Path:
    provider = _cloud_key_provider(provider)
    name, secret = _validate_api_key_name(name), _validate_api_key_secret(api_key)
    with _CONFIG_LOCK:
        normalized = load_saved_llm_settings()
        entry = normalized["providers"].setdefault(provider, {"provider": provider,
            "model": validate_provider_model(provider, "auto")})
        keys = entry.setdefault("api_keys", [])
        _unique_api_key_name(keys, name)
        identifier = uuid.uuid4().hex
        first = not keys
        keys.append({"id": identifier, "name": name, "api_key": secret})
        if first:
            entry["default_api_key_id"] = identifier
            entry["api_key"] = secret
            normalized["disabled_providers"][provider] = False
        normalized["key_disabled"] = provider_key_disabled(normalized, "openai")
        return _write_settings(normalized)


def update_saved_api_key(provider: str, key_id: str, changes: Dict[str, Any]) -> Path:
    provider = _cloud_key_provider(provider)
    if not changes or set(changes) - {"name", "api_key", "is_default"}:
        raise ValueError("Update the key name, API key, or default selection.")
    if "is_default" in changes and changes["is_default"] is not True:
        raise ValueError("Select a default API key with is_default: true.")
    name = _validate_api_key_name(changes["name"]) if "name" in changes else None
    secret = _validate_api_key_secret(changes["api_key"]) if "api_key" in changes else None
    with _CONFIG_LOCK:
        normalized = load_saved_llm_settings()
        entry = normalized["providers"].get(provider, {})
        keys = entry.get("api_keys", [])
        key = next((key for key in keys if key["id"] == key_id), None)
        if key is None:
            raise KeyError("API key not found.")
        if name is not None:
            _unique_api_key_name(keys, name, key_id)
            key["name"] = name
        if secret is not None:
            key["api_key"] = secret
        if changes.get("is_default") is True:
            entry["default_api_key_id"] = key_id
            normalized["disabled_providers"][provider] = False
        if key_id == entry.get("default_api_key_id"):
            entry["api_key"] = key["api_key"]
        normalized["key_disabled"] = provider_key_disabled(normalized, "openai")
        return _write_settings(normalized)


def delete_saved_api_key(provider: str, key_id: str) -> Path:
    provider = _cloud_key_provider(provider)
    with _CONFIG_LOCK:
        normalized = load_saved_llm_settings()
        entry = normalized["providers"].get(provider, {})
        keys = entry.get("api_keys", [])
        if not any(key["id"] == key_id for key in keys):
            raise KeyError("API key not found.")
        entry["api_keys"] = [key for key in keys if key["id"] != key_id]
        if entry.get("default_api_key_id") == key_id:
            entry["default_api_key_id"] = None
            entry.pop("api_key", None)
            normalized["disabled_providers"][provider] = True
        normalized["key_disabled"] = provider_key_disabled(normalized, "openai")
        return _write_settings(normalized)


def delete_saved_provider_settings(provider: str) -> Path:
    provider = describe_llm_provider(provider)["provider"]
    if provider == "none":
        raise ValueError("Offline diagnostics do not have API credentials.")
    with _CONFIG_LOCK:
        normalized = load_saved_llm_settings()
        normalized["providers"].pop(provider, None)
        # A UI deletion must not silently reactivate a key from the launch environment.
        normalized["disabled_providers"][provider] = True
        normalized["key_disabled"] = provider_key_disabled(normalized, "openai")
        return _write_settings(normalized)


def build_llm_settings_payload(*, provider: str = "openai", model: str = "",
                               base_url: str = "", model_path: str = "", api_key: str = "") -> Dict[str, Any]:
    provider = _normalize_provider(provider)
    meta = describe_llm_provider(provider)
    if provider == "local":
        if api_key or base_url or model_path:
            raise ValueError("Configure local server addresses and optional keys in the local profile, separately from cloud keys.")
        return {"provider": "local", "model": validate_provider_model("local", model)}
    if provider == "none":
        raise ValueError("Choose OpenAI or Gemini when saving API settings.")
    if base_url and base_url.rstrip("/") != meta["base_url"]:
        raise ValueError("Only the official provider API endpoint is supported.")
    if model_path:
        raise ValueError("Local model files are no longer supported.")
    payload: Dict[str, Any] = {"provider": provider}
    if model:
        payload["model"] = validate_provider_model(provider, model)
    if api_key:
        payload["api_key"] = str(api_key).strip()
    return payload


class LLMClient:
    def __init__(self, provider: Optional[str] = None, model: Optional[str] = None,
                 model_path: Optional[str] = None, base_url: Optional[str] = None,
                 api_key: Optional[str] = None) -> None:
        saved = load_saved_llm_settings()
        env_provider = os.getenv("LIQUIDBIOPSY_LLM_PROVIDER", saved["active_provider"])
        # Ignore retired launch defaults, but retain explicit offline diagnostics.
        raw_provider = provider if provider is not None else (env_provider if env_provider in {"openai", "gemini", "local", "none"} else "openai")
        self.provider = _normalize_provider(raw_provider)
        entry = saved["providers"].get(self.provider, {})
        env_model = os.getenv("LIQUIDBIOPSY_LLM_MODEL", "")
        if self.provider != "local" and not env_model.startswith("gemini-" if self.provider == "gemini" else "gpt-") and env_model != "auto":
            env_model = ""
        self.model_selection = str(model or entry.get("model") or env_model or "auto")
        self.base_url = gemini_models.GEMINI_BASE_URL if self.provider == "gemini" else OPENAI_BASE_URL
        self.model_path = ""
        self.saved_provider_key = bool(entry.get("api_key"))
        self._saved_key_fingerprint = _api_key_fingerprint(str(entry.get("api_key") or ""))
        self.api_key = "" if provider_key_disabled(saved, self.provider) else _resolve_api_key(self.provider, api_key, entry.get("api_key"))
        self.enabled = False
        self.disable_reason = ""
        self.last_error = ""
        self.last_error_kind = ""
        self.last_response_model = ""
        self.last_usage: Dict[str, Any] = {}
        self.model = ""
        self.local_profile = None
        if self.provider == "local":
            from .local_models import get_profile
            self.api_key, self.base_url = "", ""
            try:
                self.local_profile = get_profile(self.model_selection)
                self.model = self.local_profile["model"]
                self.base_url = self.local_profile["base_url"]
                self.api_key = self.local_profile.get("api_key", "")
                if base_url or model_path or api_key:
                    raise ValueError("Use a saved local profile; ad-hoc addresses and inherited cloud keys are not used.")
                if provider_key_disabled(saved, "local"):
                    raise ValueError("Local provider disabled; select a local profile to enable it.")
            except ValueError as exc:
                self.disable_reason = str(exc)
            self.enabled = not bool(self.disable_reason)
            return
        try:
            self.model = gemini_models.validate_model_selection(self.model_selection) if self.provider == "gemini" else resolve_model(self.model_selection)
        except ValueError as exc:
            self.disable_reason = str(exc)
            if self.provider == "openai" and is_retired_model(self.model_selection):
                self.model = validate_model_selection(self.model_selection, allow_retired=True)
        if self.provider == "none":
            self.disable_reason = "provider disabled"
        elif self.provider not in {"openai", "gemini"}:
            self.disable_reason = "Choose OpenAI GPT, Gemini, or a configured local model."
        elif base_url and base_url.rstrip("/") != self.base_url:
            self.disable_reason = "Only the official provider API endpoint is supported."
        elif model_path:
            self.disable_reason = "Local model files are no longer supported."
        elif self.provider == "openai" and is_retired_model(self.model_selection):
            self.disable_reason = retired_model_notice(self.model_selection)
        elif not self.api_key:
            self.disable_reason = "missing api key"
        self.enabled = not bool(self.disable_reason)

    def status(self) -> Dict[str, Any]:
        path = get_saved_llm_config_path()
        key = _remote_cooldown_key(self.provider, self.base_url, self.model, self.api_key)
        return {
            "provider": self.provider, "model": self.model or None,
            "model_selection": self.model_selection, "base_url": self.base_url, "model_path": None,
            "enabled": self.enabled, "api_key_configured": bool(self.api_key),
            "saved_provider_key": self.saved_provider_key, "disable_reason": self.disable_reason or None,
            "last_error": self.last_error or _REMOTE_FAILURE_LAST_ERROR.get(key),
            "last_error_kind": self.last_error_kind or _REMOTE_FAILURE_LAST_KIND.get(key),
            "saved_config_path": str(path), "saved_config_exists": path.exists(),
            "response_model": self.last_response_model or None, "usage": self.last_usage,
            "requires_api_key": self.provider != "local", "local_profile": self.model_selection if self.provider == "local" else None,
        }

    def complete(self, prompt: str) -> Optional[str]:
        if not self.enabled:
            return None
        from .privacy import SummaryPrompt
        if not isinstance(prompt, SummaryPrompt):
            self.last_error_kind = "privacy_boundary"
            self.last_error = "Local privacy boundary blocked an unstructured model prompt. Use a reviewed local summary, not a file/report excerpt."
            return None
        # Resolve saved credentials again: deletion/update applies even to existing clients.
        current = load_saved_llm_settings()
        if provider_key_disabled(current, self.provider):
            self.api_key = ""
            self.enabled = False
            self.disable_reason = "missing api key"
            return None
        if self.provider == "local":
            from .local_models import get_profile
            from .local_transport import generate_summary
            try:
                self.local_profile = get_profile(self.model_selection)
                text, self.last_response_model, self.last_usage = generate_summary(self.local_profile, prompt)
                self.last_error = self.last_error_kind = ""
                return text
            except Exception:
                self.last_error_kind = "local_inference"
                self.last_error = "Local summary failed. Check the selected local model server. No cloud fallback was used."
                return None
        saved_key = str(current["providers"].get(self.provider, {}).get("api_key") or "")
        if _api_key_fingerprint(saved_key) != self._saved_key_fingerprint:
            self.api_key = _resolve_api_key(self.provider, saved_api_key=saved_key)
            self._saved_key_fingerprint = _api_key_fingerprint(saved_key)
        key = _remote_cooldown_key(self.provider, self.base_url, self.model, self.api_key)
        if _REMOTE_FAILURE_COOLDOWN_UNTIL.get(key, 0) > time.monotonic():
            self.last_error = _REMOTE_FAILURE_LAST_ERROR.get(key, "Recent OpenAI request failed.")
            self.last_error_kind = _REMOTE_FAILURE_LAST_KIND.get(key, "remote_error")
            return None
        self.last_error = self.last_error_kind = ""
        self.last_response_model = ""
        self.last_usage = {}
        try:
            if self.provider == "gemini":
                from .gemini_transport import generate_summary
                text, response_model, usage = generate_summary(self.api_key, self.model, prompt)
                self.last_response_model, self.last_usage = response_model, usage
                for cache in (_REMOTE_FAILURE_COOLDOWN_UNTIL, _REMOTE_FAILURE_LAST_ERROR, _REMOTE_FAILURE_LAST_KIND):
                    cache.pop(key, None)
                return text
            import openai
            # Explicit endpoint blocks OPENAI_BASE_URL / legacy cross-provider overrides.
            with openai.OpenAI(api_key=self.api_key, base_url=OPENAI_BASE_URL,
                               timeout=float(os.getenv("LIQUIDBIOPSY_LLM_TIMEOUT", _DEFAULT_LLM_TIMEOUT_SECONDS)),
                               max_retries=0) as client:
                kwargs: Dict[str, Any] = {
                    "model": self.model, "input": prompt, "store": False,
                    "max_output_tokens": int(os.getenv("LIQUIDBIOPSY_LLM_MAX_TOKENS", "2400")),
                }
                if self.model.startswith(("gpt-5", "gpt-6")):
                    kwargs["reasoning"] = {"effort": "low"}
                retries = min(2, max(0, int(os.getenv("LIQUIDBIOPSY_LLM_RETRY_ATTEMPTS", _DEFAULT_LLM_RETRY_ATTEMPTS))))
                for attempt in range(retries + 1):
                    try:
                        if provider_key_disabled(load_saved_llm_settings(), self.provider):
                            self.last_error = "OpenAI key was deleted; request cancelled."
                            return None
                        response = client.responses.create(**kwargs)
                        text = _extract_openai_response_text(response)
                        if getattr(response, "status", "") == "incomplete":
                            raise RuntimeError("OpenAI response incomplete: output budget exhausted. Increase LIQUIDBIOPSY_LLM_MAX_TOKENS.")
                        if not text:
                            raise RuntimeError("empty response")
                        self.last_response_model = str(getattr(response, "model", self.model))
                        usage = getattr(response, "usage", None)
                        self.last_usage = usage.model_dump() if hasattr(usage, "model_dump") else {}
                        for cache in (_REMOTE_FAILURE_COOLDOWN_UNTIL, _REMOTE_FAILURE_LAST_ERROR, _REMOTE_FAILURE_LAST_KIND):
                            cache.pop(key, None)
                        return text
                    except Exception as exc:
                        if classify_llm_error(exc) == "transient" and attempt < retries:
                            time.sleep(max(0.0, float(os.getenv("LIQUIDBIOPSY_LLM_RETRY_BASE_SECONDS", "0.8"))) * 2**attempt)
                            continue
                        raise
        except Exception as exc:
            self.last_error = _compact_error_message(str(exc).replace(self.api_key, "[redacted]") if self.api_key else exc)
            self.last_error_kind = classify_llm_error(exc)
            _REMOTE_FAILURE_LAST_ERROR[key] = self.last_error
            _REMOTE_FAILURE_LAST_KIND[key] = self.last_error_kind
            cooldown = float(os.getenv("LIQUIDBIOPSY_LLM_FAILURE_COOLDOWN_SECONDS", "8" if self.last_error_kind == "transient" else "30"))
            _REMOTE_FAILURE_COOLDOWN_UNTIL[key] = time.monotonic() + max(0, cooldown)
            return None


def is_local_llm_provider(provider: Optional[str]) -> bool:
    return _normalize_provider(provider) == "local"


def safe_parse_json(text: Optional[str]) -> Optional[Dict[str, Any]]:
    if text is None:
        return None
    try:
        return json.loads(text)
    except Exception:
        return None

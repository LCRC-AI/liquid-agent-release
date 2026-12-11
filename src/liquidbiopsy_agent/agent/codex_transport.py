"""Private, local stdio connection to the open-source Codex app-server.

This is not the user's Codex login or configuration. Liquid Agent supplies its
own API key in the child environment and owns every process and history file.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from liquidbiopsy_agent.resources import application_version


class CodexError(RuntimeError):
    pass


def _bundled_codex_candidates() -> tuple[Path, ...]:
    """Return known desktop-app Codex locations without assuming one release layout."""
    if sys.platform != "darwin":
        return ()
    applications = (Path("/Applications"), Path.home() / "Applications")
    relative_paths = (
        Path("ChatGPT.app/Contents/Resources/codex-cli/bin/codex"),
        Path("ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"),
        # Retain compatibility with older ChatGPT desktop releases.
        Path("ChatGPT.app/Contents/Resources/codex"),
    )
    return tuple(root / relative for root in applications for relative in relative_paths)


def _application_codex_candidates() -> tuple[Path, ...]:
    """The release includes the public Codex executable in its own resources."""
    from liquidbiopsy_agent.resources import application_root, is_packaged
    if not is_packaged():
        return ()
    root = application_root()
    return (root / "tools" / "codex", root / "tools" / "codex.exe")


def find_codex() -> str:
    configured = os.environ.get("LIQUID_AGENT_CODEX_BIN", "").strip()
    if configured:
        configured_path = Path(configured).expanduser()
        if configured_path.is_file() and os.access(configured_path, os.X_OK):
            return str(configured_path)
        resolved = shutil.which(configured)
        if resolved:
            return resolved
        raise CodexError(
            "LIQUID_AGENT_CODEX_BIN does not point to an executable Codex runtime."
        )
    for bundled in _application_codex_candidates():
        if bundled.is_file() and os.access(bundled, os.X_OK):
            return str(bundled)
    discovered = shutil.which("codex")
    if discovered:
        return discovered
    for bundled in _bundled_codex_candidates():
        if bundled.is_file() and os.access(bundled, os.X_OK):
            return str(bundled)
    raise CodexError(
        "Codex runtime not installed. Install the documented Codex version or set LIQUID_AGENT_CODEX_BIN."
    )


class CodexTransport:
    def __init__(self, *, home: Path, api_key: str, binary: str | None = None) -> None:
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        home.chmod(0o700)
        # Do not inherit other providers, user's Codex credentials, proxy
        # overrides, application plugins, or a working-directory instruction file.
        env = {k: v for k, v in os.environ.items() if k in {
            "PATH", "HOME", "USER", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR",
            "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR",
        }}
        env.update(CODEX_HOME=str(home), LIQUID_CODEX_API_KEY=api_key)
        config: dict[str, Any] = {
            "model_provider": "liquid_openai",
            "model_providers.liquid_openai": {
                "name": "OpenAI", "base_url": "https://api.openai.com/v1",
                "env_key": "LIQUID_CODEX_API_KEY", "wire_api": "responses",
                "request_max_retries": 1, "stream_max_retries": 1,
                "stream_idle_timeout_ms": 60000,
            },
            "model_reasoning_effort": "low", "web_search": "disabled",
            "sandbox_mode": "read-only", "approval_policy": "never",
            "project_doc_max_bytes": 0,
            # The model's exec surface is a capability-only JavaScript isolate,
            # not a shell. It needs its host to dispatch the domain tools.
            "features.code_mode_host": True,
            "features.skip_host_skill_discovery": True,
        }
        for feature in ("shell_tool", "shell_snapshot", "code_mode",
                        "apps", "plugins", "remote_plugin", "multi_agent", "memories",
                        "browser_use", "computer_use", "in_app_browser", "image_generation",
                        "hooks", "workspace_dependencies", "skill_search", "view_image"):
            config[f"features.{feature}"] = False
        args = [binary or find_codex(), "app-server"]
        for key, value in config.items():
            # TOML inline tables differ from JSON objects.
            encoded = ("{" + ", ".join(f"{k} = {json.dumps(v)}" for k, v in value.items()) + "}") if isinstance(value, dict) else json.dumps(value)
            args += ["-c", f"{key}={encoded}"]
        self.process = subprocess.Popen(args, cwd=home, env=env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        text=True, bufsize=1, start_new_session=os.name != "nt")
        self._key = api_key
        self._close_lock = threading.Lock()
        self._closed = False
        self._seq = 0
        self._write_lock = threading.Lock()
        self._pending: dict[int, queue.Queue] = {}
        self._pending_lock = threading.Lock()
        self.events: queue.Queue = queue.Queue()
        self._reader = threading.Thread(target=self._read, daemon=True, name="liquid-codex-rpc")
        self._reader.start()
        try:
            self.request("initialize", {
                "clientInfo": {"name": "liquid_agent", "version": application_version()},
                "capabilities": {"experimentalApi": True},
            })
            self.notify("initialized", {})
        except BaseException:
            self.close()
            raise

    def _read(self) -> None:
        try:
            for line in self.process.stdout:
                try:
                    payload = json.loads(line)
                except ValueError:
                    continue
                if "id" in payload and "method" not in payload:
                    with self._pending_lock:
                        target = self._pending.get(payload["id"])
                    if target is not None:
                        target.put(payload)
                else:
                    self.events.put(payload)
        finally:
            error = {"error": {"message": "Codex runtime disconnected."}}
            with self._pending_lock:
                for target in self._pending.values():
                    target.put(error)
            self.events.put({"method": "liquid/disconnected"})

    def _send(self, payload: dict[str, Any]) -> None:
        with self._write_lock:
            try:
                self.process.stdin.write(json.dumps(payload) + "\n")
                self.process.stdin.flush()
            except (OSError, ValueError) as exc:
                raise CodexError("Codex runtime disconnected.") from exc

    def request(self, method: str, params: dict[str, Any], *, timeout: float = 30) -> dict[str, Any]:
        with self._pending_lock:
            self._seq += 1
            identifier = self._seq
            target: queue.Queue = queue.Queue()
            self._pending[identifier] = target
        try:
            self._send({"id": identifier, "method": method, "params": params})
            try:
                result = target.get(timeout=timeout)
            except queue.Empty as exc:
                raise CodexError(f"Codex {method} timed out.") from exc
            if "error" in result:
                message = str(result["error"].get("message", "Codex request failed."))
                raise CodexError(message.replace(self._key, "[redacted]") if self._key else message)
            return result.get("result") or {}
        finally:
            with self._pending_lock:
                self._pending.pop(identifier, None)

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self._send({"method": method, "params": params})

    def respond(self, identifier: Any, result: dict[str, Any]) -> None:
        self._send({"id": identifier, "result": result})

    def reject(self, identifier: Any) -> None:
        self._send({"id": identifier, "error": {"code": -32601, "message": "Capability not enabled by Liquid Agent."}})

    def close(self) -> None:
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
            self._close()

    def _close(self) -> None:
        if self.process.poll() is None:
            try:
                if os.name != "nt":
                    os.killpg(self.process.pid, signal.SIGTERM)
                else:
                    self.process.terminate()
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                if os.name != "nt":
                    os.killpg(self.process.pid, signal.SIGKILL)
                else:
                    self.process.kill()
                self.process.wait(timeout=2)
            except ProcessLookupError:
                pass
        for pipe in (self.process.stdin, self.process.stdout):
            if pipe:
                pipe.close()
        self._reader.join(timeout=1)

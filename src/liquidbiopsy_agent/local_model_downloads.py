"""Managed, resumable local-model downloads for the Web workbench.

Each download uses an isolated Ollama staging directory.  This makes pause,
resume and abandon safe even when several models are downloading at once.
Only a completed model is merged into the installation-owned model store.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path

import httpx

from . import local_setup
from .local_model_catalog import connection_presets, managed_parameters
from .agent import local_models
from .user_storage import config_root, private_directory


class DownloadCancelled(Exception):
    pass


class DownloadPaused(Exception):
    pass


def _catalog_specs() -> list[dict]:
    managed = [{**local_setup.model_spec(item), "setup_mode": "install",
                "parameters_b": managed_parameters(item)}
               for item in [*local_setup.RECOMMENDATIONS, local_setup.MUSE_SPEC]]
    return sorted([*managed, *connection_presets()],
                  key=lambda spec: (float(spec["parameters_b"]), str(spec["display_name"] if "display_name" in spec else spec["model"])))


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class LocalModelDownloadManager:
    """Own Web-initiated local model downloads for one installed user."""

    def __init__(self, *, test_mode: bool | None = None) -> None:
        self.root = config_root() / "models"
        self.state_path = config_root() / "local_model_downloads.json"
        self.test_mode = bool(os.getenv("LIQUID_AGENT_LOCAL_MODEL_TEST_MODE") == "1") if test_mode is None else test_mode
        self._lock = threading.RLock()
        self._runtime_lock = threading.Lock()
        self._serve_lock = threading.Lock()
        self._merge_lock = threading.Lock()
        self._threads: dict[str, threading.Thread] = {}
        self._processes: dict[str, object] = {}
        self._pause: dict[str, threading.Event] = {}
        self._cancel: dict[str, threading.Event] = {}
        self._preserve_on_cancel: set[str] = set()
        self._serving_process = None
        self._serving_identifier: str | None = None
        self._serving_settings: dict | None = None
        self._serving_profile_identifier: str | None = None
        self._states = self._read_states()
        for state in self._states.values():
            if state.get("status") in {"downloading", "preparing", "finalizing", "cancelling"}:
                state.update(status="paused", message="Download paused when the local service stopped.")
        self._write_states()

    def _read_states(self) -> dict[str, dict]:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            return {}
        return data.get("models", {}) if isinstance(data, dict) and isinstance(data.get("models"), dict) else {}

    def _write_states(self) -> None:
        private_directory(self.state_path.parent)
        fd, name = tempfile.mkstemp(prefix=".local-downloads-", dir=self.state_path.parent)
        try:
            if os.name != "nt":
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump({"version": 1, "models": self._states}, stream, indent=2, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.state_path)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def _spec(self, identifier: str) -> dict:
        for spec in _catalog_specs():
            if spec["id"] == identifier:
                return spec
        raise ValueError("Unknown reviewed local model.")

    def _compatibility(self, spec: dict, *, hardware: dict | None = None,
                       disk_free_gib: float | None = None) -> tuple[bool, str]:
        if self.test_mode:
            return True, "Test download mode."
        return self._download_compatibility(spec, hardware=hardware, disk_free_gib=disk_free_gib)

    def _download_compatibility(self, spec: dict, *, hardware: dict | None = None,
                                disk_free_gib: float | None = None) -> tuple[bool, str]:
        # Acquiring files does not load a model. Apply the same download rules
        # to the original and expanded catalog; explicit selection checks RAM.
        capacity = hardware or local_setup.detect_hardware()
        if spec["runtime"] == "ollama" and not capacity.get("runtime_supported"):
            return False, "The managed download runtime is not supported on this OS/CPU/version."
        if capacity.get("system") not in {None, "Darwin", "Linux", "Windows"}:
            return False, "Managed downloads are available on macOS, Linux and Windows."
        free = local_setup.disk_free(self.root) if disk_free_gib is None else disk_free_gib
        # Downloads use a single owned store, without duplicate full copies.
        needed = float(spec["weights_gib"]) * 1.2 + 6
        if free < needed:
            return False, "Insufficient free disk space for this model and download/runtime files."
        return True, "Model files can be installed; selecting the model checks runtime and memory requirements."

    def catalog(self) -> dict:
        profiles = local_models.read_config().get("profiles", {})
        hardware = None if self.test_mode else local_setup.detect_hardware()
        disk_free_gib = None if self.test_mode else local_setup.disk_free(self.root)
        rows = []
        with self._lock:
            for spec in _catalog_specs():
                state = dict(self._states.get(spec["id"], {}))
                installed = spec["id"] in profiles
                eligible, reason = self._compatibility(spec, hardware=hardware, disk_free_gib=disk_free_gib)
                saved_status = str(state.get("status") or "not_installed")
                # A profile is written near the end of finalization. Keep the
                # active state visible until _run records its completion
                # receipt, so the green check and unread flag arrive together.
                status = (saved_status if saved_status in {
                    "preparing", "downloading", "paused", "finalizing", "cancelling",
                } else ("installed" if installed else saved_status))
                if status == "installed" and not installed:
                    status = "not_installed"
                ready = installed and status == "installed"
                total = int(state.get("total_bytes") or round(float(spec.get("weights_gib", 0)) * local_setup.GIB))
                completed = min(total, max(0, int(state.get("completed_bytes") or (total if installed else 0))))
                progress = 1.0 if installed else (completed / total if total else 0.0)
                rows.append({
                    "id": spec["id"], "model": spec["model"], "display_name": spec.get("display_name") or local_setup.display_name(spec["model"]),
                    "setup_mode": "install", "parameters_b": spec["parameters_b"],
                    "model_card": spec.get("model_card", ""), "runtime_recipe": spec.get("runtime_recipe", ""),
                    "weights_gib": spec.get("weights_gib"), "working_gib": spec.get("working_gib"),
                    "context_tokens": spec.get("context_tokens", 32768), "vision": bool(spec.get("vision")),
                    "status": status, "installed": ready, "eligible": eligible,
                    "reason": reason, "completed_bytes": completed, "total_bytes": total,
                    "progress": round(progress, 5), "message": str(state.get("message") or ""),
                    "completion_unread": bool(state.get("completion_unread", False) and ready),
                })
        return {"models": rows, "models_directory": str(self.root), "multiple_downloads": True}

    def connect(self, identifier: str, body: dict, *, transport=None) -> dict:
        """Verify a private external preset before registering it; never select it."""
        spec = self._spec(identifier)
        if not spec.get("accepts_external_profile"):
            raise ValueError("Use the existing installer for this managed local model.")
        allowed = {"base_url", "model", "api_key", "context_tokens", "max_output_tokens", "timeout_seconds"}
        if not isinstance(body, dict) or set(body) - allowed:
            raise ValueError("Unsupported connection options. Configure only the private server, served model, key and context limits.")
        previous = local_models.read_config().get("profiles", {}).get(identifier, {})
        context = body.get("context_tokens", previous.get("context_tokens", spec["context_tokens"]))
        raw = {
            "id": identifier, "display_name": spec["display_name"],
            "model": body.get("model") or previous.get("model") or spec.get("hf_model") or spec["model"],
            "base_url": body.get("base_url") or previous.get("base_url") or "",
            "api_key": body.get("api_key", previous.get("api_key", "")),
            "runtime": "compatible", "vision": True, "context_tokens": context,
            "max_output_tokens": body.get("max_output_tokens", spec["max_output_tokens"]),
            "timeout_seconds": body.get("timeout_seconds", spec.get("timeout_seconds", 900)),
            "request_options": spec.get("request_options", {}),
        }
        profile = local_models.validate_profile(raw)
        if profile["context_tokens"] > spec["max_context"]:
            raise ValueError(f"This preset supports at most {spec['max_context']:,} context tokens. "
                             "Use a value within the model limit and the running server's configured context.")
        receipt = local_models.probe_profile_value(profile, transport=transport)
        if not receipt.get("tools_verified"):
            raise ValueError(receipt["message"] + " The previous profile was preserved; no model or provider was changed.")
        with local_models._LOCK:
            # Explicitly attaching a private server gives ownership to the user.
            # Preserve downloaded files and other saved profiles.
            data = local_models.read_config()
            data["profiles"][identifier] = profile
            local_models.write_config(data)
        return {**self.catalog(), "probe": receipt}

    def _require_managed_download(self, identifier: str) -> dict:
        spec = self._spec(identifier)
        return spec

    def _set(self, identifier: str, **values: object) -> None:
        with self._lock:
            state = self._states.setdefault(identifier, {})
            pause = self._pause.get(identifier)
            if values.get("status") in {"downloading", "preparing"} and pause and pause.is_set():
                values["status"] = "paused"
            state.update(values, updated_at=time.time())
            self._write_states()

    def start(self, identifier: str) -> dict:
        spec = self._require_managed_download(identifier)
        eligible, reason = self._compatibility(spec)
        if not eligible:
            raise ValueError(reason)
        with self._lock:
            if identifier in local_models.read_config().get("profiles", {}):
                return self.catalog()
            thread = self._threads.get(identifier)
            if thread and thread.is_alive():
                self._pause[identifier].clear()
                self._set(identifier, status="downloading", message="Resuming download.")
                return self.catalog()
            pause_event, cancel_event = threading.Event(), threading.Event()
            self._preserve_on_cancel.discard(identifier)
            self._pause[identifier], self._cancel[identifier] = pause_event, cancel_event
            self._set(identifier, status="preparing", message="Preparing the private model download.", completion_unread=False)
            thread = threading.Thread(target=self._run, args=(spec, pause_event, cancel_event), name=f"local-model-{identifier}", daemon=True)
            self._threads[identifier] = thread
            thread.start()
        return self.catalog()

    def pause(self, identifier: str) -> dict:
        self._require_managed_download(identifier)
        with self._lock:
            event = self._pause.get(identifier)
            thread = self._threads.get(identifier)
            if not event or not thread or not thread.is_alive():
                raise ValueError("This model is not currently downloading.")
            event.set()
            self._set(identifier, status="paused", message="Download paused. Continue keeps the downloaded part.")
        return self.catalog()

    def resume(self, identifier: str) -> dict:
        return self.start(identifier)

    def abandon(self, identifier: str) -> dict:
        self._require_managed_download(identifier)
        with self._lock:
            cancel = self._cancel.get(identifier)
            pause = self._pause.get(identifier)
            if cancel:
                cancel.set()
            self._preserve_on_cancel.discard(identifier)
            if pause:
                pause.clear()
            self._set(identifier, status="cancelling", message="Removing the partial download.")
            thread = self._threads.get(identifier)
            process = self._processes.get(identifier)
        if process is not None and getattr(process, "poll")() is None:
            local_setup.stop_managed(process)
        if thread and thread.is_alive():
            thread.join(timeout=8)
        if not thread or not thread.is_alive():
            self._cleanup_partial(identifier)
            if identifier in local_models.read_config().get("profiles", {}):
                # Finalization may have atomically committed just before this
                # cancellation request. Abandon only removes an incomplete
                # download; it is never an installed-model removal operation.
                self._set(identifier, status="installed", message="Model files installed.")
            else:
                self._set(identifier, status="not_installed", completed_bytes=0, total_bytes=0, message="", completion_unread=False)
        return self.catalog()

    def acknowledge(self, identifier: str) -> dict:
        self._spec(identifier)
        self._set(identifier, completion_unread=False)
        return self.catalog()

    def ensure_ready(self, identifier: str) -> None:
        """Start the installation-owned runtime when a reviewed model is selected.

        Custom compatible-server profiles remain user-owned and are never
        started here. Test downloads intentionally skip a real inference daemon.
        """
        spec = self._spec(identifier)
        data = local_models.read_config()
        profile = data.get("profiles", {}).get(identifier)
        if not profile:
            raise ValueError("Install this local model before selecting it.")
        profile = local_models.validate_profile(profile)
        if profile["runtime"] == "compatible":
            # Existing private-server profiles are owned by the user.
            return
        if self.test_mode:
            return
        settings = data.get("managed") or {}
        if not settings or str(profile.get("runtime")) != "ollama":
            raise ValueError("The installation-owned local runtime is missing. Reinstall this reviewed model.")
        port = int(settings.get("port") or 11435)
        endpoint = f"http://127.0.0.1:{port}"
        minimum, pinned = spec.get("min_ollama_version"), settings.get("runtime_version")
        if minimum and pinned and pinned != "user-installed":
            local_setup.verify_server_version(pinned, minimum=minimum)
        with self._serve_lock:
            previous = (None, None)
            process = None
            # Release only the runtime owned by this manager. Admission against
            # free memory otherwise counts our current model as an unrelated
            # consumer and makes a same-GPU model switch impossible.
            switching_owned = (self._serving_identifier == "ollama"
                               and (self._serving_profile_identifier != identifier or self._serving_settings != settings))
            if switching_owned:
                previous = self._stop_owned_serving()
            try:
                # Only a live, unchanged owned runtime has already admitted
                # this model. A stale selection after process exit is not an
                # exemption from checking current inference memory again.
                same_owned_model_running = (
                    self._serving_identifier == "ollama"
                    and self._serving_profile_identifier == identifier
                    and self._serving_settings == settings
                    and self._serving_process is not None
                    and self._serving_process.poll() is None
                )
                if not same_owned_model_running:
                    selected_spec = {**spec, "context_tokens": profile["context_tokens"]}
                    admission = local_setup.make_plan(local_setup.detect_hardware(), [selected_spec],
                                                     disk_free_gib=float("inf"))["models"][0]
                    if not admission["eligible"]:
                        raise ValueError(admission["reason"].replace("not downloaded", "not loaded")
                                         + " Installed files and the current model selection were preserved.")
                response = None
                try:
                    with httpx.Client(timeout=1.5, trust_env=False, follow_redirects=False) as client:
                        response = client.get(endpoint + "/api/version")
                except httpx.RequestError:
                    pass
                if response is not None:
                    actual = local_models.check_http(response).get("version")
                    local_setup.verify_server_version(actual, minimum=minimum, pinned=pinned)
                    local_models.ollama_preflight(profile)
                    if self._serving_identifier == "ollama":
                        self._serving_profile_identifier = identifier
                    return
                if (self._serving_process is not None and self._serving_process.poll() is None
                        and self._serving_identifier == "ollama"):
                    self._serving_profile_identifier = identifier
                    return
                if not switching_owned:
                    previous = self._stop_owned_serving()
                process = local_setup.start_managed(settings)
                if minimum and (not pinned or pinned == "user-installed"):
                    with httpx.Client(timeout=2, trust_env=False) as client:
                        local_setup.check_runtime_version(client, port, minimum)
                local_models.ollama_preflight(profile)
            except BaseException:
                if process is not None:
                    local_setup.stop_managed(process)
                self._restore_owned_serving(previous)
                raise
            self._serving_process = process
            self._serving_identifier = "ollama"
            self._serving_settings = dict(settings)
            self._serving_profile_identifier = identifier

    def _stop_owned_serving(self) -> tuple[str | None, dict | None]:
        """Stop only a process this manager started; preserve its restart recipe."""
        previous = (self._serving_identifier, self._serving_settings)
        if self._serving_process is not None:
            local_setup.stop_managed(self._serving_process)
        self._serving_process = None
        self._serving_identifier = None
        self._serving_settings = None
        self._serving_profile_identifier = None
        return previous

    def _restore_owned_serving(self, previous: tuple[str | None, dict | None]) -> None:
        identifier, settings = previous
        if not identifier or not settings:
            return
        try:
            if identifier != "ollama":
                return
            process = local_setup.start_managed(settings)
            self._serving_process = process
            self._serving_identifier, self._serving_settings = identifier, settings
            self._serving_profile_identifier = None
        except Exception:
            # Keep the previous selection and files. Its next explicit request
            # can retry startup; never change provider to hide a runtime failure.
            pass

    def shutdown(self) -> None:
        with self._lock:
            active = list(self._threads)
            for identifier in active:
                self._preserve_on_cancel.add(identifier)
                self._cancel.get(identifier, threading.Event()).set()
                self._pause.get(identifier, threading.Event()).clear()
        # Give the download thread a short chance to close its HTTP stream and
        # shut down Ollama itself. An immediate daemon kill can leave Ollama's
        # newest partial tail unusable on the next application launch.
        for identifier in active:
            thread = self._threads.get(identifier)
            if thread and thread.is_alive():
                thread.join(timeout=3)
        with self._lock:
            processes = list(self._processes.values())
        for process in processes:
            if getattr(process, "poll")() is None:
                local_setup.stop_managed(process)
        with self._serve_lock:
            self._stop_owned_serving()

    def purge_test_artifacts(self) -> None:
        """Remove test-mode profiles, downloads and receipts; never used by the UI."""
        if not self.test_mode:
            raise ValueError("Test cleanup is available only in test mode.")
        for spec in _catalog_specs():
            local_models.delete_profile(spec["id"])
        shutil.rmtree(self.root, ignore_errors=True)
        with self._lock:
            self._states = {}
            self._write_states()

    def _wait_if_paused(self, identifier: str, pause: threading.Event, cancel: threading.Event) -> None:
        while pause.is_set():
            if cancel.wait(.1):
                raise DownloadCancelled()
        if cancel.is_set():
            raise DownloadCancelled()

    def _run(self, spec: dict, pause: threading.Event, cancel: threading.Event) -> None:
        identifier = spec["id"]
        try:
            if self.test_mode:
                self._test_download(spec, pause, cancel)
            else:
                self._ollama_download(spec, pause, cancel)
            self._set(identifier, status="installed", progress=1, completion_unread=True,
                      completed_bytes=self._states[identifier].get("total_bytes", 0),
                      message="Model files installed. Runtime readiness is checked when selected.")
        except DownloadCancelled:
            if identifier in local_models.read_config().get("profiles", {}):
                # Cancellation lost to the final atomic registration. Keep its
                # completed profile, receipt and files rather than presenting an
                # installed model as an abandoned partial download.
                self._set(identifier, status="installed", completion_unread=True,
                          message="Model files installed.")
                return
            with self._lock:
                preserve = identifier in self._preserve_on_cancel
                self._preserve_on_cancel.discard(identifier)
            if preserve:
                self._set(identifier, status="paused", completion_unread=False,
                          message="Download paused when the local service stopped.")
            else:
                self._cleanup_partial(identifier)
                self._set(identifier, status="not_installed", completed_bytes=0, total_bytes=0,
                          completion_unread=False, message="")
        except Exception as exc:
            with self._lock:
                preserve = cancel.is_set() and identifier in self._preserve_on_cancel
                self._preserve_on_cancel.discard(identifier)
            if preserve:
                self._set(identifier, status="paused", completion_unread=False,
                          message="Download paused when the local service stopped.")
            else:
                self._set(identifier, status="failed", message=str(exc), completion_unread=False)

    def _test_download(self, spec: dict, pause: threading.Event, cancel: threading.Event) -> None:
        identifier = spec["id"]
        stage = private_directory(self.root / ".downloads" / identifier)
        partial = stage / "model.part"
        total = int(os.getenv("LIQUID_AGENT_LOCAL_MODEL_TEST_BYTES") or 8 * 1024 * 1024)
        completed = partial.stat().st_size if partial.exists() else 0
        self._set(identifier, status="downloading", total_bytes=total, completed_bytes=completed, message="Downloading model files.")
        with partial.open("ab") as stream:
            while completed < total:
                self._wait_if_paused(identifier, pause, cancel)
                chunk = min(128 * 1024, total - completed)
                stream.write(b"\0" * chunk)
                stream.flush()
                completed += chunk
                self._set(identifier, status="downloading", total_bytes=total, completed_bytes=completed)
                time.sleep(.025)
        self._set(identifier, status="finalizing", message="Checking the downloaded model.")
        time.sleep(.08)
        self._wait_if_paused(identifier, pause, cancel)
        alias = local_setup.ollama_alias(spec)
        profile = {"id": identifier, "model": alias,
            "display_name": spec.get("display_name") or local_setup.display_name(spec["model"]),
            "base_url": "http://127.0.0.1:11435/v1", "runtime": "ollama",
            "vision": spec["vision"], "context_tokens": spec.get("context_tokens", 32768),
            **local_setup.generation_settings(spec)}
        local_models.save_profile(profile)
        shutil.rmtree(stage, ignore_errors=True)

    @staticmethod
    def _generation_settings(spec: dict) -> dict:
        settings = local_setup.generation_settings(spec)
        if spec.get("expanded_managed") and spec.get("runtime") == "ollama":
            settings["request_options"] = spec.get("ollama_request_options", {})
        return settings

    def _ollama_download(self, spec: dict, pause: threading.Event, cancel: threading.Event) -> None:
        identifier = spec["id"]
        private_directory(self.root)
        stage = private_directory(self.root / ".downloads" / identifier)
        stage_models = private_directory(stage / "ollama")
        hardware = local_setup.detect_hardware()
        while not self._runtime_lock.acquire(timeout=.1):
            self._wait_if_paused(identifier, pause, cancel)
        try:
            self._wait_if_paused(identifier, pause, cancel)
            binary = local_setup.install_runtime(
                self.root, hardware, progress=lambda message: self._set(identifier, message=message),
                checkpoint=lambda: self._wait_if_paused(identifier, pause, cancel))
        finally:
            self._runtime_lock.release()
        self._wait_if_paused(identifier, pause, cancel)
        success = False
        blobs: dict[str, tuple[int, int]] = {}
        alias = local_setup.ollama_alias(spec)
        port = _free_port()
        process = local_setup.start_managed({"binary": str(binary), "models_dir": str(stage_models), "port": port})
        with self._lock:
            self._processes[identifier] = process
        try:
            if spec.get("min_ollama_version"):
                with httpx.Client(timeout=10, trust_env=False, follow_redirects=False) as client:
                    local_setup.check_runtime_version(client, port, spec["min_ollama_version"])
            while not success:
                paused = False
                self._set(identifier, status="downloading", message="Downloading model files.")
                try:
                    with httpx.Client(timeout=httpx.Timeout(None, connect=10), trust_env=False, follow_redirects=False) as client:
                        with client.stream("POST", f"http://127.0.0.1:{port}/api/pull", json={"model": spec["model"], "stream": True}) as response:
                            response.raise_for_status()
                            for line in response.iter_lines():
                                if cancel.is_set():
                                    raise DownloadCancelled()
                                if pause.is_set():
                                    # Closing the active pull stream stops this
                                    # transfer while keeping the same staging
                                    # daemon alive. A new pull request to that
                                    # daemon resumes Ollama's verified partial
                                    # blobs without reopening corrupt tails.
                                    raise DownloadPaused()
                                if not line:
                                    continue
                                event = json.loads(line)
                                if event.get("error"):
                                    detail = re.sub(r"[\r\n\x00-\x1f]+", " ", str(event["error"]))[:240]
                                    raise ValueError(f"The local runtime rejected this reviewed model download: {detail}")
                                total = int(event.get("total") or 0)
                                completed = int(event.get("completed") or 0)
                                progress = {"status": "downloading",
                                            "message": str(event.get("status") or "Downloading model files.")}
                                # Pull streams report each layer separately. Keep
                                # all layers instead of replacing the large weight
                                # receipt with the last tiny metadata layer.
                                if total > 0:
                                    digest = str(event.get("digest") or "weights")
                                    previous = blobs.get(digest, (0, 0))
                                    blobs[digest] = (total, min(total, max(previous[1], completed)))
                                    progress["total_bytes"] = sum(item[0] for item in blobs.values())
                                    progress["completed_bytes"] = sum(item[1] for item in blobs.values())
                                self._set(identifier, **progress)
                                success = event.get("status") == "success"
                except DownloadPaused:
                    paused = True
                if paused:
                    self._wait_if_paused(identifier, pause, cancel)
                elif not success:
                    raise ValueError("Model download ended without a completion receipt.")
            self._wait_if_paused(identifier, pause, cancel)
            self._set(identifier, status="finalizing", message="Checking and registering the downloaded model.")
            with httpx.Client(timeout=60, trust_env=False, follow_redirects=False) as client:
                created = client.post(f"http://127.0.0.1:{port}/api/create", json={"model": alias, "from": spec["model"],
                    "parameters": {"num_ctx": spec.get("context_tokens", 32768),
                                   **spec.get("ollama_parameters", {})}, "stream": False})
                if local_models.check_http(created).get("status") != "success":
                    raise ValueError("The downloaded model could not be registered.")
                shown = local_models.check_http(client.post(f"http://127.0.0.1:{port}/api/show", json={"model": alias}))
                capabilities = set(shown.get("capabilities") or [])
                if shown.get("remote_model") or shown.get("remote_host"):
                    raise ValueError("This Ollama tag forwards requests to a remote server and cannot be installed as a local model.")
                if "tools" not in capabilities or (spec.get("vision") and "vision" not in capabilities):
                    raise ValueError("The downloaded runtime manifest did not confirm tools and image input.")
        finally:
            if process.poll() is None:
                local_setup.stop_managed(process)
            with self._lock:
                if self._processes.get(identifier) is process:
                    self._processes.pop(identifier, None)
        with self._merge_lock:
            destination = private_directory(self.root / "ollama")
            # Staging also contains this temporary daemon's log and private
            # runtime-home. Only Ollama model data belongs in the shared store.
            for name in ("blobs", "metadata", "manifests", "manifests-v2"):
                self._merge_tree(stage_models / name, destination / name)
            with local_models._LOCK:
                local_models.save_profile({"id": identifier, "model": alias,
                    "display_name": spec.get("display_name") or local_setup.display_name(spec["model"]),
                    "base_url": "http://127.0.0.1:11435/v1", "runtime": "ollama", "vision": spec["vision"],
                    "context_tokens": spec.get("context_tokens", 32768), **local_setup.generation_settings(spec)})
                data = local_models.read_config()
                data["managed"] = {"binary": str(binary), "models_dir": str(self.root / "ollama"), "port": 11435,
                                   "runtime_version": local_setup.RUNTIME_VERSION}
                local_models.write_config(data)
        shutil.rmtree(stage, ignore_errors=True)

    @staticmethod
    def _merge_tree(source: Path, destination: Path) -> None:
        for path in source.rglob("*"):
            relative = path.relative_to(source)
            target = destination / relative
            if path.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                if target.stat().st_size != path.stat().st_size:
                    raise ValueError("A local model blob conflicts with an existing owned file.")
                continue
            try:
                os.link(path, target)
            except OSError:
                shutil.copy2(path, target)

    def _cleanup_partial(self, identifier: str) -> None:
        shutil.rmtree(self.root / ".downloads" / identifier, ignore_errors=True)

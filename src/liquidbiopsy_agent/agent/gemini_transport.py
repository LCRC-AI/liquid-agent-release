"""Gemini wire adapter for the shared, capability-limited conversation controller.

Only the controller's privacy-reviewed text and local-tool summaries enter this
adapter. It does not read datasets, execute tools, upload files, or select models.
"""
from __future__ import annotations

import asyncio
import json
import queue
import threading
import uuid
from pathlib import Path
from typing import Any

import httpx

from .codex_transport import CodexError
from .gemini_models import GEMINI_BASE_URL, validate_model_selection


def _check_response(response: httpx.Response, model: str) -> dict:
    if not response.is_success:
        code = response.status_code
        hint = ("Quota or rate limit reached. Check this project's Free Tier limits in Google AI Studio; wait before retrying."
                if code == 429 else "Request rejected. Check the Gemini API key and model/request configuration." if code == 400
                else "Check the Gemini API key and project permissions." if code in {401, 403}
                else "Check the selected model's availability." if code == 404
                else "Check Google service status and connectivity.")
        # Provider errors can echo credentials or supplied content.
        raise CodexError(f"Gemini API HTTP {code}. {hint} No fallback or paid upgrade was used.")
    data = response.json()
    actual = data.get("modelVersion", model)
    if actual != model and not actual.startswith(model + "-"):
        raise CodexError("Gemini returned a different model; refusing an unapproved model/cost change.")
    candidates = data.get("candidates") or []
    if not candidates:
        raise CodexError("Gemini returned no candidate (possibly blocked). Review the request; no fallback was used.")
    if candidates[0].get("finishReason") != "STOP":
        raise CodexError("Gemini did not complete the response (output limit or safety filter). No partial tool calls were executed.")
    return data


def _text(content: dict) -> str:
    return "\n".join(p["text"] for p in content.get("parts", []) if p.get("text") and not p.get("thought"))


def generate_summary(api_key: str, model: str, prompt: str) -> tuple[str, str, dict]:
    from .privacy import SummaryPrompt
    if not isinstance(prompt, SummaryPrompt):
        raise ValueError("Gemini requires a privacy-reviewed summary prompt.")
    model = validate_model_selection(model)
    with httpx.Client(timeout=30, trust_env=False, follow_redirects=False) as client:
        response = client.post(f"{GEMINI_BASE_URL}/models/{model}:generateContent",
                               headers={"x-goog-api-key": api_key}, json={
            "contents": [{"role": "user", "parts": [{"text": str(prompt)}]}],
            "generationConfig": {"maxOutputTokens": 4096, "thinkingConfig": {"thinkingLevel": "LOW"}},
        })
    data = _check_response(response, model)
    text = _text(data["candidates"][0]["content"])
    if not text:
        raise CodexError("Gemini returned an empty answer.")
    return text, data.get("modelVersion", model), data.get("usageMetadata", {})


class GeminiTransport:
    """Adapt native function calls to the controller's existing event contract."""

    def __init__(self, *, home: Path, api_key: str, http_transport: Any = None) -> None:
        self.home, self._key = home, api_key
        self._http_transport = http_transport
        self.events: queue.Queue = queue.Queue()
        self._guard = threading.RLock()
        self._cancel = threading.Event()
        self._steering: queue.Queue = queue.Queue()
        self._worker: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task | None = None
        self._pending: dict[str, asyncio.Future] = {}
        self._closed = False
        self._accepting_steering = False
        self._turns: list[list[dict]] = []
        self._thread_id = ""
        self._turn_id = ""

    def request(self, method: str, params: dict, **_: Any) -> dict:
        if method in {"thread/start", "thread/resume"}:
            self._model = validate_model_selection(params["model"])
            self._instructions = params["baseInstructions"] + "\n" + params.get("developerInstructions", "")
            self._tools = [{"name": t["name"], "description": t["description"],
                            "parametersJsonSchema": t["inputSchema"]} for t in params["dynamicTools"]]
            self._thread_id = str(uuid.uuid4())
            path = self.home / "gemini.json"
            if method == "thread/resume":
                if not path.is_file():
                    raise CodexError("No rollout found for thread id (Gemini transcript unavailable).")
                saved = json.loads(path.read_text())
                if saved["id"] != params["threadId"] or saved["model"] != self._model:
                    raise CodexError("Gemini conversation identity mismatch.")
                self._thread_id, self._turns = saved["id"], saved["turns"]
            return {"thread": {"id": self._thread_id}, "model": self._model}
        if params.get("threadId") != self._thread_id:
            raise CodexError("Gemini conversation identity mismatch.")
        if method == "turn/start":
            if self._worker:
                self._worker.join(timeout=2)
                if self._worker.is_alive():
                    raise CodexError("The previous Gemini turn is still stopping.")
            if self._closed:
                raise CodexError("Gemini connection is closed.")
            self._cancel.clear()
            self._steering = queue.Queue()
            self._turn_id = str(uuid.uuid4())
            self._accepting_steering = True
            text = "\n".join(i["text"] for i in params["input"])
            self._worker = threading.Thread(target=self._run, args=(text,), daemon=True, name="liquid-gemini")
            self._worker.start()
            return {"turn": {"id": self._turn_id}}
        if method == "turn/interrupt":
            self._interrupt()
            return {}
        if method == "turn/steer":
            with self._guard:
                if params.get("expectedTurnId") != self._turn_id or not self._accepting_steering:
                    raise CodexError("Gemini turn already ended. Send this as a new message.")
                self._steering.put("\n".join(i["text"] for i in params["input"]))
            return {}
        raise CodexError("Unsupported Gemini controller operation.")

    def _event(self, method: str, **params: Any) -> None:
        self.events.put({"method": method, "params": {
            "threadId": self._thread_id, "turnId": self._turn_id, **params}})

    def _run(self, text: str) -> None:
        try:
            asyncio.run(self._generate(text))
        finally:
            with self._guard:
                self._loop = self._task = None
                self._pending.clear()

    async def _generate(self, text: str) -> None:
        with self._guard:
            self._loop, self._task = asyncio.get_running_loop(), asyncio.current_task()
        current = [{"role": "user", "parts": [{"text": text}]}]
        # Trim whole turns only, never orphan tool responses or thought signatures.
        contents = [row for turn in self._turns[-8:] for row in turn] + current
        status, error = "completed", None
        try:
            async with httpx.AsyncClient(timeout=60, trust_env=False, follow_redirects=False,
                                         transport=self._http_transport) as client:
                for _ in range(26):
                    if self._cancel.is_set():
                        raise asyncio.CancelledError()
                    response = await client.post(f"{GEMINI_BASE_URL}/models/{self._model}:generateContent",
                                                 headers={"x-goog-api-key": self._key}, json={
                        "systemInstruction": {"parts": [{"text": self._instructions}]},
                        "contents": contents, "tools": [{"functionDeclarations": self._tools}],
                        "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}},
                        "generationConfig": {"maxOutputTokens": 8192, "thinkingConfig": {"thinkingLevel": "LOW"}},
                    })
                    data = _check_response(response, self._model)
                    content = data["candidates"][0]["content"]
                    # Keep the entire model content, including opaque signatures.
                    contents.append(content)
                    current.append(content)
                    calls = [p["functionCall"] for p in content.get("parts", []) if p.get("functionCall")]
                    answer = _text(content)
                    if calls:
                        if answer:
                            self._event("item/completed", item={"id": str(uuid.uuid4()), "type": "agentMessage",
                                                               "phase": "commentary", "text": answer})
                        results = []
                        for call in calls:
                            if self._cancel.is_set():
                                raise asyncio.CancelledError()
                            identifier = str(uuid.uuid4())
                            future = asyncio.get_running_loop().create_future()
                            with self._guard:
                                self._pending[identifier] = future
                            self.events.put({"method": "item/tool/call", "id": identifier, "params": {
                                "threadId": self._thread_id, "turnId": self._turn_id,
                                "tool": call["name"], "arguments": call.get("args", {})}})
                            result = await future
                            with self._guard:
                                self._pending.pop(identifier, None)
                            value = "\n".join(i["text"] for i in result.get("contentItems", []) if i.get("type") == "inputText")
                            function_response = {"name": call["name"], "response": {
                                "result": json.loads(value) if value else {}, "success": result.get("success", False)}}
                            if call.get("id"):
                                function_response["id"] = call["id"]
                            results.append({"functionResponse": function_response})
                        row = {"role": "user", "parts": results}
                        contents.append(row)
                        current.append(row)
                    steered = False
                    with self._guard:
                        while not self._steering.empty():
                            row = {"role": "user", "parts": [{"text": self._steering.get_nowait()}]}
                            current.append(row)
                            contents.append(row)
                            steered = True
                        if not calls and not steered:
                            self._accepting_steering = False
                    if calls or steered:
                        continue
                    if not answer:
                        raise CodexError("Gemini returned no final answer.")
                    self._turns = self._turns[-7:] + [current]
                    from .codex_runtime import _atomic_json
                    _atomic_json(self.home / "gemini.json", {"id": self._thread_id, "model": self._model, "turns": self._turns})
                    self._event("item/completed", item={"id": str(uuid.uuid4()), "type": "agentMessage",
                                                       "phase": "final_answer", "text": answer})
                    break
                else:
                    raise CodexError("Gemini tool-call budget reached. Review the outputs before continuing.")
        except asyncio.CancelledError:
            status = "interrupted"
        except httpx.TimeoutException:
            status, error = "failed", "Gemini request timed out. Check connectivity and Google service status; this does not establish a key or balance problem."
        except httpx.RequestError:
            status, error = "failed", "Could not connect to the Gemini API. Check network connectivity and regional availability."
        except Exception as exc:
            from .llm import _compact_error_message
            status, error = "failed", _compact_error_message(str(exc).replace(self._key, "[redacted]"))
        with self._guard:
            self._accepting_steering = False
        self._event("turn/completed", turn={"id": self._turn_id, "status": status, "error": error})

    def respond(self, identifier: str, result: dict) -> None:
        with self._guard:
            future, loop = self._pending.get(identifier), self._loop
            if future is not None and loop is not None and not loop.is_closed():
                def resolve() -> None:
                    if not future.done():
                        future.set_result(result)
                try:
                    loop.call_soon_threadsafe(resolve)
                except RuntimeError:
                    pass  # The response arrived while cancellation closed the loop.

    def reject(self, identifier: str) -> None:
        self.respond(identifier, {"success": False, "contentItems": []})

    def _interrupt(self) -> None:
        self._cancel.set()
        with self._guard:
            self._accepting_steering = False
            if self._loop is not None and not self._loop.is_closed() and self._task is not None:
                try:
                    self._loop.call_soon_threadsafe(self._task.cancel)
                except RuntimeError:
                    pass  # A completed turn may already have closed its event loop.

    def close(self) -> None:
        self._closed = True
        self._interrupt()
        if self._worker:
            self._worker.join(timeout=3)

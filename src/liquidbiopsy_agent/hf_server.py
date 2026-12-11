"""Single-model admission gate around the pinned official HF Serve implementation.

This file can run directly in the isolated inference environment. Generation,
chat templates, vision processing and tool parsing remain Hugging Face's code.
"""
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

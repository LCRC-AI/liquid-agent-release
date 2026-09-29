"""Connect to the private address that was checked, without a second DNS lookup."""
from __future__ import annotations

import asyncio
import ipaddress
import socket

import httpx


def pinned_request(request: httpx.Request) -> httpx.Request:
    from .local_models import private_address

    host, port = request.url.host, request.url.port
    if request.url.scheme not in {"http", "https"}:
        raise ValueError("Local inference requires HTTP(S).")
    try:
        ipaddress.ip_address(host)
        addresses = [host]
    except ValueError:
        try:
            addresses = list(dict.fromkeys(r[4][0] for r in socket.getaddrinfo(
                host, port or (443 if request.url.scheme == "https" else 80), type=socket.SOCK_STREAM)))
        except OSError:
            raise ValueError("Cannot resolve the local model server.") from None
    if not addresses or not all(private_address(a) for a in addresses):
        raise ValueError("Local model server resolves outside the private network.")
    # Managed services bind IPv4; an explicit IPv6 address is also supported.
    address = next((a for a in addresses if ipaddress.ip_address(a).version == 4), addresses[0])
    return httpx.Request(request.method, request.url.copy_with(host=address),
                         headers=request.headers, stream=request.stream,
                         extensions={**request.extensions, "sni_hostname": host})


class LocalHTTPTransport(httpx.BaseTransport):
    def __init__(self, inner=None):
        self.inner = inner or httpx.HTTPTransport(trust_env=False)

    def handle_request(self, request):
        return self.inner.handle_request(pinned_request(request))

    def close(self):
        self.inner.close()


class AsyncLocalHTTPTransport(httpx.AsyncBaseTransport):
    def __init__(self, inner=None):
        self.inner = inner or httpx.AsyncHTTPTransport(trust_env=False)

    async def handle_async_request(self, request):
        pinned = await asyncio.to_thread(pinned_request, request)
        return await self.inner.handle_async_request(pinned)

    async def aclose(self):
        await self.inner.aclose()

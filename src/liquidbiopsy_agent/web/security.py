"""Reject browser requests before they can operate the local application.

CORS controls response readability, not execution of simple requests. This is
an origin/Host boundary for a local service, not authentication for a LAN server.
"""
from urllib.parse import urlsplit

from liquidbiopsy_agent.agent.local_models import private_address

DEV_ORIGINS = frozenset(f"http://{host}:{port}" for host in ("localhost", "127.0.0.1") for port in (5173, 4173))


def origin_tuple(value: str):
    try:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            return None
        return (url.scheme, url.hostname, url.port or (443 if url.scheme == "https" else 80))
    except ValueError:
        return None


def browser_request_error(request) -> str | None:
    host = request.url.hostname
    # Never accept an arbitrary DNS name just because it currently resolves to
    # loopback: an attacker can change its DNS answer after serving a web page.
    server_host = (request.scope.get("server") or (None,))[0]
    try:
        trusted = host == "localhost" or private_address(host or "")
    except ValueError:
        trusted = host == server_host and host not in {None, "0.0.0.0", "::"}
    if not trusted:
        return "Untrusted local application Host. Open the loopback or private IP address."
    if request.url.path == "/api/system/health" and request.method in {"GET", "HEAD", "OPTIONS"}:
        return None
    if not request.url.path.startswith("/api/"):
        return None
    allowed = {origin_tuple(str(request.base_url)), *(origin_tuple(o) for o in DEV_ORIGINS)}
    origin = request.headers.get("origin")
    if origin is not None and (origin_tuple(origin) is None or origin_tuple(origin) not in allowed):
        return "Requests from another website cannot operate the local application."
    # Cross-site image/navigation/beacon requests may omit Origin altogether.
    site = request.headers.get("sec-fetch-site")
    if origin is None and site in {"cross-site", "same-site"}:
        referer = origin_tuple(request.headers.get("referer", ""))
        if referer is None or referer not in allowed:
            return "Cross-site access to the local application API is blocked."
    return None

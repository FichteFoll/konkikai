"""Identity of the browser behind a request, shared by the Flask routes."""

from __future__ import annotations

from flask import request


def client_key() -> str:
    """The browser's ``X-Client-Id``, else ``anon:<address>`` of its first hop."""
    cid = (request.headers.get("X-Client-Id") or "").strip()
    if cid:
        return cid
    # Fallback: the first-hop address, so anonymous requests still share a bucket
    remote = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown")
    if isinstance(remote, str) and "," in remote:
        remote = remote.split(",")[0].strip()
    return f"anon:{remote}"

"""A minimal HTTP client that keeps connections alive between requests.

`urllib.request.urlopen` opens a new connection per call,
which for HTTPS means a TCP and TLS handshake on every AniList GraphQL request.
This module pools idle `http.client` connections per (scheme, host, port)
and reuses them, while keeping urllib's error contract:
HTTP errors raise `urllib.error.HTTPError`, transport failures raise `OSError`
or `urllib.error.URLError`.

Only the AniList GraphQL call sites use it.
It follows no redirects and ignores proxy environment variables.
Plain HTTP is supported for tests against a local server.
"""

from __future__ import annotations

import http.client
import io
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from types import TracebackType
from typing import Self

_MAX_IDLE_PER_KEY = 4
# Below typical server keep-alive limits, so that a connection a NAT or a suspend
# dropped silently is replaced instead of making the next call wait for its timeout.
_MAX_IDLE_S = 60.0
_now = time.monotonic  # tests monkeypatch it

# A pooled connection the server closed while idle fails with one of these
# before any response arrives; the request is then safe to send again.
# Windows reports a stale socket as ConnectionAbortedError (WinError 10053).
_STALE_ERRORS = (
    http.client.RemoteDisconnected,
    ConnectionResetError,
    ConnectionAbortedError,
    BrokenPipeError,
)

_Key = tuple[str, str, int]

_lock = threading.Lock()
# Per key, idle connections with the time they went idle, oldest first.
_idle: dict[_Key, list[tuple[http.client.HTTPConnection, float]]] = {}
_ssl_context = ssl.create_default_context()


class Response:
    """A completely read response, usable as a context manager like urllib's."""

    def __init__(
        self, status: int, reason: str, headers: http.client.HTTPMessage, body: bytes
    ) -> None:
        self.status = status
        self.reason = reason
        self.headers = headers
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


def urlopen(request: urllib.request.Request, *, timeout: float) -> Response:
    key, path = _target(request.full_url)
    conn, reused = _take(key, timeout)
    try:
        try:
            resp = _send(conn, request, path, timeout)
        except _STALE_ERRORS:
            if not reused:
                raise
            conn.close()
            conn = _connect(key, timeout)
            resp = _send(conn, request, path, timeout)
        body = resp.read()
    except BaseException as exc:
        conn.close()
        # The callers catch URLError and OSError, but not HTTPException.
        if isinstance(exc, http.client.HTTPException) and not isinstance(exc, OSError):
            raise urllib.error.URLError(exc) from exc
        raise

    if resp.will_close:
        conn.close()
    else:
        _give_back(key, conn)

    if resp.status >= 400:
        raise urllib.error.HTTPError(
            request.full_url, resp.status, resp.reason, resp.headers, io.BytesIO(body)
        )
    return Response(resp.status, resp.reason, resp.headers, body)


def _target(url: str) -> tuple[_Key, str]:
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"unsupported URL: {url}")
    port = parts.port or (443 if scheme == "https" else 80)
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    return (scheme, parts.hostname, port), path


def _take(key: _Key, timeout: float) -> tuple[http.client.HTTPConnection, bool]:
    expired: list[http.client.HTTPConnection] = []
    reusable = None
    with _lock:
        idle = _idle.get(key, [])
        cutoff = _now() - _MAX_IDLE_S
        while idle:
            conn, idle_since = idle.pop()
            if idle_since >= cutoff:
                reusable = conn
                break
            expired.append(conn)
    for conn in expired:
        conn.close()
    if reusable is not None:
        return reusable, True
    return _connect(key, timeout), False


def _give_back(key: _Key, conn: http.client.HTTPConnection) -> None:
    with _lock:
        idle = _idle.setdefault(key, [])
        if len(idle) < _MAX_IDLE_PER_KEY:
            idle.append((conn, _now()))
            return
    conn.close()


def _connect(key: _Key, timeout: float) -> http.client.HTTPConnection:
    scheme, host, port = key
    if scheme == "https":
        return http.client.HTTPSConnection(host, port, timeout=timeout, context=_ssl_context)
    return http.client.HTTPConnection(host, port, timeout=timeout)


def _send(
    conn: http.client.HTTPConnection,
    request: urllib.request.Request,
    path: str,
    timeout: float,
) -> http.client.HTTPResponse:
    # `conn.timeout` only applies when the socket is created,
    # so a reused connection needs its socket's timeout set directly.
    conn.timeout = timeout
    if conn.sock is not None:
        conn.sock.settimeout(timeout)
    conn.request(
        request.get_method(), path, body=request.data, headers=dict(request.header_items())
    )
    return conn.getresponse()

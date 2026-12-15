"""Tests for the kept-alive HTTP client used by the AniList call sites."""

from __future__ import annotations

import http.client
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import override

import pytest

from konkikai import http_keepalive


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        self.server.client_ports.append(self.client_address[1])
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        status, body, headers = 200, b'{"ok": true}', {}
        if self.path == "/limit":
            status, body, headers = 429, b"slow down", {"Retry-After": "7"}
        elif self.path == "/close":
            headers = {"Connection": "close"}
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        # "/short" announces more bytes than it sends, which makes the client's read incomplete.
        length = len(body) + 100 if self.path == "/short" else len(body)
        self.send_header("Content-Length", str(length))
        self.end_headers()
        self.wfile.write(body)
        # "/drop" closes the socket without announcing it, as an idle timeout does.
        if self.path in ("/close", "/drop", "/short"):
            self.close_connection = True

    @override
    def log_message(self, format, *args):
        pass


@pytest.fixture(autouse=True)
def empty_pool(monkeypatch):
    monkeypatch.setattr(http_keepalive, "_idle", {})


@pytest.fixture
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.client_ports = []
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=5)


def _post(server, path: str) -> urllib.request.Request:
    url = f"http://127.0.0.1:{server.server_address[1]}{path}"
    return urllib.request.Request(
        url, data=b"{}", headers={"Content-Type": "application/json"}, method="POST"
    )


def test_two_requests_share_one_connection(server):
    for _ in range(2):
        with http_keepalive.urlopen(_post(server, "/"), timeout=5) as resp:
            assert resp.status == 200
            assert resp.read() == b'{"ok": true}'

    assert len(server.client_ports) == 2
    assert len(set(server.client_ports)) == 1


def test_error_status_raises_http_error_with_headers_and_body(server):
    with pytest.raises(urllib.error.HTTPError) as caught:
        http_keepalive.urlopen(_post(server, "/limit"), timeout=5)

    assert caught.value.code == 429
    assert caught.value.headers["Retry-After"] == "7"
    assert caught.value.read() == b"slow down"


@pytest.mark.parametrize("closing_path", ["/close", "/drop"])
def test_request_after_server_closed_connection_uses_a_new_one(server, closing_path):
    with http_keepalive.urlopen(_post(server, closing_path), timeout=5) as resp:
        assert resp.status == 200

    with http_keepalive.urlopen(_post(server, "/"), timeout=5) as resp:
        assert resp.status == 200
        assert resp.read() == b'{"ok": true}'

    assert len(server.client_ports) == 2
    assert len(set(server.client_ports)) == 2


def test_connection_idle_beyond_the_bound_is_not_reused(server, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(http_keepalive, "_now", lambda: clock[0])
    with http_keepalive.urlopen(_post(server, "/"), timeout=5) as resp:
        assert resp.status == 200

    clock[0] += 61.0
    with http_keepalive.urlopen(_post(server, "/"), timeout=5) as resp:
        assert resp.status == 200

    assert len(server.client_ports) == 2
    assert len(set(server.client_ports)) == 2


def test_incomplete_body_raises_url_error(server):
    with pytest.raises(urllib.error.URLError) as caught:
        http_keepalive.urlopen(_post(server, "/short"), timeout=5)

    assert isinstance(caught.value.reason, http.client.IncompleteRead)

"""Unit tests for dual listeners and local-mode detection (no network bind of 8080 required)."""

from __future__ import annotations

import socket
import time
import urllib.error
import urllib.request

import pytest

from konkikai.web.dual_server import (
    ENV_KEY,
    DualServer,
    _TaggingMiddleware,
    is_local_request,
    local_ips,
)


def test_tagging_middleware_sets_environ():
    seen = {}

    def app(environ, start_response):
        seen["tag"] = environ.get(ENV_KEY)
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [b"ok"]

    mw = _TaggingMiddleware(app, "local")
    environ = {}
    status = []
    mw(environ, lambda s, h: status.append(s))
    assert seen["tag"] == "local"
    assert environ[ENV_KEY] == "local"


def test_loopback_listener_and_capabilities():
    from flask import Flask, jsonify, request

    from konkikai.web.dual_server import is_local_request as ilr

    app = Flask("test_dual")

    @app.route("/api/capabilities")
    def caps():
        return jsonify({"local": ilr(), "tag": request.environ.get(ENV_KEY)})

    dual = DualServer(app=app)
    port = dual.start_loopback()
    assert port > 0
    assert dual.loopback_url == f"http://127.0.0.1:{port}"

    url = f"http://127.0.0.1:{port}/api/capabilities"
    # small wait for thread
    for _ in range(50):
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                body = r.read().decode()
                break
        except Exception:
            time.sleep(0.05)
    else:
        dual.shutdown()
        pytest.fail("loopback did not become ready")

    import json

    data = json.loads(body)
    assert data["local"] is True
    assert data["tag"] == "local"

    dual.shutdown()
    # After shutdown, connection should fail
    time.sleep(0.1)
    with pytest.raises((urllib.error.URLError, ConnectionError, OSError)):
        urllib.request.urlopen(url, timeout=0.5)


def test_host_allowlist_concept():
    """Host check is in server.py; here we only ensure local tag is reliable."""
    from flask import Flask, jsonify

    app = Flask("test_host")
    results = []

    @app.route("/ping")
    def ping():
        results.append(is_local_request())
        return jsonify({"local": is_local_request()})

    dual = DualServer(app=app)
    port = dual.start_loopback()
    url = f"http://127.0.0.1:{port}/ping"
    with urllib.request.urlopen(url, timeout=2) as r:
        assert r.status == 200
    dual.shutdown()
    assert results
    assert results[0] is True


def test_loopback_listener_on_given_port():
    from flask import Flask

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]

    dual = DualServer(app=Flask("test_port"))
    try:
        assert dual.start_loopback(free_port) == free_port
        assert dual.loopback_url == f"http://127.0.0.1:{free_port}"
    finally:
        dual.shutdown()


def test_lan_toggle_is_rejected_from_lan_clients(monkeypatch):
    from konkikai.web import server

    dual = DualServer(app=server.app)
    monkeypatch.setattr(server, "dual_server", dual)
    monkeypatch.setattr(
        dual, "start_lan", lambda: pytest.fail("LAN client started the LAN listener")
    )
    monkeypatch.setattr(
        dual, "stop_lan", lambda: pytest.fail("LAN client stopped the LAN listener")
    )
    client = server.app.test_client()

    for enabled in (True, False):
        response = client.post("/api/lan", json={"enabled": enabled}, environ_base={ENV_KEY: "lan"})
        assert response.status_code == 403


def test_local_ips_lists_the_default_route_first(monkeypatch):
    class FakeSocket(socket.socket):
        def connect(self, address):
            pass

        def getsockname(self):
            return ("192.168.1.20", 50000)

    resolved = ["127.0.1.1", "172.17.0.1", "192.168.1.20"]
    monkeypatch.setattr(socket, "socket", FakeSocket)
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *_: [(None, None, None, "", (ip, 0)) for ip in resolved]
    )

    assert local_ips() == ["192.168.1.20", "172.17.0.1"]


@pytest.mark.parametrize(
    ("running", "listener", "expected"),
    [
        (True, "local", ["192.168.1.20"]),
        (True, "lan", None),
        (False, "local", None),
    ],
)
def test_lan_status_addresses(monkeypatch, running, listener, expected):
    from konkikai.web import server

    dual = DualServer(app=server.app)
    monkeypatch.setattr(dual, "_lan_server", object() if running else None)
    monkeypatch.setattr(server, "dual_server", dual)
    monkeypatch.setattr(server, "local_ips", lambda: ["192.168.1.20"])

    response = server.app.test_client().get("/api/lan", environ_base={ENV_KEY: listener})

    assert response.json["running"] is running
    assert response.json.get("addresses") == expected

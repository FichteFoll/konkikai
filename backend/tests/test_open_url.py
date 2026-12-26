"""Tests for POST /api/open_url (app-mode external links)."""

from __future__ import annotations

import sys
import threading

import pytest

from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY

LOCAL = {ENV_KEY: "local"}


@pytest.fixture
def client():
    return server.app.test_client()


@pytest.fixture
def capture_open(monkeypatch):
    seen: list[tuple] = []
    event = threading.Event()

    def fake_open(url, new=0, autoraise=True):
        seen.append((url, new))
        event.set()
        return True

    monkeypatch.setattr(server.webbrowser, "open", fake_open)
    return seen, event


def test_open_url_requires_local(client, capture_open):
    seen, _ = capture_open
    res = client.post(
        "/api/open_url",
        json={"url": "https://example.com"},
        content_type="application/json",
    )
    assert res.status_code == 403
    assert res.get_json()["ok"] is False
    assert seen == []


def test_open_url_requires_json_content_type(client, capture_open):
    seen, _ = capture_open
    res = client.post(
        "/api/open_url",
        data='{"url":"https://example.com"}',
        content_type="text/plain",
        environ_base=LOCAL,
    )
    assert res.status_code == 415
    assert res.get_json()["ok"] is False
    assert seen == []


def test_open_url_rejects_cross_site(client, capture_open):
    seen, _ = capture_open
    res = client.post(
        "/api/open_url",
        json={"url": "https://example.com"},
        content_type="application/json",
        environ_base=LOCAL,
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert res.status_code == 403
    assert res.get_json()["ok"] is False
    assert seen == []


def test_open_url_rejects_foreign_origin(client, capture_open):
    seen, _ = capture_open
    res = client.post(
        "/api/open_url",
        json={"url": "https://example.com"},
        content_type="application/json",
        environ_base=LOCAL,
        headers={"Origin": "https://evil.example"},
    )
    assert res.status_code == 403
    assert res.get_json()["ok"] is False
    assert seen == []


def test_open_url_rejects_rebinding_shaped_origin(client, capture_open):
    """Origin must be loopback; the allowlist does not consult Host.

    Host is a valid loopback name so the global Host allowlist does not
    short-circuit; rejection must come from the Origin check (403).
    """
    seen, _ = capture_open
    res = client.post(
        "/api/open_url",
        json={"url": "https://example.com"},
        content_type="application/json",
        environ_base=LOCAL,
        headers={
            "Origin": "http://evil.example",
            "Host": "127.0.0.1",
        },
    )
    assert res.status_code == 403
    assert res.get_json()["ok"] is False
    assert seen == []


def test_open_url_rejects_non_loopback_host_on_local_listener(client, capture_open):
    """DNS-rebinding shaped Host on the loopback listener is rejected early."""
    seen, _ = capture_open
    res = client.post(
        "/api/open_url",
        json={"url": "https://example.com"},
        content_type="application/json",
        environ_base=LOCAL,
        headers={
            "Origin": "http://127.0.0.1",
            "Host": "evil.example",
        },
    )
    assert res.status_code == 400
    assert seen == []


def test_open_url_allows_loopback_origin(client, capture_open):
    seen, event = capture_open
    res = client.post(
        "/api/open_url",
        json={"url": "https://example.com/ok"},
        content_type="application/json",
        environ_base=LOCAL,
        headers={"Origin": "http://127.0.0.1:5000", "Sec-Fetch-Site": "same-origin"},
    )
    assert res.status_code == 200
    assert event.wait(1.0)
    assert seen == [("https://example.com/ok", 2)]


def test_open_url_allows_ipv6_loopback_origin(client, capture_open):
    seen, event = capture_open
    res = client.post(
        "/api/open_url",
        json={"url": "https://example.com/v6"},
        content_type="application/json",
        environ_base=LOCAL,
        headers={"Origin": "http://[::1]:5000", "Sec-Fetch-Site": "same-origin"},
    )
    assert res.status_code == 200
    assert event.wait(1.0)
    assert seen == [("https://example.com/v6", 2)]


def test_open_url_requires_url(client, capture_open):
    for body in ({}, {"url": "  "}, {"url": 123}):
        res = client.post(
            "/api/open_url",
            json=body,
            content_type="application/json",
            environ_base=LOCAL,
        )
        assert res.status_code == 400, body


def test_open_url_rejects_non_http(client, capture_open):
    seen, _ = capture_open
    for bad in (
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://x",
        "not-a-url",
        "https:///path",
    ):
        res = client.post(
            "/api/open_url",
            json={"url": bad},
            content_type="application/json",
            environ_base=LOCAL,
        )
        assert res.status_code == 400, bad
        assert res.get_json()["ok"] is False
    assert seen == []


def test_open_url_rejects_control_characters(client, capture_open):
    seen, _ = capture_open
    res = client.post(
        "/api/open_url",
        json={"url": "https://example.com/\r\nX"},
        content_type="application/json",
        environ_base=LOCAL,
    )
    assert res.status_code == 400
    assert seen == []


def test_open_url_rejects_too_long(client, capture_open):
    seen, _ = capture_open
    res = client.post(
        "/api/open_url",
        json={"url": "https://example.com/" + ("a" * 2100)},
        content_type="application/json",
        environ_base=LOCAL,
    )
    assert res.status_code == 400
    assert seen == []


def test_open_url_opens_https(client, capture_open):
    seen, event = capture_open
    res = client.post(
        "/api/open_url",
        json={"url": "https://anilist.co/anime/1/"},
        content_type="application/json",
        environ_base=LOCAL,
    )
    assert res.status_code == 200
    assert res.get_json() == {"ok": True}
    assert event.wait(1.0)
    assert seen == [("https://anilist.co/anime/1/", 2)]


def test_open_url_accepts_uppercase_scheme(client, capture_open):
    seen, event = capture_open
    res = client.post(
        "/api/open_url",
        json={"url": "HTTPS://example.com/x"},
        content_type="application/json",
        environ_base=LOCAL,
    )
    assert res.status_code == 200
    assert event.wait(1.0)
    assert seen
    assert seen[0][0] == "HTTPS://example.com/x"


def test_open_url_reports_browser_failure(client, monkeypatch):
    monkeypatch.setattr(server.webbrowser, "open", lambda *a, **k: False)
    res = client.post(
        "/api/open_url",
        json={"url": "https://example.com"},
        content_type="application/json",
        environ_base=LOCAL,
    )
    assert res.status_code == 500
    assert res.get_json()["ok"] is False


def test_capabilities_exposes_can_open_url_local(client):
    res = client.get("/api/capabilities", environ_base=LOCAL)
    assert res.status_code == 200
    body = res.get_json()
    assert body["local"] is True
    assert body["can_open_url"] is True


@pytest.mark.parametrize("environ", [LOCAL, {}])
def test_capabilities_name_the_platform_of_the_host(client, environ):
    res = client.get("/api/capabilities", environ_base=environ)

    assert res.get_json()["platform"] == sys.platform


def test_capabilities_can_open_url_false_for_non_local(client):
    res = client.get("/api/capabilities")
    assert res.status_code == 200
    body = res.get_json()
    assert body["local"] is False
    assert body["can_open_url"] is False

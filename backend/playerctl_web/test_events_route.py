"""Integration test of the `/api/events` stream on the real Flask app."""

from __future__ import annotations

import json
import time

import pytest

from playerctl_web import events, server
from playerctl_web.dual_server import ENV_KEY


@pytest.fixture
def hub(monkeypatch):
    hub = events.EventHub()
    hub.register("status", lambda: {"result": "Playing"}, dedupe=False)
    hub.register("room", lambda: {"users": []}, local_only=True)
    hub.start()
    monkeypatch.setattr(events, "get_hub", lambda: hub)
    monkeypatch.setattr(events, "KEEPALIVE_S", 0.1)
    return hub


def _read_stream(response, wanted: set[str], timeout: float = 3.0) -> str:
    """Read chunks until every topic in ``wanted`` and one keepalive have arrived."""
    text = ""
    deadline = time.monotonic() + timeout
    for chunk in response.response:
        text += chunk.decode() if isinstance(chunk, bytes) else chunk
        if ": keepalive\n\n" in text and all(f"event: {t}\n" in text for t in wanted):
            return text
        if time.monotonic() > deadline:
            break
    pytest.fail(f"stream did not deliver {sorted(wanted)} and a keepalive: {text!r}")


def _events(text: str) -> dict[str, object]:
    out: dict[str, object] = {}
    for block in text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            out[lines["event"]] = json.loads(lines["data"])
    return out


@pytest.mark.parametrize(
    ("environ", "expected_topics"),
    [
        ({}, ["status"]),
        ({ENV_KEY: "local"}, ["status", "room"]),
    ],
    ids=["lan", "local"],
)
def test_event_stream_sends_topics_and_values(hub, environ, expected_topics):
    client = server.app.test_client()
    response = client.get("/api/events", buffered=False, environ_base=environ)
    try:
        assert response.status_code == 200
        assert response.mimetype == "text/event-stream"
        text = _read_stream(response, {"topics", *expected_topics})
    finally:
        response.close()

    assert text.startswith("retry: 2000\n\n")
    received = _events(text)
    assert received["topics"] == {"topics": expected_topics}
    assert received["status"] == {"result": "Playing"}
    assert ("room" in received) == ("room" in expected_topics)
    assert hub._subscriptions == []

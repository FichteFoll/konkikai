"""Immediate State pushes on local mpv changes and ping replies of SyncplayConnection."""

from __future__ import annotations

import time
from typing import Any

import pytest

from playerctl_web import mpv_client, mpv_ipc, syncplay_client
from playerctl_web.mpv_client import MpvEvent
from playerctl_web.syncplay_client import SyncplayConnection


class StubMpvClient:
    """Stands in for ``MpvClient``: ``cache`` backs ``get``, ``fresh`` backs ``get_fresh``.

    The two dicts diverge after a programmatic write, as with real mpv,
    whose ``property-change`` arrives after the reply to ``set_property``.
    """

    def __init__(self) -> None:
        self.cache: dict[str, Any] = {"pause": False, "speed": 1.0}
        self.fresh: dict[str, Any] = {"pause": False, "time-pos": 100.0, "speed": 1.0}

    def set(self, name: str, value: Any) -> None:
        self.cache[name] = value
        self.fresh[name] = value

    def get(self, name: str, default: Any = None) -> Any:
        value = self.cache.get(name)
        return default if value is None else value

    def get_fresh(self, name: str, default: Any = None) -> Any:
        value = self.fresh.get(name)
        return default if value is None else value

    def position(self) -> float | None:
        value = self.fresh.get("time-pos")
        return None if value is None else float(value)

    def subscribe(self, callback):
        return lambda: None


class RecordingConnection:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def send(self, obj: dict[str, Any]) -> None:
        self.sent.append(obj)

    def close(self) -> None:
        pass

    def states(self) -> list[dict[str, Any]]:
        return [msg["State"] for msg in self.sent if "State" in msg]


@pytest.fixture
def stub(monkeypatch) -> StubMpvClient:
    client = StubMpvClient()
    monkeypatch.setattr(mpv_client, "get_mpv_client", lambda: client)
    return client


@pytest.fixture
def mpv_writes(monkeypatch, stub) -> list[tuple[str, Any]]:
    """Record setter calls; they update only what ``get_fresh`` sees, emitting no events."""
    calls: list[tuple[str, Any]] = []

    def record(name: str, prop: str):
        def setter(value):
            calls.append((name, value))
            stub.fresh[prop] = value
            return {"ok": True}
        return setter

    monkeypatch.setattr(mpv_ipc, "set_pause", record("set_pause", "pause"))
    monkeypatch.setattr(mpv_ipc, "seek_absolute", record("seek_absolute", "time-pos"))
    monkeypatch.setattr(mpv_ipc, "set_rate", record("set_rate", "speed"))
    return calls


@pytest.fixture
def conn(monkeypatch, stub, mpv_writes) -> SyncplayConnection:
    monkeypatch.setenv("SIMULPLAY_OWN_MPV", "1")
    c = SyncplayConnection("127.0.0.1:1", "room", "me")
    c.connection = RecordingConnection()
    c._connected = True
    c._room_state_seen = c._join_synced = c._mpv_aligned = True
    c._last_reported_paused = False
    c._last_reported_pos = 100.0
    c._ps_mono = time.monotonic()
    # Pause from the cache: a sample right after an own write may still see the old value.
    monkeypatch.setattr(c, "_sample_mpv", lambda: (stub.position(), bool(stub.get("pause"))))
    return c


def test_local_pause_is_pushed_immediately(conn, stub):
    stub.set("pause", True)
    stub.set("time-pos", 100.2)

    conn._on_mpv_event(MpvEvent("property", "pause", True))

    states = conn.connection.states()
    assert len(states) == 1
    assert states[0]["playstate"] == {"position": 100.2, "paused": True, "doSeek": False}
    assert states[0]["ignoringOnTheFly"] == {"client": 1}
    assert "latencyCalculation" not in states[0]["ping"]


def test_local_seek_is_pushed_with_do_seek(conn, stub):
    stub.set("time-pos", 300.0)

    conn._on_mpv_event(MpvEvent("event", "playback-restart", {"event": "playback-restart"}))

    states = conn.connection.states()
    assert len(states) == 1
    assert states[0]["playstate"] == {"position": 300.0, "paused": False, "doSeek": True}
    assert states[0]["ignoringOnTheFly"] == {"client": 1}


def test_remote_pause_is_not_echoed_as_local_intent(conn, stub, mpv_writes):
    out_ps = conn._handle_ping_owned_player(
        {"position": 100.0, "paused": True, "setBy": "other", "doSeek": False}
    )

    assert mpv_writes == [("set_pause", True)]
    assert stub.get("pause") is False  # property-change not delivered yet
    assert out_ps["paused"] is True

    sent_before = len(conn.connection.sent)
    stub.cache["pause"] = True
    conn._on_mpv_event(MpvEvent("property", "pause", True))

    assert len(conn.connection.sent) == sent_before


def test_ping_reply_content(conn, monkeypatch):
    monkeypatch.setattr(syncplay_client.time, "time", lambda: 5000.0)

    conn._handle_ping(
        {
            "playstate": {"position": 100.0, "paused": False, "setBy": "other", "doSeek": False},
            "ping": {"latencyCalculation": 1.0, "serverRtt": 0.1},
            "ignoringOnTheFly": {"server": 3},
        }
    )

    # Captured from the implementation before the push was added.
    assert conn.connection.states() == [
        {
            "playstate": {"position": 100.0, "paused": False, "doSeek": False},
            "ping": {"latencyCalculation": 1.0, "clientLatencyCalculation": 5000.0, "clientRtt": 0.1},
            "ignoringOnTheFly": {"server": 3},
        }
    ]

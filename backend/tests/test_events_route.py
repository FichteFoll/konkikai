"""Integration test of the `/api/events` stream on the real Flask app."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest

from konkikai import config, logutil
from konkikai.anilist import overrides as anilist_overrides
from konkikai.anilist import sessions as anilist_sessions
from konkikai.anilist import sync as anilist_sync
from konkikai.anilist import user_lists as anilist_user_lists
from konkikai.media import parse
from konkikai.media.sftp import downloads as sftp_downloads
from konkikai.mpv import client as mpv_client
from konkikai.mpv import ipc as mpv_ipc
from konkikai.mpv.client import MpvEvent
from konkikai.web import events, server
from konkikai.web.dual_server import ENV_KEY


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
    assert received["topics"]["topics"] == expected_topics
    assert received["status"] == {"result": "Playing"}
    assert ("room" in received) == ("room" in expected_topics)
    assert hub._subscriptions == []


def test_a_new_stream_over_the_limit_ends_the_oldest_of_its_address(hub, monkeypatch):
    monkeypatch.setattr(events, "MAX_STREAMS_PER_REMOTE", 1)
    client = server.app.test_client()
    # Proxy headers must not dodge the limit.
    first = client.get(
        "/api/events",
        buffered=False,
        headers={"X-Real-IP": "10.0.0.7"},
        environ_base={"REMOTE_ADDR": "10.0.0.2"},
    )
    try:
        _read_stream(first, {"topics"})
        [oldest] = hub._subscriptions
        second = client.get("/api/events", buffered=False, environ_base={"REMOTE_ADDR": "10.0.0.2"})
        try:
            _read_stream(second, {"topics"})
            assert oldest.closed
            assert [s.remote for s in hub._subscriptions] == ["10.0.0.2"]
        finally:
            second.close()
    finally:
        first.close()


def test_shutdown_ends_the_stream_with_a_shutdown_event_and_waits_for_it(hub):
    client = server.app.test_client()
    response = client.get("/api/events", buffered=False)
    stopped = threading.Thread(target=hub.shutdown, kwargs={"timeout": 3.0})
    try:
        _read_stream(response, {"topics"})
        stopped.start()
        text = "".join(c.decode() if isinstance(c, bytes) else c for c in response.response)
    finally:
        response.close()
    stopped.join(timeout=3.0)

    assert not stopped.is_alive()
    assert text.endswith("event: shutdown\ndata: {}\n\n")
    assert hub._subscriptions == []


class _RecordingSessions:
    def __init__(self) -> None:
        self.touches = 0

    def touch(self, **session_args) -> None:
        self.touches += 1


def test_event_stream_touches_its_session_without_keepalives(hub, monkeypatch):
    sessions = _RecordingSessions()
    monkeypatch.setattr(logutil, "sessions", sessions)
    monkeypatch.setattr(events, "KEEPALIVE_S", 30.0)
    client = server.app.test_client()
    response = client.get("/api/events", buffered=False)
    try:
        text = ""
        chunks = iter(response.response)
        while "event: status\n" not in text:
            chunk = next(chunks)
            text += chunk.decode() if isinstance(chunk, bytes) else chunk
    finally:
        response.close()

    # One touch by the request hook, then one per delivered event.
    assert sessions.touches >= 3


class _RegisteringHub:
    def __init__(self) -> None:
        self.producers: dict[str, Callable[[], Any]] = {}
        self.options: dict[str, dict] = {}
        self.notified: list[str] = []

    def register(self, topic: str, producer: Callable[[], Any], **options) -> None:
        self.producers[topic] = producer
        self.options[topic] = options

    def notify(self, *topics: str) -> None:
        self.notified.extend(topics)


def test_syncplay_topics_match_their_routes(monkeypatch):
    import konkikai as app_module
    from konkikai.syncplay.client import SyncplayConnection

    registering = _RegisteringHub()
    monkeypatch.setattr(events, "get_hub", lambda: registering)
    monkeypatch.setattr(mpv_client, "get_mpv_client", _FakeMpvClient)
    sp = SyncplayConnection("127.0.0.1:1", "room", "me")
    sp._process_message({"Set": {"playlistChange": {"files": ["a.mkv", "b.mkv"]}}})
    for i in range(100):
        sp._log_line(f"line {i}")
    monkeypatch.setattr(app_module, "syncplay_connection", sp)

    server._register_event_topics()

    assert list(registering.producers) == [
        "playlist",
        "anilist",
        "room",
        "log",
        "sync",
        "downloads",
        "notifications",
        "status",
        "tracks",
        "chapters",
        "parsing",
        "subplaylists",
    ]
    assert registering.options["room"] == {}
    assert registering.options["log"] == {}
    assert registering.options["sync"] == {}
    assert registering.options["anilist"] == {}
    assert registering.options["downloads"] == {}
    assert registering.options["notifications"] == {}
    assert registering.options["parsing"] == {}
    assert registering.producers["parsing"]() == {"rev": parse.revision()}
    assert registering.producers["anilist"]() == {
        "rev": anilist_sessions.revision(),
        "watchEnabled": anilist_sync.watch_enabled(),
        "listRev": anilist_user_lists.revision(),
        "mappingRev": anilist_overrides.revision(),
    }
    client = server.app.test_client()
    playlist = client.get("/api/syncplay_playlist").get_json()
    current = client.get("/api/syncplay_current").get_json()
    room = client.get("/api/room").get_json()
    assert registering.producers["playlist"]() == {**playlist, **current}
    assert registering.producers["playlist"]()["playlist"] == ["a.mkv", "b.mkv"]
    assert set(registering.producers["playlist"]()["displays"]) == {"a.mkv", "b.mkv"}
    assert registering.producers["room"]() == room
    assert "log" not in room
    before = registering.producers["log"]()
    assert before == {"seq": sp.log_seq}
    sp._log_line("one more")
    assert registering.producers["log"]() == {"seq": sp.log_seq}
    assert sp.log_seq > before["seq"]
    assert "log" in registering.notified
    log = client.get("/api/room/log?limit=80").get_json()
    assert log == {"ok": True, "log": sp.get_log(80)}
    assert len(log["log"]) == 80
    assert log["log"][-1].endswith("one more")
    assert (
        registering.producers["sync"]() == client.get("/api/room/sync").get_json() == {"ok": False}
    )
    assert registering.producers["downloads"]() == client.get("/api/ftp/downloads").get_json()
    assert registering.producers["subplaylists"]() == client.get("/api/subplaylists").get_json()


def test_the_room_log_route_defaults_to_100_lines(monkeypatch):
    import konkikai as app_module
    from konkikai.syncplay.client import SyncplayConnection

    sp = SyncplayConnection("127.0.0.1:1", "room", "me")
    for i in range(120):
        sp._log_line(f"line {i}")
    monkeypatch.setattr(app_module, "syncplay_connection", sp)
    client = server.app.test_client()

    for query in ("", "?limit=", "?limit=x"):
        assert client.get(f"/api/room/log{query}").get_json()["log"] == sp.get_log(100)


def test_without_a_connection_the_room_log_is_empty(monkeypatch):
    import konkikai as app_module

    registering = _RegisteringHub()
    monkeypatch.setattr(events, "get_hub", lambda: registering)
    monkeypatch.setattr(mpv_client, "get_mpv_client", _FakeMpvClient)
    monkeypatch.setattr(app_module, "syncplay_connection", None)
    server._register_event_topics()

    response = server.app.test_client().get("/api/room/log")

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "log": []}
    assert registering.producers["log"]() == {"seq": 0}
    assert "log" not in registering.producers["room"]()


def test_a_replaced_connection_does_not_repeat_a_log_counter():
    from konkikai.syncplay.client import SyncplayConnection

    old = SyncplayConnection("127.0.0.1:1", "room", "me")
    assert old.log_seq == 0
    old._log_line("x")
    new = SyncplayConnection("127.0.0.1:1", "room", "me")
    new._log_line("x")

    assert new.log_seq > old.log_seq


def test_setting_the_room_before_syncplay_is_initialized_notifies(monkeypatch):
    import konkikai as app_module
    from konkikai.syncplay.client import SyncplayConnection

    config.write_server("127.0.0.1", 1)
    registering = _RegisteringHub()
    monkeypatch.setattr(events, "get_hub", lambda: registering)
    monkeypatch.setattr(app_module, "syncplay_connection", None)
    sp = SyncplayConnection("127.0.0.1:1", "", "me")
    monkeypatch.setattr(app_module, "init_syncplay", lambda: sp)

    response = server.app.test_client().post(
        "/api/syncplay_room", json={"room": "anime"}, environ_base={ENV_KEY: "local"}
    )

    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["room"] == "anime"
    assert payload["connected"] is True
    assert payload["server"] == "127.0.0.1:1"
    assert sp.room == "anime"
    assert {"playlist", "room"} <= set(registering.notified)


class _FakeMpvClient:
    def __init__(self) -> None:
        self.callbacks: list[Callable[[MpvEvent], None]] = []

    def subscribe(self, callback: Callable[[MpvEvent], None]) -> None:
        self.callbacks.append(callback)


def _patch_mpv_available(monkeypatch) -> None:
    playback = {
        "available": True,
        "paused": True,
        "position": 12.5,
        "duration": 60.0,
        "media_title": "ep01.mkv",
        "volume": 80.0,
    }
    tracks = {
        "available": True,
        "audio": [{"id": 1, "lang": "jpn"}],
        "sub": [],
        "video": [{"id": 1, "lang": None}],
        "aid": 1,
        "sid": None,
        "vid": 1,
        "editions": [{"id": 0, "title": "18 - 640x360 (360p)"}],
        "edition": 0,
    }
    chapters = {
        "available": True,
        "path": "/m/ep01.mkv",
        "chapters": [{"title": "OP", "time": 0.0}],
        "chapter": 0,
        "count": 1,
    }
    monkeypatch.setattr(mpv_ipc, "get_playback_state", lambda: dict(playback))
    monkeypatch.setattr(mpv_ipc, "list_tracks", lambda fresh=False: dict(tracks))
    monkeypatch.setattr(mpv_ipc, "list_chapters", lambda fresh=False: dict(chapters))


def _patch_mpv_unavailable(monkeypatch) -> None:
    def no_socket(fresh: bool = False):
        raise FileNotFoundError("no mpv IPC socket")

    monkeypatch.setattr(mpv_ipc, "get_playback_state", lambda: {"available": False})
    monkeypatch.setattr(mpv_ipc, "list_tracks", no_socket)
    monkeypatch.setattr(mpv_ipc, "list_chapters", no_socket)


def _patch_mpv_failing(monkeypatch) -> None:
    def mpv_error(fresh: bool = False):
        raise RuntimeError("property unavailable")

    # A non-numeric duration makes the status snapshot raise TypeError.
    monkeypatch.setattr(mpv_ipc, "get_playback_state", lambda: {"available": True, "duration": []})
    monkeypatch.setattr(mpv_ipc, "list_tracks", mpv_error)
    monkeypatch.setattr(mpv_ipc, "list_chapters", mpv_error)


@pytest.mark.parametrize("state", ["available", "unavailable", "failing"])
def test_mpv_topics_match_their_routes(monkeypatch, state):
    registering = _RegisteringHub()
    monkeypatch.setattr(events, "get_hub", lambda: registering)
    fake_client = _FakeMpvClient()
    monkeypatch.setattr(mpv_client, "get_mpv_client", lambda: fake_client)
    available = state == "available"
    {
        "available": _patch_mpv_available,
        "unavailable": _patch_mpv_unavailable,
        "failing": _patch_mpv_failing,
    }[state](monkeypatch)

    played: list[object] = []
    monkeypatch.setattr(sftp_downloads, "on_mpv_path", played.append, raising=False)

    server._register_event_topics()

    assert list(registering.producers) == [
        "playlist",
        "anilist",
        "room",
        "log",
        "sync",
        "downloads",
        "notifications",
        "status",
        "tracks",
        "chapters",
        "parsing",
        "subplaylists",
    ]
    assert registering.options["status"] == {"dedupe": False}
    client = server.app.test_client()
    status = client.get("/api/status")
    if available:
        assert registering.producers["status"]() == status.get_json()
    else:
        assert status.status_code == 200
        assert registering.producers["status"]() == status.get_json() == {"available": False}
    assert registering.producers["tracks"]() == client.get("/api/mpv/tracks").get_json()
    assert registering.producers["chapters"]() == client.get("/api/mpv/chapters").get_json()

    [callback] = fake_client.callbacks
    callback(MpvEvent("property", "pause", True))
    assert registering.notified == ["status"]
    assert played == []
    callback(MpvEvent("property", "path", "/x.mkv"))
    assert played == ["/x.mkv"]

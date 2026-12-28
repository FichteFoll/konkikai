"""Immediate State pushes on local mpv changes and ping replies of SyncplayConnection."""

from __future__ import annotations

import itertools
import re
import socket
import threading
import time
from collections.abc import Callable
from typing import Any, ClassVar

import pytest

from konkikai import config
from konkikai.media import warmup as media_warmup
from konkikai.mpv import client as mpv_client
from konkikai.mpv import ipc as mpv_ipc
from konkikai.mpv.client import MpvEvent
from konkikai.syncplay import client as syncplay_client
from konkikai.syncplay.client import SyncplayConnection
from konkikai.syncplay.own_writes import OwnWrites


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

    def wait_until(self, predicate, timeout: float) -> bool:
        return predicate()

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
def mpv_writes(monkeypatch, stub) -> list[tuple[str, Any, dict[str, Any]]]:
    """Record setter calls with their keyword arguments.

    They update only what ``get_fresh`` sees, emitting no events.
    """
    calls: list[tuple[str, Any, dict[str, Any]]] = []

    def record(name: str, prop: str):
        def setter(value, **kwargs):
            calls.append((name, value, kwargs))
            stub.fresh[prop] = value
            return {"ok": True}

        return setter

    monkeypatch.setattr(mpv_ipc, "set_pause", record("set_pause", "pause"))
    monkeypatch.setattr(mpv_ipc, "seek_absolute", record("seek_absolute", "time-pos"))
    monkeypatch.setattr(mpv_ipc, "set_rate", record("set_rate", "speed"))
    return calls


@pytest.fixture
def osd(monkeypatch) -> list[str]:
    texts: list[str] = []
    monkeypatch.setattr(mpv_ipc, "show_text", lambda text, duration_ms=3000: texts.append(text))
    return texts


@pytest.fixture
def conn(monkeypatch, stub, mpv_writes, osd) -> SyncplayConnection:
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


def test_client_joins_under_the_configured_name():
    assert SyncplayConnection("127.0.0.1:1", "room", "me").name == "me"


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


def test_local_seek_shows_where_it_came_from_in_log_and_osd(conn, stub, osd):
    stub.set("time-pos", 3725.0)

    conn._on_mpv_event(MpvEvent("event", "playback-restart", {"event": "playback-restart"}))

    # The pre-seek head is extrapolated with the wall clock, so the distance may be off by 0.1s.
    assert len(osd) == 1
    assert re.fullmatch(r"me seeked from 01:40 to 1:02:05 \(\+362\d\.\ds\)", osd[0])
    assert conn._log_lines[-1].split("] ", 1)[1] == osd[0]


def test_queued_mpv_events_are_pushed_once_the_lock_is_free(conn, stub):
    conn.running = True
    worker = threading.Thread(target=conn._mpv_event_loop, daemon=True)
    worker.start()
    stub.set("pause", True)

    with conn._mpv_state_lock:
        conn._mpv_events.put(MpvEvent("property", "pause", True))
        time.sleep(0.05)
        assert conn.connection.states() == []

    deadline = time.monotonic() + 2.0
    while not conn.connection.states() and time.monotonic() < deadline:
        time.sleep(0.01)
    conn.running = False
    conn._mpv_events.put(None)
    worker.join(2.0)

    assert [s["playstate"]["paused"] for s in conn.connection.states()] == [True]


def test_remote_pause_is_not_echoed_as_local_intent(conn, stub, mpv_writes):
    out_ps = conn._handle_ping_owned_player(
        {"position": 100.0, "paused": True, "setBy": "other", "doSeek": False}
    )

    assert mpv_writes == [("set_pause", True, {"timeout": 0.4})]
    assert stub.get("pause") is False  # property-change not delivered yet
    assert out_ps["paused"] is True

    sent_before = len(conn.connection.sent)
    stub.cache["pause"] = True
    conn._on_mpv_event(MpvEvent("property", "pause", True))

    assert len(conn.connection.sent) == sent_before


def test_remote_pause_unpause_and_seek_show_the_user_in_log_and_osd(conn, stub, osd):
    conn._handle_ping_owned_player(
        {"position": 100.0, "paused": True, "setBy": "bob", "doSeek": False}
    )
    stub.cache["pause"] = True
    conn._handle_ping_owned_player(
        {"position": 100.0, "paused": False, "setBy": "bob", "doSeek": False}
    )
    stub.cache["pause"] = False
    conn._handle_ping_owned_player(
        {"position": 3725.0, "paused": False, "setBy": "amy", "doSeek": True}
    )

    assert osd[:2] == ["bob paused at 01:40", "bob unpaused"]
    # The room head is extrapolated with the wall clock, so the distance may be off by 0.1s.
    assert re.fullmatch(r"amy jumped from 01:40 to 1:02:05 \(\+362\d\.\ds\)", osd[2])
    assert [line.split("] ", 1)[1] for line in conn._log_lines[-3:]] == osd


def test_last_pause_names_the_local_user_until_the_unpause(conn, stub):
    assert conn.get_last_pause() is None

    stub.set("pause", True)
    conn._on_mpv_event(MpvEvent("property", "pause", True))
    assert conn.get_last_pause()["by"] == "me"

    stub.set("pause", False)
    conn._on_mpv_event(MpvEvent("property", "pause", False))
    assert conn.get_last_pause() is None


def test_last_pause_names_the_remote_user_until_the_unpause(conn, stub):
    conn._handle_ping_owned_player(
        {"position": 100.0, "paused": True, "setBy": "bob", "doSeek": False}
    )
    last = conn.get_last_pause()
    assert (last["by"], last["position"]) == ("bob", 100.0)
    assert abs(last["at"] - time.time()) < 5

    stub.cache["pause"] = True
    conn._handle_ping_owned_player(
        {"position": 100.0, "paused": False, "setBy": "bob", "doSeek": False}
    )
    assert conn.get_last_pause() is None


def test_own_state_echo_shows_nothing_on_the_osd(conn, osd):
    conn._handle_ping_owned_player(
        {"position": 100.0, "paused": True, "setBy": "me", "doSeek": True}
    )

    assert osd == []


OWN_ROOM_STATE = {"position": 100.0, "paused": False, "setBy": "me", "doSeek": False}
PLAYBACK_RESTART = MpvEvent("event", "playback-restart", {"event": "playback-restart"})


def _logged(conn) -> list[str]:
    return [line.split("] ", 1)[1] for line in conn.get_log()]


def test_a_local_pause_noticed_by_a_ping_first_is_logged_once(conn, stub, osd):
    stub.set("pause", True)
    conn._handle_ping_owned_player(OWN_ROOM_STATE)
    conn._on_mpv_event(MpvEvent("property", "pause", True))

    assert _logged(conn) == ["me paused at 01:40"]
    assert conn.get_last_pause()["by"] == "me"

    stub.set("pause", False)
    conn._handle_ping_owned_player(OWN_ROOM_STATE | {"paused": True})
    conn._on_mpv_event(MpvEvent("property", "pause", False))

    assert _logged(conn) == ["me paused at 01:40", "me unpaused"]
    assert conn.get_last_pause() is None
    assert osd == []


def test_a_local_seek_noticed_by_a_ping_first_is_logged_once(conn, stub, osd):
    stub.set("time-pos", 3725.0)
    conn._handle_ping_owned_player(OWN_ROOM_STATE)
    conn._on_mpv_event(PLAYBACK_RESTART)

    # The pre-seek head is extrapolated with the wall clock, so the distance may be off by 0.1s.
    assert len(osd) == 1
    assert re.fullmatch(r"me seeked from 01:40 to 1:02:05 \(\+362\d\.\ds\)", osd[0])
    assert _logged(conn) == osd


def test_a_local_pause_is_logged_before_the_peer_change_of_the_same_ping(conn, stub):
    stub.set("pause", True)
    conn._iotf_forced = True

    conn._handle_ping_owned_player(OWN_ROOM_STATE | {"setBy": "bob"})

    assert _logged(conn) == ["me paused at 01:40", "bob unpaused"]
    assert conn.get_last_pause() is None


def test_a_ping_that_cannot_read_the_position_reports_no_seek(conn, monkeypatch):
    """A slow mpv must not send the room to 0:00."""
    monkeypatch.setattr(conn, "_sample_mpv", SyncplayConnection._sample_mpv)
    monkeypatch.setattr(
        mpv_ipc,
        "get_playback_state",
        lambda **kwargs: {"available": True, "paused": False, "position": None, "path": "/a.mkv"},
    )
    conn._ps_initialized = True
    conn._ps_pos = 100.0

    reply = conn._handle_ping_owned_player(OWN_ROOM_STATE)

    assert reply["position"] == pytest.approx(100.0, abs=0.5)
    assert reply["doSeek"] is False
    assert _logged(conn) == []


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
            "ping": {
                "latencyCalculation": 1.0,
                "clientLatencyCalculation": 5000.0,
                "clientRtt": 0.1,
            },
            "ignoringOnTheFly": {"server": 3},
        }
    ]


def test_ping_records_the_sync_status(conn, monkeypatch):
    conn._handle_ping(
        {
            "playstate": {"position": 100.0, "paused": True, "setBy": "other", "doSeek": False},
            "ping": {"latencyCalculation": 1.0, "serverRtt": 0.1},
        }
    )
    sent_at = conn._sync_status["mono"]
    monkeypatch.setattr(syncplay_client.time, "monotonic", lambda: sent_at + 2.5)

    assert conn.get_sync_status() == {
        "room_position": 100.0,
        "room_paused": True,
        "set_by": "other",
        "position": 100.0,
        "paused": True,
        "rtt": 0.1,
        "age_s": 2.5,
    }


class InlineThread:
    """Replaces ``threading.Thread``: runs the target synchronously on ``start()``."""

    def __init__(self, target=None, name=None, args=(), kwargs=None, daemon=None) -> None:
        self._target = target
        self._args = args
        self._kwargs = kwargs or {}
        self.name = name
        self.daemon = daemon

    def start(self) -> None:
        self._target(*self._args, **self._kwargs)


@pytest.fixture
def inline_threads(monkeypatch) -> None:
    monkeypatch.setattr(syncplay_client.threading, "Thread", InlineThread)


def test_eof_advances_once_per_eof_and_after_alignment(conn, stub, monkeypatch, inline_threads):
    advances: list[int] = []
    monkeypatch.setattr(conn, "_advance_after_eof", lambda: advances.append(1))

    def eof(value: bool) -> None:
        stub.set("eof-reached", value)
        conn._on_mpv_event(MpvEvent("property", "eof-reached", value))

    eof(True)
    assert len(advances) == 1
    eof(True)
    assert len(advances) == 1
    eof(False)
    eof(True)
    assert len(advances) == 2

    conn._mpv_aligned = False
    eof(False)
    eof(True)
    assert len(advances) == 2

    conn._mpv_aligned = True
    conn._handle_ping_owned_player({"position": 100.0, "paused": False, "doSeek": False})
    assert len(advances) == 3


class RecordingTimer:
    def __init__(self, interval: float, function) -> None:
        self.interval = interval
        self.function = function
        self.daemon = False
        self.started = False
        self.cancelled = False

    def start(self) -> None:
        self.started = True

    def cancel(self) -> None:
        self.cancelled = True


def test_warmup_fires_near_end_or_arms_timer(conn, stub, monkeypatch, inline_threads):
    prepared: list[dict[str, Any]] = []
    monkeypatch.setattr(media_warmup, "maybe_prepare_next", lambda **kw: prepared.append(kw))
    timers: list[RecordingTimer] = []
    monkeypatch.setattr(
        syncplay_client.threading,
        "Timer",
        lambda interval, function: timers.append(RecordingTimer(interval, function)) or timers[-1],
    )
    conn.playlist = ["a.mkv", "b.mkv"]
    conn.playlist_index = 0
    stub.set("duration", 1000.0)
    stub.set("time-pos", 990.0)

    conn._on_mpv_event(MpvEvent("property", "pause", False))
    conn._on_mpv_event(MpvEvent("event", "playback-restart", None))

    assert prepared == []
    assert [t.cancelled for t in timers] == [True, False]
    assert timers[1].interval == syncplay_client.SyncplayConnection._WARMUP_REARM_MIN_S
    timers[1].function()
    assert prepared == [
        {
            "playlist": ["a.mkv", "b.mkv"],
            "index": 0,
            "position": 990.0,
            "duration": 1000.0,
            "paused": False,
        }
    ]

    stub.set("time-pos", 900.0)
    conn._on_mpv_event(MpvEvent("property", "pause", False))

    assert len(prepared) == 1
    assert len(timers) == 3
    assert timers[2].started
    assert timers[2].daemon
    assert timers[2].interval == pytest.approx(1000 - 900 - media_warmup.PREPARE_NEXT_S)

    stub.set("time-pos", 976.0)
    timers[2].function()
    assert prepared[-1]["position"] == 976.0

    conn._on_mpv_event(MpvEvent("disconnected", None))
    assert timers[2].cancelled


def test_warmup_timer_rearms_when_media_clock_lags(conn, stub, monkeypatch, inline_threads):
    prepared: list[dict[str, Any]] = []
    monkeypatch.setattr(media_warmup, "maybe_prepare_next", lambda **kw: prepared.append(kw))
    timers: list[RecordingTimer] = []
    monkeypatch.setattr(
        syncplay_client.threading,
        "Timer",
        lambda interval, function: timers.append(RecordingTimer(interval, function)) or timers[-1],
    )
    conn.playlist = ["a.mkv", "b.mkv"]
    conn.playlist_index = 0
    stub.set("duration", 1000.0)
    stub.set("time-pos", 900.0)
    conn._on_mpv_event(MpvEvent("property", "pause", False))
    assert len(timers) == 1

    # A cache stall: wall-clock time elapsed, but playback only advanced to 950.
    stub.set("time-pos", 950.0)
    timers[0].function()

    assert prepared == []
    assert len(timers) == 2
    assert timers[1].started
    assert timers[1].interval == pytest.approx(1000 - 950 - media_warmup.PREPARE_NEXT_S)

    # Just outside the window: the re-arm still uses a positive floor delay.
    stub.set("time-pos", 1000 - media_warmup.PREPARE_NEXT_S - 0.01)
    timers[1].function()
    assert prepared == []
    assert timers[2].interval == pytest.approx(0.5)

    # Paused when the timer fires: nothing prepared, nothing re-armed.
    stub.set("pause", True)
    stub.set("time-pos", 950.0)
    timers[2].function()
    assert prepared == []
    assert len(timers) == 3

    # A timer cancelled by stop() does not re-arm when its callback still runs.
    stub.set("pause", False)
    conn._on_mpv_event(MpvEvent("property", "pause", False))
    assert len(timers) == 4
    conn.stop()
    timers[3].function()
    assert timers[3].cancelled
    assert len(timers) == 4
    assert prepared == []


def test_file_meta_waits_for_the_loaded_path(conn, stub):
    stub.set("path", "/a.mkv")
    stub.set("duration", 1400.0)

    conn._try_mpv_file_meta(expected_path="/b.mkv")
    assert conn._ps_duration is None

    stub.set("path", "/b.mkv")
    conn._try_mpv_file_meta(expected_path="/b.mkv")
    assert conn._ps_duration == 1400.0


def test_owned_mpv_keeps_its_file_meta_against_peers(conn, stub):
    conn.current_item = "Show - 01.mkv"
    stub.set("duration", 1420.0)
    stub.set("file-size", 1000)
    conn._try_mpv_file_meta()

    conn._process_message(
        {
            "Set": {
                "user": {
                    "bob": {
                        "room": {"name": "room"},
                        "file": {"name": "Show - 01.mkv", "duration": 1500.0, "size": 2000},
                    }
                }
            }
        }
    )
    assert (conn._ps_duration, conn._ps_size) == (1420.0, 1000)


def _peer_file(name: str, duration: float, size: int) -> dict:
    return {"room": {"name": "room"}, "file": {"name": name, "duration": duration, "size": size}}


def test_peer_file_names_are_never_adopted(conn, stub, monkeypatch):
    monkeypatch.setattr(conn, "_resolve_media_path", lambda item: "/media/" + item)
    conn.current_item = "Show - 01.mkv"
    conn.playlist_index = 0
    stub.set("path", "/media/Show - 01.mkv")
    stub.set("duration", 1420.0)
    stub.set("file-size", 1000)

    conn._process_message(
        {"Set": {"user": {"bob": _peer_file("http://u:p@host/x/Show - 01.mkv", 1420.0, 1000)}}}
    )
    assert conn._syncplay_filename("Show - 01.mkv") == "Show - 01.mkv"
    conn._advertise_file_and_ready("Show - 01.mkv", force=True)
    assert _advertised_names(conn)[-1] == "Show - 01.mkv"

    url = "http://host/y/Show - 02.mkv"
    conn._clear_local_file_meta()
    stub.set("path", url)
    conn._advertise_file_and_ready(url, force=True)
    assert _advertised_names(conn)[-1] == url


def _advertised_names(conn) -> list[str]:
    return [m["Set"]["file"]["name"] for m in conn.connection.sent if "file" in m.get("Set", {})]


def _advertised_ready(conn) -> list[bool]:
    return [
        m["Set"]["ready"]["isReady"] for m in conn.connection.sent if "ready" in m.get("Set", {})
    ]


def test_owned_client_is_ready_from_the_first_play_and_stays_ready_on_pause(conn, stub):
    conn._allow_autoplay_ready = False
    conn._ready_sent_once = False
    conn._ready_advertised = False

    conn._advertise_ready(True)
    assert _advertised_ready(conn) == [False]

    conn._handle_ping_owned_player({"position": 100.0, "paused": False, "doSeek": False})
    assert _advertised_ready(conn) == [False, True]

    stub.set("pause", True)
    conn._handle_ping_owned_player({"position": 100.0, "paused": True, "doSeek": False})
    assert _advertised_ready(conn) == [False, True]


def test_set_user_and_ready_update_only_our_room(conn):
    conn.room_users = {"me": {}, "bob": {"isReady": False}}
    conn._process_message(
        {"Set": {"ready": {"username": "bob", "isReady": True, "manuallyInitiated": True}}}
    )
    conn._process_message(
        {
            "Set": {
                "user": {
                    "eve": {"room": {"name": "other"}, "event": {"joined": True}},
                    "amy": {"room": {"name": "room"}, "event": {"joined": True}},
                }
            }
        }
    )
    assert {u["name"]: u["ready"] for u in conn.get_room_users()} == {
        "me": None,
        "bob": True,
        "amy": None,
    }

    conn._process_message(
        {"Set": {"user": {"bob": {"room": {"name": "room"}, "event": {"left": True}}}}}
    )
    assert [u["name"] for u in conn.get_room_users()] == ["me", "amy"]


def test_hello_keeps_the_whole_motd_until_teardown(conn, monkeypatch):
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    motd = "NOTICE: This server uses persistent rooms, " + "x" * 200

    conn._process_message(
        {"Hello": {"username": "me", "room": {"name": "room"}, "motd": f"{motd}\n"}}
    )

    assert conn.motd == motd
    conn._teardown_connection()
    assert conn.motd is None


def test_hello_features_are_kept_until_teardown(conn, monkeypatch):
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)

    conn._process_message(
        {
            "Hello": {
                "username": "me",
                "room": {"name": "room"},
                "features": {"persistentRooms": True, "maxRoomNameLength": 35},
            }
        }
    )

    assert conn.server_feature("persistentRooms") is True
    assert conn.server_feature("maxRoomNameLength") == 35
    assert conn.server_feature("isolateRooms", False) is False

    conn._process_message({"Set": {"features": {"persistentRooms": False}}})

    assert conn.server_feature("persistentRooms") is False
    assert conn.server_feature("maxRoomNameLength") == 35
    conn._teardown_connection()
    assert conn.server_features == {}


@pytest.fixture
def rejection_calls(conn, monkeypatch):
    from konkikai.web import notifications

    published: list[tuple] = []
    loads: list[bool] = []
    monkeypatch.setattr(
        notifications, "publish", lambda kind, payload, **kw: published.append((kind, payload))
    )
    monkeypatch.setattr(conn, "_request_mpv_load", lambda *a, **kw: loads.append(True))
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    conn._room_playlist = ["a.mkv", "c.mkv"]
    conn.playlist = ["a.mkv", "b.mkv"]
    conn.current_item = "a.mkv"
    conn.playlist_index = 0
    conn._room_selection = "a.mkv"
    return published, loads


def _rejection(user: str) -> dict:
    # The duplicate makes normalization change the list, which would be re-published.
    return {
        "Set": {
            "playlistChange": {"user": user, "files": ["a.mkv", "a.mkv"]},
            "playlistIndex": {"user": user, "index": 0},
        }
    }


def test_rejected_playlist_change_is_logged_and_notified(conn, rejection_calls):
    published, loads = rejection_calls
    message = syncplay_client.PLAYLIST_REJECTED_MESSAGE

    conn._process_message(_rejection("room"))

    assert conn.playlist == ["a.mkv"]
    assert sum(line.endswith(message) for line in conn.get_log()) == 1
    assert not any("removed" in line for line in conn.get_log())
    assert published == [("playlist_rejected", {"room": "room", "message": message})]
    assert not any("playlistChange" in sent.get("Set", {}) for sent in conn.connection.sent)
    assert loads == []


def test_rejection_names_the_room_as_the_server_truncated_it(conn, rejection_calls):
    published, _ = rejection_calls
    conn.room = "r" * 40

    conn._process_message(_rejection("r" * 35))

    assert [kind for kind, _ in published] == ["playlist_rejected"]


@pytest.mark.parametrize("user", ["bob", None])
def test_playlist_change_of_a_member_is_no_rejection(conn, rejection_calls, user):
    published, _ = rejection_calls
    message = {"Set": {"playlistChange": {"files": ["a.mkv"]}}}
    if user:
        message["Set"]["playlistChange"]["user"] = user

    conn._process_message(message)

    assert published == []
    assert not any(syncplay_client.PLAYLIST_REJECTED_MESSAGE in line for line in conn.get_log())


def test_joins_and_leaves_of_our_room_show_on_the_osd(conn, osd):
    conn.room_users = {"me": {}, "bob": {}, "cat": {}}
    conn._process_message(
        {
            "Set": {
                "user": {
                    "eve": {"room": {"name": "other"}, "event": {"joined": True}},
                    "amy": {"room": {"name": "room"}, "event": {"joined": True}},
                    "dan": {"room": {"name": "room"}, "file": {"name": "a.mkv"}},
                }
            }
        }
    )
    conn._process_message(
        {"Set": {"user": {"bob": {"room": {"name": "room"}, "event": {"left": True}}}}}
    )
    conn._process_message({"Set": {"user": {"cat": {"room": {"name": "other"}}}}})

    assert osd == ["amy joined the room", "bob left the room", "cat left the room"]


def test_room_users_compare_files_with_the_playlist_and_own_size(conn):
    conn.current_item = "https://host/media/Show%20-%2001.mkv"
    conn.room_users = {
        "me": {"file": {"name": "Show - 01.mkv", "size": 1000, "duration": 1420}},
        "bob": {"file": {"name": "show_01.mkv", "size": 999, "duration": 1500.4}},
        "amy": {"file": {"name": "/media/Show - 01.mkv", "size": 1000, "duration": 1421.2}},
        "eve": {"file": {"name": "Show - 02.mkv", "size": 999}},
        "zed": {},
    }
    users = {u["name"]: u for u in conn.get_room_users()}
    assert {
        n: (u["file"], u["file_size"], u["file_matches"], u["size_matches"])
        for n, u in users.items()
    } == {
        "me": ("Show - 01.mkv", 1000, True, None),
        "bob": ("show_01.mkv", 999, True, False),
        "amy": ("Show - 01.mkv", 1000, True, True),
        "eve": ("Show - 02.mkv", 999, False, None),
        "zed": (None, None, None, None),
    }
    assert {n: (u["file_duration"], u["duration_matches"]) for n, u in users.items()} == {
        "me": (1420.0, None),
        "bob": (1500.4, False),
        "amy": (1421.2, True),
        "eve": (None, None),
        "zed": (None, None),
    }

    conn.current_item = None
    assert {u["file_matches"] for u in conn.get_room_users()} == {None}


def test_room_users_without_our_own_entry_have_no_duration_match(conn):
    conn.room_users = {"bob": {"file": {"name": "Show - 01.mkv", "size": 999, "duration": 1500.4}}}
    [bob] = conn.get_room_users()
    assert (bob["file_duration"], bob["duration_matches"]) == (1500.4, None)


def test_inbound_playlist_with_a_stale_closing_marker_is_fixed_and_republished(conn):
    start, stale = f"{'-' * 25}[new name]{'-' * 25}", f"{'-' * 25}[/old name]{'-' * 25}"
    fixed = f"{'-' * 25}[/new name]{'-' * 25}"

    conn._process_message(
        {"Set": {"playlistChange": {"user": "bob", "files": [start, "a.mkv", stale]}}}
    )

    assert conn.get_playlist() == [start, "a.mkv", fixed]
    assert {"Set": {"playlistChange": {"files": [start, "a.mkv", fixed]}}} in conn.connection.sent


def test_playlist_updates_log_what_changed(conn, monkeypatch):
    monkeypatch.setattr(syncplay_client.threading, "Thread", IdleThread)
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)

    def change(files: list[str]) -> list[str]:
        before = len(conn.get_log())
        conn._process_message({"Set": {"playlistChange": {"user": "bob", "files": files}}})
        return [line.split("] ", 1)[1] for line in conn.get_log()[before:]]

    assert change(["a.mkv", "b.mkv", "c.mkv"]) == ["playlist loaded (3 items)"]
    assert change(["a.mkv", "b.mkv", "c.mkv", "x.mkv"]) == ["bob added 'x.mkv' to the playlist"]
    assert change(["a.mkv", "c.mkv", "x.mkv"]) == ["bob removed 'b.mkv' from the playlist"]
    assert change(["c.mkv", "x.mkv", "a.mkv"]) == ["bob moved 'a.mkv' from position 1 to 3"]
    assert change(["c.mkv", "y.mkv", "z.mkv"]) == [
        "bob removed 2 items from the playlist",
        "bob added 2 items to the playlist",
    ]
    assert change(["z.mkv", "y.mkv", "c.mkv"]) == ["bob moved 2 items in the playlist"]
    assert change(["z.mkv", "y.mkv", "c.mkv"]) == []


def test_moves_after_the_current_item_show_how_soon_it_comes_up(conn, monkeypatch):
    monkeypatch.setattr(syncplay_client.threading, "Thread", IdleThread)
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    monkeypatch.setattr(conn, "_advertise_file_and_ready", lambda *a, **k: None)
    files = [f"{n:02}.mkv" for n in range(1, 21)]
    conn._process_message({"Set": {"playlistChange": {"user": "bob", "files": files}}})
    conn.current_item, conn.playlist_index = "04.mkv", 3

    def move(entry: str, to: int) -> str:
        files.remove(entry)
        files.insert(to - 1, entry)
        before = len(conn.get_log())
        conn._process_message({"Set": {"playlistChange": {"user": "bob", "files": list(files)}}})
        [line] = conn.get_log()[before:]
        return line.split("] ", 1)[1]

    assert move("20.mkv", 5) == "bob moved '20.mkv' from position 20 to 5 (+1)"
    assert move("19.mkv", 13) == "bob moved '19.mkv' from position 20 to 13 (+9)"
    assert move("18.mkv", 15) == "bob moved '18.mkv' from position 20 to 15"
    assert move("10.mkv", 2) == "bob moved '10.mkv' from position 11 to 2"


def test_peer_playlist_edits_show_on_the_osd_as_one_message(conn, osd, monkeypatch):
    monkeypatch.setattr(syncplay_client.threading, "Thread", IdleThread)
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)

    conn._process_message({"Set": {"playlistChange": {"user": "bob", "files": ["a.mkv", "b.mkv"]}}})
    conn._process_message(
        {"Set": {"playlistChange": {"user": "me", "files": ["a.mkv", "b.mkv", "c.mkv"]}}}
    )
    conn._process_message({"Set": {"playlistChange": {"user": "bob", "files": ["b.mkv", "x.mkv"]}}})

    assert osd == ["bob removed 2 items from the playlist\nbob added 'x.mkv' to the playlist"]


def test_selection_is_logged_only_when_the_item_changes(conn, monkeypatch):
    monkeypatch.setattr(syncplay_client.threading, "Thread", IdleThread)
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    monkeypatch.setattr(conn, "_advertise_file_and_ready", lambda *a, **k: None)

    def step(files: list[str] | None, index: int, user: str = "bob") -> list[str]:
        before = len(conn.get_log())
        if files is not None:
            conn._process_message({"Set": {"playlistChange": {"user": "bob", "files": files}}})
        conn._process_message({"Set": {"playlistIndex": {"user": user, "index": index}}})
        return [line.split("] ", 1)[1] for line in conn.get_log()[before:]]

    assert step(["a.mkv", "b.mkv", "c.mkv"], 1) == [
        "playlist loaded (3 items)",
        "playlist → 'b.mkv'",
    ]
    assert step(None, 2) == ["bob changed the playlist selection to 'c.mkv'"]
    assert step(["x.mkv", "a.mkv", "b.mkv", "c.mkv"], 3) == ["bob added 'x.mkv' to the playlist"]
    assert step(["x.mkv", "b.mkv", "c.mkv"], 2) == ["bob removed 'a.mkv' from the playlist"]

    conn.set_playlist_index(1)
    assert step(None, 1, user="me") == ["me changed the playlist selection to 'b.mkv'"]


AKI = "aki (AniList)"
REN = "ren (AniList)"


@pytest.fixture
def room_log(conn, monkeypatch) -> Callable[..., list[str]]:
    """Feed server messages to a connection that joined a room with three items, item 1 selected.

    Returns the log lines they caused, without their time.
    """
    monkeypatch.setattr(syncplay_client.threading, "Thread", IdleThread)
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    monkeypatch.setattr(conn, "_advertise_file_and_ready", lambda *a, **k: None)
    monkeypatch.setattr(conn, "_request_mpv_load", lambda: None)

    def feed(*messages: dict[str, Any]) -> list[str]:
        before = len(conn.get_log())
        for message in messages:
            conn._process_message({"Set": message})
        return [line.split("] ", 1)[1] for line in conn.get_log()[before:]]

    feed(_playlist("bob", "a.mkv", "b.mkv", "c.mkv"), _index("bob", 0))
    return feed


def _playlist(user: str, *files: str) -> dict[str, Any]:
    return {"playlistChange": {"user": user, "files": list(files)}}


def _index(user: str, index: int) -> dict[str, Any]:
    return {"playlistIndex": {"user": user, "index": index}}


def _add(conn, name: str, actor: str | None = None) -> None:
    conn.apply_playlist_ops([{"op": "add", "paths": [name]}], actor=actor)


def test_own_writes_match_an_echo_to_the_oldest_equal_write():
    writes = OwnWrites()
    for value, actor in [(1, AKI), (2, REN), (3, None), (2, AKI)]:
        writes.add(value, actor)

    assert writes.take(9) is None
    assert writes.take(2) == REN
    assert writes.take(1) is None  # dropped as older than the match
    assert writes.take(2) == AKI
    assert writes.take(2) is None

    writes.drop_oldest()  # nothing to drop
    writes.add(1, AKI)
    writes.add(1, REN)
    writes.drop_oldest()
    assert writes.take(1) == REN

    writes.add(1, AKI)
    writes.clear()
    assert writes.take(1) is None


def test_an_edit_and_a_selection_name_their_actor_next_to_a_peer_of_that_name(conn, room_log):
    _add(conn, "x.mkv", AKI)
    files = ("a.mkv", "b.mkv", "c.mkv", "x.mkv")
    assert room_log(_playlist("me", *files), _index("me", 0)) == [
        f"{AKI} added 'x.mkv' to the playlist"
    ]
    assert room_log(_playlist("aki", *files, "y.mkv")) == ["aki added 'y.mkv' to the playlist"]

    conn.set_playlist_index(1, actor=AKI)
    assert room_log(_index("me", 1)) == [f"{AKI} changed the playlist selection to 'b.mkv'"]
    assert room_log(_index("aki", 2)) == ["aki changed the playlist selection to 'c.mkv'"]


def test_a_replaced_playlist_names_its_actor(conn, room_log):
    conn.update_playlist(["a.mkv", "c.mkv"], actor=AKI)

    assert room_log(_playlist("me", "a.mkv", "c.mkv"), _index("me", 0)) == [
        f"{AKI} removed 'b.mkv' from the playlist"
    ]


def test_a_peer_change_before_the_echo_keeps_the_actor(conn, room_log):
    _add(conn, "x.mkv", AKI)
    conn.set_playlist_index(1, actor=REN)

    # bob's list equals the written one, so only the user tells it from the echo.
    files = ("a.mkv", "b.mkv", "c.mkv", "x.mkv")
    assert room_log(_playlist("bob", *files), _playlist("bob", "a.mkv", "b.mkv")) == [
        "bob added 'x.mkv' to the playlist",
        "bob removed 2 items from the playlist",
    ]
    assert room_log(_playlist("me", *files)) == [f"{AKI} added 2 items to the playlist"]
    assert room_log(_index("bob", 1), _index("bob", 2), _index("me", 0), _index("me", 1)) == [
        "bob changed the playlist selection to 'b.mkv'",
        "bob changed the playlist selection to 'c.mkv'",
        f"{AKI} changed the playlist selection to 'a.mkv'",
        f"{REN} changed the playlist selection to 'b.mkv'",
    ]


def test_pending_writes_of_two_actors_are_logged_under_their_own_names(conn, room_log):
    _add(conn, "x.mkv", AKI)
    _add(conn, "y.mkv", REN)
    _add(conn, "z.mkv")

    files = ("a.mkv", "b.mkv", "c.mkv", "x.mkv", "y.mkv", "z.mkv")
    assert room_log(*(_playlist("me", *files[:count]) for count in (4, 5, 6))) == [
        f"{AKI} added 'x.mkv' to the playlist",
        f"{REN} added 'y.mkv' to the playlist",
        "me added 'z.mkv' to the playlist",
    ]


def test_a_write_that_was_never_echoed_does_not_name_a_later_one(conn, room_log, monkeypatch):
    def fail(message: dict[str, Any]) -> None:
        raise ConnectionError("gone")

    with monkeypatch.context() as patch:
        patch.setattr(conn, "_send", fail)
        with pytest.raises(ConnectionError):
            conn.update_playlist(["a.mkv"], actor=AKI)
    conn.update_playlist(["a.mkv", "c.mkv"], actor=REN)

    assert room_log(_playlist("me", "a.mkv", "c.mkv")) == [
        f"{REN} removed 'b.mkv' from the playlist"
    ]


def test_a_rejected_write_does_not_name_a_later_one(conn, room_log):
    joined = ("a.mkv", "b.mkv", "c.mkv")
    _add(conn, "x.mkv", AKI)
    assert room_log(_playlist("room", *joined), _index("room", 0), _index("me", 0)) == [
        syncplay_client.PLAYLIST_REJECTED_MESSAGE
    ]

    # The same list again, so that only the dropped entry keeps aki's name off it.
    _add(conn, "x.mkv")

    assert room_log(_playlist("me", *joined, "x.mkv")) == ["me added 'x.mkv' to the playlist"]


def test_a_rejection_leaves_the_authors_of_the_index_writes(conn, room_log):
    _add(conn, "x.mkv", AKI)
    conn.set_playlist_index(1, actor=REN)

    # The server took bob's selection between the rejected playlist and the index sent with it.
    assert room_log(
        _playlist("room", "a.mkv", "b.mkv", "c.mkv"),
        _index("room", 0),
        _index("bob", 2),
        _index("me", 0),
        _index("me", 1),
    ) == [
        syncplay_client.PLAYLIST_REJECTED_MESSAGE,
        "bob changed the playlist selection to 'c.mkv'",
        f"{AKI} changed the playlist selection to 'a.mkv'",
        f"{REN} changed the playlist selection to 'b.mkv'",
    ]


def test_the_rejection_of_a_normalized_list_leaves_the_author_of_a_later_edit(conn, room_log):
    room_log(_playlist("bob", "a.mkv", "a.mkv", "b.mkv"))
    _add(conn, "x.mkv", AKI)

    assert room_log(
        _playlist("room", "a.mkv", "a.mkv", "b.mkv"), _playlist("me", "a.mkv", "b.mkv", "x.mkv")
    ) == [
        syncplay_client.PLAYLIST_REJECTED_MESSAGE,
        f"{AKI} added 'x.mkv' to the playlist",
    ]


def test_echoes_under_a_name_the_server_changed_are_own_ones(conn, room_log, osd):
    conn._process_message({"Hello": {"username": "me_", "room": {"name": "room"}}})
    files = ("a.mkv", "b.mkv", "c.mkv", "x.mkv")
    _add(conn, "x.mkv", AKI)
    conn.set_playlist_index(1, actor=AKI)

    # Somebody else holds the configured name.
    assert room_log(_playlist("me", *files[:3], "y.mkv")) == ["me added 'y.mkv' to the playlist"]
    assert osd == ["me added 'y.mkv' to the playlist"]
    osd.clear()
    assert room_log(_playlist("me_", *files), _index("me_", 1)) == [
        f"{AKI} removed 'y.mkv' from the playlist",
        f"{AKI} added 'x.mkv' to the playlist",
        f"{AKI} changed the playlist selection to 'b.mkv'",
    ]
    assert osd == []
    # The echo of an own selection must not turn it into one of a peer.
    assert conn._start_at_zero is True
    assert conn._user_picked_item == "b.mkv"

    conn._teardown_connection()
    assert conn._is_own_name("me")


def test_an_advance_after_eof_is_never_attributed(conn, room_log):
    conn.set_playlist_index(1, actor=AKI)
    assert room_log(_index("me", 1)) == [f"{AKI} changed the playlist selection to 'b.mkv'"]

    conn._last_local_playlist_index_change = 0.0
    conn._advance_after_eof()
    # aki picks the same item before the echo of the advance arrives.
    conn.set_playlist_index(2, actor=AKI)

    assert room_log(_index("me", 2), _index("me", 2)) == [
        "me changed the playlist selection to 'c.mkv'"
    ]


def test_the_first_playlist_after_a_join_forgets_earlier_writes(conn, room_log):
    _add(conn, "x.mkv", AKI)
    conn.set_playlist_index(1, actor=AKI)
    connection = conn.connection
    conn._teardown_connection()
    conn.connection = connection

    assert room_log(_playlist("me", "a.mkv", "b.mkv"), _index("me", 0)) == [
        "playlist loaded (2 items)",
        "playlist → 'a.mkv'",
    ]
    files = ("a.mkv", "b.mkv", "c.mkv", "x.mkv")
    conn.update_playlist(files)
    conn.set_playlist_index(1)

    assert room_log(_playlist("me", *files), _index("me", 1)) == [
        "me added 2 items to the playlist",
        "me changed the playlist selection to 'b.mkv'",
    ]


def test_an_attributed_edit_does_not_show_on_the_osd(conn, room_log, osd):
    _add(conn, "x.mkv", AKI)

    assert room_log(_playlist("me", "a.mkv", "b.mkv", "c.mkv", "x.mkv")) == [
        f"{AKI} added 'x.mkv' to the playlist"
    ]
    assert osd == []


def test_messages_of_a_torn_down_connection_are_dropped(conn, monkeypatch):
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    msg = {
        "Set": {"playlistChange": {"user": "bob", "files": ["a.mkv"]}},
        "List": {"room": {"bob": {}}},
    }
    generation = conn._conn_generation
    conn._teardown_connection()
    log = conn.get_log()

    conn._process_message(msg, generation)

    assert conn.get_playlist() == []
    assert conn.room_users == {}
    assert conn.get_log() == log

    conn._process_message(msg, conn._conn_generation)

    assert conn.get_playlist() == ["a.mkv"]


class IdleThread:
    """Replaces ``threading.Thread``: records ``start()`` and stays alive until ``exit()``."""

    started: ClassVar[list[IdleThread]] = []

    def __init__(self, target=None, name=None, daemon=None, **kwargs) -> None:
        self.name = name
        self.alive = False

    def start(self) -> None:
        self.alive = True
        IdleThread.started.append(self)

    def is_alive(self) -> bool:
        return self.alive

    def exit(self) -> None:
        self.alive = False


def test_switch_room_restarts_threads_and_subscribes(monkeypatch, stub):
    monkeypatch.setattr(syncplay_client.threading, "Thread", IdleThread)
    monkeypatch.setattr(IdleThread, "started", [])
    subscriptions: list[object] = []
    monkeypatch.setattr(stub, "subscribe", lambda cb: subscriptions.append(cb) or (lambda: None))
    c = SyncplayConnection("127.0.0.1:1", "", "me")
    # The event hub would start its worker through the patched Thread.
    monkeypatch.setattr(c, "_notify_ui", lambda *topics: None)

    c.start()
    assert IdleThread.started == []
    assert subscriptions == []

    c.switch_room("room")
    assert c.running
    assert sorted(t.name for t in IdleThread.started) == [
        "syncplay-list",
        "syncplay-load",
        "syncplay-mpv",
        "syncplay-proc",
        "syncplay-recv",
    ]
    assert subscriptions == [c._mpv_events.put]

    c.switch_room("other")
    assert len(IdleThread.started) == 5

    c.switch_room("")
    assert not c.running
    for thread in IdleThread.started:
        thread.exit()

    c.switch_room("room")
    assert c.running
    assert len([t for t in IdleThread.started if t.alive]) == 5
    assert len(subscriptions) == 1


def test_eof_advance_opens_the_next_file_at_zero(conn, monkeypatch):
    loads: list[tuple[str, bool, float | None, bool]] = []
    monkeypatch.setattr(
        conn,
        "_request_mpv_load",
        lambda: loads.append(
            (conn.current_item, conn._start_at_zero, conn._room_pos, conn._room_paused)
        ),
    )
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    conn.playlist = ["a.mkv", "b.mkv"]
    conn.playlist_index = 0
    conn.current_item = "a.mkv"
    conn._room_pos = 1420.0
    conn._room_paused = False

    conn._advance_after_eof()

    assert loads == [("b.mkv", True, 0.0, True)]
    assert {"Set": {"playlistIndex": {"index": 1}}} in conn.connection.sent


class ScriptedSocket:
    """Replaces ``JsonProtocolConnection``: each instance answers the Hello with the next reply."""

    replies: ClassVar[list[Any]] = []
    instances: ClassVar[list[ScriptedSocket]] = []

    def __init__(self, server: str) -> None:
        self.sent: list[dict[str, Any]] = []
        self.closed = False
        self.reply = ScriptedSocket.replies.pop(0)
        ScriptedSocket.instances.append(self)

    def send(self, obj: dict[str, Any]) -> None:
        if self.closed:
            raise ConnectionError("socket closed")
        self.sent.append(obj)

    def recv(self) -> Any:
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def scripted_sockets(monkeypatch) -> type[ScriptedSocket]:
    monkeypatch.setattr(syncplay_client, "JsonProtocolConnection", ScriptedSocket)
    monkeypatch.setattr(ScriptedSocket, "instances", [])
    return ScriptedSocket


def test_hello_error_retries_on_a_new_connection(conn, scripted_sockets, monkeypatch):
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    conn.connection = None
    scripted_sockets.replies = [
        {"Error": {"message": "name taken"}},
        {"Hello": {"username": "me_"}},
    ]

    conn._connect_and_hello()

    first, second = scripted_sockets.instances
    assert first.closed
    assert not second.closed
    assert [m["Hello"]["username"] for m in first.sent + second.sent if "Hello" in m] == [
        "me",
        "me_",
    ]
    assert conn.connection is second
    assert conn.name == "me_"


def test_hello_advertises_persistent_rooms(conn, scripted_sockets, monkeypatch):
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    conn.connection = None
    scripted_sockets.replies = [{"Hello": {"username": "me"}}]

    conn._connect_and_hello()

    assert syncplay_client._CLIENT_FEATURES["persistentRooms"] is True
    (sock,) = scripted_sockets.instances
    assert sock.sent[0]["Hello"]["features"]["persistentRooms"] is True


def test_hello_uses_the_configured_name_not_an_earlier_fallback(
    conn, scripted_sockets, monkeypatch
):
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    conn.connection = None
    conn.name = "old_"
    conn.original_name = "new"
    scripted_sockets.replies = [{"Hello": {"username": "new"}}]

    conn._connect_and_hello()

    (sock,) = scripted_sockets.instances
    assert [m["Hello"]["username"] for m in sock.sent if "Hello" in m] == ["new"]
    assert conn.name == "new"


def test_rename_rejoins_the_current_room(conn, monkeypatch):
    switches: list[str | None] = []
    monkeypatch.setattr(conn, "switch_room", lambda room, server=None: switches.append(room))
    conn.running = True

    conn.rename("me")  # unchanged
    conn.rename("other")

    assert conn.original_name == "other"
    assert switches == ["room"]


def test_rename_while_offline_only_stores_the_name(conn, monkeypatch):
    switches: list[str | None] = []
    monkeypatch.setattr(conn, "switch_room", lambda room, server=None: switches.append(room))
    conn.running = False

    conn.rename("other")

    assert conn.original_name == "other"
    assert switches == []


def test_hello_recv_failure_is_not_a_success(conn, scripted_sockets, monkeypatch):
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    conn.connection = None
    scripted_sockets.replies = [ConnectionResetError("closed")]

    with pytest.raises(ConnectionResetError):
        conn._connect_and_hello()

    assert [s.closed for s in scripted_sockets.instances] == [True]
    assert conn.connection is None
    assert conn.name == "me"


def test_a_lost_connection_and_its_recovery_show_on_the_osd(
    conn, scripted_sockets, osd, monkeypatch
):
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    conn.running = True

    conn._note_connection_lost()
    conn._teardown_connection()
    conn._note_connection_lost()  # a failed reconnect attempt
    scripted_sockets.replies = [{"Hello": {"username": "me"}}, {"Hello": {"username": "me"}}]
    conn._connect_and_hello()
    conn._connect_and_hello()  # a later connect is no recovery

    assert osd == [
        "Lost the connection to the Syncplay server, reconnecting",
        "Reconnected to room room",
    ]


def test_server_errors_show_their_message_on_the_osd(conn, osd, monkeypatch):
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)

    conn._process_message({"Error": {"message": "Room is full"}})

    assert osd == ["Server error: Room is full"]


def test_sample_ignores_an_mpv_without_a_file(conn, monkeypatch):
    monkeypatch.setattr(
        mpv_ipc,
        "get_playback_state",
        lambda **kwargs: {"available": True, "paused": False, "position": 0.0, "path": None},
    )

    assert SyncplayConnection._sample_mpv() is None


def test_restarted_mpv_does_not_seek_the_room_to_zero(conn, stub, monkeypatch):
    def playback_state(**kwargs) -> dict[str, Any]:
        return {
            "available": True,
            "paused": stub.fresh["pause"],
            "position": stub.position(),
            "path": "/a.mkv",
        }

    monkeypatch.setattr(mpv_ipc, "get_playback_state", playback_state)
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    ping = {
        "playstate": {"position": 100.0, "paused": False, "setBy": "other", "doSeek": False},
        "ping": {"latencyCalculation": 1.0, "serverRtt": 0.0},
    }

    conn._on_mpv_event(MpvEvent("disconnected", None))
    # A new mpv opened the file at 0:00.
    stub.set("time-pos", 0.0)
    conn._handle_ping(ping)

    (reply,) = conn.connection.states()
    assert reply["playstate"]["position"] == pytest.approx(100.0, abs=0.5)
    assert reply["playstate"]["doSeek"] is False
    # Join seek runs off the State path; wait for it to land on the room head.
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and stub.position() < 99.0:
        time.sleep(0.01)
    assert stub.position() == pytest.approx(100.0, abs=0.5)


def test_room_switch_during_hello_drops_the_new_connection(conn, scripted_sockets, monkeypatch):
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    conn.connection = None

    class SwitchingSocket(ScriptedSocket):
        def recv(self) -> Any:
            # switch_room while the Hello reply is awaited: no connection to tear down yet.
            conn.switch_room("other")
            return super().recv()

    monkeypatch.setattr(syncplay_client, "JsonProtocolConnection", SwitchingSocket)
    monkeypatch.setattr(conn, "start", lambda: None)
    scripted_sockets.replies = [{"Hello": {"username": "me"}}]

    with pytest.raises(ConnectionError):
        conn._connect_and_hello()

    (sock,) = scripted_sockets.instances
    assert sock.sent[0]["Hello"]["room"] == {"name": "room"}
    assert sock.closed
    assert conn.connection is None


def test_server_switch_during_hello_drops_the_new_connection(conn, scripted_sockets, monkeypatch):
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    conn.connection = None

    class SwitchingSocket(ScriptedSocket):
        def recv(self) -> Any:
            # Same room, new server, while the Hello reply is awaited.
            conn.switch_room(conn.room, server="example.org:8999")
            return super().recv()

    monkeypatch.setattr(syncplay_client, "JsonProtocolConnection", SwitchingSocket)
    monkeypatch.setattr(conn, "start", lambda: None)
    scripted_sockets.replies = [{"Hello": {"username": "me"}}]

    with pytest.raises(ConnectionError):
        conn._connect_and_hello()

    (sock,) = scripted_sockets.instances
    assert sock.closed
    assert conn.connection is None


@pytest.fixture
def loads(conn, monkeypatch) -> dict[str, list]:
    """Record media path resolutions and ``load_file`` calls of ``_mpv_load_current``."""
    calls: dict[str, list] = {"resolved": [], "loaded": []}
    monkeypatch.setattr(
        conn, "_resolve_media_path", lambda item: calls["resolved"].append(item) or f"/media/{item}"
    )
    monkeypatch.setattr(
        mpv_ipc,
        "load_file",
        lambda path, **kw: calls["loaded"].append((path, kw["start"], kw["pause"])),
    )
    # Discards the post-load meta thread and the select warmup.
    monkeypatch.setattr(syncplay_client.threading, "Thread", IdleThread)
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    conn.playlist = ["a.mkv", "b.mkv"]
    return calls


def test_a_load_waiting_for_the_room_head_resolves_off_the_receive_thread(conn, loads):
    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 1}}})
    loads["resolved"].clear()  # the advertise check of the process thread
    conn._mpv_load_current()
    assert loads == {"resolved": [], "loaded": []}

    conn._ingest_room_playstate({"position": 50.0, "paused": True, "setBy": "bob", "doSeek": False})
    assert loads == {"resolved": [], "loaded": []}

    conn._mpv_load_current()
    assert loads == {"resolved": ["b.mkv"], "loaded": [("/media/b.mkv", 50.0, True)]}


def test_a_room_head_arriving_before_the_loader_ran_loads_once(conn, loads):
    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 1}}})
    conn._ingest_room_playstate({"position": 50.0, "paused": True, "setBy": "bob", "doSeek": False})

    conn._mpv_load_current()
    conn._mpv_load_current()
    conn._ingest_room_playstate({"position": 51.0, "paused": True, "setBy": "bob", "doSeek": False})
    conn._mpv_load_current()

    assert loads["loaded"] == [("/media/b.mkv", 50.0, True)]


def test_a_peer_switch_opens_at_zero_despite_the_previous_files_head(conn, loads):
    conn.playlist_index, conn.current_item = 0, "a.mkv"
    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 1}}})
    # Until bob's doSeek lands, the server reports the end of a.mkv.
    conn._ingest_room_playstate(
        {"position": 1419.0, "paused": True, "setBy": "bob", "doSeek": False}
    )

    conn._mpv_load_current()

    assert loads["loaded"] == [("/media/b.mkv", 0.0, True)]
    assert conn._room_pos == 0.0


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("https://www.youtube.com/watch?v=one", "https://www.youtube.com/watch?v=two"),
        ("https://host/1/download", "https://host/2/download"),
    ],
)
def test_a_peer_switch_between_links_that_end_alike_loads_the_new_one(
    conn, loads, monkeypatch, old, new
):
    monkeypatch.setattr(conn, "_is_untrusted_url", lambda item: False)
    conn.playlist = [old, new]
    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 0}}})
    conn._ingest_room_playstate({"position": 50.0, "paused": True, "setBy": "bob", "doSeek": False})
    conn._mpv_load_current()

    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 1}}})
    conn._mpv_load_current()

    assert loads["loaded"] == [(f"/media/{old}", 50.0, True), (f"/media/{new}", 0.0, True)]
    assert "bob changed the playlist selection to" in conn.get_log()[-1]


def test_reselecting_the_same_link_does_not_reload_it(conn, loads):
    conn.playlist = ["https://www.youtube.com/watch?v=one"]
    conn.playlist_index, conn.current_item = 0, conn.playlist[0]
    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 0}}})

    conn._mpv_load_current()

    assert loads["loaded"] == []


def test_a_peer_seek_after_a_switch_is_adopted(conn, loads):
    conn.playlist_index, conn.current_item = 0, "a.mkv"
    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 1}}})

    conn._ingest_room_playstate({"position": 300.0, "paused": True, "setBy": "bob", "doSeek": True})

    assert conn._room_pos == 300.0
    assert not conn._hold_room_pos_at_zero


def test_the_echo_of_an_own_switch_still_announces_the_start_at_zero(conn, loads):
    conn.playlist_index, conn.current_item = 0, "a.mkv"
    conn.set_playlist_index(1)
    conn._process_message({"Set": {"playlistIndex": {"user": "me", "index": 1}}})

    conn._mpv_load_current()

    assert loads["loaded"] == [("/media/b.mkv", 0.0, True)]
    assert conn._pending_state_change


def test_a_late_join_reply_echoes_the_room_head_as_of_the_reply(conn, monkeypatch):
    monkeypatch.setattr(mpv_ipc, "get_playback_state", lambda **kwargs: {"available": False})
    conn._join_synced = conn._mpv_aligned = False

    out_ps = conn._handle_ping_owned_player(
        {"position": 100.0, "paused": False, "setBy": "bob", "doSeek": False},
        received=time.monotonic() - 2.0,
    )

    assert out_ps["position"] == pytest.approx(102.0 + conn._fwd_delay, abs=0.1)


def test_a_late_load_opens_at_the_room_head_as_of_the_load(conn, loads):
    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 1}}})
    conn._ingest_room_playstate(
        {"position": 50.0, "paused": False, "setBy": "bob", "doSeek": False}
    )
    conn._room_pos_mono -= 3.0  # the media walk of the loader took 3s

    conn._mpv_load_current()

    [(_path, start, _pause)] = loads["loaded"]
    assert start == pytest.approx(53.0 + conn._fwd_delay, abs=0.1)


@pytest.fixture
def missing_file(conn, loads, monkeypatch) -> None:
    monkeypatch.setattr(conn, "_resolve_media_path", lambda item: None)
    monkeypatch.setattr(media_warmup, "prepare_playlist_item", lambda item, **kw: None)


def test_a_missing_file_is_announced_once_per_wait(conn, missing_file, osd):
    conn.playlist_index, conn.current_item = 0, "a.mkv"
    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 1}}})
    conn._mpv_load_current()
    conn._load_requested += 1
    conn._mpv_load_current()

    assert osd == ["'b.mkv' was not found in the media directories"]


def test_a_switch_to_a_missing_file_pauses_the_playing_room_once(conn, missing_file):
    conn.playlist_index, conn.current_item = 0, "a.mkv"
    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 1}}})
    conn._mpv_load_current()

    # bob opened b.mkv on EOF of a.mkv; the room still plays.
    playing = {"position": 1419.0, "paused": False, "setBy": "bob", "doSeek": False}
    conn._ingest_room_playstate(playing)
    out_ps = conn._handle_ping_owned_player(playing)

    assert out_ps == {"position": 0.0, "paused": True, "doSeek": False}
    assert conn.client_ignoring_on_the_fly == 1
    assert conn.get_last_pause()["by"] == "me"
    assert any("'b.mkv' is not available here" in line for line in conn.get_log())

    # bob unpauses anyway: follow the room instead of pausing it again.
    unpaused = {"position": 0.0, "paused": False, "setBy": "bob", "doSeek": False}
    conn._ingest_room_playstate(unpaused)
    assert not conn._handle_ping_owned_player(unpaused)["paused"]


def test_a_switch_to_a_missing_file_leaves_a_paused_room_alone(conn, missing_file):
    conn.playlist_index, conn.current_item = 0, "a.mkv"
    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 1}}})
    conn._mpv_load_current()

    paused = {"position": 0.0, "paused": True, "setBy": "bob", "doSeek": True}
    conn._ingest_room_playstate(paused)
    conn._handle_ping_owned_player(paused)

    assert conn.client_ignoring_on_the_fly == 0
    assert conn.get_last_pause() is None


@pytest.fixture
def file_wait(conn, monkeypatch, tmp_path) -> dict[str, Any]:
    """Drive ``_wait_for_unavailable_file`` for b.mkv without sleeping.

    ``grow`` holds the sizes b.mkv has at the successive looks, ``None`` while it
    is missing; once they run out, the room selects another item.
    """
    state: dict[str, Any] = {"grow": [], "loads": 0, "path": tmp_path / "b.mkv"}

    def resolve(item: str) -> str | None:
        if not state["grow"]:
            conn.current_item = "c.mkv"
            return None
        size = state["grow"].pop(0)
        if size is None:
            return None
        state["path"].write_bytes(b"x" * size)
        return str(state["path"])

    def request_load() -> None:
        state["loads"] += 1

    monkeypatch.setattr(conn, "_resolve_media_path", resolve)
    monkeypatch.setattr(conn, "_request_mpv_load", request_load)
    monkeypatch.setattr(conn, "_FILE_WAIT_POLL_S", 0.0)
    monkeypatch.setattr(conn, "_FILE_WAIT_MIN_BYTES", 10)
    conn.running = True
    conn.current_item = "b.mkv"
    return state


def test_an_own_download_of_the_missing_file_loads_once_it_has_enough_data(conn, file_wait):
    (file_wait["path"].parent / ".b.mkv.incomplete").write_text("/remote/b.mkv\n")
    file_wait["grow"] = [None, 1, 5, 12, 20]

    conn._wait_for_unavailable_file("b.mkv")

    assert file_wait["loads"] == 1
    assert file_wait["grow"] == [20]
    assert any("'b.mkv' is available now" in line for line in conn.get_log())


def test_a_small_external_file_loads_once_its_size_settles(conn, file_wait, monkeypatch):
    file_wait["grow"] = [3, 5, 5, 5]
    # Every reading of the clock is 4s later, so 5 bytes settle at the fourth look.
    clock = itertools.count(0.0, 4.0)
    monkeypatch.setattr(syncplay_client.time, "monotonic", lambda: next(clock))

    conn._wait_for_unavailable_file("b.mkv")

    assert file_wait["loads"] == 1
    assert file_wait["grow"] == []


def test_the_file_wait_ends_when_the_room_selects_another_item(conn, file_wait):
    (file_wait["path"].parent / ".b.mkv.incomplete").write_text("/remote/b.mkv\n")
    file_wait["grow"] = [None, 2, 4]

    conn._wait_for_unavailable_file("b.mkv")

    assert file_wait["loads"] == 0
    assert conn._file_wait_item is None


def _drift_ping(conn, stub, room_pos: float) -> None:
    stub.fresh["time-pos"] = 100.0
    conn._last_reported_pos = 100.0
    conn._ps_mono = time.monotonic()
    conn._handle_ping_owned_player(
        {"position": room_pos, "paused": False, "setBy": "bob", "doSeek": False}
    )


def _rate_writes(mpv_writes) -> list[float]:
    return [value for name, value, _ in mpv_writes if name == "set_rate"]


def test_manual_speed_change_pauses_rate_nudges_but_not_jumps(conn, stub, mpv_writes, osd):
    _drift_ping(conn, stub, 97.0)
    _drift_ping(conn, stub, 97.0)
    assert _rate_writes(mpv_writes) == [0.96]
    stub.cache["speed"] = 0.96
    conn._on_mpv_event(MpvEvent("property", "speed", 0.96))
    assert not conn._rate_nudges_paused()

    stub.set("speed", 1.0)
    conn._on_mpv_event(MpvEvent("property", "speed", 1.0))
    _drift_ping(conn, stub, 97.0)
    _drift_ping(conn, stub, 97.0)

    assert conn._rate_nudges_paused()
    assert _rate_writes(mpv_writes) == [0.96]
    assert osd[-1] == "speed set to 1x manually, pausing speed corrections for 120s"

    _drift_ping(conn, stub, 90.0)

    assert mpv_writes[-1][0] == "seek_absolute"
    assert _rate_writes(mpv_writes) == [0.96]


def test_stale_own_speed_change_does_not_pause_rate_nudges(conn, stub):
    stub.cache["speed"] = 1.0
    conn._ps_rate = 1.0

    conn._on_mpv_event(MpvEvent("property", "speed", 0.96))

    assert not conn._rate_nudges_paused()


def test_rate_nudges_resume_after_the_backoff(conn, stub, mpv_writes, monkeypatch):
    stub.set("speed", 1.5)
    conn._on_mpv_event(MpvEvent("property", "speed", 1.5))
    resumed_at = conn._rate_nudge_paused_until
    monkeypatch.setattr(syncplay_client.time, "monotonic", lambda: resumed_at)

    _drift_ping(conn, stub, 97.0)
    _drift_ping(conn, stub, 97.0)

    assert _rate_writes(mpv_writes) == [0.96]


def test_realign_seeks_to_a_room_head_at_zero(conn, stub, mpv_writes, monkeypatch):
    """A file opened at a stale head must still be seeked back to a room head of 0:00."""
    monkeypatch.setattr(
        mpv_ipc,
        "get_playback_state",
        lambda **kwargs: {"available": True, "path": "/media/b.mkv", "position": stub.position()},
    )
    stub.fresh["time-pos"] = 1482.0
    conn._join_synced = conn._mpv_aligned = False
    conn._room_pos = 0.0
    conn._room_pos_mono = time.monotonic()
    conn._room_paused = True

    assert conn._maybe_seek_to_room(reason="realign", force=True)

    assert any(c[0] == "seek_absolute" and c[1] == 0.0 for c in mpv_writes)
    assert conn._mpv_aligned


def test_an_unreadable_position_does_not_count_as_landed(conn, mpv_writes, monkeypatch):
    monkeypatch.setattr(
        mpv_ipc,
        "get_playback_state",
        lambda **kwargs: {"available": True, "path": "/media/b.mkv", "position": None},
    )
    conn._join_synced = conn._mpv_aligned = False
    conn._room_pos = 0.0
    conn._room_pos_mono = time.monotonic()
    conn._room_paused = True

    assert not conn._maybe_seek_to_room(reason="state")

    assert any(c[0] == "seek_absolute" and c[1] == 0.0 for c in mpv_writes)
    assert not conn._join_synced


@pytest.fixture
def trusted_config() -> None:
    config.write_trusted_domains(True, ["good.com"])


def test_a_peer_switch_to_an_untrusted_url_is_not_opened(conn, loads, trusted_config, osd):
    conn.playlist = ["a.mkv", "https://evil.com/b.mkv"]
    conn.playlist_index, conn.current_item = 0, "a.mkv"
    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 1}}})

    conn._mpv_load_current()

    assert loads["loaded"] == []
    assert any("evil.com is not a trusted domain" in line for line in conn.get_log())
    assert osd == ["Not opening 'b.mkv': evil.com is not a trusted domain"]


def test_an_untrusted_url_picked_locally_is_opened(conn, loads, trusted_config):
    conn.playlist = ["a.mkv", "https://evil.com/b.mkv"]
    conn.set_playlist_index(1)

    conn._mpv_load_current()

    assert loads["loaded"] == [("/media/https://evil.com/b.mkv", 0.0, True)]


def test_a_refused_url_opens_once_its_domain_is_trusted(conn, loads, trusted_config, monkeypatch):
    conn.playlist = ["a.mkv", "https://evil.com/b.mkv"]
    conn.playlist_index, conn.current_item = 0, "a.mkv"
    conn._process_message({"Set": {"playlistIndex": {"user": "bob", "index": 1}}})
    conn._mpv_load_current()
    requests: list[int] = []
    monkeypatch.setattr(conn, "_request_mpv_load", lambda: requests.append(1))

    conn.retry_untrusted_load()
    assert requests == []

    config.write_trusted_domains(True, ["evil.com"])
    conn.retry_untrusted_load()
    assert requests == [1]


def test_eof_does_not_advance_to_an_untrusted_url(conn, monkeypatch, trusted_config, osd):
    monkeypatch.setattr(conn, "_request_mpv_load", lambda: None)
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    conn.playlist = ["a.mkv", "https://evil.com/b.mkv"]
    conn.playlist_index, conn.current_item = 0, "a.mkv"

    conn._advance_after_eof()

    assert conn.playlist_index == 0
    assert conn.connection.sent == []
    assert osd == ["Not advancing to 'b.mkv': untrusted domain"]


@pytest.mark.parametrize(
    ("playlist", "message"),
    [
        (["a.mkv"], "End of playlist"),
        (["a.mkv", f"{'-' * 25}[/Season 1]{'-' * 25}", "b.mkv"], "End of section (separator)"),
    ],
)
def test_eof_stops_show_on_the_osd(conn, monkeypatch, osd, playlist, message):
    monkeypatch.setattr(conn, "_notify_ui", lambda *topics: None)
    conn.playlist = playlist
    conn.playlist_index, conn.current_item = 0, "a.mkv"

    conn._advance_after_eof()

    assert conn.playlist_index == 0
    assert osd == [message]


def test_a_silent_server_is_dropped_as_after_a_suspend(monkeypatch):
    monkeypatch.setattr(syncplay_client, "_RECV_TIMEOUT_S", 0.01)
    now = [1000.0]
    monkeypatch.setattr(syncplay_client, "_clock", lambda: now[0])
    with socket.create_server(("127.0.0.1", 0)) as server:
        conn = syncplay_client.JsonProtocolConnection(f"127.0.0.1:{server.getsockname()[1]}")
        peer, _ = server.accept()
        with peer:
            try:
                peer.sendall(b'{"State": {}}\r\n')
                assert conn.recv() == {"State": {}}
                now[0] += syncplay_client._SERVER_SILENCE_S
                assert conn.recv() is None

                now[0] += 1.0
                with pytest.raises(TimeoutError):
                    conn.recv()
            finally:
                conn.close()


def test_a_room_head_past_the_end_of_the_file_counts_as_landed(conn, stub, mpv_writes, monkeypatch):
    """mpv clamps the seek to the end, so the join seek must not retry on every State."""
    monkeypatch.setattr(
        mpv_ipc,
        "get_playback_state",
        lambda **kwargs: {
            "available": True,
            "path": "/media/b.mkv",
            "position": stub.position(),
            "duration": 1456.0,
        },
    )
    stub.fresh["time-pos"] = 1455.9
    conn._join_synced = conn._mpv_aligned = False
    conn._room_pos = 147600.0
    conn._room_pos_mono = time.monotonic()
    conn._room_paused = True

    assert conn._maybe_seek_to_room(reason="state")

    assert not any(c[0] == "seek_absolute" for c in mpv_writes)
    assert conn._join_synced
    assert conn._mpv_aligned


def test_is_settled_once_the_room_was_seen_and_the_current_item_aligned(conn):
    conn._room_playlist = ["a.mkv"]
    conn.current_item = "a.mkv"

    assert conn.is_settled()


def test_is_settled_without_a_current_item_needs_no_alignment(conn):
    conn._room_playlist = []
    conn.current_item = None
    conn._join_synced = False

    assert conn.is_settled()


@pytest.mark.parametrize(
    "unsettle",
    [
        lambda c: setattr(c, "_connected", False),
        lambda c: setattr(c, "_room_playlist", None),
        lambda c: setattr(c, "_room_state_seen", False),
        lambda c: setattr(c, "_join_synced", False),
    ],
    ids=["disconnected", "no-playlist-yet", "no-state-yet", "item-not-aligned"],
)
def test_is_not_settled_before_the_join_completed(conn, unsettle):
    conn._room_playlist = ["a.mkv"]
    conn.current_item = "a.mkv"

    unsettle(conn)

    assert not conn.is_settled()


@pytest.mark.parametrize(
    ("server", "address"),
    [
        ("syncplay.pl:8999", "syncplay.pl/anime"),
        ("syncplay.pl:8997", "syncplay.pl:8997/anime"),
    ],
)
def test_room_address_omits_the_default_port(server, address):
    assert syncplay_client._room_address(server, "anime") == address

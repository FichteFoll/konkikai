"""``IdleConnection`` against the fake Syncplay server: join, pings, hops, edits and members."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator

import pytest
from fake_syncplay import FakeSyncplay, fake_syncplay_fixture  # ruff: ignore[unused-import]

from konkikai.subplaylists.idle import IdleConnection

ROOM = "R_042"
OTHER = "R_917"
WAIT_S = 3.0


def _wait_until(condition: Callable[[], object], timeout: float = WAIT_S) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail("condition not met in time")
        time.sleep(0.01)


class Recorder:
    """Callbacks of one connection."""

    def __init__(self) -> None:
        self.playlists: list[tuple[str, list[str], str | None]] = []
        self.rejected: list[str] = []
        self.lost = 0
        self.members_changes = 0

    def on_playlist(self, room: str, files: list[str], user: str | None) -> None:
        self.playlists.append((room, files, user))

    def on_rejected(self, room: str) -> None:
        self.rejected.append(room)

    def on_lost(self) -> None:
        self.lost += 1

    def on_members(self) -> None:
        self.members_changes += 1


ConnectFactory = Callable[..., tuple[IdleConnection, Recorder]]


@pytest.fixture
def connect() -> Iterator[ConnectFactory]:
    """Start connections that the test tears down: ``connect(server, room, name="me.knk")``."""
    started: list[IdleConnection] = []

    def start(server: FakeSyncplay, room: str, name: str = "me.knk"):
        recorder = Recorder()
        conn = IdleConnection(
            server.address,
            name,
            on_playlist=recorder.on_playlist,
            on_rejected=recorder.on_rejected,
            on_lost=recorder.on_lost,
            on_members=recorder.on_members,
        )
        started.append(conn)
        conn.start(room)
        return conn, recorder

    yield start
    for conn in started:
        conn.stop()


@pytest.fixture
def make_server() -> Iterator[Callable[..., FakeSyncplay]]:
    servers: list[FakeSyncplay] = []

    def make(**options) -> FakeSyncplay:
        servers.append(FakeSyncplay(**options))
        return servers[-1]

    yield make
    for server in servers:
        server.close()


def test_joins_and_receives_the_room_playlist(fake_syncplay, connect):
    fake_syncplay.set_playlist(ROOM, ["a.mkv", "b.mkv"])
    conn, rec = connect(fake_syncplay, ROOM)

    assert conn.wait_ready(ROOM, WAIT_S) == ["a.mkv", "b.mkv"]
    assert rec.playlists == [(ROOM, ["a.mkv", "b.mkv"], "peer")]
    assert conn.room == ROOM
    assert conn.user == "me.knk"
    assert conn.target == ROOM
    assert conn.confirmed == ["a.mkv", "b.mkv"]
    assert fake_syncplay.rooms()[ROOM] == ["me.knk"]


def test_answers_pings_paused_at_zero_and_never_sends_file_or_readiness(make_server, connect):
    server = make_server(timeout=0.5, ping_interval=0.1)
    conn, _ = connect(server, ROOM)
    conn.wait_ready(ROOM, WAIT_S)

    # The server drops a watcher that stays silent for `timeout`.
    time.sleep(server.timeout * 2)

    assert server.rooms()[ROOM] == ["me.knk"]
    sent = server.received("me.knk")
    states = [msg["State"] for msg in sent if "State" in msg]
    assert len(states) >= 5
    assert all(s["playstate"] == {"position": 0, "paused": True, "doSeek": False} for s in states)
    assert all("clientLatencyCalculation" in s["ping"] for s in states)
    settings = [key for msg in sent for key in msg.get("Set", {})]
    assert "file" not in settings
    assert "ready" not in settings


def test_the_server_assigns_a_free_name(fake_syncplay, connect):
    first, _ = connect(fake_syncplay, ROOM)
    second, _ = connect(fake_syncplay, OTHER)
    first.wait_ready(ROOM, WAIT_S)
    second.wait_ready(OTHER, WAIT_S)

    assert first.user == "me.knk"
    assert second.user == "me.knk_"


def test_a_hop_delivers_the_new_room_and_not_a_late_change_of_the_old_one(fake_syncplay, connect):
    fake_syncplay.set_playlist(ROOM, ["one.mkv"])
    fake_syncplay.set_playlist(OTHER, ["two.mkv"])
    conn, rec = connect(fake_syncplay, ROOM)
    conn.wait_ready(ROOM, WAIT_S)

    def late_change(_name: str, old_room: str) -> None:
        fake_syncplay.set_playlist(old_room, ["late.mkv"])

    fake_syncplay.before_set_room = late_change
    conn.hop(OTHER)
    assert conn.target == OTHER

    assert conn.wait_ready(OTHER, WAIT_S) == ["two.mkv"]
    assert rec.playlists == [(ROOM, ["one.mkv"], "peer"), (OTHER, ["two.mkv"], "peer")]
    assert conn.room == OTHER
    assert fake_syncplay.rooms()[OTHER] == ["me.knk"]

    fake_syncplay.before_set_room = None
    fake_syncplay.set_playlist(OTHER, ["two.mkv", "three.mkv"])
    _wait_until(lambda: len(rec.playlists) == 3)
    assert rec.playlists[-1] == (OTHER, ["two.mkv", "three.mkv"], "peer")
    assert conn.playlist == ["two.mkv", "three.mkv"]


def test_a_hop_back_is_not_taken_for_done_by_the_leave_notice_of_the_old_room(make_server, connect):
    server = make_server(isolate_rooms=True)
    server.set_playlist(ROOM, ["a.mkv"])
    server.set_playlist(OTHER, ["b.mkv"])
    conn, rec = connect(server, ROOM)
    conn.wait_ready(ROOM, WAIT_S)
    both_hops_sent = threading.Event()

    def hold_first_switch(_name: str, _old_room: str) -> None:
        # Both hops leave the client before the server answers the first one.
        server.before_set_room = None
        both_hops_sent.wait(WAIT_S)

    server.before_set_room = hold_first_switch
    conn.hop(OTHER)
    conn.hop(ROOM)
    both_hops_sent.set()

    # With `isolateRooms` the switch to OTHER first tells ROOM, the mover included,
    # that it left ROOM: a `Set.user` naming ROOM, with an event.
    assert conn.wait_ready(ROOM, WAIT_S) == ["a.mkv"]
    server.set_playlist(ROOM, ["a.mkv", "c.mkv"])
    _wait_until(lambda: rec.playlists[-1][1] == ["a.mkv", "c.mkv"])
    assert rec.playlists == [
        (ROOM, ["a.mkv"], "peer"),
        (ROOM, ["a.mkv"], "peer"),
        (ROOM, ["a.mkv", "c.mkv"], "peer"),
    ]


def test_set_playlist_is_adopted_at_once_and_echoed_by_the_server(fake_syncplay, connect):
    conn, rec = connect(fake_syncplay, ROOM)
    conn.wait_ready(ROOM, WAIT_S)

    conn.set_playlist(["x.mkv"])

    assert conn.playlist == ["x.mkv"]
    _wait_until(lambda: len(rec.playlists) == 2)
    assert rec.playlists[-1] == (ROOM, ["x.mkv"], "me.knk")
    assert conn.confirmed == ["x.mkv"]
    assert fake_syncplay.playlist(ROOM) == ["x.mkv"]


def test_a_rejected_playlist_is_reported_and_the_server_list_kept(make_server, connect):
    server = make_server(max_items=2)
    server.set_playlist(ROOM, ["a.mkv"])
    conn, rec = connect(server, ROOM)
    conn.wait_ready(ROOM, WAIT_S)

    conn.set_playlist(["1.mkv", "2.mkv", "3.mkv"])

    _wait_until(lambda: rec.rejected)
    assert rec.rejected == [ROOM]
    assert conn.playlist == ["a.mkv"]
    assert conn.confirmed == ["a.mkv"]
    assert rec.playlists == [(ROOM, ["a.mkv"], "peer")]
    assert server.playlist(ROOM) == ["a.mkv"]


def test_set_playlist_without_a_held_room_raises(fake_syncplay):
    conn = IdleConnection(
        fake_syncplay.address, "me.knk", on_playlist=lambda *_: None, on_rejected=lambda _: None
    )
    with pytest.raises(RuntimeError):
        conn.set_playlist(["a.mkv"])


def test_stop_leaves_the_room_without_reporting_a_loss(fake_syncplay, connect):
    conn, rec = connect(fake_syncplay, ROOM)
    conn.wait_ready(ROOM, WAIT_S)

    conn.stop()
    conn.stop()

    _wait_until(lambda: "me.knk" not in fake_syncplay.rooms().get(ROOM, []))
    assert rec.lost == 0


def test_a_dropped_connection_is_reported_as_lost(fake_syncplay, connect):
    conn, rec = connect(fake_syncplay, ROOM)
    conn.wait_ready(ROOM, WAIT_S)

    fake_syncplay.close()

    _wait_until(lambda: rec.lost == 1)


@pytest.mark.parametrize("isolate_rooms", [False, True])
def test_members_follow_joins_and_leaves_of_the_held_room(make_server, connect, isolate_rooms):
    server = make_server(isolate_rooms=isolate_rooms)
    first, rec = connect(server, ROOM)
    first.wait_ready(ROOM, WAIT_S)
    _wait_until(lambda: first.members == ["me.knk"])

    elsewhere, _ = connect(server, OTHER, "elsewhere.knk")
    second, _ = connect(server, ROOM)
    second.wait_ready(ROOM, WAIT_S)
    elsewhere.wait_ready(OTHER, WAIT_S)
    _wait_until(lambda: sorted(first.members) == ["me.knk", "me.knk_"])
    assert rec.members_changes >= 2

    second.stop()
    _wait_until(lambda: first.members == ["me.knk"])

    first.hop(OTHER)
    first.wait_ready(OTHER, WAIT_S)
    _wait_until(lambda: sorted(first.members) == ["elsewhere.knk", "me.knk"])

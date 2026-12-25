"""``SubplaylistManager`` with real idle connections against the fake Syncplay server, and its routes."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator

import pytest
from fake_syncplay import FakeSyncplay, fake_syncplay_fixture  # ruff: ignore[unused-import]

from konkikai import subplaylists
from konkikai.subplaylists.entries import move_to_played
from konkikai.subplaylists.manager import (
    IDLE_CLOSE_S,
    POLL_VIEW_S,
    SETTLE_FALLBACK_S,
    SubplaylistError,
    SubplaylistManager,
)
from konkikai.subplaylists.metadata import FORMAT_LINE, PlayedRule, sub_room
from konkikai.web import events, server
from konkikai.web.dual_server import ENV_KEY

ROOM = "R"
META = "R_knk"
WAIT_S = 3.0
LOCAL = {ENV_KEY: "local"}


def _wait_until(condition: Callable[[], object], timeout: float = WAIT_S) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail("condition not met in time")
        time.sleep(0.01)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class FakeMain:
    """The parts of ``SyncplayConnection`` the manager reads."""

    def __init__(self, fake: FakeSyncplay, room: str, name: str, *, settled: bool) -> None:
        self.server = fake.address
        self.room = room
        self.original_name = name
        self.connected = True
        self.settled = settled
        self.features = {"persistentRooms": fake.persistent, "maxRoomNameLength": 35}
        self.log: list[str] = []
        self.playlist: list[str] = []

    def is_settled(self) -> bool:
        return self.settled

    def server_feature(self, name: str, default=None):
        return self.features.get(name, default)

    def add_log_line(self, msg: str) -> None:
        self.log.append(msg)

    def get_playlist(self) -> list[str]:
        return list(self.playlist)


MakeManager = Callable[..., tuple[SubplaylistManager, FakeMain]]


@pytest.fixture
def make_manager() -> Iterator[MakeManager]:
    """``make_manager(fake, room=ROOM, name="me", settled=True, clock=None)``, stopped afterwards."""
    managers: list[SubplaylistManager] = []

    def make(
        fake: FakeSyncplay,
        room: str = ROOM,
        name: str = "me",
        *,
        settled: bool = True,
        clock: Clock | None = None,
    ) -> tuple[SubplaylistManager, FakeMain]:
        main = FakeMain(fake, room, name, settled=settled)
        manager = SubplaylistManager(main=lambda: main, clock=clock or Clock())
        managers.append(manager)
        return manager, main

    yield make
    for manager in managers:
        manager.stop()


@pytest.fixture
def make_server() -> Iterator[Callable[..., FakeSyncplay]]:
    servers: list[FakeSyncplay] = []

    def make(**options) -> FakeSyncplay:
        servers.append(FakeSyncplay(**options))
        return servers[-1]

    yield make
    for fake in servers:
        fake.close()


def _ready(manager: SubplaylistManager) -> None:
    manager.tick()
    _wait_until(lambda: manager.snapshot()["state"] == "ready")


def _playlist(fake: FakeSyncplay, room: str) -> list[str]:
    """The room's playlist, empty for a room the server deleted."""
    return fake.playlist(room) if room in fake.rooms() else []


def _members(fake: FakeSyncplay) -> dict[str, list[str]]:
    return {room: names for room, names in fake.rooms().items() if names}


def _error(call: Callable[[], object]) -> tuple[int, str]:
    with pytest.raises(SubplaylistError) as info:
        call()
    return info.value.status, info.value.error


# Settling and the metadata room


def test_nothing_connects_before_the_main_connection_settled(fake_syncplay, make_manager):
    clock = Clock()
    manager, _ = make_manager(fake_syncplay, settled=False, clock=clock)

    manager.tick()
    clock.now += SETTLE_FALLBACK_S - 1
    manager.tick()

    assert manager.snapshot()["state"] == "off"
    assert _members(fake_syncplay) == {}

    clock.now += 1
    manager.tick()

    _wait_until(lambda: _members(fake_syncplay) == {META: ["me.knk"]})
    _wait_until(lambda: manager.snapshot()["state"] == "ready")


def test_a_settled_main_connection_joins_the_metadata_room(fake_syncplay, make_manager):
    manager, _ = make_manager(fake_syncplay)

    _ready(manager)

    snapshot = manager.snapshot()
    assert snapshot["room"] == ROOM
    assert snapshot["reason"] is None
    assert snapshot["has_metadata"] is False
    assert snapshot["lists"] == []
    assert _members(fake_syncplay) == {META: ["me.knk"]}


def test_a_room_name_too_long_for_the_server_disables_sub_playlists(fake_syncplay, make_manager):
    manager, _ = make_manager(fake_syncplay, room="x" * 32)

    manager.tick()

    snapshot = manager.snapshot()
    assert (snapshot["state"], snapshot["reason"]) == ("disabled", "room_name_too_long")
    assert snapshot["max_room_name_length"] == 35
    assert _members(fake_syncplay) == {}


def test_a_foreign_metadata_room_disables_sub_playlists(fake_syncplay, make_manager):
    fake_syncplay.set_playlist(META, ["somebody's file.mkv"])
    manager, _ = make_manager(fake_syncplay)

    manager.tick()

    _wait_until(lambda: manager.snapshot()["reason"] == "metadata_foreign")
    assert manager.snapshot()["state"] == "disabled"
    assert _error(lambda: manager.create("Cozy")) == (409, "unavailable")
    assert fake_syncplay.playlist(META) == ["somebody's file.mkv"]


# Actions


def test_create_rename_and_reorder_write_the_metadata_room(fake_syncplay, make_manager):
    manager, main = make_manager(fake_syncplay)
    _ready(manager)

    cozy = manager.create(" Cozy ")
    backlog = manager.create("Isekai backlog")
    _wait_until(
        lambda: (
            fake_syncplay.playlist(META)
            == [FORMAT_LINE, f"{cozy} Cozy", f"{backlog} Isekai backlog"]
        )
    )
    manager.rename(cozy, "Cozy picks")
    manager.reorder([backlog, cozy])

    _wait_until(
        lambda: (
            fake_syncplay.playlist(META)
            == [FORMAT_LINE, f"{backlog} Isekai backlog", f"{cozy} Cozy picks"]
        )
    )
    assert manager.snapshot()["lists"] == [
        {"id": backlog, "name": "Isekai backlog"},
        {"id": cozy, "name": "Cozy picks"},
    ]
    assert manager.snapshot()["has_metadata"] is True
    assert main.log == [
        'Created sub-playlist "Cozy"',
        'Created sub-playlist "Isekai backlog"',
        'Renamed sub-playlist "Cozy" to "Cozy picks"',
    ]


def test_invalid_names_ids_and_orders_are_rejected(fake_syncplay, make_manager):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    unknown = "999" if cozy != "999" else "998"

    assert _error(lambda: manager.create("   ")) == (400, "invalid_name")
    assert _error(lambda: manager.create("-" * 10 + " x")) == (400, "invalid_name")
    assert _error(lambda: manager.rename(cozy, "a\nb")) == (400, "invalid_name")
    assert _error(lambda: manager.rename(unknown, "Other")) == (404, "unknown_list")
    assert _error(lambda: manager.reorder([cozy, cozy])) == (400, "invalid_order")
    assert _error(lambda: manager.reorder([unknown])) == (400, "invalid_order")
    assert _error(lambda: manager.delete(unknown)) == (404, "unknown_list")
    assert _error(lambda: manager.clear_played(unknown)) == (404, "unknown_list")


def test_the_played_rule_is_set_from_the_host_and_read_back(
    fake_syncplay, make_manager, monkeypatch
):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    monkeypatch.setattr(subplaylists, "get_manager", lambda: manager)
    client = server.app.test_client()
    rule = {"action": "played_rule", "position_percent": 80, "played_percent": 40}

    lan = client.post("/api/subplaylists", json=rule)
    invalid = client.post(
        "/api/subplaylists", json={**rule, "played_percent": 0}, environ_base=LOCAL
    )
    ok = client.post("/api/subplaylists", json=rule, environ_base=LOCAL)

    assert (lan.status_code, lan.get_json()["ok"]) == (403, False)
    assert (invalid.status_code, invalid.get_json()) == (
        400,
        {"ok": False, "error": "invalid_value"},
    )
    assert (ok.status_code, ok.get_json()) == (200, {"ok": True})
    _wait_until(lambda: fake_syncplay.playlist(META) == [FORMAT_LINE, "played 80 40"])
    snapshot = client.get("/api/subplaylists").get_json()
    assert snapshot["played_rule"] == {"position_percent": 80.0, "played_percent": 40.0}
    assert set(snapshot) == {
        "state",
        "reason",
        "room",
        "persistent",
        "max_room_name_length",
        "has_metadata",
        "lists",
        "played_rule",
        "contents",
        "loading",
    }
    assert manager.played_rule() == PlayedRule(80.0, 40.0)


def test_setting_the_default_rule_again_clears_the_metadata_room(fake_syncplay, make_manager):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)

    manager.set_played_rule(60, 30)
    _wait_until(lambda: fake_syncplay.playlist(META) == [FORMAT_LINE, "played 60 30"])
    manager.set_played_rule(50, 25)

    _wait_until(lambda: fake_syncplay.playlist(META) == [])
    assert not manager.snapshot()["has_metadata"]


def test_the_actions_route_answers_errors_as_json(fake_syncplay, make_manager, monkeypatch):
    manager, _ = make_manager(fake_syncplay)
    monkeypatch.setattr(subplaylists, "get_manager", lambda: manager)
    client = server.app.test_client()

    unavailable = client.post("/api/subplaylists", json={"action": "create", "name": "Cozy"})
    _ready(manager)
    created = client.post("/api/subplaylists", json={"action": "create", "name": "Cozy"})
    invalid = client.post("/api/subplaylists", json={"action": "create", "name": 5})

    assert (unavailable.status_code, unavailable.get_json()) == (
        409,
        {"ok": False, "error": "unavailable"},
    )
    assert created.status_code == 200
    assert created.get_json() == {"ok": True, "id": manager.snapshot()["lists"][0]["id"]}
    assert (invalid.status_code, invalid.get_json()) == (
        400,
        {"ok": False, "error": "invalid_name"},
    )


def test_delete_clears_the_sub_room_and_restore_brings_it_back(fake_syncplay, make_manager):
    manager, main = make_manager(fake_syncplay)
    _ready(manager)
    keep = manager.create("Keep")
    cozy = manager.create("Cozy")
    room = sub_room(ROOM, cozy)
    fake_syncplay.set_playlist(room, ["a.mkv", "b.mkv"])

    answer = manager.delete(cozy)

    assert answer == {"name": "Cozy", "index": 1, "playlist": ["a.mkv", "b.mkv"]}
    _wait_until(lambda: fake_syncplay.playlist(META) == [FORMAT_LINE, f"{keep} Keep"])
    _wait_until(
        lambda: _playlist(fake_syncplay, room) == [] and room not in _members(fake_syncplay)
    )
    assert 'Deleted sub-playlist "Cozy"' in main.log

    manager.restore(cozy, "Cozy", 0, ["a.mkv", "b.mkv"])

    _wait_until(
        lambda: fake_syncplay.playlist(META) == [FORMAT_LINE, f"{cozy} Cozy", f"{keep} Keep"]
    )
    _wait_until(lambda: _playlist(fake_syncplay, room) == ["a.mkv", "b.mkv"])
    assert 'Restored sub-playlist "Cozy"' in main.log
    assert _error(lambda: manager.restore(cozy, "Again", 0, [])) == (409, "id_taken")


def test_a_failed_delete_keeps_the_contents(fake_syncplay, make_manager, monkeypatch):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    room = sub_room(ROOM, cozy)
    fake_syncplay.set_playlist(room, ["a.mkv", "b.mkv"])
    _wait_until(lambda: manager._load(cozy) == ["a.mkv", "b.mkv"])

    def refuse(files: list[str]) -> None:
        raise OSError("gone")

    monkeypatch.setattr(manager._meta_conn, "set_playlist", refuse)

    assert _error(lambda: manager.delete(cozy)) == (409, "unavailable")
    time.sleep(0.3)
    assert fake_syncplay.playlist(room) == ["a.mkv", "b.mkv"]
    assert [item["id"] for item in manager.snapshot()["lists"]] == [cozy]


def test_restore_holds_the_sub_room_until_the_list_is_listed(
    fake_syncplay, make_manager, monkeypatch
):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    manager.delete(cozy)
    busy_while_listing: list[int] = []
    edit_meta = manager._edit_meta

    def recording(edit):
        busy_while_listing.extend(e.busy for e in manager._pool if e.list_id == cozy)
        return edit_meta(edit)

    monkeypatch.setattr(manager, "_edit_meta", recording)

    manager.restore(cozy, "Cozy", 0, ["a.mkv"])

    assert busy_while_listing
    assert all(busy_while_listing)


def test_clear_played_drops_the_played_section(fake_syncplay, make_manager):
    manager, main = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    room = sub_room(ROOM, cozy)
    fake_syncplay.set_playlist(room, move_to_played(["a.mkv", "c.mkv"], "a.mkv"))

    assert manager.clear_played(cozy) == 1

    _wait_until(lambda: fake_syncplay.playlist(room) == ["c.mkv"])
    # The echo of the write is logged as an edit of its own.
    _wait_until(lambda: "me removed 2 items from Cozy" in main.log)
    assert "Cleared the played section of Cozy" in main.log


# The connection pool and views


def test_a_view_opens_the_sub_room_and_the_snapshot_carries_its_contents(
    fake_syncplay, make_manager
):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    room = sub_room(ROOM, cozy)
    fake_syncplay.set_playlist(room, ["/media/Show - 01.mkv"])

    manager.set_view("stream-1", cozy)

    _wait_until(lambda: _members(fake_syncplay).get(room) == ["me.knk_"])
    _wait_until(lambda: cozy in manager.snapshot()["contents"])
    snapshot = manager.snapshot()
    assert snapshot["contents"][cozy]["playlist"] == ["/media/Show - 01.mkv"]
    assert set(snapshot["contents"][cozy]["displays"]) == {"/media/Show - 01.mkv"}
    assert snapshot["loading"] == []


def test_an_ended_view_closes_its_connection_after_the_idle_time(fake_syncplay, make_manager):
    clock = Clock()
    manager, _ = make_manager(fake_syncplay, clock=clock)
    _ready(manager)
    cozy = manager.create("Cozy")
    room = sub_room(ROOM, cozy)
    manager.set_view("stream-1", cozy)
    _wait_until(lambda: room in _members(fake_syncplay))

    manager.end_stream("stream-1")
    clock.now += IDLE_CLOSE_S - 1
    manager.tick()
    time.sleep(0.1)

    assert room in _members(fake_syncplay)

    clock.now += 1
    manager.tick()

    _wait_until(lambda: room not in _members(fake_syncplay))
    assert cozy not in manager.snapshot()["contents"]


def test_a_poll_view_lasts_until_it_is_no_longer_renewed(fake_syncplay, make_manager, monkeypatch):
    clock = Clock()
    manager, _ = make_manager(fake_syncplay, clock=clock)
    _ready(manager)
    cozy = manager.create("Cozy")
    room = sub_room(ROOM, cozy)
    monkeypatch.setattr(subplaylists, "get_manager", lambda: manager)
    client = server.app.test_client()

    client.get(f"/api/subplaylists?view={cozy}", headers={"X-Client-Id": "tab-1"})
    _wait_until(lambda: room in _members(fake_syncplay))
    clock.now += POLL_VIEW_S - 1
    manager.tick()
    clock.now += IDLE_CLOSE_S
    manager.tick()

    # The view expired at POLL_VIEW_S and was needed until then.
    assert room in _members(fake_syncplay)

    clock.now += 1
    manager.tick()

    _wait_until(lambda: room not in _members(fake_syncplay))


def test_a_second_view_of_another_list_uses_a_second_connection(fake_syncplay, make_manager):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    cozy, backlog = manager.create("Cozy"), manager.create("Backlog")

    manager.set_view("stream-1", cozy)
    manager.set_view("stream-2", backlog)

    _wait_until(
        lambda: (
            sorted(
                _members(fake_syncplay).get(sub_room(ROOM, cozy), [])
                + _members(fake_syncplay).get(sub_room(ROOM, backlog), [])
            )
            == ["me.knk_", "me.knk__"]
        )
    )


def test_a_load_hops_an_unpinned_connection_instead_of_opening_one(fake_syncplay, make_manager):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    cozy, backlog = manager.create("Cozy"), manager.create("Backlog")
    manager.set_view("stream-1", cozy)
    _wait_until(lambda: sub_room(ROOM, cozy) in _members(fake_syncplay))
    manager.end_stream("stream-1")

    assert manager.clear_played(backlog) == 0

    _wait_until(
        lambda: _members(fake_syncplay) == {META: ["me.knk"], sub_room(ROOM, backlog): ["me.knk_"]}
    )


def test_a_non_persistent_server_keeps_every_listed_sub_room_connected(make_server, make_manager):
    fake = make_server(persistent=False)
    clock = Clock()
    manager, _ = make_manager(fake, clock=clock)
    _ready(manager)
    cozy, backlog = manager.create("Cozy"), manager.create("Backlog")

    manager.tick()
    rooms = {sub_room(ROOM, cozy), sub_room(ROOM, backlog)}
    _wait_until(lambda: rooms <= set(_members(fake)))
    clock.now += IDLE_CLOSE_S * 2
    manager.tick()
    time.sleep(0.1)

    assert rooms <= set(_members(fake))
    assert manager.snapshot()["persistent"] is False


def test_a_changed_main_room_closes_every_connection(fake_syncplay, make_manager):
    manager, main = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    manager.set_view("stream-1", cozy)
    _wait_until(lambda: sub_room(ROOM, cozy) in _members(fake_syncplay))

    main.room = "S"
    manager.tick()

    _wait_until(lambda: _members(fake_syncplay) == {"S_knk": ["me.knk"]})
    assert manager.snapshot()["lists"] == []


def test_an_item_change_that_unsettles_the_main_connection_keeps_the_connections(
    fake_syncplay, make_manager
):
    manager, main = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    manager.set_view("stream-1", cozy)
    _wait_until(lambda: sub_room(ROOM, cozy) in _members(fake_syncplay))

    main.settled = False
    manager.tick()
    time.sleep(0.1)

    assert manager.snapshot()["state"] == "ready"
    assert _members(fake_syncplay) == {META: ["me.knk"], sub_room(ROOM, cozy): ["me.knk_"]}


def test_a_stream_view_survives_leaving_and_rejoining_the_room(fake_syncplay, make_manager):
    manager, main = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    fake_syncplay.set_playlist(sub_room(ROOM, cozy), ["a.mkv"])
    manager.set_view("stream-1", cozy)
    _wait_until(lambda: sub_room(ROOM, cozy) in _members(fake_syncplay))

    main.room = "S"
    manager.tick()
    _wait_until(lambda: sub_room(ROOM, cozy) not in _members(fake_syncplay))
    main.room = ROOM
    _ready(manager)
    manager.tick()

    _wait_until(lambda: sub_room(ROOM, cozy) in _members(fake_syncplay))


def _refuse(*_args) -> None:
    raise ConnectionError("socket closed")


def test_a_write_on_a_dropped_sub_room_connection_answers_unavailable(
    fake_syncplay, make_manager, monkeypatch
):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    room = sub_room(ROOM, cozy)
    fake_syncplay.set_playlist(room, move_to_played(["a.mkv", "c.mkv"], "a.mkv"))
    manager.set_view("stream-1", cozy)
    _wait_until(lambda: cozy in manager.snapshot()["contents"])
    [entry] = manager._pool
    monkeypatch.setattr(entry.conn, "set_playlist", _refuse)
    monkeypatch.setattr(subplaylists, "get_manager", lambda: manager)
    client = server.app.test_client()

    answer = client.post("/api/subplaylists", json={"action": "clear_played", "id": cozy})

    assert (answer.status_code, answer.get_json()) == (
        503,
        {"ok": False, "error": "subplaylist_unavailable"},
    )


def test_a_metadata_write_on_a_dropped_connection_changes_nothing(
    fake_syncplay, make_manager, monkeypatch
):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    _wait_until(lambda: fake_syncplay.playlist(META) == [FORMAT_LINE, f"{cozy} Cozy"])
    before = manager.snapshot()
    monkeypatch.setattr(manager._meta_conn, "set_playlist", _refuse)

    assert _error(lambda: manager.create("Backlog")) == (409, "unavailable")
    assert manager.snapshot() == before
    assert manager._meta_pending == []


def test_a_lost_metadata_connection_forgets_unechoed_writes(fake_syncplay, make_manager):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    lines = [FORMAT_LINE, f"{cozy} Cozy"]
    _wait_until(lambda: fake_syncplay.playlist(META) == lines and not manager._meta_pending)
    lost = manager._meta_conn
    # Two own writes in flight, of which the server kept only the first.
    manager._meta_pending = [lines, [*lines, "999 Lost"]]

    lost._conn.close()
    _wait_until(lambda: manager._meta_conn is None)
    manager.tick()

    _wait_until(lambda: manager._meta_conn is not None and manager._meta_conn is not lost)
    _wait_until(lambda: manager.snapshot()["state"] == "ready")
    assert manager.snapshot()["lists"] == [{"id": cozy, "name": "Cozy"}]


def test_a_non_string_action_is_unknown(monkeypatch):
    manager = SubplaylistManager(main=lambda: None)
    monkeypatch.setattr(subplaylists, "get_manager", lambda: manager)

    answer = server.app.test_client().post("/api/subplaylists", json={"action": []})

    assert (answer.status_code, answer.get_json()) == (
        400,
        {"ok": False, "error": "unknown_action"},
    )


def test_a_peer_edit_in_a_viewed_sub_room_is_logged(fake_syncplay, make_manager):
    manager, main = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    room = sub_room(ROOM, cozy)
    fake_syncplay.set_playlist(room, ["a.mkv"])
    manager.set_view("stream-1", cozy)
    _wait_until(lambda: cozy in manager.snapshot()["contents"])

    fake_syncplay.set_playlist(room, ["a.mkv", "/srv/b.mkv"], user="peer")
    fake_syncplay.set_playlist(room, ["/srv/b.mkv"], user="Bob.knk_")

    _wait_until(lambda: len(main.log) == 3)
    assert main.log[1:] == ['peer added "b.mkv" to Cozy', 'Bob removed "a.mkv" from Cozy']


def test_the_topics_event_carries_a_stream_id_the_view_route_accepts(
    fake_syncplay, make_manager, monkeypatch
):
    hub = events.EventHub()
    hub.start()
    monkeypatch.setattr(events, "get_hub", lambda: hub)
    monkeypatch.setattr(events, "KEEPALIVE_S", 0.1)
    manager, _ = make_manager(fake_syncplay)
    monkeypatch.setattr(subplaylists, "get_manager", lambda: manager)
    client = server.app.test_client()

    response = client.get("/api/events", buffered=False)
    try:
        stream = _topics_event(response).get("stream")
        accepted = client.post("/api/subplaylists/view", json={"stream": stream, "list": None})
        unknown = client.post("/api/subplaylists/view", json={"stream": "nope", "list": None})
    finally:
        response.close()

    assert isinstance(stream, str)
    assert (accepted.status_code, accepted.get_json()) == (200, {"ok": True})
    assert (unknown.status_code, unknown.get_json()) == (
        404,
        {"ok": False, "error": "unknown_stream"},
    )


def _topics_event(response) -> dict:
    text = ""
    for chunk in response.response:
        text += chunk.decode() if isinstance(chunk, bytes) else chunk
        for block in text.split("\n\n")[:-1]:
            lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
            if lines.get("event") == "topics":
                return json.loads(lines["data"])
    pytest.fail(f"no topics event: {text!r}")


# Turn order of the played move


class FakeMetaConnection:
    def __init__(self, members: list[str], user: str | None) -> None:
        self.members = members
        self.user = user


def test_konkikai_members_are_sorted_case_insensitively_with_the_own_rank():
    manager = SubplaylistManager(main=lambda: None)
    manager._meta_conn = FakeMetaConnection(
        ["bob.knk", "Carl.knk", "alice.knk_", "Alice.knk"], "bob.knk"
    )

    assert manager.konkikai_members() == ["Alice.knk", "alice.knk_", "bob.knk", "Carl.knk"]
    assert manager.own_rank() == 2


@pytest.mark.parametrize(
    ("members", "user"),
    [([], "me.knk"), (["other.knk"], "me.knk"), (["me.knk"], None)],
    ids=["empty", "not-listed-yet", "no-name-yet"],
)
def test_the_own_rank_falls_back_to_zero(members, user):
    manager = SubplaylistManager(main=lambda: None)
    manager._meta_conn = FakeMetaConnection(members, user)

    assert manager.own_rank() == 0


def test_without_a_metadata_connection_there_are_no_members():
    manager = SubplaylistManager(main=lambda: None)

    assert manager.konkikai_members() == []
    assert manager.own_rank() == 0

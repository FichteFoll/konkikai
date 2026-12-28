"""``SubplaylistManager`` with real idle connections against the fake Syncplay server, and its routes."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator

import pytest
from fake_syncplay import FakeSyncplay, fake_syncplay_fixture  # ruff: ignore[unused-import]

from konkikai import subplaylists
from konkikai.subplaylists.entries import move_to_played
from konkikai.subplaylists.manager import (
    SETTLE_FALLBACK_S,
    SubplaylistError,
    SubplaylistManager,
    _editor,
)
from konkikai.subplaylists.metadata import FORMAT_LINE, PlayedRule, meta_room, sub_room
from konkikai.web import server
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
        "Created sub-playlist 'Cozy'",
        "Created sub-playlist 'Isekai backlog'",
        "Renamed sub-playlist 'Cozy' to 'Cozy picks'",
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
    assert "Deleted sub-playlist 'Cozy'" in main.log

    manager.restore(cozy, "Cozy", 0, ["a.mkv", "b.mkv"])

    _wait_until(
        lambda: fake_syncplay.playlist(META) == [FORMAT_LINE, f"{cozy} Cozy", f"{keep} Keep"]
    )
    _wait_until(lambda: _playlist(fake_syncplay, room) == ["a.mkv", "b.mkv"])
    assert "Restored sub-playlist 'Cozy'" in main.log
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
    _wait_until(lambda: "me removed 2 items from 'Cozy'" in main.log)
    assert "Cleared the played section of 'Cozy'" in main.log


# The connection pool


def _connected(fake: FakeSyncplay, room: str) -> bool:
    """Whether one of the manager's idle connections is in ``room``."""
    return any(name.startswith("me.knk") for name in _members(fake).get(room, []))


@pytest.mark.parametrize("persistent", [True, False], ids=["persistent", "non-persistent"])
def test_every_listed_sub_room_is_connected_without_a_view(make_server, make_manager, persistent):
    fake = make_server(persistent=persistent)
    manager, _ = make_manager(fake)
    _ready(manager)
    cozy, backlog = manager.create("Cozy"), manager.create("Backlog")
    fake.set_playlist(sub_room(ROOM, cozy), ["/media/Show - 01.mkv"])

    assert manager.snapshot()["loading"] == sorted([cozy, backlog])

    manager.tick()

    _wait_until(lambda: _connected(fake, sub_room(ROOM, cozy)))
    _wait_until(lambda: _connected(fake, sub_room(ROOM, backlog)))
    _wait_until(lambda: manager.snapshot()["loading"] == [])
    snapshot = manager.snapshot()
    assert snapshot["persistent"] is persistent
    assert set(snapshot["contents"]) == {cozy, backlog}
    assert snapshot["contents"][cozy]["playlist"] == ["/media/Show - 01.mkv"]
    assert set(snapshot["contents"][cozy]["displays"]) == {"/media/Show - 01.mkv"}


def test_lists_listed_and_unlisted_by_someone_else_are_followed(fake_syncplay, make_manager):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    peer_list = "917" if cozy != "917" else "918"
    peer_room = sub_room(ROOM, peer_list)
    # `create` does not wait for the server, where its write could still replace the peer's.
    _wait_until(lambda: _playlist(fake_syncplay, META) == [FORMAT_LINE, f"{cozy} Cozy"])

    fake_syncplay.set_playlist(META, [FORMAT_LINE, f"{cozy} Cozy", f"{peer_list} Peer list"])
    _wait_until(lambda: len(manager.snapshot()["lists"]) == 2)
    manager.tick()

    _wait_until(lambda: _connected(fake_syncplay, peer_room))

    fake_syncplay.set_playlist(META, [FORMAT_LINE, f"{cozy} Cozy"])
    _wait_until(lambda: len(manager.snapshot()["lists"]) == 1)
    manager.tick()

    _wait_until(lambda: not _connected(fake_syncplay, peer_room))
    assert _connected(fake_syncplay, sub_room(ROOM, cozy))


def test_an_unlisted_sub_room_stays_connected_while_an_action_holds_it(fake_syncplay, make_manager):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    manager.tick()
    _wait_until(lambda: _connected(fake_syncplay, sub_room(ROOM, cozy)))
    [entry] = [entry for entry in manager._pool if entry.list_id == cozy]
    with manager._lock:
        entry.busy += 1

    fake_syncplay.set_playlist(META, [FORMAT_LINE])
    _wait_until(lambda: not manager.snapshot()["lists"])
    manager.tick()
    assert entry in manager._pool
    assert _connected(fake_syncplay, sub_room(ROOM, cozy))

    with manager._lock:
        entry.busy -= 1
    manager.tick()
    _wait_until(lambda: not _connected(fake_syncplay, sub_room(ROOM, cozy)))
    assert entry not in manager._pool


def test_a_lost_sub_room_connection_is_reopened(fake_syncplay, make_manager):
    manager, _ = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    fake_syncplay.set_playlist(sub_room(ROOM, cozy), ["a.mkv"])
    manager._load(cozy)
    [old] = [entry for entry in manager._pool if entry.list_id == cozy]

    old.conn._conn.close()
    _wait_until(lambda: old not in manager._pool)
    manager.tick()

    _wait_until(lambda: any(entry.list_id == cozy for entry in manager._pool))
    [new] = [entry for entry in manager._pool if entry.list_id == cozy]
    assert new is not old
    _wait_until(lambda: cozy in manager.snapshot()["contents"])
    assert manager.snapshot()["contents"][cozy]["playlist"] == ["a.mkv"]


def test_a_changed_main_room_closes_every_connection(fake_syncplay, make_manager):
    manager, main = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    manager.tick()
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
    manager.tick()
    _wait_until(lambda: sub_room(ROOM, cozy) in _members(fake_syncplay))

    main.settled = False
    manager.tick()
    time.sleep(0.1)

    assert manager.snapshot()["state"] == "ready"
    assert _members(fake_syncplay) == {META: ["me.knk"], sub_room(ROOM, cozy): [f"me.knk{cozy}"]}


def test_idle_names_carry_the_list_id_within_the_servers_name_limit(fake_syncplay, make_manager):
    manager, main = make_manager(fake_syncplay, name="Anonymous12")
    main.features["maxUsernameLength"] = 16
    _ready(manager)
    cozy = manager.create("Cozy")
    manager.tick()
    _wait_until(lambda: sub_room(ROOM, cozy) in _members(fake_syncplay))

    assert _members(fake_syncplay) == {
        META: ["Anonymous12.knk"],
        sub_room(ROOM, cozy): [f"Anonymous.knk{cozy}"],
    }


@pytest.mark.parametrize(
    ("user", "editor"),
    [
        ("Bob.knk", "Bob"),
        ("Bob.knk_", "Bob"),
        ("Bob.knk616", "Bob"),
        ("Bob.knk616__", "Bob"),
        ("Bob_", "Bob_"),
        (None, "Someone"),
    ],
)
def test_the_editor_is_named_without_the_idle_suffix(user, editor):
    assert _editor(user) == editor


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
    manager.tick()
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
    lines = [FORMAT_LINE, f"{cozy} Cozy"]
    _wait_until(lambda: fake_syncplay.playlist(META) == lines and not manager._meta_pending)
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


def test_a_peer_edit_in_a_sub_room_is_logged(fake_syncplay, make_manager):
    manager, main = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    room = sub_room(ROOM, cozy)
    fake_syncplay.set_playlist(room, ["a.mkv"])
    manager.tick()
    _wait_until(lambda: cozy in manager.snapshot()["contents"])

    fake_syncplay.set_playlist(room, ["a.mkv", "/srv/b.mkv"], user="peer")
    fake_syncplay.set_playlist(room, ["/srv/b.mkv"], user=f"Bob.knk{cozy}_")

    _wait_until(lambda: len(main.log) == 3)
    assert main.log[1:] == ["peer added 'b.mkv' to 'Cozy'", "Bob removed 'a.mkv' from 'Cozy'"]


# The authors of own writes in a sub-room

AKI = "aki (AniList)"
REN = "ren (AniList)"


def _add(*paths: str) -> list[dict]:
    return [{"op": "add", "paths": list(paths)}]


def _remove(*paths: str) -> list[dict]:
    return [{"op": "remove", "paths": list(paths)}]


def _joined_list(
    fake: FakeSyncplay, manager: SubplaylistManager, main: FakeMain, files: list[str]
) -> str:
    """A list ``Cozy`` holding ``files``, whose connection has seen them; empties the log."""
    list_id = manager.create("Cozy")
    fake.set_playlist(sub_room(ROOM, list_id), files)
    manager.tick()
    _wait_until(lambda: any(entry.seen_files == files for entry in manager._pool))
    main.log.clear()
    return list_id


def _before_next_write(
    monkeypatch, fake: FakeSyncplay, room: str, action: Callable[[], object]
) -> None:
    """Run ``action`` when the server receives the next write of ``room``, before it is handled."""
    handle = fake._set_playlist_by
    actions = [action]

    def handle_after_action(watcher, files: list[str]) -> None:
        if watcher.room == room and actions:
            actions.pop()()
        handle(watcher, files)

    monkeypatch.setattr(fake, "_set_playlist_by", handle_after_action)


def test_a_peer_change_between_a_write_and_its_echo_keeps_the_author(
    fake_syncplay, make_manager, monkeypatch
):
    manager, main = make_manager(fake_syncplay)
    _ready(manager)
    cozy = _joined_list(fake_syncplay, manager, main, ["a.mkv"])
    room = sub_room(ROOM, cozy)
    _before_next_write(
        monkeypatch,
        fake_syncplay,
        room,
        lambda: fake_syncplay.set_playlist(room, ["a.mkv", "p.mkv"], user="aki"),
    )

    manager.apply_list_ops(cozy, _add("x.mkv"), actor=AKI)

    # The own write was made without the peer's entry, and so removes it again.
    _wait_until(lambda: len(main.log) >= 3)
    assert main.log == [
        "aki added 'p.mkv' to 'Cozy'",
        "aki (AniList) removed 'p.mkv' from 'Cozy'",
        "aki (AniList) added 'x.mkv' to 'Cozy'",
    ]


@pytest.mark.parametrize(
    ("suffix", "editor"),
    [(None, "bob"), ("_", "me")],
    ids=["another-name", "another-konkikai-of-the-same-name"],
)
def test_an_identical_peer_change_is_logged_under_the_peers_name(
    fake_syncplay, make_manager, monkeypatch, suffix, editor
):
    manager, main = make_manager(fake_syncplay)
    _ready(manager)
    cozy = _joined_list(fake_syncplay, manager, main, ["a.mkv"])
    room = sub_room(ROOM, cozy)
    peer = f"me.knk{cozy}{suffix}" if suffix else "bob"
    _before_next_write(
        monkeypatch,
        fake_syncplay,
        room,
        lambda: fake_syncplay.set_playlist(room, ["a.mkv", "x.mkv"], user=peer),
    )

    manager.apply_list_ops(cozy, _add("x.mkv"), actor=AKI)
    # Its line shows that the echo before it, which changed nothing, was handled.
    manager.apply_list_ops(cozy, _remove("a.mkv"), actor=REN)

    _wait_until(lambda: len(main.log) >= 2)
    assert main.log == [
        f"{editor} added 'x.mkv' to 'Cozy'",
        "ren (AniList) removed 'a.mkv' from 'Cozy'",
    ]


def test_pending_writes_keep_their_own_authors(fake_syncplay, make_manager, monkeypatch):
    manager, main = make_manager(fake_syncplay)
    _ready(manager)
    cozy = _joined_list(fake_syncplay, manager, main, [])
    all_written = threading.Event()
    _before_next_write(
        monkeypatch, fake_syncplay, sub_room(ROOM, cozy), lambda: all_written.wait(WAIT_S)
    )

    manager.apply_list_ops(cozy, _add("a.mkv"), actor=AKI)
    manager.apply_list_ops(cozy, _add("b.mkv"))
    manager.apply_list_ops(cozy, _add("c.mkv"), actor=REN)
    # Back to the contents of the first write.
    manager.apply_list_ops(cozy, _remove("b.mkv", "c.mkv"))
    all_written.set()

    _wait_until(lambda: len(main.log) >= 4)
    assert main.log == [
        "aki (AniList) added 'a.mkv' to 'Cozy'",
        "me added 'b.mkv' to 'Cozy'",
        "ren (AniList) added 'c.mkv' to 'Cozy'",
        "me removed 2 items from 'Cozy'",
    ]


REJECTED = "The server rejected the change of sub-playlist 'Cozy', probably because the playlist is too long"


def test_a_rejected_write_does_not_pass_its_author_on(make_server, make_manager):
    fake = make_server(max_items=2)
    manager, main = make_manager(fake)
    _ready(manager)
    cozy = _joined_list(fake, manager, main, ["a.mkv"])

    manager.apply_list_ops(cozy, _add("b.mkv", "c.mkv"), actor=AKI)
    _wait_until(lambda: main.log == [REJECTED])
    fake.max_items = 3
    manager.apply_list_ops(cozy, _add("b.mkv", "c.mkv"))

    _wait_until(lambda: len(main.log) >= 2)
    assert main.log == [REJECTED, "me added 2 items to 'Cozy'"]


def test_a_rejected_quiet_write_leaves_the_author_of_a_later_one(
    make_server, make_manager, monkeypatch
):
    fake = make_server(max_items=2)
    manager, main = make_manager(fake)
    _ready(manager)
    cozy = _joined_list(fake, manager, main, ["a.mkv", "b.mkv"])
    both_written = threading.Event()
    _before_next_write(monkeypatch, fake, sub_room(ROOM, cozy), lambda: both_written.wait(WAIT_S))

    # As a played move does, whose new markers can make the list too long.
    with manager._editing(cozy) as held:
        held.write(["a.mkv", "b.mkv", "c.mkv"], quiet=True)
    manager.apply_list_ops(cozy, _remove("b.mkv", "c.mkv"), actor=AKI)
    both_written.set()

    _wait_until(lambda: len(main.log) >= 2)
    assert main.log == [REJECTED, "aki (AniList) removed 'b.mkv' from 'Cozy'"]


def test_log_messages_name_the_sub_playlist_of_a_room(fake_syncplay, make_manager, caplog):
    # `configure_logging` gives every module logger a level of its own.
    for module in ("idle", "manager"):
        caplog.set_level(logging.DEBUG, logger=f"konkikai.subplaylists.{module}")
    manager, _main = make_manager(fake_syncplay)
    _ready(manager)
    cozy = manager.create("Cozy")
    room = sub_room(ROOM, cozy)
    manager.tick()
    _wait_until(lambda: cozy in manager.snapshot()["contents"])
    described = f"'{room}' ('Cozy')"

    assert f"starting a connection to sub-room {described}" in caplog.messages
    assert any(f"joins room {described} on" in message for message in caplog.messages)
    assert any(
        f"joins room '{meta_room(ROOM)}' (sub-playlist metadata) on" in message
        for message in caplog.messages
    )

    manager.delete(cozy)

    # The name is still known when the deleted list's room is cleared.
    assert f"writing sub-playlist {described}: 0 lines" in caplog.messages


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

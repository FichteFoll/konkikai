"""``POST /api/syncplay_playlist`` with ops on sub-playlists, through the manager on the fake server."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fake_syncplay import FakeSyncplay, fake_syncplay_fixture  # ruff: ignore[unused-import]
from test_subplaylists_manager import Clock, FakeMain, _ready, _wait_until

from konkikai import subplaylists
from konkikai.anilist import sessions as anilist_sessions
from konkikai.subplaylists.entries import move_to_played
from konkikai.subplaylists.manager import SubplaylistManager
from konkikai.subplaylists.metadata import sub_room
from konkikai.syncplay.playlist_ops import apply_ops, normalize_playlist
from konkikai.web import notifications, server
from konkikai.web.dual_server import ENV_KEY

ROOM = "R"


class OpsMain(FakeMain):
    """A main connection that applies and records its ops like ``SyncplayConnection``."""

    def __init__(self, fake: FakeSyncplay) -> None:
        super().__init__(fake, ROOM, "me", settled=True)
        self.ops: list[list] = []
        self.actors: list[str | None] = []

    def apply_playlist_ops(self, ops: list, *, actor: str | None = None) -> list[str]:
        self.ops.append(ops)
        self.actors.append(actor)
        files, _ = apply_ops(self.playlist, ops)
        self.playlist = normalize_playlist(files)
        return list(self.playlist)


class Room:
    def __init__(self, fake: FakeSyncplay, manager: SubplaylistManager, main: OpsMain) -> None:
        self.fake = fake
        self.manager = manager
        self.main = main
        self.client = server.app.test_client()

    def create(self, name: str, files: list[str] | None = None) -> str:
        list_id = self.manager.create(name)
        _wait_until(lambda: name in [item["name"] for item in self.manager.snapshot()["lists"]])
        if files is not None:
            self.fake.set_playlist(sub_room(ROOM, list_id), files)
        return list_id

    def files(self, list_id: str) -> list[str]:
        room = sub_room(ROOM, list_id)
        return self.fake.playlist(room) if room in self.fake.rooms() else []

    def post(self, ops: list, browser: str | None = None) -> tuple[int, dict[str, Any]]:
        headers = {"X-Client-Id": browser} if browser else {}
        response = self.client.post("/api/syncplay_playlist", json={"ops": ops}, headers=headers)
        return response.status_code, response.get_json()

    def act(
        self, action: str, browser: str, *, listener: str = "lan", **body: Any
    ) -> dict[str, Any]:
        response = self.client.post(
            "/api/subplaylists",
            json={"action": action, **body},
            headers={"X-Client-Id": browser},
            environ_base={ENV_KEY: listener},
        )
        assert response.status_code == 200, response.json
        return response.get_json()

    def wait_for_log(self, *expected: str) -> None:
        """Wait for exactly these lines, in any order, besides the ones about ``create``."""

        def lines() -> list[str]:
            return sorted(line for line in self.main.log if not line.startswith("Created "))

        _wait_until(lambda: len(lines()) >= len(expected))
        assert lines() == sorted(expected)

    def sub_writes(self) -> list[list[str]]:
        """The playlists the sub-room connections sent."""
        return [
            msg["Set"]["playlistChange"]["files"]
            for name in list(self.fake._received)
            if re.fullmatch(r"me\.knk\d+_*", name)
            for msg in self.fake.received(name)
            if "playlistChange" in msg.get("Set", {})
        ]


@pytest.fixture
def room(fake_syncplay, monkeypatch) -> Iterator[Room]:
    main = OpsMain(fake_syncplay)
    manager = SubplaylistManager(main=lambda: main, clock=Clock())
    monkeypatch.setattr(subplaylists, "get_manager", lambda: manager)
    monkeypatch.setattr(server, "_sp", lambda: main)
    _ready(manager)
    yield Room(fake_syncplay, manager, main)
    manager.stop()


def test_ops_with_a_list_change_only_that_sub_room(room):
    cozy = room.create("Cozy", ["a.mkv", "b.mkv"])
    backlog = room.create("Backlog", ["x.mkv"])
    room.main.playlist = ["m.mkv"]

    status, answer = room.post(
        [
            {"op": "add", "paths": ["c.mkv"], "list": cozy},
            {"op": "remove", "paths": ["a.mkv"], "list": cozy},
            {"op": "move_paths", "paths": ["c.mkv"], "to": 0, "list": cozy},
        ]
    )

    assert status == 200
    assert answer == {
        "message": "Playlist updated successfully",
        "playlist": ["m.mkv"],
        "lists": {cozy: ["c.mkv", "b.mkv"]},
    }
    _wait_until(lambda: room.files(cozy) == ["c.mkv", "b.mkv"])
    # Consecutive ops of one list are one write.
    assert room.sub_writes() == [["c.mkv", "b.mkv"]]
    assert room.files(backlog) == ["x.mkv"]
    assert room.main.ops == []


def test_a_body_without_lists_reaches_the_main_connection_unchanged(room):
    cozy = room.create("Cozy", ["/srv/a.mkv"])
    room.main.playlist = ["/media/a.mkv", "b.mkv"]
    ops = [{"op": "remove", "paths": ["/media/a.mkv"]}]

    status, answer = room.post(ops)

    assert (status, answer) == (
        200,
        {"message": "Playlist updated successfully", "playlist": ["b.mkv"]},
    )
    assert room.main.ops == [ops]
    assert room.files(cozy) == ["/srv/a.mkv"]


def test_send_back_removes_from_main_and_appends_only_missing_entries(room):
    cozy = room.create("Cozy", ["/srv/a.mkv"])
    room.main.playlist = ["/media/a.mkv", "/media/b.mkv", "c.mkv"]

    status, answer = room.post(
        [{"op": "send_back", "to": cozy, "paths": ["/media/a.mkv", "/media/b.mkv"]}]
    )

    assert status == 200
    assert answer["playlist"] == ["c.mkv"]
    assert answer["lists"] == {cozy: ["/srv/a.mkv", "/media/b.mkv"]}
    _wait_until(lambda: room.files(cozy) == ["/srv/a.mkv", "/media/b.mkv"])
    assert room.main.ops == [[{"op": "remove", "paths": ["/media/a.mkv", "/media/b.mkv"]}]]


def test_send_back_to_an_unknown_list_leaves_main_unchanged(room):
    cozy = room.create("Cozy")
    unknown = "999" if cozy != "999" else "998"
    room.main.playlist = ["a.mkv"]

    status, answer = room.post([{"op": "send_back", "to": unknown, "paths": ["a.mkv"]}])

    assert (status, answer) == (404, {"error": "unknown_list"})
    assert room.main.ops == []
    assert room.main.playlist == ["a.mkv"]


def test_move_to_removes_from_the_source_and_skips_what_the_target_has(room):
    cozy = room.create("Cozy", ["a.mkv", "/media/b.mkv"])
    backlog = room.create("Backlog", ["/srv/b.mkv"])

    status, answer = room.post(
        [{"op": "move_to", "to": backlog, "paths": ["a.mkv", "/media/b.mkv"], "list": cozy}]
    )

    assert status == 200
    assert answer["lists"] == {cozy: [], backlog: ["/srv/b.mkv", "a.mkv"]}
    _wait_until(lambda: room.files(backlog) == ["/srv/b.mkv", "a.mkv"])
    _wait_until(lambda: room.files(cozy) == [])
    assert room.main.ops == []


def test_copy_to_appends_the_missing_entries_and_keeps_the_source(room):
    cozy = room.create("Cozy", ["a.mkv", "b.mkv"])
    backlog = room.create("Backlog", ["/srv/b.mkv"])
    room.main.playlist = ["m.mkv"]

    from_sub = room.post(
        [{"op": "copy_to", "to": backlog, "paths": ["a.mkv", "b.mkv"], "list": cozy}]
    )
    from_main = room.post([{"op": "copy_to", "to": cozy, "paths": ["m.mkv"]}])

    assert from_sub == (
        200,
        {
            "message": "Playlist updated successfully",
            "playlist": ["m.mkv"],
            "lists": {backlog: ["/srv/b.mkv", "a.mkv"]},
        },
    )
    assert from_main[0] == 200
    assert from_main[1]["lists"] == {cozy: ["a.mkv", "b.mkv", "m.mkv"]}
    _wait_until(lambda: room.files(cozy) == ["a.mkv", "b.mkv", "m.mkv"])
    assert room.main.playlist == ["m.mkv"]
    assert room.main.ops == []


def test_a_moved_group_takes_its_markers_along_without_hyphen_clashes(room):
    start, end = "-" * 25 + "[Friday]" + "-" * 25, "-" * 25 + "[/Friday]" + "-" * 26
    clash = "-" * 25 + "[Other]" + "-" * 25
    cozy = room.create("Cozy", [clash, "x.mkv", "-" * 25 + "[/Other]" + "-" * 26])
    room.main.playlist = ["m.mkv", start, "a.mkv", "b.mkv", end]

    status, answer = room.post(
        [{"op": "send_back", "to": cozy, "paths": [start, "a.mkv", "b.mkv", end]}]
    )

    assert status == 200
    assert answer["playlist"] == ["m.mkv"]
    moved = answer["lists"][cozy]
    assert moved[3:] == [moved[3], "a.mkv", "b.mkv", moved[6]]
    assert "[Friday]" in moved[3]
    assert "[/Friday]" in moved[6]
    hyphens = [line.count("-") for line in moved if line.startswith("-")]
    assert len(hyphens) == len(set(hyphens))


def test_remove_everywhere_removes_from_main_and_every_sub_playlist(room):
    played = move_to_played(["c.mkv", "/srv/a.mkv"], "/srv/a.mkv")
    cozy = room.create("Cozy", played)
    backlog = room.create("Backlog", ["b.mkv", "a.mkv", "d.mkv"])
    room.main.playlist = ["x.mkv", "/media/a.mkv", "b.mkv"]

    status, answer = room.post([{"op": "remove_everywhere", "paths": ["/media/a.mkv", "b.mkv"]}])

    assert status == 200
    assert answer["playlist"] == ["x.mkv"]
    assert answer["removed"] == [
        {"list": "main", "index": 1, "path": "/media/a.mkv"},
        {"list": "main", "index": 2, "path": "b.mkv"},
        {"list": cozy, "index": 1, "path": "/srv/a.mkv"},
        {"list": backlog, "index": 0, "path": "b.mkv"},
        {"list": backlog, "index": 1, "path": "a.mkv"},
    ]
    assert answer["lists"] == {
        cozy: [played[0], played[2], "c.mkv"],
        backlog: ["d.mkv"],
    }
    _wait_until(lambda: room.files(cozy) == [played[0], played[2], "c.mkv"])
    _wait_until(lambda: room.files(backlog) == ["d.mkv"])


def test_unknown_lists_and_misplaced_ops_are_rejected(room):
    cozy = room.create("Cozy", ["a.mkv"])
    unknown = "999" if cozy != "999" else "998"

    assert room.post([{"op": "add", "paths": ["b.mkv"], "list": unknown}]) == (
        404,
        {"error": "unknown_list"},
    )
    assert room.post([{"op": "send_back", "to": cozy, "paths": ["a.mkv"], "list": cozy}]) == (
        400,
        {"error": "invalid_op"},
    )
    assert room.post([{"op": "remove_everywhere", "paths": ["a.mkv"], "list": cozy}]) == (
        400,
        {"error": "invalid_op"},
    )
    assert room.post([{"op": "move_to", "to": cozy, "paths": ["a.mkv"]}]) == (
        400,
        {"error": "invalid_op"},
    )
    assert room.files(cozy) == ["a.mkv"]
    assert room.main.ops == []


def test_ops_on_a_sub_list_need_ready_sub_playlists(fake_syncplay, monkeypatch):
    main = OpsMain(fake_syncplay)
    manager = SubplaylistManager(main=lambda: main, clock=Clock())
    monkeypatch.setattr(subplaylists, "get_manager", lambda: manager)
    monkeypatch.setattr(server, "_sp", lambda: main)
    client = server.app.test_client()

    response = client.post(
        "/api/syncplay_playlist", json={"ops": [{"op": "add", "paths": ["a"], "list": "042"}]}
    )

    assert (response.status_code, response.get_json()) == (409, {"error": "unavailable"})


def test_ops_wait_for_the_sub_playlists_to_follow_a_new_main_connection(room, monkeypatch):
    cozy = room.create("Cozy", ["a.mkv"])
    room.main.playlist = ["a.mkv"]
    # The main connection was replaced; the manager follows on its next tick.
    monkeypatch.setattr(server, "_sp", lambda: OpsMain(room.fake))

    status, answer = room.post([{"op": "send_back", "to": cozy, "paths": ["a.mkv"]}])

    assert (status, answer) == (409, {"error": "unavailable"})
    assert room.main.ops == []
    assert room.files(cozy) == ["a.mkv"]


def test_a_rejected_sub_playlist_change_is_logged_and_published(make_server, monkeypatch):
    fake = make_server(max_items=2)
    main = OpsMain(fake)
    manager = SubplaylistManager(main=lambda: main, clock=Clock())
    monkeypatch.setattr(subplaylists, "get_manager", lambda: manager)
    monkeypatch.setattr(server, "_sp", lambda: main)
    published: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        notifications, "publish", lambda kind, payload, **_: published.append((kind, payload))
    )
    try:
        _ready(manager)
        room = Room(fake, manager, main)
        cozy = room.create("Cozy")

        status, _ = room.post([{"op": "add", "paths": ["a", "b", "c"], "list": cozy}])

        line = (
            "The server rejected the change of sub-playlist 'Cozy',"
            " probably because the playlist is too long"
        )
        _wait_until(lambda: line in main.log)
        assert status == 200
        assert published == [("playlist_rejected", {"room": sub_room(ROOM, cozy), "message": line})]
        assert room.files(cozy) == []
    finally:
        manager.stop()


def test_an_own_edit_is_logged_with_the_main_name(room):
    cozy = room.create("Cozy", ["a.mkv"])

    room.post([{"op": "add", "paths": ["/media/x.mkv"], "list": cozy}])

    _wait_until(lambda: "me added 'x.mkv' to 'Cozy'" in room.main.log)


@pytest.fixture
def phone() -> str:
    """The client id of a browser logged in to AniList as ``aki``."""
    anilist_sessions.set_browser(
        "phone", {"access_token": "t", "user_id": 1, "username": "aki", "local": False}
    )
    return "phone"


def test_an_edit_of_a_sub_playlist_names_the_anilist_user(room, phone):
    cozy = room.create("Cozy", ["a.mkv"])

    room.post([{"op": "add", "paths": ["/media/x.mkv"], "list": cozy}], phone)

    room.wait_for_log("aki (AniList) added 'x.mkv' to 'Cozy'")


def test_a_main_group_next_to_a_sub_playlist_group_names_the_anilist_user(room, phone):
    cozy = room.create("Cozy", ["a.mkv"])

    room.post(
        [
            {"op": "add", "paths": ["m.mkv"], "list": "main"},
            {"op": "remove", "paths": ["a.mkv"], "list": cozy},
        ],
        phone,
    )

    assert room.main.actors == ["aki (AniList)"]
    room.wait_for_log("aki (AniList) removed 'a.mkv' from 'Cozy'")


def test_send_back_names_the_anilist_user_in_both_playlists(room, phone):
    cozy = room.create("Cozy", ["a.mkv"])
    room.main.playlist = ["b.mkv"]

    room.post([{"op": "send_back", "to": cozy, "paths": ["b.mkv"]}], phone)

    assert room.main.actors == ["aki (AniList)"]
    room.wait_for_log("aki (AniList) added 'b.mkv' to 'Cozy'")


def test_remove_everywhere_names_the_anilist_user_in_every_playlist(room, phone):
    cozy = room.create("Cozy", ["a.mkv", "b.mkv"])
    backlog = room.create("Backlog", ["a.mkv", "c.mkv"])
    room.main.playlist = ["a.mkv"]

    _, answer = room.post([{"op": "remove_everywhere", "paths": ["a.mkv"]}], phone)

    assert set(answer["lists"]) == {cozy, backlog}
    assert room.main.actors == ["aki (AniList)"]
    room.wait_for_log(
        "aki (AniList) removed 'a.mkv' from 'Cozy'",
        "aki (AniList) removed 'a.mkv' from 'Backlog'",
    )


def test_move_to_names_the_anilist_user_in_both_lists(room, phone):
    cozy = room.create("Cozy", ["a.mkv", "b.mkv"])
    backlog = room.create("Backlog", ["c.mkv"])

    room.post([{"op": "move_to", "to": backlog, "paths": ["a.mkv"], "list": cozy}], phone)

    room.wait_for_log(
        "aki (AniList) removed 'a.mkv' from 'Cozy'",
        "aki (AniList) added 'a.mkv' to 'Backlog'",
    )


def test_copy_to_names_the_anilist_user(room, phone):
    cozy = room.create("Cozy", ["a.mkv"])
    backlog = room.create("Backlog", ["c.mkv"])

    room.post([{"op": "copy_to", "to": backlog, "paths": ["a.mkv"], "list": cozy}], phone)

    room.wait_for_log("aki (AniList) added 'a.mkv' to 'Backlog'")


def test_the_actions_name_the_anilist_user(room, phone):
    cozy = room.act("create", phone, name="Cozy")["id"]
    room.act("rename", phone, id=cozy, name="Cozy picks")
    deleted = room.act("delete", phone, id=cozy)
    room.act("restore", phone, id=cozy, name=deleted["name"], index=0, playlist=[])

    assert room.main.log == [
        "aki (AniList) created sub-playlist 'Cozy'",
        "aki (AniList) renamed sub-playlist 'Cozy' to 'Cozy picks'",
        "aki (AniList) deleted sub-playlist 'Cozy picks'",
        "aki (AniList) restored sub-playlist 'Cozy picks'",
    ]


def test_the_actions_of_the_host_ui_name_the_room_user(room, phone):
    cozy = room.act("create", phone, listener="local", name="Cozy")["id"]
    room.act("rename", phone, listener="local", id=cozy, name="Cozy picks")

    assert room.main.log == [
        "me created sub-playlist 'Cozy'",
        "me renamed sub-playlist 'Cozy' to 'Cozy picks'",
    ]


def test_clearing_the_played_section_names_the_anilist_user(room, phone):
    cozy = room.create("Cozy", move_to_played(["a.mkv", "c.mkv"], "a.mkv"))

    room.act("clear_played", phone, id=cozy)

    # The echo of the write logs the diff as well.
    room.wait_for_log(
        "aki (AniList) cleared the played section of 'Cozy'",
        "aki (AniList) removed 2 items from 'Cozy'",
    )


def test_a_write_keeps_an_earlier_own_write_whose_echo_is_late(room, monkeypatch):
    """The echo of an older write must not become the base of the next read-modify-write."""
    cozy = room.create("Cozy", [])
    target = sub_room(ROOM, cozy)
    room.manager.apply_list_ops(cozy, [])
    gates = [threading.Event(), threading.Event()]
    seen: list[list[str]] = []
    original: Callable[..., None] = room.fake._set_playlist_by

    def gated(watcher, files: list[str]) -> None:
        if watcher.room == target:
            seen.append(files)
            if len(seen) <= len(gates):
                gates[len(seen) - 1].wait(5)
        original(watcher, files)

    monkeypatch.setattr(room.fake, "_set_playlist_by", gated)
    try:
        assert room.manager.apply_list_ops(cozy, [{"op": "add", "paths": ["a.mkv"]}]) == ["a.mkv"]
        second = room.manager.apply_list_ops(cozy, [{"op": "add", "paths": ["b.mkv"]}])
        assert second == ["a.mkv", "b.mkv"]
        # The first write's echo arrives; the second's is held back by the server.
        gates[0].set()
        _wait_until(lambda: "me added 'a.mkv' to 'Cozy'" in room.main.log)

        third = room.manager.apply_list_ops(cozy, [{"op": "add", "paths": ["c.mkv"]}])
    finally:
        for gate in gates:
            gate.set()

    assert third == ["a.mkv", "b.mkv", "c.mkv"]
    _wait_until(lambda: room.files(cozy) == ["a.mkv", "b.mkv", "c.mkv"])


@pytest.fixture
def make_server() -> Iterator[Callable[..., FakeSyncplay]]:
    servers: list[FakeSyncplay] = []

    def make(**options) -> FakeSyncplay:
        servers.append(FakeSyncplay(**options))
        return servers[-1]

    yield make
    for fake in servers:
        fake.close()

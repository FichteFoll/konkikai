"""Names in the room log, from the request that changes something to the log line."""

from __future__ import annotations

from typing import Any

import pytest
from test_syncplay_push import IdleThread, RecordingConnection

import konkikai
from konkikai.anilist import sessions as anilist_sessions
from konkikai.syncplay import client as syncplay_client
from konkikai.syncplay.client import SyncplayConnection
from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY


class Room:
    """A main connection in a room, whose server echoes every write under its name."""

    def __init__(self, conn: SyncplayConnection) -> None:
        self.conn = conn
        self.client = server.app.test_client()

    def post(self, path: str, body: dict[str, Any], browser: str | None, listener: str) -> None:
        headers = {"X-Client-Id": browser} if browser else {}
        response = self.client.post(
            path, json=body, headers=headers, environ_base={ENV_KEY: listener}
        )
        assert response.status_code == 200, response.json

    def echo(self) -> list[str]:
        """Answer the sent playlists and indices; returns the log lines this caused."""
        sent, self.conn.connection.sent = self.conn.connection.sent, []
        before = len(self.conn.get_log())
        for message in sent:
            changes = {
                key: {**value, "user": "me"}
                for key, value in message.get("Set", {}).items()
                if key in {"playlistChange", "playlistIndex"}
            }
            self.conn._process_message({"Set": changes})
        return [line.split("] ", 1)[1] for line in self.conn.get_log()[before:]]


@pytest.fixture
def room(monkeypatch) -> Room:
    monkeypatch.setattr(syncplay_client.threading, "Thread", IdleThread)
    conn = SyncplayConnection("127.0.0.1:1", "room", "me")
    conn.connection = RecordingConnection()
    monkeypatch.setattr(conn, "_advertise_file_and_ready", lambda *a, **k: None)
    monkeypatch.setattr(konkikai, "syncplay_connection", conn)
    conn._process_message(
        {
            "Set": {
                "playlistChange": {"user": "bob", "files": ["a.mkv", "b.mkv"]},
                "playlistIndex": {"user": "bob", "index": 0},
            }
        }
    )
    return Room(conn)


@pytest.fixture(autouse=True)
def logins() -> None:
    """``aki`` on a phone in the LAN, ``mio`` in the host UI."""
    for browser, user_id, username, local in [
        ("phone", 1, "aki", False),
        ("host", 2, "mio", True),
    ]:
        anilist_sessions.set_browser(
            browser,
            {"access_token": "t", "user_id": user_id, "username": username, "local": local},
        )


@pytest.mark.parametrize(
    ("browser", "listener", "name"),
    [
        ("phone", "lan", "aki (AniList)"),
        ("host", "local", "me"),
        ("host-after-restart", "local", "me"),
        ("tablet", "lan", "me"),
        (None, "lan", "me"),
        (None, "local", "me"),
    ],
)
@pytest.mark.parametrize(
    "body",
    [
        {"ops": [{"op": "add", "paths": ["x.mkv"]}]},
        {"playlist": ["a.mkv", "b.mkv", "x.mkv"]},
    ],
    ids=["ops", "playlist"],
)
def test_a_playlist_edit_names_the_anilist_user_of_a_remote_browser(
    room, body, browser, listener, name
):
    room.post("/api/syncplay_playlist", body, browser, listener)

    assert room.echo() == [f"{name} added 'x.mkv' to the playlist"]


@pytest.mark.parametrize(
    ("op", "change"),
    [
        ({"op": "remove", "paths": ["b.mkv"]}, "removed 'b.mkv' from the playlist"),
        ({"op": "move_paths", "paths": ["b.mkv"], "to": 0}, "moved 'b.mkv' from position 2 to 1"),
    ],
    ids=["remove", "move"],
)
def test_removing_and_moving_entries_name_the_anilist_user_too(room, op, change):
    room.post("/api/syncplay_playlist", {"ops": [op]}, "phone", "lan")

    assert room.echo() == [f"aki (AniList) {change}"]


def test_a_selection_in_the_host_ui_names_the_room_user(room):
    room.post("/api/syncplay_set_index", {"index": 1}, "host", "local")

    assert room.echo() == ["me changed the playlist selection to 'b.mkv'"]


def test_a_request_without_a_client_id_leaves_the_host_login_in_place(room):
    room.post(
        "/api/syncplay_playlist", {"ops": [{"op": "remove", "paths": ["b.mkv"]}]}, None, "local"
    )

    assert room.echo() == ["me removed 'b.mkv' from the playlist"]
    assert anilist_sessions.get_browser("host")["username"] == "mio"


def test_a_selection_names_the_anilist_user_of_the_browser(room):
    room.post("/api/syncplay_set_index", {"index": 1}, "phone", "lan")

    assert room.echo() == ["aki (AniList) changed the playlist selection to 'b.mkv'"]


def test_an_unreadable_session_store_does_not_fail_the_edit(room, monkeypatch):
    def fail(browser: str) -> None:
        raise OSError("read-only file system")

    # Looking up a login can write the store, to drop expired ones.
    monkeypatch.setattr(anilist_sessions, "get_browser", fail)

    room.post(
        "/api/syncplay_playlist",
        {"ops": [{"op": "add", "paths": ["x.mkv"]}]},
        "phone",
        "lan",
    )

    assert room.echo() == ["me added 'x.mkv' to the playlist"]

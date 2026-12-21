"""Switching the Syncplay server and room through `/api/syncplay_room`."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

import konkikai
from konkikai.syncplay.client import SyncplayConnection
from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY

CONFIG = """\
[syncplay]
server = "syncplay.pl:8999"
room = "lobby"
saved_rooms = ["a"]
saved_servers = ["syncplay.pl:8999"]
"""

LOCAL = {ENV_KEY: "local"}


class _FakeConnection:
    def __init__(self, server_address: str = "syncplay.pl:8999") -> None:
        self.server = server_address
        self.room = "lobby"
        self.name = "me"
        self.calls: list[tuple[str, str | None]] = []

    def connected(self) -> bool:
        return True

    def switch_room(self, room: str, server: str | None = None) -> dict:
        self.calls.append((room, server))
        if server:
            self.server = server
        self.room = room
        return {"ok": True, "room": room, "connected": True, "server": server}


@pytest.fixture
def config_file(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(CONFIG, encoding="utf-8")
    monkeypatch.setenv("KONKIKAI_CONFIG", str(path))
    return path


@pytest.fixture
def fake(monkeypatch) -> _FakeConnection:
    connection = _FakeConnection()
    monkeypatch.setattr(server, "_sp", lambda: connection)
    return connection


def _syncplay_table(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))["syncplay"]


def test_switch_room_changes_server(monkeypatch):
    connection = SyncplayConnection("127.0.0.1:1", "a", "me")
    monkeypatch.setattr(connection, "_teardown_connection", lambda: None)
    monkeypatch.setattr(connection, "start", lambda: None)

    result = connection.switch_room("b", server="example.org:8999")

    assert connection.server == "example.org:8999"
    assert connection.room == "b"
    assert result["server"] == "example.org:8999"


def test_room_route_switches_server(config_file: Path, fake: _FakeConnection):
    client = server.app.test_client()

    response = client.post(
        "/api/syncplay_room", json={"room": "r2", "server": "example.org:8999"}, environ_base=LOCAL
    )

    assert response.status_code == 200
    assert response.get_json()["server"] == "example.org:8999"
    assert fake.calls == [("r2", "example.org:8999")]
    assert _syncplay_table(config_file) == {
        "server": "example.org:8999",
        "room": "r2",
        # Joining appends the room to the saved list when it was missing.
        "saved_rooms": ["r2", "a"],
        "saved_servers": ["syncplay.pl:8999"],
    }
    assert client.get("/api/syncplay_room").get_json()["server"] == "example.org:8999"


@pytest.mark.parametrize(
    "body",
    [
        {"room": "r2", "server": "nope"},
        {"room": "a\nb", "server": "example.org:8999"},
    ],
    ids=["bad-server", "bad-room"],
)
def test_room_route_rejects_bad_server(config_file: Path, fake: _FakeConnection, body: dict):
    before = config_file.read_bytes()

    response = server.app.test_client().post("/api/syncplay_room", json=body, environ_base=LOCAL)

    assert response.status_code == 400
    payload = response.get_json()
    assert payload["ok"] is False
    assert payload["error"]
    assert config_file.read_bytes() == before
    assert fake.calls == []


def test_saved_lists_exclude_active_values(config_file: Path, fake: _FakeConnection):
    fake.server = "other.example:9000"
    client = server.app.test_client()

    rooms = client.get("/api/syncplay_rooms").get_json()
    servers = client.get("/api/syncplay_servers").get_json()

    assert rooms["rooms"] == ["lobby", "a"]
    assert rooms["saved"] == ["a"]
    assert "other.example:9000" in servers["servers"]
    assert servers["current"] == "other.example:9000"
    assert servers["saved"] == ["syncplay.pl:8999"]


def test_autoplay_and_hold_routes_and_fields_are_gone(monkeypatch):
    monkeypatch.setattr(konkikai, "syncplay_connection", None)
    client = server.app.test_client()

    rules = {rule.rule for rule in server.app.url_map.iter_rules()}
    assert "/api/syncplay_autoplay" not in rules
    assert "/api/syncplay_ready_hold" not in rules
    assert client.get("/api/syncplay_playlist").get_json() == {"playlist": [], "displays": {}}
    assert client.get("/api/syncplay_current").get_json() == {"current_item": None}

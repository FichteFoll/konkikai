"""Switching the Syncplay server and room through `/api/syncplay_room`."""

from __future__ import annotations

from pathlib import Path

import pytest

from playerctl_web.syncplay.client import SyncplayConnection
from playerctl_web.web import server

INI = """\
[server_data]
host = syncplay.pl
port = 8999

[client_settings]
room = lobby
roomList = ['a']
publicServers = ["syncplay.pl:8999"]
"""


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
def ini(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "syncplay.ini"
    path.write_text(INI, encoding="utf-8")
    monkeypatch.setenv("SYNCPLAY_CONFIG_PATH", str(path))
    return path


@pytest.fixture
def fake(monkeypatch) -> _FakeConnection:
    connection = _FakeConnection()
    monkeypatch.setattr(server, "_sp", lambda: connection)
    return connection


def _saved_list_lines(path: Path) -> list[str]:
    return [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith(("roomList", "publicServers"))
    ]


def test_switch_room_changes_server(monkeypatch):
    monkeypatch.setenv("SIMULPLAY_OWN_MPV", "1")
    connection = SyncplayConnection("127.0.0.1:1", "a", "me")
    monkeypatch.setattr(connection, "_teardown_connection", lambda: None)
    monkeypatch.setattr(connection, "start", lambda: None)

    result = connection.switch_room("b", server="example.org:8999")

    assert connection.server == "example.org:8999"
    assert connection.room == "b"
    assert result["server"] == "example.org:8999"


def test_room_route_switches_server(ini: Path, fake: _FakeConnection):
    client = server.app.test_client()
    saved_before = _saved_list_lines(ini)

    response = client.post(
        "/api/syncplay_room", json={"room": "r2", "server": "example.org:8999"}
    )

    assert response.status_code == 200
    assert response.get_json()["server"] == "example.org:8999"
    assert fake.calls == [("r2", "example.org:8999")]
    text = ini.read_text(encoding="utf-8")
    assert "[server_data]\nhost = example.org\nport = 8999\n" in text
    assert _saved_list_lines(ini) == saved_before
    assert client.get("/api/syncplay_room").get_json()["server"] == "example.org:8999"


@pytest.mark.parametrize(
    "body",
    [
        {"room": "r2", "server": "nope"},
        {"room": "a\nb", "server": "example.org:8999"},
    ],
    ids=["bad-server", "bad-room"],
)
def test_room_route_rejects_bad_server(ini: Path, fake: _FakeConnection, body: dict):
    before = ini.read_bytes()

    response = server.app.test_client().post("/api/syncplay_room", json=body)

    assert response.status_code == 400
    payload = response.get_json()
    assert payload["ok"] is False
    assert payload["error"]
    assert ini.read_bytes() == before
    assert fake.calls == []


def test_saved_lists_exclude_active_values(ini: Path, fake: _FakeConnection):
    fake.server = "other.example:9000"
    client = server.app.test_client()

    rooms = client.get("/api/syncplay_rooms").get_json()
    servers = client.get("/api/syncplay_servers").get_json()

    assert rooms["rooms"] == ["lobby", "a"]
    assert rooms["saved"] == ["a"]
    assert "other.example:9000" in servers["servers"]
    assert servers["current"] == "other.example:9000"
    assert servers["saved"] == ["syncplay.pl:8999"]

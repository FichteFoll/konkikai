"""Tests of the playback control routes for the owned mpv."""

from __future__ import annotations

import pytest

from konkikai.mpv import client as mpv_client
from konkikai.mpv import ipc as mpv_ipc
from konkikai.mpv import thumbnail
from konkikai.web import server

CONTROL_ROUTES = [
    "/api/play",
    "/api/pause",
    "/api/play-pause",
    "/api/volume/0.5",
    "/api/mute/1",
    "/api/seek/10",
    "/api/seek_absolute/30",
]


@pytest.mark.parametrize("route", CONTROL_ROUTES)
@pytest.mark.parametrize(
    ("error", "body"),
    [
        (RuntimeError("property unavailable"), {"error": "property unavailable"}),
        (
            FileNotFoundError("no mpv IPC socket"),
            {"error": "mpv IPC socket not found", "available": False},
        ),
    ],
    ids=["mpv-error", "no-socket"],
)
def test_failing_mpv_command_answers_503(monkeypatch, route, error, body):
    def failing_command(command, **kwargs):
        raise error

    monkeypatch.setattr(mpv_ipc, "_command", failing_command)
    monkeypatch.setattr(mpv_ipc, "get_playback_state", lambda: {"available": True, "paused": True})

    response = server.app.test_client().get(route)

    assert response.status_code == 503
    assert response.get_json() == body


@pytest.mark.parametrize("edition", [None, "off", -1])
def test_edition_cannot_be_turned_off(monkeypatch, edition):
    commands: list = []
    monkeypatch.setattr(mpv_ipc, "_command", lambda command, **kwargs: commands.append(command))

    response = server.app.test_client().post(
        "/api/mpv/track", json={"type": "edition", "id": edition}
    )

    assert response.status_code == 400
    assert response.get_json() == {"error": "edition id must be an int >= 0"}
    assert commands == []


def test_first_edition_can_be_selected(monkeypatch):
    calls: list = []

    def set_track(kind, track_id):
        calls.append((kind, track_id))
        return {"ok": True}

    monkeypatch.setattr(mpv_ipc, "set_track", set_track)
    monkeypatch.setattr(mpv_ipc, "list_tracks", lambda fresh=False: {})

    response = server.app.test_client().post("/api/mpv/track", json={"type": "edition", "id": 0})

    assert response.status_code == 200
    assert calls == [("edition", 0)]


def test_player_routes_serve_only_the_owned_mpv(monkeypatch):
    monkeypatch.setattr(
        mpv_ipc,
        "get_playback_state",
        lambda: {"available": True, "paused": False, "media_title": "ep01.mkv", "duration": 60.0},
    )
    client = server.app.test_client()

    rules = {rule.rule for rule in server.app.url_map.iter_rules()}
    assert "/api/players" not in rules
    assert "/api/metadata" not in rules
    for command in ("next", "previous"):
        response = client.get(f"/api/{command}")
        assert response.status_code == 400
        assert response.get_json() == {"error": "Invalid command"}
    status = client.get("/api/status?player=vlc")
    assert status.status_code == 200
    assert status.get_json()["result"] == "Playing"
    assert status.get_json()["title"] == "ep01.mkv"


def test_thumbnail_route_reads_the_cached_path_and_allows_browser_caching(monkeypatch):
    commands: list = []

    class _CachedClient:
        def get(self, name, default=None):
            return "/media/ep01.mkv" if name == "path" else default

        def command(self, command, timeout=1.5):
            commands.append(command)
            return {"error": "success"}

    def forbidden_state(*args, **kwargs):
        raise AssertionError("the thumbnail route must not sample mpv")

    monkeypatch.setattr(mpv_client, "get_mpv_client", _CachedClient)
    monkeypatch.setattr(mpv_ipc, "get_playback_state", forbidden_state)
    monkeypatch.setattr(thumbnail, "generate", lambda path: b"webp:" + path.encode())

    response = server.app.test_client().get(
        f"/thumb/{server.generate_thumbnail_hash('/media/ep01.mkv')}.webp"
    )

    assert response.status_code == 200
    assert response.data == b"webp:/media/ep01.mkv"
    assert response.headers["Cache-Control"] == "private, max-age=86400"
    assert commands == []

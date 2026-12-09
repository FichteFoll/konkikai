"""Tests of the playback control routes for the owned mpv."""

from __future__ import annotations

import pytest

from konkikai.mpv import ipc as mpv_ipc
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
        (FileNotFoundError("no mpv IPC socket"), {"error": "mpv IPC socket not found", "available": False}),
    ],
    ids=["mpv-error", "no-socket"],
)
def test_failing_mpv_command_answers_503(monkeypatch, route, error, body):
    def failing_command(command, **kwargs):
        raise error

    monkeypatch.setenv("KONKIKAI_OWN_MPV", "1")
    monkeypatch.setattr(mpv_ipc, "_command", failing_command)
    monkeypatch.setattr(mpv_ipc, "get_playback_state", lambda: {"available": True, "paused": True})

    response = server.app.test_client().get(route)

    assert response.status_code == 503
    assert response.get_json() == body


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

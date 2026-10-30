"""Tests of the playback control routes for the owned mpv."""

from __future__ import annotations

import pytest

from playerctl_web.mpv import ipc as mpv_ipc
from playerctl_web.web import server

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

    monkeypatch.setenv("SIMULPLAY_OWN_MPV", "1")
    monkeypatch.setattr(mpv_ipc, "_command", failing_command)
    monkeypatch.setattr(mpv_ipc, "get_playback_state", lambda: {"available": True, "paused": True})

    response = server.app.test_client().get(route)

    assert response.status_code == 503
    assert response.get_json() == body

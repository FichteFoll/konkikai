"""Tests of the server-side AniList watch tracker and its routes."""

from __future__ import annotations

from playerctl_web import server
from playerctl_web.dual_server import ENV_KEY


def test_progress_route_is_gone():
    response = server.app.test_client().post(
        "/api/anilist/progress",
        json={"title": "Show", "episode": 1, "source": "x.mkv"},
        environ_base={ENV_KEY: "local"},
    )

    assert response.status_code in (404, 405)

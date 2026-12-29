"""Tests of the playback control routes for the owned mpv."""

from __future__ import annotations

import logging

import pytest

from konkikai.anilist import sessions as anilist_sessions
from konkikai.media import resolve_title
from konkikai.mpv import client as mpv_client
from konkikai.mpv import ipc as mpv_ipc
from konkikai.mpv import thumbnail
from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY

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


@pytest.fixture
def playback_log(monkeypatch, caplog):
    """mpv accepts every command; the value returns the logged playback requests."""
    monkeypatch.setattr(mpv_ipc, "_command", lambda command, **kwargs: {"error": "success"})
    monkeypatch.setattr(mpv_ipc, "get_playback_state", lambda: {"available": True, "paused": True})
    monkeypatch.setattr(mpv_ipc, "list_chapters", lambda fresh=False: {})
    anilist_sessions.set_browser(
        "phone", {"access_token": "t", "user_id": 1, "username": "aki", "local": False}
    )
    caplog.set_level(logging.DEBUG, logger=server.logger.name)
    return lambda: [
        record.getMessage()
        for record in caplog.records
        if record.getMessage().startswith("playback request:")
    ]


def _request_from_lan(method: str, path: str, browser: str = "phone", **kwargs):
    return server.app.test_client().open(
        path,
        method=method,
        headers={"X-Client-Id": browser, "X-Client-Device": "Pixel 8"},
        environ_base={ENV_KEY: "lan", "REMOTE_ADDR": "192.168.1.20"},
        **kwargs,
    )


@pytest.mark.parametrize(
    ("method", "route", "body", "logged"),
    [
        ("GET", "/api/play", None, "/api/play"),
        ("GET", "/api/pause", None, "/api/pause"),
        ("GET", "/api/play-pause", None, "/api/play-pause"),
        ("GET", "/api/seek/-10", None, "/api/seek/-10"),
        ("GET", "/api/seek_absolute/30", None, "/api/seek_absolute/30"),
        ("POST", "/api/mpv/chapter", {"delta": 1}, "/api/mpv/chapter delta=1"),
        ("POST", "/api/mpv/chapter", {"index": "2\n"}, "/api/mpv/chapter index=2"),
        ("POST", "/api/mpv/chapter", {"delta": None, "chapter": 0}, "/api/mpv/chapter index=0"),
    ],
)
def test_a_playback_request_logs_who_asked(playback_log, method, route, body, logged):
    response = _request_from_lan(method, route, json=body)

    assert response.status_code == 200
    assert playback_log() == [
        f"playback request: {logged} by aki (AniList) from Pixel 8 (192.168.1.20)"
    ]


def test_a_playback_request_without_a_login_says_so(playback_log):
    _request_from_lan("GET", "/api/pause", browser="tablet")

    assert playback_log() == [
        "playback request: /api/pause by no AniList login from Pixel 8 (192.168.1.20)"
    ]


def test_a_playback_request_of_the_host_ui_names_no_login(playback_log):
    server.app.test_client().get(
        "/api/pause",
        headers={"X-Client-Id": "phone", "X-Client-Device": "Desktop"},
        environ_base={ENV_KEY: "local", "REMOTE_ADDR": "127.0.0.1"},
    )

    assert playback_log() == ["playback request: /api/pause by the host from Desktop (127.0.0.1)"]


def test_other_requests_log_no_playback_request(playback_log, monkeypatch):
    assert _request_from_lan("GET", "/api/volume/0.5").status_code == 200
    assert _request_from_lan("GET", "/api/next").status_code == 400
    # Flask answers this without running the route, so the body was never checked.
    assert _request_from_lan("OPTIONS", "/api/mpv/chapter", data="[").status_code == 200

    def failing_command(command, **kwargs):
        raise RuntimeError("property unavailable")

    monkeypatch.setattr(mpv_ipc, "_command", failing_command)
    assert _request_from_lan("GET", "/api/pause").status_code == 503

    assert playback_log() == []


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


LINK = "https://www.youtube.com/watch?v=x"
IMAGE_URL = "https://i.example.org/x.jpg"


@pytest.fixture
def playing_link(monkeypatch):
    """A link to a video site plays; the value holds the URL of its thumbnail."""
    known = {LINK: None}
    state = {"available": True, "path": LINK}
    monkeypatch.setattr(mpv_client, "get_mpv_client", lambda: state)
    monkeypatch.setattr(mpv_ipc, "get_playback_state", lambda: state)
    monkeypatch.setattr(resolve_title, "thumbnail_url", known.get)

    def forbidden_generate(path):
        raise AssertionError("ffprobe cannot read a web page")

    monkeypatch.setattr(thumbnail, "generate", forbidden_generate)
    return known


def _thumbnail_address(http) -> str:
    return http.get("/api/status").get_json()["thumbnail"]


def test_a_link_gets_another_thumbnail_address_once_its_image_is_known(playing_link, monkeypatch):
    monkeypatch.setattr(thumbnail, "generate_from_image", lambda url: b"webp:" + url.encode())
    http = server.app.test_client()

    before = _thumbnail_address(http)
    assert http.get(before).status_code == 204

    playing_link[LINK] = IMAGE_URL
    after = _thumbnail_address(http)
    assert after != before
    assert http.get(before).headers["Location"] == after
    assert http.get(after).data == b"webp:" + IMAGE_URL.encode()


def test_an_image_that_cannot_be_fetched_is_reported(playing_link, monkeypatch):
    def failing_generate(url):
        raise RuntimeError("404")

    failed: list = []
    monkeypatch.setattr(thumbnail, "generate_from_image", failing_generate)
    monkeypatch.setattr(resolve_title, "thumbnail_failed", lambda *args: failed.append(args))
    playing_link[LINK] = IMAGE_URL
    http = server.app.test_client()

    assert http.get(_thumbnail_address(http)).status_code == 204
    assert failed == [(LINK, IMAGE_URL)]

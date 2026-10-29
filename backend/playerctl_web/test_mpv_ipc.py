"""Tests for the mpv_ipc readers and setters on top of the persistent client."""

from __future__ import annotations

import shutil

import pytest

import playerctl_web
from playerctl_web import anilist_sync, mpv_client, mpv_ipc

TRACKS = [
    {"id": 1, "type": "audio", "lang": "jpn", "title": "Stereo", "selected": True},
    {"id": 2, "type": "audio", "lang": "eng", "selected": False},
    {"id": 1, "type": "sub", "title": "Signs", "selected": False},
    {"id": 1, "type": "video", "selected": True},
]
CHAPTERS = [
    {"time": 0.0, "title": "Intro"},
    {"time": 90.5, "title": " "},
    {"time": "bogus"},
]
PROPS = {
    "pause": False,
    "time-pos": 12.5,
    "duration": 1400.0,
    "volume": 80.0,
    "mute": False,
    "path": "/a.mkv",
    "media-title": "Episode 1",
    "filename": "a.mkv",
    "eof-reached": False,
    "track-list": TRACKS,
    "chapter-list": CHAPTERS,
    "chapter": 1,
}


@pytest.fixture
def fake(fake_mpv, monkeypatch, request):
    """``fake_mpv`` with ``PROPS``, wired up as the process-wide mpv client."""
    fake_mpv.props.update(PROPS)
    client = request.getfixturevalue("fake_mpv_client")
    monkeypatch.setattr(mpv_ipc, "discover_mpv_socket", lambda *a, **k: fake_mpv.path)
    monkeypatch.setattr(mpv_client, "get_mpv_client", lambda: client)
    return fake_mpv


def test_playback_state_shape_over_one_connection(fake):
    states = [mpv_ipc.get_playback_state() for _ in range(3)]

    assert states[-1] == {
        "available": True,
        "socket": fake.path,
        "paused": False,
        "position": 12.5,
        "duration": 1400.0,
        "volume": 0.8,
        "muted": False,
        "path": "/a.mkv",
        "media_title": "Episode 1",
        "eof": False,
    }
    assert fake.connections == 1


def test_list_tracks_and_chapters_shapes(fake, monkeypatch):
    assert mpv_ipc.list_tracks() == {
        "available": True,
        "socket": fake.path,
        "audio": [
            {"id": 1, "type": "audio", "lang": "jpn", "title": "Stereo",
             "selected": True, "label": "jpn · Stereo"},
            {"id": 2, "type": "audio", "lang": "eng", "title": None,
             "selected": False, "label": "eng"},
        ],
        "sub": [
            {"id": 1, "type": "sub", "lang": None, "title": "Signs",
             "selected": False, "label": "Signs"},
        ],
        "aid": 1,
        "sid": None,
    }
    assert mpv_ipc.list_chapters() == {
        "available": True,
        "socket": fake.path,
        "path": "/a.mkv",
        "chapters": [
            {"index": 0, "time": 0.0, "title": "Intro"},
            {"index": 1, "time": 90.5, "title": None},
        ],
        "chapter": 1,
        "count": 2,
    }

    # Like mpv, the new selection is readable at once, while the observed
    # track-list only changes later (here: never), so the cache stays stale.
    original_handle = fake._handle

    def handle(conn, msg):
        command = msg.get("command") or []
        if command[:2] == ["set_property", "aid"]:
            fake.props["track-list"] = [
                {**t, "selected": t["id"] == command[2]} if t["type"] == "audio" else t
                for t in fake.props["track-list"]
            ]
        original_handle(conn, msg)

    monkeypatch.setattr(fake, "_handle", handle)
    mpv_ipc.set_track("audio", 2)

    assert mpv_ipc.list_tracks(fresh=True)["aid"] == 2


def test_setters_use_the_persistent_connection(fake):
    mpv_ipc.set_pause(True)
    mpv_ipc.seek_absolute(5.0)

    assert ["set_property", "pause", True] in fake.commands
    assert ["set_property", "time-pos", 5.0] in fake.commands
    assert fake.connections == 1


def test_playback_state_without_socket(monkeypatch):
    monkeypatch.setattr(mpv_ipc, "discover_mpv_socket", lambda *a, **k: None)

    assert mpv_ipc.get_playback_state() == {"available": False}


def test_anilist_snapshot_reads_the_client_cache(fake, monkeypatch):
    monkeypatch.setattr(playerctl_web, "syncplay_connection", None)
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)

    commands_before = len(fake.commands)

    assert anilist_sync._playback_snapshot() == ("/a.mkv", True, 1400.0)
    assert fake.connections == 1
    assert fake.commands[commands_before:] == []

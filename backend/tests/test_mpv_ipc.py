"""Tests for the mpv_ipc readers and setters on top of the persistent client."""

from __future__ import annotations

import shutil
import sys
import time

import pytest

import konkikai
from konkikai.anilist import sync as anilist_sync
from konkikai.mpv import client as mpv_client
from konkikai.mpv import ipc as mpv_ipc

TRACKS = [
    {"id": 1, "type": "audio", "lang": "jpn", "title": "Stereo", "selected": True},
    {"id": 2, "type": "audio", "lang": "eng", "selected": False},
    {"id": 1, "type": "sub", "title": "Signs", "selected": False},
    {"id": 1, "type": "video", "selected": True},
]
EDITIONS = [
    {"id": 0, "title": "399 - 1920x1080 (1080p60) (av1 60 fps 1713 kbps)", "default": False},
    {"id": 1, "title": " ", "default": False},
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
        "idle": False,
    }
    assert fake.connections == 1


def test_list_tracks_and_chapters_shapes(fake, monkeypatch):
    assert mpv_ipc.list_tracks() == {
        "available": True,
        "socket": fake.path,
        "audio": [
            {
                "id": 1,
                "type": "audio",
                "lang": "jpn",
                "title": "Stereo",
                "selected": True,
                "label": "jpn · Stereo",
            },
            {
                "id": 2,
                "type": "audio",
                "lang": "eng",
                "title": None,
                "selected": False,
                "label": "eng",
            },
        ],
        "sub": [
            {
                "id": 1,
                "type": "sub",
                "lang": None,
                "title": "Signs",
                "selected": False,
                "label": "Signs",
            },
        ],
        "video": [
            {
                "id": 1,
                "type": "video",
                "lang": None,
                "title": None,
                "selected": True,
                "label": "Track 1",
            },
        ],
        "aid": 1,
        "sid": None,
        "vid": 1,
        "editions": [],
        "edition": None,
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


@pytest.mark.parametrize("file_format", ["multi/edl", "hls"])
def test_list_tracks_reports_the_qualities_of_links(fake, file_format):
    fake.set_prop(
        "track-list",
        [
            {"id": 1, "type": "video", "selected": False, "image": True, "albumart": True},
            {"id": 2, "type": "video", "selected": True, "demux-w": 1920, "demux-h": 1080},
        ],
    )
    fake.set_prop("edition-list", EDITIONS)
    fake.set_prop("current-edition", 0)
    fake.set_prop("file-format", file_format)

    tracks = mpv_ipc.list_tracks(fresh=True)

    assert [(t["id"], t["label"]) for t in tracks["video"]] == [(2, "1920x1080")]
    assert tracks["vid"] == 2
    assert tracks["editions"] == [
        {"id": 0, "title": "399 - 1920x1080 (1080p60) (av1 60 fps 1713 kbps)"},
        {"id": 1, "title": "Edition 2"},
    ]
    assert tracks["edition"] == 0
    # The replies to the fresh reads came after the property changes, so the cache has them too.
    assert mpv_ipc.list_tracks() == tracks


@pytest.mark.parametrize("file_format", ["mkv", "mpegts"])
def test_list_tracks_leaves_out_the_editions_of_other_files(fake, file_format):
    fake.set_prop("edition-list", EDITIONS)
    fake.set_prop("current-edition", 0)
    fake.set_prop("file-format", file_format)

    tracks = mpv_ipc.list_tracks(fresh=True)

    assert tracks["editions"] == []
    assert tracks["edition"] is None


@pytest.mark.parametrize(
    ("kind", "track_id", "command"),
    [
        ("edition", 0, ["set_property", "file-local-options/edition", 0]),
        ("video", None, ["set_property", "vid", "no"]),
    ],
)
def test_set_track_sets_the_property_of_the_kind(fake, kind, track_id, command):
    mpv_ipc.set_track(kind, track_id)

    assert fake.commands[-1] == command


def test_setters_use_the_persistent_connection(fake):
    mpv_ipc.set_pause(True)
    mpv_ipc.seek_absolute(5.0)

    assert ["set_property", "pause", True] in fake.commands
    assert ["set_property", "time-pos", 5.0] in fake.commands
    assert fake.connections == 1


class _UnreachableClient:
    def __init__(self) -> None:
        self.commands: list[list] = []

    def command(self, command: list, timeout: float = 1.5) -> dict:
        self.commands.append(command)
        raise FileNotFoundError("no mpv IPC socket")


def test_setter_makes_one_bounded_attempt(monkeypatch):
    client = _UnreachableClient()
    monkeypatch.setattr(mpv_client, "get_mpv_client", lambda: client)

    started = time.monotonic()
    with pytest.raises(FileNotFoundError):
        mpv_ipc.set_pause(True)

    assert time.monotonic() - started < 0.5
    assert client.commands == [["set_property", "pause", True]]


def test_setter_does_not_resend_after_a_timeout(monkeypatch):
    class _SlowClient:
        def __init__(self) -> None:
            self.commands: list[list] = []

        def command(self, command: list, timeout: float = 1.5) -> dict:
            self.commands.append(command)
            raise TimeoutError("no reply")

    client = _SlowClient()
    monkeypatch.setattr(mpv_ipc, "discover_mpv_socket", lambda *a, **k: "/tmp/mpv.sock")
    monkeypatch.setattr(mpv_client, "get_mpv_client", lambda: client)

    with pytest.raises(TimeoutError):
        mpv_ipc.seek_relative(10.0)

    assert len(client.commands) == 1


def test_playback_state_without_socket(monkeypatch):
    # get_playback_state prefers a live client over rediscovering the socket
    # (opening the Windows pipe a second time breaks the only client slot).
    class _Disconnected:
        connected = False
        socket_path = None

        def ensure_connected(self, timeout: float = 1.0) -> bool:
            return False

    monkeypatch.setattr(mpv_ipc, "discover_mpv_socket", lambda *a, **k: None)
    monkeypatch.setattr(mpv_client, "get_mpv_client", lambda: _Disconnected())

    assert mpv_ipc.get_playback_state() == {"available": False}


def test_idle_mpv_is_reported_stopped(fake):
    from konkikai.web import server

    assert server._mpv_snapshot()["result"] == "Playing"

    fake.set_prop("idle-active", True)
    # The fake answers in order, so the idle-active change is cached by now.
    mpv_client.get_mpv_client().command(["get_property", "pause"])

    assert server._mpv_snapshot()["result"] == "Stopped"


def test_anilist_snapshot_reads_the_client_cache(fake, monkeypatch):
    monkeypatch.setattr(konkikai, "syncplay_connection", None)
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)

    commands_before = len(fake.commands)

    assert anilist_sync._playback_snapshot() == ("/a.mkv", True, 1400.0, 12.5)
    assert fake.connections == 1
    assert fake.commands[commands_before:] == [["get_property", "time-pos"]]


def test_mute_uses_mpv_mute_and_keeps_volume(fake):
    assert mpv_ipc.set_mute(True) == {"ok": True, "muted": True}
    assert fake.props["mute"] is True
    assert fake.props["volume"] == 80.0


@pytest.mark.skipif(sys.platform == "win32", reason="looks up a Unix socket")
def test_socket_lookup_before_mpv_start_does_not_hide_it(tmp_path, monkeypatch):
    import socket

    from konkikai.mpv import manager as mpv_manager

    monkeypatch.setattr(mpv_ipc, "_socket_cache", (None, 0.0))
    manager = mpv_manager.MpvManager(socket_path=tmp_path / "mpv.sock")
    monkeypatch.setattr(mpv_manager, "get_mpv_manager", lambda: manager)

    assert mpv_ipc.discover_mpv_socket() is None

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(manager.ipc_socket)
        assert mpv_ipc.discover_mpv_socket() == manager.ipc_socket


def test_snapshot_links_the_thumbnail_of_the_playing_file(fake, monkeypatch):
    from konkikai.mpv import thumbnail
    from konkikai.web import server

    monkeypatch.setattr(thumbnail, "generate", lambda url: b"webp:" + url.encode())

    link = server._mpv_snapshot()["thumbnail"]
    response = server.app.test_client().get(link)

    assert link == f"/thumb/{server.generate_thumbnail_hash('/a.mkv')}.webp"
    assert response.status_code == 200
    assert response.data == b"webp:/a.mkv"


class _RecordingClient:
    def __init__(self) -> None:
        self.commands: list = []

    def command(self, command, timeout: float = 1.5) -> dict:
        self.commands.append(command)
        return {"error": "success"}


def test_load_file_opens_at_start_paused_through_per_file_options(monkeypatch):
    client = _RecordingClient()
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(mpv_client, "get_mpv_client", lambda: client)

    mpv_ipc.load_file("/a.mkv", start=90.5)
    mpv_ipc.load_file("/b.mkv", replace=False, start=0.0, pause=False)
    mpv_ipc.load_file("/c.mkv")

    assert client.commands == [
        {
            "name": "loadfile",
            "url": "/a.mkv",
            "flags": "replace",
            "options": {"pause": "yes", "start": "90.5"},
        },
        {
            "name": "loadfile",
            "url": "/b.mkv",
            "flags": "append",
            "options": {"pause": "no", "start": "0.0"},
        },
        {"name": "loadfile", "url": "/c.mkv", "flags": "replace", "options": {"pause": "yes"}},
    ]


def test_load_file_on_windows_waits_for_the_path_event(monkeypatch):
    class _EventClient:
        connected = True

        def __init__(self) -> None:
            self.sent: list = []
            self.waits: list[float] = []
            self.gets = 0

        def ensure_connected(self, timeout: float = 1.0) -> bool:
            return True

        def send(self, command) -> None:
            self.sent.append(command)

        def get(self, name, default=None):
            self.gets += 1
            if self.gets > 20:
                raise AssertionError("load_file polls the cache instead of waiting for events")
            return "C:\\media\\a.mkv" if self.waits else "C:\\media\\old.mkv"

        def wait_until(self, predicate, timeout: float) -> bool:
            self.waits.append(timeout)
            return predicate()

    client = _EventClient()
    monkeypatch.setattr(mpv_client, "get_mpv_client", lambda: client)
    monkeypatch.setattr(sys, "platform", "win32")

    result = mpv_ipc.load_file("C:/media/a.mkv")

    assert result["ok"] is True
    assert len(client.waits) == 1
    assert client.waits[0] <= 5.0


def test_failed_time_pos_sample_has_no_position_and_no_second_round_trip(monkeypatch):
    class _TimingOutClient:
        connected = True
        socket_path = "/tmp/mpv.sock"

        def __init__(self) -> None:
            self.commands: list[list] = []
            self.position_calls = 0

        def command(self, command: list, timeout: float = 1.5) -> dict:
            self.commands.append(command)
            raise TimeoutError("no reply")

        def position(self):
            self.position_calls += 1
            self.command(["get_property", "time-pos"])

        def get_fresh(self, name, default=None):
            return default

        def get(self, name, default=None):
            return default

    client = _TimingOutClient()
    monkeypatch.setattr(mpv_client, "get_mpv_client", lambda: client)

    state = mpv_ipc.get_playback_state(fresh=True)

    assert state["position"] is None
    assert client.position_calls == 0
    assert client.commands == [["get_property", "time-pos"]]

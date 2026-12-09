"""Availability checks that drive the red (missing) playlist rows."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest
from flask import Flask

from konkikai import config
from konkikai.media import browser as media_browser
from konkikai.media import library


@pytest.fixture
def client(tmp_path):
    media = tmp_path / "media"
    (media / "sub").mkdir(parents=True)
    (media / "sub" / "[Grp] Show - 01.mkv").touch()
    config.write_media_directories([str(media)])
    library.invalidate()
    app = Flask(__name__)
    media_browser.register_media_browser(app)
    yield app.test_client()
    library.invalidate()


@pytest.fixture
def root_listings(tmp_path, monkeypatch):
    """Record every `os.walk` and `os.scandir` of the media root itself."""
    root = str((tmp_path / "media").resolve())
    calls: list[str] = []
    real_walk, real_scandir = os.walk, os.scandir

    def walk(top, *args, **kwargs):
        if str(top) == root:
            calls.append("walk")
        return real_walk(top, *args, **kwargs)

    def scandir(path="."):
        if str(path) == root:
            calls.append("scandir")
        return real_scandir(path)

    monkeypatch.setattr(os, "walk", walk)
    monkeypatch.setattr(os, "scandir", scandir)
    return calls


@pytest.fixture
def clock(monkeypatch):
    now = SimpleNamespace(t=1000.0)
    monkeypatch.setattr(library, "_now", lambda: now.t)
    return now


def _available(client, names):
    return client.post("/api/media/available", json={"names": names}).json["available"]


def test_basename_under_media_root_is_available(client):
    assert _available(client, ["[grp] show - 01.mkv"]) == {"[grp] show - 01.mkv": True}


def test_unknown_basename_is_missing(client):
    assert _available(client, ["[Grp] Show - 02.mkv"]) == {"[Grp] Show - 02.mkv": False}


def test_repeated_checks_with_a_missing_name_list_the_root_once(client, root_listings):
    names = ["[Grp] Show - 01.mkv", "[Grp] Show - 02.mkv"]
    for _ in range(2):
        assert _available(client, names) == {"[Grp] Show - 01.mkv": True, "[Grp] Show - 02.mkv": False}
    assert len(root_listings) == 1, root_listings


def test_file_added_after_index_build_is_found_after_the_miss_refresh(client, tmp_path, clock, root_listings):
    assert _available(client, ["Late.mkv"]) == {"Late.mkv": False}
    (tmp_path / "media" / "Late.mkv").touch()
    assert _available(client, ["Late.mkv"]) == {"Late.mkv": False}

    clock.t += library.MISS_REFRESH_S + 1
    assert _available(client, ["Late.mkv"]) == {"Late.mkv": True}
    listed = len(root_listings)
    assert _available(client, ["Late.mkv", "[Grp] Show - 01.mkv"]) == {
        "Late.mkv": True,
        "[Grp] Show - 01.mkv": True,
    }
    assert len(root_listings) == listed


def test_indexed_file_that_was_deleted_is_missing(client, tmp_path):
    name = "[Grp] Show - 01.mkv"
    assert _available(client, [name]) == {name: True}
    (tmp_path / "media" / "sub" / name).unlink()
    assert _available(client, [name]) == {name: False}


def test_availability_response_keeps_its_shape(client):
    body = client.post("/api/media/available", json={"names": ["[Grp] Show - 01.mkv"]}).json
    assert body == {"available": {"[Grp] Show - 01.mkv": True}, "partial": {}, "index_size": 1}


def test_existing_absolute_path_outside_roots_is_available(client, tmp_path):
    outside = tmp_path / "elsewhere" / "Movie.mkv"
    outside.parent.mkdir()
    outside.touch()
    assert _available(client, [str(outside)])[str(outside)] is True


def test_find_basename_paths_resolves_several_names_at_once(client, tmp_path):
    (tmp_path / "media" / "Other.mp4").touch()
    hits = media_browser.find_basename_paths({"other.MP4", "[Grp] Show - 01.mkv", "nope.mkv"})
    assert set(hits) == {"other.mp4", "[grp] show - 01.mkv"}


def test_concurrent_rescan_requests_start_a_single_scan(monkeypatch):
    import threading

    release = threading.Event()
    scans = []

    def slow_snapshot(max_age_s=None):
        scans.append(max_age_s)
        release.wait(5)
        return SimpleNamespace(by_name={})

    monkeypatch.setattr(library, "snapshot", slow_snapshot)
    monkeypatch.setattr(media_browser, "_BASENAME_LAST_RESCAN_AT", 0.0)
    start = threading.Barrier(8)
    results = []

    def request():
        start.wait()
        results.append(media_browser.request_rescan(reason="test", force=True))

    threads = [threading.Thread(target=request) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    release.set()
    assert results.count(True) == 1
    for _ in range(100):
        if not media_browser._BASENAME_SCANNING:
            break
        threading.Event().wait(0.01)
    assert len(scans) == 1
    assert not media_browser._BASENAME_SCANNING


def test_partial_file_is_reported_partial(client, tmp_path, monkeypatch):
    sub = tmp_path / "media" / "sub"
    monkeypatch.setenv("FTP_DOWNLOAD_DIR", str(sub))
    names = ["[Grp] Show - 01.mkv", "Other - 02.mkv"]

    def check():
        return client.post("/api/media/available", json={"names": names}).json

    assert check()["partial"] == {}

    (sub / ".[Grp] Show - 01.mkv.incomplete").touch()
    body = check()
    assert body["partial"] == {"[Grp] Show - 01.mkv": True}
    assert body["available"]["[Grp] Show - 01.mkv"] is True

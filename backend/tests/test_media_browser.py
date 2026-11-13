"""Availability checks that drive the red (missing) playlist rows."""

from __future__ import annotations

import pytest
from flask import Flask

from playerctl_web.media import browser as media_browser


@pytest.fixture
def client(tmp_path, monkeypatch):
    media = tmp_path / "media"
    (media / "sub").mkdir(parents=True)
    (media / "sub" / "[Grp] Show - 01.mkv").touch()
    ini = tmp_path / "syncplay.ini"
    ini.write_text(f"[client_settings]\nmediaSearchDirectories = ['{media}']\n")
    monkeypatch.setenv("SYNCPLAY_CONFIG_PATH", str(ini))
    media_browser.invalidate_basename_index()
    app = Flask(__name__)
    media_browser.register_media_browser(app)
    yield app.test_client()
    media_browser.invalidate_basename_index()


def _available(client, names):
    return client.post("/api/media/available", json={"names": names}).json["available"]


def test_basename_under_media_root_is_available(client):
    assert _available(client, ["[grp] show - 01.mkv"]) == {"[grp] show - 01.mkv": True}


def test_unknown_basename_is_missing(client):
    assert _available(client, ["[Grp] Show - 02.mkv"]) == {"[Grp] Show - 02.mkv": False}


def test_file_added_after_index_build_is_found_live(client, tmp_path):
    assert _available(client, ["Late.mkv"]) == {"Late.mkv": False}
    (tmp_path / "media" / "Late.mkv").touch()
    assert _available(client, ["Late.mkv"]) == {"Late.mkv": True}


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

    def slow_index(max_age_s=600.0):
        scans.append(max_age_s)
        release.wait(5)
        return set()

    monkeypatch.setattr(media_browser, "_basename_index", slow_index)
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

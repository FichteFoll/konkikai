"""Thumbnail fallbacks and caching."""

from __future__ import annotations

import json
import subprocess
import threading
from types import SimpleNamespace

import pytest

from konkikai.mpv import thumbnail

_PROBE = {
    "streams": [
        {"index": 0, "codec_type": "video", "disposition": {"attached_pic": 1}},
        {"index": 1, "codec_type": "video", "disposition": {}},
    ]
}


def test_timed_out_step_falls_through_to_the_next_stream(monkeypatch):
    def fake_run(cmd, *, timeout=thumbnail.TIMEOUT):
        if cmd[0] == "ffprobe":
            return SimpleNamespace(returncode=0, stdout=json.dumps(_PROBE).encode(), stderr=b"")
        if "0:0" in cmd:
            raise subprocess.TimeoutExpired(cmd, timeout)
        return SimpleNamespace(returncode=0, stdout=b"webp", stderr=b"")

    monkeypatch.setattr(thumbnail, "_run", fake_run)
    assert thumbnail._generate_thumbnail("file:///timeout.mkv") == b"webp"


def test_cached_thumbnail_is_served_while_another_is_generating(monkeypatch):
    calls = []

    def fake_generate(url):
        calls.append(url)
        return f"blob:{url}".encode()

    monkeypatch.setattr(thumbnail, "_generate_thumbnail", fake_generate)
    monkeypatch.setattr(thumbnail, "_cache", thumbnail.OrderedDict())
    assert thumbnail.generate("a") == b"blob:a"

    results = []
    with thumbnail.lock:  # a slow generation for another URL holds the lock
        lookup = threading.Thread(target=lambda: results.append(thumbnail.generate("a")))
        lookup.start()
        lookup.join(1)
        assert not lookup.is_alive()
    assert results == [b"blob:a"]
    assert calls == ["a"]


def test_cache_evicts_the_least_recently_used_thumbnail(monkeypatch):
    calls = []

    def fake_generate(url):
        calls.append(url)
        return url.encode()

    monkeypatch.setattr(thumbnail, "_generate_thumbnail", fake_generate)
    monkeypatch.setattr(thumbnail, "_cache", thumbnail.OrderedDict())
    for i in range(thumbnail.CACHE_SIZE):
        thumbnail.generate(str(i))
    thumbnail.generate("0")
    thumbnail.generate("new")
    thumbnail.generate("0")
    thumbnail.generate("1")
    assert calls == [str(i) for i in range(thumbnail.CACHE_SIZE)] + ["new", "1"]


def test_an_image_is_scaled_without_probing_it(monkeypatch):
    commands = []

    def fake_run(cmd, *, timeout=thumbnail.TIMEOUT):
        commands.append(cmd)
        return SimpleNamespace(returncode=0, stdout=b"webp", stderr=b"")

    monkeypatch.setattr(thumbnail, "_run", fake_run)
    monkeypatch.setattr(thumbnail, "_cache", thumbnail.OrderedDict())

    assert thumbnail.generate_from_image("https://i.example.org/x.jpg") == b"webp"
    assert thumbnail.generate_from_image("https://i.example.org/x.jpg") == b"webp"
    assert [cmd[0] for cmd in commands] == ["ffmpeg"]


def test_an_unreadable_image_is_an_error(monkeypatch):
    failed = SimpleNamespace(returncode=1, stdout=b"", stderr=b"404")
    monkeypatch.setattr(thumbnail, "_run", lambda cmd, **_: failed)

    with pytest.raises(RuntimeError, match=r"x\.jpg"):
        thumbnail.generate_from_image("https://i.example.org/x.jpg")

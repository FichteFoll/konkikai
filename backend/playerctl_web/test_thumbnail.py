"""Thumbnail fallbacks and caching."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

from playerctl_web import thumbnail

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

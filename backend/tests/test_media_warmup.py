"""Warmup of upcoming playlist items."""

from __future__ import annotations

from playerctl_web.media import browser as media_browser
from playerctl_web.media import warmup as media_warmup


def test_missing_item_is_queued_before_the_forced_rescan_starts(monkeypatch):
    calls = []

    def fake_rescan(*, reason="", force=False):
        calls.append((force, "late.mkv" in media_warmup._pending_after_scan))
        return True

    monkeypatch.setattr(media_warmup, "resolve_local_path", lambda _s: None)
    monkeypatch.setattr(media_warmup, "_pending_after_scan", set())
    monkeypatch.setattr(media_warmup, "_last_prepare_key", None)
    monkeypatch.setattr(media_browser, "request_rescan", fake_rescan)

    media_warmup.prepare_playlist_item("/media/Late.mkv", reason="select")

    assert calls == [(True, True)]

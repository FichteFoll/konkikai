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


def test_prepare_refreshes_reuse_a_recent_collection(monkeypatch):
    from playerctl_web.anilist import sessions
    from playerctl_web.anilist import sync as anilist_sync

    calls = []

    def graphql(query, variables=None, token=None):
        calls.append(query)
        return {"MediaListCollection": {"lists": []}}

    monkeypatch.setattr(sessions, "enabled_accounts", lambda: [1])
    monkeypatch.setattr(sessions, "pick_browser", lambda uid: "b1")
    monkeypatch.setattr(sessions, "get_browser", lambda browser: {"access_token": "t"})
    monkeypatch.setattr(anilist_sync, "_graphql", graphql)

    media_warmup._refresh_anilist_for_prepare("/media/Show - 01.mkv", reason="next")
    media_warmup._refresh_anilist_for_prepare("/media/Show - 02.mkv", reason="next")

    assert len(calls) == 1

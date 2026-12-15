"""Warmup of upcoming playlist items."""

from __future__ import annotations

import os

from konkikai import config
from konkikai.media import browser as media_browser
from konkikai.media import warmup as media_warmup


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
    from konkikai.anilist import sessions
    from konkikai.anilist import sync as anilist_sync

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


def test_resolve_local_path_finds_files_under_a_root_and_lists_it_once(tmp_path, monkeypatch):
    media = tmp_path / "media"
    (media / "sub").mkdir(parents=True)
    (media / "sub" / ".Hidden - 01.mkv").touch()
    (media / "sub" / "Show - 01.mkv").touch()
    config.write_media_directories([str(media)])
    root = str(media.resolve())
    listings = []
    real_scandir = os.scandir

    def scandir(path="."):
        if str(path) == root:
            listings.append(path)
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", scandir)

    found = media_warmup.resolve_local_path("/elsewhere/show - 01.MKV")
    assert found == (media / "sub" / "Show - 01.mkv").resolve()
    assert media_warmup.resolve_local_path("Show - 01.mkv") == found
    assert (
        media_warmup.resolve_local_path(".Hidden - 01.mkv")
        == (media / "sub" / ".Hidden - 01.mkv").resolve()
    )
    assert len(listings) == 1, listings


def test_resolve_local_path_is_none_when_the_roots_cannot_be_loaded(monkeypatch):
    def broken():
        raise config.ConfigError("malformed config.toml")

    monkeypatch.setattr(media_browser, "_load_roots", broken)

    assert media_warmup.resolve_local_path("x.mkv") is None

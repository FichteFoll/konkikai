"""AniList state files that are not valid UTF-8 load as empty instead of raising."""

from __future__ import annotations

from playerctl_web.anilist import catalog as anilist_catalog
from playerctl_web.anilist import relations as anime_relations
from playerctl_web.anilist import sessions

NOT_UTF8 = b"\xff\xfe{"


def test_catalog_that_is_not_utf8_loads_as_empty(monkeypatch):
    for name, value in (("_loaded", False), ("_catalog", {}), ("_title_map", {}), ("_misses", {})):
        monkeypatch.setattr(anilist_catalog, name, value)
    anilist_catalog._catalog_path().write_bytes(NOT_UTF8)

    anilist_catalog._load()

    assert anilist_catalog._loaded is True
    assert anilist_catalog._catalog == {}


def test_sessions_that_are_not_utf8_load_as_empty():
    sessions._sessions_path().write_bytes(NOT_UTF8)

    assert sessions._load() == sessions._empty()


def test_relations_cache_that_is_not_utf8_does_not_raise(monkeypatch):
    monkeypatch.setattr(anime_relations, "_rules", [])
    monkeypatch.setattr(anime_relations, "_loaded_at", 0.0)
    monkeypatch.setattr(anime_relations, "_retry_at", 0.0)
    monkeypatch.setattr(anime_relations, "_download", lambda: None)
    anime_relations._cache_path().write_bytes(NOT_UTF8 + b"\n::rules\n")

    anime_relations.ensure_loaded()

    assert anime_relations._rules == []

"""Tests of the manual AniList title mappings and their precedence over automatic matches."""

from __future__ import annotations

import json

import pytest

from konkikai.anilist import catalog as anilist_catalog
from konkikai.anilist import overrides, targets
from konkikai.anilist import resolve as anilist_resolve
from konkikai.media import parse, series_titles

OSHI_SRC = "[Kumo] Oshi no Ko S2 - 03 (1080p) [ABCD1234].mkv"
OSHI_S2 = {
    "id": 166531,
    "title": "Oshi no Ko 2nd Season",
    "url": "https://anilist.co/anime/166531",
    "coverImage": "https://img/166531.jpg",
    "episodes": 13,
}
SOME_SHOW = {
    "id": 1,
    "siteUrl": "https://anilist.co/anime/1",
    "coverImage": {"large": "https://img/1.jpg"},
    "title": {"romaji": "Some Show"},
}


class Hub:
    def __init__(self) -> None:
        self.notified: list[str] = []

    def notify(self, *topics: str) -> None:
        assert not overrides._lock.locked(), "notified while holding _lock"
        self.notified.extend(topics)


@pytest.fixture(autouse=True)
def hub(monkeypatch):
    fake = Hub()
    monkeypatch.setattr(overrides.events, "get_hub", lambda: fake)
    return fake


def _restart() -> None:
    """Forget the mappings held in memory, as a backend restart would."""
    overrides._loaded = False
    overrides._mappings = {}


def _store_path():
    return overrides._store_path()


def _manual(fields: dict) -> dict:
    return {
        "url": fields["url"],
        "mode": "manual",
        "id": fields["id"],
        "title": fields["title"],
        "coverImage": fields["coverImage"],
        "episodes": fields["episodes"],
    }


@pytest.mark.parametrize(
    ("source", "key"),
    [
        (OSHI_SRC, "Oshi no Ko S2"),
        ("[Kumo-Subs] Pocket Monsters (2023) - 05 [1080p].mkv", "Pocket Monsters (2023)"),
        ("Frieren - 05.mkv", "Frieren"),
        ("", ""),
    ],
)
def test_series_key_keeps_season_and_year(source, key):
    assert overrides.series_key(source) == key


@pytest.mark.skipif(not parse.ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_series_key_never_repeats_a_season_the_title_ends_in():
    # aniparse reads the configured title `Kimetsu S3` and no season from this name,
    # so the season comes from the `S3` the regex reading finds.
    series_titles.install(["Kimetsu S3 Part2"])

    assert overrides.series_key("[Grp] Kimetsu S3 Part2 - 05.mkv") == "Kimetsu S3"


def test_mapping_is_found_by_its_folded_title(hub):
    assert overrides.revision() == 0

    stored = overrides.set_override("Oshi no Ko S2", {**OSHI_S2, "mode": "single"})

    assert stored == _manual(OSHI_S2)
    assert overrides.get_override("oshi  no KO s2") == _manual(OSHI_S2)
    assert overrides.revision() == 1
    assert hub.notified == ["anilist"]


def test_mapping_survives_a_restart():
    overrides.set_override("Oshi no Ko S2", OSHI_S2)
    overrides.set_override("Frieren", {"id": 154587, "title": None, "coverImage": None})

    _restart()

    assert overrides.get_override("Oshi no Ko S2") == _manual(OSHI_S2)
    assert overrides.get_override("Frieren")["url"] == "https://anilist.co/anime/154587"
    data = json.loads(_store_path().read_text(encoding="utf-8"))
    assert data["version"] == 1
    entry = data["mappings"]["oshi no ko s2"]
    assert {k: entry[k] for k in ("query", *OSHI_S2)} == {"query": "Oshi no Ko S2", **OSHI_S2}
    assert isinstance(entry["at"], float)


def test_mappings_of_files_and_of_link_channels_are_apart(hub):
    channel = "link:youtube:channel:UC1"
    video = "link:url:https://example.org/v/1"
    overrides.set_override("Frieren", {**OSHI_S2, "id": 1})
    assert overrides.get_override("Frieren", scope=channel) is None
    assert hub.notified == ["anilist"]

    overrides.set_override("Frieren", {**OSHI_S2, "id": 2}, scope=channel)
    overrides.set_override("Frieren", {**OSHI_S2, "id": 3}, scope=video)
    assert hub.notified[1:] == ["anilist", "playlist", "subplaylists"] * 2

    def ids():
        found = [overrides.get_override("frieren", scope=scope) for scope in ("", channel, video)]
        return [mapping and mapping["id"] for mapping in found]

    assert ids() == [1, 2, 3]
    _restart()
    assert ids() == [1, 2, 3]

    hub.notified.clear()
    assert overrides.clear_override("Frieren", scope=channel) is True
    assert overrides.clear_override("Frieren", scope=channel) is False
    assert hub.notified == ["anilist", "playlist", "subplaylists"]
    assert ids() == [1, None, 3]


@pytest.mark.parametrize("scope", ["", "link:youtube:channel:UC1"])
def test_a_mapping_needs_a_series_in_every_scope(scope):
    with pytest.raises(ValueError):
        overrides.set_override("!!", OSHI_S2, scope=scope)

    assert overrides.get_override("!!", scope=scope) is None
    assert overrides.clear_override("!!", scope=scope) is False


def test_cleared_mapping_is_gone_also_after_a_restart(hub):
    overrides.set_override("Oshi no Ko S2", OSHI_S2)

    assert overrides.clear_override("oshi no ko s2") is True
    assert overrides.clear_override("Oshi no Ko S2") is False
    assert overrides.revision() == 2
    assert hub.notified == ["anilist", "anilist"]
    assert overrides.get_override("Oshi no Ko S2") is None
    _restart()
    assert overrides.get_override("Oshi no Ko S2") is None


@pytest.mark.parametrize(
    ("query", "media_id"),
    [("", 5), ("!!", 5), ("Show", 0), ("Show", "5"), ("Show", True)],
)
def test_set_rejects_an_empty_key_or_a_bad_id(query, media_id, hub):
    with pytest.raises(ValueError):
        overrides.set_override(query, {**OSHI_S2, "id": media_id})

    assert overrides.revision() == 0
    assert hub.notified == []


def test_failed_save_changes_nothing_and_leaves_no_temp_file(hub):
    _store_path().mkdir()

    with pytest.raises(OSError):
        overrides.set_override("Oshi no Ko S2", OSHI_S2)

    assert overrides.get_override("Oshi no Ko S2") is None
    assert overrides.revision() == 0
    assert hub.notified == []
    assert not _store_path().with_suffix(".tmp").exists()


def test_malformed_store_loads_as_empty():
    _store_path().write_text("{not json", encoding="utf-8")

    assert overrides.get_override("Oshi no Ko S2") is None


def test_store_that_is_not_utf8_loads_as_empty():
    _store_path().write_bytes(b"\xff\xfe")

    assert overrides.get_override("Oshi no Ko S2") is None
    assert overrides.get_override("Frieren") is None


def test_store_entries_without_an_int_id_are_skipped():
    good = {"query": "Oshi no Ko S2", **OSHI_S2, "at": 1.0}
    _store_path().write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": {
                    "oshi no ko s2": good,
                    "frieren": {"query": "Frieren", "id": "5"},
                    "other": "not a dict",
                },
            }
        ),
        encoding="utf-8",
    )

    assert overrides.get_override("Oshi no Ko S2") == _manual(OSHI_S2)
    assert overrides.get_override("Frieren") is None
    assert overrides.get_override("other") is None


def test_mapping_of_a_file_uses_its_season():
    overrides.set_override("Oshi no Ko", {**OSHI_S2, "id": 150672})
    assert overrides.get_override(overrides.series_key(OSHI_SRC)) is None

    overrides.set_override("Oshi no Ko S2", OSHI_S2)

    assert overrides.get_override(overrides.series_key(OSHI_SRC))["id"] == 166531
    assert overrides.get_override(overrides.series_key("")) is None


@pytest.fixture
def searches(monkeypatch):
    """Empty resolve cache and catalog; AniList answers searches with `answer` and logs them."""
    monkeypatch.setattr(anilist_resolve, "_cache", {})
    monkeypatch.setattr(anilist_catalog, "_loaded", False)
    monkeypatch.setattr(anilist_catalog, "_catalog", {})
    monkeypatch.setattr(anilist_catalog, "_title_map", {})
    monkeypatch.setattr(anilist_catalog, "_misses", {})
    monkeypatch.setattr(anilist_resolve, "is_rate_limited", lambda: False)
    log: list = []
    state = {"answer": []}

    def search(q):
        log.append(q)
        return state["answer"]

    def search_batch(queries, **kwargs):
        log.append(list(queries))
        return dict.fromkeys(queries, state["answer"])

    monkeypatch.setattr(anilist_resolve, "_graphql_search", search)
    monkeypatch.setattr(anilist_resolve, "_graphql_search_batch", search_batch)
    return log, state


def test_manual_mapping_beats_cached_and_catalog_matches(searches):
    log, state = searches
    state["answer"] = [SOME_SHOW]
    assert anilist_resolve._resolve("Some Show")["id"] == 1
    assert anilist_resolve._cache
    assert anilist_catalog._title_map["some show"]["id"] == 1
    asked = len(log)

    overrides.set_override("Some Show", OSHI_S2)

    assert anilist_resolve._resolve("Some Show") == _manual(OSHI_S2)
    assert anilist_resolve.resolve_many(["Some Show"]) == {"Some Show": _manual(OSHI_S2)}
    assert len(log) == asked

    overrides.clear_override("Some Show")

    assert anilist_resolve._resolve("Some Show")["id"] == 1
    assert anilist_resolve.resolve_many(["Some Show"])["Some Show"]["id"] == 1
    assert len(log) == asked


def test_file_source_finds_the_mapping_of_its_series(searches):
    overrides.set_override(overrides.series_key("Frieren - 05.mkv"), {**OSHI_S2, "id": 154587})
    overrides.set_override("Steins;Gate", {**OSHI_S2, "id": 9253})

    assert targets.match_source("Frieren - 06.mkv")["id"] == 154587
    assert anilist_resolve._resolve("Steins;Gate 0")["id"] != 9253


def test_forget_misses_keeps_mappings(searches):
    overrides.set_override("Oshi no Ko S2", OSHI_S2)

    anilist_resolve.forget_misses()
    _restart()

    assert anilist_resolve._resolve("Oshi no Ko S2") == _manual(OSHI_S2)


def test_episode_file_belongs_to_the_mapped_media_only(searches, monkeypatch):
    monkeypatch.setattr(
        anilist_catalog, "try_match", lambda q: {"id": 1, "mode": "catalog_map", "title": q}
    )
    overrides.set_override("Oshi no Ko S2", OSHI_S2)

    assert anilist_resolve._file_resolves_to_media(OSHI_SRC, 166531) is True
    assert anilist_resolve._file_resolves_to_media(OSHI_SRC, 1) is False

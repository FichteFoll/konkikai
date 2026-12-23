"""Season-aware local catalog matching (`catalog.try_match`) for the Re:Zero franchise."""

from __future__ import annotations

import time

import pytest
import rezero_media

from konkikai.anilist import catalog as anilist_catalog
from konkikai.anilist import relations as anime_relations

_TITLE = "ReZero kara Hajimeru Isekai Seikatsu"


def _remember(*media: dict) -> None:
    for m in media:
        anilist_catalog.remember_media(m, save=False)


@pytest.fixture
def catalog(monkeypatch):
    """Empty catalog in memory, anime-relations loaded from the quoted rules."""
    monkeypatch.setattr(anilist_catalog, "_loaded", True)
    monkeypatch.setattr(anilist_catalog, "_catalog", {})
    monkeypatch.setattr(anilist_catalog, "_title_map", {})
    monkeypatch.setattr(anilist_catalog, "_misses", {})
    monkeypatch.setattr(
        anime_relations, "_rules", anime_relations._parse_rules(rezero_media.RELATIONS)
    )
    monkeypatch.setattr(anime_relations, "_loaded_at", time.time())


@pytest.fixture
def franchise(catalog):
    _remember(*rezero_media.FRANCHISE)


@pytest.mark.parametrize(
    ("prefix", "extension"),
    [("", ".mkv"), ("", ".mpg"), ("https://example.org/d/", ".mkv?token=1")],
)
def test_catalog_matches_file_name_by_title_key(franchise, prefix, extension):
    result = anilist_catalog.try_match(
        f"{prefix}{_TITLE} S4 E17 [1080p][AAC][JapDub][GerEngSub][Web-DL]{extension}"
    )

    assert result["id"] == 189046
    assert result["mode"] == "catalog_key"
    assert "episode" not in result


def test_catalog_picks_the_requested_season(franchise):
    season_3 = anilist_catalog.try_match(f"{_TITLE} S3")

    assert season_3["id"] == 163134
    assert not anilist_catalog.is_weak_match(season_3)
    assert anilist_catalog.try_match(_TITLE)["id"] == 21355


def test_catalog_fuzzy_respects_season(catalog):
    _remember(rezero_media.by_id(163134), rezero_media.by_id(189046))

    result = anilist_catalog.try_match("Re Zero kara Hajimeru Isekai Seikatzu S4")

    assert result["id"] == 189046
    assert not anilist_catalog.is_weak_match(result)


@pytest.mark.parametrize(
    "title",
    [
        "Re:Zero kara Hajimeru Isekai Seikatsu 2nd Season Part 2",
        f"{_TITLE} S2 Part 2",
    ],
)
def test_catalog_matches_the_requested_part(franchise, title):
    assert anilist_catalog.try_match(title)["id"] == 119661


def test_catalog_keeps_a_trailing_number_of_the_series(catalog):
    _remember(
        {"id": 9253, "title": {"romaji": "Steins;Gate"}},
        {"id": 21127, "title": {"romaji": "Steins;Gate 0"}},
    )

    assert anilist_catalog.try_match("Steins;Gate 0")["id"] == 21127


def test_catalog_reads_the_season_of_an_sxxeyy_stem(franchise):
    result = anilist_catalog.try_match("Re Zero kara Hajimeru Isekai Seikatsu S02E05 [1080p]")

    assert result["id"] == 108632
    assert "episode" not in result


def test_catalog_fuzzy_reaches_a_season_named_only_in_another_title(catalog):
    _remember(
        {"id": 21459, "title": {"romaji": "Boku no Hero Academia", "english": "My Hero Academia"}},
        {
            "id": 104276,
            "title": {"romaji": "Boku no Hero Academia 4", "english": "My Hero Academia Season 4"},
        },
    )

    assert anilist_catalog.try_match("Boku no Hero Academia S4")["id"] == 104276


def _count_fuzzy_builds(monkeypatch) -> list[int]:
    """Counts catalog scans of `_fuzzy_choices`, which only a build does."""
    builds = [0]
    original = anilist_catalog._name_key

    def counting(name):
        builds[0] += 1
        return original(name)

    monkeypatch.setattr(anilist_catalog, "_name_key", counting)
    return builds


def _step3_builds(monkeypatch, query: str) -> int:
    """`_name_key` calls of a `try_match` beyond step 1's, which reads every name once."""
    builds = _count_fuzzy_builds(monkeypatch)
    anilist_catalog.try_match(query)
    return builds[0]


def test_fuzzy_choices_are_reused_until_the_catalog_changes(franchise, monkeypatch):
    names = sum(len(anilist_catalog._entry_names(e)) for e in anilist_catalog._catalog.values())

    first = _step3_builds(monkeypatch, "Unrelated Show Without Match S2")
    second = _step3_builds(monkeypatch, "Another Unrelated Show S2")

    assert first > names  # step 1 plus the build
    assert second <= names  # step 1 alone

    anilist_catalog.remember_media(
        {"id": 999001, "title": {"romaji": "Unrelated Show Without Matches S2"}}, save=False
    )

    assert "unrelated show without matches" in anilist_catalog._fuzzy_choices(2, None)
    assert _step3_builds(monkeypatch, "Another Unrelated Show S2") > names

"""Season-aware local catalog matching (`catalog.try_match`) for the Re:Zero franchise."""

from __future__ import annotations

import time

import pytest

import rezero_media
from playerctl_web.anilist import catalog as anilist_catalog
from playerctl_web.anilist import relations as anime_relations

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


def test_catalog_matches_file_name_by_title_key(franchise):
    result = anilist_catalog.try_match(
        f"{_TITLE} S4 E17 [1080p][AAC][JapDub][GerEngSub][Web-DL].mkv"
    )

    assert result["id"] == 189046
    assert not anilist_catalog.is_weak_match(result)
    assert result["episode"] == 17


def test_catalog_picks_the_requested_season(franchise):
    season_3 = anilist_catalog.try_match(f"{_TITLE} S3")

    assert season_3["id"] == 163134
    assert not anilist_catalog.is_weak_match(season_3)
    assert anilist_catalog.try_match(_TITLE)["id"] == 21355


def test_catalog_season_2_episode_17_redirects_to_part_2(franchise):
    part_2 = anilist_catalog.try_match(f"{_TITLE} S2 E17 [1080p].mkv")
    part_1 = anilist_catalog.try_match(f"{_TITLE} S2 E05 [1080p].mkv")

    assert (part_2["id"], part_2["episode"], part_2.get("redirectedFrom")) == (119661, 4, 108632)
    assert (part_1["id"], part_1["episode"]) == (108632, 5)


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

    assert (result["id"], result["episode"]) == (108632, 5)


def test_catalog_fuzzy_reaches_a_season_named_only_in_another_title(catalog):
    _remember(
        {"id": 21459, "title": {"romaji": "Boku no Hero Academia", "english": "My Hero Academia"}},
        {
            "id": 104276,
            "title": {"romaji": "Boku no Hero Academia 4", "english": "My Hero Academia Season 4"},
        },
    )

    assert anilist_catalog.try_match("Boku no Hero Academia S4")["id"] == 104276

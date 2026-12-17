"""The display fields built from an aniparse result."""

from __future__ import annotations

import pytest

from konkikai.media import parse


def _series(**fields) -> dict:
    return {"series": [fields]}


def test_the_year_is_added_to_the_title():
    parsed = _series(title="Pocket Monsters", year=[{"number": 2023}], episode=[{"number": 99}])

    assert parse.display_of(parsed) == {
        "title": "Pocket Monsters (2023)",
        "episode": 99,
        "episodeTitle": None,
        "year": 2023,
    }


def test_a_later_season_follows_the_year():
    parsed = _series(title="Some Show", year=[{"number": 2026}], season=[{"number": 2}])

    assert parse.display_of(parsed)["title"] == "Some Show (2026) S2"


def test_a_later_season_is_not_repeated():
    parsed = _series(title="Some Show S2", season=[{"number": 2}])

    assert parse.display_of(parsed)["title"] == "Some Show S2"


def test_the_first_season_adds_nothing():
    parsed = _series(title="Some Show", season=[{"number": 1}])

    assert parse.display_of(parsed)["title"] == "Some Show"


def test_a_bool_is_neither_a_year_nor_a_season():
    parsed = _series(title="Some Show", year=[{"number": True}], season=[{"number": True}])

    assert parse.display_of(parsed) == {
        "title": "Some Show",
        "episode": None,
        "episodeTitle": None,
        "year": None,
    }


def test_an_episode_title_equal_to_the_series_title_is_dropped():
    parsed = _series(title="Some Show", episode=[{"number": 3, "title": "Some Show"}])

    assert parse.display_of(parsed)["episodeTitle"] is None


def test_an_episode_title_equal_to_the_built_title_is_dropped():
    parsed = _series(
        title="Some Show",
        year=[{"number": 2026}],
        episode=[{"number": 3, "title": "Some Show (2026)"}],
    )

    assert parse.display_of(parsed)["episodeTitle"] is None


def test_a_different_episode_title_is_kept():
    parsed = _series(title="Some Show", episode=[{"number": 3, "title": " The Start "}])

    assert parse.display_of(parsed)["episodeTitle"] == "The Start"


def test_without_a_series_title_the_episode_title_is_kept():
    parsed = _series(episode=[{"number": 34, "title": "Telepathy"}])

    assert parse.display_of(parsed) == {
        "title": None,
        "episode": 34,
        "episodeTitle": "Telepathy",
        "year": None,
    }


@pytest.mark.parametrize(
    "parsed",
    [None, {}, _series(year=[{"number": 2023}])],
    ids=["none", "empty", "only-a-year"],
)
def test_nothing_to_show_gives_no_display(parsed):
    assert parse.display_of(parsed) is None

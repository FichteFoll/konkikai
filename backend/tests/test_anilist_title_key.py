"""Season-aware AniList title keys (`catalog.title_key`, `key_matches`)."""

from __future__ import annotations

import pytest
import rezero_media

from konkikai.anilist.catalog import TitleKey, key_matches, split_joined_words, title_key

_REZERO_ROMAJI = "re zero kara hajimeru isekai seikatsu"
_REZERO_ENGLISH = "re zero starting life in another world"


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("ReZero kara Hajimeru Isekai Seikatsu S4", TitleKey(_REZERO_ROMAJI, 4, None)),
        ("Re:Zero kara Hajimeru Isekai Seikatsu 4th Season", TitleKey(_REZERO_ROMAJI, 4, None)),
        ("Re:ZERO -Starting Life in Another World- Season 4", TitleKey(_REZERO_ENGLISH, 4, None)),
        ("Re:Zero kara Hajimeru Isekai Seikatsu 2nd Season Part 2", TitleKey(_REZERO_ROMAJI, 2, 2)),
        (
            "Re:ZERO -Starting Life in Another World- Season 2 Part 2",
            TitleKey(_REZERO_ENGLISH, 2, 2),
        ),
        ("Foo Cour 2", TitleKey("foo", 1, 2)),
        ("Re:Zero kara Hajimeru Isekai Seikatsu", TitleKey(_REZERO_ROMAJI, 1, None)),
        (
            "Re:Zero kara Hajimeru Isekai Seikatsu (2020)",
            TitleKey(f"{_REZERO_ROMAJI} 2020", 1, None),
        ),
        ("Steins;Gate 0", TitleKey("steins gate 0", 1, None)),
    ],
)
def test_title_key(title, expected):
    assert title_key(title) == expected


def test_title_key_series_ignores_spacing_and_punctuation():
    joined = title_key("ReZero kara Hajimeru Isekai Seikatsu")
    assert joined.series == title_key("Re:Zero kara Hajimeru Isekai Seikatsu").series
    assert joined.series == title_key("Re Zero kara Hajimeru Isekai Seikatsu").series


def test_key_matches_season_and_part():
    s2 = title_key("ReZero kara Hajimeru Isekai Seikatsu S2")
    s2_part1 = title_key("Re:Zero kara Hajimeru Isekai Seikatsu 2nd Season Part 1")
    s2_part2 = title_key("Re:Zero kara Hajimeru Isekai Seikatsu 2nd Season Part 2")

    assert key_matches(s2, title_key("Re:Zero kara Hajimeru Isekai Seikatsu 2nd Season"))
    assert key_matches(s2, s2_part1)
    assert not key_matches(s2, s2_part2)

    assert key_matches(s2_part2, s2_part2)
    assert not key_matches(s2_part2, s2)
    assert not key_matches(s2_part2, s2_part1)

    s4 = title_key("ReZero kara Hajimeru Isekai Seikatsu S4")
    assert not key_matches(s4, title_key("Re:Zero kara Hajimeru Isekai Seikatsu 3rd Season"))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ReZero", "Re Zero"),
        ("DanMachi", "Dan Machi"),
        ("SPYxFAMILY", "SPYxFAMILY"),
        ("86", "86"),
        ("Re:Zero", "Re:Zero"),
        ("Nüwu", "Nüwu"),
    ],
)
def test_split_joined_words(text, expected):
    assert split_joined_words(text) == expected


def test_fake_search_reproduces_observed_anilist():
    def ids(query):
        return [m["id"] for m in rezero_media.fake_search(query)]

    assert ids("ReZero kara Hajimeru Isekai Seikatsu Season 4") == []
    assert ids("Rezero") == [21355]
    assert ids("Re Zero kara Hajimeru Isekai Seikatsu Season 4") == [189046]
    assert ids("Re Zero kara Hajimeru Isekai Seikatsu") == [
        21355,
        163134,
        119661,
        189046,
        108632,
        100049,
    ]

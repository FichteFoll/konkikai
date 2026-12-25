"""Explicit closing markers named after their sections in ``playlist_markers``."""

from konkikai.syncplay.playlist_markers import (
    close_sections,
    format_section_marker,
    name_section_ends,
)


def _marker(name: str, left: int = 25, right: int = 25) -> str:
    return f"{'-' * left}[{name}]{'-' * right}"


# Shape of a room playlist edited in several clients: one start marker renamed
# elsewhere, sections ended only by the next marker, and an empty section.
ROOM = [
    "Alpha Show E01 [1080p].mkv",
    "Alpha Show E02 [1080p].mkv",
    "Beta Show E04 [1080p].mkv",
    "-" * 56,
    "Gamma Show E02 [1080p].mkv",
    "Delta Show E02 [1080p].mkv",
    _marker("test group renamed"),
    "Epsilon Show E11 [1080p].mkv",
    "Zeta Show E09v2 [1080p].mkv",
    _marker("/test group"),
    _marker("old firsts", 19, 15),
    "Eta Show Extra Part [1080p].mkv",
    "[Grp] Theta Show - 01 [1080p].mkv",
    _marker("new firsts", 18, 15),
    "-" * 50,
    _marker("test group", 25, 26),
    "Iota Show E08 [1080p].mkv",
    "[Grp] Kappa Show (2025).mkv",
    _marker("/test group", 25, 27),
]


def test_closing_marker_of_a_section_renamed_elsewhere_gets_its_name():
    expected = list(ROOM)
    expected[9] = _marker("/test group renamed")

    assert name_section_ends(ROOM) == expected


def test_sections_that_end_at_the_next_marker_get_closing_markers():
    # Hyphen counts 50 to 52 are taken by other markers.
    expected = [
        *ROOM[:13],
        _marker("/old firsts", 25, 28),
        ROOM[13],
        _marker("/new firsts", 25, 29),
        *ROOM[14:],
    ]

    assert close_sections(ROOM) == expected


def test_a_section_at_the_end_of_the_playlist_gets_a_closing_marker():
    assert close_sections([_marker("a"), "a.mkv"]) == [_marker("a"), "a.mkv", _marker("/a", 25, 26)]
    assert close_sections([_marker("/stray"), "a.mkv"]) == [_marker("/stray"), "a.mkv"]


def test_stray_and_matching_closing_markers_stay():
    files = ["-" * 20, _marker("/stray"), _marker("a"), "a.mkv", _marker("/a")]
    assert name_section_ends(files) == files


def test_renamed_closing_marker_does_not_duplicate_a_line():
    files = [_marker("a"), "a.mkv", _marker("/a"), _marker("a", 25, 26), "b.mkv", _marker("/b")]
    assert name_section_ends(files)[5] == _marker("/a") + "-"


def test_section_marker_avoids_the_hyphen_counts_of_existing_markers():
    assert format_section_marker("played", []) == _marker("played")
    assert format_section_marker("[pla]yed", ["a.mkv"]) == _marker("played")
    # 50 and 51 hyphens are taken
    existing = [_marker("a"), _marker("/a", 25, 26), "-" * 10 + "x"]
    assert format_section_marker("played", existing) == _marker("played", 25, 27)

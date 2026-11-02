"""Closing markers named after their sections in ``playlist_markers``."""

from playerctl_web.syncplay.playlist_markers import name_section_ends


def _marker(name: str, left: int = 25, right: int = 25) -> str:
    return f"{'-' * left}[{name}]{'-' * right}"


def test_closing_marker_of_a_section_renamed_elsewhere_gets_its_name():
    # Shape of a room playlist after another client renamed only a start marker.
    files = [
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
    expected = list(files)
    expected[9] = _marker("/test group renamed")

    assert name_section_ends(files) == expected


def test_stray_and_matching_closing_markers_stay():
    files = ["-" * 20, _marker("/stray"), _marker("a"), "a.mkv", _marker("/a")]
    assert name_section_ends(files) == files


def test_renamed_closing_marker_does_not_duplicate_a_line():
    files = [_marker("a"), "a.mkv", _marker("/a"), _marker("a", 25, 26), "b.mkv", _marker("/b")]
    assert name_section_ends(files)[5] == _marker("/a") + "-"

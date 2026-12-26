"""Metadata format, room names, entry identity and the played section of sub-playlists."""

import pytest

from konkikai.subplaylists import entries, metadata
from konkikai.subplaylists.metadata import Metadata, PlayedRule, SubList


def _marker(name: str, left: int = 25, right: int = 25) -> str:
    return f"{'-' * left}[{name}]{'-' * right}"


PLAYED = _marker("played")
PLAYED_END = _marker("/played")

# --- metadata ---


def test_metadata_round_trips():
    lines = [metadata.FORMAT_LINE, "played 60 30.5", "042 Cozy", "917 Isekai backlog"]
    meta = metadata.parse(lines)

    assert meta.lists == [SubList("042", "Cozy"), SubList("917", "Isekai backlog")]
    assert meta.rule == PlayedRule(60.0, 30.5)
    assert meta.custom_rule
    assert metadata.format_lines(meta) == lines


def test_empty_metadata_has_no_lists_and_the_default_rule():
    meta = metadata.parse([])

    assert meta.lists == []
    assert meta.rule == PlayedRule(50.0, 25.0)
    assert not meta.custom_rule
    assert metadata.format_lines(meta) == []


def test_default_rule_is_not_written_unless_it_was_set():
    meta = metadata.parse([metadata.FORMAT_LINE, "042 Cozy"])
    assert metadata.format_lines(meta) == [metadata.FORMAT_LINE, "042 Cozy"]

    meta.custom_rule = True
    assert metadata.format_lines(meta) == [metadata.FORMAT_LINE, "played 50 25", "042 Cozy"]


def test_only_a_custom_rule_keeps_the_metadata_without_lists():
    meta = Metadata([], PlayedRule(70.0, 20.0), True)
    assert metadata.format_lines(meta) == [metadata.FORMAT_LINE, "played 70 20"]


@pytest.mark.parametrize(
    "line",
    [
        "played",
        "played 50",
        "played 0 25",
        "played 50 101",
        "played x 25",
        "played 50 -1",
        "played 50 25 1",
        "played nan 25",
    ],
)
def test_invalid_played_lines_fall_back_to_the_defaults(line):
    meta = metadata.parse([metadata.FORMAT_LINE, line, "042 Cozy"])

    assert meta.rule == PlayedRule(50.0, 25.0)
    assert not meta.custom_rule
    assert meta.lists == [SubList("042", "Cozy")]


def test_played_rule_accepts_the_bounds():
    assert metadata.parse([metadata.FORMAT_LINE, "played 100 0.5"]).rule == PlayedRule(100.0, 0.5)


def test_duplicate_ids_keep_the_first_and_unknown_lines_are_ignored():
    meta = metadata.parse(
        [
            metadata.FORMAT_LINE,
            "042 Cozy",
            "042 Other",
            "foo bar",
            "12 Short",
            "5000 Long",
            "043 Two",
        ]
    )

    assert meta.lists == [SubList("042", "Cozy"), SubList("043", "Two")]


def test_a_foreign_first_line_is_rejected():
    with pytest.raises(metadata.ForeignMetadata):
        metadata.parse(["Some other room playlist", metadata.FORMAT_LINE])
    with pytest.raises(metadata.ForeignMetadata):
        metadata.parse(["konkikai-subplaylists 2"])


def test_room_names():
    assert metadata.meta_room("anime") == "anime_knk"
    assert metadata.sub_room("anime", "042") == "anime_042"


def test_rooms_fit_up_to_four_characters_less_than_the_maximum():
    assert metadata.rooms_fit("a" * 31, 35)
    assert not metadata.rooms_fit("a" * 32, 35)


def test_new_id_redraws_while_taken():
    draws = iter([42, 42, 7, 917])

    assert metadata.new_id({"042"}, lambda n: next(draws)) == "007"
    assert metadata.new_id({"042", "007"}, lambda n: next(draws)) == "917"


def test_new_id_draws_below_one_thousand_with_leading_zeros():
    seen = []
    metadata.new_id(set(), lambda n: seen.append(n) or 5)
    assert seen == [1000]
    assert metadata.new_id(set(), lambda n: 5) == "005"


def test_new_id_fails_when_every_id_is_taken():
    taken = {f"{i:03d}" for i in range(1000)}
    with pytest.raises(RuntimeError):
        metadata.new_id(taken, lambda n: 0)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Cozy", "Cozy"),
        ("  Cozy  ", "Cozy"),
        ("a" * 60, "a" * 60),
        ("", None),
        ("   ", None),
        ("a" * 61, None),
        ("two\nlines", None),
        ("two\rlines", None),
        ("-" * 10 + " x", None),
        ("  " + "-" * 10, None),
        ("-" * 9 + " x", "-" * 9 + " x"),
    ],
)
def test_valid_name(name, expected):
    assert metadata.valid_name(name) == expected


# --- entry identity ---


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("/media/a/Show - 01.mkv", "Show - 01.mkv", True),
        (R"C:\anime\Show - 01.mkv", "/srv/Show - 01.mkv", True),
        ("https://x.org/v/1", "https://x.org/v/1", True),
        ("https://x.org/v/1", "https://x.org/v/1?t=2", False),
        ("user@host/dir/a.mkv", "a.mkv", False),
        (PLAYED, PLAYED, False),
    ],
)
def test_same_entry_table(a, b, same):
    assert entries.same_entry(a, b) is same
    assert entries.same_entry(b, a) is same


def test_entry_keys():
    assert entries.entry_key("/media/a/Show - 01.mkv") == "Show - 01.mkv"
    assert entries.entry_key("/media/a/dir/") == "dir"
    assert entries.entry_key("  https://x.org/v/1 ") == "https://x.org/v/1"
    assert entries.entry_key("user@host/dir/a.mkv") == "user@host/dir/a.mkv"
    assert entries.entry_key(PLAYED) is None
    assert entries.entry_key("-" * 10) is None
    assert entries.entry_key("  ") is None
    assert entries.entry_key("") is None
    assert entries.entry_key("/") is None
    assert entries.entry_key("\\") is None


# --- played section ---


def test_played_section_is_the_first_one_named_played():
    files = ["a.mkv", _marker("other"), "b.mkv", _marker("/other"), PLAYED, "c.mkv", PLAYED_END]
    assert entries.played_section(files) == (4, 6)
    assert entries.played_section(["a.mkv", _marker("other"), "b.mkv", _marker("/other")]) is None
    assert entries.played_section([]) is None


def test_move_to_played_creates_the_section_at_the_top():
    result = entries.move_to_played(["a.mkv", "b.mkv", "c.mkv"], "b.mkv")

    assert result[0] == PLAYED
    assert result[1] == "b.mkv"
    assert result[2].startswith("-" * 25 + "[/played]")
    assert result[3:] == ["a.mkv", "c.mkv"]
    assert entries.played_section(result) == (0, 2)


def test_move_to_played_appends_to_the_end_of_the_section():
    files = [PLAYED, "x.mkv", PLAYED_END, "a.mkv", "b.mkv"]

    assert entries.move_to_played(files, "b.mkv") == [
        PLAYED,
        "x.mkv",
        "b.mkv",
        PLAYED_END,
        "a.mkv",
    ]


def test_move_to_played_is_idempotent():
    files = [PLAYED, "b.mkv", PLAYED_END, "a.mkv"]

    assert entries.move_to_played(files, "b.mkv") is None
    assert entries.move_to_played(files, "/other/dir/b.mkv") is None
    assert entries.move_to_played(files, "zzz.mkv") is None
    assert entries.move_to_played(files, PLAYED) is None


def test_move_to_played_removes_every_match_outside_the_section():
    files = ["/a/b.mkv", PLAYED, "x.mkv", PLAYED_END, "c.mkv", "/z/b.mkv"]

    assert entries.move_to_played(files, "b.mkv") == [
        PLAYED,
        "x.mkv",
        "/a/b.mkv",
        PLAYED_END,
        "c.mkv",
    ]


def test_move_to_played_moves_a_copy_that_is_also_in_the_section():
    files = [PLAYED, "b.mkv", PLAYED_END, "/a/b.mkv", "c.mkv"]

    assert entries.move_to_played(files, "b.mkv") == [PLAYED, "b.mkv", PLAYED_END, "c.mkv"]


def test_move_to_played_matches_by_base_name():
    files = ["/srv/show/a.mkv", "b.mkv"]

    result = entries.move_to_played(files, R"C:\x\a.mkv")

    assert result is not None
    assert result[:2] == [PLAYED, "/srv/show/a.mkv"]
    assert result[3:] == ["b.mkv"]


def test_move_to_played_matches_network_entries_exactly():
    files = ["https://x.org/v/1", "https://x.org/v/1?t=2"]

    result = entries.move_to_played(files, "https://x.org/v/1")

    assert result is not None
    assert result[1] == "https://x.org/v/1"
    assert result[3] == "https://x.org/v/1?t=2"


def test_move_to_played_uses_a_marker_with_an_unused_hyphen_count():
    other = _marker("other")
    files = [other, "a.mkv", _marker("/other", 25, 26)]

    result = entries.move_to_played(files, "a.mkv")

    assert result is not None
    assert result[0] == _marker("played", 25, 27)


# --- list helpers ---


def test_remove_matching_reports_indices_ascending():
    files = ["/a/x.mkv", PLAYED, "y.mkv", PLAYED_END, "z.mkv", "/b/x.mkv"]

    rest, removed = entries.remove_matching(files, {"x.mkv", "z.mkv"})

    assert rest == [PLAYED, "y.mkv", PLAYED_END]
    assert removed == [(0, "/a/x.mkv"), (4, "z.mkv"), (5, "/b/x.mkv")]
    assert entries.remove_matching(files, set()) == (files, [])


def test_append_missing_skips_entries_the_list_already_has():
    files = ["/a/x.mkv", "https://h/1"]

    result = entries.append_missing(
        files, ["x.mkv", "y.mkv", "https://h/1", "https://h/2", "/q/y.mkv"]
    )

    assert result == ["/a/x.mkv", "https://h/1", "y.mkv", "https://h/2"]
    assert files == ["/a/x.mkv", "https://h/1"]


def test_append_missing_appends_markers_as_given():
    assert entries.append_missing(["a.mkv"], [PLAYED, "b.mkv"]) == ["a.mkv", PLAYED, "b.mkv"]


def test_clear_played_drops_the_section_with_its_markers():
    files = ["a.mkv", PLAYED, "x.mkv", "y.mkv", PLAYED_END, "b.mkv"]

    assert entries.clear_played(files) == (["a.mkv", "b.mkv"], 2)
    assert entries.clear_played(["a.mkv"]) == (["a.mkv"], 0)


def test_played_section_without_closing_marker_ends_at_the_next_marker():
    other = _marker("other")

    assert entries.played_section([PLAYED, "x.mkv", other, "y.mkv"]) == (0, 2)
    assert entries.played_section(["a.mkv", PLAYED, "x.mkv"]) == (1, 3)


def test_clear_played_keeps_the_marker_that_ends_an_unclosed_section():
    other = _marker("other")
    files = [PLAYED, "x.mkv", other, "y.mkv", _marker("/other")]

    assert entries.clear_played(files) == ([other, "y.mkv", _marker("/other")], 1)
    assert entries.clear_played([PLAYED, "x.mkv", "-" * 20, "y.mkv"]) == (["-" * 20, "y.mkv"], 1)
    assert entries.clear_played(["a.mkv", PLAYED, "x.mkv"]) == (["a.mkv"], 1)

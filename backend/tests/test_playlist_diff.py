"""Added, removed and moved entries reported by ``diff_playlists``."""

from playerctl_web.syncplay.playlist_diff import Move, diff_playlists

START = f"{'-' * 25}[start]{'-' * 25}"
END = f"{'-' * 25}[/start]{'-' * 25}"


def test_one_added_entry():
    diff = diff_playlists(["a", "b"], ["a", "x", "b"])

    assert (diff.removed, diff.added, diff.moved) == ([], ["x"], [])


def test_one_removed_entry():
    diff = diff_playlists(["a", "b", "c"], ["a", "c"])

    assert (diff.removed, diff.added, diff.moved) == (["b"], [], [])


def test_move_first_to_last_is_one_move():
    diff = diff_playlists(["a", "b", "c", "d"], ["b", "c", "d", "a"])

    assert (diff.removed, diff.added, diff.moved) == ([], [], [Move("a", 0, 3)])


def test_move_last_to_first_is_one_move():
    diff = diff_playlists(["a", "b", "c", "d"], ["d", "a", "b", "c"])

    assert (diff.removed, diff.added, diff.moved) == ([], [], [Move("d", 3, 0)])


def test_move_indices_count_closing_section_markers():
    diff = diff_playlists([START, "a", END, "b", "c"], [START, END, "b", "c", "a"])

    assert diff.moved == [Move("a", 1, 4)]


def test_insertion_before_other_entries_moves_nothing():
    diff = diff_playlists(["a", "b", "c"], ["x", "y", "a", "b", "c"])

    assert (diff.added, diff.moved) == (["x", "y"], [])


def test_several_additions_and_removals():
    diff = diff_playlists(["a", "b", "c", "d"], ["a", "x", "c", "y", "z"])

    assert (diff.removed, diff.added, diff.moved) == (["b", "d"], ["x", "y", "z"], [])


def test_a_moved_block_of_three_is_three_moves():
    diff = diff_playlists(
        ["a", "b", "c", "d", "e", "f", "g", "h"],
        ["a", "e", "f", "g", "h", "b", "c", "d"],
    )

    assert [move.entry for move in diff.moved] == ["b", "c", "d"]


def test_closing_section_markers_are_ignored():
    diff = diff_playlists(["b"], [START, "a", END, "b"])

    assert (diff.removed, diff.added, diff.moved) == ([], [START, "a"], [])


def test_identical_lists_are_empty():
    diff = diff_playlists([START, "a", END, "b"], [START, "a", END, "b"])

    assert diff.empty
    assert not diff_playlists(["a"], ["b"]).empty

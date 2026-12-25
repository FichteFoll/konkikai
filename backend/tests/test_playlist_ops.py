from konkikai.syncplay.playlist_ops import apply_ops, normalize_playlist


def test_add_appends_and_skips_exact_duplicates():
    files, current = apply_ops(["a", "b"], [{"op": "add", "paths": ["b", "c"]}], "a")
    assert files == ["a", "b", "c"]
    assert current == "a"


def test_add_accepts_single_path():
    files, _ = apply_ops(["a"], [{"op": "add", "path": "b"}])
    assert files == ["a", "b"]


def test_add_at_index_keeps_order_of_several_paths():
    files, _ = apply_ops(["a", "b"], [{"op": "add", "paths": ["x", "y"], "at": 1}])
    assert files == ["a", "x", "y", "b"]


def test_remove():
    files, _ = apply_ops(["a", "b", "c"], [{"op": "remove", "paths": ["a", "c"]}])
    assert files == ["b"]


def test_move_paths_inserts_after_removal_in_paths_order():
    files, _ = apply_ops(
        ["a", "b", "c", "d"],
        [{"op": "move_paths", "paths": ["d", "b"], "to": 1}],
    )
    assert files == ["a", "d", "b", "c"]


def test_replace_of_current_item_returns_new_current_item():
    files, current = apply_ops(["a", "b"], [{"op": "replace", "old": "b", "new": "x"}], "b")
    assert files == ["a", "x"]
    assert current == "x"


def test_replace_of_other_item_keeps_current_item():
    _, current = apply_ops(["a", "b"], [{"op": "replace", "old": "b", "new": "x"}], "a")
    assert current == "a"


def test_set_replaces_the_list():
    files, _ = apply_ops(["a"], [{"op": "set", "files": ["x", "y"]}])
    assert files == ["x", "y"]


def test_unknown_op_and_non_dict_ops_are_ignored():
    files, _ = apply_ops(["a"], [{"op": "frobnicate"}, "junk", None])
    assert files == ["a"]


def test_empty_or_non_list_ops_leave_the_list_as_it_is():
    original = ["a", "b"]
    assert apply_ops(original, [], "a") == (["a", "b"], "a")
    assert apply_ops(original, None, "a") == (["a", "b"], "a")
    assert original == ["a", "b"]


def test_normalize_drops_later_duplicate():
    assert normalize_playlist(["a", "b", "a"]) == ["a", "b"]


def test_normalize_closes_a_section():
    marker = "-" * 25 + "[Show]" + "-" * 25
    files = normalize_playlist([marker, "a"])
    assert files[0] == marker
    assert files[1] == "a"
    assert len(files) == 3
    assert files[2].startswith("-" * 10)

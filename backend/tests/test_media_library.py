"""The shared index of the files under the media directories."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from konkikai.media import browser, library


@pytest.fixture
def roots(tmp_path, monkeypatch):
    """The media roots `browser._load_roots()` returns; tests append to the list."""
    configured: list[Path] = [tmp_path / "a"]
    configured[0].mkdir()
    monkeypatch.setattr(browser, "_load_roots", lambda: list(configured))
    return configured


@pytest.fixture
def walks(monkeypatch):
    """Count the walks of the index."""
    calls: list[tuple[Path, ...]] = []
    real_walk = library._walk

    def walk(roots):
        calls.append(tuple(roots))
        return real_walk(roots)

    monkeypatch.setattr(library, "_walk", walk)
    return calls


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return path


def _by_rel(snap: library.Snapshot) -> dict[str, library.LibraryFile]:
    return {f.rel: f for f in snap.files}


def test_files_carry_hidden_symlink_and_video_flags(roots, tmp_path):
    root = roots[0]
    _touch(root / "Show - 01.mkv")
    _touch(root / "notes.txt")
    _touch(root / ".hidden.mkv")
    _touch(root / ".dir" / "In - 01.mkv")
    target = _touch(tmp_path / "outside" / "Linked - 01.mkv")
    (root / "Link - 01.mkv").symlink_to(target)

    files = _by_rel(library.snapshot())

    assert set(files) == {
        "Show - 01.mkv",
        "notes.txt",
        ".hidden.mkv",
        ".dir/In - 01.mkv",
        "Link - 01.mkv",
    }
    show = files["Show - 01.mkv"]
    assert (show.name, show.path, show.root) == ("Show - 01.mkv", root / "Show - 01.mkv", 0)
    assert (show.hidden, show.symlink, show.video) == (False, False, True)
    assert files["notes.txt"].video is False
    assert files[".hidden.mkv"].hidden is True
    assert files[".dir/In - 01.mkv"].hidden is True
    link = files["Link - 01.mkv"]
    assert (link.symlink, link.path) == (True, root / "Link - 01.mkv")


def test_symlinked_directories_are_not_descended_and_broken_links_are_skipped(roots, tmp_path):
    root = roots[0]
    _touch(tmp_path / "outside" / "Deep - 01.mkv")
    (root / "linked-dir").symlink_to(tmp_path / "outside", target_is_directory=True)
    (root / "Broken - 01.mkv").symlink_to(tmp_path / "missing.mkv")

    assert library.snapshot().files == ()


def test_the_first_root_wins_among_same_named_files(roots, tmp_path):
    second = tmp_path / "b"
    roots.append(second)
    _touch(second / "Show - 01.mkv")
    _touch(roots[0] / "sub" / "Show - 01.mkv")

    hit = library.lookup(["/elsewhere/SHOW - 01.mkv"])["show - 01.mkv"]

    assert (hit.root, hit.rel) == (0, "sub/Show - 01.mkv")
    assert [f.root for f in library.snapshot().by_name["show - 01.mkv"]] == [0, 1]


def test_lookup_skips_a_vanished_file_for_the_next_same_named_one(roots, tmp_path):
    second = tmp_path / "b"
    roots.append(second)
    first = _touch(roots[0] / "Show - 01.mkv")
    _touch(second / "Show - 01.mkv")
    library.snapshot()
    first.unlink()

    assert library.lookup(["Show - 01.mkv"])["show - 01.mkv"].root == 1


def test_a_changed_root_list_rebuilds(roots, tmp_path, walks):
    library.snapshot()
    second = tmp_path / "b"
    _touch(second / "Show - 01.mkv")
    roots.append(second)

    snap = library.snapshot()

    assert len(walks) == 2
    assert snap.roots == (roots[0], second)
    assert "show - 01.mkv" in snap.by_name


def test_snapshot_is_reused_until_invalidated(roots, walks):
    first = library.snapshot()
    _touch(roots[0] / "New - 01.mkv")
    assert library.snapshot() is first

    library.invalidate()

    assert "new - 01.mkv" in library.snapshot().by_name
    assert len(walks) == 2


def test_snapshot_respects_max_age(roots, walks, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(library, "_now", lambda: now[0])
    library.snapshot()
    now[0] += library.MISS_REFRESH_S
    library.snapshot(max_age_s=library.MISS_REFRESH_S)
    assert len(walks) == 1

    now[0] += 1
    library.snapshot(max_age_s=library.MISS_REFRESH_S)
    assert len(walks) == 2


def test_an_invalidation_during_a_walk_makes_the_next_snapshot_walk_again(roots, monkeypatch):
    started = threading.Event()
    release = threading.Event()
    calls: list[int] = []
    real_walk = library._walk

    def blocking_walk(walk_roots):
        calls.append(len(calls))
        files = real_walk(walk_roots)
        if len(calls) == 1:
            started.set()
            assert release.wait(5)
        return files

    monkeypatch.setattr(library, "_walk", blocking_walk)
    walker = threading.Thread(target=library.snapshot)
    walker.start()
    assert started.wait(5)
    _touch(roots[0] / "Done - 01.mkv")
    library.invalidate()
    release.set()
    walker.join(5)

    assert "done - 01.mkv" in library.snapshot().by_name
    assert len(calls) == 2


def test_a_waiting_caller_shares_a_walk_only_when_it_started_after_the_caller_asked(
    roots, walks, monkeypatch
):
    """`early` asks before the walk starts and shares it, `late` asks during the walk and walks again.

    The clock moves on before the waiting callers get the build lock, and with every walk,
    so the age check alone would make both of them walk, in either order.
    """
    clock = [1000.0]
    monkeypatch.setattr(library, "_now", lambda: clock[0])
    counted_walk = library._walk

    def walk_taking_time(walk_roots):
        files = counted_walk(walk_roots)
        clock[0] += 1
        return files

    monkeypatch.setattr(library, "_walk", walk_taking_time)
    checked: dict[str, threading.Event] = {"early": threading.Event(), "late": threading.Event()}
    real_valid = library._valid_snapshot

    def valid_snapshot(walk_roots):
        result = real_valid(walk_roots)
        event = checked.get(threading.current_thread().name)
        if event is not None:
            event.set()
        return result

    monkeypatch.setattr(library, "_valid_snapshot", valid_snapshot)
    results: dict[str, library.Snapshot] = {}

    def ask(name: str) -> threading.Thread:
        thread = threading.Thread(
            target=lambda: results.__setitem__(name, library.snapshot(max_age_s=0)), name=name
        )
        thread.start()
        # Past its first check, the caller has taken its `asked_at` and goes for the build lock.
        assert checked[name].wait(5)
        return thread

    with library._build_lock:
        early = ask("early")
        clock[0] = 1001.0
        walked = library._rebuild(tuple(roots), "test")
        clock[0] = 1002.0
        late = ask("late")
        clock[0] = 1003.0
    early.join(5)
    late.join(5)

    assert len(walks) == 2
    assert results["late"] is not walked
    assert results["late"].built_at == 1003.0
    # `Snapshot.by_name` is a dict, so a snapshot is not hashable.
    assert results["early"] in (walked, results["late"])  # ruff: ignore[literal-membership]


def test_lookup_of_found_names_needs_no_refresh(roots, walks, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(library, "_now", lambda: now[0])
    _touch(roots[0] / "Show - 01.mkv")
    library.snapshot()
    now[0] += 10 * library.MISS_REFRESH_S

    assert set(library.lookup(["Show - 01.mkv"])) == {"show - 01.mkv"}
    assert len(walks) == 1


def test_lookup_of_a_missing_name_refreshes_at_most_every_miss_refresh(roots, walks, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(library, "_now", lambda: now[0])
    assert library.lookup(["Late - 01.mkv"]) == {}
    _touch(roots[0] / "Late - 01.mkv")
    assert library.lookup(["Late - 01.mkv"]) == {}
    assert len(walks) == 1

    now[0] += library.MISS_REFRESH_S + 1

    assert set(library.lookup(["Late - 01.mkv"])) == {"late - 01.mkv"}
    assert len(walks) == 2

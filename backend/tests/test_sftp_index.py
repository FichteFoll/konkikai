"""The in-memory index of the SFTP server's video files."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from konkikai.media.sftp import connection as sftp_connection
from konkikai.media.sftp import index as sftp_index
from konkikai.media.sftp import listing as sftp_listing

WAIT_S = 5.0


class _FakeListing:
    """Stands in for `listing.list_dir`, answering from `dirs`.

    A name ending in `/` is a folder.
    A folder whose value is an exception raises it.
    Folders in `truncated` report a truncated listing,
    and a folder in `blocks` waits for its event first.
    """

    def __init__(self, dirs: dict[str, list[str] | Exception]) -> None:
        self.dirs = dirs
        self.calls: list[str] = []
        self.truncated: set[str] = set()
        self.blocks: dict[str, threading.Event] = {}
        self.on_call = lambda path: None

    def __call__(self, path: str = "/", *, refresh: bool = False) -> dict[str, Any]:
        self.calls.append(path)
        self.on_call(path)
        if block := self.blocks.get(path):
            block.wait(WAIT_S)
        value = self.dirs[path]
        if isinstance(value, Exception):
            raise value
        entries = [
            {"name": name.rstrip("/"), "type": "dir" if name.endswith("/") else "file"}
            for name in value
        ]
        return {
            "ok": True,
            "path": path,
            "entries": entries,
            "truncated": path in self.truncated,
            "cached": False,
        }


@pytest.fixture
def fake_listing(monkeypatch):
    fake = _FakeListing({})
    monkeypatch.setattr(sftp_listing, "list_dir", fake)
    monkeypatch.setattr(sftp_connection, "server_hostname", lambda: "host")
    monkeypatch.setattr(sftp_connection, "server_port", lambda: 22)
    return fake


@pytest.fixture
def clock(monkeypatch):
    fake = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(sftp_index, "time", SimpleNamespace(monotonic=lambda: fake.now))
    return fake


def _paths(result: dict[str, Any]) -> list[str]:
    return [hit["path"] for hit in result["results"]]


def test_search_matches_every_word_ignoring_case_and_punctuation(fake_listing):
    fake_listing.dirs = {
        "/": ["Frieren/", "Re Zero/", "frieren extra.mkv"],
        "/Frieren": ["Frieren.NCED.02.mkv", "Frieren.NCED.02.nfo", "Frieren - 02.mkv"],
        "/Re Zero": ["Re_Zero - 05.mkv", "Re_Zero - 06.mkv"],
    }

    assert sftp_index.search("Frieren - NCED 02", "") == {
        "ok": True,
        "results": [
            {
                "name": "Frieren.NCED.02.mkv",
                "path": "/Frieren/Frieren.NCED.02.mkv",
                "source": "index",
            }
        ],
        "count": 1,
        "source": "index",
        "truncated": False,
        "warnings": [],
    }
    assert _paths(sftp_index.search("re:zero 05", "")) == ["/Re Zero/Re_Zero - 05.mkv"]
    assert _paths(sftp_index.search("FRIEREN", "")) == [
        "/frieren extra.mkv",
        "/Frieren/Frieren - 02.mkv",
        "/Frieren/Frieren.NCED.02.mkv",
    ]
    assert _paths(sftp_index.search("frieren 05", "")) == []
    assert sftp_index.search("- -", "")["results"] == []


def test_root_failure_is_remembered_for_a_while(fake_listing, clock):
    fake_listing.dirs = {"/": OSError("connection refused")}

    result = sftp_index.search("show", "")

    assert result["ok"] is False
    assert result["error"] == "index_failed"
    assert "connection refused" in result["message"]
    assert result["results"] == []
    assert sftp_index.search("show", "")["error"] == "index_failed"
    assert fake_listing.calls == ["/"]

    clock.now += sftp_index.INDEX_FAILURE_TTL_S + 1
    fake_listing.dirs = {"/": ["Show - 01.mkv"]}

    assert _paths(sftp_index.search("show", "")) == ["/Show - 01.mkv"]
    assert fake_listing.calls == ["/", "/"]


def test_search_caps_its_results(fake_listing, monkeypatch):
    monkeypatch.setattr(sftp_index, "MAX_RESULTS", 2)
    fake_listing.dirs = {"/": ["Show - 01.mkv", "Show - 02.mkv", "Show - 03.mkv"]}

    result = sftp_index.search("show", "")

    assert _paths(result) == ["/Show - 01.mkv", "/Show - 02.mkv"]
    assert result["count"] == 2
    assert result["truncated"] is True


def _warning(text: str) -> str:
    return (
        text + "; results may be incomplete."
        " Set a search folder or a search script for large servers."
    )


def test_depth_limit_keeps_shallow_folders(fake_listing, monkeypatch):
    monkeypatch.setattr(sftp_index, "INDEX_MAX_DEPTH", 1)
    fake_listing.dirs = {
        "/": ["A/", "root.mkv"],
        "/A": ["B/", "a.mkv"],
        "/A/B": ["b.mkv"],
    }

    result = sftp_index.search("mkv", "")

    assert _paths(result) == ["/A/a.mkv", "/root.mkv"]
    assert result["warnings"] == [_warning("Only folders up to 1 levels deep were read")]
    assert fake_listing.calls == ["/", "/A"]


@pytest.mark.parametrize(
    ("names", "expected_warnings"),
    [
        (["a.mkv", "b.mkv", "c.mkv"], [_warning("Reading stopped after 2 files")]),
        (["a.mkv", "b.mkv", "notes.txt"], []),
    ],
)
def test_files_limit_warns_only_beyond_it(fake_listing, monkeypatch, names, expected_warnings):
    monkeypatch.setattr(sftp_index, "INDEX_MAX_FILES", 2)
    fake_listing.dirs = {"/": names}

    result = sftp_index.search("mkv", "")

    assert _paths(result) == ["/a.mkv", "/b.mkv"]
    assert result["warnings"] == expected_warnings


def test_timeout_stops_the_walk(fake_listing, clock):
    fake_listing.dirs = {"/": ["A/", "root.mkv"], "/A": ["a.mkv"]}

    def advance(path: str) -> None:
        clock.now += sftp_index.INDEX_TIMEOUT_S + 1

    fake_listing.on_call = advance

    result = sftp_index.search("mkv", "")

    assert _paths(result) == ["/root.mkv"]
    assert result["warnings"] == [_warning("Reading stopped after 60 seconds")]
    assert fake_listing.calls == ["/"]


def test_truncated_listing_warns(fake_listing):
    fake_listing.dirs = {"/": ["Show - 01.mkv"]}
    fake_listing.truncated = {"/"}

    result = sftp_index.search("show", "")

    assert _paths(result) == ["/Show - 01.mkv"]
    assert result["warnings"] == [_warning("Folders with more than 2000 entries were read in part")]


def test_index_is_reused_until_expired_cleared_or_rooted_elsewhere(fake_listing, clock):
    fake_listing.dirs = {"/": ["A/"], "/A": ["Show - 01.mkv"]}

    assert _paths(sftp_index.search("show", "")) == ["/A/Show - 01.mkv"]
    assert _paths(sftp_index.search("show 01", "")) == ["/A/Show - 01.mkv"]
    assert fake_listing.calls == ["/", "/A"]

    clock.now += sftp_index.INDEX_TTL_S + 1
    sftp_index.search("show", "")
    assert fake_listing.calls == ["/", "/A", "/", "/A"]

    fake_listing.calls.clear()
    assert _paths(sftp_index.search("show", "/A/")) == ["/A/Show - 01.mkv"]
    assert fake_listing.calls == ["/A"]

    fake_listing.calls.clear()
    sftp_index.search("show", "/A")
    assert fake_listing.calls == []
    sftp_index.clear()
    sftp_index.search("show", "/A")
    assert fake_listing.calls == ["/A"]


def test_failing_sub_folder_is_skipped(fake_listing):
    fake_listing.dirs = {
        "/": ["A/", "B/", "C/"],
        "/A": ["a.mkv"],
        "/B": PermissionError("denied"),
        "/C": ["c.mkv"],
    }

    result = sftp_index.search("mkv", "")

    assert result["ok"] is True
    assert _paths(result) == ["/A/a.mkv", "/C/c.mkv"]
    assert result["warnings"] == []


def _wait_until(condition) -> None:
    deadline = time.monotonic() + WAIT_S
    while not condition():
        assert time.monotonic() < deadline, "condition not reached"
        time.sleep(0.005)


def test_concurrent_searches_share_one_walk(fake_listing, monkeypatch):
    fake_listing.dirs = {"/": ["Show - 01.mkv"]}
    release = threading.Event()
    fake_listing.blocks["/"] = release
    waiting: list[object] = []
    original_wait = sftp_index._wait

    def counting_wait(build) -> None:
        waiting.append(build)
        original_wait(build)

    monkeypatch.setattr(sftp_index, "_wait", counting_wait)
    results: list[dict[str, Any]] = []
    threads = [
        threading.Thread(target=lambda: results.append(sftp_index.search("show", "")))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()

    _wait_until(lambda: len(waiting) == 2)
    release.set()
    for thread in threads:
        thread.join(WAIT_S)

    assert waiting[0] is waiting[1]
    assert [_paths(result) for result in results] == [["/Show - 01.mkv"]] * 2
    assert fake_listing.calls == ["/"]


def test_cleared_walk_stops_before_its_next_folder(fake_listing):
    fake_listing.dirs = {"/": ["A/", "B/"], "/A": ["Show - 01.mkv"], "/B": ["Show - 02.mkv"]}
    release = threading.Event()
    fake_listing.blocks["/"] = release
    results: list[dict[str, Any]] = []
    searcher = threading.Thread(target=lambda: results.append(sftp_index.search("show", "")))
    searcher.start()

    _wait_until(lambda: fake_listing.calls == ["/"])
    dropped = sftp_index._running
    assert dropped is not None
    sftp_index.clear()
    release.set()
    searcher.join(WAIT_S)
    dropped.thread.join(WAIT_S)

    assert not dropped.thread.is_alive()
    assert _paths(results[0]) == ["/A/Show - 01.mkv", "/B/Show - 02.mkv"]
    # The dropped walk read only the root; the second walk read everything.
    assert fake_listing.calls == ["/", "/", "/A", "/B"]


def test_waiter_never_gets_an_expired_index_after_its_build_was_replaced(fake_listing, clock):
    fake_listing.dirs = {"/": ["Old - 01.mkv"]}
    assert _paths(sftp_index.search("01", "")) == ["/Old - 01.mkv"]
    clock.now += sftp_index.INDEX_TTL_S + 1
    fake_listing.dirs = {"/": ["New - 01.mkv"], "/other": ["Other - 01.mkv"]}
    release_home, release_other = threading.Event(), threading.Event()
    fake_listing.blocks = {"/": release_home, "/other": release_other}
    home: list[dict[str, Any]] = []
    other: list[dict[str, Any]] = []
    home_search = threading.Thread(target=lambda: home.append(sftp_index.search("01", "")))
    other_search = threading.Thread(target=lambda: other.append(sftp_index.search("01", "other")))

    home_search.start()
    _wait_until(lambda: fake_listing.calls == ["/", "/"])
    # A search with another search folder replaces the running build for the home folder.
    other_search.start()
    _wait_until(lambda: "/other" in fake_listing.calls)
    release_home.set()
    home_search.join(WAIT_S)
    release_other.set()
    other_search.join(WAIT_S)

    assert _paths(home[0]) == ["/New - 01.mkv"]
    assert _paths(other[0]) == ["/other/Other - 01.mkv"]


def test_search_gives_up_waiting_at_the_build_deadline(fake_listing, clock, monkeypatch):
    monkeypatch.setattr(sftp_index, "INDEX_TIMEOUT_S", 0.05)
    monkeypatch.setattr(sftp_connection, "SFTP_OP_TIMEOUT_S", 0.05)
    fake_listing.dirs = {"/": ["Show - 01.mkv"]}
    release = threading.Event()
    fake_listing.blocks["/"] = release

    try:
        first = sftp_index.search("show", "")
        assert first["error"] == "index_building"
        build = sftp_index._running
        assert build is not None
        timeouts: list[float | None] = []
        original_wait = build.done.wait

        def recording_wait(timeout: float | None = None) -> bool:
            timeouts.append(timeout)
            return original_wait(timeout)

        build.done.wait = recording_wait
        # Not left to the first wait: on Windows, it can end slightly before the deadline.
        clock.now = build.deadline + 1
        second = sftp_index.search("show", "")
        assert second == {
            "ok": False,
            "error": "index_building",
            "message": "The SFTP server is still being read, try again in a moment",
            "results": [],
        }
        assert second["results"] is not first["results"]
        assert timeouts == [0.0]
    finally:
        release.set()
    build.thread.join(WAIT_S)
    assert not build.thread.is_alive()
    assert fake_listing.calls == ["/"]

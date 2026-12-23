"""
In-memory index of the SFTP server's video files, the built-in search.

The first search walks the server breadth-first from the search folder
(`root`, ``""`` meaning the SFTP home folder) through `listing.list_dir`,
one folder at a time, and keeps the paths of the video files it finds.
Every later search, including a batch of many queries, answers from that index,
which is kept for ``INDEX_TTL_S`` per host, port and search folder.
`clear()` discards it, as the SFTP browse refresh does.

The walk runs in a background thread that all searches share.
Searches wait for it only until a deadline fixed when it started,
``INDEX_TIMEOUT_S + connection.SFTP_OP_TIMEOUT_S`` later,
and then answer `index_building` while the walk goes on.

The walk stops at ``INDEX_MAX_DEPTH`` folder levels, ``INDEX_MAX_FILES`` files
and ``INDEX_TIMEOUT_S`` seconds, and a listing cut off by `listing.list_dir`
also counts as a limit hit.
Each hit limit keeps what was read so far and adds a warning to every search result.
A folder that cannot be listed is skipped,
but a failure on the search folder itself fails the build,
which is remembered for ``INDEX_FAILURE_TTL_S``.

A path matches when it contains every word of the query, compared case-insensitively,
with every run of non-alphanumeric characters counting as one space.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from itertools import islice
from typing import Any

from konkikai.media import browser
from konkikai.media.sftp import connection, listing

logger = logging.getLogger(__name__)

INDEX_MAX_DEPTH = 8
INDEX_MAX_FILES = 50_000
INDEX_TIMEOUT_S = 60.0
INDEX_TTL_S = 1800.0
INDEX_FAILURE_TTL_S = 60.0
MAX_RESULTS = 50

_WARNING_SUFFIX = (
    "; results may be incomplete. Set a search folder or a search script for large servers."
)

# `\W` is Unicode-aware, so Japanese titles keep their characters.
_NON_ALNUM = re.compile(r"[\W_]+")

type _Key = tuple[str, int, str]


@dataclass(frozen=True)
class _Index:
    key: _Key
    built_at: float
    paths: tuple[str, ...]
    haystacks: tuple[str, ...]
    limits: tuple[str, ...]


@dataclass(frozen=True)
class _Failure:
    key: _Key
    failed_at: float
    error: str


@dataclass(frozen=True)
class _Build:
    key: _Key
    done: threading.Event
    thread: threading.Thread
    generation: int
    deadline: float


_lock = threading.Lock()
# Bumped by `clear()` and by every new build;
# a build stores its result only while its generation is still current.
_generation = 0
_stored: _Index | _Failure | None = None
_running: _Build | None = None


def _building() -> dict[str, Any]:
    return {
        "ok": False,
        "error": "index_building",
        "message": "The SFTP server is still being read, try again in a moment",
        "results": [],
    }


def search(query: str, root: str) -> dict[str, Any]:
    """Search the index of the server's video files below `root`, building it if needed.

    `query` comes whitespace-normalized and at least 2 characters long.
    `root` is the configured search folder, ``""`` meaning the home folder.
    """
    key = (connection.server_hostname(), connection.server_port(), connection.normalize_path(root))
    for _ in range(2):
        found = _fresh_or_build(key)
        if not isinstance(found, _Build):
            return _answer(found, query)
        build = found
        _wait(build)
        if not build.done.is_set():
            return _building()
        stored = _stored_for(key)
        if stored is not None:
            return _answer(stored, query)
    return _building()


def clear() -> None:
    """Discard the index and a remembered failure; a running walk's result is dropped."""
    global _generation, _stored, _running
    with _lock:
        _generation += 1
        _stored = None
        _running = None


def _fresh_or_build(key: _Key) -> _Index | _Failure | _Build:
    """Return the fresh stored result for `key`, or else the build to wait for."""
    global _generation, _running
    with _lock:
        if _stored is not None and _stored.key == key and _is_fresh(_stored):
            return _stored
        if _running is not None and _running.key == key:
            return _running
        _generation += 1
        # The thread needs its own record, which is bound below, before the thread starts.
        thread = threading.Thread(target=lambda: _run_build(build), name="sftp-index", daemon=True)
        build = _Build(
            key=key,
            done=threading.Event(),
            thread=thread,
            generation=_generation,
            deadline=time.monotonic() + INDEX_TIMEOUT_S + connection.SFTP_OP_TIMEOUT_S,
        )
        _running = build
    thread.start()
    return build


def _is_fresh(stored: _Index | _Failure) -> bool:
    if isinstance(stored, _Index):
        return time.monotonic() - stored.built_at < INDEX_TTL_S
    return time.monotonic() - stored.failed_at < INDEX_FAILURE_TTL_S


def _stored_for(key: _Key) -> _Index | _Failure | None:
    # Also checks the age: an expired result can outlive a build that was replaced before it stored.
    with _lock:
        if _stored is not None and _stored.key == key and _is_fresh(_stored):
            return _stored
        return None


def _is_current(generation: int) -> bool:
    with _lock:
        return generation == _generation


def _wait(build: _Build) -> None:
    build.done.wait(max(0.0, build.deadline - time.monotonic()))


def _run_build(build: _Build) -> None:
    global _stored, _running
    try:
        result = _build(build.key, build.generation)
        with _lock:
            if build.generation == _generation:
                _stored = result
    finally:
        # Also on an unexpected exception, so that no search keeps waiting on a dead build.
        with _lock:
            if _running is build and build.generation == _generation:
                _running = None
        build.done.set()


def _build(key: _Key, generation: int) -> _Index | _Failure:
    root = key[2]
    try:
        paths, limits = _crawl(root, generation)
    except Exception as exc:
        logger.warning("SFTP index of %s failed: %s", root, exc)
        return _Failure(key=key, failed_at=time.monotonic(), error=str(exc))
    paths.sort(key=str.casefold)
    return _Index(
        key=key,
        built_at=time.monotonic(),
        paths=tuple(paths),
        haystacks=tuple(_fold(p) for p in paths),
        limits=tuple(limits),
    )


def _crawl(root: str, generation: int) -> tuple[list[str], list[str]]:
    """Walk the server breadth-first from `root`; return the video paths and the limits hit.

    Stops early once `generation` is no longer current, since its result would be dropped.
    Raises when `root` itself cannot be listed.
    """
    started = time.monotonic()
    deadline = started + INDEX_TIMEOUT_S
    paths: list[str] = []
    limits: list[str] = []

    def hit(limit: str) -> None:
        if limit not in limits:
            limits.append(limit)

    queue = deque([(root, 0)])
    while queue:
        folder, depth = queue.popleft()
        if not _is_current(generation):
            logger.debug("SFTP index of %s dropped after %d files", root, len(paths))
            return paths, limits
        if time.monotonic() > deadline:
            hit("timeout")
            break
        try:
            result = listing.list_dir(folder)
        except Exception as exc:
            if depth == 0:
                raise
            logger.debug("SFTP index skips %s: %s", folder, exc)
            continue
        if result.get("truncated"):
            hit("entries")
        if not _collect(folder, depth, result["entries"], queue, paths, hit):
            break

    logger.info(
        "SFTP index of %s: %d files in %.1fs, limits hit: %s",
        root,
        len(paths),
        time.monotonic() - started,
        ", ".join(limits) or "none",
    )
    if limits:
        logger.warning("SFTP index of %s hit its limits (%s)", root, ", ".join(limits))
    return paths, limits


def _collect(
    folder: str,
    depth: int,
    entries: list[dict[str, str]],
    queue: deque[tuple[str, int]],
    paths: list[str],
    hit: Callable[[str], None],
) -> bool:
    """Queue the sub-folders and keep the video files of one listing.

    Returns false when the files limit stops the walk.
    """
    prefix = folder.rstrip("/") + "/"
    for entry in entries:
        name = entry["name"]
        if entry["type"] == "dir":
            if depth + 1 <= INDEX_MAX_DEPTH:
                queue.append((prefix + name, depth + 1))
            else:
                hit("depth")
        elif browser.is_video_filename(name):
            if len(paths) >= INDEX_MAX_FILES:
                hit("files")
                return False
            paths.append(prefix + name)
    return True


def _fold(text: str) -> str:
    return _NON_ALNUM.sub(" ", text.casefold())


def _answer(stored: _Index | _Failure, query: str) -> dict[str, Any]:
    if isinstance(stored, _Failure):
        return {
            "ok": False,
            "error": "index_failed",
            "message": f"Cannot read the SFTP server: {stored.error}",
            "results": [],
        }
    tokens = _fold(query).split()
    matches = (
        path
        for path, haystack in zip(stored.paths, stored.haystacks, strict=True)
        if tokens and all(token in haystack for token in tokens)
    )
    found = list(islice(matches, MAX_RESULTS + 1))
    results = [
        {"name": connection.basename(path), "path": path, "source": "index"}
        for path in found[:MAX_RESULTS]
    ]
    return {
        "ok": True,
        "results": results,
        "count": len(results),
        "source": "index",
        "truncated": len(found) > MAX_RESULTS,
        "warnings": [_warning(limit) for limit in stored.limits],
    }


def _warning(limit: str) -> str:
    texts = {
        "depth": f"Only folders up to {INDEX_MAX_DEPTH} levels deep were read",
        "files": f"Reading stopped after {INDEX_MAX_FILES:,} files",
        "timeout": f"Reading stopped after {INDEX_TIMEOUT_S:.0f} seconds",
        "entries": "Folders with more than 2000 entries were read in part",
    }
    return texts[limit] + _WARNING_SUFFIX

"""Shared index of the files under the media directories.

The index holds every regular file (and symlink to one) under the roots of
`browser._load_roots()`, hidden ones included; readers filter by the
`hidden`, `symlink` and `video` flags of `LibraryFile`.
Walking a large or rclone-mounted library is expensive, so this module is
the only code that walks a media root, and the index is rebuilt only when
the roots change, after `invalidate()` (code that creates or deletes files
under a root calls it), or when a reader asks for a younger snapshot:
a name the index does not know refreshes it at most every
`MISS_REFRESH_S` seconds, so a file copied by hand shows up within that time.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from konkikai.logutil import rate_limit

logger = logging.getLogger(__name__)

MISS_REFRESH_S = 30.0
# A walk slower than this is logged at INFO.
SLOW_WALK_S = 5.0
_now = time.monotonic  # tests monkeypatch it


@dataclass(frozen=True)
class LibraryFile:
    name: str      # basename as on disk
    path: Path     # absolute path under the root, symlinks not resolved
    root: int      # index into Snapshot.roots
    rel: str       # path relative to the root, "/" separators
    hidden: bool   # the name or a directory between root and file starts with "."
    symlink: bool  # the file itself is a symlink (to a regular file)
    video: bool    # browser._is_video_filename(name)


@dataclass(frozen=True)
class Snapshot:
    roots: tuple[Path, ...]                          # browser._load_roots() at build time
    files: tuple[LibraryFile, ...]                   # walk order, roots in order
    by_name: Mapping[str, tuple[LibraryFile, ...]]   # key: name.lower()
    built_at: float                                  # _now() when the walk started


_build_lock = threading.Lock()
_state_lock = threading.Lock()
_snapshot: Snapshot | None = None
# Generation of `_generation` read when the walk of `_snapshot` started.
_snapshot_generation = 0
_generation = 0


def invalidate() -> None:
    """Make the next `snapshot()` walk again, also when a walk is running right now."""
    global _generation
    with _state_lock:
        _generation += 1


def snapshot(max_age_s: float | None = None) -> Snapshot:
    """Return the current index, walking the roots when it is missing, stale or older than `max_age_s`.

    One walk runs at a time; a caller that waited for another thread's walk
    takes its result when that walk started at or after the time the caller asked.
    """
    from konkikai.media import browser

    asked_at = _now()
    roots = tuple(browser._load_roots())
    current = _valid_snapshot(roots)
    if current is not None and not _older_than(current, max_age_s):
        return current
    with _build_lock:
        current = _valid_snapshot(roots)
        if current is not None and (current.built_at >= asked_at or not _older_than(current, max_age_s)):
            return current
        return _rebuild(roots, _rebuild_reason(roots, max_age_s))


def lookup(names: Iterable[str]) -> dict[str, LibraryFile]:
    """Find files by basename: {lowercased basename: first existing LibraryFile}.

    A name the index does not know, or whose file is gone, refreshes the index
    under the `MISS_REFRESH_S` rule and is looked up again.
    """
    wanted = {_basename(n).lower() for n in names}
    wanted.discard("")
    if not wanted:
        return {}
    snap = snapshot()
    found = _existing(snap, wanted)
    if len(found) == len(wanted):
        return found
    refreshed = snapshot(max_age_s=MISS_REFRESH_S)
    if refreshed is snap:
        return found
    return _existing(refreshed, wanted)


def _basename(name: str) -> str:
    return name.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def _existing(snap: Snapshot, wanted: set[str]) -> dict[str, LibraryFile]:
    found: dict[str, LibraryFile] = {}
    for key in wanted:
        for f in snap.by_name.get(key, ()):
            if f.path.is_file():
                found[key] = f
                break
    return found


def _valid_snapshot(roots: tuple[Path, ...]) -> Snapshot | None:
    """The published snapshot unless it is invalidated or was built for other roots."""
    with _state_lock:
        if _snapshot is None or _snapshot_generation < _generation or _snapshot.roots != roots:
            return None
        return _snapshot


def _rebuild_reason(roots: tuple[Path, ...], max_age_s: float | None) -> str:
    with _state_lock:
        if _snapshot is None:
            return "first walk"
        if _snapshot.roots != roots:
            return "media directories changed"
        if _snapshot_generation < _generation:
            return "invalidated"
    return f"older than {max_age_s:.0f} s" if max_age_s is not None else "stale"


def _older_than(snap: Snapshot, max_age_s: float | None) -> bool:
    return max_age_s is not None and _now() - snap.built_at > max_age_s


def _rebuild(roots: tuple[Path, ...], reason: str) -> Snapshot:
    """Walk `roots` and publish the result; call it under `_build_lock`."""
    global _snapshot, _snapshot_generation
    with _state_lock:
        generation = _generation
    built_at = _now()
    started = time.monotonic()
    files = tuple(_walk(roots))
    elapsed = time.monotonic() - started
    logger.log(
        logging.INFO if elapsed >= SLOW_WALK_S else logging.DEBUG,
        "media index walked in %.1f s (%s): %d files under %s",
        elapsed,
        reason,
        len(files),
        [str(r) for r in roots],
    )
    by_name: dict[str, list[LibraryFile]] = {}
    for f in files:
        by_name.setdefault(f.name.lower(), []).append(f)
    snap = Snapshot(
        roots=roots,
        files=files,
        by_name=MappingProxyType({key: tuple(group) for key, group in by_name.items()}),
        built_at=built_at,
    )
    with _state_lock:
        _snapshot = snap
        _snapshot_generation = generation
    return snap


def _walk(roots: Iterable[Path]) -> list[LibraryFile]:
    from konkikai.media import browser

    files: list[LibraryFile] = []
    for root_idx, root in enumerate(roots):
        # Entries: (directory, its path relative to the root with a trailing "/", hidden).
        stack: list[tuple[str, str, bool]] = [(os.fspath(root), "", False)]
        while stack:
            directory, prefix, hidden_dir = stack.pop()
            try:
                with os.scandir(directory) as it:
                    for entry in it:
                        name = entry.name
                        rel = prefix + name
                        hidden = hidden_dir or name.startswith(".")
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                stack.append((entry.path, rel + "/", hidden))
                                continue
                            # Follows symlinks, so broken links are skipped.
                            if not entry.is_file():
                                continue
                            symlink = entry.is_symlink()
                        except OSError:
                            continue
                        files.append(
                            LibraryFile(
                                name=name,
                                path=Path(entry.path),
                                root=root_idx,
                                rel=rel,
                                hidden=hidden,
                                symlink=symlink,
                                video=browser._is_video_filename(name),
                            )
                        )
            except OSError as e:
                if not prefix:
                    # An unreadable root, e.g. an rclone mount that is down, empties its part of the index.
                    # A lookup miss walks again every MISS_REFRESH_S seconds.
                    rate_limit.warning(
                        f"media-root-{directory}",
                        "cannot read media directory %s: %s",
                        directory,
                        e,
                        interval_s=600.0,
                        logger=logger,
                    )
                else:
                    logger.debug("cannot read media subdirectory %s: %s", directory, e)
                continue
    return files

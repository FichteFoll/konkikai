"""
Known series titles, passed to aniparse with every file name.

aniparse uses a known title that matches the whole leading part of a name,
after a release group and regardless of case,
as the series title and reads the number after it as the episode.
This fixes names such as `Example Show X 15 - The Long Night v2.mkv`,
which aniparse otherwise reads as one title without an episode.

The titles are `media.series_titles` in `config.toml`, a list of strings.
They are loaded from the file on first use and replaced by `save` and `add`,
so hand edits of the file take effect on the next start
or with the next title added through `add`, which reads the file.
Invalid titles in the file are skipped with a warning.
"""

from __future__ import annotations

import logging
import threading
import time

from konkikai import config

logger = logging.getLogger(__name__)

MAX_TITLE_LENGTH = 200


def validate(title: str) -> str:
    """The stripped title; raises `ValueError` for one aniparse cannot use."""
    title = title.strip()
    if not title:
        raise ValueError("empty title")
    if len(title.splitlines()) > 1:
        raise ValueError("a title must not contain line breaks")
    if len(title) > MAX_TITLE_LENGTH:
        raise ValueError(f"a title must have at most {MAX_TITLE_LENGTH} characters")
    return title


def _cleaned(titles: list[str]) -> list[str]:
    return [title.strip() for title in titles if title.strip()]


def _validated(titles: list[str]) -> list[str]:
    """The cleaned titles; an invalid one raises with its position in the cleaned list."""
    valid = []
    for n, title in enumerate(_cleaned(titles), start=1):
        try:
            valid.append(validate(title))
        except ValueError as exc:
            raise ValueError(f"series title {n}: {exc}") from None
    return valid


def _usable(titles: list[str]) -> list[str]:
    """The valid titles of the file without case-insensitive duplicates, skipping the others."""
    unique: dict[str, str] = {}
    for title in _cleaned(titles):
        try:
            unique.setdefault(validate(title).casefold(), title)
        except ValueError as exc:
            logger.warning("skipping series title %r: %s", title, exc)
    return list(unique.values())


# The revision and the titles are one immutable value, swapped under `_lock`,
# so a reader never pairs a revision with the titles of another one.
# The revision starts at the clock in milliseconds, as in `name_rules`.
_lock = threading.Lock()
_loaded = False
_state: tuple[int, tuple[str, ...]] = (time.time_ns() // 1_000_000, ())


def _swap(titles: list[str]) -> None:
    """Install `titles` with the next revision; the caller holds `_lock`."""
    global _state, _loaded
    _state = (_state[0] + 1, tuple(titles))
    _loaded = True


def install(titles: list[str]) -> None:
    valid = _validated(titles)
    with _lock:
        _swap(valid)


def save(titles: list[str]) -> list[str]:
    """Validate, store and install the titles; an invalid title raises and writes nothing."""
    valid = _validated(titles)
    with _lock:
        stored = config.write_series_titles(valid)
        _swap(stored)
    return stored


def add(title: str) -> tuple[list[str], bool]:
    """Append `title` to the titles of the file unless present regardless of case.

    The file is read rather than the installed titles,
    so titles added to it by hand since the start are kept and installed,
    also when `title` is already among them; invalid ones are dropped.
    Returns the usable titles of the file and whether `title` was added.
    """
    title = validate(title)
    with _lock:
        current = _usable(config.read_series_titles())
        if title.casefold() in {t.casefold() for t in current}:
            if tuple(current) != _state[1]:
                _swap(current)
            return current, False
        stored = config.write_series_titles([*current, title])
        _swap(stored)
    return stored, True


def stored() -> list[str]:
    """The titles in `config.toml`, as they are stored."""
    return config.read_series_titles()


def configured() -> tuple[int, tuple[str, ...]]:
    """The revision and the installed titles; loads them first."""
    if not _loaded:
        _load()
    return _state


def revision() -> int:
    """The revision of the installed titles; loads them first, so it never changes unannounced."""
    return configured()[0]


def _titles_from_config() -> list[str]:
    try:
        titles = config.read_series_titles()
    except (config.ConfigError, OSError) as exc:
        logger.warning("series titles not loaded: %s", exc)
        return []
    return _usable(titles)


def _load() -> None:
    with _lock:
        if _loaded:
            return
        _swap(_titles_from_config())

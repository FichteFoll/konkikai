"""Entry identity and the played section of a sub-playlist."""

from __future__ import annotations

from konkikai.syncplay.playlist_markers import (
    format_section_marker,
    is_marker,
    is_section_end,
    padding_length,
    section_marker,
    unique_marker,
)
from konkikai.syncplay.playlist_ops import normalize_playlist

PLAYED_SECTION = "played"


def entry_key(entry: str) -> str | None:
    """What makes two entries the same: the base name of a local file,
    the exact string of a network path, nothing for markers and blank entries.

    The frontend's `entryKey` (`lib/player/subplaylists.ts`) must agree.
    """
    text = entry.strip()
    if not text or is_marker(entry):
        return None
    if "://" in text or "@" in text:
        return text
    return text.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1] or None


def same_entry(a: str, b: str) -> bool:
    key = entry_key(a)
    return key is not None and key == entry_key(b)


def played_section(files: list[str]) -> tuple[int, int] | None:
    """Indices of the start marker of the first section named `played` and of its end.

    On normalized input `end` is the closing marker; on input with an implicit end
    it is the next marker of any kind, or `len(files)` at the end of the list.
    """
    for start, line in enumerate(files):
        marker = section_marker(line)
        if marker is None or marker[0] or marker[1] != PLAYED_SECTION:
            continue
        for end in range(start + 1, len(files)):
            if is_marker(files[end]):
                return start, end
        return start, len(files)
    return None


def move_to_played(files: list[str], entry: str) -> list[str] | None:
    """`files` with `entry` moved to the end of the played section, created at the top if missing.

    None when there is nothing to do: no match outside the played section.
    """
    key = entry_key(entry)
    if key is None:
        return None
    section = played_section(files)

    def outside(index: int) -> bool:
        return section is None or not section[0] <= index <= section[1]

    matches = [i for i, line in enumerate(files) if outside(i) and entry_key(line) == key]
    if not matches:
        return None
    moved = files[matches[0]]
    rest = [line for i, line in enumerate(files) if i not in set(matches)]
    section = played_section(rest)
    if section is None:
        # normalize_playlist would close an open section only at the end of the playlist
        start = format_section_marker(PLAYED_SECTION, rest)
        end = format_section_marker(f"/{PLAYED_SECTION}", [*rest, start])
        return normalize_playlist([start, moved, end, *rest])
    start, end = section
    if any(entry_key(line) == key for line in rest[start:end]):
        return normalize_playlist(rest)
    return normalize_playlist([*rest[:end], moved, *rest[end:]])


def remove_matching(files: list[str], keys: set[str]) -> tuple[list[str], list[tuple[int, str]]]:
    """`files` without the entries whose key is in `keys`, and the removed `(index, entry)` pairs."""
    removed = [(i, line) for i, line in enumerate(files) if entry_key(line) in keys]
    gone = {i for i, _ in removed}
    return [line for i, line in enumerate(files) if i not in gone], removed


def append_missing(files: list[str], paths: list[str]) -> list[str]:
    """`files` plus the paths whose entry it lacks.

    Markers are appended, with hyphens added where `files` has a marker with as many.
    """
    out = list(files)
    seen = {entry_key(line) for line in files}
    taken = {padding_length(line) for line in files if is_marker(line)}
    for path in paths:
        if is_marker(path):
            out.append(unique_marker(path, taken))
            continue
        key = entry_key(path)
        if key is not None and key in seen:
            continue
        seen.add(key)
        out.append(path)
    return out


def clear_played(files: list[str]) -> tuple[list[str], int]:
    """`files` without the played section and its markers, and the number of entries dropped."""
    section = played_section(files)
    if section is None:
        return list(files), 0
    start, end = section
    closed = end < len(files) and is_section_end(files[end])
    dropped = sum(1 for line in files[start + 1 : end] if not is_marker(line))
    return [*files[:start], *files[end + 1 if closed else end :]], dropped

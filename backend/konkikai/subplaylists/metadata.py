"""The metadata room ``<room>_knk``: names, order and played rule of the sub-playlists."""

from __future__ import annotations

import random
import re
from collections.abc import Callable
from dataclasses import dataclass

FORMAT_LINE = "konkikai-subplaylists 1"
META_SUFFIX = "_knk"
DEFAULT_POSITION_PERCENT = 50.0
DEFAULT_PLAYED_PERCENT = 25.0
MAX_NAME_LENGTH = 60
_ID_COUNT = 1000
_LIST_RE = re.compile(r"^(\d{3}) (.+)$")
_SEPARATOR_RE = re.compile(r"^\s*-{10,}")


@dataclass(frozen=True)
class SubList:
    id: str
    name: str


@dataclass(frozen=True)
class PlayedRule:
    position_percent: float = DEFAULT_POSITION_PERCENT
    played_percent: float = DEFAULT_PLAYED_PERCENT


@dataclass
class Metadata:
    lists: list[SubList]
    rule: PlayedRule
    custom_rule: bool


class ForeignMetadata(ValueError):
    """The metadata room holds something other than konkikai's format."""


def _valid_percent(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if 0 < value <= 100 else None


def parse(files: list[str]) -> Metadata:
    """Read the lines of the metadata room.

    Raises `ForeignMetadata` when the first one is not `FORMAT_LINE`.
    Unknown lines are ignored.
    """
    if not files:
        return Metadata([], PlayedRule(), False)
    if files[0] != FORMAT_LINE:
        raise ForeignMetadata(files[0])
    lists: list[SubList] = []
    rule: PlayedRule | None = None
    for line in files[1:]:
        if m := _LIST_RE.match(line):
            if all(item.id != m.group(1) for item in lists):
                lists.append(SubList(m.group(1), m.group(2)))
            continue
        parts = line.split(" ")
        if rule is None and len(parts) == 3 and parts[0] == "played":
            position, played = _valid_percent(parts[1]), _valid_percent(parts[2])
            if position is not None and played is not None:
                rule = PlayedRule(position, played)
    return Metadata(lists, rule or PlayedRule(), rule is not None)


def format_lines(meta: Metadata) -> list[str]:
    """The lines of the metadata room; none when there is nothing worth keeping."""
    if not meta.lists and not meta.custom_rule:
        return []
    lines = [FORMAT_LINE]
    if meta.custom_rule:
        lines.append(f"played {meta.rule.position_percent:g} {meta.rule.played_percent:g}")
    lines.extend(f"{item.id} {item.name}" for item in meta.lists)
    return lines


def meta_room(room: str) -> str:
    return f"{room}{META_SUFFIX}"


def sub_room(room: str, list_id: str) -> str:
    return f"{room}_{list_id}"


def rooms_fit(room: str, max_length: int) -> bool:
    """Whether the names of the metadata room and the sub-rooms fit the server's limit."""
    return len(room) + len(META_SUFFIX) <= max_length


def new_id(taken: set[str], rand: Callable[[int], int] = random.randrange) -> str:
    """A random 3-digit id that is not in `taken`."""
    if len(taken) >= _ID_COUNT and all(f"{i:03d}" in taken for i in range(_ID_COUNT)):
        raise RuntimeError("all sub-playlist ids are taken")
    while (list_id := f"{rand(_ID_COUNT):03d}") in taken:
        pass
    return list_id


def valid_name(name: str) -> str | None:
    """The stripped name when it is a valid sub-playlist name, else None."""
    name = name.strip()
    if not 1 <= len(name) <= MAX_NAME_LENGTH or "\n" in name or "\r" in name:
        return None
    return None if _SEPARATOR_RE.match(name) else name

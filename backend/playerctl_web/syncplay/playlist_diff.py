"""
Entries added, removed and moved between two versions of the shared playlist.

Moves are the common entries outside a longest subsequence that keeps its
order in both lists, so a single dragged entry is one move instead of every
entry it shifted, and entries shifted only by insertions or removals are none.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass

from playerctl_web.syncplay.playlist_markers import is_section_end


@dataclass(frozen=True)
class Move:
    entry: str
    old_index: int
    new_index: int


@dataclass(frozen=True)
class PlaylistDiff:
    removed: list[str]
    added: list[str]
    moved: list[Move]

    @property
    def empty(self) -> bool:
        return not (self.removed or self.added or self.moved)


def _indices(files: list[str]) -> dict[str, int]:
    return {line: index for index, line in enumerate(files) if not is_section_end(line)}


def _longest_increasing(values: list[int]) -> set[int]:
    """Positions in ``values`` of one longest strictly increasing subsequence."""
    tails: list[int] = []  # values[tail_at[k]] is the smallest tail of length k + 1
    tail_at: list[int] = []
    previous: list[int | None] = []
    for position, value in enumerate(values):
        length = bisect_left(tails, value)
        previous.append(tail_at[length - 1] if length else None)
        if length == len(tails):
            tails.append(value)
            tail_at.append(position)
        else:
            tails[length] = value
            tail_at[length] = position
    kept: set[int] = set()
    position = tail_at[-1] if tail_at else None
    while position is not None:
        kept.add(position)
        position = previous[position]
    return kept


def diff_playlists(old: list[str], new: list[str]) -> PlaylistDiff:
    """Compare two normalized playlists, ignoring closing section markers.

    ``Move`` indices point into the unfiltered ``old`` and ``new``.
    """
    old_at, new_at = _indices(old), _indices(new)
    common = [line for line in new_at if line in old_at]
    kept = _longest_increasing([old_at[line] for line in common])
    return PlaylistDiff(
        removed=[line for line in old_at if line not in new_at],
        added=[line for line in new_at if line not in old_at],
        moved=[
            Move(line, old_at[line], new_at[line])
            for position, line in enumerate(common)
            if position not in kept
        ],
    )

"""
Section markers of the shared playlist, as parsed by the frontend
(``frontend/src/lib/player/playlist-markers.ts``).

A section starts with ``-----[name]-----`` and ends with ``-----[/name]-----``
or implicitly at the next marker of any kind; a plain separator is a line
of 10 or more leading hyphens.
The frontend matches a closing marker to its section by position, not by name,
so a section renamed in another client leaves a closing marker with the old name.
Implicit ends are hard to keep while rows move around, so ``close_sections``
makes them explicit.
"""

from __future__ import annotations

import re

_MARKER_RE = re.compile(r"^\s*-{10,}")
_SECTION_RE = re.compile(r"^\s*-{10,}\s*\[(/?)([^\]]+)\]\s*-*\s*$")
_NAME_RE = re.compile(r"\[(/?)[^\]]*\]")
# Hyphens on each side of a marker written by the frontend
_PADDING = 25


def is_marker(line: str) -> bool:
    """Whether ``line`` is a section marker or a plain separator."""
    return bool(_MARKER_RE.match(line))


def section_marker(line: str) -> tuple[bool, str] | None:
    """``(is_end, name)`` of a section marker line, else None."""
    m = _SECTION_RE.match(line)
    if not m or not m.group(2).strip():
        return None
    return bool(m.group(1)), m.group(2).strip()


def is_section_end(line: str) -> bool:
    """Whether ``line`` is a closing section marker ``-----[/name]-----``."""
    marker = section_marker(line)
    return marker is not None and marker[0]


def _padding_length(line: str) -> int:
    return _NAME_RE.sub("", line, count=1).count("-")


def _closing_marker(name: str, taken: set[int]) -> str:
    """Closing marker for ``name`` with a hyphen count not in ``taken``, as the
    frontend's ``formatPlaylistMarker`` writes it: some Syncplay clients treat
    markers with as many hyphens as duplicates."""
    side = "-" * _PADDING
    line = f"{side}[/{name}]{side}"
    while _padding_length(line) in taken:
        line += "-"
    taken.add(_padding_length(line))
    return line


def padding_length(line: str) -> int:
    """The hyphens of a marker outside its brackets, which must differ between markers."""
    return _padding_length(line)


def unique_marker(line: str, taken: set[int]) -> str:
    """The marker ``line`` with hyphens appended until no count in ``taken`` matches;
    its count is added to ``taken``."""
    while _padding_length(line) in taken:
        line += "-"
    taken.add(_padding_length(line))
    return line


def format_section_marker(name: str, existing: list[str]) -> str:
    """Start marker for a section called ``name``, the mirror of the frontend's
    ``formatPlaylistMarker``: brackets are stripped from the name and trailing
    hyphens are added until no existing marker has as many hyphens."""
    clean = name.replace("[", "").replace("]", "").strip()
    side = "-" * _PADDING
    line = f"{side}[{clean}]{side}" if clean else side + side
    taken = {_padding_length(other) for other in existing if _MARKER_RE.match(other)}
    while _padding_length(line) in taken:
        line += "-"
    return line


def close_sections(files: list[str]) -> list[str]:
    """Add a closing marker to each section that ends implicitly,
    in front of the next marker or at the end of the playlist."""
    taken = {_padding_length(line) for line in files if _MARKER_RE.match(line)}
    out: list[str] = []
    open_name: str | None = None
    for line in files:
        if _MARKER_RE.match(line):
            marker = section_marker(line)
            is_end = marker is not None and marker[0]
            if open_name is not None and not is_end:
                out.append(_closing_marker(open_name, taken))
            open_name = marker[1] if marker is not None and not is_end else None
        out.append(line)
    if open_name is not None:
        out.append(_closing_marker(open_name, taken))
    return out


def name_section_ends(files: list[str]) -> list[str]:
    """Rename each closing marker after the section it closes.

    The hyphens stay, as the frontend's rename keeps them;
    a line that would duplicate another one gets extra trailing hyphens,
    since the playlist drops duplicates.
    """
    out = list(files)
    taken = set(out)
    open_name: str | None = None
    for index, line in enumerate(out):
        if not _MARKER_RE.match(line):
            continue
        marker = section_marker(line)
        if marker is None:
            open_name = None
            continue
        is_end, name = marker
        if is_end and open_name is not None and name != open_name:
            # The replacement runs within this iteration.
            fixed = _NAME_RE.sub(
                lambda _: f"[/{open_name}]",  # ruff: ignore[function-uses-loop-variable]
                line,
                count=1,
            )
            while fixed in taken:
                fixed += "-"
            taken.add(fixed)
            out[index] = fixed
        open_name = None if is_end else name
    return out

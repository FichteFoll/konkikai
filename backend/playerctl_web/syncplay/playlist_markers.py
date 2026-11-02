"""
Section markers of the shared playlist, as parsed by the frontend
(``src/lib/player/playlist-markers.ts`` of PlayerCTL-Web-Front).

A section starts with ``-----[name]-----`` and ends with ``-----[/name]-----``
or implicitly at the next marker of any kind; a plain separator is a line
of 10 or more leading hyphens.
The frontend matches a closing marker to its section by position, not by name,
so a section renamed in another client leaves a closing marker with the old name.
"""

from __future__ import annotations

import re

_MARKER_RE = re.compile(r"^\s*-{10,}")
_SECTION_RE = re.compile(r"^\s*-{10,}\s*\[(/?)([^\]]+)\]\s*-*\s*$")
_NAME_RE = re.compile(r"\[(/?)[^\]]*\]")


def _section_marker(line: str) -> tuple[bool, str] | None:
    """``(is_end, name)`` of a section marker line, else None."""
    m = _SECTION_RE.match(line)
    if not m or not m.group(2).strip():
        return None
    return bool(m.group(1)), m.group(2).strip()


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
        marker = _section_marker(line)
        if marker is None:
            open_name = None
            continue
        is_end, name = marker
        if is_end and open_name is not None and name != open_name:
            fixed = _NAME_RE.sub(lambda _: f"[/{open_name}]", line, count=1)
            while fixed in taken:
                fixed += "-"
            taken.add(fixed)
            out[index] = fixed
        open_name = None if is_end else name
    return out

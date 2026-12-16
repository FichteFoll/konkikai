#!/usr/bin/env python3
"""Report relative links in the tracked Markdown files whose target does not exist.

Checks Markdown link and image targets `](...)`, reference definitions `[label]: target`
and the `src` and `srcset` attributes of HTML tags,
outside fenced code blocks and inline code spans.
Targets with a URL scheme and pure `#anchor` links are skipped,
and anchors themselves are not checked.
Exits 1 when any target is missing.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

REPO_ROOT = Path(__file__).resolve().parent.parent

FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
CODE_SPAN = re.compile(r"(`+)(?!`).*?(?<!`)\1(?!`)")
MARKDOWN_TARGET = re.compile(r"\]\(\s*(<[^>]*>|[^)\s]+)")
REFERENCE_DEFINITION = re.compile(r"^ {0,3}\[[^\]]+\]:\s*(<[^>]*>|\S+)")
HTML_SRC = re.compile(r"""\bsrc\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
HTML_SRCSET = re.compile(r"""\bsrcset\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
URL_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def tracked_markdown_files() -> list[Path]:
    result = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "*.md"],
        check=True,
        capture_output=True,
        text=True,
    )
    return [REPO_ROOT / name for name in result.stdout.split("\0") if name]


def closes_fence(opening: str, marker: str) -> bool:
    return marker[0] == opening[0] and len(marker) >= len(opening)


def prose_lines(text: str):
    """Yield (line number, line) outside fenced code blocks, without inline code spans."""
    fence: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        match = FENCE.match(line)
        if fence is None:
            if match:
                fence = match.group(1)
                continue
            yield number, CODE_SPAN.sub("", line)
        elif match and closes_fence(fence, match.group(1)):
            fence = None


def link_targets(line: str):
    for match in MARKDOWN_TARGET.finditer(line):
        yield match.group(1).strip("<>")
    if match := REFERENCE_DEFINITION.match(line):
        yield match.group(1).strip("<>")
    for match in HTML_SRC.finditer(line):
        yield match.group(1)
    for match in HTML_SRCSET.finditer(line):
        # Candidates are separated by commas, each a URL with an optional `2x`-style descriptor.
        for candidate in match.group(1).split(","):
            if candidate.strip():
                yield candidate.split()[0]


def resolve(source: Path, target: str) -> Path | None:
    """Return the local path a target points to, or None when it is not a relative link."""
    if not target or target.startswith("#") or URL_SCHEME.match(target):
        return None
    path = unquote(re.split(r"[#?]", target, maxsplit=1)[0])
    if not path:
        return None
    if path.startswith("/"):
        return REPO_ROOT / path.lstrip("/")
    return source.parent / path


def missing_targets(source: Path):
    text = source.read_text(encoding="utf-8")
    for number, line in prose_lines(text):
        for target in link_targets(line):
            path = resolve(source, target)
            if path is not None and not path.exists():
                yield number, target


def main() -> int:
    missing = 0
    for source in tracked_markdown_files():
        if not source.is_file():
            # Tracked but deleted in the working tree, for example during a rename.
            continue
        relative = source.relative_to(REPO_ROOT)
        for number, target in missing_targets(source):
            print(f"{relative}:{number}: missing target {target}")
            missing += 1
    if missing:
        print(f"{missing} missing link target(s)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

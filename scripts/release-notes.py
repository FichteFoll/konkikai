#!/usr/bin/env python3
"""Print the release notes of a version tag, taken from CHANGELOG.md.

The tag has to be `v<major>.<minor>.<patch>`,
match the version in `backend/pyproject.toml`
and have a non-empty section in the changelog.
Exits 1 otherwise.
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

TAG = re.compile(r"v([0-9]+\.[0-9]+\.[0-9]+)")
# As in CommonMark, a backtick in the info string makes it an inline code span instead.
FENCE_MARKER = r"`{3,}(?!.*`)|~{3,}"
# A fence may open on the line of one or more list markers.
FENCE = re.compile(rf"^\s*(?:(?:[-*+]|[0-9]+\.)\s+)*({FENCE_MARKER})")
# Lines that are never appended to the previous one.
BLOCK_START = re.compile(rf"^\s*([-*+]\s|[0-9]+\.\s|#{{1,6}}\s|>|\||{FENCE_MARKER})")
# Lines that nothing is appended to.
SINGLE_LINE_BLOCK = re.compile(r"^\s*(#{1,6}\s|\|)")


class ReleaseError(Exception):
    pass


def released_version(tag: str, project_version: str) -> str:
    match = TAG.fullmatch(tag)
    if not match:
        raise ReleaseError(f"{tag} is not a tag of the form v<major>.<minor>.<patch>")
    if match[1] != project_version:
        raise ReleaseError(f"{tag} does not match the project version {project_version}")
    return match[1]


def changelog_section(changelog: str, version: str) -> str:
    heading = re.compile(rf"^## {re.escape(version)} - \d{{4}}-\d{{2}}-\d{{2}}$", re.MULTILINE)
    match = heading.search(changelog)
    if not match:
        raise ReleaseError(f"CHANGELOG.md has no section for {version}")
    section = re.split(r"^## ", changelog[match.end() :], maxsplit=1, flags=re.MULTILINE)[0]
    if not section.strip():
        raise ReleaseError(f"The section for {version} in CHANGELOG.md is empty")
    return section.lstrip("\n").rstrip()


def join_wrapped_lines(markdown: str) -> str:
    """Put each paragraph and list item on a single line.

    GitHub renders single newlines in comment-like fields, such as release notes,
    as line breaks, while the changelog uses semantic line breaks.
    """
    lines: list[str] = []
    fence = None
    joinable = False
    for line in markdown.split("\n"):
        if fence:
            lines.append(line)
            closing = line.strip()
            if closing.startswith(fence) and not closing.strip(fence[0]):
                fence = None
        elif joinable and line.strip() and not BLOCK_START.match(line):
            lines[-1] = f"{lines[-1].rstrip()} {line.lstrip()}"
        else:
            lines.append(line)
            if match := FENCE.match(line):
                fence = match[1]
            joinable = bool(line.strip()) and not fence and not SINGLE_LINE_BLOCK.match(line)
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Print the release notes of a version tag.")
    parser.add_argument("tag", help="for example v1.1.0")
    tag = parser.parse_args().tag
    pyproject = (REPO_ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    try:
        version = released_version(tag, tomllib.loads(pyproject)["project"]["version"])
        section = changelog_section(changelog, version)
    except ReleaseError as error:
        print(error, file=sys.stderr)
        return 1
    print(join_wrapped_lines(section))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "release-notes.py"
spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_notes)

CHANGELOG = """\
# Changelog

<!-- towncrier release notes start -->

## 1.2.0 - 2027-03-01

### Added

- Newer entry.


## 1.1.0 - 2027-02-01

### Added

- Entry of the release.

### Fixed

- Fix of the release.


## 1.0.0 - 2027-01-01

### Added

- Older entry.
"""


def test_notes_are_the_section_of_the_version():
    assert release_notes.changelog_section(CHANGELOG, "1.1.0") == (
        "### Added\n\n- Entry of the release.\n\n### Fixed\n\n- Fix of the release."
    )


@pytest.mark.parametrize(
    ("tag", "project_version", "changelog"),
    [
        pytest.param("1.0.0", "1.0.0", CHANGELOG, id="no v"),
        pytest.param("v1.0", "1.0", "## 1.0 - 2027-01-01\n\n- Entry.\n", id="two parts"),
        pytest.param("v1.1.0", "1.0.0", CHANGELOG, id="other version than the project"),
        pytest.param(
            "v1.0.0",
            "1.0.0",
            "## 1.0.01 - 2027-01-01\n\n- Entry.\n\n## 1x0x0 - 2027-01-01\n\n- Entry.\n",
            id="missing section",
        ),
        pytest.param(
            "v1.1.0",
            "1.1.0",
            "## 1.1.0 - 2027-02-01\n\n\n## 1.0.0 - 2027-01-01\n\n- Entry.\n",
            id="empty section",
        ),
    ],
)
def test_a_tag_that_cannot_be_released_is_refused(tag, project_version, changelog):
    with pytest.raises(release_notes.ReleaseError):
        release_notes.changelog_section(
            changelog, release_notes.released_version(tag, project_version)
        )


def test_wrapped_lines_are_joined():
    markdown = """\
A paragraph
that is wrapped,
**bold** at the start of a line,
-v as well.

### A heading
Text below the heading.

- A list item
  that is wrapped.
  - A nested item,
    wrapped too.
  - Another nested item.
1. A numbered item
   that is wrapped.

```sh
echo one
echo two
```
Text below the fence
that is wrapped.

- ```
  a
  b
  ```
- 1. ~~~ `x`
     c
     d
     ~~~
Text below the list fences
that is wrapped,
```y``` is inline
and joined.
"""

    assert (
        release_notes.join_wrapped_lines(markdown)
        == """\
A paragraph that is wrapped, **bold** at the start of a line, -v as well.

### A heading
Text below the heading.

- A list item that is wrapped.
  - A nested item, wrapped too.
  - Another nested item.
1. A numbered item that is wrapped.

```sh
echo one
echo two
```
Text below the fence that is wrapped.

- ```
  a
  b
  ```
- 1. ~~~ `x`
     c
     d
     ~~~
Text below the list fences that is wrapped, ```y``` is inline and joined.
"""
    )

"""
Syncplay's rules for whether two users play the same file (``syncplay/utils.py``).

Clients may advertise names and sizes as 12-digit SHA-256 prefixes
(privacy mode "send hashed"), so a raw value also matches its hash.
Names ignore case and the characters in ``_STRIP_RE``;
a size of 0 means the size is hidden or unknown and matches any size.
Lengths compare in whole seconds, an unknown length matches any length.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

# Syncplay's FILENAME_STRIP_REGEX and PRIVACY_HIDDENFILENAME
_STRIP_RE = re.compile(r"[-~_\.\[\](): ]")
HIDDEN_FILENAME = "**Hidden filename**"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def _same_hashed(a: str, b: str) -> bool:
    return a.lower() == b.lower() or a == _hash(b) or _hash(a) == b


def same_filename(a: str, b: str) -> bool:
    """Compare two basenames; URLs and paths must be reduced to them first."""
    if HIDDEN_FILENAME in (a, b):
        return True
    return _same_hashed(_STRIP_RE.sub("", a), _STRIP_RE.sub("", b))


def same_filesize(a: Any, b: Any) -> bool:
    if not a or not b:
        return True
    return _same_hashed(str(a), str(b))


# Syncplay's DIFFERENT_DURATION_THRESHOLD
_DURATION_THRESHOLD = 2.5


def same_duration(a: float | None, b: float | None) -> bool:
    if not a or not b:
        return True
    return abs(round(a) - round(b)) < _DURATION_THRESHOLD

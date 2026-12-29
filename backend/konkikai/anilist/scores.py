"""AniList's anime score formats and the native score range of each.

Scores travel in the account's own format end to end:
``SaveMediaListEntry(score:)`` stores the value in that format,
and every query of ``MediaList.score`` names it in the ``format`` argument
(sending 60 for 6/10 on a `POINT_10` account was stored as 10/10).
Without that argument AniList does not answer reliably in the account's format:
a 7 of a `POINT_10_DECIMAL` account came back as 70.
0 means "no score" in every format.
"""

from __future__ import annotations

import math

SCORE_FORMATS = ("POINT_100", "POINT_10_DECIMAL", "POINT_10", "POINT_5", "POINT_3")
DEFAULT_FORMAT = "POINT_100"

_MAX_SCORE = {
    "POINT_100": 100,
    "POINT_10_DECIMAL": 10,
    "POINT_10": 10,
    "POINT_5": 5,
    "POINT_3": 3,
}
_DECIMALS = {"POINT_10_DECIMAL": 1}
_PRECISION_TOLERANCE = 1e-9


def known_format(fmt: object) -> str | None:
    """The canonical name of a score format, or None when it is missing or unknown."""
    if not isinstance(fmt, str):
        return None
    name = fmt.upper().replace("-", "_")
    return name if name in _MAX_SCORE else None


def normalize_format(fmt: str | None) -> str:
    """The canonical name of a score format; unknown or missing ones become `POINT_100`."""
    return known_format(fmt) or DEFAULT_FORMAT


def validate_score(score: object, fmt: str) -> float:
    """The score to send for a format, or `ValueError` when it is not one of its values."""
    # One exception type for every invalid score: callers answer them all as `bad_score`.
    if isinstance(score, bool) or not isinstance(score, int | float):
        raise ValueError(f"score {score!r} is not a number")  # ruff: ignore[type-check-without-type-error]
    value = float(score)
    if math.isnan(value) or not 0 <= value <= _MAX_SCORE[fmt]:
        raise ValueError(f"score {score!r} is outside the range of {fmt}")
    decimals = _DECIMALS.get(fmt, 0)
    if abs(value - round(value, decimals)) > _PRECISION_TOLERANCE:
        raise ValueError(f"score {score!r} is too precise for {fmt}")
    return value

"""Rules for what an AniList progress write sets besides the progress.

The watch tracker and the manual "mark as watched" route both write progress,
and they must agree on the status, start and end dates and rewatch count
an episode implies, so neither decides those itself: both ask
`plan_list_update` and send exactly the keys it returns.
Dates are the host's local date and overwrite whatever AniList has stored.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

Choice = Literal["keep_dates", "restart", "rewatch"]
CHOICES: tuple[str, ...] = ("keep_dates", "restart", "rewatch")

CLEARED_DATE: dict[str, None] = {"year": None, "month": None, "day": None}

_STARTS_WATCHING = (None, "PLANNING", "PAUSED")


class EpisodeBeyondTotal(ValueError):
    pass


def fuzzy_date(day: date) -> dict[str, int]:
    return {"year": day.year, "month": day.month, "day": day.day}


def _progress(entry: dict | None) -> int:
    progress = (entry or {}).get("progress")
    return progress if isinstance(progress, int) else 0


def _status(entry: dict | None) -> str | None:
    return (entry or {}).get("status")


def needs_choice(entry: dict | None, episode: int) -> bool:
    # A COMPLETED entry can have progress 0 (completed while AniList did not
    # know the episode count); restarting it is just as ambiguous.
    return episode == 1 and (_progress(entry) > 0 or _status(entry) == "COMPLETED")


def choices_for(entry: dict | None) -> list[str]:
    if _status(entry) == "COMPLETED":
        return ["keep_dates", "restart", "rewatch"]
    return ["keep_dates", "restart"]


def plan_list_update(
    entry: dict | None,
    episode: int,
    *,
    total: int | None,
    today: date,
    choice: Choice | None = None,
) -> dict[str, Any]:
    if total is not None and episode > total:
        raise EpisodeBeyondTotal(f"episode {episode} is beyond the total of {total}")

    status = _status(entry)
    final = total is not None and episode == total
    repeating = choice == "rewatch" or (choice is None and status == "REPEATING")
    fresh_start = (
        choice is None and not repeating and episode == 1 and _progress(entry) == 0
    )

    plan: dict[str, Any] = {"progress": episode}

    if choice == "rewatch":
        plan["status"] = "REPEATING"
    elif choice == "restart" or fresh_start or status in _STARTS_WATCHING:
        plan["status"] = "CURRENT"
    elif status == "COMPLETED" and not final:
        plan["status"] = "CURRENT"
    else:
        plan["status"] = status

    if choice == "restart" or fresh_start:
        plan["startedAt"] = fuzzy_date(today)

    if final:
        plan["status"] = "COMPLETED"
        if repeating:
            plan["repeat"] = ((entry or {}).get("repeat") or 0) + 1
        else:
            plan["completedAt"] = fuzzy_date(today)
    elif choice == "restart":
        plan["completedAt"] = dict(CLEARED_DATE)

    return plan

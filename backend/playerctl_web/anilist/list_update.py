"""Rules for what an AniList progress write sets besides the progress.

The watch tracker and the manual "mark as watched" route both write progress,
and they must agree on the status, start and end dates and rewatch count
an episode implies, so neither decides those itself: both ask
`plan_list_update` and send exactly the keys it returns.
Dates are the host's local date and overwrite whatever AniList has stored.
Marking a completed movie as watched rewatches it in two writes,
which the manual route asks `plan_list_writes` for.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

Choice = Literal["keep_dates", "restart", "rewatch"]
CHOICES: tuple[str, ...] = ("keep_dates", "restart", "rewatch")

CLEARED_DATE: dict[str, None] = {"year": None, "month": None, "day": None}

_STARTS_WATCHING = (None, "PLANNING", "PAUSED")
_REWATCHABLE = ("COMPLETED", "REPEATING")


class EpisodeBeyondTotal(ValueError):
    pass


def fuzzy_date(day: date) -> dict[str, int]:
    return {"year": day.year, "month": day.month, "day": day.day}


def _progress(entry: dict | None) -> int:
    progress = (entry or {}).get("progress")
    return progress if isinstance(progress, int) else 0


def _status(entry: dict | None) -> str | None:
    return (entry or {}).get("status")


def rewatches_movie(entry: dict | None, episode: int, *, total: int | None) -> bool:
    return total == 1 and episode == 1 and _status(entry) in _REWATCHABLE


def needs_choice(entry: dict | None, episode: int, *, total: int | None = None) -> bool:
    if rewatches_movie(entry, episode, total=total):
        return False
    # A COMPLETED entry can have progress 0 (completed while AniList did not
    # know the episode count); restarting it is just as ambiguous.
    return episode == 1 and (_progress(entry) > 0 or _status(entry) == "COMPLETED")


def choices_for(entry: dict | None) -> list[str]:
    if _status(entry) == "COMPLETED":
        return ["keep_dates", "restart", "rewatch"]
    return ["keep_dates", "restart"]


def choice_accepted(
    entry: dict | None, episode: int, choice: str | None, *, total: int | None
) -> bool:
    """Whether `choice` answers the question an episode-1 mark raises, if any.

    A choice is only valid while the question still stands: a rewatch prompt
    accepted after progress moved on must not reset it to 1.
    A movie is rewatched without asking, so only the rewatch prompt applies.
    """
    if choice is None:
        return not needs_choice(entry, episode, total=total)
    if rewatches_movie(entry, episode, total=total):
        return choice == "rewatch"
    return needs_choice(entry, episode, total=total) and choice in choices_for(entry)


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
    repeating = choice == "rewatch" or (
        choice is None
        and (status == "REPEATING" or rewatches_movie(entry, episode, total=total))
    )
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


def plan_list_writes(
    entry: dict | None,
    episode: int,
    *,
    total: int | None,
    today: date,
    choice: Choice | None = None,
) -> list[dict[str, Any]]:
    """The writes a manual mark sends, in order.

    Rewatching a completed movie goes through REPEATING at progress 0 first:
    AniList records the rewatch as an activity of the status change,
    and neither write sends a date, so the start and end dates stay.
    An entry already REPEATING at progress 0 only needs the second write,
    which is also how a retry after a failed second write completes.

    The watch tracker keeps calling `plan_list_update`: it diverts a
    COMPLETED entry to the rewatch prompt and skips a REPEATING movie at
    progress 1, so it never needs the first write. When its cached entry
    was stale and the fresh one is a COMPLETED movie at progress 0, it
    writes only the second write, which keeps the dates as well.
    """
    final = plan_list_update(entry, episode, total=total, today=today, choice=choice)
    already_started = _status(entry) == "REPEATING" and _progress(entry) == 0
    if not rewatches_movie(entry, episode, total=total) or already_started:
        return [final]
    return [{"progress": 0, "status": "REPEATING"}, final]

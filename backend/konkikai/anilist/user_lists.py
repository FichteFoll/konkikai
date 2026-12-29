"""
Each AniList user's anime list, cached as one shared collection.

The playlist's list status (on list, progress, status, score) for every show of a
user comes from a single ``MediaListCollection`` request instead of one
``MediaList`` request per show, so a playlist of many shows, opened in several
tabs or devices, costs one request per user and freshness window. Concurrent
callers of one user share a single fetch, including its failure, and a failed
fetch never empties the cache or reports a show as not on the list.

Progress and score written by this backend, and entries fetched per show by
the watch logic, are patched into the cached rows (``patch``), also while a
fetch is running, so they survive that fetch. A change to any user's rows
advances ``revision()`` and notifies the ``anilist`` event stream topic.

This module does not import ``sync``, which imports it; callers pass their
GraphQL function in.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from konkikai.anilist import sessions
from konkikai.web import events

GraphqlFn = Callable[[str, dict[str, Any], str], Any]

MEDIA_LIST_COLLECTION = """
query ($userId: Int, $scoreFormat: ScoreFormat) {
  MediaListCollection(userId: $userId, type: ANIME) {
    lists {
      entries {
        mediaId
        status
        progress
        score(format: $scoreFormat)
        media {
          id
          episodes
          coverImage { medium large }
        }
      }
    }
  }
}
""".strip()

MAX_AGE_S = 300.0
FRESH_MAX_AGE_S = 10.0
PREPARE_MAX_AGE_S = 60.0
FAILURE_RETRY_S = 5.0

_lock = threading.Lock()
_user_locks: dict[int, threading.Lock] = {}
_lists: dict[int, tuple[float, dict[int, dict[str, Any]]]] = {}
_last_attempt: dict[int, float] = {}
_last_failure: dict[int, float] = {}
_fetching: set[int] = set()
_pending: dict[int, dict[int, dict[str, Any] | None]] = {}
_rev = 0


def _normalize(entry: dict[str, Any]) -> dict[str, Any]:
    progress = entry.get("progress")
    score = entry.get("score")
    media = entry.get("media")
    return {
        "status": entry.get("status"),
        "progress": progress if isinstance(progress, int) else 0,
        # In the account's own score format; 0 means "no score".
        "score": score if isinstance(score, int | float) and not isinstance(score, bool) else 0,
        "media": media if isinstance(media, dict) else None,
    }


def _parse_collection(data: Any) -> dict[int, dict[str, Any]] | None:
    if not isinstance(data, dict):
        return None
    collection = data.get("MediaListCollection")
    if not isinstance(collection, dict):
        return None
    parsed: dict[int, dict[str, Any]] = {}
    lists = collection.get("lists")
    if not isinstance(lists, list):
        return parsed
    for lst in lists:
        if not isinstance(lst, dict):
            continue
        entries = lst.get("entries")
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            media_id = entry.get("mediaId")
            if not isinstance(media_id, int):
                media = entry.get("media")
                if isinstance(media, dict):
                    media_id = media.get("id")
            if isinstance(media_id, int):
                parsed[media_id] = _normalize(entry)
    return parsed


def _differs(old: dict[int, dict[str, Any]], new: dict[int, dict[str, Any]]) -> bool:
    """Whether the rows differ in what the playlist shows (``listRev``)."""
    if old.keys() != new.keys():
        return True
    return any(
        old[mid]["status"] != row["status"]
        or old[mid]["progress"] != row["progress"]
        or old[mid]["score"] != row["score"]
        for mid, row in new.items()
    )


def _store_locked(user_id: int, rows: dict[int, dict[str, Any]], fetched_at: float) -> bool:
    global _rev
    previous = _lists.get(user_id)
    _lists[user_id] = (fetched_at, rows)
    if previous is not None and not _differs(previous[1], rows):
        return False
    _rev += 1
    return True


def _notify() -> None:
    events.get_hub().notify("anilist")


def _cached(user_id: int) -> dict[int, dict[str, Any]] | None:
    with _lock:
        cached = _lists.get(user_id)
    return None if cached is None else cached[1]


def _user_lock(user_id: int) -> threading.Lock:
    with _lock:
        return _user_locks.setdefault(user_id, threading.Lock())


def refresh(user_id: int, token: str, graphql_fn: GraphqlFn, *, since: float | None = None) -> bool:
    """Fetch the user's collection unless a fetch just finished or recently failed.

    A fetch that finished at or after ``since`` (default: now) is accepted
    instead of fetching again. Returns whether rows are cached for the user
    afterwards when no fetch was made, and whether the fetch succeeded otherwise.
    """
    called_at = time.monotonic() if since is None else since
    with _user_lock(user_id):
        with _lock:
            # A fetch that finished since the caller found the cache stale
            # answers this caller too, failed or not.
            if _last_attempt.get(user_id, 0.0) >= called_at:
                return user_id in _lists
            failed_at = _last_failure.get(user_id)
            if failed_at is not None and called_at - failed_at < FAILURE_RETRY_S:
                return user_id in _lists
            _fetching.add(user_id)
        try:
            variables = {"userId": user_id, "scoreFormat": sessions.score_format_of(user_id)}
            parsed = _parse_collection(graphql_fn(MEDIA_LIST_COLLECTION, variables, token))
            if parsed is None:
                with _lock:
                    _last_failure[user_id] = time.monotonic()
                return False
            with _lock:
                for media_id, entry in _pending.get(user_id, {}).items():
                    if entry is None:
                        parsed.pop(media_id, None)
                    else:
                        parsed[media_id] = entry
                changed = _store_locked(user_id, parsed, time.monotonic())
                _fetching.discard(user_id)
                _pending.pop(user_id, None)
        finally:
            with _lock:
                _last_attempt[user_id] = time.monotonic()
                _fetching.discard(user_id)
                _pending.pop(user_id, None)
    if changed:
        _notify()
    return True


def rows(
    user_id: int, token: str, graphql_fn: GraphqlFn, *, max_age: float = MAX_AGE_S
) -> dict[int, dict[str, Any]] | None:
    """The user's rows by media id, fetched when older than ``max_age``.

    Stale rows are served when the fetch fails; ``None`` means nothing is known.
    """
    checked_at = time.monotonic()
    with _lock:
        cached = _lists.get(user_id)
    if cached is not None and checked_at - cached[0] < max_age:
        return cached[1]
    refresh(user_id, token, graphql_fn, since=checked_at)
    return _cached(user_id)


def seed(user_id: int, rows: dict[int, dict[str, Any]]) -> None:
    """Store rows fetched elsewhere, e.g. by the cache flush."""
    normalized = {mid: _normalize(entry) for mid, entry in rows.items()}
    with _lock:
        changed = _store_locked(user_id, normalized, time.monotonic())
    if changed:
        _notify()


def patch(user_id: int, media_id: int, entry: dict[str, Any] | None) -> None:
    """Apply one show's entry (``None`` when it is not on the list) to the cached rows."""
    row = None if entry is None else _normalize(entry)
    with _lock:
        if user_id in _fetching:
            _pending.setdefault(user_id, {})[media_id] = row
        cached = _lists.get(user_id)
        if cached is None:
            return
        fetched_at, old_rows = cached
        new_rows = dict(old_rows)
        if row is None:
            new_rows.pop(media_id, None)
        else:
            new_rows[media_id] = row
        changed = _store_locked(user_id, new_rows, fetched_at)
    if changed:
        _notify()


def revision() -> int:
    return _rev

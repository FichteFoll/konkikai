"""
Notification log that browsers read with a cursor.

Download, rejected playlist change and AniList announcements are published
here as entries and read through ``GET /api/notifications?after=<seq>``;
the ``notifications`` SSE topic tells open tabs that a newer entry exists.

Design notes:

- Entries are read with a cursor instead of being drained, so a tab that is
  discarded or reloaded before it shows an entry still finds it later, and
  every browser of an account sees the same entries.
- ``seq`` is ``max(now_ms, last_seq + 1)``: it keeps increasing across
  backend restarts without persisting a counter for the in-memory entries.
  On load, the last issued ``seq`` is restored from the newest persisted one.
- The audience is resolved when an entry is read, not when it is published:
  an entry without account is ``all``; an account entry is ``account`` for
  every browser bound to that account at read time, and ``unbound`` for a
  browser bound to no account when it was published with ``hint_unbound``.
  The route resolves the browser's account, since ``anilist`` imports
  ``web.events`` and this module must not import ``anilist``.
- ``read`` answers the newest ``seq`` issued, whether or not its entry is
  visible to the caller, and computes it with the entries under one lock
  acquisition, so a client storing it never skips an entry.
- Each entry has its own TTL (``DOWNLOAD_TTL_S``, ``PLAYLIST_REJECTED_TTL_S``,
  ``ANILIST_TTL_S``). At most ``MAX_ENTRIES`` persisted and ``MAX_ENTRIES``
  in-memory entries are kept, the oldest of each dropped first, so a burst
  of download entries cannot evict AniList entries before their TTL.
- Entries published with ``persist`` (the AniList ones) are written to
  ``$XDG_STATE_HOME/konkikai/notifications.json`` after every change
  and loaded lazily on first use; the others live in memory only.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from konkikai import paths
from konkikai.web import events

logger = logging.getLogger(__name__)

DOWNLOAD_TTL_S = 30 * 60
PLAYLIST_REJECTED_TTL_S = 30 * 60
ANILIST_TTL_S = 24 * 60 * 60
MAX_ENTRIES = 500

_FILE_VERSION = 1
TOPIC = "notifications"

_lock = threading.Lock()
_entries: list[dict[str, Any]] = []
_loaded = False
_last_seq = 0


def publish(
    kind: str,
    payload: dict[str, Any],
    *,
    ttl_s: float,
    account: int | None = None,
    hint_unbound: bool = False,
    exclude_browser: str | None = None,
    persist: bool = False,
) -> int | None:
    """Append an entry and notify the ``notifications`` topic; returns its ``seq``.

    Never raises: returns ``None`` when the entry could not be recorded, and
    still returns the ``seq`` of a recorded entry when notifying the topic failed.
    Never call this while holding a lock that an SSE producer takes.
    """
    # Logged, not raised: publishers announce work that is already done
    # (an AniList write, a failed download) and must not be aborted by it.
    try:
        seq = _record(kind, payload, ttl_s, account, hint_unbound, exclude_browser, persist)
    except Exception:
        logger.exception("Could not record the %s notification", kind)
        return None
    try:
        events.get_hub().notify(TOPIC)
    except Exception:
        logger.exception("Could not announce the %s notification", kind)
    return seq


def _record(
    kind: str,
    payload: dict[str, Any],
    ttl_s: float,
    account: int | None,
    hint_unbound: bool,
    exclude_browser: str | None,
    persist: bool,
) -> int:
    global _last_seq
    with _lock:
        _ensure_loaded_locked()
        now = time.time()
        seq = max(int(now * 1000), _last_seq + 1)
        _last_seq = seq
        _entries.append(
            {
                "seq": seq,
                "kind": kind,
                "payload": dict(payload),
                "created": now,
                "expires": now + ttl_s,
                "account": account,
                "hint_unbound": hint_unbound,
                "exclude_browser": exclude_browser,
                "persist": persist,
            }
        )
        dropped_persisted = _prune_locked(now)
        if persist or dropped_persisted:
            _save_locked()
    return seq


def read(
    browser_id: str | None,
    account_of_browser: int | None,
    after: int | None,
) -> dict[str, Any]:
    """Entries after ``after`` visible to the browser, and the newest ``seq`` issued.

    Without ``after`` no entries are returned, so a browser without a stored
    cursor starts from the current ``seq`` instead of replaying the log.
    """
    with _lock:
        _ensure_loaded_locked()
        if _prune_locked(time.time()):
            _save_locked()
        if after is None:
            return {"seq": _last_seq, "entries": []}
        visible = []
        for entry in _entries:
            if entry["seq"] <= after:
                continue
            audience = _audience(entry, browser_id, account_of_browser)
            if audience is None:
                continue
            visible.append(
                {
                    "seq": entry["seq"],
                    "kind": entry["kind"],
                    "audience": audience,
                    "created": entry["created"],
                    "payload": entry["payload"],
                }
            )
        return {"seq": _last_seq, "entries": visible}


def latest_seq() -> int:
    with _lock:
        _ensure_loaded_locked()
        return _last_seq


def _audience(
    entry: dict[str, Any], browser_id: str | None, account_of_browser: int | None
) -> str | None:
    excluded = entry["exclude_browser"]
    if excluded is not None and excluded == browser_id:
        return None
    if entry["account"] is None:
        return "all"
    if entry["account"] == account_of_browser:
        return "account"
    if account_of_browser is None and entry["hint_unbound"]:
        return "unbound"
    return None


def _prune_locked(now: float) -> bool:
    """Drop expired entries and the oldest beyond ``MAX_ENTRIES`` per group; whether a persisted one went.

    Persisted and in-memory entries are capped separately; ``_entries`` stays ordered by ``seq``.
    """
    alive = [e for e in _entries if e["expires"] > now]
    persisted = [e for e in alive if e["persist"]][-MAX_ENTRIES:]
    in_memory = [e for e in alive if not e["persist"]][-MAX_ENTRIES:]
    kept = sorted(persisted + in_memory, key=lambda e: e["seq"])
    dropped_persisted = sum(e["persist"] for e in _entries) != len(persisted)
    _entries[:] = kept
    return dropped_persisted


def _log_path() -> Path:
    return paths.state_dir() / "notifications.json"


def _ensure_loaded_locked() -> None:
    global _loaded, _last_seq
    if _loaded:
        return
    _loaded = True
    stored = _read_file()
    if stored:
        _last_seq = max(_last_seq, *(e["seq"] for e in stored))
    now = time.time()
    _entries[:0] = [e for e in stored if e["expires"] > now]


def _read_file() -> list[dict[str, Any]]:
    try:
        raw = json.loads(_log_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        logger.warning("Ignoring unreadable notification log: %s", exc)
        return []
    if not isinstance(raw, dict) or raw.get("version") != _FILE_VERSION:
        return []
    entries = raw.get("entries")
    if not isinstance(entries, list):
        return []
    valid = [e for e in entries if _is_valid_entry(e)]
    return sorted(({**e, "persist": True} for e in valid), key=lambda e: e["seq"])


def _is_valid_entry(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    seq = entry.get("seq")
    account = entry.get("account")
    exclude = entry.get("exclude_browser")
    return (
        isinstance(seq, int)
        and not isinstance(seq, bool)
        and isinstance(entry.get("kind"), str)
        and isinstance(entry.get("payload"), dict)
        and all(isinstance(entry.get(k), (int, float)) for k in ("created", "expires"))
        and (account is None or (isinstance(account, int) and not isinstance(account, bool)))
        and isinstance(entry.get("hint_unbound"), bool)
        and (exclude is None or isinstance(exclude, str))
    )


def _save_locked() -> None:
    data = {"version": _FILE_VERSION, "entries": [e for e in _entries if e["persist"]]}
    path = _log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    except OSError as exc:
        logger.warning("Could not write the notification log: %s", exc)
        return
    # Logged, not raised: publishers are download workers and AniList writes
    # that must not fail because the log could not be persisted.
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        Path(tmp).replace(path)
    except Exception as exc:
        logger.warning("Could not write the notification log: %s", exc)
        with contextlib.suppress(OSError):
            Path(tmp).unlink()

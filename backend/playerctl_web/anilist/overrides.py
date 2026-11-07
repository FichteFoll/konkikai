"""Manual AniList title mappings chosen by the user.

A mapping binds a series title, as derived from a playlist entry's source by
``series_key``, to one AniList media and wins over every automatic match.
Mappings are user data, so they live in their own file next to the AniList
catalog, which is a cache that flushes and miss resets prune.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

from playerctl_web.anilist import catalog as anilist_catalog
from playerctl_web.web import events

logger = logging.getLogger(__name__)

_STORE_VERSION = 1
_QUERY_MAX = 200

_lock = threading.RLock()
_mappings: dict[str, dict[str, Any]] = {}  # folded query -> stored mapping
_loaded = False
_rev = 0


def _store_path() -> Path:
    return anilist_catalog._config_dir() / "anilist_overrides.json"


def _valid_id(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _read_mappings(path: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        logger.warning("AniList overrides unreadable, starting empty: %s", e)
        return {}
    mappings = data.get("mappings") if isinstance(data, dict) else None
    if not isinstance(mappings, dict):
        logger.warning("AniList overrides malformed, starting empty: %s", path)
        return {}
    return {
        str(key): entry
        for key, entry in mappings.items()
        if isinstance(entry, dict) and _valid_id(entry.get("id"))
    }


def _load() -> None:
    global _mappings, _loaded
    with _lock:
        if _loaded:
            return
        _mappings = _read_mappings(_store_path())
        _loaded = True


def _save(mappings: dict[str, dict[str, Any]]) -> None:
    path = _store_path()
    tmp = path.with_suffix(".tmp")
    payload = {"version": _STORE_VERSION, "mappings": mappings}
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _replace(mappings: dict[str, dict[str, Any]]) -> None:
    """Write ``mappings`` to disk first, so a failed save changes nothing in memory."""
    global _mappings, _rev
    _save(mappings)
    _mappings = mappings
    _rev += 1


def _as_result(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "url": entry.get("url"),
        "mode": "manual",
        "id": entry["id"],
        "title": entry.get("title"),
        "coverImage": entry.get("coverImage"),
        "episodes": entry.get("episodes"),
    }


def _optional(value: Any, kind: type) -> Any:
    return value if isinstance(value, kind) else None


def series_key(source: str) -> str:
    """Series title of a playlist entry's source, season and year suffix included."""
    if not source:
        return ""
    return anilist_catalog._aniparse_title(source)[0].strip()


def get_override(query: str) -> dict[str, Any] | None:
    key = anilist_catalog._fold(query)
    if not key:
        return None
    _load()
    with _lock:
        entry = _mappings.get(key)
        return _as_result(entry) if entry is not None else None


def for_source(name: str) -> dict[str, Any] | None:
    return get_override(series_key(name))


def set_override(query: str, result: dict[str, Any]) -> dict[str, Any]:
    key = anilist_catalog._fold(query)
    if not key:
        raise ValueError(f"empty mapping key for {query!r}")
    media_id = result.get("id")
    if not _valid_id(media_id):
        raise ValueError(f"bad AniList id {media_id!r}")
    url = result.get("url")
    entry = {
        "query": query.strip()[:_QUERY_MAX],
        "id": media_id,
        "title": _optional(result.get("title"), str),
        "url": url if isinstance(url, str) and url else f"https://anilist.co/anime/{media_id}",
        "coverImage": _optional(result.get("coverImage"), str),
        "episodes": _optional(result.get("episodes"), int),
        "at": time.time(),
    }
    _load()
    with _lock:
        _replace({**_mappings, key: entry})
        stored = _as_result(entry)
    events.get_hub().notify("anilist")
    return stored


def clear_override(query: str) -> bool:
    """Remove the mapping of ``query``; True when there was one."""
    key = anilist_catalog._fold(query)
    if not key:
        return False
    _load()
    with _lock:
        if key not in _mappings:
            return False
        _replace({k: v for k, v in _mappings.items() if k != key})
    events.get_hub().notify("anilist")
    return True


def revision() -> int:
    """Counter bumped by every mapping change, for the ``anilist`` event topic."""
    return _rev

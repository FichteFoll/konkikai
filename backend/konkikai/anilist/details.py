"""Cached AniList media details for the now-playing panel and the watch tracker.

Every client asks for the details of the item it is showing, so one fetch per
media id is shared by all of them. Tags are never requested: they can carry
spoilers.
"""

from __future__ import annotations

import html
import re
import threading
import time
from typing import Any

from flask import Flask, jsonify

from konkikai.anilist import mapping

CACHE_TTL_S = 6 * 3600.0
CACHE_MIN_TTL_S = 60.0
CACHE_MAX_ENTRIES = 256
LENGTH_RETRY_S = 60.0

DETAILS_QUERY = """
query ($id: Int) {
  Page(page: 1, perPage: 1) {
    media(id: $id, type: ANIME) {
      id siteUrl format status episodes duration season seasonYear averageScore
      genres synonyms description(asHtml: false)
      title { romaji english native userPreferred }
      coverImage { extraLarge large medium color }
      studios(isMain: true) { nodes { name } }
      nextAiringEpisode { episode airingAt }
    }
  }
}
"""

_BREAK_TAG = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]*>")
_LINE_BREAKS = re.compile(r"\n{2,}")

_cache: dict[int, tuple[float, dict[str, Any]]] = {}
_cache_lock = threading.Lock()
_fetch_locks: dict[int, threading.Lock] = {}
_fetch_locks_lock = threading.Lock()
# media id -> when `episode_length` may ask AniList again after a failure
_failed_until: dict[int, float] = {}


class DetailsUnavailable(Exception):
    """AniList could not be asked for the details of a media."""


def clean_synopsis(description: Any) -> str:
    """Plain text of an AniList description, paragraphs kept as blank lines."""
    if not isinstance(description, str):
        return ""
    text = _TAG.sub("", _BREAK_TAG.sub("\n", description))
    lines = (" ".join(line.split()) for line in html.unescape(text).splitlines())
    return _LINE_BREAKS.sub("\n\n", "\n".join(lines)).strip()


def cache_ttl(media: dict[str, Any], now_epoch: float) -> float:
    """6 h, but not past the next episode's airing, which changes the details."""
    ttl = CACHE_TTL_S
    next_airing = media.get("nextAiring")
    if next_airing:
        ttl = min(ttl, next_airing["airingAt"] - now_epoch)
    return max(ttl, CACHE_MIN_TTL_S)


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _strings(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    return [v for v in values if isinstance(v, str)]


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _key_visual(images: dict[str, Any]) -> str | None:
    for size in ("extraLarge", "large", "medium"):
        url = images.get(size)
        if isinstance(url, str) and url:
            return url
    return None


def _next_airing(value: Any) -> dict[str, int] | None:
    episode = _int_or_none(_dict(value).get("episode"))
    airing_at = _int_or_none(_dict(value).get("airingAt"))
    if episode is None or airing_at is None:
        return None
    return {"episode": episode, "airingAt": airing_at}


def media_details(media_id: int, media: dict[str, Any]) -> dict[str, Any]:
    title = _dict(media.get("title"))
    images = _dict(media.get("coverImage"))
    studios = _dict(media.get("studios")).get("nodes")
    return {
        "id": media_id,
        "siteUrl": _str_or_none(media.get("siteUrl")) or f"https://anilist.co/anime/{media_id}",
        "title": {
            key: _str_or_none(title.get(key))
            for key in ("romaji", "english", "native", "userPreferred")
        },
        "keyVisual": _key_visual(images),
        "color": _str_or_none(images.get("color")),
        "format": _str_or_none(media.get("format")),
        "status": _str_or_none(media.get("status")),
        "episodes": _int_or_none(media.get("episodes")),
        "duration": _int_or_none(media.get("duration")),
        "season": _str_or_none(media.get("season")),
        "seasonYear": _int_or_none(media.get("seasonYear")),
        "averageScore": _int_or_none(media.get("averageScore")),
        "genres": _strings(media.get("genres")),
        "synonyms": _strings(media.get("synonyms")),
        "studios": _strings(
            [_dict(node).get("name") for node in studios] if isinstance(studios, list) else []
        ),
        "nextAiring": _next_airing(media.get("nextAiringEpisode")),
        "synopsis": clean_synopsis(media.get("description")),
    }


def _cache_get(media_id: int) -> dict[str, Any] | None:
    with _cache_lock:
        entry = _cache.get(media_id)
        if entry is None or entry[0] <= time.monotonic():
            return None
        return entry[1]


def _cache_put(media_id: int, payload: dict[str, Any]) -> None:
    now = time.monotonic()
    ttl = cache_ttl(payload["media"], time.time())
    with _cache_lock:
        for stale in [k for k, (expires, _) in _cache.items() if expires <= now]:
            del _cache[stale]
        _cache.pop(media_id, None)
        while len(_cache) >= CACHE_MAX_ENTRIES:
            del _cache[next(iter(_cache))]
        _cache[media_id] = (now + ttl, payload)


def _fetch_lock(media_id: int) -> threading.Lock:
    with _fetch_locks_lock:
        return _fetch_locks.setdefault(media_id, threading.Lock())


def _fetch(media_id: int) -> dict[str, Any]:
    page, failure = mapping.fetch_media_page(DETAILS_QUERY, {"id": media_id})
    if failure is not None:
        return failure
    media = next((m for m in page.get("media") or [] if isinstance(m, dict)), None)
    if media is None:
        return {"ok": False, "error": "unknown_media"}
    payload = {"ok": True, "media": media_details(media_id, media)}
    _cache_put(media_id, payload)
    return payload


def _cached_or_fetched(media_id: int) -> dict[str, Any]:
    cached = _cache_get(media_id)
    if cached is not None:
        return cached
    with _fetch_lock(media_id):
        # A concurrent request for the same id may have filled the cache meanwhile.
        return _cache_get(media_id) or _fetch(media_id)


def episode_length(media_id: int) -> float | None:
    """The length of an episode in seconds; None when AniList has none or does not know the media.

    Raises `DetailsUnavailable` when AniList could not be asked,
    and keeps raising it for `LENGTH_RETRY_S` without asking again:
    the watch tracker calls this on every tick.
    """
    if _cache_get(media_id) is None and time.monotonic() < _failed_until.get(media_id, 0.0):
        raise DetailsUnavailable(media_id)
    payload = _cached_or_fetched(media_id)
    if payload.get("error") == "unknown_media":
        return None
    if not payload["ok"]:
        _failed_until[media_id] = time.monotonic() + LENGTH_RETRY_S
        raise DetailsUnavailable(media_id)
    minutes = payload["media"]["duration"]
    return minutes * 60.0 if minutes and minutes > 0 else None


def register_anilist_details(app: Flask) -> None:
    @app.get("/api/anilist/media/<media_id>")
    def anilist_media_details(media_id: str):
        parsed = mapping._positive_int(media_id, mapping.MAX_MEDIA_ID)
        if parsed is None:
            return mapping._bad_request(f"id must be an integer from 1 to {mapping.MAX_MEDIA_ID}")

        # Failures are answered with 200 so that the frontend keeps
        # `rateLimitedFor`; its `getJson` throws on other statuses.
        return jsonify(_cached_or_fetched(parsed))

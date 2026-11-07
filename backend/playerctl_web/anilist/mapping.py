"""Routes for correcting the AniList match of a title by hand.

Search results and the media chosen for a mapping never enter the AniList
catalog: it feeds fuzzy matching, so loosely related entries would change
automatic matches of unrelated titles.
"""

from __future__ import annotations

import html
import re
import threading
import time
from typing import Any

from flask import Flask, jsonify, request

from playerctl_web.anilist import catalog as anilist_catalog
from playerctl_web.anilist import resolve as anilist_resolve

PER_PAGE = 24
MAX_QUERY_LENGTH = 200
MAX_PAGE = 50
SYNOPSIS_LIMIT = 400

CACHE_TTL_S = 10 * 60.0
CACHE_MAX_ENTRIES = 256

_MEDIA_FIELDS = """
    id siteUrl format episodes seasonYear description(asHtml: false)
    title { romaji english native userPreferred }
    coverImage { large medium }
"""

SEARCH_QUERY = f"""
query ($search: String, $page: Int) {{
  Page(page: $page, perPage: {PER_PAGE}) {{
    pageInfo {{ hasNextPage }}
    media(search: $search, type: ANIME, sort: SEARCH_MATCH) {{ {_MEDIA_FIELDS} }}
  }}
}}
"""

# A Page query, unlike Media(id:), answers an unknown id with an empty list
# instead of HTTP 404, which _graphql would report as "unreachable".
MEDIA_BY_ID_QUERY = f"""
query ($id: Int) {{
  Page(page: 1, perPage: 1) {{
    pageInfo {{ hasNextPage }}
    media(id: $id, type: ANIME) {{ {_MEDIA_FIELDS} }}
  }}
}}
"""

_BREAK_TAG = re.compile(r"<br\s*/?>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]*>")

_cache: dict[tuple, tuple[float, dict[str, Any]]] = {}
_cache_lock = threading.Lock()


def graphql_failure() -> dict[str, Any]:
    """Error payload for an AniList request that got no answer.

    `_graphql` returns None for a 429, for an unreachable API and for a local
    bucket without a slot within 10 s; only the first and last are rate limits.
    """
    wait = max(anilist_resolve.rate_limited_remaining(), anilist_resolve.next_turn_in())
    limited = anilist_resolve.is_rate_limited() or wait > 0
    return {
        "ok": False,
        "error": "rate_limited" if limited else "unavailable",
        "rateLimited": limited,
        "rateLimitedFor": round(wait, 1),
    }


def fetch_media_page(query: str, variables: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Run a `Page` query; returns `(page, None)` or `(None, graphql_failure())`."""
    if anilist_resolve.is_rate_limited():
        return None, graphql_failure()
    payload = anilist_resolve._graphql(query, variables)
    if payload is None:
        return None, graphql_failure()
    page = (payload.get("data") or {}).get("Page")
    if not isinstance(page, dict):
        # AniList answered, so the busy local bucket says nothing about the cause.
        return None, {"ok": False, "error": "unavailable", "rateLimited": False, "rateLimitedFor": 0.0}
    return page, None


def _synopsis(description: Any) -> str:
    if not isinstance(description, str):
        return ""
    text = _TAG.sub("", _BREAK_TAG.sub(" ", description))
    text = " ".join(html.unescape(text).split())
    if len(text) <= SYNOPSIS_LIMIT:
        return text
    head, _, _ = text[:SYNOPSIS_LIMIT].rpartition(" ")
    return (head or text[:SYNOPSIS_LIMIT]) + "…"


def _cover(media: dict[str, Any]) -> str | None:
    images = media.get("coverImage")
    if not isinstance(images, dict):
        return None
    for size in ("large", "medium"):
        url = images.get(size)
        if isinstance(url, str) and url:
            return url
    return None


def media_card(media: dict[str, Any]) -> dict[str, Any]:
    media_id = media.get("id")
    return {
        "id": media_id,
        "title": (anilist_resolve._titles_of(media) or [None])[0],
        "coverImage": _cover(media),
        "format": media.get("format"),
        "episodes": media.get("episodes"),
        "seasonYear": media.get("seasonYear"),
        "synopsis": _synopsis(media.get("description")),
        "siteUrl": media.get("siteUrl") or f"https://anilist.co/anime/{media_id}",
    }


def _cache_get(key: tuple) -> dict[str, Any] | None:
    with _cache_lock:
        entry = _cache.get(key)
        if entry is None or entry[0] <= time.monotonic():
            return None
        return entry[1]


def _cache_put(key: tuple, payload: dict[str, Any]) -> None:
    now = time.monotonic()
    with _cache_lock:
        for stale in [k for k, (expires, _) in _cache.items() if expires <= now]:
            del _cache[stale]
        _cache.pop(key, None)
        while len(_cache) >= CACHE_MAX_ENTRIES:
            del _cache[next(iter(_cache))]
        _cache[key] = (now + CACHE_TTL_S, payload)


def _bad_request(message: str):
    return jsonify({"ok": False, "error": "bad_request", "message": message}), 400


def _positive_int(raw: str, upper: int | None = None) -> int | None:
    if not (raw.isascii() and raw.isdigit()):
        return None
    value = int(raw)
    if value < 1 or (upper is not None and value > upper):
        return None
    return value


def register_anilist_mapping(app: Flask) -> None:
    @app.get("/api/anilist/search")
    def anilist_search():
        raw_query = request.args.get("q")
        raw_id = request.args.get("id")
        if (raw_query is None) == (raw_id is None):
            return _bad_request("exactly one of q and id required")

        if raw_id is not None:
            media_id = _positive_int(raw_id)
            if media_id is None:
                return _bad_request("id must be a positive integer")
            key = ("id", media_id, 1)
            query, variables, page_number = MEDIA_BY_ID_QUERY, {"id": media_id}, 1
        else:
            page_number = _positive_int(request.args.get("page", "1"), MAX_PAGE)
            if page_number is None:
                return _bad_request(f"page must be an integer from 1 to {MAX_PAGE}")
            text = " ".join(raw_query.split())
            if not text or len(text) > MAX_QUERY_LENGTH:
                return _bad_request(f"q must have 1 to {MAX_QUERY_LENGTH} characters")
            key = ("q", anilist_catalog._fold(text), page_number)
            query, variables = SEARCH_QUERY, {"search": text, "page": page_number}

        cached = _cache_get(key)
        if cached is not None:
            return jsonify(cached)

        page, failure = fetch_media_page(query, variables)
        if failure is not None:
            return jsonify({**failure, "results": []})

        media = [m for m in page.get("media") or [] if isinstance(m, dict)]
        payload = {
            "ok": True,
            "page": page_number,
            "hasNextPage": bool((page.get("pageInfo") or {}).get("hasNextPage")) and key[0] == "q",
            "results": [media_card(m) for m in media],
        }
        _cache_put(key, payload)
        return jsonify(payload)

"""Routes for correcting the AniList match of a title by hand.

Search results and the media chosen for a mapping never enter the AniList
catalog: it feeds fuzzy matching, so loosely related entries would change
automatic matches of unrelated titles.
"""

from __future__ import annotations

import html
import logging
import re
import threading
import time
from typing import Any

from flask import Flask, jsonify, request

from konkikai.anilist import catalog as anilist_catalog
from konkikai.anilist import overrides as anilist_overrides
from konkikai.anilist import resolve as anilist_resolve
from konkikai.anilist import sync as anilist_sync
from konkikai.anilist import targets
from konkikai.web.request_body import json_object

logger = logging.getLogger(__name__)

PER_PAGE = 24
MAX_QUERY_LENGTH = 200
MAX_PAGE = 50
# AniList ids are GraphQL `Int`s, which it rejects beyond 32 bits.
MAX_MEDIA_ID = 2**31 - 1
SYNOPSIS_LIMIT = 400
_REFUSAL_MARGIN_S = 1.0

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
    turn_in = anilist_resolve.next_turn_in()
    wait = max(anilist_resolve.rate_limited_remaining(), turn_in)
    # The bucket refused the slot when its wait exceeded the maximum; the
    # margin covers the refill since then. Past it, the next request would be
    # refused as well, so "rate limited" holds either way.
    refused = turn_in >= anilist_resolve._RATE_DEFAULT_MAX_WAIT - _REFUSAL_MARGIN_S
    limited = anilist_resolve.is_rate_limited() or refused
    return {
        "ok": False,
        "error": "rate_limited" if limited else "unavailable",
        "rateLimited": limited,
        "rateLimitedFor": round(wait, 1),
    }


def fetch_media_page(
    query: str, variables: dict[str, Any]
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Run a `Page` query; returns `(page, None)` or `(None, graphql_failure())`."""
    if anilist_resolve.is_rate_limited():
        return None, graphql_failure()
    payload = anilist_resolve._graphql(query, variables)
    if payload is None:
        return None, graphql_failure()
    page = (payload.get("data") or {}).get("Page")
    if not isinstance(page, dict):
        # AniList answered, so the busy local bucket says nothing about the cause.
        return None, {
            "ok": False,
            "error": "unavailable",
            "rateLimited": False,
            "rateLimitedFor": 0.0,
        }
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


def _source_key(source: Any) -> targets.MappingKey | None:
    """Mapping key of a playlist entry's source, or None when there is none."""
    if not isinstance(source, str) or not source or len(source) > targets.MAX_SOURCE_LENGTH:
        return None
    key = targets.mapping_key(source)
    return key if anilist_catalog._fold(key.query) else None


def _save_failed(error: OSError):
    logger.warning("AniList mapping not saved: %s", error)
    return jsonify({"ok": False, "error": "save_failed"}), 500


def _bad_source():
    return _bad_request(
        f"source must have 1 to {targets.MAX_SOURCE_LENGTH} characters and name a series"
    )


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
            media_id = _positive_int(raw_id, MAX_MEDIA_ID)
            if media_id is None:
                return _bad_request(f"id must be an integer from 1 to {MAX_MEDIA_ID}")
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

    @app.get("/api/anilist/media_progress")
    def anilist_media_progress():
        """Progress for one media id: cached CURRENT list first, else one MediaList query."""
        username = " ".join((request.args.get("username") or "").split())
        media_id = _positive_int(request.args.get("id"), MAX_MEDIA_ID)
        if not username or media_id is None:
            return _bad_request("username and id required")
        # Warm list from Progress tab avoids a network call.
        entries = anilist_resolve._fetch_watching_entries(username)
        if entries is not None:
            for ent in entries:
                media = ent.get("media") if isinstance(ent, dict) else None
                if isinstance(media, dict) and media.get("id") == media_id:
                    try:
                        progress = int(ent.get("progress") or 0)
                    except TypeError, ValueError:
                        progress = 0
                    return jsonify(
                        {"ok": True, "progress": max(0, progress), "source": "watching_list"}
                    )
        # Not on CURRENT / list miss → one targeted lookup (null MediaList → 0).
        payload = anilist_resolve._graphql(
            """
            query ($userName: String!, $mediaId: Int!) {
              MediaList(userName: $userName, mediaId: $mediaId) { progress }
            }
            """.strip(),
            {"userName": username, "mediaId": media_id},
        )
        if payload is None:
            return jsonify({"ok": False, "error": "unavailable", "progress": 0}), 503
        data = payload.get("data") if isinstance(payload, dict) else None
        row = (data or {}).get("MediaList") if isinstance(data, dict) else None
        progress = 0
        if isinstance(row, dict):
            try:
                progress = int(row.get("progress") or 0)
            except TypeError, ValueError:
                progress = 0
        return jsonify({"ok": True, "progress": max(0, progress), "source": "media_list"})

    @app.get("/api/anilist/mapping")
    def anilist_mapping():
        source = request.args.get("source")
        key = _source_key(source)
        if key is None:
            return _bad_source()
        return jsonify(
            {
                "ok": True,
                "key": key.query,
                "mapping": anilist_overrides.get_override(key.query, scope=key.scope),
                # Without a channel the mapping applies to this video only.
                "link": {"channel": key.link.channel} if key.link else None,
                "current": anilist_sync.match_result(targets.match_source(source)),
            }
        )

    @app.post("/api/anilist/mapping")
    def anilist_set_mapping():
        body = json_object()
        key = _source_key(body.get("source"))
        if key is None:
            return _bad_source()
        media_id = body.get("mediaId")
        # null / omitted mediaId → permanent unmatched (not anime / no AniList entry)
        if media_id is None:
            try:
                mapping = anilist_overrides.set_override(
                    key.query, {"unmatched": True, "id": None}, scope=key.scope
                )
            except ValueError as e:
                return _bad_request(str(e))
            except OSError as e:
                return _save_failed(e)
            anilist_sync.forget_reported()
            return jsonify({"ok": True, "key": key.query, "mapping": mapping})

        if (
            not isinstance(media_id, int)
            or isinstance(media_id, bool)
            or not 1 <= media_id <= MAX_MEDIA_ID
        ):
            return _bad_request(
                f"mediaId must be an integer from 1 to {MAX_MEDIA_ID}, or null to unmatch"
            )

        page, failure = fetch_media_page(MEDIA_BY_ID_QUERY, {"id": media_id})
        if failure is not None:
            return jsonify(failure), 503
        media = next((m for m in page.get("media") or [] if isinstance(m, dict)), None)
        if media is None:
            return jsonify({"ok": False, "error": "unknown_media"}), 404

        result = {
            **anilist_resolve._success_result(media, "manual"),
            "episodes": media.get("episodes"),
        }
        try:
            mapping = anilist_overrides.set_override(key.query, result, scope=key.scope)
        except ValueError as e:
            return _bad_request(str(e))
        except OSError as e:
            return _save_failed(e)
        anilist_sync.forget_reported()
        return jsonify({"ok": True, "key": key.query, "mapping": mapping})

    @app.post("/api/anilist/mapping/clear")
    def anilist_clear_mapping():
        key = _source_key(json_object().get("source"))
        if key is None:
            return _bad_source()
        try:
            cleared = anilist_overrides.clear_override(key.query, scope=key.scope)
        except OSError as e:
            return _save_failed(e)
        if cleared:
            anilist_sync.forget_reported()
        return jsonify({"ok": True, "key": key.query, "cleared": cleared})

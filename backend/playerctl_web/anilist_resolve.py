"""
On-demand AniList title → URL resolve for PlayerCTL-Web.

    from anilist_resolve import register_anilist_resolve
    register_anilist_resolve(app)

GET /api/anilist_resolve?title=<series title>
  → {
      "url": "https://anilist.co/anime/… | https://anilist.co/search/anime?search=…",
      "mode": "single" | "exact" | "search",
      "id": <int|null>,
      "title": <matched title|null>
    }

Always returns a usable url. If GraphQL is down or ambiguous → search page.
Public GraphQL only (no OAuth).
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlencode

from flask import Flask, jsonify, request

logger = logging.getLogger(__name__)

ANILIST_GRAPHQL = "https://graphql.anilist.co"
SEARCH_PAGE = "https://anilist.co/search/anime"

# Successful entry matches stick around; failures / pure search fall back expire fast
# so a temporary AniList outage does not poison the cache.
TTL_SUCCESS = 6 * 60 * 60  # 6h for single/exact
TTL_SEARCH = 30 * 60  # 30m for ambiguous search-page results
TTL_ERROR = 45  # seconds — API down / timeout

QUERY = """
query ($search: String!) {
  Page(page: 1, perPage: 8) {
    media(search: $search, type: ANIME, sort: SEARCH_MATCH) {
      id
      siteUrl
      title {
        romaji
        english
        native
        userPreferred
      }
    }
  }
}
""".strip()

# title_key → (expires_at, payload)
_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_MAX = 1024


def _norm(s: str) -> str:
    return " ".join((s or "").casefold().split())


def _titles_of(media: dict[str, Any]) -> list[str]:
    t = media.get("title") or {}
    out: list[str] = []
    for key in ("romaji", "english", "native", "userPreferred"):
        val = t.get(key)
        if isinstance(val, str) and val.strip():
            out.append(val.strip())
    return out


def _exact_matches(media_list: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    nq = _norm(query)
    if not nq:
        return []
    hits: list[dict[str, Any]] = []
    for m in media_list:
        for title in _titles_of(m):
            if _norm(title) == nq:
                hits.append(m)
                break
    return hits


def _search_url(title: str) -> str:
    return f"{SEARCH_PAGE}?{urlencode({'search': title})}"


def _entry_url(media: dict[str, Any]) -> str:
    site = media.get("siteUrl")
    if isinstance(site, str) and site.startswith("http"):
        return site
    mid = media.get("id")
    return f"https://anilist.co/anime/{mid}"


def _search_result(title: str) -> dict[str, Any]:
    return {
        "url": _search_url(title),
        "mode": "search",
        "id": None,
        "title": None,
    }


def _cache_get(key: str) -> dict[str, Any] | None:
    hit = _cache.get(key)
    if not hit:
        return None
    expires, payload = hit
    if time.monotonic() >= expires:
        _cache.pop(key, None)
        return None
    return payload


def _cache_set(key: str, payload: dict[str, Any], ttl: float) -> None:
    if len(_cache) >= _CACHE_MAX:
        # Drop expired first, then arbitrary oldest-ish keys
        now = time.monotonic()
        for k, (exp, _) in list(_cache.items()):
            if exp <= now:
                _cache.pop(k, None)
        while len(_cache) >= _CACHE_MAX:
            _cache.pop(next(iter(_cache)), None)
    _cache[key] = (time.monotonic() + ttl, payload)


def _resolve(title: str) -> dict[str, Any]:
    cached = _cache_get(title)
    if cached is not None:
        return cached

    body = json.dumps({"query": QUERY, "variables": {"search": title}}).encode("utf-8")
    req = urllib.request.Request(
        ANILIST_GRAPHQL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "PlayerCTL-Web/1.0 (anilist_resolve)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, OSError) as e:
        logger.debug("AniList resolve failed for %r: %s", title, e)
        result = _search_result(title)
        _cache_set(title, result, TTL_ERROR)
        return result

    if payload.get("errors"):
        logger.debug("AniList GraphQL errors for %r: %s", title, payload["errors"])
        result = _search_result(title)
        _cache_set(title, result, TTL_ERROR)
        return result

    media_list = (((payload.get("data") or {}).get("Page") or {}).get("media") or [])
    media_list = [m for m in media_list if isinstance(m, dict) and m.get("id")]

    if len(media_list) == 0:
        result = _search_result(title)
        _cache_set(title, result, TTL_SEARCH)
        return result

    if len(media_list) == 1:
        m = media_list[0]
        preferred = (_titles_of(m) or [None])[0]
        result = {
            "url": _entry_url(m),
            "mode": "single",
            "id": m.get("id"),
            "title": preferred,
        }
        _cache_set(title, result, TTL_SUCCESS)
        return result

    exact = _exact_matches(media_list, title)
    if len(exact) == 1:
        m = exact[0]
        preferred = (_titles_of(m) or [None])[0]
        result = {
            "url": _entry_url(m),
            "mode": "exact",
            "id": m.get("id"),
            "title": preferred,
        }
        _cache_set(title, result, TTL_SUCCESS)
        return result

    result = _search_result(title)
    _cache_set(title, result, TTL_SEARCH)
    return result


def register_anilist_resolve(app: Flask) -> None:
    @app.get("/api/anilist_resolve")
    def anilist_resolve():
        raw = (request.args.get("title") or "").strip()
        if not raw:
            return jsonify({"error": "title required", "url": _search_url(""), "mode": "search"}), 400
        if len(raw) > 200:
            return jsonify({"error": "title too long", "url": _search_url(raw[:200]), "mode": "search"}), 400

        search = " ".join(raw.split())
        return jsonify(_resolve(search))

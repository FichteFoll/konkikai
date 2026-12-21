"""
On-demand IMDb title → URL resolve for konkikai.

GET /api/imdb_resolve?title=<series or movie title>
  → {
      "url": "https://www.imdb.com/title/tt…/ | https://www.imdb.com/find/?q=…&s=tt",
      "mode": "single" | "exact" | "search",
      "id": "tt…" | null,
      "title": <matched title|null>
    }

GET /api/imdb_redirect?title=<series or movie title>
  → 302 to the same url, so a plain link resolves the title only when followed.
    A missing title answers 400, a title over 200 characters is cut to 200.

IMDb has no free public search API comparable to AniList GraphQL. We use the
same autocomplete endpoint the IMDb website uses (suggestion JSON). Matching
reuses the AniList-style pipeline: strip S1/S2, fold diacritics, try variants,
prefer exact folded title hits.

Always returns a usable url (search page fallback).
"""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from flask import Flask, jsonify, redirect, request

logger = logging.getLogger(__name__)
try:
    from konkikai import logutil
except ImportError:  # pragma: no cover
    logutil = None  # type: ignore[assignment]

SUGGEST_URL = "https://v3.sg.media-imdb.com/suggestion/x/{query}.json"
FIND_URL = "https://www.imdb.com/find/"
TITLE_URL = "https://www.imdb.com/title/{id}/"

TTL_SUCCESS = 6 * 60 * 60
TTL_SEARCH = 30 * 60
TTL_ERROR = 45

_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_MAX = 1024

_SEASON_SUFFIX_RE = re.compile(r"\s+S(\d+)\s*$", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^\w\s]", re.UNICODE)


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.casefold()
    s = _NON_ALNUM_RE.sub(" ", s)
    return " ".join(s.split())


def _parse_season_suffix(title: str) -> tuple[str, int | None]:
    m = _SEASON_SUFFIX_RE.search(title or "")
    if not m:
        return (title or "").strip(), None
    return title[: m.start()].strip(), int(m.group(1))


def _query_variants(title: str) -> list[str]:
    cleaned = " ".join(unicodedata.normalize("NFKC", title or "").split())
    base, season = _parse_season_suffix(cleaned)
    if season == 1:
        season = None
    if not base:
        return []

    variants: list[str] = []

    def add(s: str) -> None:
        s = " ".join(s.split()).strip()
        if s and s not in variants:
            variants.append(s)

    folded = _fold(base)
    add(base)
    if folded and folded != base.casefold():
        # Title-ish form for the suggest endpoint
        add(" ".join(w[:1].upper() + w[1:] if w else w for w in folded.split()))
        add(folded)

    if season and season >= 2:
        add(f"{base} Season {season}")
        if folded:
            add(f"{folded} season {season}")

    no_punct = _NON_ALNUM_RE.sub(" ", base)
    add(no_punct)

    parts = base.split()
    if len(parts) >= 3:
        add(" ".join(parts[:-1]))

    if ":" in base:
        add(base.split(":", 1)[0].strip())

    return variants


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
        now = time.monotonic()
        for k, (exp, _) in list(_cache.items()):
            if exp <= now:
                _cache.pop(k, None)
        while len(_cache) >= _CACHE_MAX:
            _cache.pop(next(iter(_cache)), None)
    _cache[key] = (time.monotonic() + ttl, payload)


def _search_url(title: str) -> str:
    return f"{FIND_URL}?{urllib.parse.urlencode({'q': title, 's': 'tt'})}"


def _title_url(tt_id: str) -> str:
    tid = tt_id if tt_id.startswith("tt") else f"tt{tt_id}"
    return TITLE_URL.format(id=tid)


def _suggest(query: str) -> list[dict[str, Any]] | None:
    """Return suggestion hits, or None on transport error."""
    # Suggest endpoint is picky about path encoding; keep it simple.
    q = " ".join(query.split())
    if not q:
        return []
    path_q = urllib.parse.quote(q, safe="")
    url = SUGGEST_URL.format(query=path_q)
    req = urllib.request.Request(  # ruff: ignore[suspicious-url-open-usage]
        url,
        headers={
            "User-Agent": "konkikai/1.0 (imdb_resolve)",
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:  # ruff: ignore[suspicious-url-open-usage]
            payload = json.loads(resp.read().decode("utf-8"))
    except (
        urllib.error.URLError,
        urllib.error.HTTPError,
        TimeoutError,
        json.JSONDecodeError,
        OSError,
    ) as e:
        if logutil is not None:
            logutil.rate_limit.warning(
                "imdb-down",
                "IMDb suggest unreachable (%s) — falling back to search page",
                type(e).__name__,
                interval_s=120.0,
            )
        else:
            logger.warning("IMDb suggest failed for %r: %s", query, e)
        return None

    rows = payload.get("d") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        rid = row.get("id")
        if not isinstance(rid, str) or not rid.startswith("tt"):
            continue
        out.append(row)
    return out


def _pick(hits: list[dict[str, Any]], query: str) -> tuple[dict[str, Any], str] | None:
    if not hits:
        return None
    nq = _fold(query)
    if not nq:
        return None

    exact = [h for h in hits if _fold(str(h.get("l") or "")) == nq]
    if len(exact) == 1:
        return exact[0], "exact"
    if len(exact) > 1:
        # Prefer TV series for anime-style queries when several share the name
        tv = [h for h in exact if str(h.get("qid") or "") in {"tvSeries", "tvMiniSeries"}]
        if len(tv) == 1:
            return tv[0], "exact"
        return exact[0], "exact"

    # Unique containment
    contained: list[dict[str, Any]] = []
    for h in hits:
        fl = _fold(str(h.get("l") or ""))
        if fl and (nq == fl or nq in fl or fl in nq):
            contained.append(h)
    by_id = {h.get("id"): h for h in contained}
    if len(by_id) == 1:
        return next(iter(by_id.values())), "exact"

    if len(hits) == 1:
        return hits[0], "single"

    return None


def _success(hit: dict[str, Any], mode: str) -> dict[str, Any]:
    tid = str(hit.get("id"))
    return {
        "url": _title_url(tid),
        "mode": mode,
        "id": tid,
        "title": hit.get("l"),
    }


def _resolve(title: str) -> dict[str, Any]:
    cache_key = _fold(title) or title
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    variants = _query_variants(title)
    if not variants:
        result = {
            "url": _search_url(title),
            "mode": "search",
            "id": None,
            "title": None,
        }
        _cache_set(cache_key, result, TTL_SEARCH)
        return result

    transport_failed = False
    best_hits: list[dict[str, Any]] = []

    for q in variants:
        hits = _suggest(q)
        if hits is None:
            transport_failed = True
            continue
        if not hits:
            continue
        picked = _pick(hits, q) or _pick(hits, variants[0])
        if picked is not None:
            hit, mode = picked
            result = _success(hit, mode)
            _cache_set(cache_key, result, TTL_SUCCESS)
            return result
        if len(hits) > len(best_hits):
            best_hits = hits

    if best_hits:
        picked = _pick(best_hits, variants[0])
        if picked is not None:
            hit, mode = picked
            result = _success(hit, mode)
            _cache_set(cache_key, result, TTL_SUCCESS)
            return result

    search_q = variants[0]
    result = {
        "url": _search_url(search_q),
        "mode": "search",
        "id": None,
        "title": None,
    }
    _cache_set(cache_key, result, TTL_ERROR if transport_failed else TTL_SEARCH)
    return result


def register_imdb_resolve(app: Flask) -> None:
    @app.get("/api/imdb_resolve")
    def imdb_resolve():
        raw = (request.args.get("title") or "").strip()
        if not raw:
            return jsonify(
                {"error": "title required", "url": _search_url(""), "mode": "search"}
            ), 400
        if len(raw) > 200:
            return jsonify(
                {
                    "error": "title too long",
                    "url": _search_url(raw[:200]),
                    "mode": "search",
                }
            ), 400
        search = " ".join(raw.split())
        return jsonify(_resolve(search))

    @app.get("/api/imdb_redirect")
    def imdb_redirect():
        title = " ".join((request.args.get("title") or "").split())
        if not title:
            return jsonify({"error": "title required"}), 400
        return redirect(_resolve(title[:200])["url"], code=302)

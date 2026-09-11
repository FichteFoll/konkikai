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

Matching notes:
  - AniList's search is picky about diacritics (Nüwu fails, Nuwu works) and
    romaji vowel length (Chunibyo fails, Chuunibyou works).
  - We strip season suffixes (S1/S2), fold combining marks, and try a few
    query variants, then rank hits with the same folding rules.
"""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlencode

from flask import Flask, jsonify, request

logger = logging.getLogger(__name__)
try:
    from playerctl_web import logutil
except ImportError:  # pragma: no cover
    logutil = None  # type: ignore

ANILIST_GRAPHQL = "https://graphql.anilist.co"
SEARCH_PAGE = "https://anilist.co/search/anime"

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

_SEASON_SUFFIX_RE = re.compile(r"\s+S(\d+)\s*$", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^\w\s]", re.UNICODE)


def _fold(s: str) -> str:
    """casefold + strip diacritics + drop punctuation — for compare & alt search."""
    # NFKC first: fullwidth punctuation / compatibility chars → ASCII-ish
    s = unicodedata.normalize("NFKC", s or "")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.casefold()
    s = _NON_ALNUM_RE.sub(" ", s)
    return " ".join(s.split())


def _title_case_words(s: str) -> str:
    """Simple per-word capitalisation (AniList search prefers this over all-lower)."""
    return " ".join(w[:1].upper() + w[1:] if w else w for w in s.split())


def _parse_season_suffix(title: str) -> tuple[str, int | None]:
    """Return (title without trailing S#, season number or None)."""
    m = _SEASON_SUFFIX_RE.search(title or "")
    if not m:
        return (title or "").strip(), None
    return title[: m.start()].strip(), int(m.group(1))


def _strip_season_suffix(title: str) -> str:
    return _parse_season_suffix(title)[0]


def _season_phrases(n: int) -> list[str]:
    if n <= 1:
        return []
    if n == 2:
        ord_word = "2nd"
    elif n == 3:
        ord_word = "3rd"
    else:
        ord_word = f"{n}th"
    return [
        f"Season {n}",
        f"{ord_word} Season",
        f"S{n}",
    ]


def _titles_of(media: dict[str, Any]) -> list[str]:
    t = media.get("title") or {}
    out: list[str] = []
    for key in ("romaji", "english", "native", "userPreferred"):
        val = t.get(key)
        if isinstance(val, str) and val.strip():
            out.append(val.strip())
    return out


def _query_variants(title: str) -> list[str]:
    """Ordered unique search strings to try against AniList.

    Empirically (AniList GraphQL, 2026):
      - "Fangkai Nage Nüwu" → 0 hits (diacritic form)
      - "Fangkai Nage Nuwu" → id 137662 (diacritics stripped)
      - "Fangkai Nage" → same id (prefix)
      - "Steins;Gate" works; "Steins Gate" also works
      - "Chunibyo" works via fuzzy; "Chuunibyou …" is exact romaji
    """
    cleaned = " ".join(unicodedata.normalize("NFKC", title or "").split())
    # Visual "S1" is noise for lookup — treat like no season marker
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
    folded_tc = _title_case_words(folded) if folded else ""

    # Prefer season-qualified queries first when S2+
    if season and season >= 2:
        for phrase in _season_phrases(season):
            add(f"{base} {phrase}")
            if folded_tc:
                add(f"{folded_tc} {phrase}")
            nb = re.sub(r"^[\[\(\（]+|[\]\)\）]+$", "", base).strip()
            if nb != base:
                add(f"{nb} {phrase}")

    # Diacritic-stripped Title Case FIRST — AniList search returns 0 for many
    # umlaut/tonal forms (Nüwu) but finds the entry under Nuwu.
    if folded_tc and folded_tc != base:
        add(folded_tc)
    if folded and folded != folded_tc:
        add(folded)

    add(base)

    # Drop surrounding [brackets] / （） often present in fansub titles
    no_brackets = re.sub(r"^[\[\(\（]+|[\]\)\）]+$", "", base).strip()
    add(no_brackets)
    if no_brackets != base:
        fb = _fold(no_brackets)
        if fb:
            add(_title_case_words(fb))

    # Without punctuation (Steins;Gate → Steins Gate, Fate/stay → Fate stay)
    no_punct = _NON_ALNUM_RE.sub(" ", base)
    add(no_punct)
    fp = _fold(no_punct)
    if fp:
        add(_title_case_words(fp))
        add(fp)

    if season and season >= 2 and folded:
        for phrase in _season_phrases(season):
            add(f"{folded} {_fold(phrase)}")

    # Shorter prefix (drop last token) — rescues titles where the last word
    # is a rare romanisation AniList doesn't index (Nüwu → try "Fangkai Nage").
    parts = base.split()
    if len(parts) >= 3:
        prefix = " ".join(parts[:-1])
        add(prefix)
        fp = _fold(prefix)
        if fp:
            add(_title_case_words(fp))

    # English-style colon/subtitles: "Foo: Bar" → also try "Foo"
    if ":" in base:
        head = base.split(":", 1)[0].strip()
        if head:
            add(head)
            fh = _fold(head)
            if fh:
                add(_title_case_words(fh))

    return variants


def _exact_fold_matches(media_list: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    nq = _fold(query)
    if not nq:
        return []
    hits: list[dict[str, Any]] = []
    for m in media_list:
        for title in _titles_of(m):
            if _fold(title) == nq:
                hits.append(m)
                break
    return hits


def _unique_containment_match(
    media_list: list[dict[str, Any]], query: str
) -> dict[str, Any] | None:
    """If exactly one media has a title that contains / is contained by the folded query."""
    nq = _fold(query)
    if not nq or len(nq) < 3:
        return None
    hits: list[dict[str, Any]] = []
    for m in media_list:
        for title in _titles_of(m):
            ft = _fold(title)
            if not ft:
                continue
            if nq == ft or nq in ft or ft in nq:
                hits.append(m)
                break
    # Deduplicate by id
    by_id: dict[Any, dict[str, Any]] = {}
    for m in hits:
        by_id[m.get("id")] = m
    if len(by_id) == 1:
        return next(iter(by_id.values()))
    return None


def _token_subset_match(
    media_list: list[dict[str, Any]], query: str
) -> dict[str, Any] | None:
    """Prefer media whose folded title tokens are a superset of the query tokens."""
    qtokens = set(_fold(query).split())
    if len(qtokens) < 2:
        return None
    hits: list[dict[str, Any]] = []
    for m in media_list:
        for title in _titles_of(m):
            ttokens = set(_fold(title).split())
            if qtokens <= ttokens:
                hits.append(m)
                break
    by_id: dict[Any, dict[str, Any]] = {m.get("id"): m for m in hits}
    if len(by_id) == 1:
        return next(iter(by_id.values()))
    return None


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


def _success_result(media: dict[str, Any], mode: str) -> dict[str, Any]:
    preferred = (_titles_of(media) or [None])[0]
    return {
        "url": _entry_url(media),
        "mode": mode,
        "id": media.get("id"),
        "title": preferred,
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
        now = time.monotonic()
        for k, (exp, _) in list(_cache.items()):
            if exp <= now:
                _cache.pop(k, None)
        while len(_cache) >= _CACHE_MAX:
            _cache.pop(next(iter(_cache)), None)
    _cache[key] = (time.monotonic() + ttl, payload)


def _graphql_search(search: str) -> list[dict[str, Any]] | None:
    """Return media list, or None on transport / GraphQL error."""
    body = json.dumps({"query": QUERY, "variables": {"search": search}}).encode("utf-8")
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
    except (
        urllib.error.URLError,
        urllib.error.HTTPError,
        TimeoutError,
        json.JSONDecodeError,
        OSError,
    ) as e:
        detail = type(e).__name__
        if isinstance(e, urllib.error.HTTPError):
            reason = getattr(e, "reason", None) or ""
            detail = f"HTTP {e.code} {reason}".strip()
            try:
                body = e.read().decode("utf-8", "replace").strip()
                if body:
                    detail = f"{detail}: {body[:180]}"
            except Exception:
                pass
        elif isinstance(e, urllib.error.URLError):
            detail = f"URLError: {e.reason!r}"
        elif str(e):
            detail = f"{type(e).__name__}: {e}"
        if logutil is not None:
            logutil.rate_limit.warning(
                "anilist-down",
                "AniList API unreachable (%s) — will fall back to search page",
                detail,
                interval_s=120.0,
            )
        else:
            logger.warning("AniList resolve failed for %r: %s", search, detail)
        return None

    if payload.get("errors"):
        if logutil is not None:
            logutil.rate_limit.warning(
                "anilist-graphql",
                "AniList GraphQL errors — falling back to search page: %s",
                payload["errors"],
                interval_s=120.0,
            )
        else:
            logger.warning("AniList GraphQL errors for %r: %s", search, payload["errors"])
        return None

    media_list = (((payload.get("data") or {}).get("Page") or {}).get("media") or [])
    return [m for m in media_list if isinstance(m, dict) and m.get("id")]


def _season_hint_from_query(query: str) -> int | None:
    _, season = _parse_season_suffix(query)
    if season is not None:
        return season
    # Also detect "2nd Season" / "Season 2" style queries
    fl = _fold(query)
    m = re.search(r"\b(\d+)(?:st|nd|rd|th)?\s+season\b", fl)
    if m:
        return int(m.group(1))
    m = re.search(r"\bseason\s+(\d+)\b", fl)
    if m:
        return int(m.group(1))
    return None


def _media_season_hint(media: dict[str, Any]) -> int | None:
    """Best-effort season number from AniList titles (1 if no season marker)."""
    for title in _titles_of(media):
        fl = _fold(title)
        m = re.search(r"\b(\d+)(?:st|nd|rd|th)?\s+season\b", fl)
        if m:
            return int(m.group(1))
        m = re.search(r"\bseason\s+(\d+)\b", fl)
        if m:
            return int(m.group(1))
        m = re.search(r"\bs(\d+)\b", fl)
        if m:
            return int(m.group(1))
    return 1  # no marker → treat as season 1 / base entry


def _pick_media(media_list: list[dict[str, Any]], query: str) -> tuple[dict[str, Any], str] | None:
    """Choose a single best media entry, or None if still ambiguous."""
    if not media_list:
        return None

    want_season = _season_hint_from_query(query)

    def season_filter(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if want_season is None:
            return cands
        matched = [m for m in cands if _media_season_hint(m) == want_season]
        return matched or cands

    if len(media_list) == 1:
        return media_list[0], "single"

    exact = season_filter(_exact_fold_matches(media_list, query))
    if len(exact) == 1:
        return exact[0], "exact"
    if len(exact) > 1:
        return exact[0], "exact"

    # When the query asks for S2+, prefer titles that carry that season marker
    if want_season is not None and want_season >= 2:
        seasonal = [
            m
            for m in media_list
            if _media_season_hint(m) == want_season
        ]
        if len(seasonal) == 1:
            return seasonal[0], "exact"
        if len(seasonal) > 1:
            contained = _unique_containment_match(seasonal, _strip_season_suffix(query))
            if contained is not None:
                return contained, "exact"
            return seasonal[0], "exact"

    contained = _unique_containment_match(media_list, query)
    if contained is not None:
        return contained, "exact"

    tokens = _token_subset_match(media_list, query)
    if tokens is not None:
        return tokens, "exact"

    # Short / fuzzy queries (Chunibyo, Re:Zero): AniList SEARCH_MATCH ranks the
    # primary series first, but many sequels also contain the same tokens so
    # unique-containment fails. Prefer the top hit when the query has no S2+
    # marker and the top title is a base (season-1) entry whose fold contains
    # every query token as a substring of some title token (chuunibyou≈chunibyo).
    if want_season is None or want_season <= 1:
        top = media_list[0]
        if _media_season_hint(top) == 1 and _fuzzy_token_cover(top, query):
            return top, "exact"

    return None


def _fuzzy_token_cover(media: dict[str, Any], query: str) -> bool:
    """True if every query token is a substring of some title token (or vice versa)."""
    qtokens = [t for t in _fold(query).split() if len(t) >= 2]
    if not qtokens:
        return False
    for title in _titles_of(media):
        ttokens = _fold(title).split()
        if not ttokens:
            continue
        ok = True
        for qt in qtokens:
            if not any(qt in tt or tt in qt for tt in ttokens):
                ok = False
                break
        if ok:
            return True
    return False


def _resolve(title: str) -> dict[str, Any]:
    # Cache under folded key so "Nüwu" / "Nuwu" / "S1" share one entry
    cache_key = _fold(title) or title
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    variants = _query_variants(title)
    if not variants:
        result = _search_result(title)
        _cache_set(cache_key, result, TTL_SEARCH)
        return result

    transport_failed = False
    best_list: list[dict[str, Any]] = []
    best_query = variants[0]

    for q in variants:
        media_list = _graphql_search(q)
        if media_list is None:
            transport_failed = True
            continue
        if not media_list:
            continue

        picked = _pick_media(media_list, q)
        if picked is not None:
            media, mode = picked
            # Also accept pick against the original cleaned title
            result = _success_result(media, mode)
            _cache_set(cache_key, result, TTL_SUCCESS)
            return result

        # Keep the richest candidate list for a final pass with the original title
        if len(media_list) > len(best_list):
            best_list = media_list
            best_query = q

        # Final attempt: pick using the display title against this result set
        picked = _pick_media(media_list, variants[0])
        if picked is not None:
            media, mode = picked
            result = _success_result(media, mode)
            _cache_set(cache_key, result, TTL_SUCCESS)
            return result

    if best_list:
        picked = _pick_media(best_list, variants[0]) or _pick_media(best_list, best_query)
        if picked is not None:
            media, mode = picked
            result = _success_result(media, mode)
            _cache_set(cache_key, result, TTL_SUCCESS)
            return result

    # Prefer a search URL AniList's web UI can actually find (folded > raw umlauts)
    search_q = variants[0]
    for cand in variants:
        # Prefer a diacritic-free candidate for the fallback link
        if cand == _fold(cand) or _fold(cand) == cand.casefold():
            # title-case folded is usually best for the web search box
            if cand[:1].isupper() or " " in cand:
                search_q = cand
                break
    else:
        # Fall back to title-cased fold of the base
        folded = _fold(variants[0])
        search_q = _title_case_words(folded) if folded else variants[0]
    result = _search_result(search_q)
    if transport_failed:
        if logutil is not None:
            logutil.rate_limit.info(
                f"anilist-fallback:{search_q[:40]}",
                "AniList down/empty — search page for %r",
                search_q,
                interval_s=60.0,
            )
        else:
            logger.info("AniList fallback search page for %r", search_q)
    _cache_set(cache_key, result, TTL_ERROR if transport_failed else TTL_SEARCH)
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

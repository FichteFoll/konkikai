"""
On-demand AniList title → URL resolve for konkikai.

    from anilist_resolve import register_anilist_resolve
    register_anilist_resolve(app)

GET /api/anilist_resolve?source=<playlist source>
  → the series match of `targets.match_source`: {
      "url": "https://anilist.co/anime/… | https://anilist.co/search/anime?search=…" | null,
      "mode": "single" | "exact" | "search" | "manual" | "unmatched"
            | "catalog_key" | "catalog_map" | "catalog_fuzz"
            | "rate_limited" | "unavailable",
      "id": <int|null>,
      "title": <matched title|null>,
      "coverImage": <url|null>
    }

Returns a usable url except for unmatched sources
(yt-dlp URLs and names without a series title).
If GraphQL is down or ambiguous → search page.
Public GraphQL only (no OAuth).

Matching notes:
  - AniList's search is picky about diacritics (Nüwu fails, Nuwu works) and
    romaji vowel length (Chunibyo fails, Chuunibyou works).
  - We strip season suffixes (S1/S2), fold combining marks, and try a few
    query variants, then rank hits with the same folding rules.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import logging
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from flask import Flask, jsonify, request

from konkikai import http_keepalive
from konkikai.anilist import catalog as anilist_catalog
from konkikai.anilist import overrides as anilist_overrides
from konkikai.media import library, name_rules, parse
from konkikai.web.request_body import json_object

logger = logging.getLogger(__name__)
try:
    from konkikai import logutil
except ImportError:  # pragma: no cover
    logutil = None  # type: ignore[assignment]

ANILIST_GRAPHQL = "https://graphql.anilist.co"
SEARCH_PAGE = "https://anilist.co/search/anime"

TTL_SUCCESS = 6 * 60 * 60  # 6h for single/exact
TTL_SEARCH = 30 * 60  # 30m in memory; the catalog keeps misses for a day
TTL_ERROR = 45  # seconds — API down / timeout

QUERY = """
query ($search: String!) {
  Page(page: 1, perPage: 8) {
    media(search: $search, type: ANIME, sort: SEARCH_MATCH) {
      id
      siteUrl
      coverImage {
        medium
        large
      }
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

# Global AniList rate limiter (shared by resolve + sync).
#
# A token bucket lets short bursts through (a playlist's batch lookup) while
# holding the long-run rate to AniList's advertised `X-RateLimit-Limit`.
# Each response's `X-RateLimit-Remaining` clamps the bucket, since AniList
# counts every request from this host, not just ours. A 429 (or an exhausted
# remaining count) pauses all callers until `Retry-After`/`X-RateLimit-Reset`.
_rate_lock = threading.Lock()
_RATE_DEFAULT_LIMIT = 30  # per minute; AniList's degraded limit (normally 90)
_RATE_BURST = 10
_RATE_DEFAULT_BACKOFF = 60.0
_RATE_DEFAULT_MAX_WAIT = 10.0
_rate_per_s = _RATE_DEFAULT_LIMIT / 60.0
_rate_tokens = float(_RATE_BURST)
_rate_refilled_at = time.monotonic()
_rate_limited_until = 0.0  # monotonic deadline set by the server


def rate_limited_remaining() -> float:
    """Seconds until AniList calls are allowed again (0 if ready)."""
    with _rate_lock:
        return max(0.0, _rate_limited_until - time.monotonic())


def is_rate_limited() -> bool:
    return rate_limited_remaining() > 0


def _refill(now: float) -> None:
    """Add tokens for the time since the last refill, never during a cooldown."""
    global _rate_tokens, _rate_refilled_at
    start = max(_rate_refilled_at, _rate_limited_until)
    if now <= start:
        return
    _rate_tokens = min(float(_RATE_BURST), _rate_tokens + (now - start) * _rate_per_s)
    _rate_refilled_at = now


def _turn_wait(now: float) -> float:
    cooldown = max(0.0, _rate_limited_until - now)
    deficit = max(0.0, 1.0 - _rate_tokens)
    return cooldown + deficit / _rate_per_s


def next_turn_in() -> float:
    """Seconds until a request would be let through without waiting."""
    with _rate_lock:
        now = time.monotonic()
        _refill(now)
        return _turn_wait(now)


def _note_rate_limit(retry_after: float | None = None) -> None:
    global _rate_limited_until, _rate_tokens
    wait = float(retry_after) if retry_after and retry_after > 0 else _RATE_DEFAULT_BACKOFF
    wait = max(15.0, min(wait, 15 * 60.0))
    with _rate_lock:
        _rate_limited_until = max(_rate_limited_until, time.monotonic() + wait)
        _rate_tokens = min(_rate_tokens, 0.0)
    logger.warning("AniList rate limited — pausing requests for %.0fs", wait)


def _header_float(headers: Any, name: str) -> float | None:
    try:
        raw = headers.get(name) if headers else None
        return float(raw) if raw is not None else None
    except TypeError, ValueError:
        return None


def _retry_after(headers: Any) -> float | None:
    """Seconds to wait from a 429's `Retry-After` or `X-RateLimit-Reset` (epoch)."""
    retry_after = _header_float(headers, "Retry-After")
    if retry_after is not None:
        return retry_after
    reset = _header_float(headers, "X-RateLimit-Reset")
    return reset - time.time() if reset is not None else None


def _note_rate_headers(headers: Any) -> None:
    """Follow the server's own count from a successful response."""
    global _rate_per_s, _rate_tokens, _rate_limited_until
    limit = _header_float(headers, "X-RateLimit-Limit")
    remaining = _header_float(headers, "X-RateLimit-Remaining")
    with _rate_lock:
        if limit is not None and limit > 0:
            _rate_per_s = limit / 60.0
        if remaining is None:
            return
        _rate_tokens = min(_rate_tokens, remaining)
        if remaining <= 0:
            wait = _retry_after(headers) or 1.0 / _rate_per_s
            _rate_limited_until = max(_rate_limited_until, time.monotonic() + wait)


def _wait_turn(max_wait: float = _RATE_DEFAULT_MAX_WAIT) -> bool:
    """Take a request slot, sleeping up to `max_wait`; False if none is free in time.

    The slot is reserved before sleeping (tokens may go negative), so
    concurrent callers queue up behind each other instead of all waking at once.
    """
    global _rate_tokens
    with _rate_lock:
        now = time.monotonic()
        _refill(now)
        wait = _turn_wait(now)
        if wait > max_wait:
            return False
        _rate_tokens -= 1.0
    if wait > 0:
        time.sleep(wait)
    return True


_SEASON_SUFFIX_RE = re.compile(r"\s+S(\d+)\s*$", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^\w\s]", re.UNICODE)


def _fold(s: str) -> str:
    """casefold + strip diacritics + drop punctuation — for compare & alt search."""
    # Visual colon lookalikes (e.g. ᎓ in Re᎓Creators)
    s = (s or "").translate(
        str.maketrans(
            {
                "Ꮣ": ":",
                "：": ":",
                "∶": ":",
                "ː": ":",
            }
        )
    )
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

    split = anilist_catalog.split_joined_words(base)
    if split != base:
        split_variant = f"{split} Season {season}" if season and season >= 2 else split
        if split_variant not in variants:
            variants.insert(1, split_variant)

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


def _token_subset_match(media_list: list[dict[str, Any]], query: str) -> dict[str, Any] | None:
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
    cover = None
    img = media.get("coverImage") if isinstance(media.get("coverImage"), dict) else {}
    for k in ("large", "medium"):
        v = img.get(k)
        if isinstance(v, str) and v.startswith("http"):
            cover = v
            break
    return {
        "url": _entry_url(media),
        "mode": mode,
        "id": media.get("id"),
        "title": preferred,
        "coverImage": cover,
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
    """Return media list, or None on transport / GraphQL / rate-limit error.

    None means "unknown — do not cache as a permanent miss".
    """
    if not _wait_turn():
        return None

    body = json.dumps({"query": QUERY, "variables": {"search": search}}).encode("utf-8")
    req = urllib.request.Request(
        ANILIST_GRAPHQL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "konkikai/1.0 (anilist_resolve)",
        },
        method="POST",
    )
    try:
        with http_keepalive.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            _note_rate_headers(resp.headers)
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
            retry_after = _retry_after(e.headers)
            try:
                err_body = e.read().decode("utf-8", "replace").strip()
                if err_body:
                    detail = f"{detail}: {err_body[:180]}"
            except Exception:
                pass
            if e.code == 429:
                _note_rate_limit(retry_after)
                return None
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
                logger=logger,
            )
        else:
            logger.warning("AniList resolve failed for %r: %s", search, detail)
        return None

    if payload.get("errors"):
        errs = payload["errors"]
        msg = str(errs)
        if "Too Many Requests" in msg or any(
            isinstance(e, dict) and e.get("status") == 429 for e in errs
        ):
            _note_rate_limit(None)
            return None
        if logutil is not None:
            logutil.rate_limit.warning(
                "anilist-graphql",
                "AniList GraphQL errors — falling back to search page: %s",
                errs,
                interval_s=120.0,
                logger=logger,
            )
        else:
            logger.warning("AniList GraphQL errors for %r: %s", search, errs)
        return None

    media_list = ((payload.get("data") or {}).get("Page") or {}).get("media") or []
    return [m for m in media_list if isinstance(m, dict) and m.get("id")]


def _graphql_search_batch(
    searches: list[str], *, per_page: int = 5, max_wait: float = _RATE_DEFAULT_MAX_WAIT
) -> dict[str, list[dict[str, Any]] | None]:
    """Resolve many search strings in one GraphQL request (aliased Page blocks).

    Returns map search → media list (or None on hard failure for that slot).
    AniList counts this as a single request toward rate limits.
    """
    uniq: list[str] = []
    seen: set[str] = set()
    for s in searches:
        s = (s or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        uniq.append(s)
    if not uniq:
        return {}

    max_n = 5
    out: dict[str, list[dict[str, Any]] | None] = {}
    media_lines = [
        "      id",
        "      siteUrl",
        "      coverImage { medium large }",
        "      title { romaji english native userPreferred }",
    ]
    media_sel = "\n".join(media_lines)

    for offset in range(0, len(uniq), max_n):
        chunk = uniq[offset : offset + max_n]
        # Per chunk: a 429 on an earlier chunk must stop the remaining ones.
        if not _wait_turn(max_wait):
            for s in uniq[offset:]:
                out[s] = None
            break
        variables: dict[str, Any] = {}
        alias_blocks: list[str] = []
        for i, s in enumerate(chunk):
            variables[f"s{i}"] = s
            alias_blocks.append(
                "\n".join(
                    [
                        f"  m{i}: Page(page: 1, perPage: {int(per_page)}) {{",
                        f"    media(search: $s{i}, type: ANIME, sort: SEARCH_MATCH) {{",
                        media_sel,
                        "    }",
                        "  }",
                    ]
                )
            )
        var_defs = ", ".join(f"$s{i}: String!" for i in range(len(chunk)))
        aliases = "\n".join(alias_blocks)
        query = f"query ({var_defs}) {{\n{aliases}\n}}"
        body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
        req = urllib.request.Request(
            ANILIST_GRAPHQL,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "konkikai/1.0 (anilist_resolve)",
            },
            method="POST",
        )
        try:
            with http_keepalive.urlopen(req, timeout=20) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                _note_rate_headers(resp.headers)
        except (
            urllib.error.URLError,
            urllib.error.HTTPError,
            TimeoutError,
            json.JSONDecodeError,
            OSError,
        ) as e:
            detail = str(e)
            err_body = ""
            if isinstance(e, urllib.error.HTTPError):
                with contextlib.suppress(Exception):
                    err_body = e.read().decode("utf-8", "replace")[:300]
                if e.code == 429:
                    _note_rate_limit(_retry_after(e.headers))
                else:
                    logger.warning(
                        "AniList batch search failed for %s: %s %s",
                        chunk[:5],
                        detail,
                        err_body,
                    )
            else:
                logger.warning("AniList batch search failed for %s: %s", chunk[:5], detail)
            for s in chunk:
                out[s] = None
            continue

        if payload.get("errors"):
            errs = payload["errors"]
            msg = str(errs)
            if "Too Many Requests" in msg or any(
                isinstance(er, dict) and er.get("status") == 429 for er in errs
            ):
                _note_rate_limit(None)
            else:
                logger.warning(
                    "AniList batch GraphQL errors for %s: %s",
                    chunk[:5],
                    errs,
                )
        data = payload.get("data") or {}
        for i, s in enumerate(chunk):
            block = data.get(f"m{i}")
            if not isinstance(block, dict):
                # Failed alias (errors with no data): unknown, not "no match"
                out[s] = None
                continue
            media_list = block.get("media") or []
            out[s] = [m for m in media_list if isinstance(m, dict) and m.get("id")]
    return out


# A batch lookup answers within this many seconds of waiting for AniList;
# titles still unasked are deferred for the caller to retry.
RESOLVE_MANY_BUDGET_S = 2.0

# Cache key -> event set once the call that claimed the key is done with it.
# Overlapping playlist lookups (several tabs, quick edits) must not ask
# AniList twice for one title; later callers wait for the first instead.
_inflight_lock = threading.Lock()
_inflight: dict[str, threading.Event] = {}


def resolve_many(titles: list[str]) -> dict[str, dict[str, Any]]:
    """Resolve many titles with shared cache + batched GraphQL for misses.

    Like `_resolve`, every query variant of a title gets a chance before it
    counts as a miss: each round batches the next variant of all titles
    still unmatched. Titles AniList could not be asked about (rate limit,
    transport error) come back deferred, without being cached.
    """
    results: dict[str, dict[str, Any]] = {}
    variants_by_title: dict[str, list[str]] = {}
    claimed: list[str] = []
    waiting: dict[str, threading.Event] = {}
    try:
        for title in titles:
            title = (title or "").strip()
            if not title or title in results or title in variants_by_title or title in waiting:
                continue
            key = _fold(title) or title
            known = _known_result(title, key)
            if known is not None:
                results[title] = known
                continue
            if is_rate_limited():
                results[title] = _deferred_result(title)
                continue
            with _inflight_lock:
                owner = _inflight.get(key)
                if owner is None:
                    _inflight[key] = threading.Event()
                    claimed.append(key)
            if owner is not None:
                waiting[title] = owner
                continue
            # A previous owner may have cached the answer and released the key
            # between the lookup above and the claim.
            known = _known_result(title, key)
            if known is not None:
                results[title] = known
                _release_claims([claimed.pop()])
                continue
            variants_by_title[title] = _query_variants(title) or [title]

        deadline = time.monotonic() + RESOLVE_MANY_BUDGET_S
        changed = _resolve_rounds(variants_by_title, results, deadline)
    finally:
        _release_claims(claimed)

    for title, event in waiting.items():
        event.wait(max(0.0, deadline - time.monotonic()))
        results[title] = _known_result(title, _fold(title) or title) or _deferred_result(title)

    if changed:
        anilist_catalog.persist()
    return results


def _release_claims(keys: list[str]) -> None:
    with _inflight_lock:
        for key in keys:
            _inflight.pop(key).set()


def _resolve_rounds(
    variants_by_title: dict[str, list[str]], results: dict[str, dict[str, Any]], deadline: float
) -> bool:
    """Batch the next query variant of every unmatched title per round; True if anything was cached."""
    changed = False
    for round_no in itertools.count():
        if not variants_by_title:
            break
        query_by_title: dict[str, str] = {}
        for title, variants in list(variants_by_title.items()):
            if round_no < len(variants):
                query_by_title[title] = variants[round_no]
                continue
            del variants_by_title[title]
            result = _search_result(_miss_search_query(variants))
            results[title] = _remember_miss(title, _fold(title) or title, result, save=False)
            changed = True
        if not query_by_title:
            break

        batch = _graphql_search_batch(
            list(dict.fromkeys(query_by_title.values())),
            max_wait=max(0.0, deadline - time.monotonic()),
        )
        for title, query in query_by_title.items():
            media_list = batch.get(query)
            if media_list is None:
                del variants_by_title[title]
                results[title] = _deferred_result(title)
                continue
            picked = _pick_media(media_list, query, title=title, searched=query) or _pick_media(
                media_list, variants_by_title[title][0], title=title, searched=query
            )
            if picked is None:
                continue
            del variants_by_title[title]
            results[title] = _remember_match(title, _fold(title) or title, *picked, save=False)
            changed = True
    return changed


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


def _media_names(media: dict[str, Any]) -> list[str]:
    synonyms = [s for s in media.get("synonyms") or [] if isinstance(s, str)]
    return _titles_of(media) + synonyms


def _key_match(
    media_list: list[dict[str, Any]], want: anilist_catalog.TitleKey
) -> dict[str, Any] | None:
    """The first media with a title or synonym whose key matches `want`."""
    for media in media_list:
        keys = (anilist_catalog.title_key(n) for n in _media_names(media))
        if any(anilist_catalog.key_matches(want, k) for k in keys):
            return media
    return None


def _pick_media(
    media_list: list[dict[str, Any]],
    query: str,
    title: str | None = None,
    searched: str | None = None,
) -> tuple[dict[str, Any], str] | None:
    """Choose a single best media entry, or None if still ambiguous.

    `title` is the title being resolved and `searched` the query variant
    whose AniList answer `media_list` is; `query` is what to rank against.
    """
    if not media_list:
        return None

    # File names carry release tags that keep their key from ever matching,
    # and their season-less variants would trip the guard below every time.
    if not (title and _MEDIA_EXTENSION_RE.search(title.strip())):
        want = anilist_catalog.title_key(title or query)
        keyed = _key_match(media_list, want)
        if keyed is not None:
            return keyed, "exact"
        # A season-less search may answer only other seasons, or another
        # series' season N, which the season-marker step below would accept.
        # The guard keys on `searched`, not `query`: the fallback picks rank
        # against `variants[0]`, which carries the season the search lacked.
        if want.season >= 2 and _season_hint_from_query(searched or query) is None:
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
        seasonal = [m for m in media_list if _media_season_hint(m) == want_season]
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


def _catalog_lookup(title: str) -> dict[str, Any] | None:
    try:
        local = anilist_catalog.try_match(title)
    except Exception as e:
        logger.warning("catalog match failed: %s", e)
        return None
    if not local or not isinstance(local.get("id"), int):
        return None
    return local


def _catalog_match(title: str, cache_key: str) -> dict[str, Any] | None:
    """Confident local catalog / title_map (rapidfuzz) match, cached like a GraphQL success.

    Every lookup path consults it first, so colors, links and progress agree
    on the id for a title.
    """
    local = _catalog_lookup(title)
    if local is None or anilist_catalog.is_weak_match(local):
        return None
    _cache_set(cache_key, local, TTL_SUCCESS)
    return local


def _weak_catalog_match(title: str) -> dict[str, Any] | None:
    """The catalog's guess for a title AniList's search could not settle."""
    local = _catalog_lookup(title)
    if local is None or not anilist_catalog.is_weak_match(local):
        return None
    return local


# A title ending in one of these is a file name: `overrides.series_key` returns
# a playlist source unchanged when aniparse finds no series title in it.
_MEDIA_EXTENSIONS = ("mkv", "mp4", "avi", "webm", "mov", "m4v", "ts", "m2ts", "wmv", "flv")
_MEDIA_EXTENSION_RE = re.compile(rf"\.(?:{'|'.join(_MEDIA_EXTENSIONS)})$", re.IGNORECASE)


def _known_result(title: str, cache_key: str) -> dict[str, Any] | None:
    """Answer from a manual mapping, memory, the catalog, or a remembered miss, without AniList."""
    # The title as given: reducing it to its series would cut `Steins;Gate 0`
    # down to `Steins;Gate`. `targets` already keys playlist sources by series.
    manual = anilist_overrides.get_override(title)
    if manual is not None:
        return manual
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    local = _catalog_match(title, cache_key)
    if local is not None:
        return local
    url = anilist_catalog.known_miss(title)
    if url is None:
        return None
    result = _weak_catalog_match(title) or {**_search_result(title), "url": url}
    _cache_set(cache_key, result, TTL_SEARCH)
    return result


def _remember_miss(
    title: str, cache_key: str, result: dict[str, Any], *, save: bool = True
) -> dict[str, Any]:
    """Remember that AniList has no unique match; the answer is the catalog's guess, if any."""
    anilist_catalog.remember_misses({title: result["url"]}, save=save)
    answer = _weak_catalog_match(title) or result
    _cache_set(cache_key, answer, TTL_SEARCH)
    return answer


def _remember_match(
    title: str, cache_key: str, media: dict[str, Any], mode: str, *, save: bool = True
) -> dict[str, Any]:
    result = _success_result(media, mode)
    with contextlib.suppress(Exception):
        anilist_catalog.remember_media(media, query=title, score=100.0, save=save)
    _cache_set(cache_key, result, TTL_SUCCESS)
    return result


def _miss_search_query(variants: list[str]) -> str:
    """Pick the search-page query AniList's web UI can actually find (folded > raw umlauts)."""
    for cand in variants:
        # Prefer a diacritic-free candidate; title case suits the web search box
        if cand == _fold(cand) or _fold(cand) == cand.casefold():
            if cand[:1].isupper() or " " in cand:
                return cand
    folded = _fold(variants[0])
    return _title_case_words(folded) if folded else variants[0]


def _deferred_result(title: str) -> dict[str, Any]:
    """The catalog's guess or a placeholder for a title AniList could not be asked about yet.

    Never cached, so the next lookup asks AniList.
    """
    weak = _weak_catalog_match(title)
    if weak is not None:
        return weak
    limited = is_rate_limited()
    return {
        "url": _search_url(title),
        "mode": "rate_limited" if limited else "unavailable",
        "id": None,
        "title": None,
        "coverImage": None,
        "rateLimited": limited,
        "rateLimitedFor": round(max(rate_limited_remaining(), next_turn_in()), 1),
    }


def forget_misses() -> int:
    """Let every title without a match ask AniList again; returns the number dropped."""
    _cache.clear()
    return anilist_catalog.forget_misses()


def _resolve(title: str) -> dict[str, Any]:
    # Cache under folded key so "Nüwu" / "Nuwu" / "S1" share one entry
    cache_key = _fold(title) or title
    known = _known_result(title, cache_key)
    if known is not None:
        return known

    if is_rate_limited():
        return _weak_catalog_match(title) or {
            "url": _search_url(title),
            "mode": "rate_limited",
            "id": None,
            "title": None,
            "rateLimited": True,
            "rateLimitedFor": round(rate_limited_remaining(), 1),
        }

    variants = _query_variants(title)
    if not variants:
        return _remember_miss(title, cache_key, _search_result(title))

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

        picked = _pick_media(media_list, q, title=title, searched=q)
        if picked is not None:
            return _remember_match(title, cache_key, *picked)

        # Keep the richest candidate list for a final pass with the original title
        if len(media_list) > len(best_list):
            best_list = media_list
            best_query = q

        # Final attempt: pick using the display title against this result set
        picked = _pick_media(media_list, variants[0], title=title, searched=q)
        if picked is not None:
            return _remember_match(title, cache_key, *picked)

    if best_list:
        picked = _pick_media(
            best_list, variants[0], title=title, searched=best_query
        ) or _pick_media(best_list, best_query, title=title, searched=best_query)
        if picked is not None:
            return _remember_match(title, cache_key, *picked)

    search_q = _miss_search_query(variants)
    result = _search_result(search_q)
    if transport_failed:
        if logutil is not None:
            logutil.rate_limit.info(
                f"anilist-fallback:{search_q[:40]}",
                "AniList down/empty — search page for %r",
                search_q,
                interval_s=60.0,
                logger=logger,
            )
        else:
            logger.info("AniList fallback search page for %r", search_q)
    if transport_failed or is_rate_limited():
        # Do NOT cache rate-limit / transport failures as "no match".
        return _weak_catalog_match(title) or {
            "url": result.get("url") or _search_url(title),
            "mode": "rate_limited" if is_rate_limited() else "unavailable",
            "id": None,
            "title": None,
            "rateLimited": is_rate_limited(),
            "rateLimitedFor": round(rate_limited_remaining(), 1),
        }
    return _remember_miss(title, cache_key, result)


PROGRESS_QUERY = """
query ($userName: String!, $mediaId: Int!) {
  MediaList(userName: $userName, mediaId: $mediaId) {
    progress
    status
  }
  Media(id: $mediaId) {
    id
    episodes
    title {
      romaji
      english
      native
      userPreferred
    }
    synonyms
  }
}
""".strip()

MEDIA_EPISODES_QUERY = """
query ($mediaId: Int!) {
  Media(id: $mediaId) {
    id
    episodes
    title {
      romaji
      english
      native
      userPreferred
    }
    synonyms
  }
}
""".strip()


def _graphql(query: str, variables: dict[str, Any]) -> dict[str, Any] | None:
    if not _wait_turn():
        return None
    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        ANILIST_GRAPHQL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "konkikai/1.0 (anilist_resolve)",
        },
        method="POST",
    )
    try:
        with http_keepalive.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            _note_rate_headers(resp.headers)
    except (
        urllib.error.URLError,
        urllib.error.HTTPError,
        TimeoutError,
        json.JSONDecodeError,
        OSError,
    ) as e:
        if isinstance(e, urllib.error.HTTPError) and e.code == 429:
            _note_rate_limit(_retry_after(e.headers))
            return None
        if logutil is not None:
            logutil.rate_limit.warning(
                "anilist-down",
                "AniList API unreachable (%s)",
                type(e).__name__,
                interval_s=120.0,
                logger=logger,
            )
        return None
    if payload.get("errors"):
        errs = payload["errors"]
        msg = str(errs)
        if "Too Many Requests" in msg or any(
            isinstance(e, dict) and e.get("status") == 429 for e in errs
        ):
            _note_rate_limit(None)
            return None
        return payload  # caller may still use data
    return payload


def _media_search_titles(media: dict[str, Any]) -> list[str]:
    """Romaji first, then english / other names for file search."""
    titles: list[str] = []
    t = media.get("title") or {}
    for key in ("romaji", "english", "userPreferred", "native"):
        val = t.get(key)
        if isinstance(val, str) and val.strip():
            titles.append(val.strip())
    syn = media.get("synonyms")
    if isinstance(syn, list):
        for s in syn:
            if isinstance(s, str) and s.strip():
                titles.append(s.strip())
    # de-dupe casefold
    seen: set[str] = set()
    out: list[str] = []
    for title in titles:
        k = title.casefold()
        if k in seen:
            continue
        seen.add(k)
        out.append(title)
    return out


_UNACCEPTED_FILE_MODES = frozenset({"search", "rate_limited", "unavailable", "unmatched", None})


def _file_resolves_to_media(name: str, media_id: int) -> bool:
    """True when this file's series maps to the given AniList media id."""
    from konkikai.anilist import targets

    resolved = targets.match_source(name)
    return resolved.get("id") == media_id and resolved.get("mode") not in _UNACCEPTED_FILE_MODES


# Derived data of video file names, keyed by the raw name: (casefolded name,
# folded stem tokens) of the name rewritten by the file name rules, and the
# aniparse episode number. Pruned to the names of the current library snapshot
# whenever a new one is seen. `_name_keys` is cleared when the rules change,
# `_episode_numbers` whenever a parse result can change (`parse.revision()`),
# so a change of the series titles does not refold every file name.
# `_episode_numbers` is filled lazily because aniparse is slow and most files
# fail the title check.
# `_file_cache_rules_rev` and `_file_cache_parse_rev` are the revisions read
# before the entries were computed: a change racing a computation leaves them
# older than the state the entry saw, which only causes one extra clear.
_file_cache_lock = threading.Lock()
_file_cache_snapshot: library.Snapshot | None = None
_file_cache_rules_rev: int | None = None
_file_cache_parse_rev: int | None = None
_name_keys: dict[str, tuple[str, frozenset[str]]] = {}
_episode_numbers: dict[str, int | None] = {}


def _video_rows() -> list[dict[str, Any]]:
    """The videos of the media library: {name, rel, root, name_fold, stem_tokens}.

    Hidden files, files in hidden directories and symlinked files are left out.
    Pass the rows to `_find_episode_file` when looking up many episodes in one batch.
    """
    global _file_cache_snapshot, _file_cache_rules_rev, _file_cache_parse_rev
    snap = library.snapshot(max_age_s=library.MISS_REFRESH_S)
    videos = [f for f in snap.files if f.video and not f.hidden and not f.symlink]
    rows: list[dict[str, Any]] = []
    rules_rev = name_rules.revision()
    parse_rev = parse.revision()
    with _file_cache_lock:
        if _file_cache_rules_rev != rules_rev:
            _name_keys.clear()
            _file_cache_rules_rev = rules_rev
        if _file_cache_parse_rev != parse_rev:
            _episode_numbers.clear()
            _file_cache_parse_rev = parse_rev
        if _file_cache_snapshot is not snap:
            names = {f.name for f in videos}
            for cache in (_name_keys, _episode_numbers):
                for name in cache.keys() - names:
                    del cache[name]
            _file_cache_snapshot = snap
        for f in videos:
            keys = _name_keys.get(f.name)
            if keys is None:
                rewritten = name_rules.apply(f.name)
                keys = (rewritten.casefold(), frozenset(_fold(Path(rewritten).stem).split()))
                _name_keys[f.name] = keys
            rows.append(
                {
                    "name": f.name,
                    "rel": f.rel,
                    "root": f.root,
                    "name_fold": keys[0],
                    "stem_tokens": keys[1],
                }
            )
    return rows


def _episode_of(name: str) -> int | None:
    with _file_cache_lock:
        if name in _episode_numbers:
            return _episode_numbers[name]
    parse_rev = parse.revision()
    number = parse.episode_number(name)
    with _file_cache_lock:
        if _file_cache_parse_rev == parse_rev:
            _episode_numbers[name] = number
    return number


def _title_keys(titles: list[str]) -> tuple[list[str], list[set[str]]]:
    """Casefolded titles and their token sets, as `_title_score` compares them."""
    folds = [t.casefold() for t in titles if t]
    token_sets = [{w for w in _fold(t).split() if len(w) > 1} for t in titles if t]
    return folds, token_sets


def _title_score(
    name_fold: str,
    stem_tokens: frozenset[str],
    title_folds: list[str],
    title_token_sets: list[set[str]],
) -> int:
    score = 0
    for tf in title_folds:
        if tf and tf in name_fold:
            score = max(score, 100 + len(tf))
    if score > 0:
        return score
    for ts in title_token_sets:
        if not ts:
            continue
        if ts.issubset(stem_tokens):
            score = max(score, 50 + len(ts))
        elif len(ts & stem_tokens) >= max(2, len(ts) - 1):
            score = max(score, 30 + len(ts & stem_tokens))
    return score


def _find_episode_file(
    titles: list[str],
    episode: int,
    *,
    media_id: int | None = None,
    series_title: str | None = None,
    files: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Find episode `episode` under media roots for AniList media_id.

    A file matches when its name contains one of the titles and aniparse reads
    `episode` from it. Pass `files` from `_video_rows()` when looking up many
    episodes in one batch. Acceptance still requires the same media id the rest
    of the app would assign (`targets.match_source`).
    """
    from konkikai.anilist import targets

    file_rows = files if files is not None else _video_rows()
    if not file_rows or not titles:
        return None

    title_folds, title_token_sets = _title_keys(titles)
    hits: list[dict[str, Any]] = []
    for f in file_rows:
        score = _title_score(f["name_fold"], f["stem_tokens"], title_folds, title_token_sets)
        if score <= 0 or _episode_of(f["name"]) != episode:
            continue
        hits.append(
            {
                "name": f["name"],
                "rel": f["rel"],
                "root": f["root"],
                "score": score,
            }
        )

    if not hits:
        return None
    hits.sort(key=lambda h: (-h["score"], h["name"].lower()))

    if media_id is None:
        if series_title is None:
            return hits[0]
        wanted = _fold(series_title)
        return next(
            (h for h in hits if _fold(targets.series_query(h["name"])) == wanted),
            None,
        )

    for hit in hits:
        if _file_resolves_to_media(hit["name"], int(media_id)):
            return hit
    logger.debug(
        "episode file: no candidate for media_id=%s ep=%s among %s title-hits",
        media_id,
        episode,
        len(hits),
    )
    return None


def _media_for_next_episode(resolved: dict[str, Any]) -> dict[str, Any] | None:
    """AniList media details of the series match `resolved` when it is a single show."""
    if not resolved.get("id") or resolved.get("mode") in ("search", "rate_limited", "unavailable"):
        return None
    payload = _graphql(MEDIA_EPISODES_QUERY, {"mediaId": int(resolved["id"])})
    media = ((payload or {}).get("data") or {}).get("Media")
    if not isinstance(media, dict) or not media.get("id"):
        return None
    return media


def _next_episode_after(source: str, episode: int) -> dict[str, Any]:
    """Episode `episode + 1` of the show of the playlist source `source`, needing no AniList user.

    The show is identified through public AniList data; when that fails,
    files are matched on their parsed series title instead.
    """
    from konkikai.anilist import targets

    title = targets.series_query(source)
    if not title:
        return {"ok": False, "error": "no_title", "message": "No title to look up"}
    next_ep = episode + 1

    media = _media_for_next_episode(targets.match_source(source))
    if media is None:
        logger.debug("next episode: matching files by title for %r", title)
        media_id = None
        titles = [title]
        total_i = None
    else:
        media_id = int(media["id"])
        titles = _media_search_titles(media)
        if title not in titles:
            titles = [title] + titles
        try:
            total_i = int(media["episodes"]) if media.get("episodes") is not None else None
        except TypeError, ValueError:
            total_i = None

    if total_i is not None and next_ep > total_i:
        return {
            "ok": False,
            "error": "completed",
            "message": f"Episode {next_ep} is past the end of this show ({total_i} episodes)",
            "episodes": total_i,
            "mediaId": media_id,
        }

    hit = _find_episode_file(
        titles,
        next_ep,
        media_id=media_id,
        series_title=None if media_id else title,
    )
    if not hit:
        return {
            "ok": False,
            "error": "no_file",
            "message": f"No local video for “{titles[0]}” episode {next_ep}",
            "episode": next_ep,
            "titles": titles,
            "mediaId": media_id,
        }

    return {
        "ok": True,
        "name": hit["name"],
        "rel": hit["rel"],
        "root": hit["root"],
        "episode": next_ep,
        "mediaId": media_id,
        "titles": titles,
        "anilistTitle": titles[0],
        "mode": "after_row",
        "afterEpisode": episode,
        "match": "anilist" if media_id else "title",
    }


def _next_episode_for_user(username: str, source: str) -> dict[str, Any]:
    """The episode after `username`'s AniList progress in the show of the playlist source `source`."""
    from konkikai.anilist import targets

    username = " ".join((username or "").split())
    if not username:
        return {"ok": False, "error": "no_username", "message": "AniList username not set"}
    title = targets.series_query(source)
    if not title:
        return {"ok": False, "error": "no_title", "message": "No title to look up"}

    resolved = targets.match_source(source)
    if resolved.get("mode") in ("rate_limited", "unavailable"):
        return {
            "ok": False,
            "error": "anilist_down",
            "message": "AniList is rate limiting requests"
            if resolved.get("rateLimited")
            else "AniList API unreachable",
            "resolve": resolved,
        }
    if resolved.get("mode") == "search" or not resolved.get("id"):
        return {
            "ok": False,
            "error": "ambiguous",
            "message": f"Could not resolve a single AniList show for “{title}”",
            "resolve": resolved,
        }
    media_id = int(resolved["id"])

    payload = _graphql(PROGRESS_QUERY, {"userName": username, "mediaId": media_id})
    if payload is None:
        return {
            "ok": False,
            "error": "anilist_down",
            "message": "AniList API unreachable",
        }

    # GraphQL may return errors for missing MediaList (user has not listed the show)
    data = payload.get("data") or {}
    media = data.get("Media")
    if not isinstance(media, dict) or not media.get("id"):
        return {
            "ok": False,
            "error": "media_missing",
            "message": "AniList returned no media details",
        }

    entry = data.get("MediaList")
    progress = 0
    if isinstance(entry, dict) and entry.get("progress") is not None:
        try:
            progress = int(entry["progress"])
        except TypeError, ValueError:
            progress = 0

    next_ep = progress + 1

    total = media.get("episodes")
    try:
        total_i = int(total) if total is not None else None
    except TypeError, ValueError:
        total_i = None
    if total_i is not None and next_ep > total_i:
        return {
            "ok": False,
            "error": "completed",
            "message": f"Already finished ({progress}/{total_i} episodes on AniList)",
            "progress": progress,
            "episodes": total_i,
            "mediaId": media_id,
        }

    titles = _media_search_titles(media)
    if not titles and resolved.get("title"):
        titles = [str(resolved["title"])]
    if title and title not in titles:
        titles = [title] + titles

    hit = _find_episode_file(titles, next_ep, media_id=media_id)
    if not hit:
        shown = titles[0] if titles else title
        return {
            "ok": False,
            "error": "no_file",
            "message": f"No local video for “{shown}” episode {next_ep}",
            "episode": next_ep,
            "progress": progress,
            "titles": titles,
            "mediaId": media_id,
        }

    return {
        "ok": True,
        "name": hit["name"],
        "rel": hit["rel"],
        "root": hit["root"],
        "episode": next_ep,
        "progress": progress,
        "mediaId": media_id,
        "titles": titles,
        "anilistTitle": titles[0] if titles else resolved.get("title"),
        "mode": "anilist_progress",
        "afterEpisode": None,
    }


WATCHING_COLLECTION = """
query ($userName: String) {
  MediaListCollection(userName: $userName, type: ANIME, status: CURRENT) {
    lists {
      entries {
        progress
        status
        media {
          id
          episodes
          format
          seasonYear
          siteUrl
          synonyms
          title { romaji english native userPreferred }
          coverImage { medium large }
        }
      }
    }
  }
}
""".strip()


_WATCHING_LIST_TTL = 60.0
_WATCHING_LIST_CACHE_MAX = 32
_watching_list_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def invalidate_watching_list_cache(username: str | None = None) -> None:
    """Drop cached CURRENT lists so Progress reflects a just-synced episode."""
    if username is None:
        _watching_list_cache.clear()
        return
    _watching_list_cache.pop(username.casefold(), None)


def _fetch_watching_entries(username: str) -> list[dict[str, Any]] | None:
    """CURRENT list entries for a user, or None on transport failure.

    Cached briefly so Progress "Next" and extras intersection do not re-hit
    AniList for the same username within a short window. Returns a shallow
    copy so callers cannot mutate the cache entry.
    """
    key = username.casefold()
    now = time.monotonic()
    hit = _watching_list_cache.get(key)
    if hit is not None and now < hit[0]:
        return list(hit[1])

    if len(_watching_list_cache) >= _WATCHING_LIST_CACHE_MAX:
        for k, (exp, _) in list(_watching_list_cache.items()):
            if exp <= now:
                _watching_list_cache.pop(k, None)
        while len(_watching_list_cache) >= _WATCHING_LIST_CACHE_MAX:
            _watching_list_cache.pop(next(iter(_watching_list_cache)), None)

    payload = _graphql(WATCHING_COLLECTION, {"userName": username})
    if payload is None:
        return None
    data = (payload.get("data") or {}) if isinstance(payload, dict) else {}
    lists = (data.get("MediaListCollection") or {}).get("lists") or []
    entries: list[dict[str, Any]] = []
    for lst in lists:
        if not isinstance(lst, dict):
            continue
        for ent in lst.get("entries") or []:
            if isinstance(ent, dict):
                entries.append(ent)
    _watching_list_cache[key] = (now + _WATCHING_LIST_TTL, entries)
    return list(entries)


def _watching_media_ids(entries: list[dict[str, Any]]) -> set[int]:
    out: set[int] = set()
    for ent in entries:
        media = ent.get("media")
        if isinstance(media, dict) and isinstance(media.get("id"), int):
            out.add(int(media["id"]))
    return out


def _group_watching_added(
    added: list[dict[str, Any]], entries: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Group playlist candidates by AniList media for the selection UI."""
    covers: dict[int, str | None] = {}
    formats: dict[int, str | None] = {}
    years: dict[int, int | None] = {}
    totals: dict[int, int | None] = {}
    for ent in entries:
        media = ent.get("media")
        if not isinstance(media, dict) or not isinstance(media.get("id"), int):
            continue
        mid = int(media["id"])
        cover = media.get("coverImage")
        if isinstance(cover, dict):
            covers[mid] = cover.get("large") or cover.get("medium")
        elif isinstance(cover, str):
            covers[mid] = cover
        formats[mid] = media.get("format") if isinstance(media.get("format"), str) else None
        year = media.get("seasonYear")
        years[mid] = int(year) if isinstance(year, int) else None
        eps = media.get("episodes")
        try:
            totals[mid] = int(eps) if eps is not None else None
        except TypeError, ValueError:
            totals[mid] = None

    order: list[int] = []
    by_id: dict[int, dict[str, Any]] = {}
    for row in added:
        mid = row.get("mediaId")
        if not isinstance(mid, int):
            continue
        if mid not in by_id:
            order.append(mid)
            by_id[mid] = {
                "mediaId": mid,
                "title": row.get("title"),
                "coverImage": covers.get(mid),
                "format": formats.get(mid),
                "seasonYear": years.get(mid),
                "episodes": totals.get(mid),
                "files": [],
            }
        by_id[mid]["files"].append(
            {
                "path": row.get("path"),
                "name": row.get("name") or row.get("path"),
                "episode": row.get("episode"),
                "source": row.get("source"),
            }
        )
    return [by_id[mid] for mid in order]


def _watching_next_batch(
    username: str,
    count: int,
    *,
    include_ftp: bool = False,
    extra_usernames: list[str] | None = None,
) -> dict[str, Any]:
    """Next episodes for shows on the prompting user's watching list.

    Progress / which episode is "next" always follows `username`.
    Optional extra usernames restrict to media that appear on *every*
    configured watching list (intersection).
    """
    username = " ".join((username or "").split())
    count = max(1, min(int(count), 20))
    if not username:
        return {"ok": False, "error": "no_username", "message": "AniList username not set"}

    extras: list[str] = []
    seen_u = {username.casefold()}
    for u in extra_usernames or []:
        if not isinstance(u, str):
            continue
        name = " ".join(u.split())
        if not name or name.casefold() in seen_u:
            continue
        seen_u.add(name.casefold())
        extras.append(name)

    entries = _fetch_watching_entries(username)
    if entries is None:
        return {"ok": False, "error": "anilist_down", "message": "AniList API unreachable"}

    required_ids: set[int] | None = None
    for other in extras:
        other_entries = _fetch_watching_entries(other)
        if other_entries is None:
            return {
                "ok": False,
                "error": "anilist_down",
                "message": f"AniList unreachable for user {other!r}",
            }
        ids = _watching_media_ids(other_entries)
        required_ids = ids if required_ids is None else (required_ids & ids)

    if required_ids is not None:
        before = len(entries)
        filtered: list[dict[str, Any]] = []
        for ent in entries:
            media = ent.get("media")
            if isinstance(media, dict) and isinstance(media.get("id"), int):
                if int(media["id"]) in required_ids:
                    filtered.append(ent)
        entries = filtered
        logger.debug(
            "watching_next intersect primary=%s extras=%s shows %s → %s",
            username,
            extras,
            before,
            len(entries),
        )

    added: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    video_files = _video_rows()
    ftp_mod = None
    if include_ftp:
        try:
            from konkikai.media import ftp as ftp_mod
        except Exception as e:
            logger.warning("FTP module unavailable for watching batch: %s", e)

    for ent in entries:
        media = ent.get("media")
        if not isinstance(media, dict) or not isinstance(media.get("id"), int):
            continue
        try:
            progress = int(ent.get("progress") or 0)
        except TypeError, ValueError:
            progress = 0
        total = media.get("episodes")
        try:
            total_i = int(total) if total is not None else None
        except TypeError, ValueError:
            total_i = None
        titles = _media_search_titles(media)
        if not titles:
            continue
        show = titles[0]
        for i in range(1, count + 1):
            next_ep = progress + i
            if total_i is not None and next_ep > total_i:
                skipped.append(
                    {
                        "title": show,
                        "episode": next_ep,
                        "reason": "past_end",
                        "total": total_i,
                    }
                )
                break
            hit = _find_episode_file(titles, next_ep, media_id=int(media["id"]), files=video_files)
            if hit:
                # Syncplay playlist entries are filenames only (not full paths).
                path = hit.get("name") or Path(hit.get("rel") or "").name
                if not path:
                    continue
                added.append(
                    {
                        "path": path,
                        "name": path,
                        "episode": next_ep,
                        "title": show,
                        "mediaId": media["id"],
                        "source": "local",
                    }
                )
                continue

            if not include_ftp or ftp_mod is None:
                skipped.append(
                    {
                        "title": show,
                        "episode": next_ep,
                        "reason": "no_local_file",
                        "mediaId": media["id"],
                    }
                )
                continue

            # FTP search: title + padded episode
            q = f"{show} {next_ep:02d}"
            try:
                search = ftp_mod.unified_search(q)
            except Exception as e:
                logger.warning("watching_next FTP search failed for %r: %s", q, e)
                skipped.append(
                    {
                        "title": show,
                        "episode": next_ep,
                        "reason": "ftp_search_failed",
                        "message": str(e),
                    }
                )
                continue
            search = search or {}
            if not search.get("ok"):
                logger.info(
                    "watching_next FTP search not ok for %r: %s",
                    q,
                    search.get("error"),
                )
            results = search.get("results") or []
            # Only filenames that match the episode: a fuzzy hit may be another one
            pick = None
            for r in results:
                name = r.get("name") or r.get("path") or ""
                if parse.episode_number(name) == next_ep:
                    pick = r
                    break
            if not pick:
                logger.debug(
                    "watching_next no FTP hit for %r (episode %d): "
                    "%d result(s), none matched the episode%s",
                    q,
                    next_ep,
                    len(results),
                    "".join(
                        f"\n  rejected: {r.get('name') or r.get('path')}" for r in results[:10]
                    ),
                )
                skipped.append(
                    {
                        "title": show,
                        "episode": next_ep,
                        "reason": "no_ftp_hit",
                        "mediaId": media["id"],
                    }
                )
                continue
            remote = pick.get("path") or pick.get("remote_path")
            if not remote:
                skipped.append(
                    {
                        "title": show,
                        "episode": next_ep,
                        "reason": "bad_ftp_path",
                    }
                )
                continue
            # Playlist only: never start a download from watching_next. The user
            # can pull missing files later via the per-row Download action.
            ftp_name = Path(str(pick.get("name") or remote)).name
            if not ftp_name:
                skipped.append(
                    {
                        "title": show,
                        "episode": next_ep,
                        "reason": "bad_ftp_path",
                    }
                )
                continue
            added.append(
                {
                    "path": ftp_name,
                    "name": ftp_name,
                    "episode": next_ep,
                    "title": show,
                    "mediaId": media["id"],
                    "source": "ftp",
                    "remote": str(remote),
                }
            )

    shows = _group_watching_added(added, entries)
    return {
        "ok": True,
        "added": added,
        "shows": shows,
        "skipped": skipped,
        "watchingCount": len(entries),
        "count": count,
        "includeFtp": include_ftp,
        "username": username,
        "extraUsernames": extras,
    }


def _media_episodes_batch(
    media: dict[str, Any],
    *,
    count: int,
    start_episode: int = 1,
    include_ftp: bool = False,
) -> dict[str, Any]:
    """Find up to ``count`` episode files for one AniList media, starting at ``start_episode``."""
    count = max(1, min(int(count), 20))
    start_episode = max(1, int(start_episode))
    if not isinstance(media.get("id"), int):
        return {"ok": False, "error": "bad_media", "message": "media id required"}
    media_id = int(media["id"])
    titles = _media_search_titles(media)
    if not titles:
        return {"ok": False, "error": "no_titles", "message": "media has no searchable title"}
    show = titles[0]
    total = media.get("episodes")
    try:
        total_i = int(total) if total is not None else None
    except TypeError, ValueError:
        total_i = None

    ftp_mod = None
    if include_ftp:
        try:
            from konkikai.media import ftp as ftp_mod
        except Exception as e:
            logger.warning("FTP module unavailable for media episodes: %s", e)

    added: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    video_files = _video_rows()
    for i in range(count):
        ep = start_episode + i
        if total_i is not None and ep > total_i:
            skipped.append({"title": show, "episode": ep, "reason": "past_end", "total": total_i})
            break
        hit = _find_episode_file(titles, ep, media_id=media_id, files=video_files)
        if hit:
            path = hit.get("name") or Path(hit.get("rel") or "").name
            if path:
                added.append(
                    {
                        "path": path,
                        "name": path,
                        "episode": ep,
                        "title": show,
                        "mediaId": media_id,
                        "source": "local",
                    }
                )
            continue
        if not include_ftp or ftp_mod is None:
            skipped.append(
                {"title": show, "episode": ep, "reason": "no_local_file", "mediaId": media_id}
            )
            continue
        q = f"{show} {ep:02d}"
        try:
            search = ftp_mod.unified_search(q) or {}
        except Exception as e:
            skipped.append(
                {
                    "title": show,
                    "episode": ep,
                    "reason": "ftp_search_failed",
                    "message": str(e),
                }
            )
            continue
        results = search.get("results") or []
        pick = None
        for r in results:
            name = r.get("name") or r.get("path") or ""
            if parse.episode_number(name) == ep:
                pick = r
                break
        if not pick:
            skipped.append(
                {"title": show, "episode": ep, "reason": "no_ftp_hit", "mediaId": media_id}
            )
            continue
        remote = pick.get("path") or pick.get("remote_path")
        ftp_name = Path(str(pick.get("name") or remote or "")).name
        if not remote or not ftp_name:
            skipped.append({"title": show, "episode": ep, "reason": "bad_ftp_path"})
            continue
        added.append(
            {
                "path": ftp_name,
                "name": ftp_name,
                "episode": ep,
                "title": show,
                "mediaId": media_id,
                "source": "ftp",
                "remote": str(remote),
            }
        )

    cover = media.get("coverImage")
    cover_url = None
    if isinstance(cover, dict):
        cover_url = cover.get("large") or cover.get("medium")
    elif isinstance(cover, str):
        cover_url = cover
    show_row = {
        "mediaId": media_id,
        "title": show,
        "coverImage": cover_url,
        "format": media.get("format") if isinstance(media.get("format"), str) else None,
        "seasonYear": media.get("seasonYear") if isinstance(media.get("seasonYear"), int) else None,
        "episodes": total_i,
        "files": [
            {
                "path": a.get("path"),
                "name": a.get("name") or a.get("path"),
                "episode": a.get("episode"),
                "source": a.get("source"),
            }
            for a in added
        ],
    }
    return {
        "ok": True,
        "added": added,
        "shows": [show_row] if added else [],
        "skipped": skipped,
        "count": count,
        "includeFtp": include_ftp,
        "startEpisode": start_episode,
        "mediaId": media_id,
    }


def register_anilist_resolve(app: Flask) -> None:
    @app.get("/api/anilist_resolve")
    def anilist_resolve():
        """The AniList series match of the playlist source in `?source=`."""
        from konkikai.anilist import targets

        source = request.args.get("source") or ""
        if not source.strip():
            return jsonify(
                {"error": "source required", "url": _search_url(""), "mode": "search"}
            ), 400
        if len(source) > targets.MAX_SOURCE_LENGTH:
            return jsonify(
                {"error": "source too long", "url": _search_url(""), "mode": "search"}
            ), 400
        return jsonify(targets.match_source(source))

    @app.post("/api/anilist/watching_next")
    def anilist_watching_next():
        """Propose next N episode files for every CURRENT show on the user's list."""
        body = json_object()
        username = body.get("username")
        if not isinstance(username, str) or not username.strip():
            return jsonify(
                {"ok": False, "error": "bad_request", "message": "username required"}
            ), 400
        try:
            count = int(body.get("count") or 1)
        except TypeError, ValueError:
            return jsonify(
                {"ok": False, "error": "bad_request", "message": "count must be an integer"}
            ), 400
        include_ftp = bool(body.get("includeFtp") or body.get("include_ftp"))
        raw_extras = body.get("extraUsernames") or body.get("extra_usernames") or []
        extras: list[str] = []
        if isinstance(raw_extras, str):
            raw_extras = [x.strip() for x in raw_extras.replace(";", ",").split(",")]
        if isinstance(raw_extras, list):
            extras = [str(x).strip() for x in raw_extras if str(x).strip()]
        result = _watching_next_batch(
            username.strip(),
            count,
            include_ftp=include_ftp,
            extra_usernames=extras,
        )
        status = 200 if result.get("ok") else 503 if result.get("error") == "anilist_down" else 400
        return jsonify(result), status

    @app.post("/api/anilist/media_episodes")
    def anilist_media_episodes():
        """Propose episode files for one AniList media id (search-tab flow)."""
        body = json_object()
        media_id = body.get("mediaId")
        if not isinstance(media_id, int) or isinstance(media_id, bool) or media_id < 1:
            return jsonify(
                {"ok": False, "error": "bad_request", "message": "mediaId required"}
            ), 400
        try:
            count = int(body.get("count") or 1)
        except TypeError, ValueError:
            return jsonify(
                {"ok": False, "error": "bad_request", "message": "count must be an integer"}
            ), 400
        try:
            start_episode = int(body.get("startEpisode") or 1)
        except TypeError, ValueError:
            return jsonify(
                {"ok": False, "error": "bad_request", "message": "startEpisode must be an integer"}
            ), 400
        include_ftp = bool(body.get("includeFtp") or body.get("include_ftp"))

        # Prefer a media object the client already has (search card); else minimal stub.
        media = body.get("media") if isinstance(body.get("media"), dict) else None
        if media is None or media.get("id") != media_id:
            raw_title = body.get("title")
            if isinstance(raw_title, dict):
                title = {
                    k: v for k, v in raw_title.items() if isinstance(k, str) and isinstance(v, str)
                }
                if (
                    not title.get("romaji")
                    and not title.get("userPreferred")
                    and not title.get("english")
                ):
                    title = {"romaji": "", "userPreferred": ""}
            elif isinstance(raw_title, str) and raw_title.strip():
                title = {"romaji": raw_title, "userPreferred": raw_title}
            else:
                title = {"romaji": "", "userPreferred": ""}
            media = {
                "id": media_id,
                "title": title,
                "episodes": body.get("episodes"),
                "format": body.get("format"),
                "seasonYear": body.get("seasonYear"),
                "coverImage": body.get("coverImage"),
                "synonyms": body.get("synonyms") or [],
            }
        result = _media_episodes_batch(
            media, count=count, start_episode=start_episode, include_ftp=include_ftp
        )
        status = 200 if result.get("ok") else 400
        return jsonify(result), status

    @app.post("/api/anilist_next_episode")
    def anilist_next_episode():
        """
        Find the local file of the next episode of a playlist source's show.

        Body JSON: { "source": "...", "afterRow": true } looks up the episode
        after the source's own one without an AniList user, ignoring "username".
        Body JSON: { "source": "...", "username": "..." } looks up the episode
        after the user's AniList progress.
        """
        from konkikai.anilist import targets

        body = json_object()
        source = body.get("source")
        if not isinstance(source, str) or not source.strip():
            return jsonify({"ok": False, "error": "bad_request", "message": "source required"}), 400
        if len(source) > targets.MAX_SOURCE_LENGTH:
            return jsonify({"ok": False, "error": "bad_request", "message": "source too long"}), 400
        username = body.get("username")
        if body.get("afterRow") is True:
            episode = targets.episode_of(source)
            if episode is None:
                return jsonify(
                    {
                        "ok": False,
                        "error": "no_episode",
                        "message": "No episode number in the source",
                    }
                ), 400
            result = _next_episode_after(source, episode)
        elif not isinstance(username, str):
            return jsonify(
                {"ok": False, "error": "bad_request", "message": "username and source required"}
            ), 400
        else:
            result = _next_episode_for_user(username, source)
        status = (
            200
            if result.get("ok")
            else 404
            if result.get("error") in ("no_file", "ambiguous", "completed")
            else 400
        )
        if result.get("error") == "anilist_down":
            status = 503
        return jsonify(result), status

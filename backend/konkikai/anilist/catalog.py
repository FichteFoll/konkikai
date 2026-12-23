"""Long-lived AniList media catalog + high-confidence title→id map.

Populated from successful GraphQL resolves, from media fetched for covers, and
from a user's whole MediaListCollection when they reload their lists (cache
flush). Matching prefers this catalog (rapidfuzz) so playlist colors, links,
and progress updates agree on the same media id.
"""

from __future__ import annotations

import functools
import json
import logging
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from konkikai import paths
from konkikai.web import events

logger = logging.getLogger(__name__)

try:
    from rapidfuzz import fuzz, process

    _HAS_FUZZ = True
except ImportError:  # pragma: no cover
    fuzz = None  # type: ignore[assignment]
    process = None  # type: ignore[assignment]
    _HAS_FUZZ = False

try:
    from konkikai.media import parse as _parse_media
except Exception:  # pragma: no cover
    _parse_media = None  # type: ignore[assignment]

# High confidence — prefer miss over wrong show (S1 vs S2 is especially costly)
FUZZ_MIN = 88
# A fuzzy hit below this is only a guess: resolve asks AniList's search first
# and falls back to the guess when AniList has no unique match or can't be asked.
FUZZ_STRONG = 94
_WEAK_MODE = "catalog_weak"
# rapidfuzz's WRatio scores strings whose lengths differ by this factor or more
# by their best-matching substring, so the title MAO would score 90 against
# "Maou 2099". Such pairs are no catalog match and are left to AniList.
_PARTIAL_LENGTH_RATIO = 1.5
# Titles and covers hardly ever change on AniList; a cache flush refreshes them.
_TITLE_MAP_TTL = 180 * 24 * 3600  # 180 days
# Short, so a show AniList adds later (or a better query) gets picked up soon.
_MISS_TTL = 24 * 3600  # 1 day
_CATALOG_VERSION = 1

_lock = threading.RLock()
_catalog: dict[str, dict[str, Any]] = {}  # media_id str → entry
_title_map: dict[str, dict[str, Any]] = {}  # folded query → {id, score, at}
_misses: dict[str, dict[str, Any]] = {}  # folded query → {url, at}
_loaded = False
# Bumped when the names in `_catalog` change; `_fuzzy_choices` memoizes against it,
# and the derived series titles of `media.series_titles` count it as their revision.
_catalog_rev = 0
# `_catalog_rev` when `_save` last notified the `parsing` topic.
_notified_rev = 0

_SEASON_RE = re.compile(r"\s+S(\d+)\s*$", re.IGNORECASE)
_COLON_MAP = str.maketrans(
    {
        "\u13d3": ":",  # ᎓ Cherokee (Re᎓Creators / Re᎓Stage)
        "\uff1a": ":",  # fullwidth colon
        "\u2236": ":",  # ratio
        "\u02d0": ":",  # modifier letter triangular colon
        "\u05c3": ":",  # hebrew punctuation sof pasuq
        "\ufe55": ":",  # small colon
        "\u2044": "/",  # fraction slash sometimes used
    }
)
_NON_ALNUM = re.compile(r"[^\w\s]", re.UNICODE)
_KEY_SEASON_RE = re.compile(r"\b(?:(\d{1,2})(?:st|nd|rd|th) season|season (\d{1,2})|s(\d{1,2}))\b")
_KEY_PART_RE = re.compile(r"\b(?:part|cour) (\d+)\b")
# Release file names that `overrides.series_key` keeps when aniparse finds no title in them.
_MEDIA_EXTENSION_RE = re.compile(r"\.(?:mkv|mp4|avi|webm|mov|m4v|ts|m2ts|wmv|flv)$", re.IGNORECASE)


def _catalog_path() -> Path:
    d = paths.cache_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / "anilist_catalog.json"


def _fold(s: str) -> str:
    s = (s or "").translate(_COLON_MAP)
    s = unicodedata.normalize("NFKC", s)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.casefold()
    s = _NON_ALNUM.sub(" ", s)
    return " ".join(s.split())


@dataclass(frozen=True)
class TitleKey:
    words: str  # folded series words, markers removed, joined words split
    season: int  # 1 when the title has no season marker
    part: int | None  # None when the title has no part marker

    @property
    def series(self) -> str:
        """`words` without spaces: ReZero, Re:Zero and Re Zero compare equal."""
        return self.words.replace(" ", "")


def split_joined_words(text: str) -> str:
    """`ReZero` -> `Re Zero`; only a lowercase letter followed by a capitalized word."""
    # Requiring a lowercase letter after the capital keeps all-caps joins
    # such as SPYxFAMILY intact.
    return re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", " ", text)


def _cut(text: str, m: re.Match[str]) -> str:
    return f"{text[: m.start()]} {text[m.end() :]}"


def title_key(title: str) -> TitleKey:
    text = _fold(split_joined_words(title))
    season = 1
    if m := _KEY_SEASON_RE.search(text):
        season = int(next(g for g in m.groups() if g))
        text = _cut(text, m)
    part = None
    if m := _KEY_PART_RE.search(text):
        part = int(m.group(1))
        text = _cut(text, m)
    return TitleKey(" ".join(text.split()), season, part)


# Catalog names only ever get added, so their keys are cached without bound;
# query keys are not, as every file name would stay in the cache.
_name_key = functools.cache(title_key)


def key_matches(query: TitleKey, media: TitleKey) -> bool:
    """Same series and season; a query without part matches part None or 1 only."""
    if query.series != media.series or query.season != media.season:
        return False
    if query.part is None:
        return media.part in {None, 1}
    return query.part == media.part


def _parse_season(title: str) -> tuple[str, int | None]:
    m = _SEASON_RE.search(title or "")
    if not m:
        return (title or "").strip(), None
    return title[: m.start()].strip(), int(m.group(1))


def _season_from_media_titles(titles: list[str]) -> int | None:
    for t in titles:
        fl = _fold(t)
        m = re.search(r"\b(\d+)(?:st|nd|rd|th)?\s+season\b", fl)
        if m:
            return int(m.group(1))
        m = re.search(r"\bseason\s+(\d+)\b", fl)
        if m:
            return int(m.group(1))
        m = re.search(r"\bs(\d+)\b", fl)
        if m:
            return int(m.group(1))
    return 1


def _strip_release_noise(name: str) -> str:
    """Drop fansub tags, resolution, hashes — keep series words + season markers."""
    s = name.replace("\\", "/").split("/")[-1]
    s = re.sub(r"\.[^.]+$", "", s)  # extension
    s = s.translate(_COLON_MAP)
    # [Group] tags
    s = re.sub(r"\[[^\]]*\]", " ", s)
    s = re.sub(r"\([^)]*\)", " ", s)
    s = s.replace("_", " ").replace(".", " ")
    # S02E05 / S2E5 → keep season
    m = re.search(r"\bS(\d{1,2})E(\d{1,4})\b", s, re.IGNORECASE)
    season = None
    if m:
        season = int(m.group(1))
        s = re.sub(r"\bS\d{1,2}E\d{1,4}\b", f" S{season} ", s, flags=re.IGNORECASE)
    # trailing S2
    m2 = re.search(r"\bS(\d{1,2})\b", s, re.IGNORECASE)
    if m2 and season is None:
        season = int(m2.group(1))
    # Episode markers
    s = re.sub(r"\b(?:E|EP|Episode)\s*\d{1,4}\b", " ", s, flags=re.IGNORECASE)
    s = re.sub(r"\b\d{2,3}\s*v\d\b", " ", s, flags=re.IGNORECASE)
    # Bare episode at end " - 09 -" or " 09 "
    s = re.sub(r"\s+-\s*\d{1,3}\s+-\s*", " ", s)
    s = re.sub(r"(?:^|\s)\d{2,3}(?=\s|$)", " ", s)
    # Codec / res noise words
    s = re.sub(
        r"\b(?:\d{3,4}p|flac|aac|e-?ac-?3|hevc|avc|x264|x265|web-?dl|bluray|blu-ray|bd|hi10|hi444pp|10bit|8bit|gerjapdub|japdub|gerengsub|engsub|gersub)\b",
        " ",
        s,
        flags=re.IGNORECASE,
    )
    s = " ".join(s.split())
    return s, season


def _aniparse_title(raw: str) -> tuple[str, int | None]:
    """Best-effort series title + season from aniparse when available."""
    cleaned, season_from_name = _strip_release_noise(raw)
    try:
        if _parse_media is not None and getattr(_parse_media, "ANIPARSE_AVAILABLE", False):
            base = _parse_media.file_name(raw)
            parsed = _parse_media._parse_cached(base)
            if parsed:
                series = None
                for key in ("anime_title", "title", "series", "anime"):
                    v = parsed.get(key)
                    if isinstance(v, str) and v.strip():
                        series = v.strip()
                        break
                if series is None and isinstance(parsed.get("series"), list):
                    s0 = parsed["series"][0] if parsed["series"] else None
                    if isinstance(s0, dict) and isinstance(s0.get("title"), str):
                        series = s0["title"].strip()
                season = season_from_name
                if isinstance(parsed.get("series"), list) and parsed["series"]:
                    s0 = parsed["series"][0]
                    if isinstance(s0, dict):
                        # aniparse splits "Pocket Monsters (2023)" into title and year,
                        # but AniList names remakes with the year, too
                        years = s0.get("year")
                        if series and isinstance(years, list) and years:
                            y = years[0].get("number") if isinstance(years[0], dict) else None
                            if isinstance(y, int):
                                series = f"{series} ({y})"
                        seasons = s0.get("season")
                        if isinstance(seasons, list) and seasons:
                            n = seasons[0].get("number") if isinstance(seasons[0], dict) else None
                            if isinstance(n, int) and n >= 1:
                                season = n
                if series:
                    if season and season >= 2:
                        return f"{series} S{season}", season
                    return series, season or season_from_name
    except Exception:
        pass
    base, season = _parse_season(cleaned)
    season = season or season_from_name
    if season and season >= 2 and base and not re.search(r"\bS\d+\b", base, re.IGNORECASE):
        return f"{base} S{season}", season
    return (base or cleaned or raw), season


def _load() -> None:
    global _catalog, _title_map, _misses, _loaded, _catalog_rev
    with _lock:
        if _loaded:
            return
        path = _catalog_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                media = data.get("media") or {}
                if isinstance(media, dict):
                    _catalog = {str(k): v for k, v in media.items() if isinstance(v, dict)}
                tm = data.get("title_map") or {}
                if isinstance(tm, dict):
                    _title_map = {str(k): v for k, v in tm.items() if isinstance(v, dict)}
                misses = data.get("misses") or {}
                if isinstance(misses, dict):
                    _misses = {str(k): v for k, v in misses.items() if isinstance(v, dict)}
        except OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError:
            _catalog = {}
            _title_map = {}
            _misses = {}
        if _catalog:
            # Names derived before the load must not stay cached under the old revision.
            _catalog_rev += 1
        _loaded = True
        logger.info(
            "AniList catalog loaded media=%s title_map=%s path=%s",
            len(_catalog),
            len(_title_map),
            path,
        )


def _save() -> None:
    """Write the catalog; the caller holds `_lock`.

    Notifies the `parsing` and `playlist` topics when the names changed since the last notification,
    as they are derived series titles of the parser,
    and the playlist carries the display fields of the new reading.
    """
    global _notified_rev
    if _catalog_rev != _notified_rev:
        _notified_rev = _catalog_rev
        events.get_hub().notify("parsing", "playlist")
    path = _catalog_path()
    tmp = path.with_suffix(".tmp")
    now = time.time()
    for fq in [fq for fq, miss in _misses.items() if _miss_expired(miss, now)]:
        del _misses[fq]
    payload = {
        "version": _CATALOG_VERSION,
        "media": _catalog,
        "title_map": _title_map,
        "misses": _misses,
        "saved_at": time.time(),
    }
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


# AniList title languages a user can pick for display; `titles` keeps no language.
TITLE_LANGUAGES = ("romaji", "english", "native")


def _language_names(title: dict[str, Any]) -> dict[str, str]:
    names: dict[str, str] = {}
    for key in TITLE_LANGUAGES:
        v = title.get(key)
        if isinstance(v, str) and v.strip():
            names[key] = v.strip()
    return names


def names_revision() -> int:
    """Changes whenever the titles or synonyms of the catalog change; loads the catalog first."""
    _load()
    return _catalog_rev


def all_names() -> tuple[int, tuple[str, ...]]:
    """The names revision and every title and synonym, stripped, without blank ones
    and without case-insensitive duplicates.

    Blank names are dropped, as aniparse rejects them; a hand-edited file may hold some.
    """
    _load()
    with _lock:
        unique: dict[str, str] = {}
        for entry in _catalog.values():
            for name in _entry_names(entry):
                if isinstance(name, str) and name.strip():
                    unique.setdefault(name.strip().casefold(), name.strip())
        return _catalog_rev, tuple(unique.values())


def names_of(media_id: int) -> dict[str, str]:
    """The romaji, english and native title of a catalog entry, as far as known."""
    _load()
    with _lock:
        entry = _catalog.get(str(media_id)) or {}
        return dict(entry.get("names") or {})


def remember_media(
    media: dict[str, Any],
    *,
    query: str | None = None,
    score: float | None = None,
    save: bool = True,
) -> None:
    """Upsert a media entry; optionally bind a query string as high-confidence map.

    Pass `save=False` when merging many entries and call `_save` once afterwards.
    """
    global _catalog_rev
    _load()
    mid = media.get("id")
    if not isinstance(mid, int):
        return
    titles = []
    t = media.get("title") or {}
    for key in ("romaji", "english", "native", "userPreferred"):
        v = t.get(key)
        if isinstance(v, str) and v.strip():
            titles.append(v.strip())
    names = _language_names(t)
    synonyms = media.get("synonyms") or []
    if not isinstance(synonyms, list):
        synonyms = []
    syn_clean = [s.strip() for s in synonyms if isinstance(s, str) and s.strip()]
    cover = None
    img = media.get("coverImage") or {}
    if isinstance(img, dict):
        cover = img.get("large") or img.get("medium")
    if isinstance(media.get("coverImage"), str):
        cover = media["coverImage"]
    # success_result shape uses coverImage as URL string
    if isinstance(media.get("coverImage"), str):
        cover = media.get("coverImage")

    key = str(mid)
    with _lock:
        prev = _catalog.get(key) or {}
        merged_titles = list(dict.fromkeys((prev.get("titles") or []) + titles))
        merged_syn = list(dict.fromkeys((prev.get("synonyms") or []) + syn_clean))
        names_changed = (
            key not in _catalog
            or prev.get("id") != mid
            or merged_titles != prev.get("titles")
            or merged_syn != prev.get("synonyms")
        )
        if names_changed:
            _catalog_rev += 1
        entry = {
            "id": mid,
            "titles": merged_titles,
            "names": {**(prev.get("names") or {}), **names},
            "synonyms": merged_syn,
            "coverImage": cover or prev.get("coverImage"),
            "siteUrl": media.get("siteUrl") or prev.get("siteUrl"),
            "episodes": media.get("episodes")
            if isinstance(media.get("episodes"), int)
            else prev.get("episodes"),
            "updated_at": time.time(),
        }
        _catalog[key] = entry
        if query:
            fq = _fold(query)
            if fq and (score is None or score >= FUZZ_MIN):
                _title_map[fq] = {
                    "id": mid,
                    "score": float(score if score is not None else 100),
                    "at": time.time(),
                    "query": query[:200],
                }
                _misses.pop(fq, None)
        if not save:
            return
        try:
            _save()
        except OSError as e:
            logger.warning("AniList catalog save failed: %s", e)


def _entry_to_result(entry: dict[str, Any], mode: str = "catalog") -> dict[str, Any]:
    titles = entry.get("titles") or []
    title = titles[0] if titles else None
    return {
        "url": entry.get("siteUrl")
        or (f"https://anilist.co/anime/{entry['id']}" if entry.get("id") else None),
        "mode": mode,
        "id": entry.get("id"),
        "title": title,
        "coverImage": entry.get("coverImage"),
        "episodes": entry.get("episodes"),
    }


def is_weak_match(result: dict[str, Any]) -> bool:
    """True for a fuzzy `try_match` hit below `FUZZ_STRONG`."""
    return str(result.get("mode") or "").startswith(_WEAK_MODE)


def _similar_length(choices: list[str], folded_query: str) -> list[str]:
    """Choices WRatio compares as a whole with the query, not by substring."""
    n = len(folded_query)
    return [c for c in choices if max(n, len(c)) < _PARTIAL_LENGTH_RATIO * min(n, len(c))]


def _entry_names(entry: dict[str, Any]) -> list[str]:
    return list(entry.get("titles") or []) + list(entry.get("synonyms") or [])


def _match_by_key(want: TitleKey) -> dict[str, Any] | None:
    """The only catalog entry with a title or synonym of the wanted key, if exactly one."""
    if not want.words:
        return None
    with _lock:
        hits = [
            entry
            for entry in _catalog.values()
            if any(key_matches(want, _name_key(t)) for t in _entry_names(entry))
        ]
    return hits[0] if len(hits) == 1 else None


_choices_memo: dict[tuple[int, int | None], dict[str, int]] = {}
_choices_memo_key: tuple[dict[str, dict[str, Any]], int] | None = None


def _fuzzy_choices(season: int, part: int | None) -> dict[str, int]:
    """Series words of the titles fitting season and part → first media id.

    Memoized while `_catalog` is the same object and `_catalog_rev` is unchanged.
    """
    global _choices_memo_key
    with _lock:
        memo_key = (_catalog, _catalog_rev)
        if (
            _choices_memo_key is None
            or _choices_memo_key[0] is not memo_key[0]
            or (_choices_memo_key[1] != memo_key[1])
        ):
            _choices_memo.clear()
            _choices_memo_key = memo_key
        if (season, part) in _choices_memo:
            return _choices_memo[(season, part)]

        def fits(k: TitleKey) -> bool:  # `key_matches` for equal series words
            if k.season != season:
                return False
            return k.part in {None, 1} if part is None else k.part == part

        choice_map: dict[str, int] = {}
        for entry in _catalog.values():
            mid = entry.get("id")
            if not isinstance(mid, int):
                continue
            keys = [k for k in map(_name_key, _entry_names(entry)) if k.words]
            fitting = [k for k in keys if fits(k)]
            if not fitting:
                continue
            # An entry of the wanted season also offers its unmarked titles,
            # such as the romaji `Boku no Hero Academia 4` of `... Season 4`.
            unmarked = [k for k in keys if k.season == 1 and k.part is None]
            for k in fitting + unmarked:
                choice_map.setdefault(k.words, mid)
        _choices_memo[(season, part)] = choice_map
        return choice_map


def try_match(query: str) -> dict[str, Any] | None:
    """Local match, resolve-shaped; `is_weak_match` tells a guess from a confident hit."""
    _load()
    if not query or not query.strip():
        return None

    display, season = _aniparse_title(query)
    # Also try raw seriesTitleForAnilist-style string
    candidates_q = [query, display]
    base, s2 = _parse_season(display)
    if s2 is not None:
        season = season or s2
    if base and base not in candidates_q:
        candidates_q.append(base)
    if season and season >= 2 and base:
        candidates_q.append(f"{base} S{season}")
        candidates_q.append(f"{base} Season {season}")

    # 1) title key. Only a file name is reduced to its series: aniparse reads
    # a trailing number of a title (`Steins;Gate 0`, `... Part 2`) as an episode
    # and drops it.
    want = title_key(display if _MEDIA_EXTENSION_RE.search(query) else query)
    # The key does not read the season of a release stem such as `S02E05`.
    if want.season == 1 and season and season >= 2:
        want = replace(want, season=season)
    if key_hit := _match_by_key(want):
        return _entry_to_result(key_hit, mode="catalog_key")

    # 2) exact title_map hits
    with _lock:
        for q in candidates_q:
            fq = _fold(q)
            hit = _title_map.get(fq)
            if not hit:
                continue
            if time.time() - float(hit.get("at") or 0) > _TITLE_MAP_TTL:
                continue
            mid = hit.get("id")
            entry = _catalog.get(str(mid))
            if entry:
                # Season guard: if query wants S2+, reject S1-only entry
                if season and season >= 2:
                    ms = _season_from_media_titles(entry.get("titles") or [])
                    if ms is not None and ms != season and ms == 1:
                        continue
                return _entry_to_result(entry, mode="catalog_map")

    if not _HAS_FUZZ or not _catalog:
        return None

    # 3) rapidfuzz against the series words of titles and synonyms of the wanted season
    choice_map = _fuzzy_choices(want.season, want.part)
    if not choice_map:
        return None
    choice_list = list(choice_map)

    best_mid: int | None = None
    best_score = 0.0
    best_q = ""
    scored: set[str] = set()
    for q in candidates_q:
        words = title_key(q).words
        if len(words) < 2 or words in scored:
            continue
        scored.add(words)
        match = process.extractOne(
            words,
            _similar_length(choice_list, words),
            scorer=fuzz.WRatio,
            score_cutoff=FUZZ_MIN,
        )
        if not match:
            continue
        matched, score, _ = match
        if score > best_score:
            best_score = float(score)
            best_mid = choice_map[matched]
            best_q = q

    if best_mid is None or best_score < FUZZ_MIN:
        return None

    entry = _catalog.get(str(best_mid))
    if not entry:
        return None

    if best_score < FUZZ_STRONG:
        return _entry_to_result(entry, mode=_WEAK_MODE)

    remember_media(
        {
            "id": best_mid,
            "title": {"userPreferred": (entry.get("titles") or [None])[0]},
            "coverImage": entry.get("coverImage"),
            "siteUrl": entry.get("siteUrl"),
            "episodes": entry.get("episodes"),
            "synonyms": entry.get("synonyms") or [],
        },
        query=best_q,
        score=best_score,
    )
    return _entry_to_result(entry, mode="catalog_fuzz")


MEDIA_LIST_COLLECTION = """
query ($userId: Int!) {
  MediaListCollection(userId: $userId, type: ANIME) {
    lists {
      entries {
        status
        progress
        media {
          id
          episodes
          siteUrl
          synonyms
          title { romaji english native userPreferred }
          coverImage { large medium }
        }
      }
    }
  }
}
""".strip()


def ingest_user_lists(user_id: int, token: str, graphql_fn) -> dict[str, Any]:
    """Pull MediaListCollection and merge media into the shared catalog.

    graphql_fn(query, variables, token) → data dict | None
    Returns stats + per-media list rows for the caller's progress cache;
    ``ok`` tells a failed fetch apart from an empty list, as both have no rows.
    """
    _load()
    data = graphql_fn(MEDIA_LIST_COLLECTION, {"userId": int(user_id)}, token)
    ok = isinstance(data, dict) and isinstance(data.get("MediaListCollection"), dict)
    lists = ((data or {}).get("MediaListCollection") or {}).get("lists") or []
    n_media = 0
    n_entries = 0
    list_rows: dict[int, dict[str, Any]] = {}
    for lst in lists:
        if not isinstance(lst, dict):
            continue
        for ent in lst.get("entries") or []:
            if not isinstance(ent, dict):
                continue
            media = ent.get("media")
            if not isinstance(media, dict) or not isinstance(media.get("id"), int):
                continue
            n_entries += 1
            mid = int(media["id"])
            remember_media(media, save=False)
            n_media += 1
            # Keep a usable MediaList-shaped row for progress cache
            list_rows[mid] = {
                "status": ent.get("status"),
                "progress": ent.get("progress") if isinstance(ent.get("progress"), int) else 0,
                "media": media,
            }
    if n_entries:
        with _lock:
            try:
                _save()
            except OSError as e:
                logger.warning("AniList catalog save failed: %s", e)
    logger.info(
        "AniList catalog ingest user=%s entries=%s unique_media≈%s catalog_size=%s",
        user_id,
        n_entries,
        len(list_rows),
        len(_catalog),
    )
    return {"ok": ok, "entries": n_entries, "media": len(list_rows), "list_rows": list_rows}


def catalog_stats() -> dict[str, int]:
    _load()
    with _lock:
        return {"media": len(_catalog), "titleMap": len(_title_map), "misses": len(_misses)}


def _miss_expired(miss: dict[str, Any], now: float) -> bool:
    return now - float(miss.get("at") or 0) > _MISS_TTL


def known_miss(query: str) -> str | None:
    """Search-page url of a query AniList recently found no unique match for."""
    _load()
    with _lock:
        miss = _misses.get(_fold(query))
        if not miss or _miss_expired(miss, time.time()):
            return None
        url = miss.get("url")
        return url if isinstance(url, str) else None


def persist() -> None:
    """Write the catalog after changes made with `save=False`."""
    with _lock:
        try:
            _save()
        except OSError as e:
            logger.warning("AniList catalog save failed: %s", e)


def remember_misses(urls_by_query: dict[str, str], *, save: bool = True) -> None:
    """Remember queries without a unique match, each with its search-page url."""
    if not urls_by_query:
        return
    _load()
    now = time.time()
    with _lock:
        for query, url in urls_by_query.items():
            fq = _fold(query)
            if fq:
                _misses[fq] = {"url": url, "at": now, "query": query[:200]}
        if save:
            persist()


def forget_misses() -> int:
    """Drop every remembered miss so the next lookups ask AniList again."""
    _load()
    with _lock:
        n = len(_misses)
        _misses.clear()
        persist()
        return n

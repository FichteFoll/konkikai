"""
Optional aniparse integration for konkikai.

    from konkikai.media.parse import register_parse_media
    register_parse_media(app)

GET  /api/parse_media?name=<basename>
POST /api/parse_media  JSON { "names": ["a.mkv", "b.mkv", ...] }
  - Names are reduced to their basename; a URL to the last segment of its path.
  - If aniparse is missing → 501 { "available": false }.
  - Batch response: { available, results: { "<basename>": { name, parsed, confidence, display } } }

The user's file name rules (`name_rules`) rewrite every name before aniparse sees it,
and aniparse gets the configured series titles (`series_titles`) with the rewritten name.
When that finds no episode, the name is parsed again with the titles of the AniList catalog
added, and that result is used if it has an episode;
results stay keyed by the original basename.

The backend builds the display fields (`display_of`) from the same parse result
as `episode_number`, so the UI shows what everything else reads.
`display` carries the kind of a special episode (NCOP, SP 1, Episode 12.5),
and a special never gets an episode (`is_special`).
The playlist payload carries these fields for every entry as `displays`
(`playlist_displays`).
"""

from __future__ import annotations

import logging
import re
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from flask import Flask, jsonify, request

from konkikai.logutil import rate_limit
from konkikai.media import name_rules, resolve_title, series_titles
from konkikai.syncplay import playlist_markers
from konkikai.web.request_body import json_object

logger = logging.getLogger(__name__)

try:
    import aniparse as _aniparse

    ANIPARSE_AVAILABLE = True
except ImportError:  # pragma: no cover
    _aniparse = None  # type: ignore[assignment]
    ANIPARSE_AVAILABLE = False

# Hard cap so a huge Syncplay list cannot DoS the process in one request
MAX_BATCH = 200


def _basename(raw: str) -> str:
    """Filename only — never feed a full URL to aniparse."""
    raw = unquote((raw or "").strip())
    if not raw:
        return ""
    low = raw.lower()
    if low.startswith(("http://", "https://", "ftp://")) or "://" in raw:
        try:
            from urllib.parse import urlparse

            path = urlparse(raw).path
            return Path(unquote(path)).name
        except Exception:
            return Path(raw.replace(chr(92), "/")).name
    # user:pass@host/dir/file.mkv
    if "@" in raw:
        return Path(raw.replace(chr(92), "/")).name
    return Path(raw.replace(chr(92), "/")).name


def _confidence(parsed: dict[str, Any]) -> float | None:
    for key in ("_confidence", "confidence", "score", "probability"):
        val = parsed.get(key)
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, dict):
            for sub in ("overall", "total", "value"):
                if isinstance(val.get(sub), (int, float)):
                    return float(val[sub])
    return None


def revision() -> int:
    """Changes whenever a parse result can change: with the rules, the configured or derived titles.

    Each part only grows, so their sum changes whenever one of them does.
    """
    return name_rules.revision() + series_titles.revision()


# One aniparse instance per revision of the configured titles, built on demand:
# indexing the titles happens once per instance, not per parse.
# aniparse's own `parse()` shares one instance across calls as well.
_parser_lock = threading.Lock()
_parser: tuple[int, Any] | None = None


def _parser_for(rev: int) -> Any:
    """The parser of the configured titles of `rev`, or of newer ones if they changed since."""
    global _parser
    with _parser_lock:
        if _parser is None or _parser[0] != rev:
            current_rev, titles = series_titles.configured()
            _parser = (current_rev, _aniparse.Aniparse(titles=list(titles) or None))
        return _parser[1]


# The parser of the configured and the derived titles, for names without an episode.
# It is built outside `_fallback_lock`, as reading the derived titles calls into the catalog,
# whose lock may be held by a caller of `_parse_cached`; two threads may build one at once.
_fallback_lock = threading.Lock()
_fallback_parser: tuple[tuple[int, int], Any] | None = None


def _fallback_parser_for(rev: int, derived_rev: int) -> Any:
    """The fallback parser of these revisions, or of newer titles if they changed since."""
    global _fallback_parser
    with _fallback_lock:
        if _fallback_parser is not None and _fallback_parser[0] == (rev, derived_rev):
            return _fallback_parser[1]
    current_rev, titles = series_titles.configured()
    current_derived_rev, derived = series_titles.derived()
    parser = _aniparse.Aniparse(titles=[*titles, *derived])
    with _fallback_lock:
        _fallback_parser = ((current_rev, current_derived_rev), parser)
    return parser


def _parse_cached(name: str) -> dict[str, Any] | None:
    """Parse `name` after the file name rules with the configured series titles.

    Only when that finds no episode, the titles of the AniList catalog are added,
    and that result is used if it has an episode,
    so they never change a name that has one.
    Cached by the rewritten name and the revisions of the titles.
    """
    rewritten = name_rules.apply(name)
    rev, _ = series_titles.configured()
    parsed = _parse_name(rewritten, rev)
    if not ANIPARSE_AVAILABLE or not rewritten or _first_episode(parsed) is not None:
        return parsed
    derived_rev, derived = series_titles.derived()
    if not derived:
        return parsed
    fallback = _parse_fallback(rewritten, rev, derived_rev)
    return fallback if _first_episode(fallback) is not None else parsed


@lru_cache(maxsize=2048)
def _parse_name(name: str, rev: int) -> dict[str, Any] | None:
    if not ANIPARSE_AVAILABLE or not name:
        return None
    return _parse_with(_parser_for(rev), name)


@lru_cache(maxsize=2048)
def _parse_fallback(name: str, rev: int, derived_rev: int) -> dict[str, Any] | None:
    """The parse with the derived titles added; `None` when their parser cannot be built."""
    try:
        parser = _fallback_parser_for(rev, derived_rev)
    except Exception as e:
        rate_limit.warning(
            "aniparse-fallback", "aniparse rejected the derived series titles: %s", e, logger=logger
        )
        return None
    return _parse_with(parser, name)


def _parse_with(parser: Any, name: str) -> dict[str, Any] | None:
    try:
        result = parser.parse(name)
        if result is None:
            return None
        if hasattr(result, "to_dict"):
            return result.to_dict()  # type: ignore[no-any-return]
        if isinstance(result, dict):
            return result
        if hasattr(result, "__dict__"):
            return dict(result.__dict__)
    except Exception as e:
        rate_limit.warning("aniparse", "aniparse failed for %r: %s", name, e, logger=logger)
    return None


def episode_number(name: str) -> int | None:
    """The regular episode aniparse reads from the first series of a file name, if any."""
    return regular_episode(_parse_cached(_basename(name)))


def regular_episode(parsed: dict[str, Any] | None) -> int | None:
    """The first episode number of the first series, `None` for a special."""
    if is_special(parsed):
        return None
    return _first_episode(parsed)


def _first_episode(parsed: dict[str, Any] | None) -> int | None:
    """The first episode number of the first series of a parse result when it is a whole number from 1."""
    number = _raw_episode(_first_series(parsed))
    if number is None or number < 1:
        return None
    if isinstance(number, float):
        return int(number) if number.is_integer() else None
    return number


def _raw_episode(series: dict[str, Any]) -> int | float | None:
    return _number((_first_entry(series, "episode") or {}).get("number"))


def _number(value: Any) -> int | float | None:
    """`value` if it is a number; a bool is an int in Python, but never a number here."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return value


def _content_type(series: dict[str, Any]) -> tuple[str, int | float | None] | None:
    """The identifier and own number of the first content type (NCOP, NCED 2, Preview 5), if any."""
    entry = _first_entry(series, "content_type") or {}
    identifier = _stripped(entry.get("identifier"))
    if identifier is None:
        return None
    return identifier, _number(entry.get("number"))


def _type(series: dict[str, Any]) -> str | None:
    value = _stripped(series.get("type"))
    return value.lower() if value else None


_TYPE_LABELS = {"sp": "SP", "special": "Special", "ova": "OVA", "oad": "OAD", "ona": "ONA"}


def is_special(parsed: dict[str, Any] | None) -> bool:
    """Whether a parse result is a special episode, which never counts as an episode of its series.

    That is an `sp` or `special` type, a content type such as NCOP without a whole episode,
    or an episode number that is not a whole number from 1, such as 0 or 12.5.
    A content type next to a whole episode is a tag on a regular episode.
    """
    series = _first_series(parsed)
    if _type(series) in {"sp", "special"}:
        return True
    if _first_episode(parsed) is not None:
        return False
    return _content_type(series) is not None or _raw_episode(series) is not None


def episode_kind(parsed: dict[str, Any] | None) -> str | None:
    """The kind of a special or of an OVA, OAD or ONA file, such as `NCED 2` or `SP 1`.

    `None` for a regular episode, also for one tagged with a content type.
    """
    series = _first_series(parsed)
    kind = _type(series)
    raw = _raw_episode(series)
    if kind in {"sp", "special"}:
        return _labelled(_TYPE_LABELS[kind], raw)
    type_label = _TYPE_LABELS[kind] if kind in {"ova", "oad", "ona"} else None
    if _first_episode(parsed) is not None:
        return type_label
    content_type = _content_type(series)
    if content_type is not None:
        return _labelled(*content_type)
    if raw is not None:
        return _labelled(type_label or "Episode", raw)
    return type_label


def _tag(parsed: dict[str, Any] | None) -> str | None:
    """The content type of a regular episode, such as `NCOP` of `03 (NCOP)`."""
    content_type = _content_type(_first_series(parsed))
    if content_type is None or _first_episode(parsed) is None:
        return None
    return content_type[0]


def _labelled(label: str, number: int | float | None) -> str:
    if number is None:
        return label
    if isinstance(number, float) and number.is_integer():
        number = int(number)
    return f"{label} {number}"


def display_of(parsed: dict[str, Any] | None) -> dict[str, Any] | None:
    """The fields the UI shows for a parse result, or `None` when it has nothing to show.

    The title is the series title with its year and a season from 2 on,
    as aniparse splits "Pocket Monsters (2023)" into title and year,
    and the year tells remakes apart, as AniList names those entries.
    The episode is the one `episode_number` reads, so the label matches the AniList progress;
    a special has none.
    The kind names a special (`episode_kind`), the type of an OVA, OAD or ONA file,
    or the tag of a regular episode, such as `NCOP` of `03 (NCOP)`.
    """
    series = _first_series(parsed)
    episode = _first_entry(series, "episode") or {}
    series_title = _stripped(series.get("title"))
    episode_title = _stripped(episode.get("title"))
    number = regular_episode(parsed)
    kind = episode_kind(parsed) or _tag(parsed)
    if not series_title and not episode_title and number is None and kind is None:
        return None
    year = _first_int(series, "year")
    title = None
    if series_title:
        title = _with_season(_with_year(series_title, year), _first_int(series, "season"))
        if episode_title in (series_title, title):
            episode_title = None
    return {
        "title": title,
        "episode": number,
        "episodeTitle": episode_title,
        "year": year,
        "kind": kind,
    }


def playlist_displays(entries: list[str]) -> dict[str, dict[str, Any] | None]:
    """The display fields of the playlist entries, keyed by entry.

    Platform URLs and markers have no key.
    """
    return {
        entry: display_of(_parse_cached(_basename(entry)))
        for entry in entries
        if not resolve_title.is_platform_url(entry) and not playlist_markers.is_marker(entry)
    }


def _first_series(parsed: dict[str, Any] | None) -> dict[str, Any]:
    series = (parsed or {}).get("series")
    if not isinstance(series, list) or not series or not isinstance(series[0], dict):
        return {}
    return series[0]


def _first_entry(series: dict[str, Any], key: str) -> dict[str, Any] | None:
    entries = series.get(key)
    if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
        return None
    return entries[0]


def _first_int(series: dict[str, Any], key: str) -> int | None:
    """The number of the first `key` entry; a bool is an int in Python, but never a number here."""
    number = (_first_entry(series, key) or {}).get("number")
    if not isinstance(number, int) or isinstance(number, bool):
        return None
    return number


def _stripped(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _with_year(title: str, year: int | None) -> str:
    return title if year is None else f"{title} ({year})"


_ENDS_WITH_SEASON = re.compile(r"\bS\d+\s*$", re.IGNORECASE)


def _with_season(title: str, season: int | None) -> str:
    if season is None or season <= 1 or _ENDS_WITH_SEASON.search(title):
        return title
    return f"{title} S{season}"


def _entry_for(name: str) -> dict[str, Any]:
    parsed = _parse_cached(name)
    return {
        "name": name,
        "parsed": parsed,
        "confidence": _confidence(parsed or {}),
        "display": display_of(parsed),
    }


def register_parse_media(app: Flask) -> None:
    @app.get("/api/parse_media")
    def parse_media_get():
        if not ANIPARSE_AVAILABLE:
            return (
                jsonify(
                    {
                        "available": False,
                        "error": "aniparse not installed",
                        "hint": "pip install aniparse",
                    }
                ),
                501,
            )

        raw = request.args.get("name") or request.args.get("path") or ""
        name = _basename(raw)
        if not name:
            return (
                jsonify(
                    {
                        "available": True,
                        "error": "name required (local filename, not a URL)",
                    }
                ),
                400,
            )

        return jsonify({"available": True, **_entry_for(name)})

    @app.post("/api/parse_media")
    def parse_media_post():
        if not ANIPARSE_AVAILABLE:
            return (
                jsonify(
                    {
                        "available": False,
                        "error": "aniparse not installed",
                        "hint": "pip install aniparse",
                    }
                ),
                501,
            )

        body = json_object()
        raw_list = body.get("names") or body.get("paths") or []
        if not isinstance(raw_list, list):
            return jsonify({"available": True, "error": "names must be a list"}), 400

        results: dict[str, Any] = {}
        seen: set[str] = set()
        for raw in raw_list[:MAX_BATCH]:
            if not isinstance(raw, str):
                continue
            name = _basename(raw)
            if not name or name in seen:
                continue
            seen.add(name)
            # Key by the basename we actually parsed (frontend maps source → basename)
            results[name] = _entry_for(name)

        return jsonify(
            {
                "available": True,
                "results": results,
                "count": len(results),
                "truncated": len(raw_list) > MAX_BATCH,
            }
        )

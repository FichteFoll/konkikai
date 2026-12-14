"""
Optional aniparse integration for konkikai.

    from konkikai.media.parse import register_parse_media
    register_parse_media(app)

GET  /api/parse_media?name=<basename>
POST /api/parse_media  JSON { "names": ["a.mkv", "b.mkv", ...] }
  - Local filenames only (URLs rejected).
  - If aniparse is missing → 501 { "available": false }.
  - Batch response: { available, results: { "<basename>": { name, parsed, confidence } } }

The user's file name rules (`name_rules`) rewrite every name before aniparse sees it,
and aniparse gets the configured series titles (`series_titles`) with the rewritten name;
results stay keyed by the original basename.

Frontend owns display decisions (series title, EP label, sub fields).
"""

from __future__ import annotations

import logging
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from flask import Flask, jsonify, request

from konkikai.logutil import rate_limit
from konkikai.media import name_rules, series_titles
from konkikai.web.request_body import json_object

logger = logging.getLogger(__name__)

try:
    import aniparse as _aniparse

    ANIPARSE_AVAILABLE = True
except ImportError:  # pragma: no cover
    _aniparse = None  # type: ignore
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
            name = Path(unquote(path)).name
            return name
        except Exception:
            return Path(raw.replace(chr(92), "/")).name
    # user:pass@host/dir/file.mkv
    if "@" in raw:
        return Path(raw.replace(chr(92), "/")).name
    name = Path(raw.replace(chr(92), "/")).name
    return name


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
    """Changes whenever a parse result can change: with the file name rules or the series titles.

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


def _parse_cached(name: str) -> dict[str, Any] | None:
    """Parse `name` after the file name rules with the configured series titles.

    Cached by the rewritten name and the revision of the titles.
    """
    rev, _ = series_titles.configured()
    return _parse_name(name_rules.apply(name), rev)


@lru_cache(maxsize=2048)
def _parse_name(name: str, rev: int) -> dict[str, Any] | None:
    if not ANIPARSE_AVAILABLE or not name:
        return None
    try:
        result = _parser_for(rev).parse(name)
        if result is None:
            return None
        if hasattr(result, "to_dict"):
            return result.to_dict()  # type: ignore[no-any-return]
        if isinstance(result, dict):
            return result
        if hasattr(result, "__dict__"):
            return dict(result.__dict__)
    except Exception as e:  # noqa: BLE001
        rate_limit.warning("aniparse", "aniparse failed for %r: %s", name, e, logger=logger)
    return None


def episode_number(name: str) -> int | None:
    """The first episode number aniparse reads from the first series of a file name, if any."""
    return _first_episode(_parse_cached(_basename(name)))


def _first_episode(parsed: dict[str, Any] | None) -> int | None:
    """The first episode number of the first series of a parse result, if any."""
    if not parsed:
        return None
    series = parsed.get("series")
    if not isinstance(series, list) or not series or not isinstance(series[0], dict):
        return None
    episodes = series[0].get("episode")
    if not isinstance(episodes, list) or not episodes or not isinstance(episodes[0], dict):
        return None
    number = episodes[0].get("number")
    if not isinstance(number, int) or number < 1:
        return None
    return number


def _entry_for(name: str) -> dict[str, Any]:
    parsed = _parse_cached(name)
    return {
        "name": name,
        "parsed": parsed,
        "confidence": _confidence(parsed or {}),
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

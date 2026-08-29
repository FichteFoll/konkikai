"""
Optional aniparse integration for PlayerCTL-Web.

GET /api/parse_media?name=<basename or path>
  - Never intended for https:// URLs with credentials (frontend strips those first).
  - If aniparse is missing → 501 { "available": false }.
  - Returns the full aniparse dict under "parsed" plus a coarse "confidence" hint
    when the library exposes one.

Frontend owns display decisions (series title truncation, EP label, sub fields).
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from flask import Flask, jsonify, request

logger = logging.getLogger(__name__)

try:
    import aniparse as _aniparse

    ANIPARSE_AVAILABLE = True
except ImportError:  # pragma: no cover
    _aniparse = None  # type: ignore
    ANIPARSE_AVAILABLE = False


def _basename(raw: str) -> str:
    raw = unquote((raw or "").strip())
    # Reject obvious URLs — frontend should not send these; belt-and-suspenders.
    low = raw.lower()
    if low.startswith(("http://", "https://", "ftp://")):
        return ""
    if "://" in raw or raw.startswith("//"):
        return ""
    name = Path(raw.replace("\\", "/")).name
    return name


def _confidence(parsed: dict[str, Any]) -> float | None:
    """Best-effort confidence extraction across aniparse versions."""
    for key in ("_confidence", "confidence", "score", "probability"):
        val = parsed.get(key)
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, dict):
            # nested aggregate
            for sub in ("overall", "total", "value"):
                if isinstance(val.get(sub), (int, float)):
                    return float(val[sub])
    return None


@lru_cache(maxsize=512)
def _parse_cached(name: str) -> dict[str, Any] | None:
    if not ANIPARSE_AVAILABLE or not name:
        return None
    try:
        result = _aniparse.parse(name)
        if result is None:
            return None
        if hasattr(result, "to_dict"):
            return result.to_dict()  # type: ignore[no-any-return]
        if isinstance(result, dict):
            return result
        # dataclass / object fallback
        if hasattr(result, "__dict__"):
            return dict(result.__dict__)
    except Exception as e:  # noqa: BLE001
        logger.debug("aniparse failed for %r: %s", name, e)
    return None


def register_parse_media(app: Flask) -> None:
    @app.get("/api/parse_media")
    def parse_media():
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

        parsed = _parse_cached(name)
        return jsonify(
            {
                "available": True,
                "name": name,
                "parsed": parsed,
                "confidence": _confidence(parsed or {}),
            }
        )

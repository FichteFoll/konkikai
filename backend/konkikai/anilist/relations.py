
"""erengy/anime-relations — episode redirects across multi-cour / continuous IDs.

Cached under XDG config for 1 week. Used so AniList matching, list status, and
progress updates agree on the media id that actually owns a given episode.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

RELATIONS_URL = (
    "https://raw.githubusercontent.com/erengy/anime-relations/master/anime-relations.txt"
)
CACHE_TTL = 7 * 24 * 3600  # 1 week
_USER_AGENT = "PlayerCTL-Web/1.0 (anime-relations)"

_lock = threading.RLock()
# List of (src_al, src_lo, src_hi, dst_al, dst_lo, dst_hi)
_rules: list[tuple[int, int, int, int, int, int]] = []
_loaded_at = 0.0
_version = ""
# After a failed load without any rules, wait before downloading again:
# every `redirect` would otherwise block on the 30s download under `_lock`.
_RETRY_AFTER_FAILURE_S = 300.0
_retry_at = 0.0

_RULE_RE = re.compile(
    r"""
    ^-\s*
    (?P<smal>[0-9?]+)\|(?P<skitsu>[0-9?]+)\|(?P<sal>[0-9?]+)
    :(?P<sep>[0-9]+(?:-[0-9?]+)?)
    \s*->\s*
    (?P<dmal>[0-9?~]+)\|(?P<dkitsu>[0-9?~]+)\|(?P<dal>[0-9?~]+)
    :(?P<dep>[0-9]+(?:-[0-9?]+)?)
    (?P<bang>!)?
    \s*$
    """,
    re.VERBOSE,
)


def _config_dir() -> Path:
    import os

    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    d = base / "playerctl-web"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_path() -> Path:
    return _config_dir() / "anime-relations.txt"


# Upper bound of an open-ended range such as `13-?` (a still airing sequel).
_OPEN_END = 10**9


def _parse_ep_range(s: str) -> tuple[int, int]:
    if "-" in s:
        a, b = s.split("-", 1)
        lo, hi = int(a), (_OPEN_END if b == "?" else int(b))
        if hi < lo:
            lo, hi = hi, lo
        return lo, hi
    n = int(s)
    return n, n


def _parse_id(s: str, fallback: int | None = None) -> int | None:
    s = (s or "").strip()
    if not s or s == "?":
        return None
    if s == "~":
        return fallback
    try:
        return int(s)
    except ValueError:
        return None


def _parse_rules(text: str) -> list[tuple[int, int, int, int, int, int]]:
    rules: list[tuple[int, int, int, int, int, int]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("::") or line.startswith("- version") or line.startswith("- last_modified"):
            continue
        m = _RULE_RE.match(line)
        if not m:
            continue
        sal = _parse_id(m.group("sal"))
        if sal is None:
            continue
        dal = _parse_id(m.group("dal"), fallback=sal)
        if dal is None:
            continue
        src_lo, src_hi = _parse_ep_range(m.group("sep"))
        dst_lo, dst_hi = _parse_ep_range(m.group("dep"))
        rules.append((sal, src_lo, src_hi, dal, dst_lo, dst_hi))
        # "!" → also identity rule on destination range (Taiga shorthand)
        if m.group("bang"):
            rules.append((dal, dst_lo, dst_hi, dal, dst_lo, dst_hi))
    return rules


def _download() -> str | None:
    req = urllib.request.Request(
        RELATIONS_URL,
        headers={"User-Agent": _USER_AGENT, "Accept": "text/plain"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        logger.warning("anime-relations download failed: %s", e)
        return None


def ensure_loaded(*, force: bool = False) -> None:
    global _rules, _loaded_at, _version, _retry_at
    with _lock:
        now = time.time()
        if not force and _rules and (now - _loaded_at) < CACHE_TTL:
            return
        if not force and now < _retry_at:
            return
        path = _cache_path()
        text: str | None = None
        # Use file if fresh
        if not force and path.is_file():
            age = now - path.stat().st_mtime
            if age < CACHE_TTL:
                try:
                    text = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    text = None
        if text is None:
            text = _download()
            if text:
                try:
                    path.write_text(text, encoding="utf-8")
                except OSError as e:
                    logger.warning("anime-relations cache write failed: %s", e)
            elif path.is_file():
                try:
                    text = path.read_text(encoding="utf-8")
                    logger.info("anime-relations using stale cache (download failed)")
                except (OSError, UnicodeDecodeError):
                    text = None
        if not text:
            if not _rules:
                logger.warning("anime-relations unavailable")
            _retry_at = now + _RETRY_AFTER_FAILURE_S
            return
        _rules = _parse_rules(text)
        _loaded_at = now
        vm = re.search(r"- version:\s*(\S+)", text)
        _version = vm.group(1) if vm else ""
        logger.info(
            "anime-relations loaded rules=%s version=%s",
            len(_rules),
            _version or "?",
        )


def _map_range(
    episode: int, src_lo: int, src_hi: int, dst_lo: int, dst_hi: int
) -> int:
    src_span = src_hi - src_lo
    dst_span = dst_hi - dst_lo
    if src_span <= 0:
        return dst_lo
    offset = episode - src_lo
    if src_hi == _OPEN_END or dst_hi == _OPEN_END:
        return min(dst_hi, dst_lo + offset)
    if dst_span <= 0:
        return dst_lo
    dest_ep = dst_lo + int(round(offset * (dst_span / src_span)))
    return max(dst_lo, min(dst_hi, dest_ep))


def redirect(anilist_id: int, episode: int) -> tuple[int, int]:
    """Map (mediaId, episode) through relation rules. Identity if no rule matches.

    Handles both:
    - Source continuous id (Teekyuu 15125 ep79 → Teekyuu 7 21513 ep7)
    - Dest id with continuous episode still on the label (21513 ep79 → 21513 ep7)
    """
    if not isinstance(anilist_id, int) or anilist_id < 1:
        return anilist_id, episode
    if not isinstance(episode, int) or episode < 1:
        return anilist_id, episode
    ensure_loaded()
    with _lock:
        rules = list(_rules)

    # 1) Forward: this id is the relation source
    for sal, src_lo, src_hi, dal, dst_lo, dst_hi in rules:
        if sal != anilist_id:
            continue
        if episode < src_lo or episode > src_hi:
            continue
        dest_ep = _map_range(episode, src_lo, src_hi, dst_lo, dst_hi)
        if dal != anilist_id or dest_ep != episode:
            logger.debug(
                "anime-relations %s ep%s → %s ep%s",
                anilist_id,
                episode,
                dal,
                dest_ep,
            )
        return dal, dest_ep

    # 2) Continuous numbering left on a destination media id (matched S7, label E79)
    for sal, src_lo, src_hi, dal, dst_lo, dst_hi in rules:
        if dal != anilist_id:
            continue
        if episode < src_lo or episode > src_hi:
            continue
        # Episode is continuous; map to local number on this same media
        dest_ep = _map_range(episode, src_lo, src_hi, dst_lo, dst_hi)
        if dest_ep != episode:
            logger.debug(
                "anime-relations %s ep%s → %s ep%s (continuous→local)",
                anilist_id,
                episode,
                anilist_id,
                dest_ep,
            )
        return anilist_id, dest_ep

    return anilist_id, episode


def stats() -> dict[str, Any]:
    ensure_loaded()
    with _lock:
        return {
            "rules": len(_rules),
            "version": _version,
            "loadedAt": _loaded_at,
            "cachePath": str(_cache_path()),
        }

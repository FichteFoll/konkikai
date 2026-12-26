"""
Folder listing of the SFTP browse tab.

Interactive browse lists one SFTP directory at a time (user navigation only).
Folder listings are cached for ``LIST_CACHE_TTL_S`` per server and folder;
``GET /api/ftp/list?refresh=1`` discards the whole cache before listing.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from konkikai.media.sftp import connection

logger = logging.getLogger(__name__)


LIST_CACHE_TTL_S = 600.0

# (hostname, port, normalized path) -> (time.monotonic() at listing, listing).
# Never held together with `connection._session_lock`.
_list_cache: dict[tuple[str, int, str], tuple[float, dict[str, Any]]] = {}
_list_cache_lock = threading.Lock()


def _cached_listing(key: tuple[str, int, str]) -> dict[str, Any] | None:
    with _list_cache_lock:
        hit = _list_cache.get(key)
        if hit is None:
            return None
        listed_at, result = hit
        # Strict, so that a TTL of 0 never hits even when the clock has not advanced.
        if time.monotonic() - listed_at < LIST_CACHE_TTL_S:
            return result
        del _list_cache[key]
        return None


def _listing_copy(listing: dict[str, Any], *, cached: bool) -> dict[str, Any]:
    """Copy `listing` down to its entries, so that callers cannot change the cached one."""
    return {**listing, "entries": [dict(e) for e in listing["entries"]], "cached": cached}


def clear() -> None:
    """Discard the cached listings of all folders."""
    with _list_cache_lock:
        _list_cache.clear()
    logger.debug("SFTP list cache cleared")


def list_dir(path: str = "/", *, refresh: bool = False) -> dict:
    """List one SFTP directory (non-recursive), from the cache unless it expired.

    `refresh` discards the cached listings of all folders first.
    """
    target = connection.normalize_path(path)
    if refresh:
        clear()
    key = (connection.server_hostname(), connection.server_port(), target)
    cached = _cached_listing(key)
    if cached is not None:
        logger.debug("SFTP list cache hit path=%s", target)
        return _listing_copy(cached, cached=True)
    result = _list_sftp_dir(target)
    with _list_cache_lock:
        _list_cache[key] = (time.monotonic(), result)
    return _listing_copy(result, cached=False)


def _list_sftp_dir(target: str) -> dict[str, Any]:
    import stat as stat_mod

    def list_with(sftp) -> dict:
        remote = "." if target == "/" else target.lstrip("/")
        try:
            attrs = sftp.listdir_attr(remote or ".")
        except FileNotFoundError:
            attrs = sftp.listdir_attr(target)
        entries: list[dict[str, str]] = []
        for a in attrs:
            name = a.filename
            if not name or name in {".", ".."} or name.startswith("."):
                continue
            is_dir = bool(a.st_mode and stat_mod.S_ISDIR(a.st_mode))
            entries.append({"name": name, "type": "dir" if is_dir else "file"})
        dirs = sorted(
            (e for e in entries if e["type"] == "dir"),
            key=lambda e: e["name"].casefold(),
        )
        files = sorted(
            (e for e in entries if e["type"] == "file"),
            key=lambda e: e["name"].casefold(),
        )
        max_entries = 2000
        combined = dirs + files
        truncated = len(combined) > max_entries
        combined = combined[:max_entries]
        logger.debug("SFTP list ok path=%s entries=%d", target, len(combined))
        return {
            "ok": True,
            "path": target,
            "entries": combined,
            "truncated": truncated,
        }

    return connection.with_sftp(list_with)

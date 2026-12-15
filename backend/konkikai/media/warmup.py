"""
Prepare the next playlist item while the current one is still playing.

- Found local files: posix_fadvise(WILLNEED) + a small read to start disk readahead.
- Missing (red) files: request a media-directory rescan; if the file appears,
  warm it up once found.

Separators are never prepared.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

from konkikai.media import library

logger = logging.getLogger(__name__)

# Seconds before EOF to start preparing the next item (named constant on purpose).
PREPARE_NEXT_S = 25.0
# How much of the file to hint/read (enough to open demuxer + first cluster).
_WARM_BYTES = 32 * 1024 * 1024
_READ_CHUNK = 4 * 1024 * 1024

_lock = threading.Lock()
_warmed: set[str] = set()  # lowercased basenames already warmed this session
_pending_after_scan: set[str] = set()
_last_prepare_key: str | None = None
_last_prepare_at = 0.0


def _is_separator(path: str) -> bool:
    return bool(path and path.lstrip().startswith("-" * 10))


def _basename(path_or_name: str) -> str:
    s = (path_or_name or "").strip().replace("\\", "/")
    if not s or "://" in s:
        return s
    return s.rsplit("/", 1)[-1]


def resolve_local_path(name_or_path: str) -> Path | None:
    """Resolve a playlist entry to an existing local file under media roots."""
    s = (name_or_path or "").strip()
    if not s or _is_separator(s) or "://" in s:
        return None
    p = Path(s)
    if p.is_file():
        return p.resolve()
    base = _basename(s)
    try:
        hit = library.lookup({base}).get(base.lower())
    except Exception:
        return None
    if hit is None or not hit.path.is_file():
        return None
    return hit.path.resolve()


def warm_file(path: Path) -> None:
    """Advise the kernel we will need the start of this file soon."""
    try:
        path = path.resolve()
        if not path.is_file():
            return
        size = path.stat().st_size
        n = min(size, _WARM_BYTES)
        started = time.monotonic()
        with Path(path).open("rb") as f:
            fd = f.fileno()
            try:
                os.posix_fadvise(fd, 0, n, os.POSIX_FADV_WILLNEED)
            except (AttributeError, OSError) as e:
                logger.debug("posix_fadvise unavailable: %s", e)
            # Force a real read — fadvise is advisory and some FS ignore it.
            try:
                f.read(min(n, _READ_CHUNK))
            except OSError as e:
                logger.warning("warmup read failed: %s", e)
        logger.info(
            "warmed %s (%s MB hint) in %.1f s",
            path.name,
            max(1, n // (1024 * 1024)),
            time.monotonic() - started,
        )
    except OSError as e:
        logger.warning("warm_file failed: %s", e)


def request_rescan_for(name_or_path: str, *, reason: str = "", force: bool = False) -> None:
    """Ask for a media-dir rescan and queue warmup if the name appears later."""
    if _is_separator(name_or_path):
        return
    base = _basename(name_or_path)
    if not base:
        return
    with _lock:
        _pending_after_scan.add(base.lower())
    try:
        from konkikai.media import browser as media_browser

        media_browser.request_rescan(reason=reason or f"missing:{base}", force=force)
    except Exception as e:
        logger.warning("rescan request failed: %s", e)


def on_rescan_finished(index: set[str]) -> None:
    """Called after basename index rebuild — warm any pending names now present."""
    with _lock:
        pending = list(_pending_after_scan)
    for base_l in pending:
        if base_l in index:
            path = resolve_local_path(base_l)
            if path:
                warm_file(path)
                with _lock:
                    _warmed.add(base_l)
                    _pending_after_scan.discard(base_l)
                    logger.info("post-rescan found+warmed %s", base_l)


def _refresh_anilist_for_prepare(name_or_path: str, *, reason: str) -> None:
    """Refresh the AniList list collection of every enabled account (one GraphQL request each).

    Runs in a daemon thread from prepare_playlist_item so disk warmup stays fast.
    A collection younger than ``PREPARE_MAX_AGE_S`` is reused.
    """
    try:
        from konkikai.anilist import sessions
        from konkikai.anilist import sync as anilist_sync
        from konkikai.anilist import user_lists as anilist_user_lists

        # Prefer accounts that are actively receiving progress updates.
        user_ids = sessions.enabled_accounts()
        if not user_ids:
            return
        for uid in user_ids:
            browser = sessions.pick_browser(uid)
            if not browser:
                continue
            sess = sessions.get_browser(browser)
            token = (sess or {}).get("access_token")
            if not token:
                continue
            rows = anilist_user_lists.rows(
                uid,
                str(token),
                anilist_sync._graphql,
                max_age=anilist_user_lists.PREPARE_MAX_AGE_S,
            )
            if rows is None:
                logger.debug(
                    "prepare anilist collection failed user=%s reason=%s",
                    uid,
                    reason or "-",
                )
                continue
            logger.debug(
                "prepare anilist list refreshed user=%s (%s) for %r",
                uid,
                reason or "-",
                _basename(name_or_path),
            )
    except Exception as e:
        logger.debug("prepare anilist refresh failed: %s", e)


def prepare_playlist_item(name_or_path: str, *, reason: str = "") -> None:
    """Rescan and/or warm a single playlist entry (manual select or impending next)."""
    if not name_or_path or _is_separator(name_or_path):
        return
    if "://" in name_or_path:
        return
    base = _basename(name_or_path)
    base_l = base.lower()
    key = f"{reason}:{base_l}"
    global _last_prepare_key, _last_prepare_at
    now = time.monotonic()
    with _lock:
        if key == _last_prepare_key and now - _last_prepare_at < 10.0:
            logger.debug(
                "prepare %r (%s) skipped, prepared %.0f s ago",
                base,
                reason or "-",
                now - _last_prepare_at,
            )
            return
        _last_prepare_key = key
        _last_prepare_at = now
        already = base_l in _warmed

    # Always schedule an AniList list refresh on prepare (next-ep warmup / select).
    # Debounced by the prepare key above so we do not spam GraphQL.
    threading.Thread(
        target=_refresh_anilist_for_prepare,
        args=(name_or_path,),
        kwargs={"reason": reason},
        name="anilist-prepare-refresh",
        daemon=True,
    ).start()

    path = resolve_local_path(name_or_path)
    if path is not None:
        if already:
            logger.debug("prepare %r (%s) skipped, already warmed", base, reason or "-")
            return
        warm_file(path)
        with _lock:
            _warmed.add(base_l)
        return

    # Missing → force rescan (manual/auto switch to red file); warmup when found
    logger.info("prepare missing %r (%s) — rescanning media dirs", base, reason or "-")
    request_rescan_for(name_or_path, reason=reason, force=True)


def maybe_prepare_next(
    *,
    playlist: list[str],
    index: int | None,
    position: float | None,
    duration: float | None,
    paused: bool,
) -> None:
    """If within PREPARE_NEXT_S of EOF, prepare playlist[index+1]."""
    if paused or not playlist or not isinstance(index, int):
        return
    if position is None or duration is None or duration <= 0:
        return
    remaining = float(duration) - float(position)
    if remaining > PREPARE_NEXT_S or remaining < 0:
        return
    nxt = index + 1
    if nxt >= len(playlist):
        logger.debug("next-item warmup: %d is the last playlist entry", index)
        return
    item = playlist[nxt]
    if _is_separator(item):
        logger.debug("next-item warmup: entry %d is a separator", nxt)
        return
    if "://" in item:
        logger.debug("next-item warmup: entry %d is a URL", nxt)
        return
    prepare_playlist_item(item, reason=f"next-in-{remaining:.0f}s")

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
    from playerctl_web import media_browser

    s = (name_or_path or "").strip()
    if not s or _is_separator(s) or "://" in s:
        return None
    p = Path(s)
    if p.is_file():
        return p.resolve()
    base = _basename(s)
    # Prefer basename index + walk roots for a match
    try:
        roots = media_browser._load_roots()
    except Exception:
        return None
    base_l = base.lower()
    for root in roots:
        try:
            for dirpath, _dns, fnames in os.walk(root):
                for fn in fnames:
                    if fn.lower() == base_l:
                        full = Path(dirpath) / fn
                        if full.is_file():
                            return full.resolve()
        except OSError:
            continue
    return None


def is_local_missing(name_or_path: str) -> bool:
    """True when entry looks local and is not found under media roots."""
    s = (name_or_path or "").strip()
    if not s or _is_separator(s) or "://" in s or "@" in s:
        return False
    if Path(s).is_file():
        return False
    from playerctl_web import media_browser

    base = _basename(s).lower()
    if not base:
        return False
    try:
        index = media_browser._basename_index()
        return base not in index
    except Exception:
        return resolve_local_path(s) is None


def warm_file(path: Path) -> None:
    """Advise the kernel we will need the start of this file soon."""
    try:
        path = path.resolve()
        if not path.is_file():
            return
        size = path.stat().st_size
        n = min(size, _WARM_BYTES)
        with open(path, "rb") as f:
            fd = f.fileno()
            try:
                os.posix_fadvise(fd, 0, n, os.POSIX_FADV_WILLNEED)
            except (AttributeError, OSError) as e:
                logger.debug("posix_fadvise unavailable: %s", e)
            # Force a real read — fadvise is advisory and some FS ignore it.
            try:
                f.read(min(n, _READ_CHUNK))
            except OSError as e:
                logger.debug("warmup read failed: %s", e)
        logger.info("warmed %s (%s MB hint)", path.name, max(1, n // (1024 * 1024)))
    except OSError as e:
        logger.debug("warm_file failed: %s", e)


def request_rescan_for(name_or_path: str, *, reason: str = "") -> None:
    """Ask for a media-dir rescan and queue warmup if the name appears later."""
    if _is_separator(name_or_path):
        return
    base = _basename(name_or_path)
    if not base:
        return
    with _lock:
        _pending_after_scan.add(base.lower())
    try:
        from playerctl_web import media_browser
        media_browser.request_rescan(reason=reason or f"missing:{base}")
    except Exception as e:
        logger.debug("rescan request failed: %s", e)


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
            return
        _last_prepare_key = key
        _last_prepare_at = now
        already = base_l in _warmed

    path = resolve_local_path(name_or_path)
    if path is not None:
        if not already:
            warm_file(path)
            with _lock:
                _warmed.add(base_l)
        return

    # Missing → force rescan (manual/auto switch to red file); warmup when found
    logger.info("prepare missing %r (%s) — rescanning media dirs", base, reason or "-")
    try:
        from playerctl_web import media_browser
        media_browser.request_rescan(reason=reason or f"missing:{base}", force=True)
        request_rescan_for(name_or_path, reason=reason)  # queue warmup after scan
    except Exception:
        request_rescan_for(name_or_path, reason=reason)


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
        return
    item = playlist[nxt]
    if _is_separator(item):
        return
    prepare_playlist_item(item, reason=f"next-in-{remaining:.0f}s")

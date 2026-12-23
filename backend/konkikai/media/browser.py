"""
Drop into konkikai and register routes on the Flask app.

Media roots are `media.directories` of `config.toml`
(by default the download directory); roots that do not exist are skipped.

Security:
  - Listing is confined to those roots only.
  - ".." / absolute client paths / symlink escapes are rejected.
  - realpath must remain under the chosen root.

Usage in server.py:

    from konkikai.media.browser import register_media_browser
    register_media_browser(app)
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from flask import Flask, jsonify, request

from konkikai import config
from konkikai.media import library
from konkikai.web.request_body import json_object

MAX_ENTRIES = 500
# Cap returned hits only — walk every configured root fully (rclone-cached FS).
MAX_SEARCH_RESULTS = 400

_VIDEO_EXT = frozenset(
    {
        ".mkv",
        ".mp4",
        ".webm",
        ".avi",
        ".mov",
        ".m4v",
        ".wmv",
        ".flv",
        ".ts",
        ".m2ts",
        ".mpg",
        ".mpeg",
        ".ogv",
        ".3gp",
        ".vob",
    }
)


def is_video_filename(name: str) -> bool:
    """Whether a file name, path or URL names a video file; a URL's query is left out."""
    lower = name.lower()
    # Only a URL has a query: `?` is part of names such as `Gochuumon wa Usagi Desu ka??`.
    if "://" in lower:
        lower = lower.split("?", 1)[0]
    return lower.endswith(tuple(_VIDEO_EXT))


def _load_roots() -> list[Path]:
    roots: list[Path] = []
    seen: set[str] = set()
    for item in config.read_media_directories():
        try:
            resolved = Path(item).expanduser().resolve()
        except OSError:
            continue
        key = str(resolved)
        if key in seen:
            continue
        if resolved.is_dir():
            seen.add(key)
            roots.append(resolved)
    return roots


def _safe_join(root: Path, relative: str) -> Path | None:
    relative = (relative or "").replace("\\", "/").strip()
    if relative.startswith(("/", "~")):
        return None
    parts = [p for p in relative.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        return None
    candidate = root.joinpath(*parts) if parts else root
    try:
        resolved = candidate.resolve()
        root_resolved = root.resolve()
    except OSError:
        return None
    try:
        resolved.relative_to(root_resolved)
    except ValueError:
        return None
    return resolved


_BASENAME_SCANNING: bool = False
_BASENAME_SCAN_LOCK = threading.Lock()
_BASENAME_RESCAN_MIN_INTERVAL = 600.0  # seconds between forced rescans
_BASENAME_LAST_RESCAN_AT = 0.0
# Missing basenames from the last availability check; the UI polls that
# endpoint, so only a changed set is worth a log line.
_LAST_MISSING_BASES: frozenset[str] = frozenset()


def find_basename_paths(bases: set[str]) -> dict[str, str]:
    """Find files by basename under the media directories (same rules as mpv resolve).

    Answers from the shared index, see `library.lookup`. Returns {lowercased basename: path}.
    """
    return {key: str(f.path) for key, f in library.lookup(bases).items()}


def find_basename_path(base: str) -> str | None:
    """Single-name variant of `find_basename_paths`."""
    return next(iter(find_basename_paths({base or ""}).values()), None)


def request_rescan(*, reason: str = "", force: bool = False) -> bool:
    """Start a background rebuild of the media index if one is not already running.

    At most one full rescan per 10 minutes unless force=True.
    """
    global _BASENAME_SCANNING, _BASENAME_LAST_RESCAN_AT
    import logging
    import time as _time

    log = logging.getLogger(__name__)
    with _BASENAME_SCAN_LOCK:
        if _BASENAME_SCANNING:
            log.debug("rescan already running (%s)", reason)
            return False
        now = _time.monotonic()
        if (
            not force
            and _BASENAME_LAST_RESCAN_AT
            and now - _BASENAME_LAST_RESCAN_AT < _BASENAME_RESCAN_MIN_INTERVAL
        ):
            log.debug(
                "rescan skipped (%.0fs since last; need %.0fs) (%s)",
                now - _BASENAME_LAST_RESCAN_AT,
                _BASENAME_RESCAN_MIN_INTERVAL,
                reason,
            )
            return False
        _BASENAME_SCANNING = True
        _BASENAME_LAST_RESCAN_AT = now

    def _run():
        global _BASENAME_SCANNING
        try:
            log.info("media rescan started (%s)", reason or "-")
            # Readers keep the previous index while the walk runs.
            snap = library.snapshot(max_age_s=0.0)
            try:
                from konkikai.media.warmup import on_rescan_finished

                on_rescan_finished(set(snap.by_name))
            except Exception as e:
                log.warning("post-rescan warmup failed: %s", e)
            log.info("media rescan finished (%s names)", len(snap.by_name))
        finally:
            _BASENAME_SCANNING = False

    threading.Thread(target=_run, name="media-rescan", daemon=True).start()
    return True


def _log_missing_change(missing: set[str], index_size: int) -> None:
    global _LAST_MISSING_BASES
    import logging

    current = frozenset(missing)
    if current == _LAST_MISSING_BASES:
        return
    _LAST_MISSING_BASES = current
    log = logging.getLogger(__name__)
    if not current:
        log.debug("media available: all requested files found")
        return
    log.debug(
        "media available: %d not found under %s (index=%d): %s",
        len(current),
        [str(r) for r in _load_roots()],
        index_size,
        ", ".join(sorted(current, key=str.lower)),
    )


def register_media_browser(app: Flask) -> None:
    @app.get("/api/media/roots")
    def media_roots():
        roots = _load_roots()
        return jsonify(
            {
                "roots": [str(r) for r in roots],
                "config": str(config.config_path()),
            }
        )

    @app.get("/api/media/list")
    def media_list():
        roots = _load_roots()
        if not roots:
            return (
                jsonify(
                    {
                        "error": "No media directories in config.toml",
                        "config": str(config.config_path()),
                    }
                ),
                404,
            )

        try:
            root_idx = int(request.args.get("root", "0"))
        except ValueError:
            return jsonify({"error": "Invalid root index"}), 400
        if root_idx < 0 or root_idx >= len(roots):
            return jsonify({"error": "Root index out of range"}), 400

        root = roots[root_idx]
        relative = request.args.get("path", "") or ""
        target = _safe_join(root, relative)
        if target is None:
            return jsonify({"error": "Path not allowed"}), 403
        if not target.is_dir():
            return jsonify({"error": "Not a directory"}), 400

        dirs: list[dict] = []
        files: list[dict] = []
        try:
            with os.scandir(target) as it:
                for entry in it:
                    try:
                        name = entry.name
                        if name.startswith("."):
                            continue
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            dirs.append({"name": name, "type": "dir"})
                        elif entry.is_file(follow_symlinks=False):
                            files.append({"name": name, "type": "file"})
                    except OSError:
                        continue
        except OSError as e:
            return jsonify({"error": str(e)}), 500

        dirs.sort(key=lambda x: x["name"].lower())
        files.sort(key=lambda x: x["name"].lower())
        try:
            rel = str(target.relative_to(root.resolve())).replace("\\", "/")
            if rel == ".":
                rel = ""
        except ValueError:
            rel = ""

        # Cap after sorting so that a large folder shows its first entries
        # instead of an arbitrary subset in directory order.
        entries = dirs + files
        return jsonify(
            {
                "path": rel,
                "entries": entries[:MAX_ENTRIES],
                "truncated": len(entries) > MAX_ENTRIES,
            }
        )

    @app.get("/api/media/search")
    def media_search():
        """Case-insensitive basename search for video files under all media roots (fully recursive)."""
        q = (request.args.get("q") or "").strip()
        if len(q) < 2:
            return jsonify({"error": "Query too short (min 2 characters)", "results": []}), 400

        roots = _load_roots()
        if not roots:
            return (
                jsonify(
                    {
                        "error": "No media directories in config.toml",
                        "config": str(config.config_path()),
                        "results": [],
                    }
                ),
                404,
            )

        needle = q.casefold()
        eligible = [
            f
            for f in library.snapshot(max_age_s=library.MISS_REFRESH_S).files
            if f.video and not f.hidden and not f.symlink
        ]
        hits = sorted(
            (f for f in eligible if needle in f.name.casefold() and f.path.is_file()),
            key=lambda f: f.name.lower(),
        )
        results = [
            {"name": f.name, "type": "file", "root": f.root, "rel": f.rel}
            for f in hits[:MAX_SEARCH_RESULTS]
        ]
        truncated = len(hits) > MAX_SEARCH_RESULTS
        scanned_videos = len(eligible)

        return jsonify(
            {
                "q": q,
                "results": results,
                "count": len(results),
                "truncated": truncated,
                "scanned": scanned_videos,
            }
        )

    @app.post("/api/media/rescan")
    def media_rescan():
        """Force a rebuild of the media index (local UI after adding a missing file)."""
        body = json_object()
        reason = body.get("reason") or "api"
        force = bool(body.get("force"))
        started = request_rescan(reason=str(reason), force=force)
        return jsonify({"ok": True, "started": started, "running": not started})

    @app.post("/api/media/available")
    def media_available():
        """Body: {"names": ["file.mkv", ...]}.

        Returns {"available": {<basename>: bool, ...},
        "partial": {<basename>: True, ...}, "index_size": N}.
        Keys are the requested names plus their basenames (never display
        titles). Follows the same rules as mpv loadfile resolve
        (`SyncplayConnection._resolve_media_path`): an existing absolute path,
        or a basename found under the media roots.
        `partial` holds only the available names whose basename has an
        `.incomplete` marker in the download directory.
        Basenames are answered from the shared media index (`library.lookup`);
        a name it does not know refreshes it at most every `library.MISS_REFRESH_S` seconds.
        """
        body = json_object()
        names = body.get("names") or []
        if not isinstance(names, list):
            return jsonify({"error": "names must be a list"}), 400
        from konkikai.media import ftp
        from konkikai.media.sftp import settings

        out: dict[str, bool] = {}
        partial: dict[str, bool] = {}
        download_dir: Path | None = None

        def flag_if_partial(raw: str, base: str) -> None:
            nonlocal download_dir
            if download_dir is None:
                download_dir = settings.download_dir()
            if ftp._incomplete_marker(download_dir / base).exists():
                partial[base] = True
                partial[raw] = True

        unresolved: dict[str, str] = {}  # raw name -> basename
        for n in names:
            if not isinstance(n, str) or not n.strip():
                continue
            raw = n.strip()
            base = raw.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
            if not base:
                continue
            # Network / separator — treat as "present" (not downloadable local miss)
            if "://" in raw or "@" in raw or base.startswith("-" * 10):
                out[base] = True
                out[raw] = True
                continue
            if Path(raw).is_absolute() and Path(raw).is_file():
                out[base] = True
                out[raw] = True
                flag_if_partial(raw, base)
                continue
            unresolved[raw] = base
        hits = library.lookup(unresolved.values())
        missing: set[str] = set()
        for raw, base in unresolved.items():
            ok = base.lower() in hits
            if ok:
                flag_if_partial(raw, base)
            else:
                missing.add(base)
            out[base] = ok
            out[raw] = ok
        index_size = len(library.snapshot().by_name)
        _log_missing_change(missing, index_size)
        return jsonify(
            {
                "available": out,
                "partial": partial,
                "index_size": index_size,
            }
        )

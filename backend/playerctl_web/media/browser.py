"""
Drop into PlayerCTL-Web and register routes on the Flask app.

Media roots are read from Syncplay's config (mediaSearchDirectories),
default path: ~/.config/syncplay.ini (override with SYNCPLAY_CONFIG_PATH).

Security:
  - Listing is confined to those roots only.
  - ".." / absolute client paths / symlink escapes are rejected.
  - realpath must remain under the chosen root.

Usage in server.py:

    from playerctl_web.media.browser import register_media_browser
    register_media_browser(app)
"""

from __future__ import annotations

import ast
import configparser
import os
import re
import threading
from pathlib import Path

from flask import Flask, jsonify, request

from playerctl_web.web.request_body import json_object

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


def _is_video_filename(name: str) -> bool:
    lower = name.lower()
    # strip simple query-like suffixes if any
    base = lower.split("?", 1)[0]
    return any(base.endswith(ext) for ext in _VIDEO_EXT)

DEFAULT_SYNCPLAY_INI = Path("~/.config/syncplay.ini").expanduser()


def _config_path() -> Path:
    env = os.environ.get("SYNCPLAY_CONFIG_PATH", "").strip()
    if env:
        return Path(env).expanduser()
    return DEFAULT_SYNCPLAY_INI


def _parse_media_search_directories(raw: str) -> list[str]:
    """Accept list-literal, semicolon/comma lists, or newline-separated paths."""
    raw = (raw or "").strip()
    if not raw:
        return []

    # Syncplay often stores a Python list: ['/a', '/b']
    if raw.startswith("["):
        try:
            value = ast.literal_eval(raw)
            if isinstance(value, (list, tuple)):
                return [str(p).strip() for p in value if str(p).strip()]
        except (SyntaxError, ValueError):
            pass

    # Quoted single path
    if (raw.startswith('"') and raw.endswith('"')) or (
        raw.startswith("'") and raw.endswith("'")
    ):
        raw = raw[1:-1].strip()
        if raw:
            return [raw]

    parts: list[str] = []
    for line in re.split(r"[\n;]", raw):
        line = line.strip().strip(",").strip()
        if not line:
            continue
        # comma-separated on one line
        if "," in line and not line.startswith("/"):
            for bit in line.split(","):
                bit = bit.strip().strip("'\"")
                if bit:
                    parts.append(bit)
        else:
            parts.append(line.strip("'\""))
    return parts


def _read_syncplay_media_dirs() -> list[Path]:
    path = _config_path()
    if not path.is_file():
        return []

    text = path.read_text(encoding="utf-8", errors="replace")

    # configparser (case-insensitive keys); Syncplay uses no strict sections sometimes.
    # No interpolation: values such as passwords may contain a literal `%`.
    parser = configparser.ConfigParser(interpolation=None)
    try:
        # Allow keys outside sections by injecting a dummy section if needed
        if not re.search(r"^\s*\[.+\]", text, re.M):
            text = "[syncplay]\n" + text
        parser.read_string(text)
    except configparser.Error:
        parser = None

    candidates: list[str] = []

    if parser:
        for section in parser.sections():
            for key, value in parser.items(section):
                if key.lower().replace("_", "") in (
                    "mediasearchdirectories",
                    "mediasearchdirectory",
                ):
                    candidates.extend(_parse_media_search_directories(value))

    # Fallback: line-oriented scan (handles odd formatting)
    if not candidates:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if re.match(r"^\s*mediaSearchDirectories\s*=", line, re.I):
                _, _, rest = line.partition("=")
                candidates.extend(_parse_media_search_directories(rest))
                break

    roots: list[Path] = []
    seen: set[str] = set()
    for item in candidates:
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


def _load_roots() -> list[Path]:
    return _read_syncplay_media_dirs()


def _safe_join(root: Path, relative: str) -> Path | None:
    relative = (relative or "").replace("\\", "/").strip()
    if relative.startswith("/") or relative.startswith("~"):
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


_BASENAME_INDEX: set[str] | None = None
_BASENAME_INDEX_AT: float = 0.0
_BASENAME_SCANNING: bool = False
_BASENAME_SCAN_LOCK = threading.Lock()
_BASENAME_RESCAN_MIN_INTERVAL = 600.0  # seconds between forced rescans
_BASENAME_LAST_RESCAN_AT = 0.0



def find_basename_paths(bases: set[str]) -> dict[str, str]:
    """Live search under mediaSearchDirectories (same rules as mpv resolve).

    Walks the roots once for all names, since a walk of a large or
    rclone-mounted library is expensive. Returns {lowercased basename: path}.
    """
    wanted = {
        b.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].lower() for b in bases
    }
    wanted.discard("")
    found: dict[str, str] = {}
    if not wanted:
        return found
    for root in _load_roots():
        for dirpath, _dns, fnames in os.walk(root):
            for fn in fnames:
                key = fn.lower()
                if key in wanted and key not in found:
                    found[key] = str(Path(dirpath) / fn)
                    if len(found) == len(wanted):
                        return found
    return found


def find_basename_path(base: str) -> str | None:
    """Live search for a single basename, see `find_basename_paths`."""
    return next(iter(find_basename_paths({base or ""}).values()), None)


def mark_basename_present(name_or_path: str) -> None:
    """Record a basename that resolve/load just found under media roots.

    Only mutates an existing index — never replaces a full scan with a
    one-entry set (that would mark everything else missing for the TTL).
    """
    global _BASENAME_INDEX
    base = (name_or_path or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    if not base or "://" in base:
        return
    if _BASENAME_INDEX is not None:
        _BASENAME_INDEX.add(base.lower())


def invalidate_basename_index() -> None:
    """Drop cached basename index so the next lookup rebuilds."""
    global _BASENAME_INDEX, _BASENAME_INDEX_AT
    _BASENAME_INDEX = None
    _BASENAME_INDEX_AT = 0.0


def request_rescan(*, reason: str = "", force: bool = False) -> bool:
    """Start a background basename rebuild if one is not already running.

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
            # Keep serving the previous index while the walk runs.
            index = _basename_index(max_age_s=0.0)
            try:
                from playerctl_web.media.warmup import on_rescan_finished
                on_rescan_finished(index)
            except Exception as e:
                log.warning("post-rescan warmup failed: %s", e)
            log.info("media rescan finished (%s names)", len(index))
        finally:
            _BASENAME_SCANNING = False
    threading.Thread(target=_run, name="media-rescan", daemon=True).start()
    return True


def _basename_index(max_age_s: float = 600.0) -> set[str]:
    """Lowercased basenames of video files under media roots (cached)."""
    import time as _time
    global _BASENAME_INDEX, _BASENAME_INDEX_AT
    now = _time.monotonic()
    if _BASENAME_INDEX is not None and now - _BASENAME_INDEX_AT < max_age_s:
        return _BASENAME_INDEX
    names: set[str] = set()
    video_ext = {
        ".mkv", ".mp4", ".avi", ".webm", ".mov", ".m4v", ".ts", ".m2ts",
        ".wmv", ".flv", ".mpg", ".mpeg", ".ogv",
    }
    for root in _load_roots():
        try:
            for dirpath, _dns, fnames in os.walk(root):
                for fn in fnames:
                    if Path(fn).suffix.lower() in video_ext:
                        names.add(fn.lower())
        except OSError:
            continue
    _BASENAME_INDEX = names
    _BASENAME_INDEX_AT = now
    return names


def register_media_browser(app: Flask) -> None:
    @app.get("/api/media/roots")
    def media_roots():
        roots = _load_roots()
        return jsonify(
            {
                "roots": [str(r) for r in roots],
                "config": str(_config_path()),
            }
        )

    @app.get("/api/media/list")
    def media_list():
        roots = _load_roots()
        if not roots:
            return (
                jsonify(
                    {
                        "error": "No mediaSearchDirectories in Syncplay config",
                        "config": str(_config_path()),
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
        return jsonify({
            "path": rel,
            "entries": entries[:MAX_ENTRIES],
            "truncated": len(entries) > MAX_ENTRIES,
        })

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
                        "error": "No mediaSearchDirectories in Syncplay config",
                        "config": str(_config_path()),
                        "results": [],
                    }
                ),
                404,
            )

        needle = q.casefold()
        results: list[dict] = []
        scanned_videos = 0
        truncated = False

        for root_idx, root in enumerate(roots):
            if len(results) >= MAX_SEARCH_RESULTS:
                truncated = True
                break
            try:
                root_resolved = root.resolve()
            except OSError:
                continue
            # Full recursive walk — no per-scan file budget (rclone cache friendly).
            for dirpath, dirnames, filenames in os.walk(root_resolved, followlinks=False):
                if len(results) >= MAX_SEARCH_RESULTS:
                    truncated = True
                    break
                # Prune hidden / symlink dirs but keep descending everywhere else.
                kept = []
                for d in dirnames:
                    if d.startswith("."):
                        continue
                    full = Path(dirpath) / d
                    try:
                        if full.is_symlink():
                            continue
                    except OSError:
                        continue
                    kept.append(d)
                dirnames[:] = kept

                for name in filenames:
                    if name.startswith("."):
                        continue
                    if not _is_video_filename(name):
                        continue
                    scanned_videos += 1
                    if needle not in name.casefold():
                        continue
                    full = Path(dirpath) / name
                    try:
                        if full.is_symlink() or not full.is_file():
                            continue
                        rel = str(full.relative_to(root_resolved)).replace(chr(92), "/")
                    except (OSError, ValueError):
                        continue
                    results.append(
                        {
                            "name": name,
                            "type": "file",
                            "root": root_idx,
                            "rel": rel,
                        }
                    )
                    if len(results) >= MAX_SEARCH_RESULTS:
                        truncated = True
                        break

        results.sort(key=lambda x: x["name"].lower())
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
        """Force rebuild of the basename index (local UI after adding a missing file)."""
        body = json_object()
        reason = body.get("reason") or "api"
        force = bool(body.get("force"))
        started = request_rescan(reason=str(reason), force=force)
        return jsonify({"ok": True, "started": started, "running": not started})

    @app.post("/api/media/available")
    def media_available():
        """Body: {"names": ["file.mkv", ...]}.

        Returns {"available": {<basename>: bool, ...}, "index_size": N}.
        Keys are the requested names plus their basenames (never display
        titles). Follows the same rules as mpv loadfile resolve
        (`SyncplayConnection._resolve_media_path`): an existing absolute path,
        or a basename found under the media roots.
        """
        import logging
        log = logging.getLogger(__name__)
        body = json_object()
        names = body.get("names") or []
        if not isinstance(names, list):
            return jsonify({"error": "names must be a list"}), 400
        index = _basename_index()
        out: dict[str, bool] = {}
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
            if base.lower() in index or (raw.startswith("/") and os.path.isfile(raw)):
                out[base] = True
                out[raw] = True
                continue
            unresolved[raw] = base
        # The cached index may predate a download; check the misses live.
        hits = find_basename_paths(set(unresolved.values()))
        for raw, base in unresolved.items():
            ok = base.lower() in hits
            if ok:
                mark_basename_present(base)
            else:
                log.debug(
                    "media available=False base=%r index_size=%s",
                    base,
                    len(index) if index else 0,
                )
            out[base] = ok
            out[raw] = ok
        missing = sum(1 for v in out.values() if not v)
        if missing:
            log.debug(
                "media available: %s keys missing of %s (index=%s)",
                missing,
                len(out),
                len(index) if index else 0,
            )
        return jsonify({"available": out, "index_size": len(index) if index else 0})

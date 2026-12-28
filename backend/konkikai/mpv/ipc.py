"""
mpv JSON IPC helper for playback control, track listing / selection.

The backend starts its own mpv with ``--input-ipc-server`` pointing at a Unix
domain socket (a named pipe on Windows) and talks JSON IPC over it directly.

All reads and commands go through the persistent connection of
``mpv_client.get_mpv_client()``: observed properties come from its cache,
``pause`` and ``time-pos`` (and the ``fresh`` reads after own writes) are
asked for over that connection, so no call opens a socket of its own.
"""

from __future__ import annotations

import contextlib
import logging
import os
import pathlib
import stat
import time
from typing import Any

from flask import Flask, jsonify

from konkikai.logutil import rate_limit
from konkikai.mpv import client as mpv_client
from konkikai.web.request_body import json_object

logger = logging.getLogger(__name__)

# Cached discovery: (path_or_None, monotonic_expiry)
_socket_cache: tuple[str | None, float] = (None, 0.0)
_SOCKET_CACHE_TTL = 8.0  # seconds — short so a restarted mpv is found quickly


def _is_named_pipe_path(path: str) -> bool:
    if not path:
        return False
    # mpv uses \\.\pipe\NAME (or //./pipe/NAME)
    normalized = path.replace("/", "\\")
    return normalized.startswith("\\\\.\\pipe\\") or (
        os.name == "nt" and "\\pipe\\" in normalized.lower()
    )


def _pipe_paths_match(a: str, b: str) -> bool:
    """Compare named-pipe paths ignoring slash direction and case of the prefix."""
    na = a.replace("/", "\\").lower()
    nb = b.replace("/", "\\").lower()
    return na == nb


def _pipe_held_by_client(path: str) -> bool:
    """True when the persistent MpvClient is already connected to this path.

    Prefer the live client over opening a second handle just to probe
    readiness — that avoids racing the reader while a load or command is in
    flight.
    """
    try:
        client = mpv_client.get_mpv_client()
        held = client.socket_path
        return bool(held and client.connected and _pipe_paths_match(held, path))
    except Exception:
        return False


def _pipe_ready(path: str, timeout: float = 0.2) -> bool:
    """Non-destructive readiness for a named pipe.

    Prefer the live MpvClient or the owned MpvManager endpoint. Only open a
    throwaway connection when nothing else claims the pipe (startup race).
    """
    if _pipe_held_by_client(path):
        return True
    try:
        from konkikai.mpv.manager import get_mpv_manager

        mgr = get_mpv_manager()
        if mgr.running and _pipe_paths_match(str(mgr.ipc_socket), path):
            # Manager started mpv with this endpoint; do not open a second handle.
            return True
    except Exception:
        pass
    # Last resort: brief probe of the known endpoint only.
    try:
        from konkikai.mpv.winpipe import open_pipe

        pipe = open_pipe(path, timeout=timeout)
        pipe.close()
        return True
    except Exception as e:
        logger.debug("named-pipe probe failed for %s: %s", path, e)
        return False


def _is_socket(path: str) -> bool:
    if _is_named_pipe_path(path):
        return _pipe_ready(path)
    try:
        return stat.S_ISSOCK(pathlib.Path(path).stat().st_mode)
    except OSError:
        return False


def discover_mpv_socket(*, force: bool = False) -> str | None:
    """Return the IPC endpoint of our MpvManager when it is live, or None.

    Never scans other processes: only the mpv we started is valid.
    """
    global _socket_cache
    now = time.monotonic()
    cached, expires = _socket_cache
    if not force and now < expires:
        if cached and _is_socket(cached):
            return cached
        if cached is None and now < expires:
            return None

    try:
        from konkikai.mpv.manager import get_mpv_manager

        mgr = get_mpv_manager()
        endpoint = mgr.ipc_socket
        if _is_socket(endpoint):
            _socket_cache = (endpoint, now + _SOCKET_CACHE_TTL)
            return endpoint
        # Not cached: a miss written before mpv started would hide the first
        # successful lookup after it did.
        return None
    except Exception:
        pass

    _socket_cache = (None, now + min(3.0, _SOCKET_CACHE_TTL))
    return None


def _command(command: mpv_client.MpvCommand, *, timeout: float = 1.5) -> dict[str, Any]:
    """Send ``command`` to mpv over the persistent connection: one attempt, bounded by
    the command timeout. A resend could repeat a non-idempotent command such as a
    relative seek, and callers holding ``SyncplayConnection._mpv_state_lock``
    must not delay the ping reply waiting for that lock.
    """
    return mpv_client.get_mpv_client().command(command, timeout=timeout)


# The editions of these formats are qualities of the same video:
# yt-dlp links are opened as `multi/edl`, HLS playlists as `hls`.
# Those of MPEG-TS are different programs instead,
# and for one of Matroska mpv restarts the file at 0:00, for the whole room.
_QUALITY_FILE_FORMATS = frozenset({"multi/edl", "hls"})

_TRACK_KIND_PROPERTIES = {
    "audio": "aid",
    "sub": "sid",
    "video": "vid",
    # Plain `edition` would carry the index over to the next file.
    "edition": "file-local-options/edition",
}


def _normalize_track(raw: dict[str, Any]) -> dict[str, Any] | None:
    t = raw.get("type")
    if t not in {"audio", "sub", "video"}:
        return None
    if t == "video" and (raw.get("image") or raw.get("albumart")):
        return None
    tid = raw.get("id")
    if not isinstance(tid, int):
        return None
    lang = raw.get("lang")
    title = raw.get("title")
    selected = bool(raw.get("selected"))
    label_parts: list[str] = []
    if isinstance(lang, str) and lang.strip():
        label_parts.append(lang.strip())
    if isinstance(title, str) and title.strip():
        label_parts.append(title.strip())
    if not label_parts:
        label_parts.append((t == "video" and _resolution(raw)) or f"Track {tid}")
    return {
        "id": tid,
        "type": t,
        "lang": lang if isinstance(lang, str) else None,
        "title": title if isinstance(title, str) else None,
        "selected": selected,
        "label": " · ".join(label_parts),
    }


def _resolution(raw: dict[str, Any]) -> str | None:
    width, height = raw.get("demux-w"), raw.get("demux-h")
    return f"{width}x{height}" if width and height else None


def _normalize_edition(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), int):
        return None
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        title = f"Edition {raw['id'] + 1}"
    return {"id": raw["id"], "title": title.strip()}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _connected_client() -> mpv_client.MpvClient:
    client = mpv_client.get_mpv_client()
    if not client.ensure_connected():
        raise FileNotFoundError("no mpv IPC socket")
    return client


def list_tracks(fresh: bool = False) -> dict[str, Any]:
    """Video, audio and subtitle tracks, and the qualities of links as ``editions``.

    ``fresh`` asks mpv instead of the cache (after own writes).
    """
    client = _connected_client()
    read = client.get_fresh if fresh else client.get
    tracks_by_type: dict[str, list[dict[str, Any]]] = {"video": [], "audio": [], "sub": []}
    for item in _as_list(read("track-list")):
        if not isinstance(item, dict):
            continue
        norm = _normalize_track(item)
        if not norm:
            continue
        tracks_by_type[norm["type"]].append(norm)

    editions: list[dict[str, Any]] = []
    if read("file-format") in _QUALITY_FILE_FORMATS:
        normalized = map(_normalize_edition, _as_list(read("edition-list")))
        editions = [edition for edition in normalized if edition]
    current_edition = read("current-edition") if editions else None

    def current_id(kind: str) -> int | None:
        for t in tracks_by_type[kind]:
            if t.get("selected"):
                return t["id"]
        return None

    return {
        "available": True,
        "socket": discover_mpv_socket(),
        **tracks_by_type,
        "vid": current_id("video"),
        "aid": current_id("audio"),
        "sid": current_id("sub"),
        "editions": editions,
        "edition": current_edition if isinstance(current_edition, int) else None,
    }


def set_track(kind: str, track_id: int | None) -> dict[str, Any]:
    """
    kind: 'audio' | 'sub' | 'video' | 'edition'
    track_id: int or None for disabled ('no'), never None for 'edition'
    """
    prop = _TRACK_KIND_PROPERTIES[kind]
    value: Any = "no" if track_id is None else int(track_id)
    reply = _command(["set_property", prop, value])
    err = reply.get("error")
    if err not in {None, "success"}:
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "property": prop, "value": value}


def list_chapters(fresh: bool = False) -> dict[str, Any]:
    """
    Return chapter markers from mpv (chapter-list) plus the current chapter index.

    Each chapter: { index, time (seconds), title }.
    ``fresh`` asks mpv instead of the cache (after own writes).
    """
    client = _connected_client()
    read = client.get_fresh if fresh else client.get
    raw = read("chapter-list") or []
    chapters: list[dict[str, Any]] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        time_s = item.get("time")
        try:
            t = float(time_s)
        except TypeError, ValueError:
            continue
        if t < 0:
            continue
        title = item.get("title")
        title_s = title.strip() if isinstance(title, str) and title.strip() else None
        chapters.append(
            {
                "index": i,
                "time": t,
                "title": title_s,
            }
        )

    chapter_idx: int | None = None
    cdata = read("chapter")
    if cdata is not None:
        try:
            chapter_idx = int(cdata)
        except TypeError, ValueError:
            chapter_idx = None
    # mpv reports -1 before the first chapter starts
    if chapter_idx is not None and chapter_idx < 0:
        chapter_idx = None

    path = None
    pdata = read("path")
    if isinstance(pdata, str) and pdata.strip():
        path = pdata.strip()

    return {
        "available": True,
        "socket": discover_mpv_socket(),
        "path": path,
        "chapters": chapters,
        "chapter": chapter_idx,
        "count": len(chapters),
    }


def set_chapter(index: int) -> dict[str, Any]:
    """Jump to chapter by 0-based index (mpv `chapter` property only)."""
    idx = int(index)
    if idx < 0:
        raise ValueError("chapter index must be >= 0")
    reply = _command(["set_property", "chapter", idx])
    err = reply.get("error")
    if err not in {None, "success"}:
        raise RuntimeError(err or "mpv error")
    out: dict[str, Any] = {"ok": True, "chapter": idx}
    with contextlib.suppress(Exception):
        out.update(list_chapters(fresh=True))
    return out


def step_chapter(delta: int) -> dict[str, Any]:
    """
    Relative chapter seek via mpv `add chapter N` (same as mpv keybindings).
    mpv owns start-of-chapter / previous-chapter semantics.
    """
    d = int(delta)
    if d == 0:
        raise ValueError("delta must be non-zero")
    reply = _command(["add", "chapter", d])
    err = reply.get("error")
    if err not in {None, "success"}:
        raise RuntimeError(err or "mpv error")
    out: dict[str, Any] = {"ok": True, "delta": d}
    with contextlib.suppress(Exception):
        out.update(list_chapters(fresh=True))
    return out


# Bodies of the track and chapter routes (and event topics) without a socket.
TRACKS_UNAVAILABLE = {
    "available": False,
    "video": [],
    "audio": [],
    "sub": [],
    "vid": None,
    "aid": None,
    "sid": None,
    "editions": [],
    "edition": None,
    "error": "mpv IPC socket not found",
}
CHAPTERS_UNAVAILABLE = {
    "available": False,
    "path": None,
    "chapters": [],
    "chapter": None,
    "count": 0,
    "error": "mpv IPC socket not found",
}


def register_mpv_ipc(app: Flask) -> None:
    @app.get("/api/mpv/tracks")
    def mpv_tracks():
        try:
            return jsonify(list_tracks())
        except FileNotFoundError:
            return jsonify(TRACKS_UNAVAILABLE)
        except Exception as e:
            rate_limit.warning("mpv-tracks", "mpv tracks failed: %s", e, logger=logger)
            return jsonify({**TRACKS_UNAVAILABLE, "error": str(e)}), 503

    @app.post("/api/mpv/track")
    def mpv_set_track():
        body = json_object()
        kind = (body.get("type") or body.get("kind") or "").strip().lower()
        if kind in {"audio", "aid"}:
            kind = "audio"
        elif kind in {"sub", "subtitle", "sid"}:
            kind = "sub"
        elif kind in {"video", "vid"}:
            kind = "video"
        elif kind != "edition":
            return jsonify({"error": "type must be 'audio', 'sub', 'video' or 'edition'"}), 400

        raw_id = body.get("id", body.get("track", "__missing__"))
        if raw_id == "__missing__":
            return jsonify({"error": "id required (int or null for off)"}), 400
        if raw_id is None or (
            isinstance(raw_id, str) and raw_id.strip().lower() in {"", "no", "none", "off"}
        ):
            track_id = None
        else:
            try:
                track_id = int(raw_id)
            except TypeError, ValueError:
                return jsonify({"error": "id must be int or null"}), 400

        if kind == "edition":
            if track_id is None or track_id < 0:
                return jsonify({"error": "edition id must be an int >= 0"}), 400
        elif track_id is not None and track_id <= 0:
            track_id = None

        try:
            result = set_track(kind, track_id)
            # Return refreshed list so the UI stays in sync
            try:
                tracks = list_tracks(fresh=True)
                result.update(tracks)
            except Exception:
                pass
            return jsonify(result)
        except FileNotFoundError:
            return jsonify({"error": "mpv IPC socket not found", "available": False}), 503
        except Exception as e:
            logger.warning("mpv set track failed: %s", e)
            return jsonify({"error": str(e)}), 503

    @app.get("/api/mpv/chapters")
    def mpv_chapters():
        try:
            return jsonify(list_chapters())
        except FileNotFoundError:
            return jsonify(CHAPTERS_UNAVAILABLE)
        except Exception as e:
            rate_limit.warning("mpv-chapters", "mpv chapters failed: %s", e, logger=logger)
            return jsonify({**CHAPTERS_UNAVAILABLE, "error": str(e)}), 503

    @app.post("/api/mpv/chapter")
    def mpv_set_chapter():
        """
        Body: { "index": N } absolute 0-based chapter, or { "delta": ±1 }
        for mpv-native relative chapter seek (preferred for next/prev).
        """
        body = json_object()
        if "delta" in body and body.get("delta") is not None:
            try:
                delta = int(body.get("delta"))
            except TypeError, ValueError:
                return jsonify({"error": "delta must be int"}), 400
            if delta == 0:
                return jsonify({"error": "delta must be non-zero"}), 400
            try:
                return jsonify(step_chapter(delta))
            except FileNotFoundError:
                return jsonify({"error": "mpv IPC socket not found", "available": False}), 503
            except Exception as e:
                logger.warning("mpv step chapter failed: %s", e)
                return jsonify({"error": str(e)}), 503

        raw = body.get("index", body.get("chapter", "__missing__"))
        if raw == "__missing__":
            return jsonify({"error": "index or delta required"}), 400
        try:
            index = int(raw)
        except TypeError, ValueError:
            return jsonify({"error": "index must be int"}), 400
        if index < 0:
            return jsonify({"error": "index must be >= 0"}), 400
        try:
            result = set_chapter(index)
            return jsonify(result)
        except FileNotFoundError:
            return jsonify({"error": "mpv IPC socket not found", "available": False}), 503
        except Exception as e:
            logger.warning("mpv set chapter failed: %s", e)
            return jsonify({"error": str(e)}), 503


# ---------------------------------------------------------------------------
# Playback control of the owned mpv.
# ---------------------------------------------------------------------------


def get_playback_state(*, fresh: bool = True, timeout: float = 1.5) -> dict[str, Any]:
    """Return pause, time-pos, duration, volume, mute, path/media-title, eof and idle.

    ``fresh=False`` reads pause/path/duration from the observe cache and only
    fetches ``time-pos`` (with ``timeout``). Use that on the Syncplay State/ping
    path so a slow mpv (UNC open, cold seek) cannot delay the reply and get us
    kicked by the server.

    ``position`` is ``None`` when mpv has none or does not answer in time,
    which must not be mistaken for the start of the file.
    """
    client = mpv_client.get_mpv_client()
    # Prefer the live connection. discover_mpv_socket() used to probe-open the
    # Windows named pipe on every sample, which broke the only client slot and
    # made Syncplay State replies time out (server then kicks the room member).
    if not client.connected:
        if not discover_mpv_socket():
            return {"available": False}
        if not client.ensure_connected(min(0.3, timeout)):
            return {"available": False}

    out: dict[str, Any] = {"available": True, "socket": client.socket_path}
    if fresh:
        # pause is asked for, not cached: callers sample right after their own writes.
        out["paused"] = bool(client.get_fresh("pause", True))
    else:
        out["paused"] = bool(client.get("pause", True))
    try:
        reply = client.command(["get_property", "time-pos"], timeout=timeout)
        data = reply.get("data") if reply.get("error") == "success" else None
        out["position"] = float(data) if isinstance(data, (int, float)) else None
    except Exception:
        out["position"] = None
    dur = client.get("duration")
    out["duration"] = float(dur) if dur is not None else None
    vol = client.get("volume")
    out["volume"] = (float(vol) if vol is not None else 100.0) / 100.0  # mpv 0-100 → 0-1
    out["muted"] = bool(client.get("mute", False))
    out["path"] = client.get("path")
    out["media_title"] = client.get("media-title") or client.get("filename")
    out["eof"] = bool(client.get("eof-reached", False))
    out["idle"] = bool(client.get("idle-active", False))
    return out


def set_pause(paused: bool, *, timeout: float = 1.5) -> dict[str, Any]:
    reply = _command(["set_property", "pause", bool(paused)], timeout=timeout)
    err = reply.get("error")
    if err not in {None, "success"}:
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "paused": bool(paused)}


def show_text(text: str, duration_ms: int = 3000) -> None:
    """Show ``text`` on mpv's OSD without waiting for mpv."""
    mpv_client.get_mpv_client().send(["show-text", text, int(duration_ms)])


def seek_absolute(seconds: float, *, timeout: float = 5.0) -> dict[str, Any]:
    # Seeks on network files can be slow; default above the general 1.5s budget.
    reply = _command(["set_property", "time-pos", float(max(0.0, seconds))], timeout=timeout)
    err = reply.get("error")
    if err not in {None, "success"}:
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "position": float(max(0.0, seconds))}


def seek_relative(delta: float) -> dict[str, Any]:
    reply = _command(["seek", float(delta), "relative"])
    err = reply.get("error")
    if err not in {None, "success"}:
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "delta": float(delta)}


def set_mute(muted: bool) -> dict[str, Any]:
    reply = _command(["set_property", "mute", bool(muted)])
    err = reply.get("error")
    if err not in {None, "success"}:
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "muted": bool(muted)}


def set_volume_fraction(level: float) -> dict[str, Any]:
    """Set the volume from a fraction in 0.0 to 1.0."""
    pct = max(0.0, min(1.0, float(level))) * 100.0
    reply = _command(["set_property", "volume", pct])
    err = reply.get("error")
    if err not in {None, "success"}:
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "volume": pct / 100.0}


def set_rate(rate: float) -> dict[str, Any]:
    """Playback speed (1.0 = normal). Clamped to a sensible range."""
    r = max(0.25, min(4.0, float(rate)))
    reply = _command(["set_property", "speed", r])
    err = reply.get("error")
    if err not in {None, "success"}:
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "rate": r}


# Windows only: count of loadfile calls waiting for the demuxer to expose a path.
# State/ping sampling skips live IPC while this is > 0 so a slow UNC open does
# not pile get_property commands onto a busy mpv.
_load_in_flight = 0


def load_in_flight() -> bool:
    return _load_in_flight > 0


def load_file(
    path: str,
    *,
    replace: bool = True,
    start: float | None = None,
    pause: bool | None = None,
) -> dict[str, Any]:
    """Load a file, opening it at ``start`` and paused unless ``pause`` is False.

    Both are per-file options of ``loadfile``, applied when the file opens:
    ``loadfile`` only queues the load, so a ``time-pos`` write right after it
    would fail on an idle mpv or seek the outgoing file. The command uses named
    arguments, since mpv 0.38 inserted an index argument before the options.

    On Windows, the command is sent without waiting for mpv's reply and we wait
    for the observed ``path`` to change to it: a blocking wait on a UNC open can
    stall the IPC reader for tens of seconds. On other platforms the reply is checked as
    usual so load errors surface immediately.
    """
    global _load_in_flight
    import sys

    mode = "replace" if replace else "append"
    want_pause = True if pause is None else bool(pause)
    options = {"pause": "yes" if want_pause else "no"}
    if start is not None:
        options["start"] = str(max(0.0, float(start)))
    cmd = {"name": "loadfile", "url": path, "flags": mode, "options": options}

    if sys.platform != "win32":
        reply = _command(cmd)
        err = reply.get("error")
        if err not in {None, "success"}:
            raise RuntimeError(err or "mpv error")
        return {"ok": True, "path": path, "mode": mode, "start": start, "pause": want_pause}

    client = mpv_client.get_mpv_client()
    if not client.connected and not client.ensure_connected(1.0):
        raise FileNotFoundError("no mpv IPC socket")

    client.send(cmd)
    logger.debug("mpv loadfile sent (async) path=%s start=%s", path, start)

    path_norm = path.replace("/", "\\").lower()

    def path_visible() -> bool:
        cur = client.get("path")
        if not isinstance(cur, str) or not cur:
            return False
        cur_norm = cur.replace("/", "\\").lower()
        # Basename match is enough — mpv may normalize UNC separators.
        return (
            cur_norm == path_norm
            or cur_norm.endswith(path_norm.rsplit("\\", 1)[-1])
            or path_norm.endswith(cur_norm.rsplit("\\", 1)[-1])
        )

    _load_in_flight += 1
    try:
        t_wait0 = time.monotonic()
        deadline = t_wait0 + 60.0
        while (remaining := deadline - time.monotonic()) > 0:
            # Slices of at most 5 s, for the progress log.
            if client.wait_until(path_visible, timeout=min(5.0, remaining)):
                logger.debug(
                    "mpv loadfile path visible after %.3fs: %s",
                    time.monotonic() - t_wait0,
                    client.get("path"),
                )
                return {
                    "ok": True,
                    "path": path,
                    "mode": mode,
                    "start": start,
                    "pause": want_pause,
                }
            if not client.connected:
                raise ConnectionError("mpv IPC disconnected while waiting for loadfile path")
            logger.debug(
                "mpv loadfile waiting %.1fs have_path=%r",
                time.monotonic() - t_wait0,
                client.get("path"),
            )
        raise TimeoutError(f"mpv did not expose path for {path!r} within 60s")
    finally:
        _load_in_flight = max(0, _load_in_flight - 1)

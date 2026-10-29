"""
mpv JSON IPC helper for playback control, track listing / selection.

Playerctl (MPRIS) does not expose audio/subtitle track picks. Syncplay's mpv
is usually started with --input-ipc-server=… — we discover that socket and
talk JSON IPC over a Unix domain socket (no socat required).

All reads and commands go through the persistent connection of
``mpv_client.get_mpv_client()``: observed properties come from its cache,
``pause`` and ``time-pos`` (and the ``fresh`` reads after own writes) are
asked for over that connection, so no call opens a socket of its own.

Env override: MPV_IPC_SOCKET=/path/to/socket
"""

from __future__ import annotations

import logging
import os
import stat
import time
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request

from playerctl_web import mpv_client

logger = logging.getLogger(__name__)

# Cached discovery: (path_or_None, monotonic_expiry)
_socket_cache: tuple[str | None, float] = (None, 0.0)
_SOCKET_CACHE_TTL = 8.0  # seconds — short so a restarted mpv is found quickly


def _is_socket(path: str) -> bool:
    try:
        return stat.S_ISSOCK(os.stat(path).st_mode)
    except OSError:
        return False


def _sockets_from_proc() -> list[str]:
    """Parse /proc/*/cmdline for mpv --input-ipc-server=… (no pgrep dependency)."""
    found: list[str] = []
    proc = Path("/proc")
    try:
        entries = list(proc.iterdir())
    except OSError:
        return found

    for pid_dir in entries:
        name = pid_dir.name
        if not name.isdigit():
            continue
        try:
            raw = (pid_dir / "cmdline").read_bytes()
        except OSError:
            continue
        if not raw:
            continue
        parts = [p.decode("utf-8", "replace") for p in raw.split(b"\0") if p]
        if not parts:
            continue
        # argv0 may be a full path (/usr/bin/mpv)
        if Path(parts[0]).name != "mpv":
            continue
        for arg in parts:
            if arg.startswith("--input-ipc-server="):
                sock = arg.split("=", 1)[1].strip()
                if sock and sock not in found and _is_socket(sock):
                    found.append(sock)
    return found


def legacy_attach_mode() -> bool:
    """True when ``SIMULPLAY_OWN_MPV`` is off: attach to an external mpv, never start one."""
    return (os.environ.get("SIMULPLAY_OWN_MPV") or "").strip().lower() in (
        "0", "false", "no", "off",
    )


def discover_mpv_socket(*, force: bool = False) -> str | None:
    """Return a live mpv IPC socket path, or None.

    When Simulplay owns mpv, ONLY the MpvManager socket is used — never
    /proc discovery (that can hit official Syncplay's mpv on the same machine).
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
        from playerctl_web.mpv_manager import get_mpv_manager
        mgr = get_mpv_manager()
        if mgr.running and _is_socket(mgr.ipc_socket):
            _socket_cache = (mgr.ipc_socket, now + _SOCKET_CACHE_TTL)
            return mgr.ipc_socket
        # Own-mpv mode: do not fall through to /proc (wrong player)
        if getattr(mgr, "socket_path", None) and not legacy_attach_mode():
            if _is_socket(str(mgr.socket_path)):
                _socket_cache = (str(mgr.socket_path), now + _SOCKET_CACHE_TTL)
                return str(mgr.socket_path)
            _socket_cache = (None, now + 1.0)
            return None
    except Exception:
        pass

    legacy_attach = legacy_attach_mode()
    env = (os.environ.get("MPV_IPC_SOCKET") or "").strip()
    if env and _is_socket(env):
        # In own-mpv mode only trust env if it is our simulplay socket name
        if legacy_attach or "simulplay-mpv" in env or "playerctl-web-mpv" in env:
            _socket_cache = (env, now + _SOCKET_CACHE_TTL)
            return env

    # Legacy attach mode only: scan /proc
    if legacy_attach:
        candidates = _sockets_from_proc()
        for path in candidates:
            _socket_cache = (path, now + _SOCKET_CACHE_TTL)
            return path

    _socket_cache = (None, now + min(3.0, _SOCKET_CACHE_TTL))
    return None


def _command(command: list[Any], *, retries: int = 5, autostart: bool = True) -> dict[str, Any]:
    """Send ``command`` to mpv, rediscovering the socket and, in own-mpv mode,
    starting the managed mpv if needed.

    ``autostart=False`` makes a single attempt over the persistent connection,
    bounded by its command timeout, and never starts mpv. Callers holding
    ``SyncplayConnection._mpv_state_lock`` use it: retries and autostart can take
    seconds, and the ping reply waiting for that lock must not be delayed.
    """
    if not autostart:
        return mpv_client.get_mpv_client().command(command)
    last: Exception | None = None
    for attempt in range(max(1, retries)):
        path = discover_mpv_socket(force=(attempt > 0))
        if not path and not legacy_attach_mode():
            # Managed instance may still be binding the socket
            try:
                from playerctl_web.mpv_manager import get_mpv_manager
                mgr = get_mpv_manager()
                if not mgr.running:
                    mgr.start()
                if mgr.wait_until_ready(timeout_s=1.5):
                    # Refresh the discovery cache the client's socket provider reads.
                    path = discover_mpv_socket(force=True) or mgr.ipc_socket
            except Exception as e:
                last = e
        if not path:
            last = FileNotFoundError("no mpv IPC socket")
            time.sleep(0.1 * (attempt + 1))
            continue
        try:
            return mpv_client.get_mpv_client().command(command)
        except TimeoutError:
            # The command was sent and mpv may have applied it; resending could
            # repeat a non-idempotent command such as a relative seek.
            raise
        except OSError as e:
            last = e
            time.sleep(0.1 * (attempt + 1))
            continue
    if isinstance(last, Exception):
        raise last
    raise FileNotFoundError("no mpv IPC socket")


def _normalize_track(raw: dict[str, Any]) -> dict[str, Any] | None:
    t = raw.get("type")
    if t not in ("audio", "sub"):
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
        label_parts.append(f"Track {tid}")
    return {
        "id": tid,
        "type": t,
        "lang": lang if isinstance(lang, str) else None,
        "title": title if isinstance(title, str) else None,
        "selected": selected,
        "label": " · ".join(label_parts),
    }


def _connected_client() -> mpv_client.MpvClient:
    client = mpv_client.get_mpv_client()
    if not client.ensure_connected():
        raise FileNotFoundError("no mpv IPC socket")
    return client


def list_tracks(fresh: bool = False) -> dict[str, Any]:
    """Audio and subtitle tracks; ``fresh`` asks mpv instead of the cache (after own writes)."""
    client = _connected_client()
    read = client.get_fresh if fresh else client.get
    data = read("track-list") or []
    audio: list[dict[str, Any]] = []
    sub: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        norm = _normalize_track(item)
        if not norm:
            continue
        if norm["type"] == "audio":
            audio.append(norm)
        else:
            sub.append(norm)

    def current_id(tracks: list[dict[str, Any]]) -> int | None:
        for t in tracks:
            if t.get("selected"):
                return t["id"]
        return None

    return {
        "available": True,
        "socket": discover_mpv_socket(),
        "audio": audio,
        "sub": sub,
        "aid": current_id(audio),
        "sid": current_id(sub),
    }


def set_track(kind: str, track_id: int | None) -> dict[str, Any]:
    """
    kind: 'audio' | 'sub'
    track_id: int or None for disabled ('no')
    """
    prop = "aid" if kind == "audio" else "sid"
    value: Any = "no" if track_id is None else int(track_id)
    reply = _command(["set_property", prop, value])
    err = reply.get("error")
    if err not in (None, "success"):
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
        except (TypeError, ValueError):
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
        except (TypeError, ValueError):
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
    if err not in (None, "success"):
        raise RuntimeError(err or "mpv error")
    out: dict[str, Any] = {"ok": True, "chapter": idx}
    try:
        out.update(list_chapters(fresh=True))
    except Exception:
        pass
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
    if err not in (None, "success"):
        raise RuntimeError(err or "mpv error")
    out: dict[str, Any] = {"ok": True, "delta": d}
    try:
        out.update(list_chapters(fresh=True))
    except Exception:
        pass
    return out


def register_mpv_ipc(app: Flask) -> None:
    @app.get("/api/mpv/tracks")
    def mpv_tracks():
        try:
            return jsonify(list_tracks())
        except FileNotFoundError:
            return jsonify(
                {
                    "available": False,
                    "audio": [],
                    "sub": [],
                    "aid": None,
                    "sid": None,
                    "error": "mpv IPC socket not found",
                }
            )
        except Exception as e:
            logger.debug("mpv tracks failed: %s", e)
            return jsonify(
                {
                    "available": False,
                    "audio": [],
                    "sub": [],
                    "aid": None,
                    "sid": None,
                    "error": str(e),
                }
            ), 503

    @app.post("/api/mpv/track")
    def mpv_set_track():
        body = request.get_json(silent=True) or {}
        kind = (body.get("type") or body.get("kind") or "").strip().lower()
        if kind in ("audio", "aid"):
            kind = "audio"
        elif kind in ("sub", "subtitle", "sid"):
            kind = "sub"
        else:
            return jsonify({"error": "type must be 'audio' or 'sub'"}), 400

        raw_id = body.get("id", body.get("track", "__missing__"))
        if raw_id == "__missing__":
            return jsonify({"error": "id required (int or null for off)"}), 400
        if raw_id is None or (
            isinstance(raw_id, str) and raw_id.strip().lower() in ("", "no", "none", "off")
        ):
            track_id = None
        else:
            try:
                track_id = int(raw_id)
            except (TypeError, ValueError):
                return jsonify({"error": "id must be int or null"}), 400
            if track_id <= 0:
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
            logger.debug("mpv set track failed: %s", e)
            return jsonify({"error": str(e)}), 503

    @app.get("/api/mpv/chapters")
    def mpv_chapters():
        try:
            return jsonify(list_chapters())
        except FileNotFoundError:
            return jsonify(
                {
                    "available": False,
                    "path": None,
                    "chapters": [],
                    "chapter": None,
                    "count": 0,
                    "error": "mpv IPC socket not found",
                }
            )
        except Exception as e:
            logger.debug("mpv chapters failed: %s", e)
            return jsonify(
                {
                    "available": False,
                    "path": None,
                    "chapters": [],
                    "chapter": None,
                    "count": 0,
                    "error": str(e),
                }
            ), 503

    @app.post("/api/mpv/chapter")
    def mpv_set_chapter():
        """
        Body: { "index": N } absolute 0-based chapter, or { "delta": ±1 }
        for mpv-native relative chapter seek (preferred for next/prev).
        """
        body = request.get_json(silent=True) or {}
        if "delta" in body and body.get("delta") is not None:
            try:
                delta = int(body.get("delta"))
            except (TypeError, ValueError):
                return jsonify({"error": "delta must be int"}), 400
            if delta == 0:
                return jsonify({"error": "delta must be non-zero"}), 400
            try:
                return jsonify(step_chapter(delta))
            except FileNotFoundError:
                return jsonify({"error": "mpv IPC socket not found", "available": False}), 503
            except Exception as e:
                logger.debug("mpv step chapter failed: %s", e)
                return jsonify({"error": str(e)}), 503

        raw = body.get("index", body.get("chapter", "__missing__"))
        if raw == "__missing__":
            return jsonify({"error": "index or delta required"}), 400
        try:
            index = int(raw)
        except (TypeError, ValueError):
            return jsonify({"error": "index must be int"}), 400
        if index < 0:
            return jsonify({"error": "index must be >= 0"}), 400
        try:
            result = set_chapter(index)
            return jsonify(result)
        except FileNotFoundError:
            return jsonify({"error": "mpv IPC socket not found", "available": False}), 503
        except Exception as e:
            logger.debug("mpv set chapter failed: %s", e)
            return jsonify({"error": str(e)}), 503


# ---------------------------------------------------------------------------
# Playback control used by the managed-mpv path (replaces playerctl for us).
# ---------------------------------------------------------------------------

def get_playback_state() -> dict[str, Any]:
    """Return pause, time-pos, duration, volume, mute, path/media-title."""
    if not discover_mpv_socket():
        return {"available": False}
    client = mpv_client.get_mpv_client()
    if not client.ensure_connected(0.3):
        return {"available": False}

    out: dict[str, Any] = {"available": True, "socket": client.socket_path}
    # pause is asked for, not cached: callers sample right after their own writes.
    # Right after a new connection the cache may not hold mpv's initial values yet;
    # the defaults below then match those of an unavailable property.
    out["paused"] = bool(client.get_fresh("pause", True))
    out["position"] = client.position() or 0.0
    dur = client.get("duration")
    out["duration"] = float(dur) if dur is not None else None
    vol = client.get("volume")
    out["volume"] = (float(vol) if vol is not None else 100.0) / 100.0  # mpv 0-100 → 0-1
    out["muted"] = bool(client.get("mute", False))
    out["path"] = client.get("path")
    out["media_title"] = client.get("media-title") or client.get("filename")
    out["eof"] = bool(client.get("eof-reached", False))
    return out


def set_pause(paused: bool, *, autostart: bool = True) -> dict[str, Any]:
    reply = _command(["set_property", "pause", bool(paused)], autostart=autostart)
    err = reply.get("error")
    if err not in (None, "success"):
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "paused": bool(paused)}


def seek_absolute(seconds: float, *, autostart: bool = True) -> dict[str, Any]:
    reply = _command(["set_property", "time-pos", float(max(0.0, seconds))], autostart=autostart)
    err = reply.get("error")
    if err not in (None, "success"):
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "position": float(max(0.0, seconds))}


def seek_relative(delta: float) -> dict[str, Any]:
    reply = _command(["seek", float(delta), "relative"])
    err = reply.get("error")
    if err not in (None, "success"):
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "delta": float(delta)}


def set_mute(muted: bool) -> dict[str, Any]:
    reply = _command(["set_property", "mute", bool(muted)])
    err = reply.get("error")
    if err not in (None, "success"):
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "muted": bool(muted)}


def set_volume_fraction(level: float) -> dict[str, Any]:
    """level in 0.0–1.0 (playerctl-compatible)."""
    pct = max(0.0, min(1.0, float(level))) * 100.0
    reply = _command(["set_property", "volume", pct])
    err = reply.get("error")
    if err not in (None, "success"):
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "volume": pct / 100.0}


def set_rate(rate: float, *, autostart: bool = True) -> dict[str, Any]:
    """Playback speed (1.0 = normal). Clamped to a sensible range."""
    r = max(0.25, min(4.0, float(rate)))
    reply = _command(["set_property", "speed", r], autostart=autostart)
    err = reply.get("error")
    if err not in (None, "success"):
        raise RuntimeError(err or "mpv error")
    return {"ok": True, "rate": r}


def load_file(
    path: str,
    *,
    replace: bool = True,
    start: float | None = None,
    pause: bool | None = None,
    autostart: bool = True,
) -> dict[str, Any]:
    """Load a file; apply start/pause via properties (loadfile 4th arg is fragile)."""
    mode = "replace" if replace else "append"
    reply = _command(["loadfile", path, mode], autostart=autostart)
    err = reply.get("error")
    if err not in (None, "success"):
        raise RuntimeError(err or "mpv error")
    want_pause = True if pause is None else bool(pause)
    try:
        set_pause(True, autostart=autostart)
    except Exception:
        pass
    if start is not None and float(start) > 0.05:
        try:
            seek_absolute(float(start), autostart=autostart)
        except Exception as e:
            logger.debug("post-load seek to %.1f failed: %s", float(start), e)
    try:
        set_pause(want_pause, autostart=autostart)
    except Exception:
        pass
    return {"ok": True, "path": path, "mode": mode, "start": start, "pause": want_pause}


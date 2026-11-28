import base64
import configparser
import contextlib
import functools
import hashlib
import logging
import mimetypes
import os
import shutil
import subprocess
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from konkikai.mpv import thumbnail
from urllib.parse import unquote, urlparse
from flask import Flask, Response, jsonify, request, redirect, make_response, url_for, abort, send_from_directory, stream_with_context
import konkikai as _app
from konkikai import winproc
from konkikai.anilist import mapping as anilist_mapping
from konkikai.anilist import overrides as anilist_overrides
from konkikai.anilist import resolve as anilist_resolve
from konkikai.anilist import sessions as anilist_sessions
from konkikai.anilist import sync as anilist_sync
from konkikai.anilist import user_lists as anilist_user_lists
from konkikai.media import browser as media_browser
from konkikai.media import candidates as episode_candidates
from konkikai.media import ftp as ftp_search
from konkikai.media import imdb as imdb_resolve
from konkikai.media import parse as parse_media
from konkikai.media import resolve_title
from konkikai.mpv import audio_devices
from konkikai.mpv import client as mpv_client
from konkikai.mpv import ipc as mpv_ipc
from konkikai.web import events, notifications

def _sp():
    """Live SyncplayConnection (init_syncplay may run after this module loads)."""
    return _app.syncplay_connection
from flask_caching import Cache
from konkikai import config, logutil
from konkikai.web.client_identity import client_key
from konkikai.web.dual_server import DualServer, is_local_request
from konkikai.web.request_body import json_object

IGNORE_LIST = ["kdeconnect"]

app = Flask(__name__)
logutil.configure_logging()
logger = logging.getLogger(__name__)

def _mpv_snapshot() -> dict:
    """Status payload for owned mpv (same shape as build_player_snapshot)."""
    st = mpv_ipc.get_playback_state()
    if not st.get("available"):
        raise ValueError("mpv unavailable")
    paused = bool(st.get("paused", True))
    status = "Paused" if paused else "Playing"
    # An idle mpv (--idle=yes without a file) is not paused.
    if st.get("eof") or st.get("idle"):
        status = "Stopped"
    title = st.get("media_title") or st.get("path") or "mpv"
    if isinstance(title, str) and "/" in title:
        title = title.rsplit("/", 1)[-1]
    length = st.get("duration")
    length_i = int(float(length)) if length is not None else 0
    pos = float(st.get("position") or 0.0)
    vol = st.get("volume")
    return {
        "result": status,
        "title": title,
        "artist": "",
        "length": length_i,
        "position": pos,
        "volume": float(vol) if vol is not None else None,
        "muted": bool(st.get("muted", False)),
        "thumbnail": _mpv_thumbnail_route(st.get("path")),
        "player": "mpv",
    }


def _mpv_thumbnail_route(path: str | None) -> str | None:
    if not path:
        return None
    # Built from the URL map instead of url_for: the SSE status producer runs outside a request
    return app.url_map.bind("").build(
        "get_thumbnail", {"hash_": generate_thumbnail_hash(path), "player": "mpv"}
    )


cache = Cache(app, config={'CACHE_TYPE': 'SimpleCache'})

# Optional static frontend (PKGBUILD installs dist/ here).
# Explicit types: on Windows, mimetypes.guess_type(".js") is often text/plain,
# which makes <script type="module"> fail strict MIME checks (black UI).
_STATIC_MIME = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".htm": "text/html",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".map": "application/json",
    ".wasm": "application/wasm",
}

# Built-asset suffixes: never SPA-fallback these (wrong body + wrong MIME → blank UI).
_ASSET_SUFFIXES = tuple(_STATIC_MIME.keys())

for _ext, _mime in _STATIC_MIME.items():
    mimetypes.add_type(_mime, _ext)


def _www_root() -> Path | None:
    """Resolve static frontend dir at request time (env may be set after import)."""
    here = Path(__file__).resolve()
    candidates = [
        Path(os.environ["KONKIKAI_WWW"]) if os.environ.get("KONKIKAI_WWW") else None,
        Path("/usr/share/konkikai/www"),
        here.parents[2] / "www",
        # Monorepo dev / Windows PoC layouts
        here.parents[3] / "frontend" / "dist-spa",
        here.parents[3] / "frontend" / "dist",
    ]
    for p in candidates:
        if p and p.is_dir() and (p / "index.html").is_file():
            return p
    return None


def _send_www(root: Path, relative: str):
    """send_from_directory with correct MIME on every platform."""
    rel = relative.replace(chr(92), "/").lstrip("/")
    resp = send_from_directory(root, rel)
    mime = _STATIC_MIME.get(Path(rel).suffix.lower())
    if mime:
        resp.headers["Content-Type"] = mime
    return resp
media_browser.register_media_browser(app)
resolve_title.register_title_resolver(app)
parse_media.register_parse_media(app)
anilist_resolve.register_anilist_resolve(app)
anilist_mapping.register_anilist_mapping(app)
imdb_resolve.register_imdb_resolve(app)
mpv_ipc.register_mpv_ipc(app)
ftp_search.register_ftp_search(app)
episode_candidates.register_episode_candidates(app)
audio_devices.register_audio_devices(app)
anilist_sync.register_anilist_sync(app)


# The producers mirror the error handling of /api/status, /api/mpv/tracks
# and /api/mpv/chapters, so a failure replaces the topic's previous value.
def _status_event() -> dict:
    try:
        return _mpv_snapshot()
    except (ValueError, TypeError):
        return {"available": False}


def _tracks_event() -> dict:
    try:
        return mpv_ipc.list_tracks()
    except FileNotFoundError:
        return mpv_ipc.TRACKS_UNAVAILABLE
    except Exception as e:
        return {**mpv_ipc.TRACKS_UNAVAILABLE, "error": str(e)}


def _chapters_event() -> dict:
    try:
        return mpv_ipc.list_chapters()
    except FileNotFoundError:
        return mpv_ipc.CHAPTERS_UNAVAILABLE
    except Exception as e:
        return {**mpv_ipc.CHAPTERS_UNAVAILABLE, "error": str(e)}


def _playlist_event() -> dict:
    sp = _sp()
    if not sp:
        return {"playlist": [], "current_item": None, "autoplay": False}
    return {
        "playlist": sp.get_playlist(),
        "current_item": sp.get_current_item(),
        "autoplay": bool(sp.get_autoplay()),
    }


def _room_payload(limit: int) -> dict:
    """``/api/room`` body; also the ``room`` event stream topic."""
    sp = _sp()
    if not sp:
        return {"ok": False, "error": "syncplay_not_connected", "users": [], "log": []}
    return {
        "ok": True,
        "room": getattr(sp, "room", None),
        "server": getattr(sp, "server", None),
        "self_name": getattr(sp, "name", None),
        "users": sp.get_room_users(),
        "last_pause": sp.get_last_pause(),
        "log": sp.get_log(limit),
        "connected": bool(getattr(sp, "connected", lambda: False)()
                          if callable(getattr(sp, "connected", None))
                          else getattr(sp, "_connected", False)),
    }


def _sync_payload() -> dict:
    """``/api/room/sync`` body; also the ``sync`` event stream topic."""
    sp = _sp()
    status = sp.get_sync_status() if sp else None
    if status is None:
        return {"ok": False}
    return {"ok": True, **status}


def _register_event_topics() -> None:
    hub = events.get_hub()
    hub.register("playlist", _playlist_event)
    hub.register(
        "anilist",
        lambda: {
            "rev": anilist_sessions.revision(),
            "watchEnabled": anilist_sync.watch_enabled(),
            "listRev": anilist_user_lists.revision(),
            "mappingRev": anilist_overrides.revision(),
        },
    )
    hub.register("room", lambda: _room_payload(80), local_only=True)
    hub.register("sync", _sync_payload, local_only=True)
    hub.register("downloads", ftp_search.downloads_snapshot)
    hub.register("notifications", lambda: {"seq": notifications.latest_seq()})
    if not mpv_ipc.owns_mpv():
        return
    hub.register("status", _status_event, dedupe=False)
    hub.register("tracks", _tracks_event)
    hub.register("chapters", _chapters_event)
    mpv_client.get_mpv_client().subscribe(_on_mpv_event)


def _on_mpv_event(ev: mpv_client.MpvEvent) -> None:
    events.get_hub().notify(*events.mpv_event_topics(ev))
    _resume_partial_on_load(ev)


def _resume_partial_on_load(ev: mpv_client.MpvEvent) -> None:
    if ev.kind == "property" and ev.name == "path":
        ftp_search.on_mpv_path(ev.value)


_register_event_topics()

# Shared dual-listener controller (started from konkikai.__main__ / launcher).
dual_server: DualServer | None = None


def get_dual_server() -> DualServer | None:
    return dual_server


@app.before_request
def _host_allowlist_loopback():
    """DNS-rebinding protection for the loopback listener only."""
    if not is_local_request():
        return
    host = (request.host or "").split(":")[0].strip().lower()
    if host not in ("127.0.0.1", "localhost", "::1"):
        logger.warning("Rejected loopback request with Host=%r", request.host)
        abort(400)


def _client_session_args() -> dict:
    # EventSource cannot set headers, so /api/events passes the identity as query parameters.
    return {
        "client_id": request.headers.get("X-Client-Id") or request.args.get("client_id"),
        "remote": logutil.client_ip_from_request(request),
        "ua": request.headers.get("User-Agent", ""),
        "device_hint": request.headers.get("X-Client-Device") or request.args.get("device"),
        "page_host": request.headers.get("X-Client-Page-Host") or request.args.get("page_host"),
    }


@app.before_request
def _track_client_session():
    # Session tracking for API polls only.
    path = request.path or ""
    if not path.startswith("/api"):
        return
    logutil.sessions.touch(**_client_session_args())




@cache.memoize(timeout=1)
def run_playerctl_cached(command, args=[], player=None):
    return run_playerctl(command, args, player)

def run_playerctl(command, args=[], player=None):
    # Owned mpv is not on MPRIS; never shell out to playerctl for it.
    if mpv_ipc.owns_mpv() and (not player or str(player).startswith("mpv")):
        logger.debug("playerctl %s skipped for owned mpv", command)
        return None
    ignore_args = [f"--ignore-player={player}" for player in IGNORE_LIST]
    player_arg = [f"--player={player}"] if player else []
    full_command = ["playerctl"] + ignore_args + player_arg + [command] + args
    try:
        proc = winproc.run(
            full_command,
            capture_output=True,
            text=True,
            timeout=8,
        )
    except FileNotFoundError:
        logutil.rate_limit.warning(
            "playerctl-missing",
            "playerctl binary not found on PATH",
            interval_s=300.0,
        )
        return None
    except subprocess.TimeoutExpired:
        logger.warning("playerctl timed out: %s", " ".join(full_command[1:6]))
        return None

    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0:
        first = err.splitlines()[0] if err else f"exit {proc.returncode}"
        # Routine when no MPRIS player matches — never interesting at INFO.
        if "No player could handle this command" in err:
            logutil.rate_limit.debug(
                f"playerctl:noplayer:{command}:{player or '*'}",
                "playerctl %s%s: %s",
                command,
                f" ({player})" if player else "",
                first,
                interval_s=60.0,
            )
        elif any(
            s in err
            for s in ("Connection refused", "No players found", "Player not found")
        ):
            logutil.rate_limit.warning(
                f"playerctl:{first[:60]}:{command}:{player or '*'}",
                "playerctl %s%s: %s",
                command,
                f" ({player})" if player else "",
                first,
                interval_s=30.0,
            )
        elif err and command not in ("status", "metadata", "position", "volume", "--list-all"):
            logutil.rate_limit.warning(
                f"playerctl-fail:{command}:{player or '*'}",
                "playerctl %s failed: %s",
                command,
                first[:160],
                interval_s=30.0,
            )
        return None
    return out if out else ""

@app.route('/api/syncplay_playlist')
def get_syncplay_playlist():
    payload = {"playlist": _sp().get_playlist() if _sp() else []}
    payload["autoplay"] = bool(_sp().get_autoplay()) if _sp() else False
    return jsonify(payload)

@app.route('/api/syncplay_current')
def fetch_syncplay_current():
    item = _sp().get_current_item() if _sp() else None
    autoplay = bool(_sp().get_autoplay()) if _sp() else False
    return jsonify({"current_item": item, "autoplay": autoplay})

@app.route('/api/syncplay_playlist', methods=['POST'])
def update_syncplay_playlist():
    """Apply playlist changes.

    Preferred body (delta — race-safe across concurrent playerctl clients)::

        {"ops": [{"op": "add", "paths": ["…"]}, …]}

    Legacy full replace still accepted::

        {"playlist": ["…", …]}
    """
    try:
        if not _sp():
            return jsonify({"error": "Syncplay connection not initialized"}), 500
        body = json_object()
        ops = body.get("ops")
        if isinstance(ops, list) and ops:
            result = _sp().apply_playlist_ops(ops)
            logger.info(
                "playlist ops applied (%d ops → %d items)",
                len(ops),
                len(result),
            )
            return jsonify({
                "message": "Playlist updated successfully",
                "playlist": result,
            }), 200
        if "playlist" in body:
            new_playlist = body["playlist"]
            if not isinstance(new_playlist, list):
                return jsonify({"error": "playlist must be a list"}), 400
            _sp().update_playlist(new_playlist)
            logger.info("playlist replaced (%d items)", len(new_playlist))
            return jsonify({
                "message": "Playlist updated successfully",
                "playlist": list(new_playlist),
            }), 200
        return jsonify({"error": "ops or playlist required"}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/")
def index():
    """Serve SPA index when www/ is installed; otherwise API-only JSON."""
    root = _www_root()
    if root is not None and (root / "index.html").is_file():
        return _send_www(root, "index.html")
    return jsonify(
        {
            "ok": True,
            "service": "konkikai",
            "message": "API only; open the frontend (not this port in a browser).",
            "local": is_local_request(),
        }
    )


@app.route("/<path:asset>")
def static_frontend(asset: str):
    """Serve built frontend assets; never shadow /api."""
    root = _www_root()
    if asset.startswith("api/") or root is None:
        abort(404)
    # Normalize URL path to a relative path under root (forward slashes).
    rel = asset.replace(chr(92), "/").lstrip("/")
    root_resolved = root.resolve()
    target = (root / rel).resolve()
    try:
        target.relative_to(root_resolved)
    except ValueError:
        abort(404)
    if target.is_file():
        return _send_www(root, rel)
    # SPA fallback only for navigations, not for missing hashed assets.
    lower = rel.lower()
    if lower.endswith(_ASSET_SUFFIXES):
        abort(404)
    if (root / "index.html").is_file():
        return _send_www(root, "index.html")
    abort(404)


@app.route("/api/notifications")
def notifications_page():
    """Notification log entries after the cursor ``after`` visible to this browser.

    Without a valid ``after`` no entries are returned, only the newest ``seq``,
    which a browser without a stored cursor takes as its starting point.
    """
    browser_id = client_key()
    page = notifications.read(browser_id, _browser_account(browser_id), _cursor_arg("after"))
    return jsonify({"ok": True, **page})


def _browser_account(browser_id: str) -> int | None:
    user_id = (anilist_sessions.get_browser(browser_id) or {}).get("user_id")
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        return None
    return user_id


def _cursor_arg(name: str) -> int | None:
    try:
        return int(request.args[name])
    except (KeyError, ValueError):
        return None


@app.route("/api/capabilities")
def capabilities():
    """
    Runtime capabilities for the single frontend build.

    `local` is True only when this request hit the loopback listener.
    LAN clients can never obtain local=true (Host allowlist + separate bind).
    `can_open_url` mirrors that: only the host may ask the OS to open links.
    """
    local = is_local_request()
    ds = get_dual_server()
    payload = {
        "ok": True,
        "local": local,
        "can_open_url": local,
        "player": "mpv",
        "lan": {
            "running": bool(ds and ds.lan_running),
            "port": ds.lan_port if ds else 8080,
        },
    }
    if local and ds and ds.loopback_port is not None:
        payload["loopback_port"] = ds.loopback_port
    return jsonify(payload)


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _open_url_guard() -> tuple[int, str] | None:
    """
    Cheap CSRF / simple-request guards for the host-only open_url endpoint.

    Returns (status, error) to reject, or None to allow.
    `is_local_request()` is the primary gate (loopback listener tag, not Host).
    """
    if not is_local_request():
        return 403, "only the host can open URLs"
    # Force a CORS preflight for cross-origin callers (text/plain simple POSTs
    # would otherwise reach us without one).
    if request.mimetype != "application/json":
        return 415, "content-type must be application/json"
    # Default to same-origin when the header is absent (non-browser clients /
    # older browsers). Reject anything that is clearly cross-site.
    site = (request.headers.get("Sec-Fetch-Site") or "same-origin").lower()
    if site not in ("same-origin", "none", "same-site"):
        return 403, "cross-site requests are not allowed"
    origin = request.headers.get("Origin")
    if origin:
        try:
            hostname = (urlparse(origin).hostname or "").lower()
        except Exception:
            return 403, "invalid origin"
        # Fixed loopback allowlist only — never trust request.host (rebinding).
        if hostname and hostname not in _LOOPBACK_HOSTS:
            return 403, "origin not allowed"
    return None


@app.route("/api/open_url", methods=["POST"])
def open_url():
    """
    Open an http(s) URL in the host's default browser.

    Intended for SPA app-mode (--app / display-mode: standalone) so external
    links (AniList, IMDb, OAuth) leave the locked-down window. Only the
    loopback host may call this; LAN clients stay sandboxed.
    """
    denied = _open_url_guard()
    if denied is not None:
        status, err = denied
        return jsonify({"ok": False, "error": err}), status
    body = json_object()
    raw = body.get("url")
    if not isinstance(raw, str) or not raw.strip():
        return jsonify({"ok": False, "error": "url required"}), 400
    url = raw.strip()
    if len(url) > 2048:
        return jsonify({"ok": False, "error": "url too long"}), 400
    if any(ord(c) < 32 for c in url):
        return jsonify({"ok": False, "error": "url contains control characters"}), 400
    try:
        parsed = urlparse(url)
    except Exception:
        return jsonify({"ok": False, "error": "invalid url"}), 400
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https") or not parsed.hostname:
        return jsonify({"ok": False, "error": "only http(s) urls are allowed"}), 400
    # webbrowser.open can block (console browsers on Linux). Run off-thread
    # with a short join so real failures can still surface.
    result: dict[str, bool] = {}

    def _open() -> None:
        try:
            result["ok"] = bool(webbrowser.open(url, new=2))
        except Exception as e:
            logger.warning("open_url failed for %s: %s", url, e)
            result["ok"] = False

    t = threading.Thread(target=_open, name="open-url", daemon=True)
    t.start()
    t.join(timeout=1.0)
    if not t.is_alive() and not result.get("ok"):
        return jsonify({"ok": False, "error": "browser refused to open url"}), 500
    return jsonify({"ok": True})


@app.route("/api/lan", methods=["GET"])
def lan_status():
    ds = get_dual_server()
    if not ds:
        return jsonify({"ok": False, "error": "dual_server_not_started"}), 503
    st = ds.status()
    return jsonify({"ok": True, **st["lan"], "loopback": st["loopback"]})


@app.route("/api/lan", methods=["POST"])
def lan_control():
    """
    Start or stop the LAN HTTPS listener.

    Body: { "enabled": true|false }
    Only the host (loopback listener) may toggle it.
    """
    if not is_local_request():
        return jsonify({"ok": False, "error": "only the host can toggle the LAN listener"}), 403
    ds = get_dual_server()
    if not ds:
        return jsonify({"ok": False, "error": "dual_server_not_started"}), 503
    data = request.json if request.is_json else None
    if not isinstance(data, dict) or "enabled" not in data:
        return jsonify({"ok": False, "error": "enabled boolean required"}), 400
    enabled = bool(data.get("enabled"))
    if enabled:
        result = ds.start_lan()
        status = 200 if result.get("ok") else 409
        return jsonify(result), status
    result = ds.stop_lan()
    # stop_lan() only stops accepting; open streams of LAN clients would keep running.
    events.get_hub().close_subscriptions(local=False)
    return jsonify(result)


@app.route("/api/mpv", methods=["GET"])
def mpv_status():
    """Managed mpv process + IPC playback snapshot."""
    from konkikai.mpv.manager import get_mpv_manager

    mgr = get_mpv_manager()
    snap = mgr.status_snapshot()
    try:
        play = mpv_ipc.get_playback_state()
    except Exception as e:
        play = {"available": False, "error": str(e)}
    return jsonify({"ok": True, "manager": snap, "playback": play})




@app.errorhandler(config.ConfigError)
def config_error(e: config.ConfigError):
    logger.warning("%s", e)
    return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/media_directories", methods=["GET"])
def get_media_directories():
    dirs = config.read_media_directories()
    return jsonify({"ok": True, "directories": dirs, "path": str(config.config_path())})


LIBRARY_KEYS = ("ftpHost", "ftpDownloadDir", "rcloneRcAddr", "searchScript", "mpvPath", "mpvArgs")


def _host_only(what: str):
    return jsonify({"ok": False, "error": f"only the host can change {what}"}), 403


def _invalid_value(e: ValueError):
    """400 for a rejected value; a broken config file is left to `config_error`."""
    if isinstance(e, config.ConfigError):
        raise e
    return jsonify({"ok": False, "error": str(e)}), 400


def _save_failed(e: OSError):
    # The settings sheet shows `error` under the field,
    # so a failed write must not end as Flask's HTML 500.
    logger.warning("could not write config.toml: %s", e)
    return jsonify({"ok": False, "error": f"could not save config.toml: {e}"}), 500


@app.route("/api/media_directories", methods=["POST"])
def set_media_directories():
    """
    Replace `media.directories` in config.toml.

    Body: { "directories": ["/path/a", "/path/b"] }
    """
    if not is_local_request():
        return _host_only("media folders")
    data = request.json if request.is_json else None
    if not isinstance(data, dict) or "directories" not in data:
        return jsonify({"ok": False, "error": "directories array required"}), 400
    raw = data.get("directories")
    if not isinstance(raw, list):
        return jsonify({"ok": False, "error": "directories must be a list of strings"}), 400
    paths = [str(x).strip() for x in raw if str(x).strip()]
    try:
        result = config.write_media_directories(paths)
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    return jsonify(result)



def _configured_server() -> str:
    """The `host:port` that `init_syncplay()` would connect to."""
    return config.read_syncplay().server


@app.route("/api/syncplay_room", methods=["GET"])
def get_syncplay_room():
    """Current room, server + connection (empty room means not connected)."""
    sp = _sp()
    settings = config.read_syncplay()
    room = (getattr(sp, "room", None) if sp else None) or settings.room
    connected = False
    if sp:
        try:
            connected = bool(sp.connected() if callable(getattr(sp, "connected", None)) else sp._connected)
        except Exception:
            connected = bool(getattr(sp, "_connected", False))
    return jsonify({
        "ok": True,
        "room": room,
        "name": (getattr(sp, "name", None) if sp else None) or settings.name,
        "server": sp.server if sp else _configured_server(),
        "connected": connected and bool(room),
    })


@app.route("/api/syncplay_room", methods=["POST"])
def set_syncplay_room():
    """
    Switch Syncplay room, and optionally the server.
    Body: { "room": "name", "server"?: "host:port" }.
    Empty room disconnects and stays offline.
    Persists both to config.toml when possible,
    Adding a non-empty room also appends it to `saved_rooms` when missing.
    """
    data = request.json if request.is_json else None
    if not isinstance(data, dict) or "room" not in data:
        return jsonify({"ok": False, "error": "room string required"}), 400
    room = str(data.get("room") or "").strip()
    raw_server = str(data.get("server") or "").strip()
    # Validate everything first, so that a bad room never leaves a changed server behind.
    try:
        config.require_single_line("room", room)
        address = config.parse_server_address(raw_server) if raw_server else None
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    try:
        config.write_room(room)
    except OSError as e:
        logger.warning("could not persist room to config.toml: %s", e)
    # Free-form join also remembers the room in the configured list.
    if room:
        try:
            saved = config.read_saved_rooms(include_current=False)
            if room not in saved:
                config.write_saved_rooms([room, *saved])
        except OSError as e:
            logger.warning("could not persist saved room to config.toml: %s", e)
    new_server = None
    if address:
        host, port = address
        new_server = f"{host}:{port}"
        try:
            config.write_server(host, port)
        except OSError as e:
            logger.warning("could not persist server to config.toml: %s", e)
    sp = _sp()
    if sp is None:
        from konkikai import init_syncplay
        # Only init if non-empty room
        if room:
            sp = init_syncplay()
            if sp:
                sp.room = room
                # start() returns early without a configured room, so nothing else notifies.
                sp._notify_ui("playlist", "room")
        return jsonify({
            "ok": True,
            "room": room,
            "connected": bool(room),
            "server": sp.server if sp else _configured_server(),
            "rooms": config.read_saved_rooms(),
        })
    result = sp.switch_room(room, server=new_server)
    if isinstance(result, dict):
        result = {**result, "rooms": config.read_saved_rooms()}
    return jsonify(result)


@app.route("/api/syncplay_name", methods=["GET"])
def get_syncplay_name():
    """Configured Syncplay display name (what this client joins as)."""
    settings = config.read_syncplay()
    sp = _sp()
    return jsonify({
        "ok": True,
        "name": (getattr(sp, "original_name", None) if sp else None) or settings.name,
        "configured": settings.name,
    })


@app.route("/api/syncplay_name", methods=["POST"])
def set_syncplay_name():
    """
    Set the Syncplay display name persisted in config.toml.
    Body: { "name": "..." }. Empty becomes the default.
    Takes effect on the next join or reconnect.
    """
    if not is_local_request():
        return _host_only("Syncplay name")
    data = request.json if request.is_json else None
    if not isinstance(data, dict) or "name" not in data:
        return jsonify({"ok": False, "error": "name string required"}), 400
    if not isinstance(data["name"], str):
        return jsonify({"ok": False, "error": "name must be a string"}), 400
    try:
        name = config.write_name(data["name"])
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    sp = _sp()
    if sp is not None:
        # Keep the preferred name for the next Hello; the live room nick stays until reconnect.
        sp.original_name = name
    return jsonify({"ok": True, "name": name})


def _syncplay_from_doc(doc) -> config.SyncplaySettings:
    """The SyncplaySettings a written `doc` would yield, without touching disk."""
    from collections.abc import Mapping

    table = doc.get("syncplay") if hasattr(doc, "get") else None
    if not isinstance(table, Mapping):
        return config.SyncplaySettings()
    name = table.get("name")
    room = table.get("room")
    server = table.get("server")
    return config.SyncplaySettings(
        server=str(server).strip() if server else config.DEFAULT_SERVER,
        name=str(name).strip() if name else config.DEFAULT_NAME,
        room=str(room).strip() if room else config.DEFAULT_ROOM,
    )


def _backup_config(target: Path) -> Path:
    """Copy `target` to a unique timestamped `.bak`; does not prune."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_path = target.with_name(f"{target.name}.{stamp}.bak")
    n = 0
    while backup_path.exists():
        n += 1
        backup_path = target.with_name(f"{target.name}.{stamp}-{n}.bak")
    shutil.copy2(target, backup_path)
    return backup_path


def _prune_config_backups(target: Path, keep: Path | None = None, *, limit: int = 5) -> None:
    """Keep the newest `limit` timestamped backups by name; always retain `keep`."""
    # Names sort by the embedded timestamp; do not use mtime — copy2 preserves the
    # source file's mtime, so a fresh backup of an old config would look old.
    backups = sorted(
        target.parent.glob(f"{target.name}.*.bak"),
        key=lambda p: p.name,
        reverse=True,
    )
    retained = 0
    for path in backups:
        if keep is not None and path.resolve() == keep.resolve():
            retained += 1
            continue
        if retained < limit:
            retained += 1
            continue
        with contextlib.suppress(OSError):
            path.unlink()


@app.route("/api/import_syncplay", methods=["POST"])
def api_import_syncplay():
    """
    Seed config.toml from the official Syncplay ini (same settings mapping as
    `konkikai import-syncplay`, without the one-time legacy file moves).

    Body: { "force"?: bool }.
    Without force, refuses when config.toml already exists (HTTP 409).
    With force, copies the existing file to a timestamped `.bak` first.
    `write_document` replaces atomically once the ini has been parsed.
    """
    if not is_local_request():
        return _host_only("import from Syncplay")
    from konkikai.migrate import config_from_syncplay
    from konkikai.syncplay import ini as syncplay_ini

    body = request.json if request.is_json else None
    if body is None:
        body = {}
    if not isinstance(body, dict):
        return jsonify({"ok": False, "error": "JSON object required"}), 400
    if "force" in body and not isinstance(body["force"], bool):
        return jsonify({"ok": False, "error": "force must be a boolean"}), 400
    force = body.get("force", False)
    ini_path = syncplay_ini.DEFAULT_SYNCPLAY_INI
    if not ini_path.is_file():
        return jsonify({
            "ok": False,
            "error": f"{ini_path} does not exist",
        }), 404
    target = config.config_path()
    if target.exists() and not force:
        return jsonify({
            "ok": False,
            "error": f"{target} already exists; pass force to replace it",
            "exists": True,
        }), 409
    try:
        doc = config_from_syncplay(ini_path)
    except (configparser.Error, UnicodeDecodeError, ValueError, TypeError, OSError) as e:
        # OSError here is a failed ini read, not a config.toml write.
        return jsonify({"ok": False, "error": f"could not read Syncplay settings: {e}"}), 400

    settings = _syncplay_from_doc(doc)
    backup_path = None
    try:
        if target.exists() and force:
            backup_path = _backup_config(target)
        # Atomic replace of a complete document (see config._replace_file).
        config.write_document(doc, target)
    except OSError as e:
        return _save_failed(e)

    if backup_path is not None:
        _prune_config_backups(target, keep=backup_path)

    sp = _sp()
    if sp is not None:
        # Preferred name for the next Hello; live room nick stays until reconnect.
        sp.original_name = settings.name
    return jsonify({
        "ok": True,
        "path": str(target),
        "from": str(ini_path),
        "name": settings.name,
        "room": settings.room,
        "server": settings.server,
        "backup": str(backup_path) if backup_path is not None else None,
    })


@app.route("/api/room", methods=["GET"])
def room_status():
    """Users in the Syncplay room and recent log (for local UI panels)."""
    limit = 100
    try:
        limit = int(request.args.get("log_limit") or 100)
    except (TypeError, ValueError):
        limit = 100
    payload = _room_payload(limit)
    return jsonify(payload), 200 if payload["ok"] else 503


@app.route("/api/room/sync", methods=["GET"])
def room_sync_status():
    """Room playhead and our reply of the latest Syncplay ping."""
    return jsonify(_sync_payload())

@app.route('/api/players')
def get_players():
    if mpv_ipc.owns_mpv():
        from konkikai.mpv.manager import get_mpv_manager
        mgr = get_mpv_manager()
        if mgr.running:
            return ["mpv"]
        return []
    players = run_playerctl_cached('--list-all')
    return players.split('\n') if players else []

def get_thumbnail_url(player):
    if mpv_ipc.owns_mpv() and (not player or str(player).startswith("mpv")):
        return mpv_ipc.get_playback_state().get("path")
    for field in ["mpris:artUrl", "xesam:url"]:
        if url := run_playerctl_cached("metadata", [field], player=player):
            return url

def generate_thumbnail_hash(url):
    if not url:
        return
    return base64.urlsafe_b64encode(hashlib.md5(url.encode("utf8")).digest()).decode("utf8")

def build_player_snapshot(player):
    """
    Combined status + metadata + volume for one player.
    Raises TypeError/ValueError when metadata is unusable — same failure mode as
    the old /api/metadata 400 (used by the frontend to drop dormant MPRIS stubs).
    """
    status = run_playerctl_cached('status', player=player)
    title = run_playerctl_cached("metadata", ["title"], player=player)
    artist = run_playerctl_cached("metadata", ["artist"], player=player)
    if artist is None:
        artist = 'Unknown Artist'
    if title is None:
        title = 'Unknown Title'
    length = run_playerctl_cached("metadata", ["mpris:length"], player=player)
    position = run_playerctl_cached("position", player=player)
    volume_raw = run_playerctl_cached("volume", player=player)
    volume = float(volume_raw) if volume_raw is not None else None
    thumb_hash = generate_thumbnail_hash(get_thumbnail_url(player))
    return {
        "result": status,
        "title": title,
        "artist": artist,
        "length": int(length) // 1000000,
        # Sub-second position so long-lived UI clocks can re-anchor smoothly.
        "position": float(position),
        "volume": volume,
        "thumbnail": url_for("get_thumbnail", hash_=thumb_hash, player=player) if thumb_hash else None,
    }

@app.route('/api/status')
def get_status():
    """Playback status plus metadata and volume in one round-trip."""
    player = request.args.get('player')
    try:
        if mpv_ipc.owns_mpv() and (not player or player == "mpv" or str(player).startswith("mpv")):
            return jsonify(_mpv_snapshot())
        return jsonify(build_player_snapshot(player))
    except (ValueError, TypeError, subprocess.CalledProcessError):
        # Preserve 400 so clients can treat unreachable/dormant players as dead
        return jsonify({"error": "Unable to get metadata", "result": None}), 400

@app.route('/api/events')
def event_stream():
    """Server-Sent Events stream of the hub's topics (see ``events``)."""
    local = is_local_request()
    session_args = _client_session_args()
    # The socket peer, not the proxy headers of the session's address, which a client can set.
    remote = request.remote_addr

    def gen():
        hub = events.get_hub()
        sub = hub.subscribe(local=local, remote=remote)
        try:
            yield "retry: 2000\n\n"
            while True:
                logutil.sessions.touch(**session_args)
                item = sub.get(timeout=events.KEEPALIVE_S)
                if item is not None:
                    yield events.format_sse(*item)
                    continue
                if sub.closed:
                    return
                # A failing keepalive write is how werkzeug notices a gone client.
                yield ": keepalive\n\n"
        finally:
            hub.unsubscribe(sub)

    return Response(
        stream_with_context(gen()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )

def _mpv_errors_as_503(view):
    """Answer a failing mpv command with a JSON 503, like the track and chapter routes."""
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except FileNotFoundError:
            return jsonify({"error": "mpv IPC socket not found", "available": False}), 503
        # RuntimeError is an mpv error reply; other OSErrors are failed connections.
        except (RuntimeError, OSError) as e:
            logutil.rate_limit.warning("mpv-command", "mpv command failed: %s", e, logger=logger)
            return jsonify({"error": str(e)}), 503
    return wrapper

@app.route('/api/<command>')
@_mpv_errors_as_503
def api(command):
    player = request.args.get('player')
    valid_commands = ['play', 'pause', 'play-pause', 'next', 'previous']
    if command not in valid_commands:
        return jsonify({"error": "Invalid command"}), 400
    if mpv_ipc.owns_mpv():
        if command == "play":
            mpv_ipc.set_pause(False)
            return jsonify({"result": "Playing"})
        if command == "pause":
            mpv_ipc.set_pause(True)
            return jsonify({"result": "Paused"})
        if command == "play-pause":
            st = mpv_ipc.get_playback_state()
            mpv_ipc.set_pause(not bool(st.get("paused", True)))
            return jsonify({"result": "ok"})
        # next/previous: no-op for single-file owned mpv (playlist is Syncplay)
        return jsonify({"result": "ok"})
    result = run_playerctl(command, player=player)
    return jsonify({"result": result})

@app.route('/api/volume/<float:level>')
@_mpv_errors_as_503
def set_volume(level):
    player = request.args.get('player')
    if mpv_ipc.owns_mpv():
        mpv_ipc.set_volume_fraction(level)
        return jsonify({"result": "Volume set"})
    # playerctl volume <N> prints nothing on success; None means the command failed
    result = run_playerctl("volume", [f"{level:.2f}"], player=player)
    return jsonify({"result": "Volume set" if result is not None else "Error setting volume"})

@app.route('/api/mute/<int:muted>')
@_mpv_errors_as_503
def set_mute(muted):
    # MPRIS (and thus playerctl) has no mute; clients fall back to volume 0.
    if not mpv_ipc.owns_mpv():
        return jsonify({"error": "Mute not supported"}), 501
    mpv_ipc.set_mute(bool(muted))
    return jsonify({"result": "Mute set", "muted": bool(muted)})

@app.route('/api/volume')
def get_volume():
    player = request.args.get('player')
    if mpv_ipc.owns_mpv():
        st = mpv_ipc.get_playback_state()
        if not st.get("available"):
            return jsonify({"error": "Unable to get volume"}), 400
        return jsonify({"volume": st["volume"], "muted": st["muted"]})
    result = run_playerctl_cached("volume", player=player)
    if result:
        return jsonify({"volume": float(result)})
    return jsonify({"error": "Unable to get volume"}), 400

@app.route('/api/seek/<string:seconds>')
@_mpv_errors_as_503
def seek(seconds):
    player = request.args.get('player')
    try:
        seconds = int(seconds)
        if mpv_ipc.owns_mpv():
            mpv_ipc.seek_relative(seconds)
            return jsonify({"result": "Position changed"})
        current_raw = run_playerctl("position", player=player)
        if current_raw is None:
            return jsonify({"error": "Unable to read position"}), 400
        new_position = max(0, float(current_raw) + seconds)
        # playerctl prints nothing on a successful position set → empty string, not an error
        result = run_playerctl("position", [str(new_position)], player=player)
        if result is None:
            return jsonify({"error": "Error changing position"}), 400
        return jsonify({"result": "Position changed", "position": new_position})
    except ValueError:
        return jsonify({"error": "Invalid seek value"}), 400

@app.route('/api/seek_absolute/<int:position>')
@_mpv_errors_as_503
def seek_absolute(position):
    player = request.args.get('player')
    if mpv_ipc.owns_mpv():
        mpv_ipc.seek_absolute(float(max(0, int(position))))
        return jsonify({"result": "ok"})
    # playerctl position <N> returns no stdout on success; None means the command failed
    result = run_playerctl("position", [str(max(0, int(position)))], player=player)
    if result is None:
        return jsonify({"error": "Error changing position"}), 400
    return jsonify({"result": "Position changed", "position": int(position)})

@app.route('/thumb/<string:hash_>.webp')
def get_thumbnail(hash_):
    player = request.args.get('player')
    url = get_thumbnail_url(player)
    if not url:
        return ("", 204)
    urlhash = generate_thumbnail_hash(url)
    if urlhash and hash_ != urlhash:
        return redirect(url_for("get_thumbnail", hash_=urlhash, player=player))
    try:
        blob = thumbnail.generate(url)
        if not blob:
            return ("", 204)
        response = make_response(blob)
        response.headers.set('Content-Type', 'image/webp')
        return response
    except Exception as e:
        logutil.rate_limit.warning("thumbnail", "thumbnail error: %s", e, logger=logger)
        return ("", 204)

@app.route('/api/metadata')
def get_metadata():
    """Legacy endpoint — prefer /api/status which includes the same fields."""
    player = request.args.get('player')
    try:
        if mpv_ipc.owns_mpv() and (not player or str(player).startswith("mpv")):
            snap = _mpv_snapshot()
        else:
            snap = build_player_snapshot(player)
        return jsonify({
            "title": snap["title"],
            "artist": snap["artist"],
            "length": snap["length"],
            "position": snap["position"],
            "thumbnail": snap["thumbnail"],
        })
    except (ValueError, subprocess.CalledProcessError, TypeError):
        return jsonify({"error": "Unable to get metadata"}), 400

@app.route('/api/syncplay_set_index', methods=['POST'])
def set_syncplay_index():
    try:
        data = json_object()
        if not data:
            return jsonify({"error": "Invalid request data"}), 400

        index = data.get('index')
        if index is None:
            return jsonify({"error": "Index is required"}), 400

        if not isinstance(index, int) or isinstance(index, bool):
            return jsonify({"error": "Index must be an integer"}), 400

        if _sp():
            if not 0 <= index < len(_sp().playlist):
                return jsonify({"error": "Index out of range"}), 400
            _sp().set_playlist_index(index)
            logger.debug("playlist index → %s", index)
            return jsonify({"message": "Playlist index changed successfully"}), 200
        else:
            return jsonify({"error": "Syncplay connection not initialized"}), 500

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/syncplay_ready_hold', methods=['POST'])
def syncplay_ready_hold():
    """
    One-shot: mark the Syncplay pseudo-client not-ready for N seconds, then
    auto-restore ready. Used by display modeset scripts so Syncplay autoplay
    cannot unpause the room during hardware resync.

    Body JSON: { "seconds": 5.8 }  (optional; default 6.0)
    Works only when Syncplay autoplay is enabled (UI toggle or env).
    """
    if not _sp():
        return jsonify({"ok": False, "error": "syncplay_not_connected"}), 503
    data = request.json if request.is_json else None
    seconds = 6.0
    if isinstance(data, dict) and data.get("seconds") is not None:
        seconds = data.get("seconds")
    result = _sp().hold_not_ready(seconds)
    status = 200 if result.get("ok") else 400
    if result.get("error") == "pretend_playing_disabled":
        status = 409
    return jsonify(result), status


@app.route('/api/syncplay_ready_hold', methods=['GET'])
def syncplay_ready_hold_status():
    """Return current not-ready hold status (for debugging / scripts)."""
    if not _sp():
        return jsonify({"ok": False, "error": "syncplay_not_connected"}), 503
    status = _sp().ready_hold_status()
    status["ok"] = True
    return jsonify(status)


@app.route('/api/syncplay_autoplay', methods=['GET'])
def get_syncplay_autoplay():
    """Shared server setting: Syncplay autoplay via virtual ready client."""
    if not _sp():
        return jsonify({"ok": False, "autoplay": False, "error": "syncplay_not_connected"}), 503
    return jsonify({"ok": True, "autoplay": _sp().get_autoplay()})


@app.route('/api/syncplay_autoplay', methods=['POST'])
def set_syncplay_autoplay():
    """
    Enable/disable Syncplay autoplay (shared for all web UI clients on this server).

    Body: { "autoplay": true|false }
    """
    if not _sp():
        return jsonify({"ok": False, "error": "syncplay_not_connected"}), 503
    data = request.json if request.is_json else None
    if not isinstance(data, dict) or "autoplay" not in data:
        return jsonify({"ok": False, "error": "autoplay boolean required"}), 400
    enabled = bool(data.get("autoplay"))
    result = _sp().set_autoplay(enabled)
    if result.get("changed"):
        logger.debug("autoplay %s", "enabled" if enabled else "disabled")
    return jsonify(result)


@app.get("/api/syncplay_servers")
def api_syncplay_servers():
    """Saved servers with the active one merged in (`servers`) and as stored (`saved`)."""
    sp = _sp()
    saved = config.read_saved_servers()
    current = sp.server if sp else _configured_server()
    servers = saved if current in saved else [current, *saved]
    return jsonify({"ok": True, "servers": servers, "current": current, "saved": saved})


@app.post("/api/syncplay_servers")
def api_syncplay_servers_set():
    if not is_local_request():
        return _host_only("saved servers")
    body = json_object()
    servers = body.get("servers")
    if not isinstance(servers, list):
        return jsonify({"ok": False, "error": "servers must be a list"}), 400
    try:
        config.write_saved_servers([str(s) for s in servers])
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    return jsonify({"ok": True, "servers": config.read_saved_servers()})


@app.get("/api/syncplay_rooms")
def api_syncplay_rooms():
    """Saved rooms with the active one merged in (`rooms`) and as stored (`saved`)."""
    return jsonify({
        "ok": True,
        "rooms": config.read_saved_rooms(),
        "saved": config.read_saved_rooms(include_current=False),
    })


@app.post("/api/syncplay_rooms")
def api_syncplay_rooms_set():
    if not is_local_request():
        return _host_only("saved rooms")
    body = json_object()
    rooms = body.get("rooms")
    if not isinstance(rooms, list):
        return jsonify({"ok": False, "error": "rooms must be a list"}), 400
    try:
        config.write_saved_rooms([str(r) for r in rooms])
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    return jsonify({"ok": True, "rooms": config.read_saved_rooms()})


@app.get("/api/trusted_domains")
def api_trusted_domains():
    return jsonify({"ok": True, **config.read_trusted_domains()})


@app.post("/api/trusted_domains")
def api_trusted_domains_set():
    """Body: `{"only_trusted": bool, "domains": [str]}`, as in Syncplay's settings."""
    if not is_local_request():
        return _host_only("trusted domains")
    body = json_object()
    only_trusted = body.get("only_trusted")
    domains = body.get("domains")
    if not isinstance(only_trusted, bool) or not isinstance(domains, list):
        return jsonify({"ok": False, "error": "only_trusted boolean and domains list required"}), 400
    try:
        result = config.write_trusted_domains(only_trusted, [str(d) for d in domains])
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    if _sp():
        _sp().retry_untrusted_load()
    events.get_hub().notify("playlist")
    return jsonify({"ok": True, **result})


@app.post("/api/trusted_domains/check")
def api_trusted_domains_check():
    """Body: `{"urls": [str]}`; answers which of them are URLs on untrusted domains."""
    from konkikai.syncplay import trusted_domains
    urls = json_object().get("urls")
    if not isinstance(urls, list):
        return jsonify({"ok": False, "error": "urls must be a list"}), 400
    trust = config.read_trusted_domains()
    untrusted = [
        u for u in urls
        if isinstance(u, str) and trusted_domains.is_url(u) and not trusted_domains.is_trusted(u, **trust)
    ]
    return jsonify({"ok": True, "untrusted": untrusted})


def _setting_text(value) -> str:
    """The string form the store validates; only `null` and `""` remove a key."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


@app.get("/api/settings")
def api_settings_get():
    return jsonify({"ok": True, **config.read_app_settings()})


@app.post("/api/settings")
def api_settings_set():
    body = json_object()
    # Switches progress updates for every account; remote clients use the per-account switch.
    if "anilistSync" in body and not is_local_request():
        return jsonify({"ok": False, "error": "only the host can switch AniList progress updates"}), 403
    if not is_local_request() and any(k in body for k in LIBRARY_KEYS):
        return _host_only("library settings")
    updates = {k: _setting_text(body[k]) for k in config.APP_SETTINGS_KEYS if k in body}
    try:
        settings = config.write_app_settings(updates)
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    return jsonify({"ok": True, **settings})

import base64
import configparser
import functools
import hashlib
import logging
import mimetypes
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

from flask import (
    Flask,
    Response,
    abort,
    g,
    got_request_exception,
    jsonify,
    make_response,
    redirect,
    request,
    send_from_directory,
    stream_with_context,
    url_for,
)

import konkikai as _app
from konkikai import config, logutil, subplaylists
from konkikai.anilist import details as anilist_details
from konkikai.anilist import mapping as anilist_mapping
from konkikai.anilist import overrides as anilist_overrides
from konkikai.anilist import resolve as anilist_resolve
from konkikai.anilist import sessions as anilist_sessions
from konkikai.anilist import sync as anilist_sync
from konkikai.anilist import user_lists as anilist_user_lists
from konkikai.media import browser as media_browser
from konkikai.media import candidates as episode_candidates
from konkikai.media import imdb, name_rules, resolve_title, series_titles, yt_dlp
from konkikai.media import parse as parse_media
from konkikai.media.sftp import downloads, routes
from konkikai.mpv import audio_devices, thumbnail
from konkikai.mpv import client as mpv_client
from konkikai.mpv import ipc as mpv_ipc
from konkikai.subplaylists import routes as subplaylist_routes
from konkikai.subplaylists.manager import SubplaylistError
from konkikai.web import events, notifications
from konkikai.web.client_identity import client_key
from konkikai.web.dual_server import DualServer, is_local_request, local_ips
from konkikai.web.request_body import json_object


def _sp():
    """Live SyncplayConnection (init_syncplay may run after this module loads)."""
    return _app.syncplay_connection


app = Flask(__name__)
logutil.configure_logging()
logger = logging.getLogger(__name__)


def _mpv_snapshot() -> dict:
    """Status payload of the owned mpv; raises ValueError while it is unavailable."""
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
    hash_ = generate_thumbnail_hash(path, resolve_title.thumbnail_url(path))
    return app.url_map.bind("").build("get_thumbnail", {"hash_": hash_})


# Static frontend files, served from the directory `_www_root` finds.
# Explicit types: on Windows, mimetypes.guess_type(".js") is often text/plain,
# which makes <script type="module"> fail strict MIME checks (black UI).
_STATIC_MIME = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".htm": "text/html",
    ".json": "application/json",
    ".webmanifest": "application/manifest+json",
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
        # Checkout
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
anilist_resolve.register_anilist_resolve(app)
anilist_mapping.register_anilist_mapping(app)
anilist_details.register_anilist_details(app)
imdb.register_imdb_redirect(app)
mpv_ipc.register_mpv_ipc(app)
routes.register_routes(app)
episode_candidates.register_episode_candidates(app)
audio_devices.register_audio_devices(app)
anilist_sync.register_anilist_sync(app)
subplaylist_routes.register_subplaylists(app)


# The producers mirror the error handling of /api/status, /api/mpv/tracks
# and /api/mpv/chapters, so a failure replaces the topic's previous value.
def _status_event() -> dict:
    try:
        return _mpv_snapshot()
    except ValueError, TypeError:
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


def _playlist_payload() -> dict:
    """``/api/syncplay_playlist`` body: the playlist and the display fields of its entries."""
    sp = _sp()
    paths = sp.get_playlist() if sp else []
    return {"playlist": paths, "displays": parse_media.playlist_displays(paths)}


def _playlist_event() -> dict:
    sp = _sp()
    return {**_playlist_payload(), "current_item": sp.get_current_item() if sp else None}


def _room_payload() -> dict:
    """``/api/room`` body; also the ``room`` event stream topic."""
    sp = _sp()
    if not sp:
        return {"ok": False, "error": "syncplay_not_connected", "users": []}
    return {
        "ok": True,
        "room": getattr(sp, "room", None),
        "server": getattr(sp, "server", None),
        "self_name": getattr(sp, "name", None),
        "motd": getattr(sp, "motd", None),
        "users": sp.get_room_users(),
        "last_pause": sp.get_last_pause(),
        "connected": bool(
            getattr(sp, "connected", lambda: False)()
            if callable(getattr(sp, "connected", None))
            else getattr(sp, "_connected", False)
        ),
    }


def _log_event() -> dict:
    """Only a counter: pages that show the log then read ``/api/room/log``."""
    sp = _sp()
    return {"seq": sp.log_seq if sp else 0}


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
    hub.register("room", _room_payload)
    hub.register("log", _log_event)
    hub.register("sync", _sync_payload)
    hub.register("downloads", downloads.downloads_snapshot)
    hub.register("notifications", lambda: {"seq": notifications.latest_seq()})
    hub.register("status", _status_event, dedupe=False)
    hub.register("tracks", _tracks_event)
    hub.register("chapters", _chapters_event)
    hub.register("parsing", lambda: {"rev": parse_media.revision()})
    hub.register("subplaylists", lambda: subplaylists.get_manager().snapshot())
    mpv_client.get_mpv_client().subscribe(_on_mpv_event)


def _on_mpv_event(ev: mpv_client.MpvEvent) -> None:
    events.get_hub().notify(*events.mpv_event_topics(ev))
    _resume_partial_on_load(ev)


def _resume_partial_on_load(ev: mpv_client.MpvEvent) -> None:
    if ev.kind == "property" and ev.name == "path":
        downloads.on_mpv_path(ev.value)


_register_event_topics()

# Shared dual-listener controller (started by konkikai.backend).
dual_server: DualServer | None = None


def get_dual_server() -> DualServer | None:
    return dual_server


@app.before_request
def _host_allowlist_loopback():
    """DNS-rebinding protection for the loopback listener only."""
    if not is_local_request():
        return
    host = (request.host or "").split(":")[0].strip().lower()
    if host not in {"127.0.0.1", "localhost", "::1"}:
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


# Requests slower than this are logged at INFO, e.g. a route blocked on an rclone mount or SFTP.
SLOW_REQUEST_S = 5.0


@app.before_request
def _note_request_start():
    g.request_started = time.monotonic()


@app.after_request
def _log_rejected_or_slow_request(response: Response) -> Response:
    """Log failed and slow API requests; Flask itself logs unhandled exceptions with their traceback."""
    path = request.path or ""
    if not path.startswith("/api"):
        return response
    elapsed = time.monotonic() - g.get("request_started", time.monotonic())
    listener = "local" if is_local_request() else "lan"
    if response.status_code >= 400 and not g.get("request_exception"):
        body = response.get_json(silent=True) if response.is_json else None
        error = body.get("error") if isinstance(body, dict) else None
        args = (request.method, path, response.status_code, listener, error)
        if request.method == "GET":
            # Polled routes such as the track list answer 503 for as long as mpv is down.
            key = f"http-{path}-{response.status_code}"
            logutil.rate_limit.debug(key, "%s %s → %s (%s): %s", *args, logger=logger)
        else:
            logger.debug("%s %s → %s (%s): %s", *args)
    if elapsed >= SLOW_REQUEST_S and path != "/api/events":
        logger.info(
            "%s %s took %.1f s (%s, %s)",
            request.method,
            path,
            elapsed,
            response.status_code,
            listener,
        )
    return response


# The routes that pause, unpause or seek. The chapter route is registered by `mpv/ipc.py`.
_PLAYBACK_ENDPOINTS = frozenset({"api", "seek", "seek_absolute", "mpv_set_chapter"})


@app.after_request
def _log_playback_request(response: Response) -> Response:
    """Log which browser requested a pause, unpause or seek, as the room log cannot tell."""
    if request.endpoint not in _PLAYBACK_ENDPOINTS or response.status_code >= 400:
        return response
    # Flask answers OPTIONS itself, so nothing was requested of mpv.
    if request.method == "OPTIONS" or not logger.isEnabledFor(logging.DEBUG):
        return response
    what = request.path
    if request.endpoint == "mpv_set_chapter":
        what = f"{what} {_chapter_target()}"
    logger.debug(
        "playback request: %s by %s from %s (%s)",
        what,
        "the host" if is_local_request() else anilist_sync.request_actor() or "no AniList login",
        anilist_sync.request_device_label(),
        logutil.client_ip_from_request(request),
    )
    return response


def _chapter_target() -> str:
    """What a successful chapter request asked for, read like the route reads its body."""
    body = json_object()
    key = "delta" if body.get("delta") is not None else "index"
    # `int` as in the route, so that no other text from the request reaches the log.
    return f"{key}={int(body.get(key, body.get('chapter')))}"


def _note_request_exception(_sender, **_extra) -> None:
    g.request_exception = True


got_request_exception.connect(_note_request_exception, app)


@app.route("/api/syncplay_playlist")
def get_syncplay_playlist():
    return jsonify(_playlist_payload())


@app.route("/api/syncplay_current")
def fetch_syncplay_current():
    item = _sp().get_current_item() if _sp() else None
    return jsonify({"current_item": item})


@app.route("/api/syncplay_playlist", methods=["POST"])
def update_syncplay_playlist():
    """Apply playlist changes.

    Preferred body (delta — race-safe across concurrent clients)::

        {"ops": [{"op": "add", "paths": ["…"]}, …]}

    Legacy full replace still accepted::

        {"playlist": ["…", …]}
    """
    try:
        if not _sp():
            return jsonify({"error": "Syncplay connection not initialized"}), 500
        body = json_object()
        ops = body.get("ops")
        if isinstance(ops, list) and ops and _uses_lists(ops):
            return _apply_list_ops(ops)
        if isinstance(ops, list) and ops:
            result = _sp().apply_playlist_ops(ops, actor=anilist_sync.request_actor())
            logger.info(
                "playlist ops applied (%d ops → %d items)",
                len(ops),
                len(result),
            )
            return jsonify(
                {
                    "message": "Playlist updated successfully",
                    "playlist": result,
                }
            ), 200
        if "playlist" in body:
            new_playlist = body["playlist"]
            if not isinstance(new_playlist, list):
                return jsonify({"error": "playlist must be a list"}), 400
            _sp().update_playlist(new_playlist, actor=anilist_sync.request_actor())
            logger.info("playlist replaced (%d items)", len(new_playlist))
            return jsonify(
                {
                    "message": "Playlist updated successfully",
                    "playlist": list(new_playlist),
                }
            ), 200
        return jsonify({"error": "ops or playlist required"}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


_CROSS_LIST_OPS = frozenset({"send_back", "move_to", "copy_to", "remove_everywhere"})


def _op_kind(op: object) -> str:
    kind = op.get("op") if isinstance(op, dict) else None
    return kind.strip().lower() if isinstance(kind, str) else ""


def _op_list(op: object) -> object:
    return op.get("list", "main") if isinstance(op, dict) else "main"


def _uses_lists(ops: list) -> bool:
    """Whether ops address a sub-playlist; without, the main connection takes them as before."""
    return any(
        isinstance(op, dict) and ("list" in op or _op_kind(op) in _CROSS_LIST_OPS) for op in ops
    )


def _group_ops(ops: list) -> list[list]:
    """Consecutive ops of one list form a group, written at once; a cross-list op stands alone."""
    groups: list[list] = []
    for op in ops:
        if (
            groups
            and _op_list(groups[-1][0]) == _op_list(op)
            and _op_kind(groups[-1][0]) not in _CROSS_LIST_OPS
            and _op_kind(op) not in _CROSS_LIST_OPS
        ):
            groups[-1].append(op)
        else:
            groups.append([op])
    return groups


def _cross_list_paths(op: dict) -> list[str] | None:
    """The op's paths, or ``None`` when the op does not belong to its list."""
    kind, on_main = _op_kind(op), _op_list(op) == "main"
    paths = op.get("paths")
    if not isinstance(paths, list) or (kind != "copy_to" and (kind == "move_to") == on_main):
        return None
    return [p for p in paths if isinstance(p, str) and p.strip()]


def _apply_list_ops(ops: list):
    """Ops with ``list`` or a cross-list kind: each group goes to its list, main first."""
    groups = _group_ops(ops)
    cross = [group[0] for group in groups if _op_kind(group[0]) in _CROSS_LIST_OPS]
    if any(_cross_list_paths(op) is None for op in cross):
        return jsonify({"error": "invalid_op"}), 400
    manager, main = subplaylists.get_manager(), _sp()
    actor = anilist_sync.request_actor()
    lists: dict[str, list[str]] = {}
    removed: list[dict] | None = None
    try:
        manager.require_main(main)
        for group in groups:
            op, list_id = group[0], _op_list(group[0])
            kind = _op_kind(op)
            if kind == "send_back":
                lists |= manager.send_back(main, op.get("to"), _cross_list_paths(op), actor=actor)
            elif kind == "move_to":
                lists |= manager.move_to(list_id, op.get("to"), _cross_list_paths(op), actor=actor)
            elif kind == "copy_to":
                lists |= manager.copy_to(op.get("to"), _cross_list_paths(op), actor=actor)
            elif kind == "remove_everywhere":
                found, written = manager.remove_everywhere(main, _cross_list_paths(op), actor=actor)
                removed = (removed or []) + found
                lists |= written
            elif list_id == "main":
                main.apply_playlist_ops(group, actor=actor)
            else:
                lists[list_id] = manager.apply_list_ops(list_id, group, actor=actor)
    except SubplaylistError as e:
        return jsonify({"error": e.error}), e.status
    answer = {
        "message": "Playlist updated successfully",
        "playlist": main.get_playlist(),
        "lists": lists,
    }
    if removed is not None:
        answer["removed"] = removed
    return jsonify(answer), 200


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


# Every path ends in a return or in `abort`, which ruff does not know to raise.
@app.route("/<path:asset>")  # ruff: ignore[implicit-return]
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
    except KeyError, ValueError:
        return None


@app.route("/api/capabilities")
def capabilities():
    """
    Runtime capabilities for the single frontend build.

    `local` is True only when this request hit the loopback listener.
    LAN clients can never obtain local=true (Host allowlist + separate bind).
    `can_open_url` mirrors that: only the host may ask the OS to open links.
    `platform` is the host's, whichever device asks.
    """
    local = is_local_request()
    ds = get_dual_server()
    payload = {
        "ok": True,
        "local": local,
        "can_open_url": local,
        "platform": sys.platform,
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
    if site not in {"same-origin", "none", "same-site"}:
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
    if scheme not in {"http", "https"} or not parsed.hostname:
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
    """
    LAN listener state.

    While it runs, the host also gets the `addresses` to reach it at, the most likely one first.
    """
    ds = get_dual_server()
    if not ds:
        return jsonify({"ok": False, "error": "dual_server_not_started"}), 503
    st = ds.status()
    payload = {"ok": True, **st["lan"], "loopback": st["loopback"]}
    if ds.lan_running and is_local_request():
        payload["addresses"] = local_ips()
    return jsonify(payload)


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


LIBRARY_KEYS = (
    "ftpHost",
    "ftpUser",
    "ftpDownloadDir",
    "searchScript",
    "ftpIndexRoot",
    "maxConcurrentDownloads",
    "downloadSpeedLimit",
    "mpvPath",
    "mpvArgs",
)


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


@app.get("/api/name_rules")
def get_name_rules():
    """The stored rules, plus `error` for an invalid one, as a hand edit of the file can leave."""
    rules, error = name_rules.stored()
    if error:
        return jsonify({"ok": True, "rules": rules, "error": f"{error} (skipped until fixed)"})
    return jsonify({"ok": True, "rules": rules})


@app.post("/api/name_rules")
def set_name_rules():
    """Body: `{"rules": [str]}`, the file name rules applied before aniparse."""
    if not is_local_request():
        return _host_only("file name rules")
    rules = json_object().get("rules")
    if not isinstance(rules, list) or not all(isinstance(rule, str) for rule in rules):
        return jsonify({"ok": False, "error": "rules must be a list of strings"}), 400
    try:
        stored = name_rules.save(rules)
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    _parsing_changed()
    return jsonify({"ok": True, "rules": stored})


@app.get("/api/series_titles")
def get_series_titles():
    return jsonify({"ok": True, "titles": series_titles.stored()})


@app.post("/api/series_titles")
def set_series_titles():
    """Body: `{"titles": [str]}`, the known series titles passed to aniparse."""
    if not is_local_request():
        return _host_only("series titles")
    titles = json_object().get("titles")
    if not isinstance(titles, list) or not all(isinstance(title, str) for title in titles):
        return jsonify({"ok": False, "error": "titles must be a list of strings"}), 400
    try:
        stored = series_titles.save(titles)
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    _parsing_changed()
    return jsonify({"ok": True, "titles": stored})


@app.post("/api/series_titles/add")
def add_series_title():
    """Body: `{"title": str}`; open to LAN clients, as the AniList match dialog offers it to everyone."""
    title = json_object().get("title")
    if not isinstance(title, str):
        return jsonify({"ok": False, "error": "title must be a string"}), 400
    # A duplicate also installs the titles of the file, which may have been edited by hand,
    # so compare revisions instead of relying on `added`.
    # A concurrent save between the reads only causes an extra notification.
    rev = series_titles.configured()[0]
    try:
        stored, added = series_titles.add(title)
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    if added or series_titles.configured()[0] != rev:
        _parsing_changed()
    return jsonify({"ok": True, "titles": stored, "added": added})


def _link_titles_payload(settings: resolve_title.Settings) -> dict:
    return {
        "ok": True,
        "enabled": settings.enabled,
        "hosts": list(settings.hosts),
        "available": yt_dlp.find() is not None,
    }


@app.get("/api/link_titles")
def get_link_titles():
    """The settings in use, which can differ from a hand-edited file; `available`: yt-dlp was found."""
    return jsonify(_link_titles_payload(resolve_title.settings()))


@app.post("/api/link_titles")
def set_link_titles():
    """Body: `{"enabled"?: bool, "hosts"?: [str]}`, at least one of them."""
    if not is_local_request():
        return _host_only("link titles")
    body = json_object()
    changes = {key: body[key] for key in ("enabled", "hosts") if key in body}
    if not changes:
        return jsonify({"ok": False, "error": "enabled or hosts required"}), 400
    if not isinstance(changes.get("enabled", True), bool):
        return jsonify({"ok": False, "error": "enabled must be a boolean"}), 400
    hosts = changes.get("hosts", [])
    if not isinstance(hosts, list) or not all(isinstance(host, str) for host in hosts):
        return jsonify({"ok": False, "error": "hosts must be a list of strings"}), 400
    try:
        saved = resolve_title.save(**changes)
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    _parsing_changed()
    return jsonify(_link_titles_payload(saved))


def _parsing_changed() -> None:
    # As after a mapping change: rules, titles, link hosts and trusted domains
    # can move the playing file to another show.
    # The playlist and the sub-playlists carry the display fields of the new reading.
    anilist_sync.forget_reported()
    events.get_hub().notify("parsing", "playlist", "subplaylists")


def _stored_trusted_domains() -> list[str] | None:
    """The trusted domains in the file, `None` when they cannot be read."""
    try:
        return config.read_trusted_domains()["domains"]
    except ValueError, OSError:
        return None


def _apply_trusted_domains(before: list[str] | None) -> None:
    """Read direct links anew unless the stored domains are still `before`."""
    if before is not None and _stored_trusted_domains() == before:
        return
    resolve_title.trusted_domains_changed()
    _parsing_changed()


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
            connected = bool(
                sp.connected() if callable(getattr(sp, "connected", None)) else sp._connected
            )
        except Exception:
            connected = bool(getattr(sp, "_connected", False))
    return jsonify(
        {
            "ok": True,
            "room": room,
            "name": (getattr(sp, "name", None) if sp else None) or settings.name,
            "server": sp.server if sp else _configured_server(),
            "connected": connected and bool(room),
        }
    )


@app.route("/api/syncplay_room", methods=["POST"])
def set_syncplay_room():
    """
    Switch Syncplay room, and optionally the server.
    Body: { "room": "name", "server"?: "host:port" }.
    Empty room disconnects and stays offline.
    Persists both to config.toml when possible.
    The connection saves the pair as a recent room once the server accepts the join.
    """
    if not is_local_request():
        return _host_only("the room")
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
        return jsonify(
            {
                "ok": True,
                "room": room,
                "connected": bool(room),
                "server": sp.server if sp else _configured_server(),
            }
        )
    return jsonify(sp.switch_room(room, server=new_server))


@app.route("/api/syncplay_name", methods=["GET"])
def get_syncplay_name():
    """Configured Syncplay display name (what this client joins as)."""
    settings = config.read_syncplay()
    sp = _sp()
    return jsonify(
        {
            "ok": True,
            "name": (getattr(sp, "original_name", None) if sp else None) or settings.name,
            "configured": settings.name,
        }
    )


@app.route("/api/syncplay_name", methods=["POST"])
def set_syncplay_name():
    """
    Set the Syncplay display name persisted in config.toml.
    Body: { "name": "..." }. Empty becomes the default.
    Rejoins the current room under the new name.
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
        sp.rename(name)
    return jsonify({"ok": True, "name": name})


@app.route("/api/import_syncplay", methods=["GET"])
def api_import_syncplay_status():
    """Whether Syncplay's ini exists and config.toml does; the UI offers the import when only the ini does."""
    if not is_local_request():
        return _host_only("import from Syncplay")
    from konkikai.syncplay import ini as syncplay_ini

    ini_path = syncplay_ini.DEFAULT_SYNCPLAY_INI
    return jsonify(
        {
            "ok": True,
            "path": str(ini_path),
            "available": ini_path.is_file(),
            "configured": config.config_path().exists(),
        }
    )


@app.route("/api/import_syncplay", methods=["POST"])
def api_import_syncplay():
    """
    Merge the official Syncplay ini into config.toml.

    Overwrites only the keys the ini provides and keeps every other key and comment.
    The request body is ignored.
    """
    if not is_local_request():
        return _host_only("import from Syncplay")
    # Looked up through the module, so that tests can replace the mapping.
    from konkikai import syncplay_import
    from konkikai.syncplay import ini as syncplay_ini

    ini_path = syncplay_ini.DEFAULT_SYNCPLAY_INI
    if not ini_path.is_file():
        return jsonify({"ok": False, "error": f"{ini_path} does not exist"}), 404
    try:
        tables = syncplay_import.settings_from_syncplay(ini_path)
    except (configparser.Error, UnicodeDecodeError, ValueError, TypeError, OSError) as e:
        # OSError here is a failed ini read, not a config.toml write.
        return jsonify({"ok": False, "error": f"could not read Syncplay settings: {e}"}), 400
    domains = _stored_trusted_domains()
    try:
        config.merge_tables(tables)
        # Not at the end, as the merged settings stay when a later step fails.
        _apply_trusted_domains(domains)
        settings = config.read_syncplay()
        if "room" in tables.get("syncplay", {}):
            # A second write: if it fails, the merged settings are already saved
            # and the route reports the error. Importing again completes it.
            config.record_recent_room(settings.server, settings.room)
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)

    sp = _sp()
    if sp is not None:
        sp.rename(settings.name)
    return jsonify(
        {
            "ok": True,
            "path": str(config.config_path()),
            "from": str(ini_path),
            "imported": [f"{table}.{key}" for table, values in tables.items() for key in values],
            "name": settings.name,
            "room": settings.room,
            "server": settings.server,
        }
    )


@app.route("/api/room", methods=["GET"])
def room_status():
    """Users in the Syncplay room (for the room panels)."""
    payload = _room_payload()
    return jsonify(payload), 200 if payload["ok"] else 503


@app.route("/api/room/log", methods=["GET"])
def room_log():
    """The latest lines of the room log, oldest first."""
    limit = request.args.get("limit", 100, type=int)
    sp = _sp()
    return jsonify({"ok": True, "log": sp.get_log(limit) if sp else []})


@app.route("/api/room/sync", methods=["GET"])
def room_sync_status():
    """Room playhead and our reply of the latest Syncplay ping."""
    return jsonify(_sync_payload())


def get_thumbnail_url():
    return mpv_client.get_mpv_client().get("path")


def generate_thumbnail_hash(path, image_url=None):
    """Identifies a thumbnail; it changes once the image of a link to a video site is known."""
    if not path:
        return None
    source = f"{path}\n{image_url}" if image_url else path
    return base64.urlsafe_b64encode(
        hashlib.md5(source.encode("utf8"), usedforsecurity=False).digest()
    ).decode("utf8")


@app.route("/api/status")
def get_status():
    """Playback status plus metadata and volume in one round-trip."""
    return jsonify(_status_event())


@app.route("/api/events")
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


@app.route("/api/<command>")
@_mpv_errors_as_503
def api(command):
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
    return jsonify({"error": "Invalid command"}), 400


@app.route("/api/volume/<float:level>")
@_mpv_errors_as_503
def set_volume(level):
    mpv_ipc.set_volume_fraction(level)
    return jsonify({"result": "Volume set"})


@app.route("/api/mute/<int:muted>")
@_mpv_errors_as_503
def set_mute(muted):
    mpv_ipc.set_mute(bool(muted))
    return jsonify({"result": "Mute set", "muted": bool(muted)})


@app.route("/api/volume")
def get_volume():
    st = mpv_ipc.get_playback_state()
    if not st.get("available"):
        return jsonify({"error": "Unable to get volume"}), 400
    return jsonify({"volume": st["volume"], "muted": st["muted"]})


@app.route("/api/seek/<string:seconds>")
@_mpv_errors_as_503
def seek(seconds):
    try:
        seconds = int(seconds)
    except ValueError:
        return jsonify({"error": "Invalid seek value"}), 400
    mpv_ipc.seek_relative(seconds)
    return jsonify({"result": "Position changed"})


@app.route("/api/seek_absolute/<int:position>")
@_mpv_errors_as_503
def seek_absolute(position):
    mpv_ipc.seek_absolute(float(max(0, int(position))))
    return jsonify({"result": "ok"})


@app.route("/thumb/<string:hash_>.webp")
def get_thumbnail(hash_):
    url = get_thumbnail_url()
    if not url:
        return ("", 204)
    image_url = resolve_title.thumbnail_url(url)
    urlhash = generate_thumbnail_hash(url, image_url)
    if urlhash and hash_ != urlhash:
        return redirect(url_for("get_thumbnail", hash_=urlhash))
    if image_url is None and resolve_title.is_platform_url(url):
        # The link leads to a web page, which ffprobe cannot read.
        return ("", 204)
    try:
        blob = thumbnail.generate_from_image(image_url) if image_url else thumbnail.generate(url)
        if not blob:
            return ("", 204)
        response = make_response(blob)
        response.headers.set("Content-Type", "image/webp")
        # The URL is content-addressed by the path hash.
        response.headers.set("Cache-Control", "private, max-age=86400")
        return response
    except Exception as e:
        logutil.rate_limit.warning("thumbnail", "thumbnail error: %s", e, logger=logger)
        if image_url:
            resolve_title.thumbnail_failed(url, image_url)
        return ("", 204)


@app.route("/api/syncplay_set_index", methods=["POST"])
def set_syncplay_index():
    try:
        data = json_object()
        if not data:
            return jsonify({"error": "Invalid request data"}), 400

        index = data.get("index")
        if index is None:
            return jsonify({"error": "Index is required"}), 400

        if not isinstance(index, int) or isinstance(index, bool):
            return jsonify({"error": "Index must be an integer"}), 400

        if _sp():
            if not 0 <= index < len(_sp().playlist):
                return jsonify({"error": "Index out of range"}), 400
            _sp().set_playlist_index(index, actor=anilist_sync.request_actor())
            logger.debug("playlist index → %s", index)
            return jsonify({"message": "Playlist index changed successfully"}), 200
        return jsonify({"error": "Syncplay connection not initialized"}), 500

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.get("/api/syncplay_recent_rooms")
def api_syncplay_recent_rooms():
    """The recently joined `{server, room}` pairs, newest first."""
    return jsonify({"ok": True, "rooms": config.read_recent_rooms()})


@app.post("/api/syncplay_recent_rooms")
def api_syncplay_recent_rooms_set():
    """Replace the recent rooms with `rooms`, a list of `{server, room}` objects."""
    if not is_local_request():
        return _host_only("saved rooms")
    rooms = json_object().get("rooms")
    if not isinstance(rooms, list) or not all(isinstance(r, dict) for r in rooms):
        return jsonify({"ok": False, "error": "rooms must be a list"}), 400
    try:
        config.write_recent_rooms(rooms)
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    return jsonify({"ok": True, "rooms": config.read_recent_rooms()})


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
        return jsonify(
            {"ok": False, "error": "only_trusted boolean and domains list required"}
        ), 400
    before = _stored_trusted_domains()
    try:
        result = config.write_trusted_domains(only_trusted, [str(d) for d in domains])
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    _apply_trusted_domains(before)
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
        u
        for u in urls
        if isinstance(u, str)
        and trusted_domains.is_url(u)
        and not trusted_domains.is_trusted(u, **trust)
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
        return jsonify(
            {"ok": False, "error": "only the host can switch AniList progress updates"}
        ), 403
    if not is_local_request() and any(k in body for k in LIBRARY_KEYS):
        return _host_only("library settings")
    updates = {k: _setting_text(body[k]) for k in config.APP_SETTINGS_KEYS if k in body}
    try:
        settings = config.write_app_settings(updates)
    except ValueError as e:
        return _invalid_value(e)
    except OSError as e:
        return _save_failed(e)
    if "ftpUser" in updates:
        routes.login_changed()
    if "maxConcurrentDownloads" in updates:
        # Starts downloads in new slots, or displaces running ones beyond a lower limit.
        downloads.pump_download_queue()
    return jsonify({"ok": True, **settings})

"""
AniList OAuth + watch-progress sync (experimental).

Env:
  ANILIST_CLIENT_ID       OAuth client id (required for login)
  ANILIST_CLIENT_SECRET   OAuth client secret (required for login)
  ANILIST_REDIRECT_URI    optional; default http(s)://<Host>/api/anilist/oauth/callback

Tokens are stored under ~/.config/playerctl-web/anilist_auth.json
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, redirect, request

from playerctl_web import anilist_resolve

logger = logging.getLogger("playerctl_web.anilist_sync")

ANILIST_GRAPHQL = "https://graphql.anilist.co"
OAUTH_AUTHORIZE = "https://anilist.co/api/v2/oauth/authorize"
OAUTH_TOKEN = "https://anilist.co/api/v2/oauth/token"

# User MediaList entry cache: (user_id, media_id) → (expires, payload|None)
_list_cache: dict[tuple[int, int], tuple[float, dict[str, Any] | None]] = {}
_LIST_TTL = 6 * 60 * 60  # 6h — invalidated per media before write checks
_list_lock = threading.Lock()

# Pending toast notifications for clients (wake-up delivery)
_pending_toasts: list[dict[str, Any]] = []
_toasts_lock = threading.Lock()
_TOAST_MAX = 40

# Dedupe progress reports: source → last reported episode
_reported: dict[str, int] = {}
_reported_lock = threading.Lock()

_auth_lock = threading.Lock()


def _config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    d = base / "playerctl-web"
    d.mkdir(parents=True, exist_ok=True)
    return d / "anilist_auth.json"


def _client_id() -> str:
    return (os.environ.get("ANILIST_CLIENT_ID") or "").strip()


def _client_secret() -> str:
    return (os.environ.get("ANILIST_CLIENT_SECRET") or "").strip()


def _load_auth() -> dict[str, Any] | None:
    path = _config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("access_token"):
            return data
    except (OSError, json.JSONDecodeError, TypeError):
        pass
    return None


def _save_auth(data: dict[str, Any]) -> None:
    path = _config_path()
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _clear_auth() -> None:
    path = _config_path()
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _redirect_uri() -> str:
    explicit = (os.environ.get("ANILIST_REDIRECT_URI") or "").strip()
    if explicit:
        return explicit
    # Build from current request when possible
    try:
        root = request.url_root.rstrip("/")
        return f"{root}/api/anilist/oauth/callback"
    except RuntimeError:
        return "http://127.0.0.1:5000/api/anilist/oauth/callback"


def _graphql(
    query: str,
    variables: dict[str, Any] | None = None,
    token: str | None = None,
) -> dict[str, Any] | None:
    body = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "PlayerCTL-Web/1.0 (anilist_sync)",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(ANILIST_GRAPHQL, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        if data.get("errors"):
            logger.info("AniList GraphQL errors: %s", data["errors"])
            return None
        return data.get("data")
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as e:
        logger.info("AniList GraphQL failed: %s", e)
        return None


VIEWER_QUERY = """
query {
  Viewer {
    id
    name
    avatar { medium }
  }
}
""".strip()

MEDIA_LIST_QUERY = """
query ($userId: Int, $mediaId: Int) {
  MediaList(userId: $userId, mediaId: $mediaId) {
    id
    status
    progress
    media {
      id
      episodes
      title { userPreferred romaji english }
      coverImage { medium large }
    }
  }
}
""".strip()

SAVE_PROGRESS = """
mutation ($mediaId: Int, $progress: Int, $status: MediaListStatus) {
  SaveMediaListEntry(mediaId: $mediaId, progress: $progress, status: $status) {
    id
    status
    progress
    media {
      id
      episodes
      title { userPreferred romaji english }
      coverImage { medium large }
    }
  }
}
""".strip()


def _list_cache_key(user_id: int, media_id: int) -> tuple[int, int]:
    return (user_id, media_id)


def invalidate_user_media_list(user_id: int, media_id: int) -> None:
    with _list_lock:
        _list_cache.pop(_list_cache_key(user_id, media_id), None)


def get_user_media_list(
    user_id: int, media_id: int, token: str, *, bypass_cache: bool = False
) -> dict[str, Any] | None:
    """Return MediaList entry dict, or None if not on list / error."""
    key = _list_cache_key(user_id, media_id)
    if not bypass_cache:
        with _list_lock:
            hit = _list_cache.get(key)
            if hit is not None:
                exp, payload = hit
                if time.monotonic() < exp:
                    return payload
                _list_cache.pop(key, None)

    data = _graphql(
        MEDIA_LIST_QUERY,
        {"userId": user_id, "mediaId": media_id},
        token=token,
    )
    entry = None
    if data and isinstance(data.get("MediaList"), dict):
        entry = data["MediaList"]
    # Cache misses (not on list) as None to avoid hammering
    with _list_lock:
        _list_cache[key] = (time.monotonic() + _LIST_TTL, entry)
        if len(_list_cache) > 2048:
            # drop oldest-ish
            for k in list(_list_cache.keys())[:256]:
                _list_cache.pop(k, None)
    return entry


def _push_toast(payload: dict[str, Any]) -> None:
    payload = {**payload, "ts": time.time(), "id": f"t-{int(time.time() * 1000)}"}
    with _toasts_lock:
        _pending_toasts.append(payload)
        while len(_pending_toasts) > _TOAST_MAX:
            _pending_toasts.pop(0)


def drain_toasts() -> list[dict[str, Any]]:
    with _toasts_lock:
        out = list(_pending_toasts)
        _pending_toasts.clear()
        return out


def _media_title(media: dict[str, Any] | None) -> str:
    if not media:
        return "Anime"
    titles = media.get("title") or {}
    for k in ("userPreferred", "romaji", "english"):
        v = titles.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return "Anime"


def _cover(media: dict[str, Any] | None) -> str | None:
    if not media:
        return None
    img = media.get("coverImage") or {}
    for k in ("medium", "large"):
        v = img.get(k)
        if isinstance(v, str) and v.startswith("http"):
            return v
    return None


def try_update_progress(
    *,
    title: str,
    episode: int,
    source: str,
    played_seconds: float,
    duration: float,
) -> dict[str, Any]:
    """
    If logged in and this episode is the next one on the user's list, bump progress.
    Episode counts as played when played_seconds >= min(120, duration) (duration>0)
    or >= 120 when duration unknown.
    """
    auth = _load_auth()
    if not auth:
        return {"ok": False, "error": "not_logged_in"}

    if episode < 1:
        return {"ok": False, "error": "bad_episode"}

    threshold = 120.0
    if duration > 0:
        threshold = min(120.0, max(1.0, duration))
    if played_seconds < threshold - 0.5:
        return {"ok": False, "error": "not_enough_watch_time", "need": threshold}

    with _reported_lock:
        prev = _reported.get(source)
        if prev is not None and prev >= episode:
            return {"ok": True, "skipped": "already_reported", "episode": episode}

    # Resolve show (uses anilist_resolve cache)
    resolved = anilist_resolve._resolve(title)
    media_id = resolved.get("id")
    if not isinstance(media_id, int):
        return {
            "ok": True,
            "skipped": "no_anilist_match",
            "mode": resolved.get("mode"),
            "title": title,
        }

    token = str(auth["access_token"])
    user_id = int(auth["user_id"])

    # Always refresh this media's list entry before deciding to write
    invalidate_user_media_list(user_id, media_id)
    entry = get_user_media_list(user_id, media_id, token, bypass_cache=True)

    current_progress = 0
    if entry and isinstance(entry.get("progress"), int):
        current_progress = int(entry["progress"])

    # Only advance when this is exactly the next episode
    if current_progress >= episode:
        with _reported_lock:
            _reported[source] = episode
        return {
            "ok": True,
            "skipped": "already_at_or_past",
            "progress": current_progress,
            "episode": episode,
            "mediaId": media_id,
        }

    if current_progress != episode - 1:
        return {
            "ok": True,
            "skipped": "not_next_episode",
            "progress": current_progress,
            "episode": episode,
            "mediaId": media_id,
            "title": resolved.get("title") or title,
        }

    status = "CURRENT"
    if entry and isinstance(entry.get("status"), str) and entry["status"]:
        status = entry["status"]
        if status in ("PLANNING", "PAUSED", "DROPPED", "REPEATING"):
            status = "CURRENT"

    data = _graphql(
        SAVE_PROGRESS,
        {"mediaId": media_id, "progress": episode, "status": status},
        token=token,
    )
    if not data or not data.get("SaveMediaListEntry"):
        return {"ok": False, "error": "update_failed", "mediaId": media_id}

    saved = data["SaveMediaListEntry"]
    media = saved.get("media") if isinstance(saved, dict) else None
    # Refresh cache with new entry
    invalidate_user_media_list(user_id, media_id)
    with _list_lock:
        _list_cache[_list_cache_key(user_id, media_id)] = (
            time.monotonic() + _LIST_TTL,
            saved if isinstance(saved, dict) else None,
        )

    with _reported_lock:
        _reported[source] = episode

    toast = {
        "kind": "anilist_progress",
        "message": f"AniList: {_media_title(media)} → ep {episode}",
        "title": _media_title(media),
        "episode": episode,
        "coverImage": _cover(media),
        "mediaId": media_id,
    }
    _push_toast(toast)
    logger.info(
        "AniList progress %s → %s (user=%s)",
        media_id,
        episode,
        auth.get("username"),
    )
    return {"ok": True, "updated": True, "toast": toast, **toast}


def register_anilist_sync(app: Flask) -> None:
    @app.get("/api/anilist/auth/status")
    def anilist_auth_status():
        auth = _load_auth()
        configured = bool(_client_id() and _client_secret())
        if not auth:
            return jsonify(
                {
                    "ok": True,
                    "loggedIn": False,
                    "configured": configured,
                    "username": None,
                    "userId": None,
                }
            )
        return jsonify(
            {
                "ok": True,
                "loggedIn": True,
                "configured": configured,
                "username": auth.get("username"),
                "userId": auth.get("user_id"),
                "avatar": auth.get("avatar"),
            }
        )

    @app.get("/api/anilist/oauth/start")
    def anilist_oauth_start():
        cid = _client_id()
        if not cid or not _client_secret():
            return jsonify(
                {
                    "ok": False,
                    "error": "not_configured",
                    "message": "Set ANILIST_CLIENT_ID and ANILIST_CLIENT_SECRET on the server",
                }
            ), 501
        username = (request.args.get("username") or "").strip()
        # Stash preferred username to compare after callback
        if username:
            try:
                stash = _config_path().parent / "anilist_oauth_stash.json"
                stash.write_text(json.dumps({"username": username, "t": time.time()}), encoding="utf-8")
            except OSError:
                pass
        params = {
            "client_id": cid,
            "redirect_uri": _redirect_uri(),
            "response_type": "code",
        }
        url = f"{OAUTH_AUTHORIZE}?{urllib.parse.urlencode(params)}"
        # Browser navigation vs XHR: prefer redirect for window.location
        if request.args.get("redirect") == "1":
            return redirect(url)
        return jsonify({"ok": True, "authorizeUrl": url})

    @app.get("/api/anilist/oauth/callback")
    def anilist_oauth_callback():
        err = request.args.get("error")
        if err:
            return _frontend_redirect(f"anilist_error={urllib.parse.quote(err)}")
        code = request.args.get("code")
        if not code:
            return _frontend_redirect("anilist_error=missing_code")
        cid = _client_id()
        secret = _client_secret()
        if not cid or not secret:
            return _frontend_redirect("anilist_error=not_configured")

        body = urllib.parse.urlencode(
            {
                "grant_type": "authorization_code",
                "client_id": cid,
                "client_secret": secret,
                "redirect_uri": _redirect_uri(),
                "code": code,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            OAUTH_TOKEN,
            data=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "User-Agent": "PlayerCTL-Web/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                token_data = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            logger.warning("AniList token exchange failed: %s", e)
            return _frontend_redirect("anilist_error=token_exchange")

        access = token_data.get("access_token")
        if not access:
            return _frontend_redirect("anilist_error=no_token")

        viewer = _graphql(VIEWER_QUERY, token=str(access))
        v = (viewer or {}).get("Viewer") or {}
        user_id = v.get("id")
        name = v.get("name")
        if not user_id or not name:
            return _frontend_redirect("anilist_error=viewer")

        preferred = None
        try:
            stash = _config_path().parent / "anilist_oauth_stash.json"
            if stash.is_file():
                preferred = json.loads(stash.read_text(encoding="utf-8")).get("username")
                stash.unlink(missing_ok=True)
        except (OSError, json.JSONDecodeError):
            pass

        auth = {
            "access_token": access,
            "user_id": int(user_id),
            "username": str(name),
            "avatar": ((v.get("avatar") or {}).get("medium")),
            "preferred_username": preferred,
            "saved_at": time.time(),
        }
        with _auth_lock:
            _save_auth(auth)
        logger.info("AniList login ok user=%s id=%s", name, user_id)
        return _frontend_redirect(f"anilist_login=1&anilist_user={urllib.parse.quote(str(name))}")

    @app.post("/api/anilist/auth/logout")
    def anilist_auth_logout():
        with _auth_lock:
            _clear_auth()
        with _list_lock:
            _list_cache.clear()
        return jsonify({"ok": True, "loggedIn": False})

    @app.post("/api/anilist/progress")
    def anilist_progress():
        body = request.get_json(silent=True) or {}
        title = (body.get("title") or "").strip()
        source = (body.get("source") or body.get("path") or "").strip()
        try:
            episode = int(body.get("episode"))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "bad_episode"}), 400
        try:
            played = float(body.get("playedSeconds") or body.get("played_seconds") or 0)
        except (TypeError, ValueError):
            played = 0.0
        try:
            duration = float(body.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0.0
        if not title or not source:
            return jsonify({"ok": False, "error": "title_and_source_required"}), 400
        result = try_update_progress(
            title=title,
            episode=episode,
            source=source,
            played_seconds=played,
            duration=duration,
        )
        status = 200
        if result.get("error") == "not_logged_in":
            status = 401
        elif result.get("error") == "update_failed":
            status = 502
        return jsonify(result), status

    @app.get("/api/anilist/toasts")
    def anilist_toasts():
        return jsonify({"ok": True, "toasts": drain_toasts()})

    @app.get("/api/anilist/match")
    def anilist_match():
        """Lightweight match check for playlist red-hue (uses resolve cache)."""
        title = (request.args.get("title") or "").strip()
        if not title:
            return jsonify({"ok": False, "matched": False}), 400
        resolved = anilist_resolve._resolve(title)
        mid = resolved.get("id")
        return jsonify(
            {
                "ok": True,
                "matched": isinstance(mid, int),
                "id": mid if isinstance(mid, int) else None,
                "title": resolved.get("title"),
                "mode": resolved.get("mode"),
                "url": resolved.get("url"),
            }
        )


def _frontend_redirect(query: str) -> Any:
    """Send browser back to the web UI with a query flag."""
    # Prefer explicit frontend origin; else Referer host; else relative /
    front = (os.environ.get("ANILIST_FRONTEND_ORIGIN") or "").strip().rstrip("/")
    if not front:
        ref = request.headers.get("Referer") or ""
        try:
            u = urllib.parse.urlparse(ref)
            if u.scheme and u.netloc:
                front = f"{u.scheme}://{u.netloc}"
        except Exception:
            front = ""
    if not front:
        # fall back to same host as API without /api path
        try:
            front = request.url_root.rstrip("/")
        except RuntimeError:
            front = ""
    target = f"{front}/?{query}" if front else f"/?{query}"
    return redirect(target)

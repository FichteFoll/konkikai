"""
AniList OAuth + watch-progress sync (experimental).

No server env configuration. Each browser (``X-Client-Id``) logs in on its own;
the backend stores that browser's access token (enough for GraphQL mutations)
and uses it for progress writes. Sessions have no idle timeout.

Progress is written only for AniList accounts whose updates are enabled; the
per-account switch, its holds per tab (``X-Tab-Id``) and the session file live
in :mod:`playerctl_web.anilist.sessions`.

A token that AniList rejects raises ``TokenRejected`` from ``_graphql``; the route
error handler and the watch tracker drop it, which logs its browsers out with a
notice. Broad ``except Exception`` handlers on the way must re-raise it.

A background watch tracker is the automatic reporter of watching progress: it follows
host playerctl/mpv playback, independent of any connected client, and reports an
episode once the playback position and the accumulated playing time both reach
their configured shares of the video length (``anilistPositionPercent``/
``anilistPlayedPercent`` in the ``[simulplay]`` section of syncplay.ini, default
50/25); ``anilistSync`` there switches it off. ``/api/anilist/mark_watched`` is the
manual reporter: a browser sets the progress of a list entry to a chosen episode,
regardless of the sync switch. Both share the update rules: progress writes take
their status, start and end dates and rewatch count from
:mod:`playerctl_web.anilist.list_update`.

OAuth client id/secret are supplied by the frontend for the token exchange
only — never configured on the server.
"""

from __future__ import annotations

import http.client
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date
from typing import Any

from flask import Flask, jsonify, request

from playerctl_web import logutil
from playerctl_web.anilist import resolve as anilist_resolve
from playerctl_web.anilist import catalog as anilist_catalog
from playerctl_web.anilist import list_update
from playerctl_web.anilist import overrides as anilist_overrides
from playerctl_web.anilist import relations as anime_relations
from playerctl_web.anilist import sessions
from playerctl_web.anilist import user_lists
from playerctl_web.media import parse as _parse_media
from playerctl_web.syncplay import ini as syncplay_ini
from playerctl_web.web.dual_server import is_local_request
from playerctl_web.web.request_body import json_object

logger = logging.getLogger(__name__)

ANILIST_GRAPHQL = "https://graphql.anilist.co"
OAUTH_AUTHORIZE = "https://anilist.co/api/v2/oauth/authorize"
OAUTH_TOKEN = "https://anilist.co/api/v2/oauth/token"
# AniList's built-in PIN page — no need to host our own redirect for code display.
OAUTH_PIN_REDIRECT = "https://anilist.co/api/v2/oauth/pin"

_list_cache: dict[tuple[int, int], tuple[float, dict[str, Any] | None]] = {}
_empty_list_log_at: dict[tuple[int, int], float] = {}
_LIST_TTL = 6 * 60 * 60
_list_lock = threading.Lock()

# client_id → list of pending toasts
_pending_toasts: dict[str, list[dict[str, Any]]] = {}
_toasts_lock = threading.Lock()
_TOAST_MAX = 200

# Every title of a playlist is answered; most come from the local caches.
MATCH_BATCH_MAX = 1000
# The list status of a playlist comes from one cached collection, so a large
# playlist costs no more AniList requests than a small one.
LIST_STATUS_MAX_IDS = 500

# (anilist_user_id, source) → last reported episode (shared across devices)
_reported: dict[tuple[int, str], int] = {}
_reported_lock = threading.Lock()
# Bumped whenever entries are forgotten, see `_mark_reported`.
_reported_generation = 0


def forget_reported() -> int:
    """Forget every handled episode, so the playing one syncs again; returns how many."""
    global _reported_generation
    with _reported_lock:
        dropped = len(_reported)
        _reported.clear()
        _reported_generation += 1
    return dropped


def _forget_reported_of(user_id: int) -> int:
    """Forget the handled episodes of one AniList user; returns how many."""
    global _reported_generation
    with _reported_lock:
        keys = [key for key in _reported if key[0] == user_id]
        for key in keys:
            del _reported[key]
        _reported_generation += 1
    return len(keys)


def _mark_reported(user_id: int, source: str, episode: int, generation: int) -> None:
    """Remember a handled episode, unless entries were forgotten since `generation`.

    A watch tick that resolved its media before a mapping change must not
    mark the episode as handled under the old media id.
    """
    with _reported_lock:
        if generation == _reported_generation:
            _reported[(user_id, source)] = episode


def match_result(resolved: dict[str, Any]) -> dict[str, Any]:
    """One `/api/anilist/match_batch` result for a `_resolve`-shaped dict."""
    mid = resolved.get("id")
    rate_limited = bool(
        resolved.get("rateLimited")
        or resolved.get("mode") in ("rate_limited", "unavailable")
    )
    return {
        "matched": isinstance(mid, int),
        "id": mid if isinstance(mid, int) else None,
        "title": resolved.get("title"),
        "names": anilist_catalog.names_of(mid) if isinstance(mid, int) else {},
        "mode": resolved.get("mode"),
        "url": resolved.get("url"),
        "coverImage": resolved.get("coverImage"),
        "rateLimited": rate_limited,
        "rateLimitedFor": resolved.get("rateLimitedFor") or 0,
    }


def _client_key() -> str:
    cid = (request.headers.get("X-Client-Id") or "").strip()
    if cid:
        return cid
    # Fallback: remote + UA hash-ish so anonymous still gets a bucket
    remote = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown")
    if isinstance(remote, str) and "," in remote:
        remote = remote.split(",")[0].strip()
    return f"anon:{remote}"


def _tab_id() -> str | None:
    tab = (request.headers.get("X-Tab-Id") or request.args.get("tab_id") or "").strip()
    return tab or None


def _request_device_label() -> str:
    hint = (request.headers.get("X-Client-Device") or "").strip()
    if hint and not logutil._weak_device_hint(hint):
        return hint
    return logutil.device_label(request.headers.get("User-Agent", ""))


def _get_session(client_key: str | None = None) -> dict[str, Any] | None:
    key = client_key or _client_key()
    sess = sessions.get_browser(key)
    if sess and sess.get("access_token"):
        return sess
    # Host Chromium gets a new origin (random loopback port) every launch.
    if is_local_request() and key:
        adopted = sessions.adopt_local_browser(key)
        if adopted and adopted.get("access_token"):
            return adopted
    return None


def _store_login(sess: dict[str, Any]) -> dict[str, Any]:
    """Store a fresh login of this browser; a remote login holds its account on."""
    browser = _client_key()
    local = is_local_request()
    sessions.set_browser(
        browser, {**sess, "local": local, "device": _request_device_label()}
    )
    tab = _tab_id()
    if not local and tab:
        sessions.hold(sess["user_id"], browser, tab)
    return sessions.sync_state(sess["user_id"], tab_id=tab)


def _ui_score_to_api(score_in: float, score_format: str | None) -> float:
    """Map UI score (prompt is 1–10) to the value SaveMediaListEntry expects.

    Empirically, POINT_10 / POINT_10_DECIMAL accounts do *not* accept the
    historical 0–100 storage scale on mutation: sending 60 for a 6/10 was
    stored as 10/10 (clamped to the format max). Send the native format value
    instead. POINT_100* still uses 0–100.
    """
    fmt = (score_format or "POINT_100").upper().replace("-", "_")
    s = float(score_in)
    if fmt in ("POINT_10", "POINT_10_DECIMAL"):
        # Native 0–10 (decimals allowed for POINT_10_DECIMAL)
        if s > 10.0:
            # Caller accidentally passed 0–100; convert down
            s = s / 10.0
        return max(0.0, min(10.0, s))
    # Always scale the 1–10 UI value: passing small values through as native
    # made the mapping non-monotonic (6/10 → 3 stars, but 5/10 → 5 stars).
    # Both formats are whole stars/smileys; 0 means "no score", so a positive
    # score stays at least 1.
    if fmt == "POINT_5":
        s = s / 2.0 if s <= 10.0 else s / 20.0
        return max(1.0, min(5.0, float(round(s)))) if s > 0 else 0.0
    if fmt == "POINT_3":
        s = s / 10.0 * 3.0 if s <= 10.0 else s / 100.0 * 3.0
        return max(1.0, min(3.0, float(round(s)))) if s > 0 else 0.0
    # POINT_100 / POINT_100_DECIMAL: API uses 0–100
    if 0 < s <= 10:
        return max(0.0, min(100.0, s * 10.0))
    return max(0.0, min(100.0, s))


def _api_score_to_ui(score: float, score_format: str | None) -> float:
    """Normalize AniList's returned score for a 1–10 UI display."""
    fmt = (score_format or "POINT_100").upper().replace("-", "_")
    s = float(score)
    if fmt in ("POINT_10", "POINT_10_DECIMAL"):
        return max(0.0, min(10.0, s if s <= 10.0 else s / 10.0))
    if fmt == "POINT_5":
        return max(0.0, min(10.0, s * 2.0 if s <= 5.0 else s / 10.0))
    if fmt == "POINT_3":
        return max(0.0, min(10.0, (s / 3.0) * 10.0 if s <= 3.0 else s / 10.0))
    # 0–100 storage
    return max(0.0, min(10.0, s / 10.0 if s > 10.0 else s))


class TokenRejected(Exception):
    """AniList rejected an access token: it was revoked or has expired."""

    def __init__(self, token: str) -> None:
        super().__init__("AniList rejected the access token")
        self.token = token


# AniList does not document its answer to a revoked or expired token,
# hence the broad match on the error messages.
_TOKEN_REJECTED_MESSAGE = re.compile(r"invalid token|unauthorized", re.IGNORECASE)


def _rejects_token(errors: Any) -> bool:
    return isinstance(errors, list) and any(
        isinstance(e, dict) and _TOKEN_REJECTED_MESSAGE.search(str(e.get("message") or ""))
        for e in errors
    )


def _body_errors(body_raw: str) -> Any:
    try:
        payload = json.loads(body_raw)
    except json.JSONDecodeError:
        return None
    return payload.get("errors") if isinstance(payload, dict) else None


def _gql_lookup_label(query: str, variables: dict[str, Any] | None) -> str:
    """Short human label for logs: operation + interesting variables."""
    q = query or ""
    op = None
    m = re.search(r"(?:query|mutation)\s+(\w+)", q)
    if m:
        op = m.group(1)
    if not op:
        m = re.search(r"\{\s*(\w+)", q)
        op = m.group(1) if m else "GraphQL"
    parts = [op]
    if variables:
        # Prefer ids / search strings that answer "what was looked up?"
        for key in (
            "mediaId",
            "userId",
            "search",
            "userName",
            "progress",
            "status",
            "score",
        ):
            if key in variables and variables[key] is not None:
                parts.append(f"{key}={variables[key]!r}")
        # Aliased batch: m0, m1, …
        extra = []
        for k, v in variables.items():
            if k in ("mediaId", "userId", "search", "userName", "progress", "status", "score"):
                continue
            if k.startswith(("m", "s", "e")) and len(k) <= 4:
                extra.append(f"{k}={v!r}")
            if len(extra) >= 6:
                break
        parts.extend(extra)
    return " ".join(str(p) for p in parts)[:240]


def _graphql(
    query: str,
    variables: dict[str, Any] | None = None,
    token: str | None = None,
) -> dict[str, Any] | None:
    if anilist_resolve.is_rate_limited() or not anilist_resolve._wait_turn():
        return None
    lookup = _gql_lookup_label(query, variables)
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
            anilist_resolve._note_rate_headers(resp.headers)
        data = json.loads(raw)
        if data.get("errors"):
            errs = data["errors"]
            if token and _rejects_token(errs):
                logger.warning("AniList rejected the access token during %s", lookup)
                raise TokenRejected(token)
            msg = str(errs)
            if "Too Many Requests" in msg or any(
                isinstance(e, dict) and e.get("status") == 429 for e in errs
            ):
                anilist_resolve._note_rate_limit(None)
                logger.warning("AniList GraphQL rate limited during %s", lookup)
                return None
            # MediaList missing for user → data.MediaList is null; still usable
            not_found_only = all(
                isinstance(e, dict)
                and (
                    e.get("status") == 404
                    or "not found" in str(e.get("message", "")).lower()
                )
                for e in errs
            )
            if not_found_only and data.get("data") is not None:
                logger.debug(
                    "AniList GraphQL not-found (ok) for %s: %s",
                    lookup,
                    errs[0].get("message") if isinstance(errs[0], dict) else errs[0],
                )
                return data.get("data")
            logger.warning("AniList GraphQL errors for %s: %s", lookup, errs)
            return data.get("data")  # partial data if any
        return data.get("data")
    except urllib.error.HTTPError as e:
        body_raw = ""
        try:
            body_raw = e.read().decode("utf-8", "replace")
        except Exception:
            pass
        body_snip = body_raw[:240]
        if e.code == 429:
            retry_after = anilist_resolve._retry_after(e.headers)
            anilist_resolve._note_rate_limit(retry_after)
            logger.warning(
                "AniList HTTP 429 for %s%s",
                lookup,
                f" retry_after={retry_after}" if retry_after else "",
            )
            return None
        if token and (
            e.code == 401 or (e.code == 400 and _rejects_token(_body_errors(body_raw)))
        ):
            logger.warning("AniList rejected the access token during %s (HTTP %s)", lookup, e.code)
            raise TokenRejected(token) from None
        # 404: AniList often returns this for MediaList misses with
        # {"data":{"MediaList":null}}. Treat as a successful empty entry so
        # "not on list" paints red instead of staying white (inList undefined).
        if e.code == 404:
            data_obj = None
            try:
                payload = json.loads(body_raw) if body_raw else {}
                if isinstance(payload, dict):
                    data_obj = payload.get("data")
            except json.JSONDecodeError:
                data_obj = None
            if isinstance(data_obj, dict) or "MediaList" in (query or ""):
                # Expected when show is not on the user's list — cache handles
                # repeats; log at most once per (user, media) per 30 minutes.
                try:
                    uid = int((variables or {}).get("userId") or 0)
                    mid = int((variables or {}).get("mediaId") or 0)
                except (TypeError, ValueError):
                    uid, mid = 0, 0
                if uid and mid:
                    key = (uid, mid)
                    now = time.monotonic()
                    last = _empty_list_log_at.get(key, 0.0)
                    if now - last > 1800:
                        _empty_list_log_at[key] = now
                        logger.debug(
                            "AniList MediaList not on list for %s",
                            lookup,
                        )
                return data_obj if isinstance(data_obj, dict) else {"MediaList": None}
            logger.debug(
                "AniList HTTP 404 for %s body=%s",
                lookup,
                body_snip[:120],
            )
            return None
        logger.warning(
            "AniList HTTP %s for %s%s",
            e.code,
            lookup,
            f" body={body_snip!r}" if body_snip else "",
        )
        return None
    # OSError/HTTPException: urlopen re-raises dropped connections unwrapped,
    # and resp.read() can fail with IncompleteRead.
    except (
        urllib.error.URLError,
        TimeoutError,
        json.JSONDecodeError,
        OSError,
        http.client.HTTPException,
    ) as e:
        logger.warning("AniList GraphQL failed for %s: %s", lookup, e)
        return None


VIEWER_QUERY = """
query {
  Viewer {
    id
    name
    avatar { medium }
    mediaListOptions {
      scoreFormat
    }
  }
}
""".strip()

MEDIA_LIST_QUERY = """
query ($userId: Int, $mediaId: Int) {
  MediaList(userId: $userId, mediaId: $mediaId) {
    id
    status
    progress
    score
    repeat
    startedAt { year month day }
    completedAt { year month day }
    media {
      id
      episodes
      title { userPreferred romaji english }
      coverImage { medium large }
    }
  }
}
""".strip()

MEDIA_BY_ID = """
query ($id: Int) {
  Media(id: $id) {
    id
    episodes
    title { userPreferred romaji english }
    coverImage { large medium }
  }
}
""".strip()

_cover_cache: dict[int, str | None] = {}

SAVE_PROGRESS = """
mutation (
  $mediaId: Int
  $progress: Int
  $status: MediaListStatus
  $startedAt: FuzzyDateInput
  $completedAt: FuzzyDateInput
  $repeat: Int
) {
  SaveMediaListEntry(
    mediaId: $mediaId
    progress: $progress
    status: $status
    startedAt: $startedAt
    completedAt: $completedAt
    repeat: $repeat
  ) {
    id
    status
    progress
    score
    repeat
    startedAt { year month day }
    completedAt { year month day }
    media {
      id
      episodes
      title { userPreferred romaji english }
      coverImage { medium large }
    }
  }
}
""".strip()

SAVE_SCORE = """
mutation ($mediaId: Int, $score: Float) {
  SaveMediaListEntry(mediaId: $mediaId, score: $score) {
    id
    status
    progress
    score
    media {
      id
      episodes
      title { userPreferred romaji english }
      coverImage { medium large }
    }
  }
}
""".strip()


def invalidate_user_media_list(user_id: int, media_id: int) -> None:
    with _list_lock:
        _list_cache.pop((user_id, media_id), None)


def _store_saved_entry(user_id: int, media_id: int, saved: Any) -> None:
    """Cache the entry a `SaveMediaListEntry` mutation returned, for every list reader."""
    entry = saved if isinstance(saved, dict) else None
    invalidate_user_media_list(user_id, media_id)
    with _list_lock:
        _list_cache[(user_id, media_id)] = (time.monotonic() + _LIST_TTL, entry)
    if entry is not None:
        user_lists.patch(user_id, media_id, entry)


class ListFetchError(Exception):
    """The MediaList lookup failed (transport error, rate limit), as opposed to
    the show not being on the user's list."""


def get_user_media_list(
    user_id: int, media_id: int, token: str, *, bypass_cache: bool = False
) -> dict[str, Any] | None:
    """The user's list entry for a media id, or None when it is not on the list.

    Raises `ListFetchError` when AniList could not be asked.
    """
    key = (user_id, media_id)
    if not bypass_cache:
        with _list_lock:
            hit = _list_cache.get(key)
            if hit is not None:
                exp, payload = hit
                if time.monotonic() < exp:
                    return payload
                _list_cache.pop(key, None)

    data = _graphql(MEDIA_LIST_QUERY, {"userId": user_id, "mediaId": media_id}, token=token)
    if data is None:
        # Transport / hard GraphQL failure — do not cache as "not on list"
        raise ListFetchError(f"MediaList lookup failed for media {media_id}")
    entry = None
    if isinstance(data.get("MediaList"), dict):
        entry = data["MediaList"]
    # MediaList null means not on list — safe to cache
    with _list_lock:
        _list_cache[key] = (time.monotonic() + _LIST_TTL, entry)
        if len(_list_cache) > 2048:
            for k in list(_list_cache.keys())[:256]:
                _list_cache.pop(k, None)
    user_lists.patch(user_id, media_id, entry)
    return entry


def _push_toast(client_key: str, payload: dict[str, Any]) -> None:
    payload = {**payload, "ts": time.time(), "id": f"t-{int(time.time() * 1000)}"}
    with _toasts_lock:
        bucket = _pending_toasts.setdefault(client_key, [])
        bucket.append(payload)
        while len(bucket) > _TOAST_MAX:
            bucket.pop(0)


def drain_toasts(client_key: str) -> list[dict[str, Any]]:
    with _toasts_lock:
        out = list(_pending_toasts.get(client_key) or [])
        _pending_toasts[client_key] = []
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
    if isinstance(img, str) and img.startswith("http"):
        return img
    if isinstance(img, dict):
        for k in ("large", "medium"):
            v = img.get(k)
            if isinstance(v, str) and v.startswith("http"):
                return v
    return None


def _cover_for_media_id(
    media_id: int, list_entry: dict[str, Any] | None = None
) -> str | None:
    """Cover for a media id (list entry → catalog → GraphQL Media)."""
    if list_entry and isinstance(list_entry.get("media"), dict):
        c = _cover(list_entry["media"])
        if c:
            _cover_cache[media_id] = c
            return c
    if media_id in _cover_cache:
        return _cover_cache[media_id]
    try:
        from playerctl_web.anilist import catalog as anilist_catalog

        anilist_catalog._load()
        with anilist_catalog._lock:
            ent = anilist_catalog._catalog.get(str(media_id))
        if ent and isinstance(ent.get("coverImage"), str):
            c = ent["coverImage"]
            if c.startswith("http"):
                _cover_cache[media_id] = c
                return c
    except Exception:
        pass
    if anilist_resolve.is_rate_limited():
        return None
    data = _graphql(MEDIA_BY_ID, {"id": int(media_id)})
    if data is None:
        # Failed request: do not remember "no cover" until restart
        return None
    media = data.get("Media") if isinstance(data, dict) else None
    c = _cover(media if isinstance(media, dict) else None)
    _cover_cache[media_id] = c
    if c and isinstance(media, dict):
        try:
            from playerctl_web.anilist import catalog as anilist_catalog

            anilist_catalog.remember_media(media)
        except Exception:
            pass
    return c


def _viewer_from_token(token: str) -> dict[str, Any] | None:
    data = _graphql(VIEWER_QUERY, token=token)
    v = (data or {}).get("Viewer")
    return v if isinstance(v, dict) and v.get("id") and v.get("name") else None


def _login_viewer(token: str) -> dict[str, Any] | None:
    """The viewer of a token being logged in; a rejected one is merely invalid."""
    try:
        return _viewer_from_token(token)
    except TokenRejected:
        return None


def _today() -> date:
    return date.today()


def _offer_rewatch(user_id: int, media_id: int, entry: dict[str, Any]) -> None:
    """Ask every browser of the account whether a completed show is watched again."""
    media = entry.get("media") if isinstance(entry.get("media"), dict) else None
    title = _media_title(media)
    toast = {
        "kind": "anilist_rewatch_prompt",
        "message": f"AniList: watching {title} again?",
        "title": title,
        "episode": 1,
        "coverImage": _cover(media),
        "mediaId": media_id,
        "status": "COMPLETED",
    }
    for browser in sessions.browsers_of(user_id):
        _push_toast(browser, toast)


def _has_score(entry: dict[str, Any] | None) -> bool:
    if not entry:
        return False
    score = entry.get("score")
    try:
        return score is not None and float(score) > 0
    except (TypeError, ValueError):
        return False


def _progress_toast(
    media_id: int,
    episode: int,
    status: str | None,
    media: dict[str, Any] | None,
    *,
    already_scored: bool,
) -> dict[str, Any]:
    """The toast announcing a progress write; completing an unscored show asks for a score."""
    title = _media_title(media)
    completed = status == "COMPLETED"
    if completed:
        message = f"AniList: {title} completed (ep {episode})"
    else:
        message = f"AniList: {title} → ep {episode}"
    return {
        "kind": "anilist_progress",
        "message": message,
        "title": title,
        "episode": episode,
        "coverImage": _cover(media),
        "mediaId": media_id,
        "status": status,
        "completed": completed,
        "needsScore": completed and not already_scored,
    }


def _room_log_progress(auth: dict[str, Any], toast: dict[str, Any]) -> None:
    user = auth.get("username") or "user"
    if toast["completed"]:
        _room_log(f"AniList: {user} completed {toast['title']} (ep {toast['episode']})")
    else:
        _room_log(f"AniList: {user} set {toast['title']} to ep {toast['episode']}")


def _save_failed_answer():
    """The answer to a failed manual save; an exhausted request budget is temporary, so say AniList is unavailable."""
    # `_graphql` also refuses when no local request slot frees up in time,
    # which `is_rate_limited()` alone does not show.
    if anilist_resolve.is_rate_limited() or anilist_resolve.next_turn_in() > 0:
        return jsonify({"ok": False, "error": "list_unavailable", "rateLimited": True}), 503
    return jsonify({"ok": False, "error": "update_failed"}), 502


def _list_unavailable_skip(media_id: int, episode: int) -> dict[str, Any]:
    """Skip without marking the episode as reported, so the watch tracker retries."""
    rate_limited = anilist_resolve.is_rate_limited()
    return {
        "ok": True,
        "skipped": "list_unavailable",
        "mode": "rate_limited" if rate_limited else "unavailable",
        "rateLimited": rate_limited,
        "episode": episode,
        "mediaId": media_id,
    }


def try_update_progress(
    *,
    client_key: str,
    title: str,
    episode: int,
    source: str,
) -> dict[str, Any]:
    auth = _get_session(client_key)
    if not auth:
        return {"ok": False, "error": "not_logged_in"}

    if episode < 1:
        return {"ok": False, "error": "bad_episode"}

    try:
        user_id = int(auth["user_id"])
    except (KeyError, TypeError, ValueError):
        return {"ok": False, "error": "bad_session"}

    with _reported_lock:
        generation = _reported_generation
        prev = _reported.get((user_id, source))
        if prev is not None and prev >= episode:
            return {"ok": True, "skipped": "already_reported", "episode": episode}

    resolved = anilist_overrides.for_source(source) or anilist_resolve._resolve(title)
    media_id = resolved.get("id")
    if not isinstance(media_id, int):
        rate_limited = bool(
            resolved.get("rateLimited")
            or resolved.get("mode") in ("rate_limited", "unavailable")
        )
        if not rate_limited:
            # Permanent: unmatched title for this file
            _mark_reported(user_id, source, episode, generation)
        return {
            "ok": True,
            "skipped": "no_anilist_match",
            "mode": resolved.get("mode"),
            "title": title,
            "rateLimited": rate_limited,
        }

    # Multi-cour continuous numbering → destination AniList id/episode
    try:
        media_id, episode = anime_relations.redirect(int(media_id), int(episode))
    except Exception:
        pass

    token = str(auth["access_token"])

    # Prefer cache — only force-refresh when we are about to mutate
    try:
        entry = get_user_media_list(user_id, media_id, token, bypass_cache=False)
        if entry is None:
            # One live lookup (handles first sight + GraphQL 404 → empty)
            entry = get_user_media_list(user_id, media_id, token, bypass_cache=True)
    except ListFetchError:
        return _list_unavailable_skip(media_id, episode)

    if episode == 1 and entry and entry.get("status") == "COMPLETED":
        _mark_reported(user_id, source, episode, generation)
        _offer_rewatch(user_id, media_id, entry)
        return {"ok": True, "skipped": "rewatch_prompt", "episode": 1, "mediaId": media_id}

    current_progress = 0
    if entry and isinstance(entry.get("progress"), int):
        current_progress = int(entry["progress"])

    if current_progress >= episode:
        _mark_reported(user_id, source, episode, generation)
        return {
            "ok": True,
            "skipped": "already_at_or_past",
            "progress": current_progress,
            "episode": episode,
            "mediaId": media_id,
        }

    if current_progress != episode - 1:
        # Permanent for this file: do not re-query AniList every 2s.
        # (Cour/part mismatches need relations — out of scope for now.)
        _mark_reported(user_id, source, episode, generation)
        return {
            "ok": True,
            "skipped": "not_next_episode",
            "progress": current_progress,
            "episode": episode,
            "mediaId": media_id,
            "title": resolved.get("title") or title,
        }

    def _episodes_total(ent: dict[str, Any] | None, media: dict[str, Any] | None = None) -> int | None:
        for obj in (ent,):
            if obj and isinstance(obj.get("media"), dict):
                te = obj["media"].get("episodes")
                if isinstance(te, int) and te > 0:
                    return te
        if media and isinstance(media.get("episodes"), int) and media["episodes"] > 0:
            return int(media["episodes"])
        return None

    def _beyond_total(total: int) -> dict[str, Any]:
        _mark_reported(user_id, source, episode, generation)
        logger.info(
            "AniList progress skip episode_beyond_total media=%s ep=%s total=%s title=%r",
            media_id,
            episode,
            total,
            resolved.get("title") or title,
        )
        return {
            "ok": True,
            "skipped": "episode_beyond_total",
            "episode": episode,
            "total": total,
            "mediaId": media_id,
            "title": resolved.get("title") or title,
        }

    total_eps = _episodes_total(entry if isinstance(entry, dict) else None)
    if total_eps is not None and episode > total_eps:
        return _beyond_total(total_eps)

    # Fresh list check right before write
    entry2: dict[str, Any] | None = None
    invalidate_user_media_list(user_id, media_id)
    try:
        entry2 = get_user_media_list(user_id, media_id, token, bypass_cache=True)
    except ListFetchError:
        return _list_unavailable_skip(media_id, episode)
    if entry2 and isinstance(entry2.get("progress"), int):
        current_progress = int(entry2["progress"])
        if current_progress >= episode:
            _mark_reported(user_id, source, episode, generation)
            return {
                "ok": True,
                "skipped": "already_at_or_past",
                "progress": current_progress,
                "episode": episode,
                "mediaId": media_id,
            }
        if current_progress != episode - 1:
            _mark_reported(user_id, source, episode, generation)
            return {
                "ok": True,
                "skipped": "not_next_episode",
                "progress": current_progress,
                "episode": episode,
                "mediaId": media_id,
                "title": resolved.get("title") or title,
            }

    before = entry2 or (entry if isinstance(entry, dict) else None)
    try:
        plan = list_update.plan_list_update(
            before, episode, total=_episodes_total(before), today=_today()
        )
    except list_update.EpisodeBeyondTotal:
        return _beyond_total(_episodes_total(before))

    data = _graphql(SAVE_PROGRESS, {"mediaId": media_id, **plan}, token=token)
    if not data or not data.get("SaveMediaListEntry"):
        return {"ok": False, "error": "update_failed", "mediaId": media_id}

    saved = data["SaveMediaListEntry"]
    media = saved.get("media") if isinstance(saved, dict) else None
    # The list entry lacked the episode count, the saved media knows it:
    # a second write completes the show.
    if plan["status"] != "COMPLETED" and isinstance(media, dict):
        te = media.get("episodes")
        if isinstance(te, int) and te == episode:
            plan2 = list_update.plan_list_update(before, episode, total=te, today=_today())
            data2 = _graphql(SAVE_PROGRESS, {"mediaId": media_id, **plan2}, token=token)
            if data2 and data2.get("SaveMediaListEntry"):
                saved = data2["SaveMediaListEntry"]
                media = saved.get("media") if isinstance(saved, dict) else media
                plan = plan2
    _store_saved_entry(user_id, media_id, saved)

    _mark_reported(user_id, source, episode, generation)
    status = plan["status"]

    already_scored = _has_score(entry2 if isinstance(entry2, dict) else None) or _has_score(
        saved if isinstance(saved, dict) else None
    )
    toast = _progress_toast(media_id, episode, status, media, already_scored=already_scored)
    for browser in sessions.browsers_of(user_id):
        _push_toast(browser, toast)
    if toast.get("needsScore"):
        logger.debug(
            "AniList score toast queued media=%s ep=%s title=%r client=%s "
            "(frontend duration 120s)",
            media_id,
            episode,
            toast.get("title"),
            client_key[:12],
        )
    logger.info(
        "AniList progress %r ep %s → %s media=%s status=%s client=%s user=%s",
        toast["title"],
        current_progress,
        episode,
        media_id,
        status,
        client_key[:12],
        auth.get("username"),
    )
    _room_log_progress(auth, toast)
    return {"ok": True, "updated": True, "toast": toast, **toast}


def _room_log(msg: str) -> None:
    """Add `msg` to the Syncplay room log, if a connection exists."""
    from playerctl_web import syncplay_connection as sc

    if sc is None:
        logger.info("%s", msg)
        return
    sc.add_log_line(msg)



# --- Server-side playtime tracking (works while phones sleep) -----------------
# Playback is on the host (mpv); clients only remote-control. Accumulate real
# Playing time here and push AniList updates for every logged-in session.

_watch_lock = threading.Lock()
_watch_source: str | None = None
_watch_accum = 0.0
_watch_last_tick: float | None = None
_watch_thread_started = False
_watch_logged_no_ep: set[str] = set()
_watch_logged_threshold: set[str] = set()
_watch_settings_error: str | None = None
# Last seen `anilistSync` state; a change is pushed to the frontend as an `anilist` event.
_watch_enabled: bool | None = None

DEFAULT_POSITION_PERCENT = 50.0
DEFAULT_PLAYED_PERCENT = 25.0


@dataclass(frozen=True)
class WatchSettings:
    enabled: bool
    position_percent: float
    played_percent: float


def _percent(raw: str, default: float) -> float:
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if 0 < value <= 100 else default


def read_watch_settings() -> WatchSettings:
    """Watch sync settings from ``[simulplay]`` in ``syncplay.ini``, with defaults."""
    raw = syncplay_ini.read_simulplay_settings()
    return WatchSettings(
        enabled=raw["anilistSync"].strip().lower() not in ("0", "false", "no", "off"),
        position_percent=_percent(raw["anilistPositionPercent"], DEFAULT_POSITION_PERCENT),
        played_percent=_percent(raw["anilistPlayedPercent"], DEFAULT_PLAYED_PERCENT),
    )


def watch_enabled() -> bool:
    """Whether the watch tracker reports progress; an unreadable ``syncplay.ini`` pauses it."""
    try:
        return read_watch_settings().enabled
    except OSError:
        return False


def _note_watch_enabled(enabled: bool, settings_read: bool) -> None:
    global _watch_enabled
    if enabled == _watch_enabled:
        return
    if not enabled and settings_read:
        logger.info("AniList watch: off (anilistSync in syncplay.ini)")
    elif enabled and _watch_enabled is False:
        logger.info("AniList watch: on")
    _watch_enabled = enabled
    from playerctl_web.web import events

    events.get_hub().notify("anilist")


def progress_threshold_met(
    position: float | None, played: float, duration: float, settings: WatchSettings
) -> bool:
    if duration <= 0 or position is None:
        return False
    return (
        position >= duration * settings.position_percent / 100
        and played >= duration * settings.played_percent / 100
    )


def _basename(path: str) -> str:
    path = (path or "").replace("\\", "/").rstrip("/")
    return path.split("/")[-1] if path else ""



def _aniparse_dict(name: str) -> dict[str, Any] | None:
    """Use server aniparse (same as /api/parse_media) when available."""
    try:
        base = _basename(name)
        if not base:
            return None
        if not getattr(_parse_media, "ANIPARSE_AVAILABLE", False):
            return None
        return _parse_media._parse_cached(base)
    except Exception:
        return None


def _aniparse_first_series(parsed: dict[str, Any]) -> dict[str, Any] | None:
    """Return the first entry of the nested ``series`` list of newer aniparse output."""
    series = parsed.get("series")
    if isinstance(series, list) and series and isinstance(series[0], dict):
        return series[0]
    return None


def _aniparse_series_episode(parsed: dict[str, Any]) -> int | None:
    s0 = _aniparse_first_series(parsed)
    episodes = s0.get("episode") if s0 else None
    if not isinstance(episodes, list) or not episodes or not isinstance(episodes[0], dict):
        return None
    n = episodes[0].get("number")
    if isinstance(n, int) and n >= 1:
        return n
    return None


def _parse_episode_from_name(name: str) -> int | None:
    parsed = _aniparse_dict(name)
    if parsed:
        episode = _aniparse_series_episode(parsed)
        if episode is not None:
            return episode
        for key in ("episode_number", "episode", "episodes"):
            val = parsed.get(key)
            if isinstance(val, (int, float)) and int(val) >= 1:
                return int(val)
            if isinstance(val, str) and val.strip().isdigit():
                n = int(val.strip())
                if n >= 1:
                    return n
            if isinstance(val, list) and val:
                try:
                    n = int(val[0])
                    if n >= 1:
                        return n
                except (TypeError, ValueError):
                    pass
    # Minimal fallback when aniparse is unavailable
    stem = re.sub(r"\.[^.]+$", "", _basename(name))
    m = re.search(r"(?:^|[\s._-])(\d{1,4})v\d+\b", stem, re.I)
    if not m:
        m = re.search(r"[Ss]\d{1,2}[EeXx](\d{1,4})", stem)
    if not m:
        m = re.search(
            r"(?:^|[^a-zA-Z0-9])(?:E|EP|Episode[\s._-]*)(\d{1,4})(?:[^a-zA-Z0-9]|$)",
            stem,
            re.I,
        )
    if not m:
        m = re.search(r"(?:^|[\s._-])(\d{2,3})$", stem)
    if m:
        n = int(m.group(1))
        if n not in (480, 720, 1080, 2160) and 1 <= n <= 9999:
            return n
    return None


def _series_title_from_name(name: str) -> str:
    parsed = _aniparse_dict(name)
    if parsed:
        for key in ("anime_title", "title", "series", "anime"):
            val = parsed.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        s0 = _aniparse_first_series(parsed)
        val = s0.get("title") if s0 else None
        if isinstance(val, str) and val.strip():
            return val.strip()
    t = _basename(name)
    t = re.sub(r"\.[^.]+$", "", t)
    t = re.sub(r"[\s._-]*\[[^\]]*\]", "", t)
    t = re.sub(r"[\s._-]*\([^\)]*\)", "", t)
    t = re.sub(r"[\s._-]*[Ss]\d{1,2}[Ee]\d{1,4}.*$", "", t)
    t = re.sub(r"[\s._-]*[Ee](?:P(?:isode)?)?[\s._-]*\d{1,4}.*$", "", t, flags=re.I)
    t = re.sub(r"[\s._-]*[Ss]\d{1,2}.*$", "", t)
    t = re.sub(r"[\s._-]+\d{1,4}v\d+\s*$", "", t, flags=re.I)
    t = re.sub(r"[\s._-]+\d{1,4}\s*$", "", t)
    t = re.sub(r"[._]+", " ", t)
    return " ".join(t.split()).strip()


def _playback_snapshot() -> tuple[str | None, bool, float, float | None]:
    """Return (source_path, is_playing, duration_seconds, position_seconds).

    The position is ``None`` when no source reports it.

    Prefer mpv IPC and Syncplay state — playerctl often cannot see this host's
    mpv ("No player could handle this command") under Syncplay.
    """
    source: str | None = None
    paused: bool | None = None
    duration = 0.0
    position: float | None = None

    # 1) Syncplay current item + playhead (works with pretend-playing)
    try:
        from playerctl_web import syncplay_connection as sc

        if sc is not None:
            item = sc.get_current_item()
            if item:
                source = str(item)
            try:
                sc_pos, sc_paused = sc.get_playhead()
                position = float(sc_pos)
                paused = bool(sc_paused)
            except Exception:
                pass
            try:
                duration = float(sc.get_duration() or 0.0)
            except Exception:
                pass
    except Exception:
        pass

    # 2) mpv IPC — authoritative pause/path/duration/position when available
    try:
        from playerctl_web.mpv import client as mpv_client

        client = mpv_client.get_mpv_client()
        if client.connected:
            mpv_paused = client.get("pause")
            if mpv_paused is not None:
                paused = bool(mpv_paused)
            pdata = client.get("path")
            if isinstance(pdata, str) and pdata.strip():
                source = pdata.strip()
            d = client.get("duration")
            if d is not None:
                duration = float(d)
            pos = client.position()
            if pos is not None:
                position = float(pos)
    except Exception:
        pass

    # 3) playerctl fallback
    if source is None or paused is None or position is None:
        import shutil
        import subprocess
        from urllib.parse import unquote

        pct = shutil.which("playerctl")
        if pct:
            if paused is None:
                try:
                    st = subprocess.run(
                        [pct, "--player=mpv", "status"],
                        capture_output=True,
                        text=True,
                        timeout=3,
                        check=False,
                    )
                    out = (st.stdout or "").strip()
                    if out == "Playing":
                        paused = False
                    elif out in ("Paused", "Stopped"):
                        paused = True
                except Exception:
                    pass
            if source is None:
                for field in ("xesam:url", "url", "title"):
                    try:
                        r = subprocess.run(
                            [pct, "--player=mpv", "metadata", field],
                            capture_output=True,
                            text=True,
                            timeout=3,
                            check=False,
                        )
                        val = (r.stdout or "").strip()
                        if val:
                            if val.startswith("file://"):
                                val = unquote(val[7:])
                            source = val
                            break
                    except Exception:
                        continue
            if duration <= 0:
                try:
                    ln = subprocess.run(
                        [pct, "--player=mpv", "metadata", "mpris:length"],
                        capture_output=True,
                        text=True,
                        timeout=3,
                        check=False,
                    )
                    raw = (ln.stdout or "").strip()
                    if raw.isdigit():
                        duration = int(raw) / 1_000_000.0
                except Exception:
                    pass
            if position is None:
                try:
                    ps = subprocess.run(
                        [pct, "--player=mpv", "position"],
                        capture_output=True,
                        text=True,
                        timeout=3,
                        check=False,
                    )
                    position = float((ps.stdout or "").strip())
                except Exception:
                    pass

    is_playing = paused is False
    return source, is_playing, duration, position


def _sync_session_keys() -> list[str]:
    """One browser per account with enabled updates, whose token writes progress."""
    keys = (sessions.pick_browser(uid) for uid in sessions.enabled_accounts())
    return [key for key in keys if key is not None]


def _watch_tick() -> None:
    global _watch_source, _watch_accum, _watch_last_tick, _watch_settings_error
    try:
        settings = read_watch_settings()
    except OSError as e:
        # Ticks run every 2 s; warn once per distinct error instead of every tick.
        if str(e) != _watch_settings_error:
            logger.warning("AniList watch: cannot read settings, sync paused: %s", e)
            _watch_settings_error = str(e)
        settings = None
    else:
        _watch_settings_error = None
    enabled = settings is not None and settings.enabled
    _note_watch_enabled(enabled, settings_read=settings is not None)
    if not enabled:
        with _watch_lock:
            _watch_last_tick = None
        return

    source_raw, is_playing, duration, position = _playback_snapshot()
    now = time.monotonic()
    # Identity by basename so mpv full path vs Syncplay relative item don't reset timer
    source = _basename(source_raw) if source_raw else None
    if source_raw and not source:
        source = source_raw

    with _watch_lock:
        if not source or not is_playing:
            _watch_last_tick = None
            return

        if source != _watch_source:
            _watch_source = source
            _watch_accum = 0.0
            _watch_last_tick = now
            _watch_logged_no_ep.discard(source)
            for k in list(_watch_logged_threshold):
                if k.startswith(source + "::"):
                    _watch_logged_threshold.discard(k)
            logger.info(
                "AniList watch: timer started for %r",
                source[:120],
            )
            return

        if _watch_last_tick is not None:
            # Cap per tick so a stalled thread does not dump minutes at once
            _watch_accum += min(5.0, now - _watch_last_tick)
        _watch_last_tick = now
        accum = _watch_accum

    if not progress_threshold_met(position, accum, duration, settings):
        return

    base = _basename(source)
    episode = _parse_episode_from_name(base)
    if episode is None:
        if base not in _watch_logged_no_ep:
            _watch_logged_no_ep.add(base)
            logger.info("AniList watch: no episode in %r", base[:120])
        return
    title = _series_title_from_name(source)
    if not title:
        return

    keys = _sync_session_keys()
    th_key = f"{source}::{episode}"
    first_threshold = th_key not in _watch_logged_threshold
    if first_threshold:
        _watch_logged_threshold.add(th_key)
        if not keys:
            logger.info(
                "AniList watch: threshold met ep=%s title=%r but no enabled sessions",
                episode,
                title,
            )
        else:
            logger.info(
                "AniList watch: threshold met ep=%s title=%r sessions=%s",
                episode,
                title,
                len(keys),
            )

    if not keys:
        return

    seen_users: set[int] = set()
    for key in keys:
        sess = _get_session(key)
        if not sess:
            continue
        try:
            uid = int(sess["user_id"])
        except (KeyError, TypeError, ValueError):
            uid = -1
        if uid in seen_users:
            continue
        if uid >= 0:
            seen_users.add(uid)
        user = sess.get("username") or uid
        try:
            result = try_update_progress(
                client_key=key,
                title=title,
                episode=episode,
                source=source,
            )
            # One line per account for the meaningful outcome, once per threshold.
            # try_update_progress logs successful updates itself.
            if result.get("updated"):
                pass
            elif result.get("error") and result.get("error") != "not_logged_in":
                logger.warning(
                    "AniList watch: user=%s error %s ep=%s",
                    user,
                    result.get("error"),
                    episode,
                )
            elif result.get("rateLimited") or result.get("mode") in (
                "rate_limited",
                "unavailable",
            ):
                # Keep threshold pending until AniList is usable again
                _watch_logged_threshold.discard(th_key)
                if first_threshold:
                    logger.info(
                        "AniList watch: user=%s deferred (rate limited) ep=%s title=%r",
                        user,
                        episode,
                        title,
                    )
            elif result.get("skipped") and first_threshold:
                logger.info(
                    "AniList watch: user=%s skip %s ep=%s list=%s title=%r",
                    user,
                    result.get("skipped"),
                    episode,
                    result.get("progress"),
                    result.get("title") or title,
                )
        except TokenRejected as e:
            logger.info("AniList watch: dropped the rejected token of user %s", user)
            sessions.drop_token(e.token, "revoked")
        except Exception as e:
            logger.warning("AniList watch: user=%s progress failed: %s", user, e)


def _watch_loop() -> None:
    logger.info("AniList server-side watch tracker started")
    while True:
        try:
            _watch_tick()
        except Exception as e:
            logutil.rate_limit.warning(
                "anilist-watch-tick", "AniList watch tick error: %s", e, exc_info=True, logger=logger
            )
        time.sleep(2.0)


def start_watch_tracker() -> None:
    global _watch_thread_started
    if _watch_thread_started:
        return
    _watch_thread_started = True
    th = threading.Thread(target=_watch_loop, name="anilist-watch", daemon=True)
    th.start()



def _list_status(media_id: int, entry: dict[str, Any] | None) -> dict[str, Any]:
    if entry is None:
        return {
            "inList": False,
            "progress": None,
            "status": None,
            "episodes": None,
            "coverImage": _cover_for_media_id(media_id, None),
        }
    prog = entry.get("progress")
    media = entry.get("media")
    episodes = media.get("episodes") if isinstance(media, dict) else None
    return {
        "inList": True,
        "progress": int(prog) if isinstance(prog, int) else 0,
        "status": entry.get("status"),
        "episodes": episodes if isinstance(episodes, int) else None,
        "coverImage": _cover_for_media_id(media_id, entry),
    }


def fetch_list_status_batch(
    user_id: int, token: str, media_ids: list[int], *, fresh: bool = False
) -> dict[int, dict[str, Any]] | None:
    """List progress/status for many media ids from the user's shared collection.

    ``fresh`` accepts only a collection fetched moments ago. A show absent from
    the collection is not on the list. ``None`` when the collection could not
    be fetched and nothing is cached, so no show is reported as not on the list.
    """
    max_age = user_lists.FRESH_MAX_AGE_S if fresh else user_lists.MAX_AGE_S
    rows = user_lists.rows(user_id, token, _graphql, max_age=max_age)
    if rows is None:
        logger.warning(
            "AniList MediaListCollection failed; leaving %s list statuses unfilled",
            len(media_ids),
        )
        return None
    return {mid: _list_status(mid, rows.get(mid)) for mid in dict.fromkeys(media_ids)}


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _episodes_of(media_id: int, entry: dict[str, Any] | None) -> int | None:
    """The episode count from the list entry, else from AniList's media (None when unknown)."""
    media = (entry or {}).get("media")
    if not isinstance(media, dict):
        data = _graphql(MEDIA_BY_ID, {"id": media_id})
        media = (data or {}).get("Media")
    episodes = media.get("episodes") if isinstance(media, dict) else None
    return _positive_int(episodes)


def _host_only():
    return jsonify({"ok": False, "error": "host_only"}), 403


def _unknown_account():
    return jsonify({"ok": False, "error": "unknown_account"}), 404


def _logged_out_status(browser: str, rl: float):
    return jsonify(
        {
            "ok": True,
            "loggedIn": False,
            "configured": True,  # no server config required
            "username": None,
            "userId": None,
            "rateLimited": rl > 0,
            "rateLimitedFor": round(rl, 1),
            "sync": None,
            "notice": sessions.notice(browser),
        }
    )


def register_anilist_sync(app: Flask) -> None:
    @app.errorhandler(TokenRejected)
    def anilist_token_rejected(e: TokenRejected):
        sessions.drop_token(e.token, "revoked")
        return jsonify({"ok": False, "error": "login_expired"}), 401

    @app.get("/api/anilist/auth/status")
    def anilist_auth_status():
        browser = _client_key()
        sess = _get_session(browser)
        rl = anilist_resolve.rate_limited_remaining()
        if not sess:
            return _logged_out_status(browser, rl)
        # Backfill score_format for sessions created before we stored it
        if not sess.get("score_format") and sess.get("access_token"):
            try:
                viewer = _viewer_from_token(str(sess["access_token"]))
                if viewer:
                    opts = viewer.get("mediaListOptions") or {}
                    fmt = (opts.get("scoreFormat") if isinstance(opts, dict) else None) or "POINT_100"
                    sess["score_format"] = fmt
                    sessions.update_browser(browser, score_format=fmt)
            except TokenRejected as e:
                sessions.drop_token(e.token, "revoked")
                return _logged_out_status(browser, rl)
            except Exception:
                pass
        return jsonify(
            {
                "ok": True,
                "loggedIn": True,
                "configured": True,
                "username": sess.get("username"),
                "userId": sess.get("user_id"),
                "avatar": sess.get("avatar"),
                "scoreFormat": sess.get("score_format") or "POINT_100",
                "rateLimited": rl > 0,
                "rateLimitedFor": round(rl, 1),
                "sync": sessions.sync_state(sess["user_id"], tab_id=_tab_id()),
                "watchEnabled": watch_enabled(),
                "notice": sessions.notice(browser),
            }
        )

    @app.get("/api/anilist/oauth/authorize_url")
    def anilist_oauth_authorize_url():
        """Build AniList authorize URL. client_id comes from the frontend.

        Default response_type=token → AniList PIN page puts access_token in the
        URL hash (Trackma-style). No client_secret required.
        """
        client_id = (request.args.get("client_id") or "").strip()
        if not client_id:
            return jsonify({"ok": False, "error": "client_id_required"}), 400
        response_type = (request.args.get("response_type") or "token").strip() or "token"
        redirect_uri = (request.args.get("redirect_uri") or OAUTH_PIN_REDIRECT).strip()
        params = {
            "client_id": client_id,
            "response_type": response_type,
        }
        # token flow uses AniList's pin page; code flow needs redirect_uri
        if response_type == "code":
            params["redirect_uri"] = redirect_uri
        url = f"{OAUTH_AUTHORIZE}?{urllib.parse.urlencode(params)}"
        return jsonify(
            {
                "ok": True,
                "authorizeUrl": url,
                "redirectUri": redirect_uri,
                "responseType": response_type,
                "pinRedirect": True,
            }
        )

    @app.post("/api/anilist/oauth/exchange")
    def anilist_oauth_exchange():
        """
        Exchange an authorization code for a token.
        client_id + client_secret are provided by the frontend (device-local).
        Session is stored under this request's X-Client-Id.
        """
        body = json_object()
        code = (body.get("code") or "").strip()
        client_id = (body.get("client_id") or body.get("clientId") or "").strip()
        client_secret = (body.get("client_secret") or body.get("clientSecret") or "").strip()
        redirect_uri = (body.get("redirect_uri") or body.get("redirectUri") or OAUTH_PIN_REDIRECT).strip()
        if not code or not client_id or not client_secret:
            return jsonify(
                {
                    "ok": False,
                    "error": "missing_fields",
                    "message": "code, client_id and client_secret required",
                }
            ), 400

        form = urllib.parse.urlencode(
            {
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "code": code,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            OAUTH_TOKEN,
            data=form,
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
            return jsonify({"ok": False, "error": "token_exchange", "message": str(e)}), 400

        access = token_data.get("access_token")
        if not access:
            return jsonify({"ok": False, "error": "no_token"}), 400

        viewer = _login_viewer(str(access))
        if not viewer:
            return jsonify({"ok": False, "error": "viewer"}), 400

        opts = viewer.get("mediaListOptions") or {}
        sess = {
            "access_token": str(access),
            "user_id": int(viewer["id"]),
            "username": str(viewer["name"]),
            "avatar": ((viewer.get("avatar") or {}).get("medium")),
            "score_format": (opts.get("scoreFormat") if isinstance(opts, dict) else None)
            or "POINT_100",
            "saved_at": time.time(),
        }
        sync_state = _store_login(sess)
        logger.info(
            "AniList login ok user=%s id=%s client=%s",
            sess["username"],
            sess["user_id"],
            _client_key()[:16],
        )
        return jsonify(
            {
                "ok": True,
                "loggedIn": True,
                "username": sess["username"],
                "userId": sess["user_id"],
                "avatar": sess.get("avatar"),
                "sync": sync_state,
            }
        )

    @app.post("/api/anilist/auth/login")
    def anilist_auth_login():
        """Register an existing access token for this frontend client."""
        body = json_object()
        token = (body.get("accessToken") or body.get("access_token") or "").strip()
        if not token:
            return jsonify({"ok": False, "error": "accessToken required"}), 400
        viewer = _login_viewer(token)
        if not viewer:
            return jsonify({"ok": False, "error": "invalid_token"}), 401
        opts = viewer.get("mediaListOptions") or {}
        sess = {
            "access_token": token,
            "user_id": int(viewer["id"]),
            "username": str(viewer["name"]),
            "avatar": ((viewer.get("avatar") or {}).get("medium")),
            "score_format": (opts.get("scoreFormat") if isinstance(opts, dict) else None)
            or "POINT_100",
            "saved_at": time.time(),
        }
        sync_state = _store_login(sess)
        return jsonify(
            {
                "ok": True,
                "loggedIn": True,
                "username": sess["username"],
                "userId": sess["user_id"],
                "avatar": sess.get("avatar"),
                "sync": sync_state,
            }
        )

    @app.post("/api/anilist/auth/logout")
    def anilist_auth_logout():
        sessions.remove_browser(_client_key())
        return jsonify({"ok": True, "loggedIn": False})

    @app.post("/api/anilist/sync")
    def anilist_sync_switch():
        """Switch this account's progress updates; a remote "on" holds it for this tab."""
        sess = _get_session()
        if not sess:
            return jsonify({"ok": False, "error": "not_logged_in"}), 401
        enabled = json_object().get("enabled")
        if not isinstance(enabled, bool):
            return jsonify({"ok": False, "error": "enabled boolean required"}), 400
        user_id = sess["user_id"]
        tab = _tab_id()
        if is_local_request() or not enabled:
            sessions.set_enabled(user_id, enabled)
        elif not tab:
            return jsonify({"ok": False, "error": "tab_id_required"}), 400
        else:
            sessions.hold(user_id, _client_key(), tab)
        return jsonify({"ok": True, "sync": sessions.sync_state(user_id, tab_id=tab)})

    @app.post("/api/anilist/sync/release")
    def anilist_sync_release():
        """Tab close beacon: ``sendBeacon`` cannot set headers, so the IDs come as query parameters."""
        browser = (request.args.get("client_id") or "").strip()
        tab = (request.args.get("tab_id") or "").strip()
        if browser and tab:
            sessions.release(browser, tab, local=is_local_request())
        return jsonify({"ok": True})

    @app.get("/api/anilist/accounts")
    def anilist_accounts():
        if not is_local_request():
            return _host_only()
        return jsonify(
            {
                "ok": True,
                "accounts": sessions.accounts_overview(current_browser=_client_key()),
            }
        )

    @app.post("/api/anilist/accounts/<int:user_id>/sync")
    def anilist_account_sync(user_id: int):
        if not is_local_request():
            return _host_only()
        enabled = json_object().get("enabled")
        if not isinstance(enabled, bool):
            return jsonify({"ok": False, "error": "enabled boolean required"}), 400
        if not sessions.browsers_of(user_id):
            return _unknown_account()
        sessions.set_enabled(user_id, enabled)
        return jsonify({"ok": True, "sync": sessions.sync_state(user_id)})

    @app.post("/api/anilist/accounts/<int:user_id>/remove")
    def anilist_account_remove(user_id: int):
        if not is_local_request():
            return _host_only()
        if not sessions.remove_account(user_id, "removed"):
            return _unknown_account()
        return jsonify({"ok": True})

    @app.get("/api/anilist/toasts")
    def anilist_toasts():
        return jsonify({"ok": True, "toasts": drain_toasts(_client_key())})

    @app.get("/api/anilist/match")
    def anilist_match():
        title = (request.args.get("title") or "").strip()
        if not title:
            return jsonify({"ok": False, "matched": False}), 400
        resolved = anilist_resolve._resolve(title)
        mid = resolved.get("id")
        rate_limited = bool(
            resolved.get("rateLimited")
            or resolved.get("mode") in ("rate_limited", "unavailable")
        )
        return jsonify(
            {
                "ok": True,
                "matched": isinstance(mid, int),
                "id": mid if isinstance(mid, int) else None,
                "title": resolved.get("title"),
                "mode": resolved.get("mode"),
                "url": resolved.get("url"),
                "coverImage": resolved.get("coverImage"),
                "rateLimited": rate_limited,
                "rateLimitedFor": resolved.get("rateLimitedFor")
                or (
                    round(anilist_resolve.rate_limited_remaining(), 1)
                    if rate_limited
                    else 0
                ),
            }
        )

    @app.post("/api/anilist/match_batch")
    def anilist_match_batch():
        """Resolve many titles in as few GraphQL calls as possible."""
        body = json_object()
        titles = body.get("titles") or []
        if not isinstance(titles, list):
            return jsonify({"ok": False, "error": "titles must be a list"}), 400
        cleaned = [t.strip() for t in titles if isinstance(t, str) and t.strip()]
        if len(cleaned) > MATCH_BATCH_MAX:
            return jsonify({"ok": False, "error": f"at most {MATCH_BATCH_MAX} titles"}), 400
        resolved_map = anilist_resolve.resolve_many(cleaned)
        out: dict[str, Any] = {}
        retry_after: float | None = None
        for title, resolved in resolved_map.items():
            out[title] = match_result(resolved)
            if out[title]["rateLimited"]:
                wait = max(1.0, float(resolved.get("rateLimitedFor") or 0))
                retry_after = max(retry_after or 0.0, wait)
        return jsonify(
            {
                "ok": True,
                "results": out,
                # Seconds after which deferred titles are worth asking for again
                "retryAfter": retry_after,
                "rateLimited": anilist_resolve.is_rate_limited(),
                "rateLimitedFor": round(anilist_resolve.rate_limited_remaining(), 1),
            }
        )




    @app.post("/api/anilist/list_status")
    def anilist_list_status():
        """Batch MediaList progress/status for media ids (logged-in client only)."""
        sess = _get_session()
        if not sess:
            return jsonify({"ok": False, "error": "not_logged_in"}), 401
        body = json_object()
        raw_ids = body.get("mediaIds") or body.get("ids") or []
        raw_items = body.get("items") or []
        # Optional episodes keyed by mediaId (string) for relation redirects
        ep_map_in = body.get("episodes") or {}
        if not isinstance(ep_map_in, dict):
            ep_map_in = {}
        if not isinstance(raw_ids, list):
            raw_ids = []
        ids: list[int] = []
        seen: set[int] = set()
        ep_by_mid: dict[int, int] = {}
        for x in raw_ids:
            try:
                mid = int(x)
            except (TypeError, ValueError):
                continue
            if mid < 1 or mid in seen:
                continue
            seen.add(mid)
            ids.append(mid)
            if len(ids) >= LIST_STATUS_MAX_IDS:
                break
        if isinstance(raw_items, list):
            for it in raw_items:
                if not isinstance(it, dict):
                    continue
                try:
                    mid = int(it.get("mediaId"))
                except (TypeError, ValueError):
                    continue
                if mid < 1:
                    continue
                if mid not in seen:
                    if len(ids) >= LIST_STATUS_MAX_IDS:
                        continue
                    seen.add(mid)
                    ids.append(mid)
                try:
                    ep = int(it.get("episode"))
                    if ep >= 1:
                        ep_by_mid[mid] = ep
                except (TypeError, ValueError):
                    pass
        for k, v in ep_map_in.items():
            try:
                mid = int(k)
                ep = int(v)
            except (TypeError, ValueError):
                continue
            if mid >= 1 and ep >= 1:
                ep_by_mid[mid] = ep
        if not ids:
            return jsonify({"ok": False, "error": "mediaIds must be a list"}), 400
        # Apply anime-relations redirects before list lookup.
        # Track per (mediaId, episode) so continuous numbering (Teekyuu 79 → S7 E7)
        # does not collapse when several eps share the same matched id.
        redirect_map: dict[int, int] = {}  # original mid → dest mid (last wins)
        pair_redirects: dict[str, dict[str, int]] = {}  # "mid:ep" → {mediaId, episode}
        resolved_ids: list[int] = []
        seen_r: set[int] = set()
        for mid in ids:
            ep = ep_by_mid.get(mid)
            if ep:
                try:
                    new_id, new_ep = anime_relations.redirect(mid, ep)
                except Exception:
                    new_id, new_ep = mid, ep
                pair_redirects["%s:%s" % (mid, ep)] = {
                    "mediaId": int(new_id),
                    "episode": int(new_ep),
                }
            else:
                new_id = mid
            redirect_map[mid] = new_id
            if new_id not in seen_r:
                seen_r.add(new_id)
                resolved_ids.append(new_id)
        # Also resolve pairs from raw items that share a mid with different eps
        if isinstance(raw_items, list):
            for it in raw_items:
                if not isinstance(it, dict):
                    continue
                try:
                    mid = int(it.get("mediaId"))
                    ep = int(it.get("episode"))
                except (TypeError, ValueError):
                    continue
                if mid < 1 or ep < 1:
                    continue
                key = "%s:%s" % (mid, ep)
                if key in pair_redirects:
                    continue
                try:
                    new_id, new_ep = anime_relations.redirect(mid, ep)
                except Exception:
                    new_id, new_ep = mid, ep
                pair_redirects[key] = {
                    "mediaId": int(new_id),
                    "episode": int(new_ep),
                }
                if new_id not in seen_r:
                    seen_r.add(new_id)
                    resolved_ids.append(new_id)
        ids = resolved_ids
        try:
            user_id = int(sess["user_id"])
        except (KeyError, TypeError, ValueError):
            return jsonify({"ok": False, "error": "bad_session"}), 401
        token = str(sess.get("access_token") or "")
        if not token:
            return jsonify({"ok": False, "error": "not_logged_in"}), 401
        bypass = bool(body.get("bypassCache") or body.get("fresh"))
        status_map = fetch_list_status_batch(user_id, token, ids, fresh=bypass)
        retry_after = None
        if status_map is None:
            status_map = {}
            retry_after = round(
                max(5.0, anilist_resolve.rate_limited_remaining(), anilist_resolve.next_turn_in()),
                1,
            )
        # Key results by the caller's original mediaId (pre-relation)
        results: dict[str, Any] = {}
        for orig, dest in redirect_map.items():
            row = status_map.get(dest)
            if row is None:
                continue
            out_row = dict(row)
            if dest != orig:
                out_row["redirectedTo"] = dest
                out_row["redirectedFrom"] = orig
            results[str(orig)] = out_row
        for k, v in status_map.items():
            results.setdefault(str(k), v)
        # Per-episode relation map for continuous numbering (Teekyuu 79 → E7)
        redirects_out: dict[str, Any] = {}
        for key, pr in pair_redirects.items():
            dest = int(pr["mediaId"])
            row = status_map.get(dest) or {}
            cover = row.get("coverImage") or _cover_for_media_id(dest, None)
            redirects_out[key] = {
                "mediaId": dest,
                "episode": int(pr["episode"]),
                "inList": row.get("inList"),
                "progress": row.get("progress"),
                "status": row.get("status"),
                "episodes": row.get("episodes"),
                "coverImage": cover,
            }
        return jsonify(
            {
                "ok": True,
                "results": results,
                "redirects": redirects_out,
                "rateLimited": anilist_resolve.is_rate_limited(),
                "rateLimitedFor": round(anilist_resolve.rate_limited_remaining(), 1),
                "retryAfter": retry_after,
            }
        )

    @app.post("/api/anilist/cache/flush")
    def anilist_cache_flush():
        """Clear this user's list cache and all title misses, redownload their lists into the catalog."""
        sess = _get_session()
        if not sess:
            return jsonify({"ok": False, "error": "not_logged_in"}), 401
        try:
            user_id = int(sess["user_id"])
        except (KeyError, TypeError, ValueError):
            return jsonify({"ok": False, "error": "bad_session"}), 401
        token = str(sess.get("access_token") or "")
        n_list = 0
        with _list_lock:
            for key in list(_list_cache.keys()):
                if key[0] == user_id:
                    _list_cache.pop(key, None)
                    n_list += 1
        n_rep = _forget_reported_of(user_id)

        n_misses = anilist_resolve.forget_misses()

        try:
            anime_relations.ensure_loaded(force=True)
        except Exception as e:
            logger.warning("anime-relations refresh on flush failed: %s", e)

        ingest = {"entries": 0, "media": 0}
        if token:
            def _gql(query, variables, token=None):
                return _graphql(query, variables, token=token)

            try:
                ingest = anilist_catalog.ingest_user_lists(user_id, token, _gql)
                # Warm MediaList cache from fresh list rows
                rows = ingest.pop("list_rows", {}) or {}
                with _list_lock:
                    for mid, row in rows.items():
                        _list_cache[(user_id, int(mid))] = (
                            time.monotonic() + _LIST_TTL,
                            row,
                        )
                # A failed fetch also yields no rows; seeding them would mark
                # every show as not on the list.
                if ingest.get("ok"):
                    user_lists.seed(user_id, rows)
            except TokenRejected:
                raise
            except Exception as e:
                logger.warning("AniList list ingest on flush failed: %s", e)

        stats = anilist_catalog.catalog_stats()
        logger.info(
            "AniList cache flush user=%s cleared_list=%s reported=%s misses=%s ingest_entries=%s catalog=%s",
            sess.get("username"),
            n_list,
            n_rep,
            n_misses,
            ingest.get("entries"),
            stats,
        )
        return jsonify(
            {
                "ok": True,
                "clearedListEntries": n_list,
                "clearedReported": n_rep,
                "clearedMisses": n_misses,
                "ingestedEntries": ingest.get("entries", 0),
                "ingestedMedia": ingest.get("media", 0),
                "catalogMedia": stats.get("media", 0),
                "catalogTitleMap": stats.get("titleMap", 0),
            }
        )

    @app.post("/api/anilist/score")
    def anilist_score():
        """Set MediaList score (UI 1–10; mutation uses account scoreFormat scale)."""
        sess = _get_session()
        if not sess:
            return jsonify({"ok": False, "error": "not_logged_in"}), 401
        body = json_object()
        try:
            media_id = int(body.get("mediaId"))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "bad_mediaId"}), 400
        try:
            score_in = float(body.get("score"))
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "bad_score"}), 400
        if score_in < 0 or score_in > 100:
            return jsonify({"ok": False, "error": "score out of range"}), 400
        # Prefer format from body (frontend may pass it); else session
        score_format = (
            (body.get("scoreFormat") or body.get("score_format") or sess.get("score_format") or "POINT_100")
        )
        score = _ui_score_to_api(score_in, str(score_format))
        token = str(sess.get("access_token") or "")
        logger.info(
            "AniList score save media=%s ui=%s format=%s api=%s user=%s",
            media_id,
            score_in,
            score_format,
            score,
            sess.get("username"),
        )
        data = _graphql(SAVE_SCORE, {"mediaId": media_id, "score": score}, token=token)
        if not data or not data.get("SaveMediaListEntry"):
            return jsonify({"ok": False, "error": "update_failed"}), 502
        saved = data["SaveMediaListEntry"]
        confirmed = None
        if isinstance(saved, dict) and saved.get("score") is not None:
            try:
                confirmed = float(saved["score"])
            except (TypeError, ValueError):
                confirmed = None
        if confirmed is not None and abs(confirmed - score) > 0.05:
            logger.warning(
                "AniList score mismatch media=%s ui=%s sent=%s got=%s format=%s "
                "(got_as_ui≈%s)",
                media_id,
                score_in,
                score,
                confirmed,
                score_format,
                _api_score_to_ui(confirmed, str(score_format)),
            )
        try:
            _store_saved_entry(int(sess["user_id"]), media_id, saved)
        except (KeyError, TypeError, ValueError):
            pass
        return jsonify(
            {
                "ok": True,
                "mediaId": media_id,
                "score": score,
                "scoreUi": score_in,
                "scoreFormat": score_format,
                "scoreConfirmed": confirmed,
                "scoreConfirmedUi": (
                    _api_score_to_ui(confirmed, str(score_format))
                    if confirmed is not None
                    else None
                ),
                "status": saved.get("status") if isinstance(saved, dict) else None,
            }
        )

    @app.post("/api/anilist/mark_watched")
    def anilist_mark_watched():
        """Set a list entry's progress to an episode, adding the show when missing.

        Unlike the watch tracker, this ignores the sync switch and `anilistSync`:
        it is an explicit action of a browser logged in on its own.
        """
        sess = _get_session()
        if not sess:
            return jsonify({"ok": False, "error": "not_logged_in"}), 401
        body = json_object()
        media_id = _positive_int(body.get("mediaId"))
        if media_id is None:
            return jsonify({"ok": False, "error": "bad_mediaId"}), 400
        episode = _positive_int(body.get("episode"))
        if episode is None:
            return jsonify({"ok": False, "error": "bad_episode"}), 400
        choice = body.get("choice")
        if choice is not None and choice not in list_update.CHOICES:
            return jsonify({"ok": False, "error": "bad_choice"}), 400

        user_id = int(sess["user_id"])
        token = str(sess["access_token"])
        try:
            entry = get_user_media_list(user_id, media_id, token, bypass_cache=True)
        except ListFetchError:
            return jsonify(
                {
                    "ok": False,
                    "error": "list_unavailable",
                    "rateLimited": anilist_resolve.is_rate_limited(),
                }
            ), 503
        total = _episodes_of(media_id, entry)

        asks = list_update.needs_choice(entry, episode, total=total)
        if not list_update.choice_accepted(entry, episode, choice, total=total):
            progress = (entry or {}).get("progress")
            return jsonify(
                {
                    "ok": False,
                    "error": "choice_required",
                    "progress": progress if isinstance(progress, int) else 0,
                    "status": (entry or {}).get("status"),
                    "choices": list_update.choices_for(entry) if asks else [],
                }
            ), 409

        try:
            writes = list_update.plan_list_writes(
                entry, episode, total=total, today=_today(), choice=choice
            )
        except list_update.EpisodeBeyondTotal:
            return jsonify({"ok": False, "error": "episode_beyond_total", "total": total}), 400

        # Each write is cached as soon as it succeeded, so a rewatch whose
        # second write failed shows its first one, and a retry only sends the second.
        for write in writes:
            data = _graphql(SAVE_PROGRESS, {"mediaId": media_id, **write}, token=token)
            if not data or not data.get("SaveMediaListEntry"):
                return _save_failed_answer()
            saved = data["SaveMediaListEntry"]
            _store_saved_entry(user_id, media_id, saved)
        plan = writes[-1]

        saved_entry = saved if isinstance(saved, dict) else None
        media = (saved_entry or {}).get("media")
        toast = _progress_toast(
            media_id,
            episode,
            plan["status"],
            media if isinstance(media, dict) else None,
            already_scored=_has_score(entry) or _has_score(saved_entry),
        )
        # The acting browser shows the toast from this answer.
        browser = _client_key()
        for other in sessions.browsers_of(user_id):
            if other != browser:
                _push_toast(other, toast)
        logger.info(
            "AniList manual progress %r ep %s media=%s status=%s client=%s user=%s",
            toast["title"],
            episode,
            media_id,
            plan["status"],
            browser[:12],
            sess.get("username"),
        )
        _room_log_progress(sess, toast)
        return jsonify({"ok": True, "updated": True, "toast": toast, **toast})

    start_watch_tracker()

"""
AniList logins per browser and the per-account switch for progress updates.

A *browser* (``X-Client-Id``) stores one AniList access token. Whether the
watch tracker updates an AniList account is decided per account, shared by all
browsers logged into it:

- A *hold* is a tab (``tab_id -> browser_id``) keeping its account on. Holds
  live in memory only, so a backend restart drops them.
- ``forced`` is a persisted per-account flag.
- An account is enabled while it is ``forced`` or has at least one hold.
- "On" from a remote (LAN) tab adds that tab's hold; "on" from the host UI sets
  ``forced``. "Off" from anywhere clears ``forced`` and every hold.
- A login from the host UI sets ``forced``; the route adds the hold of a remote
  login.
- A *release* (tab close) removes that tab's holds. When it removed one and came
  from a remote tab, it also clears ``forced``, unless the account is a *host
  account* (one of its browsers logged in over loopback). A release from the
  host UI changes nothing.
- Every "off" (``set_enabled(False)``) advances a persisted counter, ``epoch``,
  and stamps the account with it as ``off_epoch``. A tab that remembers holding
  re-adds its hold after a reload or a restart only while the ``off_epoch`` it
  saw is unchanged, so an explicit "off" is never undone. New accounts start at
  the current ``epoch``; removing an account or dropping a token advances it
  too, so no remembered ``off_epoch`` matches an account logged in again later.
- Browsers are logged out without asking them when the host removes their
  account (``remove_account``), when AniList rejects their token
  (``drop_token``, reason ``revoked``), and when the ``exp`` claim of their
  token has passed (reason ``expired``, checked on every load). Each of them
  that has a ``device`` label gets a *notice* ``{reason, username}``, with
  ``reason`` one of ``removed``, ``revoked`` and ``expired``, until that
  browser logs in or out.

Session file version 2 (``anilist_sessions.json``)::

    {"version": 2, "epoch": int,
     "browsers": {browser_id: {access_token, user_id, username, avatar,
                               score_format, saved_at, local, device}},
     "accounts": {"<user_id>": {"forced": bool, "off_epoch": int}},
     "notices": {browser_id: {reason, username, at}}}
"""

from __future__ import annotations

import base64
import contextlib
import copy
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from konkikai import paths
from konkikai.anilist.scores import normalize_format
from konkikai.web import events

_lock = threading.Lock()
# user_id -> tab_id -> browser_id
_holds: dict[int, dict[str, str]] = {}
_rev = 0
# ((path, st_ino, st_mtime_ns, st_size), data) of the last parsed session file.
# `_save` renames a new file over it, which changes the inode;
# edits in place by other programs change the mtime or size,
# except for a same-size edit within one filesystem timestamp tick of a previous
# parse, which is not seen until the file changes again.
_parsed: tuple[tuple[Path, int, int, int], dict[str, Any]] | None = None

UNKNOWN_DEVICE = "unknown client"


def _sessions_path() -> Path:
    d = paths.data_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / "anilist_sessions.json"


def _empty() -> dict[str, Any]:
    return {"version": 2, "epoch": 0, "browsers": {}, "accounts": {}, "notices": {}}


def _load() -> dict[str, Any]:
    """A private copy of the store, parsed once per change of the file.

    The file is stat'ed before it is read, so that data read after a concurrent
    replace is stored under the older key and parsed again on the next load.
    """
    global _parsed
    path = _sessions_path()
    # A failed stat or read (EMFILE, EACCES, EIO) is not cached:
    # caching it would hand out an empty store that the next `_save` persists.
    try:
        st = path.stat()
        key = (path, st.st_ino, st.st_mtime_ns, st.st_size)
        cached = _parsed
        if cached is None or cached[0] != key:
            cached = (key, _parse(path))
            _parsed = cached
    except OSError:
        return _empty()
    return copy.deepcopy(cached[1])


def _parse(path: Path) -> dict[str, Any]:
    """The normalized store; an `OSError` of the read propagates, as it must not be cached."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError, json.JSONDecodeError, TypeError:
        return _empty()
    if not isinstance(raw, dict):
        return _empty()
    if raw.get("version") == 2:
        return _from_version_2(raw)
    return _empty()


def _from_version_2(raw: dict[str, Any]) -> dict[str, Any]:
    data = _empty()
    epoch = raw.get("epoch")
    data["epoch"] = epoch if isinstance(epoch, int) else 0
    for key in ("browsers", "accounts", "notices"):
        section = raw.get(key)
        if isinstance(section, dict):
            data[key] = {str(k): v for k, v in section.items() if isinstance(v, dict)}
    return data


def _load_locked() -> dict[str, Any]:
    """Load the store, logging out the browsers whose token has expired."""
    data = _load()
    if _prune_expired_locked(data):
        _save(data)
        _changed()
    return data


def _token_expired(token: str) -> bool:
    """Whether the ``exp`` claim of an AniList JWT has passed; unknown means no."""
    try:
        segment = token.split(".")[1]
        payload = json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
    except IndexError, ValueError:
        return False
    exp = payload.get("exp") if isinstance(payload, dict) else None
    if isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return False
    return exp <= time.time()


def _prune_expired_locked(data: dict[str, Any]) -> bool:
    expired = [
        bid
        for bid, entry in data["browsers"].items()
        if _token_expired(str(entry.get("access_token") or ""))
    ]
    if not expired:
        return False
    _drop_browsers_locked(data, expired, "expired")
    return True


def _save(data: dict[str, Any]) -> None:
    # Atomic and private from the start: the file holds access tokens, and a
    # torn write would make `_load` drop every login.
    global _parsed
    path = _sessions_path()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        Path(tmp).replace(path)
        _parsed = None
    except BaseException:
        with contextlib.suppress(OSError):
            Path(tmp).unlink()
        raise


def _changed() -> None:
    global _rev
    _rev += 1
    events.get_hub().notify("anilist")


def _ensure_account_locked(data: dict[str, Any], user_id: Any) -> dict[str, Any] | None:
    if not isinstance(user_id, int):
        return None
    return data["accounts"].setdefault(str(user_id), {"forced": False, "off_epoch": data["epoch"]})


def _bump_off_epoch_locked(data: dict[str, Any], user_id: int) -> None:
    data["epoch"] += 1
    account = data["accounts"].get(str(user_id))
    if account is not None:
        account["off_epoch"] = data["epoch"]


def _browsers_of_locked(data: dict[str, Any], user_id: int) -> list[str]:
    return [bid for bid, entry in data["browsers"].items() if entry.get("user_id") == user_id]


def _is_host_account_locked(data: dict[str, Any], user_id: int) -> bool:
    return any(data["browsers"][bid].get("local") for bid in _browsers_of_locked(data, user_id))


def _drop_browser_holds_locked(browser_id: str) -> None:
    for user_id, tabs in list(_holds.items()):
        for tab_id in [t for t, b in tabs.items() if b == browser_id]:
            del tabs[tab_id]
        if not tabs:
            del _holds[user_id]


def _forget_account_if_empty_locked(data: dict[str, Any], user_id: Any) -> None:
    if not isinstance(user_id, int) or _browsers_of_locked(data, user_id):
        return
    data["accounts"].pop(str(user_id), None)
    _holds.pop(user_id, None)


def _drop_browsers_locked(data: dict[str, Any], browser_ids: list[str], reason: str) -> None:
    """Log browsers out, leaving each with a ``device`` a notice of ``reason``."""
    # Advance the global epoch so that no remembered off_epoch of a tab
    # matches the state of an account logged in again later.
    data["epoch"] += 1
    now = time.time()
    for browser_id in browser_ids:
        entry = data["browsers"].pop(browser_id)
        _drop_browser_holds_locked(browser_id)
        if entry.get("device"):
            data["notices"][browser_id] = {
                "reason": reason,
                "username": entry.get("username"),
                "at": now,
            }
        _forget_account_if_empty_locked(data, entry.get("user_id"))


def _device_label(entry: dict[str, Any]) -> str:
    return entry.get("device") or UNKNOWN_DEVICE


def revision() -> int:
    return _rev


def get_browser(browser_id: str) -> dict[str, Any] | None:
    with _lock:
        entry = _load_locked()["browsers"].get(browser_id)
    return dict(entry) if entry is not None else None


def adopt_local_browser(browser_id: str) -> dict[str, Any] | None:
    """Rebind the newest host (``local``) login onto ``browser_id``.

    The desktop Chromium window uses a random loopback port each launch, so
    origin-scoped ``localStorage`` client ids change every restart. Session
    tokens live in ``anilist_sessions.json`` keyed by that id — without a
    rebind the host would have to log in again every time.
    """
    if not browser_id:
        return None
    with _lock:
        data = _load_locked()
        current = data["browsers"].get(browser_id)
        if current is not None:
            return dict(current)
        local_entries = [
            (bid, e)
            for bid, e in data["browsers"].items()
            if e.get("local") and e.get("access_token")
        ]
        if not local_entries:
            return None
        old_id, entry = max(
            local_entries,
            key=lambda item: float(item[1].get("saved_at") or 0),
        )
        if old_id == browser_id:
            return dict(entry)
        data["browsers"].pop(old_id, None)
        data["browsers"][browser_id] = dict(entry)
        notice = data["notices"].pop(old_id, None)
        if notice is not None:
            data["notices"][browser_id] = notice
        for tabs in _holds.values():
            for tab_id, bid in list(tabs.items()):
                if bid == old_id:
                    tabs[tab_id] = browser_id
        _save(data)
        _changed()
        return dict(entry)


def set_browser(browser_id: str, entry: dict[str, Any]) -> None:
    """Log ``browser_id`` in; a host (``local``) login switches its account on.

    A new host login for an AniList user replaces any older host browser for
    that same user, so a new Chromium client-id cannot leave a ghost host
    row that still lists the account after this device has to log in again.
    """
    with _lock:
        data = _load_locked()
        previous = data["browsers"].get(browser_id)
        user_id = entry.get("user_id")
        if previous is not None and previous.get("user_id") != user_id:
            _drop_browser_holds_locked(browser_id)
            del data["browsers"][browser_id]
            _forget_account_if_empty_locked(data, previous.get("user_id"))
        data["browsers"][browser_id] = dict(entry)
        data["notices"].pop(browser_id, None)
        account = _ensure_account_locked(data, user_id)
        if account is not None and entry.get("local"):
            account["forced"] = True
            # Drop superseded host identities for this AniList user only.
            for bid, e in list(data["browsers"].items()):
                if bid != browser_id and e.get("user_id") == user_id and e.get("local"):
                    data["browsers"].pop(bid, None)
                    _drop_browser_holds_locked(bid)
        _save(data)
        _changed()


def update_browser(browser_id: str, **fields: Any) -> None:
    with _lock:
        data = _load_locked()
        entry = data["browsers"].get(browser_id)
        if entry is None or all(entry.get(k) == v for k, v in fields.items()):
            return
        entry.update(fields)
        _save(data)
        _changed()


def set_score_format(user_id: int, score_format: str) -> None:
    """Store the account's AniList score format for all of its browsers."""
    with _lock:
        data = _load_locked()
        entries = [data["browsers"][b] for b in _browsers_of_locked(data, user_id)]
        if all(entry.get("score_format") == score_format for entry in entries):
            return
        for entry in entries:
            entry["score_format"] = score_format
        _save(data)
        _changed()


def score_format_of(user_id: int) -> str:
    """The account's score format as last stored; `POINT_100` when it is unknown."""
    with _lock:
        data = _load_locked()
        formats = [
            data["browsers"][b].get("score_format") for b in _browsers_of_locked(data, user_id)
        ]
    return normalize_format(next(filter(None, formats), None))


def remove_browser(browser_id: str) -> None:
    """Log ``browser_id`` out, dropping its holds and its notice."""
    with _lock:
        data = _load_locked()
        entry = data["browsers"].pop(browser_id, None)
        had_notice = data["notices"].pop(browser_id, None) is not None
        if entry is None and not had_notice:
            return
        _drop_browser_holds_locked(browser_id)
        if entry is not None:
            _forget_account_if_empty_locked(data, entry.get("user_id"))
        _save(data)
        _changed()


def browsers_of(user_id: int) -> list[str]:
    with _lock:
        return _browsers_of_locked(_load_locked(), user_id)


def is_host_account(user_id: int) -> bool:
    with _lock:
        return _is_host_account_locked(_load_locked(), user_id)


def hold(user_id: int, browser_id: str, tab_id: str) -> None:
    with _lock:
        tabs = _holds.setdefault(user_id, {})
        if tabs.get(tab_id) == browser_id:
            return
        tabs[tab_id] = browser_id
        _changed()


def release(browser_id: str, tab_id: str, *, local: bool) -> None:
    """Drop the holds of a closed tab; a remote close also clears ``forced``."""
    if local:
        return
    with _lock:
        released = [user_id for user_id, tabs in _holds.items() if tabs.get(tab_id) == browser_id]
        if not released:
            return
        for user_id in released:
            del _holds[user_id][tab_id]
            if not _holds[user_id]:
                del _holds[user_id]
        data = _load_locked()
        unforced = False
        for user_id in released:
            account = data["accounts"].get(str(user_id))
            if account and account.get("forced") and not _is_host_account_locked(data, user_id):
                account["forced"] = False
                unforced = True
        if unforced:
            _save(data)
        _changed()


def set_enabled(user_id: int, enabled: bool) -> None:
    with _lock:
        data = _load_locked()
        account = data["accounts"].get(str(user_id))
        if account is None:
            return
        if enabled:
            if account.get("forced"):
                return
            account["forced"] = True
        else:
            account["forced"] = False
            _holds.pop(user_id, None)
            _bump_off_epoch_locked(data, user_id)
        _save(data)
        _changed()


def sync_state(user_id: int, *, tab_id: str | None = None) -> dict[str, Any]:
    with _lock:
        data = _load_locked()
        account = data["accounts"].get(str(user_id)) or {}
        tabs = _holds.get(user_id, {})
        forced = bool(account.get("forced"))
        holders = {
            _device_label(data["browsers"][bid]) for bid in tabs.values() if bid in data["browsers"]
        }
        return {
            "enabled": forced or bool(tabs),
            "forced": forced,
            "heldHere": tab_id is not None and tab_id in tabs,
            "offEpoch": account.get("off_epoch", 0),
            "holders": sorted(holders),
        }


def enabled_accounts() -> list[int]:
    with _lock:
        accounts = _load_locked()["accounts"]
        return sorted(
            int(uid)
            for uid, account in accounts.items()
            if account.get("forced") or _holds.get(int(uid))
        )


def pick_browser(user_id: int) -> str | None:
    """The browser whose token updates ``user_id``: loopback first, then the newest login."""
    with _lock:
        browsers = _load_locked()["browsers"]
        candidates = [bid for bid, e in browsers.items() if e.get("user_id") == user_id]
        if not candidates:
            return None
        return max(
            candidates,
            key=lambda bid: (bool(browsers[bid].get("local")), browsers[bid].get("saved_at") or 0),
        )


def remove_account(user_id: int, reason: str) -> bool:
    """Log every browser of ``user_id`` out, leaving each a notice of ``reason``."""
    with _lock:
        data = _load_locked()
        browser_ids = _browsers_of_locked(data, user_id)
        if not browser_ids and str(user_id) not in data["accounts"]:
            return False
        _drop_browsers_locked(data, browser_ids, reason)
        data["accounts"].pop(str(user_id), None)
        _holds.pop(user_id, None)
        _save(data)
        _changed()
        return True


def drop_token(token: str, reason: str) -> list[str]:
    """Log out every browser using ``token``, leaving each a notice of ``reason``."""
    with _lock:
        data = _load_locked()
        browser_ids = [
            bid for bid, entry in data["browsers"].items() if entry.get("access_token") == token
        ]
        if not browser_ids:
            return []
        _drop_browsers_locked(data, browser_ids, reason)
        _save(data)
        _changed()
        return browser_ids


def notice(browser_id: str) -> dict[str, Any] | None:
    with _lock:
        entry = _load_locked()["notices"].get(browser_id)
    if entry is None:
        return None
    return {"reason": entry.get("reason"), "username": entry.get("username")}


def accounts_overview(current_browser: str | None = None) -> list[dict[str, Any]]:
    """Connected accounts with their devices, for the host UI.

    ``current_browser`` is this host page's ``X-Client-Id``. Each account gets
    ``here`` when that id still holds a token, so the UI can tell a host
    account that this page must log in again from one that is only on remotes.
    """
    with _lock:
        data = _load_locked()
        by_user: dict[int, list[str]] = {}
        for bid, entry in data["browsers"].items():
            if isinstance(entry.get("user_id"), int):
                by_user.setdefault(entry["user_id"], []).append(bid)
        overview = []
        for user_id, browser_ids in by_user.items():
            tabs = _holds.get(user_id, {})
            holding = set(tabs.values())
            forced = bool(data["accounts"].get(str(user_id), {}).get("forced"))
            first = data["browsers"][browser_ids[0]]
            here = bool(current_browser and current_browser in browser_ids)
            overview.append(
                {
                    "userId": user_id,
                    "username": first.get("username"),
                    "avatar": first.get("avatar"),
                    "host": _is_host_account_locked(data, user_id),
                    "enabled": forced or bool(tabs),
                    "forced": forced,
                    "here": here,
                    "devices": [
                        {
                            "label": _device_label(data["browsers"][bid]),
                            "local": bool(data["browsers"][bid].get("local")),
                            "holding": bid in holding,
                            "here": bool(current_browser and bid == current_browser),
                        }
                        for bid in browser_ids
                    ],
                }
            )
        overview.sort(key=lambda a: str(a["username"] or "").casefold())
        return overview

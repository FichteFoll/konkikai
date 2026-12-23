"""
Catalog search + SFTP browse/download for konkikai.

Search never walks the remote tree: it runs the configured ``searchScript``.

Interactive browse lists one SFTP directory at a time (user navigation only).
Folder listings are cached for ``LIST_CACHE_TTL_S`` per server and folder;
``GET /api/ftp/list?refresh=1`` discards the whole cache before listing.

Downloads run curl and report their progress (the local file size) every ``PROGRESS_INTERVAL_S``.
The queue is one ordered priority list of pending downloads:
the first ``downloads.max_concurrent`` entries that are not paused run.
Clients can pause, resume and move entries;
a running download pushed out of that range is displaced:
curl stops, the partial file is kept, and it continues once it is back in range.
A queued download gets its remote size looked up in the background.
A partial file is marked by a hidden ``.<name>.incomplete`` file next to it
that holds the remote path (empty for markers of older versions).
Playing a partial file from the download directory resumes its download at the top of the queue,
and ``POST /api/ftp/partial/resume`` resumes one by name.
At startup, the partial files in the download directory are listed as paused downloads.
Download failures and playback resumes are announced through the notification log
(``konkikai.web.notifications``).
The download list is pushed to every tab as the ``downloads`` event topic
and readable via ``GET /api/ftp/downloads``.

Env:
  FTP_TIMEOUT          seconds; curl --max-time for downloads (default 0, unlimited)
"""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request

from konkikai import winproc
from konkikai.media import library
from konkikai.media.sftp import connection, settings
from konkikai.web import events, notifications
from konkikai.web.request_body import json_object

logger = logging.getLogger(__name__)


# normalized remote path -> {status, name, local_path, bytes, total, error?};
# entries are mutated in place; only `start_download` replaces one with a new dict
# (displaced, paused and resumed entries keep theirs).
_downloads: dict[str, dict[str, Any]] = {}
_downloads_lock = threading.Lock()
# Notified whenever a worker frees its slot.
_downloads_cond = threading.Condition(_downloads_lock)
# Pending (queued, downloading, paused) remote paths in priority order.
_order: list[str] = []
_download_active = 0
PROGRESS_INTERVAL_S = 1.0
# How long a download watches for its first bytes to invalidate the media index mid-download;
# without them by then, the index is invalidated once the download is done.
FIRST_DATA_WAIT_S = 120.0
# A "watching next" batch queues many lookups at once.
_size_lookup_slots = threading.BoundedSemaphore(2)
_PENDING_STATUSES = ("queued", "downloading", "paused")
_FINISHED_STATUSES = ("done", "error", "aborted")
# Status of a stopped download that keeps its place in `_order`, by stop reason.
_STOPPED_STATUSES = {"displace": "queued", "pause": "paused"}
# A stronger reason replaces a weaker one, so an abort after a displacement still deletes the partial.
_STOP_REASON_RANKS = {"displace": 0, "pause": 1, "shutdown": 2, "abort": 3}


@dataclass
class _StopRequest:
    """Asks a running download to kill curl; `reason` says what happens to its partial."""

    event: threading.Event = field(default_factory=threading.Event)
    reason: str | None = None

    def request(self, reason: str) -> None:
        if self.reason is None or _STOP_REASON_RANKS[reason] > _STOP_REASON_RANKS[self.reason]:
            self.reason = reason
        self.event.set()


class DownloadStopped(RuntimeError):
    def __init__(self, reason: str | None):
        super().__init__(f"download stopped ({reason})")
        self.reason = reason


# remote_path -> stop request of its running download
_stops: dict[str, _StopRequest] = {}
# remote_path -> curl process of its running download, so shutdown can kill it directly.
_procs: dict[str, subprocess.Popen] = {}
# Set by `shutdown_downloads`; nothing starts once it is set.
_shutting_down = False
# Last `path` mpv reported; mpv re-sends it after a reconnect, which must not count as a new selection.
_last_mpv_path: str | None = None
# Its own lock: `on_mpv_path` runs on the mpv dispatch thread,
# and `_downloads_lock` is held during filesystem calls on a possibly rclone-mounted directory.
_last_mpv_path_lock = threading.Lock()


def _notify_downloads() -> None:
    """Mark the ``downloads`` topic dirty; never call it while holding `_downloads_lock`."""
    events.get_hub().notify("downloads")


def _publish_failure(name: str, path: str, error: str) -> None:
    """Announce a failed download; never call it while holding `_downloads_lock`."""
    notifications.publish(
        "download_failed",
        {"name": name, "path": path, "error": error},
        ttl_s=notifications.DOWNLOAD_TTL_S,
    )


def unified_search(q: str) -> dict[str, Any]:
    """Search via the configured searchScript."""
    q = " ".join((q or "").split())
    if len(q) < 2:
        logger.debug("FTP search skipped, query too short: %r", q)
        return {"ok": False, "error": "query_too_short", "results": []}

    if not settings.search_script():
        logger.warning("FTP search skipped, searchScript is not configured: %r", q)
        return {
            "ok": False,
            "error": "not_configured",
            "message": "Set downloads.search_script in config.toml",
            "results": [],
        }

    script_hits = search_via_script(q)
    return {
        "ok": True,
        "results": script_hits,
        "count": len(script_hits),
        "source": "script",
    }


def _lookup_total_async(remote_path: str, entry: dict[str, Any]) -> None:
    """Set `entry["total"]` from the remote size, unless the entry was replaced or finished meanwhile.

    It runs in the background because opening the SFTP session may block for minutes.
    """

    def lookup() -> None:
        with _size_lookup_slots:
            total = connection.remote_size(remote_path)
        if total is None:
            return
        with _downloads_lock:
            wrote = (
                _downloads.get(remote_path) is entry and entry.get("status") in _PENDING_STATUSES
            )
            if wrote:
                entry["total"] = total
        if wrote:
            _notify_downloads()

    threading.Thread(
        target=lookup, name=f"ftp-size-{connection.basename(remote_path)[:40]}", daemon=True
    ).start()


LIST_CACHE_TTL_S = 600.0

# (hostname, port, normalized path) -> (time.monotonic() at listing, listing).
# Never held together with `_session_lock`.
_list_cache: dict[tuple[str, int, str], tuple[float, dict[str, Any]]] = {}
_list_cache_lock = threading.Lock()


def _cached_listing(key: tuple[str, int, str]) -> dict[str, Any] | None:
    with _list_cache_lock:
        hit = _list_cache.get(key)
        if hit is None:
            return None
        listed_at, result = hit
        # Strict, so that a TTL of 0 never hits even when the clock has not advanced.
        if time.monotonic() - listed_at < LIST_CACHE_TTL_S:
            return result
        del _list_cache[key]
        return None


def _listing_copy(listing: dict[str, Any], *, cached: bool) -> dict[str, Any]:
    """Copy `listing` down to its entries, so that callers cannot change the cached one."""
    return {**listing, "entries": [dict(e) for e in listing["entries"]], "cached": cached}


def list_ftp_dir(path: str = "/", *, refresh: bool = False) -> dict:
    """List one SFTP directory (non-recursive), from the cache unless it expired.

    `refresh` discards the cached listings of all folders first.
    """
    target = connection.normalize_path(path)
    if refresh:
        with _list_cache_lock:
            _list_cache.clear()
        logger.debug("SFTP list cache cleared")
    key = (connection.server_hostname(), connection.server_port(), target)
    cached = _cached_listing(key)
    if cached is not None:
        logger.debug("SFTP list cache hit path=%s", target)
        return _listing_copy(cached, cached=True)
    result = _list_sftp_dir(target)
    with _list_cache_lock:
        _list_cache[key] = (time.monotonic(), result)
    return _listing_copy(result, cached=False)


def _list_sftp_dir(target: str) -> dict[str, Any]:
    import stat as stat_mod

    def list_with(sftp) -> dict:
        remote = "." if target == "/" else target.lstrip("/")
        try:
            attrs = sftp.listdir_attr(remote or ".")
        except FileNotFoundError:
            attrs = sftp.listdir_attr(target)
        entries: list[dict[str, str]] = []
        for a in attrs:
            name = a.filename
            if not name or name in {".", ".."} or name.startswith("."):
                continue
            is_dir = bool(a.st_mode and stat_mod.S_ISDIR(a.st_mode))
            entries.append({"name": name, "type": "dir" if is_dir else "file"})
        dirs = sorted(
            (e for e in entries if e["type"] == "dir"),
            key=lambda e: e["name"].casefold(),
        )
        files = sorted(
            (e for e in entries if e["type"] == "file"),
            key=lambda e: e["name"].casefold(),
        )
        max_entries = 2000
        combined = dirs + files
        truncated = len(combined) > max_entries
        combined = combined[:max_entries]
        logger.debug("SFTP list ok path=%s entries=%d", target, len(combined))
        return {
            "ok": True,
            "path": target,
            "entries": combined,
            "truncated": truncated,
        }

    return connection.with_sftp(list_with)


def _incomplete_marker(local_path: Path) -> Path:
    """Hidden file that marks `local_path` as a partial download.

    It outlives a backend restart, unlike the in-memory `_downloads` status,
    so a kept partial is resumed instead of being reported as done.
    It holds the normalized remote path, or nothing when written by an older version.
    """
    return local_path.with_name(f".{local_path.name}.incomplete")


def _marker_remote(marker: Path) -> str | None:
    try:
        return marker.read_text(encoding="utf-8").strip() or None
    except OSError, UnicodeDecodeError:
        return None


def _netrc_quote(value: str) -> str:
    """Quote a `.netrc` token so curl (7.84+) keeps whitespace and quotes in it."""
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _local_size(path: Path) -> int:
    try:
        return int(path.stat().st_size) if path.is_file() else 0
    except OSError:
        return 0


def _ftp_download(
    remote_path: str,
    local_path: Path,
    on_progress: Callable[[int], None] | None = None,
    stop: _StopRequest | None = None,
) -> None:
    """Download over SFTP with curl, writing directly to the final filename.

    Syncplay (and mpv) can read the file as it grows — no .part staging.
    As soon as the local file has data, invalidate the media index,
    so the path is found without waiting for the full transfer.
    While curl runs, `on_progress` gets the local file size every `PROGRESS_INTERVAL_S`,
    and once more with the final size on success.
    A set `stop` kills curl and raises `DownloadStopped`, as does `shutdown_downloads`;
    only the reason ``"abort"`` deletes the partial file and its marker.
    curl is used instead of paramiko get: the SFTP server with paramiko aborts ~1-2MB
    with [Errno 9] Bad file descriptor.
    """
    import subprocess
    import tempfile
    import time
    from urllib.parse import quote

    local_path.parent.mkdir(parents=True, exist_ok=True)

    cleaned = " ".join((remote_path or "").split())
    norm = connection.normalize_path(cleaned)
    remote = norm.lstrip("/")
    if not remote:
        raise RuntimeError("empty remote path")

    host = connection.server_hostname()
    port = connection.server_port()
    auth = connection.netrc_auth(host)
    if not auth:
        raise RuntimeError(f"No ~/.netrc credentials for {host}")
    login, password = auth

    # Percent-encode each path segment (keep slashes)
    url_path = "/".join(quote(seg, safe="") for seg in remote.split("/"))
    url = f"sftp://{host}:{port}/{url_path}"

    timeout = float(os.environ.get("FTP_TIMEOUT") or "0")  # 0 = unlimited in curl

    def stop_requested() -> bool:
        return stop is not None and stop.event.is_set()

    def stopped() -> DownloadStopped:
        if stop.reason == "abort":
            local_path.unlink(missing_ok=True)
            marker.unlink(missing_ok=True)
        return DownloadStopped(stop.reason)

    def kill_stopped() -> DownloadStopped:
        proc.kill()
        proc.communicate()
        return stopped()

    netrc_path = None
    proc = None
    try:
        # curl --netrc-file avoids putting the password on the process argv
        fd, netrc_path = tempfile.mkstemp(prefix="konkikai_sftp_", text=True)
        with os.fdopen(fd, "w") as fh:
            fh.write(
                f"machine {host} login {_netrc_quote(login)} password {_netrc_quote(password)}\n"
            )
        Path(netrc_path).chmod(0o600)

        # Resume if a partial already exists (failed earlier attempt / retry).
        # -C - continues from local size; works with SFTP and keeps the final path
        # so Syncplay/mpv can keep reading a growing file.
        existing = 0
        try:
            if local_path.is_file():
                existing = int(local_path.stat().st_size)
        except OSError:
            existing = 0

        cmd = [
            "curl",
            "-sS",
            "-k",  # SFTP server host key is not in known_hosts
            "--netrc-file",
            netrc_path,
            "--connect-timeout",
            "30",
            "--max-time",
            str(int(timeout) if timeout > 0 else 0),
            "-C",
            "-",  # resume from current local size when partial exists
            # Write as data arrives so players can read a growing file
            "-o",
            str(local_path),
            url,
        ]
        if speed_limit := settings.speed_limit():
            cmd[1:1] = ["--limit-rate", speed_limit]
        if existing > 0:
            logger.info(
                "SFTP curl download resume → %s (from %d bytes)",
                local_path.name,
                existing,
            )
        else:
            logger.info("SFTP curl download start → %s", local_path.name)
        with _downloads_lock:
            if _shutting_down:
                raise DownloadStopped("shutdown")
        marker = _incomplete_marker(local_path)
        marker.write_text(norm + "\n", encoding="utf-8")
        proc = winproc.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        # Shutdown may have copied `_procs` between the check above and `Popen`.
        with _downloads_lock:
            _procs[remote_path] = proc
            shutting_down = _shutting_down
            if shutting_down:
                proc.kill()
        if shutting_down:
            proc.communicate()
            raise DownloadStopped("shutdown")

        # Wait until the growing file exists with at least one byte,
        # then invalidate the media index so the path is found mid-download.
        waiting_since = time.monotonic()
        deadline = waiting_since + FIRST_DATA_WAIT_S
        while proc.poll() is None and time.monotonic() < deadline:
            if stop_requested():
                raise kill_stopped()
            try:
                if local_path.is_file() and local_path.stat().st_size > 0:
                    if existing == 0:
                        # Availability checks and loadfile resolution find the growing file now,
                        # not only after a miss refresh or once it is done.
                        library.invalidate()
                        waited = time.monotonic() - waiting_since
                        logger.debug("SFTP first data after %.1f s: %s", waited, local_path.name)
                    break
            except OSError:
                pass
            time.sleep(0.25)
        else:
            if proc.poll() is None:
                logger.info(
                    "SFTP no data after %.0f s, curl keeps trying: %s",
                    FIRST_DATA_WAIT_S,
                    local_path.name,
                )

        while proc.poll() is None:
            if stop_requested():
                raise kill_stopped()
            if on_progress is not None:
                on_progress(_local_size(local_path))
            time.sleep(PROGRESS_INTERVAL_S)

        stdout, stderr = proc.communicate()
        if proc.returncode != 0:
            # curl may have been killed from outside before a loop saw the request.
            if stop_requested():
                raise stopped()
            err = (stderr or stdout or "").strip() or f"curl exit {proc.returncode}"
            partial = 0
            try:
                if local_path.is_file():
                    partial = int(local_path.stat().st_size)
                    # Keep non-empty partials for a later resume; only drop empties.
                    if partial == 0:
                        local_path.unlink()
                if partial == 0:
                    marker.unlink(missing_ok=True)
            except OSError:
                pass
            if partial > 0:
                raise RuntimeError(f"{err} (kept partial {partial} bytes for resume)")
            raise RuntimeError(err)

        size = local_path.stat().st_size if local_path.is_file() else 0
        if size <= 0:
            raise RuntimeError("download produced empty file")
        marker.unlink(missing_ok=True)
        if on_progress is not None:
            on_progress(size)
        logger.debug("SFTP download ok remote=%s → %s (%d bytes)", remote, local_path, size)
    finally:
        if proc is not None:
            with _downloads_lock:
                if _procs.get(remote_path) is proc:
                    del _procs[remote_path]
            if proc.poll() is None:
                with contextlib.suppress(Exception):
                    proc.kill()
        if netrc_path:
            with contextlib.suppress(OSError):
                Path(netrc_path).unlink()


def _public_error(e: Exception) -> str:
    """Error text for the snapshot, which LAN clients receive: an `OSError` names a local path."""
    if isinstance(e, OSError):
        return e.strerror or type(e).__name__
    return str(e)


def _drop_stop(remote_path: str, stop: _StopRequest) -> None:
    """Forget `stop` unless a newer run of the same path has replaced it; call it under `_downloads_lock`."""
    if _stops.get(remote_path) is stop:
        del _stops[remote_path]


def _delete_partial(local_path: Path) -> None:
    local_path.unlink(missing_ok=True)
    _incomplete_marker(local_path).unlink(missing_ok=True)
    library.invalidate()


def _leave_order(remote_path: str) -> None:
    if remote_path in _order:
        _order.remove(remote_path)


def _place(remote_path: str, index: int) -> int:
    """Move `remote_path` to `index` of `_order`, clamped; call it under `_downloads_lock`."""
    _leave_order(remote_path)
    index = max(0, min(index, len(_order)))
    _order.insert(index, remote_path)
    return index


def _leaving(remote_path: str, entry: dict[str, Any]) -> bool:
    """Whether a running entry is already stopping for a reason other than a displacement."""
    stop = _stops.get(remote_path)
    return (
        entry.get("status") == "downloading"
        and stop is not None
        and stop.reason not in {None, "displace"}
    )


def _queued_count(paths: list[str] | None = None) -> int:
    """Waiting entries among `paths`, by default the whole queue; call it under `_downloads_lock`."""
    return sum(
        (_downloads.get(path) or {}).get("status") == "queued"
        for path in (_order if paths is None else paths)
    )


def pump_download_queue() -> None:
    """Run the first `settings.max_concurrent_downloads()` entries of `_order` that are not paused.

    A running entry outside that range is displaced; its worker frees the slot only once curl is dead,
    and its `finally` pumps again, so the entry that pushed it out starts right after that.
    """
    global _download_active
    started: list[tuple[str, Path, str, dict[str, Any], _StopRequest]] = []
    limit = settings.max_concurrent_downloads()
    with _downloads_lock:
        if _shutting_down:
            return
        wanted: list[str] = []
        for path in _order:
            if len(wanted) >= limit:
                break
            entry = _downloads.get(path)
            if entry is None or entry.get("status") == "paused" or _leaving(path, entry):
                continue
            wanted.append(path)
        for path in _order:
            stop = _stops.get(path)
            entry = _downloads.get(path) or {}
            if (
                entry.get("status") == "downloading"
                and path not in wanted
                and stop
                and stop.reason is None
            ):
                stop.request("displace")
        for path in wanted:
            if _download_active >= limit:
                break
            entry = _downloads[path]
            if entry.get("status") != "queued":
                continue
            name = entry.get("name") or connection.basename(path)
            dest = (
                Path(entry["local_path"])
                if entry.get("local_path")
                else settings.download_dir() / name
            )
            entry["status"] = "downloading"
            entry["name"] = name
            entry["local_path"] = str(dest)
            stop = _StopRequest()
            _stops[path] = stop
            _download_active += 1
            started.append((path, dest, name, entry, stop))
        active = _download_active
        queued = _queued_count()
    if not started:
        return
    _notify_downloads()

    for path, dest, name, entry, stop in started:
        threading.Thread(
            target=_run_download,
            args=(path, dest, name, entry, stop, active, queued),
            name=f"ftp-dl-{name[:40]}",
            daemon=True,
        ).start()


def _run_download(
    path: str,
    dest_path: Path,
    label: str,
    entry: dict[str, Any],
    stop: _StopRequest,
    active: int,
    queued: int,
) -> None:
    global _download_active

    def on_progress(size: int) -> None:
        with _downloads_lock:
            entry["bytes"] = size
        _notify_downloads()

    def record_abort() -> None:
        """Call it under `_downloads_lock`, so no new run of this path starts curl before the partial is gone."""
        _delete_partial(dest_path)
        entry["status"] = "aborted"
        entry.pop("error", None)
        _leave_order(path)

    def record_shutdown() -> None:
        """Keep the partial and leave the entry `downloading`.

        The process is ending: an `error` would alert every open tab while the listeners are still up.
        Call it under `_downloads_lock`.
        """
        _leave_order(path)

    def progress_note() -> str:
        """Elapsed time and last reported size, for the outcome log lines; an abort has deleted the file."""
        return f"after {time.monotonic() - started:.0f} s at {entry.get('bytes', 0)} bytes"

    shut_down = False
    failure: str | None = None
    started = time.monotonic()
    try:
        logger.info("Download running (%d active, %d queued): %s", active, queued, label)
        _ftp_download(path, dest_path, on_progress=on_progress, stop=stop)
        with _downloads_lock:
            entry["status"] = "done"
            entry.pop("error", None)
            if entry.get("total") is None:
                entry["total"] = entry.get("bytes", 0)
            _leave_order(path)
            _drop_stop(path, stop)
        library.invalidate()
        elapsed = time.monotonic() - started
        size = _local_size(dest_path)
        logger.info(
            "Download done in %.0f s (%d bytes, %.1f MB/s): %s",
            elapsed,
            size,
            size / max(elapsed, 0.001) / 1e6,
            path,
        )
    except DownloadStopped:
        with _downloads_lock:
            # Read here, not from the exception: an abort may have outranked the reason `_ftp_download` saw.
            reason = stop.reason
            shut_down = reason == "shutdown"
            if reason == "abort":
                record_abort()
            elif shut_down:
                record_shutdown()
            else:
                entry["status"] = _STOPPED_STATUSES[reason]
                entry.pop("error", None)
            _drop_stop(path, stop)
        logger.info("Download stopped (%s) %s: %s", reason, progress_note(), path)
    except Exception as e:
        with _downloads_lock:
            # curl may have failed on its own just before an abort or a shutdown,
            # which ask for no failure alert.
            reason = stop.reason
            shut_down = reason == "shutdown"
            if reason == "abort":
                record_abort()
            elif shut_down:
                record_shutdown()
            else:
                failure = _public_error(e)
                entry["status"] = "error"
                entry["error"] = failure
                _leave_order(path)
            _drop_stop(path, stop)
        if reason in {"abort", "shutdown"}:
            logger.info(
                "Download stopped (%s) after it failed (%s) %s: %s",
                reason,
                e,
                progress_note(),
                path,
            )
        else:
            logger.warning("Download failed %s: %s: %s", progress_note(), path, e)
    finally:
        with _downloads_lock:
            _download_active = max(0, _download_active - 1)
            _downloads_cond.notify_all()
        if not shut_down:
            _notify_downloads()
        pump_download_queue()
        if failure is not None:
            _publish_failure(entry["name"], path, failure)


def _new_entry(remote_path: str, name: str, dest: Path) -> dict[str, Any]:
    """Replace a finished or missing entry with a `queued` one, or `done` for a complete file.

    Call it under `_downloads_lock`. The new dict goes to the end of `_downloads`,
    so a re-queued finished path moves to the end of the list.
    """
    cur = _downloads.pop(remote_path, None)
    # A failed download keeps its partial file for a resume; do not report it as done.
    resume = bool(cur and cur.get("status") == "error") or _incomplete_marker(dest).exists()
    existing = _local_size(dest)
    done = not resume and existing > 0
    entry = {
        "status": "done" if done else "queued",
        "name": name,
        "local_path": str(dest),
        "bytes": existing,
        "total": existing if done else None,
    }
    _downloads[remote_path] = entry
    return entry


def start_download(remote_path: str, *, index: int | None = None) -> dict[str, Any]:
    """Queue a download at the end of `_order`, or at `index`.

    A pending path is only moved to `index`, when given, and resumed when paused.
    """
    remote_path = (remote_path or "").strip()
    if not remote_path:
        return {"ok": False, "error": "path_required"}
    remote_path = connection.download_key(remote_path)

    name = connection.basename(remote_path)
    dest = settings.download_dir() / name
    response = {"ok": True, "path": remote_path, "name": name, "local_path": str(dest)}
    limit = settings.max_concurrent_downloads()

    with _downloads_lock:
        if _shutting_down:
            return {"ok": False, "error": "shutting_down"}
        cur = _downloads.get(remote_path)
        pending = cur is not None and cur.get("status") in _PENDING_STATUSES
        if pending:
            resumed = cur["status"] == "paused"
            if resumed:
                cur["status"] = "queued"
            moved = False
            if index is not None:
                old_index = _order.index(remote_path) if remote_path in _order else None
                index = _place(remote_path, index)
                moved = index != old_index
            response |= {
                "status": cur["status"],
                "changed": resumed or moved,
                "message": "Download resumed" if resumed else "Download already in progress",
                "active": _download_active,
                "queued": _queued_count(),
            }
        else:
            entry = _new_entry(remote_path, name, dest)
            already_done = entry["status"] == "done"
            if not already_done:
                at = _place(remote_path, len(_order) if index is None else index)
                position = _queued_count(_order[:at]) + 1
                will_wait = _download_active >= limit

    if pending:
        if resumed:
            logger.info("Download resumed: %s", remote_path)
        elif moved:
            logger.info("Download moved to position %d: %s", index, remote_path)
        else:
            logger.debug("Download already %s: %s", cur["status"], remote_path)
        if response["changed"]:
            _notify_downloads()
            pump_download_queue()
        return response

    _notify_downloads()
    if already_done:
        logger.info("Download skipped, the file is complete: %s", dest)
        library.invalidate()
        return response | {"status": "done", "changed": False, "message": "Already downloaded"}

    logger.info("Download queued at position %d: %s", position, remote_path)
    _lookup_total_async(remote_path, entry)
    pump_download_queue()

    with _downloads_lock:
        status = (_downloads.get(remote_path) or {}).get("status") or "queued"
        active = _download_active
        queued = _queued_count()

    return response | {
        "status": status,
        "changed": True,
        "active": active,
        "queued": queued,
        "message": (
            "Download started"
            if status == "downloading"
            else f"Queued (position {position}, max {limit} concurrent)"
            if will_wait
            else "Queued"
        ),
    }


def cancel_download(remote_path: str) -> tuple[dict[str, Any], int]:
    """Drop a queued download, or abort a running or paused one, which deletes its partial file.

    A queued entry may have a partial from an earlier run; it stays on disk and remains resumable.
    """
    remote_path = connection.download_key(remote_path or "")
    with _downloads_lock:
        entry = _downloads.get(remote_path) or {}
        status = entry.get("status")
        stop = _stops.get(remote_path)
        if status == "downloading" and stop is not None:
            # The worker marks the entry `aborted` once curl is dead.
            stop.request("abort")
            logger.info("Download abort requested: %s", remote_path)
            return {"ok": True, "status": "aborting"}, 200
        if status == "paused":
            # No curl runs for a paused entry; under the lock, so none starts before the partial is gone.
            _delete_partial(Path(entry["local_path"]))
            entry["status"] = "aborted"
            _leave_order(remote_path)
            response = {"ok": True, "status": "aborted"}
        elif status == "queued":
            del _downloads[remote_path]
            _leave_order(remote_path)
            response = {"ok": True, "status": "removed"}
        else:
            logger.debug("Download to cancel not found: %s", remote_path)
            return {"ok": False, "error": "not_found"}, 404
    logger.info("Download %s: %s", response["status"], remote_path)
    _notify_downloads()
    return response, 200


def pause_download(remote_path: str) -> tuple[dict[str, Any], int]:
    """Hold a queued download, or stop a running one keeping its partial; both keep their place."""
    remote_path = connection.download_key(remote_path or "")
    with _downloads_lock:
        entry = _downloads.get(remote_path) or {}
        status = entry.get("status")
        stop = _stops.get(remote_path)
        if status == "queued":
            entry["status"] = "paused"
            response = {"ok": True, "status": "paused"}
        elif status == "downloading" and stop is not None:
            # The worker marks the entry `paused` once curl is dead.
            stop.request("pause")
            response = {"ok": True, "status": "pausing"}
        else:
            logger.debug("Download to pause not found: %s", remote_path)
            return {"ok": False, "error": "not_found"}, 404
    logger.info("Download %s: %s", response["status"], remote_path)
    _notify_downloads()
    pump_download_queue()
    return response, 200


def resume_download(remote_path: str, *, index: int | None = None) -> tuple[dict[str, Any], int]:
    """Let a paused download compete by its position, or by `index` when given, again.

    It may start right away and displace a running download below it.
    """
    remote_path = connection.download_key(remote_path or "")
    with _downloads_lock:
        if _shutting_down:
            return {"ok": False, "error": "shutting_down"}, 409
        entry = _downloads.get(remote_path) or {}
        if entry.get("status") != "paused":
            return {"ok": False, "error": "not_found"}, 404
        entry["status"] = "queued"
        if index is not None:
            _place(remote_path, index)
    logger.info("Download resumed: %s", remote_path)
    _notify_downloads()
    pump_download_queue()
    return {"ok": True, "status": "queued"}, 200


def move_download(remote_path: str, index: int) -> tuple[dict[str, Any], int]:
    """Move a pending download to `index` of the queue, which may displace a running one."""
    remote_path = connection.download_key(remote_path or "")
    with _downloads_lock:
        if _shutting_down:
            return {"ok": False, "error": "shutting_down"}, 409
        if remote_path not in _order:
            return {"ok": False, "error": "not_found"}, 404
        index = _place(remote_path, index)
    logger.info("Download moved to position %d: %s", index, remote_path)
    _notify_downloads()
    pump_download_queue()
    return {"ok": True, "index": index}, 200


def resume_partial(local_path: Path, *, to_front: bool = False) -> tuple[dict[str, Any], int]:
    """Resume the download of the partial file `local_path` from the remote path in its marker.

    With `to_front`, the download moves to the top of the queue in the same step, so it starts at once.
    """
    marker = _incomplete_marker(local_path)
    if not marker.exists():
        return {"ok": False, "error": "not_partial"}, 404
    # `start_download` always downloads to `settings.download_dir() / basename`.
    if local_path.resolve().parent != settings.download_dir().resolve():
        return {"ok": False, "error": "outside_download_dir"}, 409
    remote = _marker_remote(marker)
    if remote is None:
        return {"ok": False, "error": "remote_unknown"}, 409
    body = start_download(remote, index=0 if to_front else None)
    body.pop("local_path", None)
    return body, 409 if body.get("error") == "shutting_down" else 200


def _record_unknown_remote(local_path: Path) -> None:
    """List a played partial without remote path as a failed download, keyed by its basename."""
    name = local_path.name
    size = _local_size(local_path)
    error = "Cannot resume: the remote path of this partial file is unknown"
    with _downloads_lock:
        # Re-inserted, so it moves to the end of the list like a re-queued download.
        previous = _downloads.pop(name, None)
        _downloads[name] = {
            "status": "error",
            "name": name,
            "local_path": str(local_path),
            "bytes": size,
            "total": None,
            "error": error,
            "remote_unknown": True,
        }
    _notify_downloads()
    if previous is not None and previous.get("status") == "error":
        return
    _publish_failure(name, name, error)


def discover_partials() -> int:
    """List the partial files in the download directory as paused downloads, in name order.

    Run it once at startup, off the main thread: the directory may be on an rclone mount.
    A partial whose marker lacks the remote path cannot be resumed and is skipped.
    Returns the number of downloads added.
    """
    marker_suffix = ".incomplete"
    try:
        markers = sorted(settings.download_dir().glob(f".*{marker_suffix}"))
    except OSError as e:
        logger.warning("Looking for partial downloads failed: %s", e)
        return 0
    added: list[tuple[str, dict[str, Any]]] = []
    for marker in markers:
        dest = marker.with_name(marker.name[1 : -len(marker_suffix)])
        if not dest.is_file():
            continue
        remote = _marker_remote(marker)
        if remote is None:
            logger.info("Not listing partial file without remote path: %s", dest.name)
            continue
        remote_path = connection.download_key(remote)
        entry = {
            "status": "paused",
            "name": dest.name,
            "local_path": str(dest),
            "bytes": _local_size(dest),
            "total": None,
        }
        with _downloads_lock:
            if _shutting_down or remote_path in _downloads:
                continue
            _downloads[remote_path] = entry
            _order.append(remote_path)
        added.append((remote_path, entry))
    if not added:
        return 0
    logger.info("Listed %d partial downloads as paused", len(added))
    _notify_downloads()
    for remote_path, entry in added:
        _lookup_total_async(remote_path, entry)
    return len(added)


def _announce_resume_by_playback(remote_path: str) -> None:
    notifications.publish(
        "download_resumed",
        {"name": connection.basename(remote_path), "path": remote_path},
        ttl_s=notifications.DOWNLOAD_TTL_S,
    )


def resume_partial_for_playback(path: str) -> None:
    """Resume the download of a partial file mpv started playing, at the top of the queue."""
    if "://" in path or not Path(path).is_absolute():
        return
    local_path = Path(path)
    try:
        body, _status = resume_partial(local_path, to_front=True)
        error = body.get("error")
        if error == "outside_download_dir":
            logger.warning(
                "Not resuming partial file outside the download directory: %s", local_path
            )
        elif error == "remote_unknown":
            logger.warning("Cannot resume partial file without remote path: %s", local_path)
            _record_unknown_remote(local_path)
        elif body.get("ok") and body["changed"]:
            logger.info("Resuming download of played partial file: %s", local_path.name)
            _announce_resume_by_playback(body["path"])
    except Exception:
        logger.exception("Resuming the played partial file failed: %s", local_path)


def on_mpv_path(path: object) -> None:
    """Resume the download of a newly played partial file; a `None` or empty path resets the selection."""
    global _last_mpv_path
    selected = path if isinstance(path, str) and path else None
    with _last_mpv_path_lock:
        if selected == _last_mpv_path:
            return
        _last_mpv_path = selected
    if selected is None:
        return
    # Off the mpv dispatch thread: a stat on an rclone mount can block.
    threading.Thread(
        target=resume_partial_for_playback,
        args=(selected,),
        name="ftp-resume",
        daemon=True,
    ).start()


def shutdown_downloads(timeout: float = 5.0) -> None:
    """Drop the queue and kill running curl processes, keeping their partial files for a resume.

    Waits at most `timeout` seconds for the workers to finish.
    """
    global _shutting_down
    with _downloads_lock:
        _shutting_down = True
        dropped = [
            path
            for path in _order
            if (_downloads.get(path) or {}).get("status") in {"queued", "paused"}
        ]
        for path in dropped:
            _leave_order(path)
            _downloads.pop(path, None)
        for stop in _stops.values():
            stop.request("shutdown")
        stopped = len(_stops)
        procs = list(_procs.values())
    for proc in procs:
        with contextlib.suppress(OSError):
            proc.kill()
    with _downloads_cond:
        finished = _downloads_cond.wait_for(lambda: _download_active == 0, timeout)
    logger.info("Downloads shut down: %d stopped, %d dropped from the queue", stopped, len(dropped))
    if not finished:
        logger.warning("Download workers still running after %.0f s", timeout)
    _notify_downloads()


def clear_finished_downloads() -> int:
    with _downloads_lock:
        finished = [
            path for path, entry in _downloads.items() if entry.get("status") in _FINISHED_STATUSES
        ]
        for path in finished:
            del _downloads[path]
    if finished:
        _notify_downloads()
    return len(finished)


def downloads_snapshot() -> dict[str, Any]:
    """Download list for the UI; it never contains local paths, since LAN clients receive it too.

    The pending entries come first, in queue order, then the others in insertion order.
    A `retryable` failure resumes from its partial file when its path is requested again.
    """
    with _downloads_lock:
        pending = [(path, _downloads[path]) for path in _order if path in _downloads]
        rest = [(path, entry) for path, entry in _downloads.items() if path not in _order]
        items = [
            {
                "path": path,
                "name": entry.get("name") or connection.basename(path),
                "status": entry.get("status"),
                "bytes": int(entry.get("bytes") or 0),
                "total": entry.get("total"),
                "error": entry.get("error"),
                "retryable": entry.get("status") == "error" and not entry.get("remote_unknown"),
            }
            for path, entry in pending + rest
        ]
    return {"configured": bool(settings.configured_host()), "items": items}


def register_ftp_search(app: Flask) -> None:
    @app.get("/api/ftp/list")
    def ftp_list():
        """List a single FTP directory for the FTP browse tab (non-recursive).

        Listings are served from the folder listing cache;
        `refresh=1` (or `true`) discards that whole cache first.
        """
        path = request.args.get("path") or "/"
        refresh = request.args.get("refresh", "").lower() in {"1", "true"}
        try:
            return jsonify(list_ftp_dir(path, refresh=refresh))
        except Exception as e:
            logger.warning("FTP list failed for %r: %s", path, e)
            return jsonify(
                {
                    "ok": False,
                    "error": "list_failed",
                    "message": str(e),
                    "path": path,
                    "entries": [],
                }
            )

    @app.get("/api/ftp/search")
    def ftp_search():
        q = (request.args.get("q") or "").strip()
        result = unified_search(q)
        # Soft-fail: always 200 with ok flag so the UI can keep working
        return jsonify(result)

    @app.post("/api/ftp/download")
    def ftp_download():
        body = json_object()
        path = body.get("path")
        if not isinstance(path, str):
            return jsonify({"ok": False, "error": "path required"}), 400
        result = start_download(path)
        return jsonify(result), 409 if result.get("error") == "shutting_down" else 200

    @app.post("/api/ftp/download/cancel")
    def ftp_download_cancel():
        path = json_object().get("path")
        if not isinstance(path, str):
            return jsonify({"ok": False, "error": "path required"}), 400
        body, status = cancel_download(path)
        return jsonify(body), status

    @app.post("/api/ftp/download/pause")
    def ftp_download_pause():
        path = json_object().get("path")
        if not isinstance(path, str):
            return jsonify({"ok": False, "error": "path required"}), 400
        body, status = pause_download(path)
        return jsonify(body), status

    @app.post("/api/ftp/download/resume")
    def ftp_download_resume():
        path = json_object().get("path")
        if not isinstance(path, str):
            return jsonify({"ok": False, "error": "path required"}), 400
        body, status = resume_download(path)
        return jsonify(body), status

    @app.post("/api/ftp/download/move")
    def ftp_download_move():
        body = json_object()
        path, index = body.get("path"), body.get("index")
        if not isinstance(path, str):
            return jsonify({"ok": False, "error": "path required"}), 400
        # bool is an int subclass, but `true` is no position.
        if not isinstance(index, int) or isinstance(index, bool):
            return jsonify({"ok": False, "error": "index required"}), 400
        body, status = move_download(path, index)
        return jsonify(body), status

    @app.post("/api/ftp/partial/resume")
    def ftp_partial_resume():
        name = json_object().get("name")
        base = connection.basename(name) if isinstance(name, str) else ""
        # `connection.basename` returns "/" unchanged, and "." or ".." would leave the download directory.
        if not base.strip() or base in {".", ".."} or "/" in base:
            return jsonify({"ok": False, "error": "name required"}), 400
        body, status = resume_partial(settings.download_dir() / base)
        return jsonify(body), status

    @app.get("/api/ftp/downloads")
    def ftp_downloads():
        return jsonify(downloads_snapshot())

    @app.post("/api/ftp/downloads/clear")
    def ftp_downloads_clear():
        return jsonify({"ok": True, "removed": clear_finished_downloads()})

    @app.get("/api/ftp/status")
    def ftp_status():
        return jsonify(
            {
                "search_configured": bool(settings.search_script()),
                "search_script": settings.search_script() or None,
                "ftp_host": connection.server_hostname() if settings.configured_host() else None,
                "ftp_port": connection.server_port(),
                "protocol": "sftp",
                "download_dir": str(settings.download_dir()),
            }
        )


def _resolve_search_script(script: str) -> str | None:
    """Locate searchScript.

    Order: absolute/expanded path if it is a file; else next to a frozen
    executable (portable layout); else ``shutil.which``, which resolves a
    value with a directory part against the cwd and, on Windows, also
    searches the cwd for a bare name.
    """
    import shutil
    import sys

    raw = (script or "").strip()
    if not raw:
        return None
    candidate = Path(raw).expanduser()
    if candidate.is_absolute() and candidate.is_file():
        return str(candidate.resolve())
    if getattr(sys, "frozen", False) and not candidate.is_absolute():
        hit = Path(sys.executable).parent / raw
        if hit.is_file():
            return str(hit.resolve())
    if candidate.is_absolute():
        return None
    return shutil.which(raw)


def _python_for_search_script() -> str | None:
    """Interpreter for ``.py`` helpers.

    Unfrozen: the running interpreter. Frozen: a real ``python`` / ``py -3``
    on PATH — ``sys.executable`` is the app binary and must not be re-entered.
    """
    import shutil
    import sys

    if not getattr(sys, "frozen", False):
        return sys.executable
    for name in ("python", "python3", "py"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _search_script_argv(script_path: str) -> list[str] | None:
    """Build argv for the helper, or None when it cannot be launched.

    On Windows, ``.py`` needs an explicit interpreter (no reliable shebang).
    On POSIX, an executable file keeps its shebang; only non-executable
    ``.py`` files are prefixed with a Python. ``.ps1`` is Windows-only.
    """
    import os
    import sys

    path = Path(script_path)
    suffix = path.suffix.lower()
    if suffix == ".py":
        needs_interpreter = sys.platform == "win32" or not os.access(path, os.X_OK)
        if needs_interpreter:
            python = _python_for_search_script()
            if not python:
                logger.warning(
                    "searchScript %s needs Python on PATH (frozen builds do not embed one)",
                    path,
                )
                return None
            if Path(python).name.lower() in {"py", "py.exe"}:
                return [python, "-3", str(path)]
            return [python, str(path)]
        return [str(path)]
    if suffix == ".ps1":
        if sys.platform != "win32":
            logger.warning("searchScript .ps1 is only supported on Windows: %s", path)
            return None
        return [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(path),
        ]
    if suffix in {".bat", ".cmd"} and sys.platform == "win32":
        # cmd.exe meta-characters in the query can inject commands; refuse.
        logger.warning(
            "searchScript .bat/.cmd is not supported (query quoting risk); use .py: %s",
            path,
        )
        return None
    return [str(path)]


def search_via_script(query: str, *, limit: int = 50) -> list[dict[str, Any]]:
    """Run configured searchScript with query; expect one result path per stdout line."""
    import time

    script = settings.search_script()
    if not script:
        return []
    exe = _resolve_search_script(script)
    if not exe:
        logger.warning("searchScript not found: %s", script)
        return []
    argv = _search_script_argv(exe)
    if not argv:
        return []
    logger.debug("searchScript run: %s %r", argv, query)
    started = time.monotonic()
    try:
        proc = winproc.run(
            [*argv, query],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except Exception as e:
        logger.warning("searchScript failed for %r: %s", query, e)
        return []
    elapsed = time.monotonic() - started
    stderr = (proc.stderr or "").strip()
    if proc.returncode != 0:
        logger.warning(
            "searchScript exited %d for %r after %.1fs: %s",
            proc.returncode,
            query,
            elapsed,
            stderr[-500:] or "(no stderr)",
        )
    elif stderr:
        logger.debug("searchScript stderr for %r: %s", query, stderr[-500:])
    out: list[dict[str, Any]] = []
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        name = line.replace("\\", "/").rsplit("/", 1)[-1]
        out.append({"name": name, "path": line, "source": "script"})
        if len(out) >= limit:
            break
    logger.info(
        "searchScript %r: %d result(s) in %.1fs (exit %d)",
        query,
        len(out),
        elapsed,
        proc.returncode,
    )
    return out

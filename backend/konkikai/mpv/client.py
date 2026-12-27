"""
Persistent mpv JSON IPC client with property observers.

One connection to mpv (https://mpv.io/manual/stable/#json-ipc),
a Unix socket or a named pipe on Windows,
observes ``OBSERVED_PROPERTIES`` with ``observe_property``, keeps their last
values in a cache and hands every property change and mpv event to
subscribers. Commands share the connection and are matched to their replies
by ``request_id``. When mpv goes away the cache is cleared, pending requests
fail with ``ConnectionError`` and the client reconnects (every 0.5s) and
observes again. It does not reconnect within 0.5s of a disconnect or of a
failed connect attempt, so that it leaves an mpv that is shutting down alone;
``command()`` fails fast with ``FileNotFoundError`` during that time.

Design notes:

- ``time-pos`` is not observed: mpv reports it on almost every frame, which
  would wake the reader thread dozens of times per second. ``position()``
  asks for it on demand over the open connection instead.
- Subscriber callbacks run on a dedicated dispatch thread, never on the
  reader thread. A callback may therefore call ``command()`` and wait for the
  reply, which only the reader thread can deliver.
- mpv sends the ``property-change`` caused by a ``set_property`` only after
  the reply to it, so the cache lags behind the client's own writes. A
  successful ``set_property`` of an observed property is written through to
  the cache when its reply arrives; other reads that follow an own write
  should use ``get_fresh()``.
- ``wait_until()`` waits on a condition notified on every cache change and on
  disconnect, instead of re-reading the cache in a sleep loop. A change
  counter read before the predicate is evaluated makes sure that a change
  between that evaluation and the wait is not missed.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import logging
import queue
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from konkikai.logutil import rate_limit

logger = logging.getLogger(__name__)


def _open_ipc(path: str, timeout: float):
    """Open a Unix domain socket or a Windows named pipe to mpv.

    Returns an object with sendall / recv / settimeout / shutdown / close.
    """
    import sys

    # Named-pipe paths look like \\.\pipe\NAME (or //./pipe/NAME).
    normalized = path.replace("/", chr(92))
    pipe_prefix = chr(92) * 2 + "." + chr(92) + "pipe" + chr(92)
    if sys.platform == "win32" or normalized.startswith(pipe_prefix):
        from konkikai.mpv.winpipe import open_pipe

        return open_pipe(path, timeout=timeout)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        sock.connect(path)
        sock.settimeout(None)
    except OSError:
        sock.close()
        raise
    return sock


OBSERVED_PROPERTIES = (
    "pause",
    "speed",
    "duration",
    "path",
    "media-title",
    "filename",
    "eof-reached",
    "volume",
    "mute",
    "track-list",
    "edition-list",
    "current-edition",
    "file-format",
    "chapter-list",
    "chapter",
    "file-size",
    "paused-for-cache",
    "seeking",
    "idle-active",
)

_RECONNECT_INTERVAL_S = 0.5

# Positional arguments, or named ones such as {"name": "loadfile", "url": ...}.
MpvCommand = list[Any] | dict[str, Any]


@dataclass(frozen=True)
class MpvEvent:
    kind: str  # "property" | "event" | "connected" | "disconnected"
    name: str | None  # property name or mpv event name
    value: Any = (
        None  # property value (None when mpv sent no "data"); for "event" the raw message dict
    )


class _PendingRequest:
    def __init__(self, command: MpvCommand) -> None:
        self.command = command
        self.done = threading.Event()
        self.reply: dict[str, Any] | None = None
        self.error: Exception | None = None


class MpvClient:
    def __init__(self, socket_path_provider: Callable[[], str | None]) -> None:
        self._provider = socket_path_provider
        self._connect_lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._sock: Any = None
        self._socket_path: str | None = None
        # time.monotonic() before which no connect is attempted; guarded by _connect_lock.
        self._hold_off_until = 0.0
        self._cache: dict[str, Any] = {}
        # Separate from _state_lock, so that a wait_until() predicate may call get().
        self._changed = threading.Condition()
        self._change_count = 0
        self._pending: dict[int, _PendingRequest] = {}
        self._request_ids = itertools.count(1)
        self._subscribers: list[Callable[[MpvEvent], None]] = []
        self._events: queue.Queue[MpvEvent | None] = queue.Queue()
        self._stop = threading.Event()
        # Wakes the connector when a synchronous connect succeeded,
        # so the reader starts without waiting out the retry interval.
        self._wake = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        if self._threads:
            return
        self._threads = [
            threading.Thread(target=self._dispatch_loop, name="mpv-dispatch", daemon=True),
            threading.Thread(target=self._connector_loop, name="mpv-client", daemon=True),
        ]
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        """Close the connection for good; the client never reconnects afterwards."""
        self._stop.set()
        self._wake.set()
        self._events.put(None)
        # _try_connect checks _stop under this lock, so no connect can
        # complete after this block.
        with self._connect_lock:
            sock, self._sock, self._socket_path = self._sock, None, None
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
        for thread in self._threads:
            thread.join(timeout=2.0)
        if sock is not None:
            # Normally already closed by the reader; covers a reader that did not exit in time.
            sock.close()

    @property
    def connected(self) -> bool:
        return self._sock is not None

    @property
    def socket_path(self) -> str | None:
        return self._socket_path

    def ensure_connected(self, timeout: float = 1.0) -> bool:
        return self._ensure_connected_by(time.monotonic() + timeout)

    def command(self, command: MpvCommand, timeout: float = 1.5) -> dict[str, Any]:
        """Run ``command``, a list of positional arguments or a dict of named ones."""
        deadline = time.monotonic() + timeout
        if not self._ensure_connected_by(deadline):
            raise FileNotFoundError("no mpv IPC socket")
        request = _PendingRequest(command)
        with self._state_lock:
            request_id = next(self._request_ids)
            self._pending[request_id] = request
        line = (json.dumps({"command": command, "request_id": request_id}) + "\n").encode()
        try:
            with self._send_lock:
                sock = self._sock
                if sock is None:
                    raise ConnectionError("mpv IPC connection lost")
                sock.sendall(line)
            request.done.wait(max(0.0, deadline - time.monotonic()))
        finally:
            with self._state_lock:
                self._pending.pop(request_id, None)
        if request.reply is not None:
            return request.reply
        if request.error is not None:
            raise request.error
        name = command.get("name") if isinstance(command, dict) else command[0]
        raise TimeoutError(f"no reply from mpv to {name!r} within {timeout}s")

    def send(self, command: MpvCommand) -> None:
        """Send ``command`` without waiting for the reply, which is dropped.

        For commands whose outcome does not matter, such as OSD messages,
        or long-running ones (``loadfile`` on a UNC path) that must not block
        the IPC reader for other clients of this connection.
        """
        # An unregistered request id makes _complete_request ignore the reply.
        line = (
            json.dumps({"command": command, "request_id": next(self._request_ids)}) + "\n"
        ).encode()
        with self._send_lock:
            sock = self._sock
            if sock is None:
                raise ConnectionError("mpv IPC connection lost")
            sock.sendall(line)

    def get(self, name: str, default: Any = None) -> Any:
        with self._state_lock:
            value = self._cache.get(name)
        return default if value is None else value

    def get_fresh(self, name: str, default: Any = None) -> Any:
        try:
            reply = self.command(["get_property", name])
        except OSError:  # includes ConnectionError, TimeoutError, FileNotFoundError
            return default
        if reply.get("error") != "success" or reply.get("data") is None:
            return default
        return reply["data"]

    def wait_until(self, predicate: Callable[[], bool], timeout: float) -> bool:
        """Wait until ``predicate()`` holds, re-checking it on every cache change.

        Returns False on timeout, and as soon as the connection is down.
        """
        deadline = time.monotonic() + timeout
        while True:
            with self._changed:
                seen = self._change_count
            if predicate():
                return True
            if self._sock is None:
                return False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            with self._changed:
                # The predicate runs before `seen` changes.
                self._changed.wait_for(
                    lambda: self._change_count != seen,  # ruff: ignore[function-uses-loop-variable]
                    remaining,
                )

    def position(self) -> float | None:
        value = self.get_fresh("time-pos")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    def subscribe(self, callback: Callable[[MpvEvent], None]) -> Callable[[], None]:
        with self._state_lock:
            self._subscribers.append(callback)

        def unsubscribe() -> None:
            with self._state_lock:
                if callback in self._subscribers:
                    self._subscribers.remove(callback)

        return unsubscribe

    def _ensure_connected_by(self, deadline: float) -> bool:
        if self._sock is not None:
            return True
        return self._try_connect(deadline)

    def _try_connect(self, deadline: float) -> bool:
        if self._stop.is_set():
            return False
        if not self._connect_lock.acquire(timeout=max(0.0, deadline - time.monotonic())):
            return False
        try:
            if self._stop.is_set():
                return False
            if self._sock is not None:
                return True
            # Checked under the lock: a command() caller may have seen _sock as
            # None without it and waited here while a disconnect stamped the hold-off.
            if time.monotonic() < self._hold_off_until:
                return False
            try:
                path = self._provider()
            except Exception:
                rate_limit.warning(
                    "mpv-discovery", "mpv socket discovery failed", exc_info=True, logger=logger
                )
                return False
            remaining = deadline - time.monotonic()
            if not path or remaining <= 0:
                return False
            try:
                sock = _open_ipc(path, remaining)
            except OSError as exc:
                logger.debug("mpv IPC connect to %s failed: %s", path, exc)
                # Same hold-off as a dropped observe: avoid hammering a dead endpoint.
                self._hold_off_until = time.monotonic() + _RECONNECT_INTERVAL_S
                return False
            try:
                sock.sendall(_observe_lines())
            except OSError as exc:
                logger.debug("mpv IPC dropped the connection to %s before observing: %s", path, exc)
                self._fail_connect(sock)
                return False
            self._sock = sock
            self._socket_path = path
        finally:
            self._connect_lock.release()
        logger.info("mpv IPC connected: %s", path)
        self._events.put(MpvEvent("connected", None))
        self._wake.set()
        return True

    def _fail_connect(self, sock: Any) -> None:
        self._hold_off_until = time.monotonic() + _RECONNECT_INTERVAL_S
        sock.close()

    def _connector_loop(self) -> None:
        while not self._stop.is_set():
            sock = self._sock
            if sock is not None:
                self._read_until_closed(sock)
            elif not self._try_connect(time.monotonic() + 1.0):
                self._wake.wait(_RECONNECT_INTERVAL_S)
                self._wake.clear()

    def _read_until_closed(self, sock: Any) -> None:
        buf = b""
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if line.strip():
                        self._handle_line(line)
        except ConnectionResetError:
            # mpv closed while our bytes were unread on its side: a normal close.
            pass
        except OSError as exc:
            logger.debug("mpv IPC read failed: %s", exc)
        self._handle_disconnect(sock)

    def _handle_line(self, line: bytes) -> None:
        try:
            msg = json.loads(line)
        except ValueError:
            rate_limit.warning(
                "mpv-malformed-line",
                "ignoring malformed mpv IPC line: %r",
                line[:200],
                logger=logger,
            )
            return
        if not isinstance(msg, dict):
            return
        event = msg.get("event")
        if event == "property-change":
            name = msg.get("name")
            value = msg.get("data")
            with self._state_lock:
                self._cache[name] = value
            self._notify_change()
            self._events.put(MpvEvent("property", name, value))
        elif event is not None:
            if event == "end-file":
                self._log_end_file(msg)
            self._events.put(MpvEvent("event", event, msg))
        elif "request_id" in msg:
            self._complete_request(msg)

    def _log_end_file(self, msg: dict[str, Any]) -> None:
        """Log why mpv left a file; a file that failed to open only shows up here."""
        reason = msg.get("reason")
        path = self.get("path")
        if reason == "error":
            logger.warning(
                "mpv could not play %s: %s", path, msg.get("file_error") or "unknown error"
            )
        else:
            logger.debug("mpv end-file reason=%s path=%s", reason, path)

    def _complete_request(self, reply: dict[str, Any]) -> None:
        wrote_through = False
        with self._state_lock:
            request = self._pending.get(reply["request_id"])
            if request is None:
                return
            command = request.command
            # Write-through on the reader thread, so mpv's own property-change,
            # which arrives after this reply, still overwrites it in order.
            if (
                reply.get("error") == "success"
                and isinstance(command, list)
                and len(command) == 3
                and command[0] == "set_property"
                and command[1] in OBSERVED_PROPERTIES
            ):
                self._cache[command[1]] = command[2]
                wrote_through = True
        if wrote_through:
            self._notify_change()
        request.reply = reply
        request.done.set()

    def _handle_disconnect(self, sock: Any) -> None:
        with self._connect_lock:
            self._hold_off_until = time.monotonic() + _RECONNECT_INTERVAL_S
            if self._sock is sock:
                self._sock = None
                self._socket_path = None
            sock.close()
            with self._state_lock:
                self._cache.clear()
                pending, self._pending = self._pending, {}
        self._notify_change()
        # Replies are completed on this same thread, so a request that is not
        # done here is still unanswered; answered ones keep their reply.
        for request in pending.values():
            if not request.done.is_set():
                request.error = ConnectionError("mpv IPC connection lost")
                request.done.set()
        if not self._stop.is_set():
            logger.info("mpv IPC disconnected")
        self._events.put(MpvEvent("disconnected", None))

    def _notify_change(self) -> None:
        with self._changed:
            self._change_count += 1
            self._changed.notify_all()

    def _dispatch_loop(self) -> None:
        while True:
            ev = self._events.get()
            if ev is None:
                return
            with self._state_lock:
                subscribers = list(self._subscribers)
            for callback in subscribers:
                try:
                    callback(ev)
                except Exception:
                    logger.exception("mpv event subscriber failed on %s", ev)


def _observe_lines() -> bytes:
    return "".join(
        json.dumps({"command": ["observe_property", i, name]}) + "\n"
        for i, name in enumerate(OBSERVED_PROPERTIES, start=1)
    ).encode()


def _discover_socket() -> str | None:
    # Imported lazily: mpv_ipc imports this module.
    from konkikai.mpv import ipc as mpv_ipc

    return mpv_ipc.discover_mpv_socket()


_client: MpvClient | None = None
_client_lock = threading.Lock()


def get_mpv_client() -> MpvClient:
    global _client
    with _client_lock:
        if _client is None:
            _client = MpvClient(_discover_socket)
            _client.start()
        return _client

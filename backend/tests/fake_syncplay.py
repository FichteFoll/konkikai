"""A small Syncplay server for integration tests, speaking JSON lines over TCP.

It mirrors the parts of the Syncplay 1.7.6 server (``server.py``, ``protocols.py``)
that konkikai relies on: ``findFreeUsername``, ``setWatcherRoom`` with its
message order, ``setPlaylist`` with ``playlistIsValid``, ``sendState`` and the
``PROTOCOL_TIMEOUT`` drop, ``_deleteRoomIfEmpty``, ``sendList``,
``sendJoinMessage``, ``sendLeftMessage`` and the ``isolateRooms`` broadcasts.
"""

from __future__ import annotations

import contextlib
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest

MAX_ROOM_NAME_LENGTH = 35


@dataclass
class _Room:
    playlist: list[str] = field(default_factory=list)
    index: int | None = None
    set_by: str | None = None


@dataclass
class _Watcher:
    sock: socket.socket
    name: str = ""
    room: str | None = None
    last_state: float = field(default_factory=time.monotonic)


class FakeSyncplay:
    def __init__(
        self,
        *,
        persistent: bool = True,
        isolate_rooms: bool = False,
        max_items: int = 250,
        max_chars: int = 10000,
        ping_interval: float = 0.2,
        timeout: float = 3.0,
    ) -> None:
        self.persistent = persistent
        self.isolate_rooms = isolate_rooms
        self.max_items = max_items
        self.max_chars = max_chars
        self.ping_interval = ping_interval
        self.timeout = timeout
        # Called under the server lock with (watcher name, old room) before a `Set.room` moves it.
        self.before_set_room: Callable[[str, str], None] | None = None
        self._lock = threading.RLock()
        self._rooms: dict[str, _Room] = {}
        self._watchers: list[_Watcher] = []
        self._received: dict[str, list[dict]] = {}
        self._closed = threading.Event()
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.address = f"127.0.0.1:{self._listener.getsockname()[1]}"
        for target in (self._accept_loop, self._ping_loop):
            threading.Thread(target=target, daemon=True).start()

    # Inspection and peer actions

    def rooms(self) -> dict[str, list[str]]:
        with self._lock:
            return {
                name: [w.name for w in self._watchers if w.room == name] for name in self._rooms
            }

    def playlist(self, room: str) -> list[str]:
        with self._lock:
            return list(self._rooms[room].playlist)

    def set_playlist(self, room: str, files: list[str], user: str = "peer") -> None:
        with self._lock:
            self._room(room).playlist = list(files)
            self._room(room).set_by = user
            self._send_room(room, _playlist_change(user, files))

    def received(self, name: str) -> list[dict]:
        with self._lock:
            return list(self._received.get(name, []))

    def close(self) -> None:
        self._closed.set()
        with contextlib.suppress(OSError):
            self._listener.close()
        with self._lock:
            for watcher in list(self._watchers):
                _close(watcher.sock)

    # Connections

    def _accept_loop(self) -> None:
        while not self._closed.is_set():
            try:
                sock, _ = self._listener.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(_Watcher(sock),), daemon=True).start()

    def _serve(self, watcher: _Watcher) -> None:
        with contextlib.suppress(OSError, ValueError), watcher.sock.makefile("rb") as lines:
            for line in lines:
                if line.strip():
                    self._handle(watcher, json.loads(line))
        with self._lock:
            self._remove(watcher)

    def _ping_loop(self) -> None:
        while not self._closed.wait(self.ping_interval):
            with self._lock:
                for watcher in [w for w in self._watchers if w.room is not None]:
                    self._send(watcher, _state_ping())
                    if time.monotonic() - watcher.last_state > self.timeout:
                        self._remove(watcher)
                        _close(watcher.sock)

    def _handle(self, watcher: _Watcher, msg: dict[str, Any]) -> None:
        with self._lock:
            if "Hello" in msg:
                self._hello(watcher, msg["Hello"])
            if watcher.room is None:
                return
            self._received[watcher.name].append(msg)
            if "State" in msg:
                watcher.last_state = time.monotonic()
            if "List" in msg:
                self._send(watcher, {"List": self._user_list(watcher)})
            for key, value in (msg.get("Set") or {}).items():
                if key == "room":
                    self._switch_room(watcher, value["name"])
                elif key == "playlistChange":
                    self._set_playlist_by(watcher, value["files"])

    def _hello(self, watcher: _Watcher, hello: dict[str, Any]) -> None:
        watcher.name = self._free_username(hello["username"])
        self._received[watcher.name] = []
        self._watchers.append(watcher)
        self._move(watcher, hello["room"]["name"])
        self._broadcast(watcher, _user_set(watcher, {"joined": True}), skip_self=True)
        self._send_room_state(watcher)
        features = {
            "persistentRooms": self.persistent,
            "maxRoomNameLength": MAX_ROOM_NAME_LENGTH,
            "isolateRooms": self.isolate_rooms,
            "sharedPlaylists": True,
            "readiness": True,
        }
        room = {"name": watcher.room}
        reply = {"username": watcher.name, "room": room, "version": "1.2.255", "features": features}
        self._send(watcher, {"Hello": reply})

    def _switch_room(self, watcher: _Watcher, room: str) -> None:
        if self.before_set_room is not None:
            self.before_set_room(watcher.name, watcher.room)
        if self.isolate_rooms:
            # PublicRoomManager.moveWatcher tells the old room, the mover still in it.
            self._send_room(watcher.room, _user_set(watcher, {"left": True}))
        self._move(watcher, room)
        self._broadcast(watcher, _user_set(watcher, None))
        self._send_room_state(watcher)

    def _set_playlist_by(self, watcher: _Watcher, files: list[str]) -> None:
        room = self._rooms[watcher.room]
        if len(files) > self.max_items or sum(map(len, files)) > self.max_chars:
            self._send(watcher, _playlist_change(watcher.room, room.playlist))
            self._send(watcher, _playlist_index(watcher.room, room.index))
            return
        room.playlist, room.set_by = list(files), watcher.name
        self._send_room(watcher.room, _playlist_change(watcher.name, files))

    def _remove(self, watcher: _Watcher) -> None:
        if watcher not in self._watchers:
            return
        self._broadcast(watcher, _user_set(watcher, {"left": True}))
        self._watchers.remove(watcher)
        old, watcher.room = watcher.room, None
        self._delete_room_if_empty(old)

    # Rooms and messages

    def _free_username(self, name: str) -> str:
        taken = {w.name.lower() for w in self._watchers}
        if name.lower() in taken and name.endswith("_"):
            name = name.rstrip("_") or "_"
        while name.lower() in taken:
            name += "_"
        return name

    def _room(self, name: str) -> _Room:
        return self._rooms.setdefault(name, _Room())

    def _move(self, watcher: _Watcher, room: str) -> None:
        old, watcher.room = watcher.room, room[:MAX_ROOM_NAME_LENGTH]
        self._room(watcher.room)
        if old is not None and old != watcher.room:
            self._delete_room_if_empty(old)

    def _delete_room_if_empty(self, name: str) -> None:
        room = self._rooms.get(name)
        if room is None or (self.persistent and room.playlist):
            return
        if not any(w.room == name for w in self._watchers):
            del self._rooms[name]

    def _send_room_state(self, watcher: _Watcher) -> None:
        room = self._rooms[watcher.room]
        self._send(watcher, _playlist_change(room.set_by, room.playlist))
        self._send(watcher, _playlist_index(room.set_by, room.index))

    def _user_list(self, watcher: _Watcher) -> dict[str, dict[str, dict]]:
        listed: dict[str, dict[str, dict]] = {}
        for other in self._watchers:
            if self.isolate_rooms and other.room != watcher.room:
                continue
            entry = {"position": 0, "file": {}, "controller": False, "isReady": None}
            listed.setdefault(other.room, {})[other.name] = entry
        return listed

    def _broadcast(self, sender: _Watcher, msg: dict, *, skip_self: bool = False) -> None:
        """``RoomManager.broadcast``: every room, or the sender's room with ``isolateRooms``."""
        for watcher in list(self._watchers):
            if skip_self and watcher is sender:
                continue
            if not self.isolate_rooms or watcher.room == sender.room:
                self._send(watcher, msg)

    def _send_room(self, room: str, msg: dict) -> None:
        for watcher in [w for w in self._watchers if w.room == room]:
            self._send(watcher, msg)

    @staticmethod
    def _send(watcher: _Watcher, msg: dict) -> None:
        with contextlib.suppress(OSError):
            watcher.sock.sendall(json.dumps(msg).encode() + b"\r\n")


def _user_set(watcher: _Watcher, event: dict | None) -> dict:
    user: dict[str, Any] = {"room": {"name": watcher.room}}
    if event:
        user["event"] = event
    return {"Set": {"user": {watcher.name: user}}}


def _playlist_change(user: str | None, files: list[str]) -> dict:
    return {"Set": {"playlistChange": {"user": user, "files": list(files)}}}


def _playlist_index(user: str | None, index: int | None) -> dict:
    return {"Set": {"playlistIndex": {"user": user, "index": index}}}


def _state_ping() -> dict:
    playstate = {"position": 0, "paused": True, "doSeek": False, "setBy": None}
    return {
        "State": {
            "ping": {"latencyCalculation": time.time(), "serverRtt": 0},
            "playstate": playstate,
        }
    }


def _close(sock: socket.socket) -> None:
    with contextlib.suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)
    with contextlib.suppress(OSError):
        sock.close()


# Registered under its own name, so that importing it does not shadow the test parameter.
@pytest.fixture(name="fake_syncplay")
def fake_syncplay_fixture() -> Iterator[FakeSyncplay]:
    server = FakeSyncplay()
    yield server
    server.close()

"""Idle Syncplay connections that hold the playlist of one hidden room at a time.

An idle connection joins a room only to read and write its playlist:
it answers every ``State`` ping at once as paused at position 0,
and never sends a file, a readiness or an unpaused state,
so the room's playback is never touched.

It moves between rooms with ``Set.room`` instead of reconnecting.
The server answers a room switch with the mover's own ``Set.user``
naming the new room, and only then with the new room's playlist
(``setWatcherRoom`` and ``sendRoomSwitchMessage`` in Syncplay 1.7.6),
so every ``playlistChange`` before that marker still belongs to the old room.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from konkikai.syncplay.client import SYNCPLAY_COMPAT_VERSION, JsonProtocolConnection

logger = logging.getLogger(__name__)

# The server truncates room names to this length (constants.MAX_ROOM_NAME_LENGTH)
# and answers a rejected playlist with the truncated name as the user.
_SERVER_ROOM_NAME_LENGTH = 35
_FEATURES = {
    "sharedPlaylists": True,
    "chat": False,
    "featureList": True,
    "readiness": False,
    "managedRooms": False,
    "persistentRooms": True,
    "setOthersReadiness": False,
    "uiMode": "konkikai",
}
_IDLE_PLAYSTATE = {"position": 0, "paused": True, "doSeek": False}
_JOIN_TIMEOUT_S = 2.0

# Where the connection stands with respect to its target room.
_HOPPING = "hopping"  # `Set.room` sent, the marker not seen yet
_JOINING = "joining"  # the next playlist belongs to the target
_HELD = "held"


def _server_room_name(room: str) -> str:
    return room[:_SERVER_ROOM_NAME_LENGTH]


class IdleConnection:
    """One Syncplay connection that holds the playlist of one room at a time.

    All state is guarded by one lock; callbacks run on the receive thread outside it.
    """

    def __init__(
        self,
        server: str,
        name: str,
        *,
        on_playlist: Callable[[str, list[str], str | None], None],
        on_rejected: Callable[[str], None],
        on_lost: Callable[[], None] | None = None,
        on_members: Callable[[], None] | None = None,
    ) -> None:
        self._server = server
        self._name = name
        self._on_playlist = on_playlist
        self._on_rejected = on_rejected
        self._on_lost = on_lost
        self._on_members = on_members
        self._lock = threading.Lock()
        self._changed = threading.Condition(self._lock)
        self._conn: JsonProtocolConnection | None = None
        self._thread: threading.Thread | None = None
        self._stopped = False
        self._phase = _JOINING
        self._target: str | None = None
        self._room: str | None = None
        self._playlist: list[str] | None = None
        self._confirmed: list[str] | None = None
        self._user: str | None = None
        self._members: set[str] = set()
        # A hop cleared a non-empty member set; reported from the receive thread at the marker.
        self._members_cleared = False
        # The join playlist, held back until the Hello reply names the connection.
        self._pending_join: dict[str, Any] | None = None

    @property
    def room(self) -> str | None:
        """The room whose playlist is held; ``None`` while joining or hopping."""
        with self._lock:
            return self._room

    @property
    def target(self) -> str | None:
        with self._lock:
            return self._target

    @property
    def playlist(self) -> list[str] | None:
        """The held playlist, including an optimistic ``set_playlist``."""
        with self._lock:
            return None if self._playlist is None else list(self._playlist)

    @property
    def confirmed(self) -> list[str] | None:
        """The held room's playlist as the server last sent it."""
        with self._lock:
            return None if self._confirmed is None else list(self._confirmed)

    @property
    def user(self) -> str | None:
        """The name the server assigned, which may carry appended ``_``."""
        with self._lock:
            return self._user

    @property
    def members(self) -> list[str]:
        with self._lock:
            return sorted(self._members)

    def start(self, room: str) -> None:
        """Connect and join ``room``; raises ``OSError`` when the server is unreachable."""
        with self._lock:
            if self._conn is not None or self._stopped:
                raise RuntimeError("an idle connection starts once")
            self._target = room
            self._phase = _JOINING
            conn = JsonProtocolConnection(self._server)
            hello = {
                "username": self._name,
                "room": {"name": room},
                "version": "1.2.255",
                "realversion": SYNCPLAY_COMPAT_VERSION,
                "features": dict(_FEATURES),
            }
            try:
                conn.send({"Hello": hello})
            except OSError:
                conn.close()
                raise
            self._conn = conn
            logger.debug("idle connection %s joins %s on %s", self._name, room, self._server)
            self._thread = threading.Thread(
                target=self._receive_loop, args=(conn,), name="subplaylists-idle", daemon=True
            )
            self._thread.start()

    def hop(self, room: str) -> None:
        """Move to ``room``; its playlist is held once the server confirmed the switch."""
        with self._lock:
            if self._conn is None or self._stopped:
                raise RuntimeError("the idle connection is not running")
            if room == self._target:
                return
            self._target = room
            self._room = None
            self._playlist = None
            self._confirmed = None
            self._phase = _HOPPING
            self._members_cleared = self._members_cleared or bool(self._members)
            self._members.clear()
            logger.debug("idle connection %s hops to %s", self._user or self._name, room)
            # Sent under the lock, so that no `set_playlist` for the old room can follow it.
            self._conn.send({"Set": {"room": {"name": room}}})

    def wait_ready(self, room: str, timeout: float) -> list[str] | None:
        """Block until ``room`` is held and return its playlist, ``None`` on timeout or stop."""
        deadline = time.monotonic() + timeout
        with self._lock:
            while self._room != room or self._playlist is None:
                remaining = deadline - time.monotonic()
                if self._stopped or remaining <= 0:
                    return None
                self._changed.wait(remaining)
            return list(self._playlist)

    def set_playlist(self, files: list[str]) -> None:
        """Send ``files`` as the held room's playlist and adopt them at once."""
        with self._lock:
            if self._conn is None or self._room is None:
                raise RuntimeError("no room is held")
            # Sent under the lock, so that a concurrent `hop` cannot redirect it.
            self._conn.send({"Set": {"playlistChange": {"files": list(files)}}})
            self._playlist = list(files)

    def stop(self) -> None:
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            conn, thread = self._conn, self._thread
            self._changed.notify_all()
        if conn is not None:
            conn.close()
        if thread is not None and thread is not threading.current_thread():
            thread.join(_JOIN_TIMEOUT_S)

    # Receive thread

    def _receive_loop(self, conn: JsonProtocolConnection) -> None:
        while True:
            try:
                msg = conn.recv()
            except OSError, ValueError:
                break
            if self._is_stopped():
                return
            if not isinstance(msg, dict):
                continue
            try:
                self._handle(conn, msg)
            except OSError:
                break
            except Exception:
                logger.exception("idle connection failed to handle %s", list(msg))
        self._lose(conn)

    def _lose(self, conn: JsonProtocolConnection) -> None:
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            self._changed.notify_all()
        conn.close()
        logger.info("idle connection to %s (%s) lost", self._server, self._target)
        if self._on_lost is not None:
            self._on_lost()

    def _is_stopped(self) -> bool:
        with self._lock:
            return self._stopped

    def _handle(self, conn: JsonProtocolConnection, msg: dict[str, Any]) -> None:
        if isinstance(state := msg.get("State"), dict):
            conn.send(_state_reply(state))
        if isinstance(hello := msg.get("Hello"), dict):
            with self._lock:
                self._user = hello.get("username") or self._name
                pending, self._pending_join = self._pending_join, None
            if pending is not None:
                self._handle_playlist(conn, pending)
        if isinstance(listed := msg.get("List"), dict):
            self._handle_list(listed)
        if isinstance(error := msg.get("Error"), dict):
            logger.warning("Syncplay server error on an idle connection: %s", error)
        settings = msg.get("Set")
        if not isinstance(settings, dict):
            return
        if isinstance(users := settings.get("user"), dict):
            self._handle_users(users)
        if isinstance(change := settings.get("playlistChange"), dict):
            self._handle_playlist(conn, change)

    def _handle_playlist(self, conn: JsonProtocolConnection, change: dict[str, Any]) -> None:
        files = [str(f) for f in change.get("files") or []]
        user = change.get("user")
        with self._lock:
            if self._phase == _HOPPING:
                return
            joined = self._phase == _JOINING
            if joined and self._user is None:
                # Syncplay sends the join playlist before the Hello reply (`addWatcher`):
                # the room counts as held once the server-assigned name is known.
                self._pending_join = change
                return
            if joined:
                self._phase = _HELD
                self._room = self._target
            room = self._room
            rejected = not joined and user == _server_room_name(room)
            self._playlist = list(files)
            self._confirmed = list(files)
            self._changed.notify_all()
            if joined:
                # The answer follows this playlist, so it lists the members of the held room.
                conn.send({"List": None})
        if rejected:
            self._on_rejected(room)
        else:
            self._on_playlist(room, files, user)

    def _handle_users(self, users: dict[str, Any]) -> None:
        changed = False
        with self._lock:
            for name, info in users.items():
                info = info if isinstance(info, dict) else {}
                room_name = (info.get("room") or {}).get("name")
                event = info.get("event") or {}
                if self._is_hop_marker(name, room_name, event):
                    self._phase = _JOINING
                    changed = changed or self._members_cleared
                    self._members_cleared = False
                    continue
                if self._room is None:
                    continue
                before = len(self._members)
                if event.get("left") or room_name != _server_room_name(self._room):
                    self._members.discard(name)
                else:
                    self._members.add(name)
                changed = changed or len(self._members) != before
        if changed:
            self._notify_members()

    def _is_hop_marker(self, name: str, room_name: object, event: dict) -> bool:
        """The server's ``Set.user`` for our own room switch; a leave notice carries an event."""
        return (
            self._phase == _HOPPING
            and name == self._user
            and not event
            and room_name == _server_room_name(self._target)
        )

    def _handle_list(self, listed: dict[str, Any]) -> None:
        with self._lock:
            if self._room is None:
                return
            members = set(listed.get(_server_room_name(self._room)) or {})
            if members == self._members:
                return
            self._members = members
        self._notify_members()

    def _notify_members(self) -> None:
        with self._lock:
            logger.debug("members of %s: %s", self._room, sorted(self._members))
        if self._on_members is not None:
            self._on_members()


def _state_reply(state: dict[str, Any]) -> dict[str, Any]:
    """Answer a ping as paused at 0, bouncing a server ignoringOnTheFly like the main client."""
    server_ping = state.get("ping") or {}
    ping: dict[str, Any] = {
        "clientLatencyCalculation": time.time(),
        "clientRtt": server_ping.get("serverRtt") or 0,
    }
    if "latencyCalculation" in server_ping:
        ping["latencyCalculation"] = server_ping["latencyCalculation"]
    reply: dict[str, Any] = {"playstate": dict(_IDLE_PLAYSTATE), "ping": ping}
    ignoring = state.get("ignoringOnTheFly") or {}
    if "server" in ignoring:
        reply["ignoringOnTheFly"] = {"server": ignoring["server"]}
    return {"State": reply}

"""The sub-playlists of the joined room: the metadata connection, the sub-room connections,
and the actions of ``POST /api/subplaylists``.

Once the main connection has settled in room ``R``, one idle connection holds ``R_knk``,
and one holds each sub-room ``R_<id>`` listed there,
for as long as konkikai stays in ``R``.
A lost connection is reopened by the next tick.
The connection of a list that is no longer listed is closed, unless an action holds it.

Locking: ``_lock`` guards the manager's state and is only held briefly.
It is never held while calling into the main connection's log, ``notifications.publish``,
``playlist_displays``, or while starting, stopping or waiting for a connection,
so that the idle connections' callbacks, which take it, never wait on a blocked thread.
Read-modify-write actions hold a per-room lock instead, which no callback takes.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass, field
from typing import Any, TypeVar

import konkikai
from konkikai.subplaylists import entries
from konkikai.subplaylists.idle import IdleConnection
from konkikai.subplaylists.metadata import (
    ForeignMetadata,
    Metadata,
    PlayedRule,
    SubList,
    format_lines,
    meta_room,
    new_id,
    parse,
    rooms_fit,
    sub_room,
    valid_name,
)
from konkikai.syncplay.own_writes import OwnWrites
from konkikai.syncplay.playlist_diff import diff_playlists
from konkikai.syncplay.playlist_markers import is_marker
from konkikai.syncplay.playlist_ops import apply_ops, normalize_playlist

logger = logging.getLogger(__name__)

SUPERVISOR_INTERVAL_S = 1.0
SETTLE_FALLBACK_S = 10.0
LOAD_TIMEOUT_S = 5.0
# A turn of the played move lasts the base plus a second per sub-playlist holding the entry.
# The base covers the played tracker's tick as skew between the hosts
# plus the round trip of the previous turn's echo.
PLAYED_SLOT_BASE_S = 4.0
PLAYED_SLOT_PER_LIST_S = 1.0

DEFAULT_MAX_ROOM_NAME_LENGTH = 35
# Syncplay 1.7.6's default; the server announces its own as the feature `maxUsernameLength`.
DEFAULT_MAX_USERNAME_LENGTH = 16
TOPIC = "subplaylists"
_ID_RE = re.compile(r"^\d{3}$")

T = TypeVar("T")


class SubplaylistError(Exception):
    """An action failed with an HTTP ``status`` and the ``error`` of its JSON answer."""

    def __init__(self, status: int, error: str) -> None:
        super().__init__(error)
        self.status = status
        self.error = error


class SubplaylistUnavailable(SubplaylistError):
    """A sub-room could not be connected within ``LOAD_TIMEOUT_S``."""

    def __init__(self) -> None:
        super().__init__(503, "subplaylist_unavailable")


@dataclass(frozen=True)
class _Target:
    """The main connection and the room whose sub-playlists are connected."""

    main: Any
    server: str
    room: str
    name: str
    max_name_length: int = field(default=DEFAULT_MAX_USERNAME_LENGTH, compare=False)
    # Set once the manager leaves the room, to end the waits of played moves for it.
    left: threading.Event = field(default_factory=threading.Event, compare=False)


@dataclass(eq=False)
class _Pooled:
    """A sub-room connection and the list it holds."""

    list_id: str
    conn: Any = None
    busy: int = 0
    # The last playlist the server sent for `seen_room` on this connection, to log edits against.
    seen_room: str | None = None
    seen_files: list[str] | None = None
    # Own writes whose echo has not arrived yet, oldest first.
    # The latest of them is the base of the next read-modify-write,
    # as the echo of an older one sets the connection's playlist back.
    pending: list[list[str]] = field(default_factory=list)
    # Those of `pending` that log a line of their own, so that their echo logs no diff.
    quiet: list[list[str]] = field(default_factory=list)
    # Who made the own writes, to log their echoes. Unlike `pending`, a peer's change leaves it alone,
    # as the echoes still follow. A failed write stays in it, as its connection is broken anyway.
    authors: OwnWrites = field(default_factory=OwnWrites)

    def latest(self) -> list[str] | None:
        return list(self.pending[-1]) if self.pending else self.conn.playlist


@dataclass
class _Held:
    """A sub-room held for an action, with its latest playlist."""

    manager: SubplaylistManager
    entry: _Pooled
    files: list[str] = field(default_factory=list)
    actor: str | None = None

    def write(self, files: list[str], *, quiet: bool = False) -> None:
        self.manager._write(self.entry, files, quiet=quiet, actor=self.actor)
        self.files = list(files)


def _live_main() -> Any:
    return konkikai.syncplay_connection


_IDLE_SUFFIX = re.compile(r"\.knk\d*_*$")


def _idle_name(target: _Target, list_id: str = "") -> str:
    """The user name of an idle connection: ``<name>.knk`` in ``R_knk``, ``<name>.knk<id>`` in ``R_<id>``.

    The configured name is shortened so that the server's name limit keeps the suffix.
    The server still appends ``_`` while the name is taken.
    """
    suffix = f".knk{list_id}"
    return target.name[: max(target.max_name_length - len(suffix), 1)] + suffix


def _editor(user: str | None) -> str:
    """The name of whoever changed a sub-room, without the idle connections' suffixes."""
    return _IDLE_SUFFIX.sub("", user) if user else "Someone"


def _label(entry: str) -> str:
    if is_marker(entry):
        return entry.strip()
    return repr(entry.strip().replace("\\", "/").rstrip("/").rsplit("/", 1)[-1])


def _change_lines(editor: str, name: str, previous: list[str], files: list[str]) -> list[str]:
    diff = diff_playlists(previous, files)
    lines = []
    for verb, items, preposition in (
        ("removed", diff.removed, "from"),
        ("added", diff.added, "to"),
        ("moved", [move.entry for move in diff.moved], "in"),
    ):
        if len(items) == 1:
            lines.append(f"{editor} {verb} {_label(items[0])} {preposition} {name!r}")
        elif items:
            lines.append(f"{editor} {verb} {len(items)} items {preposition} {name!r}")
    return lines


# A pool entry's list id, connection and latest own write, copied under the lock.
_Contents = tuple[str, Any, list[str] | None]


def _held(room: str | None, pool: list[_Contents]) -> dict[str, list[str]]:
    """The playlists of the pool entries whose connection holds their sub-room of ``room``."""
    held = {}
    for list_id, conn, pending in pool:
        files = pending if pending is not None else conn.playlist
        if room is not None and conn.room == sub_room(room, list_id) and files is not None:
            held[list_id] = files
    return held


def _percent(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 < value <= 100:
        raise SubplaylistError(400, "invalid_value")
    return float(value)


def _checked_name(name: object) -> str:
    clean = valid_name(name) if isinstance(name, str) else None
    if clean is None:
        raise SubplaylistError(400, "invalid_name")
    return clean


def _index_of(meta: Metadata, list_id: str) -> int:
    for index, item in enumerate(meta.lists):
        if item.id == list_id:
            return index
    raise SubplaylistError(404, "unknown_list")


class SubplaylistManager:
    def __init__(
        self,
        *,
        main: Callable[[], Any] = _live_main,
        connect: Callable[..., IdleConnection] = IdleConnection,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], object] | None = None,
    ) -> None:
        self._main = main
        self._connect = connect
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._meta_lock = threading.Lock()
        self._room_locks: dict[str, threading.Lock] = {}
        self._played_lock = threading.Lock()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None
        # The main connection seen last, since when, for the settle fallback,
        # and whether it has settled since: an item change unsettles it again for a while.
        self._pending: tuple | None = None
        self._pending_since = 0.0
        self._pending_settled = False
        self._target: _Target | None = None
        self._state = "off"
        self._reason: str | None = None
        self._persistent = True
        self._max_length = DEFAULT_MAX_ROOM_NAME_LENGTH
        self._meta_conn: Any = None
        self._meta = Metadata([], PlayedRule(), False)
        self._meta_files: list[str] = []
        # Own metadata writes whose echo has not arrived yet, oldest first.
        self._meta_pending: list[list[str]] = []
        self._pool: list[_Pooled] = []
        # Names by list id for log messages, including lists deleted since the room was joined.
        # Replaced as a whole, never changed in place, see `_describe_room`.
        self._known_names: dict[str, str] = {}

    # Lifecycle

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="subplaylists", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopping.set()
        if self._thread is not None:
            self._thread.join(SUPERVISOR_INTERVAL_S * 2)
        with self._lock:
            closing = self._reset_locked(None)
        self._close(closing)

    def _run(self) -> None:
        while not self._stopping.wait(SUPERVISOR_INTERVAL_S):
            try:
                self.tick()
            except Exception:
                logger.exception("sub-playlist supervisor failed")

    def tick(self) -> None:
        """Follow the main connection's room and keep the connections that are needed."""
        now = self._clock()
        target, max_length, persistent = self._observe_main(now)
        with self._lock:
            changed = target != self._target
            closing = self._reset_locked(target) if changed else []
            if changed:
                logger.debug(
                    "following room %r on %s (max name length %d, persistent rooms %s)",
                    target and target.room,
                    target and target.server,
                    max_length,
                    persistent,
                )
            if changed and target is not None:
                self._max_length, self._persistent = max_length, persistent
                if rooms_fit(target.room, max_length):
                    self._state = "connecting"
                else:
                    self._state, self._reason = "disabled", "room_name_too_long"
            if self._target is None or self._reason == "room_name_too_long":
                missing: set[str] = set()
                open_meta = False
            else:
                closing += self._close_unlisted_locked()
                missing = self._needed_locked() - {entry.list_id for entry in self._pool}
                open_meta = self._meta_conn is None
        self._close(closing)
        if open_meta:
            self._open_meta(target)
        for list_id in sorted(missing):
            self._open_quietly(list_id)
        if changed or closing:
            self._notify()

    def _observe_main(self, now: float) -> tuple[_Target | None, int, bool]:
        """The target room once the main connection settled there, and the server's limits.

        Called without the manager's lock, as the main connection takes its own.
        """
        main = self._main()
        if main is None or not main.connected or not (main.room or "").strip():
            self._pending = None
            return None, DEFAULT_MAX_ROOM_NAME_LENGTH, True
        key = (main, main.server, main.room, main.original_name)
        if key != self._pending:
            self._pending, self._pending_since, self._pending_settled = key, now, False
        if not (
            self._pending_settled
            or main.is_settled()
            or now - self._pending_since >= SETTLE_FALLBACK_S
        ):
            return None, DEFAULT_MAX_ROOM_NAME_LENGTH, True
        self._pending_settled = True
        return (
            _Target(
                main,
                main.server,
                main.room,
                main.original_name,
                main.server_feature("maxUsernameLength", DEFAULT_MAX_USERNAME_LENGTH),
            ),
            main.server_feature("maxRoomNameLength", DEFAULT_MAX_ROOM_NAME_LENGTH),
            bool(main.server_feature("persistentRooms", False)),
        )

    def _reset_locked(self, target: _Target | None) -> list[Any]:
        """Forget everything about the previous room; returns the connections to close."""
        closing = [entry.conn for entry in self._pool]
        if self._target is not None:
            self._target.left.set()
        if self._meta_conn is not None:
            closing.append(self._meta_conn)
        self._target = target
        self._state, self._reason = "off", None
        self._persistent, self._max_length = True, DEFAULT_MAX_ROOM_NAME_LENGTH
        self._meta_conn = None
        self._meta = Metadata([], PlayedRule(), False)
        self._meta_files = []
        self._meta_pending = []
        self._pool = []
        self._known_names = {}
        return closing

    def _close_unlisted_locked(self) -> list[Any]:
        """Take the connections of lists no longer listed out of the pool, unless an action holds them.

        Tested against the metadata rather than ``_needed_locked``,
        which is empty while a lost metadata connection reconnects.
        """
        listed = {item.id for item in self._meta.lists}
        closing = []
        for entry in list(self._pool):
            if entry.list_id not in listed and not entry.busy:
                logger.debug(
                    "closing the connection of unlisted sub-playlist %s",
                    self._describe_list(entry.list_id),
                )
                self._pool.remove(entry)
                closing.append(entry.conn)
        return closing

    def _needed_locked(self) -> set[str]:
        """Lists that must be connected: every listed one while the state is ``ready``."""
        if self._state != "ready":
            return set()
        return {item.id for item in self._meta.lists}

    @staticmethod
    def _close(conns: list[Any]) -> None:
        for conn in conns:
            conn.stop()

    @staticmethod
    def _notify() -> None:
        from konkikai.web import events

        events.get_hub().notify(TOPIC)

    def own_name(self) -> str | None:
        """Our own name in the room, ``None`` while no room's sub-playlists are connected."""
        with self._lock:
            return self._target.name if self._target is not None else None

    def _log(self, line: str, actor: str | None = None) -> None:
        """Log what was done, such as ``Created ...``, after the name of the ``actor`` if there is one."""
        if actor is not None:
            line = f"{actor} {line[0].lower()}{line[1:]}"
        with self._lock:
            main = self._target.main if self._target is not None else None
        if main is not None:
            main.add_log_line(line)

    def _describe_room(self, room: str) -> str:
        """The quoted room name for log messages, with the sub-playlist's name if it has one.

        Takes no lock, as callers hold the manager's or an idle connection's.
        """
        target, names = self._target, self._known_names
        if target is not None:
            if room == meta_room(target.room):
                return f"{room!r} (sub-playlist metadata)"
            for list_id, name in names.items():
                if room == sub_room(target.room, list_id):
                    return f"{room!r} ({name!r})"
        return repr(room)

    def _describe_list(self, list_id: str) -> str:
        """``_describe_room`` for the sub-room of a list."""
        target = self._target
        if target is None:
            return repr(list_id)
        return self._describe_room(sub_room(target.room, list_id))

    # The metadata room

    def _open_meta(self, target: _Target) -> None:
        logger.debug("connecting room %s", self._describe_room(meta_room(target.room)))
        conn = self._connect(
            target.server,
            _idle_name(target),
            on_playlist=lambda _room, files, _user: self._on_meta_playlist(conn, files),
            on_rejected=lambda _room: self._on_meta_rejected(conn),
            on_lost=lambda: self._on_meta_lost(conn),
            describe_room=self._describe_room,
        )
        with self._lock:
            if self._target != target or self._meta_conn is not None:
                return
            self._meta_conn = conn
            # Echoes of writes made on an earlier connection may never come.
            self._meta_pending = []
        try:
            conn.start(meta_room(target.room))
        except OSError as e:
            logger.warning(
                "could not connect room %s: %s", self._describe_room(meta_room(target.room)), e
            )
            with self._lock:
                if self._meta_conn is conn:
                    self._meta_conn = None
            conn.stop()

    def _on_meta_playlist(self, conn: Any, files: list[str]) -> None:
        with self._lock:
            if conn is not self._meta_conn:
                return
            if files in self._meta_pending:
                # The echo of an own write: a later own write is newer still.
                del self._meta_pending[: self._meta_pending.index(files) + 1]
                if self._meta_pending:
                    logger.debug("metadata echo; %d own writes pending", len(self._meta_pending))
                    return
            else:
                if self._meta_pending:
                    logger.debug("metadata changed by someone else; dropping own pending writes")
                self._meta_pending = []
            self._apply_meta_locked(files)
        self._notify()

    def _on_meta_rejected(self, conn: Any) -> None:
        logger.warning("the server rejected a change of the sub-playlist metadata")
        self._on_meta_playlist(conn, conn.confirmed or [])

    def _on_meta_lost(self, conn: Any) -> None:
        with self._lock:
            if conn is not self._meta_conn:
                return
            logger.debug("lost the metadata room connection")
            self._meta_conn = None
            self._meta_pending = []
            if self._state == "ready":
                self._state = "connecting"
        self._notify()

    def _apply_meta_locked(self, files: list[str]) -> None:
        self._meta_files = list(files)
        try:
            self._meta = parse(files)
        except ForeignMetadata:
            logger.debug("metadata room holds something else: %r", files[:1])
            self._meta = Metadata([], PlayedRule(), False)
            self._state, self._reason = "disabled", "metadata_foreign"
            return
        self._known_names = self._known_names | {item.id: item.name for item in self._meta.lists}
        logger.debug(
            "metadata: lists %s, played rule %s",
            [f"{item.id} {item.name}" for item in self._meta.lists],
            self._meta.rule,
        )
        self._state, self._reason = "ready", None

    def _edit_meta(self, edit: Callable[[Metadata], T]) -> T:
        """Apply ``edit`` to the latest metadata and write the result."""
        with self._meta_lock:
            with self._lock:
                self._require_ready_locked()
                conn = self._meta_conn
                # Not the connection's playlist, which an echo of an older own write can set back.
                files = list(self._meta_files)
            try:
                meta = parse(files)
            except ForeignMetadata:
                raise SubplaylistError(409, "unavailable") from None
            result = edit(meta)
            lines = format_lines(meta)
            with self._lock:
                if conn is not self._meta_conn:
                    raise SubplaylistError(409, "unavailable")
                logger.debug("writing the metadata: %s", lines)
                self._meta_pending.append(lines)
                self._apply_meta_locked(lines)
            try:
                conn.set_playlist(lines)
            except (OSError, RuntimeError) as e:
                logger.warning("could not write the sub-playlist metadata: %s", e)
                self._roll_back_meta(conn, files, lines)
                raise SubplaylistError(409, "unavailable") from None
        self._notify()
        return result

    def _roll_back_meta(self, conn: Any, files: list[str], lines: list[str]) -> None:
        """Undo the local adoption of ``lines`` whose write failed, unless the server has spoken since."""
        with self._lock:
            if conn is not self._meta_conn or lines not in self._meta_pending:
                return
            pending = self._meta_pending
            del pending[len(pending) - 1 - pending[::-1].index(lines)]
            if self._meta_files == lines:
                self._apply_meta_locked(files)

    def _require_ready_locked(self) -> None:
        if self._state != "ready" or self._meta_conn is None:
            raise SubplaylistError(409, "unavailable")

    def _listed(self, list_id: object) -> SubList:
        with self._lock:
            self._require_ready_locked()
            for item in self._meta.lists:
                if item.id == list_id:
                    return item
        raise SubplaylistError(404, "unknown_list")

    # The connection pool

    def _acquire_locked(self, list_id: str) -> tuple[_Pooled, str | None]:
        """The connection holding the list, or a new one.

        Returns the connection and what still has to happen outside the lock: ``start`` or nothing.
        """
        for entry in self._pool:
            if entry.list_id == list_id:
                return entry, None
        entry = _Pooled(list_id)
        entry.conn = self._connect(
            self._target.server,
            _idle_name(self._target, list_id),
            on_playlist=lambda room, files, user: self._on_sub_playlist(entry, room, files, user),
            on_rejected=lambda room: self._on_sub_rejected(entry, room),
            on_lost=lambda: self._on_sub_lost(entry),
            describe_room=self._describe_room,
        )
        self._pool.append(entry)
        return entry, "start"

    def _activate(self, entry: _Pooled, action: str | None, room: str) -> None:
        if action == "start":
            logger.debug("starting a connection to sub-room %s", self._describe_room(room))
            try:
                entry.conn.start(room)
            except (OSError, RuntimeError) as e:
                logger.warning("could not connect sub-room %s: %s", self._describe_room(room), e)
                self._drop_entry(entry)
                raise SubplaylistUnavailable from None

    def _drop_entry(self, entry: _Pooled) -> None:
        """Take a broken connection out of the pool and close it."""
        with self._lock:
            if entry in self._pool:
                self._pool.remove(entry)
        entry.conn.stop()

    def _open_quietly(self, list_id: str) -> None:
        """Connect a listed list without waiting for its playlist."""
        with self._lock:
            if list_id not in self._needed_locked():
                return
            entry, action = self._acquire_locked(list_id)
            room = sub_room(self._target.room, list_id)
        with suppress(SubplaylistUnavailable):
            self._activate(entry, action, room)
        self._notify()

    def _room_lock(self, room: str) -> threading.Lock:
        with self._lock:
            return self._room_locks.setdefault(room, threading.Lock())

    @contextmanager
    def _editing(
        self, list_id: str, expected: _Target | None = None, *, actor: str | None = None
    ) -> Iterator[_Held]:
        """Hold the list's sub-room for a read-modify-write against its latest playlist.

        The room log names the ``actor`` for the writes.
        Raises ``SubplaylistUnavailable`` when the room is not held within ``LOAD_TIMEOUT_S``,
        and ``SubplaylistError(409)`` when the manager is not in the ``expected`` room.
        """
        with self._lock:
            self._require_ready_locked()
            target = self._target
            if expected is not None and target is not expected:
                raise SubplaylistError(409, "unavailable")
            room = sub_room(target.room, list_id)
        with self._room_lock(room):
            with self._lock:
                self._require_ready_locked()
                if self._target is not target:
                    raise SubplaylistError(409, "unavailable")
                entry, action = self._acquire_locked(list_id)
                entry.busy += 1
            try:
                self._activate(entry, action, room)
                if entry.conn.wait_ready(room, LOAD_TIMEOUT_S) is None:
                    raise SubplaylistUnavailable
                with self._lock:
                    files = entry.latest()
                yield _Held(self, entry, files, actor)
            finally:
                with self._lock:
                    entry.busy -= 1

    def _write(
        self, entry: _Pooled, files: list[str], *, quiet: bool = False, actor: str | None = None
    ) -> None:
        logger.debug(
            "writing sub-playlist %s: %d lines%s",
            self._describe_list(entry.list_id),
            len(files),
            " (quiet)" if quiet else "",
        )
        record = list(files)
        with self._lock:
            # Before sending, as the echo can arrive before `set_playlist` returns.
            entry.pending.append(record)
            entry.authors.add(record, actor)
            if quiet:
                entry.quiet.append(record)
        try:
            entry.conn.set_playlist(files)
        except (OSError, RuntimeError) as e:
            logger.warning("could not write sub-room %s: %s", self._describe_list(entry.list_id), e)
            with self._lock:
                entry.pending = [p for p in entry.pending if p is not record]
                entry.quiet = [p for p in entry.quiet if p is not record]
            raise SubplaylistUnavailable from None
        self._notify()

    def _load(self, list_id: str) -> list[str]:
        """The list's latest playlist, waiting for its sub-room while it connects."""
        with self._editing(list_id) as held:
            return held.files

    def _close_list(self, list_id: str) -> None:
        with self._lock:
            closing = [entry for entry in self._pool if entry.list_id == list_id]
            for entry in closing:
                self._pool.remove(entry)
        self._close([entry.conn for entry in closing])

    def _on_sub_playlist(
        self, entry: _Pooled, room: str, files: list[str], user: str | None
    ) -> None:
        lines: list[str] = []
        with self._lock:
            if entry not in self._pool or self._target is None:
                return
            previous = entry.seen_files if entry.seen_room == room else None
            entry.seen_room, entry.seen_files = room, list(files)
            quiet = False
            if files in entry.pending:
                echoed = entry.pending.index(files)
                quiet = any(record is entry.pending[echoed] for record in entry.quiet)
                del entry.pending[: echoed + 1]
            else:
                # Someone else's change, which the server applied before the own writes.
                logger.debug(
                    "sub-room %s changed by %s: %d lines, dropping %d pending own writes",
                    self._describe_room(room),
                    user or "the server",
                    len(files),
                    len(entry.pending),
                )
                entry.pending.clear()
            entry.quiet = [r for r in entry.quiet if any(r is p for p in entry.pending)]
            # By user as well, as a peer may have made the same change.
            actor = entry.authors.take(files) if user == entry.conn.user else None
            name = self._name_of_room_locked(room)
            if previous is not None and name is not None and not quiet:
                lines = _change_lines(actor or _editor(user), name, previous, files)
            main = self._target.main
        for line in lines:
            main.add_log_line(line)
        self._notify()

    def _on_sub_rejected(self, entry: _Pooled, room: str) -> None:
        from konkikai.web import notifications

        with self._lock:
            if entry not in self._pool or self._target is None:
                return
            name = self._name_of_room_locked(room) or room
            main = self._target.main
            # The connection holds the server's playlist again.
            entry.pending.clear()
            entry.quiet.clear()
            entry.authors.drop_oldest()
        line = (
            f"The server rejected the change of sub-playlist {name!r},"
            " probably because the playlist is too long"
        )
        main.add_log_line(line)
        notifications.publish(
            "playlist_rejected",
            {"room": room, "message": line},
            ttl_s=notifications.PLAYLIST_REJECTED_TTL_S,
        )
        self._notify()

    def _on_sub_lost(self, entry: _Pooled) -> None:
        with self._lock:
            if entry not in self._pool:
                return
            logger.debug(
                "lost the connection of sub-playlist %s", self._describe_list(entry.list_id)
            )
            self._pool.remove(entry)
        self._notify()

    def _name_of_room_locked(self, room: str) -> str | None:
        if self._target is None:
            return None
        for item in self._meta.lists:
            if sub_room(self._target.room, item.id) == room:
                return item.name
        return None

    # Snapshot and ranking

    def snapshot(self) -> dict:
        from konkikai.media.parse import playlist_displays

        with self._lock:
            room, listed, pool = self._contents_locked()
            out = {
                "state": self._state,
                "reason": self._reason,
                "room": room,
                "persistent": self._persistent,
                "max_room_name_length": self._max_length,
                "has_metadata": bool(self._meta_files),
                "lists": [{"id": item.id, "name": item.name} for item in self._meta.lists],
                "played_rule": {
                    "position_percent": self._meta.rule.position_percent,
                    "played_percent": self._meta.rule.played_percent,
                },
            }
        held = _held(room, pool)
        out["contents"] = {
            list_id: {"playlist": files, "displays": playlist_displays(files)}
            for list_id, files in held.items()
        }
        out["loading"] = sorted(listed - held.keys())
        return out

    def _contents_locked(self) -> tuple[str | None, set[str], list[_Contents]]:
        """The target room, the listed ids and the pool entries of listed lists, for ``_held``."""
        room = self._target.room if self._target is not None else None
        listed = {item.id for item in self._meta.lists}
        pool = [
            (entry.list_id, entry.conn, list(entry.pending[-1]) if entry.pending else None)
            for entry in self._pool
            if entry.list_id in listed
        ]
        return room, listed, pool

    def played_rule(self) -> PlayedRule:
        with self._lock:
            return self._meta.rule

    def konkikai_members(self) -> list[str]:
        """The members of the metadata room, which are the konkikai instances in the room."""
        conn = self._meta_conn
        return [] if conn is None else sorted(conn.members, key=str.casefold)

    def own_rank(self) -> int:
        """This instance's turn in the played move; 0 while its name is not listed yet."""
        conn = self._meta_conn
        members = self.konkikai_members()
        user = None if conn is None else conn.user
        return members.index(user) if user in members else 0

    @staticmethod
    def played_slot_s(holders: int) -> float:
        """The time each turn of the played move gets, longer than a pass over the ``holders``."""
        return PLAYED_SLOT_BASE_S + PLAYED_SLOT_PER_LIST_S * holders

    def _holders(self, entry: str) -> int:
        """The listed sub-playlists holding ``entry`` outside their played section.

        A list whose contents are not held yet counts as holding it.
        The lists are scanned outside the lock, as ``snapshot`` does.
        """
        with self._lock:
            room, listed, pool = self._contents_locked()
        held = _held(room, pool)
        unheld = len(listed - held.keys())
        return unheld + sum(
            entries.move_to_played(files, entry) is not None for files in held.values()
        )

    # The played move

    def mark_played(self, entry: str) -> None:
        """Move ``entry`` into the played section of every sub-playlist holding it, in this host's turn.

        Every konkikai whose mpv met the played rule calls this;
        the turns keep them from writing a sub-room at the same time,
        and as the move is idempotent, a later turn finds the work done.
        """
        with self._lock:
            if self._state != "ready" or not self._meta.lists:
                return
            target = self._target
        holders = self._holders(entry)
        if not holders:
            logger.debug("played move of %r: no sub-playlist holds it", entry)
            return
        threading.Thread(
            target=self._played_turn,
            args=(target, entry, holders),
            name="subplaylists-played",
            daemon=True,
        ).start()

    def _played_turn(self, target: _Target, entry: str, holders: int) -> None:
        delay = self.own_rank() * self.played_slot_s(holders)
        logger.debug("played move of %r in %.1f s (rank %d)", entry, delay, self.own_rank())
        if delay > 0:
            if self._sleep is None:
                target.left.wait(delay)
            else:
                self._sleep(delay)
        with self._lock:
            if self._target is not target or target.left.is_set():
                return
        names: dict[str, str] = {}

        def move(item: SubList, files: list[str]) -> list[str] | None:
            names[item.id] = item.name
            return entries.move_to_played(files, entry)

        try:
            with self._played_lock:
                written = self._visit(move, quiet=True, expected=target)
        except SubplaylistError as e:
            # The room was left or its metadata lost during the pass.
            logger.info("played move of %r stopped: %s", entry, e.error)
            return
        if not written:
            logger.debug("played move of %r: nothing left to move", entry)
        for list_id in written:
            self._log(f"Moved {_label(entry)} to the played section of {names[list_id]!r}")

    # Actions

    def create(self, name: object, *, actor: str | None = None) -> str:
        def edit(meta: Metadata) -> tuple[str, str]:
            clean = _checked_name(name)
            list_id = new_id({item.id for item in meta.lists})
            meta.lists.append(SubList(list_id, clean))
            return list_id, clean

        list_id, clean = self._edit_meta(edit)
        self._log(f"Created sub-playlist {clean!r}", actor)
        return list_id

    def rename(self, list_id: object, name: object, *, actor: str | None = None) -> None:
        def edit(meta: Metadata) -> tuple[str, str]:
            clean = _checked_name(name)
            index = _index_of(meta, list_id)
            old = meta.lists[index].name
            meta.lists[index] = SubList(meta.lists[index].id, clean)
            return old, clean

        old, new = self._edit_meta(edit)
        self._log(f"Renamed sub-playlist {old!r} to {new!r}", actor)

    def reorder(self, ids: object) -> None:
        def edit(meta: Metadata) -> None:
            by_id = {item.id: item for item in meta.lists}
            if (
                not isinstance(ids, list)
                or len(ids) != len(by_id)
                or not all(isinstance(i, str) for i in ids)
                or set(ids) != set(by_id)
            ):
                raise SubplaylistError(400, "invalid_order")
            meta.lists = [by_id[i] for i in ids]

        self._edit_meta(edit)

    def delete(self, list_id: object, *, actor: str | None = None) -> dict:
        """Drop the list from the metadata and clear its room; the answer lets the UI undo it."""
        self._listed(list_id)

        def edit(meta: Metadata) -> tuple[str, int]:
            index = _index_of(meta, list_id)
            return meta.lists.pop(index).name, index

        with self._editing(list_id, actor=actor) as held:
            former = held.files
            # The metadata first: when its write fails, the contents are still there.
            name, index = self._edit_meta(edit)
            try:
                held.write([])
            except SubplaylistUnavailable:
                # The list is gone either way; only a persistent server keeps the stray room.
                logger.warning(
                    "could not clear the room of the deleted sub-playlist %s",
                    self._describe_list(list_id),
                )
        # The connection leaves, so that a persistent server forgets the empty room.
        self._close_list(list_id)
        self._log(f"Deleted sub-playlist {name!r}", actor)
        return {"name": name, "index": index, "playlist": former}

    def restore(
        self,
        list_id: object,
        name: object,
        index: object,
        playlist: object,
        *,
        actor: str | None = None,
    ) -> None:
        """Undo a delete: the list's contents first, then its metadata line at ``index``.

        The sub-room stays held until the line is written,
        as the connection of a room that is not listed would otherwise be closed,
        and a server without persistent rooms then drops the room with the contents.
        """
        with self._lock:
            self._require_ready_locked()
        clean = _checked_name(name)
        if (
            not isinstance(list_id, str)
            or not _ID_RE.match(list_id)
            or isinstance(index, bool)
            or not isinstance(index, int)
            or not isinstance(playlist, list)
            or not all(isinstance(f, str) for f in playlist)
        ):
            raise SubplaylistError(400, "invalid_value")
        with self._lock:
            if any(item.id == list_id for item in self._meta.lists):
                raise SubplaylistError(409, "id_taken")

        def edit(meta: Metadata) -> None:
            if any(item.id == list_id for item in meta.lists):
                raise SubplaylistError(409, "id_taken")
            meta.lists.insert(max(0, min(index, len(meta.lists))), SubList(list_id, clean))

        with self._editing(list_id, actor=actor) as held:
            held.write(normalize_playlist(playlist))
            self._edit_meta(edit)
        self._log(f"Restored sub-playlist {clean!r}", actor)

    def clear_played(self, list_id: object, *, actor: str | None = None) -> int:
        """Drop the played section with its markers; returns the number of entries removed."""
        item = self._listed(list_id)
        with self._editing(item.id, actor=actor) as held:
            files, removed = entries.clear_played(held.files)
            files = normalize_playlist(files)
            if files == held.files:
                return removed
            held.write(files)
        self._log(f"Cleared the played section of {item.name!r}", actor)
        return removed

    def set_played_rule(self, position_percent: object, played_percent: object) -> None:
        def edit(meta: Metadata) -> None:
            meta.rule = PlayedRule(_percent(position_percent), _percent(played_percent))
            # Back at the defaults, the line goes, and with it an otherwise empty metadata room.
            meta.custom_rule = meta.rule != PlayedRule()

        self._edit_meta(edit)

    # Edits of sub-playlists (`POST /api/syncplay_playlist`)

    def apply_list_ops(self, list_id: str, ops: list, *, actor: str | None = None) -> list[str]:
        """Apply playlist ops to a sub-playlist as one write; returns its new playlist."""
        self._listed(list_id)
        with self._editing(list_id, actor=actor) as held:
            files = normalize_playlist(apply_ops(held.files, ops)[0])
            if files != held.files:
                held.write(files)
            return files

    def require_main(self, main: Any) -> None:
        """Raise ``SubplaylistError(409)`` unless the sub-playlists belong to ``main``'s room.

        Right after the main connection is replaced, they still do to the former one
        until the next ``tick``, and a cross-list edit would write to two rooms.
        """
        with self._lock:
            self._require_ready_locked()
            if self._target is None or self._target.main is not main:
                raise SubplaylistError(409, "unavailable")

    def send_back(
        self, main: Any, to: str, paths: list[str], *, actor: str | None = None
    ) -> dict[str, list[str]]:
        """Remove ``paths`` from the main playlist and append to ``to`` the entries it lacks.

        ``to`` is loaded before the main playlist changes, so that a failure loses nothing.
        Returns the sub-playlists written.
        """
        self._listed(to)
        with self._editing(to, actor=actor) as held:
            main.apply_playlist_ops([{"op": "remove", "paths": paths}], actor=actor)
            return self._append_missing(held, to, paths)

    def copy_to(
        self, to: str, paths: list[str], *, actor: str | None = None
    ) -> dict[str, list[str]]:
        """Append to ``to`` the entries of ``paths`` it lacks; returns the sub-playlists written."""
        self._listed(to)
        with self._editing(to, actor=actor) as held:
            return self._append_missing(held, to, paths)

    def move_to(
        self, source: str, to: str, paths: list[str], *, actor: str | None = None
    ) -> dict[str, list[str]]:
        """Remove ``paths`` from ``source`` and append to ``to`` the entries it lacks.

        Both lists are loaded before either is written. Returns the sub-playlists written.
        """
        self._listed(source)
        if source == to:
            return {}
        self._listed(to)
        with ExitStack() as stack:
            # Room locks in a fixed order, so that opposite moves do not deadlock.
            held = {
                list_id: stack.enter_context(self._editing(list_id, actor=actor))
                for list_id in sorted((source, to))
            }
            written = {}
            gone = set(paths)
            files = normalize_playlist([f for f in held[source].files if f not in gone])
            if files != held[source].files:
                held[source].write(files)
                written[source] = files
            return written | self._append_missing(held[to], to, paths)

    def remove_everywhere(
        self, main: Any, paths: list[str], *, actor: str | None = None
    ) -> tuple[list[dict], dict[str, list[str]]]:
        """Remove the exact ``paths`` from the main playlist and their entries from every sub-playlist.

        Returns the removals (``{list, index, path}``, indices before the removal)
        and the sub-playlists written.
        """
        with self._lock:
            self._require_ready_locked()
        exact = set(paths)
        removed = [
            {"list": "main", "index": index, "path": path}
            for index, path in enumerate(main.get_playlist())
            if path in exact
        ]
        if removed:
            main.apply_playlist_ops([{"op": "remove", "paths": paths}], actor=actor)
        keys = {entries.entry_key(path) for path in paths} - {None}
        found: dict[str, list[tuple[int, str]]] = {}

        def remove(item: SubList, files: list[str]) -> list[str] | None:
            rest, found[item.id] = entries.remove_matching(files, keys)
            return normalize_playlist(rest) if found[item.id] else None

        written = self._visit(remove, actor=actor)
        removed += [
            {"list": list_id, "index": index, "path": path}
            for list_id in written
            for index, path in found[list_id]
        ]
        return removed, written

    def _visit(
        self,
        edit: Callable[[SubList, list[str]], list[str] | None],
        *,
        quiet: bool = False,
        expected: _Target | None = None,
        actor: str | None = None,
    ) -> dict[str, list[str]]:
        """Apply ``edit`` to every listed sub-playlist in turn, through the sub-room connections.

        ``edit`` returns the new playlist, or ``None`` to leave it alone.
        A list that cannot be loaded is skipped. Returns the sub-playlists written, in list order.
        ``quiet`` writes log no diff when their echo arrives, as the caller logs them itself.
        With ``expected``, only the sub-rooms of that target are written:
        once the manager left its room, ``SubplaylistError(409)`` ends the pass.
        """
        with self._lock:
            self._require_ready_locked()
            if expected is not None and self._target is not expected:
                raise SubplaylistError(409, "unavailable")
            lists = list(self._meta.lists)
        written = {}
        for item in lists:
            try:
                with self._editing(item.id, expected, actor=actor) as held:
                    files = edit(item, held.files)
                    if files is None or files == held.files:
                        continue
                    held.write(files, quiet=quiet)
                    written[item.id] = files
            except SubplaylistUnavailable:
                logger.warning(
                    "sub-playlist %s skipped: its room is unavailable", self._describe_list(item.id)
                )
        return written

    @staticmethod
    def _append_missing(held: _Held, list_id: str, paths: list[str]) -> dict[str, list[str]]:
        files = normalize_playlist(entries.append_missing(held.files, paths))
        if files == held.files:
            return {}
        held.write(files)
        return {list_id: files}

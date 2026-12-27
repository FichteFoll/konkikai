"""Shared pytest fixtures for the backend tests."""

from __future__ import annotations

import contextlib
import json
import socket
import threading
import time
from pathlib import Path
from typing import Any

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

from konkikai.anilist import catalog as anilist_catalog
from konkikai.anilist import details as anilist_details
from konkikai.anilist import overrides as anilist_overrides
from konkikai.anilist import relations as anime_relations
from konkikai.anilist import sessions as anilist_sessions
from konkikai.anilist import sync as anilist_sync
from konkikai.anilist import user_lists as anilist_user_lists
from konkikai.media import library, name_rules, resolve_title, series_titles, yt_dlp
from konkikai.media.sftp import index as sftp_index
from konkikai.mpv import client as mpv_client
from konkikai.mpv.client import MpvClient, MpvEvent
from konkikai.web import notifications

HAS_UNIX_SOCKETS = hasattr(socket, "AF_UNIX")

# Importing ``server`` runs ``register_anilist_sync``, which would start the
# real tracker thread against the host's mpv and AniList sessions and race
# the tests that call ``_watch_tick`` directly.
anilist_sync._watch_thread_started = True


@pytest.fixture(autouse=True)
def _isolated_anilist_store(monkeypatch, tmp_path):
    """Keep every test away from the user's real files in every application directory."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("KONKIKAI_CONFIG", raising=False)
    monkeypatch.setattr(anilist_sessions, "_holds", {})


@pytest.fixture
def home(monkeypatch, tmp_path) -> Path:
    """The user's home directory for ``Path.home()`` and ``~``, which does not exist yet."""
    path = tmp_path / "home"
    monkeypatch.setenv("HOME", str(path))
    monkeypatch.setenv("USERPROFILE", str(path))
    return path


class _MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self) -> None:
        super().__init__()
        self.passwords: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.passwords.get((service, username))

    def set_password(self, service, username, password):
        self.passwords[service, username] = password

    def delete_password(self, service, username):
        if self.passwords.pop((service, username), None) is None:
            raise PasswordDeleteError(service)


@pytest.fixture(autouse=True)
def memory_keyring():
    """Keep every test away from the user's real keyring."""
    keyring.set_keyring(_MemoryKeyring())
    return keyring.get_keyring()


@pytest.fixture(autouse=True)
def _isolated_anilist_user_lists(monkeypatch):
    """Start every test with no cached AniList list collections."""
    monkeypatch.setattr(anilist_user_lists, "_lists", {})
    monkeypatch.setattr(anilist_user_lists, "_user_locks", {})
    monkeypatch.setattr(anilist_user_lists, "_last_attempt", {})
    monkeypatch.setattr(anilist_user_lists, "_last_failure", {})
    monkeypatch.setattr(anilist_user_lists, "_fetching", set())
    monkeypatch.setattr(anilist_user_lists, "_pending", {})
    monkeypatch.setattr(anilist_user_lists, "_rev", 0)


@pytest.fixture(autouse=True)
def _isolated_anilist_details(monkeypatch):
    """Start every test with no cached AniList media details and no remembered failures."""
    monkeypatch.setattr(anilist_details, "_cache", {})
    monkeypatch.setattr(anilist_details, "_failed_until", {})


@pytest.fixture(autouse=True)
def _isolated_anilist_overrides(monkeypatch):
    """Start every test with no manual AniList mappings loaded."""
    monkeypatch.setattr(anilist_overrides, "_loaded", False)
    monkeypatch.setattr(anilist_overrides, "_mappings", {})
    monkeypatch.setattr(anilist_overrides, "_rev", 0)


@pytest.fixture(autouse=True)
def _isolated_notification_log(monkeypatch):
    """Start every test with an empty log that loads from the per-test state directory."""
    monkeypatch.setattr(notifications, "_entries", [])
    monkeypatch.setattr(notifications, "_loaded", False)
    monkeypatch.setattr(notifications, "_last_seq", 0)


@pytest.fixture(autouse=True)
def _isolated_media_library(monkeypatch):
    """Start every test without a media index, so it walks the roots of its own config."""
    monkeypatch.setattr(library, "_snapshot", None)


@pytest.fixture(autouse=True)
def _isolated_sftp_index():
    """Start every test without an SFTP index, a remembered failure or a running build.

    The generation is bumped, never reset, as in `_isolated_name_rules`,
    so that a build thread left over from an earlier test stores nothing.
    """
    with sftp_index._lock:
        sftp_index._stored = None
        sftp_index._running = None
        sftp_index._generation += 1


@pytest.fixture(autouse=True)
def _isolated_name_rules(monkeypatch):
    """Start every test without file name rules, loading them from its own config.

    The revision is bumped, never reset, so caches keyed by it
    cannot carry results from one test into another.
    `_state` is assigned directly, as monkeypatch would restore an older revision.
    """
    monkeypatch.setattr(name_rules, "_loaded", False)
    name_rules._state = (name_rules._state[0] + 1, ())


@pytest.fixture(autouse=True)
def _isolated_series_titles(monkeypatch):
    """Start every test without series titles, loading them from its own config.

    The revision is bumped, never reset, as in `_isolated_name_rules`.
    """
    monkeypatch.setattr(series_titles, "_loaded", False)
    series_titles._state = (series_titles._state[0] + 1, ())


@pytest.fixture(autouse=True)
def _isolated_link_titles(monkeypatch):
    """Start every test with the link settings of its own config, without yt-dlp and requests.

    The revision is bumped, never reset, as in `_isolated_name_rules`.
    The lookups are forgotten after the test as well, before monkeypatch restores both,
    so that a thread left over from a failed test never runs the real ones.
    """
    monkeypatch.setattr(yt_dlp, "find", lambda: None)
    monkeypatch.setattr(resolve_title, "_fetch_header_name", _fail_to_fetch_header_name)
    monkeypatch.setattr(resolve_title, "_loaded", False)
    resolve_title._state = (resolve_title._state[0] + 1, resolve_title._state[1])
    _forget_link_lookups()
    yield
    _forget_link_lookups()


def _fail_to_fetch_header_name(url: str) -> str | None:
    raise resolve_title._TransientFailure


def _forget_link_lookups() -> None:
    """Empty the store and the queue, and load the cache file again on the next use.

    A running thread belongs to an older generation then.
    """
    with resolve_title._store_lock:
        resolve_title._store.clear()
        resolve_title._queue.clear()
        resolve_title._pending.clear()
        resolve_title._threads = 0
        resolve_title._generation += 1
        resolve_title._cache_loaded = False


@pytest.fixture(autouse=True)
def _isolated_anilist_catalog(monkeypatch):
    """Start every test with an empty AniList catalog, loading it from its own cache directory.

    The names revision is bumped, never reset, as in `_isolated_name_rules`,
    and counts as notified, so catalog names of one test
    never become the derived series titles of another.
    """
    monkeypatch.setattr(anilist_catalog, "_loaded", False)
    monkeypatch.setattr(anilist_catalog, "_catalog", {})
    monkeypatch.setattr(anilist_catalog, "_title_map", {})
    monkeypatch.setattr(anilist_catalog, "_misses", {})
    anilist_catalog._catalog_rev += 1
    anilist_catalog._notified_rev = anilist_catalog._catalog_rev


@pytest.fixture(autouse=True)
def _offline_anime_relations(monkeypatch):
    """Keep relation rules off the network: without loaded rules, redirects are the identity.

    Tests that need rules set ``_rules`` and ``_loaded_at`` themselves.
    """
    monkeypatch.setattr(anime_relations, "_download", lambda: None)
    monkeypatch.setattr(anime_relations, "_retry_at", time.time() + 10**9)


class _FakeConnection:
    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        self.send_lock = threading.Lock()
        self.observers: dict[int, str] = {}

    def send(self, msg: dict[str, Any]) -> None:
        line = (json.dumps(msg) + "\n").encode()
        with self.send_lock, contextlib.suppress(OSError):
            self.sock.sendall(line)


class FakeMpv:
    """Minimal mpv JSON IPC server, answering from ``props``.

    It listens on a Unix socket, or on a loopback TCP port
    where Python has no Unix sockets (Windows);
    ``fake_mpv`` makes the client connect to the latter.

    Like mpv, a request without ``request_id`` gets a reply with
    ``"request_id": 0``, and the ``property-change`` caused by a
    ``set_property`` is sent after the reply to it.
    """

    def __init__(self, path: Path, props: dict[str, Any] | None = None) -> None:
        self._server = _listen(path)
        self.path = str(path) if HAS_UNIX_SOCKETS else _tcp_path(self._server)
        self.props: dict[str, Any] = dict(props or {})
        self.commands: list[list[Any]] = []
        self.connections = 0
        # Delay before the property-change that follows a set_property reply,
        # so tests can tell the client's write-through from mpv's own event.
        self.set_property_echo_delay = 0.0
        self._prefaces: dict[str, list[dict[str, Any]]] = {}
        self._lock = threading.Lock()
        self._clients: list[_FakeConnection] = []
        self._running = True
        threading.Thread(target=self._accept_loop, name="fake-mpv", daemon=True).start()

    def preface(self, command_name: str, *messages: dict[str, Any]) -> None:
        """Send ``messages`` right before the reply to the next ``command_name``."""
        with self._lock:
            self._prefaces.setdefault(command_name, []).extend(messages)

    def push_event(self, msg: dict[str, Any]) -> None:
        for conn in self._live_clients():
            conn.send(msg)

    def set_prop(self, name: str, value: Any) -> None:
        with self._lock:
            self.props[name] = value
        self._notify(name)

    def close_clients(self) -> None:
        for conn in self._live_clients():
            with contextlib.suppress(OSError):
                conn.sock.shutdown(socket.SHUT_RDWR)
            conn.sock.close()
        with self._lock:
            self._clients.clear()

    def close(self) -> None:
        self._running = False
        self.close_clients()
        self._server.close()

    def _live_clients(self) -> list[_FakeConnection]:
        with self._lock:
            return list(self._clients)

    def _notify(self, name: str) -> None:
        with self._lock:
            value = self.props.get(name)
        for conn in self._live_clients():
            for obs_id, obs_name in list(conn.observers.items()):
                if obs_name == name:
                    conn.send(_property_change(obs_id, name, value))

    def _accept_loop(self) -> None:
        while self._running:
            try:
                sock, _ = self._server.accept()
            except OSError:
                return
            _disable_nagle(sock)
            conn = _FakeConnection(sock)
            with self._lock:
                self._clients.append(conn)
                self.connections += 1
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: _FakeConnection) -> None:
        # Closing the connection ends a `recv` of the client,
        # which on Windows its own `shutdown` does not.
        with conn.sock:
            self._answer(conn)

    def _answer(self, conn: _FakeConnection) -> None:
        buf = b""
        while True:
            try:
                chunk = conn.sock.recv(65536)
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if line.strip():
                    self._handle(conn, json.loads(line))

    def _handle(self, conn: _FakeConnection, msg: dict[str, Any]) -> None:
        command = msg.get("command") or []
        name = command[0] if command else None
        with self._lock:
            self.commands.append(command)
            prefaces = self._prefaces.pop(name, [])
        for preface in prefaces:
            conn.send(preface)

        reply: dict[str, Any] = {"request_id": msg.get("request_id", 0), "error": "success"}
        if name == "get_property":
            with self._lock:
                known = command[1] in self.props
                value = self.props.get(command[1])
            if known:
                reply["data"] = value
            else:
                reply["error"] = "property unavailable"
            conn.send(reply)
        elif name == "set_property":
            prop, value = command[1], command[2]
            with self._lock:
                self.props[prop] = value
            conn.send(reply)
            if self.set_property_echo_delay > 0:
                threading.Timer(self.set_property_echo_delay, self._notify, (prop,)).start()
            else:
                self._notify(prop)
        elif name == "observe_property":
            obs_id, prop = command[1], command[2]
            conn.observers[obs_id] = prop
            conn.send(reply)
            with self._lock:
                value = self.props.get(prop)
            conn.send(_property_change(obs_id, prop, value))
        else:
            conn.send(reply)


def _property_change(obs_id: int, name: str, value: Any) -> dict[str, Any]:
    msg: dict[str, Any] = {"event": "property-change", "id": obs_id, "name": name}
    if value is not None:
        msg["data"] = value
    return msg


def _listen(path: Path) -> socket.socket:
    if not HAS_UNIX_SOCKETS:
        return socket.create_server(("127.0.0.1", 0))
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen(8)
    return server


def _tcp_path(server: socket.socket) -> str:
    host, port = server.getsockname()
    return f"{host}:{port}"


def _disable_nagle(sock: socket.socket) -> None:
    """Send small messages at once, as Unix sockets and named pipes do."""
    if sock.family == socket.AF_INET:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)


def _open_tcp_ipc(path: str, timeout: float) -> socket.socket:
    host, port = path.split(":")
    sock = socket.create_connection((host, int(port)), timeout)
    sock.settimeout(None)
    _disable_nagle(sock)
    return sock


@pytest.fixture
def fake_mpv(tmp_path, monkeypatch):
    if not HAS_UNIX_SOCKETS:
        monkeypatch.setattr(mpv_client, "_open_ipc", _open_tcp_ipc)
    fake = FakeMpv(tmp_path / "mpv.sock")
    yield fake
    fake.close()


@pytest.fixture
def fake_mpv_client(fake_mpv):
    """An ``MpvClient`` bound to ``fake_mpv``, connected and with a primed cache.

    ``client.events`` records every dispatched ``MpvEvent``.
    Clearing ``client.reachable`` makes the socket provider return ``None``,
    as when mpv is down.
    """
    for name, value in {"pause": False, "volume": 80.0, "path": "/a.mkv"}.items():
        fake_mpv.props.setdefault(name, value)
    reachable = threading.Event()
    reachable.set()
    client = MpvClient(lambda: fake_mpv.path if reachable.is_set() else None)
    client.reachable = reachable
    events: list[MpvEvent] = []
    client.subscribe(events.append)
    client.events = events
    client.start()
    # The fake answers in order, so once this reply is in,
    # the initial property-change of every observer has been cached.
    client.command(["get_property", "path"])
    yield client
    client.stop()

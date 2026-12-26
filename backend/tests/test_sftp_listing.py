"""SFTP session reuse and folder listing cache."""

from __future__ import annotations

import stat
import threading
import time
from types import SimpleNamespace

import pytest

from konkikai.media.sftp import connection as sftp_connection
from konkikai.media.sftp import listing as sftp_listing
from konkikai.media.sftp import settings as sftp_settings
from konkikai.web import server


class _FakeTransport:
    def __init__(self):
        self.active = True

    def is_active(self) -> bool:
        return self.active

    def close(self) -> None:
        self.active = False


class _FakeChannel:
    def __init__(self):
        self.closed = False
        self.timeout = None

    def settimeout(self, t) -> None:
        self.timeout = t


class _FakeSftp:
    """Stands in for paramiko's `SFTPClient`, listing folders from the shared `state.dirs`."""

    def __init__(self, state):
        self._state = state
        self._channel = _FakeChannel()
        self._konkikai_transport = _FakeTransport()
        self.calls: list[tuple[str, str]] = []

    def get_channel(self) -> _FakeChannel:
        return self._channel

    def listdir_attr(self, path: str):
        self.calls.append(("listdir_attr", path))
        if self._state.fail_next:
            raise self._state.fail_next.pop(0)
        names = self._state.dirs.get("/" + path.lstrip("/"))
        if names is None:
            raise FileNotFoundError(path)
        return [
            SimpleNamespace(
                filename=name.rstrip("/"),
                st_mode=stat.S_IFDIR | 0o755 if name.endswith("/") else stat.S_IFREG | 0o644,
            )
            for name in names
        ]

    def stat(self, path: str):
        self.calls.append(("stat", path))
        return SimpleNamespace(st_size=24)

    def close(self) -> None:
        pass


@pytest.fixture
def sftp(monkeypatch):
    state = SimpleNamespace(
        dirs={"/a": ["sub/", "x.mkv"], "/b": ["y.mkv"]},
        created=[],
        fail_next=[],
    )

    def connect():
        fake = _FakeSftp(state)
        state.created.append(fake)
        return fake

    monkeypatch.setattr(sftp_connection, "_connect", connect)
    monkeypatch.setattr(sftp_connection, "server_hostname", lambda: "host")
    monkeypatch.setattr(sftp_connection, "server_port", lambda: 2222)
    monkeypatch.setattr(sftp_connection, "_session", None, raising=False)
    monkeypatch.setattr(sftp_connection, "_session_endpoint", None, raising=False)
    monkeypatch.setattr(sftp_connection, "_session_timer", None, raising=False)
    monkeypatch.setattr(sftp_listing, "_list_cache", {}, raising=False)
    yield state
    timer = getattr(sftp_connection, "_session_timer", None)
    if timer is not None:
        timer.cancel()


def test_consecutive_operations_share_one_session(sftp):
    sftp_listing.list_dir("/a")
    size = sftp_connection.remote_size("/a/x.mkv")
    sftp_listing.list_dir("/b")

    assert size == 24
    assert len(sftp.created) == 1
    fake = sftp.created[0]
    assert fake._konkikai_transport.is_active()
    assert fake.get_channel().timeout == sftp_connection.SFTP_OP_TIMEOUT_S


def test_idle_session_is_closed(sftp, monkeypatch):
    monkeypatch.setattr(sftp_connection, "SFTP_IDLE_TIMEOUT_S", 0.05, raising=False)
    # On Windows, the timer can fire slightly before the clock reaches the timeout.
    monkeypatch.setattr(sftp_connection, "time", SimpleNamespace(monotonic=lambda: 1000.0))

    sftp_listing.list_dir("/a")

    deadline = time.monotonic() + 2
    while sftp_connection._session is not None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert sftp_connection._session is None
    assert not sftp.created[0]._konkikai_transport.is_active()


def test_replaced_idle_timer_leaves_the_session_open(sftp):
    sftp_listing.list_dir("/a")
    replaced = sftp_connection._session_timer
    sftp_listing.list_dir("/b")

    # As if it had fired while the second listing held the session.
    replaced.function(*replaced.args)

    assert sftp_connection._session is sftp.created[0]
    assert sftp.created[0]._konkikai_transport.is_active()


def test_dropped_session_is_reopened_once(sftp):
    sftp_listing.list_dir("/a")
    sftp.created[0]._konkikai_transport.active = False

    listing = sftp_listing.list_dir("/b")

    assert len(sftp.created) == 2
    assert listing["ok"]
    assert listing["entries"] == [{"name": "y.mkv", "type": "file"}]
    assert sftp.created[1].calls == [("listdir_attr", "b")]

    sftp.dirs["/c"] = ["z.mkv"]
    sftp.fail_next.append(EOFError())

    listing = sftp_listing.list_dir("/c")

    assert len(sftp.created) == 3
    assert listing["ok"]
    assert listing["entries"] == [{"name": "z.mkv", "type": "file"}]
    assert not sftp.created[1]._konkikai_transport.is_active()
    assert sftp.created[2].calls == [("listdir_attr", "c")]

    sftp.created[-1].get_channel().closed = True

    assert sftp_connection.remote_size("/a/x.mkv") == 24
    assert len(sftp.created) == 4
    assert not sftp.created[2]._konkikai_transport.is_active()


def test_second_connection_error_propagates(sftp):
    sftp_listing.list_dir("/a")
    sftp.dirs["/c"] = ["z.mkv"]
    sftp.fail_next.extend([EOFError(), EOFError()])

    with pytest.raises(EOFError):
        sftp_listing.list_dir("/c")

    assert len(sftp.created) == 2
    assert sftp.created[0].calls[-1] == ("listdir_attr", "c")
    assert sftp.created[1].calls == [("listdir_attr", "c")]
    assert not sftp.created[0]._konkikai_transport.is_active()


def test_failed_session_setup_closes_the_new_client(sftp, monkeypatch):
    def refuse(_self, _t):
        raise OSError("refused")

    monkeypatch.setattr(_FakeChannel, "settimeout", refuse)

    with pytest.raises(OSError, match="refused"):
        sftp_listing.list_dir("/a")

    assert sftp_connection._session is None
    assert not sftp.created[0]._konkikai_transport.is_active()


def test_missing_folder_keeps_the_session(sftp):
    with pytest.raises(FileNotFoundError):
        sftp_listing.list_dir("/missing")

    assert sftp_listing.list_dir("/a")["ok"]
    assert len(sftp.created) == 1


def test_endpoint_change_opens_a_new_session(sftp, monkeypatch):
    sftp_listing.list_dir("/a")
    monkeypatch.setattr(sftp_connection, "server_port", lambda: 22)

    sftp_listing.list_dir("/a")

    assert len(sftp.created) == 2
    assert not sftp.created[0]._konkikai_transport.is_active()


def test_closing_the_session_cancels_its_idle_timer(sftp):
    sftp_listing.list_dir("/a")

    sftp_connection.close_session()

    assert not sftp.created[0]._konkikai_transport.is_active()
    assert sftp_connection._session is None
    assert sftp_connection._session_timer is None
    sftp_connection.close_session()


def test_shutdown_does_not_wait_for_a_busy_session(sftp, monkeypatch):
    monkeypatch.setattr(sftp_connection, "SFTP_SHUTDOWN_WAIT_S", 0.05, raising=False)
    sftp_listing.list_dir("/a")
    locked = threading.Event()
    released = threading.Event()

    def hold_the_session():
        with sftp_connection._session_lock:
            locked.set()
            released.wait(timeout=2.0)

    holder = threading.Thread(target=hold_the_session, daemon=True)
    holder.start()
    locked.wait()
    started = time.monotonic()
    sftp_connection.close_session()
    waited = time.monotonic() - started
    released.set()
    holder.join()

    assert waited < 1.0
    assert sftp.created[0]._konkikai_transport.is_active()


def _listdir_calls(sftp) -> list[str]:
    return [path for fake in sftp.created for name, path in fake.calls if name == "listdir_attr"]


def test_listing_is_served_from_the_cache(sftp, monkeypatch):
    first = sftp_listing.list_dir("/a")
    second = sftp_listing.list_dir("/a")

    assert _listdir_calls(sftp) == ["a"]
    assert first["cached"] is False
    assert second["cached"] is True
    assert second["entries"] == first["entries"]

    monkeypatch.setattr(sftp_connection, "server_port", lambda: 22)

    third = sftp_listing.list_dir("/a")

    assert _listdir_calls(sftp) == ["a", "a"]
    assert third["cached"] is False


def test_expired_listing_is_listed_again(sftp, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(sftp_listing, "time", SimpleNamespace(monotonic=lambda: now[0]))
    assert sftp_listing.LIST_CACHE_TTL_S == 600.0

    sftp_listing.list_dir("/a")
    now[0] += 599.999
    before_expiry = sftp_listing.list_dir("/a")
    now[0] = 1000.0 + 600.0
    at_expiry = sftp_listing.list_dir("/a")

    assert before_expiry["cached"] is True
    assert at_expiry["cached"] is False
    assert _listdir_calls(sftp) == ["a", "a"]


def test_changing_a_returned_listing_leaves_the_cache_intact(sftp):
    first = sftp_listing.list_dir("/a")
    first["entries"][0]["name"] = "changed"
    first["entries"].clear()
    second = sftp_listing.list_dir("/a")
    second["entries"].append({"name": "added", "type": "file"})

    third = sftp_listing.list_dir("/a")

    assert third["cached"] is True
    assert third["entries"] == [{"name": "sub", "type": "dir"}, {"name": "x.mkv", "type": "file"}]


def test_refresh_discards_the_whole_cache(sftp):
    client = server.app.test_client()
    client.get("/api/ftp/list", query_string={"path": "/a"})
    client.get("/api/ftp/list", query_string={"path": "/b"})
    sftp.dirs["/a"].append("new.mkv")

    response = client.get("/api/ftp/list", query_string={"path": "/a", "refresh": "1"})

    assert response.status_code == 200
    body = response.get_json()
    assert body["cached"] is False
    assert {"name": "new.mkv", "type": "file"} in body["entries"]
    assert client.get("/api/ftp/list", query_string={"path": "/b"}).get_json()["cached"] is False


def test_failed_listing_is_not_cached(sftp):
    client = server.app.test_client()

    failed = client.get("/api/ftp/list", query_string={"path": "/missing"}).get_json()

    assert failed["ok"] is False
    assert failed["error"] == "list_failed"

    sftp.dirs["/missing"] = ["m.mkv"]

    listed = client.get("/api/ftp/list", query_string={"path": "/missing"}).get_json()

    assert listed["ok"] is True
    assert listed["cached"] is False


def test_search_without_script_answers_from_the_index(sftp, monkeypatch):
    monkeypatch.setattr(sftp_settings, "search_script", lambda: "")
    monkeypatch.setattr(sftp_settings, "configured_host", lambda: "host")
    sftp.dirs = {"/": ["Show/", "notes.txt"], "/Show": ["Show - 01.mkv", "Show - 02.mkv"]}
    client = server.app.test_client()

    body = client.get("/api/ftp/search", query_string={"q": "show 01"}).get_json()

    assert body["ok"] is True, body
    assert body["source"] == "index"
    assert [hit["path"] for hit in body["results"]] == ["/Show/Show - 01.mkv"]

    client.get("/api/ftp/list", query_string={"path": "/", "refresh": "1"})
    client.get("/api/ftp/search", query_string={"q": "show 01"})

    assert _listdir_calls(sftp).count("Show") == 2

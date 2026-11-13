"""SFTP session reuse and folder listing cache."""

from __future__ import annotations

import stat
import threading
import time
from types import SimpleNamespace

import pytest

from playerctl_web.media import ftp as ftp_search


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
        self._playerctl_transport = _FakeTransport()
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

    monkeypatch.setattr(ftp_search, "_sftp_connect", connect)
    monkeypatch.setattr(ftp_search, "_ftp_hostname", lambda: "host")
    monkeypatch.setattr(ftp_search, "_ftp_port", lambda: 2222)
    monkeypatch.setattr(ftp_search, "_session", None, raising=False)
    monkeypatch.setattr(ftp_search, "_session_endpoint", None, raising=False)
    monkeypatch.setattr(ftp_search, "_session_timer", None, raising=False)
    monkeypatch.setattr(ftp_search, "_session_last_used", 0.0, raising=False)
    yield state
    timer = getattr(ftp_search, "_session_timer", None)
    if timer is not None:
        timer.cancel()


def test_consecutive_operations_share_one_session(sftp):
    ftp_search.list_ftp_dir("/a")
    size = ftp_search._remote_size("/a/x.mkv")
    ftp_search.list_ftp_dir("/b")

    assert size == 24
    assert len(sftp.created) == 1
    fake = sftp.created[0]
    assert fake._playerctl_transport.is_active()
    assert fake.get_channel().timeout == ftp_search.SFTP_OP_TIMEOUT_S


def test_idle_session_is_closed(sftp, monkeypatch):
    monkeypatch.setattr(ftp_search, "SFTP_IDLE_TIMEOUT_S", 0.05, raising=False)

    ftp_search.list_ftp_dir("/a")

    deadline = time.monotonic() + 2
    while ftp_search._session is not None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert ftp_search._session is None
    assert not sftp.created[0]._playerctl_transport.is_active()


def test_dropped_session_is_reopened_once(sftp):
    ftp_search.list_ftp_dir("/a")
    sftp.created[0]._playerctl_transport.active = False

    listing = ftp_search.list_ftp_dir("/b")

    assert len(sftp.created) == 2
    assert listing["ok"] and listing["entries"] == [{"name": "y.mkv", "type": "file"}]
    assert sftp.created[1].calls == [("listdir_attr", "b")]

    sftp.dirs["/c"] = ["z.mkv"]
    sftp.fail_next.append(EOFError())

    listing = ftp_search.list_ftp_dir("/c")

    assert len(sftp.created) == 3
    assert listing["ok"] and listing["entries"] == [{"name": "z.mkv", "type": "file"}]
    assert not sftp.created[1]._playerctl_transport.is_active()
    assert sftp.created[2].calls == [("listdir_attr", "c")]

    sftp.created[-1].get_channel().closed = True

    assert ftp_search._remote_size("/a/x.mkv") == 24
    assert len(sftp.created) == 4
    assert not sftp.created[2]._playerctl_transport.is_active()


def test_second_connection_error_propagates(sftp):
    ftp_search.list_ftp_dir("/a")
    sftp.dirs["/c"] = ["z.mkv"]
    sftp.fail_next.extend([EOFError(), EOFError()])

    with pytest.raises(EOFError):
        ftp_search.list_ftp_dir("/c")

    assert len(sftp.created) == 2
    assert sftp.created[0].calls[-1] == ("listdir_attr", "c")
    assert sftp.created[1].calls == [("listdir_attr", "c")]
    assert not sftp.created[0]._playerctl_transport.is_active()


def test_failed_session_setup_closes_the_new_client(sftp, monkeypatch):
    def refuse(_self, _t):
        raise OSError("refused")

    monkeypatch.setattr(_FakeChannel, "settimeout", refuse)

    with pytest.raises(OSError, match="refused"):
        ftp_search.list_ftp_dir("/a")

    assert ftp_search._session is None
    assert not sftp.created[0]._playerctl_transport.is_active()


def test_missing_folder_keeps_the_session(sftp):
    with pytest.raises(FileNotFoundError):
        ftp_search.list_ftp_dir("/missing")

    assert ftp_search.list_ftp_dir("/a")["ok"]
    assert len(sftp.created) == 1


def test_endpoint_change_opens_a_new_session(sftp, monkeypatch):
    ftp_search.list_ftp_dir("/a")
    monkeypatch.setattr(ftp_search, "_ftp_port", lambda: 22)

    ftp_search.list_ftp_dir("/a")

    assert len(sftp.created) == 2
    assert not sftp.created[0]._playerctl_transport.is_active()


def test_closing_the_session_cancels_its_idle_timer(sftp):
    ftp_search.list_ftp_dir("/a")

    ftp_search.close_sftp_session()

    assert not sftp.created[0]._playerctl_transport.is_active()
    assert ftp_search._session is None
    assert ftp_search._session_timer is None
    ftp_search.close_sftp_session()


def test_shutdown_does_not_wait_for_a_busy_session(sftp, monkeypatch):
    monkeypatch.setattr(ftp_search, "SFTP_SHUTDOWN_WAIT_S", 0.05, raising=False)
    ftp_search.list_ftp_dir("/a")
    locked = threading.Event()
    released = threading.Event()

    def hold_the_session():
        with ftp_search._session_lock:
            locked.set()
            released.wait(timeout=2.0)

    holder = threading.Thread(target=hold_the_session, daemon=True)
    holder.start()
    locked.wait()
    started = time.monotonic()
    ftp_search.close_sftp_session()
    waited = time.monotonic() - started
    released.set()
    holder.join()

    assert waited < 1.0
    assert sftp.created[0]._playerctl_transport.is_active()

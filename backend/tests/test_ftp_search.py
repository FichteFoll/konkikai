"""SFTP download bookkeeping and curl credential handling."""

from __future__ import annotations

import json
import netrc
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

from playerctl_web.media import ftp as ftp_search
from playerctl_web.web import server


def test_netrc_quote_round_trips_whitespace_quotes_and_backslashes(tmp_path):
    password = 'pa ss"wo\\rd'
    path = tmp_path / "netrc"
    path.write_text(
        f"machine host login {ftp_search._netrc_quote('user')} "
        f"password {ftp_search._netrc_quote(password)}\n"
    )
    path.chmod(0o600)
    assert netrc.netrc(str(path)).authenticators("host") == ("user", "", password)


class _FakeCurl:
    """Stands in for `subprocess.Popen`, writing `data` to curl's `-o` target."""

    def __init__(self, data: bytes, returncode: int):
        self.data = data
        self.returncode_after = returncode
        self.returncode = None

    def __call__(self, cmd, **_kwargs):
        out = cmd[cmd.index("-o") + 1]
        with open(out, "ab") as fh:
            fh.write(self.data)
        self.returncode = self.returncode_after
        return self

    def poll(self):
        return self.returncode

    def communicate(self):
        return "", "" if self.returncode == 0 else "curl: (18) transfer closed"


class _GrowingCurl:
    """Stands in for `subprocess.Popen`, appending one chunk to the `-o` target per `poll()`.

    After `chunks` polls it exits with `returncode`,
    or, with `until_killed`, keeps running without writing until `kill()`.
    """

    def __init__(self, chunks: int = 3, *, chunk: bytes = b"x" * 8, returncode: int = 0,
                 until_killed: bool = False):
        self.chunks = chunks
        self.chunk = chunk
        self.returncode_after = returncode
        self.until_killed = until_killed
        self.returncode = None
        self.killed = False
        self.out = None
        self.polls = 0

    def __call__(self, cmd, **_kwargs):
        self.out = cmd[cmd.index("-o") + 1]
        return self

    def poll(self):
        if self.returncode is not None:
            return self.returncode
        if self.polls < self.chunks:
            self.polls += 1
            with open(self.out, "ab") as fh:
                fh.write(self.chunk)
            return None
        if self.until_killed:
            return None
        self.returncode = self.returncode_after
        return self.returncode

    def kill(self):
        self.killed = True
        if self.returncode is None:
            self.returncode = -9

    def communicate(self):
        return "", "" if self.returncode == 0 else "curl: (18) transfer closed"


def _wait_for(condition, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.01)


def _join_threads(prefix: str, timeout: float = 5.0) -> None:
    for thread in threading.enumerate():
        if thread.name.startswith(prefix):
            thread.join(timeout)
            assert not thread.is_alive(), f"{thread.name} still running"


@pytest.fixture
def downloads(tmp_path, monkeypatch):
    """Isolated download state.

    `states` records the snapshot items, as `(path, status, bytes, total)`,
    at every `_notify_downloads()` call.
    `originals` holds the real functions that the fixture patches out.
    """
    originals = SimpleNamespace(
        lookup_total_async=getattr(ftp_search, "_lookup_total_async", None),
        pump_download_queue=ftp_search._pump_download_queue,
    )
    states: list[list[tuple]] = []

    def record_states() -> None:
        states.append([
            (i["path"], i["status"], i["bytes"], i["total"])
            for i in ftp_search.downloads_snapshot()["items"]
        ])

    monkeypatch.setenv("FTP_DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(ftp_search, "_ftp_host", lambda: "host")
    monkeypatch.setattr(ftp_search, "_ftp_hostname", lambda: "host")
    monkeypatch.setattr(ftp_search, "_ftp_port", lambda: 22)
    monkeypatch.setattr(ftp_search, "_netrc_auth", lambda _host: ("user", "pw"))
    monkeypatch.setattr(ftp_search, "_rclone_vfs_refresh_download", lambda *_a: None)
    monkeypatch.setattr(ftp_search, "_pump_download_queue", lambda: None)
    monkeypatch.setattr(ftp_search, "_downloads", {})
    monkeypatch.setattr(ftp_search, "_download_queue", [])
    monkeypatch.setattr(ftp_search, "_stops", {}, raising=False)
    monkeypatch.setattr(ftp_search, "_lookup_total_async", lambda *_a: None, raising=False)
    monkeypatch.setattr(ftp_search, "PROGRESS_INTERVAL_S", 0.01, raising=False)
    monkeypatch.setattr(ftp_search, "_notify_downloads", record_states, raising=False)
    return SimpleNamespace(dir=tmp_path, states=states, originals=originals)


def test_failed_download_keeps_marker_and_is_resumed_after_restart(downloads, monkeypatch):
    dest = downloads.dir / "Show - 01.mkv"
    monkeypatch.setattr(subprocess, "Popen", _FakeCurl(b"partial", 18))
    with pytest.raises(RuntimeError, match="kept partial"):
        ftp_search._ftp_download("/dir/Show - 01.mkv", dest)
    assert ftp_search._incomplete_marker(dest).exists()

    # A restart loses the in-memory error status
    ftp_search._downloads.clear()
    result = ftp_search.start_download("/dir/Show - 01.mkv")
    assert result["status"] == "queued"
    assert ftp_search._download_queue == ["/dir/Show - 01.mkv"]


def test_finished_download_drops_marker_and_is_reported_done(downloads, monkeypatch):
    dest = downloads.dir / "Show - 01.mkv"
    monkeypatch.setattr(subprocess, "Popen", _FakeCurl(b"complete", 0))
    ftp_search._ftp_download("/dir/Show - 01.mkv", dest)
    assert not ftp_search._incomplete_marker(dest).exists()

    result = ftp_search.start_download("/dir/Show - 01.mkv")
    assert result["status"] == "done"
    assert result["message"] == "Already downloaded"


def test_running_download_reports_progress(downloads, monkeypatch):
    dest = downloads.dir / "Show - 01.mkv"
    monkeypatch.setattr(subprocess, "Popen", _GrowingCurl(chunks=4))
    reports: list[int] = []

    ftp_search._ftp_download("/dir/Show - 01.mkv", dest, on_progress=reports.append)

    assert reports == sorted(reports)
    assert len(set(reports)) >= 2
    assert reports[-1] == dest.stat().st_size == 32


def test_queued_download_gets_its_remote_size(downloads, monkeypatch):
    monkeypatch.setattr(ftp_search, "_lookup_total_async", downloads.originals.lookup_total_async)
    monkeypatch.setattr(ftp_search, "_remote_size", lambda _path: 24, raising=False)

    ftp_search.start_download("/dir/Show - 01.mkv")
    _join_threads("ftp-size-")

    [item] = ftp_search.downloads_snapshot()["items"]
    assert (item["status"], item["total"]) == ("queued", 24)
    assert [("/dir/Show - 01.mkv", "queued", 0, 24)] in downloads.states

    monkeypatch.setattr(ftp_search, "_remote_size", lambda _path: None)
    ftp_search.start_download("/dir/Show - 02.mkv")
    _join_threads("ftp-size-")

    second = ftp_search.downloads_snapshot()["items"][1]
    assert (second["path"], second["status"], second["total"]) == ("/dir/Show - 02.mkv", "queued", None)


def test_download_snapshot_lists_entries_without_local_paths(downloads, monkeypatch):
    (downloads.dir / "Show - 02.mkv").write_bytes(b"complete")

    ftp_search.start_download("/dir/Show - 01.mkv")
    assert len(downloads.states) == 1
    ftp_search.start_download("/dir/Show - 02.mkv")
    assert len(downloads.states) == 2

    snapshot = ftp_search.downloads_snapshot()
    assert snapshot == {
        "configured": True,
        "items": [
            {"path": "/dir/Show - 01.mkv", "name": "Show - 01.mkv", "status": "queued",
             "bytes": 0, "total": None, "error": None},
            {"path": "/dir/Show - 02.mkv", "name": "Show - 02.mkv", "status": "done",
             "bytes": 8, "total": 8, "error": None},
        ],
    }
    assert str(downloads.dir) not in json.dumps(snapshot)
    assert downloads.states[-1] == [
        ("/dir/Show - 01.mkv", "queued", 0, None),
        ("/dir/Show - 02.mkv", "done", 8, 8),
    ]

    monkeypatch.setattr(ftp_search, "_ftp_host", lambda: "")
    assert ftp_search.downloads_snapshot()["configured"] is False


@pytest.mark.parametrize(
    ("ftp_host", "env", "expected"),
    [
        ("host", {}, ("host", 22)),
        ("sftp://host:22", {}, ("host", 22)),
        ("https://host:8443/api", {}, ("host", 22)),
        ("https://host:8443", {"SFTP_PORT": "2200"}, ("host", 2200)),
        ("sftp://host:22", {"FTP_PORT": "2200"}, ("host", 2200)),
        ("user@[::1]:22", {}, ("::1", 22)),
        ("[::1]:443", {}, ("::1", 22)),
    ],
)
def test_sftp_endpoint_prefers_the_env_port_and_ignores_web_ports(monkeypatch, ftp_host, env, expected):
    monkeypatch.delenv("SFTP_PORT", raising=False)
    monkeypatch.delenv("FTP_PORT", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(ftp_search, "_ftp_host", lambda: ftp_host)

    assert ftp_search._parse_sftp_endpoint() == expected


def test_local_failure_reports_its_reason_without_the_local_path(downloads, monkeypatch):
    monkeypatch.setattr(ftp_search, "_pump_download_queue", downloads.originals.pump_download_queue)
    marker = downloads.dir / ".Show - 01.mkv.incomplete"

    def fail(_remote_path, _local_path, **_kwargs):
        raise PermissionError(13, "Permission denied", str(marker))

    monkeypatch.setattr(ftp_search, "_ftp_download", fail)

    ftp_search.start_download("/dir/Show - 01.mkv")
    _join_threads("ftp-dl-")

    [item] = ftp_search.downloads_snapshot()["items"]
    assert item["status"] == "error"
    assert item["error"] == "Permission denied"
    assert str(downloads.dir) not in item["error"]


def test_cancelling_a_running_download_kills_curl_and_deletes_the_partial(downloads, monkeypatch):
    dest = downloads.dir / "Show - 01.mkv"
    stop = ftp_search._StopRequest()

    class AbortAfterFirstChunk(_GrowingCurl):
        def poll(self):
            returncode = super().poll()
            stop.request("abort")
            return returncode

    curl = AbortAfterFirstChunk(chunks=3, until_killed=True)
    monkeypatch.setattr(subprocess, "Popen", curl)

    with pytest.raises(ftp_search.DownloadStopped) as stopped:
        ftp_search._ftp_download("/dir/Show - 01.mkv", dest, stop=stop)

    assert stopped.value.reason == "abort"
    assert curl.killed
    assert not dest.exists()
    assert not ftp_search._incomplete_marker(dest).exists()


def test_aborting_through_the_queue_marks_the_entry_aborted(downloads, monkeypatch):
    monkeypatch.setattr(ftp_search, "_pump_download_queue", downloads.originals.pump_download_queue)
    monkeypatch.setattr(subprocess, "Popen", _GrowingCurl(chunks=1, until_killed=True))
    path = "/dir/Show - 01.mkv"

    ftp_search.start_download(path)
    _wait_for(lambda: ftp_search._downloads[path]["bytes"] > 0)
    assert ftp_search.cancel_download(path) == ({"ok": True, "status": "aborting"}, 200)
    _join_threads("ftp-dl-")

    [item] = ftp_search.downloads_snapshot()["items"]
    assert item["status"] == "aborted"
    assert item["bytes"] > 0
    assert item["error"] is None
    assert ftp_search._stops == {}

    expected = iter([
        lambda s: s == (path, "queued", 0, None),
        lambda s: s == (path, "downloading", 0, None),
        lambda s: s[1] == "downloading" and s[2] > 0,
        lambda s: s[1] == "aborted",
    ])
    step = next(expected)
    for [state] in downloads.states:
        if step(state):
            step = next(expected, None)
            if step is None:
                break
    assert step is None, downloads.states


def test_cancelling_a_queued_download_removes_it(downloads):
    path = "/dir/Show - 01.mkv"
    ftp_search.start_download(path)

    assert ftp_search.cancel_download(path) == ({"ok": True, "status": "removed"}, 200)
    assert ftp_search._download_queue == []
    assert ftp_search.downloads_snapshot()["items"] == []
    assert downloads.states[-1] == []


def test_clearing_finished_keeps_queued_and_active(downloads):
    for status in ("queued", "downloading", "done", "error", "aborted"):
        ftp_search._downloads[f"/dir/{status}.mkv"] = {
            "status": status, "name": f"{status}.mkv", "bytes": 0, "total": None,
        }

    assert ftp_search.clear_finished_downloads() == 3

    items = ftp_search.downloads_snapshot()["items"]
    assert [i["status"] for i in items] == ["queued", "downloading"]
    assert downloads.states[-1] == [
        ("/dir/queued.mkv", "queued", 0, None),
        ("/dir/downloading.mkv", "downloading", 0, None),
    ]


def test_download_routes_cancel_and_clear(downloads):
    client = server.app.test_client()

    def listed():
        return [(i["path"], i["status"]) for i in client.get("/api/ftp/downloads").get_json()["items"]]

    ftp_search.start_download("/dir/Show - 01.mkv")
    assert listed() == [("/dir/Show - 01.mkv", "queued")]

    response = client.post("/api/ftp/download/cancel", json={"path": "/dir/Show - 01.mkv"})
    assert (response.status_code, response.get_json()) == (200, {"ok": True, "status": "removed"})
    assert listed() == []

    response = client.post("/api/ftp/download/cancel", json={"path": "/dir/unknown.mkv"})
    assert (response.status_code, response.get_json()) == (404, {"ok": False, "error": "not_found"})

    response = client.post("/api/ftp/download/cancel", json={})
    assert (response.status_code, response.get_json()) == (400, {"ok": False, "error": "path required"})

    (downloads.dir / "Show - 02.mkv").write_bytes(b"complete")
    ftp_search.start_download("/dir/Show - 02.mkv")
    assert listed() == [("/dir/Show - 02.mkv", "done")]

    response = client.post("/api/ftp/downloads/clear")
    assert (response.status_code, response.get_json()) == (200, {"ok": True, "removed": 1})
    assert listed() == []

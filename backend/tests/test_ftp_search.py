"""SFTP download bookkeeping and curl credential handling."""

from __future__ import annotations

import json
import netrc
import pathlib
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

from konkikai.media import ftp as ftp_search
from konkikai.media import library
from konkikai.media.sftp import connection as sftp_connection
from konkikai.media.sftp import settings as sftp_settings
from konkikai.mpv.client import MpvEvent
from konkikai.web import notifications, server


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
        with pathlib.Path(out).open("ab") as fh:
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

    def __init__(
        self,
        chunks: int = 3,
        *,
        chunk: bytes = b"x" * 8,
        returncode: int = 0,
        until_killed: bool = False,
    ):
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
            with pathlib.Path(self.out).open("ab") as fh:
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


class _CurlFactory:
    """Stands in for `subprocess.Popen`, creating one `_GrowingCurl` per call.

    It keeps the fakes by their `-o` target, records the size of that file when each one started,
    and the maximum number of fakes alive at once.
    """

    def __init__(self, **curl_kwargs):
        self.curl_kwargs = curl_kwargs
        self.by_out: dict[str, list[_GrowingCurl]] = {}
        self.max_live = 0
        self._lock = threading.Lock()

    def __call__(self, cmd, **kwargs):
        curl = _GrowingCurl(**self.curl_kwargs)(cmd, **kwargs)
        curl.start_size = (
            pathlib.Path(curl.out).stat().st_size if pathlib.Path(curl.out).exists() else 0
        )
        with self._lock:
            self.by_out.setdefault(curl.out, []).append(curl)
            live = sum(c.returncode is None for curls in self.by_out.values() for c in curls)
            self.max_live = max(self.max_live, live)
        return curl

    def curls(self, dest) -> list[_GrowingCurl]:
        with self._lock:
            return list(self.by_out.get(str(dest), []))


def _published() -> list[tuple[str, dict]]:
    return [(e["kind"], e["payload"]) for e in notifications.read(None, None, after=0)["entries"]]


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
        pump_download_queue=ftp_search.pump_download_queue,
    )
    states: list[list[tuple]] = []

    def record_states() -> None:
        states.append(
            [
                (i["path"], i["status"], i["bytes"], i["total"])
                for i in ftp_search.downloads_snapshot()["items"]
            ]
        )

    monkeypatch.setenv("FTP_DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(sftp_settings, "configured_host", lambda: "host")
    monkeypatch.setattr(sftp_connection, "server_hostname", lambda: "host")
    monkeypatch.setattr(sftp_connection, "server_port", lambda: 22)
    monkeypatch.setattr(sftp_connection, "netrc_auth", lambda _host: ("user", "pw"))
    monkeypatch.setattr(ftp_search, "pump_download_queue", lambda: None)
    monkeypatch.setattr(ftp_search, "_downloads", {})
    monkeypatch.setattr(ftp_search, "_order", [], raising=False)
    monkeypatch.setattr(ftp_search, "_download_active", 0)
    monkeypatch.setattr(ftp_search, "_stops", {}, raising=False)
    monkeypatch.setattr(ftp_search, "_procs", {}, raising=False)
    monkeypatch.setattr(ftp_search, "_shutting_down", False, raising=False)
    monkeypatch.setattr(ftp_search, "_last_mpv_path", None, raising=False)
    monkeypatch.setattr(ftp_search, "_lookup_total_async", lambda *_a: None, raising=False)
    monkeypatch.setattr(ftp_search, "PROGRESS_INTERVAL_S", 0.01, raising=False)
    monkeypatch.setattr(ftp_search, "_notify_downloads", record_states, raising=False)
    yield SimpleNamespace(dir=tmp_path, states=states, originals=originals)

    # Stop workers left running by a test, before the patched state is restored under them.
    with ftp_search._downloads_lock:
        ftp_search._order.clear()
        for stop in ftp_search._stops.values():
            stop.request("abort")
    _join_threads("ftp-dl-")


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
    assert ftp_search._order == ["/dir/Show - 01.mkv"]


def test_finished_download_drops_marker_and_is_reported_done(downloads, monkeypatch):
    dest = downloads.dir / "Show - 01.mkv"
    monkeypatch.setattr(subprocess, "Popen", _FakeCurl(b"complete", 0))
    ftp_search._ftp_download("/dir/Show - 01.mkv", dest)
    assert not ftp_search._incomplete_marker(dest).exists()

    result = ftp_search.start_download("/dir/Show - 01.mkv")
    assert result["status"] == "done"
    assert result["message"] == "Already downloaded"


@pytest.mark.parametrize(("limit", "expected"), [("", None), ("2M", "2M")])
def test_speed_limit_is_passed_to_curl(downloads, monkeypatch, limit, expected):
    commands: list[list[str]] = []
    curl = _FakeCurl(b"complete", 0)

    def popen(cmd, **kwargs):
        commands.append(cmd)
        return curl(cmd, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(sftp_settings, "speed_limit", lambda: limit)
    ftp_search._ftp_download("/dir/Show - 01.mkv", downloads.dir / "Show - 01.mkv")

    [cmd] = commands
    assert (cmd[cmd.index("--limit-rate") + 1] if "--limit-rate" in cmd else None) == expected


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
    monkeypatch.setattr(sftp_connection, "remote_size", lambda _path: 24, raising=False)

    ftp_search.start_download("/dir/Show - 01.mkv")
    _join_threads("ftp-size-")

    [item] = ftp_search.downloads_snapshot()["items"]
    assert (item["status"], item["total"]) == ("queued", 24)
    assert [("/dir/Show - 01.mkv", "queued", 0, 24)] in downloads.states

    monkeypatch.setattr(sftp_connection, "remote_size", lambda _path: None)
    ftp_search.start_download("/dir/Show - 02.mkv")
    _join_threads("ftp-size-")

    second = ftp_search.downloads_snapshot()["items"][1]
    assert (second["path"], second["status"], second["total"]) == (
        "/dir/Show - 02.mkv",
        "queued",
        None,
    )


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
            {
                "path": "/dir/Show - 01.mkv",
                "name": "Show - 01.mkv",
                "status": "queued",
                "bytes": 0,
                "total": None,
                "error": None,
                "retryable": False,
            },
            {
                "path": "/dir/Show - 02.mkv",
                "name": "Show - 02.mkv",
                "status": "done",
                "bytes": 8,
                "total": 8,
                "error": None,
                "retryable": False,
            },
        ],
    }
    assert str(downloads.dir) not in json.dumps(snapshot)
    assert downloads.states[-1] == [
        ("/dir/Show - 01.mkv", "queued", 0, None),
        ("/dir/Show - 02.mkv", "done", 8, 8),
    ]

    monkeypatch.setattr(sftp_settings, "configured_host", lambda: "")
    assert ftp_search.downloads_snapshot()["configured"] is False


@pytest.mark.parametrize(
    ("ftp_host", "env", "expected"),
    [
        ("host", {}, ("host", 22)),
        ("host:2222", {}, ("host", 2222)),
        ("sftp://host:22", {}, ("host", 22)),
        ("sftp://host:2222", {}, ("host", 2222)),
        ("ftp://host:2121", {}, ("host", 2121)),
        ("https://host:8443/api", {}, ("host", 22)),
        ("https://host:8443", {"SFTP_PORT": "2200"}, ("host", 2200)),
        ("sftp://host:22", {"FTP_PORT": "2200"}, ("host", 2200)),
        ("host:2222", {"SFTP_PORT": "2200"}, ("host", 2200)),
        ("user@[::1]:22", {}, ("::1", 22)),
        ("user@[::1]:2222", {}, ("::1", 2222)),
        ("[::1]:443", {}, ("::1", 443)),
        ("https://[::1]:443", {}, ("::1", 22)),
    ],
)
def test_sftp_endpoint_prefers_the_env_port_and_ignores_web_ports(
    monkeypatch, ftp_host, env, expected
):
    monkeypatch.delenv("SFTP_PORT", raising=False)
    monkeypatch.delenv("FTP_PORT", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sftp_settings, "configured_host", lambda: ftp_host)

    assert sftp_connection.parse_endpoint() == expected


def test_local_failure_reports_its_reason_without_the_local_path(downloads, monkeypatch):
    monkeypatch.setattr(ftp_search, "pump_download_queue", downloads.originals.pump_download_queue)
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
    assert _published() == [
        (
            "download_failed",
            {"name": "Show - 01.mkv", "path": "/dir/Show - 01.mkv", "error": "Permission denied"},
        ),
    ]


def test_retrying_a_failed_download_resumes_its_partial(downloads, monkeypatch):
    monkeypatch.setattr(ftp_search, "pump_download_queue", downloads.originals.pump_download_queue)
    dest = downloads.dir / "Show - 01.mkv"

    def fail(_remote_path, local_path, **_kwargs):
        local_path.write_bytes(b"partial")
        raise RuntimeError("connection reset")

    monkeypatch.setattr(ftp_search, "_ftp_download", fail)
    ftp_search.start_download("/dir/Show - 01.mkv")
    _join_threads("ftp-dl-")
    [item] = ftp_search.downloads_snapshot()["items"]
    assert (item["status"], item["retryable"]) == ("error", True)

    resumed_from = []

    def finish(_remote_path, local_path, **_kwargs):
        resumed_from.append(local_path.read_bytes())
        local_path.write_bytes(b"partial-complete")

    monkeypatch.setattr(ftp_search, "_ftp_download", finish)
    ftp_search.start_download("/dir/Show - 01.mkv")
    _join_threads("ftp-dl-")

    assert resumed_from == [b"partial"]
    [item] = ftp_search.downloads_snapshot()["items"]
    assert (item["status"], item["retryable"]) == ("done", False)
    assert dest.read_bytes() == b"partial-complete"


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
    monkeypatch.setattr(ftp_search, "pump_download_queue", downloads.originals.pump_download_queue)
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

    expected = iter(
        [
            lambda s: s == (path, "queued", 0, None),
            lambda s: s == (path, "downloading", 0, None),
            lambda s: s[1] == "downloading" and s[2] > 0,
            lambda s: s[1] == "aborted",
        ]
    )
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
    assert ftp_search._order == []
    assert ftp_search.downloads_snapshot()["items"] == []
    assert downloads.states[-1] == []


def test_clearing_finished_keeps_queued_and_active(downloads):
    for status in ("queued", "downloading", "done", "error", "aborted"):
        ftp_search._downloads[f"/dir/{status}.mkv"] = {
            "status": status,
            "name": f"{status}.mkv",
            "bytes": 0,
            "total": None,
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
        return [
            (i["path"], i["status"]) for i in client.get("/api/ftp/downloads").get_json()["items"]
        ]

    ftp_search.start_download("/dir/Show - 01.mkv")
    assert listed() == [("/dir/Show - 01.mkv", "queued")]

    response = client.post("/api/ftp/download/cancel", json={"path": "/dir/Show - 01.mkv"})
    assert (response.status_code, response.get_json()) == (200, {"ok": True, "status": "removed"})
    assert listed() == []

    response = client.post("/api/ftp/download/cancel", json={"path": "/dir/unknown.mkv"})
    assert (response.status_code, response.get_json()) == (404, {"ok": False, "error": "not_found"})

    response = client.post("/api/ftp/download/cancel", json={})
    assert (response.status_code, response.get_json()) == (
        400,
        {"ok": False, "error": "path required"},
    )

    (downloads.dir / "Show - 02.mkv").write_bytes(b"complete")
    ftp_search.start_download("/dir/Show - 02.mkv")
    assert listed() == [("/dir/Show - 02.mkv", "done")]

    response = client.post("/api/ftp/downloads/clear")
    assert (response.status_code, response.get_json()) == (200, {"ok": True, "removed": 1})
    assert listed() == []


@pytest.fixture
def scheduler(downloads, monkeypatch):
    """The real scheduler with one slot, and curl fakes that run until killed.

    `held` records, for every run the pump starts, how many slots other runs held at that moment.
    The pump creates the run's stop request under `_downloads_lock` before taking the slot,
    so this does not depend on timing: a displaced worker holds its slot until its `finally`.
    """
    monkeypatch.setattr(ftp_search, "pump_download_queue", downloads.originals.pump_download_queue)
    monkeypatch.setattr(sftp_settings, "max_concurrent_downloads", lambda: 1)
    factory = _CurlFactory(chunks=1, until_killed=True)
    factory.held = []

    class RecordingStopRequest(ftp_search._StopRequest):
        def __init__(self, *args, **kwargs):
            factory.held.append(ftp_search._download_active)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(ftp_search, "_StopRequest", RecordingStopRequest)
    monkeypatch.setattr(subprocess, "Popen", factory)
    return factory


def _status(path: str) -> str | None:
    with ftp_search._downloads_lock:
        return (ftp_search._downloads.get(path) or {}).get("status")


def _start_running(path: str) -> None:
    ftp_search.start_download(path)
    _wait_for(lambda: _status(path) == "downloading" and ftp_search._downloads[path]["bytes"] > 0)


def test_dragging_a_queued_download_into_a_running_slot_displaces_the_last_running(
    downloads, scheduler
):
    a, b = "/dir/Show - 01.mkv", "/dir/Show - 02.mkv"
    dest_a = downloads.dir / "Show - 01.mkv"
    _start_running(a)
    ftp_search.start_download(b)
    assert _status(b) == "queued"

    assert ftp_search.move_download(b, 0) == ({"ok": True, "index": 0}, 200)
    _wait_for(lambda: _status(a) == "queued" and _status(b) == "downloading")

    [curl_a] = scheduler.curls(dest_a)
    assert curl_a.killed
    assert ftp_search._order == [b, a]
    assert dest_a.stat().st_size > 0
    assert ftp_search._incomplete_marker(dest_a).exists()
    assert ftp_search._downloads[a]["bytes"] > 0
    assert scheduler.max_live == 1
    assert scheduler.held == [0, 0]


def test_changing_the_limit_starts_or_displaces_downloads(downloads, scheduler, monkeypatch):
    a, b = "/dir/Show - 01.mkv", "/dir/Show - 02.mkv"
    _start_running(a)
    ftp_search.start_download(b)
    assert _status(b) == "queued"

    monkeypatch.setattr(sftp_settings, "max_concurrent_downloads", lambda: 2)
    ftp_search.pump_download_queue()
    _wait_for(lambda: _status(b) == "downloading")
    assert _status(a) == "downloading"

    monkeypatch.setattr(sftp_settings, "max_concurrent_downloads", lambda: 1)
    ftp_search.pump_download_queue()
    _wait_for(lambda: _status(b) == "queued")
    assert _status(a) == "downloading"
    assert ftp_search._order == [a, b]


def test_pausing_a_running_download_keeps_the_partial_and_starts_the_next(downloads, scheduler):
    a, b = "/dir/Show - 01.mkv", "/dir/Show - 02.mkv"
    dest_a = downloads.dir / "Show - 01.mkv"
    _start_running(a)
    ftp_search.start_download(b)

    assert ftp_search.pause_download(a) == ({"ok": True, "status": "pausing"}, 200)
    _wait_for(lambda: _status(a) == "paused" and _status(b) == "downloading")

    assert ftp_search._order.index(a) == 0
    assert dest_a.stat().st_size > 0
    assert ftp_search._incomplete_marker(dest_a).exists()
    assert scheduler.max_live == 1


def test_pausing_a_queued_download_holds_it(downloads, scheduler):
    a, b, c = "/dir/Show - 01.mkv", "/dir/Show - 02.mkv", "/dir/Show - 03.mkv"
    _start_running(a)
    ftp_search.start_download(b)
    ftp_search.start_download(c)

    assert ftp_search.pause_download(b) == ({"ok": True, "status": "paused"}, 200)
    assert ftp_search.cancel_download(a) == ({"ok": True, "status": "aborting"}, 200)
    _wait_for(lambda: _status(c) == "downloading")

    assert _status(a) == "aborted"
    assert _status(b) == "paused"
    assert ftp_search._order == [b, c]


def test_resuming_a_paused_download_competes_by_position(downloads, scheduler):
    a, b = "/dir/Show - 01.mkv", "/dir/Show - 02.mkv"
    dest_a, dest_b = downloads.dir / "Show - 01.mkv", downloads.dir / "Show - 02.mkv"
    _start_running(a)
    ftp_search.start_download(b)
    ftp_search.pause_download(a)
    _wait_for(lambda: _status(a) == "paused" and _status(b) == "downloading")
    partial = dest_a.stat().st_size

    assert ftp_search.resume_download(a) == ({"ok": True, "status": "queued"}, 200)
    # Status becomes downloading under the lock before the worker reaches Popen;
    # wait for the resumed curl so we do not race the factory list.
    _wait_for(
        lambda: (
            _status(a) == "downloading"
            and _status(b) == "queued"
            and len(scheduler.curls(dest_a)) >= 2
        )
    )

    [curl_b] = scheduler.curls(dest_b)
    assert curl_b.killed
    _first, second = scheduler.curls(dest_a)
    assert second.start_size == partial > 0
    assert ftp_search._order == [a, b]
    assert scheduler.max_live == 1


def test_shutdown_stops_downloads_and_keeps_partials(downloads, scheduler):
    a, b, c = "/dir/Show - 01.mkv", "/dir/Show - 02.mkv", "/dir/Show - 03.mkv"
    dest_a = downloads.dir / "Show - 01.mkv"
    _start_running(a)
    ftp_search.start_download(b)
    ftp_search.start_download(c)
    ftp_search.pause_download(c)
    recorded = len(downloads.states)

    ftp_search.shutdown_downloads()

    [curl_a] = scheduler.curls(dest_a)
    assert curl_a.killed
    assert ftp_search._download_active == 0
    assert ftp_search._order == []
    assert b not in ftp_search._downloads
    assert c not in ftp_search._downloads
    assert dest_a.stat().st_size > 0
    assert ftp_search._incomplete_marker(dest_a).exists()
    after = downloads.states[recorded:]
    assert after
    assert all(status != "error" for state in after for _path, status, *_rest in state)
    assert ftp_search.start_download("/dir/Show - 04.mkv") == {
        "ok": False,
        "error": "shutting_down",
    }


def test_abort_overrides_a_pending_displacement():
    stop = ftp_search._StopRequest()
    stop.request("displace")
    stop.request("abort")
    assert stop.reason == "abort"

    stop = ftp_search._StopRequest()
    stop.request("abort")
    stop.request("pause")
    assert stop.reason == "abort"


def test_abort_after_curl_died_from_a_displacement_still_deletes(downloads, monkeypatch):
    monkeypatch.setattr(ftp_search, "pump_download_queue", downloads.originals.pump_download_queue)
    path = "/dir/Show - 01.mkv"
    dest = downloads.dir / "Show - 01.mkv"

    def displaced_then_aborted(_remote_path, local_path, *, stop, **_kwargs):
        local_path.write_bytes(b"partial")
        ftp_search._incomplete_marker(local_path).touch()
        stop.request("displace")
        # curl is dead and the displacement was read; the abort arrives before the worker records it.
        stop.request("abort")
        raise ftp_search.DownloadStopped("displace")

    monkeypatch.setattr(ftp_search, "_ftp_download", displaced_then_aborted)

    ftp_search.start_download(path)
    _join_threads("ftp-dl-")

    assert _status(path) == "aborted"
    assert path not in ftp_search._order
    assert not dest.exists()
    assert not ftp_search._incomplete_marker(dest).exists()


def test_abort_wins_over_a_curl_failure_it_raced_with(downloads, monkeypatch):
    monkeypatch.setattr(ftp_search, "pump_download_queue", downloads.originals.pump_download_queue)
    path = "/dir/Show - 01.mkv"
    dest = downloads.dir / "Show - 01.mkv"

    def aborted_then_failed(_remote_path, local_path, *, stop, **_kwargs):
        local_path.write_bytes(b"partial")
        ftp_search._incomplete_marker(local_path).touch()
        # curl failed on its own after the last stop check; the abort arrives before the worker records it.
        stop.request("abort")
        raise RuntimeError("curl: (18) transfer closed (kept partial 7 bytes for resume)")

    monkeypatch.setattr(ftp_search, "_ftp_download", aborted_then_failed)

    ftp_search.start_download(path)
    _join_threads("ftp-dl-")

    [item] = ftp_search.downloads_snapshot()["items"]
    assert (item["status"], item["error"]) == ("aborted", None)
    assert path not in ftp_search._order
    assert not dest.exists()
    assert not ftp_search._incomplete_marker(dest).exists()
    assert _published() == []


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_failing_failure_announcement_does_not_stall_the_queue(downloads, monkeypatch):
    monkeypatch.setattr(ftp_search, "pump_download_queue", downloads.originals.pump_download_queue)
    monkeypatch.setattr(sftp_settings, "max_concurrent_downloads", lambda: 1)
    a, b = "/dir/Show - 01.mkv", "/dir/Show - 02.mkv"
    release_a = threading.Event()
    started: list[str] = []

    def fake_download(remote_path, _local_path, **_kwargs):
        started.append(remote_path)
        if remote_path == a:
            assert release_a.wait(5.0)
            raise RuntimeError("curl: (7) connection refused")

    publish = notifications.publish

    def failing_publish(kind, payload, **kwargs):
        if kind == "download_failed":
            raise RuntimeError("notification log unavailable")
        return publish(kind, payload, **kwargs)

    monkeypatch.setattr(ftp_search, "_ftp_download", fake_download)
    monkeypatch.setattr(notifications, "publish", failing_publish)

    ftp_search.start_download(a)
    ftp_search.start_download(b)
    assert _status(b) == "queued"
    release_a.set()

    _wait_for(lambda: _status(b) == "done")
    assert started == [a, b]
    assert _status(a) == "error"


def test_a_finished_download_invalidates_the_media_index(downloads, monkeypatch):
    monkeypatch.setattr(ftp_search, "pump_download_queue", downloads.originals.pump_download_queue)
    path = "/dir/Show - 01.mkv"
    invalidated: list[str | None] = []

    def fake_download(_remote_path, local_path, **_kwargs):
        local_path.write_bytes(b"complete")

    monkeypatch.setattr(ftp_search, "_ftp_download", fake_download)
    monkeypatch.setattr(library, "invalidate", lambda: invalidated.append(_status(path)))

    ftp_search.start_download(path)
    _wait_for(lambda: _status(path) == "done")
    _join_threads("ftp-dl-")

    assert invalidated == ["done"]


def test_a_download_invalidates_the_media_index_once_its_file_has_data(downloads, monkeypatch):
    monkeypatch.setattr(ftp_search, "pump_download_queue", downloads.originals.pump_download_queue)
    monkeypatch.setattr(subprocess, "Popen", _GrowingCurl(chunks=4))
    path = "/dir/Show - 01.mkv"
    dest = downloads.dir / "Show - 01.mkv"
    invalidated: list[tuple[str, int]] = []

    def record() -> None:
        # Read without `_downloads_lock`: `_delete_partial` invalidates under it.
        status = ftp_search._downloads[path]["status"]
        invalidated.append((status, dest.stat().st_size if dest.exists() else 0))

    monkeypatch.setattr(library, "invalidate", record)

    ftp_search.start_download(path)
    _wait_for(lambda: _status(path) == "done")
    _join_threads("ftp-dl-")

    [(status, size), *rest] = invalidated
    assert status == "downloading", invalidated
    assert size > 0, invalidated
    assert [s for s, _size in rest] == ["done"], invalidated


def test_queue_position_counts_only_waiting_downloads(downloads, scheduler, monkeypatch):
    monkeypatch.setattr(sftp_settings, "max_concurrent_downloads", lambda: 2)
    _start_running("/dir/Show - 01.mkv")
    _start_running("/dir/Show - 02.mkv")

    result = ftp_search.start_download("/dir/Show - 03.mkv")

    assert result["message"] == "Queued (position 1, max 2 concurrent)"


def test_aborting_a_paused_download_deletes_its_partial(downloads):
    path = "/dir/Show - 01.mkv"
    dest = downloads.dir / "Show - 01.mkv"
    dest.write_bytes(b"partial")
    ftp_search._incomplete_marker(dest).touch()
    ftp_search._downloads[path] = {
        "status": "paused",
        "name": dest.name,
        "local_path": str(dest),
        "bytes": 7,
        "total": None,
    }
    ftp_search._order.append(path)

    assert ftp_search.cancel_download(path) == ({"ok": True, "status": "aborted"}, 200)

    assert _status(path) == "aborted"
    assert ftp_search._order == []
    assert not dest.exists()
    assert not ftp_search._incomplete_marker(dest).exists()
    assert downloads.states[-1] == [(path, "aborted", 7, None)]


def test_snapshot_lists_the_queue_in_order(downloads):
    a, b, c, done = (f"/dir/Show - 0{n}.mkv" for n in range(1, 5))
    (downloads.dir / "Show - 04.mkv").write_bytes(b"complete")
    ftp_search.start_download(a)
    ftp_search.start_download(done)
    ftp_search.start_download(b)
    ftp_search.start_download(c)

    assert ftp_search.move_download(c, 0) == ({"ok": True, "index": 0}, 200)
    assert ftp_search.move_download(a, 99) == ({"ok": True, "index": 2}, 200)
    assert ftp_search.move_download(b, -5) == ({"ok": True, "index": 0}, 200)

    items = ftp_search.downloads_snapshot()["items"]
    assert [(i["path"], i["status"]) for i in items] == [
        (b, "queued"),
        (c, "queued"),
        (a, "queued"),
        (done, "done"),
    ]
    assert [s[0] for s in downloads.states[-1]] == [b, c, a, done]


def test_pause_resume_move_routes(downloads):
    client = server.app.test_client()
    a, b = "/dir/Show - 01.mkv", "/dir/Show - 02.mkv"

    def post(route, body):
        response = client.post(route, json=body)
        return response.status_code, response.get_json()

    def listed():
        return [
            (i["path"], i["status"]) for i in client.get("/api/ftp/downloads").get_json()["items"]
        ]

    ftp_search.start_download(a)
    ftp_search.start_download(b)

    path_required = (400, {"ok": False, "error": "path required"})
    assert post("/api/ftp/download/pause", {}) == path_required
    assert post("/api/ftp/download/resume", {}) == path_required
    assert post("/api/ftp/download/move", {"index": 0}) == path_required
    index_required = (400, {"ok": False, "error": "index required"})
    assert post("/api/ftp/download/move", {"path": a}) == index_required
    assert post("/api/ftp/download/move", {"path": a, "index": "1"}) == index_required

    not_found = (404, {"ok": False, "error": "not_found"})
    assert post("/api/ftp/download/pause", {"path": "/dir/unknown.mkv"}) == not_found
    assert post("/api/ftp/download/resume", {"path": "/dir/unknown.mkv"}) == not_found
    assert post("/api/ftp/download/move", {"path": "/dir/unknown.mkv", "index": 0}) == not_found
    assert post("/api/ftp/download/resume", {"path": b}) == not_found

    assert post("/api/ftp/download/pause", {"path": a}) == (200, {"ok": True, "status": "paused"})
    assert listed() == [(a, "paused"), (b, "queued")]

    assert post("/api/ftp/download/resume", {"path": a}) == (200, {"ok": True, "status": "queued"})
    assert listed() == [(a, "queued"), (b, "queued")]

    assert post("/api/ftp/download/move", {"path": b, "index": 0}) == (
        200,
        {"ok": True, "index": 0},
    )
    assert listed() == [(b, "queued"), (a, "queued")]


def test_marker_records_the_remote_path(downloads, monkeypatch):
    dest = downloads.dir / "Show - 01.mkv"
    monkeypatch.setattr(subprocess, "Popen", _FakeCurl(b"partial", 18))
    with pytest.raises(RuntimeError, match="kept partial"):
        ftp_search._ftp_download("dir//Show - 01.mkv", dest)

    assert (
        ftp_search._incomplete_marker(dest).read_text(encoding="utf-8").strip()
        == "/dir/Show - 01.mkv"
    )


def _partial(downloads, name: str = "Show - 01.mkv", remote: str = "/dir/Show - 01.mkv"):
    """A partial file in the download directory whose marker holds `remote`."""
    dest = downloads.dir / name
    dest.write_bytes(b"partial")
    ftp_search._incomplete_marker(dest).write_text(
        remote + "\n" if remote else "", encoding="utf-8"
    )
    return dest


def test_playing_a_partial_resumes_its_download(downloads):
    partial = _partial(downloads)
    ftp_search.start_download("/dir/Other - 01.mkv")

    ftp_search.resume_partial_for_playback(str(partial))

    assert ftp_search._order == ["/dir/Show - 01.mkv", "/dir/Other - 01.mkv"]
    entry = ftp_search._downloads["/dir/Show - 01.mkv"]
    assert (entry["status"], entry["bytes"]) == ("queued", 7)


def test_playing_a_queued_partial_moves_it_to_the_top(downloads):
    partial = _partial(downloads)
    a, b, p, c = "/dir/A - 01.mkv", "/dir/B - 01.mkv", "/dir/Show - 01.mkv", "/dir/C - 01.mkv"
    for path in (a, b, p, c):
        ftp_search.start_download(path)
    assert ftp_search._order.index(p) == 2

    ftp_search.resume_partial_for_playback(str(partial))

    assert ftp_search._order == [p, a, b, c]


def test_playing_a_paused_partial_resumes_it(downloads):
    partial = _partial(downloads)
    a, p, b = "/dir/A - 01.mkv", "/dir/Show - 01.mkv", "/dir/B - 01.mkv"
    for path in (a, p, b):
        ftp_search.start_download(path)
    ftp_search.pause_download(p)
    assert _status(p) == "paused"

    ftp_search.resume_partial_for_playback(str(partial))

    assert ftp_search._order == [p, a, b]
    assert _status(p) == "queued"


def test_playing_a_partial_announces_the_resume(downloads):
    partial = _partial(downloads)
    paused = _partial(downloads, "Show - 02.mkv", "/dir/Show - 02.mkv")
    ftp_search.start_download("/dir/Show - 02.mkv")
    ftp_search.pause_download("/dir/Show - 02.mkv")
    assert _published() == []

    ftp_search.resume_partial_for_playback(str(partial))
    assert _published() == [
        ("download_resumed", {"name": "Show - 01.mkv", "path": "/dir/Show - 01.mkv"}),
    ]

    ftp_search.resume_partial_for_playback(str(paused))
    assert _published()[1:] == [
        ("download_resumed", {"name": "Show - 02.mkv", "path": "/dir/Show - 02.mkv"}),
    ]


def test_replaying_a_resumed_partial_does_not_announce_again(downloads):
    partial = _partial(downloads)
    ftp_search.start_download("/dir/Other - 01.mkv")

    ftp_search.resume_partial_for_playback(str(partial))
    ftp_search.resume_partial_for_playback(str(partial))

    assert [kind for kind, _payload in _published()] == ["download_resumed"]


def test_playing_a_partial_without_remote_path_reports_a_failure(downloads):
    partial = _partial(downloads, remote="")

    ftp_search.resume_partial_for_playback(str(partial))

    [item] = ftp_search.downloads_snapshot()["items"]
    assert (item["name"], item["status"], item["bytes"]) == ("Show - 01.mkv", "error", 7)
    assert "remote path" in item["error"]
    assert item["retryable"] is False
    assert str(downloads.dir) not in json.dumps(item)
    assert ftp_search._order == []
    assert downloads.states
    expected = [
        (
            "download_failed",
            {"name": "Show - 01.mkv", "path": "Show - 01.mkv", "error": item["error"]},
        )
    ]
    assert _published() == expected

    ftp_search.resume_partial_for_playback(str(partial))
    assert _published() == expected
    assert str(downloads.dir) not in json.dumps(notifications.read(None, None, after=0))


def test_playing_a_complete_file_does_nothing(downloads):
    complete = downloads.dir / "Show - 01.mkv"
    complete.write_bytes(b"complete")

    ftp_search.resume_partial_for_playback(str(complete))
    ftp_search.resume_partial_for_playback("https://example.org/Show - 01.mkv")

    assert ftp_search._downloads == {}
    assert ftp_search._order == []
    assert downloads.states == []


def test_partial_resume_route(downloads):
    client = server.app.test_client()

    def post(body):
        response = client.post("/api/ftp/partial/resume", json=body)
        return response.status_code, response.get_json()

    name_required = (400, {"ok": False, "error": "name required"})
    for name in (None, "", "/", "///", ".", "..", "sub/.."):
        assert post({} if name is None else {"name": name}) == name_required, name
    assert post({"name": "Nope - 01.mkv"}) == (404, {"ok": False, "error": "not_partial"})

    _partial(downloads, name="Unknown - 01.mkv", remote="")
    assert post({"name": "Unknown - 01.mkv"}) == (409, {"ok": False, "error": "remote_unknown"})

    _partial(downloads)
    status, body = post({"name": "sub/Show - 01.mkv"})
    assert (status, body["status"], body["path"]) == (200, "queued", "/dir/Show - 01.mkv")
    assert str(downloads.dir) not in json.dumps(body)


def test_mpv_path_change_resumes_partials(monkeypatch):
    seen: list[object] = []
    monkeypatch.setattr(ftp_search, "on_mpv_path", seen.append)

    server._resume_partial_on_load(MpvEvent("property", "path", "/x.mkv"))
    server._resume_partial_on_load(MpvEvent("property", "pause", True))
    server._resume_partial_on_load(MpvEvent("event", "file-loaded", None))

    assert seen == ["/x.mkv"]


def test_repeated_mpv_path_is_ignored(downloads, monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(ftp_search, "resume_partial_for_playback", seen.append)

    def select(path):
        ftp_search.on_mpv_path(path)
        _join_threads("ftp-resume")

    select("/a.mkv")
    select("/a.mkv")
    assert seen == ["/a.mkv"]

    select(None)
    select("/a.mkv")
    assert seen == ["/a.mkv", "/a.mkv"]


def test_startup_lists_partials_as_paused(downloads):
    _partial(downloads, "B - 01.mkv", "/dir/B - 01.mkv")
    _partial(downloads, "A - 01.mkv", "/dir//A - 01.mkv")
    _partial(downloads, "Old - 01.mkv", remote="")
    (downloads.dir / "Done - 01.mkv").write_bytes(b"complete")
    ftp_search._incomplete_marker(downloads.dir / "Gone - 01.mkv").write_text(
        "/dir/Gone - 01.mkv\n"
    )
    ftp_search.start_download("/dir/B - 01.mkv")

    assert ftp_search.discover_partials() == 1

    assert ftp_search._order == ["/dir/B - 01.mkv", "/dir/A - 01.mkv"]
    assert downloads.states[-1] == [
        ("/dir/B - 01.mkv", "queued", 7, None),
        ("/dir/A - 01.mkv", "paused", 7, None),
    ]


def test_startup_listing_looks_up_sizes(downloads, monkeypatch):
    monkeypatch.setattr(ftp_search, "_lookup_total_async", downloads.originals.lookup_total_async)
    monkeypatch.setattr(sftp_connection, "remote_size", lambda _path: 24)
    _partial(downloads)

    ftp_search.discover_partials()
    _join_threads("ftp-size-")

    [item] = ftp_search.downloads_snapshot()["items"]
    assert (item["status"], item["bytes"], item["total"]) == ("paused", 7, 24)


def test_playing_a_discovered_partial_resumes_it(downloads):
    partial = _partial(downloads)
    ftp_search.discover_partials()

    ftp_search.resume_partial_for_playback(str(partial))

    assert _status("/dir/Show - 01.mkv") == "queued"


def test_requesting_a_paused_download_resumes_it(downloads):
    a, b = "/dir/A - 01.mkv", "/dir/B - 01.mkv"
    for path in (a, b):
        ftp_search.start_download(path)
    ftp_search.pause_download(b)
    notified = len(downloads.states)

    response = ftp_search.start_download(b)

    assert (response["status"], response["message"]) == ("queued", "Download resumed")
    assert ftp_search._order == [a, b]
    assert len(downloads.states) == notified + 1


def test_requesting_a_queued_download_keeps_it(downloads):
    ftp_search.start_download("/dir/A - 01.mkv")
    notified = len(downloads.states)

    response = ftp_search.start_download("/dir/A - 01.mkv")

    assert (response["status"], response["message"]) == ("queued", "Download already in progress")
    assert len(downloads.states) == notified


def _broken_config(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    path.write_text("[downloads\n", encoding="utf-8")
    monkeypatch.setenv("KONKIKAI_CONFIG", str(path))


def test_broken_config_yields_the_default_download_dir(tmp_path, monkeypatch, caplog):
    _broken_config(tmp_path, monkeypatch)
    monkeypatch.delenv("FTP_DOWNLOAD_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))

    with caplog.at_level("WARNING", logger="konkikai.media.sftp.settings"):
        assert (
            sftp_settings.download_dir() == (tmp_path / "home" / "Downloads" / "konkikai").resolve()
        )
    assert "using the default" in caplog.text


def test_download_dir_env_wins_over_a_broken_config(tmp_path, monkeypatch):
    _broken_config(tmp_path, monkeypatch)
    monkeypatch.setenv("FTP_DOWNLOAD_DIR", str(tmp_path / "dl"))

    assert sftp_settings.download_dir() == (tmp_path / "dl").resolve()


def test_resolve_search_script_prefers_frozen_exe_dir_over_cwd(tmp_path, monkeypatch):
    exe_dir = tmp_path / "app"
    cwd = tmp_path / "cwd"
    exe_dir.mkdir()
    cwd.mkdir()
    (exe_dir / "pcs_search.py").write_text("exe\n", encoding="utf-8")
    (cwd / "pcs_search.py").write_text("cwd\n", encoding="utf-8")
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(
        ftp_search.sys if hasattr(ftp_search, "sys") else __import__("sys"),
        "frozen",
        True,
        raising=False,
    )
    import sys

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "konkikai.exe"), raising=False)
    assert ftp_search._resolve_search_script("pcs_search.py") == str(
        (exe_dir / "pcs_search.py").resolve()
    )


def test_resolve_search_script_ignores_cwd_when_not_frozen(tmp_path, monkeypatch):
    script = tmp_path / "pcs_search.py"
    script.write_text("print('ok')\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    import sys

    monkeypatch.setattr(sys, "frozen", False, raising=False)
    # Not absolute, not on PATH → None (cwd must not win)
    assert ftp_search._resolve_search_script("pcs_search.py") is None


def test_search_script_argv_uses_sys_executable_when_unfrozen(tmp_path, monkeypatch):
    import sys

    script = tmp_path / "pcs_search.py"
    script.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    argv = ftp_search._search_script_argv(str(script))
    assert argv == [sys.executable, str(script)]


def test_search_script_argv_frozen_uses_path_python(tmp_path, monkeypatch):
    import sys

    script = tmp_path / "pcs_search.py"
    script.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "konkikai.exe"))
    monkeypatch.setattr(
        ftp_search, "_python_for_search_script", lambda: str(tmp_path / "python.exe")
    )
    argv = ftp_search._search_script_argv(str(script))
    assert argv == [str(tmp_path / "python.exe"), str(script)]


def test_search_script_argv_frozen_without_python_returns_none(tmp_path, monkeypatch):
    import sys

    script = tmp_path / "pcs_search.py"
    script.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ftp_search, "_python_for_search_script", lambda: None)
    assert ftp_search._search_script_argv(str(script)) is None


def test_search_script_argv_posix_executable_py_keeps_shebang(tmp_path, monkeypatch):
    import sys

    script = tmp_path / "pcs_search.py"
    script.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert ftp_search._search_script_argv(str(script)) == [str(script)]


def test_search_script_refuses_bat_on_windows(tmp_path, monkeypatch):
    import sys

    script = tmp_path / "search.bat"
    script.write_text("@echo off\n", encoding="utf-8")
    monkeypatch.setattr(sys, "platform", "win32")
    assert ftp_search._search_script_argv(str(script)) is None


def test_search_via_script_runs_a_python_helper(tmp_path, monkeypatch):
    import sys

    script = tmp_path / "pcs_search.py"
    script.write_text(
        "import sys\nprint('/media/library/' + sys.argv[1] + '.mkv')\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("KONKIKAI_SEARCH_SCRIPT", str(script))
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    rows = ftp_search.search_via_script("Show")
    assert rows == [
        {
            "name": "Show.mkv",
            "path": "/media/library/Show.mkv",
            "source": "script",
        }
    ]

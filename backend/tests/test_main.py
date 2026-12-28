"""Tests for the command line and the app window it opens."""

from __future__ import annotations

import subprocess
import sys
import threading
from importlib.metadata import version
from types import SimpleNamespace

import pytest

from konkikai import app_window
from konkikai.__main__ import main
from konkikai.backend import BackendStartError

URL = "http://127.0.0.1:4321"


class _FakeBackend:
    """Records the calls, and waits until a shutdown is requested."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.options: dict[str, object] = {}
        self.start_error: BackendStartError | None = None
        self.shutdown_requested = threading.Event()

    def __call__(self, **options: object) -> _FakeBackend:
        self.options = options
        return self

    def start(self) -> str:
        self.calls.append("start")
        if self.start_error:
            raise self.start_error
        return URL

    def wait(self) -> None:
        self.calls.append("wait")
        assert self.shutdown_requested.wait(5)

    def request_shutdown(self, reason: str) -> None:
        self.shutdown_requested.set()

    def stop(self) -> None:
        self.calls.append("stop")


class _FakeBrowser:
    pid = 4711

    def __init__(self) -> None:
        self.commands: list[list[str]] = []
        self.exited = threading.Event()
        self.code = 0

    def __call__(self, command: list[str], **_: object) -> _FakeBrowser:
        self.commands.append(command)
        return self

    def exit(self, code: int) -> None:
        self.code = code
        self.exited.set()

    def wait(self) -> int:
        assert self.exited.wait(5)
        return self.code

    def poll(self) -> int | None:
        return self.code if self.exited.is_set() else None

    def terminate(self) -> None:
        self.exit(-15)


@pytest.fixture
def backend(monkeypatch):
    fake = _FakeBackend()
    monkeypatch.setattr("konkikai.backend.Backend", fake)
    return fake


@pytest.fixture
def browser(monkeypatch, tmp_path):
    fake = _FakeBrowser()
    monkeypatch.setattr(app_window.paths, "data_dir", lambda: tmp_path)
    if sys.platform == "win32":
        # The made-up pid may belong to a real process, which the job would end.
        monkeypatch.setattr("konkikai.winjob.assign_pid_to_job", lambda _: True)
        monkeypatch.setattr("konkikai.winwindow.wait_for_closed_window", lambda _: False)
        monkeypatch.setattr("konkikai.winwindow.profile_browser_pid", lambda _: None)
    monkeypatch.setattr(subprocess, "Popen", fake)
    monkeypatch.setattr(app_window, "find_browser", lambda: "chromium")
    return fake


def test_version_is_the_one_of_the_package(backend, capsys):
    backend.shutdown_requested.set()

    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])

    assert exit_info.value.code == 0
    assert capsys.readouterr().out == f"konkikai {version('konkikai')}\n"


@pytest.mark.parametrize(
    ("argv", "port"),
    [([], 5000), (["--app"], 0), (["--app", "--port", "5001"], 5001)],
)
def test_the_app_window_reuses_the_last_port_by_default(backend, browser, argv, port):
    backend.start_error = BackendStartError("stop here")

    main(argv)

    assert backend.options["port"] == port


def test_closing_the_app_window_stops_the_backend(monkeypatch, backend, browser):
    monkeypatch.setattr(app_window, "HANDOFF_S", 0.0)
    browser.exit(0)

    assert main(["--app"]) == 0

    assert len(browser.commands) == 1
    assert f"--app={URL}/" in browser.commands[0]
    assert backend.calls == ["start", "wait", "stop"]


def test_a_browser_that_hands_its_window_off_keeps_the_backend(backend, browser):
    window = app_window.AppWindow("chromium", URL, on_close=backend.request_shutdown)
    browser.exit(0)
    window.watcher.join(5)

    assert not window.watcher.is_alive()
    assert not backend.shutdown_requested.is_set()


@pytest.fixture
def windows(monkeypatch, browser):
    """Pretend to run on Windows, where the processes in `closing` close their window."""
    fake = SimpleNamespace(closing=set(), profile_pid=None)
    winwindow = SimpleNamespace(
        wait_for_closed_window=lambda pid: pid in fake.closing,
        profile_browser_pid=lambda _: fake.profile_pid,
    )
    winjob = SimpleNamespace(assign_pid_to_job=lambda _: True)
    monkeypatch.setattr(app_window.sys, "platform", "win32")
    for name, module in (("winwindow", winwindow), ("winjob", winjob)):
        monkeypatch.setitem(sys.modules, f"konkikai.{name}", module)
        monkeypatch.setattr(f"konkikai.{name}", module, raising=False)
    return fake


def test_closing_the_window_of_a_browser_that_keeps_running_stops_the_backend(
    backend, browser, windows
):
    windows.closing.add(browser.pid)

    assert main(["--app"]) == 0

    assert backend.calls == ["start", "wait", "stop"]
    # It may still be saving its profile.
    assert not browser.exited.is_set()


@pytest.mark.parametrize("keeps_running", [True, False])
def test_closing_a_handed_off_window_stops_the_backend(backend, browser, windows, keeps_running):
    windows.profile_pid = 4712
    if keeps_running:
        windows.closing.add(4712)
    browser.exit(0)

    assert main(["--app"]) == 0

    assert backend.calls == ["start", "wait", "stop"]


def test_the_app_window_closes_with_the_backend(backend, browser):
    backend.shutdown_requested.set()

    assert main(["--app"]) == 0

    assert browser.exited.is_set()
    assert backend.calls == ["start", "wait", "stop"]


def test_without_a_browser_nothing_is_started(monkeypatch, backend, caplog):
    monkeypatch.setattr(app_window.shutil, "which", lambda _: None)
    monkeypatch.setattr(app_window, "_windows_install_paths", list)

    assert main(["--app"]) == 1

    assert backend.calls == []
    assert "Edge/Chrome not found" in caplog.text

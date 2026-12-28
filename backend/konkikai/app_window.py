"""The host UI in a window of its own: Edge, Chrome or Chromium in app mode.

Opened by `konkikai --app`, which is also what the Windows package runs.
The window and the backend share one lifetime:
closing the window stops the backend, and stopping the backend closes the window.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from konkikai import paths

logger = logging.getLogger(__name__)

# A browser that exits successfully within this time
# has usually handed its window to a process that was already running.
HANDOFF_S = 3.0

_BROWSER_COMMANDS = (
    "msedge",
    "microsoft-edge",
    "microsoft-edge-stable",
    "chrome",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
)


class BrowserNotFoundError(RuntimeError):
    pass


def _windows_install_paths() -> list[Path]:
    """Where the browsers are installed on Windows, which does not add them to PATH."""
    if sys.platform != "win32":
        return []
    edge = Path("Microsoft", "Edge", "Application", "msedge.exe")
    chrome = Path("Google", "Chrome", "Application", "chrome.exe")
    roots = [
        Path(os.environ[name])
        for name in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)")
        if os.environ.get(name)
    ]
    return [root / browser for browser in (edge, chrome) for root in roots]


def find_browser() -> str:
    for command in _BROWSER_COMMANDS:
        if found := shutil.which(command):
            return found
    for path in _windows_install_paths():
        if path.is_file():
            return str(path)
    raise BrowserNotFoundError("Edge/Chrome not found; install one of them or add it to PATH")


class AppWindow:
    """Opens the window right away and calls ``on_close`` with a reason when it is closed."""

    def __init__(self, browser: str, url: str, *, on_close: Callable[[str], None]) -> None:
        self._on_close = on_close
        # A profile of its own keeps the browser from joining one that is already running,
        # whose processes would outlive the window.
        self._profile = paths.data_dir() / "chromium-profile"
        self._profile.mkdir(parents=True, exist_ok=True)
        self._window_closed = False
        self._process = subprocess.Popen(
            [
                browser,
                f"--user-data-dir={self._profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-sync",
                f"--app={url}/",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._opened_at = time.monotonic()
        if sys.platform == "win32":
            from konkikai.winjob import assign_pid_to_job

            # Windows does not end child processes together with their parent.
            assign_pid_to_job(self._process.pid)
        self.watcher = threading.Thread(target=self._watch, name="app-window-watch", daemon=True)
        self.watcher.start()

    def close(self) -> None:
        if self._window_closed:
            # The browser may still be saving its profile.
            # If it stays in the background, the job object ends it together with konkikai.
            return
        if self._process.poll() is None:
            self._process.terminate()

    def _watch(self) -> None:
        # Edge and Chrome may keep running in the background without a window on Windows,
        # so their exit comes late or never.
        if sys.platform == "win32" and self._wait_for_closed_window(self._process.pid):
            return
        code = self._process.wait()
        if code == 0 and time.monotonic() - self._opened_at < HANDOFF_S:
            if sys.platform == "win32" and self._wait_for_handed_off_window():
                return
            logger.warning(
                "The browser exited right away, probably handing its window to a running one; "
                "close mpv to stop konkikai"
            )
            return
        self._on_close(f"App window closed (code={code})")

    def _wait_for_closed_window(self, pid: int) -> bool:
        """Report the closed window of a browser; false if the browser exited without showing one."""
        from konkikai import winwindow

        if not winwindow.wait_for_closed_window(pid):
            return False
        self._window_closed = True
        self._on_close("App window closed")
        return True

    def _wait_for_handed_off_window(self) -> bool:
        """Like a window of our own; false if no browser is running with the profile."""
        from konkikai import winwindow

        pid = winwindow.profile_browser_pid(self._profile)
        if pid is None:
            return False
        logger.info("The browser handed its window to the running process %d", pid)
        if not self._wait_for_closed_window(pid):
            self._on_close("The browser with the app window exited")
        return True

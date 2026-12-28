"""Notice on Windows when a browser closes its window but keeps running.

Importing this module on non-Windows platforms raises ImportError.
"""

from __future__ import annotations

import sys

if sys.platform != "win32":
    raise ImportError("konkikai.winwindow is only available on Windows")

import contextlib
import ctypes
import logging
from collections.abc import Iterator
from ctypes import wintypes
from pathlib import Path

logger = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

HWND_MESSAGE = wintypes.HWND(-3)
SYNCHRONIZE = 0x00100000
INFINITE = 0xFFFFFFFF
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 0x102
WAIT_FAILED = 0xFFFFFFFF
QS_ALLINPUT = 0x04FF
PM_REMOVE = 0x0001
# The range is destroy, show and hide.
EVENT_OBJECT_DESTROY = 0x8001
EVENT_OBJECT_HIDE = 0x8003
WINEVENT_OUTOFCONTEXT = 0x0000

# A browser may replace its window, so it has to stay away for this long to count as closed.
_SETTLE_MS = 500

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
WINEVENTPROC = ctypes.WINFUNCTYPE(
    None,
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.HWND,
    wintypes.LONG,
    wintypes.LONG,
    wintypes.DWORD,
    wintypes.DWORD,
)

user32.FindWindowExW.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
]
user32.FindWindowExW.restype = wintypes.HWND

user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL

user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL

user32.SetWinEventHook.argtypes = [
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HMODULE,
    WINEVENTPROC,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
]
user32.SetWinEventHook.restype = wintypes.HANDLE

user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
user32.UnhookWinEvent.restype = wintypes.BOOL

user32.MsgWaitForMultipleObjects.argtypes = [
    wintypes.DWORD,
    ctypes.POINTER(wintypes.HANDLE),
    wintypes.BOOL,
    wintypes.DWORD,
    wintypes.DWORD,
]
user32.MsgWaitForMultipleObjects.restype = wintypes.DWORD

user32.PeekMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG),
    wintypes.HWND,
    wintypes.UINT,
    wintypes.UINT,
    wintypes.UINT,
]
user32.PeekMessageW.restype = wintypes.BOOL

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL


def _window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def profile_browser_pid(profile: Path) -> int | None:
    """The browser process that uses ``profile``.

    Chromium names a message-only window after the profile directory,
    which is how a second start finds the process to hand its window to.
    """
    hwnd = user32.FindWindowExW(HWND_MESSAGE, None, "Chrome_MessageWindow", str(profile))
    return (_window_pid(hwnd) or None) if hwnd else None


def has_visible_window(pid: int) -> bool:
    """Whether the process has a visible top-level window; a minimized one counts."""
    found = False

    @WNDENUMPROC
    def check(hwnd: int, _param: int) -> bool:
        nonlocal found
        found = bool(user32.IsWindowVisible(hwnd)) and _window_pid(hwnd) == pid
        return not found

    user32.EnumWindows(check, 0)
    return found


@WINEVENTPROC
def _ignore_event(*_: object) -> None:
    """The event only has to wake the wait, which then looks at the windows itself."""


@contextlib.contextmanager
def _window_events(pid: int) -> Iterator[None]:
    """Wake this thread's message wait when a window of the process appears or disappears."""
    hook = user32.SetWinEventHook(
        EVENT_OBJECT_DESTROY, EVENT_OBJECT_HIDE, None, _ignore_event, pid, 0, WINEVENT_OUTOFCONTEXT
    )
    if not hook:
        logger.warning("SetWinEventHook failed; only the exit of the browser is noticed")
    try:
        yield
    finally:
        if hook:
            user32.UnhookWinEvent(hook)


def wait_for_closed_window(pid: int) -> bool:
    """Block until the process has shown a window and closed it; false if it exited without one."""
    process = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not process:
        return False
    try:
        with _window_events(pid):
            return _wait_for_closed_window(pid, process)
    finally:
        kernel32.CloseHandle(process)


def _wait_for_closed_window(pid: int, process: int) -> bool:
    handles = (wintypes.HANDLE * 1)(process)
    message = wintypes.MSG()
    seen = False
    while True:
        visible = has_visible_window(pid)
        seen = seen or visible
        timeout = _SETTLE_MS if seen and not visible else INFINITE
        result = user32.MsgWaitForMultipleObjects(1, handles, False, timeout, QS_ALLINPUT)
        if result == WAIT_TIMEOUT:
            return True
        if result == WAIT_OBJECT_0:
            return seen
        if result == WAIT_FAILED:
            logger.warning("Waiting for the app window failed: %s", ctypes.get_last_error())
            return False
        # Delivers the pending window events.
        while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, PM_REMOVE):
            pass

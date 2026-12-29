"""Tests for finding the browser window, against real windows."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

import ctypes
from ctypes import wintypes

from konkikai import winwindow

WS_VISIBLE = 0x10000000
WS_POPUP = 0x80000000

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    *[ctypes.c_int] * 4,
    wintypes.HWND,
    wintypes.HMENU,
    wintypes.HINSTANCE,
    wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.RegisterClassW.restype = wintypes.ATOM

WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HANDLE),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HANDLE),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


# Module-level, since Windows calls it for as long as the class is registered.
_wndproc = WNDPROC(user32.DefWindowProcW)


@pytest.fixture
def create_window():
    windows = []

    def create(window_class: str, title: str, style: int, parent: wintypes.HWND | None) -> int:
        hwnd = user32.CreateWindowExW(
            0, window_class, title, style, 0, 0, 100, 100, parent, None, None, None
        )
        assert hwnd, ctypes.WinError(ctypes.get_last_error())
        windows.append(hwnd)
        return hwnd

    yield create
    for hwnd in windows:
        user32.DestroyWindow(hwnd)


def test_only_a_visible_window_counts(create_window):
    pid = os.getpid()
    create_window("STATIC", "hidden", WS_POPUP, None)
    assert not winwindow.has_visible_window(pid)

    hwnd = create_window("STATIC", "visible", WS_POPUP | WS_VISIBLE, None)
    assert winwindow.has_visible_window(pid)

    user32.DestroyWindow(hwnd)
    assert not winwindow.has_visible_window(pid)


def test_the_browser_is_found_by_its_profile(create_window, tmp_path):
    window_class = WNDCLASSW(lpfnWndProc=_wndproc, lpszClassName="Chrome_MessageWindow")
    assert user32.RegisterClassW(ctypes.byref(window_class))
    create_window("Chrome_MessageWindow", str(tmp_path), 0, winwindow.HWND_MESSAGE)

    assert winwindow.profile_browser_pid(tmp_path) == os.getpid()
    assert winwindow.profile_browser_pid(tmp_path / "other") is None


# Shows a window on the first line of its input, closes it on the second, exits on the third.
_BROWSER = """
import ctypes
from ctypes import wintypes
user32 = ctypes.WinDLL("user32")
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
input()
hwnd = user32.CreateWindowExW(0, "STATIC", "ui", 0x90000000, 0, 0, 9, 9, None, None, None, None)
input()
user32.DestroyWindow(hwnd)
input()
"""


# In a venv, sys.executable only launches the base interpreter as a child process,
# so the window would belong to another process than the one that the tests watch.
_BASE_PYTHON = Path(sys.base_prefix) / "python.exe"


@pytest.fixture
def browser():
    with subprocess.Popen(
        [_BASE_PYTHON, "-c", _BROWSER], stdin=subprocess.PIPE, text=True, bufsize=1
    ) as process:
        yield process
        process.kill()


@pytest.fixture
def watch(browser):
    results = []
    thread = threading.Thread(
        target=lambda: results.append(winwindow.wait_for_closed_window(browser.pid)), daemon=True
    )
    thread.start()
    return thread, results


def test_a_closed_window_is_noticed_while_the_browser_keeps_running(browser, watch):
    thread, results = watch
    browser.stdin.write("show\n")
    thread.join(2)
    assert thread.is_alive()

    browser.stdin.write("close\n")
    thread.join(5)

    assert results == [True]
    assert browser.poll() is None


def test_a_browser_that_exits_without_a_window_is_noticed(browser, watch):
    thread, results = watch
    browser.kill()
    thread.join(5)

    assert results == [False]


def test_a_browser_that_exits_with_its_window_counts_as_closed(browser, watch):
    thread, results = watch
    browser.stdin.write("show\n")
    thread.join(1)
    browser.kill()
    thread.join(5)

    assert results == [True]

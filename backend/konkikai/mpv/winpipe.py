R"""Windows named-pipe transport for mpv JSON IPC.

Importing this module on non-Windows platforms raises ImportError.

mpv on Windows listens on a named pipe when given
``--input-ipc-server=\\.\pipe\NAME``.  This module opens that pipe
and exposes a small socket-like surface (sendall / recv / settimeout /
shutdown / close) so the existing threaded IPC client can talk to it
without pywin32.

Critical: the handle is opened with ``FILE_FLAG_OVERLAPPED``.  A synchronous
named-pipe handle allows only one I/O at a time, so a blocking ``os.read`` on
the reader thread would serialize every ``sendall`` from other threads until
mpv emitted data — which never happens while idle/paused.  Overlapped
ReadFile/WriteFile with per-operation events let reads and writes proceed
concurrently, and ``settimeout`` is enforced via WaitForSingleObject +
CancelIoEx.
"""

from __future__ import annotations

import sys

if sys.platform != "win32":
    raise ImportError("konkikai.mpv.winpipe is only available on Windows")

import contextlib
import ctypes
import logging
import time
from ctypes import wintypes
from typing import Self

logger = logging.getLogger(__name__)

# Win32 constants
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80
FILE_FLAG_OVERLAPPED = 0x40000000
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
ERROR_PIPE_BUSY = 231
ERROR_SEM_TIMEOUT = 121
ERROR_IO_PENDING = 997
ERROR_OPERATION_ABORTED = 995
ERROR_HANDLE_EOF = 38
ERROR_BROKEN_PIPE = 109
ERROR_NO_DATA = 232
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 0x00000102
INFINITE = 0xFFFFFFFF

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class OVERLAPPED(ctypes.Structure):
    # Layout matches Win32 OVERLAPPED on both 32- and 64-bit (ULONG_PTR + DWORD pair + HANDLE).
    _fields_ = [
        ("Internal", ctypes.c_size_t),
        ("InternalHigh", ctypes.c_size_t),
        ("Offset", wintypes.DWORD),
        ("OffsetHigh", wintypes.DWORD),
        ("hEvent", wintypes.HANDLE),
    ]


kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.LPVOID,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
]
kernel32.CreateFileW.restype = wintypes.HANDLE

kernel32.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
kernel32.WaitNamedPipeW.restype = wintypes.BOOL

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

kernel32.SetNamedPipeHandleState.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.SetNamedPipeHandleState.restype = wintypes.BOOL

kernel32.CreateEventW.argtypes = [
    wintypes.LPVOID,
    wintypes.BOOL,
    wintypes.BOOL,
    wintypes.LPCWSTR,
]
kernel32.CreateEventW.restype = wintypes.HANDLE

kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
kernel32.ResetEvent.restype = wintypes.BOOL

kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD

kernel32.ReadFile.argtypes = [
    wintypes.HANDLE,
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(OVERLAPPED),
]
kernel32.ReadFile.restype = wintypes.BOOL

kernel32.WriteFile.argtypes = [
    wintypes.HANDLE,
    wintypes.LPCVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(OVERLAPPED),
]
kernel32.WriteFile.restype = wintypes.BOOL

kernel32.GetOverlappedResult.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(OVERLAPPED),
    ctypes.POINTER(wintypes.DWORD),
    wintypes.BOOL,
]
kernel32.GetOverlappedResult.restype = wintypes.BOOL

kernel32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(OVERLAPPED)]
kernel32.CancelIoEx.restype = wintypes.BOOL

PIPE_READMODE_BYTE = 0x00000000


def pipe_path(name: str) -> str:
    """Full Win32 path for a pipe short name (or pass through if already qualified)."""
    if name.startswith(("\\\\.\\pipe\\", "//./pipe/")):
        return name.replace("/", "\\")
    bare = name.rsplit("\\", maxsplit=1)[-1].rsplit("/", maxsplit=1)[-1]
    return f"\\\\.\\pipe\\{bare}"


def open_pipe(path: str, *, timeout: float | None = 5.0) -> WinPipe:
    """Connect to an existing mpv named pipe; raise OSError on failure."""
    path = pipe_path(path)
    deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
    attempts = 0
    t0 = time.monotonic()
    while True:
        attempts += 1
        handle = kernel32.CreateFileW(
            path,
            GENERIC_READ | GENERIC_WRITE,
            0,
            None,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OVERLAPPED,
            None,
        )
        if handle != INVALID_HANDLE_VALUE:
            mode = wintypes.DWORD(PIPE_READMODE_BYTE)
            kernel32.SetNamedPipeHandleState(handle, ctypes.byref(mode), None, None)
            logger.debug(
                "named pipe opened %s attempts=%s took=%.3fs",
                path,
                attempts,
                time.monotonic() - t0,
            )
            return WinPipe(handle, path)
        err = ctypes.get_last_error()
        logger.debug(
            "named pipe CreateFileW %s attempt=%s err=%s",
            path,
            attempts,
            err,
        )
        if err != ERROR_PIPE_BUSY:
            raise OSError(err, f"CreateFileW({path!r}) failed with Win32 error {err}")
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError(f"named pipe {path!r} busy until timeout")
        wait_ms = 1000
        if deadline is not None:
            wait_ms = max(1, int((deadline - time.monotonic()) * 1000))
        if not kernel32.WaitNamedPipeW(path, wait_ms):
            err = ctypes.get_last_error()
            if (
                err in (0, ERROR_SEM_TIMEOUT)
                and deadline is not None
                and time.monotonic() < deadline
            ):
                continue
            raise OSError(err, f"WaitNamedPipeW({path!r}) failed with Win32 error {err}")


def _wait_ms(timeout: float | None) -> int:
    if timeout is None:
        return INFINITE
    if timeout <= 0:
        return 0
    return max(1, int(timeout * 1000))


class WinPipe:
    """Socket-like duplex named pipe using overlapped I/O.

    Concurrent read (reader thread) and write (command thread) are safe.
    ``settimeout`` bounds both directions via WaitForSingleObject.
    """

    def __init__(self, handle: int, path: str) -> None:
        self._handle = handle
        self._path = path
        self._closed = False
        self._timeout: float | None = None
        # Separate events so concurrent read+write don't share a signal.
        self._read_event = kernel32.CreateEventW(None, True, False, None)
        self._write_event = kernel32.CreateEventW(None, True, False, None)
        if not self._read_event or not self._write_event:
            self.close()
            raise OSError(ctypes.get_last_error(), "CreateEventW failed")

    @property
    def path(self) -> str:
        return self._path

    def settimeout(self, value: float | None) -> None:
        self._timeout = value

    def _overlapped_io(
        self,
        *,
        is_write: bool,
        buf: ctypes.Array[ctypes.c_char],
        nbytes: int,
    ) -> int:
        if self._closed:
            raise OSError("pipe closed")

        event = self._write_event if is_write else self._read_event
        kernel32.ResetEvent(event)
        ov = OVERLAPPED()
        ov.hEvent = event
        transferred = wintypes.DWORD(0)

        if is_write:
            ok = kernel32.WriteFile(
                self._handle,
                buf,
                nbytes,
                ctypes.byref(transferred),
                ctypes.byref(ov),
            )
        else:
            ok = kernel32.ReadFile(
                self._handle,
                buf,
                nbytes,
                ctypes.byref(transferred),
                ctypes.byref(ov),
            )

        if ok:
            return int(transferred.value)

        err = ctypes.get_last_error()
        if err != ERROR_IO_PENDING:
            if err in (ERROR_BROKEN_PIPE, ERROR_NO_DATA, ERROR_HANDLE_EOF):
                return 0
            raise OSError(err, f"{'WriteFile' if is_write else 'ReadFile'} failed ({err})")

        wait = kernel32.WaitForSingleObject(event, _wait_ms(self._timeout))
        if wait == WAIT_TIMEOUT:
            kernel32.CancelIoEx(self._handle, ctypes.byref(ov))
            # Harvest the cancelled result so the event is clean for next use.
            kernel32.GetOverlappedResult(
                self._handle, ctypes.byref(ov), ctypes.byref(transferred), True
            )
            raise TimeoutError(
                f"named pipe {'write' if is_write else 'read'} timed out "
                f"after {self._timeout}s path={self._path}"
            )
        if wait != WAIT_OBJECT_0:
            raise OSError(ctypes.get_last_error(), f"WaitForSingleObject failed ({wait})")

        ok = kernel32.GetOverlappedResult(
            self._handle, ctypes.byref(ov), ctypes.byref(transferred), False
        )
        if not ok:
            err = ctypes.get_last_error()
            if err in (ERROR_BROKEN_PIPE, ERROR_NO_DATA, ERROR_HANDLE_EOF, ERROR_OPERATION_ABORTED):
                return 0
            raise OSError(err, f"GetOverlappedResult failed ({err})")
        return int(transferred.value)

    def sendall(self, data: bytes) -> None:
        if self._closed:
            raise OSError("pipe closed")
        if not data:
            return
        view = memoryview(data)
        total = 0
        try:
            while view:
                chunk = bytes(view[: min(len(view), 65536)])
                buf = (ctypes.c_char * len(chunk)).from_buffer_copy(chunk)
                n = self._overlapped_io(is_write=True, buf=buf, nbytes=len(chunk))
                if n <= 0:
                    # Raised here to be logged with the progress below.
                    raise OSError("short write on named pipe")  # ruff: ignore[raise-within-try]
                total += n
                view = view[n:]
        except Exception as e:
            logger.debug(
                "named pipe write failed path=%s wrote=%s/%s: %s",
                self._path,
                total,
                len(data),
                e,
            )
            raise

    def recv(self, n: int) -> bytes:
        if self._closed:
            logger.debug("named pipe recv on closed path=%s", self._path)
            return b""
        if n <= 0:
            return b""
        buf = (ctypes.c_char * n)()
        try:
            got = self._overlapped_io(is_write=False, buf=buf, nbytes=n)
        except TimeoutError:
            # Propagate: the long-running reader uses timeout=None (blocking).
            raise
        except OSError as e:
            logger.warning("named pipe READ failed path=%s: %s", self._path, e)
            return b""
        if got <= 0:
            logger.debug("named pipe EOF path=%s", self._path)
            return b""
        return bytes(buf[:got])

    def shutdown(self, _how: int) -> None:
        pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        logger.debug("named pipe closed path=%s", self._path)
        # TODO: cancel then wait for in-flight WaitForSingleObject/overlapped
        # ops before CloseHandle to avoid handle reuse races under concurrent I/O.
        # Cancel any in-flight overlapped ops so waiters wake up.
        with contextlib.suppress(Exception):
            kernel32.CancelIoEx(self._handle, None)
        for ev in (getattr(self, "_read_event", None), getattr(self, "_write_event", None)):
            if ev:
                with contextlib.suppress(Exception):
                    kernel32.CloseHandle(ev)
        with contextlib.suppress(Exception):
            kernel32.CloseHandle(wintypes.HANDLE(self._handle))

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

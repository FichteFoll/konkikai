"""Windows Job Object helpers so child processes die with the parent.

When a console is closed or the process is terminated, Windows does not
automatically kill children the way a POSIX process group does.  Assigning
mpv (and the browser when launched from the Windows shell) to a job with
``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` makes the OS tear them down when the
last handle to the job is closed — i.e. when this process exits.

Importing this module on non-Windows platforms raises ImportError.
"""

from __future__ import annotations

import sys

if sys.platform != "win32":
    raise ImportError("konkikai.winjob is only available on Windows")

import contextlib
import ctypes
import logging
from ctypes import wintypes
from typing import Any

logger = logging.getLogger(__name__)

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# Job object limit flags
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JobObjectExtendedLimitInformation = 9

# Structures ---------------------------------------------------------------
# Named after their Win32 counterparts.


class IO_COUNTERS(ctypes.Structure):  # ruff: ignore[non-camel-case-class-name]
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):  # ruff: ignore[non-camel-case-class-name]
    _fields_ = [
        ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
        ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):  # ruff: ignore[non-camel-case-class-name]
    _fields_ = [
        ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
kernel32.CreateJobObjectW.restype = wintypes.HANDLE

kernel32.SetInformationJobObject.argtypes = [
    wintypes.HANDLE,
    wintypes.INT,
    wintypes.LPVOID,
    wintypes.DWORD,
]
kernel32.SetInformationJobObject.restype = wintypes.BOOL

kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
kernel32.AssignProcessToJobObject.restype = wintypes.BOOL

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE

kernel32.GetCurrentProcess.argtypes = []
kernel32.GetCurrentProcess.restype = wintypes.HANDLE

PROCESS_SET_QUOTA = 0x0100
PROCESS_TERMINATE = 0x0001
PROCESS_ASSIGN = PROCESS_SET_QUOTA | PROCESS_TERMINATE


class JobObject:
    """A kill-on-close job that owns zero or more child processes."""

    def __init__(self, name: str | None = None) -> None:
        handle = kernel32.CreateJobObjectW(None, name)
        if not handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        self._handle = handle
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(
            handle,
            JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            err = ctypes.get_last_error()
            kernel32.CloseHandle(handle)
            self._handle = None
            raise OSError(err, "SetInformationJobObject failed")

    def assign(self, pid: int) -> None:
        """Assign an existing process (by PID) to this job."""
        if not self._handle:
            raise RuntimeError("job already closed")
        # PROCESS_QUERY_INFORMATION is not required for AssignProcessToJobObject
        # on modern Windows when we only need TERMINATE + SET_QUOTA.
        hproc = kernel32.OpenProcess(PROCESS_ASSIGN, False, pid)
        if not hproc:
            raise OSError(ctypes.get_last_error(), f"OpenProcess({pid}) failed")
        try:
            ok = kernel32.AssignProcessToJobObject(self._handle, hproc)
            if not ok:
                raise OSError(
                    ctypes.get_last_error(),
                    f"AssignProcessToJobObject(pid={pid}) failed",
                )
        finally:
            kernel32.CloseHandle(hproc)

    def assign_current(self) -> None:
        """Put this process into the job (rarely needed; children inherit)."""
        if not self._handle:
            raise RuntimeError("job already closed")
        ok = kernel32.AssignProcessToJobObject(self._handle, kernel32.GetCurrentProcess())
        if not ok:
            raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject(current) failed")

    def close(self) -> None:
        """Close the job handle.  With KILL_ON_JOB_CLOSE, remaining members die."""
        h = self._handle
        self._handle = None
        if h:
            kernel32.CloseHandle(h)

    def __enter__(self) -> JobObject:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def __del__(self) -> None:
        with contextlib.suppress(Exception):
            self.close()


_job: JobObject | None = None


def ensure_kill_on_close_job() -> JobObject | None:
    """Return a process-wide job with KILL_ON_JOB_CLOSE, or None on failure.

    Safe to call multiple times; failures are logged and do not raise so the
    rest of the app still starts on restricted environments.
    """
    global _job
    if _job is not None:
        return _job
    try:
        _job = JobObject()
        logger.debug("Windows Job Object created (KILL_ON_JOB_CLOSE)")
        return _job
    except OSError as e:
        logger.warning("could not create Windows Job Object: %s", e)
        return None


def assign_pid_to_job(pid: int) -> bool:
    """Assign *pid* to the process-wide kill-on-close job.  Returns success."""
    job = ensure_kill_on_close_job()
    if job is None:
        return False
    try:
        job.assign(pid)
        logger.debug("pid %s assigned to kill-on-close job", pid)
        return True
    except OSError as e:
        logger.warning("could not assign pid %s to job: %s", pid, e)
        return False

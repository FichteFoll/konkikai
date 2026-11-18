"""Windows subprocess helpers."""

from __future__ import annotations

import subprocess
import sys
from typing import Any


def popen_kwargs(**extra: Any) -> dict[str, Any]:
    """kwargs for Popen/run that hide console windows on Windows."""
    kw = dict(extra)
    if sys.platform == "win32":
        # CREATE_NO_WINDOW (0x08000000) — no flash of cmd for ffmpeg/ffprobe/curl.
        kw["creationflags"] = kw.get("creationflags", 0) | getattr(
            subprocess, "CREATE_NO_WINDOW", 0x08000000
        )
    return kw


def run(cmd, **kwargs):
    """subprocess.run with console hidden on Windows."""
    return subprocess.run(cmd, **popen_kwargs(**kwargs))


def Popen(cmd, **kwargs):
    """subprocess.Popen with console hidden on Windows."""
    return subprocess.Popen(cmd, **popen_kwargs(**kwargs))

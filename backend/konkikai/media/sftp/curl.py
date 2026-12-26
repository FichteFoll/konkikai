"""Finding a curl that can download over SFTP.

The `curl.exe` that comes with Windows has no SFTP support.
Starting a plain `curl` would still pick it, whatever `PATH` says,
because Windows looks into its system directory before `PATH`.
"""

from __future__ import annotations

import functools
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

from konkikai import winproc

logger = logging.getLogger(__name__)

_NAME = "curl.exe" if sys.platform == "win32" else "curl"
_VERSION_TIMEOUT_S = 10.0


class CurlNotFoundError(RuntimeError):
    pass


# Only a found curl is cached, so one installed after a failure is used without a restart.
@functools.cache
def find_curl() -> str:
    """Path of the first curl with SFTP support."""
    unusable = []
    for path in _candidates():
        if _supports_sftp(path):
            logger.info("Using %s for SFTP downloads", path)
            return path
        unusable.append(path)
    found = f" ({', '.join(unusable)} cannot do SFTP)" if unusable else ""
    raise CurlNotFoundError(
        f"SFTP downloads need a curl with SFTP support{found}, see https://curl.se/download.html"
    )


def _candidates() -> Iterator[str]:
    if getattr(sys, "frozen", False):
        # A curl next to the executable replaces the bundled one.
        for directory in (Path(sys.executable).parent, Path(sys._MEIPASS)):
            if (path := directory / _NAME).is_file():
                yield str(path)
    # Every match on PATH, since the first one may be the curl of Windows.
    for directory in dict.fromkeys(os.get_exec_path()):
        if found := shutil.which(_NAME, path=directory):
            yield found


def _supports_sftp(path: str) -> bool:
    try:
        result = winproc.run(
            [path, "-V"], capture_output=True, text=True, timeout=_VERSION_TIMEOUT_S
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        logger.warning("could not run %s: %s", path, e)
        return False
    return any(
        line.startswith("Protocols:") and "sftp" in line.split()
        for line in result.stdout.splitlines()
    )

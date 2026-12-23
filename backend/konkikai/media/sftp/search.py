"""
Search of the SFTP catalog.

Search runs the configured ``searchScript``,
or else answers from the in-memory index of the server's video files
(`konkikai.media.sftp.index`).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from konkikai import winproc
from konkikai.media.sftp import index, settings

logger = logging.getLogger(__name__)


def unified_search(q: str) -> dict[str, Any]:
    """Search via the configured searchScript, or else the index of the server's video files."""
    q = " ".join((q or "").split())
    if len(q) < 2:
        logger.debug("FTP search skipped, query too short: %r", q)
        return {"ok": False, "error": "query_too_short", "results": []}

    if settings.search_script():
        script_hits = search_via_script(q)
        return {
            "ok": True,
            "results": script_hits,
            "count": len(script_hits),
            "source": "script",
        }

    if settings.configured_host():
        return index.search(q, settings.index_root())

    logger.warning("FTP search skipped, no SFTP host is configured: %r", q)
    return {
        "ok": False,
        "error": "not_configured",
        "message": "Set downloads.ftp_host in config.toml",
        "results": [],
    }


def _resolve_search_script(script: str) -> str | None:
    """Locate searchScript.

    Order: absolute/expanded path if it is a file; else next to a frozen
    executable (portable layout); else ``shutil.which``, which resolves a
    value with a directory part against the cwd and, on Windows, also
    searches the cwd for a bare name.
    """
    import shutil
    import sys

    raw = (script or "").strip()
    if not raw:
        return None
    candidate = Path(raw).expanduser()
    if candidate.is_absolute() and candidate.is_file():
        return str(candidate.resolve())
    if getattr(sys, "frozen", False) and not candidate.is_absolute():
        hit = Path(sys.executable).parent / raw
        if hit.is_file():
            return str(hit.resolve())
    if candidate.is_absolute():
        return None
    return shutil.which(raw)


def _python_for_search_script() -> str | None:
    """Interpreter for ``.py`` helpers.

    Unfrozen: the running interpreter. Frozen: a real ``python`` / ``py -3``
    on PATH — ``sys.executable`` is the app binary and must not be re-entered.
    """
    import shutil
    import sys

    if not getattr(sys, "frozen", False):
        return sys.executable
    for name in ("python", "python3", "py"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _search_script_argv(script_path: str) -> list[str] | None:
    """Build argv for the helper, or None when it cannot be launched.

    On Windows, ``.py`` needs an explicit interpreter (no reliable shebang).
    On POSIX, an executable file keeps its shebang; only non-executable
    ``.py`` files are prefixed with a Python. ``.ps1`` is Windows-only.
    """
    import os
    import sys

    path = Path(script_path)
    suffix = path.suffix.lower()
    if suffix == ".py":
        needs_interpreter = sys.platform == "win32" or not os.access(path, os.X_OK)
        if needs_interpreter:
            python = _python_for_search_script()
            if not python:
                logger.warning(
                    "searchScript %s needs Python on PATH (frozen builds do not embed one)",
                    path,
                )
                return None
            if Path(python).name.lower() in {"py", "py.exe"}:
                return [python, "-3", str(path)]
            return [python, str(path)]
        return [str(path)]
    if suffix == ".ps1":
        if sys.platform != "win32":
            logger.warning("searchScript .ps1 is only supported on Windows: %s", path)
            return None
        return [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(path),
        ]
    if suffix in {".bat", ".cmd"} and sys.platform == "win32":
        # cmd.exe meta-characters in the query can inject commands; refuse.
        logger.warning(
            "searchScript .bat/.cmd is not supported (query quoting risk); use .py: %s",
            path,
        )
        return None
    return [str(path)]


def search_via_script(query: str, *, limit: int = 50) -> list[dict[str, Any]]:
    """Run configured searchScript with query; expect one result path per stdout line."""
    import time

    script = settings.search_script()
    if not script:
        return []
    exe = _resolve_search_script(script)
    if not exe:
        logger.warning("searchScript not found: %s", script)
        return []
    argv = _search_script_argv(exe)
    if not argv:
        return []
    logger.debug("searchScript run: %s %r", argv, query)
    started = time.monotonic()
    try:
        proc = winproc.run(
            [*argv, query],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except Exception as e:
        logger.warning("searchScript failed for %r: %s", query, e)
        return []
    elapsed = time.monotonic() - started
    stderr = (proc.stderr or "").strip()
    if proc.returncode != 0:
        logger.warning(
            "searchScript exited %d for %r after %.1fs: %s",
            proc.returncode,
            query,
            elapsed,
            stderr[-500:] or "(no stderr)",
        )
    elif stderr:
        logger.debug("searchScript stderr for %r: %s", query, stderr[-500:])
    out: list[dict[str, Any]] = []
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        name = line.replace("\\", "/").rsplit("/", 1)[-1]
        out.append({"name": name, "path": line, "source": "script"})
        if len(out) >= limit:
            break
    logger.info(
        "searchScript %r: %d result(s) in %.1fs (exit %d)",
        query,
        len(out),
        elapsed,
        proc.returncode,
    )
    return out

#!/usr/bin/env python3
"""Minimal Windows desktop shell for konkikai (proof of concept).

Prerequisites (advanced users):
  - Python 3.14+ with backend deps installed (``pip install -e backend``
    or a venv from backend/pyproject.toml)
  - ``mpv.exe`` on PATH, in the repository root or next to this script
    (or an ``mpv`` folder in either), or set under Settings, Library
  - A built frontend: ``frontend/dist-spa`` (``npm run build``) or set
    ``KONKIKAI_WWW`` to a folder that contains index.html

Starts the backend (which owns mpv), opens Edge/Chrome in app mode against
the loopback URL, and shuts everything down when the browser window closes.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from importlib.metadata import version
from pathlib import Path


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _repo_root() -> Path:
    if _frozen():
        # Onedir layout: exe next to _internal/; keep data beside the exe.
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _bundle_dir() -> Path | None:
    """PyInstaller extract dir (``sys._MEIPASS``) when running a frozen build."""
    meipass = getattr(sys, "_MEIPASS", None)
    return Path(meipass) if meipass else None


def _ensure_mpv_on_path() -> None:
    """Prefer a nearby mpv.exe on PATH; never exit — path may come from Settings."""
    if shutil.which("mpv") or shutil.which("mpv.exe"):
        return
    roots = [_repo_root()]
    if not _frozen():
        roots.append(Path(__file__).resolve().parent)
    for root in roots:
        for candidate in (root / "mpv.exe", root / "mpv" / "mpv.exe"):
            if candidate.is_file():
                os.environ["PATH"] = str(candidate.parent) + os.pathsep + os.environ.get("PATH", "")
                return
    # Configured path is resolved later by the backend; only warn when unset.
    configured = ""
    try:
        from pathlib import Path as _P
        import tomllib

        cfg = _P(os.environ.get("KONKIKAI_CONFIG") or "")
        if not cfg.is_file():
            xdg = os.environ.get("XDG_CONFIG_HOME") or str(_P.home() / ".config")
            cfg = _P(xdg) / "konkikai" / "config.toml"
        if cfg.is_file():
            data = tomllib.loads(cfg.read_text(encoding="utf-8"))
            configured = str((data.get("mpv") or {}).get("path") or "").strip()
    except Exception:
        configured = ""
    if configured:
        return
    print(
        "WARNING: mpv.exe not on PATH or next to the launcher. "
        "Set the mpv binary under Settings → Library, or install mpv.",
        flush=True,
    )


def _find_browser() -> str:
    for name in (
        "msedge",
        "msedge.exe",
        "chrome",
        "chrome.exe",
        "google-chrome",
        "chromium",
        "chromium.exe",
    ):
        p = shutil.which(name)
        if p:
            return p
    # Common install locations when not on PATH
    local = os.environ.get("LOCALAPPDATA", "")
    pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    for candidate in (
        Path(local) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(pf) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(pf86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(pf) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(local) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ):
        if candidate.is_file():
            return str(candidate)
    sys.exit("Edge/Chrome not found — install one of them or add it to PATH")


def _browser_profile() -> Path:
    local = os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
    return Path(local) / "konkikai" / "chromium-profile"


def _www_dir() -> Path | None:
    env = (os.environ.get("KONKIKAI_WWW") or "").strip()
    if env:
        p = Path(env)
        if (p / "index.html").is_file():
            return p
        sys.exit(f"KONKIKAI_WWW={env!r} has no index.html")
    candidates: list[Path] = []
    bundle = _bundle_dir()
    if bundle is not None:
        candidates.append(bundle / "www")
    root = _repo_root()
    candidates.extend(
        (
            root / "www",
            root / "frontend" / "dist-spa",
            root / "frontend" / "dist",
        )
    )
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


def _setup_frozen_log() -> Path | None:
    """When frozen (no console), overwrite konkikai.log next to the exe."""
    if not _frozen():
        return None
    log_path = Path(sys.executable).resolve().parent / "konkikai.log"
    try:
        log_file = open(log_path, "w", encoding="utf-8", errors="replace", buffering=1)
        sys.stdout = log_file  # type: ignore[assignment]
        sys.stderr = log_file  # type: ignore[assignment]
    except OSError:
        return log_path
    return log_path


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--version" in argv or "-V" in argv:
        print(f"konkikai-windows {version('konkikai')}")
        return 0
    if "-h" in argv or "--help" in argv:
        print(
            "Usage: python scripts/konkikai-windows.py [-v|-vv|-d]\n"
            "  -v / -d   DEBUG logs\n"
            "  -vv       TRACE logs (Syncplay State/ping, mpv IPC detail)\n"
            "  Requires mpv on PATH (or mpv.exe beside this script) and a built frontend.\n"
            "  Set KONKIKAI_WWW to override the SPA directory."
        )
        return 0

    # Match `python -m konkikai -v` / `-vv`. -d is an alias for -v.
    verbose = sum(1 for a in argv if a in ("-v", "--verbose"))
    verbose += 2 * sum(1 for a in argv if a in ("-vv", "--trace"))
    if "-d" in argv or "--debug" in argv:
        verbose = max(verbose, 1)
    _ensure_mpv_on_path()

    # Backend import path: repo layout (not needed when frozen into one package)
    if not _frozen():
        root = _repo_root()
        backend = root / "backend"
        if str(backend) not in sys.path:
            sys.path.insert(0, str(backend))

    www = _www_dir()
    if www is not None:
        os.environ["KONKIKAI_WWW"] = str(www)
        print(f"Serving frontend from {www}", flush=True)
    else:
        print(
            "WARNING: no frontend build found (frontend/dist-spa). "
            "UI will be API-only until you run: cd frontend && npm ci && npm run build",
            flush=True,
        )

    from konkikai import logutil
    import logging

    if verbose >= 2:
        level = logutil.TRACE
    elif verbose:
        level = logging.DEBUG
    else:
        level = logging.INFO
    _setup_frozen_log()
    logutil.configure_logging(level)

    # Kill-on-close job so mpv (and the browser below) die when this process
    # exits or the console is closed — Windows has no POSIX process groups.
    try:
        from konkikai.winjob import ensure_kill_on_close_job, assign_pid_to_job

        ensure_kill_on_close_job()
    except Exception as e:
        logging.getLogger(__name__).debug("Job Object setup skipped: %s", e)
        assign_pid_to_job = None  # type: ignore[assignment]

    from konkikai.backend import Backend, BackendStartError

    browser = _find_browser()
    profile = _browser_profile()
    profile.mkdir(parents=True, exist_ok=True)

    backend_inst = Backend(port=0, lan=None)
    chrome_proc: subprocess.Popen | None = None
    try:
        url = backend_inst.start()
        cmd = [
            browser,
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-sync",
            f"--app={url}/",
        ]
        # Browser must show its window; do not use CREATE_NO_WINDOW.
        # A dedicated --user-data-dir keeps a private process. On Windows the
        # first chrome/msedge.exe can still exit with 0 after handing off to a
        # child — the watch heuristic below keeps the backend up in that case.
        # Do not wrap in `cmd /c start`: that races the Job Object assignment and
        # re-parses paths through the shell.
        chrome_proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=0,
        )
        if assign_pid_to_job is not None and chrome_proc.pid:
            try:
                assign_pid_to_job(chrome_proc.pid)
            except Exception as e:
                logging.getLogger(__name__).debug(
                    "could not assign browser to job: %s", e
                )

        launched_at = time.monotonic()

        def _watch() -> None:
            assert chrome_proc is not None
            code = chrome_proc.wait()
            # A 0 exit within a couple of seconds usually means the launcher
            # handed off and died; keep the backend up and wait for Ctrl+C /
            # job close rather than tearing everything down instantly.
            if code == 0 and (time.monotonic() - launched_at) < 3.0:
                logging.getLogger(__name__).warning(
                    "browser process exited immediately (code=0); "
                    "keeping backend running — close the window or this console to stop"
                )
                return
            backend_inst.request_shutdown(f"browser exited (code={code})")

        threading.Thread(target=_watch, name="browser-watch", daemon=True).start()
        backend_inst.wait()
    except BackendStartError as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        if chrome_proc is not None and chrome_proc.poll() is None:
            chrome_proc.terminate()
        backend_inst.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())

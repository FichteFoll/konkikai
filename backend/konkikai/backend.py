"""
Lifecycle of the backend process, shared by `konkikai.__main__` and the launcher.

The managed mpv and the HTTP listeners share one lifetime:
SIGINT, SIGTERM and the exit of mpv all end the backend.
Stopping first tells the open browser tabs, so they need not wait for failed polls,
and ends running downloads, keeping their partial files for a resume.
"""

from __future__ import annotations

import logging
import os
import signal
import threading
from pathlib import Path

from konkikai import init_syncplay, paths, subplaylists
from konkikai.media.sftp import connection, downloads
from konkikai.mpv.client import get_mpv_client
from konkikai.mpv.manager import MpvStartError, get_mpv_manager
from konkikai.subplaylists.played import PlayedTracker
from konkikai.web import events
from konkikai.web import server as server_mod
from konkikai.web.dual_server import DualServer

logger = logging.getLogger(__name__)

# How long stopping waits for the browser tabs to receive the shutdown event.
_EVENTS_SHUTDOWN_TIMEOUT_S = 1.0


def _loopback_port_path() -> Path:
    return paths.state_dir() / "loopback_port"


class BackendStartError(RuntimeError):
    pass


def lan_enabled_by_env() -> bool:
    """True when ``KONKIKAI_LAN`` asks for the LAN listener at startup."""
    return (os.environ.get("KONKIKAI_LAN") or "").strip().lower() in {"1", "true", "yes", "on"}


class Backend:
    """Run with ``start()``, then ``wait()``, and always finish with ``stop()``."""

    def __init__(self, *, port: int = 0, lan: bool | None = None) -> None:
        """``lan=None`` starts the LAN listener as ``KONKIKAI_LAN`` says."""
        self._port = port
        self._lan = lan_enabled_by_env() if lan is None else lan
        self._shutdown_requested = threading.Event()
        self._mpv = get_mpv_manager()
        self._dual = DualServer(app=server_mod.app)
        self._events = events.get_hub()
        self._syncplay = None
        self._played = PlayedTracker(subplaylists.get_manager())

    def _start_loopback_sticky(self) -> int:
        """Without an explicit port, prefer the last successful one so Chromium keeps its origin.

        Random ports each launch wipe origin-scoped localStorage (client id,
        theme, AniList UI prefs). Fall back to an ephemeral port if the sticky
        one is taken.
        """
        cfg = _loopback_port_path()
        preferred = self._port
        if preferred <= 0:
            try:
                n = int(cfg.read_text(encoding="utf-8").strip())
                if 1024 <= n <= 65535:
                    preferred = n
            except OSError, ValueError:
                preferred = 0
        try:
            port = self._dual.start_loopback(max(0, preferred))
        except OSError:
            if preferred > 0:
                logger.warning("sticky loopback port %s busy — picking a free port", preferred)
                port = self._dual.start_loopback(0)
            else:
                raise
        try:
            cfg.parent.mkdir(parents=True, exist_ok=True)
            cfg.write_text(str(port) + chr(10), encoding="utf-8")
        except OSError:
            pass
        return port

    def start(self) -> str:
        """Start mpv, Syncplay and the listeners; return the loopback URL.

        Must run on the main thread, which installs the signal handlers.
        """
        signal.signal(signal.SIGINT, self._on_signal)
        signal.signal(signal.SIGTERM, self._on_signal)

        self._mpv.on_exit = self._on_mpv_exit
        try:
            self._mpv.start()
        except MpvStartError as e:
            # Allow Settings → Library to set a custom path, then restart.
            # The message says what to fix; a traceback would bury it.
            logger.error(  # ruff: ignore[logging-error-instead-of-exception]
                "mpv did not start: %s — UI is up; fix the path and restart", e
            )

        # A thread, since the download directory may be on an rclone mount whose stat can block.
        threading.Thread(
            target=downloads.discover_partials, name="ftp-discover", daemon=True
        ).start()

        # Syncplay after mpv, whose real state it reports.
        self._syncplay = init_syncplay()
        subplaylists.get_manager().start()
        self._played.start()

        server_mod.dual_server = self._dual
        port = self._start_loopback_sticky()
        logger.info(
            "Loopback ready at http://127.0.0.1:%s  (capabilities: /api/capabilities)",
            port,
        )
        if self._lan:
            result = self._dual.start_lan()
            if not result.get("ok"):
                raise BackendStartError(f"LAN listener did not start: {result.get('error')}")
        return f"http://127.0.0.1:{port}"

    def request_shutdown(self, reason: str) -> None:
        if self._shutdown_requested.is_set():
            return
        logger.info("%s - shutting down", reason)
        self._shutdown_requested.set()

    def wait(self) -> None:
        self._shutdown_requested.wait()

    def stop(self) -> None:
        self._events.shutdown(timeout=_EVENTS_SHUTDOWN_TIMEOUT_S)
        try:
            downloads.shutdown_downloads()
        except Exception:
            logger.exception("Stopping the downloads failed")
        try:
            connection.close_session()
        except Exception:
            logger.exception("Closing the SFTP session failed")
        # The sub-rooms follow the main connection, so they close before it.
        self._played.stop()
        subplaylists.get_manager().stop()
        # Leave the room first, so that mpv shutting down is not reported to it.
        if self._syncplay is not None:
            self._syncplay.stop()
        self._dual.shutdown()
        # The client would otherwise reconnect to mpv while it shuts down.
        get_mpv_client().stop()
        self._mpv.stop()

    def _on_signal(self, signum, _frame) -> None:
        self.request_shutdown(f"Signal {signum}")

    def _on_mpv_exit(self, code: int | None) -> None:
        # Runs on the mpv watch thread, also when stop() ends mpv.
        get_mpv_client().stop()
        self.request_shutdown(f"mpv exited (code={code})")

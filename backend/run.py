#!/usr/bin/env python3
"""Start the PlayerCTL-Web Flask backend (dual listeners)."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading


def main() -> int:
    parser = argparse.ArgumentParser(description="PlayerCTL-Web backend")
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="Verbose logs (-v = DEBUG for playerctl_web.*)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Loopback port (default: a free one)",
    )
    parser.add_argument(
        "--lan",
        action="store_true",
        help="Start LAN HTTPS listener on :8080 immediately",
    )
    args, _unknown = parser.parse_known_args()

    # Must be set before SyncplayConnection is constructed.
    os.environ.setdefault("SIMULPLAY_OWN_MPV", "1")

    from playerctl_web import logutil

    level = logging.DEBUG if args.verbose else logging.INFO
    logutil.configure_logging(level)

    from playerctl_web import server as server_mod
    from playerctl_web.server import app
    from playerctl_web.dual_server import DualServer
    from playerctl_web.mpv_ipc import legacy_attach_mode
    from playerctl_web.mpv_manager import ensure_mpv_running, get_mpv_manager
    from playerctl_web import init_syncplay

    log = logging.getLogger("playerctl_web")
    if args.verbose:
        log.info("verbose logging on (level=%s)", logging.getLevelName(level))

    shutdown_requested = threading.Event()

    def _on_signal(signum, _frame):
        log.info("Signal %s - shutting down", signum)
        shutdown_requested.set()

    def _on_mpv_exit(code: int | None) -> None:
        # Runs on the mpv watch thread, also when we stop mpv ourselves.
        if not shutdown_requested.is_set():
            log.info("mpv exited (code=%s) - shutting down", code)
            shutdown_requested.set()

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    mpv = get_mpv_manager()
    dual = DualServer(app=app)
    try:
        if not legacy_attach_mode():
            mpv.on_exit = _on_mpv_exit
            try:
                ensure_mpv_running()
            except FileNotFoundError:
                log.error("mpv not found on PATH - install mpv; continuing without player")

        # Syncplay after mpv + SIMULPLAY_OWN_MPV so we are a real client (no suffix).
        init_syncplay()

        server_mod.dual_server = dual
        port = dual.start_loopback(args.port)
        log.info(
            "Loopback ready at http://127.0.0.1:%s  (capabilities: /api/capabilities)",
            port,
        )
        if args.lan:
            result = dual.start_lan()
            if not result.get("ok"):
                log.error("Failed to start LAN listener: %s", result.get("error"))
                return 1

        shutdown_requested.wait()
        return 0
    finally:
        dual.shutdown()
        mpv.stop()


if __name__ == "__main__":
    sys.exit(main())

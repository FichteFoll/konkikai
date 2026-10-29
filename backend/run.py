#!/usr/bin/env python3
"""Start the PlayerCTL-Web Flask backend (dual listeners)."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time


def main() -> None:
    parser = argparse.ArgumentParser(description="PlayerCTL-Web backend")
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="Verbose logs (-v = DEBUG for playerctl_web.*)",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Legacy single-listener host (use with --port)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Legacy single-listener port (omit for dual mode)",
    )
    parser.add_argument(
        "--lan",
        action="store_true",
        help="Start LAN HTTPS listener on :8080 immediately",
    )
    parser.add_argument(
        "--legacy",
        action="store_true",
        help="Use classic app.run() single listener (dev only)",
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

    if args.verbose:
        logging.getLogger("playerctl_web").info(
            "verbose logging on (level=%s)",
            logging.getLevelName(level),
        )

    if args.legacy or (args.host is not None or args.port is not None):
        host = args.host or "0.0.0.0"
        port = args.port if args.port is not None else 5000
        logging.getLogger("playerctl_web").info(
            "Legacy single listener on %s:%s", host, port
        )
        if not legacy_attach_mode():
            try:
                ensure_mpv_running()
            except FileNotFoundError:
                pass
        init_syncplay()
        app.run(host=host, port=port)
        return

    if not legacy_attach_mode():
        try:
            ensure_mpv_running()
        except FileNotFoundError:
            logging.getLogger("playerctl_web").error(
                "mpv not found on PATH — install mpv; continuing without player"
            )

    # Syncplay after mpv + SIMULPLAY_OWN_MPV so we are a real client (no suffix).
    init_syncplay()

    dual = DualServer(app=app)
    server_mod.dual_server = dual
    port = dual.start_loopback()
    logging.getLogger("playerctl_web").info(
        "Loopback ready at http://127.0.0.1:%s  (capabilities: /api/capabilities)",
        port,
    )
    if args.lan:
        result = dual.start_lan()
        if not result.get("ok"):
            logging.getLogger("playerctl_web").error(
                "Failed to start LAN listener: %s", result.get("error")
            )
            dual.shutdown()
            sys.exit(1)

    def _shutdown(signum, _frame):
        logging.getLogger("playerctl_web").info(
            "Signal %s — shutting down listeners and mpv", signum
        )
        dual.shutdown()
        try:
            get_mpv_manager().stop()
        except Exception:
            pass
        sys.exit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        dual.shutdown()
        try:
            get_mpv_manager().stop()
        except Exception:
            pass


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Start the PlayerCTL-Web Flask backend (dual listeners)."""

from __future__ import annotations

import argparse
import logging
import os
import sys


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

    from playerctl_web.backend import Backend, BackendStartError

    log = logging.getLogger("playerctl_web")
    if args.verbose:
        log.info("verbose logging on (level=%s)", logging.getLevelName(level))

    backend = Backend(port=args.port, lan=args.lan)
    try:
        backend.start()
        backend.wait()
    except BackendStartError as e:
        log.error("%s", e)
        return 1
    finally:
        backend.stop()
    return 0

if __name__ == "__main__":
    sys.exit(main())

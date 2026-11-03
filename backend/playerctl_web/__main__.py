"""Start the PlayerCTL-Web Flask backend (dual listeners).

Installed as the `playerctl-web` command; also runs as `python -m playerctl_web`.
"""

from __future__ import annotations

import argparse
import logging
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="PlayerCTL-Web backend")
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="Verbose logs (-v = DEBUG, -vv = TRACE for playerctl_web.*)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=5000,
        help="Loopback port (default: 5000, 0: a free one)",
    )
    parser.add_argument(
        "--lan",
        action="store_true",
        default=None,
        help="Start LAN HTTPS listener on :8080 immediately (default: PLAYERCTL_WEB_LAN)",
    )
    args, _unknown = parser.parse_known_args()

    from playerctl_web import logutil

    if args.verbose >= 2:
        level = logutil.TRACE
    elif args.verbose:
        level = logging.DEBUG
    else:
        level = logging.INFO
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

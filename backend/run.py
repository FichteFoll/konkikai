#!/usr/bin/env python3
"""Start the PlayerCTL-Web Flask backend."""

from __future__ import annotations

import argparse
import logging
import sys


def main() -> None:
    parser = argparse.ArgumentParser(description="PlayerCTL-Web backend")
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="Verbose logs (-v = DEBUG for playerctl_web.*)",
    )
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5000)
    args, _unknown = parser.parse_known_args()

    from playerctl_web import logutil

    level = logging.DEBUG if args.verbose else logging.INFO
    logutil.configure_logging(level)

    # Import after logging is configured so import-time messages use the level.
    from playerctl_web.server import app

    if args.verbose:
        logging.getLogger("playerctl_web").info(
            "verbose logging on (level=%s)",
            logging.getLevelName(level),
        )

    app.run(host=args.host, port=args.port)


if __name__ == "__main__":
    main()

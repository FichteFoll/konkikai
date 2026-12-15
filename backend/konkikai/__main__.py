"""Start the konkikai Flask backend (dual listeners).

Installed as the `konkikai` command; also runs as `python -m konkikai`.
"""

from __future__ import annotations

import argparse
import logging
import sys

log = logging.getLogger("konkikai")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="konkikai backend")
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="Verbose logs (-v = DEBUG, -vv = TRACE for konkikai.*)",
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
        help="Start LAN HTTPS listener on :8080 immediately (default: KONKIKAI_LAN)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    # Unknown arguments are ignored rather than fatal,
    # so that a stray or obsolete argument still starts the backend.
    args, _ = _parser().parse_known_args(argv)

    from konkikai import logutil

    if args.verbose >= 2:
        level = logutil.TRACE
    elif args.verbose:
        level = logging.DEBUG
    else:
        level = logging.INFO
    logutil.configure_logging(level)

    from konkikai.backend import Backend, BackendStartError

    if args.verbose:
        log.info("verbose logging on (level=%s)", logging.getLevelName(level))

    backend = Backend(port=args.port, lan=args.lan)
    try:
        backend.start()
        backend.wait()
    except BackendStartError as e:
        # The message says what to fix; a traceback would bury it.
        log.error("%s", e)  # ruff: ignore[logging-error-instead-of-exception]
        return 1
    finally:
        backend.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Start the konkikai Flask backend (dual listeners).

Installed as the `konkikai` command; also runs as `python -m konkikai`.
"""

from __future__ import annotations

import argparse
import logging
import sys
from importlib.metadata import version

log = logging.getLogger("konkikai")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="konkikai backend")
    parser.add_argument("--version", action="version", version=f"konkikai {version('konkikai')}")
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
        help="Loopback port (default: 5000, or 0 with --app; 0: the last one or a free one)",
    )
    parser.add_argument(
        "--app",
        action="store_true",
        help="Open the UI in an app window of Edge, Chrome or Chromium; closing it stops konkikai",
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

    from konkikai import app_window
    from konkikai.backend import Backend, BackendStartError

    if args.verbose:
        log.info("verbose logging on (level=%s)", logging.getLevelName(level))

    browser = None
    if args.app:
        try:
            browser = app_window.find_browser()
        except app_window.BrowserNotFoundError as e:
            log.error("%s", e)  # ruff: ignore[logging-error-instead-of-exception]
            return 1

    port = args.port
    if port is None:
        port = 0 if args.app else 5000
    backend = Backend(port=port, lan=args.lan)
    window = None
    try:
        url = backend.start()
        if browser:
            window = app_window.AppWindow(browser, url, on_close=backend.request_shutdown)
        backend.wait()
    except BackendStartError as e:
        # The message says what to fix; a traceback would bury it.
        log.error("%s", e)  # ruff: ignore[logging-error-instead-of-exception]
        return 1
    finally:
        if window:
            window.close()
        backend.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())

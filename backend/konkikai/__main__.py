"""Start the konkikai Flask backend (dual listeners), or seed its config from Syncplay.

Installed as the `konkikai` command; also runs as `python -m konkikai`.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from konkikai.syncplay import ini

log = logging.getLogger("konkikai")


def _parser() -> tuple[argparse.ArgumentParser, argparse.ArgumentParser]:
    """The top-level parser and the `import-syncplay` subparser."""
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
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    importer = commands.add_parser(
        "import-syncplay",
        help="Seed config.toml from Syncplay's syncplay.ini and move old data directories",
        description="Seed config.toml from Syncplay's syncplay.ini, including its [simulplay] section, "
        "and move the playerctl-web data directories to konkikai.",
    )
    importer.add_argument(
        "--syncplay-config",
        type=Path,
        default=ini.DEFAULT_SYNCPLAY_INI,
        metavar="PATH",
        help=f"Syncplay config to import (default: {ini.DEFAULT_SYNCPLAY_INI})",
    )
    importer.add_argument("--force", action="store_true", help="Replace an existing config.toml")
    return parser, importer


def hint_missing_config() -> None:
    from konkikai import config

    path = config.config_path()
    if not path.exists():
        log.info('No config at %s; run "konkikai import-syncplay" to seed it from Syncplay', path)


def main(argv: list[str] | None = None) -> int:
    parser, importer = _parser()
    # Unknown arguments are tolerated when running the backend only:
    # a typo in an import option must not fall back to the real syncplay.ini.
    args, unknown = parser.parse_known_args(argv)
    if args.command == "import-syncplay" and unknown:
        importer.error(f"unrecognized arguments: {' '.join(unknown)}")

    from konkikai import logutil

    if args.verbose >= 2:
        level = logutil.TRACE
    elif args.verbose:
        level = logging.DEBUG
    else:
        level = logging.INFO
    logutil.configure_logging(level)

    if args.command == "import-syncplay":
        from konkikai import migrate

        return migrate.import_syncplay(args.syncplay_config, force=args.force)

    from konkikai.backend import Backend, BackendStartError

    if args.verbose:
        log.info("verbose logging on (level=%s)", logging.getLevelName(level))
    hint_missing_config()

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

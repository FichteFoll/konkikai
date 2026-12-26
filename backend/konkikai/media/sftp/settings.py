"""
Config readers of the SFTP search and downloads.

Env:
  FTP_DOWNLOAD_DIR     local download root (default ~/Downloads/konkikai)
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from konkikai import config

logger = logging.getLogger(__name__)


def app_settings() -> dict[str, str]:
    try:
        return config.read_app_settings()
    except Exception:
        return {}


def max_concurrent_downloads() -> int:
    """Never raises: a broken config file must not stall the queue."""
    try:
        return config.read_max_concurrent_downloads()
    except (OSError, config.ConfigError) as e:
        logger.warning("cannot read the number of parallel downloads, using the default: %s", e)
        return config.DEFAULT_MAX_CONCURRENT_DOWNLOADS


def speed_limit() -> str:
    """curl's `--limit-rate` for one download, `""` for none."""
    return (app_settings().get("downloadSpeedLimit") or "").strip()


def configured_host() -> str:
    """SFTP host for downloads only — no built-in default (must configure)."""
    return (
        os.environ.get("SFTP_HOST")
        or os.environ.get("FTP_HOST")
        or app_settings().get("ftpHost")
        or ""
    ).strip()


def user() -> str:
    """Username on the SFTP server, `""` to take the login from `~/.netrc`."""
    return (app_settings().get("ftpUser") or "").strip()


def download_dir() -> Path:
    """Never raises: the download queue calls it while holding `_downloads_lock`."""
    try:
        return config.download_dir()
    except (OSError, config.ConfigError) as e:
        logger.warning("cannot read the download directory, using the default: %s", e)
        return Path(config.DEFAULT_DOWNLOAD_DIR).expanduser().resolve()


def search_script() -> str:
    return (
        os.environ.get("KONKIKAI_SEARCH_SCRIPT") or app_settings().get("searchScript") or ""
    ).strip()


def index_root() -> str:
    """Folder the built-in search reads from, `""` for the SFTP home folder."""
    return (app_settings().get("ftpIndexRoot") or "").strip()

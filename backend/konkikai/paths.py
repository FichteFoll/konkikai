"""Application directories for config, cache, data and state.

On Unix (and other non-Windows platforms) this follows the XDG Base Directory
Specification: https://specifications.freedesktop.org/basedir-spec/latest/

On Windows it uses the conventional locations under %APPDATA% and
%LOCALAPPDATA% so settings can be shared with other desktop apps (including
official Syncplay) and so roaming vs local data are separated.

None of the functions creates a directory.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR = "konkikai"

_IS_WINDOWS = sys.platform == "win32"


def _home(var: str, *default: str) -> Path:
    raw = os.environ.get(var, "").strip()
    return Path(raw).expanduser() if raw else Path.home().joinpath(*default)


def config_home() -> Path:
    """Base directory for user-specific configuration files."""
    if _IS_WINDOWS:
        # Official Syncplay (installer) stores settings under %APPDATA%.
        return _home("APPDATA", "AppData", "Roaming")
    return _home("XDG_CONFIG_HOME", ".config")


def cache_home() -> Path:
    """Base directory for non-essential cached data."""
    if _IS_WINDOWS:
        return _home("LOCALAPPDATA", "AppData", "Local")
    return _home("XDG_CACHE_HOME", ".cache")


def data_home() -> Path:
    """Base directory for persistent application data (certs, sessions, …)."""
    if _IS_WINDOWS:
        # Keep alongside cache under Local; certs and tokens should not roam.
        return _home("LOCALAPPDATA", "AppData", "Local")
    return _home("XDG_DATA_HOME", ".local", "share")


def state_home() -> Path:
    """Base directory for runtime state (port file, notification cursor, …)."""
    if _IS_WINDOWS:
        return _home("LOCALAPPDATA", "AppData", "Local")
    return _home("XDG_STATE_HOME", ".local", "state")


def config_dir() -> Path:
    return config_home() / APP_DIR


def cache_dir() -> Path:
    return cache_home() / APP_DIR


def data_dir() -> Path:
    return data_home() / APP_DIR


def state_dir() -> Path:
    return state_home() / APP_DIR

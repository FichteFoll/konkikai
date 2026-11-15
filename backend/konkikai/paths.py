"""XDG base directories and konkikai's directory in each of them.

See https://specifications.freedesktop.org/basedir-spec/latest/.
None of the functions creates a directory.
"""

from __future__ import annotations

import os
from pathlib import Path

APP_DIR = "konkikai"


def _home(var: str, *default: str) -> Path:
    raw = os.environ.get(var, "").strip()
    return Path(raw).expanduser() if raw else Path.home().joinpath(*default)


def config_home() -> Path:
    return _home("XDG_CONFIG_HOME", ".config")


def cache_home() -> Path:
    return _home("XDG_CACHE_HOME", ".cache")


def data_home() -> Path:
    return _home("XDG_DATA_HOME", ".local", "share")


def state_home() -> Path:
    return _home("XDG_STATE_HOME", ".local", "state")


def config_dir() -> Path:
    return config_home() / APP_DIR


def cache_dir() -> Path:
    return cache_home() / APP_DIR


def data_dir() -> Path:
    return data_home() / APP_DIR


def state_dir() -> Path:
    return state_home() / APP_DIR

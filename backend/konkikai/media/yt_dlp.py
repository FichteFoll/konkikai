"""
Finding the yt-dlp that mpv uses.

This follows mpv's `player/lua/ytdl_hook.lua`
(https://github.com/mpv-player/mpv/blob/master/player/lua/ytdl_hook.lua),
which tries each name in mpv's config directory first and then on `PATH`.
The names are those of its option `ytdl_path`, so there is no setting for them here.

mpv's property `user-data/mpv/ytdl/path` is of no use:
mpv sets it only after it has opened a link, and older versions never do.
"""

from __future__ import annotations

import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from konkikai.mpv.client import get_mpv_client

_IS_WINDOWS = sys.platform == "win32"
_DEFAULT_NAMES = ("yt-dlp", "yt-dlp_x86", "youtube-dl")
_OPTION = "ytdl_path"


def find() -> str | None:
    """The path of yt-dlp, `None` when there is none.

    This asks the running mpv and may wait for its answers,
    so do not call it while holding a lock or building a payload.
    """
    try:
        return _first(_find_as_mpv, _names(_configured_names()))
    except OSError:
        # mpv does not answer.
        return _first(shutil.which, _DEFAULT_NAMES)


def _first(search: Callable[[str], str | None], names: tuple[str, ...]) -> str | None:
    return next((path for name in names if (path := search(_file_name(name)))), None)


def _names(configured: str) -> tuple[str, ...]:
    names = configured.split(";" if _IS_WINDOWS else ":")
    return tuple(name for name in names if name) or _DEFAULT_NAMES


def _file_name(name: str) -> str:
    return f"{name}.exe" if _IS_WINDOWS and not name.lower().endswith(".exe") else name


def _find_as_mpv(name: str) -> str | None:
    if path := _mpv_file(f"~~/{name}"):
        return str(path)
    # Windows looks next to the program that starts another one before `PATH`.
    if _IS_WINDOWS and (path := _mpv_file(f"~~exe_dir/{name}")):
        return str(path)
    return shutil.which(name)


def _configured_names() -> str:
    """The value of `ytdl_path`; that of `script-opts` wins over the file, also when it is empty."""
    options = _ask_mpv("get_property", "script-opts")
    if isinstance(options, dict) and isinstance(names := options.get(f"ytdl_hook-{_OPTION}"), str):
        return names
    path = _mpv_file("~~/script-opts/ytdl_hook.conf")
    return _names_in_file(path) if path else ""


def _names_in_file(path: Path) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        # Not to be mistaken for an mpv that does not answer
        return ""
    prefix = f"{_OPTION}="
    return next(
        (line.removeprefix(prefix) for line in reversed(lines) if line.startswith(prefix)), ""
    )


def _mpv_file(path: str) -> Path | None:
    """An existing file by a path that mpv expands."""
    expanded = _ask_mpv("expand-path", path)
    if not isinstance(expanded, str):
        return None
    # Without such a directory, as with `--no-config`, mpv answers with a relative path.
    file = Path(expanded)
    return file if file.is_absolute() and file.is_file() else None


def _ask_mpv(*command: str) -> object:
    """The data of mpv's answer, `None` for an error; raises `OSError` without an answer."""
    return get_mpv_client().command(list(command)).get("data")

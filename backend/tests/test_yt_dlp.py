"""Finding the yt-dlp that mpv uses."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest

from konkikai.media import yt_dlp

# The fixtures of `conftest.py` replace `yt_dlp.find` in every test.
from konkikai.media.yt_dlp import find

EXE = ".exe" if sys.platform == "win32" else ""


class _FakeMpvClient:
    """Answers as mpv does, with `config_dir=None` for an mpv started with `--no-config`."""

    def __init__(self, config_dir: Path | None) -> None:
        self.config_dir = config_dir
        self.exe_dir: Path | None = None
        self.script_opts: dict[str, str] = {}
        self.error: OSError | None = None
        self.commands: list[list[str]] = []

    def command(self, command: list[str]) -> dict[str, Any]:
        self.commands.append(command)
        if self.error is not None:
            raise self.error
        if command == ["get_property", "script-opts"]:
            return {"error": "success", "data": self.script_opts}
        name, path = command
        assert name == "expand-path"
        prefix, _, rest = path.partition("/")
        directory = {"~~": self.config_dir, "~~exe_dir": self.exe_dir}[prefix]
        return {"error": "success", "data": str(directory / rest) if directory else rest}


@pytest.fixture
def config_dir(tmp_path) -> Path:
    path = tmp_path / "mpv"
    (path / "script-opts").mkdir(parents=True)
    return path


@pytest.fixture
def bin_dir(tmp_path, monkeypatch) -> Path:
    """The only directory on `PATH`."""
    path = tmp_path / "bin"
    path.mkdir()
    monkeypatch.setenv("PATH", str(path))
    return path


@pytest.fixture
def mpv(config_dir, bin_dir, monkeypatch) -> _FakeMpvClient:
    client = _FakeMpvClient(config_dir)
    monkeypatch.setattr(yt_dlp, "get_mpv_client", lambda: client)
    return client


def _program(directory: Path, name: str, suffix: str = EXE) -> str:
    path = directory / f"{name}{suffix}"
    path.touch(mode=0o755)
    return str(path)


def _write_conf(config_dir: Path, text: str) -> None:
    (config_dir / "script-opts" / "ytdl_hook.conf").write_text(text, encoding="utf-8")


def test_the_config_directory_of_mpv_wins_over_the_path(mpv, config_dir, bin_dir):
    on_path = _program(bin_dir, "yt-dlp")
    assert find() == on_path

    in_config_dir = _program(config_dir, "yt-dlp")
    assert find() == in_config_dir


def test_an_earlier_name_on_the_path_wins_over_a_later_one_in_the_config_directory(
    mpv, config_dir, bin_dir
):
    _program(config_dir, "youtube-dl")
    last = _program(config_dir, "yt-dlp_x86")
    assert find() == last

    first = _program(bin_dir, "yt-dlp")
    assert find() == first


def test_the_names_of_script_opts_replace_the_default_ones(mpv, bin_dir):
    _program(bin_dir, "yt-dlp")
    second = _program(bin_dir, "second")
    mpv.script_opts = {"osc-visibility": "auto", "ytdl_hook-ytdl_path": f"first{os.pathsep}second"}
    assert find() == second

    first = _program(bin_dir, "first")
    assert find() == first


def test_the_last_path_in_the_conf_file_counts_unless_script_opts_has_one(mpv, config_dir, bin_dir):
    programs = {name: _program(bin_dir, name) for name in ("old", "conf", "opts", "yt-dlp")}
    _write_conf(
        config_dir,
        f"exclude=a\nytdl_path=old\nytdl_path=missing{os.pathsep}conf\n#ytdl_path=old\n",
    )
    assert find() == programs["conf"]

    mpv.script_opts = {"ytdl_hook-ytdl_path": "opts"}
    assert find() == programs["opts"]

    mpv.script_opts = {"ytdl_hook-ytdl_path": ""}
    assert find() == programs["yt-dlp"]


def test_an_absolute_path_is_used(mpv, tmp_path, bin_dir):
    _program(bin_dir, "yt-dlp")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    program = _program(elsewhere, "my-yt-dlp")
    mpv.script_opts = {"ytdl_hook-ytdl_path": program}

    assert find() == program


def test_a_relative_answer_of_mpv_is_not_a_file_in_its_config_directory(
    mpv, config_dir, bin_dir, monkeypatch
):
    mpv.config_dir = None
    _program(config_dir, "yt-dlp")
    _write_conf(config_dir, "ytdl_path=conf\n")
    _program(bin_dir, "conf")
    on_path = _program(bin_dir, "youtube-dl")
    monkeypatch.chdir(config_dir)
    if sys.platform == "win32":
        # Windows looks in the current directory before `PATH`.
        monkeypatch.setenv("NoDefaultCurrentDirectoryInExePath", "1")

    assert find() == on_path


@pytest.mark.parametrize("error", [FileNotFoundError(), ConnectionError(), TimeoutError()])
def test_the_path_is_searched_when_mpv_does_not_answer(mpv, config_dir, bin_dir, error):
    _program(config_dir, "yt-dlp")
    on_path = _program(bin_dir, "youtube-dl")
    mpv.error = error

    assert find() == on_path
    assert len(mpv.commands) == 1


def test_nothing_is_found(mpv):
    assert find() is None

    mpv.error = FileNotFoundError()
    assert find() is None


def test_windows_looks_for_exe_files_and_next_to_mpv(
    mpv, tmp_path, config_dir, bin_dir, monkeypatch
):
    monkeypatch.setattr(yt_dlp, "_IS_WINDOWS", True)
    mpv.exe_dir = tmp_path / "program"
    mpv.exe_dir.mkdir()
    mpv.script_opts = {"ytdl_hook-ytdl_path": "a:b;tool;other.EXE"}

    # Spelled as in the option, for file systems that tell upper from lower case
    other = _program(bin_dir, "other", ".EXE")
    assert find() == other
    on_path = _program(bin_dir, "tool", ".exe")
    assert find() == on_path
    next_to_mpv = _program(mpv.exe_dir, "tool", ".exe")
    assert find() == next_to_mpv
    in_config_dir = _program(config_dir, "tool", ".exe")
    assert find() == in_config_dir


def test_windows_looks_for_exe_files_when_mpv_does_not_answer(mpv, bin_dir, monkeypatch):
    monkeypatch.setattr(yt_dlp, "_IS_WINDOWS", True)
    mpv.error = FileNotFoundError()
    on_path = _program(bin_dir, "yt-dlp", ".exe")

    assert find() == on_path

"""Startup failures of the managed mpv."""

from __future__ import annotations

import os
import stat
import sys
import tempfile
from pathlib import Path

import pytest

from konkikai.mpv.manager import MpvManager, MpvStartError, xdg_runtime_dir


@pytest.fixture(autouse=True)
def _no_configured_mpv(monkeypatch):
    """Isolate from the developer's config.toml for process start tests."""
    monkeypatch.setattr(
        "konkikai.mpv.manager.configured_mpv_path",
        lambda: None,
    )


def _fake_mpv(directory: Path, exit_code: int = 0) -> Path:
    """An executable script that a lookup of ``mpv`` in ``directory`` finds."""
    if sys.platform == "win32":
        script = directory / "mpv.bat"
        script.write_text(f"@exit {exit_code}\n")
    else:
        script = directory / "mpv"
        script.write_text(f"#!/bin/sh\nexit {exit_code}\n")
        script.chmod(0o755)
    return script


def test_start_without_mpv_binary_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr("konkikai.mpv.manager.extra_args_from_config", list)

    with pytest.raises(MpvStartError, match=r"not found|could not start"):
        MpvManager(socket_path=tmp_path / "mpv.sock").start()


def test_start_raises_when_mpv_exits_before_its_socket_is_up(tmp_path, monkeypatch):
    _fake_mpv(tmp_path, exit_code=3)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr("konkikai.mpv.manager.extra_args_from_config", list)
    manager = MpvManager(socket_path=tmp_path / "mpv.sock")

    try:
        with pytest.raises(MpvStartError, match="code=3"):
            manager.start()
    finally:
        manager.stop()


def test_resolve_mpv_binary_prefers_configured_file(tmp_path, monkeypatch):
    from konkikai.mpv import manager as m

    monkeypatch.setenv("PATH", str(tmp_path))
    binary = tmp_path / "custom-mpv"
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)
    assert m.resolve_mpv_binary(str(binary)) == str(binary.resolve())


def test_resolve_mpv_binary_rejects_missing_configured_path(tmp_path, monkeypatch):
    from konkikai.mpv import manager as m

    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(m.MpvStartError, match="configured mpv path not found"):
        m.resolve_mpv_binary(str(tmp_path / "missing"))


def test_resolve_mpv_binary_uses_path_not_sys_executable_dir(tmp_path, monkeypatch):
    """A venv interpreter lives under /usr/bin after resolve; must not win over PATH."""
    from konkikai.mpv import manager as m

    fake = _fake_mpv(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(m.sys, "frozen", False, raising=False)
    # As paths, since Windows appends the extension in the case of `PATHEXT`.
    assert Path(m.resolve_mpv_binary()) == fake


def test_boolean_protected_flags_do_not_swallow_the_next_arg(monkeypatch):
    from konkikai.mpv import manager as m

    monkeypatch.setattr(
        "konkikai.config.read_app_settings",
        lambda: {"mpvArgs": "--idle --vo=gpu --keep-open --hwdec=auto"},
    )
    assert m.extra_args_from_config() == ["--vo=gpu", "--hwdec=auto"]


def test_input_ipc_server_swallows_following_value(monkeypatch):
    from konkikai.mpv import manager as m

    monkeypatch.setattr(
        "konkikai.config.read_app_settings",
        lambda: {"mpvArgs": "--input-ipc-server evil.sock --vo=gpu"},
    )
    assert m.extra_args_from_config() == ["--vo=gpu"]


def test_extra_args_keep_quoted_paths_with_spaces(monkeypatch):
    from konkikai.mpv import manager as m

    monkeypatch.setattr(m, "_IS_WINDOWS", True)
    monkeypatch.setattr(
        "konkikai.config.read_app_settings",
        lambda: {
            "mpvArgs": '--vo=gpu --screenshot-directory="C:\\My Shots"',
        },
    )
    assert m.extra_args_from_config() == [
        "--vo=gpu",
        R"--screenshot-directory=C:\My Shots",
    ]


def test_posix_shlex_single_quotes_and_backslash(monkeypatch):
    from konkikai.mpv import manager as m

    monkeypatch.setattr(m, "_IS_WINDOWS", False)
    monkeypatch.setattr(
        "konkikai.config.read_app_settings",
        lambda: {
            "mpvArgs": "--screenshot-directory='/home/u/My Shots' --vo=gpu",
        },
    )
    assert m.extra_args_from_config() == [
        "--screenshot-directory=/home/u/My Shots",
        "--vo=gpu",
    ]


posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX-only fallback")


@pytest.fixture
def temp_root(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tmp_path


def assert_private(path: Path, root: Path, uid: int) -> None:
    st = path.lstat()
    assert stat.S_ISDIR(st.st_mode)
    assert path.parent == root
    assert st.st_uid == uid
    assert stat.S_IMODE(st.st_mode) == 0o700


@posix_only
def test_runtime_dir_fallback_is_private_dir_in_temp_dir(temp_root):
    real_uid = os.getuid()

    result = xdg_runtime_dir()

    assert result == temp_root / f"konkikai-{real_uid}"
    assert_private(result, temp_root, real_uid)


@posix_only
def test_runtime_dir_fallback_refuses_dir_of_another_owner(temp_root, monkeypatch):
    real_uid = os.getuid()
    foreign = temp_root / f"konkikai-{real_uid + 1}"
    foreign.mkdir()
    monkeypatch.setattr(os, "getuid", lambda: real_uid + 1)

    result = xdg_runtime_dir()

    assert result != foreign
    assert_private(result, temp_root, real_uid)


@posix_only
def test_runtime_dir_fallback_refuses_symlink(temp_root):
    real_uid = os.getuid()
    target = temp_root / "elsewhere"
    target.mkdir()
    link = temp_root / f"konkikai-{real_uid}"
    link.symlink_to(target)

    result = xdg_runtime_dir()

    assert result not in {link, target}
    assert_private(result, temp_root, real_uid)


@posix_only
def test_runtime_dir_fallback_refuses_regular_file(temp_root):
    real_uid = os.getuid()
    (temp_root / f"konkikai-{real_uid}").write_text("")

    result = xdg_runtime_dir()

    assert_private(result, temp_root, real_uid)

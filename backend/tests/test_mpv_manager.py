"""Startup failures of the managed mpv."""

from __future__ import annotations

import pytest

from konkikai.mpv.manager import MpvManager, MpvStartError


@pytest.fixture(autouse=True)
def _no_configured_mpv(monkeypatch):
    """Isolate from the developer's config.toml for process start tests."""
    monkeypatch.setattr(
        "konkikai.mpv.manager.configured_mpv_path",
        lambda: None,
    )


def test_start_without_mpv_binary_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr("konkikai.mpv.manager.extra_args_from_config", lambda: [])

    with pytest.raises(MpvStartError, match="not found|could not start"):
        MpvManager(socket_path=tmp_path / "mpv.sock").start()


def test_start_raises_when_mpv_exits_before_its_socket_is_up(tmp_path, monkeypatch):
    fake = tmp_path / "mpv"
    fake.write_text("#!/bin/sh\nexit 3\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr("konkikai.mpv.manager.extra_args_from_config", lambda: [])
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

    fake = tmp_path / "mpv"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(m.sys, "frozen", False, raising=False)
    assert m.resolve_mpv_binary() == str(fake)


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
        r"--screenshot-directory=C:\My Shots",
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

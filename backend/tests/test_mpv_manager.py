"""Startup failures of the managed mpv."""

from __future__ import annotations

import pytest

from playerctl_web.mpv_manager import MpvManager, MpvStartError


def test_start_without_mpv_binary_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))

    with pytest.raises(MpvStartError, match="not found"):
        MpvManager(socket_path=tmp_path / "mpv.sock").start()


def test_start_raises_when_mpv_exits_before_its_socket_is_up(tmp_path, monkeypatch):
    fake = tmp_path / "mpv"
    fake.write_text("#!/bin/sh\nexit 3\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    manager = MpvManager(socket_path=tmp_path / "mpv.sock")

    try:
        with pytest.raises(MpvStartError, match="code=3"):
            manager.start()
    finally:
        manager.stop()

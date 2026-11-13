"""Tests of the backend lifecycle settings."""

from __future__ import annotations

import pytest

from playerctl_web.backend import Backend, lan_enabled_by_env
from playerctl_web.media import ftp


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, False), ("", False), ("0", False), ("off", False), ("1", True), (" Yes ", True), ("on", True)],
)
def test_lan_enabled_by_env(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("PLAYERCTL_WEB_LAN", raising=False)
    else:
        monkeypatch.setenv("PLAYERCTL_WEB_LAN", value)

    assert lan_enabled_by_env() is expected


class _Recorder:
    def __init__(self, calls: list[str], name: str, method: str) -> None:
        setattr(self, method, lambda: calls.append(name))


def test_stop_stops_mpv_client_before_mpv(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        "playerctl_web.backend.get_mpv_client",
        lambda: _Recorder(calls, "client", "stop"),
        raising=False,
    )
    # The real shutdown would leave the process-global `_shutting_down` set for every later test.
    monkeypatch.setattr(ftp, "shutdown_downloads", lambda: calls.append("downloads"), raising=False)
    monkeypatch.setattr(ftp, "close_sftp_session", lambda: calls.append("sftp"), raising=False)
    backend = Backend(lan=False)
    backend._syncplay = _Recorder(calls, "syncplay", "stop")
    backend._dual = _Recorder(calls, "dual", "shutdown")
    backend._mpv = _Recorder(calls, "mpv", "stop")

    backend.stop()

    assert calls == ["downloads", "sftp", "syncplay", "dual", "client", "mpv"]


def test_mpv_exit_stops_mpv_client(monkeypatch):
    shutdown_states: list[bool] = []
    backend = Backend(lan=False)

    class FakeClient:
        def stop(self) -> None:
            shutdown_states.append(backend._shutdown_requested.is_set())

    monkeypatch.setattr("playerctl_web.backend.get_mpv_client", FakeClient, raising=False)

    backend._on_mpv_exit(0)

    assert shutdown_states == [False]
    assert backend._shutdown_requested.is_set()

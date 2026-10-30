"""Tests of the backend lifecycle settings."""

from __future__ import annotations

import pytest

from playerctl_web.backend import lan_enabled_by_env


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

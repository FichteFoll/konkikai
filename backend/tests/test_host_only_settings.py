"""LAN clients must not write the host's library settings or saved lists."""

from __future__ import annotations

from pathlib import Path

import pytest

from playerctl_web.syncplay.ini import read_simulplay_settings
from playerctl_web.web import server
from playerctl_web.web.dual_server import ENV_KEY

LAN = {ENV_KEY: "lan"}
LOCAL = {ENV_KEY: "local"}

HOST_ONLY_WRITES = [
    ("/api/media_directories", {"directories": ["/x"]}),
    ("/api/syncplay_rooms", {"rooms": ["r"]}),
    ("/api/syncplay_servers", {"servers": ["h:1"]}),
    ("/api/simulplay_settings", {"searchScript": "s"}),
]


@pytest.fixture
def ini_client(tmp_path: Path, monkeypatch):
    ini = tmp_path / "syncplay.ini"
    ini.write_text("[client_settings]\nroom = lobby\n", encoding="utf-8")
    monkeypatch.setenv("SYNCPLAY_CONFIG_PATH", str(ini))
    return server.app.test_client(), ini


@pytest.mark.parametrize(("path", "body"), HOST_ONLY_WRITES)
def test_lan_cannot_write_host_settings(ini_client, path, body):
    client, ini = ini_client
    before = ini.read_bytes()
    response = client.post(path, json=body, environ_base=LAN)
    assert response.status_code == 403
    payload = response.get_json()
    assert payload["ok"] is False
    assert payload["error"]
    assert ini.read_bytes() == before


@pytest.mark.parametrize(("path", "body"), HOST_ONLY_WRITES)
def test_host_can_write_host_settings(ini_client, path, body):
    client, ini = ini_client
    before = ini.read_bytes()
    response = client.post(path, json=body, environ_base=LOCAL)
    assert response.status_code == 200
    assert ini.read_bytes() != before


def test_lan_can_write_anilist_thresholds(ini_client):
    client, ini = ini_client
    body = {"anilistPositionPercent": "60", "anilistPlayedPercent": "30"}
    response = client.post("/api/simulplay_settings", json=body, environ_base=LAN)
    assert response.status_code == 200
    settings = read_simulplay_settings(ini)
    assert settings["anilistPositionPercent"] == "60"
    assert settings["anilistPlayedPercent"] == "30"

"""LAN clients must not write the host's library settings or saved lists."""

from __future__ import annotations

from pathlib import Path

import pytest

from konkikai import config
from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY

LAN = {ENV_KEY: "lan"}
LOCAL = {ENV_KEY: "local"}

HOST_ONLY_WRITES = [
    ("/api/media_directories", {"directories": ["/x"]}),
    ("/api/syncplay_recent_rooms", {"rooms": [{"server": "h:1", "room": "r"}]}),
    ("/api/settings", {"searchScript": "s"}),
    ("/api/settings", {"ftpUser": "alice"}),
    ("/api/settings", {"ftpIndexRoot": "/anime"}),
    ("/api/settings", {"maxConcurrentDownloads": "3"}),
    ("/api/settings", {"downloadSpeedLimit": "2M"}),
    ("/api/name_rules", {"rules": ["s/a/b/"]}),
    ("/api/series_titles", {"titles": ["x"]}),
    ("/api/link_titles", {"enabled": False}),
]


@pytest.fixture
def config_client(tmp_path: Path, monkeypatch):
    path = tmp_path / "config.toml"
    path.write_text('[syncplay]\nroom = "lobby"\n', encoding="utf-8")
    monkeypatch.setenv("KONKIKAI_CONFIG", str(path))
    return server.app.test_client(), path


@pytest.mark.parametrize(("path", "body"), HOST_ONLY_WRITES)
def test_lan_cannot_write_host_settings(config_client, path, body):
    client, toml = config_client
    before = toml.read_bytes()
    response = client.post(path, json=body, environ_base=LAN)
    assert response.status_code == 403
    payload = response.get_json()
    assert payload["ok"] is False
    assert payload["error"]
    assert toml.read_bytes() == before


@pytest.mark.parametrize(("path", "body"), HOST_ONLY_WRITES)
def test_host_can_write_host_settings(config_client, path, body):
    client, toml = config_client
    before = toml.read_bytes()
    response = client.post(path, json=body, environ_base=LOCAL)
    assert response.status_code == 200
    assert toml.read_bytes() != before


def test_lan_can_write_anilist_thresholds(config_client):
    client, toml = config_client
    body = {"anilistPositionPercent": "60", "anilistPlayedPercent": "30"}
    response = client.post("/api/settings", json=body, environ_base=LAN)
    assert response.status_code == 200
    settings = config.read_app_settings(toml)
    assert settings["anilistPositionPercent"] == "60"
    assert settings["anilistPlayedPercent"] == "30"

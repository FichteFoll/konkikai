"""Syncplay's trusted domains: URL matching, syncplay.ini keys and routes."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from playerctl_web.syncplay.ini import read_trusted_domains, write_trusted_domains
from playerctl_web.syncplay.trusted_domains import domain_of, is_trusted
from playerctl_web.web import server
from playerctl_web.web.dual_server import ENV_KEY


@pytest.mark.parametrize(
    ("uri", "domains", "expected"),
    [
        ("https://youtube.com/watch?v=1", ["youtube.com"], True),
        ("https://www.youtube.com/watch?v=1", ["youtube.com"], True),
        ("https://m.youtube.com/watch?v=1", ["youtube.com"], False),
        ("https://m.youtube.com/watch?v=1", ["*.youtube.com"], True),
        ("https://a.b.youtube.com/x", ["*.youtube.com"], False),
        ("https://example.com/media/a.mkv", ["example.com/media"], True),
        ("https://example.com/other/a.mkv", ["example.com/media"], False),
        ("http://example.com/a.mkv", ["example.com"], True),
        ("sftp://example.com/a.mkv", ["example.com"], False),
        ("https://evil.com/a.mkv", ["youtube.com"], False),
        ("https://evil.com/a.mkv", [], False),
    ],
)
def test_is_trusted_matches_like_syncplay(uri, domains, expected):
    assert is_trusted(uri, only_trusted=True, domains=domains) is expected


def test_without_only_trusted_every_web_url_is_trusted():
    assert is_trusted("https://evil.com/a.mkv", only_trusted=False, domains=[])
    assert not is_trusted("ftp://evil.com/a.mkv", only_trusted=False, domains=[])


def test_domain_of_drops_www():
    assert domain_of("https://www.example.com/a") == "example.com"
    assert domain_of("https://cdn.example.com/a") == "cdn.example.com"


def test_missing_keys_read_as_syncplay_defaults(tmp_path: Path):
    ini = tmp_path / "syncplay.ini"
    ini.write_text("[client_settings]\nroom = lobby\n", encoding="utf-8")
    assert read_trusted_domains(ini) == {"only_trusted": True, "domains": ["youtube.com", "youtu.be"]}


def test_write_keeps_the_official_clients_format(tmp_path: Path):
    ini = tmp_path / "syncplay.ini"
    ini.write_text("[client_settings]\nroom = lobby\n# keep me\n", encoding="utf-8")

    result = write_trusted_domains(False, ["example.com", " ", "*.cdn.net/v"], ini)

    assert result == {"only_trusted": False, "domains": ["example.com", "*.cdn.net/v"]}
    text = ini.read_text(encoding="utf-8")
    assert "# keep me" in text
    assert "onlySwitchToTrustedDomains = False" in text
    raw = text.split("trustedDomains = ", 1)[1].splitlines()[0]
    assert ast.literal_eval(raw) == ["example.com", "*.cdn.net/v"]


def test_write_rejects_line_breaks(tmp_path: Path):
    with pytest.raises(ValueError):
        write_trusted_domains(True, ["a.com\n[server_data]"], tmp_path / "syncplay.ini")


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    ini = tmp_path / "syncplay.ini"
    ini.write_text("[client_settings]\ntrustedDomains = ['example.com']\n", encoding="utf-8")
    monkeypatch.setenv("SYNCPLAY_CONFIG_PATH", str(ini))
    return server.app.test_client()


def test_check_route_lists_untrusted_urls(client):
    response = client.post(
        "/api/trusted_domains/check",
        json={"urls": ["https://example.com/a.mkv", "https://evil.com/b.mkv", "c.mkv", "-----------x"]},
        environ_base={ENV_KEY: "lan"},
    )
    assert response.get_json() == {"ok": True, "untrusted": ["https://evil.com/b.mkv"]}


def test_lan_cannot_change_trusted_domains(client):
    response = client.post(
        "/api/trusted_domains",
        json={"only_trusted": False, "domains": []},
        environ_base={ENV_KEY: "lan"},
    )
    assert response.status_code == 403


def test_host_changes_trusted_domains(client):
    response = client.post(
        "/api/trusted_domains",
        json={"only_trusted": True, "domains": ["evil.com"]},
        environ_base={ENV_KEY: "local"},
    )
    assert response.get_json() == {"ok": True, "only_trusted": True, "domains": ["evil.com"]}
    assert client.get("/api/trusted_domains").get_json()["domains"] == ["evil.com"]

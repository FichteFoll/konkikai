"""Mapping Syncplay's `syncplay.ini` to the `config.toml` schema."""

from __future__ import annotations

from pathlib import Path

from konkikai.migrate import config_from_syncplay

REALISTIC_INI = """\
# Syncplay main config file.
[server_data]
host = sync.example
port = 9001
password = hunter2

[client_settings]
name = TestUser
room = anime
mediaSearchDirectories = ['/home/user/Videos', '/mnt/nas/anime']
publicServers = ["syncplay.pl:8999", "other.example:9000"]
roomList = ['saved', 'anime']
onlySwitchToTrustedDomains = False
trustedDomains = ['example.com',
    '*.cdn.net/v']

[player_settings]
fooBar = 1
"""


def _write_ini(tmp_path: Path, text: str = REALISTIC_INI) -> Path:
    ini = tmp_path / "syncplay.ini"
    ini.write_text(text, encoding="utf-8")
    return ini


def test_config_from_syncplay_maps_every_key(tmp_path: Path):
    doc = config_from_syncplay(_write_ini(tmp_path))

    assert doc.unwrap() == {
        "syncplay": {
            "server": "sync.example:9001",
            "name": "TestUser",
            "room": "anime",
            "saved_servers": ["syncplay.pl:8999", "other.example:9000"],
            "saved_rooms": ["saved", "anime"],
            "only_switch_to_trusted_domains": False,
            "trusted_domains": ["example.com", "*.cdn.net/v"],
        },
        "media": {"directories": ["/home/user/Videos", "/mnt/nas/anime"]},
    }
    text = doc.as_string()
    assert text.startswith(f"# Imported from {tmp_path / 'syncplay.ini'} on ")
    assert "hunter2" not in text


def test_config_from_syncplay_leaves_out_empty_and_missing_keys(tmp_path: Path):
    ini = _write_ini(
        tmp_path,
        "[server_data]\nhost =\nport = 8999\n\n"
        "[client_settings]\nname =\nroom = lobby\nonlySwitchToTrustedDomains =\ntrustedDomains =\n"
        "publicServers = []\nmediaSearchDirectories = []\n",
    )

    assert config_from_syncplay(ini).unwrap() == {"syncplay": {"room": "lobby"}}


def test_config_from_syncplay_keeps_an_explicitly_empty_trusted_domain_list(tmp_path: Path):
    ini = _write_ini(tmp_path, "[client_settings]\ntrustedDomains = []\nroom = lobby\n")

    assert config_from_syncplay(ini).unwrap() == {"syncplay": {"room": "lobby", "trusted_domains": []}}


def test_config_from_syncplay_reads_trusted_domains_from_continuation_lines(tmp_path: Path):
    ini = _write_ini(tmp_path, "[client_settings]\ntrustedDomains =\n    ['a.example', 'b.example']\nroom = lobby\n")

    assert config_from_syncplay(ini).unwrap()["syncplay"]["trusted_domains"] == ["a.example", "b.example"]


def test_config_from_syncplay_defaults_the_port(tmp_path: Path):
    ini = _write_ini(tmp_path, "[server_data]\nhost = sync.example\n")

    assert config_from_syncplay(ini).unwrap() == {"syncplay": {"server": "sync.example:8999"}}

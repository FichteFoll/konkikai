"""Reading Syncplay's syncplay.ini for the import."""

from __future__ import annotations

from pathlib import Path

from konkikai.syncplay import ini as ini_module
from konkikai.syncplay.ini import (
    parse_media_search_directories,
    read_client_settings,
    read_ini_text,
    read_media_directories,
    read_public_servers,
    read_room_list,
    read_simulplay_settings,
    read_trusted_domains,
)


REALISTIC_INI = """\
# Syncplay main config file.
[server_data]
host = syncplay.pl
port = 8999
password =

[client_settings]
name = TestUser
room = anime
# Official client stores a Python list literal:
mediaSearchDirectories = ['/home/user/Videos', '/mnt/nas/anime']
perPlayerArguments = {}
publicServers = ["syncplay.pl:8999", "other.example:9000"]
roomList = ['saved', 'anime']
onlySwitchToTrustedDomains = False
trustedDomains = ['example.com', '*.cdn.net/v']

[player_settings]
fooBar = 1

[simulplay]
ftpHost = ftp.example
anilistSync = 0
"""


def test_parse_list_literal():
    assert parse_media_search_directories("['/a', '/b']") == ["/a", "/b"]


def test_readers(tmp_path: Path):
    ini = tmp_path / "syncplay.ini"
    ini.write_text(REALISTIC_INI, encoding="utf-8")

    assert read_client_settings(ini) == {"name": "TestUser", "room": "anime"}
    assert read_media_directories(ini) == ["/home/user/Videos", "/mnt/nas/anime"]
    assert read_public_servers(ini) == ["syncplay.pl:8999", "other.example:9000"]
    assert read_room_list(ini) == ["saved", "anime"]
    assert read_trusted_domains(ini) == {"only_trusted": False, "domains": ["example.com", "*.cdn.net/v"]}
    settings = read_simulplay_settings(ini)
    assert settings["ftpHost"] == "ftp.example"
    assert settings["anilistSync"] == "0"
    assert settings["searchScript"] == ""


def test_room_list_prepends_the_current_room(tmp_path: Path):
    ini = tmp_path / "syncplay.ini"
    ini.write_text("[client_settings]\nroom = lobby\nroomList = ['a', 'a']\n", encoding="utf-8")

    assert read_room_list(ini) == ["lobby", "a"]
    assert read_room_list(ini, include_current=False) == ["a"]


def test_missing_trusted_domain_keys_read_as_syncplay_defaults(tmp_path: Path):
    ini = tmp_path / "syncplay.ini"
    ini.write_text("[client_settings]\nroom = lobby\n", encoding="utf-8")
    assert read_trusted_domains(ini) == {"only_trusted": True, "domains": ["youtube.com", "youtu.be"]}


def test_readers_default_to_syncplay_ini(tmp_path: Path, monkeypatch):
    ini = tmp_path / "syncplay.ini"
    ini.write_text("[client_settings]\nroom = lobby\n", encoding="utf-8")
    monkeypatch.setattr(ini_module, "DEFAULT_SYNCPLAY_INI", ini)

    assert read_client_settings()["room"] == "lobby"


def test_missing_file_reads_as_empty(tmp_path: Path):
    assert read_ini_text(tmp_path / "syncplay.ini") == ""
    assert read_media_directories(tmp_path / "syncplay.ini") == []

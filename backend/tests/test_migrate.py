"""`konkikai import-syncplay`: seeding `config.toml` and moving files to their XDG directories."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

import konkikai.backend
from konkikai import __main__ as cli
from konkikai import config, logutil
from konkikai.migrate import config_from_syncplay
from konkikai.syncplay import ini as syncplay_ini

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

[simulplay]
ftpHost = ftp.example
ftpDownloadDir = /data/Downloads/anime
rcloneRcAddr = 127.0.0.1:5573
searchScript = /usr/local/bin/search
anilistSync = 0
anilistPositionPercent = 75
anilistPlayedPercent = 33.5
"""


class _ForbiddenBackend:
    """Stands in for `Backend`, so that a misrouted command never starts mpv or binds a port."""

    def __init__(self, *args, **kwargs) -> None:
        pass

    def start(self) -> None:
        raise AssertionError("main started the backend")

    def wait(self) -> None:
        pass

    def stop(self) -> None:
        pass


@pytest.fixture
def dirs(tmp_path: Path, monkeypatch) -> dict[str, Path]:
    homes = {kind: tmp_path / kind for kind in ("config", "cache", "data", "state")}
    for kind, home in homes.items():
        monkeypatch.setenv(f"XDG_{kind.upper()}_HOME", str(home))
    monkeypatch.setattr(syncplay_ini, "DEFAULT_SYNCPLAY_INI", tmp_path / "default-syncplay.ini")
    monkeypatch.setattr(konkikai.backend, "Backend", _ForbiddenBackend)
    monkeypatch.setattr(logutil, "configure_logging", lambda level=logging.INFO: None)
    return homes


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
        "downloads": {
            "ftp_host": "ftp.example",
            "download_dir": "/data/Downloads/anime",
            "rclone_rc_addr": "127.0.0.1:5573",
            "search_script": "/usr/local/bin/search",
        },
        "anilist": {"sync": False, "position_percent": 75.0, "played_percent": 33.5},
    }
    text = doc.as_string()
    assert text.startswith(f"# Imported from {tmp_path / 'syncplay.ini'} on ")
    assert "hunter2" not in text


def test_config_from_syncplay_leaves_out_empty_and_missing_keys(tmp_path: Path):
    ini = _write_ini(
        tmp_path,
        "[server_data]\nhost =\nport = 8999\n\n"
        "[client_settings]\nname =\nroom = lobby\nonlySwitchToTrustedDomains =\ntrustedDomains =\n"
        "publicServers = []\nmediaSearchDirectories = []\n\n"
        "[simulplay]\nftpHost =\nanilistSync =\n",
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


def test_config_from_syncplay_leaves_out_invalid_values(tmp_path: Path, caplog):
    ini = _write_ini(
        tmp_path,
        "[simulplay]\nanilistSync = maybe\nanilistPositionPercent = abc\nanilistPlayedPercent = 150\n"
        "ftpHost = ftp.example\n",
    )

    with caplog.at_level(logging.WARNING, logger="konkikai"):
        doc = config_from_syncplay(ini)

    assert doc.unwrap() == {"downloads": {"ftp_host": "ftp.example"}}
    for key in ("anilistSync", "anilistPositionPercent", "anilistPlayedPercent"):
        assert key in caplog.text


def test_import_syncplay_seeds_config(tmp_path: Path, dirs, capsys):
    ini = _write_ini(tmp_path)

    assert cli.main(["import-syncplay", "--syncplay-config", str(ini)]) == 0

    target = dirs["config"] / "konkikai" / "config.toml"
    assert config.config_path() == target
    assert str(target) in capsys.readouterr().out
    assert config.read_syncplay() == config.SyncplaySettings(
        server="sync.example:9001", name="TestUser", room="anime"
    )
    assert config.read_app_settings() == {
        "ftpHost": "ftp.example",
        "ftpDownloadDir": "/data/Downloads/anime",
        "rcloneRcAddr": "127.0.0.1:5573",
        "searchScript": "/usr/local/bin/search",
        "mpvPath": "",
        "mpvArgs": "",
        "anilistSync": "0",
        "anilistPositionPercent": "75",
        "anilistPlayedPercent": "33.5",
    }
    assert config.read_trusted_domains() == {"only_trusted": False, "domains": ["example.com", "*.cdn.net/v"]}
    assert config.read_media_directories() == ["/home/user/Videos", "/mnt/nas/anime"]

    seeded = target.read_bytes()
    _write_ini(tmp_path, "[client_settings]\nroom = other\n")
    assert cli.main(["import-syncplay", "--syncplay-config", str(ini)]) == 1
    assert target.read_bytes() == seeded

    assert cli.main(["import-syncplay", "--syncplay-config", str(ini), "--force"]) == 0
    assert config.read_syncplay().room == "other"
    assert config.read_app_settings()["ftpHost"] == ""


def test_import_syncplay_fails_for_a_missing_ini(tmp_path: Path, dirs, capsys):
    assert cli.main(["import-syncplay", "--syncplay-config", str(tmp_path / "missing.ini")]) == 1

    assert "missing.ini" in capsys.readouterr().err
    assert not config.config_path().exists()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_import_syncplay_moves_files_to_their_xdg_homes(tmp_path: Path, dirs, capsys):
    legacy_config = dirs["config"] / "playerctl-web"
    legacy_data = dirs["data"] / "playerctl-web"
    config_dir = dirs["config"] / "konkikai"
    cache_dir = dirs["cache"] / "konkikai"
    data_dir = dirs["data"] / "konkikai"
    state_dir = dirs["state"] / "konkikai"
    _write(legacy_config / "anilist_sessions.json", "sessions")
    _write(legacy_config / "anilist_catalog.json", "legacy catalog")
    _write(legacy_config / "anime-relations.txt", "relations")
    _write(legacy_config / "notifications.json", "notifications")
    _write(legacy_config / "leftover.txt", "leftover")
    _write(legacy_data / "certs" / "lan-cert.pem", "cert")
    _write(cache_dir / "anilist_catalog.json", "already cached")

    assert cli.main(["import-syncplay", "--syncplay-config", str(_write_ini(tmp_path))]) == 0

    out = capsys.readouterr().out
    assert _read(cache_dir / "anime-relations.txt") == "relations"
    assert _read(cache_dir / "anilist_catalog.json") == "already cached"
    assert _read(legacy_config / "anilist_catalog.json") == "legacy catalog"
    assert f"Kept {legacy_config / 'anilist_catalog.json'}" in out
    assert _read(data_dir / "anilist_sessions.json") == "sessions"
    assert _read(data_dir / "certs" / "lan-cert.pem") == "cert"
    assert _read(state_dir / "notifications.json") == "notifications"
    assert _read(config_dir / "leftover.txt") == "leftover"
    assert sorted(p.name for p in legacy_config.iterdir()) == ["anilist_catalog.json"]
    assert not legacy_data.exists()
    assert sorted(p.name for p in config_dir.iterdir()) == ["config.toml", "leftover.txt"]


def test_import_syncplay_rejects_unknown_options(tmp_path: Path, dirs):
    ini = _write_ini(tmp_path)

    with pytest.raises(SystemExit) as exc:
        cli.main(["import-syncplay", "--syncplay-config", str(ini), "--syncplay-ini", str(ini)])

    assert exc.value.code == 2
    assert not config.config_path().exists()


def test_run_path_hints_at_the_import_without_a_config(dirs, caplog):
    with caplog.at_level(logging.INFO, logger="konkikai"):
        cli.hint_missing_config()
    assert 'run "konkikai import-syncplay"' in caplog.text
    assert str(config.config_path()) in caplog.text

    caplog.clear()
    config.write_room("lobby")
    with caplog.at_level(logging.INFO, logger="konkikai"):
        cli.hint_missing_config()
    assert caplog.text == ""

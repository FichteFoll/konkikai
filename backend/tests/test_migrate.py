"""`konkikai import-syncplay`: seeding `config.toml` and moving the old data directories."""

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
    config_home = tmp_path / "config"
    data_home = tmp_path / "data"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    monkeypatch.setenv("XDG_DATA_HOME", str(data_home))
    monkeypatch.setattr(syncplay_ini, "DEFAULT_SYNCPLAY_INI", tmp_path / "default-syncplay.ini")
    monkeypatch.setattr(konkikai.backend, "Backend", _ForbiddenBackend)
    monkeypatch.setattr(logutil, "configure_logging", lambda level=logging.INFO: None)
    return {"config": config_home, "data": data_home}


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


def test_import_syncplay_moves_old_data_dirs(tmp_path: Path, dirs, capsys):
    old_config = dirs["config"] / "playerctl-web"
    old_data = dirs["data"] / "playerctl-web"
    new_config = dirs["config"] / "konkikai"
    new_data = dirs["data"] / "konkikai"
    old_config.mkdir(parents=True)
    (old_config / "anilist_sessions.json").write_text("sessions", encoding="utf-8")
    (old_config / "notifications.json").write_text("old notifications", encoding="utf-8")
    (old_data / "certs").mkdir(parents=True)
    (old_data / "certs" / "lan.pem").write_text("cert", encoding="utf-8")
    new_config.mkdir(parents=True)
    (new_config / "loopback_port").write_text("5000", encoding="utf-8")
    (new_config / "notifications.json").write_text("new notifications", encoding="utf-8")

    assert cli.main(["import-syncplay", "--syncplay-config", str(_write_ini(tmp_path))]) == 0

    assert (new_config / "anilist_sessions.json").read_text(encoding="utf-8") == "sessions"
    assert (new_data / "certs" / "lan.pem").read_text(encoding="utf-8") == "cert"
    assert (new_config / "loopback_port").read_text(encoding="utf-8") == "5000"
    assert (new_config / "notifications.json").read_text(encoding="utf-8") == "new notifications"
    assert (old_config / "notifications.json").read_text(encoding="utf-8") == "old notifications"
    assert sorted(p.name for p in old_config.iterdir()) == ["notifications.json"]
    assert not old_data.exists()
    assert (new_config / "config.toml").is_file()
    out = capsys.readouterr().out
    assert f"Kept {old_config / 'notifications.json'}" in out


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

"""The settings routes read and write `config.toml` and never Syncplay's ini."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

import konkikai
from konkikai import config
from konkikai.syncplay import ini
from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY

LOCAL = {ENV_KEY: "local"}

SYNCPLAY_INI = """\
[server_data]
host = ini.example
port = 1111

[client_settings]
name = ini-name
room = ini-room
roomList = ['ini-room-a']
publicServers = ["ini.example:1111"]
mediaSearchDirectories = ['/ini/media']
onlySwitchToTrustedDomains = False
trustedDomains = ['ini.example']

[simulplay]
ftpHost = ini-ftp
searchScript = ini-script
anilistSync = 0
anilistPositionPercent = 33
"""


@pytest.fixture
def offline(monkeypatch) -> None:
    """No route may open a real Syncplay connection."""
    monkeypatch.setattr(server, "_sp", lambda: None)
    monkeypatch.setattr(konkikai, "init_syncplay", lambda **_: None)


def test_settings_routes_leave_syncplay_ini_alone(tmp_path: Path, monkeypatch, offline):
    syncplay_ini = tmp_path / "syncplay.ini"
    syncplay_ini.write_text(SYNCPLAY_INI, encoding="utf-8")
    before = syncplay_ini.read_bytes()
    monkeypatch.setenv("SYNCPLAY_CONFIG_PATH", str(syncplay_ini))
    monkeypatch.setattr(ini, "DEFAULT_SYNCPLAY_INI", syncplay_ini, raising=False)
    media = str(tmp_path / "media")
    client = server.app.test_client()

    posts = [
        ("/api/syncplay_room", {"room": "toml-room", "server": "toml.example:2222"}),
        ("/api/syncplay_servers", {"servers": ["toml.example:2222", "other.example:3333"]}),
        ("/api/syncplay_rooms", {"rooms": ["toml-room-a"]}),
        ("/api/trusted_domains", {"only_trusted": True, "domains": ["toml.example"]}),
        ("/api/media_directories", {"directories": [media]}),
        (
            "/api/settings",
            {
                "ftpHost": "toml-ftp",
                "searchScript": "toml-script",
                "anilistSync": True,
                "anilistPositionPercent": "60",
            },
        ),
    ]
    for path, body in posts:
        response = client.post(path, json=body, environ_base=LOCAL)
        assert response.status_code == 200, (path, response.get_json())
    room = client.get("/api/syncplay_room", environ_base=LOCAL).get_json()
    settings = client.get("/api/settings", environ_base=LOCAL).get_json()

    assert syncplay_ini.read_bytes() == before
    assert room["room"] == "toml-room"
    assert room["name"] == config.DEFAULT_NAME
    assert room["server"] == "toml.example:2222"
    assert settings == {
        "ok": True,
        "ftpHost": "toml-ftp",
        "ftpDownloadDir": "",
        "rcloneRcAddr": "",
        "searchScript": "toml-script",
        "mpvPath": "",
        "mpvArgs": "",
        "anilistSync": "1",
        "anilistPositionPercent": "60",
        "anilistPlayedPercent": "",
    }
    assert tomllib.loads(config.config_path().read_text(encoding="utf-8")) == {
        "syncplay": {
            "room": "toml-room",
            "server": "toml.example:2222",
            "saved_servers": ["toml.example:2222", "other.example:3333"],
            "saved_rooms": ["toml-room-a"],
            "only_switch_to_trusted_domains": True,
            "trusted_domains": ["toml.example"],
        },
        "media": {"directories": [media]},
        "downloads": {"ftp_host": "toml-ftp", "search_script": "toml-script"},
        "anilist": {"sync": True, "position_percent": 60.0},
    }


@pytest.fixture
def config_file(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "config.toml"
    path.write_text('[syncplay]\nroom = "lobby"\n', encoding="utf-8")
    monkeypatch.setenv("KONKIKAI_CONFIG", str(path))
    return path


def test_room_route_rejects_line_breaks(config_file: Path, offline):
    before = config_file.read_bytes()
    response = server.app.test_client().post("/api/syncplay_room", json={"room": "a\n[server_data]"})
    assert response.status_code == 400
    assert config_file.read_bytes() == before


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/settings", {"searchScript": "a\nb"}),
        ("/api/media_directories", {"directories": ["/a\nb"]}),
        ("/api/syncplay_rooms", {"rooms": ["a\nb"]}),
        ("/api/syncplay_servers", {"servers": ["a\nb:1"]}),
        ("/api/syncplay_name", {"name": "a\nb"}),
        ("/api/trusted_domains", {"only_trusted": True, "domains": ["a\nb"]}),
    ],
)
def test_settings_routes_reject_line_breaks(config_file: Path, path, body):
    before = config_file.read_bytes()
    response = server.app.test_client().post(path, json=body, environ_base=LOCAL)
    assert response.status_code == 400
    assert response.get_json()["ok"] is False
    assert config_file.read_bytes() == before


HOST_WRITES = [
    ("/api/media_directories", {"directories": ["/x"]}),
    ("/api/syncplay_rooms", {"rooms": ["r"]}),
    ("/api/syncplay_servers", {"servers": ["h:1"]}),
    ("/api/syncplay_name", {"name": "HostUser"}),
    ("/api/trusted_domains", {"only_trusted": True, "domains": ["a.com"]}),
    ("/api/settings", {"searchScript": "s"}),
]


@pytest.mark.parametrize(("path", "body"), HOST_WRITES)
def test_failed_save_answers_json_error(tmp_path: Path, monkeypatch, path, body):
    # A directory in place of the file makes every write raise an OSError.
    unwritable = tmp_path / "config.toml"
    unwritable.mkdir()
    monkeypatch.setenv("KONKIKAI_CONFIG", str(unwritable))

    response = server.app.test_client().post(path, json=body, environ_base=LOCAL)

    assert response.status_code == 500
    payload = response.get_json()
    assert payload["ok"] is False
    assert payload["error"]


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("get", "/api/settings", None),
        ("get", "/api/syncplay_room", None),
        ("get", "/api/trusted_domains", None),
        *(("post", path, body) for path, body in HOST_WRITES),
    ],
)
def test_invalid_config_answers_json_error(config_file: Path, offline, method, path, body):
    config_file.write_text("[syncplay\n", encoding="utf-8")
    before = config_file.read_bytes()

    response = getattr(server.app.test_client(), method)(path, json=body, environ_base=LOCAL)

    assert response.status_code == 500
    payload = response.get_json()
    assert payload["ok"] is False
    assert str(config_file) in payload["error"]
    assert config_file.read_bytes() == before


def test_room_route_strips_surrounding_whitespace(config_file: Path, offline):
    response = server.app.test_client().post("/api/syncplay_room", json={"room": " r2\n"})

    assert response.status_code == 200
    assert tomllib.loads(config_file.read_text(encoding="utf-8"))["syncplay"]["room"] == "r2"


def test_syncplay_name_round_trip(config_file: Path, offline):
    client = server.app.test_client()
    response = client.post("/api/syncplay_name", json={"name": "  Alice  "}, environ_base=LOCAL)
    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "name": "Alice"}
    assert tomllib.loads(config_file.read_text(encoding="utf-8"))["syncplay"]["name"] == "Alice"
    got = client.get("/api/syncplay_name", environ_base=LOCAL).get_json()
    assert got["ok"] is True
    assert got["name"] == "Alice"


def test_syncplay_name_host_only(config_file: Path, offline):
    response = server.app.test_client().post("/api/syncplay_name", json={"name": "Remote"})
    assert response.status_code == 403
    assert response.get_json()["ok"] is False


@pytest.mark.parametrize("value", [["Alice"], 1, {"n": "x"}, True, None])
def test_syncplay_name_rejects_non_string(config_file: Path, offline, value):
    before = config_file.read_bytes()
    response = server.app.test_client().post(
        "/api/syncplay_name", json={"name": value}, environ_base=LOCAL
    )
    assert response.status_code == 400
    assert response.get_json()["ok"] is False
    assert config_file.read_bytes() == before


@pytest.mark.parametrize("value", [0, 0.0, False, 150])
def test_settings_route_validates_non_string_percents(config_file: Path, value):
    before = config_file.read_bytes()

    response = server.app.test_client().post(
        "/api/settings", json={"anilistPositionPercent": value}, environ_base=LOCAL
    )

    assert response.status_code == 400
    assert response.get_json()["ok"] is False
    assert config_file.read_bytes() == before


def test_settings_route_stores_number_and_removes_null(config_file: Path):
    client = server.app.test_client()

    client.post("/api/settings", json={"anilistPositionPercent": 60}, environ_base=LOCAL)
    assert config.read_app_settings()["anilistPositionPercent"] == "60"

    client.post("/api/settings", json={"anilistPositionPercent": None}, environ_base=LOCAL)
    assert config.read_app_settings()["anilistPositionPercent"] == ""


def test_lan_client_cannot_set_mpv_path(monkeypatch, offline):
    """mpvPath/mpvArgs are host-only like other library settings."""
    monkeypatch.setattr(server, "is_local_request", lambda: False)
    client = server.app.test_client()
    res = client.post("/api/settings", json={"mpvPath": r"C:\evil\mpv.exe"})
    assert res.status_code == 403
    res = client.post("/api/settings", json={"mpvArgs": "--vo=gpu"})
    assert res.status_code == 403


@pytest.fixture
def syncplay_ini_path(tmp_path: Path, monkeypatch) -> Path:
    """Point DEFAULT_SYNCPLAY_INI at a written sample under tmp_path."""
    ini = tmp_path / "syncplay.ini"
    ini.write_text(SYNCPLAY_INI, encoding="utf-8")
    monkeypatch.setattr("konkikai.syncplay.ini.DEFAULT_SYNCPLAY_INI", ini)
    return ini


def test_import_syncplay_from_ini(tmp_path: Path, monkeypatch, offline, syncplay_ini_path: Path):
    config_path = tmp_path / "config.toml"
    monkeypatch.setenv("KONKIKAI_CONFIG", str(config_path))

    client = server.app.test_client()
    response = client.post("/api/import_syncplay", json={}, environ_base=LOCAL)
    assert response.status_code == 200, response.get_json()
    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["name"] == "ini-name"
    assert payload["room"] == "ini-room"
    assert payload["server"] == "ini.example:1111"
    assert payload["backup"] is None
    written = tomllib.loads(config_path.read_text(encoding="utf-8"))
    assert written["syncplay"]["name"] == "ini-name"
    assert written["syncplay"]["room"] == "ini-room"
    assert written["syncplay"]["server"] == "ini.example:1111"

    # Second import without force is refused and leaves the file alone.
    before = config_path.read_bytes()
    blocked = client.post("/api/import_syncplay", json={}, environ_base=LOCAL)
    assert blocked.status_code == 409
    assert blocked.get_json()["exists"] is True
    assert config_path.read_bytes() == before

    assert not list(tmp_path.glob("config.toml.*.bak"))

    # Forced import replaces contents and keeps a timestamped .bak of the previous file.
    syncplay_ini_path.write_text(
        SYNCPLAY_INI.replace("ini-name", "forced-name").replace("ini-room", "forced-room"),
        encoding="utf-8",
    )
    forced = client.post("/api/import_syncplay", json={"force": True}, environ_base=LOCAL)
    assert forced.status_code == 200
    forced_payload = forced.get_json()
    assert forced_payload["ok"] is True
    assert forced_payload["name"] == "forced-name"
    assert forced_payload["room"] == "forced-room"
    backup = Path(forced_payload["backup"])
    assert backup.name.startswith("config.toml.") and backup.name.endswith(".bak")
    assert backup.is_file()
    assert tomllib.loads(config_path.read_text(encoding="utf-8"))["syncplay"]["name"] == "forced-name"
    assert tomllib.loads(backup.read_text(encoding="utf-8"))["syncplay"]["name"] == "ini-name"


def test_import_syncplay_missing_ini(tmp_path: Path, monkeypatch, offline):
    missing = tmp_path / "missing.ini"
    monkeypatch.setenv("KONKIKAI_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setattr("konkikai.syncplay.ini.DEFAULT_SYNCPLAY_INI", missing)
    response = server.app.test_client().post("/api/import_syncplay", json={}, environ_base=LOCAL)
    assert response.status_code == 404
    assert response.get_json()["ok"] is False
    assert not (tmp_path / "config.toml").exists()


def test_import_syncplay_rejects_non_dict_body(tmp_path: Path, monkeypatch, offline, syncplay_ini_path: Path):
    monkeypatch.setenv("KONKIKAI_CONFIG", str(tmp_path / "config.toml"))
    response = server.app.test_client().post(
        "/api/import_syncplay", json=["not", "an", "object"], environ_base=LOCAL
    )
    assert response.status_code == 400
    assert response.get_json()["ok"] is False
    assert not (tmp_path / "config.toml").exists()


@pytest.mark.parametrize("value", ["false", "no", 1, 0, "true"])
def test_import_syncplay_rejects_non_boolean_force(
    tmp_path: Path, monkeypatch, offline, syncplay_ini_path: Path, value
):
    config_path = tmp_path / "config.toml"
    config_path.write_text('[syncplay]\nname = "keep"\n', encoding="utf-8")
    monkeypatch.setenv("KONKIKAI_CONFIG", str(config_path))
    before = config_path.read_bytes()
    response = server.app.test_client().post(
        "/api/import_syncplay", json={"force": value}, environ_base=LOCAL
    )
    assert response.status_code == 400
    assert response.get_json()["ok"] is False
    assert config_path.read_bytes() == before


def test_import_syncplay_host_only(tmp_path: Path, monkeypatch, offline, syncplay_ini_path: Path):
    config_path = tmp_path / "config.toml"
    monkeypatch.setenv("KONKIKAI_CONFIG", str(config_path))
    response = server.app.test_client().post("/api/import_syncplay", json={})
    assert response.status_code == 403
    assert response.get_json()["ok"] is False
    assert not config_path.exists()


def test_import_syncplay_malformed_ini(tmp_path: Path, monkeypatch, offline, syncplay_ini_path: Path):
    """Parse failures become 400 and never create config.toml.

    `config_from_syncplay` skips many invalid values; the route still maps
    raised parse errors (configparser, ValueError, …) to 400.
    """
    import configparser

    monkeypatch.setenv("KONKIKAI_CONFIG", str(tmp_path / "config.toml"))

    def boom(_path):
        raise configparser.Error("bad section")

    monkeypatch.setattr("konkikai.migrate.config_from_syncplay", boom)
    response = server.app.test_client().post("/api/import_syncplay", json={}, environ_base=LOCAL)
    assert response.status_code == 400
    assert response.get_json()["ok"] is False
    assert not (tmp_path / "config.toml").exists()


def test_import_syncplay_backup_failure_aborts(tmp_path: Path, monkeypatch, offline, syncplay_ini_path: Path):
    config_path = tmp_path / "config.toml"
    config_path.write_text('[syncplay]\nname = "keep-me"\n', encoding="utf-8")
    monkeypatch.setenv("KONKIKAI_CONFIG", str(config_path))

    wrote = {"called": False}

    def boom(*_args, **_kwargs):
        raise PermissionError("denied")

    def capture_write(*_args, **_kwargs):
        wrote["called"] = True
        raise AssertionError("write_document must not run after a failed backup")

    monkeypatch.setattr(server.shutil, "copy2", boom)
    monkeypatch.setattr(config, "write_document", capture_write)
    before = config_path.read_bytes()
    response = server.app.test_client().post(
        "/api/import_syncplay", json={"force": True}, environ_base=LOCAL
    )
    assert response.status_code == 500
    assert response.get_json()["ok"] is False
    assert config_path.read_bytes() == before
    assert not list(tmp_path.glob("config.toml.*.bak"))
    assert wrote["called"] is False


def test_import_syncplay_write_failure_leaves_original(
    tmp_path: Path, monkeypatch, offline, syncplay_ini_path: Path
):
    config_path = tmp_path / "config.toml"
    config_path.write_text('[syncplay]\nname = "keep-me"\n', encoding="utf-8")
    monkeypatch.setenv("KONKIKAI_CONFIG", str(config_path))

    def boom_write(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(config, "write_document", boom_write)
    before = config_path.read_bytes()
    response = server.app.test_client().post(
        "/api/import_syncplay", json={"force": True}, environ_base=LOCAL
    )
    assert response.status_code == 500
    assert response.get_json()["ok"] is False
    assert config_path.read_bytes() == before


def test_import_syncplay_updates_live_original_name(
    tmp_path: Path, monkeypatch, offline, syncplay_ini_path: Path
):
    monkeypatch.setenv("KONKIKAI_CONFIG", str(tmp_path / "config.toml"))

    class FakeSp:
        original_name = "stale"

    fake = FakeSp()
    monkeypatch.setattr(server, "_sp", lambda: fake)
    response = server.app.test_client().post("/api/import_syncplay", json={}, environ_base=LOCAL)
    assert response.status_code == 200
    assert fake.original_name == "ini-name"

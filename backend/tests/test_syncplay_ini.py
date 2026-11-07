"""Format-preserving syncplay.ini mediaSearchDirectories write."""

from __future__ import annotations

import os
import stat
import threading
from pathlib import Path

import pytest

from playerctl_web.web import server
from playerctl_web.web.dual_server import ENV_KEY
from playerctl_web.syncplay import ini as ini_module
from playerctl_web.syncplay.ini import (
    format_media_search_directories,
    parse_media_search_directories,
    parse_server_address,
    read_client_settings,
    read_media_directories,
    read_simulplay_settings,
    write_client_setting,
    write_media_directories,
    write_public_servers,
    write_room_list,
    write_server_address,
    write_simulplay_settings,
)


REALISTIC_INI = """\
# Syncplay main config file. Comments are preserved.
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

[player_settings]
# unknown key we must not touch
fooBar = 1
"""


def test_parse_list_literal():
    assert parse_media_search_directories(
        "['/a', '/b']"
    ) == ["/a", "/b"]


def test_format_roundtrip_paths():
    paths = ["/home/user/Videos", "/mnt/nas/anime"]
    raw = format_media_search_directories(paths)
    assert parse_media_search_directories(raw) == paths


def test_write_preserves_comments_and_unknown_keys(tmp_path: Path):
    ini = tmp_path / "syncplay.ini"
    ini.write_text(REALISTIC_INI, encoding="utf-8")
    before = ini.read_text(encoding="utf-8")

    # Write the same directories → only possible change is formatting of that line
    dirs = read_media_directories(ini)
    assert dirs == ["/home/user/Videos", "/mnt/nas/anime"]
    write_media_directories(dirs, ini)
    after = ini.read_text(encoding="utf-8")

    # Comments and unrelated keys survive
    assert "# Syncplay main config file" in after
    assert "fooBar = 1" in after
    assert "name = TestUser" in after
    assert "password =" in after
    # media line still present
    assert "mediaSearchDirectories" in after
    assert read_media_directories(ini) == dirs

    # Changing dirs updates value but keeps structure
    write_media_directories(["/new/path"], ini)
    assert read_media_directories(ini) == ["/new/path"]
    text = ini.read_text(encoding="utf-8")
    assert "# Syncplay main config file" in text
    assert "fooBar = 1" in text
    assert "/new/path" in text
    assert "/home/user/Videos" not in text


def test_insert_when_missing(tmp_path: Path):
    ini = tmp_path / "syncplay.ini"
    ini.write_text(
        "[client_settings]\nname = X\nroom = Y\n",
        encoding="utf-8",
    )
    write_media_directories(["/media"], ini)
    assert read_media_directories(ini) == ["/media"]
    assert "name = X" in ini.read_text(encoding="utf-8")


LINE_BREAKS = ["a\nb", "a\r\n[server_data]", "a\rb", "a\u2028b"]


@pytest.mark.parametrize("value", LINE_BREAKS)
@pytest.mark.parametrize("key", ["room", "name"])
def test_client_setting_rejects_line_breaks(tmp_path: Path, key: str, value: str):
    ini = tmp_path / "syncplay.ini"
    ini.write_text("[client_settings]\nname = X\nroom = Y\n", encoding="utf-8")
    with pytest.raises(ValueError):
        write_client_setting(key, value, ini)
    assert read_client_settings(ini) == {"name": "X", "room": "Y"}


@pytest.mark.parametrize("value", LINE_BREAKS)
def test_simulplay_settings_reject_line_breaks(tmp_path: Path, value: str):
    ini = tmp_path / "syncplay.ini"
    write_simulplay_settings({"searchScript": "/bin/search"}, ini)
    before = ini.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        write_simulplay_settings({"searchScript": value}, ini)
    assert ini.read_text(encoding="utf-8") == before
    assert read_simulplay_settings(ini)["searchScript"] == "/bin/search"


def test_surrounding_whitespace_is_still_stripped(tmp_path: Path):
    ini = tmp_path / "syncplay.ini"
    write_client_setting("room", " lobby\n", ini)
    assert read_client_settings(ini)["room"] == "lobby"


@pytest.fixture
def ini_client(tmp_path: Path, monkeypatch):
    ini = tmp_path / "syncplay.ini"
    ini.write_text("[client_settings]\nroom = lobby\n", encoding="utf-8")
    monkeypatch.setenv("SYNCPLAY_CONFIG_PATH", str(ini))
    return server.app.test_client(), ini


def test_room_route_rejects_line_breaks(ini_client):
    client, ini = ini_client
    before = ini.read_text(encoding="utf-8")
    response = client.post("/api/syncplay_room", json={"room": "a\n[server_data]"})
    assert response.status_code == 400
    assert ini.read_text(encoding="utf-8") == before


def test_simulplay_route_rejects_line_breaks(ini_client):
    client, ini = ini_client
    before = ini.read_text(encoding="utf-8")
    response = client.post(
        "/api/simulplay_settings",
        json={"searchScript": "a\nb"},
        environ_base={ENV_KEY: "local"},
    )
    assert response.status_code == 400
    assert ini.read_text(encoding="utf-8") == before


WRITERS = pytest.mark.parametrize(
    "write, expected",
    [
        (lambda ini: write_media_directories(["/m"], ini), "/m"),
        (lambda ini: write_client_setting("room", "lock-room", ini), "lock-room"),
        (lambda ini: write_public_servers(["s.example:8999"], ini), "s.example:8999"),
        (lambda ini: write_room_list(["lock-room"], ini), "lock-room"),
        (lambda ini: write_simulplay_settings({"ftpHost": "lock-host"}, ini), "lock-host"),
        (lambda ini: write_server_address("lock.example", 8999, ini), "lock.example"),
    ],
    ids=["media", "client", "servers", "rooms", "simulplay", "server_address"],
)


@WRITERS
def test_writer_waits_for_ini_lock(tmp_path: Path, write, expected):
    ini = tmp_path / "syncplay.ini"
    done = threading.Event()

    def run():
        write(ini)
        done.set()

    worker = threading.Thread(target=run)
    ini_module._INI_LOCK.acquire()
    try:
        worker.start()
        assert not done.wait(0.2), "writer finished without waiting for the lock"
    finally:
        ini_module._INI_LOCK.release()
    assert done.wait(2)
    worker.join()
    assert expected in ini.read_text(encoding="utf-8")


def test_write_server_address(tmp_path: Path):
    ini = tmp_path / "syncplay.ini"
    ini.write_text(REALISTIC_INI, encoding="utf-8")

    write_server_address("example.org", 9000, ini)

    expected = REALISTIC_INI.replace("host = syncplay.pl", "host = example.org").replace(
        "port = 8999", "port = 9000"
    )
    assert ini.read_text(encoding="utf-8") == expected


def test_write_server_address_inserts_missing_section(tmp_path: Path):
    ini = tmp_path / "syncplay.ini"
    ini.write_text("[client_settings]\nroom = lobby\n", encoding="utf-8")

    write_server_address("example.org", 8999, ini)

    text = ini.read_text(encoding="utf-8")
    assert text.startswith("[client_settings]\nroom = lobby\n")
    assert "[server_data]\nhost = example.org\nport = 8999\n" in text


def test_parse_server_address_accepts_host_and_port():
    assert parse_server_address(" h:8999 ") == ("h", 8999)


@pytest.mark.parametrize("raw", ["h", ":1", "h:0", "h:70000", "h:x", "h:1\nx"])
def test_parse_server_address_rejects(raw: str):
    with pytest.raises(ValueError):
        parse_server_address(raw)


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/media_directories", {"directories": ["/x"]}),
        ("/api/syncplay_rooms", {"rooms": ["r"]}),
        ("/api/syncplay_servers", {"servers": ["h:1"]}),
        ("/api/simulplay_settings", {"searchScript": "s"}),
    ],
)
def test_failed_save_answers_json_error(tmp_path: Path, monkeypatch, path, body):
    # A directory in place of the ini makes every write raise an OSError.
    unwritable = tmp_path / "syncplay.ini"
    unwritable.mkdir()
    monkeypatch.setenv("SYNCPLAY_CONFIG_PATH", str(unwritable))

    response = server.app.test_client().post(
        path, json=body, environ_base={ENV_KEY: "local"}
    )

    assert response.status_code == 500
    payload = response.get_json()
    assert payload["ok"] is False
    assert payload["error"]


@WRITERS
def test_reader_sees_the_old_file_until_the_write_is_complete(
    tmp_path: Path, monkeypatch, write, expected
):
    ini = tmp_path / "syncplay.ini"
    ini.write_text(REALISTIC_INI, encoding="utf-8")
    seen_while_writing: list[str] = []
    real_replace = os.replace

    def replace(src, dst):
        seen_while_writing.append(ini.read_text(encoding="utf-8"))
        real_replace(src, dst)

    monkeypatch.setattr(ini_module.os, "replace", replace)

    write(ini)

    assert seen_while_writing, "the writer did not replace the file"
    assert seen_while_writing[0] == REALISTIC_INI
    assert expected in ini.read_text(encoding="utf-8")


@WRITERS
def test_writer_keeps_a_symlinked_ini_and_its_mode(tmp_path: Path, write, expected):
    target = tmp_path / "dotfiles" / "syncplay.ini"
    target.parent.mkdir()
    target.write_text(REALISTIC_INI, encoding="utf-8")
    target.chmod(0o644)
    link = tmp_path / "syncplay.ini"
    link.symlink_to(target)

    write(link)

    assert link.is_symlink()
    assert expected in target.read_text(encoding="utf-8")
    assert stat.S_IMODE(target.stat().st_mode) == 0o644


def test_client_setting_ignores_the_same_key_in_other_sections(tmp_path: Path):
    ini = tmp_path / "syncplay.ini"
    ini.write_text("[gui]\nname = keep\n\n[client_settings]\nname = old\n", encoding="utf-8")

    write_client_setting("name", "new", ini)

    assert ini.read_text(encoding="utf-8") == "[gui]\nname = keep\n\n[client_settings]\nname = new\n"

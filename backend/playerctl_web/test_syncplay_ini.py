"""Format-preserving syncplay.ini mediaSearchDirectories write."""

from __future__ import annotations

from pathlib import Path

from playerctl_web.syncplay_ini import (
    format_media_search_directories,
    parse_media_search_directories,
    read_media_directories,
    write_media_directories,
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

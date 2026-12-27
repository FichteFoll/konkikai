"""konkikai's own settings in config.toml, read and written with tomlkit."""

from __future__ import annotations

import os
import re
import stat
import sys
import threading
import tomllib
from pathlib import Path

import pytest
import tomlkit

from konkikai import config
from konkikai.config import (
    APP_SETTINGS_KEYS,
    ConfigError,
    SyncplaySettings,
    config_path,
    download_dir,
    normalize_server,
    parse_server_address,
    read_app_settings,
    read_link_titles,
    read_max_concurrent_downloads,
    read_media_directories,
    read_name_rules,
    read_recent_rooms,
    read_series_titles,
    read_syncplay,
    read_trusted_domains,
    read_watch_settings,
    record_recent_room,
    room_is_set,
    write_app_settings,
    write_link_titles,
    write_media_directories,
    write_name,
    write_name_rules,
    write_recent_rooms,
    write_room,
    write_series_titles,
    write_server,
    write_trusted_domains,
)
from konkikai.syncplay.trusted_domains import DEFAULT_TRUSTED_DOMAINS

COMMENTED_TOML = """\
# konkikai settings, edited by hand.

[syncplay]
# The room to join on start.
room = "lobby"   # keep this comment
name = "Me"

[custom]
# not ours, must survive
answer = 42

[downloads]
unknown_key = "kept"
ftp_host = "ftp.example"
"""


posix_only = pytest.mark.skipif(sys.platform == "win32", reason="XDG paths are not used on Windows")


@pytest.fixture
def toml(tmp_path: Path) -> Path:
    return tmp_path / "config.toml"


@pytest.fixture(autouse=True)
def _no_download_dir_env(monkeypatch):
    monkeypatch.delenv("FTP_DOWNLOAD_DIR", raising=False)


# --- path and defaults ---


def test_config_path_honors_konkikai_config(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("KONKIKAI_CONFIG", str(tmp_path / "elsewhere.toml"))
    assert config_path() == tmp_path / "elsewhere.toml"


@posix_only
def test_config_path_honors_xdg_config_home(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert config_path() == tmp_path / "xdg" / "konkikai" / "config.toml"


@posix_only
def test_config_path_defaults_to_dot_config(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert config_path() == tmp_path / ".config" / "konkikai" / "config.toml"


def test_functions_default_to_config_path(monkeypatch, toml: Path):
    monkeypatch.setenv("KONKIKAI_CONFIG", str(toml))
    write_room("from-env")
    assert 'room = "from-env"' in toml.read_text(encoding="utf-8")
    assert read_syncplay().room == "from-env"


@pytest.mark.usefixtures("home")
def test_defaults_for_a_missing_file(toml: Path):
    assert read_syncplay(toml) == SyncplaySettings("syncplay.pl:8999", "Anonymous", "default")
    assert read_recent_rooms(toml) == []
    assert read_trusted_domains(toml) == {"only_trusted": True, "domains": DEFAULT_TRUSTED_DOMAINS}
    assert read_app_settings(toml) == dict.fromkeys(APP_SETTINGS_KEYS, "")
    watch = read_watch_settings(toml)
    assert (watch.sync, watch.position_percent, watch.played_percent) == (True, None, None)
    assert not toml.exists()


@pytest.mark.usefixtures("home")
def test_defaults_for_missing_tables(toml: Path):
    toml.write_text("[custom]\nanswer = 42\n", encoding="utf-8")
    assert read_syncplay(toml) == SyncplaySettings("syncplay.pl:8999", "Anonymous", "default")
    assert read_trusted_domains(toml)["only_trusted"] is True
    assert read_app_settings(toml) == dict.fromkeys(APP_SETTINGS_KEYS, "")


def test_app_settings_keys_order():
    assert APP_SETTINGS_KEYS == (
        "ftpHost",
        "ftpUser",
        "ftpDownloadDir",
        "searchScript",
        "ftpIndexRoot",
        "maxConcurrentDownloads",
        "downloadSpeedLimit",
        "mpvPath",
        "mpvArgs",
        "anilistSync",
        "anilistPositionPercent",
        "anilistPlayedPercent",
    )


# --- format preservation ---


def test_write_keeps_comments_unknown_tables_and_keys(toml: Path):
    toml.write_text(COMMENTED_TOML, encoding="utf-8")

    write_room("anime", toml)

    assert toml.read_text(encoding="utf-8") == COMMENTED_TOML.replace('"lobby"', '"anime"')


def test_write_inserts_missing_key_and_table(toml: Path):
    toml.write_text(COMMENTED_TOML, encoding="utf-8")

    write_server("example.org", 9000, toml)
    write_app_settings({"anilistSync": "0"}, toml)

    assert (
        toml.read_text(encoding="utf-8")
        == COMMENTED_TOML.replace('name = "Me"\n', 'name = "Me"\nserver = "example.org:9000"\n')
        + "\n[anilist]\nsync = false\n"
    )
    assert read_syncplay(toml).server == "example.org:9000"


@pytest.mark.parametrize(
    "before",
    [
        "[custom]\nanswer = 42",
        "[custom]\nanswer = 42\n",
        "[custom]\nanswer = 42\n\n",
        "# only a comment",
    ],
)
def test_appended_table_follows_one_blank_line(toml: Path, before: str):
    toml.write_text(before, encoding="utf-8")

    write_room("lobby", toml)

    assert (
        toml.read_text(encoding="utf-8") == before.rstrip("\n") + '\n\n[syncplay]\nroom = "lobby"\n'
    )


def test_write_creates_file_and_parent(tmp_path: Path):
    toml = tmp_path / "new" / "dir" / "config.toml"
    write_room("lobby", toml)
    assert toml.read_text(encoding="utf-8") == '[syncplay]\nroom = "lobby"\n'


def test_merge_tables_overwrites_imported_keys_and_keeps_the_rest(toml: Path):
    toml.write_text(
        '# hand-written\n[syncplay]\nname = "old"\nserver = "a:1"\n\n[mpv]\nargs = "--x"\n',
        encoding="utf-8",
    )

    config.merge_tables(
        {"syncplay": {"name": "new", "saved_rooms": ["r"]}, "media": {"directories": ["/m"]}},
        toml,
    )

    text = toml.read_text(encoding="utf-8")
    assert text.startswith("# hand-written\n")
    assert tomlkit.parse(text).unwrap() == {
        "syncplay": {"name": "new", "server": "a:1", "saved_rooms": ["r"]},
        "mpv": {"args": "--x"},
        "media": {"directories": ["/m"]},
    }
    assert text.rstrip().endswith('[media]\ndirectories = ["/m"]')


def test_merge_tables_with_nothing_creates_no_file(toml: Path):
    config.merge_tables({}, toml)

    assert not toml.exists()


# --- syncplay table ---


def test_empty_room_removes_the_key(toml: Path):
    write_room("lobby", toml)
    write_room("  ", toml)
    assert read_syncplay(toml).room == "default"
    assert "room" not in toml.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (None, False),
        ('[syncplay]\nname = "me"\n', False),
        ('[syncplay]\nroom = ""\n', False),
        ('[syncplay]\nroom = "default"\n', True),
        ('[syncplay]\nroom = "r"\n', True),
    ],
    ids=["missing-file", "no-room", "empty-room", "default-room", "room"],
)
def test_room_is_set(toml: Path, text: str | None, expected: bool):
    if text is not None:
        toml.write_text(text, encoding="utf-8")
    assert room_is_set(toml) is expected


LINE_BREAKS = ["a\nb", "a\r\n[syncplay]", "a\rb", "a\u2028b"]


@pytest.mark.parametrize("value", LINE_BREAKS)
def test_room_rejects_line_breaks(toml: Path, value: str):
    write_room("lobby", toml)
    before = toml.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        write_room(value, toml)
    assert toml.read_text(encoding="utf-8") == before


def test_write_name_round_trip(toml: Path):
    assert write_name("Alice", toml) == "Alice"
    assert read_syncplay(toml).name == "Alice"
    assert write_name("  ", toml) == config.DEFAULT_NAME
    assert read_syncplay(toml).name == config.DEFAULT_NAME


@pytest.mark.parametrize("value", LINE_BREAKS)
def test_name_rejects_line_breaks(toml: Path, value: str):
    write_name("Bob", toml)
    before = toml.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        write_name(value, toml)
    assert toml.read_text(encoding="utf-8") == before


def test_trusted_domains_defaults_and_round_trip(toml: Path):
    assert read_trusted_domains(toml) == {
        "only_trusted": True,
        "domains": ["youtube.com", "youtu.be"],
    }

    result = write_trusted_domains(False, [" example.com ", "", "*.example.org/videos"], toml)

    assert result == {"only_trusted": False, "domains": ["example.com", "*.example.org/videos"]}
    assert read_trusted_domains(toml) == result
    text = toml.read_text(encoding="utf-8")
    assert "only_switch_to_trusted_domains = false" in text
    assert 'trusted_domains = ["example.com", "*.example.org/videos"]' in text


def test_trusted_domains_default_list_is_not_shared(toml: Path):
    read_trusted_domains(toml)["domains"].append("evil.example")
    assert (
        read_trusted_domains(toml)["domains"]
        == DEFAULT_TRUSTED_DOMAINS
        == ["youtube.com", "youtu.be"]
    )


def test_parse_server_address_accepts_host_and_port():
    assert parse_server_address(" h:8999 ") == ("h", 8999)


@pytest.mark.parametrize("raw", ["h", ":1", "h:0", "h:70000", "h:x", "h:1\nx"])
def test_parse_server_address_rejects(raw: str):
    with pytest.raises(ValueError):
        parse_server_address(raw)


# --- recent rooms ---


def _syncplay_table(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))["syncplay"]


def test_normalize_server_lowercases_the_host():
    assert normalize_server(" Syncplay.PL:8999 ") == "syncplay.pl:8999"


@pytest.mark.parametrize("raw", ["syncplay.pl", "h:0", "h:1\nx"])
def test_normalize_server_rejects(raw: str):
    with pytest.raises(ValueError):
        normalize_server(raw)


def test_recent_rooms_round_trip(toml: Path):
    write_recent_rooms(
        [
            {"server": "Syncplay.PL:8999", "room": " Anime "},
            {"server": "syncplay.pl:8999", "room": "anime"},
            {"server": "syncplay.pl:8999", "room": "Anime"},
            {"server": "other.example:1", "room": "Anime"},
        ],
        toml,
    )

    expected = [
        {"server": "syncplay.pl:8999", "room": "Anime"},
        {"server": "syncplay.pl:8999", "room": "anime"},
        {"server": "other.example:1", "room": "Anime"},
    ]
    assert read_recent_rooms(toml) == expected
    assert _syncplay_table(toml) == {"recent_rooms": expected}


def test_write_recent_rooms_removes_the_legacy_lists_and_keeps_the_rest(toml: Path):
    toml.write_text(
        COMMENTED_TOML.replace(
            'name = "Me"\n', 'name = "Me"\nsaved_servers = ["a:1"]\nsaved_rooms = ["x"]\n'
        ),
        encoding="utf-8",
    )

    write_recent_rooms([{"server": "a:1", "room": "x"}], toml)

    text = toml.read_text(encoding="utf-8")
    assert "# The room to join on start." in text
    assert "# keep this comment" in text
    assert "# not ours, must survive" in text
    assert tomllib.loads(text) == {
        "syncplay": {
            "room": "lobby",
            "name": "Me",
            "recent_rooms": [{"server": "a:1", "room": "x"}],
        },
        "custom": {"answer": 42},
        "downloads": {"unknown_key": "kept", "ftp_host": "ftp.example"},
    }


def test_empty_recent_rooms_are_written_and_win_over_the_legacy_keys(toml: Path):
    toml.write_text(
        '[syncplay]\nserver = "a:1"\nroom = "cur"\nsaved_rooms = ["x"]\n', encoding="utf-8"
    )

    write_recent_rooms([], toml)

    assert _syncplay_table(toml) == {"server": "a:1", "room": "cur", "recent_rooms": []}
    assert read_recent_rooms(toml) == []


@pytest.mark.parametrize(
    "pair",
    [
        {"server": "a:1", "room": "a\nb"},
        {"server": "a:1", "room": "a\u2028b"},
        {"server": "nope", "room": "r"},
        {"server": "a:1", "room": "  "},
        {"server": "a:1"},
        {"server": 1, "room": "r"},
    ],
)
def test_write_recent_rooms_rejects_invalid_entries(toml: Path, pair):
    write_recent_rooms([{"server": "a:1", "room": "kept"}], toml)
    before = toml.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match=r"syncplay\.recent_rooms"):
        write_recent_rooms([{"server": "b:2", "room": "new"}, pair], toml)

    assert toml.read_text(encoding="utf-8") == before


def test_record_recent_room_adds_a_new_pair_on_top(toml: Path):
    write_recent_rooms([{"server": "a:1", "room": "old"}], toml)

    record_recent_room("A:1", "new", toml)

    assert read_recent_rooms(toml) == [
        {"server": "a:1", "room": "new"},
        {"server": "a:1", "room": "old"},
    ]


def test_record_recent_room_moves_an_existing_pair_to_the_top(toml: Path):
    write_recent_rooms(
        [
            {"server": "a:1", "room": "x"},
            {"server": "a:1", "room": "y"},
            {"server": "b:2", "room": "z"},
        ],
        toml,
    )

    record_recent_room("b:2", "z", toml)

    assert read_recent_rooms(toml) == [
        {"server": "b:2", "room": "z"},
        {"server": "a:1", "room": "x"},
        {"server": "a:1", "room": "y"},
    ]


def test_record_recent_room_never_caps_the_list(toml: Path):
    write_recent_rooms([{"server": "a:1", "room": f"r{i}"} for i in range(50)], toml)

    record_recent_room("a:1", "new", toml)

    rooms = read_recent_rooms(toml)
    assert len(rooms) == 51
    assert rooms[0] == {"server": "a:1", "room": "new"}


def test_record_recent_room_ignores_an_empty_room(toml: Path):
    record_recent_room("a:1", "  ", toml)
    assert not toml.exists()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            '[syncplay]\nserver = "a:1"\nroom = "cur"\n'
            'saved_servers = ["a:1"]\nsaved_rooms = ["x", "cur", "y"]\n',
            [("a:1", "cur"), ("a:1", "x"), ("a:1", "y")],
            id="one-server",
        ),
        pytest.param(
            '[syncplay]\nroom = "cur"\nsaved_servers = ["syncplay.pl:8999"]\nsaved_rooms = ["x"]\n',
            [("syncplay.pl:8999", "cur"), ("syncplay.pl:8999", "x")],
            id="default-server",
        ),
        pytest.param(
            '[syncplay]\nserver = "syncplay.PL:8999"\nroom = "cur"\n'
            'saved_servers = ["syncplay.pl:8999"]\nsaved_rooms = ["x"]\n',
            [("syncplay.pl:8999", "cur"), ("syncplay.pl:8999", "x")],
            id="case-insensitive-host",
        ),
        pytest.param(
            '[syncplay]\nserver = "a:1"\nroom = "cur"\n'
            'saved_servers = ["a:1", "b:2"]\nsaved_rooms = ["x"]\n',
            [("a:1", "cur")],
            id="two-servers",
        ),
        pytest.param(
            '[syncplay]\nserver = "a:1"\nsaved_servers = ["b:2"]\nsaved_rooms = ["x"]\n',
            [],
            id="two-servers-no-room",
        ),
        pytest.param(
            '[syncplay]\nserver = "a:1"\nsaved_rooms = ["x"]\n',
            [("a:1", "x")],
            id="no-room",
        ),
        pytest.param(
            '[syncplay]\nserver = "nope"\nroom = "cur"\n'
            'saved_servers = ["a.example:1"]\nsaved_rooms = ["x"]\n',
            [("a.example:1", "cur"), ("a.example:1", "x")],
            id="invalid-server",
        ),
    ],
)
def test_recent_rooms_are_derived_from_the_legacy_keys(toml: Path, text: str, expected):
    toml.write_text(text, encoding="utf-8")

    assert read_recent_rooms(toml) == [{"server": s, "room": r} for s, r in expected]
    assert toml.read_text(encoding="utf-8") == text


def test_recent_rooms_ignore_extra_keys_and_skip_invalid_entries(toml: Path):
    toml.write_text(
        "[syncplay]\nrecent_rooms = [\n"
        '  { server = "a:1", room = "r", name = "x" },\n'
        '  { server = "nope", room = "r" },\n'
        '  { server = "a:1", room = " " },\n'
        '  { server = "A:1", room = " r " },\n'
        "]\n",
        encoding="utf-8",
    )

    assert read_recent_rooms(toml) == [{"server": "a:1", "room": "r"}]


@pytest.mark.parametrize(
    "value",
    ['"a:1/r"', '[{ server = "a:1" }]', '[{ server = "a:1", room = 1 }]'],
)
def test_malformed_recent_rooms_raise_config_error(toml: Path, value: str):
    toml.write_text(f"[syncplay]\nrecent_rooms = {value}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"syncplay\.recent_rooms") as excinfo:
        read_recent_rooms(toml)
    assert str(toml) in str(excinfo.value)


# --- download and media directories ---


def test_download_dir_from_env(monkeypatch, toml: Path, tmp_path: Path):
    toml.write_text('[downloads]\ndownload_dir = "/from/config"\n', encoding="utf-8")
    monkeypatch.setenv("FTP_DOWNLOAD_DIR", str(tmp_path / "env"))
    assert download_dir(toml) == (tmp_path / "env").resolve()


def test_download_dir_from_config(monkeypatch, toml: Path, home: Path):
    monkeypatch.setenv("FTP_DOWNLOAD_DIR", "")
    toml.write_text('[downloads]\ndownload_dir = "~/Anime"\n', encoding="utf-8")
    assert download_dir(toml) == (home / "Anime").resolve()


def test_download_dir_default(toml: Path, home: Path):
    assert download_dir(toml) == (home / "Downloads" / "konkikai").resolve()


def test_media_directories_default_to_the_download_dir(toml: Path, home: Path):
    assert read_media_directories(toml) == [str((home / "Downloads" / "konkikai").resolve())]


def test_media_directories_follow_the_configured_download_dir(toml: Path, tmp_path: Path):
    write_app_settings({"ftpDownloadDir": str(tmp_path / "dl")}, toml)
    assert read_media_directories(toml) == [str((tmp_path / "dl").resolve())]


def test_media_directories_explicit_list(toml: Path):
    result = write_media_directories([" /a ", "", "/b"], toml)
    assert result == {"ok": True, "path": str(toml), "directories": ["/a", "/b"]}
    assert read_media_directories(toml) == ["/a", "/b"]


def test_media_directories_explicit_empty_list(toml: Path):
    write_media_directories([], toml)
    assert "directories = []" in toml.read_text(encoding="utf-8")
    assert read_media_directories(toml) == []


def test_name_rules_default_to_empty(toml: Path):
    assert read_name_rules(toml) == []


def test_name_rules_store_the_cleaned_list_under_media(toml: Path):
    rule = r"s/^(Example Show) (\d+) - .*?(v\d+)?\.mkv$/$1 - $2$3.mkv/"
    assert write_name_rules([f" {rule} ", "", "s/a/b/"], toml) == [rule, "s/a/b/"]
    assert tomlkit.parse(toml.read_text(encoding="utf-8"))["media"]["name_rules"] == [
        rule,
        "s/a/b/",
    ]
    assert read_name_rules(toml) == [rule, "s/a/b/"]


def test_empty_name_rules_remove_the_key(toml: Path):
    write_media_directories(["/m"], toml)
    write_name_rules(["s/a/b/"], toml)
    assert write_name_rules([" "], toml) == []
    assert tomlkit.parse(toml.read_text(encoding="utf-8"))["media"] == {"directories": ["/m"]}


def test_empty_name_rules_create_no_table(toml: Path):
    write_name_rules([], toml)
    assert not toml.exists()


def test_series_titles_default_to_empty(toml: Path):
    assert read_series_titles(toml) == []


def test_series_titles_store_the_cleaned_list_without_duplicates_under_media(toml: Path):
    stored = write_series_titles([" Beyblade X ", "", "beyblade x", "Mob Psycho 100"], toml)

    assert stored == ["Beyblade X", "Mob Psycho 100"]
    assert tomlkit.parse(toml.read_text(encoding="utf-8"))["media"]["series_titles"] == [
        "Beyblade X",
        "Mob Psycho 100",
    ]
    assert read_series_titles(toml) == ["Beyblade X", "Mob Psycho 100"]


def test_empty_series_titles_remove_the_key(toml: Path):
    write_media_directories(["/m"], toml)
    write_series_titles(["Beyblade X"], toml)
    assert write_series_titles([" "], toml) == []
    assert tomlkit.parse(toml.read_text(encoding="utf-8"))["media"] == {"directories": ["/m"]}


def test_link_titles_defaults(toml: Path):
    assert read_link_titles(toml) == {
        "enabled": True,
        "hosts": [
            "youtube.com",
            "youtube-nocookie.com",
            "youtu.be",
            "vimeo.com",
            "x.com",
            "twitter.com",
            "reddit.com",
            "redd.it",
        ],
    }


def test_link_titles_round_trip_under_media(toml: Path):
    write_link_titles(enabled=False, hosts=["example.org"], path=toml)

    assert read_link_titles(toml) == {"enabled": False, "hosts": ["example.org"]}
    assert tomlkit.parse(toml.read_text(encoding="utf-8"))["media"] == {
        "resolve_link_titles": False,
        "link_title_hosts": ["example.org"],
    }


def test_an_empty_link_title_host_list_is_kept(toml: Path):
    write_link_titles(hosts=[], path=toml)

    assert tomlkit.parse(toml.read_text(encoding="utf-8"))["media"] == {"link_title_hosts": []}
    assert read_link_titles(toml)["hosts"] == []


@pytest.mark.parametrize(
    ("changes", "stored"),
    [
        ({"enabled": False}, {"resolve_link_titles": False}),
        ({"hosts": ["example.org"]}, {"link_title_hosts": ["example.org"]}),
    ],
)
def test_writing_one_link_title_key_leaves_the_other_unset(toml: Path, changes, stored):
    write_link_titles(**changes, path=toml)

    assert tomllib.loads(toml.read_text(encoding="utf-8")) == {"media": stored}


# --- app settings ---


@pytest.mark.parametrize(
    ("raw", "stored"),
    [
        ("1", True),
        ("0", False),
        ("TRUE", True),
        ("false", False),
        ("On", True),
        ("off", False),
        ("yes", True),
        ("NO", False),
    ],
)
def test_anilist_sync_spellings(toml: Path, raw: str, stored: bool):
    result = write_app_settings({"anilistSync": raw}, toml)
    assert result["anilistSync"] == ("1" if stored else "0")
    assert tomlkit.parse(toml.read_text(encoding="utf-8"))["anilist"]["sync"] is stored
    assert read_watch_settings(toml).sync is stored


def test_app_settings_mapping(toml: Path):
    result = write_app_settings(
        {
            "ftpHost": " ftp.example ",
            "ftpDownloadDir": "/dl",
            "searchScript": "/bin/search",
            "maxConcurrentDownloads": " 3 ",
            "downloadSpeedLimit": "500k",
            "anilistSync": "1",
            "anilistPositionPercent": "80",
            "anilistPlayedPercent": "33.5",
            "unknownKey": "ignored",
        },
        toml,
    )

    assert result == {
        "ftpHost": "ftp.example",
        "ftpUser": "",
        "ftpDownloadDir": "/dl",
        "searchScript": "/bin/search",
        "ftpIndexRoot": "",
        "maxConcurrentDownloads": "3",
        "downloadSpeedLimit": "500K",
        "mpvPath": "",
        "mpvArgs": "",
        "anilistSync": "1",
        "anilistPositionPercent": "80",
        "anilistPlayedPercent": "33.5",
    }
    assert tomlkit.parse(toml.read_text(encoding="utf-8")).unwrap() == {
        "downloads": {
            "ftp_host": "ftp.example",
            "download_dir": "/dl",
            "search_script": "/bin/search",
            "max_concurrent": 3,
            "speed_limit": "500K",
        },
        "anilist": {"sync": True, "position_percent": 80.0, "played_percent": 33.5},
    }
    watch = read_watch_settings(toml)
    assert (watch.sync, watch.position_percent, watch.played_percent) == (True, 80.0, 33.5)


def test_empty_app_setting_removes_the_key(toml: Path):
    toml.write_text(COMMENTED_TOML + "\n[anilist]\nplayed_percent = 40\n", encoding="utf-8")

    result = write_app_settings({"ftpHost": "", "anilistPlayedPercent": " "}, toml)

    assert result["ftpHost"] == result["anilistPlayedPercent"] == ""
    assert toml.read_text(encoding="utf-8") == (
        COMMENTED_TOML.replace('ftp_host = "ftp.example"\n', "") + "\n[anilist]\n"
    )


def test_removing_absent_keys_creates_no_file(toml: Path):
    result = write_app_settings(dict.fromkeys(APP_SETTINGS_KEYS, ""), toml)
    write_room("", toml)

    assert result == dict.fromkeys(APP_SETTINGS_KEYS, "")
    assert not toml.exists()


def test_removing_absent_keys_leaves_the_file_unchanged(toml: Path):
    toml.write_text(COMMENTED_TOML, encoding="utf-8")

    write_app_settings(dict.fromkeys(APP_SETTINGS_KEYS, "") | {"ftpHost": "ftp.example"}, toml)

    assert toml.read_text(encoding="utf-8") == COMMENTED_TOML


@pytest.mark.parametrize(
    "updates",
    [
        {"anilistPositionPercent": "0"},
        {"anilistPositionPercent": "100.5"},
        {"anilistPlayedPercent": "-1"},
        {"anilistPlayedPercent": "abc"},
        {"anilistPlayedPercent": "nan"},
        {"anilistSync": "maybe"},
        {"maxConcurrentDownloads": "0"},
        {"maxConcurrentDownloads": "11"},
        {"maxConcurrentDownloads": "1.5"},
        {"maxConcurrentDownloads": "two"},
        {"downloadSpeedLimit": "0"},
        {"downloadSpeedLimit": "1.5M"},
        {"downloadSpeedLimit": "5 M"},
        {"downloadSpeedLimit": "5MB"},
        {"ftpHost": "ok", "anilistSync": "2"},
    ],
)
def test_invalid_app_settings_raise_and_leave_the_file(toml: Path, updates):
    write_app_settings({"anilistPositionPercent": "50"}, toml)
    before = toml.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        write_app_settings(updates, toml)
    assert toml.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("value", LINE_BREAKS)
def test_app_settings_reject_line_breaks(toml: Path, value: str):
    write_app_settings({"searchScript": "/bin/search"}, toml)
    before = toml.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        write_app_settings({"searchScript": value}, toml)
    assert toml.read_text(encoding="utf-8") == before


def test_integer_percent_reads_as_a_number(toml: Path):
    toml.write_text("[anilist]\nposition_percent = 80\nplayed_percent = 12.5\n", encoding="utf-8")
    assert read_app_settings(toml)["anilistPositionPercent"] == "80"
    assert read_app_settings(toml)["anilistPlayedPercent"] == "12.5"
    watch = read_watch_settings(toml)
    assert watch.position_percent == 80.0
    assert isinstance(watch.position_percent, float)


def test_boolean_percent_is_rejected(toml: Path):
    toml.write_text("[anilist]\nposition_percent = true\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"anilist\.position_percent"):
        read_watch_settings(toml)
    with pytest.raises(ConfigError, match=r"anilist\.position_percent"):
        read_app_settings(toml)


@pytest.mark.parametrize(
    ("text", "key", "read"),
    [
        ('[anilist]\nsync = "yes"\n', "anilist.sync", read_watch_settings),
        ("[syncplay]\nroom = 1\n", "syncplay.room", read_syncplay),
        ('[syncplay]\nrecent_rooms = ["x"]\n', "syncplay.recent_rooms", read_recent_rooms),
        ('[media]\ndirectories = "/a"\n', "media.directories", read_media_directories),
        ('[media]\nname_rules = "s/a/b/"\n', "media.name_rules", read_name_rules),
        ("syncplay = 1\n", "syncplay", read_syncplay),
    ],
)
def test_wrong_types_raise_config_error(toml: Path, text: str, key: str, read):
    toml.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match=key) as excinfo:
        read(toml)
    assert str(toml) in str(excinfo.value)


def test_invalid_toml_raises_and_is_not_overwritten(toml: Path):
    broken = '[syncplay\nroom = "x"\n'
    toml.write_text(broken, encoding="utf-8")

    with pytest.raises(ConfigError, match=re.escape(str(toml))):
        read_syncplay(toml)
    with pytest.raises(ConfigError):
        write_room("lobby", toml)

    assert toml.read_text(encoding="utf-8") == broken


# --- concurrency and file handling ---


WRITERS = pytest.mark.parametrize(
    ("write", "expected"),
    [
        (lambda path: write_media_directories(["/m"], path), "/m"),
        (lambda path: write_room("lock-room", path), "lock-room"),
        (lambda path: write_server("lock.example", 8999, path), "lock.example"),
        (lambda path: write_trusted_domains(True, ["lock.example"], path), "lock.example"),
        (lambda path: write_app_settings({"ftpHost": "lock-host"}, path), "lock-host"),
        (
            lambda path: write_recent_rooms(
                [{"server": "s.example:8999", "room": "lock-room"}], path
            ),
            "lock-room",
        ),
    ],
    ids=["media", "room", "server", "trusted", "app", "recent"],
)


@WRITERS
def test_writer_waits_for_the_lock(toml: Path, write, expected):
    done = threading.Event()

    def run():
        write(toml)
        done.set()

    worker = threading.Thread(target=run)
    config._LOCK.acquire()
    try:
        worker.start()
        assert not done.wait(0.2), "writer finished without waiting for the lock"
    finally:
        config._LOCK.release()
    assert done.wait(2)
    worker.join()
    assert expected in toml.read_text(encoding="utf-8")


@WRITERS
def test_reader_sees_the_old_file_until_the_write_is_complete(
    toml: Path, monkeypatch, write, expected
):
    toml.write_text(COMMENTED_TOML, encoding="utf-8")
    seen_while_writing: list[str] = []
    real_replace = os.replace

    def replace(src, dst):
        seen_while_writing.append(toml.read_text(encoding="utf-8"))
        real_replace(src, dst)

    monkeypatch.setattr(config.os, "replace", replace)

    write(toml)

    assert seen_while_writing, "the writer did not replace the file"
    assert seen_while_writing[0] == COMMENTED_TOML
    assert expected in toml.read_text(encoding="utf-8")


@WRITERS
def test_writer_keeps_a_symlinked_file_and_its_mode(tmp_path: Path, write, expected):
    target = tmp_path / "dotfiles" / "config.toml"
    target.parent.mkdir()
    target.write_text(COMMENTED_TOML, encoding="utf-8")
    target.chmod(0o600)
    # Windows keeps only the read-only bit of it.
    mode = stat.S_IMODE(target.stat().st_mode)
    link = tmp_path / "config.toml"
    link.symlink_to(target)

    write(link)

    assert link.is_symlink()
    assert expected in target.read_text(encoding="utf-8")
    assert stat.S_IMODE(target.stat().st_mode) == mode


# --- parse cache ---


def _rewrite_in_place(path: Path, text: str) -> None:
    """Rewrite `path` without replacing it, as an editor saving in place does.

    Filesystems with coarse timestamps can give two quick writes the same mtime;
    the second second keeps the test about the cache key, not about the clock.
    """
    before = path.stat()
    path.write_text(text, encoding="utf-8")
    after = path.stat()
    if (after.st_ino, after.st_mtime_ns, after.st_size) == (
        before.st_ino,
        before.st_mtime_ns,
        before.st_size,
    ):
        os.utime(path, ns=(after.st_atime_ns, after.st_mtime_ns + 1_000_000_000))


@pytest.fixture
def parses(monkeypatch) -> list[str]:
    calls: list[str] = []
    real_parse = tomlkit.parse

    def counting_parse(text):
        calls.append(text)
        return real_parse(text)

    monkeypatch.setattr(config.tomlkit, "parse", counting_parse)
    return calls


def test_unchanged_file_is_parsed_once(toml: Path, parses: list[str]):
    toml.write_text(COMMENTED_TOML, encoding="utf-8")

    for _ in range(3):
        assert read_app_settings(toml)["ftpHost"] == "ftp.example"

    assert len(parses) == 1


def test_own_write_is_seen_by_the_next_read(toml: Path, parses: list[str]):
    toml.write_text(COMMENTED_TOML, encoding="utf-8")
    assert read_app_settings(toml)["ftpHost"] == "ftp.example"

    write_app_settings({"ftpHost": "other.example"}, toml)

    assert read_app_settings(toml)["ftpHost"] == "other.example"
    assert read_app_settings(toml)["ftpHost"] == "other.example"


@pytest.mark.parametrize(
    "new_host", ["ftp.changed", "ftp.EXAMPLE"], ids=["other-size", "same-size"]
)
def test_external_rewrite_is_seen_by_the_next_read(toml: Path, parses: list[str], new_host: str):
    toml.write_text(COMMENTED_TOML, encoding="utf-8")
    assert read_app_settings(toml)["ftpHost"] == "ftp.example"

    _rewrite_in_place(toml, COMMENTED_TOML.replace("ftp.example", new_host))

    assert read_app_settings(toml)["ftpHost"] == new_host
    assert len(parses) == 2


def test_returned_data_is_a_private_copy(toml: Path, parses: list[str]):
    write_media_directories(["/a", "/b"], toml)

    read_media_directories(toml).append("/c")

    assert read_media_directories(toml) == ["/a", "/b"]
    assert len(parses) == 1  # the written file, once; the write started from no file


def test_invalid_toml_raises_on_every_read(toml: Path, parses: list[str]):
    toml.write_text('[syncplay\nroom = "x"\n', encoding="utf-8")

    for _ in range(2):
        with pytest.raises(ConfigError):
            read_syncplay(toml)


def test_max_concurrent_downloads_default_and_value(toml: Path):
    assert read_max_concurrent_downloads(toml) == 2
    write_app_settings({"maxConcurrentDownloads": "4"}, toml)
    assert read_max_concurrent_downloads(toml) == 4


@pytest.mark.parametrize(
    "raw", ["max_concurrent = 2.0", 'max_concurrent = "2"', "max_concurrent = true"]
)
def test_max_concurrent_downloads_must_be_an_integer(toml: Path, raw: str):
    toml.write_text(f"[downloads]\n{raw}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="an integer"):
        read_max_concurrent_downloads(toml)

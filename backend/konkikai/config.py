"""
konkikai's own settings in `config.toml`.

The file lives at `$KONKIKAI_CONFIG`, else `$XDG_CONFIG_HOME/konkikai/config.toml`.
It is read and written with tomlkit, so that the user's comments, key order
and formatting survive saves from the UI.
A missing file, table or key means the default; defaults are never written.

Every write is one read-modify-write cycle under `_LOCK` that edits the parsed
document in place and renames a complete temporary file over the target,
so readers never see a partially written file and need no lock.
"""

from __future__ import annotations

import contextlib
import copy
import os
import re
import stat
import tempfile
import threading
from collections.abc import Callable, Iterable, Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.exceptions import TOMLKitError

from konkikai import paths
from konkikai.syncplay.trusted_domains import DEFAULT_TRUSTED_DOMAINS

DEFAULT_SYNCPLAY_PORT = "8999"
DEFAULT_SERVER = f"syncplay.pl:{DEFAULT_SYNCPLAY_PORT}"
DEFAULT_NAME = "Anonymous"
DEFAULT_ROOM = "default"
DEFAULT_DOWNLOAD_DIR = "~/Downloads/konkikai"
DEFAULT_MAX_CONCURRENT_DOWNLOADS = 2
DEFAULT_LINK_TITLE_HOSTS: tuple[str, ...] = (
    "youtube.com",
    "youtube-nocookie.com",
    "youtu.be",
    "vimeo.com",
    "x.com",
    "twitter.com",
    "reddit.com",
    "redd.it",
)
_RECENT_ROOMS = "syncplay.recent_rooms"

# The JSON keys of `/api/settings` and where they live in the file.
_APP_SETTINGS = {
    "ftpHost": ("downloads", "ftp_host"),
    "ftpUser": ("downloads", "ftp_user"),
    "ftpDownloadDir": ("downloads", "download_dir"),
    "searchScript": ("downloads", "search_script"),
    "ftpIndexRoot": ("downloads", "index_root"),
    "maxConcurrentDownloads": ("downloads", "max_concurrent"),
    "downloadSpeedLimit": ("downloads", "speed_limit"),
    "mpvPath": ("mpv", "path"),
    "mpvArgs": ("mpv", "args"),
    "anilistSync": ("anilist", "sync"),
    "anilistPositionPercent": ("anilist", "position_percent"),
    "anilistPlayedPercent": ("anilist", "played_percent"),
}
APP_SETTINGS_KEYS = tuple(_APP_SETTINGS)
_PERCENT_KEYS = ("anilistPositionPercent", "anilistPlayedPercent")
# Inclusive ranges of the integer keys.
_INTEGER_RANGES = {"maxConcurrentDownloads": (1, 10)}
# curl's `--limit-rate`: bytes per second with an optional K, M or G suffix (powers of 1024).
_SPEED_LIMIT = re.compile(r"[1-9]\d*[KMG]?", re.IGNORECASE)
_BOOL_SPELLINGS = {
    "1": True,
    "true": True,
    "on": True,
    "yes": True,
    "0": False,
    "false": False,
    "off": False,
    "no": False,
}

# Serializes this process's read-modify-write cycles of the file,
# so that concurrent saves from the UI do not drop each other's change.
_LOCK = threading.RLock()

# The unwrapped data per resolved path, with the `(st_ino, st_mtime_ns, st_size)`
# of the file it was parsed from (`None` for a missing file).
# Writes rename a new file over the target, which changes the inode,
# so konkikai's own writes always miss the cache.
# In-place edits by other programs miss it through the mtime or size,
# except for a same-size edit within one filesystem timestamp tick of a previous
# parse, which is not seen until the file changes again.
_PARSED: dict[Path, tuple[tuple[int, int, int] | None, dict[str, Any]]] = {}


class ConfigError(ValueError):
    """The config file exists but is not valid TOML, or a value has the wrong type."""


@dataclass(frozen=True)
class SyncplaySettings:
    server: str = DEFAULT_SERVER
    name: str = DEFAULT_NAME
    room: str = DEFAULT_ROOM


@dataclass(frozen=True)
class WatchConfig:
    """The `[anilist]` values; `None` for an unset percent.

    The percents are not checked against their range here,
    so that the AniList tracker applies its own defaults and bounds.
    """

    sync: bool
    position_percent: float | None
    played_percent: float | None


def config_path() -> Path:
    env = (os.environ.get("KONKIKAI_CONFIG") or "").strip()
    if env:
        return Path(env).expanduser()
    return paths.config_dir() / "config.toml"


def require_single_line(key: str, value: str) -> None:
    """Reject values with line breaks.

    Checks every boundary `str.splitlines` knows, not only CR and LF.
    """
    if len(value.splitlines()) > 1:
        raise ValueError(f"{key} must not contain line breaks")


def parse_server_address(raw: str) -> tuple[str, int]:
    """Split `host:port`; IPv4 or names only, as the Syncplay client connects with `AF_INET`."""
    raw = (raw or "").strip()
    require_single_line("server", raw)
    host, sep, port_text = raw.rpartition(":")
    host = host.strip()
    try:
        port = int(port_text)
    except ValueError:
        port = 0
    if not sep or not host or not 1 <= port <= 65535:
        raise ValueError("server must be host:port")
    return host, port


# --- file handling ---


def _load(path: Path) -> tomlkit.TOMLDocument:
    """The parsed file, or an empty document when there is no file."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return tomlkit.document()
    try:
        return tomlkit.parse(text)
    except (TOMLKitError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: not valid TOML: {exc}") from exc


def _file_key(path: Path) -> tuple[int, int, int] | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _parsed(path: Path) -> dict[str, Any]:
    """A private copy of the file's unwrapped data, parsed once per change of the file.

    The file is stat'ed before it is read, so that data read after a concurrent
    replace is stored under the older key and parsed again on the next read.
    Invalid TOML raises on every read, as failures are not cached.
    """
    resolved = path.resolve()
    key = _file_key(resolved)
    cached = _PARSED.get(resolved)
    if cached is None or cached[0] != key:
        cached = (key, _load(path).unwrap())
        _PARSED[resolved] = cached
    return copy.deepcopy(cached[1])


def _replace_file(path: Path, text: str) -> None:
    """Write `text` to a temporary file next to `path` and rename it over `path`.

    The rename is atomic, so a reader sees either the old or the new file.
    A symlinked file (e.g. kept in a dotfiles repository) is written through
    rather than replaced by a regular file, and the file keeps its mode.
    """
    target = path.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            if target.exists():
                os.fchmod(f.fileno(), stat.S_IMODE(target.stat().st_mode))
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        Path(tmp).replace(target)
    except BaseException:
        with contextlib.suppress(OSError):
            Path(tmp).unlink()
        raise


def _edit(path: Path | None, change: Callable[[tomlkit.TOMLDocument, Path], None]) -> None:
    """Apply `change` to the parsed file and write it back, all under `_LOCK`.

    A `change` that raises or changes nothing leaves the file untouched.
    """
    path = path or config_path()
    with _LOCK:
        doc = _load(path)
        before = doc.as_string()
        change(doc, path)
        after = doc.as_string()
        if after != before:
            _replace_file(path, after)
            _PARSED.pop(path.resolve(), None)


def _existing_table(doc: tomlkit.TOMLDocument, path: Path, name: str) -> MutableMapping | None:
    if name not in doc:
        return None
    table = doc[name]
    if not isinstance(table, MutableMapping):
        raise ConfigError(f"{path}: {name} must be a table")
    return table


def _append_table(doc: tomlkit.TOMLDocument, name: str) -> MutableMapping:
    """Append an empty table `name`, separated from earlier content by one blank line.

    tomlkit adds the blank line only when the document already ends with a line break,
    so the header's indent tops up the line breaks the document ends with.
    """
    before = doc.as_string()
    table = tomlkit.table()
    doc.add(name, table)
    if before.strip():
        breaks = before[len(before.rstrip("\r\n")) :].count("\n")
        table.trivia.indent = "\n" * max(0, 2 - breaks)
    return table


def _table_for_write(doc: tomlkit.TOMLDocument, path: Path, name: str) -> MutableMapping:
    """The table `name`, appended at the end of the document when missing."""
    table = _existing_table(doc, path, name)
    return _append_table(doc, name) if table is None else table


def _set(doc: tomlkit.TOMLDocument, path: Path, table: str, key: str, value: Any) -> None:
    """Set `table.key`; `None` or `""` removes the key without creating its table."""
    if isinstance(value, str):
        require_single_line(f"{table}.{key}", value)
    # `value` may be `0` or `False`, which `not value` would also match.
    if value is None or value == "":  # ruff: ignore[compare-to-empty-string]
        existing = _existing_table(doc, path, table)
        if existing is not None:
            existing.pop(key, None)
        return
    _table_for_write(doc, path, table)[key] = value


def merge_tables(tables: Mapping[str, Mapping[str, Any]], path: Path | None = None) -> None:
    """Set every `table.key` of `tables` in one write, keeping all other keys and comments."""

    def change(doc: tomlkit.TOMLDocument, p: Path) -> None:
        for table, values in tables.items():
            for key, value in values.items():
                _set(doc, p, table, key, value)

    _edit(path, change)


# --- typed reads ---


class _Values:
    """Plain values of one parsed file, with type checks that name file and key."""

    def __init__(self, path: Path | None) -> None:
        self.path = path or config_path()
        self.data = _parsed(self.path)

    def _raw(self, table: str, key: str) -> Any:
        section = self.data.get(table)
        if section is None:
            return None
        if not isinstance(section, dict):
            raise ConfigError(f"{self.path}: {table} must be a table")
        return section.get(key)

    def _wrong(self, table: str, key: str, kind: str) -> ConfigError:
        return ConfigError(f"{self.path}: {table}.{key} must be {kind}")

    def string(self, table: str, key: str) -> str | None:
        value = self._raw(table, key)
        if value is not None and not isinstance(value, str):
            raise self._wrong(table, key, "a string")
        return value

    def boolean(self, table: str, key: str) -> bool | None:
        value = self._raw(table, key)
        if value is not None and not isinstance(value, bool):
            raise self._wrong(table, key, "a boolean")
        return value

    def number(self, table: str, key: str) -> float | None:
        value = self._raw(table, key)
        if value is None:
            return None
        # `bool` is an `int` subclass, and tomlkit reads `80` as an integer.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise self._wrong(table, key, "a number")
        return float(value)

    def integer(self, table: str, key: str) -> int | None:
        value = self._raw(table, key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
            raise self._wrong(table, key, "an integer")
        return value

    def strings(self, table: str, key: str) -> list[str] | None:
        value = self._raw(table, key)
        if value is None:
            return None
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise self._wrong(table, key, "a list of strings")
        return value

    def tables(self, table: str, key: str, fields: tuple[str, ...]) -> list[dict[str, str]] | None:
        """A list of tables with the string `fields`; their other keys are dropped."""
        value = self._raw(table, key)
        if value is None:
            return None
        if not isinstance(value, list) or not all(
            isinstance(entry, dict) and all(isinstance(entry.get(f), str) for f in fields)
            for entry in value
        ):
            raise self._wrong(table, key, f"a list of tables with string {' and '.join(fields)}")
        return [{f: entry[f] for f in fields} for entry in value]


def _clean(items: list[str], key: str) -> list[str]:
    cleaned = [str(item).strip() for item in items if str(item).strip()]
    for item in cleaned:
        require_single_line(key, item)
    return cleaned


# --- [syncplay] ---


def read_syncplay(path: Path | None = None) -> SyncplaySettings:
    values = _Values(path)
    return SyncplaySettings(
        server=values.string("syncplay", "server") or DEFAULT_SERVER,
        name=values.string("syncplay", "name") or DEFAULT_NAME,
        room=values.string("syncplay", "room") or DEFAULT_ROOM,
    )


def room_is_set(path: Path | None = None) -> bool:
    """Whether `syncplay.room` is set, unlike `read_syncplay`, which falls back to `default`."""
    return bool(_Values(path).string("syncplay", "room"))


def write_room(room: str, path: Path | None = None) -> None:
    room = (room or "").strip()
    _edit(path, lambda doc, p: _set(doc, p, "syncplay", "room", room))


def write_name(name: str, path: Path | None = None) -> str:
    """Persist the Syncplay display name; empty becomes the default."""
    name = (name or "").strip() or DEFAULT_NAME
    require_single_line("name", name)
    _edit(path, lambda doc, p: _set(doc, p, "syncplay", "name", name))
    return name


def write_server(host: str, port: int, path: Path | None = None) -> None:
    server = f"{host}:{port}"
    _edit(path, lambda doc, p: _set(doc, p, "syncplay", "server", server))


def normalize_server(raw: str) -> str:
    """`host:port` with the host lowercased, so that one server has one spelling."""
    host, port = parse_server_address(raw)
    return f"{host.lower()}:{port}"


def _pair(server: str, room: str) -> tuple[str, str]:
    room = room.strip()
    if not room:
        raise ValueError("room must not be empty")
    require_single_line("room", room)
    return normalize_server(server), room


def _valid_pairs(pairs: Iterable[tuple[str, str]]) -> list[dict[str, str]]:
    """The valid pairs, normalized and without duplicates; invalid ones are skipped."""
    valid = []
    for server, room in pairs:
        with contextlib.suppress(ValueError):
            valid.append(_pair(server, room))
    return [{"server": server, "room": room} for server, room in dict.fromkeys(valid)]


def _legacy_recent_rooms(values: _Values) -> list[dict[str, str]]:
    """The pairs derived from `server`, `room`, `saved_servers` and `saved_rooms`.

    Saved rooms belong to no server, so they are only paired
    when every known server is the same one.
    """
    try:
        current_server = normalize_server(values.string("syncplay", "server") or DEFAULT_SERVER)
    except ValueError:
        current_server = None
    servers = {current_server} if current_server else set()
    for raw in values.strings("syncplay", "saved_servers") or []:
        with contextlib.suppress(ValueError):
            servers.add(normalize_server(raw))
    room = values.string("syncplay", "room")
    if len(servers) == 1:
        (server,) = servers
        rooms = [room] if room else []
        rooms += values.strings("syncplay", "saved_rooms") or []
        return _valid_pairs((server, r) for r in rooms)
    if current_server and room:
        return _valid_pairs([(current_server, room)])
    return []


def read_recent_rooms(path: Path | None = None) -> list[dict[str, str]]:
    """The recently joined `{server, room}` pairs, newest first.

    While `syncplay.recent_rooms` is absent, they are derived from the legacy keys;
    the first write of the list replaces those.
    """
    values = _Values(path)
    entries = values.tables("syncplay", "recent_rooms", ("server", "room"))
    if entries is None:
        return _legacy_recent_rooms(values)
    return _valid_pairs((entry["server"], entry["room"]) for entry in entries)


def _checked_pair(entry: Mapping[str, str]) -> tuple[str, str]:
    server = entry.get("server") if isinstance(entry, Mapping) else None
    room = entry.get("room") if isinstance(entry, Mapping) else None
    if not isinstance(server, str) or not isinstance(room, str):
        # A `ValueError` like every other invalid entry, which the routes answer with 400.
        raise ValueError(  # ruff: ignore[type-check-without-type-error]
            f"{_RECENT_ROOMS} entries need a string server and room"
        )
    try:
        return _pair(server, room)
    except ValueError as exc:
        raise ValueError(f"{_RECENT_ROOMS}: {exc}") from exc


def write_recent_rooms(pairs: list[Mapping[str, str]], path: Path | None = None) -> None:
    """Replace the list and remove the legacy `saved_servers` and `saved_rooms`.

    An empty list is written as `[]`, so that the legacy keys are not derived again.
    """
    cleaned = list(dict.fromkeys(_checked_pair(entry) for entry in pairs))

    def change(doc: tomlkit.TOMLDocument, p: Path) -> None:
        array = tomlkit.array().multiline(True)
        for server, room in cleaned:
            item = tomlkit.inline_table()
            item.update({"server": server, "room": room})
            array.append(item)
        _set(doc, p, "syncplay", "recent_rooms", array)
        _set(doc, p, "syncplay", "saved_servers", None)
        _set(doc, p, "syncplay", "saved_rooms", None)

    _edit(path, change)


def record_recent_room(server: str, room: str, path: Path | None = None) -> None:
    """Move the pair to the top of the list, adding it when missing."""
    room = room.strip()
    if not room:
        return
    pair = {"server": normalize_server(server), "room": room}
    with _LOCK:
        others = [p for p in read_recent_rooms(path) if p != pair]
        write_recent_rooms([pair, *others], path)


def read_trusted_domains(path: Path | None = None) -> dict[str, Any]:
    """`{only_trusted, domains}` with the official client's defaults for missing keys."""
    values = _Values(path)
    only_trusted = values.boolean("syncplay", "only_switch_to_trusted_domains")
    domains = values.strings("syncplay", "trusted_domains")
    return {
        "only_trusted": True if only_trusted is None else only_trusted,
        "domains": list(DEFAULT_TRUSTED_DOMAINS) if domains is None else domains,
    }


def write_trusted_domains(
    only_trusted: bool, domains: list[str], path: Path | None = None
) -> dict[str, Any]:
    cleaned = _clean(domains, "syncplay.trusted_domains")

    def change(doc: tomlkit.TOMLDocument, p: Path) -> None:
        _set(doc, p, "syncplay", "only_switch_to_trusted_domains", bool(only_trusted))
        _set(doc, p, "syncplay", "trusted_domains", cleaned)

    _edit(path, change)
    return read_trusted_domains(path)


# --- [media] and [downloads] ---


def download_dir(path: Path | None = None) -> Path:
    """`FTP_DOWNLOAD_DIR`, else `downloads.download_dir`, else `~/Downloads/konkikai`."""
    raw = (
        (os.environ.get("FTP_DOWNLOAD_DIR") or "").strip()
        or (_Values(path).string("downloads", "download_dir") or "").strip()
        or DEFAULT_DOWNLOAD_DIR
    )
    return Path(raw).expanduser().resolve()


def read_max_concurrent_downloads(path: Path | None = None) -> int:
    """`downloads.max_concurrent`, else `DEFAULT_MAX_CONCURRENT_DOWNLOADS`."""
    value = _Values(path).integer(*_APP_SETTINGS["maxConcurrentDownloads"])
    return DEFAULT_MAX_CONCURRENT_DOWNLOADS if value is None else value


def read_media_directories(path: Path | None = None) -> list[str]:
    """`media.directories` when set, also when empty, else the download directory."""
    directories = _Values(path).strings("media", "directories")
    if directories is None:
        return [str(download_dir(path))]
    return directories


def write_media_directories(paths: list[str], path: Path | None = None) -> dict[str, Any]:
    """Store the list, keeping an empty one, which switches the default off."""
    path = path or config_path()
    cleaned = _clean(paths, "media.directories")

    def change(doc: tomlkit.TOMLDocument, p: Path) -> None:
        _table_for_write(doc, p, "media")["directories"] = cleaned

    _edit(path, change)
    return {"ok": True, "path": str(path), "directories": cleaned}


def read_name_rules(path: Path | None = None) -> list[str]:
    return _Values(path).strings("media", "name_rules") or []


def write_name_rules(rules: list[str], path: Path | None = None) -> list[str]:
    """Store the cleaned rules without validating them; an empty list removes the key."""
    cleaned = _clean(rules, "media.name_rules")
    _edit(path, lambda doc, p: _set(doc, p, "media", "name_rules", cleaned or None))
    return read_name_rules(path)


def read_series_titles(path: Path | None = None) -> list[str]:
    return _Values(path).strings("media", "series_titles") or []


def write_series_titles(titles: list[str], path: Path | None = None) -> list[str]:
    """Store the cleaned titles without case-insensitive duplicates; an empty list removes the key.

    The first spelling of a duplicate wins. The titles are not validated further.
    """
    unique: dict[str, str] = {}
    for title in _clean(titles, "media.series_titles"):
        unique.setdefault(title.casefold(), title)
    cleaned = list(unique.values())
    _edit(path, lambda doc, p: _set(doc, p, "media", "series_titles", cleaned or None))
    return read_series_titles(path)


def read_link_titles(path: Path | None = None) -> dict[str, Any]:
    """`{enabled, hosts}` of the link title lookup, with the defaults for missing keys."""
    values = _Values(path)
    enabled = values.boolean("media", "resolve_link_titles")
    hosts = values.strings("media", "link_title_hosts")
    return {
        "enabled": True if enabled is None else enabled,
        "hosts": list(DEFAULT_LINK_TITLE_HOSTS) if hosts is None else hosts,
    }


def write_link_titles(
    *, enabled: bool | None = None, hosts: list[str] | None = None, path: Path | None = None
) -> None:
    """Store the given keys; an empty host list is kept, as it stands for no host."""

    def change(doc: tomlkit.TOMLDocument, p: Path) -> None:
        if enabled is not None:
            _set(doc, p, "media", "resolve_link_titles", enabled)
        if hosts is not None:
            _set(doc, p, "media", "link_title_hosts", _clean(hosts, "media.link_title_hosts"))

    _edit(path, change)


# --- app settings ([downloads] and [anilist] as the strings of `/api/settings`) ---


def _format_number(value: float) -> str:
    return str(int(value)) if value.is_integer() else str(value)


def read_app_settings(path: Path | None = None) -> dict[str, str]:
    """The `/api/settings` keys as strings, `""` for an unset key."""
    values = _Values(path)
    out: dict[str, str] = {}
    for key, (table, name) in _APP_SETTINGS.items():
        if key == "anilistSync":
            enabled = values.boolean(table, name)
            out[key] = "" if enabled is None else ("1" if enabled else "0")
        elif key in _PERCENT_KEYS:
            number = values.number(table, name)
            out[key] = "" if number is None else _format_number(number)
        elif key in _INTEGER_RANGES:
            integer = values.integer(table, name)
            out[key] = "" if integer is None else str(integer)
        else:
            out[key] = values.string(table, name) or ""
    return out


def _parse_bool(key: str, raw: str) -> bool:
    try:
        return _BOOL_SPELLINGS[raw.lower()]
    except KeyError:
        raise ValueError(f"{key} must be on or off") from None


def _parse_percent(key: str, raw: str) -> float:
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{key} must be a number") from None
    # Also rejects NaN, which fails every comparison.
    if not 0 < value <= 100:
        raise ValueError(f"{key} must be greater than 0 and at most 100")
    return value


def _parse_integer(key: str, raw: str) -> int:
    low, high = _INTEGER_RANGES[key]
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{key} must be a whole number") from None
    if not low <= value <= high:
        raise ValueError(f"{key} must be between {low} and {high}")
    return value


def _parse_speed_limit(key: str, raw: str) -> str:
    if not _SPEED_LIMIT.fullmatch(raw):
        raise ValueError(f"{key} must be a positive whole number with an optional K, M or G")
    return raw.upper()


def _typed_app_value(key: str, raw: str) -> str | bool | float | None:
    if not raw:
        return None
    if key == "anilistSync":
        return _parse_bool(key, raw)
    if key in _PERCENT_KEYS:
        return _parse_percent(key, raw)
    if key in _INTEGER_RANGES:
        return _parse_integer(key, raw)
    if key == "downloadSpeedLimit":
        return _parse_speed_limit(key, raw)
    require_single_line(key, raw)
    return raw


def write_app_settings(updates: dict[str, str], path: Path | None = None) -> dict[str, str]:
    """Store the known `/api/settings` keys; `""` removes a key.

    Raises `ValueError` for an invalid value, before anything is written.
    """
    typed = {
        key: _typed_app_value(key, str(raw or "").strip())
        for key, raw in updates.items()
        if key in _APP_SETTINGS
    }

    def change(doc: tomlkit.TOMLDocument, p: Path) -> None:
        for key, value in typed.items():
            _set(doc, p, *_APP_SETTINGS[key], value)

    _edit(path, change)
    return read_app_settings(path)


def read_watch_settings(path: Path | None = None) -> WatchConfig:
    """The `[anilist]` values as a `WatchConfig`; `sync` defaults to on."""
    values = _Values(path)
    sync = values.boolean("anilist", "sync")
    return WatchConfig(
        sync=True if sync is None else sync,
        position_percent=values.number("anilist", "position_percent"),
        played_percent=values.number("anilist", "played_percent"),
    )

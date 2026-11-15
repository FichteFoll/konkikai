"""
`konkikai import-syncplay`: seed `config.toml` from Syncplay's `syncplay.ini`
and move the files of the `playerctl-web` directories
to their XDG config, cache, data and state directories.

The import reads the settings konkikai used to share with Syncplay,
including the `[simulplay]` section that older versions wrote,
and runs once: it refuses to replace an existing `config.toml` without `force`.
"""

from __future__ import annotations

import configparser
import logging
import re
import shutil
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import tomlkit

from konkikai import config, paths
from konkikai.syncplay import ini

logger = logging.getLogger(__name__)

LEGACY_DIR_NAME = "playerctl-web"
DEFAULT_SYNCPLAY_PORT = "8999"

_HOMES: dict[str, Callable[[], Path]] = {
    "anime-relations.txt": paths.cache_dir,
    "anilist_catalog.json": paths.cache_dir,
    "anilist_sessions.json": paths.data_dir,
    "anilist_overrides.json": paths.data_dir,
    "certs": paths.data_dir,
    "notifications.json": paths.state_dir,
    "loopback_port": paths.state_dir,
}

_DOWNLOAD_KEYS = {
    "ftpHost": "ftp_host",
    "ftpDownloadDir": "download_dir",
    "rcloneRcAddr": "rclone_rc_addr",
    "searchScript": "search_script",
}
_PERCENT_KEYS = {
    "anilistPositionPercent": "position_percent",
    "anilistPlayedPercent": "played_percent",
}
_BOOL_SPELLINGS = {
    "1": True, "true": True, "on": True, "yes": True,
    "0": False, "false": False, "off": False, "no": False,
}


def _only_trusted_is_set(text: str) -> bool:
    """Whether `onlySwitchToTrustedDomains` has a value on its line, the only place the reader looks."""
    return re.search(
        r"^[ \t]*onlySwitchToTrustedDomains[ \t]*=[ \t]*\S", text, re.IGNORECASE | re.MULTILINE
    ) is not None


def _trusted_domains_is_set(text: str) -> bool:
    """Whether `trustedDomains` has a value, also on continuation lines.

    Uses the reader's own block parsing, so that exactly the values it reads count as set.
    """
    return bool(ini._read_assignment_block(text, ini._TRUSTED_DOMAINS_RE))


def _server(ini_path: Path, text: str) -> str | None:
    """`[server_data]` `host:port`, only when a host is set; the port defaults to 8999."""
    # No interpolation: values such as the password may contain a literal `%`.
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        logger.warning("%s: skipping [server_data]: %s", ini_path, exc)
        return None
    host = parser.get("server_data", "host", fallback="").strip()
    if not host:
        return None
    port = parser.get("server_data", "port", fallback="").strip() or DEFAULT_SYNCPLAY_PORT
    try:
        host, port_number = config.parse_server_address(f"{host}:{port}")
    except ValueError:
        logger.warning("%s: skipping invalid [server_data] host %r and port %r", ini_path, host, port)
        return None
    return f"{host}:{port_number}"


def _syncplay_table(ini_path: Path, text: str) -> dict[str, Any]:
    table: dict[str, Any] = {}
    server = _server(ini_path, text)
    if server:
        table["server"] = server
    client = ini.read_client_settings(ini_path)
    for key in ("name", "room"):
        if client[key]:
            table[key] = client[key]
    saved_servers = ini.read_public_servers(ini_path)
    if saved_servers:
        table["saved_servers"] = saved_servers
    saved_rooms = ini.read_room_list(ini_path, include_current=False)
    if saved_rooms:
        table["saved_rooms"] = saved_rooms
    # The reader fills in Syncplay's defaults for missing keys, which are not to be written.
    trusted = ini.read_trusted_domains(ini_path)
    if _only_trusted_is_set(text):
        table["only_switch_to_trusted_domains"] = trusted["only_trusted"]
    if _trusted_domains_is_set(text):
        table["trusted_domains"] = trusted["domains"]
    return table


def _percent(raw: str) -> float | None:
    try:
        value = float(raw)
    except ValueError:
        return None
    # Also rejects NaN, which fails every comparison.
    return value if 0 < value <= 100 else None


def _simulplay_tables(ini_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """The `[downloads]` and `[anilist]` tables from `[simulplay]`."""
    simulplay = ini.read_simulplay_settings(ini_path)
    downloads = {name: simulplay[key] for key, name in _DOWNLOAD_KEYS.items() if simulplay[key]}
    anilist: dict[str, Any] = {}
    if raw := simulplay["anilistSync"]:
        enabled = _BOOL_SPELLINGS.get(raw.lower())
        if enabled is None:
            logger.warning("%s: skipping [simulplay] anilistSync %r: not on or off", ini_path, raw)
        else:
            anilist["sync"] = enabled
    for key, name in _PERCENT_KEYS.items():
        if not (raw := simulplay[key]):
            continue
        value = _percent(raw)
        if value is None:
            logger.warning("%s: skipping [simulplay] %s %r: not a number in (0, 100]", ini_path, key, raw)
        else:
            anilist[name] = value
    return downloads, anilist


def config_from_syncplay(ini_path: Path) -> tomlkit.TOMLDocument:
    """Map the ini to the `config.toml` schema.

    Missing and empty keys, empty lists and invalid values are left out,
    so that konkikai applies its own defaults for them.
    """
    text = ini.read_ini_text(ini_path)
    downloads, anilist = _simulplay_tables(ini_path)
    media_directories = ini.read_media_directories(ini_path)
    tables = {
        "syncplay": _syncplay_table(ini_path, text),
        "media": {"directories": media_directories} if media_directories else {},
        "downloads": downloads,
        "anilist": anilist,
    }
    doc = tomlkit.document()
    doc.add(tomlkit.comment(f"Imported from {ini_path} on {date.today().isoformat()} by konkikai import-syncplay."))
    for name, values in tables.items():
        if not values:
            continue
        table = tomlkit.table()
        table.update(values)
        doc.add(tomlkit.nl())
        doc.add(name, table)
    return doc


def _move_entries(source: Path, target_dir_for: Callable[[str], Path]) -> list[str]:
    """Move every entry of `source` to its target directory unless it exists there already.

    Removes `source` once it is empty.
    """
    if not source.is_dir():
        return []
    report: list[str] = []
    for entry in sorted(source.iterdir()):
        target_dir = target_dir_for(entry.name)
        target = target_dir / entry.name
        if target.exists() or target.is_symlink():
            report.append(f"Kept {entry}: {target} already exists")
            continue
        # Created only right before a move, so that no empty directory is left behind.
        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(entry, target)
        report.append(f"Moved {entry} to {target}")
    if not any(source.iterdir()):
        source.rmdir()
        report.append(f"Removed {source}")
    return report


def relocate_files() -> list[str]:
    """Move konkikai's files from the `playerctl-web` directories to their XDG homes.

    Unknown entries move to the konkikai directory of the same kind.
    Returns human-readable report lines.
    """
    sources = (
        (paths.config_home() / LEGACY_DIR_NAME, paths.config_dir),
        (paths.data_home() / LEGACY_DIR_NAME, paths.data_dir),
    )
    report: list[str] = []
    for source, unknown_home in sources:
        report += _move_entries(source, lambda name: _HOMES.get(name, unknown_home)())
    return report


def import_syncplay(ini_path: Path, *, force: bool) -> int:
    """Run `konkikai import-syncplay`; returns the exit code."""
    # The files move first, also when the import then refuses to replace `config.toml`.
    for line in relocate_files():
        print(line)
    if not ini_path.is_file():
        print(f"konkikai import-syncplay: {ini_path} does not exist", file=sys.stderr)
        return 1
    target = config.config_path()
    if target.exists() and not force:
        print(f"konkikai import-syncplay: {target} already exists; pass --force to replace it", file=sys.stderr)
        return 1
    config.write_document(config_from_syncplay(ini_path), target)
    print(f"Wrote {target} from {ini_path}")
    return 0

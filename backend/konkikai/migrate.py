"""Maps Syncplay's `syncplay.ini` to the `config.toml` schema for the UI's import."""

from __future__ import annotations

import configparser
import logging
import re
from datetime import date
from pathlib import Path
from typing import Any

import tomlkit

from konkikai import config
from konkikai.syncplay import ini

logger = logging.getLogger(__name__)

DEFAULT_SYNCPLAY_PORT = "8999"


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


def config_from_syncplay(ini_path: Path) -> tomlkit.TOMLDocument:
    """Map the ini to the `config.toml` schema.

    Missing and empty keys, empty lists and invalid values are left out,
    so that konkikai applies its own defaults for them.
    """
    text = ini.read_ini_text(ini_path)
    media_directories = ini.read_media_directories(ini_path)
    tables = {
        "syncplay": _syncplay_table(ini_path, text),
        "media": {"directories": media_directories} if media_directories else {},
    }
    doc = tomlkit.document()
    doc.add(tomlkit.comment(f"Imported from {ini_path} on {date.today().isoformat()}."))
    for name, values in tables.items():
        if not values:
            continue
        table = tomlkit.table()
        table.update(values)
        doc.add(tomlkit.nl())
        doc.add(name, table)
    return doc

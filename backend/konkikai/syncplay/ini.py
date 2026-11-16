"""
Read Syncplay's `syncplay.ini` for `konkikai import-syncplay`.

konkikai keeps its own settings in `config.toml` (`konkikai.config`)
and never writes the ini.
The readers parse it line by line like the official client writes it,
including the `[simulplay]` section that older versions of konkikai wrote.
"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from konkikai.syncplay.trusted_domains import DEFAULT_TRUSTED_DOMAINS


def _default_syncplay_ini() -> Path:
    """Official Syncplay location: ~/.config on Unix, %APPDATA% on Windows."""
    if sys.platform == "win32":
        appdata = (os.environ.get("APPDATA") or "").strip()
        base = Path(appdata).expanduser() if appdata else Path.home() / "AppData" / "Roaming"
        return base / "syncplay.ini"
    return Path("~/.config/syncplay.ini").expanduser()


DEFAULT_SYNCPLAY_INI = _default_syncplay_ini()

_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_MEDIA_KEY_RE = re.compile(
    r"^(\s*)mediaSearchDirectories(\s*)=(\s*)(.*)$",
    re.IGNORECASE,
)


def read_ini_text(path: Path | None = None) -> str:
    """The ini's text, or "" when there is no file.

    `utf-8-sig` drops a BOM, which would otherwise hide the first section header.
    `surrogateescape` keeps undecodable bytes from failing the read.
    """
    path = path or DEFAULT_SYNCPLAY_INI
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8-sig", errors="surrogateescape")


def parse_media_search_directories(raw: str) -> list[str]:
    """Accept list-literal, semicolon/comma lists, or newline-separated paths."""
    raw = (raw or "").strip()
    if not raw:
        return []
    if raw.startswith("["):
        try:
            value = ast.literal_eval(raw)
            if isinstance(value, (list, tuple)):
                return [str(p).strip() for p in value if str(p).strip()]
        except (SyntaxError, ValueError):
            pass
    if (raw.startswith('"') and raw.endswith('"')) or (
        raw.startswith("'") and raw.endswith("'")
    ):
        raw = raw[1:-1].strip()
        if raw:
            return [raw]
    parts: list[str] = []
    for line in re.split(r"[\n;]", raw):
        line = line.strip().strip(",").strip()
        if not line:
            continue
        if "," in line and not line.startswith("/"):
            for bit in line.split(","):
                bit = bit.strip().strip("'\"")
                if bit:
                    parts.append(bit)
        else:
            parts.append(line.strip("'\""))
    return parts


def read_media_directories(path: Path | None = None) -> list[str]:
    for line in read_ini_text(path).splitlines():
        m = _MEDIA_KEY_RE.match(line)
        if m:
            return parse_media_search_directories(m.group(4))
    return []


_CLIENT_KEY_RE = {
    "room": re.compile(r"^(\s*)room(\s*)=(\s*)(.*)$", re.IGNORECASE),
    "name": re.compile(r"^(\s*)name(\s*)=(\s*)(.*)$", re.IGNORECASE),
}


def _client_settings_from(text: str) -> dict[str, str]:
    out = {"name": "", "room": ""}
    for line in text.splitlines():
        for key, cre in _CLIENT_KEY_RE.items():
            m = cre.match(line)
            if m:
                out[key] = (m.group(4) or "").strip().strip("\"'")
    return out


def read_client_settings(path: Path | None = None) -> dict[str, str]:
    """Read name and room of `[client_settings]`."""
    return _client_settings_from(read_ini_text(path))


# --- server list (publicServers) and room list (roomList) ---

_PUBLIC_SERVERS_RE = re.compile(
    r"^(\s*)publicServers(\s*)=(\s*)(.*)$", re.IGNORECASE
)


def _parse_list_value(raw: str) -> list[str]:
    """Parse Syncplay-style lists: JSON, Python literals, or comma-separated."""
    s = (raw or "").strip()
    if not s:
        return []
    if s.startswith("[") or s.startswith("("):
        try:
            data = ast.literal_eval(s)
            if isinstance(data, (list, tuple)):
                return [str(x).strip() for x in data if str(x).strip()]
        except Exception:
            pass
        try:
            data = json.loads(s.replace("'", '"'))
            if isinstance(data, list):
                return [str(x).strip() for x in data if str(x).strip()]
        except Exception:
            pass
        s = s.strip("[]()")
    out: list[str] = []
    for p in s.split(","):
        bit = p.strip().strip("\"'")
        if bit:
            out.append(bit)
    return out


def read_public_servers(path: Path | None = None) -> list[str]:
    raw = _read_assignment_block(read_ini_text(path), _PUBLIC_SERVERS_RE)
    return _parse_list_value(raw) if raw else []


def _read_assignment_block(text: str, key_re: re.Pattern) -> str:
    """Read a key=value that may continue on following indented / bracket lines."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = key_re.match(line)
        if not m:
            continue
        parts = [m.group(4) or ""]
        # Continuation: indented lines or until brackets balance
        j = i + 1
        joined = parts[0]
        while j < len(lines):
            nxt = lines[j]
            if not nxt.strip() or nxt.lstrip().startswith("#") or nxt.lstrip().startswith(";"):
                j += 1
                continue
            # Stop at next top-level key or section
            if re.match(r"^\S", nxt) and not nxt.lstrip().startswith(("[", "'", '"', ",")):
                # another key= or [section]
                if re.match(r"^\s*\[", nxt) or re.match(r"^\s*\w+\s*=", nxt):
                    break
            if re.match(r"^\s+", nxt) or nxt.lstrip().startswith(("]", ",", "'", '"')):
                parts.append(nxt.strip())
                joined = " ".join(parts)
                j += 1
                # stop when brackets balanced if we opened any
                if "[" in joined:
                    if joined.count("[") <= joined.count("]"):
                        break
                continue
            break
        return " ".join(parts).strip()
    return ""


def read_room_list(path: Path | None = None, *, include_current: bool = True) -> list[str]:
    """Read Syncplay roomList / roomlist (Python list or comma-separated).

    With `include_current`, the room of `[client_settings]` is prepended
    when it is not saved in the list.
    """
    text = read_ini_text(path)
    rooms: list[str] = []
    file_lines = text.splitlines()
    for idx, line in enumerate(file_lines):
        m = re.match(r"^\s*roomlist\s*=\s*(.*)$", line, re.IGNORECASE)
        if not m:
            continue
        raw = (m.group(1) or "").strip()
        if raw.startswith("[") and "]" not in raw:
            parts = [raw]
            for cont in file_lines[idx + 1 :]:
                parts.append(cont.strip())
                if "]" in cont:
                    break
            raw = " ".join(parts)
        rooms = _parse_list_value(raw)
        break
    seen: set[str] = set()
    out_rooms: list[str] = []
    for r in rooms:
        if r and r not in seen:
            seen.add(r)
            out_rooms.append(r)
    if not include_current:
        return out_rooms
    cur = (_client_settings_from(text).get("room") or "").strip()
    if cur and cur not in seen:
        out_rooms = [cur] + out_rooms
    return out_rooms


# --- trusted domains (onlySwitchToTrustedDomains, trustedDomains) ---

_ONLY_TRUSTED_RE = re.compile(
    r"^(\s*)onlySwitchToTrustedDomains(\s*)=(\s*)(.*)$", re.IGNORECASE
)
_TRUSTED_DOMAINS_RE = re.compile(
    r"^(\s*)trustedDomains(\s*)=(\s*)(.*)$", re.IGNORECASE
)


def read_trusted_domains(path: Path | None = None) -> dict[str, Any]:
    """`{only_trusted, domains}` with the official client's defaults for missing keys."""
    text = read_ini_text(path)
    only_trusted = True
    domains = list(DEFAULT_TRUSTED_DOMAINS)
    for line in text.splitlines():
        m = _ONLY_TRUSTED_RE.match(line)
        if m:
            # The official client writes `str(bool)` and treats only "False" as off.
            only_trusted = m.group(4).strip() != "False"
    raw = _read_assignment_block(text, _TRUSTED_DOMAINS_RE)
    if raw:
        domains = _parse_list_value(raw)
    return {"only_trusted": only_trusted, "domains": domains}


# --- settings that older versions of konkikai kept in [simulplay] ---

SIMULPLAY_KEYS = (
    "ftpHost",
    "ftpDownloadDir",
    "rcloneRcAddr",
    "searchScript",
    "anilistSync",
    "anilistPositionPercent",
    "anilistPlayedPercent",
)


def _simulplay_settings_from(text: str) -> dict[str, str]:
    out = {k: "" for k in SIMULPLAY_KEYS}
    in_sec = False
    for line in text.splitlines():
        sm = _SECTION_RE.match(line)
        if sm:
            in_sec = sm.group(1).strip().lower() == "simulplay"
            continue
        if not in_sec:
            continue
        m = re.match(r"^\s*(\w+)\s*=\s*(.*)$", line)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip().strip("\"'")
        for want in SIMULPLAY_KEYS:
            if key.lower() == want.lower():
                out[want] = val
    return out


def read_simulplay_settings(path: Path | None = None) -> dict[str, str]:
    return _simulplay_settings_from(read_ini_text(path))

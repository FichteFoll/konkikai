"""
Read/write ~/.config/syncplay.ini with maximal preservation of comments,
ordering, and unknown keys.

configparser drops comments and reorders sections — we only rewrite the
assignment lines we own (or insert them) and leave everything else
byte-identical where possible.

Every read goes through `read_ini_text` and every write through
`_replace_ini`, which renames a complete temporary file over the ini,
so readers never see a partially written file and need no lock.
"""

from __future__ import annotations

import ast
import contextlib
import functools
import json
import os
import re
import stat
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable, TypeVar

from playerctl_web.syncplay.trusted_domains import DEFAULT_TRUSTED_DOMAINS

DEFAULT_SYNCPLAY_INI = Path("~/.config/syncplay.ini").expanduser()

_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_MEDIA_KEY_RE = re.compile(
    r"^(\s*)mediaSearchDirectories(\s*)=(\s*)(.*)$",
    re.IGNORECASE,
)

# Serializes this process's read-modify-write cycles of the ini file,
# so that concurrent saves from the UI do not drop each other's change.
_INI_LOCK = threading.RLock()

_F = TypeVar("_F", bound=Callable[..., Any])


def _serialized(func: _F) -> _F:
    """Hold `_INI_LOCK` for the whole call of a writer."""

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with _INI_LOCK:
            return func(*args, **kwargs)

    return wrapper  # type: ignore[return-value]


def config_path() -> Path:
    env = (os.environ.get("SYNCPLAY_CONFIG_PATH") or "").strip()
    if env:
        return Path(env).expanduser()
    return DEFAULT_SYNCPLAY_INI


def read_ini_text(path: Path | None = None) -> str:
    """The ini's text, or "" when there is no file.

    `utf-8-sig` drops a BOM, which would otherwise hide the first section header.
    `surrogateescape` lets undecodable bytes survive a rewrite unchanged.
    """
    path = path or config_path()
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8-sig", errors="surrogateescape")


def _replace_ini(path: Path, text: str) -> None:
    """Write `text` to a temporary file next to the ini and rename it over the ini.

    The rename is atomic, so a reader sees either the old or the new file.
    A symlinked ini (e.g. kept in a dotfiles repository) is written through
    rather than replaced by a regular file, and the file keeps its mode.
    """
    target = path.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as f:
            if target.exists():
                os.fchmod(f.fileno(), stat.S_IMODE(target.stat().st_mode))
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _set_key_line(
    lines: list[str],
    cre: re.Pattern,
    key: str,
    value: str,
    section: str,
) -> list[str]:
    """Return `lines` with `key = value` set in `[section]`.

    Replaces the existing assignment there, keeping its spacing,
    or appends one at the end of the section, adding the section when missing.
    In a file without any section header, the key matches anywhere.
    """
    has_sections = any(_SECTION_RE.match(x.rstrip("\r\n")) for x in lines)
    found = False
    out: list[str] = []
    in_section = False
    for line in lines:
        bare = line.rstrip("\r\n")
        ending = line[len(bare):]
        sm = _SECTION_RE.match(bare)
        if sm:
            in_section = sm.group(1).strip().lower() == section.lower()
        m = cre.match(bare)
        if m and (in_section or not has_sections):
            out.append(f"{m.group(1)}{key}{m.group(2)}={m.group(3)}{value}{ending}")
            found = True
        else:
            out.append(line)
    if found:
        return out

    result: list[str] = []
    inserted = False
    in_section = False
    for line in out:
        sm = _SECTION_RE.match(line.rstrip("\r\n"))
        if sm:
            if in_section and not inserted:
                result.append(f"{key} = {value}\n")
                inserted = True
            in_section = sm.group(1).strip().lower() == section.lower()
        result.append(line)
    if not inserted:
        if result and not result[-1].endswith("\n"):
            result.append("\n")
        # The section may be the last one in the file; only add a header if it is missing.
        if not in_section:
            result.append(f"[{section}]\n")
        result.append(f"{key} = {value}\n")
    return result


def _write_key_lines(
    path: Path,
    assignments: list[tuple[re.Pattern, str, str]],
    *,
    section: str,
) -> None:
    """Set several `(pattern, key, value)` assignments in `[section]` with one replace."""
    lines = read_ini_text(path).splitlines(keepends=True)
    for cre, key, value in assignments:
        lines = _set_key_line(lines, cre, key, value, section)
    _replace_ini(path, "".join(lines))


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


def format_media_search_directories(paths: list[str]) -> str:
    """Official Syncplay style: Python list literal of absolute-ish strings."""
    cleaned = [str(p).strip() for p in paths if str(p).strip()]
    return "[" + ", ".join(repr(p) for p in cleaned) + "]"


def read_media_directories(path: Path | None = None) -> list[str]:
    for line in read_ini_text(path).splitlines():
        m = _MEDIA_KEY_RE.match(line)
        if m:
            return parse_media_search_directories(m.group(4))
    return []


@_serialized
def write_media_directories(paths: list[str], path: Path | None = None) -> dict[str, Any]:
    """
    Surgical write of mediaSearchDirectories only.

    Preserves all other lines (comments, ordering, unknown keys).
    Returns {ok, path, directories}.
    """
    path = path or config_path()
    value = format_media_search_directories(paths)
    _write_key_lines(
        path,
        [(_MEDIA_KEY_RE, "mediaSearchDirectories", value)],
        section="client_settings",
    )
    return {
        "ok": True,
        "path": str(path),
        "directories": read_media_directories(path),
    }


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
    """Read name/room (and leave host to config.get_syncplay_config)."""
    return _client_settings_from(read_ini_text(path))


def _require_single_line(key: str, value: str) -> None:
    """Reject values that would add lines or sections to the ini.

    Checks every boundary `str.splitlines` knows, not only CR and LF,
    because the readers here split the file with it.
    """
    if len(value.splitlines()) > 1:
        raise ValueError(f"{key} must not contain line breaks")


@_serialized
def write_client_setting(key: str, value: str, path: Path | None = None) -> dict:
    """Surgical write of client_settings name or room."""
    if key not in ("room", "name"):
        raise ValueError("only room/name supported")
    value = (value or "").strip()
    _require_single_line(key, value)
    path = path or config_path()
    _write_key_lines(path, [(_CLIENT_KEY_RE[key], key, value)], section="client_settings")
    return {"ok": True, "path": str(path), key: value}


# --- server list (publicServers) and room list (roomList) ---

_PUBLIC_SERVERS_RE = re.compile(
    r"^(\s*)publicServers(\s*)=(\s*)(.*)$", re.IGNORECASE
)
_ROOMS_RE = re.compile(
    r"^(\s*)roomList(\s*)=(\s*)(.*)$", re.IGNORECASE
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


def _format_list_value(items: list[str]) -> str:
    return json.dumps(list(items), ensure_ascii=False)


def read_public_servers(path: Path | None = None) -> list[str]:
    raw = _read_assignment_block(read_ini_text(path), _PUBLIC_SERVERS_RE)
    return _parse_list_value(raw) if raw else []


@_serialized
def write_public_servers(servers: list[str], path: Path | None = None) -> None:
    _write_key_lines(
        path or config_path(),
        [(_PUBLIC_SERVERS_RE, "publicServers", _format_list_value(servers))],
        section="client_settings",
    )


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


@_serialized
def write_room_list(rooms: list[str], path: Path | None = None) -> None:
    cleaned = [str(r).strip() for r in rooms if str(r).strip()]
    value = repr(cleaned)  # Syncplay-style: ['a', 'b']
    _write_key_lines(path or config_path(), [(_ROOMS_RE, "roomlist", value)], section="client_settings")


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


@_serialized
def write_trusted_domains(
    only_trusted: bool, domains: list[str], path: Path | None = None
) -> dict[str, Any]:
    cleaned = [str(d).strip() for d in domains if str(d).strip()]
    for domain in cleaned:
        _require_single_line("trustedDomains", domain)
    path = path or config_path()
    _write_key_lines(
        path,
        [
            (_ONLY_TRUSTED_RE, "onlySwitchToTrustedDomains", str(bool(only_trusted))),
            # The official client reads this with `ast.literal_eval`.
            (_TRUSTED_DOMAINS_RE, "trustedDomains", repr(cleaned)),
        ],
        section="client_settings",
    )
    return read_trusted_domains(path)


# --- active server ([server_data] host and port) ---

_SERVER_HOST_RE = re.compile(r"^(\s*)host(\s*)=(\s*)(.*)$", re.IGNORECASE)
_SERVER_PORT_RE = re.compile(r"^(\s*)port(\s*)=(\s*)(.*)$", re.IGNORECASE)


def parse_server_address(raw: str) -> tuple[str, int]:
    """Split `host:port`; IPv4 or names only, as the Syncplay client connects with `AF_INET`."""
    raw = (raw or "").strip()
    _require_single_line("server", raw)
    host, sep, port_text = raw.rpartition(":")
    host = host.strip()
    try:
        port = int(port_text)
    except ValueError:
        port = 0
    if not sep or not host or not 1 <= port <= 65535:
        raise ValueError("server must be host:port")
    return host, port


@_serialized
def write_server_address(host: str, port: int, path: Path | None = None) -> None:
    _write_key_lines(
        path or config_path(),
        [(_SERVER_HOST_RE, "host", host), (_SERVER_PORT_RE, "port", str(port))],
        section="server_data",
    )


# --- Simulplay extras (search / download) stored in [simulplay] ---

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
    # env overrides still win when set (applied by callers)
    return out


def read_simulplay_settings(path: Path | None = None) -> dict[str, str]:
    return _simulplay_settings_from(read_ini_text(path))


@_serialized
def write_simulplay_settings(updates: dict[str, str], path: Path | None = None) -> dict[str, str]:
    path = path or config_path()
    text = read_ini_text(path)
    current = _simulplay_settings_from(text)
    for k, v in updates.items():
        if k in SIMULPLAY_KEYS:
            current[k] = str(v or "").strip()
            _require_single_line(k, current[k])
    # Drop existing [simulplay] section
    out_lines: list[str] = []
    in_sec = False
    for line in text.splitlines(keepends=True):
        sm = _SECTION_RE.match(line.rstrip("\r\n"))
        if sm:
            if sm.group(1).strip().lower() == "simulplay":
                in_sec = True
                continue
            in_sec = False
        if in_sec:
            continue
        out_lines.append(line)
    if out_lines and not out_lines[-1].endswith("\n"):
        out_lines.append("\n")
    out_lines.append("[simulplay]\n")
    for k in SIMULPLAY_KEYS:
        out_lines.append(f"{k} = {current.get(k) or ''}\n")
    _replace_ini(path, "".join(out_lines))
    return current

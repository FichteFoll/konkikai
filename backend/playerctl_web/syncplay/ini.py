"""
Read/write ~/.config/syncplay.ini with maximal preservation of comments,
ordering, and unknown keys.

configparser drops comments and reorders sections — we only rewrite the
mediaSearchDirectories assignment line (or insert it) and leave everything
else byte-identical where possible.
"""

from __future__ import annotations

import ast
import functools
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable, TypeVar

DEFAULT_SYNCPLAY_INI = Path("~/.config/syncplay.ini").expanduser()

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
    path = path or config_path()
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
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
    path.parent.mkdir(parents=True, exist_ok=True)
    new_value = format_media_search_directories(paths)

    if path.is_file():
        original = path.read_text(encoding="utf-8", errors="replace")
        lines = original.splitlines(keepends=True)
    else:
        original = ""
        lines = []

    found = False
    out: list[str] = []
    for line in lines:
        # strip keepends for match
        bare = line.rstrip("\r\n")
        ending = line[len(bare) :]
        m = _MEDIA_KEY_RE.match(bare)
        if m:
            indent, _, sp_eq, _ = m.group(1), m.group(2), m.group(3), m.group(4)
            # keep original spacing style around =
            out.append(f"{indent}mediaSearchDirectories{m.group(2)}={sp_eq}{new_value}{ending}")
            found = True
        else:
            out.append(line)

    if not found:
        # Insert under [client_settings] if present, else append a section.
        inserted = False
        result: list[str] = []
        i = 0
        while i < len(out):
            result.append(out[i])
            if re.match(r"^\s*\[client_settings\]\s*$", out[i].rstrip("\r\n"), re.I):
                # insert after section header
                result.append(f"mediaSearchDirectories = {new_value}\n")
                inserted = True
            i += 1
        if not inserted:
            if result and not result[-1].endswith("\n"):
                result[-1] = result[-1] + "\n"
            result.append("\n[client_settings]\n")
            result.append(f"mediaSearchDirectories = {new_value}\n")
        out = result

    new_text = "".join(out)
    # Atomic replace
    fd, tmp = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=".syncplay.ini.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new_text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

    return {
        "ok": True,
        "path": str(path),
        "directories": read_media_directories(path),
    }


_CLIENT_KEY_RE = {
    "room": re.compile(r"^(\s*)room(\s*)=(\s*)(.*)$", re.IGNORECASE),
    "name": re.compile(r"^(\s*)name(\s*)=(\s*)(.*)$", re.IGNORECASE),
}


def read_client_settings(path: Path | None = None) -> dict[str, str]:
    """Read name/room (and leave host to config.get_syncplay_config)."""
    path = path or config_path()
    out = {"name": "", "room": ""}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        for key, cre in _CLIENT_KEY_RE.items():
            m = cre.match(line)
            if m:
                out[key] = (m.group(4) or "").strip().strip("\"'")
    return out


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
    path.parent.mkdir(parents=True, exist_ok=True)
    cre = _CLIENT_KEY_RE[key]

    if path.is_file():
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    else:
        lines = []

    found = False
    out: list[str] = []
    for line in lines:
        bare = line.rstrip("\r\n")
        ending = line[len(bare):]
        m = cre.match(bare)
        if m:
            out.append(f"{m.group(1)}{key}{m.group(2)}={m.group(3)}{value}{ending}")
            found = True
        else:
            out.append(line)

    if not found:
        result: list[str] = []
        inserted = False
        for line in out:
            result.append(line)
            if re.match(r"^\s*\[client_settings\]\s*$", line.rstrip("\r\n"), re.I):
                result.append(f"{key} = {value}\n")
                inserted = True
        if not inserted:
            if result and not result[-1].endswith("\n"):
                result[-1] += "\n"
            result.append("\n[client_settings]\n")
            result.append(f"{key} = {value}\n")
        out = result

    import tempfile
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".syncplay.ini.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("".join(out))
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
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
            import ast
            data = ast.literal_eval(s)
            if isinstance(data, (list, tuple)):
                return [str(x).strip() for x in data if str(x).strip()]
        except Exception:
            pass
        try:
            import json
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
    import json
    return json.dumps(list(items), ensure_ascii=False)


def read_public_servers(path: Path | None = None) -> list[str]:
    path = path or config_path()
    raw = _read_assignment_block(path, _PUBLIC_SERVERS_RE)
    return _parse_list_value(raw) if raw else []


@_serialized
def write_public_servers(servers: list[str], path: Path | None = None) -> None:
    path = path or config_path()
    _write_key_line(path, _PUBLIC_SERVERS_RE, "publicServers", _format_list_value(servers), section_hint="client_settings")


def _read_assignment_block(path: Path, key_re: re.Pattern) -> str:
    """Read a key=value that may continue on following indented / bracket lines."""
    if not path.is_file():
        return ""
    lines = path.read_text(encoding="utf-8", errors="surrogateescape").splitlines()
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
    path = path or config_path()
    rooms: list[str] = []
    if path.is_file():
        file_lines = path.read_text(encoding="utf-8", errors="surrogateescape").splitlines()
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
    cur = (read_client_settings(path).get("room") or "").strip()
    if cur and cur not in seen:
        out_rooms = [cur] + out_rooms
    return out_rooms


@_serialized
def write_room_list(rooms: list[str], path: Path | None = None) -> None:
    path = path or config_path()
    cleaned = [str(r).strip() for r in rooms if str(r).strip()]
    value = repr(cleaned)  # Syncplay-style: ['a', 'b']
    _write_key_line(path, _ROOMS_RE, "roomlist", value, section_hint="client_settings")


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
    path = path or config_path()
    _write_key_line(path, _SERVER_HOST_RE, "host", host, section_hint="server_data")
    _write_key_line(path, _SERVER_PORT_RE, "port", str(port), section_hint="server_data")


def _write_key_line(
    path: Path,
    cre: re.Pattern,
    key: str,
    value: str,
    *,
    section_hint: str = "client_settings",
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        lines = path.read_text(encoding="utf-8", errors="surrogateescape").splitlines(keepends=True)
    else:
        lines = []
    found = False
    out: list[str] = []
    in_section = False
    section_re = re.compile(r"^\s*\[([^\]]+)\]\s*$")
    for line in lines:
        bare = line.rstrip("\r\n")
        ending = line[len(bare):]
        sm = section_re.match(bare)
        if sm:
            in_section = sm.group(1).strip().lower() == section_hint.lower()
        m = cre.match(bare)
        if m and (in_section or not any(section_re.match(x.rstrip("\r\n")) for x in lines)):
            out.append(f"{m.group(1)}{key}{m.group(2)}={m.group(3)}{value}{ending}")
            found = True
        else:
            out.append(line)
    if not found:
        # append under section
        result: list[str] = []
        inserted = False
        in_section = False
        for line in out:
            bare = line.rstrip("\r\n")
            sm = section_re.match(bare)
            if sm:
                if in_section and not inserted:
                    result.append(f"{key} = {value}\n")
                    inserted = True
                in_section = sm.group(1).strip().lower() == section_hint.lower()
            result.append(line)
        if not inserted:
            if result and not result[-1].endswith("\n"):
                result.append("\n")
            # The section may be the last one in the file; only add a header if it is missing.
            if not in_section:
                result.append(f"[{section_hint}]\n")
            result.append(f"{key} = {value}\n")
        out = result
    path.write_text("".join(out), encoding="utf-8", errors="surrogateescape")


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


def read_simulplay_settings(path: Path | None = None) -> dict[str, str]:
    path = path or config_path()
    out = {k: "" for k in SIMULPLAY_KEYS}
    if not path.is_file():
        return out
    in_sec = False
    for line in path.read_text(encoding="utf-8", errors="surrogateescape").splitlines():
        sm = re.match(r"^\s*\[([^\]]+)\]\s*$", line)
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


@_serialized
def write_simulplay_settings(updates: dict[str, str], path: Path | None = None) -> dict[str, str]:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    current = read_simulplay_settings(path)
    for k, v in updates.items():
        if k in SIMULPLAY_KEYS:
            current[k] = str(v or "").strip()
            _require_single_line(k, current[k])
    if path.is_file():
        lines = path.read_text(encoding="utf-8", errors="surrogateescape").splitlines(keepends=True)
    else:
        lines = []
    # Drop existing [simulplay] section
    out_lines: list[str] = []
    in_sec = False
    for line in lines:
        sm = re.match(r"^\s*\[([^\]]+)\]\s*$", line.rstrip("\r\n"))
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
    path.write_text("".join(out_lines), encoding="utf-8", errors="surrogateescape")
    return current

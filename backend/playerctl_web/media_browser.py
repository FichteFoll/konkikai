"""
Drop into PlayerCTL-Web and register routes on the Flask app.

Media roots are read from Syncplay's config (mediaSearchDirectories),
default path: ~/.config/syncplay.ini (override with SYNCPLAY_CONFIG_PATH).

Security:
  - Listing is confined to those roots only.
  - ".." / absolute client paths / symlink escapes are rejected.
  - realpath must remain under the chosen root.

Usage in server.py:

    from media_browser import register_media_browser
    register_media_browser(app)
"""

from __future__ import annotations

import ast
import configparser
import os
import re
from pathlib import Path

from flask import Flask, jsonify, request

MAX_ENTRIES = 500

DEFAULT_SYNCPLAY_INI = Path("~/.config/syncplay.ini").expanduser()


def _config_path() -> Path:
    env = os.environ.get("SYNCPLAY_CONFIG_PATH", "").strip()
    if env:
        return Path(env).expanduser()
    return DEFAULT_SYNCPLAY_INI


def _parse_media_search_directories(raw: str) -> list[str]:
    """Accept list-literal, semicolon/comma lists, or newline-separated paths."""
    raw = (raw or "").strip()
    if not raw:
        return []

    # Syncplay often stores a Python list: ['/a', '/b']
    if raw.startswith("["):
        try:
            value = ast.literal_eval(raw)
            if isinstance(value, (list, tuple)):
                return [str(p).strip() for p in value if str(p).strip()]
        except (SyntaxError, ValueError):
            pass

    # Quoted single path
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
        # comma-separated on one line
        if "," in line and not line.startswith("/"):
            for bit in line.split(","):
                bit = bit.strip().strip("'\"")
                if bit:
                    parts.append(bit)
        else:
            parts.append(line.strip("'\""))
    return parts


def _read_syncplay_media_dirs() -> list[Path]:
    path = _config_path()
    if not path.is_file():
        return []

    text = path.read_text(encoding="utf-8", errors="replace")

    # configparser (case-insensitive keys); Syncplay uses no strict sections sometimes
    parser = configparser.ConfigParser()
    try:
        # Allow keys outside sections by injecting a dummy section if needed
        if not re.search(r"^\s*\[.+\]", text, re.M):
            text = "[syncplay]\n" + text
        parser.read_string(text)
    except configparser.Error:
        parser = None

    candidates: list[str] = []

    if parser:
        for section in parser.sections():
            for key, value in parser.items(section):
                if key.lower().replace("_", "") in (
                    "mediasearchdirectories",
                    "mediasearchdirectory",
                ):
                    candidates.extend(_parse_media_search_directories(value))

    # Fallback: line-oriented scan (handles odd formatting)
    if not candidates:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if re.match(r"^\s*mediaSearchDirectories\s*=", line, re.I):
                _, _, rest = line.partition("=")
                candidates.extend(_parse_media_search_directories(rest))
                break

    roots: list[Path] = []
    seen: set[str] = set()
    for item in candidates:
        try:
            resolved = Path(item).expanduser().resolve()
        except OSError:
            continue
        key = str(resolved)
        if key in seen:
            continue
        if resolved.is_dir():
            seen.add(key)
            roots.append(resolved)
    return roots


def _load_roots() -> list[Path]:
    return _read_syncplay_media_dirs()


def _safe_join(root: Path, relative: str) -> Path | None:
    relative = (relative or "").replace("\\", "/").strip()
    if relative.startswith("/") or relative.startswith("~"):
        return None
    parts = [p for p in relative.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        return None
    candidate = root.joinpath(*parts) if parts else root
    try:
        resolved = candidate.resolve()
        root_resolved = root.resolve()
    except OSError:
        return None
    try:
        resolved.relative_to(root_resolved)
    except ValueError:
        return None
    return resolved


def register_media_browser(app: Flask) -> None:
    @app.get("/api/media/roots")
    def media_roots():
        roots = _load_roots()
        return jsonify(
            {
                "roots": [str(r) for r in roots],
                "config": str(_config_path()),
            }
        )

    @app.get("/api/media/list")
    def media_list():
        roots = _load_roots()
        if not roots:
            return (
                jsonify(
                    {
                        "error": "No mediaSearchDirectories in Syncplay config",
                        "config": str(_config_path()),
                    }
                ),
                404,
            )

        try:
            root_idx = int(request.args.get("root", "0"))
        except ValueError:
            return jsonify({"error": "Invalid root index"}), 400
        if root_idx < 0 or root_idx >= len(roots):
            return jsonify({"error": "Root index out of range"}), 400

        root = roots[root_idx]
        relative = request.args.get("path", "") or ""
        target = _safe_join(root, relative)
        if target is None:
            return jsonify({"error": "Path not allowed"}), 403
        if not target.is_dir():
            return jsonify({"error": "Not a directory"}), 400

        dirs: list[dict] = []
        files: list[dict] = []
        try:
            with os.scandir(target) as it:
                for i, entry in enumerate(it):
                    if i >= MAX_ENTRIES:
                        break
                    try:
                        name = entry.name
                        if name.startswith("."):
                            continue
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            dirs.append({"name": name, "type": "dir"})
                        elif entry.is_file(follow_symlinks=False):
                            files.append({"name": name, "type": "file"})
                    except OSError:
                        continue
        except OSError as e:
            return jsonify({"error": str(e)}), 500

        dirs.sort(key=lambda x: x["name"].lower())
        files.sort(key=lambda x: x["name"].lower())
        try:
            rel = str(target.relative_to(root.resolve())).replace("\\", "/")
            if rel == ".":
                rel = ""
        except ValueError:
            rel = ""

        return jsonify({"path": rel, "entries": dirs + files})

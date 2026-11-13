"""
Files of the same episode as a playlist entry, for the frontend's download picker.

    from playerctl_web.media.candidates import register_episode_candidates
    register_episode_candidates(app)

GET /api/media/episode-candidates?name=<playlist entry>
  - Lists local files under the media directories and remote search hits
    whose parsed series, season, part and episode equal the entry's.
    An entry without an episode number, such as a movie,
    matches files of the same series, season and part without one,
    and is searched for by its show title only.
    An entry without a parsable show title matches its exact file name only.
  - 200 { ok: true, name, query, remote_error,
          candidates: [{ name, exact, local, partial, remote_path }] },
    ordered exact first, then complete local, then partial, then remote-only.
    `local` means the file exists under the media directories, `partial` implies `local`.
  - 200 { ok: false, error: "parser_unavailable" }
  - 400 { ok: false, error: "name_required" }
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request

from playerctl_web.anilist import catalog
from playerctl_web.media import browser
from playerctl_web.media import ftp
from playerctl_web.media import parse


@dataclass(frozen=True)
class EpisodeKey:
    series: str
    season: int
    part: int
    episode: int | None


def _basename(name: str) -> str:
    return (name or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].strip()


def _first_number(entries: Any) -> int | None:
    if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
        return None
    number = entries[0].get("number")
    return number if isinstance(number, int) else None


def _episode_identity(name: str) -> tuple[EpisodeKey, str] | None:
    """The episode key plus the aniparse series title of a file name.

    The episode is `None` when the name has no episode number.
    """
    parsed = parse._parse_cached(_basename(name))
    if not parsed:
        return None
    series = parsed.get("series")
    if not isinstance(series, list) or not series or not isinstance(series[0], dict):
        return None
    title = series[0].get("title")
    episode = _first_number(series[0].get("episode"))
    if not isinstance(title, str) or not title or (episode is not None and episode < 1):
        return None
    key = catalog.title_key(title)
    if not key.series:
        return None
    season = _first_number(series[0].get("season"))
    if season is None:
        season = key.season
    return EpisodeKey(key.series, season, key.part or 1, episode), title


def episode_key(name: str) -> EpisodeKey | None:
    identity = _episode_identity(name)
    return identity[0] if identity else None


def _prefilter(key: EpisodeKey, fn: str) -> bool:
    """Cheap check before parsing: the series words occur in the file name."""
    # `_fold` keeps `\w`, which includes `_`, so underscores are dropped here too.
    return key.series in re.sub(r"[\W_]+", "", catalog._fold(fn))


_MEDIA_EXT_RE = re.compile(
    r"\.(mkv|mp4|webm|avi|mov|m4v|wmv|flv|ts|m2ts|mpg|mpeg|mp3|flac|m4a|aac|ogg|opus|wav)(\?.*)?$",
    re.IGNORECASE,
)
# ASCII word boundaries, as in the JavaScript original.
_RELEASE_TOKEN_RE = re.compile(
    r"\b(1080p|720p|2160p|480p|4k|hevc|x264|x265|web-?dl|bluray|bdrip|aac|flac|opus|10bit|8bit)\b",
    re.IGNORECASE | re.ASCII,
)


def _search_query(name: str) -> str:
    """Remote search query, ported from the frontend's `lookupQueryFromFilename`."""
    s = (name or "").strip()
    if not s:
        return ""
    s = _MEDIA_EXT_RE.sub("", s, count=1)
    s = re.sub(r"\[.*?\]", " ", s)
    s = re.sub(r"\{.*?\}", " ", s)
    s = re.sub(r"\(\d{4}\)", " ", s)
    s = _RELEASE_TOKEN_RE.sub(" ", s)
    # Single dots separate words, but an ellipsis is part of the title
    # and the search script only matches it verbatim.
    s = re.sub(r"_+|(?<!\.)\.(?!\.)", " ", s)
    s = " ".join(s.split())
    return re.sub(r"\s+S0*1\s*$", "", s, flags=re.IGNORECASE).strip()


def _walk_videos(root: Path):
    """Video files under `root`, skipping hidden entries and symlinked directories."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [
            d for d in dirnames if not d.startswith(".") and not (Path(dirpath) / d).is_symlink()
        ]
        for fn in filenames:
            if not fn.startswith(".") and browser._is_video_filename(fn):
                yield Path(dirpath) / fn


def _local_candidates(matches: Callable[[str], bool]) -> dict[str, dict[str, Any]]:
    download_dir = ftp._download_dir().resolve()
    found: dict[str, dict[str, Any]] = {}
    for root in browser._load_roots():
        try:
            root_resolved = root.resolve()
        except OSError:
            continue
        for path in _walk_videos(root_resolved):
            fn = path.name
            known = found.get(fn.casefold())
            if (known and not known["partial"]) or not matches(fn):
                continue
            # Symlinked files are kept, as mpv's name resolution plays them.
            if not path.is_file():
                continue
            entry = _local_entry(path, download_dir)
            # A complete copy wins over a partial download of the same name,
            # whichever the walk reaches first, so it is never downloaded again.
            if known is None or not entry["partial"]:
                found[fn.casefold()] = entry
    return found


def _local_entry(path: Path, download_dir: Path) -> dict[str, Any]:
    entry = {"name": path.name, "local": True, "partial": False, "remote_path": None}
    if path.parent.resolve() != download_dir:
        return entry
    marker = ftp._incomplete_marker(path)
    if not marker.exists():
        return entry
    remote = ftp._marker_remote(marker)
    entry["partial"] = True
    entry["remote_path"] = ftp._download_key(remote) if remote else None
    return entry


def _merge_remote(
    found: dict[str, dict[str, Any]], matches: Callable[[str], bool], hits: list[dict]
) -> None:
    for hit in hits:
        fn = hit.get("name") or ""
        if not browser._is_video_filename(fn) or not matches(fn):
            continue
        entry = found.get(fn.casefold())
        if entry is None:
            found[fn.casefold()] = {
                "name": fn,
                "local": False,
                "partial": False,
                "remote_path": hit.get("path"),
            }
        elif entry["remote_path"] is None:
            entry["remote_path"] = hit.get("path")


def _order(candidate: dict[str, Any]) -> tuple[int, str]:
    if candidate["exact"]:
        group = 0
    elif candidate["partial"]:
        group = 2
    elif candidate["local"]:
        group = 1
    else:
        group = 3
    return group, candidate["name"].casefold()


def _query_and_matcher(name: str, wanted: str) -> tuple[str, Callable[[str], bool]]:
    """The remote search query for `name` and the predicate that file names must satisfy."""
    identity = _episode_identity(name)
    if identity is None:
        return name, lambda fn: fn.casefold() == wanted
    key, title = identity

    def matches(fn: str) -> bool:
        return _prefilter(key, fn) and episode_key(fn) == key

    query = _search_query(name) if key.episode is not None else title
    return query, matches


def find_episode_candidates(name: str) -> dict[str, Any]:
    name = _basename(name)
    if not name:
        return {"ok": False, "error": "name_required"}
    if not parse.ANIPARSE_AVAILABLE:
        return {"ok": False, "error": "parser_unavailable"}
    wanted = name.casefold()
    query, matches = _query_and_matcher(name, wanted)

    found = _local_candidates(matches)
    remote_error = None
    search = ftp.unified_search(query)
    if search.get("ok"):
        _merge_remote(found, matches, search.get("results") or [])
    else:
        remote_error = search.get("message") or search.get("error")

    candidates = [
        {
            "name": c["name"],
            "exact": c["name"].casefold() == wanted,
            "local": c["local"],
            "partial": c["partial"],
            "remote_path": c["remote_path"],
        }
        for c in found.values()
    ]
    candidates.sort(key=_order)
    return {
        "ok": True,
        "name": name,
        "query": query,
        "candidates": candidates,
        "remote_error": remote_error,
    }


def register_episode_candidates(app: Flask) -> None:
    @app.get("/api/media/episode-candidates")
    def episode_candidates():
        result = find_episode_candidates(request.args.get("name") or "")
        status = 400 if result.get("error") == "name_required" else 200
        return jsonify(result), status

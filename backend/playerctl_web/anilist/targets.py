"""The single path from a playlist source to its AniList show and progress target.

A source is a playlist entry as played: a file name, a path or a URL.
Every consumer that pairs a source with AniList (the watch tracker, playlist
rows, marking episodes watched, next-episode lookups) goes through here:

1. The series match: the user's manual mapping for ``series_query(source)``,
   the season- and year-aware series key of ``overrides.series_key``,
   else the automatic resolution of that key.
2. The episode, parsed from the source by ``episode_of``.
3. The progress target: the series match and the episode passed through the
   anime-relations redirect, exactly once, by ``progress_target``.
   A multi-cour release numbered continuously (``S2 E17``) lands on the
   AniList entry and episode that the episode belongs to.

Clients send sources, never titles or media ids to be redirected: a title
derived elsewhere can disagree with the key that manual mappings use, and a
media id that is already a redirect target must not be redirected again.

Sources on yt-dlp hosts are never AniList episodes and never reach AniList.

There is no cache of per-source results. Every step is cached already
(aniparse, the mappings, the resolver's memory and persistent catalog, the
relation rules), and a second cache would need invalidating on every mapping
change, cache flush, miss reset and relation reload.
"""

from __future__ import annotations

import logging
import re
import urllib.parse
from dataclasses import dataclass
from typing import Any

from playerctl_web.anilist import overrides as anilist_overrides
from playerctl_web.anilist import relations as anime_relations
from playerctl_web.anilist import resolve as anilist_resolve
from playerctl_web.media import parse as _parse_media
from playerctl_web.media import resolve_title

logger = logging.getLogger(__name__)

UNMATCHED_MODE = "unmatched"
MAX_SOURCE_LENGTH = 1000


@dataclass(frozen=True)
class ProgressTarget:
    series_id: int
    media_id: int
    episode: int


def unmatched() -> dict[str, Any]:
    return {"id": None, "mode": UNMATCHED_MODE, "title": None, "url": None, "coverImage": None}


def is_unmatchable(source: str) -> bool:
    """True for URLs on yt-dlp hosts, which never are AniList episodes."""
    try:
        parsed = urllib.parse.urlparse(source)
    except ValueError:
        # A file name such as `https://[Kumo] x.mkv` reads as a bad IPv6 netloc.
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    return resolve_title._host_allowed(parsed.hostname or "")


def series_query(source: str) -> str:
    """The season- and year-aware series key that resolves ``source``; '' for none."""
    if is_unmatchable(source):
        return ""
    return anilist_overrides.series_key(source)


def match_source(source: str) -> dict[str, Any]:
    """The series match of ``source`` in the shape of ``resolve._resolve``."""
    query = series_query(source)
    if not query:
        return unmatched()
    return anilist_overrides.get_override(query) or anilist_resolve._resolve(query)


def match_sources(sources: list[str]) -> dict[str, dict[str, Any]]:
    """``match_source`` for many sources, with one batched lookup of the unmapped ones.

    Sources AniList could not be asked about yet come back in the deferred
    shape of ``resolve.resolve_many``.
    """
    queries = {source: series_query(source) for source in sources}
    mapped: dict[str, dict[str, Any]] = {}
    pending: list[str] = []
    for query in dict.fromkeys(queries.values()):
        if not query:
            continue
        override = anilist_overrides.get_override(query)
        if override is not None:
            mapped[query] = override
        else:
            pending.append(query)
    resolved = anilist_resolve.resolve_many(pending) if pending else {}

    results: dict[str, dict[str, Any]] = {}
    for source, query in queries.items():
        if not query:
            results[source] = unmatched()
        elif query in mapped:
            results[source] = mapped[query]
        else:
            results[source] = resolved.get(query) or anilist_resolve._deferred_result(query)
    return results


def progress_target(match: dict[str, Any], episode: int | None) -> ProgressTarget | None:
    """Where watching ``episode`` of the series ``match`` counts as progress.

    Applies the anime-relations redirect, so ``match`` must be a series match
    and never a media id that already is a target.
    None without an id or episode, and when the redirect fails:
    the un-redirected series could be the wrong show to write progress to.
    """
    series_id = match.get("id")
    if not isinstance(series_id, int) or isinstance(series_id, bool):
        return None
    if episode is None or episode < 1:
        return None
    try:
        media_id, target_episode = anime_relations.redirect(series_id, episode)
    except Exception as e:
        logger.warning("anime-relations redirect of %s ep %s failed: %s", series_id, episode, e)
        return None
    return ProgressTarget(series_id, media_id, target_episode)


def _basename(path: str) -> str:
    path = (path or "").replace("\\", "/").rstrip("/")
    return path.split("/")[-1] if path else ""


def _aniparse_dict(name: str) -> dict[str, Any] | None:
    """Use server aniparse (same as /api/parse_media) when available."""
    try:
        base = _basename(name)
        if not base:
            return None
        if not getattr(_parse_media, "ANIPARSE_AVAILABLE", False):
            return None
        return _parse_media._parse_cached(base)
    except Exception:
        return None


def _aniparse_first_series(parsed: dict[str, Any]) -> dict[str, Any] | None:
    """Return the first entry of the nested ``series`` list of newer aniparse output."""
    series = parsed.get("series")
    if isinstance(series, list) and series and isinstance(series[0], dict):
        return series[0]
    return None


def _aniparse_series_episode(parsed: dict[str, Any]) -> int | None:
    s0 = _aniparse_first_series(parsed)
    episodes = s0.get("episode") if s0 else None
    if not isinstance(episodes, list) or not episodes or not isinstance(episodes[0], dict):
        return None
    n = episodes[0].get("number")
    if isinstance(n, int) and n >= 1:
        return n
    return None


def episode_of(source: str) -> int | None:
    """The episode number of a source; None when there is none or ``is_unmatchable(source)``."""
    if is_unmatchable(source):
        return None
    parsed = _aniparse_dict(source)
    if parsed:
        episode = _aniparse_series_episode(parsed)
        if episode is not None:
            return episode
        for key in ("episode_number", "episode", "episodes"):
            val = parsed.get(key)
            if isinstance(val, (int, float)) and int(val) >= 1:
                return int(val)
            if isinstance(val, str) and val.strip().isdigit():
                n = int(val.strip())
                if n >= 1:
                    return n
            if isinstance(val, list) and val:
                try:
                    n = int(val[0])
                    if n >= 1:
                        return n
                except (TypeError, ValueError):
                    pass
    # Minimal fallback when aniparse is unavailable
    stem = re.sub(r"\.[^.]+$", "", _basename(source))
    m = re.search(r"(?:^|[\s._-])(\d{1,4})v\d+\b", stem, re.I)
    if not m:
        m = re.search(r"[Ss]\d{1,2}[EeXx](\d{1,4})", stem)
    if not m:
        m = re.search(
            r"(?:^|[^a-zA-Z0-9])(?:E|EP|Episode[\s._-]*)(\d{1,4})(?:[^a-zA-Z0-9]|$)",
            stem,
            re.I,
        )
    if not m:
        m = re.search(r"(?:^|[\s._-])(\d{2,3})$", stem)
    if m:
        n = int(m.group(1))
        if n not in (480, 720, 1080, 2160) and 1 <= n <= 9999:
            return n
    return None

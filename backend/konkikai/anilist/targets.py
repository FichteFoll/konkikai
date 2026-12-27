"""The single path from a playlist source to its AniList show and progress target.

A source is a playlist entry as played: a file name, a path or a URL.
Every consumer that pairs a source with AniList (the watch tracker, playlist
rows, marking episodes watched, next-episode lookups) goes through here:

1. The series match: the user's manual mapping for ``mapping_key(source)``,
   the season- and year-aware series key of ``overrides.series_key``
   and, for a link to a video site, the channel or video it applies to,
   else the automatic resolution of that key, for anything but such a link.
2. The episode, parsed from the source by ``episode_of``.
3. The progress target: the series match and the episode passed through the
   anime-relations redirect, exactly once, by ``progress_target``.
   A multi-cour release numbered continuously (``S2 E17``) lands on the
   AniList entry and episode that the episode belongs to.

Clients send sources, never titles or media ids to be redirected: a title
derived elsewhere can disagree with the key that manual mappings use, and a
media id that is already a redirect target must not be redirected again.

Links to video sites are never matched automatically,
and one that is not matched by hand never reaches AniList.
Their series and episode are read from the looked-up title of the video,
and count only when the user has mapped that series on that channel:
a title such as "Frieren Episode 5 Reaction" does not tell a reaction from an episode.

There is no cache of per-source results. Every step is cached already
(aniparse, the mappings, the resolver's memory and persistent catalog, the
relation rules), and a second cache would need invalidating on every mapping
change, cache flush, miss reset and relation reload.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from konkikai.anilist import overrides as anilist_overrides
from konkikai.anilist import relations as anime_relations
from konkikai.anilist import resolve as anilist_resolve
from konkikai.media import parse as _parse_media
from konkikai.media import resolve_title
from konkikai.media.resolve_title import LinkInfo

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


@dataclass(frozen=True)
class MappingKey:
    """What a manual mapping of a source is stored under.

    One value, so that the series key of a link is never used without its scope,
    which would make it the key of a file.
    """

    query: str
    # Of a video link with a known title
    link: LinkInfo | None = None

    @property
    def scope(self) -> str:
        return self.link.scope if self.link else ""


def is_video_link(source: str) -> bool:
    """True for links to video sites, which the playlist does not parse either."""
    return resolve_title.is_platform_url(source)


def mapping_key(source: str) -> MappingKey:
    """The series key of ``source`` and the scope its manual mapping applies in.

    The query is '' for none, as for a video link whose title is not known.
    """
    if not is_video_link(source):
        return MappingKey(anilist_overrides.series_key(source))
    info = resolve_title.link_info(source)
    return _link_key(info) if info else MappingKey("")


def _link_key(info: LinkInfo) -> MappingKey:
    name = _parse_media.link_name(info.title)
    return MappingKey(anilist_overrides.series_key(name, is_name=True), info)


def series_query(source: str) -> str:
    """The season- and year-aware series key that resolves ``source``; '' for none."""
    return mapping_key(source).query


def mapping_of(source: str) -> dict[str, Any] | None:
    """The manual mapping that applies to ``source``, if any."""
    return _mapping_under(mapping_key(source))


def _mapping_under(key: MappingKey) -> dict[str, Any] | None:
    return anilist_overrides.get_override(key.query, scope=key.scope)


def _names_media(mapping: dict[str, Any] | None) -> bool:
    return mapping is not None and mapping["id"] is not None


def is_unmatchable(source: str) -> bool:
    """True for links to video sites that are not matched by hand, which never are AniList episodes."""
    return is_video_link(source) and not _names_media(mapping_of(source))


def match_source(source: str) -> dict[str, Any]:
    """The series match of ``source`` in the shape of ``resolve._resolve``."""
    if is_video_link(source):
        return mapping_of(source) or unmatched()
    query = series_query(source)
    if not query:
        return unmatched()
    return anilist_overrides.get_override(query) or anilist_resolve._resolve(query)


def match_sources(sources: list[str]) -> dict[str, dict[str, Any]]:
    """``match_source`` for many sources, with one batched lookup of the unmapped ones.

    Sources AniList could not be asked about yet come back in the deferred
    shape of ``resolve.resolve_many``.
    """
    # Links are answered apart, as the queries below are the ones of files:
    # a link would get the match of a file of the same series.
    links = {
        source: mapping_of(source) or unmatched() for source in sources if is_video_link(source)
    }
    queries = {source: series_query(source) for source in sources if source not in links}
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

    results = links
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


def episode_of(source: str) -> int | None:
    """The episode number of a source; None when there is none or ``is_unmatchable(source)``.

    With aniparse, this is the episode the playlist shows (`parse.episode_number`),
    so progress is never written for an episode the row does not show.
    """
    if is_video_link(source):
        info = resolve_title.link_info(source)
        return link_episode(info) if info else None
    if _parse_media.ANIPARSE_AVAILABLE:
        return _parse_media.episode_number(source)
    return _regex_episode(_parse_media.file_stem(source))


def link_episode(info: LinkInfo) -> int | None:
    """The episode number in the title of a video link; None unless the link is matched by hand."""
    if not _names_media(_mapping_under(_link_key(info))):
        return None
    name = _parse_media.link_name(info.title)
    if _parse_media.ANIPARSE_AVAILABLE:
        return _parse_media.regular_episode(_parse_media._parse_cached(name))
    return _regex_episode(name)


def _regex_episode(stem: str) -> int | None:
    """A rough episode reading for installs without aniparse."""
    m = re.search(r"(?:^|[\s._-])(\d{1,4})v\d+\b", stem, re.IGNORECASE)
    if not m:
        m = re.search(r"[Ss]\d{1,2}[EeXx](\d{1,4})", stem)
    if not m:
        m = re.search(
            r"(?:^|[^a-zA-Z0-9])(?:E|EP|Episode[\s._-]*)(\d{1,4})(?:[^a-zA-Z0-9]|$)",
            stem,
            re.IGNORECASE,
        )
    if not m:
        m = re.search(r"(?:^|[\s._-])(\d{2,3})$", stem)
    if m:
        n = int(m.group(1))
        if n not in {480, 720, 1080, 2160} and 1 <= n <= 9999:
            return n
    return None

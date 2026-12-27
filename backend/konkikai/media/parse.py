"""
Reads release file names with aniparse, after the file name rules.

The user's file name rules (`name_rules`) rewrite every name before aniparse sees it,
and aniparse gets the configured series titles (`series_titles`) with the rewritten name.
When that finds no episode, the name is parsed again with the titles of the AniList catalog
added, and that result is used if it has an episode;
the playlist's displays stay keyed by the original entry.

The backend builds the display fields (`display_of`) from the same parse result
as `episode_number`, so the UI shows what everything else reads.
`display` carries the kind of a special episode (NCOP, SP 1, Episode 12.5),
and a special never gets an episode (`is_special`).
The playlist payload carries `display_of` per entry (`playlist_displays`),
and the looked-up title (`resolve_title`) for links to video sites.
Their URLs are never parsed, and their titles (`link_name`) only for a match by hand.
A direct link on a trusted domain is read by the file name its server sends, once that is known.
"""

from __future__ import annotations

import contextlib
import logging
import re
import threading
from functools import lru_cache
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import unquote, urlsplit

from konkikai.logutil import rate_limit
from konkikai.media import name_rules, resolve_title, series_titles
from konkikai.syncplay import playlist_markers

logger = logging.getLogger(__name__)

try:
    import aniparse as _aniparse

    ANIPARSE_AVAILABLE = True
except ImportError:  # pragma: no cover
    _aniparse = None  # type: ignore[assignment]
    ANIPARSE_AVAILABLE = False


def file_name(raw: str) -> str:
    """The decoded file name of a path or URL; never feed a full URL to aniparse.

    For a direct link that is the name its server sends (`resolve_title.header_name`), once known,
    and the last segment of the URL's path until then. Asking for it queues its lookup.
    Every reading of a playlist entry goes through this, so they all see the same name.
    """
    raw = (raw or "").strip()
    if (name := resolve_title.header_name(raw)) is not None:
        # Neither a path nor encoded any more
        return name
    # `urlsplit` rejects a name such as `https://[Group] Show - 05.mkv`, which is kept whole.
    if "://" in raw:
        with contextlib.suppress(ValueError):
            raw = urlsplit(raw).path
    # Separators are replaced before decoding, so an encoded `\` stays part of the name.
    return PurePosixPath(unquote(raw.replace("\\", "/"))).name


def file_stem(raw: str) -> str:
    """The `file_name` without its extension."""
    return re.sub(r"\.[^.]+$", "", file_name(raw))


_CUT_NUMBER = re.compile(r"(?:\d+-)?\d+(?=(?:\.{3}|\u2026)$)")


def link_name(title: str) -> str:
    """The name to parse for the title of a video link, which is no path like a file's.

    yt-dlp cuts long titles, possibly inside the episode number,
    so digits right before a final ellipsis are dropped: `Episode 1...` may be episode 12.
    The start of a range goes with them, as `Episodes 5-1...` is not episode 5.
    """
    return _CUT_NUMBER.sub("", title)


def revision() -> int:
    """Changes whenever a parse result can change: with the rules, the configured or derived titles.

    The link title settings count as well,
    since their hosts decide which entries are parsed and matched to AniList,
    and so do the file names of direct links, which are read instead of their URLs.
    Each part only grows, so their sum changes whenever one of them does.
    """
    return name_rules.revision() + series_titles.revision() + resolve_title.revision()


# One aniparse instance per revision of the configured titles, built on demand:
# indexing the titles happens once per instance, not per parse.
# aniparse's own `parse()` shares one instance across calls as well.
_parser_lock = threading.Lock()
_parser: tuple[int, Any] | None = None


def _parser_for(rev: int) -> Any:
    """The parser of the configured titles of `rev`, or of newer ones if they changed since."""
    global _parser
    with _parser_lock:
        if _parser is None or _parser[0] != rev:
            current_rev, titles = series_titles.configured()
            _parser = (current_rev, _aniparse.Aniparse(titles=list(titles) or None))
        return _parser[1]


# The parser of the configured and the derived titles, for names without an episode.
# It is built outside `_fallback_lock`, as reading the derived titles calls into the catalog,
# whose lock may be held by a caller of `_parse_cached`; two threads may build one at once.
_fallback_lock = threading.Lock()
_fallback_parser: tuple[tuple[int, int], Any] | None = None


def _fallback_parser_for(rev: int, derived_rev: int) -> Any:
    """The fallback parser of these revisions, or of newer titles if they changed since."""
    global _fallback_parser
    with _fallback_lock:
        if _fallback_parser is not None and _fallback_parser[0] == (rev, derived_rev):
            return _fallback_parser[1]
    current_rev, titles = series_titles.configured()
    current_derived_rev, derived = series_titles.derived()
    parser = _aniparse.Aniparse(titles=[*titles, *derived])
    with _fallback_lock:
        _fallback_parser = ((current_rev, current_derived_rev), parser)
    return parser


def _parse_cached(name: str) -> dict[str, Any] | None:
    """Parse `name` after the file name rules with the configured series titles.

    Only when that finds no episode, the titles of the AniList catalog are added,
    and that result is used if it has an episode,
    so they never change a name that has one.
    Cached by the rewritten name and the revisions of the titles.
    """
    rewritten = name_rules.apply(name)
    rev, _ = series_titles.configured()
    parsed = _parse_name(rewritten, rev)
    if not ANIPARSE_AVAILABLE or not rewritten or _first_episode(parsed) is not None:
        return parsed
    derived_rev, derived = series_titles.derived()
    if not derived:
        return parsed
    fallback = _parse_fallback(rewritten, rev, derived_rev)
    return fallback if _first_episode(fallback) is not None else parsed


@lru_cache(maxsize=2048)
def _parse_name(name: str, rev: int) -> dict[str, Any] | None:
    if not ANIPARSE_AVAILABLE or not name:
        return None
    return _parse_with(_parser_for(rev), name)


@lru_cache(maxsize=2048)
def _parse_fallback(name: str, rev: int, derived_rev: int) -> dict[str, Any] | None:
    """The parse with the derived titles added; `None` when their parser cannot be built."""
    try:
        parser = _fallback_parser_for(rev, derived_rev)
    except Exception as e:
        rate_limit.warning(
            "aniparse-fallback", "aniparse rejected the derived series titles: %s", e, logger=logger
        )
        return None
    return _parse_with(parser, name)


def _parse_with(parser: Any, name: str) -> dict[str, Any] | None:
    try:
        result = parser.parse(name)
        if result is None:
            return None
        if hasattr(result, "to_dict"):
            return result.to_dict()  # type: ignore[no-any-return]
        if isinstance(result, dict):
            return result
        if hasattr(result, "__dict__"):
            return dict(result.__dict__)
    except Exception as e:
        rate_limit.warning("aniparse", "aniparse failed for %r: %s", name, e, logger=logger)
    return None


def episode_number(name: str) -> int | None:
    """The regular episode aniparse reads from the first series of a file name, if any."""
    return regular_episode(_parse_cached(file_name(name)))


def regular_episode(parsed: dict[str, Any] | None) -> int | None:
    """The first episode number of the first series, `None` for a special."""
    if is_special(parsed):
        return None
    return _first_episode(parsed)


def _first_episode(parsed: dict[str, Any] | None) -> int | None:
    """The first episode number of the first series of a parse result when it is a whole number from 1."""
    number = _raw_episode(_first_series(parsed))
    if number is None or number < 1:
        return None
    if isinstance(number, float):
        return int(number) if number.is_integer() else None
    return number


def _raw_episode(series: dict[str, Any]) -> int | float | None:
    return _number((_first_entry(series, "episode") or {}).get("number"))


def _number(value: Any) -> int | float | None:
    """`value` if it is a number; a bool is an int in Python, but never a number here."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return value


def _content_type(series: dict[str, Any]) -> tuple[str, int | float | None] | None:
    """The identifier and own number of the first content type (NCOP, NCED 2, Preview 5), if any."""
    entry = _first_entry(series, "content_type") or {}
    identifier = _stripped(entry.get("identifier"))
    if identifier is None:
        return None
    return identifier, _number(entry.get("number"))


def _type(series: dict[str, Any]) -> str | None:
    value = _stripped(series.get("type"))
    return value.lower() if value else None


_TYPE_LABELS = {"sp": "SP", "special": "Special", "ova": "OVA", "oad": "OAD", "ona": "ONA"}


def is_special(parsed: dict[str, Any] | None) -> bool:
    """Whether a parse result is a special episode, which never counts as an episode of its series.

    That is an `sp` or `special` type, a content type such as NCOP without a whole episode,
    or an episode number that is not a whole number from 1, such as 0 or 12.5.
    A content type next to a whole episode is a tag on a regular episode.
    """
    series = _first_series(parsed)
    if _type(series) in {"sp", "special"}:
        return True
    if _first_episode(parsed) is not None:
        return False
    return _content_type(series) is not None or _raw_episode(series) is not None


def episode_kind(parsed: dict[str, Any] | None) -> str | None:
    """The kind of a special or of an OVA, OAD or ONA file, such as `NCED 2` or `SP 1`.

    `None` for a regular episode, also for one tagged with a content type.
    """
    series = _first_series(parsed)
    kind = _type(series)
    raw = _raw_episode(series)
    if kind in {"sp", "special"}:
        return _labelled(_TYPE_LABELS[kind], raw)
    type_label = _TYPE_LABELS[kind] if kind in {"ova", "oad", "ona"} else None
    if _first_episode(parsed) is not None:
        return type_label
    content_type = _content_type(series)
    if content_type is not None:
        return _labelled(*content_type)
    if raw is not None:
        return _labelled(type_label or "Episode", raw)
    return type_label


def _tag(parsed: dict[str, Any] | None) -> str | None:
    """The content type of a regular episode, such as `NCOP` of `03 (NCOP)`."""
    content_type = _content_type(_first_series(parsed))
    if content_type is None or _first_episode(parsed) is None:
        return None
    return content_type[0]


def _labelled(label: str, number: float | None) -> str:
    if number is None:
        return label
    if isinstance(number, float) and number.is_integer():
        number = int(number)
    return f"{label} {number}"


def display_of(parsed: dict[str, Any] | None) -> dict[str, Any] | None:
    """The fields the UI shows for a parse result, or `None` when it has nothing to show.

    The title is the series title with its year and a season from 2 on,
    as aniparse splits "Pocket Monsters (2023)" into title and year,
    and the year tells remakes apart, as AniList names those entries.
    The episode is the one `episode_number` reads, so the label matches the AniList progress;
    a special has none.
    The kind names a special (`episode_kind`), the type of an OVA, OAD or ONA file,
    or the tag of a regular episode, such as `NCOP` of `03 (NCOP)`.
    """
    series = _first_series(parsed)
    episode = _first_entry(series, "episode") or {}
    series_title = _stripped(series.get("title"))
    episode_title = _stripped(episode.get("title"))
    number = regular_episode(parsed)
    kind = episode_kind(parsed) or _tag(parsed)
    if not series_title and not episode_title and number is None and kind is None:
        return None
    year = _first_int(series, "year")
    title = full_series_title(parsed)
    if episode_title in {series_title, title}:
        episode_title = None
    return {
        "title": title,
        "episode": number,
        "episodeTitle": episode_title,
        "year": year,
        "kind": kind,
    }


def season_of(parsed: dict[str, Any] | None) -> int | None:
    """The season aniparse reads from the first series of a parse result, if any."""
    return _first_int(_first_series(parsed), "season")


def full_series_title(parsed: dict[str, Any] | None, season: int | None = None) -> str | None:
    """The series title of a parse result with its year and its season from 2 on, as AniList names them.

    `season` stands in for the season when aniparse read none.
    """
    series = _first_series(parsed)
    title = _stripped(series.get("title"))
    if not title:
        return None
    return _with_season(_with_year(title, _first_int(series, "year")), season_of(parsed) or season)


def playlist_displays(entries: list[str]) -> dict[str, dict[str, Any] | None]:
    """The display fields of the playlist entries, keyed by entry.

    Markers have no key, links to video sites have the fields of `_link_display`,
    and other links those of `_direct_link_display`.
    """
    return {
        entry: _entry_display(entry) for entry in entries if not playlist_markers.is_marker(entry)
    }


def _entry_display(entry: str) -> dict[str, Any] | None:
    if resolve_title.is_platform_url(entry):
        return _link_display(entry)
    if "://" in entry:
        return _direct_link_display(entry)
    return display_of(_parse_cached(file_name(entry)))


_NO_DISPLAY = dict.fromkeys(("title", "episode", "episodeTitle", "year", "kind"))


def _direct_link_display(link: str) -> dict[str, Any]:
    """The display fields of a link that is read by a file name, together with that name.

    The UI cannot tell the name from the link, as its server may have sent another one.
    """
    name = file_name(link)
    return {**(display_of(_parse_cached(name)) or _NO_DISPLAY), "fileName": name}


def _link_display(link: str) -> dict[str, Any]:
    """The display fields of a link to a video site, which is never parsed as a file name.

    The title is the video's own, but the series title for an episode of a link
    that is matched to AniList by hand; no other link has an episode.
    `titleResolved` is false while `title` is a placeholder;
    asking for the title queues its lookup and never waits for it.
    """
    from konkikai.anilist import targets

    info = resolve_title.link_info(link)
    episode = targets.link_episode(info) if info else None
    title = info.title if info else resolve_title.placeholder_title(link)
    if info and episode is not None:
        title = full_series_title(_parse_cached(link_name(info.title))) or title
    return {
        "title": title,
        "episode": episode,
        "episodeTitle": None,
        "year": None,
        "kind": None,
        "videoLink": True,
        "titleResolved": info is not None,
        "channel": info.channel if info else None,
    }


def _first_series(parsed: dict[str, Any] | None) -> dict[str, Any]:
    series = (parsed or {}).get("series")
    if not isinstance(series, list) or not series or not isinstance(series[0], dict):
        return {}
    return series[0]


def _first_entry(series: dict[str, Any], key: str) -> dict[str, Any] | None:
    entries = series.get(key)
    if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
        return None
    return entries[0]


def _first_int(series: dict[str, Any], key: str) -> int | None:
    """The number of the first `key` entry; a bool is an int in Python, but never a number here."""
    number = (_first_entry(series, key) or {}).get("number")
    if not isinstance(number, int) or isinstance(number, bool):
        return None
    return number


def _stripped(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _with_year(title: str, year: int | None) -> str:
    return title if year is None else f"{title} ({year})"


_ENDS_WITH_SEASON = re.compile(r"\bS\d+\s*$", re.IGNORECASE)


def _with_season(title: str, season: int | None) -> str:
    if season is None or season <= 1 or _ENDS_WITH_SEASON.search(title):
        return title
    return f"{title} S{season}"

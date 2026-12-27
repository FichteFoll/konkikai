"""
Titles and thumbnail URLs of links to video sites, looked up with `yt-dlp -J --no-download`,
and file names of direct links, asked from their servers (`content_disposition`).

Only `http` and `https` links on the listed hosts reach yt-dlp,
and only servers on the domains of `syncplay.trusted_domains` are asked for a file name.
A link to a video site is never a direct link.
Local paths and other URLs are never looked up, and nothing is while the lookup is off.

`link_info`, `thumbnail_url` and `header_name` never wait:
they answer what is known and queue a lookup of an unknown link.
A few daemon threads work through the queue,
and each title, thumbnail or name they find marks the event topics that depend on it.
What they find is also kept in `link_titles.json` in the cache directory,
so a link seen before needs no lookup after a restart.

The settings are `media.resolve_link_titles` and `media.link_title_hosts` in `config.toml`.
They are loaded from the file on first use and replaced by `save`,
so hand edits of the file take effect on the next start.
The trusted domains are read from the file on every use.
"""

from __future__ import annotations

import contextlib
import json
import logging
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlsplit

from konkikai import config, paths, winproc
from konkikai.media import content_disposition, yt_dlp
from konkikai.syncplay import trusted_domains
from konkikai.web import events

logger = logging.getLogger(__name__)

_HOST_NAME = re.compile(r"[\w-]+(\.[\w-]+)+")


@dataclass(frozen=True)
class Settings:
    enabled: bool
    hosts: tuple[str, ...]


def _validated_host(host: str) -> str:
    """The host in lower case without `www.`; raises `ValueError` for anything but a host name."""
    name = host.lower().removeprefix("www.")
    if not _HOST_NAME.fullmatch(name):
        raise ValueError(f'"{host}" is not a host name such as youtube.com')
    return name


def _cleaned(hosts: list[str]) -> list[str]:
    return [host.strip() for host in hosts if host.strip()]


def _validated(hosts: list[str]) -> list[str]:
    """The valid hosts without duplicates; an invalid one raises with its position."""
    valid = []
    for n, host in enumerate(_cleaned(hosts), start=1):
        try:
            valid.append(_validated_host(host))
        except ValueError as exc:
            raise ValueError(f"link title host {n}: {exc}") from None
    return list(dict.fromkeys(valid))


def _usable(hosts: list[str]) -> list[str]:
    """The valid hosts of the file without duplicates, skipping the others."""
    valid = []
    for host in _cleaned(hosts):
        try:
            valid.append(_validated_host(host))
        except ValueError as exc:
            logger.warning("skipping link title host: %s", exc)
    return list(dict.fromkeys(valid))


# The revision and the settings are one immutable value, swapped under `_lock`.
# The revision starts at the clock in milliseconds, as in `name_rules`.
_lock = threading.Lock()
_loaded = False
_state: tuple[int, Settings] = (
    time.time_ns() // 1_000_000,
    Settings(enabled=False, hosts=config.DEFAULT_LINK_TITLE_HOSTS),
)


def _swap(new: Settings) -> None:
    """Install `new` with the next revision; the caller holds `_lock`."""
    global _state, _loaded
    _state = (_state[0] + 1, new)
    _loaded = True


def _settings_from_config() -> Settings:
    try:
        stored = config.read_link_titles()
    except (config.ConfigError, OSError) as exc:
        # Off rather than the default "on": the unreadable value may have been meant as "off".
        logger.warning("link title settings not loaded, titles are not looked up: %s", exc)
        return Settings(enabled=False, hosts=config.DEFAULT_LINK_TITLE_HOSTS)
    return Settings(enabled=stored["enabled"], hosts=tuple(_usable(stored["hosts"])))


def _load() -> None:
    with _lock:
        if _loaded:
            return
        _swap(_settings_from_config())


def _current() -> tuple[int, Settings]:
    if not _loaded:
        _load()
    return _state


def settings() -> Settings:
    """The installed settings; loads them first."""
    return _current()[1]


def revision() -> int:
    """Changes with the installed settings and with the file names of direct links.

    It loads the settings first, so it never changes unannounced.
    Both parts only grow, so their sum changes whenever one of them does.
    """
    return _current()[0] + _names_revision


def save(*, enabled: bool | None = None, hosts: list[str] | None = None) -> Settings:
    """Validate, store and install the given settings, keeping the others as the file has them.

    An invalid host or an unreadable file raises and writes nothing.
    Failures are forgotten, so that the new settings retry the lookups.
    """
    with _lock:
        valid = None if hosts is None else _validated(hosts)
        stored = config.read_link_titles()
        config.write_link_titles(enabled=enabled, hosts=valid)
        new = Settings(
            enabled=stored["enabled"] if enabled is None else enabled,
            hosts=tuple(_usable(stored["hosts"]) if valid is None else valid),
        )
        _swap(new)
    with _store_lock:
        _forget_failures()
    return new


def trusted_domains_changed() -> None:
    """Read direct links anew after `syncplay.trusted_domains` changed in the file.

    Failures are forgotten, as a refused redirect may lead to a trusted domain now.
    """
    global _names_revision
    with _store_lock:
        _names_revision += 1
        _forget_failures()


def _forget_failures() -> None:
    """Make failed lookups due again; the caller holds `_store_lock`."""
    for url, lookup in [item for item in _store.items() if item[1].failed]:
        if lookup.info is None:
            del _store[url]
        else:
            _store[url] = replace(lookup, retry_at=-math.inf)


def _matches(hostname: str, hosts: tuple[str, ...]) -> bool:
    """Whether `hostname` is one of `hosts` or a subdomain of one."""
    name = hostname.lower()
    return any(name == host or name.endswith("." + host) for host in hosts)


def is_platform_host(hostname: str) -> bool:
    """Whether a host is a video site: a default or a listed host, or a subdomain of one.

    This does not depend on whether titles are looked up, and the default hosts always count,
    so changing the settings never makes a YouTube link look like an episode to AniList.
    """
    return _matches(hostname, config.DEFAULT_LINK_TITLE_HOSTS + settings().hosts)


def _normalize_url(raw: str) -> str | None:
    raw = (raw or "").strip()
    if not raw.lower().startswith(("http://", "https://")):
        return None
    try:
        u = urlparse(raw)
        port = u.port
    except ValueError:
        return None
    if u.scheme not in {"http", "https"}:
        return None
    if not u.hostname or not is_platform_host(u.hostname):
        return None
    # Drop credentials if present
    netloc = u.hostname
    if port:
        netloc = f"{netloc}:{port}"
    return f"{u.scheme}://{netloc}{u.path or ''}{('?' + u.query) if u.query else ''}"


def is_platform_url(raw: str) -> bool:
    """Whether an entry is a link to a video site, see `is_platform_host`.

    Only the host counts: a malformed link that yt-dlp never gets is no file name either.
    """
    try:
        url = urlparse((raw or "").strip())
    except ValueError:
        # A file name such as `https://[Kumo] x.mkv` reads as a bad IPv6 netloc.
        return False
    return url.scheme in {"http", "https"} and is_platform_host(url.hostname or "")


def is_resolvable(raw: str) -> bool:
    """Whether the title of an entry may be looked up: a link on a listed host, while that is on."""
    return _resolvable_url(raw) is not None


def _resolvable_url(raw: str) -> str | None:
    """The normalized URL of an entry whose title may be looked up, else `None`."""
    current = settings()
    if not current.enabled:
        return None
    url = _normalize_url(raw)
    if url is None or not _matches(_hostname(url), current.hosts):
        return None
    return url


def _direct_url(raw: str) -> str | None:
    """The URL to ask for the file name of a direct link, `None` for any other entry.

    A direct link is on a trusted domain and not on a video site, while the lookup is on.
    The list of domains counts also while "Only switch to trusted domains" is off.
    """
    if not settings().enabled or is_platform_url(raw):
        return None
    try:
        # Not `urlparse`, which splits a file name such as `Steins;Gate - 01.mkv` at the `;`.
        parts = urlsplit(raw.strip())
        # Reading the port raises when it is invalid.
        if parts.scheme not in {"http", "https"} or parts.port == 0:
            return None
        domains = config.read_trusted_domains()["domains"]
    except ValueError, OSError:
        # `config.ConfigError` is a `ValueError`.
        return None
    # Drop credentials if present
    url = parts._replace(netloc=parts.netloc.rpartition("@")[2], fragment="").geturl()
    return url if trusted_domains.is_trusted(url, only_trusted=True, domains=domains) else None


def _hostname(url: str) -> str:
    return urlparse(url).hostname or ""


@dataclass(frozen=True)
class _Site:
    label: str
    key: str
    hosts: tuple[str, ...]


_YOUTUBE = _Site("YouTube", "youtube", ("youtube.com", "youtube-nocookie.com", "youtu.be"))
_VIMEO = _Site("Vimeo", "vimeo", ("vimeo.com",))
_X = _Site("X", "x", ("x.com", "twitter.com"))
_REDDIT = _Site("Reddit", "reddit", ("reddit.com", "redd.it"))


def _site_of(hostname: str) -> _Site:
    """The site a host belongs to; a host without special rules is a site of its own."""
    for site in (_YOUTUBE, _VIMEO, _X, _REDDIT):
        if _matches(hostname, site.hosts):
            return site
    name = hostname.removeprefix("www.")
    return _Site(name, name, (name,))


def placeholder_title(raw: str) -> str:
    """What to show for a link to a video site until its title is known."""
    return f"{_site_of(_hostname(raw.strip())).label} video"


@dataclass(frozen=True)
class LinkInfo:
    """What yt-dlp says about a link.

    `scope` identifies the channel, or the single video when the channel is not known for sure:
    `link:<site>:channel:<id>`, `link:<site>:video:<id>` or `link:url:<url>`.
    `channel` is the name to show, `None` exactly when the scope is a single video.
    """

    title: str
    scope: str
    channel: str | None


@dataclass(frozen=True)
class HeaderName:
    """The file name the server of a direct link sends."""

    name: str


_YOUTUBE_CHANNEL_ID = re.compile(r"UC[\w-]{22}", re.ASCII)
_X_USER_ID = re.compile(r"[0-9]+")
_LIVE_DATE = re.compile(r" \d{4}-\d{2}-\d{2} \d{2}:\d{2}$")


def _text(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _title(data: dict[str, Any], site: _Site) -> str | None:
    # yt-dlp cuts the `title` of a Reddit post to 72 characters.
    title = (_text(data, "alt_title") if site is _REDDIT else None) or _text(data, "title")
    if title and data.get("is_live"):
        # yt-dlp appends the time of the lookup to the title of a running stream.
        return _LIVE_DATE.sub("", title)
    return title


def _channel_id(data: dict[str, Any], site: _Site) -> str | None:
    """The id of the channel a video belongs to, `None` unless it is known for sure.

    The host of the link decides which field that is, not yt-dlp's `extractor_key`:
    a YouTube video in a Reddit post is reported as `Youtube` with the subreddit as `channel_id`,
    and anyone can post to a subreddit.
    """
    if site is _YOUTUBE:
        channel_id = _text(data, "channel_id")
        return channel_id if _YOUTUBE_CHANNEL_ID.fullmatch(channel_id or "") else None
    if site is _X:
        # `uploader_id` is the screen name, which can change hands.
        channel_id = _text(data, "channel_id")
        return channel_id if _X_USER_ID.fullmatch(channel_id or "") else None
    if site is _VIMEO:
        # `channel_id` can be a curated channel such as `staffpicks`.
        return _text(data, "uploader_id")
    if site is _REDDIT:
        uploader = _text(data, "uploader")
        return None if uploader == "[deleted]" else uploader
    return _text(data, "uploader_id") or _text(data, "channel_id")


def _lookup_from(data: dict[str, Any], url: str) -> _Lookup | None:
    """The fields of yt-dlp's output, or of its first entry when the output has no title."""
    site = _site_of(_hostname(url))
    title = _title(data, site)
    if title is None:
        entries = data.get("entries")
        if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
            return None
        data = entries[0]
        title = _title(data, site)
        if title is None:
            return None
    live = data.get("live_status") in {"is_live", "is_upcoming"}
    info = _info_from(data, title, site, url)
    return _Lookup(info, time.time(), thumbnail=_thumbnail(data), live=live)


def _thumbnail(data: dict[str, Any]) -> str:
    """The URL of the thumbnail, of the first entry for a post with several videos, or `""`."""
    entries = data.get("entries")
    first = entries[0] if isinstance(entries, list) and entries else None
    for source in (data, first):
        url = _text(source, "thumbnail") if isinstance(source, dict) else None
        # ffmpeg opens it, and would read a local file as well.
        if url and url.lower().startswith(("http://", "https://")):
            return url
    return ""


def _info_from(data: dict[str, Any], title: str, site: _Site, url: str) -> LinkInfo:
    channel_id = _channel_id(data, site)
    if channel_id is None:
        video_id = _text(data, "id")
        scope = f"link:{site.key}:video:{video_id}" if video_id else f"link:url:{url}"
        return LinkInfo(title, scope, None)
    # The id of a Reddit author is the name; `channel` is the subreddit there.
    name = None if site is _REDDIT else _text(data, "channel") or _text(data, "uploader")
    return LinkInfo(title, f"link:{site.key}:channel:{channel_id}", name or channel_id)


class _TransientFailure(Exception):
    """A lookup failed in a way a later attempt may not (timeout, network)."""


def _run_yt_dlp(url: str) -> _Lookup | None:
    """Run yt-dlp for a normalized URL; `None` when it finds no title."""
    program = yt_dlp.find()
    # The search asks mpv and can take a while, in which the lookup may have been switched off.
    if program is None or not is_resolvable(url):
        raise _TransientFailure
    try:
        proc = winproc.run(
            [
                program,
                "-J",
                "--no-download",
                "--no-warnings",
                "--skip-download",
                "--no-playlist",
                url,
            ],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        raise _TransientFailure from e
    if proc.returncode != 0 or not proc.stdout.strip():
        raise _TransientFailure
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    return _lookup_from(data, url)


def _fetch_header_name(url: str) -> str | None:
    """Ask the server of a direct link for the file name; `None` when it names none."""
    try:
        return content_disposition.fetch_file_name(
            url, allows=lambda target: _direct_url(target) is not None
        )
    except content_disposition.LookupFailed as exc:
        logger.debug("no file name: %s", exc)
        raise _TransientFailure from exc


def _look_up_name(url: str) -> _Lookup | None:
    name = _fetch_header_name(url)
    return None if name is None else _Lookup(HeaderName(name), time.time(), direct=True)


# A failed run is not repeated before this many seconds have passed.
RETRY_S = 600

# A title older than this is still used, but looked up again.
REFRESH_S = 30 * 24 * 3600

_LOOKUP_THREADS = 5

# The limit must stay above the number of links in all lists of a room together.
# With a smaller one, building one payload would drop titles that the next one asks for again,
# and each title found makes a new payload, so yt-dlp would run in a loop.
_STORE_MAX = 4096


@dataclass(frozen=True)
class _Lookup:
    """What the runs for a link have found; `info` is `None` until one finds a title or name."""

    info: LinkInfo | HeaderName | None
    # When `info` was found, in epoch seconds
    fetched_at: float
    # On the monotonic clock: finite after a failed run, infinite without a title or name.
    retry_at: float = -math.inf
    # The URL of the thumbnail, `""` when yt-dlp names none.
    # `None` when that is not known, as for titles cached before thumbnails were.
    thumbnail: str | None = None
    # Whether the video is a running or upcoming live stream, whose title may soon be another
    live: bool = False
    # Whether the link was looked up as a direct link.
    # The settings can change that, and then the entry says nothing about the link,
    # also when nothing was found.
    direct: bool = False

    @property
    def failed(self) -> bool:
        return math.isfinite(self.retry_at)

    @property
    def must_wait(self) -> bool:
        return time.monotonic() < self.retry_at

    @property
    def due(self) -> bool:
        """Whether the link is to be looked up again."""
        if self.must_wait:
            return False
        # A negative age is from a clock that was wrong when the title was found.
        return self.info is None or not 0 <= time.time() - self.fetched_at < REFRESH_S


# Guards everything below but `_write_lock`.
# No search for yt-dlp or run of it, no request, no `notify` and no write of the cache file
# happens while it is held.
# `_lock` may be taken and the config file read while holding it, never the other way round.
_store_lock = threading.Lock()
# By normalized URL, oldest first
_store: dict[str, _Lookup] = {}
_queue: deque[str] = deque()
# The URLs that are queued or running
_pending: set[str] = set()
_threads = 0
# The tests bump it, which makes the running threads end without changing anything.
_generation = 0
_cache_loaded = False
# Grows when a name was found or the trusted domains changed; a part of `revision`.
_names_revision = 0

# Held while the store is copied and written to the cache file; taken before `_store_lock`.
_write_lock = threading.Lock()

_CACHE_VERSION = 1


def link_info(raw: str) -> LinkInfo | None:
    """What is known about a link, without waiting; an unknown or old one is queued for a lookup.

    `None` for anything that is not `is_resolvable`, also when its title was looked up before.
    """
    url = _resolvable_url(raw)
    info = None if url is None else _known(url, direct=False)
    return info if isinstance(info, LinkInfo) else None


def thumbnail_url(raw: str) -> str | None:
    """The URL of a link's thumbnail as far as it is known, without waiting, like `link_info`.

    A link whose title was cached without a thumbnail is queued for a lookup as well.
    """
    url = _resolvable_url(raw)
    if url is None or _known(url, direct=False) is None:
        return None
    with _store_lock:
        lookup = _store.get(url)
        if lookup is None:
            return None
        if lookup.thumbnail is None and not lookup.must_wait:
            _enqueue(url)
        return lookup.thumbnail or None


def thumbnail_failed(raw: str, failed_url: str) -> None:
    """Queue a new lookup of a link whose thumbnail could not be fetched, as its URL may expire.

    A URL that was found less than `RETRY_S` ago is not looked up again.
    """
    url = _resolvable_url(raw)
    if url is None:
        return
    with _store_lock:
        lookup = _store.get(url)
        if lookup is None or lookup.thumbnail != failed_url or lookup.must_wait:
            return
        if not 0 <= time.time() - lookup.fetched_at < RETRY_S:
            _enqueue(url)


def header_name(raw: str) -> str | None:
    """The file name the server of a direct link sends, as far as it is known.

    It does not wait; an unknown or old name is queued for a lookup.
    """
    # Called for every file of the media index, so other names must cost nothing.
    if "://" not in raw:
        return None
    url = _direct_url(raw)
    info = None if url is None else _known(url, direct=True)
    return info.name if isinstance(info, HeaderName) else None


def _known(url: str, *, direct: bool) -> LinkInfo | HeaderName | None:
    """What was found for a link of this kind; an unknown or old one is queued for a lookup."""
    with _store_lock:
        _load_cache()
        lookup = _store.get(url)
        if lookup is None or lookup.direct != direct:
            _enqueue(url)
            return None
        if lookup.due:
            _enqueue(url)
        return lookup.info


def _enqueue(url: str) -> None:
    """Queue a lookup unless one is pending; the caller holds `_store_lock`."""
    global _threads
    if url in _pending:
        return
    _pending.add(url)
    _queue.append(url)
    if _threads < _LOOKUP_THREADS:
        # Not a `ThreadPoolExecutor`, which joins its threads at exit:
        # a slow yt-dlp would delay the shutdown.
        threading.Thread(
            target=_work_through_queue, args=(_generation,), name="link-titles", daemon=True
        ).start()
        _threads += 1


def _work_through_queue(generation: int) -> None:
    while (url := _next_url(generation)) is not None:
        _look_up(url, generation)


def _next_url(generation: int) -> str | None:
    """Take the next URL that may still be looked up, or count the calling thread as ended.

    Both happen under the lock that `_known` queues under,
    so a URL is never left to a thread that has already seen the queue empty.
    """
    global _threads
    with _store_lock:
        if generation != _generation:
            return None
        while _queue:
            url = _queue.popleft()
            if is_resolvable(url) or _direct_url(url) is not None:
                return url
            _pending.discard(url)
        _threads -= 1
        return None


def _look_up(url: str, generation: int) -> None:
    """Look up a URL as what it is now, store the outcome, announce and save what was found."""
    global _names_revision
    # Checked right before the run, as `fetch_file_name` does not check its first URL.
    direct = _direct_url(url) is not None
    try:
        lookup = _look_up_name(url) if direct else _run_yt_dlp(url)
        if lookup is None:
            lookup = _Lookup(None, time.time(), retry_at=math.inf, direct=direct)
    except Exception as exc:
        if not isinstance(exc, _TransientFailure):
            logger.exception("looking up %s failed", url)
        lookup = _Lookup(None, time.time(), retry_at=time.monotonic() + RETRY_S, direct=direct)
    with _store_lock:
        if generation != _generation:
            return
        _pending.discard(url)
        known = _store.get(url)
        if known is not None and known.direct != direct:
            known = None
        if lookup.info is None and known is not None and known.info is not None:
            # The video or file may be gone, but its title or name still says what the link was.
            _store[url] = replace(known, retry_at=time.monotonic() + RETRY_S)
            return
        _store.pop(url, None)
        _store[url] = lookup
        _drop_oldest()
        changed = lookup.info is not None and (known is None or known.info != lookup.info)
        if changed and direct:
            _names_revision += 1
        new_thumbnail = bool(lookup.thumbnail) and (
            known is None or known.thumbnail != lookup.thumbnail
        )
    if lookup.info is None:
        return
    if changed:
        _announce(direct=direct)
    if new_thumbnail:
        # The link may be playing, and the status holds the address of its thumbnail.
        events.get_hub().notify("status")
    _save_cache(generation)


def _announce(*, direct: bool) -> None:
    """Notify the topics that a new title, or the new name of a direct link, changes."""
    if not direct:
        events.get_hub().notify("playlist", "subplaylists")
        return
    # Imported here, as `sync` imports this module through `parse`.
    from konkikai.anilist import sync as anilist_sync

    # The playing link may have been handled under the reading of its URL.
    anilist_sync.forget_reported()
    events.get_hub().notify("parsing", "playlist", "subplaylists")


def _drop_oldest() -> None:
    """Keep the store within its limit; the caller holds `_store_lock`."""
    while len(_store) > _STORE_MAX:
        del _store[next(iter(_store))]


def _cache_path() -> Path:
    return paths.cache_dir() / "link_titles.json"


def _load_cache() -> None:
    """Fill the store from the cache file on first use; the caller holds `_store_lock`."""
    global _cache_loaded
    if _cache_loaded:
        return
    _cache_loaded = True
    _store.update(_read_cache_file(_cache_path()))
    _drop_oldest()


def _read_cache_file(path: Path) -> dict[str, _Lookup]:
    """The usable entries of the file; a missing or unusable file has none."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        logger.warning("link titles not loaded from %s: %s", path, exc)
        return {}
    links = data.get("links") if isinstance(data, dict) else None
    if not isinstance(links, dict) or data.get("version") != _CACHE_VERSION:
        logger.warning("link titles not loaded from %s: unknown format", path)
        return {}
    lookups = {url: _lookup_from_entry(entry) for url, entry in links.items()}
    return {url: lookup for url, lookup in lookups.items() if lookup is not None}


def _lookup_from_entry(entry: Any) -> _Lookup | None:
    """An entry of the cache file, `None` when it is malformed."""
    if not isinstance(entry, dict):
        return None
    info = _info_from_entry(entry)
    fetched_at = entry.get("fetchedAt")
    if info is None:
        return None
    if isinstance(fetched_at, bool) or not isinstance(fetched_at, int | float):
        return None
    # Not `math.isfinite`, which raises for an integer beyond the range of a float.
    if not abs(fetched_at) <= sys.float_info.max:
        return None
    thumbnail = entry.get("thumbnail")
    return _Lookup(
        info,
        fetched_at,
        thumbnail=thumbnail if isinstance(thumbnail, str) else None,
        direct=isinstance(info, HeaderName),
    )


def _info_from_entry(entry: dict[str, Any]) -> LinkInfo | HeaderName | None:
    if "fileName" in entry:
        name = _text(entry, "fileName")
        return None if name is None else HeaderName(name)
    title, scope = _text(entry, "title"), _text(entry, "scope")
    # A missing channel is malformed, while `None` stands for a single video.
    channel = entry.get("channel", False)
    if title is None or scope is None or not isinstance(channel, str | None):
        return None
    return LinkInfo(title, scope, channel)


def _entry_from(info: LinkInfo | HeaderName, lookup: _Lookup) -> dict[str, Any]:
    """The entry of the cache file that `_lookup_from_entry` reads."""
    if isinstance(info, HeaderName):
        return {"fileName": info.name, "fetchedAt": lookup.fetched_at}
    entry = {
        "title": info.title,
        "scope": info.scope,
        "channel": info.channel,
        "fetchedAt": lookup.fetched_at,
    }
    if lookup.thumbnail is not None:
        entry["thumbnail"] = lookup.thumbnail
    return entry


def _save_cache(generation: int) -> None:
    """Write the titles and names in the store to the cache file; a failure only costs a later lookup."""
    # The copy is taken under the write lock as well,
    # so that a slower thread cannot replace a newer file with an older copy.
    with _write_lock:
        with _store_lock:
            if generation != _generation:
                return
            path = _cache_path()
            lookups = list(_store.items())
        links = {
            url: _entry_from(lookup.info, lookup)
            for url, lookup in lookups
            if lookup.info is not None and not lookup.live
        }
        try:
            _write_cache_file(path, links)
        except OSError as exc:
            logger.warning("link titles not saved to %s: %s", path, exc)


def _write_cache_file(path: Path, links: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"version": _CACHE_VERSION, "links": links}, fh)
        Path(tmp).replace(path)
    except BaseException:
        with contextlib.suppress(OSError):
            Path(tmp).unlink()
        raise

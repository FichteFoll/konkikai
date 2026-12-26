"""
Titles of links to video sites, looked up with `yt-dlp -J --no-download`.

Only `http` and `https` links on the listed hosts reach yt-dlp,
never local paths or other URLs, and none while the lookup is off.

`link_info` never waits: it answers what is known and queues a lookup of an unknown link.
A few daemon threads work through the queue,
and each title they find marks the event topics whose `displays` carry it.

The settings are `media.resolve_link_titles` and `media.link_title_hosts` in `config.toml`.
They are loaded from the file on first use and replaced by `save`,
so hand edits of the file take effect on the next start.
"""

from __future__ import annotations

import json
import logging
import math
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from flask import Flask, jsonify, request

from konkikai import config, winproc
from konkikai.web import events

logger = logging.getLogger(__name__)

YT_DLP = shutil.which("yt-dlp") or shutil.which("youtube-dl")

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
    """Changes with the installed settings; loads them first, so it never changes unannounced."""
    return _current()[0]


def save(*, enabled: bool | None = None, hosts: list[str] | None = None) -> Settings:
    """Validate, store and install the given settings, keeping the others as the file has them.

    An invalid host or an unreadable file raises and writes nothing.
    Failed lookups are forgotten, so that the new settings retry them.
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
        for url in [url for url, lookup in _store.items() if lookup.failed]:
            del _store[url]
    return new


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


def _info_from(data: dict[str, Any], url: str) -> LinkInfo | None:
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
    channel_id = _channel_id(data, site)
    if channel_id is None:
        video_id = _text(data, "id")
        scope = f"link:{site.key}:video:{video_id}" if video_id else f"link:url:{url}"
        return LinkInfo(title, scope, None)
    # The id of a Reddit author is the name; `channel` is the subreddit there.
    name = None if site is _REDDIT else _text(data, "channel") or _text(data, "uploader")
    return LinkInfo(title, f"link:{site.key}:channel:{channel_id}", name or channel_id)


class _TransientFailure(Exception):
    """yt-dlp failed in a way a later attempt may not (timeout, network)."""


def _run_yt_dlp(url: str) -> LinkInfo | None:
    """Run yt-dlp for a normalized URL; `None` when it finds no title."""
    if not YT_DLP:
        raise _TransientFailure
    try:
        proc = winproc.run(
            [
                YT_DLP,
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
    return _info_from(data, url)


# A failed run is not repeated before this many seconds have passed.
RETRY_S = 600

_LOOKUP_THREADS = 5

# The limit must stay above the number of links in all lists of a room together.
# With a smaller one, building one payload would drop titles that the next one asks for again,
# and each title found makes a new payload, so yt-dlp would run in a loop.
_STORE_MAX = 4096


@dataclass(frozen=True)
class _Lookup:
    """The outcome of a run; `info` is `None` after a failure and for a page without a title."""

    info: LinkInfo | None
    # On the monotonic clock; infinite unless the run failed.
    retry_at: float = math.inf

    @property
    def failed(self) -> bool:
        return self.info is None and self.retry_at != math.inf


# Guards everything below. No yt-dlp run and no `notify` happens while it is held.
# `_lock` may be taken while holding it, never the other way round.
_store_lock = threading.Lock()
# By normalized URL, oldest first
_store: dict[str, _Lookup] = {}
_queue: deque[str] = deque()
# The URLs that are queued or running
_pending: set[str] = set()
_threads = 0
# The tests bump it, which makes the running threads end without changing anything.
_generation = 0


def link_info(raw: str) -> LinkInfo | None:
    """What is known about a link, without waiting; an unknown link is queued for a lookup.

    `None` for anything that is not `is_resolvable`, also when its title was looked up before.
    """
    url = _resolvable_url(raw)
    if url is None:
        return None
    with _store_lock:
        lookup = _store.get(url)
        if lookup is None or time.monotonic() >= lookup.retry_at:
            _enqueue(url)
    return lookup.info if lookup else None


def _enqueue(url: str) -> None:
    """Queue a lookup unless one is pending; the caller holds `_store_lock`."""
    global _threads
    if not YT_DLP or url in _pending:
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

    Both happen under the lock that `link_info` queues under,
    so a URL is never left to a thread that has already seen the queue empty.
    """
    global _threads
    with _store_lock:
        if generation != _generation:
            return None
        while _queue:
            url = _queue.popleft()
            if is_resolvable(url):
                return url
            _pending.discard(url)
        _threads -= 1
        return None


def _look_up(url: str, generation: int) -> LinkInfo | None:
    """Run yt-dlp for a URL, store the outcome and announce a title."""
    try:
        lookup = _Lookup(_run_yt_dlp(url))
    except Exception as exc:
        if not isinstance(exc, _TransientFailure):
            logger.exception("looking up the title of %s failed", url)
        lookup = _Lookup(None, time.monotonic() + RETRY_S)
    with _store_lock:
        if generation != _generation:
            return None
        _pending.discard(url)
        _store.pop(url, None)
        _store[url] = lookup
        while len(_store) > _STORE_MAX:
            del _store[next(iter(_store))]
    if lookup.info is not None:
        events.get_hub().notify("playlist", "subplaylists")
    return lookup.info


def register_title_resolver(app: Flask) -> None:
    @app.get("/api/resolve_title")
    def resolve_title():
        raw = (request.args.get("url") or "").strip()
        url = _normalize_url(raw)
        if not url or not is_resolvable(raw):
            return (
                jsonify(
                    {
                        "error": "url not allowed",
                        "hint": "only links on the configured hosts",
                    }
                ),
                400,
            )
        if not YT_DLP:
            return jsonify({"error": "yt-dlp not installed on server"}), 501

        with _store_lock:
            lookup = _store.get(url)
            generation = _generation
        info = _look_up(url, generation) if lookup is None or lookup.failed else lookup.info
        return jsonify({"title": info.title if info else None, "url": url})

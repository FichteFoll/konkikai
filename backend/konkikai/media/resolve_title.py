"""
Titles of links to video sites, looked up with `yt-dlp -J --no-download`.

Only `http` and `https` links on the listed hosts reach yt-dlp,
never local paths or other URLs, and none while the lookup is off.

The settings are `media.resolve_link_titles` and `media.link_title_hosts` in `config.toml`.
They are loaded from the file on first use and replaced by `save`,
so hand edits of the file take effect on the next start.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlparse

from flask import Flask, jsonify, request

from konkikai import config, winproc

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
    current = settings()
    if not current.enabled:
        return False
    url = _normalize_url(raw)
    return url is not None and _matches(urlparse(url).hostname or "", current.hosts)


class _TransientFailure(Exception):
    """yt-dlp failed in a way a later attempt may not (timeout, network)."""


def _yt_dlp_title(url: str) -> str | None:
    try:
        return _cached_yt_dlp_title(url)
    except _TransientFailure:
        return None


# `lru_cache` does not store exceptions, so transient failures are retried
# on the next request while real titles (and pages without one) stay cached.
@lru_cache(maxsize=512)
def _cached_yt_dlp_title(url: str) -> str | None:
    if not YT_DLP:
        return None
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
    title = data.get("title")
    if isinstance(title, str) and title.strip():
        return title.strip()
    entries = data.get("entries")
    if isinstance(entries, list) and entries:
        first = entries[0]
        if isinstance(first, dict):
            t = first.get("title")
            if isinstance(t, str) and t.strip():
                return t.strip()
    return None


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

        title = _yt_dlp_title(url)
        return jsonify({"title": title, "url": url})

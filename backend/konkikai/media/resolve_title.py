"""
Uses `yt-dlp -J --no-download`. Only allowlisted hosts are accepted so local
paths and arbitrary URLs never reach yt-dlp.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from functools import lru_cache
from urllib.parse import urlparse

from flask import Flask, jsonify, request

from konkikai import winproc

YT_DLP = shutil.which("yt-dlp") or shutil.which("youtube-dl")

# Keep in sync with RESOLVABLE_HOST_RULES in format.ts
# A host matches if it equals a suffix or endswith "." + suffix.
ALLOWED_HOST_SUFFIXES = (
    "youtube.com",
    "youtube-nocookie.com",
    "youtu.be",
    "vimeo.com",
    "x.com",
    "twitter.com",
    "reddit.com",
    "redd.it",  # v.redd.it
)


def _host_allowed(hostname: str) -> bool:
    host = hostname.lower().removeprefix("www.")
    if not host:
        return False
    # mobile.twitter.com etc. are covered by the suffix .twitter.com
    return any(host == suffix or host.endswith("." + suffix) for suffix in ALLOWED_HOST_SUFFIXES)


def _normalize_url(raw: str) -> str | None:
    raw = (raw or "").strip()
    if not raw.lower().startswith(("http://", "https://")):
        return None
    try:
        u = urlparse(raw)
        port = u.port
    except ValueError:
        return None
    if u.scheme not in ("http", "https"):
        return None
    if not u.hostname or not _host_allowed(u.hostname):
        return None
    # Drop credentials if present
    netloc = u.hostname
    if port:
        netloc = f"{netloc}:{port}"
    return f"{u.scheme}://{netloc}{u.path or ''}{('?' + u.query) if u.query else ''}"


def is_platform_url(raw: str) -> bool:
    """A URL of a video platform that yt-dlp resolves, as the frontend's `isResolvableVideoUrl`."""
    return _normalize_url(raw) is not None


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
        if not url:
            return (
                jsonify(
                    {
                        "error": "url not allowed",
                        "hint": "only allowlisted http(s) hosts (youtube, vimeo, x, reddit)",
                    }
                ),
                400,
            )
        if not YT_DLP:
            return jsonify({"error": "yt-dlp not installed on server"}), 501

        title = _yt_dlp_title(url)
        return jsonify({"title": title, "url": url})

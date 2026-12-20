"""
Syncplay's trusted domains: which URLs the client may open on its own
when the room switches to them.

Mirrors `SyncplayClient._isURITrustableAndTrusted` of the official client,
so that `syncplay.only_switch_to_trusted_domains` and `syncplay.trusted_domains`
in `config.toml` mean what `onlySwitchToTrustedDomains` and `trustedDomains`
mean in the official client.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

DEFAULT_TRUSTED_DOMAINS = ["youtube.com", "youtu.be"]
TRUSTABLE_WEB_PROTOCOLS = ("http", "https")


def is_url(path_or_name: str | None) -> bool:
    """Syncplay's `utils.isURL`: anything with a scheme separator."""
    return bool(path_or_name) and "://" in path_or_name


def _matches_entry(hostname: str, path: str, entry: str) -> bool:
    """Whether `entry` (`domain[/path prefix]`, `*` for one label) covers the URL."""
    domain, _, prefix = entry.strip().partition("/")
    if not domain:
        return False
    if hostname not in {domain, "www." + domain}:
        if "*" not in domain:
            return False
        pattern = re.escape(domain).replace(r"\*", "[^.]+")
        if not re.fullmatch(pattern, hostname, re.IGNORECASE):
            return False
    return not prefix or path.startswith("/" + prefix)


def is_trusted(uri: str, *, only_trusted: bool, domains: list[str]) -> bool:
    """Whether the client may open `uri` without the user picking it.

    Only http(s) URLs are ever trusted. With `only_trusted` off, all of them are.
    """
    try:
        parsed = urlparse(uri)
        hostname = parsed.hostname or ""
    except ValueError:
        return False
    if parsed.scheme not in TRUSTABLE_WEB_PROTOCOLS:
        return False
    if not only_trusted:
        return True
    return any(_matches_entry(hostname, parsed.path, entry) for entry in domains)


def domain_of(url: str) -> str | None:
    """Syncplay's `utils.getDomainFromURL`: the hostname without a leading `www.`."""
    try:
        hostname = urlparse(url).hostname
    except ValueError:
        return None
    if hostname and hostname.startswith("www."):
        return hostname[4:]
    return hostname

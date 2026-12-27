"""
The file name a server gives a download, from the `Content-Disposition` header of its answer.

The body is never read: the server gets a `HEAD` request,
and only when it answers that with an error status a `GET` for the first byte.
"""

from __future__ import annotations

import contextlib
import http.client
import string
import unicodedata
import urllib.error
import urllib.request
from collections.abc import Callable
from email.message import Message
from email.utils import collapse_rfc2231_value
from typing import IO, override
from urllib.parse import quote, unquote, urlsplit

_USER_AGENT = "konkikai/1.0 (content-disposition)"
_TIMEOUT_S = 10
_MAX_NAME_LENGTH = 255


class LookupFailed(Exception):
    """The server could not be asked, in a way a later attempt may not repeat."""


def fetch_file_name(url: str, *, allows: Callable[[str], bool]) -> str | None:
    """The file name the server gives a download, `None` when it names none.

    Redirects are followed only to URLs that `allows` accepts.
    The caller has to check `url` itself, which is requested without asking `allows`.
    """
    opener = urllib.request.build_opener(_CheckedRedirects(allows))
    try:
        # `http.client` rejects spaces and non-ASCII characters.
        quoted = quote(url, safe=string.punctuation)
        _check_requestable(quoted)
        try:
            return _ask(opener, quoted, "HEAD")
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code < 400:
                raise
        return _ask(opener, quoted, "GET", {"Range": "bytes=0-0"})
    except (OSError, http.client.HTTPException, ValueError) as exc:
        if isinstance(exc, urllib.error.HTTPError):
            exc.close()
        raise LookupFailed(f"{url}: {exc}") from exc


def _check_requestable(url: str) -> None:
    """Raise `ValueError` for a URL whose host may be read as another one than `allows` judged.

    urllib decodes a percent-encoded host only when it connects,
    so `evil%2eorg` would pass a check for a single label and lead to `evil.org`.
    It sends an HTTP proxy the URL as it is, so credentials would leave,
    and the proxy could take a backslash for the end of the host.
    It also opens other schemes, such as `ftp` and `file`.
    """
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or any(char in parts.netloc for char in "%@\\"):
        raise ValueError("not a plain http or https URL")


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, allows: Callable[[str], bool]) -> None:
        self._allows = allows

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        # Closed first, as the base class reads the whole body of a redirect it follows.
        fp.close()
        _check_requestable(newurl)
        if not self._allows(newurl):
            raise LookupFailed(f"redirect to {newurl} refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _ask(
    opener: urllib.request.OpenerDirector,
    url: str,
    method: str,
    headers: dict[str, str] | None = None,
) -> str | None:
    request = urllib.request.Request(  # ruff: ignore[suspicious-url-open-usage]
        url, headers={"User-Agent": _USER_AGENT, **(headers or {})}, method=method
    )
    with contextlib.closing(opener.open(request, timeout=_TIMEOUT_S)) as response:
        return _file_name(response.headers)


def _file_name(headers: Message) -> str | None:
    # `Message.get_filename` prefers the plain `filename` over `filename*`.
    values = [
        value
        for name, value in headers.get_params([], "content-disposition")
        if name.lower() == "filename"
    ]
    # Of the two, `filename*` is the one that comes as a tuple.
    extended = next((value for value in values if isinstance(value, tuple)), None)
    if extended is not None:
        return _cleaned(collapse_rfc2231_value(extended))
    return _cleaned(unquote(_as_utf8(values[0]))) if values else None


def _as_utf8(value: str) -> str:
    """Restore UTF-8 text, as `http.client` decodes headers as Latin-1."""
    try:
        return value.encode("latin-1").decode("utf-8")
    except UnicodeError:
        return value


def _cleaned(name: str) -> str | None:
    """The last path segment without control characters, `None` when that is no file name."""
    segment = name.replace("\\", "/").rpartition("/")[2]
    # `Cs`: a charset such as `unicode_escape` can yield lone surrogates, which no file can store.
    cleaned = "".join(char for char in segment if unicodedata.category(char) not in {"Cc", "Cs"})
    cleaned = cleaned.strip()
    if cleaned in {"", ".", ".."} or len(cleaned) > _MAX_NAME_LENGTH:
        return None
    return cleaned

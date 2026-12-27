"""The file name of a download, asked from a local HTTP server."""

from __future__ import annotations

import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import override

import pytest

from konkikai.media.content_disposition import LookupFailed, fetch_file_name

_NAMED = {"Content-Disposition": 'attachment; filename="Show - 05.mkv"'}


class _Handler(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self._answer()

    def do_GET(self):
        self._answer()
        # Only a client that closes the connection without waiting for the body ends this read.
        self.rfile.read(1)

    def _answer(self):
        self.server.requests.append((self.command, self.path, self.headers["Range"]))
        status, headers = self.server.answers.get((self.command, self.path), (404, {}))
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", "1000000")
        self.end_headers()

    @override
    def log_message(self, format, *args):
        pass


@pytest.fixture(autouse=True)
def _no_proxy(monkeypatch):
    """Reach the local server directly, also when the environment names a proxy."""
    monkeypatch.setenv("no_proxy", "*")


@pytest.fixture
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.daemon_threads = True
    srv.requests = []
    srv.answers = {}
    srv.url = f"http://127.0.0.1:{srv.server_address[1]}"
    # The default interval would delay the shutdown after each test by up to half a second.
    thread = threading.Thread(target=srv.serve_forever, args=(0.005,), daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=5)


def _allow_all(url: str) -> bool:
    return True


@pytest.mark.parametrize(
    ("header", "name"),
    [
        ('attachment; filename="[Kumo] Show - 05.mkv"', "[Kumo] Show - 05.mkv"),
        ("attachment; filename=Show - 05.mkv; size=3", "Show - 05.mkv"),
        ('attachment; filename="Steins;Gate - 01.mkv"', "Steins;Gate - 01.mkv"),
        ("attachment; filename*=UTF-8''Caf%C3%A9%20-%2005.mkv", "Café - 05.mkv"),
        ("attachment; filename=\"a.mkv\"; filename*=UTF-8''b.mkv", "b.mkv"),
        ("attachment; filename*=UTF-8''b.mkv; filename=\"a.mkv\"", "b.mkv"),
        # An extended name is decoded once only.
        ("attachment; filename*=UTF-8''100%2525.mkv", "100%25.mkv"),
        # `send_header` encodes as Latin-1, so this sends the bytes of the UTF-8 text.
        ('attachment; filename="Café.mkv"'.encode().decode("latin-1"), "Café.mkv"),
        ('attachment; filename="Café.mkv"', "Café.mkv"),
        ('attachment; filename="Caf%C3%A9%20-%2005.mkv"', "Café - 05.mkv"),
        ('inline; filename="Show - 05.mkv"', "Show - 05.mkv"),
        ("attachment", None),
        ('attachment; filename=""', None),
        ('attachment; filename="/srv/files/Show - 05.mkv"', "Show - 05.mkv"),
        (R'attachment; filename="C:\files\Show - 05.mkv"', "Show - 05.mkv"),
        ('attachment; filename="..%2F..%2FShow - 05.mkv"', "Show - 05.mkv"),
        ("attachment; filename*=UTF-8''..%5CShow.mkv", "Show.mkv"),
        ('attachment; filename="files/"', None),
        ('attachment; filename="."', None),
        ('attachment; filename="files/.."', None),
        ('attachment; filename=".%00."', None),
        ('attachment; filename="Show%0A - \x0705.mkv"', "Show - 05.mkv"),
        ("attachment; filename*=unicode_escape''Show%5Cud800.mkv", "Show.mkv"),
        (f'attachment; filename="{"a" * 255}"', "a" * 255),
        (f'attachment; filename="{"a" * 256}"', None),
    ],
)
def test_name_is_read_from_the_header(server, header, name):
    server.answers["HEAD", "/x"] = (200, {"Content-Disposition": header})

    assert fetch_file_name(f"{server.url}/x", allows=_allow_all) == name
    assert server.requests == [("HEAD", "/x", None)]


def test_no_header_is_no_name(server):
    server.answers["HEAD", "/x"] = (200, {})

    assert fetch_file_name(f"{server.url}/x", allows=_allow_all) is None
    assert server.requests == [("HEAD", "/x", None)]


def test_get_asks_for_one_byte_after_a_refused_head_and_does_not_read_the_body(server):
    server.answers["HEAD", "/x"] = (405, {})
    server.answers["GET", "/x"] = (200, _NAMED)

    assert fetch_file_name(f"{server.url}/x", allows=_allow_all) == "Show - 05.mkv"
    assert server.requests == [("HEAD", "/x", None), ("GET", "/x", "bytes=0-0")]


def test_allowed_redirect_is_followed(server):
    server.answers["HEAD", "/x"] = (302, {"Location": "/y"})
    server.answers["HEAD", "/y"] = (200, _NAMED)
    asked = []

    def allows(url: str) -> bool:
        asked.append(url)
        return True

    assert fetch_file_name(f"{server.url}/x", allows=allows) == "Show - 05.mkv"
    assert asked == [f"{server.url}/y"]
    assert server.requests == [("HEAD", "/x", None), ("HEAD", "/y", None)]


def test_redirect_of_the_get_is_followed_without_reading_its_body(server):
    server.answers["HEAD", "/x"] = (405, {})
    server.answers["GET", "/x"] = (302, {"Location": "/y"})
    server.answers["GET", "/y"] = (206, _NAMED)

    assert fetch_file_name(f"{server.url}/x", allows=_allow_all) == "Show - 05.mkv"
    assert server.requests[1:] == [("GET", "/x", "bytes=0-0"), ("GET", "/y", "bytes=0-0")]


def test_refused_redirect_gets_no_request(server):
    server.answers["HEAD", "/x"] = (302, {"Location": "/y"})
    server.answers["HEAD", "/y"] = (302, {"Location": "/z"})

    with pytest.raises(LookupFailed):
        fetch_file_name(f"{server.url}/x", allows=lambda url: not url.endswith("/z"))

    assert server.requests == [("HEAD", "/x", None), ("HEAD", "/y", None)]


def test_refused_redirect_of_the_get_gets_no_request(server):
    server.answers["HEAD", "/x"] = (405, {})
    server.answers["GET", "/x"] = (302, {"Location": "/y"})

    with pytest.raises(LookupFailed):
        fetch_file_name(f"{server.url}/x", allows=lambda url: False)

    assert server.requests == [("HEAD", "/x", None), ("GET", "/x", "bytes=0-0")]


@pytest.mark.parametrize("target", ["ftp://127.0.0.1/y", "file:///etc/hostname"])
def test_redirect_to_another_scheme_is_refused(server, target):
    server.answers["HEAD", "/x"] = (302, {"Location": target})

    with pytest.raises(LookupFailed, match=r"not allowed|not a plain http"):
        fetch_file_name(f"{server.url}/x", allows=_allow_all)

    assert server.requests == [("HEAD", "/x", None)]


def test_percent_encoded_host_gets_no_request(server):
    """urllib decodes such a host after `allows` has judged the encoded one."""
    encoded = server.url.replace("127.0.0.1", "127%2e0%2e0%2e1") + "/y"
    server.answers["HEAD", "/x"] = (302, {"Location": encoded})
    server.answers["HEAD", "/y"] = (200, _NAMED)

    for url in (encoded, f"{server.url}/x"):
        with pytest.raises(LookupFailed):
            fetch_file_name(url, allows=_allow_all)

    assert server.requests == [("HEAD", "/x", None)]


@pytest.mark.parametrize(
    "ambiguous",
    [
        "http://user:pw@files.example.org/y",
        R"http://evil.example\@files.example.org/y",
        R"http://evil.example\.example.org/y",
    ],
)
def test_ambiguous_host_is_not_sent_to_a_proxy(server, monkeypatch, ambiguous):
    """urllib hands a proxy the URL as it is, with credentials and backslashes."""
    monkeypatch.setenv("http_proxy", server.url)
    monkeypatch.setenv("no_proxy", "")
    first = "http://files.example.org/x"
    server.answers["HEAD", first] = (302, {"Location": ambiguous})
    server.answers["HEAD", ambiguous] = (200, _NAMED)

    for url in (first, ambiguous):
        with pytest.raises(LookupFailed):
            fetch_file_name(url, allows=_allow_all)

    assert server.requests == [("HEAD", first, None)]


def test_spaces_and_non_ascii_characters_of_the_url_are_quoted(server):
    server.answers["HEAD", "/Caf%C3%A9%20%5B1%5D%20[2]?a=b"] = (200, _NAMED)

    url = f"{server.url}/Café %5B1%5D [2]?a=b"
    assert fetch_file_name(url, allows=_allow_all) == "Show - 05.mkv"


def test_error_status_of_both_requests_fails(server):
    with pytest.raises(LookupFailed):
        fetch_file_name(f"{server.url}/x", allows=_allow_all)

    assert [method for method, _, _ in server.requests] == ["HEAD", "GET"]


def test_refused_connection_fails():
    # Bound but not listening, so nothing else can take the port meanwhile.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        with pytest.raises(LookupFailed):
            fetch_file_name(f"http://127.0.0.1:{sock.getsockname()[1]}/x", allows=_allow_all)


@pytest.mark.parametrize("url", ["http://127.0.0.1:port/x", "http://[::1/x", "/x", "file:///x"])
def test_unusable_url_fails(url):
    with pytest.raises(LookupFailed):
        fetch_file_name(url, allows=_allow_all)

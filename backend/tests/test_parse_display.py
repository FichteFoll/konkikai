"""The display fields built from an aniparse result."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import override

import pytest

from konkikai import config
from konkikai.media import name_rules, parse, resolve_title
from konkikai.web import server

# Taken before the fixture of `conftest.py` replaces it in every test.
FETCH_HEADER_NAME = resolve_title._fetch_header_name
# Only a broken test waits this long.
TIMEOUT_S = 20


def _series(**fields) -> dict:
    return {"series": [fields]}


def test_the_year_is_added_to_the_title():
    parsed = _series(title="Pocket Monsters", year=[{"number": 2023}], episode=[{"number": 99}])

    assert parse.display_of(parsed) == {
        "title": "Pocket Monsters (2023)",
        "episode": 99,
        "episodeTitle": None,
        "year": 2023,
        "kind": None,
    }


def test_a_later_season_follows_the_year():
    parsed = _series(title="Some Show", year=[{"number": 2026}], season=[{"number": 2}])

    assert parse.display_of(parsed)["title"] == "Some Show (2026) S2"


def test_a_later_season_is_not_repeated():
    parsed = _series(title="Some Show S2", season=[{"number": 2}])

    assert parse.display_of(parsed)["title"] == "Some Show S2"


def test_the_first_season_adds_nothing():
    parsed = _series(title="Some Show", season=[{"number": 1}])

    assert parse.display_of(parsed)["title"] == "Some Show"


def test_a_bool_is_neither_a_year_nor_a_season():
    parsed = _series(title="Some Show", year=[{"number": True}], season=[{"number": True}])

    assert parse.display_of(parsed) == {
        "title": "Some Show",
        "episode": None,
        "episodeTitle": None,
        "year": None,
        "kind": None,
    }


def test_an_episode_title_equal_to_the_series_title_is_dropped():
    parsed = _series(title="Some Show", episode=[{"number": 3, "title": "Some Show"}])

    assert parse.display_of(parsed)["episodeTitle"] is None


def test_an_episode_title_equal_to_the_built_title_is_dropped():
    parsed = _series(
        title="Some Show",
        year=[{"number": 2026}],
        episode=[{"number": 3, "title": "Some Show (2026)"}],
    )

    assert parse.display_of(parsed)["episodeTitle"] is None


def test_a_different_episode_title_is_kept():
    parsed = _series(title="Some Show", episode=[{"number": 3, "title": " The Start "}])

    assert parse.display_of(parsed)["episodeTitle"] == "The Start"


def test_without_a_series_title_the_episode_title_is_kept():
    parsed = _series(episode=[{"number": 34, "title": "Telepathy"}])

    assert parse.display_of(parsed) == {
        "title": None,
        "episode": 34,
        "episodeTitle": "Telepathy",
        "year": None,
        "kind": None,
    }


@pytest.mark.parametrize(
    "parsed",
    [None, {}, _series(year=[{"number": 2023}])],
    ids=["none", "empty", "only-a-year"],
)
def test_nothing_to_show_gives_no_display(parsed):
    assert parse.display_of(parsed) is None


NCOP = {"identifier": "NCOP"}

# (parsed, display kind, display episode, is_special, episode_kind)
KIND_CASES = {
    "content-type": (_series(title="Show", content_type=[NCOP]), "NCOP", None, True, "NCOP"),
    "content-type-number": (
        _series(title="Show", content_type=[{"number": 2, "identifier": "NCED"}]),
        "NCED 2",
        None,
        True,
        "NCED 2",
    ),
    "tagged-episode": (
        _series(title="Show", episode=[{"number": 3}], content_type=[NCOP]),
        "NCOP",
        3,
        False,
        None,
    ),
    "whole-float-episode": (_series(title="Show", episode=[{"number": 5.0}]), None, 5, False, None),
    "content-type-without-identifier": (
        _series(title="Show", episode=[{"number": 4}], content_type=[{"number": 2}]),
        None,
        4,
        False,
        None,
    ),
    "sp": (_series(title="Show", type="sp", episode=[{"number": 1}]), "SP 1", None, True, "SP 1"),
    "special": (
        _series(title="Show", type="special", episode=[{"number": 2}]),
        "Special 2",
        None,
        True,
        "Special 2",
    ),
    "episode-0": (
        _series(title="Show", episode=[{"number": 0}]),
        "Episode 0",
        None,
        True,
        "Episode 0",
    ),
    "episode-12.5": (
        _series(title="Show", episode=[{"number": 12.5}]),
        "Episode 12.5",
        None,
        True,
        "Episode 12.5",
    ),
    "ova": (_series(title="Show", type="ova", episode=[{"number": 2}]), "OVA", 2, False, "OVA"),
    "oad": (_series(title="Show", type="oad", episode=[{"number": 2}]), "OAD", 2, False, "OAD"),
    "ona": (_series(title="Show", type="ona", episode=[{"number": 2}]), "ONA", 2, False, "ONA"),
    "ova-without-episode": (_series(title="Show", type="ova"), "OVA", None, False, "OVA"),
    "ova-12.5": (
        _series(title="Show", type="ova", episode=[{"number": 12.5}]),
        "OVA 12.5",
        None,
        True,
        "OVA 12.5",
    ),
    "tv": (_series(title="Show", type="tv", episode=[{"number": 5}]), None, 5, False, None),
    "plain-episode": (_series(title="Show", episode=[{"number": 5}]), None, 5, False, None),
}


@pytest.mark.parametrize(
    ("parsed", "kind", "episode"), [c[:3] for c in KIND_CASES.values()], ids=list(KIND_CASES)
)
def test_the_kind_of_an_episode_is_displayed(parsed, kind, episode):
    display = parse.display_of(parsed)

    assert (display["kind"], display["episode"]) == (kind, episode)


@pytest.mark.parametrize(
    ("parsed", "special"), [(c[0], c[3]) for c in KIND_CASES.values()], ids=list(KIND_CASES)
)
def test_is_special(parsed, special):
    assert parse.is_special(parsed) is special


@pytest.mark.parametrize(
    ("parsed", "kind"), [(c[0], c[4]) for c in KIND_CASES.values()], ids=list(KIND_CASES)
)
def test_episode_kind_is_the_kind_without_a_tag(parsed, kind):
    assert parse.episode_kind(parsed) == kind


def test_a_kind_alone_is_something_to_show():
    assert parse.display_of(_series(content_type=[NCOP])) == {
        "title": None,
        "episode": None,
        "episodeTitle": None,
        "year": None,
        "kind": "NCOP",
    }


@pytest.mark.skipif(not parse.ANIPARSE_AVAILABLE, reason="aniparse not installed")
@pytest.mark.parametrize(
    ("name", "kind", "episode"),
    [
        ("[Grp] Show - NCOP.mkv", "NCOP", None),
        ("[Grp] Show - NCED 02.mkv", "NCED 2", None),
        ("[Grp] Show - 03 (NCOP).mkv", "NCOP", 3),
        ("[Grp] Show - 01 [OP Edit].mkv", "OP", 1),
        ("[Grp] Show - SP01.mkv", "SP 1", None),
        ("[Grp] Show - Special 2.mkv", "Special 2", None),
        ("[Grp] Show - OVA 2.mkv", "OVA", 2),
        ("Show - 00.mkv", "Episode 0", None),
        ("Show - 12.5.mkv", "Episode 12.5", None),
        ("[Grp] Show - 05.mkv", None, 5),
    ],
)
def test_display_of_real_names(name, kind, episode):
    display = parse.display_of(parse._parse_cached(name))

    assert (display["kind"], display["episode"]) == (kind, episode)


@pytest.mark.skipif(not parse.ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_a_name_rule_makes_an_extra_a_special():
    name_rules.install([r"s/ - Extra (\d+)/ - SP$1/"])

    display = parse.display_of(parse._parse_cached("[Grp] Show - Extra 01.mkv"))

    assert (display["kind"], display["episode"]) == ("SP 1", None)


class _DownloadHandler(BaseHTTPRequestHandler):
    """Names a file for every path, but only once the test has released the answers."""

    def do_HEAD(self):
        self.server.requests.append((self.command, self.headers["Host"], self.path))
        self.server.asked.set()
        assert self.server.released.wait(TIMEOUT_S)
        self.send_response(200)
        self.send_header(
            "Content-Disposition", 'attachment; filename="[Kumo] Example Show - 05.mkv"'
        )
        self.end_headers()

    @override
    def log_message(self, format, *args):
        pass


@pytest.fixture
def download_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _DownloadHandler)
    srv.requests = []
    srv.asked = threading.Event()
    srv.released = threading.Event()
    # The default interval would delay the shutdown by up to half a second.
    thread = threading.Thread(target=srv.serve_forever, args=(0.005,), daemon=True)
    thread.start()
    yield srv
    srv.released.set()
    _finish_lookups()
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=5)


def _finish_lookups() -> None:
    for thread in [t for t in threading.enumerate() if t.name == "link-titles"]:
        thread.join(TIMEOUT_S)
        assert not thread.is_alive(), "a lookup thread is stuck"


@pytest.mark.skipif(not parse.ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_the_playlist_shows_a_direct_link_by_the_file_name_of_its_server(
    download_server, monkeypatch
):
    monkeypatch.setattr(resolve_title, "_fetch_header_name", FETCH_HEADER_NAME)
    # The environment may name a proxy, which urllib would ask instead.
    monkeypatch.setenv("no_proxy", "*")
    config.write_trusted_domains(True, ["127.0.0.1"])
    port = download_server.server_address[1]
    link = f"http://127.0.0.1:{port}/1/download"
    untrusted = f"http://localhost:{port}/2/download"
    monkeypatch.setattr(
        server, "_sp", lambda: SimpleNamespace(get_playlist=lambda: [link, untrusted])
    )
    http = server.app.test_client()

    def shown() -> dict[str, tuple]:
        displays = http.get("/api/syncplay_playlist").get_json()["displays"]
        return {entry: (d["title"], d["episode"], d["fileName"]) for entry, d in displays.items()}

    by_url = {link: ("download", None, "download"), untrusted: ("download", None, "download")}
    assert shown() == by_url
    assert download_server.asked.wait(TIMEOUT_S), "the server was not asked"
    assert shown() == by_url

    download_server.released.set()
    _finish_lookups()

    assert shown() == {
        link: ("Example Show", 5, "[Kumo] Example Show - 05.mkv"),
        untrusted: ("download", None, "download"),
    }
    assert download_server.requests == [("HEAD", f"127.0.0.1:{port}", "/1/download")]

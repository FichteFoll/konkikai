"""File name rules rewrite the name aniparse receives, and their HTTP route."""

from __future__ import annotations

from pathlib import Path

import pytest

from konkikai.anilist import overrides as anilist_overrides
from konkikai.anilist import sync as anilist_sync
from konkikai.anilist import targets
from konkikai.media import name_rules, parse, resolve_title
from konkikai.web import events, server
from konkikai.web.dual_server import ENV_KEY

LOCAL = {ENV_KEY: "local"}
EXAMPLE_RULE = r"s/^(Example Show) (\d+) - .*?(v\d+)?\.mkv$/$1 - $2$3.mkv/"


class _RecordingAniparse:
    """Stands in for the `aniparse` module and for the parsers it builds."""

    def __init__(self) -> None:
        self.received: list[str] = []

    def Aniparse(self, titles=None) -> _RecordingAniparse:  # ruff: ignore[non-lowercase-function-name] - the module's class name
        return self

    def parse(self, name: str) -> dict:
        self.received.append(name)
        return {"series": [{"title": "Example Show", "episode": [{"number": 5}]}]}


class _RecordingHub:
    def __init__(self) -> None:
        self.notified: list[str] = []

    def notify(self, *topics: str) -> None:
        self.notified.extend(topics)


@pytest.fixture
def aniparse(monkeypatch):
    fake = _RecordingAniparse()
    monkeypatch.setattr(parse, "_aniparse", fake)
    monkeypatch.setattr(parse, "ANIPARSE_AVAILABLE", True)
    parse._parse_name.cache_clear()
    yield fake
    parse._parse_name.cache_clear()


@pytest.fixture
def forgotten(monkeypatch):
    calls: list[None] = []
    monkeypatch.setattr(anilist_sync, "forget_reported", lambda: calls.append(None) or 0)
    return calls


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    path = tmp_path / "config.toml"
    path.write_text('[media]\ndirectories = ["/x"]\n', encoding="utf-8")
    monkeypatch.setenv("KONKIKAI_CONFIG", str(path))
    hub = _RecordingHub()
    monkeypatch.setattr(events, "get_hub", lambda: hub)
    return server.app.test_client(), path, hub


def test_aniparse_receives_the_original_name_without_rules(aniparse):
    assert parse.episode_number("/x/Example Show 05 - Title.mkv") == 5
    assert aniparse.received == ["Example Show 05 - Title.mkv"]


def test_aniparse_receives_the_rewritten_name(aniparse):
    name_rules.install([EXAMPLE_RULE])

    assert parse.episode_number("/x/Example Show 05 - Title.mkv") == 5
    assert aniparse.received == ["Example Show - 05.mkv"]


def link_display(
    title: str, *, resolved: bool = True, channel: str | None = "Cat", episode: int | None = None
) -> dict:
    return {
        "title": title,
        "episode": episode,
        "episodeTitle": None,
        "year": None,
        "kind": None,
        "videoLink": True,
        "titleResolved": resolved,
        "channel": channel,
    }


def test_playlist_displays_of_links_carry_their_looked_up_title(aniparse, monkeypatch):
    known = "https://www.youtube.com/watch?v=known"
    without_channel = "https://vimeo.com/1"
    unknown = "https://www.youtube.com/watch?v=unknown"
    file_display = {
        "title": "Example Show",
        "episode": 5,
        "episodeTitle": None,
        "year": None,
        "kind": None,
    }
    infos = {
        known: resolve_title.LinkInfo("Example Show Episode 7", "link:youtube:channel:a", "Cat"),
        without_channel: resolve_title.LinkInfo("A Video", "link:vimeo:video:1", None),
    }
    monkeypatch.setattr(resolve_title, "link_info", infos.get)

    displays = parse.playlist_displays(
        [
            "/x/Example Show 05.mkv",
            known,
            without_channel,
            unknown,
            "-------------------------[Friday]-------------------------",
            "/y/Example Show 05.mkv",
        ]
    )

    assert displays == {
        "/x/Example Show 05.mkv": file_display,
        known: link_display("Example Show Episode 7", resolved=True, channel="Cat"),
        without_channel: link_display("A Video", resolved=True, channel=None),
        unknown: link_display("YouTube video", resolved=False, channel=None),
        "/y/Example Show 05.mkv": file_display,
    }
    # The titles are read for a match by hand, but never the URLs.
    assert set(aniparse.received) == {"Example Show 05.mkv", "Example Show Episode 7", "A Video"}


@pytest.mark.skipif(not parse.ANIPARSE_AVAILABLE, reason="aniparse not installed")
@pytest.mark.parametrize(
    ("title", "shown", "episode"),
    [
        ("Frieren (2023) Season 2 Episode 5 Reaction", "Frieren (2023) S2", 5),
        ("Frieren Trailer [1080p]", "Frieren Trailer [1080p]", None),
        ("Frieren - Episode 1...", "Frieren - Episode 1...", None),
        ("Episode 5", "Episode 5", 5),
    ],
)
def test_playlist_displays_of_a_link_matched_by_hand(monkeypatch, title, shown, episode):
    link = "https://www.youtube.com/watch?v=known"
    info = resolve_title.LinkInfo(title, "link:youtube:channel:a", "Cat")
    monkeypatch.setattr(resolve_title, "link_info", {link: info}.get)
    assert parse.playlist_displays([link]) == {link: link_display(title)}

    key = targets.mapping_key(link)
    anilist_overrides.set_override(key.query, {"id": 154587}, scope=key.scope)

    assert parse.playlist_displays([link]) == {link: link_display(shown, episode=episode)}


def test_a_matched_link_keeps_its_title_without_aniparse(monkeypatch):
    monkeypatch.setattr(parse, "ANIPARSE_AVAILABLE", False)
    parse._parse_name.cache_clear()
    link = "https://www.youtube.com/watch?v=known"
    info = resolve_title.LinkInfo("Frieren Episode 5", "link:youtube:channel:a", "Cat")
    monkeypatch.setattr(resolve_title, "link_info", {link: info}.get)
    key = targets.mapping_key(link)
    anilist_overrides.set_override(key.query, {"id": 154587}, scope=key.scope)

    displays = parse.playlist_displays([link])
    parse._parse_name.cache_clear()

    assert displays == {link: link_display("Frieren Episode 5", episode=5)}


def test_playlist_displays_are_null_without_aniparse(monkeypatch):
    monkeypatch.setattr(parse, "ANIPARSE_AVAILABLE", False)

    assert parse.playlist_displays(["/x/a.mkv"]) == {"/x/a.mkv": None}


def test_the_file_name_of_a_direct_link_is_sent_without_aniparse(monkeypatch):
    monkeypatch.setattr(parse, "ANIPARSE_AVAILABLE", False)
    link = "https://files.example.org/dl/Show%20-%2005.mkv"

    assert parse.playlist_displays([link]) == {
        link: {
            "title": None,
            "episode": None,
            "episodeTitle": None,
            "year": None,
            "kind": None,
            "fileName": "Show - 05.mkv",
        }
    }


def test_saved_rules_apply_to_the_playlist_displays(aniparse, client, forgotten):
    http, _, hub = client
    rev = name_rules.revision()

    saved = http.post(
        "/api/name_rules", json={"rules": [f"  {EXAMPLE_RULE} ", ""]}, environ_base=LOCAL
    )

    assert saved.status_code == 200
    assert saved.get_json() == {"ok": True, "rules": [EXAMPLE_RULE]}
    assert http.get("/api/name_rules", environ_base=LOCAL).get_json() == {
        "ok": True,
        "rules": [EXAMPLE_RULE],
    }
    assert "parsing" in hub.notified
    assert "playlist" in hub.notified
    assert "subplaylists" in hub.notified
    assert forgotten, "the playing episode must sync again under the new rules"
    assert name_rules.revision() > rev

    displays = parse.playlist_displays(["/x/Example Show 05 - Title.mkv"])

    assert list(displays) == ["/x/Example Show 05 - Title.mkv"]
    assert aniparse.received == ["Example Show - 05.mkv"]


@pytest.mark.skipif(not parse.ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_aniparse_reads_the_rewritten_name():
    name = "1997 - Serien - 55 - Berserk 01.mkv"
    name_rules.install([r"s/^\d+ - Serien - \d+ - //"])
    expected = {
        "title": "Berserk",
        "episode": 1,
        "episodeTitle": None,
        "year": None,
        "kind": None,
    }

    assert parse.playlist_displays([name])[name] == expected


def test_an_invalid_rule_is_rejected_and_nothing_is_written(client, forgotten):
    http, toml, hub = client
    before = toml.read_bytes()

    response = http.post("/api/name_rules", json={"rules": ["s/(/x/"]}, environ_base=LOCAL)

    assert response.status_code == 400
    payload = response.get_json()
    assert payload["ok"] is False
    assert "file name rule 1" in payload["error"]
    assert toml.read_bytes() == before
    assert hub.notified == []
    assert forgotten == []


@pytest.mark.parametrize("body", [{}, {"rules": "s/a/b/"}, {"rules": ["s/a/b/", 1]}])
def test_rules_must_be_a_list_of_strings(client, body):
    http, toml, _ = client
    before = toml.read_bytes()

    response = http.post("/api/name_rules", json=body, environ_base=LOCAL)

    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": "rules must be a list of strings"}
    assert toml.read_bytes() == before


def test_get_reports_an_invalid_hand_edited_rule(client):
    http, toml, _ = client
    toml.write_text('[media]\nname_rules = ["s/a/b/", " ", "s/(/x/"]\n', encoding="utf-8")

    payload = http.get("/api/name_rules", environ_base=LOCAL).get_json()

    assert payload["ok"] is True
    assert payload["rules"] == ["s/a/b/", "s/(/x/"]
    assert payload["error"].startswith("file name rule 2: invalid pattern")

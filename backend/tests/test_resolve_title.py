"""The settings of the link title lookup and their HTTP route."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from konkikai import config
from konkikai.anilist import sync as anilist_sync
from konkikai.media import parse, resolve_title
from konkikai.web import events, server
from konkikai.web.dual_server import ENV_KEY

LOCAL = {ENV_KEY: "local"}
LAN = {ENV_KEY: "lan"}
YOUTUBE_URL = "https://www.youtube.com/watch?v=x"
DEFAULT_HOSTS = [
    "youtube.com",
    "youtube-nocookie.com",
    "youtu.be",
    "vimeo.com",
    "x.com",
    "twitter.com",
    "reddit.com",
    "redd.it",
]


class _RecordingHub:
    def __init__(self) -> None:
        self.notified: list[str] = []

    def notify(self, *topics: str) -> None:
        self.notified.extend(topics)


@pytest.fixture
def toml(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "config.toml"
    path.write_text('[media]\ndirectories = ["/x"]\n', encoding="utf-8")
    monkeypatch.setenv("KONKIKAI_CONFIG", str(path))
    return path


@pytest.fixture
def forgotten(monkeypatch):
    calls: list[None] = []
    monkeypatch.setattr(anilist_sync, "forget_reported", lambda: calls.append(None) or 0)
    return calls


@pytest.fixture
def client(toml: Path, forgotten, monkeypatch):
    hub = _RecordingHub()
    monkeypatch.setattr(events, "get_hub", lambda: hub)
    return server.app.test_client(), toml, hub


def _media_table(toml: Path) -> dict:
    return tomllib.loads(toml.read_text(encoding="utf-8"))["media"]


# --- hosts ---


@pytest.mark.parametrize(
    ("hostname", "expected"),
    [
        ("youtube.com", True),
        ("www.youtube.com", True),
        ("WWW.YouTube.COM", True),
        ("music.youtube.com", True),
        ("v.redd.it", True),
        ("notyoutube.com", False),
        ("youtube.com.example.org", False),
        ("example.org", False),
        ("", False),
    ],
)
def test_default_hosts_include_their_subdomains(hostname, expected):
    assert resolve_title.is_platform_host(hostname) is expected


def test_an_added_host_is_a_video_site_also_while_the_lookup_is_off(toml):
    resolve_title.save(enabled=False, hosts=["example.org"])

    assert resolve_title.is_platform_url("https://videos.example.org/a")
    assert not resolve_title.is_platform_url("https://notexample.org/a")


def test_youtube_stays_a_video_site_without_the_lookup(toml):
    resolve_title.save(enabled=False, hosts=[])

    assert resolve_title.is_platform_url(YOUTUBE_URL)


def test_a_link_with_an_invalid_port_is_a_video_site_but_not_looked_up(toml):
    link = "https://youtube.com:99999/Example Show - 05.mkv"

    assert resolve_title.is_platform_url(link)
    assert not resolve_title.is_resolvable(link)


def test_links_on_listed_hosts_are_resolvable(toml):
    assert resolve_title.is_resolvable(YOUTUBE_URL)

    resolve_title.save(hosts=["example.org"])

    assert resolve_title.is_resolvable("https://www.example.org/a")
    assert resolve_title.is_resolvable("http://videos.example.org:8080/a")


@pytest.mark.parametrize(
    ("changes", "raw"),
    [
        ({"enabled": False}, YOUTUBE_URL),
        ({"hosts": []}, YOUTUBE_URL),
        ({"hosts": ["example.org"]}, YOUTUBE_URL),
        ({"enabled": True}, "https://example.org/a"),
        ({"enabled": True}, "/media/youtube.com/a.mkv"),
        ({"enabled": True}, "ftp://youtube.com/a"),
        ({"enabled": True}, "https://[Kumo] youtube.com"),
    ],
)
def test_other_entries_are_not_resolvable(toml, changes, raw):
    resolve_title.save(**changes)

    assert not resolve_title.is_resolvable(raw)


# --- settings ---


def test_saved_hosts_are_cleaned(toml):
    saved = resolve_title.save(
        hosts=[" WWW.Example.org ", "", "example.org", "videos.example-site.co.uk"]
    )

    hosts = ("example.org", "videos.example-site.co.uk")
    assert saved == resolve_title.Settings(enabled=True, hosts=hosts)
    assert resolve_title.settings() == saved
    assert _media_table(toml)["link_title_hosts"] == list(hosts)


@pytest.mark.parametrize(
    "host",
    ["https://x.org/a", "localhost", "example.org/a", "example.org:8080", "a..b", "*.example.org"],
)
def test_an_invalid_host_is_rejected_and_nothing_is_written(toml, host):
    before = toml.read_bytes()
    installed = resolve_title.settings()

    with pytest.raises(ValueError, match="link title host 2: ") as excinfo:
        resolve_title.save(enabled=False, hosts=["", "example.org", host])

    assert str(excinfo.value) == (
        f'link title host 2: "{host}" is not a host name such as youtube.com'
    )
    assert toml.read_bytes() == before
    assert resolve_title.settings() == installed


def test_invalid_hosts_in_the_file_are_skipped(toml, caplog):
    toml.write_text(
        '[media]\nlink_title_hosts = ["https://x.org/a", "Example.org"]\n', encoding="utf-8"
    )

    assert resolve_title.settings() == resolve_title.Settings(enabled=True, hosts=("example.org",))
    assert "https://x.org/a" in caplog.text


@pytest.mark.parametrize("line", ['resolve_link_titles = "no"', 'link_title_hosts = "x.org"'])
def test_a_wrong_type_in_the_file_switches_the_lookup_off(toml, caplog, line):
    toml.write_text(f"[media]\n{line}\n", encoding="utf-8")

    assert resolve_title.settings() == resolve_title.Settings(
        enabled=False, hosts=config.DEFAULT_LINK_TITLE_HOSTS
    )
    assert "link title settings not loaded" in caplog.text


def test_a_save_changes_the_revision_of_the_parse_settings(toml):
    rev = parse.revision()

    resolve_title.save(hosts=["example.org"])

    assert parse.revision() > rev


# --- route ---


def test_get_answers_the_defaults_to_everyone(client):
    http, _, _ = client

    assert http.get("/api/link_titles", environ_base=LAN).get_json() == {
        "ok": True,
        "enabled": True,
        "hosts": DEFAULT_HOSTS,
        "available": False,
    }


def test_get_reports_an_installed_yt_dlp(client, monkeypatch):
    http, _, _ = client
    monkeypatch.setattr(resolve_title, "YT_DLP", "/usr/bin/yt-dlp")

    assert http.get("/api/link_titles", environ_base=LOCAL).get_json().get("available") is True


def test_a_post_with_one_key_applies_at_once_and_keeps_the_other(client, forgotten):
    http, toml, hub = client
    expected = {"ok": True, "enabled": True, "hosts": ["example.org"], "available": False}

    saved = http.post("/api/link_titles", json={"hosts": ["example.org"]}, environ_base=LOCAL)

    assert (saved.status_code, saved.get_json()) == (200, expected)
    assert hub.notified == ["parsing", "playlist", "subplaylists"]
    assert forgotten, "the playing entry must sync again under the new hosts"
    assert resolve_title.is_resolvable("https://example.org/a")
    assert _media_table(toml) == {"directories": ["/x"], "link_title_hosts": ["example.org"]}

    saved = http.post("/api/link_titles", json={"enabled": False}, environ_base=LOCAL)

    assert (saved.status_code, saved.get_json()) == (200, {**expected, "enabled": False})
    assert http.get("/api/link_titles", environ_base=LOCAL).get_json() == saved.get_json()
    assert not resolve_title.is_resolvable("https://example.org/a")
    assert _media_table(toml) == {
        "directories": ["/x"],
        "link_title_hosts": ["example.org"],
        "resolve_link_titles": False,
    }


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"enabled": 1},
        {"enabled": None},
        {"hosts": "example.org"},
        {"hosts": ["example.org", 1]},
        {"enabled": "no", "hosts": ["example.org"]},
        {"enabled": False, "hosts": ["https://x.org/a"]},
    ],
)
def test_an_invalid_body_is_rejected_and_nothing_is_written(client, forgotten, body):
    http, toml, hub = client
    before = toml.read_bytes()

    response = http.post("/api/link_titles", json=body, environ_base=LOCAL)

    assert response.status_code == 400
    assert response.get_json()["ok"] is False
    assert response.get_json()["error"]
    assert toml.read_bytes() == before
    assert hub.notified == []
    assert forgotten == []


def test_a_wrong_type_under_the_other_key_fails_the_save(client, forgotten):
    http, toml, hub = client
    toml.write_text('[media]\nresolve_link_titles = "no"\n', encoding="utf-8")
    before = toml.read_bytes()

    response = http.post("/api/link_titles", json={"hosts": ["example.org"]}, environ_base=LOCAL)

    assert response.status_code == 500
    assert "media.resolve_link_titles must be a boolean" in response.get_json()["error"]
    assert toml.read_bytes() == before
    assert hub.notified == []
    assert forgotten == []
    assert not resolve_title.is_platform_url("https://example.org/a")


@pytest.mark.parametrize("changes", [{"enabled": False}, {"hosts": ["example.org"]}])
def test_the_title_route_refuses_links_that_are_not_looked_up(client, changes):
    http, _, _ = client
    path = "/api/resolve_title"
    assert http.get(path, query_string={"url": YOUTUBE_URL}).status_code == 501  # no yt-dlp

    resolve_title.save(**changes)

    assert http.get(path, query_string={"url": YOUTUBE_URL}).status_code == 400

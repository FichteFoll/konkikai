"""The link title lookup, its settings and their HTTP routes."""

from __future__ import annotations

import json
import subprocess
import threading
import tomllib
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from konkikai import config, winproc
from konkikai.anilist import sync as anilist_sync
from konkikai.media import parse, resolve_title
from konkikai.media.resolve_title import LinkInfo
from konkikai.web import events, server
from konkikai.web.dual_server import ENV_KEY

LOCAL = {ENV_KEY: "local"}
LAN = {ENV_KEY: "lan"}
YOUTUBE_URL = "https://www.youtube.com/watch?v=x"
OTHER_URL = "https://youtu.be/other"
CHANNEL_ID = "UC" + "a-_4" * 5 + "zz"
# Only a broken test waits this long.
TIMEOUT_S = 20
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


# --- lookup ---


class _FakeYtDlp:
    """Stands in for `winproc.run`, answering with `answers`, or with a title made from the URL.

    An answer is yt-dlp's output, an exception to raise, or `None` for a failed run.
    """

    def __init__(self) -> None:
        self.urls: list[str] = []
        self.answers: dict[str, Any] = {}
        self.started = threading.Semaphore(0)
        self.released = threading.Event()
        self.released.set()

    def run(self, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        url = cmd[-1]
        self.urls.append(url)
        self.started.release()
        assert self.released.wait(TIMEOUT_S)
        answer = self.answers.get(url, {"id": "1", "title": f"Title of {url}"})
        if isinstance(answer, Exception):
            raise answer
        if answer is None:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="ERROR")
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(answer), stderr="")

    def wait_for_start(self) -> None:
        assert self.started.acquire(timeout=TIMEOUT_S), "yt-dlp was not run"


def _finish_lookups() -> None:
    """Wait until every lookup thread has ended."""
    while threads := [t for t in threading.enumerate() if t.name == "link-titles"]:
        for thread in threads:
            thread.join(TIMEOUT_S)
            assert not thread.is_alive(), "a lookup thread is stuck"


@pytest.fixture
def yt_dlp(toml, monkeypatch):
    fake = _FakeYtDlp()
    monkeypatch.setattr(winproc, "run", fake.run)
    monkeypatch.setattr(resolve_title, "YT_DLP", "/usr/bin/yt-dlp")
    yield fake
    fake.released.set()
    _finish_lookups()


@pytest.fixture
def hub(monkeypatch) -> _RecordingHub:
    recording = _RecordingHub()
    monkeypatch.setattr(events, "get_hub", lambda: recording)
    return recording


@pytest.fixture
def clock(monkeypatch) -> SimpleNamespace:
    """The clock of the retries, which stands still at `now`."""
    fake = SimpleNamespace(now=1000.0)
    fake.monotonic = lambda: fake.now
    monkeypatch.setattr(resolve_title, "time", fake)
    return fake


def _looked_up(url: str) -> LinkInfo | None:
    """What is known about a link once its lookup has ended."""
    resolve_title.link_info(url)
    _finish_lookups()
    return resolve_title.link_info(url)


def test_the_playlist_does_not_wait_for_yt_dlp(yt_dlp, hub, monkeypatch):
    sp = SimpleNamespace(get_playlist=lambda: [YOUTUBE_URL])
    monkeypatch.setattr(server, "_sp", lambda: sp)
    http = server.app.test_client()
    yt_dlp.answers[YOUTUBE_URL] = {"title": "A Video", "channel_id": CHANNEL_ID, "channel": "Cat"}
    yt_dlp.released.clear()

    def shown() -> tuple:
        payload = http.get("/api/syncplay_playlist", environ_base=LOCAL).get_json()
        display = payload["displays"].get(YOUTUBE_URL) or {}
        return tuple(display.get(key) for key in ("title", "titleResolved", "channel"))

    assert shown() == ("YouTube video", False, None)
    yt_dlp.wait_for_start()
    assert shown() == ("YouTube video", False, None)
    assert hub.notified == []

    yt_dlp.released.set()
    _finish_lookups()

    assert hub.notified == ["playlist", "subplaylists"]
    assert shown() == ("A Video", True, "Cat")


def _title_of(url):
    info = resolve_title.link_info(url)
    return info.title if info else None


def test_a_link_is_looked_up_once(yt_dlp):
    yt_dlp.released.clear()
    assert _title_of(YOUTUBE_URL) is None
    yt_dlp.wait_for_start()
    assert _title_of(YOUTUBE_URL) is None

    yt_dlp.released.set()
    _finish_lookups()

    assert _title_of(YOUTUBE_URL) == f"Title of {YOUTUBE_URL}"
    assert _title_of(f" {YOUTUBE_URL}#t=10") == f"Title of {YOUTUBE_URL}"
    _finish_lookups()
    assert yt_dlp.urls == [YOUTUBE_URL]


def test_yt_dlp_gets_the_url_without_credentials(yt_dlp):
    assert _looked_up("https://me:secret@youtu.be/other") is not None
    assert yt_dlp.urls == [OTHER_URL]


@pytest.mark.parametrize("changes", [{"enabled": False}, {"hosts": ["example.org"]}])
def test_links_that_may_not_be_looked_up_start_no_run(yt_dlp, changes):
    resolve_title.save(**changes)

    assert _looked_up(YOUTUBE_URL) is None
    assert yt_dlp.urls == []


def test_nothing_is_queued_without_yt_dlp(yt_dlp, monkeypatch):
    monkeypatch.setattr(resolve_title, "YT_DLP", None)

    assert _looked_up(YOUTUBE_URL) is None
    assert yt_dlp.urls == []
    assert not resolve_title._store, "a lookup was queued and failed"


def test_a_known_title_is_not_returned_while_the_lookup_is_off(yt_dlp):
    assert _looked_up(YOUTUBE_URL) is not None

    resolve_title.save(enabled=False)
    assert resolve_title.link_info(YOUTUBE_URL) is None

    resolve_title.save(enabled=True)
    assert resolve_title.link_info(YOUTUBE_URL) is not None
    assert yt_dlp.urls == [YOUTUBE_URL]


def test_five_links_are_looked_up_at_a_time(yt_dlp):
    urls = [f"https://youtu.be/{n}" for n in range(7)]
    yt_dlp.released.clear()
    for url in urls:
        resolve_title.link_info(url)
    for _ in range(5):
        yt_dlp.wait_for_start()

    assert resolve_title._threads == 5
    assert sorted(yt_dlp.urls) == urls[:5]

    yt_dlp.released.set()
    _finish_lookups()

    assert [_title_of(url) for url in urls] == [f"Title of {url}" for url in urls]
    assert len(yt_dlp.urls) == len(urls)


class _HookedLock:
    """A lock that calls `after_release` once a lookup thread has released it `count` times."""

    def __init__(self, count: int, after_release: Callable[[], object]) -> None:
        self._lock = threading.Lock()
        self._left = count
        self._after_release = after_release

    def __enter__(self) -> None:
        self._lock.acquire()

    def __exit__(self, *exc_info: object) -> None:
        self._lock.release()
        if threading.current_thread().name != "link-titles":
            return
        self._left -= 1
        if self._left == 0:
            self._after_release()


@pytest.mark.parametrize("releases", [1, 2, 3])
def test_a_link_queued_as_the_last_thread_ends_is_still_looked_up(yt_dlp, monkeypatch, releases):
    """The thread takes the URL, stores the result and sees the empty queue, each under the lock.

    With one thread, a link queued between any two steps depends on that thread,
    and one queued after the last step on a new one.
    """
    asked = threading.Event()

    def ask() -> None:
        asked.set()
        resolve_title.link_info(OTHER_URL)

    monkeypatch.setattr(resolve_title, "_LOOKUP_THREADS", 1)
    monkeypatch.setattr(resolve_title, "_store_lock", _HookedLock(releases, ask))

    resolve_title.link_info(YOUTUBE_URL)
    _finish_lookups()

    assert asked.is_set()
    assert yt_dlp.urls == [YOUTUBE_URL, OTHER_URL]
    assert _title_of(OTHER_URL) == f"Title of {OTHER_URL}"
    assert resolve_title._threads == 0


def test_a_queued_link_is_not_run_once_the_lookup_is_off(yt_dlp, monkeypatch):
    monkeypatch.setattr(resolve_title, "_LOOKUP_THREADS", 1)
    yt_dlp.released.clear()
    resolve_title.link_info(YOUTUBE_URL)
    yt_dlp.wait_for_start()
    resolve_title.link_info(OTHER_URL)

    resolve_title.save(enabled=False)
    yt_dlp.released.set()
    _finish_lookups()
    assert yt_dlp.urls == [YOUTUBE_URL]

    resolve_title.save(enabled=True)
    assert _looked_up(OTHER_URL) is not None
    assert yt_dlp.urls == [YOUTUBE_URL, OTHER_URL]


@pytest.mark.parametrize(
    "failure", [None, subprocess.TimeoutExpired("yt-dlp", 45), RuntimeError("unexpected")]
)
def test_a_failed_run_is_retried_after_a_while(yt_dlp, hub, clock, failure):
    yt_dlp.answers[YOUTUBE_URL] = failure
    assert _looked_up(YOUTUBE_URL) is None
    clock.now += resolve_title.RETRY_S - 1
    assert _looked_up(YOUTUBE_URL) is None
    assert yt_dlp.urls == [YOUTUBE_URL]
    assert hub.notified == []

    del yt_dlp.answers[YOUTUBE_URL]
    clock.now += 1

    assert _looked_up(YOUTUBE_URL) is not None
    assert yt_dlp.urls == [YOUTUBE_URL] * 2


def test_an_unexpected_failure_does_not_end_the_thread(yt_dlp, monkeypatch, caplog):
    monkeypatch.setattr(resolve_title, "_LOOKUP_THREADS", 1)
    yt_dlp.answers[YOUTUBE_URL] = RuntimeError("unexpected")
    yt_dlp.released.clear()
    resolve_title.link_info(YOUTUBE_URL)
    resolve_title.link_info(OTHER_URL)

    yt_dlp.released.set()
    _finish_lookups()

    assert _title_of(OTHER_URL) == f"Title of {OTHER_URL}"
    assert YOUTUBE_URL in caplog.text
    assert not resolve_title._pending


def test_saved_settings_retry_a_failed_run(yt_dlp, clock):
    yt_dlp.answers[YOUTUBE_URL] = None
    assert _looked_up(YOUTUBE_URL) is None
    del yt_dlp.answers[YOUTUBE_URL]

    resolve_title.save(enabled=True)

    assert _looked_up(YOUTUBE_URL) is not None
    assert yt_dlp.urls == [YOUTUBE_URL] * 2


def test_a_page_without_a_title_is_not_looked_up_again(yt_dlp, hub, clock):
    yt_dlp.answers[YOUTUBE_URL] = {"id": "x", "title": " ", "entries": []}
    assert _looked_up(YOUTUBE_URL) is None

    clock.now += 10 * resolve_title.RETRY_S
    resolve_title.save(enabled=True)

    assert _looked_up(YOUTUBE_URL) is None
    assert yt_dlp.urls == [YOUTUBE_URL]
    assert hub.notified == []


def test_the_oldest_links_are_forgotten_beyond_the_limit(yt_dlp, monkeypatch):
    monkeypatch.setattr(resolve_title, "_STORE_MAX", 2)
    urls = [f"https://youtu.be/{n}" for n in range(3)]
    for url in urls:
        assert _looked_up(url) is not None

    assert list(resolve_title._store) == urls[1:]


def test_a_thread_of_an_older_generation_changes_nothing(yt_dlp, hub):
    yt_dlp.released.clear()
    resolve_title.link_info(YOUTUBE_URL)
    yt_dlp.wait_for_start()
    with resolve_title._store_lock:
        resolve_title._generation += 1
        resolve_title._threads = 3
        resolve_title._queue.append(OTHER_URL)

    yt_dlp.released.set()
    _finish_lookups()

    assert yt_dlp.urls == [YOUTUBE_URL]
    assert not resolve_title._store
    assert resolve_title._threads == 3
    assert hub.notified == []


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (YOUTUBE_URL, "YouTube video"),
        ("https://youtu.be/x", "YouTube video"),
        ("https://www.youtube-nocookie.com/embed/x", "YouTube video"),
        ("https://player.vimeo.com/video/1", "Vimeo video"),
        ("https://x.com/a/status/1", "X video"),
        ("https://mobile.twitter.com/a/status/1", "X video"),
        ("https://old.reddit.com/r/a/comments/1", "Reddit video"),
        ("https://v.redd.it/1", "Reddit video"),
        ("https://WWW.Example.org:8080/a", "example.org video"),
        ("https://videos.example.org/a", "videos.example.org video"),
    ],
)
def test_placeholders_name_the_site(url, expected):
    assert resolve_title.placeholder_title(url) == expected


# --- what yt-dlp's output says about a link ---

LIVE_TITLE = "Cat Stream 2026-12-26 10:00"


@pytest.mark.parametrize(
    ("live", "expected"), [(True, "Cat Stream"), (False, LIVE_TITLE), (None, LIVE_TITLE)]
)
def test_the_date_is_dropped_from_the_title_of_a_live_stream(yt_dlp, live, expected):
    yt_dlp.answers[YOUTUBE_URL] = {"id": "x", "title": LIVE_TITLE, "is_live": live}

    info = _looked_up(YOUTUBE_URL)

    assert info is not None
    assert info.title == expected


REDDIT_URL = "https://www.reddit.com/r/anime/comments/1/a"


@pytest.mark.parametrize(
    ("url", "output", "expected"),
    [
        pytest.param(
            YOUTUBE_URL,
            {"id": "x", "channel_id": CHANNEL_ID, "channel": "Cat", "uploader": "Other"},
            (f"link:youtube:channel:{CHANNEL_ID}", "Cat"),
            id="youtube",
        ),
        pytest.param(
            OTHER_URL,
            {"id": "x", "channel_id": CHANNEL_ID, "uploader": "Cat"},
            (f"link:youtube:channel:{CHANNEL_ID}", "Cat"),
            id="youtube, uploader as the name",
        ),
        pytest.param(
            YOUTUBE_URL,
            {"id": "x", "channel_id": CHANNEL_ID},
            (f"link:youtube:channel:{CHANNEL_ID}", CHANNEL_ID),
            id="youtube, id without a name",
        ),
        pytest.param(
            YOUTUBE_URL,
            {"id": "x", "channel_id": CHANNEL_ID + "a", "channel": "Cat"},
            ("link:youtube:video:x", None),
            id="youtube, malformed channel id",
        ),
        pytest.param(
            YOUTUBE_URL,
            {"id": "x", "uploader": "Cat", "uploader_id": "@cat"},
            ("link:youtube:video:x", None),
            id="youtube, without a channel id",
        ),
        pytest.param(YOUTUBE_URL, {}, (f"link:url:{YOUTUBE_URL}", None), id="without any id"),
        pytest.param(
            "https://x.com/cat/status/1",
            {"id": "1", "channel_id": "42", "uploader": "Cat", "uploader_id": "cat"},
            ("link:x:channel:42", "Cat"),
            id="x",
        ),
        pytest.param(
            "https://twitter.com/cat/status/1",
            {"id": "1", "channel_id": "cat", "uploader": "Cat", "uploader_id": "cat"},
            ("link:x:video:1", None),
            id="x, screen name only",
        ),
        pytest.param(
            "https://vimeo.com/channels/staffpicks/1",
            {"id": "1", "channel_id": "staffpicks", "uploader_id": "user1", "uploader": "Cat"},
            ("link:vimeo:channel:user1", "Cat"),
            id="vimeo",
        ),
        pytest.param(
            "https://vimeo.com/channels/staffpicks/1",
            {"id": "1", "channel_id": "staffpicks", "uploader": "Cat"},
            ("link:vimeo:video:1", None),
            id="vimeo, curated channel only",
        ),
        pytest.param(
            REDDIT_URL,
            {
                "id": "x",
                "extractor_key": "Youtube",
                "channel_id": "anime",
                "channel": "anime",
                "uploader": "cat",
            },
            ("link:reddit:channel:cat", "cat"),
            id="reddit, youtube video",
        ),
        pytest.param(
            "https://v.redd.it/1",
            {"id": "1", "channel_id": "anime", "uploader": "[deleted]"},
            ("link:reddit:video:1", None),
            id="reddit, deleted author",
        ),
        pytest.param(
            "https://www.example.org/a",
            {"id": "1", "uploader_id": "7", "channel_id": "8", "uploader": "Cat"},
            ("link:example.org:channel:7", "Cat"),
            id="other host",
        ),
        pytest.param(
            "https://example.com/a",
            {"id": "1", "uploader_id": "7", "uploader": "Cat"},
            ("link:example.com:channel:7", "Cat"),
            id="same id on another host",
        ),
        pytest.param(
            "https://example.com/a",
            {"id": "1", "channel_id": "8", "channel": "Cat"},
            ("link:example.com:channel:8", "Cat"),
            id="other host, channel id only",
        ),
        pytest.param(
            "https://example.com/a",
            {"id": "1"},
            ("link:example.com:video:1", None),
            id="other host, no channel",
        ),
    ],
)
def test_the_scope_names_the_channel_of_a_link(yt_dlp, url, output, expected):
    resolve_title.save(hosts=[*DEFAULT_HOSTS, "example.org", "example.com"])
    yt_dlp.answers[url] = {"title": "A Video", **output}

    assert _looked_up(url) == LinkInfo("A Video", *expected)


def test_a_playlist_without_a_title_is_read_from_its_first_entry(yt_dlp):
    entry = {"id": "e", "title": "First", "channel_id": CHANNEL_ID, "channel": "Cat"}
    yt_dlp.answers[YOUTUBE_URL] = {
        "id": "p",
        "channel_id": "UC" + "b" * 22,
        "channel": "Other",
        "entries": [entry, {"id": "f", "title": "Second"}],
    }

    assert _looked_up(YOUTUBE_URL) == LinkInfo("First", f"link:youtube:channel:{CHANNEL_ID}", "Cat")


def test_reddit_posts_have_their_full_title(yt_dlp):
    yt_dlp.answers[REDDIT_URL] = {"id": "1", "title": "A long...", "alt_title": "A long title"}
    yt_dlp.answers[YOUTUBE_URL] = {"id": "1", "title": "A title", "alt_title": "Another"}

    assert _looked_up(REDDIT_URL) == LinkInfo("A long title", "link:reddit:video:1", None)
    assert _looked_up(YOUTUBE_URL) == LinkInfo("A title", "link:youtube:video:1", None)


def test_the_title_route_shares_the_known_titles(yt_dlp, hub):
    http = server.app.test_client()

    def ask() -> dict:
        query = {"url": YOUTUBE_URL}
        return http.get("/api/resolve_title", query_string=query, environ_base=LAN).get_json()

    expected = {"title": f"Title of {YOUTUBE_URL}", "url": YOUTUBE_URL}
    assert ask() == expected
    assert _title_of(YOUTUBE_URL) == expected["title"]
    assert hub.notified == ["playlist", "subplaylists"]
    assert ask() == expected
    assert yt_dlp.urls == [YOUTUBE_URL]

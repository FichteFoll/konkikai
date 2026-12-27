"""The link title lookup, its settings and their HTTP routes."""

from __future__ import annotations

import json
import math
import subprocess
import threading
import tomllib
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from konkikai import config, paths, winproc
from konkikai.anilist import sync as anilist_sync
from konkikai.media import content_disposition, parse, resolve_title
from konkikai.media.resolve_title import LinkInfo
from konkikai.syncplay import ini
from konkikai.web import events, server
from konkikai.web.dual_server import ENV_KEY

LOCAL = {ENV_KEY: "local"}
LAN = {ENV_KEY: "lan"}
YOUTUBE_URL = "https://www.youtube.com/watch?v=x"
OTHER_URL = "https://youtu.be/other"
CHANNEL_ID = "UC" + "a-_4" * 5 + "zz"
DIRECT_URL = "https://files.example.org/download/8f3a?token=x"
OTHER_DIRECT_URL = "https://files.example.org/download/9c1b"
FILE_NAME = "[Kumo] Example Show - 05.mkv"
# Taken before the fixture of `conftest.py` replaces it in every test.
FETCH_HEADER_NAME = resolve_title._fetch_header_name
# Only a broken test waits this long.
TIMEOUT_S = 20
# The time of day when the monotonic clock of the `clock` fixture is at 0
EPOCH = 1_800_000_000.0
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
    monkeypatch.setattr(resolve_title.yt_dlp, "find", lambda: "/usr/bin/yt-dlp")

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


# --- lookup ---


class _FakeYtDlp:
    """Stands in for `winproc.run`, answering with `answers`, or with a title made from the URL.

    An answer is yt-dlp's output, an exception to raise, or `None` for a failed run.
    """

    def __init__(self) -> None:
        self.programs: list[str] = []
        self.urls: list[str] = []
        self.answers: dict[str, Any] = {}
        self.started = threading.Semaphore(0)
        self.released = threading.Event()
        self.released.set()

    def run(self, cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        url = cmd[-1]
        self.programs.append(cmd[0])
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
    monkeypatch.setattr(resolve_title.yt_dlp, "find", lambda: "/usr/bin/yt-dlp")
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
    """The monotonic clock, which stands still at `now`, and the time of day in step with it."""
    fake = SimpleNamespace(now=1000.0)
    fake.monotonic = lambda: fake.now
    fake.time = lambda: EPOCH + fake.now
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


def test_a_lookup_without_yt_dlp_fails_and_is_retried_after_a_while(yt_dlp, clock, monkeypatch):
    found: list[str | None] = [None]
    monkeypatch.setattr(resolve_title.yt_dlp, "find", lambda: found[0])
    assert _looked_up(YOUTUBE_URL) is None
    assert resolve_title._store[YOUTUBE_URL].failed

    found[0] = "/opt/yt-dlp"
    clock.now += resolve_title.RETRY_S - 1
    assert _looked_up(YOUTUBE_URL) is None
    assert yt_dlp.urls == []

    clock.now += 1
    assert _looked_up(YOUTUBE_URL) is not None
    assert yt_dlp.programs == ["/opt/yt-dlp"]


def test_yt_dlp_is_searched_by_the_lookup_thread_without_a_lock(yt_dlp, monkeypatch):
    """The search asks mpv, which must hold up neither the playlist nor other lookups."""
    calls: list[tuple[str, bool, bool]] = []

    def find() -> str:
        locked = resolve_title._store_lock.locked(), resolve_title._lock.locked()
        calls.append((threading.current_thread().name, *locked))
        return "/usr/bin/yt-dlp"

    monkeypatch.setattr(resolve_title.yt_dlp, "find", find)

    assert _looked_up(YOUTUBE_URL) is not None
    assert calls == [("link-titles", False, False)]


def test_a_lookup_switched_off_during_the_search_for_yt_dlp_is_not_run(yt_dlp, monkeypatch):
    def find() -> str:
        resolve_title.save(enabled=False)
        return "/usr/bin/yt-dlp"

    monkeypatch.setattr(resolve_title.yt_dlp, "find", find)

    assert _looked_up(YOUTUBE_URL) is None
    assert yt_dlp.urls == []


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

    def locked(self) -> bool:
        return self._lock.locked()

    def __enter__(self) -> None:
        self._lock.acquire()

    def __exit__(self, *exc_info: object) -> None:
        self._lock.release()
        if threading.current_thread().name != "link-titles":
            return
        self._left -= 1
        if self._left == 0:
            self._after_release()


@pytest.mark.parametrize("releases", [1, 2, 3, 4])
def test_a_link_queued_as_the_last_thread_ends_is_still_looked_up(yt_dlp, monkeypatch, releases):
    """The thread takes the lock for each of its steps:
    to take the URL, store the result, copy the store for the file and see the empty queue.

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
    assert not _cache_file().exists()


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


# --- the cache file ---


def _cache_file() -> Path:
    return paths.cache_dir() / "link_titles.json"


def _write_cache(links: Any, version: int = 1) -> None:
    _cache_file().parent.mkdir(parents=True, exist_ok=True)
    _cache_file().write_text(json.dumps({"version": version, "links": links}), encoding="utf-8")


def _cached_links() -> dict[str, Any]:
    """The links in the file, which is missing until a lookup has succeeded."""
    if not _cache_file().exists():
        return {}
    data = json.loads(_cache_file().read_text(encoding="utf-8"))
    assert data["version"] == 1
    return data["links"]


def _entry(title: str = "Cached", fetched_at: float = EPOCH) -> dict[str, Any]:
    return {
        "title": title,
        "scope": f"link:youtube:channel:{CHANNEL_ID}",
        "channel": "Cat",
        "fetchedAt": fetched_at,
        "thumbnail": "",
    }


CACHED_INFO = LinkInfo("Cached", f"link:youtube:channel:{CHANNEL_ID}", "Cat")
CACHED_OUTPUT = {"id": "x", "title": "Cached", "channel_id": CHANNEL_ID, "channel": "Cat"}


def _restart() -> None:
    """Forget everything that is only in memory."""
    with resolve_title._store_lock:
        resolve_title._store.clear()
        resolve_title._cache_loaded = False


def test_a_title_survives_a_restart_without_yt_dlp(yt_dlp, clock, monkeypatch):
    yt_dlp.answers[YOUTUBE_URL] = CACHED_OUTPUT
    assert _looked_up(YOUTUBE_URL) == CACHED_INFO
    assert _cached_links() == {YOUTUBE_URL: _entry(fetched_at=EPOCH + clock.now)}

    _restart()
    monkeypatch.setattr(resolve_title.yt_dlp, "find", lambda: None)

    assert resolve_title.link_info(YOUTUBE_URL) == CACHED_INFO
    _finish_lookups()
    assert yt_dlp.urls == [YOUTUBE_URL]


def test_a_later_lookup_keeps_the_cached_links_in_the_file(yt_dlp, clock):
    _write_cache({YOUTUBE_URL: _entry()})

    assert _looked_up(OTHER_URL) is not None

    assert list(_cached_links()) == [YOUTUBE_URL, OTHER_URL]


@pytest.mark.parametrize(
    "content",
    [
        b"{not json",
        b"\xff\xfe",
        b"[]",
        pytest.param(b"[" * 200_000, id="nested too deeply"),
        b'{"version": 1, "links": []}',
        json.dumps({"version": 2, "links": {YOUTUBE_URL: _entry()}}).encode(),
    ],
)
def test_an_unusable_file_is_an_empty_cache(yt_dlp, caplog, content):
    _cache_file().parent.mkdir(parents=True)
    _cache_file().write_bytes(content)

    assert resolve_title.link_info(YOUTUBE_URL) is None
    assert "link_titles.json" in caplog.text

    _finish_lookups()
    assert list(_cached_links()) == [YOUTUBE_URL]


def test_a_missing_file_is_no_reason_for_a_warning(toml, caplog):
    assert resolve_title.link_info(YOUTUBE_URL) is None
    assert not caplog.records


@pytest.mark.parametrize(
    "malformed",
    [
        "Cached",
        {**_entry(), "title": None},
        {**_entry(), "title": ""},
        {**_entry(), "scope": 1},
        {**_entry(), "channel": 1},
        {**_entry(), "fetchedAt": "today"},
        {**_entry(), "fetchedAt": True},
        pytest.param({**_entry(), "fetchedAt": math.nan}, id="nan"),
        pytest.param({**_entry(), "fetchedAt": math.inf}, id="infinity"),
        pytest.param({**_entry(), "fetchedAt": 10**400}, id="huge int"),
        {key: value for key, value in _entry().items() if key != "channel"},
    ],
)
def test_a_malformed_entry_is_skipped(toml, malformed):
    _write_cache({OTHER_URL: malformed, YOUTUBE_URL: _entry()})

    assert resolve_title.link_info(OTHER_URL) is None
    assert resolve_title.link_info(YOUTUBE_URL) == CACHED_INFO


def test_the_limit_applies_to_the_file(yt_dlp, clock, monkeypatch):
    monkeypatch.setattr(resolve_title, "_STORE_MAX", 2)
    urls = [f"https://youtu.be/{n}" for n in range(4)]
    _write_cache({url: _entry() for url in urls[:3]})

    assert resolve_title.link_info(urls[2]) == CACHED_INFO
    assert list(resolve_title._store) == urls[1:3]

    assert _looked_up(urls[3]) is not None
    assert list(_cached_links()) == urls[2:]


def test_an_old_title_is_shown_while_it_is_looked_up_again(yt_dlp, hub, clock):
    _write_cache({YOUTUBE_URL: _entry(), OTHER_URL: _entry()})
    clock.now = resolve_title.REFRESH_S - 1
    assert _looked_up(YOUTUBE_URL) == CACHED_INFO
    assert yt_dlp.urls == []

    clock.now += 1
    yt_dlp.answers[YOUTUBE_URL] = {**CACHED_OUTPUT, "title": "Renamed"}
    yt_dlp.released.clear()
    assert resolve_title.link_info(YOUTUBE_URL) == CACHED_INFO
    yt_dlp.wait_for_start()
    assert resolve_title.link_info(YOUTUBE_URL) == CACHED_INFO
    assert hub.notified == []

    yt_dlp.released.set()
    _finish_lookups()

    assert _title_of(YOUTUBE_URL) == "Renamed"
    _finish_lookups()
    assert yt_dlp.urls == [YOUTUBE_URL]
    assert hub.notified == ["playlist", "subplaylists"]
    assert _cached_links() == {
        OTHER_URL: _entry(),
        YOUTUBE_URL: _entry("Renamed", EPOCH + clock.now),
    }
    assert list(_cached_links()) == [OTHER_URL, YOUTUBE_URL]


def test_a_title_dated_in_the_future_is_looked_up_again(yt_dlp, hub, clock):
    _write_cache({YOUTUBE_URL: _entry(fetched_at=EPOCH + clock.now + 1)})
    yt_dlp.answers[YOUTUBE_URL] = CACHED_OUTPUT

    assert _looked_up(YOUTUBE_URL) == CACHED_INFO
    _finish_lookups()

    assert yt_dlp.urls == [YOUTUBE_URL]
    assert _cached_links() == {YOUTUBE_URL: _entry(fetched_at=EPOCH + clock.now)}


def test_an_unchanged_title_is_not_announced(yt_dlp, hub, clock):
    _write_cache({YOUTUBE_URL: _entry()})
    clock.now = resolve_title.REFRESH_S
    yt_dlp.answers[YOUTUBE_URL] = CACHED_OUTPUT

    assert _looked_up(YOUTUBE_URL) == CACHED_INFO
    _finish_lookups()

    assert yt_dlp.urls == [YOUTUBE_URL]
    assert hub.notified == []
    assert _cached_links() == {YOUTUBE_URL: _entry(fetched_at=EPOCH + clock.now)}


@pytest.mark.parametrize("answer", [None, RuntimeError("unexpected"), {"id": "x"}])
def test_a_failed_refresh_keeps_the_title(yt_dlp, hub, clock, answer):
    _write_cache({YOUTUBE_URL: _entry()})
    clock.now = resolve_title.REFRESH_S
    yt_dlp.answers[YOUTUBE_URL] = answer

    assert _looked_up(YOUTUBE_URL) == CACHED_INFO
    clock.now += resolve_title.RETRY_S - 1
    assert _looked_up(YOUTUBE_URL) == CACHED_INFO
    assert yt_dlp.urls == [YOUTUBE_URL]

    clock.now += 1
    assert _looked_up(YOUTUBE_URL) == CACHED_INFO
    assert yt_dlp.urls == [YOUTUBE_URL] * 2
    assert hub.notified == []
    assert _cached_links() == {YOUTUBE_URL: _entry()}


def test_saved_settings_retry_a_failed_refresh_and_keep_the_title(yt_dlp, clock):
    _write_cache({YOUTUBE_URL: _entry()})
    clock.now = resolve_title.REFRESH_S
    yt_dlp.answers[YOUTUBE_URL] = None
    assert _looked_up(YOUTUBE_URL) == CACHED_INFO

    resolve_title.save(enabled=True)

    assert _looked_up(YOUTUBE_URL) == CACHED_INFO
    assert yt_dlp.urls == [YOUTUBE_URL] * 2


@pytest.mark.parametrize(
    "answer",
    [
        None,
        {"id": "x"},
        {**CACHED_OUTPUT, "live_status": "is_live"},
        {**CACHED_OUTPUT, "live_status": "is_upcoming"},
        {"id": "p", "entries": [{**CACHED_OUTPUT, "live_status": "is_live"}]},
    ],
)
def test_failures_and_live_streams_are_not_written(yt_dlp, answer):
    yt_dlp.answers[YOUTUBE_URL] = answer
    _looked_up(YOUTUBE_URL)
    assert _looked_up(OTHER_URL) is not None

    assert list(_cached_links()) == [OTHER_URL]


def test_a_failed_write_keeps_the_title_in_memory(yt_dlp, hub, caplog):
    _cache_file().mkdir(parents=True)

    assert _looked_up(YOUTUBE_URL) is not None

    assert hub.notified == ["playlist", "subplaylists"]
    assert "link titles not saved" in caplog.text
    assert list(_cache_file().parent.iterdir()) == [_cache_file()], "a temporary file is left"


def test_a_cached_title_is_not_returned_while_the_lookup_is_off(yt_dlp, clock):
    _write_cache({YOUTUBE_URL: _entry()})
    resolve_title.save(enabled=False)
    assert resolve_title.link_info(YOUTUBE_URL) is None

    resolve_title.save(enabled=True, hosts=["example.org"])
    assert resolve_title.link_info(YOUTUBE_URL) is None
    assert _cached_links() == {YOUTUBE_URL: _entry()}

    resolve_title.save(hosts=DEFAULT_HOSTS)
    assert resolve_title.link_info(YOUTUBE_URL) == CACHED_INFO


THUMBNAIL_URL = "https://i.example.org/x.jpg?sig=1"
OTHER_THUMBNAIL_URL = "https://i.example.org/x.jpg?sig=2"


def _asked_thumbnail(url: str) -> str | None:
    """What is known about a link's thumbnail once its lookup has ended."""
    resolve_title.thumbnail_url(url)
    _finish_lookups()
    return resolve_title.thumbnail_url(url)


def test_the_title_lookup_finds_the_thumbnail_and_announces_it(yt_dlp, hub):
    yt_dlp.answers[YOUTUBE_URL] = {**CACHED_OUTPUT, "thumbnail": THUMBNAIL_URL}

    assert _looked_up(YOUTUBE_URL) == CACHED_INFO

    assert resolve_title.thumbnail_url(YOUTUBE_URL) == THUMBNAIL_URL
    assert yt_dlp.urls == [YOUTUBE_URL]
    assert hub.notified == ["playlist", "subplaylists", "status"]


def test_a_thumbnail_survives_a_restart(yt_dlp):
    yt_dlp.answers[YOUTUBE_URL] = {**CACHED_OUTPUT, "thumbnail": THUMBNAIL_URL}
    assert _asked_thumbnail(YOUTUBE_URL) == THUMBNAIL_URL

    _restart()

    assert resolve_title.thumbnail_url(YOUTUBE_URL) == THUMBNAIL_URL
    _finish_lookups()
    assert yt_dlp.urls == [YOUTUBE_URL]


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ({}, None),
        ({"thumbnail": "file:///etc/passwd"}, None),
        ({"thumbnail": 5}, None),
        ({"entries": [{"thumbnail": THUMBNAIL_URL}]}, THUMBNAIL_URL),
        ({"entries": [None]}, None),
    ],
)
def test_only_web_addresses_are_thumbnails(yt_dlp, output, expected):
    yt_dlp.answers[YOUTUBE_URL] = {**CACHED_OUTPUT, **output}

    assert _asked_thumbnail(YOUTUBE_URL) == expected
    _finish_lookups()
    assert yt_dlp.urls == [YOUTUBE_URL]


def test_a_title_cached_without_a_thumbnail_is_looked_up_for_it(yt_dlp, hub, clock):
    entry = _entry(fetched_at=EPOCH + clock.now)
    del entry["thumbnail"]
    _write_cache({YOUTUBE_URL: entry})
    assert _looked_up(YOUTUBE_URL) == CACHED_INFO
    assert yt_dlp.urls == []

    yt_dlp.answers[YOUTUBE_URL] = None
    assert _asked_thumbnail(YOUTUBE_URL) is None
    assert _asked_thumbnail(YOUTUBE_URL) is None
    assert yt_dlp.urls == [YOUTUBE_URL]

    clock.now += resolve_title.RETRY_S
    yt_dlp.answers[YOUTUBE_URL] = {**CACHED_OUTPUT, "thumbnail": THUMBNAIL_URL}
    assert _asked_thumbnail(YOUTUBE_URL) == THUMBNAIL_URL
    assert yt_dlp.urls == [YOUTUBE_URL] * 2
    assert hub.notified == ["status"]


def test_a_thumbnail_that_cannot_be_fetched_is_looked_up_again(yt_dlp, hub, clock):
    _write_cache({YOUTUBE_URL: {**_entry(), "thumbnail": THUMBNAIL_URL}})
    yt_dlp.answers[YOUTUBE_URL] = {**CACHED_OUTPUT, "thumbnail": OTHER_THUMBNAIL_URL}
    assert resolve_title.thumbnail_url(YOUTUBE_URL) == THUMBNAIL_URL

    resolve_title.thumbnail_failed(YOUTUBE_URL, THUMBNAIL_URL)
    _finish_lookups()
    assert resolve_title.thumbnail_url(YOUTUBE_URL) == OTHER_THUMBNAIL_URL
    assert hub.notified == ["status"]

    # An outdated report, and one right after the lookup
    resolve_title.thumbnail_failed(YOUTUBE_URL, THUMBNAIL_URL)
    resolve_title.thumbnail_failed(YOUTUBE_URL, OTHER_THUMBNAIL_URL)
    _finish_lookups()
    assert yt_dlp.urls == [YOUTUBE_URL]


def test_no_thumbnail_is_looked_up_or_answered_while_the_lookup_is_off(yt_dlp):
    _write_cache({YOUTUBE_URL: {**_entry(), "thumbnail": THUMBNAIL_URL}})
    resolve_title.save(enabled=False)

    assert _asked_thumbnail(YOUTUBE_URL) is None
    resolve_title.thumbnail_failed(YOUTUBE_URL, THUMBNAIL_URL)
    _finish_lookups()
    assert yt_dlp.urls == []


def test_the_store_is_copied_under_the_write_lock_and_written_outside_its_own(yt_dlp, monkeypatch):
    """Otherwise a slower thread could replace a newer file with an older copy,
    or a slow disk could hold up the playlist."""
    write_lock_held: list[bool] = []
    store_lock_held: list[bool] = []
    write_file = resolve_title._write_cache_file

    def recorded_write(*args: Any) -> None:
        store_lock_held.append(resolve_title._store_lock.locked())
        write_file(*args)

    hooked = _HookedLock(3, lambda: write_lock_held.append(resolve_title._write_lock.locked()))
    monkeypatch.setattr(resolve_title, "_store_lock", hooked)
    monkeypatch.setattr(resolve_title, "_write_cache_file", recorded_write)

    assert _looked_up(YOUTUBE_URL) is not None

    assert write_lock_held == [True]
    assert store_lock_held == [False]


def test_a_thread_of_an_older_generation_does_not_write_the_file(yt_dlp, monkeypatch):
    def start_new_generation() -> None:
        resolve_title._generation += 1

    monkeypatch.setattr(resolve_title, "_store_lock", _HookedLock(2, start_new_generation))

    resolve_title.link_info(YOUTUBE_URL)
    _finish_lookups()

    assert YOUTUBE_URL in resolve_title._store
    assert not _cache_file().exists()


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


# --- the file names of direct links ---


class _FakeServer:
    """Stands in for `_fetch_header_name`, answering with `answers`, or with `FILE_NAME`.

    An answer is a file name, an exception to raise, or `None` for a server that names none.
    """

    def __init__(self) -> None:
        self.urls: list[str] = []
        self.locks_held: list[bool] = []
        self.answers: dict[str, Any] = {}
        self.started = threading.Semaphore(0)
        self.released = threading.Event()
        self.released.set()

    def fetch(self, url: str) -> str | None:
        self.urls.append(url)
        self.locks_held.append(_locks_held())
        self.started.release()
        assert self.released.wait(TIMEOUT_S)
        answer = self.answers.get(url, FILE_NAME)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def wait_for_start(self) -> None:
        assert self.started.acquire(timeout=TIMEOUT_S), "the server was not asked"


def _locks_held() -> bool:
    return resolve_title._store_lock.locked() or resolve_title._lock.locked()


def _trust(*domains: str, only_trusted: bool = True) -> None:
    config.write_trusted_domains(only_trusted, list(domains))


@pytest.fixture
def files(toml, monkeypatch):
    """The server of the direct links, with `example.org` and its subdomains trusted."""
    fake = _FakeServer()
    monkeypatch.setattr(resolve_title, "_fetch_header_name", fake.fetch)
    _trust("example.org", "*.example.org")
    yield fake
    fake.released.set()
    _finish_lookups()


def _asked_name(raw: str) -> str | None:
    """The known file name of a link once its lookup has ended."""
    resolve_title.header_name(raw)
    _finish_lookups()
    return resolve_title.header_name(raw)


def _file_entry(name: Any = FILE_NAME, fetched_at: float = EPOCH) -> dict[str, Any]:
    return {"fileName": name, "fetchedAt": fetched_at}


def test_a_file_name_is_answered_once_the_server_was_asked(files):
    files.released.clear()
    assert resolve_title.header_name(DIRECT_URL) is None
    files.wait_for_start()
    assert resolve_title.header_name(DIRECT_URL) is None

    files.released.set()
    _finish_lookups()

    assert resolve_title.header_name(DIRECT_URL) == FILE_NAME
    assert resolve_title.link_info(DIRECT_URL) is None
    _finish_lookups()
    assert files.urls == [DIRECT_URL]
    assert files.locks_held == [False]


@pytest.mark.parametrize(
    ("domains", "url"),
    [
        (["example.org"], "http://www.example.org:8080/a"),
        (["*.example.org"], "HTTPS://files.example.org/a"),
        (["example.org/shows"], "https://example.org/shows/a"),
        (["::1"], "http://[::1]:8080/a.mkv"),
    ],
)
def test_links_on_trusted_domains_are_asked(files, domains, url):
    _trust(*domains)

    assert _asked_name(url) == FILE_NAME
    assert files.urls == [url.replace("HTTPS", "https")]


@pytest.mark.parametrize("only_trusted", [True, False])
@pytest.mark.parametrize(
    ("domains", "raw"),
    [
        ([], DIRECT_URL),
        (["example.org"], DIRECT_URL),
        (["*.example.org"], "https://a.files.example.org/a"),
        (["files.example.org/shows"], DIRECT_URL),
        (["files.example.org"], "https://files.example.org@evil.example/a"),
        (["files.example.org"], "ftp://files.example.org/a"),
        (["files.example.org"], "https://files.example.org:99999/a"),
        (["files.example.org"], "https://[Kumo] Example Show - 05.mkv"),
        (["files.example.org"], "/media/files.example.org/a.mkv"),
        (["files.example.org"], FILE_NAME),
        (["youtube.com"], YOUTUBE_URL),
        (["youtube.com"], "https://youtube.com:99999/a"),
    ],
)
def test_other_entries_are_not_asked(files, only_trusted, domains, raw):
    _trust(*domains, only_trusted=only_trusted)

    assert _asked_name(raw) is None
    assert files.urls == []


def test_video_sites_are_not_asked_also_when_their_titles_are_not_looked_up(files):
    _trust("youtube.com")
    resolve_title.save(hosts=[])

    assert _asked_name(YOUTUBE_URL) is None
    assert files.urls == []


def test_plain_names_take_no_lock(files, monkeypatch):
    """The media index has thousands of them."""
    with monkeypatch.context() as patched:
        patched.setattr(resolve_title, "_store_lock", None)
        patched.setattr(resolve_title, "settings", None)

        assert resolve_title.header_name(FILE_NAME) is None


def test_links_that_differ_after_a_semicolon_are_asked_apart(files):
    urls = [f"https://files.example.org/Steins;Gate - 0{n}.mkv" for n in (1, 2)]
    files.answers = {url: f"{n}.mkv" for n, url in enumerate(urls, start=1)}

    assert [_asked_name(url) for url in urls] == ["1.mkv", "2.mkv"]
    assert files.urls == urls


def test_the_server_gets_the_url_without_credentials_and_fragment(files):
    assert _asked_name("https://me:s@cret@files.example.org:8080/a?b=c#d") == FILE_NAME

    url = "https://files.example.org:8080/a?b=c"
    assert files.urls == [url]
    assert list(_cached_links()) == [url]


def test_a_wrong_type_of_the_trusted_domains_asks_no_server(files, toml):
    toml.write_text('[syncplay]\ntrusted_domains = "files.example.org"\n', encoding="utf-8")

    assert _asked_name(DIRECT_URL) is None
    assert files.urls == []


def test_names_are_neither_asked_nor_answered_while_the_lookup_is_off(files):
    assert _asked_name(DIRECT_URL) == FILE_NAME

    resolve_title.save(enabled=False)

    assert _asked_name(DIRECT_URL) is None
    assert _asked_name(OTHER_DIRECT_URL) is None
    assert files.urls == [DIRECT_URL]

    resolve_title.save(enabled=True)
    assert resolve_title.header_name(DIRECT_URL) == FILE_NAME


def test_a_new_name_is_announced_after_the_handled_episodes_are_forgotten(files, monkeypatch):
    calls: list[Any] = []

    def notify(*topics: str) -> None:
        # What the producers of the topics read when they are notified
        name = resolve_title.header_name(DIRECT_URL)
        calls.append((topics, name, parse.revision() > before, _locks_held()))

    monkeypatch.setattr(events, "get_hub", lambda: SimpleNamespace(notify=notify))
    monkeypatch.setattr(anilist_sync, "forget_reported", lambda: calls.append("forgotten"))
    before = parse.revision()

    assert _asked_name(DIRECT_URL) == FILE_NAME

    assert calls == ["forgotten", (("parsing", "playlist", "subplaylists"), FILE_NAME, True, False)]


def test_an_episode_handled_under_the_reading_of_the_url_is_forgotten(files, hub, monkeypatch):
    monkeypatch.setattr(anilist_sync, "_reported", {(1, DIRECT_URL): 8})

    assert _asked_name(DIRECT_URL) == FILE_NAME

    assert not anilist_sync._reported


def test_a_title_changes_no_reading(yt_dlp, hub, forgotten):
    before = parse.revision()

    assert _looked_up(YOUTUBE_URL) is not None

    assert hub.notified == ["playlist", "subplaylists"]
    assert parse.revision() == before
    assert forgotten == []


def test_a_name_survives_a_restart_without_a_request(files, clock):
    assert _asked_name(DIRECT_URL) == FILE_NAME
    assert _cached_links() == {DIRECT_URL: _file_entry(fetched_at=EPOCH + clock.now)}

    _restart()

    assert resolve_title.header_name(DIRECT_URL) == FILE_NAME
    _finish_lookups()
    assert files.urls == [DIRECT_URL]


def test_the_file_holds_titles_and_names(files, yt_dlp, clock):
    _write_cache({YOUTUBE_URL: _entry(), DIRECT_URL: _file_entry()})

    assert resolve_title.link_info(YOUTUBE_URL) == CACHED_INFO
    assert resolve_title.header_name(DIRECT_URL) == FILE_NAME
    assert _asked_name(OTHER_DIRECT_URL) == FILE_NAME

    assert _cached_links() == {
        YOUTUBE_URL: _entry(),
        DIRECT_URL: _file_entry(),
        OTHER_DIRECT_URL: _file_entry(fetched_at=EPOCH + clock.now),
    }
    assert yt_dlp.urls == []


@pytest.mark.parametrize(
    "malformed",
    [
        _file_entry(None),
        _file_entry(""),
        _file_entry(5),
        _file_entry(fetched_at="today"),
        {"fileName": FILE_NAME},
    ],
)
def test_a_malformed_name_in_the_file_is_skipped(files, clock, malformed):
    _write_cache({DIRECT_URL: malformed, OTHER_DIRECT_URL: _file_entry("Other.mkv")})

    assert resolve_title.header_name(OTHER_DIRECT_URL) == "Other.mkv"
    assert resolve_title.header_name(DIRECT_URL) is None
    _finish_lookups()
    assert files.urls == [DIRECT_URL]


def test_an_old_name_is_answered_while_it_is_asked_again(files, hub, forgotten, clock):
    _write_cache({DIRECT_URL: _file_entry()})
    clock.now = resolve_title.REFRESH_S - 1
    assert _asked_name(DIRECT_URL) == FILE_NAME
    assert files.urls == []

    clock.now += 1
    before = parse.revision()
    files.released.clear()
    assert resolve_title.header_name(DIRECT_URL) == FILE_NAME
    files.wait_for_start()
    assert resolve_title.header_name(DIRECT_URL) == FILE_NAME
    files.released.set()
    _finish_lookups()

    assert files.urls == [DIRECT_URL]
    assert hub.notified == [], "an unchanged name is not announced"
    assert parse.revision() == before
    assert forgotten == []
    assert _cached_links() == {DIRECT_URL: _file_entry(fetched_at=EPOCH + clock.now)}

    clock.now += resolve_title.REFRESH_S
    files.answers[DIRECT_URL] = "Renamed.mkv"
    assert _asked_name(DIRECT_URL) == "Renamed.mkv"

    assert hub.notified == ["parsing", "playlist", "subplaylists"]
    assert parse.revision() > before
    assert forgotten == [None]


def test_a_server_that_could_not_be_asked_is_asked_again_after_a_while(files, hub, clock):
    files.answers[DIRECT_URL] = resolve_title._TransientFailure()
    assert _asked_name(DIRECT_URL) is None
    clock.now += resolve_title.RETRY_S - 1
    assert _asked_name(DIRECT_URL) is None
    assert files.urls == [DIRECT_URL]
    assert hub.notified == []

    del files.answers[DIRECT_URL]
    clock.now += 1

    assert _asked_name(DIRECT_URL) == FILE_NAME
    assert files.urls == [DIRECT_URL] * 2


def test_a_server_that_names_no_file_is_not_asked_again(files, hub, clock):
    files.answers[DIRECT_URL] = None
    assert _asked_name(DIRECT_URL) is None

    clock.now += 10 * resolve_title.RETRY_S
    resolve_title.trusted_domains_changed()

    assert _asked_name(DIRECT_URL) is None
    assert files.urls == [DIRECT_URL]
    assert hub.notified == []


@pytest.mark.parametrize("title", [{"id": "x", "title": "A Video"}, None, {"id": "x"}])
def test_a_link_that_becomes_a_video_link_loses_its_file_name(files, yt_dlp, title):
    assert _asked_name(DIRECT_URL) == FILE_NAME
    yt_dlp.answers[DIRECT_URL] = title

    resolve_title.save(hosts=["example.org"])

    assert resolve_title.header_name(DIRECT_URL) is None
    assert resolve_title.link_info(DIRECT_URL) is None
    _finish_lookups()
    assert _title_of(DIRECT_URL) == (title or {}).get("title")
    assert yt_dlp.urls == [DIRECT_URL]
    stored = resolve_title._store[DIRECT_URL].info
    assert stored is None or isinstance(stored, LinkInfo)


@pytest.mark.parametrize("title", [{"id": "x", "title": "A Video"}, None, {"id": "x"}])
def test_a_video_link_that_becomes_a_direct_link_is_asked_for_its_file_name(files, yt_dlp, title):
    """Also when yt-dlp found no title, which is final for a video link."""
    resolve_title.save(hosts=["example.org"])
    yt_dlp.answers[DIRECT_URL] = title
    _looked_up(DIRECT_URL)

    resolve_title.save(hosts=[])

    assert resolve_title.link_info(DIRECT_URL) is None
    assert resolve_title.header_name(DIRECT_URL) is None
    _finish_lookups()
    assert resolve_title.header_name(DIRECT_URL) == FILE_NAME
    assert files.urls == [DIRECT_URL]


def test_a_failed_request_drops_the_title_of_a_former_video_link(files, yt_dlp):
    resolve_title.save(hosts=["example.org"])
    assert _looked_up(DIRECT_URL) is not None
    files.answers[DIRECT_URL] = resolve_title._TransientFailure()

    resolve_title.save(hosts=[])

    assert _asked_name(DIRECT_URL) is None
    assert files.urls == [DIRECT_URL], "a failure counts for the new kind"
    assert resolve_title._store[DIRECT_URL].info is None


def test_a_queued_link_is_not_asked_once_its_domain_is_untrusted(files, monkeypatch):
    monkeypatch.setattr(resolve_title, "_LOOKUP_THREADS", 1)
    files.released.clear()
    resolve_title.header_name(DIRECT_URL)
    files.wait_for_start()
    resolve_title.header_name(OTHER_DIRECT_URL)

    _trust("example.com")
    files.released.set()
    _finish_lookups()
    assert files.urls == [DIRECT_URL]
    assert resolve_title.header_name(DIRECT_URL) is None

    _trust("files.example.org")
    assert resolve_title.header_name(DIRECT_URL) == FILE_NAME
    assert _asked_name(OTHER_DIRECT_URL) == FILE_NAME


def test_redirects_are_checked_against_the_current_domains(toml, monkeypatch):
    """Also with "Only switch to trusted domains" off, which otherwise trusts every domain."""
    allowed: list[bool] = []

    def fetch_file_name(url: str, *, allows: Callable[[str], bool]) -> str:
        assert url == DIRECT_URL
        allowed.append(allows("https://cdn.example.com/a"))
        _trust("cdn.example.com", only_trusted=False)
        allowed.extend([allows("https://cdn.example.com/a"), allows(DIRECT_URL)])
        return FILE_NAME

    monkeypatch.setattr(content_disposition, "fetch_file_name", fetch_file_name)
    _trust("files.example.org", only_trusted=False)

    assert FETCH_HEADER_NAME(DIRECT_URL) == FILE_NAME
    assert allowed == [False, True, False]


def test_a_failed_request_is_a_transient_failure(toml, monkeypatch):
    def fetch_file_name(url: str, *, allows: Callable[[str], bool]) -> str:
        raise content_disposition.LookupFailed

    monkeypatch.setattr(content_disposition, "fetch_file_name", fetch_file_name)

    with pytest.raises(resolve_title._TransientFailure):
        FETCH_HEADER_NAME(DIRECT_URL)


# --- changed trusted domains ---


def _post_domains(http, *domains: str, only_trusted: bool = True):
    body = {"only_trusted": only_trusted, "domains": list(domains)}
    return http.post("/api/trusted_domains", json=body, environ_base=LOCAL)


def _import_domains(http, *domains: str):
    text = f"[client_settings]\nroom = Room\n[gui]\ntrusteddomains = {list(domains)}\n"
    ini.DEFAULT_SYNCPLAY_INI.write_text(text, encoding="utf-8")
    return http.post("/api/import_syncplay", environ_base=LOCAL)


@pytest.fixture
def syncplay_ini(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(ini, "DEFAULT_SYNCPLAY_INI", tmp_path / "syncplay.ini")


@pytest.mark.parametrize("post", [_post_domains, _import_domains])
def test_changed_domains_apply_at_once(files, client, forgotten, syncplay_ini, post):
    http, _, hub = client
    cdn_url = "https://cdn.example.com/a"
    files.answers[OTHER_DIRECT_URL] = resolve_title._TransientFailure()
    assert _asked_name(DIRECT_URL) == FILE_NAME
    assert _asked_name(OTHER_DIRECT_URL) is None
    assert _asked_name(cdn_url) is None
    del files.answers[OTHER_DIRECT_URL]
    files.urls.clear()
    hub.notified.clear()
    forgotten.clear()
    before = parse.revision()

    assert post(http, "files.example.org", "cdn.example.com").status_code == 200

    assert {"parsing", "playlist", "subplaylists"} <= set(hub.notified)
    assert forgotten == [None]
    assert parse.revision() > before
    assert _asked_name(cdn_url) == FILE_NAME
    assert _asked_name(OTHER_DIRECT_URL) == FILE_NAME, "a refused redirect may work now"
    assert files.urls == [cdn_url, OTHER_DIRECT_URL]

    before = parse.revision()
    assert post(http, "cdn.example.com").status_code == 200

    assert parse.revision() > before
    assert resolve_title.header_name(DIRECT_URL) is None


@pytest.mark.parametrize(
    ("post", "notified"), [(_post_domains, ["playlist"]), (_import_domains, [])]
)
def test_unchanged_domains_change_no_reading(client, forgotten, syncplay_ini, post, notified):
    http, _, hub = client
    _trust("files.example.org")
    before = parse.revision()

    assert post(http, "files.example.org").status_code == 200

    assert hub.notified == notified
    assert forgotten == []
    assert parse.revision() == before


def test_changed_domains_before_the_first_use_keep_the_settings(client):
    http, _, _ = client
    initial = resolve_title.Settings(enabled=False, hosts=())
    resolve_title._state = (resolve_title._state[0] + 1, initial)

    assert _post_domains(http, "files.example.org").status_code == 200

    assert resolve_title.settings().enabled


def test_a_wrong_type_of_the_trusted_domains_can_be_repaired(client, forgotten):
    http, toml, hub = client
    toml.write_text('[syncplay]\ntrusted_domains = "files.example.org"\n', encoding="utf-8")

    response = _post_domains(http, "files.example.org")

    assert response.status_code == 200
    assert config.read_trusted_domains()["domains"] == ["files.example.org"]
    assert "parsing" in hub.notified
    assert forgotten == [None]


def test_an_import_that_fails_after_the_domains_were_stored_announces_them(
    client, forgotten, syncplay_ini, monkeypatch
):
    http, _, hub = client

    def record_recent_room(*args: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(config, "record_recent_room", record_recent_room)

    assert _import_domains(http, "files.example.org").status_code == 500

    assert "parsing" in hub.notified
    assert forgotten == [None]

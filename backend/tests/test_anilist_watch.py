"""Tests of the server-side AniList watch tracker and its routes."""

from __future__ import annotations

import contextlib
import io
import json
import time
import urllib.error
from datetime import date
from types import SimpleNamespace

import pytest

import konkikai
from konkikai import config
from konkikai.anilist import details as anilist_details
from konkikai.anilist import overrides as anilist_overrides
from konkikai.anilist import resolve as anilist_resolve
from konkikai.anilist import sessions, targets, user_lists
from konkikai.anilist import sync as anilist_sync
from konkikai.anilist.sync import WatchSettings
from konkikai.media import resolve_title
from konkikai.media.parse import ANIPARSE_AVAILABLE
from konkikai.mpv import client as mpv_client
from konkikai.playback_progress import PlayedTime
from konkikai.web import events, notifications, server
from konkikai.web.dual_server import ENV_KEY

DEFAULTS = WatchSettings(enabled=True, position_percent=50.0, played_percent=25.0)


def test_progress_route_is_gone():
    response = server.app.test_client().post(
        "/api/anilist/progress",
        json={"title": "Show", "episode": 1, "source": "x.mkv"},
        environ_base={ENV_KEY: "local"},
    )

    assert response.status_code in {404, 405}


def _use_config(text: str | None) -> None:
    path = config.config_path()
    if text is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_read_watch_settings_defaults():
    _use_config(None)
    assert anilist_sync.read_watch_settings() == DEFAULTS

    _use_config("[anilist]\n")
    assert anilist_sync.read_watch_settings() == DEFAULTS


def test_read_watch_settings_values():
    _use_config("[anilist]\nsync = false\nposition_percent = 40\nplayed_percent = 10.5\n")
    assert anilist_sync.read_watch_settings() == WatchSettings(
        enabled=False, position_percent=40.0, played_percent=10.5
    )


@pytest.mark.parametrize("value", ["0", "-5", "150", "100.5"])
def test_read_watch_settings_out_of_range_percentages(value):
    _use_config(f"[anilist]\nposition_percent = {value}\nplayed_percent = {value}\n")

    assert anilist_sync.read_watch_settings() == DEFAULTS


def test_invalid_config_pauses_the_watch():
    _use_config('[anilist]\nposition_percent = "abc"\n')

    with pytest.raises(config.ConfigError):
        anilist_sync.read_watch_settings()
    assert anilist_sync.watch_enabled() is False


@pytest.mark.parametrize(
    ("position", "played", "duration", "settings", "expected"),
    [
        (49.0, 25.0, 100.0, DEFAULTS, False),
        (50.0, 25.0, 100.0, DEFAULTS, True),
        (50.0, 24.0, 100.0, DEFAULTS, False),
        (80.0, 30.0, 100.0, DEFAULTS, True),
        (50.0, 25.0, 0.0, DEFAULTS, False),
        (None, 25.0, 100.0, DEFAULTS, False),
        (
            30.0,
            10.0,
            100.0,
            WatchSettings(enabled=True, position_percent=30.0, played_percent=10.0),
            True,
        ),
        (
            29.0,
            10.0,
            100.0,
            WatchSettings(enabled=True, position_percent=30.0, played_percent=10.0),
            False,
        ),
    ],
)
def test_progress_threshold_met(position, played, duration, settings, expected):
    assert anilist_sync.progress_threshold_met(position, played, duration, settings) is expected


def test_playback_snapshot_never_runs_playerctl(monkeypatch):
    import shutil
    import subprocess

    from konkikai.mpv import client as mpv_client

    runs: list[object] = []
    monkeypatch.setattr(konkikai, "syncplay_connection", None)
    monkeypatch.setattr(mpv_client, "get_mpv_client", lambda: SimpleNamespace(connected=False))
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/playerctl")
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: runs.append(args))

    assert anilist_sync._playback_snapshot() == (None, False, 0.0, None)
    assert runs == []


def _x_link(status: int, title: str) -> str:
    """A link to a post with a video of one X account, with a looked-up title."""
    url = f"https://x.com/kumo/status/{status}/video/1"
    info = resolve_title.LinkInfo(title, "link:x:channel:7", "Kumo")
    resolve_title._store[url] = resolve_title._Lookup(info, time.time())
    return url


def _map_link(link: str) -> None:
    """Match a link by hand, as `POST /api/anilist/mapping` does."""
    key = targets.mapping_key(link)
    anilist_overrides.set_override(key.query, {"id": 42, "title": "Frieren"}, scope=key.scope)


@pytest.fixture
def watch(monkeypatch):
    """Drive ``_watch_tick`` with a fake clock, playback snapshot, mpv and AniList.

    mpv plays ``source`` unless ``mpv_path`` is set.
    """
    state = SimpleNamespace(
        now=0.0,
        position=0.0,
        source="/media/[Grp] Show - 03.mkv",
        mpv_path=None,
        mpv_duration=8.0,
        snapshots=0,
        calls=[],
        settings=DEFAULTS,
    )

    def snapshot():
        state.snapshots += 1
        return state.source, True, 8.0, state.position

    def get_fresh(name):
        return {"path": state.mpv_path or state.source, "duration": state.mpv_duration}[name]

    mpv = SimpleNamespace(connected=True, get_fresh=get_fresh)
    monkeypatch.setattr(mpv_client, "get_mpv_client", lambda: mpv)

    def record(**kwargs):
        state.calls.append(kwargs)
        return {"updated": True}

    # Replace only the module's reference: patching time.monotonic itself
    # would change the clock of every thread in the process.
    monkeypatch.setattr(
        anilist_sync,
        "time",
        SimpleNamespace(monotonic=lambda: state.now, time=time.time, sleep=time.sleep),
    )
    monkeypatch.setattr(anilist_sync, "_playback_snapshot", snapshot)
    monkeypatch.setattr(anilist_sync, "_sync_session_keys", lambda: ["k"])
    monkeypatch.setattr(anilist_sync, "_get_session", lambda key=None: {"user_id": 1})
    monkeypatch.setattr(anilist_sync, "try_update_progress", record)
    monkeypatch.setattr(anilist_sync, "read_watch_settings", lambda: state.settings)
    monkeypatch.setattr(anilist_sync, "_watch_time", PlayedTime())
    monkeypatch.setattr(anilist_sync, "_watch_logged_no_ep", set())
    monkeypatch.setattr(anilist_sync, "_watch_logged_threshold", set())
    monkeypatch.setattr(anilist_sync, "_watch_settings_error", None)
    monkeypatch.setattr(anilist_sync, "_watch_enabled", None)
    state.notified = []
    hub = SimpleNamespace(notify=lambda *topics: state.notified.extend(topics))
    monkeypatch.setattr(events, "get_hub", lambda: hub)
    return state


def _tick(watch, now: float, position: float) -> None:
    watch.now = now
    watch.position = position
    anilist_sync._watch_tick()


def test_watch_tick_updates_after_thresholds(watch):
    # 8 s long: position 4 s and 2 s of playing time are needed.
    _tick(watch, 0.0, 0.0)
    _tick(watch, 1.0, 4.0)
    assert watch.calls == []
    _tick(watch, 2.0, 3.9)
    assert watch.calls == []

    _tick(watch, 3.0, 4.0)

    assert watch.calls == [
        {
            "client_key": "k",
            "source": "/media/[Grp] Show - 03.mkv",
            "episode": 3,
            "video_length": 8.0,
        }
    ]


def test_watch_tick_times_links_with_the_same_last_segment_apart(watch):
    links = [_x_link(1, "Frieren Episode 3"), _x_link(2, "Frieren Episode 4")]
    _map_link(links[0])

    watch.source = links[0]
    _tick(watch, 0.0, 4.0)
    _tick(watch, 3.0, 4.0)
    watch.source = links[1]
    _tick(watch, 4.0, 4.0)
    _tick(watch, 5.0, 4.0)
    assert [call["source"] for call in watch.calls] == links[:1]

    _tick(watch, 6.0, 4.0)
    assert [(call["source"], call["episode"]) for call in watch.calls] == [
        (links[0], 3),
        (links[1], 4),
    ]


def test_watch_tick_times_direct_links_with_the_same_last_segment_apart(watch):
    links = [f"https://files.example.org/{d}/Show%20-%2003.mkv" for d in ("a", "b")]

    watch.source = links[0]
    _tick(watch, 0.0, 4.0)
    _tick(watch, 3.0, 4.0)
    watch.source = links[1]
    _tick(watch, 4.0, 4.0)
    _tick(watch, 5.0, 4.0)
    assert [call["source"] for call in watch.calls] == links[:1]

    _tick(watch, 6.0, 4.0)
    assert [(call["source"], call["episode"]) for call in watch.calls] == [
        (links[0], 3),
        (links[1], 3),
    ]


@pytest.mark.parametrize(
    ("source", "label"),
    [
        ("/media/[Grp] Show - 03.mkv", "'[Grp] Show - 03.mkv'"),
        (
            "https://me:p%40ss@files.example.org:81/dl/Show%20-%2003.mkv?token=x@y",
            "'https://files.example.org:81/dl/Show%20-%2003.mkv?token=x@y'",
        ),
        ("HTTPS://me@files.example.org/a@b", "'HTTPS://files.example.org/a@b'"),
        ("https://files.example.org/a@b", "'https://files.example.org/a@b'"),
    ],
)
def test_watch_tick_logs_links_in_full_but_without_credentials(watch, caplog, source, label):
    watch.source = source

    with caplog.at_level("INFO", logger="konkikai.anilist.sync"):
        _tick(watch, 0.0, 4.0)
        _tick(watch, 3.0, 4.0)

    assert f"timer started for {label}" in caplog.text
    # The outcome of the reading: an episode or none
    assert caplog.messages[-1].endswith(label)
    assert "me@" not in caplog.text
    assert "p%40ss" not in caplog.text


def test_watch_tick_logs_the_file_name_the_server_of_a_link_sends(watch, caplog):
    config.write_trusted_domains(True, ["files.example.org"])
    link = "https://files.example.org/download/8f3a"
    name = "[Kumo] Frieren - 05.mkv"
    watch.source = link.replace("://", "://me:secret@")

    with caplog.at_level("INFO", logger="konkikai.anilist.sync"):
        _tick(watch, 0.0, 4.0)
        resolve_title._store[link] = resolve_title._Lookup(
            resolve_title.HeaderName(name), time.time(), direct=True
        )
        _tick(watch, 3.0, 4.0)

    started, met = [m for m in caplog.messages if link in m]
    assert started.endswith(f"timer started for '{link}'")
    assert met.endswith(f"source='{link}' ('{name}')")


@pytest.mark.parametrize(
    ("mpv_path", "mpv_duration", "video_length"),
    [(None, 1440.0, 1440.0), (None, None, None), ("https://x.com/other", 1440.0, None)],
    ids=["known", "unknown", "of-another-file"],
)
def test_watch_tick_passes_the_length_mpv_reports_for_the_source(
    watch, mpv_path, mpv_duration, video_length
):
    watch.source = _x_link(1, "Frieren Episode 3")
    _map_link(watch.source)
    watch.mpv_path, watch.mpv_duration = mpv_path, mpv_duration

    _tick(watch, 0.0, 4.0)
    _tick(watch, 3.0, 4.0)

    assert [call["video_length"] for call in watch.calls] == [video_length]


def test_watch_tick_times_a_file_by_its_name_in_any_directory(watch):
    _tick(watch, 0.0, 4.0)
    watch.source = "[Grp] Show - 03.mkv"
    _tick(watch, 2.0, 4.0)

    assert [call["source"] for call in watch.calls] == ["[Grp] Show - 03.mkv"]


def test_disabled_sync_never_updates(watch):
    watch.settings = WatchSettings(enabled=False, position_percent=50.0, played_percent=25.0)

    for now, position in [(0.0, 0.0), (1.0, 4.0), (2.0, 3.9), (3.0, 4.0)]:
        _tick(watch, now, position)

    assert watch.calls == []
    assert watch.snapshots == 0


def test_switching_sync_logs_and_notifies_once_per_change(watch, caplog):
    off = WatchSettings(enabled=False, position_percent=50.0, played_percent=25.0)

    with caplog.at_level("INFO", logger="konkikai.anilist.sync"):
        for settings in [off, off, DEFAULTS, DEFAULTS, off]:
            watch.settings = settings
            _tick(watch, 0.0, 0.0)

    assert watch.notified == ["anilist"] * 3
    messages = [
        r.getMessage() for r in caplog.records if r.getMessage().startswith("AniList watch: o")
    ]
    assert messages == [
        "AniList watch: off (anilist.sync in config.toml)",
        "AniList watch: on",
        "AniList watch: off (anilist.sync in config.toml)",
    ]


@pytest.mark.parametrize(
    "error",
    [PermissionError("config.toml"), config.ConfigError("config.toml: not valid TOML")],
    ids=["unreadable", "invalid"],
)
def test_unreadable_settings_warn_once_and_pause(watch, monkeypatch, caplog, error):
    def unreadable():
        raise error

    monkeypatch.setattr(anilist_sync, "read_watch_settings", unreadable)

    with caplog.at_level("WARNING", logger="konkikai.anilist.sync"):
        for now, position in [(0.0, 0.0), (1.0, 4.0), (2.0, 3.9), (3.0, 4.0)]:
            _tick(watch, now, position)

    assert watch.calls == []
    assert watch.snapshots == 0
    assert len(caplog.records) == 1
    assert "cannot read settings" in caplog.records[0].getMessage()


def test_watch_tick_drops_rejected_token(watch, monkeypatch):
    dropped = []

    def rejected(**kwargs):
        raise anilist_sync.TokenRejected("t")

    monkeypatch.setattr(anilist_sync, "try_update_progress", rejected)
    monkeypatch.setattr(
        sessions, "drop_token", lambda token, reason: dropped.append((token, reason)) or []
    )

    for now, position in [(0.0, 0.0), (1.0, 4.0), (3.0, 4.0)]:
        _tick(watch, now, position)

    assert dropped == [("t", "revoked")]


def test_graphql_raises_token_rejected(monkeypatch):
    monkeypatch.setattr(anilist_resolve, "is_rate_limited", lambda: False)
    monkeypatch.setattr(anilist_resolve, "_wait_turn", lambda: True)
    answer = SimpleNamespace(code=401, body=b"")

    def urlopen(req, *, timeout):
        if answer.code == 200:
            response = io.BytesIO(answer.body)
            response.headers = {}
            return contextlib.nullcontext(response)
        raise urllib.error.HTTPError(
            req.full_url, answer.code, "error", {}, io.BytesIO(answer.body)
        )

    monkeypatch.setattr(anilist_sync.http_keepalive, "urlopen", urlopen)

    with pytest.raises(anilist_sync.TokenRejected) as unauthorized:
        anilist_sync._graphql(anilist_sync.VIEWER_QUERY, token="tok")
    assert unauthorized.value.token == "tok"
    assert anilist_sync._graphql(anilist_sync.VIEWER_QUERY) is None

    answer.code = 400
    answer.body = json.dumps({"errors": [{"message": "Invalid token", "status": 400}]}).encode()
    with pytest.raises(anilist_sync.TokenRejected) as invalid:
        anilist_sync._graphql(anilist_sync.VIEWER_QUERY, token="tok")
    assert invalid.value.token == "tok"

    answer.body = json.dumps({"errors": [{"message": "Validation error", "status": 400}]}).encode()
    assert anilist_sync._graphql(anilist_sync.VIEWER_QUERY, token="tok") is None

    answer.code = 200
    answer.body = json.dumps(
        {"errors": [{"message": "Unauthorized", "status": 401}], "data": None}
    ).encode()
    with pytest.raises(anilist_sync.TokenRejected) as in_body:
        anilist_sync._graphql(anilist_sync.VIEWER_QUERY, token="tok")
    assert in_body.value.token == "tok"


def _browser(user_id: int, *, saved_at: float = 0) -> dict:
    return {
        "access_token": f"token-{user_id}",
        "user_id": user_id,
        "username": f"user{user_id}",
        "saved_at": saved_at,
        "local": False,
        "device": f"device {user_id}",
    }


def test_watch_tick_updates_enabled_accounts_only():
    sessions.set_browser("b1", _browser(1))
    sessions.set_browser("b2", _browser(2))
    sessions.hold(1, "b1", "t1")

    assert anilist_sync._sync_session_keys() == ["b1"]


def test_settings_roundtrip_anilist_keys():
    _use_config('[downloads]\nftp_host = "h"\n')
    client = server.app.test_client()
    env = {ENV_KEY: "local"}

    client.post(
        "/api/settings",
        json={"anilistSync": "0", "anilistPositionPercent": "60", "anilistPlayedPercent": "30"},
        environ_base=env,
    )
    settings = client.get("/api/settings", environ_base=env).json

    assert settings["anilistSync"] == "0"
    assert settings["anilistPositionPercent"] == "60"
    assert settings["anilistPlayedPercent"] == "30"
    assert settings["ftpHost"] == "h"

    client.post("/api/settings", json={"anilistSync": False}, environ_base=env)
    settings = client.get("/api/settings", environ_base=env).json

    assert settings["anilistSync"] == "0"


def test_settings_switch_anilist_sync_from_the_host_only():
    _use_config("[anilist]\nsync = true\n")
    client = server.app.test_client()
    lan = {ENV_KEY: "lan"}

    response = client.post(
        "/api/settings",
        json={"anilistSync": "0", "anilistPositionPercent": "60"},
        environ_base=lan,
    )

    assert response.status_code == 403
    settings = client.get("/api/settings", environ_base=lan).json
    assert settings["anilistSync"] == "1"
    assert settings["anilistPositionPercent"] == ""
    response = client.post("/api/settings", json={"anilistPositionPercent": "60"}, environ_base=lan)
    assert response.status_code == 200


@pytest.fixture
def progress(monkeypatch):
    """Drive ``try_update_progress`` against a scripted MediaList GraphQL answer."""
    state = SimpleNamespace(
        media_list=None,
        media_list_collection=None,
        rate_limited=False,
        saves=[],
        saved_media={},
    )

    def graphql(query, variables=None, token=None):
        if query is anilist_sync.MEDIA_LIST_QUERY:
            return state.media_list
        if query is user_lists.MEDIA_LIST_COLLECTION:
            return state.media_list_collection
        state.saves.append({k: v for k, v in variables.items() if k != "scoreFormat"})
        return {
            "SaveMediaListEntry": {"progress": variables["progress"], "media": state.saved_media}
        }

    monkeypatch.setattr(
        anilist_sync,
        "_get_session",
        lambda key=None: {"user_id": 1, "access_token": "t", "username": "user"},
    )
    monkeypatch.setattr(
        anilist_sync.anilist_resolve, "_resolve", lambda title: {"id": 42, "title": title}
    )
    monkeypatch.setattr(anilist_sync.anilist_resolve, "is_rate_limited", lambda: state.rate_limited)
    monkeypatch.setattr(anilist_sync.anime_relations, "redirect", lambda mid, ep: (mid, ep))
    monkeypatch.setattr(anilist_sync, "_graphql", graphql)
    monkeypatch.setattr(anilist_sync, "_list_cache", {})
    monkeypatch.setattr(anilist_sync, "_reported", {})
    monkeypatch.setattr(anilist_sync, "_today", lambda: TODAY)
    return state


TODAY = date(2026, 11, 8)
TODAY_FUZZY = {"year": 2026, "month": 11, "day": 8}


def _update(episode: int) -> dict:
    return anilist_sync.try_update_progress(
        client_key="k", source=f"Show - {episode:02}.mkv", episode=episode
    )


def _list_entry(**fields) -> dict:
    return {"MediaList": {"media": {"episodes": 12}, **fields}}


@pytest.mark.parametrize("rate_limited", [False, True])
def test_failed_list_fetch_defers_progress_update(progress, rate_limited):
    progress.rate_limited = rate_limited

    result = _update(3)

    assert result["skipped"] == "list_unavailable"
    assert result["rateLimited"] is rate_limited
    assert result["mode"] == ("rate_limited" if rate_limited else "unavailable")
    assert anilist_sync._reported == {}
    assert anilist_sync._list_cache == {}

    progress.rate_limited = False
    progress.media_list = {"MediaList": {"progress": 2, "status": "CURRENT", "media": {}}}

    assert _update(3).get("updated") is True
    assert progress.saves == [{"mediaId": 42, "progress": 3, "status": "CURRENT"}]


def test_progress_update_goes_to_the_manually_mapped_media(progress):
    anilist_overrides.set_override("Oshi no Ko S2", {"id": 99, "title": "Oshi no Ko 2nd Season"})
    progress.media_list = {"MediaList": {"progress": 2, "status": "CURRENT", "media": {}}}

    result = anilist_sync.try_update_progress(
        client_key="k", source="[Kumo] Oshi no Ko S2 - 03 (1080p).mkv", episode=3
    )

    assert result.get("updated") is True
    assert progress.saves == [{"mediaId": 99, "progress": 3, "status": "CURRENT"}]


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_tracker_resolves_the_season_and_year_key(progress, monkeypatch):
    asked: list[str] = []

    def resolve(title):
        asked.append(title)
        return {"id": 42, "title": title}

    monkeypatch.setattr(anilist_sync.anilist_resolve, "_resolve", resolve)
    progress.media_list = {"MediaList": {"progress": 0, "status": "CURRENT", "media": {}}}

    for source in (
        "[Kumo] Mushoku Tensei S2 - 05 (1080p).mkv",
        "[Kumo] Pocket Monsters (2023) - 45 (1080p).mkv",
    ):
        anilist_sync.try_update_progress(client_key="k", source=source, episode=5)

    assert asked == ["Mushoku Tensei S2", "Pocket Monsters (2023)"]


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_an_episode_read_before_the_file_name_arrived_is_not_written(progress):
    """The episode of the URL must not be written to the series of the file name."""
    config.write_trusted_domains(True, ["files.example.org"])
    link = "https://files.example.org/download/8f3a"
    progress.media_list = {"MediaList": {"progress": 7, "status": "CURRENT", "media": {}}}
    episode = targets.episode_of(link)
    assert episode == 8
    resolve_title._store[link] = resolve_title._Lookup(
        resolve_title.HeaderName("[Kumo] Frieren - 05.mkv"), time.time(), direct=True
    )

    result = anilist_sync.try_update_progress(client_key="k", source=link, episode=episode)

    assert result == {"ok": True, "skipped": "reading_changed", "episode": 8}
    assert progress.saves == []
    assert anilist_sync._reported == {}


def test_mapping_change_during_a_tick_is_not_undone_by_it(progress, monkeypatch):
    def resolve_while_the_mapping_changes(title):
        anilist_sync.forget_reported()
        return {"id": 42, "title": title}

    monkeypatch.setattr(anilist_sync.anilist_resolve, "_resolve", resolve_while_the_mapping_changes)
    progress.media_list = {"MediaList": {"progress": 2, "status": "CURRENT", "media": {}}}

    assert _update(3).get("updated") is True
    assert anilist_sync._reported == {}


def test_episode_synced_to_the_wrong_media_syncs_again_after_mapping_it(progress, monkeypatch):
    source = "[Kumo] Oshi no Ko S2 - 03 (1080p).mkv"
    progress.media_list = {"MediaList": {"progress": 2, "status": "CURRENT", "media": {}}}

    def update() -> dict:
        return anilist_sync.try_update_progress(client_key="k", source=source, episode=3)

    assert update().get("updated") is True
    assert update().get("skipped") == "already_reported"

    media = {
        "id": 99,
        "siteUrl": "https://anilist.co/anime/99",
        "title": {"romaji": "Oshi no Ko 2nd Season"},
    }
    page = {"data": {"Page": {"pageInfo": {"hasNextPage": False}, "media": [media]}}}
    monkeypatch.setattr(anilist_resolve, "_graphql", lambda query, variables: page)
    response = server.app.test_client().post(
        "/api/anilist/mapping",
        json={"source": source, "mediaId": 99},
        environ_base={ENV_KEY: "lan"},
    )
    assert response.status_code == 200

    assert update().get("updated") is True
    assert [save["mediaId"] for save in progress.saves] == [42, 99]


def test_redirected_episode_is_remembered_by_the_source_episode(progress, monkeypatch):
    redirects: list[tuple[int, int]] = []

    def redirect(media_id, episode):
        redirects.append((media_id, episode))
        return 99, episode - 12

    monkeypatch.setattr(anilist_sync.anime_relations, "redirect", redirect)
    progress.media_list = {"MediaList": {"progress": 4, "status": "CURRENT", "media": {}}}

    assert _update(17).get("updated") is True
    assert _update(17).get("skipped") == "already_reported"
    assert redirects == [(42, 17)]
    assert progress.saves == [{"mediaId": 99, "progress": 5, "status": "CURRENT"}]


def test_progress_toast_reaches_every_browser_of_the_account(progress):
    sessions.set_browser("k", _browser(1))
    sessions.set_browser("k2", _browser(1))
    progress.media_list = {"MediaList": {"progress": 2, "status": "CURRENT", "media": {}}}

    assert _update(3).get("updated") is True
    for browser in ("k", "k2"):
        [entry] = notifications.read(browser, 1, 0)["entries"]
        assert (entry["kind"], entry["audience"]) == ("anilist_progress", "account")
        assert entry["payload"]["username"] == "user"
    [hint] = notifications.read("unbound", None, 0)["entries"]
    assert (hint["kind"], hint["audience"]) == ("anilist_progress", "unbound")
    stored = json.loads(notifications._log_path().read_text(encoding="utf-8"))
    assert [e["kind"] for e in stored["entries"]] == ["anilist_progress"]


def test_progress_update_is_added_to_the_room_log(progress, monkeypatch):
    lines: list[str] = []
    monkeypatch.setattr(konkikai, "syncplay_connection", SimpleNamespace(add_log_line=lines.append))
    progress.media_list = {"MediaList": {"progress": 2, "status": "CURRENT", "media": {}}}

    assert _update(3).get("updated") is True
    assert lines == ["AniList: user set Anime to ep 3"]


def test_first_episode_writes_the_start_date(progress):
    progress.media_list = _list_entry(progress=0, status="PLANNING")

    assert _update(1).get("updated") is True
    assert progress.saves == [
        {"mediaId": 42, "progress": 1, "status": "CURRENT", "startedAt": TODAY_FUZZY}
    ]


def test_final_episode_of_a_rewatch_counts_it(progress):
    progress.media_list = _list_entry(progress=11, status="REPEATING", repeat=2)

    result = _update(12)

    assert result["completed"] is True
    assert progress.saves == [{"mediaId": 42, "progress": 12, "status": "COMPLETED", "repeat": 3}]


def test_first_episode_of_a_completed_show_offers_rewatching(progress):
    sessions.set_browser("k", _browser(1))
    progress.media_list = _list_entry(progress=12, status="COMPLETED")

    result = _update(1)

    assert result["skipped"] == "rewatch_prompt"
    assert progress.saves == []
    [entry] = notifications.read("k", 1, 0)["entries"]
    assert (entry["kind"], entry["audience"]) == ("anilist_rewatch_prompt", "account")
    toast = entry["payload"]
    assert (toast["mediaId"], toast["episode"], toast["status"]) == (42, 1, "COMPLETED")
    assert anilist_sync._reported == {(1, "Show - 01.mkv"): 1}
    assert notifications.read("unbound", None, 0)["entries"] == []
    stored = json.loads(notifications._log_path().read_text(encoding="utf-8"))
    assert [e["kind"] for e in stored["entries"]] == ["anilist_rewatch_prompt"]


def test_total_learned_from_the_saved_media_completes_the_show(progress):
    progress.media_list = {"MediaList": {"progress": 11, "status": "CURRENT", "media": {}}}
    progress.saved_media = {"episodes": 12}

    result = _update(12)

    assert result["completed"] is True
    assert progress.saves == [
        {"mediaId": 42, "progress": 12, "status": "CURRENT"},
        {"mediaId": 42, "progress": 12, "status": "COMPLETED", "completedAt": TODAY_FUZZY},
    ]


@pytest.fixture
def media_details(monkeypatch):
    """Script AniList's answer to the details query of media 42; `calls` logs the asked ids."""
    state = SimpleNamespace(now=1000.0, media={"id": 42, "duration": 24}, calls=[])

    def graphql(query, variables):
        assert query is anilist_details.DETAILS_QUERY
        state.calls.append(variables["id"])
        return state.media and {"data": {"Page": {"media": [state.media]}}}

    monkeypatch.setattr(anilist_resolve, "_graphql", graphql)
    monkeypatch.setattr(
        anilist_details, "time", SimpleNamespace(monotonic=lambda: state.now, time=time.time)
    )
    return state


HALF_LENGTH = 12 * 60.0
# The real one, for tests that use the `watch` fixture, which replaces it.
_try_update_progress = anilist_sync.try_update_progress


def _update_link(link: str, episode: int, video_length: float | None) -> dict:
    return anilist_sync.try_update_progress(
        client_key="k", source=link, episode=episode, video_length=video_length
    )


def test_a_link_shorter_than_half_an_episode_writes_nothing(progress, media_details, caplog):
    link = _x_link(1, "Frieren Episode 3")
    _map_link(link)
    progress.media_list = _list_entry(progress=2, status="CURRENT")

    with caplog.at_level("INFO", logger="konkikai.anilist.sync"):
        result = _update_link(link, 3, HALF_LENGTH - 1)
        again = _update_link(link, 3, HALF_LENGTH - 1)

    assert progress.saves == []
    assert result == {
        "ok": True,
        "skipped": "too_short",
        "episode": 3,
        "mediaId": 42,
        "title": "Frieren",
    }
    assert again["skipped"] == "already_reported"
    assert len([r for r in caplog.records if "too_short" in r.getMessage()]) == 1


def test_a_short_link_offers_no_rewatch(progress, media_details):
    link = _x_link(1, "Frieren Episode 1")
    _map_link(link)
    progress.media_list = _list_entry(progress=12, status="COMPLETED")

    assert _update_link(link, 1, HALF_LENGTH - 1)["skipped"] == "too_short"
    assert notifications.read("k", 1, 0)["entries"] == []


@pytest.mark.parametrize(
    ("duration", "video_length"),
    [(24, HALF_LENGTH), (None, 1.0), (24, None)],
    ids=["half", "no-length-on-anilist", "no-video-length"],
)
def test_a_link_not_known_to_be_too_short_writes(progress, media_details, duration, video_length):
    link = _x_link(1, "Frieren Episode 3")
    _map_link(link)
    media_details.media["duration"] = duration
    progress.media_list = _list_entry(progress=2, status="CURRENT")

    assert _update_link(link, 3, video_length).get("updated") is True
    assert [save["mediaId"] for save in progress.saves] == [42]


def test_a_link_waits_for_the_length_of_an_episode(progress, media_details):
    link = _x_link(1, "Frieren Episode 3")
    _map_link(link)
    progress.media_list = _list_entry(progress=2, status="CURRENT")
    media, media_details.media = media_details.media, None

    for _ in range(2):
        result = _update_link(link, 3, HALF_LENGTH)
        assert (result.get("skipped"), result.get("mode")) == ("list_unavailable", "unavailable")
    assert progress.saves == []
    assert anilist_sync._reported == {}
    assert media_details.calls == [42]

    media_details.media = media
    media_details.now += 60.0
    assert _update_link(link, 3, HALF_LENGTH).get("updated") is True


@pytest.mark.parametrize(
    ("mpv_duration", "saved"), [(None, [3]), (8.0, [])], ids=["unknown", "short"]
)
def test_watch_tick_judges_a_link_by_the_length_of_mpv_only(
    watch, progress, media_details, monkeypatch, mpv_duration, saved
):
    # The snapshot says 8 s in both cases, as Syncplay's estimate would.
    monkeypatch.setattr(anilist_sync, "try_update_progress", _try_update_progress)
    watch.source = _x_link(1, "Frieren Episode 3")
    _map_link(watch.source)
    watch.mpv_duration = mpv_duration
    progress.media_list = _list_entry(progress=2, status="CURRENT")

    _tick(watch, 0.0, 4.0)
    _tick(watch, 3.0, 4.0)

    assert [save["progress"] for save in progress.saves] == saved


def test_a_short_file_writes_without_asking_for_the_length(progress, media_details):
    progress.media_list = _list_entry(progress=2, status="CURRENT")

    result = anilist_sync.try_update_progress(
        client_key="k", source="Show - 03.mkv", episode=3, video_length=1.0
    )

    assert result.get("updated") is True
    assert media_details.calls == []


def test_links_with_the_same_last_segment_are_reported_apart(progress):
    links = [_x_link(1, "Frieren Episode 3"), _x_link(2, "Frieren Episode 3")]
    _map_link(links[0])
    progress.media_list = {"MediaList": None}

    for link in links:
        assert _update_link(link, 3, None)["skipped"] == "not_next_episode"
    assert anilist_sync._reported == {(1, link): 3 for link in links}


def test_missing_list_entry_is_not_next_episode(progress):
    progress.media_list = {"MediaList": None}

    result = _update(3)

    assert result["skipped"] == "not_next_episode"
    assert anilist_sync._reported == {(1, "Show - 03.mkv"): 3}


def _forget_user_lists():
    user_lists._lists.clear()
    user_lists._last_attempt.clear()
    user_lists._last_failure.clear()


def test_list_status_batch_skips_failed_fetches(progress, monkeypatch):
    monkeypatch.setattr(anilist_sync, "_cover_for_media_id", lambda mid, entry=None: None)

    # Collection failure with nothing cached: no status at all, not "not on list".
    progress.media_list_collection = None
    assert anilist_sync.fetch_list_status_batch(1, "t", [42]) is None

    # Empty collection → not on list for the requested id.
    progress.media_list_collection = {"MediaListCollection": {"lists": []}}
    _forget_user_lists()
    assert anilist_sync.fetch_list_status_batch(1, "t", [42]) == {
        42: {
            "inList": False,
            "progress": None,
            "status": None,
            "score": None,
            "episodes": None,
            "coverImage": None,
        }
    }

    # Entry present in the collection → in-list progress.
    progress.media_list_collection = {
        "MediaListCollection": {
            "lists": [
                {
                    "entries": [
                        {
                            "mediaId": 42,
                            "progress": 3,
                            "status": "CURRENT",
                            "score": 6,
                            "media": {"id": 42, "episodes": 12},
                        }
                    ]
                }
            ]
        }
    }
    _forget_user_lists()
    assert anilist_sync.fetch_list_status_batch(1, "t", [42]) == {
        42: {
            "inList": True,
            "progress": 3,
            "status": "CURRENT",
            "score": 6,
            "episodes": 12,
            "coverImage": None,
        }
    }


def test_list_status_batch_fetches_covers_outside_list_lock(monkeypatch):
    def cover(mid, entry=None):
        assert not anilist_sync._list_lock.locked()
        assert not user_lists._lock.locked()
        return f"https://img/{mid}"

    user_lists.seed(1, {8: {"progress": 3, "status": "CURRENT"}})
    monkeypatch.setattr(anilist_sync, "_cover_for_media_id", cover)

    assert anilist_sync.fetch_list_status_batch(1, "t", [7, 8]) == {
        7: {
            "inList": False,
            "progress": None,
            "status": None,
            "score": None,
            "episodes": None,
            "coverImage": "https://img/7",
        },
        8: {
            "inList": True,
            "progress": 3,
            "status": "CURRENT",
            "score": 0,
            "episodes": None,
            "coverImage": "https://img/8",
        },
    }


@pytest.mark.parametrize(
    ("resolved", "status"),
    [
        ({"id": None, "mode": "rate_limited", "rateLimited": True}, 503),
        ({"id": None, "mode": "unavailable", "rateLimited": False}, 503),
        ({"id": None, "mode": "search"}, 404),
    ],
)
def test_next_episode_unresolved_source_status(monkeypatch, resolved, status):
    monkeypatch.setattr(anilist_resolve, "_resolve", lambda title: resolved)

    response = _post_next_episode({"username": "u", "source": "Show - 03.mkv"})

    assert response.status_code == status


SHOW_MEDIA = {
    "id": 7,
    "episodes": 12,
    "title": {"romaji": "Show", "english": None, "native": None, "userPreferred": "Show"},
    "synonyms": [],
}


@pytest.fixture
def media_root(monkeypatch, tmp_path):
    from konkikai.media import browser

    monkeypatch.setattr(browser, "_load_roots", lambda: [tmp_path])
    return tmp_path


def _fake_graphql(monkeypatch, payload):
    calls = []

    def fake(query, variables):
        calls.append(variables)
        return payload

    # Drop short-lived list / disk caches so consecutive tests with the same
    # username or media root do not reuse each other's answers.
    anilist_resolve._watching_list_cache.clear()
    monkeypatch.setattr(anilist_resolve, "_graphql", fake)
    return calls


def _fake_file_resolves_to_media(monkeypatch, accepted: str):
    calls = []

    def fake(name, media_id):
        calls.append((name, media_id == 7 and name == accepted))
        return calls[-1][1]

    monkeypatch.setattr(anilist_resolve, "_file_resolves_to_media", fake)
    return calls


def _post_next_episode(body: dict):
    return server.app.test_client().post(
        "/api/anilist_next_episode",
        json=body,
        environ_base={ENV_KEY: "local"},
    )


def test_next_episode_after_row_needs_no_username(monkeypatch, media_root):
    (media_root / "Another Show - 04.mkv").touch()
    (media_root / "Show - 04.mkv").touch()
    asked: list[str] = []

    def resolve(title):
        asked.append(title)
        return {"id": 7, "mode": "catalog_map", "title": "Show"}

    monkeypatch.setattr(anilist_resolve, "_resolve", resolve)
    graphql_calls = _fake_graphql(monkeypatch, {"data": {"Media": SHOW_MEDIA}})
    resolves_calls = _fake_file_resolves_to_media(monkeypatch, "Show - 04.mkv")

    response = _post_next_episode({"source": "Show - 03.mkv", "afterRow": True, "username": "u"})

    assert response.status_code == 200
    body = response.get_json()
    assert body["name"] == "Show - 04.mkv"
    assert body["episode"] == 4
    assert body["afterEpisode"] == 3
    assert body["match"] == "anilist"
    assert asked == ["Show"]
    assert ("Another Show - 04.mkv", False) in resolves_calls
    assert not any("userName" in variables for variables in graphql_calls)


@pytest.mark.parametrize(
    "resolved",
    [
        {"id": None, "mode": "search"},
        {"id": None, "mode": "unavailable", "rateLimited": False},
        {"id": None, "mode": "rate_limited", "rateLimited": True},
        {"id": 7, "mode": "catalog_map"},
    ],
    ids=["search", "unavailable", "rate_limited", "media_query_failed"],
)
def test_next_episode_after_row_falls_back_to_title_match(monkeypatch, media_root, resolved):
    (media_root / "Another Show - 04.mkv").touch()
    (media_root / "Show - 04.mkv").touch()
    monkeypatch.setattr(anilist_resolve, "_resolve", lambda title: resolved)
    _fake_graphql(monkeypatch, None)

    response = _post_next_episode({"source": "Show - 03.mkv", "afterRow": True})

    assert response.status_code == 200
    body = response.get_json()
    assert body["name"] == "Show - 04.mkv"
    assert body["match"] == "title"
    assert body["mediaId"] is None


def test_next_episode_after_row_past_last_episode(monkeypatch, media_root):
    (media_root / "Show - 13.mkv").touch()
    monkeypatch.setattr(
        anilist_resolve,
        "_resolve",
        lambda title: {"id": 7, "mode": "catalog_map", "title": "Show"},
    )
    _fake_graphql(monkeypatch, {"data": {"Media": SHOW_MEDIA}})
    _fake_file_resolves_to_media(monkeypatch, "Show - 13.mkv")

    response = _post_next_episode({"source": "Show - 12.mkv", "afterRow": True})

    assert response.status_code == 404
    assert response.get_json()["error"] == "completed"


def test_next_episode_after_row_needs_an_episode(monkeypatch, media_root):
    def no_lookup(title):
        raise AssertionError("a source without an episode reached the resolver")

    monkeypatch.setattr(anilist_resolve, "_resolve", no_lookup)

    response = _post_next_episode({"source": "Show.mkv", "afterRow": True})

    assert response.status_code == 400
    assert response.get_json()["error"] == "no_episode"


@pytest.mark.parametrize(
    "body",
    [
        {"afterRow": True},
        {"source": "", "afterRow": True},
        {"source": 3, "username": "u"},
        {"source": "x" * (targets.MAX_SOURCE_LENGTH + 1), "afterRow": True},
        {"title": "Show", "afterEpisode": 3},
    ],
    ids=["missing", "empty", "not_a_string", "too_long", "title"],
)
def test_next_episode_needs_a_source(media_root, body):
    response = _post_next_episode(body)

    assert response.status_code == 400
    assert response.get_json()["error"] == "bad_request"


def test_next_episode_by_progress_still_works(monkeypatch, media_root):
    (media_root / "Show - 04.mkv").touch()
    monkeypatch.setattr(
        anilist_resolve,
        "_resolve",
        lambda title: {"id": 7, "mode": "catalog_map", "title": "Show"},
    )
    graphql_calls = _fake_graphql(
        monkeypatch,
        {"data": {"MediaList": {"progress": 3, "status": "CURRENT"}, "Media": SHOW_MEDIA}},
    )
    _fake_file_resolves_to_media(monkeypatch, "Show - 04.mkv")

    response = _post_next_episode({"username": "u", "source": "Show - 01.mkv"})

    assert response.status_code == 200
    body = response.get_json()
    assert body["episode"] == 4
    assert body["mode"] == "anilist_progress"
    assert any(variables.get("userName") == "u" for variables in graphql_calls)


def test_next_episode_by_progress_requires_username(media_root):
    response = _post_next_episode({"source": "Show - 03.mkv"})

    assert response.status_code == 400


MUSHOKU_S1_ID = 108465
MUSHOKU_S2_ID = 146065


def _resolve_mushoku(title):
    media_id = MUSHOKU_S2_ID if title == "Mushoku Tensei S2" else MUSHOKU_S1_ID
    return {"id": media_id, "mode": "catalog_key", "title": title}


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_episode_file_is_accepted_by_its_season_key(monkeypatch):
    monkeypatch.setattr(anilist_resolve, "_resolve", _resolve_mushoku)

    assert anilist_resolve._file_resolves_to_media("Mushoku Tensei S2 - 06.mkv", MUSHOKU_S2_ID)
    assert not anilist_resolve._file_resolves_to_media("Mushoku Tensei - 06.mkv", MUSHOKU_S2_ID)


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_watching_next_accepts_the_season_file_of_a_current_entry(monkeypatch, media_root):
    (media_root / "Mushoku Tensei - 06.mkv").touch()
    (media_root / "Mushoku Tensei S2 - 06.mkv").touch()
    monkeypatch.setattr(anilist_resolve, "_resolve", _resolve_mushoku)
    entry = {
        "progress": 5,
        "status": "CURRENT",
        "media": {
            "id": MUSHOKU_S2_ID,
            "episodes": 12,
            "synonyms": [],
            "title": {"romaji": "Mushoku Tensei II"},
        },
    }
    _fake_graphql(monkeypatch, {"data": {"MediaListCollection": {"lists": [{"entries": [entry]}]}}})

    response = server.app.test_client().post(
        "/api/anilist/watching_next",
        json={"username": "u"},
        environ_base={ENV_KEY: "local"},
    )

    assert response.status_code == 200
    added = response.get_json()["added"]
    assert [(a["name"], a["mediaId"]) for a in added] == [
        ("Mushoku Tensei S2 - 06.mkv", MUSHOKU_S2_ID)
    ]


def test_resolve_many_prefers_catalog_match(monkeypatch):
    local = {"id": 7, "mode": "catalog_map", "title": "Show"}

    def no_network(*args, **kwargs):
        raise AssertionError("catalog match must not query AniList")

    monkeypatch.setattr(anilist_resolve, "_cache", {})
    monkeypatch.setattr(anilist_resolve.anilist_catalog, "try_match", lambda title: local)
    monkeypatch.setattr(anilist_resolve, "_graphql_search_batch", no_network)

    assert anilist_resolve.resolve_many(["Show"]) == {"Show": local}
    assert anilist_resolve._resolve("Show") == local


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
@pytest.mark.parametrize(
    "name", ["Show - 04.mkv", "Season 1/Show - 04.mkv", "Season 1\\Show - 04.mkv"]
)
def test_series_query_reads_the_nested_aniparse_title(name):
    assert targets.series_query(name) == "Show"


def test_watching_next_ftp_adds_filename_without_downloading(monkeypatch):
    from konkikai.media.sftp import downloads as sftp_downloads
    from konkikai.media.sftp import search as sftp_search

    entry = {
        "progress": 2,
        "status": "CURRENT",
        "media": {
            "id": 99,
            "episodes": 12,
            "synonyms": [],
            "title": {"romaji": "Show Title"},
            "coverImage": {"large": "https://img/99.jpg"},
        },
    }
    _fake_graphql(monkeypatch, {"data": {"MediaListCollection": {"lists": [{"entries": [entry]}]}}})
    monkeypatch.setattr(anilist_resolve, "_find_episode_file", lambda *a, **k: None)

    def unified_search(q):
        assert "Show Title" in q
        return {
            "ok": True,
            "results": [
                {"name": "Show Title - 03.mkv", "path": "/remote/Show Title - 03.mkv"},
            ],
        }

    def start_download(remote):
        raise AssertionError(f"must not download {remote}")

    monkeypatch.setattr(sftp_search, "unified_search", unified_search)
    monkeypatch.setattr(sftp_downloads, "start_download", start_download)

    response = server.app.test_client().post(
        "/api/anilist/watching_next",
        json={"username": "u", "count": 1, "includeFtp": True},
        environ_base={ENV_KEY: "local"},
    )

    assert response.status_code == 200
    data = response.get_json()
    assert data["added"] == [
        {
            "path": "Show Title - 03.mkv",
            "name": "Show Title - 03.mkv",
            "episode": 3,
            "title": "Show Title",
            "mediaId": 99,
            "source": "ftp",
            "remote": "/remote/Show Title - 03.mkv",
        }
    ]
    assert data["shows"][0]["mediaId"] == 99
    assert data["shows"][0]["files"][0]["path"] == "Show Title - 03.mkv"


def test_media_episodes_finds_local_files(monkeypatch, media_root):
    (media_root / "Show Title - 01.mkv").touch()
    (media_root / "Show Title - 02.mkv").touch()
    monkeypatch.setattr(
        anilist_resolve,
        "_find_episode_file",
        lambda titles, ep, media_id=None, files=None: {
            "name": f"Show Title - {ep:02d}.mkv",
            "rel": f"Show Title - {ep:02d}.mkv",
        },
    )

    response = server.app.test_client().post(
        "/api/anilist/media_episodes",
        json={
            "mediaId": 42,
            "count": 2,
            "startEpisode": 1,
            "title": "Show Title",
            "episodes": 12,
        },
        environ_base={ENV_KEY: "local"},
    )

    assert response.status_code == 200
    data = response.get_json()
    assert [a["path"] for a in data["added"]] == [
        "Show Title - 01.mkv",
        "Show Title - 02.mkv",
    ]

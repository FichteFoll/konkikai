"""Tests of the route that manually marks an AniList episode as watched."""

from __future__ import annotations

import json
import time
from datetime import date
from types import SimpleNamespace

import pytest
import rezero_media

from konkikai.anilist import catalog as anilist_catalog
from konkikai.anilist import overrides as anilist_overrides
from konkikai.anilist import relations as anime_relations
from konkikai.anilist import resolve as anilist_resolve
from konkikai.anilist import sync as anilist_sync
from konkikai.anilist import targets
from konkikai.web import notifications, server
from konkikai.web.dual_server import ENV_KEY

REMOTE_ENV = {ENV_KEY: "lan"}
USER_ID = 1
MEDIA_ID = 42
TODAY = date(2026, 11, 8)

REZERO_S2_E14 = "ReZero kara Hajimeru Isekai Seikatsu S2 E14 [1080p].mkv"
REZERO_S2_E17 = "ReZero kara Hajimeru Isekai Seikatsu S2 E17 [1080p].mkv"
MUSHOKU_S2_E05 = "[Kumo] Mushoku Tensei S2 - 05 (1080p).mkv"
OSHI_S2_E03 = "[Kumo] Oshi no Ko S2 - 03 (1080p).mkv"
YOUTUBE_SRC = "https://www.youtube.com/watch?v=x"


def _headers(browser: str) -> dict[str, str]:
    return {
        "X-Client-Id": browser,
        "X-Tab-Id": f"tab-{browser}",
        "X-Client-Device": "Pixel 8 - Chrome",
    }


def _entry(status: str, progress: int, episodes: int | None = 12, repeat: int = 0) -> dict:
    return {
        "MediaList": {
            "id": 7,
            "status": status,
            "progress": progress,
            "score": 0,
            "repeat": repeat,
            "media": {"id": MEDIA_ID, "episodes": episodes, "title": {"userPreferred": "Show"}},
        }
    }


@pytest.fixture
def anilist(monkeypatch):
    """Stub AniList: MediaList, Media and the progress mutation (recording its variables).

    The list entry is ``state.entries[media id]``, else ``state.media_list``.
    """
    state = SimpleNamespace(
        media_list={"MediaList": None},
        entries={},
        media={"Media": {"id": MEDIA_ID, "episodes": 12, "title": {"userPreferred": "Show"}}},
        saves=[],
        failing_save=None,
    )

    def media(media_id):
        return {**state.media["Media"], "id": media_id}

    def graphql(query, variables=None, token=None):
        if query is anilist_sync.MEDIA_LIST_QUERY:
            return state.entries.get(variables["mediaId"], state.media_list)
        if query is anilist_sync.MEDIA_BY_ID:
            return {"Media": media(variables["id"])}
        if query is anilist_sync.SAVE_PROGRESS:
            state.saves.append({k: v for k, v in variables.items() if k != "scoreFormat"})
            if len(state.saves) == state.failing_save:
                return None
            return {
                "SaveMediaListEntry": {
                    "id": 7,
                    "status": variables["status"],
                    "progress": variables["progress"],
                    "score": 0,
                    "repeat": variables.get("repeat", 0),
                    "media": media(variables["mediaId"]),
                }
            }
        raise AssertionError(f"unexpected AniList query {query[:40]!r}")

    monkeypatch.setattr(
        anilist_sync,
        "_viewer_from_token",
        lambda token: {
            "id": USER_ID,
            "name": "fichte",
            "avatar": {"medium": None},
            "mediaListOptions": {"scoreFormat": "POINT_10"},
        },
    )
    monkeypatch.setattr(anilist_sync, "_graphql", graphql)
    monkeypatch.setattr(anilist_sync, "_list_cache", {})
    monkeypatch.setattr(anilist_sync, "_reported", {})
    monkeypatch.setattr(anilist_sync, "_today", lambda: TODAY)
    monkeypatch.setattr(anilist_sync, "_room_log", lambda msg: None)
    return state


def _login(client, browser: str) -> None:
    response = client.post(
        "/api/anilist/auth/login",
        json={"accessToken": "secret-token"},
        headers=_headers(browser),
        environ_base=REMOTE_ENV,
    )
    assert response.status_code == 200


@pytest.fixture
def client(anilist):
    client = server.app.test_client()
    _login(client, "b1")
    return client


def _mark(client, body: dict, browser: str = "b1"):
    return client.post(
        "/api/anilist/mark_watched", json=body, headers=_headers(browser), environ_base=REMOTE_ENV
    )


def test_mark_watched_adds_a_show_missing_from_the_list(client, anilist):
    _login(client, "b2")

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 3})

    assert response.status_code == 200
    body = response.get_json()
    assert body["updated"] is True
    assert body["toast"]["kind"] == "anilist_progress"
    assert anilist.saves == [{"mediaId": MEDIA_ID, "progress": 3, "status": "CURRENT"}]
    assert notifications.read("b1", USER_ID, 0)["entries"] == []
    [entry] = notifications.read("b2", USER_ID, 0)["entries"]
    assert (entry["kind"], entry["audience"]) == ("anilist_progress", "account")
    assert entry["payload"]["username"] == "fichte"
    [hint] = notifications.read("unbound", None, 0)["entries"]
    assert (hint["kind"], hint["audience"]) == ("anilist_progress", "unbound")
    stored = json.loads(notifications._log_path().read_text(encoding="utf-8"))
    assert [e["kind"] for e in stored["entries"]] == ["anilist_progress"]
    assert anilist_sync._reported == {}


def test_mark_watched_without_a_client_id_hides_the_update_from_its_browser(anilist):
    client = server.app.test_client()
    anonymous = {"X-Tab-Id": "tab-anon", "X-Client-Device": "Pixel 8 - Chrome"}
    login = client.post(
        "/api/anilist/auth/login",
        json={"accessToken": "secret-token"},
        headers=anonymous,
        environ_base=REMOTE_ENV,
    )
    assert login.status_code == 200

    marked = client.post(
        "/api/anilist/mark_watched",
        json={"mediaId": MEDIA_ID, "episode": 3},
        headers=anonymous,
        environ_base=REMOTE_ENV,
    )
    assert marked.status_code == 200

    page = client.get("/api/notifications?after=0", headers=anonymous, environ_base=REMOTE_ENV)
    assert page.get_json()["entries"] == []


def test_mark_watched_answers_the_update_although_announcing_it_fails(client, anilist, monkeypatch):
    def fail(now):
        raise RuntimeError("log broken")

    monkeypatch.setattr(notifications, "_prune_locked", fail)

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 3})

    assert response.status_code == 200
    assert response.get_json()["updated"] is True
    assert anilist.saves == [{"mediaId": MEDIA_ID, "progress": 3, "status": "CURRENT"}]


def test_mark_watched_asks_before_resetting_to_episode_1(client, anilist):
    anilist.media_list = _entry("COMPLETED", 12)

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 1})

    assert response.status_code == 409
    assert response.get_json() == {
        "ok": False,
        "error": "choice_required",
        "mediaId": MEDIA_ID,
        "episode": 1,
        "progress": 12,
        "status": "COMPLETED",
        "choices": ["keep_dates", "restart", "rewatch"],
    }
    assert anilist.saves == []

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 1, "choice": "rewatch"})

    assert response.status_code == 200
    assert anilist.saves[-1]["status"] == "REPEATING"

    anilist.media_list = _entry("REPEATING", 3)
    anilist.saves.clear()

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 1, "choice": "rewatch"})

    assert response.status_code == 409
    assert response.get_json()["choices"] == ["keep_dates", "restart"]
    assert anilist.saves == []


def test_mark_watched_accepts_rewatching_a_completed_entry_without_progress(client, anilist):
    anilist.media_list = _entry("COMPLETED", 0)

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 1})

    assert response.status_code == 409
    body = response.get_json()
    assert (body["progress"], body["choices"]) == (0, ["keep_dates", "restart", "rewatch"])
    assert anilist.saves == []

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 1, "choice": "rewatch"})

    assert response.status_code == 200
    assert anilist.saves == [{"mediaId": MEDIA_ID, "progress": 1, "status": "REPEATING"}]


def test_mark_watched_rejects_a_choice_without_a_question(client, anilist):
    anilist.media_list = _entry("CURRENT", 3)

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 5, "choice": "restart"})

    assert response.status_code == 409
    assert response.get_json()["choices"] == []
    assert anilist.saves == []


def test_mark_watched_rejects_a_choice_for_a_show_missing_from_the_list(client, anilist):
    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 1, "choice": "rewatch"})

    assert response.status_code == 409
    body = response.get_json()
    assert (body["progress"], body["status"], body["choices"]) == (0, None, [])
    assert anilist.saves == []


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ({"mediaId": 0, "episode": 1}, "bad_mediaId"),
        ({"mediaId": MEDIA_ID, "episode": "3"}, "bad_episode"),
        ({"mediaId": MEDIA_ID, "episode": 3, "choice": "skip"}, "bad_choice"),
    ],
)
def test_mark_watched_rejects_bad_input(client, anilist, body, error):
    response = _mark(client, body)

    assert response.status_code == 400
    assert response.get_json()["error"] == error


def test_mark_watched_refuses_an_episode_beyond_the_total(client, anilist):
    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 13})

    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": "episode_beyond_total", "total": 12}
    assert anilist.saves == []


def test_mark_watched_needs_a_login(anilist):
    response = _mark(server.app.test_client(), {"mediaId": MEDIA_ID, "episode": 3}, browser="b9")

    assert response.status_code == 401
    assert response.get_json() == {"ok": False, "error": "not_logged_in"}


_UNAVAILABLE = {"ok": False, "error": "list_unavailable", "rateLimited": True}


@pytest.mark.parametrize(
    ("rate_limited", "turn_in", "status", "body"),
    [
        (True, 0.0, 503, _UNAVAILABLE),
        (False, 30.0, 503, _UNAVAILABLE),
        (False, 0.0, 502, {"ok": False, "error": "update_failed"}),
    ],
)
def test_mark_watched_reports_a_rate_limited_save_as_unavailable(
    client, anilist, monkeypatch, rate_limited, turn_in, status, body
):
    anilist.failing_save = 1
    monkeypatch.setattr(anilist_resolve, "is_rate_limited", lambda: rate_limited)
    monkeypatch.setattr(anilist_resolve, "next_turn_in", lambda: turn_in)

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 3})

    assert response.status_code == status
    assert response.get_json() == body


def test_mark_watched_rewatches_a_completed_movie_in_two_writes(client, anilist):
    anilist.media_list = _entry("COMPLETED", 1, episodes=1, repeat=2)
    rewatch = [
        {"mediaId": MEDIA_ID, "progress": 0, "status": "REPEATING"},
        {"mediaId": MEDIA_ID, "progress": 1, "status": "COMPLETED", "repeat": 3},
    ]

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 1})

    assert response.status_code == 200
    assert response.get_json()["toast"]["status"] == "COMPLETED"
    assert anilist.saves == rewatch

    anilist.saves.clear()

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 1, "choice": "rewatch"})

    assert response.status_code == 200
    assert anilist.saves == rewatch

    anilist.saves.clear()

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 1, "choice": "keep_dates"})

    assert response.status_code == 409
    assert response.get_json()["choices"] == []
    assert anilist.saves == []


def test_mark_watched_reports_a_failed_second_rewatch_write(client, anilist, monkeypatch):
    anilist.media_list = _entry("COMPLETED", 1, episodes=1, repeat=2)
    anilist.failing_save = 2
    monkeypatch.setattr(anilist_resolve, "is_rate_limited", lambda: False)
    monkeypatch.setattr(anilist_resolve, "next_turn_in", lambda: 0.0)

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 1})

    assert response.status_code == 502
    assert response.get_json() == {"ok": False, "error": "update_failed"}
    assert len(anilist.saves) == 2
    cached = anilist_sync._list_cache[(USER_ID, MEDIA_ID)][1]
    assert (cached["status"], cached["progress"]) == ("REPEATING", 0)


@pytest.fixture
def rezero_relations(monkeypatch):
    monkeypatch.setattr(
        anime_relations, "_rules", anime_relations._parse_rules(rezero_media.RELATIONS)
    )
    monkeypatch.setattr(anime_relations, "_loaded_at", time.time())


@pytest.fixture
def resolved(monkeypatch):
    """`_resolve` answers `state.result` for every title and records the titles."""
    state = SimpleNamespace(
        result={"id": 108632, "mode": "exact", "title": "Re:Zero 2nd Season"}, titles=[]
    )

    def resolve(title):
        state.titles.append(title)
        return state.result

    monkeypatch.setattr(anilist_resolve, "_resolve", resolve)
    return state


def test_mark_watched_by_source_updates_the_redirected_target(
    client, anilist, rezero_relations, resolved
):
    response = _mark(client, {"source": REZERO_S2_E17})

    assert response.status_code == 200
    body = response.get_json()
    assert (body["mediaId"], body["episode"]) == (119661, 4)
    assert anilist.saves == [{"mediaId": 119661, "progress": 4, "status": "CURRENT"}]
    assert resolved.titles == [targets.series_query(REZERO_S2_E17)]


def test_mark_watched_by_source_needs_an_episode(client, anilist, resolved):
    response = _mark(client, {"source": "[Kumo] Frieren (1080p).mkv"})

    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": "no_episode"}
    assert anilist.saves == []


@pytest.mark.parametrize(
    ("source", "asks_anilist"),
    [("[Kumo] Unknown Show - 05 (1080p).mkv", True), (YOUTUBE_SRC, False)],
)
def test_mark_watched_by_source_without_a_match(client, anilist, resolved, source, asks_anilist):
    resolved.result = {
        "id": None,
        "mode": "search",
        "title": None,
        "url": "https://anilist.co/search",
    }

    response = _mark(client, {"source": source})

    assert response.status_code == 404
    assert response.get_json() == {"ok": False, "error": "no_anilist_match"}
    assert bool(resolved.titles) is asks_anilist
    assert anilist.saves == []


def test_mark_watched_by_source_without_a_redirect_answers_no_match(
    client, anilist, resolved, monkeypatch
):
    def broken(anilist_id, episode):
        raise RuntimeError("broken rules")

    monkeypatch.setattr(anime_relations, "redirect", broken)

    response = _mark(client, {"source": REZERO_S2_E17})

    assert response.status_code == 404
    assert response.get_json() == {"ok": False, "error": "no_anilist_match"}
    assert anilist.saves == []


@pytest.mark.parametrize(("mode", "rate_limited"), [("rate_limited", True), ("unavailable", False)])
def test_mark_watched_by_source_while_matching_is_unavailable(
    client, anilist, resolved, mode, rate_limited
):
    resolved.result = {"id": None, "mode": mode, "title": None, "rateLimited": rate_limited}

    response = _mark(client, {"source": REZERO_S2_E17})

    assert response.status_code == 503
    assert response.get_json() == {
        "ok": False,
        "error": "match_unavailable",
        "rateLimited": rate_limited,
    }
    assert anilist.saves == []


@pytest.mark.parametrize(
    "body",
    [
        {"source": REZERO_S2_E17, "mediaId": MEDIA_ID},
        {"source": REZERO_S2_E17, "episode": 17},
        {"source": 17},
        {"source": ""},
        {"source": "x" * (targets.MAX_SOURCE_LENGTH + 1) + " - 05.mkv"},
    ],
)
def test_mark_watched_by_source_rejects_bad_input(client, anilist, resolved, body):
    response = _mark(client, body)

    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": "bad_request"}
    assert resolved.titles == []


def test_mark_watched_by_source_asks_with_the_target(client, anilist, rezero_relations, resolved):
    anilist.entries[119661] = _entry("COMPLETED", 12)

    response = _mark(client, {"source": REZERO_S2_E14})

    assert response.status_code == 409
    body = response.get_json()
    assert (body["error"], body["mediaId"], body["episode"]) == ("choice_required", 119661, 1)
    assert anilist.saves == []


def _media(mid: int, romaji: str, english: str | None = None) -> dict:
    return {
        "id": mid,
        "siteUrl": f"https://anilist.co/anime/{mid}",
        "title": {"romaji": romaji, "english": english},
        "synonyms": [],
    }


SEARCHABLE = [
    *rezero_media.FRANCHISE,
    _media(
        108465, "Mushoku Tensei: Isekai Ittara Honki Dasu", "Mushoku Tensei: Jobless Reincarnation"
    ),
    _media(
        146065,
        "Mushoku Tensei: Isekai Ittara Honki Dasu 2nd Season",
        "Mushoku Tensei: Jobless Reincarnation Season 2",
    ),
    _media(150672, "Oshi no Ko", "[Oshi No Ko]"),
]
MAPPED_OSHI_ID = 99


def _search(query: str) -> list[dict]:
    """AniList's search as observed: every query word starts a word of one title."""
    query_words = anilist_catalog._fold(query).split()

    def has_every_word(name: str) -> bool:
        words = anilist_catalog._fold(name).split()
        return all(any(w.startswith(q) for w in words) for q in query_words)

    return [
        m
        for m in SEARCHABLE
        if any(has_every_word(n) for n in [*filter(None, m["title"].values()), *m["synonyms"]])
    ]


def _forget_resolutions(monkeypatch) -> None:
    monkeypatch.setattr(anilist_resolve, "_cache", {})
    monkeypatch.setattr(anilist_catalog, "_catalog", {})
    monkeypatch.setattr(anilist_catalog, "_title_map", {})
    monkeypatch.setattr(anilist_catalog, "_misses", {})


@pytest.fixture
def anilist_search(monkeypatch, rezero_relations):
    """AniList stubbed at the GraphQL level, so both real resolvers run."""
    monkeypatch.setattr(anilist_catalog, "_loaded", True)
    _forget_resolutions(monkeypatch)
    monkeypatch.setattr(anilist_resolve, "is_rate_limited", lambda: False)
    monkeypatch.setattr(anilist_resolve, "next_turn_in", lambda: 0.0)
    monkeypatch.setattr(anilist_resolve, "rate_limited_remaining", lambda: 0.0)
    monkeypatch.setattr(anilist_resolve, "_graphql_search", _search)
    monkeypatch.setattr(
        anilist_resolve,
        "_graphql_search_batch",
        lambda searches, **_: {q: _search(q) for q in searches},
    )

    def graphql(query, variables):
        raise AssertionError(f"unexpected AniList query {query[:40]!r}")

    monkeypatch.setattr(anilist_resolve, "_graphql", graphql)
    monkeypatch.setattr(anilist_sync, "_cover_for_media_id", lambda media_id, list_entry=None: None)
    monkeypatch.setattr(
        anilist_overrides.events, "get_hub", lambda: SimpleNamespace(notify=lambda *t: None)
    )
    anilist_overrides.set_override(
        "Oshi no Ko S2", {"id": MAPPED_OSHI_ID, "title": "Oshi no Ko 2nd Season"}
    )


def _list_entry(media_id: int, progress: int) -> dict:
    return {
        "MediaList": {
            "id": 7,
            "status": "CURRENT",
            "progress": progress,
            "score": 0,
            "repeat": 0,
            "media": {"id": media_id, "episodes": 25, "title": {"userPreferred": "Show"}},
        }
    }


def test_row_mark_and_tracker_agree_on_the_target(client, anilist, anilist_search, monkeypatch):
    sources = [REZERO_S2_E17, MUSHOKU_S2_E05, OSHI_S2_E03]
    rows = client.post(
        "/api/anilist/match_batch", json={"sources": sources}, environ_base=REMOTE_ENV
    ).get_json()["results"]

    agreed = {}
    for source in sources:
        target = rows[source]["target"]
        anilist.entries[target["mediaId"]] = _list_entry(target["mediaId"], target["episode"] - 1)
        _forget_resolutions(monkeypatch)
        anilist.saves.clear()

        assert _mark(client, {"source": source}).status_code == 200
        marked = anilist.saves[-1]

        monkeypatch.setattr(anilist_sync, "_list_cache", {})
        monkeypatch.setattr(anilist_sync, "_reported", {})
        _forget_resolutions(monkeypatch)
        anilist.saves.clear()

        result = anilist_sync.try_update_progress(
            client_key="b1", source=source, episode=targets.episode_of(source)
        )
        assert result.get("updated") is True, result
        tracked = anilist.saves[-1]

        assert (
            (target["mediaId"], target["episode"])
            == (marked["mediaId"], marked["progress"])
            == (tracked["mediaId"], tracked["progress"])
        )
        agreed[source] = (target["mediaId"], target["episode"])

    assert agreed == {
        REZERO_S2_E17: (119661, 4),
        MUSHOKU_S2_E05: (146065, 5),
        OSHI_S2_E03: (MAPPED_OSHI_ID, 3),
    }

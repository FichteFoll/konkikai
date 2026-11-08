"""Tests of the route that manually marks an AniList episode as watched."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from playerctl_web.anilist import resolve as anilist_resolve
from playerctl_web.anilist import sync as anilist_sync
from playerctl_web.web import server
from playerctl_web.web.dual_server import ENV_KEY

REMOTE_ENV = {ENV_KEY: "lan"}
USER_ID = 1
MEDIA_ID = 42
TODAY = date(2026, 11, 8)


def _headers(browser: str) -> dict[str, str]:
    return {"X-Client-Id": browser, "X-Tab-Id": f"tab-{browser}", "X-Client-Device": "Pixel 8 - Chrome"}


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
    """Stub AniList: MediaList, Media and the progress mutation (recording its variables)."""
    state = SimpleNamespace(
        media_list={"MediaList": None},
        media={"Media": {"id": MEDIA_ID, "episodes": 12, "title": {"userPreferred": "Show"}}},
        saves=[],
        failing_save=None,
    )

    def graphql(query, variables=None, token=None):
        if query is anilist_sync.MEDIA_LIST_QUERY:
            return state.media_list
        if query is anilist_sync.MEDIA_BY_ID:
            return state.media
        if query is anilist_sync.SAVE_PROGRESS:
            state.saves.append(variables)
            if len(state.saves) == state.failing_save:
                return None
            return {
                "SaveMediaListEntry": {
                    "id": 7,
                    "status": variables["status"],
                    "progress": variables["progress"],
                    "score": 0,
                    "repeat": variables.get("repeat", 0),
                    "media": state.media["Media"],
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
    monkeypatch.setattr(anilist_sync, "_pending_toasts", {})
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
    assert not anilist_sync._pending_toasts.get("b1")
    assert [t["kind"] for t in anilist_sync._pending_toasts["b2"]] == ["anilist_progress"]
    assert anilist_sync._reported == {}


def test_mark_watched_asks_before_resetting_to_episode_1(client, anilist):
    anilist.media_list = _entry("COMPLETED", 12)

    response = _mark(client, {"mediaId": MEDIA_ID, "episode": 1})

    assert response.status_code == 409
    assert response.get_json() == {
        "ok": False,
        "error": "choice_required",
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

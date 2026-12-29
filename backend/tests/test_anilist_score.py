"""Tests of the score formats and the routes reading and saving a show's score."""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from konkikai.anilist import catalog, sessions, user_lists
from konkikai.anilist import sync as anilist_sync
from konkikai.anilist.scores import SCORE_FORMATS, normalize_format, validate_score
from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY

REMOTE = {"X-Client-Id": "b1", "X-Tab-Id": "t1", "X-Client-Device": "Pixel 8 - Chrome"}
REMOTE_ENV = {ENV_KEY: "lan"}
USER_ID = 1

UPPER_BOUNDS = {
    "POINT_100": (100, 101),
    "POINT_10_DECIMAL": (10, 10.1),
    "POINT_10": (10, 11),
    "POINT_5": (5, 6),
    "POINT_3": (3, 4),
}


@pytest.fixture
def anilist(monkeypatch):
    """Stub AniList: the viewer's score format, MediaList and the score mutation."""
    state = SimpleNamespace(
        score_format="POINT_10",
        viewer_reachable=True,
        token_rejected=False,
        media_list=None,
        saved=None,
        sent=[],
        asked_formats=[],
    )

    def graphql(query, variables=None, token=None):
        variables = dict(variables)
        state.asked_formats.append(variables.pop("scoreFormat"))
        if query is anilist_sync.MEDIA_LIST_QUERY:
            return state.media_list
        if query is anilist_sync.SAVE_SCORE:
            state.sent.append(variables)
            return {"SaveMediaListEntry": state.saved}
        raise AssertionError(f"unexpected AniList query {query[:40]!r}")

    def viewer(token):
        if state.token_rejected:
            raise anilist_sync.TokenRejected(token)
        if not state.viewer_reachable:
            return None
        return {
            "id": USER_ID,
            "name": "fichte",
            "avatar": {"medium": None},
            "mediaListOptions": {"scoreFormat": state.score_format},
        }

    monkeypatch.setattr(anilist_sync, "_viewer_from_token", viewer)
    monkeypatch.setattr(anilist_sync, "_graphql", graphql)
    monkeypatch.setattr(anilist_sync, "_list_cache", {})
    monkeypatch.setattr(anilist_sync, "_cover_for_media_id", lambda mid, entry=None: None)
    monkeypatch.setattr(anilist_sync.anime_relations, "ensure_loaded", lambda force=False: None)
    return state


def _login(anilist):
    client = server.app.test_client()
    response = client.post(
        "/api/anilist/auth/login",
        json={"accessToken": "secret-token"},
        headers=REMOTE,
        environ_base=REMOTE_ENV,
    )
    assert response.status_code == 200
    return client


@pytest.fixture
def client(anilist):
    return _login(anilist)


def _get_score_response(client, media_id):
    return client.get(
        "/api/anilist/score",
        query_string={"mediaId": media_id},
        headers=REMOTE,
        environ_base=REMOTE_ENV,
    )


def _get_score(client, media_id):
    response = _get_score_response(client, media_id)
    assert response.status_code == 200
    return response.get_json()


def _post_score(client, body):
    return client.post("/api/anilist/score", json=body, headers=REMOTE, environ_base=REMOTE_ENV)


def _saved_entry(score):
    return {
        "id": 5,
        "status": "COMPLETED",
        "progress": 12,
        "score": score,
        "media": {"id": 10, "episodes": 12},
    }


def _use_format(anilist, fmt):
    anilist.score_format = fmt
    sessions.update_browser("b1", score_format=fmt)


@pytest.mark.parametrize("fmt", SCORE_FORMATS)
def test_validate_score_accepts_zero_up_to_the_upper_bound(fmt):
    upper, beyond = UPPER_BOUNDS[fmt]

    assert validate_score(0, fmt) == 0
    assert validate_score(upper, fmt) == upper
    with pytest.raises(ValueError):
        validate_score(beyond, fmt)
    with pytest.raises(ValueError):
        validate_score(-1, fmt)


@pytest.mark.parametrize("fmt", SCORE_FORMATS)
@pytest.mark.parametrize("score", ["8", True, float("nan"), None])
def test_validate_score_rejects_non_numbers(fmt, score):
    with pytest.raises(ValueError):
        validate_score(score, fmt)


def test_validate_score_allows_one_decimal_on_the_decimal_format_only():
    assert validate_score(7.5, "POINT_10_DECIMAL") == 7.5
    assert validate_score(7.3, "POINT_10_DECIMAL") == pytest.approx(7.3)
    with pytest.raises(ValueError):
        validate_score(7.25, "POINT_10_DECIMAL")
    for fmt in ("POINT_10", "POINT_100"):
        with pytest.raises(ValueError):
            validate_score(7.5, fmt)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("point-10", "POINT_10"),
        ("POINT_10_DECIMAL", "POINT_10_DECIMAL"),
        ("point_3", "POINT_3"),
        (None, "POINT_100"),
        ("", "POINT_100"),
        ("BOGUS", "POINT_100"),
    ],
)
def test_normalize_format(raw, expected):
    assert normalize_format(raw) == expected


def test_get_answers_the_native_score_in_the_refreshed_format(client, anilist):
    anilist.score_format = "POINT_100"
    anilist.media_list = {
        "MediaList": {"id": 5, "status": "COMPLETED", "progress": 12, "score": 85}
    }

    body = _get_score(client, 10)

    assert body == {"ok": True, "mediaId": 10, "scoreFormat": "POINT_100", "score": 85}
    assert sessions.get_browser("b1")["score_format"] == "POINT_100"

    anilist.media_list = {"MediaList": None}

    assert _get_score(client, 10)["score"] == 0

    anilist.media_list = {"MediaList": {"id": 5, "status": "CURRENT", "score": None}}

    assert _get_score(client, 10)["score"] == 0


def test_score_format_falls_back_to_the_session_when_anilist_is_unreachable(client, anilist):
    _use_format(anilist, "POINT_5")
    anilist.viewer_reachable = False
    anilist.media_list = {"MediaList": {"id": 5, "status": "CURRENT", "score": 4}}
    anilist.saved = _saved_entry(3)

    assert _get_score(client, 10)["scoreFormat"] == "POINT_5"
    response = _post_score(client, {"mediaId": 10, "score": 3, "scoreFormat": "POINT_5"})
    assert response.status_code == 200
    assert anilist.sent == [{"mediaId": 10, "score": 3}]


@pytest.mark.parametrize(
    "query",
    [
        anilist_sync.MEDIA_LIST_QUERY,
        anilist_sync.SAVE_PROGRESS,
        anilist_sync.SAVE_SCORE,
        user_lists.MEDIA_LIST_COLLECTION,
        catalog.MEDIA_LIST_COLLECTION,
    ],
)
def test_every_query_asks_for_the_score_in_a_format(query):
    assert re.findall(r"^\s*score\b.*$", query, re.MULTILINE) == [
        next(line for line in query.splitlines() if "score(format: $scoreFormat)" in line)
    ]


def test_scores_are_asked_for_in_the_refreshed_format(client, anilist):
    anilist.score_format = "POINT_10_DECIMAL"
    anilist.media_list = {"MediaList": {"id": 5, "status": "CURRENT", "score": 7}}
    anilist.saved = _saved_entry(7.5)

    assert _get_score(client, 10)["score"] == 7
    _post_score(client, {"mediaId": 10, "score": 7.5, "scoreFormat": "POINT_10_DECIMAL"})

    assert anilist.asked_formats == ["POINT_10_DECIMAL", "POINT_10_DECIMAL"]


def test_the_score_format_is_shared_by_the_browsers_of_an_account():
    for browser, user_id in (("b1", 1), ("b2", 1), ("b3", 2)):
        entry = {"access_token": browser, "user_id": user_id, "score_format": "POINT_10"}
        sessions.set_browser(browser, entry)

    sessions.set_score_format(1, "POINT_5")

    assert sessions.get_browser("b2")["score_format"] == "POINT_5"
    assert [sessions.score_format_of(user) for user in (1, 2, 3)] == [
        "POINT_5",
        "POINT_10",
        "POINT_100",
    ]


def test_a_rejected_token_answers_login_expired(client, anilist):
    anilist.token_rejected = True

    response = _get_score_response(client, 10)
    assert response.status_code == 401
    assert response.get_json() == {"ok": False, "error": "login_expired"}

    anilist.token_rejected = False
    client = _login(anilist)
    anilist.token_rejected = True
    response = _post_score(client, {"mediaId": 10, "score": 8, "scoreFormat": "POINT_10"})
    assert response.status_code == 401
    assert response.get_json() == {"ok": False, "error": "login_expired"}
    assert anilist.sent == []


def test_get_refuses_a_bad_media_id_and_answers_list_failures(client, anilist):
    response = client.get(
        "/api/anilist/score",
        query_string={"mediaId": "x"},
        headers=REMOTE,
        environ_base=REMOTE_ENV,
    )

    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": "bad_mediaId"}

    anilist.media_list = None
    response = client.get(
        "/api/anilist/score",
        query_string={"mediaId": 10},
        headers=REMOTE,
        environ_base=REMOTE_ENV,
    )

    assert response.status_code == 502
    assert response.get_json() == {"ok": False, "error": "list_unavailable"}


def test_post_sends_the_native_decimal_score_and_zero_to_remove_it(client, anilist):
    _use_format(anilist, "POINT_10_DECIMAL")
    anilist.saved = _saved_entry(7.5)

    response = _post_score(client, {"mediaId": 10, "score": 7.5, "scoreFormat": "POINT_10_DECIMAL"})

    assert response.status_code == 200
    assert response.get_json() == {
        "ok": True,
        "mediaId": 10,
        "score": 7.5,
        "scoreFormat": "POINT_10_DECIMAL",
        "status": "COMPLETED",
    }
    assert anilist.sent == [{"mediaId": 10, "score": 7.5}]

    anilist.saved = _saved_entry(0)
    response = _post_score(client, {"mediaId": 10, "score": 0, "scoreFormat": "POINT_10_DECIMAL"})

    assert response.status_code == 200
    assert response.get_json()["score"] == 0
    assert anilist.sent[-1] == {"mediaId": 10, "score": 0}


def test_post_refuses_a_format_changed_on_anilist(client, anilist):
    anilist.score_format = "POINT_10_DECIMAL"

    response = _post_score(client, {"mediaId": 10, "score": 8, "scoreFormat": "POINT_10"})

    assert response.status_code == 409
    assert response.get_json() == {
        "ok": False,
        "error": "score_format_changed",
        "scoreFormat": "POINT_10_DECIMAL",
    }
    assert anilist.sent == []


def test_post_refuses_an_invalid_score(client, anilist):
    out_of_range = _post_score(client, {"mediaId": 10, "score": 11, "scoreFormat": "POINT_10"})
    missing = _post_score(client, {"mediaId": 10, "scoreFormat": "POINT_10"})

    assert out_of_range.status_code == 400
    assert out_of_range.get_json() == {"ok": False, "error": "bad_score"}
    assert missing.status_code == 400
    assert missing.get_json() == {"ok": False, "error": "bad_score"}
    assert anilist.sent == []


def test_post_refuses_a_missing_or_unknown_format(client, anilist):
    # On a POINT_100 account, where both would otherwise fall back to the account's format
    _use_format(anilist, "POINT_100")

    missing = _post_score(client, {"mediaId": 10, "score": 8})
    unknown = _post_score(client, {"mediaId": 10, "score": 8, "scoreFormat": "BOGUS"})

    for response in (missing, unknown):
        assert response.status_code == 400
        assert response.get_json() == {"ok": False, "error": "bad_scoreFormat"}
    assert anilist.sent == []

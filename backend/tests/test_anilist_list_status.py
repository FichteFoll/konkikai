"""Tests of the list status route and the write paths on the shared list collection."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
import rezero_media

from konkikai.anilist import relations as anime_relations
from konkikai.anilist import sync as anilist_sync
from konkikai.anilist import user_lists
from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY

REMOTE = {"X-Client-Id": "b1", "X-Tab-Id": "t1", "X-Client-Device": "Pixel 8 - Chrome"}
REMOTE_ENV = {ENV_KEY: "lan"}
USER_ID = 1


def _entry(media_id, progress, status, episodes, score=0):
    return {
        "mediaId": media_id,
        "status": status,
        "progress": progress,
        "score": score,
        "media": {"id": media_id, "episodes": episodes},
    }


def _collection(*entries):
    return {"MediaListCollection": {"lists": [{"entries": list(entries)}]}}


@pytest.fixture
def anilist(monkeypatch):
    """Stub AniList: the collection (counting fetches), MediaList and the score mutation."""
    state = SimpleNamespace(
        collection=_collection(
            _entry(10, 3, "CURRENT", 12, score=8), _entry(11, 0, "PLANNING", None)
        ),
        collection_calls=0,
        media_list=None,
        saved=None,
    )

    def graphql(query, variables=None, token=None):
        if "MediaListCollection" in query:
            state.collection_calls += 1
            return state.collection
        if query is anilist_sync.MEDIA_LIST_QUERY:
            return state.media_list
        if query is anilist_sync.SAVE_SCORE:
            return {"SaveMediaListEntry": state.saved}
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
    monkeypatch.setattr(anilist_sync, "_cover_for_media_id", lambda mid, entry=None: None)
    monkeypatch.setattr(anilist_sync.anime_relations, "ensure_loaded", lambda force=False: None)
    return state


@pytest.fixture
def client(anilist):
    client = server.app.test_client()
    response = client.post(
        "/api/anilist/auth/login",
        json={"accessToken": "secret-token"},
        headers=REMOTE,
        environ_base=REMOTE_ENV,
    )
    assert response.status_code == 200
    return client


def _post(client, path, body):
    response = client.post(path, json=body, headers=REMOTE, environ_base=REMOTE_ENV)
    assert response.status_code == 200
    return response.get_json()


def _list_status(client, ids, **extra):
    return _post(client, "/api/anilist/list_status", {"mediaIds": ids, **extra})


def _cached_rows():
    return user_lists._lists[USER_ID][1]


def test_list_status_answers_every_id_from_one_collection_fetch(client, anilist):
    body = _list_status(client, [10, 11, 12])

    assert body["retryAfter"] is None
    assert body["scoreFormat"] == "POINT_10"
    assert body["results"] == {
        "10": {
            "inList": True,
            "progress": 3,
            "status": "CURRENT",
            "score": 8,
            "episodes": 12,
            "coverImage": None,
        },
        "11": {
            "inList": True,
            "progress": 0,
            "status": "PLANNING",
            "score": 0,
            "episodes": None,
            "coverImage": None,
        },
        "12": {
            "inList": False,
            "progress": None,
            "status": None,
            "score": None,
            "episodes": None,
            "coverImage": None,
        },
    }
    assert anilist.collection_calls == 1

    body = _list_status(client, [13, 14])

    assert set(body["results"]) == {"13", "14"}
    assert anilist.collection_calls == 1


def test_list_status_answers_the_ids_as_given(client, anilist, monkeypatch):
    monkeypatch.setattr(
        anime_relations, "_rules", anime_relations._parse_rules(rezero_media.RELATIONS)
    )
    monkeypatch.setattr(anime_relations, "_loaded_at", time.time())
    anilist.collection = _collection(
        _entry(108632, 13, "COMPLETED", 13), _entry(119661, 2, "CURRENT", 12)
    )

    body = _list_status(client, [108632], items=[{"mediaId": 108632, "episode": 17}])

    assert body["results"] == {
        "108632": {
            "inList": True,
            "progress": 13,
            "status": "COMPLETED",
            "score": 0,
            "episodes": 13,
            "coverImage": None,
        },
    }
    assert "redirects" not in body


def test_list_status_answers_large_playlists(client, anilist):
    ids = list(range(100, 180))

    body = _list_status(client, ids)

    assert set(body["results"]) == {str(mid) for mid in ids}
    assert anilist.collection_calls == 1


def test_failed_collection_leaves_ids_out_and_asks_to_retry(client, anilist):
    anilist.collection = None

    body = _list_status(client, [10, 11])

    assert body["results"] == {}
    assert body["retryAfter"] >= 5


def test_bypass_cache_refetches_only_an_older_collection(client, anilist):
    _list_status(client, [10])
    _list_status(client, [10], bypassCache=True)

    assert anilist.collection_calls == 1

    fetched_at, rows = user_lists._lists[USER_ID]
    user_lists._lists[USER_ID] = (fetched_at - user_lists.FRESH_MAX_AGE_S - 1, rows)
    _list_status(client, [10], bypassCache=True)

    assert anilist.collection_calls == 2


def test_score_and_per_show_fetch_patch_the_cached_rows(client, anilist):
    _list_status(client, [10])
    rev = user_lists.revision()
    anilist.saved = {
        "id": 5,
        "status": "CURRENT",
        "progress": 4,
        "score": 7,
        "media": {"id": 10, "episodes": 12},
    }

    _post(client, "/api/anilist/score", {"mediaId": 10, "score": 7, "scoreFormat": "POINT_10"})

    assert _cached_rows()[10]["progress"] == 4
    assert _cached_rows()[10]["score"] == 7
    assert user_lists.revision() > rev

    anilist.media_list = {"MediaList": None}
    anilist_sync.get_user_media_list(USER_ID, 10, "secret-token", bypass_cache=True)

    assert 10 not in _cached_rows()


def test_failed_flush_keeps_the_cached_rows(client, anilist):
    _list_status(client, [10])
    before = dict(_cached_rows())
    rev = user_lists.revision()
    anilist.collection = None

    _post(client, "/api/anilist/cache/flush", {})

    assert _cached_rows() == before
    assert user_lists.revision() == rev

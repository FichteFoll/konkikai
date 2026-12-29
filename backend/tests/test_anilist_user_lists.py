"""Shared per-user AniList list collection (``anilist.user_lists``)."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from typing import Any, Self

import pytest

from konkikai.anilist import user_lists

UID = 7
TOKEN = "tok"
WAIT_S = 5.0


def _entry(
    media_id: int, progress: int, status: str = "CURRENT", score: float = 0
) -> dict[str, Any]:
    return {
        "mediaId": media_id,
        "status": status,
        "progress": progress,
        "score": score,
        "media": {"id": media_id, "episodes": 12, "coverImage": {"medium": f"m{media_id}"}},
    }


def _collection(*entries: dict[str, Any]) -> dict[str, Any]:
    return {"MediaListCollection": {"lists": [{"entries": list(entries)}]}}


def _row(media_id: int, progress: int, status: str = "CURRENT", score: float = 0) -> dict[str, Any]:
    return {
        "status": status,
        "progress": progress,
        "score": score,
        "media": {"id": media_id, "episodes": 12, "coverImage": {"medium": f"m{media_id}"}},
    }


class Graphql:
    """Stub ``graphql_fn`` answering ``reply``, optionally blocking until released."""

    def __init__(self, reply: Any = None) -> None:
        self.reply = reply
        self.calls: list[tuple[str, dict[str, Any], str]] = []
        self.block = False
        self.entered = threading.Event()
        self.release = threading.Event()

    def __call__(self, query: str, variables: dict[str, Any], token: str) -> Any:
        self.calls.append((query, variables, token))
        if self.block:
            self.entered.set()
            assert self.release.wait(WAIT_S)
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply


class WaiterCountingLock:
    """A per-user lock that tells how many threads are about to wait for it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._meta = threading.Lock()
        self.waiters = 0

    def __enter__(self) -> Self:
        with self._meta:
            self.waiters += 1
        self._lock.acquire()
        with self._meta:
            self.waiters -= 1
        return self

    def __exit__(self, *exc: object) -> None:
        self._lock.release()

    def locked(self) -> bool:
        return self._lock.locked()


class Hub:
    def __init__(self) -> None:
        self.notified: list[str] = []

    def notify(self, *topics: str) -> None:
        assert not user_lists._lock.locked(), "notified while holding _lock"
        self.notified.extend(topics)


@pytest.fixture(autouse=True)
def hub(monkeypatch):
    fake = Hub()
    monkeypatch.setattr(user_lists.events, "get_hub", lambda: fake)
    return fake


@pytest.fixture
def clock(monkeypatch):
    fake = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(user_lists, "time", SimpleNamespace(monotonic=lambda: fake.now))
    return fake


def _wait_until(predicate) -> None:
    deadline = time.monotonic() + WAIT_S
    while not predicate():
        assert time.monotonic() < deadline, "condition not reached"
        time.sleep(0.001)


def _start_blocked_fetch(gql: Graphql, results: list[Any]) -> threading.Thread:
    gql.block = True
    owner = threading.Thread(target=lambda: results.append(user_lists.rows(UID, TOKEN, gql)))
    owner.start()
    assert gql.entered.wait(WAIT_S)
    return owner


def test_rows_fetch_once_within_max_age(clock):
    gql = Graphql(_collection(_entry(1, 3), _entry(2, 0, "PLANNING")))

    first = user_lists.rows(UID, TOKEN, gql)
    clock.now += user_lists.MAX_AGE_S - 1
    second = user_lists.rows(UID, TOKEN, gql)

    assert first == second == {1: _row(1, 3), 2: _row(2, 0, "PLANNING")}
    assert len(gql.calls) == 1
    query, variables, token = gql.calls[0]
    assert query is user_lists.MEDIA_LIST_COLLECTION
    assert variables == {"userId": UID, "scoreFormat": "POINT_100"}
    assert token == TOKEN

    clock.now += 2
    user_lists.rows(UID, TOKEN, gql)
    assert len(gql.calls) == 2


def test_rows_honors_a_shorter_max_age(clock):
    gql = Graphql(_collection(_entry(1, 3)))
    user_lists.rows(UID, TOKEN, gql)
    clock.now += user_lists.FRESH_MAX_AGE_S + 1

    user_lists.rows(UID, TOKEN, gql, max_age=user_lists.FRESH_MAX_AGE_S)

    assert len(gql.calls) == 2


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (_collection(_entry(1, 3)), {1: _row(1, 3)}),
        (None, None),
    ],
    ids=["success", "failure"],
)
def test_concurrent_rows_share_one_fetch(reply, expected):
    lock = WaiterCountingLock()
    user_lists._user_locks[UID] = lock
    gql = Graphql(reply)
    results: list[Any] = []
    owner = _start_blocked_fetch(gql, results)

    waiter = threading.Thread(target=lambda: results.append(user_lists.rows(UID, TOKEN, gql)))
    waiter.start()
    _wait_until(lambda: lock.waiters == 1)
    assert lock.locked()
    gql.release.set()
    owner.join(WAIT_S)
    waiter.join(WAIT_S)

    assert len(gql.calls) == 1
    assert results == [expected, expected]


def test_failed_fetch_is_not_retried_within_failure_window(clock):
    gql = Graphql(None)

    assert user_lists.rows(UID, TOKEN, gql) is None
    clock.now += user_lists.FAILURE_RETRY_S - 1
    assert user_lists.rows(UID, TOKEN, gql) is None
    assert len(gql.calls) == 1

    clock.now += 2
    gql.reply = _collection(_entry(1, 3))
    assert user_lists.rows(UID, TOKEN, gql) == {1: _row(1, 3)}
    assert len(gql.calls) == 2


def test_failed_fetch_serves_and_keeps_stale_rows(clock):
    gql = Graphql(_collection(_entry(1, 3)))
    user_lists.rows(UID, TOKEN, gql)
    clock.now += user_lists.MAX_AGE_S + 1
    gql.reply = None

    assert user_lists.rows(UID, TOKEN, gql) == {1: _row(1, 3)}
    assert len(gql.calls) == 2
    assert user_lists._lists[UID][1] == {1: _row(1, 3)}


@pytest.mark.parametrize(
    "reply",
    [None, {"MediaList": None}, {"MediaListCollection": None}, "garbage"],
    ids=["none", "media-list", "null-collection", "not-a-dict"],
)
def test_reply_without_collection_is_a_failure(reply):
    gql = Graphql(reply)

    assert user_lists.rows(UID, TOKEN, gql) is None
    assert UID not in user_lists._lists
    assert user_lists.revision() == 0


def test_empty_collection_is_a_successful_empty_list():
    gql = Graphql({"MediaListCollection": {"lists": []}})

    assert user_lists.rows(UID, TOKEN, gql) == {}
    assert user_lists.refresh(UID, TOKEN, gql) is True


def test_collection_entries_are_normalized_and_keyed_by_media_id():
    odd = {"status": "PAUSED", "progress": None, "score": None, "media": {"id": 9}}
    no_media = {"mediaId": 4, "status": "COMPLETED", "progress": 12, "score": 7.5, "media": "x"}
    gql = Graphql(
        {
            "MediaListCollection": {
                "lists": [
                    {"entries": [odd, no_media, "junk", {"status": "CURRENT"}]},
                    "junk",
                    {"entries": None},
                ]
            }
        }
    )

    assert user_lists.rows(UID, TOKEN, gql) == {
        9: {"status": "PAUSED", "progress": 0, "score": 0, "media": {"id": 9}},
        4: {"status": "COMPLETED", "progress": 12, "score": 7.5, "media": None},
    }


def test_patch_updates_and_removes_cached_rows(hub):
    gql = Graphql(_collection(_entry(1, 3), _entry(2, 0)))
    user_lists.rows(UID, TOKEN, gql)
    fetched_at = user_lists._lists[UID][0]
    rev = user_lists.revision()

    user_lists.patch(UID, 1, _entry(1, 4))
    assert user_lists.revision() == rev + 1
    user_lists.patch(UID, 3, _entry(3, 1))
    user_lists.patch(UID, 2, None)

    assert user_lists._lists[UID] == (fetched_at, {1: _row(1, 4), 3: _row(3, 1)})
    assert user_lists.revision() == rev + 3
    assert hub.notified == ["anilist"] * 4


def test_patch_without_cached_rows_does_nothing(hub):
    user_lists.patch(UID, 1, _entry(1, 4))

    assert UID not in user_lists._lists
    assert user_lists.revision() == 0
    assert hub.notified == []


def test_revision_ignores_identical_patches_and_refetches(clock, hub):
    gql = Graphql(_collection(_entry(1, 3)))
    user_lists.rows(UID, TOKEN, gql)
    rev = user_lists.revision()
    notified = len(hub.notified)

    user_lists.patch(UID, 1, _entry(1, 3))
    clock.now += user_lists.MAX_AGE_S + 1
    user_lists.rows(UID, TOKEN, gql)

    assert len(gql.calls) == 2
    assert user_lists.revision() == rev
    assert len(hub.notified) == notified


def test_a_changed_score_advances_the_revision(hub):
    gql = Graphql(_collection(_entry(1, 3)))
    user_lists.rows(UID, TOKEN, gql)
    rev = user_lists.revision()

    user_lists.patch(UID, 1, _entry(1, 3, score=80))

    assert user_lists._lists[UID][1] == {1: _row(1, 3, score=80)}
    assert user_lists.revision() == rev + 1


def test_seed_stores_normalized_rows():
    user_lists.seed(UID, {1: {"status": "CURRENT", "progress": 2, "media": {"id": 1}}})

    assert user_lists.rows(UID, TOKEN, Graphql()) == {
        1: {"status": "CURRENT", "progress": 2, "score": 0, "media": {"id": 1}}
    }
    assert user_lists.revision() == 1


def test_patch_during_fetch_survives_the_fetch():
    gql = Graphql(_collection(_entry(1, 3), _entry(2, 5)))
    user_lists.seed(UID, {1: _row(1, 3), 2: _row(2, 5)})
    user_lists._lists[UID] = (-1e9, user_lists._lists[UID][1])
    results: list[Any] = []
    owner = _start_blocked_fetch(gql, results)

    user_lists.patch(UID, 1, _entry(1, 4))
    user_lists.patch(UID, 2, None)
    gql.release.set()
    owner.join(WAIT_S)

    assert results == [{1: _row(1, 4)}]
    assert user_lists.rows(UID, TOKEN, gql) == {1: _row(1, 4)}
    assert UID not in user_lists._pending
    assert UID not in user_lists._fetching


def test_graphql_exception_propagates_and_clears_fetch_state():
    class TokenRejected(Exception):
        pass

    gql = Graphql(TokenRejected("revoked"))

    with pytest.raises(TokenRejected):
        user_lists.rows(UID, TOKEN, gql)
    assert UID not in user_lists._fetching
    assert UID not in user_lists._pending
    assert UID in user_lists._last_attempt
    assert not user_lists._user_locks[UID].locked()


def test_rows_accepts_a_fetch_finished_after_its_cache_check(clock, monkeypatch):
    gql = Graphql(_collection(_entry(1, 3)))
    user_lists.seed(UID, {1: _row(1, 2)})
    clock.now += user_lists.MAX_AGE_S + 1
    original_refresh = user_lists.refresh

    def refresh_after_concurrent_fetch(*args, **kwargs):
        clock.now += 1
        original_refresh(UID, TOKEN, gql)
        clock.now += 1
        return original_refresh(*args, **kwargs)

    monkeypatch.setattr(user_lists, "refresh", refresh_after_concurrent_fetch)

    assert user_lists.rows(UID, TOKEN, gql) == {1: _row(1, 3)}
    assert len(gql.calls) == 1

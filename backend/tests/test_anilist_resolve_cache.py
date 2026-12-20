import sys
import threading
import time

import pytest
import rezero_media

from konkikai.anilist import catalog as anilist_catalog
from konkikai.anilist import relations as anime_relations
from konkikai.anilist import resolve as anilist_resolve
from konkikai.anilist import sync as anilist_sync


def _restart():
    """Forget everything held in memory, as a backend restart would."""
    anilist_resolve._cache.clear()
    anilist_catalog._loaded = False
    anilist_catalog._catalog = {}
    anilist_catalog._title_map = {}
    anilist_catalog._misses = {}


@pytest.fixture
def searches(monkeypatch):
    """Empty catalog; AniList answers every search with `answer` and logs the query."""
    monkeypatch.setattr(anilist_resolve, "_cache", {})
    for name in ("_loaded", "_catalog", "_title_map", "_misses"):
        monkeypatch.setattr(anilist_catalog, name, getattr(anilist_catalog, name))
    _restart()
    log: list[str] = []
    state = {"answer": []}

    def search(q):
        log.append(q)
        return state["answer"]

    monkeypatch.setattr(anilist_resolve, "_graphql_search", search)
    return log, state


def test_miss_survives_a_restart(searches):
    log, _ = searches
    first = anilist_resolve._resolve("Nothing Like It")
    assert first["mode"] == "search"
    asked = len(log)

    _restart()

    assert anilist_resolve._resolve("Nothing Like It") == first
    assert len(log) == asked


def test_miss_expires_after_a_day(searches):
    log, _ = searches
    anilist_resolve._resolve("Nothing Like It")
    for miss in anilist_catalog._misses.values():
        miss["at"] -= anilist_catalog._MISS_TTL + 1
    anilist_resolve._cache.clear()
    asked = len(log)

    anilist_resolve._resolve("Nothing Like It")

    assert len(log) > asked


def test_match_survives_a_restart_with_its_cover(searches):
    log, state = searches
    state["answer"] = [
        {
            "id": 5,
            "siteUrl": "https://anilist.co/anime/5",
            "coverImage": {"large": "https://img/5.jpg"},
            "title": {"romaji": "Some Show"},
        }
    ]
    assert anilist_resolve._resolve("Some Show")["id"] == 5
    asked = len(log)

    _restart()
    again = anilist_resolve._resolve("Some Show")

    assert (again["id"], again["coverImage"]) == (5, "https://img/5.jpg")
    assert len(log) == asked


def test_forget_misses_asks_anilist_again(searches):
    log, _ = searches
    anilist_resolve._resolve("Nothing Like It")
    asked = len(log)

    assert anilist_resolve.forget_misses() == 1
    _restart()
    anilist_resolve._resolve("Nothing Like It")

    assert len(log) > asked


@pytest.fixture
def batches(searches, monkeypatch):
    """Batch searches answer from `answers` (query → media list or None), logging each batch."""
    log: list[list[str]] = []
    answers: dict[str, list | None] = {}

    def search_batch(queries, **kwargs):
        log.append(list(queries))
        return {q: answers.get(q, []) for q in queries}

    monkeypatch.setattr(anilist_resolve, "_graphql_search_batch", search_batch)
    return log, answers


NUWU = {"id": 9, "siteUrl": "https://anilist.co/anime/9", "title": {"romaji": "Nuwu"}}


def test_batch_tries_further_variants_before_a_miss(batches):
    log, answers = batches
    answers["Nüwu"] = [NUWU]

    results = anilist_resolve.resolve_many(["Nüwu", "Nothing"])

    assert results["Nüwu"]["id"] == 9
    assert results["Nothing"]["mode"] == "search"
    assert log == [["Nuwu", "nothing"], ["nuwu", "Nothing"], ["Nüwu"]]


def test_batch_defers_titles_anilist_could_not_answer(batches):
    _log, answers = batches
    answers["Nuwu"] = None

    first = anilist_resolve.resolve_many(["Nüwu"])["Nüwu"]
    answers["Nuwu"] = [NUWU]
    second = anilist_resolve.resolve_many(["Nüwu"])["Nüwu"]

    assert first["mode"] == "unavailable"
    assert second["id"] == 9


def test_batch_defers_what_the_rate_limit_leaves_unasked(searches, monkeypatch):
    waits = []

    def wait_turn(max_wait=None):
        waits.append(max_wait)
        return False

    monkeypatch.setattr(anilist_resolve, "_wait_turn", wait_turn)
    monkeypatch.setattr(anilist_resolve, "next_turn_in", lambda: 3.0)
    monkeypatch.setattr(anilist_resolve, "RESOLVE_MANY_BUDGET_S", 0.0)

    results = anilist_resolve.resolve_many([f"Title {i}" for i in range(6)])

    assert len(results) == 6
    assert all(r["mode"] == "unavailable" for r in results.values())
    assert all(r["rateLimitedFor"] == 3.0 for r in results.values())
    assert waits == [0.0]
    assert anilist_resolve._cache == {}


FRIEREN = "[Kumo] Frieren - 05 (1080p).mkv"
REZERO_S2 = "[Kumo] Re Zero kara Hajimeru Isekai Seikatsu S2 - 17 (1080p).mkv"
YOUTUBE = "https://www.youtube.com/watch?v=abc"
TOO_LONG = "a" * 1001 + " - 01.mkv"


@pytest.fixture
def batch_matches(monkeypatch):
    """`resolve_many` answers by query and logs it; Re:Zero relation rules are loaded."""
    asked: list[str] = []

    def resolve_many(queries):
        asked.extend(queries)
        out = {}
        for q in queries:
            if q == "Later":
                out[q] = {
                    "id": None,
                    "mode": "unavailable",
                    "rateLimited": False,
                    "rateLimitedFor": 4.2,
                }
            elif q == "Re Zero kara Hajimeru Isekai Seikatsu S2":
                out[q] = {
                    "id": 108632,
                    "mode": "exact",
                    "title": q,
                    "coverImage": "https://img/108632.jpg",
                }
            else:
                out[q] = {
                    "id": 1,
                    "mode": "catalog_map",
                    "title": q,
                    "coverImage": "https://img/1.jpg",
                }
        return out

    monkeypatch.setattr(anilist_resolve, "resolve_many", resolve_many)
    monkeypatch.setattr(
        anilist_sync, "_cover_for_media_id", lambda mid, entry=None: f"https://img/{mid}.jpg"
    )
    monkeypatch.setattr(
        anime_relations, "_rules", anime_relations._parse_rules(rezero_media.RELATIONS)
    )
    monkeypatch.setattr(anime_relations, "_loaded_at", time.time())
    return asked


def _match_batch(body):
    from konkikai.web import server

    return server.app.test_client().post("/api/anilist/match_batch", json=body)


def test_match_batch_answers_every_source_with_its_episode_and_target(batch_matches):
    shows = [f"Show {i} - 01.mkv" for i in range(60)]
    sources = [*shows, FRIEREN, REZERO_S2, YOUTUBE, TOO_LONG, "Later - 01.mkv", "", 5]

    body = _match_batch({"sources": sources}).get_json()

    results = body["results"]
    assert set(results) == set(shows) | {FRIEREN, REZERO_S2, YOUTUBE, TOO_LONG, "Later - 01.mkv"}
    assert (results[FRIEREN]["id"], results[FRIEREN]["episode"]) == (1, 5)
    assert results[FRIEREN]["target"] == {
        "mediaId": 1,
        "episode": 5,
        "coverImage": "https://img/1.jpg",
    }
    assert (results[REZERO_S2]["id"], results[REZERO_S2]["episode"]) == (108632, 17)
    assert results[REZERO_S2]["target"] == {
        "mediaId": 119661,
        "episode": 4,
        "coverImage": "https://img/119661.jpg",
    }
    for unmatchable in (YOUTUBE, TOO_LONG):
        assert results[unmatchable]["matched"] is False
        assert results[unmatchable]["mode"] == "unmatched"
        assert results[unmatchable]["target"] is None
    assert results[YOUTUBE]["episode"] is None
    assert results["Later - 01.mkv"]["rateLimited"] is True
    assert results["Later - 01.mkv"]["target"] is None
    assert body["retryAfter"] == 4.2
    assert not any(q.startswith("a" * 10) or "youtube" in q for q in batch_matches)


def test_match_batch_without_deferred_sources_has_no_retry(batch_matches):
    body = _match_batch({"sources": ["A - 01.mkv"]}).get_json()

    assert body["retryAfter"] is None


@pytest.mark.parametrize("body", [{}, {"sources": "A - 01.mkv"}, {"titles": ["A"]}])
def test_match_batch_requires_a_list_of_sources(batch_matches, body):
    response = _match_batch(body)

    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": "sources must be a list"}


def test_match_batch_refuses_too_many_sources(batch_matches, monkeypatch):
    monkeypatch.setattr(anilist_sync, "MATCH_BATCH_MAX", 2)

    assert _match_batch({"sources": ["A - 01.mkv", "A - 01.mkv", "B - 01.mkv"]}).status_code == 200
    response = _match_batch({"sources": ["A - 01.mkv", "B - 01.mkv", "C - 01.mkv"]})

    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": "at most 2 sources"}


@pytest.fixture
def blocking_batches(searches, monkeypatch):
    """The first batch search blocks until `release` is set; every batch answers Nuwu."""
    log: list[list[str]] = []
    entered = threading.Event()
    release = threading.Event()

    def search_batch(queries, **kwargs):
        log.append(list(queries))
        if len(log) == 1:
            entered.set()
            release.wait(timeout=5)
        return {q: [NUWU] for q in queries}

    monkeypatch.setattr(anilist_resolve, "_graphql_search_batch", search_batch)
    yield log, entered, release
    release.set()


def _resolve_in_thread(titles: list[str]) -> tuple[threading.Thread, dict]:
    out: dict = {}
    thread = threading.Thread(target=lambda: out.update(anilist_resolve.resolve_many(titles)))
    thread.start()
    return thread, out


def _waits_in_resolve_many(thread: threading.Thread) -> bool:
    frame = sys._current_frames().get(thread.ident)
    while frame is not None:
        caller = frame.f_back
        if (
            frame.f_code.co_name == "wait"
            and frame.f_globals.get("__name__") == "threading"
            and caller is not None
            and caller.f_code.co_name == "resolve_many"
        ):
            return True
        frame = caller
    return False


def _await_waiting(thread: threading.Thread, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not _waits_in_resolve_many(thread):
        assert time.monotonic() < deadline, "second lookup never waited for the first"
        time.sleep(0.001)


def test_concurrent_batches_ask_anilist_once_per_title(blocking_batches):
    log, entered, release = blocking_batches
    owner, owner_out = _resolve_in_thread(["Nüwu"])
    assert entered.wait(timeout=5)

    waiter, waiter_out = _resolve_in_thread(["Nüwu"])
    _await_waiting(waiter)
    release.set()
    owner.join(timeout=5)
    waiter.join(timeout=5)

    assert log == [["Nuwu"]]
    assert owner_out["Nüwu"]["id"] == 9
    assert waiter_out["Nüwu"]["id"] == 9


def test_waiting_batch_defers_when_the_owner_overruns_the_budget(blocking_batches, monkeypatch):
    log, entered, release = blocking_batches
    monkeypatch.setattr(anilist_resolve, "RESOLVE_MANY_BUDGET_S", 0.05)
    owner, _ = _resolve_in_thread(["Nüwu"])
    assert entered.wait(timeout=5)

    result = anilist_resolve.resolve_many(["Nüwu"])["Nüwu"]
    release.set()
    owner.join(timeout=5)

    assert result["mode"] in {"rate_limited", "unavailable"}
    assert len(log) == 1


def test_failing_batch_releases_its_titles(searches, monkeypatch):
    def search_batch(queries, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(anilist_resolve, "_graphql_search_batch", search_batch)

    with pytest.raises(RuntimeError):
        anilist_resolve.resolve_many(["Nüwu", "Nothing"])

    assert anilist_resolve._inflight == {}


def test_failure_while_claiming_releases_earlier_claims(batches, monkeypatch):
    real_variants = anilist_resolve._query_variants

    def query_variants(title):
        if title == "Other":
            raise RuntimeError("boom")
        return real_variants(title)

    monkeypatch.setattr(anilist_resolve, "_query_variants", query_variants)

    with pytest.raises(RuntimeError):
        anilist_resolve.resolve_many(["Nüwu", "Other"])

    assert anilist_resolve._inflight == {}


def test_title_cached_while_claiming_is_not_asked_again(batches, monkeypatch):
    log, _ = batches
    cached = {"id": 9, "mode": "single"}
    lookups: list[str] = []

    def known_result(title, cache_key):
        lookups.append(title)
        return cached if len(lookups) > 1 else None

    monkeypatch.setattr(anilist_resolve, "_known_result", known_result)

    assert anilist_resolve.resolve_many(["Nüwu"]) == {"Nüwu": cached}
    assert log == []
    assert anilist_resolve._inflight == {}


MAO = {"id": 196012, "title": {"romaji": "MAO"}}
MAOU_2098 = {"id": 2098, "title": {"romaji": "Maou 2098"}}
MAOU_2099 = {"id": 163135, "title": {"romaji": "Maou 2099", "english": "DEMON LORD 2099"}}


def test_short_catalog_title_does_not_match_a_longer_one(searches):
    anilist_catalog.remember_media(MAO, save=False)

    file_name = "Maou 2099 E07 [1080p][AAC][JapDub][GerEngSub][Web-DL].mkv"

    assert anilist_catalog.try_match(file_name) is None


def test_weak_catalog_match_asks_anilist_first(searches):
    log, state = searches
    anilist_catalog.remember_media(MAOU_2098, save=False)
    state["answer"] = [MAOU_2099]

    assert anilist_catalog.is_weak_match(anilist_catalog.try_match("Maou 2099"))
    assert anilist_resolve._resolve("Maou 2099")["id"] == 163135
    assert log


def test_weak_catalog_match_answers_when_anilist_has_none(searches):
    anilist_catalog.remember_media(MAOU_2098, save=False)

    assert anilist_resolve._resolve("Maou 2099")["id"] == 2098
    _restart()
    anilist_catalog.remember_media(MAOU_2098, save=False)
    assert anilist_resolve._resolve("Maou 2099")["id"] == 2098


def test_weak_catalog_match_answers_while_rate_limited(searches, monkeypatch):
    anilist_catalog.remember_media(MAOU_2098, save=False)
    monkeypatch.setattr(anilist_resolve, "is_rate_limited", lambda: True)

    assert anilist_resolve._resolve("Maou 2099")["id"] == 2098
    assert anilist_resolve.resolve_many(["Maou 2099"])["Maou 2099"]["id"] == 2098
    assert anilist_resolve._cache == {}


def test_batch_asks_anilist_before_a_weak_catalog_match(batches):
    log, answers = batches
    anilist_catalog.remember_media(MAOU_2098, save=False)
    answers["Maou 2099"] = [MAOU_2099]

    assert anilist_resolve.resolve_many(["Maou 2099"])["Maou 2099"]["id"] == 163135
    assert log

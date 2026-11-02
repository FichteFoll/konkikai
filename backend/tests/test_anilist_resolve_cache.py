import pytest

from playerctl_web.anilist import catalog as anilist_catalog
from playerctl_web.anilist import resolve as anilist_resolve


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
    log, answers = batches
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


def test_match_batch_answers_every_title_and_says_when_to_retry(monkeypatch):
    from playerctl_web.web import server

    def resolve_many(titles):
        return {
            t: {"id": None, "mode": "unavailable", "rateLimited": False, "rateLimitedFor": 4.2}
            if t == "Later"
            else {"id": 1, "mode": "catalog_map", "title": t}
            for t in titles
        }

    monkeypatch.setattr(anilist_resolve, "resolve_many", resolve_many)
    titles = [f"Show {i}" for i in range(60)] + ["Later"]

    body = server.app.test_client().post("/api/anilist/match_batch", json={"titles": titles}).get_json()

    assert len(body["results"]) == 61
    assert body["results"]["Later"]["rateLimited"] is True
    assert body["retryAfter"] == 4.2


def test_match_batch_without_deferred_titles_has_no_retry(monkeypatch):
    from playerctl_web.web import server

    monkeypatch.setattr(
        anilist_resolve, "resolve_many", lambda titles: {t: {"id": 1, "mode": "exact"} for t in titles}
    )

    body = server.app.test_client().post("/api/anilist/match_batch", json={"titles": ["A"]}).get_json()

    assert body["retryAfter"] is None

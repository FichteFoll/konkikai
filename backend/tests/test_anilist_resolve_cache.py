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

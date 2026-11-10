import pytest

import rezero_media
from playerctl_web.anilist import catalog as anilist_catalog
from playerctl_web.anilist import resolve as anilist_resolve

REZERO = "ReZero kara Hajimeru Isekai Seikatsu"


@pytest.fixture
def searches(monkeypatch):
    """Empty catalog; AniList answers like `rezero_media.fake_search`, logging each query."""
    monkeypatch.setattr(anilist_resolve, "_cache", {})
    monkeypatch.setattr(anilist_catalog, "_loaded", False)
    monkeypatch.setattr(anilist_catalog, "_catalog", {})
    monkeypatch.setattr(anilist_catalog, "_title_map", {})
    monkeypatch.setattr(anilist_catalog, "_misses", {})
    monkeypatch.setattr(anilist_resolve, "is_rate_limited", lambda: False)
    log: list[str] = []

    def search(q):
        log.append(q)
        return rezero_media.fake_search(q)

    monkeypatch.setattr(anilist_resolve, "_graphql_search", search)
    return log


def test_query_variants_split_joined_words():
    variants = anilist_resolve._query_variants(f"{REZERO} S4")

    assert variants[:2] == [
        "ReZero kara Hajimeru Isekai Seikatsu Season 4",
        "Re Zero kara Hajimeru Isekai Seikatsu Season 4",
    ]
    assert not any("SPYx FAMILY" in v for v in anilist_resolve._query_variants("SPYxFAMILY"))


def test_resolve_joined_words_season_4(searches):
    assert anilist_resolve._resolve(f"{REZERO} S4")["id"] == 189046


def test_resolve_picks_the_requested_season(searches):
    assert anilist_resolve._resolve(f"{REZERO} S3")["id"] == 163134
    assert anilist_resolve._resolve(REZERO)["id"] == 21355


def test_resolve_season_2_prefers_part_1(searches):
    assert anilist_resolve._resolve(f"{REZERO} S2")["id"] == 108632


def test_seasonless_variant_does_not_pick_season_1(searches, monkeypatch):
    seasonless = "Re Zero kara Hajimeru Isekai Seikatsu"
    answer = [m for m in rezero_media.FRANCHISE if m["id"] != 189046]
    monkeypatch.setattr(
        anilist_resolve, "_graphql_search", lambda q: answer if q == seasonless else []
    )

    assert anilist_resolve._resolve(f"{seasonless} S4")["mode"] == "search"


def test_batch_resolves_joined_words_in_two_rounds(searches, monkeypatch):
    log: list[list[str]] = []

    def search_batch(queries, **kwargs):
        log.append(list(queries))
        return {q: rezero_media.fake_search(q) for q in queries}

    monkeypatch.setattr(anilist_resolve, "_graphql_search_batch", search_batch)
    title = f"{REZERO} S4"

    assert anilist_resolve.resolve_many([title])[title]["id"] == 189046
    assert len(log) == 2

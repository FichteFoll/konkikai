"""Per-language AniList titles kept by the catalog for display."""

from __future__ import annotations

import pytest

from playerctl_web.anilist import catalog as anilist_catalog
from playerctl_web.anilist import sync as anilist_sync

_MEDIA = {
    "id": 21355,
    "title": {
        "romaji": "Re:Zero kara Hajimeru Isekai Seikatsu",
        "english": "Re:ZERO -Starting Life in Another World-",
        "native": "Re:ゼロから始める異世界生活",
        "userPreferred": "Re:Zero kara Hajimeru Isekai Seikatsu",
    },
}


@pytest.fixture
def catalog(monkeypatch):
    monkeypatch.setattr(anilist_catalog, "_loaded", True)
    monkeypatch.setattr(anilist_catalog, "_catalog", {})
    monkeypatch.setattr(anilist_catalog, "_title_map", {})
    monkeypatch.setattr(anilist_catalog, "_misses", {})


def test_catalog_keeps_the_title_of_each_language(catalog):
    anilist_catalog.remember_media(_MEDIA, save=False)

    assert anilist_catalog.names_of(21355) == {
        "romaji": "Re:Zero kara Hajimeru Isekai Seikatsu",
        "english": "Re:ZERO -Starting Life in Another World-",
        "native": "Re:ゼロから始める異世界生活",
    }


def test_partial_media_keeps_the_known_names(catalog):
    anilist_catalog.remember_media(_MEDIA, save=False)
    anilist_catalog.remember_media(
        {"id": 21355, "title": {"userPreferred": "Re:Zero", "english": None}}, save=False
    )

    assert anilist_catalog.names_of(21355)["english"] == "Re:ZERO -Starting Life in Another World-"


def test_match_result_carries_the_names(catalog):
    anilist_catalog.remember_media(_MEDIA, save=False)

    matched = anilist_sync.match_result({"id": 21355, "mode": "single"})
    missed = anilist_sync.match_result({"id": None, "mode": "search"})

    assert matched["names"]["native"] == "Re:ゼロから始める異世界生活"
    assert missed["names"] == {}

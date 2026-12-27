import time
from types import SimpleNamespace

import pytest
from flask import Flask

from konkikai.anilist import details
from konkikai.anilist import resolve as anilist_resolve


@pytest.fixture
def anilist(monkeypatch):
    """Route client; `calls` logs (query, variables), `answers` is consumed per `_graphql` call."""
    monkeypatch.setattr(anilist_resolve, "is_rate_limited", lambda: False)
    monkeypatch.setattr(anilist_resolve, "next_turn_in", lambda: 0.0)
    monkeypatch.setattr(anilist_resolve, "rate_limited_remaining", lambda: 0.0)

    calls: list[tuple[str, dict]] = []
    answers: list = []

    def graphql(query, variables):
        calls.append((query, variables))
        return answers.pop(0) if answers else None

    monkeypatch.setattr(anilist_resolve, "_graphql", graphql)
    app = Flask(__name__)
    details.register_anilist_details(app)
    return app.test_client(), calls, answers


def _page(*media):
    return {"data": {"Page": {"pageInfo": {"hasNextPage": False}, "media": list(media)}}}


FULL_MEDIA = {
    "id": 166531,
    "siteUrl": "https://anilist.co/anime/166531/Oshi-no-Ko-2/",
    "format": "TV",
    "status": "RELEASING",
    "episodes": 13,
    "duration": 24,
    "season": "SUMMER",
    "seasonYear": 2024,
    "averageScore": 82,
    "genres": ["Drama", 7, "Supernatural"],
    "synonyms": ["OnK2"],
    "description": "First.<br><br>Second <i>line</i> &amp; more.",
    "title": {
        "romaji": "Oshi no Ko 2",
        "english": "Oshi no Ko Season 2",
        "native": None,
        "userPreferred": "Oshi no Ko 2",
    },
    "coverImage": {
        "extraLarge": "https://img/xl.jpg",
        "large": "https://img/large.jpg",
        "medium": None,
        "color": "#e4a15d",
    },
    "studios": {"nodes": [{"name": "Doga Kobo"}, {"name": None}]},
    "nextAiringEpisode": {"episode": 5, "airingAt": 4_000_000_000},
}


def test_full_media_maps_to_details_and_is_cached(anilist):
    client, calls, answers = anilist
    answers.append(_page(FULL_MEDIA))

    first = client.get("/api/anilist/media/166531")
    second = client.get("/api/anilist/media/166531")

    assert first.status_code == 200
    assert first.get_json() == {
        "ok": True,
        "media": {
            "id": 166531,
            "siteUrl": "https://anilist.co/anime/166531/Oshi-no-Ko-2/",
            "title": {
                "romaji": "Oshi no Ko 2",
                "english": "Oshi no Ko Season 2",
                "native": None,
                "userPreferred": "Oshi no Ko 2",
            },
            "keyVisual": "https://img/xl.jpg",
            "color": "#e4a15d",
            "format": "TV",
            "status": "RELEASING",
            "episodes": 13,
            "duration": 24,
            "season": "SUMMER",
            "seasonYear": 2024,
            "averageScore": 82,
            "genres": ["Drama", "Supernatural"],
            "synonyms": ["OnK2"],
            "studios": ["Doga Kobo"],
            "nextAiring": {"episode": 5, "airingAt": 4_000_000_000},
            "synopsis": "First.\n\nSecond line & more.",
        },
    }
    assert second.get_json() == first.get_json()
    assert len(calls) == 1
    assert calls[0][1] == {"id": 166531}


def test_sparse_media_falls_back_and_nulls(anilist):
    client, _, answers = anilist
    answers.append(
        _page(
            {
                "episodes": "12",
                "coverImage": {"extraLarge": None, "large": "", "medium": "https://img/m.jpg"},
                "nextAiringEpisode": {"episode": None, "airingAt": 1},
            }
        )
    )
    media = client.get("/api/anilist/media/7").get_json()["media"]
    assert media["id"] == 7
    assert media["siteUrl"] == "https://anilist.co/anime/7"
    assert media["keyVisual"] == "https://img/m.jpg"
    assert media["title"] == {
        "romaji": None,
        "english": None,
        "native": None,
        "userPreferred": None,
    }
    assert media["episodes"] is None
    assert media["nextAiring"] is None
    assert media["genres"] == []
    assert media["synonyms"] == []
    assert media["studios"] == []
    assert media["synopsis"] == ""


def test_no_answer_is_a_failure_and_not_cached(anilist):
    client, calls, answers = anilist
    first = client.get("/api/anilist/media/166531")
    assert first.status_code == 200
    body = first.get_json()
    assert body["ok"] is False
    assert body["error"] == "unavailable"
    assert body["rateLimitedFor"] == 0.0

    answers.append(_page(FULL_MEDIA))
    assert client.get("/api/anilist/media/166531").get_json()["ok"] is True
    assert len(calls) == 2


def test_empty_media_list_is_unknown_media(anilist):
    client, _, answers = anilist
    answers.append(_page())
    response = client.get("/api/anilist/media/5")
    assert response.status_code == 200
    assert response.get_json() == {"ok": False, "error": "unknown_media"}


@pytest.mark.parametrize("raw", ["abc", "0", str(2**31)])
def test_invalid_id_is_a_bad_request(anilist, raw):
    client, calls, _ = anilist
    response = client.get(f"/api/anilist/media/{raw}")
    assert response.status_code == 400
    assert response.get_json()["error"] == "bad_request"
    assert calls == []


def test_query_does_not_request_tags(anilist):
    client, calls, answers = anilist
    answers.append(_page(FULL_MEDIA))
    client.get("/api/anilist/media/166531")
    assert "tags" not in calls[0][0]
    assert "description(asHtml: false)" in calls[0][0]


def test_clean_synopsis():
    assert details.clean_synopsis("First.<br><br>Second <i>line</i> &amp; more.<br>Third") == (
        "First.\n\nSecond line & more.\nThird"
    )
    assert details.clean_synopsis("  a  <BR />\n\n\n  b \n c  ") == "a\n\nb\nc"
    assert details.clean_synopsis(None) == ""


def test_cache_ttl():
    now = 1_000_000
    assert details.cache_ttl({"nextAiring": None}, now) == 6 * 3600
    assert details.cache_ttl({"nextAiring": {"episode": 2, "airingAt": now + 600}}, now) == 600
    assert (
        details.cache_ttl({"nextAiring": {"episode": 2, "airingAt": now + 10 * 3600}}, now)
        == 6 * 3600
    )
    assert details.cache_ttl({"nextAiring": {"episode": 2, "airingAt": now - 600}}, now) == 60


def test_episode_length_is_in_seconds_and_shares_the_cache(anilist):
    client, calls, answers = anilist
    answers.append(_page(FULL_MEDIA))

    assert details.episode_length(166531) == 24 * 60
    assert details.episode_length(166531) == 24 * 60
    assert client.get("/api/anilist/media/166531").get_json()["ok"] is True
    assert len(calls) == 1


@pytest.mark.parametrize("duration", [None, 0, -1])
def test_episode_length_is_none_without_a_length_on_anilist(anilist, duration):
    _, calls, answers = anilist
    answers.append(_page({"id": 5, "duration": duration}))

    assert details.episode_length(5) is None
    assert len(calls) == 1


def test_episode_length_is_none_for_unknown_media(anilist):
    _, calls, answers = anilist
    answers.append(_page())

    assert details.episode_length(5) is None
    assert len(calls) == 1


def _length_or_unavailable(media_id: int) -> float | str | None:
    try:
        return details.episode_length(media_id)
    except details.DetailsUnavailable:
        return "unavailable"


def test_a_failed_episode_length_is_not_asked_for_again_within_a_minute(anilist, monkeypatch):
    _, calls, answers = anilist
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(
        details, "time", SimpleNamespace(monotonic=lambda: clock.now, time=time.time)
    )

    assert _length_or_unavailable(166531) == "unavailable"
    answers.append(_page(FULL_MEDIA))
    clock.now += 59.0
    assert _length_or_unavailable(166531) == "unavailable"
    assert len(calls) == 1

    # Other media are not held back by it.
    answers.insert(0, _page({"id": 5, "duration": 10}))
    assert _length_or_unavailable(5) == 600

    clock.now += 1.0
    assert _length_or_unavailable(166531) == 24 * 60


def test_details_fetched_for_the_panel_end_a_remembered_failure(anilist):
    client, _, answers = anilist
    assert _length_or_unavailable(166531) == "unavailable"

    answers.append(_page(FULL_MEDIA))
    client.get("/api/anilist/media/166531")

    assert _length_or_unavailable(166531) == 24 * 60

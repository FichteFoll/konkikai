import pytest
from flask import Flask

from konkikai.anilist import catalog as anilist_catalog
from konkikai.anilist import mapping as anilist_mapping
from konkikai.anilist import resolve as anilist_resolve


@pytest.fixture
def anilist(monkeypatch):
    """Route client; `calls` logs (query, variables), `answers` is consumed per `_graphql` call."""
    monkeypatch.setattr(anilist_mapping, "_cache", {})
    monkeypatch.setattr(anilist_catalog, "_catalog", {})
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
    anilist_mapping.register_anilist_mapping(app)
    return app.test_client(), calls, answers


def _page(*media, has_next=False):
    return {"data": {"Page": {"pageInfo": {"hasNextPage": has_next}, "media": list(media)}}}


FULL_MEDIA = {
    "id": 166531,
    "siteUrl": "https://anilist.co/anime/166531/Oshi-no-Ko-2/",
    "format": "TV",
    "episodes": 13,
    "seasonYear": 2024,
    "description": "First line.<br><br>Second <i>line</i> &amp; more.",
    "title": {
        "romaji": "Oshi no Ko 2",
        "english": "Oshi no Ko Season 2",
        "native": None,
        "userPreferred": "Oshi no Ko 2",
    },
    "coverImage": {"large": "https://img/large.jpg", "medium": "https://img/medium.jpg"},
}


def test_media_without_title_gives_null_title(anilist):
    client, _, answers = anilist
    answers.append(_page({"id": 7, "title": {"romaji": None}, "coverImage": None}))
    card = client.get("/api/anilist/search?q=nothing").get_json()["results"][0]
    assert card["title"] is None
    assert card["coverImage"] is None
    assert card["siteUrl"] == "https://anilist.co/anime/7"
    assert card["synopsis"] == ""


def test_errors_without_data_are_unavailable_and_not_cached(anilist):
    client, calls, answers = anilist
    answers.extend([{"errors": [{"message": "boom"}]}, _page(FULL_MEDIA)])
    first = client.get("/api/anilist/search?q=oshi").get_json()
    assert first["ok"] is False
    assert first["error"] == "unavailable"
    assert first["results"] == []
    second = client.get("/api/anilist/search?q=oshi").get_json()
    assert second["ok"] is True
    assert len(calls) == 2


def test_answer_without_page_is_unavailable_even_with_a_busy_bucket(anilist, monkeypatch):
    client, _, answers = anilist
    monkeypatch.setattr(anilist_resolve, "next_turn_in", lambda: 4.0)
    answers.append({"errors": [{"message": "boom"}]})
    body = client.get("/api/anilist/search?q=oshi").get_json()
    assert body["error"] == "unavailable"
    assert body["rateLimited"] is False
    assert body["rateLimitedFor"] == 0.0


def test_local_bucket_without_slot_is_rate_limited(anilist, monkeypatch):
    client, _, _ = anilist
    monkeypatch.setattr(anilist_resolve, "next_turn_in", lambda: 10.5)
    body = client.get("/api/anilist/search?q=oshi").get_json()
    assert body["ok"] is False
    assert body["error"] == "rate_limited"
    assert body["rateLimited"] is True
    assert body["rateLimitedFor"] == 10.5
    assert body["results"] == []


def test_failure_with_a_partly_drained_bucket_is_unavailable(anilist, monkeypatch):
    client, _, _ = anilist
    monkeypatch.setattr(anilist_resolve, "next_turn_in", lambda: 1.5)
    body = client.get("/api/anilist/search?q=oshi").get_json()
    assert body["error"] == "unavailable"
    assert body["rateLimited"] is False


def test_search_page_two_maps_cards(anilist):
    client, calls, answers = anilist
    long_synopsis = "word " * 200
    other = {
        **FULL_MEDIA,
        "id": 2,
        "coverImage": {"medium": "https://img/m.jpg"},
        "episodes": None,
        "description": long_synopsis,
    }
    answers.append(_page(FULL_MEDIA, other, has_next=True))
    catalog_before = dict(anilist_catalog._catalog)

    body = client.get("/api/anilist/search?q=%20oshi%20%20no%20ko&page=2").get_json()

    query, variables = calls[0]
    assert "search: $search" in query
    assert "perPage: 24" in query
    assert variables == {"search": "oshi no ko", "page": 2}
    assert body["ok"] is True
    assert body["page"] == 2
    assert body["hasNextPage"] is True
    first, second = body["results"]
    assert first == {
        "id": 166531,
        "title": "Oshi no Ko 2",
        "coverImage": "https://img/large.jpg",
        "format": "TV",
        "episodes": 13,
        "seasonYear": 2024,
        "synopsis": "First line. Second line & more.",
        "siteUrl": "https://anilist.co/anime/166531/Oshi-no-Ko-2/",
    }
    assert second["coverImage"] == "https://img/m.jpg"
    assert second["episodes"] is None
    assert second["synopsis"].endswith("word…")
    assert len(second["synopsis"]) <= 401
    assert anilist_catalog._catalog == catalog_before


def test_id_lookup_uses_id_document(anilist):
    client, calls, answers = anilist
    answers.extend([_page(FULL_MEDIA), _page()])
    found = client.get("/api/anilist/search?id=166531&page=9").get_json()
    query, variables = calls[0]
    assert "id: $id" in query
    assert "search:" not in query
    assert variables == {"id": 166531}
    assert found["page"] == 1
    assert [c["id"] for c in found["results"]] == [166531]

    empty = client.get("/api/anilist/search?id=1").get_json()
    assert empty == {"ok": True, "page": 1, "hasNextPage": False, "results": []}


def test_same_query_and_page_is_served_from_cache(anilist):
    client, calls, answers = anilist
    answers.extend([_page(FULL_MEDIA), _page(FULL_MEDIA)])
    first = client.get("/api/anilist/search?q=Oshi+no+Ko").get_json()
    again = client.get("/api/anilist/search?q=OSHI%20no%20ko").get_json()
    assert again == first
    assert len(calls) == 1
    client.get("/api/anilist/search?q=Oshi+no+Ko&page=2")
    assert len(calls) == 2


def test_unreachable_and_rate_limited(anilist, monkeypatch):
    client, calls, _ = anilist
    body = client.get("/api/anilist/search?q=oshi").get_json()
    assert body["ok"] is False
    assert body["error"] == "unavailable"
    assert body["rateLimited"] is False

    monkeypatch.setattr(anilist_resolve, "is_rate_limited", lambda: True)
    monkeypatch.setattr(anilist_resolve, "rate_limited_remaining", lambda: 30.04)
    calls.clear()
    limited = client.get("/api/anilist/search?q=oshi").get_json()
    assert limited["error"] == "rate_limited"
    assert limited["rateLimitedFor"] == 30.0
    assert calls == []


@pytest.mark.parametrize(
    "query",
    [
        "",
        "q=oshi&id=5",
        "q=oshi&page=0",
        "q=oshi&page=51",
        "q=oshi&page=x",
        "id=2147483648",
        "id=0",
        "id=x",
        "q=" + "a" * 201,
        "q=%20%20",
    ],
)
def test_bad_requests(anilist, query):
    client, calls, _ = anilist
    response = client.get(f"/api/anilist/search?{query}")
    assert response.status_code == 400
    body = response.get_json()
    assert body["ok"] is False
    assert body["error"] == "bad_request"
    assert calls == []

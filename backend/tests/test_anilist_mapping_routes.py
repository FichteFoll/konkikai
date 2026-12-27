"""Integration tests of the manual AniList mapping routes, sent from the LAN UI."""

from __future__ import annotations

import time
from typing import Any

import pytest

from konkikai.anilist import catalog as anilist_catalog
from konkikai.anilist import mapping as anilist_mapping
from konkikai.anilist import overrides as anilist_overrides
from konkikai.anilist import resolve as anilist_resolve
from konkikai.anilist import sync as anilist_sync
from konkikai.media import resolve_title
from konkikai.web import events, server
from konkikai.web.dual_server import ENV_KEY

SRC = "[Kumo] Oshi no Ko S2 - 03 (1080p) [ABCD1234].mkv"
LAN = {ENV_KEY: "lan"}

AUTOMATIC = {
    "id": 1,
    "siteUrl": "https://anilist.co/anime/1",
    "coverImage": {"large": "https://img/1.jpg"},
    "title": {"romaji": "Oshi no Ko S2"},
}
OSHI_S2 = {
    "id": 166531,
    "siteUrl": "https://anilist.co/anime/166531",
    "format": "TV",
    "episodes": 13,
    "seasonYear": 2024,
    "description": "Second season.",
    "coverImage": {"large": "https://img/166531.jpg", "medium": "https://img/166531-m.jpg"},
    "title": {"romaji": "Oshi no Ko 2nd Season", "english": "[Oshi No Ko] Season 2"},
}
FRIEREN = {
    "id": 154587,
    "siteUrl": "https://anilist.co/anime/154587",
    "episodes": 28,
    "coverImage": {"large": "https://img/154587.jpg"},
    "title": {"romaji": "Sousou no Frieren"},
}


class Hub:
    def __init__(self) -> None:
        self.notified: list[str] = []

    def notify(self, *topics: str) -> None:
        self.notified.extend(topics)


@pytest.fixture
def anilist(monkeypatch):
    """Empty resolve and catalog state; AniList knows `AUTOMATIC` by search and `media` by id."""
    monkeypatch.setattr(anilist_resolve, "_cache", {})
    monkeypatch.setattr(anilist_catalog, "_loaded", True)
    monkeypatch.setattr(anilist_catalog, "_catalog", {})
    monkeypatch.setattr(anilist_catalog, "_title_map", {})
    monkeypatch.setattr(anilist_catalog, "_misses", {})
    monkeypatch.setattr(anilist_mapping, "_cache", {})
    monkeypatch.setattr(anilist_sync, "_reported", {})
    monkeypatch.setattr(anilist_resolve, "is_rate_limited", lambda: False)
    monkeypatch.setattr(anilist_resolve, "next_turn_in", lambda: 0.0)
    monkeypatch.setattr(anilist_resolve, "rate_limited_remaining", lambda: 0.0)
    hub = Hub()
    monkeypatch.setattr(events, "get_hub", lambda: hub)

    state: dict[str, Any] = {
        "media": {OSHI_S2["id"]: OSHI_S2, FRIEREN["id"]: FRIEREN},
        "down": False,
    }

    def search(q):
        return [AUTOMATIC] if anilist_catalog._fold(q).startswith("oshi no ko") else []

    def search_batch(searches, **_):
        return {q: search(q) for q in searches}

    def graphql(query, variables):
        assert query == anilist_mapping.MEDIA_BY_ID_QUERY
        if state["down"]:
            return None
        known = state["media"].get(variables["id"])
        return {
            "data": {
                "Page": {"pageInfo": {"hasNextPage": False}, "media": [known] if known else []}
            }
        }

    monkeypatch.setattr(anilist_resolve, "_graphql_search", search)
    monkeypatch.setattr(anilist_resolve, "_graphql_search_batch", search_batch)
    monkeypatch.setattr(anilist_resolve, "_graphql", graphql)
    state["hub"] = hub
    return state


@pytest.fixture
def client():
    return server.app.test_client()


def _match(client, source: str) -> dict:
    response = client.post("/api/anilist/match_batch", json={"sources": [source]}, environ_base=LAN)
    return response.json["results"][source]


def test_mapping_overrides_the_automatic_match_until_cleared(anilist, client):
    assert _match(client, SRC)["id"] == 1

    before = client.get("/api/anilist/mapping", query_string={"source": SRC}, environ_base=LAN)
    assert before.status_code == 200
    assert before.json["ok"] is True
    assert before.json["key"] == "Oshi no Ko S2"
    assert before.json["mapping"] is None
    assert before.json["current"]["id"] == 1
    assert before.json["current"]["matched"] is True

    anilist_sync._reported[(1, SRC)] = 3
    response = client.post(
        "/api/anilist/mapping", json={"source": SRC, "mediaId": 166531}, environ_base=LAN
    )
    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["key"] == "Oshi no Ko S2"
    assert response.json["mapping"] == {
        "url": "https://anilist.co/anime/166531",
        "mode": "manual",
        "id": 166531,
        "title": "Oshi no Ko 2nd Season",
        "coverImage": "https://img/166531.jpg",
        "episodes": 13,
    }
    assert anilist_sync._reported == {}

    match = _match(client, SRC)
    assert (match["id"], match["mode"]) == (166531, "manual")
    other_episode = _match(client, SRC.replace(" - 03 ", " - 04 "))
    assert (other_episode["id"], other_episode["mode"]) == (166531, "manual")
    after = client.get("/api/anilist/mapping", query_string={"source": SRC}, environ_base=LAN).json
    assert after["mapping"]["id"] == 166531
    assert (after["current"]["id"], after["current"]["mode"]) == (166531, "manual")

    assert "166531" not in anilist_catalog._catalog
    assert anilist_catalog._title_map["oshi no ko s2"]["id"] == 1
    assert "anilist" in anilist["hub"].notified

    cleared = client.post("/api/anilist/mapping/clear", json={"source": SRC}, environ_base=LAN)
    assert cleared.status_code == 200
    assert cleared.json == {"ok": True, "key": "Oshi no Ko S2", "cleared": True}
    assert _match(client, SRC)["id"] == 1
    again = client.post("/api/anilist/mapping/clear", json={"source": SRC}, environ_base=LAN)
    assert again.json == {"ok": True, "key": "Oshi no Ko S2", "cleared": False}


def test_mapping_null_media_id_marks_the_show_unmatched(anilist, client):
    assert _match(client, SRC)["matched"] is True

    response = client.post(
        "/api/anilist/mapping", json={"source": SRC, "mediaId": None}, environ_base=LAN
    )
    assert response.status_code == 200
    assert response.json["ok"] is True
    assert response.json["mapping"] == {
        "url": None,
        "mode": "unmatched",
        "id": None,
        "title": None,
        "coverImage": None,
        "episodes": None,
    }

    match = _match(client, SRC)
    assert match["matched"] is False
    assert match["mode"] == "unmatched"
    assert match["id"] is None

    after = client.get("/api/anilist/mapping", query_string={"source": SRC}, environ_base=LAN).json
    assert after["mapping"]["mode"] == "unmatched"
    assert after["current"]["mode"] == "unmatched"
    assert after["current"]["matched"] is False

    cleared = client.post("/api/anilist/mapping/clear", json={"source": SRC}, environ_base=LAN)
    assert cleared.json == {"ok": True, "key": "Oshi no Ko S2", "cleared": True}
    assert _match(client, SRC)["id"] == 1


def test_mapping_of_a_low_confidence_file_name_covers_the_whole_show(anilist, client):
    response = client.post(
        "/api/anilist/mapping",
        json={"source": "Frieren - 05.mkv", "mediaId": 154587},
        environ_base=LAN,
    )

    assert response.status_code == 200
    assert response.json["key"] == "Frieren"
    batch = client.post(
        "/api/anilist/match_batch", json={"sources": ["Frieren - 06.mkv"]}, environ_base=LAN
    ).json["results"]["Frieren - 06.mkv"]
    assert (batch["id"], batch["mode"]) == (154587, "manual")


LINK = "https://www.youtube.com/watch?v=a"
OTHER_LINK = "https://www.youtube.com/watch?v=b"


def _know(url: str, title: str, channel: str | None = "Kumo") -> str:
    """Make `title` the looked-up title of a link and return the link."""
    scope = f"link:youtube:channel:{channel}" if channel else f"link:youtube:video:{url[-1]}"
    info = resolve_title.LinkInfo(title, scope, channel)
    resolve_title._store[url] = resolve_title._Lookup(info, time.time())
    return url


def _get_mapping(client, source: str) -> dict:
    response = client.get("/api/anilist/mapping", query_string={"source": source}, environ_base=LAN)
    assert response.status_code == 200
    return response.json


def test_a_link_is_matched_by_hand_through_its_title(anilist, client):
    _know(LINK, "Oshi no Ko Episode 3")
    _know(OTHER_LINK, "Oshi no Ko Episode 4 Reaction", channel="Reactions")
    hub = anilist["hub"]
    before = _get_mapping(client, LINK)
    assert (before["key"], before["mapping"]) == ("Oshi no Ko", None)
    assert before["current"]["matched"] is False
    assert before["link"] == {"channel": "Kumo"}

    hub.notified.clear()
    response = client.post(
        "/api/anilist/mapping", json={"source": LINK, "mediaId": 166531}, environ_base=LAN
    )

    assert response.status_code == 200
    assert (response.json["key"], response.json["mapping"]["id"]) == ("Oshi no Ko", 166531)
    assert hub.notified == ["anilist", "playlist", "subplaylists"]
    after = _get_mapping(client, LINK)
    assert (after["mapping"]["id"], after["current"]["id"]) == (166531, 166531)
    match = _match(client, LINK)
    assert (match["id"], match["mode"], match["episode"]) == (166531, "manual", 3)
    assert match["target"]["episode"] == 3
    assert _match(client, OTHER_LINK)["matched"] is False
    assert _match(client, "Oshi no Ko - 03.mkv")["id"] == 1

    hub.notified.clear()
    cleared = client.post("/api/anilist/mapping/clear", json={"source": LINK}, environ_base=LAN)

    assert cleared.json == {"ok": True, "key": "Oshi no Ko", "cleared": True}
    assert hub.notified == ["anilist", "playlist", "subplaylists"]
    assert _match(client, LINK)["matched"] is False


def test_unmatching_a_link_leaves_the_files_of_the_series_alone(anilist, client):
    _know(LINK, "Oshi no Ko Episode 3")

    client.post("/api/anilist/mapping", json={"source": LINK, "mediaId": None}, environ_base=LAN)

    assert _get_mapping(client, LINK)["mapping"]["mode"] == "unmatched"
    assert _match(client, "Oshi no Ko - 03.mkv")["id"] == 1


def test_the_mapping_of_a_file_or_a_link_without_channel_says_so(anilist, client):
    _know(LINK, "Oshi no Ko Episode 3", channel=None)

    assert _get_mapping(client, LINK)["link"] == {"channel": None}
    file_mapping = _get_mapping(client, SRC)
    assert "link" in file_mapping
    assert file_mapping["link"] is None


def test_a_matched_link_without_an_episode_has_no_names(anilist, client, monkeypatch):
    names = {"romaji": "Oshi no Ko 2nd Season"}
    monkeypatch.setattr(anilist_catalog, "names_of", lambda media_id: names)
    _know(LINK, "Oshi no Ko Episode 3")
    _know(OTHER_LINK, "Oshi no Ko")
    client.post("/api/anilist/mapping", json={"source": LINK, "mediaId": 166531}, environ_base=LAN)

    with_episode, without_episode = _match(client, LINK), _match(client, OTHER_LINK)

    assert (with_episode["episode"], with_episode["names"]) == (3, names)
    assert (without_episode["id"], without_episode["episode"]) == (166531, None)
    assert without_episode["names"] == {}
    movie = _match(client, "Oshi no Ko.mkv")
    assert (movie["id"], movie["episode"], movie["names"]) == (1, None, names)


def test_unknown_media_id_is_rejected_and_stores_nothing(anilist, client):
    response = client.post(
        "/api/anilist/mapping", json={"source": SRC, "mediaId": 999999}, environ_base=LAN
    )

    assert response.status_code == 404
    assert response.json == {"ok": False, "error": "unknown_media"}
    assert anilist_overrides.get_override(anilist_overrides.series_key(SRC)) is None
    assert anilist_overrides.revision() == 0


def test_unreachable_anilist_is_a_503(anilist, client):
    anilist["down"] = True

    response = client.post(
        "/api/anilist/mapping", json={"source": SRC, "mediaId": 166531}, environ_base=LAN
    )

    assert response.status_code == 503
    assert response.json["ok"] is False
    assert response.json["error"] == "unavailable"
    assert response.json["rateLimitedFor"] == 0.0
    assert anilist_overrides.get_override(anilist_overrides.series_key(SRC)) is None


def _fail_saves(monkeypatch):
    def save(mappings):
        raise OSError("No space left on device")

    monkeypatch.setattr(anilist_overrides, "_save", save)


def test_failed_save_of_a_mapping_is_a_json_error(anilist, client, monkeypatch):
    anilist_sync._reported[(1, SRC)] = 3
    _fail_saves(monkeypatch)

    response = client.post(
        "/api/anilist/mapping", json={"source": SRC, "mediaId": 166531}, environ_base=LAN
    )

    assert response.status_code == 500
    assert response.json == {"ok": False, "error": "save_failed"}
    assert anilist_overrides.get_override(anilist_overrides.series_key(SRC)) is None
    assert anilist_sync._reported == {(1, SRC): 3}


def test_failed_save_of_a_clear_is_a_json_error(anilist, client, monkeypatch):
    client.post("/api/anilist/mapping", json={"source": SRC, "mediaId": 166531}, environ_base=LAN)
    _fail_saves(monkeypatch)

    response = client.post("/api/anilist/mapping/clear", json={"source": SRC}, environ_base=LAN)

    assert response.status_code == 500
    assert response.json == {"ok": False, "error": "save_failed"}
    assert anilist_overrides.get_override(anilist_overrides.series_key(SRC))["id"] == 166531


@pytest.mark.parametrize(
    "body",
    [
        {"mediaId": 166531},
        {"source": "", "mediaId": 166531},
        {"source": "a" * 1001, "mediaId": 166531},
        {"source": "!!", "mediaId": 166531},
        {"source": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "mediaId": 166531},
        {"source": SRC, "mediaId": "5"},
        {"source": SRC, "mediaId": 0},
        {"source": SRC, "mediaId": True},
        {"source": SRC, "mediaId": 2**31},
    ],
)
def test_set_mapping_rejects_bad_requests(anilist, client, body):
    response = client.post("/api/anilist/mapping", json=body, environ_base=LAN)

    assert response.status_code == 400
    assert response.json["error"] == "bad_request"
    assert anilist_overrides.revision() == 0


@pytest.mark.parametrize(
    "query",
    [{}, {"source": ""}, {"source": "a" * 1001}, {"source": "https://youtu.be/dQw4w9WgXcQ"}],
)
def test_get_mapping_rejects_bad_sources(anilist, client, query):
    response = client.get("/api/anilist/mapping", query_string=query, environ_base=LAN)

    assert response.status_code == 400
    assert response.json["error"] == "bad_request"


@pytest.mark.parametrize("body", [{}, {"source": ""}])
def test_clear_mapping_requires_a_source(anilist, client, body):
    response = client.post("/api/anilist/mapping/clear", json=body, environ_base=LAN)

    assert response.status_code == 400
    assert response.json["error"] == "bad_request"

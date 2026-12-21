"""The IMDb redirect route: it resolves a title only when followed."""

from __future__ import annotations

import pytest

from konkikai.media import imdb
from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY


@pytest.fixture
def http(monkeypatch):
    monkeypatch.setattr(imdb, "_cache", {})
    return server.app.test_client()


@pytest.mark.parametrize("listener", ["local", "lan"])
def test_exact_hit_redirects_to_the_title_page(http, monkeypatch, listener):
    monkeypatch.setattr(imdb, "_suggest", lambda _query: [{"id": "tt123", "l": "Frieren"}])

    response = http.get("/api/imdb_redirect?title=Frieren", environ_base={ENV_KEY: listener})

    assert response.status_code == 302
    assert response.headers["Location"] == "https://www.imdb.com/title/tt123/"


def test_no_hit_redirects_to_the_search_page(http, monkeypatch):
    monkeypatch.setattr(imdb, "_suggest", lambda _query: [])

    response = http.get("/api/imdb_redirect?title=Unknown+Show", environ_base={ENV_KEY: "local"})

    assert response.status_code == 302
    assert response.headers["Location"] == "https://www.imdb.com/find/?q=Unknown+Show&s=tt"


def test_empty_title_is_rejected(http):
    response = http.get("/api/imdb_redirect?title=+", environ_base={ENV_KEY: "local"})

    assert response.status_code == 400
    assert response.get_json() == {"error": "title required"}

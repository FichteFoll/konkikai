"""The HTTP routes of the configured series titles."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from konkikai.anilist import sync as anilist_sync
from konkikai.media import parse, series_titles
from konkikai.web import events, server
from konkikai.web.dual_server import ENV_KEY

LOCAL = {ENV_KEY: "local"}
LAN = {ENV_KEY: "lan"}
BEYBLADE_NAME = "[Hoshi] Beyblade X 55 - Advance Bey Time Shift v4.mkv"


class _RecordingHub:
    def __init__(self) -> None:
        self.notified: list[str] = []

    def notify(self, *topics: str) -> None:
        self.notified.extend(topics)


@pytest.fixture
def forgotten(monkeypatch):
    calls: list[None] = []
    monkeypatch.setattr(anilist_sync, "forget_reported", lambda: calls.append(None) or 0)
    return calls


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    path = tmp_path / "config.toml"
    path.write_text('[media]\ndirectories = ["/x"]\n', encoding="utf-8")
    monkeypatch.setenv("KONKIKAI_CONFIG", str(path))
    hub = _RecordingHub()
    monkeypatch.setattr(events, "get_hub", lambda: hub)
    return server.app.test_client(), path, hub


def _stored_titles(toml: Path) -> list[str] | None:
    return tomllib.loads(toml.read_text(encoding="utf-8"))["media"].get("series_titles")


def test_get_returns_no_titles_by_default(client):
    http, _, _ = client

    assert http.get("/api/series_titles", environ_base=LOCAL).get_json() == {
        "ok": True,
        "titles": [],
    }


def test_saved_titles_are_cleaned_and_read_back(client, forgotten):
    http, toml, hub = client
    rev = series_titles.revision()

    saved = http.post(
        "/api/series_titles",
        json={"titles": [" Beyblade X ", "", "beyblade x", "Mob Psycho 100"]},
        environ_base=LOCAL,
    )

    assert saved.status_code == 200
    assert saved.get_json() == {"ok": True, "titles": ["Beyblade X", "Mob Psycho 100"]}
    assert http.get("/api/series_titles", environ_base=LAN).get_json() == {
        "ok": True,
        "titles": ["Beyblade X", "Mob Psycho 100"],
    }
    assert _stored_titles(toml) == ["Beyblade X", "Mob Psycho 100"]
    assert hub.notified == ["parsing", "playlist"]
    assert forgotten, "the playing episode must sync again under the new titles"
    assert series_titles.revision() > rev


def test_lan_cannot_replace_the_titles(client, forgotten):
    http, toml, hub = client
    before = toml.read_bytes()

    response = http.post("/api/series_titles", json={"titles": ["x"]}, environ_base=LAN)

    assert response.status_code == 403
    assert response.get_json() == {"ok": False, "error": "only the host can change series titles"}
    assert toml.read_bytes() == before
    assert hub.notified == []
    assert forgotten == []


@pytest.mark.parametrize("body", [{}, {"titles": "x"}, {"titles": ["x", 1]}])
def test_titles_must_be_a_list_of_strings(client, forgotten, body):
    http, toml, hub = client
    before = toml.read_bytes()

    response = http.post("/api/series_titles", json=body, environ_base=LOCAL)

    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": "titles must be a list of strings"}
    assert toml.read_bytes() == before
    assert hub.notified == []
    assert forgotten == []


def test_an_invalid_title_is_rejected_and_nothing_is_written(client, forgotten):
    http, toml, hub = client
    before = toml.read_bytes()

    response = http.post(
        "/api/series_titles", json={"titles": ["", "ok", "a\nb"]}, environ_base=LOCAL
    )

    assert response.status_code == 400
    assert response.get_json() == {
        "ok": False,
        "error": "series title 2: a title must not contain line breaks",
    }
    assert toml.read_bytes() == before
    assert hub.notified == []
    assert forgotten == []


def test_lan_can_add_a_title(client, forgotten):
    http, toml, hub = client
    http.post("/api/series_titles", json={"titles": ["Mob Psycho 100"]}, environ_base=LOCAL)
    hub.notified.clear()
    forgotten.clear()
    rev = series_titles.revision()

    response = http.post("/api/series_titles/add", json={"title": " Beyblade X "}, environ_base=LAN)

    assert response.status_code == 200
    assert response.get_json() == {
        "ok": True,
        "titles": ["Mob Psycho 100", "Beyblade X"],
        "added": True,
    }
    assert _stored_titles(toml) == ["Mob Psycho 100", "Beyblade X"]
    assert hub.notified == ["parsing", "playlist"]
    assert forgotten, "the playing episode must sync again under the new titles"
    assert series_titles.revision() > rev


def test_a_duplicate_add_writes_and_notifies_nothing(client, forgotten):
    http, toml, hub = client
    http.post("/api/series_titles", json={"titles": ["Beyblade X"]}, environ_base=LOCAL)
    hub.notified.clear()
    forgotten.clear()
    before = toml.read_bytes()

    response = http.post("/api/series_titles/add", json={"title": "beyblade x"}, environ_base=LAN)

    assert response.status_code == 200
    assert response.get_json() == {"ok": True, "titles": ["Beyblade X"], "added": False}
    assert toml.read_bytes() == before
    assert hub.notified == []
    assert forgotten == []


def test_a_duplicate_add_after_a_hand_edit_installs_the_file_and_notifies(client, forgotten):
    http, toml, hub = client
    http.post("/api/series_titles", json={"titles": ["Mob Psycho 100"]}, environ_base=LOCAL)
    hub.notified.clear()
    forgotten.clear()
    toml.write_text('[media]\nseries_titles = ["Mob Psycho 100", "Beyblade X"]\n', encoding="utf-8")
    rev = series_titles.revision()

    response = http.post("/api/series_titles/add", json={"title": "beyblade x"}, environ_base=LAN)

    assert response.get_json() == {
        "ok": True,
        "titles": ["Mob Psycho 100", "Beyblade X"],
        "added": False,
    }
    assert series_titles.revision() > rev
    assert hub.notified == ["parsing", "playlist"]
    assert forgotten, "the playing episode must sync again under the installed titles"


@pytest.mark.parametrize("body", [{}, {"title": 1}, {"title": ["x"]}])
def test_the_added_title_must_be_a_string(client, forgotten, body):
    http, toml, hub = client
    before = toml.read_bytes()

    response = http.post("/api/series_titles/add", json=body, environ_base=LAN)

    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": "title must be a string"}
    assert toml.read_bytes() == before
    assert hub.notified == []
    assert forgotten == []


@pytest.mark.parametrize(
    ("title", "error"),
    [(" ", "empty title"), ("a\nb", "a title must not contain line breaks")],
)
def test_an_invalid_added_title_is_rejected(client, forgotten, title, error):
    http, toml, hub = client
    before = toml.read_bytes()

    response = http.post("/api/series_titles/add", json={"title": title}, environ_base=LAN)

    assert response.status_code == 400
    assert response.get_json() == {"ok": False, "error": error}
    assert toml.read_bytes() == before
    assert hub.notified == []
    assert forgotten == []


@pytest.mark.skipif(not parse.ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_an_added_title_fixes_parse_media(client, forgotten):
    http, _, _ = client

    def parsed_series() -> dict:
        response = http.post("/api/parse_media", json={"names": [BEYBLADE_NAME]}, environ_base=LAN)
        return response.get_json()["results"][BEYBLADE_NAME]["parsed"]["series"][0]

    assert parsed_series()["title"] != "Beyblade X"

    added = http.post("/api/series_titles/add", json={"title": "Beyblade X"}, environ_base=LAN)

    assert added.get_json()["added"] is True
    series = parsed_series()
    assert series["title"] == "Beyblade X"
    assert series["episode"][0]["number"] == 55

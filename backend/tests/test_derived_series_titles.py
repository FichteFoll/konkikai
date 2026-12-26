"""Titles of the AniList catalog as a fallback for names in which no episode is found."""

from __future__ import annotations

import json

import pytest

from konkikai.anilist import catalog
from konkikai.media import parse, series_titles
from konkikai.web import events

pytestmark = pytest.mark.skipif(not parse.ANIPARSE_AVAILABLE, reason="aniparse not installed")

MOB_NAME = "Mob.Psycho.100.07.-.Arrival.mkv"
STEINS_GATE_0_NAME = "[Kumo] Steins;Gate 0 - 05 (1080p).mkv"


class _RecordingHub:
    def __init__(self) -> None:
        self.notified: list[str] = []

    def notify(self, *topics: str) -> None:
        self.notified.extend(topics)


def _remember(media_id: int, romaji: str, synonyms: list[str] | None = None) -> None:
    media = {"id": media_id, "title": {"romaji": romaji}, "synonyms": synonyms or []}
    catalog.remember_media(media, save=False)


def _title_and_episode(name: str) -> tuple[str | None, int | None]:
    parsed = parse._parse_cached(name)
    assert parsed is not None
    return parsed["series"][0].get("title"), parse._first_episode(parsed)


def test_a_catalog_title_gives_an_episode_to_a_name_without_one():
    _remember(1, "Mob Psycho 100")

    assert series_titles.configured()[1] == ()
    assert _title_and_episode(MOB_NAME) == ("Mob Psycho 100", 7)


def test_a_catalog_synonym_is_a_derived_title():
    _remember(1, "Mob Psycho Hyaku", ["Mob Psycho 100"])

    assert _title_and_episode(MOB_NAME) == ("Mob Psycho 100", 7)


def test_a_catalog_title_never_changes_a_name_that_has_an_episode():
    _remember(2, "Steins;Gate")

    assert _title_and_episode(STEINS_GATE_0_NAME) == ("Steins;Gate 0", 5)


def test_a_new_catalog_entry_raises_the_revision_and_replaces_a_cached_result():
    _remember(2, "Steins;Gate")
    assert _title_and_episode(MOB_NAME)[1] is None
    rev = parse.revision()

    _remember(1, "Mob Psycho 100")

    assert parse.revision() > rev
    assert _title_and_episode(MOB_NAME) == ("Mob Psycho 100", 7)


def test_derived_titles_are_deduplicated_regardless_of_case():
    _remember(1, "Mob Psycho 100", ["MOB PSYCHO 100", "Mob Psycho"])
    _remember(2, "mob psycho 100")

    assert series_titles.derived()[1] == ("Mob Psycho 100", "Mob Psycho")


def test_loading_the_catalog_file_raises_the_names_revision():
    path = catalog._catalog_path()
    entry = {"id": 1, "titles": ["Mob Psycho 100"], "synonyms": []}
    path.write_text(json.dumps({"version": 1, "media": {"1": entry}}), encoding="utf-8")
    rev = catalog._catalog_rev

    assert catalog.names_revision() > rev
    assert _title_and_episode(MOB_NAME) == ("Mob Psycho 100", 7)


def test_a_blank_catalog_name_is_no_derived_title():
    path = catalog._catalog_path()
    entry = {"id": 1, "titles": ["Mob Psycho 100", ""], "synonyms": ["  "]}
    path.write_text(json.dumps({"version": 1, "media": {"1": entry}}), encoding="utf-8")

    assert series_titles.derived()[1] == ("Mob Psycho 100",)
    assert _title_and_episode(MOB_NAME) == ("Mob Psycho 100", 7)


def test_a_fallback_parser_that_cannot_be_built_leaves_the_first_result(monkeypatch):
    _remember(1, "Mob Psycho 100")
    first = parse._parse_name(MOB_NAME, series_titles.configured()[0])

    def refuse(**_kwargs):
        raise ValueError("Series titles cannot be blank")

    monkeypatch.setattr(parse._aniparse, "Aniparse", refuse)
    monkeypatch.setattr(parse, "_fallback_parser", None)

    assert parse._parse_cached(MOB_NAME) == first


def test_persisting_changed_names_notifies_parsing_and_both_playlist_topics_once(monkeypatch):
    hub = _RecordingHub()
    monkeypatch.setattr(events, "get_hub", lambda: hub)
    _remember(1, "Mob Psycho 100")

    catalog.persist()
    catalog.persist()

    assert hub.notified == ["parsing", "playlist", "subplaylists"]

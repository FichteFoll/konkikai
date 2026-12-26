"""Tests of the single path from a playlist source to its AniList show and progress target."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
import rezero_media

from konkikai.anilist import overrides as anilist_overrides
from konkikai.anilist import relations as anime_relations
from konkikai.anilist import resolve as anilist_resolve
from konkikai.anilist import targets
from konkikai.anilist.targets import ProgressTarget
from konkikai.media import parse, resolve_title
from konkikai.media.parse import ANIPARSE_AVAILABLE

POCKET_MONSTERS = "[Tsuki-Subs] Pocket Monsters (2023) 099 (1080p HEVC 10-bit) v2 [1A2B3C4D].mkv"
OSHI_SRC = "[Kumo] Oshi no Ko S2 - 03 (1080p).mkv"
YOUTUBE_SRC = "https://www.youtube.com/watch?v=x"


@pytest.mark.parametrize(
    ("source", "episode"),
    [
        ("[Kumo] Frieren - 05 (1080p).mkv", 5),
        ("/media/anime/Frieren - 05.mkv", 5),
        ("Frieren.S03E05.mkv", 5),
        ("[Grp] Frieren 05v2.mkv", 5),
        ("[Grp] Frieren (1080p).mkv", None),
        ("Frieren.mkv", None),
        (POCKET_MONSTERS, 99),
    ],
)
def test_episode_of(source, episode):
    assert targets.episode_of(source) == episode


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
@pytest.mark.parametrize(
    ("source", "episode"),
    [
        ("[Grp] Show - NCED 02.mkv", None),
        ("[Grp] Show - Preview 05.mkv", None),
        ("[Grp] Show - SP01.mkv", None),
        ("[Grp] Show - Special 2.mkv", None),
        ("[Grp] Show - OVA 2.mkv", 2),
        ("[Grp] Show - 03 (NCOP).mkv", 3),
    ],
)
def test_special_episodes_are_not_episodes(source, episode):
    assert (targets.episode_of(source), parse.episode_number(source)) == (episode, episode)


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_a_whole_float_episode_is_that_episode():
    source = "[Grp] Show - 05.0.mkv"
    assert (targets.episode_of(source), parse.episode_number(source)) == (5, 5)


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("https://example.org/d/Frieren%20-%2005.mkv?token=1", "Frieren - 05.mkv"),
        ("https://example.org/d/Frieren%3F%20-%2005.mkv", "Frieren? - 05.mkv"),
        ("https://example.org/d/a%5Cb.mkv", "a\\b.mkv"),
        ("https://[Grp] Frieren - 05.mkv", "[Grp] Frieren - 05.mkv"),
        ("C:\\media\\Frieren - 05.mkv", "Frieren - 05.mkv"),
        ("/media/Frieren - 05.mkv/", "Frieren - 05.mkv"),
        ("", ""),
    ],
)
def test_file_name_decodes_the_last_path_segment(source, name):
    assert parse.file_name(source) == name


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
@pytest.mark.parametrize(
    "source",
    [
        "https://example.org/d/Frieren%20-%2005.mkv",
        "https://example.org/d/Frieren - 05.mkv?token=1",
        "C:\\media\\Frieren - 05.mkv",
    ],
)
def test_the_playlist_and_anilist_read_the_same_file_name(source):
    assert (targets.episode_of(source), parse.episode_number(source)) == (5, 5)
    assert targets.series_query(source) == "Frieren"


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
@pytest.mark.parametrize("source", ["[Grp] Show - 05-06.mkv", "[Grp] Show Vol.2 05.mkv"])
def test_no_episode_is_read_beside_aniparse(source):
    assert (targets.episode_of(source), parse.episode_number(source)) == (None, None)


@pytest.mark.parametrize(
    ("source", "episode"),
    [
        ("/media/anime/[Kumo] Frieren - 05.mkv", 5),
        ("Frieren.S03E05.mkv", 5),
        ("[Grp] Frieren 05v2.mkv", 5),
        ("[Grp] Frieren - EP05.mkv", 5),
        ("[Grp] Frieren (1080p).mkv", None),
    ],
)
def test_episode_of_without_aniparse_reads_the_name_roughly(monkeypatch, source, episode):
    monkeypatch.setattr(parse, "ANIPARSE_AVAILABLE", False)
    assert targets.episode_of(source) == episode


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_series_query_of_nested_aniparse_series():
    assert targets.series_query(POCKET_MONSTERS) == "Pocket Monsters (2023)"


def test_url_sources_never_match(monkeypatch):
    def no_lookup(*args):
        raise AssertionError("a URL source reached the resolver")

    monkeypatch.setattr(anilist_resolve, "_resolve", no_lookup)
    monkeypatch.setattr(anilist_resolve, "resolve_many", no_lookup)

    assert targets.is_unmatchable(YOUTUBE_SRC)
    assert targets.series_query(YOUTUBE_SRC) == ""
    assert targets.episode_of(YOUTUBE_SRC) is None
    assert targets.match_source(YOUTUBE_SRC) == targets.unmatched()
    assert targets.match_sources([YOUTUBE_SRC]) == {YOUTUBE_SRC: targets.unmatched()}


@pytest.mark.parametrize(
    "source",
    [
        "https://example.org/Frieren - 05.mkv",
        "/media/youtube.com/Frieren - 05.mkv",
        "https://[Kumo] Frieren - 05.mkv",
    ],
)
def test_other_sources_are_matchable(source):
    assert not targets.is_unmatchable(source)
    assert isinstance(targets.series_query(source), str)
    assert targets.episode_of(source) == 5


def test_url_hosts_are_unmatchable_in_any_case():
    assert targets.is_unmatchable("HTTPS://WWW.YouTube.COM/watch?v=x")


@pytest.mark.parametrize("changes", [{"enabled": False}, {"hosts": []}])
def test_default_hosts_are_unmatchable_without_the_title_lookup(changes):
    resolve_title.save(**changes)

    assert targets.is_unmatchable(YOUTUBE_SRC)


def test_an_added_link_title_host_becomes_unmatchable():
    source = "https://videos.example.org/Frieren - 05.mkv"
    assert not targets.is_unmatchable(source)

    resolve_title.save(hosts=["example.org"])

    assert targets.is_unmatchable(source)
    assert targets.episode_of(source) is None


def test_manual_mapping_wins_for_one_and_many_sources(monkeypatch):
    hub = SimpleNamespace(notify=lambda *topics: None)
    monkeypatch.setattr(anilist_overrides.events, "get_hub", lambda: hub)
    asked: list[str] = []

    def resolve_many(titles):
        asked.extend(titles)
        return {title: {"id": 42, "title": title} for title in titles}

    monkeypatch.setattr(anilist_resolve, "_resolve", lambda title: {"id": 42, "title": title})
    monkeypatch.setattr(anilist_resolve, "resolve_many", resolve_many)
    anilist_overrides.set_override("Oshi no Ko S2", {"id": 99, "title": "Oshi no Ko 2nd Season"})
    other = "[Kumo] Frieren - 05 (1080p).mkv"

    assert targets.match_source(OSHI_SRC)["id"] == 99
    results = targets.match_sources([OSHI_SRC, other])

    assert results[OSHI_SRC]["id"] == 99
    assert results[OSHI_SRC]["mode"] == "manual"
    assert results[other]["id"] == 42
    assert asked == [targets.series_query(other)]


@pytest.fixture
def rezero_relations(monkeypatch):
    monkeypatch.setattr(
        anime_relations, "_rules", anime_relations._parse_rules(rezero_media.RELATIONS)
    )
    monkeypatch.setattr(anime_relations, "_loaded_at", time.time())


def test_progress_target_redirects_once(rezero_relations):
    assert targets.progress_target({"id": 108632}, 17) == ProgressTarget(108632, 119661, 4)
    assert targets.progress_target({"id": 108632}, 5) == ProgressTarget(108632, 108632, 5)
    assert targets.progress_target({"id": 7}, 30) == ProgressTarget(7, 7, 30)
    assert targets.progress_target({"id": None}, 5) is None
    assert targets.progress_target(targets.unmatched(), 5) is None
    assert targets.progress_target({"id": 108632}, None) is None
    assert targets.progress_target({"id": 108632}, 0) is None


def test_progress_target_is_none_when_the_redirect_fails(monkeypatch):
    def broken(anilist_id, episode):
        raise RuntimeError("broken rules")

    monkeypatch.setattr(anime_relations, "redirect", broken)

    assert targets.progress_target({"id": 108632}, 17) is None

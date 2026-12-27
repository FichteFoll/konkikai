"""Tests of the single path from a playlist source to its AniList show and progress target."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
import rezero_media

from konkikai import config
from konkikai.anilist import catalog as anilist_catalog
from konkikai.anilist import overrides as anilist_overrides
from konkikai.anilist import relations as anime_relations
from konkikai.anilist import resolve as anilist_resolve
from konkikai.anilist import targets
from konkikai.anilist.targets import ProgressTarget
from konkikai.media import name_rules, parse, resolve_title
from konkikai.media.parse import ANIPARSE_AVAILABLE

POCKET_MONSTERS = "[Tsuki-Subs] Pocket Monsters (2023) 099 (1080p HEVC 10-bit) v2 [1A2B3C4D].mkv"
OSHI_SRC = "[Kumo] Oshi no Ko S2 - 03 (1080p).mkv"
YOUTUBE_SRC = "https://www.youtube.com/watch?v=x"
FRIEREN = {"id": 154587, "title": "Sousou no Frieren"}
FRIEREN_FILE = "[Kumo] Frieren - 05 (1080p).mkv"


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


def _know_file_name(name: str) -> str:
    """Make `name` the known file name of a direct link and return the link."""
    link = "https://files.example.org/download/8f3a"
    config.write_trusted_domains(True, ["files.example.org"])
    resolve_title._store[link] = resolve_title._Lookup(
        resolve_title.HeaderName(name), time.time(), direct=True
    )
    return link


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_a_direct_link_is_read_by_the_file_name_of_its_server():
    link = _know_file_name(FRIEREN_FILE)

    assert (targets.series_query(link), targets.episode_of(link)) == ("Frieren", 5)


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_a_name_rule_applies_to_the_file_name_of_a_direct_link():
    name_rules.install([r"s/^Folge (\d+) von (.+)\.mkv$/$2 - $1.mkv/"])
    link = _know_file_name("Folge 05 von Frieren.mkv")

    assert (targets.series_query(link), targets.episode_of(link)) == ("Frieren", 5)


@pytest.mark.skipif(not ANIPARSE_AVAILABLE, reason="aniparse not installed")
def test_the_file_name_of_a_direct_link_is_not_decoded_or_cut():
    name = "[Kumo] Frieren%20Off#Love - 05.mkv"
    link = _know_file_name(name)

    assert parse.file_name(link) == name
    assert (targets.series_query(link), targets.episode_of(link)) == ("Frieren%20Off#Love", 5)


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


def _know(url: str, title: str, channel: str | None = "Kumo") -> str:
    """Make `title` the looked-up title of a link and return the link."""
    scope = f"link:youtube:channel:{channel}" if channel else f"link:youtube:video:{url[-1]}"
    info = resolve_title.LinkInfo(title, scope, channel)
    resolve_title._store[url] = resolve_title._Lookup(info, time.time())
    return url


def _link(video: str) -> str:
    return f"https://www.youtube.com/watch?v={video}"


def _map(source: str, media: dict) -> None:
    """Match a source by hand, as `POST /api/anilist/mapping` does."""
    key = targets.mapping_key(source)
    anilist_overrides.set_override(key.query, media, scope=key.scope)


@pytest.fixture
def resolver(monkeypatch):
    """The automatic resolution matches everything to id 42; the queries it was asked are logged."""
    asked: list[str] = []

    def resolve(title):
        asked.append(title)
        return {"id": 42, "title": title}

    monkeypatch.setattr(anilist_resolve, "_resolve", resolve)
    monkeypatch.setattr(
        anilist_resolve, "resolve_many", lambda titles: {title: resolve(title) for title in titles}
    )
    return asked


def test_a_link_with_a_known_title_is_not_matched_on_its_own(resolver):
    link = _know(_link("a"), "Frieren Episode 5")
    _map(FRIEREN_FILE, FRIEREN)

    assert targets.is_video_link(link)
    assert targets.is_unmatchable(link)
    assert targets.match_source(link) == targets.unmatched()
    assert targets.match_sources([link]) == {link: targets.unmatched()}
    assert targets.episode_of(link) is None
    assert resolver == []


def test_a_mapped_link_has_the_media_and_the_episode_of_its_title(resolver):
    link = _know(_link("a"), "Frieren Episode 5")
    assert targets.series_query(link) == "Frieren"

    _map(link, FRIEREN)

    assert not targets.is_unmatchable(link)
    assert targets.match_source(link)["id"] == FRIEREN["id"]
    assert targets.episode_of(link) == 5
    assert resolver == []


def test_a_link_mapping_applies_to_the_series_on_that_channel_only(resolver):
    _map(_know(_link("a"), "Frieren Episode 5"), FRIEREN)
    same_channel = _know(_link("b"), "Frieren Episode 6")
    other_channel = _know(_link("c"), "Frieren Episode 6 Reaction", channel="Reactions")
    other_series = _know(_link("d"), "Oshi no Ko Episode 6")

    assert targets.match_source(same_channel)["id"] == FRIEREN["id"]
    assert targets.episode_of(same_channel) == 6
    for link in (other_channel, other_series):
        assert targets.match_source(link) == targets.unmatched()
        assert targets.episode_of(link) is None


def test_a_link_mapping_without_a_channel_applies_to_that_video_only():
    mapped = _know(_link("a"), "Frieren Episode 5", channel=None)
    other = _know(_link("b"), "Frieren Episode 5", channel=None)
    _map(mapped, FRIEREN)

    assert targets.match_source(mapped)["id"] == FRIEREN["id"]
    assert targets.match_source(other) == targets.unmatched()


def test_a_link_mapping_does_not_change_the_match_of_files(resolver):
    link = _know(_link("a"), "Frieren Episode 5")
    _map(link, FRIEREN)

    assert targets.match_source(FRIEREN_FILE)["id"] == 42
    results = targets.match_sources([link, FRIEREN_FILE])

    assert results[link]["id"] == FRIEREN["id"]
    assert results[FRIEREN_FILE]["id"] == 42


def test_a_link_unmatched_by_hand_has_no_episode():
    link = _know(_link("a"), "Frieren Episode 5")
    _map(link, FRIEREN)
    assert targets.episode_of(link) == 5

    _map(link, {"unmatched": True, "id": None})

    assert targets.is_unmatchable(link)
    assert targets.match_source(link)["id"] is None
    assert targets.episode_of(link) is None


@pytest.mark.parametrize("aniparse", [True, False])
@pytest.mark.parametrize(
    ("title", "series", "episode"),
    [
        ("Fate/stay night - 05", "Fate/stay night", 5),
        ("Dr. Stone Episode 5", "Dr. Stone", 5),
        ("Frieren 100%25 Episode 5", "Frieren 100%25", 5),
        ("Frieren Episode 1...", "Frieren Episode", None),
        ("Frieren Episode 1\u2026", "Frieren Episode", None),
        ("Frieren Episodes 5-1...", "Frieren Episodes", None),
    ],
)
def test_a_video_title_is_read_as_a_name_and_not_as_a_path(
    monkeypatch, title, series, episode, aniparse
):
    if aniparse and not ANIPARSE_AVAILABLE:
        pytest.skip("aniparse not installed")
    monkeypatch.setattr(parse, "ANIPARSE_AVAILABLE", aniparse)
    parse._parse_name.cache_clear()
    link = _know(_link("a"), title)
    _map(link, FRIEREN)

    # The key is folded, as the regex reading drops the dots of a title.
    assert anilist_catalog._fold(targets.series_query(link)) == anilist_catalog._fold(series)
    assert targets.episode_of(link) == episode
    parse._parse_name.cache_clear()


def test_a_mapped_link_is_unmatched_while_its_title_is_not_available():
    link = _know(_link("a"), "Frieren Episode 5")
    _map(link, FRIEREN)
    assert targets.episode_of(link) == 5

    resolve_title.save(enabled=False)

    assert targets.is_unmatchable(link)
    assert targets.series_query(link) == ""
    assert targets.match_source(link) == targets.unmatched()
    assert targets.episode_of(link) is None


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

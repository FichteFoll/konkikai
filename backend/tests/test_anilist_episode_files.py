"""Tests of the local episode file lookup of the AniList routes."""

from __future__ import annotations

import os

import pytest

from konkikai.anilist import resolve as anilist_resolve
from konkikai.media import name_rules
from konkikai.media import parse, series_titles
from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY

pytestmark = pytest.mark.skipif(not parse.ANIPARSE_AVAILABLE, reason="aniparse not installed")


@pytest.fixture
def media_root(monkeypatch, tmp_path):
    from konkikai.media import browser

    root = (tmp_path / "media").resolve()
    root.mkdir()
    monkeypatch.setattr(browser, "_load_roots", lambda: [root])
    return root


@pytest.fixture
def root_listings(media_root, monkeypatch):
    """Record every `os.walk` and `os.scandir` of the media root itself."""
    root = str(media_root)
    calls: list[str] = []
    real_walk, real_scandir = os.walk, os.scandir

    def walk(top, *args, **kwargs):
        if str(top) == root:
            calls.append("walk")
        return real_walk(top, *args, **kwargs)

    def scandir(path="."):
        if str(path) == root:
            calls.append("scandir")
        return real_scandir(path)

    monkeypatch.setattr(os, "walk", walk)
    monkeypatch.setattr(os, "scandir", scandir)
    return calls


@pytest.mark.parametrize(
    ("name", "episode"),
    [
        ("Show Title 05.mkv", 5),
        ("Show Title - 05v2.mkv", 5),
        ("[Grp] Show Title - 05 (1080p).mkv", 5),
        ("Show.Title.S02E05.1080p.mkv", 5),
        ("Show Title.mkv", None),
    ],
)
def test_episode_number_reads_the_aniparse_episode(name, episode):
    assert parse.episode_number(name) == episode


def test_find_episode_file_matches_by_the_aniparse_episode_number(media_root):
    (media_root / "Show Title 05.mkv").touch()
    (media_root / "Show Title - 15.mkv").touch()

    hit = anilist_resolve._find_episode_file(["Show Title"], 5)

    assert hit is not None
    assert hit["name"] == "Show Title 05.mkv"


def test_find_episode_file_matches_the_rewritten_file_name(media_root):
    (media_root / "ES 05 [x].mkv").touch()

    assert anilist_resolve._find_episode_file(["Example Show"], 5) is None

    name_rules.install([r"s/^ES /Example Show /"])
    hit = anilist_resolve._find_episode_file(["Example Show"], 5)

    assert hit is not None
    assert hit["name"] == "ES 05 [x].mkv"


def test_find_episode_file_reparses_the_episode_when_the_rules_change(media_root):
    (media_root / "Show Title 05.mkv").touch()
    # Installed up front, so that no lazy load bumps the revision during the
    # first lookup and makes it skip storing the episode number.
    name_rules.install([])

    assert anilist_resolve._find_episode_file(["Show Title"], 5) is not None
    assert anilist_resolve._episode_numbers["Show Title 05.mkv"] == 5

    name_rules.install([r"s/ 05\./ 06./"])

    assert anilist_resolve._find_episode_file(["Show Title"], 5) is None
    hit = anilist_resolve._find_episode_file(["Show Title"], 6)
    assert hit is not None
    assert hit["name"] == "Show Title 05.mkv"


def test_find_episode_file_reparses_the_episode_when_the_series_titles_change(media_root):
    (media_root / "Beyblade X 55 - Advance Bey Time Shift v4.mkv").touch()
    # Installed up front, so that no lazy load bumps a revision during the
    # first lookup and makes it skip storing the episode number.
    name_rules.install([])
    series_titles.install([])

    assert anilist_resolve._find_episode_file(["Beyblade X"], 55) is None
    assert anilist_resolve._episode_numbers["Beyblade X 55 - Advance Bey Time Shift v4.mkv"] is None

    series_titles.install(["Beyblade X"])

    hit = anilist_resolve._find_episode_file(["Beyblade X"], 55)
    assert hit is not None
    assert hit["name"] == "Beyblade X 55 - Advance Bey Time Shift v4.mkv"


def _post_media_episodes():
    return server.app.test_client().post(
        "/api/anilist/media_episodes",
        json={
            "mediaId": 42,
            "count": 2,
            "startEpisode": 1,
            "title": "Show Title",
            "episodes": 12,
        },
        environ_base={ENV_KEY: "local"},
    )


def test_consecutive_media_episodes_requests_list_the_root_once(
    monkeypatch, media_root, root_listings
):
    (media_root / "Show Title - 01.mkv").touch()
    (media_root / "Show Title - 02.mkv").touch()
    monkeypatch.setattr(anilist_resolve, "_file_resolves_to_media", lambda name, media_id: True)

    for _ in range(2):
        response = _post_media_episodes()
        assert response.status_code == 200
        assert [a["path"] for a in response.get_json()["added"]] == [
            "Show Title - 01.mkv",
            "Show Title - 02.mkv",
        ]

    assert len(root_listings) == 1, root_listings

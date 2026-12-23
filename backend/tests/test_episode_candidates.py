"""Files of the same show, season and episode as a playlist entry, for the download picker."""

from __future__ import annotations

import os
from urllib.parse import quote

import pytest
from flask import Flask

from konkikai import config
from konkikai.media import candidates, name_rules
from konkikai.media.sftp import search as sftp_search

SHOW = "ReZero kara Hajimeru Isekai Seikatsu"
JAPDUB = f"{SHOW} S4 E17 [1080p][AAC][JapDub][GerEngSub][Web-DL].mkv"
GERJAPDUB = f"{SHOW} S4 E17 [1080p][AAC][GerJapDub][GerEngSub][Web-DL].mkv"
CR = f"[Kumo] {SHOW} S4 E17 [1080p].mkv"
E18 = f"{SHOW} S4 E18 [1080p][AAC][JapDub][GerEngSub][Web-DL].mkv"


def test_episode_key_matching():
    key = candidates.episode_key(JAPDUB)
    assert key is not None
    assert candidates.episode_key(GERJAPDUB) == key
    assert candidates.episode_key("Re Zero kara Hajimeru Isekai Seikatsu S4 E17.mkv") == key
    assert candidates.episode_key(E18) != key
    assert candidates.episode_key(f"{SHOW} S3 E17.mkv") != key
    assert candidates.episode_key("Tensei Shitara Ken Deshita 2nd Season - 01.mkv").season == 2

    underscored = "ReZero_kara_Hajimeru_Isekai_Seikatsu_S4_E17.mkv"
    assert candidates.episode_key(underscored) == key
    assert candidates._prefilter(key, underscored)

    movie = candidates.episode_key("Movie Title (2020).mkv")
    assert movie is not None
    assert movie.episode is None
    assert candidates.episode_key("[Grp] Movie Title [1080p].mkv") == movie
    assert candidates.episode_key("Movie Title - 01.mkv") != movie
    # A title of only a season marker folds to an empty series, which would match every show.
    assert candidates.episode_key("2nd Season - 01.mkv") is None


def test_special_episode_keys():
    f = "[Grp] Frieren - "
    key = candidates.episode_key

    assert key(f + "SP01.mkv") != key(f + "01.mkv")
    assert key(f + "SP01.mkv") == key("Frieren - Special 01 [1080p].mkv")
    assert key(f + "NCED 02.mkv") == key("[Other] Frieren - NCED 02 [1080p].mkv")
    for other in ("NCED 01.mkv", "NCOP.mkv", "02.mkv"):
        assert key(f + "NCED 02.mkv") != key(f + other)
    assert key(f + "NCOP.mkv") != key("[Grp] Frieren.mkv")
    assert key(f + "00.mkv") is not None
    assert key(f + "00.mkv") == key("Frieren - 00 [720p].mkv")
    assert key(f + "12.5.mkv") != key(f + "00.mkv")
    assert key(f + "12.5.mkv") != key(f + "NCOP.mkv")
    assert key(f + "OVA 2.mkv") != key(f + "02.mkv")
    assert key(f + "SP.mkv") != key(f + "SP01.mkv")
    assert key(f + "03 (NCOP).mkv") == key(f + "03.mkv")


def test_episode_candidates_route(tmp_path, monkeypatch):
    media = tmp_path / "media"
    downloads = media / "downloads"
    other = media / "other"
    downloads.mkdir(parents=True)
    other.mkdir()
    (other / GERJAPDUB).touch()
    (other / E18).touch()
    (downloads / CR).touch()
    (downloads / f".{CR}.incomplete").write_text(f"/r/{CR}\n")
    config.write_media_directories([str(media)])
    monkeypatch.setenv("FTP_DOWNLOAD_DIR", str(downloads))

    queries = []
    search_result = {
        "ok": True,
        "results": [
            {"name": name, "path": f"/r/{name}", "source": "sftp"}
            for name in (E18, GERJAPDUB, JAPDUB, f"{SHOW} S4 E17.nfo")
        ],
    }

    def fake_search(q):
        queries.append(q)
        return search_result

    monkeypatch.setattr(sftp_search, "unified_search", fake_search)
    app = Flask(__name__)
    candidates.register_episode_candidates(app)
    client = app.test_client()

    res = client.get("/api/media/episode-candidates", query_string={"name": f"some/dir/{JAPDUB}"})
    assert res.status_code == 200
    assert res.json == {
        "ok": True,
        "name": JAPDUB,
        "query": f"{SHOW} S4 E17",
        "candidates": [
            {
                "name": JAPDUB,
                "exact": True,
                "local": False,
                "partial": False,
                "remote_path": f"/r/{JAPDUB}",
            },
            {
                "name": GERJAPDUB,
                "exact": False,
                "local": True,
                "partial": False,
                "remote_path": f"/r/{GERJAPDUB}",
            },
            {"name": CR, "exact": False, "local": True, "partial": True, "remote_path": f"/r/{CR}"},
        ],
        "remote_error": None,
    }
    assert queries == [f"{SHOW} S4 E17"]

    res = client.get("/api/media/episode-candidates")
    assert res.status_code == 400
    assert res.json == {"ok": False, "error": "name_required"}

    search_result = {
        "ok": False,
        "error": "not_configured",
        "message": "Set searchScript",
        "results": [],
    }
    res = client.get("/api/media/episode-candidates", query_string={"name": JAPDUB})
    assert res.json["remote_error"] == "Set searchScript"
    assert res.json["candidates"] == [
        {"name": GERJAPDUB, "exact": False, "local": True, "partial": False, "remote_path": None},
        {"name": CR, "exact": False, "local": True, "partial": True, "remote_path": f"/r/{CR}"},
    ]


def _media_setup(tmp_path, monkeypatch, roots, hits=(), download_root=None):
    """Media roots in config order, downloads in `download_root` (default: the first root),
    and a fixed remote search."""
    for root in roots:
        root.mkdir(parents=True)
    downloads = (download_root or roots[0]) / "downloads"
    downloads.mkdir()
    config.write_media_directories([str(r) for r in roots])
    monkeypatch.setenv("FTP_DOWNLOAD_DIR", str(downloads))
    results = [{"name": name, "path": f"/r/{name}", "source": "sftp"} for name in hits]
    monkeypatch.setattr(sftp_search, "unified_search", lambda q: {"ok": True, "results": results})
    return downloads


def _flags(payload):
    return [(c["name"], c["exact"], c["local"], c["partial"]) for c in payload["candidates"]]


@pytest.mark.parametrize("partial_root_first", [True, False])
def test_complete_copy_wins_over_partial_of_same_name(tmp_path, monkeypatch, partial_root_first):
    partial_root, complete_root = tmp_path / "partial", tmp_path / "complete"
    roots = [partial_root, complete_root] if partial_root_first else [complete_root, partial_root]
    downloads = _media_setup(tmp_path, monkeypatch, roots, download_root=partial_root)
    (downloads / GERJAPDUB).touch()
    (downloads / f".{GERJAPDUB}.incomplete").write_text(f"/r/{GERJAPDUB}\n")
    (complete_root / GERJAPDUB).touch()

    assert _flags(candidates.find_episode_candidates(JAPDUB)) == [(GERJAPDUB, False, True, False)]


def test_other_shows_parts_and_episodes_are_excluded(tmp_path, monkeypatch):
    aot = "Shingeki no Kyojin The Final Season Part 2 - 05.mkv"
    aot_release = "[Grp] Shingeki no Kyojin The Final Season Part 2 - 05 [1080p].mkv"
    hits = (
        "Kaguya-sama S4 E17.mkv",
        "Shingeki no Kyojin The Final Season Part 1 - 05.mkv",
        "Shingeki no Kyojin The Final Season Part 2 - 06.mkv",
        aot_release,
    )
    _media_setup(tmp_path, monkeypatch, [tmp_path / "media"], hits)

    assert _flags(candidates.find_episode_candidates(JAPDUB)) == []
    assert _flags(candidates.find_episode_candidates(aot)) == [(aot_release, False, False, False)]


def test_url_encoded_entry_is_matched_by_its_decoded_name(tmp_path, monkeypatch):
    media = tmp_path / "media"
    _media_setup(tmp_path, monkeypatch, [media], hits=(JAPDUB,))
    (media / JAPDUB).touch()

    payload = candidates.find_episode_candidates(f"https://example.org/d/{quote(JAPDUB)}")

    assert _flags(payload) == [(JAPDUB, True, True, False)]


def test_exact_local_file_is_matched_case_insensitively(tmp_path, monkeypatch):
    media = tmp_path / "media"
    _media_setup(tmp_path, monkeypatch, [media], hits=(JAPDUB,))
    (media / JAPDUB).touch()

    payload = candidates.find_episode_candidates(JAPDUB.lower())

    assert _flags(payload) == [(JAPDUB, True, True, False)]
    assert payload["candidates"][0]["remote_path"] == f"/r/{JAPDUB}"


def test_walk_keeps_symlinked_files_and_skips_hidden_and_symlinked_dirs(tmp_path, monkeypatch):
    media, outside = tmp_path / "media", tmp_path / "outside"
    outside.mkdir()
    _media_setup(tmp_path, monkeypatch, [media])
    (outside / GERJAPDUB).touch()
    (outside / CR).touch()
    (media / GERJAPDUB).symlink_to(outside / GERJAPDUB)
    (media / "linked").symlink_to(outside, target_is_directory=True)
    (media / ".hidden").mkdir()
    (media / ".hidden" / JAPDUB).touch()
    (media / f".{E18}").touch()

    assert _flags(candidates.find_episode_candidates(JAPDUB)) == [(GERJAPDUB, False, True, False)]


def test_parser_unavailable(monkeypatch):
    monkeypatch.setattr(candidates.parse, "ANIPARSE_AVAILABLE", False)

    assert candidates.find_episode_candidates(JAPDUB) == {
        "ok": False,
        "error": "parser_unavailable",
    }


def test_entry_without_episode_is_searched_by_show_title(tmp_path, monkeypatch):
    movie = "[Grp] Kimi no Na wa (2016) [1080p].mkv"
    other_release = "Kimi no Na wa [BD 720p].mkv"
    hits = (other_release, "Kimi no Na wa - 01.mkv", "Tenki no Ko [1080p].mkv")
    _media_setup(tmp_path, monkeypatch, [tmp_path / "media"], hits)
    queries = []
    search = sftp_search.unified_search
    monkeypatch.setattr(sftp_search, "unified_search", lambda q: queries.append(q) or search(q))

    payload = candidates.find_episode_candidates(movie)

    assert queries == ["Kimi no Na wa"]
    assert payload["query"] == "Kimi no Na wa"
    assert _flags(payload) == [(other_release, False, False, False)]


def test_special_is_searched_by_name_and_matches_only_itself(tmp_path, monkeypatch):
    f = "[Grp] Frieren - "
    entry = f + "NCED 02.mkv"
    same = "[Other] Frieren - NCED 02 [1080p].mkv"
    hits = (same, f + "NCED 01.mkv", f + "NCOP.mkv", f + "02.mkv", "[Grp] Frieren.mkv")
    _media_setup(tmp_path, monkeypatch, [tmp_path / "media"], hits)
    queries = []
    search = sftp_search.unified_search
    monkeypatch.setattr(sftp_search, "unified_search", lambda q: queries.append(q) or search(q))

    payload = candidates.find_episode_candidates(entry)

    assert queries == ["Frieren - NCED 02"]
    assert payload["query"] == "Frieren - NCED 02"
    assert _flags(payload) == [(same, False, False, False)]


def test_entry_without_show_title_matches_exact_file_name(tmp_path, monkeypatch):
    name = "[1080p].mkv"
    media = tmp_path / "media"
    _media_setup(tmp_path, monkeypatch, [media], hits=(name.upper(), "[720p].mkv"))
    (media / "[720p].mkv").touch()

    payload = candidates.find_episode_candidates(name)

    assert payload["query"] == name
    assert _flags(payload) == [(name.upper(), True, False, False)]


def test_repeated_requests_list_the_root_once(tmp_path, monkeypatch):
    media = tmp_path / "media"
    _media_setup(tmp_path, monkeypatch, [media])
    (media / GERJAPDUB).touch()
    root = str(media.resolve())
    listings = []
    real_scandir = os.scandir

    def scandir(path="."):
        if str(path) == root:
            listings.append(path)
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", scandir)
    app = Flask(__name__)
    candidates.register_episode_candidates(app)
    client = app.test_client()

    for _ in range(2):
        res = client.get("/api/media/episode-candidates", query_string={"name": JAPDUB})
        assert [c["name"] for c in res.json["candidates"]] == [GERJAPDUB]
    assert len(listings) == 1, listings


def test_local_file_is_matched_by_its_rewritten_name(tmp_path, monkeypatch):
    media = tmp_path / "media"
    _media_setup(tmp_path, monkeypatch, [media])
    (media / "ES 05 [x].mkv").touch()

    assert _flags(candidates.find_episode_candidates("Example Show 05.mkv")) == []

    name_rules.install([r"s/^ES /Example Show /"])

    assert _flags(candidates.find_episode_candidates("Example Show 05.mkv")) == [
        ("ES 05 [x].mkv", False, True, False)
    ]

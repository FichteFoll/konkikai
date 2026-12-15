"""Configured series titles: storage, revisions and their effect on aniparse."""

from __future__ import annotations

from pathlib import Path

import pytest
import tomlkit

from konkikai.media import parse, series_titles

BEYBLADE_NAME = "[Hoshi] Beyblade X 55 - Advance Bey Time Shift v4.mkv"


@pytest.fixture
def toml(tmp_path: Path, monkeypatch) -> Path:
    path = tmp_path / "config.toml"
    path.write_text('[media]\nseries_titles = ["Beyblade X"]\n', encoding="utf-8")
    monkeypatch.setenv("KONKIKAI_CONFIG", str(path))
    return path


def _stored_titles(path: Path) -> list[str]:
    return list(tomlkit.parse(path.read_text(encoding="utf-8"))["media"]["series_titles"])


def test_save_stores_and_installs_the_cleaned_titles(toml: Path):
    rev = series_titles.revision()

    assert series_titles.save([" Mob Psycho 100 ", "", "Beyblade X"]) == [
        "Mob Psycho 100",
        "Beyblade X",
    ]

    assert _stored_titles(toml) == ["Mob Psycho 100", "Beyblade X"]
    assert series_titles.configured()[1] == ("Mob Psycho 100", "Beyblade X")
    assert series_titles.revision() > rev


def test_save_rejects_an_invalid_title_and_writes_nothing(toml: Path):
    before = toml.read_bytes()
    state = series_titles.configured()

    with pytest.raises(ValueError, match=r"^series title 2: a title must not contain line breaks$"):
        series_titles.save(["ok", "", "a\nb"])

    assert toml.read_bytes() == before
    assert series_titles.configured() == state


@pytest.mark.parametrize(
    ("title", "message"),
    [
        ("  ", "empty title"),
        ("a\rb", "a title must not contain line breaks"),
        ("x" * (series_titles.MAX_TITLE_LENGTH + 1), "a title must have at most 200 characters"),
    ],
)
def test_validate_rejects(title: str, message: str):
    with pytest.raises(ValueError, match=f"^{message}$"):
        series_titles.validate(title)


def test_validate_strips():
    assert series_titles.validate("  Beyblade X ") == "Beyblade X"


def test_add_appends_to_the_file_and_raises_the_revision(toml: Path):
    rev = series_titles.revision()

    assert series_titles.add(" Mob Psycho 100 ") == (["Beyblade X", "Mob Psycho 100"], True)

    assert _stored_titles(toml) == ["Beyblade X", "Mob Psycho 100"]
    assert series_titles.configured()[1] == ("Beyblade X", "Mob Psycho 100")
    assert series_titles.revision() > rev


def test_add_keeps_titles_added_to_the_file_by_hand(toml: Path):
    series_titles.revision()
    toml.write_text('[media]\nseries_titles = ["Beyblade X", "Hand Edited"]\n', encoding="utf-8")

    titles, added = series_titles.add("Mob Psycho 100")

    assert added is True
    assert titles == ["Beyblade X", "Hand Edited", "Mob Psycho 100"]
    assert _stored_titles(toml) == titles


def test_add_ignores_a_case_insensitive_duplicate(toml: Path):
    before = toml.read_bytes()
    mtime = toml.stat().st_mtime_ns
    rev = series_titles.revision()

    assert series_titles.add("BEYBLADE x") == (["Beyblade X"], False)

    assert toml.read_bytes() == before
    assert toml.stat().st_mtime_ns == mtime
    assert series_titles.revision() == rev


def test_add_drops_invalid_hand_edited_titles_instead_of_failing(toml: Path):
    toml.write_text('[media]\nseries_titles = ["Beyblade X", "a\\nb"]\n', encoding="utf-8")

    assert series_titles.add("Mob Psycho 100") == (["Beyblade X", "Mob Psycho 100"], True)

    assert _stored_titles(toml) == ["Beyblade X", "Mob Psycho 100"]
    assert series_titles.configured()[1] == ("Beyblade X", "Mob Psycho 100")


def test_a_duplicate_add_installs_titles_added_to_the_file_by_hand(toml: Path):
    rev = series_titles.revision()
    toml.write_text(
        '[media]\nseries_titles = ["Beyblade X", " Mob Psycho 100 "]\n', encoding="utf-8"
    )
    before = toml.read_bytes()

    assert series_titles.add("mob psycho 100") == (["Beyblade X", "Mob Psycho 100"], False)

    assert toml.read_bytes() == before
    assert series_titles.configured()[1] == ("Beyblade X", "Mob Psycho 100")
    assert series_titles.revision() > rev


def test_add_rejects_an_invalid_title(toml: Path):
    before = toml.read_bytes()

    with pytest.raises(ValueError, match=r"^empty title$"):
        series_titles.add(" ")

    assert toml.read_bytes() == before


def test_titles_are_loaded_from_the_config_skipping_invalid_ones(toml: Path):
    toml.write_text(
        '[media]\nseries_titles = [" Beyblade X ", "a\\nb", "beyblade x", "Mob Psycho 100"]\n',
        encoding="utf-8",
    )

    assert series_titles.configured()[1] == ("Beyblade X", "Mob Psycho 100")


aniparse_required = pytest.mark.skipif(
    not parse.ANIPARSE_AVAILABLE, reason="aniparse not installed"
)


@aniparse_required
def test_configured_titles_reach_aniparse():
    series_titles.install([])
    assert parse.episode_number(BEYBLADE_NAME) is None

    series_titles.install(["Beyblade X"])

    assert parse.episode_number(BEYBLADE_NAME) == 55
    parsed = parse._parse_cached(BEYBLADE_NAME)
    assert parsed is not None
    assert parsed["series"][0]["title"] == "Beyblade X"


def test_parse_revision_grows_when_the_titles_change():
    rev = parse.revision()

    series_titles.install(["Beyblade X"])

    assert parse.revision() > rev

"""File name rules: parsing, applying, storing and lazy loading."""

from __future__ import annotations

import logging

import pytest

from konkikai import config
from konkikai.media import name_rules

EXAMPLE_RULE = r"s/^(Example Show) (\d+) - .*?(v\d+)?\.mkv$/$1 - $2$3.mkv/"


def _rewrite(rule: str, name: str) -> str:
    return name_rules.parse_rule(rule).apply(name)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Example Show 05 - The Long Night.mkv", "Example Show - 05.mkv"),
        ("Example Show 12 - Open Water v2.mkv", "Example Show - 12v2.mkv"),
        ("Other Show 05 - Title.mkv", "Other Show 05 - Title.mkv"),
    ],
)
def test_example_rule(name: str, expected: str):
    assert _rewrite(EXAMPLE_RULE, name) == expected


@pytest.mark.parametrize(
    ("rule", "name", "expected"),
    [
        ("s/a/b/", "aaa", "baa"),
        ("s/a/b/g", "aaa", "bbb"),
        ("s/a/b/i", "A", "b"),
        ("s/a/b/gi", "aAa", "bbb"),
        (r"s/(?P<ep>\d+)/<${ep}>/", "x 05", "x <05>"),
        (r"s/(\d)/${1}0/", "5", "50"),
        ("s/a/$$/", "a", "$"),
        (r"s/a/\n/", "a", "\\n"),
        (r"s/a/x\/y/", "a", "x/y"),
        ("s|a/b|c|", "a/b", "c"),
        (r"s/a\/b/c/", "a/b", "c"),
        (r"s/\d+/[$0]/", "ep 12", "ep [12]"),
        (r"s/\d+/[${0}]/", "ep 12", "ep [12]"),
        (r"s/a\\/b/", "xa\\y", "xby"),
        (r"s/(a)|(b)/[$2]/", "a", "[]"),
    ],
)
def test_substitution(rule: str, name: str, expected: str):
    assert _rewrite(rule, name) == expected


def test_rule_keeps_its_source():
    assert name_rules.parse_rule(EXAMPLE_RULE).source == EXAMPLE_RULE


@pytest.mark.parametrize(
    ("rule", "reason"),
    [
        ("x/a/b/", 'unknown rule type "x"'),
        ("", "empty"),
        ("s", "delimiter"),
        ("s a b ", "delimiter"),
        ("sabac", "delimiter"),
        (r"s\a\b\\", "delimiter"),
        ("s/a/b", "delimiters"),
        ("s/a/b/c/", "delimiters"),
        ("s/(/x/", "pattern"),
        ("s/a/b/q", 'flag "q"'),
        ("s/a/b/gg", 'flag "g"'),
        ("s/a/$1/", "group"),
        ("s/(?P<x>a)/${y}/", "group"),
        ("s/a/b$/", r"\$"),
        ("s/a/$x/", r"\$"),
        ("s/a/${}/", r"\$\{\}"),
        ("s/a/${1/", "unclosed"),
        ("s/a/${a-b}/", "a-b"),
        ("s/a/b\nc/", "line break"),
    ],
)
def test_rejected_rules(rule: str, reason: str):
    with pytest.raises(ValueError, match=reason):
        name_rules.parse_rule(rule)


def test_compile_rules_names_the_rule_number():
    with pytest.raises(ValueError, match=r"^file name rule 2: "):
        name_rules.compile_rules(["s/a/b/", "s/(/x/"])


def test_rules_apply_in_order():
    name_rules.install(["s/a/b/", "s/b/c/"])
    assert name_rules.apply("a") == "c"


def test_apply_without_rules_returns_the_name():
    assert name_rules.apply("Example Show 05 - Title.mkv") == "Example Show 05 - Title.mkv"


def test_install_bumps_the_revision_and_applies_at_once():
    before = name_rules.revision()
    name_rules.install(["s/a/b/"])
    assert name_rules.apply("a") == "b"
    assert name_rules.revision() > before

    second = name_rules.revision()
    name_rules.install(["s/a/c/"])
    assert name_rules.apply("a") == "c"
    assert name_rules.revision() > second


def test_install_rejects_invalid_rules():
    name_rules.install(["s/a/b/"])
    before = name_rules.revision()
    with pytest.raises(ValueError, match="file name rule 1"):
        name_rules.install(["s/(/x/"])
    assert name_rules.revision() == before
    assert name_rules.apply("a") == "b"


def test_save_stores_cleaned_rules_and_applies_them():
    before = name_rules.revision()
    stored = name_rules.save([" s/a/b/ ", "", "s/b/c/g"])
    assert stored == ["s/a/b/", "s/b/c/g"]
    assert config.read_name_rules() == ["s/a/b/", "s/b/c/g"]
    assert name_rules.revision() > before
    assert name_rules.apply("ab") == "cc"


def test_save_rejects_an_invalid_rule_and_writes_nothing():
    name_rules.save(["s/a/b/"])
    path = config.config_path()
    text = path.read_text(encoding="utf-8")
    before = name_rules.revision()

    with pytest.raises(ValueError, match="file name rule 2"):
        name_rules.save(["s/a/c/", "", "s/(/x/"])

    assert path.read_text(encoding="utf-8") == text
    assert name_rules.revision() == before
    assert name_rules.apply("a") == "b"


def _write_config(text: str) -> None:
    path = config.config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_apply_loads_rules_lazily_and_skips_invalid_ones(caplog):
    _write_config('[media]\nname_rules = ["s/a/b/", "s/(/x/", " ", "s/b/c/"]\n')
    with caplog.at_level(logging.WARNING, logger=name_rules.__name__):
        assert name_rules.apply("a") == "c"
    assert any("s/(/x/" in r.getMessage() for r in caplog.records)


def test_revision_loads_the_rules_so_applying_them_keeps_it():
    _write_config('[media]\nname_rules = ["s/a/b/"]\n')
    rev = name_rules.revision()
    assert name_rules.apply("a") == "b"
    assert name_rules.revision() == rev


def test_revision_starts_at_the_clock_below_2_53():
    # A restart is a change to clients that remember the old process's revision.
    assert 1_700_000_000_000 < name_rules.revision() < 2**53


@pytest.mark.parametrize(
    "text",
    ['[media\nname_rules = ["s/a/b/"]\n', '[media]\nname_rules = "s/a/b/"\n'],
    ids=["invalid-toml", "wrong-type"],
)
def test_broken_config_means_no_rules(text: str):
    _write_config(text)
    assert name_rules.apply("a") == "a"


def test_unreadable_config_means_no_rules():
    config.config_path().mkdir(parents=True)
    assert name_rules.apply("a") == "a"

"""Syncplay's same-file rules in ``file_match``."""

import hashlib

from konkikai.syncplay.file_match import (
    HIDDEN_FILENAME,
    same_duration,
    same_filename,
    same_filesize,
)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def test_names_ignore_case_and_separators():
    assert same_filename("[Grp] Show - 01 (1080p).mkv", "grp_show_01_1080p.MKV")
    assert not same_filename("Show - 01.mkv", "Show - 02.mkv")


def test_names_match_their_hash_and_the_hidden_name():
    assert same_filename("Show - 01.mkv", _hash("Show01mkv"))
    assert same_filename(HIDDEN_FILENAME, "Show - 01.mkv")


def test_sizes_match_their_hash_and_unknown_sizes():
    assert same_filesize(1234, 1234)
    assert not same_filesize(1234, 1235)
    assert same_filesize(1234, _hash("1234"))
    assert same_filesize(0, 1234)
    assert same_filesize(None, 1234)


def test_durations_match_within_syncplays_threshold():
    assert same_duration(1420.0, 1422.4)
    assert not same_duration(1420.0, 1422.6)
    assert same_duration(None, 1420.0)

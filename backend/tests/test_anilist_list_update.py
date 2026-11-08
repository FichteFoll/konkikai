"""Tests of the AniList list update rules shared by every progress write."""

from __future__ import annotations

from datetime import date

import pytest

from playerctl_web.anilist.list_update import (
    CHOICES,
    CLEARED_DATE,
    EpisodeBeyondTotal,
    choice_accepted,
    choices_for,
    fuzzy_date,
    needs_choice,
    plan_list_update,
    plan_list_writes,
)

TODAY = date(2026, 11, 8)
TODAY_FUZZY = {"year": 2026, "month": 11, "day": 8}


def _entry(status: str, progress: int, **extra) -> dict:
    return {"status": status, "progress": progress, **extra}


def test_fuzzy_date_splits_the_day():
    assert fuzzy_date(TODAY) == TODAY_FUZZY


def test_choice_names_are_fixed():
    assert CHOICES == ("keep_dates", "restart", "rewatch")


def test_middle_episode_only_writes_progress_and_status():
    plan = plan_list_update(_entry("CURRENT", 3), 4, total=12, today=TODAY)

    assert plan == {"progress": 4, "status": "CURRENT"}


@pytest.mark.parametrize("entry", [None, _entry("PLANNING", 0)], ids=["no_entry", "planning"])
def test_first_episode_from_zero_starts_watching(entry):
    plan = plan_list_update(entry, 1, total=12, today=TODAY)

    assert plan == {"progress": 1, "status": "CURRENT", "startedAt": TODAY_FUZZY}


def test_final_episode_completes_with_end_date():
    plan = plan_list_update(_entry("CURRENT", 11), 12, total=12, today=TODAY)

    assert plan == {"progress": 12, "status": "COMPLETED", "completedAt": TODAY_FUZZY}


def test_one_episode_show_gets_both_dates():
    plan = plan_list_update(_entry("PLANNING", 0), 1, total=1, today=TODAY)

    assert plan == {
        "progress": 1,
        "status": "COMPLETED",
        "startedAt": TODAY_FUZZY,
        "completedAt": TODAY_FUZZY,
    }


@pytest.mark.parametrize(
    ("entry", "expected_repeat"),
    [(_entry("REPEATING", 11, repeat=2), 3), (_entry("REPEATING", 11), 1)],
    ids=["with_repeat", "repeat_missing"],
)
def test_repeating_final_episode_counts_the_rewatch_and_keeps_dates(entry, expected_repeat):
    plan = plan_list_update(entry, 12, total=12, today=TODAY)

    assert plan == {"progress": 12, "status": "COMPLETED", "repeat": expected_repeat}


def test_repeating_first_episode_keeps_the_start_date():
    plan = plan_list_update(_entry("REPEATING", 0), 1, total=12, today=TODAY)

    assert plan == {"progress": 1, "status": "REPEATING"}


def test_dropped_first_episode_from_zero_starts_watching():
    plan = plan_list_update(_entry("DROPPED", 0), 1, total=12, today=TODAY)

    assert plan == {"progress": 1, "status": "CURRENT", "startedAt": TODAY_FUZZY}


def test_dropped_middle_episode_stays_dropped():
    plan = plan_list_update(_entry("DROPPED", 3), 4, total=12, today=TODAY)

    assert plan == {"progress": 4, "status": "DROPPED"}


def test_rewatching_a_completed_one_episode_show_completes_the_rewatch():
    entry = _entry("COMPLETED", 1, repeat=1)

    plan = plan_list_update(entry, 1, total=1, today=TODAY, choice="rewatch")

    assert plan == {"progress": 1, "status": "COMPLETED", "repeat": 2}


def test_lowering_a_completed_entry_makes_it_current():
    plan = plan_list_update(_entry("COMPLETED", 12), 5, total=12, today=TODAY)

    assert plan == {"progress": 5, "status": "CURRENT"}


def test_keep_dates_on_a_completed_entry_only_resets_progress():
    entry = _entry("COMPLETED", 12)

    plan = plan_list_update(entry, 1, total=12, today=TODAY, choice="keep_dates")

    assert plan == {"progress": 1, "status": "CURRENT"}


def test_restart_sets_a_new_start_date_and_clears_the_end_date():
    entry = _entry("COMPLETED", 12)

    plan = plan_list_update(entry, 1, total=12, today=TODAY, choice="restart")

    assert plan == {
        "progress": 1,
        "status": "CURRENT",
        "startedAt": TODAY_FUZZY,
        "completedAt": CLEARED_DATE,
    }


def test_rewatch_sets_repeating_and_keeps_dates():
    entry = _entry("COMPLETED", 12)

    plan = plan_list_update(entry, 1, total=12, today=TODAY, choice="rewatch")

    assert plan == {"progress": 1, "status": "REPEATING"}


def test_episode_beyond_total_is_rejected():
    with pytest.raises(EpisodeBeyondTotal):
        plan_list_update(_entry("CURRENT", 11), 13, total=12, today=TODAY)


def test_unknown_total_never_completes():
    plan = plan_list_update(_entry("CURRENT", 11), 13, total=None, today=TODAY)

    assert plan == {"progress": 13, "status": "CURRENT"}


@pytest.mark.parametrize(
    ("entry", "episode", "expected"),
    [
        (None, 1, False),
        (_entry("PLANNING", 0), 1, False),
        (_entry("CURRENT", 3), 1, True),
        (_entry("COMPLETED", 12), 1, True),
        (_entry("COMPLETED", 0), 1, True),
        (_entry("COMPLETED", 12), 5, False),
        (_entry("CURRENT", 3), 4, False),
    ],
)
def test_needs_choice(entry, episode, expected):
    assert needs_choice(entry, episode) is expected


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        (None, ["keep_dates", "restart"]),
        (_entry("CURRENT", 3), ["keep_dates", "restart"]),
        (_entry("REPEATING", 3), ["keep_dates", "restart"]),
        (_entry("COMPLETED", 12), ["keep_dates", "restart", "rewatch"]),
    ],
)
def test_choices_for(entry, expected):
    assert choices_for(entry) == expected


_REWATCH_START = {"progress": 0, "status": "REPEATING"}


@pytest.mark.parametrize(
    ("entry", "total", "choice", "expected"),
    [
        (
            _entry("COMPLETED", 1, repeat=2),
            1,
            None,
            [_REWATCH_START, {"progress": 1, "status": "COMPLETED", "repeat": 3}],
        ),
        (
            _entry("COMPLETED", 0),
            1,
            None,
            [_REWATCH_START, {"progress": 1, "status": "COMPLETED", "repeat": 1}],
        ),
        (
            _entry("COMPLETED", 0),
            1,
            "rewatch",
            [_REWATCH_START, {"progress": 1, "status": "COMPLETED", "repeat": 1}],
        ),
        (
            _entry("REPEATING", 1),
            1,
            None,
            [_REWATCH_START, {"progress": 1, "status": "COMPLETED", "repeat": 1}],
        ),
        (
            _entry("REPEATING", 0),
            1,
            None,
            [{"progress": 1, "status": "COMPLETED", "repeat": 1}],
        ),
        (
            _entry("PLANNING", 0),
            1,
            None,
            [
                {
                    "progress": 1,
                    "status": "COMPLETED",
                    "startedAt": TODAY_FUZZY,
                    "completedAt": TODAY_FUZZY,
                }
            ],
        ),
        (
            _entry("COMPLETED", 12),
            12,
            "rewatch",
            [{"progress": 1, "status": "REPEATING"}],
        ),
    ],
)
def test_plan_list_writes(entry, total, choice, expected):
    writes = plan_list_writes(entry, 1, total=total, today=TODAY, choice=choice)

    assert writes == expected


@pytest.mark.parametrize(
    ("entry", "episode", "total", "expected"),
    [
        (_entry("COMPLETED", 1), 1, 1, False),
        (_entry("REPEATING", 1), 1, 1, False),
        (_entry("CURRENT", 1), 1, 1, True),
    ],
)
def test_needs_choice_for_movies(entry, episode, total, expected):
    assert needs_choice(entry, episode, total=total) is expected


@pytest.mark.parametrize(
    ("entry", "episode", "total", "choice", "expected"),
    [
        (_entry("COMPLETED", 1), 1, 1, None, True),
        (_entry("COMPLETED", 1), 1, 1, "rewatch", True),
        (_entry("COMPLETED", 1), 1, 1, "keep_dates", False),
        (_entry("COMPLETED", 1), 1, 1, "restart", False),
        (_entry("COMPLETED", 12), 1, 12, None, False),
        (_entry("COMPLETED", 12), 1, 12, "rewatch", True),
        (_entry("CURRENT", 3), 5, 12, "restart", False),
        (_entry("CURRENT", 3), 5, 12, None, True),
    ],
)
def test_choice_accepted(entry, episode, total, choice, expected):
    assert choice_accepted(entry, episode, choice, total=total) is expected

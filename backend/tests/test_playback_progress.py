from __future__ import annotations

import pytest

from konkikai.playback_progress import PlayedTime, threshold_met


@pytest.mark.parametrize(
    ("position", "played", "duration", "expected"),
    [
        (50.0, 25.0, 100.0, True),
        (100.0, 100.0, 100.0, True),
        (49.9, 25.0, 100.0, False),
        (50.0, 24.9, 100.0, False),
        (50.0, 25.0, 0.0, False),
        (None, 25.0, 100.0, False),
    ],
)
def test_threshold_met(position, played, duration, expected):
    assert threshold_met(position, played, duration, 50.0, 25.0) is expected


def test_threshold_met_uses_the_given_shares():
    assert threshold_met(10.0, 5.0, 100.0, 10.0, 5.0) is True
    assert threshold_met(10.0, 5.0, 100.0, 11.0, 5.0) is False


def test_first_sighting_restarts():
    time = PlayedTime()

    assert time.observe("a.mkv", True, 10.0) is None
    assert time.restarted is True
    assert time.source == "a.mkv"
    assert time.played == 0.0


def test_accumulates_per_tick():
    time = PlayedTime()
    time.observe("a.mkv", True, 10.0)

    assert time.observe("a.mkv", True, 12.0) == 2.0
    assert time.restarted is False
    assert time.observe("a.mkv", True, 13.5) == 3.5


def test_caps_a_tick_at_max_step():
    time = PlayedTime()
    time.observe("a.mkv", True, 0.0)

    assert time.observe("a.mkv", True, 60.0) == PlayedTime.MAX_STEP_S


def test_pause_forgets_the_last_tick():
    time = PlayedTime()
    time.observe("a.mkv", True, 0.0)
    time.observe("a.mkv", True, 2.0)

    assert time.observe("a.mkv", False, 3.0) is None
    assert time.restarted is False
    # Resuming counts nothing for the paused stretch, then ticks again.
    assert time.observe("a.mkv", True, 30.0) == 2.0
    assert time.observe("a.mkv", True, 31.0) == 3.0


def test_pause_after_first_sighting_is_no_restart():
    time = PlayedTime()
    time.observe("a.mkv", True, 0.0)

    assert time.observe("a.mkv", False, 1.0) is None
    assert time.restarted is False


def test_no_source_forgets_the_last_tick():
    time = PlayedTime()
    time.observe("a.mkv", True, 0.0)

    assert time.observe(None, True, 1.0) is None
    assert time.observe("a.mkv", True, 2.0) == 0.0


def test_new_source_resets():
    time = PlayedTime()
    time.observe("a.mkv", True, 0.0)
    time.observe("a.mkv", True, 3.0)

    assert time.observe("b.mkv", True, 4.0) is None
    assert time.restarted is True
    assert time.played == 0.0
    assert time.observe("b.mkv", True, 5.0) == 1.0


def test_reset_forgets_everything():
    time = PlayedTime()
    time.observe("a.mkv", True, 0.0)
    time.observe("a.mkv", True, 3.0)

    time.reset()

    assert time.source is None
    assert time.played == 0.0
    assert time.observe("a.mkv", True, 4.0) is None
    assert time.restarted is True

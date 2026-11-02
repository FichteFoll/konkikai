from types import SimpleNamespace

import pytest

from playerctl_web.anilist import resolve as anilist_resolve


@pytest.fixture
def clock(monkeypatch):
    """Fresh, full bucket on a fake clock that only advances when told to."""
    clock = SimpleNamespace(now=1000.0, slept=[])
    clock.monotonic = lambda: clock.now
    clock.time = lambda: clock.now
    clock.sleep = clock.slept.append
    monkeypatch.setattr(anilist_resolve, "time", clock)
    monkeypatch.setattr(anilist_resolve, "_rate_per_s", 30 / 60.0)
    monkeypatch.setattr(anilist_resolve, "_rate_tokens", float(anilist_resolve._RATE_BURST))
    monkeypatch.setattr(anilist_resolve, "_rate_refilled_at", clock.now)
    monkeypatch.setattr(anilist_resolve, "_rate_limited_until", 0.0)
    return clock


def _free_turns() -> int:
    n = 0
    while anilist_resolve._wait_turn(max_wait=0):
        n += 1
    return n


def test_bucket_lets_a_burst_through_then_paces(clock):
    assert _free_turns() == anilist_resolve._RATE_BURST
    assert anilist_resolve.next_turn_in() == pytest.approx(2.0)

    assert anilist_resolve._wait_turn(max_wait=5)
    assert clock.slept == [pytest.approx(2.0)]
    # The reserved slot pushes the next caller further back.
    assert anilist_resolve.next_turn_in() == pytest.approx(4.0)


def test_bucket_refills_at_the_advertised_limit(clock):
    anilist_resolve._note_rate_headers({"X-RateLimit-Limit": "90", "X-RateLimit-Remaining": "80"})
    _free_turns()

    clock.now += 2.0
    assert _free_turns() == 3


def test_remaining_count_clamps_the_bucket(clock):
    anilist_resolve._note_rate_headers({"X-RateLimit-Limit": "30", "X-RateLimit-Remaining": "2"})

    assert _free_turns() == 2


def test_exhausted_remaining_count_pauses_until_reset(clock):
    anilist_resolve._note_rate_headers(
        {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(clock.now + 40)}
    )

    assert anilist_resolve.rate_limited_remaining() == pytest.approx(40)
    assert _free_turns() == 0


def test_rate_limit_pauses_refill_until_the_cooldown_ends(clock):
    anilist_resolve._note_rate_limit(30)
    assert anilist_resolve.is_rate_limited()

    clock.now += 30
    assert not anilist_resolve.is_rate_limited()
    assert _free_turns() == 0

    clock.now += 4
    assert _free_turns() == 2


def test_retry_after_prefers_the_header_over_the_reset_time(clock):
    assert anilist_resolve._retry_after({"Retry-After": "12", "X-RateLimit-Reset": "0"}) == 12
    assert anilist_resolve._retry_after({"X-RateLimit-Reset": str(clock.now + 7)}) == 7
    assert anilist_resolve._retry_after({}) is None

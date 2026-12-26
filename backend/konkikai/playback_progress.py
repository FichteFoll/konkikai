"""
Played time and progress rule of the current item.

Shared by the AniList watch tracker and the sub-playlists' played rule:
both take the same playback snapshot, accumulate really played time
with :class:`PlayedTime` and test it with :func:`threshold_met`.
"""

from __future__ import annotations

import contextlib


def playback_snapshot() -> tuple[str | None, bool, float, float | None]:
    """Return (source_path, is_playing, duration_seconds, position_seconds).

    The position is ``None`` when no source reports it.
    """
    source: str | None = None
    paused: bool | None = None
    duration = 0.0
    position: float | None = None

    # 1) Syncplay current item + playhead
    try:
        from konkikai import syncplay_connection as sc

        if sc is not None:
            item = sc.get_current_item()
            if item:
                source = str(item)
            try:
                sc_pos, sc_paused = sc.get_playhead()
                position = float(sc_pos)
                paused = bool(sc_paused)
            except Exception:
                pass
            with contextlib.suppress(Exception):
                duration = float(sc.get_duration() or 0.0)
    except Exception:
        pass

    # 2) mpv IPC — authoritative pause/path/duration/position when available
    try:
        from konkikai.mpv import client as mpv_client

        client = mpv_client.get_mpv_client()
        if client.connected:
            mpv_paused = client.get("pause")
            if mpv_paused is not None:
                paused = bool(mpv_paused)
            pdata = client.get("path")
            if isinstance(pdata, str) and pdata.strip():
                source = pdata.strip()
            d = client.get("duration")
            if d is not None:
                duration = float(d)
            pos = client.position()
            if pos is not None:
                position = float(pos)
    except Exception:
        pass

    is_playing = paused is False
    return source, is_playing, duration, position


def threshold_met(
    position: float | None,
    played: float,
    duration: float,
    position_percent: float,
    played_percent: float,
) -> bool:
    """Whether the position and the played time both reach their share of the duration.

    A source without a known duration or position never meets it.
    """
    if duration <= 0 or position is None:
        return False
    return (
        position >= duration * position_percent / 100 and played >= duration * played_percent / 100
    )


class PlayedTime:
    """Really played time of one source, from the monotonic clock of the ticks.

    Not thread-safe: callers serialize ``observe`` themselves.
    """

    # Cap per tick so a stalled thread does not dump minutes at once.
    MAX_STEP_S = 5.0

    def __init__(self) -> None:
        self.source: str | None = None
        self.played = 0.0
        self.restarted = False
        self._last_tick: float | None = None

    def reset(self) -> None:
        self.source = None
        self.played = 0.0
        self.restarted = False
        self._last_tick = None

    def forget_tick(self) -> None:
        """Count no time up to the next tick, as after a pause."""
        self._last_tick = None

    def observe(self, source: str | None, playing: bool, now: float) -> float | None:
        """Account the time since the last tick to ``source``.

        Returns the played time of ``source``,
        or ``None`` when nothing plays or ``source`` was just seen for the first time
        (``restarted`` is then true).
        """
        if not source or not playing:
            self._last_tick = None
            self.restarted = False
            return None
        if source != self.source:
            self.source = source
            self.played = 0.0
            self._last_tick = now
            self.restarted = True
            return None
        if self._last_tick is not None:
            self.played += min(self.MAX_STEP_S, now - self._last_tick)
        self._last_tick = now
        self.restarted = False
        return self.played

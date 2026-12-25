"""Detect that the main room played an entry, for the played section of the sub-playlists.

An entry counts as played when the room switches away from it
after this host's mpv met the room's played rule on it
(``SubplaylistManager.played_rule``, kept in ``R_knk``).
The rule is evaluated like the AniList tracker's, with ``PlayedTime`` and ``threshold_met``,
but independent of AniList: it runs whether or not anyone is logged in.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import konkikai
from konkikai.playback_progress import PlayedTime, playback_snapshot, threshold_met
from konkikai.subplaylists.entries import entry_key

if TYPE_CHECKING:
    from konkikai.subplaylists.manager import SubplaylistManager

logger = logging.getLogger(__name__)

TICK_S = 2.0


def _live_main() -> Any:
    return konkikai.syncplay_connection


class PlayedTracker:
    """Follows the main room's current item and calls ``manager.mark_played`` when it was played.

    ``tick`` runs on one thread; tests call it directly.
    """

    def __init__(
        self,
        manager: SubplaylistManager,
        *,
        main: Callable[[], Any] = _live_main,
        snapshot: Callable[[], tuple[str | None, bool, float, float | None]] = playback_snapshot,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._manager = manager
        self._main = main
        self._snapshot = snapshot
        self._clock = clock
        self._pair: tuple[str, str] | None = None
        self._entry: str | None = None
        self._met = False
        self._time = PlayedTime()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run, name="subplaylists-played-tracker", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stopping.set()
        if self._thread is not None:
            self._thread.join(TICK_S * 2)

    def _run(self) -> None:
        while not self._stopping.wait(TICK_S):
            try:
                self.tick()
            except Exception:
                logger.exception("played tracker failed")

    def tick(self) -> None:
        main = self._main()
        pair = None if main is None else (main.server, main.room)
        item = main.get_current_item() if main is not None and main.connected else None
        if pair != self._pair:
            self._pair = pair
            self._track(None)
        if item != self._entry:
            if self._met and item is not None:
                self._manager.mark_played(self._entry)
            self._track(item if item and entry_key(item) is not None else None)
        if self._entry is None or self._met:
            return
        self._observe(self._entry)

    def _track(self, entry: str | None) -> None:
        self._entry, self._met = entry, False
        self._time.reset()

    def _observe(self, entry: str) -> None:
        source, playing, duration, position = self._snapshot()
        # mpv's path and the room's entry differ in their directory, not in their base name.
        same = source is not None and entry_key(source) == entry_key(entry)
        played = self._time.observe(entry if same else None, playing and same, self._clock())
        if played is None:
            return
        rule = self._manager.played_rule()
        if threshold_met(position, played, duration, rule.position_percent, rule.played_percent):
            self._met = True
            logger.debug("played rule met for %r", entry[:120])

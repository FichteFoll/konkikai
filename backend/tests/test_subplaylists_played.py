"""The played move: ``PlayedTracker`` on the main connection, and the turns of ``mark_played``."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING

import pytest
from fake_syncplay import fake_syncplay_fixture  # ruff: ignore[unused-import]
from test_subplaylists_manager import Clock, FakeMain, _ready, _wait_until

from konkikai.subplaylists.entries import move_to_played, played_section
from konkikai.subplaylists.manager import (
    PLAYED_SLOT_BASE_S,
    PLAYED_SLOT_PER_LIST_S,
    SubplaylistManager,
)
from konkikai.subplaylists.metadata import PlayedRule, sub_room
from konkikai.subplaylists.played import PlayedTracker

if TYPE_CHECKING:
    from fake_syncplay import FakeSyncplay

ROOM = "R"
STEP_S = 5.0
DURATION_S = 100.0

# The tracker


class TrackedMain:
    def __init__(self) -> None:
        self.server = "127.0.0.1:8999"
        self.room = ROOM
        self.connected = True
        self.item: str | None = "/media/Show - 01.mkv"

    def get_current_item(self) -> str | None:
        return self.item


class Mpv:
    """What ``playback_snapshot`` returns: path, playing, duration, position."""

    def __init__(self) -> None:
        self.path: str | None = "/downloads/Show - 01.mkv"
        self.playing = True
        self.position: float | None = 0.0

    def __call__(self) -> tuple[str | None, bool, float, float | None]:
        return self.path, self.playing, DURATION_S, self.position


class RecordingManager:
    def __init__(self) -> None:
        self.rule = PlayedRule()
        self.marked: list[str] = []

    def played_rule(self) -> PlayedRule:
        return self.rule

    def mark_played(self, entry: str) -> None:
        self.marked.append(entry)


class Tracking:
    def __init__(self) -> None:
        self.main = TrackedMain()
        self.mpv = Mpv()
        self.clock = Clock()
        self.manager = RecordingManager()
        self.tracker = PlayedTracker(
            self.manager, main=lambda: self.main, snapshot=self.mpv, clock=self.clock
        )

    def play(self, seconds: float, *, position: float | None = None) -> None:
        """Tick while ``seconds`` pass, ending at ``position``."""
        self.tracker.tick()
        for _ in range(int(seconds / STEP_S)):
            self.clock.now += STEP_S
            if position is not None:
                self.mpv.position = position
            self.tracker.tick()

    def switch(self, item: str | None = "/media/Show - 02.mkv") -> None:
        self.main.item = item
        self.mpv.path = item
        self.tracker.tick()


@pytest.fixture
def tracking() -> Tracking:
    return Tracking()


def test_the_switch_after_the_rule_marks_the_entry_played(tracking):
    tracking.play(30, position=60)

    tracking.switch()

    assert tracking.manager.marked == ["/media/Show - 01.mkv"]


def test_nothing_is_marked_before_the_switch(tracking):
    tracking.play(30, position=60)
    tracking.play(30, position=90)

    assert tracking.manager.marked == []


@pytest.mark.parametrize(
    ("seconds", "position"),
    [(20, 60), (30, 45)],
    ids=["too-little-played", "position-too-early"],
)
def test_a_switch_before_the_rule_marks_nothing(tracking, seconds, position):
    tracking.play(seconds, position=position)

    tracking.switch()

    assert tracking.manager.marked == []


def test_the_rule_comes_from_the_manager(tracking):
    tracking.manager.rule = PlayedRule(10, 5)
    tracking.play(5, position=15)

    tracking.switch()

    assert tracking.manager.marked == ["/media/Show - 01.mkv"]


def test_a_room_change_forgets_the_entry(tracking):
    tracking.play(30, position=60)
    tracking.main.room = "S"

    tracking.switch()

    assert tracking.manager.marked == []


def test_a_disconnect_forgets_the_entry(tracking):
    tracking.play(30, position=60)
    tracking.main.connected = False
    tracking.tracker.tick()
    tracking.main.connected = True

    tracking.switch()

    assert tracking.manager.marked == []


def test_paused_time_does_not_count(tracking):
    tracking.play(10, position=20)
    tracking.mpv.playing = False
    tracking.play(60, position=60)
    tracking.mpv.playing = True
    tracking.play(10, position=60)

    tracking.switch()

    assert tracking.manager.marked == []


def test_another_file_in_mpv_does_not_count(tracking):
    tracking.mpv.path = "/downloads/Other - 01.mkv"
    tracking.play(30, position=60)

    tracking.switch()

    assert tracking.manager.marked == []


def test_a_new_item_starts_unmet(tracking):
    tracking.play(30, position=60)
    tracking.switch("/media/Show - 02.mkv")
    tracking.mpv.position = 0
    tracking.play(30)

    tracking.switch("/media/Show - 03.mkv")

    assert tracking.manager.marked == ["/media/Show - 01.mkv"]


def test_a_marker_is_never_tracked(tracking):
    marker = "-------------------------[Next]-------------------------"
    tracking.main.item = marker
    tracking.mpv.path = marker
    tracking.play(30, position=60)

    tracking.switch()

    assert tracking.manager.marked == []


# The turns of the played move

ENTRY = "/media/a.mkv"


class Sleeps:
    """An injected ``sleep`` recording its waits and running ``during`` instead of waiting."""

    def __init__(self) -> None:
        self.waits: list[float] = []
        self.during: Callable[[], None] = lambda: None

    def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.during()


MakeManager = Callable[..., tuple[SubplaylistManager, FakeMain]]


@pytest.fixture
def make_manager() -> Iterator[MakeManager]:
    managers: list[SubplaylistManager] = []

    def make(
        fake: FakeSyncplay, name: str = "me", sleep: Callable[[float], object] | None = None
    ) -> tuple[SubplaylistManager, FakeMain]:
        main = FakeMain(fake, ROOM, name, settled=True)
        manager = SubplaylistManager(main=lambda: main, clock=Clock(), sleep=sleep)
        managers.append(manager)
        _ready(manager)
        return manager, main

    yield make
    for manager in managers:
        manager.stop()


def _create(fake: FakeSyncplay, manager: SubplaylistManager, name: str, files: list[str]) -> str:
    list_id = manager.create(name)
    _wait_until(lambda: name in [item["name"] for item in manager.snapshot()["lists"]])
    fake.set_playlist(sub_room(ROOM, list_id), files)
    return list_id


def _held(manager: SubplaylistManager, playlists: dict[str, list[str]]) -> None:
    """Connect every listed sub-room and wait until it holds the playlist written there."""
    manager.tick()
    _wait_until(
        lambda: all(
            manager.snapshot()["contents"].get(list_id, {}).get("playlist") == files
            for list_id, files in playlists.items()
        )
    )


def _moves_done() -> None:
    _wait_until(lambda: not any(t.name == "subplaylists-played" for t in threading.enumerate()))


def _settled(manager: SubplaylistManager) -> None:
    """Every own write echoed, so that no log line is still on its way."""
    _wait_until(lambda: all(not entry.pending for entry in manager._pool))


def _sub_writes(fake: FakeSyncplay) -> int:
    """The playlist changes the sub-room connections (``<name>.knk<id>``) sent."""
    return sum(
        1
        for name in list(fake._received)
        if re.search(r"\.knk\d+_*$", name)
        for msg in fake.received(name)
        if "playlistChange" in msg.get("Set", {})
    )


def test_mark_played_moves_the_entry_in_every_sub_playlist(fake_syncplay, make_manager):
    manager, main = make_manager(fake_syncplay)
    cozy = _create(fake_syncplay, manager, "Cozy", ["/srv/a.mkv", "b.mkv"])
    backlog = _create(fake_syncplay, manager, "Backlog", ["x.mkv", ENTRY])
    untouched = _create(fake_syncplay, manager, "Other", ["y.mkv"])
    created = len(main.log)

    manager.mark_played(ENTRY)

    cozy_played = move_to_played(["/srv/a.mkv", "b.mkv"], ENTRY)
    backlog_played = move_to_played(["x.mkv", ENTRY], ENTRY)
    _wait_until(lambda: fake_syncplay.playlist(sub_room(ROOM, cozy)) == cozy_played)
    _wait_until(lambda: fake_syncplay.playlist(sub_room(ROOM, backlog)) == backlog_played)
    _moves_done()
    _settled(manager)
    # A new played section at the top.
    assert played_section(cozy_played) == (0, 2)
    assert cozy_played[1:] == ["/srv/a.mkv", cozy_played[2], "b.mkv"]
    assert fake_syncplay.playlist(sub_room(ROOM, untouched)) == ["y.mkv"]
    assert main.log[created:] == [
        "Moved 'a.mkv' to the played section of 'Cozy'",
        "Moved 'a.mkv' to the played section of 'Backlog'",
    ]

    writes = _sub_writes(fake_syncplay)
    manager.mark_played(ENTRY)
    _moves_done()

    assert _sub_writes(fake_syncplay) == writes == 2
    assert main.log[created:] == [
        "Moved 'a.mkv' to the played section of 'Cozy'",
        "Moved 'a.mkv' to the played section of 'Backlog'",
    ]


def test_rank_zero_moves_without_waiting(fake_syncplay, make_manager):
    sleeps = Sleeps()
    manager, _ = make_manager(fake_syncplay, sleep=sleeps)
    cozy = _create(fake_syncplay, manager, "Cozy", [ENTRY])

    manager.mark_played(ENTRY)

    _wait_until(lambda: fake_syncplay.playlist(sub_room(ROOM, cozy))[0] != ENTRY)
    _moves_done()
    assert sleeps.waits == []


def test_an_entry_no_sub_playlist_holds_unplayed_starts_no_turn(
    fake_syncplay, make_manager, monkeypatch
):
    sleeps = Sleeps()
    manager, _ = make_manager(fake_syncplay, sleep=sleeps)
    others = ["b.mkv"]
    played = move_to_played(["c.mkv", ENTRY], ENTRY)
    cozy = _create(fake_syncplay, manager, "Cozy", others)
    backlog = _create(fake_syncplay, manager, "Backlog", played)
    _held(manager, {cozy: others, backlog: played})
    monkeypatch.setattr(manager, "own_rank", lambda: 1)
    writes = _sub_writes(fake_syncplay)

    manager.mark_played(ENTRY)

    _moves_done()
    assert sleeps.waits == []
    assert _sub_writes(fake_syncplay) == writes


def test_a_later_rank_waits_the_slots_of_the_lists_holding_the_entry(
    fake_syncplay, make_manager, monkeypatch
):
    sleeps = Sleeps()
    manager, main = make_manager(fake_syncplay, sleep=sleeps)
    playlists = {
        _create(fake_syncplay, manager, "Cozy", [ENTRY]): [ENTRY],
        _create(fake_syncplay, manager, "Backlog", ["x.mkv", ENTRY]): ["x.mkv", ENTRY],
        _create(fake_syncplay, manager, "Other", ["y.mkv"]): ["y.mkv"],
    }
    _held(manager, playlists)
    monkeypatch.setattr(manager, "own_rank", lambda: 2)

    manager.mark_played(ENTRY)

    _wait_until(lambda: sum(line.startswith("Moved") for line in main.log) == 2)
    _moves_done()
    _settled(manager)
    assert sleeps.waits == [2 * (PLAYED_SLOT_BASE_S + 2 * PLAYED_SLOT_PER_LIST_S)]
    for list_id, files in playlists.items():
        expected = move_to_played(files, ENTRY) or files
        assert fake_syncplay.playlist(sub_room(ROOM, list_id)) == expected


@pytest.mark.parametrize(("holders", "slot"), [(1, 5.0), (3, 7.0)])
def test_the_slot_grows_with_the_lists_holding_the_entry(holders, slot):
    manager = SubplaylistManager(main=lambda: None)

    assert manager.played_slot_s(holders) == slot


def test_a_room_change_during_the_wait_writes_nothing(fake_syncplay, make_manager, monkeypatch):
    sleeps = Sleeps()
    manager, main = make_manager(fake_syncplay, sleep=sleeps)
    cozy = _create(fake_syncplay, manager, "Cozy", [ENTRY])
    monkeypatch.setattr(manager, "own_rank", lambda: 1)

    def change_room() -> None:
        main.room = "S"
        manager.tick()

    sleeps.during = change_room

    manager.mark_played(ENTRY)

    _wait_until(lambda: sleeps.waits == [manager.played_slot_s(1)])
    _moves_done()
    assert fake_syncplay.playlist(sub_room(ROOM, cozy)) == [ENTRY]
    assert _sub_writes(fake_syncplay) == 0
    assert not any(line.startswith("Moved") for line in main.log)


class EnteringLock:
    """A lock that runs ``on_enter`` first, to change the room right before the visit."""

    def __init__(self, on_enter: Callable[[], None]) -> None:
        self._lock = threading.Lock()
        self._on_enter = on_enter

    def __enter__(self) -> None:
        self._on_enter()
        self._lock.acquire()

    def __exit__(self, *_exc) -> None:
        self._lock.release()


def test_a_room_change_right_before_the_visit_writes_nothing(fake_syncplay, make_manager):
    manager, main = make_manager(fake_syncplay)
    cozy = _create(fake_syncplay, manager, "Cozy", [ENTRY])
    _wait_until(lambda: len(fake_syncplay.playlist("R_knk")) == 2)
    # Room S has the same lists, so that a visit of the new room would find the entry.
    fake_syncplay.set_playlist("S_knk", fake_syncplay.playlist("R_knk"))
    fake_syncplay.set_playlist(sub_room("S", cozy), [ENTRY])

    def change_room() -> None:
        main.room = "S"
        manager.tick()
        _wait_until(lambda: manager.snapshot()["lists"] != [])

    manager._played_lock = EnteringLock(change_room)

    manager.mark_played(ENTRY)

    _wait_until(lambda: manager.snapshot()["room"] == "S")
    _moves_done()
    assert fake_syncplay.playlist(sub_room(ROOM, cozy)) == [ENTRY]
    assert fake_syncplay.playlist(sub_room("S", cozy)) == [ENTRY]
    assert _sub_writes(fake_syncplay) == 0
    assert not any(line.startswith("Moved") for line in main.log)


def test_the_wait_ends_early_when_the_room_changes(fake_syncplay, make_manager, monkeypatch):
    manager, main = make_manager(fake_syncplay)
    cozy = _create(fake_syncplay, manager, "Cozy", [ENTRY])
    monkeypatch.setattr(manager, "own_rank", lambda: 1)

    manager.mark_played(ENTRY)
    main.room = "S"
    manager.tick()

    # Far less than the slot of one list holding the entry.
    _moves_done()
    assert fake_syncplay.playlist(sub_room(ROOM, cozy)) == [ENTRY]


def test_the_next_turn_finds_the_move_done(fake_syncplay, make_manager):
    release = threading.Event()
    later_sleeps = Sleeps()
    later_sleeps.during = lambda: release.wait(5)
    first, first_main = make_manager(fake_syncplay, "alice")
    later, later_main = make_manager(fake_syncplay, "bob", sleep=later_sleeps)
    cozy = _create(fake_syncplay, first, "Cozy", ["/srv/a.mkv", "b.mkv"])
    backlog = _create(fake_syncplay, first, "Backlog", [ENTRY])
    _wait_until(lambda: len(later.snapshot()["lists"]) == 2)
    _wait_until(lambda: later.konkikai_members() == ["alice.knk", "bob.knk"])
    assert (first.own_rank(), later.own_rank()) == (0, 1)

    first.mark_played(ENTRY)
    later.mark_played(ENTRY)

    _wait_until(lambda: sum(line.startswith("Moved") for line in first_main.log) == 2)
    _settled(first)
    release.set()
    _moves_done()

    # The later host holds no sub-room, so both lists count as holding the entry.
    assert later_sleeps.waits == [later.played_slot_s(2)]
    # The later turn did load the sub-rooms.
    assert fake_syncplay.received(f"bob.knk{cozy}")
    assert _sub_writes(fake_syncplay) == 2
    assert fake_syncplay.playlist(sub_room(ROOM, cozy))[0].endswith("[played]" + "-" * 25)
    assert fake_syncplay.playlist(sub_room(ROOM, backlog))[0].endswith("[played]" + "-" * 25)
    assert [line for line in first_main.log if line.startswith("Moved")] == [
        "Moved 'a.mkv' to the played section of 'Cozy'",
        "Moved 'a.mkv' to the played section of 'Backlog'",
    ]
    assert not any(line.startswith("Moved") for line in later_main.log)

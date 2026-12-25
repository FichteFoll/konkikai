"""Unit tests for the Server-Sent Events hub."""

from __future__ import annotations

import itertools
import json
import time

import pytest

from konkikai.web import events
from konkikai.web.events import EventHub, Subscription


@pytest.fixture
def hub():
    hub = EventHub()
    hub.start()
    return hub


def _next_event(sub: Subscription, topic: str, timeout: float = 2.0) -> object:
    """Read events from ``sub`` until one of ``topic`` arrives; return its decoded payload."""
    deadline = time.monotonic() + timeout
    while (remaining := deadline - time.monotonic()) > 0:
        item = sub.get(timeout=remaining)
        if item is not None and item[0] == topic:
            return json.loads(item[1])
    pytest.fail(f"no {topic!r} event within {timeout}s")


def test_overflowing_subscriber_is_closed_without_blocking_others(hub):
    counter = itertools.count()
    hub.register("tick", lambda: next(counter))
    slow = hub.subscribe(local=True)
    fast = hub.subscribe(local=True)

    for _ in range(80):
        hub.notify("tick")
        _next_event(fast, "tick")

    assert slow.closed
    assert slow.get(timeout=0.1) is None
    assert slow not in hub._subscriptions
    assert not fast.closed


def _drain(sub: Subscription, quiet: float = 0.2) -> list[tuple[str, object]]:
    """Read events until none arrives for ``quiet`` seconds."""
    out = []
    while (item := sub.get(timeout=quiet)) is not None:
        out.append((item[0], json.loads(item[1])))
    return out


def test_unchanged_topic_is_published_once_unless_not_deduplicated(hub):
    calls = {"same": 0, "status": 0}

    def same():
        calls["same"] += 1
        return {"v": 1}

    def status():
        calls["status"] += 1
        return {"v": 1}

    hub.register("same", same)
    hub.register("status", status, dedupe=False)
    sub = hub.subscribe(local=True)
    _drain(sub)

    published = []
    for _ in range(2):
        hub.notify("same", "status")
        published += [topic for topic, _ in _drain(sub)]

    assert calls == {"same": 3, "status": 3}
    assert published == ["status", "status"]


def test_new_subscription_gets_snapshot_and_fresh_status(hub):
    counter = itertools.count()
    hub.register("playlist", lambda: {"items": ["a"]})
    hub.register("status", lambda: {"n": next(counter)}, dedupe=False)
    first = hub.subscribe(local=True)
    assert _next_event(first, "status") == {"n": 0}
    _drain(first)

    second = hub.subscribe(local=True)

    topic, data = second.get(timeout=1)
    assert topic == "topics"
    assert json.loads(data)["topics"] == ["playlist", "status"]
    assert isinstance(json.loads(data)["stream"], str)
    assert second.get(timeout=1) == ("playlist", '{"items":["a"]}')
    assert second.get(timeout=1) == ("status", '{"n":1}')


def test_each_subscription_gets_its_own_stream_id_in_the_topics_event(hub):
    first = hub.subscribe(local=True)
    second = hub.subscribe(local=False)

    first_id = _next_event(first, "topics").get("stream")
    second_id = _next_event(second, "topics").get("stream")

    assert (first_id, second_id) == (first.id, second.id)
    assert isinstance(first_id, str)
    assert first_id != second_id


def test_close_listeners_get_the_stream_id_once_it_is_unsubscribed(hub):
    closed: list[str] = []
    hub.add_close_listener(closed.append)
    sub = hub.subscribe(local=True)

    assert hub.has_stream(sub.id)

    hub.unsubscribe(sub)
    hub.unsubscribe(sub)

    assert closed == [sub.id]
    assert not hub.has_stream(sub.id)


def test_a_failing_close_listener_does_not_stop_the_others(hub):
    closed: list[str] = []

    def fail(stream: str) -> None:
        raise RuntimeError(stream)

    hub.add_close_listener(fail)
    hub.add_close_listener(closed.append)
    sub = hub.subscribe(local=True)

    hub.unsubscribe(sub)

    assert closed == [sub.id]


def test_producers_wait_for_a_subscription(hub):
    calls = []

    def playlist():
        calls.append(None)
        return {"n": len(calls)}

    hub.register("playlist", playlist)
    hub.notify("playlist")
    time.sleep(0.2)

    assert calls == []

    sub = hub.subscribe(local=True)

    assert _next_event(sub, "playlist") == {"n": 1}
    hub.unsubscribe(sub)
    hub.notify("playlist")
    time.sleep(0.2)

    assert len(calls) == 1


def test_local_only_topic_is_hidden_from_and_closable_for_lan_subscriptions(hub):
    hub.register("status", dict)
    hub.register("room", lambda: {"users": []}, local_only=True)
    lan = hub.subscribe(local=False)
    local = hub.subscribe(local=True)

    assert _next_event(lan, "topics")["topics"] == ["status"]
    assert _next_event(local, "topics")["topics"] == ["status", "room"]
    assert _next_event(local, "room") == {"users": []}
    assert "room" not in [topic for topic, _ in _drain(lan)]

    hub.close_subscriptions(local=False)

    assert lan.closed
    assert lan.get(timeout=0.1) is None
    assert not local.closed
    assert hub._subscriptions == [local]


def test_producer_may_notify_without_deadlock(hub):
    def status():
        hub.notify("other")
        return {}

    hub.register("status", status, dedupe=False)
    hub.register("other", lambda: {"ok": True})
    sub = hub.subscribe(local=True)

    assert _next_event(sub, "other", timeout=2.0) == {"ok": True}


@pytest.mark.parametrize(
    ("event", "topics"),
    [
        (events.MpvEvent("property", "pause", True), {"status"}),
        (events.MpvEvent("property", "track-list", []), {"tracks"}),
        (events.MpvEvent("property", "path", "/a.mkv"), {"status", "chapters"}),
        (events.MpvEvent("property", "chapter", 2), {"chapters"}),
        (events.MpvEvent("property", "idle-active", True), {"status"}),
        (events.MpvEvent("property", "file-size", 1), set()),
        (events.MpvEvent("event", "playback-restart", {}), {"status"}),
        (events.MpvEvent("event", "end-file", {}), set()),
        (events.MpvEvent("connected", None), {"status", "tracks", "chapters"}),
        (events.MpvEvent("disconnected", None), {"status", "tracks", "chapters"}),
    ],
)
def test_mpv_event_topics(event, topics):
    assert events.mpv_event_topics(event) == topics


class _RecordingHub:
    def __init__(self) -> None:
        self.notified: list[str] = []

    def notify(self, *topics: str) -> None:
        self.notified.extend(topics)


@pytest.fixture
def ui_hub(monkeypatch) -> _RecordingHub:
    recording = _RecordingHub()
    monkeypatch.setattr(events, "get_hub", lambda: recording)
    return recording


@pytest.fixture
def syncplay(monkeypatch):
    from konkikai.syncplay.client import SyncplayConnection

    return SyncplayConnection("127.0.0.1:1", "room", "me")


def test_syncplay_log_line_notifies_room(syncplay, ui_hub):
    syncplay._log_line("x")

    assert "room" in ui_hub.notified


def test_syncplay_playlist_change_notifies_playlist(syncplay, ui_hub):
    syncplay._process_message({"Set": {"playlistChange": {"files": ["a.mkv"]}}})

    assert "playlist" in ui_hub.notified


def test_a_remote_over_its_stream_limit_loses_its_oldest_stream(hub, monkeypatch):
    monkeypatch.setattr(events, "MAX_STREAMS_PER_REMOTE", 2)
    first = hub.subscribe(local=False, remote="10.0.0.2")
    other = hub.subscribe(local=False, remote="10.0.0.3")
    second = hub.subscribe(local=False, remote="10.0.0.2")
    unkeyed = [hub.subscribe(local=True) for _ in range(3)]

    third = hub.subscribe(local=False, remote="10.0.0.2")

    assert first.closed
    assert not any(s.closed for s in (other, second, third, *unkeyed))


def test_shutdown_ends_streams_with_a_shutdown_event(hub):
    sub = hub.subscribe(local=True)
    _drain(sub)

    hub.shutdown(timeout=0)

    assert sub.closed
    assert sub.get(timeout=0.1) == ("shutdown", "{}")
    assert sub.get(timeout=0.1) is None
    assert hub._subscriptions == []


def test_a_stream_opened_during_shutdown_gets_only_the_shutdown_event(hub):
    hub.register("tick", lambda: 1)
    hub.shutdown(timeout=0)

    sub = hub.subscribe(local=True)

    assert sub.get(timeout=0.1) == ("shutdown", "{}")
    assert sub.get(timeout=0.1) is None
    assert hub._subscriptions == []

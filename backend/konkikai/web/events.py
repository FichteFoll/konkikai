"""
Server-Sent Events hub that pushes backend state to browser tabs.

Topics are registered with a producer that returns the topic's current JSON
value. ``notify(*topics)`` only marks topics dirty; a single worker thread
calls the producers and fans the serialized result out to the subscriptions
(https://html.spec.whatwg.org/multipage/server-sent-events.html).

Design notes:

- Producers run on the worker thread, outside the hub's lock. Callers of
  ``notify`` (the mpv dispatch thread, the Syncplay receive thread) therefore
  never wait for a producer, and a producer that takes a lock held by a
  ``notify`` caller cannot deadlock against it.
- One stream per tab with named events rather than one stream per topic:
  the LAN listener speaks HTTP/1.1 only, where browsers allow about six
  connections per origin across all tabs.
- A topic is only re-sent when its JSON changed, except ``status``: its
  ``position`` differs on every computation, but it is only triggered by
  discrete mpv events, each of which should reach the clients. For the same
  reason a new subscription triggers a fresh ``status`` instead of replaying
  the last one, which would start the tab from an old position.
- Producers do not run while there is no subscription; dirty topics stay
  dirty until one arrives. Its snapshot may then replay an outdated value,
  which the pending producer run replaces right away.
- Each subscription has a bounded queue. A subscriber that falls behind is
  closed instead of blocking the publisher; ``EventSource`` reconnects and
  receives a fresh snapshot.
- Each stream holds a werkzeug thread until a keepalive write fails, so a
  remote address gets at most ``MAX_STREAMS_PER_REMOTE`` streams. A new one
  closes the oldest, which is most likely one whose tab is already gone.
  The address and not the client id is the key, since the client picks its id.
- ``shutdown`` ends every stream with a ``shutdown`` event, so that tabs
  show the backend as gone right away instead of after failed polls.
- Each subscription has a random id, sent in its ``topics`` event, so that
  a tab can name its stream in requests that last as long as the stream,
  such as the sub-playlist it shows. Close listeners learn when a stream
  ended; they run outside the hub's lock, after the subscription is gone.
"""

from __future__ import annotations

import contextlib
import json
import logging
import queue
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from konkikai.mpv.client import MpvEvent

logger = logging.getLogger(__name__)

KEEPALIVE_S = 15.0
# Above the about six HTTP/1.1 connections a browser opens per origin.
MAX_STREAMS_PER_REMOTE = 8
_QUEUE_SIZE = 64
_SHUTDOWN_EVENT = ("shutdown", "{}")

MPV_TOPICS = ("status", "tracks", "chapters")
_STATUS_PROPERTIES = frozenset(
    {
        "pause",
        "speed",
        "duration",
        "path",
        "media-title",
        "volume",
        "mute",
        "eof-reached",
        "paused-for-cache",
        "seeking",
        "idle-active",
    }
)
_STATUS_EVENTS = frozenset({"playback-restart", "file-loaded"})
_CHAPTER_PROPERTIES = frozenset({"chapter-list", "chapter", "path"})


@dataclass(frozen=True)
class _Topic:
    producer: Callable[[], Any]
    local_only: bool
    dedupe: bool


class Subscription:
    def __init__(self, *, local: bool, remote: str | None = None) -> None:
        self.id = uuid.uuid4().hex
        self.local = local
        self.remote = remote
        self.closed = False
        self._queue: queue.Queue[tuple[str, str] | None] = queue.Queue(maxsize=_QUEUE_SIZE)
        self._final: tuple[str, str] | None = None
        self._ended = threading.Event()

    def get(self, timeout: float) -> tuple[str, str] | None:
        """Next ``(topic, json)``, or ``None`` on timeout.

        Once closed, only the final event passed to ``_close`` is returned, once.
        """
        if not self.closed:
            try:
                item = self._queue.get(timeout=timeout)
            except queue.Empty:
                return None
            if not self.closed:
                return item
        final, self._final = self._final, None
        return final

    def _close(self, final: tuple[str, str] | None = None) -> None:
        if self.closed:
            return
        # Set before `closed`, which tells the reader to look for it.
        self._final = final
        self.closed = True
        # Wakes a blocked get(); a full queue does not block it anyway.
        with contextlib.suppress(queue.Full):
            self._queue.put_nowait(None)


class EventHub:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._dirty_cond = threading.Condition(self._lock)
        self._topics: dict[str, _Topic] = {}
        self._last: dict[str, str] = {}
        self._dirty: dict[str, None] = {}
        self._subscriptions: list[Subscription] = []
        self._close_listeners: list[Callable[[str], None]] = []
        self._thread: threading.Thread | None = None
        self._shutting_down = False

    def register(
        self,
        topic: str,
        producer: Callable[[], Any],
        *,
        local_only: bool = False,
        dedupe: bool = True,
    ) -> None:
        with self._lock:
            self._topics[topic] = _Topic(producer, local_only, dedupe)

    def add_close_listener(self, listener: Callable[[str], None]) -> None:
        """Call ``listener`` with a stream's id once the stream is unsubscribed."""
        with self._lock:
            self._close_listeners.append(listener)

    def has_stream(self, stream: str) -> bool:
        with self._lock:
            return any(sub.id == stream for sub in self._subscriptions)

    def topics_for(self, *, local: bool) -> list[str]:
        with self._lock:
            return self._topics_for_locked(local)

    def notify(self, *topics: str) -> None:
        with self._lock:
            for topic in topics:
                if topic in self._topics:
                    self._dirty[topic] = None
            if self._dirty:
                self._dirty_cond.notify()

    def subscribe(self, *, local: bool, remote: str | None = None) -> Subscription:
        sub = Subscription(local=local, remote=remote)
        stale: list[str] = []
        with self._lock:
            if self._shutting_down:
                sub._close(_SHUTDOWN_EVENT)
                return sub
            if remote is not None:
                self._evict_streams_of_locked(remote)
            topics = self._topics_for_locked(local)
            sub._queue.put_nowait(("topics", json.dumps({"topics": topics, "stream": sub.id})))
            for topic in topics:
                last = self._last.get(topic)
                if self._topics[topic].dedupe and last is not None:
                    sub._queue.put_nowait((topic, last))
                else:
                    stale.append(topic)
            self._subscriptions.append(sub)
        self.notify(*stale)
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        """Called by the stream once it ended, also after the hub closed it."""
        with self._lock:
            self._drop_locked(sub)
            first = not sub._ended.is_set()
            listeners = list(self._close_listeners) if first else []
            sub._ended.set()
        for listener in listeners:
            try:
                listener(sub.id)
            except Exception:
                logger.exception("event stream close listener failed")

    def shutdown(self, timeout: float) -> None:
        """End every stream with a ``shutdown`` event, waiting up to ``timeout`` for its delivery."""
        with self._lock:
            self._shutting_down = True
            streams = list(self._subscriptions)
            for sub in streams:
                self._drop_locked(sub, _SHUTDOWN_EVENT)
        deadline = time.monotonic() + timeout
        for sub in streams:
            if not sub._ended.wait(max(0.0, deadline - time.monotonic())):
                logger.info("an event stream did not end before the shutdown")
                return

    def close_subscriptions(self, *, local: bool) -> None:
        with self._lock:
            for sub in [s for s in self._subscriptions if s.local == local]:
                self._drop_locked(sub)

    def start(self) -> None:
        with self._lock:
            if self._thread is not None:
                return
            self._thread = threading.Thread(target=self._run, name="event-hub", daemon=True)
        self._thread.start()

    def _topics_for_locked(self, local: bool) -> list[str]:
        return [name for name, t in self._topics.items() if local or not t.local_only]

    def _evict_streams_of_locked(self, remote: str) -> None:
        """Close the oldest streams of ``remote`` to make room for one more."""
        streams = [s for s in self._subscriptions if s.remote == remote]
        for sub in streams[: max(0, len(streams) - MAX_STREAMS_PER_REMOTE + 1)]:
            logger.info(
                "closing the oldest event stream of %s (limit %d)", remote, MAX_STREAMS_PER_REMOTE
            )
            self._drop_locked(sub)

    def _drop_locked(self, sub: Subscription, final: tuple[str, str] | None = None) -> None:
        if sub in self._subscriptions:
            self._subscriptions.remove(sub)
        sub._close(final)

    def _run(self) -> None:
        while True:
            with self._lock:
                while not (self._dirty and self._subscriptions):
                    self._dirty_cond.wait()
                dirty, self._dirty = list(self._dirty), {}
                topics = {name: self._topics[name] for name in dirty}
            for name, topic in topics.items():
                self._publish(name, topic)

    def _publish(self, name: str, topic: _Topic) -> None:
        try:
            data = json.dumps(topic.producer(), separators=(",", ":"), sort_keys=True)
        except Exception:
            logger.exception("event producer for %r failed", name)
            return
        with self._lock:
            if topic.dedupe and self._last.get(name) == data:
                return
            self._last[name] = data
            for sub in list(self._subscriptions):
                if topic.local_only and not sub.local:
                    continue
                try:
                    sub._queue.put_nowait((name, data))
                except queue.Full:
                    logger.warning("dropping event subscriber with a full queue")
                    self._drop_locked(sub)


_hub: EventHub | None = None
_hub_lock = threading.Lock()


def get_hub() -> EventHub:
    global _hub
    with _hub_lock:
        if _hub is None:
            _hub = EventHub()
            _hub.start()
        return _hub


def format_sse(topic: str, data_json: str) -> str:
    return f"event: {topic}\ndata: {data_json}\n\n"


def mpv_event_topics(ev: MpvEvent) -> set[str]:
    if ev.kind in {"connected", "disconnected"}:
        return set(MPV_TOPICS)
    if ev.kind == "event":
        return {"status"} if ev.name in _STATUS_EVENTS else set()
    if ev.kind != "property":
        return set()
    topics = set()
    if ev.name in _STATUS_PROPERTIES:
        topics.add("status")
    if ev.name == "track-list":
        topics.add("tracks")
    if ev.name in _CHAPTER_PROPERTIES:
        topics.add("chapters")
    return topics

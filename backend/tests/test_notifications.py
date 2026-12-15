"""Tests of the notification log that browsers read with a cursor."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from konkikai.anilist import sessions as anilist_sessions
from konkikai.web import events, notifications, server
from konkikai.web.dual_server import ENV_KEY
from konkikai.web.notifications import ANILIST_TTL_S, DOWNLOAD_TTL_S

NOW = 1_763_112_345.678
FAILED = {"name": "a.mkv", "path": "/remote/a.mkv", "error": "curl failed"}
PROGRESS = {
    "kind": "progress",
    "message": "AniList: Show -> ep 3",
    "mediaId": 42,
    "username": "user",
}


class _Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class _RecordingHub:
    def __init__(self) -> None:
        self.notified: list[str] = []

    def notify(self, *topics: str) -> None:
        self.notified.extend(topics)


@pytest.fixture
def clock(monkeypatch):
    clock = _Clock(NOW)
    monkeypatch.setattr(notifications.time, "time", clock)
    return clock


@pytest.fixture
def hub(monkeypatch):
    hub = _RecordingHub()
    monkeypatch.setattr(events, "get_hub", lambda: hub)
    return hub


def _forget_memory(monkeypatch) -> None:
    """Simulate a backend restart: the in-memory state is gone, the file stays."""
    monkeypatch.setattr(notifications, "_entries", [])
    monkeypatch.setattr(notifications, "_loaded", False)
    monkeypatch.setattr(notifications, "_last_seq", 0)


def _kinds(page: dict) -> list[tuple[str, str]]:
    return [(e["kind"], e["audience"]) for e in page["entries"]]


def _log_path() -> Path:
    return notifications._log_path()


def test_entries_are_visible_by_audience(clock, hub):
    notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S)
    notifications.publish(
        "anilist_progress", PROGRESS, ttl_s=ANILIST_TTL_S, account=1, hint_unbound=True
    )
    notifications.publish("anilist_rewatch_prompt", {"mediaId": 42}, ttl_s=ANILIST_TTL_S, account=1)
    notifications.publish(
        "anilist_progress",
        PROGRESS,
        ttl_s=ANILIST_TTL_S,
        account=1,
        hint_unbound=True,
        exclude_browser="b1",
    )

    assert _kinds(notifications.read("b1", 1, after=0)) == [
        ("download_failed", "all"),
        ("anilist_progress", "account"),
        ("anilist_rewatch_prompt", "account"),
    ]
    assert _kinds(notifications.read("b2", 1, after=0)) == [
        ("download_failed", "all"),
        ("anilist_progress", "account"),
        ("anilist_rewatch_prompt", "account"),
        ("anilist_progress", "account"),
    ]
    assert _kinds(notifications.read("b3", None, after=0)) == [
        ("download_failed", "all"),
        ("anilist_progress", "unbound"),
        ("anilist_progress", "unbound"),
    ]
    assert _kinds(notifications.read("b4", 2, after=0)) == [("download_failed", "all")]
    assert hub.notified == ["notifications"] * 4


def test_entry_carries_its_contract_fields(clock, hub):
    seq = notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S)

    assert notifications.read(None, None, after=0) == {
        "seq": seq,
        "entries": [
            {
                "seq": seq,
                "kind": "download_failed",
                "audience": "all",
                "created": NOW,
                "payload": FAILED,
            }
        ],
    }
    assert seq == int(NOW * 1000)


def test_read_returns_entries_after_the_cursor(clock, hub):
    first = notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S)
    clock.now += 1
    second = notifications.publish(
        "download_resumed", {"name": "b.mkv", "path": "/remote/b.mkv"}, ttl_s=DOWNLOAD_TTL_S
    )

    page = notifications.read(None, None, after=first)

    assert [e["seq"] for e in page["entries"]] == [second]
    assert page["seq"] == second
    assert notifications.read(None, None, after=second) == {"seq": second, "entries": []}


def test_read_without_cursor_returns_only_the_latest_seq(clock, hub):
    notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S)
    seq = notifications.publish("anilist_progress", PROGRESS, ttl_s=ANILIST_TTL_S, account=1)

    assert notifications.read("b1", 1, after=None) == {"seq": seq, "entries": []}
    assert notifications.latest_seq() == seq


def test_seq_covers_entries_hidden_from_the_caller(clock, hub):
    seq = notifications.publish(
        "anilist_rewatch_prompt", {"mediaId": 42}, ttl_s=ANILIST_TTL_S, account=1
    )

    assert notifications.read("b9", None, after=0) == {"seq": seq, "entries": []}


@pytest.mark.parametrize(
    ("kind", "ttl_s"),
    [("download_failed", DOWNLOAD_TTL_S), ("anilist_progress", ANILIST_TTL_S)],
)
def test_entries_expire_after_their_ttl(clock, hub, kind, ttl_s):
    notifications.publish(kind, {"name": "a.mkv"}, ttl_s=ttl_s)

    clock.now = NOW + ttl_s - 1
    assert len(notifications.read(None, None, after=0)["entries"]) == 1
    clock.now = NOW + ttl_s + 1
    assert notifications.read(None, None, after=0)["entries"] == []


def test_a_download_entry_is_gone_after_30_minutes_while_anilist_stays(clock, hub):
    notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S)
    notifications.publish(
        "anilist_progress", PROGRESS, ttl_s=ANILIST_TTL_S, account=1, persist=True
    )

    clock.now = NOW + 31 * 60

    assert _kinds(notifications.read("b1", 1, after=0)) == [("anilist_progress", "account")]


def test_seq_increases_within_one_millisecond(clock, hub):
    first = notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S)
    second = notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S)

    assert second == first + 1


def test_persisted_entries_survive_a_restart(clock, hub, monkeypatch):
    notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S)
    persisted = notifications.publish(
        "anilist_progress",
        PROGRESS,
        ttl_s=ANILIST_TTL_S,
        account=1,
        hint_unbound=True,
        persist=True,
    )
    last = notifications.publish(
        "download_resumed", {"name": "b.mkv", "path": "/remote/b.mkv"}, ttl_s=DOWNLOAD_TTL_S
    )

    stored = json.loads(_log_path().read_text(encoding="utf-8"))
    assert stored["version"] == 1
    assert [e["seq"] for e in stored["entries"]] == [persisted]

    _forget_memory(monkeypatch)
    clock.now += 2
    page = notifications.read("b3", None, after=0)

    assert [(e["seq"], e["kind"], e["audience"], e["payload"]) for e in page["entries"]] == [
        (persisted, "anilist_progress", "unbound", PROGRESS)
    ]
    assert page["seq"] == persisted
    assert notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S) > last


def test_seq_restored_from_the_file_keeps_increasing_within_one_millisecond(
    clock, hub, monkeypatch
):
    persisted = notifications.publish(
        "anilist_progress", PROGRESS, ttl_s=ANILIST_TTL_S, account=1, persist=True
    )
    notifications.publish(
        "anilist_progress", PROGRESS, ttl_s=ANILIST_TTL_S, account=1, persist=True
    )
    newest = notifications.latest_seq()
    assert newest == persisted + 1

    _forget_memory(monkeypatch)

    assert notifications.latest_seq() == newest
    assert notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S) == newest + 1


def test_expired_entries_are_dropped_on_load(clock, hub, monkeypatch):
    notifications.publish(
        "anilist_progress", PROGRESS, ttl_s=ANILIST_TTL_S, account=1, persist=True
    )

    _forget_memory(monkeypatch)
    clock.now = NOW + ANILIST_TTL_S + 1

    assert notifications.read("b1", 1, after=0)["entries"] == []


@pytest.mark.parametrize("persist", [False, True])
def test_the_log_keeps_the_newest_entries(clock, hub, monkeypatch, persist):
    monkeypatch.setattr(notifications, "MAX_ENTRIES", 3)
    seqs = [
        notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S, persist=persist)
        for _ in range(5)
    ]

    assert [e["seq"] for e in notifications.read(None, None, after=0)["entries"]] == seqs[-3:]


def test_in_memory_entries_do_not_evict_persisted_ones(clock, hub):
    persisted = notifications.publish(
        "anilist_progress", PROGRESS, ttl_s=ANILIST_TTL_S, account=1, persist=True
    )
    downloads = [
        notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S)
        for _ in range(notifications.MAX_ENTRIES + 100)
    ]

    seqs = [e["seq"] for e in notifications.read("b1", 1, after=0)["entries"]]

    assert seqs == [persisted, *downloads[-notifications.MAX_ENTRIES :]]
    stored = json.loads(_log_path().read_text(encoding="utf-8"))
    assert [e["seq"] for e in stored["entries"]] == [persisted]


def test_publish_keeps_the_payload_as_it_was_published(clock, hub):
    payload = {"name": "a.mkv", "path": "/remote/a.mkv", "error": "curl failed"}
    notifications.publish("download_failed", payload, ttl_s=DOWNLOAD_TTL_S)

    payload["error"] = "changed"

    assert notifications.read(None, None, after=0)["entries"][0]["payload"] == FAILED


def test_publish_keeps_the_entry_when_notifying_the_hub_fails(clock, monkeypatch, caplog):
    def failing_hub():
        raise RuntimeError("hub broken")

    monkeypatch.setattr(events, "get_hub", failing_hub)

    seq = notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S)

    assert [e["seq"] for e in notifications.read(None, None, after=0)["entries"]] == [seq]
    assert "download_failed" in caplog.text


@pytest.mark.parametrize("failing", ["_ensure_loaded_locked", "_prune_locked"])
def test_publish_swallows_a_failure_to_record_the_entry(clock, hub, monkeypatch, caplog, failing):
    def fail(*args):
        raise RuntimeError("log broken")

    monkeypatch.setattr(notifications, failing, fail)

    assert notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S) is None
    assert "download_failed" in caplog.text
    assert notifications._lock.acquire(blocking=False)
    notifications._lock.release()


def test_route_reads_with_the_cursor_and_the_browser_binding(clock, hub):
    anilist_sessions.set_browser(
        "b1", {"user_id": 1, "username": "user", "access_token": "t", "local": False}
    )
    progress = notifications.publish(
        "anilist_progress",
        PROGRESS,
        ttl_s=ANILIST_TTL_S,
        account=1,
        hint_unbound=True,
        persist=True,
    )
    failed = notifications.publish("download_failed", FAILED, ttl_s=DOWNLOAD_TTL_S)
    client = server.app.test_client()

    def get(query: str, browser: str) -> dict:
        response = client.get(
            f"/api/notifications{query}",
            headers={"X-Client-Id": browser},
            environ_base={ENV_KEY: "lan"},
        )
        assert response.status_code == 200
        return response.get_json()

    assert get("", "b2") == {"ok": True, "seq": failed, "entries": []}
    assert get("?after=bogus", "b2") == {"ok": True, "seq": failed, "entries": []}

    unbound = get("?after=0", "b2")
    assert [(e["seq"], e["kind"], e["audience"]) for e in unbound["entries"]] == [
        (progress, "anilist_progress", "unbound"),
        (failed, "download_failed", "all"),
    ]
    assert unbound["seq"] == failed

    bound = get(f"?after={progress}", "b1")
    assert [(e["kind"], e["audience"]) for e in bound["entries"]] == [("download_failed", "all")]
    assert _kinds(get("?after=0", "b1"))[0] == ("anilist_progress", "account")

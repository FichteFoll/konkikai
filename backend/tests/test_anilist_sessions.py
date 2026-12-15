"""Tests of the AniList session store and its per-account sync state."""

from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from konkikai.anilist import sessions


@pytest.fixture
def notified(monkeypatch):
    """Record the topics ``sessions`` notifies instead of touching the real hub."""
    topics: list[str] = []
    hub = SimpleNamespace(notify=lambda *names: topics.extend(names))
    monkeypatch.setattr(sessions, "events", SimpleNamespace(get_hub=lambda: hub))
    return topics


def _entry(user_id: int, *, local: bool = False, device: str | None = "Phone", **extra):
    entry = {
        "access_token": f"token-{user_id}-{device}",
        "user_id": user_id,
        "username": f"user{user_id}",
        "avatar": None,
        "score_format": "POINT_10",
        "saved_at": 1000.0,
        "local": local,
    }
    if device is not None:
        entry["device"] = device
    entry.update(extra)
    return entry


def _epoch() -> int:
    return sessions._load()["epoch"]


def test_release_of_last_remote_hold_disables(notified):
    sessions.set_browser("b1", _entry(1))
    sessions.hold(1, "b1", "t1")
    assert sessions.sync_state(1)["enabled"] is True

    sessions.release("b1", "t1", local=False)

    state = sessions.sync_state(1)
    assert state["enabled"] is False
    assert state["forced"] is False
    assert sessions.enabled_accounts() == []


def test_holds_of_two_browsers_share_account_state(notified):
    sessions.set_browser("b1", _entry(1, device="Phone"))
    sessions.set_browser("b2", _entry(1, device="Laptop"))
    sessions.hold(1, "b1", "t1")
    sessions.hold(1, "b2", "t2")
    assert sessions.sync_state(1)["holders"] == ["Laptop", "Phone"]

    sessions.release("b1", "t1", local=False)

    state = sessions.sync_state(1, tab_id="t2")
    assert state["enabled"] is True
    assert state["heldHere"] is True
    assert state["holders"] == ["Laptop"]
    assert sessions.sync_state(1, tab_id="t1")["heldHere"] is False
    assert sessions.enabled_accounts() == [1]


def test_off_clears_all_holds_and_forced(notified):
    sessions.set_browser("b1", _entry(1, device="Phone"))
    sessions.set_browser("b2", _entry(1, device="Laptop"))
    sessions.set_enabled(1, True)
    sessions.hold(1, "b1", "t1")
    sessions.hold(1, "b2", "t2")

    sessions.set_enabled(1, False)

    state = sessions.sync_state(1, tab_id="t1")
    assert state["enabled"] is False
    assert state["forced"] is False
    assert state["heldHere"] is False
    assert state["holders"] == []
    assert sessions.enabled_accounts() == []


def test_host_account_ignores_release(notified):
    sessions.set_browser("host", _entry(1, local=True, device="Desktop"))
    assert sessions.sync_state(1)["forced"] is True
    assert sessions.is_host_account(1) is True

    sessions.release("host", "t", local=True)
    assert sessions.sync_state(1)["enabled"] is True

    sessions.set_browser("b2", _entry(1, device="Phone"))
    sessions.hold(1, "b2", "t2")
    sessions.release("b2", "t2", local=False)

    state = sessions.sync_state(1)
    assert state["enabled"] is True
    assert state["forced"] is True


def test_remote_release_clears_forced_of_non_host_account(notified):
    sessions.set_browser("b1", _entry(1))
    sessions.set_enabled(1, True)
    sessions.release("b1", "unknown", local=False)
    assert sessions.sync_state(1)["enabled"] is True

    sessions.hold(1, "b1", "t1")
    sessions.release("b1", "t1", local=False)

    state = sessions.sync_state(1)
    assert state["enabled"] is False
    assert state["forced"] is False
    assert sessions.is_host_account(1) is False


def test_off_epoch_advances_only_on_off(notified):
    sessions.set_browser("b1", _entry(1))
    start = sessions.sync_state(1)["offEpoch"]

    sessions.hold(1, "b1", "t1")
    sessions.release("b1", "t1", local=False)
    sessions.set_enabled(1, True)
    assert sessions.sync_state(1)["offEpoch"] == start
    assert _epoch() == start

    sessions.set_enabled(1, False)
    after_off = sessions.sync_state(1)["offEpoch"]
    assert after_off > start
    assert _epoch() == after_off

    sessions.remove_account(1, "removed")
    assert _epoch() > after_off

    sessions._holds = {}
    assert sessions._load()["epoch"] > after_off


def test_relogin_to_other_account_drops_old_holds(notified):
    sessions.set_browser("b1", _entry(1))
    sessions.hold(1, "b1", "t1")
    assert sessions.enabled_accounts() == [1]

    sessions.set_browser("b1", _entry(2))

    assert sessions.browsers_of(1) == []
    assert "1" not in sessions._load()["accounts"]
    assert sessions.sync_state(1, tab_id="t1")["heldHere"] is False
    assert sessions.enabled_accounts() == []

    sessions.hold(2, "b1", "t1")
    assert sessions.enabled_accounts() == [2]


def test_logout_removes_holds_and_empty_account(notified):
    sessions.set_browser("b1", _entry(1, device="Phone"))
    sessions.set_browser("b2", _entry(1, device="Laptop"))
    sessions.hold(1, "b1", "t1")
    sessions.hold(1, "b2", "t2")

    sessions.remove_browser("b1")

    assert sessions.get_browser("b1") is None
    assert sessions.browsers_of(1) == ["b2"]
    assert sessions.sync_state(1)["holders"] == ["Laptop"]

    sessions.remove_browser("b2")

    assert sessions.browsers_of(1) == []
    assert "1" not in sessions._load()["accounts"]
    assert sessions.enabled_accounts() == []


def test_remove_account_leaves_notices(notified):
    sessions.set_browser("b1", _entry(1, device="Phone"))
    sessions.set_browser("b2", _entry(1, device="Laptop"))
    sessions.set_browser("old", _entry(1, device=None))
    sessions.set_browser("other", _entry(2))
    sessions.hold(1, "b1", "t1")

    assert sessions.remove_account(1, "removed") is True

    assert sessions.get_browser("b1") is None
    assert sessions.get_browser("b2") is None
    assert sessions.get_browser("old") is None
    assert sessions.notice("b1") == {"reason": "removed", "username": "user1"}
    assert sessions.notice("b2") == {"reason": "removed", "username": "user1"}
    assert sessions.notice("old") is None
    assert sessions.enabled_accounts() == []
    assert sessions.get_browser("other") is not None
    assert sessions.remove_account(1, "removed") is False

    sessions.set_browser("b1", _entry(1, device="Phone"))

    assert sessions.notice("b1") is None
    assert sessions.notice("b2") == {"reason": "removed", "username": "user1"}


@pytest.mark.parametrize(
    "content",
    [
        {"clients": {"host-tab": {**_entry(1, device=None, local=True), "last_seen": 5.0}}},
        _entry(1, device=None),
    ],
    ids=["version-1", "single-token"],
)
def test_unversioned_file_reads_as_empty(notified, tmp_path, content):
    path = tmp_path / "data" / "konkikai" / "anilist_sessions.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(content))

    assert sessions.get_browser("host-tab") is None
    assert sessions.get_browser("_legacy") is None
    assert sessions.enabled_accounts() == []


def test_changes_notify_and_bump_revision(notified):
    calls = [
        lambda: sessions.set_browser("b1", _entry(1)),
        lambda: sessions.update_browser("b1", score_format="POINT_100"),
        lambda: sessions.hold(1, "b1", "t1"),
        lambda: sessions.release("b1", "t1", local=False),
        lambda: sessions.set_enabled(1, True),
        lambda: sessions.set_enabled(1, False),
        lambda: sessions.remove_browser("b1"),
        lambda: sessions.set_browser("b2", _entry(2)),
        lambda: sessions.remove_account(2, "removed"),
    ]
    for call in calls:
        before = sessions.revision()
        notified.clear()

        call()

        assert notified == ["anilist"]
        assert sessions.revision() == before + 1

    sessions.set_browser("b3", _entry(3))
    before = sessions.revision()
    notified.clear()

    sessions.update_browser("b3", score_format="POINT_10")
    sessions.update_browser("unknown", score_format="POINT_100")

    assert notified == []
    assert sessions.revision() == before


def test_store_survives_reload(notified):
    sessions.set_browser("host", _entry(1, local=True, device="Desktop"))
    sessions.set_browser("b2", _entry(2))
    sessions.hold(2, "b2", "t2")
    assert sessions.enabled_accounts() == [1, 2]

    sessions._holds = {}

    assert sessions.enabled_accounts() == [1]
    assert sessions.get_browser("b2")["username"] == "user2"
    assert sessions.sync_state(1)["forced"] is True
    assert sessions._load()["accounts"]["2"]["forced"] is False


def test_pick_browser_prefers_loopback_then_newest(notified):
    sessions.set_browser("old", _entry(1, device="A", saved_at=1.0))
    sessions.set_browser("new", _entry(1, device="B", saved_at=2.0))
    assert sessions.pick_browser(1) == "new"

    sessions.set_browser("host", _entry(1, local=True, device="C", saved_at=0.5))
    assert sessions.pick_browser(1) == "host"
    assert sessions.pick_browser(9) is None


def test_accounts_overview(notified):
    sessions.set_browser("b1", _entry(2, device="Phone", username="zed"))
    sessions.set_browser("b2", _entry(2, device=None, username="zed"))
    sessions.set_browser("host", _entry(1, local=True, device="Desktop", username="amy"))
    sessions.hold(2, "b1", "t1")

    assert sessions.accounts_overview(current_browser="host") == [
        {
            "userId": 1,
            "username": "amy",
            "avatar": None,
            "host": True,
            "enabled": True,
            "forced": True,
            "here": True,
            "devices": [
                {
                    "label": "Desktop",
                    "local": True,
                    "holding": False,
                    "here": True,
                }
            ],
        },
        {
            "userId": 2,
            "username": "zed",
            "avatar": None,
            "host": False,
            "enabled": True,
            "forced": False,
            "here": False,
            "devices": [
                {
                    "label": "Phone",
                    "local": False,
                    "holding": True,
                    "here": False,
                },
                {
                    "label": "unknown client",
                    "local": False,
                    "holding": False,
                    "here": False,
                },
            ],
        },
    ]


def test_host_login_supersedes_older_host_browser(notified):
    """A new host client-id must not leave a ghost host row for the same user."""
    sessions.set_browser("old-host", _entry(1, local=True, device="Old", username="amy"))
    sessions.set_browser("new-host", _entry(1, local=True, device="New", username="amy"))
    sessions.set_browser("phone", _entry(1, local=False, device="Phone", username="amy"))

    assert sessions.get_browser("old-host") is None
    assert sessions.get_browser("new-host") is not None
    assert sessions.get_browser("phone") is not None
    overview = sessions.accounts_overview(current_browser="new-host")
    assert len(overview) == 1
    assert overview[0]["here"] is True
    labels = {d["label"] for d in overview[0]["devices"]}
    assert labels == {"New", "Phone"}


def _jwt(payload: dict) -> str:
    segment = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    return f"header.{segment}.sig"


def test_expired_jwt_is_dropped_with_notice(notified):
    sessions.set_browser("expired", _entry(1, access_token=_jwt({"exp": 1})))
    sessions.set_browser("valid", _entry(2, access_token=_jwt({"exp": time.time() + 3600})))
    sessions.set_browser("opaque", _entry(3, access_token="not-a-jwt"))

    assert sessions.get_browser("expired") is None
    assert sessions.notice("expired") == {"reason": "expired", "username": "user1"}
    assert "1" not in sessions._load()["accounts"]
    assert sessions.get_browser("valid") is not None
    assert sessions.get_browser("opaque") is not None
    assert sessions.notice("valid") is None


def test_adopt_local_browser_rebinds_host_session(notified):
    sessions.set_browser(
        "old-host", _entry(1, local=True, device="Desktop", username="amy", saved_at=10.0)
    )
    sessions.set_browser(
        "phone", _entry(1, local=False, device="Phone", username="amy", saved_at=11.0)
    )

    adopted = sessions.adopt_local_browser("new-host")

    assert adopted is not None
    assert adopted["access_token"] == sessions.get_browser("new-host")["access_token"]
    assert sessions.get_browser("old-host") is None
    assert sessions.get_browser("phone") is not None
    assert sessions.adopt_local_browser("new-host")["username"] == "amy"


# --- parse cache ---


@pytest.fixture
def session_reads(monkeypatch) -> list[Path]:
    """Count reads of the session file, not of other files."""
    calls: list[Path] = []
    real_read_text = Path.read_text

    def counting_read_text(self, *args, **kwargs):
        if self == sessions._sessions_path():
            calls.append(self)
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counting_read_text)
    return calls


def _rewrite_in_place(path: Path, text: str) -> None:
    """Rewrite ``path`` without replacing it; see ``test_config._rewrite_in_place``."""
    before = path.stat()
    path.write_text(text, encoding="utf-8")
    after = path.stat()
    if (after.st_ino, after.st_mtime_ns, after.st_size) == (
        before.st_ino,
        before.st_mtime_ns,
        before.st_size,
    ):
        os.utime(path, ns=(after.st_atime_ns, after.st_mtime_ns + 1_000_000_000))


def test_unchanged_store_is_read_once(notified, session_reads):
    sessions.set_browser("b1", _entry(1, local=True))
    session_reads.clear()

    assert sessions.enabled_accounts() == [1]
    assert sessions.enabled_accounts() == [1]
    assert sessions.get_browser("b1")["username"] == "user1"

    assert len(session_reads) == 1


def test_write_through_the_module_is_seen(notified, session_reads):
    sessions.set_browser("b1", _entry(1))
    assert sessions.get_browser("b1")["score_format"] == "POINT_10"

    sessions.update_browser("b1", score_format="POINT_100")

    assert sessions.get_browser("b1")["score_format"] == "POINT_100"


def test_external_rewrite_is_seen(notified, session_reads):
    sessions.set_browser("b1", _entry(1))
    assert sessions.get_browser("b1")["username"] == "user1"
    path = sessions._sessions_path()

    _rewrite_in_place(path, path.read_text(encoding="utf-8").replace('"user1"', '"USER1"'))

    assert sessions.get_browser("b1")["username"] == "USER1"


def test_mutating_loaded_data_does_not_leak(notified, session_reads):
    sessions.set_browser("b1", _entry(1))

    sessions._load()["browsers"]["b1"]["username"] = "changed"
    sessions._load()["accounts"].clear()

    assert sessions.get_browser("b1")["username"] == "user1"
    assert "1" in sessions._load()["accounts"]


def test_failed_read_is_not_cached(notified, monkeypatch):
    sessions.set_browser("b1", _entry(1))
    real_read_text = Path.read_text
    failures = [OSError(24, "Too many open files")]

    def flaky_read_text(self, *args, **kwargs):
        if self == sessions._sessions_path() and failures:
            raise failures.pop()
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", flaky_read_text)

    assert sessions.get_browser("b1") is None
    assert sessions.get_browser("b1")["username"] == "user1"

"""Tests of the AniList session store and its per-account sync state."""

from __future__ import annotations

import base64
import json
import time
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


def test_migrates_version_1_file(notified, tmp_path):
    path = tmp_path / "data" / "konkikai" / "anilist_sessions.json"
    path.parent.mkdir(parents=True)
    host = _entry(1, device=None, local=True, last_seen=5.0)
    remote = _entry(2, device=None, last_seen=6.0)
    del remote["local"]
    path.write_text(json.dumps({"clients": {"host-tab": host, "remote-tab": remote}}))

    assert sessions.sync_state(1)["enabled"] is True
    assert sessions.sync_state(1)["forced"] is True
    assert sessions.sync_state(2)["enabled"] is False
    assert sessions.enabled_accounts() == [1]
    assert sessions.get_browser("host-tab")["access_token"] == host["access_token"]
    assert sessions.get_browser("remote-tab")["local"] is False
    assert "last_seen" not in sessions.get_browser("remote-tab")

    sessions.set_enabled(2, True)

    data = json.loads(path.read_text())
    assert data["version"] == 2
    assert set(data["browsers"]) == {"host-tab", "remote-tab"}
    assert data["accounts"]["1"]["forced"] is True
    assert data["accounts"]["2"]["forced"] is True


def test_migrates_legacy_single_token_file(notified, tmp_path):
    path = tmp_path / "data" / "konkikai" / "anilist_sessions.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(_entry(1, device=None)))

    assert sessions.get_browser("_legacy")["local"] is False
    assert sessions.sync_state(1)["enabled"] is False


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
    sessions.set_browser("old-host", _entry(1, local=True, device="Desktop", username="amy", saved_at=10.0))
    sessions.set_browser("phone", _entry(1, local=False, device="Phone", username="amy", saved_at=11.0))

    adopted = sessions.adopt_local_browser("new-host")

    assert adopted is not None
    assert adopted["access_token"] == sessions.get_browser("new-host")["access_token"]
    assert sessions.get_browser("old-host") is None
    assert sessions.get_browser("phone") is not None
    assert sessions.adopt_local_browser("new-host")["username"] == "amy"


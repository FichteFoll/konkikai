"""Tests of the AniList login, status and sync switch routes."""

from __future__ import annotations

import pytest

from konkikai.anilist import sync as anilist_sync
from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY

REMOTE = {"X-Client-Id": "b1", "X-Tab-Id": "t1", "X-Client-Device": "Pixel 8 - Chrome"}
LOCAL = {ENV_KEY: "local"}
REMOTE_ENV = {ENV_KEY: "lan"}


@pytest.fixture(autouse=True)
def viewer(monkeypatch):
    monkeypatch.setattr(
        anilist_sync,
        "_viewer_from_token",
        lambda token: {
            "id": 1,
            "name": "fichte",
            "avatar": {"medium": None},
            "mediaListOptions": {"scoreFormat": "POINT_10"},
        },
    )


@pytest.fixture
def client():
    return server.app.test_client()


def _login(client, headers=REMOTE, environ_base=REMOTE_ENV):
    response = client.post(
        "/api/anilist/auth/login",
        json={"accessToken": "secret-token"},
        headers=headers,
        environ_base=environ_base,
    )
    assert response.status_code == 200
    return response.get_json()


def _status(client, headers=REMOTE, environ_base=REMOTE_ENV):
    return client.get(
        "/api/anilist/auth/status", headers=headers, environ_base=environ_base
    ).get_json()


def _set_sync(client, enabled, headers=REMOTE):
    return client.post(
        "/api/anilist/sync", json={"enabled": enabled}, headers=headers, environ_base=REMOTE_ENV
    )


def test_status_reports_sync_state(client):
    assert _status(client)["sync"] is None

    login = _login(client)
    status = _status(client)

    assert "secret-token" not in str(login)
    assert status["loggedIn"] is True
    assert status["sync"] == {
        "enabled": True,
        "forced": False,
        "heldHere": True,
        "offEpoch": 0,
        "holders": ["Pixel 8 - Chrome"],
    }
    assert status["notice"] is None


@pytest.mark.parametrize("enabled", [True, False])
def test_status_reports_whether_the_host_enabled_updates(client, monkeypatch, enabled):
    monkeypatch.setattr(anilist_sync, "watch_enabled", lambda: enabled)
    _login(client)

    assert _status(client)["watchEnabled"] is enabled


def test_sync_route_toggles_and_release_disables(client):
    _login(client)

    off = _set_sync(client, False)
    assert off.status_code == 200
    assert off.get_json()["sync"]["enabled"] is False
    assert _status(client)["sync"]["enabled"] is False

    on = _set_sync(client, True)
    assert on.status_code == 200
    assert on.get_json()["sync"]["heldHere"] is True
    assert _status(client)["sync"]["enabled"] is True

    release = client.post(
        "/api/anilist/sync/release?client_id=b1&tab_id=t1", environ_base=REMOTE_ENV
    )
    assert release.get_json() == {"ok": True}
    assert _status(client)["sync"]["enabled"] is False

    bad = _set_sync(client, "yes")
    assert bad.status_code == 400
    assert bad.get_json() == {"ok": False, "error": "enabled boolean required"}

    no_tab = _set_sync(client, True, headers={"X-Client-Id": "b1"})
    assert no_tab.status_code == 400
    assert no_tab.get_json() == {"ok": False, "error": "tab_id_required"}
    assert _status(client)["sync"]["enabled"] is False


def test_sync_route_requires_login(client):
    response = _set_sync(client, True)

    assert response.status_code == 401
    assert response.get_json() == {"ok": False, "error": "not_logged_in"}


def test_host_login_is_forced_and_survives_release(client):
    login = _login(client, headers={"X-Client-Id": "h1"}, environ_base=LOCAL)
    _login(client)

    assert login["sync"]["forced"] is True

    release = "/api/anilist/sync/release?client_id=b1&tab_id=t1"
    client.post(release, environ_base=LOCAL)

    status = _status(client)
    assert status["sync"]["enabled"] is True
    assert status["sync"]["forced"] is True
    assert status["sync"]["heldHere"] is True

    client.post(release, environ_base=REMOTE_ENV)

    status = _status(client)
    assert status["sync"]["enabled"] is True
    assert status["sync"]["heldHere"] is False


def _host(client, method, path, **kwargs):
    return getattr(client, method)(path, environ_base=LOCAL, **kwargs)


def test_host_accounts_routes(client):
    _login(client)

    accounts = _host(client, "get", "/api/anilist/accounts")
    assert accounts.status_code == 200
    [account] = accounts.get_json()["accounts"]
    assert account["userId"] == 1
    assert account["username"] == "fichte"
    assert account["devices"] == [
        {"label": "Pixel 8 - Chrome", "local": False, "holding": True, "here": False}
    ]
    assert account["here"] is False
    assert "secret-token" not in str(accounts.get_json())

    off = _host(client, "post", "/api/anilist/accounts/1/sync", json={"enabled": False})
    assert off.status_code == 200
    assert off.get_json()["sync"]["enabled"] is False
    assert _status(client)["sync"]["enabled"] is False

    bad = _host(client, "post", "/api/anilist/accounts/1/sync", json={"enabled": "yes"})
    assert bad.status_code == 400
    assert bad.get_json() == {"ok": False, "error": "enabled boolean required"}

    unknown_sync = _host(client, "post", "/api/anilist/accounts/99/sync", json={"enabled": True})
    assert unknown_sync.status_code == 404
    assert unknown_sync.get_json() == {"ok": False, "error": "unknown_account"}

    removed = _host(client, "post", "/api/anilist/accounts/1/remove")
    assert removed.status_code == 200
    assert removed.get_json() == {"ok": True}
    status = _status(client)
    assert status["loggedIn"] is False
    assert status["notice"] == {"reason": "removed", "username": "fichte"}

    unknown = _host(client, "post", "/api/anilist/accounts/99/remove")
    assert unknown.status_code == 404
    assert unknown.get_json() == {"ok": False, "error": "unknown_account"}


def test_host_routes_reject_lan(client):
    _login(client)
    before = _status(client)

    responses = [
        client.get("/api/anilist/accounts", environ_base=REMOTE_ENV),
        client.post(
            "/api/anilist/accounts/1/sync", json={"enabled": False}, environ_base=REMOTE_ENV
        ),
        client.post("/api/anilist/accounts/1/remove", environ_base=REMOTE_ENV),
    ]

    for response in responses:
        assert response.status_code == 403
        assert response.get_json() == {"ok": False, "error": "host_only"}
    assert _status(client) == before
    assert (
        _host(client, "get", "/api/anilist/accounts").get_json()["accounts"][0]["enabled"] is True
    )


def test_rejected_token_in_route_drops_session_and_sets_notice(client, monkeypatch):
    _login(client)

    def rejected(user_id, token, media_ids, **kwargs):
        raise anilist_sync.TokenRejected(token)

    monkeypatch.setattr(anilist_sync, "fetch_list_status_batch", rejected)

    response = client.post(
        "/api/anilist/list_status", json={"mediaIds": [1]}, headers=REMOTE, environ_base=REMOTE_ENV
    )

    assert response.status_code == 401
    assert response.get_json() == {"ok": False, "error": "login_expired"}
    status = _status(client)
    assert status["loggedIn"] is False
    assert status["notice"] == {"reason": "revoked", "username": "fichte"}

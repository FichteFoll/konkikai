"""Malformed request bodies must answer 400, not 500."""

from __future__ import annotations

import pytest

from konkikai.web import server
from konkikai.web.dual_server import ENV_KEY
from konkikai.web.request_body import json_object


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"json": {"a": 1}}, {"a": 1}),
        ({"json": [1, 2]}, {}),
        ({"json": "text"}, {}),
        ({"data": "{not json", "content_type": "application/json"}, {}),
        ({"data": '{"a": 1}', "content_type": "text/plain"}, {}),
        ({}, {}),
    ],
    ids=["object", "array", "string", "malformed", "wrong-content-type", "empty"],
)
def test_json_object(kwargs, expected):
    with server.app.test_request_context("/", method="POST", **kwargs):
        assert json_object() == expected


@pytest.fixture
def client():
    return server.app.test_client()


@pytest.mark.parametrize(
    "kwargs",
    [{"json": [1]}, {"data": "1", "content_type": "text/plain"}],
    ids=["array", "wrong-content-type"],
)
def test_set_index_rejects_non_object_body(client, kwargs):
    assert client.post("/api/syncplay_set_index", **kwargs).status_code == 400


def test_playlist_rejects_array_body(client, monkeypatch):
    monkeypatch.setattr(server, "_sp", object)
    response = client.post("/api/syncplay_playlist", json=["a.mkv"])
    assert response.status_code == 400


def test_servers_rejects_array_body(client):
    response = client.post(
        "/api/syncplay_servers", json=["host:8999"], environ_base={ENV_KEY: "local"}
    )
    assert response.status_code == 400


def test_recent_rooms_rejects_array_body(client):
    response = client.post(
        "/api/syncplay_recent_rooms",
        json=[{"server": "h:1", "room": "r"}],
        environ_base={ENV_KEY: "local"},
    )
    assert response.status_code == 400

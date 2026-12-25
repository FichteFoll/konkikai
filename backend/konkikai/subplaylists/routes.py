"""``/api/subplaylists``: the snapshot, the actions and the views of the sub-playlists."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import Flask, jsonify, request

from konkikai import subplaylists
from konkikai.subplaylists.manager import SubplaylistError, SubplaylistManager
from konkikai.web import events
from konkikai.web.client_identity import client_key
from konkikai.web.dual_server import is_local_request
from konkikai.web.request_body import json_object

_ACTIONS: dict[str, Callable[[SubplaylistManager, dict[str, Any]], dict[str, Any]]] = {
    "create": lambda m, body: {"id": m.create(body.get("name"))},
    "rename": lambda m, body: m.rename(body.get("id"), body.get("name")) or {},
    "reorder": lambda m, body: m.reorder(body.get("ids")) or {},
    "delete": lambda m, body: m.delete(body.get("id")),
    "restore": lambda m, body: (
        m.restore(body.get("id"), body.get("name"), body.get("index"), body.get("playlist")) or {}
    ),
    "clear_played": lambda m, body: {"removed": m.clear_played(body.get("id"))},
    "played_rule": lambda m, body: (
        m.set_played_rule(body.get("position_percent"), body.get("played_percent")) or {}
    ),
}


def register_subplaylists(app: Flask) -> None:
    @app.route("/api/subplaylists", methods=["GET"])
    def get_subplaylists():
        """The snapshot; ``?view=<id>`` also renews this client's poll view of that list."""
        manager = subplaylists.get_manager()
        if view := request.args.get("view"):
            manager.poll_view(client_key(), view)
        return jsonify(manager.snapshot())

    @app.route("/api/subplaylists", methods=["POST"])
    def post_subplaylists():
        body = json_object()
        name = body.get("action")
        action = _ACTIONS.get(name) if isinstance(name, str) else None
        if action is None:
            return jsonify({"ok": False, "error": "unknown_action"}), 400
        # The played rule lives in the host-only Settings, Room tab.
        if name == "played_rule" and not is_local_request():
            return jsonify({"ok": False, "error": "host_only"}), 403
        try:
            answer = action(subplaylists.get_manager(), body)
        except SubplaylistError as e:
            return jsonify({"ok": False, "error": e.error}), e.status
        return jsonify({"ok": True, **answer})

    @app.route("/api/subplaylists/view", methods=["POST"])
    def post_subplaylists_view():
        """The list a stream's tab shows, until the stream ends."""
        body = json_object()
        stream, list_id = body.get("stream"), body.get("list")
        if not isinstance(stream, str) or not events.get_hub().has_stream(stream):
            return jsonify({"ok": False, "error": "unknown_stream"}), 404
        if list_id is not None and not isinstance(list_id, str):
            return jsonify({"ok": False, "error": "invalid_value"}), 400
        manager = subplaylists.get_manager()
        manager.set_view(stream, list_id)
        # The stream may have closed since the check, after its close listener ran.
        if not events.get_hub().has_stream(stream):
            manager.end_stream(stream)
        return jsonify({"ok": True})

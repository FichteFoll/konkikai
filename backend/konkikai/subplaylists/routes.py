"""``/api/subplaylists``: the snapshot and the actions of the sub-playlists."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flask import Flask, jsonify

from konkikai import subplaylists
from konkikai.anilist import sync as anilist_sync
from konkikai.subplaylists.manager import SubplaylistError, SubplaylistManager
from konkikai.web.dual_server import is_local_request
from konkikai.web.request_body import json_object

# Each takes the manager, the request body and who made the request, for the room log.
_ACTIONS: dict[str, Callable[[SubplaylistManager, dict[str, Any], str | None], dict[str, Any]]] = {
    "create": lambda m, body, actor: {"id": m.create(body.get("name"), actor=actor)},
    "rename": lambda m, body, actor: m.rename(body.get("id"), body.get("name"), actor=actor) or {},
    "reorder": lambda m, body, _actor: m.reorder(body.get("ids")) or {},
    "delete": lambda m, body, actor: m.delete(body.get("id"), actor=actor),
    "restore": lambda m, body, actor: (
        m.restore(
            body.get("id"),
            body.get("name"),
            body.get("index"),
            body.get("playlist"),
            actor=actor,
        )
        or {}
    ),
    "clear_played": lambda m, body, actor: {"removed": m.clear_played(body.get("id"), actor=actor)},
    "played_rule": lambda m, body, _actor: (
        m.set_played_rule(body.get("position_percent"), body.get("played_percent")) or {}
    ),
}


def register_subplaylists(app: Flask) -> None:
    @app.route("/api/subplaylists", methods=["GET"])
    def get_subplaylists():
        return jsonify(subplaylists.get_manager().snapshot())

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
            manager = subplaylists.get_manager()
            actor = manager.own_name() if is_local_request() else anilist_sync.request_actor()
            answer = action(manager, body, actor)
        except SubplaylistError as e:
            return jsonify({"ok": False, "error": e.error}), e.status
        return jsonify({"ok": True, **answer})

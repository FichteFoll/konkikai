"""HTTP routes for SFTP browsing, search and downloads (``/api/ftp/*``)."""

from __future__ import annotations

import logging

from flask import Flask, jsonify, request

from konkikai.media.sftp import (
    connection,
    credentials,
    downloads,
    index,
    listing,
    search,
    settings,
)
from konkikai.web.dual_server import is_local_request
from konkikai.web.request_body import json_object

logger = logging.getLogger(__name__)


def register_routes(app: Flask) -> None:
    @app.get("/api/ftp/list")
    def ftp_list():
        """List a single FTP directory for the FTP browse tab (non-recursive).

        Listings are served from the folder listing cache;
        `refresh=1` (or `true`) discards that whole cache and the search index first.
        """
        path = request.args.get("path") or "/"
        refresh = request.args.get("refresh", "").lower() in {"1", "true"}
        if refresh:
            index.clear()
        try:
            return jsonify(listing.list_dir(path, refresh=refresh))
        except Exception as e:
            logger.warning("FTP list failed for %r: %s", path, e)
            return jsonify(
                {
                    "ok": False,
                    "error": "list_failed",
                    "message": str(e),
                    "path": path,
                    "entries": [],
                }
            )

    @app.get("/api/ftp/search")
    def ftp_search():
        q = (request.args.get("q") or "").strip()
        result = search.unified_search(q)
        # Soft-fail: always 200 with ok flag so the UI can keep working
        return jsonify(result)

    @app.post("/api/ftp/download")
    def ftp_download():
        body = json_object()
        path = body.get("path")
        if not isinstance(path, str):
            return jsonify({"ok": False, "error": "path required"}), 400
        result = downloads.start_download(path)
        return jsonify(result), 409 if result.get("error") == "shutting_down" else 200

    @app.post("/api/ftp/download/cancel")
    def ftp_download_cancel():
        path = json_object().get("path")
        if not isinstance(path, str):
            return jsonify({"ok": False, "error": "path required"}), 400
        body, status = downloads.cancel_download(path)
        return jsonify(body), status

    @app.post("/api/ftp/download/pause")
    def ftp_download_pause():
        path = json_object().get("path")
        if not isinstance(path, str):
            return jsonify({"ok": False, "error": "path required"}), 400
        body, status = downloads.pause_download(path)
        return jsonify(body), status

    @app.post("/api/ftp/download/resume")
    def ftp_download_resume():
        path = json_object().get("path")
        if not isinstance(path, str):
            return jsonify({"ok": False, "error": "path required"}), 400
        body, status = downloads.resume_download(path)
        return jsonify(body), status

    @app.post("/api/ftp/download/move")
    def ftp_download_move():
        body = json_object()
        path, position = body.get("path"), body.get("index")
        if not isinstance(path, str):
            return jsonify({"ok": False, "error": "path required"}), 400
        # bool is an int subclass, but `true` is no position.
        if not isinstance(position, int) or isinstance(position, bool):
            return jsonify({"ok": False, "error": "index required"}), 400
        body, status = downloads.move_download(path, position)
        return jsonify(body), status

    @app.post("/api/ftp/partial/resume")
    def ftp_partial_resume():
        name = json_object().get("name")
        base = connection.basename(name) if isinstance(name, str) else ""
        # `connection.basename` returns "/" unchanged, and "." or ".." would leave the download directory.
        if not base.strip() or base in {".", ".."} or "/" in base:
            return jsonify({"ok": False, "error": "name required"}), 400
        body, status = downloads.resume_partial(settings.download_dir() / base)
        return jsonify(body), status

    @app.get("/api/ftp/downloads")
    def ftp_downloads():
        return jsonify(downloads.downloads_snapshot())

    @app.post("/api/ftp/downloads/clear")
    def ftp_downloads_clear():
        return jsonify({"ok": True, "removed": downloads.clear_finished_downloads()})

    @app.get("/api/ftp/password")
    def ftp_password():
        """Whether a password is saved for the configured server and user, never the password."""
        if not is_local_request():
            return _host_only()
        try:
            saved = credentials.has_saved_password(*connection.parse_endpoint())
        except credentials.KeyringUnavailableError as e:
            return jsonify({"ok": False, "error": str(e)}), 500
        return jsonify({"ok": True, "saved": saved})

    @app.post("/api/ftp/password")
    def ftp_set_password():
        """Body: `{"password": str}`; `""` removes the saved one."""
        if not is_local_request():
            return _host_only()
        password = json_object().get("password")
        if not isinstance(password, str):
            return jsonify({"ok": False, "error": "password must be a string"}), 400
        try:
            credentials.save_password(*connection.parse_endpoint(), password)
        except ValueError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
        except credentials.KeyringUnavailableError as e:
            return jsonify({"ok": False, "error": str(e)}), 500
        login_changed()
        return jsonify({"ok": True, "saved": bool(password)})

    @app.get("/api/ftp/status")
    def ftp_status():
        return jsonify(
            {
                "search_configured": bool(settings.search_script() or settings.configured_host()),
                "search_source": _search_source(),
                "search_script": settings.search_script() or None,
                "index_root": settings.index_root() or None,
                "ftp_host": connection.server_hostname() if settings.configured_host() else None,
                "ftp_port": connection.server_port(),
                "protocol": "sftp",
                "download_dir": str(settings.download_dir()),
            }
        )


def login_changed() -> None:
    """Drop the session, listings and failures of the previous login."""
    connection.close_session()
    listing.clear()
    index.clear()


def _host_only():
    return jsonify({"ok": False, "error": "only the host can change the SFTP login"}), 403


def _search_source() -> str | None:
    if settings.search_script():
        return "script"
    return "index" if settings.configured_host() else None

"""
FTP search + background download for PlayerCTL-Web.

Search never walks the FTP tree — catalog queries go through the catalog HTTP API
(server + cloud), matching the search helper script.

Interactive FTP browse lists a single directory at a time via FTP (user
navigation only). Recursive search / tree walks are not performed.

Env:
  SEARCH_API_HOST      default https://sftp.example.com:8443
  SEARCH_API_COOKIE    cookie header value for the search API (required for search)
  FTP_HOST             FTP hostname used for downloads (netrc authenticators)
  FTP_DOWNLOAD_DIR     local download root (default ~/PlayerCTL Downloads)

FTP credentials come from ~/.netrc for FTP_HOST (machine … login … password …).
"""

from __future__ import annotations

import html as html_lib
import logging
import netrc
import os
import re
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request

logger = logging.getLogger(__name__)

MAX_RESULTS = 2000

# path -> {status, error?, local_path?}
_downloads: dict[str, dict[str, Any]] = {}
_downloads_lock = threading.Lock()


def _host() -> str:
    return (os.environ.get("SEARCH_API_HOST") or "https://sftp.example.com:8443").rstrip("/")


def _cookie() -> str:
    return (os.environ.get("SEARCH_API_COOKIE") or "").strip()


def _ftp_host() -> str:
    return (os.environ.get("FTP_HOST") or "").strip()


def _download_dir() -> Path:
    raw = (os.environ.get("FTP_DOWNLOAD_DIR") or "~/PlayerCTL Downloads").strip()
    return Path(raw).expanduser().resolve()


def _ssl_ctx() -> ssl.SSLContext:
    # Search host uses a self-signed / mismatched cert (same as the search helper script with --insecure).
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _http_get(url: str, timeout: float = 20.0) -> tuple[int, bytes]:
    headers = {
        "User-Agent": "PlayerCTL-Web/1.0 (ftp_search)",
        "Accept": "application/json, text/html, */*",
    }
    cookie = _cookie()
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as e:
        body = e.read() if hasattr(e, "read") else b""
        return int(e.code), body


def _basename(path: str) -> str:
    p = path.replace("\\", "/").rstrip("/")
    return p.split("/")[-1] if p else path


def _search_server_files(q: str) -> list[dict[str, Any]]:
    """GET /api/server/files → filter .files[] by substring (no FTP walk)."""
    status, body = _http_get(f"{_host()}/api/server/files")
    if status != 200:
        raise RuntimeError(f"server catalog HTTP {status}")
    import json

    data = json.loads(body.decode("utf-8", errors="replace"))
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, list):
        # Some deployments may return a flat list — soft empty
        return []
    needle = q.casefold()
    out: list[dict[str, Any]] = []
    for item in files:
        if not isinstance(item, str):
            continue
        if needle not in item.casefold() and needle not in _basename(item).casefold():
            continue
        out.append(
            {
                "name": _basename(item),
                "path": item,
                "source": "server",
            }
        )
        if len(out) >= MAX_RESULTS:
            break
    return out


def _parse_path_from_html(raw: bytes) -> str | None:
    text = raw.decode("utf-8", errors="replace")
    # hq 'input' attr value — first input value
    m = re.search(r'<input[^>]*\svalue=["\']([^"\']+)["\']', text, re.I)
    if m:
        return html_lib.unescape(m.group(1)).strip() or None
    m = re.search(r"value=([^\s>]+)", text, re.I)
    if m:
        return html_lib.unescape(m.group(1).strip("\"'")) or None
    # plain text body
    line = text.strip().splitlines()[0].strip() if text.strip() else ""
    return line or None


def _search_cloud_files(q: str) -> list[dict[str, Any]]:
    """GET /api/cloud/v2/search/<term>?folder=false → [{title, path}, …]."""
    import json

    term = urllib.parse.quote(q, safe="")
    # Prefer cloud v2 (current UI); fall back to legacy /api/cloud/…
    urls = [
        f"{_host()}/api/cloud/v2/search/{term}?folder=false",
        f"{_host()}/api/cloud/search/{term}?folder=false",
    ]
    data = None
    last_err: Exception | None = None
    for url in urls:
        try:
            status, body = _http_get(url)
            if status != 200:
                last_err = RuntimeError(f"cloud search HTTP {status}")
                continue
            text = body.decode("utf-8", errors="replace").strip()
            if not text:
                last_err = RuntimeError("cloud search empty body")
                continue
            parsed = json.loads(text)
            if isinstance(parsed, list):
                data = parsed
                break
            last_err = RuntimeError("cloud search: unexpected JSON shape")
        except Exception as e:
            last_err = e
            continue
    if data is None:
        raise RuntimeError(str(last_err) if last_err else "cloud search failed")

    out: list[dict[str, Any]] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        title = entry.get("title")
        path = entry.get("path")
        # Legacy shape: {title, id} without path — skip path resolution (broken host)
        if not isinstance(path, str) or not path.strip():
            if isinstance(title, str) and title.strip():
                path = title.strip()
            else:
                continue
        path = path.strip()
        name = _basename(path)
        if isinstance(title, str) and title.strip():
            # Prefer filename from path; keep title for display subline
            display_title = title.strip()
        else:
            display_title = name
        out.append(
            {
                "name": name or display_title,
                "path": path,
                "source": "cloud",
                "title": display_title,
            }
        )
        if len(out) >= MAX_RESULTS:
            break
    return out


def unified_search(q: str) -> dict[str, Any]:
    q = " ".join((q or "").split())
    if len(q) < 2:
        return {"ok": False, "error": "query_too_short", "results": []}

    if not _cookie():
        return {
            "ok": False,
            "error": "not_configured",
            "message": "SEARCH_API_COOKIE is not set",
            "results": [],
        }

    server_hits: list[dict[str, Any]] = []
    cloud_hits: list[dict[str, Any]] = []
    warnings: list[str] = []

    try:
        server_hits = _search_server_files(q)
    except Exception as e:
        logger.info("FTP server search unavailable: %s", e)
        warnings.append(f"server: {e}")

    try:
        cloud_hits = _search_cloud_files(q)
    except Exception as e:
        logger.info("FTP cloud search unavailable: %s", e)
        warnings.append(f"cloud: {e}")

    if not server_hits and not cloud_hits and warnings:
        return {
            "ok": False,
            "error": "offline",
            "message": "FTP search is offline or unreachable",
            "detail": warnings,
            "results": [],
        }

    # Server priority: first path wins (by basename key, then full path)
    by_base: dict[str, dict[str, Any]] = {}
    for hit in server_hits:
        key = hit["name"].casefold()
        if key not in by_base:
            by_base[key] = hit
    for hit in cloud_hits:
        key = hit["name"].casefold()
        if key not in by_base:
            by_base[key] = hit

    results = list(by_base.values())
    results.sort(key=lambda h: h["name"].casefold())
    truncated = len(results) >= MAX_RESULTS
    return {
        "ok": True,
        "results": results[:MAX_RESULTS],
        "count": min(len(results), MAX_RESULTS),
        "truncated": truncated,
        "warnings": warnings,
    }


def _netrc_auth(host: str) -> tuple[str, str] | None:
    try:
        nrc = netrc.netrc()
    except (FileNotFoundError, netrc.NetrcParseError) as e:
        logger.warning("netrc unavailable: %s", e)
        return None
    # Try exact host, then without port
    for candidate in (host, host.split(":")[0]):
        auth = nrc.authenticators(candidate)
        if auth:
            login, _account, password = auth
            if login and password:
                return login, password
    return None



def _ftp_connect():
    """Open an authenticated FTP connection using FTP_HOST + ~/.netrc."""
    import ftplib

    host = _ftp_host()
    if not host:
        raise RuntimeError("FTP_HOST is not set")
    auth = _netrc_auth(host)
    if not auth:
        raise RuntimeError(f"No ~/.netrc credentials for {host}")
    login, password = auth

    hostname = host
    port = 21
    if ":" in host and not host.startswith("["):
        h, _, p = host.rpartition(":")
        if p.isdigit():
            hostname, port = h, int(p)

    ftp = ftplib.FTP()
    ftp.connect(hostname, port, timeout=60)
    ftp.login(login, password)
    ftp.set_pasv(True)
    return ftp


def _normalize_ftp_path(path: str) -> str:
    """Reject .. and normalize to absolute-style FTP path."""
    raw = (path or "").replace("\\", "/").strip()
    if raw in ("", "."):
        return "/"
    parts = []
    for part in raw.split("/"):
        if not part or part == ".":
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/" + "/".join(parts) if parts else "/"


def list_ftp_dir(path: str = "/") -> dict:
    """List one FTP directory (non-recursive)."""
    target = _normalize_ftp_path(path)
    ftp = _ftp_connect()
    try:
        entries = []
        try:
            for name, facts in ftp.mlsd(target if target != "/" else "/"):
                if name in (".", "..") or name.startswith("."):
                    continue
                typ = (facts.get("type") or "").lower()
                if typ in ("dir", "cdir", "pdir"):
                    entries.append({"name": name, "type": "dir"})
                else:
                    entries.append({"name": name, "type": "file"})
        except Exception:
            lines = []
            try:
                ftp.dir(target if target != "/" else "/", lines.append)
            except Exception:
                ftp.cwd(target if target != "/" else "/")
                ftp.dir(lines.append)
            for line in lines:
                parts = line.split(maxsplit=8)
                if len(parts) < 9:
                    name = parts[-1] if parts else line.strip()
                    if not name or name in (".", "..") or name.startswith("."):
                        continue
                    entries.append({"name": name, "type": "file"})
                    continue
                flag, name = parts[0], parts[8]
                if name in (".", "..") or name.startswith("."):
                    continue
                entries.append(
                    {
                        "name": name,
                        "type": "dir" if flag.startswith("d") else "file",
                    }
                )

        dirs = sorted(
            (e for e in entries if e["type"] == "dir"),
            key=lambda e: e["name"].casefold(),
        )
        files = sorted(
            (e for e in entries if e["type"] == "file"),
            key=lambda e: e["name"].casefold(),
        )
        MAX_LIST = 1000
        combined = dirs + files
        truncated = len(combined) > MAX_LIST
        combined = combined[:MAX_LIST]
        return {
            "ok": True,
            "path": target,
            "entries": combined,
            "truncated": truncated,
        }
    finally:
        try:
            ftp.quit()
        except Exception:
            try:
                ftp.close()
            except Exception:
                pass


def _ftp_download(remote_path: str, local_path: Path) -> None:
    local_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = local_path.with_suffix(local_path.suffix + ".part")
    ftp = _ftp_connect()
    try:
        rp = remote_path
        with open(tmp, "wb") as f:
            ftp.retrbinary(f"RETR {rp}", f.write)
        tmp.replace(local_path)
    finally:
        try:
            ftp.quit()
        except Exception:
            try:
                ftp.close()
            except Exception:
                pass


def start_download(remote_path: str) -> dict[str, Any]:
    remote_path = (remote_path or "").strip()
    if not remote_path:
        return {"ok": False, "error": "path_required"}

    name = _basename(remote_path)
    dest = _download_dir() / name

    with _downloads_lock:
        cur = _downloads.get(remote_path)
        if cur and cur.get("status") in ("queued", "downloading"):
            return {
                "ok": True,
                "status": cur["status"],
                "path": remote_path,
                "name": name,
                "local_path": str(dest),
                "message": "Download already in progress",
            }
        if dest.is_file() and dest.stat().st_size > 0:
            _downloads[remote_path] = {
                "status": "done",
                "local_path": str(dest),
                "name": name,
            }
            return {
                "ok": True,
                "status": "done",
                "path": remote_path,
                "name": name,
                "local_path": str(dest),
                "message": "Already downloaded",
            }
        _downloads[remote_path] = {
            "status": "queued",
            "name": name,
            "local_path": str(dest),
        }

    def worker() -> None:
        with _downloads_lock:
            _downloads[remote_path] = {
                "status": "downloading",
                "name": name,
                "local_path": str(dest),
            }
        try:
            _ftp_download(remote_path, dest)
            with _downloads_lock:
                _downloads[remote_path] = {
                    "status": "done",
                    "name": name,
                    "local_path": str(dest),
                }
            logger.info("FTP download done: %s → %s", remote_path, dest)
        except Exception as e:
            logger.warning("FTP download failed for %s: %s", remote_path, e)
            with _downloads_lock:
                _downloads[remote_path] = {
                    "status": "error",
                    "name": name,
                    "local_path": str(dest),
                    "error": str(e),
                }

    threading.Thread(target=worker, name=f"ftp-dl-{name[:40]}", daemon=True).start()
    return {
        "ok": True,
        "status": "queued",
        "path": remote_path,
        "name": name,
        "local_path": str(dest),
    }


def register_ftp_search(app: Flask) -> None:
    @app.get("/api/ftp/list")
    def ftp_list():
        """List a single FTP directory for the FTP browse tab (non-recursive)."""
        path = request.args.get("path") or "/"
        try:
            return jsonify(list_ftp_dir(path))
        except Exception as e:
            logger.info("FTP list failed for %r: %s", path, e)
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
        result = unified_search(q)
        # Soft-fail: always 200 with ok flag so the UI can keep working
        return jsonify(result)

    @app.post("/api/ftp/download")
    def ftp_download():
        body = request.get_json(silent=True) or {}
        path = body.get("path") if isinstance(body, dict) else None
        if not isinstance(path, str):
            return jsonify({"ok": False, "error": "path required"}), 400
        return jsonify(start_download(path))

    @app.get("/api/ftp/status")
    def ftp_status():
        return jsonify(
            {
                "search_configured": bool(_cookie()),
                "host": _host(),
                "ftp_host": _ftp_host() or None,
                "download_dir": str(_download_dir()),
            }
        )

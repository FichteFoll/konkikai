"""
catalog search + SFTP browse/download for PlayerCTL-Web.

Search never walks the remote tree — catalog queries use the catalog HTTP API
(server + cloud v2), matching the search helper script.

Interactive browse lists one SFTP directory at a time (user navigation only).

Env:
  SEARCH_API_HOST      default https://sftp.example.com:8443
  SEARCH_API_COOKIE    cookie header value for the search API (required for search)
  FTP_HOST / SFTP_HOST SFTP hostname (default sftp.example.com)
  FTP_PORT / SFTP_PORT SFTP port (default 22)
  FTP_TIMEOUT          socket timeout seconds (default 90)
  FTP_DOWNLOAD_DIR     local download root (default ~/PlayerCTL Downloads)

Credentials from ~/.netrc. Machine may be the bare host, host:port, or
sftp://host:port (as used by lftp).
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
# FIFO of remote_path strings waiting to run; at most MAX_CONCURRENT active.
_download_queue: list[str] = []
_download_active = 0
MAX_CONCURRENT_DOWNLOADS = 2


def _host() -> str:
    return (os.environ.get("SEARCH_API_HOST") or "https://sftp.example.com:8443").rstrip("/")


def _cookie() -> str:
    return (os.environ.get("SEARCH_API_COOKIE") or "").strip()


def _ftp_host() -> str:
    return (
        os.environ.get("SFTP_HOST")
        or os.environ.get("FTP_HOST")
        or "sftp.example.com"
    ).strip()


def _download_dir() -> Path:
    raw = (os.environ.get("FTP_DOWNLOAD_DIR") or "~/PlayerCTL Downloads").strip()
    return Path(raw).expanduser().resolve()


def _ssl_ctx() -> ssl.SSLContext:
    # Search host uses a self-signed / mismatched cert (same as the search helper script with --insecure).
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _http_get(url: str, timeout: float = 45.0) -> tuple[int, bytes]:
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



def _ftp_port() -> int:
    for key in ("SFTP_PORT", "FTP_PORT"):
        raw = (os.environ.get(key) or "").strip()
        if raw.isdigit():
            return int(raw)
    host = _ftp_host()
    if ":" in host and not host.startswith("["):
        _h, _, p = host.rpartition(":")
        if p.isdigit():
            return int(p)
    return 22


def _ftp_hostname() -> str:
    host = _ftp_host()
    if ":" in host and not host.startswith("["):
        h, _, p = host.rpartition(":")
        if p.isdigit():
            return h
    return host


def _netrc_auth(host: str) -> tuple[str, str] | None:
    try:
        nrc = netrc.netrc()
    except (FileNotFoundError, netrc.NetrcParseError) as e:
        logger.warning("netrc unavailable: %s", e)
        return None
    port = _ftp_port()
    bare = host.split(":")[0]
    candidates = [
        host,
        bare,
        f"{bare}:{port}",
        f"sftp://{bare}",
        f"sftp://{bare}:{port}",
        f"sftp://{host}",
    ]
    try:
        for machine in list((nrc.hosts or {}).keys()):
            if bare in machine and machine not in candidates:
                candidates.append(machine)
    except Exception:
        pass
    for candidate in candidates:
        auth = nrc.authenticators(candidate)
        if auth:
            login, _account, password = auth
            if login and password is not None:
                return login, password
    return None


def _sftp_connect():
    """Open SFTP client (paramiko) using host/port + ~/.netrc."""
    try:
        import paramiko
    except ImportError as e:
        raise RuntimeError(
            "paramiko is required for SFTP browse/download (pip install paramiko)"
        ) from e

    host = _ftp_hostname()
    port = _ftp_port()
    auth = _netrc_auth(host)
    if not auth:
        raise RuntimeError(
            f"No ~/.netrc credentials for {host} "
            f"(tried host, host:port, sftp://host:port)"
        )
    login, password = auth
    timeout = float(os.environ.get("FTP_TIMEOUT") or "300")

    transport = paramiko.Transport((host, port))
    transport.banner_timeout = timeout
    transport.auth_timeout = timeout
    # Large transfers + SFTP server: avoid mid-transfer rekey / tiny windows
    try:
        transport.default_window_size = paramiko.common.MAX_WINDOW_SIZE
        transport.packetizer.REKEY_BYTES = pow(2, 40)
        transport.packetizer.REKEY_PACKETS = pow(2, 40)
    except Exception:
        pass
    transport.connect(username=login, password=password)
    sftp = paramiko.SFTPClient.from_transport(transport)
    if sftp is None:
        transport.close()
        raise RuntimeError("SFTP negotiation failed")
    sftp._playerctl_transport = transport  # type: ignore[attr-defined]
    return sftp


def _sftp_close(sftp) -> None:
    try:
        sftp.close()
    except Exception:
        pass
    transport = getattr(sftp, "_playerctl_transport", None)
    if transport is not None:
        try:
            transport.close()
        except Exception:
            pass


def _normalize_ftp_path(path: str) -> str:
    """Normalize to absolute-style path without '..' segments."""
    raw = (path or "").replace("\\", "/").strip()
    if raw in ("", "."):
        return "/"
    parts: list[str] = []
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
    """List one SFTP directory (non-recursive)."""
    import stat as stat_mod

    target = _normalize_ftp_path(path)
    sftp = _sftp_connect()
    try:
        remote = "." if target == "/" else target.lstrip("/")
        try:
            attrs = sftp.listdir_attr(remote if remote else ".")
        except FileNotFoundError:
            attrs = sftp.listdir_attr(target)
        entries: list[dict[str, str]] = []
        for a in attrs:
            name = a.filename
            if not name or name in (".", "..") or name.startswith("."):
                continue
            is_dir = bool(a.st_mode and stat_mod.S_ISDIR(a.st_mode))
            entries.append({"name": name, "type": "dir" if is_dir else "file"})
        dirs = sorted(
            (e for e in entries if e["type"] == "dir"),
            key=lambda e: e["name"].casefold(),
        )
        files = sorted(
            (e for e in entries if e["type"] == "file"),
            key=lambda e: e["name"].casefold(),
        )
        MAX_LIST = 2000
        combined = dirs + files
        truncated = len(combined) > MAX_LIST
        combined = combined[:MAX_LIST]
        logger.info("SFTP list ok path=%s entries=%d", target, len(combined))
        return {
            "ok": True,
            "path": target,
            "entries": combined,
            "truncated": truncated,
        }
    finally:
        _sftp_close(sftp)


def _ftp_download(remote_path: str, local_path: Path) -> None:
    """Download over SFTP with curl, writing directly to the final filename.

    Syncplay (and mpv) can read the file as it grows — no .part staging.
    curl is used instead of paramiko get: the SFTP server with paramiko aborts ~1–2MB
    with [Errno 9] Bad file descriptor.
    """
    import subprocess
    import tempfile
    from urllib.parse import quote

    local_path.parent.mkdir(parents=True, exist_ok=True)

    cleaned = " ".join((remote_path or "").split())
    norm = _normalize_ftp_path(cleaned)
    remote = norm.lstrip("/")
    if not remote:
        raise RuntimeError("empty remote path")

    host = _ftp_hostname()
    port = _ftp_port()
    auth = _netrc_auth(host)
    if not auth:
        raise RuntimeError(f"No ~/.netrc credentials for {host}")
    login, password = auth

    # Percent-encode each path segment (keep slashes)
    url_path = "/".join(quote(seg, safe="") for seg in remote.split("/"))
    url = f"sftp://{host}:{port}/{url_path}"

    timeout = float(os.environ.get("FTP_TIMEOUT") or "0")  # 0 = unlimited in curl

    netrc_path = None
    try:
        # curl --netrc-file avoids putting the password on the process argv
        fd, netrc_path = tempfile.mkstemp(prefix="playerctl_sftp_", text=True)
        with os.fdopen(fd, "w") as fh:
            fh.write(f"machine {host} login {login} password {password}\n")
        os.chmod(netrc_path, 0o600)

        cmd = [
            "curl",
            "-sS",
            "-k",  # SFTP server host key is not in known_hosts
            "--netrc-file",
            netrc_path,
            "--connect-timeout",
            "30",
            "--max-time",
            str(int(timeout) if timeout > 0 else 0),
            # Write as data arrives so players can read a growing file
            "-o",
            str(local_path),
            url,
        ]
        logger.info("SFTP curl download start → %s", local_path.name)
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip() or f"curl exit {proc.returncode}"
            # Remove empty/partial broken file on hard failure
            try:
                if local_path.is_file() and local_path.stat().st_size == 0:
                    local_path.unlink()
            except OSError:
                pass
            raise RuntimeError(err)
        size = local_path.stat().st_size if local_path.is_file() else 0
        if size <= 0:
            raise RuntimeError("download produced empty file")
        logger.info(
            "SFTP download ok remote=%s → %s (%d bytes)",
            remote,
            local_path,
            size,
        )
    finally:
        if netrc_path:
            try:
                os.unlink(netrc_path)
            except OSError:
                pass



def _pump_download_queue() -> None:
    """Start queued downloads until MAX_CONCURRENT_DOWNLOADS are active."""
    global _download_active
    while True:
        with _downloads_lock:
            if _download_active >= MAX_CONCURRENT_DOWNLOADS:
                return
            if not _download_queue:
                return
            remote_path = _download_queue.pop(0)
            info = _downloads.get(remote_path) or {}
            name = info.get("name") or _basename(remote_path)
            dest = Path(info["local_path"]) if info.get("local_path") else _download_dir() / name
            _downloads[remote_path] = {
                "status": "downloading",
                "name": name,
                "local_path": str(dest),
            }
            _download_active += 1
            active = _download_active
            queued = len(_download_queue)

        def worker(path: str = remote_path, dest_path: Path = dest, label: str = name) -> None:
            global _download_active
            try:
                logger.info(
                    "SFTP download running (%d active, %d queued): %s",
                    active,
                    queued,
                    label,
                )
                _ftp_download(path, dest_path)
                with _downloads_lock:
                    _downloads[path] = {
                        "status": "done",
                        "name": label,
                        "local_path": str(dest_path),
                    }
                logger.info("FTP download done: %s → %s", path, dest_path)
            except Exception as e:
                logger.warning("FTP download failed for %s: %s", path, e)
                with _downloads_lock:
                    _downloads[path] = {
                        "status": "error",
                        "name": label,
                        "local_path": str(dest_path),
                        "error": str(e),
                    }
            finally:
                with _downloads_lock:
                    _download_active = max(0, _download_active - 1)
                _pump_download_queue()

        threading.Thread(
            target=worker, name=f"ftp-dl-{name[:40]}", daemon=True
        ).start()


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
                "active": _download_active,
                "queued": len(_download_queue),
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
        if remote_path not in _download_queue:
            _download_queue.append(remote_path)
        position = _download_queue.index(remote_path) + 1
        will_wait = _download_active >= MAX_CONCURRENT_DOWNLOADS

    _pump_download_queue()

    with _downloads_lock:
        status = (_downloads.get(remote_path) or {}).get("status") or "queued"
        active = _download_active
        queued = len(_download_queue)

    return {
        "ok": True,
        "status": status,
        "path": remote_path,
        "name": name,
        "local_path": str(dest),
        "active": active,
        "queued": queued,
        "message": (
            "Download started"
            if status == "downloading"
            else f"Queued (position {position}, max {MAX_CONCURRENT_DOWNLOADS} concurrent)"
            if will_wait
            else "Queued"
        ),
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
                "ftp_host": _ftp_hostname() if _ftp_host() else None,
                "ftp_port": _ftp_port(),
                "protocol": "sftp",
                "download_dir": str(_download_dir()),
            }
        )

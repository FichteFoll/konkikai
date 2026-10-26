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
  SFTP_ROOT_SERVER     server share root (default empty)
  SFTP_ROOT_CLOUD      cloud share root (default empty)
  RCLONE_RC_ADDR       rclone rc address (default 127.0.0.1:5572); empty disables
  RCLONE_MOUNT_ROOT    local mount root used to map FTP_DOWNLOAD_DIR → vfs dir
                       (default /data → /data/PlayerCTL Downloads becomes
                       PlayerCTL Downloads)

Credentials from ~/.netrc. Machine may be the bare host, host:port, or
sftp://host:port (as used by lftp).
"""

from __future__ import annotations

import html as html_lib
import logging
import netrc
import os
import shutil
import subprocess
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

MAX_RESULTS = 5000
# Cached /api/server/files body — full catalog is ~1MB and slow to re-fetch.
_server_catalog_cache: list[str] | None = None
_server_catalog_cached_at = 0.0
_server_catalog_refreshing = False
_server_catalog_lock = threading.Lock()
# Serve stale catalog freely; only force a blocking fetch when missing or >24h.
_SERVER_CATALOG_HARD_TTL = 24 * 3600.0
# After this age, kick a background refresh while still serving the old list.
_SERVER_CATALOG_SOFT_TTL = 3600.0

# path -> {status, error?, local_path?}
_downloads: dict[str, dict[str, Any]] = {}
_downloads_lock = threading.Lock()
# FIFO of remote_path strings waiting to run; at most MAX_CONCURRENT active.
_download_queue: list[str] = []
_download_active = 0
MAX_CONCURRENT_DOWNLOADS = 2


def _ini() -> dict[str, str]:
    try:
        from playerctl_web.syncplay_ini import read_simulplay_settings
        return read_simulplay_settings()
    except Exception:
        return {}


def _host() -> str:
    # Legacy HTTP search host; preferred path is searchScript in [simulplay]
    return (os.environ.get("SEARCH_API_HOST") or "https://sftp.example.com:8443").rstrip("/")


def _cookie() -> str:
    return (os.environ.get("SEARCH_API_COOKIE") or "").strip()


def _ftp_host() -> str:
    ini = _ini()
    return (
        os.environ.get("SFTP_HOST")
        or os.environ.get("FTP_HOST")
        or ini.get("ftpHost")
        or "sftp.example.com"
    ).strip()


def _download_dir() -> Path:
    ini = _ini()
    raw = (
        os.environ.get("FTP_DOWNLOAD_DIR")
        or ini.get("ftpDownloadDir")
        or "~/PlayerCTL Downloads"
    ).strip()
    return Path(raw).expanduser().resolve()


def _rclone_rc() -> str:
    ini = _ini()
    return (
        os.environ.get("RCLONE_RC_ADDR")
        or ini.get("rcloneRcAddr")
        or ""
    ).strip()


def _search_script() -> str:
    ini = _ini()
    return (os.environ.get("SIMULPLAY_SEARCH_SCRIPT") or ini.get("searchScript") or "").strip()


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


def _sftp_root_server() -> str:
    return (os.environ.get("SFTP_ROOT_SERVER") or "").strip().strip("/")


def _sftp_root_cloud() -> str:
    return (
        os.environ.get("SFTP_ROOT_CLOUD") or ""
    ).strip().strip("/")


def _with_sftp_root(path: str, source: str) -> str:
    """catalog search paths are relative to Server/Cloud share roots — prepend for SFTP."""
    path = (path or "").replace("\\", "/").strip().lstrip("/")
    if not path:
        return path
    roots = (_sftp_root_server(), _sftp_root_cloud())
    # Already absolute under a known root
    low = path.casefold()
    for root in roots:
        if low == root.casefold() or low.startswith(root.casefold() + "/"):
            return path
    if source == "server":
        return f"{_sftp_root_server()}/{path}"
    if source == "cloud":
        return f"{_sftp_root_cloud()}/{path}"
    return path


def _basename(path: str) -> str:
    p = path.replace("\\", "/").rstrip("/")
    return p.split("/")[-1] if p else path


def _fetch_server_catalog() -> list[str]:
    """Blocking HTTP fetch of /api/server/files."""
    import json

    status, body = _http_get(f"{_host()}/api/server/files", timeout=60.0)
    if status != 200:
        raise RuntimeError(f"server catalog HTTP {status}")
    data = json.loads(body.decode("utf-8", errors="replace"))
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, list):
        files = []
    return [f for f in files if isinstance(f, str)]


def _store_server_catalog(files: list[str]) -> None:
    global _server_catalog_cache, _server_catalog_cached_at
    import time

    with _server_catalog_lock:
        _server_catalog_cache = files
        _server_catalog_cached_at = time.monotonic()
    logger.info("server catalog cached (%d files)", len(files))


def _refresh_server_catalog_bg() -> None:
    """Background refresh; single-flight."""
    global _server_catalog_refreshing
    try:
        files = _fetch_server_catalog()
        _store_server_catalog(files)
    except Exception as e:
        logger.info("server catalog background refresh failed: %s", e)
    finally:
        with _server_catalog_lock:
            _server_catalog_refreshing = False


def _load_server_catalog() -> list[str]:
    """Return server file list — prefer cache; block only if missing or >24h old.

    Soft-stale cache (older than 1h, younger than 24h) is served immediately and
    a background refresh is started. Catalog changes rarely; a later search picks
    up new files after the async refresh completes.
    """
    import time

    global _server_catalog_refreshing

    now = time.monotonic()
    with _server_catalog_lock:
        cache = _server_catalog_cache
        cached_at = _server_catalog_cached_at
        age = (now - cached_at) if cache is not None else None
        refreshing = _server_catalog_refreshing

    # Usable cache (< 24h): return immediately
    if cache is not None and age is not None and age < _SERVER_CATALOG_HARD_TTL:
        if age >= _SERVER_CATALOG_SOFT_TTL and not refreshing:
            with _server_catalog_lock:
                if not _server_catalog_refreshing:
                    _server_catalog_refreshing = True
                    threading.Thread(
                        target=_refresh_server_catalog_bg,
                        name="catalog-refresh",
                        daemon=True,
                    ).start()
                    logger.info(
                        "server catalog soft-stale (%.0fh) — background refresh",
                        age / 3600.0,
                    )
        return cache

    # No cache or hard-expired: must fetch before answering
    files = _fetch_server_catalog()
    _store_server_catalog(files)
    return files


def _search_server_files(q: str) -> list[dict[str, Any]]:
    """Filter cached /api/server/files files by substring (no FTP walk)."""
    files = _load_server_catalog()
    needle = q.casefold()
    out: list[dict[str, Any]] = []
    for item in files:
        if needle not in item.casefold():
            continue
        out.append(
            {
                "name": _basename(item),
                "path": _with_sftp_root(item, "server"),
                "source": "server",
            }
        )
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
    url = f"{_host()}/api/cloud/v2/search/{term}?folder=false"
    status, body = _http_get(url, timeout=30.0)
    if status != 200:
        raise RuntimeError(f"cloud search HTTP {status}")
    text = body.decode("utf-8", errors="replace").strip()
    if not text:
        raise RuntimeError("cloud search empty body")
    data = json.loads(text)
    if not isinstance(data, list):
        raise RuntimeError("cloud search: unexpected JSON shape")

    out: list[dict[str, Any]] = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        title = entry.get("title")
        path = entry.get("path")
        if not isinstance(path, str) or not path.strip():
            if isinstance(title, str) and title.strip():
                path = title.strip()
            else:
                continue
        path = path.strip()
        name = _basename(path)
        display_title = title.strip() if isinstance(title, str) and title.strip() else name
        out.append(
            {
                "name": name or display_title,
                "path": _with_sftp_root(path, "cloud"),
                "source": "cloud",
                "title": display_title,
            }
        )
    return out


def unified_search(q: str) -> dict[str, Any]:
    import time
    from concurrent.futures import ThreadPoolExecutor, as_completed

    q = " ".join((q or "").split())
    if len(q) < 2:
        return {"ok": False, "error": "query_too_short", "results": []}

    # Prefer external search script (handles its own auth) when configured
    script_hits = search_via_script(q)
    if script_hits:
        return {
            "ok": True,
            "results": script_hits,
            "count": len(script_hits),
            "source": "script",
        }

    if not _cookie():
        return {
            "ok": False,
            "error": "not_configured",
            "message": "Set searchScript in [simulplay] or SEARCH_API_COOKIE",
            "results": [],
        }

    t0 = time.monotonic()
    server_hits: list[dict[str, Any]] = []
    cloud_hits: list[dict[str, Any]] = []
    warnings: list[str] = []

    # Cloud is fast (~0.3–0.6s); server catalog is larger but cached. Run in parallel.
    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_server = pool.submit(_search_server_files, q)
        fut_cloud = pool.submit(_search_cloud_files, q)
        for fut, label in ((fut_server, "server"), (fut_cloud, "cloud")):
            try:
                hits = fut.result()
                if label == "server":
                    server_hits = hits
                else:
                    cloud_hits = hits
            except Exception as e:
                logger.info("FTP %s search unavailable: %s", label, e)
                warnings.append(f"{label}: {e}")

    if not server_hits and not cloud_hits and warnings:
        return {
            "ok": False,
            "error": "offline",
            "message": "FTP search is offline or unreachable",
            "detail": warnings,
            "results": [],
        }

    # Dedup by full path (not basename) — basename collapse was dropping releases.
    # Server wins when the same path appears in both.
    by_path: dict[str, dict[str, Any]] = {}
    for hit in cloud_hits:
        key = hit["path"].replace("\\", "/").casefold()
        by_path[key] = hit
    for hit in server_hits:
        key = hit["path"].replace("\\", "/").casefold()
        by_path[key] = hit  # server overwrites cloud

    results = list(by_path.values())
    results.sort(key=lambda h: h["name"].casefold())
    truncated = len(results) > MAX_RESULTS
    results = results[:MAX_RESULTS]
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    logger.info(
        "catalog search q=%r → %d hits (server=%d cloud=%d) in %dms%s",
        q,
        len(results),
        len(server_hits),
        len(cloud_hits),
        elapsed_ms,
        f" warnings={warnings}" if warnings else "",
    )
    return {
        "ok": True,
        "results": results,
        "count": len(results),
        "truncated": truncated,
        "warnings": warnings,
        "ms": elapsed_ms,
    }



def _parse_sftp_endpoint() -> tuple[str, int]:
    """Return (hostname, port) for SFTP — never the catalog https search URL.

    Accepts FTP_HOST/SFTP_HOST forms such as:
      sftp.example.com
      sftp.example.com:22
      sftp://sftp.example.com:22
      https://sftp.example.com:8443   → host only; port falls back to 22
    """
    raw = _ftp_host()
    port = 22
    for key in ("SFTP_PORT", "FTP_PORT"):
        env_port = (os.environ.get(key) or "").strip()
        if env_port.isdigit():
            port = int(env_port)
            break

    host = raw
    for prefix in ("sftp://", "ftp://", "ftps://", "https://", "http://"):
        if host.lower().startswith(prefix):
            host = host[len(prefix) :]
            break
    # drop path/query (https://host:8443/api/… or host/foo)
    host = host.split("/")[0].split("?")[0]
    # userinfo@host
    if "@" in host:
        host = host.rsplit("@", 1)[-1]

    if host.startswith("[") and "]" in host:
        # [ipv6]:port
        bracket, _, rest = host[1:].partition("]")
        host = bracket
        if rest.startswith(":") and rest[1:].isdigit():
            port = int(rest[1:])
    elif ":" in host:
        h, _, p = host.rpartition(":")
        if p.isdigit():
            # Ignore web ports — SFTP is 22 unless explicitly SFTP_PORT/FTP_PORT
            if p in ("22",) or (
                (os.environ.get("SFTP_PORT") or os.environ.get("FTP_PORT") or "").strip()
            ):
                host, port = h, int(p)
            else:
                # e.g. pasted https://sftp.example.com:8443 — keep host, default SFTP port
                host = h
                # port stays 22 (or env override already applied)
        else:
            host = h if h else host

    host = host.strip().strip(".")
    if not host or host.lower() in ("https", "http", "sftp", "ftp"):
        host = "sftp.example.com"
    return host, port


def _ftp_port() -> int:
    return _parse_sftp_endpoint()[1]


def _ftp_hostname() -> str:
    return _parse_sftp_endpoint()[0]


def _netrc_auth(host: str) -> tuple[str, str] | None:
    try:
        nrc = netrc.netrc()
    except (FileNotFoundError, netrc.NetrcParseError) as e:
        logger.warning("netrc unavailable: %s", e)
        return None
    port = _ftp_port()
    bare = host.split(":")[0]
    # Strip accidental scheme left on host
    for prefix in ("sftp://", "ftp://", "https://", "http://"):
        if bare.lower().startswith(prefix):
            bare = bare[len(prefix) :].split("/")[0]
    candidates = [
        host,
        bare,
        f"{bare}:{port}",
        f"sftp://{bare}",
        f"sftp://{bare}:{port}",
        f"sftp://{host}",
        # Common machine line from the user's lftp/netrc setup
        f"sftp://{bare}:22",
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


def _rclone_vfs_dir_for_download() -> str | None:
    """Map FTP_DOWNLOAD_DIR to the rclone VFS path (same folder, mount-relative).

    /data/PlayerCTL Downloads with mount root /data → PlayerCTL Downloads
    """
    try:
        download = _download_dir().resolve()
    except OSError:
        return None
    mount_raw = (os.environ.get("RCLONE_MOUNT_ROOT") or "/data").strip() or "/data"
    try:
        mount = Path(mount_raw).expanduser().resolve()
        rel = download.relative_to(mount)
    except (OSError, ValueError):
        # Download dir is not under the mount root — not an rclone path we know.
        return None
    return str(rel).replace("\\", "/").strip("/") or None


def _rclone_vfs_refresh_download(local_path: Path | None = None) -> None:
    """Ask rclone to refresh the download dir so a *growing* file is visible.

    VFS dir is derived from FTP_DOWNLOAD_DIR relative to RCLONE_MOUNT_ROOT.
    Failures are soft — non-rclone mounts and a down rc are fine.
    """
    rc_addr = (os.environ.get("RCLONE_RC_ADDR") or "127.0.0.1:5572").strip()
    if not rc_addr:
        return
    remote_dir = _rclone_vfs_dir_for_download()
    if not remote_dir:
        logger.debug(
            "rclone vfs/refresh skipped — FTP_DOWNLOAD_DIR not under RCLONE_MOUNT_ROOT"
        )
        return

    rclone = shutil.which("rclone")
    if not rclone:
        logger.debug("rclone binary not found — skip VFS refresh")
        return

    cmd = [
        rclone,
        "rc",
        "vfs/refresh",
        f"dir={remote_dir}",
        "recursive=true",
        "_async=true",
        f"--rc-addr={rc_addr}",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip() or f"exit {proc.returncode}"
            logger.info("rclone vfs/refresh soft-fail (%s): %s", remote_dir, err)
        else:
            logger.info(
                "rclone vfs/refresh queued for %s (downloading file visible to VFS)",
                remote_dir,
            )
    except FileNotFoundError:
        logger.debug("rclone not available — skip VFS refresh")
    except subprocess.TimeoutExpired:
        logger.info("rclone vfs/refresh timed out — continuing download")
    except Exception as e:
        logger.info("rclone vfs/refresh skipped: %s", e)


def _ftp_download(remote_path: str, local_path: Path) -> None:
    """Download over SFTP with curl, writing directly to the final filename.

    Syncplay (and mpv) can read the file as it grows — no .part staging.
    As soon as the local file has data, request an rclone VFS refresh so the
    path is visible on an rclone mount without waiting for the full transfer.
    curl is used instead of paramiko get: the SFTP server with paramiko aborts ~1–2MB
    with [Errno 9] Bad file descriptor.
    """
    import subprocess
    import tempfile
    import time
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
    proc = None
    try:
        # curl --netrc-file avoids putting the password on the process argv
        fd, netrc_path = tempfile.mkstemp(prefix="playerctl_sftp_", text=True)
        with os.fdopen(fd, "w") as fh:
            fh.write(f"machine {host} login {login} password {password}\n")
        os.chmod(netrc_path, 0o600)

        # Resume if a partial already exists (failed earlier attempt / retry).
        # -C - continues from local size; works with SFTP and keeps the final path
        # so Syncplay/mpv can keep reading a growing file.
        existing = 0
        try:
            if local_path.is_file():
                existing = int(local_path.stat().st_size)
        except OSError:
            existing = 0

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
            "-C",
            "-",  # resume from current local size when partial exists
            # Write as data arrives so players can read a growing file
            "-o",
            str(local_path),
            url,
        ]
        if existing > 0:
            logger.info(
                "SFTP curl download resume → %s (from %d bytes)",
                local_path.name,
                existing,
            )
        else:
            logger.info("SFTP curl download start → %s", local_path.name)
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        # Wait until the growing file exists with at least one byte, then refresh
        # VFS so Syncplay/mpv can open it mid-download.
        refreshed = existing > 0
        if refreshed:
            _rclone_vfs_refresh_download(local_path)
        deadline = time.monotonic() + 120.0
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                if local_path.is_file() and local_path.stat().st_size > 0:
                    if not refreshed:
                        _rclone_vfs_refresh_download(local_path)
                        refreshed = True
                    break
            except OSError:
                pass
            time.sleep(0.25)

        stdout, stderr = proc.communicate()
        if proc.returncode != 0:
            err = (stderr or stdout or "").strip() or f"curl exit {proc.returncode}"
            partial = 0
            try:
                if local_path.is_file():
                    partial = int(local_path.stat().st_size)
                    # Keep non-empty partials for a later resume; only drop empties.
                    if partial == 0:
                        local_path.unlink()
            except OSError:
                pass
            if partial > 0:
                raise RuntimeError(f"{err} (kept partial {partial} bytes for resume)")
            raise RuntimeError(err)

        size = local_path.stat().st_size if local_path.is_file() else 0
        if size <= 0:
            raise RuntimeError("download produced empty file")
        # If the file appeared only after curl exited (tiny file / fast finish)
        if not refreshed:
            _rclone_vfs_refresh_download(local_path)
        logger.info(
            "SFTP download ok remote=%s → %s (%d bytes)",
            remote,
            local_path,
            size,
        )
    finally:
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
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
                "search_configured": bool(_cookie() or _search_script()),
                "host": _host(),
                "ftp_host": _ftp_hostname() if _ftp_host() else None,
                "ftp_port": _ftp_port(),
                "protocol": "sftp",
                "download_dir": str(_download_dir()),
            }
        )


def search_via_script(query: str, *, limit: int = 50) -> list[dict[str, Any]]:
    """Run configured searchScript with query; expect one result path per stdout line."""
    import shutil
    import subprocess
    script = _search_script()
    if not script:
        return []
    exe = shutil.which(script) if not Path(script).is_file() else script
    if not exe:
        logger.warning("searchScript not found: %s", script)
        return []
    try:
        proc = subprocess.run(
            [exe, query],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except Exception as e:
        logger.warning("searchScript failed: %s", e)
        return []
    out: list[dict[str, Any]] = []
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        name = line.replace("\\", "/").rsplit("/", 1)[-1]
        out.append({"name": name, "path": line, "source": "script"})
        if len(out) >= limit:
            break
    return out

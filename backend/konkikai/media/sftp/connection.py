"""
SFTP endpoint, credentials and the shared session.

Browse and the remote size lookups of queued downloads share one SFTP session,
which is closed after ``SFTP_IDLE_TIMEOUT_S`` without use.

Env:
  FTP_PORT / SFTP_PORT SFTP port (default 22)
  FTP_TIMEOUT          seconds; SFTP session banner and auth timeout (browsing, size lookups;
                       default 300)

Credentials from ~/.netrc. Machine may be the bare host, host:port, or
sftp://host:port (as used by lftp).
"""

from __future__ import annotations

import contextlib
import logging
import netrc
import os
import threading
import time
from collections.abc import Callable
from typing import Any

from konkikai.logutil import rate_limit
from konkikai.media.sftp import settings

logger = logging.getLogger(__name__)


def parse_endpoint() -> tuple[str, int]:
    """Parse configured FTP/SFTP host into (hostname, port).

    Accepts host, host:port, or sftp://host:port. No built-in default host.
    SFTP_PORT/FTP_PORT always win over a port in the host string.
    A port in the host is used when the value looks like an SFTP endpoint
    (bare host, or sftp:// / ftp:// / ftps://). Ports on http(s) URLs are
    ignored so a pasted web address does not become the SFTP port.
    """
    raw = settings.configured_host()
    host = raw
    scheme = ""
    for prefix in ("sftp://", "ftp://", "ftps://", "https://", "http://"):
        if host.lower().startswith(prefix):
            scheme = prefix.rstrip(":/").lower()
            host = host[len(prefix) :]
            break
    # drop path/query (https://host:8443/api/… or host/foo)
    host = host.split("/")[0].split("?")[0]
    # userinfo@host
    if "@" in host:
        host = host.rsplit("@", 1)[-1]

    host_port = ""
    if host.startswith("[") and "]" in host:
        # [ipv6]:port
        bracket, _, rest = host[1:].partition("]")
        host = bracket
        if rest.startswith(":"):
            host_port = rest[1:]
    elif ":" in host:
        h, _, p = host.rpartition(":")
        if p.isdigit():
            host, host_port = h, p
        else:
            host = h or host

    host = host.strip().strip(".")
    if not host or host.lower() in {"https", "http", "sftp", "ftp"}:
        host = ""
    # http(s) host strings are not SFTP endpoints; only env can override their port.
    use_host_port = scheme in {"", "sftp", "ftp", "ftps"}
    return host, _port_of(host_port if use_host_port else "")


def _port_of(host_port: str) -> int:
    for key in ("SFTP_PORT", "FTP_PORT"):
        env_port = (os.environ.get(key) or "").strip()
        if env_port.isdigit():
            return int(env_port)
    if host_port.isdigit():
        port = int(host_port)
        if 1 <= port <= 65535:
            return port
    return 22


def server_port() -> int:
    return parse_endpoint()[1]


def server_hostname() -> str:
    return parse_endpoint()[0]


def _netrc_machine_host(machine: str) -> str:
    """Host part of a `.netrc` machine such as `sftp://host:22/`."""
    host = machine.lower().split("://", 1)[-1].split("/", 1)[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def netrc_auth(host: str) -> tuple[str, str] | None:
    try:
        nrc = netrc.netrc()
    except (FileNotFoundError, netrc.NetrcParseError) as e:
        logger.warning("netrc unavailable: %s", e)
        return None
    port = server_port()
    bare = host.split(":", maxsplit=1)[0]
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
            if _netrc_machine_host(machine) == bare.lower() and machine not in candidates:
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


def _connect():
    """Open SFTP client (paramiko) using host/port + ~/.netrc."""
    try:
        import paramiko
    except ImportError as e:
        raise RuntimeError(
            "paramiko is required for SFTP browse/download (pip install paramiko)"
        ) from e

    host = server_hostname()
    port = server_port()
    auth = netrc_auth(host)
    if not auth:
        raise RuntimeError(
            f"No ~/.netrc credentials for {host} (tried host, host:port, sftp://host:port)"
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
    try:
        transport.connect(username=login, password=password)
    except Exception:
        transport.close()
        raise
    sftp = paramiko.SFTPClient.from_transport(transport)
    if sftp is None:
        transport.close()
        raise RuntimeError("SFTP negotiation failed")
    sftp._konkikai_transport = transport  # type: ignore[attr-defined]
    return sftp


def _close(sftp) -> None:
    with contextlib.suppress(Exception):
        sftp.close()
    transport = getattr(sftp, "_konkikai_transport", None)
    if transport is not None:
        with contextlib.suppress(Exception):
            transport.close()


# Long enough to keep the session open while clicking through folders.
SFTP_IDLE_TIMEOUT_S = 60.0
# Opening a session slower than this is logged at INFO.
SFTP_SLOW_OPEN_S = 5.0
# Keeps a half-open connection from blocking a read, and thereby holding `_session_lock`, forever.
SFTP_OP_TIMEOUT_S = 30.0
# Shutdown does not wait for an operation holding the session, e.g. a cold connect,
# since the process exits right after and takes paramiko's daemon threads with it.
SFTP_SHUTDOWN_WAIT_S = 2.0

# One shared `SFTPClient`, used by one operation at a time:
# paramiko does not document it as safe for concurrent use from several threads.
_session_lock = threading.Lock()
_session = None
_session_endpoint: tuple[str, int] | None = None
_session_last_used = 0.0
_session_timer: threading.Timer | None = None


def _session_usable(endpoint: tuple[str, int]) -> bool:
    if _session is None or _session_endpoint != endpoint:
        return False
    transport = getattr(_session, "_konkikai_transport", None)
    if transport is None or not transport.is_active():
        return False
    # A server may close the SFTP channel while keeping the transport.
    return not _session.get_channel().closed


def _open_session(endpoint: tuple[str, int]) -> None:
    global _session, _session_endpoint
    started = time.monotonic()
    try:
        sftp = _connect()
    except Exception as e:
        logger.debug(
            "SFTP session to %s:%d failed after %.1f s: %s",
            *endpoint,
            time.monotonic() - started,
            e,
        )
        raise
    try:
        sftp.get_channel().settimeout(SFTP_OP_TIMEOUT_S)
    except Exception:
        _close(sftp)
        raise
    _session = sftp
    _session_endpoint = endpoint
    elapsed = time.monotonic() - started
    level = logging.INFO if elapsed >= SFTP_SLOW_OPEN_S else logging.DEBUG
    logger.log(level, "SFTP session opened %s:%d in %.1f s", *endpoint, elapsed)


def _drop_session() -> None:
    """Close and forget the shared session; the caller holds `_session_lock`."""
    global _session, _session_endpoint, _session_timer
    if _session is not None:
        _close(_session)
    _session = None
    _session_endpoint = None
    if _session_timer is not None:
        _session_timer.cancel()
    _session_timer = None


def _is_connection_error(exc: Exception) -> bool:
    import paramiko

    return isinstance(exc, (EOFError, paramiko.SSHException, ConnectionError, TimeoutError))


def with_sftp[T](op: Callable[[Any], T]) -> T:
    """Run `op` on the shared SFTP session, opening it or reopening a dropped one."""
    global _session_last_used, _session_timer
    with _session_lock:
        try:
            endpoint = (server_hostname(), server_port())
            if _session is not None and not _session_usable(endpoint):
                _drop_session()
            if _session is None:
                _open_session(endpoint)
            try:
                return op(_session)
            except Exception as e:
                if not _is_connection_error(e) and _session_usable(endpoint):
                    raise
                _drop_session()
                logger.debug("SFTP session dropped, reconnecting: %s", e)
            _open_session(endpoint)
            try:
                return op(_session)
            except Exception:
                if not _session_usable(endpoint):
                    _drop_session()
                raise
        finally:
            _session_last_used = time.monotonic()
            if _session_timer is not None:
                _session_timer.cancel()
                _session_timer = None
            if _session is not None:
                _session_timer = threading.Timer(SFTP_IDLE_TIMEOUT_S, _close_idle_session)
                _session_timer.daemon = True
                _session_timer.start()


def _close_idle_session() -> None:
    with _session_lock:
        if _session is None:
            return
        idle = time.monotonic() - _session_last_used
        if idle < SFTP_IDLE_TIMEOUT_S:
            return
        _drop_session()
        logger.debug("SFTP session closed after %.0fs idle", idle)


def close_session() -> None:
    """Close the shared SFTP session, if one is open, and cancel its idle timer."""
    if not _session_lock.acquire(timeout=SFTP_SHUTDOWN_WAIT_S):
        logger.debug("SFTP session busy at shutdown, leaving it open")
        return
    try:
        had_session = _session is not None
        _drop_session()
    finally:
        _session_lock.release()
    if had_session:
        logger.debug("SFTP session closed at shutdown")


def normalize_path(path: str) -> str:
    """Normalize to absolute-style path without '..' segments."""
    raw = (path or "").replace("\\", "/").strip()
    if raw in {"", "."}:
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


def download_key(remote_path: str) -> str:
    """Key of a download in `_downloads`, normalized as `_ftp_download` does."""
    return normalize_path(" ".join(remote_path.split()))


def basename(path: str) -> str:
    p = path.replace("\\", "/").rstrip("/")
    return p.split("/")[-1] if p else path


def remote_size(remote_path: str) -> int | None:
    remote = normalize_path(remote_path).lstrip("/")
    try:
        return int(with_sftp(lambda sftp: sftp.stat(remote)).st_size)
    except Exception as e:
        # A "watching next" batch looks up many sizes at once, which fail together when the server is down.
        rate_limit.warning(
            "sftp-size", "SFTP size lookup failed for %s: %s", remote_path, e, logger=logger
        )
        return None

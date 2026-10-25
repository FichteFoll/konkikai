"""
Dual-listener Flask host: loopback HTTP (always) + optional LAN HTTPS.

One process, one app object, shared Syncplay/mpv state.

Loopback: 127.0.0.1 on a free port. Requests are tagged local=True.
LAN: 0.0.0.0:8080 with a persisted self-signed cert; start/stop via API.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import socket
import ssl
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from werkzeug.serving import BaseWSGIServer, make_server

logger = logging.getLogger(__name__)

LAN_PORT = 8080
ENV_KEY = "playerctl.listener"  # "local" | "lan" injected into WSGI environ


def xdg_data_home() -> Path:
    raw = os.environ.get("XDG_DATA_HOME", "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".local" / "share"


def cert_dir() -> Path:
    d = xdg_data_home() / "playerctl-web" / "certs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _local_ips() -> list[str]:
    """Best-effort non-loopback IPv4 addresses currently on the host."""
    ips: list[str] = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            addr = info[4][0]
            try:
                if not ipaddress.ip_address(addr).is_loopback:
                    ips.append(addr)
            except ValueError:
                continue
    except OSError:
        pass
    # Also scan common interfaces via UDP connect trick
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            addr = s.getsockname()[0]
            if addr and addr not in ips and not addr.startswith("127."):
                ips.append(addr)
    except OSError:
        pass
    # Dedup preserve order
    seen: set[str] = set()
    out: list[str] = []
    for a in ips:
        if a not in seen:
            seen.add(a)
            out.append(a)
    return out


def _hostname() -> str | None:
    try:
        h = socket.gethostname().strip()
        return h or None
    except OSError:
        return None


def ensure_self_signed_cert(
    *,
    cert_path: Path | None = None,
    key_path: Path | None = None,
) -> tuple[Path, Path]:
    """
    Return (cert, key) paths. Generate once under XDG data if missing.
    SAN includes localhost, 127.0.0.1, hostname, and current LAN IPs.
    """
    base = cert_dir()
    cert_path = cert_path or (base / "lan-cert.pem")
    key_path = key_path or (base / "lan-key.pem")

    if cert_path.is_file() and key_path.is_file():
        return cert_path, key_path

    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError as e:
        raise RuntimeError(
            "cryptography package required to generate LAN HTTPS certificate"
        ) from e

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, "PlayerCTL-Web LAN"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "PlayerCTL-Web"),
        ]
    )

    san_names: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
    ]
    host = _hostname()
    if host:
        san_names.append(x509.DNSName(host))
        # short name without domain
        short = host.split(".")[0]
        if short and short != host:
            san_names.append(x509.DNSName(short))
    for ip in _local_ips():
        try:
            san_names.append(x509.IPAddress(ipaddress.ip_address(ip)))
        except ValueError:
            continue

    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName(san_names), critical=False)
        .sign(key, hashes.SHA256())
    )

    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    try:
        key_path.chmod(0o600)
        cert_path.chmod(0o644)
    except OSError:
        pass
    logger.info(
        "Generated LAN cert %s (SAN: %s)",
        cert_path,
        ", ".join(
            n.value if isinstance(n, x509.DNSName) else str(n.value) for n in san_names
        ),
    )
    return cert_path, key_path


class _TaggingMiddleware:
    """Inject environ[ENV_KEY] so the app knows which listener received the request."""

    def __init__(self, app: Callable, tag: str):
        self.app = app
        self.tag = tag

    def __call__(self, environ: dict, start_response: Callable):
        environ[ENV_KEY] = self.tag
        return self.app(environ, start_response)


def is_local_request(environ_or_request: Any = None) -> bool:
    """True when the current request hit the loopback listener."""
    if environ_or_request is None:
        try:
            from flask import request as flask_request

            environ_or_request = flask_request
        except RuntimeError:
            return False
    environ = getattr(environ_or_request, "environ", environ_or_request)
    if not isinstance(environ, dict):
        return False
    return environ.get(ENV_KEY) == "local"


@dataclass
class DualServer:
    app: Any
    loopback_host: str = "127.0.0.1"
    lan_host: str = "0.0.0.0"
    lan_port: int = LAN_PORT
    allowed_loopback_hosts: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {"127.0.0.1", "localhost", "[::1]", "localhost:"}
        )
    )

    _loop_server: BaseWSGIServer | None = field(default=None, init=False, repr=False)
    _lan_server: BaseWSGIServer | None = field(default=None, init=False, repr=False)
    _loop_thread: threading.Thread | None = field(default=None, init=False, repr=False)
    _lan_thread: threading.Thread | None = field(default=None, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _loop_port: int | None = field(default=None, init=False)

    @property
    def loopback_port(self) -> int | None:
        return self._loop_port

    @property
    def loopback_url(self) -> str | None:
        if self._loop_port is None:
            return None
        return f"http://{self.loopback_host}:{self._loop_port}"

    @property
    def lan_running(self) -> bool:
        return self._lan_server is not None

    def start_loopback(self) -> int:
        """Bind loopback on a free port; return the port. Idempotent if already up."""
        with self._lock:
            if self._loop_server is not None:
                assert self._loop_port is not None
                return self._loop_port

            tagged = _TaggingMiddleware(self.app, "local")
            # port 0 → OS assigns free port
            server = make_server(
                self.loopback_host,
                0,
                tagged,
                threaded=True,
            )
            port = int(server.server_port)
            self._loop_server = server
            self._loop_port = port
            t = threading.Thread(
                target=server.serve_forever,
                name="playerctl-loopback",
                daemon=True,
            )
            self._loop_thread = t
            t.start()
            logger.info("Loopback listener on http://%s:%s", self.loopback_host, port)
            return port

    def start_lan(self) -> dict[str, Any]:
        """Start HTTPS LAN listener on lan_port. Returns status dict."""
        with self._lock:
            if self._lan_server is not None:
                return {
                    "ok": True,
                    "running": True,
                    "port": self.lan_port,
                    "message": "already running",
                }

            # Port free?
            if not _port_free(self.lan_host, self.lan_port):
                return {
                    "ok": False,
                    "running": False,
                    "port": self.lan_port,
                    "error": f"port {self.lan_port} already in use",
                }

            try:
                cert_path, key_path = ensure_self_signed_cert()
            except Exception as e:
                logger.exception("LAN cert generation failed")
                return {
                    "ok": False,
                    "running": False,
                    "port": self.lan_port,
                    "error": f"cert: {e}",
                }

            ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ssl_ctx.load_cert_chain(str(cert_path), str(key_path))

            tagged = _TaggingMiddleware(self.app, "lan")
            try:
                server = make_server(
                    self.lan_host,
                    self.lan_port,
                    tagged,
                    threaded=True,
                    ssl_context=ssl_ctx,
                )
            except OSError as e:
                return {
                    "ok": False,
                    "running": False,
                    "port": self.lan_port,
                    "error": str(e),
                }

            self._lan_server = server
            t = threading.Thread(
                target=server.serve_forever,
                name="playerctl-lan",
                daemon=True,
            )
            self._lan_thread = t
            t.start()
            logger.info(
                "LAN HTTPS listener on https://%s:%s (cert %s)",
                self.lan_host,
                self.lan_port,
                cert_path,
            )
            return {
                "ok": True,
                "running": True,
                "port": self.lan_port,
                "cert": str(cert_path),
            }

    def stop_lan(self) -> dict[str, Any]:
        """Shut down the LAN server (does not rebind; next start creates a new server)."""
        with self._lock:
            srv = self._lan_server
            if srv is None:
                return {"ok": True, "running": False, "message": "already stopped"}
            try:
                srv.shutdown()
            except Exception as e:
                logger.warning("LAN shutdown: %s", e)
            try:
                srv.server_close()
            except Exception:
                pass
            self._lan_server = None
            self._lan_thread = None
            logger.info("LAN HTTPS listener stopped")
            return {"ok": True, "running": False}

    def shutdown(self) -> None:
        """Stop both listeners."""
        self.stop_lan()
        with self._lock:
            srv = self._loop_server
            if srv is not None:
                try:
                    srv.shutdown()
                except Exception as e:
                    logger.warning("Loopback shutdown: %s", e)
                try:
                    srv.server_close()
                except Exception:
                    pass
                self._loop_server = None
                self._loop_thread = None
                self._loop_port = None
                logger.info("Loopback listener stopped")

    def status(self) -> dict[str, Any]:
        return {
            "loopback": {
                "running": self._loop_server is not None,
                "host": self.loopback_host,
                "port": self._loop_port,
                "url": self.loopback_url,
            },
            "lan": {
                "running": self.lan_running,
                "host": self.lan_host,
                "port": self.lan_port,
            },
        }


def _port_free(host: str, port: int) -> bool:
    family = socket.AF_INET6 if ":" in host and host != "0.0.0.0" else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((host if host != "0.0.0.0" else "", port))
            return True
    except OSError:
        return False


def wait_ready(url: str, timeout_s: float = 5.0) -> bool:
    """Poll until GET url returns, or timeout."""
    import urllib.request

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as r:
                if r.status < 500:
                    return True
        except Exception:
            time.sleep(0.05)
    return False

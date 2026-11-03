"""Shared logging helpers: rate-limited warnings and web-client session tracking."""

from __future__ import annotations

import copy
import logging
import os
import re
import threading
import time
from typing import Any

logger = logging.getLogger("playerctl_web")

# Below DEBUG, for messages that repeat on every Syncplay ping (about once per second).
TRACE = 5
logging.addLevelName(TRACE, "TRACE")

# How long without an API poll before we consider a browser session gone.
# Frontend status poll is ~3s. With an open /api/events stream it polls only
# every 30s or more, but the stream touches its session at least once per
# keepalive (events.KEEPALIVE_S, 15s); the limit stays well above that.
SESSION_IDLE_S = 35.0
SESSION_SWEEP_S = 3.0


class RateLimitedLog:
    """Log a message at most once per `interval_s` for a given key."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last: dict[str, float] = {}

    def log(
        self,
        level: int,
        key: str,
        msg: str,
        *args: Any,
        interval_s: float = 60.0,
        **kwargs: Any,
    ) -> None:
        now = time.monotonic()
        with self._lock:
            prev = self._last.get(key, 0.0)
            if now - prev < interval_s:
                return
            self._last[key] = now
            if len(self._last) > 200:
                cutoff = now - max(interval_s * 2, 120.0)
                self._last = {k: t for k, t in self._last.items() if t >= cutoff}
        log = kwargs.pop("logger", None) or logger
        if isinstance(log, str):
            log = logging.getLogger(log)
        log.log(level, msg, *args, **kwargs)

    def warning(self, key: str, msg: str, *args: Any, interval_s: float = 60.0, **kwargs: Any) -> None:
        self.log(logging.WARNING, key, msg, *args, interval_s=interval_s, **kwargs)

    def info(self, key: str, msg: str, *args: Any, interval_s: float = 30.0, **kwargs: Any) -> None:
        self.log(logging.INFO, key, msg, *args, interval_s=interval_s, **kwargs)

    def debug(self, key: str, msg: str, *args: Any, interval_s: float = 10.0, **kwargs: Any) -> None:
        self.log(logging.DEBUG, key, msg, *args, interval_s=interval_s, **kwargs)


rate_limit = RateLimitedLog()


def client_ip_from_request(request) -> str:
    """
    Best-effort public client IP behind reverse proxies.

    Prefer explicit proxy headers, then Werkzeug access_route, then remote_addr.
    Skips obvious loopback/private hops when a public address is present.
    """
    candidates: list[str] = []

    def _add(value: str | None) -> None:
        if not value:
            return
        for part in str(value).split(","):
            ip = part.strip()
            if ip:
                candidates.append(ip)

    # Cloudflare / common proxies (most specific first)
    _add(request.headers.get("CF-Connecting-IP"))
    _add(request.headers.get("True-Client-IP"))
    _add(request.headers.get("X-Real-IP"))
    _add(request.headers.get("X-Forwarded-For"))

    try:
        for hop in request.access_route:
            _add(hop)
    except Exception:
        pass

    _add(request.remote_addr)

    def _is_loopback(ip: str) -> bool:
        return ip in ("127.0.0.1", "::1", "localhost") or ip.startswith("127.")

    def _is_private(ip: str) -> bool:
        if _is_loopback(ip):
            return True
        if ip.startswith("10.") or ip.startswith("192.168."):
            return True
        if ip.startswith("172."):
            try:
                second = int(ip.split(".")[1])
                if 16 <= second <= 31:
                    return True
            except (IndexError, ValueError):
                pass
        if ip.startswith("fd") or ip.startswith("fe80:"):
            return True
        return False

    # Prefer first non-private; else first non-loopback; else whatever we have.
    for ip in candidates:
        if not _is_private(ip):
            return ip
    for ip in candidates:
        if not _is_loopback(ip):
            return ip
    return candidates[0] if candidates else "unknown"


def device_label(ua: str) -> str:
    """Human-readable device + browser from a User-Agent string."""
    raw = ua or ""
    u = raw.lower()

    device = None
    # Firefox Android: "Android 14; Mobile; rv:…" — no model name
    m = re.search(r"Android\s+([\d.]+);\s*Mobile\b", raw, re.I)
    if m:
        device = f"Android {m.group(1)}"
    else:
        # Chrome / Samsung / etc.: "Android 14; Pixel 8 Build/…" or "SM-S911B"
        m = re.search(
            r"Android\s+([\d.]+);\s*([^;)]+?)(?:\s+Build/|;|\))",
            raw,
            re.I,
        )
        if m:
            model = re.sub(r"\s+", " ", m.group(2)).strip()
            if model and model not in ("K", "wv", "Linux", "Mobile"):
                device = f"{model} - Android {m.group(1)}"
            else:
                device = f"Android {m.group(1)}"

    if device is None and "iphone" in u:
        m = re.search(r"iPhone OS (\d+)[._](\d+)", raw, re.I)
        device = f"iPhone - iOS {m.group(1)}.{m.group(2)}" if m else "iPhone"
    elif device is None and "ipad" in u:
        m = re.search(r"CPU OS (\d+)[._](\d+)", raw, re.I)
        device = f"iPad - iPadOS {m.group(1)}.{m.group(2)}" if m else "iPad"
    elif device is None and "windows" in u:
        device = "Windows"
    elif device is None and ("mac os x" in u or "macintosh" in u):
        device = "macOS"
    elif device is None and "cros" in u:
        device = "ChromeOS"
    elif device is None and "linux" in u and "android" not in u:
        device = "Linux"

    browser = None
    if "firefox" in u or "fxios" in u:
        browser = "Firefox"
    elif "edg/" in u or "edgios/" in u or "edga/" in u:
        browser = "Edge"
    elif "crios/" in u:
        browser = "Chrome"
    elif "chrome" in u and "chromium" not in u and "edg" not in u:
        browser = "Chrome"
    elif "chromium" in u:
        browser = "Chromium"
    elif "safari" in u and "chrome" not in u and "chromium" not in u:
        browser = "Safari"
    elif "curl/" in u:
        browser = "curl"

    parts = [p for p in (device, browser) if p]
    if parts:
        return " - ".join(parts)
    if not raw:
        return "unknown client"
    return raw.split("/")[0][:32] or "unknown client"


def _weak_device_hint(hint: str) -> bool:
    """True if X-Client-Device is too generic to prefer over UA parsing."""
    h = (hint or "").strip().lower()
    if not h:
        return True
    if "linux arm" in h or h.startswith("mobile - linux"):
        return True
    if h in ("mobile", "linux", "mobile - linux"):
        return True
    return False


class ClientSessions:
    """Track browser clients via stable X-Client-Id (preferred) or ip|ua."""

    def __init__(self, idle_s: float = SESSION_IDLE_S) -> None:
        self._idle_s = idle_s
        self._lock = threading.Lock()
        self._sessions: dict[str, dict] = {}
        self._last_sweep = 0.0

    def touch(
        self,
        *,
        client_id: str | None,
        remote: str,
        ua: str,
        device_hint: str | None = None,
        page_host: str | None = None,
    ) -> None:
        cid = (client_id or "").strip()
        key = f"id:{cid}" if cid else f"ip:{remote}|{(ua or '')[:80]}"
        now = time.monotonic()
        hint = (device_hint or "").strip()
        if hint and not _weak_device_hint(hint):
            label = hint
        else:
            label = device_label(ua)
        with self._lock:
            sess = self._sessions.get(key)
            if sess is None:
                self._sessions[key] = {
                    "remote": remote,
                    "ua": ua or "",
                    "label": label,
                    "page_host": (page_host or "").strip(),
                    "seen": now,
                    "first": now,
                    "client_id": cid,
                }
                logger.info("client joined %s (%s)", remote, label)
            else:
                sess["seen"] = now
                if label:
                    sess["label"] = label
                if remote and remote != "unknown":
                    sess["remote"] = remote
                if page_host:
                    sess["page_host"] = page_host
            self._sweep_locked(now)

    def _sweep_locked(self, now: float) -> None:
        if now - self._last_sweep < SESSION_SWEEP_S:
            return
        self._last_sweep = now
        gone = [
            k
            for k, s in self._sessions.items()
            if now - s["seen"] >= self._idle_s
        ]
        for k in gone:
            s = self._sessions.pop(k)
            # Wall time since first poll, not only last-touch delta.
            lived = max(0.0, now - s["first"])
            logger.info(
                "client left %s (%s) · session %s",
                s["remote"],
                s["label"],
                fmt_duration(lived),
            )

    def sweep(self) -> None:
        with self._lock:
            self._sweep_locked(time.monotonic())



def fmt_duration(seconds: float) -> str:
    """``MM:SS``, or ``H:MM:SS`` from one hour on."""
    m, s = divmod(int(max(0.0, seconds)), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


sessions = ClientSessions()


_LOG_FORMAT = "%(asctime)s %(levelname)-7s [%(name)s] %(message)s"
_DATE_FORMAT = "%H:%M:%S"

_BOLD = "\x1b[1m"
_NORMAL_INTENSITY = "\x1b[22m"
_RESET = "\x1b[0m"
_FAINT = "\x1b[2m"


class ColorFormatter(logging.Formatter):
    """Colors the whole line by level, so that debug output recedes and problems stand out.

    Faint rather than bright black (90) for debug: it dims the theme's own
    foreground and stays readable on dark and light themes alike.
    """

    LINE_STYLES = {
        TRACE: _FAINT,
        logging.DEBUG: _FAINT,
        logging.INFO: "",
        logging.WARNING: "\x1b[33m",
        logging.ERROR: "\x1b[31m",
        logging.CRITICAL: "\x1b[1;31m",
    }

    def formatMessage(self, record: logging.LogRecord) -> str:
        if record.levelno <= logging.DEBUG:
            return super().formatMessage(record)
        # Records are shared between handlers; never leak escape codes into them.
        record = copy.copy(record)
        style = self.LINE_STYLES.get(record.levelno, "")
        # Pad before wrapping, the escape codes would count towards the field width.
        # SGR 22 also ends the bold of CRITICAL lines, so the line style is restored.
        record.levelname = f"{_BOLD}{record.levelname:<7}{_NORMAL_INTENSITY}{style}"
        return super().formatMessage(record)

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        style = self.LINE_STYLES.get(record.levelno, "")
        return f"{style}{text}{_RESET}" if style else text


def stream_supports_color(stream: Any) -> bool:
    """Follow the NO_COLOR / FORCE_COLOR conventions, else color only terminals."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    if os.environ.get("TERM") == "dumb":
        return False
    isatty = getattr(stream, "isatty", None)
    return bool(isatty and isatty())


def _formatter_for(stream: Any) -> logging.Formatter:
    cls = ColorFormatter if stream_supports_color(stream) else logging.Formatter
    return cls(_LOG_FORMAT, datefmt=_DATE_FORMAT)


_configured_level: int | None = None


def configure_logging(level: int = logging.INFO) -> None:
    """Console logging without Werkzeug request spam.

    More-verbose levels win if configure_logging is called more than once
    (e.g. playerctl-web --verbose then server import).
    """
    global _configured_level
    if _configured_level is not None:
        level = min(_configured_level, level)
    _configured_level = level

    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(_formatter_for(handler.stream))
        root.addHandler(handler)
    else:
        for h in root.handlers:
            if isinstance(h, logging.StreamHandler) and h.formatter is None:
                h.setFormatter(_formatter_for(h.stream))
    root.setLevel(level)

    # Ensure package loggers inherit the chosen level (child getLogger(__name__)
    # modules stay visible under --verbose).
    pkg = logging.getLogger("playerctl_web")
    pkg.setLevel(level)
    for name in list(logging.root.manager.loggerDict):
        if isinstance(name, str) and name.startswith("playerctl_web"):
            logging.getLogger(name).setLevel(level)

    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("paramiko").setLevel(logging.WARNING)

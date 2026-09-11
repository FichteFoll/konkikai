"""Shared logging helpers: rate-limited warnings and web-client session tracking."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

logger = logging.getLogger("playerctl_web")

# How long without an API poll before we consider a browser session gone.
# Frontend status poll is ~3s; ~5 missed polls ≈ 15s.
SESSION_IDLE_S = 15.0
# Sweep at most this often from the request path.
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
        *args,
        interval_s: float = 60.0,
        **kwargs,
    ) -> None:
        now = time.monotonic()
        with self._lock:
            prev = self._last.get(key, 0.0)
            if now - prev < interval_s:
                return
            self._last[key] = now
            # Drop stale keys occasionally
            if len(self._last) > 200:
                cutoff = now - max(interval_s * 2, 120.0)
                self._last = {k: t for k, t in self._last.items() if t >= cutoff}
        logger.log(level, msg, *args, **kwargs)

    def warning(self, key: str, msg: str, *args, interval_s: float = 60.0, **kwargs) -> None:
        self.log(logging.WARNING, key, msg, *args, interval_s=interval_s, **kwargs)

    def info(self, key: str, msg: str, *args, interval_s: float = 30.0, **kwargs) -> None:
        self.log(logging.INFO, key, msg, *args, interval_s=interval_s, **kwargs)


rate_limit = RateLimitedLog()


class ClientSessions:
    """Track browser clients by (ip, user-agent) via API polls."""

    def __init__(self, idle_s: float = SESSION_IDLE_S) -> None:
        self._idle_s = idle_s
        self._lock = threading.Lock()
        self._sessions: dict[str, dict] = {}
        self._last_sweep = 0.0

    @staticmethod
    def _key(remote: str, ua: str) -> str:
        ua_short = (ua or "")[:80]
        return f"{remote}|{ua_short}"

    @staticmethod
    def _ua_label(ua: str) -> str:
        u = (ua or "").lower()
        if "firefox" in u:
            return "Firefox"
        if "edg/" in u or "edge" in u:
            return "Edge"
        if "chrome" in u and "chromium" not in u:
            return "Chrome"
        if "chromium" in u:
            return "Chromium"
        if "safari" in u and "chrome" not in u:
            return "Safari"
        if "curl" in u:
            return "curl"
        if not ua:
            return "unknown"
        return ua.split("/")[0][:24] or "unknown"

    def touch(self, remote: str, ua: str) -> None:
        if not remote:
            return
        key = self._key(remote, ua)
        now = time.monotonic()
        with self._lock:
            sess = self._sessions.get(key)
            if sess is None:
                self._sessions[key] = {
                    "remote": remote,
                    "ua": ua or "",
                    "label": self._ua_label(ua),
                    "seen": now,
                    "first": now,
                }
                logger.info(
                    "client joined %s (%s) — %d active",
                    remote,
                    self._ua_label(ua),
                    len(self._sessions),
                )
            else:
                sess["seen"] = now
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
            lived = max(0.0, s["seen"] - s["first"])
            logger.info(
                "client left %s (%s) after %s — %d active",
                s["remote"],
                s["label"],
                _fmt_duration(lived),
                len(self._sessions),
            )

    def sweep(self) -> None:
        with self._lock:
            self._sweep_locked(time.monotonic())


def _fmt_duration(seconds: float) -> str:
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m}m{s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m"


sessions = ClientSessions()


def configure_logging(level: int = logging.INFO) -> None:
    """Console logging without Werkzeug request spam."""
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(
            level=level,
            format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
            datefmt="%H:%M:%S",
        )
    else:
        root.setLevel(level)
    # Quiet the full access log; we track clients ourselves.
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)

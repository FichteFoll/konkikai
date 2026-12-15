"""
Domain-keyed leases protecting local playback intent from stale room state.

Outbound local intent opens a lease {domain, seq, expected, deadline}.
Inbound passive/periodic updates are dropped while a lease is open; forced
updates (doSeek / ignoringOnTheFly from others) apply and close the lease.
Lease ends on: forced override, convergence to expected, or deadline (logged).
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

from konkikai.logutil import TRACE

logger = logging.getLogger(__name__)

# Domains we protect
POSITION = "position"
PAUSE = "pause"
SPEED = "speed"
PLAYLIST = "playlist"

_DEFAULT_TTL = {
    POSITION: 2.5,
    PAUSE: 2.0,
    SPEED: 2.0,
    PLAYLIST: 3.0,
}


@dataclass
class Lease:
    domain: str
    seq: int
    expected: Any
    deadline: float  # monotonic
    reason: str = ""


class LocalChangeGate:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._leases: dict[str, Lease] = {}
        self._seq = 0

    def open(
        self,
        domain: str,
        expected: Any,
        *,
        ttl_s: float | None = None,
        reason: str = "",
    ) -> int:
        """Open or replace a lease for domain. Returns seq."""
        ttl = float(ttl_s if ttl_s is not None else _DEFAULT_TTL.get(domain, 2.0))
        with self._lock:
            self._seq += 1
            seq = self._seq
            prev = self._leases.get(domain)
            self._leases[domain] = Lease(
                domain=domain,
                seq=seq,
                expected=expected,
                deadline=time.monotonic() + ttl,
                reason=reason or (prev.reason if prev else ""),
            )
            logger.debug(
                "lease open domain=%s seq=%s expected=%r ttl=%.2f reason=%s",
                domain,
                seq,
                expected,
                ttl,
                reason,
            )
            return seq

    def close(self, domain: str, *, why: str = "") -> None:
        with self._lock:
            if domain in self._leases:
                logger.debug("lease close domain=%s why=%s", domain, why)
                del self._leases[domain]

    def is_open(self, domain: str) -> bool:
        self.expire()
        with self._lock:
            return domain in self._leases

    def should_apply_inbound(self, domain: str, *, forced: bool) -> bool:
        """
        Whether an inbound room update for domain may affect local player.

        forced=True: explicit remote seek / ignoringOnTheFly — applies and closes lease.
        forced=False: passive State echo — dropped while lease open.
        """
        self.expire()
        with self._lock:
            if domain not in self._leases:
                return True
            if forced:
                logger.debug(
                    "lease close domain=%s why=forced-inbound",
                    domain,
                )
                del self._leases[domain]
                return True
            logger.log(
                TRACE,
                "lease block domain=%s inbound passive (seq=%s)",
                domain,
                self._leases[domain].seq,
            )
            return False

    def note_convergence(self, domain: str, value: Any, *, tol: float | None = None) -> None:
        """Close lease if observed value matches expected (within tol for floats)."""
        with self._lock:
            lease = self._leases.get(domain)
            if not lease:
                return
            exp = lease.expected
            ok = False
            if (
                tol is not None
                and isinstance(exp, (int, float))
                and isinstance(value, (int, float))
            ):
                ok = abs(float(value) - float(exp)) <= tol
            else:
                ok = value == exp
            if ok:
                logger.debug(
                    "lease close domain=%s why=converged value=%r",
                    domain,
                    value,
                )
                del self._leases[domain]

    def expire(self) -> None:
        now = time.monotonic()
        with self._lock:
            dead = [d for d, lease in self._leases.items() if now >= lease.deadline]
            for d in dead:
                lease = self._leases.pop(d)
                logger.debug(
                    "lease expired domain=%s seq=%s expected=%r reason=%s",
                    d,
                    lease.seq,
                    lease.expected,
                    lease.reason or "-",
                )

    def snapshot(self) -> dict[str, dict[str, Any]]:
        self.expire()
        with self._lock:
            return {
                d: {
                    "seq": L.seq,
                    "expected": L.expected,
                    "remaining_s": max(0.0, L.deadline - time.monotonic()),
                    "reason": L.reason,
                }
                for d, L in self._leases.items()
            }

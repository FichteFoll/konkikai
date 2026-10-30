"""
Own and manage a single mpv process for PlayerCTL-Web.

Spawns mpv with --input-ipc-server on an XDG runtime socket, reuses the
existing JSON IPC client in mpv_ipc, and defines lifecycle:

  - App quit → SIGTERM mpv (then SIGKILL after grace).
  - mpv crash / user close / EOF → optional restart (idle by default).
  - Coexists with user mpv.conf and scripts; only passes flags we need.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)


class MpvStartError(RuntimeError):
    pass


def xdg_runtime_dir() -> Path:
    raw = (os.environ.get("XDG_RUNTIME_DIR") or "").strip()
    if raw:
        p = Path(raw)
        if p.is_dir():
            return p
    # Fallback (should be rare on modern Arch)
    fallback = Path(f"/tmp/playerctl-web-{os.getuid()}")
    fallback.mkdir(parents=True, exist_ok=True)
    try:
        fallback.chmod(0o700)
    except OSError:
        pass
    return fallback


def default_ipc_socket_path() -> Path:
    # Per-process path so official Syncplay's mpv (or a second instance) cannot collide.
    return xdg_runtime_dir() / f"simulplay-mpv-{os.getpid()}.sock"


class MpvManager:
    """
    Lifecycle manager for one mpv instance.

    Thread-safe start/stop; poll thread watches the process.
    """

    def __init__(
        self,
        *,
        socket_path: Path | None = None,
        extra_args: list[str] | None = None,
        restart_on_exit: bool = False,
        on_exit: Callable[[int | None], None] | None = None,
    ):
        self.socket_path = Path(socket_path) if socket_path else default_ipc_socket_path()
        self.extra_args = list(extra_args or [])
        self.restart_on_exit = restart_on_exit
        self.on_exit = on_exit
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._watch_thread: threading.Thread | None = None
        self._stopping = False
        self._last_file: str | None = None

    @property
    def pid(self) -> int | None:
        p = self._proc
        return p.pid if p and p.poll() is None else None

    @property
    def running(self) -> bool:
        p = self._proc
        return p is not None and p.poll() is None

    @property
    def ipc_socket(self) -> str:
        return str(self.socket_path)

    def _socket_ready(self) -> bool:
        path = self.socket_path
        try:
            import stat
            st = path.stat()
            return stat.S_ISSOCK(st.st_mode)
        except OSError:
            return False

    def wait_until_ready(self, timeout_s: float = 5.0) -> bool:
        """Block until IPC socket accepts connections (or timeout)."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self.running and self._socket_ready():
                os.environ["MPV_IPC_SOCKET"] = str(self.socket_path)
                # Probe connect
                try:
                    import socket as _socket
                    with _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM) as s:
                        s.settimeout(0.3)
                        s.connect(str(self.socket_path))
                    return True
                except OSError:
                    pass
            time.sleep(0.05)
        return False

    def start(self, *, load_file: str | None = None) -> None:
        """Spawn mpv if not already running; raise ``MpvStartError`` when its IPC socket does not come up."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                if load_file:
                    self._last_file = load_file
                    # loadfile via IPC when already up — caller can also use mpv_ipc
                return
            self._stopping = False
            self._spawn_locked(load_file=load_file)

    def _spawn_locked(self, *, load_file: str | None = None) -> None:
        # Remove stale socket
        try:
            if self.socket_path.exists():
                self.socket_path.unlink()
        except OSError:
            pass
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)

        args = [
            "mpv",
            f"--input-ipc-server={self.socket_path}",
            "--idle=yes",
            "--force-window=yes",
            "--keep-open=yes",
            # Do not override user config; only add what we need.
            "--no-terminal",
        ]
        args.extend(self.extra_args)
        if load_file:
            args.append(load_file)
            self._last_file = load_file

        logger.info("Starting mpv: %s", " ".join(args[:6]) + " …")
        try:
            self._proc = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,  # own process group for clean kill
            )
        except FileNotFoundError as e:
            self._proc = None
            raise MpvStartError("mpv binary not found on PATH") from e

        self._watch_thread = threading.Thread(
            target=self._watch_loop,
            name="mpv-watch",
            daemon=True,
        )
        self._watch_thread.start()
        # Wait until the path is a live Unix socket (exists alone is not enough).
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if self._socket_ready():
                os.environ["MPV_IPC_SOCKET"] = str(self.socket_path)
                logger.info(
                    "mpv ready pid=%s ipc=%s",
                    self._proc.pid if self._proc else "?",
                    self.socket_path,
                )
                return
            if self._proc and self._proc.poll() is not None:
                raise MpvStartError(f"mpv exited during startup (code={self._proc.returncode})")
            time.sleep(0.05)
        raise MpvStartError(f"mpv IPC socket {self.socket_path} not ready within 8s")

    def _watch_loop(self) -> None:
        proc = self._proc
        if not proc:
            return
        code = proc.wait()
        logger.info("mpv exited code=%s", code)
        if self.on_exit:
            try:
                self.on_exit(code)
            except Exception:
                logger.exception("on_exit callback failed")
        if self._stopping:
            return
        if self.restart_on_exit:
            logger.info("Restarting mpv (restart_on_exit=True)")
            time.sleep(0.3)
            with self._lock:
                if self._stopping:
                    return
                try:
                    self._spawn_locked(load_file=self._last_file)
                except Exception:
                    logger.exception("mpv restart failed")

    def stop(self, *, grace_s: float = 2.0) -> None:
        """Terminate mpv and clean socket. Safe to call multiple times."""
        with self._lock:
            self._stopping = True
            proc = self._proc
            self._proc = None
        if proc is None:
            self._cleanup_socket()
            return
        if proc.poll() is not None:
            self._cleanup_socket()
            return
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, OSError):
            try:
                proc.terminate()
            except OSError:
                pass
        try:
            proc.wait(timeout=grace_s)
        except subprocess.TimeoutExpired:
            logger.warning("mpv did not exit after SIGTERM; SIGKILL")
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, OSError):
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass
        self._cleanup_socket()
        logger.info("mpv stopped")

    def _cleanup_socket(self) -> None:
        try:
            if self.socket_path.exists():
                self.socket_path.unlink()
        except OSError:
            pass
        if os.environ.get("MPV_IPC_SOCKET") == str(self.socket_path):
            os.environ.pop("MPV_IPC_SOCKET", None)

    def status_snapshot(self) -> dict[str, Any]:
        """Lightweight process status (no IPC)."""
        return {
            "running": self.running,
            "pid": self.pid,
            "ipc_socket": str(self.socket_path) if self.running else None,
            "last_file": self._last_file,
        }


# Process-global manager (one mpv per Flask process).
_manager: MpvManager | None = None
_manager_lock = threading.Lock()


def get_mpv_manager() -> MpvManager:
    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = MpvManager(restart_on_exit=False)
        return _manager


def ensure_mpv_running() -> MpvManager:
    m = get_mpv_manager()
    if not m.running:
        m.start()
    return m

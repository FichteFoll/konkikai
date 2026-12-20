"""
Own and manage a single mpv process for konkikai.

Spawns mpv with --input-ipc-server:
  - POSIX: Unix domain socket under XDG_RUNTIME_DIR
  - Windows: named pipe \\\\.\\pipe\\konkikai-mpv-<pid>

Reuses the JSON IPC client and defines lifecycle:

  - App quit → terminate mpv (then kill after grace).
  - mpv crash / user close → on_exit callback (the backend shuts down).
  - Coexists with user mpv.conf and scripts; only passes flags we need.
"""

from __future__ import annotations

import contextlib
import logging
import os
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_IS_WINDOWS = sys.platform == "win32"


def resolve_mpv_binary(configured: str | None = None) -> str:
    """Configured path, else next to a frozen exe, else PATH.

    Raises ``MpvStartError`` when nothing is found. Does not search ``cwd``,
    and does not walk through a venv's ``sys.executable`` symlink into
    ``/usr/bin`` (that would always pick system mpv over a PATH override).
    """
    import shutil

    raw = (configured or "").strip()
    if raw:
        candidate = Path(raw).expanduser()
        if candidate.is_file():
            return str(candidate.resolve())
        which = shutil.which(raw)
        if which:
            return which
        raise MpvStartError(f"configured mpv path not found: {raw}")

    # Only next to the real on-disk binary when frozen (PyInstaller onedir).
    # Do not Path.resolve() the interpreter — that follows a venv to /usr/bin.
    if getattr(sys, "frozen", False):
        root = Path(sys.executable).parent
        for name in ("mpv.exe", "mpv"):
            for hit in (root / name, root / "mpv" / name):
                if hit.is_file():
                    return str(hit)

    which = shutil.which("mpv") or shutil.which("mpv.exe")
    if which:
        return which
    raise MpvStartError("mpv binary not found on PATH")


_PROTECTED_MPV_FLAGS = (
    "--input-ipc-server",
    "--idle",
    "--no-idle",
    "--force-window",
    "--keep-open",
    "--no-keep-open",
    "--no-terminal",
)
# Only these take a separate following token when written without '='.
_PROTECTED_MPV_FLAGS_WITH_VALUE = frozenset({"--input-ipc-server"})


def _split_mpv_args(raw: str) -> list[str]:
    """Split ``[mpv] args``.

    POSIX uses ``shlex`` (single quotes, backslash escapes). Windows uses a
    simple double-quote tokenizer so paths with spaces stay one token.
    """
    import shlex

    if not _IS_WINDOWS:
        try:
            return shlex.split(raw)
        except ValueError as e:
            logger.warning("invalid mpv.args %r: %s", raw, e)
            return []
    out: list[str] = []
    buf: list[str] = []
    in_quote = False
    i = 0
    while i < len(raw):
        c = raw[i]
        if c == '"':
            in_quote = not in_quote
            i += 1
            continue
        if c.isspace() and not in_quote:
            if buf:
                out.append("".join(buf))
                buf = []
            i += 1
            continue
        buf.append(c)
        i += 1
    if buf:
        out.append("".join(buf))
    return out


def extra_args_from_config() -> list[str]:
    """Parse ``[mpv] args`` from config.toml.

    Protected flags that would break our IPC ownership are dropped (accident
    guard, not a security boundary — ``--script=`` and friends still pass).
    Only ``--input-ipc-server`` consumes a following space-separated value.
    """
    try:
        from konkikai import config

        raw = (config.read_app_settings().get("mpvArgs") or "").strip()
    except Exception:
        return []
    if not raw:
        return []
    tokens = _split_mpv_args(raw)
    out: list[str] = []
    skip_next = False
    for tok in tokens:
        if skip_next:
            skip_next = False
            logger.warning("ignoring value of protected mpv arg: %r", tok)
            continue
        if not tok:
            continue
        head = tok.split("=", 1)[0]
        protected = head in _PROTECTED_MPV_FLAGS or any(
            tok.startswith(f"{p}=") for p in _PROTECTED_MPV_FLAGS
        )
        if protected:
            logger.warning("ignoring protected mpv arg %r", tok)
            if "=" not in tok and head in _PROTECTED_MPV_FLAGS_WITH_VALUE:
                skip_next = True
            continue
        out.append(tok)
    return out


def configured_mpv_path() -> str | None:
    try:
        from konkikai import config

        raw = (config.read_app_settings().get("mpvPath") or "").strip()
        return raw or None
    except Exception:
        return None


class MpvStartError(RuntimeError):
    pass


def xdg_runtime_dir() -> Path:
    raw = (os.environ.get("XDG_RUNTIME_DIR") or "").strip()
    if raw:
        p = Path(raw)
        if p.is_dir():
            return p
    uid = os.getuid()
    fallback = Path(tempfile.gettempdir()) / f"konkikai-{uid}"
    if not _is_own_directory(fallback, uid):
        logger.warning(
            "%s is not a directory owned by uid %d; using a new private one", fallback, uid
        )
        return Path(tempfile.mkdtemp(prefix=f"konkikai-{uid}-"))
    with contextlib.suppress(OSError):
        fallback.chmod(0o700)
    return fallback


def _is_own_directory(path: Path, uid: int) -> bool:
    """Create ``path`` if missing; true if it is a real directory owned by ``uid``.

    ``lstat`` keeps a symlink planted by another user from passing as a directory.
    """
    try:
        path.mkdir(mode=0o700, exist_ok=True)
        st = path.lstat()
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == uid


def default_ipc_endpoint() -> str:
    """IPC address for --input-ipc-server (Unix path or \\\\.\\pipe\\name)."""
    if _IS_WINDOWS:
        # Per-process name so a second instance / official Syncplay cannot collide.
        return rf"\\.\pipe\konkikai-mpv-{os.getpid()}"
    return str(xdg_runtime_dir() / f"konkikai-mpv-{os.getpid()}.sock")


def default_ipc_socket_path() -> Path:
    """POSIX-only helper kept for existing tests that pass a Path."""
    if _IS_WINDOWS:
        raise RuntimeError("default_ipc_socket_path is POSIX-only; use default_ipc_endpoint()")
    return Path(default_ipc_endpoint())


class MpvManager:
    """
    Lifecycle manager for one mpv instance.

    Thread-safe start/stop; poll thread watches the process.
    """

    def __init__(
        self,
        *,
        socket_path: Path | str | None = None,
        extra_args: list[str] | None = None,
        on_exit: Callable[[int | None], None] | None = None,
    ):
        if socket_path is not None:
            self.ipc_endpoint = str(socket_path)
        else:
            self.ipc_endpoint = default_ipc_endpoint()
        # Historical attribute: Path on POSIX, pipe path string on Windows.
        self.socket_path = Path(self.ipc_endpoint) if not _IS_WINDOWS else self.ipc_endpoint  # type: ignore[assignment]
        self.extra_args = list(extra_args or [])
        self.on_exit = on_exit
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._watch_thread: threading.Thread | None = None
        self._last_file: str | None = None
        self._started_at = 0.0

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
        return self.ipc_endpoint

    def _endpoint_ready(self) -> bool:
        if _IS_WINDOWS:
            try:
                from konkikai.mpv.winpipe import open_pipe

                pipe = open_pipe(self.ipc_endpoint, timeout=0.2)
                pipe.close()
                return True
            except Exception:
                return False
        path = Path(self.ipc_endpoint)
        try:
            import stat

            st = path.stat()
            return stat.S_ISSOCK(st.st_mode)
        except OSError:
            return False

    def start(self, *, load_file: str | None = None) -> None:
        """Spawn mpv if not already running; raise when its IPC endpoint does not come up."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                if load_file:
                    self._last_file = load_file
                return
            self._spawn_locked(load_file=load_file)

    def _spawn_locked(self, *, load_file: str | None = None) -> None:
        if not _IS_WINDOWS:
            try:
                p = Path(self.ipc_endpoint)
                if p.exists():
                    p.unlink()
            except OSError:
                pass
            Path(self.ipc_endpoint).parent.mkdir(parents=True, exist_ok=True)

        binary = resolve_mpv_binary(configured_mpv_path())
        # Instance extra_args (tests) win; otherwise config.toml [mpv] args.
        runtime_extra = list(self.extra_args) if self.extra_args else extra_args_from_config()
        args = [
            binary,
            f"--input-ipc-server={self.ipc_endpoint}",
            "--idle=yes",
            "--force-window=yes",
            "--keep-open=yes",
            "--no-terminal",
        ]
        args.extend(runtime_extra)
        if load_file:
            args.append(load_file)
            self._last_file = load_file

        logger.info(
            "Starting mpv binary=%s ipc=%s extra args=%s", binary, self.ipc_endpoint, runtime_extra
        )
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if _IS_WINDOWS:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            if creationflags:
                popen_kwargs["creationflags"] = creationflags
        else:
            popen_kwargs["start_new_session"] = True
        try:
            self._proc = subprocess.Popen(args, **popen_kwargs)
        except OSError as e:
            self._proc = None
            raise MpvStartError(f"could not start mpv ({binary}): {e}") from e

        if _IS_WINDOWS and self._proc is not None:
            try:
                from konkikai.winjob import assign_pid_to_job

                assign_pid_to_job(self._proc.pid)
            except Exception as e:
                logger.debug("Job Object assign for mpv skipped: %s", e)

        self._started_at = time.monotonic()
        self._watch_thread = threading.Thread(
            target=self._watch_loop,
            name="mpv-watch",
            daemon=True,
        )
        self._watch_thread.start()
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if self._endpoint_ready():
                os.environ["MPV_IPC_SOCKET"] = self.ipc_endpoint
                logger.info(
                    "mpv ready pid=%s ipc=%s",
                    self._proc.pid if self._proc else "?",
                    self.ipc_endpoint,
                )
                return
            if self._proc and self._proc.poll() is not None:
                raise MpvStartError(f"mpv exited during startup (code={self._proc.returncode})")
            time.sleep(0.05)
        raise MpvStartError(f"mpv IPC endpoint {self.ipc_endpoint} not ready within 8s")

    def _watch_loop(self) -> None:
        proc = self._proc
        if not proc:
            return
        code = proc.wait()
        uptime = time.monotonic() - self._started_at
        with self._lock:
            # `stop` forgets the process before it terminates it.
            stopped = self._proc is not proc
        if stopped or code == 0:
            logger.info("mpv exited code=%s after %.0f s", code, uptime)
        else:
            logger.warning("mpv exited unexpectedly code=%s after %.0f s", code, uptime)
        if self.on_exit:
            try:
                self.on_exit(code)
            except Exception:
                logger.exception("on_exit callback failed")

    def stop(self, *, grace_s: float = 2.0) -> None:
        """Terminate mpv and clean endpoint. Safe to call multiple times."""
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is None:
            self._cleanup_endpoint()
            return
        if proc.poll() is not None:
            self._cleanup_endpoint()
            return
        try:
            if _IS_WINDOWS:
                proc.terminate()
            else:
                os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError, OSError:
            with contextlib.suppress(OSError):
                proc.terminate()
        try:
            proc.wait(timeout=grace_s)
        except subprocess.TimeoutExpired:
            logger.warning("mpv did not exit after terminate; killing")
            try:
                if _IS_WINDOWS:
                    proc.kill()
                else:
                    os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError, OSError:
                with contextlib.suppress(OSError):
                    proc.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=1.0)
        self._cleanup_endpoint()
        logger.info("mpv stopped")

    def _cleanup_endpoint(self) -> None:
        if not _IS_WINDOWS:
            try:
                p = Path(self.ipc_endpoint)
                if p.exists():
                    p.unlink()
            except OSError:
                pass
        if os.environ.get("MPV_IPC_SOCKET") == self.ipc_endpoint:
            os.environ.pop("MPV_IPC_SOCKET", None)

    def status_snapshot(self) -> dict[str, Any]:
        """Lightweight process status (no IPC)."""
        return {
            "running": self.running,
            "pid": self.pid,
            "ipc_socket": self.ipc_endpoint if self.running else None,
            "last_file": self._last_file,
        }


_manager: MpvManager | None = None
_manager_lock = threading.Lock()


def get_mpv_manager() -> MpvManager:
    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = MpvManager()
        return _manager

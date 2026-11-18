import functools
import json
import logging
import math
from konkikai.logutil import TRACE, fmt_duration
from konkikai.media import warmup as media_warmup
from konkikai.mpv import client as mpv_client
from konkikai.mpv import ipc as mpv_ipc
from konkikai.syncplay.file_match import same_duration, same_filename, same_filesize
from konkikai.syncplay.playlist_diff import diff_playlists
from konkikai.syncplay.playlist_markers import close_sections, name_section_ends
from konkikai.syncplay.local_leases import LocalChangeGate, POSITION, PAUSE, SPEED
from konkikai.syncplay import trusted_domains
from konkikai.config import read_trusted_domains
from konkikai.mpv.client import MpvEvent
import os
import queue
import socket
import threading
import time
from collections import Counter
from pathlib import Path

logger = logging.getLogger(__name__)

# Official Syncplay drops quiet clients around PROTOCOL_TIMEOUT (12.5s).
# Keep replies prompt and reconnect when the TCP session dies.
_RECV_TIMEOUT_S = 1.0
_RECONNECT_MIN_S = 1.0
_RECONNECT_MAX_S = 30.0

# Feature flags advertised by recent official clients (client.py getFeatures).
# sharedPlaylists is required for playlistChange / playlistIndex to work.
_CLIENT_FEATURES = {
    "sharedPlaylists": True,
    "chat": False,
    "featureList": True,
    "readiness": True,
    "managedRooms": False,
    "persistentRooms": False,
    "setOthersReadiness": False,
    "uiMode": "konkikai",
}



def unique_playlist_first_wins(files: list) -> list:
    """Keep first occurrence of each playlist entry; drop later duplicates.

    Matches official Syncplay GUI (`PlaylistWidget.updatePlaylist`): when a
    playlist is applied, later exact duplicates are discarded. Add paths
    already reject duplicates; inbound playlistChange did not, so peers
    (or a full replace) could leave repeated rows in the room list.
    """
    seen: set[str] = set()
    out: list = []
    for raw in files:
        if raw is None:
            continue
        s = str(raw)
        if s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def normalize_playlist(files: list) -> list:
    """Drop duplicate entries, close every section explicitly,
    and name closing markers after their sections."""
    return name_section_ends(close_sections(unique_playlist_first_wins(files)))


def _env_flag(name: str) -> bool:
    v = (os.environ.get(name) or "").strip().lower()
    return v in ("1", "true", "yes", "on")


def _env_flag_default_on(name: str) -> bool:
    """True unless the env var is an explicit off value (0/false/no/off)."""
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return True
    v = str(raw).strip().lower()
    if v in ("0", "false", "no", "off"):
        return False
    return v in ("1", "true", "yes", "on")


def _meta_number(value, kind):
    """Positive duration or size from a peer's file, or None (sizes may be hashed)."""
    try:
        number = kind(float(value))
    except (TypeError, ValueError):
        return None
    return number if number > 1 else None


def _vote_file_meta(values: list, current):
    """Keep `current` while any peer has it; else the most common value, ties to the largest."""
    counts = Counter(v for v in values if v is not None)
    if not counts or current in counts:
        return current
    return max(counts.items(), key=lambda item: (item[1], item[0]))[0]


class SyncplayConnection:
    def __init__(self, server, room, name):
        self.server = server
        self.room = room
        self.original_name = name
        # Standalone (own mpv): real client name. Legacy attach: suffix to avoid collision.
        self._owns_player = mpv_ipc.owns_mpv()
        self.name = name if self._owns_player else (name + "_konkikai")
        self._pending_mpv_load = False
        self._owned_nudge_dir = 0  # -1 speedup, +1 slowdown, 0 none
        self._owned_nudge_hits = 0
        # Monotonic time until which rate nudges stay off after a manual speed change.
        self._rate_nudge_paused_until = 0.0
        # Last room playhead from server State (for join mid-playback).
        self._room_pos: float | None = None
        self._room_pos_mono = 0.0  # when _room_pos was recorded from a ping
        self._room_paused: bool = True
        self._room_set_by: str | None = None  # who set _room_pos (State setBy)
        self._last_pause: dict | None = None  # see _record_pause
        self._join_synced = False  # True after we've seeked mpv to room pos
        self._room_state_seen = False  # True after first State/playstate
        self._mpv_aligned = False  # True after mpv matches room head
        self._eof_handled = False
        self._start_at_zero = False  # local file switch → open at 0 + doSeek
        # The item a user of this client picked, which opens even on an untrusted
        # domain, and the untrusted URL the room switched to that was not opened.
        self._user_picked_item: str | None = None
        self._untrusted_blocked: str | None = None
        # After a local episode switch we open at 0:00 and announce doSeek.
        # Until the server playstate drops near 0, ignore large room positions
        # left over from the previous file (especially alone-in-room).
        self._hold_room_pos_at_zero = False
        # After a network file change, wait for State before loadfile so we
        # do not open at 0:00 and yank the room (join / peer index change).
        self._awaiting_room_head = False
        self._load_generation = 0
        # All loads run on one loader thread, which coalesces requests: a request
        # counts as served once a run decided on the state it was made for.
        # The lock makes that decision atomic with the room head arriving
        # (_room_pos and _awaiting_room_head), so a deferred load runs exactly once.
        self._load_lock = threading.Lock()
        self._load_wanted = threading.Event()
        self._load_requested = 0
        self._load_served = 0
        # Room-head seeks must not run on the State/ping path: mpv IPC (especially
        # on Windows + UNC) can exceed the server's ping budget and get us kicked.
        self._seek_in_flight = False
        self._seek_lock = threading.Lock()
        self._suppress_local_seek_until = 0.0
        self._last_local_playlist_index_change = 0.0  # mono
        self._allow_autoplay_ready = False
        self._leases = LocalChangeGate()
        self.client_ignoring_on_the_fly = 0
        self.server_ignoring_on_the_fly = 0
        self._last_reported_pos: float | None = None
        self._last_reported_paused: bool | None = None
        self._pending_state_change = False  # next State reply includes doSeek
        # Serializes the reported baseline (_last_reported_*, _ps_mono, suppression)
        # with the mpv writes it describes, and the ping reply with the push, so a
        # write's own property-change never reads as local intent and a reply built
        # before a push can never be sent after it.
        self._mpv_state_lock = threading.RLock()
        self._last_client_rtt = 0.05
        # Latest ping exchange, replaced as a whole so that readers need no lock.
        self._sync_status: dict | None = None
        self._mpv_unsubscribe = None
        # mpv events are handled off the mpv client's dispatch thread: handling
        # waits for _mpv_state_lock, which would delay every other subscriber.
        self._mpv_events: queue.Queue[MpvEvent | None] = queue.Queue()
        self._mpv_event_thread = None
        self._warmup_timer: threading.Timer | None = None
        self._warmup_lock = threading.Lock()
        self._warmup_generation = 0
        self._list_refresh_stop = threading.Event()
        self.connection = None
        self.playlist = []
        # Last playlist the room confirmed, the baseline for logging its changes
        self._room_playlist: list[str] | None = None
        # Basename of the item the room last selected, the baseline for logging selection changes
        self._room_selection: str | None = None
        self.current_item = None
        self.playlist_index = None
        # Last List/Set snapshot of room members: name -> {file, position, paused, ready, ...}
        self.room_users: dict[str, dict] = {}
        # Ring buffer of human-readable log lines for the local UI
        self._log_lines: list[str] = []
        self._log_max = 200
        self.last_update = 0
        self.message_queue = queue.Queue()
        # Bumped on every teardown; queued messages carry the generation they were received in.
        self._conn_generation = 0
        self.running = False
        self._connected = False
        self.lock = threading.RLock()
        self._conn_lock = threading.Lock()  # protects self.connection swap
        self._recv_thread = None
        self._proc_thread = None
        self._list_refresh_thread = None
        self._load_thread = None
        # Syncplay autoplay: claim current file loaded + ready so the room can
        # start with a single real viewer. Runtime toggle: /api/syncplay_autoplay
        # (UI "Autoplay"); env KONKIKAI_PRETEND_PLAYING sets process default.
        #
        # Politeness contract:
        #   Syncplay autoplay needs ≥2 ready clients. Never cause "Slowing down due
        #   to time difference with …_konkikai". Report at/above room global, silent
        #   adjustment jumps, no doSeek, never lead the room.
        # Autoplay (virtual ready client) is on by default; set either env var to
        # 0/false/off to disable at startup.
        # Virtual second client was a hack for attaching alongside the official client.
        # Standalone owns mpv: we are a normal client — no pretend_playing.
        if self._owns_player:
            self.pretend_playing = False
        else:
            self.pretend_playing = _env_flag_default_on(
                "KONKIKAI_PRETEND_PLAYING"
            ) and _env_flag_default_on("SYNCPLAY_PRETEND_PLAYING")
        self._advertised_file: str | None = None
        # Missing file last reported at info level; repeats go to debug.
        self._missing_advertise_logged: str | None = None
        self._ready_advertised = False
        self._ready_sent_once = False
        # basename -> full file.name last seen from a peer (URLs keep full path).
        self._peer_names_by_base: dict[str, str] = {}
        # Virtual playhead (what we report). Always ≥ room global + small lead.
        self._ps_pos = 0.0
        self._ps_paused = True
        self._ps_mono = time.monotonic()
        self._ps_initialized = False
        self._ps_rate = 1.0
        # Room global tracked from server State (messageAge-adjusted), extrapolated
        # with wall clock while unpaused — same idea as SyncplayClient.getGlobalPosition.
        self._global_pos = 0.0
        self._global_paused = True
        self._global_mono = time.monotonic()
        self._global_initialized = False
        # File metadata learned from other room members.
        self._ps_duration: float | None = None
        self._ps_duration_source: str | None = None  # "peer" | "fallback"
        self._ps_size: int | None = None  # bytes, from peers
        self._ps_meta_path: str | None = None  # path size/duration belong to
        self._meta_dirty = False
        # Smoothed one-way delay estimate (seconds) for messageAge.
        self._fwd_delay = 0.05
        # Temporary not-ready hold (e.g. display modeset). While active, suppress
        # isReady=true so Syncplay autoplay cannot unpause the room mid-resync.
        self._ready_hold_until = 0.0  # monotonic deadline; 0 = no hold
        self._ready_hold_timer: threading.Timer | None = None
        self._ready_hold_lock = threading.Lock()
        if self.pretend_playing:
            logger.info(
                "Syncplay autoplay enabled at startup (env) — "
                "polite virtual playhead (never lag the room / never slow others)"
            )

    @property
    def connected(self):
        return self._connected and self.connection is not None

    def _advance_after_eof(self) -> None:
        """Idempotent next-item: only if room index still matches the index we finished.

        Separators are a hard stop: do not select them and do not walk past them.
        Always open the new item at 0:00 (doSeek), never at the previous file's head.
        Like the official client, it does not advance to a URL on an untrusted domain.
        """
        trust = read_trusted_domains()
        with self.lock:
            files = list(self.playlist or [])
            idx = self.playlist_index
            if not isinstance(idx, int) or not files:
                return
            from_idx = idx
            # Suppress if we or room just changed index
            if time.monotonic() - float(getattr(self, "_last_local_playlist_index_change", 0) or 0) < 5.0:
                logger.debug("eof advance suppressed (recent index change)")
                return
            next_idx = from_idx + 1
            if next_idx >= len(files):
                logger.debug("eof: end of playlist at index %s", from_idx)
                self._log_line("End of playlist")
                return
            nxt = files[next_idx]
            # Barrier: separator ends the auto-advance run without selecting it.
            if self._is_separator_line(nxt):
                logger.info(
                    "eof: next item is separator at %s — stopping (not selected)",
                    next_idx,
                )
                self._log_line("End of section (separator)")
                return
            if self._is_untrusted_url(nxt, trust):
                logger.info("eof: next item is on an untrusted domain at %s — stopping", next_idx)
                self._log_line(f"Not advancing to {self._playlist_entry_label(nxt)}: untrusted domain")
                return
            self.playlist_index = next_idx
            self.current_item = nxt
            # Open the next file at 0:00 paused and doSeek the room.
            self._start_at_zero = True
            self._hold_room_pos_at_zero = True
            self._room_pos = 0.0
            self._room_pos_mono = time.monotonic()
            self._room_paused = True
            self._room_set_by = self.name
            self._join_synced = False
            self._mpv_aligned = False
            self._eof_handled = False
            self._last_local_playlist_index_change = time.monotonic()
            self._pending_mpv_load = True
        self._notify_ui("playlist")
        logger.debug("eof: advancing playlist %s → %s (%r)", from_idx, next_idx, nxt)
        self._log_line(f"Next after EOF → \"{self._syncplay_filename(nxt) or nxt}\"")
        try:
            self._send({"Set": {"playlistIndex": {"index": next_idx}}})
        except Exception as e:
            logger.warning("eof playlistIndex send failed: %s", e)
        self._request_mpv_load()


    @staticmethod
    def _is_separator_line(path: str) -> bool:
        return bool(path and path.lstrip().startswith("-" * 10))

    def _list_refresh_loop(self) -> None:
        """Ask the server for List every 15s so departed users leave the UI."""
        while self.running and not self._list_refresh_stop.wait(15.0):
            try:
                if self._connected and self.connection:
                    self._send({"List": None})
            except Exception:
                pass

    def _request_mpv_load(self) -> None:
        """Have the loader thread load the current item into mpv; returns at once.

        Resolving the media path can walk the media directories,
        which must not delay the ping replies of the receive thread.
        """
        with self._load_lock:
            self._load_requested += 1
        self._load_wanted.set()

    def _load_loop(self) -> None:
        while self.running:
            self._load_wanted.wait()
            self._load_wanted.clear()
            if not self.running:
                return
            try:
                self._mpv_load_current()
            except Exception as e:
                logger.warning("mpv load failed: %s", e)

    def start(self):
        """Start whichever worker threads are not alive; safe to call repeatedly.

        Threads that saw ``running`` cleared but have not exited yet
        keep running once it is set again, so they are not started twice.
        """
        if not (self.room or "").strip():
            logger.info("Syncplay start skipped — no room configured")
            self.running = False
            return
        self.running = True
        if self._owns_player:
            self._mpv_event_thread = self._ensure_thread(
                self._mpv_event_thread, self._mpv_event_loop, "syncplay-mpv"
            )
            if self._mpv_unsubscribe is None:
                self._mpv_unsubscribe = mpv_client.get_mpv_client().subscribe(self._mpv_events.put)
        self._list_refresh_stop.clear()
        self._recv_thread = self._ensure_thread(
            self._recv_thread, self._receive_loop, "syncplay-recv"
        )
        self._proc_thread = self._ensure_thread(
            self._proc_thread, self._process_loop, "syncplay-proc"
        )
        self._list_refresh_thread = self._ensure_thread(
            self._list_refresh_thread, self._list_refresh_loop, "syncplay-list"
        )
        self._load_thread = self._ensure_thread(
            self._load_thread, self._load_loop, "syncplay-load"
        )

    @staticmethod
    def _ensure_thread(thread, target, name):
        if thread is not None and thread.is_alive():
            return thread
        thread = threading.Thread(target=target, name=name, daemon=True)
        thread.start()
        return thread

    def stop(self):
        """Leave the room: stop the workers and close the server connection."""
        if self.running:
            logger.info("Disconnecting from Syncplay server")
        self.running = False
        unsubscribe, self._mpv_unsubscribe = self._mpv_unsubscribe, None
        if unsubscribe is not None:
            unsubscribe()
        self._mpv_events.put(None)
        self._cancel_warmup_timer()
        try:
            self._list_refresh_stop.set()
        except Exception:
            pass
        self._load_wanted.set()
        self._teardown_connection()

    def _teardown_connection(self):
        logger.log(
            TRACE,
            "teardown_connection gen=%s connected=%s",
            self._conn_generation,
            self._connected,
        )
        with self._conn_lock:
            conn = self.connection
            self.connection = None
            self._connected = False
        with self.lock:
            self.room_users = {}
            self.playlist = []
            self._room_playlist = None
            self._room_selection = None
            self._conn_generation += 1
            self.playlist_index = None
            self.current_item = None
            self._advertised_file = None
            self._ready_advertised = False
            self._join_synced = False
            self._mpv_aligned = False
            self._start_at_zero = False
            self._user_picked_item = None
            self._untrusted_blocked = None
        if conn is not None:
            try:
                conn.close()
            except Exception as e:
                logger.debug("teardown close socket: %s", e)
        self._notify_ui("playlist", "room")

    def _connect_and_hello(self):
        """Open TCP session and send Hello. Raises on failure.

        If the username is taken, retry once with a trailing '_' (Syncplay-style).
        Empty room → do not connect.
        """
        room = self.room
        server = self.server
        if not (room or "").strip():
            raise ConnectionError("no room configured")
        candidates = [self.name]
        if not self.name.endswith("_"):
            candidates.append(self.name + "_")
        last_err = None
        for uname in candidates:
            hello = {
                "username": uname,
                "room": {"name": room},
                "version": "1.2.255",
                "realversion": "1.7.4",
                "features": dict(_CLIENT_FEATURES),
            }
            # The server closes the connection after an Error: each attempt needs its own.
            conn = JsonProtocolConnection(server)
            try:
                conn.send({"Hello": hello})
                # Single read for an immediate Error only; None means no reply yet.
                # Do NOT drain the socket here — State/pings must be handled by
                # the receive loop *after* self.connection is set so replies work.
                msg = conn.recv()
            except (OSError, ValueError):
                conn.close()
                raise
            if isinstance(msg, dict) and "Error" in msg:
                last_err = msg.get("Error") or {}
                logger.info("Hello rejected for %r: %s", uname, last_err)
                conn.close()
                continue
            self.name = uname
            first_msg = msg if isinstance(msg, dict) else None
            break
        else:
            raise ConnectionError(f"Hello failed: {last_err}")

        # Publish connection BEFORE any message processing so State replies work.
        with self._conn_lock:
            self.connection = conn
            self._connected = True
        # Read before the check: a switch_room after it either fails the check or
        # bumps the generation, and any later teardown makes first_msg stale too.
        generation = self._conn_generation
        # A switch_room during the Hello found no connection to tear down;
        # one after this check sets room and server first and tears this connection down.
        if (self.room, self.server) != (room, server):
            self._teardown_connection()
            raise ConnectionError(
                f"room or server changed to {self.room!r} on {self.server!r} during the Hello"
            )
        self._notify_ui("playlist", "room")
        if first_msg is not None:
            logger.debug("post-Hello first message keys=%s", list(first_msg.keys()))
            self.message_queue.put((generation, first_msg))
        try:
            conn.send({"List": None})
            logger.debug("sent List request after Hello")
        except OSError as e:
            logger.warning("List request after Hello failed: %s", e)
        self._advertised_file = None
        self._ready_advertised = False
        self._allow_autoplay_ready = False
        self._peer_names_by_base = {}
        self._ps_initialized = False
        self._ps_pos = 0.0
        self._ps_paused = True
        self._ps_mono = time.monotonic()
        self._ps_rate = 1.0
        self._global_pos = 0.0
        self._global_paused = True
        self._global_mono = time.monotonic()
        self._global_initialized = False
        self._ps_duration = None
        self._ps_duration_source = None
        self._ps_size = None
        self._meta_dirty = False
        self._fwd_delay = 0.05
        self._cancel_ready_hold_timer()
        self._ready_hold_until = 0.0
        with self.lock:
            self._last_pause = None
        self._log_line(f"Connected to {self.server} room={room} as {self.name}")
        self._join_synced = False
        self._room_state_seen = False
        self._mpv_aligned = False
        self._room_pos = None
        if self.pretend_playing or getattr(self, "_owns_player", False):
            with self.lock:
                item = self.current_item
            if item and getattr(self, "_owns_player", False):
                # Load first (will seek to room pos once State arrives); advertise after meta.
                self._request_mpv_load()
            elif item:
                self._advertise_file_and_ready(item)

    def _reconnect_delay(self, attempt):
        # Exponential backoff, capped.
        return min(_RECONNECT_MAX_S, _RECONNECT_MIN_S * (2 ** min(attempt, 5)))

    def _receive_loop(self):
        attempt = 0
        while self.running:
            try:
                if not (self.room or "").strip():
                    time.sleep(1.0)
                    continue
                if self.connection is None:
                    self._connect_and_hello()
                    attempt = 0
                conn = self.connection
                if conn is None:
                    # stop()/teardown raced between the check and recv.
                    continue
                # Read before the blocking recv: a teardown during it makes its result stale.
                generation = self._conn_generation
                msg = conn.recv()
                if msg is None:
                    # Timeout with no full line — normal; keep looping so sends stay free.
                    continue
                # Vanilla Syncplay answers State/ping on the protocol thread immediately.
                # Never defer ping replies behind playlist/mpv work on the process queue.
                if isinstance(msg, dict) and "State" in msg:
                    try:
                        state_data = msg["State"]
                        if "ping" in state_data:
                            ps = state_data.get("playstate") or {}
                            logger.log(
                                TRACE,
                                "State/ping in pos=%s paused=%s doSeek=%s setBy=%r",
                                ps.get("position"),
                                ps.get("paused"),
                                ps.get("doSeek"),
                                ps.get("setBy"),
                            )
                            self._handle_ping(state_data)
                    except Exception:
                        logger.exception("State/ping reply failed")
                self.message_queue.put((generation, msg))
            except (
                ConnectionResetError,
                BrokenPipeError,
                ConnectionAbortedError,
                OSError,
                json.JSONDecodeError,
            ) as e:
                if not self.running:
                    # stop() closed the socket under us.
                    break
                logger.warning(
                    "Syncplay connection error: %s — reconnecting (attempt=%s room=%r)",
                    e,
                    attempt,
                    self.room,
                )
                logger.debug(
                    "connection error detail owns_player=%s join_synced=%s room_pos=%s current=%r",
                    getattr(self, "_owns_player", False),
                    getattr(self, "_join_synced", False),
                    self._room_pos,
                    self.current_item,
                    exc_info=True,
                )
                self._teardown_connection()
                delay = self._reconnect_delay(attempt)
                attempt += 1
                logger.info("reconnect in %.1fs (attempt %s)", delay, attempt)
                time.sleep(delay)
            except Exception as e:
                logger.exception("Unexpected Syncplay receive error: %s", e)
                self._teardown_connection()
                if not self.running:
                    break
                delay = self._reconnect_delay(attempt)
                attempt += 1
                time.sleep(delay)

    def _process_loop(self):
        while self.running:
            try:
                generation, msg = self.message_queue.get(timeout=1)
            except queue.Empty:
                continue
            try:
                self._process_message(msg, generation)
            except Exception as e:
                logger.exception("Failed to process Syncplay message: %s", e)

    def _process_message(self, msg, generation: int | None = None):
        """
        Handle one server message. Matches vanilla JSONCommandProtocol.handleMessages:
        every top-level key is handled independently (not elif).

        State/ping is answered in the receive loop; here we only apply side effects.
        ``generation`` is the connection generation the message was received in;
        None means the current one. A teardown can happen between the checks
        below and the room-state writes, so the writes re-check under the lock.
        """
        if not isinstance(msg, dict):
            return
        if self._is_stale(generation):
            logger.debug("dropping message of a torn-down connection keys=%s", list(msg.keys()))
            return
        logger.log(TRACE, "process_message keys=%s", list(msg.keys()))

        # --- Hello ---
        if "Hello" in msg:
            hello = msg.get("Hello") or {}
            logger.info(
                "Server Hello username=%r room=%r motd=%r",
                hello.get("username"),
                (hello.get("room") or {}).get("name") if isinstance(hello.get("room"), dict) else hello.get("room"),
                (hello.get("motd") or "")[:80],
            )
            self._log_line("Successfully connected to server")

        # --- Set ---
        if "Set" in msg:
            set_data = msg["Set"] or {}
            logger.debug("Set keys=%s", list(set_data.keys()) if isinstance(set_data, dict) else set_data)
            with self.lock:
                if self._is_stale(generation):
                    return
                if "playlistChange" in set_data:
                    raw_files = list(set_data["playlistChange"].get("files") or [])
                    files = normalize_playlist(raw_files)
                    self.playlist = files
                    self._log_playlist_change(set_data["playlistChange"].get("user"), files)
                    if files != raw_files:
                        logger.info(
                            "playlistChange: normalized %s to %s entries",
                            len(raw_files),
                            len(files),
                        )
                        # Converge the room to the normalized list (dedupe as in
                        # the GUI's unique pass; without this peers keep the dups).
                        try:
                            self._send({"Set": {"playlistChange": {"files": files}}})
                        except Exception as e:
                            logger.warning("normalized playlist publish failed: %s", e)
                    # Do not invent index 0 / first file before playlistIndex —
                    # that advertised the wrong episode and doSeek'd peers to 0.
                    if self.playlist_index is not None and self.current_item:
                        self._rebind_playlist_index_locked()
                if "playlistIndex" in set_data:
                    idx = set_data["playlistIndex"].get("index")
                    user = set_data["playlistIndex"].get("user")
                    if isinstance(idx, int):
                        self.playlist_index = idx
                        self._last_local_playlist_index_change = time.monotonic()
                        self._eof_handled = False
                        # The server echoes our own switch, possibly before the
                        # loader ran: it must still open at 0:00 and announce doSeek.
                        if user != self.name:
                            self._start_at_zero = False
                            self._user_picked_item = None
                        self._set_current_from_playlist(idx, user)
                        if 0 <= idx < len(self.playlist):
                            self._log_room_selection(self.playlist[idx], user)
                ready = set_data.get("ready")
                if isinstance(ready, dict) and ready.get("username") in self.room_users:
                    # One user per message: {"username", "isReady", "manuallyInitiated"}
                    self.room_users[ready["username"]] = {
                        **self.room_users[ready["username"]],
                        "isReady": ready.get("isReady"),
                    }
                if "user" in set_data:
                    users = set_data["user"]
                    if isinstance(users, dict):
                        users = self._merge_user_updates(users)
                        if self.pretend_playing or getattr(self, "_owns_player", False):
                            self._ingest_peer_files(users)

        # --- List ---
        if "List" in msg:
            room_users = (msg.get("List") or {}).get(self.room) or {}
            if isinstance(room_users, dict):
                with self.lock:
                    if self._is_stale(generation):
                        return
                    prev = set(self.room_users.keys()) if isinstance(self.room_users, dict) else set()
                    self.room_users = dict(room_users)
                    now = set(room_users.keys())
                    for n in sorted(now - prev):
                        if n != self.name:
                            self._log_line(f"{n} is in the room")
                    for n in sorted(prev - now):
                        if n != self.name:
                            self._log_line(f"{n} left")
                    if self.pretend_playing or getattr(self, "_owns_player", False):
                        self._ingest_peer_files(room_users)
                logger.debug("List users=%s", list(room_users.keys()))

        # --- State: ping already answered in receive loop ---
        if "State" in msg:
            pass

        # --- Chat ---
        if "Chat" in msg:
            chat = msg.get("Chat") or {}
            if isinstance(chat, dict):
                who = chat.get("username") or chat.get("user") or "?"
                body = chat.get("message") or chat.get("text") or str(chat)
                self._log_line(f"<{who}> {body}")
            elif isinstance(chat, str):
                self._log_line(chat)

        # --- Error ---
        if "Error" in msg:
            logger.warning("Syncplay server error: %s", msg["Error"])
            self._log_line(f"Server error: {msg['Error']}")

        self.last_update = time.time()
        # Before the mpv load below, which can wait for the file's metadata.
        self._notify_ui("playlist", "room")

        # After handling: load mpv when playlist identity changed
        if getattr(self, "_pending_mpv_load", False):
            self._pending_mpv_load = False
            self._request_mpv_load()

        if self.pretend_playing or getattr(self, "_owns_player", False):
            with self.lock:
                item = self.current_item
                meta_dirty = self._meta_dirty
                if meta_dirty:
                    self._meta_dirty = False
                adv = self._advertised_file
            if item and (meta_dirty or item != adv):
                self._advertise_file_and_ready(item, force=False)

    def _is_stale(self, generation: int | None) -> bool:
        return generation is not None and generation != self._conn_generation

    def _log_room_selection(self, item: str, who: str | None) -> None:
        """Log the room's selection when the selected item, not just its index, changed.

        Must run with self.lock held."""
        base = self._basename(item)
        if base == self._room_selection:
            return
        if self._room_selection is None or not who:
            self._log_line(f"playlist → \"{base}\"")
        else:
            self._log_line(f"{who} changed the playlist selection to \"{base}\"")
        self._room_selection = base

    def _set_current_from_playlist(self, idx: int, user: str | None = None) -> None:
        """Update current_item from playlist index; reset file meta on change.

        ``user`` is who selected the item, as named by the server.
        """
        if not (0 <= idx < len(self.playlist)):
            return
        new_item = self.playlist[idx]
        old_base = self._basename(self.current_item or "")
        new_base = self._basename(new_item or "")
        self.current_item = new_item
        if new_base and new_base != old_base:
            # New episode — drop duration/size learned for the previous file.
            self._clear_local_file_meta()
            self._meta_dirty = True
            self._ps_initialized = False
            self._join_synced = False
            self._mpv_aligned = False
            logger.info(
                "playlist index %s → %r (was %r)",
                idx,
                new_base,
                old_base or None,
            )
            # Separators / non-files: select only — do not load into mpv
            if self._is_separator_line(new_item):
                self._pending_mpv_load = False
            else:
                self._pending_mpv_load = True
                # Manual switch / room selection: rescan if missing, else warm.
                # Off the caller's thread, which holds self.lock: both walk the media directories.
                from konkikai.media.warmup import prepare_playlist_item
                threading.Thread(
                    target=prepare_playlist_item,
                    args=(new_item,),
                    kwargs={"reason": "select"},
                    name="syncplay-warmup",
                    daemon=True,
                ).start()
            # - Local switch (start_at_zero): open at 0:00, announce doSeek.
            # - Peer switch away from our item: open at 0:00 as the peer does,
            #   without doSeek. Until the peer's doSeek or report lands, the
            #   server still reports the previous file's head; adopting it
            #   opened the new file at the old position.
            # - Join: await the next State playhead before loadfile; opening
            #   at 0:00 would report 0:00 and yank the room back.
            with self._load_lock:
                if getattr(self, "_start_at_zero", False) or old_base:
                    self._room_pos = 0.0
                    self._room_pos_mono = time.monotonic()
                    self._hold_room_pos_at_zero = True
                    self._room_paused = True
                    self._room_set_by = self.name if self._start_at_zero else user
                    self._awaiting_room_head = False
                else:
                    self._room_pos = None
                    self._awaiting_room_head = True
                self._room_state_seen = False

    def _log_playlist_change(self, who: str | None, files: list[str]) -> None:
        """Log what an inbound playlist changed against the last one the room confirmed.

        Diffing against ``self.playlist`` would miss our own edits, which update it
        before their echo arrives. Must run with self.lock held.
        """
        if self._room_playlist is None:
            # The join playlist names the room's last state setter, not an editor.
            self._log_line(f"playlist loaded ({len(files)} items)")
        else:
            who = who or "Someone"
            diff = diff_playlists(self._room_playlist, files)
            if len(diff.removed) == 1:
                self._log_line(f"{who} removed {self._playlist_entry_label(diff.removed[0])} from the playlist")
            elif diff.removed:
                self._log_line(f"{who} removed {len(diff.removed)} items from the playlist")
            if len(diff.added) == 1:
                self._log_line(f"{who} added {self._playlist_entry_label(diff.added[0])} to the playlist")
            elif diff.added:
                self._log_line(f"{who} added {len(diff.added)} items to the playlist")
            if len(diff.moved) == 1:
                [move] = diff.moved
                self._log_line(
                    f"{who} moved {self._playlist_entry_label(move.entry)}"
                    f" from position {move.old_index + 1} to {move.new_index + 1}"
                )
            elif diff.moved:
                self._log_line(f"{who} moved {len(diff.moved)} items in the playlist")
        self._room_playlist = list(files)

    def _playlist_entry_label(self, entry: str) -> str:
        if self._is_separator_line(entry):
            return entry.strip()
        return f'"{self._basename(entry)}"'

    def _same_media_path(self, a: str, b: str) -> bool:
        """True when two paths refer to the same local file.

        Prefer full-path equality (after normcase/normpath) so ``Season1/01.mkv``
        and ``Season2/01.mkv`` stay distinct; fall back to basename only when
        one side is a bare playlist name.
        """
        a = (a or "").strip()
        b = (b or "").strip()
        if not a or not b:
            return False
        if a == b:
            return True
        # Bare playlist entry vs absolute/relative path from mpv.
        if "/" not in a.replace(chr(92), "/") and chr(92) not in a:
            return self._basename(a) == self._basename(b)
        if "/" not in b.replace(chr(92), "/") and chr(92) not in b:
            return self._basename(a) == self._basename(b)
        try:
            import os

            return os.path.normcase(os.path.normpath(a)) == os.path.normcase(
                os.path.normpath(b)
            )
        except Exception:
            return self._basename(a) == self._basename(b)

    def _basename(self, path_or_name: str) -> str:
        """Last path segment for comparisons (URLs, user:pass@host/…, local paths)."""
        s = (path_or_name or "").strip()
        if not s:
            return s
        if "://" in s:
            try:
                from urllib.parse import unquote, urlparse

                p = urlparse(s)
                tail = unquote(p.path.rstrip("/").split("/")[-1] or "")
                if not tail:
                    tail = unquote(s.split("?")[0].split("#")[0].rstrip("/").rsplit("/", 1)[-1])
                return tail or s
            except Exception:
                return s.split("?")[0].rsplit("/", 1)[-1]
        s2 = s.replace("\\", "/")
        return s2.rstrip("/").rsplit("/", 1)[-1]

    def _is_network_path(self, path_or_name: str) -> bool:
        s = (path_or_name or "").strip()
        if not s:
            return False
        if "://" in s:
            return True
        # Credentials without scheme are common in Syncplay playlists.
        if "@" in s:
            return True
        return False

    def _syncplay_filename(self, path_or_name: str) -> str:
        """
        Name for Set.file — must match other clients in the room.

        Official Syncplay (client.updateFile): for URLs, file.name is the full path.
        We used to strip to basename only ('file.mkv') while peers sent
        'http://user:pass@host/…/file.mkv' or 'user:pass@host/…/file.mkv'.
        Prefer a peer's exact name when known; otherwise keep network paths intact.
        """
        s = (path_or_name or "").strip()
        if not s:
            return s
        base = self._basename(s)
        peer = self._peer_names_by_base.get(base)
        if peer:
            return peer
        if self._is_network_path(s):
            return s
        return base

    def _remember_peer_filename(self, name: str | None) -> None:
        if not name or not isinstance(name, str):
            return
        n = name.strip()
        if not n:
            return
        base = self._basename(n)
        if base:
            prev = self._peer_names_by_base.get(base)
            self._peer_names_by_base[base] = n
            # Re-advertise when peer's exact name differs from what we would have sent
            # (e.g. we sent basename, peer uses full user:pass@host/… path).
            if (
                self.pretend_playing
                and n != (prev or "")
                and self._basename(self._advertised_file or "") == base
            ):
                self._meta_dirty = True

    # Polite virtual playhead knobs.
    # Official slowdown kicks in at ~1.5s ahead of the lagging peer. We keep a
    # small positive lead so real clients never cross that threshold because of us.
    _LEAD_S = 0.12                 # always report this far ahead of room global
    _BEHIND_SNAP_S = 0.20          # if our virtual clock lags global by this → silent jump
    _AHEAD_CAP_S = 1.0             # if somehow far ahead, ease back toward global+lead
    # Last-resort only — prefer peer / mpv values. 12h+1GB caused wrong "12:00:00 / 953MB".
    _FALLBACK_DURATION = 0.0
    _FALLBACK_SIZE = 0


    def _clear_local_file_meta(self) -> None:
        """Forget duration/size for the previous file so the room UI does not keep them."""
        self._ps_duration = None
        self._ps_duration_source = None
        self._ps_size = None
        self._ps_meta_path = None
        # Our own room_users entry still holds the last advertised file until Set file;
        # strip size/duration so the panel cannot show the previous episode's bytes.
        try:
            entry = self.room_users.get(self.name)
            if isinstance(entry, dict):
                file_ = entry.get("file")
                if isinstance(file_, dict):
                    entry["file"] = {
                        k: v for k, v in file_.items() if k not in ("size", "duration")
                    }
        except Exception:
            pass

    def _try_mpv_file_meta(self, expected_path: str | None = None) -> None:
        """Pull duration + size from local mpv when peers have not reported yet.

        With expected_path, learn nothing until mpv reports that path: right after
        loadfile the cache still holds the previous file's duration and size.
        Meta is always tagged with `_ps_meta_path` so a later advertise cannot
        re-use the previous episode's bytes under a new name.
        """
        client = mpv_client.get_mpv_client()
        mpv_path = client.get("path")
        if expected_path is not None:
            if mpv_path is None:
                return
            if not self._same_media_path(str(mpv_path), expected_path):
                return
        # Drop stale meta that still belongs to a different path.
        if mpv_path and self._ps_meta_path and not self._same_media_path(
            self._ps_meta_path, str(mpv_path)
        ):
            self._ps_duration = None
            self._ps_duration_source = None
            self._ps_size = None
            self._ps_meta_path = None
        try:
            if self._ps_duration is None or self._ps_duration <= 0:
                d = client.get("duration")
                if d is not None:
                    df = float(d)
                    if df > 1:
                        self._ps_duration = df
                        self._ps_duration_source = "mpv"
                        if mpv_path:
                            self._ps_meta_path = str(mpv_path)
                        self._meta_dirty = True
                        logger.debug("file meta: learned duration=%s from mpv", fmt_duration(df))
        except Exception as e:
            logger.debug("file meta: mpv duration unavailable: %s", e)
        try:
            if self._ps_size is None or self._ps_size <= 0:
                s = client.get("file-size")
                if s is not None:
                    si = int(s)
                    if si > 1:
                        self._ps_size = si
                        if mpv_path:
                            self._ps_meta_path = str(mpv_path)
                        self._meta_dirty = True
                        logger.debug("file meta: learned size=%d from mpv", si)
        except Exception as e:
            logger.debug("file meta: mpv file-size unavailable: %s", e)

    def _effective_duration(self) -> float:
        if self._ps_duration is not None and self._ps_duration > 0:
            return float(self._ps_duration)
        self._try_mpv_file_meta()
        if self._ps_duration is not None and self._ps_duration > 0:
            return float(self._ps_duration)
        # Honest lower bound from playhead — never invent a 12h epic.
        return max(float(self._ps_pos) + 60.0, 1.0)

    def _effective_size(self) -> int:
        if self._ps_size is not None and self._ps_size > 0:
            return int(self._ps_size)
        self._try_mpv_file_meta()
        if self._ps_size is not None and self._ps_size > 0:
            return int(self._ps_size)
        return 0

    def _merge_user_updates(self, users: dict) -> dict:
        """Apply Set.user updates to `room_users`; return those for our room.

        Without `isolateRooms` the server broadcasts joins, leaves and file
        changes of every room to every client.
        """
        ours = {}
        for uname, entry in users.items():
            if not isinstance(entry, dict):
                continue
            room = entry.get("room")
            room_name = room.get("name") if isinstance(room, dict) else None
            event = entry.get("event")
            left = isinstance(event, dict) and event.get("left")
            if left or (room_name is not None and room_name != self.room):
                if self.room_users.pop(uname, None) is not None and uname != self.name:
                    self._log_line(f"{uname} left")
                continue
            if uname not in self.room_users and uname != self.name:
                self._log_line(f"{uname} is in the room")
            self.room_users[uname] = {**(self.room_users.get(uname) or {}), **entry}
            ours[uname] = entry
        return ours

    def _ingest_peer_files(self, users: dict) -> None:
        """Remember peers' file names and, without our own mpv, their file metadata.

        With our own mpv, only mpv's duration and size describe our file:
        copying the peers' values hid real differences and made two such
        clients keep copying each other's values.
        """
        if not isinstance(users, dict):
            return
        for uname, entry in users.items():
            if uname == self.name or not isinstance(entry, dict):
                continue
            file_ = entry.get("file")
            if isinstance(file_, dict) and file_.get("name"):
                self._remember_peer_filename(str(file_["name"]))
        if self.pretend_playing:
            self._vote_peer_file_meta()

    def _vote_peer_file_meta(self) -> None:
        """Adopt the duration and size that most room members announce for our file.

        Considers every member, not only those in the last update, and keeps
        the current values while any peer still announces them, so that
        clients doing the same cannot keep copying each other.
        Members playing another file only count when none plays ours.
        """
        want = self._basename(self.current_item or self._advertised_file or "")
        matched, others = [], []
        for uname, entry in self.room_users.items():
            if uname == self.name or not isinstance(entry, dict):
                continue
            file_ = entry.get("file")
            if not isinstance(file_, dict) or not file_:
                continue
            same = bool(want and self._basename(str(file_.get("name") or "")) == want)
            (matched if same else others).append(file_)
        files = matched or others
        duration = _vote_file_meta([_meta_number(f.get("duration"), float) for f in files], self._ps_duration)
        size = _vote_file_meta([_meta_number(f.get("size"), int) for f in files], self._ps_size)
        if duration != self._ps_duration:
            self._ps_duration = duration
            self._ps_duration_source = "peer"
            self._meta_dirty = True
            logger.debug("file meta: learned duration=%s from peers", fmt_duration(duration))
        if size != self._ps_size:
            self._ps_size = size
            self._meta_dirty = True
            logger.debug("file meta: learned size=%d bytes from peers", size)

    def _snap_playhead(self, position: float, paused: bool, rate: float = 1.0) -> None:
        self._ps_pos = max(0.0, float(position))
        self._ps_paused = bool(paused)
        self._ps_mono = time.monotonic()
        self._ps_rate = float(rate)
        self._ps_initialized = True

    def _snap_global(self, position: float, paused: bool) -> None:
        self._global_pos = max(0.0, float(position))
        self._global_paused = bool(paused)
        self._global_mono = time.monotonic()
        self._global_initialized = True

    def _current_global(self) -> tuple[float, bool]:
        pos = self._global_pos
        paused = self._global_paused
        if not paused and self._global_initialized:
            pos = pos + max(0.0, time.monotonic() - self._global_mono)
        return pos, paused

    def _current_playhead(self) -> tuple[float, bool]:
        pos = self._ps_pos
        paused = self._ps_paused
        if not paused:
            elapsed = max(0.0, time.monotonic() - self._ps_mono)
            pos = pos + elapsed * (self._ps_rate if self._ps_rate > 0 else 1.0)
        dur = self._effective_duration()
        if pos > dur - 1.0:
            pos = max(0.0, dur - 1.0)
        return pos, paused

    def _update_fwd_delay(self, server_rtt) -> None:
        """EMA of one-way delay from serverRtt (mirrors Syncplay PingService intent)."""
        try:
            rtt = float(server_rtt)
        except (TypeError, ValueError):
            return
        if rtt < 0 or rtt > 5.0:
            return
        one_way = max(0.0, min(rtt / 2.0, 1.0))
        self._fwd_delay = 0.7 * self._fwd_delay + 0.3 * one_way

    def _adopt_server_playstate(self, playstate: dict, message_age: float = 0.0) -> None:
        """
        Track room global (messageAge-adjusted) and keep our reported playhead
        polite: always ≥ global + lead, silent adjustment jumps, never doSeek.

        Real Syncplay clients slow down when *they* are ahead of a lagging peer by
        ~1.5s. By never reporting behind the room, we are never that lagging peer.
        """
        if not playstate or playstate.get("position") is None:
            return

        srv_pos = float(playstate.get("position") or 0.0)
        srv_paused = playstate.get("paused")
        if srv_paused is None:
            srv_paused = self._global_paused if self._global_initialized else True
        else:
            srv_paused = bool(srv_paused)

        # Official client: position += messageAge when unpaused (updateGlobalState).
        age = max(0.0, float(message_age or 0.0))
        if not srv_paused:
            srv_pos = srv_pos + age

        do_seek = playstate.get("doSeek") is True
        set_by = playstate.get("setBy")
        other_user = isinstance(set_by, str) and set_by not in ("", self.name)

        # Always refresh room global from this State.
        self._snap_global(srv_pos, srv_paused)

        target = srv_pos + (0.0 if srv_paused else self._LEAD_S)

        if not self._ps_initialized or do_seek or other_user:
            self._snap_playhead(target, srv_paused, rate=1.0)
            return

        cur, cur_paused = self._current_playhead()

        if srv_paused != cur_paused:
            # Follow pause/unpause; on unpause sit slightly ahead of global.
            self._snap_playhead(target if not srv_paused else srv_pos, srv_paused, rate=1.0)
            return

        if srv_paused:
            self._snap_playhead(srv_pos, True, rate=1.0)
            return

        # Unpaused: never report behind global. Silent jump if we lagged.
        diff = cur - srv_pos  # >0 we are ahead of aged server pos
        if diff < -self._BEHIND_SNAP_S or cur < target:
            # Behind (or under lead) → jump to target. No doSeek; pure reported adjust.
            self._snap_playhead(target, False, rate=1.0)
        elif diff > self._AHEAD_CAP_S:
            # Way ahead of room — ease back so we don't look like a runaway leader.
            self._snap_playhead(target, False, rate=1.0)
        else:
            # Hold steady at rate 1.0; freeze baseline after sampling in _handle_ping.
            self._ps_pos = cur
            self._ps_paused = False
            self._ps_mono = time.monotonic()
            self._ps_rate = 1.0

    def _advertise_file_and_ready(self, path_or_name: str, force: bool = False) -> None:
        """
        Tell the room we have this file loaded. Does not send State/seek.
        Duration and size prefer values learned from other members.
        """
        if not self.pretend_playing and not getattr(self, "_owns_player", False):
            return
        # Wait for a real playlistIndex (or local explicit switch) so we never
        # announce playlist[0] for a few hundred ms after join.
        if (
            getattr(self, "_owns_player", False)
            and self.playlist_index is None
            and not getattr(self, "_start_at_zero", False)
        ):
            logger.debug("advertise deferred — no playlistIndex yet")
            return
        # Never claim a file we cannot open locally (still "red" / not downloaded)
        if getattr(self, "_owns_player", False) and path_or_name:
            if self._is_separator_line(path_or_name):
                return
            if path_or_name == self._untrusted_blocked:
                return
            if "://" not in path_or_name and not self._resolve_media_path(path_or_name):
                base = self._basename(path_or_name)
                # Called on every ping; the room log line below is written once per file.
                if base == self._missing_advertise_logged:
                    return
                self._missing_advertise_logged = base
                self._log_line(f"Not advertising missing file: \"{base}\"")
                return
            self._missing_advertise_logged = None
        name = self._syncplay_filename(path_or_name)
        if not name:
            return
        if not force and path_or_name == self._advertised_file and self._ready_advertised:
            return
        # Prefer peer/mpv metadata before advertising so the room does not see 12h/1GB.
        # Bind the probe to this file so a slow load cannot leak the previous episode.
        if getattr(self, "_owns_player", False) and path_or_name and "://" not in path_or_name:
            resolved = self._resolve_media_path(path_or_name) or path_or_name
        else:
            resolved = path_or_name
        if self._ps_duration is None or self._ps_duration <= 0 or self._ps_size is None or self._ps_size <= 0:
            self._try_mpv_file_meta(expected_path=resolved)
        # Drop size/duration that still belong to another path even when both are set.
        if self._ps_meta_path and resolved and not (
            self._same_media_path(self._ps_meta_path, str(resolved))
            or self._same_media_path(self._ps_meta_path, path_or_name)
        ):
            self._ps_duration = None
            self._ps_duration_source = None
            self._ps_size = None
            self._ps_meta_path = None
        # When we own mpv, do not spam the room with fallback duration=60 — wait for
        # demuxer meta (async post-load) unless force + we still have nothing.
        if getattr(self, "_owns_player", False):
            if not (self._ps_duration and self._ps_duration > 1):
                logger.debug("advertise deferred — no real duration yet for %r", name)
                return
        duration = int(round(self._effective_duration()))
        duration = max(duration, 1)
        size = int(self._effective_size())
        try:
            self._send(
                {
                    "Set": {
                        "file": {
                            "name": name,
                            "duration": duration,
                            "size": size,
                        }
                    }
                }
            )
            self._advertised_file = path_or_name
            self._meta_dirty = False
            logger.info(
                "advertised file name=%r duration=%s size=%s (dur_src=%s owns=%s)",
                name,
                duration,
                size,
                self._ps_duration_source or "fallback",
                getattr(self, "_owns_player", False),
            )
        except (OSError, ConnectionError) as e:
            logger.warning("failed to Set file: %s", e)
            return
        self._advertise_ready(True)

    def _advertise_ready(self, is_ready: bool = True) -> None:
        if not self.pretend_playing and not getattr(self, "_owns_player", False):
            return
        if (
            getattr(self, "_owns_player", False)
            and is_ready
            and not getattr(self, "_allow_autoplay_ready", False)
        ):
            is_ready = False
        if is_ready and self._ready_hold_active():
            return
        if getattr(self, "_ready_sent_once", False) and bool(is_ready) == bool(self._ready_advertised):
            return
        try:
            self._send(
                {
                    "Set": {
                        "ready": {
                            "isReady": bool(is_ready),
                            "manuallyInitiated": True,
                        }
                    }
                }
            )
            changed = bool(is_ready) != bool(self._ready_advertised) or not getattr(self, "_ready_sent_once", False)
            self._ready_advertised = bool(is_ready)
            self._ready_sent_once = True
            if changed:
                logger.info("ready=%s", is_ready)
        except (OSError, ConnectionError) as e:
            logger.warning("failed to Set ready: %s", e)

    def _ready_hold_active(self) -> bool:
        return self._ready_hold_until > 0.0 and time.monotonic() < self._ready_hold_until

    def _cancel_ready_hold_timer(self) -> None:
        with self._ready_hold_lock:
            t = self._ready_hold_timer
            self._ready_hold_timer = None
        if t is not None:
            try:
                t.cancel()
            except Exception:
                pass

    def _on_ready_hold_expired(self) -> None:
        """Timer callback: clear hold and restore ready if still pretend-playing."""
        with self._ready_hold_lock:
            self._ready_hold_timer = None
            self._ready_hold_until = 0.0
        if not self.pretend_playing or not self.connected:
            return
        logger.info("pretend-playing: ready-hold expired — restoring ready=true")
        try:
            self._advertise_ready(True)
        except Exception as e:
            logger.warning("pretend-playing: failed to restore ready after hold: %s", e)

    def hold_not_ready(self, seconds: float) -> dict:
        """
        Mark the pseudo-client not-ready for `seconds`, then auto-restore ready.

        Intended for display modeset windows: Syncplay autoplay will not unpause
        the room while we are not ready. Calling again extends/resets the hold.
        No-op (with error) when pretend-playing is disabled.
        """
        if not self.pretend_playing:
            return {
                "ok": False,
                "error": "pretend_playing_disabled",
                "pretend_playing": False,
            }
        try:
            secs = float(seconds)
        except (TypeError, ValueError):
            return {"ok": False, "error": "invalid_seconds", "pretend_playing": True}
        # Clamp: modeset is typically a few seconds; keep an upper bound for safety.
        secs = max(0.5, min(secs, 120.0))
        deadline = time.monotonic() + secs
        self._cancel_ready_hold_timer()
        with self._ready_hold_lock:
            self._ready_hold_until = deadline
            timer = threading.Timer(secs, self._on_ready_hold_expired)
            timer.daemon = True
            self._ready_hold_timer = timer
            timer.start()
        self._advertise_ready(False)
        logger.info("pretend-playing: not-ready hold for %.2fs", secs)
        return {
            "ok": True,
            "seconds": secs,
            "pretend_playing": True,
            "ready": False,
            "hold_active": True,
        }

    def ready_hold_status(self) -> dict:
        remaining = max(0.0, self._ready_hold_until - time.monotonic()) if self._ready_hold_until else 0.0
        return {
            "pretend_playing": bool(self.pretend_playing),
            "autoplay": bool(self.pretend_playing),
            "ready": bool(self._ready_advertised),
            "hold_active": self._ready_hold_active(),
            "hold_remaining": round(remaining, 3),
        }

    def get_autoplay(self) -> bool:
        """Public name for the Syncplay autoplay / pretend-playing feature."""
        return bool(self.pretend_playing)

    def set_autoplay(self, enabled: bool) -> dict:
        """
        Enable or disable Syncplay autoplay support (virtual file + ready client).

        Safe to call mid-playback:
          - On: advertise current playlist item + ready (subject to not-ready hold).
          - Off: mark not-ready, stop virtual playhead / file claims; State replies
            fall back to pure echo so we never fight the room.
        """
        want = bool(enabled)
        if want == bool(self.pretend_playing):
            return {
                "ok": True,
                "autoplay": want,
                "changed": False,
                "ready": bool(self._ready_advertised),
                "hold_active": self._ready_hold_active(),
            }

        if want:
            self.pretend_playing = True
            self._notify_ui("playlist", "room")
            self._ps_initialized = False
            self._global_initialized = False
            self._ps_rate = 1.0
            logger.info("autoplay ENABLED — virtual file/ready + polite playhead")
            with self.lock:
                item = self.current_item
            if self.connected:
                try:
                    self._send({"List": None})
                except (OSError, ConnectionError):
                    pass
            if item and self.connected:
                try:
                    self._try_mpv_file_meta()
                    self._advertise_file_and_ready(item, force=True)
                except Exception as e:
                    logger.warning("autoplay enable: advertise failed: %s", e)
            return {
                "ok": True,
                "autoplay": True,
                "changed": True,
                "ready": bool(self._ready_advertised),
                "hold_active": self._ready_hold_active(),
            }

        # Disable: Syncplay has no reliable "unload file while connected" —
        # official clients never send a no-file Set, and servers keep the last
        # file. The only clean unload is leave + rejoin without advertising.
        self._cancel_ready_hold_timer()
        self._ready_hold_until = 0.0
        self.pretend_playing = False
        self._notify_ui("playlist", "room")
        self._ready_advertised = False
        self._advertised_file = None
        self._ps_duration = None
        self._ps_duration_source = None
        self._ps_size = None
        self._meta_dirty = False
        self._ps_initialized = False
        self._global_initialized = False
        self._ps_paused = True
        self._ps_rate = 1.0
        # Drop TCP session; receive loop reconnects with Hello only (no file).
        logger.info(
            "autoplay DISABLED — leaving room to drop virtual file, will rejoin clean"
        )
        try:
            self._teardown_connection()
        except Exception as e:
            logger.warning("autoplay disable: teardown failed: %s", e)
        return {
            "ok": True,
            "autoplay": False,
            "changed": True,
            "ready": False,
            "hold_active": False,
        }


    # Syncplay-style player-relative thresholds (seconds). Local mpv is authority;
    # we only nudge when both sides are playing and drift is meaningful.
    _OWNED_JUMP_S = 6.0          # hard seek if |Δ| exceeds this
    _OWNED_SLOWDOWN_S = 2.5      # we're ahead → slow down (Syncplay-ish)
    _OWNED_SPEEDUP_S = 2.5       # we're behind → speed up
    _OWNED_RATE_SLOW = 0.96
    _OWNED_RATE_FAST = 1.04
    _OWNED_NUDGE_HITS = 2        # consecutive pings before rate change
    _MANUAL_RATE_BACKOFF_S = 120.0  # no rate nudges after the user changes the speed

    def _rate_nudges_paused(self) -> bool:
        return time.monotonic() < self._rate_nudge_paused_until

    def _note_speed_change(self, speed) -> None:
        """Back off from rate nudges when the speed was changed in mpv, not by us."""
        if not isinstance(speed, (int, float)):
            return
        with self._mpv_state_lock:
            # A queued change of an earlier own write no longer matches the cache.
            if speed != mpv_client.get_mpv_client().get("speed"):
                return
            if abs(speed - self._ps_rate) <= 0.001:
                return
            self._ps_rate = float(speed)
            self._owned_nudge_dir = 0
            self._owned_nudge_hits = 0
            self._rate_nudge_paused_until = time.monotonic() + self._MANUAL_RATE_BACKOFF_S
        self._log_and_show(
            f"speed set to {speed:g}x manually,"
            f" pausing speed corrections for {self._MANUAL_RATE_BACKOFF_S:.0f}s"
        )

    def _mpv_set_rate(self, rate: float) -> None:
        with self._mpv_state_lock:
            try:
                from konkikai.mpv import ipc as mpv_ipc
                mpv_ipc.set_rate(rate)
                self._ps_rate = float(rate)
            except Exception as e:
                logger.warning("mpv set rate failed: %s", e)

    def _can_send_modifications(
        self, pos: float | None, paused: bool
    ) -> bool:
        """True only after first room State and mpv has accepted the room head."""
        if not self._room_state_seen:
            return False
        if not self._join_synced:
            return False
        if self._mpv_aligned:
            return True
        room = self._room_pos
        if room is None:
            # Empty/idle room — allow once joined
            self._mpv_aligned = True
            return True
        if pos is None:
            return False
        # Cold-drive seek: wait until mpv is near room (or both paused near target)
        if abs(float(pos) - float(room)) <= 2.0:
            self._mpv_aligned = True
            logger.info(
                "mpv aligned with room head pos=%s room=%s — local edits enabled",
                fmt_duration(float(pos)),
                fmt_duration(float(room)),
            )
            return True
        return False

    def _room_head(self, playstate: dict) -> tuple[bool, float | None]:
        """Room (paused, messageAge-adjusted position) from a server playstate."""
        srv_pos_raw = playstate.get("position")
        try:
            srv_pos = float(srv_pos_raw) if srv_pos_raw is not None else None
        except (TypeError, ValueError):
            srv_pos = None
        srv_paused = playstate.get("paused")
        if srv_paused is None:
            srv_paused = self._global_paused if self._global_initialized else True
        else:
            srv_paused = bool(srv_paused)
        if srv_pos is None:
            return srv_paused, None
        age = max(0.0, float(getattr(self, "_fwd_delay", 0.05) or 0.0))
        return srv_paused, srv_pos + (0.0 if srv_paused else age)

    def _room_head_now(self) -> float | None:
        """The last known room head, advanced by the time since its ping while playing.

        A load or seek can run seconds after the ping, after resolving the media
        path or waiting for _mpv_state_lock: the head as of the ping would put
        mpv behind the room, and the server's minimum rule would drag the room
        back to us with us as its setter.
        """
        pos = self._room_pos
        if pos is None or self._room_paused:
            return pos
        return pos + max(0.0, time.monotonic() - self._room_pos_mono)

    def _is_peer_seek(self, playstate: dict) -> bool:
        set_by = playstate.get("setBy")
        return (
            playstate.get("doSeek") is True
            and isinstance(set_by, str)
            and set_by not in ("", self.name)
        )

    def _ingest_room_playstate(self, playstate: dict) -> None:
        """Record the room head of a ping and request a load that waited for it."""
        srv_paused, aged = self._room_head(playstate)
        # An episode switch opened at 0:00; the server may still report the
        # previous file's position until a doSeek or report lands. Adopting that
        # value seeks the new file to the old head and blocks local seeks
        # (alignment). A peer's seek is a real head for the new file.
        if getattr(self, "_hold_room_pos_at_zero", False) and aged is not None:
            if float(aged) <= 2.0 or self._is_peer_seek(playstate):
                self._hold_room_pos_at_zero = False
            else:
                logger.debug(
                    "hold room pos at 0 — ignoring stale server head %s after file reset",
                    fmt_duration(float(aged)),
                )
                if playstate.get("paused") is not None:
                    self._room_state_seen = True
                with self._load_lock:
                    self._room_paused = bool(srv_paused)
                return
        if aged is not None:
            self._snap_global(aged, srv_paused)
        if aged is not None or playstate.get("paused") is not None:
            self._room_state_seen = True
        with self._load_lock:
            if aged is not None:
                self._room_pos = aged
                self._room_pos_mono = time.monotonic()
                self._room_paused = srv_paused
                set_by = playstate.get("setBy")
                self._room_set_by = set_by if isinstance(set_by, str) and set_by else None
            if not (self._awaiting_room_head and self._room_pos is not None):
                return
            self._awaiting_room_head = False
            want_load = self._pending_mpv_load or (self._owns_player and self.current_item)
            self._pending_mpv_load = False
            if want_load:
                self._load_requested += 1
        if want_load:
            logger.info(
                "room playhead known (pos=%s paused=%s) — requesting deferred mpv load for %r",
                fmt_duration(float(self._room_pos)) if self._room_pos is not None else "-",
                self._room_paused,
                self._basename(self.current_item or ""),
            )
            self._load_wanted.set()

    def _detect_local_intent(
        self, pos: float, paused: bool, *, other_name: str | None, do_seek: bool
    ) -> tuple[bool, bool]:
        """Compare an mpv sample with the last report; return (local_pause, local_seek).

        Opens the matching leases and marks the next State as a state change.
        """
        local_pause = False
        local_seek = False
        if self._last_reported_paused is not None and paused != self._last_reported_paused:
            self._leases.open(PAUSE, paused, reason="local-pause")
            local_pause = True
            self._pending_state_change = True
        if self._last_reported_pos is not None:
            rate = float(getattr(self, "_ps_rate", 1.0) or 1.0)
            expected = self._last_reported_pos
            if not self._last_reported_paused:
                # Pushes and pings arrive at any cadence: extrapolate by the real elapsed time.
                expected += max(0.0, rate) * (time.monotonic() - self._ps_mono)
            if abs(pos - expected) > 1.5 and not (other_name and do_seek):
                self._leases.open(POSITION, pos, reason="local-seek", ttl_s=3.0)
                local_seek = True
                self._pending_state_change = True
        return local_pause, local_seek

    _LOCAL_INTENT_TRIGGERS = frozenset({("property", "pause"), ("event", "playback-restart")})
    _WARMUP_TRIGGERS = frozenset({
        ("property", "pause"), ("property", "speed"), ("property", "duration"),
        ("event", "playback-restart"), ("event", "file-loaded"),
    })

    def _mpv_event_loop(self) -> None:
        while self.running:
            ev = self._mpv_events.get()
            if ev is None:
                continue
            try:
                self._on_mpv_event(ev)
            except Exception as e:
                logger.warning("mpv event %s/%s failed: %s", ev.kind, ev.name, e)

    def _on_mpv_event(self, ev: MpvEvent) -> None:
        """Handle an mpv event on the syncplay-mpv thread, so nothing slow inline."""
        if not self._owns_player:
            return
        key = (ev.kind, ev.name)
        if key in self._LOCAL_INTENT_TRIGGERS:
            self._push_local_change()
        if key == ("property", "speed"):
            self._note_speed_change(ev.value)
        if key in self._WARMUP_TRIGGERS:
            self._arm_warmup_timer()
        elif key == ("property", "eof-reached"):
            if not ev.value:
                with self._mpv_state_lock:
                    self._eof_handled = False
            self._maybe_advance_on_eof()
        elif ev.kind == "disconnected":
            self._cancel_warmup_timer()
            # mpv closed or restarted: whatever it reports next (idle at 0:00, another
            # file) is not a local seek. Rejoin the room head as after a load.
            with self._mpv_state_lock:
                self._join_synced = False
                self._mpv_aligned = False

    def _maybe_advance_on_eof(self) -> None:
        """Start the playlist advance once per EOF, on its own thread.

        Also called after every owned-player ping reply (under _mpv_state_lock),
        so an EOF reached before mpv was aligned with the room advances once it is.
        """
        # The lock makes check-and-set atomic between the ping and mpv event threads.
        with self._mpv_state_lock:
            if not (self._owns_player and self._mpv_aligned) or self._eof_handled:
                return
            if not mpv_client.get_mpv_client().get("eof-reached"):
                return
            self._eof_handled = True
        threading.Thread(
            target=self._advance_after_eof, name="syncplay-eof", daemon=True
        ).start()

    # Floor for re-arming, so a position stuck just outside the window cannot spin the timer.
    _WARMUP_REARM_MIN_S = 0.5

    def _cancel_warmup_timer(self) -> None:
        with self._warmup_lock:
            self._warmup_generation += 1
            timer, self._warmup_timer = self._warmup_timer, None
        if timer is not None:
            timer.cancel()

    def _warmup_delay(self) -> tuple[float, float] | None:
        """(wall-clock seconds until PREPARE_NEXT_S before the end, position), None while paused."""
        client = mpv_client.get_mpv_client()
        paused = client.get("pause")
        duration = client.get("duration")
        if paused is None or paused or not duration:
            return None
        position = client.position()
        if position is None:
            return None
        speed = client.get("speed") or 1.0
        delay = (float(duration) - position - media_warmup.PREPARE_NEXT_S) / max(float(speed), 0.01)
        return delay, position

    def _arm_warmup_timer(self) -> None:
        """Prepare the next playlist item PREPARE_NEXT_S before the current one ends."""
        self._cancel_warmup_timer()
        with self._warmup_lock:
            generation = self._warmup_generation
        timing = self._warmup_delay()
        if timing is None:
            return
        delay, position = timing
        if delay <= 0:
            # maybe_prepare_next may walk the media directories: keep it off the mpv event thread.
            threading.Thread(
                target=self._prepare_next_item,
                kwargs={"position": position},
                name="syncplay-warmup",
                daemon=True,
            ).start()
            return
        self._start_warmup_timer(delay, generation)

    def _start_warmup_timer(self, delay: float, generation: int) -> None:
        with self._warmup_lock:
            # A cancel since `generation` was read (stop(), disconnect, a newer arm) wins.
            if generation != self._warmup_generation:
                return
            timer = threading.Timer(delay, functools.partial(self._on_warmup_timer, generation))
            timer.daemon = True
            self._warmup_timer = timer
            timer.start()

    def _on_warmup_timer(self, generation: int) -> None:
        """Timer thread. The delay was wall-clock time, and playback may lag it
        (cache stall, audio-clock drift), so re-check against the fresh position."""
        timing = self._warmup_delay()
        if timing is None:
            # Paused or mpv gone: the next pause or playback-restart event re-arms.
            return
        delay, position = timing
        if delay > 0:
            self._start_warmup_timer(max(delay, self._WARMUP_REARM_MIN_S), generation)
            return
        self._prepare_next_item(position)

    def _prepare_next_item(self, position: float) -> None:
        """Runs on a Timer or short-lived thread; mpv may be gone by then."""
        try:
            client = mpv_client.get_mpv_client()
            with self.lock:
                playlist = list(self.playlist or [])
                index = self.playlist_index
            media_warmup.maybe_prepare_next(
                playlist=playlist,
                index=index if isinstance(index, int) else None,
                position=position,
                duration=float(client.get("duration") or 0) or None,
                paused=bool(client.get("pause", True)),
            )
        except Exception as e:
            logger.warning("next-item warmup failed: %s", e)

    def _push_local_change(self) -> None:
        """Send a State right after a local pause or seek, as vanilla Syncplay does."""
        if not self.connected:
            return
        client = mpv_client.get_mpv_client()
        with self._mpv_state_lock:
            paused = client.get("pause")
            pos = client.position()
            if paused is None or pos is None:
                return
            paused = bool(paused)
            if not self._can_send_modifications(pos, paused):
                return
            if time.monotonic() < float(self._suppress_local_seek_until or 0):
                return
            local_pause, local_seek = self._detect_local_intent(
                pos, paused, other_name=None, do_seek=False
            )
            if not (local_pause or local_seek):
                return
            out_ps = self._owned_state_out(pos, paused, force_do_seek=local_seek)
            message = self._build_state_message(
                out_ps,
                latency_calculation=None,
                client_rtt=self._last_client_rtt,
                state_data=None,
            )
            conn = self.connection
            if conn is None:
                return
            try:
                conn.send(message)
            except (OSError, ConnectionError) as e:
                logger.warning("Failed to push local State: %s", e)
                self._teardown_connection()
                return
        what = "seek" if local_seek else ("pause" if paused else "unpause")
        logger.debug("local %s pushed pos=%s", what, fmt_duration(pos))
        if local_pause:
            self._record_pause(self.name if paused else None, pos)
        self._log_line(
            f"{self.name} seeked to {fmt_duration(pos)}" if local_seek
            else f"{self.name} paused at {fmt_duration(pos)}" if paused
            else f"{self.name} unpaused"
        )

    def _handle_ping_owned_player(self, playstate: dict, received: float | None = None) -> dict:
        """
        Local mpv is authority. Room updates pass through LocalChangeGate.

        Leases stay open until TTL or forced remote update — not until the next
        local sample matches (that closed seeks in the same tick).

        Caller holds _mpv_state_lock and has run _ingest_room_playstate first.
        """
        self._leases.expire()
        srv_paused, aged = self._room_head(playstate)
        if aged is not None and not srv_paused and received is not None:
            # Echoing the head as of the ping's arrival, after waiting for the lock,
            # would report us behind the room (see _room_head_now).
            aged += max(0.0, time.monotonic() - received)
        # Same guard as _ingest_room_playstate: after a local open-at-zero, do not
        # drift/jump to the previous file's leftover server head.
        if (
            getattr(self, "_hold_room_pos_at_zero", False)
            and aged is not None
            and float(aged) > 2.0
        ):
            aged = 0.0
            srv_paused = True if srv_paused is None else srv_paused

        do_seek = playstate.get("doSeek") is True
        set_by = playstate.get("setBy")
        other_name = (
            set_by
            if isinstance(set_by, str) and set_by not in ("", self.name)
            else None
        )
        who = other_name or "room"

        sampled = self._sample_mpv()
        if sampled is not None:
            pos, paused = sampled
        elif self._ps_initialized:
            pos, paused = self._current_playhead()
        else:
            pos, paused = 0.0, True

        local_seek = False
        local_pause = False
        # Suppress local-intent until room State seen, join seek applied, and
        # mpv has accepted the room head (cold HD seek can take a long time).
        can_send = self._can_send_modifications(pos if sampled is not None else None, paused)
        if can_send and time.monotonic() >= float(
            getattr(self, "_suppress_local_seek_until", 0) or 0
        ):
            local_pause, local_seek = self._detect_local_intent(
                pos, paused, other_name=other_name, do_seek=do_seek
            )

        # Close position lease only when *room* has caught up (inbound), not local echo
        if aged is not None and self._leases.is_open(POSITION):
            self._leases.note_convergence(POSITION, aged, tol=1.5)
        if aged is not None and self._leases.is_open(PAUSE):
            self._leases.note_convergence(PAUSE, srv_paused)

        # Join: stay paused at room position; never advertise 0/playing into the room.
        # Seek is async — never block the State reply on mpv IPC.
        if not self._join_synced:
            if aged is not None:
                self._request_join_seek(reason="state")
                self._last_reported_pos = float(aged)
                self._last_reported_paused = bool(srv_paused)
                self._ps_pos = float(aged)
                self._ps_paused = bool(srv_paused)
                return self._owned_state_out(
                    float(aged), bool(srv_paused), force_do_seek=False
                )
            # No room pos yet — report paused at 0 without unpausing anyone
            return self._owned_state_out(0.0, True, force_do_seek=False)

        # Still waiting for mpv to land on room head — keep echoing room, no local doSeek
        if self._join_synced and not self._mpv_aligned and aged is not None:
            sampled = self._sample_mpv()
            if sampled is not None:
                pos, paused = sampled
                if abs(pos - float(aged)) <= 2.0:
                    self._mpv_aligned = True
                    logger.info("mpv aligned with room head pos=%s", fmt_duration(pos))
                else:
                    # Re-assert seek occasionally while waiting (async)
                    if int(time.monotonic()) % 3 == 0:
                        self._request_join_seek(reason="realign", force=True)
                    return self._owned_state_out(
                        float(aged), bool(srv_paused), force_do_seek=False
                    )
            else:
                return self._owned_state_out(
                    float(aged), bool(srv_paused), force_do_seek=False
                )

        # Remote pause/unpause: peer setBy or server-forced IoTF.
        # The baseline is set before the write and not from a resample: the
        # cached pause lags behind the write, and its property-change arrives
        # later still, so neither may read as a local pause.
        # Keep IPC short — this runs on the State/ping path.
        pause_forced = bool(getattr(self, "_iotf_forced", False))
        if (
            (other_name or pause_forced)
            and srv_paused != paused
            and self._leases.should_apply_inbound(PAUSE, forced=pause_forced)
        ):
            from konkikai.mpv import ipc as mpv_ipc
            self._last_reported_paused = self._ps_paused = bool(srv_paused)
            try:
                mpv_ipc.set_pause(bool(srv_paused), timeout=0.4)
            except Exception as e:
                # mpv kept its state; report that instead of the room's
                self._last_reported_paused = self._ps_paused = paused
                logger.warning("apply room pause failed: %s", e)
            else:
                paused = bool(srv_paused)
                sampled2 = self._sample_mpv()
                if sampled2 is not None:
                    pos = sampled2[0]
                logger.debug("room pause=%s from %s", paused, who)
                self._record_pause(who if paused else None, pos)
                message = f"{who} paused at {fmt_duration(pos)}" if paused else f"{who} unpaused"
                self._log_and_show(message)

        # Apply inbound room → mpv only through the gate.
        # Seek is fire-and-forget on this path so a slow demuxer cannot delay State.
        if (
            other_name
            and do_seek
            and aged is not None
            and self._leases.should_apply_inbound(POSITION, forced=True)
        ):
            self._log_and_show(
                f"{who} jumped from {fmt_duration(pos)} to {fmt_duration(aged)}"
                f" ({aged - pos:+.1f}s)"
            )
            pos = self._seek_mpv_to_room(aged, pos, what="remote seek apply")
            self._mpv_set_rate(1.0)
            self._leases.close(POSITION, why="applied-remote-seek")
        elif (
            other_name
            and not paused
            and not srv_paused
            and aged is not None
            and self._leases.should_apply_inbound(POSITION, forced=False)
        ):
            diff = pos - aged
            logger.log(
                TRACE,
                "owned drift local=%s room=%s Δ=%+.3f setBy=%r",
                fmt_duration(pos),
                fmt_duration(aged),
                diff,
                set_by,
            )
            if abs(diff) >= self._OWNED_JUMP_S:
                self._log_and_show(
                    f"jump due to time difference with {who}"
                    f" ({-diff:+.1f}s → {fmt_duration(aged)})"
                )
                pos = self._seek_mpv_to_room(aged, pos, what="drift jump")
                if not self._rate_nudges_paused():
                    self._mpv_set_rate(1.0)
            elif self._rate_nudges_paused():
                pass  # the user set the speed: only jump when drift grows too large
            elif diff >= self._OWNED_SLOWDOWN_S:
                if self._owned_nudge_dir != 1:
                    self._owned_nudge_dir = 1
                    self._owned_nudge_hits = 1
                else:
                    self._owned_nudge_hits += 1
                if self._owned_nudge_hits >= self._OWNED_NUDGE_HITS:
                    if abs(getattr(self, "_ps_rate", 1.0) - self._OWNED_RATE_SLOW) > 0.001:
                        self._log_and_show(
                            f"slowing down due to time difference with {who}"
                            f" ({diff:.1f}s ahead)"
                        )
                    self._mpv_set_rate(self._OWNED_RATE_SLOW)
            elif diff <= -self._OWNED_SPEEDUP_S:
                if self._owned_nudge_dir != -1:
                    self._owned_nudge_dir = -1
                    self._owned_nudge_hits = 1
                else:
                    self._owned_nudge_hits += 1
                if self._owned_nudge_hits >= self._OWNED_NUDGE_HITS:
                    if abs(getattr(self, "_ps_rate", 1.0) - self._OWNED_RATE_FAST) > 0.001:
                        self._log_and_show(
                            f"speeding up due to time difference with {who}"
                            f" ({-diff:.1f}s behind)"
                        )
                    self._mpv_set_rate(self._OWNED_RATE_FAST)
            else:
                self._owned_nudge_dir = 0
                self._owned_nudge_hits = 0
                if abs(getattr(self, "_ps_rate", 1.0) - 1.0) > 0.001:
                    self._mpv_set_rate(1.0)
        else:
            if not self._leases.is_open(POSITION) and not self._rate_nudges_paused():
                self._owned_nudge_dir = 0
                self._owned_nudge_hits = 0
                if abs(getattr(self, "_ps_rate", 1.0) - 1.0) > 0.001:
                    self._mpv_set_rate(1.0)

        if not paused and not getattr(self, "_allow_autoplay_ready", False):
            room_playing = self._room_pos is not None and not bool(self._room_paused)
            if not paused or room_playing:
                self._allow_autoplay_ready = True
                logger.info("autoplay ready armed")
                try:
                    self._advertise_ready(True)
                except Exception:
                    pass

        self._maybe_advance_on_eof()
        return self._owned_state_out(
            pos,
            paused,
            force_do_seek=local_seek,
        )

    def _log_and_show(self, text: str) -> None:
        self._log_line(text)
        self._show_osd(text)

    def _show_osd(self, text: str) -> None:
        try:
            mpv_ipc.show_text(text)
        except Exception as e:
            logger.debug("OSD message %r failed: %s", text, e)

    def _seek_mpv_to_room(self, target: float, pos: float, *, what: str) -> float:
        """Seek mpv to the room head; return the position to report.

        The baseline is set before the write and the target is reported instead
        of a resample, which may still show the position before the seek.
        Bounded timeout: this is invoked from the State/ping path.
        """
        from konkikai.mpv import ipc as mpv_ipc
        with self._mpv_state_lock:
            self._last_reported_pos = float(target)
            self._ps_mono = time.monotonic()
            try:
                mpv_ipc.seek_absolute(target, timeout=0.5)
            except Exception as e:
                logger.warning("%s failed: %s", what, e)
                self._last_reported_pos = pos
                return pos
            return float(target)

    def _owned_state_out(
        self,
        pos: float,
        paused: bool,
        *,
        force_do_seek: bool = False,
    ) -> dict:
        self._ps_pos = pos
        self._ps_paused = paused
        self._ps_mono = time.monotonic()
        self._ps_initialized = True
        do_seek = bool(force_do_seek)
        # Never publish seeks until mpv has accepted the room head (join / load)
        if not getattr(self, "_mpv_aligned", False):
            do_seek = False
            self._pending_state_change = False
        if getattr(self, "_awaiting_room_head", False):
            # Still joining / switching to room file — never publish a seek
            do_seek = False
            self._pending_state_change = False
        if time.monotonic() < float(getattr(self, "_suppress_local_seek_until", 0) or 0):
            do_seek = False
        if self._pending_state_change or do_seek:
            if do_seek or self._leases.is_open(POSITION):
                do_seek = True
            self.client_ignoring_on_the_fly += 1
            self._pending_state_change = False
            logger.debug(
                "state change out doSeek=%s clientIotF=%s leases=%s",
                do_seek,
                self.client_ignoring_on_the_fly,
                self._leases.snapshot(),
            )
        self._last_reported_pos = pos
        self._last_reported_paused = paused
        return {"position": pos, "paused": paused, "doSeek": do_seek}

    def _handle_ping(self, state_data):
        """
        Answer server State/ping promptly — delayed replies get us disconnected.

        With pretend_playing off: pure echo of server playstate (legacy behaviour).
        With pretend_playing on: polite virtual playhead — always ≥ room global,
        silent adjustment jumps, never doSeek true (we never lead seeks).
        """
        received = time.monotonic()
        server_ping = state_data.get("ping") or {}
        playstate = state_data.get("playstate") or {}

        # clientRtt / forward-delay estimate (needed before adopt so messageAge is right).
        server_rtt = server_ping.get("serverRtt")
        try:
            client_rtt = float(server_rtt) if server_rtt is not None else 0.05
        except (TypeError, ValueError):
            client_rtt = 0.05
        client_rtt = max(0.0, min(client_rtt, 2.0))
        if self.pretend_playing or getattr(self, "_owns_player", False):
            self._update_fwd_delay(server_rtt)
        if getattr(self, "_owns_player", False):
            self._ingest_room_playstate(playstate)

        # Build under the state lock; send outside so concurrent loadfile/seek
        # cannot delay the TCP write (late State replies get us kicked).
        with self._mpv_state_lock:
            self._last_client_rtt = client_rtt
            # Parse ignoringOnTheFly before applying room→player
            self._parse_ignoring_on_the_fly(state_data)

            if getattr(self, "_owns_player", False):
                # Real player: report mpv truth; only follow explicit remote seeks /
                # pause changes from other users. Never use polite-lead virtual playhead
                # (that caused 1s stutter and play→pause-at-0 loops).
                out_ps = self._handle_ping_owned_player(playstate, received=received)
            elif self.pretend_playing:
                # messageAge ≈ one-way delay; official clients add this to unpaused pos.
                self._adopt_server_playstate(playstate, message_age=self._fwd_delay)
                pos, paused = self._current_playhead()
                # Floor against live global again so a race can't report behind.
                gpos, gpaused = self._current_global()
                if not paused and not gpaused:
                    floor = gpos + self._LEAD_S
                    if pos < floor:
                        pos = floor
                # Freeze integration baseline after sampling.
                self._ps_pos = pos
                self._ps_paused = paused
                self._ps_mono = time.monotonic()
                out_ps = {
                    "position": pos,
                    "paused": paused,
                    "doSeek": False,
                }
            else:
                out_ps = {
                    "position": playstate.get("position", 0),
                    "paused": playstate.get("paused", True),
                }
                if "doSeek" in playstate:
                    out_ps["doSeek"] = False

            ping_response = self._build_state_message(
                out_ps,
                latency_calculation=server_ping.get("latencyCalculation"),
                client_rtt=client_rtt,
                state_data=state_data,
            )

        conn = self.connection
        if conn is None:
            logger.debug("State reply skipped — no connection")
            return
        try:
            reply_took = time.monotonic() - received
            logger.log(
                TRACE,
                "State reply pos=%s paused=%s doSeek=%s took=%.3fs",
                fmt_duration(float(out_ps.get("position") or 0)),
                out_ps.get("paused"),
                out_ps.get("doSeek"),
                reply_took,
            )
            if reply_took > 0.4:
                logger.debug(
                    "State reply slow took=%.3fs join_synced=%s mpv_aligned=%s",
                    reply_took,
                    self._join_synced,
                    self._mpv_aligned,
                )
            conn.send(ping_response)
        except (OSError, ConnectionError) as e:
            logger.warning("Failed to send State reply: %s", e)
            logger.debug("State send failure", exc_info=True)
            self._teardown_connection()
            return
        self._record_sync_status(playstate, out_ps, client_rtt)

    def _record_sync_status(self, playstate: dict, out_ps: dict, client_rtt: float) -> None:
        """Keep the room playhead and our reply of the latest ping for the frontend."""
        try:
            room_pos = float(playstate.get("position") or 0)
            our_pos = float(out_ps.get("position") or 0)
        except (TypeError, ValueError):
            return
        set_by = playstate.get("setBy")
        self._sync_status = {
            "room_position": room_pos,
            "room_paused": bool(playstate.get("paused", True)),
            "set_by": set_by if isinstance(set_by, str) and set_by else None,
            "position": our_pos,
            "paused": bool(out_ps.get("paused", True)),
            "rtt": client_rtt,
            "mono": time.monotonic(),
        }
        self._notify_ui("sync")

    def get_sync_status(self) -> dict | None:
        """Latest ping exchange with its age in seconds, or None before the first ping."""
        status = self._sync_status
        if status is None:
            return None
        out = {k: v for k, v in status.items() if k != "mono"}
        out["age_s"] = max(0.0, time.monotonic() - status["mono"])
        return out

    def _parse_ignoring_on_the_fly(self, state_data: dict) -> None:
        """Apply the server's ignoringOnTheFly (vanilla protocols.py handleState)."""
        self._iotf_forced = False
        ignore = state_data.get("ignoringOnTheFly") or {}
        if "server" in ignore:
            self.server_ignoring_on_the_fly = ignore["server"]
            self.client_ignoring_on_the_fly = 0
            self._iotf_forced = True
        elif "client" in ignore:
            if ignore.get("client") == self.client_ignoring_on_the_fly:
                self.client_ignoring_on_the_fly = 0

    def _build_state_message(
        self,
        out_ps: dict,
        *,
        latency_calculation: float | None,
        client_rtt: float,
        state_data: dict | None,
    ) -> dict:
        """State message for a ping reply (state_data given) or a push (None).

        Like vanilla sendState, it bounces a pending server ignoringOnTheFly
        once and repeats the client one until the server acknowledges it.
        """
        ping = {"clientLatencyCalculation": time.time(), "clientRtt": client_rtt}
        if latency_calculation is not None:
            ping["latencyCalculation"] = latency_calculation
        state = {"playstate": out_ps, "ping": ping}
        if state_data is not None:
            # Parsed a second time after building the playstate, as the reply
            # always did: a server reset also drops a change counted meanwhile.
            self._parse_ignoring_on_the_fly(state_data)
        iotf = {}
        if self.server_ignoring_on_the_fly:
            iotf["server"] = self.server_ignoring_on_the_fly
            self.server_ignoring_on_the_fly = 0
        if self.client_ignoring_on_the_fly:
            iotf["client"] = self.client_ignoring_on_the_fly
        if iotf:
            state["ignoringOnTheFly"] = iotf
        return {"State": state}

    def _log_line(self, msg: str) -> None:
        import time as _time
        ts = _time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        with self.lock:
            self._log_lines.append(line)
            if len(self._log_lines) > self._log_max:
                self._log_lines = self._log_lines[-self._log_max :]
        self._notify_ui("room")
        logger.info("%s", msg)

    def _notify_ui(self, *topics: str) -> None:
        """Mark event stream topics dirty; safe under any lock, never runs a producer."""
        from konkikai.web import events
        events.get_hub().notify(*topics)

    def add_log_line(self, msg: str) -> None:
        """Append an entry from outside the Syncplay protocol to the room log."""
        self._log_line(msg)

    def _record_pause(self, by: str | None, position: float) -> None:
        """Remember who paused playback, for the room users panel; ``by=None`` on unpause.

        Called before the matching log line, whose ``room`` notification
        carries the change to the UI.
        """
        with self.lock:
            self._last_pause = (
                {"by": by, "position": position, "at": time.time()} if by is not None else None
            )

    def get_last_pause(self) -> dict | None:
        """``{by, position, at}`` of the pause in effect in this room, ``at`` in epoch seconds."""
        with self.lock:
            return dict(self._last_pause) if self._last_pause else None

    def get_log(self, limit: int = 100) -> list[str]:
        with self.lock:
            n = max(1, min(int(limit), self._log_max))
            return list(self._log_lines[-n:])

    def _room_user_file(self, entry: dict) -> tuple[str | None, object, float | None]:
        """Basename, raw (possibly hashed) size and length in seconds of a room user's file."""
        raw_file = entry.get("file")
        duration = None
        if isinstance(raw_file, dict):
            name = raw_file.get("name") or raw_file.get("path")
            size = raw_file.get("size")
            # json accepts Infinity, which would break round() and serialize as invalid JSON
            duration = _meta_number(raw_file.get("duration"), float)
            if duration is not None and not math.isfinite(duration):
                duration = None
        else:
            name, size = raw_file, None
        if not isinstance(name, str) or not name:
            return None, None, None
        return self._basename(name), size, duration

    def get_room_users(self) -> list[dict]:
        """Snapshot of users in the room for the local UI.

        ``file_matches`` compares a user's file with the current playlist item.
        ``size_matches`` compares the size with that of our own file
        when both have the same name, as the Syncplay GUI does,
        and ``duration_matches`` does the same for the length in seconds.
        All three are None when there is nothing to compare.
        """
        with self.lock:
            users = {
                name: entry if isinstance(entry, dict) else {}
                for name, entry in self.room_users.items()
            }
            current = self._basename(self.current_item or "")
        files = {name: self._room_user_file(entry) for name, entry in users.items()}
        own_name, own_size, own_duration = files.get(self.name, (None, None, None))
        out = []
        for name, entry in users.items():
            file_name, size, duration = files[name]
            file_matches = same_filename(file_name, current) if file_name and current else None
            size_matches = (
                same_filesize(size, own_size)
                if name != self.name and file_name and own_name and same_filename(file_name, own_name)
                else None
            )
            duration_matches = (
                same_duration(duration, own_duration)
                if name != self.name and file_name and own_name and same_filename(file_name, own_name)
                else None
            )
            pos = entry.get("position")
            try:
                pos_f = float(pos) if pos is not None else None
            except (TypeError, ValueError):
                pos_f = None
            out.append(
                {
                    "name": name,
                    "file": file_name,
                    # Hashed sizes are strings and cannot be displayed.
                    "file_size": size if isinstance(size, int) and size > 0 else None,
                    "file_duration": duration,
                    "file_matches": file_matches,
                    "size_matches": size_matches,
                    "duration_matches": duration_matches,
                    "position": pos_f,
                    "paused": entry.get("paused"),
                    "ready": entry.get("isReady"),
                    "is_self": name == self.name,
                }
            )
        out.sort(key=lambda u: (not u.get("is_self"), (u.get("name") or "").lower()))
        return out

    def _request_join_seek(self, *, reason: str = "state", force: bool = False) -> None:
        """Schedule a room-head seek off the State/ping path.

        mpv IPC (UNC load, cold seek) can take seconds. Doing it under the ping
        reply stalls State and the server aborts the TCP session (WinError 10053).
        """
        if not getattr(self, "_owns_player", False):
            return
        if self._join_synced and not force and reason != "realign":
            return
        try:
            from konkikai.mpv import ipc as mpv_ipc

            if mpv_ipc.load_in_flight():
                return
        except Exception:
            pass
        with self._seek_lock:
            if self._seek_in_flight:
                return
            self._seek_in_flight = True

        def _run() -> None:
            try:
                ok = self._maybe_seek_to_room(reason=reason, force=force)
                logger.debug(
                    "async room seek done ok=%s reason=%s join_synced=%s",
                    ok,
                    reason,
                    self._join_synced,
                )
            except Exception:
                logger.exception("async room seek failed reason=%s", reason)
            finally:
                with self._seek_lock:
                    self._seek_in_flight = False

        threading.Thread(target=_run, name="mpv-room-seek", daemon=True).start()

    def _maybe_seek_to_room(self, *, reason: str = "", force: bool = False) -> bool:
        """Seek managed mpv to last known room position. True only if mpv is near target.

        Must not be called from the State/ping reply path — use
        ``_request_join_seek`` instead so IPC latency cannot delay pings.
        """
        if not getattr(self, "_owns_player", False):
            return False
        if self._join_synced and not force and reason != "realign":
            return False
        pos = self._room_head_now()
        if pos is None:
            return False
        return self._seek_to_room_locked(float(pos), reason=reason)

    def _seek_to_room_locked(self, target: float, *, reason: str) -> bool:
        """Seek mpv to *target*. IPC runs outside the state lock; bookkeeping under it."""
        try:
            from konkikai.mpv import ipc as mpv_ipc

            # IPC — never under _mpv_state_lock
            st = mpv_ipc.get_playback_state(fresh=False, timeout=0.5)
            if not st.get("available"):
                return False
            path = st.get("path") or st.get("media_title")
            if not path and not st.get("duration"):
                return False
            before = float(st.get("position") or 0.0)
            with self._mpv_state_lock:
                paused = bool(self._room_paused)
                self._last_reported_pos = target
                self._last_reported_paused = paused
                self._ps_pos = target
                self._ps_mono = time.monotonic()
                self._suppress_local_seek_until = max(
                    self._suppress_local_seek_until, time.monotonic() + 2.0
                )

            mpv_ipc.set_pause(True, timeout=2.0)
            # A target of 0:00 needs a seek too: loadfile start= may have opened
            # the file at a stale head of the previous episode.
            if abs(before - target) > 0.5:
                mpv_ipc.seek_absolute(target, timeout=10.0)
            mpv_ipc.set_pause(paused, timeout=2.0)

            st2 = mpv_ipc.get_playback_state(fresh=False, timeout=1.0)
            cur = float(st2.get("position") or 0.0)
            ok = abs(cur - target) <= 3.0
            if ok:
                with self._mpv_state_lock:
                    self._join_synced = True
                    if abs(cur - target) <= 2.0:
                        self._mpv_aligned = True
                    self._ps_paused = paused
                    self._ps_initialized = True
                    set_by_name = self._room_set_by
                set_by = f" set by {set_by_name}" if set_by_name else ""
                msg = (
                    f"Seeking to room position {fmt_duration(target)}{set_by} "
                    f"(mpv={fmt_duration(cur)} {'paused' if paused else 'playing'})"
                    + (f" [{reason}]" if reason else "")
                )
                self._log_line(msg)
                return True
            logger.debug(
                "seek-to-room pending target=%s mpv=%s [%s]",
                fmt_duration(target),
                fmt_duration(cur),
                reason or "-",
            )
            return False
        except Exception as e:
            logger.warning("seek-to-room failed: %s", e)
            return False

    def _mpv_load_current(self) -> None:
        """Load current playlist item into mpv; runs on the loader thread only.

        Waiting for demuxer meta on the process thread delayed State replies and
        got us kicked by the server. loadfile is quick; meta + re-advertise runs
        on a daemon thread.
        """
        if not getattr(self, "_owns_player", False):
            return
        with self._load_lock:
            if self._load_served == self._load_requested:
                return
            self._load_served = self._load_requested
            item = self.current_item
            if not item:
                return
            if self._is_separator_line(item):
                logger.debug("mpv load skipped — separator item")
                return
            # Join: do not loadfile at 0 before we know room head.
            # The room head arriving requests the load again.
            if self._awaiting_room_head and not self._start_at_zero and self._room_pos is None:
                logger.info(
                    "mpv load deferred — waiting for room playhead before opening %r",
                    self._basename(item),
                )
                return
            # A local switch opens at 0:00 instead; no later room head may load it again.
            self._awaiting_room_head = False
            picked = item == self._user_picked_item
        if not picked and self._is_untrusted_url(item):
            self._refuse_untrusted_url(item)
            return
        self._untrusted_blocked = None
        path = self._resolve_media_path(item)
        if not path:
            logger.warning("mpv load: could not resolve path for %r", item)
            try:
                from konkikai.media.warmup import prepare_playlist_item
                prepare_playlist_item(item, reason="load-miss")
            except Exception:
                pass
            return
        try:
            from konkikai.mpv import ipc as mpv_ipc
            # Drop stale meta so we never advertise the previous episode's length/size.
            self._clear_local_file_meta()
            self._advertised_file = None
            self._ready_advertised = False
            start_zero = bool(getattr(self, "_start_at_zero", False))
            # Bookkeeping under the lock only — never hold it across loadfile IPC.
            # A 45s UNC open under _mpv_state_lock starved State replies and the
            # server kicked us (WinError 10053 / join-then-leave).
            with self._mpv_state_lock:
                start = 0.0 if start_zero else self._room_head_now()
                self._join_synced = False
                self._mpv_aligned = False
                self._load_generation = int(getattr(self, "_load_generation", 0)) + 1
                # Suppress false "local seek to 0" while demuxer opens
                self._suppress_local_seek_until = time.monotonic() + 3.0
                if start_zero:
                    self._last_reported_pos = 0.0
                    self._last_reported_paused = True
                    self._ps_mono = time.monotonic()

            # Opens paused at the room head. Runs on the loader thread with no
            # state lock held so Syncplay State/ping replies stay responsive.
            logger.info(
                "mpv loadfile starting path=%s start=%s",
                path,
                fmt_duration(start) if start is not None else "-",
            )
            mpv_ipc.load_file(path, replace=True, start=start, pause=True)
            logger.info(
                "mpv loadfile %s start=%s pause=True start_at_zero=%s",
                path,
                fmt_duration(start) if start is not None else "-",
                start_zero,
            )
            logger.debug("mpv loadfile issued path=%s item=%r", path, item)

            if start_zero:
                with self._mpv_state_lock:
                    self._room_pos = 0.0
                    self._room_pos_mono = time.monotonic()
                    self._room_paused = True
                    self._room_set_by = self.name
                    self._hold_room_pos_at_zero = True
                    self._join_synced = True
                    self._mpv_aligned = True
                    self._pending_state_change = True  # announce doSeek 0 to room
                    self._start_at_zero = False
                    self._ps_pos = 0.0
                    self._ps_paused = True
                    self._ps_initialized = True
                    # Position lease so passive drift cannot yank before doSeek lands
                    try:
                        self._leases.open(POSITION, 0.0, reason="file-start-zero", ttl_s=5.0)
                    except Exception:
                        pass
        except Exception as e:
            logger.warning("mpv loadfile failed: %s (path=%r)", e, path)
            return

        def _finish_meta() -> None:
            try:
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    self._try_mpv_file_meta(expected_path=path)
                    if (
                        self._ps_duration
                        and self._ps_duration > 1
                        and self._ps_size
                        and self._ps_size > 1
                    ):
                        break
                    time.sleep(0.1)
                # Only advertise if still on the same item
                with self.lock:
                    still = self.current_item
                if still and self._basename(still) == self._basename(item):
                    self._advertise_file_and_ready(item, force=True)
                    logger.debug(
                        "post-load advertise duration=%s size=%s src=%s",
                        self._ps_duration,
                        self._ps_size,
                        self._ps_duration_source,
                    )
            except Exception as e:
                logger.warning("post-load meta/advertise failed: %s", e)

        threading.Thread(
            target=_finish_meta, name="mpv-load-meta", daemon=True
        ).start()

    @staticmethod
    def _is_untrusted_url(item: str, trust: dict | None = None) -> bool:
        """Whether `item` is a URL this client must not open unless a user picks it."""
        if not trusted_domains.is_url(item):
            return False
        return not trusted_domains.is_trusted(item, **(trust or read_trusted_domains()))

    def _refuse_untrusted_url(self, item: str) -> None:
        if item == self._untrusted_blocked:
            return
        self._untrusted_blocked = item
        domain = trusted_domains.domain_of(item) or item
        logger.info("mpv load refused — untrusted domain %s for %r", domain, item)
        self._log_line(
            f"Not opening {self._playlist_entry_label(item)}: {domain} is not a trusted domain."
            " Pick it in the playlist to open it anyway, or trust the domain in the settings."
        )

    def retry_untrusted_load(self) -> None:
        """Open the URL refused for its domain if the trusted domains now cover it."""
        with self.lock:
            item = self._untrusted_blocked
            if not item or item != self.current_item:
                return
        if self._is_untrusted_url(item):
            return
        self._untrusted_blocked = None
        self._request_mpv_load()

    def _resolve_media_path(self, name_or_path: str) -> str | None:
        """Return a filesystem path or URL suitable for mpv loadfile.

        Uses the same media-directory walk as availability checks.
        """
        s = (name_or_path or "").strip()
        if not s:
            return None
        if self._is_network_path(s):
            return s
        # Absolute local path (POSIX /, Windows drive letter or UNC \\server\share).
        if os.path.isabs(s) and os.path.isfile(s):
            return s
        try:
            from konkikai.media.browser import find_basename_path, mark_basename_present
            hit = find_basename_path(self._basename(s))
            if hit:
                mark_basename_present(self._basename(s))
                return hit
        except Exception as e:
            logger.warning("media resolve failed: %s", e)
        return s if os.path.isfile(s) else None


    def _sample_mpv(self) -> tuple[float, bool] | None:
        """Return (position, paused) from managed mpv, or None if unavailable.

        Uses the observe cache + a short time-pos timeout so the Syncplay
        State/ping path never waits on a slow demuxer or UNC open. While a
        loadfile is in flight, skip live IPC entirely and return None so the
        ping path echoes the room head without touching the pipe.
        """
        if not getattr(self, "_owns_player", False):
            return None
        try:
            from konkikai.mpv import ipc as mpv_ipc

            if mpv_ipc.load_in_flight():
                return None
            t0 = time.monotonic()
            st = mpv_ipc.get_playback_state(fresh=False, timeout=0.25)
            took = time.monotonic() - t0
            if took > 0.2:
                logger.debug(
                    "mpv sample slow took=%.3fs available=%s path=%r",
                    took,
                    st.get("available"),
                    st.get("path"),
                )
            # Without a file, mpv has no time-pos, which get_playback_state reports as 0.0.
            if not st.get("available") or not st.get("path"):
                return None
            pos = float(st.get("position") or 0.0)
            paused = bool(st.get("paused", True))
            return pos, paused
        except Exception as e:
            logger.debug("mpv sample failed: %s", e, exc_info=True)
            return None

    def switch_room(self, room: str | None, server: str | None = None) -> dict:
        """
        Change room (and the `host:port` server when given) and reconnect.
        Empty/None room → disconnect and stay offline (no room).
        """
        room = (room or "").strip()
        with self.lock:
            old = self.room
            self.room = room
            old_server = self.server
            if server:
                self.server = server
            new_server = self.server
        if new_server != old_server:
            self._log_line(f"Switching server {old_server!r} → {new_server!r}")
        self._notify_ui("playlist", "room")
        if not room:
            logger.info("room cleared — disconnecting Syncplay")
            self.running = False
            try:
                self._teardown_connection()
            except Exception:
                pass
            self._connected = False
            self._log_line("Disconnected (no room)")
            return {"ok": True, "room": "", "connected": False, "previous": old,
                    "server": new_server}
        self._log_line(f"Switching room {old!r} → {room!r}")
        try:
            self._teardown_connection()
        except Exception as e:
            logger.warning("switch_room teardown: %s", e)
        self.start()
        return {"ok": True, "room": room, "connected": True, "previous": old,
                "server": new_server}

    def get_playlist(self):
        with self.lock:
            return list(self.playlist)

    def get_current_item(self):
        with self.lock:
            return self.current_item

    def get_playhead(self) -> tuple[float, bool]:
        """Return (position_seconds, paused) for the pretend/host playhead."""
        with self.lock:
            return self._current_playhead()

    def get_duration(self) -> float:
        with self.lock:
            try:
                return float(self._effective_duration() or 0.0)
            except Exception:
                return 0.0

    def get_playlist_index(self):
        with self.lock:
            return self.playlist_index

    def _send(self, obj):
        conn = self.connection
        if conn is None:
            raise ConnectionError("Syncplay is not connected")
        conn.send(obj)

    def _rebind_playlist_index_locked(self) -> None:
        """After playlist membership/order changes, keep current by path.

        Must run with self.lock held. Updates playlist_index / current_item only;
        does not send to the room (caller sends playlistChange / playlistIndex).
        """
        files = self.playlist
        cur = self.current_item
        if cur is not None:
            try:
                idx = files.index(cur)
                self.playlist_index = idx
                return
            except ValueError:
                pass
        # Current path gone (deleted) or never set — clamp numeric index.
        if not files:
            self.playlist_index = None
            self.current_item = None
            return
        if isinstance(self.playlist_index, int):
            idx = max(0, min(self.playlist_index, len(files) - 1))
        else:
            idx = 0
        self.playlist_index = idx
        self.current_item = files[idx]

    def update_playlist(self, new_playlist):
        # Official setPlaylist only sends files (no user field).
        files = normalize_playlist(list(new_playlist))
        with self.lock:
            self.playlist = files
            self._rebind_playlist_index_locked()
            idx = self.playlist_index
        self._notify_ui("playlist", "room")
        self._send({"Set": {"playlistChange": {"files": files}}})
        if isinstance(idx, int):
            self._send({"Set": {"playlistIndex": {"index": idx}}})

    def apply_playlist_ops(self, ops: list) -> list:
        """
        Apply incremental playlist mutations to the *current* server playlist.

        Concurrent clients each send ops against whatever the server has now, so
        one user's add is not wiped by another user's concurrent reorder that
        still held a stale full copy.

        Supported ops (dict):
          {"op": "add", "paths": [...], "at": optional index}
          {"op": "remove", "paths": [...]}
          {"op": "move_paths", "paths": [...], "to": index_in_list_after_removal}
          {"op": "replace", "old": path, "new": path}
          {"op": "set", "files": [...]}   # full replace (legacy escape hatch)
        """
        if not isinstance(ops, list) or not ops:
            with self.lock:
                return list(self.playlist)

        with self.lock:
            files = list(self.playlist)
            for raw in ops:
                if not isinstance(raw, dict):
                    continue
                kind = (raw.get("op") or "").strip().lower()
                if kind == "set":
                    files = [str(x) for x in (raw.get("files") or []) if x is not None and str(x) != ""]
                elif kind == "add":
                    paths = raw.get("paths")
                    if not paths and raw.get("path"):
                        paths = [raw["path"]]
                    paths = [str(p) for p in (paths or []) if p is not None and str(p).strip()]
                    at = raw.get("at", None)
                    if at is not None:
                        try:
                            at = int(at)
                        except (TypeError, ValueError):
                            at = None
                    for pth in paths:
                        if pth in files:
                            continue  # exact-path dedupe
                        if at is None:
                            files.append(pth)
                        else:
                            at_i = max(0, min(int(at), len(files)))
                            files.insert(at_i, pth)
                            at = at_i + 1
                elif kind == "remove":
                    paths = {str(p) for p in (raw.get("paths") or []) if p is not None}
                    if paths:
                        files = [f for f in files if f not in paths]
                elif kind == "move_paths":
                    paths = [str(p) for p in (raw.get("paths") or []) if p is not None and str(p).strip()]
                    if not paths:
                        continue
                    selected = set(paths)
                    # Extract in current playlist order, then optionally re-order
                    # to match the paths[] sequence the client sent.
                    moving = [f for f in files if f in selected]
                    rest = [f for f in files if f not in selected]
                    order = {p: i for i, p in enumerate(paths)}
                    moving.sort(key=lambda p: order.get(p, 10**9))
                    try:
                        to = int(raw.get("to", 0))
                    except (TypeError, ValueError):
                        to = 0
                    to = max(0, min(to, len(rest)))
                    files = rest[:to] + moving + rest[to:]
                elif kind == "replace":
                    old_p = raw.get("old")
                    new_p = raw.get("new")
                    if old_p is None or new_p is None:
                        continue
                    old_p, new_p = str(old_p), str(new_p)
                    files = [new_p if f == old_p else f for f in files]
                    if self.current_item == old_p:
                        self.current_item = new_p
                else:
                    logger.warning("unknown playlist op %r — ignored", kind)
            files = normalize_playlist(files)
            self.playlist = files
            self._rebind_playlist_index_locked()
            out = list(files)
            idx = self.playlist_index
        self._notify_ui("playlist", "room")

        self._send({"Set": {"playlistChange": {"files": out}}})
        # Publish rebound index so peers/UI do not keep a stale slot after deletes.
        if isinstance(idx, int):
            self._send({"Set": {"playlistIndex": {"index": idx}}})
        return out

    def set_playlist_index(self, index):
        """Local UI / API: switch item and start at 0:00 (doSeek to room).

        Separators are not selectable as the current room item.
        """
        with self.lock:
            item = None
            if 0 <= index < len(self.playlist):
                item = self.playlist[index]
                if self._is_separator_line(item):
                    logger.info(
                        "set_playlist_index refused — separator at %s", index
                    )
                    return
            self.playlist_index = index
            if item is not None:
                self.current_item = item
            self._user_picked_item = item
            self._start_at_zero = True
            self._hold_room_pos_at_zero = True
            self._room_pos = 0.0
            self._room_pos_mono = time.monotonic()
            self._room_paused = True
            self._room_set_by = self.name
            self._join_synced = False
            self._mpv_aligned = False
            self._last_local_playlist_index_change = time.monotonic()
        self._notify_ui("playlist", "room")
        self._send({"Set": {"playlistIndex": {"index": index}}})
        if item and (self.pretend_playing or getattr(self, "_owns_player", False)):
            if getattr(self, "_owns_player", False):
                self._request_mpv_load()
            else:
                self._advertise_file_and_ready(item)


class JsonProtocolConnection:
    """
    Line-delimited JSON over TCP (Syncplay JSONCommandProtocol).

    Send and recv use separate locks so a blocking read never stalls ping replies.
    """

    def __init__(self, server):
        if ":" not in server:
            raise ValueError(f"server must be host:port, got {server!r}")
        host, _, port_s = server.rpartition(":")
        port = int(port_s)
        self.recvbuf = b""
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            pass
        self.sock.settimeout(_RECV_TIMEOUT_S)
        self.sock.connect((host, port))
        self._send_lock = threading.Lock()
        self._recv_lock = threading.Lock()
        self._closed = False

    def close(self):
        self._closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass

    def send(self, obj):
        if self._closed:
            raise ConnectionError("socket closed")
        payload = json.dumps(obj, separators=(",", ":")).encode("utf-8") + b"\r\n"
        with self._send_lock:
            self.sock.sendall(payload)

    def read_msg(self):
        if b"\n" not in self.recvbuf:
            return None
        msg, self.recvbuf = self.recvbuf.split(b"\n", maxsplit=1)
        msg = msg.strip()
        if not msg:
            return None
        return json.loads(msg)

    def recv(self):
        """
        Return one decoded message, or None on read timeout (no full line yet).
        Raises OSError / ConnectionResetError when the peer drops us.
        """
        if self._closed:
            raise ConnectionError("socket closed")
        with self._recv_lock:
            while True:
                o = self.read_msg()
                if o is not None:
                    return o
                try:
                    chunk = self.sock.recv(4096)
                except socket.timeout:
                    return None
                if not chunk:
                    # Orderly shutdown
                    raise ConnectionResetError("Syncplay server closed the connection")
                self.recvbuf += chunk

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

import json
import logging
import os
import queue
import socket
import threading
import time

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
    "uiMode": "PlayerCTL-Web",
}


def _env_flag(name: str) -> bool:
    v = (os.environ.get(name) or "").strip().lower()
    return v in ("1", "true", "yes", "on")


class SyncplayConnection:
    def __init__(self, server, room, name):
        self.server = server
        self.room = room
        self.original_name = name
        # Distinct username so we do not collide with the real Syncplay GUI client
        self.name = name + "_pCTLweb"
        self.connection = None
        self.playlist = []
        self.current_item = None
        self.playlist_index = None
        self.ready_states = {}
        self.last_update = 0
        self.message_queue = queue.Queue()
        self.running = False
        self._connected = False
        self.lock = threading.Lock()
        self._conn_lock = threading.Lock()  # protects self.connection swap
        self._recv_thread = None
        self._proc_thread = None
        # Experimental: claim we have the current playlist file loaded + ready so
        # room autoplay can treat this client as a participant. OFF by default.
        # State replies still *echo* the server's playstate (position/paused) and
        # never send doSeek — so hard seeking by real clients is not fought.
        self.pretend_playing = _env_flag("PLAYERCTL_SYNCPLAY_PRETEND_PLAYING") or _env_flag(
            "SYNCPLAY_PRETEND_PLAYING"
        )
        self._advertised_file: str | None = None
        self._ready_advertised = False
        # Virtual playhead — real players advance between pings while unpaused.
        # We integrate with wall clock * rate, and bias corrections onto ourselves
        # (catch up / slow our reported seconds) so real clients are not the ones
        # told to "Slow down due to time difference with …_pCTLweb".
        self._ps_pos = 0.0
        self._ps_paused = True
        self._ps_mono = time.monotonic()
        self._ps_initialized = False
        self._ps_rate = 1.0  # virtual playback rate (1.0 = realtime)
        # Prefer duration learned from other room members' file metadata.
        self._ps_duration: float | None = None
        self._ps_duration_source: str | None = None  # "peer" | "fallback"
        self._duration_dirty = False
        if self.pretend_playing:
            logger.warning(
                "SYNCPLAY pretend-playing ENABLED (PLAYERCTL_SYNCPLAY_PRETEND_PLAYING) — "
                "Set file/ready + virtual playhead with aggressive self-correction"
            )

    @property
    def connected(self):
        return self._connected and self.connection is not None

    def start(self):
        if self.running:
            return
        self.running = True
        self._recv_thread = threading.Thread(
            target=self._receive_loop, name="syncplay-recv", daemon=True
        )
        self._proc_thread = threading.Thread(
            target=self._process_loop, name="syncplay-proc", daemon=True
        )
        self._recv_thread.start()
        self._proc_thread.start()

    def stop(self):
        self.running = False
        self._teardown_connection()

    def _teardown_connection(self):
        with self._conn_lock:
            conn = self.connection
            self.connection = None
            self._connected = False
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    def _connect_and_hello(self):
        """Open TCP session and send Hello. Raises on failure."""
        conn = JsonProtocolConnection(self.server)
        hello = {
            "username": self.name,
            "room": {"name": self.room},
            # Official clients send a low "version" for 1.2.x servers plus realversion.
            "version": "1.2.255",
            "realversion": "1.7.4",
            "features": dict(_CLIENT_FEATURES),
        }
        conn.send({"Hello": hello})
        with self._conn_lock:
            self.connection = conn
            self._connected = True
        self._advertised_file = None
        self._ready_advertised = False
        self._ps_initialized = False
        self._ps_pos = 0.0
        self._ps_paused = True
        self._ps_mono = time.monotonic()
        self._ps_rate = 1.0
        self._ps_duration = None
        self._ps_duration_source = None
        logger.info("Syncplay connected to %s (room=%s as %s)", self.server, self.room, self.name)
        if self.pretend_playing:
            # Re-advertise after reconnect once we know the current item
            with self.lock:
                item = self.current_item
            if item:
                self._advertise_file_and_ready(item)

    def _reconnect_delay(self, attempt):
        # Exponential backoff, capped.
        return min(_RECONNECT_MAX_S, _RECONNECT_MIN_S * (2 ** min(attempt, 5)))

    def _receive_loop(self):
        attempt = 0
        while self.running:
            try:
                if self.connection is None:
                    self._connect_and_hello()
                    attempt = 0
                msg = self.connection.recv()
                if msg is None:
                    # Timeout with no full line — normal; keep looping so sends stay free.
                    continue
                self.message_queue.put(msg)
            except (
                ConnectionResetError,
                BrokenPipeError,
                ConnectionAbortedError,
                OSError,
                json.JSONDecodeError,
            ) as e:
                logger.warning("Syncplay connection error: %s — reconnecting", e)
                self._teardown_connection()
                if not self.running:
                    break
                delay = self._reconnect_delay(attempt)
                attempt += 1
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
                msg = self.message_queue.get(timeout=1)
            except queue.Empty:
                continue
            try:
                self._process_message(msg)
            except Exception as e:
                logger.exception("Failed to process Syncplay message: %s", e)

    def _process_message(self, msg):
        with self.lock:
            if "Hello" in msg:
                # Server Hello confirms room join; nothing else required for our use case.
                self.last_update = time.time()
                return
            if "Set" in msg:
                set_data = msg["Set"]
                if "playlistChange" in set_data:
                    self.playlist = list(set_data["playlistChange"].get("files") or [])
                if "playlistIndex" in set_data:
                    idx = set_data["playlistIndex"].get("index")
                    if isinstance(idx, int):
                        self.playlist_index = idx
                        if 0 <= idx < len(self.playlist):
                            self.current_item = self.playlist[idx]
                if "ready" in set_data:
                    self.ready_states = set_data["ready"]
                if "user" in set_data:
                    # Track the real GUI user's file (original_name), not our _pCTLweb identity.
                    users = set_data["user"]
                    if isinstance(users, dict):
                        entry = users.get(self.original_name) or users.get(self.name)
                        if entry and isinstance(entry, dict):
                            file_ = entry.get("file") or {}
                            name = file_.get("name")
                            if name:
                                self.current_item = name
                        if self.pretend_playing:
                            self._ingest_peer_durations(users)
            elif "List" in msg:
                room_users = (msg.get("List") or {}).get(self.room) or {}
                entry = room_users.get(self.original_name) or room_users.get(self.name)
                if entry and isinstance(entry, dict):
                    file_ = entry.get("file") or {}
                    name = file_.get("name")
                    if name:
                        self.current_item = name
                if self.pretend_playing and isinstance(room_users, dict):
                    self._ingest_peer_durations(room_users)
            elif "State" in msg:
                state_data = msg["State"]
                if "ping" in state_data:
                    # Reply outside the state lock path as much as possible; send is thread-safe.
                    self._handle_ping(state_data)
            elif "Error" in msg:
                logger.warning("Syncplay server error: %s", msg["Error"])
            self.last_update = time.time()

        # After releasing the lock: optionally claim the same file + ready.
        if self.pretend_playing:
            with self.lock:
                item = self.current_item
                dur_dirty = self._duration_dirty
                if dur_dirty:
                    self._duration_dirty = False
            if item and (item != self._advertised_file or dur_dirty):
                self._advertise_file_and_ready(item, force=bool(dur_dirty))
            elif item and not self._ready_advertised:
                self._advertise_ready(True)

    def _basename(self, path_or_name: str) -> str:
        # Syncplay file.name is usually a basename; playlist entries may be paths/URLs.
        s = (path_or_name or "").strip()
        if not s:
            return s
        if "://" in s:
            # URL — use last path segment without query
            try:
                from urllib.parse import unquote, urlparse

                p = urlparse(s)
                tail = unquote(p.path.rstrip("/").split("/")[-1] or s)
                return tail or s
            except Exception:
                return s.rsplit("/", 1)[-1]
        return s.replace("\\", "/").rsplit("/", 1)[-1]

    # Syncplay constants (client.py / constants.py) — we bias harder than defaults
    # so *we* absorb desync instead of real players slowing/rewinding.
    _SLOWDOWN_RATE = 0.85          # real clients use 0.95
    _SPEEDUP_RATE = 1.25           # catch-up while behind (no real-player equivalent in State)
    _BEHIND_SNAP_S = 0.45          # instant catch-up if this far behind global
    _AHEAD_SLOW_S = 0.9            # start under-reporting rate if this far ahead
    _IN_SYNC_S = 0.25              # |diff| under this → rate 1.0
    _FALLBACK_DURATION = 12 * 3600.0

    def _effective_duration(self) -> float:
        if self._ps_duration is not None and self._ps_duration > 0:
            return float(self._ps_duration)
        return self._FALLBACK_DURATION

    def _ingest_peer_durations(self, users: dict) -> None:
        """Learn duration from other room members playing the same basename."""
        if not isinstance(users, dict):
            return
        want = self._basename(self.current_item or self._advertised_file or "")
        best = None
        for uname, entry in users.items():
            if uname == self.name or not isinstance(entry, dict):
                continue
            file_ = entry.get("file") or {}
            if not isinstance(file_, dict):
                continue
            name = file_.get("name")
            dur = file_.get("duration")
            try:
                dur_f = float(dur)
            except (TypeError, ValueError):
                continue
            if dur_f <= 0:
                continue
            if want and name and self._basename(str(name)) != want:
                continue
            if best is None or dur_f > best:
                best = dur_f
        if best is None:
            return
        prev = self._ps_duration
        self._ps_duration = best
        self._ps_duration_source = "peer"
        if prev != best:
            logger.info("pretend-playing: learned duration=%.3fs from peers", best)
            # Flag so post-lock path re-Set file with the real duration
            self._duration_dirty = True

    def _snap_playhead(self, position: float, paused: bool, rate: float = 1.0) -> None:
        self._ps_pos = max(0.0, float(position))
        self._ps_paused = bool(paused)
        self._ps_mono = time.monotonic()
        self._ps_rate = float(rate)
        self._ps_initialized = True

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

    def _adopt_server_playstate(self, playstate: dict) -> None:
        """
        Update virtual playhead from server State.

        Syncplay real clients (client.py):
          diff = local_pos - global_pos
          if local ahead > ~1.5s → slow player to 0.95x ("Slowing down due to…")
          if local ahead > ~4s → rewind
          if local behind > ~5s sustained → fast-forward

        We never control a real player. Instead we adjust *reported* seconds so
        that diff seen by others rarely makes *them* the ones who must slow down:
          - If we are behind global → snap forward / speed up our virtual clock
          - If we are ahead of global → slow our virtual rate (more than 0.95)
          - Hard-snap on doSeek or setBy from another user
        """
        if not playstate or playstate.get("position") is None:
            return

        srv_pos = float(playstate.get("position") or 0.0)
        srv_paused = playstate.get("paused")
        if srv_paused is None:
            srv_paused = self._ps_paused
        else:
            srv_paused = bool(srv_paused)

        do_seek = playstate.get("doSeek")
        set_by = playstate.get("setBy")
        other_user = isinstance(set_by, str) and set_by not in ("", self.name)

        if not self._ps_initialized:
            self._snap_playhead(srv_pos, srv_paused, rate=1.0)
            return

        if do_seek is True or other_user:
            self._snap_playhead(srv_pos, srv_paused, rate=1.0)
            return

        cur, cur_paused = self._current_playhead()

        if srv_paused != cur_paused:
            if srv_paused:
                self._snap_playhead(srv_pos, True, rate=1.0)
            else:
                self._snap_playhead(max(srv_pos, cur), False, rate=1.0)
            return

        if srv_paused:
            self._snap_playhead(srv_pos, True, rate=1.0)
            return

        # Unpaused: keep a live virtual clock and bias corrections onto ourselves.
        # diff > 0 → we are ahead of server/global; diff < 0 → we are behind.
        diff = cur - srv_pos

        if diff < -self._BEHIND_SNAP_S:
            # Behind: jump to slightly ahead of global so others don't slow for us
            self._snap_playhead(srv_pos + 0.05, False, rate=self._SPEEDUP_RATE)
        elif diff < -self._IN_SYNC_S:
            # Mildly behind — speed up integration
            self._ps_pos = cur
            self._ps_paused = False
            self._ps_mono = time.monotonic()
            self._ps_rate = self._SPEEDUP_RATE
        elif diff > self._AHEAD_SLOW_S:
            # Ahead — under-report progress (stronger than real clients' 0.95)
            self._ps_pos = cur
            self._ps_paused = False
            self._ps_mono = time.monotonic()
            self._ps_rate = self._SLOWDOWN_RATE
        elif abs(diff) <= self._IN_SYNC_S:
            self._ps_pos = cur
            self._ps_paused = False
            self._ps_mono = time.monotonic()
            self._ps_rate = 1.0
        else:
            # Small ahead band: gentle slow
            self._ps_pos = cur
            self._ps_paused = False
            self._ps_mono = time.monotonic()
            self._ps_rate = 0.95

    def _advertise_file_and_ready(self, path_or_name: str, force: bool = False) -> None:
        """
        Tell the room we have this file loaded. Does not send State/seek.
        Duration prefers values learned from other members playing the same file.
        """
        if not self.pretend_playing:
            return
        name = self._basename(path_or_name)
        if not name:
            return
        if not force and path_or_name == self._advertised_file and self._ready_advertised:
            return
        duration = int(round(self._effective_duration()))
        duration = max(duration, int(self._ps_pos) + 60, 1)
        try:
            self._send(
                {
                    "Set": {
                        "file": {
                            "name": name,
                            "duration": duration,
                            "size": 1,
                        }
                    }
                }
            )
            self._advertised_file = path_or_name
            logger.info(
                "pretend-playing: advertised file name=%r duration=%s (source=%s)",
                name,
                duration,
                self._ps_duration_source or "fallback",
            )
        except (OSError, ConnectionError) as e:
            logger.warning("pretend-playing: failed to Set file: %s", e)
            return
        self._advertise_ready(True)

    def _advertise_ready(self, is_ready: bool = True) -> None:
        if not self.pretend_playing:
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
            self._ready_advertised = bool(is_ready)
            logger.info("pretend-playing: ready=%s", is_ready)
        except (OSError, ConnectionError) as e:
            logger.warning("pretend-playing: failed to Set ready: %s", e)

    def _handle_ping(self, state_data):
        """
        Answer server State/ping promptly — delayed replies get us disconnected.

        With pretend_playing off: pure echo of server playstate (legacy behaviour).
        With pretend_playing on: virtual playhead — follow real users' seeks /
        setBy, advance while unpaused, never send doSeek true (we don't lead).
        """
        current_time = time.time()
        server_ping = state_data.get("ping") or {}
        server_latency = server_ping.get("latencyCalculation")
        playstate = state_data.get("playstate") or {}

        if self.pretend_playing:
            self._adopt_server_playstate(playstate)
            pos, paused = self._current_playhead()
            # Freeze integration baseline after sampling so we don't double-count
            # elapsed time on the next call without a snap.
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

        # clientRtt: use server-measured RTT when present so we don't look like
        # a 20ms localhost peer on a real network path.
        server_rtt = server_ping.get("serverRtt")
        try:
            client_rtt = float(server_rtt) if server_rtt is not None else 0.05
        except (TypeError, ValueError):
            client_rtt = 0.05
        client_rtt = max(0.0, min(client_rtt, 2.0))

        ping_response = {
            "State": {
                "playstate": out_ps,
                "ping": {
                    "latencyCalculation": server_latency,
                    "clientLatencyCalculation": current_time,
                    "clientRtt": client_rtt,
                },
            }
        }
        if "ignoringOnTheFly" in state_data:
            # Must bounce this back or the server treats us as out of band.
            ping_response["State"]["ignoringOnTheFly"] = state_data["ignoringOnTheFly"]

        conn = self.connection
        if conn is None:
            return
        try:
            conn.send(ping_response)
        except (OSError, ConnectionError) as e:
            logger.warning("Failed to send State reply: %s", e)
            self._teardown_connection()

    def get_playlist(self):
        with self.lock:
            return list(self.playlist)

    def get_current_item(self):
        with self.lock:
            return self.current_item

    def get_playlist_index(self):
        with self.lock:
            return self.playlist_index

    def _send(self, obj):
        conn = self.connection
        if conn is None:
            raise ConnectionError("Syncplay is not connected")
        conn.send(obj)

    def update_playlist(self, new_playlist):
        # Official setPlaylist only sends files (no user field).
        files = list(new_playlist)
        with self.lock:
            self.playlist = files
        self._send({"Set": {"playlistChange": {"files": files}}})

    def set_playlist_index(self, index):
        with self.lock:
            self.playlist_index = index
            item = None
            if 0 <= index < len(self.playlist):
                item = self.playlist[index]
                self.current_item = item
        self._send({"Set": {"playlistIndex": {"index": index}}})
        if self.pretend_playing and item:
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

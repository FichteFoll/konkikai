import json
import logging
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
        logger.info("Syncplay connected to %s (room=%s as %s)", self.server, self.room, self.name)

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
            elif "List" in msg:
                room_users = (msg.get("List") or {}).get(self.room) or {}
                entry = room_users.get(self.original_name) or room_users.get(self.name)
                if entry and isinstance(entry, dict):
                    file_ = entry.get("file") or {}
                    self.current_item = file_.get("name")
            elif "State" in msg:
                state_data = msg["State"]
                if "ping" in state_data:
                    # Reply outside the state lock path as much as possible; send is thread-safe.
                    self._handle_ping(state_data)
            elif "Error" in msg:
                logger.warning("Syncplay server error: %s", msg["Error"])
            self.last_update = time.time()

    def _handle_ping(self, state_data):
        """Answer server State/ping promptly — delayed replies get us disconnected."""
        current_time = time.time()
        server_ping = state_data.get("ping") or {}
        server_latency = server_ping.get("latencyCalculation")
        playstate = state_data.get("playstate") or {}

        ping_response = {
            "State": {
                "playstate": {
                    "position": playstate.get("position", 0),
                    "paused": playstate.get("paused", True),
                },
                "ping": {
                    "latencyCalculation": server_latency,
                    "clientLatencyCalculation": current_time,
                    "clientRtt": 0.02,
                },
            }
        }
        if "ignoringOnTheFly" in state_data:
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
            if 0 <= index < len(self.playlist):
                self.current_item = self.playlist[index]
        self._send({"Set": {"playlistIndex": {"index": index}}})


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

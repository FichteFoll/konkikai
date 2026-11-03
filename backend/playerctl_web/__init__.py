from .syncplay.client import SyncplayConnection
from .syncplay.config import get_syncplay_config

syncplay_connection = None


def init_syncplay(*, force: bool = False):
    """Start Syncplay connection. Safe to call after SIMULPLAY_OWN_MPV / mpv are set."""
    global syncplay_connection
    if syncplay_connection is not None and not force:
        return syncplay_connection
    if syncplay_connection is not None and force:
        try:
            syncplay_connection.stop()
        except Exception:
            pass
        syncplay_connection = None
    config = get_syncplay_config()
    server = f"{config['host']}:{config['port']}"
    room = config['room']
    name = config['name']
    syncplay_connection = SyncplayConnection(server, room, name)
    syncplay_connection.start()
    return syncplay_connection


# Do NOT auto-start at import — playerctl_web.__main__ / simulplay set env and mpv first, then call init_syncplay().

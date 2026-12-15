import contextlib

from . import config
from .syncplay.client import SyncplayConnection

syncplay_connection = None


def init_syncplay(*, force: bool = False):
    """Start Syncplay connection. Safe to call after mpv is up."""
    global syncplay_connection
    if syncplay_connection is not None and not force:
        return syncplay_connection
    if syncplay_connection is not None and force:
        with contextlib.suppress(Exception):
            syncplay_connection.stop()
        syncplay_connection = None
    settings = config.read_syncplay()
    syncplay_connection = SyncplayConnection(settings.server, settings.room, settings.name)
    syncplay_connection.start()
    return syncplay_connection


# Do NOT auto-start at import — konkikai.__main__ / the launcher set env and mpv first, then call init_syncplay().

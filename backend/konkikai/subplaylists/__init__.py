"""Sub-playlists in hidden Syncplay rooms: metadata, entry matching, idle connections and the manager."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from konkikai.subplaylists.manager import SubplaylistManager

_manager: SubplaylistManager | None = None
_manager_lock = threading.Lock()


def get_manager() -> SubplaylistManager:
    """The process's manager, created on first use; `Backend.start` starts it."""
    from konkikai.subplaylists.manager import SubplaylistManager

    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = SubplaylistManager()
        return _manager

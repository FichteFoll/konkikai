"""Who made the writes of a connection whose echo from the server has not arrived yet."""

from __future__ import annotations

from collections import deque
from typing import Any


class OwnWrites:
    """The written values with their actors, oldest first.

    The server echoes the writes of one connection in order, but names only
    the connection's user, so the actor waits here for the echo.
    Not thread-safe: the caller does the locking.
    """

    def __init__(self) -> None:
        self._writes: deque[tuple[Any, str | None]] = deque()

    def add(self, value: Any, actor: str | None) -> None:
        self._writes.append((value, actor))

    def take(self, value: Any) -> str | None:
        """The actor of the oldest write of ``value``, dropping it and all older ones.

        ``None`` when nobody is named, or, changing nothing, when no write matches.
        """
        for position, (written, actor) in enumerate(self._writes):
            if written == value:
                for _ in range(position + 1):
                    self._writes.popleft()
                return actor
        return None

    def drop_oldest(self) -> None:
        if self._writes:
            self._writes.popleft()

    def clear(self) -> None:
        self._writes.clear()

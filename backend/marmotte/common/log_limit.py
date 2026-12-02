"""Limit of a repeated log message."""

import time
from collections.abc import Callable


class LogLimiter:
    """Lets a message through at most once per period for each key, so a loop that fails every turn logs once a minute.

    ``clock`` is injected so that a test never waits.
    """

    def __init__(self, every_s: float = 60.0, clock: Callable[[], float] = time.monotonic) -> None:
        self._every_s = every_s
        self._clock = clock
        self._last_allowed: dict[str, float] = {}

    def allow(self, key: str) -> bool:
        """Return True the first time for ``key`` and again once ``every_s`` seconds have passed since the last True."""
        now = self._clock()
        last = self._last_allowed.get(key)
        if last is not None and now - last < self._every_s:
            return False
        self._last_allowed[key] = now
        return True

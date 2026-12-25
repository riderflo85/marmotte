"""The task of the web service that wipes the nest when the hidden button is held."""

import asyncio
from collections.abc import Awaitable
from collections.abc import Callable

from marmotte.common.reset_button import ReadButton

BUTTON_POLL_S = 1.0
"""Seconds between two readings of the button."""

RESET_HOLD_READINGS = 10
"""Readings "pressed" in a row that wipe the nest: about 10 s of hold."""


class ResetButtonWatcher:
    """A ``Watcher`` that reads the button once a round, and calls ``reset`` when it is held long enough.

    The button must have been seen released since the start (a wire in short circuit erases nothing), and again before
    a second wipe. A reading that fails starts the count again. A slow reading counts as one: the hold only gets longer.
    """

    name = "reset button"
    """What the task that runs it calls it in its log."""
    every_s = BUTTON_POLL_S
    """Seconds between two rounds."""

    def __init__(self, read: ReadButton, reset: Callable[[], Awaitable[None]]) -> None:
        self._read = read
        self._reset = reset
        self._released_seen = False
        self._held = 0

    async def tick(self) -> None:
        """Read the button in a thread; an error of the reading or of the wipe goes to the task, which logs it."""
        held, self._held = self._held, 0  # a reading that raises leaves the count at zero
        if not await asyncio.to_thread(self._read):
            self._released_seen = True
            return
        if not self._released_seen:
            return
        self._held = held + 1
        if self._held == RESET_HOLD_READINGS:
            self._released_seen = False
            self._held = 0
            await self._reset()

    def forget(self) -> None:
        """Forget the count and the release: a service without the lock starts again from nothing."""
        self._released_seen = False
        self._held = 0

    async def aclose(self) -> None:
        """Nothing is held open."""

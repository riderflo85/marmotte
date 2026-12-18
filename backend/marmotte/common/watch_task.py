"""The task that runs a watcher of the web service: one round after another, in the process of the loop of the web.

It starts and stops with the loop of the web (``marmotte/status/utils/loop_task.py``) and follows its lock: only the
service that holds the lock lets its watchers work (the camera watcher asks go2rtc, the certificate watcher reads the
certificate). A second web service started by mistake serves the API without them, and what they watch stays
``unknown``. The task knows the lock only through ``HeldLock``, so that this module does not import the loop of the web,
which starts it.
"""

import asyncio
import contextlib
import logging
from typing import Protocol

from marmotte.common.log_limit import LogLimiter

logger = logging.getLogger(__name__)


class HeldLock(Protocol):
    """A lock that tells whether this process holds it: the ``LoopLock`` of the loop of the web."""

    @property
    def held(self) -> bool:
        """Whether this process holds the lock."""
        ...


class Watcher(Protocol):
    """What a task of the web service watches: a round every ``every_s`` seconds; what it saw can be forgotten."""

    name: str
    """What the log calls it: "A round of the <name> failed"."""
    every_s: float
    """Seconds between two rounds."""

    async def tick(self) -> None:
        """Run one round."""
        ...

    def forget(self) -> None:
        """Forget everything seen and fall back to ``unknown``."""
        ...

    async def aclose(self) -> None:
        """Close what the watcher holds open (a connection); nothing to do for a watcher that holds none."""
        ...


async def run_watcher(watcher: Watcher, lock: HeldLock, stop: asyncio.Event, *, every_s: float | None = None) -> None:
    """Run a round of ``watcher`` every ``every_s`` seconds (its own ``every_s`` by default) until ``stop`` is set.

    While ``lock`` is held by this process, a round works. Otherwise (another web service runs the loop, or this one
    has not taken the lock yet) the watcher forgets what it saw, and its state falls back to ``unknown``. A round that
    fails (the database, mostly) is logged, once a minute for the same error, and the task goes on. A round in progress
    is not cut short: a stop waits for it.
    """
    period_s = watcher.every_s if every_s is None else every_s
    limiter = LogLimiter()
    while not stop.is_set():
        if lock.held:
            try:
                await watcher.tick()
            except Exception as error:
                if limiter.allow(type(error).__name__):
                    logger.exception("A round of the %s failed", watcher.name)
        else:
            watcher.forget()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), period_s)

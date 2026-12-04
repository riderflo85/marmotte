"""The task that runs the camera watcher: one round after another, in the process that runs the loop of the web.

It starts and stops with the loop of the web (``marmotte/status/utils/loop_task.py``) and follows its lock: only the
service that holds the lock asks go2rtc. A second web service started by mistake serves the API without asking, and its
camera stays ``unknown``. The task knows the lock only through ``HeldLock``, so that this module does not import the
loop of the web, which starts it.
"""

import asyncio
import contextlib
import logging
from typing import Protocol

from marmotte.common.log_limit import LogLimiter
from marmotte.live.utils.camera_watch import CAMERA_POLL_S
from marmotte.live.utils.camera_watch import CameraWatcher

logger = logging.getLogger(__name__)


class HeldLock(Protocol):
    """A lock that tells whether this process holds it: the ``LoopLock`` of the loop of the web."""

    @property
    def held(self) -> bool:
        """Whether this process holds the lock."""
        ...


async def run_camera_watcher(
    watcher: CameraWatcher, lock: HeldLock, stop: asyncio.Event, *, every_s: float = CAMERA_POLL_S
) -> None:
    """Run a round of ``watcher`` every ``every_s`` seconds until ``stop`` is set.

    While ``lock`` is held by this process, a round asks go2rtc. Otherwise (another web service runs the loop, or this
    one has not taken the lock yet) the watcher forgets what it saw, and its state falls back to ``unknown``. A round
    that fails (the database, mostly: go2rtc errors do not come out of a round) is logged, once a minute for the same
    error, and the task goes on. A round in progress is not cut short: a stop waits for it.
    """
    limiter = LogLimiter()
    while not stop.is_set():
        if lock.held:
            try:
                await watcher.tick()
            except Exception as error:
                if limiter.allow(type(error).__name__):
                    logger.exception("A round of the camera watcher failed")
        else:
            watcher.forget()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), every_s)

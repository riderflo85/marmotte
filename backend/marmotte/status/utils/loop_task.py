"""The tasks of the web service: the loop, one round after another, and the watchers, as long as the server runs.

The server starts them and stops them (``LifespanApp``, in ``marmotte/base/utils/lifespan.py``, wired in
``marmotte/asgi.py``). A lock on a file of the run folder lets only one process run the loop and the watchers: a second
web service started by mistake serves the API without them, and takes over if the first one stops.
"""

import asyncio
import contextlib
import fcntl
import logging
import os
from pathlib import Path

from asgiref.sync import sync_to_async
from django.conf import settings

from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import WatchedPart
from marmotte.common.log_limit import LogLimiter
from marmotte.common.service_notify import ServiceNotifier
from marmotte.common.watch_task import Watcher
from marmotte.common.watch_task import run_watcher
from marmotte.notifications.utils.push import PywebpushSender
from marmotte.status.runtime import get_runtime
from marmotte.status.utils.queue_rescue import QueueRescue
from marmotte.status.utils.web_loop import LOOP_EVERY_S
from marmotte.status.utils.web_loop import WebLoop

logger = logging.getLogger(__name__)

LOCK_RETRY_S = 5.0
"""Seconds between two tries of a web service that does not hold the lock of the loop."""

LOCK_FILE_NAME = "web.lock"
"""Name, in the run folder, of the file whose lock tells which web service runs the loop."""


class LoopLock:
    """An exclusive lock on a file, held by the process that runs the loop; the system frees it if the process dies."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._fd: int | None = None

    def acquire(self) -> bool:
        """Take the lock without waiting; return False if another lock holds it. A lock already held stays held."""
        if self._fd is not None:
            return True
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self._path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return False
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd
        return True

    def release(self) -> None:
        """Give the lock back; nothing happens if it is not held. The file stays: removing it would race."""
        if self._fd is not None:
            os.close(self._fd)  # closing the file frees its lock
            self._fd = None

    @property
    def held(self) -> bool:
        """Whether this lock holds the file now; another lock on the same file does not make it true."""
        return self._fd is not None


async def _wait_or_stop(stop: asyncio.Event, delay_s: float) -> None:
    """Wait ``delay_s`` seconds, or until ``stop`` is set, whichever comes first."""
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), delay_s)


async def run_web_loop(
    loop: WebLoop,
    lock: LoopLock,
    stop: asyncio.Event,
    *,
    every_s: float = LOOP_EVERY_S,
    lock_retry_s: float = LOCK_RETRY_S,
    notifier: ServiceNotifier | None = None,
) -> None:
    """Run a round of ``loop`` every ``every_s`` seconds until ``stop`` is set, then give the lock back.

    Without the lock (another web service has it), nothing runs: the lock is tried again every ``lock_retry_s``
    seconds, and the first refusal is logged. A round is plain synchronous code that uses the database, so it runs in a
    thread; it is never cut short, a stop waits for the round in progress. A round that fails, or a lock that cannot be
    taken (an error of the file, not a refusal), is logged (once a minute for the same error) and the loop goes on.

    Every turn, whatever it did, gives ``notifier`` a sign of life; the first one says the service is ready. A database
    that refuses writes, or a second web service without the lock, must not get the web killed by systemd.
    """
    notifier = notifier or ServiceNotifier()
    ready_said = False
    limiter = LogLimiter()
    refusal_logged = False
    held = False
    try:
        while not stop.is_set():
            if not held:
                try:
                    held = lock.acquire()
                except Exception as error:
                    # Its own key: a failure of the lock and a failure of a round of the same type are two errors.
                    if limiter.allow(f"lock:{type(error).__name__}"):
                        logger.exception("The lock of the web loop could not be taken")
                else:
                    if held:
                        logger.info("The web loop runs in this process")
                    elif not refusal_logged:
                        refusal_logged = True
                        logger.warning(
                            "Another instance of the web service runs the loop: this one serves the API only and "
                            "tries again every %s s",
                            lock_retry_s,
                        )
            if held:
                try:
                    await sync_to_async(loop.run_once)()
                except Exception as error:
                    if limiter.allow(type(error).__name__):
                        logger.exception("A round of the web loop failed")
            if not ready_said:
                ready_said = True
                notifier.ready()
            notifier.alive()
            await _wait_or_stop(stop, every_s if held else lock_retry_s)
    finally:
        lock.release()


_task: asyncio.Task[None] | None = None
"""The task of the loop of this process, while it runs."""
_watchers: list[tuple[Watcher, asyncio.Task[None]]] = []
"""Each watcher of the runtime with its task, while they run: the watchers are kept to close what they hold open when
the tasks stop."""
_stop: asyncio.Event | None = None
"""Tells ``_task`` and the tasks of ``_watchers`` to stop."""


async def start_web_loop() -> None:
    """Start the loop of the web service of the runtime, and its watchers, in the background.

    The loop and the watchers share one lock, taken by the loop: a watcher works only while the lock is held. Nothing
    happens if the loop already runs.
    """
    global _task, _watchers, _stop
    if _task is not None and not _task.done():
        return
    runtime = get_runtime()
    loop = WebLoop(runtime)
    lock = LoopLock(settings.RUN_DIR / LOCK_FILE_NAME)
    _stop = asyncio.Event()
    _task = asyncio.create_task(
        run_web_loop(loop, lock, _stop, notifier=ServiceNotifier.from_environment()), name="web-loop"
    )
    watchers: list[Watcher] = [
        watcher
        for watcher in (
            runtime.camera_watcher,
            runtime.certificate_watcher,
            runtime.name_watcher,
            runtime.live_sessions,
            runtime.reset_button,
            runtime.network_watcher,
            runtime.climate,
            QueueRescue(
                lambda: runtime.failures.status(WatchedPart.SENDING) == ComponentStatus.FAILED,
                PywebpushSender.from_settings,
            ),
        )
        if watcher is not None
    ]
    _watchers = [
        (watcher, asyncio.create_task(run_watcher(watcher, lock, _stop), name=watcher.name.replace(" ", "-")))
        for watcher in watchers
    ]


async def _await_task(task: asyncio.Task[None], what: str) -> None:
    """Wait until ``task`` is over; the server is stopping, so an error of ``task`` is logged and goes no further."""
    try:
        await task
    except Exception:
        logger.exception("The %s ended with an error", what)


async def stop_web_loop() -> None:
    """Stop the loop and the watchers, wait until all are over, and close what the watchers hold open.

    A round in progress is not cut short. Nothing happens if they do not run. The watchers are closed once all the
    tasks are over, and whatever ends the wait (even the cancellation of the stop itself); one that cannot be closed
    does not spare the others. They are closed for good: the runtime of a server that was stopped cannot watch again, a
    new runtime can (the server process starts once, and each test installs a runtime of its own).
    """
    global _task, _watchers, _stop
    task, watchers, stop = _task, _watchers, _stop
    _task, _watchers, _stop = None, [], None
    if task is None or stop is None:
        return
    stop.set()
    try:
        await _await_task(task, "web loop")
        for watcher, watcher_task in watchers:
            await _await_task(watcher_task, watcher.name)
    finally:
        for watcher, _watcher_task in watchers:
            try:
                await watcher.aclose()
            except Exception:
                logger.exception("The %s could not be closed", watcher.name)

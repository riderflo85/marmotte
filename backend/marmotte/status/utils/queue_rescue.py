"""While the notifications service is down, the web service sends what waits in the queue itself."""

from collections.abc import Callable

from asgiref.sync import sync_to_async
from django.db import connection
from django.utils import timezone

from marmotte.notifications.models import Claimant
from marmotte.notifications.utils.closing_pool import ConnectionClosingPool
from marmotte.notifications.utils.processing import FALLBACK_DELAY
from marmotte.notifications.utils.processing import Clock
from marmotte.notifications.utils.processing import expire_overdue
from marmotte.notifications.utils.processing import process_due
from marmotte.notifications.utils.push import PushSender

RESCUE_WORKERS = 4
"""Threads that send at the same time, as many as the service has."""


class QueueRescue:
    """A watcher of the web service that stands in for the notifications service while ``is_needed``."""

    name = "queue rescue"
    """What the task that runs it calls it in its log."""
    every_s = 1.0
    """Seconds between two rounds."""

    def __init__(
        self, is_needed: Callable[[], bool], make_sender: Callable[[], PushSender], clock: Clock = timezone.now
    ) -> None:
        """``make_sender`` is called at the first need only; the claim of each delivery prevents a double send."""
        self._is_needed = is_needed
        self._make_sender = make_sender
        self._clock = clock
        self._sender: PushSender | None = None
        self._pool = ConnectionClosingPool(RESCUE_WORKERS, thread_name_prefix="rescue-push")

    async def tick(self) -> None:
        """Send what waits, if needed, in a thread of its own: a slow push service must not hold the loop of the web."""
        if self._is_needed():
            await sync_to_async(self._send, thread_sensitive=False)()

    def _send(self) -> None:
        """Expire what is overdue, then send what has been due for ``FALLBACK_DELAY``."""
        try:
            if self._sender is None:
                self._sender = self._make_sender()
            expire_overdue(self._clock())
            process_due(self._sender, Claimant.WEB, self._clock, min_due_age=FALLBACK_DELAY, pool=self._pool)
        finally:
            connection.close()

    def forget(self) -> None:
        """Nothing to forget: what is waiting is in the database."""

    async def aclose(self) -> None:
        """Stop the threads of the sends; none runs any more, the task is over."""
        self._pool.shutdown()

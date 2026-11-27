"""The ``marmotte-notifications`` service (D82): it sends the queued notifications, and purges the old ones.

Every ``POLL_INTERVAL_S``, a round expires the overdue deliveries, purges the notifications older than ``RETENTION``
(at the first round, then once every ``PURGE_EVERY``), then claims the due deliveries and sends them in a pool of
threads, so that a slow phone does not delay the other. The safety net of the detection sends what the service leaves
(P73). ``python -m marmotte.notifications`` starts it (``__main__.py``).
"""

import logging
import threading
from collections.abc import Callable
from concurrent.futures import Executor
from datetime import datetime
from datetime import timedelta

from django.db import DatabaseError
from django.utils import timezone

from marmotte.notifications.models import Claimant
from marmotte.notifications.models import Notification
from marmotte.notifications.utils.processing import Clock
from marmotte.notifications.utils.processing import expire_overdue
from marmotte.notifications.utils.processing import process_due
from marmotte.notifications.utils.push import PushSender

logger = logging.getLogger(__name__)

POLL_INTERVAL_S = 0.25
"""Pause between the end of a round and the start of the next, in seconds: a round starts 250 ms after the previous one
ended. A round lasts as long as its sends, so a slow push service delays the next round (up to ``SEND_TIMEOUT_S`` per
phase, connection then answer); the safety net of the detection then sends the cry alerts, after about 2 s (P73)."""
SERVICE_WORKERS = 4
"""Threads that send at the same time: a push service slow to answer holds one of them, not the others."""
RETENTION = timedelta(days=7)
"""How long a notification and its deliveries stay in the database."""
PURGE_EVERY = timedelta(hours=24)
"""Time between two purges of the old notifications."""


def purge_old(now: datetime) -> int:
    """Delete the notifications queued more than ``RETENTION`` before ``now``, with their deliveries.

    Returns how many notifications were deleted, deliveries not counted.
    """
    _, deleted = Notification.objects.filter(created_at__lt=now - RETENTION).delete()
    purged = deleted.get(Notification._meta.label, 0)
    if purged:
        logger.info("Notifications older than %d days purged: %d", RETENTION.days, purged)
    return purged


class NotificationService:
    """The loop of the service: a round every ``POLL_INTERVAL_S``, until asked to stop."""

    def __init__(self, sender: PushSender, clock: Clock = timezone.now, pool: Executor | None = None) -> None:
        """``pool`` runs the sends, and is shut down when the loop ends; without it, they run one after the other."""
        self._sender = sender
        self._clock = clock
        self._pool = pool
        self._last_purge_at: datetime | None = None

    def run_once(self, stop: threading.Event | None = None) -> None:
        """Expire the overdue deliveries, purge the old notifications if due, then send the due deliveries.

        Returns once the sends of the round have ended. Once ``stop`` is set, the round neither purges nor claims.
        A failed purge is logged, and the round goes on; the other database errors are raised.
        """
        now = self._clock()
        expire_overdue(now)
        if stop is not None and stop.is_set():
            return
        purge_due = self._last_purge_at is None or now - self._last_purge_at >= PURGE_EVERY
        # A purge that keeps failing must not hold up the alerts: it is logged, and the sends go on.
        if purge_due and self._attempt("Purge of the old notifications", lambda: purge_old(now)):
            self._last_purge_at = now
        if stop is not None and stop.is_set():
            return
        process_due(self._sender, Claimant.SERVICE, self._clock, pool=self._pool)

    def run(self, stop: threading.Event) -> None:
        """Run a round every ``POLL_INTERVAL_S`` until ``stop`` is set, then shut the pool down.

        A failed round is logged and the next one tries again: a database locked a moment too long by another service
        never stops the loop. Once ``stop`` is set, no round starts; a round under way finishes its sends.
        """
        try:
            while not stop.is_set():
                self._run_round(stop)
                stop.wait(POLL_INTERVAL_S)
        finally:
            if self._pool is not None:
                self._pool.shutdown(wait=True)

    def _run_round(self, stop: threading.Event) -> None:
        """Run one round; an error is logged instead of raised."""
        self._attempt("Round of the notifications service", lambda: self.run_once(stop))

    @staticmethod
    def _attempt(step: str, action: Callable[[], object]) -> bool:
        """Run ``action``; log its failure instead of raising it, and return whether it succeeded."""
        try:
            action()
        except DatabaseError as error:
            # "database is locked", a full disk…: expected now and then, the traceback would add nothing.
            logger.warning("%s failed on the database, tried again: %s", step, error)
        except Exception:
            logger.exception("%s failed, tried again", step)
        else:
            return True
        return False

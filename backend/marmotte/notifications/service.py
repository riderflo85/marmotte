"""The ``marmotte-notifications`` service (D82): it sends the queued notifications, and purges the old ones.

A round expires the overdue deliveries, purges the notifications older than ``RETENTION`` (at the first round, then once
every ``PURGE_EVERY``), then claims the due deliveries and sends them in a pool of threads, so that a slow phone does
not delay the other. The service pauses ``POLL_INTERVAL_S`` after each round, then starts the next. The safety net of
the detection sends what the service leaves (P73). ``python -m marmotte.notifications`` starts it (``__main__.py``).

A round succeeds when its sends are over and the database still takes writes (``WriteCheck``, rewritten once every
``WRITE_CHECK_EVERY_S``). The service gives a sign of life at every round, successful or not: a database that refuses
writes must not get a healthy program killed.
"""

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import Executor
from datetime import datetime
from datetime import timedelta

from django.db import DatabaseError
from django.db import transaction
from django.utils import timezone

from marmotte.common.log_limit import LogLimiter
from marmotte.notifications.models import UNFINISHED_STATUSES
from marmotte.notifications.models import Claimant
from marmotte.notifications.models import Notification
from marmotte.notifications.models import WriteCheck
from marmotte.notifications.utils.guard import guarded
from marmotte.notifications.utils.processing import Clock
from marmotte.notifications.utils.processing import expire_overdue
from marmotte.notifications.utils.processing import process_due
from marmotte.notifications.utils.push import PushSender
from marmotte.phones.models import Phone

logger = logging.getLogger(__name__)

POLL_INTERVAL_S = 0.25
"""Pause between the end of a round and the start of the next, in seconds: a round starts 250 ms after the previous one
ended. A round lasts as long as its sends, so a slow push service delays the next round (up to ``SEND_TIMEOUT_S`` in
total, connection and answer together, unless the DNS hangs; a service that trickles bytes can exceed it a little);
the safety net of the detection then sends the cry alerts, after about 2 s (P73)."""
SERVICE_WORKERS = 4
"""Threads that send at the same time: a push service slow to answer holds one of them, not the others."""
RETENTION = timedelta(days=7)
"""How long a notification and its deliveries stay in the database."""
PURGE_EVERY = timedelta(hours=24)
"""Time between two purges of the old notifications."""
WRITE_CHECK_EVERY_S = 60.0
"""Seconds between two writes that check that the database takes them: rarely enough to wear no card."""


def purge_old(now: datetime) -> int:
    """Delete the notifications queued more than ``RETENTION`` before ``now``, with their deliveries, and the removed
    devices that no delivery waits for any more.

    A notification that still has a delivery waiting (pending, or being sent) is kept, however old: after a jump of the
    clock of more than ``RETENTION``, an alert not yet sent must not vanish. It goes at a later purge, once all its
    deliveries are over. Returns how many notifications were deleted, deliveries not counted.
    """
    old = Notification.objects.filter(created_at__lt=now - RETENTION)
    _, deleted = old.exclude(deliveries__status__in=UNFINISHED_STATUSES).delete()
    purged = deleted.get(Notification._meta.label, 0)
    if purged:
        logger.info("Notifications older than %d days purged: %d", RETENTION.days, purged)
    # One transaction, the collect included: the browser of a removed device may be subscribing again right now.
    with transaction.atomic():
        removed = Phone.all_objects.filter(revoked_at__isnull=False)
        _, deleted = removed.exclude(push_subscription__deliveries__status__in=UNFINISHED_STATUSES).delete()
    if deleted.get(Phone._meta.label, 0):
        logger.info("Removed devices purged: %d", deleted[Phone._meta.label])
    return purged


class NotificationService:
    """The loop of the service: a round, then a pause of ``POLL_INTERVAL_S``, until asked to stop."""

    def __init__(
        self,
        sender: PushSender,
        clock: Clock = timezone.now,
        pool: Executor | None = None,
        *,
        on_alive: Callable[[], None] | None = None,
        on_success: Callable[[], None] | None = None,
        on_ready: Callable[[], None] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        """``pool`` runs the sends, and is shut down when the loop ends; without it, they run one after the other.

        ``on_alive`` is called at every round, ``on_success`` after a successful one, both also while slow sends are
        waited for; ``on_ready`` once, when the first round of ``run`` is over, successful or not. All three are called
        from the thread of the loop, and must not raise.
        """
        self._sender = sender
        self._clock = clock
        self._pool = pool
        self._last_purge_at: datetime | None = None
        self._on_alive = on_alive or (lambda: None)
        self._on_success = on_success or (lambda: None)
        self._on_ready = on_ready or (lambda: None)
        self._monotonic = monotonic
        self._written_at_s: float | None = None
        self._log_limiter = LogLimiter(clock=monotonic)

    def run_once(self, stop: threading.Event | None = None) -> None:
        """Expire the overdue deliveries, purge the old notifications if due, send the due deliveries, then check that
        the database takes writes if due.

        Returns once the sends of the round have ended. Once ``stop`` is set, the round neither purges nor claims.
        A failed purge or write check is logged, and the round goes on; the other database errors are raised.
        """
        try:
            self._process(stop)
        finally:
            self._on_alive()

    def _process(self, stop: threading.Event | None) -> None:
        now = self._clock()
        expire_overdue(now)
        if stop is not None and stop.is_set():
            return
        purge_due = self._last_purge_at is None or now - self._last_purge_at >= PURGE_EVERY
        # A purge that keeps failing must not hold up the alerts: it is logged, and the sends go on.
        if purge_due and guarded(logger, "Purge of the old notifications", lambda: purge_old(now)):
            self._last_purge_at = now
        if stop is not None and stop.is_set():
            return
        process_due(self._sender, Claimant.SERVICE, self._clock, pool=self._pool, on_wait=self._on_wait)
        # After the sends: a write that waits for a lock never delays an alert.
        if self._check_write():
            self._on_success()

    def _on_wait(self) -> None:
        """A round that waits for its sends is alive and successful: the database took its claims."""
        self._on_alive()
        self._on_success()

    def _check_write(self) -> bool:
        """Write to the database if ``WRITE_CHECK_EVERY_S`` has passed; return ``False`` if it refuses."""
        now_s = self._monotonic()
        if self._written_at_s is not None and now_s - self._written_at_s < WRITE_CHECK_EVERY_S:
            return True
        try:
            WriteCheck.touch(self._clock())
        except DatabaseError as error:
            # Tried again at every round, four times a second: logged once a minute.
            if self._log_limiter.allow("write_check"):
                logger.warning("The database refuses writes, tried again: %s", error)
            return False
        self._written_at_s = now_s
        return True

    def run(self, stop: threading.Event) -> None:
        """Run a round, then pause ``POLL_INTERVAL_S``, until ``stop`` is set, then shut the pool down.

        A failed round is logged and the next one tries again: a database locked a moment too long by another service
        never stops the loop. Once ``stop`` is set, no round starts; a round under way finishes its sends.
        """
        ready = False
        try:
            while not stop.is_set():
                self._run_round(stop)
                if not ready:
                    self._on_ready()
                    ready = True
                stop.wait(POLL_INTERVAL_S)
        finally:
            if self._pool is not None:
                self._pool.shutdown(wait=True)

    def _run_round(self, stop: threading.Event) -> None:
        """Run one round; an error is logged instead of raised."""
        guarded(logger, "Round of the notifications service", lambda: self.run_once(stop))

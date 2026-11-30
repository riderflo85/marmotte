"""Last resort of the alerts: send a cry from memory when the database refuses to store it.

When it runs. The detection writes every alert to the send queue of the notifications (``QueueSink``), and the safety
net follows the alert through the database. The writer thread tries a refused write again for ``ENQUEUE_RETRY_S``
(``queue_sink``: two seconds, stretched to about five by a lock held by another process). If the database still
refuses it (the SD card went read-only, it is full, a lock is held for ever, an input-output error), the writer thread
hands the alert to ``LastResort.send``. Three more places touch this module: the command line builds it
(``__main__``), the fallback thread keeps its copy and its retries going (``refresh_if_due``, ``step``, on each turn),
and ``QueueSink.close`` waits for the sends it still has to retry (``pending_alerts``). With a healthy database it
sends nothing and only copies the subscriptions again, once a minute.

Why it exists (decision D99). A baby monitor must not become mute because its SD card is dying, and a worn card often
turns read-only before it dies for good. Everything else of the safety net relies on the database: the queue, the
claims, the retries and the record of the results. Without a row, no sender would ever know about the alert, and the
parents would hear nothing. So this module does not use the database to send: it works from a copy kept in memory.

What it does. Every ``SNAPSHOT_EVERY_S``, the fallback thread (``refresh_if_due``) reads the valid subscriptions of
the phones that receive the alerts and keeps them in memory. Reading still works on a card that refuses writes; if it
fails anyway, the previous copy is kept. When a write is refused, ``send`` sends the alert to each subscription of the
copy, one after the other (this path only runs with a broken database, so a pool of threads would be needless
complexity), without writing anything. What a push service did not take (network error, push service busy, token
refused) is tried again from memory by ``step``, which the fallback thread runs on each turn: same waits as the queue
(``BACKOFF_S``, and ``Retry-After``), until the TTL of the alert is over and at least ``MIN_ATTEMPTS_BEFORE_EXPIRY``
attempts were made. Each alert that comes here is logged as CRITICAL: it reports a failing database or card, which the
monitoring of lot 10 has to raise.

Its limits. The recipients are those of the last copy, up to a minute old: a phone added or removed in the last minute
is not taken into account. A 410 (dead subscription) is not recorded, since the database is unusable; the next send
through the queue meets that subscription again once the database is back. Nothing is kept after a restart:
``QueueSink.close`` waits for the sends still to retry, within its own timeout (the fallback thread keeps retrying
meanwhile), but what is still unsent after that, or when the process is killed, is lost. The retries share the
fallback thread with ``fallback_step``: with followed alerts and a lock held for ever, ``expire_overdue`` waits the 5
s busy timeout of SQLite on each turn, so the retries run about every 5.5 s instead of every 0.5 s. An input-output
stall (a card that hangs instead of failing) blocks the writer thread inside ``enqueue`` before the last resort even
runs: the one failure this module cannot cover. There is no deduplication to do: no row was written and no other
sender knows the alert, so it cannot be sent twice (the ``Topic`` of the message is the identifier of the alert, as in
the queue, so a phone that got two copies would show only one).

Threads. ``send`` runs in the writer thread, ``refresh_if_due`` and ``step`` in the fallback thread. One lock protects
the copy and the list of sends still to make; it is never held during a network call. ``step`` is for one thread.

Testing. This code almost never runs, so nothing but tests would tell that it works on the day the card dies: it is
covered by ``tests/test_last_resort.py``, with a database that refuses the writes and a clock moved by hand.
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import assert_never
from uuid import UUID

from django.db import DatabaseError
from django.utils import timezone

from marmotte.common.enums import NotificationKind
from marmotte.detection.types import AlertEvent
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.utils.payload import build_message
from marmotte.notifications.utils.processing import BACKOFF_S
from marmotte.notifications.utils.processing import MIN_ATTEMPTS_BEFORE_EXPIRY
from marmotte.notifications.utils.processing import Clock
from marmotte.notifications.utils.push import PushMessage
from marmotte.notifications.utils.push import PushSender
from marmotte.notifications.utils.push import PushTarget
from marmotte.notifications.utils.push import SendOutcome
from marmotte.notifications.utils.push import SendResult
from marmotte.notifications.utils.queue import recipients
from marmotte.notifications.utils.texts import notification_content

logger = logging.getLogger(__name__)

SNAPSHOT_EVERY_S = 60.0
"""Seconds between two copies of the subscriptions: the recipients of the last resort are at most this old."""


@dataclass(frozen=True)
class _Recipient:
    """A subscription of the copy, with the phone it belongs to."""

    phone_id: int
    """Primary key of the phone: what the log names it by, never its endpoint."""
    target: PushTarget
    """Where a message for this phone goes."""


@dataclass(eq=False)
class _Unsent:
    """An alert that no push service took yet, for one subscription of the copy.

    Two of them are never equal: the lists of the last resort find a send by identity.
    """

    alert_id: UUID
    """Identifier of the alert, for the log."""
    phone_id: int
    """Primary key of the phone, for the log."""
    target: PushTarget
    """Where the message goes."""
    message: PushMessage
    """What is sent."""
    give_up_at: float
    """Monotonic time of the end of the TTL of the alert: from then on, with enough attempts, it is dropped."""
    attempts: int = 0
    """Attempts made so far."""
    next_at: float = 0.0
    """Monotonic time from which the next attempt is due."""


class LastResort:
    """Sends an alert from a copy in memory of the subscriptions, when the database cannot store it."""

    def __init__(
        self,
        sender: PushSender,
        app_url: str,
        monotonic: Callable[[], float] = time.monotonic,
        clock: Clock = timezone.now,
    ) -> None:
        """``sender`` sends; ``app_url`` is ``settings.APP_URL``; the clocks are replaced by hand in the tests.

        ``monotonic`` measures every wait and the TTL (a jump of the wall clock must not change them); ``clock`` only
        dates the log, to tell how long after its decision an alert was sent. The copy starts empty: the first
        ``refresh_if_due`` makes it.
        """
        self._sender = sender
        self._app_url = app_url
        self._monotonic = monotonic
        self._clock = clock
        self._lock = threading.Lock()
        self._snapshot: list[_Recipient] = []
        self._next_refresh_at: float | None = None
        self._unsent: list[_Unsent] = []

    @property
    def pending(self) -> int:
        """How many sends, one per subscription, are still waiting for their next attempt.

        A send stays counted while ``step`` tries it, until its outcome is known: ``QueueSink.close`` can rely on it.
        """
        with self._lock:
            return len(self._unsent)

    @property
    def pending_alerts(self) -> frozenset[UUID]:
        """The alerts that still have a send waiting for its next attempt (the ones ``close`` waits for)."""
        with self._lock:
            return frozenset(unsent.alert_id for unsent in self._unsent)

    def refresh_if_due(self) -> None:
        """Copy the valid subscriptions of the recipients, at the first call and then every ``SNAPSHOT_EVERY_S``.

        Meant for the fallback thread, on each of its turns. If the database cannot be read, the previous copy is
        kept and a warning is logged (without any endpoint); the next try is in ``SNAPSHOT_EVERY_S``, not at once.
        """
        now = self._monotonic()
        with self._lock:
            if self._next_refresh_at is not None and now < self._next_refresh_at:
                return
            self._next_refresh_at = now + SNAPSHOT_EVERY_S
        try:
            # The same subscriptions, in the same order, as ``enqueue`` writes deliveries for.
            subscriptions = PushSubscription.objects.filter(phone__in=recipients(), invalid_at__isnull=True)
            copy = [
                _Recipient(subscription.phone_id, PushTarget.of(subscription))
                for subscription in subscriptions.order_by("phone_id")
            ]
        except DatabaseError as error:
            with self._lock:
                kept = len(self._snapshot)
            logger.warning(
                "Last resort: subscriptions not read (%s: %s), the copy of %d subscription(s) is kept",
                type(error).__name__,
                error,
                kept,
            )
            return
        with self._lock:
            self._snapshot = copy

    def send(self, event: AlertEvent, cause: BaseException | None = None) -> None:
        """Send ``event`` to every subscription of the copy, now, without writing anything.

        One attempt per subscription, one after the other; those that need another attempt are kept for ``step``.
        ``cause`` is the error that made the write fail: it only goes into the CRITICAL line, logged once per alert.
        Meant for the writer thread, once the write was refused.
        """
        content = notification_content(NotificationKind(event.kind.value), event.at)
        message = build_message(event.id, content, self._app_url)
        started = self._monotonic()
        with self._lock:
            recipients_copy = list(self._snapshot)
        logger.critical(
            "Alert %s not stored (%s): sending it from memory to %d subscription(s), %.1f s after its decision",
            event.id.hex,
            "unknown cause" if cause is None else type(cause).__name__,
            len(recipients_copy),
            (self._clock() - event.at).total_seconds(),
        )
        give_up_at = started + content.ttl_s
        unsent = [_Unsent(event.id, copy.phone_id, copy.target, message, give_up_at) for copy in recipients_copy]
        # The lock is not held here: a send waits for the network for 8 s at most, and ``step`` must not wait for it.
        retry = [item for item in unsent if self._attempt(item)]
        if retry:
            with self._lock:
                self._unsent.extend(retry)

    def step(self) -> None:
        """Try again the sends that are due, and drop those whose alert is too old to be worth sending.

        A send is dropped once the TTL of its alert is over and ``MIN_ATTEMPTS_BEFORE_EXPIRY`` attempts were made,
        as in the queue: an alert is never sent late, and a jump of the clock cannot drop one tried only once.
        Meant for the fallback thread alone, on each of its turns: two threads would send the same message twice.
        """
        now = self._monotonic()
        due: list[_Unsent] = []
        dropped: list[_Unsent] = []
        with self._lock:
            for unsent in self._unsent:
                if now >= unsent.give_up_at and unsent.attempts >= MIN_ATTEMPTS_BEFORE_EXPIRY:
                    dropped.append(unsent)
                elif unsent.next_at <= now:
                    due.append(unsent)
            # The due sends stay in the list while they are tried: ``pending`` never says 0 in the middle of one.
            self._unsent = [unsent for unsent in self._unsent if unsent not in dropped]
        for unsent in dropped:
            logger.warning(
                "Last resort: alert %s not sent to phone %d, given up after %d attempt(s): its TTL is over",
                unsent.alert_id.hex,
                unsent.phone_id,
                unsent.attempts,
            )
        over = [unsent for unsent in due if not self._attempt(unsent)]
        if over:
            with self._lock:
                self._unsent = [unsent for unsent in self._unsent if unsent not in over]

    def _attempt(self, unsent: _Unsent) -> bool:
        """Send once; return whether it must be tried again, its next time then being set."""
        result = self._send(unsent)
        unsent.attempts += 1
        description = f"alert {unsent.alert_id.hex} phone {unsent.phone_id} attempt {unsent.attempts}"
        match result.outcome:
            case SendOutcome.SENT:
                logger.info("Last resort: sent, %s, HTTP %s", description, result.http_status)
                return False
            case SendOutcome.GONE:
                logger.warning(
                    "Last resort: subscription gone, not recorded (the database is unusable), %s, HTTP %s",
                    description,
                    result.http_status,
                )
                return False
            case SendOutcome.FAILED:
                logger.error("Last resort: message refused, never sent again, %s: %s", description, result.error)
                return False
            case SendOutcome.RETRY:
                now = self._monotonic()
                backoff = BACKOFF_S[min(unsent.attempts, len(BACKOFF_S)) - 1]
                delay = max(backoff, result.retry_after_s or 0)
                # As in the queue: a long Retry-After stops at the end of the TTL, never closer than the backoff.
                unsent.next_at = min(now + delay, max(unsent.give_up_at, now + backoff))
                logger.warning(
                    "Last resort: not sent, %s, tried again in %.0f s: %s",
                    description,
                    unsent.next_at - now,
                    result.error,
                )
                return True
            case _:
                assert_never(result.outcome)

    def _send(self, unsent: _Unsent) -> SendResult:
        """Send with the sender; an error it raises becomes a ``RETRY`` result, so the other sends go on."""
        started = self._monotonic()
        try:
            return self._sender.send(unsent.target, unsent.message)
        except Exception as error:
            # The text of the error is left out of the message: it may hold the endpoint.
            logger.exception(
                "Last resort: alert %s, phone %d: the sender raised an unexpected error, tried again",
                unsent.alert_id.hex,
                unsent.phone_id,
            )
            return SendResult(SendOutcome.RETRY, None, None, self._monotonic() - started, type(error).__name__)

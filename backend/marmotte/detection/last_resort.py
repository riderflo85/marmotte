"""Last resort of the alerts: send a cry from memory when the database refuses to store it.

When it runs. The detection writes every alert to the send queue of the notifications (``QueueSink``), and the safety
net follows the alert through the database. The writer thread tries a refused write again for ``ENQUEUE_RETRY_S``
(``queue_sink``: two seconds, stretched to about five by a lock held by another process). If the database still
refuses it (the SD card went read-only, it is full, a lock is held for ever, an input-output error), the writer thread
hands the alert to ``LastResort.send``. Three more places touch this module: the command line builds it
(``__main__``), the fallback thread keeps its copy and its retries going (``refresh_if_due``, ``step``, on each turn),
and ``QueueSink.close`` waits for the sends it still has to retry (``pending_alerts``). While the database stores the
alerts it sends nothing and only copies the subscriptions again, once a minute. Any error of ``enqueue`` hands the
alert over, not only the errors of the database (a bug in the writing must not mute the babyphone either); only the
database errors get the window of retries first.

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
is not taken into account, except that a phone whose address changed is followed: when a message is not taken, its
subscription is read again (a card that refuses writes can still be read). A 410 (dead subscription) is not recorded,
since the database is unusable; the next send through the queue meets that subscription again once the database is
back. Nothing is kept after a restart: ``QueueSink.close`` waits for the sends still to retry, within its own timeout
(the fallback thread keeps retrying meanwhile), but what is still unsent after that, or when the process is killed, is
lost. The retries share the fallback thread with ``fallback_step``: with followed alerts and a lock held for ever, each
turn that has a delivery to claim or to expire waits the 5 s busy timeout of SQLite for its write, so the due retries
are checked about every 5.5 s (5 s of wait, 0.5 s of pause) instead of every 0.5 s. An input-output stall (a card that
hangs instead of failing) blocks the writer thread inside ``enqueue`` before the last resort even runs: the one failure
this module cannot cover. There is no deduplication to do: no row was written and no other sender knows the alert, so
it cannot be sent twice (the ``Topic`` of the message is the identifier of the alert, as in the queue, so a phone that
got two copies would show only one).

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

from marmotte.common.clock_sync import clock_synced
from marmotte.common.enums import NotificationKind
from marmotte.detection.types import AlertEvent
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.utils.payload import build_message
from marmotte.notifications.utils.processing import MIN_ATTEMPTS_BEFORE_EXPIRY
from marmotte.notifications.utils.processing import Clock
from marmotte.notifications.utils.processing import retry_delay_s
from marmotte.notifications.utils.push import PushMessage
from marmotte.notifications.utils.push import PushSender
from marmotte.notifications.utils.push import PushTarget
from marmotte.notifications.utils.push import SendOutcome
from marmotte.notifications.utils.push import SendResult
from marmotte.notifications.utils.push import send_or_retry
from marmotte.notifications.utils.queue import recipients
from marmotte.notifications.utils.queue import valid_subscriptions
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
    """Identifier of the alert: what ``pending_alerts`` reports."""
    description: str
    """How the log names this send: ``alert=<hex> kind=… phone=<pk> urgency=… ttl=…``, never an endpoint."""
    phone_id: int
    """Phone it is for, to find the address it has now when the one of the copy refuses the message."""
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
            snapshot = [
                _Recipient(subscription.phone_id, PushTarget.of(subscription))
                for subscription in valid_subscriptions(recipients())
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
            self._snapshot = snapshot

    def send(self, event: AlertEvent, cause: BaseException | None = None) -> None:
        """Send ``event`` to every subscription of the copy, now, without writing anything.

        One attempt per subscription, one after the other; those that need another attempt are kept for ``step``.
        ``cause`` is the error that made the write fail: it only goes into the CRITICAL line, logged once per alert.
        Meant for the writer thread, once the write was refused.
        """
        kind = NotificationKind(event.kind.value)
        content = notification_content(kind, event.at, time_known=clock_synced())
        message = build_message(event.id, content, self._app_url)
        started = self._monotonic()
        with self._lock:
            snapshot = list(self._snapshot)
        logger.critical(
            "Alert not stored, sending it from memory: alert=%s kind=%s cause=%s subscriptions=%d decision_age_s=%.1f",
            event.id.hex,
            kind,
            "unknown" if cause is None else type(cause).__name__,
            len(snapshot),
            (self._clock() - event.at).total_seconds(),
        )
        give_up_at = started + content.ttl_s
        unsent = [
            _Unsent(
                event.id,
                f"alert={event.id.hex} kind={kind} phone={recipient.phone_id} urgency={content.urgency} "
                f"ttl={content.ttl_s}",
                recipient.phone_id,
                recipient.target,
                message,
                give_up_at,
            )
            for recipient in snapshot
        ]
        # The lock is not held here: a send waits for the network for 8 s at most, and ``step`` must not wait for it.
        retry = self._attempt_all(unsent)
        if retry:
            with self._lock:
                self._unsent.extend(retry)

    def step(self) -> None:
        """Try again the sends that are due, and drop those whose alert is too old to be worth sending.

        The last resort keeps its own rule, on a monotonic clock (a jump of the wall clock changes nothing): a send is
        dropped once the TTL of its alert is over and at least ``MIN_ATTEMPTS_BEFORE_EXPIRY`` attempts were made. A send
        tried fewer times is still sent after the TTL, so a jump cannot drop one tried only once.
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
                "Last resort gave up, the TTL of the alert is over: %s attempts=%d", unsent.description, unsent.attempts
            )
        retry = self._attempt_all(due)
        over = [unsent for unsent in due if unsent not in retry]
        if over:
            with self._lock:
                self._unsent = [unsent for unsent in self._unsent if unsent not in over]

    def _attempt_all(self, items: list[_Unsent]) -> list[_Unsent]:
        """Send each once, then settle each result; return those to try again.

        Every send comes first: settling reads the database, which on a failing card may take long.
        """
        results = [(unsent, self._send_once(unsent)) for unsent in items]
        return [unsent for unsent, result in results if self._must_retry(unsent, result)]

    def _send_once(self, unsent: _Unsent) -> SendResult:
        """Send once and log the attempt."""
        result = send_or_retry(self._sender, unsent.target, unsent.message, logger, unsent.description)
        unsent.attempts += 1
        logger.info(
            "Last resort attempt %s http_status=%s duration_ms=%d outcome=%s attempt=%d",
            unsent.description,
            result.http_status,
            round(result.duration_s * 1000),
            result.outcome,
            unsent.attempts,
        )
        return result

    def _newer_target(self, unsent: _Unsent) -> PushTarget | None:
        """Return the subscription the phone has now, if its address is not the one just tried; reading still works."""
        try:
            subscription = PushSubscription.objects.filter(phone_id=unsent.phone_id, invalid_at__isnull=True).first()
            if subscription is None or subscription.endpoint == unsent.target.endpoint:
                return None
            return PushTarget.of(subscription)
        except Exception as error:
            # Whatever it is, the other sends and the retries go on. The type only: a message could hold an address.
            logger.warning("Last resort: address not read (%s): %s", type(error).__name__, unsent.description)
            return None

    def _must_retry(self, unsent: _Unsent, result: SendResult) -> bool:
        """Return whether ``unsent`` must be tried again, its next time then being set."""
        if result.outcome != SendOutcome.SENT and (target := self._newer_target(unsent)) is not None:
            # The phone subscribed again since the copy: the refusal is about its former address.
            unsent.target = target
            unsent.next_at = self._monotonic()
            logger.warning("Last resort: address changed, tried again with the new one: %s", unsent.description)
            return True
        match result.outcome:
            case SendOutcome.SENT:
                return False
            case SendOutcome.GONE:
                logger.warning(
                    "Last resort: subscription gone, not recorded (the database is unusable): %s", unsent.description
                )
                return False
            case SendOutcome.FAILED:
                origin = "refused before any request" if result.http_status is None else "refused by the push service"
                logger.error(
                    "Last resort: message %s, never sent again: %s %s", origin, unsent.description, result.error
                )
                return False
            case SendOutcome.RETRY:
                now = self._monotonic()
                delay_s = retry_delay_s(unsent.attempts, result.retry_after_s, unsent.give_up_at - now)
                unsent.next_at = now + delay_s
                logger.warning(
                    "Last resort: not sent, tried again in %.0f s: %s %s", delay_s, unsent.description, result.error
                )
                return True
            case _:
                assert_never(result.outcome)

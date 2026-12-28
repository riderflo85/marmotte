"""Processing of the send queue (P73): claim the due deliveries, send them, record each result.

The notifications service and the safety net of the detection run these functions at the same time, in separate
processes. Each claim is a conditional update, so of two senders only one gets a delivery; it is renewed the same way
right before its send. A claim older than ``RESERVATION`` is taken over by any sender, so a sender that died in the
middle of a send is caught up. The network call happens outside any transaction. The log never holds an endpoint: a
delivery is named by its notification and its phone.

A delivery that never gets through expires (``expire_overdue``) only once its retry schedule has reached the deadline of
its notification: a wait is cut at the deadline but never made shorter than one backoff (``retry_delay_s``), so a next
try at the deadline or after it means the schedule has run out, and a next try still before it means retries remain,
whatever the clock says. That is what makes a jump of the clock harmless (the Pi starts with a late clock, the push
service refuses the tokens, then the time is set right: the alert is delayed, not lost).

A clock set back leaves the waiting deliveries dated in the future: each claim first brings them back to its own time
(``_follow_clock_back``), so they do not wait for the clock to catch up.
"""

import logging
import time
from collections.abc import Callable
from collections.abc import Collection
from concurrent.futures import FIRST_COMPLETED
from concurrent.futures import Executor
from concurrent.futures import Future
from concurrent.futures import wait as wait_futures
from datetime import datetime
from datetime import timedelta
from typing import assert_never
from uuid import UUID

from django.conf import settings
from django.db import DatabaseError
from django.db import transaction
from django.db.models import Case
from django.db.models import F
from django.db.models import Q
from django.db.models import QuerySet
from django.db.models import Value
from django.db.models import When

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import UNFINISHED_STATUSES
from marmotte.notifications.models import Claimant
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.models import Urgency
from marmotte.notifications.utils.payload import build_message
from marmotte.notifications.utils.payload import content_of
from marmotte.notifications.utils.push import PushSender
from marmotte.notifications.utils.push import PushTarget
from marmotte.notifications.utils.push import SendOutcome
from marmotte.notifications.utils.push import SendResult
from marmotte.notifications.utils.push import send_or_retry
from marmotte.notifications.utils.queue import enqueue
from marmotte.notifications.utils.queue import recipients
from marmotte.phones.models import Phone

logger = logging.getLogger(__name__)

RESERVATION = timedelta(seconds=10)
"""How long a claim holds a delivery (HTTP timeouts of 8 s, plus a margin); an older claim is taken over by anyone."""
CLOCK_SET_BACK_MIN = timedelta(seconds=10)
"""How far ahead a date must be to show that the clock was set back: below, another program wrote it a moment after this
one read the clock."""
FALLBACK_DELAY = timedelta(seconds=2)
"""How long a delivery is due before a sender that stands in for the service takes it (the safety net of the detection,
the web): the service had 2 s to send it, so it is not running."""
BACKOFF_S = (1, 2, 4, 8, 16, 32, 60)
"""Wait after the 1st, 2nd… failed attempt before the next one, in seconds; 60 s from the 7th on."""
MIN_ATTEMPTS_BEFORE_EXPIRY = 3
"""Attempts before an overdue delivery expires: a clock jump at start-up cannot expire an alert tried only once."""
SENT_WRITE_WINDOW_S = 2.0
"""How long the write of a ``SENT`` result is tried again when the database refuses it, in seconds.

The push service took the message: not recording it would leave the delivery claimed, taken over after
``RESERVATION`` and sent a second time (two notifications on the phone). A single try can itself wait for a lock, up to
the busy timeout of SQLite (5 s), so the whole write can last longer than this window."""
SENT_WRITE_PAUSE_S = 0.1
"""Pause between two tries of the write of a ``SENT`` result, in seconds."""
SEND_STALL_S = 60.0
"""Longest time without any send ending during which the wait for the sends still counts as work, in seconds."""
WAIT_STEP_S = 1.0
"""Time between two calls of ``on_wait`` while the sends are waited for, in seconds."""
LAST_ERROR_MAX_CHARS = 300
"""Characters kept in ``Delivery.last_error`` (its ``max_length``)."""

type Clock = Callable[[], datetime]
"""Tells the current time: ``timezone.now`` in the services, a clock moved by hand in the tests."""


def expire_overdue(now: datetime) -> int:
    """Expire the deliveries whose retries have reached the deadline of their notification; return how many.

    A delivery expires when it is waiting (pending, or claimed by a sender silent for ``RESERVATION``), the deadline of
    its notification (``created_at + ttl_s``) is before ``now``, it was tried ``MIN_ATTEMPTS_BEFORE_EXPIRY`` times at
    least, and its next try is at the deadline or after it. The last condition is the retry schedule: ``retry_delay_s``
    cuts a wait at the deadline but never below one backoff, so a next try before the deadline means the retries are not
    over. A jump of the clock past the deadline therefore delays such a delivery (it is tried again at once) instead of
    losing it, while a push service down for longer than the TTL still ends in an expiry. A delivery being sent stays
    with its sender until its claim is stale. Each expiry is logged, naming the delivery.
    """
    overdue = Delivery.objects.filter(
        Q(status=DeliveryStatus.PENDING) | _stale_claim(now),
        notification__deadline_at__lt=now,
        next_attempt_at__gte=F("notification__deadline_at"),
        attempts__gte=MIN_ATTEMPTS_BEFORE_EXPIRY,
    )
    expired: list[Delivery] = []
    for delivery in overdue.select_related("notification", "subscription"):
        # The same condition again: another sender may have sent or claimed the delivery since the lookup.
        if overdue.filter(pk=delivery.pk).update(status=DeliveryStatus.EXPIRED):
            expired.append(delivery)
    for delivery in expired:
        logger.warning(
            "Delivery expired, tried without success until its deadline: %s attempts=%d",
            _describe(delivery),
            delivery.attempts,
        )
    return len(expired)


def retry_delay_s(attempts: int, retry_after_s: float | None, time_to_deadline_s: float) -> float:
    """Return how long to wait before the next try, in seconds, after ``attempts`` failed attempts.

    The backoff of ``BACKOFF_S``, or the ``Retry-After`` of the push service when it is longer. A long ``Retry-After``
    stops at the deadline (``time_to_deadline_s``, negative once it is past): an alert is not sent late. The wait is
    never shorter than the backoff: a clock jump may have put the deadline in the past, and the retries then come one
    backoff apart, not all at once. The queue and the last resort of the detection share this rule.
    """
    backoff_s = float(BACKOFF_S[min(attempts, len(BACKOFF_S)) - 1])
    return min(max(backoff_s, retry_after_s or 0.0), max(time_to_deadline_s, backoff_s))


def claim_due(
    claimant: Claimant,
    now: datetime,
    *,
    notification_ids: Collection[UUID] | None = None,
    min_due_age: timedelta = timedelta(0),
) -> list[int]:
    """Claim the deliveries due for ``min_due_age`` at least, and the stale claims; return the identifiers obtained.

    Each claim is stamped ``claimed_at=now``, the alerts first, then the longest due. The service claims with a
    ``min_due_age`` of 0; the safety net of the detection with 2 s, so it only takes what the service left.
    ``notification_ids`` limits the claim to these notifications. What a clock set back left in the future is first
    dated ``now``.
    """
    _follow_clock_back(now)
    claimable = Q(status=DeliveryStatus.PENDING, next_attempt_at__lte=now - min_due_age) | _stale_claim(now)
    candidates = Delivery.objects.filter(claimable)
    if notification_ids is not None:
        candidates = candidates.filter(notification_id__in=notification_ids)
    alerts_first = Case(When(notification__urgency=Urgency.HIGH, then=Value(0)), default=Value(1))
    ordered = candidates.order_by(alerts_first, "next_attempt_at", "pk")
    claimed: list[int] = []
    for delivery_id in list(ordered.values_list("pk", flat=True)):
        # The same condition again: another sender may have claimed the delivery since the lookup.
        won = Delivery.objects.filter(claimable, pk=delivery_id).update(
            status=DeliveryStatus.SENDING, claimed_by=claimant, claimed_at=now
        )
        if won:
            claimed.append(delivery_id)
    return claimed


def send_claimed(
    delivery_id: int, sender: PushSender, claimant: Claimant, clock: Clock, *, claimed_at: datetime | None = None
) -> SendOutcome | None:
    """Send a delivery claimed by ``claimant``, then record the result; return its outcome, ``None`` if not recorded.

    ``claimed_at`` is the time of the claim (the ``now`` given to ``claim_due``); without it, the claim found on the
    delivery is taken. Right before the send, the claim is renewed to ``clock()``: a delivery that waited its turn
    behind slow sends is not taken over meanwhile. A delivery whose claim no longer holds (taken over, finished,
    deleted) is not sent. ``SENT`` is always recorded, even after a takeover during the send: the push service took the
    message. Any other outcome is recorded only while the renewed claim still holds; otherwise the sender that took
    over owns the delivery. A refusal for an address the subscription no longer has gives up nothing: the delivery is
    pending again, due now, for the new one, whatever the outcome returned. An error raised by ``sender`` is logged and
    the delivery tried again, like a network error.
    """
    attempt = _send_and_record(delivery_id, sender, claimant, clock, claimed_at)
    if attempt is None:
        return None
    result, recorded = attempt
    return result.outcome if recorded else None


def process_due(
    sender: PushSender,
    claimant: Claimant,
    clock: Clock,
    *,
    notification_ids: Collection[UUID] | None = None,
    min_due_age: timedelta = timedelta(0),
    pool: Executor | None = None,
    on_wait: Callable[[], None] | None = None,
) -> int:
    """Claim the due deliveries, send each and record its result; return how many were sent to the push service.

    A claimed delivery taken over before its turn is neither sent nor counted. With ``pool``, the sends run in its
    threads and the call returns once they have all ended; otherwise one after the other. ``notification_ids`` and
    ``min_due_age`` are those of ``claim_due``. ``on_wait`` is called while the threads of ``pool`` are waited for
    (``wait_for_sends``).
    """
    claimed_at = clock()
    claimed = claim_due(claimant, claimed_at, notification_ids=notification_ids, min_due_age=min_due_age)
    if pool is None:
        attempts = [_send_and_record(delivery_id, sender, claimant, clock, claimed_at) for delivery_id in claimed]
    else:
        futures = [
            pool.submit(_send_and_record, delivery_id, sender, claimant, clock, claimed_at) for delivery_id in claimed
        ]
        wait_for_sends(futures, on_wait)
        # Raises the error of a send here, once every send has ended.
        attempts = [future.result() for future in futures]
    return sum(attempt is not None for attempt in attempts)


def wait_for_sends[T](
    futures: Collection[Future[T]],
    on_wait: Callable[[], None] | None,
    *,
    monotonic: Callable[[], float] = time.monotonic,
    wait: Callable[..., tuple[set[Future[T]], set[Future[T]]]] = wait_futures,
) -> None:
    """Return once every send has ended, calling ``on_wait`` every ``WAIT_STEP_S`` meanwhile.

    ``on_wait`` is a sign that the sends go on: it is no longer called once ``SEND_STALL_S`` has passed without any of
    them ending (or since the start of the wait), so that a sender stuck for good can be restarted.
    """
    pending = set(futures)
    last_end = monotonic()
    while pending:
        done, pending = wait(pending, timeout=WAIT_STEP_S, return_when=FIRST_COMPLETED)
        now = monotonic()
        if done:
            last_end = now
        if on_wait is not None and pending and now - last_end < SEND_STALL_S:
            on_wait()


def _follow_clock_back(now: datetime) -> None:
    """Date ``now`` the unfinished notifications, next tries and claims that a clock set back left in the future.

    Nothing is written when nothing is ahead: an idle round needs no write lock, and passes on a read-only card.
    """
    ahead = now + CLOCK_SET_BACK_MIN
    # Not free at once: its sender may be in the middle of the send, and has one reservation to end it.
    claims_ahead = Delivery.objects.filter(status=DeliveryStatus.SENDING, claimed_at__gt=ahead)
    claims = claims_ahead.update(claimed_at=now) if claims_ahead.exists() else 0
    queued_ahead = Notification.objects.filter(created_at__gt=ahead)
    notifications = 0
    for notification in queued_ahead.filter(deliveries__status__in=UNFINISHED_STATUSES).distinct():
        with transaction.atomic():
            # The same condition again: another sender may have done it since the lookup, and planned a next try.
            if queued_ahead.filter(pk=notification.pk).update(
                created_at=now, deadline_at=now + timedelta(seconds=notification.ttl_s)
            ):
                notifications += 1
                Delivery.objects.filter(notification=notification, status__in=UNFINISHED_STATUSES).update(
                    next_attempt_at=now
                )
    # A notification older than the jump. Without an HTTP answer, or past the deadline, no wait exceeds the longest
    # backoff (``retry_delay_s``): a longer one comes from the jump.
    # shortcut: after an HTTP answer, a long wait before the deadline may be a Retry-After, and is kept: late by the
    # length of the jump, but never past the deadline; store the wait asked for if that is ever too long.
    tries_ahead = Delivery.objects.filter(
        Q(last_http_status=None) | Q(next_attempt_at__gt=F("notification__deadline_at")),
        status=DeliveryStatus.PENDING,
        next_attempt_at__gt=ahead + timedelta(seconds=BACKOFF_S[-1]),
    )
    tries = tries_ahead.update(next_attempt_at=now) if tries_ahead.exists() else 0
    if notifications or tries or claims:
        logger.warning(
            "The clock was set back, now dated of this moment: %d notifications, %d next tries, %d claims",
            notifications,
            tries,
            claims,
        )


def _stale_claim(now: datetime) -> Q:
    """Match the deliveries claimed ``RESERVATION`` ago or more: their sender died, or froze in the middle of a send."""
    return Q(status=DeliveryStatus.SENDING, claimed_at__lte=now - RESERVATION)


def _send_and_record(
    delivery_id: int, sender: PushSender, claimant: Claimant, clock: Clock, claimed_at: datetime | None
) -> tuple[SendResult, bool] | None:
    """Renew the claim, send, then record (``send_claimed``); return the result and whether it was recorded.

    Returns ``None`` when the claim no longer holds: nothing was sent.
    """
    delivery = Delivery.objects.select_related("notification", "subscription__phone").filter(pk=delivery_id).first()
    if delivery is None:
        return None
    renewed_at = clock()
    # Only while this claim still holds; renewed, it lasts RESERVATION from the send, not from the claim.
    renewed = Delivery.objects.filter(
        pk=delivery_id,
        status=DeliveryStatus.SENDING,
        claimed_by=claimant,
        claimed_at=delivery.claimed_at if claimed_at is None else claimed_at,
    ).update(claimed_at=renewed_at)
    if not renewed:
        return None
    notification = delivery.notification
    message = build_message(notification.pk, content_of(notification), settings.APP_URL)
    result = send_or_retry(sender, PushTarget.of(delivery.subscription), message, logger, _describe(delivery))
    # Logged before the result is written: an attempt that reached the phone is in the log even if the writing fails.
    logger.info(
        "Push attempt %s http_status=%s duration_ms=%d claimant=%s outcome=%s attempt=%d",
        _describe(delivery),
        result.http_status,
        round(result.duration_s * 1000),
        claimant,
        result.outcome,
        delivery.attempts + 1,
    )
    if result.http_status == 403:
        logger.error(
            "Push service refused the VAPID token, tried again (Pi clock not yet synchronised, or wrong key): %s %s",
            _describe(delivery),
            result.error,
        )
    recorded = _record(delivery, result, claimant, renewed_at, clock())
    if not recorded:
        logger.warning(
            "Push attempt %s by %s ended after another sender took the delivery over: %s not recorded",
            _describe(delivery),
            claimant,
            result.outcome,
        )
    return result, recorded


def _record(delivery: Delivery, result: SendResult, claimant: Claimant, claimed_at: datetime, now: datetime) -> bool:
    """Write the result of an attempt made under the claim ``claimed_at``; return whether it was written."""
    attempt = delivery.attempts + 1
    written = {
        "attempts": F("attempts") + 1,
        "last_http_status": result.http_status,
        "last_error": result.error[:LAST_ERROR_MAX_CHARS],
    }
    # Still claimed by this attempt: the same sender, and the same claim (a takeover changes claimed_at).
    held = Delivery.objects.filter(
        pk=delivery.pk, status=DeliveryStatus.SENDING, claimed_by=claimant, claimed_at=claimed_at
    )
    # A push service that took the message had a live address: a success stands even if the row has changed since.
    if result.outcome == SendOutcome.SENT:
        return _record_sent(delivery, claimant, now, written)
    with transaction.atomic():
        # The row may have changed address during the send (the browser subscribed again), or the delivery moved to
        # another row: the refusal is about the address the message was sent to, never about a newer one.
        current = PushSubscription.objects.filter(deliveries__pk=delivery.pk).first()
        if current is None or current.endpoint != delivery.subscription.endpoint:
            moved = held.update(
                status=DeliveryStatus.PENDING, claimed_by="", claimed_at=None, next_attempt_at=now, **written
            )
            if moved:
                logger.warning(
                    "Message not taken for a former address, the address changed: tried again with the new one: %s %s",
                    _describe(delivery),
                    result.error,
                )
            return bool(moved)
        delivery.subscription = current
    match result.outcome:
        case SendOutcome.RETRY:
            to_deadline_s = (delivery.notification.deadline_at - now).total_seconds()
            next_attempt_at = now + timedelta(seconds=retry_delay_s(attempt, result.retry_after_s, to_deadline_s))
            return bool(
                held.update(
                    status=DeliveryStatus.PENDING,
                    claimed_by="",
                    claimed_at=None,
                    next_attempt_at=next_attempt_at,
                    **written,
                )
            )
        case SendOutcome.GONE:
            return _record_gone(held, delivery, result, now, written)
        case SendOutcome.FAILED:
            given_up = False
            try:
                given_up = bool(held.update(status=DeliveryStatus.FAILED, **written))
            finally:
                # The reason of the refusal is logged even when the write raises.
                _log_failed(delivery, result, given_up)
            return given_up
        case _:
            assert_never(result.outcome)


def _log_failed(delivery: Delivery, result: SendResult, given_up: bool) -> None:
    """Log a refusal that is final; ``given_up`` says whether the delivery was marked so."""
    fate = "never sent again" if given_up else "not marked as failed"
    if result.http_status is None:
        # Refused here (endpoint, keys), before any request: the push service did not see the message.
        logger.error("Message not sent, refused before any request, %s: %s %s", fate, _describe(delivery), result.error)
    else:
        logger.error("Push service refused the message, %s: %s %s", fate, _describe(delivery), result.error)


def _record_sent(delivery: Delivery, claimant: Claimant, now: datetime, written: dict[str, object]) -> bool:
    """Record that the push service took the message; return whether the delivery was found.

    Without any condition: a late success is never undone. A write that the database refuses (locked) is tried again
    for ``SENT_WRITE_WINDOW_S``; if it never goes through, an error names the delivery and is raised: the delivery
    stays claimed, and will be sent again once the claim is stale.
    """
    started = time.monotonic()
    tries = 0
    while True:
        tries += 1
        try:
            sent = Delivery.objects.filter(pk=delivery.pk)
            return bool(sent.update(status=DeliveryStatus.SENT, sent_at=now, sent_by=claimant, **written))
        except DatabaseError:
            elapsed_s = time.monotonic() - started
            if elapsed_s >= SENT_WRITE_WINDOW_S:
                logger.error(
                    "Push attempt %s was taken by the push service but its result could not be written, %d tries in "
                    "%.1f s: the delivery stays claimed and will be sent again when the claim is stale",
                    _describe(delivery),
                    tries,
                    elapsed_s,
                )
                raise
            time.sleep(SENT_WRITE_PAUSE_S)


def _record_gone(
    held: QuerySet[Delivery], delivery: Delivery, result: SendResult, now: datetime, written: dict[str, object]
) -> bool:
    """Record a dead subscription (F-37): invalidate it, and tell the other recipients, once.

    Returns whether the result was written.
    """
    phone = delivery.subscription.phone
    with transaction.atomic():
        if not held.update(status=DeliveryStatus.GONE, **written):
            return False
        # Already invalid (an earlier 404 or 410): the other recipients were told then.
        invalidated = PushSubscription.objects.filter(pk=delivery.subscription_id, invalid_at__isnull=True).update(
            invalid_at=now, invalid_reason=f"HTTP {result.http_status}"
        )
        # A removed device has no app left to open: nobody is told (read now, it may have left during the send).
        if not invalidated or not Phone.objects.filter(pk=delivery.subscription.phone_id).exists():
            return True
        others = recipients()
        enqueue(NotificationKind.SUBSCRIPTION_INVALID, now, now=now, to=others, phone_name=phone.name)
    if not others:
        logger.warning("Subscription of phone=%s is dead, and no phone receives the alerts any more", phone.pk)
    return True


def _describe(delivery: Delivery) -> str:
    """Return how the log names a delivery: its notification and its phone, never its endpoint."""
    notification = delivery.notification
    return (
        f"notification={notification.pk.hex} kind={notification.kind} phone={delivery.subscription.phone_id} "
        f"urgency={notification.urgency} ttl={notification.ttl_s}"
    )

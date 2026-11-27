"""Processing of the send queue (P73): claim the due deliveries, send them, record each result.

The notifications service and the safety net of the detection run these functions at the same time, in separate
processes. Each claim is a conditional update, so of two senders only one gets a delivery; it is renewed the same way
right before its send. A claim older than ``RESERVATION`` is taken over by any sender, so a sender that died in the
middle of a send is caught up. The network call happens outside any transaction. The log never holds an endpoint: a
delivery is named by its notification and its phone.
"""

import logging
import time
from collections.abc import Callable
from collections.abc import Collection
from concurrent.futures import Executor
from concurrent.futures import wait
from datetime import datetime
from datetime import timedelta
from typing import assert_never
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import Case
from django.db.models import F
from django.db.models import Q
from django.db.models import QuerySet
from django.db.models import Value
from django.db.models import When

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Claimant
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.models import Urgency
from marmotte.notifications.utils.payload import build_message
from marmotte.notifications.utils.payload import content_of
from marmotte.notifications.utils.push import PushMessage
from marmotte.notifications.utils.push import PushSender
from marmotte.notifications.utils.push import PushTarget
from marmotte.notifications.utils.push import SendOutcome
from marmotte.notifications.utils.push import SendResult
from marmotte.notifications.utils.queue import enqueue
from marmotte.notifications.utils.queue import recipients

logger = logging.getLogger(__name__)

RESERVATION = timedelta(seconds=10)
"""How long a claim holds a delivery (HTTP timeouts of 8 s, plus a margin); an older claim is taken over by anyone."""
BACKOFF_S = (1, 2, 4, 8, 16, 32, 60)
"""Wait after the 1st, 2nd… failed attempt before the next one, in seconds; 60 s from the 7th on."""
MIN_ATTEMPTS_BEFORE_EXPIRY = 3
"""Attempts before an overdue delivery expires: a clock jump at start-up cannot expire an alert tried only once."""
LAST_ERROR_MAX_CHARS = 300
"""Characters kept in ``Delivery.last_error`` (its ``max_length``)."""

type Clock = Callable[[], datetime]
"""Tells the current time: ``timezone.now`` in the services, a clock moved by hand in the tests."""


def expire_overdue(now: datetime) -> int:
    """Expire the deliveries past the deadline of their notification and tried ``MIN_ATTEMPTS_BEFORE_EXPIRY`` times.

    A delivery being sent stays with its sender until its claim is stale. Returns how many expired.
    """
    expired = Delivery.objects.filter(
        Q(status=DeliveryStatus.PENDING) | _stale_claim(now),
        notification__deadline_at__lt=now,
        attempts__gte=MIN_ATTEMPTS_BEFORE_EXPIRY,
    ).update(status=DeliveryStatus.EXPIRED)
    if expired:
        logger.warning("Deliveries expired before the push service took them: %d", expired)
    return expired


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
    ``notification_ids`` limits the claim to these notifications.
    """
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
    over owns the delivery. An error raised by ``sender`` is logged and the delivery tried again, like a network error.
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
) -> int:
    """Claim the due deliveries, send each and record its result; return how many were sent to the push service.

    A claimed delivery taken over before its turn is neither sent nor counted. With ``pool``, the sends run in its
    threads and the call returns once they have all ended; otherwise one after the other. ``notification_ids`` and
    ``min_due_age`` are those of ``claim_due``.
    """
    claimed_at = clock()
    claimed = claim_due(claimant, claimed_at, notification_ids=notification_ids, min_due_age=min_due_age)
    if pool is None:
        attempts = [_send_and_record(delivery_id, sender, claimant, clock, claimed_at) for delivery_id in claimed]
    else:
        futures = [
            pool.submit(_send_and_record, delivery_id, sender, claimant, clock, claimed_at) for delivery_id in claimed
        ]
        wait(futures)
        # Raises the error of a send here, once every send has ended.
        attempts = [future.result() for future in futures]
    return sum(attempt is not None for attempt in attempts)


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
    result = _send(sender, PushTarget.of(delivery.subscription), message, delivery)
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
    if result.outcome == SendOutcome.FAILED:
        logger.error("Push service refused the message, never sent again: %s %s", _describe(delivery), result.error)
    recorded = _record(delivery, result, claimant, renewed_at, clock())
    if not recorded:
        logger.warning(
            "Push attempt %s by %s ended after another sender took the delivery over: %s not recorded",
            _describe(delivery),
            claimant,
            result.outcome,
        )
    return result, recorded


def _send(sender: PushSender, target: PushTarget, message: PushMessage, delivery: Delivery) -> SendResult:
    """Send ``message`` with ``sender``; an error it raises becomes a ``RETRY`` result instead of stopping the queue."""
    started = time.monotonic()
    try:
        return sender.send(target, message)
    except Exception as error:
        logger.exception("Push attempt %s raised an unexpected error, tried again", _describe(delivery))
        error_text = f"{type(error).__name__}: {error}"[:LAST_ERROR_MAX_CHARS]
        return SendResult(SendOutcome.RETRY, None, None, time.monotonic() - started, error_text)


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
    match result.outcome:
        case SendOutcome.SENT:
            # Without any condition: a late success is never undone.
            sent = Delivery.objects.filter(pk=delivery.pk)
            return bool(sent.update(status=DeliveryStatus.SENT, sent_at=now, sent_by=claimant, **written))
        case SendOutcome.RETRY:
            backoff = timedelta(seconds=BACKOFF_S[min(attempt, len(BACKOFF_S)) - 1])
            delay = max(backoff, timedelta(seconds=result.retry_after_s or 0))
            # A long Retry-After stops at the deadline, but never brings the next try closer than the backoff: a clock
            # jump may have put the deadline in the past.
            next_attempt_at = min(now + delay, max(delivery.notification.deadline_at, now + backoff))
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
            return bool(held.update(status=DeliveryStatus.FAILED, **written))
        case _:
            assert_never(result.outcome)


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
        if not invalidated:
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

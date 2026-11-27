"""Send queue of the notifications (P73): who receives them, and how a notification is queued for its recipients."""

import logging
from collections.abc import Sequence
from datetime import datetime
from datetime import timedelta
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.utils.texts import notification_content
from marmotte.phones.models import Phone

logger = logging.getLogger(__name__)


def recipients() -> list[Phone]:
    """Return the phones that receive the alerts and have a valid subscription, ordered by ``id``.

    The information messages go to the same phones as the alerts (F-36).
    """
    phones = Phone.objects.filter(
        receives_alerts=True,
        # isnull=False makes the join an inner one: a phone without any subscription is left out.
        push_subscription__isnull=False,
        push_subscription__invalid_at__isnull=True,
    ).order_by("id")
    return list(phones)


def enqueue(
    kind: NotificationKind,
    event_at: datetime,
    *,
    now: datetime | None = None,
    notification_id: UUID | None = None,
    to: Sequence[Phone] | None = None,
    phone_name: str | None = None,
) -> Notification:
    """Write a notification and a pending delivery for each valid subscription of its recipients, in one transaction.

    The recipients are the phones ``to``, or ``recipients()`` without it, frozen now: a phone added later gets nothing.
    A ``notification_id`` already queued (a replayed alert) returns that notification as it is, and writes nothing.
    Without any recipient, the notification is still written, as a trace, and a warning goes to the log.
    ``phone_name`` names the phone that lost its subscription, for ``SUBSCRIPTION_INVALID``.
    """
    now = timezone.now() if now is None else now
    content = notification_content(kind, event_at, phone_name=phone_name)
    with transaction.atomic():
        if notification_id is not None:
            replayed = Notification.objects.filter(pk=notification_id).first()
            if replayed is not None:
                return replayed
        notification = Notification(
            kind=kind,
            title=content.title,
            body=content.body,
            navigate_path=content.navigate_path,
            urgency=content.urgency,
            ttl_s=content.ttl_s,
            event_at=event_at,
            created_at=now,
            deadline_at=now + timedelta(seconds=content.ttl_s),
        )
        if notification_id is not None:
            notification.id = notification_id
        notification.save(force_insert=True)
        phones = recipients() if to is None else to
        subscriptions = PushSubscription.objects.filter(phone__in=phones, invalid_at__isnull=True).order_by("phone_id")
        deliveries = Delivery.objects.bulk_create(
            Delivery(notification=notification, subscription=subscription, next_attempt_at=now)
            for subscription in subscriptions
        )
    if not deliveries:
        logger.warning("Notification %s (%s) queued without any recipient", notification.pk, kind)
    return notification


def remove_recipient(phone: Phone, *, now: datetime | None = None) -> Notification:
    """Stop sending the alerts to ``phone``, and queue the last message that tells it so, to it alone (F-35).

    Does not check that another phone still receives the alerts: that rule belongs to the caller.
    """
    now = timezone.now() if now is None else now
    with transaction.atomic():
        phone.receives_alerts = False
        phone.save(update_fields=["receives_alerts"])
        return enqueue(NotificationKind.RECIPIENT_REMOVED, now, now=now, to=[phone])

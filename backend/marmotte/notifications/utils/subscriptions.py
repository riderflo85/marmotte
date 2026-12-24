"""Registration of the Web Push subscription of a device."""

from django.db import transaction
from django.utils import timezone

from marmotte.common.enums import NotificationKind
from marmotte.nest.utils.auth import read_again
from marmotte.nest.utils.revoke import revoke_phone
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.models.delivery import UNFINISHED_STATUSES
from marmotte.phones.models import Phone


def subscribe(phone: Phone, endpoint: str, p256dh: str, auth: str) -> tuple[PushSubscription, bool]:
    """Register the subscription of ``phone``, or refresh the one it has; return it, and whether it had none.

    The first subscription of a device turns its alerts on; sending one again never changes that choice. A known
    ``endpoint`` under another device is the same browser: it passes to ``phone``, which receives the alerts if that
    device did. A device of the same person is then removed, with no notification; the one of another person stays,
    without alerts; an already removed one is left as it is. Raises ``ActionRefused(NOT_PAIRED)`` if ``phone`` was
    removed meanwhile.

    One transaction, so that no alert is queued between the two halves of a move; the writes of SQLite are serialized
    (``IMMEDIATE``), so two requests for the same endpoint cannot both create it.
    """
    now = timezone.now()
    with transaction.atomic():
        current = read_again(phone)
        own = PushSubscription.objects.filter(phone=current).first()
        first = own is None
        receives = current.receives_alerts or first
        # A forward relation: the device of the known endpoint is found even once removed.
        known = PushSubscription.objects.select_related("phone").filter(endpoint=endpoint).first()
        if known is not None and known.phone_id != current.pk:
            old = known.phone
            receives = receives or old.receives_alerts
            removed = old.revoked_at is not None
            if removed:
                # It told that device it was removed: the new one must not read it. What else waits still goes.
                Delivery.objects.filter(subscription=known, notification__kind=NotificationKind.DEVICE_REMOVED).delete()
            if own is None:
                # The row passes as it is, and what waits in it still goes to that browser.
                known.phone = current
                own = known
            else:
                _move_deliveries(known, own)
                known.delete()
            if not removed and old.person_id == current.person_id:
                # Its live is not cut, unlike a replacement at a join: it is the same browser of the same person, and a
                # restart of go2rtc would cut what they are watching.
                revoke_phone(old, now, notify=None)
            elif not removed:
                old.receives_alerts = False
                old.save(update_fields=["receives_alerts"])
        # Without a row of its own, ``known`` is this device's or has just passed to it.
        subscription = own or PushSubscription(phone=current)
        subscription.endpoint = endpoint
        subscription.p256dh = p256dh
        subscription.auth = auth
        subscription.invalid_at = None
        subscription.invalid_reason = ""
        subscription.save()
        if receives != current.receives_alerts:
            current.receives_alerts = receives
            current.save(update_fields=["receives_alerts"])
        subscription.phone = current
    return subscription, first


def _move_deliveries(source: PushSubscription, target: PushSubscription) -> None:
    """Move the deliveries of ``source`` to ``target``, one per notification; call it in a transaction.

    A notification queued for both keeps the delivery of ``target``, unless it gave up there and still waits in
    ``source``.
    """
    waiting = Delivery.objects.filter(subscription=source, status__in=UNFINISHED_STATUSES).values("notification_id")
    Delivery.objects.filter(
        subscription=target,
        status__in=(DeliveryStatus.GONE, DeliveryStatus.FAILED, DeliveryStatus.EXPIRED),
        notification_id__in=waiting,
    ).delete()
    queued = Delivery.objects.filter(subscription=target).values("notification_id")
    Delivery.objects.filter(subscription=source).exclude(notification_id__in=queued).update(subscription=target)
